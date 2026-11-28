"""Transactional editor. Secrets and large config objects stay off the summary route."""
import copy
import json
import secrets
from . import model, inventory
from . import compiler as cc, store as s

def uid(prefix): return prefix+secrets.token_hex(10)

def label(value):
    if not isinstance(value,str) or not value.strip() or len(value)>160:
        raise ValueError("名称须为 1–160 个字符")
    return value.strip()

def summary(c):
    rev,w=s.workspace(c)
    live=c.execute("SELECT r.id,r.revision FROM releases r JOIN live l ON r.id=l.release").fetchone()
    from .ordering import displayed
    pending={r[0] for r in c.execute("SELECT id FROM source_refresh_queue")}
    checks={r["key"]:r for r in c.execute("SELECT key,at,error FROM checks WHERE kind='source'")}
    return dict(revision=rev,live=dict(live) if live else None,origin=w.get("origin_build"),
        networks=w["networks"],profiles=w.get("profiles",{}),policies=w["policies"],pool_count=len({n["name"] for t in w["templates"].values() for n in t["base"].get("proxies",[])}),
        templates=[dict(id=k,policy=t["policy"],name=t["name"],engine=t["engine"],platform=t["platform"],rules=len(t["order"]),
                        nodes=len(t["base"].get("proxies",[])),groups=[g["name"] for g in t["base"].get("proxy-groups",[])]) for k,t in w["templates"].items()],
        devices=[dict(id=k,**d) for k,d in w["devices"].items()],
        rule_state=w.get("rule_state",{}),rules=w["rules"],resources=[{"name":k,"format":r["format"],"behavior":r["behavior"],"kind":r.get("kind","inline"),"repo_sha":r.get("repo_sha"),"managed":bool(r.get("managed")),"remote":bool(r.get("url"))} for k in displayed(c,"resources",w["resources"]) for r in [w["resources"][k]]],
        sources=[{"id":k,"pending":k in pending,**{x:v.get(x) for x in ("name","managed","snapshot_count","interval","template","group","scope")}, "checked":checks[k]["at"] if k in checks else None,"issue":checks[k]["error"] if k in checks else ""} for k in displayed(c,"sources",w["sources"]) for v in [w["sources"][k]]],
        releases=[dict(r) for r in c.execute("SELECT id,revision,at,actor,EXISTS(SELECT 1 FROM catalogs WHERE catalogs.release=releases.id) AS unified FROM releases ORDER BY id DESC LIMIT 30")],
        auto=dict(c.execute("SELECT enabled,error FROM automation").fetchone()))

def template_detail(t,w=None,tid=None):
    owned=inventory.owners(w,tid) if w else {}
    # Node credentials are deliberately separate from frequently edited target settings.
    return dict(name=t["name"],engine=t["engine"],platform=t["platform"],order=t["order"],resolved_rules=t.get("resolved_rules",{}),
                groups=t["base"].get("proxy-groups",[]),nodes=[{"name":n["name"],"type":n["type"],**t.get("identity",{}).get("node",{}).get(n["name"],{}),"source":owned.get(n["name"],("",""))[1]} for n in t["base"].get("proxies",[])],
                settings={k:v for k,v in t["base"].items() if k not in ("proxy-groups","proxies","proxy-providers","rule-providers","rules")})

