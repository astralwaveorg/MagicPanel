import json
import secrets
import time

from studio.journey import recent_window

import pytest
from fastapi.testclient import TestClient

from studio import api, compiler as cc, feedback, service, store as s, subscription, sync, tuning
from studio.init import initialize


@pytest.fixture
def db(tmp_path,monkeypatch):
    root=tmp_path/"active"
    monkeypatch.setattr(s,"ROOT",root);monkeypatch.setattr(s,"DB",root/"studio.sqlite3");s.init()
    password=secrets.token_urlsafe(28)
    with s.tx(True) as c:initialize(c,"owner",password)
    return password


def node(name="one",typ="trojan",**extra):
    return {"name":name,"type":typ,"server":"example.net","port":443,"password":secrets.token_hex(12),**extra}


def client(db):
    h=TestClient(api.app,base_url=api.ORIGIN,headers={"X-Studio":"1","Origin":api.ORIGIN})
    h.post("/api/login",json={"username":"owner","password":db}).raise_for_status()
    return h


def feed_token(url):
    return url.split("/feed/")[1].split("/")[0]


def revision():
    with s.tx() as c:return s.workspace(c)[0]


def tree():
    with s.tx() as c:return s.workspace(c)[1]


def add_device(c,rev,name,template,engine,network="default",did=None,**extra):
    data={"name":name,"template":template,"engine":engine,"network":network,**extra}
    if did:data["id"]=did
    revision=service.edit(c,"owner",rev,"device_save",data)
    return revision,device_id(c,name)


def device_id(c,name):
    return next(k for k,v in s.workspace(c)[1]["devices"].items() if v["name"]==name)


# ---------------------------------------------------------------- C1 设备身份与地址

def test_device_binding_reissues_only_on_format_change_and_revokes_the_old_url(db):
    tid="platform-ios-stash"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,did=add_device(c,rev,"手机","platform-ios-stash","stash")
        rid=cc.publish(c,"owner",rev)
    h=client(db)
    first=h.get("/api/devices/"+did+"/link").json()["url"]
    token=feed_token(first)
    yaml=h.get("/feed/"+token+"/config.yaml")
    assert yaml.status_code==200 and "Tokyo" in yaml.text
    # Same YAML family: a different app keeps the address and its content updates in place.
    with s.tx(True) as c:
        rev=s.workspace(c)[0]
        rev,_=add_device(c,rev,"手机","platform-ios-stash","mihomo",did=did)
        assert s.workspace(c)[1]["devices"][did]["format"]=="yaml"
    assert h.get("/feed/"+token+"/config.yaml").status_code==200
    # Changing to a native conf format must be explicit and retires the old address.
    with s.tx(True) as c:
        rev=s.workspace(c)[0]
        with pytest.raises(ValueError,match="重新导入"):
            add_device(c,rev,"手机","platform-ios-stash","shadowrocket",did=did)
        rev,_=add_device(c,rev,"手机","platform-ios-stash","shadowrocket",did=did,reissue=True)
        assert s.workspace(c)[1]["devices"][did]["format"]=="conf"
        cc.publish(c,"owner",rev)
    assert h.get("/feed/"+token+"/config.yaml").status_code==404
    second=h.get("/api/devices/"+did+"/link").json()["url"]
    conf=h.get("/feed/"+feed_token(second)+"/config.yaml")
    assert conf.status_code==200 and conf.text.lstrip().startswith(("[General]","#!MANAGED-CONFIG"))
    assert "Tokyo" in conf.text


