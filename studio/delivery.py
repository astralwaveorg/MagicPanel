"""Supplement released templates with client outputs, independently of the mutable draft."""
import copy,json,os
from . import compiler as cc,store as s,apple

def portable(c,entry,engine,router=False):
    cfg=cc.load(s.read_blob(c,entry["config"]))
    cfg={k:v for k,v in cfg.items() if k in ("proxies","proxy-groups","rules","rule-providers","proxy-providers","mode","log-level")}
    if not router:cfg["allow-lan"]=False
    if engine=="mihomo":
        from .dialects import normalize
        if "proxies" in cfg:cfg["proxies"]=[normalize(n,engine) for n in cfg["proxies"]]
        for n in cfg.get("proxies",[]):
            for key in ("benchmark-url","benchmark-timeout","benchmark-disabled"):n.pop(key,None)
        for g in cfg.get("proxy-groups",[]):
            if g["type"] in ("fallback","url-test","load-balance"):g.setdefault("url","https://www.gstatic.com/generate_204")
        from .corecheck import verify
        verify(c,cfg,cc.dump(cfg))
    return {**entry,"yaml_revision":2,"config":s.put_blob(c,cc.dump(cfg).encode())}

def prepare(c,rid,cat,removed=None):
    profiles=copy.deepcopy(cat["profiles"]);targets={};cache={}
    prior=c.execute("SELECT a.release,a.body FROM client_catalogs a JOIN live l ON l.release=a.release").fetchone() if os.getenv("STUDIO_NATIVE_LAST_GOOD")=="1" else None
    previous=json.loads(s.unseal(prior[1])) if prior else {}
    verified=set()
    def retained(pid,eng,net,base_tid):
        prof=previous.get("deliveryProfiles",{}).get(pid,{})
        old_tid=prof.get("adapters",{}).get(eng)
        entry=previous.get("targets",{}).get(old_tid,{}).get(net,{})
        if entry.get("format")!="conf" or entry.get("error") or not entry.get("nodes"):return None
        for blob in [entry["config"],*entry["resources"]]:
            if blob not in verified:s.read_blob(c,blob);verified.add(blob)
        content_release=entry.get("retained_from",prior[0])
        retired={v for mark in (removed or {}).get(base_tid,[]) if content_release<=mark["through"] for v in mark["names"]}
        if retired:
            text=s.read_blob(c,entry["config"]).decode()
            _,sep,rest=text.partition("\n[Proxy]\n")
            if not sep or retired.intersection(line.partition(" = ")[0] for line in rest.split("\n[",1)[0].splitlines()):
                raise ValueError("旧版客户端配置仍含已删除来源的节点，请先完成客户端适配再发布")
        return {**entry,"retained_from":content_release}

    from .dialects import normalize
    from .corecheck import verify
    # Older releases may contain mixed source dialects even within one template.
    for p in profiles.values():
        for engine,tid in p["adapters"].items():
            if tid in targets:continue
            targets[tid]={}
            for net,entry in cat["targets"][tid].items():
                k=(entry["config"],engine,"base")
                if k not in cache:
                    cfg=cc.load(s.read_blob(c,entry["config"]))
                    if cfg.get("proxy-providers"):raise ValueError("请将节点来源展开为已校验的节点后发布")
                    if "proxies" in cfg:cfg["proxies"]=[normalize(n,engine) for n in cfg["proxies"]]
                    text=cc.dump(cfg)
                    if engine=="mihomo":verify(c,cfg,text)
                    cache[k]={**entry,"engine":engine,"yaml_revision":2,"config":s.put_blob(c,text.encode())}
                targets[tid][net]=cache[k]
    for pid,p in list(profiles.items()):
        if p["platform"] not in ("macos","ios","tvos"):continue
        tid=p["adapters"].get("stash") or p["adapters"].get("mihomo")
        if not tid:continue
        engines=[]
        if p["platform"] in ("ios","tvos") and "mihomo" not in p["adapters"]:engines+=["mihomo"]
        if p["platform"] in ("ios","macos"):engines+=["surge","surge5"]
        if p["platform"]=="ios":engines+=["shadowrocket"]
        for eng in engines:
            aid="client:"+pid+":"+eng;p["adapters"][eng]=aid;targets[aid]={}
            for net,ent in targets[tid].items():
                extra=tuple(p.get("native_rules",{}).get(eng,[]))
                mapping=p.get("node_adapters",{}).get(eng,{})
                from .native_scope import apply
                k=(ent["config"],eng,extra,p["platform"],tuple(sorted(mapping.items())))
                if k not in cache:
                    try:
                        if eng=="mihomo":cache[k]=portable(c,ent,eng)
                        else:
                            cfg=cc.load(s.read_blob(c,ent["config"]))
                            scoped=mapping
                            if ent.get("qualified"):
                                from .node_health import project
                                from .native_scope import issues
                                present={n["name"] for n in cfg.get("proxies",[])}
                                scoped={x:y for x,y in mapping.items() if x in present and y in present}
                                cfg=apply(cfg,scoped)
                                missing={x["name"] for x in issues(cfg,eng)["unavailable"]} | {x for x,y in mapping.items() if x in present and y not in present}
                                empty=project(cfg,missing)
                                if present and not cfg.get("proxies"):raise ValueError("没有可交付给此客户端的合格节点")
                                result=apple.build(c,cfg,eng,extra,p["platform"])
                                result.update(qualified=True,excluded=ent.get("excluded",0)+len(missing),
                                              incompatible=len(missing),empty=ent.get("empty",0)+empty)
                                cache[k]=result
                            else:cache[k]=apple.build(c,apply(cfg,scoped),eng,extra,p["platform"])
                    except (ValueError,KeyError,TypeError) as e:
                        old=retained(pid,eng,net,tid) if isinstance(e,apple.UnrepresentableNode) and not ent.get("qualified") else None
                        if old:
                            targets[aid][net]=old
                            continue
                        reason=str(e) if isinstance(e,ValueError) else "模板字段不完整"
                        raise ValueError(f"{p['name']} / {eng} / {net}：{reason}") from None
                targets[aid][net]=cache[k]
    win=profiles.get("platform-windows")
    if win and "mihomo" in win["adapters"]:
        for platform,label in (("linux","Linux"),("openwrt","OpenWrt")):
            pid="platform-"+platform;aid="client:"+platform+":mihomo"
            if pid in profiles:continue
            profiles[pid]={"platform":platform,"name":label,"adapters":{"mihomo":aid},"policy":win["policy"]}
            targets[aid]={}
            for net,ent in targets[win["adapters"]["mihomo"]].items():
                k=(ent["config"],platform)
                if k not in cache:cache[k]=portable(c,ent,"mihomo",router=platform=="openwrt")
                targets[aid][net]=cache[k]
    c.execute("INSERT OR REPLACE INTO client_catalogs VALUES(?,?)",(rid,s.seal(s.encode({"deliveryProfiles":profiles,"targets":targets}))))
def upgrade(c):
    for row in c.execute("SELECT release,body FROM catalogs WHERE release NOT IN (SELECT release FROM client_catalogs)").fetchall():
        prepare(c,row[0],json.loads(s.unseal(row[1])))

def protect_existing_outputs(c,previous,current):
    """An update cannot turn a working subscription into a permanent error response."""
    def catalog(rid):
        row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()
        return json.loads(s.unseal(row[0])) if row else {}
    before,after=catalog(previous),catalog(current)
    for pid,p in before.get("deliveryProfiles",{}).items():
        for engine,tid in p["adapters"].items():
            next_tid=after.get("deliveryProfiles",{}).get(pid,{}).get("adapters",{}).get(engine)
            outputs=after.get("targets",{}).get(next_tid,{})
            for net,old in before.get("targets",{}).get(tid,{}).items():
                new=outputs.get(net)
                if not old.get("error") and (new is None or new.get("error")):
                    raise ValueError(f"{p['name']} / {engine} / {net}：已使用的配置不再可用，保留原发布")
