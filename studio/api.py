import asyncio
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import JSONResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from . import compiler as cc, store as s, service, access

ORIGIN=os.environ.get("STUDIO_ORIGIN","https://v2.magichub.top:8443").rstrip("/")
ORIGINS={urlsplit(v).netloc.lower():v for v in [ORIGIN,*os.getenv("STUDIO_ORIGIN_ALIASES","").split(",")] if v}
request_origin=ContextVar("studio_origin",default=ORIGIN)
COOKIE="studio_session"
WEB=Path(os.getenv("STUDIO_WEB",str(Path(__file__).parent/"web")))
if not WEB.exists():WEB=Path(__file__).parent/"client/dist"
attempts={}; limiter=Lock()
def tick():
    with s.tx(True) as c:
        row=c.execute("SELECT enabled,failed_revision FROM automation").fetchone()
        draft=c.execute("SELECT revision FROM draft").fetchone()
        from . import node_health
        if row["enabled"] and draft and (row["failed_revision"]!=draft[0] or node_health.strict(c)):
            c.execute("SAVEPOINT candidate")
            try: cc.publish(c,"自动发布",draft[0])
            except (KeyError,ValueError,TypeError) as e:
                c.execute("ROLLBACK TO candidate")
                c.execute("UPDATE automation SET failed_revision=?,error=?",(draft[0],str(e)[:240] if isinstance(e,ValueError) else "候选配置缺少必需字段"))
            else:c.execute("UPDATE automation SET failed_revision=NULL,error=''")
            c.execute("RELEASE candidate")
def deployment_held():
    return (s.ROOT / ".deploy-hold").exists()

async def qualification_worker():
    from . import node_health
    while True:
        await asyncio.sleep(5)
        if deployment_held():continue
        try:
            with s.tx() as c:enabled=node_health.strict(c)
            if enabled:
                await asyncio.to_thread(node_health.run_batch)
        except Exception:
            import logging
            logging.getLogger(__name__).error("节点检测未完成，将重试")
            await asyncio.sleep(20)

async def worker():
    while True:
        await asyncio.sleep(35)
        if deployment_held():
            continue
        try:
            from .sync import due
            await asyncio.to_thread(due)
            await asyncio.to_thread(tick)
            from .maintenance import backup
            await asyncio.to_thread(backup)
            from .telemetry import alert
            await asyncio.to_thread(alert)
        except Exception:
            import logging
            logging.getLogger(__name__).error("自动任务未完成，稍后重试")
@asynccontextmanager
async def lifespan(app):
    s.init(); tasks=[asyncio.create_task(f()) for f in (worker,qualification_worker)]
    try:yield
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
app=FastAPI(title="MagicPanel Studio",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
@app.middleware("http")
async def protect(req,call):
    if deployment_held() and (req.url.path != "/healthz" or req.method != "GET"):
        return JSONResponse({"detail":"服务正在更新，请稍后重试"},503,headers={"Retry-After":"15","Cache-Control":"no-store"})
    origin=ORIGINS.get(req.headers.get("host","").lower(),ORIGIN)
    if req.method not in ("GET","HEAD","OPTIONS"):
        if req.headers.get("origin") not in (None,origin) or req.headers.get("x-studio")!="1":
            return JSONResponse({"detail":"请求来源无效"},403)
        length=req.headers.get("content-length","0")
        if not length.isascii() or not length.isdigit():return JSONResponse({"detail":"请求长度无效"},400)
        if req.headers.get("transfer-encoding") and not req.headers.get("content-length"):
            return JSONResponse({"detail":"请提供请求长度"},411)
        if len(length)>9 or int(length)>4_000_000:
            return JSONResponse({"detail":"请求过大"},413)
    marker=request_origin.set(origin)
    try:resp=await call(req)
    finally:request_origin.reset(marker)
    resp.headers["Cache-Control"]="no-store"
    resp.headers["X-Content-Type-Options"]="nosniff"
    resp.headers["Referrer-Policy"]="no-referrer"
    resp.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    return resp
@app.exception_handler(ValueError)
async def value_error(req,e): return JSONResponse({"detail":str(e)[:300]},422)
@app.exception_handler(KeyError)
async def key_error(req,e):return JSONResponse({"detail":"缺少字段或引用记录不存在"},422)
def actor(req:Request):
    token=req.cookies.get(COOKIE,"")
    with s.tx() as c:
        row=c.execute("SELECT user FROM sessions WHERE digest=? AND expires>?",(s.digest(token.encode()),time.time())).fetchone()
        if not row:raise HTTPException(401,"请登录")
        access.check(c,row[0],req.method,req.url.path.removeprefix("/api/"))
    return row[0]
@app.get("/healthz")
def health():
    with s.tx() as c:ready=c.execute("SELECT release FROM live").fetchone()
    return JSONResponse({"ready":bool(ready),"service":"studio"},200 if ready else 503)
@app.post("/api/login")
def login(p:dict,req:Request):
    user=str(p.get("username",""))[:160]; pw=str(p.get("password",""))[:4096]
    ip=req.client.host if req.client else "unknown"
    now=time.time()
    with limiter:
        for k in list(attempts):
            if attempts[k] and attempts[k][-1]<now-300: del attempts[k]
        for k in (("ip",ip),("user",user)):
            q=attempts.setdefault(k,deque(maxlen=15))
            if len([x for x in q if x>now-300])>=12:raise HTTPException(429,"稍后再试")
    with s.tx() as c: row=c.execute("SELECT salt,verifier FROM users WHERE name=?",(user,)).fetchone()
    test=hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(row[0] if row else "0"*32),600000).hex()
    if not row or not hmac.compare_digest(row[1],test):
        """Only failed attempts count against the limit; a successful sign-in never locks the account."""
        with limiter:
            for k in (("ip",ip),("user",user)):attempts.setdefault(k,deque(maxlen=15)).append(now)
        raise HTTPException(401,"账号或密码不正确")
    tok=secrets.token_urlsafe(40)
    with s.tx(True) as c:
        c.execute("DELETE FROM sessions WHERE expires<=?",(now,))
        c.execute("INSERT INTO sessions VALUES(?,?,?)",(s.digest(tok.encode()),user,int(now)+43200))
    resp=JSONResponse({"user":user})
    resp.set_cookie(COOKIE,tok,secure=ORIGIN.startswith("https:"),httponly=True,samesite="strict",max_age=43200)
    return resp
