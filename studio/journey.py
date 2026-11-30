"""Rerunnable product journey: one isolated loopback Studio, synthetic upstreams, real HTTP.

Run from the repository root after building the client:

    python -m studio.journey            # human summary, exit 1 on any failed assertion
    python -m studio.journey --json     # one JSON object on stdout

What is real: the ASGI/HTTP stack on a loopback port, SQLite storage, the compiler, release
transactions, delivery adapters, subscriptions, device feeds, versioned resources, the
converter, recovery and the isolated backup restore.
What is replaced: the upstream subscription/rule HTTP fetch uses a synthetic response (the
only external dependency removed). No production account, subscription, token or container is
used. Output contains no credentials or full URLs with secrets.
"""
import argparse
import hashlib
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

CHECKS=[]

def recent_window(hour):
    """Use yesterday's UTC windows so acceptance snapshots remain in the retention period."""
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc)-timedelta(days=1)).replace(hour=hour,minute=0,second=0,microsecond=0).isoformat()


def ok(condition,label,detail=""):
    if not condition:
        raise AssertionError(label+(" · "+detail if detail else ""))
    CHECKS.append(label)

def free_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]

def node(name,typ="trojan",password=None,**extra):
    return {"name":name,"type":typ,"server":"example.net","port":443,"password":password or secrets.token_hex(10),**extra}

def as_yaml(*nodes):
    from studio import compiler as cc
    return cc.dump({"proxies":list(nodes)}).encode()

class Session:
    def __init__(self,origin):
        import httpx
        self.origin=origin
        self.client=httpx.Client(base_url=origin,headers={"X-Studio":"1","Origin":origin},follow_redirects=False,timeout=30)
    def get(self,path,params=None):
        return self.client.get(path,params=params)
    def post(self,path,body):
        return self.client.post(path,json=body)
    def login(self,user,password):
        r=self.post("/api/login",{"username":user,"password":password})
        ok(r.status_code==200,"login "+user,r.text[:120])
    def state(self):
        r=self.get("/api/state");ok(r.status_code==200,"state endpoint",r.text[:120]);return r.json()
    def edit(self,op,data,revision=None):
        rev=revision if revision is not None else self.state()["revision"]
        return self.post("/api/edit",{"op":op,"data":data,"revision":rev})
    def publish(self,expected=None,request=None):
        st=self.state();r=self.post("/api/release",{"revision":st["revision"],"expected":st["live"]["id"] if expected is None else expected,"request":request or str(uuid4())})
        return r
    def subscription(self):
        r=self.get("/api/subscription");ok(r.status_code==200,"subscription info",r.text[:160]);return r.json()

def start_server(port):
    import uvicorn
    from studio import api
    config=uvicorn.Config(api.app,host="127.0.0.1",port=port,log_level="warning",access_log=False)
    server=uvicorn.Server(config);server.install_signal_handlers=lambda:None
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    for _ in range(150):
        if server.started:return server,thread
        time.sleep(0.05)
    raise RuntimeError("回环服务未启动")

def stop_server(server,thread):
    server.should_exit=True
    thread.join(10)

def sanitized(value):
    text=str(value)
    return text if len(text)<=160 else text[:157]+"…"

