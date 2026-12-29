# shellcheck shell=bash
# scripts/cpu-ms.sh, sourced by tests that limit what a piece of code costs: cpu_ms sets
# REPLY to the milliseconds of processor time this shell and the children it has waited for
# have used. Unlike the clock, it leaves out the time spent waiting for a processor, so a
# limit holds on a busy machine (make pre-push runs several suites at once). It does not
# see a sleep: a check that something does not wait still needs the clock.
cpu_ms() {
  local f u s x
  f=$(mktemp) || return
  # Not $(times), which would time the subshell. A full disk leaves an empty file.
  times >"$f" 2>/dev/null
  [[ -s $f ]] || { rm -f -- "${f:?}"; return 1; }
  REPLY=0
  while read -r u s; do
    for x in "$u" "$s"; do # 1m2.345s
      s=${x#*m}
      REPLY=$((REPLY + 10#${x%m*} * 60000 + 10#${s//[!0-9]/}))
    done
  done <"$f"
  rm -f -- "${f:?}"
}

# cpu_least N COMMAND...: REPLY is the least processor time of N runs of COMMAND in this
# shell. Other processes can only add to a run's cost (a shared core, a cold cache), so the
# least is the nearest to the code's own: docs.python.org/3/library/timeit.html # research(2026-12)
cpu_least() { # its names carry _cpu: COMMAND runs in this scope and may set any other
  local _cpu_left=$1 _cpu_before _cpu_least=
  shift
  for ((; _cpu_left > 0; _cpu_left--)); do
    cpu_ms || { REPLY=999999999; return 1; } # unmeasured is over every limit
    _cpu_before=$REPLY
    "$@"
    cpu_ms || { REPLY=999999999; return 1; }
    REPLY=$((REPLY - _cpu_before))
    if [[ -z $_cpu_least || $REPLY -lt $_cpu_least ]]; then _cpu_least=$REPLY; fi
  done
  REPLY=$_cpu_least
}
