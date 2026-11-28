#!/usr/bin/env bash
# Entry point on the deployment host, after the release archive and image are in place.
# Hold the host deploy lock for this entire command; all helper containers use network none.
set -euo pipefail
umask 077
base=${1:?Studio base directory}
rev=${2:?Git revision}
scope=${3:?studio or stack}
host_health=${4-}
case "$scope" in studio|stack) ;; *) exit 2;; esac
cd "$base/releases/$rev"
here=$(pwd -P)
state="$base/state"
hold="$state/.deploy-hold"
previous=
if [[ -L "$base/current" ]]; then previous=$(realpath -e "$base/current"); fi
[[ ! -e "$hold" ]] || { echo '上一次切换未结束；请按维护标记恢复，拒绝覆盖现场。' >&2; exit 1; }
[[ "$previous" != "$here" && -d "$state" ]]
image=$(docker image inspect "magicpanel-studio:$rev" --format '{{.Id}}')
[[ "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$rev" ]]
box=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp --user "$(id -u):$(id -g)")
services=(--no-deps studio)
if [[ "$scope" = stack || -z "$previous" ]]; then services=(); fi
old_image= old_engine= final= phase=preflight
old_compose() { (cd "$previous" && docker compose "$@"); }
cid_for() { docker compose ps -q "$1"; }
healthy_id() { [[ "$(docker inspect --format '{{.State.Health.Status}}' "$1")" = healthy ]]; }
old_ready() {
    local id
    id=$(old_compose ps -q studio) && [[ -n "$id" ]] &&
      [[ "$(docker inspect --format '{{.Image}}' "$id")" = "$old_image" ]] && healthy_id "$id"
}
save_state() {
    docker run "${box[@]}" -v "$state:/state" -v "$area:/sets" "$image" python -m studio.recovery /state "/sets/$1"
}
qualify() {
    local last_good
    last_good=$(docker compose config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["services"]["studio"]["environment"].get("STUDIO_NATIVE_LAST_GOOD","0"))')
    bash ops/verify-replay.sh "$old_image" "$image" "$1"
    docker run "${box[@]}" -i -v "$1:/recovery:ro" -v "$base/core:/opt/studio-core:ro" \
      -e STUDIO_NATIVE_LAST_GOOD="$last_good" -e STUDIO_DATA=/tmp/check -e STUDIO_REQUIRE_CORE=1 "$image" python - <<'PY'
from studio import store as s, recovery, operations
from pathlib import Path
import runpy
expected=recovery.snapshot(Path("/recovery"),s.ROOT)
runpy.run_module("studio.platform_upgrade",run_name="__main__")
with s.tx(True) as c:
    if c.execute("SELECT release FROM live").fetchone()[0]!=expected["release"]:
        raise RuntimeError("程序升级不得发布订阅")
    print(operations.candidate(c,c.execute("SELECT revision FROM draft").fetchone()[0]))
PY
}
recover() {
    if [[ "$phase" = preflight || "$phase" = done || ( "$phase" = accepting && ! -e "$hold" ) ]]; then return 0; fi
    if [[ "$phase" != stopping ]]; then
        docker compose stop studio </dev/null || return 1
        [[ -z "$(cid_for studio)" ]] || return 1
        if [[ -n "$previous" && "$phase" != held ]]; then
            docker run "${box[@]}" -v "$final:/recovery:ro" -v "$state:/state" "$image" \
              python -m studio.recovery --restore-stopped /recovery /state || return 1
        fi
    fi
    if [[ -n "$previous" ]]; then
        ln -sfnT "$previous" "$base/current" || return 1
        old_compose up -d --no-build --wait --wait-timeout 80 "${services[@]}" </dev/null || return 1
        old_ready || return 1
        if [[ -n "$old_engine" ]]; then
            local side
            side=$(old_compose ps -q subconverter-extended) && [[ -n "$side" ]] &&
              [[ "$(docker inspect --format '{{.Image}}' "$side")" = "$old_engine" ]] && healthy_id "$side" || return 1
        fi
    elif [[ -L "$base/current" && "$(realpath "$base/current")" = "$here" ]]; then
        unlink "$base/current" || return 1
    fi
    rm -f -- "$hold" || return 1
    echo '切换已撤回；未向候选服务开放请求。' >&2
}
on_exit() {
    local rc=$?
    trap - EXIT
    trap '' INT TERM HUP
    if ((rc!=0)); then
        set +e
        recover || { echo '自动恢复未完成，请保留维护标记并按部署手册恢复。' >&2; exit 2; }
    fi
    exit "$rc"
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

if [[ -n "$previous" ]]; then
    [[ -s "$state/studio.sqlite3" && -f "$previous/.env" ]]
    old=$(old_compose ps -q studio)
    old_image=$(docker inspect --format '{{.Image}}' "$old")
    old_ready
    src=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/magicpanel-studio"}}{{.Source}}{{end}}{{end}}' "$old")
    [[ "$(realpath -e "$src")" = "$(realpath -e "$state")" ]]
    # Prevent a changed Compose project name from starting a second writer.
    project=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$old")
    [[ "$(docker compose config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["name"])')" = "$project" ]]
    side=$(old_compose ps -q subconverter-extended)
    old_engine=$(docker inspect --format '{{.Image}}' "$side")
    healthy_id "$side"
    mkdir -p "$base/recovery"
    area=$(mktemp -d "$base/recovery/upgrade-${rev:0:12}.XXXXXXXX")
    save_state preflight
    qualify "$area/preflight"
    phase=stopping
    old_compose stop studio </dev/null
    [[ -z "$(old_compose ps -q studio)" ]]
    final="$area/stopped"
    save_state stopped
    # Retain this exact snapshot, including late edits, accounts, keys and sessions.
    if ! cmp -s "$area/preflight/studio.sqlite3" "$final/studio.sqlite3" || ! cmp -s "$area/preflight/master.key" "$final/master.key"; then
        echo '预检后数据有变化，使用停写后的快照重新核对。'
        qualify "$final"
    fi
    printf '%s\n%s\n' "$previous" "$final" > "$hold"
    phase=migrating
    docker run "${box[@]}" -v "$state:/var/lib/magicpanel-studio" -v "$base/core:/opt/studio-core:ro" \
        -e STUDIO_REQUIRE_CORE=1 "$image" python -m studio.platform_upgrade </dev/null
else
    # Never adopt an unrelated database or a running Compose stack by accident.
    [[ -z "$(cid_for studio)" ]] || { echo '已有运行实例，但没有当前发布目录。' >&2; exit 1; }
    if [[ -s "$state/studio.sqlite3" && ! -f "$base/.install-pending" ]]; then
        echo '已有数据库，但没有当前发布记录；请核对数据来源。' >&2; exit 1
    fi
    touch "$base/.install-pending"
    phase=held
    printf '首次安装\n' > "$hold"
    bootstrap_pass="$base/initial-admin-password"
    if [[ ! -s "$bootstrap_pass" ]]; then python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$bootstrap_pass"; fi
    docker compose run --rm -T --no-deps studio python -c '
import sys
from studio import store as s, init, recovery
s.init()
with s.tx(True) as c:
    if not c.execute("SELECT 1 FROM draft").fetchone():init.initialize(c,"admin",sys.stdin.readline().rstrip("\n"))
print(recovery.verify(s.ROOT))
' < "$bootstrap_pass"
fi
docker compose up -d --no-build --wait --wait-timeout 80 "${services[@]}" </dev/null
cid=$(cid_for studio)
[[ -n "$cid" && "$(docker inspect --format '{{.Image}}' "$cid")" = "$image" ]]
healthy_id "$cid"
healthy_id "$(cid_for subconverter-extended)"
docker exec "$cid" python -c '
import http.client
c=http.client.HTTPConnection("127.0.0.1",8000,timeout=5)
for path,code in (("/healthz",200),("/api/state",503)):
    c.request("GET",path);r=c.getresponse();r.read()
    if r.status!=code or (code==503 and not r.getheader("Retry-After")):raise SystemExit("维护状态或健康检查失败")
'
if [[ -n "$host_health" ]]; then curl -fsS --max-time 5 "$host_health" >/dev/null; fi
ln -sfnT "$here" "$base/current"
phase=accepting
rm -- "$hold"
phase=done
rm -f "$base/.install-pending"
echo 'Studio 镜像和转换器已就绪，开始接收请求。'
