"""Transactional editor. Secrets and large config objects stay off the summary route."""
import copy
import json
import secrets
from . import model, inventory
from . import compiler as cc, store as s

def uid(prefix): return prefix+secrets.token_hex(10)

def place_members(w,group,names):
    """A group that never selected a proxy must not keep DIRECT as its first choice.

    The first usable node becomes the default exit and DIRECT stays as an explicit fallback.
    Once any real candidate exists, user order is preserved and new names are appended.
    """
    from .intent import ensure as ensure_intent
    existing=list(group.get("proxies") or [])
    names=[n for n in names if n not in existing]
    if not names:return
    if ensure_intent(w)["mode"]!="direct" and set(existing)<={"DIRECT","REJECT"}:
        group["proxies"]=list(dict.fromkeys(names+(["DIRECT"] if "DIRECT" in existing else [])))
    else:
        group["proxies"]=list(dict.fromkeys(existing+names))

def label(value):
    if not isinstance(value,str) or not value.strip() or len(value)>160:
        raise ValueError("名称须为 1–160 个字符")
    return value.strip()

def summary(c):
    from .journal import RELEASE_ROWS
    rev,w=s.workspace(c)
    live=c.execute("SELECT r.id,r.revision FROM releases r JOIN live l ON r.id=l.release").fetchone()
    from .ordering import displayed
    from .device import lifecycle
    from .intent import ensure as ensure_intent, MODES
    pending={r[0] for r in c.execute("SELECT id FROM source_refresh_queue")}
    checks={(r["kind"],r["key"]):r for r in c.execute("SELECT kind,key,at,error FROM checks WHERE kind IN ('source','resource')")}
    intent=ensure_intent(w)
    devices=[dict(id=k,**d) for k,d in w["devices"].items()]
    manifest={};published_profiles=[];published_intent={"mode":"proxy"}
    if live:
        row=c.execute("SELECT manifest FROM releases WHERE id=?",(live["id"],)).fetchone()
        if row:manifest=json.loads(s.unseal(row[0]))
        cat_row=c.execute("SELECT body FROM catalogs WHERE release=?",(live["id"],)).fetchone()
        if cat_row:
            catalog=json.loads(s.unseal(cat_row[0]))
            published_intent=catalog.get("intent") or published_intent
            client_row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(live["id"],)).fetchone()
            if client_row:
                published_profiles=sorted(json.loads(s.unseal(client_row[0]))["deliveryProfiles"])
    stages=lifecycle(c,w["devices"],manifest,live["id"] if live else None)
    from .intent import readiness
    from .delivery import published_entry
    legacy_counts=dict(c.execute("SELECT m.owner,count(*) FROM device_type_members m JOIN devices d ON d.id=m.member WHERE m.owner!=m.member GROUP BY m.owner"))
    for item in devices:
        item["legacy_links"]=legacy_counts.get(item["id"],0)
        item.update(stages.get(item["id"],{}))
        entry=published_entry(c,manifest.get(item["id"]))
        item["readiness"]=readiness(entry,published_intent) if entry else {"state":"missing","reason":"这台设备还没有发布产物。","claimable":False}
    return dict(revision=rev,live=dict(live) if live else None,origin=w.get("origin_build"),
        networks=w["networks"],profiles=w.get("profiles",{}),policies=w["policies"],pool_count=len({n["name"] for t in w["templates"].values() for n in t["base"].get("proxies",[])}),
        intent={"mode":intent["mode"],"mode_name":MODES[intent["mode"]],"asked":bool(intent.get("asked")),"business":intent.get("business",[])},
        templates=[dict(id=k,policy=t["policy"],name=t["name"],engine=t["engine"],platform=t["platform"],rules=len(t["order"]),
                        nodes=len(t["base"].get("proxies",[])),groups=[g["name"] for g in t["base"].get("proxy-groups",[])]) for k,t in w["templates"].items()],
        devices=devices,
        rule_state=w.get("rule_state",{}),rules=w["rules"],resources=[{"name":k,"format":r["format"],"behavior":r["behavior"],"kind":r.get("kind","inline"),"repo_sha":r.get("repo_sha"),"managed":bool(r.get("managed")),"remote":bool(r.get("url")),"maintenance":r.get("maintenance") or ("studio" if r.get("managed") else "manual"),"checked":checks[("resource",k)]["at"] if ("resource",k) in checks else None,"issue":checks[("resource",k)]["error"] if ("resource",k) in checks else ""} for k in displayed(c,"resources",w["resources"]) for r in [w["resources"][k]]],
        sources=[{"id":k,"pending":k in pending,**{x:v.get(x) for x in ("name","managed","snapshot_count","interval","template","group","scope","udp","filter","incompatible")},"maintenance":v.get("maintenance") or ("studio" if v.get("managed") else "manual"),"checked":checks[("source",k)]["at"] if ("source",k) in checks else None,"issue":checks[("source",k)]["error"] if ("source",k) in checks else ""} for k in displayed(c,"sources",w["sources"]) for v in [w["sources"][k]]],
        releases=[dict(r) for r in c.execute(RELEASE_ROWS+" ORDER BY r.id DESC")],
        auto=dict(c.execute("SELECT enabled,error FROM automation").fetchone()),
        publishedProfiles=published_profiles,liveIntent=published_intent)

