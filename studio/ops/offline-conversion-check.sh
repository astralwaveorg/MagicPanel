#!/usr/bin/env bash
# The two images share loopback inside a network-none namespace and never join the deployment stack.
set -euo pipefail
studio_image=${1:?supply a built Studio image}
engine_image=${2:?supply the OmniSub image and digest from compose.yaml}
[[ "$engine_image" == ghcr.io/astralwaveorg/omnisub:*@sha256:* ]]
dir=$(cd "$(dirname "$0")" && pwd)
id=$(docker run -d --network none --cap-drop ALL --security-opt no-new-privileges --log-driver none \
     -e PREF_PATH=/base/pref.example.toml -e SUBCONVERTER_SECURITY_PROFILE=strict -e SUBCONVERTER_ALLOW_PUBLIC_UPLOAD=false "$engine_image")
trap 'docker rm -f "$id" >/dev/null' EXIT
ready=0
for _ in $(seq 1 30); do
  if docker exec "$id" wget -qO /dev/null http://127.0.0.1:25500/healthz; then ready=1; break; fi
  sleep 1
done
test "$ready" = 1
docker run --rm --network "container:$id" --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
    -e STUDIO_CONVERTER=http://127.0.0.1:25500 -e STUDIO_DATA=/tmp/omnisub-proof -e PYTHONPATH=/srv \
    -v "$dir/probe_omnisub.py:/qa/probe.py:ro" "$studio_image" python /qa/probe.py