@app.post("/api/logout")
def logout(req:Request,user=Depends(actor)):
    with s.tx(True) as c:c.execute("DELETE FROM sessions WHERE digest=?",(s.digest(req.cookies[COOKIE].encode()),))
    resp=JSONResponse({});resp.delete_cookie(COOKIE);return resp
@app.get("/api/state")
def state(user=Depends(actor)):
    with s.tx() as c:return dict(user=user,role=access.role(c,user),**service.summary(c))
@app.get("/api/templates/{tid}")
def template(tid:str,network:str="default",user=Depends(actor)):
    from .routing import effective
    with s.tx() as c:
        _,w=s.workspace(c)
        view=service.template_detail(effective(w,w["templates"][tid],network),w,tid)
        if access.role(c,user) not in ("admin","editor"):view["settings"]={}
        from . import node_health as q
        private=q.private_routes(c);ev=q.evidence(c);queued={r[0] for r in c.execute("SELECT key FROM node_rechecks")}
        for row,n in zip(view["nodes"],w["templates"][tid]["base"].get("proxies",[])):
            k=q.key(n);status,at,ms=q.status(k,ev,int(time.time()))
            row.update(health="private" if q.dedicated(n,private) else status,checked=at,ms=ms,queued=k in queued)
        return view
@app.post("/api/node-check")
def queue_node_check(body:dict,user=Depends(actor)):
    from . import node_health as q, inventory
    with s.tx(True) as c:
        if not q.strict(c):raise ValueError("此部署尚未启用节点检测")
        _,w=s.workspace(c);tid=body["template"];id_=body.get("id")
        t=w["templates"][tid]
        nodes=[inventory.node_row(w,tid,id_)[0]] if id_ else t["base"].get("proxies",[])
        private=q.private_routes(c)
        keys={q.key(n) for n in nodes if not q.dedicated(n,private) and not t.get("identity",{}).get("node",{}).get(n["name"],{}).get("disabled")}
        now=int(time.time());ev=q.evidence(c)
        keys={k for k in keys if now-ev.get(k,(0,))[0]>=60}
        c.executemany("INSERT OR IGNORE INTO node_rechecks VALUES(?,?)",[(k,now) for k in keys])
        return {"queued":len(keys)}
@app.get("/api/sources/{sid}/settings")
def source_settings(sid:str,user=Depends(actor)):
    with s.tx() as c:
        row=s.workspace(c)[1]["sources"][sid]
        return JSONResponse({"url":row.get("url","")},headers={"Cache-Control":"private, no-store"})

@app.get("/api/inventory/pool")
def pool_inventory(user=Depends(actor)):
    from .pool import listing
    with s.tx() as c:
        rev,w=s.workspace(c)
        return {"revision":rev,"nodes":listing(c,w)}

@app.get("/api/resources/{name}")
def resource(name:str,user=Depends(actor)):
    with s.tx() as c:
        item=s.workspace(c)[1]["resources"][name]
        return {"content":s.read_blob(c,item["blob"]).decode() if item["format"]=="yaml" else None}
@app.post("/api/edit")
def edit(body:dict,user=Depends(actor)):
    with s.tx(True) as c:
        revision=service.edit(c,user,body["revision"],body["op"],body["data"])
        access.hold_for_review(c,user)
        return {"revision":revision}
@app.post("/api/release")
def release(body:dict,user=Depends(actor)):
    with s.tx(True) as c:
        import uuid
        try:key=str(uuid.UUID(body["request"]))
        except (ValueError,TypeError,KeyError,AttributeError):raise ValueError("发布请求缺少唯一标识") from None
        rev=body["revision"];base=body["expected"]
        done=c.execute("SELECT revision,base,release FROM publish_requests WHERE actor=? AND request=?",(user,key)).fetchone()
        if done:
            if (rev,base)!=tuple(done)[:2]:raise ValueError("该标识已用于另一次发布")
            return {"release":done[2]}
        active=c.execute("SELECT release FROM live").fetchone()
        if base!=(active[0] if active else 0):raise ValueError("生效版本已变化，请重新审阅")
        rid=cc.publish(c,user,rev)
        c.execute("INSERT INTO publish_requests VALUES(?,?,?,?,?)",(user,key,rev,base,rid))
        return {"release":rid}
