#!/usr/bin/env bash
# scripts/ci-gate-shellcheck.sh FILE...: make pre-push's shell lint (#739). CI lints every file
# together with -x, so a change to a sourced file (fleet/lib.sh) can break a file that sources
# it: the changed files, and every file of CI's list (make shell-files) that sources one of
# them through a `# shellcheck source=` directive, followed to a fixed point.
set -euo pipefail
cd "$(dirname "$0")/.."
(( $# )) || { echo "no shell file changed"; exit 0; }
declare -A pick=()
for f in "$@"; do pick[$f]=1; done
mapfile -t all < <(make -s --no-print-directory shell-files)
declare -A srcs=()
for f in "${all[@]}"; do
  srcs[$f]=$(grep -oE '# *shellcheck +source=[^ ]+' -- "$f" 2>/dev/null | sed 's/.*source=//' | tr '\n' ' ' || true)
done
grew=1
while (( grew )); do
  grew=0
  for f in "${all[@]}"; do
    [[ -z ${pick[$f]:-} ]] || continue
    for s in ${srcs[$f]}; do
      if [[ -n ${pick[$s]:-} ]]; then pick[$f]=1; grew=1; break; fi
    done
  done
done
mapfile -t files < <(printf '%s\n' "${!pick[@]}" | sort)
echo "shell lint over ${#files[@]} file(s): the changed ones and those that source them"
exec bash scripts/shellcheck.sh -x "${files[@]}"
