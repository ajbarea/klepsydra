#!/usr/bin/env bash
# scripts/ci-gate-shards.sh: make pre-push's counterpart of CI's fleet shards (#739, #547):
# the shards the changed files (CI_GATE_FILES, one a line) reach, each as make test-fleet runs it.
set -euo pipefail
cd "$(dirname "$0")/.."
shards=$(printf '%s\n' "${CI_GATE_FILES:-}" | bash scripts/split-fleet-suite.sh --select)
mapfile -t list < <(jq -r '.[]' <<<"$shards")
if (( ${#list[@]} == 0 )); then
  echo "no fleet shard reaches this change"
  exit 0
fi
echo "fleet shards this change reaches: ${list[*]}"
rc=0
for s in "${list[@]}"; do
  echo "== shard $s"
  make --no-print-directory test-fleet FLEET_SHARD="$s" || rc=1
done
exit "$rc"