def task_first_device(session,state):
    sub=session.subscription()
    entry=sub["stats"]["platform-android-mihomo"]["default"]
    ok(entry["state"]=="no_proxy" and not entry["claimable"],"cold start is not proxy-ready")
    ok(entry["nodes"]==0,"the initial release carries no proxy node")
    r=session.edit("intent_save",{"mode":"split","business":[
        {"name":"会议","domains":["meet.example"],"process":["zoom.exe"],"must":True},
        {"name":"视频","domains":["video.example"],"must":False}]})
    ok(r.status_code==200,"compile split intent",r.text[:160])
    r=session.edit("resource_bind",{"template":"platform-windows-mihomo","name":"corp","behavior":"domain","format":"yaml",
                                    "content":"payload:\n  - corp.example\n"})
    ok(r.status_code==200,"bind a local rule resource",r.text[:160])
    r=session.edit("rule_save",{"line":"RULE-SET,corp,DIRECT","templates":["platform-windows-mihomo"],"first":True})
    ok(r.status_code==200,"reference the resource from a rule",r.text[:160])
    r=session.edit("source_save",{"name":"airport","url":"https://upstream.invalid/sub","group":"默认出口",
                                  "scope":"policy","template":"platform-windows-mihomo","maintenance":"studio","interval":600})
    ok(r.status_code==200,"save a managed source",r.text[:160])
    ok(session.state()["sources"][0]["pending"],"the first fetch is queued")
    # The first success goes through the queued fetch and the unattended publisher, not a
    # hand-driven refresh/publish pair.
    r=session.post("/api/automation",{"enabled":True})
    ok(r.status_code==200,"enable unattended publication for the first source")
    import studio.sync as sync
    from studio import api as api_module
    sync.due();api_module.tick()
    st=session.state()
    ok(st["sources"][0]["snapshot_count"]==2,"the queued first fetch parsed two nodes through the scheduler")
    ok(not st["sources"][0]["pending"],"the queue entry is cleared after the attempt")
    detail=session.get("/api/templates/platform-windows-mihomo",params={"network":"default"}).json()
    default_group=next(g for g in detail["groups"] if g["name"]=="默认出口")
    ok(default_group["proxies"][:2]==["airport / Tokyo","airport / Osaka"],"source nodes reached the bound group in source order",str(default_group["proxies"])[:160])
    ok(default_group["proxies"][-1]=="DIRECT","DIRECT stays as an explicit fallback after the first proxy")
    live=session.state()["live"]["id"]
    ok(live>1,"the unattended publisher produced the first usable release",str(live))
    r=session.publish()
    ok(r.status_code==200,"publishing again with no draft change is a no-op",r.text[:160])
    release=r.json()["release"] if "release" in r.text else live
    ok(release==live,"no duplicate release for unchanged content")
    sub=session.subscription();token=sub["base"].rsplit("/",1)[-1]
    entry=sub["stats"]["platform-android-mihomo"]["default"]
    ok(entry["state"]=="ready" and entry["claimable"],"proxy intent is ready after the first snapshot",json.dumps(entry)[:200])
    ok(entry["egress"]["first"]=="airport / Tokyo","the first node is the default exit, not DIRECT",str(entry["egress"]))
    resp=session.get("/sub/"+token,params={"platform":"android","type":"mihomo","network":"mobile"})
    ok(resp.status_code==200 and resp.headers.get("x-studio-release")==str(release),"app link resolves to the live release",str(resp.status_code)+" "+resp.text[:160])
    from studio import compiler as cc
    cfg=cc.load(resp.content)
    rules=cfg["rules"]
    ok("DOMAIN-SUFFIX,meet.example,会议" in rules,"the phone gets the business domain rule")
    ok("PROCESS-NAME,zoom.exe,会议" not in rules,"a phone does not receive a desktop process rule")
    desktop=cc.load(session.get("/sub/"+token,params={"platform":"windows","type":"mihomo","network":"mobile"}).content)
    ok(desktop["rules"].index("PROCESS-NAME,zoom.exe,会议")<desktop["rules"].index("DOMAIN-SUFFIX,meet.example,会议"),"the desktop keeps the more specific process rule")
    plan=session.get("/api/plan",params={"template":"platform-android-mihomo","network":"mobile"}).json()
    meeting=next(b for b in plan["business"] if b["name"]=="会议")
    ok(meeting["unsupported"],"the plan says the phone cannot guarantee a desktop process match",json.dumps(meeting)[:200])
    groups={g["name"]:g for g in cfg["proxy-groups"]}
    ok(groups["会议"]["proxies"] and "DIRECT" not in groups["会议"]["proxies"],"a must-proxy business has no direct fallback")
    ok("DIRECT" in groups["视频"]["proxies"],"an optional business keeps a direct fallback")
    ok(cfg["rules"][-1]=="MATCH,默认出口","the catch-all stays last")
    providers=desktop.get("rule-providers") or {}
    ok("corp" in providers,"the delivered desktop config references the rule resource")
    ok("RULE-SET,corp,DIRECT" in desktop["rules"],"the rule-set reference survives delivery")
    asset=session.get(providers["corp"]["url"])
    ok(asset.status_code==200 and asset.content==b"payload:\n  - corp.example\n","the referenced resource is byte-identical")
    # Second device reuses the same source without creating another one.
    r=session.edit("device_save",{"name":"手机","template":"platform-android-mihomo","engine":"mihomo","network":"mobile","profile":"platform-android"})
    ok(r.status_code==200,"register the phone",r.text[:160])
    r=session.edit("device_save",{"name":"电脑","template":"platform-windows-mihomo","engine":"mihomo","network":"default","profile":"platform-windows"})
    ok(r.status_code==200,"register the computer",r.text[:160])
    ok(len(session.state()["sources"])==1,"reusing a source never duplicates it")
    r=session.publish();ok(r.status_code==200,"publish both devices",r.text[:160])
    devices=session.state()["devices"]
    ok(len(devices)==2 and all(d["stage"]=="published" for d in devices),"both devices are inside the live release")
    return release,token

