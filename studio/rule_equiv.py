"""Prove that removing a rule cannot change first-match routing before offering to apply it.

Two rules may share the same base text and still route differently: one may be disabled,
a carrier plan may move one of them or change its destination, and a template may resolve a
node alias. Duplicate detection therefore compares the *effective* line of every network
the template serves, and only a rule that is shadowed by an identical earlier enabled line
in all of them is removable.
"""
from .routing import effective
from .inventory import active_rules


def _lines(w, cfg):
    merged=cfg.get("resolved_rules",{})
    return {rid:merged.get(rid,w["rules"][rid]) for rid in cfg["order"]}


def raw_duplicates(w, tid):
    """Read-only: the same base line appears twice in one template."""
    t=w["templates"][tid];seen={};out=[]
    for rid in t["order"]:
        line=w["rules"][rid]
        if line in seen:
            out.append({"id":rid,"earlier":seen[line],"line":line})
        else:
            seen[line]=rid
    return out


def networks_of(w, tid):
    t=w["templates"][tid]
    from .routing import overlay
    plans={net:effective(w,t,net) for net in w["networks"]}
    for did,dev in w.get("devices",{}).items():
        if dev.get("template")!=tid:continue
        for net,override in dev.get("overrides",{}).items():
            if net in w["networks"]:plans["配置 "+did+" / "+net]=overlay(w,plans[net],override)
    return plans


def report(w, tid):
    """Explain every duplicate and say whether the later copy is provably removable."""
    t=w["templates"][tid];nets=networks_of(w,tid)
    rows=[]
    for item in raw_duplicates(w,tid):
        nets_ok=True;detail=[]
        if t["order"].count(item["id"])>1:
            nets_ok=False;detail.append("多处引用同一条目标识，不能按标识清理单个位置")
        for net,cfg in nets.items():
            lines=_lines(w,cfg);active=active_rules(cfg["order"],w)
            if item["id"] not in active:
                detail.append(net+":规则已停用" if w.get("rule_state",{}).get(item["id"],{}).get("disabled") else net+":被线路省略")
                nets_ok=False;continue
            if item["earlier"] not in active:
                detail.append(net+":前一条已停用或被省略")
                nets_ok=False;continue
            i_later=active.index(item["id"]);i_earlier=active.index(item["earlier"])
            if i_earlier>i_later:
                detail.append(net+":线路把后一条提前了")
                nets_ok=False;continue
            if lines[item["id"]]!=lines[item["earlier"]]:
                detail.append(net+":线路覆盖后去向不同（"+lines[item["earlier"]]+" ≠ "+lines[item["id"]]+"）")
                nets_ok=False
        rows.append({**item,"removable":nets_ok,"detail":detail})
    return rows


def removable(w, tid):
    return [row["id"] for row in report(w,tid) if row["removable"]]


def verify(w, tid, remove):
    """Server-side gate for an accepted proposal. Raises when any removal is not provable."""
    if tid not in w["templates"]:raise ValueError("请选择有效模板")
    remove=set(remove or [])
    if not remove:raise ValueError("没有可删除的重复规则")
    order=set(w["templates"][tid]["order"])
    unknown=remove-order
    if unknown:raise ValueError("要删除的规则已不在此模板中，请重新检查")
    known={row["id"]:row for row in report(w,tid)}
    for rid in sorted(remove):
        row=known.get(rid)
        if not row:
            raise ValueError("规则 "+rid[:8]+" 在基础文本中没有重复项，草稿未改变")
        if not row["removable"]:
            raise ValueError("无法证明删除「"+row["line"][:60]+"」在所有线路上等价（"+ "；".join(row["detail"])+"），草稿未改变")
    return remove
