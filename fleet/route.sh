#!/usr/bin/env bash
# route.sh KIND [--jobs N] [--json] (`fleet route KIND`): the first pool with room for a KIND
# of task (research, draft, review, ci or code), in the order AJ set: the free pools (agy,
# Copilot, Duet's promo credit, the LDQIS API credit), then the Claude accounts as workers
# prefer them. Duet goes first for research, drafts and first-pass reviews and takes no other
# work (AJ 12-16). The first line is the pool, the second every pool's room.
# It reads only what is on this machine (klepsydra's readings, the limits and refusals
# seen, what `fleet accounts` last found), so the orchestrator's hook can ask it before a
# call; `fleet accounts` asks the network. A pool whose reading is missing or too old is
# "unknown" and is never picked.
# --jobs N asks for room for N jobs (1). Only agy's cost of a job is measured, so the
# other pools are judged by any room at all, and their rooms say what is left.
# --json: {"pick": POOL or null, "free": whether it costs no Claude usage, "how": the way to
# hand it work, "rooms": the second line}
set -u
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet route research|draft|review|ci|code [--jobs N] [--json]"
json=0 kind="" jobs=1
while (($#)); do
  case $1 in
    -h | --help) echo "$usage"; exit 0 ;;
    --json) json=1 ;;
    --jobs) [[ ${2:-} =~ ^[1-9][0-9]{0,3}$ ]] || { err "$usage"; exit 2; }; jobs=$2; shift ;;
    research | draft | review | ci | code) kind=$1 ;;
    -*) fleet_unknown_opt "$1" "$usage" ;;
    *) err "$usage"; exit 2 ;;
  esac
  shift
done
[[ -n $kind ]] || { err "$usage"; exit 2; }
now=${FLEET_NOW:-$(date +%s)}
COPILOT_READING=${FLEET_COPILOT_READING:-$KLEPSYDRA_DIR/accounts/copilot-primary/fleet-accounts.json}
COPILOT_OLD_S=3600 # fleet accounts writes it every 10 minutes; an older one says nothing of now
FUTURE_S=300       # two clocks may differ by this much; a reading from later says nothing
OLD_S=86400        # Duet's credit and the API credit: a reading older than a day is unknown (#781)
# The dearest agy job measured on 12-29: 10% of the five hours, 8% of the week.
JOB_FIVE=${FLEET_AGY_JOB_FIVE:-10} JOB_WEEK=${FLEET_AGY_JOB_WEEK:-8}

pick="" free=false how="" rooms=""
# One pool: its text joins the rooms, and the first with room is the pick.
pool() { # NAME TEXT ROOM(1 when it has some) FREE HOW
  rooms+="${rooms:+; }$1 $2"
  if [[ -z $pick && $3 == 1 ]]; then pick=$1 free=$4 how=$5; fi
}
ago() { # EPOCH
  local s=$((now - $1))
  if ((s < 3600)); then echo "read $((s < 0 ? 0 : s / 60)) min ago"
  elif ((s < 86400)); then echo "read $((s / 3600)) h ago"
  else echo "read $((s / 86400)) d ago"; fi
}
# When usage reading FILE was taken; fails when one of its WINDOWS holds no number, when it has none, or when it is from the future.
read_at() { # FILE WINDOWS (jq, on .windows)
  jq -er --argjson new "$((now + FUTURE_S))" "select(.windows | objects | $2 | length > 0 and all(.used_percentage | type == \"number\"))
    | .observed_at // .written_at | numbers | select(. <= \$new) | floor" "$1" 2>/dev/null
}
# How many processes named ENGINE run, as ", N running"; nothing with none.
RUNNING=$("${FLEET_PS:-ps}" -eo pid=,comm= 2>/dev/null)
running() { awk -v e="$1" '$2 == e { n++ } END { if (n) printf ", %d running", n }' <<<"$RUNNING"; } # ENGINE
delegate() { local k=$kind; [[ $k != code ]] || { echo "an $1 worker in a worktree of its own"; return; }; echo "fleet delegate --engine $1 --kind $k TASK-FILE"; } # ENGINE

agy() {
  local spent f five seven n at room=""
  if spent=$(spent_until agy "$now"); then
    pool agy "spent until $(date -u -d "@${spent%% *}" '+%b %-d')$(running agy)" "" true ""
  elif f=$(reading_of agy-primary) && at=$(read_at "$f" '[.seven_day, (.five_hour // (.seven_day | select(.used_percentage >= 100)) // null)]'); then
    # (agy drops its five hours once its week is spent.)
    # An old reading still counts: a pool nobody works on gets no new one. Its age shows.
    read -r five seven <<<"$(headroom agy-primary "$now")"
    n=$(((five - 100 + FLEET_ROOM_PCT) / JOB_FIVE))
    (((seven - FLEET_WEEK_RESERVE_PCT) / JOB_WEEK < n)) && n=$(((seven - FLEET_WEEK_RESERVE_PCT) / JOB_WEEK))
    ((n >= 0)) || n=0
    ((n < jobs)) || room=1
    pool agy "5h $five%, week $seven%, about $n job$( ((n == 1)) || echo s)$(running agy) ($(ago "$at"))" "$room" true "$(delegate agy)"
  else
    pool agy "unknown (no reading)" "" true ""
  fi
}

