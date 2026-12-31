#!/usr/bin/env bash
# A tmux suite stopped mid-run must not keep the lock it ran under.
# Each suite runs under flock on a private lock and is stopped after a few
# seconds: by TERM, its trap stops its tmux server; by KILL, no trap runs and
# the server outlives it, but holds no descriptor of the lock.
# Run: make test-heavy-lock (it takes the heavy lock)
set -uo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$root/fleet/tests/isolate.sh" && isolate "$work" RUN_S || exit 2 # never this machine's own fleet
# A suite makes its folder here, its tmux sockets inside; one killed by KILL never removes it.
export TMPDIR="$work/t"
# The wall's app folder: a private one, with no history folder until a case makes it.
export KLEPSYDRA_DIR="$work/kd"
unset CLAUDE_CODE_SESSION_ID # set per case
mkdir -p "$TMPDIR"
lock="$work/heavy.lock"
RUN_S=${RUN_S:-6}
servers() { # the process numbers of the tmux servers the suites under $TMPDIR have running
  # Not by socket: a suite's cleanup removes its sockets, whether or not the servers went.
  local p name
  for p in /proc/[0-9]*; do
    { read -r name <"$p/comm"; } 2>/dev/null && [[ $name == "tmux: server" ]] || continue
    grep -qzF "TMUX_TMPDIR=${TMPDIR:?}/" "$p/environ" 2>/dev/null && echo "${p##*/}"
  done
}
stop_servers() { # by socket, so it can only be a suite's own
  local s
  for s in "${TMPDIR:?}"/*/tmux/tmux-*/*; do
    [[ -S $s ]] && tmux -S "$s" kill-server 2>/dev/null
  done
}
cleanup() {
  stop_servers
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
  fi
}

for suite in fleet/test_fleet.sh hooks/test_launch.sh; do
  echo "$suite"
  # A server must be up mid-run, or the stop below proves nothing.
  flock "$lock" timeout -s TERM "$RUN_S" bash "$root/$suite" >/dev/null 2>&1 &
  job=$!
  up=""
  for _ in $(seq 1 $((RUN_S * 10 - 10))); do
    up=$(servers)
    [[ -n $up ]] && break
    sleep 0.1
  done
  check "a tmux server runs while the suite does" "$([[ -n $up ]] && echo yes || echo no)" "yes"
  wait "$job"
  sleep 0.5 # the trap's kill-server
  check "stopped by TERM: its tmux servers are gone" "$(servers)" ""
  check "and the lock is free" "$(flock -n "$lock" true && echo free || echo held)" "free"

  flock "$lock" timeout -s KILL "$RUN_S" bash "$root/$suite" >/dev/null 2>&1
  left=$(servers)
  check "stopped by KILL: a server outlives it (no trap can run)" "$([[ -n $left ]] && echo yes || echo no)" "yes"
  check "yet the lock is free" "$(flock -n "$lock" true && echo free || echo held)" "free"
  stop_servers
done

echo "fleet/heavy.sh (#291 reviews 4 and 5), one slot"
# One slot: the single lock these cases were written for. The pool's own cases follow.
export FLEET_HEAVY_SLOTS=1 FLEET_HEAVY_LOG="$work/heavy-runs.tsv"
# Plenty of memory and no cgroup over it, whatever this machine is doing.
printf 'MemTotal: 16777216 kB\nMemAvailable: 12582912 kB\n' >"$work/mi-legacy"
export FLEET_HEAVY_MEMINFO="$work/mi-legacy" FLEET_HEAVY_CGROUP=/none
hl="$work/heavy-sh.lock"; : >"$hl"
hv() { FLEET_HEAVY_LOCK=$hl "$root/fleet/heavy.sh" "$@"; }
# The pool is full while these run, so a word taken for a command waits in line.
flock "$hl" sleep 60 & full=$!
until ! flock -n "$hl" true; do sleep 0.05; done
for word in --help -h --status -x; do
  got=$(FLEET_HEAVY_LOCK=$hl timeout 5 "$root/fleet/heavy.sh" "$word" 2>&1; echo "exit $?")
  want="exit 2"; [[ $word == --help || $word == -h ]] && want="exit 0"
  check "an option ($word) is answered at once, never run in the pool" "$(grep -c '^usage: fleet heavy COMMAND' <<<"$got") ${got##*$'\n'}" "1 $want"
done
pkill -P "$full"; wait "$full" 2>/dev/null
gone() { # pattern: wait up to 5 s for no process with that exact command line
  for _ in $(seq 50); do pgrep -fx "$1" >/dev/null || { echo gone; return; }; sleep 0.1; done
  echo running; pkill -fx "$1" 2>/dev/null
}
held() { flock -n "$hl" true && echo free || echo held; }
check "a free lock: the command runs, quietly" "$(hv echo ran 2>&1)" "ran"
check "the caller's stdin reaches the command" "$(echo hi | hv cat)" "hi"
flock -o "$hl" sleep 1.5 &
holder=$!
for _ in $(seq 50); do [[ $(held) == held ]] && break; sleep 0.05; done
check "a held lock: it names the run holding it, then runs once the lock is free" \
  "$(hv echo ran 2>&1 | sed -e "s/held by pid $holder\$/held by pid HOLDER/" -e 's/after [0-9]* s$/after N s/')" \
  $'heavy.sh: waiting for '"$hl"$': its one slot is busy: slot 1 held by pid HOLDER\nheavy.sh: running in slot 1 of 1 after N s\nran'
wait "$holder"
# heavy.sh as the holder (its lock is taken by a flock(1) that
# exits, so /proc/locks names no live pid): named, and refused when nested.
FLEET_HEAVY_LOCK=$hl "$root/fleet/heavy.sh" sleep 1.5 &
holder=$!
for _ in $(seq 50); do [[ $(held) == held ]] && break; sleep 0.05; done
check "another heavy.sh holding it: named by its pid and target" "$(hv true 2>&1 | grep -c "slot 1 pid $holder ([^:]*: sleep 1.5, 0 min)")" "1"
wait "$holder"
out=$(timeout 10 env FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c "FLEET_HEAVY_LOCK='$hl' '$root/fleet/heavy.sh' echo ran" 2>&1)
check "heavy.sh inside heavy.sh on the same lock: refused at once" "$? $(grep -c 'already holds' <<<"$out") $(grep -c '^ran$' <<<"$out")" "2 1 0"
ln -sf -- "$hl" "$work/heavy-sh.link"
out=$(timeout 10 flock -o "$hl" bash -c "FLEET_HEAVY_LOCK='$work/heavy-sh.link' '$root/fleet/heavy.sh' echo ran" 2>&1)
check "the same lock through a symlinked name: refused at once" "$? $(grep -c 'already holds' <<<"$out")" "2 1"
# shellcheck disable=SC2016 # expanded by the command's shell
check "the command is told the lock is held, so a make target in it takes no second one" "$(env -u FLEET_HEAVY_HELD FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c 'echo "${FLEET_HEAVY_HELD:-unset}"')" "1"
out=$(timeout 10 flock -o "$hl" bash -c "FLEET_HEAVY_LOCK='$hl' '$root/fleet/heavy.sh' echo ran" 2>&1)
check "inside an outer flock on the same file: refused at once, not a wait until the timeout" \
  "$? $(grep -c 'already holds' <<<"$out") $(grep -c '^ran$' <<<"$out")" "2 1 0"
check "a lock file it cannot open: refused, not a wait" \
  "$(FLEET_HEAVY_LOCK=$work/no-such-dir/l "$root/fleet/heavy.sh" echo ran 2>&1; echo "rc=$?")" $'heavy.sh: cannot open '"$work"$'/no-such-dir/l\nrc=2'
check "the timeout stops the command" "$(FLEET_HEAVY_TIMEOUT=1 hv sleep 5; echo $?)" "124"
# The limit bounds every process the command started: under --foreground a
# suite's TERM trap would wait on its stuck child, and a background grandchild
# would outlive the run with the lock already free.
s0=$SECONDS
FLEET_HEAVY_TIMEOUT=1 hv bash -c 'trap "exit 143" TERM; sleep 30.1'
check "a suite that traps TERM, stuck in a child: ended at the limit" "$(( SECONDS - s0 < 5 )) $(gone 'sleep 30.1')" "1 gone"
FLEET_HEAVY_TIMEOUT=1 hv bash -c 'sleep 30.2 & wait'
check "a background grandchild: ended with it" "$(gone 'sleep 30.2') $(held)" "gone free"
s0=$SECONDS
FLEET_HEAVY_TIMEOUT=1 FLEET_HEAVY_KILL_S=1 hv bash -c 'trap "" TERM; sleep 30.3'
check "a command that ignores TERM: killed after the grace" "$(( SECONDS - s0 < 6 )) $(gone 'sleep 30.3') $(held)" "1 gone free"
# The command never holds the lock: a process it leaves behind keeps none.
hv bash -c 'setsid sleep 30.4 </dev/null >/dev/null 2>&1 &'
check "a process the command leaves behind keeps no lock" "$(held)" "free"
pkill -fx 'sleep 30.4' 2>/dev/null
# The lock is held until the command's own cleanup ends.
setsid env --default-signal=INT FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c 'trap "sleep 1.2; exit 0" TERM; sleep 31.8 & wait' &
sj=$!
for _ in $(seq 50); do pgrep -fx 'sleep 31.8' >/dev/null && break; sleep 0.05; done
kill -INT -- "-$sj" 2>/dev/null
sleep 0.5
check "Ctrl-C: the lock stays held while the command's TERM cleanup runs" "$(held)" "held"
wait "$sj" 2>/dev/null
check "and is free once it ends" "$(held) $(gone 'sleep 31.8')" "free gone"
# Ctrl-C, or a tool call stopped, signals heavy.sh's group; the command runs in
# timeout's own group, so heavy.sh passes it on. A script's & job starts with
# SIGINT ignored; a terminal's Ctrl-C finds it at its default.
for sig in INT TERM; do
  setsid env --default-signal=INT FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" sleep 31.7 &
  sj=$!
  for _ in $(seq 50); do pgrep -fx 'sleep 31.7' >/dev/null && break; sleep 0.05; done
  check "a run in progress holds the lock" "$(held)" "held"
  kill -"$sig" -- "-$sj" 2>/dev/null
  wait "$sj" 2>/dev/null
  check "$sig to its group: the command is gone and the lock is free" "$(gone 'sleep 31.7') $(held)" "gone free"
