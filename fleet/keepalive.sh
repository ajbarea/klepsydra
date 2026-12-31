#!/usr/bin/env bash
# keepalive.sh [on | off | status | --doctor] (`fleet keepalive`): keep the
# fleet working while any engine has room (#661), run every 10 minutes by
# fleet-keepalive.timer, with no model involved. One pass:
#   - the orchestrator, read as `fleet recover --dry-run` reads him: gone (pane
#     or session; a clean /exit too, so `fleet keepalive off` first to stop him
#     on purpose) with room left: fleet recover, at most once per
#     FLEET_KEEPALIVE_RECOVER_GAP_S (a new boot lifts that), never while another recover runs or
#     tmux-watch's is pending, nor on a machine with no orchestrator on record;
#     one that leaves anyone NOT STARTED is logged as a failure, and none runs
#     while a worker still runs with its file gone. Alive outside the fleet's
#     tmux: nothing is done. Unclear or held off: the doctor warns, and after
#     2 x WAIT_S one line goes under Needs you; keepalive's second recover in one
#     trouble span (he went down again after the first) tells at once. After a
#     recover he is looked at again, so the line says what is true: down, or back
#     after going down so many times. The first pass that sees him alive takes
#     "down" away; "went down twice, now back" goes once he has stayed up. Still
#     running in his own pane with his file gone: alive, so nudged as usual.
#   - a worker running (a live fleet session other than the orchestrator's,
#     working or waiting on AJ and written within the hour, no finished agent's;
#     a headless job; a delegate run), or the orchestrator at work himself (a
#     turn, or a subagent of his): nothing to do
#   - no room on any engine: log "all usage spent" with each engine's reset, and
#     act again at the earliest reset or within FLEET_KEEPALIVE_QUIET_UNKNOWN_S
#     (every pass still reads the allowances, so Copilot's gauge reading stays current)
#   - no open work (queue.md's 📋 items under Now, Running now and Next, PRs
#     waiting for review, open issues labelled FLEET_KEEPALIVE_LABEL): quiet
#   - an engine fleet doctor finds dead (signed out, or its model gone with no
#     fallback): one line under Needs you, its room no room, until it is well
#   - else a miss: `fleet send` the orchestrator "keepalive: N items open, room on
#     <engines>, nothing running: pick up next", under fleet schedule's tick lock
#     and never while his rotation is due (#444). A nudge is answered by an
#     outcome: a worker starts (the next idle pass then starts a new cycle), or
#     queue and review work falls (the next nudge comes FLEET_KEEPALIVE_WAIT_S,
#     20 min, later). His own work puts the next step back that long; a prompt
#     that reaches him does so once per nudge. Unanswered, it is sent
#     again after that long, and as long after the second, one line
#     goes under Needs you in AJ's needs-you.md (ci_watch's model-free notify
#     path), dropped once the miss ends (a worker runs, an answer, no room or no
#     work, a new orchestrator).
# Every idle span (no room, no work, or a miss) over FLEET_KEEPALIVE_SPAN_S
# (15 min) is logged with its reason, once when it passes that and once when it
# ends. `off` pauses it (keepalive.off), `on` resumes it and ends a quiet,
# `status` prints its state, and --doctor prints fleet doctor's line
# ("ok|warn|FAIL<TAB>detail").
set -u
FLEET_TARGET=fleet::keepalive
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
now=${FLEET_NOW:-$(date +%s)}
STATE_F=$FLEET_STATE/keepalive.state
OFF_F=$FLEET_STATE/keepalive.off
SEND=${FLEET_SEND_CMD:-$here/send.sh}
RECOVER=${FLEET_RECOVER:-$here/recover.sh}
PENDING=$FLEET_STATE/tmux-recover.pending # tmux-watch's recover not yet done
NEEDS_YOU=${FLEET_NEEDS_YOU:-$FLEET_BRIEFING/needs-you.md}
GH=${FLEET_GH:-gh}
LABEL=${FLEET_KEEPALIVE_LABEL:-fleet}
# Every numeric setting goes through num_env. A refused one is kept in KA_BAD
# (its default used meanwhile): a pass then stops, and fleet doctor's line
# names it, while on, off and status still work.
KA_BAD=""
knob() { # NAME VAR DEFAULT MIN MAX
  local out
  if out=$(num_env "${@:2}" 2>&1); then printf -v "$1" '%s' "$out"
  else printf -v "$1" '%s' "$3"; out=${out%%$'\n'*}; KA_BAD+="${out#error: }; "; fi
}
knob WAIT_S FLEET_KEEPALIVE_WAIT_S 1200 60 86400
knob SPAN_S FLEET_KEEPALIVE_SPAN_S 900 60 86400
knob TROUBLE_GAP_S FLEET_KEEPALIVE_TROUBLE_GAP_S 4200 60 604800 # passes further apart (the PC off) end a trouble span
knob RECOVER_GAP_S FLEET_KEEPALIVE_RECOVER_GAP_S 1800 60 86400
knob QUIET_UNKNOWN_S FLEET_KEEPALIVE_QUIET_UNKNOWN_S 3600 60 86400 # all spent with no reset known
knob STALE_S FLEET_KEEPALIVE_STALE_S 1500 60 86400                 # doctor: a run older than this warns
knob BUSY_STALE_S FLEET_KEEPALIVE_BUSY_STALE_S 3600 60 86400       # a turn not written for this long is no turn
knob LOCK_S FLEET_KEEPALIVE_LOCK_S 60 1 600                        # the longest a nudge waits for the tick lock
# lib.sh's shared room settings, which keepalive computes with.
knob FLEET_ROOM_PCT FLEET_ROOM_PCT 90 1 100
# Checked as set (lib.sh already put 5 in place of one it cannot read).
FLEET_WEEK_RESERVE_PCT=$FLEET_WEEK_RESERVE_RAW
knob FLEET_WEEK_RESERVE_PCT FLEET_WEEK_RESERVE_PCT 5 0 99
KA_BAD=${KA_BAD%; }
HEALTH=${FLEET_HEALTH:-$KLEPSYDRA_DIR/fleet-health.json} # fleet doctor's report, every 5 min
SYSTEMCTL=${FLEET_SYSTEMCTL:-systemctl}
MARK="<!-- keepalive -->"
ORCH_MARK="<!-- keepalive:orchestrator -->"

