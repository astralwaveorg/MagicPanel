import base64
import os
import secrets
from uuid import uuid4
from urllib.parse import urlunsplit

import pytest
from fastapi.testclient import TestClient

from studio import api,apple,compiler as cc,ingress,inventory,native_scope,operations,recovery,service,store as s,subscription
from studio.init import initialize

@pytest.fixture
def db(tmp_path,monkeypatch):
    root=tmp_path/"active"
    monkeypatch.setattr(s,"ROOT",root);monkeypatch.setattr(s,"DB",root/"studio.sqlite3");s.init()
    password=secrets.token_urlsafe(28)
    with s.tx(True) as c:initialize(c,"owner",password)
    return password

def sample_node(name):
    return {"type":"trojan","server":"example.net","name":name,"port":443,"password":secrets.token_urlsafe(20)}

def test_per_endpoint_credentials_and_pins_are_preserved():
    auth=secrets.token_hex(8);encoded=auth+"%40%253A";pin=secrets.token_hex(32)
    uri=urlunsplit(("hy2",encoded+"@a.example:8443","","sni=s.example&pinSHA256="+pin+"&insecure=1","A"))
    convert=lambda p:cc.dump({"proxies":[{"type":"hysteria2","server":"a.example","port":8443,"auth":encoded,"name":"A"}]})
    node,=ingress.checked_uris([uri],convert)
    assert node["name"]=="A" and node["password"]==auth+"@%3A" and node["fingerprint"]==pin
    assert node["skip-cert-verify"] and node["sni"]=="s.example"
    for uri2 in (uri.replace("a.example","b.example"),uri.replace(auth,"wrong")):
        with pytest.raises(ValueError):ingress.checked_uris([uri2],convert)

def test_native_fails_closed_instead_of_rerouting_and_can_apply_explicit_replacement(db):
    good=sample_node("usable");bad={**sample_node("unsupported"),"type":"vless","uuid":str(uuid4())}
    cfg={"proxies":[bad,good],"proxy-groups":[{"name":"route","type":"select","proxies":["unsupported","usable"]}],"rules":["DOMAIN,example.net,unsupported","MATCH,route"]}
    with s.tx(True) as c:
        with pytest.raises(ValueError,match="VLESS"):apple.build(c,cfg,"surge5")
        adapted=native_scope.apply(cfg,native_scope.parse("unsupported => usable"))
        ent=apple.build(c,adapted,"surge5");text=s.read_blob(c,ent["config"]).decode()
        assert "DOMAIN,example.net,usable" in text and "route = select, usable" in text and "REJECT" not in text
        assert cfg["proxy-groups"][0]["proxies"]==["unsupported","usable"]
        with pytest.raises(ValueError):native_scope.apply(cfg,{"unsupported":"missing"})

def test_stable_identity_references_disable_atomicity_and_restore(db,tmp_path):
    tid="platform-ios-stash";g="默认出口";key=None
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":g,"node":sample_node("a")})
        _,w=s.workspace(c);key=w["templates"][tid]["identity"]["node"]["a"]["id"]
        rev=service.edit(c,"owner",rev,"node_change",{"template":tid,"id":key,"action":"rename","name":"b"})
        _,w=s.workspace(c);t=w["templates"][tid];assert t["identity"]["node"]["b"]=={"id":key,"version":2}
        assert inventory.references(w,tid,"b")["groups"]==[g]
        rev=service.edit(c,"owner",rev,"node_change",{"template":tid,"id":key,"action":"toggle","enabled":False})
        _,w=s.workspace(c);assert not cc.compile_template(w,w["templates"][tid])[0]["proxies"]
    with pytest.raises(ValueError):
        with s.tx(True) as c:service.edit(c,"owner",rev,"rule_batch",{"templates":[tid],"lines":["DOMAIN,example.org,DIRECT","IP-CIDR6,not-an-address,REJECT"]})
    with s.tx(True) as c:
        assert rev==s.workspace(c)[0] and c.execute("SELECT count(*) FROM draft_history").fetchone()[0]==3
        assert operations.candidate(c,rev)["outputs"]>0
        assert c.execute("SELECT release FROM live").fetchone()[0]==1 and c.execute("SELECT count(*) FROM releases").fetchone()[0]==1
    info=recovery.snapshot(s.ROOT,tmp_path/"restored")
    assert info["revision"]==rev and info["release"]==1 and info["objects"]>=1

