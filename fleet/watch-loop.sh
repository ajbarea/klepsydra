#!/usr/bin/env bash
# watch-loop.sh: the pane watcher as a service (klepsydra#558, fleet-watch.service).
# It runs watch-panes.sh on every registered agent pane (panes.tsv, live on the
# fleet's server) and, when that reports (an agent idle after its done line, at a
# usage limit, dead or gone, or a CI alert for the orchestrator), sends the line to
# whoever orchestrator.pane names by `fleet send`, then watches again. So a wake
# no longer ends the watch, a handover needs no re-arm (the next send reads the
# new record), and memory pressure that stops an orchestrator's background shells
# leaves it running (systemd restarts it if it dies).
# A pane it reported is left out until its last "done HH:MM" line changes (it
# finished another turn), so one finished agent wakes him once; a gone one leaves
# panes.tsv. A launch or close restarts the watch on the new set, each pane's idle
# time carried over (watch-since). A wake not yet
# delivered (held, mixed, limited, no orchestrator on record) is kept in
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

last_done() { # PANE: its last done line, what another finished turn changes
  screen_parse "$(screen "$1")"
  grep -oE "$DONE_RE" <<<"$SCR_PLAIN" | tail -1
}
# The panes to watch now: registered, live, not the orchestrator's, and not one
# reported whose last done line is still the one it was reported with.
watched() {
  local live orch p key rep
  live=" $(fleet_panes | tr '\n' ' ') " orch=$(orchestrator)
  declare -A was=()
  while IFS=$'\t' read -r p key; do [[ -n $p ]] && was[$p]=$key; done <"$REPORTED" 2>/dev/null
  awk -F'\t' '$1 ~ /^%[0-9]+$/ { print $1 }' "$REGISTRY" 2>/dev/null | while IFS= read -r p; do
    [[ $live == *" $p "* && $p != "$orch" ]] || continue
    if [[ -n ${was[$p]+set} ]]; then
      rep=$(last_done "$p")
      [[ $rep == "${was[$p]}" ]] && continue
    fi
    printf '%s ' "$p"
  done
}
# Keep only the reported panes still registered, minus PANE (watched again).
forget_reported() { # [PANE]
  local tmp
  [[ -e $REPORTED ]] || return 0
  tmp=$REPORTED.$$
  awk -F'\t' -v drop="${1:-}" 'NR == FNR { if ($1 ~ /^%/) reg[$1] = 1; next } ($1 in reg) && $1 != drop' "$REGISTRY" "$REPORTED" >"$tmp" 2>/dev/null &&
    mv -f -- "$tmp" "$REPORTED"
}
reported() { # PANE
  forget_reported "$1"
  printf '%s\t%s\n' "$1" "$(last_done "$1")" >>"$REPORTED"
}
# Send each pending wake to the orchestrator on record, oldest first; stop at the
# first not delivered (kept for the next tick). Fails while any is left.
LAST_HELD=""
deliver_pending() {
  local orch line got rest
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
  deliver_pending
  forget_reported
  set=$(watched)
  # shellcheck disable=SC2086 # the set is pane ids, split on purpose
  IDLE_S=$IDLE_S WATCH_TICK=$TICK_S WATCH_SINCE_FILE=$SINCE bash "$here/watch-panes.sh" $set >"$OUT" 2>/dev/null &
  wpid=$!
  changed=0
  while kill -0 "$wpid" 2>/dev/null; do
    sleep "$TICK_S" &
    wait $! 2>/dev/null
    kill -0 "$wpid" 2>/dev/null || break
    deliver_pending
    if [[ $(watched) != "$set" ]]; then
      kill "$wpid" 2>/dev/null
      changed=1
      break
    fi
  done
  wait "$wpid" 2>/dev/null
  wpid=""
  if (( changed )); then
    flog INFO "watch: the agents changed; watching the new set" event=fleet.watch.set panes="$(watched)"
    continue
  fi
  line=$(head -1 "$OUT" 2>/dev/null)
  if [[ -z $line ]]; then
    sleep "$TICK_S" # watch-panes ended with nothing to say (killed, a bad pane): look again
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
    GONE) forget_reported "$pane" ;;
  esac
  printf '%s\n' "$msg" >>"$PENDING"
  flog INFO "watch: reported" event=fleet.watch.report kind="$kind" line="$line"
done
