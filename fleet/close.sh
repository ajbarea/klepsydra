#!/usr/bin/env bash
# close.sh NAME: close the pane of a finished agent once its report is read.
# `fleet done` leaves the pane open so the report can be read; the
# orchestrator runs this after reading it. NAME must be in finished.tsv (a
# running agent is never closed), and its pane must still run the session that
# finished there: pane ids are reused by a restarted tmux server. The pane gets
# /exit once it is confirmed at rest (close_now), and is never killed. The
# agent's record in done-reports.tsv is dropped, which also clears the doctor's
# flag. NAME may instead be a former orchestrator's pane id (%N): after a
# handover by hand the outgoing face's pane stays open until this closes it, his
# pane watcher (his successor watches the panes now) stopped with it; other
# background work (a subagent, a shell of his) refuses the close. Exits 1 when
# NAME has not finished, the pane is the orchestrator's, is not confirmed at
# rest, or is still there after /exit; 2 on bad usage. Each refusal is logged
# with the check that failed and what differed; `close.sh --why NAME` prints
# NAME's last close record from the fleet log.
set -u
FLEET_TARGET=fleet::close
here=$(dirname "$(readlink -f "$0")")
[[ -n ${KLEPSYDRA_PROC:-} && -z ${FLEET_PROC:-} ]] && export FLEET_PROC=$KLEPSYDRA_PROC
[[ -n ${KLEPSYDRA_BOOT_ID:-} && -z ${FLEET_BOOT_ID:-} ]] && export FLEET_BOOT_ID=$KLEPSYDRA_BOOT_ID
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"
FINISHED=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
usage="usage: fleet close NAME|ID | fleet close %PANE (a former orchestrator's) | fleet close --why NAME"
# NAME's last close record in the fleet log (the current one, then the renamed ones, newest first):
# its time and message, then each field (the check that failed, why, what differed) on its own line.
why_report() { # NAME
  local f rec=
  while IFS= read -r f; do
    rec=$(tr -d '\000' <"$f" 2>/dev/null | grep -a -F '"target":"fleet::close"' \
      | jq -R -c --arg n "$1" 'fromjson? | select(type == "object" and (
          .name == $n or .session == $n
          or (($n | length) >= 8 and (.session | strings | ascii_downcase | startswith($n | ascii_downcase)))
        ))' 2>/dev/null | tail -1)
    [[ -n $rec ]] && break
  done < <(printf '%s\n' "$FLEET_LOG"; find "${FLEET_LOG%/*}" -maxdepth 1 -name "$(basename "${FLEET_LOG%.log}")_*.log" -printf '%T@ %p\n' 2>/dev/null | sort -rn | cut -d' ' -f2-)
  [[ -n $rec ]] || { err "no close of $1 in the fleet log"; return 1; }
  jq -r '"\(.ts) \(.level) \(.message)",
    (to_entries[] | select(.key | IN("ts", "level", "target", "message", "run_id", "name", "trace_id", "span_id", "parent_span_id", "parent_trace", "caller_session") | not) | "  \(.key): \(.value)")' <<<"$rec"
}
case ${1:-} in
  -h | --help) echo "$usage"; exit 0 ;;
  --why)
    shift
    fleet_guard_positional "$usage" 0 "$@"
    (( $# == 1 )) && [[ -n $1 ]] || { err "$usage"; exit 2; }
    why_report "$1"
    exit
    ;;
  -*) fleet_unknown_opt "$1" "$usage" ;;
esac
fleet_guard_positional "$usage" 0 "$@"
(( $# == 1 )) && [[ -n $1 ]] || { err "$usage"; exit 2; }
name=$1
# The newest finished row of that name (names compare as text).
mapfile -t row < <(awk -F'\t' -v n="$name" '$2 "" == n "" { p = $1; s = $4 } END { if (p != "") { print p; print s } }' "$FINISHED" 2>/dev/null)
pane=${row[0]:-} sid=${row[1]:-}
# A former orchestrator's pane: it runs a session its file marks the orchestrator's,
# which neither orchestrator.pane nor orchestrator.session names any more, while the one they
# name runs (his successor took over). Sets FORMER_SID, or FORMER_WHY when PANE is not one.
FORMER_ORCH=0 FORMER_SID="" FORMER_WHY=""
former_orch() { # PANE
  local osid opane
  opane=$(orchestrator)
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  if [[ -z $opane || -z ${osid:-} ]]; then FORMER_WHY="no orchestrator is on record"
  elif [[ $1 == "$opane" ]]; then FORMER_WHY="it is the orchestrator's pane on record"
  elif ! FORMER_SID=$(live_session "$1"); then FORMER_WHY="it runs no one live session"
  elif [[ $FORMER_SID == "$osid" ]]; then FORMER_WHY="it runs the orchestrator session on record"
  elif ! jq -e '.orchestrator == true' -- "$KLEPSYDRA_DIR/fleet/$FORMER_SID.json" >/dev/null 2>&1; then FORMER_WHY="its session was never the orchestrator's"
  elif ! pane_runs "$opane" "$osid"; then FORMER_WHY="the orchestrator on record ($opane) is not running, so this may be the only one"
  else return 0
  fi
  return 1
}
# Run tmux on SOCK ("?" for the fleet's own server), trace env dropped.
tmux_of() { # SOCK ARGS...
  local s=$1; shift
  if [[ $s != "?" ]]; then
    (unset TRACEPARENT FLEET_RUN_ID; exec tmux -S "$s" "$@")
  else
    t "$@"
  fi
}

# Whether PID is alive with START and PANE_PID is PID or its ancestor.
owns_process() { # PANE_PID PID START
  local p=$2 _
  local -a stat=()
  proc_is "$p" "$3" || return 1
  for _ in $(seq 64); do
    [[ $p == "$1" ]] && return 0
    proc_stat "$p" || return 1
    p=${stat[1]}
    [[ $p =~ ^[1-9][0-9]*$ ]] || return 1
  done
  return 1
}

write_session_ended() { # SID REASON FILE NOW
  local sid=$1 reason=$2 f=$3 now=$4 old="" new tmp
  [[ -f $f && ! -L $f ]] || return 0
  { old=$(<"$f"); } 2>/dev/null
  new=$(jq -c --arg reason "$reason" --argjson now "$now" '
    select(.ended == null)
    | .state = "ended" | .reason = $reason | .needs = null
    | .ended = {reason: $reason, at: $now} | .state_at = $now | .written_at = $now
    | del(.browser)' "$f" 2>/dev/null)
  [[ -n $new ]] || return 0
  tmp=$f.$$.tmp
  if printf '%s\n' "$new" >"$tmp" 2>/dev/null; then
    mv -f -- "$tmp" "$f" 2>/dev/null || rm -f -- "$tmp"
  fi
  history_state "$KLEPSYDRA_DIR" "$now" "$sid" "$old" "$new"
}

# Mark session SID ended with REASON ("gone", "closed", or "exited") under the
# hook's lock so concurrent hook writes never race.
mark_session_ended() { # SID REASON
  local sid=$1 reason=$2 f=$KLEPSYDRA_DIR/fleet/$1.json lk now
  [[ -f $f && ! -L $f ]] || return 0
  now=${FLEET_NOW:-$(date +%s)}
  [[ $now =~ ^[0-9]+$ ]] || now=$(date +%s)
  if { [[ -n ${LOCK_DIR:-} ]] || lock_dir; } && { exec {lk}>>"$LOCK_DIR/klepsydra-fleet-$UID.lock"; } 2>/dev/null; then
    flock -w 5 "$lk" && write_session_ended "$sid" "$reason" "$f" "$now"
    exec {lk}>&-
  else
    write_session_ended "$sid" "$reason" "$f" "$now"
  fi
}

close_claude_pane() { # PANE LABEL SID
  local pane=$1 label=$2 sid=$3 rc
  pane_locked "$pane" close_now "$pane" "$label" "$sid"
  rc=$?
  case $rc in
    0)
      flog INFO "close: finished agent's pane closed" name="$label" pane="$pane" session="$sid"
      echo "closed: $label ($pane)"
      (( FORMER_ORCH )) || session_alive "$sid" || mark_session_ended "$sid" "exited"
      return 0 ;;
    10 | 11 | 12) return 1 ;;
    14)
      flog WARN "close: /exit asked to stop background work; cancelled, left open" name="$label" pane="$pane" session="$sid" check=exit_dialog
      err "left open: $label still runs background work (/exit asked to stop it; cancelled with Esc); close it once that ends [check: exit_dialog; fleet close --why $label]"
      return 1 ;;
    15 | 16)
      flog WARN "close: the pane did not go after /exit; left open" name="$label" pane="$pane" session="$sid" rc="$rc" check=exit_wait
      err "left open: $pane is still there after /exit$( (( rc == 16 )) && printf ' (its stop-tasks dialog would not cancel)'); look at it [check: exit_wait; fleet close --why $label]"
      return 1 ;;
    75)
      flog WARN "close: the pane's lock was busy; left open" name="$label" pane="$pane" session="$sid" check=lock
      err "could not take $pane's lock (a send is using it); try again [check: lock; fleet close --why $label]"
      return 1 ;;
    *)
      err "could not close $pane (/exit would not go in); it is left open [check: typing; fleet close --why $label]"
      return 1 ;;
  esac
}