# The state, one KEY=VALUE a line; only these keys are read, never evaluated.
KEYS=(last_run last_result quiet_until recover_at idle_since idle_reason idle_logged nudges nudged_at nudged_first nudged_sid nudged_work postponed pushed dead_told orch_bad_since orch_seen orch_recovers orch_told orch_down orch_watch boot span_reason span_start span_end)
declare -A S=()
load() {
  local k v
  [[ -f $STATE_F ]] || return 0
  while IFS='=' read -r k v; do
    [[ " ${KEYS[*]} " == *" $k "* ]] && S[$k]=$v
  done <"$STATE_F"
}
num() { [[ ${S[$1]:-} =~ ^[0-9]+$ ]] && echo "${S[$1]}" || echo 0; } # KEY: its value, 0 unless a number
FILE_GONE="" TROUBLE="" WATCH="" KEEP_RUN=""
BOOT=$(cat "${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}" 2>/dev/null)
save() { # RESULT (KEEP_RUN=1: not a pass, so last_run and boot stay)
  local k
  [[ -n $KEEP_RUN ]] || S[last_run]=$now S[boot]=$BOOT
  S[last_result]=${1//[$'\n=']/ }${FILE_GONE:+ (his session file gone)}
  S[orch_down]=$TROUBLE # set only by orch_trouble's own save: the doctor's "down"
  # Whether this pass watched the orchestrator's trouble (it was down and acted on,
  # a recover ran, or he was up within the hour after one): the trouble clock
  # runs on only across passes that did (see after load).
  S[orch_watch]=${WATCH:-$TROUBLE}
  mkdir -p -- "$FLEET_STATE" || return 1
  for k in "${KEYS[@]}"; do printf '%s=%s\n' "$k" "${S[$k]:-}"; done >"$STATE_F.$$" && mv -f -- "$STATE_F.$$" "$STATE_F"
}
hm() { date -d "@$1" +%H:%M 2>/dev/null || echo "$1"; } # EPOCH
when() { date -d "@$1" '+%a %m-%d %H:%M' 2>/dev/null || echo "$1"; } # EPOCH

# --- the doctor's line, from the state alone (no accounts read, no network) ---
doctor_line() {
  local st=ok d span="" age
  load
  if $SYSTEMCTL --user is-active --quiet fleet-keepalive.timer 2>/dev/null; then
    d="timer active"
  else
    st=FAIL d="timer not active: fleet install, then fleet cutover"
  fi
  if [[ -e $OFF_F ]]; then
    d+="; paused since $(when "$(stat -c %Y -- "$OFF_F")") (fleet keepalive on)"
    # A pause forgotten for half a day shows on the wall.
    (( now - $(stat -c %Y -- "$OFF_F") > 43200 )) && [[ $st == ok ]] && st=warn
  elif (( $(num last_run) == 0 )); then
    d+="; no run yet"
  else
    age=$(( (now - $(num last_run)) / 60 ))
    d+="; last run ${age} min ago: ${S[last_result]:-?}"
    (( now - $(num last_run) > STALE_S )) && [[ $st == ok ]] && st=warn
  fi
  # An orchestrator down that keepalive cannot bring back shows on the wall: the
  # last pass was one of orch_trouble's (not a pause, a pass that saw him, a recover).
  if (( $(num orch_bad_since) )) && [[ ${S[orch_down]:-} == 1 ]]; then
    [[ $st == ok ]] && st=warn
    d+="; orchestrator down since $(hm "$(num orch_bad_since)")"
  fi
  if [[ -n ${S[idle_reason]:-} && $(num idle_since) -gt 0 ]]; then
    span="idle since $(hm "$(num idle_since)") ($(( (now - $(num idle_since)) / 60 )) min, ${S[idle_reason]})"
  fi
  if [[ -n ${S[span_reason]:-} ]]; then
    span+="${span:+; }last idle span $(hm "$(num span_start)")-$(hm "$(num span_end)") ($(( ($(num span_end) - $(num span_start)) / 60 )) min, ${S[span_reason]})"
  fi
  printf '%s\t%s%s\n' "$st" "$d" "${span:+; $span}"
}

USAGE="usage: fleet keepalive [on | off | status]   (no argument: one pass, as the timer runs it)"
# Every argument before anything else: help prints and exits 0, an unknown
# flag is refused naming it, and nothing is changed either way.
for a in "$@"; do
  case $a in
    -h | --help) printf '%s\n' "$USAGE"; sed -n '2,/^set -u/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
    --doctor) ;;
    -*) fleet_unknown_opt "$a" "$USAGE" ;;
  esac
done
(( $# <= 1 )) || { err "$USAGE"; exit 2; }
if [[ -n $KA_BAD ]]; then
  case ${1:-} in
    --doctor) printf 'FAIL\tkeepalive: %s\n' "$KA_BAD"; exit 0 ;;
    '') err "$KA_BAD"; exit 2 ;;
    *) err "$KA_BAD (on, off and status work meanwhile)" ;;
  esac
fi
case ${1:-} in
  --doctor) doctor_line; exit 0 ;;
  off | on) # Under the pass lock, so a pass running now finishes first.
    mkdir -p -- "$FLEET_STATE" || exit 1
    exec 9>>"$FLEET_STATE/.keepalive.lock"
    flock -w 120 9 || { err "a keepalive pass held its lock for 2 min; try again"; exit 1; }
    if [[ $1 == off ]]; then : >"$OFF_F" && flog INFO "keepalive paused" event=fleet.keepalive.paused && echo "keepalive paused: fleet keepalive on resumes it"; exit; fi
    # on also ends an all-spent quiet: AJ may have just added room. It is no pass:
    # the span, its watch, the doctor's flag and the last pass's time stay as they were.
    rm -f -- "${OFF_F:?}" && load && S[quiet_until]="" && WATCH=${S[orch_watch]:-} TROUBLE=${S[orch_down]:-} KEEP_RUN=1 save "resumed" &&
      flog INFO "keepalive resumed" event=fleet.keepalive.resumed && echo "keepalive resumed"; exit ;;
  status) [[ -e $OFF_F ]] && echo "paused (fleet keepalive on resumes it)"; load; for k in "${KEYS[@]}"; do [[ -n ${S[$k]:-} ]] && echo "$k=${S[$k]}"; done; exit 0 ;;
  '') ;;
  *) err "$USAGE"; exit 2 ;;
esac

# --- idle spans: close_span first, an early exit below may need it ---
close_span() { # [END]: end the open idle span (at END, now by default), logging it when it ran past SPAN_S
  local since reason mins end=${1:-$now}
  since=$(num idle_since) reason=${S[idle_reason]:-}
  (( since )) || return 0
  mins=$(( (end - since) / 60 ))
  if (( end - since > SPAN_S )); then
    flog WARN "idle span ended" event=fleet.keepalive.idle_ended reason="$reason" since="$(when "$since")" minutes="$mins"
    S[span_reason]=$reason S[span_start]=$since S[span_end]=$end
  fi
  S[idle_since]="" S[idle_reason]="" S[idle_logged]=""
}
# One pass at a time: a recover can outlast the timer's period. flock -o holds
# the lock in flock itself, so nothing the pass starts (a reader that outlives
# its timeout, a tmux server a recover starts) can keep it after the pass.
mkdir -p -- "$FLEET_STATE"
if [[ ${KEEPALIVE_LOCKED:-} != "$FLEET_STATE" ]]; then
  KEEPALIVE_LOCKED=$FLEET_STATE exec flock -n -E 0 -o "$FLEET_STATE/.keepalive.lock" bash "$0"