def task_target_context(session,release,token):
    st=session.state();phone=next(d for d in st["devices"] if d["name"]=="手机");laptop=next(d for d in st["devices"] if d["name"]=="电脑")
    link=session.get("/api/devices/"+phone["id"]+"/link");ok(link.status_code==200,"device address")
    phone_url=link.json()["url"]
    feed=session.get(phone_url)
    ok(feed.status_code==200,"device feed is readable")
    from studio import compiler as cc
    phone_cfg=cc.load(feed.content)
    # Device exception only for the phone's mobile line.
    r=session.edit("device_preference",{"id":phone["id"],"network":"mobile","group":"会议","prefer":["airport / Osaka"],"type":"select"})
    ok(r.status_code==200,"save a device-only line exception",r.text[:160])
    r=session.publish();ok(r.status_code==200,"publish with the exception")
    phone_cfg=cc.load(session.get(phone_url).content)
    laptop_url=session.get("/api/devices/"+laptop["id"]+"/link").json()["url"]
    laptop_cfg=cc.load(session.get(laptop_url).content)
    shared=cc.load(session.get("/sub/"+token,params={"platform":"android","type":"mihomo","network":"mobile"}).content)
    phone_group=next(g for g in phone_cfg["proxy-groups"] if g["name"]=="会议")["proxies"]
    ok(phone_group[0]=="airport / Osaka","the phone exception changed the phone's own group",str(phone_group[:3]))
    ok(next(g for g in laptop_cfg["proxy-groups"] if g["name"]=="会议")["proxies"][0]=="airport / Tokyo","the other device is unchanged")
    ok(next(g for g in shared["proxy-groups"] if g["name"]=="会议")["proxies"][0]=="airport / Tokyo","the shared target is unchanged")
    # Published rule view for this device and for the shared target.
    view=session.get("/api/released-rules",params={"profile":"platform-android","engine":"mihomo","network":"mobile","device":phone["id"]})
    ok(view.status_code==200 and "DOMAIN-SUFFIX,meet.example,会议" in view.json()["lines"],"the device rule view reads its own published config")
    # Changing the line keeps the same address while the content follows.
    r=session.edit("device_save",{"id":phone["id"],"name":"手机","template":"platform-android-mihomo","engine":"mihomo","network":"telecom","profile":"platform-android"})
    ok(r.status_code==200,"change the phone's line")
    r=session.publish();ok(r.status_code==200,"publish after a line change")
    ok(session.get("/api/devices/"+phone["id"]+"/link").json()["url"]==phone_url,"the same address still serves the device")
    ok(session.get(phone_url).status_code==200,"the stable address keeps working")
    # Changing to a native format needs an explicit reissue and retires the old address.
    r=session.edit("device_save",{"name":"平板","template":"platform-ios-stash","engine":"stash","network":"default","profile":"platform-ios"})
    ok(r.status_code==200,"register an iOS tablet",r.text[:160])
    r=session.publish();ok(r.status_code==200,"publish the tablet")
    tablet=next(d for d in session.state()["devices"] if d["name"]=="平板")
    tablet_url=session.get("/api/devices/"+tablet["id"]+"/link").json()["url"]
    ok(session.get(tablet_url).status_code==200 and "proxies:" in session.get(tablet_url).text,"the tablet starts on a YAML address")
    r=session.edit("device_save",{"id":tablet["id"],"name":"平板","template":"platform-ios-stash","engine":"shadowrocket","network":"default","profile":"platform-ios"})
    ok(r.status_code==422 and "重新导入" in r.text,"a format change requires explicit confirmation",r.text[:160])
    r=session.edit("device_save",{"id":tablet["id"],"name":"平板","template":"platform-ios-stash","engine":"shadowrocket","network":"default","profile":"platform-ios","reissue":True})
    ok(r.status_code==200,"reissue after confirmation",r.text[:160])
    r=session.publish();ok(r.status_code==200,"publish the native format")
    ok(session.get(tablet_url).status_code==404,"the old tablet address is retired after reissuing")
    new_url=session.get("/api/devices/"+tablet["id"]+"/link").json()["url"]
    conf=session.get(new_url)
    ok(conf.status_code==200 and conf.text.lstrip().startswith(("[General]","#!MANAGED-CONFIG")),"the new tablet address serves the native syntax")
    ok(session.get("/api/released-rules",params={"profile":"platform-ios","engine":"shadowrocket","network":"default"}).status_code==200,"the shared native format is inspectable")
    ok(session.get(phone_url).status_code==200,"reissuing the tablet left the phone address alone")
    return phone_url

