#!/usr/bin/env bash
# Run COMMAND in a slot of the fleet's heavy pool.
#
# Slots. Slot 1 is FLEET_HEAVY_LOCK itself, so a bare `flock -o` on that file
# (briefs, other repos' Makefiles) still takes a slot; slots 2..N are LOCK.2 ..
# LOCK.N. N comes from the machine: the tightest memory cap over this process
# (MemTotal and every enclosing cgroup's memory.max) per FLEET_HEAVY_SLOT_MIB (a
# cap up to a twentieth of a slot short of one more still gets it, #1013), at
# most half the CPUs it may use and FLEET_HEAVY_SLOTS, at least 1.
#
# Admission. A run alone in the pool always starts. Beside others it starts
# only when the room left covers its estimate: the least of MemAvailable and,
# per capped cgroup, the cap less its kept memory (anon, shmem, kernel: page
# cache is reclaimed first), each less FLEET_HEAVY_MARGIN_PCT of its total,
# then less what the runs already in the pool may still take (their estimate
# past their current use; a slot held by a bare flock counts
# FLEET_HEAVY_DEFAULT_MIB). Memory pressure (PSI some avg10) past
# FLEET_HEAVY_MEM_PSI, or CPU pressure past FLEET_HEAVY_CPU_PSI, also waits.
# A target's estimate is the highest peak of its last five clean runs in the
# log (exit 0, two samples or more), else FLEET_HEAVY_DEFAULT_MIB; any other
# run among its last five may raise it, never lower it. FLEET_HEAVY_MIN_MIB, a
# whole number, raises the estimate to at least that (the caller's own need,
# which also covers a target the log has not learned); a higher learned one stays.
# FLEET_HEAVY_TRY=1 makes one admission try and never waits past one poll for
# the door: a run that cannot start now (one in line before it, the door still
# held, no free slot, no room) exits 75 without running COMMAND, and appends
# why to FLEET_HEAVY_TRY_FILE when that is set, so a caller tells the refusal
# from COMMAND's own exit 75. A malformed value of either is refused (exit 2).
# COMMAND sees none of the three: they were for this admission.
#
# The line. Waiters hold tickets in LOCK.d (live until the expiry each rewrites
# every poll) and agents take turns (#1065): first the agent (Claude Code session)
# with the fewest runs in the pool, then the one that has waited longest: since
# its ticket came, or since its agent last had a slot when that is later. So an agent alone gets every slot, and one
# with many tickets holds up no other. A waiter that holds a slot while it waits for
# room keeps its turn. Only the first in line takes slots,
# holding the door (LOCK.door) for one admission try at a time. It keeps
# each slot that frees until its run fits or runs alone, so later heavy.sh runs
# never overtake it; on slot 1 it waits in the kernel's queue beside bare
# flocks. It says what it waits for, again whenever that changes; a wait for memory
# also when the room moved 256 MiB or FLEET_HEAVY_SAY_S passed since it last said so.
#
# The log. Each run appends one line to FLEET_HEAVY_LOG (moved to LOG.1 past
# 2000 lines), tab-separated: end
# time, slot, seconds waited, seconds run, peak MiB of its processes (resident anon
# plus shmem over its process group and descendants, sampled every
# FLEET_HEAVY_SAMPLE_S), samples taken, exit code, what it waited for, and its
# target (repo: command, its arguments quoted). Readings come from files: no process is started to take one.
# Before it waits, a run says how long its target usually takes and the longest it took
# (the last 20 on record, less those the pool's own limit ended: 124, 137), when that is a
# minute or more. The fleet guard reads the same runs to refuse a timeout around this
# script that would end sooner (fleet_guard.py's short_timeout, #953).
#
# Kept from the single lock: it refuses to wait on a slot one of its own
# callers holds (an outer flock on the same file would wait forever). The slot
# stays with this script, never with COMMAND, so nothing COMMAND leaves running
# keeps it (as flock -o). COMMAND runs under timeout, in a session and process group
# of its own: at the limit all of that group gets TERM, then KILL after FLEET_HEAVY_KILL_S.
# INT, TERM or HUP here (Ctrl-C, a stopped tool call) is passed on to that group
# as TERM, which a script's background job never ignores; setpriv --pdeathsig
# TERM delivers the same TERM to timeout if this script dies by SIGKILL.
# FLEET_HEAVY_PROBE=1 prints the pool's sizing and exits.
# Usage: fleet heavy COMMAND [ARGS...]; an option is refused, but for --help.
set -u
# One brace group to the end: bash parses it whole before it runs any of it, so
# a file rewritten in place during a run (up to an hour) cannot change what runs.
{
lock=${FLEET_HEAVY_LOCK:-/tmp/fleet-heavy.lock}
# Through a symlinked name the pool's other files sit beside the real one.
[[ -L $lock ]] && { lock=$(readlink -f -- "$lock") || { echo "heavy.sh: cannot resolve $FLEET_HEAVY_LOCK" >&2; exit 2; }; }
limit=${FLEET_HEAVY_TIMEOUT:-3600}
grace=${FLEET_HEAVY_KILL_S:-30}
runlog=${FLEET_HEAVY_LOG:-${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}/heavy-runs.tsv}
cgroot=${FLEET_CGROUP_ROOT:-/sys/fs/cgroup}
meminfo=${FLEET_HEAVY_MEMINFO:-/proc/meminfo}
psidir=${FLEET_HEAVY_PSI_DIR:-/proc/pressure}
num() { # VALUE DEFAULT: REPLY is VALUE when it is a whole number, else DEFAULT
  if [[ $1 =~ ^[0-9]+$ ]]; then REPLY=$((10#$1)); else REPLY=$2; fi
}
num "${FLEET_HEAVY_SLOTS:-}" 4; slots_max=$REPLY
num "${FLEET_HEAVY_SLOT_MIB:-}" 2048; slot_mib=$REPLY
# 1,837 logged runs (2026-12-23): median 299 MiB, 95% under 964, 4.6% over 1,024. At
# 1,536 a second unknown run rarely fitted beside the workers (#1013).
num "${FLEET_HEAVY_DEFAULT_MIB:-}" 1024; default_mib=$REPLY
num "${FLEET_HEAVY_MARGIN_PCT:-}" 10; margin_pct=$REPLY
num "${FLEET_HEAVY_MEM_PSI:-}" 10; mem_psi=$REPLY
num "${FLEET_HEAVY_CPU_PSI:-}" 80; cpu_psi=$REPLY
num "${FLEET_HEAVY_POLL_S:-}" 2; poll=$REPLY
num "${FLEET_HEAVY_SAMPLE_S:-}" 2; sample=$REPLY
num "${FLEET_HEAVY_SAY_S:-}" 300; say_s=$REPLY
(( slots_max >= 1 && slot_mib >= 1 && poll >= 1 && sample >= 1 && say_s >= 1 )) ||
  { echo "heavy.sh: FLEET_HEAVY_SLOTS, _SLOT_MIB, _POLL_S, _SAMPLE_S and _SAY_S must be 1 or more" >&2; exit 2; }
# Unlike the knobs above, a caller's floor or try that is malformed is refused, not
# defaulted: a mistyped need would admit a run the caller sized too small.
floor=0
if [[ -n ${FLEET_HEAVY_MIN_MIB:-} ]]; then
  [[ $FLEET_HEAVY_MIN_MIB =~ ^[0-9]{1,9}$ ]] ||
    { echo "heavy.sh: FLEET_HEAVY_MIN_MIB must be a whole number of MiB (at most 9 digits), not '$FLEET_HEAVY_MIN_MIB'" >&2; exit 2; }
  floor=$((10#$FLEET_HEAVY_MIN_MIB))
fi
case ${FLEET_HEAVY_TRY:-} in
  '' | 0) try=0 ;;
  1) try=1 ;;
  *) echo "heavy.sh: FLEET_HEAVY_TRY must be 1 or 0, not '$FLEET_HEAVY_TRY'" >&2; exit 2 ;;
esac
usage="usage: fleet heavy COMMAND [ARGS...] (runs COMMAND once it has a slot in the heavy pool; FLEET_HEAVY_PROBE=1 fleet heavy prints the pool's size)"
# An option is never a command: without this it waited in line to run a program of that name.
case ${1:-} in
  -h | --help) echo "$usage"; exit 0 ;;
  -*) printf 'heavy.sh: no such option: %s\n%s\n' "$1" "$usage" >&2; exit 2 ;;