fi
load
# The orchestrator's trouble span runs only across adjacent passes that watched
# it: after one that did not (a pause, a quiet, no room, a pass that saw him well),
# a gap longer than TROUBLE_GAP_S, or a new boot (the PC off or restarted), it starts again at the next
# pass that finds him down, which dates it truly.
# A gap or a new boot also ends an open idle span at the last pass (a night the PC
# slept is no orchestrator's miss), and a new boot forgets keepalive's last
# recover (that session is gone with it; the gap between recovers is no bar now).
ASLEEP=""
(( now - $(num last_run) > TROUBLE_GAP_S )) && ASLEEP=1
[[ ${S[boot]:-} != "$BOOT" ]] && ASLEEP=1 S[recover_at]=""
if [[ ${S[orch_watch]:-} != 1 || -n $ASLEEP ]]; then
  S[orch_bad_since]="" S[orch_recovers]=""
fi
# Before any early exit (a paused pass would save over the sleep's last_run).
[[ -n $ASLEEP ]] && close_span "$(num last_run)"
if [[ -e $OFF_F ]]; then save "paused"; exit 0; fi

# --- idle spans ---
reset_cycle() { # a miss's nudges start again at the next miss; its needs-you line goes
  S[nudges]="" S[nudged_at]="" S[nudged_first]="" S[nudged_sid]="" S[nudged_work]="" S[postponed]=""
  # A line that could not be dropped stays on record, so the next pass tries again.
  (( $(num pushed) )) && ! needs_you drop && return
  S[pushed]=""
}
idle() { # REASON: this pass found the fleet idle for REASON
  if [[ ${S[idle_reason]:-} != "$1" ]]; then
    close_span
    S[idle_since]=$now S[idle_reason]=$1
  fi
  [[ $1 == miss ]] || reset_cycle
  if (( now - $(num idle_since) > SPAN_S )) && [[ -z ${S[idle_logged]:-} ]]; then
    flog WARN "idle span over $((SPAN_S / 60)) min" event=fleet.keepalive.idle_long reason="$1" since="$(when "$(num idle_since)")" minutes="$(( (now - $(num idle_since)) / 60 ))"
    S[idle_logged]=1
  fi
}

