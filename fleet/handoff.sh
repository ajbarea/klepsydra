#!/usr/bin/env bash
# handoff.sh [--note TEXT | --note-file FILE]: write the orchestrator's handoff
# state (klepsydra#582) from the live fleet to $FLEET_STATE/handoff.json: the
# orchestrator on record, every registered worker and its state, fleet schedule,
# the session crons still to add, the pane watcher, the next slots in cap.conf
# order, AJ's needs-you lines and each account's room, each section stamped with
# the time it was checked. fleet/handoff.py validates it before it is written: a
# state missing a field is refused (exit 1) and the last good one stays.
# The orchestrator hook gives it to each new orchestrator session (SessionStart:
# startup, clear, compact), stale sections marked "unverified since HH:MM".
#   --resume       a new orchestrator's first step, safe to run again: records the
#                  calling session as the orchestrator, closes the last one's pane,
#                  adds its session crons (and a cron-prompts-*.json not yet added)
#                  to fleet schedule, starts the pane watcher unit, writes the state
#   --check [FILE] validate FILE (handoff.json by default); exit 1 naming each fault
#   --show         print the state as the new session reads it
set -u
FLEET_TARGET=fleet::handoff
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
USAGE="usage: fleet handoff [--note TEXT | --note-file FILE] | --resume | --check [FILE] | --show"
HANDOFF=${FLEET_HANDOFF:-$FLEET_STATE/handoff.json}
PY=(python3 -I "$here/handoff.py")
SC=${FLEET_SYSTEMCTL:-systemctl}
NOW=${FLEET_NOW:-$(date +%s)}
WATCH_UNIT=fleet-watch.service

# One record file of the state folder, blanks stripped; nothing (and no error) when it is not there.
rec() { [[ -r $FLEET_STATE/$1 ]] && tr -d '\r\n\t ' <"$FLEET_STATE/$1"; return 0; } # FILE

# --- gathering: each prints one JSON value -------------------------------------------

# Every registered agent with its state: gone (no pane), dead (open, nothing in
# it), parked (under the worker cap), limited (at a usage limit, its reset), running.
workers_json() {
  local p name brief sid cwd cfg live st note s l rows=""
  live=" $(fleet_panes | tr '\n' ' ') "
  local pinfo
  pinfo=$(t list-panes -s -t "$FLEET_SESSION" -F "#{pane_id}"$'\t'"$PANE_DEAD_FMT" 2>/dev/null)
  while IFS=$'\t' read -r p name brief sid cwd cfg; do
    [[ $p =~ ^%[0-9]+$ ]] || continue
    note=""
    if [[ $live != *" $p "* ]]; then
      st=gone
    else
      st=running
      local line dead pst sig pid cmd mark
      line=$(grep -m1 "^$p"$'\t' <<<"$pinfo")
      if [[ $line == *$'\t'* ]]; then
        IFS=$'\t' read -r _ dead pst sig pid cmd mark <<<"$line"
        if pane_dead_reason "$dead" "$pst" "$sig" "$pid" "$cmd" "$mark"; then st=dead note=$DEAD_WHY; fi
      fi
      if [[ $st == running ]]; then
        if cap_parked "$p" "$sid" >/dev/null 2>&1; then
          st=parked note="waits for a slot under the worker cap"
        else
          s=$(screen "$p")
          if l=$(pane_limited "$p" "$s"); then st=limited note=$(reset_label "${l%%$'\t'*}" "${l#*$'\t'}"); fi
        fi
      fi
    fi
    rows+=$(jq -cn --arg p "$p" --arg n "$name" --arg s "$st" --arg note "$note" --arg cfg "$cfg" --arg sid "$sid" \
      '{pane: $p, name: $n, state: $s, session: $sid, config: $cfg} + (if $note != "" then {note: $note} else {} end)')$'\n'
  done <"$REGISTRY"
  jq -sc '.' <<<"$rows"
}

