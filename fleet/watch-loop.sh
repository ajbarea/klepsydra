#!/usr/bin/env bash
# watch-loop.sh: the pane watcher as a service (fleet-watch.service).
# It runs watch-panes.sh on every registered agent pane (panes.tsv, live on the
# fleet's server) and, when that reports (an agent idle after its done line, at a
# usage limit, dead or gone, or a CI alert for the orchestrator), sends the line to
# whoever orchestrator.pane names by `fleet send`, then watches again. A handover
# needs no re-arm (the next send reads the new record), and memory pressure that
# stops an orchestrator's background shells leaves it running.
# A pane it reported is left out until it works again or its last "done HH:MM"
# line changes, so one finished agent wakes him once. A registered pane that
# leaves tmux (a crash, a kill) is reported GONE; one fleet close took out of
# panes.tsv is not. A launch or close restarts the watch on the new set, each
# pane's idle time carried over (watch-since). A wake not yet delivered (held,
# mixed, limited, no orchestrator on record, a move under way) is kept in
# watch-pending and sent again each tick, oldest first.
#   FLEET_WATCH_IDLE_S (1800): an agent idle this long after its done line wakes him.
#   FLEET_WATCH_TICK_S (30): how often the set and the pending wakes are looked at.
set -u
FLEET_TARGET=fleet::watch-loop
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
IDLE_S=$(num_env FLEET_WATCH_IDLE_S 1800 0 86400) || exit 2
TICK_S=$(num_env FLEET_WATCH_TICK_S 30 1 3600) || exit 2
REPORTED=$FLEET_STATE/watch-reported # PANE<TAB>last done line when reported
PENDING=$FLEET_STATE/watch-pending   # wakes not yet delivered, one a line
OUT=$FLEET_STATE/.watch-loop.out
SINCE=$FLEET_STATE/watch-since       # each pane's idle start, kept across restarts of the watch
DONE_RE='done [0-9]{1,2}:[0-9][0-9] [AP]M'
wpid=""
trap '[[ -n $wpid ]] && kill "$wpid" 2>/dev/null; exit 143' TERM
trap '[[ -n $wpid ]] && kill "$wpid" 2>/dev/null; exit 130' INT

last_done() { # PANE: its last done line, what another finished turn changes; ? when no screen came
  screen_parse "$(screen "$1")"
  [[ -n $SCR_PLAIN ]] || { echo '?'; return 0; }
  grep -oE "$DONE_RE" <<<"$SCR_PLAIN" | tail -1
}
# The panes to watch now: registered, live, not the orchestrator's, and not one
# reported (forget_reported drops a pane from that list once it works again).
watched() {
  local live orch p key
  live=" $(fleet_panes | tr '\n' ' ') " orch=$(orchestrator)
  declare -A was=()
  while IFS=$'\t' read -r p key; do [[ -n $p ]] && was[$p]=1; done 2>/dev/null <"$REPORTED"
  awk -F'\t' '$1 ~ /^%[0-9]+$/ { print $1 }' "$REGISTRY" 2>/dev/null | while IFS= read -r p; do
    [[ $live == *" $p "* && $p != "$orch" && -z ${was[$p]:-} ]] && printf '%s ' "$p"
  done
}
# Panes no watch-panes and no row of REPORTED answers for: each one dropped from
# REPORTED, and all of a watch that ended. One stays here until a watch on it starts
# or it is GONE, so none goes unseen between two watches (#1059).
OWED=""
# Keep only the reported panes still registered, minus PANE and each one that
# works again (busy, or another done line), which is watched again: a limit or
# a death in its next turn still wakes him. No screen says nothing: its row stays.
forget_reported() { # [PANE]
  local tmp p key s now keep="" live
  [[ -s $REPORTED ]] || return 0
  live=" $(fleet_panes | tr '\n' ' ') "
  while IFS=$'\t' read -r p key; do
    [[ $p =~ ^%[0-9]+$ && $p != "${1:-}" ]] || continue
    grep -q "^$p"$'\t' "$REGISTRY" 2>/dev/null || continue
    # Reported, then gone with its session still open (a crash after its turn): GONE too.
    if [[ $live != *" $p "* ]] && queue_gone "$p"; then continue; fi
    s=$(screen "$p" 2>/dev/null)
    screen_parse "$s"
    if [[ -n $SCR_PLAIN ]]; then
      now=$(grep -oE "$DONE_RE" <<<"$SCR_PLAIN" | tail -1)
      [[ $key == '?' ]] && key=$now # not read when it was reported: read now
      if busy "$s" || [[ $now != "$key" ]]; then OWED+="$p "; continue; fi
    fi
    keep+="$p"$'\t'"$key"$'\n'
  done <"$REPORTED"
  tmp=$REPORTED.$$
  printf '%s' "$keep" >"$tmp" && mv -f -- "$tmp" "$REPORTED"
}
# A pane that left tmux while its session never ended (a crash, a kill): GONE. Fails,
# with nothing said, while it is there or tmux does not answer.
queue_gone() { # PANE
  local live n sid
  live=$(fleet_panes) && [[ -n $live ]] || return 1
  grep -qx -- "$1" <<<"$live" && return 1
  sid=$(awk -F'\t' -v p="$1" '$1 == p { print $4; exit }' "$REGISTRY" 2>/dev/null)
  [[ -n $sid ]] || return 0
  # A session that ended (its SessionEnd stamped the card: fleet close, /exit) left as asked.
  jq -e '.ended == null' "$KLEPSYDRA_DIR/fleet/$sid.json" >/dev/null 2>&1 || return 0
  n=$(name_of "$1")
  printf '%s\n' "fleet-watch: GONE $1${n:+ ($n)}" >>"$PENDING"
  flog INFO "watch: reported" event=fleet.watch.report kind=GONE line="GONE $1"
}
# The owed panes against SET, just read: OWED keeps those in it, and those not in it
# that are not known to be gone. The rest are GONE, reported, or no longer watched.
settle_owed() { # SET
  local p kept=" " seen=" " orch
  orch=$(orchestrator)
  for p in $OWED; do
    [[ $seen == *" $p "* ]] && continue
    seen+="$p "
    if [[ " $1 " != *" $p "* ]]; then
      [[ $p == "$orch" ]] && continue
      grep -q "^$p"$'\t' "$REGISTRY" 2>/dev/null || continue
      grep -q "^$p"$'\t' "$REPORTED" 2>/dev/null && continue
      queue_gone "$p" && continue
    fi
    kept+="$p "
  done
  OWED=$kept
}
reported() { # PANE
  forget_reported "$1"
  printf '%s\t%s\n' "$1" "$(last_done "$1")" >>"$REPORTED"
  OWED=${OWED//" $1 "/ } # its row answers for it: in both, one crash would be GONE twice
}
# Send each pending wake to the orchestrator on record, oldest first; stop at the
# first not delivered (kept for the next tick). Fails while any is left.
LAST_HELD=""
deliver_pending() {
  local orch line got rest tl rc=0
  [[ -s $PENDING ]] || return 0
  # A move of the orchestrator holds fleet schedule's tick lock from before his
  # old pane closes until the new records are written: a wake then waits, as
  # fleet schedule's sends do, so it never lands in a pane the move checks.
  exec {tl}>>"$FLEET_STATE/.schedule-tick.lock"
  if ! flock -n "$tl"; then
    exec {tl}>&-
    [[ $LAST_HELD == moving ]] || flog INFO "watch: a wake waits for fleet schedule's tick lock (a move, a schedule send or a keepalive pass)" event=fleet.watch.held
    LAST_HELD=moving
    return 1
  fi
  deliver_locked {tl}>&-
  rc=$?
  exec {tl}>&-
  return "$rc"
}
deliver_locked() {
  local orch line got
  orch=$(orchestrator)
  while [[ -s $PENDING ]]; do
    line=$(head -n 1 "$PENDING")
    if [[ -z $line ]]; then
      tail -n +2 "$PENDING" >"$PENDING.$$" && mv -f -- "$PENDING.$$" "$PENDING"
      continue
    fi
    if [[ ! $orch =~ ^%[0-9]+$ ]] || ! fleet_panes | grep -qx -- "$orch"; then
      [[ $LAST_HELD == none ]] || flog WARN "watch: a wake waits: no live orchestrator pane on record" pane="${orch:-none}"
      LAST_HELD=none
      return 1
    fi
    got=$(bash "$here/send.sh" "$orch" - <<<"$line" 2>/dev/null) || true
    got=${got##*$'\n'}
    case $got in
      sent | queued)
        flog INFO "watch: woke the orchestrator" event=fleet.watch.wake pane="$orch" result="$got" line="$line"
        tail -n +2 "$PENDING" >"$PENDING.$$" && mv -f -- "$PENDING.$$" "$PENDING"
        LAST_HELD=""
        ;;
      *)
        [[ $LAST_HELD == "$got" ]] || flog WARN "watch: a wake not delivered; sent again next tick" pane="$orch" result="${got:-none}" line="$line"
        LAST_HELD=$got
        return 1
        ;;
    esac
  done
  return 0
}
name_of() { awk -F'\t' -v p="$1" '$1 == p { print $2; exit }' "$REGISTRY" 2>/dev/null; } # PANE