# --- inputs ---
# Every allowance, once a pass and only when asked: FLEET_KEEPALIVE_ACCOUNTS is a
# file holding fleet accounts --json's answer (the tests').
ACC="" acc_read=0
accounts() {
  (( acc_read )) && return
  acc_read=1
  if [[ -n ${FLEET_KEEPALIVE_ACCOUNTS:-} ]]; then ACC=$(cat -- "$FLEET_KEEPALIVE_ACCOUNTS" 2>/dev/null)
  else ACC=$(bash "$here/accounts.sh" --json 2>/dev/null); fi
  jq -e 'type == "array"' >/dev/null 2>&1 <<<"$ACC" || ACC=""
}
# Each engine as "NAME<TAB>ROOM<TAB>RESET": ROOM 1 when it has room to work, ?
# when its reading cannot say (a Claude folder whose room is unknown),
# (lib.sh's id_has_room: its five-hour window under FLEET_ROOM_PCT used, more of
# its week left than FLEET_WEEK_RESERVE_PCT; every other window under
# FLEET_ROOM_PCT used), RESET when the windows that stop it reset ("-": unknown).
# Two records with one name (two folders of one account) have room when either
# says so. Copilot's room is its copilot record's alone (fleet accounts: a
# refusal, its allowance or GitHub's quota API), never a reading's (#849), and is
# no room when spent or unknown: a lane nobody can read is no lane to route work
# to. The API credit and Duet's are left out: nothing here starts work on either.
# shellcheck disable=SC2016 # jq's own $vars
ENGINES_JQ='
def name: if .source == "claude" then .label
  elif .source == "copilot" or (.account // "" | startswith("copilot")) then "Copilot"
  elif (.account // "" | startswith("agy")) then "agy" else (.label // .account) end;
def latest(rs): if rs == [] then null elif any(rs[]; . == null) then null else (rs | max) end;
[.[] |
  if .source == "claude" and .login_expired == true then {name: "\(.dir) (login expired)", room: false, reset: null}
  elif .source == "claude" and ((.five_hour_room | type) != "number" or (.weekly_room | type) != "number") then
    {name: name, room: null, reset: null}
  elif .source == "claude" then
    {name: name, room: (.five_hour_room > $thr and .weekly_room > $wk),
     reset: latest([(if .five_hour_room <= $thr then .five_hour_resets_at else empty end),
                    (if .weekly_room <= $wk then .weekly_resets_at else empty end)])}
  elif .source == "reading" and name != "Copilot" and (.windows | type) == "object" and (.windows | length) > 0 then
    (.resets_at // {}) as $at
    | {name: name, room: all(.windows[]; . > $thr),
       reset: latest([.windows | to_entries[] | select(.value <= $thr) | $at[.key]])}
  elif .source == "copilot" then
    {name: name, room: ((.room_pct | type) == "number" and .room_pct > 0),
     reset: (if (.room_pct | type) == "number" then (.resets_at | fromdateiso8601? // null) else null end)}
  else empty end]
| group_by(.name) | map({name: .[0].name,
    room: (if any(.[]; .room == true) then true elif any(.[]; .room == null) then null else false end),
    reset: (if any(.[]; .room != false) then null else latest(map(.reset)) end)})
| .[] | "\(.name)\t\(if .room == true then 1 elif .room == null then "?" else 0 end)\t\(.reset // "-")"'
ENG="" eng_read=0
engines() {
  (( eng_read )) && return
  eng_read=1 ENG=""
  accounts
  [[ -n $ACC ]] || return 0
  ENG=$(jq -r --argjson thr "$((100 - FLEET_ROOM_PCT))" --argjson wk "$FLEET_WEEK_RESERVE_PCT" "$ENGINES_JQ" <<<"$ACC" 2>/dev/null)
}
# Engines fleet doctor's report finds dead, into DEAD as "NAME<TAB>WHY" lines:
# an engine or model check that is not ok and says so in ENGINE_DEAD_RE's words
# (signed out, or a model gone with nothing to fall back on). Fails when the
# report is older than 30 min, missing or unreadable: unknown, not well. One whose warning is put off
# (fleet doctor put-off, an ok line) is as dead as before.
DEAD=""
dead_engines() {
  local at
  DEAD=""
  # Its own time (WSL's clock), not the file's (Windows', which drifts after a sleep).
  # Nor one of a run that was cut short: an engine it did not come to is not well.
  at=$(jq -r 'if (.checks | type) == "array" and .cut != true then (.observed_at | numbers | floor) else empty end' "$HEALTH" 2>/dev/null)
  [[ $at =~ ^[0-9]+$ ]] && (( now - at <= 1800 )) || return 1
  DEAD=$(jq -r --arg re "$ENGINE_DEAD_RE" '.checks[] | select((.check | test("^(engine|model) (agy|copilot)$"))
      and (.status != "ok" or (.detail | startswith("put off until ")))
      and (.detail | sub("^put off until .*?\\): "; "") | test($re))) |
    "\(.check | split(" ")[1] | if . == "copilot" then "Copilot" else . end)\t\(.detail // "" | gsub("[\t\n]"; " "))"' "$HEALTH" 2>/dev/null) || { DEAD=""; return 1; }
  # One it could not look at stays as it was told.
  local e
  for e in ${S[dead_told]:-}; do
    [[ $'\n'$DEAD != *$'\n'"$e"$'\t'* ]] || continue
    ! jq -e --arg e "${e,,}" 'any(.checks[]; (.check == "engine \($e)" or .check == "model \($e)") and ((.detail // "") | startswith("unknown:")))' "$HEALTH" >/dev/null 2>&1 ||
      DEAD+=${DEAD:+$'\n'}$e$'\tunknown'
  done
}
# A dead engine is an event: one line under Needs you for each,
# dropped once the doctor finds it well again; its room is no room meanwhile.
engine_events() {
  local name why told=" ${S[dead_told]:-} " now_dead=" " e
  # Unknown changes nothing: the engines told dead stay so, their lines stay.
  if ! dead_engines; then
    DEAD=$(for e in $told; do printf '%s\tunknown\n' "$e"; done)
    return 0
  fi
  while IFS=$'\t' read -r name why; do
    [[ -n $name ]] || continue
    now_dead+="$name "
    [[ $told == *" $name "* ]] && continue
    # Once: a line that could not be written is logged, not tried every pass.
    w=yes; needs_you add "- 🔴 **$name is dead**: $why. Work routed to it fails until it is fixed (fleet doctor)." "<!-- keepalive:$name -->" || w=no
    told+="$name "
    flog ERROR "keepalive: an engine is dead; AJ told" event=fleet.keepalive.engine_dead engine="$name" why="$why" written="$w"
  done <<<"$DEAD"
  for e in $told; do
    [[ $now_dead == *" $e "* ]] && continue
    needs_you drop "<!-- keepalive:$e -->" && { told=${told/ $e / }; flog INFO "keepalive: an engine is well again" event=fleet.keepalive.engine_well engine="$e"; }
  done
  told=$(xargs <<<"$told")
  S[dead_told]=$told
}

# ROOM: the engines with room, comma-separated; "unread" when fleet accounts gave
# no answer or no engine in it could be read (never read as spent); empty when
# none has room. Not in a subshell: ENG is read again after it.
ROOM=""
room_on() {
  engines
  if [[ -z $ACC || -z $ENG ]]; then ROOM=unread; return; fi
  # A dead engine's room is none (engine_events read DEAD this pass).
  ROOM=$(awk -F'\t' -v dead="$(cut -f1 <<<"$DEAD" | paste -sd' ')" 'BEGIN { split(dead, d, " "); for (k in d) x[d[k]] = 1 }
    $2 == 1 && !($1 in x) { printf "%s%s", (n++ ? ", " : ""), $1 }' <<<"$ENG")
  # None with room, but one that cannot say: unread, never spent.
  [[ -z $ROOM ]] && awk -F'\t' '$2 == "?" { f = 1 } END { exit !f }' <<<"$ENG" && ROOM=unread
  return 0
}

# Open work: queue.md's 📋 items under Now, Running now and Next, the PRs
# waiting for review (fleet accounts' review record), then, only when both are
# none, the open issues labelled LABEL across the owner's repos. Prints the total
# and the queue and review part ("? ?" when the search, or the lookup of whose
# repos, cannot answer: unknown work is neither none nor some).
work_count() {
  local q=0 r=0 i=0 user
  if [[ -f $FLEET_QUEUE_MD ]]; then
    q=$(awk "$QUEUE_LANE_AWK"'
      /^## / { l = lane($0); s = (l == "now" || l == "running now" || l == "next") } s && /^[[:space:]]*- 📋/ { n++ } END { print n + 0 }' "$FLEET_QUEUE_MD")
  fi
  accounts
  # The review queue unread (no accounts answer, or its own reader failed): its
  # count is unknown. With queue items the work is still some; with none, unknown.
  [[ -n $ACC ]] && r=$(jq -r 'first(.[] | select(.source == "review") | .count | numbers) // "?"' <<<"$ACC" 2>/dev/null)
  if [[ ! $r =~ ^[0-9]+$ ]]; then
    (( q > 0 )) && { echo "$q ?"; return; }
    echo "? ?"; return
  fi
  if (( q + r == 0 )); then
    user=${FLEET_GITHUB_USER:-$(timeout 5 "$GH" config get -h github.com user 2>/dev/null)}
    [[ $user =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]] || { echo "? ?"; return; }
    i=$(timeout 15 "$GH" search issues --owner "$user" --label "$LABEL" --state open --limit 100 --json number --jq length 2>/dev/null)
    [[ $i =~ ^[0-9]+$ ]] || { echo "? ?"; return; }
  fi
  echo "$(( q + r + i )) $(( q + r ))"
}

# The orchestrator's pane and live session (OPANE, OSID) and ORCH, as fleet
# recover itself reads them (its --dry-run verdict, so the two never disagree):
# alive (a pane on the fleet's tmux), outside (alive, not on the fleet's tmux),
# unsure (live sessions that are no agent's and none on record as Heph), dead
# (recover would start or recover him), unread (no verdict), or none (no
# orchestrator on record here). Its log is not ours: a dry run every pass.
OPANE="" OSID="" ORCH="" LIVE="" OREC=""
# fleet recover, never as the caller's pane (run by hand inside the fleet's tmux,
# recover would take the caller for Heph), nor on the lock's fd (a tmux server it
# starts would hold that for good). The dry run and the real one both.
recover_run() { # SCRIPT [ARG...]
  local -a c=(env -u CLAUDECODE -u TMUX -u TMUX_PANE -u KEEPALIVE_LOCKED bash "$@")
  if [[ -n $TICK_FD ]]; then "${c[@]}" </dev/null {TICK_FD}>&-; else "${c[@]}" </dev/null; fi
}
# fleet schedule's tick lock, which a move of the orchestrator holds from
# before his old pane closes until his new records are written: a nudge, and a
# recover, are decided under it, so neither acts on a half-done move. Taken
# once a pass; fails when not had in LOCK_S. What runs under it gets the fd
# closed ({TICK_FD}>&-), so nothing it leaves running holds the lock.
TICK_FD=""
tick_lock() {
  local fd
  [[ -n $TICK_FD ]] && return 0
  exec {fd}>>"$FLEET_STATE/.schedule-tick.lock"
  flock -w "$LOCK_S" "$fd" || { exec {fd}>&-; return 1; }
  TICK_FD=$fd
}
orch_state() {
  local line rec
  OPANE=$(orchestrator) OSID="" ORCH=none
  rec=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
  OREC="$OPANE $rec" # the records as this pass read them, compared again before a nudge
  [[ $OPANE =~ ^%[0-9]+$ || $rec =~ $UUID_RE ]] || return 0
  LIVE=$(live_fleet_sessions) # every live session, read once a pass (workers reads it too)
  line=$(FLEET_LOG=/dev/null recover_run "$here/recover.sh" --dry-run 2>/dev/null |
    grep -E '^(running|would recover|would start|not recovered): orchestrator ' | head -n 1)
  case $line in
    "running: orchestrator (%"*")")
      OPANE=${line#*(} OPANE=${OPANE%)}
      # One live session in his pane; two after a /clear not yet marked ended: the recorded one.
      OSID=$(awk -F'\t' -v p="$OPANE" -v r="$rec" '$1 == p && $3 == 1 { s[++n] = $2; if ($2 == r) m = $2 }
        END { if (n == 1) print s[1]; else if (m != "") print m; else exit 1 }' <<<"$LIVE") && ORCH=alive || ORCH=unread ;;
    "running: orchestrator (session "*) ORCH=outside ;;
    "not recovered: orchestrator "*) ORCH=unsure ;;
    "would "*) ORCH=dead ;;
    *) ORCH=unread ;;
  esac
}
# The running workers, one name a line: each live fleet session other than the
# orchestrator's at work (lib.sh's WORKER_AT_WORK_JQ, written within
# BUSY_STALE_S), and no finished agent's (finished.tsv, as recover reads it: a
# dev server left behind is no work), then each headless job and each delegate
# run. One running with its file gone is not counted (at most a nudge too many);
# it only holds off a recover (unseen_workers).
# FLEET_KEEPALIVE_PS is a file standing in for `ps -eo pid=,args=` (the tests').
workers() {
  local pane sid in pid args fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} done_sids=""
  [[ -s $fin ]] && done_sids=$(cut -f4 "$fin" 2>/dev/null)
  while IFS=$'\t' read -r pane sid in; do
    [[ $in == 1 && -n $sid && $sid != "$OSID" && $pane != "$OPANE" ]] || continue
    grep -qxF -- "$sid" <<<"$done_sids" && continue
    jq -e --argjson now "$now" --argjson stale "$BUSY_STALE_S" "$WORKER_AT_WORK_JQ" "$KLEPSYDRA_DIR/fleet/$sid.json" >/dev/null 2>&1 && echo "$pane"
  done <<<"$LIVE"
  while read -r pid args; do
    [[ $pid != "$$" ]] || continue
    case $args in *"headless.sh --run "* | *"/delegate.sh "*) echo "pid $pid" ;; esac
  done < <(if [[ -n ${FLEET_KEEPALIVE_PS:-} ]]; then cat -- "$FLEET_KEEPALIVE_PS"; else ps -eo pid=,args= 2>/dev/null; fi)
}
# When the orchestrator last took a prompt that was no keepalive nudge (epoch, 0
# when none or unknown): the fleet hook records each nudge he takes as his
# prompt too, so only someone else's (AJ's, a report's) says he is engaged.
orch_other_prompt_at() {
  local at=""
  [[ -n $OSID ]] && at=$(jq -r 'if (.prompt.text // "" | startswith("keepalive")) then 0 else ((.prompt.at // 0) | floor) end' "$KLEPSYDRA_DIR/fleet/$OSID.json" 2>/dev/null)
  [[ $at =~ ^[0-9]+$ ]] && echo "$at" || echo 0
}
# Registered workers whose session file is gone (not merely ended: a file that
# says ended, or from an earlier boot, is no running worker) but who still run in
# their own pane (pane_runs_own; the wall's Clear, an unreadable /mnt/c), one name
# a line: a recover would launch a second copy of each.
unseen_workers() {
  local p name sid
  while IFS=$'\t' read -r p name _ sid _; do
    [[ $p =~ ^%[0-9]+$ && -n $sid ]] || continue
    [[ -e $KLEPSYDRA_DIR/fleet/$sid.json ]] && continue
    pane_runs_own "$p" "$sid" && echo "$name"
  done <"$REGISTRY" 2>/dev/null
}
# Whether the orchestrator is at work now (a turn, or a subagent of his): a nudge
# then waits for the next pass.
orch_busy() {
  [[ -n $OSID ]] && jq -e --argjson now "$now" --argjson stale "$BUSY_STALE_S" \
    "$ORCH_AT_WORK_JQ" "$KLEPSYDRA_DIR/fleet/$OSID.json" >/dev/null 2>&1
}
# The orchestrator down and keepalive unable to bring him back (held off, unclear,
# a failed recover): the result saved as WHY, and once that has lasted 2 x WAIT_S,
# one line under Needs you (a doctor warning alone can go unread for hours).
orch_trouble() { # WHY
  (( $(num orch_bad_since) )) || S[orch_bad_since]=$now
  orch_escalate "$1"
  TROUBLE=1 save "$1"
}
# The one line about the orchestrator under Needs you, replaced whenever it turns untrue. orch_told is what it
# says: "down", "back" (went down more than once, now runs) or nothing. "1" is a "down" written before #1276.
# A line that cannot be taken away stays on record, so the next pass tries again; one that cannot be written is
# logged and not tried every pass. Sets WRITTEN (yes or no).
WRITTEN=""
orch_line() { # down|back|"" [TEXT]
  if [[ -n ${S[orch_told]:-} ]]; then needs_you drop "$ORCH_MARK" || return 1; fi
  S[orch_told]=$1 WRITTEN=yes
  [[ -z $1 ]] || needs_you add "- $2" "$ORCH_MARK" || WRITTEN=no
}
orch_unsay() { [[ -z ${S[orch_told]:-} ]] || orch_line "" || :; }
# He is down: one line under Needs you naming WHY, once per time down. orch_trouble
# asks for it once the span has lasted 2 x WAIT_S; a recover that ran and left him
# gone asks when it is keepalive's second in the span. Where the line says he is
# back and he is gone, it is wrong now and does not wait. When he is not known to
# be gone (unclear, unread, a move under way), the wait runs from when he was last
# seen alive: one such reading says nothing of him.
MOVING=""
move_seen() { flock -n "$FLEET_STATE/.schedule-tick.lock" true 2>/dev/null || MOVING=1; } # a move, or a fleet schedule send
orch_escalate() { # WHY [now]: "now" skips the 2 x WAIT_S wait
  local from; from=$(num orch_bad_since)
  [[ ${S[orch_told]:-} != @(down|1) ]] || return 0
  if [[ $ORCH != dead || -n $MOVING ]]; then (( $(num orch_seen) > from )) && from=$(num orch_seen)
  elif [[ ${2:-} == now || ${S[orch_told]:-} == back ]]; then from=0; fi
  (( now - from >= 2 * WAIT_S )) || return 0
  orch_line down "🔴 **Fleet orchestrator down**: $1; in trouble since $(when "$(num orch_bad_since)"); keepalive cannot bring him back on its own." || return 0
  flog ERROR "keepalive: the orchestrator stays down; AJ told" event=fleet.keepalive.orchestrator_down why="$1" written="$WRITTEN"
}
# He runs, within the trouble: a line that says he is down goes at once. When
# keepalive had to recover him more than once it says that instead: he may go
# down again. AGAIN: a recover just ran, so the count in the line is a new one.
orch_back() { # [again]
  local n; n=$(num orch_recovers)
  S[orch_seen]=$now
  if (( n < 2 )); then
    orch_unsay
    return 0
  fi
  [[ ${S[orch_told]:-} != back || ${1:-} == again ]] || return 0
  orch_line back "🟡 **Fleet orchestrator went down $( (( n == 2 )) && echo twice || echo "$n times"), now back**: in trouble since $(when "$(num orch_bad_since)"), last recovered at $(hm "$(num recover_at)"). This line goes once he has stayed up for $(( 2 * RECOVER_GAP_S / 60 )) min." || return 0
  flog WARN "keepalive: the orchestrator is back, after going down more than once; AJ told" event=fleet.keepalive.orchestrator_unsteady recovers="$n" written="$WRITTEN"
}
# He is back (or running somewhere the fleet can see): the trouble ends, but only
# once he has stayed up 2 x RECOVER_GAP_S after keepalive's last recover: one who
# goes down again soon after each recover keeps the trouble ageing until AJ is told.
orch_fine() {
  (( $(num orch_bad_since) && now - $(num recover_at) < 2 * RECOVER_GAP_S )) && { WATCH=1; orch_back; return 0; }
  orch_unsay
  S[orch_bad_since]="" S[orch_recovers]=""
}
# He is gone with no engine to bring him back on: nobody is told that as trouble,
# but a line that says he is back is wrong.
orch_unback() { [[ -n $MOVING || ${S[orch_told]:-} != back ]] || orch_unsay; }
# The look at him a pass starts with. In a move his old pane closes before his new records are written, so one that
# holds the lock before he is read, or right after he is read as gone, makes "gone" no proof (MOVING).
orch_look() {
  (( ! $(num orch_bad_since) )) || move_seen
  orch_state
  [[ $ORCH != dead ]] || move_seen
}
# His file gone while he runs (orch_runs): alive all the same.
orch_unfiled() {
  [[ $ORCH == dead ]] && orch_runs || return 1
  ORCH=alive OPANE=$(orchestrator) OSID=$RUN_SID FILE_GONE=1
}
# A nudge postponed: he is at work, or a prompt reached him, so the next step
# waits WAIT_S from now; the count stays (only an outcome answers a nudge).
postpone() { # WHY
  [[ -n ${S[postponed]:-} ]] || flog INFO "keepalive nudge postponed" event=fleet.keepalive.nudge_postponed pane="$OPANE" why="$1" nudges="$(num nudges)"
  S[postponed]=$now
}
# A nudge answered by an outcome (open work fell): the next comes WAIT_S from now,
# as a first, and AJ's line goes.
answered() { # WHY
  flog INFO "keepalive nudge answered" event=fleet.keepalive.nudge_answered pane="$OPANE" why="$1" nudges="$(num nudges)"
  S[nudges]="" S[nudged_at]=$now S[nudged_first]="" S[nudged_work]="" S[postponed]=""
  (( $(num pushed) )) && needs_you drop && S[pushed]=""
}

# --- AJ's needs-you line (lib.sh needs_you_line, ci_watch's notify path) ---
needs_you() { # add TEXT [MARK] | drop [MARK]: MARK names the line (MARK, the idle fleet's, by default)
  if [[ $1 == add ]]; then needs_you_line add "${3:-$MARK}" "$2"; else needs_you_line drop "${2:-$MARK}"; fi
}

# --- the pass ---
# Every pass reads the allowances, whatever it does next: `fleet accounts` then
# rewrites Copilot's gauge reading every 10 minutes, so a busy or quiet fleet
# never leaves the strip on an old one (#849). room_on reuses this read.
accounts
if (( $(num quiet_until) > now )); then
  # While a line about him stands he is looked at in a quiet too, so it stays true.
  if [[ -n ${S[orch_told]:-} ]]; then
    orch_look; orch_unfiled || :
    case $ORCH in alive | outside) orch_fine ;; dead) orch_unback ;; esac
  fi
  save "quiet: all usage spent until $(when "$(num quiet_until)")"; exit 0
fi
orch_look
# No orchestrator on record: this machine runs no fleet, so there is nothing to
# keep alive and no engine of its to report.
if [[ $ORCH == none ]]; then save "no orchestrator on record"; exit 0; fi
engine_events
case $ORCH in
  outside) orch_fine; save "the orchestrator runs outside the fleet's tmux: nothing to nudge or recover"; exit 0 ;;
  unsure) [[ ${S[last_result]:-} == "orchestrator unclear"* ]] || flog WARN "orchestrator unclear: live sessions belong to no agent and none is on record as Heph (orchestrator.pane)" event=fleet.keepalive.orchestrator_unclear
    orch_trouble "orchestrator unclear: live sessions belong to no agent and none is on record as Heph"; exit 0 ;;
  unread) [[ ${S[last_result]:-} == "orchestrator unknown"* ]] || flog WARN "orchestrator unknown: fleet recover --dry-run gave no verdict" event=fleet.keepalive.orchestrator_unknown
    orch_trouble "orchestrator unknown: fleet recover --dry-run gave no verdict"; exit 0 ;;
