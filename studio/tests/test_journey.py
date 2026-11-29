import json
import secrets
import time

import pytest
from fastapi.testclient import TestClient

from studio import api, assistant, compiler as cc, intent, service, store as s, subscription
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


def download(h,token,tid,network="default"):
    profile,engine=tid.rsplit("-",1)
    r=h.get("/sub/"+token,params={"template":profile,"type":engine,"network":network})
    assert r.status_code==200,r.text
    return r


# ---------------------------------------------------------------- A1 规则去重

def test_dedupe_refuses_rules_whose_effective_meaning_differs(db):
    from studio import rule_equiv
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_save",{"line":"DOMAIN,api.example.com,DIRECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,api.example.com,DIRECT","templates":[tid],"first":False})
        _,w=s.workspace(c)
        ids=[k for k in w["templates"][tid]["order"] if w["rules"][k]=="DOMAIN,api.example.com,DIRECT"]
        first,second=ids
        rev=service.edit(c,"owner",rev,"network_save",{"id":"mobile","name":"中国移动","first":[second],"rule":second,"dest":"REJECT"})
        _,w=s.workspace(c)
        report={row["id"]:row for row in rule_equiv.report(w,tid)}
        assert not report[second]["removable"] and any("线路" in d for d in report[second]["detail"])
        proposal=assistant.proposal("optimize","",w,tid)
        assert "op" not in proposal and proposal["duplicates"]
        assert proposal["facts"]["可证明等价的重复数"]==0
        with pytest.raises(ValueError,match="无法证明"):
            service.edit(c,"owner",rev,"rule_dedupe",{"template":tid,"remove":[second]})
        assert s.workspace(c)[0]==rev
        rid=cc.publish(c,"owner",rev);token=subscription.issue(c)
    h=client(db)
    cfg=cc.load(download(h,token,tid,"mobile").content)
    assert cfg["rules"][0]=="DOMAIN,api.example.com,REJECT"
    assert "DOMAIN,api.example.com,DIRECT" in cfg["rules"]


def test_dedupe_refuses_when_the_first_copy_is_disabled(db):
    from studio import rule_equiv
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_save",{"line":"DOMAIN,off.example,DIRECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,off.example,DIRECT","templates":[tid],"first":False})
        _,w=s.workspace(c)
        first,second=[k for k in w["templates"][tid]["order"] if w["rules"][k]=="DOMAIN,off.example,DIRECT"]
        rev=service.edit(c,"owner",rev,"rule_toggle",{"id":first,"enabled":False})
        _,w=s.workspace(c)
        assert not rule_equiv.report(w,tid)[0]["removable"]
        with pytest.raises(ValueError):service.edit(c,"owner",rev,"rule_dedupe",{"template":tid,"remove":[second]})


def test_dedupe_refuses_when_a_resolved_condition_differs(db):
    from studio import rule_equiv
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_save",{"line":"DOMAIN,same.example,DIRECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,same.example,DIRECT","templates":[tid],"first":False})
        _,w=s.workspace(c)
        first,second=[k for k in w["templates"][tid]["order"] if w["rules"][k]=="DOMAIN,same.example,DIRECT"]
        w["templates"][tid].setdefault("resolved_rules",{})[second]="DOMAIN,other.example,REJECT"
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
        assert not rule_equiv.report(w,tid)[0]["removable"]
        with pytest.raises(ValueError):service.edit(c,"owner",rev,"rule_dedupe",{"template":tid,"remove":[second]})


def test_dedupe_applies_only_to_provably_shadowed_rules_and_survives_publish(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_batch",{"templates":[tid],"lines":["DOMAIN,narrow.example,DIRECT","DOMAIN-SUFFIX,wide.example,REJECT"]})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,dup.example,REJECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,dup.example,REJECT","templates":[tid],"first":False})
        rid=cc.publish(c,"owner",rev);token=subscription.issue(c)
    h=client(db)
    before=cc.load(download(h,token,tid).content)["rules"]
    with s.tx(True) as c:
        _,w=s.workspace(c)
        proposal=assistant.proposal("optimize","",w,tid)
        assert proposal["op"]=="rule_dedupe" and len(proposal["data"]["remove"])==1
        removed=proposal["data"]["remove"][0]
        rev=s.workspace(c)[0]
        rev=service.edit(c,"owner",rev,"rule_dedupe",proposal["data"])
        assert removed not in s.workspace(c)[1]["templates"][tid]["order"]
        rid=cc.publish(c,"owner",rev)
    after=cc.load(download(h,token,tid).content)["rules"]
    assert before.count("DOMAIN,dup.example,REJECT")==2 and after.count("DOMAIN,dup.example,REJECT")==1
    assert [line for line in before if line!="DOMAIN,dup.example,REJECT"]==[line for line in after if line!="DOMAIN,dup.example,REJECT"]
    # A legal manual reorder still works after the dedupe.
    with s.tx(True) as c:
        _,w=s.workspace(c);rev=s.workspace(c)[0]
        order=list(reversed(w["templates"][tid]["order"]))
        order=[x for x in order if not w["rules"][x].startswith("MATCH,")]+[x for x in order if w["rules"][x].startswith("MATCH,")]
        service.edit(c,"owner",rev,"rule_order",{"template":tid,"order":order})
        assert s.workspace(c)[0]==rev+1