@app.post("/api/automation")
def automation(body:dict,user=Depends(actor)):
    with s.tx(True) as c:
        c.execute("UPDATE automation SET enabled=?,failed_revision=NULL,error=''",(int(bool(body["enabled"])),));s.event(c,user,"更新自动发布")
    return {"ok":True}
@app.post("/api/rollback")
def rollback(body:dict,user=Depends(actor)):
    with s.tx(True) as c:
        rid=int(body["release"])
        live=c.execute("SELECT release FROM live").fetchone()[0]
        if body.get("expected")!=live:raise ValueError("发布已更新，请刷新")
        if not c.execute("SELECT 1 FROM releases WHERE id=?",(rid,)).fetchone():raise ValueError("版本不存在")
        if c.execute("SELECT 1 FROM catalogs").fetchone() and not c.execute("SELECT 1 FROM catalogs WHERE release=?",(rid,)).fetchone():raise ValueError("此旧版没有统一订阅产物，不能在线回滚")
        from . import node_health
        if node_health.strict(c):node_health.verify_rollback(c,rid)
        c.execute("UPDATE live SET release=?",(rid,));c.execute("UPDATE automation SET enabled=0")
        s.event(c,user,f"回滚至 #{rid}，暂停自动发布")
    return {"release":rid}
@app.get("/api/devices/{did}/link")
def link(did:str,user=Depends(actor)):
    with s.tx() as c:r=c.execute("SELECT token FROM devices WHERE id=?",(did,)).fetchone()
    if not r:raise HTTPException(404)
    return {"url":request_origin.get()+"/feed/"+s.unseal(r[0]).decode()+"/config.yaml"}
def feed_entry(c,token,release=None):
    d=c.execute("SELECT id FROM devices WHERE digest=?",(s.digest(token.encode()),)).fetchone()
    if not d:raise HTTPException(404)
    member=d[0]
    alias=c.execute("SELECT owner FROM device_type_members WHERE member=?",(member,)).fetchone()
    did=alias[0] if alias else member
    device=s.workspace(c)[1]["devices"].get(did,{})
    if not device.get("enabled"):raise HTTPException(404)
    if release is None: row=c.execute("SELECT r.id,r.manifest FROM releases r JOIN live l ON l.release=r.id").fetchone()
    else:row=c.execute("SELECT id,manifest FROM releases WHERE id=?",(release,)).fetchone()
    if not row:raise HTTPException(404)
    manifest=json.loads(s.unseal(row[1]))
    # Historical resource authorization must use the original endpoint when present.
    f=manifest.get(member if release is not None and member in manifest else did)
    if not f:raise HTTPException(404)
    from .device import format_of
    wanted=format_of(device.get("engine",""))
    if f.get("format","yaml")!=wanted or (wanted=="conf" and f.get("engine")!=device.get("engine")):
        raise HTTPException(409,"这台设备的客户端格式已更换，新格式尚未发布；发布完成后再重新导入，地址不会返回另一种语法")
    return did,row[0],f
def raw_response(req,raw,mime):
    tag='"'+s.digest(raw)+'"'
    if req.headers.get("if-none-match")==tag:return Response(status_code=304,headers={"ETag":tag})
    return Response(b"" if req.method=="HEAD" else raw,media_type=mime,headers={"ETag":tag})
@app.api_route("/feed/{token}/config.yaml",methods=["GET","HEAD"])
def feed(token:str,req:Request):
    with s.tx() as c:
        did,rev,f=feed_entry(c,token)
        data=s.read_blob(c,f["config"]);root=request_origin.get()+"/feed/"+token
        if f.get("format")=="conf":
            from .apple import MARK
            raw=data.decode().replace(MARK+"/",f"{root}/r/{rev}/").encode()
        else:
            engine=f.get("engine")
            if not engine:
                row=c.execute("SELECT body FROM catalogs WHERE release=?",(rev,)).fetchone()
                if row:
                    cat=json.loads(s.unseal(row[0]))
                    kinds={eng for p in cat["profiles"].values() for eng,tid in p["adapters"].items()
                           for ent in cat["targets"][tid].values() if ent["config"]==f["config"]}
                    if len(kinds)==1:engine=kinds.pop()
            if not engine and any(n.get("type") in ("hy2","hysteria2") for n in cc.load(data).get("proxies",[])):
                raise ValueError("归档配置未记录目标内核，请使用带平台和格式的统一订阅")
            raw=subs.render(data,root,rev,{"_engine":engine},f.get("yaml_revision",1)) if engine else cc.materialize(data,root,rev)
    # A device token is the only identity that proves who pulled this content. Shared /sub/ links are never attributed.
    if req.method=="GET":
        try:
            from .device import mark_download
            with s.tx(True) as c:mark_download(c,did,f.get("retained_from") or rev)
        except Exception:
            pass
    resp=raw_response(req,raw,"text/plain" if f.get("format")=="conf" else "text/yaml")
    resp.headers["X-Studio-Release"]=str(rev)
    resp.headers["X-Studio-Content-Release"]=str(f.get("retained_from") or rev)
    resp.headers["X-Studio-Device"]=did
    return resp