esac
# A nudge cycle belongs to the orchestrator it nudged: a new one (recovered by
# anyone, or a fresh session) starts his own.
if [[ $ORCH == alive && -n ${S[nudged_sid]:-} && ${S[nudged_sid]} != "$OSID" ]]; then reset_cycle; fi
# His file gone while he runs: alive, so no recover; the pass goes on and a nudge
# (whose prompt the hook records) brings his file back.
if orch_unfiled; then
  [[ ${S[last_result]:-} == *"file gone"* ]] || flog WARN "orchestrator's session file is gone but he still runs: not recovered, nudged as usual" event=fleet.keepalive.session_file_gone pane="$(orchestrator)" session="$RUN_SID"
fi
[[ $ORCH == alive ]] && orch_fine
if [[ $ORCH == dead ]]; then
  room_on
  if [[ -z $ROOM ]]; then
    flog INFO "orchestrator gone, but no engine has room: not recovering" event=fleet.keepalive.recover_held pane="$OPANE"
    orch_unback
    save "orchestrator gone: no engine has room, so no recover"; exit 0
  fi
  WATCH=1 # every branch below watches him down
  if [[ -s $PENDING && -n $(find "$PENDING" -mmin -120 2>/dev/null) ]] ||
    [[ $($SYSTEMCTL --user is-active fleet-tmux-watch.service 2>/dev/null) == @(active|activating) ]]; then
    flog INFO "orchestrator gone; tmux-watch's recover is pending, so it is left to that" event=fleet.keepalive.recover_held pane="$OPANE"
    orch_trouble "orchestrator gone: tmux-watch's recover is pending"; exit 0
  elif w=$(unseen_workers | head -n 1) && [[ -n $w ]]; then
    [[ ${S[last_result]:-} == "orchestrator gone: held off by worker $w"* ]] ||
      flog WARN "orchestrator gone, but worker $w still runs with its session file gone: not recovering (a second copy would start)" event=fleet.keepalive.recover_held pane="$OPANE"
    orch_trouble "orchestrator gone: held off by worker $w, which still runs with its session file gone"; exit 0
  elif ! flock -n "$FLEET_STATE/.recover.lock" true 2>/dev/null; then
    flog INFO "orchestrator gone; another fleet recover is running" event=fleet.keepalive.recover_held pane="$OPANE"
    orch_trouble "orchestrator gone: another fleet recover is running"; exit 0
  elif (( now - $(num recover_at) < RECOVER_GAP_S )); then
    flog INFO "orchestrator gone; fleet recover already tried at $(hm "$(num recover_at)")" event=fleet.keepalive.recover_held pane="$OPANE"
    orch_trouble "orchestrator gone: fleet recover tried at $(hm "$(num recover_at)") and he is still gone"; exit 0
  else
    if ! fleet_interop; then
      flog ERROR "orchestrator gone; fleet recover needs Windows interop" event=fleet.keepalive.recover_impossible pane="$OPANE" why="$INTEROP_WHY"
      orch_trouble "orchestrator gone: recover not run, $INTEROP_WHY"; exit 1
    fi
    # Decided again under the tick lock: a move that held it has written the new
    # orchestrator's records, and he is not gone.
    if ! tick_lock; then
      MOVING=1
      orch_trouble "orchestrator gone: a move or a fleet schedule send held the tick lock; tried next pass"; exit 0
    fi
    MOVING="" # the lock is ours: no move is under way
    orch_state
    if [[ $ORCH != dead ]]; then
      flog INFO "orchestrator back on record under the tick lock (a move finished); no recover" event=fleet.keepalive.orchestrator_back pane="$OPANE" state="$ORCH"
      [[ $ORCH == @(alive|outside) ]] && orch_fine
      save "orchestrator on record again after a move: no recover"; exit 0
    fi
    prev_recover=$(num recover_at)
    S[recover_at]=$now
    save "recovering"
    flog WARN "orchestrator gone; running fleet recover" event=fleet.keepalive.recover_started pane="$OPANE" room="$ROOM"
    out=$(recover_run "$RECOVER" 2>&1); rc=$?
    # The recovered orchestrator starts a nudge cycle of its own.
    reset_cycle
    if (( rc != 0 )) && grep -q 'another fleet recover is running' <<<"$out"; then
      # Someone else's recover (AJ, Heph, tmux-watch) holds its lock: theirs counts, ours is tried next pass.
      S[recover_at]=$prev_recover # theirs ran, not ours: the last one of ours stands
      flog INFO "orchestrator gone; another fleet recover is running" event=fleet.keepalive.recover_held pane="$OPANE"
      orch_trouble "orchestrator gone: another fleet recover is running"; exit 0
    fi
    # Exit 0 with an agent NOT STARTED (tmux-watch reads that as a failure too), or the orchestrator not recovered, is a failure.
    all_back=""
    if (( rc == 0 )) && ! grep -qE 'NOT STARTED|not recovered: orchestrator' <<<"$out"; then
      all_back=1
      flog INFO "fleet recover finished" event=fleet.keepalive.recover_finished result="$(tr '\n' ';' <<<"$out")"
    else
      flog ERROR "fleet recover did not bring everyone back" event=fleet.keepalive.recover_failed exit="$rc" result="$(tr '\n' ';' <<<"$out")"
    fi
    # What is said of him now is what a look at him says, not what recover said
    # (#1276): it can fail for a worker with him back, and he can die right after.
    orch_state
    orch_unfiled
    # Not fine yet either way: the trouble ends only once he has stayed up
    # (orch_fine), so one crashing after every recover still reaches AJ.
    if [[ -n $all_back || $ORCH == @(alive|outside) ]]; then
      (( $(num orch_bad_since) )) || S[orch_bad_since]=$now
      S[orch_recovers]=$(( $(num orch_recovers) + 1 ))
    fi
    if [[ $ORCH == @(alive|outside) ]]; then
      if grep -q '^not recovered: orchestrator (%' <<<"$out"; then
        # Not called recovered or back: the next pass nudges him, or finds him gone. But he was
        # seen alive, so no line stands that says he is down, or counts one recover too few.
        S[orch_seen]=$now
        orch_unsay
        save "orchestrator runs, but his brief has started no turn"; exit 1
      fi
      orch_back again
      save "orchestrator recovered (fleet recover ran$([[ -n $all_back ]] || echo "; not everyone back, see fleet log"))"
      [[ -n $all_back ]]; exit
    elif [[ -n $all_back && $ORCH != dead ]]; then
      orch_trouble "orchestrator $([[ $ORCH == unsure ]] && echo unclear || echo unknown) after fleet recover"
    elif [[ -n $all_back ]]; then
      (( $(num orch_recovers) >= 2 )) && orch_escalate "he went down again after each of $(num orch_recovers) fleet recovers" now
      orch_trouble "orchestrator gone again right after fleet recover"
    else
      orch_trouble "orchestrator gone: fleet recover exited $rc$(grep -qE 'NOT STARTED|not recovered: orchestrator' <<<"$out" && echo ", not everyone back")$(grep -m1 -o 'the login on .* expired: .*claude auth login' <<<"$out" | sed 's/^/; /')"; exit 1
    fi
    exit 0
  fi
