#!/usr/bin/env bash
# A fleet log line starts jq and flock, and nothing else: the time, the
# version, the folder check and the log's size are the shell's own. Every script logs, some at
# each step of a loop.
# Run: bash fleet/test_forks_flog.sh
set -uo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$root/fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf -- "${work:?}"' EXIT
STRACE=${STRACE:-strace}
if ! command -v "$STRACE" >/dev/null 2>&1; then
  [[ -n ${CI:-} ]] && { echo "FAIL: strace missing ($STRACE)"; exit 1; }
  echo "SKIP: no strace ($STRACE)"
  exit 0
fi

export FLEET_STATE=$work/state KLEPSYDRA_DIR=$work/k FLEET_TARGET=fleet::test
unset FLEET_LOG TRACEPARENT
# counts N: "processes: programs" of N calls after the first, which makes the log's
# folder. A shell with "mark" as its argument stands before them in the trace.
counts() {
  # shellcheck disable=SC2016 # expanded by the traced shell
  "$STRACE" -f -qq -e trace=clone,clone3,fork,vfork,execve -e signal=none -o "$work/trace" \
    bash -c '. "$1/fleet/lib.sh"; flog INFO first; "$BASH" -c : mark
      for ((i = 0; i < $2; i++)); do flog INFO "a line" pane=%7 name=agent tokens:=5; done' _ "$root" "$1" >/dev/null 2>&1 ||
    { echo "strace or the calls failed"; return; }
  awk -v programs="$work/programs" '/execve\(.*"mark"\]/ { on = 1; next }
    !on { next }
    / (clone|clone3|fork|vfork)\(/ { n++ }
    /execve\("/ && !/ENOENT/ { split($0, p, "\""); sub(/.*\//, "", p[2]); print p[2] >programs }
    END { print n + 0 }' "$work/trace" >"$work/n"
  printf '%s: %s' "$(<"$work/n")" "$(sort "$work/programs" | uniq -c | awk '{ printf "%s%s %s", (NR > 1 ? ", " : ""), $1, $2 }')"
}

# The processes counts traced, one a line: what each ran, and what the one that started it was running.
started() {
  awk '/execve\(.*"mark"\]/ { on = 1 }
    /execve\("/ && !/ENOENT/ { split($0, p, "\""); sub(/.*\//, "", p[2]); ran[$1] = ran[$1] " " p[2]; now[$1] = p[2] }
    / (clone|clone3|fork|vfork)(\(| resumed).* = [0-9]+$/ {
      now[$NF] = now[$1] " subshell"
      if (on) { kid[++n] = $NF; by[$NF] = now[$1] } }
    END { for (i = 1; i <= n; i++) print by[kid[i]] " started:" (ran[kid[i]] == "" ? " a subshell that runs no program" : ran[kid[i]]) }' "$work/trace"
}

got=$(counts 3) want="9: 3 flock, 3 jq"
if [[ $got != "$want" ]]; then
  printf '  FAIL a line in the fleet log starts more than it needs\n       want: %s\n       got:  %s\n' "$want" "$got"
  names=$(started)
  printf '       %s\n' "${names//$'\n'/$'\n'       }"
  [[ -z ${GITHUB_ACTIONS:-} ]] || printf '::error file=fleet/test_forks_flog.sh,title=a log line starts more than it needs::want %s%%0Agot %s%%0A%s\n' "$want" "$got" "${names//$'\n'/%0A}"
  exit 1
fi
[[ $(wc -l <"$FLEET_STATE/log/fleet.log") == 4 ]] || { echo "  FAIL the four lines are not in the log"; exit 1; }
echo "  ok   a line costs three processes: jq, flock and the shell that holds the lock"
