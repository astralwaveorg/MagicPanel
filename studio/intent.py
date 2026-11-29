"""Turn a stated preference into a concrete routing baseline and report whether it is usable.

The intent is deliberately small: direct-only, default-proxy, or per-business split. It is
compiled into ordinary groups and rules so every existing validator, carrier plan and client
adapter keeps working. Nothing here claims a device has applied or reached the internet.
"""
import copy
import time

from . import compiler as cc, model
from .rule_match import target_of

MODES={"direct":"纯直连","proxy":"默认代理","split":"按业务分流"}
GROUP_NAME="默认出口"


def empty():
    return {"mode":"proxy","asked":False,"business":[],"updated":0}


def ensure(w):
    intent=w.setdefault("intent",empty())
    if intent.get("mode") not in MODES:intent["mode"]="proxy"
    intent.setdefault("asked",False);intent.setdefault("business",[])
    return intent


def default_group(cfg):
    rules=cfg.get("rules") or []
    if not rules:return None
    dest=target_of(rules[-1])
    return dest if dest not in ("DIRECT","REJECT") else None


def describe_egress(cfg):
    """What the client will use by default, without inventing a physical exit."""
    groups={g["name"]:g for g in cfg.get("proxy-groups",[]) or []}
    name=default_group(cfg)
    if not name:
        rules=cfg.get("rules") or []
        dest=target_of(rules[-1]) if rules else None
        return {"group":dest,"type":None,"members":[],"first":dest,"physical":False,"note":"最后一条规则直接指向内置策略"}
    g=groups.get(name)
    if not g:return {"group":name,"type":None,"members":[],"first":name,"physical":False,"note":"找不到兜底策略组"}
    members=list(g.get("proxies") or [])
    first=members[0] if members else None
    physical=bool(first) and first not in ("DIRECT","REJECT") and first not in groups
    note=""
    if g.get("type")=="select":note="客户端默认选中第一项；用户可在客户端里改选。"
    elif g.get("type")=="fallback":note="按成员顺序回退到第一个可用项。"
    elif g.get("type")=="url-test":note="按延迟测试结果选择，具体节点由客户端决定。"
    elif g.get("type")=="load-balance":note="按负载分配，具体节点由客户端决定。"
    if first in groups:note=note or "第一项是另一个策略组，最终节点由它继续选择。"
    return {"group":name,"type":g.get("type"),"members":members[:12],"first":first,"physical":physical,"note":note}


def proxy_exceptions(cfg):
    """Rules whose destination can actually reach a proxy node, following nested groups."""
    groups={g["name"]:g for g in cfg.get("proxy-groups",[]) or []}
    proxies={n["name"] for n in cfg.get("proxies",[]) or []}
    def reaches(name,path=frozenset()):
        if name in ("DIRECT","REJECT"):return False
        if name in proxies:return True
        group=groups.get(name)
        if not group or name in path:return False
        return any(reaches(member,path|{name}) for member in group.get("proxies") or [])
    return sum(1 for line in cfg.get("rules") or [] if reaches(target_of(line)))


def readiness(entry,intent):
    """A delivery entry is ready only when a proxy exit exists and the user asked for one.

    `intent` must be the preference that is actually published: a draft change cannot make a
    claim page announce a state the delivered content does not have.
    """
    mode=ensure({"intent":dict(intent or {})})["mode"]
    if entry is None:return {"state":"missing","reason":"这条线路和格式还没有发布产物。","claimable":False}
    if entry.get("error"):return {"state":"blocked","reason":entry["error"],"claimable":False}
    if mode=="direct":
        exceptions=int(entry.get("proxy_exceptions") or 0)
        if exceptions:
            return {"state":"direct_with_exceptions","claimable":False,
                    "reason":"你选择了纯直连，但这份已发布配置里仍有 "+str(exceptions)+" 条规则明确指向代理；领取前请先处理这些例外，或改用按业务分流。"}
        return {"state":"direct","reason":"按你的选择，这份配置让所有流量直连，只有明确的拒绝规则会阻断。","claimable":True}
    nodes=entry.get("nodes",0)
    if not nodes:return {"state":"no_proxy","reason":"这份配置没有可用代理节点，唯一出口是直连，不能算代理就绪。","claimable":False}
    egress=entry.get("egress") or {}
    first=egress.get("first")
    if first in (None,"DIRECT","REJECT"):
        return {"state":"direct_only","reason":"代理节点已生成，但默认出口仍指向直连，需要在策略组里选择节点。","claimable":False}
    if entry.get("retained_from"):
        return {"state":"retained","reason":"这份格式沿用发布 #"+str(entry["retained_from"])+" 的配置，新参数还无法等价转换。","claimable":True}
    if entry.get("empty"):
        return {"state":"partial","reason":str(entry["empty"])+" 个策略组没有可用节点，已改为拒绝连接。","claimable":True}
    return {"state":"ready","reason":"已有代理出口，可以导入；未经设备回执前不确认客户端已应用。","claimable":True}


