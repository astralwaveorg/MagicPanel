#!/usr/bin/env bash
# Launch a fresh loopback-only fixture. No production sessions, subscriptions or GitHub writes.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
py=${STUDIO_TEST_PYTHON:-python3}
staging=$(mktemp -d)
export STUDIO_DATA="$staging/data" STUDIO_WEB="$PWD/studio/client/dist"
port=$("$py" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
export STUDIO_ORIGIN="http://127.0.0.1:$port" STUDIO_QA_ORIGIN="http://127.0.0.1:$port"
export STUDIO_QA_PASSWORD
STUDIO_QA_PASSWORD=$("$py" -c 'import secrets;print(secrets.token_urlsafe(24))')
"$py" -m studio.init --admin review <<<"$STUDIO_QA_PASSWORD"
"$py" -m uvicorn studio.api:app --host 127.0.0.1 --port "$port" --no-access-log >"$staging/app.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; rm -rf -- "$staging"' EXIT
curl -fsS --retry 12 --retry-connrefused --retry-delay 1 "$STUDIO_ORIGIN/healthz" >/dev/null
node studio/tests/browser-workspace.cjs