schedule_json() {
  python3 -I "$here/schedule.py" list --json 2>/dev/null | jq -c '[.[] | {id, when: (if .cron then "cron " + .cron
    else "once " + (.at | tostring) end), prompt: (.prompt | tostring | gsub("\\s+"; " ") | .[0:200])}
    + (if .held then {held} else {} end)]' 2>/dev/null || echo '[]'
}

# The pane watcher: its unit's state (active, inactive, failed, missing) and the panes it watches.
watcher_json() {
  local unit panes
  if ! "$SC" --user cat "$WATCH_UNIT" >/dev/null 2>&1; then unit=missing
  else unit=$("$SC" --user is-active "$WATCH_UNIT" 2>/dev/null); unit=${unit:-unknown}; fi
  panes=$(watch_args)
  jq -cn --arg u "$unit" --arg p "$panes" '{unit: $u, panes: ($p | split(" ") | map(select(. != "")))}'
}
# The panes every running watch-panes.sh watches, deduplicated.
watch_args() {
  ${FLEET_PS:-ps} -eo args= 2>/dev/null | awk '$1 ~ /(^|\/)bash$/ && $2 ~ /(^|\/)watch-panes\.sh$/ { for (i = 3; i <= NF; i++) print $i }' |
    grep -E '^%[0-9]+$' | sort -u | tr '\n' ' '
}

# cap.conf's order names with no registered pane and no finish on record.
next_slots_json() {
  local k a
  local -A taken=()
  while IFS=$'\t' read -r _ a _; do [[ -n $a ]] && taken[$a]=1; done <"$REGISTRY"
  [[ -r ${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} ]] &&
    while IFS=$'\t' read -r _ a _; do [[ -n $a ]] && taken[$a]=1; done <"${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}"
  cap_conf | while IFS=$'\t' read -r k a _; do
    [[ $k == order && -z ${taken[$a]:-} ]] && printf '%s\n' "$a"
  done | jq -Rsc 'split("\n") | map(select(. != ""))'
}

# The lines under "## Needs you" in AJ's needs-you.md, one each.
asks_json() {
  local f=${FLEET_NEEDS_YOU:-$FLEET_BRIEFING/needs-you.md}
  awk '/^## /{ on = ($0 ~ /^## Needs you/) ; next } on && /^- / { print }' "$f" 2>/dev/null |
    jq -Rsc 'split("\n") | map(select(. != "") | sub("^- "; "") | .[0:300])'
}

capacity_json() {
  bash "$here/accounts.sh" --json 2>/dev/null | jq -c '[.[] | {label: (.label // .source // "?"), five_hour_room, weekly_room,
    five_hour_resets_at, weekly_resets_at}]' 2>/dev/null || echo '[]'
}

write_state() { # NOTES
  local osid opane oface ocfg by_sid by_pane by_face sid
  opane=$(orchestrator) osid=$(rec orchestrator.session) oface=$(rec orchestrator.face) ocfg=$(rec orchestrator.config)
  by_pane=${TMUX_PANE:-} by_sid="" by_face=""
  if [[ $by_pane =~ ^%[0-9]+$ ]] && sid=$(live_session "$by_pane" 2>/dev/null); then by_sid=$sid; fi
  [[ $by_sid == "$osid" ]] && by_face=$oface
  jq -n --argjson now "$NOW" --arg bs "$by_sid" --arg bp "$by_pane" --arg bf "$by_face" \
    --arg op "$opane" --arg os "$osid" --arg of "$oface" --arg oc "$ocfg" \
    --argjson workers "$(workers_json)" --argjson schedule "$(schedule_json)" \
    --argjson crons "$(orch_crons_of "$osid" | jq -sc '.' 2>/dev/null || echo '[]')" \
    --argjson watcher "$(watcher_json)" --argjson next "$(next_slots_json)" \
    --argjson asks "$(asks_json)" --argjson cap "$(capacity_json)" --arg notes "$1" '
    {v: 1, written_at: $now, written_by: {session: $bs, pane: $bp, face: $bf},
     orchestrator: {pane: $op, session: $os, face: $of, config: $oc},
     workers: $workers, schedule: $schedule,
     session_crons: ($crons | map({fid, schedule: (.schedule | tostring), recurring: (.recurring != false), prompt: (.prompt | tostring)})),
     watcher: $watcher, next_slots: $next, asks: $asks, capacity: $cap,
     checked: ({} | .workers = $now | .watcher = $now | .capacity = $now | .schedule = $now
       | .session_crons = $now | .next_slots = $now | .asks = $now),
     notes: $notes}' | "${PY[@]}" write "$HANDOFF"
}

