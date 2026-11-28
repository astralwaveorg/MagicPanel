"""Export operational signals without secrets, paths, query strings or account names."""
import logging
import time
from . import store as s

_last=None

def signals(c):
    live=c.execute("SELECT release FROM live").fetchone()
    pending=c.execute("SELECT revision FROM draft").fetchone()
    failures=c.execute("SELECT count(*) FROM checks WHERE error!=''").fetchone()[0]
    backups=sorted((s.ROOT/"backups").glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"))
    age=int(max(0,time.time()-backups[-1].stat().st_mtime)) if backups else -1
    ready=bool(live and c.execute("SELECT 1 FROM releases WHERE id=?",(live[0],)).fetchone())
    return {"ready":int(ready),"release":live[0] if live else 0,"draft_revision":pending[0] if pending else 0,
            "source_failures":failures,"publish_failed":int(bool(c.execute("SELECT error FROM automation").fetchone()[0])),
            "backup_age_seconds":age}


def alert():
    global _last
    with s.tx() as c:v=signals(c)
    flags=tuple(k for k,cond in (("live_missing",not v["ready"]),("source_refresh",v["source_failures"]),("publish_failed",v["publish_failed"]),("backup_stale",not 0<=v["backup_age_seconds"]<=172800)) if cond)
    if flags!=_last:
        if flags:logging.getLogger("studio.health").warning("studio_alert conditions=%s",",".join(flags))
        elif _last:logging.getLogger("studio.health").info("studio_alert cleared")
        _last=flags