fi

running=$(workers)
if [[ -n $running ]]; then
  close_span
  reset_cycle
  save "working: $(grep -c . <<<"$running") running"
  exit 0
fi

# His own work is no idle fleet (before room and work: an all-spent quiet must
# not start while he works). Seen after a nudge, it puts the next step back.
if orch_busy; then
  (( $(num nudges) > 0 )) && postpone "a turn or a subagent of his"
  close_span
  save "the orchestrator is at work (a turn or a subagent of his); nudge at the next pass if still idle"; exit 0
fi
room_on
room=$ROOM
if [[ -z $room ]]; then
  was=${S[idle_reason]:-}
  idle "no room"
  # Each engine's reset; quiet until the earliest (QUIET_UNKNOWN_S when none is known).
  resets="" earliest=""
  while IFS=$'\t' read -r name _ at; do
    [[ -n $name ]] || continue
    if [[ $at =~ ^[0-9]+$ ]]; then
      resets+="${resets:+, }$name resets $(when "$at")"
      { [[ -z $earliest ]] || (( at < earliest )); } && earliest=$at
    else
      resets+="${resets:+, }$name reset unknown"
    fi
  done <<<"$ENG"
  # Quiet until the earliest reset, but read again within QUIET_UNKNOWN_S: room can
  # come back sooner (a reset token, a new allowance) or from an engine whose reset is unknown.
  { [[ $earliest =~ ^[0-9]+$ ]] && (( earliest > now && earliest < now + QUIET_UNKNOWN_S )); } || earliest=$(( now + QUIET_UNKNOWN_S ))
  S[quiet_until]=$earliest
  dead=$(cut -f1 <<<"$DEAD" | paste -sd, -)
  [[ -n $dead ]] && resets+="; dead: $dead"
  [[ $was == "no room" ]] || flog WARN "all usage spent" event=fleet.keepalive.usage_spent resets="$resets" next_read="$(when "$earliest")"
  save "all usage spent: quiet until $(when "$earliest") ($resets)"
  exit 0