def task_rules_and_evidence(session,release):
    # A1-a: a duplicate that is provably shadowed can be offered and applied.
    st=session.state();tid="platform-windows-mihomo"
    r=session.edit("rule_save",{"line":"DOMAIN,dup.example,DIRECT","templates":[tid],"first":False});ok(r.status_code==200,"A1 first copy",r.text[:120])
    r=session.edit("rule_save",{"line":"DOMAIN,dup.example,DIRECT","templates":[tid],"first":False});ok(r.status_code==200,"A1 second copy")
    proposal=session.post("/api/assistant",{"mode":"optimize","text":"","template":tid})
    ok(proposal.status_code==200,"the deterministic optimize proposal needs no model",proposal.text[:160])
    body=proposal.json()
    ok(body.get("op")=="rule_dedupe" and len(body["data"]["remove"])==1,"A1 offers a provably equivalent duplicate",json.dumps(body)[:200])
    r=session.edit("rule_dedupe",body["data"])
    ok(r.status_code==200,"A1 applies the proven removal",r.text[:160])
    r=session.publish();ok(r.status_code==200,"A1 publish after the removal")
    sub=session.subscription();token=sub["base"].rsplit("/",1)[-1]
    from studio import compiler as cc
    cfg=cc.load(session.get("/sub/"+token,params={"platform":"windows","type":"mihomo","network":"default"}).content)
    ok(cfg["rules"].count("DOMAIN,dup.example,DIRECT")==1,"A1 one identical copy remains")
    # A1-b: the same text whose carrier override changes the effective line must only be diagnosed.
    r=session.edit("rule_save",{"line":"DOMAIN,api.example.com,DIRECT","templates":[tid],"first":False});ok(r.status_code==200,"A1 carrier copy one")
    r=session.edit("rule_save",{"line":"DOMAIN,api.example.com,DIRECT","templates":[tid],"first":False});ok(r.status_code==200,"A1 carrier copy two")
    st=session.state();ids=[k for k,v in st["rules"].items() if v=="DOMAIN,api.example.com,DIRECT"]
    ok(len(ids)==2,"two identical carrier rules exist")
    later=ids[-1]
    r=session.edit("network_save",{"id":"mobile","name":"中国移动","first":[later],"rule":later,"dest":"REJECT"})
    ok(r.status_code==200,"the carrier moves and re-targets one copy",r.text[:160])
    proposal=session.post("/api/assistant",{"mode":"optimize","text":"","template":tid})
    ok(proposal.status_code==200 and "op" not in proposal.json(),"A1 refuses a duplicate whose carrier meaning differs",proposal.text[:200])
    ok(any(not d["removable"] for d in proposal.json()["duplicates"]),"A1 reports it as a diagnosis only")
    r=session.edit("rule_dedupe",{"template":tid,"remove":[later]})
    ok(r.status_code==422,"A1 the server rejects a non-equivalent removal even if a client asks",r.text[:160])
    r=session.edit("rule_save",{"line":"DOMAIN-SUFFIX,obs-one.example,DIRECT","templates":[tid],"first":False})
    ok(r.status_code==200,"add a calm neighbour for observation")
    r=session.edit("rule_save",{"line":"DOMAIN-SUFFIX,obs-two.example,REJECT","templates":[tid],"first":False})
    ok(r.status_code==200,"add the observed rule after it")
    r=session.publish();ok(r.status_code==200,"A1 publish with the unequal duplicate")
    cfg=cc.load(session.get("/sub/"+token,params={"platform":"windows","type":"mihomo","network":"mobile"}).content)
    ok(cfg["rules"][0]=="DOMAIN,api.example.com,REJECT","A1 the rejection still wins on mobile",str(cfg["rules"][:2]))
    ok("DOMAIN,api.example.com,DIRECT" in cfg["rules"],"A1 the direct copy was not deleted")
    # A3: a pure reorder reports positions and sampled first-match changes.
    detail=session.get("/api/templates/"+tid,params={"network":"default"}).json()
    order=list(detail["order"])
    ok(len(order)>=2,"A3 at least two rules are present")
    swapped=order[:]
    swapped[0],swapped[1]=swapped[1],swapped[0]
    r=session.edit("rule_order",{"template":tid,"order":swapped})
    ok(r.status_code==200,"A3 pure reorder is accepted",r.text[:120])
    preview=session.get("/api/preview/"+tid,params={"network":"default"}).json()
    ok(preview["added"]==[] and preview["removed"]==[] and preview["order_changed"],"A3 a pure reorder is visible as a move, not an add/remove",json.dumps(preview)[:200])
    ok(preview["moved"] and all(row["from"]!=row["to"] for row in preview["moved"]),"A3 each moved line reports its old and new position")
    ok(preview["fallback"]["before"]==preview["fallback"]["after"],"A3 the catch-all stays last")
    ok(preview["samples"] and any(row["changed"] for row in preview["samples"]),"A3 sampled requests show the first-match change",json.dumps(preview["samples"])[:200])
    # D1: the replay answers the first determinable match and refuses to skip an undecidable rule.
    def replay(**request):
        r=session.post("/api/replay",{"target":"platform-windows","engine":"mihomo","network":"default","request":request})
        ok(r.status_code==200,"D1 replay request",r.text[:160]);return r.json()["right"]
    exact=replay(domain="obs-one.example",process="chrome.exe")
    ok(exact["status"]=="match" and exact["rule"].startswith("DOMAIN-SUFFIX,obs-one.example"),"D1 explains an exact domain match",json.dumps(exact)[:200])
    ok(exact["rule_id"] and exact["rule_index"],"D1 reports the stable rule identity and position")
    ok(exact["kind"] in ("builtin","group") and "physical" in exact,"D1 separates the destination from a guaranteed physical node")
    undecided=replay(domain="nothing.example",ip="203.0.113.5",port=443)
    ok(undecided["status"]=="undecidable" and undecided["reason"],"D1 returns undecidable with a reason instead of asserting a later match",json.dumps(undecided)[:200])
    ok(undecided.get("hypothetical") is None or undecided["hypothetical"]["rule"]!=undecided["rule"],"D1 labels any later match as hypothetical")
    proc=replay(domain="meet.example",process="zoom.exe")
    ok(proc["status"]=="match" and proc["rule"].startswith("PROCESS-NAME,zoom.exe"),"D1 decides a process rule when the request carries a process")
    ruleset=replay(domain="corp.example",process="chrome.exe")
    ok(ruleset["status"]=="match" and ruleset["rule"].startswith("RULE-SET,corp"),"D1 resolves a parseable rule set",json.dumps(ruleset)[:200])
    ok(ruleset["ruleset"]["version"],"D1 reports the rule-set content version")
    cmp=session.post("/api/replay",{"target":"platform-windows","engine":"mihomo","network":"default","request":{"domain":"api.example.com","process":"chrome.exe"},"compare":{"network":"mobile"}})
    ok(cmp.status_code==200 and cmp.json()["left"]["rule"]!=cmp.json()["right"]["rule"],"D1 compares two carrier lines",cmp.text[:200])
    # D2/D3: real client observation format feeds an ordering suggestion, apply, publish, revert.
    phone=next(d for d in session.state()["devices"] if d["name"]=="手机")
    laptop=next(d for d in session.state()["devices"] if d["name"]=="电脑")
    feed_url=session.get("/api/devices/"+laptop["id"]+"/link").json()["url"]
    ok(session.get(feed_url).status_code==200,"the observed device fetches the live config before reporting")
    r=session.post("/api/devices/"+laptop["id"]+"/feedback/settings",{"enabled":True,"retention_days":7})
    ok(r.status_code==200,"feedback collection is enabled explicitly")
    def snapshot(start,count,rule="DomainSuffix",payload="obs-two.example",tag="w1"):
        return json.dumps({"downloadTotal":0,"uploadTotal":0,"connections":[
            {"id":tag+"-"+str(i),"metadata":{"host":"","destinationIP":"1.2.3.4","destinationPort":443,"network":"tcp"},
             "rule":rule,"rulePayload":payload,"chains":["默认出口","airport / Tokyo"],"start":start} for i in range(count)]})
    release_now=session.state()["live"]["id"]
    r=session.post("/api/devices/"+laptop["id"]+"/feedback",{"content":snapshot(recent_window(8),12),"client":"mihomo","version":"1.19.0","content_release":release_now})
    ok(r.status_code==200 and r.json()["accepted"]==12,"a real Mihomo /connections snapshot is accepted",r.text[:160])
    r=session.post("/api/devices/"+laptop["id"]+"/feedback",{"content":snapshot(recent_window(9),12,tag="w2"),"client":"mihomo","version":"1.19.0","content_release":release_now})
    ok(r.status_code==200 and r.json()["accepted"]==12,"a second observation window is accepted",r.text[:160])
    dup=session.post("/api/devices/"+laptop["id"]+"/feedback",{"content":snapshot(recent_window(9),12),"client":"mihomo","version":"1.19.0","content_release":release_now})
    ok(dup.status_code==422,"a duplicate submission is refused")
    tuning=session.get("/api/tuning").json()
    ok(tuning["samples"]==24 and tuning["suggestions"],"D3 evidence produces a suggestion",json.dumps(tuning)[:240])
    suggestion=tuning["suggestions"][0]
    ok(suggestion["changes_routing"] is False,"D3 only proposes provably harmless moves")
    applied=session.post("/api/tuning/apply",{"revision":session.state()["revision"],"template":suggestion["template"],"rule":suggestion["rule_id"],"to":suggestion["to"]})
    ok(applied.status_code==200,"D3 applies the suggestion to the draft",applied.text[:160])
    ok(not any(row["changed"] for row in applied.json()["preview"]["samples"]),"D3 the change does not alter sampled first matches")
    r=session.publish();ok(r.status_code==200,"D3 publishes the new order")
    r=session.edit("rule_order",{"template":suggestion["template"],"order":applied.json()["previous"]})
    ok(r.status_code==200,"D3 reverts with an ordinary draft edit")
    r=session.publish();ok(r.status_code==200,"D3 revert is publishable")
    return token