@app.api_route("/feed/{token}/r/{rev}/{key}",methods=["GET","HEAD"])
def feed_resource(token:str,rev:int,key:str,req:Request):
    with s.tx() as c:
        _,_,f=feed_entry(c,token,rev)
        if key not in (f["resources"] or []):raise HTTPException(404)
        raw=s.read_blob(c,key)
    return raw_response(req,raw,"application/octet-stream")
@app.get("/tools/converter")
@app.get("/")
def index():return FileResponse(WEB/"index.html")
@app.api_route("/favicon.svg",methods=["GET","HEAD"])
@app.api_route("/favicon.ico",methods=["GET","HEAD"])
@app.api_route("/apple-touch-icon.png",methods=["GET","HEAD"])
def brand_icon(req:Request):
    return FileResponse(WEB / req.url.path.rsplit("/",1)[-1])
app.mount("/assets",StaticFiles(directory=WEB/"assets",check_dir=False),name="assets")

from . import assistant as ai
@app.post("/api/assistant")
def assistance(body:dict,user=Depends(actor)):
    with s.tx() as c:rev,w=s.workspace(c)
    return {"revision":rev,**ai.proposal(body["mode"],body.get("text",""),w,body["template"])}
@app.post("/api/node-preview")
def node_preview(body:dict,user=Depends(actor)):
    with s.tx() as c:rev,w=s.workspace(c)
    if body.get("scope")=="pool":
        nodes=ai.parse_nodes(body["text"])
        ai.convert(json.dumps(nodes,ensure_ascii=False),"mihomo")
        return {"revision":rev,"summary":f"将 {len(nodes)} 个手动节点加入共享池，可在节点分组中引用。","op":"pool_nodes","data":{"nodes":nodes}}
    if body.get("scope")=="policy":
        pid=w["templates"][body["template"]]["policy"]
        engines={t["engine"] for t in w["templates"].values() if t["policy"]==pid}
        variants={eng:ai.convert(body["text"],eng) for eng in engines}
        return {"revision":rev,"summary":f"为方案的 {len(engines)} 种引擎添加节点到 "+body["group"],"op":"policy_nodes","data":{"policy":pid,"group":body["group"],"variants":variants}}
    nodes=ai.convert(body["text"],w["templates"][body["template"]]["engine"])
    return {"revision":rev,"summary":f"识别到 {len(nodes)} 个节点","op":"node_batch","data":{"template":body["template"],"group":body["group"],"nodes":nodes}}
@app.get("/api/preview/{tid}")
def preview(tid:str,network:str="default",user=Depends(actor)):
    from .routing import effective
    from . import rule_diff
    with s.tx() as c:
        rev,w=s.workspace(c); t=effective(w,w["templates"][tid],network); cfg,assets=cc.compile_template(w,t)
        line_count=len(cfg["rules"]); old=None
        live=c.execute("SELECT body FROM catalogs JOIN live ON live.release=catalogs.release").fetchone()
        if live:
            ent=json.loads(s.unseal(live[0]))["targets"].get(tid,{}).get(network)
            if ent:old=cc.load(s.read_blob(c,ent["config"]))
        before=(old or {}).get("rules",[]); after=cfg["rules"]
        return {"revision":rev,"rules":line_count,"resources":len(assets),"nodes":len(cfg.get("proxies",[])),
                "sections":[k for k in set(cfg)|set(old or {}) if cfg.get(k)!=(old or {}).get(k)],
                "scope":{"kind":"matching","template":tid,"network":network,
                         "note":"比较的是当前草稿与生效版本在这一平台和线路上的实际匹配顺序。"},
                **rule_diff.compare(before,after)}

@app.post("/api/refresh")
def refresh_source(body:dict,user=Depends(actor)):
    from .sync import refresh
    if body["kind"] not in ("source","resource"):raise ValueError("未知来源类型")
    return refresh(body["kind"],body["key"],user,manual=True)

@app.get("/api/checks")
def checks(user=Depends(actor)):
    with s.tx() as c:return [dict(r) for r in c.execute("SELECT * FROM checks ORDER BY at DESC")]

@app.get("/api/templates/{tid}/yaml")
def template_yaml(tid:str,network:str="default",user=Depends(actor)):
    from .routing import effective
    with s.tx() as c:
        _,w=s.workspace(c);cfg,_=cc.compile_template(w,effective(w,w["templates"][tid],network))
        return {"yaml":cc.dump(cfg)}

from . import subscription as subs
@app.get("/api/subscription")
def subscription_info(user=Depends(actor)):
    from .intent import readiness,ensure as ensure_intent,MODES
    with s.tx(True) as c:
        key=subs.issue(c);_,cat=subs.catalog(c,key)
        _,w=s.workspace(c);intent=ensure_intent(w)
        published=cat.get("intent") or {"mode":"proxy"}
        from .delivery import published_entry
        public_keys=("error","nodes","excluded","empty","retained_from","incompatible","qualified","optional","egress","proxy_exceptions")
        def target_stats(raw):
            entry=published_entry(c,raw)
            return {k:entry[k] for k in public_keys if k in entry}|readiness(entry,published)
        stats={tid:{net:target_stats(entry) for net,entry in nets.items()} for tid,nets in cat["targets"].items()}
        return {"base":request_origin.get()+"/sub/"+key,"profiles":cat["profiles"],"deliveryProfiles":cat.get("deliveryProfiles",cat["profiles"]),"networks":cat["networks"],"stats":stats,
                "intent":{"mode":published["mode"],"mode_name":MODES[published["mode"]],"asked":bool(intent.get("asked"))},
                "draftIntent":{"mode":intent["mode"],"mode_name":MODES[intent["mode"]],"asked":bool(intent.get("asked"))},
                "live":{"id":c.execute("SELECT release FROM live").fetchone()[0]}}
