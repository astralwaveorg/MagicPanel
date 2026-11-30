"""Apply a single airport snapshot without guessing ownership or disturbing other airports."""
import re
import secrets
import re2
from . import compiler as cc,service
from .routing import effective

class SourceError(ValueError):
    """A user-facing reason that never includes source credentials."""

NOTICE=re.compile(r"剩余流量|套餐到期|到期时间|距离下次|重置剩余|订阅提醒|官网|官方网站|expire|traffic|valid until|subscription|[a-z0-9-]{2,}\.(?:com|net|org|top|xyz|cc|cn|io|co|me|info)$",re.I)

def targets(w,row):
    if row.get("scope")=="pool":return w["templates"]
    t=w["templates"].get(row.get("template"))
    if not t or not row.get("group"):raise SourceError("来源尚未绑定模板和策略组，请检查来源设置")
    return {k:v for k,v in w["templates"].items() if (v["policy"]==t["policy"] if row.get("scope")=="policy" else v is t)}

def share_existing(w,row):
    if row.get("scope")=="pool":return
    route={k:row.get(k) for k in ("scope","template","group")}
    matched=targets(w,row)
    row.update(scope="pool",template=None,group=None,legacy_route=route,
               owned_templates={k:list(row.get("owned",[])) for k in matched})

def accepts(row):
    pat=row.get("filter") or "";ignored=set(row.get("ignored",[]))
    # Imported negative lookahead is a blacklist. Use bounded RE2 for both forms.
    neg=re.fullmatch(r"(\(\?i\))?\^\(\?!\.\*\(\?:(.+)\)\)\.\+\$",pat)
    try:
        opt=re2.Options();opt.log_errors=False
        rx=re2.compile(((neg[1] or "")+neg[2]) if neg else pat,options=opt) if pat else None
    except re2.error:raise SourceError("来源筛选表达式不受支持，未替换节点") from None
    return lambda name:name not in ignored and not NOTICE.search(name) and (not rx or bool(rx.search(name))!=bool(neg))

