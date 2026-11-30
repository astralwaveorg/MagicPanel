"""Logical identities belong to a template. Immutable blob hashes still identify release bytes."""
from copy import deepcopy
from uuid import UUID, uuid5, uuid4
from . import compiler as cc
NS=UUID("da747196-e87b-4e39-95f0-e9dfad615dca")


def identity(tid, kind, original):
    return str(uuid5(NS,repr((tid,kind,original))))


def reconcile(w,old=None):
    for tid,t in w["templates"].items():
        for kind,field in (("node","proxies"),("group","proxy-groups")):
            book=t.setdefault("identity",{}).setdefault(kind,{})
            names={x["name"] for x in t["base"].get(field,[])}
            for name in list(book):
                if name not in names:del book[name]
            for name in names:
                if name not in book:book[name]={"id":str(uuid4()) if old is not None else identity(tid,kind,name),"version":1}
            if old and tid in old["templates"]:
                prior=old["templates"][tid]
                before={prior.get("identity",{}).get(kind,{}).get(x["name"],{}).get("id"):x for x in prior["base"].get(field,[])}
                for x in t["base"].get(field,[]):
                    meta=book[x["name"]];prev=before.get(meta["id"])
                    if prev is not None and prev!=x:
                        was=prior["identity"][kind][prev["name"]]["version"];meta["version"]=max(was+1,meta["version"])
    return w


def target(line,old,new):
    items=line.split(",");i=len(items)-1
    while i>0 and items[i].strip().lower() in ("no-resolve","no-track","pre-matching","src"):i-=1
    if items[i].strip()==old:items[i]=new
    return ",".join(items)


def owners(w,tid):
    pid=w["templates"][tid]["policy"];result={}
    for sid,row in w["sources"].items():
        binding=row.get("template")
        if row.get("scope")=="pool" or binding==tid or (row.get("scope")=="policy" and w["templates"].get(binding,{}).get("policy")==pid):
            for n in (row["owned_templates"].get(tid,[]) if "owned_templates" in row else row.get("owned",[])):result[n]=(sid,row["name"])
    return result


def references(w,tid,name):
    t=w["templates"][tid]
    return {"groups":[g["name"] for g in t["base"].get("proxy-groups",[]) if name in g.get("proxies",[])],
            "rules":[r for r in t["order"] if cc.rule_target(t.get("resolved_rules",{}).get(r,w["rules"][r]))==name],
            "networks":[p["name"] for p in w["networks"].values() if name in p.get("rules",{}).get("targets",{}).values() or any(name in g.get("prefer",[]) for g in p.get("groups",{}).values())],
            "chains":[n["name"] for n in t["base"].get("proxies",[]) if n.get("dialer-proxy")==name]}


def node_row(w,tid,key):
    t=w["templates"][tid]
    for n in t["base"].get("proxies",[]):
        meta=t["identity"]["node"][n["name"]]
        if meta["id"]==key:return n,meta
    raise ValueError("节点不存在，请刷新列表")


def manual_targets(w,tid,node_id,scope):
    if scope not in ("target","policy","pool"):raise ValueError("节点管理范围无效")
    if scope=="target":return [(tid,node_id)]
    from .node_health import key
    n,meta=node_row(w,tid,node_id);linked=meta.get("manual_id");out=[]
    if n["name"] in owners(w,tid):raise ValueError("订阅节点须在来源或单个模板中维护")
    for k,t in w["templates"].items():
        if scope!="pool" and t["policy"]!=w["templates"][tid]["policy"]:continue
        if scope=="pool" and not (linked and meta.get("pool")):raise ValueError("此节点不是全局手动节点")
        book=t["identity"]["node"]
        for other in t["base"].get("proxies",[]):
            name=other["name"];m=book[name]
            if linked and m.get("manual_id")!=linked or not linked and name!=n["name"]:continue
            if name in owners(w,k) or (not linked and key(other)!=key(n)):
                raise ValueError("有模板的同名节点属于订阅或连接参数不同，请按模板分别维护")
            out.append((k,m["id"]))
    return out

