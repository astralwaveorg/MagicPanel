"""Build a clean configuration from the operator's inputs, without importing their old graph."""
import argparse
import copy
import json
import re
from . import compiler, dialects, intent, inventory, node_health, platforms, pool, routing, store

REGIONS={
    "香港节点":"(?i)🇭🇰|香港|Hong[ -]?Kong|(?:^|[^A-Za-z])HK(?:$|[^A-Za-z])",
    "日本节点":"(?i)🇯🇵|日本|东京|大阪|Japan|Tokyo|(?:^|[^A-Za-z])JP(?:$|[^A-Za-z])",
    "美国节点":"(?i)🇺🇸|美国|美國|洛杉矶|西雅图|United States|(?:^|[^A-Za-z])US(?:A|$|[^A-Za-z])",
    "新加坡节点":"(?i)🇸🇬|新加坡|Singapore|(?:^|[^A-Za-z])SG(?:$|[^A-Za-z])",
    "台湾节点":"(?i)🇹🇼|台湾|台灣|Taiwan|(?:^|[^A-Za-z])TW(?:$|[^A-Za-z])",
    "韩国节点":"(?i)🇰🇷|韩国|韓國|Korea|(?:^|[^A-Za-z])KR(?:$|[^A-Za-z])",
}
HOME="家庭网络";FIXED="固定出口";DEFAULT="默认出口";ALL="公共节点"
def destination(old):
    if old in compiler.BUILTINS:return old
    if "直连" in old:return "DIRECT"
    if "路由回家" in old:return HOME
    if "固定" in old:return FIXED
    if any(s in old for s in ("故障转移","自动选择","非标端口","默认出口")):return DEFAULT
    # Give independent services independent selectors. Discard decorative characters.
    name=re.sub(r"^[^\w\u4e00-\u9fff]+","",old).strip()
    return name if name and name not in compiler.BUILTINS|{ALL,*REGIONS} else DEFAULT