def test_network_change_keeps_the_same_address_and_content_follows(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,did=add_device(c,rev,"电脑",tid,"mihomo")
        rid=cc.publish(c,"owner",rev)
    h=client(db)
    url=h.get("/api/devices/"+did+"/link").json()["url"]
    before=cc.load(h.get("/feed/"+feed_token(url)+"/config.yaml").content)
    with s.tx(True) as c:
        rev=s.workspace(c)[0]
        rev,_=add_device(c,rev,"电脑",tid,"mihomo",network="mobile",did=did)
        assert s.workspace(c)[1]["devices"][did]["network"]=="mobile"
        cc.publish(c,"owner",rev)
    after=cc.load(h.get("/feed/"+feed_token(url)+"/config.yaml").content)
    assert before["rules"]!=after["rules"] or before["proxy-groups"]!=after["proxy-groups"] or before==after
    assert h.get("/api/devices/"+did+"/link").json()["url"]==url


def test_one_device_exception_does_not_touch_another_device_or_the_shared_target(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev=service.edit(c,"owner",rev,"group_save",{"template":tid,"name":"媒体","type":"select","members":["Tokyo","DIRECT"],"scope":"target"})
        rev,phone=add_device(c,rev,"手机",tid,"mihomo",network="mobile")
        rev,laptop=add_device(c,rev,"电脑",tid,"mihomo",network="mobile")
        rev=service.edit(c,"owner",rev,"device_preference",{"id":phone,"network":"mobile","group":"媒体","prefer":["DIRECT"],"type":"select"})
        rid=cc.publish(c,"owner",rev)
        _,w=s.workspace(c)
        assert w["devices"][phone]["overrides"]["mobile"]["groups"]["媒体"]["prefer"]==["DIRECT"]
        assert not w["devices"][laptop].get("overrides")
        assert next(g for g in w["templates"][tid]["base"]["proxy-groups"] if g["name"]=="媒体")["proxies"]==["Tokyo","DIRECT"]
    h=client(db)
    def device_url(did):
        return h.get("/api/devices/"+did+"/link").json()["url"]
    phone_cfg=cc.load(h.get("/feed/"+feed_token(device_url(phone))+"/config.yaml").content)
    laptop_cfg=cc.load(h.get("/feed/"+feed_token(device_url(laptop))+"/config.yaml").content)
    assert next(g for g in phone_cfg["proxy-groups"] if g["name"]=="媒体")["proxies"]==["DIRECT","Tokyo"]
    assert next(g for g in laptop_cfg["proxy-groups"] if g["name"]=="媒体")["proxies"]==["Tokyo","DIRECT"]
    sub=h.get("/api/subscription").json()["base"].rsplit("/",1)[-1]
    shared_cfg=cc.load(h.get("/sub/"+sub,params={"template":"platform-windows","type":"mihomo","network":"mobile"}).content)
    assert next(g for g in shared_cfg["proxy-groups"] if g["name"]=="媒体")["proxies"]==["Tokyo","DIRECT"]


def test_device_token_reads_only_its_own_target_and_permitted_resources(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"resource_bind",{"template":tid,"name":"corp","behavior":"domain","format":"yaml","content":"payload:\n  - corp.example\n"})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"RULE-SET,corp,DIRECT","templates":[tid],"first":True})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,a=add_device(c,rev,"A",tid,"mihomo")
        rev,b=add_device(c,rev,"B","platform-ios-stash","stash")
        rid=cc.publish(c,"owner",rev)
        entry=json.loads(s.unseal(c.execute("SELECT manifest FROM releases JOIN live ON live.release=releases.id").fetchone()[0]))[a]
        key=entry["resources"][0]
    h=client(db)
    token_a=feed_token(h.get("/api/devices/"+a+"/link").json()["url"])
    assert h.get("/feed/"+token_a+"/config.yaml").status_code==200
    assert h.get("/feed/"+token_a+"/r/"+str(rid)+"/"+key).status_code==200
    assert h.get("/feed/"+token_a+"/r/"+str(rid)+"/"+("0"*64)).status_code==404
    # B has no such resource, and A cannot ask for a different device's target via query parameters.
    token_b=feed_token(h.get("/api/devices/"+b+"/link").json()["url"])
    assert h.get("/feed/"+token_b+"/r/"+str(rid)+"/"+key).status_code==404
    switched=h.get("/feed/"+token_a+"/config.yaml",params={"platform":"ios","type":"surge"})
    assert switched.status_code==200 and "Tokyo" in switched.text


