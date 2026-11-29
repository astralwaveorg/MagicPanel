"""Optional device feedback: a documented local export, sanitized before it is stored.

Supported client observation: the JSON that a Mihomo-family client serves at its local
`/connections` endpoint (Clash RESTful API). The user exports that document from their own
machine and imports it here; nothing is fetched from the device by Studio. Only rule
identities and counts are kept. Hosts, IPs, URLs and node credentials are dropped on entry,
collection is off by default, and every import can be cleared.
"""
import hashlib
import json
import time

from . import compiler as cc, store as s

DDL="""
CREATE TABLE IF NOT EXISTS feedback_settings(device TEXT PRIMARY KEY,enabled INTEGER NOT NULL DEFAULT 0,
 retention_days INTEGER NOT NULL DEFAULT 30,updated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS feedback_imports(id INTEGER PRIMARY KEY,device TEXT NOT NULL,at INTEGER NOT NULL,
 digest TEXT UNIQUE NOT NULL,content_release INTEGER,client TEXT,version TEXT,accepted INTEGER NOT NULL DEFAULT 0,
 unknown INTEGER NOT NULL DEFAULT 0,ignored INTEGER NOT NULL DEFAULT 0,rejected TEXT NOT NULL DEFAULT '',
 attribution TEXT NOT NULL DEFAULT '',window_start INTEGER,window_end INTEGER);
CREATE TABLE IF NOT EXISTS feedback_events(id INTEGER PRIMARY KEY,import_id INTEGER NOT NULL,device TEXT NOT NULL,
 at INTEGER NOT NULL,content_release INTEGER,rule_key TEXT NOT NULL,hits INTEGER NOT NULL,source TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS feedback_events_device ON feedback_events(device,content_release);
CREATE TABLE IF NOT EXISTS feedback_seen(device TEXT NOT NULL,content_release INTEGER NOT NULL,
 conn_digest TEXT NOT NULL,imported INTEGER NOT NULL,PRIMARY KEY(device,content_release,conn_digest));
"""
MAX_BYTES=2_000_000
RETENTION_MAX=90
RULE_NAMES={"Domain":"DOMAIN","DomainSuffix":"DOMAIN-SUFFIX","DomainKeyword":"DOMAIN-KEYWORD",
            "DomainRegex":"DOMAIN-REGEX","GeoIP":"GEOIP","IPCIDR":"IP-CIDR","IPCIDR6":"IP-CIDR6",
            "SrcIPCIDR":"SRC-IP-CIDR","DstPort":"DST-PORT","SrcPort":"SRC-PORT","Process":"PROCESS-NAME",
            "ProcessPath":"PROCESS-PATH","RuleSet":"RULE-SET","Match":"MATCH","Network":"NETWORK",
            "Protocol":"PROTOCOL","UserAgent":"USER-AGENT","And":"AND","Or":"OR","Not":"NOT","SubRule":"SUB-RULE"}


def init():
    with s.tx(True) as c:c.executescript(DDL)


def settings(c,device):
    row=c.execute("SELECT enabled,retention_days,updated FROM feedback_settings WHERE device=?",(device,)).fetchone()
    return {"enabled":bool(row[0]) if row else False,"retention_days":row[1] if row else 30,"updated":row[2] if row else 0}


def configure(c,device,enabled=None,retention_days=None):
    current=settings(c,device)
    enabled=current["enabled"] if enabled is None else bool(enabled)
    days=current["retention_days"] if retention_days is None else int(retention_days)
    if not 1<=days<=RETENTION_MAX:raise ValueError("保存期限需在 1–"+str(RETENTION_MAX)+" 天之间")
    c.execute("INSERT INTO feedback_settings(device,enabled,retention_days,updated) VALUES(?,?,?,?) ON CONFLICT(device) DO UPDATE SET enabled=excluded.enabled,retention_days=excluded.retention_days,updated=excluded.updated",
              (device,int(enabled),days,int(time.time())))
    return settings(c,device)


def clear(c,device):
    c.execute("DELETE FROM feedback_events WHERE device=?",(device,))
    c.execute("DELETE FROM feedback_imports WHERE device=?",(device,))
    return {"ok":True}


