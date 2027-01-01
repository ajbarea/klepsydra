#!/usr/bin/env bash
# handoff.sh [--note TEXT | --note-file FILE]: write the orchestrator's handoff
# state from the live fleet to $FLEET_STATE/handoff.json: the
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
#                  to fleet schedule, starts the pane watcher unit, names every report
#                  still unread in fleet inbox, writes the state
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
LOCK_WAIT_S=$(num_env FLEET_HANDOFF_LOCK_WAIT 90 0 600) || exit 2
TL=""

# A step of --resume that failed: a line of its report, whose steps read ok:, failed: or unread:, and one
# in the fleet log, which otherwise holds only how many failed.
failed() { # TEXT [KEY=VALUE...]
  echo "failed: $1" # logcheck: ignore[stderr-for-errors] # the report the new orchestrator reads
  flog WARN "handoff: a step of the resume failed" event=fleet.handoff.step_failed why="$1" "${@:2}" 2>/dev/null
}
indent() { local l; while IFS= read -r l; do printf '  %s\n' "$l"; done <<<"$1"; } # TEXT
# One record file of the state folder, blanks stripped; nothing (and no error) when it is not there.
rec() { [[ -r $FLEET_STATE/$1 ]] && tr -d '\r\n\t ' <"$FLEET_STATE/$1"; return 0; } # FILE

# --- gathering: each prints one JSON value ---

# Every registered agent with its state: gone (no pane), dead (open, nothing in
# it), parked (under the worker cap), limited (at a usage limit, its reset), running.
workers_json() {
  local p name brief sid cwd cfg live st note s l rows=""
  [[ ! -e $REGISTRY || -r $REGISTRY ]] || return 1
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
    + (if .held then {held} else {} end)]'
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

# The agents cap.conf's order (priority, highest first; a name listed twice
# ranks by its first line, as cap_ranks reads it) would launch next, a guess
# from finish times: each not running, not paused and not finished. Up to the
# cut (the last ordered agent running, or with none running the one finished
# last) a finish means done. Below it, a finish older than every finish of a
# done agent ordered above it (not running, paused or itself queued again) is an
# earlier task under a name queued again, so that name reads as still to run;
# with no such finish above, it reads as done. A brief's time tells nothing:
# `fleet brief --refresh` rewrites every brief.
next_slots_json() {
  local k a at t cut=-1 n=0 low=0 last_t=0 last_name="" fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} pz=${FLEET_PAUSED:-$FLEET_STATE/paused.tsv}
  local -A running=() paused=() pos=() done_at=()
  local -a order=()
  [[ ! -e $CAP_CONF || -r $CAP_CONF ]] && [[ ! -e $REGISTRY || -r $REGISTRY ]] || return 1
  [[ ! -e $fin || -r $fin ]] && [[ ! -e $pz || -r $pz ]] || return 1
  [[ -e $REGISTRY ]] && while IFS=$'\t' read -r _ a _; do [[ -n $a ]] && running[$a]=1; done <"$REGISTRY"
  [[ -e $pz ]] && while IFS=$'\t' read -r a _; do [[ -n $a ]] && paused[$a]=1; done <"$pz"
  while IFS=$'\t' read -r k a _; do
    [[ $k == order && -n $a && -z ${pos[$a]:-} ]] || continue
    pos[$a]=$n order+=("$a") n=$((n + 1))
  done < <(cap_conf)
  if [[ -e $fin ]]; then
    while IFS=$'\t' read -r _ a _ _ _ _ at _; do
      [[ -n $a && -n ${pos[$a]:-} ]] || continue
      t=$(date -d "$at" +%s 2>/dev/null) || continue
      (( t > ${done_at[$a]:-0} )) && done_at[$a]=$t
      (( t >= last_t )) && last_t=$t last_name=$a
    done <"$fin"
  fi
  for ((k = 0; k < n; k++)); do [[ -n ${running[${order[k]}]:-} ]] && cut=$k; done
  (( cut < 0 )) && [[ -n $last_name ]] && cut=${pos[$last_name]}
  for ((k = 0; k < n; k++)); do
    a=${order[k]}
    t=${done_at[$a]:-}
    # low: the oldest finish ordered above this name.
    if [[ -z ${running[$a]:-} && -z ${paused[$a]:-} ]] &&
      { [[ -z $t ]] || (( k > cut && low > 0 && t < low )); }; then
      printf '%s\n' "$a"
      continue # its finish was an earlier task: no evidence for the names below
    fi
    # A running or paused agent's finish was an earlier task too (a pause writes one).
    [[ -n $t && -z ${running[$a]:-} && -z ${paused[$a]:-} ]] && (( low == 0 || t < low )) && low=$t
  done | jq -Rsc 'split("\n") | map(select(. != ""))'
}