def apply(w,key,variants=None,manual=False):
    row=w["sources"][key];previous=set(row.get("owned",[]));gone=variants is None
    if row.get("snapshot_count") and "owned" not in row:raise SourceError("缺少旧节点的归属记录，不能安全替换或删除")
    if gone and not previous:return 0
    matched=targets(w,row);names_by_raw={};new_count=None
    pool=row.get("scope")=="pool"; owned_templates={}
    from .pool import output_names,start_shared_defaults
    if pool and variants:start_shared_defaults(w)
    labels=output_names(w,key,(n["name"] for items in variants.values() for n in items)) if pool and variants else {}
    for tid,t in matched.items():
        binding=row.get("legacy_route",{}) if pool else row
        bound_name=None if pool else binding.get("group")
        old=t["base"].get("proxies",[]);local={n["name"] for n in old}
        owner_names=set(row["owned_templates"].get(tid,[]))&local if "owned_templates" in row else previous&local
        for sid,other in w["sources"].items():
            if sid!=key and other.get("owned") and tid in targets(w,other) and owner_names.intersection(other.get("owned_templates",{}).get(tid,[]) if "owned_templates" in other else other["owned"]):
                raise SourceError("节点归属重叠，未修改模板")
        fresh={};raws=set()
        if not gone:
            accepted=accepts(row)
            for n in variants[t["engine"]]:
                raw=service.label(n["name"])
                if not accepted(raw):continue
                label=labels[raw] if pool else row.get("raw_names",{}).get(raw) or service.label(row["name"]+" / "+raw)
                if raw in raws or label in fresh:raise SourceError("来源存在重名节点，未替换快照")
                raws.add(raw);names_by_raw[raw]=label;fresh[label]={**n,"name":label}
            if not fresh and not pool:raise SourceError("没有可用节点（含筛选结果），保留已有快照")
            if not manual and len(owner_names)>20 and len(fresh)*3<len(owner_names):raise SourceError("节点数不足上次的三分之一；确认机场确已缩减后，可手动刷新")
            if not pool and new_count is not None and new_count!=set(fresh):raise SourceError("不同引擎的节点集合不一致")
            new_count=(new_count or set())|set(fresh)
        if (local-owner_names)&fresh.keys():raise SourceError("节点名称与其他来源或手动节点冲突")
        owned_templates[tid]=list(fresh)
        removed=owner_names-fresh.keys()
        if removed:
            # Never silently redirect a personal rule or a chain through another exit.
            if any(cc.rule_target(t.get("resolved_rules",{}).get(i,w["rules"][i])) in removed for i in t["order"]):
                raise SourceError("有分流规则直接指向待移除节点，请先更改规则去向")
            if any(n.get("dialer-proxy") in removed for n in old if n["name"] not in removed):
                raise SourceError("仍有链式节点依赖待移除节点，请先更换上游")
            for p in w["profiles"].values():
                if tid in p["adapters"].values() and any((set(m)|set(m.values()))&removed for m in p.get("node_adapters",{}).values()):
                    raise SourceError("客户端适配仍引用待移除节点，请先调整替代关系")
            if any(set(n.get("rules",{}).get("targets",{}).values())&removed for n in w["networks"].values()):
                raise SourceError("线路规则仍直接引用待移除节点，请先更改去向")
        t["base"]["proxies"]=[fresh.get(n["name"],n) for n in old if n["name"] not in removed]+[n for name,n in fresh.items() if name not in local]
        from .intent import default_group, ensure
        direct_default=None
        if ensure(w)["mode"]=="direct":
            last=t["order"][-1]
            direct_default=default_group({"rules":[t.get("resolved_rules",{}).get(last,w["rules"][last])]})
        bound=False
        for g in t["base"]["proxy-groups"]:
            members=g.get("proxies",[]);remaining=[n for n in members if n not in removed]
            guarded=t.get("empty_source_groups",[])
            if g["name"] in guarded and g["name"]==bound_name and fresh:
                if remaining==["REJECT"]:remaining=[]
                guarded.remove(g["name"])
            if g["name"]==bound_name:
                bound=True
                # A source refresh updates inventory, but must not add exits to a direct default.
                if g["name"]==direct_default:
                    g["proxies"]=remaining or ["DIRECT"]
                    continue
                prior=[name for name in remaining if name not in fresh]
                if not prior or set(prior)<={"DIRECT","REJECT"}:
                    # The group never selected a proxy. A first usable snapshot becomes the default
                    # exit, with DIRECT kept as an explicit fallback instead of the first choice.
                    fallback=["DIRECT"] if "DIRECT" in prior else []
                    remaining=list(fresh)+fallback
                else:
                    remaining=prior+[name for name in fresh if name not in prior]
            if remaining!=members:
                # An empty airport-only group must not start sending traffic directly.
                if not remaining and not any(g.get(k) for k in ("use","include-all","include-all-providers","include-all-proxies")):
                    remaining=["REJECT"]
                    if g["name"] not in guarded:t.setdefault("empty_source_groups",[]).append(g["name"])
                g["proxies"]=remaining
        if pool and not gone and not binding:
            from .pool import default_members
            default_members(w,t,list(fresh))
        if not gone and bound_name and not bound:raise SourceError("绑定的策略组不存在，请检查来源设置")
    if not gone and not names_by_raw:raise SourceError("没有可用节点（含筛选结果），保留已有快照")
    # A network preference can still refer to a legitimate node in a different template.
    available={v["name"] for t in w["templates"].values() for k in ("proxies","proxy-groups") for v in t["base"].get(k,[])}
    removed=previous-available
    for n in w["networks"].values():
        for g in n.get("groups",{}).values():
            if "prefer" in g:g["prefer"]=[v for v in g["prefer"] if v not in removed]
    from .intent import sync_groups
    sync_groups(w)
    if not gone:row.update(owned=sorted(new_count or []),raw_names=names_by_raw,snapshot_count=len(names_by_raw))
    if pool and not gone:row["owned_templates"]=owned_templates
    from .pool import sync_groups as sync_node_groups
    sync_node_groups(w)
    for t in matched.values():
        for net in w["networks"]:cc.compile_template(w,effective(w,t,net))
    return len(names_by_raw)

def remove(c,w,key):
    row=w["sources"][key]
    # An Apple client on a retained release must not silently reissue the deleted nodes.
    active=c.execute("SELECT release FROM live").fetchone()[0]
    revoked={}
    if row.get("owned"):
        for tid,t in targets(w,row).items():
            labels=set(row["owned_templates"].get(tid,[]) if "owned_templates" in row else row["owned"]) & set(t["identity"]["node"])
            aliases={t["identity"]["node"][n].get("alias") for n in labels}
            revoked[tid]=sorted(labels|{a for a in aliases if a}|{r for r,n in row.get("raw_names",{}).items() if n in labels})
    apply(w,key);del w["sources"][key]
    for tid,names in revoked.items():
        if names:w.setdefault("source_removals",{}).setdefault(tid,[]).append({"through":active,"names":names})
    c.execute("DELETE FROM checks WHERE kind='source' AND key=?",(key,))
    c.execute("DELETE FROM source_refresh_queue WHERE id=?",(key,))
    ticket=secrets.token_hex(12)
    c.executemany("INSERT OR REPLACE INTO source_refresh_queue VALUES(?,?)",[(k,ticket) for k,r in w["sources"].items() if r.get("url") and (r.get("scope")=="pool" or r.get("group") and r.get("template"))])