def parse_mihomo(text):
    if not isinstance(text,str) or not text.strip():raise ValueError("反馈内容为空")
    if len(text.encode("utf-8"))>MAX_BYTES:raise ValueError("反馈内容超过 2 MB")
    try:doc=json.loads(text)
    except ValueError:raise ValueError("请粘贴 Mihomo /connections 返回的 JSON") from None
    if not isinstance(doc,dict) or not isinstance(doc.get("connections"),list):
        raise ValueError("这不是 Mihomo 连接快照：需要包含 connections 数组的 JSON")
    entries=[]
    for item in doc["connections"][:20000]:
        if not isinstance(item,dict):continue
        meta=item.get("metadata") or {}
        rule=str(item.get("rule") or "").strip()
        payload=str(item.get("rulePayload") or "").strip()
        start=str(item.get("start") or "")
        entries.append({"id":str(item.get("id") or "")[:120],"rule":rule,"payload":payload,"start":start,
                        "chains":[str(x)[:60] for x in (item.get("chains") or [])][:3]})
    if not entries:raise ValueError("快照里没有连接记录")
    return entries


def _line_for(rule,payload):
    kind=RULE_NAMES.get(rule)
    if not kind:return None
    if kind in ("MATCH",):return "MATCH,"+payload
    if not payload:return None
    return kind+","+payload+","  # destination completed when compared against the delivered rules


def map_entries(c,entry,entries):
    """Attribute each observation to a stable rule identity of the delivered content version."""
    from . import replay
    view=replay.view(c,entry)
    rules=view["rules"];ids=view["ids"] or [None]*len(rules)
    by_prefix={}
    for idx,line in enumerate(rules):
        by_prefix.setdefault(line.rsplit(",",1)[0]+",",[]).append(idx)
    counts={};unknown=0
    for item in entries:
        prefix=_line_for(item["rule"],item["payload"])
        if prefix is None:
            unknown+=1;continue
        if item["rule"]=="RuleSet":
            hits=[i for i,line in enumerate(rules) if line.startswith("RULE-SET,"+item["payload"]+",")]
        else:
            hits=by_prefix.get(prefix,[])
        if not hits:
            unknown+=1;continue
        key=ids[hits[0]] or ("line:"+hashlib.sha256(rules[hits[0]].encode()).hexdigest()[:16])
        counts[key]=counts.get(key,0)+1
    return counts,unknown


