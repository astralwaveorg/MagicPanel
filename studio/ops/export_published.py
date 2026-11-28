"""Run inside the legacy container. Pipe stdout directly to Studio on the same host."""
import base64
import gzip
import json
import os
import sqlite3
import sys
from pathlib import Path

def ownership(db,build):
    from app import config,security
    from app.services import node_rename
    row=db.execute("SELECT snapshot FROM builds WHERE id=?",(build,)).fetchone()
    snap=json.loads(security.decrypt_payload(row[0]));catalog=snap["regional_catalog"]
    names=node_rename.regional_names(catalog,set(config.BUILTIN_TARGETS)|{config.GUARD_PROXY}|{g["name"] for g in snap["groups"]})
    by={str(r["source_id"]):{"names":{},"ignored":list(r.get("excluded_nodes") or [])} for r in snap["sources"] if r.get("enabled",True)}
    for r in catalog:
        sid=r["source_id"];bucket=by.get(str(sid))
        if not bucket or r.get("retired"):continue
        raw=r.get("raw_name") or r["display_name"];label=names.get((sid,r["emit_name"]))
        if label:
            if raw in bucket["names"] and bucket["names"][raw]!=label:raise ValueError("来源内的原名不唯一")
            bucket["names"][raw]=label
        else:bucket["ignored"].append(raw)
    return {"sources":by,"independent":[v for (sid,_),v in names.items() if sid is None]+[config.GUARD_PROXY]}

def export(root,only_index=False,requested=None):
    db=sqlite3.connect((root/"magicpanel.db").as_uri()+"?mode=ro",uri=True)
    db.row_factory=sqlite3.Row
    db.execute("BEGIN")
    build=db.execute("SELECT id FROM builds WHERE status='PRODUCTION' ORDER BY status_updated_at DESC LIMIT 1").fetchone()[0]
    if only_index:
        build=requested or build
        result={"build":build,"ownership":ownership(db,build)};db.close();return result
    index=ownership(db,build)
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
    return dict(build=build,targets=targets,resources=resources,sources=ids,ownership=index)
if __name__=="__main__":
    only=len(sys.argv)>1 and sys.argv[1]=="--index"
    raw=json.dumps(export(Path(os.getenv("MAGICPANEL_DATA_DIR","/app/data")).resolve(),only,int(sys.argv[2]) if only and len(sys.argv)>2 else None),ensure_ascii=False).encode()
    sys.stdout.buffer.write(raw if only else gzip.compress(raw,mtime=0))
