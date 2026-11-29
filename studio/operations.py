"""Readiness and isolated build checks. Reports contain no source addresses or credentials."""
import json
import time
from . import compiler as cc, store as s, inventory, access


def status(c,user):
    rev=c.execute("SELECT revision FROM draft").fetchone()[0]
    live=c.execute("SELECT r.id,r.revision,r.at FROM releases r JOIN live l ON l.release=r.id").fetchone()
    automation=dict(c.execute("SELECT enabled,error,failed_revision FROM automation").fetchone())
    events=[dict(r) for r in c.execute("SELECT at,actor,action FROM events ORDER BY id DESC LIMIT 40")]
    sources=[dict(r) for r in c.execute("SELECT kind,at,error FROM checks ORDER BY at DESC LIMIT 100")]
    raw=c.execute("SELECT body FROM client_catalogs WHERE release=?",(live[0],)).fetchone()
    cat=json.loads(s.unseal(raw[0])) if raw else {}
    outputs=[]
    for p in cat.get("deliveryProfiles",{}).values():
        for eng,tid in p["adapters"].items():
            for net,e in cat["targets"][tid].items():
                outputs.append(dict(platform=p["name"],engine=eng,network=net,retained_from=e.get("retained_from"),
                                    content_release=e.get("retained_from") or live[0],optional=bool(e.get("optional")),
                                    excluded=e.get("excluded",0),empty=e.get("empty",0),skipped=e.get("desktop_rules_skipped",0),error=e.get("error",""),
                                    nodes=e.get("nodes",0),egress=(e.get("egress") or {}).get("first","")))
    backups=sorted((s.ROOT/"backups").glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"))
    warnings=[]
    if any(v["retained_from"] for v in outputs):warnings.append("部分客户端沿用上次发布的配置，详情见下方")
    if automation["error"]:warnings.append("自动发布未通过校验")
    if any(v["error"] for v in sources):warnings.append("有来源刷新失败，正在使用上次快照")
    if any(v["empty"] for v in outputs):warnings.append("部分策略组没有可交付的节点，已设为拒绝连接")
    if any(v["error"] for v in outputs):warnings.append("部分客户端配置构建失败")
    last_backup=backups[-1].stat().st_mtime if backups else None
    if not last_backup or time.time()-last_backup>172800:warnings.append("最近 48 小时没有日备份")
    return dict(revision=rev,release=live[0],published=live[2],deployed_revision=live[1],events=events,checks=sources,outputs=outputs,
                automation=automation,backup=last_backup,warnings=warnings,history=[dict(x) for x in c.execute("SELECT revision,at FROM draft_history ORDER BY revision DESC")],
                accounts=[dict(r) for r in c.execute("SELECT users.name,coalesce(account_roles.role,'reader') AS role FROM users LEFT JOIN account_roles ON users.name=account_roles.name ORDER BY users.name")] if access.role(c,user)=="admin" else [])


def candidate(c,revision):
    rev=c.execute("SELECT revision FROM draft").fetchone()[0]
    if rev!=revision:raise ValueError("草稿已变化，请重新加载")
    c.execute("SAVEPOINT inspection")
    try:
        rid=cc.publish(c,"候选检查",rev,force=True)
        row=c.execute("SELECT body FROM client_catalogs WHERE release=?",(rid,)).fetchone()
        cat=json.loads(s.unseal(row[0])) if row else {"targets":{}}
        count=sum(len(v) for v in cat["targets"].values())
        return {"ready":True,"outputs":count,"revision":rev}
    finally:
        c.execute("ROLLBACK TO inspection");c.execute("RELEASE inspection")
