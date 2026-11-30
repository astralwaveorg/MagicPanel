"""Second acceptance round. Exercise live URLs, rollback, and rule identities."""
import json
from datetime import datetime, timezone

import pytest

from studio import rule_match, store as s
from studio.tests.test_regressions import db, client, config, demo_node, edit, publish, state, sub_token

IOS, WIN = "platform-ios-stash", "platform-windows-mihomo"
MEETING = {"id":"meeting","name":"会议","domains":["meet.fixture.test"],"process":["Zoom"],"must":True}
VIDEO = {"id":"video","name":"视频","domains":["example.com"],"must":False}


def change(h,operation,**data):
    edit(h,operation,data).raise_for_status()


def enroll(h,tid,engine):
    change(h,"device_save",name="Fixture",template=tid,profile=tid.rsplit("-",1)[0],engine=engine)
    did=state(h)["devices"][0]["id"]
    return did,h.get("/api/devices/"+did+"/link").json()["url"]


@pytest.mark.parametrize(("members","dest","intervening"),[
    (["JP","REJECT"],"REJECT",None), (["DIRECT","JP"],"JP",None), (["JP","US"],"US",None),
    (["JP"],"JP","DOMAIN,video1.example,REJECT")])
def test_native_refuses_unproven_first_match_without_advancing_live(db,members,dest,intervening):
    h=client(db)
    for n in ("JP","US"):
        change(h,"node_add",template=IOS,group="默认出口",node=demo_node(n))
    change(h,"group_save",template=IOS,name="默认出口",original="默认出口",type="select",members=members)
    if intervening:change(h,"rule_save",templates=[IOS],line=intervening,first=True)
    _,device=enroll(h,IOS,"surge5")
    old=publish(h).json()["release"]
    shared="/sub/"+sub_token(h)+"?platform=ios&type=surge5"
    urls=[device,shared]
    previous=[h.get(url).content for url in urls]
    change(h,"rule_save",templates=[IOS],line=r"DOMAIN-REGEX,^video[0-9]+\.example$,"+dest,first=True)
    assert publish(h).status_code==422
    assert state(h)["live"]["id"]==old
    for url,body in zip(urls,previous):
        resp=h.get(url)
        assert resp.status_code==200 and resp.content==body


def test_actual_native_routes_control_both_claim_paths_including_old_manifests(db):
    h=client(db)
    change(h,"node_add",template=IOS,group="默认出口",node=demo_node("Exit"))
    change(h,"group_save",template=IOS,name="专线",type="fallback",members=["Exit"])
    change(h,"intent_save",mode="direct")
    change(h,"native_rules",profile="platform-ios",engine="surge5",content="DOMAIN,voice.fixture.test,专线")
    did,device=enroll(h,IOS,"surge5")
    release=publish(h).json()["release"]
    shared="/sub/"+sub_token(h)+"?platform=ios&type=surge5"
    for url in [device,shared]:
        resp=h.get(url)
        assert resp.status_code==200 and "DOMAIN,voice.fixture.test,专线" in resp.text and "专线 = fallback, Exit" in resp.text
    for historical in [False,True]:
        if historical:
            with s.tx(True) as c:
                # Match the old on-disk metadata; leave both config blobs unchanged.
                for table,column,key in [("releases","manifest","id"),("client_catalogs","body","release")]:
                    raw=c.execute(f"SELECT {column} FROM {table} WHERE {key}=?",(release,)).fetchone()[0]
                    doc=json.loads(s.unseal(raw))
                    entries=[doc[did]] if table=="releases" else [e for nets in doc["targets"].values() for e in nets.values() if e.get("format")=="conf"]
                    for e in entries:
                        e.pop("native_routing_version",None);e["proxy_exceptions"]=0
                    c.execute(f"UPDATE {table} SET {column}=? WHERE {key}=?",(s.seal(s.encode(doc)),release))
        sub=h.get("/api/subscription").json()
        ios=sub["deliveryProfiles"]["platform-ios"]["adapters"]
        assert sub["stats"][ios["stash"]]["default"]["state"]=="direct"
        for fact in [sub["stats"][ios["surge5"]]["default"],state(h)["devices"][0]["readiness"],
                     h.get(f"/api/devices/{did}/state").json()["readiness"]]:
            assert fact["state"]=="direct_with_exceptions" and not fact["claimable"]


