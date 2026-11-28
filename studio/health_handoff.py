"""Transfer fresh egress receipts from a trusted shadow on the same host; never copy its draft or release."""
import argparse
import json
import sys
import time
from . import compiler as cc, node_health as q, store as s

def export(c):
    rev,w=s.workspace(c);private=q.private_routes(c);keys=q.inventory(w,private);ev=q.evidence(c);q.decision(c,w)
    return s.seal(s.encode({"version":1,"revision":rev,"workspace":s.digest(s.encode(w)),"at":int(time.time()),
                            "private":sorted(private),"receipts":{k:ev[k] for k in keys}}))

def accept(c,token,rev,release):
    doc=json.loads(s.unseal(token));current,w=s.workspace(c);now=int(time.time())
    if current!=rev or c.execute("SELECT release FROM live").fetchone()[0]!=release:raise ValueError("线上草稿或发布有变，拒绝导入")
    if (doc["version"]!=1 or doc["revision"]!=rev or doc["workspace"]!=s.digest(s.encode(w)) or not 0<=now-doc["at"]<=3600):raise ValueError("检测回执不属于当前草稿或已过期")
    private={tuple(row) for row in doc["private"]}
    for k,name in private:
        from .inventory import owners
        matches=[(tid,n) for tid,t in w["templates"].items() for n in t["base"].get("proxies",[]) if n["name"]==name and q.key(n)==k]
        if not matches or any(n["type"]!="wireguard" or not n.get("benchmark-disabled") or name in owners(w,tid) for tid,n in matches):raise ValueError("专用路由不符合已审阅的本地配置")
    keys=q.inventory(w,private)
    if keys.keys()!=doc["receipts"].keys():raise ValueError("回执未覆盖当前节点")
    for k,(at,status,ms) in doc["receipts"].items():
        if not 0<=now-at<q.FRESH or status not in ("ok","failed","unsupported","unreachable") or not isinstance(ms,int) or (ms>0)!=(status=="ok"):raise ValueError("检测记录无效")
        c.execute("INSERT INTO node_checks VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET at=excluded.at,status=excluded.status,ms=excluded.ms WHERE excluded.at>=node_checks.at",(k,at,status,ms))
    c.executemany("INSERT OR IGNORE INTO private_routes VALUES(?,?)",private)
    c.execute("UPDATE node_gate SET enabled=1")
    rid=cc.publish(c,"节点检测上线",rev,force=True)
    c.execute("UPDATE automation SET failed_revision=NULL,error=''")
    print(f"已发布 #{rid}；核对 {len(keys)} 个公网连接配置，保留 {len(private)} 条内网专用隧道")

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("action",choices=("export","activate"));a.add_argument("--revision",type=int);a.add_argument("--release",type=int);args=a.parse_args()
    if args.action=="export":
        with s.tx() as c:sys.stdout.buffer.write(export(c))
    else:
        if args.revision is None or args.release is None:a.error("必须给出预期草稿与发布号")
        with s.tx(True) as c:accept(c,sys.stdin.buffer.read(2000000),args.revision,args.release)