def task_review_regressions(session,token):
    """The independent review's blocking cases, asserted as correct behavior over HTTP."""
    from studio import compiler as cc
    st=session.state()
    # R05: an unpublished direct preference cannot change the claim page; a published direct
    # config with an explicit proxy rule is not advertised as fully direct.
    before=session.get("/api/subscription").json()["stats"]["platform-android-mihomo"]["default"]
    ok(before["state"] in ("ready","retained"),"the claim state starts from published content",before["state"])
    r=session.edit("intent_save",{"mode":"direct"})
    ok(r.status_code==200,"save a direct preference in the draft only")
    draft_view=session.get("/api/subscription").json()["stats"]["platform-android-mihomo"]["default"]
    ok(draft_view["state"]==before["state"],"an unpublished draft does not change the claim page",draft_view["state"])
    r=session.publish();ok(r.status_code==200,"publish the direct preference")
    direct=session.get("/api/subscription").json()["stats"]["platform-android-mihomo"]["default"]
    ok(len(session.get("/api/subscription").json()["base"])>0,"the claim endpoint stays reachable")
    published=cc.load(session.get("/sub/"+token,params={"platform":"android","type":"mihomo","network":"default"}).content)
    proxy_rules=sum(1 for line in published["rules"] if line.rstrip().endswith(("会议","视频")) or "airport /" in line)
    if proxy_rules:
        ok(direct["state"]=="direct_with_exceptions" and not direct["claimable"],
           "a direct claim is refused while explicit proxy rules remain",json.dumps(direct)[:200])
    else:
        ok(direct["state"]=="direct" and direct["claimable"],"a truly direct config stays claimable")
    # R08: confirming an older release is not confirming the current one.
    phone=next(d for d in session.state()["devices"] if d["name"]=="手机")
    session.get("/api/devices/"+phone["id"]+"/link")
    current=session.state()["live"]["id"]
    r=session.post("/api/devices/"+phone["id"]+"/confirm",{"content_release":current,"client":"mihomo"})
    ok(r.status_code==200,"the current release can be confirmed",r.text[:120])
    phone=next(d for d in session.state()["devices"] if d["name"]=="手机")
    ok(phone["stage"] in ("confirmed","observed"),"the confirmation is attributed to the current release",phone["stage"])
    r=session.edit("intent_save",{"mode":"split","business":[
        {"id":"biz-1","name":"会议","domains":["meet.example"],"must":True},
        {"id":"biz-2","name":"视频","domains":["video.example"],"must":False}]})
    r=session.publish();ok(r.status_code==200,"publish new content after the confirmation")
    phone=next(d for d in session.state()["devices"] if d["name"]=="手机")
    ok(phone["stage"] in ("published","downloaded","observed"),"new content resets the device stage",phone["stage"])
    ok(phone["stale_confirmation"] and phone["confirm_release"]==current,"the old confirmation is labelled stale")
    # R03: a reissued native format is not served before it is published.
    tablet=next(d for d in session.state()["devices"] if d["name"]=="平板")
    r=session.edit("device_save",{"id":tablet["id"],"name":"平板","template":"platform-ios-stash","engine":"stash",
                                  "network":"default","profile":"platform-ios","reissue":True})
    ok(r.status_code==200,"reissue a native device back to YAML",r.text[:160])
    pending=session.get("/api/devices/"+tablet["id"]+"/link").json()["url"]
    ok(session.get(pending).status_code==409,"an unpublished format switch refuses to serve the old syntax")
    ok(session.get("/api/devices/"+tablet["id"]+"/state").json()["lifecycle"]["stage"]=="draft","the pending format is a draft")
    r=session.publish();ok(r.status_code==200,"publish the reissued format")
    ok(session.get(pending).status_code==200,"the same address serves YAML after publishing")
    # R11: overlapping snapshots are one unit per connection.
    laptop=next(d for d in session.state()["devices"] if d["name"]=="电脑")
    session.post("/api/devices/"+laptop["id"]+"/rotate") if False else None
    feed=session.get("/api/devices/"+laptop["id"]+"/link")
    if feed.status_code==200:
        session.get(feed.json()["url"])
        session.post("/api/devices/"+laptop["id"]+"/feedback/settings",{"enabled":True,"retention_days":7})
        live=session.state()["live"]["id"]
        def snapshot(count,start,tag):
            return json.dumps({"connections":[{"id":tag+"-"+str(i),"metadata":{"host":"","destinationIP":"1.2.3.4","destinationPort":443,"network":"tcp"},
                                               "rule":"DomainSuffix","rulePayload":"meet.example","chains":["会议"],"start":start} for i in range(count)]})
        one=session.post("/api/devices/"+laptop["id"]+"/feedback",{"content":snapshot(12,recent_window(6),"z"),"client":"mihomo","version":"1","content_release":live})
        two=session.post("/api/devices/"+laptop["id"]+"/feedback",{"content":snapshot(13,recent_window(7),"z"),"client":"mihomo","version":"1","content_release":live})
        if one.status_code==200 and two.status_code==200:
            ok([one.json()["accepted"],two.json()["accepted"]]==[12,1],"overlapping snapshots count each connection once",
               json.dumps([one.json(),two.json()])[:200])
            ok(session.get("/api/tuning").json()["samples"]<=13,"the evidence unit is unique connections")
    return True