fi

read -r n qr <<<"$(work_count)"
if [[ ! $n =~ ^[0-9]+$ ]]; then
  flog WARN "open work unknown: GitHub did not answer whose issues, or which are labelled" event=fleet.keepalive.work_unknown label="$LABEL"
  save "open work unknown (gh did not answer): nothing changed"; exit 0
fi
if (( n == 0 )); then
  idle "no work"
  save "no open work"
  exit 0
fi

idle miss
nudges=$(num nudges)
# Answered only by an outcome: open work fell since the nudge (he closed or merged
# something; queue and review items only, labelled issues count only when those
# are none), or a worker started (the working branch above). A prompt that
# reached him after it (AJ's, a report's, his own cron's) puts the next step back.
# The wait runs from the last nudge, or from when it was last put back.
from=$(num nudged_at); (( $(num postponed) > from )) && from=$(num postponed)
if (( nudges > 0 )) && [[ $qr =~ ^[0-9]+$ ]] && (( qr < $(num nudged_work) )); then
  answered "open work fell"
  nudges=0 from=$now
# Once per nudge: prompts as often as a cron's would otherwise put it back forever.
elif (( nudges > 0 && $(num postponed) <= $(num nudged_at) )) && (( $(orch_other_prompt_at) >= from )); then
  postpone "a prompt reached him"
  from=$now
