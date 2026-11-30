"""One managed configuration per imported platform/engine, with compatible old feed tokens."""
import collections
import json
import re

PLATFORMS = {"ios":"iOS","macos":"macOS","tvos":"tvOS","windows":"Windows","android":"Android","linux":"Linux","openwrt":"OpenWrt"}
ENGINES = {"mihomo":"Mihomo","stash":"Stash","surge":"Surge","surge5":"Surge5","shadowrocket":"Shadowrocket"}


def name(platform,engine):
    return PLATFORMS.get(platform,platform)+"-"+ENGINES.get(engine,engine)


def initialize(c):
    from . import store as s
    c.execute("CREATE TABLE IF NOT EXISTS device_type_members(member TEXT PRIMARY KEY, owner TEXT NOT NULL)")
    if c.execute("SELECT 1 FROM schema_steps WHERE version=3").fetchone():return
    row=c.execute("SELECT body FROM draft").fetchone()
    if not row:return
    w=json.loads(s.unseal(row[0]))
    if w.get("origin_build") and not w.get("profiles"):return  # importer has not assigned platforms yet
    live=c.execute("SELECT manifest FROM releases JOIN live ON releases.id=live.release").fetchone()
    manifest=json.loads(s.unseal(live[0])) if live else {}
    groups=collections.defaultdict(list)
    for did,d in w["devices"].items():
        # Only numbered endpoints from the legacy importer. User-created endpoints stay independent.
        if w.get("origin_build") and re.fullmatch(r"d[0-9]+",did) and not d.get("bound_at"):
            t=w["templates"][d["template"]]
            groups[t["platform"],d.get("engine") or t["engine"]].append((did,d))
    for members in groups.values():
        # Never silently fold conflicting templates, exceptions, status or published bytes.
        if len({s.encode({k:v for k,v in d.items() if k!="name"}) for _,d in members})!=1:continue
        if len(members)>1 and (any(not manifest.get(k) for k,_ in members)
                or len({s.encode(manifest[k]) for k,_ in members})!=1):continue
        members.sort(key=lambda pair:int(pair[0][1:]))
        owner=members[0][0]
        # Independent feedback consent or earlier observations should not be mixed automatically.
        if len(members)>1 and any(c.execute("SELECT 1 FROM feedback_settings WHERE device=? UNION ALL SELECT 1 FROM feedback_imports WHERE device=?",(k,k)).fetchone() for k,_ in members):continue
        for k,_ in members:
            c.execute("INSERT INTO device_type_members VALUES(?,?)",(k,owner))
            if k==owner:continue
            c.execute("UPDATE device_receipts SET device=? WHERE device=?",(owner,k))
            states=[dict(r) for r in c.execute("SELECT * FROM device_state WHERE device IN (?,?)",(owner,k))]
            if states:
                dl=max(states,key=lambda r:r["last_download"] or 0)
                cf=max(states,key=lambda r:r["last_confirm"] or 0)
                c.execute("INSERT OR REPLACE INTO device_state VALUES(?,?,?,?,?,?,?)",(owner,dl["last_download"],dl["download_release"],
                    sum(r["download_count"] for r in states),cf["last_confirm"],cf["confirm_release"],max((r["last_report"] or 0 for r in states)) or None))
                c.execute("DELETE FROM device_state WHERE device=?",(k,))
    c.execute("INSERT INTO schema_steps VALUES(3)")


def project(c,w):
    devices=w["devices"]
    for member,owner in c.execute("SELECT member,owner FROM device_type_members"):
        if member!=owner:
            devices.pop(member,None)
        elif owner in devices:
            d=devices[owner];t=w["templates"][d["template"]]
            d.update(scope="type",name=name(t["platform"],d.get("engine") or t["engine"]))
    return w
