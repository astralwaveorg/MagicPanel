"""Rule explanation and scenario replay against a published content version.

The answer is the first *determinable* match in the delivered order. When an earlier rule
cannot be decided from the supplied request, the result is "undecidable" and any later match
is reported only as a hypothetical continuation. A manual or latency-selected group never
produces a fabricated physical node.
"""
import json

from . import apple, compiler as cc, store as s
from .rule_match import describe, first_match, target_of

CONF={"surge","surge5","shadowrocket"}
REASONS={
    "IP-CIDR":"请求没有提供目标 IP", "IP-CIDR6":"请求没有提供目标 IP", "SRC-IP-CIDR":"请求没有提供来源 IP",
    "GEOIP":"本地没有数据库版本可判定归属", "GEOSITE":"本地没有数据库版本可判定归属", "IP-ASN":"本地没有 ASN 数据",
    "SRC-GEOIP":"本地没有数据库版本可判定归属", "SRC-IP-ASN":"本地没有 ASN 数据",
    "PROCESS-NAME":"请求没有提供进程名", "PROCESS-PATH":"请求没有提供进程路径",
    "PROCESS-NAME-REGEX":"请求没有提供进程名", "PROCESS-PATH-REGEX":"请求没有提供进程路径",
    "NETWORK":"请求没有说明 TCP 或 UDP", "PROTOCOL":"请求没有说明 TCP 或 UDP",
    "IN-PORT":"入站端口由客户端决定", "IN-TYPE":"入站类型由客户端决定", "IN-USER":"入站用户由客户端决定",
    "IN-NAME":"入站名称由客户端决定", "UID":"进程用户由客户端决定", "DSCP":"DSCP 标记不在请求内",
    "SCRIPT":"脚本规则的输入不完整", "SUB-RULE":"子规则依赖客户端上下文",
    "USER-AGENT":"请求没有提供 User-Agent", "URL-REGEX":"请求没有提供 URL",
    "RULE-SET":"规则集内容为二进制或无法解析",
}


def _groups_from_yaml(cfg):
    return {g["name"]:g for g in cfg.get("proxy-groups",[]) or []}


def _conf_parts(text):
    rules=[];groups={};section=None
    for line in text.splitlines():
        line=line.strip()
        if line.startswith("[") and line.endswith("]"):
            section=line[1:-1];continue
        if not line or line.startswith(("#",";")):continue
        if section=="Rule":rules.append(line)
        elif section=="Proxy Group" and " = " in line:
            name,_,rest=line.partition(" = ")
            parts=[x.strip() for x in rest.split(",")]
            if parts:groups[name.strip()]={"name":name.strip(),"type":parts[0],"proxies":parts[1:]}
    return rules,groups


