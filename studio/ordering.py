"""Order editable drafts by stable identities; library display order lives outside releases."""
import json
from . import compiler, store as s

DISPLAY={"sources","resources","repo-files"}

def displayed(c,kind,rows):
    record=c.execute("SELECT ids FROM display_orders WHERE kind=?",(kind,)).fetchone()
    ordered=json.loads(record[0]) if record else []
    present=[key for key in ordered if key in rows]
    known=set(present)
    return present+[key for key in rows if key not in known]

def view(c,w,rev,kind,template="",profile="",engine="",repo_files=()):
    rows=[];fixed=[]
    if kind=="repo-files":
        rows=[[i,i] for i in displayed(c,kind,dict.fromkeys(sorted(repo_files)))]
    elif kind in DISPLAY:
        for i in displayed(c,kind,w[kind]):rows.append([i,w[kind][i].get("name",i)])
    elif kind in ("rules","rule-refs","nodes"):
        t=w["templates"][template]
        if kind=="nodes":
            for n in t["base"].get("proxies",[]):
                meta=t["identity"]["node"][n["name"]]
                rows.append([meta["id"],meta.get("alias") or n["name"]])
        else:
            for i in t["order"]:
                line=t.get("resolved_rules",{}).get(i,w["rules"][i])
                if kind=="rule-refs" and not line.startswith("RULE-SET,"):continue
                rows.append([i,line])
                if line.startswith(("MATCH,","FINAL,")):fixed.append(i)
    elif kind=="native":
        from .rule_view import engines
        p=w["profiles"][profile]
        if engine not in engines(p["platform"]):raise ValueError("此客户端没有专属规则")
        rows=[[x,x] for x in p.get("native_rules",{}).get(engine,[])]
    else:raise ValueError("未知的排序范围")
    snapshot=s.digest(s.encode([kind,template,profile,engine,rev if kind not in DISPLAY else None,rows]))
    return dict(items=rows,fixed=fixed,stamp=snapshot)

def save(c,actor,p,repo_files=()):
    from .access import hold_for_review
    rev,w=s.workspace(c);scope={k:p.get(k,"") for k in ("kind","template","profile","engine")}
    v=view(c,w,rev,repo_files=repo_files,**scope);old=[i for i,_ in v["items"]];order=p.get("order");kind=scope["kind"]
    if v["stamp"]!=p.get("stamp"):raise ValueError("列表已更新。请取消排序并重新打开")
    if not isinstance(order,list) or not all(isinstance(i,str) for i in order) or len(order)!=len(old) or len(set(order))!=len(old) or set(order)!=set(old):raise ValueError("请保留全部条目，每项只能出现一次")
    if v["fixed"] and order[-len(v["fixed"]):]!=v["fixed"]:raise ValueError("兜底规则必须留在末尾")
    if order==old:return
    if kind in DISPLAY:
        c.execute("INSERT OR REPLACE INTO display_orders VALUES(?,?)",(kind,json.dumps(order,ensure_ascii=False)))
        return
    if kind=="native":w["profiles"][scope["profile"]]["native_rules"][scope["engine"]]=order
    else:
        t=w["templates"][scope["template"]]
        if kind=="rules":t["order"]=order
        elif kind=="rule-refs":
            refs=set(old);replacement=iter(order)
            t["order"]=[next(replacement) if i in refs else i for i in t["order"]]
        else:
            by_id={t["identity"]["node"][n["name"]]["id"]:n for n in t["base"]["proxies"]}
            t["base"]["proxies"]=[by_id[i] for i in order]
        from .routing import effective
        for net in w["networks"]:compiler.compile_template(w,effective(w,t,net))
    c.execute("UPDATE draft SET revision=?,body=?",(rev+1,s.encode_workspace(w)))
    s.event(c,actor,{"rule-refs":"调整规则集引用顺序","rules":"调整模板规则顺序","nodes":"调整模板节点顺序","native":"调整客户端专属规则顺序"}[kind]);hold_for_review(c,actor)
