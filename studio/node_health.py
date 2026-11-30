"""Evidence follows the exact node settings, not its display name or the source's last refresh."""
from concurrent.futures import ThreadPoolExecutor
import os
import time
from . import store as s
from .dialects import normalize

FRESH=24*3600
RECHECK=6*3600
RETRY=3600
DDL="""
CREATE TABLE IF NOT EXISTS node_checks(key TEXT PRIMARY KEY, at INTEGER NOT NULL, status TEXT NOT NULL, ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS node_rechecks(key TEXT PRIMARY KEY, requested INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS private_routes(key TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(key,name));
CREATE TABLE IF NOT EXISTS node_gate(id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, signature TEXT NOT NULL);
INSERT OR IGNORE INTO node_gate VALUES(1,0,'');
"""

def key(n):
    n={k:v for k,v in normalize(n,"mihomo").items() if v is not None};n.pop("name",None)
    for k in ("benchmark-url","benchmark-timeout","benchmark-disabled"):n.pop(k,None)
    return s.digest(s.encode(n))

def private_routes(c):
    return {(r[0],r[1]) for r in c.execute("SELECT key,name FROM private_routes")}

def dedicated(n,private):
    return n.get("type")=="wireguard" and (key(n),n["name"]) in private

def inventory(w,private=()):
    return {key(n):n for t in w["templates"].values() for n in t["base"].get("proxies",[]) if not dedicated(n,private) and not t.get("identity",{}).get("node",{}).get(n["name"],{}).get("disabled")}

def evidence(c):
    return {r[0]:(r[1],r[2],r[3]) for r in c.execute("SELECT key,at,status,ms FROM node_checks")}

def status(k,ev,now):
    when,result,ms=ev.get(k,(0,"pending",0))
    return ("stale" if when and now-when>=FRESH else result),when,ms

def strict(c):
    return os.getenv("STUDIO_NODE_CHECKS")=="1" or bool(c.execute("SELECT enabled FROM node_gate").fetchone()[0])

class AwaitingChecks(ValueError):pass

def decision(c,w,now=None):
    now=int(time.time()) if now is None else now
    private=private_routes(c)
    if not c.execute("SELECT enabled FROM node_gate").fetchone()[0] and any(n.get("type")=="wireguard" and n.get("benchmark-disabled") and not dedicated(n,private) for t in w["templates"].values() for n in t["base"].get("proxies",[])):
        raise ValueError("首次启用前请核对已有专用隧道，现有订阅继续使用上一版")
    keys=inventory(w,private);ev=evidence(c)
    states={k:status(k,ev,now)[0] for k in keys}
    if (w.get("workspace_generation")!=3 or "ok" not in states.values()) and any(v in ("pending","stale") for v in states.values()):raise AwaitingChecks("节点检测尚未完成或已过期；现有订阅继续使用上一版")
    good={k for k,v in states.items() if v=="ok"}
    if keys and not good:raise ValueError("没有节点通过连接检测，保留上一版订阅")
    return good,s.digest(s.encode(sorted(good)))

def run_batch(limit=18):
    from .node_probe import measure
    now=int(time.time())
    with s.tx() as c:
        _,w=s.workspace(c); pool=inventory(w,private_routes(c));ev=evidence(c)
        queued={r[0]:r[1] for r in c.execute("SELECT key,requested FROM node_rechecks")}
    due=[k for k in pool if k in queued or k not in ev or now-ev[k][0]>=(RECHECK if ev[k][1]=="ok" else RETRY)]
    due.sort(key=lambda k:(k not in queued,ev.get(k,(0,))[0]))
    due=due[:limit]
    if not due:return 0
    # No write lock during network I/O. Old credentials never qualify a replacement.
    with ThreadPoolExecutor(max_workers=4) as ex:
        for k,res in zip(due,ex.map(measure,(pool[k] for k in due))):
            with s.tx(True) as c:
                c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)",(k,int(time.time()),*res))
                c.execute("DELETE FROM node_rechecks WHERE key=? AND requested=?",(k,queued.get(k,-1)))
    return len(due)

def project(cfg,removed):
    """Remove ineligible leaves, preserve rule order and fail closed for a directly targeted leaf or empty group."""
    if not removed:return 0
    from . import compiler as cc,inventory as inv
    gone=set(removed)
    # A nested empty region and a chain that depends on it cannot remain candidates.
    empty_groups=set()
    while True:
        unavailable=gone|empty_groups
        hops={n["name"] for n in cfg.get("proxies",[]) if n.get("dialer-proxy") in unavailable}
        regions={g["name"] for g in cfg.get("proxy-groups",[]) if g.get("proxies")
                 and set(g["proxies"])<=unavailable and not g.get("use")
                 and not any(g.get(k) for k in ("include-all","include-all-proxies","include-all-providers"))}
        if hops<=gone and regions<=empty_groups:break
        gone.update(hops);empty_groups.update(regions)
    cfg["proxies"]=[n for n in cfg.get("proxies",[]) if n["name"] not in gone]
    for g in cfg.get("proxy-groups",[]):
        if g["name"] in empty_groups:
            g["type"]="select";g["proxies"]=["REJECT"]
        elif "proxies" in g:g["proxies"]=[v for v in g["proxies"] if v not in gone|empty_groups]
    cfg["rules"]=[inv.target(line,cc.rule_target(line),"REJECT") if cc.rule_target(line) in gone else line for line in cfg["rules"]]
    return len(empty_groups)


def verify_rollback(c,rid):
    """An archived feed can be restored online only while its delivered egresses still have evidence."""
    import json
    from . import compiler as cc
    row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()
    if not row:raise ValueError("目标版本没有经过节点检测的交付记录")
    catalog=json.loads(s.unseal(row[0]));seen=set();ev=evidence(c);private=private_routes(c);now=int(time.time())
    for nets in catalog["targets"].values():
        for ent in nets.values():
            if not ent.get("qualified") or ent.get("retained_from"):raise ValueError("目标版本未完整检测节点，请恢复为草稿并重新发布")
            if ent.get("format")=="conf" or ent["config"] in seen:continue
            seen.add(ent["config"])
            for n in cc.load(s.read_blob(c,ent["config"])).get("proxies",[]):
                if not dedicated(n,private) and status(key(n),ev,now)[0]!="ok":
                    raise ValueError("目标版本含失效或已过期的节点，请恢复为草稿并重新发布")
