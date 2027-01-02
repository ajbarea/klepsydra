#!/usr/bin/env bash
# tmux-watch.sh: the fleet's tmux server watchdog, run each minute by
# fleet-tmux-watch.timer. The server's pid, process start, boot and start time
# (epoch) are kept in tmux-server. Once that server has ended on the same boot, a
# crash record naming its pid and dated after it started (WSL's crash dump in
# wsl-crashes, or WSL's CaptureCrash line in the journal) means it crashed, and
# `fleet recover` relaunches the agents whose sessions are gone. Its tabs need
# Windows interop, which a systemd unit lacks: WSL_INTEROP is set to init's own
# interop socket and checked first. A recover that cannot reach Windows or leaves
# an agent NOT STARTED is tried again each minute, FLEET_RECOVER_TRIES times. A
# server that ended with no crash record (kill-server, its last pane closed, or a
# kill that leaves no core, such as the OOM killer's) is not recovered here: a
# person may have ended it (fleet keepalive does, when no orchestrator runs). It is logged with what is known of the end
# (server_ended, lib.sh): the minute, who ran, the last panes it opened, and
# whether the log holds a kill for want of memory. A new boot with no crash for
# that server in the previous boot's journal is left to fleet keepalive, which runs `fleet recover` when an engine has room.
set -u
FLEET_TARGET=fleet::tmux-watch
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
STATE_F=$FLEET_STATE/tmux-server
RECOVER=${FLEET_RECOVER:-$here/recover.sh}
# A crash not found leaves the fleet down, so its look may take long; one that never ends would hold
# every later look back, and keepalive's recover, which waits for this service.
FLEET_CRASH_WAIT=${FLEET_CRASH_WAIT:-900}
PENDING=$FLEET_STATE/tmux-recover.pending # "PID TRIES": a recover not yet done
TRIES=${FLEET_RECOVER_TRIES:-5}
boot=$(cat "${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}" 2>/dev/null)

# Windows interop for the recover's tabs (fleet_interop, lib.sh).
interop() { fleet_interop || { why=$INTEROP_WHY; return 1; }; }

# fleet recover for the server PID that crashed: done (0) once every agent
# whose session was gone is started again; otherwise left pending for the next
# minute, until TRIES tries.
run_recover() { # PID
  local tries=0 out rc why=""
  # Stopped on purpose: what ended stays ended, and no later minute tries it either.
  if fleet_stopped; then
    rm -f -- "$PENDING"
    flog INFO "no fleet recover after the tmux crash: the fleet is stopped" event=fleet.tmux.recover_stopped pid="$1" since="$STOPPED_AT"
    return 0
  fi
  [[ -s $PENDING ]] && read -r _ tries <"$PENDING"
  tries=$(( ${tries:-0} + 1 ))
  printf '%s %s\n' "$1" "$tries" >"$PENDING.$$" && mv -f -- "$PENDING.$$" "$PENDING"
  if ! interop; then
    rc=1 out=""
  else
    out=$(bash "$RECOVER" 2>&1 </dev/null); rc=$?
    # Another recover (keepalive's, AJ's) holds the lock: its run counts, so this try does not.
    if (( rc != 0 )) && grep -q 'another fleet recover is running' <<<"$out"; then
      printf '%s %s\n' "$1" "$(( tries - 1 ))" >"$PENDING.$$" && mv -f -- "$PENDING.$$" "$PENDING"
      flog INFO "fleet recover after the tmux crash waits: another fleet recover is running" event=fleet.tmux.recover_waiting pid="$1" tries="$(( tries - 1 ))"
      return 1
    fi
    (( rc == 0 )) && grep -q 'NOT STARTED' <<<"$out" && { rc=1; why="an agent was NOT STARTED"; }
    (( rc == 0 )) || why=${why:-"fleet recover exited $rc"}
  fi
  if (( rc == 0 )); then
    rm -f -- "$PENDING"
    flog INFO "fleet recover after the tmux crash finished" event=fleet.tmux.recover_finished pid="$1" tries="$tries" result="$(tr '\n' ';' <<<"$out")"
    return 0
  fi
  if (( tries >= TRIES )); then
    rm -f -- "$PENDING"
    flog ERROR "fleet recover after the tmux crash gave up; run fleet recover by hand" event=fleet.tmux.recover_gave_up pid="$1" tries="$tries" why="$why" result="$(tr '\n' ';' <<<"$out")"
  else
    flog ERROR "fleet recover after the tmux crash did not bring every agent back; trying again next minute" event=fleet.tmux.recover_failed pid="$1" tries="$tries" why="$why" result="$(tr '\n' ';' <<<"$out")"
  fi
  return 1
}
if [[ -s $PENDING ]]; then
  read -r pending_pid _ <"$PENDING"
  run_recover "$pending_pid"
fi