def test_access_publish_cas_replay_and_observer_secrets(db):
    with TestClient(api.app,base_url=api.ORIGIN,headers={"X-Studio":"1"}) as h:
        h.post("/api/login",json={"username":"owner","password":db}).raise_for_status()
        reader=secrets.token_urlsafe(19)
        h.post("/api/accounts/create",json={"name":"observer","password":reader,"role":"reader"}).raise_for_status()
        assert h.post("/api/accounts/role",json={"user":"owner","role":"reader","expected":"admin"}).status_code==422
        tid="platform-ios-stash"
        r=h.post("/api/edit",json={"op":"rule_batch","revision":1,"data":{"templates":[tid],"lines":["DOMAIN,example.org,DIRECT"]}});r.raise_for_status()
        body={"revision":2,"expected":1,"request":str(uuid4())}
        h.post("/api/candidate",json={"revision":2}).raise_for_status()
        assert h.get("/api/status").json()["release"]==1
        assert h.post("/api/release",json=body).json()=={"release":2}
        assert h.post("/api/release",json=body).json()=={"release":2}
        assert h.post("/api/release",json={**body,"request":str(uuid4())}).status_code==422
        h.post("/api/drafts/restore",json={"revision":1,"expected":2}).raise_for_status()
        assert h.get("/api/status").json()["release"]==2
        h.post("/api/logout",json={}).raise_for_status()
        h.post("/api/login",json={"username":"observer","password":reader}).raise_for_status()
        assert h.get("/api/state").json()["role"]=="reader"
        for url in ("/api/subscription","/api/templates/"+tid+"/yaml","/api/devices/d/link","/api/conversions"):
            assert h.get(url).status_code==403
        assert h.post("/api/edit",json={}).status_code==403 and h.post("/api/release",json=body).status_code==403
        assert h.get("/api/status").json()["accounts"]==[]


def test_distinct_routing_dialects_and_surge_wireguard(db):
    key=lambda:base64.b64encode(os.urandom(32)).decode()
    n={"type":"wireguard","server":"example.net","port":51820,"name":"tunnel","private-key":key(),"public-key":key(),"ip":"10.7.0.2","mtu":1280}
    cfg={"proxies":[n],"proxy-groups":[{"name":"route","type":"select","proxies":["tunnel"]}],"rules":["DST-PORT,443,route","MATCH,DIRECT"]}
    with s.tx(True) as c:
        for eng in ("surge","surge5","shadowrocket"):
            e=apple.build(c,cfg,eng,platform="ios");out=s.read_blob(c,e["config"]).decode()
            assert n["private-key"] in out and n["public-key"] in out and out.strip().endswith("FINAL,DIRECT")
            assert ("[WireGuard wg-" in out)==(eng!="shadowrocket")
            assert ("DST-PORT,443,route" if eng=="shadowrocket" else "DEST-PORT,443,route") in out


def test_port_ranges_and_protected_credential_shape():
    from studio.dialects import normalize
    n={"type":"hysteria2","name":"hop","server":"example.net","ports":"20000:21000","password":secrets.token_urlsafe(20)}
    norm=normalize(n,"stash");assert norm["port"]==20000 and norm["ports"]=="20000-21000"
    assert "port-hopping=20000-21000" in apple.node(norm,"surge")
    for field in ("0-4","65536","50-10"):
        with pytest.raises(ValueError):normalize({**n,"ports":field},"mihomo")


def test_yaml_rejects_ambiguous_credentials_and_recursive_aliases():
    with pytest.raises(ValueError,match="重复字段"):
        cc.load("proxies: [{name: local, password: alpha, password: beta}]")
    with pytest.raises(ValueError,match="循环"):
        cc.load("x: &loop [*loop]")
    assert cc.load("x: &defaults {port: 443}\ny: {<<: *defaults, port: 80}")["y"]["port"]==80