esac
[[ ${FLEET_HEAVY_PROBE:-} == 1 ]] || (( $# )) || { echo "$usage" >&2; exit 2; }
t0=$EPOCHREALTIME

# The wall's history: a "queued" line when a run must wait, a "took" line when
# it has its slot (so the wall knows a run in progress, #974) and a "ran" line
# when it ends, in KLEPSYDRA_DIR/history/YYYY-MM-DD.jsonl (the UTC day), appended under that folder's .lock. Skipped where there is no history
# folder (TIGRIS, CI), and for a day the hook has marked full.
# --- klepsydra dir: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-browser.sh and statusline/klepsydra-statusline.sh ---
# The overlay's app-local-data dir, named for the bundle identifier in
# src-tauri/tauri.conf.json. Not the install dir: the uninstaller's "delete app
# data" reaches only this one, and a per-machine install cannot be written to.
# Under WSL the overlay is a Windows app, so the hook writes across to it. On
# Linux, Tauri honours XDG_DATA_HOME only when it is absolute, and so must we,
# or the readings land under whatever directory Claude Code is running in.
if [[ -z "${KLEPSYDRA_DIR:-}" ]]; then
  osrelease=""
  { read -r osrelease </proc/sys/kernel/osrelease; } 2>/dev/null  # builtin: no process per run
  if [[ "$osrelease" == *[Mm]icrosoft* ]]; then
    if [[ -n "${USER:-}" ]]; then
      KLEPSYDRA_DIR="/mnt/c/Users/$USER/AppData/Local/dev.ajsoftworks.klepsydra"
    fi
  else
    data_home="${HOME:-}/.local/share"
    [[ "${XDG_DATA_HOME:-}" == /* ]] && data_home="$XDG_DATA_HOME"
    [[ "$data_home" == /* ]] && KLEPSYDRA_DIR="$data_home/dev.ajsoftworks.klepsydra"
  fi
fi
# --- end klepsydra dir ---
sid=""
[[ ${CLAUDE_CODE_SESSION_ID:-} =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] && sid=$CLAUDE_CODE_SESSION_ID
# --- day line: identical in fleet/heavy.sh and fleet/lib.sh ---
# One line, {"v":1,"t":T,"k":KIND,FIELDS}, in the wall's day log
# KLEPSYDRA_DIR/history/YYYY-MM-DD.jsonl (T's UTC day), under that folder's .lock.
day_line() { # T KIND JSON-FIELDS
  local h=${KLEPSYDRA_DIR:-}/history day hl
  [[ -n ${KLEPSYDRA_DIR:-} && -d $h ]] || return 0
  TZ=UTC0 printf -v day '%(%Y-%m-%d)T' "$1"
  [[ -e $h/$day.jsonl.full ]] && return 0 # the hook's prune marks a day past 16 MiB
  [[ -L $h || -L $h/$day.jsonl ]] && return 0 # a link is followed nowhere, as history_append
  # Opened and closed by hand: a {var} redirection on a command leaves its
  # descriptor open after it (bash's varredir_close is off), and with it the flock.
  { exec {hl}>>"$h/.lock"; } 2>/dev/null || return 0
  { flock -w 5 "$hl" && printf '{"v":1,"t":%s,"k":"%s",%s}\n' "$1" "$2" "$3" >>"$h/$day.jsonl"; } 2>/dev/null
  exec {hl}>&-
  return 0
}
# --- end day line ---
hist() { day_line "$1" lock "$2"; } # T JSON-FIELDS
jstr() { # TEXT: REPLY, TEXT as a JSON string's body
  local t=${1//\\/\\\\}
  t=${t//\"/\\\"}
  REPLY=${t//[[:cntrl:]]/ }
}

# --- readings (each helper leaves its answer in REPLY) ---

# The cgroup this script runs in, as a path under $cgroot.
cg=${FLEET_HEAVY_CGROUP:-}
if [[ -z $cg ]]; then
  { while IFS=: read -r h _ p; do [[ $h == 0 ]] && cg=$p; done <"/proc/$$/cgroup"; } 2>/dev/null
fi
sum_keys() { # FILE KEY...: the sum of those keys' numbers ("Key: N kB" or "key N"); fails when none is there
  local f=$1 k v s=0 n=0
  shift
  local -A want=()
  for k; do want[$k]=1; done
  { while read -r k v _; do
      k=${k%:}
      [[ -n ${want[$k]-} && $v =~ ^[0-9]+$ ]] && { s=$((s + v)); n=$((n + 1)); }
    done <"$f"; } 2>/dev/null
  REPLY=$s
  (( n ))
}
# caps: "name cap_mib kept_mib" for each memory-capped cgroup over this one, leaf first.
caps=()
read_caps() {
  local p=$cg max
  caps=()
  while [[ -n $p && $p != / ]]; do
    max=""
    { read -r max <"$cgroot$p/memory.max"; } 2>/dev/null
    if [[ $max =~ ^[0-9]+$ ]]; then
      sum_keys "$cgroot$p/memory.stat" anon shmem kernel || REPLY=0
      caps+=("${p##*/} $((max >> 20)) $((REPLY >> 20))")
    fi
    p=${p%/*}
  done
}
mem_total=0 mem_avail=0
read_meminfo() {
  local k v
  { while read -r k v _; do
      case $k in MemTotal:) mem_total=$((v >> 10)) ;; MemAvailable:) mem_avail=$((v >> 10)) ;; esac
    done <"$meminfo"; } 2>/dev/null
}
# The CPUs this script may use: its affinity list, less any cgroup cpu.max quota.
count_cpus() {
  local l="" r a b n=0 p=$cg q per
  { while read -r a b; do [[ $a == Cpus_allowed_list: ]] && l=$b; done <"/proc/$$/status"; } 2>/dev/null
  local IFS=,
  for r in $l; do
    if [[ $r =~ ^([0-9]+)-([0-9]+)$ ]]; then n=$((n + BASH_REMATCH[2] - BASH_REMATCH[1] + 1))
    elif [[ $r =~ ^[0-9]+$ ]]; then n=$((n + 1)); fi
  done
  IFS=' '
  while [[ -n $p && $p != / ]]; do
    q="" per=""
    { read -r q per <"$cgroot$p/cpu.max"; } 2>/dev/null
    if [[ $q =~ ^[0-9]+$ && $per =~ ^[1-9][0-9]*$ ]]; then
      q=$(( (q + per - 1) / per ))
      (( n == 0 || q < n )) && n=$q
    fi
    p=${p%/*}
  done
  REPLY=$(( n > 0 ? n : 1 ))
}
psi10() { # FILE: the whole part of its "some avg10", else 0
  local k a
  REPLY=0
  { read -r k a _ <"$1"; } 2>/dev/null && [[ $k == some && $a =~ ^avg10=([0-9]+) ]] && REPLY=${BASH_REMATCH[1]}
  return 0
}
slotfile() { if (( $1 == 1 )); then REPLY=$lock; else REPLY=$lock.$1; fi; } # K
extra=()
extra_slots() { # extra: the slots past this caller's N that have a file, made by a caller sized for more
  local f k
  extra=()
  for f in "$lock".[0-9]*; do
    k=${f##*.}
    [[ -f $f && $k =~ ^[0-9]+$ ]] && (( k > n )) && extra+=("$k")
  done
}
ppid() { # PID: its parent's pid
  local k v
  { while read -r k v; do [[ $k == PPid: ]] && { REPLY=$v; return 0; }; done <"/proc/$1/status"; } 2>/dev/null
  return 1
}
alive() { [[ $1 =~ ^[1-9][0-9]*$ && -d /proc/$1 ]]; }
runs_heavy() { # PID: alive and running heavy.sh (a run ticket's pid, reused after a SIGKILL, is not)
  local a
  local -a args=()
  alive "$1" || return 1
  { mapfile -d '' args <"/proc/$1/cmdline"; } 2>/dev/null
  for a in "${args[@]}"; do [[ $a == *heavy.sh ]] && return 0; done
  return 1
}

# --- the pool's size ---

read_meminfo; read_caps
cap=$mem_total
for c in "${caps[@]}"; do c=${c#* }; c=${c%% *}; (( cap == 0 || c < cap )) && cap=$c; done
if [[ ${FLEET_HEAVY_CPUS:-} =~ ^[1-9][0-9]*$ ]]; then ncpu=$FLEET_HEAVY_CPUS; else count_cpus; ncpu=$REPLY; fi
# A cap moves by some MiB with MemTotal and the orchestrator's peak: 26 MiB short of
# two slots cost every worker the second (#1013). Not rounding: 5,120 MiB stays 2.
n=$(( (cap + slot_mib / 20) / slot_mib ))
(( n > ncpu / 2 )) && n=$(( ncpu / 2 ))
(( n > slots_max )) && n=$slots_max
(( n < 1 )) && n=1
if [[ ${FLEET_HEAVY_PROBE:-} == 1 ]]; then
  printf 'slots=%s cap_mib=%s cpus=%s slot_mib=%s\n' "$n" "$cap" "$ncpu" "$slot_mib"
  exit 0
fi

# --- the target and its estimate ---

repo="" d=$PWD l=""
while [[ -n $d ]]; do
  if [[ -d $d/.git ]]; then repo=${d##*/}; break
  elif [[ -f $d/.git ]]; then
    { read -r l <"$d/.git"; } 2>/dev/null
    l=${l#gitdir: }
    if [[ $l == */.git/worktrees/* ]]; then l=${l%%/.git/worktrees/*}; repo=${l##*/}; else repo=${d##*/}; fi
    break
  fi
  d=${d%/*}
done
printf -v key '%q ' "$@" # quoted, so `a "b c"` and `a b c` are different targets
key="${repo:-${PWD##*/}}: ${key% }"
key=${key//[$'\t\n\r']/ }
key=${key:0:200}
# A run that ended well (exit 0) with two samples or more fills the window of
# five; any other run (failed, stopped, too short to sample twice) may raise the
# estimate while it is among the target's last five runs, never lower it.
est=0 lines=0
peaks=() recent=() took=()
for f in "$runlog.1" "$runlog"; do # the rotated half first, so the newest five win
  [[ -r $f ]] || continue
  while IFS=$'\t' read -r _ _ _ ran pk smp rc _ k; do
    [[ $f == "$runlog" ]] && lines=$((lines + 1))
    [[ $k == "$key" ]] || continue
    if [[ $ran =~ ^[0-9]+$ && $rc != 124 && $rc != 137 ]]; then
      took+=("$((10#$ran))")
      (( ${#took[@]} > 20 )) && took=("${took[@]:1}")
    fi
    [[ $pk =~ ^[0-9]+$ ]] || continue
    if [[ $rc == 0 && $smp =~ ^[0-9]+$ ]] && (( smp >= 2 )); then
      peaks+=("$pk"); recent+=(0)
      (( ${#peaks[@]} > 5 )) && peaks=("${peaks[@]:1}")
    else
      recent+=("$pk")
    fi
    (( ${#recent[@]} > 5 )) && recent=("${recent[@]:1}")
  done <"$f"
done
for c in "${peaks[@]}"; do (( c > est )) && est=$c; done
(( ${#peaks[@]} )) || est=$default_mib
for c in "${recent[@]}"; do (( c > est )) && est=$c; done
(( est < floor )) && est=$floor
span() { if (( $1 < 120 )); then REPLY="$1 s"; else REPLY="$(( ($1 + 30) / 60 )) min"; fi; } # SECONDS
if (( ${#took[@]} && ! try )); then
  sorted=()
  for c in "${took[@]}"; do # an insertion sort: twenty at most, and no process
    for (( k = ${#sorted[@]}; k > 0 && sorted[k - 1] > c; k-- )); do sorted[k]=${sorted[k - 1]}; done
    sorted[k]=$c
  done
  if (( sorted[-1] >= 60 )); then
    span "${sorted[${#sorted[@]} / 2]}"; c=$REPLY
    span "${sorted[-1]}"
    # "running ", as every progress line: techne's quality/run.py tells them from errors by it.
    echo "heavy.sh: running this usually takes $c, at longest $REPLY (runs on record: ${#took[@]}), after any wait for a slot" >&2
  fi
fi

# --- the pool's files ---

{ exec {fd1}>>"$lock"; } 2>/dev/null || { echo "heavy.sh: cannot open $lock" >&2; exit 2; }
door=$lock.door dir=$lock.d
{ exec {doorfd}>>"$door"; } 2>/dev/null || { echo "heavy.sh: cannot open $door" >&2; exit 2; }
declare -A sfd=([1]=$fd1) have=()
open_slot() { # K: an open descriptor on slot K in sfd[K]
  [[ -n ${sfd[$1]-} ]] && return 0
  local f
  slotfile "$1"
  { exec {f}>>"$REPLY"; } 2>/dev/null || return 1
  sfd[$1]=$f
}
drop_slot() { # K: let slot K go (closing the only descriptor on it releases a flock taken through it)
  [[ -n ${sfd[$1]-} ]] || return 0
  local f=${sfd[$1]}
  exec {f}>&-
  unset 'sfd[$1]' 'have[$1]'
}
# Tickets live in a folder only this user owns; without one the line has no order.
[[ -d $dir ]] || mkdir -m 700 -- "$dir" 2>/dev/null
[[ -d $dir && ! -L $dir && -O $dir && -w $dir ]] || dir=""

# Refuse a slot a caller holds: a caller with a pool file open that is busy is
# past its own flock on it (heavy.sh above us, or an outer `flock` on the file).
a=$$ refuse=""
while ppid "$a" && a=$REPLY && [[ $a =~ ^[0-9]+$ ]] && (( a > 1 )); do
  for l in /proc/"$a"/fd/*; do
    for f in "$lock" "$lock".[0-9]*; do
      [[ -e $f && $l -ef $f ]] || continue
      { exec {t}>>"$f"; } 2>/dev/null || continue
      flock -n "$t"; rc=$?
      exec {t}>&-
      (( rc == 0 )) && continue
      (( rc == 1 )) || { echo "heavy.sh: flock failed (exit $rc) on $f" >&2; exit 2; }
      refuse=$f
      break 2
    done
  done 2>/dev/null
  [[ -n $refuse ]] && { echo "heavy.sh: a caller (pid $a) already holds $refuse; run this bare (a klepsydra make target given FLEET_HEAVY_HELD=1 runs in the caller's slot)" >&2; exit 2; }
done

# --- the line and admission ---

mytk="" nap="" head="" queued=0 myns=""
# A waiter rewrites its ticket every poll: "EXPIRY NS AGENT HOLDS TARGET" (HOLDS: 1 while it keeps a slot until it fits), EXPIRY its own
# poll's five rounds (at least 30 s) from now, so a reader with a shorter poll
# never takes a slower waiter for gone. A pid alone could be reused, or belong
# to another pid namespace sharing this /tmp (NS: the waiter's), so a ticket is
# stale once it expires, or at once when its pid is gone from this namespace.
ttl=$(( poll * 5 > 30 ? poll * 5 : 30 ))
turns_said="" told=0 # the first six times it had to wait its turn, for the wall's history: when, how many went first, and why
agent=${sid:--} # every run outside Claude Code counts as one agent, "-"
# 1 once this run had its turn, got a slot and did not fit. A slot it only caught between
# tries is not that: the turn may have passed to another agent as the slot came free.
keeps_turn=0
pidns() { # myns: this script's pid namespace number (one process, once)
  [[ -n $myns ]] && return 0
  myns=$(readlink /proc/$$/ns/pid 2>/dev/null)
  myns=${myns//[!0-9]/}
  : "${myns:=0}"
}
snooze() { # S: sleep S seconds with no process started per sleep
  [[ -n $nap ]] || exec {nap}<> <(:)
  read -rt "$1" -u "$nap" _
}
fresh() { # TICKET: 0 live (this waiter's own always is), 1 stale, 2 not yet written (skipped, kept); REPLY its agent, holds
  local exp="" ns="" pid=${1##*.}
  REPLY=$agent holds=$keeps_turn
  [[ $1 == "$mytk" ]] && return 0
  { read -r exp ns REPLY holds _ <"$1"; } 2>/dev/null
  if [[ ! $exp =~ ^[0-9]+$ ]]; then
    alive "$pid" && return 2
    return 1
  fi
  (( EPOCHSECONDS > exp )) && return 1
  if ! alive "$pid"; then pidns; [[ $ns == "$myns" ]] && return 1; fi
  return 0
}
# Written in place (1<>, no truncation; the line's length never changes), so a
# reader never finds it empty mid-write and takes it for stale.
beat() { [[ -n $mytk ]] && { printf '%s %s %s %s %s\n' $(( EPOCHSECONDS + ttl )) "$myns" "$agent" "$keeps_turn" "$key" 1<>"$mytk"; } 2>/dev/null; } # write (or rewrite) this waiter's ticket
# LOCK.d/turns: "AGENT TIME PID SLOT NS" for each run started, written with the door held,
# and one with SLOT 0 as it ends (lost when a start is written at that moment: its start then
# counts). PID and SLOT are 0 once another run has had that slot.
declare -A ran=() last=() served=()
pool=() # the agents of the runs in the pool, oldest start first
slot_held() { # K: whether any process holds its flock, seen alike from every pid namespace
  local fd rc
  slotfile "$1"
  { exec {fd}<"$REPLY"; } 2>/dev/null || return 1
  flock -ns "$fd"; rc=$?
  exec {fd}<&-
  (( rc != 0 ))
}
read_turns() { # ran, last: per agent, its runs in the pool now and when it last had a slot
  local a at pid k ns p now=${EPOCHREALTIME//[!0-9]/}
  pidns
  ran=() last=() pool=()
  { while read -r a at pid k ns; do
      [[ -n $a && $at =~ ^[1-9][0-9]{15}$ && $pid =~ ^[0-9]+$ && $k =~ ^[0-9]{1,4}$ ]] || continue
      # One still to come is from before the clock went back.
      (( at <= now && at > ${last[$a]:-0} )) && last[$a]=$at
      [[ $k == 0 ]] && continue
      p=""
      read -r p _ <"$dir/run.$k"
      # Waiters in every pid namespace must count a run alike, or two could each wait for the
      # other: one whose heavy.sh is not seen alive from here counts while its slot is held.
      [[ $p == "$pid" ]] && { { [[ $ns == "$myns" ]] && runs_heavy "$pid"; } || slot_held "$k"; } && ran[$a]=$(( ${ran[$a]:-0} + 1 )) && pool+=("$a")
    done <"$dir/turns"; } 2>/dev/null
}
took_turn() { # this run, in slot $mine, into turns; of the ended ones only each agent's newest stays
  local i a at pid k ns out="" past=0 old=() now=${t1//[!0-9]/}
  local -A newer=([$agent]=1)
  pidns
  { mapfile -t old <"$dir/turns"; } 2>/dev/null
  for (( i = ${#old[@]} - 1; i >= 0; i-- )); do
    read -r a at pid k ns <<<"${old[i]}"
    [[ $k =~ ^[0-9]{1,4}$ ]] || continue
    [[ $k == "$mine" ]] && pid=0 k=0
    if [[ $k == 0 ]]; then
      [[ -n ${newer[$a]-} ]] || (( ++past > 120 )) && continue
    fi
    [[ $at =~ ^[1-9][0-9]{15}$ ]] && (( at <= now )) && newer[$a]=1
    out="$a $at $pid $k $ns"$'\n'$out
  done
  { printf '%s%s %s %s %s %s\n' "$out" "$agent" "${t1//[!0-9]/}" "$$" "$mine" "$myns" >"$dir/turns.$$" && mv -fT -- "$dir/turns.$$" "$dir/turns"; } 2>/dev/null && return 0
  rm -f -- "$dir/turns.$$" # a folder in its place, or a full disk
}
tks=() whose=() holder_at=-1 # the live tickets as they came, their agents, and which one keeps a slot (-1: none)
next_turn() { # REPLY: whose turn it is, an index of tks (none of served's), -1 when none is left
  local i r l at b=-1 br=0 bl=0
  # One that keeps a slot while it waits for room keeps its turn: passed by each new
  # agent, a run that needs much memory would start last (#1065).
  REPLY=$holder_at
  (( holder_at >= 0 )) && [[ -z ${served[$holder_at]-} ]] && return 0
  for i in "${!tks[@]}"; do
    [[ -n ${served[$i]-} ]] && continue
    # Since when it waits: this ticket's arrival, or its agent's last slot when that is later.
    # So an agent seen for the first time does not pass one that has waited longer.
    r=${ran[${whose[i]}]:-0} l=${last[${whose[i]}]:-0} at=${tks[i]##*/w.}
    at=${at%%.*}
    [[ $at =~ ^[1-9][0-9]{0,15}$ ]] && (( at > l )) && l=$at
    (( b >= 0 && (r > br || (r == br && l >= bl)) )) && continue
    b=$i br=$r bl=$l
  done
  REPLY=$b
}
# A ticket with no agent is of the version before, whose waiters go by arrival alone. While
# one waits all do, or it and the head chosen here could each wait for the other.
by_arrival=0
first_in_line() { # head: the live ticket whose turn it is ("" when none); stale ones are removed
  local t holds
  head="" tks=() whose=() holder_at=-1 by_arrival=0
  [[ -n $dir ]] || return 0
  for t in "$dir"/w.*; do
    [[ -e $t ]] || continue
    fresh "$t"
    case $? in
      0) tks+=("$t"); whose+=("$REPLY")
        [[ $holds == 1 ]] && (( holder_at < 0 )) && holder_at=$(( ${#tks[@]} - 1 ))
        [[ $REPLY =~ ^(-|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$ ]] || by_arrival=1 ;;
      1) rm -f -- "${t:?}" ;;
    esac
  done
  (( ${#tks[@]} )) || return 0
  head=${tks[0]}
  (( by_arrival || ${#tks[@]} == 1 )) && return 0
  read_turns
  served=()
  next_turn
  head=${tks[REPLY]}
}
# As if no one else came and the runs in the pool ended in the order they started.
behind() { # after first_in_line: REPLY, how many go before mine as the line stands; why, the first one's reason
  local i c=0 h="" now=${EPOCHREALTIME//[!0-9]/} full=${#pool[@]}
  (( full )) || full=1
  why="it came first"
  if (( by_arrival )); then
    for i in "${!tks[@]}"; do [[ ${tks[i]} == "$mytk" ]] && break; c=$((c + 1)); done
    REPLY=$c
    return 0
  fi
  served=()
  while next_turn; i=$REPLY; (( i >= 0 )) && [[ ${tks[i]} != "$mytk" ]]; do
    if (( c == 0 )); then
      h=${whose[i]}
      if (( i == holder_at )); then why="it keeps a slot until it fits"
      elif [[ $h == "$agent" ]]; then why="this agent's own, queued before"
      elif (( ${ran[$h]:-0} < ${ran[$agent]:-0} )); then why="its agent has ${ran[$h]:-0} running, this one ${ran[$agent]}"
      elif [[ ! ${tks[i]} < $mytk ]]; then why="its agent has waited longer for a turn"; fi
    fi
    h=${whose[i]} served[$i]=1 c=$((c + 1))
    last[$h]=$(( now + 2 * c )) ran[$h]=$(( ${ran[$h]:-0} + 1 )) pool+=("$h")
    (( ${#pool[@]} > full )) || continue
    h=${pool[0]} pool=("${pool[@]:1}") # its slot is free: that agent had its turn
    ran[$h]=$(( ${ran[$h]} - 1 )) last[$h]=$(( now + 2 * c + 1 ))
  done
  REPLY=$c
}
lockers() { # FILE: REPLY, each pid (other than this script) whose open descriptor on FILE holds its flock, "(stopped)" when stopped
  local l q fd k st s=""
  REPLY=""
  for l in /proc/[0-9]*/fd/*; do
    [[ $l -ef $1 ]] || continue
    q=${l#/proc/}; fd=${q##*/}; q=${q%%/*}
    [[ $q == "$$" || " $s " == *" $q "* ]] && continue
    # Clear k before reading fdinfo: a closing fd disappears before read
    # runs, leaving local k unset under set -u or carrying a prior match.
    k=""
    { while read -r k _; do [[ $k == lock: ]] && break; done <"/proc/$q/fdinfo/$fd"; } 2>/dev/null
    [[ $k == lock: ]] || continue
    s+=" $q" st=""
    { read -r st <"/proc/$q/stat"; } 2>/dev/null
    st=${st##*) }
    [[ ${st:0:1} == [Tt] ]] && q+=" (stopped)"
    REPLY+="${REPLY:+, }$q"
  done 2>/dev/null
}
holder() { # K: REPLY, who holds slot K, for a message
  local pid e cur pk start rest
  if [[ -n $dir ]] && { read -r pid e cur pk start rest <"$dir/run.$1"; } 2>/dev/null && runs_heavy "$pid" && [[ $start =~ ^[0-9]+$ ]]; then
    REPLY="slot $1 pid $pid (${rest:0:60}, $(( (EPOCHSECONDS - start) / 60 )) min)"
  else
    slotfile "$1"
    lockers "$REPLY"
    REPLY="slot $1 held by pid ${REPLY:-unknown}"
  fi
}
mine=0 exclusive=0 fence=0 waited_for="" said="" said_at=0 said_mib=0
# shellcheck disable=SC2329 # run by the traps below
leave() { # RC: out of the line, its "queued" history line closed by a "left" one
  [[ -n $mytk ]] && rm -f -- "${mytk:?}"
  if (( queued )); then
    jstr "${waited_for:-}"
    hist "$EPOCHSECONDS" "\"e\":\"left\",\"id\":\"$$.${t0%[!0-9]*}\",\"sid\":\"$sid\",\"wait\":${t0%[!0-9]*},\"rc\":$1,\"waited_for\":\"$REPLY\""
  fi
  exit "$1"
}
say() { # CLASS TEXT [MIB]: print TEXT when the reason's class has changed or, given MIB
  # (the room it names), again after say_s, or a tenth of it once MIB moved 256
  local since=$(( EPOCHSECONDS - said_at )) moved=$(( ${3:-0} - said_mib ))
  if [[ $1 == "$said" ]]; then
    [[ -n ${3:-} ]] && (( since >= say_s || (${moved#-} >= 256 && since * 10 >= say_s) )) || return
  fi
  if (( try )); then echo "heavy.sh: not run (FLEET_HEAVY_TRY=1): $2" >&2
  elif [[ -z $said ]]; then echo "heavy.sh: waiting for $lock: $2" >&2
  else echo "heavy.sh: still waiting: $2" >&2; fi
  said=$1 said_at=$EPOCHSECONDS said_mib=${3:-0}
  [[ ",$waited_for," == *",$1,"* ]] || waited_for="${waited_for:+$waited_for,}$1"
}
take() { # FD [WAIT_S]: 0 taken, 1 held by another; any other flock failure ends heavy.sh
  local rc
  if [[ -n ${2:-} ]]; then flock -w "$2" "$1"; else flock -n "$1"; fi
  rc=$?
  (( rc <= 1 )) && return "$rc"
  echo "heavy.sh: flock failed (exit $rc) on a pool file of $lock" >&2
  leave 2
}
# One admission try by the first in line, with the door held: it never blocks.
# It takes the free slots of its own N and keeps them while it waits
# (draining); slots past its N that another caller sized for count as busy
# when held. It admits when it runs alone or fits. Returns 0 with mine set,
# else 1 having said why.
attempt() {
  local k busy=() first=0 room name c cname cmax ckept out=0 list=""
  for (( k = 2; k <= n; k++ )); do
    [[ -n ${have[$k]-} ]] && continue
    open_slot "$k" || continue
    if take "${sfd[$k]}"; then have[$k]=1; else busy+=("$k"); drop_slot "$k"; fi
  done
  extra_slots
  for k in "${extra[@]}"; do
    open_slot "$k" || continue
    take "${sfd[$k]}" || busy+=("$k")
    drop_slot "$k"
  done
  if [[ -z ${have[1]-} ]] && open_slot 1; then
    if take "${sfd[1]}"; then have[1]=1; else busy+=(1); fi
  fi
  if (( ${#have[@]} == 0 )); then
    if [[ $said != slots ]]; then
      for k in "${busy[@]}"; do holder "$k"; list+="$REPLY; "; done
      if (( n == 1 )); then say slots "its one slot is busy: ${list%; }"; else say slots "all $n slots are busy: ${list%; }"; fi
    fi
    return 1
  fi
  for (( k = 2; k <= n; k++ )); do [[ -n ${have[$k]-} ]] && { first=$k; break; }; done
  (( first )) || first=1
  # Is there room for this run's estimate beside the others?
  read_meminfo; read_caps
  room=$(( mem_avail - mem_total * margin_pct / 100 )) name=MemAvailable
  for c in "${caps[@]}"; do
    read -r cname cmax ckept <<<"$c"
    (( cmax - ckept - cmax * margin_pct / 100 < room )) && { room=$(( cmax - ckept - cmax * margin_pct / 100 )); name=$cname; }
  done
  for k in "${busy[@]}"; do reserve "$k"; out=$(( out + REPLY )); done
  # Alone it always runs; one that does not fit even alone runs exclusive,
  # keeping every slot it took, so no bare flock starts beside it.
  if (( ${#busy[@]} == 0 )); then
    mine=$first
    (( room < est && ${#have[@]} > 1 )) && exclusive=1
    fence_slot1 "$room"
    return 0
  fi
  if (( room - out < est )); then
    c="memory: this run needs ~$est MiB, room $(( room - out )) MiB ($room MiB at $name less $out MiB the other runs may still take)"
    (( try )) || c+=${dir:+"; holding the slots that free until it fits or runs alone"}
    say memory "$c" $(( room - out ))
    return 1
  fi
  psi10 "$psidir/memory"
  if (( mem_psi && REPLY > mem_psi )); then say pressure "memory pressure ${REPLY}% (some avg10) over ${mem_psi}%"; return 1; fi
  psi10 "$psidir/cpu"
  if (( cpu_psi && REPLY > cpu_psi )); then say pressure "CPU pressure ${REPLY}% (some avg10) over ${cpu_psi}%"; return 1; fi
  mine=$first
  fence_slot1 $(( room - out ))
}
# What busy slot K may still take, in REPLY: its run's estimate past its current
# use, or FLEET_HEAVY_DEFAULT_MIB when nothing says (a bare flock's run). Slot 1
# counts at least FLEET_HEAVY_DEFAULT_MIB whatever holds it: when its holder
# lets go, a bare flock may take it and checks no memory.
reserve() { # K
  local pid="" e="" cur="" rest
  [[ -n $dir ]] && { read -r pid e cur rest <"$dir/run.$1"; } 2>/dev/null
  if runs_heavy "$pid" && [[ $e =~ ^[0-9]+$ && $cur =~ ^[0-9]+$ ]]; then
    (( $1 == 1 && e < default_mib )) && e=$default_mib
    REPLY=$(( e > cur ? e - cur : 0 ))
  else
    REPLY=$default_mib
  fi
}
# A bare flock on slot 1 checks no memory. A run that leaves less room than a
# bare flock's run is counted at (FLEET_HEAVY_DEFAULT_MIB) keeps slot 1 too,
# when it took it, so none starts beside it.
fence_slot1() { # ROOM
  (( mine != 1 && ! exclusive )) && [[ -n ${have[1]-} ]] && (( $1 - est < default_mib )) && fence=1
  return 0
}

trap 'leave 129' HUP
trap 'leave 130' INT
trap 'leave 143' TERM
# The door is held for one admission try at a time and never across a wait or
# a block, so a first in line that is stopped (Ctrl-Z, SIGSTOP) holds no one
# else's admission; it keeps only the slots it took (fleet doctor warns).
open_door() { exec {doorfd}>&-; exec {doorfd}>>"$door"; } # let the door go (closing the descriptor drops its flock)
first_in_line
# A try waits a poll at most for the door, held only for one admission try.
dw=""; (( try )) && dw=$poll
if [[ -z $head ]] && take "$doorfd" "$dw"; then
  attempt || true
fi
if (( try && ! mine )); then
  if [[ -n $head ]]; then say line "a run is in line before it (pid ${head##*.})"
  elif [[ -z $said ]]; then lockers "$door"; say door "another run is being admitted (pid ${REPLY:-unknown})"; fi
  # Appended, never truncated: the file is the caller's.
  [[ -n ${FLEET_HEAVY_TRY_FILE:-} ]] && { printf 'not run: %s\n' "$waited_for" >>"$FLEET_HEAVY_TRY_FILE"; } 2>/dev/null
  leave 75
fi
if (( ! mine )); then
  queued=1
  # Named for its arrival (microseconds, a fixed 16 digits, whatever the locale), so names sort in order.
  [[ -n $dir ]] && { mytk="$dir/w.${t0//[!0-9]/}.$$"; pidns; }
  # Its ticket is written before the door goes, so no later arrival finds the line empty.
  beat
  open_door
  hist "${t0%[!0-9]*}" "\"e\":\"queued\",\"id\":\"$$.${t0%[!0-9]*}\",\"sid\":\"$sid\",\"next\":\"took\""
  while :; do
    beat
    first_in_line
    # Its ticket gone with its folder (someone cleared the pool's files): make
    # the folder again, else go on with no line rather than wait behind no one.
    if [[ -n $mytk && -z $head ]]; then
      [[ -d $dir ]] || mkdir -m 700 -- "$dir" 2>/dev/null
      if [[ -d $dir && ! -L $dir && -O $dir && -w $dir ]]; then beat; first_in_line; fi
      [[ -z $head ]] && mytk="" dir=""
    fi
    if [[ -z $mytk || $head == "$mytk" ]]; then
      if take "$doorfd"; then
        # Read again with the door held: a run may have started since, and its agent had its turn.
        [[ -n $mytk ]] && first_in_line
        [[ $head == "$mytk" ]] || { open_door; continue; }
        attempt && break
        keeps_turn=$(( ${#have[@]} > 0 ))
        beat # says so before another can take the door
        open_door
        # With no line (no ticket folder) every waiter tries: keep no slot between tries.
        [[ -z $mytk ]] && for k in "${!sfd[@]}"; do drop_slot "$k"; done
      elif [[ $said != door ]]; then
        lockers "$door"; say door "another run is being admitted (pid ${REPLY:-unknown})"
      fi
      # Between tries, outside the door: wait for slot 1 in the kernel's queue
      # beside bare flocks, for a poll at most, else sleep a poll. With no line
      # it dropped slot 1 after its try, so it only sleeps (no busy loop).
      if [[ -n $mytk && -z ${have[1]-} ]] && open_slot 1; then
        take "${sfd[1]}" "$poll" && have[1]=1
      else
        snooze "$poll"
      fi
    else
      # Not first: hold no slot file open, so fleet doctor does not take it for a holder.
      for k in "${!sfd[@]}"; do drop_slot "$k"; done
      keeps_turn=0
      if [[ $said != line ]]; then # worked out only to be said
        behind
        say line "in line behind $REPLY (first: pid ${head##*.}, $why)"
        (( ++told > 6 )) || turns_said+=",[$EPOCHSECONDS,$REPLY,\"$why\"]"
      fi
      snooze "$poll"
    fi
  done
fi
t1=$EPOCHREALTIME
secs() { REPLY=$(( (10#${2//[!0-9]/} - 10#${1//[!0-9]/} + 500000) / 1000000 )); } # FROM TO (EPOCHREALTIME): whole seconds, rounded
secs "$t0" "$t1"; waited_s=$REPLY
# Admitted: keep this slot (every slot taken, when exclusive). The door, the
# other slots and the nap go; kept holds the descriptors COMMAND must not inherit.
kept=() keeps=""
for k in "${!sfd[@]}"; do
  if (( k == mine )) || { (( exclusive )) && [[ -n ${have[$k]-} ]]; } || (( fence && k == 1 )); then
    kept+=("${sfd[$k]}") keeps+="${keeps:+,}$k"
  else drop_slot "$k"; fi
done
# Its tickets, written before the door goes, so no run admitted next reads them
# half written. The sampler rewrites run.N in place (1<>) at this same width.
ticket=""
if [[ -n $dir ]]; then
  took_turn
  ticket=$dir/run.$mine
  { printf '%s %s %10s %10s %s %s\n' "$$" "$est" 0 0 "${t1%[!0-9]*}" "$key" >"$ticket"; } 2>/dev/null || ticket=""
  if (( exclusive )); then
    for k in "${!have[@]}"; do
      (( k == mine )) || { printf '%s 0 0 0 %s %s (alone)\n' "$$" "${t1%[!0-9]*}" "$key" >"$dir/run.$k"; } 2>/dev/null
    done
  elif (( fence )); then
    { printf '%s 0 0 0 %s %s (keeps slot 1: no room for a bare flock)\n' "$$" "${t1%[!0-9]*}" "$key" >"$dir/run.1"; } 2>/dev/null
  fi
fi
exec {doorfd}>&-
[[ -n $nap ]] && exec {nap}>&-
[[ -n $mytk ]] && rm -f -- "${mytk:?}"
mytk=""
if (( exclusive )); then
  echo "heavy.sh: running alone in slot $mine of $n after $waited_s s: its ~$est MiB does not fit beside another run, so it keeps slots $(printf '%s\n' "${!have[@]}" | sort -n | tr '\n' ' ' | sed 's/ $//')" >&2
elif (( queued )); then
  echo "heavy.sh: running in slot $mine of $n after $waited_s s" >&2
fi
# A make target COMMAND runs takes no second lock, and the caller's floor and
# try were for this admission, not for one COMMAND asks for.
export FLEET_HEAVY_HELD=1
unset FLEET_HEAVY_MIN_MIB FLEET_HEAVY_TRY FLEET_HEAVY_TRY_FILE

# Without job control a background job's stdin is /dev/null: keep the caller's, unless it is a
# terminal, whose keys belong to the program in front (a read of them here used to freeze).
[[ -t 0 ]] && exec </dev/null
# A pager would wait there for a key nobody may be there to press, and keep the slot.
[[ -t 1 ]] && export PAGER=cat GIT_PAGER=cat
# With job control (SHELLOPTS, BASH_ENV) the job would lead a group, and setsid below would fork:
# its parent's 0 at once would be read as the run's status.
set +m
# The trap is set first, so a signal before the job starts still stops it.
job="" stopping=0
# shellcheck disable=SC2329 # run by the trap below
stop() { stopping=1; [[ -n $job ]] && kill -TERM -- "$job" 2>/dev/null; }
trap stop INT TERM HUP
me=$BASHPID
# Arm PR_SET_PDEATHSIG=TERM so even SIGKILL on this script triggers timeout's
# group cleanup; checking PPID closes the fork-to-prctl race if this script died first.
# setsid (which keeps the pid here, as the job leads no group) takes the terminal away: in a
# background group there, a command that sets the terminal's modes is stopped for good (#1232).
# shellcheck disable=SC2016 # expanded by the inner sh
(
  for x in "${kept[@]}"; do exec {x}>&-; done
  exec setpriv --pdeathsig TERM sh -c '[ "$PPID" = "$1" ] || exit 1; g=$2 l=$3; shift 3; exec setsid timeout -k "$g" -- "$l" "$@"' _ "$me" "$grace" "$limit" "$@"
) 0<&0 &
job=$!
(( stopping )) && kill -TERM -- "$job" 2>/dev/null

# The sampler: the run's memory (resident anon plus shmem) over its process
# group and every process descended from it, written to the ticket (current and
# peak) every $sample s. It holds no slot, and ends with the run or with this script.
# Never from smaps_rollup, whose PSS would count shared memory once: a process killed
# at the memory cap while its map is read keeps its memory until the read ends, out of
# the kernel's sight, and the kernel then kills an agent too (#471). One such read took up to
# 280 ms here. A read of status holds the memory too, for under 1 ms.
tree_mib() { # ROOT: REPLY, in MiB
  local f l p a i s=0
  local -A par=() grp=()
  for f in /proc/[0-9]*/stat; do
    { read -r l <"$f"; } 2>/dev/null || continue
    p=${f#/proc/}; p=${p%/stat}
    l=${l##*) }
    [[ $l =~ ^[A-Za-z]\ (-?[0-9]+)\ (-?[0-9]+) ]] || continue
    par[$p]=${BASH_REMATCH[1]} grp[$p]=${BASH_REMATCH[2]}
  done
  for p in "${!par[@]}"; do
    if [[ ${grp[$p]} != "$1" ]]; then
      a=$p
      for (( i = 0; i < 64 && a > 1; i++ )); do [[ $a == "$1" ]] && break; a=${par[$a]:-0}; done
      [[ $a == "$1" ]] || continue
    fi
    sum_keys "/proc/$p/status" RssAnon RssShmem || REPLY=0
    s=$((s + REPLY))
  done
  REPLY=$(( s >> 10 ))
}
peakf=""
peakf=$(mktemp "${TMPDIR:-/tmp}/heavy-peak.XXXXXX" 2>/dev/null) || peakf=""
sampler=""
if [[ -n $peakf ]]; then
  (
    for x in "${kept[@]}"; do exec {x}>&-; done
    trap - INT TERM HUP
    pk=-1
    exec {nap}<> <(:)
    read -rt 0.05 -u "$nap" _
    while [[ -d /proc/$me ]] && kill -0 "$job" 2>/dev/null; do
      tree_mib "$job"
      (( REPLY > pk )) && pk=$REPLY
      printf '%s\n' "$REPLY" >>"$peakf" # one line per sample
      [[ -n $ticket ]] && printf '%s %s %10s %10s %s %s\n' "$me" "$est" "$REPLY" "$pk" "${t1%[!0-9]*}" "$key" 1<>"$ticket"
      read -rt "$sample" -u "$nap" _
    done
  ) 2>/dev/null &
  sampler=$!
fi
# Written beside COMMAND, holding no slot, so a busy history lock delays neither
# it nor a signal to it. "until" is when the time limit ends the run: past it, a
# run with no "ran" line was killed.
until=""
[[ $limit =~ ^[0-9]{1,9}$ && $grace =~ ^[0-9]{1,9}$ ]] && (( 10#$limit )) && until=",\"until\":$(( ${t1%[!0-9]*} + 10#$limit + 10#$grace ))"
(
  for x in "${kept[@]}"; do exec {x}>&-; done
  trap - INT TERM HUP
  hist "${t1%[!0-9]*}" "\"e\":\"took\",\"id\":\"$$.${t0%[!0-9]*}\",\"sid\":\"$sid\",\"wait\":${t0%[!0-9]*},\"slots\":[$keeps],\"of\":$n$until${turns_said:+,\"line\":[${turns_said:1}]}"
) &
teller=$!
rc=0
while :; do
  wait "$job"; rc=$?
  kill -0 "$job" 2>/dev/null || break # a trapped signal ended the wait, not the job
done
t2=$EPOCHREALTIME
[[ -n $sampler ]] && { kill "$sampler" 2>/dev/null; wait "$sampler" 2>/dev/null; }
# Long gone as a rule, and its pid may be another process by now: only while it runs.
[[ $'\n'$(jobs -pr)$'\n' == *$'\n'"$teller"$'\n'* ]] && kill "$teller" 2>/dev/null
wait "$teller" 2>/dev/null
peak="" nsamp=0
# Appended, never rewritten: a kill between samples cannot leave it empty.
if [[ -n $peakf ]]; then
  { while read -r l; do [[ $l =~ ^[0-9]+$ ]] && { nsamp=$((nsamp + 1)); (( nsamp == 1 || l > peak )) && peak=$l; }; done <"$peakf"; } 2>/dev/null
  rm -f -- "${peakf:?}"
fi
# No sample (a run shorter than the first, or no temp file): no peak, so the
# estimate is not taught a 0.
[[ $peak =~ ^[0-9]+$ ]] || peak=""
[[ -n $dir ]] && { printf '%s %s 0 0 %s\n' "$agent" "${t2//[!0-9]/}" "$myns" >>"$dir/turns"; } 2>/dev/null
[[ -n $ticket ]] && { : >"$ticket"; } 2>/dev/null
if [[ -n $dir ]]; then
  if (( exclusive )); then
    for k in "${!have[@]}"; do (( k == mine )) || { : >"$dir/run.$k"; } 2>/dev/null; done
  elif (( fence )); then
    { : >"$dir/run.1"; } 2>/dev/null
  fi
fi

jstr "${waited_for:-}"; wf=$REPLY
jstr "$key"
hist "${t2%[!0-9]*}" "\"e\":\"ran\",\"id\":\"$$.${t0%[!0-9]*}\",\"sid\":\"$sid\",\"wait\":${t0%[!0-9]*},\"hold\":${t1%[!0-9]*},\"slot\":$mine,\"slots\":[$keeps],\"peak_mib\":${peak:-null},\"rc\":$rc,\"waited_for\":\"$wf\",\"target\":\"$REPLY\""
# One line per run, appended under a flock on the log. Past 2000 lines the log
# moves to LOG.1 (the older LOG.1 is dropped), decided under that lock from the
# file as it is then, and only while the file locked is still the log: a run
# queued on the old file appends into LOG.1 and moves nothing. Only a .tsv log moves.
if { [[ -d ${runlog%/*} ]] || mkdir -p -- "${runlog%/*}"; } 2>/dev/null && { exec {lf}>>"$runlog"; } 2>/dev/null; then
  secs "$t1" "$t2"
  if flock -w 10 "$lf"; then
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "${t2%[!0-9]*}" "$mine" "$waited_s" "$REPLY" \
      "${peak:--}" "$nsamp" "$rc" "${waited_for:--}" "$key" >&"$lf"
    if (( lines >= 1999 )) && [[ $runlog == *.tsv && /proc/$$/fd/$lf -ef $runlog ]]; then
      lines=0
      { while IFS= read -r _; do lines=$((lines + 1)); done <"$runlog"; } 2>/dev/null
      (( lines >= 2000 )) && mv -f -- "$runlog" "$runlog.1" 2>/dev/null
    fi
  fi
  exec {lf}>&-
fi
exit "$rc"
}
