"""Consume only a trusted local export; atomically publish or leave draft and live unchanged."""
import argparse,base64,copy,gzip,hashlib,json,sys
from urllib.parse import unquote
from . import compiler as cc,store as s,model,inventory
from .dialects import normalize

def try_omnisub(rows):
    from .converter import sidecar
    from .ingress import _NODE_PROFILE
    count={"exact":0,"preserved":0,"surge_lines":0,"shadowrocket_links":0,"responses":0}
    output=[]
    for start in range(0,len(rows),6):
        batch=[normalize(n,"mihomo") for n in rows[start:start+6]]
        wire=[{**n,"auth":n["password"]} if n["type"]=="hysteria2" else n for n in batch]
        inline="data:text/plain;base64,"+base64.b64encode(cc.dump({"proxies":wire}).encode()).decode()
        params={"config":_NODE_PROFILE,"list":"true","upload":"false","insert":"false","emoji":"false","sort":"false","url":inline}
        def read(target,**extra):
            try:
                data=sidecar({**params,"target":target,**extra});count["responses"]+=1;return data
            except ValueError:return b""
        parsed=cc.load(read("clash"))
        index={}
        for v in (parsed.get("proxies",[]) if isinstance(parsed,dict) else []):
            if isinstance(v,dict):
                name=v.get("name");index[name]=v if name not in index else None
        for src in batch:
            conv=index.get(src["name"])
            try:conv=normalize(conv,"mihomo") if conv else None
            except (ValueError,KeyError,TypeError):conv=None
            exact=conv is not None and s.encode(conv)==s.encode(src)
            output.append(conv if exact else src);count["exact" if exact else "preserved"]+=1
        # Surge lines / Shadowrocket URI lists cannot replace a full policy file.
        surge=read("surge",ver="5").decode(errors="replace")
        count["surge_lines"]+=sum(" = " in line and not line.startswith(("#",";")) for line in surge.splitlines())
        sr=read("shadowrocket")
        try:sr=base64.b64decode(b"".join(sr.split()),validate=True)
        except ValueError:pass
        count["shadowrocket_links"]+=sum(b"://" in line for line in sr.splitlines())
    return output,count

def convert_snapshot(doc):
    probes={}
    for t in doc["targets"].values():
        if t["engine"]=="mihomo":
            rows=cc.load(t["yaml"])["proxies"];key=s.digest(s.encode(rows))
            if key not in probes:probes[key]=try_omnisub(rows)
    if not probes or not all(r[1]["responses"] for r in probes.values()):raise ValueError("OmniSub 无有效响应")
    return probes