fi
since=$(( now - from ))
if (( nudges >= 2 && $(num pushed) )); then
  save "miss: nudged twice and AJ told; waiting for a worker"; exit 0
fi
if (( nudges >= 2 )); then
  if (( since >= WAIT_S )); then
    text="**Fleet idle**: keepalive nudged Heph at $(hm "$(num nudged_first)") and $(hm "$(num nudged_at)") with $n items open and room on $room; nothing has started since. Look at the orchestrator pane ($OPANE)."
    # Once: a line that could not be written is logged, not tried every pass.
    told=yes; needs_you add "- 🔴 $text" || told=no
    S[pushed]=1
    flog ERROR "keepalive: two nudges unanswered; telling AJ" event=fleet.keepalive.nudges_unanswered pane="$OPANE" items="$n" room="$room" written="$told"
    save "miss: two nudges unanswered, needs-you line $( [[ $told == yes ]] && echo written || echo "NOT written")"
  else
    save "miss: second nudge sent at $(hm "$(num nudged_at)")"
  fi
  exit 0
fi
if (( nudges <= 1 && $(num nudged_at) > 0 && since < WAIT_S )); then
  save "miss: $( (( nudges )) && echo nudged || echo "nudge answered") at $(hm "$(num nudged_at)")"; exit 0
fi
# Decided and sent under fleet schedule's tick lock (tick_lock): no nudge
# lands in his pane mid-move, and none goes while a rotation is due, so the
# fleet's periodic sends never keep its quiet from elapsing.
# The records are read again under it: a move that just finished wrote new ones.
if ! tick_lock; then
  save "miss: held while fleet schedule sends or the orchestrator moves"; exit 0
fi
if [[ "$(orchestrator) $(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)" != "$OREC" ]]; then
  save "miss: the orchestrator moved during this pass; the next one nudges him"; exit 0
fi
if rotation_hold; then
  save "miss: held while his rotation waits for quiet"; exit 0
fi
msg="keepalive: $n items open, room on $room, nothing running: pick up next"
(( nudges == 1 )) && msg="keepalive (again, $((WAIT_S / 60)) min unanswered): $n items open, room on $room, nothing running: pick up next"
got=$(printf '%s' "$msg" | bash "$SEND" "$OPANE" - 2>&1 {TICK_FD}>&- | tail -n 1)
case $got in
  limited)
    flog INFO "keepalive nudge held: the orchestrator is at a usage limit" event=fleet.keepalive.nudge_held pane="$OPANE"
    save "miss: the orchestrator is at a usage limit; the resume service brings it back"; exit 0 ;;
esac
# A nudge counts once tried: a dialog or typing in the box (held, mixed) is the
# kind of stall that should reach AJ.
S[nudges]=$((nudges + 1)) S[nudged_at]=$now S[nudged_sid]=$OSID S[nudged_work]=${qr//\?/} S[postponed]=""
(( nudges )) || S[nudged_first]=$now
flog WARN "keepalive nudge" event=fleet.keepalive.nudged pane="$OPANE" nudge="${S[nudges]}" items="$n" room="$room" result="$got"
save "miss: nudge ${S[nudges]} ($got)"
exit 0