@app.get("/api/config-presets")
def list_presets(user=Depends(actor)):
    from . import presets
    with s.tx() as c:return {"items":presets.rows(c,request_origin.get())}

@app.post("/api/config-presets")
def write_preset(body:dict,user=Depends(actor)):
    from . import presets
    with s.tx(True) as c:
        if body.get("delete"):
            if not c.execute("DELETE FROM config_presets WHERE id=?",(body["id"],)).rowcount:raise ValueError("保存的配置不存在")
            return {}
        return {"id":presets.save(c,body)}

@app.get("/api/subscription/nodes")
def checked_list_info(req:Request,user=Depends(actor)):
    from . import node_lists
    with s.tx() as c:
        row=c.execute("SELECT token FROM subscription_key WHERE id=1").fetchone()
        if not row:raise HTTPException(404)
        _,cat=subs.catalog(c,s.unseal(row[0]).decode())
        _,opts,_=subs.options([*req.query_params.multi_items(),("list","true"),("checked","true")],cat)
        from urllib.parse import urlencode
        meta=node_lists.build(c,cat,opts)[1]
        args=urlencode(dict(template=opts["_profile"],type="clash-classic" if opts.get("_classic") else opts["_engine"],network=opts.get("network","default"),list="true",checked="true"))
        return {**meta,"url":request_origin.get()+"/sub/"+s.unseal(row[0]).decode()+"?"+args if meta["count"] else ""}

@app.post("/api/subscription/rotate")
def subscription_rotate(user=Depends(actor)):
    with s.tx(True) as c:
        subs.issue(c,rotate=True);s.event(c,user,"轮换统一订阅密钥")
    return {"ok":True}
@app.api_route("/sub/{token}",methods=["GET","HEAD"])
def subscription_config(token:str,req:Request):
    with s.tx() as c:return render_subscription(c,token,req,list(req.query_params.multi_items()),request_origin.get()+"/sub/"+token)

@app.api_route("/p/{token}",methods=["GET","HEAD"])
def preset_config(token:str,req:Request):
    from . import presets
    if req.query_params:raise ValueError("保存的配置使用固定选项")
    with s.tx() as c:
        shared,args=presets.resolve(c,token)
        return render_subscription(c,shared,req,list(args.items()),request_origin.get()+"/p/"+token,True)

@app.api_route("/p/{token}/r/{rid}/{key}",methods=["GET","HEAD"])
def preset_resource(token:str,rid:int,key:str,req:Request):
    from . import presets
    with s.tx() as c:
        shared,args=presets.resolve(c,token)
        if args.get("list"):raise HTTPException(404)
        _,cat=subs.catalog(c,shared,rid)
        entry,_,_=subs.options(args.items(),cat)
        if key not in entry.get("resources",[]):raise HTTPException(404)
        raw=s.read_blob(c,key)
        return raw_response(req,raw,"text/plain" if entry.get("format")=="conf" else "application/octet-stream")

def render_subscription(c,token,req,items,root,preset=False):
    rid,cat=subs.catalog(c,token)
    from . import node_health
    entry,opts,name=subs.options(items,cat)
    conf=entry.get("format")=="conf"
    if preset and not opts.get("list"):
        from .intent import readiness
        from .delivery import published_entry
        state=readiness(published_entry(c,entry),cat.get("intent") or {"mode":"proxy"})
        if not state["claimable"]:raise HTTPException(503,state["reason"],headers={"Retry-After":"300"})
    if opts.get("checked") or (opts.get("list") and node_health.strict(c)):
        from . import node_lists
        raw,meta=node_lists.build(c,cat,opts)
        if not meta["count"]:raise HTTPException(503,"暂时没有通过检测且可供此引擎使用的节点",headers={"Cache-Control":"no-store","Retry-After":"300"})
        resp=raw_response(req,raw,"text/yaml" if meta["format"]=="yaml" else "text/plain")
        resp.headers.update({"Cache-Control":"private, no-cache","Content-Disposition":subs.disposition(name,"yaml" if meta["format"]=="yaml" else "txt"),
            "X-Studio-Release":str(rid),"X-Studio-Content-Release":str(rid),"X-Studio-Nodes":str(meta["count"])})
        return resp
    if conf:
        data=s.read_blob(c,entry["config"])
        from .apple import MARK
        from urllib.parse import urlencode
        value=data.decode().replace(MARK+"/",f"{root}/r/{entry.get('retained_from',rid)}/").replace("{FEED_HOST}",urlsplit(request_origin.get()).hostname)
        if opts["_engine"] in ("surge","surge5"):value="#!MANAGED-CONFIG "+root+("" if preset else "?"+urlencode(items))+" interval=86400\n"+value
        raw=value.encode()
    else:
        from .serve_cache import get
        raw=get(entry,rid,root,opts,lambda:subs.render(s.read_blob(c,entry["config"]),root,rid,opts,entry.get("yaml_revision",1)))
    resp=raw_response(req,raw,"text/plain" if conf else "text/yaml")
    resp.headers["Content-Disposition"]=subs.disposition(name,"conf" if conf else "yaml")
    resp.headers["X-Studio-Release"]=str(rid)
    resp.headers["X-Studio-Content-Release"]=str(entry.get("retained_from",rid))
    return resp