flog INFO "watch loop started" event=fleet.watch.start idle_s="$IDLE_S" tick_s="$TICK_S"
while :; do
  forget_reported
  set=$(watched)
  settle_owed "$set"
  deliver_pending # may wait: a pane of the set that goes meanwhile is GONE to watch-panes
  # Those in the set are watch-panes' from here.
  for p in $set; do OWED=${OWED/" $p "/ }; done
  # shellcheck disable=SC2086 # the set is pane ids, split on purpose
  IDLE_S=$IDLE_S WATCH_TICK=$TICK_S WATCH_SINCE_FILE=$SINCE bash "$here/watch-panes.sh" $set >"$OUT" 2>/dev/null &
  wpid=$!
  changed=0
  while kill -0 "$wpid" 2>/dev/null; do
    sleep "$TICK_S" &
    wait $! 2>/dev/null
    kill -0 "$wpid" 2>/dev/null || break
    deliver_pending
    forget_reported
    now=$(watched)
    settle_owed "$now"
    if [[ $now != "$set" ]]; then
      kill "$wpid" 2>/dev/null
      changed=1
      break
    fi
  done
  wait "$wpid" 2>/dev/null
  wpid=""
  # What it said before it ended or was stopped is reported either way.
  line=$(head -1 "$OUT" 2>/dev/null)
  : >"$OUT"
  OWED+=" $set " # it names one pane at most: the others may have gone too
  if (( changed )); then
    flog INFO "watch: the agents changed; watching the new set" event=fleet.watch.set
  fi
  if [[ -z $line ]]; then
    (( changed )) || sleep "$TICK_S" # watch-panes ended with nothing to say (a bad pane): look again
    continue
  fi
  read -r kind pane _ <<<"$line"
  msg="fleet-watch: $line"
  case $kind in
    IDLE | LIMIT | DEAD)
      reported "$pane"
      n=$(name_of "$pane")
      [[ -n $n ]] && msg="fleet-watch: $kind $pane ($n)${line#"$kind $pane"}"
      ;;
    GONE) continue ;; # owed: settle_owed says it
  esac
  printf '%s\n' "$msg" >>"$PENDING"
  flog INFO "watch: reported" event=fleet.watch.report kind="$kind" line="$line"
done