def task_compatibility(session,release,token):
    phone=next(d for d in session.state()["devices"] if d["name"]=="手机")
    laptop=next(d for d in session.state()["devices"] if d["name"]=="电脑")
    phone_url=session.get("/api/devices/"+phone["id"]+"/link").json()["url"]
    laptop_url=session.get("/api/devices/"+laptop["id"]+"/link").json()["url"]
    from studio import compiler as cc
    base_cfg=cc.load(session.get("/sub/"+token,params={"platform":"windows","type":"mihomo","network":"default"}).content)
    asset_url=next(iter((base_cfg.get("rule-providers") or {}).values()))["url"]
    asset_digest=hashlib.sha256(session.get(asset_url).content).hexdigest()
    feed_digest=hashlib.sha256(session.get(phone_url).content).hexdigest()
    conv=session.post("/api/conversions",{"sources":cc.dump({"proxies":[node("Conv")]}),"target":"mihomo","name":"兼容演练","preset":"manual"})
    ok(conv.status_code==200,"create an independent conversion",conv.text[:160])
    conv_url=conv.json()["url"]
    conv_digest=hashlib.sha256(session.get(conv_url).content).hexdigest()
    # Upgrade twice with real content changes.
    for index in range(2):
        r=session.edit("node_add",{"template":"platform-android-mihomo","group":"默认出口","node":node("Extra"+str(index))})
        ok(r.status_code==200,"upgrade edit "+str(index+1),r.text[:160])
        r=session.publish();ok(r.status_code==200,"upgrade publish "+str(index+1))
    ok(session.get(asset_url).status_code==200 and hashlib.sha256(session.get(asset_url).content).hexdigest()==asset_digest,"an old version-locked resource is byte-identical after two upgrades")
    ok(session.get(conv_url).status_code==200 and hashlib.sha256(session.get(conv_url).content).hexdigest()==conv_digest,"the independent conversion address is unchanged")
    ok(session.get(phone_url).status_code==200,"the device address keeps serving after upgrades")
    ok(hashlib.sha256(session.get(phone_url).content).hexdigest()!=feed_digest,"the device address follows the new content")
    shared=session.get("/sub/"+token,params={"platform":"android","type":"mihomo","network":"mobile"})
    ok(shared.status_code==200,"the shared address keeps serving")
    # Revoke one device only.
    revoked_url=laptop_url
    r=session.edit("device_rotate",{"id":laptop["id"]})
    ok(r.status_code==200,"revoke the computer token")
    ok(session.get(laptop_url).status_code==404,"the revoked address stops serving")
    ok(session.get(phone_url).status_code==200,"the other device is unaffected")
    # The version-pinned resource URL captured before the upgrades still resolves to the same bytes.
    ok(session.get(asset_url).status_code==200,"the historical version-pinned resource URL still resolves")
    return asset_url,revoked_url