def template_detail(t,w=None,tid=None):
    owned=inventory.owners(w,tid) if w else {}
    from .pool import group_role
    # Node credentials are deliberately separate from frequently edited target settings.
    return dict(name=t["name"],engine=t["engine"],platform=t["platform"],order=t["order"],resolved_rules=t.get("resolved_rules",{}),
                group_roles={g["name"]:group_role(t,g) for g in t["base"].get("proxy-groups",[])},node_groups=t.get("node_groups",{}),shared_groups=list((w or {}).get("pool_groups",{}).get(t["policy"],{})),groups=t["base"].get("proxy-groups",[]),nodes=[{"name":n["name"],"type":n["type"],**t.get("identity",{}).get("node",{}).get(n["name"],{}),"source":owned.get(n["name"],("",""))[1]} for n in t["base"].get("proxies",[])],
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
        from .routing import effective
        if p.get("scope")=="adopt":
            from .pool import adopt_manual
            adopt_manual(w,p["template"],p["id"]);p={**p,"scope":"pool"}
        orig,meta=inventory.node_row(w,p["template"],p["id"])
        manual=w.get("manual_pool",{});mid=meta.get("manual_id")
        if meta.get("pool") and (p["action"] in ("replace","remove","rename") or p["action"]=="toggle" and p.get("scope")=="pool"):
            if p.get("scope")!="pool":raise ValueError("请从共享池维护该手动节点")
            if mid not in manual:raise ValueError("找不到共享池原始记录")
            if p["action"]=="replace":manual[mid]["node"]=copy.deepcopy(p["node"])
            elif p["action"]=="rename":manual[mid]["node"]["name"]=p["name"]
            elif p["action"]=="remove":del manual[mid]
            else:manual[mid]["disabled"]=not p["enabled"]
        for target,node_id in inventory.manual_targets(w,p["template"],p["id"],p.get("scope","target")):
            local={**p,"id":node_id}
            if local["action"]=="replace":
                from .dialects import normalize
                local["node"]=normalize(local["node"],templates[target]["engine"])
            inventory.node_change(w,target,local)
            for network in w["networks"]:cc.compile_template(w,effective(w,templates[target],network))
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
    elif op=="node_group_save":
        from .pool import group_save
        group_save(w,p)
    elif op=="pool_nodes":
        from .pool import add_manual
        add_manual(w,p["nodes"])
    elif op in ("group_save","group_remove"):
        from . import group_edit
        if op=="group_save" and p.get("original") in t.get("node_groups",{}):raise ValueError("请在节点分组中编辑动态组")
        shared=w.get("pool_groups",{}).get(t["policy"],{})
        scope="policy" if op=="group_remove" and p["name"] in shared else p.get("scope","target")
        group_edit.change(w,{**p,"scope":scope},delete=op=="group_remove")
        for tmp in templates.values():
            if tmp is not t and not (scope=="policy" and tmp["policy"]==t["policy"]):continue
            marked=tmp.get("policy_groups",[])
            if p.get("original") in marked:marked.remove(p["original"])
            if op=="group_save" and (not p.get("original") or p.get("role")=="policy"):
                if p["name"] not in marked:marked.append(p["name"])
                tmp["policy_groups"]=marked
            elif op=="group_remove" and p["name"] in marked:marked.remove(p["name"])
        if op=="group_remove":
            for tmp in templates.values():
                if tmp is t or scope=="policy" and tmp["policy"]==t["policy"]:tmp.get("node_groups",{}).pop(p["name"],None)
            shared.pop(p["name"],None)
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
    elif op=="intent_save":
        from . import intent
        intent.save(w,p)
    elif op=="scenario_save":
        name=label(p["name"]);request=p.get("request") or {}
        if not isinstance(request,dict) or not any(request.get(k) for k in ("domain","ip","process","url","user_agent")):
            raise ValueError("请填写要保存的请求特征")
        rows=[row for row in w.setdefault("scenarios",[]) if row["name"]!=name]
        if len(rows)>=20:raise ValueError("最多保存 20 个场景，请先删除旧场景")
        rows.append({"id":uid("sc-"),"name":name,"request":{k:request.get(k) for k in ("domain","ip","port","src_ip","src_port","process","network","url","user_agent") if request.get(k) not in (None,"")},
                     "target":p.get("target",""),"engine":p.get("engine",""),"network":p.get("network","default")})
        w["scenarios"]=rows
    elif op=="scenario_remove":
        w["scenarios"]=[row for row in w.get("scenarios",[]) if row["id"]!=p["id"]]
    elif op=="tuning_apply":
        from . import tuning
        tuning.apply(w,p)
    elif op in ("source_save","onboard_save"):
        if op=="onboard_save":
            from . import intent
            intent.save(w,{"mode":p["mode"]})
        sid=p.get("id") or uid("s")
        existing=w["sources"].get(sid,{})
        scope=p.get("scope",existing.get("scope","target") if p.get("group") else "pool")
        tid,group=p.get("template"),p.get("group")
        adopting=False
        if scope=="pool":
            if existing.get("template") and existing.get("group") and existing.get("scope")!="pool":
                from .source_nodes import share_existing
                share_existing(w,existing);adopting=True
            tid=group=None
        else:
            if scope not in ("target","policy"):raise ValueError("来源作用范围无效")
            if existing.get("owned") and (existing.get("template")!=tid or existing.get("group")!=group or existing.get("scope","target")!=scope):raise ValueError("已有托管节点时请新建绑定或保持原组")
            tmpl=templates[tid]
            if group not in [g["name"] for g in tmpl["base"]["proxy-groups"]]:raise ValueError("分组不存在")
            if scope=="policy" and any(group not in {g["name"] for g in v["base"]["proxy-groups"]} for v in templates.values() if v["policy"]==tmpl["policy"]):raise ValueError("部分客户端适配没有此策略组")
        udp=p.get("udp",existing.get("udp","inherit"))
        if udp not in ("inherit","on","off"):raise ValueError("UDP 选项无效")
        pattern=p.get("filter",existing.get("filter",""))
        if not isinstance(pattern,str) or len(pattern)>2048:raise ValueError("节点名筛选过长")
        from .source_nodes import accepts
        accepts({**existing,"filter":pattern})
        url=p.get("url") or existing.get("url","")
        if not url.startswith("https://"):raise ValueError("需要 HTTPS 订阅地址")
        schedule=adopting or sid not in w["sources"] or url!=existing.get("url") or scope!=existing.get("scope","target") or udp!=existing.get("udp","inherit") or pattern!=existing.get("filter","")
        maint=p.get("maintenance") or existing.get("maintenance") or ("studio" if p.get("managed",True) else "manual")
        if maint not in ("studio","manual","external"):raise ValueError("维护方式无效")
        existing.update(name=label(p["name"]),scope=scope,url=url,template=tid,group=group,udp=udp,filter=pattern,
                        maintenance=maint,managed=maint=="studio",
                        interval=max(300,min(604800,int(p.get("interval",21600)))))
        w["sources"][sid]=existing
        if schedule:c.execute("INSERT OR REPLACE INTO source_refresh_queue VALUES(?,?)",(sid,secrets.token_hex(12)))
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
        existing.update(managed=bool(p.get("managed")) and bool(url or existing.get("url")),interval=86400,
                        maintenance=p.get("maintenance") or ("studio" if p.get("managed") and (url or existing.get("url")) else existing.get("maintenance") or "manual"))
        if url:existing["url"]=url;existing["kind"]="remote"
        if t:
            import hashlib
            path="./rules/"+hashlib.sha256(name.encode()).hexdigest()[:16]+"."+fmt
            t["base"].setdefault("rule-providers",{}).setdefault(name,dict(type="http",behavior=beh,format=fmt,url="studio:"+existing["blob"],path=path,interval=86400))
    elif op=="rule_order":
        order=p["order"]
        if not isinstance(order,list) or set(order)-rules.keys(): raise ValueError("规则标识无效")
        t["order"]=order; cc.compile_template(w,t)
    elif op=="rule_dedupe":
        from .rule_equiv import verify
        removed=verify(w,p["template"],p.get("remove"))
        t["order"]=[rid for rid in t["order"] if rid not in removed]
        cc.compile_template(w,t)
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
                tmp["base"].setdefault("proxies",[]).append(copy.deepcopy(n))
            place_members(w,g,[label(n["name"]) for n in nodes])
            from .intent import sync_groups
            sync_groups(w)
            cc.compile_template(w,tmp)
    elif op in ("node_add","node_batch"):
        members=next((g for g in t["base"]["proxy-groups"] if g["name"]==p["group"]),None)
        if not members: raise ValueError("目标策略组不存在")
        nodes=p["nodes"] if op=="node_batch" else [p["node"]]
        if not isinstance(nodes,list) or not nodes or len(nodes)>3000:raise ValueError("节点数量无效")
        added=[]
        for n in nodes:
            if not isinstance(n,dict) or not n.get("server") or not n.get("type") or not 1<=int(n.get("port",0))<=65535: raise ValueError("节点缺少协议、地址或有效端口")
            name=label(n["name"])
            t["base"].setdefault("proxies",[]).append(n); added.append(name)
        place_members(w,members,added)
        from .intent import sync_groups
        sync_groups(w)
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
        existing=devices.get(did,{})
        tid=p["template"]
        if tid not in templates: raise ValueError("请选择有效的平台模板")
        t=templates[tid]
        from .device import format_of,engines_for
        profile=p.get("profile") or existing.get("profile") or next((k for k,v in w.get("profiles",{}).items() if tid in v["adapters"].values()),None)
        pf=w.get("profiles",{}).get(profile)
        engine=p.get("engine") or existing.get("engine") or t["engine"]
        if engine not in engines_for(t["platform"],pf):
            raise ValueError("此平台不能使用该客户端，请选择列表中的格式")
        network=p.get("network") or existing.get("network") or "default"
        if network not in w["networks"]:raise ValueError("线路方案不存在")
        from .device_types import name as type_name
        scope=existing.get("scope") or p.get("scope") or "independent"
        if scope not in ("type","independent"):raise ValueError("未知的设备用途")
        if scope=="type" and any(k!=did and d.get("scope")=="type" and
                templates[d["template"]]["platform"]==t["platform"] and d.get("engine")==engine for k,d in devices.items()):
            raise ValueError("已有这一平台和引擎的配置，请使用设备列表中的地址；需要单独设置时请填写设备别名")
        if did not in devices:
            s.new_token(c,did)
        elif existing.get("engine") and format_of(existing["engine"])!=format_of(engine):
            # A stable address must never silently switch syntax. The old URL is retired.
            if not p.get("reissue"):
                raise ValueError("从 "+existing["engine"]+" 换到 "+engine+" 会改变配置语法。确认后将为这台设备更换令牌并重新导入，原地址立即失效。")
            s.new_token(c,did)
            c.execute("INSERT INTO device_receipts(device,at,kind,client,detail) VALUES(?,?,?,?,?)",
                      (did,int(__import__("time").time()),"reissue",engine,"换格式，旧地址已撤销"))
        overrides=p.get("overrides",existing.get("overrides")) or {}
        if p.get("clear_overrides"):overrides={}
        from .device import valid_overrides
        overrides=valid_overrides(w,overrides)
        app=str(p.get("app") or existing.get("app") or "")[:40]
        if app and not __import__("re").fullmatch(r"[a-z0-9_-]{1,40}",app):raise ValueError("客户端标识无效")
        devices[did]=dict(name=type_name(t["platform"],engine) if scope=="type" else label(p["name"]),scope=scope,enabled=bool(p.get("enabled",True)),template=tid,profile=profile,
                          engine=engine,app=app,network=network,format=format_of(engine),overrides=overrides,
                          bound_at=existing.get("bound_at") or int(__import__("time").time()))
    elif op=="device_preference":
        did=p["id"]
        if did not in devices:raise ValueError("设备不存在")
        from .device import valid_overrides
        current=devices[did].get("overrides") or {}
        if p.get("clear"):
            current={}
        else:
            network=p.get("network") or devices[did].get("network","default")
            plan=dict(current.get(network,{}))
            if "group" in p:
                group=p["group"]
                groups={g["name"] for t in templates.values() for g in t["base"].get("proxy-groups",[])}
                if group not in groups:raise ValueError("策略组不存在")
                entry=dict(plan.get("groups",{}))
                prefer=p.get("prefer") or []
                if p.get("type")==None and not prefer:entry.pop(group,None)
                else:entry[group]={"type":p.get("type") or "","prefer":prefer}
                plan["groups"]=entry
            if "prefer" in p and "group" not in p:raise ValueError("请选择要调整的策略组")
            current[network]=plan
        devices[did]["overrides"]=valid_overrides(w,current)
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
        sid=p["id"]
        if src.get("scope")=="pool":
            # A detached provider becomes a real manual source, including for future platforms.
            from . import dialects
            linked={}
            for tid,tpl in templates.items():
                owned=set(src.get("owned_templates",{}).get(tid,src.get("owned",[])))
                for node in tpl["base"].get("proxies",[]):
                    if node["name"] not in owned:continue
                    meta=tpl["identity"]["node"][node["name"]]
                    mid=linked.setdefault(node["name"],uid("m"))
                    w.setdefault("manual_pool",{}).setdefault(mid,{"node":dialects.normalize(copy.deepcopy(node),"mihomo"),"disabled":bool(meta.get("disabled"))})
                    meta.update(manual_id=mid,pool=True)
        del w["sources"][sid]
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
    from .pool import sync_groups,hydrate
    for new_id in templates.keys()-previous["templates"].keys():hydrate(w,new_id)
    sync_groups(w)
    inventory.reconcile(w,previous)
    if op=="policy_nodes":
        shared={}
        for tmp in templates.values():
            if tmp["policy"]!=p["policy"]:continue
            for n in p["variants"][tmp["engine"]]:
                shared.setdefault(n["name"],uid("m"))
                tmp["identity"]["node"][n["name"]]["manual_id"]=shared[n["name"]]
    c.execute("UPDATE draft SET revision=?,body=? WHERE id=1",(old+1,s.encode_workspace(w)))
    s.event(c,actor,op)
    return old+1
