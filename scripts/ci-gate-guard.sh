#!/usr/bin/env bash
# scripts/ci-gate-guard.sh [--plan | --fast | PART]: the fleet guard's tests for a change. The
# whole suite when a changed file (CI_GATE_CHANGED_FILE names the list `ci_gate.py changed`
# prints) matches fleet/guard/full-suite-paths.re, the case table otherwise.
#   (none)  the tests the change calls for, in one go (make pre-push FULL=1)
#   --plan  their parts as a JSON list, for CI's job matrix; with no list, the whole suite's
#   PART    one part of that list
#   --fast  make pre-push: the agent card, the case table and whether each mutant's text is current, when the
#           change reaches the whole suite; CI runs the rest
set -euo pipefail
cd "$(dirname "$0")/.."
# The mutants take about 44 minutes on a runner's four processors (12-28), so in this many jobs each ends
# before CI's other long ones.
mutant_parts=10
whole=(checks)
for i in $(seq "$mutant_parts"); do whole+=("mutants $i/$mutant_parts"); done

reached() {
  local rc=0
  . scripts/ci-gate-changed.sh
  grep -qE -f fleet/guard/full-suite-paths.re -- "$CI_GATE_CHANGED_FILE" || rc=$?
  if (( rc > 1 )); then
    echo "ci-gate-guard: grep could not read fleet/guard/full-suite-paths.re (exit $rc)" >&2
    exit 2
  fi
  return "$rc"
}

case ${1:-} in
  "")
    if reached; then
      echo "the change reaches the guard's whole suite"
      make --no-print-directory test-guard
    else
      python3 -I fleet/guard/test_guard.py
    fi
    ;;
  --plan)
    if [[ -z ${CI_GATE_CHANGED_FILE:-} ]] || reached; then
      jq -cn '$ARGS.positional' --args "${whole[@]}"
    else
      echo '["cases"]'
    fi
    ;;
  --fast)
    if reached; then
      python3 -I fleet/guard/test_agent_card.py
      GUARD_MUTANT_TEXTS_ONLY=1 python3 -I fleet/guard/test_guard.py --mutate
    else
      echo "the change reaches none of the guard's files; CI runs its case table"
    fi
    ;;
  cases) python3 -I fleet/guard/test_guard.py ;;
  checks) bash fleet/guard/test_all.sh checks ;;
  "mutants "*) bash fleet/guard/test_all.sh mutants "${1#mutants }" ;;
  *) echo "ci-gate-guard: no part ${1@Q}" >&2; exit 2 ;;
esac
