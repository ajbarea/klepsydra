#!/usr/bin/env bash
# scripts/ci-gate-shards.sh: make pre-push's counterpart of CI's fleet shards (#739, #547):
# the shards the changed files reach (CI_GATE_CHANGED_FILE names the list `ci_gate.py changed`
# prints, deletions included, as CI's shard pick reads it), each as make test-fleet runs it.
set -euo pipefail
cd "$(dirname "$0")/.."
shards=$(bash scripts/split-fleet-suite.sh --select < "${CI_GATE_CHANGED_FILE:?names the changed-file list}")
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