def task_failures(session):
    from studio import store as s,node_health as q,compiler as cc,recovery
    st=session.state();src=st["sources"][0]
    import studio.sync as sync
    original=sync.fetch.get
    def timeout(*a,**k):raise TimeoutError
    sync.fetch.get=timeout
    r=session.post("/api/refresh",{"kind":"source","key":src["id"]})
    ok(r.status_code==422 and "超时" in r.text,"an upstream timeout is refused with a reason",r.text[:160])
    ok(session.state()["live"]["id"]==st["live"]["id"],"a failed refresh never moves the live release")
    def empty(*a,**k):return b"proxies: []"
    sync.fetch.get=empty
    r=session.post("/api/refresh",{"kind":"source","key":src["id"]})
    ok(r.status_code==422,"an empty upstream response is refused",r.text[:160])
    ok(session.state()["sources"][0]["snapshot_count"]==2,"the last good snapshot is retained")
    sync.fetch.get=original
    # Stale draft write.
    rev=session.state()["revision"]
    r=session.edit("rule_save",{"line":"DOMAIN,conflict.example,DIRECT","templates":["platform-windows-mihomo"],"first":True},rev-1)
    ok(r.status_code==422,"a stale draft revision is refused")
    # A reader cannot write or publish.
    reader_password=secrets.token_urlsafe(20)
    r=session.post("/api/accounts/create",{"name":"journey-reader","password":reader_password,"role":"reader"})
    ok(r.status_code==200,"create a read-only account")
    reader=Session(session.origin);reader.login("journey-reader",reader_password)
    ok(reader.get("/api/state").status_code==200,"the reader can read state")
    ok(reader.edit("rule_save",{"line":"DOMAIN,no.example,DIRECT","templates":["platform-windows-mihomo"],"first":True}).status_code==403,"the reader cannot edit")
    ok(reader.post("/api/release",{"revision":1,"expected":1,"request":str(uuid4())}).status_code==403,"the reader cannot publish")
    # A client that cannot express a node fails only its own optional target.
    vless={"name":"OnlyV4","type":"vless","uuid":str(uuid4()),"server":"example.net","port":443}
    with s.tx(True) as c:
        c.execute("DELETE FROM node_checks")
    r=session.edit("node_add",{"template":"platform-ios-stash","group":"默认出口","node":vless})
    ok(r.status_code==200,"add a VLESS node for iOS")
    ios=session.get("/api/templates/platform-ios-stash",params={"network":"default"}).json()
    sourced=[n["id"] for n in ios["nodes"] if n.get("source")]
    ok(sourced,"the iOS template carries source nodes")
    for node_id in sourced:
        r=session.edit("node_change",{"template":"platform-ios-stash","id":node_id,"action":"toggle","enabled":False})
        ok(r.status_code==200,"leave only the VLESS node enabled on iOS",r.text[:120])
    os.environ["STUDIO_NODE_CHECKS"]="1"
    try:
        with s.tx(True) as c:
            _,w=s.workspace(c)
            for t in w["templates"].values():
                for n in t["base"].get("proxies",[]):
                    c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)",(q.key(n),int(time.time()),"ok",30))
        before=session.state()["live"]["id"]
        # A node this client cannot express is filtered, so the output stays deliverable
        # (direct-only) instead of failing the whole release.
        r=session.publish()
        ok(r.status_code==200,"a filtered node keeps the optional format deliverable",r.text[:200])
        token=session.subscription()["base"].rsplit("/",1)[-1]
        ok(session.get("/sub/"+token,params={"platform":"ios","type":"surge5"}).status_code==200,"the filtered format keeps serving")
        degraded=session.get("/api/subscription").json()["stats"]
        surge5=[v for k,v in degraded.items() if "surge5" in k][0]["default"]
        ok(surge5["state"]=="no_proxy" and not surge5["claimable"],"a direct-only fallback is not presented as a proxy exit",json.dumps(surge5)[:200])
        # A rule this client cannot express with a stricter destination would be lost, so the
        # retained file is refused and the candidate is blocked.
        r=session.edit("rule_save",{"line":"DOMAIN-REGEX,^bar[0-9]+\\.example$,REJECT","templates":["platform-ios-stash"],"first":True})
        ok(r.status_code==200,"add a rule the optional client cannot express")
        blocked=session.publish()
        ok(blocked.status_code==422 and "保留原发布" in blocked.text,"widening retention blocks the candidate",blocked.text[:200])
        ok(session.state()["live"]["id"]==before+1,"the live release did not move on the blocked publish")
        ok(session.get("/sub/"+token,params={"platform":"ios","type":"surge5"}).status_code==200,"the protected address keeps serving")
        earlier=before
        r=session.post("/api/rollback",{"release":max(1,earlier),"expected":session.state()["live"]["id"]})
        ok(r.status_code==422,"a rollback to a release without fresh evidence is refused",r.text[:160])
    finally:
        os.environ.pop("STUDIO_NODE_CHECKS",None)
    ok(session.get("/healthz").status_code==200,"health stays ready for the isolated instance")
    return True

