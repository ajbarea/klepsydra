#!/usr/bin/env bash
# scripts/ci-gate-shellcheck.sh: make pre-push's shell lint: the changed files among the ones
# `make shellcheck` reads (CI_GATE_CHANGED_FILE names the list `ci_gate.py changed` prints).
# FLEET_HEAVY_HELD=1 makes the runner check without dataflow analysis, about 350 MiB and no
# heavy slot. CI's required Shell lint checks every file in full: the files that source a
# changed one, and the dataflow checks and SC2086 (scripts/shellcheck.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
changed=${CI_GATE_CHANGED_FILE:?names the changed-file list}
listed=$(make --no-print-directory -s shell-files)
rc=0
hit=$(grep -Fxf "$changed" <<<"$listed") || rc=$?
(( rc < 2 )) || exit "$rc" # grep could not read the list
mapfile -t files < <([[ -z $hit ]] || printf '%s\n' "$hit")
if (( ${#files[@]} == 0 )); then
  echo "no changed file is one make shellcheck reads; CI lints them all"
  exit 0
fi
echo "changed shell files: ${files[*]}"
FLEET_HEAVY_HELD=1 bash scripts/shellcheck.sh -x "${files[@]}"
