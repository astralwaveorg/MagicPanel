"""Run inside the legacy container. Pipe stdout directly to Studio on the same host."""
import base64
import gzip
import json
import os
import sqlite3
import sys
from pathlib import Path

def export(root):
    db=sqlite3.connect((root/"magicpanel.db").as_uri()+"?mode=ro",uri=True)
    db.row_factory=sqlite3.Row
    db.execute("BEGIN")
    build=db.execute("SELECT id FROM builds WHERE status='PRODUCTION' ORDER BY status_updated_at DESC LIMIT 1").fetchone()[0]
    targets={}
    for row in db.execute("SELECT id,name,engine,platform FROM targets"):
        filename=row["name"]+".yaml"
        if Path(filename).name!=filename:raise ValueError("非法产物名")
        raw=(root/"builds"/str(build)/filename).read_text()
        targets["t"+str(row["id"])]=dict(engine=row["engine"],platform=row["platform"],yaml=raw)
    resources={}
    for row in db.execute("SELECT name,behavior,format,kind,repo_path,content FROM rule_providers WHERE content!=''"):
        body=base64.b64decode(row["content"],validate=True) if row["format"]=="mrs" else row["content"].encode()
        resources[row["name"]]=dict(behavior=row["behavior"],format=row["format"],kind=row["kind"],repo_file=row["repo_path"],body=base64.b64encode(body).decode())
    ids=[str(r[0]) for r in db.execute("SELECT id FROM sources WHERE enabled=1 ORDER BY id")]
    db.close()
    return dict(build=build,targets=targets,resources=resources,sources=ids)
if __name__=="__main__":
    raw=json.dumps(export(Path(os.getenv("MAGICPANEL_DATA_DIR","/app/data")).resolve()),ensure_ascii=False).encode()
    sys.stdout.buffer.write(gzip.compress(raw,mtime=0))
