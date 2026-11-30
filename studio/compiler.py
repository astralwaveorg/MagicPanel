"""Compile isolated, immutable device releases. Feed URLs are materialized on delivery."""
import copy
import json
import re
import time
from urllib.parse import urlsplit

import yaml
from . import store as s

LOAD = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
DUMP = getattr(yaml, "CSafeDumper", yaml.SafeDumper)
BUILTINS = {"DIRECT","REJECT","REJECT-DROP","PASS","COMPATIBLE","GLOBAL"}
CID = re.compile(r"studio:([a-f0-9]{64})\Z")

class _Loader(LOAD):
    def construct_document(self,node):
        active=set();sizes={}
        def measure(n,depth):
            if depth>100:raise ValueError("YAML 嵌套过深")
            if isinstance(n,yaml.ScalarNode):return 1
            k=id(n)
            if k in active:raise ValueError("YAML 引用不能形成循环")
            if k in sizes:return sizes[k]
            active.add(k);size=1
            children=(v for pair in n.value for v in pair) if isinstance(n,yaml.MappingNode) else iter(n.value)
            for child in children:
                size+=measure(child,depth+1)
                if size>2000000:raise ValueError("YAML 展开后过大")
            active.remove(k);sizes[k]=size;return size
        measure(node,0)
        return super().construct_document(node)

    def construct_mapping(self,node,deep=False):
        # Check literal keys before flattening: explicit overrides of YAML merge keys are valid.
        seen=set()
        for k,_ in node.value:
            if k.tag=="tag:yaml.org,2002:merge":continue
            if not isinstance(k,yaml.ScalarNode):raise ValueError("YAML 映射只接受普通字段名")
            key=self.construct_object(k,deep=False)
            if key in seen:raise ValueError(f"YAML 第 {k.start_mark.line+1} 行有重复字段")
            seen.add(key)
        return super().construct_mapping(node,deep)

def load(text):
    try:
        return yaml.load(text,Loader=_Loader)
    except (yaml.YAMLError,RecursionError) as exc:
        mark=getattr(exc,"problem_mark",None)
        raise ValueError("YAML 格式错误"+(f"（第 {mark.line+1} 行）" if mark else "")) from None

def dump(obj):
    return yaml.dump(obj, Dumper=DUMP, sort_keys=False, allow_unicode=True, width=4096)

def rule_target(line):
    fields = line.split(",")
    while len(fields)>1 and fields[-1].strip().lower() in ("no-resolve", "no-track", "pre-matching", "src"):
        fields.pop()
    return fields[-1].strip()