def clean(old,private):
    src_templates=sorted(old["templates"].items(),key=lambda it:(it[1]["platform"]!="windows",it[1]["engine"]!="mihomo",it[0]))
    _,primary=src_templates[0]
    w=platforms.fresh(dict(workspace_generation=3,resources=copy.deepcopy(old["resources"]),
                           rules={"r-final":"MATCH,"+DEFAULT},sources={},manual_pool={},devices={}))
    routing.ensure(w);intent.ensure(w).update(asked=True,mode="proxy")
    # Membership and routing come from the new defaults. Only rule conditions, fixed resource
    # bodies and explicitly dedicated routes are inputs from the previous installation.
    providers=primary["base"].get("rule-providers",{});rules=[];used=set();targets=set();seen=set()
    for rid in inventory.active_rules(primary["order"],old):
        line=primary.get("resolved_rules",{}).get(rid,old["rules"][rid])
        if line.startswith(("FINAL,","MATCH,")):continue
        dest=destination(compiler.rule_target(line));line=inventory.target(line,compiler.rule_target(line),dest)
        if line in seen:continue
        seen.add(line);targets.add(dest)
        if line.startswith("RULE-SET,"):used.add(line.split(",")[1])
        key="r-"+store.digest(line.encode())[:20];w["rules"][key]=line;rules.append(key)
    rules.append("r-final");w["policies"]["default"]["order"]=rules[:]
    # If two different leaves have the same label, retain their separate providers.
    rawmaps={sid:{label:raw for raw,label in row.get("raw_names",{}).items()} for sid,row in old["sources"].items()}
    found={sid:{} for sid in rawmaps};manual={};special={HOME:set(),FIXED:set()};dedicated=set()
    for tid,t in src_templates:
        owned=inventory.owners(old,tid);groups={g["name"]:g.get("proxies",[]) for g in t["base"].get("proxy-groups",[])}
        physical={n["name"] for n in t["base"].get("proxies",[])}
        def leaves(name,path):
            if name in physical:return {name}
            if name in path:return set()
            return set().union(*(leaves(v,path|{name}) for v in groups.get(name,[]))) if name in groups else set()
        for g in groups:
            d=destination(g)
            if d in special:special[d].update(leaves(g,set())-set(owned))
        for n in t["base"].get("proxies",[]):
            label=n["name"];item=dialects.normalize(copy.deepcopy(n),"mihomo");sid=owned.get(label,(None,))[0]
            if sid is not None:
                raw=rawmaps[sid].get(label)
                if not raw:raise ValueError("来源缺少上游名称，无法从现有快照重建")
                found[sid].setdefault(raw,{**item,"name":raw})
            elif label not in manual:
                manual[label]=(item,bool(t.get("identity",{}).get("node",{}).get(label,{}).get("disabled")))
            if node_health.dedicated(n,private):dedicated.add(label)
    w["dedicated_nodes"]=sorted(dedicated|special[HOME])
    for name,(n,disabled) in manual.items():
        mid="m-"+store.digest((name+node_health.key(n)).encode())[:24]
        w["manual_pool"][mid]={"node":n,"disabled":disabled}
    reserved=set(manual)|set(REGIONS)|targets|{ALL,DEFAULT,HOME,FIXED}
    for sid in sorted(old["sources"]):
        src=old["sources"][sid];records=found[sid];row=w["sources"][sid]={k:copy.deepcopy(src[k]) for k in ("name","url","ua","headers","interval","filter","udp","ignored") if k in src}
        row.update(scope="pool",managed=True,maintenance="studio",owned_templates={},snapshot_nodes=list(records.values()),snapshot_count=len(records))
        row["raw_names"]=pool.output_names(w,sid,records,reserved);row["owned"]=list(row["raw_names"].values())
    for tid in w["templates"]:pool.hydrate(w,tid)
    catalog={n["name"] for t in w["templates"].values() for n in t["base"]["proxies"]}-set(w["dedicated_nodes"])
    specs={ALL:{"pattern":"","source":""},**{k:{"pattern":v,"source":""} for k,v in REGIONS.items() if any(pool.matcher(v).search(n) for n in catalog)}}
    for name in (HOME,FIXED):
        if name in targets:
            # Exact manual endpoints only; never fail over to an unrelated public relay.
            specs[name]={"pattern":"^(?:"+("|".join(re.escape(v) for v in sorted(special[name])) or "a^")+")$","source":"manual","dedicated":True}
    w["pool_groups"]={"default":{k:dict(name=k,type="select" if k in special else "url-test",**v) for k,v in specs.items()}}
    for tid,t in w["templates"].items():
        t["node_groups"]=copy.deepcopy(specs);base=t["base"];groups=[]
        for name,spec in specs.items():
            g={"name":name,"type":w["pool_groups"]["default"][name]["type"],"proxies":pool.members(w,tid,spec)}
            if g["type"]=="url-test":g.update(interval=600,url="https://www.gstatic.com/generate_204")
            groups.append(g)
        options=[ALL]+[k for k in REGIONS if k in specs]
        business=sorted(targets-set(specs)-compiler.BUILTINS-{DEFAULT})
        t["policy_groups"]=[DEFAULT,*business]
        base["proxy-groups"]=[{"name":DEFAULT,"type":"select","proxies":[*options,"DIRECT"]},*({"name":n,"type":"select","proxies":[DEFAULT,*options]} for n in business),*groups]
        base["rule-providers"]={k:copy.deepcopy(providers[k]) for k in sorted(used)}
        t["order"]=rules[:]
    return inventory.reconcile(w)

def run(c,expected):
    rev,old=store.workspace(c)
    if old.get("workspace_generation")==3:return {"already":True,"revision":rev}
    if rev!=expected:raise ValueError("草稿修订已改变，请重新预演")
    w=clean(old,node_health.private_routes(c))
    c.execute("UPDATE draft SET revision=?,body=? WHERE id=1",(rev+1,store.encode_workspace(w)))
    # This one approved replacement is independent of the old catalog: previous releases
    # remain recoverable. Subsequent normal publishes retain their existing safety checks.
    c.execute("DELETE FROM live WHERE id=1")
    rid=compiler.publish(c,"workspace-rebuild",rev+1,force=True)
    cat=json.loads(store.unseal(c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()[0]))
    usable=0
    for nets in cat["targets"].values():
        for entry in nets.values():
            usable+=int(intent.readiness(entry,w["intent"])["claimable"])
            if entry.get("error") or entry.get("retained_from") or not entry.get("config"):raise ValueError(entry.get("error") or "客户端产物未完整重建")
    return dict(release=rid,revision=rev+1,sources=len(w["sources"]),provider_nodes=sum(r["snapshot_count"] for r in w["sources"].values()),manual=len(w["manual_pool"]),node_groups=len(w["pool_groups"]["default"]),policy_groups=len(next(iter(w["templates"].values()))["policy_groups"]),rules=len(w["rules"]),outputs=sum(map(len,cat["targets"].values())),claimable=usable)

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--revision",required=True,type=int);a.add_argument("--apply",action="store_true");args=a.parse_args()
    with store.tx(True) as c:
        c.execute("SAVEPOINT preview")
        result=run(c,args.revision)
        if not args.apply:c.execute("ROLLBACK TO preview")
    print(json.dumps({"applied":args.apply,**result},ensure_ascii=False))