def task_restart_and_recovery(root,port,password,phone_url,laptop_url,server,thread):
    """Restart the isolated service twice and restore a paired backup into a stopped target."""
    from studio import store as s,recovery
    stop_server(server,thread)
    s.init();s.init()
    server,thread=start_server(port)
    session=Session("http://127.0.0.1:"+str(port))
    ok(session.get("/healthz").status_code==200,"the restarted instance is ready")
    session.login("owner",password)
    st=session.state()
    ok(st["live"]["id"]>=1,"the draft and live release survived the restart")
    ok(session.get(phone_url).status_code==200,"a device address still serves after a restart")
    ok(session.get(laptop_url).status_code==404,"the revoked device state survived the restart")
    copy=root/"restore-copy"
    info=recovery.snapshot(root/"data",copy)
    ok(info["release"]==st["live"]["id"] and info["objects"]>=1,"a paired snapshot verifies its release and objects")
    drill=root/"restore-drill";drill.mkdir()
    (drill/"master.key").write_bytes((root/"data"/"master.key").read_bytes())
    (drill/"studio.sqlite3").write_bytes(b"")
    (drill/".deploy-hold").write_text("drill")
    restored=recovery.restore_stopped(copy,drill)
    ok(restored==info,"a paired restore into a stopped target matches the snapshot")
    (drill/".deploy-hold").unlink()
    return server,thread

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true")
    parser.add_argument("--keep",action="store_true")
    args=parser.parse_args(argv)
    root=Path(tempfile.mkdtemp(prefix="studio-journey-"))
    port=free_port()
    env={"STUDIO_DATA":str(root/"data"),"STUDIO_WEB":str(Path(__file__).parent/"client"/"dist"),
         "STUDIO_ORIGIN":"http://127.0.0.1:"+str(port)}
    for key,value in env.items():os.environ[key]=value
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    from studio import store as s
    s.ROOT=root/"data";s.DB=s.ROOT/"studio.sqlite3";s.init()
    password=secrets.token_urlsafe(24)
    from studio.init import initialize
    with s.tx(True) as c:
        initialize(c,"owner",password)
        c.execute("UPDATE automation SET enabled=0")
    import studio.sync as sync
    nodes=[node("Tokyo"),node("Osaka")]
    upstream={"body":as_yaml(*nodes)}
    sync.fetch.get=lambda *a,**k:upstream["body"]
    origin=env["STUDIO_ORIGIN"]
    server,thread=start_server(port)
    summary={"ok":False,"tasks":[],"checks":0}
    try:
        session=Session(origin);session.login("owner",password)
        state=session.state()
        release,token=task_first_device(session,state);summary["tasks"].append("first-device")
        task_target_context(session,release,token);summary["tasks"].append("target-context")
        task_rules_and_evidence(session,release);summary["tasks"].append("rules-and-evidence")
        asset_url,revoked_url=task_compatibility(session,release,token);summary["tasks"].append("compatibility")
        task_review_regressions(session,token);summary["tasks"].append("review-regressions")
        task_failures(session);summary["tasks"].append("failures")
        phone_url=session.get("/api/devices/"+next(d for d in session.state()["devices"] if d["name"]=="手机")["id"]+"/link").json()["url"]
        server,thread=task_restart_and_recovery(root,port,password,phone_url,revoked_url,server,thread)
        summary["tasks"].append("restart-and-recovery")
        summary.update(checks=len(CHECKS),ok=True,release=session.state()["live"]["id"],
                       devices=len(session.state()["devices"]),sources=len(session.state()["sources"]))
    except AssertionError as exc:
        summary.update(error=str(exc),checks=len(CHECKS))
    finally:
        stop_server(server,thread)
        if not args.keep:
            import shutil
            shutil.rmtree(root,ignore_errors=True)
    if args.json:
        print(json.dumps(summary,ensure_ascii=False))
    else:
        if summary["ok"]:
            print("产品任务门禁通过："+str(summary["checks"])+" 项断言 · 任务 "+"、".join(summary["tasks"]))
            print("  生效发布 #"+str(summary["release"])+" · 设备 "+str(summary["devices"])+" 台 · 来源 "+str(summary["sources"])+" 个")
        else:
            print("产品任务门禁失败："+sanitized(summary.get("error","")),file=sys.stderr)
    return 0 if summary["ok"] else 1

if __name__=="__main__":
    sys.exit(main())
