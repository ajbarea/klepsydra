#!/usr/bin/env bash
# scripts/ci-gate-shellcheck.sh: make pre-push's shell lint: the changed files among the ones
# `make shellcheck` reads (CI_GATE_CHANGED_FILE names the list `ci_gate.py changed` prints), and
# the ones that source a changed file, through others too: ShellCheck reads both files' names
# together, so an array new in fleet/lib.sh is a warning in a script with a string of that name
# (#856). A sourced file is the one a `# shellcheck source=` line or a plain path names.
# FLEET_HEAVY_HELD=1 makes the runner check without dataflow analysis, about 350 MiB and no
# heavy slot. CI's required Shell lint checks every file in full, with the dataflow checks and
# SC2086 (scripts/shellcheck.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/ci-gate-changed.sh
listed=$(make --no-print-directory -s shell-files)
mapfile -t listed <<<"$listed"
# shellcheck disable=SC2016  # awk's own variables
hit=$(awk '
  FILENAME == ARGV[1] { hit[$0]; next }
  FNR == 1 { file[++files] = FILENAME }
  match($0, /# shellcheck source=[^ ]+/) { to[++n] = substr($0, RSTART + 20, RLENGTH - 20); from[n] = FILENAME }
  $1 == "." || $1 == "source" { to[++n] = $2; from[n] = FILENAME }
  END {
    do {
      grew = 0
      for (i = 1; i <= n; i++) if (to[i] in hit && !(from[i] in hit)) { hit[from[i]]; grew = 1 }
    } while (grew)
    for (i = 1; i <= files; i++) if (file[i] in hit) print file[i]
  }' "$CI_GATE_CHANGED_FILE" "${listed[@]}")
if [[ -z $hit ]]; then
  echo "no changed file is one make shellcheck reads; CI lints them all"
  exit 0
fi
mapfile -t files <<<"$hit"
echo "changed shell files and the ones that source them: ${files[*]}"
lint() { FLEET_HEAVY_HELD=1 bash scripts/shellcheck.sh -x "$@"; }
# Two halves side by side: 33 files for a change to fleet/lib.sh took 75 s in one run (12-28).
halves=([0]="" [1]="")
for i in "${!files[@]}"; do halves[i % 2]+="${files[i]}"$'\n'; done
mapfile -t one <<<"${halves[0]%$'\n'}"
rc=0
if [[ -z ${halves[1]} ]]; then
  lint "${one[@]}" || rc=$?
  exit "$rc"
fi
mapfile -t two <<<"${halves[1]%$'\n'}"
exec 3< <(lint "${two[@]}" 2>&1 && echo "rc=0" || echo "rc=$?")
lint "${one[@]}" || rc=$?
other=$(cat <&3)
printf '%s\n' "${other%rc=*}"
[[ ${other##*rc=} == 0 ]] || rc=${other##*rc=}
exit "$rc"