def ingest(c,device,body,entry,download_release,live_release):
    """Store one sanitized observation window. Returns what was accepted and why not."""
    config=settings(c,device)
    if not config["enabled"]:
        raise ValueError("这台设备没有开启反馈采集。开启后才接受本地导出，可随时关闭并清除。")
    content=body.get("content")
    entries=parse_mihomo(content)
    client=str(body.get("client") or "mihomo")[:40]
    version=str(body.get("version") or "")[:60]
    if not version:raise ValueError("请填写客户端版本，便于把这批观测与运行环境对应")
    declared=body.get("content_release")
    if declared not in (None,""):
        try:declared=int(declared)
        except (TypeError,ValueError):raise ValueError("配置内容版本无效") from None
    if download_release is None:
        raise ValueError("没有找到这台设备的下载记录，无法把观测归到某个内容版本")
    if declared is not None and declared!=download_release:
        raise ValueError("配置内容版本不符：提交的是 #"+str(declared)+"，这台设备拉取的是 #"+str(download_release)+"，未计入建议")
    if download_release!=live_release:
        raise ValueError("设备使用的不是当前生效版本 #"+str(live_release)+"，旧版本的观测不会用于调优")
    starts=[]
    for item in entries:
        if item["start"]:
            try:starts.append(int(time.mktime(time.strptime(item["start"][:19].replace("T"," "),"%Y-%m-%d %H:%M:%S"))))
            except (ValueError,OverflowError):pass
    if starts:
        window_start,window_end=min(starts),max(starts)
    else:
        window_start=window_end=None
    now=int(time.time())
    if window_end and now-window_end>7*86400:
        raise ValueError("这批观测已超过 7 天，不能作为当前建议的依据")
    digest=hashlib.sha256(s.encode({"device":device,"release":download_release,"client":client,"version":version,
                                    "window":(window_start,window_end),"entries":entries})).hexdigest()
    if c.execute("SELECT 1 FROM feedback_imports WHERE digest=?",(digest,)).fetchone():
        raise ValueError("这次提交与已有记录完全相同，已忽略重复内容")
    last=c.execute("SELECT max(window_end) FROM feedback_imports WHERE device=? AND content_release=?",(device,download_release)).fetchone()[0]
    # One connection is one unit of evidence, even when several snapshots contain it.
    seen=set();fresh=[];duplicates=0
    for item in entries:
        identity=item.get("id") or (item["rule"]+"|"+item["payload"]+"|"+item["start"])
        conn_digest=hashlib.sha256(s.encode({"device":device,"release":download_release,"conn":identity})).hexdigest()
        if conn_digest in seen or c.execute("SELECT 1 FROM feedback_seen WHERE device=? AND content_release=? AND conn_digest=?",
                                            (device,download_release,conn_digest)).fetchone():
            duplicates+=1;continue
        seen.add(conn_digest);fresh.append((conn_digest,item))
    counts,unknown=map_entries(c,entry,[item for _,item in fresh])
    if last and window_end and window_end<=last:
        raise ValueError("时间窗早于上次导入的记录，未计入建议")
    attributed=config["retention_days"]
    cur=c.execute("INSERT INTO feedback_imports(device,at,digest,content_release,client,version,accepted,unknown,ignored,rejected,attribution,window_start,window_end) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (device,now,digest,download_release,client,version,sum(counts.values()),unknown,0,"","client",window_start,window_end))
    iid=cur.lastrowid
    for digest,_ in fresh:
        c.execute("INSERT OR IGNORE INTO feedback_seen VALUES(?,?,?,?)",(device,download_release,digest,now))
    for key,hits in counts.items():
        c.execute("INSERT INTO feedback_events(import_id,device,at,content_release,rule_key,hits,source) VALUES(?,?,?,?,?,?,?)",
                  (iid,device,now,download_release,key,hits,"client"))
    c.execute("UPDATE device_state SET last_report=? WHERE device=?",(now,device))
    cutoff=now-max(1,attributed)*86400
    c.execute("DELETE FROM feedback_events WHERE device=? AND at<?",(device,cutoff))
    c.execute("DELETE FROM feedback_imports WHERE device=? AND at<?",(device,cutoff))
    c.execute("DELETE FROM feedback_seen WHERE device=? AND imported<?",(device,cutoff))
    return {"accepted":sum(counts.values()),"unknown":unknown,"duplicates":duplicates,"rules":len(counts),
            "window_start":window_start,"window_end":window_end,"content_release":download_release,
            "client":client,"version":version,"attribution":"client","retention_days":attributed}


def summary(c,device):
    rows=c.execute("SELECT content_release,rule_key,sum(hits) AS hits,max(at) AS at,count(DISTINCT import_id) AS windows FROM feedback_events WHERE device=? GROUP BY content_release,rule_key ORDER BY hits DESC",(device,)).fetchall()
    imports=[dict(r) for r in c.execute("SELECT at,content_release,client,version,accepted,unknown,window_start,window_end,attribution FROM feedback_imports WHERE device=? ORDER BY id DESC LIMIT 10",(device,))]
    return {"settings":settings(c,device),"rules":[dict(r) for r in rows],
            "imports":imports,"samples":sum(r["hits"] for r in rows)}


def aggregate(c,release,window_days=7,now=None):
    now=int(time.time()) if now is None else now
    cutoff=now-window_days*86400
    rows=c.execute("""SELECT device,rule_key,sum(hits) AS hits,count(DISTINCT import_id) AS windows,max(at) AS last
                      FROM feedback_events WHERE content_release=? AND at>=? GROUP BY device,rule_key""",(release,cutoff)).fetchall()
    return [dict(r) for r in rows]


def history(c,limit=60):
    return [dict(r) for r in c.execute("SELECT device,at,kind,content_release,client,version,detail FROM device_receipts ORDER BY id DESC LIMIT ?",(limit,))]
