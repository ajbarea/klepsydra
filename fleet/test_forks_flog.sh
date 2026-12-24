#!/usr/bin/env bash
# A fleet log line starts jq and flock, and nothing else: the time, the
# version, the folder check and the log's size are the shell's own. Every script logs, some at
# each step of a loop.
# Run: bash fleet/test_forks_flog.sh
set -uo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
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

got=$(counts 3) want="9: 3 flock, 3 jq"
if [[ $got != "$want" ]]; then
  printf '  FAIL a line in the fleet log starts more than it needs\n       want: %s\n       got:  %s\n' "$want" "$got"
  exit 1
fi
[[ $(wc -l <"$FLEET_STATE/log/fleet.log") == 4 ]] || { echo "  FAIL the four lines are not in the log"; exit 1; }
echo "  ok   a line costs three processes: jq, flock and the shell that holds the lock"