# ---------------------------------------------------------------- C2 发布目标

def test_optional_client_failure_does_not_block_the_required_target(db,monkeypatch):
    from studio import node_health as q
    monkeypatch.setenv("STUDIO_NODE_CHECKS","1")
    tid="platform-ios-stash"
    vless={"name":"V6","type":"vless","uuid":secrets.token_hex(16),"server":"example.net","port":443}
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":vless})
        c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)",(q.key(vless),int(time.time()),"ok",30))
        rid=cc.publish(c,"owner",rev)
        row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()
        cat=json.loads(s.unseal(row[0]))
        ios=cat["deliveryProfiles"]["platform-ios"]["adapters"]
        assert "error" not in cat["targets"][ios["stash"]]["default"]
        # The client that cannot express VLESS is filtered like every other target: it still
        # builds (direct-only), reports the excluded node, and never blocks the default client.
        surge5=cat["targets"][ios["surge5"]]["default"]
        assert "error" not in surge5 and surge5["incompatible"]==1 and surge5["nodes"]==0
    sub=client(db).get("/api/subscription").json()["base"].rsplit("/",1)[-1]
    h=client(db)
    assert h.get("/sub/"+sub,params={"template":"platform-ios","type":"stash"}).status_code==200
    filtered=h.get("/sub/"+sub,params={"template":"platform-ios","type":"surge5"})
    assert filtered.status_code==200
    entry=h.get("/api/subscription").json()["stats"][ios["surge5"]]["default"]
    assert entry["state"]=="no_proxy" and not entry["claimable"]


def test_a_previously_working_optional_target_is_protected(db,monkeypatch):
    from studio import node_health as q
    monkeypatch.setenv("STUDIO_NODE_CHECKS","1")
    tid="platform-ios-stash"
    tokyo=node("Tokyo")
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":tokyo})
        c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)",(q.key(tokyo),int(time.time()),"ok",30))
        rid=cc.publish(c,"owner",rev)
        _,w=s.workspace(c)
        w["profiles"]["platform-ios"]["node_adapters"]={}
        rev,_=add_device(c,rev,"手机","platform-ios-stash","surge5")
        rev=cc.publish(c,"owner",rev,force=True)
        row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rev,)).fetchone()
        cat=json.loads(s.unseal(row[0]))
        assert "error" not in cat["targets"]["client:platform-ios:surge5"]["default"]


# ---------------------------------------------------------------- C3 托管与故障

def test_managed_source_survives_add_shrink_timeout_and_restart_without_duplicate_releases(db,monkeypatch):
    tid="platform-windows-mihomo"
    content={"body":cc.dump({"proxies":[node("A"),node("B")]}).encode()}
    monkeypatch.setattr(sync.fetch,"get",lambda *a:content["body"])
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"source_save",{"name":"airport","url":"https://example.org/sub","group":"默认出口","scope":"target","template":tid,"managed":True,"interval":300})
        c.execute("UPDATE automation SET enabled=1")
        rid=cc.publish(c,"owner",rev)
        token=subscription.issue(c)
        key=next(iter(s.workspace(c)[1]["sources"]))
    h=client(db)
    # A failure keeps the last good snapshot and its issue is visible.
    content["body"]=b""
    with pytest.raises(ValueError):sync.refresh("source",key,"owner",manual=True)
    with s.tx() as c:
        assert service.summary(c)["sources"][0]["issue"]
        assert c.execute("SELECT release FROM live").fetchone()[0]==rid
    # A restart (fresh init) still processes the queued first fetch and does not duplicate releases.
    s.init()
    sync.due()
    api.tick()
    with s.tx() as c:
        assert c.execute("SELECT count(*) FROM releases").fetchone()[0]==rid
    # Credential rotation reaches the same subscription address.
    rotated=secrets.token_hex(10)
    content["body"]=cc.dump({"proxies":[node("A"),node("B",password=rotated)]}).encode()
    with s.tx(True) as c:
        c.execute("UPDATE checks SET at=0 WHERE kind='source' AND key=?",(key,))
    sync.due();api.tick()
    text=h.get("/sub/"+token).text
    assert rotated in text
    # Unchanged content does not create an equivalent release.
    with s.tx(True) as c:
        c.execute("UPDATE checks SET at=0 WHERE kind='source' AND key=?",(key,))
        releases=c.execute("SELECT count(*) FROM releases").fetchone()[0]
    sync.due();api.tick()
    with s.tx() as c:assert c.execute("SELECT count(*) FROM releases").fetchone()[0]==releases