# --- --resume -----------------------------------------------------------------------

resume() {
  local me sid card face old_pane old_sid got rc=0 newest mark
  me=${TMUX_PANE:-}
  if [[ ! $me =~ ^%[0-9]+$ || ${TMUX:-} != *"/$FLEET_SOCK,"* ]]; then
    err "fleet handoff --resume runs in the new orchestrator's own pane on the fleet's tmux server"; return 2
  fi
  sid=$(live_session "$me") || { err "no live Claude Code session in $me"; return 1; }
  card=$KLEPSYDRA_DIR/fleet/$sid.json
  if [[ $(jq -r '.orchestrator // false' "$card" 2>/dev/null) != true ]]; then
    err "the session in $me is no orchestrator (its card says so): a worker never takes the orchestrator's records"; return 1
  fi
  old_pane=$(orchestrator) old_sid=$(rec orchestrator.session)
  PREV=$FLEET_STATE/orchestrator.previous # the orchestrator these records named before, until its pane is closed and its crons added
  # 1. The records name this session (a move has written them already; a handover by hand has not).
  if [[ $old_pane != "$me" || $old_sid != "$sid" ]]; then
    printf '%s\t%s\n' "$old_pane" "$old_sid" >"$PREV"
    printf '%s\n' "$me" >"$FLEET_STATE/orchestrator.pane"
    printf '%s\n' "$sid" >"$FLEET_STATE/orchestrator.session"
    case $(jq -r '.orchestrator_face // empty' "$card" 2>/dev/null) in
      bf_emma | bf_alice) face=athena ;; am_michael) face=heph ;; *) face="" ;;
    esac
    [[ -n $face ]] && printf '%s\n' "$face" >"$FLEET_STATE/orchestrator.face"
    flog INFO "handoff: the records name the new orchestrator" event=fleet.handoff.records pane="$me" session="$sid" from_pane="$old_pane" from_session="$old_sid"
    echo "ok: records: orchestrator.pane $me, .session ${sid:0:8}${face:+, .face $face}"
  else
    echo "ok: records already name this session ($me, ${sid:0:8})"
  fi
  # The last orchestrator: the one just replaced, else one a run before left unfinished.
  old_pane="" old_sid=""
  { IFS=$'\t' read -r old_pane old_sid; } <"$PREV" 2>/dev/null
  [[ $old_sid == "$sid" ]] && old_sid=""
  [[ $old_pane == "$me" ]] && old_pane=""
  # 2. The last orchestrator's pane closes (fleet close %N, #444), so two never run.
  if [[ $old_pane =~ ^%[0-9]+$ ]] && fleet_panes | grep -qx -- "$old_pane"; then
    if got=$(bash "$here/close.sh" "$old_pane" 2>&1); then echo "ok: closed the last orchestrator's pane $old_pane"
    else rc=1; echo "failed: the last orchestrator's pane $old_pane did not close: ${got##*$'\n'} (fleet close --why $old_pane)"; fi
  else
    echo "ok: no other orchestrator pane open"
  fi
  # 3. His session crons join fleet schedule once his pane has closed (a move did it already).
  if [[ -z $old_sid ]]; then
    echo "ok: no session crons left to add"
  elif [[ $old_pane =~ ^%[0-9]+$ ]] && fleet_panes | grep -qx -- "$old_pane"; then
    rc=1; echo "failed: the last session's crons wait until its pane $old_pane closes (run fleet handoff --resume again then)"
  else
    if orch_crons_of "$old_sid" | grep -q .; then
      orch_crons_import "$old_sid" "$me"
      echo "ok: the last session's crons joined fleet schedule (fleet schedule list; a refusal is sent to you)"
    else
      echo "ok: no session crons left to add"
    fi
    rm -f -- "$PREV"
  fi
  # 4. A cron-prompts file (the orchestrator's own list, before fleet schedule) not yet added.
  newest=$(ls -1t -- "$FLEET_STATE"/cron-prompts-*.json 2>/dev/null | head -1)
  if [[ -n $newest ]]; then
    mark=$FLEET_STATE/.cron-prompts-added
    if [[ $(cat "$mark" 2>/dev/null) == "$(sha256sum <"$newest" | cut -c1-64)" ]]; then
      echo "ok: ${newest##*/} already added to fleet schedule"
    elif got=$("${PY[@]}" import-crons "$newest" 2>&1); then
      sha256sum <"$newest" | cut -c1-64 >"$mark"
      echo "ok: ${newest##*/} added to fleet schedule:"; sed 's/^/  /' <<<"$got"
    else
      rc=1; echo "failed: ${newest##*/} not all added (each refusal below; add it by hand with fleet schedule add):"; sed 's/^/  /' <<<"$got"
    fi
  fi
  # 5. The pane watcher unit runs (klepsydra#558): it reads panes.tsv and wakes whoever is on record.
  if ! "$SC" --user cat "$WATCH_UNIT" >/dev/null 2>&1; then
    rc=1; echo "failed: no $WATCH_UNIT unit: run fleet install, then fleet handoff --resume again"
  elif "$SC" --user is-active --quiet "$WATCH_UNIT" 2>/dev/null; then
    echo "ok: the pane watcher unit runs"
  elif "$SC" --user enable --now "$WATCH_UNIT" >/dev/null 2>&1 && "$SC" --user is-active --quiet "$WATCH_UNIT" 2>/dev/null; then
    flog INFO "handoff: pane watcher unit started" event=fleet.handoff.watcher unit="$WATCH_UNIT"
    echo "ok: started the pane watcher unit"
  else
    rc=1; echo "failed: the pane watcher unit did not start: systemctl --user status $WATCH_UNIT"
  fi
  # 6. The state, written from what is live now.
  if write_state ""; then echo "ok: wrote $HANDOFF"; else rc=1; echo "failed: the handoff state was refused (above)"; fi
  flog "$( ((rc)) && echo WARN || echo INFO)" "handoff: resume ran" event=fleet.handoff.resume pane="$me" session="$sid" rc="$rc"
  return "$rc"
}

case ${1:-} in
  "")
    write_state "" && echo "wrote $HANDOFF" ;;
  --note)
    (( $# == 2 )) || { err "$USAGE"; exit 2; }
    write_state "$2" && echo "wrote $HANDOFF" ;;
  --note-file)
    (( $# == 2 )) && [[ -r $2 ]] || { err "$USAGE"; exit 2; }
    write_state "$(<"$2")" && echo "wrote $HANDOFF" ;;
  --resume)
    (( $# == 1 )) || { err "$USAGE"; exit 2; }
    resume ;;
  --check)
    (( $# <= 2 )) || { err "$USAGE"; exit 2; }
    "${PY[@]}" check "${2:-$HANDOFF}" && echo "valid: ${2:-$HANDOFF}" ;;
  --show)
    (( $# == 1 )) || { err "$USAGE"; exit 2; }
    FLEET_NOW=$NOW "${PY[@]}" render "$HANDOFF" ;;
  -h | --help) printf '%s\n' "$USAGE" ;;
  -*) fleet_unknown_opt "$1" "$USAGE" ;;
  *) err "$USAGE"; exit 2 ;;
esac
