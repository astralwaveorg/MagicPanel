#!/usr/bin/env bash
# Build the committed Studio revision and run its delivery tests without mounting live state.
set -euo pipefail
cd "$(dirname "$0")/../.."
rev=$(git rev-parse HEAD)
test "$(git branch --show-current)" = v2
test -z "$(git status --porcelain -- studio)"
host=${STUDIO_NAS:-archon@10.0.1.2}
stage=$(ssh -o BatchMode=yes "$host" 'umask 077; mktemp -d /opt/magicpanel-v2/.image.XXXXXXXX')
[[ "$stage" =~ ^/opt/magicpanel-v2/\.image\.[A-Za-z0-9]+$ ]]
trap 'ssh -o BatchMode=yes "$host" "rm -rf -- $stage"' EXIT
git archive "$rev:studio" | ssh -o BatchMode=yes "$host" "tar xf - -C $stage"
ssh -o BatchMode=yes "$host" "bash -s -- '$rev' '$stage'" <<'CHECK'
set -euo pipefail
cd "$2"
image="magicpanel-studio:$1"
docker build --build-arg "REVISION=$1" -t "$image" .
test "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$1"
sandbox=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -e STUDIO_REQUIRE_CORE=1 -v /opt/magicpanel-v2/core:/opt/studio-core:ro)
docker run "${sandbox[@]}" "$image" python -m studio.qualify
docker run "${sandbox[@]}" "$image" python -m studio.check_hy2_auth /opt/studio-core/mihomo
docker run "${sandbox[@]}" -i "$image" python - <<'ASSETS'
from pathlib import Path
from html.parser import HTMLParser
root=Path("/srv/studio/web")
class Links(HTMLParser):
    def handle_starttag(self,tag,attrs):
        for k,v in attrs:
            if k in ("href","src") and v and v.startswith("/"):
                assert (root/v.lstrip("/")).is_file(),v
html=(root/"index.html").read_text()
Links().feed(html)
for name in ("favicon.ico","favicon.svg","apple-touch-icon.png"):assert (root/name).stat().st_size>0
print("Application bundle and browser icons present")
ASSETS
docker image inspect "$image" --format 'Verified image {{.Id}} revision {{index .Config.Labels "org.opencontainers.image.revision"}}'
CHECK
