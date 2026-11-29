"""Evidence-based ordering suggestions that are provably unable to change routing.

Only two rules whose match sets cannot overlap may trade places. A popular broad rule is
never moved across a narrower exception, zero-hit rules are never proposed for deletion, and
a suggestion is withheld when the observation window is too small or too old.
"""
import ipaddress
import json

from . import compiler as cc, feedback, store as s
from .rule_match import fields

MIN_HITS=20
MIN_WINDOWS=2
WINDOW_DAYS=7
FALLBACK=("MATCH","FINAL")


def _kind_value(line):
    items=fields(line)
    return (items[0].upper() if items else ""),(items[1] if len(items)>1 else "")


def disjoint(a,b):
    """True only when no single request can match both lines."""
    ka,va=_kind_value(a);kb,vb=_kind_value(b)
    if ka in FALLBACK or kb in FALLBACK:return False
    if ka in ("DOMAIN","DOMAIN-SUFFIX") and kb in ("DOMAIN","DOMAIN-SUFFIX"):
        a_dom=va.casefold().rstrip(".");b_dom=vb.casefold().rstrip(".")
        if a_dom==b_dom:return False
        if ka=="DOMAIN-SUFFIX" and (b_dom==a_dom or b_dom.endswith("."+a_dom)):return False
        if kb=="DOMAIN-SUFFIX" and (a_dom==b_dom or a_dom.endswith("."+b_dom)):return False
        return True
    if ka in ("IP-CIDR","IP-CIDR6") and kb in ("IP-CIDR","IP-CIDR6"):
        try:
            na=ipaddress.ip_network(va,strict=False);nb=ipaddress.ip_network(vb,strict=False)
        except ValueError:return False
        return na.version==nb.version and not na.overlaps(nb)
    return False


def suggest(c,w,now=None,window_days=WINDOW_DAYS):
    """Suggest moving observed rules past provably unrelated neighbours."""
    live=c.execute("SELECT r.id,r.manifest FROM releases r JOIN live l ON l.release=r.id").fetchone()
    if not live:return {"release":None,"suggestions":[],"diagnostics":[],"insufficient":True,"reason":"尚无生效版本"}
    rid=live[0]
    catalog=c.execute("SELECT body FROM catalogs WHERE release=?",(rid,)).fetchone()
    if not catalog:return {"release":rid,"suggestions":[],
                           "diagnostics":[],"insufficient":True,"reason":"生效版本没有统一订阅产物"}
    cat=json.loads(s.unseal(catalog[0]))
    rows=feedback.aggregate(c,rid,window_days,now)
    total=sum(r["hits"] for r in rows)
    hits={};windows={};devices={}
    for row in rows:
        key=row["rule_key"];hits[key]=hits.get(key,0)+row["hits"]
        windows[key]=windows.get(key,0)+row["windows"];devices.setdefault(key,set()).add(row["device"])
    devices_by_id={d:info.get("name",d) for d,info in w["devices"].items()}
    suggestions=[];diagnostics=[]
    for tid,t in w["templates"].items():
        entry=cat.get("targets",{}).get(tid,{}).get("default")
        if not entry:continue
        if not entry.get("rule_ids") or len(entry["rule_ids"])!=len(cc.load(s.read_blob(c,entry["config"])).get("rules",[])):
            continue
        rules=cc.load(s.read_blob(c,entry["config"]))["rules"];ids=entry["rule_ids"]
        for index,rid_ in enumerate(ids):
            key=rid_ or ""
            observed=hits.get(key,0)
            if observed<MIN_HITS or windows.get(key,0)<MIN_WINDOWS:continue
            run=[]
            j=index-1
            while j>=0:
                neighbour=ids[j];line=rules[j]
                if not disjoint(line,rules[index]):break
                run.append({"rule":line,"id":neighbour,"hits":hits.get(neighbour or "",0)})
                j-=1
            if not run:continue
            target=j+1
            affected=sorted(devices.get(key,()))
            suggestions.append({"template":tid,"template_name":t["name"],"network":"default","release":rid,
                                "rule_id":rid_,"rule":rules[index],"from":index+1,"to":target+1,
                                "passed":[{"rule":x["rule"],"hits":x["hits"]} for x in run],
                                "evidence":{"hits":observed,"windows":windows.get(key,0),
                                            "devices":[devices_by_id.get(d,d) for d in affected],
                                            "window_days":window_days},
                                "why":"这条规则被观测到 "+str(observed)+" 次命中；它前面的 "+str(len(run))+" 条与它不可能匹配同一请求，移到前面不会改变任何请求的首个命中。",
                                "changes_routing":False})
            break
        # Diagnose shadowing that must not be auto-fixed, so a hot broad rule never jumps a narrow exception.
        for index,rid_ in enumerate(ids):
            observed=hits.get(rid_ or "",0)
            if observed<MIN_HITS:continue
            for j in range(index-1,-1,-1):
                if not disjoint(rules[j],rules[index]):
                    diagnostics.append({"template":tid,"template_name":t["name"],"rule_id":rid_,"rule":rules[index],
                                        "blocked_by":{"rule":rules[j],"id":ids[j],"hits":hits.get(ids[j] or "",0)},
                                        "why":"前面的规则可能匹配同一请求。把它前移会改变流量去向，只作诊断，不自动调整。"})
                    break
            break
    return {"release":rid,"suggestions":suggestions,"diagnostics":diagnostics,
            "insufficient":total<MIN_HITS or (total==0),
            "window_days":window_days,"min_hits":MIN_HITS,"min_windows":MIN_WINDOWS,
            "samples":total,
            "note":"观测来自客户端本地导出，只统计规则命中次数；没有回执的设备保持未知。"}


def apply(w,p):
    """Draft mutation called by the editor after its own revision check."""
    tid=p["template"]
    if tid not in w["templates"]:raise ValueError("模板已变化，请重新检查")
    t=w["templates"][tid];rid=p["rule"]
    if rid not in t["order"]:raise ValueError("规则已不在草稿中，请重新检查")
    order=list(t["order"]);index=order.index(rid)
    target=int(p["to"])-1
    if not 0<=target<len(order):raise ValueError("目标位置无效")
    if target>=index:raise ValueError("建议只会把规则移到前面，请重新检查")
    lines={k:t.get("resolved_rules",{}).get(k,w["rules"][k]) for k in order}
    passed=order[target:index]
    for other in passed:
        if not disjoint(lines[other],lines[rid]):
            raise ValueError("这条规则与当前位置之间的「"+lines[other][:60]+"」可能匹配同一请求，移动会改变去向，已拒绝")
    order.remove(rid);order.insert(target,rid)
    t["order"]=order
    cc.compile_template(w,t)
    return {"order":order,"previous":list(p.get("expected_order") or [])}