@app.api_route("/sub/{token}/r/{rid}/{key}",methods=["GET","HEAD"])
def subscription_resource(token:str,rid:int,key:str,req:Request):
    with s.tx() as c:
        _,cat=subs.catalog(c,token,rid)
        formats={e.get("format","yaml") for plans in cat["targets"].values() for e in plans.values() if key in e["resources"]}
        if not formats:raise HTTPException(404)
        raw=s.read_blob(c,key)
    return raw_response(req,raw,"text/plain" if "conf" in formats else "application/octet-stream")

from . import converter as cv
def conversion_meta(row):
    return {**cv.details(row),"url":request_origin.get()+"/c/"+s.unseal(row["secret"]).decode()}

@app.get("/api/conversions")
def conversion_list(user=Depends(actor)):
    with s.tx() as c:return [conversion_meta(r) for r in c.execute("SELECT * FROM conversions WHERE owner=? ORDER BY built DESC",(user,))]

@app.post("/api/conversions")
def conversion_create(body:dict,user=Depends(actor)):
    token=cv.create(user,body)
    with s.tx() as c:return conversion_meta(cv.lookup(token,c,user))

@app.post("/api/conversions/{token}/refresh")
def conversion_refresh(token:str,user=Depends(actor)):
    return conversion_meta(cv.artifact(token,user,True))

@app.post("/api/conversions/{token}/remove")
def conversion_remove(token:str,user=Depends(actor)):
    with s.tx(True) as c:
        row=cv.lookup(token,c,user);c.execute("DELETE FROM conversions WHERE id=?",(row["id"],))
    return {"ok":True}

@app.api_route("/c/{token}",methods=["GET","HEAD"])
def conversion_read(token:str,req:Request):
    import zlib
    row=cv.artifact(token);info=cv.details(row);raw=zlib.decompress(s.unseal(row["body"]))
    if info["target"] in ("surge","surge5"):raw=(f"#!MANAGED-CONFIG {request_origin.get()}/c/{token} interval=3600\n").encode()+raw
    response=raw_response(req,raw,{"yaml":"text/yaml","json":"application/json"}.get(info["ext"],"text/plain"))
    response.headers["Content-Disposition"]=subs.disposition(info["name"],info["ext"])
    response.headers["X-Studio-Cache"]="stale" if info["failed"] else "ready"
    return response

from . import rule_repo as rr

@app.get("/api/rule-repo")
def repo_list(user=Depends(actor)):
    from .ordering import displayed
    result=rr.catalog()
    with s.tx() as c:result["files"]=displayed(c,"repo-files",dict.fromkeys(sorted(result["files"])))
    return result

@app.get("/api/rule-repo/file")
def repo_file(name:str,user=Depends(actor)):
    return rr.file(name)

@app.get("/api/rule-repo/history")
def repo_history(name:str,user=Depends(actor)):
    return rr.history(name)

@app.post("/api/rule-repo/review")
def repo_review(body:dict,user=Depends(actor)):
    return rr.review(body)

@app.post("/api/rule-repo/commit")
def repo_commit(body:dict,user=Depends(actor)):
    result=rr.commit(body)
    with s.tx(True) as c:s.event(c,user,"提交 magic-sets "+rr.filename(body["name"])+" @ "+result["commit"][:9])
    return result

@app.post("/api/rule-repo/apply")
def repo_apply(body:dict,user=Depends(actor)):
    remote=rr.file(body["name"])
    with s.tx(True) as c:
        result=rr.apply(c,user,body,remote);access.hold_for_review(c,user);return result

@app.get("/api/released-rules")
def released_rules(profile:str,engine:str,network:str="default",asset:str="",offset:int=0,device:str="",user=Depends(actor)):
    from .rule_view import inspect
    with s.tx() as c:return inspect(c,profile,engine,network,asset,offset,device)

@app.get("/api/logs/{kind}")
def log_page(kind:str,page:int=1,through:int|None=None,user=Depends(actor)):
    from . import journal
    with s.tx() as c:return journal.page(c,kind,page,through)

@app.post("/api/logs/{kind}/clear")
def clear_log(kind:str,body:dict,user=Depends(actor)):
    from . import journal
    with s.tx(True) as c:return journal.clear(c,kind,body.get("through"),user,body.get("expected"))

@app.get("/api/status")
def runtime_status(user=Depends(actor)):
    from .operations import status
    with s.tx() as c:return status(c,user)


@app.post("/api/candidate")
def inspect_candidate(body:dict,user=Depends(actor)):
    from .operations import candidate
    # Take a consistent snapshot without holding the live SQLite writer during core checks.
    import sqlite3,tempfile
    with tempfile.TemporaryDirectory() as directory:
        with sqlite3.connect(Path(directory)/"candidate.db") as copy:
            copy.row_factory=sqlite3.Row
            with s.tx() as c:c.backup(copy)
            return candidate(copy,body["revision"])


@app.post("/api/accounts/role")
def grant_role(body:dict,user=Depends(actor)):
    with s.tx(True) as c:access.grant(c,user,body["user"],body["role"],body["expected"])
    return {"ok":True}


