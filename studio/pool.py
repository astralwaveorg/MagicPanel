"""Shared inventory and dynamic groups. Match against provider labels, never credentials."""
import copy
import re2
from . import dialects, inventory


def start_shared_defaults(w):
    """Seed untouched installations on their first pool input, without replacing user groups."""
    if w.get("workspace_generation") or w.get("origin_build"):return
    if any(t["base"].get("proxies") or [g["name"] for g in t["base"]["proxy-groups"]]!=["默认出口"] for t in w["templates"].values()):return
    from .rebuild import REGIONS,ALL,DEFAULT
    from .intent import ensure
    mode=ensure(w)["mode"];w["workspace_generation"]=3
    for t in w["templates"].values():
        specs={ALL:{"pattern":"","source":""},**{k:{"pattern":v,"source":""} for k,v in REGIONS.items()}}
        t["node_groups"]=specs;t["policy_groups"]=[DEFAULT]
        w.setdefault("pool_groups",{})[t["policy"]]={k:dict(name=k,type="url-test",**v) for k,v in specs.items()}
        g=t["base"]["proxy-groups"][0];g["proxies"]=["DIRECT"] if mode=="direct" else [ALL,"DIRECT"]
        t["base"]["proxy-groups"].extend({"name":k,"type":"url-test","interval":600,"url":"https://www.gstatic.com/generate_204","proxies":["REJECT"]} for k in specs)


def variants(nodes, engines, udp="inherit"):
    result={}; excluded={}
    for engine in engines:
        rows=[]
        for node in nodes:
            try:
                n=dialects.normalize(copy.deepcopy(node),engine)
                if udp!="inherit":n["udp"]=udp=="on"
                rows.append(n)
            except ValueError:pass
        result[engine]=rows
        excluded[engine]=len(nodes)-len(rows)
    if not any(result.values()):raise ValueError("没有引擎能使用这些节点")
    return result,excluded


def matcher(pattern):
    if not isinstance(pattern,str) or len(pattern)>512:raise ValueError("节点筛选表达式过长")
    try:
        opt=re2.Options();opt.log_errors=False
        return re2.compile(pattern,options=opt)
    except re2.error:raise ValueError("节点筛选须为有效的 RE2 表达式") from None


def output_names(w,sid,raws,reserved=()):
    """Keep upstream names. Only an actual collision gets a provider qualifier."""
    from .compiler import BUILTINS
    from .service import label
    row=w["sources"][sid];prior=row.get("raw_names",{})
    taken=set(BUILTINS)|set(reserved)
    for tid,t in w["templates"].items():
        own=set(row.get("owned_templates",{}).get(tid,row.get("owned",[])))
        taken.update(n["name"] for n in t["base"].get("proxies",[]) if n["name"] not in own)
        taken.update(g["name"] for g in t["base"].get("proxy-groups",[]))
    for other_id,other in w["sources"].items():
        if sid!=other_id:taken.update(other.get("raw_names",{}).values())
    raws=sorted({label(n) for n in raws});out={}
    for raw in raws:
        if raw in prior and prior[raw] not in taken:out[raw]=prior[raw];taken.add(prior[raw])
    for raw in raws:
        if raw in out:continue
        name=raw;index=1
        while name in taken:
            suffix=" · "+row["name"][:50]+(f" {index}" if index>1 else "")
            name=raw[:160-len(suffix)]+suffix;index+=1
        taken.add(name);out[raw]=name
    return out


def members(w,tid,spec):
    t=w["templates"][tid];owned=inventory.owners(w,tid);rx=matcher(spec["pattern"]);src=spec["source"]
    raw={label:name for sid,row in w["sources"].items() for name,label in row.get("raw_names",{}).items() if owned.get(label,("",))[0]==sid}
    out=[]
    for n in t["base"].get("proxies",[]):
        name=n["name"];sid=owned.get(name,("manual",))[0]
        meta=t.get("identity",{}).get("node",{}).get(name,{})
        if meta.get("disabled") or (src and src!=sid):continue
        if name in w.get("dedicated_nodes",[]) and not spec.get("dedicated"):continue
        if rx.search(meta.get("alias") or raw.get(name,name)):out.append(name)
    return out or ["REJECT"]


