#!/usr/bin/env bash
# send.sh [--task] PANE|orchestrator [TEXT...]: send a message to the Claude Code session in
# fleet pane PANE, or the orchestrator's wherever he is, so it is submitted, not left
# in the input box. Raw `tmux send-keys TEXT Enter` reads as a paste and the Enter right
# after it can be lost, so the text
# goes in as a bracketed paste, is checked in the box, then Enter is pressed until
# the box empties (three times at most). Claude Code queues a message sent during
# a running turn. Text already in the box (AJ typing) is never touched. A pane
# stopped at a usage limit gets nothing: the resume service brings it back.
# TEXT "-" reads stdin.
# With --task, once delivered or queued to a pane whose live session is in
# finished.tsv, puts its row back in panes.tsv and drops its finish and open done
# report under the registry lock; `--task PANE` with no TEXT runs only the
# registry step and types nothing. Plain fleet send leaves the registry alone and
# notes on stderr in one line that the worker is marked finished and that --task
# gives new work. Every note goes to stderr; stdout keeps only the result line.
# A pane whose session the fleet replaced means its successor's (pane_of). While a move
# of it runs, the message waits up to FLEET_MOVE_WAIT_S (90) and then goes to whoever
# has the pane: the successor, or the old session when the move failed (#1303). One
# that cannot go in by then is kept in outbox/ and delivered later (kept_flush).
# Prints sent, queued (delivered into Claude Code's queue), kept (the fleet delivers it
# later: do not send it again), limited, waiting (a
# worker parked under the worker cap with no slot free), stopped (fleet stop --all), not-pasted (the box held
# text, the paste never showed, or another send held the pane past FLEET_SEND_WAIT),
# mixed (pasted beside text typed meanwhile: left unsent), held (still in the box
# after three Enters, or a dialog or AJ's typing took its place), retasked (with
# `--task PANE` alone) or not-finished (with `--task PANE` alone when the worker
# is not marked finished); exits 0 only for sent, queued, kept, retasked and
# not-finished, 2 for bad arguments.
# --kept FILE is kept_flush's: one try of a kept message.
set -u
FLEET_TARGET=fleet::send
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet send [--task] PANE|orchestrator [TEXT...] (TEXT - reads stdin; --task PANE alone updates the registry)"
MOVE_WAIT_S=$(num_env FLEET_MOVE_WAIT_S 90 0 600) || exit 2
task=0
# The kept message this process holds: its file, locked while this runs.
kept="" keptfd="" again=0
while (( $# )); do
  case $1 in
    -h | --help) printf '%s\n' "$usage"; exit 0 ;;
    --task) task=1; shift ;;
    --kept) (( $# == 2 )) || { err "$usage"; exit 2; }; kept=$2; break ;;
    -*) fleet_unknown_opt "$1" "$usage" ;;
    *) break ;;
  esac
done
# Its paste began and nobody saw it arrive: it may be in the pane, so it is never sent
# a second time. OUTBOX/unsure keeps it, and the doctor names it.
set_aside() { # WHY
  mkdir -p -- "$OUTBOX/unsure"
  mv -f -- "$kept" "$OUTBOX/unsure/" && rm -f -- "${kept:?}.pasted"
  flog ERROR "a message may or may not have arrived, and is not sent again: $1" event=fleet.send.unsure target="$target" name="${who:-}" file="$OUTBOX/unsure/${kept##*/}" chars="${#text}"
  kept=""
}
if [[ -n $kept ]]; then
  # Its sender may still be at it (then it holds the file), or have delivered it by now.
  { exec {keptfd}<"$kept"; } 2>/dev/null || exit 0
  flock -n "$keptfd" || exit 1
  [[ $kept -ef /proc/self/fd/$keptfd ]] || exit 0
  IFS=$'\t' read -r target task server who <"$kept"
  [[ $who != - ]] || who=""
  [[ $task == 1 ]] || task=0
  text=$(tail -n +2 -- "$kept")
  again=1
  if [[ -e $kept.pasted ]]; then
    set_aside "its sender was stopped while it pasted"
    exit 0
  fi
  now_server=$(fleet_server) || exit 1 # no tmux server: later
  # Pane ids start over with the server: the agent's name says who was meant. Its row
  # holds a number of the old server too until the agent is brought back: later, then.
  if [[ $target == %* && $server != "$now_server" ]]; then
    IFS=$'\t' read -r target sid < <(N=$who awk -F'\t' 'BEGIN { n = ENVIRON["N"] } n != "" && $2 "" == n "" { print $1 "\t" $4; exit }' "$REGISTRY" 2>/dev/null)
    if [[ $target != %* ]]; then
      target=gone
    elif ! pane_runs "$target" "$sid" || ! on_this_server "$sid"; then
      exit 1
    fi
  fi
  set -- "$target" "$text"