def test_published_yaml_does_not_rerun_the_current_node_compiler(monkeypatch):
    from studio import dialects
    secret=secrets.token_urlsafe(12)
    raw=cc.dump({"proxies":[{"name":"port-range","type":"hysteria2","server":"example.net","auth":secret,"mport":"34000:34100"}]})
    opts={"_engine":"mihomo","list":True}
    old=cc.load(subscription.render(raw,"https://example.net",3,opts))["proxies"][0]
    assert old["password"]==secret and old["mport"]=="34000:34100" and "port" not in old
    normalized=dialects.normalize(old,"mihomo")
    assert normalized["ports"]=="34000-34100" and normalized["port"]==34000
    monkeypatch.setattr(dialects,"normalize",lambda *_:pytest.fail("compiled an already published release"))
    current=cc.load(subscription.render(cc.dump({"proxies":[normalized]}),"https://example.net",4,opts,2))
    assert current["proxies"]==[normalized]
    with pytest.raises(ValueError):subscription.render(raw,"https://example.net",4,opts,999)

def test_pinned_native_is_specific_to_carrier_and_tracks_original_release(db,monkeypatch):
    monkeypatch.setenv("STUDIO_NATIVE_LAST_GOOD","1")
    tid="platform-ios-stash"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":sample_node("first")})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":sample_node("second")})
        _,w=s.workspace(c)
        w["networks"]["mobile"]["groups"]={"默认出口":{"prefer":["second"]}}
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
        before=cc.publish(c,"owner",rev);token=subscription.issue(c)
        def entries():
            _,cat=subscription.catalog(c,token)
            return cat["targets"][cat["deliveryProfiles"]["platform-ios"]["adapters"]["surge5"]]
        initial=entries()
        assert initial["mobile"]["config"]!=initial["default"]["config"]
        bad=dict(name="new",server="example.net",type="vless",uuid=str(uuid4()),port=443)
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":bad})
        for _ in range(2):
            cc.publish(c,"owner",rev,force=True)
            for net,entry in entries().items():
                # A node this client cannot carry is filtered, so the fresh credential reaches
                # the client instead of reissuing the previous file.
                assert "retained_from" not in entry and entry["nodes"]==2
                text=s.read_blob(c,entry["config"]).decode()
                assert "first = " in text and "second = " in text and "new = " not in text

        # A removed airport is never reissued: a retained file that still lists it is refused.
        _,w=s.workspace(c);w["source_removals"]={tid:[{"through":before-1,"names":["first"]}]}
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
        from studio import delivery
        fresh=cc.publish(c,"owner",rev,force=True)
        base=delivery.base_config(c,fresh,tid,"default")
        assert base and base.get("proxies")
        built=delivery.apple_output(c,base,"surge5","ios")
        entry={"format":"conf","config":built["config"],"resources":built["resources"],
               "rule_ids":[],"nodes":built["nodes"],"retained_from":fresh}
        assert delivery.retain_conf(c,fresh,entry,base,"surge5",(),tid,"default",
                                    {tid:[{"through":fresh,"names":["first"]}]}) is None
        assert delivery.retain_conf(c,fresh,entry,base,"surge5",(),tid,"default",{}) is not None

def test_alias_generates_same_host_links_and_rejects_cross_origin(db,monkeypatch):
    origin="https://alternate.example:8443"
    monkeypatch.setitem(api.ORIGINS,"alternate.example:8443",origin)
    with TestClient(api.app,base_url=origin,headers={"X-Studio":"1"}) as h:
        body={"username":"owner","password":db}
        assert h.post("/api/login",json=body,headers={"Origin":api.ORIGIN}).status_code==403
        h.post("/api/login",json=body,headers={"Origin":origin}).raise_for_status()
        assert h.get("/api/subscription").json()["base"].startswith(origin+"/sub/")