# paused.tsv's agents that cap.conf still orders: NAME and the note it was paused with.
paused_json() {
  local pz=${FLEET_PAUSED:-$FLEET_STATE/paused.tsv} k a note
  local -A ordered=()
  [[ -e $pz ]] || { echo '[]'; return 0; }
  [[ -r $pz ]] || return 1
  while IFS=$'\t' read -r k a _; do [[ $k == order ]] && ordered[$a]=1; done < <(cap_conf)
  local -A running=()
  [[ -r $REGISTRY ]] && while IFS=$'\t' read -r _ a _; do [[ -n $a ]] && running[$a]=1; done <"$REGISTRY"
  while IFS=$'\t' read -r a note _; do
    [[ -n $a && -n ${ordered[$a]:-} && -z ${running[$a]:-} ]] && jq -cn --arg n "$a" --arg w "$note" '{name: $n, note: ($w | .[0:200])}'
  done <"$pz" | jq -sc '.'
}

# Every "- " line of AJ's needs-you.md with the heading it sits under (# or ##),
# a done one (✅) left out.
asks_json() {
  local f=${FLEET_NEEDS_YOU:-$FLEET_BRIEFING/needs-you.md}
  [[ -r $f ]] || return 1
  awk '{ sub(/\r$/, "") }
    !cm && /^[[:space:]]*(```|~~~)/ { code = !code; next } code { next }
    { # HTML comments, on one line or several, found by position ("a -> b" inside one too)
      line = $0; out = ""
      while (1) {
        if (cm) { e = index(line, "-->"); if (!e) { line = ""; break }; line = substr(line, e + 3); cm = 0 }
        st = index(line, "<!--"); if (!st) { out = out line; break }
        out = out substr(line, 1, st - 1); line = substr(line, st + 4); cm = 1
      }
      $0 = out }
    /^#+ / { h = $0; sub(/^#+ +/, "", h); gsub(/\t/, " ", h); next }
    /^[[:space:]]*[-*] / { l = $0; sub(/^[[:space:]]*[-*] +/, "", l); gsub(/\t/, " ", l)
      if (l !~ /^(📋 )?✅/ && l ~ /[^[:space:]]/) print (h == "" ? "Top" : h) "\t" l }' "$f" |
    jq -Rsc 'split("\n") | map(select(. != "") | split("\t") | {section: .[0], text: (.[1:] | join(" ") | sub("\\s+$"; "") | .[0:300])})'
}

# Each account's room as fleet accounts reads it (FLEET_ACCOUNTS_JSON: a saved
# copy instead), unknown as null with a note saying what is known; the review
# cap is no capacity and is left out.
capacity_json() {
  { if [[ -n ${FLEET_ACCOUNTS_JSON:-} ]]; then cat -- "$FLEET_ACCOUNTS_JSON"; else bash "$here/accounts.sh" --json; fi; } 2>/dev/null | jq -c '[.[] | select(.source != "review") |
    if .source == "claude" and .logged_in == false then {label: (.label // .dir // "Claude"), five_hour_room: null, weekly_room: null,
      note: ((if .login_expired then "login expired" else "signed out" end) + (if .hint then ": \(.hint)" else "" end))}
    elif .source == "claude" then {label: (.label // .dir // "Claude"), five_hour_room, weekly_room, five_hour_resets_at, weekly_resets_at}
    elif .source == "reading" then {label: (.label // .account // "reading"), five_hour_room: .windows.five_hour?, weekly_room: .windows.seven_day?,
      five_hour_resets_at: .resets_at.five_hour, weekly_resets_at: .resets_at.seven_day,
      note: ([(.windows // {}) | to_entries[] | select(.key != "five_hour" and .key != "seven_day") | "\(.key) room \(.value)% (a reading)"] | join(", "))}
    elif .source == "copilot" then {label: "GitHub Copilot use (\(.user // "?"))", five_hour_room: null, weekly_room: null,
      note: ("\(.used // "?") \(.unit // "") used in \(.month // "this month")" + (if .room_pct != null then ", \(.room_pct)% room (\(.room_source // "?"))" else ", allowance unknown" end))}
    elif .source == "api" then {label: "API credit (\(.org // "?"))", five_hour_room: null, weekly_room: null,
      note: (if .answers.state == "ok" then "answers a request"
        elif .answers.state == "empty" then "empty" + (if .answers.resets_at then " until \(.answers.resets_at | todate | .[0:10])" else "" end)
        else "unknown: the Console Billing page shows it" end)}
    elif .source == "duet" then {label: "\(.name) credit", five_hour_room: null, weekly_room: null, note: .text}
    else {label: (.label // .source // "?"), five_hour_room: null, weekly_room: null} end
    | with_entries(select(.value != null and .value != "")) | .label //= "?" | .five_hour_room //= null | .weekly_room //= null]'
}

# The newest cron-prompts-*.json and whether --resume added it (its sha in .cron-prompts-added).
cron_prompts_json() {
  local newest="" f
  for f in "$FLEET_STATE"/cron-prompts-*.json; do
    [[ -f $f && ( -z $newest || $f -nt $newest ) ]] && newest=$f
  done
  [[ -n $newest ]] || { echo '{}'; return 0; }
  jq -cn --arg f "${newest##*/}" --argjson a "$([[ $(cat "$FLEET_STATE/.cron-prompts-added" 2>/dev/null) == "$(sha256sum <"$newest" | cut -c1-64)" ]] && echo true || echo false)" \
    '{file: $f, added: $a}'
}

# One section: GATHERER's output when it is one JSON value of KIND (array or
# object), else DEFAULT and the section is named in $UNREAD (its check time 0:
# the state still reads, and says that section was not read).
section() { # NAME KIND DEFAULT GATHERER...
  local out
  if out=$("${@:4}" 2>/dev/null) && jq -se --arg k "$2" 'length == 1 and (.[0] | type) == $k' <<<"$out" >/dev/null 2>&1; then
    jq -c . <<<"$out"
  else
    printf '%s\n' "$1" >>"$UNREAD"
    printf '%s\n' "$3"
  fi
}
session_crons_json() { local o; o=$(orch_crons_of "$1") || return 1; jq -sc '.' <<<"$o"; } # SID

write_state() { # NOTES
  local osid opane oface ocfg by_sid by_pane by_face sid workers schedule crons watcher next asks cap paused cprompts unread rc
  opane=$(orchestrator) osid=$(rec orchestrator.session) oface=$(rec orchestrator.face) ocfg=$(rec orchestrator.config)
  by_pane=${TMUX_PANE:-} by_sid="" by_face=""
  if [[ $by_pane =~ ^%[0-9]+$ ]] && sid=$(live_session "$by_pane" 2>/dev/null); then by_sid=$sid; fi
  [[ $by_sid == "$osid" ]] && by_face=$oface
  UNREAD=$(mktemp) || return 1
  workers=$(section workers array '[]' workers_json)
  schedule=$(section schedule array '[]' schedule_json)
  crons=$(section session_crons array '[]' session_crons_json "$osid")
  watcher=$(section watcher object '{"unit":"unknown","panes":[]}' watcher_json)
  next=$(section next_slots array '[]' next_slots_json)
  asks=$(section asks array '[]' asks_json)
  cap=$(section capacity array '[]' capacity_json)
  paused=$(section next_slots array '[]' paused_json)
  cprompts=$(cron_prompts_json 2>/dev/null) || cprompts='{}'
  jq -e 'type == "object"' <<<"$cprompts" >/dev/null 2>&1 || cprompts='{}'
  unread=$(jq -Rsc 'split("\n") | map(select(. != ""))' <"$UNREAD")
  rm -f -- "${UNREAD:?}"
  jq -n --argjson now "$NOW" --arg bs "$by_sid" --arg bp "$by_pane" --arg bf "$by_face" \
    --arg op "$opane" --arg os "$osid" --arg of "$oface" --arg oc "$ocfg" \
    --arg ofn "$(orch_face_name "$(orch_voice_of "$oface")")" \
    --argjson workers "$workers" --argjson schedule "$schedule" --argjson crons "$crons" \
    --argjson watcher "$watcher" --argjson next "$next" --argjson asks "$asks" --argjson cap "$cap" \
    --argjson unread "$unread" --argjson paused "$paused" --argjson cprompts "$cprompts" --arg notes "$1" '
    {v: 1, written_at: $now, written_by: {session: $bs, pane: $bp, face: $bf},
     orchestrator: {pane: $op, session: $os, face: $of, face_name: $ofn, config: $oc},
     workers: $workers, schedule: $schedule,
     session_crons: ($crons | map({fid, schedule: (.schedule | tostring), recurring: (.recurring != false), prompt: (.prompt | tostring)})),
     watcher: $watcher, next_slots: $next, paused: $paused, cron_prompts: $cprompts, asks: $asks, capacity: $cap,
     checked: (reduce ("workers", "watcher", "capacity", "schedule", "session_crons", "next_slots", "asks") as $s
       ({}; .[$s] = (if ($unread | index($s)) then 0 else $now end))),
     notes: $notes}' | "${PY[@]}" write "$HANDOFF"
  rc=$?
  [[ $unread == '[]' ]] || flog WARN "handoff: sections not read; written as unread" event=fleet.handoff.unread sections="$(jq -r 'join(" ")' <<<"$unread")"
  return "$rc"
}

# --- --resume ---

# One former orchestrator (PANE SID, from orchestrator.previous): its pane closes
# (fleet close %N) while it still runs that session, then its session crons
# join fleet schedule from the snapshot taken when the records left it. Prints
# what it did; fails while it must be tried again (its pane would not close).
resume_previous() { # PANE SID ME
  local pane=$1 psid=$2 me=$3 got snap
  [[ $pane == "$me" ]] && pane=""
  if [[ $pane =~ ^%[0-9]+$ ]] && fleet_panes | grep -qx -- "$pane"; then
    # After a tmux restart pane ids start over: a pane that no longer runs his
    # session is someone else's, never closed and never waited on.
    if [[ -n $psid ]] && [[ $(live_session "$pane" 2>/dev/null) != "$psid" ]]; then
      echo "ok: pane $pane no longer runs the last orchestrator's session ${psid:0:8}: left alone"
    # The view first: a client on the old pane is moved to this one before it closes.
    elif view_follow "$pane" "$me" "fleet handoff --resume" >/dev/null
      got=$(bash "$here/close.sh" "$pane" 2>&1 {TL}>&-); then
      echo "ok: closed the last orchestrator's pane $pane"
    else
      failed "the last orchestrator's pane $pane did not close: ${got##*$'\n'} (fleet close --why $pane)"
      [[ -n $psid ]] && { failed "its session crons wait until the pane closes (run fleet handoff --resume again then)"; return 1; }
      return 0
    fi
  else
    echo "ok: the last orchestrator's pane ${pane:-(none)} is closed"
  fi
  [[ -n $psid ]] || return 0
  snap=$FLEET_STATE/orchestrator.crons.prev-$psid
  if [[ -e $snap ]]; then
    # Whatever it holds: a record that does not read is moved aside and you are told.
    orch_crons_import "$psid" "$me" "$snap" {TL}>&-
    rm -f -- "$snap"
    echo "ok: the last session's crons, as his last stop left them, went to fleet schedule (fleet schedule list; a refusal or a record that did not read is sent to you)"
  elif orch_crons_of "$psid" | grep -q .; then
    orch_crons_import "$psid" "$me" {TL}>&-
    echo "ok: the last session's crons joined fleet schedule (fleet schedule list; a refusal is sent to you)"
  else
    echo "ok: no session crons left to add"
  fi
  return 0
}

# Steps 1 to 3 of --resume, under the tick lock. Sets RC.
resume_records() { # ME SID CARD
  local me=$1 sid=$2 card=$3 old_pane old_sid face cfg got pane psid keep="" prev_n=0
  local prev=$FLEET_STATE/orchestrator.previous # former orchestrators, "PANE<TAB>SID" a line, each until its pane closed and its crons added
  old_pane=$(orchestrator) old_sid=$(rec orchestrator.session)
  # 1. The records name this session (a move has written them already; a handover by hand has not).
  if [[ $old_pane != "$me" || $old_sid != "$sid" ]]; then
    # His crons as his last stop left them, before the records leave him: from
    # now on this session's stops write orchestrator.crons, with its own list.
    # A record that does not read is kept too: its import moves it aside and tells you.
    if [[ -n $old_sid && -e $FLEET_STATE/orchestrator.crons ]] &&
      { ! got=$(orch_crons_of "$old_sid") || [[ -n $got ]]; }; then
      cp -- "$FLEET_STATE/orchestrator.crons" "$FLEET_STATE/.crons-prev.$$" &&
        mv -f -- "$FLEET_STATE/.crons-prev.$$" "$FLEET_STATE/orchestrator.crons.prev-$old_sid"
    fi
    if [[ -n $old_pane$old_sid ]] && ! grep -qxF -- "$old_pane"$'\t'"$old_sid" "$prev" 2>/dev/null; then
      printf '%s\t%s\n' "$old_pane" "$old_sid" >>"$prev"
    fi
    orch_rec_here && got=$old_pane || got=""
    printf '%s\n' "$me" >"$FLEET_STATE/orchestrator.pane"
    [[ -z $got ]] || pane_moved "$got" "$me" # a message to the last one's number finds this one
    printf '%s\n' "$sid" >"$FLEET_STATE/orchestrator.session"
    face=$(orch_face_of "$(jq -r '.face // empty' "$card" 2>/dev/null)")
    [[ -n $face ]] && printf '%s\n' "$face" >"$FLEET_STATE/orchestrator.face"
    # The account his process runs on (CLAUDE_CONFIG_DIR), as a move and recover write it.
    cfg=$(heph_config 2>/dev/null) && [[ -n $cfg ]] && printf '%s\n' "$cfg" >"$FLEET_STATE/orchestrator.config"
    flog INFO "handoff: the records name the new orchestrator" event=fleet.handoff.records pane="$me" session="$sid" from_pane="$old_pane" from_session="$old_sid"
    echo "ok: records: orchestrator.pane $me, .session ${sid:0:8}${face:+, .face}"
  else
    echo "ok: records already name this session ($me, ${sid:0:8})"
  fi
  # 2, 3. Each former orchestrator: its pane closes, then its crons join fleet schedule.
  while IFS=$'\t' read -r pane psid; do
    [[ -n $pane$psid && $psid != "$sid" ]] || continue
    prev_n=$((prev_n + 1))
    resume_previous "$pane" "$psid" "$me" || { RC=1; keep+="$pane"$'\t'"$psid"$'\n'; }
  done < <(cat -- "$prev" 2>/dev/null)
  (( prev_n )) || echo "ok: no other orchestrator pane open, no session crons left to add"
  if [[ -n $keep ]]; then printf '%s' "$keep" >"$prev"; else rm -f -- "$prev"; fi
}

# The reports no orchestrator got (fleet inbox), each whole, its lines set in: the pane before this one
# may have refused them (#1317). Only named, so none can arrive twice. Sets UNREAD_N.
unread_reports() {
  local items said
  UNREAD_N=0
  if ! items=$(bash "$here/inbox.sh" --json 2>/dev/null) || ! said=$(jq -rs --arg queue "$FLEET_QUEUE_MD" '
      flatten | select(length > 0) | length,
      "unread: " + (if length == 1 then "1 report never reached an orchestrator. Read it" else "\(length) reports never reached an orchestrator. Read each" end)
        + ", then mark it read: fleet inbox ack NAME" + (if any(.[]; .name == "") then " (with no name: ack --all, which marks every one)" else "" end),
      (.[] | "  \(if .name != "" then .name else .pane end) (\(.pane), \(.iso), \(.result)):",
        (if .report == "" then "(no text was kept: see \($queue))" else .report end | split("\n")[] | "    " + .))' <<<"$items" 2>/dev/null); then
    RC=1; failed "the reports not delivered could not be read: fleet inbox says why"
    return 0
  fi
  [[ -n $said ]] || return 0
  UNREAD_N=${said%%$'\n'*}
  printf '%s\n' "${said#*$'\n'}"
}

resume() {
  local me sid card got newest mark ids UNREAD_N=0
  RC=0
  me=${TMUX_PANE:-}
  if [[ ! $me =~ ^%[0-9]+$ || ${TMUX:-} != *"/$FLEET_SOCK,"* ]]; then
    err "fleet handoff --resume runs in the new orchestrator's own pane on the fleet's tmux server"; return 2
  fi
  sid=$(live_session "$me") || { err "no live Claude Code session in $me"; return 1; }
  card=$KLEPSYDRA_DIR/fleet/$sid.json
  if [[ $(jq -r '.orchestrator // false' "$card" 2>/dev/null) != true ]]; then
    err "the session in $me is no orchestrator (its card says so): a worker never takes the orchestrator's records"; return 1
  fi
  # A move of the orchestrator holds fleet schedule's tick lock until its records
  # are written; the records, the close and the crons wait for it, so a
  # resume never acts on a half-done move.
  exec {TL}>>"$FLEET_STATE/.schedule-tick.lock"
  if ! flock -w "$LOCK_WAIT_S" "$TL"; then
    exec {TL}>&-
    failed "fleet schedule's tick lock stayed held ${LOCK_WAIT_S} s (a move of the orchestrator, a schedule send or a keepalive pass); run fleet handoff --resume again in a minute"
    return 1
  fi
  resume_records "$me" "$sid" "$card"
  exec {TL}>&-
  # 4. A cron-prompts file (the orchestrator's own list, before fleet schedule) not yet added.
  newest=""
  for got in "$FLEET_STATE"/cron-prompts-*.json; do
    [[ -f $got && ( -z $newest || $got -nt $newest ) ]] && newest=$got
  done
  if [[ -n $newest ]]; then
    mark=$FLEET_STATE/.cron-prompts-added ids=$FLEET_STATE/.cron-prompts-ids
    if [[ $(cat "$mark" 2>/dev/null) == "$(sha256sum <"$newest" | cut -c1-64)" ]]; then
      echo "ok: ${newest##*/} already added to fleet schedule"
    elif got=$("${PY[@]}" import-crons "$newest" "$ids" 2>&1); then
      sha256sum <"$newest" | cut -c1-64 >"$mark"
      echo "ok: ${newest##*/} added to fleet schedule:"; indent "$got"
    else
      RC=1; failed "${newest##*/} not all added (fleet handoff prints each refusal; add it by hand with fleet schedule add):"; indent "$got"
    fi
  fi
  # 5. The pane watcher unit runs: it reads panes.tsv and wakes whoever is on record.
  if ! "$SC" --user cat "$WATCH_UNIT" >/dev/null 2>&1; then
    RC=1; failed "no $WATCH_UNIT unit: run fleet install, then fleet handoff --resume again"
  elif "$SC" --user is-active --quiet "$WATCH_UNIT" 2>/dev/null; then
    echo "ok: the pane watcher unit runs"
  elif "$SC" --user enable --now "$WATCH_UNIT" >/dev/null 2>&1 && "$SC" --user is-active --quiet "$WATCH_UNIT" 2>/dev/null; then
    flog INFO "handoff: pane watcher unit started" event=fleet.handoff.watcher unit="$WATCH_UNIT"
    echo "ok: started the pane watcher unit"
  else
    RC=1; failed "the pane watcher unit did not start: systemctl --user status $WATCH_UNIT"
  fi
  # 6. What the last orchestrator was not told.
  unread_reports
  # 7. The state, written from what is live now.
  if write_state ""; then echo "ok: wrote $HANDOFF"; else RC=1; failed "the handoff state was refused (above)" file="$HANDOFF"; fi
  flog "$( ((RC)) && echo WARN || echo INFO)" "handoff: resume ran" event=fleet.handoff.resume pane="$me" session="$sid" unread="$UNREAD_N" rc="$RC"
  return "$RC"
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
    ! stop_refuses "no handoff taken" || exit 1
    resume ;;
  --check)
    (( $# <= 2 )) || { err "$USAGE"; exit 2; }
    "${PY[@]}" check "${2:-$HANDOFF}" && echo "valid: ${2:-$HANDOFF}" ;;
  --show)
    (( $# == 1 )) || { err "$USAGE"; exit 2; }
    FLEET_NOW=$NOW "${PY[@]}" show "$HANDOFF" ;;
  -h | --help) printf '%s\n' "$USAGE" ;;
  -*) fleet_unknown_opt "$1" "$USAGE" ;;
  *) err "$USAGE"; exit 2 ;;
esac
