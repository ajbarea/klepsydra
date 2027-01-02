#!/usr/bin/env bash
# resume-at-reset.sh [--once]: every POLL_S seconds, look after the fleet's
# panes. A pane stopped on a usage limit is resumed after its reset (+2 min):
# the account's resets_at for the hook's StopFailure record, else the time its
# own message names; or at once when AJ has since switched to an account
# with room; a registered pane (panes.tsv) idle past FRESH_AFTER_S is replaced
# by a fresh session from its brief instead, since its prompt cache expired.
# Each pane's account is its config folder's login (panes.tsv column 6, else
# the default folder); with a second folder logged in, a registered pane that
# hits a limit with over MOVE_MIN_S to wait moves at once: a fresh session from
# its brief on the other account, when that one has room, carrying what AJ typed.
# Whatever AJ typed at a limited pane is delivered, never typed over: still in
# the prompt, it is sent as it is; gone from the prompt without being sent (a
# /login redraws every session), it is typed again. Once per account, every
# registered pane and the orchestrator's get /remote-control while idle at an
# empty prompt. The orchestrator is looked after like a registered pane at a
# limit (resumed at its reset, or moved to the account with room as a fresh orchestrator
# from his state file: heph_move), and is otherwise never typed into, nor replaced
# after a long idle. Each role prefers an account: workers the first
# folder in FLEET_ACCOUNTS, the orchestrator the first in FLEET_HEPH_ACCOUNTS; a pane on
# another moves back once its preferred one has FLEET_BACK_ROOM_PCT room, at a
# finished turn and an empty prompt; a worker whose turn ends with background
# work still running is asked, once its preferred account has had room for
# BACK_ASK_AFTER_S, to save, stop that work and answer READY-TO-MOVE,
# and moves on that answer; a worker whose account has used
# FLEET_PREMOVE_PCT of a window moves to one with room at its next finished
# turn, before the limit stops it mid-turn. Each move runs in the
# background, one per pane, so a slow launch never holds the others; the pass
# after it ends applies its result. A failed move at a limit or before it is
# tried again at the next pass once, then every 15 min; a move back waits
# 15 min; a failed fresh start is resumed in place. A CI red the CI watch routed to an agent
# (inbox/NAME/*.txt) is typed into its pane at an idle, empty prompt, oldest
# first. --once runs one pass (and waits for the moves it started). Each
# decision is one line in the fleet log; each pass writes what it saw (panes,
# limited panes) to resume.beat for `fleet doctor`, and logs it when it changes.
# Each pass also closes Playwright MCP browsers left without their server.
set -u
FLEET_TARGET=fleet::resume
# The script's own folder, from its own path: a test that sources it for its
# functions gets them, and the guard before load_state keeps the loop off.
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"
LAUNCH=${LAUNCH:-$here/launch.sh}
DOCTOR=${DOCTOR:-$here/doctor.sh}
# Every numeric setting goes through num_env: a value it refuses stops the
# service with the reason, rather than run on a number nobody meant.
FRESH_AFTER_S=$(num_env FRESH_AFTER_S 3300 0 999999999) || exit 2 # Claude Code's prompt cache lives an hour
POLL_S=$(num_env POLL_S 60 1 3600) || exit 2
MOVE_MIN_S=$(num_env MOVE_MIN_S 900 0 999999999) || exit 2 # a nearer reset is waited for: a fresh start costs more than the wait
FLEET_PREMOVE_PCT=$(num_env FLEET_PREMOVE_PCT 95 1 100) || exit 2 # a window used this far moves a worker at its next finished turn
FLEET_CONTEXT_BUDGET=$(num_env FLEET_CONTEXT_BUDGET 300000 10000 10000000) || exit 2
# lib.sh's shared room settings, which this service computes with.
FLEET_ROOM_PCT=$(num_env FLEET_ROOM_PCT 90 1 100) || exit 2
FLEET_BACK_ROOM_PCT=$(num_env FLEET_BACK_ROOM_PCT 50 0 100) || exit 2
FLEET_WEEK_RESERVE_PCT=$(FLEET_WEEK_RESERVE_PCT=$FLEET_WEEK_RESERVE_RAW num_env FLEET_WEEK_RESERVE_PCT 5 0 99) || exit 2
START_WAIT_S=$(num_env FLEET_START_WAIT 30 1 600) || exit 2 # a launch's wait for its brief's turn (lib.sh's deliver_now keeps its own)
DOCTOR_AFTER_S=$(num_env DOCTOR_AFTER_S 300 0 86400) || exit 2
FLEET_BROWSER_GRACE_S=$(num_env FLEET_BROWSER_GRACE_S 10 0 3600) || exit 2
# The orchestrator's rotation: his context budget, the worker budget's
# unless set (orch_cost.py measured the break-even of a rotation at 30% of a 1M
# window, 300k); how long a rotation nobody asked him for waits after his last
# exchange; and the record of one marked due (the hook, `fleet rotate --now`,
# or this service once one falls due), which holds the fleet's own senders.
FLEET_ORCH_CONTEXT_BUDGET=$(num_env FLEET_ORCH_CONTEXT_BUDGET "$FLEET_CONTEXT_BUDGET" 10000 10000000) || exit 2
ROTATE_QUIET_S=$(num_env FLEET_ROTATE_QUIET_S 300 60 3600) || exit 2
# How long an ask stands before twice the budget moves him without the answer
# (under the hour, when he is asked again).
ROTATE_GRACE_S=$(num_env FLEET_ROTATE_GRACE_S 1800 60 3540) || exit 2
ROTATE_F=$FLEET_STATE/orchestrator.rotate
MSG='The usage limit has reset. Continue from where you stopped: re-run a subagent that failed on the limit only if you still need its result (each re-run starts cold and costs a full context), then carry on with your queue. Re-read PR comments before any merge.'

declare -A last due seen_on rc_on note move_failed move_tries fresh_failed asked job_kind job_ctx checkpointed screen_seen pane_session pane_claude
declare -A job=() # set, so ${#job[@]} reads 0 under set -u
declare -A job_name=() cap_heard=()
TP_SID="" TP_PATH=""
# What the service knows per pane survives its own restart (a cut-over, a
# reboot's unit start), for as long as the same tmux server holds the panes.
STATE_FILE=$FLEET_STATE/resume-state
US=$'\x1f' # the field separator: a tab is IFS whitespace, so empty fields would collapse

load_state() {
  local server p d s r l n m k f a c
  [[ -r $STATE_FILE ]] || return 0
  server=$(t display-message -p '#{pid}' 2>/dev/null)
  [[ -n $server && $(head -1 "$STATE_FILE") == "#server $server" ]] || return 0
  while IFS=$US read -r p d s r l n m k f a _ c; do
    [[ $p == %* ]] || continue
    [[ -n $d ]] && due[$p]=$d
    [[ -n $s ]] && seen_on[$p]=$s
    [[ -n $r ]] && rc_on[$p]=$r
    [[ -n $l ]] && last[$p]=$l
    [[ -n $n ]] && note[$p]=$(base64 -d <<<"$n")
    [[ -n $m ]] && move_failed[$p]=$m
    [[ -n $k ]] && move_tries[$p]=$k
    [[ -n $f ]] && fresh_failed[$p]=$f
    [[ -n $a ]] && asked[$p]=$a
    [[ -n $c ]] && checkpointed[$p]=$c
  done <"$STATE_FILE"
}