def test_ordering_protects_final_group_members_and_source_sync(db):
    from studio import ordering
    tid="platform-ios-stash"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_batch",{"templates":[tid],"lines":["DOMAIN,a.example,DIRECT","DOMAIN,b.example,REJECT"]})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":sample_node("first")})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":sample_node("second")})
        rev=service.edit(c,"owner",rev,"native_rules",{"profile":"platform-ios","engine":"surge","content":"DOMAIN,a.example,DIRECT\nDOMAIN,b.example,REJECT"})
        _,w=s.workspace(c)
        w["sources"]={i:{"name":i} for i in ["one","two"]};w["resources"]={i:{"behavior":"domain","format":"yaml"} for i in ["one","two"]}
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
        for kind in ("sources","resources","rules","nodes","native"):
            previous,w=s.workspace(c);scope={"kind":kind}
            if kind in ("rules","nodes"):scope["template"]=tid
            if kind=="native":scope.update(profile="platform-ios",engine="surge")
            before=ordering.view(c,w,previous,**scope);ids=[i for i,_ in before["items"]];fixed=before["fixed"]
            new=[i for i in reversed(ids) if i not in fixed]+fixed
            body={**scope,"stamp":before["stamp"],"order":new}
            with pytest.raises(ValueError):ordering.save(c,"owner",{**body,"order":ids[:-1]})
            if fixed:
                with pytest.raises(ValueError,match="兜底"):ordering.save(c,"owner",{**body,"order":ids[::-1]})
            ordering.save(c,"owner",body)
            with pytest.raises(ValueError,match="列表已更新"):ordering.save(c,"owner",body)
            after,w=s.workspace(c);got=ordering.view(c,w,after,**scope)
            assert [i for i,_ in got["items"]]==new and after==previous+(kind not in ordering.DISPLAY)
        rev,w=s.workspace(c);cfg,_=cc.compile_template(w,w["templates"][tid])
        members=cfg["proxy-groups"][0]["proxies"]
        assert set(members)=={"first","second","DIRECT"} and members.index("first")<members.index("DIRECT")
        assert [n["name"] for n in cfg["proxies"]]==["second","first"]
        assert cfg["rules"][:2]==["DOMAIN,b.example,REJECT","DOMAIN,a.example,DIRECT"]


def test_remote_reference_order_changes_compiled_priority_only_in_its_template(db):
    from studio import ordering
    tid="platform-ios-stash"
    with s.tx(True) as c:
        rev,w=s.workspace(c);t=w["templates"][tid]
        for name in ("alpha","beta"):
            rev=service.edit(c,"owner",rev,"resource_bind",{"template":tid,"name":name,"behavior":"domain","format":"yaml","content":"payload: [example.org]"})
        rules=["RULE-SET,alpha,DIRECT","DOMAIN,keep.example,DIRECT","RULE-SET,beta,REJECT"]
        rev=service.edit(c,"owner",rev,"rule_batch",{"templates":[tid],"lines":rules})
        _,w=s.workspace(c);t=w["templates"][tid]
        untouched={k:v["order"][:] for k,v in w["templates"].items() if k!=tid}
        before=cc.compile_template(w,t)[0]["rules"]
        selected=ordering.view(c,w,rev,"rule-refs",template=tid)
        ids=[i for i,_ in selected["items"]]
        assert [v for _,v in selected["items"]]==rules[::2]
        args=dict(kind="rule-refs",template=tid,order=ids[::-1],stamp=selected["stamp"])
        ordering.save(c,"owner",args)
        with pytest.raises(ValueError,match="已更新"):ordering.save(c,"owner",args)
        _,w=s.workspace(c);after=cc.compile_template(w,w["templates"][tid])[0]["rules"]
        assert after==[rules[2] if line==rules[0] else rules[0] if line==rules[2] else line for line in before]
        assert after[-1].startswith("MATCH,") and untouched=={k:v["order"] for k,v in w["templates"].items() if k!=tid}


def test_repository_catalog_order_survives_changes_without_a_publication(db,monkeypatch):
    names=["c.yaml","b.yaml","a.yaml"]
    monkeypatch.setattr(api.rr,"catalog",lambda:{"files":names.copy()})
    headers={"Origin":api.ORIGIN,"X-Studio":"1"}
    with TestClient(api.app,base_url=api.ORIGIN,headers=headers) as h:
        h.post("/api/login",json={"username":"owner","password":db}).raise_for_status()
        def listing():return h.get("/api/rule-repo").json()["files"]
        def view():return h.get("/api/ordering",params={"kind":"repo-files"}).json()
        def save(info,order):return h.post("/api/ordering",json={"kind":"repo-files","order":order,"stamp":info["stamp"]})
        before=h.get("/api/state").json();v=view()
        assert listing()==sorted(names)
        save(v,names).raise_for_status()
        assert listing()==names
        assert save(v,names).is_error
        v=view();names.pop(1);names.append("d.yaml")
        assert save(v,["c.yaml","b.yaml","a.yaml"]).is_error
        assert listing()==["c.yaml","a.yaml","d.yaml"]
        after=h.get("/api/state").json()
        assert (before["revision"],before["live"])==(after["revision"],after["live"])