def _policy_targets(w,t):
    return {k:v for k,v in w["templates"].items() if v["policy"]==t["policy"]}


def node_names(t):
    book=t.get("identity",{}).get("node",{})
    out=[]
    for n in t["base"].get("proxies",[]):
        meta=book.get(n["name"],{})
        if meta.get("disabled"):continue
        out.append(meta.get("alias") or n["name"])
    return out


def sync_groups(w):
    """Let a business group adopt the first nodes; never overwrite an existing choice."""
    intent=ensure(w)
    if intent["mode"]!="split":return
    for item in intent["business"]:
        for t in w["templates"].values():
            g=next((g for g in t["base"].get("proxy-groups",[]) if g["name"]==item["group"]),None)
            if g is None:continue
            if g.get("proxies") and set(g["proxies"])-{"DIRECT","REJECT"}:continue
            g["proxies"]=_members_for(node_names(t),item["must"])


def _members_for(nodes,must):
    if nodes:return list(nodes)+([] if must else ["DIRECT"])
    return ["REJECT"] if must else ["DIRECT"]



def _drop_rules(w,ids):
    ids=set(ids)
    if not ids:return
    for t in w["templates"].values():t["order"]=[rid for rid in t["order"] if rid not in ids]
    for pid,pol in w["policies"].items():pol["order"]=[rid for rid in pol["order"] if rid not in ids]
    for net in w["networks"].values():
        rules=net.get("rules",{})
        for key in ("first","omit"):
            if key in rules:rules[key]=[rid for rid in rules[key] if rid not in ids]
        for rid in ids:rules.get("targets",{}).pop(rid,None)
    for rid in ids:
        for t in w["templates"].values():t.get("resolved_rules",{}).pop(rid,None)
        w.get("rule_state",{}).pop(rid,None)
        w["rules"].pop(rid,None)


def _insert(w,rid,line,tids,front=True):
    w["rules"][rid]=line
    for tid in tids:
        order=w["templates"][tid]["order"]
        if rid in order:order.remove(rid)
        order.insert(0 if front else max(0,len(order)-1),rid)


