"""Bind imported airport nodes to their source IDs using evidence from the same published build."""
import json
from . import store as s


def install(c,w,build,evidence):
    if not build or build!=w.get("origin_build"):raise ValueError("来源归属与当前基线不是同一构建")
    sources=evidence["sources"]
    if set(sources)!=set(w["sources"]):raise ValueError("来源已变化，请重新核对基线")
    names=set();by_source={}
    for sid,src in sources.items():
        ordered=src["names"];labels=set(ordered.values())
        if len(labels)!=len(ordered) or labels & (names|set(evidence["independent"])):raise ValueError("节点归属不唯一")
        names.update(labels);by_source[sid]=dict(ordered)
    common=None;present=set()
    for t in w["templates"].values():
        base=t["base"];actual={n["name"] for n in base.get("proxies",[])}
        if actual-names-set(evidence["independent"]):raise ValueError("发布产物有未核实归属的节点")
        owned=names&actual;present|=owned
        groups={g["name"] for g in base["proxy-groups"] if owned and set(g.get("proxies",[]))==owned}
        common=groups if common is None else common & groups
    if not common or len(common)!=1:raise ValueError("无法唯一确定各模板已有的机场汇总组")
    tid=next(iter(sorted(w["templates"])))
    if len({t["policy"] for t in w["templates"].values()})!=1:raise ValueError("需分别核对不同方案的来源绑定")
    mapping={}
    for sid,src in sources.items():
        raw={k:v for k,v in by_source[sid].items() if v in present}
        mapping[sid]=dict(template=tid,scope="policy",group=next(iter(common)),raw_names=raw,owned=sorted(raw.values()),
                          ignored=sorted(set(src["ignored"])|{k for k,v in by_source[sid].items() if v not in present}),index_build=build)
    c.execute("INSERT OR REPLACE INTO source_indexes VALUES(?,?)",(build,s.seal(s.encode(mapping))))
    return mapping


def attach(c,w):
    build=w.get("origin_build")
    if not build:return
    record=c.execute("SELECT body FROM source_indexes WHERE build=?",(build,)).fetchone()
    if not record:return
    for sid,fields in json.loads(s.unseal(record[0])).items():
        row=w["sources"].get(sid)
        if row is not None and "owned" not in row and not row.get("template"):row.update(fields)


if __name__=="__main__":
    import sys
    doc=json.load(sys.stdin)
    with s.tx(True) as c:
        rev,w=s.workspace(c)
        if rev!=w.get("launch_revision"):raise SystemExit("有独立草稿，请核对后绑定")
        unbound=[sid for sid,v in w["sources"].items() if v.get("url") and not v.get("template")]
        out=install(c,w,doc["build"],doc["ownership"])
        c.executemany("UPDATE checks SET error=? WHERE kind='source' AND key=? AND error=?",[
            ("上次检查时尚未绑定模板。绑定已恢复，可点击「立即刷新」。",sid,"刷新未完成，沿用已有快照") for sid in unbound])
        print("已核实来源",len(out),"归属节点",sum(len(v["owned"]) for v in out.values()),"构建",doc["build"])