def sync_groups(w):
    for tid,t in w["templates"].items():
        specs=t.get("node_groups",{})
        for g in t["base"].get("proxy-groups",[]):
            if g["name"] in specs:g["proxies"]=members(w,tid,specs[g["name"]])


def group_save(w,p):
    tid=p["template"];t=w["templates"][tid];policy=t["policy"];prev=p.get("original")
    shared=w.setdefault("pool_groups",{}).setdefault(policy,{})
    scope=p.get("scope","policy" if not prev or prev in shared else "target")
    if scope not in ("policy","target") or prev in shared and scope!="policy":raise ValueError("已共享的节点组需要统一编辑")
    targets=[k for k,v in w["templates"].items() if k==tid or scope=="policy" and v["policy"]==policy]
    for target in targets:save_one_group(w,{**p,"template":target})
    if scope=="policy":
        if prev:shared.pop(prev,None)
        name=p["name"].strip()
        shared[name]={"name":name,"type":p["type"],**t["node_groups"][name]}


def save_one_group(w,p):
    from .group_edit import change
    from .service import label
    tid=p["template"];t=w["templates"][tid];name=label(p["name"]);prev=p.get("original")
    spec={"pattern":p.get("pattern",""),"source":p.get("source","")}
    if t.get("node_groups",{}).get(prev,{}).get("dedicated") or p.get("dedicated"):spec["dedicated"]=True
    if spec["source"] and spec["source"]!="manual" and spec["source"] not in w["sources"]:raise ValueError("所选节点来源不存在")
    if p["type"] not in ("select","url-test","fallback","load-balance"):raise ValueError("节点组类型无效")
    if prev and prev not in t.get("node_groups",{}):
        g=next((g for g in t["base"]["proxy-groups"] if g["name"]==prev),{})
        if group_role(t,g)!="node":raise ValueError("业务策略组不能自动替换为节点筛选")
    change(w,dict(template=tid,name=name,original=prev,type=p["type"],members=members(w,tid,spec)))
    specs=t.setdefault("node_groups",{})
    if prev:specs.pop(prev,None)
    specs[name]=spec


def group_role(t,g):
    if g.get("name") in t.get("node_groups",{}):return "node"
    if g.get("name") in t.get("policy_groups",[]):return "policy"
    nodes={n["name"] for n in t["base"].get("proxies",[])}
    items=set(g.get("proxies",[]))
    return "node" if items and items<=nodes else "policy"


def add_manual(w,nodes):
    from .service import label,uid
    from .assistant import convert
    import json
    if not isinstance(nodes,list) or not 1<=len(nodes)<=3000:raise ValueError("节点数量无效")
    # Validate direct edit API writes as strictly as the preview.
    convert(json.dumps({"proxies":nodes},ensure_ascii=False),"mihomo",subscription=True)
    start_shared_defaults(w)
    targets=w["templates"]
    data,_=variants(nodes,{t["engine"] for t in targets.values()})
    ids={label(n["name"]):uid("m") for n in nodes}
    for tid,t in targets.items():
        rows=data[t["engine"]];old=t["base"].setdefault("proxies",[]);names={v["name"] for v in old}
        for n in rows:
            name=n["name"]
            if name in names:raise ValueError("池中已有同名节点："+name)
            names.add(name);old.append(copy.deepcopy(n))
            t.setdefault("identity",{}).setdefault("node",{})[name]={"id":uid("n"),"version":1,"manual_id":ids[name],"pool":True}
        default_members(w,t,[n["name"] for n in rows])
    for n in nodes:w.setdefault("manual_pool",{})[ids[n["name"]]]={"node":copy.deepcopy(n),"disabled":False}


