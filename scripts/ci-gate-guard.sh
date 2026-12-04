#!/usr/bin/env bash
# scripts/ci-gate-guard.sh: make pre-push's counterpart of CI's fleet guard job (#739, #709):
# the whole suite when a changed file (CI_GATE_CHANGED, one a line, deletions included)
# matches fleet/guard/full-suite-paths.re, the pattern CI's step reads; the case table otherwise.
set -euo pipefail
cd "$(dirname "$0")/.."
if printf '%s\n' "${CI_GATE_CHANGED:-}" | grep -qE -f fleet/guard/full-suite-paths.re; then
  echo "the change reaches the guard's whole suite"
  make --no-print-directory test-guard
else
  python3 -I fleet/guard/test_guard.py
fi