@app.post("/api/payload-order")
def payload_order(body:dict,user=Depends(actor)):
    from .payload_order import arrange
    return arrange(body)

@app.get("/api/ordering")
def order_items(kind:str,template:str="",profile:str="",engine:str="",user=Depends(actor)):
    from .ordering import view
    files=rr.catalog()["files"] if kind=="repo-files" else ()
    with s.tx() as c:
        rev,w=s.workspace(c);return view(c,w,rev,kind,template,profile,engine,files)

@app.post("/api/ordering")
def save_order(body:dict,user=Depends(actor)):
    from .ordering import save
    files=rr.catalog()["files"] if body.get("kind")=="repo-files" else ()
    with s.tx(True) as c:save(c,user,body,files)
    return {"ok":True}

@app.get("/api/inventory/refs")
def asset_references(template:str,kind:str,id:str,user=Depends(actor)):
    from . import inventory
    with s.tx() as c:
        _,w=s.workspace(c)
        if kind=="rule":return inventory.rule_refs(w,id)
        if kind!="node":raise ValueError("资源类型无效")
        n,_=inventory.node_row(w,template,id)
        return inventory.references(w,template,n["name"])


@app.get("/api/inventory/rules")
def inventory_rules(template:str,network:str="default",user=Depends(actor)):
    from . import routing,inventory
    with s.tx() as c:
        rev,w=s.workspace(c);t=routing.effective(w,w["templates"][template],network)
        from . import rule_equiv
        return {"revision":rev,"duplicates":rule_equiv.report(w,template),"networks":len(w["networks"]),"conflicts":[{**x,"line":t.get("resolved_rules",{}).get(x["id"],w["rules"][x["id"]])} for x in inventory.conflicts(w,t)],"lines":[t.get("resolved_rules",{}).get(r,w["rules"][r]) for r in t["order"] if not w.get("rule_state",{}).get(r,{}).get("disabled")]}


@app.post("/api/inventory/node")
def export_node(body:dict,user=Depends(actor)):
    from . import inventory
    with s.tx(True) as c:
        _,w=s.workspace(c);n,meta=inventory.node_row(w,body["template"],body["id"])
        s.event(c,user,"查看单个节点配置")
        return {"yaml":cc.dump({"proxies":[n]}),"version":meta["version"]}


@app.get("/api/inventory/compat")
def compatibility(profile:str,engine:str,network:str="default",user=Depends(actor)):
    from . import routing,rule_view,native_scope
    with s.tx() as c:
        rev,w=s.workspace(c);p=w["profiles"][profile]
        if engine not in rule_view.engines(p["platform"]):raise ValueError("平台没有此客户端")
        t=w["templates"][p["adapters"].get("stash") or p["adapters"]["mihomo"]]
        cfg,_=cc.compile_template(w,routing.effective(w,t,network))
        m=p.get("node_adapters",{}).get(engine,{})
        return {"revision":rev,"mapping":m,**native_scope.issues(cfg,engine)}


@app.post("/api/drafts/restore")
def restore_draft(body:dict,user=Depends(actor)):
    with s.tx(True) as c:
        rev,w=s.workspace(c)
        if rev!=body["expected"]:raise ValueError("草稿已变化，请刷新")
        old=c.execute("SELECT body FROM draft_history WHERE revision=?",(body["revision"],)).fetchone()
        if not old:raise ValueError("历史草稿不存在")
        c.execute("UPDATE draft SET body=?,revision=?",(old[0],rev+1))
        c.execute("UPDATE automation SET enabled=0")
        s.event(c,user,"恢复草稿 "+str(body["revision"])+"；自动发布已暂停")
    return {"revision":rev+1}


@app.post("/api/accounts/create")
def create_account(body:dict,user=Depends(actor)):
    name=service.label(body["name"]);pw=body.get("password");r=body.get("role","reader")
    if not isinstance(pw,str) or not 14<=len(pw)<=512 or r not in access.ROLES:raise ValueError("请选择角色，密码须为 14–512 个字符")
    salt=secrets.token_hex(16);verifier=hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),600000).hex()
    with s.tx(True) as c:
        if c.execute("SELECT 1 FROM users WHERE name=?",(name,)).fetchone():raise ValueError("该账号已存在")
        c.execute("INSERT INTO users VALUES(?,?,?)",(name,salt,verifier))
        c.execute("INSERT INTO account_roles VALUES(?,?)",(name,r));s.event(c,user,"创建账号："+name)
    return {"ok":True}


@app.get("/api/metrics")
def metrics(user=Depends(actor)):
    from .telemetry import signals
    with s.tx() as c:values=signals(c)
    return Response("".join(f"studio_{k} {v}\n" for k,v in values.items()),media_type="text/plain")


@app.get("/api/plan")
def plan(template:str,network:str="default",user=Depends(actor)):
    from . import intent
    with s.tx() as c:
        rev,w=s.workspace(c)
        if template not in w["templates"]:raise ValueError("找不到这个草稿模板，请重新选择参照目标")
        from .delivery import published_entry
        try:_,cat=subs.catalog(c,subs.issue(c))
        except HTTPException as exc:
            if exc.status_code!=404:raise
            cat={"targets":{}}
        entry=published_entry(c,cat["targets"].get(template,{}).get(network))
        published=cat.get("intent")
        data=intent.plan(w,template,network,entry,published)
        data.update(revision=rev,scenarios=w.get("scenarios",[]))
        return data