elif (( $# == 1 )); then
  fleet_guard_positional "$usage" 0 "$1"
elif (( $# == 2 )); then
  fleet_guard_positional "$usage" 0 "$1"
  fleet_guard_positional "$usage" 1 "$2"
elif (( $# > 2 )); then
  fleet_guard_positional "$usage" 0 "$1" "$2"
fi
(( $# >= 2 || (task && $# == 1) )) || { err "$usage"; exit 2; }
# A message wakes an agent. A kept one stays kept, and a report stays in fleet inbox.
if stop_refuses "message not sent"; then
  echo stopped # logcheck: ignore[stderr-for-errors] # the result line callers read; err has it on stderr
  exit 1
fi
target=$1
shift
[[ $target =~ ^%[0-9]+$ || $again == 1 ]] || orch_target "$target" || { err "a pane is %N, or orchestrator: $target"; exit 2; }
PLAIN_CHANGED=0
if (( $# )); then
  if [[ $1 == - && $# -eq 1 && $again == 0 ]]; then
    plain_text "pane=$target" || { err "the message could not be cleaned, so it is not sent"; exit 1; }
    text=$(printf '%s' "$PLAIN")
  else
    text="$*"
  fi
  [[ -n ${text//[[:space:]]/} ]] || { err "nothing to send"; exit 2; }
fi

# Write the message down before the wait: a sender that is stopped meanwhile (a tool's
# time limit) loses nothing. The orchestrator's goes by name, whichever pane he has by then.
keep() {
  local tmp to=$target srv agent
  mkdir -p -- "$OUTBOX"
  [[ -n $TAKEN_PANE && $TAKEN_PANE != "$(pane_of orchestrator)" ]] || to=orchestrator
  tmp=$(umask 077 && mktemp "$OUTBOX/.new-XXXXXX") || return 1
  { exec {keptfd}<"$tmp"; } 2>/dev/null && flock -n "$keptfd" &&
    { srv=$(fleet_server) agent=$(reg_field "$TAKEN_PANE" 2) || :; } &&
    printf '%s\t%s\t%s\t%s\n%s' "$to" "$task" "${srv:--}" "${agent:--}" "$text" >"$tmp" &&
    kept=$OUTBOX/$(date +%s%N)-$$.msg && mv -- "$tmp" "$kept" && {
    # The fleet's to deliver from here: a caller that stops this send must not repeat it.
    [[ -z ${FLEET_SEND_MARK:-} ]] || : 2>/dev/null >"$FLEET_SEND_MARK" || :
    # A finished agent's report: its row says so too, or fleet inbox would offer it again.
    [[ -z ${FLEET_SEND_REPORT:-} ]] || with_registry dr_set "${FLEET_SEND_REPORT%%$'\t'*}" "${FLEET_SEND_REPORT#*$'\t'}" kept ||
      flog ERROR "a kept report's row could not be updated: fleet inbox may offer it a second time" event=fleet.send.report_not_recorded target="$target"
    return 0
  }
  kept=""
  rm -f -- "${tmp:?}"
  return 1
}
unkeep() { [[ -z $kept ]] || rm -f -- "${kept:?}" "${kept:?}.pasted"; }
stays_kept() { # WHY: the fleet has the message and delivers it later
  rm -f -- "${kept:?}.pasted"
  (( again )) || flog INFO "message kept: the fleet delivers it later" event=fleet.send.kept target="$target" pane="${TAKEN_PANE:-none}" chars="${#text}" why="$1"
  echo kept
  exit "$again" # 1 tells kept_flush that it is not delivered yet
}
take=0
pane_take "$target" 0 || take=$?
if (( take == 75 && ! again )); then
  (( ! $# )) || keep || flog ERROR "a message that waits for a move could not be written down; only its sender holds it" event=fleet.send.not_written target="$target" chars="${#text}"
  flog INFO "message waits: the fleet is moving that pane's session" event=fleet.send.waits target="$target" pane="$TAKEN_PANE" wait_s="$MOVE_WAIT_S"
  take=0
  pane_take "$target" "$MOVE_WAIT_S" || take=$?
fi
p=$TAKEN_PANE
if (( take == 1 && again )) && ! orch_target "$target"; then
  # Whoever it was for has gone and nobody took over: the orchestrator reads it.
  for_whom=${who:-$target}
  tmp=$(umask 077 && mktemp "$OUTBOX/.new-XXXXXX") || exit 1
  if ! printf 'orchestrator\t0\t%s\t-\n[kept for %s, whose pane has gone] %s' "$now_server" "$for_whom" "$text" >"$tmp" ||
    ! mv -f -- "$tmp" "$kept"; then
    rm -f -- "${tmp:?}"
    exit 1
  fi
  flog WARN "a kept message's pane has gone; it goes to the orchestrator" event=fleet.send.redirected name="$for_whom" chars="${#text}"
  exit 0
elif (( take )); then
  [[ -z $kept ]] || stays_kept "$(case $take in 75) echo moving ;; 73) echo "no locks" ;; *) echo "no pane" ;; esac)"
  if (( take == 73 )); then
    flog ERROR "message not sent: the locks of the panes cannot be written" event=fleet.send.no_locks target="$target" dir="$FLEET_STATE/locks" chars="${#text}"
    err "$FLEET_STATE/locks cannot be written, so nothing was sent"
    exit 1
  fi
  if (( take == 75 )); then
    err "the fleet is moving the session in $target; nothing was sent, try again in a minute"
    exit 1
  fi
  err "no pane ${p:-for $target} on the fleet's tmux server ($FLEET_SOCK)"
  exit 2
fi
[[ $target != %* || $p == "$target" ]] || echo "note: the session of $target moved to $p" >&2
check_retask_conflict() {
  local conflict rc=0
  finished_here "$p" running || rc=$?
  if (( rc == 2 )); then
    err "finished.tsv (${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}) cannot be read"
    return 1
  fi
  if (( rc == 0 )) && [[ -n $FINISHED_NAME ]] && conflict=$(retask_conflict_pane "$FINISHED_NAME" "$FINISHED_SID"); then
    err "cannot retask $FINISHED_NAME in $p: another session holds $FINISHED_NAME in $conflict"
    return 1
  fi
}

retask_clean_if_any() {
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} _bak
  for _bak in "$REGISTRY.retask-bak."* "$fin.retask-bak."* "$DONE_REPORTS.retask-bak."*; do
    if [[ -e $_bak ]]; then
      with_registry retask_clean_backups
      break
    fi
  done
}

run_retask() { # [DELIVERED_STATUS]
  local delivered=${1:-} conflict="" rc=0
  conflict=$(with_registry retask_finished "$p" "$FINISHED_SID") || rc=$?
  (( rc == 0 )) && return 0
  if (( rc == 2 )); then
    flog ERROR "retask failed: another session holds the worker name" event=fleet.send.retask_failed pane="$p" name="$FINISHED_NAME" session="$FINISHED_SID" conflict="$conflict"
  elif (( rc == 3 )); then
    flog ERROR "retask failed: the pane no longer runs the session" event=fleet.send.retask_failed pane="$p" name="$FINISHED_NAME" session="$FINISHED_SID"
  else
    flog ERROR "retask failed: registry could not be updated" event=fleet.send.retask_failed pane="$p" name="$FINISHED_NAME" session="$FINISHED_SID" rc="$rc"
  fi
  if [[ -n $delivered ]]; then
    if (( rc == 2 )); then
      err "text was delivered ($delivered) to ${FINISHED_NAME:-$p} and must not be sent again, but another session holds $FINISHED_NAME in ${conflict:-another pane}"
    elif (( rc == 3 )); then
      err "text was delivered ($delivered) to ${FINISHED_NAME:-$p}, but the session ended, so it stays marked finished"
    else
      err "registry could not be updated; the text was delivered ($delivered) to ${FINISHED_NAME:-$p} and must not be sent again (run: fleet send --task $p)"
    fi
    echo "$delivered" # logcheck: ignore[stderr-for-errors] # the result line callers read; err has it on stderr
  elif (( rc == 2 )); then
    err "cannot retask ${FINISHED_NAME:-$p} in $p: another session holds $FINISHED_NAME in ${conflict:-another pane}"
  elif (( rc == 3 )); then
    err "cannot retask ${FINISHED_NAME:-$p} in $p: the session ended, so it stays marked finished"
  else
    err "registry could not be updated for ${FINISHED_NAME:-$p}; finished.tsv and panes.tsv are unchanged"
  fi
  return 1
}

if (( task && $# == 0 )); then
  fin_rc=0
  finished_here "$p" running || fin_rc=$?
  if (( fin_rc == 0 )); then
    check_retask_conflict || exit 1
    run_retask || exit 1
    echo retasked
    exit 0
  elif (( fin_rc == 2 )); then
    err "finished.tsv (${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}) cannot be read"
    exit 1
  fi
  if why=$(finished_miss_why "$p"); then
    err "worker in $p is still marked finished ($why)"
    exit 1
  fi
  retask_clean_if_any
  echo not-finished
  exit 0
fi
if (( task )) && ! check_retask_conflict; then
  # A kept one was accepted: it goes without the registry step (err said why).
  (( again )) || { unkeep; exit 1; }
  task=0
fi
# A worker parked at a limit wakes only into a free slot under the worker cap:
# a message would start its turn. Otherwise it waits, and gets nothing.
# One still inside its limit is left to the check below, which says limited.
name=$(reg_field "$p" 2)
# One text to one pane is one failure, however often it is tried (fleet schedule tries each pass).
try_key() {
  local h
  h=$(sha256sum <<<"$text") && printf 'send-%s-%s' "${p#%}" "${h:0:16}"
}
if [[ -n $name ]] && ! cap_wake "$(pane_config "$p")" "$name" "$p" && [[ $CAP_WHY == full ]]; then
  said=$(cap_said "$(pane_config "$p")")
  flog_change "$(try_key)" "waiting $(pane_who "$p")" WARN "message not sent: the worker waits its turn under the worker cap" event=fleet.send.not_sent pane="$p" name="$name" said="$said"
  [[ -z $kept ]] || stays_kept "waits its turn under the worker cap"
  err "$name in $p waits its turn: $said"
  echo waiting # logcheck: ignore[stderr-for-errors] # the result line callers read; err has it on stderr
  exit 1
fi
# Not inbox/: the resume service types every file there into its pane.
mkdir -p -- "$FLEET_STATE/send"
f=$(mktemp "$FLEET_STATE/send/msg-XXXXXX") || {
  cap_repark
  [[ -z $kept ]] || stays_kept "$FLEET_STATE/send cannot be written"
  err "cannot write in $FLEET_STATE/send"
  exit 1
}
printf '%s' "$text" >"$f" || {
  rm -f -- "${f:?}"
  cap_repark # the worker woken for it waits again
  flog_change "$(try_key)" not-written ERROR "message not sent: it could not be written whole" event=fleet.send.not_written pane="$p" chars="${#text}"
  [[ -z $kept ]] || stays_kept "$FLEET_STATE/send cannot be written"
  err "the message could not be written whole in $FLEET_STATE/send, so it is not sent"
  exit 1
}
[[ -z $kept ]] || export FLEET_SEND_MARK=$kept.pasted
got=$(inbox_deliver "$p" "$f" any)
rm -f -- "${f:?}"
if [[ $got == not-pasted && -n $kept && -e $kept.pasted ]]; then
  set_aside "it was pasted and did not show in time"
  got=held
fi
case $got in
  not-pasted | limited) ;; # nothing went in: a kept message stays kept, below
  *) unkeep; kept="" ;; # in the pane, or in its box beside what the user typed
esac
if [[ $got == sent || $got == queued ]]; then
  # The pane takes messages again: what did not reach it until now is closed first.
  for f in "$FLEET_STATE/repeats/send-${p#%}-"*; do [[ ! -f $f ]] || flog_change_end "${f##*/}"; done
  plain_said "pane=$p" # stdin's; the paste says it for words, and a held message is tried again
  flog INFO "message sent" event=fleet.send.sent pane="$p" chars="${#text}" result="$got"
  if (( task )); then
    fin_rc=0
    finished_here "$p" running || fin_rc=$?
    if (( fin_rc == 0 )); then
      run_retask "$got" || exit 1
    elif (( fin_rc == 2 )); then
      err "text was delivered ($got) to $p, but finished.tsv (${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}) cannot be read"
      echo "$got" # logcheck: ignore[stderr-for-errors] # the result line callers read; err has it on stderr
      exit 1
    elif why=$(finished_miss_why "$p"); then
      echo "note: text was delivered ($got) to $p, but the worker is still marked finished ($why)" >&2
    else
      retask_clean_if_any
    fi
  fi
else
  cap_repark # nothing started: it waits again
  flog_change "$(try_key)" "$got $(pane_who "$p")" WARN "message not sent" event=fleet.send.not_sent pane="$p" chars="${#text}" result="$got" text="${text:0:120}"
  [[ -z $kept ]] || stays_kept "$got"
fi
if (( ! task )); then
  fin_rc=0
  finished_here "$p" running || fin_rc=$?
  if (( fin_rc == 0 )); then
    echo "note: ${FINISHED_NAME:-the worker} in $p is marked finished; pass --task to give the worker new work" >&2
  elif (( fin_rc == 2 )); then
    echo "note: finished.tsv (${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}) cannot be read" >&2
  fi
fi
echo "$got"
[[ $got == sent || $got == queued ]]
