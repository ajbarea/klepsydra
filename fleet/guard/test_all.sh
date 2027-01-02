#!/bin/bash
# test_all.sh [checks | mutants K/N]: the fleet guard's whole suite, as `make test-guard`
# runs it in a slot of the heavy pool, or one part of it, as CI's parallel guard jobs do
# (scripts/ci-gate-guard.sh names the parts).
#   checks       the case table, the agent card (each command it promises passes), five
#                differential seeds against bash, the path differential (where each write
#                lands, against bash), the sed differential
#                (sed's reading against the sed installed), the poll differential (which
#                loops read one PR again, against bash), the readings differential (what it reads as
#                harmless awk, bash and Python, against the programs) and the superset sweep
#   mutants K/N  every Nth mutant from the Kth: the N parts together are every mutant
# Four processes at once either way.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")

checks() {
  local -a cmds=("test_guard.py --superset" "test_guard.py" "test_agent_card.py")
  local seed i rc=0 out
  for seed in 709 2 3 4242 90517; do cmds+=("test_differential.py 1500 $seed"); done
  cmds+=("test_paths.py")
  for seed in 808 1 2; do cmds+=("test_sed.py 2500 $seed"); done
  for seed in 919 1 2; do cmds+=("test_polls.py 600 $seed"); done
  for seed in 1277 1 2; do cmds+=("test_readings.py 300 $seed"); done
  out=$(mktemp -d)
  # Each check leaves its output and, last, its exit status: one with no status never finished.
  # shellcheck disable=SC2016 # the inner shell expands them
  for i in "${!cmds[@]}"; do printf '%s\0%s\0' "$i" "${cmds[i]}"; done |
    xargs -0 -n 2 -P 4 bash -c 'read -ra a <<<"$3"
      python3 -I "$1/${a[0]}" "${a[@]:1}" >"$0/$2.out" 2>&1; echo $? >"$0/$2.rc"' "$out" "$here" || rc=1
  for i in "${!cmds[@]}"; do
    echo "== ${cmds[i]}"
    cat -- "$out/$i.out" || :
    [[ $(cat -- "$out/$i.rc" 2>/dev/null) == 0 ]] || { echo "FAILED: ${cmds[i]}"; rc=1; }
  done
  rm -rf -- "${out:?}"
  return "$rc"
}

case ${1:-all} in
  all)
    checks
    python3 -I "$here/test_guard.py" --mutate
    ;;
  checks) checks ;;
  mutants) GUARD_MUTANT_PART=${2:?mutants takes K/N} python3 -I "$here/test_guard.py" --mutate ;;
  *) echo "test_all.sh: no part ${1@Q}; checks, or mutants K/N" >&2; exit 2 ;;
esac