def edit(c,actor,rev,op,p):
    old,w=s.workspace(c)
    if rev!=old: raise ValueError("草稿已变化，请刷新后重试")
    previous=copy.deepcopy(w)
    templates=w["templates"]; rules=w["rules"]; devices=w["devices"]
    t=templates.get(p.get("template"))
    if op in ("template_edit","node_add","node_remove","node_batch","rule_order","device_save") and t is None:
        raise ValueError("请选择有效模板")
    if op=="node_change":
        if p.get("action")=="replace" and "yaml" in p:
            rows=cc.load(p["yaml"])
            if not isinstance(rows,dict) or not isinstance(rows.get("proxies"),list) or len(rows["proxies"])!=1:raise ValueError("请提供仅含一个节点的 proxies 列表")
            p={**p,"node":rows["proxies"][0]}
        inventory.node_change(w,p["template"],p)
        from .routing import effective
        for network in w["networks"]:cc.compile_template(w,effective(w,t,network))
    elif op=="rule_toggle":
        rid=p["id"]
        if rid not in rules or rules[rid].startswith(("MATCH,","FINAL,")) or type(p.get("enabled"))!=bool:raise ValueError("兜底规则不能停用，或规则状态无效")
        w.setdefault("rule_state",{}).setdefault(rid,{})["disabled"]=not p["enabled"]
    elif op=="rule_batch":
        lines=p.get("lines");selected=p.get("templates")
        if not isinstance(lines,list) or not 1<=len(lines)<=500 or not selected or set(selected)-templates.keys():raise ValueError("请选择模板，每次导入 1–500 条规则")
        if any(not isinstance(l,str) or len(l)>1500 or any(x in l for x in ("\n","\r","\0")) or l.startswith(("MATCH,","FINAL,")) for l in lines):raise ValueError("批量导入仅接受单行匹配规则，兜底保留在末尾")
        if len(set(lines))!=len(lines) or any(rules[r] in lines for k in selected for r in templates[k]["order"]):raise ValueError("导入中存在重复规则，草稿未改变")
        ids=[uid("r") for _ in lines];rules.update(zip(ids,lines));rest=set(selected)
        for pid,policy in w["policies"].items():
            scope={k for k,tmp in templates.items() if tmp["policy"]==pid}
            if scope and scope<=rest:
                order=policy["order"][:];order[-1:-1]=ids;model.change_order(w,pid,order);rest-=scope
        for k in rest:templates[k]["order"][-1:-1]=ids
        for k in selected:
            cc.compile_template(w,templates[k])
            if any(i["id"] in ids or i["earlier"] in ids for i in inventory.conflicts(w,templates[k])):raise ValueError("导入条件与已有规则冲突")
    elif op=="network_save":
        from .routing import save
        save(w,p)
    elif op=="profile_copy":
        from .platforms import duplicate
        duplicate(w,p["from"],label(p["name"]),uid("platform-"))
    elif op=="group_save":
        if not t:raise ValueError("模板不存在")
        groups=t["base"].setdefault("proxy-groups",[])
        name=label(p["name"]); prev=p.get("original")
        g=next((g for g in groups if g["name"]==prev),None) if prev else None
        if prev and not g:raise ValueError("原策略组不存在")
        if prev and name!=prev:inventory.rename_group(w,t,p["template"],prev,name);g["name"]=name
        if not prev and any(g["name"]==name for g in groups):raise ValueError("组名重复")
        typ=p["type"]; members=p["members"]
        if typ not in ("select","fallback","url-test","load-balance","relay"):raise ValueError("不支持的组类型")
        if not isinstance(members,list) or len(set(members))!=len(members) or not (members or (g or {}).get("use")):raise ValueError("请指定不重复的候选成员")
        if not g:g={"name":name};groups.append(g)
        g.update(type=typ,proxies=[name if prev and x==prev else x for x in members])
        if typ in ("fallback","url-test","load-balance"):
            g.setdefault("interval",600)
            if t["engine"]=="mihomo":g.setdefault("url","https://www.gstatic.com/generate_204")
        cc.compile_template(w,t)
    elif op=="template_edit":
        t["name"]=label(p["name"])
        groups=p["groups"]; settings=p["settings"]
        if not isinstance(groups,list) or not isinstance(settings,dict) or set(settings)&{"rules","proxies","proxy-providers","proxy-groups","rule-providers"}: raise ValueError("高级设置不能覆盖结构段")
        for k in list(t["base"]):
            if k not in ("proxy-groups","proxies","proxy-providers","rule-providers"): del t["base"][k]
        t["base"].update(settings); t["base"]["proxy-groups"]=groups
        cc.compile_template(w,t)
    elif op=="policy_order":
        pid=p["policy"];order=p["order"]
        if not isinstance(order,list) or not order or set(order)-rules.keys():raise ValueError("方案规则无效")
        model.change_order(w,pid,order)
        for tmp in templates.values():
            if tmp["policy"]==pid:cc.compile_template(w,tmp)
    elif op=="template_import":
        doc=cc.load(p["yaml"])
        if not isinstance(doc,dict) or not isinstance(doc.get("rules"),list):raise ValueError("模板需要 rules 和策略组")
        if any(k in doc for k in ("script","scripts","mitm","http","external-ui-url","external-controller","listeners")):raise ValueError("公共模板含需要单独审查的扩展或监听设置")
        if doc.get("proxy-providers"):raise ValueError("请先将节点来源导入并固定为本地节点")
        for rn,entry in doc.get("rule-providers",{}).items():
            res=w["resources"].get(rn)
            if not res or res["behavior"]!=entry.get("behavior"):raise ValueError("请先维护规则资源："+rn)
            entry["url"]="studio:"+res["blob"];entry["format"]=res["format"]
        order=[]
        lookup={v:k for k,v in rules.items()}
        for l in doc.pop("rules"):
            rid=lookup.get(l) or uid("r");rules[rid]=l;lookup[l]=rid;order.append(rid)
        eng=p["engine"]
        if p["platform"] not in ("windows","macos","ios","tvos","android") or (p["platform"] in ("ios","tvos") and eng!="stash"):raise ValueError("平台与客户端不匹配")
        if eng not in ("stash","mihomo"):raise ValueError("未知引擎")
        tmpl=dict(name=label(p["name"]),engine=eng,platform=label(p["platform"]),base=doc,order=order)
        pid=uid("p");w["policies"][pid]={"name":tmpl["name"],"order":order.copy()};tmpl["policy"]=pid
        cc.compile_template(w,tmpl);tid=uid("t");templates[tid]=tmpl
        w.setdefault("profiles",{})[uid("platform-")]={"name":tmpl["name"],"platform":tmpl["platform"],"adapters":{eng:tid},"policy":pid}
    elif op=="source_save":
        sid=p.get("id") or uid("s")
        existing=w["sources"].get(sid,{})
        scope=p.get("scope",existing.get("scope","target"))
        if scope not in ("target","policy"):raise ValueError("来源作用范围无效")
        if existing.get("owned") and (existing.get("template")!=p["template"] or existing.get("group")!=p["group"] or existing.get("scope","target")!=scope):raise ValueError("已有托管节点时请新建绑定或保持原组")
        tmpl=templates[p["template"]]
        if p["group"] not in [g["name"] for g in tmpl["base"]["proxy-groups"]]:raise ValueError("分组不存在")
        if scope=="policy" and any(p["group"] not in {g["name"] for g in v["base"]["proxy-groups"]} for v in templates.values() if v["policy"]==tmpl["policy"]):raise ValueError("部分客户端适配没有此策略组")
        url=p.get("url") or existing.get("url","")
        if not url.startswith("https://"):raise ValueError("需要 HTTPS 订阅地址")
        existing.update(name=label(p["name"]),scope=scope,url=url,template=p["template"],group=p["group"],managed=bool(p.get("managed")),interval=max(300,min(604800,int(p.get("interval",21600)))))
        w["sources"][sid]=existing
    elif op=="resource_bind":
        name=label(p["name"]); fmt=p["format"]; beh=p["behavior"];url=p.get("url","")
        if fmt not in ("mrs","yaml") or beh not in ("classical","domain","ipcidr") or (fmt=="mrs" and beh=="classical"):raise ValueError("格式与行为不兼容")
        existing=w["resources"].get(name)
        if existing and existing.get("kind")=="repo" and url:raise ValueError("仓库资源不能改绑为普通远程地址")
        if existing and (fmt!=existing["format"] or beh!=existing["behavior"]):raise ValueError("不得改变现有资源类型，请使用新名称")
        if url and not url.startswith("https://"):raise ValueError("需要 HTTPS 规则地址")
        if not existing:
            if fmt!="yaml":raise ValueError("新建资源请先导入 YAML 正文")
            content=p["content"];content_doc=cc.load(content)
            if not isinstance(content_doc,dict) or not isinstance(content_doc.get("payload"),list) or not content_doc["payload"]:raise ValueError("请提供非空 payload")
            existing=dict(blob=s.put_blob(c,content.encode()),format=fmt,behavior=beh);w["resources"][name]=existing
        existing.update(managed=bool(p.get("managed")) and bool(url or existing.get("url")),interval=86400)
        if url:existing["url"]=url;existing["kind"]="remote"
        if t:
            import hashlib
            path="./rules/"+hashlib.sha256(name.encode()).hexdigest()[:16]+"."+fmt
            t["base"].setdefault("rule-providers",{}).setdefault(name,dict(type="http",behavior=beh,format=fmt,url="studio:"+existing["blob"],path=path,interval=86400))
    elif op=="rule_order":
        order=p["order"]
        if not isinstance(order,list) or set(order)-rules.keys(): raise ValueError("规则标识无效")
        t["order"]=order; cc.compile_template(w,t)
    elif op=="rule_save":
        line=p["line"].strip()
        if not line or len(line)>1500 or "\n" in line or len(line.split(","))<2: raise ValueError("请输入完整的一行规则")
        rid=p.get("id")
        if rid and rid not in rules: raise ValueError("规则不存在")
        if not rid:
            rid=uid("r")
            selected=p["templates"]
            if not selected or set(selected)-templates.keys(): raise ValueError("请选择应用模板")
            rest=set(selected)
            for pid,pol in w["policies"].items():
                target_ids={k for k,tmp in templates.items() if tmp["policy"]==pid}
                if target_ids and target_ids<=rest:
                    order=pol["order"].copy();order.insert(0 if p.get("first") else max(0,len(order)-1),rid)
                    model.change_order(w,pid,order);rest-=target_ids
            for k in rest:templates[k]["order"].insert(0 if p.get("first") else max(0,len(templates[k]["order"])-1),rid)
        if rid in rules and rules[rid]!=line:
            for tmp in templates.values():tmp.get("resolved_rules",{}).pop(rid,None)
        rules[rid]=line
        for tmp in templates.values():
            if rid in tmp["order"]: cc.compile_template(w,tmp)
    elif op=="rule_remove":
        rid=p["id"]
        for tmp in templates.values():
            if rid in tmp["order"]:
                tmp["order"]=[x for x in tmp["order"] if x!=rid]; cc.compile_template(w,tmp)
        for pol in w["policies"].values():pol["order"]=[x for x in pol["order"] if x!=rid]
        for net in w["networks"].values():
            cfg=net["rules"];cfg.get("targets",{}).pop(rid,None)
            for k in ("first","omit"):
                if k in cfg:cfg[k]=[v for v in cfg[k] if v!=rid]
        w.get("rule_state",{}).pop(rid,None)
        for tmp in templates.values():tmp.get("resolved_rules",{}).pop(rid,None)
        del rules[rid]
    elif op=="policy_nodes":
        pid=p["policy"];group=p["group"];variants=p["variants"]
        for tmp in templates.values():
            if tmp["policy"]!=pid:continue
            nodes=variants[tmp["engine"]]
            g=next((g for g in tmp["base"]["proxy-groups"] if g["name"]==group),None)
            if not g:raise ValueError("部分目标没有同名策略组，请选择单个目标")
            for n in nodes:
                if not isinstance(n,dict) or not n.get("type") or not n.get("server") or not 1<=int(n.get("port",0))<=65535:raise ValueError("节点字段无效")
                tmp["base"].setdefault("proxies",[]).append(copy.deepcopy(n));g.setdefault("proxies",[]).append(label(n["name"]))
            cc.compile_template(w,tmp)
    elif op in ("node_add","node_batch"):
        members=next((g for g in t["base"]["proxy-groups"] if g["name"]==p["group"]),None)
        if not members: raise ValueError("目标策略组不存在")
        nodes=p["nodes"] if op=="node_batch" else [p["node"]]
        if not isinstance(nodes,list) or not nodes or len(nodes)>3000:raise ValueError("节点数量无效")
        for n in nodes:
            if not isinstance(n,dict) or not n.get("server") or not n.get("type") or not 1<=int(n.get("port",0))<=65535: raise ValueError("节点缺少协议、地址或有效端口")
            name=label(n["name"])
            t["base"].setdefault("proxies",[]).append(n); members.setdefault("proxies",[]).append(name)
        cc.compile_template(w,t)
    elif op=="node_remove":
        name=p["name"]
        if name in inventory.owners(w,p["template"]):raise ValueError("请在订阅来源中维护此节点")
        if any(inventory.references(w,p["template"],name)[k] for k in ("rules","networks","chains")):raise ValueError("节点仍被规则、线路或链式节点引用")
        t["base"]["proxies"]=[n for n in t["base"]["proxies"] if n["name"]!=name]
        for g in t["base"]["proxy-groups"]:
            if "proxies" in g: g["proxies"]=[x for x in g["proxies"] if x!=name]
        cc.compile_template(w,t)
    elif op=="device_save":
        did=p.get("id") or uid("d")
        if p.get("id") and did not in devices: raise ValueError("设备不存在")
        if did not in devices: s.new_token(c,did)
        network=p.get("network","default")
        if network not in w["networks"]:raise ValueError("线路方案不存在")
        profile=next((k for k,v in w.get("profiles",{}).items() if p["template"] in v["adapters"].values()),None)
        devices[did]=dict(name=label(p["name"]),enabled=bool(p.get("enabled",True)),template=p["template"],profile=profile,engine=t["engine"],network=network)
    elif op=="device_rotate":
        if p["id"] not in devices: raise ValueError("设备不存在")
        s.new_token(c,p["id"])
    elif op=="native_nodes":
        from . import native_scope,rule_view
        profile=w["profiles"][p["profile"]];engine=p["engine"]
        if engine not in rule_view.engines(profile["platform"]):raise ValueError("平台没有此客户端")
        base=templates[profile["adapters"].get("stash") or profile["adapters"]["mihomo"]]
        mapping=native_scope.parse(p["content"])
        cfg,_=cc.compile_template(w,base)
        native_scope.apply(cfg,mapping)
        health=native_scope.issues(cfg,engine)
        if set(mapping.values())-set(health["available"]):raise ValueError("替代节点也不受此客户端支持")
        profile.setdefault("node_adapters",{})[engine]=mapping
    elif op=="native_rules":
        from . import rule_view
        profile=w["profiles"].get(p.get("profile"))
        engine=p.get("engine")
        if not profile or engine not in rule_view.engines(profile["platform"]):raise ValueError("该平台不支持此客户端")
        base=templates[profile["adapters"].get("stash") or profile["adapters"]["mihomo"]]
        names={"DIRECT","REJECT",*(g["name"] for g in base["base"]["proxy-groups"])}
        profile.setdefault("native_rules",{})[engine]=rule_view.native_lines(p["content"],engine,names)
    elif op=="source_remove":
        from .source_nodes import remove
        remove(c,w,p["id"])
    elif op=="source_detach":
        src=w["sources"].get(p["id"])
        if not src:raise ValueError("来源不存在")
        # Keep its last nodes as independent records and preserve all references.
        del w["sources"][p["id"]]
        c.execute("DELETE FROM checks WHERE kind='source' AND key=?",(p["id"],))
        c.execute("DELETE FROM source_refresh_queue WHERE id=?",(p["id"],))
    elif op=="resource_remove":
        name=p["name"]
        if name not in w["resources"]:raise ValueError("规则资源不存在")
        used=[tmp["name"] for tmp in templates.values() if any(rules[r].startswith("RULE-SET,"+name+",") for r in tmp["order"])]
        if used:raise ValueError("仍有模板引用该规则集："+", ".join(used))
        for tmp in templates.values():tmp["base"].get("rule-providers",{}).pop(name,None)
        del w["resources"][name]
    elif op=="resource_edit":
        name=label(p["name"]); text=p["content"]
        if not isinstance(text,str) or len(text)>1000000: raise ValueError("规则资源太大")
        data=cc.load(text)
        if not isinstance(data,dict) or not isinstance(data.get("payload"),list) or not all(isinstance(x,str) for x in data["payload"]): raise ValueError("资源须包含 payload 字符串列表")
        oldres=w["resources"].get(name)
        if oldres and oldres.get("kind")=="repo":raise ValueError("仓库规则请在「规则管理 → 仓库规则集」中编辑，再应用到草稿")
        if not oldres or oldres["format"]!="yaml": raise ValueError("仅支持编辑已有 YAML 规则资源")
        key=s.put_blob(c,text.encode())
        for tt in templates.values():
            entry=tt["base"].get("rule-providers",{}).get(name)
            if entry:entry["url"]="studio:"+key
        oldres.update(blob=key,kind="inline",url="",managed=False)
    else: raise ValueError("未知操作")
    inventory.reconcile(w,previous)
    c.execute("UPDATE draft SET revision=?,body=? WHERE id=1",(old+1,s.encode_workspace(w)))
    s.event(c,actor,op)
    return old+1