# Close an idle non-Claude (agy or copilot) tmux pane after confirming it is
# at rest, then mark its session file ended.
close_engine_pane() { # SID LABEL ENGINE SOCK PANE STATE BG_LEN SHELLS_LIVE PROC_LIVE PID
  local sid=$1 label=$2 engine=$3 sock=$4 pane=$5 state=$6 bg_len=$7 shells_live=$8 proc_live=$9 pid=${10}
  local w scr st live_s f_norm fpane fsock fended claims=0
  if w=$(wrapup_pending "$sid"); then
    flog WARN "close: wrapup pending; left open" name="$label" session="$sid" pane="$pane" check=wrapup
    err "refused: $label owes the wall's wrap-up an answer ($w); close it once it answers [check: wrapup; fleet close --why $label]"
    return 1
  fi
  if [[ $state != "done" ]]; then
    flog WARN "close: session is not done; left open" name="$label" session="$sid" pane="$pane" state="$state" check=session_file
    err "refused: $label is in state $state, not done; close it once its turn ends [check: session_file; fleet close --why $label]"
    return 1
  fi
  if (( bg_len != 0 )) || { [[ $engine == agy ]] && (( shells_live > 0 )); }; then
    flog WARN "close: background work running; left open" name="$label" session="$sid" pane="$pane" check=background
    err "refused: $label ($engine) still has background work running; close it once that ends [check: background; fleet close --why $label]"
    return 1
  fi
  if [[ $engine == agy && $proc_live == 1 ]]; then
    live_s=$(live_shells "$pid" "$$")
    if [[ -n $live_s && $live_s != 0 ]]; then
      flog WARN "close: live child shell running; left open" name="$label" session="$sid" pane="$pane" shells="$live_s" check=background
      err "refused: $label ($engine) still has a shell running; close it once that ends [check: background; fleet close --why $label]"
      return 1
    fi
  fi
  f_norm=$([[ $sock == "?" || ${sock##*/} == "$FLEET_SOCK" ]] && echo "fleet" || printf '%s' "$sock")
  while IFS=$'\t' read -r _ fpane fsock fended _; do
    [[ $fpane == "$pane" && $fended == 0 ]] || continue
    [[ ( $fsock == - || ${fsock##*/} == "$FLEET_SOCK" ) ]] && fsock="fleet"
    [[ $fsock == "$f_norm" ]] && claims=$((claims + 1))
  done < <(fleet_sessions_tsv)
  if (( claims > 1 )); then
    flog WARN "close: multiple live sessions share pane; left open" name="$label" session="$sid" pane="$pane" claims="$claims" check=pane_session
    err "refused: $claims live sessions name $pane; cannot confirm $label is idle [check: pane_session; fleet close --why $label]"
    return 1
  fi
  scr=$(tmux_of "$sock" capture-pane -p -t "$pane" 2>/dev/null | plain)
  st=$(eng_state "$engine" "$scr")
  if [[ $st == busy ]]; then
    flog WARN "close: engine pane is busy; left open" name="$label" session="$sid" pane="$pane" engine="$engine" check=busy
    err "refused: $label ($engine) is working again; close it once the turn ends [check: busy; fleet close --why $label]"
    return 1
  fi
  tmux_of "$sock" kill-pane -t "$pane" 2>/dev/null || true
  for _ in $(seq 20); do
    tmux_of "$sock" list-panes -a -F '#{pane_id}' 2>/dev/null | grep -qx -- "$pane" || break
    sleep 0.1
  done
  if tmux_of "$sock" list-panes -a -F '#{pane_id}' 2>/dev/null | grep -qx -- "$pane"; then
    flog WARN "close: pane did not close; left open" name="$label" session="$sid" pane="$pane" check=exit_wait
    err "left open: $pane is still there after closing $label [check: exit_wait; fleet close --why $label]"
    return 1
  fi
  mark_session_ended "$sid" "closed"
  flog INFO "close: closed $engine session" name="$label" session="$sid" engine="$engine" pane="$pane" socket="$sock"
  echo "closed: $label ($pane)"
  return 0
}

close_session_file() { # SID
  local sid=$1 f=$KLEPSYDRA_DIR/fleet/$1.json label=${1:0:8}
  [[ -f $f && ! -L $f ]] || {
    flog WARN "close: session file missing or link" name="$label" session="$sid" check=session_file
    err "session $label's file is missing or not a regular file [check: session_file]"
    exit 1
  }
  local engine state ended sock pane pid start boot distro is_orch shells_live bg_len
  IFS=$'\t' read -r engine state ended sock pane pid start boot distro is_orch shells_live bg_len < <(
    jq -r '[
      ((.engine | strings | select(length > 0)) // "claude"),
      ((.state | strings | select(length > 0)) // "?"),
      (if .ended == null then "0" else "1" end),
      ((.tmux | objects | .socket | strings | select(length > 0)) // "?"),
      ((.tmux | objects | .pane | strings | select(length > 0)) // "?"),
      (((.claude | objects | .pid | numbers) // 0) | floor),
      (((.claude | objects | .start | numbers) // 0) | floor),
      ((.host | objects | .boot | strings | select(length > 0)) // "?"),
      ((.host | objects | .distro | strings | select(length > 0)) // "?"),
      (if .orchestrator == true then "1" else "0" end),
      (((.shells_live | numbers) // 0) | floor),
      (if .background == null then 0 elif (.background | type) == "array" then (.background | length) else -1 end)
    ] | @tsv' "$f" 2>/dev/null
  ) || {
    flog WARN "close: session file unreadable" name="$label" session="$sid" check=session_file
    err "session $label's file cannot be read [check: session_file]"
    exit 1
  }
  if [[ $ended == 1 ]]; then
    flog INFO "close: session already ended" name="$label" session="$sid" engine="$engine"
    echo "already closed: $label"
    exit 0
  fi
  local osid="" opane
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  opane=$(orchestrator)
  if [[ $sid == "${osid:-}" ]] || { [[ $is_orch == 1 ]] && [[ $pane == "$opane" ]] && [[ $sock == "?" || ${sock##*/} == "$FLEET_SOCK" ]]; }; then
    flog WARN "close: the orchestrator's session; left open" name="$label" session="$sid" pane="$pane" check=orchestrator
    err "refused: $label is the orchestrator's session [check: orchestrator; fleet close --why $label]"
    exit 1
  fi
  local now_boot="" now_distro=${WSL_DISTRO_NAME:-} proc_live="" f_distro
  { read -r now_boot <"${FLEET_BOOT_ID:-${KLEPSYDRA_BOOT_ID:-/proc/sys/kernel/random/boot_id}}"; } 2>/dev/null
  # proc_live: 1 the recorded process runs, 0 it is dead (another boot, or its
  # pid no longer runs it), "" no evidence either way (no pid, no boot on record,
  # or this boot's id unreadable).
  if [[ $boot != "?" && -n $now_boot && $boot != "$now_boot" ]]; then
    proc_live=0
  elif (( pid > 0 )) && [[ $boot != "?" && -n $now_boot ]]; then
    f_distro=$distro
    [[ $f_distro == "?" ]] && f_distro=""
    if [[ $f_distro != "$now_distro" ]]; then
      flog WARN "close: session belongs to another distro; left open" name="$label" session="$sid" distro="$distro" check=host
      err "refused: $label belongs to distro $distro; close it from there [check: host; fleet close --why $label]"
      exit 1
    elif proc_is "$pid" "$start"; then
      proc_live=1
    else
      proc_live=0
    fi
  fi
  local pane_live=0 pinfo pane_pid=""
  if [[ $pane =~ ^%[0-9]+$ ]]; then
    pinfo=$(tmux_of "$sock" display-message -p -t "$pane" '#{pane_id} #{pane_dead} #{pane_pid}' 2>/dev/null) || pinfo=""
    if [[ $pinfo == "$pane 0 "* ]]; then
      pane_pid=${pinfo##* }
      if [[ $proc_live == 1 ]]; then
        owns_process "$pane_pid" "$pid" "$start" && pane_live=1
      elif [[ $proc_live == "" ]]; then
        pane_live=1
      fi
    fi
  fi
  if [[ $is_orch == 1 && ( $proc_live == 1 || $pane_live == 1 ) ]]; then
    flog WARN "close: live orchestrator session; left open" name="$label" session="$sid" pane="$pane" check=orchestrator
    local hint=""
    [[ $pane =~ ^%[0-9]+$ ]] && hint=" (use fleet close $pane if former)"
    err "refused: $label is an orchestrator session$hint [check: orchestrator; fleet close --why $label]"
    exit 1
  fi
  # A missing pane alone is no proof the process ended (pane ids are reused, and a
  # record's pane can be stale): marking it ended needs the process to be dead.
  if [[ $pane_live == 0 && $proc_live == "" ]]; then
    flog WARN "close: nothing proves the process ended and no live pane; left open" name="$label" session="$sid" engine="$engine" pane="$pane" check=no_pid
    err "refused: $label ($engine) has no live pane and nothing on record proves its process ended (no pid, or no boot to check it on), so close cannot tell whether it still runs; end it in its own terminal, or remove $f once you know it ended [check: no_pid; fleet close --why $label]"
    exit 1
  fi
  if [[ $pane_live == 0 && $proc_live == 0 ]]; then
    mark_session_ended "$sid" "gone"
    flog INFO "close: stale session was already gone; marked ended" name="$label" session="$sid" engine="$engine"
    echo "closed: $label (gone; marked ended)"
    exit 0
  fi
  if [[ $pane_live == 0 && $proc_live == 1 ]]; then
    flog WARN "close: live session has no tmux pane; left open" name="$label" session="$sid" engine="$engine" pid="$pid" check=no_pane
    err "refused: $label ($engine, pid $pid) is still running with no tmux pane; close its terminal to end it [check: no_pane; fleet close --why $label]"
    exit 1
  fi
  if [[ $engine == claude ]]; then
    if [[ $sock != "?" && ${sock##*/} != "$FLEET_SOCK" ]]; then
      flog WARN "close: live claude session outside fleet tmux; left open" name="$label" session="$sid" socket="$sock" pane="$pane" check=tmux_socket
      err "refused: $label is a live claude session in another tmux server ($sock, $pane); close it there [check: tmux_socket; fleet close --why $label]"
      exit 1
    fi
    local sname=""
    sname=$(jq -r '.name // empty | strings' "$f" 2>/dev/null)
    if pane_held_by_other "$pane" "$sname" "$sid" 0 || { { ! pane_runs "$pane" "$sid" || session_file_stale "$pane" "$sid"; } && pane_held_by_other "$pane" "$sname" "$sid" 1; }; then
      flog WARN "close: the pane now belongs to another agent; left open" name="$label" session="$sid" pane="$pane" holder="$HOLDER" check=pane_session
      if [[ $HOLDER == *unreadable* ]]; then
        err "left open: $pane cannot be verified ($HOLDER) [check: pane_session; fleet close --why $label]"
        exit 1
      fi
      [[ $proc_live == 0 ]] && mark_session_ended "$sid" "gone"
      if [[ -n $sname ]]; then
        with_registry dr_drop_sent "$sname" || { err "done-reports.tsv could not be updated"; exit 1; }
        if dr_has_status "$sname" 1; then
          echo "left open: $pane now belongs to $HOLDER; kept $sname's undelivered report for fleet inbox"
          exit 1
        fi
      fi
      echo "left open: $pane now belongs to $HOLDER; $label's record is cleared"
      exit 1
    fi
    if ! pane_runs "$pane" "$sid"; then
      flog WARN "close: pane does not run session; left open" name="$label" session="$sid" pane="$pane" check=pane_session
      err "left open: $pane no longer runs $label [check: pane_session; fleet close --why $label]"
      exit 1
    fi
    close_claude_pane "$pane" "$label" "$sid"
    exit
  elif [[ $engine == agy || $engine == copilot ]]; then
    # A pane id is reused once its tmux server restarts: kill only a pane whose
    # process tree holds the session's own pid (proc_live 1 and owns_process).
    if [[ $proc_live != 1 ]]; then
      flog WARN "close: cannot confirm the pane runs the session; left open" name="$label" session="$sid" engine="$engine" pane="$pane" check=pane_session
      err "refused: cannot confirm $pane still runs $label (its file has no live pid on this boot); close it there [check: pane_session; fleet close --why $label]"
      exit 1
    fi
    if [[ $sock == "?"|| ${sock##*/} == "$FLEET_SOCK" ]]; then
      pane_locked "$pane" close_engine_pane "$sid" "$label" "$engine" "$sock" "$pane" "$state" "$bg_len" "$shells_live" "$proc_live" "$pid"
      rc=$?
      (( rc == 75 )) && {
        flog WARN "close: the pane's lock was busy; left open" name="$label" session="$sid" pane="$pane" check=lock
        err "could not take $pane's lock (a send is using it); try again [check: lock; fleet close --why $label]"
        exit 1
      }
      exit "$rc"
    fi
    close_engine_pane "$sid" "$label" "$engine" "$sock" "$pane" "$state" "$bg_len" "$shells_live" "$proc_live" "$pid"
    exit
  else
    flog WARN "close: unsupported engine; left open" name="$label" session="$sid" engine="$engine" check=engine
    err "refused: unsupported engine $engine for $label [check: engine; fleet close --why $label]"
    exit 1
  fi
}

# Resolve a full UUID or >=8 hex prefix across finished.tsv, panes.tsv, and session files.
resolve_by_id() { # QUERY
  local q=${1,,} u low f b src
  local -A seen=()
  local -a matches=() row=()
  for src in "$FINISHED" "$REGISTRY"; do
    [[ -f $src ]] || continue
    while IFS= read -r u; do
      low=${u,,}
      [[ -n $low && -z ${seen[$low]:-} ]] && { seen[$low]=$u; matches+=("$u"); }
    done < <(awk -F'\t' -v q="$q" 'tolower($4) ~ ("^" q) && $4 ~ /^[0-9a-fA-F-]{36}$/ { print $4 }' "$src" 2>/dev/null)
  done
  for f in "$KLEPSYDRA_DIR/fleet/"*.json; do
    [[ -f $f && ! -L $f ]] || continue
    b=${f##*/}; u=${b%.json}; low=${u,,}
    [[ $u =~ $UUID_RE && $low == "$q"* && -z ${seen[$low]:-} ]] && { seen[$low]=$u; matches+=("$u"); }
  done
  (( ${#matches[@]} )) || return 1
  if (( ${#matches[@]} > 1 )); then
    flog WARN "close: ambiguous session id" name="$1" matches="${matches[*]}" check=finished
    err "ambiguous session id $1 (${#matches[@]} sessions match); pass the full session id [check: finished]"
    exit 1
  fi
  local matched_sid=${matches[0]}
  mapfile -t row < <(awk -F'\t' -v s="${matched_sid,,}" 'tolower($4) == s { p = $1; n = $2; id = $4 } END { if (p != "") { print p; print n; print id } }' "$FINISHED" 2>/dev/null)
  if [[ -n ${row[0]:-} ]]; then
    pane=${row[0]} name=${row[1]} sid=${row[2]}
    return 0
  fi
  local reg_name
  reg_name=$(awk -F'\t' -v s="${matched_sid,,}" 'tolower($4) == s { n = $2 } END { print n }' "$REGISTRY" 2>/dev/null)
  if [[ -n $reg_name ]]; then
    flog WARN "close: agent is still registered in panes.tsv" name="$reg_name" session="$matched_sid" check=finished
    err "$reg_name (${matched_sid:0:8}) is still registered as running; run fleet done $reg_name \"REPORT\" first [check: finished]"
    exit 1
  fi
  close_session_file "$matched_sid"
}
# The ids of the live sessions that name PANE on the fleet's tmux server (a file with no socket counts,
# as in pane_runs): AJ's own tmux hands out the same %N, so a file for another socket is no one of ours.
fleet_sessions() { # PANE
  local f pane sock ended
  while IFS=$'\t' read -r f pane sock ended _; do
    [[ $pane == "$1" && $ended == 0 ]] || continue
    [[ $sock == - || $sock == */"$FLEET_SOCK" ]] && printf '%s\n' "${f%.json}"
  done < <(fleet_sessions_tsv)
}
# Check whether PANE is currently held by another live agent (ignoring NAME and SID).
# Sets HOLDER to a human description and returns 0 if another agent holds it or proc/session
# state cannot be verified ("... unreadable ..."), else 1.
pane_held_by_other() { # PANE NAME SID [CHECK_SESSIONS: 0|1]
  local p=$1 nm=$2 s=$3 check_sess=${4:-1}
  local reg_name="" reg_sid="" run_sid="" run_rc=0 other="" o_rc=0 pborn="" brc=0 rh=""
  HOLDER=""
  pane_claude_info "$p"
  run_rc=$?
  run_sid=$CLAUDE_SID
  pborn=$(pane_born "$p") || brc=$?
  if (( run_rc == 2 || brc == 2 )); then
    HOLDER="an unreadable session (/proc unavailable)"
    return 0
  fi
  if [[ -f $REGISTRY ]]; then
    IFS=$'\t' read -r reg_name reg_sid < <(awk -F'\t' -v p="$p" '$1 == p { printf "%s\t%s\n", $2, $4; exit }' "$REGISTRY" 2>/dev/null)
    if [[ -n $reg_name ]]; then
      rh=$(reg_pane_holder "$p" "$reg_name" "$reg_sid" "$nm" "$s" "$pborn" "$run_sid")
      case $rh in
        held:*) HOLDER=${rh#held:}; return 0 ;;
        unknown) HOLDER="$reg_name (unreadable session state)"; return 0 ;;
      esac
    fi
  fi
  if (( run_rc == 0 )) && [[ -n $run_sid ]] && sid_known_other "$run_sid" "$s"; then
    HOLDER=$(session_label "$run_sid")
    return 0
  fi
  if (( check_sess )); then
    other=$(pane_other_session "$p" "$s" "$pborn") || o_rc=$?
    if (( o_rc == 0 )) && [[ -n $other ]]; then
      if [[ -z $s ]]; then
        local oname=""
        oname=$(jq -r '.name // empty | strings' "$KLEPSYDRA_DIR/fleet/$other.json" 2>/dev/null)
        [[ -n $oname && $oname == "$nm" ]] && return 1
      fi
      HOLDER=$(session_label "$other")
      return 0
    elif (( o_rc == 2 )); then
      HOLDER="an unreadable session file on $p"
      return 0
    fi
  fi
  return 1
}
# Whether the session SID in PANE is at rest, read from its session file and never from the screen
# alone (a new turn's spinner can show no timer for seconds). Prints why not and fails on anything
# it cannot confirm, errors included: not found, not the only live session for this pane, last
# written before the pane's process started (a reused pane whose new occupant writes no file),
# unreadable, owing the wall's wrap-up an answer (its checkpoint turn runs on while the file says
# done), working, or with background work (a shell or watcher dies with its pane). At rest, prints
# the file's fingerprint, so a later read can tell whether anything was written since. A subagent
# in the background is in that list too; the footer's "← N agents" is not: it counts agent-view
# sessions, which a supervisor runs apart from this pane, so /exit leaves them running.
at_rest() { # PANE SID
  local f=$KLEPSYDRA_DIR/fleet/$2.json n=0 r w born live id st
  [[ -f $f && ! -L $f ]] || { echo "unreadable its session file is missing"; return 1; }
  born=$(pane_born "$1") || { echo "unconfirmed the start of $1's process cannot be read"; return 1; }
  live=""
  while IFS= read -r id; do
    [[ -n $id ]] || continue
    if [[ $id != "$2" ]]; then
      st=$(session_status "$1" "$id" "$born")
      [[ $st == stale ]] && continue
    fi
    live+="$id"$'\n'
    n=$((n + 1))
  done < <(fleet_sessions "$1")
  live=${live%$'\n'}
  (( n == 1 )) && [[ $live == "$2" ]] || { echo "unconfirmed $n live sessions name $1 on the fleet's server, not just $2"; return 1; }
  w=$(jq -r '[.written_at, .started_at] | map(numbers) | max // empty' "$f" 2>/dev/null)
  [[ $w =~ ^[0-9]+$ ]] || w=$(stat -c %Y -- "$f" 2>/dev/null)
  if ! [[ $w =~ ^[0-9]+$ ]] || (( w + 2 < born )); then
    echo "unconfirmed its session file was last written before $1's process started (a reused pane)"; return 1
  fi
  if w=$(wrapup_pending "$2"); then echo "wrapup $w"; return 1; fi
  r=$(jq -r --argjson stop "$FORMER_ORCH" 'if .state == "working" and .reason != "background" then "working"
    elif ((.background // []) | type) != "array" then "background"
    elif $stop == 0 and ((.background // []) | length) > 0 then "background"
    elif $stop == 1 and any((.background // [])[]; .kind != "shell" or .watcher != true) then "background (other than his pane watcher)"
    elif .state == "done" or (.state == "working" and .reason == "background") then "ok"
    else "unconfirmed its state is " + ((.state // "unknown") | tostring) end' "$f" 2>/dev/null) || r=""
  [[ -n $r ]] || { echo "unreadable its session file cannot be read"; return 1; }
  [[ $r == ok ]] || { echo "$r"; return 1; }
  { stat -c '%Y %s' -- "$f"; cat -- "$f"; } 2>/dev/null | cksum
}
# SCREEN above the input box's top rule, escapes kept: a turn printing text or a spinner with no
# timer changes it (the glyph and its colours move), where busy reads nothing.
above_raw() { head -n "$(above_rows "$1")" <<<"$1"; } # SCREEN
# How many rows SCREEN has above the input box's top rule, blank ones included: counted from the
# rule's position, since a command substitution drops a text's trailing blank rows.
above_rows() { # SCREEN
  plain <<<"$1" | awk 'index($0, "────") == 1 { r[++k] = NR } END { print (k >= 2) ? r[k - 1] - 1 : NR }'
}
# Whether RAW_ABOVE (above_raw's, escapes kept) shows Claude Code's command menu, its "❯ /exit" row first
# (2.1.316 opens it on "/exit" with no space after it).
menu_open() { plain <<<"$1" | grep -q '^  ❯ /exit\( \|$\)'; } # RAW_ABOVE
# Erase our "/exit " from PANE's box once its text reads just /exit: six backspaces, then again for what
# is left of /exit should more spaces have followed it (the box shows none), so no "/e" stays behind.
back_out() { # PANE
  local b n
  t send-keys -t "$1" -N 6 BSpace
  for n in 1 2; do
    sleep "${FLEET_TICK:-0.5}"
    b=$(input_text "$(screen "$1")")
    [[ -n $b && /exit == "$b"* ]] || return 0
    t send-keys -t "$1" -N "${#b}" BSpace
  done
}
# The first lines that differ between OLD and NEW (plain text), at most 5, each cut to 120
# characters and joined by " | ", then how many blank lines differ: what a refusal's log shows of a
# screen that changed. Blank lines are counted, not quoted, so they cannot hide the line that moved.
excerpt() { # OLD NEW
  local LC_ALL=C.UTF-8 l out='' d b
  d=$(diff -- <(printf '%s\n' "$1") <(printf '%s\n' "$2") | grep -E '^[<>] ')
  while IFS= read -r l; do
    l=${l%"${l##*[![:space:]]}"}
    out+="${out:+ | }${l:0:120}"
  done < <(grep -E '^[<>] +[^[:space:]]' <<<"$d" | head -5)
  b=$(grep -cE '^[<>][[:space:]]*$' <<<"$d")
  (( b > 0 )) && out+="${out:+ | }($b blank lines)"
  printf '%s' "${out:-(none)}"
}
# The first line of stdin, cut to N characters (120).
clip() { local LC_ALL=C.UTF-8 l; IFS= read -r l; printf '%s' "${l:0:${1:-120}}"; }
# SID's session file in brief, for a refusal's log: its state, reason, background count, and when
# it was last written.
session_brief() { # SID
  jq -c '{state, reason, background: ((.background // []) | if type == "array" then length else . end), written_at}' \
    -- "$KLEPSYDRA_DIR/fleet/$1.json" 2>/dev/null || echo unreadable
}
# Whether PANE's screen above the box stays as REF (above_raw) and not busy for SECONDS. Fails with
# STEADY_SCREEN set to the screen that broke it.
steady() { # PANE SECONDS REF
  local i n s
  n=$(awk -v s="$2" -v t="${FLEET_TICK:-0.5}" 'BEGIN { n = int(s / t + 0.999); print (n < 1) ? 1 : n }')
  for (( i = 0; i < n; i++ )); do
    sleep "${FLEET_TICK:-0.5}"
    s=$(screen "$1")
    ! busy "$s" && [[ $(above_raw "$s") == "$3" ]] || { STEADY_SCREEN=$s; return 1; }
  done
}
# Refuse the close for WHY (at_rest's or the screen's), found by CHECK (busy, input_box,
# session_file, quiet_screen, fingerprint, menu, transcript, input_text), saying so in one line that names
# the check; the log line adds what differed (KEY=VALUE...). Returns 10 to 12.
refuse() { # NAME PANE CHECK WHY [KEY=VALUE...]
  local c=$3 w=$4 more
  flog WARN "close: not confirmed at rest; left open" name="$1" pane="$2" check="$c" why="$w" "${@:5}"
  more="[check: $c; fleet close --why $1]"
  [[ $c == menu ]] && { err "refused: typing \"/exit \" in $1 opened Claude Code's command menu, which would hide a new turn; fleet close needs updating for this Claude Code; left open $more"; return 12; }
  case $w in
    working) err "refused: $1 is working again (its session file says so); close it once the turn ends $more"; return 10 ;;
    working*) err "refused: $1 is working again (${w#working (}; close it once the turn ends $more"; return 10 ;;
    background*) err "refused: $1 still has background work running (a shell or watcher dies with its pane); close it once that ends $more"; return 11 ;;
    wrapup*) err "refused: $1 owes the wall's wrap-up an answer (${w#wrapup }): its checkpoint turn may still run; close it once it answers or the request closes $more"; return 12 ;;
    *) err "refused: cannot confirm $1 is idle (${w#* }); left open $more"; return 12 ;;
  esac
}
# The last look before Enter, from close_now (it sets close_now's box, and check, why and more when
# it fails): no spinner shows, the screen above the box is still REF, and the box still holds just
# our /exit.
last_look() { # PANE REF SETTLE
  local s
  s=$(screen "$1"); box=$(input_text "$s")
  if busy "$s"; then
    check=busy why="working (a turn started within ${3} s of /exit going in)" more=(spinner="$(near 4 | grep -E '… \(|esc to interrupt' | clip)")
  elif [[ $(above_raw "$s") != "$2" ]]; then
    check=quiet_screen why="working (its screen changed just before Enter)"
    more=(differs="$(excerpt "$(plain <<<"$2")" "$(above_raw "$s" | plain)")")
  elif [[ $box != /exit ]]; then
    check=input_text why="working (its box changed within ${3} s of /exit going in)" more=(text="$(clip 80 <<<"$box")")
  else
    return 0
  fi
  return 1
}
# The checks and the /exit hold one pane lock, so a `fleet send` that is mid-paste cannot start a
# turn between them. A finished agent may work again (a follow-up message, a phone prompt, the
# wrap-up's checkpoint): /exit would end the turn or kill its shells with the pane. So the pane must
# look idle with an empty box, its session file be at rest, and then both stay unchanged for
# FLEET_CLOSE_QUIET s (the hook writes the file async, up to a second after a prompt). "/exit " is
# typed with a trailing space, which keeps Claude Code's command menu shut (2.1.316: "/exit" alone
# opens it over the transcript's last rows, where it would hide a new turn); Enter on it still
# exits. Both are read once more, and again after FLEET_CLOSE_SETTLE s (2: past the hook's write),
# the screen above the box byte for byte as before the quiet window, and only then is Enter
# pressed. The pane is never killed: one that does not go is left open and said so.
close_now() { # PANE NAME SID
  local s ref fp why box q=${FLEET_CLOSE_QUIET:-6} g=${FLEET_CLOSE_SETTLE:-2}
  [[ $q =~ ^[0-9]+([.][0-9]+)?$ ]] || q=6
  [[ $g =~ ^[0-9]+([.][0-9]+)?$ ]] || g=2
  s=$(screen "$1")
  busy "$s" && { refuse "$2" "$1" busy "working ($1 is mid-turn)" spinner="$(near 4 | grep -E '… \(|esc to interrupt' | clip)"; return; }
  if ! idle_empty "$s"; then
    box=$(input_text "$s")
    refuse "$2" "$1" input_box "unconfirmed its input box is not showing, or holds text" \
      box="$(has_input_box "$s" && echo shown || echo missing)" text="$(clip 80 <<<"$box")"
    return
  fi
  fp=$(at_rest "$1" "$3") || { refuse "$2" "$1" session_file "$fp" session="$(session_brief "$3")"; return; }
  ref=$(above_raw "$s")
  steady "$1" "$q" "$ref" || { refuse "$2" "$1" quiet_screen "working (its screen changed within ${q} s)" \
    busy="$(busy "$STEADY_SCREEN" && echo yes || echo no)" differs="$(excerpt "$(plain <<<"$ref")" "$(above_raw "$STEADY_SCREEN" | plain)")"; return; }
  why=$(at_rest "$1" "$3") || { refuse "$2" "$1" session_file "$why" session="$(session_brief "$3")"; return; }
  [[ $why == "$fp" ]] || { refuse "$2" "$1" fingerprint "working (its session file was written within ${q} s)" \
    fp_before="$fp" fp_after="$why" session="$(session_brief "$3")"; return; }
  type_exactly "$1" "/exit " || { flog WARN "close: /exit would not go in; left open" name="$2" pane="$1" check=typing; return 13; }
  why=$(at_rest "$1" "$3")
  s=$(screen "$1")
  box=$(input_text "$s")
  # Each check in turn, the first that fails named: the file, a turn, the transcript, the box.
  local check='' more=()
  if [[ $why != "$fp" ]]; then
    if [[ $why =~ ^[0-9]+\ [0-9]+$ ]]; then
      check=fingerprint more=(fp_before="$fp" fp_after="$why" session="$(session_brief "$3")")
      why="working (its session file was written as /exit went in)"
    else
      check=session_file more=(session="$(session_brief "$3")")
    fi
  elif busy "$s"; then
    check=busy why="working (a turn started as /exit went in)" more=(spinner="$(near 4 | grep -E '… \(|esc to interrupt' | clip)")
  elif menu_open "$(above_raw "$s")" && ! menu_open "$ref"; then
    check=menu why="unconfirmed Claude Code's command menu opened over the transcript as \"/exit \" went in (a Claude Code that no longer shuts it on the space, or the space was lost), so a new turn would not show; fleet close needs updating for it"
    more=(differs="$(excerpt "$(plain <<<"$ref")" "$(above_raw "$s" | plain)")")
  elif [[ $(above_raw "$s") != "$ref" ]]; then
    check=transcript why="working (its screen changed as /exit went in)"
    more=(differs="$(excerpt "$(plain <<<"$ref")" "$(above_raw "$s" | plain)")")
  elif [[ $box != /exit ]]; then
    check=input_text why="working (its box changed as /exit went in)" more=(text="$(clip 80 <<<"$box")")
  elif ! steady "$1" "$g" "$ref"; then
    check=quiet_screen why="working (its screen changed within ${g} s of /exit going in)" box=$(input_text "$STEADY_SCREEN")
    more=(differs="$(excerpt "$(plain <<<"$ref")" "$(above_raw "$STEADY_SCREEN" | plain)")")
  elif why=$(at_rest "$1" "$3"); [[ $why != "$fp" ]]; then
    if [[ $why =~ ^[0-9]+\ [0-9]+$ ]]; then
      check=fingerprint more=(fp_before="$fp" fp_after="$why" session="$(session_brief "$3")")
      why="working (its session file was written within ${g} s of /exit going in)"
    else
      check=session_file more=(session="$(session_brief "$3")")
    fi
    box=$(input_text "$(screen "$1")")
  elif ! last_look "$1" "$ref" "$g"; then
    :
  fi
  if [[ -n $check ]]; then
    # Back out only our own /exit: text typed after it stays, and so does the close's refusal.
    [[ $box == /exit ]] && back_out "$1"
    local rc
    refuse "$2" "$1" "$check" "$why" "${more[@]}"; rc=$?
    # Text typed after our /exit stays, so the box still starts with it: Enter there would exit.
    [[ $box == /exit?* ]] && printf '%s\n' "note: $2's box still starts with \"/exit \" before the text typed after it; delete \"/exit \" before pressing Enter there, or the session exits" >&2
    return "$rc"
  fi
  t send-keys -t "$1" Enter
  exit_wait "$1"
}
# After /exit: 0 once PANE has gone; 14 when Claude Code asked to stop background work (cancelled
# with Esc, its default being "Exit and stop tasks"); 15 when it is still there after
# FLEET_CLOSE_EXIT_WAIT s. A former orchestrator's dialog is answered with that default instead:
# at_rest let through only his pane watcher, which his successor runs now.
exit_wait() { # PANE
  EXIT_STOPPED=0
  poll_until "${FLEET_CLOSE_EXIT_WAIT:-30}" exit_step "$1" && return "$EXIT_RC"
  return 15
}
# One look of exit_wait's: succeeds, its code in EXIT_RC, once the wait is over.
exit_step() { # PANE
  local s
  fleet_panes | grep -qx -- "$1" || { EXIT_RC=0; return 0; }
  s=$(screen "$1")
  if (( FORMER_ORCH && !EXIT_STOPPED )) && exit_dialog "$s"; then
    t send-keys -t "$1" Enter
    EXIT_STOPPED=1
    flog INFO "close: answered Exit and stop tasks for a former orchestrator" pane="$1"
  elif (( !FORMER_ORCH )) && exit_dialog "$s"; then
    t send-keys -t "$1" Escape
    EXIT_RC=14
    wait_for "$1" 5 no_exit_dialog || EXIT_RC=16
    return 0
  fi
  return 1
}
if [[ -z ${pane:-} && $name =~ ^%[0-9]+$ ]] && former_orch "$name"; then
  FORMER_ORCH=1 pane=$name sid=$FORMER_SID
  flog INFO "close: a former orchestrator's pane" name="$name" pane="$pane" session="$sid"
elif [[ -z ${pane:-} && $name =~ ^[0-9a-fA-F]{8}(-[0-9a-fA-F-]{0,28})?$ ]] && resolve_by_id "$name"; then
  :
elif [[ -z ${pane:-} ]]; then
  if ! { [[ -f $REGISTRY ]] && awk -F'\t' -v n="$name" '$2 "" == n "" { f = 1; exit } END { exit !f }' "$REGISTRY" 2>/dev/null; } && [[ -r $DONE_REPORTS ]]; then
    dr_at="" dr_pane=""
    IFS=$'\t' read -r dr_at dr_pane < <(awk -F'\t' -v n="$name" '
      $2 "" == n "" && ($4 == "sent" || $4 == "queued" || $4 == "delivered" || $4 == "acked") {
        a = $1; p = $3
      }
      END { if (p != "") printf "%s\t%s\n", (a != "" ? a : "-"), p }
    ' "$DONE_REPORTS" 2>/dev/null)
    [[ $dr_at == - ]] && dr_at=""
    if [[ -n $dr_pane ]]; then
      if ! panes_now=$(fleet_panes); then
        flog WARN "close: fleet tmux unreachable; report kept" name="$name" pane="$dr_pane" check=tmux
        err "cannot reach fleet tmux; $name's report stays in done-reports.tsv [check: tmux]"
        exit 1
      fi
      if ! [[ $dr_pane =~ ^%[0-9]+$ ]] || ! grep -qx -- "$dr_pane" <<<"$panes_now"; then
        flog INFO "close: stale report pane is gone; record cleared" name="$name" pane="$dr_pane"
        echo "already closed: $name"
        with_registry dr_drop_sent "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
        exit 0
      elif pane_held_by_other "$dr_pane" "$name" "" 1; then
        flog WARN "close: stale report pane now belongs to another agent; left open, record cleared" name="$name" pane="$dr_pane" holder="$HOLDER" check=pane_session
        if [[ $HOLDER == *unreadable* ]]; then
          err "left open: $dr_pane cannot be verified ($HOLDER) [check: pane_session; fleet close --why $name]"
          exit 1
        fi
        with_registry dr_drop_sent "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
        if dr_has_status "$name" 1; then
          echo "left open: $dr_pane now belongs to $HOLDER; kept $name's undelivered report for fleet inbox"
        else
          echo "left open: $dr_pane now belongs to $HOLDER; $name's record is cleared"
        fi
        exit 1
      else
        srv_start=$(t display-message -p '#{start_time}' 2>/dev/null || true)
        born=$(pane_born "$dr_pane" 2>/dev/null || true)
        if { [[ $srv_start =~ ^[0-9]+$ && $dr_at =~ ^[0-9]{1,12}$ ]] && (( dr_at < srv_start )); } ||
          { [[ $born =~ ^[0-9]+$ && $dr_at =~ ^[0-9]{1,12}$ ]] && (( dr_at + 2 < born )); }; then
          flog WARN "close: stale report is older than the pane; left open, record cleared" name="$name" pane="$dr_pane" check=pane_session
          with_registry dr_drop_sent "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
          if dr_has_status "$name" 1; then
            echo "left open: $dr_pane is newer than $name's report; kept $name's undelivered report for fleet inbox"
          else
            echo "left open: $dr_pane is newer than $name's report; $name's record is cleared"
          fi
          exit 1
        fi
      fi
    fi
  fi
  nor=""
  [[ -n $FORMER_WHY ]] && nor=", nor a former orchestrator's pane: $FORMER_WHY"
  flog WARN "close: no finished agent of that name" name="$name" check=finished former_orchestrator="${FORMER_WHY:-}"
  err "no finished agent named $name (fleet done marks one finished first)$nor [check: finished]"
  exit 1
fi
if ! panes_now=$(fleet_panes); then
  flog WARN "close: fleet tmux unreachable; left open" name="$name" pane="$pane" check=tmux
  err "cannot reach fleet tmux; $name stays open [check: tmux]"
  exit 1
elif ! grep -qx -- "$pane" <<<"$panes_now"; then
  flog INFO "close: the pane is gone; nothing to close" name="$name" pane="$pane"
  session_alive "$sid" || mark_session_ended "$sid" "gone"
  echo "already closed: $name"
  with_registry dr_drop_sent "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
  exit 0
elif pane_held_by_other "$pane" "$name" "$sid" 0 || { { ! pane_runs "$pane" "$sid" || session_file_stale "$pane" "$sid"; } && pane_held_by_other "$pane" "$name" "$sid" 1; }; then
  # A pane id reused by another live agent (even if the old session file was
  # never marked ended): never ours to close or signal, say who holds it, and clear delivered rows.
  flog WARN "close: the pane now belongs to another agent; left open, record cleared" name="$name" pane="$pane" holder="$HOLDER" check=pane_session
  if [[ $HOLDER == *unreadable* ]]; then
    err "left open: $pane cannot be verified ($HOLDER) [check: pane_session; fleet close --why $name]"
    exit 1
  fi
  session_alive "$sid" || mark_session_ended "$sid" "gone"
  with_registry dr_drop_sent "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
  if dr_has_status "$name" 1; then
    echo "left open: $pane now belongs to $HOLDER; kept $name's undelivered report for fleet inbox"
  else
    echo "left open: $pane now belongs to $HOLDER; $name's record is cleared"
  fi
  exit 1
elif ! pane_runs "$pane" "$sid"; then
  # Its fleet file is gone or unreadable: not ours to close, and the record stays.
  flog WARN "close: the pane does not run the finished session; left open" name="$name" pane="$pane" check=pane_session
  err "left open: $pane no longer runs $name's session (or its fleet file is gone) [check: pane_session; fleet close --why $name]"
  exit 1
elif (( !FORMER_ORCH )) && { [[ $pane == "$(orchestrator)" ]] || jq -e '.orchestrator == true' -- "$KLEPSYDRA_DIR/fleet/$sid.json" >/dev/null 2>&1; }; then
  # Two signals, either enough: orchestrator.pane, and the session file's own flag.
  flog WARN "close: the orchestrator's pane; left open" name="$name" pane="$pane" check=orchestrator \
    by="$([[ $pane == "$(orchestrator)" ]] && echo orchestrator.pane || echo session_file)"
  err "refused: $pane is the orchestrator's pane [check: orchestrator; fleet close --why $name]"
  exit 1
else
  close_claude_pane "$pane" "$name" "$sid" || exit 1
fi
with_registry dr_drop "$name" || { err "done-reports.tsv could not be updated"; exit 1; }
