#!/usr/bin/env bash
# Deploy only Studio. Never call the v1 deploy script from this directory.
set -euo pipefail
cd "$(dirname "$0")/../.."
host=${STUDIO_NAS:-archon@10.0.1.2}
rev=$(git rev-parse HEAD)
test "$(git branch --show-current)" = v2
test -z "$(git status --porcelain -- studio)"
test "$(git ls-remote origin refs/heads/v2 | cut -f1)" = "$rev"
ssh -o BatchMode=yes "$host" "set -eu; sudo -n install -d -m 700 -o archon -g users /opt/magicpanel-v2; mkdir -p '/opt/magicpanel-v2/releases/$rev'"
git archive "$rev:studio" | ssh -o BatchMode=yes "$host" "tar xf - -C '/opt/magicpanel-v2/releases/$rev'"
scope=${STUDIO_DEPLOY_SCOPE:-studio}
case "$scope" in studio|stack) ;; *) echo '未知发布范围' >&2; exit 1;; esac
ssh -o BatchMode=yes "$host" "bash -s -- '$rev' '$scope'" <<'NAS'
set -euo pipefail
umask 077
base=/opt/magicpanel-v2
rev=$1
cd "$base/releases/$rev"
exec 9>"$base/deploy.lock"
flock -n 9 || { echo '已有 v2 部署任务'; exit 1; }
state="$base/state"
previous=$(readlink -f "$base/current" 2>/dev/null || :)
mkdir -p "$state"
# Keep host-only secrets and state outside every source archive.
if ! test -x "$base/core/mihomo"; then
  echo "缺少 /opt/magicpanel-v2/core/mihomo 和地理数据，请放入已验证的核心包" >&2
  exit 1
fi
touch "$base/minimax.key"
chmod 600 "$base/minimax.key"
printf 'REVISION=%s\nSTUDIO_STATE_DIR=%s\nSTUDIO_AI_KEY=%s\n' "$rev" "$state" "$base/minimax.key" > .env
docker compose config --quiet
docker compose build studio
# This test uses ephemeral credentials, two loopback endpoints and no state volume.
docker run --rm --network none --read-only --tmpfs /tmp -v "$base/core:/opt/studio-core:ro" "magicpanel-studio:$rev" python -m studio.check_hy2_auth /opt/studio-core/mihomo
resume_old() {
  if test -n "$previous" && test -f "$previous/.env"; then
    (cd "$previous" && docker compose up -d --no-deps --no-build --wait --wait-timeout 80 studio) >&2 || echo '旧 v2 镜像恢复失败' >&2
  fi
}
if ! test -s "$state/studio.sqlite3"; then
  bootstrap_pass="$base/initial-admin-password"
  if ! test -s "$bootstrap_pass"; then python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$bootstrap_pass"; fi
  docker compose run --rm -T --no-deps studio python -m studio.init --admin admin < "$bootstrap_pass"
else
  # Preserve a verified pair before migrations. Paths and keys never leave this host.
  snapdir="$base/recovery"
  mkdir -p "$snapdir"
  dst="$snapdir/$(date -u +%Y%m%dT%H%M%SZ)-${rev:0:12}"
  docker run --rm --network none --read-only --tmpfs /tmp --user "$(id -u):$(id -g)" \
    -v "$state:/state" -v "$snapdir:/recovery" "magicpanel-studio:$rev" \
    python -m studio.recovery /state "/recovery/$(basename "$dst")"
  # Verify the existing published feeds separately from compilation of the current draft.
  if test -n "$previous" && test -f "$previous/.env"; then
    old_cid=$(cd "$previous" && docker compose ps -q studio)
    test -n "$old_cid"
    old_image=$(docker inspect --format '{{.Image}}' "$old_cid")
    bash ops/verify-replay.sh "$old_image" "magicpanel-studio:$rev" "$dst"
  fi
  # Build every output from the isolated recovery copy. Fail before changing the running service.
  docker run --rm -i --network none --read-only --tmpfs /tmp --user "$(id -u):$(id -g)" \
    -e STUDIO_DATA=/tmp/check -e STUDIO_REQUIRE_CORE=1 -v "$base/core:/opt/studio-core:ro" \
    -v "$dst:/recovery:ro" "magicpanel-studio:$rev" python - <<'CANDIDATE'
from pathlib import Path
from studio import store as s, recovery, operations
recovery.snapshot(Path("/recovery"),s.ROOT);s.init()
with s.tx(True) as c:
    rev=c.execute("SELECT revision FROM draft").fetchone()[0]
    print(operations.candidate(c,rev))
CANDIDATE
  docker compose run --rm -T --no-deps studio python -m studio.platform_upgrade </dev/null
fi
services=()
if test "$2" = studio; then services=(--no-deps studio); fi
if ! docker compose up -d --no-build --wait --wait-timeout 80 "${services[@]}" </dev/null || ! curl -fsS --max-time 5 http://127.0.0.1:47102/healthz; then
  trap - ERR
  resume_old
  exit 1
fi
ln -sfnT "$base/releases/$rev" "$base/current"
trap - ERR
NAS
# Check from a separate SSH session: a helper consuming stdin must never report a partial deploy as success.
ssh -o BatchMode=yes "$host" "bash -s -- '$rev'" <<'VERIFY'
set -eu
cd /opt/magicpanel-v2/current
test "$(basename "$(pwd -P)")" = "$1"
cid=$(docker compose ps -q studio)
test -n "$cid"
test "$(docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$cid")" = "$1"
test "$(docker inspect --format '{{.State.Health.Status}}' "$cid")" = healthy
VERIFY
