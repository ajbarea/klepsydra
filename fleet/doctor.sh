#!/usr/bin/env bash
# doctor.sh (`fleet doctor`): check the fleet's health and print one line per
# check, "ok", "warn" or "FAIL" with what was found; exits non-zero on any FAIL.
# Checks: the resume service is active and its last pass is recent; every
# registered pane and the orchestrator's has Remote Control on (the link its
# live session's fleet file holds, which is what the phone wall's Open in
# Claude uses); the phone wall answers on 127.0.0.1:8318 and through
# Tailscale Serve, unless prefs.json has it off; its usage readings are fresh (observed in the last 2
# minutes), or hold every settled answer in a busy session's transcript;
# a pane watcher is running, unless no agent runs (ok) or every live agent waits out a usage limit;
# paused agents (paused.tsv) are listed; each registered agent gets one verdict
# (running, finished, gone), and a finish is recorded in finished.tsv the first
# time it is seen, while the row stays until --prune; each config folder in FLEET_ACCOUNTS
# is logged in and the others match ~/.claude; the headless folder has its rules; the copies in ~/.claude
# (hooks, status line, launcher, cast) match the checkout; both memory slices
# have a MemoryMax, nest, and every fleet scope started since sits in its slice
# (a FAIL), and the caps fit this machine and the orchestrator's peak (a warning).
# The auth mode: subscription only, or subscription + headless credit,
# a warning while that credit is spent, until the reset its error named,
# and a FAIL when an interactive config folder sets an API key or helper.
# The heavy lock's holders (pid, command, age, scope, headless job) and the
# runs queued on it, with a warning when a holder is a bare sleep or outlived
# its headless job. The heavy pool: its size, the holders of slots 2..N,
# the line, and the last 24 hours of waits, warning on a wait past an hour, or
# when a worker and the orchestrator count different numbers of slots.
# Open Playwright MCP browsers (pid, owning session, idle time), with a warning
# past FLEET_BROWSER_IDLE_MIN, unless it is marked as waiting for the user, or for
# one whose MCP server is gone.
# agy's and Copilot's model lists, kept in models-<engine>.txt: a change is a
# warning to review routing in docs/engines.md for 3 days.
# The lock folder the hooks and launcher share (FAIL with the reason when they
# cannot lock; a warning when the fleet hook could not in the last hour).
# Worktrees whose pushes skip the CI gate's pre-push hook are a warning.
# The fleet guard: installed root-owned and the same as fleet/guard/
# (a warning when missing or stale, a FAIL when a session could change it).
# Briefs whose shared rules are out of date, and a second folder not logged in,
# are warnings.
# Open sessions stuck in "done" with no `ended` past FLEET_DONE_STALE_S (7200 s)
# are warnings with id, pane, launch_dir and age in hours (not the orchestrator,
# nor a Claude session outside the fleet's tmux, which fleet close refuses).
# The briefing sync: its failing streak in sync-briefing.state (ok when clear,
# warn on 1-2 failures or an unreadable/non-regular state path, FAIL from 3).
# The cleanup's daily report: what is finished, the room Windows build folders take, and a
# warning when none came for 36 hours or a part of it could not be looked at.
# AJ's needs-you.md: a line that reads as a choice the fleet can settle is a warning.
# With `--json FILE` (the fleet-doctor timer) it also writes the checks to FILE
# for the wall. A finding is logged when it is new or its detail changes, not at each run, by hand or by timer.
# What waits on the network, on Windows or on a slow sweep is asked in the background, all at the same time
# (ask), and each line comes when its answer does. FILE holds each check's time in ms, and the log each run's
# total with its slowest checks. A run that is stopped, by hand, by its unit or at its own limit of 100 s, still
# prints and writes what it found, and that it was cut short ("cut": true in FILE).
# The timer's run also tells the orchestrator of each new problem, once (doctor_tell.py, #1247).
# `put-off CHECK DAY WHY` keeps a warning quiet until that day (#1223).
# `--prune` instead removes finished agents' rows from panes.tsv, with a
# backup beside it, and runs no checks.
set -u
FLEET_TARGET=fleet::doctor
here=$(dirname "$(readlink -f "$0")")
# One /proc root for every check, lib.sh helper and child script: KLEPSYDRA_PROC,
# else FLEET_PROC, else /proc (tests point it at a fake tree, #846). Set before
# lib.sh, which reads FLEET_PROC as it loads.
proc_root=${KLEPSYDRA_PROC:-${FLEET_PROC:-/proc}}
proc_root=${proc_root%/}; proc_root=${proc_root:-/}
export FLEET_PROC=$proc_root KLEPSYDRA_PROC=$proc_root
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet doctor [--json FILE] [--prune] | fleet doctor put-off [CHECK DAY WHY... | --end CHECK]"
json="" prune=0
if [[ ${1:-} == put-off ]]; then FLEET_STATE=$FLEET_STATE exec python3 -I "$here/doctor_tell.py" "$@"; fi
run_args=("$@")
while (( $# )); do
  case $1 in
    -h | --help) echo "$usage"; exit 0 ;;
    --json)
      (( $# >= 2 )) && [[ -n $2 && $2 != -* ]] || { err "--json takes a file"; exit 2; }
      json=$2; shift 2 ;;
    --prune) prune=1; shift ;;
    -*) fleet_unknown_opt "$1" "$usage" ;;
    *) err "$usage"; exit 2 ;;
  esac
