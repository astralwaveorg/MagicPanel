import secrets
import time
import pytest

from studio import compiler as cc, node_health as q, node_probe, store as s, service, subscription
from studio.init import initialize

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(s,"ROOT",tmp_path);monkeypatch.setattr(s,"DB",tmp_path/"db");s.init()
    monkeypatch.setenv("STUDIO_NODE_CHECKS","1")
    with s.tx(True) as c:initialize(c,"qa",secrets.token_hex(16))

def node(name,typ="trojan",**v):
    return dict(name=name,type=typ,port=443,server="example.net",password=secrets.token_hex(12),**v)

def record(c,n,state,age=0):
    c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)",(q.key(n),int(time.time())-age,state,30 if state=="ok" else 0))

def test_gate_checks_every_engine_rules_order_and_rotated_secret(db):
    healthy=node("Working");dead=node("Offline")
    vless={"name":"V6","type":"vless","uuid":secrets.token_hex(16),"server":"example.net","port":443}
    with s.tx(True) as c:
        rev=service.edit(c,"qa",1,"policy_nodes",dict(policy="default",group="默认出口",variants={e:[healthy,dead,vless] for e in ("stash","mihomo")}))
        tids=list(s.workspace(c)[1]["templates"])
        rev=service.edit(c,"qa",rev,"rule_batch",dict(templates=tids,lines=["DOMAIN,private.example,Offline","DOMAIN,other.example,V6"]))
        with pytest.raises(ValueError,match="检测"):cc.publish(c,"qa",rev)
        assert c.execute("select release from live").fetchone()[0]==1
        record(c,healthy,"ok");record(c,dead,"failed");record(c,vless,"ok")
        rid=cc.publish(c,"qa",rev)
        _,catalog=subscription.catalog(c,subscription.issue(c))
        for pf in catalog["deliveryProfiles"].values():
            for e,tid in pf["adapters"].items():
                for ent in catalog["targets"][tid].values():
                    assert ent["qualified"] and not ent.get("retained_from")
                    content=s.read_blob(c,ent["config"]).decode()
                    assert dead["password"] not in content and "DOMAIN,private.example,REJECT" in content
                    assert healthy["password"] in content
                    if e=="surge5":assert "DOMAIN,other.example,REJECT" in content and "V6 = " not in content
                    if e=="mihomo":assert [n["name"] for n in cc.load(content)["proxies"]]==["Working","V6"]
        q.verify_rollback(c,rid)
        assert cc.publish(c,"qa",rev)==rid
        record(c,healthy,"ok",q.FRESH+1)
        with pytest.raises(ValueError,match="过期"):q.verify_rollback(c,rid)
        with pytest.raises(ValueError,match="过期"):cc.publish(c,"qa",rev)
        assert q.key({**healthy,"password":"new"})!=q.key(healthy)
        assert q.key({**healthy,"name":"another label"})==q.key(healthy)

def test_empty_groups_block_and_never_gain_direct():
    cfg={"proxies":[{"name":"gone"},{"name":"dependent","dialer-proxy":"gone"},{"name":"other"}],
         "proxy-groups":[{"name":"region","type":"fallback","proxies":["dependent"]}],"rules":["DOMAIN,a.example,gone,no-resolve","MATCH,region"]}
    assert q.project(cfg,{"gone"})==1
    assert cfg["proxy-groups"]==[{"name":"region","type":"select","proxies":["REJECT"]}]
    assert [n["name"] for n in cfg["proxies"]]==["other"]
    assert cfg["rules"]==["DOMAIN,a.example,REJECT,no-resolve","MATCH,region"]

def test_probe_never_dials_private_or_unreviewed_core_options(monkeypatch):
    import socket
    monkeypatch.setattr(socket,"getaddrinfo",lambda *a,**k:[(0,0,0,"",("127.0.0.1",443))])
    for n in (node("a"),node("b",**{"dialer-proxy":"DIRECT"}),node("c",certificate="/state/master.key")):
        assert node_probe.measure(n)==("unsupported",0)

def test_shared_groups_and_reference_guard(db):
    with s.tx(True) as c:
        tid="platform-windows-mihomo"
        rev=service.edit(c,"qa",1,"group_save",dict(template=tid,name="媒体",type="select",members=["默认出口"],scope="policy"))
        _,w=s.workspace(c)
        assert all(t["base"]["proxy-groups"][-1]["name"]=="媒体" for t in w["templates"].values())
        rev=service.edit(c,"qa",rev,"rule_save",dict(templates=list(w["templates"]),line="DOMAIN,video.example,媒体",first=True))
        with pytest.raises(ValueError,match="引用"):service.edit(c,"qa",rev,"group_remove",dict(template=tid,name="媒体"))
        assert s.workspace(c)[0]==rev


def test_shared_manual_node_can_be_rotated_disabled_and_removed(db):
    item=node("self",typ="hysteria2");tid="platform-windows-mihomo"
    with s.tx(True) as c:
        rev=service.edit(c,"qa",1,"group_save",dict(template=tid,scope="policy",name="自建",members=["REJECT"],type="select"))
        rev=service.edit(c,"qa",rev,"policy_nodes",dict(policy="default",group="自建",variants={e:[item] for e in ("stash","mihomo")}))
        rev=service.edit(c,"qa",rev,"group_save",dict(template=tid,scope="policy",name="自建",original="自建",members=["self"],type="fallback"))
        _,w=s.workspace(c);ident=w["templates"][tid]["identity"]["node"]["self"]["id"]
        args=dict(template=tid,id=ident,scope="policy")
        rev=service.edit(c,"qa",rev,"node_change",{**args,"action":"replace","node":{**item,"password":"rotated-fixture"}})
        for t in s.workspace(c)[1]["templates"].values():
            n=next(n for n in t["base"]["proxies"] if n["name"]=="self")
            assert n["auth" if t["engine"]=="stash" else "password"]=="rotated-fixture"
        rev=service.edit(c,"qa",rev,"node_change",{**args,"action":"toggle","enabled":False})
        _,w=s.workspace(c)
        for t in w["templates"].values():
            cfg,_=cc.compile_template(w,t)
            assert next(g for g in cfg["proxy-groups"] if g["name"]=="自建")["proxies"]==["REJECT"]
        rev=service.edit(c,"qa",rev,"node_change",{**args,"action":"remove","detach_groups":True})
        assert all(not any(n["name"]=="self" for n in t["base"]["proxies"]) for t in s.workspace(c)[1]["templates"].values())