def view(c,entry):
    """Return rules, stable ids, groups and a resource resolver for one delivered entry."""
    if entry.get("format")=="conf":
        text=s.read_blob(c,entry["config"]).decode()
        rules,groups=_conf_parts(text)
        base=len(entry.get("rule_ids") or [])
        ids=entry.get("rule_ids") if base==len(rules) else None
        names=dict(entry.get("resource_names") or {})
        def resolve(value):
            key=value.removeprefix(apple.MARK+"/")
            key=names.get(key,key)
            if key not in (entry.get("resources") or []):return None
            raw=s.read_blob(c,key)
            if raw[:3]==b"MRS":return None
            try:return raw.decode("utf-8-sig").splitlines()
            except UnicodeDecodeError:return None
        return {"rules":rules,"ids":ids,"groups":groups,"resolve":resolve,"conf":True}
    cfg=cc.load(s.read_blob(c,entry["config"]))
    providers={}
    for name,item in (cfg.get("rule-providers") or {}).items():
        matched=cc.CID.fullmatch(item.get("url",""))
        if matched:providers[name]=matched[1]
    ids=entry.get("rule_ids") if len(entry.get("rule_ids") or [])==len(cfg.get("rules") or []) else None
    behaviors={name:item.get("behavior") for name,item in (cfg.get("rule-providers") or {}).items()}
    formats={name:item.get("format","yaml") for name,item in (cfg.get("rule-providers") or {}).items()}
    def resolve(name):
        key=providers.get(name)
        if not key:return None
        raw=s.read_blob(c,key)
        if formats.get(name)=="mrs" or raw[:3]==b"MRS":return None
        try:
            if formats.get(name)=="text":
                return [x.strip() for x in raw.decode("utf-8-sig").splitlines() if x.strip() and not x.startswith("#")]
            payload=cc.load(raw).get("payload") or []
        except (ValueError,AttributeError,UnicodeDecodeError):return None
        import ipaddress
        out=[]
        for item in payload:
            item=str(item).strip()
            if not item or item.startswith(("#","//")):continue
            if behaviors.get(name)=="domain":
                out.append(("DOMAIN-SUFFIX,"+item.lstrip("+.")) if item.startswith(("+.",".")) else ("DOMAIN,"+item))
            elif behaviors.get(name)=="ipcidr":
                try:network=ipaddress.ip_network(item,strict=False)
                except ValueError:return None
                out.append(("IP-CIDR6," if network.version==6 else "IP-CIDR,")+str(network))
            else:out.append(item)
        return out or None
    return {"rules":cfg.get("rules") or [],"ids":ids,"groups":_groups_from_yaml(cfg),"resolve":resolve,"conf":False,
            "providers":providers,"behaviors":behaviors,"formats":formats}


def resolve_destination(view_,dest):
    if dest in ("DIRECT","REJECT","REJECT-DROP","PASS"):
        return {"destination":dest,"kind":"builtin","selection":"内置策略","egress":[dest],"physical":True,"note":"内置策略是确定的去向。"}
    group=view_["groups"].get(dest)
    if not group:
        return {"destination":dest,"kind":"unknown","selection":"","egress":[],"physical":False,"note":"此策略在产物中没有定义"}
    members=list(group.get("proxies") or [])
    first=members[0] if members else None
    kind=group.get("type")
    note={"select":"由客户端或用户选择，不能推定当前实际节点。",
          "fallback":"按成员顺序回退到第一个可用项。",
          "url-test":"按延迟测试选择，具体节点由客户端决定。",
          "load-balance":"按负载分配，具体节点由客户端决定。"}.get(kind,"")
    # A group never proves one physical exit: the client decides for select, tests latency,
    # or falls back across members. Only the candidate list is certain.
    return {"destination":dest,"kind":"group","group_type":kind,"selection":kind,
            "members":members[:10],"preferred":members[:3],"egress":members[:10],"physical":False,"note":note}


def explain(c,entry,request,view_=None):
    view_=view_ or view(c,entry)
    hit=first_match(view_["rules"],request,view_["resolve"],view_["ids"])
    result={"status":hit["status"],"rule_index":None if hit["index"] is None else hit["index"]+1,
            "rule":hit["line"],"rule_id":hit["id"],"request":describe(request),
            "total_rules":len(view_["rules"]),"content_release":entry.get("retained_from") or entry.get("release"),
            "engine":entry.get("engine"),"network":entry.get("network"),"target":entry.get("target")}
    if hit["status"]=="undecidable":
        kind=(hit["line"] or "").split(",")[0].upper()
        result["reason"]=REASONS.get(kind,"此条件需要客户端侧的信息，服务端无法判定")
        # Show what would match if the undecidable rule does not, without asserting it.
        rest=view_["rules"][hit["index"]+1:]
        later=first_match(rest,request,view_["resolve"],(view_["ids"] or [None]*len(view_["rules"]))[hit["index"]+1:])
        if later["status"]=="match":
            result["hypothetical"]={"status":"match","rule":later["line"],"rule_id":later["id"],
                                    "rule_index":hit["index"]+later["index"]+2,
                                    "note":"若前面无法判定的规则不匹配，才会命中这一条。"}
    if hit["status"]=="match":
        line=hit["line"]
        if line.startswith("RULE-SET,"):
            parts=line.split(",");name=parts[1]
            key=None
            if view_["conf"]:
                key=(entry.get("resource_names") or {}).get(name.lstrip(apple.MARK+"/"),name)
            else:key=(view_.get("providers") or {}).get(name)
            result["ruleset"]={"name":name,"version":key,"format":"conf" if view_["conf"] else (view_.get("formats") or {}).get(name,"yaml")}
        result.update(resolve_destination(view_,target_of(line)))
    return result


