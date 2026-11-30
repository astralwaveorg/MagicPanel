"""Studio's private SQLite store. No dependency on the v1 runtime or database."""
import hashlib
import json
import os
import secrets
import sqlite3
import time
import zlib
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from . import model,routing

ROOT = Path(os.environ.get("STUDIO_DATA", "/var/lib/magicpanel-studio"))
DB = ROOT / "studio.sqlite3"

DDL = """
CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt TEXT NOT NULL, verifier TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account_roles(name TEXT PRIMARY KEY,role TEXT NOT NULL CHECK(role IN ('admin','editor','publisher','reader')));
CREATE TABLE IF NOT EXISTS schema_steps(version INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS publish_requests(actor TEXT NOT NULL, request TEXT NOT NULL, revision INTEGER NOT NULL, base INTEGER NOT NULL, release INTEGER NOT NULL,PRIMARY KEY(actor,request));
CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, user TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS draft(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS draft_history(revision INTEGER PRIMARY KEY,at INTEGER NOT NULL,body BLOB NOT NULL);
CREATE TRIGGER IF NOT EXISTS retain_draft BEFORE UPDATE OF body ON draft WHEN OLD.revision!=NEW.revision BEGIN
 INSERT OR IGNORE INTO draft_history VALUES(OLD.revision,unixepoch(),OLD.body);
 DELETE FROM draft_history WHERE revision NOT IN (SELECT revision FROM draft_history ORDER BY revision DESC LIMIT 30);
END;
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, token BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS blobs(id TEXT PRIMARY KEY, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS releases(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, at INTEGER NOT NULL, actor TEXT NOT NULL, manifest BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS live(id INTEGER PRIMARY KEY CHECK(id=1), release INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS subscription_key(id INTEGER PRIMARY KEY CHECK(id=1),digest TEXT UNIQUE NOT NULL,token BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS client_catalogs(release INTEGER PRIMARY KEY,body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS text_rules(key TEXT PRIMARY KEY, blob TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalogs(release INTEGER PRIMARY KEY,body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS corechecks(key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS source_indexes(build INTEGER PRIMARY KEY,body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS source_refresh_queue(id TEXT PRIMARY KEY,ticket TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS config_presets(id TEXT PRIMARY KEY,label TEXT UNIQUE NOT NULL,options TEXT NOT NULL,digest TEXT UNIQUE NOT NULL,token BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS display_orders(kind TEXT PRIMARY KEY, ids TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checks(kind TEXT,key TEXT,at INTEGER,error TEXT,PRIMARY KEY(kind,key));
CREATE TABLE IF NOT EXISTS automation(id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0, failed_revision INTEGER, error TEXT NOT NULL DEFAULT '');
INSERT OR IGNORE INTO automation(id) VALUES(1);
CREATE TABLE IF NOT EXISTS device_state(device TEXT PRIMARY KEY,last_download INTEGER,download_release INTEGER,download_count INTEGER NOT NULL DEFAULT 0,
 last_confirm INTEGER,confirm_release INTEGER,last_report INTEGER);
CREATE TABLE IF NOT EXISTS device_receipts(id INTEGER PRIMARY KEY,device TEXT NOT NULL,at INTEGER NOT NULL,kind TEXT NOT NULL,content_release INTEGER,client TEXT,version TEXT,detail TEXT);
"""

def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

@lru_cache(maxsize=4)
def cipher(root):
    return Fernet((root / "master.key").read_bytes())

def seal(raw):
    return cipher(ROOT).encrypt(zlib.compress(raw, 4))

def unseal(raw):
    return zlib.decompress(cipher(ROOT).decrypt(raw))

def init():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = ROOT / "master.key"
    if not key.exists():
        if DB.exists():
            raise RuntimeError("数据库已有数据但主密钥缺失")
        with os.fdopen(os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
            f.write(Fernet.generate_key())
            f.flush()
            os.fsync(f.fileno())
    with tx() as c:
        c.executescript(DDL)
        from .node_health import DDL as NODE_CHECKS
        c.executescript(NODE_CHECKS)
        from .converter import DDL as CONVERSIONS
        c.execute(CONVERSIONS)
        from .feedback import DDL as FEEDBACK
        c.executescript(FEEDBACK)
    with tx(True) as c:
        if not c.execute("SELECT 1 FROM schema_steps WHERE version=1").fetchone():
            # All existing Studio accounts had full permissions before this migration.
            c.execute("INSERT OR IGNORE INTO account_roles SELECT name,'admin' FROM users")
            c.execute("INSERT INTO schema_steps VALUES(1)")
        from . import journal
        journal.initialize(c)
        from . import device_types
        device_types.initialize(c)
    with sqlite3.connect(DB) as c:
        c.execute("PRAGMA journal_mode=WAL")
    DB.chmod(0o600)

@contextmanager
def tx(write=False):
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()

def workspace(c):
    row = c.execute("SELECT revision,body FROM draft WHERE id=1").fetchone()
    if not row:
        raise ValueError("尚未导入初始工作区")
    w=model.expand(json.loads(unseal(row[1])))
    routing.ensure(w)
    from .source_index import attach
    attach(c,w)
    from .inventory import reconcile
    from . import device_types
    return row[0],device_types.project(c,reconcile(w))

def encode_workspace(w):
    from .inventory import reconcile
    return seal(encode(model.pack(reconcile(w))))

def event(c, actor, message):
    c.execute("INSERT INTO events(at,actor,action) VALUES(?,?,?)", (int(time.time()), actor, message))

def put_blob(c, raw):
    key = digest(raw)
    if not c.execute("SELECT 1 FROM blobs WHERE id=?", (key,)).fetchone():
        c.execute("INSERT INTO blobs VALUES(?,?)", (key,seal(raw)))
    return key

def read_blob(c, key):
    row = c.execute("SELECT body FROM blobs WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("发布资源缺失")
    raw=unseal(row[0])
    if digest(raw)!=key:raise ValueError("资源内容与发布指纹不符")
    return raw

def new_token(c, did):
    # Reissuing a shared configuration must retire every legacy credential for it.
    c.execute("DELETE FROM devices WHERE id IN (SELECT member FROM device_type_members WHERE owner=? AND member!=owner)",(did,))
    token = secrets.token_urlsafe(32)
    c.execute("INSERT INTO devices VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET digest=excluded.digest,token=excluded.token",
              (did,digest(token.encode()),seal(token.encode())))
    return token
