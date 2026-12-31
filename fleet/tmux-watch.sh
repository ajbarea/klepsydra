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
# kill that leaves no core, such as the OOM killer's) is left to AJ or Heph: a
# person may have ended it. It is logged with what is known of the end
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
# WSL writes crash dumps beside klepsydra's data folder, in Local\Temp\wsl-crashes.
CRASH_DIR=${FLEET_CRASH_DIR:-${KLEPSYDRA_DIR%/*}/Temp/wsl-crashes}
JOURNAL=${FLEET_JOURNAL:-journalctl}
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
if [[ $was == "$now_line" ]]; then
  [[ -z $was ]] || printf '%s\n' "$seen_now" >"$STATE_F.seen"
  exit 0
fi
if [[ -z $was ]]; then record; exit 0; fi
# The same server in a record from before EPOCH was kept: kept again, with it.
if [[ -n $now_line && $was == "${now_line% *}" ]]; then record; exit 0; fi
read -r was_pid was_start was_boot was_epoch <<<"$was"
# A crash takes the fleet's tab with it, and with nothing else holding it WSL
# shuts down within seconds (instanceIdleTimeout, 15 s by default): the crash
# is then found on the next boot, in the previous boot's journal, and recovered
# there. A server from an earlier boot with no crash record ended with a
# shutdown, which fleet keepalive recovers.
if [[ $was_boot != "$boot" ]]; then
  # Only a line dated after that server started (a record from before EPOCH
  # was kept has no bound): an earlier tmux in that boot may have had its pid.
  prev=$($JOURNAL -b "${was_boot//-/}" ${was_epoch:+--since "@$was_epoch"} --no-pager -q 2>/dev/null | grep -E "CaptureCrash\): Capturing crash for pid: $was_pid, executable: !usr!bin!tmux," | tail -1)
  # Noted before record, which says when the next server was last seen.
  [[ -z $prev ]] || server_ended "$was_pid" "$was_start" "$was_boot" "${was_epoch:-0}" "crashed (WSL's crash record names it)"
  record
  if [[ -n $prev ]]; then
    flog ERROR "the fleet's tmux server crashed before the last shutdown; running fleet recover" event=fleet.tmux.crashed pid="$was_pid" boot="$was_boot" journal="$prev"
    rm -f -- "$PENDING"
    run_recover "$was_pid" || exit 1
    exit 0
  fi
  flog INFO "the fleet's tmux server was from an earlier boot and no crash ended it; fleet keepalive recovers the agents at its next pass" event=fleet.tmux.earlier_boot pid="$was_pid"
  exit 0
fi
# The recorded server still runs (it did not answer this once): nothing yet.
if [[ -n $was_start && $(proc_start "$was_pid") == "$was_start" ]]; then exit 0; fi

# A dump stays in Windows Temp across boots, and pids come again: only one
# dated no earlier than this server's start counts (wsl-crash-EPOCH-PID-...).
since=$(( ${btime:-0} + ${was_start:-0} / hz ))
dump=$(find "$CRASH_DIR" -maxdepth 1 -name "wsl-crash-*-$was_pid-*tmux-*.dmp" -printf '%f\n' 2>/dev/null | awk -F- -v s="$since" '$3 ~ /^[0-9]+$/ && $3 >= s' | head -1)
# WSL's own line names the pid tmux reports (the kernel's segfault line, in
# another pid namespace, names another); -b keeps it to this boot.
kernel=$($JOURNAL -b --since "@$since" --no-pager -q 2>/dev/null | grep -E "CaptureCrash\): Capturing crash for pid: $was_pid, executable: !usr!bin!tmux," | tail -1)
sig=$(grep -oE 'tmux-[0-9]+\.dmp$' <<<"$dump" | grep -oE '[0-9]+')
how=""
[[ -z $dump && -z $kernel ]] || how="crashed${sig:+ on signal $sig} (WSL's crash record names it)"
# Noted before record, which says when the next server was last seen.
server_ended "$was_pid" "$was_start" "$was_boot" "${was_epoch:-$since}" "$how"
record
seen_at=unknown
(( END_SEEN )) && printf -v seen_at '%(%F %T)T' "$END_SEEN"
known=(last_seen="$seen_at" agents="${END_AGENTS:-none on record}" last_panes="${END_PANES:-none on record}" memory_kills="$END_KILLS")
if [[ -z $how ]]; then
  flog WARN "the fleet's tmux server ended with no crash record; not recovering, as a person may have ended it" event=fleet.tmux.ended pid="$was_pid" new_pid="${now_line%% *}" crash_dir="$CRASH_DIR" "${known[@]}"
  exit 0
fi
flog ERROR "the fleet's tmux server crashed; running fleet recover" event=fleet.tmux.crashed pid="$was_pid" new_pid="${now_line%% *}" signal="${sig:-unknown}" dump="${dump:-none}" journal="${kernel:-none}" "${known[@]}"
rm -f -- "$PENDING"
run_recover "$was_pid" || exit 1