done

# SIGKILL on heavy.sh cannot run its trap, yet the child dies and the lock is free.
pid_alive() {
  local p=$1 st
  [[ $p =~ ^[0-9]+$ ]] && kill -0 "$p" 2>/dev/null || return 1
  { read -r st <"/proc/$p/stat"; } 2>/dev/null || return 1
  st=${st##*) }; [[ ${st%% *} != Z ]]
}
pid_gone() { # pid: wait up to 5 s for that pid to exit
  local p=$1
  [[ $p =~ ^[0-9]+$ ]] || { echo missing; return; }
  for _ in $(seq 50); do pid_alive "$p" || { echo gone; return; }; sleep 0.1; done
  echo running; kill -KILL "$p" 2>/dev/null
}
: >"$work/k1.pid"
# shellcheck disable=SC2016 # expanded by the inner bash
FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c 'echo "$$" >"$1"; exec sleep 31.9' _ "$work/k1.pid" &
hp=$!
for _ in $(seq 50); do [[ -s $work/k1.pid && $(held) == held ]] && break; sleep 0.05; done
cpid=$(<"$work/k1.pid")
kill -KILL "$hp" 2>/dev/null; wait "$hp" 2>/dev/null
check "SIGKILL on heavy.sh: its child dies and the lock is free" "$(pid_gone "$cpid") $(held)" "gone free"

: >"$work/k2p.pid"; : >"$work/k2g.pid"
# shellcheck disable=SC2016 # expanded by the inner bash
FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c 'echo "$$" >"$1"; sleep 32.1 & echo "$!" >"$2"; wait' _ "$work/k2p.pid" "$work/k2g.pid" &
hp=$!
for _ in $(seq 50); do [[ -s $work/k2p.pid && -s $work/k2g.pid && $(held) == held ]] && break; sleep 0.05; done
cpid=$(<"$work/k2p.pid") gpid=$(<"$work/k2g.pid")
kill -KILL "$hp" 2>/dev/null; wait "$hp" 2>/dev/null
check "SIGKILL on heavy.sh: child and background grandchild both die" "$(pid_gone "$cpid") $(pid_gone "$gpid") $(held)" "gone gone free"

: >"$work/k3.pid"
# shellcheck disable=SC2016 # expanded by the inner bash
FLEET_HEAVY_LOCK="$hl" FLEET_HEAVY_KILL_S=1 "$root/fleet/heavy.sh" bash -c 'trap "" TERM; echo "$$" >"$1"; exec sleep 32.2' _ "$work/k3.pid" &
hp=$!
for _ in $(seq 50); do [[ -s $work/k3.pid && $(held) == held ]] && break; sleep 0.05; done
cpid=$(<"$work/k3.pid")
kill -KILL "$hp" 2>/dev/null; wait "$hp" 2>/dev/null
check "SIGKILL on heavy.sh: a command ignoring TERM is killed after the grace" "$(pid_gone "$cpid") $(held)" "gone free"

# In a terminal (a free engine's pane), timeout's group is a background one there: a command that
# sets the terminal's modes was stopped (state T) and kept its slot until the limit (#1232).
in_tty() { # COMMAND LINE: heavy.sh COMMAND LINE in a terminal of its own, and its exit status
  timeout 20 script -qec "env FLEET_HEAVY_TIMEOUT=4 FLEET_HEAVY_KILL_S=1 FLEET_HEAVY_LOCK='$hl' '$root/fleet/heavy.sh' $1" /dev/null </dev/null 2>/dev/null | tr -d '\r' | grep -x ran
  echo "exit ${PIPESTATUS[0]}"
}
check "#1232: in a terminal, a command that sets the terminal's modes runs to its end" "$(in_tty "bash -c 'stty -echo <&1 && echo ran'")" $'ran\nexit 0'
check "#1232: in a terminal, an interactive shell runs to its end" "$(in_tty "bash --norc -ic 'echo ran'")" $'ran\nexit 0'
check "#1232: a terminal's keys are not the command's: its input is no terminal" "$(in_tty "bash -c '[[ ! -t 0 && -t 1 ]] && echo ran'")" $'ran\nexit 0'
check "#1232: in a terminal, a pager waits for no key" "$(in_tty "env LESS= git -C '$root' -p log -1 --format=tformat:ran")" $'ran\nexit 0'
check "#1232: job control on in heavy.sh: still the command's own exit status, after it ends" \
  "$(env SHELLOPTS=monitor FLEET_HEAVY_LOCK="$hl" "$root/fleet/heavy.sh" bash -c 'sleep 0.5; exit 37' 2>/dev/null; echo $?)" "37"
freed() { for _ in $(seq 100); do [[ $(held) == free ]] && break; sleep 0.05; done; held; } # (heavy.sh logs the run, then lets go)
started() { for _ in $(seq 100); do pgrep -fx "$1" >/dev/null && { echo started; return; }; sleep 0.05; done; echo never; }
mkfifo "$work/keys"
for how in "Ctrl-C typed" "the terminal closed"; do
  env --default-signal=INT script -qec "env FLEET_HEAVY_LOCK='$hl' '$root/fleet/heavy.sh' sleep 31.6" /dev/null <"$work/keys" >/dev/null 2>&1 &
  sj=$!
  exec {keys}>"$work/keys"
  check "#1232: in a terminal, the command runs, holding the lock" "$(started 'sleep 31.6') $(held)" "started held"
  if [[ $how == Ctrl* ]]; then printf '\003' >&"$keys"; else kill -KILL "$sj" 2>/dev/null; fi
  check "#1232: $how: the command is gone and the lock is free" "$(gone 'sleep 31.6') $(freed)" "gone free"
  exec {keys}>&-
  wait "$sj" 2>/dev/null
done

echo "fleet/heavy.sh: the pool (#423)"
unset FLEET_HEAVY_SLOTS FLEET_HEAVY_MEMINFO FLEET_HEAVY_CGROUP
# A pool on private files: a fake meminfo, cgroup tree and PSI, so admission
# reads what each case writes, never this machine's memory.
pl="$work/pool/heavy.lock" plog="$work/pool/runs.tsv" cgr="$work/cg"
mkdir -p "$work/pool" "$cgr" "$work/psi"
# TOTAL_MIB AVAIL_MIB, whole or not at all: a waiter that reads it half written sees another room (#1059).
mi() { printf 'MemTotal: %s kB\nMemAvailable: %s kB\n' $(($1 << 10)) $(($2 << 10)) >"$work/mi.new" && mv -f -- "$work/mi.new" "$work/mi"; }
psi() { printf 'some avg10=%s avg60=0.00 avg300=0.00 total=0\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n' "$2" >"$work/psi/$1"; } # memory|cpu AVG10
mi 16384 12000; psi memory 0.00; psi cpu 0.00
pv() { # heavy.sh on the private pool, 8 CPUs, no cgroup over it; a case that hangs fails at PT s (40)
  FLEET_HEAVY_LOCK=$pl FLEET_HEAVY_LOG=${PLOG:-$plog} FLEET_HEAVY_CGROUP=${PCG:-/none} FLEET_CGROUP_ROOT=$cgr FLEET_HEAVY_MEMINFO=$work/mi \
    FLEET_HEAVY_PSI_DIR=$work/psi FLEET_HEAVY_CPUS=8 FLEET_HEAVY_POLL_S=1 FLEET_HEAVY_SAMPLE_S=1 timeout "${PT:-40}" "${HV:-$root/fleet/heavy.sh}" "$@"
}
export -f pv
export pl plog cgr work root
slot_held() { flock -n "$1" true && echo free || echo held; } # FILE
up() { # FILE: wait up to 5 s for FILE to exist
  local i
  for i in $(seq 100); do [[ -e $1 ]] && return 0; sleep 0.05; done
  return 1
}
logcol() { awk -F'\t' -v c="$1" -v k="$2" '$9 ~ k { v = $c } END { print v }' "$plog"; } # COLUMN KEY-REGEX: that column of the last match
# shellcheck disable=SC2016 # expanded by the command's shell
# FILE: a 2 s run that touches FILE once it runs, estimated at 1 MiB (an unknown
# target that does not fit even alone would run exclusive, keeping every slot).
hold2() { FLEET_HEAVY_DEFAULT_MIB=1 pv bash -c 'touch "$1"; sleep 2' _ "$1" 2>/dev/null; }

# Sizing from the machine: the tightest memory cap per FLEET_HEAVY_SLOT_MIB,
# at most half the CPUs and FLEET_HEAVY_SLOTS. A Slurm-style 4 GB cgroup inside a
# 512 GB node must size from the cgroup, not /proc/meminfo.
probe() { # TOTAL_MIB CGROUP CPUS: the slot count
  mi "$1" "$1"
  FLEET_HEAVY_PROBE=1 FLEET_HEAVY_LOCK=$pl FLEET_HEAVY_CGROUP=$2 FLEET_CGROUP_ROOT=$cgr FLEET_HEAVY_MEMINFO=$work/mi \
    FLEET_HEAVY_CPUS=$3 FLEET_HEAVY_SLOT_MIB=2048 "$root/fleet/heavy.sh" | sed -n 's/^slots=\([0-9]*\) .*/\1/p'
}
mkdir -p "$cgr/slurm/uid_1/job_7/step_0"
printf '%s\n' $((4 << 30)) >"$cgr/slurm/uid_1/job_7/memory.max"
printf 'max\n' >"$cgr/slurm/uid_1/job_7/step_0/memory.max"
printf 'anon 0\nshmem 0\nkernel 0\n' >"$cgr/slurm/uid_1/job_7/memory.stat"
check "sizing: an 8 GB node with 8 CPUs takes 4 slots" "$(probe 8192 /none 8)" "4"
check "sizing: a 64 GB node stops at FLEET_HEAVY_SLOTS (4)" "$(probe 65536 /none 64)" "4"
check "sizing: a 4 GB Slurm job inside a 512 GB node takes 2, from its cgroup" "$(probe 524288 /slurm/uid_1/job_7/step_0 64)" "2"
check "sizing: 2 CPUs take 1 slot whatever the memory" "$(probe 65536 /none 2)" "1"
check "sizing: a node below one slot's memory still takes 1" "$(probe 1024 /none 8)" "1"
# The workers' cap at 4,070 MiB (#1013), then both sides of a twentieth of a slot (102 MiB).
check "sizing: a cap a few MiB under a slot boundary loses no slot" "$(probe 4070 /none 8) $(probe 3994 /none 8) $(probe 3993 /none 8)" "2 2 1"
check "sizing: the orchestrator's 5,120 MiB stays 2, not rounded up" "$(probe 5120 /none 8)" "2"
mi 16384 12000

# Room for both: a second run starts beside the first, in another slot, and
# slot 1 (the file a bare flock takes) is left to bare flocks while slot 2 is free.
hold2 "$work/p1.up" &
p1=$!
up "$work/p1.up"
check "a lone run takes slot 2, leaving slot 1 to bare flocks" "$(slot_held "$pl.2") $(slot_held "$pl")" "held free"
s0=$EPOCHSECONDS
out=$(pv echo second 2>&1)
check "with room, a second run starts at once beside it" "$out $(( EPOCHSECONDS - s0 < 2 ))" "second 1"
wait "$p1"
check "the log says it waited for nothing" "$(logcol 3 'echo second') $(logcol 8 'echo second')" "0 -"

# No room: the second waits for memory, says so, and starts once the first ends.
mi 16384 2000
hold2 "$work/p2.up" &
p2=$!
up "$work/p2.up"
out=$(pv echo third 2>&1)
wait "$p2"
check "without room, it waits, naming memory, and runs after" \
  "$(grep -c 'waiting for .*: memory: this run needs ~1024 MiB' <<<"$out") $(grep -c '^third$' <<<"$out") $(logcol 8 'echo third')" "1 1 memory"
mi 16384 10
out=$(pv echo alone 2>"$work/alone.err")
check "alone, a run starts however little room is left" "$out" "alone"
check "and, not fitting, runs exclusive, keeping all 4 slots" "$(grep -c 'running alone in slot 2 of 4 .* keeps slots 1 2 3 4$' "$work/alone.err")" "1"
mi 16384 12000

# A cgroup cap counts: plenty of MemAvailable, but the enclosing slice is full.
mkdir -p "$cgr/fleet.slice/w.scope"
printf '%s\n' $((6 << 30)) >"$cgr/fleet.slice/memory.max"
printf 'anon %s\nshmem 0\nkernel 0\n' $((5 << 30)) >"$cgr/fleet.slice/memory.stat"
hold2 "$work/p3.up" &
p3=$!
up "$work/p3.up"
out=$(PCG=/fleet.slice/w.scope pv echo capped 2>&1)
wait "$p3"
check "a full fleet.slice holds a run back though MemAvailable is high" "$(grep -c 'MiB at fleet.slice less' <<<"$out")" "1"

# The workers' slice of 12-23 (#1013): a 4,112 MiB cap, 642 in use. Two unknown runs fit.
printf '%s\n' $((4112 << 20)) >"$cgr/fleet.slice/memory.max"
printf 'anon %s\nshmem 0\nkernel 0\n' $((642 << 20)) >"$cgr/fleet.slice/memory.stat"
# shellcheck disable=SC2016 # expanded by the command's shell
PCG=/fleet.slice/w.scope pv bash -c 'touch "$1"; sleep 2; : default' _ "$work/two.up" 2>/dev/null &
p3=$!
up "$work/two.up"
check "two runs of unknown targets fit beside two ordinary workers" "$(PCG=/fleet.slice/w.scope pv echo two 2>&1)" "two"
wait "$p3"

# A long wait for memory is said again: once the room moved 256 MiB (after a tenth of
# FLEET_HEAVY_SAY_S) or after FLEET_HEAVY_SAY_S, never every poll.
said_while() { # SAY_S EACH_S AVAIL_MIB...: the waiter's memory lines, with that MemAvailable for EACH_S each in turn
  local h w a s=$1 each=$2
  shift 2
  rm -f -- "$work/say.up"
  mi 16384 "$1"
  # shellcheck disable=SC2016 # expanded by the command's shell
  FLEET_HEAVY_DEFAULT_MIB=1 pv bash -c 'touch "$1"; sleep "$2"' _ "$work/say.up" $(( $# * each )) 2>/dev/null &
  h=$!
  up "$work/say.up"
  FLEET_HEAVY_SAY_S=$s FLEET_HEAVY_MIN_MIB=9000 pv true 2>"$work/say.err" &
  w=$!
  for a; do mi 16384 "$a"; sleep "$each"; done
  wait "$h" "$w"
  grep -c 'waiting.*: memory: ' "$work/say.err"
}
# A slow PC must not reach the 30 s, which say it again too, and each level lasts past
# their tenth, before which no move is said.
check "a wait for memory is said again when its room moved, not when it moved a little" \
  "$(said_while 30 6 8000 8600 8650) $(grep -c 'still waiting: memory: this run needs ~9000 MiB, room 696[0-9] MiB (6962 MiB at' "$work/say.err")" "2 1"
check "and unmoved, once when its time has not come" "$(said_while 300 2 8000 8100 8000)" "1"
n=$(said_while 2 2 8000 8000 8000)
check "and unmoved, again after its time, not every poll" "$(( n >= 2 && n <= 4 ))" "1"
mi 16384 12000

# Pressure: beside another run, memory PSI past its threshold waits.
psi memory 55.20
hold2 "$work/p4.up" &
p4=$!
up "$work/p4.up"
out=$(pv echo pressed 2>&1)
wait "$p4"
check "memory pressure over the threshold waits, naming it" "$(grep -c 'memory pressure 55% (some avg10) over 10%' <<<"$out")" "1"
psi memory 0.00

# The estimate is learned: the log's peak for a target is its next run's estimate.
pv python3 -c 'b = bytearray(160 << 20); import time; time.sleep(2.5)' 2>/dev/null
pk=$(logcol 5 'bytearray')
check "the log records the run's peak memory (160 MiB held)" "$(( ${pk:-0} >= 140 && ${pk:-0} <= 260 ))" "1"
: >"$pl.d/run.2"
pv python3 -c 'b = bytearray(160 << 20); import time; time.sleep(2.5)' 2>/dev/null &
p5=$!
for _ in $(seq 60); do [[ -s $pl.d/run.2 ]] && break; sleep 0.05; done
e5=""
read -r _ e5 _ <"$pl.d/run.2"
wait "$p5"
check "a target's next run is estimated at its logged peak" "$e5" "$pk"
check "the log line: slot, waited, ran, samples, rc and the target with its repo, quoted" \
  "$(awk -F'\t' 'END { print $2, $3, ($4 >= 2), ($6 >= 2), $7, ($9 ~ /^[^:]+: python3 -c b\\ =\\ bytearray/) }' "$plog")" "2 0 1 1 0 1"
pv printf '%s\n' 'q a' >/dev/null 2>&1; pv printf '%s\n' q a >/dev/null 2>&1
check "arguments are quoted in the target: one argument and two are two targets" "$(awk -F'\t' '$9 ~ /printf/ { print $9 }' "$plog" | sort -u | wc -l) $(awk -F'\t' '$9 ~ /printf .* q\\ a$/' "$plog" | wc -l)" "2 1"

# Estimate learning: only a clean run (exit 0, two
# samples or more) fills the window of five; any other run among the target's
# last five may raise the estimate, never lower it. The probe run reads its own
# estimate from its run ticket; the log is written by hand for each cell.
# shellcheck disable=SC2016 # expanded by the probe's shell
ep=(bash -c 'read -r _ e _ <"$1/run.2"; echo "$e"' _ "$pl.d")
PLOG=$work/est.tsv pv "${ep[@]}" >/dev/null 2>&1
ekey=$(awk -F'\t' 'END { print $9 }' "$work/est.tsv")
est_after() { # "PEAK SAMPLES RC"...: the estimate after a log of those runs of the probe's target
  local l pk sm rc
  : >"$work/est.tsv"
  for l; do
    read -r pk sm rc <<<"$l"
    printf '1\t2\t0\t1\t%s\t%s\t%s\t-\t%s\n' "$pk" "$sm" "$rc" "$ekey" >>"$work/est.tsv"
  done
  PLOG=$work/est.tsv pv "${ep[@]}" 2>/dev/null
}
check "estimate: a target never seen gets the default" "$(est_after)" "1024"
check "estimate: a clean run teaches its peak" "$(est_after '500 3 0')" "500"
check "estimate: an unsampled run teaches nothing" "$(est_after '500 3 0' '- 0 0')" "500"
check "estimate: a short or failed run alone never lowers the default" "$(est_after '200 1 0') $(est_after '200 3 1')" "1024 1024"
cells="" want=""
for rc in 0 1 124 143; do
  for sm in 1 3; do
    lower=500; [[ $rc == 0 && $sm == 3 ]] && lower=200
    cells+="$(est_after '500 3 0' "200 $sm $rc" "200 $sm $rc" "200 $sm $rc" "200 $sm $rc" "200 $sm $rc")/$(est_after '500 3 0' "900 $sm $rc") "
    want+="$lower/900 "
  done
done
check "estimate over exit 0, 1, 124, 143 x one sample or three: only clean runs lower it, every run raises it" "$cells" "$want"
check "estimate: a failed run's raise ages out after five newer runs" "$(est_after '900 3 1' '300 3 0' '300 3 0' '300 3 0' '300 3 0' '300 3 0')" "300"
check "estimate: the window holds five clean runs" "$(est_after '800 3 0' '300 3 0' '300 3 0' '300 3 0' '300 3 0' '300 3 0')" "300"

# How long the target usually takes (#953), said before it waits.
mkdir -p "$work/spot" # in no repo, so its target is "spot: true"
says_after() { # "SECONDS RC"...: what it says after a log of those runs of `true`
  local r
  for r; do printf '1\t1\t0\t%s\t5\t3\t%s\t-\tspot: true\n' "${r% *}" "${r#* }"; done >"$work/says.tsv"
  (cd "$work/spot" && FLEET_HEAVY_LOG="$work/says.tsv" hv true 2>&1 >/dev/null | grep usually)
}
usual="heavy.sh: running this usually takes"
slot="after any wait for a slot"
check "time: the median and the longest" "$(says_after '600 0' '2812 143' '300 1')" "$usual 10 min, at longest 47 min (runs on record: 3), $slot"
check "time: a run the pool's own limit ended says nothing" "$(says_after '3600 124' '70 0' '3600 137')" "$usual 70 s, at longest 70 s (runs on record: 1), $slot"
check "time: a run time with a leading zero is a decimal number" "$(says_after '080 0')" "$usual 80 s, at longest 80 s (runs on record: 1), $slot"
check "time: a longest run under a minute, or none on record, is not said" "$(says_after '59 0')$(says_after)" ""
newer=(); for r in {1..20}; do newer+=("90 0"); done
check "time: only the last 20 runs count" "$(says_after '900 0' "${newer[@]}")" "$usual 90 s, at longest 90 s (runs on record: 20), $slot"

# A caller's floor (#841): FLEET_HEAVY_MIN_MIB raises the estimate, never lowers a learned higher one.
check "floor: a target never seen is estimated at the floor, not the default" "$(FLEET_HEAVY_MIN_MIB=2000 est_after)" "2000"
check "floor: it raises a learned lower peak" "$(FLEET_HEAVY_MIN_MIB=2000 est_after '500 3 0')" "2000"
check "floor: a learned higher peak stays" "$(FLEET_HEAVY_MIN_MIB=2000 est_after '3000 3 0')" "3000"
check "floor: one under the default, 0 or empty changes nothing" \
  "$(FLEET_HEAVY_MIN_MIB=900 est_after) $(FLEET_HEAVY_MIN_MIB=0 est_after '500 3 0') $(FLEET_HEAVY_MIN_MIB='' est_after '500 3 0')" "1024 500 500"
cells=""
for v in abc -5 12.5 ' 9' 0x10 1234567890; do
  out=$(FLEET_HEAVY_MIN_MIB=$v pv echo ran 2>&1); rc=$?
  cells+="$rc/$(grep -c '^ran$' <<<"$out")/$(grep -c 'FLEET_HEAVY_MIN_MIB must be a whole number' <<<"$out") "
done
check "floor: a malformed one is refused, the command not run" "$cells" "2/0/1 2/0/1 2/0/1 2/0/1 2/0/1 2/0/1 "
cells=""
for v in yes 2 true ' 1'; do
  out=$(FLEET_HEAVY_TRY=$v pv echo ran 2>&1); rc=$?
  cells+="$rc/$(grep -c '^ran$' <<<"$out")/$(grep -c 'FLEET_HEAVY_TRY must be 1 or 0' <<<"$out") "
done
check "try: a malformed one is refused, the command not run" "$cells" "2/0/1 2/0/1 2/0/1 2/0/1 "

# FLEET_HEAVY_TRY=1 (#841): one admission try, never a wait; 75 means it did not run.
out=$(FLEET_HEAVY_TRY=1 FLEET_HEAVY_MIN_MIB=99999 pv echo tried 2>"$work/try0.err"; echo "rc=$?")
check "try: alone, it runs even when it does not fit, as any run (exclusive)" \
  "$out $(grep -c 'not run' "$work/try0.err") $(grep -c 'running alone in slot' "$work/try0.err")" $'tried\nrc=0 0 1'
check "try: FLEET_HEAVY_TRY=0 is a normal run" "$(FLEET_HEAVY_TRY=0 pv echo plain 2>&1; echo "rc=$?")" $'plain\nrc=0'
# shellcheck disable=SC2016 # expanded by the command's shell
check "the command sees no floor, try or try file: they were for its admission" \
  "$(FLEET_HEAVY_TRY=1 FLEET_HEAVY_MIN_MIB=5 FLEET_HEAVY_TRY_FILE="$work/x.note" pv bash -c 'echo "${FLEET_HEAVY_MIN_MIB-none} ${FLEET_HEAVY_TRY-none} ${FLEET_HEAVY_TRY_FILE-none}"' 2>/dev/null)" "none none none"
mi 16384 12000
# shellcheck disable=SC2016 # expanded by the command's shell
FLEET_HEAVY_DEFAULT_MIB=9000 pv bash -c 'touch "$1"; sleep 3' _ "$work/try1.up" 2>/dev/null &
t1=$!
up "$work/try1.up"
out=$(FLEET_HEAVY_TRY=1 FLEET_HEAVY_TRY_FILE="$work/try-ok.note" FLEET_HEAVY_DEFAULT_MIB=1 pv echo fits-beside 2>&1)
check "try: one that fits beside a run starts at once, writing no refusal" "$out $([[ -e $work/try-ok.note ]] && echo note)" "fits-beside "
s0=$EPOCHSECONDS
printf 'kept\n' >"$work/try.note"
out=$(FLEET_HEAVY_TRY=1 FLEET_HEAVY_TRY_FILE="$work/try.note" FLEET_HEAVY_DEFAULT_MIB=1 FLEET_HEAVY_MIN_MIB=4000 pv echo floor-refused 2>&1); rc=$?
check "try: a floor that does not fit beside it: exit 75 at once, the command not run, saying why" \
  "$rc $(grep -c '^floor-refused$' <<<"$out") $(grep -c '^heavy.sh: not run (FLEET_HEAVY_TRY=1): memory: this run needs ~4000 MiB' <<<"$out") $(( EPOCHSECONDS - s0 < 2 ))" "75 0 1 1"
check "try: the refusal is appended to FLEET_HEAVY_TRY_FILE, what was there kept" "$(tr '\n' '|' <"$work/try.note")" "kept|not run: memory|"
check "and it leaves no log line, no ticket and no waiting line" \
  "$(grep -c 'floor-refused' "$plog") $(find "$pl.d" -name 'w.*' | wc -l) $(grep -c 'waiting for' <<<"$out")" "0 0 0"
wait "$t1"
FLEET_HEAVY_SLOTS=1 hold2 "$work/try2.up" &
t2=$!
up "$work/try2.up"
out=$(FLEET_HEAVY_SLOTS=1 FLEET_HEAVY_TRY=1 pv echo no-slot 2>&1); rc=$?
check "try: no free slot: exit 75, not run" "$rc $(grep -c '^no-slot$' <<<"$out") $(grep -c 'not run (FLEET_HEAVY_TRY=1): its one slot is busy' <<<"$out")" "75 0 1"
wait "$t2"
myns=$(readlink /proc/self/ns/pid); myns=${myns//[!0-9]/}
printf '%s %s x\n' $((EPOCHSECONDS + 100)) "$myns" >"$pl.d/w.1000000000000005.$$"
out=$(FLEET_HEAVY_TRY=1 pv echo behind 2>&1); rc=$?
check "try: one in line before it: exit 75, not run, its place not taken" \
  "$rc $(grep -c '^behind$' <<<"$out") $(grep -c 'not run (FLEET_HEAVY_TRY=1): a run is in line before it' <<<"$out") $(find "$pl.d" -name 'w.*' | wc -l)" "75 0 1 1"
rm -f -- "$pl.d/w.1000000000000005.$$"

# A bare flock on slot 1 is a member of the pool: heavy.sh runs beside it in
# slot 2 when there is room, counting it at FLEET_HEAVY_DEFAULT_MIB.
flock -o "$pl" sleep 2 &
bf=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
# shellcheck disable=SC2016 # expanded by the command's shell
check "beside a bare flock's run, a heavy.sh run starts in slot 2" "$(pv bash -c 'echo "$FLEET_HEAVY_HELD"' 2>&1) $(slot_held "$pl")" "1 held"
out=$(FLEET_HEAVY_DEFAULT_MIB=9000 pv echo big 2>&1)
check "and an unknown target too big to fit beside it waits" "$(grep -c 'the other runs may still take' <<<"$out") $(grep -c '^big$' <<<"$out")" "1 1"
wait "$bf"

# The line: waiters start in arrival order, whatever the kernel's wakeups.
FLEET_HEAVY_SLOTS=1 pv sleep 1.5 2>/dev/null &
p6=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
: >"$work/order"
waiters=()
for i in 1 2 3 4 5 6; do
  # shellcheck disable=SC2016 # expanded by the command's shell
  FLEET_HEAVY_SLOTS=1 pv bash -c 'echo "$1" >>"$2"; sleep 0.2' _ "$i" "$work/order" 2>/dev/null &
  waiters+=("$!")
  sleep 0.15
done
wait "$p6" "${waiters[@]}"
check "six waiters start in the order they came" "$(tr '\n' ' ' <"$work/order")" "1 2 3 4 5 6 "
check "and leave no ticket behind" "$(find "$pl.d" -name 'w.*' | wc -l)" "0"

# A waiter behind another holds no slot file open, so fleet doctor, which names
# whoever has slot 1 open, never takes it for a holder.
FLEET_HEAVY_SLOTS=1 pv sleep 2.5 2>/dev/null &
q0=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
FLEET_HEAVY_SLOTS=1 pv true 2>/dev/null &
q1=$!
sleep 0.3
FLEET_HEAVY_SLOTS=1 pv true 2>/dev/null &
q2=$!
second=""
for _ in $(seq 50); do
  mapfile -t tks < <(find "$pl.d" -name 'w.*' | sort)
  (( ${#tks[@]} >= 2 )) && { second=${tks[1]##*.}; break; }
  sleep 0.1
done
sleep 1.2 # past its first poll
open_slots=$(for l in /proc/"$second"/fd/*; do readlink "$l"; done 2>/dev/null | grep -c "^$pl\(\.[0-9]*\)\?$")
check "a waiter second in line holds no slot file open" "${second:+found} $open_slots" "found 0"
wait "$q0" "$q1" "$q2"

# Agents take turns (#1065): A holds the one slot and has two more in line before B's first.
agA=aaaaaaaa-3e4f-4a5b-8c6d-7e8f9a0b1c2d agB=bbbbbbbb-3e4f-4a5b-8c6d-7e8f9a0b1c2d
turn() { # AGENT NAME SECONDS [SLOTS]: a run that writes its name as it starts, in the background; what it says in turn.NAME
  # shellcheck disable=SC2016 # expanded by the run's shell
  CLAUDE_CODE_SESSION_ID=$1 FLEET_HEAVY_SLOTS=${4:-1} pv bash -c 'echo "$1" >>"$2"; sleep "$3"' _ "$2" "$work/turns" "$3" 2>"$work/turn.$2" &
}
waiting() { # N: until N tickets are in line
  local i
  for i in $(seq 100); do (( $(find "$pl.d" -name 'w.*' -size +0 | wc -l) >= $1 )) && return 0; sleep 0.05; done
}
started() { local i; for i in $(seq 200); do grep -qx "$1" "$work/turns" && return 0; sleep 0.05; done; } # NAME
: >"$work/turns"; rm -f -- "$pl.d/turns"
mkdir -p "$work/kd/history"
turn "$agA" a1 6; started a1
turn "$agA" a2 0.2; waiting 1; turn "$agA" a3 0.2
for _ in $(seq 100); do grep -q 'in line' "$work/turn.a3" 2>/dev/null && break; sleep 0.05; done
turn "$agB" b1 0.2; waiting 3; turn "$agB" b2 0.2; wait
check "the other agent goes before the first one's second run, and then they alternate" "$(tr '\n' ' ' <"$work/turns")" "a1 b1 a2 b2 a3 "
check "a waiter says who goes first, and why" \
  "$(grep -c "in line behind 1 (first: pid [0-9]*, this agent's own, queued before)" "$work/turn.a3") $(grep -c 'in line' "$work/turn.b1")" "1 0"
check "the wall's history keeps when it waited its turn, behind how many, and why" \
  "$(cat "$work"/kd/history/*.jsonl | jq -r --arg s "$agA" 'select(.e == "took" and .sid == $s and .line) | .line[0] | "\(.[0] > 1e9) \(.[1]) \(.[2])"' | tail -n 1)" "true 1 this agent's own, queued before"
rm -rf -- "$work/kd/history"
: >"$work/turns"
turn "$agA" a1 3 2; started a1; turn "$agA" a2 3 2; started a2
check "an agent alone in the pool gets both slots" "$(tr '\n' ' ' <"$work/turns")$(jobs -pr | wc -l)" "a1 a2 2"
wait
# A run in the pool counts, whichever agent started last: B's finished run is newer than A's, which still runs.
: >"$work/turns"
turn "$agA" a1 9 2; started a1; turn "$agB" b1 5 2; started b1
turn "$agA" a2 0.2 2; waiting 1; turn "$agB" b2 1 2; wait
check "an agent with a run in the pool waits for one with none, though that one had a later turn" "$(tr '\n' ' ' <"$work/turns")" "a1 b1 b2 a2 "
# The count is of the turns before it: A's run ends before its second, and B's agent has its turn between.
: >"$work/turns"; rm -f -- "$pl.d/turns"
turn "$agA" a1 5; started a1
for n in 1 2 3; do turn "$agB" "b$n" 0.2; waiting "$n"; done
turn "$agA" a2 0.2; waiting 4; turn "$agA" a3 0.2; wait
check "a waiter counts the turns before it, not every ticket of an agent that has fewer runs" \
  "$(tr '\n' ' ' <"$work/turns")$(grep -ho 'in line behind [0-9]*' "$work/turn.b2" "$work/turn.b3" "$work/turn.a2" "$work/turn.a3" | tr -dc '0-9\n' | tr '\n' ' ')" "a1 b1 a2 b2 a3 b3 1 2 1 3 "
check "and of the runs that ended only each agent's last stays on record" "$(grep -c ' 0 0 ' "$pl.d/turns")" "2"
# A's big run keeps the free slot until it fits; an agent that never had a turn does not pass it.
: >"$work/turns"
turn "$agB" b1 6 2; started b1; FLEET_HEAVY_MIN_MIB=9800 turn "$agA" big 0.2 2; waiting 1
for _ in $(seq 100); do grep -q ' 1 ' "$pl.d"/w.* && break; sleep 0.05; done
turn cccccccc-3e4f-4a5b-8c6d-7e8f9a0b1c2d c1 0.2 2; wait
check "a run that holds a slot until it fits keeps its turn" "$(tr '\n' ' ' <"$work/turns")$(grep -c 'behind 1 (first: pid [0-9]*, it keeps a slot until it fits)' "$work/turn.c1")" "b1 big c1 1"
# A ticket of the version before (no agent in it) keeps arrival order for all while it waits.
: >"$work/turns"; sleep 60 & old_w=$!
turn "$agA" a1 5; started a1
printf '%s %s repo: old\n' $((EPOCHSECONDS + 100)) "$(readlink /proc/self/ns/pid | tr -dc 0-9)" >"$pl.d/w.9000000000000000.$old_w"
turn "$agA" a2 0.2; waiting 2; turn "$agB" b1 0.2; waiting 3; started a2; started b1
rm -f -- "$pl.d/w.9000000000000000.$old_w"; kill "$old_w"; wait
check "beside a ticket of the version before, all go by arrival" "$(tr '\n' ' ' <"$work/turns")" "a1 a2 b1 "
# A has had a turn and waits; an agent never seen comes after it. Junk lines and a time still to come count for nothing.
agC=cccccccc-3e4f-4a5b-8c6d-7e8f9a0b1c2d
: >"$work/turns"; turn "$agA" a0 0.1; wait
turn "$agC" c0 4; started c0
printf 'x\n%s 1 2\n%s 9999999999999999 0 0 1\n- 12 0 0\n' "$agA" "$agA" >>"$pl.d/turns"
turn "$agA" a1 0.2; waiting 1; turn "$agB" b1 0.2; wait
check "an agent never seen before does not pass one that has waited longer" "$(tr '\n' ' ' <"$work/turns")" "a0 c0 a1 b1 "
# A run whose heavy.sh is not seen alive from here (another pid namespace, or killed) counts while its slot is held.
gone() { # NAME: C holds slot 1; A, with such a run in slot 2, queues before B
  local runs=() # named: in a $( ), bash 5.3's bare wait can loop without end on a job of the shell outside
  : >"$work/turns"; turn "$agC" c0 4; runs+=($!); started c0
  printf '999999999 1 0 0 0 x\n' >"$pl.d/run.2"
  printf '%s 1000000000000001 999999999 2 %s\n' "$agA" "$1" >>"$pl.d/turns"
  turn "$agA" a1 0.2; runs+=($!); waiting 1; turn "$agB" b1 0.2; runs+=($!); wait "${runs[@]}"
  tr '\n' ' ' <"$work/turns"
}
myns=$(readlink /proc/self/ns/pid | tr -dc 0-9)
check "a killed run whose slot is free counts for nothing, in this pid namespace and another" "$(gone "$myns")$(gone 7)" "c0 a1 b1 c0 a1 b1 "
flock "$pl.2" sleep 60 & held=$!
check "and counts in both while its slot is held" "$(gone "$myns")$(gone 7)" "c0 b1 a1 c0 b1 a1 "
pkill -P "$held"; wait "$held"; rm -f -- "$pl.d/run.2"
printf 'x\n%s 1 2\n- 12 0 0\n' "$agA" >"$pl.d/turns"
check "a broken turns file holds no one up, and is put right" "$(pv echo ok 2>&1) $(grep -c '^- [0-9]\{16\} [0-9]* [0-9]* [0-9]*$' "$pl.d/turns")" "ok 2"
rm -f -- "$pl.d/turns"; mkdir "$pl.d/turns"
check "a folder in its place stops no run and gathers no files" "$(pv echo ok 2>&1) $(find "$pl.d" -name 'turns.*' | wc -l)" "ok 0"
rmdir "$pl.d/turns"

# A waiter that died (SIGKILL: no trap ran) keeps no place in the line, even
# when its pid now belongs to another live process: its heartbeat went stale.
printf 'dead\n' >"$pl.d/w.1000000000.000001.999999999"
printf '%s reused\n' $((EPOCHSECONDS - 120)) >"$pl.d/w.1000000000000000.$$"
check "a dead waiter's ticket holds no one up" "$(FLEET_HEAVY_SLOTS=1 PT=10 pv echo past 2>&1)" "past"
check "and is cleared, the reused pid's ticket too" "$(find "$pl.d" -name 'w.1000000000*' | wc -l)" "0"
# A ticket is stale at once when its pid is gone from this pid
# namespace, though it has not expired; one from another namespace is not.
myns=$(readlink /proc/self/ns/pid); myns=${myns//[!0-9]/}
printf '%s %s x\n' $((EPOCHSECONDS + 100)) "$myns" >"$pl.d/w.1000000000000001.999999999"
check "a dead pid's unexpired ticket holds no one up" "$(FLEET_HEAVY_SLOTS=1 PT=10 pv echo past 2>&1) $(find "$pl.d" -name 'w.1000000000000001.*' | wc -l)" "past 0"
printf '%s 1 x\n' $((EPOCHSECONDS + 100)) >"$pl.d/w.1000000000000002.999999999"
out=$(FLEET_HEAVY_SLOTS=1 PT=4 pv echo past 2>&1)
check "one from another pid namespace keeps its place until it expires" "$(grep -c 'in line behind 1' <<<"$out") $(grep -c '^past$' <<<"$out")" "1 0"
rm -f -- "$pl.d/w.1000000000000002.999999999"
# A live waiter's expiry is its own: a reader with a shorter poll does not take
# a slower waiter's ticket for gone (a waiter polling every 20 s writes 100 s).
printf '%s %s x\n' $((EPOCHSECONDS + 100)) "$myns" >"$pl.d/w.1000000000000003.$$"
out=$(FLEET_HEAVY_SLOTS=1 PT=4 pv echo past 2>&1)
check "a slower waiter's unexpired ticket keeps its place" "$(grep -c 'in line behind 1' <<<"$out") $(grep -c '^past$' <<<"$out")" "1 0"
rm -f -- "$pl.d/w.1000000000000003.$$"
# A ticket not yet written (empty) by a live waiter is skipped, not deleted.
: >"$pl.d/w.1000000000000004.$$"
check "an empty ticket of a live waiter: skipped and kept" "$(FLEET_HEAVY_SLOTS=1 PT=10 pv echo past 2>&1) $(find "$pl.d" -name 'w.1000000000000004.*' | wc -l)" "past 1"
rm -f -- "$pl.d/w.1000000000000004.$$"

# The door is held for one admission try at a time: a first in line
# stopped (SIGSTOP) while it waits blocks no later run once its ticket expires.
mi 16384 2000
FLEET_HEAVY_SLOTS=2 hold2 "$work/st.up" &
sa=$!
up "$work/st.up"
FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1800 pv echo stopped-big >/dev/null 2>&1 &
sb=$!
for _ in $(seq 50); do [[ -n $(find "$pl.d" -name 'w.*') ]] && break; sleep 0.1; done
sbp=$(find "$pl.d" -name 'w.*' | head -n 1); sbp=${sbp##*.}
doorheld() { local l q; for l in /proc/"$1"/fd/*; do [[ $l -ef $pl.door ]] && { q=${l##*/}; grep -q '^lock:' "/proc/$1/fdinfo/$q" && return 0; }; done 2>/dev/null; return 1; }
for _ in $(seq 20); do kill -STOP "$sbp"; doorheld "$sbp" || break; kill -CONT "$sbp"; sleep 0.05; done
printf '1 0 x\n' 1<>"$(find "$pl.d" -name "w.*.$sbp")" # its ticket expired (it cannot rewrite it while stopped)
s0=$EPOCHSECONDS
out=$(FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1 PT=15 pv echo after-stopped 2>&1)
check "a stopped first in line does not hold the door: the next run starts" "$(grep -c '^after-stopped$' <<<"$out") $(grep -c 'being admitted' <<<"$out") $(( EPOCHSECONDS - s0 < 10 ))" "1 0 1"
kill -CONT "$sbp"
wait "$sa" "$sb" 2>/dev/null
mi 16384 12000
# The same with every slot busy. The first in line waits for slot 1
# outside the door, so a stop finds it without the door; once slot 2 frees,
# the next run starts though the stopped one is still first.
flock -o "$pl" sleep 6.3 &
sf=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1 pv sleep 3 2>/dev/null &
sr=$!
for _ in $(seq 50); do [[ $(slot_held "$pl.2") == held ]] && break; sleep 0.05; done
FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1 pv echo stopped-busy >/dev/null 2>&1 &
sb=$!
for _ in $(seq 50); do [[ -n $(find "$pl.d" -name 'w.*') ]] && break; sleep 0.1; done
sbp=$(find "$pl.d" -name 'w.*' | head -n 1); sbp=${sbp##*.}
# Twenty stops at random: the door is free at nearly every one, and the last
# stop is kept where it is free.
free_door=0
for _ in $(seq 20); do kill -STOP "$sbp"; doorheld "$sbp" || free_door=$((free_door + 1)); kill -CONT "$sbp"; sleep 0.05; done
for _ in $(seq 20); do kill -STOP "$sbp"; doorheld "$sbp" || break; kill -CONT "$sbp"; sleep 0.05; done
free_door=$(( free_door >= 15 ))
printf '1 0 x\n' 1<>"$(find "$pl.d" -name "w.*.$sbp")"
wait "$sr"
s0=$EPOCHSECONDS
out=$(FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1 PT=15 pv echo after-busy 2>&1)
check "every slot busy: a stop finds the first in line outside the door, and the next run starts once a slot frees" \
  "$free_door $(grep -c '^after-busy$' <<<"$out") $(grep -c 'being admitted' <<<"$out") $(( EPOCHSECONDS - s0 < 10 ))" "1 1 0 1"
kill -CONT "$sbp"
wait "$sf" "$sb" 2>/dev/null
# Who holds the door, and whether it is stopped, is named.
flock -o "$pl.door" sleep 30.9 &
dh=$!
for _ in $(seq 50); do [[ $(slot_held "$pl.door") == held ]] && break; sleep 0.05; done
kill -STOP "$dh"
out=$(FLEET_HEAVY_SLOTS=1 PT=3 pv echo door 2>&1)
check "a held door names its holder and that it is stopped" "$(grep -c "another run is being admitted (pid $dh (stopped))" <<<"$out")" "1"
ds=$(pgrep -P "$dh" -x sleep)
kill -CONT "$dh"; kill "$dh" ${ds:+"$ds"} 2>/dev/null; wait "$dh" 2>/dev/null
# A try that finds the door held (#841) waits one poll (1 s here) for it: held
# past that, exit 75 not run, naming the holder; freed within it, it runs.
flock -o "$pl.door" sleep 30.8 &
dh=$!
for _ in $(seq 50); do [[ $(slot_held "$pl.door") == held ]] && break; sleep 0.05; done
s0=${EPOCHREALTIME//[!0-9]/}
out=$(FLEET_HEAVY_TRY=1 pv echo door-try 2>&1); rc=$?
ms=$(( (${EPOCHREALTIME//[!0-9]/} - s0) / 1000 ))
check "try: a door held past one poll: exit 75 after that poll, not run, naming who holds it" \
  "$rc $(grep -c '^door-try$' <<<"$out") $(grep -c "not run (FLEET_HEAVY_TRY=1): another run is being admitted (pid $dh)" <<<"$out") $(( ms >= 900 && ms < 3000 ))" "75 0 1 1"
ds=$(pgrep -P "$dh" -x sleep)
kill "$dh" ${ds:+"$ds"} 2>/dev/null; wait "$dh" 2>/dev/null
flock -o "$pl.door" sleep 0.4 &
dh=$!
for _ in $(seq 50); do [[ $(slot_held "$pl.door") == held ]] && break; sleep 0.05; done
check "try: a door freed within the poll: it runs" "$(FLEET_HEAVY_TRY=1 pv echo door-freed 2>&1)" "door-freed"
wait "$dh" 2>/dev/null

# Its ticket folder removed while it waits (a pool cleared by hand),
# a waiter makes it again and runs once its slot frees, not waiting behind no one.
flock -o "$pl" sleep 2.3 &
mf=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
FLEET_HEAVY_SLOTS=1 PT=15 pv echo after-rm >"$work/rm.out" 2>&1 &
mw=$!
for _ in $(seq 50); do [[ -n $(find "$pl.d" -name 'w.*') ]] && break; sleep 0.1; done
rm -rf -- "${pl:?}.d"
remade=no
for _ in $(seq 60); do [[ -n $(find "$pl.d" -name "w.*" 2>/dev/null) ]] && { remade=yes; break; }; sleep 0.05; done
wait "$mw"; rc=$?
wait "$mf"
check "a ticket folder removed mid-wait: made again with the waiter's ticket, and it runs once its slot frees" "$remade $rc $(grep -c '^after-rm$' "$work/rm.out")" "yes 0 1"
# And when the folder cannot be made again (a file now has its name), it goes
# on with no line rather than waiting behind no one.
flock -o "$pl" sleep 2.3 &
mf=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
FLEET_HEAVY_SLOTS=1 PT=15 pv echo after-file >"$work/rmf.out" 2>&1 &
mw=$!
for _ in $(seq 50); do [[ -n $(find "$pl.d" -name 'w.*') ]] && break; sleep 0.1; done
rm -rf -- "${pl:?}.d"; : >"$pl.d"
wait "$mw"; rc=$?
wait "$mf"
check "a ticket folder that cannot be made again: the waiter runs with no line once its slot frees" "$rc $(grep -c '^after-file$' "$work/rmf.out")" "0 1"
rm -f -- "${pl:?}.d"
mkdir -p "$pl.d"

# A slot past this caller's own count, held for a caller sized for more, is busy:
# a run sized for 2 slots does not take itself for alone beside it.
mi 16384 2000
flock -o "$pl.3" sleep 2 &
s3=$!
for _ in $(seq 50); do [[ $(slot_held "$pl.3") == held ]] && break; sleep 0.05; done
out=$(FLEET_HEAVY_SLOTS=2 pv echo sized2 2>&1)
wait "$s3"
check "a slot past its own count, held, makes a run wait for memory" "$(grep -c ': memory: ' <<<"$out") $(grep -c '^sized2$' <<<"$out")" "1 1"
mi 16384 12000

# A flock that fails (not a busy slot) ends heavy.sh with its exit code, not a wait.
mkdir -p "$work/badflock"
printf '#!/bin/sh\nexit 66\n' >"$work/badflock/flock"; chmod +x "$work/badflock/flock"
out=$(PATH="$work/badflock:$PATH" pv echo never 2>&1); rc=$?
check "a failing flock: exit 2, saying so" "$rc $(grep -c 'flock failed (exit 66)' <<<"$out") $(grep -c '^never$' <<<"$out")" "2 1 0"

# Draining: the first in line keeps each slot that frees while it waits, so a
# run too big to fit beside others is not overtaken by bare flocks on slot 1.
mi 16384 3000
FLEET_HEAVY_SLOTS=2 hold2 "$work/d1.up" &
d1=$!
up "$work/d1.up"
: >"$work/dorder"
# shellcheck disable=SC2016 # expanded by the command's shell
FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=8000 pv bash -c 'echo big >>"$1"' _ "$work/dorder" 2>/dev/null &
d2=$!
sleep 1.2
check "the big run waits, holding the slot that was free" "$(slot_held "$pl")" "held"
# shellcheck disable=SC2016 # expanded by the command's shell
flock -o "$pl" bash -c 'echo bare >>"$1"' _ "$work/dorder" &
d3=$!
wait "$d1" "$d2" "$d3"
check "a bare flock that came later starts after it" "$(tr '\n' ' ' <"$work/dorder")" "big bare "
mi 16384 12000

# Slot 1 counts at least FLEET_HEAVY_DEFAULT_MIB whatever holds it: a small
# heavy.sh run there hands it to a bare flock when it ends.
mi 16384 2138 # room 500 MiB
FLEET_HEAVY_SLOTS=1 FLEET_HEAVY_DEFAULT_MIB=100 hold2 "$work/z.up" &
z1=$!
up "$work/z.up"
out=$(FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=300 pv echo w 2>&1)
wait "$z1"
check "a small run holding slot 1 still counts a bare flock's share" \
  "$(grep -cE 'memory: this run needs ~300 MiB, room [0-9-]+ MiB \(500 MiB at MemAvailable less (29[0-9]|300) MiB' <<<"$out")" "1"
mi 16384 12000

# A run with no memory sample (here no temp file for it) logs no peak, and a
# target whose runs logged none is estimated at the default, never at 0.
# shellcheck disable=SC2016 # expanded by the command's shell
TMPDIR=$work/no-such-dir pv bash -c 'sleep 0.5; : unsampled' >/dev/null 2>&1
check "no sample: the log's peak is -" "$(logcol 5 'unsampled')" "-"
: >"$pl.d/run.2"
# shellcheck disable=SC2016 # expanded by the command's shell
pv bash -c 'sleep 0.5; : unsampled' 2>/dev/null &
u1=$!
for _ in $(seq 40); do [[ -s $pl.d/run.2 ]] && break; sleep 0.02; done
ue=""
read -r _ ue _ <"$pl.d/run.2"
wait "$u1"
check "and a target whose runs logged no peak is estimated at the default" "$ue" "1024"

# A bare flock checks no memory: a run that leaves too little room for one keeps
# slot 1 too, so a bare flock that comes later starts after it.
mi 16384 4000
: >"$work/forder"
# shellcheck disable=SC2016 # expanded by the command's shell
FLEET_HEAVY_DEFAULT_MIB=1536 pv bash -c 'touch "$1"; sleep 1.5; echo run >>"$2"' _ "$work/f.up" "$work/forder" 2>/dev/null &
f1=$!
up "$work/f.up"
check "a run with no room left for a bare flock keeps slot 1 too" "$(slot_held "$pl.2") $(slot_held "$pl")" "held held"
# shellcheck disable=SC2016 # expanded by the command's shell
flock -o "$pl" bash -c 'echo bare >>"$1"' _ "$work/forder" &
f2=$!
wait "$f1" "$f2"
check "so the bare flock starts after it" "$(tr '\n' ' ' <"$work/forder")" "run bare "
mi 16384 12000

# The whole file is parsed before any of it runs: rewritten in place mid-run
# (an editor, sed -i: the same inode), the run ends as it began and logs its line.
mkdir -p "$work/inplace/fleet"; cp "$root/fleet/heavy.sh" "$work/inplace/fleet/heavy.sh"
# shellcheck disable=SC2016 # expanded by the command's shell
HV=$work/inplace/fleet/heavy.sh PLOG=$work/ip.tsv pv bash -c 'touch "$1"; sleep 1.5; exit 3' _ "$work/ip.up" >"$work/ip.out" 2>&1 &
ip=$!
up "$work/ip.up"
for _ in $(seq 2000); do printf 'echo garbage-ran; exit 99\n'; done >"$work/inplace/fleet/heavy.sh"
wait "$ip"; rc=$?
check "rewritten in place mid-run, it ends as it began: the command's exit, its log line, no new code run" \
  "$rc $(wc -l <"$work/ip.tsv" 2>/dev/null) $(grep -c garbage-ran "$work/ip.out")" "3 1 0"

# Nesting is refused in the pool too, whichever slot the caller holds.
# The inner call names its pool in full: sh (dash, under timeout) drops exported functions.
inner="FLEET_HEAVY_LOCK='$pl' FLEET_HEAVY_LOG='$plog' FLEET_HEAVY_CGROUP=/none FLEET_HEAVY_MEMINFO='$work/mi' FLEET_HEAVY_CPUS=8 '$root/fleet/heavy.sh' echo inner"
# shellcheck disable=SC2016 # expanded by the inner shell
out=$(timeout 10 bash -c 'pv bash -c "$1"' _ "$inner" 2>&1)
check "heavy.sh inside heavy.sh in a pool of 4: refused at once" "$? $(grep -c 'already holds .*heavy.lock.2' <<<"$out") $(grep -c '^inner$' <<<"$out")" "2 1 0"

# The command holds no pool file: not its slot, the door, nor another slot.
# shellcheck disable=SC2016 # expanded by the command's shell
check "the command holds no pool file open" "$(pv bash -c 'for l in /proc/$$/fd/*; do readlink "$l"; done' 2>/dev/null | grep -c "$work/pool/")" "0"

# A symlinked lock name is the same pool.
ln -sf -- "$pl" "$work/pool-link"
# shellcheck disable=SC2016 # expanded by the command's shell
# shellcheck disable=SC2016 # expanded by the inner shell
out=$(timeout 10 bash -c 'pv bash -c "$1"' _ "FLEET_HEAVY_LOCK='$work/pool-link' ${inner#* }" 2>&1)
check "through a symlinked name, nesting is still refused" "$? $(grep -c 'already holds' <<<"$out")" "2 1"

# Without a ticket folder of its own (here a symlink), it still runs, unordered.
mv "$pl.d" "$work/pool-d-real"
ln -s "$work/pool-d-real" "$pl.d"
check "a ticket folder that is a symlink is not used, and the run goes on" "$(pv echo ok 2>&1)" "ok"
# With no line, a run waiting for memory (slot 1 free) sleeps a poll
# between tries rather than looping: its flock calls over 3 s stay few.
mkdir -p "$work/flockshim"
printf '#!/bin/sh\necho >>"%s"\nexec %s "$@"\n' "$work/flock.calls" "$(command -v flock)" >"$work/flockshim/flock"
chmod +x "$work/flockshim/flock"
mi 16384 2000
FLEET_HEAVY_SLOTS=2 hold2 "$work/nl.up" &
nh=$!
up "$work/nl.up"
: >"$work/flock.calls"
PATH="$work/flockshim:$PATH" FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_DEFAULT_MIB=1800 PT=3 pv echo no-line >/dev/null 2>&1
check "no line, waiting for memory with slot 1 free: no busy loop" "$(( $(wc -l <"$work/flock.calls") < 30 ))" "1"
wait "$nh"
mi 16384 12000
rm -f -- "${pl:?}.d"
mv "$work/pool-d-real" "$pl.d"


# Past 2000 lines a .tsv log moves to LOG.1 (a rename: nothing is cut), and the
# estimate still reads it; a log not named .tsv is only appended to.
rl="$work/rot.tsv"
awk 'BEGIN { for (i = 1; i <= 2000; i++) printf "%d\t2\t0\t1\t%d\t3\t0\t-\tklepsydra: %s\n", 1000 + i, (i == 1 ? 777 : 5), (i == 1 ? "big" : "r" i) }' >"$rl"
PLOG=$rl pv true 2>/dev/null
check "a log at 2000 lines moves whole to LOG.1, the new line with it" "$([[ -e $rl ]] && echo there || echo moved) $(wc -l <"$rl.1")" "moved 2001"
: >"$pl.d/run.2"
# shellcheck disable=SC2016 # expanded by the command's shell
PLOG=$rl pv bash -c 'touch "$1"; sleep 1' _ "$work/rot.up" 2>/dev/null &
rp=$!
up "$work/rot.up"
read -r _ re _ <"$pl.d/run.2"
wait "$rp"
check "and the estimate still reads LOG.1 (an unknown target: the default)" "$re" "1024"
# Two runs that both saw the log at 2000 lines: the first moves it, the second
# appends to the new one and moves nothing, so no history is lost.
awk 'BEGIN { for (i = 1; i <= 2000; i++) printf "%d\t2\t0\t1\t5\t3\t0\t-\tklepsydra: r%d\n", 1000 + i, i }' >"$rl"
rm -f -- "${rl:?}.1"
PLOG=$rl pv sleep 1 2>/dev/null &
r1=$!
PLOG=$rl pv sleep 2 2>/dev/null &
r2=$!
wait "$r1" "$r2"
# Which file takes the second line depends on when the second run opened the log.
check "two runs at the threshold: every line kept, the oldest included" \
  "$(cat "$rl.1" "$rl" 2>/dev/null | wc -l) $(cut -f9 "$rl.1" | grep -cx 'klepsydra: r1')" "2002 1"
check "a log not named .tsv is never moved" "$(awk 'BEGIN { for (i = 1; i <= 2000; i++) print i "\t2\t0\t1\t5\t3\t0\t-\tk: x" }' >"$work/rot.txt"; PLOG=$work/rot.txt pv true 2>/dev/null; wc -l <"$work/rot.txt")" "2001"

# The wall's history: JSON lines a reader can parse, written
# only where the history folder exists.
check "no history folder: nothing is written" "$(pv true 2>&1; find "$work/kd" -name '*.jsonl' 2>/dev/null | wc -l)" "0"
mkdir -p "$work/kd/history"
mi 16384 2000
hold2 "$work/h1.up" &
h1=$!
up "$work/h1.up"
CLAUDE_CODE_SESSION_ID=0b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d pv bash -c 'echo "a \"quoted\" \\ target"; sleep 1' >/dev/null 2>&1
wait "$h1"
mi 16384 12000
hf=$(find "$work/kd/history" -name '*.jsonl')
check "one file, named for the UTC day" "$(basename "$hf")" "$(TZ=UTC0 date +%Y-%m-%d).jsonl"
check "every line is one JSON object under 1 KiB" "$(jq -c . "$hf" >/dev/null 2>&1 && echo json) $(awk 'length > 1023' "$hf" | wc -l)" "json 0"
check "the waiter wrote queued, took, then ran, with one id and its session" \
  "$(jq -r 'select(.sid != "") | "\(.e) \(.id | test("^[0-9]+[.][0-9]+$")) \(.sid)"' "$hf" | tr '\n' ' ')" \
  "queued true 0b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d took true 0b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d ran true 0b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d "
check "took says since when, its slots, the pool's size and when the limit ends it, as ran does after" \
  "$(jq -rs 'map(select(.sid != "")) | (.[] | select(.e == "took")) as $t | (.[] | select(.e == "ran")) as $r
    | "\($t.id == $r.id) \($t.t == $r.hold) \($t.wait == $r.wait) \($t.slots | index($r.slot) != null) \($t.of >= ($t.slots | max)) \($t.until - $t.t) \($t.slots == $r.slots)"' "$hf")" \
  "true true true true true 3630 true"
check "a queued line says a took line will follow" "$(jq -r 'select(.e == "queued") | .next' "$hf" | sort -u)" "took"
tk=$(awk -F'\t' '$9 ~ /quoted/ { k = $9 } END { print k }' "$plog")
check "ran carries wait <= hold <= t, its slot, peak, rc, what it waited for and the target (the log's, through JSON)" \
  "$(jq -r --arg tk "$tk" 'select(.e == "ran" and .sid != "") | "\(.k) \(.wait <= .hold and .hold <= .t) \(.slot > 0) \(.peak_mib == null or .peak_mib >= 0) \(.rc) \(.waited_for) \(.target == $tk and ($tk | test("quoted")))"' "$hf")" \
  "lock true true true 0 memory true"
FLEET_HEAVY_SLOTS=1 FLEET_HEAVY_TIMEOUT=77 CLAUDE_CODE_SESSION_ID=2b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d pv sleep 3 2>/dev/null &
hl1=$!
for _ in $(seq 50); do [[ $(slot_held "$pl") == held ]] && break; sleep 0.05; done
for _ in $(seq 40); do grep -q 2b0e1c2d "$hf" && break; sleep 0.05; done
check "a run in progress is in the log before it ends, though it never queued" \
  "$(jq -r 'select(.sid == "2b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d") | "\(.e) \(.slots) \(.of) \(.until - .t)"' "$hf")" "took [1] 1 107"
FLEET_HEAVY_SLOTS=1 CLAUDE_CODE_SESSION_ID=1b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d pv true 2>/dev/null &
hl2=$!
for _ in $(seq 50); do [[ -n $(find "$pl.d" -name 'w.*') ]] && break; sleep 0.1; done
pkill -TERM -P "$hl2" -x timeout 2>/dev/null
wait "$hl1" "$hl2" 2>/dev/null
check "a waiter stopped in line closes its queued line with a left one" \
  "$(jq -r 'select(.sid == "1b0e1c2d-3e4f-4a5b-8c6d-7e8f9a0b1c2d") | "\(.e) \(.rc // "")"' "$hf" | tr '\n' ' ')" "queued  left 143 "
check "a run that did not wait writes no queued line, with no session outside Claude Code" \
  "$(jq -r 'select(.target // "" | test("touch")) | "\(.e) \(.sid) \(.waited_for)"' "$hf" | tr '\n' ' ')" "ran   "
# The process that wrote the took line is long gone when the run ends: its pid
# may be another's, so nothing is sent to it.
printf '#!/bin/bash\nexec bash -x "%s" "$@"\n' "$root/fleet/heavy.sh" >"$work/traced" && chmod +x "$work/traced"
HV=$work/traced KLEPSYDRA_DIR=$work/kd FLEET_HEAVY_SLOTS=1 pv sleep 1 >/dev/null 2>"$work/trace"
tp=$(sed -n 's/^+ teller=//p' "$work/trace")
check "a run's end signals no process that is gone" \
  "$([[ $tp =~ ^[0-9]+$ ]] && echo pid) $(grep -c "^+ wait $tp\$" "$work/trace") $(grep -c "^+ kill $tp\$" "$work/trace")" "pid 1 0"
n0=$(wc -l <"$hf")
[[ -n $hf ]] && : >"$hf.full"
pv true 2>/dev/null
check "a day the hook marked full gets no more lines" "$(wc -l <"$hf")" "$n0"
block() { sed -n '/^# --- klepsydra dir/,/^# --- end klepsydra dir ---$/p' "$1"; }
check "the klepsydra dir block is the fleet hook's" "$(block "$root/fleet/heavy.sh")" "$(block "$root/hooks/klepsydra-fleet.sh")"

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
