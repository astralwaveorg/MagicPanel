"""Long-lived device records: one format per stable address, exceptions scoped to one device."""
import json
import time

CONF_ENGINES={"surge","surge5","shadowrocket"}
DELIVERY_EXTRA={"macos":["surge","surge5"],"ios":["mihomo","surge","surge5","shadowrocket"],"tvos":["mihomo"]}


def format_of(engine):
    return "conf" if engine in CONF_ENGINES else "yaml"


def engines_for(platform,profile=None):
    return set((profile or {}).get("adapters",{}))|set(DELIVERY_EXTRA.get(platform,[]))


def valid_overrides(w,overrides):
    """A device exception may only reference objects that already exist in this workspace."""
    if overrides in (None,{}):return {}
    if not isinstance(overrides,dict):raise ValueError("设备例外格式无效")
    if len(overrides)>len(w["networks"]):raise ValueError("设备例外包含未定义的线路")
    names={"DIRECT","REJECT"}|{g["name"] for t in w["templates"].values() for g in t["base"].get("proxy-groups",[])}
    names|={n["name"] for t in w["templates"].values() for n in t["base"].get("proxies",[])}
    out={}
    for net,plan in overrides.items():
        if net not in w["networks"]:raise ValueError("设备例外引用了不存在的线路")
        if not isinstance(plan,dict):raise ValueError("设备例外格式无效")
        groups={}
        for name,row in (plan.get("groups") or {}).items():
            if name not in names:raise ValueError("设备例外引用了不存在的策略组："+str(name)[:40])
            if not isinstance(row,dict):raise ValueError("设备例外格式无效")
            prefer=row.get("prefer") or []
            if not isinstance(prefer,list) or len(set(prefer))!=len(prefer) or set(prefer)-names:
                raise ValueError("设备例外的首选节点不存在")
            typ=row.get("type") or ""
            if typ not in ("","select","fallback","url-test"):raise ValueError("设备例外使用了不支持的选择方式")
            groups[name]={"type":typ,"prefer":list(prefer)}
        rules={};src=plan.get("rules") or {}
        for key in ("first","omit"):
            value=src.get(key) or []
            if not isinstance(value,list) or len(set(value))!=len(value) or set(value)-w["rules"].keys():
                raise ValueError("设备例外引用了不存在的规则")
            rules[key]=list(value)
        targets=src.get("targets") or {}
        if set(targets)-w["rules"].keys():raise ValueError("设备例外引用了不存在的规则")
        for rid,dest in targets.items():
            if not isinstance(dest,str) or not dest or len(dest)>160:raise ValueError("设备例外的去向无效")
        rules["targets"]=dict(targets)
        out[net]={"groups":groups,"rules":rules}
    return out


def lifecycle(c,devices,manifest,live):
    """Attribute evidence to the content version this device is actually served.

    A confirmation of an older release is not a confirmation of the current one, and a device
    whose format changed but has not been published is not "published" with the new syntax.
    """
    rows={r["device"]:dict(r) for r in c.execute("SELECT * FROM device_state")}
    reports={}
    if _has_feedback(c):
        for row in c.execute("SELECT device,content_release,count(*) AS samples,max(at) AS at FROM feedback_events GROUP BY device,content_release"):
            reports[(row["device"],row["content_release"])]=dict(row)
    out={}
    for did,d in devices.items():
        state=rows.get(did,{})
        entry=manifest.get(did) or {}
        content=(entry.get("retained_from") or live) if entry else None
        engine=entry.get("engine") or ""
        fmt=entry.get("format","yaml")
        matches=bool(entry) and fmt==(d.get("format") or format_of(d.get("engine",""))) and \
                (fmt!="conf" or not d.get("engine") or engine==d.get("engine"))
        report=reports.get((did,content))
        stage="draft"
        if matches:
            if state.get("confirm_release")==content:stage="confirmed"
            elif report:stage="observed"
            elif state.get("download_release")==content:stage="downloaded"
            else:stage="published"
        out[did]={"stage":stage,"format":d.get("format") or format_of(d.get("engine","")),
                  "engine":d.get("engine",""),"published_format":fmt if entry else "",
                  "content_release":content,"format_matches":matches,
                  "stale_confirmation":bool(state.get("confirm_release") and state.get("confirm_release")!=content),
                  "downloaded_at":state.get("last_download"),
                  "download_release":state.get("download_release"),"download_count":state.get("download_count",0),
                  "confirmed_at":state.get("last_confirm"),"confirm_release":state.get("confirm_release"),
                  "reported_at":report["at"] if report else state.get("last_report"),
                  "samples":report["samples"] if report else 0,
                  "desktop_skipped":d.get("desktop_skipped",0)}
    return out


def _has_feedback(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feedback_events'").fetchone())


def mark_download(c,did,release):
    now=int(time.time())
    c.execute("""INSERT INTO device_state(device,last_download,download_release,download_count) VALUES(?,?,?,1)
                 ON CONFLICT(device) DO UPDATE SET last_download=excluded.last_download,
                 download_release=excluded.download_release,download_count=device_state.download_count+1""",(did,now,release))


def receipt(c,did,kind,release=None,client="",version="",detail=""):
    now=int(time.time())
    c.execute("INSERT INTO device_receipts(device,at,kind,content_release,client,version,detail) VALUES(?,?,?,?,?,?,?)",
              (did,now,kind,release,client[:80],version[:80],detail[:400]))
    if kind=="confirm":
        c.execute("""INSERT INTO device_state(device,last_confirm,confirm_release) VALUES(?,?,?)
                     ON CONFLICT(device) DO UPDATE SET last_confirm=excluded.last_confirm,confirm_release=excluded.confirm_release""",
                  (did,now,release))
    return {"ok":True,"at":now}


def receipts(c,did,limit=20):
    return [dict(r) for r in c.execute("SELECT at,kind,content_release,client,version,detail FROM device_receipts WHERE device=? ORDER BY id DESC LIMIT ?",(did,limit))]
