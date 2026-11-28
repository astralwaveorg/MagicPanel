#!/usr/bin/env bash
# Run with a built Studio image and the verified production core bundle.
# No published ports, production state, or external sources. Requires Docker Compose and Linux.
set -euo pipefail
umask 077
source_image=${1:?Studio image}
core=$(realpath -e "${2:?verified core directory}")
engine=${3:?pinned OmniSub image}
[[ -x "$core/mihomo" && "$engine" == ghcr.io/astralwaveorg/omnisub:*@sha256:* ]]
ops=$(cd "$(dirname "$0")" && pwd)
base=$(mktemp -d)
suffix=$(basename "$base" | tr -dc a-zA-Z0-9 | tr 'A-Z' 'a-z')
project="studio-drill-$suffix"
rev="drill-$suffix"
old="$base/releases/first"
new="$base/releases/$rev"
mkdir -p "$old" "$new/ops" "$base/state" "$base/qa" "$base/build"
ln -s "$core" "$base/core"
cleanup() {
    rc=$?
    trap - EXIT
    if [[ -f "$old/compose.yaml" ]]; then (cd "$old" && docker compose down --remove-orphans --timeout 5 </dev/null) || :; fi
    docker image rm "magicpanel-studio:$rev" >/dev/null 2>&1 || :
    rm -rf -- "$base"
    exit "$rc"
}
trap cleanup EXIT
cp "$ops"/{replay_http.py,verify-replay.sh,cutover.sh} "$new/ops/"
cat > "$base/build/Dockerfile" <<'DOCKER'
ARG SOURCE
FROM ${SOURCE}
ARG MARK
LABEL org.opencontainers.image.revision=${MARK}
USER root
RUN printf '\nwith s.tx(True) as test_db: test_db.execute("CREATE TABLE IF NOT EXISTS drill_schema_marker(id INTEGER)")\n' >> /srv/studio/platform_upgrade.py
USER 1000:1001
DOCKER
docker build -q --build-arg "SOURCE=$source_image" --build-arg "MARK=$rev" -t "magicpanel-studio:$rev" "$base/build" >/dev/null
for path in "$old" "$new"; do
    image="$source_image"; [[ "$path" = "$old" ]] || image="magicpanel-studio:$rev"
    printf 'COMPOSE_PROJECT_NAME=%s\nIMAGE=%s\nSTATE=%s\nQA=%s\nUSER_ID=%s:%s\nENGINE=%s\n' "$project" "$image" "$base/state" "$base/qa" "$(id -u)" "$(id -g)" "$engine" > "$path/.env"
    cat > "$path/compose.yaml" <<'COMPOSE'
services:
  studio:
    image: ${IMAGE}
    user: ${USER_ID}
    volumes: ["${STATE}:/var/lib/magicpanel-studio","${QA}:/qa:ro"]
    environment: {STUDIO_ORIGIN: "http://127.0.0.1:8000"}
    healthcheck:
      test: [CMD, python, -c, "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/healthz',timeout=3)"]
      interval: 1s
      timeout: 4s
      retries: 15
  subconverter-extended:
    image: ${ENGINE}
    healthcheck:
      test: [CMD, wget, -q, -O, /dev/null, 'http://127.0.0.1:25500/healthz']
      interval: 2s
      timeout: 3s
      retries: 10
networks:
  default: {internal: true}
COMPOSE
done
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$base/qa/password"
cat > "$base/qa/account.py" <<'PY'
import sys,httpx
from pathlib import Path
pw=Path('/qa/password').read_text().strip()
with httpx.Client(base_url="http://127.0.0.1:8000",headers={"x-studio":"1"}) as client:
    creating=sys.argv[1]=="create"
    def post(path,body):
        r=client.post(path,json=body)
        if r.status_code!=200:raise RuntimeError("HTTP "+str(r.status_code))
    post('/api/login',{'username':'admin' if creating else 'late-editor','password':pw})
    if creating:post('/api/accounts/create',{'name':'late-editor','password':pw,'role':'editor'})
    else:
        r=client.get('/api/state');r.raise_for_status()
        if r.json()['role']!='editor':raise RuntimeError('回退后编辑权限不匹配')
PY
cd "$old"
docker compose run --rm -T --no-deps studio python -m studio.init --admin admin < "$base/qa/password"
docker compose up -d --wait --wait-timeout 60 </dev/null
ln -s "$old" "$base/current"
# Deliberately fail the very last host reachability check, after migration and application startup.
bash "$new/ops/cutover.sh" "$base" "$rev" studio http://127.0.0.1:0/healthz >"$base/run.log" 2>&1 &
roll=$!
for _ in $(seq 1 500); do
    compgen -G "$base/recovery/*/preflight/studio.sqlite3" >/dev/null && break
    if ! kill -0 "$roll" 2>/dev/null; then cat "$base/run.log"; exit 1; fi
    sleep .1
done
compgen -G "$base/recovery/*/preflight/studio.sqlite3" >/dev/null
docker compose exec -T studio python /qa/account.py create
if wait "$roll"; then echo '故障注入未阻止切换。' >&2; exit 1; fi
cat "$base/run.log"
rg_check() { grep -Fq -- "$1" "$base/run.log"; }
rg_check '预检后数据有变化'
rg_check '切换已撤回'
rg_check 'curl:'
[[ "$(realpath "$base/current")" = "$old" && ! -e "$base/state/.deploy-hold" ]]
check_schema() {
    python3 - "$base/state/studio.sqlite3" "$1" <<'PY'
import sqlite3,sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).as_uri()+"?mode=ro",uri=True) as c:
    found=c.execute("select count(*) from sqlite_master where name='drill_schema_marker'").fetchone()[0]
    assert found==int(sys.argv[2]) and c.execute('select release from live').fetchone()==(1,)
PY
}
check_schema 0
docker compose exec -T studio python /qa/account.py read
bash "$new/ops/cutover.sh" "$base" "$rev" studio
[[ "$(realpath "$base/current")" = "$new" && ! -e "$base/state/.deploy-hold" ]]
check_schema 1
(cd "$new" && docker compose exec -T studio python /qa/account.py read)
echo '预检期间创建的账号在自动恢复和再次升级后均可登录；权限和订阅发布号一致，数据库迁移只在成功切换后留存。'
