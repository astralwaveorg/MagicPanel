import json
import pytest
from studio import compiler,service,store as s,sync
from studio.tests.test_devices import db,client

T="platform-windows-mihomo"

def edit(op,data):
    with s.tx(True) as c:return service.edit(c,"owner",s.workspace(c)[0],op,data)

def node(name):
    return dict(name=name,type="trojan",server="example.net",port=443,password="sample")

def test_provider_groups_follow_snapshots_and_keep_manual_nodes(db,monkeypatch):
    h=client(db);url="https://provider.invalid/sub?token=test-only"
    edit("source_save",dict(id="airport",name="示例机场",url=url,udp="off"))
    assert url not in h.get("/api/state").text
    res=h.get("/api/sources/airport/settings");assert res.json()=={"url":url} and "no-store" in res.headers["cache-control"]
    edit("node_group_save",dict(template=T,name="香港",type="url-test",source="airport",pattern="HK|香港"))
    edit("pool_nodes",dict(nodes=[node("自建HK")]))
    source=[node("HK 01"),node("US 01")]
    monkeypatch.setattr(sync.fetch,"get",lambda *a:json.dumps({"proxies":source}).encode())
    assert sync.refresh("source","airport","owner")["nodes"]==2
    with s.tx() as c:
        _,w=s.workspace(c)
        for t in w["templates"].values():
            g=next(g for g in t["base"]["proxy-groups"] if g["name"]=="香港")
            assert g["proxies"]==["HK 01"]
            assert [n["udp"] for n in t["base"]["proxies"] if n["name"] in ("HK 01","US 01")]==[False,False]
    rows=h.get("/api/inventory/pool").json()["nodes"]
    assert {(x["name"],x["source"]) for x in rows}=={("自建HK",""),("HK 01","示例机场"),("US 01","示例机场")}
    assert "password" not in str(rows)
    edit("group_save",dict(template=T,scope="policy",name="会议",type="select",members=["香港"]))
    with pytest.raises(ValueError,match="引用"):edit("group_remove",dict(template=T,name="香港"))
    source.pop(0);sync.refresh("source","airport","owner")
    edit("profile_copy",{"from":"platform-windows","name":"旅行"})
    with s.tx() as c:
        _,w=s.workspace(c)
        assert all(next(g for g in t["base"]["proxy-groups"] if g["name"]=="香港")["proxies"]==["REJECT"] for t in w["templates"].values())
        assert all(any(n["name"]=="自建HK" for n in t["base"]["proxies"]) for t in w["templates"].values())
    source.clear()
    with pytest.raises(ValueError):sync.refresh("source","airport","owner")
    assert len(h.get("/api/inventory/pool").json()["nodes"])==2
    with s.tx(True) as c:c.execute("UPDATE account_roles SET role='reader' WHERE name='owner'")
    assert h.get("/api/sources/airport/settings").status_code==403
    assert h.get("/api/inventory/pool").status_code==200

def test_saved_configuration_is_a_revocable_live_address(db):
    h=client(db)
    shared=h.get("/api/subscription").json()["base"]
    args=dict(label="旅途",pid="platform-windows",app="verge",engine="mihomo",network="default",name="旅途",nodes=False,sorted=False,scv="inherit",tfo="inherit")
    rid=h.post("/api/config-presets",json=args).json()["id"]
    uri=h.get("/api/config-presets").json()["items"][0]["url"]
    assert shared not in uri and h.get(uri).status_code==503
    rev=edit("intent_save",{"mode":"direct"})
    with s.tx(True) as c:compiler.publish(c,"owner",rev,force=True)
    assert h.get(uri).status_code==200
    res=h.post("/api/config-presets",json={**args,"id":rid,"network":"mobile"})
    assert res.status_code==200 and h.get("/api/config-presets").json()["items"][0]["url"]==uri
    assert h.get(uri).content==h.get(shared+"?type=mihomo&platform=windows&network=mobile&name=旅途").content
    assert h.post("/api/config-presets",json={**args,"id":rid,"nodes":True}).status_code==422
    assert h.get(uri+"?network=default").status_code==422
    h.post("/api/subscription/rotate",json={}).raise_for_status();assert h.get(uri).status_code==200
    h.post("/api/config-presets",json={"delete":True,"id":rid}).raise_for_status()
    assert h.get(uri).status_code==404

def test_manual_pool_edit_and_delete_reach_every_projection(db):
    edit("pool_nodes",dict(nodes=[node("home")]))
    with s.tx() as c:
        _,w=s.workspace(c);nid=w["templates"][T]["identity"]["node"]["home"]["id"]
    edit("node_change",dict(template=T,id=nid,action="replace",scope="pool",node=node("moved")))
    edit("profile_copy",{"from":"platform-ios","name":"备用"})
    with s.tx() as c:
        _,w=s.workspace(c);assert [r["node"]["name"] for r in w["manual_pool"].values()]==["moved"]
        assert all("moved" in t["identity"]["node"] for t in w["templates"].values())
    edit("node_change",dict(template=T,id=nid,action="remove",scope="pool",detach_groups=True))
    with s.tx() as c:
        _,w=s.workspace(c);assert not w["manual_pool"] and all("moved" not in t["identity"]["node"] for t in w["templates"].values())


def test_rule_care_protects_device_overrides_and_reused_ids(db):
    from studio import rule_equiv
    with s.tx() as c:
        _,w=s.workspace(c);t=w["templates"][T]
        w["rules"].update(a="DOMAIN,example.org,DIRECT",b="DOMAIN,example.org,DIRECT")
        t["order"]=["a","b",t["order"][-1]]
        assert rule_equiv.removable(w,T)==["b"]
        w["devices"]["travel"]={"template":T,"overrides":{"mobile":{"rules":{"first":["b"],"targets":{"b":"REJECT"}}}}}
        assert not rule_equiv.removable(w,T)
        t["order"]=["a","a",t["order"][-1]]
        assert not rule_equiv.removable(w,T)


