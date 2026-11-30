#!/usr/bin/env bash
# Launch fresh loopback-only fixtures, one per viewport, so the cold-start contract is
# exercised from an empty workspace at every width. No production sessions, subscriptions
# or GitHub writes.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
py=${STUDIO_TEST_PYTHON:-python3}
pid=
staging=
cleanup(){
  if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; fi
  if [ -n "$staging" ]; then rm -rf -- "$staging"; fi
}
trap cleanup EXIT
cases="${STUDIO_QA_WIDTHS:-320 390 768 1366} onboard-direct onboard-proxy onboard-split"
for scenario in ${STUDIO_QA_CASES:-$cases}; do
  staging=$(mktemp -d)
  export STUDIO_DATA="$staging/data" STUDIO_WEB="$PWD/studio/client/dist"
  port=$("$py" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
  export STUDIO_ORIGIN="http://127.0.0.1:$port" STUDIO_QA_ORIGIN="http://127.0.0.1:$port"
  export STUDIO_QA_PASSWORD
  STUDIO_QA_PASSWORD=$("$py" -c 'import secrets;print(secrets.token_urlsafe(24))')
  "$py" -m studio.init --admin review <<<"$STUDIO_QA_PASSWORD"
  "$py" -m uvicorn studio.tests.browser_fixture:app --host 127.0.0.1 --port "$port" --no-access-log >"$staging/app.log" 2>&1 &
  pid=$!
  curl -fsS --retry 12 --retry-connrefused --retry-delay 1 "$STUDIO_ORIGIN/healthz" >/dev/null
  case "$scenario" in
    onboard-*) STUDIO_QA_MODE="${scenario#onboard-}" node studio/tests/browser-onboard.cjs ;;
    *) STUDIO_QA_WIDTH="$scenario" node studio/tests/browser-workspace.cjs ;;
  esac
  kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; pid=
  rm -rf -- "$staging"; staging=
done