# The server answering now, as "PID START BOOT EPOCH", or nothing. START is in
# ticks since boot; EPOCH, when it started, bounds the journal a later boot reads.
btime=$(awk '$1 == "btime" { print $2 }' "${FLEET_PROC:-/proc}/stat" 2>/dev/null)
hz=$(getconf CLK_TCK 2>/dev/null || echo 100)
now_line=""
if pid=$(t display-message -p '#{pid}' 2>/dev/null) && [[ $pid =~ ^[0-9]+$ ]] && start=$(proc_start "$pid"); then
  now_line="$pid $start $boot $(( ${btime:-0} + start / hz ))"
fi
# When this server last answered: an end is known to that minute.
[[ -n $now_line ]] && seen_now=${FLEET_NOW:-$EPOCHSECONDS}
record() {
  if [[ -n $now_line ]]; then
    printf '%s\n' "$seen_now" >"$STATE_F.seen"
    printf '%s\n' "$now_line" >"$STATE_F.$$" && mv -f -- "$STATE_F.$$" "$STATE_F"
    flog INFO "watching the fleet's tmux server" event=fleet.tmux.watching pid="${now_line%% *}" socket="$FLEET_SOCK"
  else
    rm -f -- "$STATE_F"
  fi
}

was=$(cat "$STATE_F" 2>/dev/null)
[[ -n $was$now_line ]] || exit 0
if [[ -z $was ]]; then record; exit 0; fi
read -r was_pid was_start was_boot was_epoch <<<"$was"
# The same server, whatever its EPOCH says now: that moves with each step of the clock. A record
# from before EPOCH was kept is kept again, with it.
if [[ "$was_pid $was_start $was_boot" == "${now_line% *}" ]]; then
  if [[ -n $was_epoch ]]; then printf '%s\n' "$seen_now" >"$STATE_F.seen"; else record; fi
  exit 0
fi

# A crash takes the fleet's tab with it, and with nothing else holding it WSL
# shuts down within seconds (instanceIdleTimeout, 15 s by default): the crash
# is then found on the next boot, in the previous boot's journal, and recovered
# there. A server from an earlier boot with no crash record ended with a
# shutdown, which fleet keepalive recovers.
if [[ $was_boot != "$boot" ]]; then
  # Only a line dated after that server started (a record from before EPOCH
  # was kept has no bound): an earlier tmux in that boot may have had its pid.
  server_crash "$was_pid" "${was_epoch:-0}" "$was_boot"
  prev=$CRASH_LINE
  # Noted before record, which says when the next server was last seen.
  [[ -z $prev ]] || server_ended "$was_pid" "$was_start" "$was_boot" "${was_epoch:-0}" "$CRASH_HOW"
  record
  if [[ -n $prev ]]; then
    flog ERROR "the fleet's tmux server crashed before the last shutdown; running fleet recover" event=fleet.tmux.crashed pid="$was_pid" boot="$was_boot" journal="$prev"
    rm -f -- "$PENDING"
    run_recover "$was_pid" || exit 1
    exit 0
  fi
  flog INFO "the fleet's tmux server was from an earlier boot and no crash of it is on record; fleet keepalive recovers the agents at its next pass" event=fleet.tmux.earlier_boot pid="$was_pid" crash_log="${CRASH_HOW:-none}"
  exit 0
fi
# The recorded server still runs (it did not answer this once): nothing yet.
if [[ -n $was_start && $(proc_start "$was_pid") == "$was_start" ]]; then exit 0; fi

since=$(( ${btime:-0} + ${was_start:-0} / hz ))
server_crash "$was_pid" "$since" "$was_boot"
# Noted before record, which says when the next server was last seen.
server_ended "$was_pid" "$was_start" "$was_boot" "${was_epoch:-$since}" "$CRASH_HOW"
record
seen_at=unknown
(( END_SEEN )) && printf -v seen_at '%(%F %T)T' "$END_SEEN"
known=(last_seen="$seen_at" agents="${END_AGENTS:-none on record}" last_panes="${END_PANES:-none on record}" memory_kills="$END_KILLS")
if [[ -z $CRASH_DUMP$CRASH_LINE ]]; then
  flog WARN "the fleet's tmux server ended with no crash record; not recovering, as a person may have ended it" event=fleet.tmux.ended pid="$was_pid" new_pid="${now_line%% *}" crash_log="${CRASH_HOW:-none}" "${known[@]}"
  exit 0
fi
flog ERROR "the fleet's tmux server crashed; running fleet recover" event=fleet.tmux.crashed pid="$was_pid" new_pid="${now_line%% *}" signal="${CRASH_SIG:-unknown}" dump="${CRASH_DUMP:-none}" journal="${CRASH_LINE:-none}" "${known[@]}"
rm -f -- "$PENDING"
run_recover "$was_pid" || exit 1
