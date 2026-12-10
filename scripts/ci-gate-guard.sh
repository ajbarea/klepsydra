#!/usr/bin/env bash
# scripts/ci-gate-guard.sh: the fleet guard's tests for a change (#739, #709), as CI's guard job
# and make pre-push both run them: the whole suite when a changed file (CI_GATE_CHANGED_FILE
# names the list `ci_gate.py changed` prints) matches fleet/guard/full-suite-paths.re, the case
# table otherwise.
set -euo pipefail
cd "$(dirname "$0")/.."
rc=0
grep -qE -f fleet/guard/full-suite-paths.re -- "${CI_GATE_CHANGED_FILE:?names the changed-file list}" || rc=$?
case $rc in
  0)
    echo "the change reaches the guard's whole suite"
    make --no-print-directory test-guard
    ;;
  1) python3 -I fleet/guard/test_guard.py ;;
  *)
    echo "ci-gate-guard: grep could not read fleet/guard/full-suite-paths.re (exit $rc)" >&2
    exit 2
    ;;
esac
