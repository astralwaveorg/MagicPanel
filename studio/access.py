"""Authorize each operation, including APIs called directly outside the UI."""
from fastapi import HTTPException

ROLES={"admin":"管理员","editor":"编辑者","publisher":"发布者","reader":"只读"}
READ_SAFE={"ordering","state","metrics","quality","rule-repo","rule-repo/file","rule-repo/history","released-rules","inventory/refs","inventory/rules","inventory/pool","inventory/compat","status","logs/releases","logs/events","plan","scenarios","tuning","devices"}
EDITOR={"node-check","ordering","payload-order","edit","node-preview","assistant","refresh","rule-repo/review","rule-repo/apply","inventory/node","candidate"}
PUBLISH={"release","rollback","candidate"}
# Read-only requests that happen to use POST (they never change stored state).
READ_POST={"replay"}
# Only an administrator can issue reusable subscription credentials, export node secrets,
# change roles, commit to a remote Git repository, or enable unattended publication.
def role(c,user):
    row=c.execute("SELECT role FROM account_roles WHERE name=?",(user,)).fetchone()
    return row[0] if row else "reader"


def check(c,user,method,path):
    r=role(c,user)
    if r=="admin" or path=="logout":return
    if method in ("GET","HEAD"):
        if path.startswith("preview/") or (r=="editor" and path.startswith("resources/")) or path in READ_SAFE or (path.startswith("templates/") and not path.endswith("/yaml")):return
        if path.startswith("devices/") and path.endswith("/state"):return
    if method=="POST" and path in READ_POST:return
    if method=="POST" and ((r=="editor" and (path in EDITOR or path.startswith("devices/"))) or (r=="publisher" and path in PUBLISH)):return
    raise HTTPException(403,"此操作需要更高权限")


def grant(c,actor,user,new,expected):
    if new not in ROLES or not c.execute("SELECT 1 FROM users WHERE name=?",(user,)).fetchone():raise ValueError("用户或角色无效")
    if role(c,user)!=expected:raise ValueError("权限已变化，请刷新")
    if role(c,user)=="admin" and new!="admin" and c.execute("SELECT count(*) FROM account_roles WHERE role='admin'").fetchone()[0]<=1:raise ValueError("至少保留一名管理员")
    c.execute("INSERT OR REPLACE INTO account_roles VALUES(?,?)",(user,new))
    from . import store as s
    s.event(c,actor,"更改角色："+user+" → "+ROLES[new])


def hold_for_review(c,user):
    if role(c,user)=="editor":
        c.execute("UPDATE automation SET enabled=0")
