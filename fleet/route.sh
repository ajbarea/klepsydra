#!/usr/bin/env bash
# route.sh KIND [--json] (`fleet route KIND`): the first pool with room for a KIND of task
# (research, draft, review, ci or code), in the order AJ set: the free engines, then the
# Claude accounts as workers prefer them. The first line is the pool, the second
# every pool's room.
# It reads only what is on this machine (klepsydra's readings, the limits and refusals
# seen), so the orchestrator's hook can ask it before a call; `fleet accounts` asks the
# network. A pool whose reading is missing is "unknown" and is never picked.
# --json: {"pick": POOL or null, "free": whether it is a free engine, "rooms": the second line}
set -u
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet route research|draft|review|ci|code [--json]"
json=0 kind=""
for a in "$@"; do
  case $a in
    -h | --help) echo "$usage"; exit 0 ;;
    --json) json=1 ;;
    research | draft | review | ci | code) kind=$a ;;
    -*) fleet_unknown_opt "$a" "$usage" ;;
    *) err "$usage"; exit 2 ;;
  esac
done
[[ -n $kind ]] || { err "$usage"; exit 2; }
now=${FLEET_NOW:-$(date +%s)}
COPILOT_READING=${FLEET_COPILOT_READING:-$KLEPSYDRA_DIR/accounts/copilot-primary/fleet-accounts.json}
COPILOT_OLD_S=3600 # fleet accounts writes it every 10 minutes; an older one says nothing of now

pick="" free=false rooms=""
# One pool: its text joins the rooms, and the first with room is the pick.
pool() { # NAME TEXT ROOM(1 when it has some) FREE
  rooms+="${rooms:+; }$1 $2"
  if [[ -z $pick && $3 == 1 ]]; then pick=$1 free=$4; fi
}

if spent=$(spent_until agy "$now"); then
  pool agy "spent until $(date -u -d "@${spent%% *}" '+%b %-d')" "" true
elif f=$(reading_of agy-primary) && jq -e '[.windows.five_hour, .windows.seven_day] | all(.used_percentage | type == "number")' "$f" >/dev/null 2>&1; then
  read -r five seven <<<"$(headroom agy-primary "$now")"
  pool agy "5h $five%, week $seven%" "$(id_has_room agy-primary "$now" && echo 1)" true
else
  pool agy "unknown (no reading)" "" true
fi

if spent=$(spent_until copilot "$now"); then
  pool Copilot "spent until $(date -u -d "@${spent%% *}" '+%b %-d')" "" true
elif left=$(jq -er --argjson old "$((now - COPILOT_OLD_S))" \
  'select(.observed_at >= $old) | 100 - .windows.ai_credits.used_percentage | floor' "$COPILOT_READING" 2>/dev/null); then
  pool Copilot "month $left%" "$((left > 0))" true
else
  pool Copilot "unknown (no reading within the hour)" "" true
fi

for dir in $FLEET_ACCOUNTS; do
  id=$(account_of "$dir") || { pool "$(basename "$dir")" "signed out" "" false; continue; }
  # headroom takes an account with no reading for one with full room; a worker may try it, a pick may not.
  reading_of "$id" >/dev/null || { pool "$(account_label "$id")" "unknown (no reading)" "" false; continue; }
  read -r five seven <<<"$(headroom "$id" "$now")"
  pool "$(account_label "$id")" "5h $five%, week $seven%" "$(id_has_room "$id" "$now" && echo 1)" false
done

if ((json)); then
  jq -cn --arg p "$pick" --argjson f "$free" --arg r "$rooms" '{pick: (if $p == "" then null else $p end), free: $f, rooms: $r}'
else
  printf '%s\n%s\n' "${pick:-none has room}" "$rooms"
fi