save_state() {
  local p tmp server f
  local -a panes=()
  local -A alive=()
  server=$(t display-message -p '#{pid}' 2>/dev/null) || return 0
  tmp=$(mktemp "$STATE_FILE.XXXXXX") || return 0
  mapfile -t panes < <(fleet_panes)
  {
    printf '#server %s\n' "$server"
    for p in "${panes[@]}"; do
      alive[$p]=1
      printf '%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\x1f%s\n' "$p" "${due[$p]:-}" "${seen_on[$p]:-}" "${rc_on[$p]:-}" "${last[$p]:-}" \
        "$(printf '%s' "${note[$p]:-}" | base64 -w0)" "${move_failed[$p]:-}" "${move_tries[$p]:-}" "${fresh_failed[$p]:-}" "${asked[$p]:-}" "" "${checkpointed[$p]:-}" # "": a field no longer used
    done
  } >"$tmp"
  mv -f -- "$tmp" "$STATE_FILE"
  # A closed pane's last screen goes with it; an empty pane list (tmux did
  # not answer) prunes nothing.
  (( ${#panes[@]} )) || return 0
  for f in "$FLEET_STATE/screens/"_*; do
    [[ -f $f && ! -L $f ]] || continue
    p=${f##*/}
    [[ -n ${alive[%${p#_}]:-} ]] || rm -f -- "$f"
  done
}

clock() { printf '%s' "${FLEET_NOW:-$(date +%s)}"; }

# The account of klepsydra's newest usage reading: a /login moves every session.
active_account() {
  local f
  f=$(newest_reading)
  [[ -n $f ]] && jq -r '.label // empty' "$f" 2>/dev/null
}

# The pane's account's newest reading (the newest of any account when the
# pane's folder has no known login) shows a window at 100% that has not reset
# yet: switching to it brings no usage back.
exhausted() {
  local f
  if [[ -n $PANE_ID ]]; then f=$(reading_of "$PANE_ID"); else f=$(newest_reading); fi
  [[ -n $f ]] || return 1
  jq -e --argjson now "$NOW" '[.windows.five_hour, .windows.seven_day][]
    | select(. != null and (.used_percentage // 0) >= 100 and (.resets_at // 0) > $now)' "$f" >/dev/null 2>&1
}

# Press Enter on PANE's input, which holds TEXT, and say whether it left the
# box: yes (a turn, the limit again, or an emptied box), login-expired (an
# expired login answered it, as deliver reads one: sent_login, which marks the
# pane's folder) or no. Not `started`: the old limit banner above the box reads
# as started before the Enter lands.
submit() { # PANE TEXT
  sent_mark "$1"
  t send-keys -t "$1" Enter
  wait_for "$1" "$START_WAIT_S" sent_or_started || { echo no; return; }
  squash "$2"
  if sent_login "$1" "$(screen "$1")" "$SQUASHED" "$SENT_TP" "$SENT_FROM"; then echo login-expired; else echo yes; fi
}
# Type the continue message into PANE's empty box and submit it. Run it under
# pane_locked, as every typer is.
resume_typed() { # PANE
  type_exactly "$1" "$MSG" || { echo "no: AJ typed meanwhile"; return; }
  submit "$1" "$MSG"
}

# ARMED: the time SCREEN's last "Continuing automatically at TIME" below the
# input box names, trailing spaces cut; empty when none. Matches as grep -o
# would: each match runs to the next "·".
armed_at() { # SCREEN
  local l rest m="" below=() re='Continuing automatically at ([^·]*)'
  screen_parse "$1"
  mapfile -t below <<<"$BELOW"
  for l in "${below[@]}"; do
    rest=$l
    while [[ $rest =~ $re ]]; do m=${BASH_REMATCH[1]} rest=${rest#*"${BASH_REMATCH[0]}"}; done
  done
  ARMED=${m%"${m##*[! ]}"}
}

# When the agent in PANE (screen PLAIN) stopped: the last moment, at most 15
# min past the clock now (a turn can end while a pass runs), whose local time
# reads the "done 4:21 PM" its last turn printed, at the end of that minute.
# The moments tried are that time yesterday, today and tomorrow, each also 30,
# 60 and 120 min either side, so whichever of a repeated hour's (or two hours')
# two times date returns, the right one is found. Else the window's last activity, which
# status line redraws keep fresh, so it under-counts. Always a number: when
# unsure, NOW.
stopped_at() { # PANE PLAIN
  local at day now d c k got best="" stopped
  at=$(grep -o 'done [0-9]\{1,2\}:[0-9][0-9] [AP]M' <<<"$2" | tail -1 | cut -c6-)
  at=${at#0}
  now=$(clock)
  if [[ -n $at ]] && printf -v day '%(%F)T' "$now"; then
    for d in -1 0 1; do
      # Noon is never skipped or repeated, so the day before and after are sure.
      c=$(date -d "$(date -d "$day 12:00 PM $d day" +%F) $at" +%s 2>/dev/null) || continue
      for k in -7200 -3600 -1800 0 1800 3600 7200; do
        (( c + k <= now + 900 && c + k > ${best:-0} )) || continue
        LC_ALL=C printf -v got '%(%-I:%M %p)T' "$((c + k))"
        [[ $got == "$at" ]] && best=$((c + k))
      done
    done
  fi
  if [[ -n $best ]]; then
    stopped=$((best + 59))
  else
    stopped=$(t display-message -p -t "$1" '#{window_activity}' 2>/dev/null)
  fi
  [[ $stopped =~ ^[0-9]+$ ]] || stopped=$NOW
  printf '%s' "$stopped"
}

# Whether the transcript above the box already shows LINE as sent ("❯ LINE"),
# compared without whitespace, since a long line wraps there.
sent_already() { # SCREEN LINE
  local above want
  split_screen "$1"
  above=$(tr -d '[:space:]' <<<"$ABOVE") want=$(tr -d '[:space:]' <<<"❯$2")
  [[ $above == *"$want"* ]]
}

forget() { unset "due[$1]" "seen_on[$1]" "note[$1]"; cap_unpark "$1"; }

# Since when account ID has had room to move back to (back_room), kept across
# passes and restarts in back-room-since; an account without room is dropped.
BACK_ASK_AFTER_S=$(num_env BACK_ASK_AFTER_S 300 0 86400) || exit 2
BACK_SINCE=$FLEET_STATE/back-room-since
room_since() { # ID
  local at
  if ! back_room "$1" "$NOW"; then
    grep -q "^$1 " "$BACK_SINCE" 2>/dev/null && { grep -v "^$1 " "$BACK_SINCE" >"$BACK_SINCE.tmp"; mv -f -- "$BACK_SINCE.tmp" "$BACK_SINCE"; }
    return 1
  fi
  at=$(awk -v id="$1" '$1 == id { print $2; exit }' "$BACK_SINCE" 2>/dev/null)
  [[ -n $at ]] || { at=$NOW; printf '%s %s\n' "$1" "$at" >>"$BACK_SINCE"; }
  printf '%s' "$at"
}

# Ask the worker in PANE, on account ID FROM, to get ready to move back to its
# preferred account TO (an id): save, stop background work, answer READY-TO-MOVE.
# Urgent while FROM is the account the orchestrator runs on and has under 30% of its
# five-hour window left: the card shows the line, so the wall shows it too.
ask_back() { # PANE FROM TO
  local p=$1 f five seven urgent=0 hcur text got
  hcur=${ACCT_ID[$(heph_config)]:-}
  if [[ -n $2 && $2 == "$hcur" ]]; then
    read -r five seven <<<"$(headroom "$2" "$NOW")"
    (( five < 30 )) && urgent=1
  fi
  text="Your preferred account, $(account_label "$3"), has room again, and the fleet moves you back to it as a fresh session from your brief. Save your resume state (IMPL.md, commit, push), stop your background shells and monitors, then end your turn with a reply whose first line is READY-TO-MOVE alone. If something must keep running, say why instead; you are asked again in an hour."
  (( urgent )) && text="Urgent: the orchestrator's account has under 30% room left. $text"
  f=$FLEET_STATE/ask-back-${p#%}.txt
  got=not-pasted
  printf '%s' "$text" >"$f" && got=$(inbox_deliver "$p" "$f")
  rm -f -- "${f:?}"
  [[ $got == not-pasted ]] || flog_change_end "ask-back-${p#%}"
  case $got in
    not-pasted) flog_change "ask-back-${p#%}" "$got $(pane_who "$p")" WARN "move-back request not delivered: the prompt was not idle and empty, or another send held the pane; trying again next pass" event=fleet.move_back.ask_not_delivered pane="$p" to="$(account_label "$3")" ;;
    mixed | held)
      asked[$p]=$NOW
      flog WARN "move-back request left in the prompt unsent; asked again in an hour" event=fleet.move_back.ask_not_delivered pane="$p" to="$(account_label "$3")" delivery="$got"
      ;;
    *)
      asked[$p]=$NOW
      flog INFO "asked to save, stop background work and move back to the preferred account" event=fleet.move_back.asked pane="$p" from="$(account_label "$2")" to="$(account_label "$3")" urgent="$urgent" delivery="$got"
      ;;
  esac
}

# Tell the worker in PANE, which stopped for a move back to folder TO that
# failed with RC, to carry on where it is; it is asked again when TO has room.
carry_on() { # PANE TO RC (3, 5, room: TO lost its room before the move, slot: its worker slots filled)
  local p=$1 f got why
  case $3 in
    5) why="its brief met the usage limit there" ;;
    room) why="it has no room any more" ;;
    slot) why="the worker cap holds it (no free slot there, or who runs is unknown)" ;;
    *) why="the new session did not start" ;;
  esac
  f=$FLEET_STATE/carry-on-${p#%}.txt got=not-pasted
  printf 'The move back to %s did not happen: %s. Carry on here, on this account, from your resume state; you are asked again when it has room.' \
    "$(account_label "${ACCT_ID[$2]:-$2}")" "$why" >"$f" && got=$(inbox_deliver "$p" "$f")
  rm -f -- "${f:?}"
  # Asked again in an hour, as the ask itself says, not at the next 15-min try.
  asked[$p]=$NOW
  if [[ $got == sent ]]; then
    flog INFO "told the worker to carry on: the move back did not happen" event=fleet.move_back.carry_on_sent pane="$p" to="$2" why="$3" delivery="$got"
  else
    flog WARN "the carry-on note did not reach the worker: the move back did not happen" event=fleet.move_back.carry_on_not_sent pane="$p" to="$2" why="$3" delivery="$got"
  fi
}

# Replace the orchestrator in PANE with a fresh orchestrator on config folder TO, from
# a note naming his state file and AJ's messages since (heph_note); WHY ends "the
# orchestrator ..."; NOTE, what AJ typed at the old pane and never sent,
# goes with it. The old pane goes only once the new one's turn has started and
# the old one is as it was (screen and session state), and the records follow
# only once it has gone; gives up, typing nothing, if AJ typed anything else.
# Prints the new pane; fails as fresh does (1 AJ has it, 2 not the orchestrator, 3 no
# start or the old one stayed, 4 changed, 5 the note met a limit on TO).
# The note a new orchestrator from heph_move starts from: heph_note, his face,
# the pane watcher to start on every live agent, the fleet's schedule, what AJ
# typed and never sent (NOTE), and the line he prints once settled. Sets
# watchers, live_panes and note_voice (the face's voice, which the launch pins)
# in the caller.
heph_move_note() { # PANE TO WHY NOTE OSID
  local p=$1 to=$2 why=$3 carried=$4 osid=$5 p2 sched crons text face=""
  watchers=$(watcher_count "$p")
  # The panes the old watchers watched, joined with every registered agent and
  # every open session (agy and Copilot are never registered), live and not
  # finished: a watcher's list can miss one (a Copilot pane).
  live_panes=$({
    watched_panes "$p" 2>/dev/null
    awk -F'\t' '$1 ~ /^%[0-9]+$/ { print $1 }' "$REGISTRY" 2>/dev/null
    fleet_sessions_tsv 2>/dev/null | awk -F'\t' '$2 ~ /^%[0-9]+$/ && $4 == 0 { print $2 }'
  } | sort -u)
  live_panes=$(grep -xF -f <(fleet_panes) <<<"$live_panes" | grep -vxF -- "$p" | while read -r p2; do finished_here "$p2" || printf '%s ' "$p2"; done)
  # The face launch.sh gives him (the hook's allocate_face, succeeding this pane's session).
  note_voice=$(bash "$FLEET_HOOK_DIR/klepsydra-fleet.sh" face "$(cat /proc/sys/kernel/random/uuid)" "$(live_session "$p")" </dev/null 2>/dev/null)
  if [[ -n $(orch_face_of "$note_voice") ]]; then face=$(orch_face_name "$note_voice"); else note_voice=""; fi
  sched=$(python3 -I "$here/schedule.py" list 2>/dev/null)
  crons=$(orch_crons_of "$(live_session "$p")" | jq -r '"\(.fid)\t\(.schedule)\t\(if .recurring then "recurring" else "once" end)\t\(.prompt | tostring | gsub("\\s+"; " ") | .[0:90])\(if .cut then "\t(Claude Code cut its prompt at 1000 characters: fleet schedule add \(.fid) again with the whole prompt)" else "" end)"' 2>/dev/null)
  text=$(
    heph_note "$why" "$osid" "the resume service started you on $to and the agents run on meanwhile."
    printf '\n%sThe fleet writes orchestrator.pane, .session, .face and .config for you once you have started, and closes the last pane itself.\n' "${face:+"You wear $face's face. "}"
    printf '\nYour first step: fleet handoff --resume (klepsydra#582). It checks the records, closes the last pane, adds the last session'"'"'s crons to fleet schedule, starts the pane watcher unit, names each report the last one did not get and writes handoff.json; it is safe to run again.\n'
    if "${FLEET_SYSTEMCTL:-systemctl}" --user is-active --quiet fleet-watch.service 2>/dev/null; then
      printf '\nThe fleet-watch unit watches every agent pane and wakes you by fleet send (klepsydra#558): no pane watcher to start, and none to re-arm after a wake.\n'
    elif [[ -n ${live_panes// /} ]]; then
      if (( watchers > 0 )); then
        printf '\nThe last orchestrator'"'"'s pane watcher stopped with its session. Start it again in the background now: bash %s/watch-panes.sh %s\n' "$FLEET_STATE" "${live_panes% }"
      else
        printf '\nStart a pane watcher on the live agents in the background now: bash %s/watch-panes.sh %s\n' "$FLEET_STATE" "${live_panes% }"
      fi
    fi
    printf '\nYour recurring checks and one-shots run from fleet schedule, not from this session: nothing to recreate, and CronCreate is refused here (fleet schedule add/list/rm).\n%s\n' "${sched:-no scheduled jobs}"
    [[ -n $crons ]] && printf '\nThe last face still held these session crons; they join fleet schedule under these ids as its pane closes (one fleet schedule cannot read is sent to you then, to add by hand):\n%s\n' "$crons"
    [[ -n $carried ]] && printf '\nAJ typed this to the last orchestrator and it was never sent; act on it:\n%s\n' "$carried"
    printf '\nWhen you are settled, print one line: "ORCHESTRATOR READY".\n'
  )
  printf '%s\n' "$text"
}

heph_move() { # PANE TO WHY [NOTE] [STAMP]
  # The fleet's own senders (fleet schedule, keepalive) decide under the tick
  # lock, held here for the whole move: a send already under way finishes first,
  # none starts meanwhile, and the next one reads the new orchestrator's records.
  # A tick holds it 340 s at the most (its pane lookup 60, rotation_hold 30, the
  # send 180 and 10 to reap one that timed out, two log lines 30 each). Not had in 360 s, nothing moves: a later
  # pass decides again.
  local rc tl stamp
  # STAMP, else the stamp now, before the wait: read after it, the stamp
  # would take in a prompt that reached him meanwhile.
  if (( $# >= 5 )); then stamp=$5; else stamp=$(prompt_stamp "$1"); fi
  exec {tl}>>"$FLEET_STATE/.schedule-tick.lock"
  if ! flock -w 360 "$tl"; then
    flog WARN "orchestrator move: a send held the tick lock for 360 s; a later pass decides again" event=fleet.orchestrator.move.put_off pane="$1"
    rc=1
  # Decided again under the locks (heph_move_held), against the stamp taken when the
  # move was decided (killable: idle, the box empty or holding NOTE, no prompt since):
  # a send that finished while it waited changed his pane, and the move then waits
  # for a later pass, nothing launched.
  # His pane's own lock comes after it (pane_hold): `fleet send` shares that one, so
  # a worker's report waits for the move and then finds who leads. A tick's own send
  # never meets it: this move cannot have it before the tick is over.
  else
    pane_hold "$1" heph_move_held "$1" "$2" "$3" "${4:-}" "$stamp" {tl}>&-
    rc=$?
    if (( rc == 75 )); then
      flog INFO "orchestrator move: a message was on its way into his pane; a later pass decides again" event=fleet.orchestrator.move.put_off pane="$1"
      rc=1
    fi
  fi
  exec {tl}>&-
  return "$rc"
}
heph_move_held() { # PANE TO WHY NOTE STAMP: heph_move, under both locks
  if ! killable "$1" "$4" "$5"; then
    flog INFO "orchestrator move: his pane changed while it waited for its locks; a later pass decides again" event=fleet.orchestrator.move.put_off pane="$1"
    return 1
  fi
  heph_move_body "$@"
}
# End a successor whose move did not happen; its number means the old pane from now on.
heph_drop() { # NEW OLD
  pane_moved "$1" "$2"
  drop "$1"
}
heph_move_body() { # PANE TO WHY [NOTE] [STAMP]
  local p=$1 to=$2 why=$3 carried=${4:-} box osid txt out new nsid got now_s stamp face="" worn old_sid
  box=$(input_text "$(screen "$p")")
  if ! [[ -z $box || ( -n $carried && $box == "$carried" ) ]]; then
    flog INFO "orchestrator move: his box holds text other than the carried note; a later pass decides again" event=fleet.orchestrator.move.put_off pane="$p" box_chars="${#box}"
    return 1
  fi
  exec 7>>"$FLEET_STATE/.fresh.lock"
  flock -s 7
  # Only the orchestrator himself: a tmux restart reuses pane ids, so a registered agent or
  # a session other than the one on record in his pane is never replaced.
  osid=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
  if registered "$p" || { [[ -n $osid ]] && [[ $(live_session "$p") != "$osid" ]]; }; then
    flog WARN "orchestrator not moved: the pane does not run the recorded orchestrator session" event=fleet.orchestrator.move.refused pane="$p" session="${osid:-none}"
    return 2
  fi
  if (( $# >= 5 )); then stamp=$5; else stamp=$(prompt_stamp "$p"); fi
  old_sid=$(live_session "$p")
  txt="$FLEET_STATE/orchestrator-move-$(date +%Y%m%d-%H%M).md"
  local watchers live_panes note_voice=""
  heph_move_note "$p" "$to" "$why" "$carried" "$osid" >"$txt" || {
    flog ERROR "orchestrator not moved: his note could not be written whole" event=fleet.orchestrator.move.failed pane="$p" to="$to" note="$txt"
    return 3
  }
  # The state the new face's SessionStart hook gives it, written live now.
  timeout 60 bash "$here/handoff.sh" --note "The last orchestrator $why." >/dev/null 2>&1 ||
    flog WARN "orchestrator move: the handoff state was not written; the new face rebuilds it with fleet handoff --resume" event=fleet.orchestrator.move.state_not_written pane="$p"
  face=$(orch_face_of "$note_voice")
  flog INFO "orchestrator move note written" event=fleet.orchestrator.move.note_written pane="$p" to="$to" watchers="$watchers" watch_panes="${live_panes% }" panes_from="watched+registered" face="${face:-unknown}" carried_chars="${#carried}"
  mkdir -p -- "$FLEET_STATE/log"
  # The new session succeeds the one live in this pane: it takes that one's
  # face, never the warm backup's.
  # The voice the note named is pinned, so the face his card wears is the note's.
  # FLEET_VIEW_FOLLOW=0: retire_into moves the view below, once the old pane is checked.
  out=$(FLEET_SETTINGS='' FLEET_ACCOUNT=$to FLEET_SUCCEEDS=$(live_session "$p") FLEET_VIEW_FOLLOW=0 FLEET_VOICE=$note_voice bash "$LAUNCH" "$FLEET_ORCH_NAME" "$txt" 2>>"$FLEET_STATE/log/launch.err" | head -1)
  new=$(grep -o 'pane=%[0-9]*' <<<"$out" | cut -d= -f2) got=$(grep -o 'brief=[A-Za-z-]*' <<<"$out" | cut -d= -f2)
  nsid=$(grep -o 'session=[0-9a-f-]*' <<<"$out" | cut -d= -f2)
  [[ -n $new && -n ${MOVE_NEW:-} ]] && printf '%s\n' "$new" >"$MOVE_NEW"
  # No pane (an expired login among the reasons: launch.sh closed its pane and
  # marked the folder, so the next pick skips it).
  if [[ -z $new ]]; then
    flog ERROR "orchestrator not moved: the new session did not start" event=fleet.orchestrator.move.failed pane="$p" to="$to" brief="${got:-none}"
    return 3
  fi
  if [[ $got != started ]]; then
    flog ERROR "orchestrator not moved: its note did not start a turn; the new pane goes" event=fleet.orchestrator.move.failed pane="$p" new_pane="$new" to="$to" brief="$got"
    heph_drop "$new" "$p"
    [[ $got == blocked-by-limit ]] && return 5
    return 3
  fi
  # A phone message answered while the successor launched leaves the screen as
  # it was but is a new prompt in his session: the old orchestrator stays.
  now_s=$(screen "$p")
  if busy "$now_s" || ! has_input_box "$now_s" || [[ $(input_text "$now_s") != "$box" || $(prompt_stamp "$p") != "$stamp" ]]; then
    flog ERROR "the orchestrator's pane changed while its successor launched; the old one stays and the new one goes" event=fleet.orchestrator.move.failed pane="$p" new_pane="$new"
    heph_drop "$new" "$p"
    return 4
  fi
  if [[ -n $box ]]; then
    t send-keys -t "$p" C-c
    wait_for "$p" 5 idle_empty || true
  fi
  # Two orchestrators never run: the old one goes first, or the new one does. He
  # takes the old pane's place in view when AJ was looking at it.
  # Ended by the fleet: /exit, else killed when idle at its box with no prompt since the stamp.
  if ! retire_into "$p" "$new" kill "$carried" "$stamp"; then
    flog ERROR "the old orchestrator pane would not exit; it stays and its successor goes" event=fleet.orchestrator.move.failed pane="$p" new_pane="$new"
    heph_drop "$new" "$p"
    return 3
  fi
  # Before the records name the new session: its first stop would write its own list.
  orch_crons_import "$old_sid" "$new"
  printf '%s\n' "$new" >"$FLEET_STATE/orchestrator.pane"
  pane_moved "$p" "$new"
  [[ -n $nsid ]] && printf '%s\n' "$nsid" >"$FLEET_STATE/orchestrator.session"
  printf '%s\n' "$to" >"$FLEET_STATE/orchestrator.config"
  # The face his card wears (the hook's choice at his start), else the one foreseen.
  worn=$(orch_face_of "$(jq -r '.face // empty' "$KLEPSYDRA_DIR/fleet/$nsid.json" 2>/dev/null)")
  face=${worn:-$face}
  [[ -n $face ]] && printf '%s\n' "$face" >"$FLEET_STATE/orchestrator.face"
  printf '%s' "$new"
}

# Moves back to an account that answered one with a limit its gauge did not
# show wait for its next reading, or BACK_HOLD_S at most: the limit then costs
# one session, not one per pane.
BACK_HOLD=$FLEET_STATE/back-hold
BACK_HOLD_S=$(num_env BACK_HOLD_S 1800 0 999999999) || exit 2
back_hold() { # ID
  [[ -n $1 ]] || return 0
  { grep -v "^$1 " "$BACK_HOLD" 2>/dev/null; printf '%s %s %s\n' "$1" "$(reading_mtime "$1")" "$NOW"; } >"$BACK_HOLD.tmp" &&
    mv -f -- "$BACK_HOLD.tmp" "$BACK_HOLD"
  flog WARN "moves back to the account held until its next usage reading" event=fleet.move_back.held account="$(account_label "$1")" max_s="$BACK_HOLD_S"
}
back_held() { # ID
  local held at
  [[ -n $1 ]] || return 1
  read -r held at < <(awk -v id="$1" '$1 == id { print $2, $3 }' "$BACK_HOLD" 2>/dev/null)
  [[ -n $held && -n $at ]] && (( NOW - at < BACK_HOLD_S )) && awk -v m="$(reading_mtime "$1")" -v h="$held" 'BEGIN { exit !(m <= h) }'
}

# A move's brief met a limit on account ID: moves there wait for its next
# reading (back_hold), and new launches see it full too (the limit's
# reset is not known here, so its window is the five-hour one for 30 min).
blocked() { # ID
  [[ -n $1 ]] || return 0
  back_hold "$1"
  mark_limited "$1" "$((NOW + 1800))" five
}

# Record a move PANE -> NEW (or a failed try, with no NEW) for the hold-downs.
moved() { # PANE [NEW]
  if [[ -n ${2:-} ]]; then
    last[$2]=$NOW last[$1]=$NOW
    unset "move_tries[$1]" "fresh_failed[$1]" "asked[$1]" "checkpointed[$1]"
    forget "$1"
  else
    # A failure an hour after the last starts the count again (a new limit,
    # not the same one still failing): the next pass may then try once more.
    if (( NOW - ${move_failed[$1]:-0} >= MOVE_QUIET_S )); then move_tries[$1]=1; else move_tries[$1]=$((${move_tries[$1]:-0} + 1)); fi
    move_failed[$1]=$NOW
  fi
}
# Whether PANE may try a move now: none failed, or only one (tried again at
# the next pass: a launch can fail once on a slow start), or the last failed
# 15 min ago. The orchestrator's failed moves always wait the 15 min: each try launches a
# second orchestrator.
move_hold_ok() { # PANE
  (( ${move_tries[$1]:-0} <= 1 || NOW - ${move_failed[$1]:-0} >= 900 ))
}

# Moves run in the background, at most one per pane and FLEET_MAX_MOVES at
# once (each starts a session beside the one it replaces, so memory bounds
# them): CMD (fresh or heph_move) prints the new pane; its exit code and
# output land in JOBS, and reap applies them to the records with done_move
# KIND CTX (kept beside, so a restart still applies a move that finished).
# A pane with a move in flight, or one being started (launching/<pane>), is
# left alone meanwhile; the mover keeps the new pane's mark until its job
# ends (FLEET_KEEP_MARK, MOVE_NEW), not just until launch.sh returns.
JOBS=$FLEET_STATE/moves
FLEET_MAX_MOVES=$(num_env FLEET_MAX_MOVES 2 1 20) || exit 2
MOVE_QUIET_S=$(num_env MOVE_QUIET_S 3600 0 999999999) || exit 2
spawn() { # PANE KIND CTX CMD...
  local p=$1 kind=$2 ctx=$3 out
  shift 3
  if (( ${#job[@]} >= FLEET_MAX_MOVES )); then
    flog INFO "move put off to a later pass: enough are running" event=fleet.move.put_off pane="$p" kind="$kind" running="${#job[@]}"
    return 1
  fi
  mkdir -p -- "$JOBS"
  out=$JOBS/${p#%}.out
  rm -f -- "$out" "$out.new"
  # The tmux server it ran on: after a restart its pane ids belong to others.
  printf '%s%s%s%s%s\n' "$(t display-message -p '#{pid}' 2>/dev/null)" "$US" "$kind" "$US" "$ctx" >"$JOBS/${p#%}.ctx"
  (
    # A move outlives its pass: it reads session files fresh, not the rows
    # the pass cached when it began (a /clear meanwhile must show).
    unset SESSION_ROWS
    new=$(FLEET_KEEP_MARK=1 MOVE_NEW=$out.new "$@")
    rc=$?
    # The new pane's mark goes before the result shows, so a pass that reaps
    # it and starts another move for the pane cannot strand the mark.
    if [[ -s $out.new ]]; then
      rm -f -- "$FLEET_STATE/launching/$(<"$out.new")" "$out.new"
    fi
    printf '%s\t%s\n' "$rc" "$new" >"$out.tmp" && mv -f -- "$out.tmp" "$out"
    kept_flush # what outwaited this move goes to whoever has the pane now
  ) &
  job[$p]=$! job_kind[$p]=$kind job_ctx[$p]=$ctx
  flog INFO "move started" event=fleet.move.started pane="$p" kind="$kind"
}
# The worker cap: a worker's move or fresh session starts only with a
# slot on the account it lands on, reserved here before the job forks, so the
# next pane this pass sees it counted; the launch takes the reservation over,
# and reap drops what is left of it. Over the cap the pane waits its turn
# (cap_wait logs it), and nothing is started.
cap_spawn() { # TO PANE KIND CTX CMD...
  local to=$1 p=$2 name
  shift
  name=$(reg_field "$p" 2)
  if [[ -n $name ]] && ! cap_reserve "$to" "$name" $$ "$p"; then
    cap_wait "$p" "$to" "$2"
    return 1
  fi
  if spawn "$@"; then
    job_name[$p]=$name # reap drops what is left of its reservation
    return 0
  fi
  [[ -n $name ]] && cap_release "$name" $$
  return 1
}
# Log once per change of verdict that PANE waits its turn for FOLDER.
cap_wait() { # PANE FOLDER WHAT
  local said
  said=$(cap_said "$2")
  [[ ${cap_heard[$1]:-} == "$3 $said" ]] && return 0
  cap_heard[$1]="$3 $said"
  flog INFO "waits its turn under the worker cap" event=fleet.cap.waiting pane="$1" name="$(reg_field "$1" 2)" what="$3" said="$said" waiting="$CAP_WAITING"
}
reap() {
  local p out rc new
  for p in "${!job[@]}"; do
    out=$JOBS/${p#%}.out
    if [[ -f $out ]]; then
      IFS=$'\t' read -r rc new <"$out"
      rm -f -- "$out"
    elif kill -0 "${job[$p]}" 2>/dev/null; then
      continue
    else
      rc=3 new=""
      flog ERROR "a move ended without a result" event=fleet.move.no_result pane="$p" kind="${job_kind[$p]}"
    fi
    done_move "$p" "${job_kind[$p]}" "${rc:-3}" "$new" "${job_ctx[$p]}"
    rm -f -- "$JOBS/${p#%}.ctx"
    [[ -n ${job_name[$p]:-} ]] && cap_release "${job_name[$p]}" $$
    unset "job[$p]" "job_kind[$p]" "job_ctx[$p]" "job_name[$p]"
  done
}
# At start: moves that finished while the service was down (a cut-over waits
# for running ones) are applied from their result and context, only on the
# tmux server they ran on (a restart reuses pane ids).
reap_left() {
  local f p rc new kind ctx server now_server
  now_server=$(t display-message -p '#{pid}' 2>/dev/null)
  for f in "$JOBS"/*.out; do
    [[ -f $f ]] || continue
    p=%$(basename "$f" .out)
    if [[ -f $JOBS/${p#%}.ctx ]] && IFS=$US read -r server kind ctx <"$JOBS/${p#%}.ctx" && IFS=$'\t' read -r rc new <"$f"; then
      if [[ -n $server && $server == "$now_server" ]]; then
        done_move "$p" "$kind" "${rc:-3}" "$new" "$ctx"
      else
        flog WARN "a move's result from another tmux server is dropped" event=fleet.move.result_dropped pane="$p" kind="$kind"
      fi
    fi
    rm -f -- "$f" "$JOBS/${p#%}.ctx"
  done
}
# Wait for every move in flight, then apply them (--once).
reap_all() {
  local p
  for p in "${!job[@]}"; do wait "${job[$p]}" 2>/dev/null; done
  reap
}

# Apply the result RC (and NEW pane) of PANE's move of KIND, CTX as spawn got it.
# What a move's exit code means, for a message (heph_move, fresh).
move_rc_why() { # RC
  case $1 in
    2) echo "code 2: his pane does not run the session on record" ;;
    3) echo "code 3: the new session did not start, or the old pane would not exit" ;;
    4) echo "code 4: his pane changed while the new session launched" ;;
    5) echo "code 5: the new account answered with a usage limit" ;;
    *) echo "code $1: see the resume service log" ;;
  esac
}
# A move that did not happen (RC from fresh or heph_move), one rule for every
# kind: AJ typed before it started (1) costs nothing; a launch AJ undid (4) cost
# a session, so it waits as after a second failure; anything else is a failure.
move_refused() { # PANE RC
  (( $2 == 1 || $2 == 6 )) && return 0
  moved "$1"
  (( $2 == 4 && move_tries[$1] < 2 )) && move_tries[$1]=2
  return 0
}

done_move() { # PANE KIND RC NEW CTX
  local p=$1 kind=$2 rc=$3 new=$4 a b c d got
  local e
  IFS=$US read -r a b c d e <<<"$5"
  case $kind in
    back | pre) # a=from b=to c=orch d=the preferred account's id e=stopped for it (back)
      if (( rc == 0 )); then
        if [[ $kind == back ]]; then
          flog INFO "moved back to the preferred account" event=fleet.move_back.moved pane="$p" new_pane="${new:-none}" from="$a" to="$b" orchestrator="$c"
        else
          flog INFO "moved before the limit" event=fleet.move_ahead.moved pane="$p" new_pane="${new:-none}" from="$a" to="$b"
        fi
        moved "$p" "$new"
      else
        move_refused "$p" "$rc"
        if [[ $kind == back ]]; then
          flog WARN "could not move back to the preferred account; trying again later" event=fleet.move_back.failed pane="$p" to="$b" orchestrator="$c" why="$rc" tries="${move_tries[$p]:-0}"
          # A worker that stopped for the move (READY-TO-MOVE) waits on nothing:
          # it carries on here, unless AJ typed or resumed it meanwhile (1, 4).
          if (( !c )) && [[ ${e:-0} == 1 && ( $rc == 3 || $rc == 5 ) ]]; then carry_on "$p" "$b" "$rc"; fi
        else
          flog WARN "could not move before the limit; trying again later" event=fleet.move_ahead.failed pane="$p" to="$b" why="$rc" tries="${move_tries[$p]:-0}"
        fi
        (( rc == 5 )) && blocked "${d:-${ACCT_ID[$b]:-}}"
      fi
      ;;
    limit) # a=name b=orch c=from d=to
      case $rc in
        0)
          flog INFO "moved to the other account at a limit" event=fleet.limit.moved pane="$p" name="${a:-orchestrator}" orchestrator="$b" from="$c" to="$d" new_pane="${new:-none}" resets="$(date -d @"$((${due[$p]:-$((NOW + 120))} - 120))" '+%a %F %H:%M')"
          moved "$p" "$new"
          ;;
        1 | 4)
          move_refused "$p" "$rc"
          flog INFO "AJ has the pane; leaving it to the next pass" event=fleet.limit.pane_in_use pane="$p" why="$rc"
          ;;
        6) flog INFO "no slot on the other account under the worker cap; the pane waits" event=fleet.limit.no_slot pane="$p" name="$a" to="$d" ;;
        *)
          moved "$p"
          (( b == 1 && move_tries[$p] < 2 )) && move_tries[$p]=2
          (( rc == 5 )) && blocked "${ACCT_ID[$d]:-}"
          if (( ${move_tries[$p]} <= 1 )); then
            flog WARN "could not move to the other account; trying again next pass" event=fleet.limit.not_moved pane="$p" name="$a" to="$d" why="$rc"
          else
            flog WARN "could not move to the other account; waiting for the reset, and trying again in 15 min" event=fleet.limit.not_moved pane="$p" name="$a" to="$d" why="$rc" tries="${move_tries[$p]}"
          fi
          ;;
      esac
      ;;
    idle) # a=name b=idle minutes c=account
      case $rc in
        0)
          flog INFO "fresh session after a long idle" event=fleet.idle_fresh.started pane="$p" name="$a" new_pane="${new:-none}" idle_min="$b" account="$c"
          [[ -n $new ]] && last[$new]=$NOW
          last[$p]=$NOW
          forget "$p"
          ;;
        1 | 4) flog INFO "AJ has the pane; leaving it to the next pass" event=fleet.idle_fresh.pane_in_use pane="$p" why="$rc" ;;
        6) flog INFO "the fresh session waits for a slot under the worker cap; the pane stays parked" event=fleet.idle_fresh.no_slot pane="$p" name="$a" ;;
        *)
          # Not started, or no longer its registered session (2): resumed in
          # place, now while it still sits idle at an empty prompt, else at
          # its next pass (never fresh again for this wait).
          fresh_failed[$p]=1
          # In place on its own folder: a slot there first.
          if fleet_panes | grep -qx -- "$p" && idle_empty "$(screen "$p")" && ! cap_take "$(pane_config "$p")" "$a" "$p"; then
            cap_wait "$p" "$(pane_config "$p")" resume
          elif fleet_panes | grep -qx -- "$p" && idle_empty "$(screen "$p")"; then
            got=$(pane_locked "$p" resume_typed "$p") || got="no: another typer held the pane"
            flog INFO "resumed with the continue message" event=fleet.limit.resumed pane="$p" account="$c" switched=0 started="$got"
            last[$p]=$NOW
            unset "fresh_failed[$p]"
            forget "$p"
          fi
          ;;
      esac
      ;;
    rotate) # a=his session b=tokens c=why
      if (( rc == 0 )); then
        flog INFO "orchestrator rotated" event=fleet.orchestrator.rotate.moved pane="$p" new_pane="${new:-none}" from_session="$a" tokens:="$b" why="$c"
        moved "$p" "$new"
        [[ $(cut -f1 "$ROTATE_F" 2>/dev/null) == "$a" ]] && rm -f -- "$ROTATE_F"
        rotate_ny_drop
      else
        move_refused "$p" "$rc"
        flog WARN "orchestrator rotation did not happen; he stays" event=fleet.orchestrator.rotate.failed pane="$p" from_session="$a" why="$rc" tries="${move_tries[$p]:-0}"
        # rc 1 and 6 launched nothing (his pane changed, a slot or lock not had): still waiting.
        # rc 2: his pane no longer runs that session, so nobody there is told.
        (( rc == 1 || rc == 6 )) || rotate_give_up "$p" "$a" "the move failed ($(move_rc_why "$rc"))" 1 "$(( rc == 2 ))"
      fi
      ;;
    context) # a=name b=tokens
      case $rc in
        0)
          flog INFO "context budget: a fresh session took over" event=fleet.context_budget.moved pane="$p" name="$a" new_pane="${new:-none}" tokens:="$b"
          moved "$p" "$new"
          ;;
        *)
          # Refused or failed: the old session stays, and a later pass (held by
          # move_hold_ok) relaunches it, with no second ask.
          move_refused "$p" "$rc"
          flog WARN "context budget: the fresh session did not start; the old one stays" event=fleet.context_budget.failed pane="$p" name="$a" why="$rc" tries="${move_tries[$p]:-0}"
          ;;
      esac
      ;;
  esac
}


# agy's live child shells keep its card working, and an idle prompt with none
# left ends the turn. Runs every pass, whether or not the
# screen changed, and writes the hook's file under the hook's own lock, read
# again there, so no hook write in between is lost; state_at moves with the
# state alone, as the hook moves agy's (#1191). A call that ended while the turn still runs
# leaves the turn its own. `live` is live_shells' count; `st` is eng_state's word.
# The calls are counted again under the lock: a count that changed while the
# service waited (a call ended, a hook wrote) leaves this pass to the next.
agy_state() { # SID LIVE ST PID
  local f=$KLEPSYDRA_DIR/fleet/$1.json lk new old=""
  [[ -n ${LOCK_DIR:-} ]] || lock_dir || return 0
  { exec {lk}>>"$LOCK_DIR/klepsydra-fleet-$UID.lock"; } 2>/dev/null || return 0
  if flock -w 5 "$lk" && [[ -f $f && ! -L $f && $(live_shells "$4" "$$") == "$2" ]]; then
    { old=$(<"$f"); } 2>/dev/null
    new=$(jq -c --argjson now "$NOW" --argjson live "$2" --arg st "$3" '
      select(.engine == "agy" and (.state == "working" or .state == "done"))
      | if $live > 0 then
          select(.state != "working" or .reason != "background" or .shells_live != $live)
          | (if .state != "working" then .state_at = $now else . end)
          | .state = "working" | .reason = "background" | .shells_live = $live
        elif $st == "busy" then
          select(.state == "working" and (.reason == "background" or (.shells_live // 0) > 0))
          | .reason = null | .shells_live = 0
        elif $st == "idle" then
          select(.state == "working" or (.shells_live // 0) > 0 or ((.background // []) | length) > 0)
          | (if .state != "done" then .state_at = $now else . end)
          | .state = "done" | .reason = null | .shells_live = 0 | .background = []
        else empty end
      | .written_at = $now' "$f" 2>/dev/null)
    if [[ -n $new ]]; then
      put_session "$f" "$new"
      history_state "$KLEPSYDRA_DIR" "$NOW" "$1" "$old" "$new"
    fi
  fi
  exec {lk}>&-
}

# The session in PANE, into PANE_SID, remembered per pane while it stays alive.
pane_sid() { # PANE
  local p=$1 sid="" reg_p r_name r_brief r_sid
  PANE_SID=${pane_session[$p]:-}
  [[ -n $PANE_SID ]] && session_alive "$PANE_SID" && return 0
  if [[ -r ${REGISTRY:-$FLEET_STATE/panes.tsv} ]]; then
    while IFS=$'\t' read -r reg_p r_name r_brief r_sid _; do
      [[ $reg_p == "$p" && -n $r_sid ]] && { sid=$r_sid; break; }
    done <"${REGISTRY:-$FLEET_STATE/panes.tsv}" 2>/dev/null
  fi
  if [[ -z $sid && -n ${ORCH:-} && $p == "$ORCH" ]]; then
    sid=${OSID:-}
    [[ -z $sid ]] && { IFS= read -r sid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  fi
  [[ -z $sid ]] && sid=$(live_session "$p") || true
  [[ -n $sid ]] || return 1
  pane_session[$p]=$sid PANE_SID=$sid
}

# A heartbeat for an engine with no status line of its own: agy's
# state rules every pass, then <session>.beat rewritten when the screen shows
# progress, never because a process is alive, so a hung agent still goes
# silent. A Claude session beats from its status line and is left alone.
update_heartbeat() { # PANE SCREEN
  local p=$1 s=$2 sid sjson="" engine pid="" start="" live st
  # A pane seen to hold Claude costs no process while that same Claude process
  # runs (its pid and start time, read from /proc): /clear keeps the process
  # and the engine, and an exit or a crash ends the process, so the pane is
  # looked up again and an engine started there next is seen.
  if [[ -n ${pane_claude[$p]:-} ]]; then
    proc_is "${pane_claude[$p]% *}" "${pane_claude[$p]#* }" && return 0
    unset "pane_claude[$p]"
  fi
  pane_sid "$p" || return 0
  sid=$PANE_SID
  { IFS= read -r -d '' sjson <"$KLEPSYDRA_DIR/fleet/$sid.json"; } 2>/dev/null
  [[ $sjson =~ \"engine\":[[:space:]]*\"([A-Za-z0-9._-]+)\" ]] && engine=${BASH_REMATCH[1]} || return 0
  if [[ $sjson =~ \"claude\":[[:space:]]*\{[[:space:]]*\"pid\":[[:space:]]*([0-9]+)(,[[:space:]]*\"start\":[[:space:]]*([0-9]+))? ]]; then
    pid=${BASH_REMATCH[1]} start=${BASH_REMATCH[3]}
  fi
  if [[ $engine == claude ]]; then
    [[ -n $start ]] && proc_is "$pid" "$start" && pane_claude[$p]="$pid $start"
    return 0
  fi
  screen_progress "$s"
  if [[ $engine == agy && -n $pid ]]; then
    if [[ -z $start ]] || proc_is "$pid" "$start"; then
      live=$(live_shells "$pid" "$$")
      if [[ $live =~ ^[0-9]+$ ]]; then
        st=busy
        (( live > 0 )) || st=$(eng_state agy "$SCR_PLAIN")
        agy_state "$sid" "$live" "$st" "$pid"
      fi
    fi
  fi
  # The last progress seen survives a restart of the service (screens/<pane>),
  # so a frozen screen never beats because the service started again.
  local seen=$FLEET_STATE/screens/${p//%/_}
  [[ ${screen_seen[$p]+set} ]] || { IFS= read -r -d '' "screen_seen[$p]" <"$seen"; } 2>/dev/null
  [[ ${screen_seen[$p]+set} && ${screen_seen[$p]} == "$PROGRESS" ]] && return 0
  screen_seen[$p]=$PROGRESS
  [[ -d ${seen%/*} ]] || mkdir -p -- "${seen%/*}" 2>/dev/null
  { printf '%s' "$PROGRESS" >"$seen"; } 2>/dev/null
  write_beat "$p" "$sid"
}

# Rewrite <SID>.beat in the status line's format (name, tab, 10 s bucket),
# unless the status line itself wrote one in the last 45 s. A number is never
# a name; the name falls back to the session's, its worktree's
# branch, its brief's first line, then its registry row's.
write_beat() { # PANE SID
  local p=$1 sid=$2 beat=$KLEPSYDRA_DIR/fleet/$2.beat b_raw="" was_name="" was_bucket="" name="" sjson=""
  local reg_p r_name="" r_brief="" r_sid brief="" line="" tmp
  if [[ -f $beat ]]; then
    { IFS= read -r b_raw <"$beat"; } 2>/dev/null
    if [[ $b_raw == *$'\t'* ]]; then was_name=${b_raw%%$'\t'*} was_bucket=${b_raw#*$'\t'}; else was_bucket=$b_raw; fi
  fi
  [[ $was_name =~ ^[0-9]+$ ]] && was_name=""
  [[ $was_bucket =~ ^[0-9]+$ ]] && (( NOW - was_bucket * 10 < 45 )) && return 0
  name=$was_name
  if [[ -z $name ]]; then
    { IFS= read -r -d '' sjson <"$KLEPSYDRA_DIR/fleet/$sid.json"; } 2>/dev/null
    if [[ $sjson =~ \"name\":[[:space:]]*\"([^\"]+)\" && ! ${BASH_REMATCH[1]} =~ ^[0-9]+$ ]]; then
      name=${BASH_REMATCH[1]}
    elif [[ $sjson =~ \"worktree\":[[:space:]]*\"[^\"]+\" && $sjson =~ \"branch\":[[:space:]]*\"([^\"]+)\" ]]; then
      [[ ${BASH_REMATCH[1]} != main && ${BASH_REMATCH[1]} != master && ! ${BASH_REMATCH[1]} =~ ^[0-9]+$ ]] && name=${BASH_REMATCH[1]}
    fi
  fi
  if [[ -z $name && -r ${REGISTRY:-$FLEET_STATE/panes.tsv} ]]; then
    while IFS=$'\t' read -r reg_p r_name r_brief r_sid _; do
      [[ $reg_p == "$p" ]] && break
      r_name="" r_brief=""
    done <"${REGISTRY:-$FLEET_STATE/panes.tsv}" 2>/dev/null
    brief=$r_brief
    if [[ -z $brief && $sjson =~ Read\ your\ brief\ at\ ([^[:space:]\"]+) ]]; then
      brief=${BASH_REMATCH[1]}
      [[ $brief == "~"* ]] && brief=${HOME:-}${brief#\~}
    fi
    if [[ -n $brief && -f $brief ]]; then
      { IFS= read -r line <"$brief"; } 2>/dev/null
      line=${line#\#} line=${line# } line=${line#Task: }
      line=${line#"${line%%[![:space:]]*}"} line=${line%"${line##*[![:space:]]}"}
      [[ -n $line && ! $line =~ ^[0-9]+$ ]] && name=$line
    fi
    [[ -z $name && -n $r_name && ! $r_name =~ ^[0-9]+$ ]] && name=$r_name
  fi
  tmp=$beat.$$.tmp
  if printf '%s\t%s\n' "$name" "$((NOW / 10))" >"$tmp" 2>/dev/null; then mv -f "$tmp" "$beat" 2>/dev/null || rm -f "$tmp"; fi
}

# The orchestrator's rotation, at an idle, empty prompt with his turn
# done (watchers aside). Past FLEET_ORCH_CONTEXT_BUDGET tokens a request
# (call_tokens, which the fleet hook records at each turn's end) he is asked,
# at most once an hour, to bring START HERE up to date and
# answer READY-TO-MOVE; asked[] keeps when, since he is never asked back to an
# account. That answer moves him. A rotation marked due for his session
# (orchestrator.rotate: the hook saw a compaction, or `fleet rotate --now`), or
# one still unanswered at twice the budget, moves him without asking, once his
# last exchange of any kind is ROTATE_QUIET_S old. While the move waits for
# that quiet, rotate_orch holds the fleet's own senders (rotation_hold), so their
# periodic sends never keep it from elapsing. The move is heph_move's: the other
# face, the old pane retired. Fails when it did nothing.
rotate_plan() { # PANE: sets RP_ACT (ask, move, held or none), RP_DUE (1: a rotation is due, for RP_DUE_WHY), RP_WAIT (1: due, waiting only for quiet), RP_WHY, RP_SID, RP_TOKS, RP_STAMP
  local p=$1 card last_at tp tp_at dsid="" dwhy="" ready answered=0
  RP_ACT=none RP_DUE=0 RP_WAIT=0 RP_DUE_WHY="" RP_WHY="" RP_SID="" RP_TOKS=0 RP_STAMP=""
  RP_SID=$(live_session "$p") || { RP_WHY="no live session in $p"; return 0; }
  card=$KLEPSYDRA_DIR/fleet/$RP_SID.json
  RP_TOKS=$(jq -er '.call_tokens | numbers | floor' "$card" 2>/dev/null) || RP_TOKS=0
  idle_empty "$(screen "$p")" || { RP_WHY="his prompt is busy or holds text"; return 0; }
  RP_STAMP=$(turn_done "$p" "$RP_SID") || RP_STAMP=$(watchers_only "$p") || RP_STAMP=""
  # His last exchange of any kind: the card's prompt, turn and reply, or the
  # last write to his transcript, whichever is later. The transcript has what
  # no hook reports: a turn AJ ended with Esc fires no Stop, yet Claude Code
  # writes the interrupt there. The fleet's own senders hold while the move
  # waits for quiet (rotation_hold); what still moves it (AJ, a worker's report,
  # a CI alert) comes once each, so the quiet elapses.
  last_at=$(jq -er '[.reply.at, .turn_at, .prompt.at] | map(numbers) | max // 0 | floor' "$card" 2>/dev/null) || last_at=0
  # His transcript (orch_transcript: the card's path, else found once a session).
  [[ $TP_SID == "$RP_SID" && -n $TP_PATH && -f $TP_PATH ]] || TP_PATH=$(orch_transcript "$RP_SID") TP_SID=$RP_SID
  tp=$TP_PATH tp_at=""
  [[ -n $tp ]] && tp_at=$(stat -c %Y -- "$tp" 2>/dev/null) && (( tp_at > last_at )) && last_at=$tp_at
  { IFS=$'\t' read -r dsid dwhy _ <"$ROTATE_F"; } 2>/dev/null
  if [[ ${asked[$p]:-} =~ ^[0-9]+$ ]] && ready=$(ready_to_move "$p" "${asked[$p]}"); then
    # His answer, even with shells of his own left running: closing his pane stops them.
    RP_STAMP=$ready
    RP_WHY="his context passed the budget ($RP_TOKS of $FLEET_ORCH_CONTEXT_BUDGET tokens a request) and he brought START HERE up to date"
    answered=1 # he chose the moment: no quiet to wait for
  elif [[ -n $dsid && $dsid == "$RP_SID" ]]; then
    RP_WHY=${dwhy:-a rotation was marked due}
  elif (( RP_TOKS >= 2 * FLEET_ORCH_CONTEXT_BUDGET )) && [[ ${asked[$p]:-} =~ ^[0-9]+$ ]] && (( NOW - asked[$p] >= ROTATE_GRACE_S )); then
    RP_WHY="his context reached $RP_TOKS tokens a request, twice the budget, with the ask unanswered $(( (NOW - asked[$p]) / 60 )) min"
  fi
  if [[ -n $RP_WHY ]]; then
    RP_DUE=1 RP_DUE_WHY=$RP_WHY
    if [[ -z $RP_STAMP ]]; then
      RP_ACT=held RP_WHY="due ($RP_WHY), but background work other than his pane watcher runs"
    elif (( answered )); then
      move_hold_ok "$p" && RP_ACT=move || RP_WHY="due ($RP_WHY), but a move failed $((NOW - ${move_failed[$p]:-0})) s ago; held 15 min"
    elif [[ -z $tp_at ]]; then
      # Without it an Esc would not show: an unasked move waits.
      RP_ACT=held RP_WHY="due ($RP_WHY), but his transcript is not found, so a turn AJ ended with Esc would not show"
    elif (( NOW - last_at < ROTATE_QUIET_S )); then
      RP_WAIT=1 RP_WHY="due ($RP_WHY), but his last exchange was $((NOW - last_at)) s ago; waiting for ${ROTATE_QUIET_S} s of quiet"
    elif ! move_hold_ok "$p"; then
      RP_WHY="due ($RP_WHY), but a move failed $((NOW - ${move_failed[$p]:-0})) s ago; held 15 min"
    else
      RP_ACT=move
    fi
    return 0
  fi
  if (( RP_TOKS < FLEET_ORCH_CONTEXT_BUDGET )); then
    RP_WHY="his context is $RP_TOKS of $FLEET_ORCH_CONTEXT_BUDGET tokens a request"
  elif [[ ${asked[$p]:-} =~ ^[0-9]+$ ]] && (( NOW - asked[$p] < 3600 )); then
    RP_WHY="asked $(( (NOW - asked[$p]) / 60 )) min ago to hand over ($RP_TOKS tokens); asked again at the hour"
  else
    RP_ACT=ask RP_WHY="his context is $RP_TOKS tokens a request, past the budget of $FLEET_ORCH_CONTEXT_BUDGET"
  fi
}

# The ask rotate_plan's "ask" sends him.
rotate_ask_text() { # TOKENS
  printf '%s\n' "Rotation (klepsydra#444): your last request carried $1 tokens, past the orchestrator's budget of $FLEET_ORCH_CONTEXT_BUDGET (every call re-reads it all). At a quiet moment, with nothing mid-way with AJ, bring $(orch_file_name)'s START HERE up to date: what is in flight and AJ's open threads. The fleet carries the rest itself (fleet schedule and the session crons you still hold, the live worker panes, AJ's messages since then, the records, closing this pane; background shells other than the pane watcher stop with it). Then end your turn with READY-TO-MOVE alone on the first line of your last message, and the other face takes over. Not yet? Carry on: you are asked again in an hour, and rotated without asking at $((2 * FLEET_ORCH_CONTEXT_BUDGET)) tokens once an ask has stood $((ROTATE_GRACE_S / 60)) min."
}

# orchestrator.rotate: SID, WHY, AT (when this rotation became due), HOLD
# ("hold" while the move waits for quiet, "gave-up" once it gave up, else
# empty), HOLD_AT (when the senders' current hold was taken, else empty), FAILS
# (the moves of this rotation that failed) and HELD (the seconds its earlier
# holds lasted). An empty field is written "-": read
# splits on tabs as whitespace, so two tabs in a row would fold into one. The
# hook and `fleet rotate --now` write the first three: a fresh rotation.
rotate_mark() { # SID WHY AT HOLD HOLD_AT FAILS [HELD]
  local why=${2//$'\t'/ }
  why=${why//$'\n'/ }
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "${why:--}" "$3" "${4:--}" "${5:--}" "${6:-0}" "${7:-0}" >"$ROTATE_F.$$" && mv -f -- "$ROTATE_F.$$" "$ROTATE_F"
}
rotate_read() { # sets M_SID M_WHY M_AT M_HOLD M_HOLD_AT M_FAILS M_HELD from orchestrator.rotate
  M_SID="" M_WHY="" M_AT="" M_HOLD="" M_HOLD_AT="" M_FAILS=0 M_HELD=0
  { IFS=$'\t' read -r M_SID M_WHY M_AT M_HOLD M_HOLD_AT M_FAILS M_HELD _ <"$ROTATE_F"; } 2>/dev/null
  [[ $M_WHY == - ]] && M_WHY=""
  [[ $M_HOLD == - ]] && M_HOLD=""
  [[ $M_AT =~ ^[0-9]{1,12}$ ]] || M_AT=""
  [[ $M_HOLD_AT =~ ^[0-9]{1,12}$ ]] || M_HOLD_AT=""
  [[ $M_FAILS =~ ^[0-9]{1,3}$ ]] || M_FAILS=0
  M_FAILS=$((10#$M_FAILS))
  [[ $M_HELD =~ ^[0-9]{1,12}$ ]] || M_HELD=0
  M_HELD=$((10#$M_HELD))
}

# The move of SID's rotation gave up: the senders' hold ends for this rotation,
# never to be taken again by it (a fresh mark, `fleet rotate --now`, starts
# another), and he is told why (on the hour's give-up and the first two failed
# moves). The rotation stays due: a
# move still goes at a quiet moment, held by nothing. FAILED (1: a move failed)
# counts in the mark; its second failure also goes on AJ's needs-you list,
# dropped once the rotation ends. A mark for another session is left alone, and
# a pane that no longer runs SID (QUIET=1) is not told.
ROTATE_NY_MARK="<!-- orchestrator-rotation -->"
ROTATE_NY_FLAG=$FLEET_STATE/.rotate-needs-you
rotate_give_up() { # PANE SID WHY FAILED [QUIET]
  local p=$1 sid=$2 why=$3 failed=${4:-0} quiet=${5:-0} msg told=no fails
  rotate_read
  if [[ -n $M_SID && $M_SID != "$sid" ]]; then
    flog WARN "orchestrator rotation gave up; the mark names another session and stays" event=fleet.orchestrator.rotate.gave_up pane="$p" session="$sid" why="$why" mark_session="$M_SID"
    return 0
  fi
  [[ -n $M_SID && -n $M_AT ]] || M_WHY=${RP_DUE_WHY:-a rotation was due} M_AT=$NOW
  fails=$((M_FAILS + failed))
  local held=$M_HELD
  [[ $M_HOLD == hold && -n $M_HOLD_AT ]] && (( NOW > 10#$M_HOLD_AT )) && held=$((held + NOW - 10#$M_HOLD_AT))
  rotate_mark "$sid" "$M_WHY" "$M_AT" gave-up "$M_HOLD_AT" "$fails" "$held"
  if (( ! quiet )) && (( fails <= 2 )) && msg=$(mktemp); then
    printf '%s\n' "Rotation (klepsydra#444) gave up: $why. You stay, and fleet schedule and keepalive send to you again. It is still due ($M_WHY): a later pass moves you at a quiet moment, or run fleet rotate --now once START HERE is current to start it over." >"$msg" && told=$(inbox_deliver "$p" "$msg" any)
    rm -f -- "${msg:?}"
  fi
  flog WARN "orchestrator rotation gave up; fleet schedule and keepalive send again" event=fleet.orchestrator.rotate.gave_up pane="$p" session="$sid" why="$why" fails="$fails" told="$told"
  if (( failed && fails == 2 )) && needs_you_line add "$ROTATE_NY_MARK" "- 🔴 **Orchestrator rotation failed twice** ($why): he stays on a full context; fleet rotate status, the resume service log."; then
    : >"$ROTATE_NY_FLAG"
  fi
  return 0
}
# The needs-you line of a rotation that has ended (moved, or another session on record) goes.
rotate_ny_drop() {
  [[ -e $ROTATE_NY_FLAG ]] || return 0
  needs_you_line drop "$ROTATE_NY_MARK" && rm -f -- "$ROTATE_NY_FLAG"
}

# Act on rotate_plan for the orchestrator in PANE, on config folder CFG. Fails
# when it did nothing, so the pass goes on to its other checks.
rotate_orch() { # PANE CFG
  local p=$1 cfg=$2 ask got want dsid dwhy dat dhold dhat dheld
  rotate_plan "$p"
  rotate_read
  # A failed-twice line whose rotation is over (no mark for the session he runs) goes.
  [[ $M_SID == "$RP_SID" ]] || rotate_ny_drop
  # A due rotation goes on record (orchestrator.rotate) with when it became due.
  # The senders hold only while the move waits for quiet (or runs): not while
  # other work holds it, never again once it gave up, and never past
  # ROTATE_HOLD_S in all for one rotation, where it gives up.
  if (( RP_DUE )); then
    dsid=$M_SID dwhy=$M_WHY dat=$M_AT dhold=$M_HOLD dhat=$M_HOLD_AT dheld=$M_HELD
    if [[ $dsid != "$RP_SID" || -z $dat ]] || (( NOW - 10#$dat < -60 )); then
      dsid="" dwhy=$RP_DUE_WHY dat=$NOW dhold="" dhat="" dheld=0 M_FAILS=0 # due from now (a mark dated ahead: a clock stepped back)
    fi
    [[ -n $dhat ]] && (( NOW - 10#$dhat < -60 )) && dhat=""
    want=""
    # A release (other work holds the move, the senders send) adds the stint
    # to HELD, so stints that start and stop all evening still give up once
    # they add up to ROTATE_HOLD_S.
    if [[ $dhold == gave-up ]]; then
      want=gave-up
    elif (( RP_WAIT )) || [[ $RP_ACT == move ]]; then
      want=hold
      [[ -n $dhat ]] || dhat=$NOW
      if [[ $RP_ACT != move ]] && (( dheld + NOW - 10#$dhat >= ROTATE_HOLD_S )); then
        rotate_give_up "$p" "$RP_SID" "no ${ROTATE_QUIET_S} s of quiet came in the $((ROTATE_HOLD_S / 60)) min fleet schedule and keepalive held for it" 0
        return 1
      fi
    else
      [[ -n $dhat ]] && (( NOW > 10#$dhat )) && dheld=$((dheld + NOW - 10#$dhat))
      dhat=""
    fi
    if [[ $dsid != "$RP_SID" || $want != "$dhold" || $dhat != "$M_HOLD_AT" ]]; then
      rotate_mark "$RP_SID" "$dwhy" "$((10#$dat))" "$want" "$dhat" "$M_FAILS" "$dheld"
      if [[ $want == hold && $dhold != hold ]]; then
        flog INFO "orchestrator rotation waits for quiet; fleet schedule and keepalive hold until the move" event=fleet.orchestrator.rotate.marked session="$RP_SID" why="$dwhy" held_s="$dheld"
      elif [[ $dhold == hold && $want != hold ]]; then
        flog INFO "orchestrator rotation no longer waits for quiet alone; fleet schedule and keepalive send again" event=fleet.orchestrator.rotate.released session="$RP_SID" why="$RP_WHY" held_s="$dheld"
      fi
    fi
  fi
  [[ $RP_ACT == held ]] || flog_change_end "rotate-held-${p#%}"
  case $RP_ACT in
    move)
      flog INFO "orchestrator rotation starting" event=fleet.orchestrator.rotate.due pane="$p" session="$RP_SID" tokens:="$RP_TOKS" why="$RP_WHY"
      spawn "$p" rotate "$RP_SID$US$RP_TOKS$US$RP_WHY" heph_move "$p" "$cfg" "was rotated: $RP_WHY" "" "$RP_STAMP"
      ;;
    ask)
      ask=$(mktemp)
      got=not-pasted
      rotate_ask_text "$RP_TOKS" >"$ask" && got=$(inbox_deliver "$p" "$ask")
      rm -f -- "${ask:?}"
      case $got in
        sent | queued | held | mixed) # held, mixed: in his box, sent with his next message
          asked[$p]=$NOW
          flog_change_end "rotate-ask-${p#%}"
          flog INFO "orchestrator asked to hand over" event=fleet.orchestrator.rotate.asked pane="$p" session="$RP_SID" tokens:="$RP_TOKS" budget="$FLEET_ORCH_CONTEXT_BUDGET" result="$got"
          ;;
        *) flog_change "rotate-ask-${p#%}" "$got $RP_SID" WARN "orchestrator rotation ask not delivered; trying again next pass" event=fleet.orchestrator.rotate.ask_not_delivered pane="$p" tokens:="$RP_TOKS" result="$got" ;;
      esac
      ;;
    held)
      # Numbers aside: his context and the minutes since the ask are in it.
      flog_change "rotate-held-${p#%}" "$RP_SID ${RP_WHY//[0-9]/}" WARN "orchestrator rotation held" event=fleet.orchestrator.rotate.held pane="$p" session="$RP_SID" tokens:="$RP_TOKS" why="$RP_WHY"
      return 1
      ;;
    *) return 1 ;;
  esac
}

one() { # PANE
  local p=$1 s ps typed orch=0 armed at limit reset reg name brief idle new got f rc
  # The orchestrator is the session on record in the pane on record. A tmux restart reuses
  # pane ids, so another session there is him only when his recorded one has
  # ended on this same server (a /clear or a restart in place), or none is
  # recorded; a registered agent there never is.
  local cur
  # An agent that ran `fleet done` (its pane and session in finished.tsv) is
  # never typed into again, not even the continue message at a limit.
  if ! registered "$p" && [[ $p != "${ORCH:-}" ]] && finished_here "$p"; then
    return
  fi
  if [[ -n $ORCH && $p == "$ORCH" ]] && ! registered "$p"; then
    cur=$(live_session "$p")
    if [[ -z $OSID ]] || { [[ -n $cur && $cur == "$OSID" ]] && session_alive "$OSID"; } || { ! session_alive "$OSID" && on_this_server "$OSID"; }; then
      orch=1
    elif [[ $HEPH_DOUBT != "$p $cur" ]]; then
      HEPH_DOUBT="$p $cur"
      flog WARN "the orchestrator's pane runs another session; it is not looked after as the orchestrator until fleet recover or a new record" event=fleet.orchestrator.other_session pane="$p" session="${cur:-none}" recorded="$OSID"
    fi
  fi
  # The pane's account: its config folder's login, named as the gauge names
  # it; a folder with no known login falls back to the newest reading's.
  local cfg PANE_ID ACTIVE=$ACTIVE
  cfg=$(pane_config "$p")
  (( orch )) && cfg=$(heph_config)
  PANE_ID=${ACCT_ID[$cfg]:-}
  [[ -n $PANE_ID ]] && ACTIVE=$(account_label "$PANE_ID")
  launching "$p" && return
  pane_moving "$p" && return # a move this service did not start (relaunch-fresh, fresh-now)
  s=$(screen "$p") || return
  update_heartbeat "$p" "$s"
  (( NOW - ${last[$p]:-0} < 900 )) && return
  [[ -n ${job[$p]:-} ]] && return
  screen_parse "$s"
  ps=$SCR_PLAIN typed=$SCR_INPUT

  # Claude Code's limit menu: take option 1, "Stop and wait for limit to reset";
  # on the next pass the pane reads as an ordinary limited one.
  if limit_menu "$s"; then
    pane_locked "$p" t send-keys -t "$p" Enter || return
    flog INFO "limit menu: chose stop and wait" event=fleet.limit.menu_answered pane="$p" account="${ACTIVE:-unknown}"
    return
  fi

  # Claude Code's own auto-continue resumes the whole transcript at the reset,
  # and on its own, past the worker cap: on a registered pane it is
  # always cancelled ("esc to cancel"), so the resume at the reset goes through
  # cap_take (or a fresh session, past FRESH_AFTER_S). Never over typed text.
  armed_at "$s"
  armed=$ARMED
  if (( !orch )) && [[ -n $armed && -z $typed ]] && registered "$p"; then
    at=$(date -d "${armed//,/}" +%s 2>/dev/null) || at=0
    (( at > 0 && NOW - at > 21600 )) && at=$((at + 86400))
    pane_locked "$p" t send-keys -t "$p" Escape || return
    if (( at - NOW >= FRESH_AFTER_S )); then
      flog INFO "cancelled the built-in auto-continue: a fresh session at the reset instead" event=fleet.limit.auto_continue_cancelled pane="$p" resets="$armed"
    else
      flog INFO "cancelled the built-in auto-continue: the resume at the reset waits for a slot under the worker cap" event=fleet.limit.auto_continue_cancelled pane="$p" resets="$armed"
    fi
    return
  fi

  # The fleet hook's StopFailure record first; the screen until it goes.
  local ev limit_at=0 limit_from=screen
  if ev=$(limit_event "$p"); then
    limit=${ev#*$'\t'} limit_at=${ev%%$'\t'*} limit_from=event
  else
    limit=$(limit_line "$s")
  fi
  [[ -n $limit ]] && PASS_LIMITED+=("$p")
  # Remote Control: a /login disconnects it in every session, and the RIT
  # account never starts it on its own, so once per account each registered
  # pane and the orchestrator's get /remote-control while idle at an empty
  # prompt. A limited pane is left alone: typing would scroll its limit away.
  if [[ -n $ACTIVE && ${rc_on[$p]:-} != "$ACTIVE" && -z ${due[$p]:-} && -z $limit ]] && { (( orch )) || registered "$p"; } && idle_empty "$s"; then
    if remote_control "$p"; then
      rc_on[$p]=$ACTIVE
      flog_change_end "remote-control-${p#%}"
      flog INFO "remote control on" event=fleet.remote_control.on pane="$p" account="$ACTIVE" orchestrator="$orch"
    else
      flog_change "remote-control-${p#%}" "$ACTIVE $(pane_who "$p")" WARN "remote control did not settle; trying again next pass" event=fleet.remote_control.not_settled pane="$p" account="$ACTIVE" orchestrator="$orch"
    fi
    return
  fi
  # Back to the role's preferred account: at a finished turn (no background
  # work) and an empty prompt, so nothing in flight is lost; the 15 min
  # hold-down above and after a failed try keeps a pane from flapping. A worker
  # that keeps background work past its turns is asked to stop it (ask_back)
  # once the account has had room for BACK_ASK_AFTER_S, again an hour later,
  # and moves when it answers READY-TO-MOVE.
  local pref pref_id back_why idle_stamp since back_ok=0 pref_slot=1
  if (( orch )); then pref=${FLEET_HEPH_ACCOUNTS%% *}; else pref=${FLEET_ACCOUNTS%% *}; fi
  pref_id=${ACCT_ID[$pref]:-}
  [[ -n $pref_id ]] && since=$(room_since "$pref_id")
  # A worker is asked back only into a free slot there: one asked,
  # stopped and then refused would sit idle holding its slot here.
  if (( !orch )) && [[ -z $limit && -z ${due[$p]:-} && -n $pref_id && $cfg != "$pref" && $pref_id != "${PANE_ID:-}" ]] && [[ -n $(reg_field "$p" 2) ]] &&
    ! cap_check "$pref" "$(reg_field "$p" 2)" "$p"; then
    pref_slot=0
  fi
  if [[ -z $limit && -z ${due[$p]:-} && -n $pref_id && -n ${since:-} && $cfg != "$pref" && $pref_id != "${PANE_ID:-}" ]] &&
    { (( orch )) || [[ -n $(reg_field "$p" 2) ]]; } && (( NOW - ${move_failed[$p]:-0} >= 900 )) && ! back_held "$pref_id" && (( pref_slot )); then
    back_ok=1
  fi
  # A worker that stopped for the move (READY-TO-MOVE) after its preferred
  # account lost its room (a limit seen, a hold) waits on nothing either: it
  # carries on here, once, and that answer no longer counts (carry_on stamps asked).
  if (( !orch && !back_ok )) && [[ -z $limit && -z ${due[$p]:-} && -n $pref_id && -n ${asked[$p]:-} && $cfg != "$pref" && $pref_id != "${PANE_ID:-}" ]] &&
    { [[ -z ${since:-} ]] || back_held "$pref_id" || (( !pref_slot )); } && idle_empty "$s" && ready_to_move "$p" "${asked[$p]}" >/dev/null; then
    if (( pref_slot )); then carry_on "$p" "$pref" room; else carry_on "$p" "$pref" slot; fi
    return
  fi
  # The orchestrator's pane watcher runs past every turn: a turn that ended with only
  # watchers out counts as finished for him, since his successor restarts them.
  # A worker that answered READY-TO-MOVE stopped for the move (stopped=1), however
  # its turn reads (one that stopped its shells as asked reads as done): a move
  # that fails tells it to carry on; one idle at a finished turn was never stopped.
  local stopped=0
  if (( back_ok )) && idle_empty "$s" && { idle_stamp=$(turn_done "$p") ||
    { (( orch )) && idle_stamp=$(watchers_only "$p"); } ||
    { (( !orch )) && idle_stamp=$(ready_to_move "$p" "${asked[$p]:-}"); }; }; then
    (( !orch )) && ready_to_move "$p" "${asked[$p]:-}" >/dev/null && stopped=1
    back_why="moved back to its preferred account, $(account_label "$pref_id"), which has room again"
    if (( orch )); then
      flog_change_end "move-held-${p#%}"
      spawn "$p" back "$cfg$US$pref$US$orch$US$pref_id$US$stopped" heph_move "$p" "$pref" "$back_why" "" "$idle_stamp"
    else
      cap_spawn "$pref" "$p" back "$cfg$US$pref$US$orch$US$pref_id$US$stopped" fresh "$p" "$(reg_field "$p" 2)" "$(reg_field "$p" 3)" "was $back_why" "$pref" "" "$idle_stamp"
    fi
    return
  fi
  # The orchestrator is never asked (AJ talks with him): background work other than
  # watchers keeps him where he is, logged when it starts and when it is over:
  # he moves back (above), or there is no move back to make.
  if (( back_ok && orch )) && idle_empty "$s" && turn_settled "$p"; then
    flog_change "move-held-${p#%}" "$pref_id $(pane_who "$p")" INFO "orchestrator stays: background work other than pane watchers is running" event=fleet.orchestrator.move.held pane="$p" from="$(account_label "${PANE_ID:-}")" to="$(account_label "$pref_id")" watchers="$(watcher_count "$p")" room_since_s="$((NOW - since))"
  elif (( orch && !back_ok )); then
    flog_change_end "move-held-${p#%}"
  fi
  # His rotation: past his context budget, a compaction, or asked for.
  if (( orch )) && [[ -z $limit && -z ${due[$p]:-} ]] && idle_empty "$s" && rotate_orch "$p" "$cfg"; then
    return
  fi
  if (( back_ok && !orch && NOW - since >= BACK_ASK_AFTER_S && NOW - ${asked[$p]:-0} >= 3600 )) && idle_empty "$s" && turn_settled "$p"; then
    ask_back "$p" "${PANE_ID:-}" "$pref_id"
    return
  fi
  # Before the wall: a worker on an account that has used
  # FLEET_PREMOVE_PCT of a window moves to one with room at a finished turn and
  # an empty prompt, rather than stopping at the limit mid-turn.
  local five=100 seven=100 ahead
  [[ -n ${PANE_ID:-} ]] && read -r five seven <<<"$(headroom "$PANE_ID" "$NOW")"
  if (( !orch && (five <= 100 - FLEET_PREMOVE_PCT || seven <= 100 - FLEET_PREMOVE_PCT) )) &&
    [[ -z $limit && -z ${due[$p]:-} && -n $(reg_field "$p" 2) ]] && move_hold_ok "$p" &&
    ahead=$(room_elsewhere "$cfg" "$NOW") && ! back_held "${ACCT_ID[$ahead]:-}" && idle_empty "$s" && idle_stamp=$(turn_done "$p"); then
    local left_txt="$five% of its five-hour window left"
    (( seven <= 100 - FLEET_PREMOVE_PCT )) && left_txt="$seven% of its weekly window left"
    cap_spawn "$ahead" "$p" pre "$cfg$US$ahead$US$orch$US" fresh "$p" "$(reg_field "$p" 2)" "$(reg_field "$p" 3)" \
      "was near its usage limit on one account ($left_txt), and you continue on the other, which has room" "$ahead" "" "$idle_stamp" &&
      flog INFO "near the limit at a finished turn; moving before it" event=fleet.move_ahead.due pane="$p" account="${ACTIVE:-unknown}" five_hour_left="$five" seven_day_left="$seven" to="$ahead"
    return
  fi

  # A CI red on this agent's branch: its inbox, typed in at an idle,
  # empty prompt (never over AJ's line or into a running turn), oldest first.
  local inbox_name msg
  if (( !orch )) && [[ -z $limit && -z ${due[$p]:-} ]] && inbox_name=$(reg_field "$p" 2) && [[ -n $inbox_name ]] &&
    msg=$(find "$FLEET_STATE/inbox/$inbox_name" -maxdepth 1 -name '*.txt' -type f -printf '%T@ %p\n' 2>/dev/null | pick_file oldest) &&
    [[ -n $msg ]] && idle_empty "$s"; then
    got=$(inbox_deliver "$p" "$msg")
    [[ $got == not-pasted ]] || flog_change_end "ci-alert-${p#%}-${msg##*/}"
    case $got in
      not-pasted) flog_change "ci-alert-${p#%}-${msg##*/}" "$got $(pane_who "$p")" WARN "CI alert not delivered: the prompt was not idle and empty, or another send held the pane; trying again next pass" event=fleet.ci_alert.not_delivered pane="$p" name="$inbox_name" alert="${msg##*/}" ;;
      mixed)
        flog WARN "CI alert pasted beside text typed meanwhile; left in the prompt unsent" event=fleet.ci_alert.not_delivered pane="$p" name="$inbox_name" alert="${msg##*/}"
        rm -f -- "${msg:?}"
        ;;
      held)
        flog WARN "CI alert left in the prompt: Enter did not take" event=fleet.ci_alert.not_delivered pane="$p" name="$inbox_name" alert="${msg##*/}"
        rm -f -- "${msg:?}"
        ;;
      *)
        flog INFO "CI alert delivered" event=fleet.ci_alert.delivered pane="$p" name="$inbox_name" alert="${msg##*/}" result="$got"
        rm -f -- "${msg:?}"
        ;;
    esac
    return
  fi

  # Context budget: a worker whose last request carried
  # FLEET_CONTEXT_BUDGET tokens or more (call_tokens, which the fleet hook
  # records at each turn's end) is asked once, at a finished turn and an empty
  # prompt, to write its resume state and stop. checkpointed[] keeps "SID STAMP"
  # (the session and turn asked at) across passes and restarts; once a later
  # turn of that session has ended, a fresh session takes the pane. Only that
  # move succeeding (moved PANE NEW) or a new session in the pane clears it, so a
  # move put off or failed is tried again (move_hold_ok) without asking again.
  local cur_sid cur_toks cp_stamp
  if (( !orch )) && [[ -z $limit && -z ${due[$p]:-} ]] && inbox_name=$(reg_field "$p" 2) && [[ -n $inbox_name ]] &&
    idle_empty "$s" && cur_sid=$(live_session "$p") && cp_stamp=$(turn_done "$p" "$cur_sid") &&
    cur_toks=$(jq -er '.call_tokens | numbers | floor' "$KLEPSYDRA_DIR/fleet/$cur_sid.json" 2>/dev/null); then
    [[ -n ${checkpointed[$p]:-} && ${checkpointed[$p]%% *} != "$cur_sid" ]] && unset "checkpointed[$p]"
    if [[ -n ${checkpointed[$p]:-} ]]; then
      if [[ ${checkpointed[$p]#* } != "$cp_stamp" ]] && move_hold_ok "$p"; then
        cap_spawn "$cfg" "$p" context "$inbox_name$US$cur_toks" fresh "$p" "$inbox_name" "$(reg_field "$p" 3)" \
          "passed the context budget ($cur_toks of $FLEET_CONTEXT_BUDGET tokens a request) and wrote its resume state" "$cfg" "" "$cp_stamp"
      fi
      return
    elif (( cur_toks >= FLEET_CONTEXT_BUDGET )); then
      local ask
      ask=$(mktemp) got=not-pasted
      printf '%s\n' "Your context is past the fleet's budget: your last request carried $cur_toks tokens (budget $FLEET_CONTEXT_BUDGET), re-sent with every call. Finish the step you are on, write your resume state to IMPL.md (slice, done, next, verify), commit and push it, then end your turn. A fresh session takes over from IMPL.md." >"$ask" && got=$(inbox_deliver "$p" "$ask")
      rm -f -- "${ask:?}"
      case $got in
        sent | queued | held) # held: in the box unsent; once sent, its turn is the checkpoint
          checkpointed[$p]="$cur_sid $cp_stamp"
          flog_change_end "context-ask-${p#%}"
          flog WARN "context budget: asked the worker to write its resume state and stop" event=fleet.context_budget.asked pane="$p" name="$inbox_name" tokens:="$cur_toks" budget="$FLEET_CONTEXT_BUDGET" result="$got"
          ;;
        *) flog_change "context-ask-${p#%}" "$got $cur_sid" WARN "context budget: the ask was not delivered; trying again next pass" event=fleet.context_budget.ask_not_delivered pane="$p" name="$inbox_name" tokens:="$cur_toks" result="$got" ;;
      esac
      return
    fi
  fi

  if (( orch )); then
    # Keep the orchestrator's session on record, so `fleet recover` finds his transcript after a power cut.
    # Only a live session no agent's row names: a worker relaunched into the orchestrator's old pane is not him.
    if [[ -n $cur && $cur != "$OSID" ]] && session_alive "$cur" && ! cut -f4 "$REGISTRY" 2>/dev/null | grep -qxF -- "$cur"; then
      printf '%s\n' "$cur" >"$FLEET_STATE/orchestrator.session"
      OSID=$cur
      flog INFO "orchestrator session recorded" event=fleet.orchestrator.recorded pane="$p" session="$cur"
    fi
  fi

  # Limited: the limit message is the last thing on screen, or the pane was
  # seen limited and still sits idle at its prompt (the status line's banner
  # clears itself at the reset, before the resume is due).
  if busy "$s" || ! has_input_box "$s" || [[ -z $limit && -z ${due[$p]:-} ]]; then
    forget "$p"
    return
  fi
  local fresh_typing=0
  if [[ -n $typed && $typed != "${note[$p]:-}" ]]; then
    note[$p]=$typed fresh_typing=1
    flog INFO "AJ typed at a limited pane; it goes out at the resume" event=fleet.limit.typed_text_seen pane="$p" chars="${#typed}" text="${typed:0:200}"
  fi
  if [[ -z ${due[$p]:-} ]]; then
    if (( limit_at > 0 )); then
      reset=$limit_at
    elif reset=$(reset_epoch "$limit" "$NOW") || reset=$(reset_epoch "$ps" "$NOW"); then :; else reset=$((NOW + 1800)); fi
    due[$p]=$((reset + 120)) seen_on[$p]=${ACTIVE:-unknown}
    # The account has no room in that window until then, whatever a stale
    # reading says. Only where the folder is known (a row's, or the orchestrator's).
    local marked=""
    [[ -n $PANE_ID ]] && { (( orch )) || registered "$p"; } && mark_limited "$PANE_ID" "$reset" "$(limit_window "$limit")" && marked="$PANE_ID.$(limit_window "$limit")"
    flog INFO "limit seen" event=fleet.limit.seen pane="$p" account="${seen_on[$p]}" resets="$(date -d @"$reset" '+%a %F %H:%M')" from="$limit_from" message="$limit" marked="${marked:-none}"
  fi
  reg=$(awk -F'\t' -v p="$p" '$1 == p { print $2 "\t" $3 }' "$REGISTRY" 2>/dev/null)
  name=${reg%%$'\t'*} brief=${reg#*$'\t'}
  # Parked at the limit: waiting, not running, until it resumes.
  [[ -n $reg ]] && cap_park "$p" "$(reg_field "$p" 4)" "${due[$p]}"

  local switched=0
  [[ ${seen_on[$p]} != "${ACTIVE:-unknown}" ]] && ! exhausted && switched=1

  # Two accounts: a registered pane with a long wait (and no switch of its own) moves to the other one
  # now, if it has room, carrying what AJ typed (still in the box, or gone
  # from it unsent). A failed move is tried again at the next pass, then every 15 min.
  local other carry="" rc
  if (( !fresh_typing && !switched )) && { [[ -n $reg ]] || (( orch )); } && (( due[$p] - NOW >= MOVE_MIN_S )) && move_hold_ok "$p" &&
    other=$(if (( orch )); then as_heph room_elsewhere "$cfg" "$NOW"; else room_elsewhere "$cfg" "$NOW"; fi) &&
    ! back_held "${ACCT_ID[$other]:-}"; then
    # What AJ typed while it waited is carried even when he sent it: the
    # session answered only with the limit, so it never acted on it. (The orchestrator's
    # note carries AJ's sent messages from his transcript itself.)
    if [[ -n $typed ]]; then
      carry=$typed
    elif [[ -n ${note[$p]:-} ]]; then
      carry=${note[$p]}
    elif (( !orch )); then
      carry=$(answered_by_limit "$s")
    fi
    # A pasted block or an image shows in the box only as its placeholder: its
    # content cannot be carried, so the pane keeps it and waits for its reset.
    if [[ $carry == *"[Pasted text #"* || $carry == *"[Image #"* ]]; then
      flog WARN "a pasted block cannot be carried to the other account; the pane waits for its reset" event=fleet.limit.paste_not_carried pane="$p" text="$carry"
    elif [[ -z $typed || -n $carry ]]; then
      if (( orch )); then
        STAMP_KIND=prompt spawn "$p" limit "$name$US$orch$US$cfg$US$other" heph_move "$p" "$other" "stopped at a usage limit on one account, and moves to the other, which has room" "$carry"
        return
      fi
      # No slot on the other account (cap_spawn logs it): the pane waits for its own reset.
      STAMP_KIND=prompt cap_spawn "$other" "$p" limit "$name$US$orch$US$cfg$US$other" fresh "$p" "$name" "$brief" "stopped at a usage limit on one account, and you continue on the other, which has room" "$other" "$carry"
      return
    fi
  fi

  (( NOW >= due[$p] || switched )) || return
  # AJ's line changed since the last pass: he may still be typing it.
  (( fresh_typing )) && return

  if [[ -n $typed ]]; then
    # AJ's own line is his call: it goes out over the cap too, logged.
    [[ -n $reg ]] && ! cap_take "$cfg" "$name" "$p" &&
      flog WARN "AJ's line goes out over the worker cap" event=fleet.cap.exceeded pane="$p" name="$name" said="$(cap_said "$cfg")"
    got=$(pane_locked "$p" submit "$p" "$typed") || got="no: another typer held the pane"
    flog INFO "resumed: sent what AJ typed" event=fleet.limit.resumed pane="$p" account="${ACTIVE:-unknown}" switched="$switched" started="$got" text="${typed:0:200}"
  elif [[ ${note[$p]:-} == "[Pasted text #"* ]] && { split_screen "$s"; ! grep -qF -- "❯ ${note[$p]}" <<<"$ABOVE"; }; then
    flog WARN "a pasted block left the prompt unsent and cannot be typed again; resuming without it" event=fleet.limit.paste_lost pane="$p" text="${note[$p]}"
    unset "note[$p]"
    return
  elif [[ -n ${note[$p]:-} ]] && ! sent_already "$s" "${note[$p]}"; then
    # Typed, then gone from the prompt without being sent (not in the
    # transcript above it): type it again. AJ's line, so over the cap too, logged.
    [[ -n $reg ]] && ! cap_take "$cfg" "$name" "$p" &&
      flog WARN "AJ's line goes out over the worker cap" event=fleet.cap.exceeded pane="$p" name="$name" said="$(cap_said "$cfg")"
    f=$(mktemp) got=not-delivered
    printf '%s' "${note[$p]}" >"$f" && got=$(deliver "$p" "$f")
    rm -f -- "${f:?}"
    flog WARN "resumed: AJ's line had left the prompt unsent, so it was typed again" event=fleet.limit.resumed pane="$p" account="${ACTIVE:-unknown}" switched="$switched" delivered="$got" text="${note[$p]:0:200}"
  else
    # Past an hour idle a registered pane starts fresh from its brief; a pane
    # that no longer runs its registered session (2) is resumed in place instead.
    if [[ -n $reg && -z ${fresh_failed[$p]:-} ]] && idle=$((NOW - $(stopped_at "$p" "$ps"))) && (( idle >= FRESH_AFTER_S )); then
      # The folder the slot is reserved on is the one the launch lands on.
      local to
      to=$(cap_best_account "$NOW" "$name" "$p")
      cap_spawn "$to" "$p" idle "$name$US$((idle / 60))$US$to$US" fresh "$p" "$name" "$brief" "" "$to"
      return
    fi
    # The worker cap: a parked worker resumes only into a free slot, and
    # those due before it in priority order count against it (cap_check), so the
    # queue's head goes first whatever order the panes are visited in; else it
    # waits, parked, for the next pass.
    if [[ -n $reg ]] && ! cap_take "$cfg" "$name" "$p"; then
      cap_wait "$p" "$cfg" resume
      return
    fi
    unset "fresh_failed[$p]"
    got=$(pane_locked "$p" resume_typed "$p") || got="no: another typer held the pane"
    flog INFO "resumed with the continue message" event=fleet.limit.resumed pane="$p" account="${ACTIVE:-unknown}" switched="$switched" started="$got"
  fi
  last[$p]=$NOW
  forget "$p"
}

# The account logged in at each config folder, for this pass.
declare -A ACCT_ID
accounts() {
  local dir id
  ACCT_ID=()
  for dir in $FLEET_ACCOUNTS; do
    id=$(account_of "$dir") && ACCT_ID[$dir]=$id
  done
}

# An account switch (a /login in the default folder, the orchestrator's) ends
# with `fleet doctor`, once the panes have had DOCTOR_AFTER_S to settle.
doctor_after_switch() {
  # The default folder's login only: a pass that cannot read it says nothing.
  local now_acct=${ACCT_ID[$FLEET_DEFAULT_CONFIG]:-}
  [[ -n $now_acct ]] || now_acct=$PREV_ACCT
  if [[ -n $now_acct && -n $PREV_ACCT && $now_acct != "$PREV_ACCT" ]]; then
    DOCTOR_DUE=$((NOW + DOCTOR_AFTER_S))
    flog INFO "account switch seen; fleet doctor follows" event=fleet.account.switched from="$PREV_ACCT" to="$now_acct"
  fi
  PREV_ACCT=$now_acct
  if (( DOCTOR_DUE && NOW >= DOCTOR_DUE )); then
    DOCTOR_DUE=0
    if bash "$DOCTOR" >/dev/null 2>&1; then
      flog INFO "fleet doctor after the account switch: healthy" event=fleet.account.checked
    else
      flog ERROR "fleet doctor after the account switch found a failure (fleet doctor for the list)" event=fleet.account.check_failed
    fi
  fi
}
# Playwright MCP browsers whose MCP server is gone: TERM, then KILL at a
# pass FLEET_BROWSER_GRACE_S or more later, each logged; never AJ's own Chrome
# or Edge (hooks/klepsydra-browser.sh matches only the MCP profile folders).
# FLEET_BROWSERS=0 (the suite) leaves the host's browsers alone.
BROWSER=${FLEET_BROWSER_SCRIPT:-${here%/fleet}/hooks/klepsydra-browser.sh}
FLEET_HOOK=${FLEET_HOOK:-${here%/fleet}/hooks/klepsydra-fleet.sh}
mark_gone_pass() {
  [[ -f $FLEET_HOOK ]] || return 0
  KLEPSYDRA_DIR="$KLEPSYDRA_DIR" KLEPSYDRA_PROC="${FLEET_PROC:-/proc}" KLEPSYDRA_NOW="$NOW" \
    bash "$FLEET_HOOK" mark-gone </dev/null 2>/dev/null
}
reap_browsers() {
  [[ ${FLEET_BROWSERS:-1} == 0 ]] && return 0
  local what pid dir after
  while IFS=$'\t' read -r what pid dir after; do
    case $what in
      term) flog INFO "an orphaned MCP browser (its MCP server is gone) was sent TERM" event=fleet.browser.stopped pid="$pid" profile="$dir" ;;
      kill) flog WARN "an orphaned MCP browser outlived TERM and was sent KILL" event=fleet.browser.killed pid="$pid" profile="$dir" after_s="$after" ;;
      closed) flog INFO "an orphaned MCP browser closed" event=fleet.browser.closed pid="$pid" after_s="$after" ;;
    esac
  done < <(KLEPSYDRA_PROC="${FLEET_PROC:-/proc}" KLEPSYDRA_NOW="$NOW" KLEPSYDRA_BROWSER_GRACE_S="$FLEET_BROWSER_GRACE_S" \
    bash "$BROWSER" --reap "$FLEET_STATE/browsers-reaped" 2>/dev/null </dev/null)
  # Each live session's browser mark in step with the open browsers.
  # Its session files carry the distro the hook saw: the unit passes WSL_DISTRO_NAME (install.sh).
  KLEPSYDRA_DIR="$KLEPSYDRA_DIR" KLEPSYDRA_PROC="${FLEET_PROC:-/proc}" KLEPSYDRA_NOW="$NOW" bash "$BROWSER" --sync </dev/null 2>/dev/null
}
# PANES in the worker cap's priority order (cap.conf's order lines, then
# panes.tsv's), then the panes no row names, each group as tmux lists it.
by_priority() { # PANES...
  local p n i=0
  cap_ranks
  for p in "$@"; do
    n=$(reg_field "$p" 2)
    printf '%s\t%s\t%s\n' "$(if [[ -n $n ]]; then cap_rank "$n"; else echo 999999; fi)" "$((i++))" "$p"
  done | sort -n -k1,1 -k2,2 | cut -f3
}
PREV_ACCT="" DOCTOR_DUE=0 HEPH_DOUBT=""
# The last pass's summary, from resume.beat: a --once run or a restart logs
# only a change.
PASS_SEEN=$(head -1 "$FLEET_STATE/resume.beat" 2>/dev/null | sed 's/ at=.*//')
PASS_LIMITED=()

pass() {
  NOW=$(clock) ACTIVE=$(active_account) ORCH=$(orchestrator) OSID=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
  accounts
  # keryx follows Settings' Voices mode once it changes; a manual
  # `keryx off` between changes is left alone.
  [[ ${FLEET_VOICES:-1} == 0 ]] || bash "$here/voices.sh" --if-changed >/dev/null 2>&1 </dev/null
  reap
  mark_gone_pass
  local p panes seen SESSION_ROWS
  # One read of every session file for the whole pass: one() asks it per pane.
  # shellcheck disable=SC2034 # read by fleet_sessions_tsv
  SESSION_ROWS=$(fleet_sessions_tsv)
  PASS_LIMITED=()
  panes=$(fleet_panes)
  # Highest priority first: a worker that spills to the other account
  # takes its slot before a lower one does.
  # Stopped (fleet stop --all), asked before each pane: none is typed into, resumed or moved.
  # shellcheck disable=SC2086 # one pane id a word
  for p in $(by_priority $panes); do fleet_stopped && break; one "$p"; done
  fleet_stopped || FLEET_SEND_WAIT=5 kept_flush
  reap_browsers
  doctor_after_switch
  save_state
  # What the pass saw, written whole each pass for `fleet doctor`, and logged
  # when it changes, so a service that stops seeing limits shows.
  seen="panes=$(wc -w <<<"$panes") limited=${#PASS_LIMITED[@]} limited_panes=${PASS_LIMITED[*]}"
  printf '%s at=%s\n' "$seen" "$NOW" >"$FLEET_STATE/resume.beat.$$" && mv -f -- "$FLEET_STATE/resume.beat.$$" "$FLEET_STATE/resume.beat"
  if [[ $seen != "$PASS_SEEN" ]]; then
    flog INFO "pass" event=fleet.resume.pass panes="$(tr '\n' ' ' <<<"$panes" | sed 's/ $//')" limited="${PASS_LIMITED[*]}" limited_count="${#PASS_LIMITED[@]}"
    PASS_SEEN=$seen
  fi
}

[[ ${BASH_SOURCE[0]} != "$0" ]] && return 0 2>/dev/null || true

load_state
NOW=$(clock)
accounts
if [[ ${1:-} == --once ]]; then
  reap_left
  pass
  # One pass's moves end with it: their results are applied and saved.
  if (( ${#job[@]} )); then
    reap_all
    save_state
  fi
  exit 0
fi
flog INFO "resume service started" event=fleet.resume.started poll_s="$POLL_S" fresh_after_s="$FRESH_AFTER_S" socket="$FLEET_SOCK"
reap_left
while :; do
  pass
  sleep "$POLL_S"
done