def save(w,p):
    """Replace the intent and compile its business groups and rules. Idempotent per business id."""
    from .service import label,uid
    intent=ensure(w)
    previous_mode=intent["mode"]
    previous_business={row["id"]:row for row in intent.get("business",[])}
    managed=list(intent.get("rule_ids",[]))+list(intent.get("process_ids",[]))
    mode=p.get("mode",intent["mode"])
    if mode not in MODES:raise ValueError("选择有效的上网偏好")
    business=p.get("business",intent.get("business",[]))
    if not isinstance(business,list) or len(business)>12:raise ValueError("业务数量需在 0–12 之间")
    normalized=[]
    for row in business:
        name=label(row.get("name"))
        domains=[str(d).strip().lower().rstrip(".") for d in (row.get("domains") or []) if isinstance(d,str) and d.strip()]
        if len(domains)>20:raise ValueError("每项业务的域名不超过 20 个")
        for d in domains:
            if not d or "/" in d or " " in d or d.startswith(".") or not all(ch.isalnum() or ch in "._-" for ch in d):
                raise ValueError("业务域名请填写域名本身，不含协议、路径或前导点")
        processes=[str(x).strip() for x in (row.get("process") or []) if isinstance(x,str) and x.strip()]
        if len(processes)>10:raise ValueError("每项业务的进程名不超过 10 个")
        normalized.append({"id":row.get("id") or uid("biz-"),"name":name,"domains":domains,"process":processes,
                           "must":bool(row.get("must")),"group":label(row.get("group") or name)})
    if mode!="split":normalized=[]
    # Reuse the identity of any managed rule whose line is unchanged, so carrier overrides,
    # rule references and ordering survive saving the same preference again.
    desired=[]
    for item in normalized:
        for proc in item["process"]:
            desired.append(("PROCESS-NAME,"+proc+","+item["group"],"process_ids",item))
        for domain in item["domains"]:
            desired.append(("DOMAIN-SUFFIX,"+domain+","+item["group"],"rule_ids",item))
    reusable={}
    for rid in managed:
        line=w["rules"].get(rid)
        if line is not None:reusable.setdefault(line,[]).append(rid)
    keep={};drop=set(managed)
    for line,bucket,item in [(x[0],x[1],x[2]) for x in desired]:
        tids=sorted(w["templates"]) if bucket=="rule_ids" else sorted(
            tid for tid,t in w["templates"].items() if t["platform"] in ("windows","macos","linux"))
        rid=next((candidate for candidate in reusable.get(line,[])
                  if all(candidate in w["templates"][t]["order"] for t in tids)),None)
        if rid is not None:
            keep.setdefault(line,rid);drop.discard(rid)
    _drop_rules(w,drop)
    intent.update(mode=mode,asked=True,business=normalized,updated=int(time.time()),rule_ids=[],process_ids=[])
    report=[]
    # 1) The default group follows the stated preference. A manual choice is kept when the
    # preference itself did not change.
    for tid,t in sorted(w["templates"].items()):
        cfg=cc.compile_template(w,t)[0]
        nodes=[n["name"] for n in cfg.get("proxies",[])]
        default=default_group(cfg) or GROUP_NAME
        wanted=["DIRECT"] if mode=="direct" else list(nodes)+["DIRECT"]
        g=next((g for g in t["base"].get("proxy-groups",[]) if g["name"]==default),None)
        if g is None:
            g={"name":default,"type":"select","proxies":[]}
            t["base"].setdefault("proxy-groups",[]).append(g)
        real={x for x in g.get("proxies",[]) if x not in ("DIRECT","REJECT")}
        if previous_mode==mode and real:
            wanted=list(g["proxies"])
        g["type"]="select";g["proxies"]=wanted
        desktop=t["platform"] in ("windows","macos","linux")
        report.append({"template":tid,"name":t["name"],"mode":mode,"default":default,
                       "nodes":len(nodes),"desktop_process":desktop})
    if mode=="split":
        # 2) Business groups exist in every template so a shared rule always resolves. An
        # existing manual membership is kept unless the requirement itself changed.
        for item in normalized:
            earlier=previous_business.get(item["id"])
            refresh=earlier is None or bool(earlier.get("must"))!=item["must"]
            for tid,t in sorted(w["templates"].items()):
                cfg=cc.compile_template(w,t)[0]
                nodes=[n["name"] for n in cfg.get("proxies",[])]
                groups=t["base"].setdefault("proxy-groups",[])
                g=next((g for g in groups if g["name"]==item["group"]),None)
                if g is None:
                    g={"name":item["group"],"type":"select","proxies":[]};groups.append(g)
                real={x for x in g.get("proxies",[]) if x not in ("DIRECT","REJECT")}
                g["type"]="select"
                if refresh or not real:g["proxies"]=_members_for(nodes,item["must"])
        # 3) Rules: process names are more specific than domains; both only use the user's input.
        for line,bucket,item in reversed(desired):
            tids=sorted(w["templates"]) if bucket=="rule_ids" else sorted(
                tid for tid,t in w["templates"].items() if t["platform"] in ("windows","macos","linux"))
            if bucket=="process_ids" and not tids:
                item["process_unsupported"]="没有可运行桌面进程的模板"
                continue
            rid=keep.get(line)
            if rid is None:
                rid=uid("r");_insert(w,rid,line,tids,front=True)
            intent[bucket].append(rid)
    for tmp in w["templates"].values():cc.compile_template(w,tmp)
    return report


