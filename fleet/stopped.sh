# shellcheck shell=bash
# The one reader of the stop file for shell scripts (fleet stop --all writes it, fleet start
# ends it; fleet/stopped.py is the same rule for Python). fleet/lib.sh sources it, and so does the
# launcher, from its copy ~/.claude/klepsydra-stopped.sh. Every program that starts or wakes an
# agent asks fleet_stopped right before it does, and starts nothing when it says yes.
# The file is there or it is not: empty, cut off or unreadable, it still means stopped, and so does
# a state folder that cannot be looked into.

fleet_stop_file() { printf '%s/stopped' "${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}"; }

# Whether the fleet is stopped. Sets STOPPED_SAID, the sentence a refusal prints, and its parts
# STOPPED_AT (as text), STOPPED_BY and STOPPED_WHY.
# shellcheck disable=SC2034 # the parts are for the caller
STOPPED_SAID="" STOPPED_AT="" STOPPED_BY="" STOPPED_WHY=""
fleet_stopped() {
  local f d at="" by="" why=""
  STOPPED_SAID="" STOPPED_AT="" STOPPED_BY="" STOPPED_WHY=""
  f=$(fleet_stop_file)
  if [[ ! -e $f && ! -L $f ]]; then
    # Not seen is not the same as not there: the nearest folder above that can be seen must open.
    d=${f%/*}
    while [[ ! -e $d && ! -L $d && $d == */* && -n ${d%/*} ]]; do d=${d%/*}; done
    [[ -d $d && -x $d ]] && return 1
    [[ -e $d || -L $d ]] || { [[ -x / ]] && return 1; }
    STOPPED_AT="an unknown time" STOPPED_BY="unknown" STOPPED_WHY="$d cannot be read, which counts as stopped"
  else
    [[ ! -f $f ]] || { IFS=$'\t' read -r at by why <"$f"; } 2>/dev/null || :
    [[ $at =~ ^[0-9]{1,12}$ ]] || at=$(stat -c %Y -- "$f" 2>/dev/null)
    if [[ $at =~ ^[0-9]{1,12}$ ]]; then printf -v STOPPED_AT '%(%F %H:%M)T' "$((10#$at))"; else STOPPED_AT="an unknown time"; fi
    by=${by//[[:cntrl:]]/ } why=${why//[[:cntrl:]]/ }
    STOPPED_BY=${by:-unknown} STOPPED_WHY=${why:-no reason on record}
  fi
  STOPPED_SAID="the fleet is stopped since $STOPPED_AT, by $STOPPED_BY: $STOPPED_WHY. Nothing starts until you run fleet start in a terminal."
  return 0
}