@app.get("/api/scenarios")
def saved_scenarios(user=Depends(actor)):
    with s.tx() as c:return s.workspace(c)[1].get("scenarios",[])


@app.post("/api/replay")
def replay_request(body:dict,user=Depends(actor)):
    from . import replay
    with s.tx() as c:return replay.run(c,body)


@app.get("/api/tuning")
def tuning_view(days:int=7,user=Depends(actor)):
    from . import tuning
    with s.tx() as c:
        _,w=s.workspace(c)
        return tuning.suggest(c,w,window_days=max(1,min(30,days)))


@app.post("/api/tuning/apply")
def tuning_apply(body:dict,user=Depends(actor)):
    from . import tuning,rule_diff
    with s.tx(True) as c:
        rev,w=s.workspace(c)
        if int(body["revision"])!=rev:raise ValueError("草稿已变化，请重新载入建议")
        tid=body["template"]
        if tid not in w["templates"]:raise ValueError("模板已变化，请重新载入建议")
        previous=list(w["templates"][tid]["order"])
        before=cc.compile_template(w,w["templates"][tid])[0]["rules"]
        service.edit(c,user,rev,"tuning_apply",{**body,"expected_order":previous})
        _,after_w=s.workspace(c)
        order=after_w["templates"][tid]["order"]
        after=cc.compile_template(after_w,after_w["templates"][tid])[0]["rules"]
        return {"revision":rev+1,"previous":previous,"order":order,
                "revert":{"op":"rule_order","data":{"template":tid,"order":previous}},
                "preview":rule_diff.compare(before,after)}


@app.get("/api/devices/{did}/state")
def device_state(did:str,user=Depends(actor)):
    from . import device as dev,feedback
    from .intent import readiness
    with s.tx() as c:
        rev,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        live=c.execute("SELECT release FROM live").fetchone()
        manifest={};intent={"mode":"proxy"}
        if live:
            row=c.execute("SELECT manifest FROM releases WHERE id=?",(live[0],)).fetchone()
            manifest=json.loads(s.unseal(row[0])) if row else {}
            catalog=c.execute("SELECT body FROM catalogs WHERE release=?",(live[0],)).fetchone()
            if catalog:intent=json.loads(s.unseal(catalog[0])).get("intent") or intent
        stages=dev.lifecycle(c,w["devices"],manifest,live[0] if live else None)
        from .delivery import published_entry
        entry=published_entry(c,manifest.get(did))
        return {"id":did,"device":w["devices"][did],"lifecycle":stages.get(did,{}),
                "readiness":readiness(entry,intent) if entry else {"state":"missing","reason":"这台设备还没有发布产物。","claimable":False},
                "feedback":feedback.summary(c,did),"receipts":dev.receipts(c,did)}


@app.post("/api/devices/{did}/confirm")
def device_confirm(did:str,body:dict,user=Depends(actor)):
    from . import device as dev
    with s.tx(True) as c:
        _,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        live=c.execute("SELECT release FROM live").fetchone()
        if not live:raise ValueError("尚无生效版本")
        release=int(body.get("content_release") or live[0])
        if release>live[0] or not c.execute("SELECT 1 FROM releases WHERE id=?",(release,)).fetchone():
            raise ValueError("配置版本不存在")
        result=dev.receipt(c,did,"confirm",release,str(body.get("client") or w["devices"][did].get("engine") or ""),
                           str(body.get("version") or ""),str(body.get("note") or ""))
        s.event(c,user,"设备回执："+w["devices"][did]["name"]+" 发布 #"+str(release))
        return result


@app.get("/api/devices/{did}/feedback")
def device_feedback_summary(did:str,user=Depends(actor)):
    from . import feedback
    with s.tx() as c:
        _,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        return feedback.summary(c,did)


@app.post("/api/devices/{did}/feedback")
def device_feedback(did:str,body:dict,user=Depends(actor)):
    from . import feedback
    with s.tx(True) as c:
        _,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        live=c.execute("SELECT release FROM live").fetchone()
        if not live:raise ValueError("尚无生效版本")
        row=c.execute("SELECT download_release FROM device_state WHERE device=?",(did,)).fetchone()
        entry=json.loads(s.unseal(c.execute("SELECT manifest FROM releases WHERE id=?",(live[0],)).fetchone()[0])).get(did)
        if not entry:raise ValueError("这台设备在当前版本没有配置")
        result=feedback.ingest(c,did,body,entry,row[0] if row else None,live[0])
        s.event(c,user,"设备反馈："+w["devices"][did]["name"]+" 命中 "+str(result["accepted"])+" 次")
        return result


@app.post("/api/devices/{did}/feedback/settings")
def device_feedback_settings(did:str,body:dict,user=Depends(actor)):
    from . import feedback
    with s.tx(True) as c:
        _,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        return feedback.configure(c,did,body.get("enabled"),body.get("retention_days"))


@app.post("/api/devices/{did}/feedback/clear")
def device_feedback_clear(did:str,user=Depends(actor)):
    from . import feedback
    with s.tx(True) as c:
        _,w=s.workspace(c)
        if did not in w["devices"]:raise ValueError("设备不存在")
        result=feedback.clear(c,did);s.event(c,user,"清除设备反馈："+w["devices"][did]["name"])
        return result