def compile_template(ws, template):
    cfg = copy.deepcopy(template["base"])
    if not isinstance(cfg,dict):raise ValueError("模板配置须为 YAML 映射")
    for label,key in (("节点","proxies"),("策略组","proxy-groups")):
        rows=cfg.get(key,[])
        if not isinstance(rows,list):raise ValueError(label+"须为列表")
        for row in rows:
            if not isinstance(row,dict) or any(not isinstance(row.get(k),str) or not row[k].strip() for k in ("name","type")):raise ValueError(label+"缺少名称或类型")
            if key=="proxy-groups" and any(not isinstance(row.get(k,[]),list) or any(not isinstance(x,str) for x in row.get(k,[])) for k in ("proxies","use")):raise ValueError("策略组成员与来源须为名称列表")
    for k in ("proxy-providers","rule-providers"):
        section=cfg.get(k,{})
        if not isinstance(section,dict) or any(not isinstance(name,str) or not isinstance(entry,dict) for name,entry in section.items()):raise ValueError("资源配置须按名称填写")
    from .inventory import active_rules
    order=active_rules(template["order"],ws)
    try:
        lines = [template.get("resolved_rules",{}).get(rid,ws["rules"][rid]) for rid in order]
    except KeyError:
        raise ValueError("引用了已删除的规则") from None
    if any(not isinstance(l,str) for l in lines):raise ValueError("规则须为单行文本")
    disabled={n for n,m in template.get("identity",{}).get("node",{}).items() if m.get("disabled")}
    if disabled:
        from .node_health import project
        cfg["rules"]=lines;project(cfg,disabled);lines=cfg.pop("rules")
    aliases={n:m["alias"] for n,m in template.get("identity",{}).get("node",{}).items() if m.get("alias") and not m.get("disabled")}
    if aliases:
        from .inventory import target
        for n in cfg.get("proxies",[]):
            n["name"]=aliases.get(n["name"],n["name"])
            if n.get("dialer-proxy") in aliases:n["dialer-proxy"]=aliases[n["dialer-proxy"]]
        for g in cfg.get("proxy-groups",[]):
            if "proxies" in g:g["proxies"]=[aliases.get(x,x) for x in g["proxies"]]
        lines=[target(l,rule_target(l),aliases[rule_target(l)]) if rule_target(l) in aliases else l for l in lines]
    if not lines or not lines[-1].startswith(("MATCH,","FINAL,")):
        raise ValueError("最后一条必须是 MATCH 兜底规则")
    if any(l.startswith(("MATCH,","FINAL,")) for l in lines[:-1]):
        raise ValueError("兜底之前存在提前匹配全部的规则")
    cfg["rules"] = lines
    if not isinstance(cfg.get("proxy-groups"),list):
        raise ValueError("缺少策略组")
    from .dialects import normalize
    if "proxies" in cfg:cfg["proxies"]=[normalize(n,template["engine"]) for n in cfg["proxies"]]
    proxies = [n["name"] for n in cfg.get("proxies",[])]
    groups = {g["name"]:g for g in cfg["proxy-groups"]}
    names = set(proxies) | set(groups) | BUILTINS
    if len(proxies)!=len(set(proxies)) or len(groups)!=len(cfg["proxy-groups"]) or set(groups)&set(proxies) or BUILTINS.intersection(set(groups)|set(proxies)):
        raise ValueError("节点或策略组重名")
    providers = cfg.get("proxy-providers",{})
    rule_sets = cfg.get("rule-providers",{})
    kinds={"DOMAIN","DOMAIN-SUFFIX","DOMAIN-KEYWORD","DOMAIN-REGEX","GEOSITE","GEOIP","IP-CIDR","IP-CIDR6","IP-SUFFIX","IP-ASN","SRC-GEOIP","SRC-IP-ASN","SRC-IP-CIDR","SRC-IP-SUFFIX","DST-PORT","SRC-PORT","IN-PORT","IN-TYPE","IN-USER","IN-NAME","PROCESS-PATH","PROCESS-PATH-REGEX","PROCESS-NAME","PROCESS-NAME-REGEX","NETWORK","DSCP","UID","RULE-SET","AND","OR","NOT","SUB-RULE","MATCH","FINAL","SCRIPT","PROTOCOL","USER-AGENT","URL-REGEX"}
    from .rule_semantics import validate
    for line in lines:
        validate(line)
        typ=line.partition(",")[0] if isinstance(line,str) else ""
        if typ not in kinds:raise ValueError("不支持的规则类型："+typ[:40])
        if typ not in ("FINAL","MATCH") and (len(line.split(","))<3 or not line.split(",")[1].strip()):raise ValueError("规则缺少匹配值或策略目标")
        if typ.startswith("PROCESS-") and template["engine"]=="stash" and template["platform"] in ("ios","tvos"):raise ValueError("此 Stash 平台不支持进程规则")
        if not isinstance(line,str) or "\n" in line or len(line.split(","))<2:
            raise ValueError("规则须为单行")
        if rule_target(line) not in names:
            raise ValueError("规则目标不存在："+rule_target(line))
        if line.startswith("RULE-SET,") and line.split(",")[1] not in rule_sets:
            raise ValueError("规则引用了不存在的规则集："+line.split(",")[1])
    done = set()
    def visit(name,path):
        if name in path:
            raise ValueError("策略组循环引用："+name)
        if name in done:
            return
        g = groups[name]
        if not g.get("proxies") and not g.get("use") and not g.get("include-all") and not g.get("include-all-proxies") and not g.get("include-all-providers"):
            raise ValueError("策略组缺少候选成员："+name)
        for nxt in g.get("proxies",[]):
            if nxt not in names:
                raise ValueError("组成员不存在："+name+" → "+nxt)
            if nxt in groups:
                visit(nxt,path|{name})
        if set(g.get("use",[]))-set(providers):
            raise ValueError("策略组引用的节点来源不存在："+name)
        done.add(name)
    for name in groups:
        visit(name,set())
    chains={n["name"]:n["dialer-proxy"] for n in cfg.get("proxies",[]) if n.get("dialer-proxy")}
    edges={k:list(v.get("proxies",[])) for k,v in groups.items()}
    for k,v in chains.items():
        if v not in names:raise ValueError("链式节点的上游不存在："+k)
        edges[k]=[v]
    if chains:
        done.clear()
        def chain(k,path):
            if k in path:raise ValueError("节点和策略组构成循环引用："+k)
            if k in done:return
            for v in edges.get(k,[]):chain(v,path|{k})
            done.add(k)
        for k in edges:chain(k,set())
    resources = set()
    for section in (providers,rule_sets):
        for name,entry in section.items():
            if entry.get("type","http")=="http":
                m=CID.fullmatch(entry.get("url",""))
                if not m:
                    raise ValueError("远程资源尚未固定："+name)
                resources.add(m[1])
    return cfg,sorted(resources)