# ---------------------------------------------------------------- A3 顺序差异

def test_preview_reports_positions_and_sample_changes_for_a_pure_reorder(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_save",{"line":"DOMAIN-SUFFIX,example.com,REJECT","templates":[tid],"first":False})
        rev=service.edit(c,"owner",rev,"rule_save",{"line":"DOMAIN,api.example.com,DIRECT","templates":[tid],"first":False})
        rid=cc.publish(c,"owner",rev)
        _,w=s.workspace(c)
        order=w["templates"][tid]["order"]
        swapped=order[:]
        a,b=order[0],order[1]
        swapped[0],swapped[1]=b,a
        rev=service.edit(c,"owner",rev,"rule_order",{"template":tid,"order":swapped})
    h=client(db)
    preview=h.get("/api/preview/"+tid,params={"network":"default"}).json()
    assert preview["added"]==[] and preview["removed"]==[] and preview["order_changed"]
    moved={row["line"]:row for row in preview["moved"]}
    assert moved["DOMAIN,api.example.com,DIRECT"]["from"]==2 and moved["DOMAIN,api.example.com,DIRECT"]["to"]==1
    sample=next(x for x in preview["samples"] if x.get("domain")=="api.example.com")
    assert sample["before"]["line"].startswith("DOMAIN-SUFFIX") and sample["after"]["line"].startswith("DOMAIN,")
    assert sample["changed"] and preview["fallback"]["before"].startswith("MATCH,")
    assert preview["fallback"]["after"]==preview["fallback"]["before"]
    assert preview["scope"]["kind"]=="matching"


def test_batch_relative_order_and_stale_draft_conflict_stay_enforced(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_batch",{"templates":[tid],"lines":["DOMAIN,one.example,DIRECT","DOMAIN,two.example,DIRECT"]})
        with pytest.raises(ValueError):service.edit(c,"owner",rev-1,"rule_order",{"template":tid,"order":[]})
        _,w=s.workspace(c)
        order=w["templates"][tid]["order"]
        assert w["rules"][order[0]]=="DOMAIN,one.example,DIRECT" and w["rules"][order[1]]=="DOMAIN,two.example,DIRECT"
        with pytest.raises(ValueError,match="兜底"):service.edit(c,"owner",rev,"rule_batch",{"templates":[tid],"lines":["MATCH,DIRECT"]})


# ---------------------------------------------------------------- A4 初始出口

def test_first_source_snapshot_becomes_the_default_exit(db,monkeypatch):
    from studio import sync
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"source_save",{"name":"airport","url":"https://example.org/sub","group":"默认出口","scope":"target","template":tid})
        key=next(iter(s.workspace(c)[1]["sources"]))
    monkeypatch.setattr(sync.fetch,"get",lambda *a:cc.dump({"proxies":[node("Tokyo")]}).encode())
    assert sync.refresh("source",key,"owner",manual=True)["nodes"]==1
    with s.tx(True) as c:
        rev,w=s.workspace(c)
        group=next(g for g in w["templates"][tid]["base"]["proxy-groups"] if g["name"]=="默认出口")
        assert group["proxies"]==["airport / Tokyo","DIRECT"]
        rid=cc.publish(c,"owner",rev);token=subscription.issue(c)
    h=client(db)
    cfg=cc.load(download(h,token,tid).content)
    assert cfg["proxy-groups"][0]["proxies"]==["airport / Tokyo","DIRECT"]
    stats=h.get("/api/subscription").json()["stats"][tid]["default"]
    assert stats["state"]=="ready" and stats["claimable"] and stats["egress"]["first"]=="airport / Tokyo"


def test_empty_workspace_is_not_proxy_ready_but_direct_intent_is_claimable(db):
    h=client(db)
    stats=h.get("/api/subscription").json()["stats"]
    entry=stats["platform-windows-mihomo"]["default"]
    assert entry["state"]=="no_proxy" and entry["claimable"] is False and entry["nodes"]==0
    with s.tx(True) as c:
        rev=s.workspace(c)[0]
        intent.save(s.workspace(c)[1],{"mode":"direct"})
        rev=service.edit(c,"owner",rev,"intent_save",{"mode":"direct"})
        cc.publish(c,"owner",rev)
    entry=h.get("/api/subscription").json()["stats"]["platform-windows-mihomo"]["default"]
    assert entry["state"]=="direct" and entry["claimable"]
    cfg=cc.load(download(h,subscription_token(h),"platform-windows-mihomo","mobile").content)
    assert cfg["rules"][-1]=="MATCH,默认出口"
    assert cfg["proxy-groups"][0]["proxies"]==["DIRECT"]


def subscription_token(h):
    return h.get("/api/subscription").json()["base"].rsplit("/",1)[-1]


# ---------------------------------------------------------------- B2 合理默认值

def test_intent_compiles_explainable_direct_proxy_and_reject_samples(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"rule_batch",{"templates":[tid],"lines":["DOMAIN,internal.example,DIRECT","DOMAIN,blocked.example,REJECT"]})
        rev=service.edit(c,"owner",rev,"node_add",{"template":tid,"group":"默认出口","node":node("Tokyo")})
        rev=service.edit(c,"owner",rev,"intent_save",{"mode":"split","business":[
            {"name":"会议","domains":["meet.example"],"process":["Zoom"],"must":True},
            {"name":"视频","domains":["video.example"],"must":False}]})
        _,w=s.workspace(c)
        plan=intent.plan(w,tid,"default")
        assert plan["mode"]=="split"
        assert plan["default"]["first"]=="Tokyo" and "DIRECT" in plan["default"]["members"]
        meeting=next(b for b in plan["business"] if b["name"]=="会议")
        assert meeting["members"]==["Tokyo"]  # must-proxy never silently falls back to DIRECT
        video=next(b for b in plan["business"] if b["name"]=="视频")
        assert video["members"]==["Tokyo","DIRECT"]
        sample=meeting["samples"][0]
        assert sample["result"]["destination"]=="会议" and sample["result"]["egress"]==["Tokyo"]
        assert plan["examples"]["direct"] and plan["examples"]["reject"] and plan["examples"]["proxy"]
        rev=cc.publish(c,"owner",rev)
    h=client(db)
    cfg=cc.load(download(h,subscription_token(h),tid).content)
    rules=cfg["rules"]
    assert rules[0]=="PROCESS-NAME,Zoom,会议" and "DOMAIN-SUFFIX,meet.example,会议" in rules
    assert rules.index("PROCESS-NAME,Zoom,会议")<rules.index("DOMAIN-SUFFIX,meet.example,会议")
    groups={g["name"]:g for g in cfg["proxy-groups"]}
    assert groups["会议"]["proxies"]==["Tokyo"] and groups["视频"]["proxies"]==["Tokyo","DIRECT"]


def test_must_proxy_business_rejects_instead_of_going_direct_without_nodes(db):
    tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"intent_save",{"mode":"split","business":[{"name":"会议","domains":["meet.example"],"must":True}]})
        _,w=s.workspace(c)
        plan=intent.plan(w,tid,"default")
        meeting=plan["business"][0]
        assert meeting["members"]==["REJECT"]
        # The group has no DIRECT candidate, so the business cannot quietly bypass the proxy requirement.
        assert "DIRECT" not in meeting["members"]
        rev=cc.publish(c,"owner",rev)


