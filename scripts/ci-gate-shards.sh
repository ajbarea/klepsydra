#!/usr/bin/env bash
# scripts/ci-gate-shards.sh: make pre-push's counterpart of CI's fleet shards:
# the shards the changed files reach (CI_GATE_CHANGED_FILE names the list `ci_gate.py changed`
# prints, deletions included, as CI's shard pick reads it), each as make test-fleet runs it.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/ci-gate-changed.sh
shards=$(bash scripts/split-fleet-suite.sh --select <"$CI_GATE_CHANGED_FILE")
mapfile -t list < <(jq -r '.[]' <<<"$shards")
if (( ${#list[@]} == 0 )); then
  echo "no fleet shard reaches this change"
  exit 0
fi
echo "fleet shards this change reaches: ${list[*]}"
# A shard that passed on this exact tree (CI_GATE_TREE) and tools (CI_GATE_TOOLS) is not run again, so a gate run
# stopped midway (a command time limit) resumes at the next shard; ci_gate.py prunes these.
# make pre-push's --no-cache (CI_GATE_NO_CACHE) runs every shard again.
done_dir=
if [[ -n ${CI_GATE_TREE:-} ]]; then
  done_dir="$(git rev-parse --path-format=absolute --git-common-dir)/ci-gate/shards"
  mkdir -p "$done_dir"
fi
# The tree `git add -A` would commit now, through a scratch index, as ci_gate.py reads it.
tree_now() {
  local idx
  idx=$(mktemp) || return 1
  cp -- "$(git rev-parse --path-format=absolute --git-path index)" "$idx" 2>/dev/null || : >"$idx"
  GIT_INDEX_FILE=$idx git add -A -- . && GIT_INDEX_FILE=$idx git write-tree
  local rc=$?
  rm -f -- "${idx:?}"
  return "$rc"
}
key=${CI_GATE_TREE:-}-${CI_GATE_TOOLS:-}
rc=0
for s in "${list[@]}"; do
  if [[ -n $done_dir && -z ${CI_GATE_NO_CACHE:-} && -e $done_dir/$key-$s ]]; then
    echo "== shard $s: passed before on this tree"
    continue
  fi
  echo "== shard $s"
  if make --no-print-directory test-fleet FLEET_SHARD="$s"; then
    # Recorded only while the tree is the one the gate measured.
    if [[ -n $done_dir && $(tree_now) == "$CI_GATE_TREE" ]]; then : >"$done_dir/$key-$s"; fi
  else
    rc=1
  fi
done
exit "$rc"