def promote(c,doc,expected,live_id,probes,first=False):
    rev,w=s.workspace(c)
    active=c.execute("SELECT release FROM live").fetchone()[0]
    if (rev,active)!=(expected,live_id):raise ValueError("草稿或发布已变化，拒绝覆盖")
    digest=hashlib.sha256(s.encode({k:v for k,v in doc.items() if k!="ownership"})).hexdigest()
    if w.get("launch_digest")==digest:return {"unchanged":True,"release":active,"build":w["origin_build"]}
    if doc["build"]<w.get("origin_build",0):raise ValueError("来源构建比当前基线旧")
    if not first and (w.get("launch_revision")!=rev or c.execute("SELECT revision FROM releases WHERE id=?",(active,)).fetchone()[0]!=rev):raise ValueError("草稿有独立修改，请先审阅后合并")
    if first and (w.get("launch_digest") or rev!=3 or active!=3 or w.get("origin_build")!=437):raise ValueError("首发只接受已审阅的基线")
    if set(w["sources"])!=set(doc["sources"]):raise ValueError("来源清单有变，请核对后更新")
    old=copy.deepcopy(w)
    keys=set(w["templates"])
    linux=[k for k,t in doc["targets"].items() if (t["platform"],t["engine"])==("linux","mihomo")]
    if len(linux)==1 and "platform-linux" not in w["profiles"]:
        k=linux[0];keys.add(k);w["templates"][k]=dict(name="Linux / Mihomo",platform="linux",engine="mihomo",policy="default")
        w["profiles"]["platform-linux"]=dict(name="Linux",platform="linux",policy="default",adapters={"mihomo":k})
    checked=0;resource_cache={};summary={}
    for k in sorted(keys):
        if k not in doc["targets"]:raise ValueError("找不到已绑定的平台产物，请人工合并")
        src=doc["targets"][k];t=w["templates"][k]
        if any(t[x]!=src[x] for x in ("engine","platform")):raise ValueError("平台映射改变")
        cfg=cc.load(src["yaml"])
        if cfg.get("proxy-providers") or not cfg.get("proxies") or not cfg.get("proxy-groups"):raise ValueError("来源没有完整节点或策略组")
        rows=cfg["proxies"]
        if t["engine"]=="mihomo":
            h=s.digest(s.encode(rows))
            cfg["proxies"],summary[h]=probes[h]
            if [normalize(n,"mihomo") for n in rows]!=cfg["proxies"]:raise ValueError("转换改变了节点")
        for entry in cfg.get("rule-providers",{}).values():
            if entry.get("type","http")!="http":continue
            prefix="{FEED}/res/rule/";url=entry.get("url","")
            if not url.startswith(prefix):raise ValueError("发现无法冻结的规则资源")
            name=unquote(url[len(prefix):]);ref=doc["resources"][name]
            if ref["format"]!=entry.get("format","yaml") or ref["behavior"]!=entry["behavior"]:raise ValueError("规则集格式不匹配")
            if name not in resource_cache:
                body=base64.b64decode(ref["body"],validate=True)
                if not body:raise ValueError("规则资源为空")
                resource_cache[name]=s.put_blob(c,body)
                meta=w["resources"].setdefault(name,{})
                meta.update(blob=resource_cache[name],kind=ref["kind"],format=ref["format"],behavior=ref["behavior"])
                if ref.get("repo_file"):meta["repo_file"]=ref["repo_file"]
            entry["url"]="studio:"+resource_cache[name]
        order=[]
        for line in dict.fromkeys(cfg.pop("rules")):
            rid="r"+hashlib.sha256(line.encode()).hexdigest()[:20]
            if w["rules"].setdefault(rid,line)!=line:raise ValueError("规则标识冲突")
            order.append(rid)
        t.update(base=cfg,order=order);checked+=1
    w["policies"]["default"]["order"]=model.common_order([w["templates"][k]["order"] for k in sorted(keys)])
    w.update(origin_build=doc["build"],launch_digest=digest,launch_revision=rev+1)
    if "ownership" in doc:
        from .source_index import install
        for row in w["sources"].values():
            if row.get("index_build"):
                for k in ("index_build","owned","raw_names","ignored","group","scope","template"):row.pop(k,None)
        install(c,w,doc["build"],doc["ownership"])
    inventory.reconcile(w,old)
    c.execute("UPDATE draft SET revision=?,body=?",(rev+1,s.encode_workspace(w)))
    from .node_health import AwaitingChecks,strict,decision
    if strict(c):
        try:decision(c,w)
        except AwaitingChecks:
            # The worker must be able to see the new draft to test newly imported credentials.
            for key in keys:
                t=w["templates"][key]
                if cc.compile_template(w,t)[0]["rules"]!=list(dict.fromkeys(cc.load(doc["targets"][key]["yaml"])["rules"])):raise ValueError("来源规则顺序改变")
            s.event(c,"首发来源同步","已写入新基线，等待节点检测")
            return dict(release=active,revision=rev+1,build=doc["build"],pending=True)
    release=cc.publish(c,"首发来源同步",rev+1)
    for tid in keys:
        row=w["templates"][tid]
        local,_=cc.compile_template(w,row)
        if local["rules"]!=list(dict.fromkeys(cc.load(doc["targets"][tid]["yaml"])["rules"])):raise ValueError("发布规则顺序改变")
    status=json.loads(s.unseal(c.execute("SELECT body FROM client_catalogs WHERE release=?",(release,)).fetchone()[0]))
    entries=[e for nets in status["targets"].values() for e in nets.values()]
    return dict(release=release,revision=rev+1,build=doc["build"],templates=checked,resources=len(resource_cache),outputs=len(entries),
                retained=sum("retained_from" in e for e in entries),omnisub=list(summary.values()))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--revision",type=int,required=True);a.add_argument("--release",type=int,required=True);a.add_argument("--first",action="store_true");a.add_argument("--check",action="store_true")
    args=a.parse_args()
    with gzip.GzipFile(fileobj=sys.stdin.buffer) as stream:data=stream.read(120_000_001)
    if len(data)>120_000_000:raise ValueError("基线包过大")
    doc=json.loads(data);probes=convert_snapshot(doc)
    with s.tx(True) as c:
        result=promote(c,doc,args.revision,args.release,probes,args.first)
        if args.check:c.rollback()
    print(json.dumps(result))