def active_ids(t,ws):
    from .inventory import active_rules
    return active_rules(t["order"],ws)

def publish(c,actor,expected,force=False):
    rev,ws=s.workspace(c)
    if expected!=rev:
        raise ValueError("草稿已更新，请重新载入差异")
    active=c.execute("SELECT r.id,r.revision FROM live l JOIN releases r ON r.id=l.release").fetchone()
    from . import node_health
    good=signature=None
    private=set()
    if node_health.strict(c):
        private=node_health.private_routes(c)
        good,signature=node_health.decision(c,ws)
        force=force or signature!=c.execute("SELECT signature FROM node_gate").fetchone()[0]
    if not force and active and active["revision"]==rev:
        return active["id"]
    from .routing import effective,overlay
    manifests={}
    live_devices={}
    if active:
        row=c.execute("SELECT manifest FROM releases WHERE id=?",(active["id"],)).fetchone()
        live_devices=json.loads(s.unseal(row[0])) if row else {}
    def device_output(entry,c,ws,d,cfg,network):
        from . import delivery
        tid=d["template"];platform=ws["templates"][tid]["platform"];engine=d["engine"]
        p=ws["profiles"].get(d.get("profile")) or {}
        extra=tuple(p.get("native_rules",{}).get(engine,[]))
        mapping=p.get("node_adapters",{}).get(engine,{})
        try:
            result=delivery.apple_output(c,cfg,engine,platform,extra,mapping)
        except (ValueError,KeyError,TypeError) as e:
            kept=delivery.retain_conf(c,active["id"],live_devices.get(d["id"]) or {},cfg,engine,extra,
                                      tid,network,ws.get("source_removals",{}),platform=platform,mapping=mapping) if active else None
            if kept:
                return {**kept,"engine":engine,"format":"conf","optional":False,"target":tid,"network":network,
                        "note":"这台设备沿用发布 #"+str(kept.get("retained_from"))+"；已核对规则去向等价"}
            reason=str(e) if isinstance(e,ValueError) else "模板字段不完整"
            raise ValueError("设备「"+d["name"]+"」· "+engine+"："+reason) from None
        mobile=platform=="ios" or engine=="shadowrocket"
        kept_ids=[rid for rid,line in zip(entry["rule_ids"],cfg["rules"]) if not (mobile and line.startswith("PROCESS-NAME,"))]
        result.update(rule_ids=list(extra)+kept_ids)
        return {**entry,**result,"engine":engine,"format":"conf","optional":False,"target":tid,"network":network}
    def build(tid,network,device=None):
        pair=(tid,network,device["id"] if device else None)
        if pair in manifests:return manifests[pair]
        t=effective(ws,ws["templates"][tid],network)
        if device and device.get("overrides"):
            t=overlay(ws,t,device["overrides"].get(network,{}))
        try:
            cfg,resources=compile_template(ws,t)
            excluded=empty=0
            if good is not None:
                leaves=cfg.get("proxies",[])
                dedicated={t.get("identity",{}).get("node",{}).get(n["name"],{}).get("alias") or n["name"] for n in t["base"].get("proxies",[]) if node_health.dedicated(n,private)}
                removed={n["name"] for n in leaves if node_health.key(n) not in good and n["name"] not in dedicated}
                empty=node_health.project(cfg,removed)
                excluded=len(leaves)-len(cfg.get("proxies",[]))
                if leaves and not cfg.get("proxies"):raise ValueError("当前模板没有通过检测的节点")
            from .intent import check_business_groups
            check_business_groups(cfg,ws.get("intent",{}))
            for key in resources:
                if not c.execute("SELECT 1 FROM blobs WHERE id=?",(key,)).fetchone():raise ValueError("依赖资源缺失")
            text=dump(cfg)
            if t["engine"]=="mihomo":
                from .corecheck import verify
                verify(c,cfg,text)
        except (ValueError,TypeError,KeyError) as e:
            if device:
                raise ValueError(f"设备「{device['name']}」· {ws['networks'][network]['name']}：{e}") from None
            raise ValueError(f"{t['name']} · {ws['networks'][network]['name']}：{e}") from None
        from .intent import describe_egress,proxy_exceptions
        manifests[pair]={"config":s.put_blob(c,text.encode()),"resources":resources,"engine":t["engine"],"yaml_revision":2,
                         "rule_ids":active_ids(t,ws),"nodes":len(cfg.get("proxies",[])),"egress":describe_egress(cfg),
                         "proxy_exceptions":proxy_exceptions(cfg),"target":tid,"network":network}
        if good is not None:manifests[pair].update(qualified=True,excluded=excluded,empty=empty)
        if device and device.get("engine") in ("surge","surge5","shadowrocket"):
            manifests[pair]=device_output(manifests[pair],c,ws,device,cfg,network)
        return manifests[pair]
    # Even a platform without an enrolled device must have a valid baseline.
    for tid in ws["templates"]:build(tid,"default")
    devices={did:build(d["template"],d.get("network","default"),{**d,"id":did}) for did,d in ws["devices"].items() if d["enabled"]}
    profiles=ws.get("profiles",{})
    from .intent import ensure as ensure_intent
    mine=ensure_intent(ws)
    catalog={"profiles":profiles,"targets":{},"networks":{k:v["name"] for k,v in ws["networks"].items()},
             "intent":{"mode":mine["mode"],"business":[{"id":b["id"],"name":b["name"],"group":b["group"],"must":b["must"]} for b in mine.get("business",[])]}}
    for profile in profiles.values():
        for tid in profile["adapters"].values():
            catalog["targets"][tid]={network:build(tid,network) for network in ws["networks"]}
    if not devices and not profiles:
        raise ValueError("没有启用的设备")
    rid=c.execute("INSERT INTO releases(revision,at,actor,manifest) VALUES(?,?,?,?)",
                  (rev,int(time.time()),actor,s.seal(s.encode(devices)))).lastrowid
    if profiles:
        from .subscription import issue,DEFAULT_ENGINE
        issue(c)
        from . import delivery
        required={(d.get("profile"),d.get("engine")) for d in ws["devices"].values() if d["enabled"] and d.get("profile") and d.get("engine")}
        for pid,p in profiles.items():required.add((pid,DEFAULT_ENGINE.get(p["platform"])))
        delivery.prepare(c,rid,catalog,ws.get("source_removals",{}),required)
        if active:delivery.protect_existing_outputs(c,active["id"],rid)
        c.execute("INSERT INTO catalogs VALUES(?,?)",(rid,s.seal(s.encode(catalog))))
    c.execute("INSERT OR REPLACE INTO live VALUES(1,?)",(rid,))
    if signature is not None:c.execute("UPDATE node_gate SET enabled=1, signature=?",(signature,))
    s.event(c,actor,f"发布 #{rid} · 草稿 {rev}")
    return rid

def materialize(raw, root, release):
    return materialize_cfg(load(raw),root,release)

def materialize_cfg(cfg,root,release):
    for section in ("rule-providers","proxy-providers"):
        for entry in cfg.get(section,{}).values():
            m=CID.fullmatch(entry.get("url",""))
            if m:
                entry["url"]=f"{root}/r/{release}/{m[1]}"
    host=urlsplit(root).hostname
    cfg["rules"]=[l.replace("{FEED_HOST}",host) for l in cfg["rules"]]
    filt=cfg.get("dns",{}).get("fake-ip-filter")
    if isinstance(filt,list) and "+."+host not in filt:
        filt.append("+."+host)
    return dump(cfg).encode()