def default_members(w,t,names):
    from . import intent,service
    if intent.ensure(w)["mode"]=="direct" or not t["order"] or w.get("workspace_generation")==3:return
    last=t["order"][-1];dest=intent.default_group({"rules":[t.get("resolved_rules",{}).get(last,w["rules"][last])]})
    for g in t["base"].get("proxy-groups",[]):
        if g["name"]==dest and g["name"] not in t.get("node_groups",{}) and (g["name"]=="默认出口" or set(g.get("proxies",[]))<={"DIRECT","REJECT"}):
            service.place_members(w,g,names)


def listing(c,w):
    from . import node_health as q
    import time
    ev=q.evidence(c);now=int(time.time());routes=q.private_routes(c);seen={}
    for tid,t in w["templates"].items():
        owned=inventory.owners(w,tid)
        raw={label:name for sid,row in w["sources"].items() for name,label in row.get("raw_names",{}).items() if owned.get(label,("",))[0]==sid}
        for n in t["base"].get("proxies",[]):
            name=n["name"];meta=t["identity"]["node"][name];sid,src=owned.get(name,("",""));key=q.key(n)
            identity=(sid,name,key)
            if identity not in seen:
                status,at,ms=q.status(key,ev,now)
                seen[identity]=dict(name=meta.get("alias") or raw.get(name,name),type=n["type"],source=src,provider=sid,health="private" if q.dedicated(n,routes) else status,templates=[],id=meta["id"],template=tid)
            seen[identity]["templates"].append(tid)
    return list(seen.values())

def hydrate(w,tid):
    """A newly imported or copied template immediately sees the existing shared inventories."""
    from .service import uid
    t=w["templates"][tid];items=t["base"].setdefault("proxies",[]);by_name={n["name"]:n for n in items}
    def put(n):
        name=n["name"];old=by_name.get(name)
        if old is not None and old!=n:raise ValueError("新模板中的节点与共享池同名且参数不同："+name)
        if old is None:items.append(n);by_name[name]=n
    for mid,item in w.get("manual_pool",{}).items():
        try:n=dialects.normalize(copy.deepcopy(item["node"]),t["engine"])
        except ValueError:continue
        put(n);t.setdefault("identity",{}).setdefault("node",{})[n["name"]]={"id":uid("n"),"version":1,"manual_id":mid,"pool":True,"dedicated":n["name"] in w.get("dedicated_nodes",[]),"disabled":item.get("disabled",False)}
    for row in w["sources"].values():
        if row.get("scope")!="pool":continue
        names=[]
        for n in row.get("snapshot_nodes",[]):
            name=row.get("raw_names",{}).get(n["name"])
            if not name:continue
            try:n=dialects.normalize(copy.deepcopy(n),t["engine"])
            except ValueError:continue
            if row.get("udp","inherit")!="inherit":n["udp"]=row["udp"]=="on"
            put({**n,"name":name});names.append(name)
        if "owned_templates" in row:row["owned_templates"][tid]=names
    for name,spec in w.get("pool_groups",{}).get(t["policy"],{}).items():
        if name not in t.get("node_groups",{}):save_one_group(w,{**spec,"template":tid})
    default_members(w,t,[n for n in by_name if not t.get("identity",{}).get("node",{}).get(n,{}).get("disabled")])

def adopt_manual(w,tid,node_id):
    """Link legacy projections only after verifying their name, origin and connection data."""
    from .node_health import key
    from .service import uid
    orig,meta=inventory.node_row(w,tid,node_id);name=orig["name"]
    if meta.get("pool"):return
    ident=key(orig);copies=[];mid=uid("m")
    for k,t in w["templates"].items():
        for n in t["base"].get("proxies",[]):
            if n["name"]!=name:continue
            if name in inventory.owners(w,k) or key(n)!=ident:raise ValueError("另一个模板存在归属或参数不同的同名节点，请在模板节点中分别维护")
            copies.append(t["identity"]["node"][name])
    for m in copies:m.update(manual_id=mid,pool=True)
    w.setdefault("manual_pool",{})[mid]={"node":copy.deepcopy(orig),"disabled":bool(meta.get("disabled"))}