def _entry(c,rid,target,engine,network):
    row=c.execute("SELECT body FROM catalogs WHERE release=?",(rid,)).fetchone()
    if not row:raise ValueError("目标版本没有统一订阅产物")
    cat=json.loads(s.unseal(row[0]))
    client=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()
    if client:
        data=json.loads(s.unseal(client[0]));cat["targets"].update(data["targets"])
        cat["deliveryProfiles"]=data["deliveryProfiles"]
    p=cat.get("deliveryProfiles",{}).get(target) or cat["profiles"].get(target)
    if p is None:raise ValueError("目标平台不存在，未切换到你没有选择的设备")
    tid=p["adapters"].get(engine) if engine else p["adapters"].get(next(iter(p["adapters"])))
    if not tid:raise ValueError("此平台没有该客户端格式")
    entry=cat["targets"].get(tid,{}).get(network)
    if entry is None:raise ValueError("所选平台、格式和线路尚未发布")
    if entry.get("error"):raise ValueError(entry["error"])
    return {**entry,"target":target,"engine":engine or next(iter(p["adapters"])),"network":network}


def run(c,body):
    rid=int(body.get("release") or c.execute("SELECT release FROM live").fetchone()[0])
    request=body.get("request") or {}
    if not isinstance(request,dict):raise ValueError("请求格式无效")
    cleaned={k:(v if k in ("domain","ip","process","user_agent","url","src_ip","network") else None) for k,v in request.items()}
    for key in ("port","src_port"):
        value=request.get(key)
        cleaned[key]=None if value in (None,"") else int(value)
    if not any(cleaned.get(k) for k in ("domain","ip","process","url","user_agent")):
        raise ValueError("请至少填写域名、IP、进程或 URL 之一")
    target=body.get("target") or "platform-windows";engine=body.get("engine") or "";network=body.get("network") or "default"
    if target.startswith("device:"):
        did=target.split(":",1)[1]
        manifest=json.loads(s.unseal(c.execute("SELECT manifest FROM releases WHERE id=?",(rid,)).fetchone()[0]))
        entry=manifest.get(did)
        if not entry:raise ValueError("这台设备在这个版本没有配置")
        entry={**entry,"target":target,"engine":entry.get("engine"),"network":entry.get("network"),"release":rid}
        left=explain(c,entry,cleaned)
        result={"release":rid,"right":left,"left":left,"changed":False,"request":cleaned}
    else:
        entry=_entry(c,rid,target,engine,network)
        left=explain(c,{**entry,"release":rid},cleaned)
        result={"release":rid,"right":left,"left":left,"changed":False,"request":cleaned}
    compare=body.get("compare") or {}
    if compare.get("network") and compare["network"]!=network:
        other=_entry(c,rid,target,engine,compare["network"])
        right=explain(c,{**other,"release":rid},cleaned)
        result.update(left=left,right=right,changed=left.get("rule")!=right.get("rule"))
    if compare.get("release"):
        other_rid=int(compare["release"])
        other=_entry(c,other_rid,target,engine,network)
        right=explain(c,{**other,"release":other_rid},cleaned)
        result.update(left=left,right=right,changed=left.get("rule")!=right.get("rule"))
    return result