copilot() {
  local spent left at
  if spent=$(spent_until copilot "$now"); then
    pool Copilot "spent until $(date -u -d "@${spent%% *}" '+%b %-d')$(running copilot)" "" true ""
  elif read -r left at < <(jq -er --argjson old "$((now - COPILOT_OLD_S))" --argjson new "$((now + FUTURE_S))" \
    'select(.observed_at >= $old and .observed_at <= $new) | "\(100 - .windows.ai_credits.used_percentage | floor) \(.observed_at | floor)"' "$COPILOT_READING" 2>/dev/null); then
    pool Copilot "month $left%$(running copilot) ($(ago "$at"))" "$((left > 0))" true "$(delegate copilot)"
  else
    pool Copilot "unknown (no reading within the hour)" "" true ""
  fi
}

# Duet's promo credit, one row an account in duet-credit.tsv: no API returns it, so whoever
# reads the usage page writes the row. "NAME<TAB>TEXT<TAB>ROOM" for each that has not ended.
duet() {
  local out name text room
  out=$(python3 -I "$here/duet_credit.py" "$FLEET_STATE/duet-credit.tsv" "$now" "$OLD_S" 2>/dev/null) || out=$'Duet\tunknown (its reader failed)\t'
  while IFS=$'\t' read -r name text room; do
    [[ -z $name ]] || pool "$name" "$text" "$room" true "a request in the Google Doc \"Duet requests (${name#Duet })\""
  done <<<"$out"
}

# The LDQIS API credit, as the one-token probe of `fleet accounts` last found it.
ldqis() {
  local state at out reset ended asked
  if ! read -r state at reset < <(jq -er '"\(.state) \(.observed_at | floor) \(.resets_at // 0)"' "$FLEET_STATE/api-credit.json" 2>/dev/null); then
    pool LDQIS "unknown (no reading)" "" true ""
  elif ((at > now + FUTURE_S)); then pool LDQIS "unknown (read in the future)" "" true ""
  elif [[ $state == empty ]] && ((reset > now)); then
    pool LDQIS "at its spend limit until $(date -u -d "@$reset" '+%b %-d')" "" true ""
  elif ((now - at > OLD_S)); then pool LDQIS "unknown ($(ago "$at"))" "" true ""
  elif out=$(credit_out "$now") && read -r reset _ _ ended <<<"$out" && (($(date -u -d "$ended" +%s 2>/dev/null || echo 0) >= at)); then
    pool LDQIS "at its spend limit until $(date -u -d "@$reset" '+%b %-d')" "" true ""
  elif asked=$(jq -er '.asked_at | floor' "$FLEET_STATE/api-credit.asked" 2>/dev/null) && ((asked > at)); then
    pool LDQIS "unknown (the last request failed)" "" true ""
  elif [[ $state == ok ]]; then pool LDQIS "answers ($(ago "$at"))" 1 true "fleet headless NAME BRIEF"
  elif [[ $state == empty && $reset == 0 ]]; then pool LDQIS "empty ($(ago "$at"))" "" true ""
  elif [[ $state == empty ]]; then pool LDQIS "unknown (its limit has ended)" "" true ""
  else pool LDQIS "unknown (no reading)" "" true ""; fi
}

case $kind in
  research | draft | review) duet; agy; copilot; ldqis ;;
  *) agy; copilot; ldqis ;;
esac
for dir in $FLEET_ACCOUNTS; do
  id=$(account_of "$dir") || { pool "$(basename "$dir")" "signed out" "" false ""; continue; }
  # headroom takes an account with no reading for one with full room; a worker may try it, a pick may not.
  # (A Team seat has no weekly window, so one window is a reading.)
  if ! { f=$(reading_of "$id") && at=$(read_at "$f" '[.[]]'); }; then
    pool "$(account_label "$id")" "unknown (no reading)" "" false ""; continue
  fi
  read -r five seven <<<"$(headroom "$id" "$now")"
  pool "$(account_label "$id")" "5h $five%, week $seven% ($(ago "$at"))" "$(id_has_room "$id" "$now" && echo 1)" false "fleet brief NAME FILE, then fleet/launch.sh NAME"
done

if ((json)); then
  jq -cn --arg p "$pick" --argjson f "$free" --arg h "$how" --arg r "$rooms" \
    '{pick: (if $p == "" then null else $p end), free: $f, how: (if $h == "" then null else $h end), rooms: $r}'
else
  printf '%s\n%s\n' "${pick:-none has room}" "$rooms"
fi
