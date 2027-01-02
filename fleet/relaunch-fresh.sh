#!/usr/bin/env bash
# relaunch-fresh.sh PANE NAME BRIEF HINT: replace the agent in PANE with a
# fresh session from its brief, the fresh preamble and a resume hint, on
# FLEET_ACCOUNT when set (else launch.sh's pick); FLEET_WHY says why. It goes
# through the resume service's fresh(), so two agents never run on one row: a
# pane in a turn is waited on for RELAUNCH_WAIT_S (default 120) and refused if
# it is still busy; if the old pane takes a prompt or a turn while the new one
# starts, the new one goes and the old one stays.
# The worker cap holds it as launch.sh does: a relaunch onto another account
# needs a slot there; one in place adds no worker.
# Prints pane=NEW on success. Exits 1 when refused or failed, 2 on bad usage.
set -u
FLEET_TARGET=fleet::relaunch
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
(( $# == 4 )) || { err "usage: relaunch-fresh.sh PANE NAME BRIEF HINT"; exit 2; }
p=$1 name=$2 brief=$3 hint=$4
! stop_refuses "relaunch of $name refused" || exit 1
wait_s=${RELAUNCH_WAIT_S:-120}
sid=$(reg_field "$p" 4)
if ! pane_runs "$p" "$sid"; then
  flog WARN "relaunch refused: the pane no longer runs its registered session" event=fleet.relaunch.refused pane="$p" name="$name"
  err "$p does not run $name's registered session (a stale panes.tsv row?)"
  exit 1
fi
s=$(screen "$p")
if [[ -n $(input_text "$s") ]]; then
  flog WARN "relaunch refused: AJ's typed text is in the prompt" event=fleet.relaunch.refused pane="$p" name="$name"
  err "$p holds typed text; send or clear it first"
  exit 1
fi
if ! idle_empty "$s"; then
  flog INFO "relaunch waits for the old pane's turn to end" event=fleet.relaunch.waiting pane="$p" name="$name" wait_s="$wait_s"
  if ! wait_for "$p" "$wait_s" idle_empty; then
    if ! fleet_panes | grep -qx -- "$p"; then
      flog WARN "relaunch refused: the old pane closed while it waited; nothing launched" event=fleet.relaunch.refused pane="$p" name="$name"
      err "$p closed while waiting; nothing launched"
    elif [[ -n $(input_text "$(screen "$p")") ]]; then
      flog WARN "relaunch refused: AJ typed into the old pane while it waited; nothing launched" event=fleet.relaunch.refused pane="$p" name="$name"
      err "$p holds typed text; send or clear it first"
    else
      flog WARN "relaunch refused: the old pane was still busy; nothing launched" event=fleet.relaunch.refused pane="$p" name="$name" waited_s="$wait_s"
      err "$p is still in a turn after ${wait_s}s; nothing launched"
    fi
    exit 1
  fi
fi
why=${FLEET_WHY:-saved its state and stopped so another brief could use its slot}
# The account named, as launch.sh would pick it: fresh() then keeps the new
# pane only if its brief started a turn (a brief at a limit leaves the old pane).
account=${FLEET_ACCOUNT:-$(cap_best_account "$(date +%s)" "$name" "$p")}
account=${account:-$FLEET_DEFAULT_CONFIG}
# The new pane keeps its mark until the move is decided, as the resume service's do: a
# message to it waits, and goes to the old pane if that stays.
mark=$(mktemp "$FLEET_STATE/.relaunch-XXXXXX") || mark=""
unmark() { # also when this is stopped (launch.sh does it until it has named the pane): else the pane takes no message for 15 min
  local started=""
  [[ -n $mark ]] || return 0
  read -r started <"$mark"
  [[ -z $started ]] || rm -f -- "$FLEET_STATE/launching/${started:?}"
  rm -f -- "${mark:?}"
  mark=""
}
trap unmark EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
new=$(FRESH_HINT=$hint FLEET_KEEP_MARK=$([[ -n $mark ]] && echo 1 || echo 0) MOVE_NEW=$mark fresh "$p" "$name" "$brief" "$why" "$account")
rc=$?
unmark
kept_flush # what outwaited the move
if (( rc == 6 )); then
  # fresh() said who runs, on stderr.
  flog WARN "relaunch refused by the worker cap; the old pane is kept" event=fleet.relaunch.refused pane="$p" name="$name" account="$account"
  exit 1
fi
if (( rc != 0 )) || [[ -z $new ]]; then
  flog ERROR "relaunch failed; the old pane is kept and no second one runs" event=fleet.relaunch.failed pane="$p" name="$name" rc="$rc"
  err "relaunch of $name in $p failed (fresh: $rc); the old pane is kept"
  exit 1
fi
flog INFO "relaunched" event=fleet.relaunch.relaunched old_pane="$p" new_pane="$new" name="$name" account="$account"
echo "pane=$new name=$name"
