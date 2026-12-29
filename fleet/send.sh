#!/usr/bin/env bash
# send.sh [--task] PANE [TEXT...]: send a message to the Claude Code session in
# fleet pane PANE so it is submitted, not left in the input box. Raw `tmux send-keys
# TEXT Enter` reads as a paste and the Enter right after it can be lost, so the text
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
# Prints sent, queued (delivered into Claude Code's queue), limited, waiting (a
# worker parked under the worker cap with no slot free), not-pasted (the box held
# text, the paste never showed, or another send held the pane past FLEET_SEND_WAIT),
# mixed (pasted beside text typed meanwhile: left unsent), held (still in the box
# after three Enters, or a dialog or AJ's typing took its place), retasked (with
# `--task PANE` alone) or not-finished (with `--task PANE` alone when the worker
# is not marked finished); exits 0 only for sent, queued, retasked and
# not-finished, 2 for bad arguments.
set -u
FLEET_TARGET=fleet::send
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet send [--task] PANE [TEXT...] (TEXT - reads stdin; --task PANE alone updates the registry)"
task=0
while (( $# )); do
  case $1 in
    -h | --help) printf '%s\n' "$usage"; exit 0 ;;
    --task) task=1; shift ;;
    -*) fleet_unknown_opt "$1" "$usage" ;;
    *) break ;;
  esac
done
if (( $# == 1 )); then
  fleet_guard_positional "$usage" 0 "$1"
elif (( $# == 2 )); then
  fleet_guard_positional "$usage" 0 "$1"
  fleet_guard_positional "$usage" 1 "$2"
elif (( $# > 2 )); then
  fleet_guard_positional "$usage" 0 "$1" "$2"
fi
(( $# >= 2 || (task && $# == 1) )) || { err "$usage"; exit 2; }
p=$1
shift
[[ $p =~ ^%[0-9]+$ ]] || { err "a pane is %N: $p"; exit 2; }
# tmux 3.4 answers for a gone pane with an empty field and exit 0: the id decides.
[[ $(t display-message -p -t "$p" '#{pane_id}' 2>/dev/null) == "$p" ]] || { err "no pane $p on the fleet's tmux server ($FLEET_SOCK)"; exit 2; }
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
PLAIN_CHANGED=0
if [[ $1 == - && $# -eq 1 ]]; then plain_text "pane=$p" || { err "the message could not be cleaned, so it is not sent"; exit 1; }; text=$(printf '%s' "$PLAIN"); else text="$*"; fi
[[ -n ${text//[[:space:]]/} ]] || { err "nothing to send"; exit 2; }
if (( task )); then
  check_retask_conflict || exit 1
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
  err "$name in $p waits its turn: $said"
  echo waiting # logcheck: ignore[stderr-for-errors] # the result line callers read; err has it on stderr
  exit 1
fi
# Not inbox/: the resume service types every file there into its pane.
mkdir -p -- "$FLEET_STATE/send"
f=$(mktemp "$FLEET_STATE/send/msg-XXXXXX") || { cap_repark; err "cannot write in $FLEET_STATE/send"; exit 1; }
printf '%s' "$text" >"$f" || {
  rm -f -- "${f:?}"
  cap_repark # the worker woken for it waits again
  flog_change "$(try_key)" not-written ERROR "message not sent: it could not be written whole" event=fleet.send.not_written pane="$p" chars="${#text}"
  err "the message could not be written whole in $FLEET_STATE/send, so it is not sent"
  exit 1
}
got=$(inbox_deliver "$p" "$f" any)
rm -f -- "${f:?}"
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
