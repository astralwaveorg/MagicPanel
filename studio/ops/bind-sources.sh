#!/usr/bin/env bash
# Backfill metadata only. No upstream fetch, draft update or publication.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>/opt/magicpanel-v2/deploy.lock
flock -n 9 || { echo '正在部署或同步'; exit 1; }
build=$(docker compose exec -T studio python -c 'from studio import store as s
with s.tx() as c:print(int(s.workspace(c)[1]["origin_build"]))')
[[ "$build" =~ ^[0-9]+$ ]]
docker exec -i magicpanel python - --index "$build" <ops/export_published.py | docker compose exec -T studio python -m studio.source_index