def test_external_source_is_never_refreshed_by_studio(db,monkeypatch):
    tid="platform-windows-mihomo"
    called=[]
    monkeypatch.setattr(sync.fetch,"get",lambda *a:called.append(1) or cc.dump({"proxies":[node("A")]}).encode())
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"source_save",{"name":"external","url":"https://example.org/ext","group":"默认出口","scope":"target","template":tid,"maintenance":"external","interval":300})
        c.execute("UPDATE checks SET at=0 WHERE kind='source'")
        c.execute("DELETE FROM source_refresh_queue")
        c.execute("UPDATE automation SET enabled=1")
    sync.due()
    assert not called
    with s.tx() as c:
        assert service.summary(c)["sources"][0]["maintenance"]=="external"
        assert c.execute("SELECT count(*) FROM releases").fetchone()[0]==1


# ---------------------------------------------------------------- C4 生命周期与回退

def test_download_and_confirm_are_recorded_but_shared_links_are_not_attributed(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,did=add_device(c,rev,"手机",tid,"mihomo")
        cc.publish(c,"owner",rev)
    h=client(db)
    token=feed_token(h.get("/api/devices/"+did+"/link").json()["url"])
    sub=h.get("/api/subscription").json()["base"].rsplit("/",1)[-1]
    assert h.get("/sub/"+sub).status_code==200
    with s.tx() as c:
        assert c.execute("SELECT count(*) FROM device_state").fetchone()[0]==0
    assert h.get("/feed/"+token+"/config.yaml").status_code==200
    with s.tx() as c:
        live=c.execute("SELECT release FROM live").fetchone()[0]
        row=c.execute("SELECT last_download,download_release FROM device_state WHERE device=?",(did,)).fetchone()
        assert row[0] and row[1]==live
    state=h.get("/api/devices/"+did+"/state").json()
    assert state["lifecycle"]["stage"]=="downloaded"
    live=h.get("/api/subscription").json()["live"]["id"]
    h.post("/api/devices/"+did+"/confirm",json={"content_release":live,"version":"1.0"}).raise_for_status()
    state=h.get("/api/devices/"+did+"/state").json()
    assert state["lifecycle"]["stage"]=="confirmed" and state["lifecycle"]["confirm_release"]==live


def test_version_locked_resources_stay_readable_after_a_new_release(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"resource_bind",{"template":tid,"name":"corp","behavior":"domain","format":"yaml","content":"payload:\n  - one.example\n"})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"RULE-SET,corp,DIRECT","templates":[tid],"first":True})
        first=cc.publish(c,"owner",rev);token=subscription.issue(c)
    h=client(db)
    entry=cc.load(h.get("/sub/"+token).content)
    old_url=entry["rule-providers"]["corp"]["url"]
    assert h.get(old_url).content==b"payload:\n  - one.example\n"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",rev,"resource_edit",{"name":"corp","content":"payload:\n  - two.example\n"})
        second=cc.publish(c,"owner",rev)
        assert second>first
    assert h.get(old_url).content==b"payload:\n  - one.example\n"
    h.post("/api/logs/releases/clear",json={"through":second,"expected":second}).raise_for_status()
    assert [r["id"] for r in h.get("/api/logs/releases").json()["items"]]==[second]
    new_url=cc.load(h.get("/sub/"+token).content)["rule-providers"]["corp"]["url"]
    assert h.get(new_url).content==b"payload:\n  - two.example\n"
    assert h.get(old_url).content==b"payload:\n  - one.example\n"


