#!/usr/bin/env bash
# scripts/ci-gate-guard.sh: the fleet guard's tests for a change (#739, #709), as CI's guard job
# and make pre-push both run them: the whole suite when a changed file (CI_GATE_CHANGED, one a
# line) matches fleet/guard/full-suite-paths.re, the case table otherwise.
set -euo pipefail
cd "$(dirname "$0")/.."
rc=0
# a here-string, not a pipe: grep -q leaves at its first match, and a long list's writer would
# then die of SIGPIPE, which pipefail reports as a failure
grep -qE -f fleet/guard/full-suite-paths.re <<<"${CI_GATE_CHANGED:-}" || rc=$?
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