def test_classic_clash_only_offers_a_conservative_subset():
    from studio.node_lists import classic
    assert classic(node("TLS"))
    assert not classic({**node("new"),"type":"hysteria2"})
    assert not classic({**node("pin"),"fingerprint":"ab"*32})

def test_imported_airport_changes_owner_only_after_a_good_refresh(db,monkeypatch):
    edit("source_save",dict(id="legacy",name="Old",url="https://provider.invalid/feed",template=T,group="默认出口",scope="target"))
    data=[node("one")];monkeypatch.setattr(sync.fetch,"get",lambda *args:compiler.dump({"proxies":data}).encode())
    sync.refresh("source","legacy","owner")
    with s.tx(True) as c:
        _,w=s.workspace(c);w["origin_build"]=5;c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
    data.clear()
    with pytest.raises(ValueError):sync.refresh("source","legacy","owner")
    with s.tx() as c:assert s.workspace(c)[1]["sources"]["legacy"]["scope"]=="target"
    data.extend([node("one"),node("two")]);sync.refresh("source","legacy","owner")
    with s.tx() as c:
        _,w=s.workspace(c)
        assert w["sources"]["legacy"]["scope"]=="pool"
        for t in w["templates"].values():assert "two" in t["identity"]["node"]
        assert "two" not in w["templates"][T]["base"]["proxy-groups"][0]["proxies"]

def test_clean_rebuild_discards_old_labels_keeps_conditions_and_is_atomic(db,monkeypatch):
    from studio import rebuild
    edit("source_save",dict(id="source",name="机场",url="https://provider.invalid/feed",template=T,group="默认出口",scope="target"))
    monkeypatch.setattr(sync.fetch,"get",lambda *a:compiler.dump({"proxies":[node("HK 01")]}).encode())
    sync.refresh("source","source","owner")
    edit("rule_save",dict(line="DOMAIN,private.example,REJECT",templates=[T],first=True))
    with s.tx(True) as c:
        rev,_=s.workspace(c);before=c.execute("SELECT release FROM live").fetchone()[0]
        c.execute("SAVEPOINT rehearsal");trial=rebuild.run(c,rev)
        assert trial["outputs"]==68
        c.execute("ROLLBACK TO rehearsal")
        assert s.workspace(c)[0]==rev and c.execute("SELECT release FROM live").fetchone()[0]==before
        result=rebuild.run(c,rev);assert rebuild.run(c,rev)["already"]
        w=s.workspace(c)[1];t=w["templates"][T]
        assert "origin_build" not in w and not w["devices"] and "legacy_route" not in w["sources"]["source"]
        assert "DOMAIN,private.example,REJECT" in w["rules"].values()
        assert [n["name"] for n in t["base"]["proxies"]]==["HK 01"] and t["node_groups"]["香港节点"]["pattern"]
        assert w["sources"]["source"]["url"]=="https://provider.invalid/feed"
        assert c.execute("SELECT release FROM live").fetchone()[0]==result["release"]!=before


def test_pool_disambiguates_only_real_collisions_across_engines(db,monkeypatch):
    data=[node("HK"),node("A")];monkeypatch.setattr(sync.fetch,"get",lambda *a:compiler.dump({"proxies":data}).encode())
    for id,name in (("first","甲机场"),("second","乙机场")):
        edit("source_save",dict(id=id,name=name,url="https://provider.invalid/feed"))
        sync.refresh("source",id,"owner")
        data=[node("HK"),node("B")]
    for _ in range(2):
        sync.refresh("source","second","owner")
        with s.tx() as c:
            w=s.workspace(c)[1]
            assert w["sources"]["first"]["raw_names"]=={"HK":"HK","A":"A"}
            assert w["sources"]["second"]["raw_names"]=={"HK":"HK · 乙机场","B":"B"}
            for t in w["templates"].values():assert set(t["identity"]["node"])=={"A","B","HK","HK · 乙机场"}
    edit("source_detach",dict(id="second"))
    edit("profile_copy",{"from":"platform-ios","name":"新模板"})
    with s.tx() as c:assert {v["node"]["name"] for v in s.workspace(c)[1]["manual_pool"].values()}=={"HK · 乙机场","B"}


def test_nested_empty_default_does_not_advertise_an_unrelated_proxy():
    from studio import intent
    cfg={"rules":["MATCH,默认出口"],"proxies":[node("专用")],"proxy-groups":[{"name":"默认出口","type":"select","proxies":["公共节点","专用"]},{"name":"公共节点","type":"select","proxies":["REJECT"]}]}
    status=lambda:intent.readiness({"nodes":1,"egress":intent.describe_egress(cfg)},{"mode":"proxy"})
    assert not status()["claimable"]
    cfg["proxy-groups"][1]["proxies"]=["专用"]
    assert status()["claimable"]


def test_new_pool_qualifies_individual_nodes_without_accepting_pending(db):
    import time
    from studio import node_health as q
    ok=node("ready");pending={**node("pending"),"port":12345}
    edit("pool_nodes",dict(nodes=[ok,pending]))
    with s.tx(True) as c:
        w=s.workspace(c)[1];assert w["workspace_generation"]==3
        with pytest.raises(q.AwaitingChecks):q.decision(c,w)
        c.execute("INSERT INTO node_checks VALUES(?,?,?,?)",(q.key(ok),int(time.time()),"ok",12))
        good,_=q.decision(c,w);assert good=={q.key(ok)} and q.key(pending) not in good