def test_manual_source_refresh_replaces_valid_shrink_and_preserves_data_on_failure(db,monkeypatch):
    from studio import sync
    with s.tx(True) as c:
        service.edit(c,"owner",1,"source_save",{"name":"provider","url":"https://example.org/list","group":"默认出口","scope":"policy","template":"platform-windows-mihomo"})
        key=next(iter(s.workspace(c)[1]["sources"]))
    def raw(names):return cc.dump({"proxies":[sample_node(name) for name in names]}).encode()
    content=raw([str(i) for i in range(25)]);monkeypatch.setattr(sync.fetch,"get",lambda *a:content)
    assert sync.refresh("source",key,"owner",manual=True)["nodes"]==25
    content=raw(["4","7"])
    with pytest.raises(ValueError,match="三分之一"):sync.refresh("source",key,"自动刷新")
    assert sync.refresh("source",key,"owner",manual=True)["nodes"]==2
    with s.tx() as c:
        rev,w=s.workspace(c)
        assert not service.summary(c)["sources"][0]["issue"]
        for t in w["templates"].values():
            assert [n["name"] for n in t["base"]["proxies"]]==["provider / 4","provider / 7"]
    content=b'proxies: []'
    with pytest.raises(ValueError,match="解析"):sync.refresh("source",key,"owner",manual=True)
    with s.tx() as c:
        assert (rev,w)==s.workspace(c)
        assert "解析" in service.summary(c)["sources"][0]["issue"]


def test_source_delete_cleans_pool_and_queues_other_sources_independently(db,monkeypatch):
    from studio import sync
    with s.tx(True) as c:
        rev=1
        for name in ("alpha","bravo","charlie"):
            rev=service.edit(c,"owner",rev,"source_save",{"name":name,"url":"https://example.org/"+name,"group":"默认出口","scope":"policy","template":"platform-windows-mihomo"})
        keys={v["name"]:k for k,v in s.workspace(c)[1]["sources"].items()}
    payload=cc.dump({"proxies":[sample_node("stable")]}).encode()
    monkeypatch.setattr(sync.fetch,"get",lambda *a:payload)
    for k in keys.values():sync.refresh("source",k,"owner",manual=True)
    with s.tx(True) as c:
        rev,w=s.workspace(c);tid="platform-windows-mihomo"
        rev=service.edit(c,"owner",rev,"rule_batch",{"templates":[tid],"lines":["DOMAIN,keep.example,alpha / stable"]})
    with pytest.raises(ValueError,match="规则直接指向"):
        with s.tx(True) as c:service.edit(c,"owner",rev,"source_remove",{"id":keys["alpha"]})
    with s.tx(True) as c:
        assert not c.execute("SELECT * FROM source_refresh_queue").fetchall()
        rev=service.edit(c,"owner",rev,"source_remove",{"id":keys["bravo"]})
        assert {x[0] for x in c.execute("SELECT id FROM source_refresh_queue")}=={keys["alpha"],keys["charlie"]}
        _,w=s.workspace(c)
        assert keys["bravo"] not in w["sources"] and not c.execute("SELECT 1 FROM checks WHERE key=?",(keys["bravo"],)).fetchone()
        for t in w["templates"].values():
            assert set(n["name"] for n in t["base"]["proxies"])=={"alpha / stable","charlie / stable"}
            assert all("bravo / stable" not in g.get("proxies",[]) for g in t["base"]["proxy-groups"])
    def upstream(url,*args):
        if url.endswith("charlie"):raise ValueError("来源返回 HTTP 403")
        return cc.dump({"proxies":[sample_node("stable"),sample_node("new")]}).encode()
    monkeypatch.setattr(sync.fetch,"get",upstream)
    sync.due();sync.due()
    with s.tx() as c:
        assert not c.execute("SELECT * FROM source_refresh_queue").fetchall()
        items={v["name"]:v for v in service.summary(c)["sources"]}
        assert "403" in items["charlie"]["issue"] and items["charlie"]["snapshot_count"]==1
        assert not items["alpha"]["issue"] and items["alpha"]["snapshot_count"]==2
        assert c.execute("SELECT release FROM live").fetchone()[0]==1