def test_business_process_rule_is_reported_unsupported_where_it_cannot_run(db):
    tid="platform-ios-stash"
    with s.tx(True) as c:
        rev=service.edit(c,"owner",1,"intent_save",{"mode":"split","business":[{"name":"会议","domains":["meet.example"],"process":["Zoom"],"must":True}]})
        _,w=s.workspace(c)
        assert "PROCESS-NAME" not in "\n".join(w["rules"].get(rid,"") for rid in w["templates"][tid]["order"])
        plan=intent.plan(w,tid,"default")
        assert plan["business"][0]["unsupported"]


# ---------------------------------------------------------------- A2 托管值往返

def test_managed_resource_setting_survives_an_unchanged_save(db):
    tid="platform-windows-mihomo"
    h=client(db)
    def resources():return {row["name"]:row for row in h.get("/api/state").json()["resources"]}
    create={"template":tid,"name":"daily","format":"yaml","behavior":"domain","url":"https://example.org/rules.yaml",
            "content":"payload:\n  - one.example\n","managed":True}
    h.post("/api/edit",json={"revision":1,"op":"resource_bind","data":create}).raise_for_status()
    assert resources()["daily"]["managed"] is True
    # Reopening the settings and saving without changes passes an empty URL, as the form does.
    h.post("/api/edit",json={"revision":2,"op":"resource_bind","data":{**create,"url":"","managed":True}}).raise_for_status()
    assert resources()["daily"]["managed"] is True
    assert resources()["daily"]["maintenance"]=="studio"
    # Explicitly closing the switch is the only way to stop refreshing.
    h.post("/api/edit",json={"revision":3,"op":"resource_bind","data":{**create,"url":"","managed":False}}).raise_for_status()
    assert resources()["daily"]["managed"] is False
    # Editing the body is a deliberate conversion into a local snapshot and says so.
    h.post("/api/edit",json={"revision":4,"op":"resource_bind","data":{**create,"url":"","managed":True}}).raise_for_status()
    h.post("/api/edit",json={"revision":5,"op":"resource_edit","data":{"name":"daily","content":"payload:\n  - two.example\n"}}).raise_for_status()
    row=resources()["daily"]
    assert row["managed"] is False and row["kind"]=="inline" and row["remote"] is False
