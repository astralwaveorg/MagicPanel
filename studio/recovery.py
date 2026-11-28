"""Create an offline-verifiable Studio recovery set; never overwrite an existing directory."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from cryptography.fernet import Fernet
import hashlib
import json
import zlib


def verify(path):
    key=Fernet((path/"master.key").read_bytes())
    uri=(path/"studio.sqlite3").resolve().as_uri()+"?mode=ro"
    with sqlite3.connect(uri,uri=True) as c:
        if c.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("SQLite 完整性检查失败")
        def unpack(blob):return zlib.decompress(key.decrypt(blob))
        row=c.execute("SELECT revision,body FROM draft").fetchone()
        if not row or not isinstance(json.loads(unpack(row[1])),dict):raise ValueError("备份未包含有效草稿")
        live=c.execute("SELECT r.id,r.manifest FROM releases r JOIN live l ON l.release=r.id").fetchone()
        if not live:raise ValueError("备份缺少生效版本")
        objects=set()
        for e in json.loads(unpack(live[1])).values():objects.update([e["config"],*e["resources"]])
        for table in ("catalogs","client_catalogs"):
            for blob, in c.execute("SELECT body FROM "+table+" WHERE release=?",(live[0],)):
                for nets in json.loads(unpack(blob))["targets"].values():
                    for e in nets.values():
                        if e.get("config"):objects.update([e["config"],*e["resources"]])
        for k in objects:
            r=c.execute("SELECT body FROM blobs WHERE id=?",(k,)).fetchone()
            if not r or hashlib.sha256(unpack(r[0])).hexdigest()!=k:raise ValueError("备份的产物或资源校验失败")
        return {"revision":row[0],"release":live[0],"objects":len(objects)}


def snapshot(source,dest):
    source=Path(source).resolve();dest=Path(dest).resolve()
    if dest.exists() or not dest.parent.is_dir():raise ValueError("恢复目标必须是尚不存在的独立目录")
    tmp=Path(tempfile.mkdtemp(prefix=".studio-copy-",dir=dest.parent))
    try:
        shutil.copyfile(source/"master.key",tmp/"master.key");(tmp/"master.key").chmod(0o600)
        with sqlite3.connect((source/"studio.sqlite3").as_uri()+"?mode=ro",uri=True) as src,sqlite3.connect(tmp/"studio.sqlite3") as out:
            src.backup(out);out.execute("PRAGMA journal_mode=DELETE")
        (tmp/"studio.sqlite3").chmod(0o600)
        verified=verify(tmp);tmp.rename(dest);return verified
    finally:
        if tmp.exists():shutil.rmtree(tmp)


def restore_stopped(source,dest):
    """Restore the whole SQLite database, including account/session tables and WAL-backed edits."""
    source=Path(source).resolve();dest=Path(dest).resolve()
    if source==dest or not (dest/".deploy-hold").is_file():
        raise ValueError("只允许还原处于部署维护状态的独立目标")
    if (source/"master.key").read_bytes()!=(dest/"master.key").read_bytes():
        raise ValueError("恢复副本的密钥与工作区不匹配")
    expected=verify(source)
    with closing(sqlite3.connect((source/"studio.sqlite3").as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect((dest/"studio.sqlite3").as_uri()+"?mode=rw",uri=True)) as out:
        src.backup(out)
    if verify(dest)!=expected:raise ValueError("恢复后的生效版本或对象校验不一致")
    return expected


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("source",type=Path);parser.add_argument("destination",type=Path,nargs="?")
    parser.add_argument("--restore-stopped",action="store_true")
    args=parser.parse_args();os.umask(0o077)
    if args.restore_stopped and not args.destination:parser.error("恢复需要指定维护中的目标目录")
    print(json.dumps(restore_stopped(args.source,args.destination) if args.restore_stopped else snapshot(args.source,args.destination) if args.destination else verify(args.source)))
