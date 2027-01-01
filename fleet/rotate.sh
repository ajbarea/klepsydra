#!/usr/bin/env bash
# rotate.sh [status | --dry-run | --now [WHY]] (`fleet rotate`): the orchestrator's
# rotation to his other face (#444), which the resume service runs by itself:
# past FLEET_ORCH_CONTEXT_BUDGET tokens a request he is asked to bring START
# HERE up to date and answer READY-TO-MOVE, then moved; a compaction (the
# orchestrator hook) or --now makes one due at his next idle moment, unasked.
#   status       his pane, session, face and context against the budget, the ask, a rotation due
#   --dry-run    status, then what the resume service's next pass would do and the
#                note a move would start the new face from; changes nothing
#   --now [WHY]  mark a rotation due for his session now (once START HERE is current)
set -u
here=$(dirname "$(readlink -f "$0")")
# Its functions and settings; sourced, it runs no pass.
# shellcheck source=fleet/resume-at-reset.sh
. "$here/resume-at-reset.sh"
FLEET_TARGET=fleet::rotate
USAGE="usage: fleet rotate [status | --dry-run | --now [WHY]]"
for a in "$@"; do
  case $a in
    -h | --help) printf '%s\n' "$USAGE"; sed -n '2,/^set -u/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
  esac
done
mode=${1:-status}
case $mode in
  status | --dry-run) (( $# <= 1 )) || { err "$USAGE"; exit 2; } ;;
  --now) (( $# <= 2 )) || { err "$USAGE"; exit 2; } ;;
  -*) fleet_unknown_opt "$mode" "$USAGE" ;;
  *) err "$USAGE"; exit 2 ;;
esac

NOW=$(clock) ORCH=$(orchestrator) OSID=$(tr -d '\r\n ' <"$FLEET_STATE/orchestrator.session" 2>/dev/null)
[[ $OSID =~ ^[0-9a-f-]{36}$ ]] || { err "no orchestrator session on record ($FLEET_STATE/orchestrator.session)"; exit 1; }

if [[ $mode == --now ]]; then
  ! stop_refuses "no rotation" || exit 1
  why=${2:-asked for with fleet rotate --now}
  why=${why//$'\t'/ } why=${why//$'\n'/ }
  printf '%s\t%s\t%s\n' "$OSID" "$why" "$NOW" >"$ROTATE_F.$$" && mv -f -- "$ROTATE_F.$$" "$ROTATE_F" || exit 1
  flog INFO "orchestrator rotation marked due" event=fleet.orchestrator.rotate.marked session="$OSID" why="$why"
  echo "rotation due for ${OSID:0:8}: the resume service hands over to the other face at his next idle moment (fleet rotate status)"
  exit 0
fi

load_state
hm() { date -d "@$1" '+%H:%M' 2>/dev/null || echo "$1"; } # EPOCH
cfg=$(heph_config)
face=$(orch_face_name "$(orch_voice_of "$(tr -d '\r\n ' <"$FLEET_STATE/orchestrator.face" 2>/dev/null)")")
echo "orchestrator: pane ${ORCH:-none}, session $OSID, ${face:+face $face, }config $cfg"
if [[ -z $ORCH ]] || ! fleet_panes | grep -qx -- "$ORCH"; then
  echo "his pane is not on the fleet's tmux server: fleet recover brings him back, not a rotation"
  exit 0
fi
rotate_plan "$ORCH"
printf 'context: %s tokens a request; budget %s (unasked at %s)\n' "$RP_TOKS" "$FLEET_ORCH_CONTEXT_BUDGET" "$((2 * FLEET_ORCH_CONTEXT_BUDGET))"
if [[ ${asked[$ORCH]:-} =~ ^[0-9]+$ ]]; then echo "asked to hand over: $(hm "${asked[$ORCH]}")"; else echo "asked to hand over: not yet"; fi
dsid="" dwhy="" dat="" dst=""
{ IFS=$'\t' read -r dsid dwhy dat dst _ <"$ROTATE_F"; } 2>/dev/null
if [[ -n $dsid && $dsid == "$OSID" ]]; then
  echo "due: $dwhy (marked $(hm "$dat"))"
  [[ $dst == gave-up ]] && echo "the move gave up once (resume service log); fleet schedule and keepalive send; fleet rotate --now starts it over"
elif [[ -n $dsid ]]; then echo "due: none (a mark for an older session, ${dsid:0:8}, is ignored)"
else echo "due: none"; fi
FLEET_NOW=$NOW rotation_hold && echo "fleet schedule and keepalive: holding their sends while the move waits for quiet"
[[ $mode == --dry-run ]] || exit 0

held=""
launching "$ORCH" && held="a launch is starting in his pane"
[[ -e $JOBS/${ORCH#%}.ctx && ! -e $JOBS/${ORCH#%}.out ]] && held="a move of his pane is in flight"
(( NOW - ${last[$ORCH]:-0} < 900 )) && held="his pane moved or was acted on $(( (NOW - ${last[$ORCH]:-0}) / 60 )) min ago (15 min hold)"
case $RP_ACT in
  move) echo "the next pass would: rotate him now (${RP_WHY})" ;;
  ask) echo "the next pass would: ask him to hand over (${RP_WHY})" ;;
  held) echo "the next pass would: hold the rotation (${RP_WHY})" ;;
  *) echo "the next pass would: nothing (${RP_WHY})" ;;
esac
[[ -n $held ]] && echo "held first: $held"
if [[ $RP_ACT == ask ]]; then
  printf '\n--- the ask ---\n'
  rotate_ask_text "$RP_TOKS"
fi
printf '\n--- the note a move would start the new face from (dry run: nothing launched) ---\n'
watchers="" live_panes=""
if [[ $RP_ACT == move ]]; then why="was rotated: $RP_WHY"; else why="was rotated (a dry run: nothing is due yet)"; fi
heph_move_note "$ORCH" "$cfg" "$why" "" "$OSID"