def _resolve(cfg,req):
    from .rule_match import first_match,target_of
    ids=cfg.get("_rule_ids")
    rules=cfg.get("rules") or []
    hit=first_match(rules,req,ids=ids)
    result={**hit}
    if hit["status"]=="undecidable":
        # If every rule we cannot decide points at the same destination as the next definite
        # match, the destination is certain even though the exact rule is not.
        later=first_match(rules[hit["index"]+1:],req,ids=(ids or [None]*len(rules))[hit["index"]+1:])
        destinations={target_of(hit["line"])}
        if later["status"]=="match":
            destinations.add(target_of(later["line"]))
            result["hypothetical"]={"status":"match","line":later["line"],"rule_id":later["id"],
                                    "rule_index":later["index"]+hit["index"]+2,
                                    "note":"若前面无法判定的规则不匹配，才会命中这一条。"}
            if len(destinations)==1:
                result.update(status="match",line=later["line"],id=later["id"],index=later["index"]+hit["index"]+1,
                              certain=False,note="前面有无法判定的规则，但它们与命中项指向同一策略，去向确定。")
    if result["status"]=="match":
        dest=target_of(result["line"])
        groups={g["name"]:g for g in cfg.get("proxy-groups",[]) or []}
        g=groups.get(dest)
        if dest in ("DIRECT","REJECT"):
            result.update(destination=dest,destination_kind="builtin",selection="内置策略",egress=[dest])
        elif g:
            result.update(destination=dest,destination_kind="group",selection=g.get("type"),
                          egress=list(g.get("proxies") or [])[:6])
        else:
            result.update(destination=dest,destination_kind="unknown",selection="",egress=[])
    return result


def plan(w,tid,network="default",entry=None,published_intent=None):
    """Explain the current routing for representative requests, without inventing device success."""
    from .routing import effective
    intent=ensure(w)
    cfg=cc.compile_template(w,effective(w,w["templates"][tid],network))[0]
    ids=cc.active_ids(effective(w,w["templates"][tid],network),w)
    cfg["_rule_ids"]=ids
    business=[]
    platform=w["templates"][tid]["platform"]
    desktop=platform in ("windows","macos","linux")
    for item in intent["business"]:
        rows=[]
        for domain in item["domains"][:6]:
            req={"domain":"www."+domain,"network":"tcp"}
            rows.append({"request":"www."+domain,"result":_resolve(cfg,req)})
        for proc in item["process"][:4]:
            rows.append({"request":"进程 "+proc,"result":_resolve(cfg,{"domain":"","process":proc,"network":"tcp"})})
        groups={g["name"]:g for g in cfg.get("proxy-groups",[]) or []}
        g=groups.get(item["group"])
        unsupported=item.get("process_unsupported","")
        if item["process"] and not desktop:
            unsupported="此平台不能按桌面进程分流，只能用域名规则表达"+(("，已按域名表达。") if item["domains"] else "，且没有提供等价域名。")
        business.append({"id":item["id"],"name":item["name"],"group":item["group"],"must":item["must"],
                         "members":list((g or {}).get("proxies") or []),"samples":rows,
                         "unsupported":unsupported})
    classified={"direct":[],"proxy":[],"reject":[]}
    groups={g["name"]:g for g in cfg.get("proxy-groups",[]) or []}
    def klass(line):
        from .rule_match import target_of
        dest=target_of(line)
        if dest in ("DIRECT","REJECT"):return dest.lower()
        g=groups.get(dest)
        if not g:return None
        members=g.get("proxies") or []
        if members and members[0] not in ("DIRECT","REJECT") and members[0] not in groups:return "proxy"
        if members and all(m in ("REJECT",) for m in members):return "reject"
        if members and all(m in ("DIRECT","REJECT") for m in members):return "direct" if "DIRECT" in members else "reject"
        return None
    for line in cfg.get("rules") or []:
        kind=klass(line)
        if not kind:continue
        from .rule_match import fields
        items=fields(line);typ=items[0].upper() if items else ""
        if typ=="DOMAIN":domain=items[1]
        elif typ=="DOMAIN-SUFFIX":domain="www."+items[1].lstrip("+.")
        elif typ=="DOMAIN-KEYWORD":domain=items[1]+".example"
        else:continue
        if len(classified[kind])>=3:continue
        classified[kind].append({"line":line,"request":domain,"result":_resolve(cfg,{"domain":domain,"network":"tcp"})})
    return {"revision":None,"template":tid,"network":network,"mode":intent["mode"],"mode_name":MODES[intent["mode"]],
            "asked":intent["asked"],"default":describe_egress(cfg),"business":business,"examples":classified,
            "samples_source":"业务域名和进程来自你的输入；样例只在本地按当前草稿的规则顺序计算。",
            "remote_rules":[name for name in (cfg.get("rule-providers") or {})],
            "fallback":{"rule":(cfg.get("rules") or [None])[-1],
                        "explain":"未命中任何规则的流量进入兜底策略。"},
            "readiness":readiness(entry or {"nodes":len(cfg.get("proxies",[])),"egress":describe_egress(cfg),
                                            "proxy_exceptions":proxy_exceptions(cfg)},published_intent or intent)}