done
SYSTEMCTL=${FLEET_SYSTEMCTL:-systemctl}
JOURNALCTL=${FLEET_JOURNALCTL:-journalctl}
# The phone wall listens on Windows' loopback, which WSL reaches only through Windows' own curl.
CURL=${FLEET_CURL:-curl.exe}
TAILSCALE=${FLEET_TAILSCALE:-tailscale.exe}
PS=${FLEET_PS:-ps}
PHONE=${FLEET_PHONE:-http://127.0.0.1:8318}
BEAT_MAX_S=${FLEET_BEAT_MAX_S:-600}
FRESH_MAX_S=120
now=$(date +%s)
failed=0
ms_now() { MS_NOW=${EPOCHREALTIME//[!0-9]/} MS_NOW=${MS_NOW%???}; } # the clock in ms, without a process
ms_now
ran_from=$MS_NOW lap=$MS_NOW
# The report is what a --json run is for, so a reader that leaves does not end it. The timer's has SIGPIPE ignored anyway.
[[ -z $json ]] || trap '' PIPE
# Which of a run's two processes this is (see the keeper, below). With no folder there is one, and no background.
run_dir=${FLEET_DOCTOR_RUN-} role=checks
unset FLEET_DOCTOR_RUN
stopped=""
[[ -d $run_dir && ${run_dir##*/} == fleet-doctor.* ]] || run_dir=""
if [[ -z $run_dir ]] && (( ! prune )); then
  trap 'stopped=143' TERM # until the keeper has its own
  trap 'stopped=130' INT
  trap 'stopped=129' HUP
  run_dir=$(mktemp -d "${TMPDIR:-/tmp}/fleet-doctor.XXXXXX" 2>/dev/null) && role=keeper || run_dir=""
  if [[ $role != keeper ]]; then
    trap - TERM INT HUP
    [[ -z $stopped ]] || exit "$stopped"
  fi
fi
answers=""
[[ $role == keeper ]] || answers=$run_dir
# A keeper that was killed removes no folder, so its checks do, also when systemd ends them right after it.
# shellcheck disable=SC2329 # the trap below runs it
# It runs in the middle of whatever a stop met: a read with an IFS of its own, and systemd's TERM for its rm as well.
orphaned() { local parent=""; IFS=' ' read -r _ _ _ parent _ <"/proc/$$/stat"; [[ -n $parent && $parent != "$PPID" ]]; }
[[ -z $answers ]] || trap 'trap "" TERM INT HUP; orphaned && rm -rf -- "${run_dir:?}"' EXIT

# Each check's status at the last --json run.
declare -A was=() was_quit=()
if [[ $role == checks && -n $json && -f $json ]]; then
  while IFS=$'\t' read -r c s d; do
    [[ -n $c ]] || continue
    was[$c]=$s
    [[ $d != "put off until "* ]] || was[$c]=warn # a second miss still fails
    # A wall down because klepsydra was quit is no strike against it, nor one nobody could ask.
    [[ $d == "klepsydra is not running"* || $d == unknown:* ]] && was_quit[$c]=1
  done < <(jq -r '.checks[]? | [.check, .status, (.detail // "")] | @tsv' "$json" 2>/dev/null)
fi
results=()
declare -A reported=() still=()
# What doctor_tell.py keeps, by check and subject: since when each problem has stood, and what is put off
# (until which day, and why).
SEP=$'\x1f' tell_rows=()
declare -A stood=() off_day=() off_why=()
read_told() { # [SECONDS]
  local k c a d w
  [[ -e $FLEET_STATE/doctor-told.json || -e $FLEET_STATE/doctor-put-off.json ]] || return 0
  while IFS=$'\t' read -r k c a d w; do
    case $k in
      put) off_day[$c$SEP$a]=$d off_why[$c$SEP$a]=$w ;;
      since) stood[$c$SEP$a]=$d ;;
    esac
  done < <(FLEET_STATE=$FLEET_STATE timeout "${1:-15}" python3 -I "$here/doctor_tell.py" given 2>/dev/null)
}
[[ $role != checks ]] || read_told

# steady TEXT: TEXT without the numbers that move by themselves (an age, a size, a time of day, a count of
# runs), in STEADY. Every other number stays: a pane, a pull request or an exit code tells one trouble from another.
MOVING_RE='(^|[^A-Za-z0-9%#_./:-])(([0-9]{2}-[0-9]{2} )?[0-9]{1,2}:[0-9]{2}( [AP]M)?|[0-9]+/[0-9]+|([0-9]+ of ~?|[0-9]+ h )?[0-9]+(\.[0-9]+)? ?(s|min|h|days?|[MG]i?B|runs?|in line|waited))($|[^A-Za-z0-9/:-])'
steady() {
  local rest=$1
  STEADY=""
  while [[ $rest =~ $MOVING_RE ]]; do
    STEADY+=${rest%%"${BASH_REMATCH[0]}"*}${BASH_REMATCH[1]}
    rest=${BASH_REMATCH[8]}${rest#*"${BASH_REMATCH[0]}"}
  done
  STEADY+=$rest
}


# report STATUS CHECK DETAIL [KEY=VALUE...]: STATUS is ok, warn or FAIL, and the values are logged with it.
# Three of them are for the message to the orchestrator instead (doctor_tell.py):
#   who=user    only AJ can act; who=nobody: it passes by itself, or is told elsewhere (else the orchestrator acts)
#   do=COMMAND  what ends it
#   about=WHAT  what it is about, several with SEP between, when that is not DETAIL without its moving numbers:
#               one problem is told once, so nothing that changes from run to run belongs in it.
#               about=unread: the check could not look, so what it found before still stands
# Its time is what passed since the line before it, or TOOK, as the background job that asked measured it.
report() {
  local st=$1 check detail kv who=orchestrator how="" about="" left="" put="" STEADY MS_NOW ms=${TOOK:-}
  ms_now
  [[ -n $ms ]] || ms=$((MS_NOW - lap))
  check=$(tilde "$2") detail=$(tilde "$3")
  check=${check//[$'\t\r\n']/ } detail=${detail//[$'\t\r\n']/ }
  # While fleet stop --all holds, its own line says it: what it ended is no trouble of its own.
  if [[ -n ${HALTED:-} && $st != ok ]]; then
    case $check in agents | "pane watcher" | "remote control "*) st=ok detail="the fleet is stopped ($detail)" ;; esac
  fi
  local -a vals=() subjects=()
  for kv in "${@:4}"; do
    case $kv in
      who=*) who=${kv#who=} ;;
      do=*) how=$(tilde "${kv#do=}") ;;
      about=*) about=${kv#about=} ;;
      *) vals+=("$kv") ;;
    esac
  done
  how=${how//[$'\t\r\n']/ }
  if [[ $st != ok ]]; then
    [[ -n ${about//$SEP/} ]] || { steady "$detail"; about=$STEADY; }
    IFS=$SEP read -r -a subjects <<<"${about//[$'\t\r\n']/ }"
    for kv in "${subjects[@]}"; do
      [[ -n $kv ]] || continue
      if [[ $st == warn && -n ${off_day[$check$SEP$kv]-} ]]; then put+=$SEP$kv; else left+=$SEP$kv; fi
    done
    [[ -z $put ]] || tell_rows+=(put$'\t'"$check"$'\t'"$who"$'\t'"${how:--}"$'\t'"${put#"$SEP"}"$'\t'"$detail")
    [[ -z $left ]] || tell_rows+=("$st"$'\t'"$check"$'\t'"$who"$'\t'"${how:--}"$'\t'"${left#"$SEP"}"$'\t'"$detail")
    if [[ -n $put && -z $left ]]; then
      put=${put#"$SEP"} put=$check$SEP${put%%"$SEP"*}
      st=ok detail="put off until ${off_day[$put]} (${off_why[$put]}): $detail"
    else
      put=""
    fi
  fi
  results+=("$st"$'\t'"$check"$'\t'"$detail"$'\t'"$ms")
  [[ -z $answers ]] || printf '%s\n' "${results[-1]}" 2>/dev/null >>"$answers/lines" # for the keeper
  # Printed last, since the reader may be gone and end the run here. A --json run goes on, and says so once.
  printf '%-4s %s: %s\n' "$st" "$check" "$detail" || exec >/dev/null
  [[ $st == FAIL ]] && failed=1
  # The same trouble as at the last run, the timer's or one by hand, is not logged again; another
  # detail is. A check with several findings in one run has one count for each.
  local n=$(( ${reported["$check"]:-0} + 1 ))
  reported["$check"]=$n
  local key="doctor-$check-$n" why MET_F
  steady "$detail"
  why="$st $STEADY"
  flog_met_file "$key"
  still["${MET_F##*/}"]=1
  case $st in
    FAIL) flog_change "$key" "$why" ERROR "doctor: $check" event=fleet.doctor.check_failed check="$check" detail="$detail" "${vals[@]}" ;;
    warn) flog_change "$key" "$why" WARN "doctor: $check" event=fleet.doctor.check_warned check="$check" detail="$detail" "${vals[@]}" ;;
    # An ok detail can be a Remote Control link, which opens a session: not logged.
    # A check AJ switched off (its values hold switched=off) did not recover.
    ok)
      if [[ -n $put ]]; then
        flog_change "$key" "$why" INFO "doctor: $check is put off" event=fleet.doctor.check_put_off check="$check" detail="$detail" "${vals[@]}"
      elif [[ " ${vals[*]} " == *" switched=off "* ]]; then
        flog_change_end "$key" INFO "doctor: $check switched off" event=fleet.doctor.check_switched_off check="$check" "${vals[@]}"
      else
        flog_change_end "$key" INFO "doctor: $check recovered" event=fleet.doctor.check_recovered check="$check" "${vals[@]}"
      fi
      ;;
  esac
  ms_now
  lap=$MS_NOW
}

# ask NAMES COMMAND...: COMMAND, a function that reports, runs in the background with time limits of its own.
# NAMES is every check it answers for, one a line. take_answers gives its lines to report, here where the counts
# are kept, once it has ended; with "all" it waits for those still out. A check whose job ended, or could not
# write, before its last line came is unknown, never ok and never missing. With no folder to keep answers in,
# COMMAND runs at once instead.
asking=() usage_due="" wall_lost="" # usage_due: usage_check waits for both walls
declare -A asked_pid=() asked_names=()
ask() {
  local every=$1 check=${1%%$'\n'*}
  shift
  if [[ -z $answers ]]; then "$@"; return; fi
  printf '%s\n' "$every" >"$answers/$check.asked"
  (
    exec {answer_fd}>"$answers/$check.part" >/dev/null || exit
    unwritten=0
    ms_now
    lap=$MS_NOW
    # shellcheck disable=SC2329 # COMMAND calls it
    report() { # kept for replay: how many arguments, the time, the arguments, and a mark that they are whole
      ms_now
      { printf '%s\0' "$#" "$((MS_NOW - lap))" "$@" . >&"$answer_fd"; } 2>/dev/null || unwritten=1
      lap=$MS_NOW
    }
    "$@"
    (( unwritten )) || { printf 'end\0' >&"$answer_fd"; } 2>/dev/null || unwritten=1
    (( unwritten )) || mv -- "$answers/$check.part" "$answers/$check.done"
  ) &
  asking+=("$check") asked_pid[$check]=$! asked_names[$check]=$every
}
# replay FILE NAMES: the lines a job kept in FILE go to report, as far as they are whole; then each of NAMES
# without one is unknown, unless the job came to its end.
replay() {
  local -a kept=()
  local i=0 n name got=$'\n' TOOK=""
  [[ ! -f $1 ]] || mapfile -d '' -t kept <"$1"
  while [[ ${kept[i]-} =~ ^[1-9][0-9]?$ ]]; do
    n=${kept[i]}
    [[ ${kept[i + n + 2]-} == . ]] || break
    TOOK=${kept[i + 1]}
    report "${kept[@]:i+2:n}"
    got+=${kept[i + 3]}$'\n'
    i=$((i + n + 3))
  done
  [[ ${kept[i]-} != end ]] || return 0
  TOOK=0
  while IFS= read -r name; do
    [[ -z $name || $got == *$'\n'"$name"$'\n'* ]] || report warn "$name" "unknown: its check ended without an answer" about=unread
    [[ $name != "phone wall"* ]] || wall_lost=1
  done <<<"$2"
}
take_answers() { # [all]
  local check alive took
  local -a left
  while (( ${#asking[@]} )); do
    left=() took=0
    for check in "${asking[@]}"; do
      alive=0
      kill -0 "${asked_pid[$check]}" 2>/dev/null && alive=1 # asked before the look: an answer cannot come after it unseen
      if [[ ! -e $answers/$check.done ]] && (( alive )); then left+=("$check"); continue; fi
      unset "asked_pid[$check]"
      # Taken under another name first: the keeper replays what is .done when the run is cut short.
      mv -- "$answers/$check.done" "$answers/$check.taken" 2>/dev/null || mv -- "$answers/$check.part" "$answers/$check.taken" 2>/dev/null
      replay "$answers/$check.taken" "${asked_names[$check]}"
      rm -f -- "${answers:?}/$check.asked"
      took=1
    done
    asking=("${left[@]}")
    usage_when_due
    [[ ${1:-} == all ]] || return 0
    (( took || ! ${#asking[@]} )) && continue
    wait -n "${asked_pid[@]}" 2>/dev/null
    sleep 0.02
  done
  usage_when_due
}
usage_when_due() {
  [[ -n $usage_due && -z ${asked_pid[phone wall]-}${asked_pid[phone wall over Tailscale]-} ]] || return 0
  usage_due=""
  usage_check
  [[ -z $answers ]] || rm -f -- "${answers:?}/usage readings.asked"
}

# The report for the wall: one JSON object, put in place whole. CUT marks one of a run that did not end.
write_report() { # [CUT]
  local tmp=$json.tmp.$$ MS_NOW
  ms_now
  if printf '%s\n' "${results[@]}" | jq -R -s --argjson at "$now" --argjson failed "$failed" --argjson ms "$((MS_NOW - ran_from))" --arg cut "${1:-}" \
    '{v: 1, observed_at: $at, failed: $failed, ms: $ms, checks: [split("\n")[] | select(length > 0) | split("\t") | {status: .[0], check: .[1], detail: .[2], ms: (.[3] | tonumber)}]} + if $cut == "" then {} else {cut: true} end' >"$tmp"; then
    mv -f -- "$tmp" "$json"
  else
    rm -f -- "${tmp:?}"
    flog ERROR "doctor: could not write its report" event=fleet.doctor.report_not_written path="$json"
  fi
}

# The keeper: this process has the run's folder, its time limit and its signals, and the checks run in a second one
# below it. A trap in the checks' own shell would run in the middle of whatever function it met, with that
# function's variables, and bash 5.2 now and then loses a signal that comes while it starts a program. Here it
# only waits, so what a stopped run had found is shown, not lost, and the rest is unknown. The
# orchestrator is told nothing by such a run: a check that did not run found no trouble over.
end_run() { # STATUS
  trap '' TERM INT HUP PIPE # a reader that left (head) must not end this one before its folder is gone
  [[ $1 != 141 ]] || exec >/dev/null
  local i last="" f name waiting="" from=$ran_from MS_NOW
  local -a pids=()
  [[ -z $timer ]] || kill "$timer" 2>/dev/null
  checks=${checks:-${!:-}} # stopped between its start and the line after it
  # The whole session: a program outlives the shell that waits for it, and may start another meanwhile.
  for ((i = 0; i < 12; i++)); do
    [[ -n $checks ]] || break
    mapfile -t pids < <(pgrep -s "$checks")
    ! kill -0 "$checks" 2>/dev/null || pids+=("$checks") # not in its session yet
    (( ${#pids[@]} )) || break
    if (( i < 10 )); then kill "${pids[@]}" 2>/dev/null; else kill -KILL "${pids[@]}" 2>/dev/null; fi
    sleep 0.1
  done
  if [[ ! -e $run_dir/whole ]]; then
    ms_now
    mapfile -t results < <(cat -- "$run_dir/lines" 2>/dev/null)
    for f in "${results[@]}"; do [[ $f != FAIL$'\t'* ]] || failed=1; done
    (( ! ${#results[@]} )) || { last=${results[-1]#*$'\t'} last=${last%%$'\t'*}; }
    read_told 5
    for f in "$run_dir"/*.done; do
      [[ -e $f ]] || continue
      replay "$f" ""
      rm -f -- "${f%.done}.asked"
    done
    for f in "$run_dir"/*.asked; do
      [[ -e $f ]] || continue
      while IFS= read -r name; do waiting+=", $name"; done <"$f"
    done
    TOOK=0 report warn "doctor" "unknown past \"$last\": stopped after $(((MS_NOW - from) / 1000)) s with ${#results[@]} lines${waiting:+, no answer yet for: ${waiting#, }}" about=unread
    [[ -z $json ]] || write_report cut
  fi
  rm -rf -- "${run_dir:?}"
  exit "$1"
}
if [[ $role == keeper ]]; then
  timer="" ended="" checks=""
  trap 'end_run 143' TERM
  trap 'end_run 130' INT
  trap 'end_run 129' HUP
  [[ -z $stopped ]] || end_run "$stopped"
  # In a session of its own: a stop of the whole group (Ctrl-C, timeout) reaches the keeper alone, which ends them all.
  set +m # else setsid starts a process more, and the one waited for ends at once
  FLEET_DOCTOR_RUN=$run_dir setsid bash "$0" "${run_args[@]}" &
  checks=$!
  # A little under the unit's own limit (fleet-doctor.service), so a run too slow is told by what it found.
  if [[ -n $json ]]; then sleep "${FLEET_DOCTOR_LIMIT_S:-100}" >/dev/null 2>&1 & timer=$!; fi
  while :; do
    wait -n -p ended "$checks" ${timer:+"$timer"}
    rc=$?
    [[ -n $timer && ${ended-} == "$timer" ]] || break
    timer=""
    [[ -e $run_dir/whole ]] || end_run 124 # else it only tells the orchestrator yet
  done
  [[ -e $run_dir/whole ]] || end_run "$rc" # it died: its exit code alone does not say so
  trap '' TERM INT HUP
  [[ -z $timer ]] || kill "$timer" 2>/dev/null
  rm -rf -- "${run_dir:?}"
  exit "$rc"
fi

# In --json, debounces the wall's red: warns on the first failure and fails on two in a row.
# shellcheck disable=SC2329 # run through ask
report_debounced() { # CHECK DETAIL [KEY=VALUE...]
  local check detail
  check=$(tilde "$1") detail=$(tilde "$2")
  local key=${check//[$'\t\n']/ }
  local -a vals=("${@:3}")
  if [[ -n $json && ( -n ${was_quit[$key]-} || ( ${was[$key]-} != FAIL && ${was[$key]-} != warn ) ) ]]; then
    report warn "$check" "$detail" "${vals[@]}"
  else
    report FAIL "$check" "$detail" "${vals[@]}"
  fi
}

# Rows whose agent finished, as "PANE/SID<TAB>NAME" lines. A pane id alone is
# not a key: a restarted tmux server hands out %N again.
finished_rows() {
  local p name sid
  while IFS=$'\t' read -r p name _ sid _; do
    [[ -n $p && -n $name ]] || continue
    forget_resumed "$sid" "$name"
    [[ $(row_state "$p" "$sid") == finished ]] && printf '%s/%s\t%s\n' "$p" "$sid" "$name"
  done < <(cat "$REGISTRY" 2>/dev/null)
}
# Drop the rows finished_rows named from panes.tsv, keeping a backup.
# shellcheck disable=SC2329 # run through with_registry
prune_now() { # PANE/SID...
  local tmp bak key row
  local -a sure=()
  # Each finish is recorded before its row goes, as on a plain run; a row is
  # read again under the lock, so one resumed since finished_rows stays.
  for key in "$@"; do
    row=$(awk -F'\t' -v p="${key%%/*}" -v s="${key#*/}" '$1 == p && $4 == s { print; exit }' "$REGISTRY")
    [[ -n $row && $(row_state "${key%%/*}" "${key#*/}") == finished ]] || continue
    record_finished "$row" || return 1
    # Recorded, the row holds no pane ("-").
    sure+=("-/${key#*/}")
  done
  (( ${#sure[@]} )) || { echo none; return 0; }
  set -- "${sure[@]}"
  bak=$REGISTRY.bak-$(date +%Y%m%d-%H%M%S)
  cp -p -- "$REGISTRY" "$bak" || return 1
  tmp=$(mktemp "$REGISTRY.XXXXXX") || return 1
  awk -F'\t' -v drop="$*" 'BEGIN { n = split(drop, d, " "); for (i = 1; i <= n; i++) gone[d[i]] = 1 } !(($1 "/" $4) in gone)' "$REGISTRY" >"$tmp" &&
    mv -f -- "$tmp" "$REGISTRY" && printf '%s\n' "$bak" "$@"
}
if (( prune )); then
  mapfile -t rows < <(finished_rows)
  if (( ! ${#rows[@]} )); then
    echo "nothing to prune: no finished agent's row in panes.tsv"
    exit 0
  fi
  if ! out=$(with_registry prune_now "${rows[@]%%$'\t'*}"); then
    flog ERROR "doctor: prune failed" event=fleet.doctor.prune_failed registry="$REGISTRY"
    echo "could not prune $REGISTRY" >&2
    exit 1
  fi
  mapfile -t done_keys <<<"$out"
  bak=${done_keys[0]}
  for r in "${rows[@]}"; do
    key=${r%%$'\t'*}
    where=" (${key%%/*})"; [[ ${key%%/*} == - ]] && where=""
    if printf '%s\n' "${done_keys[@]:1}" | grep -qxF -- "-/${key#*/}"; then
      echo "pruned: ${r#*$'\t'}$where"
      flog INFO "doctor: pruned a finished agent's row" event=fleet.doctor.row_pruned pane="${key%%/*}" session="${key#*/}" name="${r#*$'\t'}"
    else
      echo "kept: ${r#*$'\t'}$where: it runs again"
      flog INFO "doctor: a row to prune runs again; kept" event=fleet.doctor.row_kept pane="${key%%/*}" session="${key#*/}" name="${r#*$'\t'}"
    fi
  done
  [[ $bak == none ]] || echo "backup: $(tilde "$bak")"
  exit 0
fi

# fleet stop --all: while it holds, agents that are gone are as they should be (report).
HALTED=""
if fleet_stopped; then
  HALTED=1
  report warn "fleet stop" "stopped since $STOPPED_AT, by $STOPPED_BY: $STOPPED_WHY (fleet start ends it)" about="$STOPPED_AT" do="fleet start"
fi
if $SYSTEMCTL --user is-active --quiet fleet-resume-at-reset.service 2>/dev/null; then
  report ok "resume service" "active"
else
  report FAIL "resume service" "not active: systemctl --user start fleet-resume-at-reset" do="systemctl --user start fleet-resume-at-reset"
fi
beat=$(stat -c %Y -- "$FLEET_STATE/resume.beat" 2>/dev/null || echo 0)
saw=$(head -1 "$FLEET_STATE/resume.beat" 2>/dev/null | sed 's/ at=.*//')
if (( now - beat <= BEAT_MAX_S )); then
  report ok "resume loop" "last pass $((now - beat)) s ago${saw:+: $saw}"
else
  report FAIL "resume loop" "$( ((beat)) && echo "last pass $((now - beat)) s ago" || echo "no pass recorded")" about=late do="systemctl --user restart fleet-resume-at-reset"
fi

# The worker cap: who runs on each account against its cap, and the
# priority order the resume service and fleet recover start the waiting in.
while IFS=$'\t' read -r cap_st cap_check cap_d; do
  cap_about=""
  [[ $cap_check == "worker cap order" ]] || cap_about="its count"
  report "$cap_st" "$cap_check" "$cap_d" about="$cap_about"
done < <(cap_doctor)

# The keepalive timer: its health and the last idle span, from its state.
IFS=$'\t' read -r ka_st ka_d < <(bash "$here/keepalive.sh" --doctor 2>/dev/null)
case $ka_d in # its line also holds times and the last run's result, which move
  *"timer not active"*) ka_about=timer ;;
  *"orchestrator down since"*) ka_about="the orchestrator" ;;
  *"; paused since"*) ka_about=paused ;;
  *"; last run"*) ka_about=late ;;
  *) ka_about="" ;;
esac
report "${ka_st:-FAIL}" "keepalive" "${ka_d:-fleet keepalive --doctor gave no answer}" about="$ka_about"

# The orchestrator's schedule: its timer, and a job held past 15 min.
IFS=$'\t' read -r sc_st sc_d < <(python3 -I "$here/schedule.py" --doctor 2>/dev/null)
sc_about="" sc_do=""
[[ $sc_st == warn ]] && sc_about=${sc_d%% *} sc_do="fleet schedule list"
[[ $sc_d == "timer not active"* ]] && sc_about=timer sc_do="fleet install, then fleet cutover" # it ends with a count of jobs
report "${sc_st:-FAIL}" "schedule" "${sc_d:-fleet schedule --doctor gave no answer}" about="$sc_about" do="$sc_do"

# The cleanup's daily report (fleet tidy report --save): how much is finished, how much room the
# Windows build folders take, and whether it still runs. No timer and no report: no line.
if [[ -e $FLEET_UNIT_DIR/fleet-tidy.timer || -d $FLEET_STATE/tidy ]]; then
  IFS=$'\t' read -r ti_st ti_d < <(FLEET_STATE=$FLEET_STATE timeout 20 python3 -I "$here/week.py" 2>/dev/null)
  # What is wrong stands among counts that change every day.
  ti_about=""
  for ti in "do not count" "no report yet" "not looked at" "none since"; do [[ ${ti_d-} != *"$ti"* ]] || ti_about+="$ti$SEP"; done
  report "${ti_st:-warn}" "cleanup report" "${ti_d:-the saved reports in $FLEET_STATE/tidy could not be read}" about="$ti_about" do="fleet tidy report --save"
fi

# The briefing sync: its failing streak, if any, from sync-briefing.state.
briefing_sync_check() {
  local dnow=${FLEET_NOW:-$now} f=${FLEET_STATE%/}/sync-briefing.state dir=${FLEET_STATE%/}
  [[ $dnow =~ ^[0-9]{1,15}$ ]] || dnow=$now
  dnow=$((10#$dnow))
  if [[ -L $f || ( -e $f && ! -f $f ) ]]; then
    report warn "briefing sync" "state file is not a regular file: $(tilde "$f")" file="$f"
    return 0
  fi
  local dir_err=""
  if [[ -e $dir && ! -d $dir ]]; then
    dir_err="state folder is not a directory: $(tilde "$dir")"
  elif [[ ( -d $dir && ! -w $dir ) || ( ! -e $dir && ! -w ${dir%/*} ) ]]; then
    dir_err="state folder is not writable: $(tilde "$dir")"
  fi
  if ! briefing_state_read "$f"; then
    if [[ -n $dir_err ]]; then
      report warn "briefing sync" "$dir_err" file="$f"
    else
      report ok "briefing sync" "no failing streak"
    fi
    return 0
  fi
  local age=$(( dnow - BSYNC_SINCE ))
  (( age < 0 )) && age=0
  local since_s age_s run_w=runs st=warn
  since_s=$(briefing_fmt_since "$BSYNC_SINCE" "$dnow")
  age_s=$(briefing_fmt_dur "$age")
  (( BSYNC_COUNT == 1 )) && run_w=run
  (( BSYNC_COUNT >= 3 )) && st=FAIL
  report "$st" "briefing sync" "failed $BSYNC_COUNT $run_w in a row since $since_s ($age_s): $BSYNC_REASON${dir_err:+; $dir_err}" \
    count="$BSYNC_COUNT" since="$BSYNC_SINCE" reason="$BSYNC_REASON" who=nobody # the sync tells him itself
}
briefing_sync_check

# AJ's needs-you list, read with the fleet guard's own rule (choice_ask). The guard sees
# only the commands it is given, so a line written by a script file or on another machine
# is caught here. No list on this machine: no line. The fleet's own alert lines carry a mark
# and are left out: they go when what they report ends. The warning names the line and the
# first words that make it a choice, not the rest: its detail goes to the log and the wall.
needs_you_check() {
  local f=${FLEET_NEEDS_YOU:-${FLEET_BRIEFING%/}/needs-you.md} out="" n keys asks
  [[ -e $f || -L $f ]] || return 0
  [[ ! -f $f ]] || out=$(timeout 20 /usr/bin/python3 -I -c '
import hashlib, re, sys
sys.path.insert(0, sys.argv[1])
import fleet_guard
with open(sys.argv[2], encoding="utf-8") as f:
    asks = [(n, fleet_guard.choice_ask(line), hashlib.sha256(line.strip().encode()).hexdigest()[:12]) for n, line in enumerate(f, 1)
            if not re.search("<!-- (ci:|keepalive|login-expired:|orchestrator-rotation)", line)]
asks = [(n, " ".join("".join(c if c.isprintable() else " " for c in why).split()), key) for n, why, key in asks if why]
keys = [key for _, _, key in asks]
asks = [f"line {n} (\"{why if len(why) <= 40 else why[:40] + chr(8230)}\")" for n, why, _ in asks]
print(len(asks), " ".join(keys), ", ".join(asks[:5]) + (", ..." if len(asks) > 5 else ""), sep="\t")
' "$here/guard" "$f" 2>/dev/null)
  if [[ ! $out =~ ^[0-9]+$'\t' ]]; then
    report warn "needs-you list" "$(tilde "$f") could not be checked" about=unread
  elif [[ $out == 0$'\t'* ]]; then
    report ok "needs-you list" "no line reads as a choice the fleet can settle"
  else
    # Each line by its own text: its number moves with every edit above it.
    IFS=$'\t' read -r n keys asks <<<"$out"
    report warn "needs-you list" "a choice the fleet can settle: $asks: settle it, or word it as the step only AJ can take ($(tilde "$f"))" count="$n" about="${keys// /$SEP}"
  fi
}
needs_you_check

# The newest live session file of tmux pane PANE.
session_of() {
  local f pane ended at best="" best_at=-1
  while IFS=$'\t' read -r f pane _ ended at _; do
    [[ $pane == "$1" && $ended == 0 ]] || continue
    (( ${at%.*} > best_at )) && best=$KLEPSYDRA_DIR/fleet/$f best_at=${at%.*}
  done < <(fleet_sessions_tsv)
  printf '%s' "$best"
}
orch=$(orchestrator)
panes=$(awk -F'\t' 'NF >= 3 { print $1 }' "$REGISTRY" 2>/dev/null)
# One read of every session file for the whole run: the checks below ask it per pane.
# shellcheck disable=SC2034 # read by fleet_sessions_tsv
SESSION_ROWS=$(fleet_sessions_tsv)
if [[ -s ${FLEET_STATE:-}/bad-sessions ]]; then
  bad_sessions=$(tr '\n' ' ' <"${FLEET_STATE:-}/bad-sessions" | sed 's/ $//')
  report warn "session files" "corrupt or truncated: $bad_sessions" files="$bad_sessions" about="${bad_sessions// /$SEP}"
else
  report ok "session files" "every session file parsed"
fi

# Limits as the fleet hook's StopFailure record dates them, else as the
# panes show them: one still at a limit OVERDUE_S past its reset was
# missed by the resume service; a reset time beside a limit
# wording LIMIT_RE does not know means Claude Code renamed its message again.
overdue="" unknown="" resets=""
for p in $orch $panes; do
  fleet_panes | grep -qx -- "$p" || continue
  s=$(screen "$p")
  busy "$s" && continue
  lnow=${FLEET_NOW:-$now} # tests set the clock
  # The fleet hook's StopFailure record dates the reset exactly.
  if ev=$(limit_event "$p") && r=${ev%%$'\t'*} && (( r > 0 )); then
    if (( lnow - r > ${FLEET_OVERDUE_S:-600} )); then
      overdue+="$p " resets+="$p:$(date -d "@$r" '+%H:%M') "
    fi
  elif l=$(limit_line "$s"); then
    # A dated reset is exact. A time-only one can be up to 24 h ahead, so it is
    # placed only for the 5-hour window, whose reset is at most 5 h ahead: today's
    # is tomorrow's when over 19 h past, yesterday's when over 5.5 h ahead.
    # Any other time-only reset cannot tell a missed reset from a later one.
    if grep -qE 'resets [A-Z][a-z]{2} [0-9]' <<<"$l"; then
      r=$(reset_epoch "$l" "$lnow") || continue
    elif grep -qE "hit your (5-hour|session) limit" <<<"$l"; then
      r=$(reset_epoch "$l" "$lnow" 68400) || continue
      if (( r - lnow > 19800 )); then
        r=$(reset_epoch "$l" "$(date -d "$(date -d "@$lnow" +%F) 12:00 yesterday" +%s)" 86400) || continue
      fi
    else
      continue
    fi
    if (( lnow - r > ${FLEET_OVERDUE_S:-600} )); then
      overdue+="$p " resets+="$p:$(date -d "@$r" '+%H:%M') "
    fi
  else
    # Only what came after the last prompt sent: an answered limit is past.
    # A stop's shape only ("hit ... limit", "limit reached"): Claude Code's
    # near-limit notices and the /fast dialog's limit also print a reset.
    split_screen "$s"
    { near 6 | awk '/^❯ / && !/^❯ \// { b = ""; next } { b = b $0 "\n" } END { printf "%s", b }'; printf '%s\n' "$BELOW"; } |
      grep -iE '(hit|reached)[^·]*limit|limit (hit|reached)' |
      grep -viE 'fast limit|used [0-9]+% of|approaching|now using' | grep -qE 'resets [A-Za-z0-9]' && unknown+="$p "
  fi
done
if [[ -n $overdue ]]; then
  report FAIL "limits" "still at a limit past its reset: ${overdue% } (the resume service missed it)" panes="${overdue% }" resets="${resets% }" overdue_s="${FLEET_OVERDUE_S:-600}" about="${overdue// /$SEP}"
elif [[ -n $unknown ]]; then
  report warn "limits" "a reset time shows beside a limit message the fleet does not recognise: ${unknown% } (LIMIT_RE in fleet/lib.sh)" panes="${unknown% }" about="${unknown// /$SEP}"
else
  report ok "limits" "no pane waits past its reset"
fi
declare -A dead=() # pane -> why its agent is dead though the pane is open (#288)
for p in $orch $panes; do
  who=$(reg_field "$p" 2)
  [[ $p == "$orch" ]] && who=orchestrator
  if ! fleet_panes | grep -qx "$p"; then
    # A worker's gone pane gets its one verdict from the agents check.
    [[ $p == "$orch" ]] && report FAIL "remote control $p ($who)" "the orchestrator's pane is gone" who=nobody # no one is there to be told; keepalive brings him back
    continue
  fi
  # Open with its agent dead: the session file still holds the link, so
  # the check below would pass. A shell in front gets a second look (a starting
  # command shows one for a moment). A worker's verdict is the agents check's.
  if why=$(pane_dead_why "$p") && { [[ $why != *prompt* ]] || { sleep "${FLEET_DEAD_RECHECK_S:-1}"; why=$(pane_dead_why "$p"); }; }; then
    flog WARN "doctor: pane open with its agent dead" event=fleet.doctor.agent_dead pane="$p" who="$who" reason="$why"
    dead[$p]=$why
    [[ $p == "$orch" ]] && report FAIL "remote control $p ($who)" "the pane is open but its agent is dead: $why" who=nobody
    continue
  fi
  f=$(session_of "$p")
  if [[ -z $f ]]; then
    report FAIL "remote control $p ($who)" "no live session file for the pane"
  elif url=$(jq -er '.remote_url // empty' "$f" 2>/dev/null); then
    report ok "remote control $p ($who)" "$url"
  else
    report FAIL "remote control $p ($who)" "off: the resume service turns it on at its next idle prompt" who=nobody
  fi
done

# Whether the wall at BASE answers: the pass or fail. A Windows program
# run from WSL now and then fails once at start, so a miss is tried again.
# A stalled probe (timeout or interop failure) is a warning, never a failure.
# When the app's log ends on its quit line (src-tauri/src/logging.rs) and no
# klepsydra.exe runs, the wall is down because AJ quit it, not broken: prints
# that time, local. A tasklist that cannot answer leaves it a failure.
TASKLIST=${FLEET_TASKLIST:-tasklist.exe}
# shellcheck disable=SC2329 # run through ask
app_quit_at() {
  local ts day procs
  ts=$(tail -n 1 -- "$KLEPSYDRA_DIR/logs/klepsydra.log" 2>/dev/null \
    | jq -r 'select(.target == "klepsydra" and (.message | startswith("klepsydra quitting"))) | .ts' 2>/dev/null)
  day=$(date -d "$ts" +%F 2>/dev/null) || return 1
  [[ -n $ts ]] || return 1
  # shellcheck disable=SC2086
  procs=$(timeout 10 $TASKLIST /FI "IMAGENAME eq klepsydra.exe" /NH 2>/dev/null) || return 1
  [[ ${procs,,} == *klepsydra.exe* ]] && return 1
  if [[ $day == $(date +%F) ]]; then date -d "$ts" '+%-I:%M %p'; else date -d "$ts" '+%b %-d, %-I:%M %p'; fi
}
# shellcheck disable=SC2329 # run through ask
phone() { # CHECK BASE
  local body rc wait_s=${FLEET_CURL_WAIT_S:-5}
  # shellcheck disable=SC2086
  body=$(timeout "$((wait_s + 2))" $CURL -fsS --max-time "$wait_s" "$2/fleet.json" 2>/dev/null)
  rc=$?
  if (( rc != 0 )); then
    if (( rc == 127 )); then
      report FAIL "$1" "cannot run the probe: ${CURL%% *} is not installed" url="$2/fleet.json"
      return
    fi
    sleep "${FLEET_RETRY_S:-2}"
    # shellcheck disable=SC2086
    body=$(timeout "$((wait_s + 2))" $CURL -fsS --max-time "$wait_s" "$2/fleet.json" 2>/dev/null)
    rc=$?
    if (( rc != 0 )); then
      local quit
      if quit=$(app_quit_at); then
        report warn "$1" "klepsydra is not running: it was quit at $quit, and the wall returns when it starts" url="$2/fleet.json" quit="$quit" who=nobody about=unread
        return
      fi
      # A stall twice running is as red as a refusal; only a missing program is at once.
      if (( rc == 127 )); then
        report FAIL "$1" "cannot run the probe: ${CURL%% *} is not installed" url="$2/fleet.json"
      elif (( rc == 124 || rc == 28 || rc == 126 )); then
        report_debounced "$1" "no answer from $2/fleet.json within ${wait_s} s (tried twice)" url="$2/fleet.json" about="no answer"
      else
        report_debounced "$1" "no answer from $2/fleet.json (tried twice)" url="$2/fleet.json" about="no answer"
      fi
      return
    fi
    # A miss the FAIL above does not cover: logged each time, to show how often.
    flog WARN "doctor: $1 answered only on the second try" event=fleet.doctor.second_try url="$2/fleet.json" curl="$CURL"
  fi
  # For the readings' age. One that cannot be kept is an answer that was lost.
  if [[ -z $answers ]]; then
    phone_body=${phone_body:-$body}
  elif [[ -n $body ]]; then
    printf '%s' "$body" 2>/dev/null >"$answers/$1.body" || { rm -f -- "${answers:?}/$1.body" 2>/dev/null; echo >"$answers/body.lost"; }
  fi
  report ok "$1" "answers at $2"
}
# Every setting the app keeps: a file that is not one JSON object is
# never overwritten, so nothing set in Settings is kept until it is fixed.
prefs_get theme >/dev/null
[[ $? == 2 ]] && report warn prefs "prefs.json does not read as one JSON object: theme, density, voices, zoom, layout and the other settings are not kept after a restart until it is fixed or removed" prefs="$KLEPSYDRA_DIR/prefs.json"
# The phone wall is AJ's to switch off: prefs.json's phone_wall, read
# as the wall reads it (src-tauri/src/phone.rs: a missing or unreadable file is off).
pw=$(prefs_get phone_wall)
case $? in
  2) report warn "phone wall" "prefs.json does not read as one JSON object, so the wall reads it as off: not checked" prefs="$KLEPSYDRA_DIR/prefs.json" who=nobody about=unread ;; # the line above tells it
  *) [[ $pw == true ]] || report ok "phone wall" "off (prefs.json phone_wall): not checked, nor over Tailscale" phone_wall="${pw:-missing}" switched=off ;;
esac
# shellcheck disable=SC2329 # run through ask
phone_over_tailscale() {
  local dns_out ts_rc dns serve_out serve_rc
  # shellcheck disable=SC2086
  dns_out=$(timeout 5 $TAILSCALE status --json 2>/dev/null)
  ts_rc=$?
  if (( ts_rc == 127 )); then
    report FAIL "phone wall over Tailscale" "Tailscale is not installed" who=user
  elif (( ts_rc == 124 || ts_rc == 126 )); then
    report_debounced "phone wall over Tailscale" "Tailscale did not answer within 5 s" about="no answer"
  else
    dns=$(jq -r '.Self.DNSName // empty' <<<"$dns_out" 2>/dev/null | sed 's/\.$//')
    # shellcheck disable=SC2086
    serve_out=$(timeout 5 $TAILSCALE serve status 2>/dev/null)
    serve_rc=$?
    if (( serve_rc == 124 || serve_rc == 126 || serve_rc == 127 )); then
      report_debounced "phone wall over Tailscale" "Tailscale Serve did not answer within 5 s" about="no answer"
    elif [[ -z $dns ]]; then
      report_debounced "phone wall over Tailscale" "Tailscale is not running or not logged in" who=user
    elif [[ -z $serve_out || $serve_out == *"No serve config"* ]]; then
      report_debounced "phone wall over Tailscale" "Tailscale Serve is not set up (README: Fleet on your phone)"
    else
      phone "phone wall over Tailscale" "https://$dns"
    fi
  fi
}
if [[ $pw == true ]]; then
  ask "phone wall" phone "phone wall" "$PHONE"
  ask "phone wall over Tailscale" phone_over_tailscale
  usage_due=1
  [[ -z $answers ]] || echo "usage readings" 2>/dev/null >"$answers/usage readings.asked"
fi

# The usage readings' age. Only an API answer refreshes its account's reading, so one ages while no turn
# runs, and all through a long command, with nothing broken (#1262). So an old reading is a warning only
# when a busy session of that account got an answer that is not in it. Missing readings, and a session
# that cannot be compared, are unknown, never fresh. A subagent's answers are in files of their own, not looked at.
# An answer counts once ANSWER_SETTLE_S old: the status line runs each 30 s, and brought the last answer
# of 52 real sessions in at most 36 s after it came (2026-12-31).
ANSWER_SETTLE_S=60
usage_check() { # after both walls: either's fleet.json will do
  local phone_body=${phone_body:-} newest="" by="" rows mid="" p age vals live sid tp got
  local acct label engine seen behind="" stale="" unknown="" other="" about="" said
  [[ -z $answers ]] || phone_body=$(cat -- "$answers/phone wall.body" 2>/dev/null || cat -- "$answers/phone wall over Tailscale.body" 2>/dev/null)
  if [[ -z $phone_body ]]; then
    [[ -z $wall_lost && ! -e $answers/body.lost ]] || report warn "usage readings" "unknown: no wall's answer came" about=unread
    return 0
  fi
  # First the newest reading and its account, then each session's account, engine, that account's newest reading (0: none) and its name.
  rows=$(jq -r '[.usage[]? | select(.observed_at | type == "number")] as $u | ($u | max_by(.observed_at)) as $n
    | ([$n.observed_at // "", $n.label // $n.account // ""] | @tsv),
      (.sessions[]? | (.account | objects) as $a | [.session_id, $a.id // "-", .engine // "claude",
        ([$u[] | select(.account == $a.id) | .observed_at] | max // 0 | floor), $a.label // $a.id] | @tsv)' <<<"$phone_body" 2>/dev/null)
  IFS=$'\t' read -r newest by <<<"$rows"
  live=$(fleet_panes)
  for p in $orch $panes; do
    grep -qx -- "$p" <<<"$live" && busy "$(screen "$p")" && mid+="$p "
  done
  mid=${mid% }
  if [[ -z $newest ]]; then
    report warn "usage readings" "fleet.json holds none: their age is unknown" now="$now" mid_turn="$mid"
    return 0
  fi
  age=$((now - ${newest%.*}))
  vals=(observed_at="${newest%.*}" now="$now" max_s="$FRESH_MAX_S" account="$by" mid_turn="$mid")
  if (( age < -FRESH_MAX_S )); then
    report warn "usage readings" "observed $((-age)) s in the future: a clock is off" "${vals[@]}"
    return 0
  fi
  for p in $mid; do
    acct="" label="" engine="" seen=""
    sid=$(live_session "$p") || { unknown+="; unknown for $p: it has no live session file"; continue; }
    IFS=$'\t' read -r _ acct engine seen label < <(grep -m1 -- "^$sid"$'\t' <<<"$rows")
    if [[ -n $engine && $engine != claude ]]; then other+="$p "; continue; fi
    if [[ -z $acct || $acct == - ]]; then unknown+="; unknown for $p: the wall names no account for it"; continue; fi
    (( now - seen > FRESH_MAX_S )) || continue
    tp=$(orch_transcript "$sid" | grep -m1 .) || { unknown+="; unknown for $p: its transcript is not found"; continue; }
    got=$(answer_by "$tp" "$((now - ANSWER_SETTLE_S))") || { unknown+="; unknown for $p: its transcript does not read"; continue; }
    (( got > seen )) || continue
    answer_moved "$sid" "$got" <<<"$phone_body" && continue
    if (( seen )); then said="observed $((now - seen)) s ago"; else said="has no reading"; fi
    stale+="; stale: $label $said, though $p got an answer $((now - got)) s ago"
    behind+="$p:$label:$seen:$got "
    [[ $SEP$about == *"$SEP$label$SEP"* ]] || about+=$label$SEP
  done
  [[ -z $unknown ]] || about+=unread
  if [[ -n $stale$unknown ]]; then
    stale+=$unknown
    report warn "usage readings" "${stale#; }" "${vals[@]}" behind="${behind% }" about="$about"
  elif (( age <= FRESH_MAX_S )); then
    report ok "usage readings" "observed $age s ago ($by)" "${vals[@]}"
  elif [[ -z $mid ]]; then
    report ok "usage readings" "observed $age s ago; no pane runs a turn, so none refreshes them" "${vals[@]}"
  elif [[ -n $other ]]; then
    report ok "usage readings" "observed $age s ago; ${other% } runs another engine, so its answers are not compared" "${vals[@]}"
  else
    report ok "usage readings" "observed $age s ago; they hold every settled answer in the transcript of $mid" "${vals[@]}"
  fi
}

# Two accounts: each config folder logged in, the others in step with ~/.claude.
for dir in $FLEET_ACCOUNTS; do
  if login_expired "$dir"; then
    st=warn
    [[ $dir == "$FLEET_DEFAULT_CONFIG" ]] && st=FAIL
    report "$st" "account $dir" "login expired, so the fleet skips it: $(login_cmd "$dir")" who=user do="$(login_cmd "$dir")"
  elif id=$(account_of "$dir"); then
    report ok "account $dir" "logged in: $(account_label "$id")"
  elif [[ $dir == "$FLEET_DEFAULT_CONFIG" ]]; then
    report FAIL "account $dir" "not logged in: claude auth login" who=user do="claude auth login"
  else
    report warn "account $dir" "not logged in, so the fleet runs on one account: CLAUDE_CONFIG_DIR=$dir claude auth login" who=user do="CLAUDE_CONFIG_DIR=$dir claude auth login"
  fi
  if [[ $dir != "$FLEET_DEFAULT_CONFIG" && -d $dir ]]; then
    if drift=$(bash "$here/accounts-sync.sh" --check "$dir" 2>/dev/null); then
      report ok "settings $dir" "in step with $FLEET_DEFAULT_CONFIG"
    else
      # Nothing listed: the sync did not run there (a link to the first folder, say).
      if [[ -n $drift ]]; then drift="$(grep -c . <<<"$drift") differences"; else drift="it cannot be compared, and the sync says why"; fi
      report FAIL "settings $dir" "$drift: fleet accounts sync" about=drift do="fleet accounts sync"
    fi
  fi
  # Where the login's organization sends settings, the managed guard entry is skipped (#988).
  # With no guard installed there is nothing to reach: guard_check says that.
  guard_installed || continue
  if [[ $dir == "$FLEET_DEFAULT_CONFIG" ]]; then guard_fix="add fleet/guard/50-fleet-guard.json's PreToolUse entry to its settings.json (the sync never writes this folder)"; else guard_fix="fleet accounts sync"; fi
  case $(guard_reach "$dir") in
    managed) ;;
    own) report ok "fleet guard $dir" "its organization's settings replace the managed entry; the folder's own settings run the guard" ;;
    unread) report warn "fleet guard $dir" "remote-settings.json cannot be read; the folder's own settings run the guard, unless its organization stops them" about=unread ;;
    stopped) report FAIL "fleet guard $dir" "its organization's settings stop the guard's hook, so no session there is guarded: only the organization's admin can change that (docs/fleet-guard.md)" who=user ;;
    *) report FAIL "fleet guard $dir" "its organization's settings replace the managed entry and the folder's own do not run the guard, so no session there is guarded: $guard_fix" do="$guard_fix" ;;
  esac
done

# The folder headless jobs run on has ~/.claude's rules (#1255); a PC without one hears nothing.
if [[ -d $FLEET_HEADLESS_CONFIG && ! $FLEET_HEADLESS_CONFIG -ef $FLEET_DEFAULT_CONFIG ]]; then
  if drift=$(bash "$here/accounts-sync.sh" --headless --check 2>/dev/null); then
    report ok "headless folder $FLEET_HEADLESS_CONFIG" "it lacks nothing of $FLEET_DEFAULT_CONFIG's CLAUDE.md and deny rules"
  else
    drift=${drift:-it cannot be compared, and the sync says why} drift=${drift//differs: /} about=""
    [[ $drift != *"/CLAUDE.md is not a link"* ]] || about+=CLAUDE.md$SEP
    [[ $drift != *"/settings.json "* ]] || about+=settings.json$SEP
    report FAIL "headless folder $FLEET_HEADLESS_CONFIG" "${drift//$'\n'/; }: fleet accounts sync --headless" about="${about:-drift}" do="fleet accounts sync --headless"
  fi
fi

# Each role's preferred account: a live pane left on another while its own has room.
now=$(date +%s) away=""
for p in $orch $panes; do
  fleet_panes | grep -qx -- "$p" || continue
  if [[ $p == "$orch" ]]; then
    pref=${FLEET_HEPH_ACCOUNTS%% *} c=$(heph_config) who=orchestrator
  else
    pref=${FLEET_ACCOUNTS%% *} c=$(pane_config "$p") who=$(reg_field "$p" 2)
  fi
  pref_id=$(account_of "$pref") || continue
  [[ $c != "$pref" && $(account_id_of "$c") != "$pref_id" ]] || continue
  back_room "$pref_id" "$now" || continue
  # Its account may run no more workers just now: it stays where it is, as asked.
  [[ $p == "$orch" ]] || cap_check "$pref" "$who" "$p" || continue
  away+="$p ($who, prefers $(account_label "$pref_id")) "
done
if [[ -n $away ]]; then
  report warn "preferred accounts" "on another account while their own has room: ${away% } (each moves back at its next finished turn)" who=nobody
else
  report ok "preferred accounts" "every pane on its role's preferred account, or that one is short of room or runs all the workers it may"
fi

# Each live card's face and its terminal's voice: keryx speaks in the face (docs/faces.md).
voice_voices=${KERYX_VOICES:-${XDG_CACHE_HOME:-$HOME/.cache}/keryx/voices.json}
# What keryx speaks is its hold in voices.json (a `keryx voice` pick outranks the
# session's KERYX_VOICE); the session's KERYX_VOICE stands in when it holds none.
while IFS=$'\t' read -r _ expected pid start ended; do
  [[ $ended == 0 && $expected != '?' && $pid =~ ^[1-9][0-9]*$ ]] || continue
  actual=""
  [[ -r $voice_voices ]] &&
    actual=$(jq -r --arg h "$pid:$start" '.holders[$h].voice // empty | strings' "$voice_voices" 2>/dev/null)
  [[ -n $actual ]] || actual=$(proc_env "$pid" "$proc_root" | sed -n 's/^KERYX_VOICE=//p' | head -n 1)
  [[ -n $actual && $actual != "$expected" ]] || continue
  report warn "voice $pid" "card has $expected but terminal has $actual" \
    pid="$pid" expected="$expected" actual="$actual"
done < <(fleet_rows "$KLEPSYDRA_DIR/fleet" '[(.face | or_q),
  ((.claude.pid // "-") | tostring | or_q), ((.claude.start // "-") | tostring | or_q), (if .ended then 1 else 0 end)]')

# CI reds routed to an agent wait in its inbox for an idle prompt; an hour is too long.
stale_inbox=$(find "$FLEET_STATE/inbox" -mindepth 2 -maxdepth 2 -name '*.txt' -type f -mmin +60 -printf '%P ' 2>/dev/null)
if [[ -n $stale_inbox ]]; then
  report warn "CI inbox" "undelivered over an hour (the agent never sat idle): ${stale_inbox% }" about="${stale_inbox// /$SEP}"
else
  report ok "CI inbox" "nothing waiting over an hour"
fi

# The pane watcher unit: once installed it should always run.
if $SYSTEMCTL --user cat fleet-watch.service >/dev/null 2>&1; then
  wstate=$($SYSTEMCTL --user is-active fleet-watch.service 2>/dev/null)
  if [[ $wstate == active ]]; then report ok "pane watcher unit" "fleet-watch.service runs"
  else report FAIL "pane watcher unit" "fleet-watch.service is ${wstate:-unknown}: systemctl --user enable --now fleet-watch.service (fleet handoff --resume does it)" state="$wstate" do="systemctl --user enable --now fleet-watch.service"; fi
fi
# Processes running watch-panes.sh itself (bash, then the script), not a shell that names it.
watchers=$($PS -eo args= 2>/dev/null | awk '$1 ~ /(^|\/)bash$/ && $2 ~ /(^|\/)watch-panes\.sh$/ { $1 = $2 = ""; sub(/^ +/, ""); printf "%s;", $0 }')
# None running is expected while no agent runs, and while every live agent waits out a usage limit:
# a watcher would wake at once on each limited pane.
if [[ -n $watchers ]]; then
  report ok "pane watcher" "watching ${watchers%;}"
else
  limited="" resets="" free=""
  for p in $panes; do
    fleet_panes | grep -qx -- "$p" || continue
    s=$(screen "$p")
    # Limited as the limits check holds it: the screen's limit line, else the
    # hook's StopFailure record, whose reset is then its own epoch (a weekly
    # reset can be days away, so its day shows unless it is today).
    if l=$(pane_limited "$p" "$s"); then
      limited+="$p "
      r=$(reset_label "${l%%$'\t'*}" "${l#*$'\t'}" "${FLEET_NOW:-$now}")
      [[ -n $r && ", $resets" != *", ${r#resets }, "* ]] && resets+="${r#resets }, "
    else
      free+="$p "
    fi
  done
  limited=${limited% } resets=${resets%, } free=${free% }
  if [[ -z $limited && -z $free ]]; then
    report ok "pane watcher" "no agents to watch"
  elif [[ -n $limited && -z $free ]]; then
    report warn "pane watcher" "none running while every agent waits out a usage limit (resets ${resets:-at an unknown time}): start one after the reset" limited="$limited" resets="$resets" who=nobody
  else
    report FAIL "pane watcher" "none running: the orchestrator is not woken when an agent finishes; start the watcher unit: systemctl --user restart fleet-watch.service (fleet handoff --resume does it)" limited="$limited" not_limited="$free" about="none running" do="systemctl --user restart fleet-watch.service"
  fi
fi
# Registered agents, one verdict per row: a session gone without an end
# (after a hard shutdown, all of them) is a FAIL for `fleet recover`; one that
# finished cleanly is a warn until its row is pruned.
gone="" gone_names="" done_=""
while IFS= read -r row; do
  IFS=$'\t' read -r p name _ sid _ <<<"$row"
  [[ -n $p && -n $name ]] || continue
  # The row's finish and unpause records follow its session's own file first.
  forget_resumed "$sid" "$name"
  state=$(row_state "$p" "$sid")
  # A pane open with its agent dead is gone, unless that agent had finished.
  [[ -n ${dead[$p]:-} && $state != finished ]] && state=gone
  # Running as its /clear successor: the row names that session from now on,
  # as recover's repair does, so the successor's own end decides.
  if [[ $state == running ]] && ! session_alive "$sid" && succ=$(row_successor "$p" "$sid") && [[ -n $succ ]]; then
    if set_session "$p" "$sid" "$succ"; then
      flog INFO "registry repaired" event=fleet.registry.repaired pane="$p" name="$name" session="$succ" by=doctor
    fi
  fi
  case $state in
    finished)
      done_+="$name "
      # Recorded on first sight, so the finish outlives the session's file.
      with_registry record_finished "$row" || flog WARN "doctor: could not record a finished row" event=fleet.registry.finish_not_recorded name="$name"
      ;;
    gone) gone_names+="$name$SEP" gone+="$name${dead[$p]:+ (pane $p open, ${dead[$p]})} " ;;
  esac
done < <(cat "$REGISTRY" 2>/dev/null)
if [[ -n $gone ]]; then
  report FAIL "agents" "sessions gone: ${gone% }: fleet recover" about="$gone_names" do="fleet recover"
elif [[ -n $done_ ]]; then
  report warn "agents" "finished, still in panes.tsv: ${done_% }: fleet doctor --prune" about="${done_// /$SEP}" do="fleet doctor --prune"
else
  report ok "agents" "every registered session runs"
fi
[[ -n $gone && -n $done_ ]] && report warn "finished agents" "still in panes.tsv: ${done_% }: fleet doctor --prune" about="${done_// /$SEP}" do="fleet doctor --prune"
# Agents set aside (paused.tsv, `fleet pause`): listed, never a failure.
paused=$(awk -F'\t' '$1 != "" && $1 !~ /^#/ { printf "%s, ", $1 }' "${FLEET_PAUSED:-$FLEET_STATE/paused.tsv}" 2>/dev/null)
[[ -n $paused ]] && report ok "paused agents" "${paused%, }: fleet unpause NAME brings one back" paused="${paused%, }"
# Reports `fleet done` could not deliver, and finished panes left open and
# unread (done-reports.tsv; `fleet close NAME` clears a row).
undelivered="" unread="" lost="" closes="" panes_now=$(fleet_panes)
# shellcheck disable=SC2034 # _ absorbs the optional 5th column (the report text)
while IFS=$'\t' read -r at rname rpane rresult _; do
  [[ $at =~ ^[0-9]+$ ]] || continue
  if [[ $rresult == pending ]] && (( now - at <= 300 )); then
    : # its send is still running
  elif [[ $rresult != sent && $rresult != queued && $rresult != kept && $rresult != delivered && $rresult != acked ]]; then
    undelivered+="$rname ($rresult), " lost+="$rname$SEP"
  elif (( now - at > ${FLEET_UNREAD_S:-1800} )) && grep -qx -- "$rpane" <<<"$panes_now"; then
    unread+="$rname ($rpane, $(( (now - at) / 60 )) min), " closes+="${closes:+$SEP}$rname"
  fi
done < <(cat "$DONE_REPORTS" 2>/dev/null)
if [[ -n $undelivered ]]; then
  report warn "done reports" "not delivered to the orchestrator: ${undelivered%, }: fleet inbox (or queue file's Running now); fleet close NAME once read" undelivered="${undelivered%, }" about="$lost" do="fleet inbox"
elif [[ -n $unread ]]; then
  report warn "done reports" "finished and left open, report unread for over $(( ${FLEET_UNREAD_S:-1800} / 60 )) min: ${unread%, }: fleet close NAME" unread="${unread%, }" about="$closes" do="fleet inbox --all, and once read fleet close ${closes//$SEP/; fleet close }"
else
  report ok "done reports" "no finished agent's report waits, undelivered or unread"
fi
# Messages `fleet send` kept because a move outlasted its wait (#1303): the resume service
# delivers them within a pass or two. In unsure/: one whose sender was stopped mid-paste.
kept_old=$(find "$OUTBOX" -maxdepth 1 -name '*.msg' -mmin "+${FLEET_KEPT_MIN:-10}" 2>/dev/null | wc -l)
kept_unsure=$(find "$OUTBOX/unsure" -maxdepth 1 -name '*.msg' 2>/dev/null | wc -l)
kept_unsure_said="$kept_unsure may or may not have arrived (stopped or not seen in the middle of its paste) and are not sent again: read and delete $(tilde "$OUTBOX/unsure") (kept 30 days)"
if (( kept_old )); then
  report warn "kept messages" "$kept_old waited over ${FLEET_KEPT_MIN:-10} min for a pane that takes them: $(tilde "$OUTBOX") (the resume service tries each pass)$( (( ! kept_unsure )) || echo "; $kept_unsure_said")" waiting="$kept_old" unsure="$kept_unsure"
elif (( kept_unsure )); then
  report warn "kept messages" "$kept_unsure_said" unsure="$kept_unsure"
else
  report ok "kept messages" "no message waits for a pane that is being moved"
fi
# The orchestrator's state file, which a new one reads first (#451): one file, and its old name a link to it.
orch_state=$(orch_file_state)
case $orch_state in
  both) report FAIL "state file" "$(orch_file_said both)" state=both about="$ORCH_FILE$SEP$ORCH_FILE_OLD" do="diff $(tilde "$ORCH_FILE") $(tilde "$ORCH_FILE_OLD")" ;;
  gone) report FAIL "state file" "$(orch_file_said gone)" state=gone about="$ORCH_FILE" ;;
  odd) report warn "state file" "$(orch_file_said odd)" state=odd about="$ORCH_FILE$SEP$ORCH_FILE_OLD" ;;
  unmoved) report warn "state file" "$(orch_file_said unmoved)" state=unmoved about="$ORCH_FILE_OLD" do="fleet install" ;;
  *) report ok "state file" "$(orch_file_said "$orch_state")" state="$orch_state" ;;
esac
# Open sessions stuck in "done" (no ended record) past FLEET_DONE_STALE_S (7200 s):
# the orchestrator reads their report and closes them (#883).
done_sessions_check() {
  local stale_s=${FLEET_DONE_STALE_S:-7200} dnow=${FLEET_NOW:-$now}
  [[ $stale_s =~ ^[0-9]{1,15}$ ]] || stale_s=7200
  stale_s=$((10#$stale_s))
  [[ $dnow =~ ^[0-9]{1,15}$ ]] || dnow=$now
  dnow=$((10#$dnow))
  local f at pane dir age tenths hrs item list="" ids="" count=0 i
  local -a info=()
  local osid="" orch engine sock
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  while IFS=$'\t' read -r f at pane dir orch engine sock; do
    [[ $at =~ ^[0-9]{1,15}$ ]] || continue
    # Only what fleet close can close: never the orchestrator, and a Claude
    # session only in the fleet's tmux (AJ's own sessions idle for hours).
    [[ $orch == 1 || ( -n $osid && ${f%.json} == "$osid" ) ]] && continue
    [[ $engine == claude && ( $pane == - || ( $sock != - && ${sock##*/} != "$FLEET_SOCK" ) ) ]] && continue
    at=$((10#$at))
    (( dnow - at > stale_s )) || continue
    age=$((dnow - at))
    tenths=$((age * 10 / 3600))
    if (( tenths >= 10 && tenths % 10 == 0 )); then
      hrs="$((tenths / 10)) h"
    else
      hrs="$((tenths / 10)).$((tenths % 10)) h"
    fi
    info=()
    [[ $pane == - ]] || info+=("pane $pane")
    [[ $dir == - ]] || info+=("$dir")
    info+=("$hrs")
    item="${f:0:8} (${info[0]}"
    for ((i = 1; i < ${#info[@]}; i++)); do item+=", ${info[$i]}"; done
    item+=")"
    list+="$item; " ids+="${f:0:8}$SEP"
    count=$((count + 1))
  done < <(fleet_rows "$KLEPSYDRA_DIR/fleet" \
    'select(.state == "done" and .ended == null and (.state_at | type) == "number") | [(.state_at | floor), ((.tmux | objects | .pane | strings | gsub("[\t\r\n]"; " ") | select(length > 0)) // "-"), ((.launch_dir | strings | gsub("[\t\r\n]"; " ") | select(length > 0)) // "-"), (if .orchestrator == true then "1" else "0" end), ((.engine | strings | select(length > 0) | gsub("[\t\r\n]"; " ")) // "claude"), ((.tmux | objects | .socket | strings | gsub("[\t\r\n]"; " ") | select(length > 0)) // "-")]')
  local thresh="${stale_s} s"
  (( stale_s >= 3600 && stale_s % 3600 == 0 )) && thresh="$((stale_s / 3600)) h"
  if [[ -n $list ]]; then
    report warn "done sessions" "open and done over $thresh: ${list%; } (read report and fleet close ID)" count="$count" max_s="$stale_s" about="$ids"
  else
    report ok "done sessions" "no open session done over $thresh" max_s="$stale_s"
  fi
}
done_sessions_check
mapfile -t briefs < <(awk -F'\t' 'NF >= 3 { print $3 }' "$REGISTRY" 2>/dev/null)
if (( ! ${#briefs[@]} )); then
  report ok "briefs" "no registered agents"
elif stale=$(bash "$here/brief.sh" --check "${briefs[@]}" 2>/dev/null); then
  report ok "briefs" "no registered brief carries shared rules (launch.sh puts them in the system prompt)"
else
  olds="" files=""
  for f in "${briefs[@]}"; do
    grep -qxF -- "stale: ${f##*/}" <<<"$stale" && olds+="${f##*/}$SEP" files+=" $f"
  done
  report warn "briefs" "$(tr '\n' ' ' <<<"$stale")(fleet brief --check)" about="$olds" do="fleet brief --refresh$files"
fi

# The heavy lock: who holds it, since when, and from which scope
# or headless job. A flock belongs to an open file, so its holders are the
# processes with the lock file open that are not queued on it. /proc/locks
# cannot say: it hides a lock whose taker has exited, which is how heavy.sh
# takes it (a flock(1) on its open file). So a non-blocking try says whether it
# is held (it takes a free lock for an instant), and a process blocked in the
# kernel's lock wait, or the parent of one (heavy.sh waiting through its flock),
# is queued. A holder that is a bare sleep, or whose headless job has ended,
# holds it for nobody: a warning naming the pid to stop (a job's orphaned
# sleep can hold it while other jobs queue behind it).
heavy_lock_check() {
  local lock=${FLEET_HEAVY_LOCK:-/tmp/fleet-heavy.lock} real p q rc comm args age cg job st jpid wchan what=() bad=() stop="" waiting=0
  local -a open=() stat=()
  local -A waiter=()
  local up hz env up_file=$proc_root/uptime
  [[ -e $up_file ]] || up_file=/proc/uptime
  { read -r up _ <"$up_file"; } 2>/dev/null; up=${up%.*}; hz=$(getconf CLK_TCK 2>/dev/null || echo 100)
  real=$(readlink -f -- "$lock" 2>/dev/null) && [[ -f $real ]] || { report ok "heavy lock" "free"; return; }
  # flock exits 1 only when another holds it; other codes are its own failures.
  flock -n "$real" true 2>/dev/null; rc=$?
  (( rc == 0 )) && { report ok "heavy lock" "free"; return; }
  (( rc == 1 )) || { report warn "heavy lock" "could not try $lock (flock exit $rc)" lock="$lock"; return; }
  mapfile -t open < <(find "$proc_root"/[0-9]*/fd -maxdepth 1 -lname "$real" -printf '%h\n' 2>/dev/null | awk -F/ '{ print $(NF - 1) }' | sort -un)
  for p in "${open[@]}"; do
    wchan=$(cat "$proc_root/$p/wchan" 2>/dev/null)
    if [[ $wchan == *lock_inode_wait* ]]; then
      waiter[$p]=1 waiting=$((waiting + 1))
      p=$(awk '$1 == "PPid:" { print $2 }' "$proc_root/$p/status" 2>/dev/null) && [[ -n $p ]] && waiter[$p]=1
    fi
  done
  for p in "${open[@]}"; do
    [[ -n ${waiter[$p]-} || ! -d $proc_root/$p ]] && continue
    comm=$(cat "$proc_root/$p/comm" 2>/dev/null) || continue
    args=$({ tr '\0[:cntrl:]' '  ' <"$proc_root/$p/cmdline"; } 2>/dev/null | cut -c1-80) args=${args% }
    # Its age from its start (the 20th field after the name), in clock ticks.
    age="" stat=()
    { read -r st <"$proc_root/$p/stat"; } 2>/dev/null && read -r -a stat <<<"${st##*) }"
    [[ ${stat[19]-} =~ ^[0-9]+$ ]] && age=$(( up - stat[19] / hz ))
    cg=$(proc_cgroup "$p") cg=${cg##*/}
    # Its headless job: the job's variables, which every process the job
    # starts inherits, else the scope headless.sh named for it.
    job=""
    env=$(proc_env "$p")
    [[ $'\n'$env$'\n' == *$'\nKLEPSYDRA_HEADLESS=1\n'* ]] && job=$(sed -n 's/^KLEPSYDRA_AGENT=//p' <<<"$env" | head -n 1)
    [[ -z $job && $cg =~ ^fleet-headless-(.+)-[0-9]+\.scope$ ]] && job=${BASH_REMATCH[1]}
    q="pid $p ($args), ${age:-?} s, ${cg:-no scope}${job:+, job $job}"
    what+=("$q")
    if [[ $comm == sleep ]]; then
      bad+=("pid $p is a bare sleep ($args, ${age:-?} s${job:+, job $job}): kill $p") stop+=" $p"
    elif [[ -n $job && $job =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ && -f $FLEET_STATE/headless/$job/job.json ]]; then
      # Ended only on its record's word: a job this state folder does not hold is not judged.
      st=$(jq -r '.state // ""' "$FLEET_STATE/headless/$job/job.json" 2>/dev/null)
      jpid=$(cat "$FLEET_STATE/headless/$job/pid" 2>/dev/null)
      if [[ $st != running ]] || { [[ $jpid =~ ^[0-9]+$ ]] && ! kill -0 "$jpid" 2>/dev/null; }; then
        bad+=("pid $p outlived its job $job (${st:-no state}; $args, ${age:-?} s): kill $p") stop+=" $p"
      fi
    fi
  done
  local queued="" list
  (( waiting )) && queued="; $waiting queued"
  if (( ${#bad[@]} )); then
    list=$(printf '%s; ' "${bad[@]}")
    report warn "heavy lock" "held for nobody: ${list%; }$queued" lock="$lock" about="${stop// /$SEP}" do="kill$stop"
  elif (( ${#what[@]} )); then
    list=$(printf '%s; ' "${what[@]}")
    report ok "heavy lock" "held by ${list%; }$queued" lock="$lock"
  else
    report ok "heavy lock" "held by a process this user cannot see${queued}" lock="$lock"
  fi
}
heavy_lock_check

# The heavy pool: its size from this machine, who holds slots 2..N (the
# line above is slot 1), how many wait in line, and the last 24 hours of waits
# from heavy.sh's run log. A waiter in line past FLEET_HEAVY_WAIT_WARN_MIN
# minutes (60) warns.
heavy_pool_check() {
  local lock=${FLEET_HEAVY_LOCK:-/tmp/fleet-heavy.lock} log size n=1 k f rc pid est cur start rest t exp l q fd st
  local -a args=()
  local held=() stopped=() about="" line=0 oldest=0 now=$EPOCHSECONDS warn_min=${FLEET_HEAVY_WAIT_WARN_MIN:-60} level=ok stats
  [[ $warn_min =~ ^[0-9]+$ ]] || warn_min=60
  [[ -L $lock ]] && lock=$(readlink -f -- "$lock")
  log=${FLEET_HEAVY_LOG:-${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}/heavy-runs.tsv}
  size=$(FLEET_HEAVY_PROBE=1 FLEET_HEAVY_LOCK=$lock bash "$here/heavy.sh" 2>/dev/null </dev/null) || size=""
  [[ $size =~ slots=([0-9]+) ]] && n=${BASH_REMATCH[1]}
  [[ $size =~ cap_mib=([0-9]+)\ cpus=([0-9]+) ]] && size="$n slots (${BASH_REMATCH[1]} MiB cap, ${BASH_REMATCH[2]} CPUs)" || size="$n slots"
  # Every slot file there is: a caller sized for more slots than this shell may hold them.
  for f in "$lock".[0-9]*; do
    k=${f##*.}
    [[ -f $f && $k =~ ^[0-9]+$ ]] || continue
    flock -n "$f" true 2>/dev/null; rc=$?
    (( rc == 1 )) || continue
    pid="" est="" cur="" start="" rest=""
    { read -r pid est cur _ start rest <"$lock.d/run.$k"; } 2>/dev/null
    args=()
    [[ $pid =~ ^[1-9][0-9]*$ ]] && { mapfile -d '' args <"$proc_root/$pid/cmdline"; } 2>/dev/null
    # A pid reused after its heavy.sh was killed outright is not the holder.
    if [[ " ${args[*]} " == *"heavy.sh "* && $start =~ ^[0-9]+$ ]]; then
      held+=("slot $k pid $pid (${rest:0:60}, $(( (now - start) / 60 )) min, ${cur:-?} of ~${est:-?} MiB)")
    else
      held+=("slot $k held by the first in line, waiting")
    fi
  done
  # A waiter is live as heavy.sh judges it: until the expiry it rewrites every
  # poll, and while its pid lives when it shares this pid namespace. The
  # ticket's name holds its arrival in microseconds and its pid.
  local tns myns
  myns=$(readlink "$proc_root/self/ns/pid" 2>/dev/null)
  [[ -n $myns ]] || myns=$(readlink /proc/self/ns/pid 2>/dev/null)
  myns=${myns//[!0-9]/}
  for t in "$lock.d"/w.*; do
    [[ -e $t ]] || continue
    exp="" tns=""
    { read -r exp tns _ <"$t"; } 2>/dev/null
    if [[ ! $exp =~ ^[0-9]+$ ]] || (( now > exp )); then continue; fi
    [[ -d $proc_root/${t##*.} || $tns != "${myns:-0}" ]] || continue
    line=$((line + 1))
    t=${t#"$lock.d"/w.}; t=${t%%.*}
    [[ $t =~ ^[0-9]{16}$ ]] || continue
    t=$(( 10#$t / 1000000 ))
    (( oldest == 0 || t < oldest )) && oldest=$t
  done
  (( line && (now - oldest) / 60 >= warn_min )) && level=warn about="the line"
  # A stopped process (Ctrl-Z, SIGSTOP) holding a pool file's flock holds its
  # slot, or the door every admission needs, until it is continued or killed.
  # One walk for all of them: the pool files are listed once, since /tmp can hold tens of thousands of names
  # and there are as many open files again (#1158: 20 s of a 26 s run).
  local -a pool=() which=()
  for f in "$lock" "$lock".[0-9]* "$lock.door"; do
    [[ -e $f ]] || continue
    (( ${#which[@]} )) && which+=(-o)
    which+=(-samefile "$f" -printf "${#pool[@]} %p\\n") pool+=("${f##*/}")
  done
  while (( ${#pool[@]} )) && read -r k l; do
    q=${l#"$proc_root"/}; fd=${q##*/}; q=${q%%/*}
    grep -q '^lock:' "$proc_root/$q/fdinfo/$fd" 2>/dev/null || continue
    st=$(cat "$proc_root/$q/stat" 2>/dev/null) st=${st##*) }
    [[ ${st:0:1} == [Tt] ]] && stopped+=("pid $q holds ${pool[k]} stopped: kill -CONT $q or kill $q") about+="$SEP$q"
  done < <(find -L "$proc_root"/[0-9]*/fd -maxdepth 1 \( "${which[@]}" \) 2>/dev/null)
  (( ${#stopped[@]} )) && level=warn
  local logs=()
  [[ -r $log.1 ]] && logs+=("$log.1")
  logs+=("$log")
  stats=$(awk -F'\t' -v since=$((now - 86400)) '$1 >= since { n++; if ($3 > 0) { w++; s += $3; if ($3 > m) { m = $3; why = $8 } } }
    END { if (!n) { print "no runs logged"; exit }
          printf "%d runs, %d waited %d min in all", n, w, s / 60; if (w) printf " (longest %d min, for %s)", m / 60, why }' \
    "${logs[@]}" 2>/dev/null)
  local list=""
  (( ${#stopped[@]} )) && list=$(printf '%s; ' "${stopped[@]}")
  (( ${#held[@]} )) && list+=$(printf '%s; ' "${held[@]}")
  report "$level" "heavy pool" "$size; ${list}$line in line$( (( line )) && printf ' (first waiting %d min)' $(( (now - oldest) / 60 )) ); last 24 h: ${stats:-no run log}" lock="$lock" about="$about"
}
heavy_pool_check
take_answers

# Open Playwright MCP browsers: pid, owning session (its fleet file's
# session id by the claude pid, else that pid) and idle time (since its profile
# last changed). One idle past FLEET_BROWSER_IDLE_MIN minutes (30) warns, unless
# its session marked it as waiting for the user (--list's last column, a mark
# under a day old, #1343); one whose MCP server is gone warns (the resume service closes it).
browser_check() {
  local min=${FLEET_BROWSER_IDLE_MIN:-30} idle_max pid server claude idle dir wait who f list="" warned=0 idle_ones="" cpid pane name sock ended
  [[ $min =~ ^[0-9]+$ ]] || min=30
  idle_max=$((min * 60))
  while IFS=$'\t' read -r pid server claude idle dir wait _; do
    [[ -n $pid ]] || continue
    who="claude $claude"
    if [[ $claude == - ]]; then who="no session"
    else
      while IFS=$'\t' read -r f pane sock ended _ cpid _; do
        [[ $cpid == "$claude" && $ended == 0 ]] || continue
        # The agent holding it: its registry name, the orchestrator in the orchestrator's
        # pane; only for a pane on the fleet's own tmux server.
        name=""
        if [[ $pane == %* ]] && fleet_socket "$sock"; then
          [[ $pane == "$(orchestrator)" ]] && name="the orchestrator" || name=$(reg_field "$pane" 2)
        fi
        who=${name:+held by $name}
        who=${who:-session ${f:0:8}}
        break
      done < <(fleet_sessions_tsv)
    fi
    list+="pid $pid ($who, idle $( [[ $idle == - ]] && echo '?' || echo "$((idle / 60)) min")"
    if [[ $server == - ]]; then list+=", its MCP server is gone"; warned=1
    elif [[ $wait == waiting ]]; then list+=", waiting for the user"
    elif [[ $idle != - ]] && (( idle >= idle_max )); then list+=", past $min min"; warned=1 idle_ones+="$pid$SEP"; fi
    list+="); "
  done < <(bash "${FLEET_BROWSER_SCRIPT:-${here%/fleet}/hooks/klepsydra-browser.sh}" --list 2>/dev/null </dev/null)
  if [[ -z $list ]]; then report ok "MCP browsers" "none open"
  elif (( warned )); then
    who=nobody # the resume service closes the ones left without a server
    [[ -z $idle_ones ]] || who=orchestrator
    report warn "MCP browsers" "${list%; } (the resume service closes one whose server is gone; an idle one closes with browser_close in its session, or a kill of its pid)" who="$who" about="${idle_ones:-no server}"
  else report ok "MCP browsers" "${list%; }"; fi
}
browser_check

# The browser hooks in each account's settings: an entry without `|| true`
# could block every browser call when the installed script misreads its mode,
# so it fails; one of the two not registered, or a script without --pre-tool, warns.
# Beside them the Playwright server's own idle limit (#1273), which closes a window
# nobody came back to: it is off for a visible window unless the settings give one
# in milliseconds, and 0 turns it off (--idle-timeout, playwright-mcp's README).
browser_hook_check() {
  local dir cmds ungated="" unregistered="" n=0 script=$FLEET_HOOK_DIR/klepsydra-browser.sh stops ms unlimited="" limits=""
  for dir in $FLEET_ACCOUNTS; do
    [[ -f $dir/settings.json ]] || continue
    n=$((n + 1))
    cmds=$(jq -r '.hooks.PreToolUse[]?.hooks[]?.command | strings | select(test("klepsydra-browser\\.sh"))' "$dir/settings.json" 2>/dev/null)
    stops=$(jq -r '.hooks.Stop[]?.hooks[]?.command | strings | select(test("klepsydra-browser\\.sh --stop"))' "$dir/settings.json" 2>/dev/null)
    ms=$(jq -r '.env.PLAYWRIGHT_MCP_IDLE_TIMEOUT // "" | tostring' "$dir/settings.json" 2>/dev/null)
    # Past 2^31 - 1 a Node timer fires at once.
    if [[ $ms =~ ^[1-9][0-9]{0,9}$ ]] && (( ms <= 2147483647 )); then
      if (( ms < 60000 )); then ms="$(( (ms + 999) / 1000 )) s"; else ms="$(( ms / 60000 )) min"; fi
      [[ "/$limits" == *"/$ms/"* ]] || limits+="$ms/"
    else unlimited+="$(tilde "$dir") "; fi
    # One that can block says so, whether or not the other is there.
    if printf '%s\n' "$cmds" "$stops" | grep . | grep -qv -- '|| true$'; then ungated+="$(tilde "$dir") "
    elif [[ -z $cmds || -z $stops ]]; then unregistered+="$(tilde "$dir") "; fi
  done
  if (( !n )); then return 0
  elif [[ -n $ungated ]]; then report FAIL "browser hook" "can block every browser call or hold every turn in ${ungated% } (no || true): fleet install" do="fleet install"
  elif [[ -n $unregistered ]]; then report warn "browser hook" "not registered in ${unregistered% }: fleet install" do="fleet install"
  elif ! bash "$script" --pre-tool </dev/null >/dev/null 2>&1; then report warn "browser hook" "$(tilde "$script") has no --pre-tool: fleet install" do="fleet install"
  elif ! bash "$script" --stop </dev/null >/dev/null 2>&1; then report warn "browser hook" "$(tilde "$script") has no --stop: fleet install" do="fleet install"
  else report ok "browser hook" "registered in $n accounts; it never blocks a browser call or a turn"; fi
  if [[ -n $unlimited ]]; then
    report warn "browser idle limit" "none that works in settings.json of ${unlimited% }: an agent's forgotten window stays open; add \"PLAYWRIGHT_MCP_IDLE_TIMEOUT\": \"7200000\" (2 hours) to env in its settings.json"
  else
    limits=${limits%/}
    report ok "browser idle limit" "a window nobody uses closes after ${limits//\// or }"
  fi
}
browser_hook_check

# Voices: the saved mode has been applied to keryx (the resume service
# applies a change within a pass; a mode left unapplied says why).
if v=$(bash "$here/voices.sh" --check 2>/dev/null); then
  report ok "voices" "$v"
else
  report warn "voices" "${v:-could not compare}" do="fleet voices"
fi
# Every fleet scope and both memory slices, read in one call: each
# unit's tasks, slice and memory cap, in the blocks systemctl separates with a
# blank line (a property's place within a block is systemctl's, so Id is read
# wherever it falls). A scope gone since list-units shows as inactive, with no slice.
declare -A tasks_now=() tasks_cap=() in_slice=() mem_cap=() active=()
mapfile -t scopes < <($SYSTEMCTL --user list-units --type=scope --no-legend --plain 'fleet-*' 2>/dev/null | awk '$1 ~ /^fleet-.*[.]scope$/ { print $1 }')
u="" tn="" tc="" sl="" mc="" st=""
while IFS= read -r line; do
  if [[ -z $line ]]; then
    [[ -n $u ]] && tasks_now[$u]=$tn tasks_cap[$u]=$tc in_slice[$u]=$sl mem_cap[$u]=$mc active[$u]=$st
    u="" tn="" tc="" sl="" mc="" st=""
    continue
  fi
  case ${line%%=*} in
    Id) u=${line#*=} ;; TasksCurrent) tn=${line#*=} ;; TasksMax) tc=${line#*=} ;; Slice) sl=${line#*=} ;; MemoryMax) mc=${line#*=} ;; ActiveState) st=${line#*=} ;;
  esac
done < <($SYSTEMCTL --user show -p Id -p TasksCurrent -p TasksMax -p Slice -p MemoryMax -p ActiveState "$FLEET_SLICE" "$FLEET_WORKER_SLICE" "${scopes[@]}" 2>/dev/null; echo)
# Each fleet session's scope against its task cap: past TASKS_WARN_PCT
# its next forks fail and its claude aborts.
TASKS_WARN_PCT=${TASKS_WARN_PCT:-80}
near="" near_ones="" fullest="" fullest_pct=-1 uncapped=""
for unit in "${scopes[@]}"; do
  cur=${tasks_now[$unit]-} max=${tasks_cap[$unit]-}
  [[ $cur =~ ^[0-9]+$ ]] || continue
  if ! [[ $max =~ ^[1-9][0-9]*$ ]]; then uncapped+="${unit%.scope} "; continue; fi
  pct=$((cur * 100 / max))
  (( pct > fullest_pct )) && fullest_pct=$pct fullest="${unit%.scope} $cur/$max"
  (( pct >= TASKS_WARN_PCT )) && near+="${unit%.scope} $cur/$max, " near_ones+="${unit%.scope}$SEP"
done
if [[ -n $near ]]; then
  report warn "task caps" "past ${TASKS_WARN_PCT}% of the cap: ${near%, } (its next forks fail at the cap)" scopes="${near%, }" about="$near_ones"
elif [[ -n $fullest ]]; then
  report ok "task caps" "fullest scope: $fullest${uncapped:+; no task cap: ${uncapped% }}" fullest="$fullest" uncapped="${uncapped% }"
elif [[ -n $uncapped ]]; then
  report ok "task caps" "no task cap: ${uncapped% }" uncapped="${uncapped% }"
fi
# The fleet's memory slices: both capped, the workers' inside the fleet's
# and below it, and each fleet scope in its own: the orchestrator's (any scope
# named for it, as launch.sh places it by the same launch; never by its pane,
# which a stale orchestrator.pane can hand to a worker) in FLEET_SLICE, every
# other in FLEET_WORKER_SLICE. A scope started before the slices' units were first
# written (its name ends in its start time) keeps its place until its next
# fresh start, so it warns; one started since fails. The orchestrator's daily
# peak is recorded here, every 5 minutes, for fleet install.
hcg=""
hp=$(heph_pid) && hcg=$(proc_cgroup "$hp")
heph_days=$(orch_mem_days record "$hcg")
# A cap under 1 MiB reads as none: systemd takes MemoryMax=0 as it is written.
bytes_mib() { [[ $1 =~ ^[0-9]+$ ]] && (( $1 >= 1048576 )) && printf '%s' "$(($1 / 1048576))"; }
fleet_cap=$(bytes_mib "${mem_cap[$FLEET_SLICE]-}") worker_cap=$(bytes_mib "${mem_cap[$FLEET_WORKER_SLICE]-}")
# Dated by the unit's birth (install rewrites it in place, so a resize keeps
# it); a filesystem without birth times gives 0, and its last change stands in.
sliced=$(stat -c %W -- "$FLEET_UNIT_DIR/$FLEET_SLICE" 2>/dev/null) || sliced=0
[[ $sliced =~ ^[1-9][0-9]*$ ]] || sliced=$(stat -c %Y -- "$FLEET_UNIT_DIR/$FLEET_SLICE" 2>/dev/null) || sliced=0
nocap="" astray="" before="" shape="" sized="" peak_said="" peak_back=""
[[ -n $fleet_cap ]] || nocap+="$FLEET_SLICE "
[[ -n $worker_cap ]] || nocap+="$FLEET_WORKER_SLICE "
if [[ -z $nocap ]]; then
  [[ ${in_slice[$FLEET_WORKER_SLICE]-} == "$FLEET_SLICE" ]] || shape="$FLEET_WORKER_SLICE sits in ${in_slice[$FLEET_WORKER_SLICE]:-no slice}, not $FLEET_SLICE"
  (( worker_cap < fleet_cap )) || shape+="${shape:+; }$FLEET_WORKER_SLICE's $worker_cap MiB is not below $FLEET_SLICE's $fleet_cap MiB"
  # Sized for this machine: a cap that no longer clears WSL's own memory and
  # earlyoom's line (a smaller memory= in .wslconfig, a higher earlyoom line)
  # lets earlyoom act before the kernel's cap, so any such cap warns; a cap a
  # whole rounding step below this machine's leaves room unused. A kernel
  # update's few MiB usually fall within the rounding's slack and pass.
  if total=$(mem_total_mib); then
    fits=$((total - $(fleet_slice_margin "$total")))
    if (( fleet_cap + FLEET_SLICE_BASE_MB + $(earlyoom_line_mib "$total") > total || fits - fleet_cap >= FLEET_SLICE_STEP_MB )); then
      sized="$FLEET_SLICE's $fleet_cap MiB was sized for another MemTotal or earlyoom line; this machine's is $fits MiB"
    fi
  fi
fi
for unit in "${scopes[@]}"; do
  [[ ${active[$unit]-} == active ]] || continue
  want=$FLEET_WORKER_SLICE
  [[ $unit =~ ^fleet-${FLEET_ORCH_NAME}-[0-9]+[.]scope$ ]] && want=$FLEET_SLICE
  [[ ${in_slice[$unit]-} == "$want" ]] && continue
  began=${unit%.scope} began=${began##*-}
  if [[ $began =~ ^[0-9]+$ ]] && (( began < sliced )); then before+="${unit%.scope} in ${in_slice[$unit]:-no slice}, "
  else astray+="${unit%.scope} in ${in_slice[$unit]:-no slice}, "; fi
done
# The orchestrator's peak of these days against the room the workers' cap leaves him. A day past it
# needs nothing: it drops out of the window by itself, and a resize takes the room from the workers.
# It warns when it comes back: two days past it, the last one today or yesterday.
heph_peak="" peak_day=""
while read -r d m; do
  [[ -n $heph_peak ]] && (( m < heph_peak )) || heph_peak=$m peak_day=$d
done < <([[ -z $heph_days ]] || printf '%s\n' "$heph_days")
if [[ -z $nocap$shape && -n $heph_peak ]] && (( heph_peak > fleet_cap - worker_cap )); then
  room=$((fleet_cap - worker_cap))
  mapfile -t over < <(awk -v room="$room" '$2 > room { print $1 }' <<<"$heph_days")
  peak_ends=$(date -d "$peak_day 12:00 $FLEET_ORCH_PEAK_DAYS days" +%F)
  if (( ${#over[@]} > 1 )) && [[ ! ${over[-1]} < $(date -d "$(date +%F) 12:00 1 day ago" +%F) ]]; then
    peak_back=1
    peak_said="the orchestrator passed the $room MiB $FLEET_WORKER_SLICE leaves him on ${#over[@]} days, the last $(date -d "${over[-1]}" +%m-%d): peak $heph_peak MiB on ${peak_day#*-}, which counts until ${peak_ends#*-}"
    if caps=$(fleet_slice_caps) && read -r _ m _ <<<"$caps" && (( m < worker_cap )); then
      peak_said+=". fleet install gives him that room and takes it from the workers: $worker_cap to $m MiB, $(( (worker_cap - m) * 100 / worker_cap ))% less"
    fi
  else
    peak_said="the orchestrator's peak, $heph_peak MiB on ${peak_day#*-}, passed the $room MiB $FLEET_WORKER_SLICE leaves him; nothing to do unless it comes back, and it stops counting on ${peak_ends#*-}"
  fi
fi
if [[ -z ${mem_cap[$FLEET_SLICE]+x} && -z ${mem_cap[$FLEET_WORKER_SLICE]+x} ]]; then
  report warn "memory cap" "could not read the slices: systemctl --user did not answer" about=unread
elif [[ -n $nocap || -n $shape || -n $astray ]]; then
  mem_do=""
  [[ -z $nocap$shape ]] || mem_do="fleet install"
  why="${nocap:+no MemoryMax on ${nocap% } (fleet install writes it)}"
  [[ -n $shape ]] && why+="${why:+; }$shape (fleet install writes both)"
  [[ -n $astray ]] && why+="${why:+; }outside their slice: ${astray%, }"
  report FAIL "memory cap" "$why" no_cap="${nocap% }" shape="$shape" astray="${astray%, }" about="${nocap:+no cap$SEP}${shape:+shape$SEP}${astray//, /$SEP}" do="$mem_do"
elif [[ -n $sized || -n $before || -n $peak_back ]]; then
  why="$sized${sized:+: fleet install resizes the slices}"
  [[ -n $peak_said ]] && why+="${why:+; }$peak_said"
  # A scope from before the slices moves by itself: with nothing else wrong, no one has to act.
  who=nobody mem_do=""
  [[ -z $sized$peak_back ]] || who=orchestrator mem_do="fleet install"
  [[ -n $before ]] && why+="${why:+; }started before the slices, outside them: ${before%, } (each moves at its next fresh start)"
  report warn "memory cap" "$why" peak_mb="${heph_peak:-}" fleet_mb="$fleet_cap" workers_mb="$worker_cap" before="${before%, }" \
    who="$who" do="$mem_do" about="${sized:+sized$SEP}${peak_back:+peak$SEP}${before:+before}"
else
  of_heph=""
  [[ -n $heph_peak ]] && of_heph=", the orchestrator's peak $heph_peak MiB"
  [[ -n $peak_said ]] && of_heph="; $peak_said"
  report ok "memory cap" "$FLEET_SLICE $fleet_cap MiB, $FLEET_WORKER_SLICE $worker_cap MiB$of_heph" \
    fleet_mb="$fleet_cap" workers_mb="$worker_cap" peak_mb="${heph_peak:-}"
fi
# The caps and ranks hold only on a kernel that waits for a killed job's memory (#471): WSL
# brings a new kernel with an update, so the day it brings one that does not, this says so.
kernel=${FLEET_KERNEL:-$(uname -r)}
kernel_loses_oom_victims "$kernel" &&
  report warn "kernel" "$kernel can kill an agent right after a command of its own that filled the fleet's memory; update to Linux 7.3.10, 7.4 or later, which have the fix (on WSL: wsl --update, once it offers one)" kernel="$kernel" who=user
# A worker counts the heavy pool's slots from its slice's cap and the orchestrator
# from its scope's: with fewer, the workers' runs queue beside an empty slot (#1013).
if [[ -n $worker_cap && $hcg =~ /fleet-${FLEET_ORCH_NAME}-[0-9]+[.]scope$ ]]; then
  slots_of() { FLEET_HEAVY_PROBE=1 FLEET_HEAVY_CGROUP=$1 bash "$here/heavy.sh" 2>/dev/null </dev/null | sed -nE 's/^slots=([0-9]+) cap_mib=([0-9]+) .*/\1 (\2 MiB cap)/p'; } # CG
  ws=$(slots_of "${hcg%/*}/$FLEET_WORKER_SLICE") os=$(slots_of "$hcg")
  [[ -n $ws && -n $os && ${ws%% *} != "${os%% *}" ]] &&
    report warn "heavy slots" "a worker counts $ws, the orchestrator $os: the MemoryMax of $FLEET_WORKER_SLICE and of the orchestrator's scope should hold the same number of slots" workers="$ws" orchestrator="$os" about=counts
fi
# A service keeps the PATH its install wrote: one with an older Node, or the folders of a
# session or a plugin since updated, runs old programs (#1021).
stale="" units=0
for f in "$FLEET_UNIT_DIR"/fleet-*.service; do
  [[ -f $f ]] || continue
  unit_path=$(sed -nE 's/^Environment="PATH=([^"]*)".*/\1/p' "$f" | head -1)
  [[ -n $unit_path ]] || continue
  units=$((units + 1))
  [[ $(services_path "$unit_path") == "$unit_path" ]] || stale+="$(basename "$f" .service) "
done
if [[ -n $stale ]]; then
  report warn "service paths" "an older Node, or folders of one session, in the PATH of: ${stale% } (fleet install writes it again)" services="${stale% }" about="${stale// /$SEP}" do="fleet install"
elif (( units )); then
  report ok "service paths" "$units services on the newest Node, with no folder of one session"
fi
# User units that failed, each with its own last line (#963); the briefing sync has a check
# of its own. More than a day is a failure: what the unit did has not been done. A unit that runs
# again, or has not run since the PC started, leaves systemd's list without having succeeded: it stays.
# One the system ships and D-Bus starts on demand does not count: nothing is left undone.
# SECRET_RE knows the usual shapes, not every one: a unit should not print its secrets at all.
SECRET_RE='://[^/[:space:]]*@|bearer|authorization|(token|secret|pass|pwd|(api|access|private)[ _-]?key|credential|cookie)[a-z0-9_-]*["'"'"']?[[:space:]]*[=:]|(password|passphrase|passwd)[[:space:]]|(^|[[:space:]])(-u|--user)[[:space:]=]*[^[:space:]]+:|[a-z0-9_+=-]{32,}'
# shellcheck disable=SC2086 # a test's command may hold its arguments
unit_unsettled() { # UNIT: why a unit that had failed has not succeeded yet, in UNSETTLED; 1 when it has, or is gone
  local k v act="" load="" by="" ran=""
  while IFS='=' read -r k v; do
    case $k in ActiveState) act=$v ;; LoadState) load=$v ;; TriggeredBy) by=$v ;; ExecMainStartTimestampMonotonic) ran=$v ;; esac
  done < <(timeout 5 $SYSTEMCTL --user show -p ActiveState -p LoadState -p TriggeredBy -p ExecMainStartTimestampMonotonic -- "$1" 2>/dev/null)
  if [[ $act == activating ]]; then UNSETTLED="it runs again now"
  elif [[ $act == inactive && $load == loaded && -n $by && $ran == 0 ]]; then UNSETTLED="it has not run since this PC started"
  else return 1; fi
}
# Whether the system ships UNIT and D-Bus starts it when a program asks for it: a D-Bus service file
# names it (or another name of it) as its SystemdService. Type=dbus alone does not say so.
# shellcheck disable=SC2086
unit_on_demand() { # UNIT
  local k v file="" aka="" name
  [[ $1 == *.service ]] || return 1
  while IFS='=' read -r k v; do
    case $k in FragmentPath) file=$v ;; Names) aka=$v ;; esac
  done < <(timeout 5 $SYSTEMCTL --user show -p FragmentPath -p Names -- "$1" 2>/dev/null)
  [[ $file == /usr/* || $file == /lib/* ]] || return 1
  for name in $aka; do
    ! grep -rqsxF -- "SystemdService=$name" ${FLEET_DBUS_SERVICES:-/usr/local/share/dbus-1/services /usr/share/dbus-1/services} || return 0
  done
  return 1
}
# shellcheck disable=SC2086
failed_units_check() {
  local all unit said raw since st n=0 asked="" UNSETTLED
  local -a every=()
  local -A state_of=() list=() units=() more=()
  if ! all=$(timeout 10 $SYSTEMCTL --user list-units --state=failed --type=service,timer,path,socket --no-legend --plain 2>/dev/null); then
    report warn "failed units" "unknown: systemctl --user did not answer" about=unread
    return
  fi
  while read -r unit _; do state_of[$unit]=failed; done < <(printf '%s\n' "${all:--}")
  for unit in "${!stood[@]}"; do
    [[ $unit == "failed units$SEP"?* ]] || continue
    unit=${unit#*"$SEP"}
    [[ -n ${state_of[$unit]-} || $unit != *.service ]] || ! unit_unsettled "$unit" || state_of[$unit]=$UNSETTLED
  done
  mapfile -t every < <(printf '%s\n' "${!state_of[@]}" | sort)
  for unit in "${every[@]}"; do
    [[ $unit =~ ^[A-Za-z0-9:_.@\\-]+[.](service|timer|path|socket)$ && $unit != fleet-sync-briefing.service ]] || continue
    if unit_on_demand "$unit"; then asked+="${asked:+, }$unit"; continue; fi
    since=${stood["failed units$SEP$unit"]-}
    [[ $since =~ ^[0-9]{1,12}$ ]] || since=$now
    st=warn
    (( now - since <= 86400 )) || st=FAIL
    n=$((n + 1)) units[$st]+="$unit$SEP"
    (( n <= 5 )) || { more[$st]+="${more[$st]:+, }$unit"; continue; }
    said=${state_of[$unit]}
    if [[ $said == failed ]]; then
      raw=$(timeout 3 $JOURNALCTL --user "_SYSTEMD_USER_UNIT=$unit" -n 1 -o cat --no-pager 2>/dev/null </dev/null)
      [[ -n ${raw//[[:space:]]/} ]] || raw=$(timeout 3 $JOURNALCTL --user -u "$unit" -n 1 -o cat --no-pager 2>/dev/null </dev/null)
      raw=${raw:0:4000} said=$(briefing_clean "$raw" 120)
      # Read whole: a cut can leave half a token, and a code inside one hides it. The log's own pattern,
      # but for its last part: any bracket, as in [Errno 28].
      if [[ "$raw $said" =~ ${FLOG_MASKED_RE%'|[{[]'} || "${raw,,} ${said,,}" =~ $SECRET_RE ]]; then said="its last line may hold a secret, so it is not shown"
      elif [[ -n ${said//[[:space:]]/} ]]; then said="\"$said\""
      else said="it said nothing"; fi
    fi
    list[$st]+="$unit (for $(briefing_fmt_dur $((now - since))): $said); "
  done
  if (( ! n )); then report ok "failed units" "no user unit has failed${asked:+, but for what D-Bus starts again when it is asked for: $asked}"; return; fi
  for st in FAIL warn; do # one that failed today is no failure for standing beside one that is
    [[ -n ${units[$st]-} ]] || continue
    said="${list[$st]-}${more[$st]:+also ${more[$st]}; }" unit=${units[$st]%"$SEP"}
    report "$st" "failed units" "${said%; }" about="${units[$st]}" do="journalctl --user -n 20 -u ${unit//$SEP/ -u }"
  done
}
failed_units_check
# A hook or cast copy older than the checkout gives every session old behaviour.
root=${here%/fleet} differ="" missing=""
for c in "${HOOK_COPIES[@]}"; do
  if [[ ! -f $root/${c%% *} ]]; then missing+="${c%% *} "; continue; fi
  cmp -s -- "$root/${c%% *}" "$FLEET_HOOK_DIR/${c#* }" || differ+="${c#* } "
done
if [[ -n $missing ]]; then
  report FAIL "installed copies" "missing from $root: ${missing% }"
elif [[ -n $differ ]]; then
  report FAIL "installed copies" "make install-fleet: differ from $root: ${differ% }" about="${differ// /$SEP}" do="make -C $root install-fleet"
else
  report ok "installed copies" "the hooks, status line, launcher and cast match $root"
fi
# The fleet guard: its managed settings entry and its two files, each
# root-owned and writable by root alone (else a session could rewrite it), and
# each the same as this checkout's fleet/guard/ (else a merged change awaits
# AJ's update, docs/fleet-guard.md).
acl_writes() { # PATH: whether its ACL lets someone beside the owner write
  command -v getfacl >/dev/null || return 0
  getfacl -cp -- "$1" 2>/dev/null | awk -F: '
    $1 == "mask" { m = $3 }
    ($1 == "user" && $2 != "") || $1 == "group" { e[NR] = $3 }
    END { for (i in e) if (e[i] ~ /w/ && (m == "" || m ~ /w/)) { f = 1 }; exit !f }'
}
pyc_code() { # PYC SRC: a checked-hash cache whose code object is SRC's, compiled
  /usr/bin/python3 -I -S -c 'import marshal, sys
d, src = open(sys.argv[1], "rb").read(), open(sys.argv[2], "rb").read()
code = compile(src, sys.argv[2], "exec", dont_inherit=True)
sys.exit(0 if int.from_bytes(d[4:8], "little") == 3 and marshal.loads(d[16:]) == code else 1)' "$1" "$2" 2>/dev/null
}
# A path's owner, mode and whether its ACL lets another write, in OWN_O, OWN_M and OWN_ACL: read once a run,
# as the files checked share most of the folders above them.
declare -A owned=()
own_of() { # PATH
  local o="" m="" acl=0
  if [[ -z ${owned[x$1]-} ]]; then # x: the path of a link to nowhere is empty
    read -r o m < <(stat -L -c '%u %a' -- "$1" 2>/dev/null)
    # An ACL (ls shows a +) can grant a write the mode bits do not show: an
    # access entry beyond the owner with w that the mask lets through (a
    # default entry only shapes new files). No getfacl: any ACL counts.
    [[ $(ls -ld -- "$1" 2>/dev/null) == ??????????+* ]] && acl_writes "$1" && acl=1
    owned[x$1]="$o $m $acl"
  fi
  IFS=' ' read -r OWN_O OWN_M OWN_ACL <<<"${owned[x$1]/#  /- - }"
  [[ $OWN_O != - ]] || OWN_O="" OWN_M=""
}
root_only() { # PATH: adds what is not its owner's alone to the caller's loose, linked and unread (owner, above: the caller's)
  local dst=$1 top topdir st o m own want OWN_O OWN_M OWN_ACL
  # The file and every folder above it up to /: a writable one anywhere lets a
  # session rename the guard away and put its own in place.
  # A link could point outside root's folders: the guard's files are plain files.
  [[ -L $dst ]] && linked+="$dst "
  top=$(readlink -f -- "$dst"); topdir=$(readlink -f -- "${dst%/*}")
  # The folders above the file as installed and above where it resolves: a
  # link in a writable folder can be swapped though its target is root's.
  for st in "$top" "$dst"; do
  while :; do
    # owner uid, then the mode's group and other digits (padded): neither may write.
    own_of "$st"
    o=$OWN_O m=$OWN_M
    # A folder doctor cannot stat: its owner and mode are unknown, not loose.
    [[ -n $o ]] || { [[ " $unread " == *" $st "* ]] || unread+="$st "; }
    (( OWN_ACL )) && { [[ " $loose " == *" $st "* ]] || loose+="$st "; }
    m=000$m
    own=0; [[ $st == "$top" || $st == "$topdir" || $st == "$dst" || $st == "${dst%/*}" ]] && own=1
    if (( own )); then want=$owner; else want=$above; fi
    # Above the guard's own folder, a sticky one (/tmp) lets no one rename
    # another's entry; the guard's files and folder get no such pass.
    [[ (-z $o || $o == "$want" || ($o == 0 && own -eq 0)) &&
      ( (own -eq 0 && ${m: -4:1} == [1357]) || (${m: -2:1} != [2367] && ${m: -1} != [2367]) ) ]] ||
      [[ " $loose " == *" $st "* ]] || loose+="$st "
    [[ $st == / || -z $st ]] && break
    st=${st%/*}; st=${st:-/}
  done
  done
}
# The root helpers (#830): what brings the guard here, and the memory timer. The line AJ types is
# read from the one file that holds it.
helpers_at="" helpers_owner=0 guard_lib=/usr/local/lib/fleet-guard
if [[ $(readlink -m -- "$FLEET_STATE") != "$(readlink -m -- "$HOME/.local/state/fleet-orchestrator")" ]]; then
  helpers_at=${FLEET_ROOT_PREFIX:-} helpers_owner=${FLEET_GUARD_OWNER:-0} guard_lib=${FLEET_GUARD_LIB:-$guard_lib} # the tests' own
fi
first_paste="it needs AJ's root paste, printed by: bash fleet/root/paste.sh"
guard_update=$first_paste new_paste=$first_paste
if [[ -f $helpers_at/usr/local/sbin/fleet-guard-update ]]; then
  guard_update="AJ runs, in PowerShell: $(<"$here/root/update-line.txt")"
  new_paste="$guard_update : it prints the root paste to run next" # from root's own copy, which no session can write
fi
guard_check() {
  local managed=${FLEET_GUARD_MANAGED:-/etc/claude-code/managed-settings.d} lib=${FLEET_GUARD_LIB:-/usr/local/lib/fleet-guard}
  local owner=${FLEET_GUARD_OWNER:-0} above=${FLEET_GUARD_ABOVE_OWNER:-0} f src dst missing="" loose="" linked="" unread="" stale="" from since n deciding newest
  # The tests' install folders and owners, only beside a state folder of their
  # own: against the fleet's real state, a session cannot point the line elsewhere.
  if [[ $(readlink -m -- "$FLEET_STATE") == "$(readlink -m -- "$HOME/.local/state/fleet-orchestrator")" ]]; then
    managed=/etc/claude-code/managed-settings.d lib=/usr/local/lib/fleet-guard owner=0 above=0
  fi
  # The bytecode cache the hook loads is the guard's code too: checked like its files.
  # Its folder is checked whenever it exists; the cache the hook's interpreter
  # loads must be checked-hash and hold the installed source's own code (pyc_code).
  local caches=() c tag unbound=""
  [[ -e $lib/__pycache__ || -L $lib/__pycache__ ]] && caches+=("cachedir:__pycache__")
  tag=$(/usr/bin/python3 -I -S -c 'import sys; print(sys.implementation.cache_tag)' 2>/dev/null)
  for c in fleet_guard shellpath; do # each module the hook imports
    [[ -n $tag && ( -e $lib/__pycache__/$c.$tag.pyc || -L $lib/__pycache__/$c.$tag.pyc ) ]] && caches+=("cache:__pycache__/$c.$tag.pyc")
  done
  for f in "managed:50-fleet-guard.json" "lib:fleet-guard.sh" "lib:fleet_guard.py" "lib:shellpath.py" "${caches[@]}"; do
    src=$root/fleet/guard/${f#*:}
    if [[ ${f%%:*} == managed ]]; then dst=$managed/${f#*:}; else dst=$lib/${f#*:}; fi
    if [[ ${f%%:*} == cachedir ]]; then
      [[ -d $dst || -L $dst ]] || { loose+="$dst "; continue; }
    elif [[ ${f%%:*} == cache ]]; then
      [[ -f $dst || -L $dst ]] || { loose+="$dst "; continue; }
      c=${dst##*/}
      [[ -L $dst ]] || pyc_code "$dst" "$lib/${c%%.*}.py" || unbound+="$dst "
    elif [[ ! -f $dst && $f == lib:shellpath.py ]] && ! grep -qs shellpath -- "$lib/fleet_guard.py"; then
      stale+="${dst##*/} "; continue # an install from before #776: its guard imports none, so it runs
    elif [[ ! -f $dst ]]; then missing+="$dst "; continue; fi
    root_only "$dst"
    [[ ${f%%:*} == cache* ]] || cmp -s -- "$src" "$dst" || stale+="${dst##*/} "
  done
  if [[ -n $linked ]]; then
    report FAIL "fleet guard" "a link, not a root-owned plain file: $(tilde "${linked% }"): take the link out as root, then $guard_update" linked="${linked% }" who=user
  elif [[ -n $loose ]]; then
    report FAIL "fleet guard" "not root-owned or writable by others: $(tilde "${loose% }"): a session could change it" loose="${loose% }" who=user
  elif [[ -n $unbound ]]; then
    report FAIL "fleet guard" "a bytecode cache that is not the installed source compiled checked-hash: $(tilde "${unbound% }"): $guard_update" unbound="${unbound% }" who=user do="$guard_update"
  elif [[ -n $missing && $missing != *50-fleet-guard.json* ]]; then
    report FAIL "fleet guard" "the managed settings entry is installed but ${missing% } is missing: the hook cannot start, so every Bash, Write and Edit call is refused: $guard_update" missing="${missing% }" who=user do="$guard_update"
  elif [[ $missing == *50-fleet-guard.json* && ($missing != *fleet_guard.py* || $missing != *fleet-guard.sh*) ]]; then
    report FAIL "fleet guard" "the managed settings entry is missing (${missing% }), so no session is guarded: $guard_update" missing="${missing% }" who=user do="$guard_update"
  elif [[ -n $missing ]]; then
    report warn "fleet guard" "not installed (${missing% }): $guard_update" missing="${missing% }" who=user do="$guard_update"
  elif [[ -n $unread ]]; then
    report warn "fleet guard" "cannot read the owner and mode of $(tilde "${unread% }") to check them" unread="${unread% }" about=unread
  elif [[ -n $stale ]] && from=$(cat -- "$lib/COMMIT" 2>/dev/null) && [[ $from =~ ^[0-9a-f]{40}$ ]] &&
    ! git -C "$root" merge-base --is-ancestor "$from" HEAD 2>/dev/null; then
    # The update takes GitHub's main, so it can be ahead of a checkout nobody has pulled.
    report warn "fleet guard" "the installed copy is main's ${from:0:12}, which $(tilde "$root") does not hold yet: git pull --ff-only origin main there" stale="${stale% }" about=ahead do="git -C $root pull --ff-only origin main"
  elif [[ -n $stale && -n $from ]] && since=$(timeout 30 python3 -I "$here/guard_behind.py" "$root" "$from" "$lib" "$managed" "$FLEET_STATE/guard-behind" 2>/dev/null); then
    IFS=$'\t' read -r n deciding newest <<<"$since"
    since="$n commit$( ((n > 1)) && echo s) behind $(tilde "$root")"
    if (( deciding )); then
      report warn "fleet guard" "the installed copy is $since, and $deciding of them can change a verdict, the newest $newest: $guard_update" behind="$n" deciding="$deciding" stale="${stale% }" who=user do="$guard_update" about=behind
    else
      report ok "fleet guard" "installed, root-owned, $since, which change no verdict (logs, wording or comments only)" behind="$n" deciding=0 stale="${stale% }"
    fi
  elif [[ -n $stale ]]; then
    report warn "fleet guard" "the installed copy differs from $(tilde "$root"): ${stale% }: $guard_update" stale="${stale% }" who=user do="$guard_update" about=behind
  else
    report ok "fleet guard" "installed, root-owned, the same as $(tilde "$root")/fleet/guard"
  fi
}
guard_check
take_answers
# The code root itself runs: only a new paste changes it, so when main moves on this is what says so.
helpers_check() {
  local f p owner=$helpers_owner above=0 missing="" stale="" newer="" loose="" linked="" unread="" result="" from n=0
  [[ -z $helpers_at ]] || above=${FLEET_GUARD_ABOVE_OWNER:-0}
  from=$(cat -- "$guard_lib/COMMIT" 2>/dev/null)
  for f in fleet-guard-update:usr/local/sbin wsl-defrag:usr/local/sbin wsl-defrag.service:etc/systemd/system wsl-defrag.timer:etc/systemd/system; do
    p=$helpers_at/${f#*:}/${f%%:*}
    [[ -e $p || -L $p ]] || { missing+="${f%%:*} "; continue; }
    n=$((n + 1))
    [[ -f $p ]] || loose+="$p "
    root_only "$p"
    cmp -s -- "$root/fleet/root/${f%%:*}" "$p" && continue
    # The paste takes GitHub's main, so it can be ahead of a checkout nobody has pulled, or fetched
    # into: then the commit the last update left is one this checkout does not hold.
    if [[ $from =~ ^[0-9a-f]{40}$ ]] && ! git -C "$root" merge-base --is-ancestor "$from" HEAD 2>/dev/null; then newer+="${f%%:*} "
    elif git -C "$root" show "origin/main:fleet/root/${f%%:*}" 2>/dev/null | cmp -s -- - "$p"; then newer+="${f%%:*} "; else stale+="${f%%:*} "; fi
  done
  # Not WSL and nothing installed: nothing to keep.
  (( n )) || [[ -n $helpers_at ]] || grep -qi microsoft /proc/version 2>/dev/null || return 0
  # The timer alone is a whole install where there is no guard to update.
  [[ $missing == "fleet-guard-update " && ! -e ${guard_lib:?} ]] && missing=""
  loose=$linked$loose
  if [[ -n $loose ]]; then
    report FAIL "root helpers" "root runs them, and they are not root's alone: $(tilde "${loose% }")" loose="${loose% }" who=user
  elif [[ -e $helpers_at/etc/systemd/system/wsl-defrag.timer ]] && ! $SYSTEMCTL is-active --quiet wsl-defrag.timer 2>/dev/null; then
    report FAIL "root helpers" "the memory timer is not running, so Windows programs may stop starting: $first_paste" who=user do="$first_paste"
  elif [[ -e $helpers_at/etc/systemd/system/wsl-defrag.timer ]] && result=$($SYSTEMCTL show -P Result wsl-defrag.service 2>/dev/null); [[ ${result:-success} != success ]]; then
    report FAIL "root helpers" "the memory check fails (${result}), so Windows programs may stop starting: journalctl -u wsl-defrag.service says why" result="$result" about=failing do="journalctl -u wsl-defrag.service"
  elif [[ -n $missing ]]; then
    report warn "root helpers" "not installed (${missing% }): the guard's short update and the memory timer (docs/wsl-memory.md): $new_paste" missing="${missing% }" who=user do="$new_paste"
  elif [[ -n $unread ]]; then
    report warn "root helpers" "cannot read the owner and mode of $(tilde "${unread% }") to check them" unread="${unread% }" about=unread
  elif [[ -n $stale ]]; then
    report warn "root helpers" "the code root runs differs from $(tilde "$root"): ${stale% }: $new_paste" stale="${stale% }" who=user do="$new_paste" about=behind
  elif [[ -n $newer ]]; then
    report warn "root helpers" "the installed ${newer% } differs from $(tilde "$root"), which is behind main: git pull --ff-only origin main there, then look again" newer="${newer% }" about=ahead do="git -C $root pull --ff-only origin main"
  else
    report ok "root helpers" "installed, root-owned, the same as $(tilde "$root")/fleet/root; the memory timer runs"
  fi
}
helpers_check
take_answers
# The lock folder: without one the fleet hook records no session
# and the launcher refuses every click. The installed hook's own lock_dir block
# says whether it can lock now and why not; the line the hook leaves when it
# could not (KLEPSYDRA_DIR/lock-refused) says when it last failed this boot.
lock_check() {
  local src=$FLEET_HOOK_DIR/klepsydra-fleet.sh live rc t="" why="" btime="" key val trace=${KLEPSYDRA_DIR:-}/lock-refused
  grep -q '^# --- lock dir' "$src" 2>/dev/null || src=$root/hooks/klepsydra-fleet.sh
  # shellcheck disable=SC2016 # the inner shell expands its own variables
  live=$(bash -c 'eval "$(sed -n "/^# --- lock dir/,/^# --- end lock dir ---\$/p" "$1")"
    if lock_dir; then printf "%s" "$LOCK_DIR"; else printf "%s" "$LOCK_WHY"; exit 1; fi' _ "$src" 2>/dev/null </dev/null) # logcheck: ignore[stderr-for-errors] # $live takes it for the report's line
  rc=$?
  [[ -n ${KLEPSYDRA_DIR:-} && -f $trace && ! -L $trace ]] && { read -r t why <"$trace"; } 2>/dev/null
  local proc_stat=$proc_root/stat
  [[ -e $proc_stat ]] || proc_stat=/proc/stat
  { while read -r key val; do [[ $key == btime ]] && { btime=$val; break; }; done <"$proc_stat"; } 2>/dev/null
  if (( rc )); then
    report FAIL "lock folder" "${live:-lock_dir did not run}: until it is fixed the fleet hook records no session and the launcher refuses clicks" why="$live"
  elif [[ $t =~ ^[0-9]{1,12}$ && $btime =~ ^[0-9]+$ ]] && (( t >= btime && t <= now && now - t < 3600 )); then
    report warn "lock folder" "the fleet hook could not lock at $(date -d "@$t" +%H:%M) ($why), so it recorded no session then; it can now, in $live" refused_at="$t" why="$why" who=nobody
  else
    report ok "lock folder" "$live"
  fi
}
lock_check
take_answers
# tmux 3.4 dies on a focus event to a dead pane: the fleet's server must
# carry the pane-died hook, which a server reads from its conf only at start.
if t has-session 2>/dev/null; then
  if t show-hooks -g pane-died 2>/dev/null | grep -q 'klepsydra-pane-died\.sh'; then
    if [[ -f $FLEET_HOOK_DIR/klepsydra-pane-died.sh ]]; then
      report ok "pane-died hook" "set on the fleet's tmux server"
    else
      report warn "pane-died hook" "set, but $(tilde "$FLEET_HOOK_DIR")/klepsydra-pane-died.sh is missing, so a dead pane stays dead: fleet install" do="fleet install"
    fi
  else
    report warn "pane-died hook" "not set on the fleet's tmux server, which tmux 3.4 lets a dead pane crash: fleet install sets it" socket="$FLEET_SOCK" do="fleet install"
  fi
  # The hooks that note each pane opened: without them nothing says what ran when the server ended.
  noted=0
  for h in new-session new-window split-window; do
    [[ $(t show-hooks -g "after-$h" 2>/dev/null) == *klepsydra-pane-opened.sh* ]] && noted=$((noted + 1))
  done
  if (( noted == 3 )) && [[ -f $FLEET_HOOK_DIR/klepsydra-pane-opened.sh ]]; then
    report ok "pane-opened hooks" "set on the fleet's tmux server"
  else
    report warn "pane-opened hooks" "not set on the fleet's tmux server, or their script is missing, so its last panes are not known when it ends: fleet install sets them" socket="$FLEET_SOCK" do="fleet install"
  fi
fi
# A crash ends the fleet's tab, and WSL then shuts down within 15 s unless
# .wslconfig keeps the distro up ([general] instanceIdleTimeout=-1): the tmux
# watchdog can only recover after a crash that WSL stays up through.
wslconfig=${FLEET_WSLCONFIG:-${KLEPSYDRA_DIR%/AppData/*}/.wslconfig}
if [[ -n ${FLEET_WSLCONFIG:-} || ${WSL_DISTRO_NAME:-} ]]; then
  if awk 'BEGIN { IGNORECASE = 1 } /^[[:space:]]*\[/ { g = (tolower($0) ~ /^[[:space:]]*\[general\]/) } g && tolower($0) ~ /^[[:space:]]*instanceidletimeout[[:space:]]*=[[:space:]]*-1[[:space:]]*$/ { f = 1 } END { exit !f }' "$wslconfig" 2>/dev/null; then
    report ok "WSL stays up" "instanceIdleTimeout=-1 in .wslconfig"
  else
    report warn "WSL stays up" "add instanceIdleTimeout=-1 under [general] in $wslconfig: without it WSL shuts down 15 s after a crash ends the fleet's tab, and the fleet comes back only when WSL next starts" wslconfig="$wslconfig"
  fi
fi
# The auth mode: interactive sessions on the subscription only, and
# whether one-shot jobs also have the API credit (`fleet headless`). A config
# folder an interactive session starts on that sets a key or helper is a FAIL.
# shellcheck disable=SC2329 # run through ask
auth_check() {
  local keyed="" dir f wsettings credit c_at c_known c_job c_ended credit_login
  for dir in $FLEET_ACCOUNTS; do f=$(keyed_settings "$dir" "${FLEET_DIR:-$HOME/ajsoftworks}") && keyed+="$f "; done
  wsettings=${FLEET_SETTINGS-$FLEET_STATE/worker-settings.json}
  [[ -n $wsettings && -f $wsettings ]] && key_settings "$wsettings" && keyed+="$wsettings "
  if [[ -n $keyed ]]; then
    report FAIL "auth mode" "${keyed% } sets an API key or helper, so interactive launches are refused; interactive sessions run on the subscription only (keys belong in $FLEET_HEADLESS_CONFIG)"
  elif ! key_config "$FLEET_HEADLESS_CONFIG"; then
    report ok "auth mode" "subscription only (no headless credit configured in $FLEET_HEADLESS_CONFIG)"
  elif credit=$(credit_out "${FLEET_NOW:-$(date +%s)}"); then
    # A spent credit: jobs are refused until the limit lifts.
    read -r c_at c_known c_job c_ended <<<"$credit"
    report warn "auth mode" "subscription only until $(credit_label "$c_at" "$c_known"): the headless credit is spent (job $c_job hit the API spend limit at $c_ended), so fleet headless refuses jobs until then" \
      who=nobody credit_reset="$(date -u -d "@$c_at" +%FT%TZ)" job="$c_job"
  else
    credit_login=1
    command -v "${FLEET_ANT:-ant}" >/dev/null && { credit_login=0; headless_login || credit_login=$?; }
    if (( credit_login == 124 )); then
      report warn "auth mode" "unknown: ant did not answer within ${FLEET_ANT_TIMEOUT:-15} s for profile $FLEET_HEADLESS_PROFILE (network?)" about=unread
    elif (( credit_login )); then
      report warn "auth mode" "subscription only: the headless credit has no ant login (ant --profile $FLEET_HEADLESS_PROFILE auth login)" who=user do="ant --profile $FLEET_HEADLESS_PROFILE auth login"
    else
      report ok "auth mode" "subscription + headless credit: interactive sessions on the subscription, fleet headless jobs on ant profile $FLEET_HEADLESS_PROFILE ($FLEET_HEADLESS_CONFIG)"
    fi
    # A credit-exhausted record it cannot date blocks nothing: said, not hidden.
    if [[ $credit == '? '* ]]; then
      read -r _ _ c_job c_ended <<<"$credit"
      report warn "headless credit" "job $c_job ended credit-exhausted, but its record has no reset or end time to read (ended $c_ended), so it blocks nothing; check the credit in the Console" job="$c_job"
    fi
  fi
}
ask $'auth mode\nheadless credit' auth_check
# The engine lanes (`fleet delegate`): each engine's binary, its login where a
# file shows one, and which lanes are on. A lane never starts without the lock
# policy and rules, so their absence turns the lanes off.
# shellcheck source=fleet/engines.sh
. "$here/engines.sh"
for e in "${ENGINES[@]}"; do
  lanes=""
  eng_can "$e" print && lanes+="print "
  eng_can "$e" interactive && lanes+="interactive "
  if ! eng_has "$e"; then
    report ok "engine $e" "not installed: its lanes are off"
    continue
  fi
  login="login not checked"
  case $e in
    agy) [[ -s $HOME/.gemini/antigravity-cli/antigravity-oauth-token ]] && login="signed in" || login="not signed in (run agy once)" ;;
    copilot) [[ -s ${COPILOT_HOME:-$HOME/.copilot}/config.json ]] && login="config present" || login="not signed in (copilot login)" ;;
  esac
  if [[ ! -r $ENG_LOCK || ! -r $FLEET_HOOK_DIR/klepsydra-engine-rules.md ]]; then
    report warn "engine $e" "$login; lanes OFF: the lock policy or helper rules are missing from $FLEET_HOOK_DIR (fleet install)" about="lanes off" do="fleet install"
  elif [[ $login == "not signed in"* ]]; then
    report warn "engine $e" "$login; lanes: ${lanes% }" who=user
  else
    report ok "engine $e" "$login; lanes: ${lanes% }, locked"
  fi
done

# Whether each engine's installed hook refuses (techne#377): engine_guards.py asks it with a stand-in, and keeps an
# all-clear for the day, until something the hooks are made of changes; the timer runs every few minutes.
# shellcheck disable=SC2329 # run through ask
engine_guards_check() {
  local script=${FLEET_ENGINE_GUARDS:-$here/engine_guards.py} # the tests' own: none may ask this machine's guard
  local -a engines=(claude) only
  local e st kind detail how answer why rc=0 got=" "
  for e in "${ENGINES[@]}"; do eng_has "$e" && engines+=("$e"); done
  answer=$(timeout 45 python3 -I "$script" --home "$HOME" --managed "${FLEET_GUARD_MANAGED:-/etc/claude-code/managed-settings.d}" \
    --keep "$FLEET_STATE/engine-guards.txt" --root-update "$guard_update" "${engines[@]}" 2>&1) || rc=$?
  why=$(grep -v $'\t' <<<"$answer" | tail -n 1) # a row has tabs; anything else is what went wrong
  ((rc != 124)) || why="it took more than 45 s"
  while IFS=$'\t' read -r e st kind detail how; do
    [[ -n $detail ]] || continue
    got+="$e " only=()
    [[ $e != claude ]] || only=(who=user) # its guard is root's
    report "$st" "engine guards $e" "$detail${how:+: $how}" about="$kind" ${how:+"do=$how"} "${only[@]}"
  done <<<"$answer"
  for e in "${engines[@]}"; do
    [[ $got == *" $e "* ]] || report warn "engine guards $e" "unknown: engine_guards.py gave no answer${why:+: ${why:0:200}}" about=unread
  done
}
guard_names="engine guards claude"
for e in "${ENGINES[@]}"; do eng_has "$e" && guard_names+=$'\nengine guards '$e; done
ask "$guard_names" engine_guards_check

# Each engine's model list, kept in models-<engine>.txt (its time: when it
# was last read). It is asked at most every FLEET_MODELS_EVERY_S, success or not
# (.asked): a list changes in weeks, and the doctor timer runs every few minutes.
# A change is a warning for FLEET_MODELS_WARN_S (.changed), so the timer's next
# runs do not clear it unread; a list not read for two intervals is a warning too.
models_every=${FLEET_MODELS_EVERY_S:-21600} models_warn=${FLEET_MODELS_WARN_S:-259200}
# shellcheck disable=SC2329 # run through ask
models_check() { # ENGINE
  local e=$1 snap asked seen now_s models added removed detail count list pick missed=""
  snap=${FLEET_MODELS_DIR:-$FLEET_STATE}/models-$e.txt
  asked=${snap%.txt}.asked seen=${snap%.txt}.changed now_s=$(date +%s)
  if [[ ! -e $asked ]] || (( now_s - $(stat -c %Y -- "$asked") >= models_every )); then
    mkdir -p -- "${snap%/*}" && touch -- "$asked"
    if models=$(eng_models "$e") && [[ -n $models ]]; then
      if [[ -s $snap ]]; then
        added=$(LC_ALL=C comm -13 "$snap" - <<<"$models" 2>/dev/null | paste -sd' ' -)
        removed=$(LC_ALL=C comm -23 "$snap" - <<<"$models" 2>/dev/null | paste -sd' ' -)
        if [[ -n $added$removed ]]; then
          detail=""
          [[ -n $added ]] && detail+="+${added// / +} "
          [[ -n $removed ]] && detail+="-${removed// / -} "
          # A second change within the warning's days adds to it, so the first is not lost.
          [[ -s $seen ]] && (( now_s - $(stat -c %Y -- "$seen") < models_warn )) || : >"$seen"
          printf '%s %s\n' "$(date '+%m-%d')" "${detail% }" >>"$seen"
        fi
      fi
      printf '%s\n' "$models" >"$snap.tmp" && mv -f -- "$snap.tmp" "$snap"
    else
      missed=1
    fi
  fi
  if [[ ! -s $snap ]]; then
    report warn "models $e" "its model list could not be read (asked $(date -r "$asked" '+%m-%d %H:%M')): changes go unseen" about=unread
    return
  fi
  count=$(grep -c . -- "$snap")
  if [[ -s $seen ]] && (( now_s - $(stat -c %Y -- "$seen") < models_warn )); then
    report warn "models $e" "changed $(paste -sd';' - <"$seen" | sed 's/;/; /g'): review routing in docs/engines.md" count="$count"
  elif [[ $asked -nt $snap ]] && (( now_s - $(stat -c %Y -- "$snap") >= 2 * models_every )); then
    report warn "models $e" "not read since $(date -r "$snap" '+%m-%d %H:%M') (its listing failed): changes go unseen" count="$count" about=unread
  elif [[ -n $missed ]]; then
    report warn "models $e" "unknown: its listing failed or ran out of time; the $count models read $(date -r "$snap" '+%m-%d %H:%M') stand" count="$count" about=unread
  else
    report ok "models $e" "$count models$([[ ! $asked -nt $snap ]] || date -r "$snap" '+ (read %m-%d %H:%M, the last listing failed)')" count="$count"
  fi
  # The model delegate runs agy on, against the recorded list: the
  # measured ENG_AGY_MODEL gone means delegates moved to an unmeasured pick, or
  # fail when no Gemini -high is left; a FLEET_AGY_MODEL of this run's shell is
  # checked too (the timer's environment has none).
  if [[ $e == agy ]]; then
    list=$(cat -- "$snap")
    pick=$(eng_pick_model agy "$list")
    if [[ -n ${FLEET_AGY_MODEL-} ]] && ! grep -qxF -- "$FLEET_AGY_MODEL" <<<"$list"; then
      report warn "model agy" "FLEET_AGY_MODEL $FLEET_AGY_MODEL is not in its model list: agy delegates fail with it" model="$FLEET_AGY_MODEL"
    elif ! grep -qxF -- "$ENG_AGY_MODEL" <<<"$list"; then
      if grep -qxF -- "$pick" <<<"$list"; then
        report warn "model agy" "$ENG_AGY_MODEL (fleet/engines.sh) is gone: delegates run on $pick, unmeasured; see docs/engines.md" model="$pick"
      else
        report warn "model agy" "$ENG_AGY_MODEL (fleet/engines.sh) is gone and no Gemini -high replaces it: agy delegates fail" model="$pick"
      fi
    else
      report ok "model agy" "$pick${FLEET_AGY_MODEL:+ (this shell: FLEET_AGY_MODEL $FLEET_AGY_MODEL)}" model="${FLEET_AGY_MODEL:-$pick}"
    fi
  fi
}
for e in "${ENGINES[@]}"; do
  eng_has "$e" || continue
  of_models="models $e"
  [[ $e != agy ]] || of_models+=$'\nmodel agy'
  ask "$of_models" models_check "$e"
done
# Every PR a fleet lane opens carries engine:<agy|copilot|opus|sonnet>:
# the review cap counts free-engine PRs by it and `fleet prs` costs each engine's
# reviews by it, so an unlabelled one is invisible to both. One GitHub read of the
# active sisters, cached FLEET_DOCTOR_PRS_TTL seconds (the timer runs every few
# minutes); FLEET_PRS=0 skips it (the suite).
# shellcheck disable=SC2329 # run through ask
labels_check() {
  local prs_out prs_n prs_do prs_why
  if prs_out=$(FLEET_REVIEW_CAP_TTL=${FLEET_DOCTOR_PRS_TTL:-900} timeout 40 python3 -I "$here/review_queue.py" unlabelled 2>/dev/null); then
    prs_n=$(jq ".prs | length" <<<"$prs_out")
    if (( prs_n > 0 )); then
      prs_do=$(jq -r '[.prs[:5][] | "gh pr edit \(.number) -R \(.slug) --add-label engine:<x>"] | join("; ")' <<<"$prs_out")
      report warn "engine labels" "$prs_n open PRs carry no engine:<x> label: $(jq -r '[.prs[] | "\(.repo)#\(.number)"] | join(" ")' <<<"$prs_out") (label each: gh pr edit N -R OWNER/REPO --add-label engine:<x>)" count="$prs_n" about="$(jq -r --arg sep "$SEP" '[.prs[] | "\(.repo)#\(.number)"] | join($sep)' <<<"$prs_out")" do="$prs_do (<x>: agy, copilot, opus or sonnet, the one that wrote it)"
    else
      report ok "engine labels" "every open fleet PR names its engine"
    fi
  else
    prs_why=$(jq -r '.error // empty' <<<"$prs_out" 2>/dev/null)
    report warn "engine labels" "unknown: the open PRs could not be read: ${prs_why:-no answer}" about=unread
  fi
}
[[ ${FLEET_PRS:-1} == 0 ]] || ask "engine labels" labels_check
# The push gate: every worktree of every repo under FLEET_DIR pushes through the
# pre-push hook that refuses a tree make pre-push has not stamped (fleet launch and
# fleet install put it in; fleet ci-gate ensure ROOT does it by hand).
# shellcheck disable=SC2329 # run through ask
gate_check() {
  local gate_out gate_bad
  if gate_out=$(timeout 30 python3 -I "$here/ci_gate.py" doctor "${FLEET_DIR:-$HOME/ajsoftworks}" 2>&1); then
    report ok "ci gate hook" "$(tail -n 1 <<<"$gate_out")"
  elif (( $? == 124 )); then
    report warn "ci gate hook" "unknown: the sweep of the repos under ${FLEET_DIR:-$HOME/ajsoftworks} took over 30 s and was stopped; run fleet ci-gate doctor" about=unread do="fleet ci-gate doctor"
  else
    gate_bad=$(grep -vc '^ci-gate hook:' <<<"$gate_out")
    report warn "ci gate hook" "$(tail -n 1 <<<"$gate_out"): $(head -n 3 <<<"$gate_out" | tr '\n' ' ')(run fleet ci-gate ensure, or fleet ci-gate doctor for the full list)" count="$gate_bad" about="$(grep -v '^ci-gate hook:' <<<"$gate_out" | tr '\n' "$SEP")" do="fleet ci-gate ensure ${FLEET_DIR:-$HOME/ajsoftworks}"
  fi
}
ask "ci gate hook" gate_check
take_answers all
# A trouble this run did not find is over: some checks say nothing when all is well, and one that found
# two may find one. Closed now, so that one that returns within the hour is logged again.
for f in "$FLEET_STATE/repeats/doctor-"*; do
  f=${f##*/}
  if [[ -n ${still["$f"]-} ]] || ! flog_met "$f"; then continue; fi
  c=""
  [[ ${MET[4]} =~ \"check\":\"([^\"\\]+)\" ]] && c=${BASH_REMATCH[1]}
  if [[ -n $c && -z ${reported["$c"]-} ]]; then
    flog_change_end "$f" INFO "doctor: $c no longer reported" event=fleet.doctor.check_cleared check="$c"
  else
    flog_change_end "$f"
  fi
done
flog_change_sweep
# What is new since the last runs goes to the orchestrator in one message; what does not reach him is
# planned again at the next run.
tell_orchestrator() {
  local msg
  local -x FLEET_STATE=$FLEET_STATE FLEET_SEND_WAIT=${FLEET_SEND_WAIT:-20} # the unit's time limit covers the checks too
  if ! msg=$(printf '%s\n' "${tell_rows[@]}" | timeout 15 python3 -I "$here/doctor_tell.py" plan 2>&1); then
    flog_change tell-plan failed ERROR "doctor: could not work out what is new for the orchestrator" event=fleet.doctor.tell_failed state="$FLEET_STATE" said="${msg##*$'\n'}"
    return
  fi
  flog_change_end tell-plan
  [[ -n $msg ]] || return 0
  if ! orch_tell "$msg"; then
    flog_change tell-doctor "${TOLD:-none}" INFO "doctor: the orchestrator was not told what is new; the next run tries again" event=fleet.doctor.not_told pane="${TOLD_PANE:-none}" result="${TOLD:-none}"
    return
  fi
  flog_change_end tell-doctor
  flog INFO "doctor: told the orchestrator what is new" event=fleet.doctor.told pane="$TOLD_PANE" result="$TOLD" said="${msg:0:1000}"
  timeout 15 python3 -I "$here/doctor_tell.py" sent 2>/dev/null ||
    flog ERROR "doctor: could not keep what the orchestrator was told, so he may hear it twice" event=fleet.doctor.tell_failed state="$FLEET_STATE"
}
# The run's time and its slowest checks: what to look at first when a run is slow.
ms_now
slowest=$(printf '%s\n' "${results[@]}" | sort -t$'\t' -k4,4rn | awk -F'\t' 'NR <= 5 { printf "%s%s %d", (NR > 1 ? ", " : ""), $2, $4 }')
if [[ -n $json ]]; then
  write_report
  [[ -z $answers ]] || : >"$answers/whole" # what is left is telling
  flog INFO "doctor ran" event=fleet.doctor.ran failed="$failed" ms:="$((MS_NOW - ran_from))" checks:="${#results[@]}" slowest_ms="$slowest"
  # Only the timer's run tells: a report written elsewhere is someone looking.
  [[ $(readlink -m -- "$json") != "$(readlink -m -- "$KLEPSYDRA_DIR/fleet-health.json")" ]] || tell_orchestrator
else
  flog INFO "doctor ran" event=fleet.doctor.ran failed="$failed" ms:="$((MS_NOW - ran_from))" checks:="${#results[@]}" slowest_ms="$slowest"
  [[ -z $answers ]] || : >"$answers/whole"
fi
exit "$failed"