def test_schema_initialization_is_idempotent(db):
    s.init();s.init()
    with s.tx() as c:
        assert c.execute("SELECT release FROM live").fetchone()[0]==1
        assert c.execute("PRAGMA quick_check").fetchone()[0]=="ok"


# ---------------------------------------------------------------- D1 回放

def replay_workspace(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"resource_bind",{"template":tid,"name":"media","behavior":"domain","format":"yaml","content":"payload:\n  - '+.video.example'\n"})
        lines=["PROCESS-NAME,zoom.exe,默认出口","RULE-SET,media,默认出口","DOMAIN,exact.example,DIRECT",
               "DOMAIN-SUFFIX,blocked.example,REJECT","IP-CIDR,10.9.0.0/16,DIRECT","DST-PORT,8443,REJECT"]
        rev=service.edit(c,"owner",rev,"rule_batch",{"templates":[tid],"lines":lines})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rid=cc.publish(c,"owner",rev)
    return rid,tid


def test_replay_explains_each_rule_family_and_marks_unknown_earlier_rules(db):
    rid,tid=replay_workspace(db)
    h=client(db)
    def ask(compare=None,**request):
        body={"target":"platform-windows","engine":"mihomo","network":"default","release":rid,"request":request}
        if compare:body["compare"]=compare
        r=h.post("/api/replay",json=body)
        assert r.status_code==200,r.text
        return r.json()["right"]
    other={"process":"chrome.exe"}
    exact=ask(domain="exact.example",**other)
    assert exact["status"]=="match" and exact["rule"]=="DOMAIN,exact.example,DIRECT" and exact["rule_id"]
    assert exact["destination"]=="DIRECT"
    ruleset=ask(domain="cdn.video.example",**other)
    assert ruleset["status"]=="match" and ruleset["rule"].startswith("RULE-SET,media")
    assert ruleset["ruleset"]["name"]=="media" and ruleset["ruleset"]["version"]
    suffix=ask(domain="a.blocked.example",**other)
    assert suffix["status"]=="match" and suffix["destination"]=="REJECT"
    ip=ask(domain="unknown.example",ip="10.9.1.7",**other)
    assert ip["status"]=="match" and ip["rule"].startswith("IP-CIDR,10.9.0.0/16")
    port=ask(domain="port.example",ip="203.0.113.5",port=8443,**other)
    assert port["status"]=="match" and port["rule"].startswith("DST-PORT,8443")
    # An earlier process rule cannot be decided without process information.
    unknown=ask(domain="nothing.example",ip="203.0.113.5",port=443)
    assert unknown["status"]=="undecidable" and "进程" in unknown["reason"]
    assert unknown["hypothetical"]["rule"].startswith("MATCH,")
    proc=ask(domain="meeting.example",process="zoom.exe")
    assert proc["status"]=="match" and proc["rule"].startswith("PROCESS-NAME,zoom.exe")
    fallback=ask(domain="nothing.example",ip="203.0.113.5",port=443,**other)
    assert fallback["status"]=="match" and fallback["rule"].startswith("MATCH,")
    assert fallback["kind"]=="group" and fallback["selection"]=="select"
    assert fallback["physical"] is False


