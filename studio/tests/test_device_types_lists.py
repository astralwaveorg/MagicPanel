import base64
from urllib.parse import urlsplit,unquote
import time
import pytest
from studio import compiler as cc,node_health,service,store as s,subscription
from studio.tests.test_devices import db,client


def test_existing_types_keep_every_issued_token_and_new_independents(db):
    tid="platform-ios-stash";h=client(db)
    with s.tx(True) as c:
        rev,w=s.workspace(c);w["origin_build"]=7
        d=dict(template=tid,profile="platform-ios",engine="stash",enabled=True)
        w["devices"].update(d2={**d,"name":"A-iPhone"},d10={**d,"name":"B-iPhone"})
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),))
        urls=["/feed/"+s.new_token(c,k)+"/config.yaml" for k in ["d2","d10"]]
        cc.publish(c,"fixture",rev,force=True)
    before=[h.get(url).raise_for_status().content for url in urls]
    s.init();s.init()
    with s.tx() as c:
        devices=service.summary(c)["devices"]
        assert [(d["id"],d["name"],d["legacy_links"]) for d in devices]==[("d2","iOS-Stash",1)]
        assert devices[0]["download_count"]==2
    assert [h.get(url).content for url in urls]==before
    with s.tx(True) as c:
        data=dict(template=tid,engine="stash",scope="type",network="mobile",id="d2")
        rev=service.edit(c,"fixture",rev,"device_save",data)
        with pytest.raises(ValueError,match="已有"):service.edit(c,"fixture",rev,"device_save",{**data,"id":None})
        rev=service.edit(c,"fixture",rev,"device_save",{**data,"scope":"independent","id":None,"name":"出差手机"})
        cc.publish(c,"fixture",rev,force=True)
        assert len(s.workspace(c)[1]["devices"])==2
    assert all(h.get(u).status_code==200 for u in urls)
    with s.tx(True) as c:rev=service.edit(c,"fixture",rev,"device_save",{**data,"enabled":False})
    assert all(h.get(u).status_code==404 for u in urls)
    with s.tx(True) as c:
        rev=service.edit(c,"fixture",rev,"device_save",{**data,"enabled":True})
        service.edit(c,"fixture",rev,"device_rotate",{"id":"d2"})
    assert all(h.get(u).status_code==404 for u in urls)


def test_checked_lists_are_live_and_have_the_right_wire_format(db):
    h=client(db);pw="x:y @#%中文";now=int(time.time())
    def node(name):return dict(name=name,type="trojan",port=443,server=name+".example.net",password=pw)
    nodes=[node(k) for k in ["good","failed","expired","pending","mismatch"]]
    with s.tx(True) as c:
        rev,w=s.workspace(c)
        for t in w["templates"].values():t["base"]["proxies"]=nodes
        c.execute("UPDATE draft SET body=?",(s.encode_workspace(w),));cc.publish(c,"fixture",rev,force=True);base="/sub/"+subscription.issue(c)
        for n,at,result in [(nodes[0],now,"ok"),(nodes[1],now,"failed"),(nodes[2],now-node_health.FRESH,"ok"),({**nodes[4],"password":"previous"},now,"ok")]:
            c.execute("INSERT INTO node_checks VALUES(?,?,?,15)",(node_health.key(n),at,result))
    for engine in ["mihomo","stash","surge","surge5","shadowrocket"]:
        # A comment marker is valid URI data, but cannot be copied unquoted into a Surge policy line.
        q=f"?platform=ios&type={engine}&network=default"
        url=base+q+"&list=true&checked=true"
        meta=h.get("/api/subscription/nodes"+q).json()
        r=h.get(url)
        if engine in ("surge","surge5"):
            assert meta["count"]==0 and r.status_code==503
            continue
        assert r.status_code==200 and meta["count"]==1 and meta["unverified"]==4
        if engine=="shadowrocket":
            line=base64.b64decode(r.content,validate=True).decode().strip()
            assert urlsplit(line).hostname=="good.example.net" and unquote(urlsplit(line).username)==pw
        else:assert cc.load(r.content)=={"proxies":[nodes[0]]}
        assert h.get(url,headers={"If-None-Match":r.headers["etag"]}).status_code==304
    with s.tx(True) as c:c.execute("UPDATE node_gate SET enabled=1")
    legacy=h.get(base+"?platform=ios&type=mihomo&list=true&scv=false&tfo=true")
    assert [n["name"] for n in cc.load(legacy.content)["proxies"]]==["good"]
    assert cc.load(legacy.content)["proxies"][0]["tfo"] is True
    with s.tx(True) as c:
        c.execute("UPDATE node_checks SET status='failed'")
    assert h.get(base+"?platform=ios&type=stash&checked=true&list=true",headers={"If-None-Match":r.headers["etag"]}).status_code==503
    assert h.get(base+"?platform=ios&type=stash").status_code==200


def test_independent_policy_lines_preserve_engine_limits(db):
    from studio import node_lists
    nodes=[dict(name="Paris",type="trojan",server="example.net",port=443,password="fixture"),
           dict(name="City",type="vless",server="example.net",port=443,uuid="ec0af0fc-53a7-41bb-8042-bcddb6872c1b",tls=True)]
    with s.tx(True) as c:
        obj=s.put_blob(c,cc.dump({"proxies":nodes}).encode())
        cat={"profiles":{"x":{"adapters":{"stash":"t"}}},"targets":{"t":{"default":{"config":obj,"yaml_revision":2}}}}
        for n in nodes:c.execute("INSERT INTO node_checks VALUES(?,?,?,1)",(node_health.key(n),int(time.time()),"ok"))
        for eng,num in [("surge",2),("surge5",1)]:
            body,meta=node_lists.build(c,cat,{"_engine":eng,"_profile":"x"})
            assert meta["count"]==num and b"[Proxy" not in body and len(body.splitlines())==num
            assert body.startswith(b"Paris = trojan, example.net, 443, password=fixture")
