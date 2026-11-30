"""Bounded display history. Release manifests are also used to serve old resource URLs."""
LIMITS = {"releases": 50, "events": 100}
PAGE_SIZE = 10
MAX_ID = (1 << 63) - 1
RELEASE_ROWS = """SELECT r.id,r.revision,r.at,r.actor,
    EXISTS(SELECT 1 FROM catalogs WHERE release=r.id) AS unified
    FROM release_log j JOIN releases r ON r.id=j.id"""
TRIM_RELEASES = f"""DELETE FROM release_log WHERE id IN (SELECT id FROM release_log
    ORDER BY (id=(SELECT release FROM live WHERE id=1)) DESC,id DESC LIMIT -1 OFFSET {LIMITS['releases']})"""
TRIM_EVENTS = f"""DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC
    LIMIT 1 OFFSET {LIMITS['events']})"""


def initialize(c):
    # Only backfill once; a restart must never resurrect a cleared record.
    if not c.execute("SELECT 1 FROM schema_steps WHERE version=2").fetchone():
        c.execute("CREATE TABLE release_log(id INTEGER PRIMARY KEY)")
        c.execute("INSERT INTO release_log SELECT id FROM releases ORDER BY id DESC LIMIT ?",(LIMITS["releases"],))
        c.execute("INSERT OR IGNORE INTO release_log SELECT release FROM live")
        c.execute(TRIM_RELEASES)
        # Never reuse IDs after clearing; a stale browser may still hold a previous cutoff.
        c.execute("ALTER TABLE events RENAME TO old_events")
        c.execute("CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL)")
        c.execute("INSERT INTO events SELECT * FROM old_events ORDER BY id DESC LIMIT ?",(LIMITS["events"],))
        c.execute("DROP TABLE old_events")
        for verb in ("INSERT","UPDATE"):
            c.execute(f"""CREATE TRIGGER journal_live_{verb} AFTER {verb} ON live BEGIN
                INSERT INTO release_log SELECT NEW.release WHERE NOT EXISTS(SELECT 1 FROM release_log WHERE id=NEW.release);
                {TRIM_RELEASES}; END""")
        c.execute(f"CREATE TRIGGER journal_events AFTER INSERT ON events BEGIN {TRIM_EVENTS}; END")
        c.execute("INSERT INTO schema_steps VALUES(2)")


def page(c, kind, number=1, through=None):
    if kind not in LIMITS or number<1 or (through is not None and not 0<=through<=MAX_ID):
        raise ValueError("日志类型或页码无效")
    table = "release_log" if kind=="releases" else "events"
    newest=c.execute(f"SELECT coalesce(max(id),0) FROM {table}").fetchone()[0]
    upper=newest if through is None else min(through,newest)
    count=c.execute(f"SELECT count(*) FROM {table} WHERE id<=?",(upper,)).fetchone()[0]
    pages=max(1,(count+PAGE_SIZE-1)//PAGE_SIZE)
    number=min(number,pages)
    query=(RELEASE_ROWS+" WHERE r.id<=? ORDER BY (r.id=(SELECT release FROM live)) DESC,r.id DESC" if kind=="releases"
           else "SELECT id,at,actor,action FROM events WHERE id<=? ORDER BY id DESC")
    rows=c.execute(query+" LIMIT ? OFFSET ?",(upper,PAGE_SIZE,(number-1)*PAGE_SIZE))
    live=c.execute("SELECT release FROM live WHERE id=1").fetchone()
    active=live[0] if live else None
    return dict(items=[dict(x) for x in rows],page=number,pages=pages,total=count,through=upper,
                limit=LIMITS[kind],removable=count-int(kind=="releases" and active is not None and active<=upper),live=active)


def clear(c,kind,through,actor,expected_live=None):
    if kind not in LIMITS or type(through) is not int or not 0<=through<=MAX_ID:raise ValueError("请刷新日志后再清空")
    if kind=="events":
        deleted=c.execute("DELETE FROM events WHERE id<=?",(through,)).rowcount
    else:
        live=c.execute("SELECT release FROM live WHERE id=1").fetchone()
        if not live or expected_live!=live[0]:raise ValueError("生效版本已变化，请刷新记录后再清空")
        deleted=c.execute("DELETE FROM release_log WHERE id<=? AND id NOT IN (SELECT release FROM live)",(through,)).rowcount
        if deleted:
            from .store import event
            event(c,actor,f"清空历史发布记录（{deleted} 条）")
    return {"deleted":deleted}