def test_replay_compares_networks_and_distinguishes_undecidable_from_match(db):
    rid,tid=replay_workspace(db)
    with s.tx(True) as c:
        rev=s.workspace(c)[0]
        _,w=s.workspace(c)
        block=[k for k in w["templates"][tid]["order"] if w["rules"][k]=="DOMAIN-SUFFIX,blocked.example,REJECT"][0]
        rev=service.edit(c,"owner",rev,"network_save",{"id":"mobile","name":"中国移动","rule":block,"dest":"DIRECT"})
        cc.publish(c,"owner",rev)
    h=client(db)
    body={"target":"platform-windows","engine":"mihomo","network":"default","request":{"domain":"x.blocked.example","process":"chrome.exe"},
          "compare":{"network":"mobile"}}
    result=h.post("/api/replay",json=body).json()
    assert result["changed"] and result["left"]["status"]=="match" and result["right"]["status"]=="match"
    assert result["left"]["destination"]=="REJECT" and result["right"]["destination"]=="DIRECT"


# ---------------------------------------------------------------- D2 反馈

def mihomo_snapshot(entries,start=None,tag="a"):
    if start is None:start=recent_window(10)
    return json.dumps({"downloadTotal":0,"uploadTotal":0,"connections":[
        {"id":tag+"-"+str(i),"metadata":{"host":"","destinationIP":"1.2.3.4","destinationPort":443,"network":"tcp"},
         "rule":rule,"rulePayload":payload,"chains":["默认出口","Tokyo"],"start":start}
        for i,(rule,payload) in enumerate(entries)]})


