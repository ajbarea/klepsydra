#!/usr/bin/env bash
# scripts/ci-gate-docs.sh --list | --plan | --hide: the documents, which most suites never open. A pull request that
# changes nothing else skips CI's jobs that hide them (ci.yml, `docs`); main and the nightly run skip none.
#   --list   their names, one a line; one that ends in / is a folder
#   --plan   true when every changed file is one of them (CI_GATE_CHANGED_FILE names the list
#            `ci_gate.py changed` prints); false when any is not, or none changed
#   --hide   takes them out of CI's checkout, so a test in such a job that opens one fails in the pull request
#            that adds it. One that only searches (git grep, a glob) finds fewer files and says nothing: a
#            test of the documents belongs in the job `test`, or in a shard of DOCS_SHARDS
set -euo pipefail
cd "$(dirname "$0")/.."
docs=(docs/ README.md ROADMAP.md IMPL.md AGENTS.md src/AGENTS.md .claude/skill-context.md)

case ${1:-} in
  --list) printf '%s\n' "${docs[@]}" ;;
  --plan)
    . scripts/ci-gate-changed.sh
    only=false
    while IFS= read -r f; do
      [[ -n $f ]] || continue
      only=true
      for d in "${docs[@]}"; do
        if [[ $f == "$d" || ($d == */ && $f == "$d"*) ]]; then continue 2; fi
      done
      only=false
      break
    done <"$CI_GATE_CHANGED_FILE"
    echo "$only"
    ;;
  --hide)
    [[ ${GITHUB_ACTIONS:-} == true ]] || { echo "ci-gate-docs: --hide is for CI's own checkout" >&2; exit 2; }
    git sparse-checkout set --no-cone '/*' "${docs[@]/#/!/}"
    echo "ci-gate-docs: not in this checkout from here on: ${docs[*]}"
    ;;
  *) echo "ci-gate-docs: --list, --plan or --hide, not ${1@Q}" >&2; exit 2 ;;
esac
