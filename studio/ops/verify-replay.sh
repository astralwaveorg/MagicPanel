#!/usr/bin/env bash
# Host-side: compare the deployed revision, candidate, and restored deployed revision via loopback HTTP.
# Each app boots from a fresh tmpfs copy of the same offline, verified recovery set.
set -euo pipefail
umask 077
previous=${1:?previous Studio image}
candidate=${2:?candidate Studio image}
snapshot=${3:?verified recovery directory}
test -r "$snapshot/studio.sqlite3" && test -r "$snapshot/master.key"
script=$(realpath "$(dirname "$0")/replay_http.py")
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
box=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)"
     --tmpfs /tmp -e PYTHONPATH=/srv -e STUDIO_DATA=/tmp/isolated -v "$script:/qa/replay.py:ro" -v "$snapshot:/recovery:ro")
for phase in baseline candidate restored; do
    image=$previous; migrate=0
    if [[ "$phase" = candidate ]]; then image=$candidate; migrate=1; fi
    docker run "${box[@]}" -e STUDIO_REPLAY_MIGRATE="$migrate" "$image" python /qa/replay.py > "$stage/$phase.json"
    echo "$phase $(cat "$stage/$phase.json")"
done
if ! cmp -s "$stage/baseline.json" "$stage/restored.json"; then echo '恢复演练未能重现原订阅，停止部署。' >&2; exit 1; fi
if ! cmp -s "$stage/baseline.json" "$stage/candidate.json"; then echo '候选程序改变了已发出的订阅响应，停止部署。' >&2; exit 1; fi
echo '完整配置、设备旧地址和资源一致；每种节点清单均符合对应版本的筛选条件。'
