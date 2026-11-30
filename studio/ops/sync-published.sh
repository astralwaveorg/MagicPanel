#!/usr/bin/env bash
# Execute on the NAS. Credentials travel only over a private pipe between the two containers.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9>/opt/magicpanel-v2/deploy.lock
flock -n 9 || { echo '有其他部署或同步在运行'; exit 1; }
test ! -e /opt/magicpanel-v2/state/.deploy-hold
if [[ "${1-}" = --follow ]]; then
    read -r revision active imported published picked generation < <(docker compose exec -T studio python -c '
from studio import store as s
with s.tx() as c:
    rev,w=s.workspace(c);live=c.execute("SELECT r.id,r.revision FROM live l JOIN releases r ON r.id=l.release").fetchone()
    print(rev,live[0],w.get("origin_build",0),live[1],w.get("launch_revision",0),w.get("workspace_generation",0))')
    [[ "$generation" != 3 ]] || exit 0  # Independent workspace; no legacy baseline to follow.
    latest=$(docker exec magicpanel python -c '
import sqlite3
with sqlite3.connect("file:/app/data/magicpanel.db?mode=ro",uri=True) as c:print(c.execute("SELECT id FROM builds WHERE status=? ORDER BY status_updated_at DESC LIMIT 1",("PRODUCTION",)).fetchone()[0])')
    [[ "$latest" != "$imported" ]] || exit 0
    [[ "$revision" = "$picked" && "$revision" = "$published" ]] || { echo 'Studio 有独立草稿或已回退，保留现有配置。' >&2; exit 1; }
    set -- --revision "$revision" --release "$active"
fi
docker exec -i magicpanel python - < ops/export_published.py | docker compose exec -T studio python -m studio.launch_baseline "$@"
