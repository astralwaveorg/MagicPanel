from . import compiler as cc, inventory, routing

def change(w,p,delete=False):
    from .service import label
    tid=p["template"];base=w["templates"][tid];scope=p.get("scope","target")
    if scope not in ("target","policy"):raise ValueError("策略组范围无效")
    targets={k:t for k,t in w["templates"].items() if k==tid or (scope=="policy" and t["policy"]==base["policy"])}
    name=label(p["name"]);prev=p.get("original")
    for k,t in targets.items():
        groups=t["base"].setdefault("proxy-groups",[])
        g=next((g for g in groups if g["name"]==(name if delete else prev)),None)
        if delete:
            if not g:raise ValueError("策略组不存在")
            if any(plan.get("groups",{}).get(name) is not None or name in plan.get("rules",{}).get("targets",{}).values() or any(name in g.get("prefer",[]) for g in plan.get("groups",{}).values()) for d in w.get("devices",{}).values() if d.get("template")==k for plan in d.get("overrides",{}).values()):raise ValueError("独立配置仍引用此组")
            refs=inventory.references(w,k,name)
            if any(refs.values()) or any(name in plan.get("groups",{}) for plan in w["networks"].values()):raise ValueError("策略组仍被规则、节点、其他组或线路引用，无法删除")
            if any(src.get("group")==name and (src.get("template")==k or src.get("scope")=="policy" and w["templates"].get(src.get("template"),{}).get("policy")==t["policy"]) for src in w["sources"].values()):raise ValueError("订阅来源仍绑定此组")
            if any(cc.rule_target(line)==name for pf in w["profiles"].values() if k in pf["adapters"].values() for lines in pf.get("native_rules",{}).values() for line in lines):raise ValueError("客户端专属规则仍使用此组")
            groups.remove(g)
        else:
            if prev and not g:raise ValueError("原策略组不存在")
            if prev and name!=prev:inventory.rename_group(w,t,k,prev,name)
            if not prev and any(x["name"]==name for x in groups):raise ValueError("组名重复")
            typ=p["type"];members=p["members"]
            if typ not in ("select","fallback","url-test","load-balance","relay"):raise ValueError("不支持的组类型")
            if not isinstance(members,list) or not all(isinstance(v,str) for v in members) or len(set(members))!=len(members) or not (members or (g or {}).get("use")):raise ValueError("请指定不重复的候选成员")
            if g is None:g={};groups.append(g)
            g.update(name=name,type=typ,proxies=list(members))
            if typ in ("fallback","url-test","load-balance"):
                g.setdefault("interval",600)
                if t["engine"]=="mihomo":g.setdefault("url","https://www.gstatic.com/generate_204")
        cc.compile_template(w,t)
        for net in w["networks"]:cc.compile_template(w,routing.effective(w,t,net))
