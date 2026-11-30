#!/usr/bin/env bash
# Run candidate code against a private consistent copy on the deployment host.
set -euo pipefail
cd "$(dirname "$0")/../.."
host=${STUDIO_NAS:-archon@10.0.1.2}
stage=$(ssh -o BatchMode=yes "$host" 'umask 077; mktemp -d /opt/magicpanel-v2/.verify.XXXXXXXX')
mode=${1:-current}
case "$mode" in current|fresh|engine|benchmark|rebuild) ;; *) exit 2;; esac
[[ "$stage" =~ ^/opt/magicpanel-v2/\.verify\.[A-Za-z0-9]+$ ]]
trap 'ssh -o BatchMode=yes "$host" "rm -rf -- $stage"' EXIT
python3 -c 'import sys,tarfile,pathlib; t=tarfile.open(fileobj=sys.stdout.buffer,mode="w|"); [t.add(f,arcname=str(f)) for f in pathlib.Path("studio").glob("*.py")]; t.add("studio/ops/check_hy2_auth.py",arcname="studio/check_hy2_auth.py"); t.close()' | ssh "$host" "cd $stage && tar xf -"
ssh "$host" "bash -s -- '$stage' '$mode'" <<'VERIFY'
set -euo pipefail
stage=$1
cd /opt/magicpanel-v2/current
umask 077
image=$(docker inspect --format '{{.Image}}' "$(docker compose ps -q studio)")
if [[ "$2" == fresh ]]; then
  docker run --rm --network none --read-only --tmpfs /tmp --cap-drop ALL -e PYTHONPATH=/candidate -e STUDIO_REQUIRE_CORE=1 \
    -v "$stage:/candidate:ro" -v /opt/magicpanel-v2/core:/opt/studio-core:ro -w /candidate "$image" python -m studio.qualify
  docker run --rm --network none --read-only --tmpfs /tmp -e PYTHONPATH=/candidate -v "$stage:/candidate:ro" -w /candidate \
    -v /opt/magicpanel-v2/core:/opt/studio-core:ro "$image" python -m studio.check_hy2_auth /opt/studio-core/mihomo
  exit
fi
if [[ "$2" == engine ]]; then
  net=$(docker inspect --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}' "$(docker compose ps -q studio)")
  docker run --rm --network "$net" --read-only --cap-drop ALL --tmpfs /tmp -e PYTHONPATH=/candidate -v "$stage:/candidate:ro" -w /candidate -i "$image" python - <<'ENGINE'
import secrets
from studio import assistant,converter,compiler as cc
from urllib.parse import quote
secret=secrets.token_hex(10)+"@%:End";pin=secrets.token_hex(32)
uri="hy2://"+quote(secret,safe="")+"@example.org:443?pinSHA256="+pin+"#fixture"
for eng,key,pinkey in (("stash","auth","server-cert-fingerprint"),("mihomo","password","fingerprint")):
    n,=assistant.convert(uri,eng)
    assert n[key]==secret and n[pinkey]==pin
    n,=cc.load(converter.compile_recipe(converter.opts({"sources":uri,"target":eng,"list":True}))[0])["proxies"]
    assert n[key]==secret and n[pinkey]==pin
print("OmniSub internal URI → editor + conversion: both YAML dialects preserve exact auth and certificate pin")
ENGINE
  exit
fi
mkdir "$stage/source"
python3 - "$stage/source" <<'SNAP'
import sqlite3,sys,shutil
from pathlib import Path
root=Path('/opt/magicpanel-v2/state');dst=Path(sys.argv[1])
with sqlite3.connect((root/'studio.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as a, sqlite3.connect(dst/'studio.sqlite3') as b:
    a.backup(b);b.execute('PRAGMA journal_mode=DELETE')
shutil.copyfile(root/'master.key',dst/'master.key')
SNAP
image=$(docker inspect --format '{{.Image}}' "$(docker compose ps -q studio)")
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp -e PYTHONPATH=/candidate -e STUDIO_DATA=/tmp/shadow -e STUDIO_QUALIFY_MODE="$2" -e STUDIO_REQUIRE_CORE=1 \
  -v "$stage:/candidate:ro" -v "$stage/source:/source:ro" -v /opt/magicpanel-v2/core:/opt/studio-core:ro \
  -w /candidate -i "$image" python - <<'PY'
from pathlib import Path
from studio import store as s,operations,recovery,compiler,native_scope,rule_view,routing
from collections import Counter
import os
import json,time
start=time.monotonic()
print("restore",recovery.snapshot(Path("/source"),s.ROOT),flush=True)
s.init()
if os.getenv("STUDIO_QUALIFY_MODE")=="benchmark":
    from studio.benchmark import run
    metrics=run();print(metrics,flush=True)
    raise SystemExit(0 if max(metrics.values())<=500 else 4)
with s.tx() as c:rev,w=s.workspace(c);orig=c.execute('SELECT release FROM live').fetchone()[0]
if os.getenv("STUDIO_QUALIFY_MODE")=="rebuild":
    from studio.rebuild import run
    from studio import subscription,node_lists
    with s.tx(True) as c:
        result=run(c,rev);print("clean",result,flush=True)
        if result.get("provider_nodes") and result["outputs"]!=result["claimable"]:raise SystemExit("存在不可领取的客户端产物")
        _,cat=subscription.catalog(c,subscription.issue(c))
        for plat,fmt in (("openwrt","mihomo"),("openwrt","clash-classic"),("ios","stash"),("ios","surge"),("ios","surge5"),("ios","shadowrocket")):
            _,opts,_=subscription.options([("platform",plat),("type",fmt),("list","true"),("checked","true")],cat)
            _,facts=node_lists.build(c,cat,opts);print("node-feed",fmt,facts["count"],flush=True)
    raise SystemExit(0)
for p in w["profiles"].values():
    engines=rule_view.engines(p["platform"])
    if not engines:continue
    t=w["templates"][p["adapters"].get("stash") or p["adapters"]["mihomo"]]
    cfg,_=compiler.compile_template(w,routing.effective(w,t,"default"))
    for engine in engines:
        report=native_scope.issues(cfg,engine)
        print("adapter",p["platform"],engine,"ok",len(report["available"]),"unsupported",dict(Counter((x["type"]+": "+x["reason"]) for x in report["unavailable"])),flush=True)
try:
    with s.tx(True) as c:print("candidate",operations.candidate(c,rev),flush=True)
except ValueError as err:
    print("candidate blocked:",str(err)[:220],flush=True)
    with s.tx() as c:assert c.execute('SELECT release FROM live').fetchone()[0]==orig
    raise SystemExit(3)
print("elapsed seconds",round(time.monotonic()-start,1),flush=True)
PY
VERIFY