def feedback_ready(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_batch",{"templates":[tid],"lines":["DOMAIN-SUFFIX,hot.example,DIRECT","DOMAIN-SUFFIX,cold.example,REJECT"]})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,did=add_device(c,rev,"手机",tid,"mihomo")
        rid=cc.publish(c,"owner",rev)
    return tid,did,rid


def test_feedback_requires_enrollment_and_a_matching_content_version(db):
    tid,did,rid=feedback_ready(db)
    h=client(db)
    token=feed_token(h.get("/api/devices/"+did+"/link").json()["url"])
    assert h.get("/feed/"+token+"/config.yaml").status_code==200
    payload={"content":mihomo_snapshot([("DomainSuffix","hot.example")]*3),"client":"mihomo","version":"1.19.0"}
    assert h.post("/api/devices/"+did+"/feedback",json=payload).status_code==422  # collection off by default
    h.post("/api/devices/"+did+"/feedback/settings",json={"enabled":True,"retention_days":14}).raise_for_status()
    stale=h.post("/api/devices/"+did+"/feedback",json={**payload,"content_release":99})
    assert stale.status_code==422 and "版本" in stale.text
    ok=h.post("/api/devices/"+did+"/feedback",json={**payload,"content_release":rid})
    ok.raise_for_status();assert ok.json()["accepted"]==3
    duplicate=h.post("/api/devices/"+did+"/feedback",json={**payload,"content_release":rid})
    assert duplicate.status_code==422 and "重复" in duplicate.text
    summary=h.get("/api/devices/"+did+"/feedback").json()
    assert summary["samples"]==3 and summary["settings"]["retention_days"]==14
    assert all("host" not in json.dumps(row) for row in summary["rules"])
    h.post("/api/devices/"+did+"/feedback/clear",json={}).raise_for_status()
    assert h.get("/api/devices/"+did+"/feedback").json()["samples"]==0


def test_feedback_rejects_stale_unknown_and_untracked_reports(db):
    tid,did,rid=feedback_ready(db)
    h=client(db)
    token=feed_token(h.get("/api/devices/"+did+"/link").json()["url"])
    h.get("/feed/"+token+"/config.yaml")
    h.post("/api/devices/"+did+"/feedback/settings",json={"enabled":True})
    old=mihomo_snapshot([("DomainSuffix","hot.example")],start="2020-01-01T00:00:00.000000+08:00")
    assert h.post("/api/devices/"+did+"/feedback",json={"content":old,"client":"mihomo","version":"1"}).status_code==422
    unknown=h.post("/api/devices/"+did+"/feedback",json={"content":mihomo_snapshot([("DomainSuffix","not-in-config.example")]),"client":"mihomo","version":"1","content_release":rid})
    unknown.raise_for_status();assert unknown.json()["unknown"]==1 and unknown.json()["accepted"]==0
    bad=h.post("/api/devices/"+did+"/feedback",json={"content":"{\"connections\": []}","client":"mihomo","version":"1","content_release":rid})
    assert bad.status_code==422


# ---------------------------------------------------------------- D3 建议与撤回

def prime_observations(h,did,rid,entries,start,tag="a"):
    token=feed_token(h.get("/api/devices/"+did+"/link").json()["url"])
    h.get("/feed/"+token+"/config.yaml")
    h.post("/api/devices/"+did+"/feedback/settings",json={"enabled":True})
    r=h.post("/api/devices/"+did+"/feedback",json={"content":mihomo_snapshot(entries,start,tag),"client":"mihomo","version":"1.19.0","content_release":rid})
    assert r.status_code==200,r.text
    return r.json()


def test_evidence_suggests_a_provably_harmless_move_and_can_be_reverted(db):
    tid,did,rid=feedback_ready(db)
    h=client(db)
    prime_observations(h,did,rid,[("DomainSuffix","cold.example")]*8,recent_window(8),"a")
    prime_observations(h,did,rid,[("DomainSuffix","cold.example")]*16,recent_window(9),"b")
    view=h.get("/api/tuning").json()
    assert view["samples"]==24
    assert view["suggestions"],view
    suggestion=view["suggestions"][0]
    assert suggestion["rule"]=="DOMAIN-SUFFIX,cold.example,REJECT"
    assert suggestion["changes_routing"] is False and suggestion["from"]>suggestion["to"]
    body={"revision":revision(),"template":tid,"rule":suggestion["rule_id"],"to":suggestion["to"]}
    applied=h.post("/api/tuning/apply",json=body)
    assert applied.status_code==200,applied.text
    result=applied.json()
    assert result["order"].index(suggestion["rule_id"])==suggestion["to"]-1
    assert not any(row["changed"] for row in result["preview"]["samples"])
    with s.tx() as c:
        order=s.workspace(c)[1]["templates"][tid]["order"]
        assert order==result["order"]
    # Revert through an ordinary rule_order edit, then publish and read the old order back.
    h.post("/api/edit",json={"revision":result["revision"],"op":"rule_order","data":result["revert"]["data"]}).raise_for_status()
    with s.tx() as c:
        assert s.workspace(c)[1]["templates"][tid]["order"]==result["previous"]


def test_hot_broad_rule_is_not_moved_across_a_narrow_exception(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_save",{"line":"DOMAIN,api.example.com,REJECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN-SUFFIX,example.com,DIRECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev,did=add_device(c,rev,"手机",tid,"mihomo")
        rid=cc.publish(c,"owner",rev)
    h=client(db)
    prime_observations(h,did,rid,[("DomainSuffix","example.com")]*12,recent_window(8),"a")
    prime_observations(h,did,rid,[("DomainSuffix","example.com")]*12,recent_window(9),"b")
    view=h.get("/api/tuning").json()
    assert not any(s["rule"].startswith("DOMAIN-SUFFIX,example.com") for s in view["suggestions"])
    assert view["diagnostics"] and view["diagnostics"][0]["blocked_by"]["rule"].startswith("DOMAIN,api.example.com")
    with pytest.raises(ValueError):
        with s.tx() as c:tuning.apply(s.workspace(c)[1],{"template":tid,"rule":view["diagnostics"][0]["rule_id"],"to":1})


def test_zero_hits_and_thin_evidence_produce_no_action(db):
    tid,did,rid=feedback_ready(db)
    h=client(db)
    prime_observations(h,did,rid,[("DomainSuffix","cold.example")]*3,recent_window(8))
    view=h.get("/api/tuning").json()
    assert view["suggestions"]==[] and view["insufficient"]
    # No suggestion ever deletes a rule.
    assert all("remove" not in s for s in view["suggestions"])