def test_onboard_validation_rolls_back_source_preference_and_revision(db):
    h=client(db);before=state(h)
    bad=edit(h,"onboard_save",dict(id="s-test",mode="split",template=WIN,name="Fixture",
                                 group="默认出口",scope="policy",url="invalid"))
    assert bad.status_code==422
    after=state(h)
    assert (after["revision"],after["intent"],after["sources"])==(before["revision"],before["intent"],[])


def test_conflicting_businesses_cannot_open_a_direct_exit(db):
    h=client(db)
    change(h,"intent_save",mode="split",business=[MEETING])
    old=publish(h).json()["release"]
    token=sub_token(h)
    def members():
        return next(g["proxies"] for g in config(h,token,platform="windows")["proxy-groups"] if g["name"]=="会议")
    assert members()==["REJECT"]
    for collision in [{"name":"会议"},{"group":"会议"},{"id":"meeting"},{"group":"默认出口"}]:
        other={**VIDEO,**collision}
        for rows in [[MEETING,other],[other,MEETING]]:
            assert edit(h,"intent_save",{"mode":"split","business":rows}).status_code==422
    assert state(h)["live"]["id"]==old and members()==["REJECT"]
    change(h,"node_add",template=WIN,group="默认出口",node=demo_node("JP"))
    publish(h).raise_for_status()
    assert members()==["JP"]
    change(h,"group_save",template=WIN,name="会议",original="会议",type="select",members=["默认出口"])
    assert publish(h).status_code==422 and members()==["JP"]


@pytest.mark.parametrize("history",["once","incremental","reordered"])
def test_business_first_match_is_stable_and_manual_failover_survives(db,history):
    h=client(db)
    for n in ["Tokyo","Osaka"]:change(h,"node_add",template=WIN,group="默认出口",node=demo_node(n))
    if history=="reordered":change(h,"intent_save",mode="split",business=[VIDEO,MEETING])
    if history=="incremental":change(h,"intent_save",mode="split",business=[MEETING])
    def save():change(h,"intent_save",mode="split",business=[MEETING,VIDEO])
    save()
    for name in ["会议","默认出口"]:
        change(h,"group_save",template=WIN,original=name,name=name,type="fallback",members=["Osaka","Tokyo"])
    publish(h).raise_for_status()
    token=sub_token(h)
    def read():return config(h,token,platform="windows")
    cfg=read()
    assert cfg["rules"][:3]==["PROCESS-NAME,Zoom,会议","DOMAIN-SUFFIX,meet.fixture.test,会议","DOMAIN-SUFFIX,example.com,视频"]
    assert rule_match.first_match(cfg["rules"],{"process":"Zoom","domain":"cdn.example.com"})["line"]=="PROCESS-NAME,Zoom,会议"
    # A user explicitly gives the video rule priority. Resaving leaves its identity and position alone.
    order=h.get("/api/templates/"+WIN).json()["order"]
    change(h,"rule_order",template=WIN,order=[order[2],*order[:2],*order[3:]])
    save();publish(h).raise_for_status()
    after=read()
    assert after["rules"][0]==cfg["rules"][2]
    assert after["proxy-groups"]==cfg["proxy-groups"]
    for g in after["proxy-groups"]:
        if g["name"] in ("会议","默认出口"):
            assert g["type"]=="fallback" and g["proxies"]==["Osaka","Tokyo"] and g["interval"]>0


def test_feedback_cidr_modifier_is_attributed_to_downloaded_rule_id(db):
    h=client(db);line="IP-CIDR,10.0.0.0/8,REJECT,no-resolve"
    change(h,"rule_save",templates=[WIN],line=line,first=True)
    did,url=enroll(h,WIN,"mihomo");release=publish(h).json()["release"]
    assert line in h.get(url).text
    key=next(k for k,v in state(h)["rules"].items() if v==line)
    path=f"/api/devices/{did}/feedback"
    h.post(path+"/settings",json={"enabled":True}).raise_for_status()
    stamp=datetime.now(timezone.utc).isoformat()
    sample={"id":"fixture-ip","rule":"IPCIDR","rulePayload":"10.0.0.0/8","start":stamp}
    result=h.post(path,json={"client":"mihomo","version":"fixture","content_release":release,
                            "content":json.dumps({"connections":[sample]})}).json()
    assert (result["accepted"],result["unknown"])==(1,0)
    rules=h.get(path).json()["rules"]
    assert [(r["content_release"],r["rule_key"],r["hits"]) for r in rules]==[(release,key,1)]
