#!/usr/bin/env bash
# Deploy only Studio. Never call the v1 deploy script from this directory.
set -euo pipefail
cd "$(dirname "$0")/../.."
host=${STUDIO_NAS:-archon@10.0.1.2}
rev=$(git rev-parse HEAD)
test "$(git branch --show-current)" = v2
test -z "$(git status --porcelain -- studio)"
test "$(git ls-remote origin refs/heads/v2 | cut -f1)" = "$rev"
scope=${STUDIO_DEPLOY_SCOPE:-studio}
case "$scope" in studio|stack) ;; *) echo '未知发布范围' >&2; exit 1;; esac
bundle=$(ssh -o BatchMode=yes "$host" 'set -eu; umask 077; sudo -n install -d -m 700 -o archon -g users /opt/magicpanel-v2; mktemp /opt/magicpanel-v2/.release.XXXXXXXX')
[[ "$bundle" =~ ^/opt/magicpanel-v2/\.release\.[A-Za-z0-9]+$ ]]
trap 'ssh -o BatchMode=yes "$host" "rm -f -- $bundle"' EXIT
git archive "$rev:studio" | ssh -o BatchMode=yes "$host" "cat > '$bundle'"
ssh -o BatchMode=yes "$host" "bash -s -- '$rev' '$scope' '$bundle'" <<'NAS'
set -euo pipefail
umask 077
base=/opt/magicpanel-v2
rev=$1
exec 9>"$base/deploy.lock"
flock -n 9 || { echo '已有 v2 部署任务'; exit 1; }
if [[ -e "$base/state/.deploy-hold" ]]; then echo '上次维护未结束，请先核对恢复记录。' >&2; exit 1; fi
if [[ -L "$base/current" && "$(realpath -e "$base/current")" = "$base/releases/$rev" ]]; then
  cd "$base/current"
  cid=$(docker compose ps -q studio)
  side=$(docker compose ps -q subconverter-extended)
  [[ "$(docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$cid")" = "$rev" ]]
  [[ "$(docker inspect --format '{{.State.Health.Status}}' "$cid")" = healthy && "$(docker inspect --format '{{.State.Health.Status}}' "$side")" = healthy ]]
  echo '该提交已部署且服务健康。'; exit 0
fi
mkdir -p "$base/releases/$rev" "$base/state"
cd "$base/releases/$rev"
tar xf "$3" -C .
test -x "$base/core/mihomo" || { echo '缺少已验证的 Mihomo 核心。' >&2; exit 1; }
touch "$base/minimax.key"; chmod 600 "$base/minimax.key"
printf 'REVISION=%s\nSTUDIO_STATE_DIR=%s\nSTUDIO_AI_KEY=%s\n' "$rev" "$base/state" "$base/minimax.key" > .env
docker compose config --quiet
docker compose build studio
docker run --rm --network none --read-only --tmpfs /tmp -v "$base/core:/opt/studio-core:ro" "magicpanel-studio:$rev" python -m studio.check_hy2_auth /opt/studio-core/mihomo
bash ops/cutover.sh "$base" "$rev" "$2" http://127.0.0.1:47102/healthz </dev/null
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