def node_change(w,tid,p):
    from .dialects import normalize
    from .service import label
    t=w["templates"][tid];n,meta=node_row(w,tid,p["id"]);name=n["name"]
    if name in owners(w,tid) and p["action"] not in ("toggle","alias"):raise ValueError("该节点由订阅来源维护；请修改来源，或导出并作为独立节点导入")
    action=p["action"]
    if action=="toggle":
        if type(p.get("enabled"))!=bool:raise ValueError("启用状态无效")
        meta["disabled"]=not p["enabled"]
    elif action=="alias":
        alias=label(p["name"]) if p.get("name") else name
        if alias!=name and (alias in cc.BUILTINS or alias in t["identity"]["node"] or alias in t["identity"]["group"] or any(v.get("alias")==alias for v in t["identity"]["node"].values())):raise ValueError("显示名称已被占用")
        if alias==name:meta.pop("alias",None)
        else:meta["alias"]=alias
    elif action in ("replace","rename"):
        new=deepcopy(p["node"] if action=="replace" else {**n,"name":p["name"]})
        if not isinstance(new,dict):raise ValueError("节点字段无效")
        newname=label(new.get("name"));new["name"]=newname
        if not new.get("type") or not new.get("server") or not 1<=int(new.get("port",0))<=65535:raise ValueError("请填写协议、地址和有效端口")
        normalize(new,t["engine"])
        if newname!=name:
            if newname in cc.BUILTINS or newname in t["identity"]["node"] or newname in t["identity"]["group"]:raise ValueError("名称已被占用")
            refs=references(w,tid,name)
            if refs["networks"]:raise ValueError("请先调整引用该名称的线路："+", ".join(refs["networks"]))
            if any(name in g.get("proxies",[]) and newname in g.get("proxies",[]) for g in t["base"].get("proxy-groups",[])):raise ValueError("策略组成员重名")
            for g in t["base"].get("proxy-groups",[]):
                if "proxies" in g:g["proxies"]=[newname if x==name else x for x in g["proxies"]]
            for x in t["base"].get("proxies",[]):
                if x.get("dialer-proxy")==name:x["dialer-proxy"]=newname
            for rid in refs["rules"]:
                t.setdefault("resolved_rules",{})[rid]=target(t.get("resolved_rules",{}).get(rid,w["rules"][rid]),name,newname)
            t["identity"]["node"][newname]=t["identity"]["node"].pop(name)
        n.clear();n.update(new)
    elif action=="remove":
        refs=references(w,tid,name)
        if any(refs[k] for k in ("rules","networks","chains")) or any(name in mapping or name in mapping.values() for pf in w["profiles"].values() if tid in pf["adapters"].values() for mapping in pf.get("node_adapters",{}).values()):raise ValueError("节点仍被规则、线路、链式节点或客户端替代关系引用，请先调整")
        if refs["groups"] and not p.get("detach_groups"):raise ValueError("节点仍被策略组引用，请先调整成员")
        for g in t["base"].get("proxy-groups",[]):
            if name not in g.get("proxies",[]):continue
            g["proxies"]=[x for x in g["proxies"] if x!=name]
            if not g["proxies"] and not g.get("use") and not any(g.get(k) for k in ("include-all","include-all-proxies","include-all-providers")):
                g["proxies"]=["REJECT"];g["type"]="select"
        t["base"]["proxies"].remove(n);del t["identity"]["node"][name];return
    else:raise ValueError("未知节点操作")
    meta["version"]+=1


def active_rules(order,w):
    return [rid for rid in order if not w.get("rule_state",{}).get(rid,{}).get("disabled")]


def rule_refs(w,rid):
    return {"templates":[t["name"] for t in w["templates"].values() if rid in t["order"]],
            "policies":[t["name"] for t in w["policies"].values() if rid in t["order"]],
            "networks":[t["name"] for t in w["networks"].values() if any(rid in t["rules"].get(k,[]) for k in ("first","omit","targets"))]}


def conflicts(w,t):
    seen={};out=[]
    for rid in t["order"]:
        if w.get("rule_state",{}).get(rid,{}).get("disabled"):continue
        line=t.get("resolved_rules",{}).get(rid,w["rules"][rid]);dest=cc.rule_target(line)
        key=target(line,dest,"@").casefold()
        if key in seen:
            first,prior=seen[key]
            out.append({"id":rid,"earlier":first,"issue":"重复匹配" if prior==dest else "相同条件指向不同策略"})
        else:seen[key]=(rid,dest)
    from .rule_semantics import overlaps
    known={(x["id"],x["earlier"]) for x in out}
    return out+[x for x in overlaps(w,t) if (x["id"],x["earlier"]) not in known]


def rename_group(w,t,tid,old,new):
    if new==old:return
    if new in cc.BUILTINS or new in t["identity"]["node"] or new in t["identity"]["group"]:raise ValueError("组名已被占用")
    refs=references(w,tid,old)
    if refs["networks"] or any(old in cfg.get("groups",{}) for cfg in w["networks"].values()):raise ValueError("线路方案仍使用原组名，请先解除覆盖")
    for p in w["profiles"].values():
        if tid in p["adapters"].values() and any(cc.rule_target(l)==old for ls in p.get("native_rules",{}).values() for l in ls):raise ValueError("客户端专属规则仍引用该组")
    if any(src.get("group")==old and (src.get("template")==tid or (src.get("scope")=="policy" and w["templates"].get(src.get("template"),{}).get("policy")==t["policy"])) for src in w["sources"].values()):raise ValueError("订阅来源仍绑定该组")
    for g in t["base"]["proxy-groups"]:
        if "proxies" in g:g["proxies"]=[new if x==old else x for x in g["proxies"]]
    for n in t["base"].get("proxies",[]):
        if n.get("dialer-proxy")==old:n["dialer-proxy"]=new
    for rid in refs["rules"]:
        t.setdefault("resolved_rules",{})[rid]=target(t.get("resolved_rules",{}).get(rid,w["rules"][rid]),old,new)
    t["identity"]["group"][new]=t["identity"]["group"].pop(old)
