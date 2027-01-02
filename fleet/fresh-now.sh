#!/usr/bin/env bash
# fresh-now.sh [PANE...]: give each registered fleet pane (default: every one
# in panes.tsv) a fresh conversation in place: /clear, /remote-control (a
# cleared transcript records no Remote Control link, so the phone wall would
# lose its Open in Claude button), then the fresh-start preamble and its brief.
# A pane busy in a turn, or holding text AJ typed, is skipped and logged.
# When best_account (the first account with room) is another than the pane's, the pane is
# relaunched there instead (relaunch-fresh.sh), since /clear keeps its login.
set -u
FLEET_TARGET=fleet::fresh-now
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
! stop_refuses "no fresh sessions" || exit 1
in_place() { # p, name, brief, sid and account as the loop read them
  local txt new_sid got _
  if ! idle_empty "$(screen "$p")"; then
    cap_repark
    flog WARN "fresh session skipped: the pane is busy or holds typed text" event=fleet.fresh.skipped pane="$p" name="$name"
    echo "skipped: $name in $p (busy, or text in its prompt)"
    return 1
  fi
  txt="$FLEET_STATE/fresh-$name-$(date +%Y%m%d-%H%M).src"
  {
    fresh_preamble "had grown too large to keep resuming" && printf '\n\n' && cat "$brief" &&
      # A session started before launch.sh passed the rules gets them pasted (#317).
      if ! rules_in_prompt "$sid" && ! grep -q '^Resources: ' "$brief" 2>/dev/null; then
        printf '\n\n' && briefing_paths <"$here/brief-tail.md"
      fi
  } >"$txt" || {
    cap_repark
    flog ERROR "fresh session skipped: its brief could not be written whole" event=fleet.fresh.skipped pane="$p" name="$name" brief="$txt"
    echo "skipped: $name in $p (its brief could not be written whole)"
    return 1
  }
  if ! pane_locked "$p" type_enter "$p" "/clear"; then
    cap_repark
    flog WARN "fresh session skipped: /clear did not go in (AJ typed meanwhile, or another typer held the pane)" event=fleet.fresh.skipped pane="$p" name="$name"
    return 1
  fi
  wait_for "$p" 30 idle_empty || flog WARN "/clear did not come back to an empty prompt" event=fleet.fresh.prompt_not_back pane="$p" name="$name"
  # /clear starts a new session id in the same pane: the registry follows it.
  new_sid=""
  for _ in $(seq 20); do
    if new_sid=$(live_session "$p") && [[ $new_sid != "$sid" ]]; then
      set_session "$p" "$sid" "$new_sid" && break
      flog WARN "the new session id could not be recorded in the registry" event=fleet.fresh.session_not_recorded pane="$p" session_id="$new_sid"
      break
    fi
    new_sid=""
    sleep 0.5
  done
  [[ -n $new_sid ]] || flog WARN "no new session id after /clear; the registry keeps the old one" event=fleet.fresh.session_unknown pane="$p" name="$name"
  remote_control "$p" || flog WARN "remote control did not settle after /clear" event=fleet.remote_control.not_settled pane="$p" name="$name"
  got=$(deliver "$p" "$txt")
  flog INFO "fresh session via /clear" event=fleet.fresh.cleared pane="$p" name="$name" brief="$got"
  echo "fresh: $name in $p: $got"
}
want=" $* "
# The registry comes in on fd 3: a launch (wt.exe) drains stdin.
while IFS=$'\t' read -r -u 3 p name brief sid _ account; do
  [[ -n $p && -n $name && -n $brief ]] || continue
  [[ $# -gt 0 && $want != *" $p "* ]] && continue
  if ! pane_runs "$p" "$sid"; then
    flog WARN "fresh session skipped: the pane no longer runs its registered session" event=fleet.fresh.skipped pane="$p" name="$name" session_id="$sid"
    echo "skipped: $name in $p (not its registered session)"
    continue
  fi
  s=$(screen "$p")
  if ! idle_empty "$s"; then
    flog WARN "fresh session skipped: the pane is busy or holds typed text" event=fleet.fresh.skipped pane="$p" name="$name"
    echo "skipped: $name in $p (busy, or text in its prompt)"
    continue
  fi
  account=${account:-$FLEET_DEFAULT_CONFIG}
  best=$(cap_best_account "$(date +%s)" "$name" "$p")
  if [[ -n $best && $best != "$account" && $(account_id_of "$best") != "$(account_id_of "$account")" ]]; then
    out=$(FLEET_ACCOUNT=$best FLEET_WHY="had grown too large to keep resuming, and starts again on the preferred account with room" \
      bash "$here/relaunch-fresh.sh" "$p" "$name" "$brief" "none: carry on from the brief" </dev/null 3<&- 2>/dev/null)
    rc=$?
    if (( rc == 0 )); then
      flog INFO "fresh session on the preferred account with room" event=fleet.fresh.moved pane="$p" name="$name" from="$account" to="$best" result="$out"
      echo "fresh: $name moved to $best: $out"
    else
      flog WARN "fresh session not moved to the preferred account; the pane is kept" event=fleet.fresh.not_moved pane="$p" name="$name" from="$account" to="$best" rc="$rc"
      echo "skipped: $name in $p (relaunch on $best refused or failed; see fleet log)"
    fi
    continue
  fi
  # In place: a worker parked at a limit wakes only once its reset is due, into a
  # free slot here; a wake that then fails parks it again.
  if ! cap_wake "$account" "$name" "$p"; then
    if [[ $CAP_WHY == limit ]]; then
      flog INFO "fresh session skipped: the worker is parked at a limit until its reset" event=fleet.fresh.skipped pane="$p" name="$name"
      echo "skipped: $name in $p (at its limit until the reset)"
    else
      flog INFO "fresh session skipped: the worker waits its turn under the worker cap" event=fleet.fresh.skipped pane="$p" name="$name" said="$(cap_said "$account")"
      echo "skipped: $name in $p (waits its turn: $(cap_said "$account"))"
    fi
    continue
  fi
  # Held as a move holds it: a message typed between /clear and the brief would be lost
  # with the old conversation, or start the new one (#1303).
  pane_hold "$p" in_place
  (( $? != 75 )) || {
    cap_repark
    flog WARN "fresh session skipped: a message was on its way into the pane, or a move of it ran" event=fleet.fresh.skipped pane="$p" name="$name"
    echo "skipped: $name in $p (a message or a move holds it)"
  }
done 3< <(cat "$REGISTRY" 2>/dev/null)
