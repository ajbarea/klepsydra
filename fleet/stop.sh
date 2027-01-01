#!/usr/bin/env bash
# stop.sh stop --all [WHY] [--dry-run] (`fleet stop`): one command stops every agent the fleet started
# and keeps them stopped. stop.sh start (`fleet start`) ends that.
#   1. The stop file goes first ($FLEET_STATE/stopped: when, by whom, why). Every program that starts or
#      wakes an agent reads it (fleet/stopped.sh, fleet/stopped.py) and starts nothing.
#   2. Then the agents end: workers, headless and delegate jobs, a CI triage, and the orchestrator last. Each gets
#      TERM on its own scope and processes, FLEET_STOP_WAIT_S (15) to go, then KILL.
#   3. It looks again until one whole pass finds none, FLEET_STOP_PASSES (6) times at most, so a start that had
#      passed its check just before the file came ends too. What it could not end it names.
# Exits 0 only when nothing is left and the file is written, 1 otherwise, 2 for a call it refuses.
# An agent is what the fleet has a record of, compared with what runs now: a pane whose own start command is
# fleet/launch.sh's or fleet delegate's, a pane on record that still runs its recorded session, a job's runner
# or scope, and what the CI watch triages with. Every other pane stays, such as a Claude window of your own; so does the tmux server.
# Nothing is deleted: worktrees, branches, rows, briefs and transcripts stay for fleet recover. Slurm jobs and
# GitHub runs are outside it.
# A terminal and the orchestrator may stop the fleet; only a terminal may start it. --dry-run changes nothing.
# research(2027-01): `systemctl stop` of a scope sends every process in it TERM, and KILL once TimeoutStopSec
# has passed (KillMode=control-group), https://www.freedesktop.org/software/systemd/man/latest/systemd.kill.html;
# a pane whose remain-on-exit is off closes as its process ends, and pane-died runs only for one that stays,
# https://man.openbsd.org/tmux.1#remain-on-exit
set -u
FLEET_TARGET=fleet::stop
here=$(dirname "$(readlink -f "$0")")
verb=${1:-}
(( $# )) && shift
# A dry run writes nothing, a log line included.
[[ " $* " != *" --dry-run "* ]] || FLEET_LOG=/dev/null
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
SC=${FLEET_SYSTEMCTL:-systemctl}
RUN=${FLEET_SYSTEMD_RUN:-systemd-run}
REGISTRY=$FLEET_STATE/panes.tsv FLEET_FINISHED=$FLEET_STATE/finished.tsv # this state's own, whatever is set
STOP_F=$(fleet_stop_file)
USAGE="usage: fleet stop --all [WHY] [--dry-run] | fleet start"
say() { printf '%s\n' "$*"; }

# The live fleet, or a test that shares nothing with it: one of the two halves alone would end the real agents
# from a test's records, or a test's from the real ones.
whole_environment() {
  local home real=0
  home=$(getent passwd "$(id -u)" | cut -d: -f6)
  [[ -n $home ]] || { err "your home folder is not known, so the live fleet cannot be told from a test"; return 1; }
  [[ -d $FLEET_STATE ]] || { err "no state folder at $FLEET_STATE, so there is no fleet here"; return 1; }
  [[ "$(readlink -f -- "$FLEET_STATE")/" != "$(readlink -m -- "$home/.local/state/fleet-orchestrator")/"* ]] || real=1
  if (( real )); then
    [[ $FLEET_SOCK == klepsydra && ${TMUX_TMPDIR:-/tmp} -ef /tmp && $HOME -ef $home ]] && return 0
  else
    [[ $FLEET_SOCK != klepsydra ]] && return 0
  fi
  err "half a test environment: the state folder ($FLEET_STATE) is $( ((real)) && echo "the live fleet's" || echo "a test's"), but the tmux server (FLEET_SOCK=$FLEET_SOCK, TMUX_TMPDIR=${TMUX_TMPDIR:-}) or HOME is not. Nothing was touched; set both, or neither."
  return 1
}

# --- who calls ---

# The agents this process runs under: the pid of each Claude Code, agy or Copilot above it, nearest first.
agents_above() {
  local p=$PPID line
  local -a argv f
  while [[ $p =~ ^[0-9]+$ ]] && (( p > 1 )); do
    argv=()
    { mapfile -d '' -t argv <"/proc/$p/cmdline"; } 2>/dev/null
    case "${argv[0]-}" in
      claude | */claude | agy | */agy | copilot | */copilot) echo "$p" ;;
      node | */node | bun | */bun) case "${argv[1]-}" in *claude* | *copilot* | *agy*) echo "$p" ;; esac ;;
    esac
    { IFS= read -r line <"/proc/$p/stat"; } 2>/dev/null || return 0
    read -ra f <<<"${line##*) }"
    p=${f[1]-}
  done
}
# Sets CALLER: terminal, orchestrator or agent. The name is in the agent's own process, as launch.sh started it.
CALLER=agent
caller() {
  local env pane
  local -a above
  mapfile -t above < <(agents_above)
  if (( ${#above[@]} == 0 )); then
    # An agent's command that left its session behind still has its names, or its scope.
    [[ -z ${CLAUDECODE:-}${KLEPSYDRA_AGENT:-}${KLEPSYDRA_HEADLESS:-} ]] || return
    env=$(proc_cgroup self)
    [[ ${env##*/} == fleet-*.scope ]] || CALLER=terminal
    return
  fi
  (( ${#above[@]} == 1 )) || return
  env=$'\n'$(proc_env "${above[0]}" /proc)$'\n'
  [[ $env != *$'\n'KLEPSYDRA_HEADLESS=* ]] || return
  if [[ $env == *$'\n'"KLEPSYDRA_AGENT=$FLEET_ORCH_NAME"$'\n'* ]]; then
    # A one-shot claude that he starts has his name too.
    tr '\0' '\n' 2>/dev/null <"/proc/${above[0]}/cmdline" | grep -qxE -- '-p|--print' || CALLER=orchestrator
    return
  fi
  # One who took over by hand has no such name: then the pane on record must hold this very process.
  [[ $env != *$'\n'KLEPSYDRA_AGENT=* ]] && pane=$(orchestrator) && orch_runs &&
    tree "$(t display-message -p -t "$pane" '#{pane_pid}' 2>/dev/null)" && in_tree "${above[0]}" && CALLER=orchestrator
}

# --- what runs ---

# TREE: PID and all processes below it, as pid:start, never this command or what it started.
TREE=()
tree() { # PID
  local p q at i=0
  local -A kids=()
  TREE=()
  [[ ${1:-} =~ ^[1-9][0-9]*$ ]] || return 1
  while read -r p q; do kids[$q]+=" $p"; done < <(ps -eo pid=,ppid= 2>/dev/null)
  local -a todo=("$1")
  while (( i < ${#todo[@]} )); do
    p=${todo[i++]}
    [[ $p != "$$" ]] || continue
    at=$(FLEET_PROC=/proc proc_start "$p") && TREE+=("$p:$at")
    # shellcheck disable=SC2206 # pids are words
    todo+=(${kids[$p]:-})
  done
  (( ${#TREE[@]} ))
}
in_tree() { [[ " ${TREE[*]%%:*} " == *" $1 "* ]]; } # PID
alive() { PROC_ROOT=/proc proc_is "${1%%:*}" "${1#*:}"; } # PID:START
# The scopes of agent NAME that the processes in TREE are in, one a line, as the kernel names them now. Only its own:
# a test's panes sit in the scope of the agent that runs the test.
scopes_of() { # NAME
  local p
  for p in "${TREE[@]}"; do
    p=$(FLEET_PROC=/proc proc_cgroup "${p%%:*}") || continue
    p=${p##*/}
    [[ $p == "fleet-$1-"* && ${p#"fleet-$1-"} =~ ^[0-9]+\.scope$ ]] && printf '%s\n' "$p"
  done | sort -u
}
scope_runs() { # UNIT, as a job's record names it
  [[ $1 =~ ^fleet-(headless|delegate)-[A-Za-z0-9._-]+-[0-9]+$ ]] && any_unit "$1.scope"
}
# Whether one of these scopes still holds a process: "deactivating" has one that did not go at TERM.
any_unit() { # UNIT...
  local said
  (( $# )) || return 1
  said=$(timeout 15 "$SC" --user show -p ActiveState --value "$@" 2>/dev/null) ||
    { [[ $TROUBLE == *"systemd did not say"* ]] || trouble "systemd did not say whether $* still runs"; return 1; }
  grep -qE '^(active|activating|deactivating|reloading)$' <<<"$said"
}

# ITEMS: one agent each, as KIND, NAME, PANE, PID and UNIT ("-" for none). OTHERS: the panes that stay.
# TROUBLE: why some could not be looked for.
ITEMS=() OTHERS=() TROUBLE=""
trouble() { TROUBLE+="${TROUBLE:+; }$1"; }
SEP=$'\x1f'
item() { ITEMS+=("$1$SEP$2$SEP$3$SEP$4$SEP$5"); } # KIND NAME PANE PID UNIT
look() {
  ITEMS=() OTHERS=() TROUBLE=""
  command -v jq >/dev/null || trouble "jq is missing, so the jobs' records cannot be read"
  look_panes
  look_headless
  look_delegates
  look_triages
  look_ended
}
AGENT_RE='(^|[ "])KLEPSYDRA_AGENT=([^ ]+) KLEPSYDRA_SESSION=[0-9a-f-]{36} '
LANE_RE='^_eng-[a-z]+-([0-9]{4}-[0-9]{6}-[0-9a-f]{4})$'
look_panes() {
  local out rc id pid dead win cmd orch="" name sid
  # The start command last, its control characters as _: it may hold any text.
  out=$(unset TMUX; timeout 20 tmux -L "$FLEET_SOCK" list-panes -a \
    -F $'#{pane_id}\t#{pane_pid}\t#{pane_dead}\t_#{s/[^ -~]/_/:window_name}\t#{s/[^ -~]/_/:pane_start_command}' 2>&1)
  rc=$?
  if (( rc )); then
    case $out in
      *"no server running"* | *"No such file or directory"* | *"Connection refused"*) return 0 ;;
    esac
    trouble "the fleet's tmux server did not list its panes (${out:-no answer in 20 s})"
    return 1
  fi
  orch=$(orchestrator)
  [[ -n $orch ]] && orch_runs || orch=""
  while IFS=$'\t' read -r id pid dead win cmd; do
    [[ $id =~ ^%[0-9]+$ && $pid =~ ^[1-9][0-9]*$ && $dead == 0 ]] || continue
    name=""
    if [[ $id == "$orch" ]]; then name=$FLEET_ORCH_NAME
    elif [[ $cmd =~ $AGENT_RE ]]; then name=${BASH_REMATCH[2]}
    elif [[ $win =~ $LANE_RE && $cmd == *"/delegate.sh __engine "* && -f $FLEET_STATE/delegate/${BASH_REMATCH[1]}/meta.json ]]; then
      item delegate "${BASH_REMATCH[1]}" "$id" "$pid" -
      continue
    else
      while IFS=$'\t' read -r _ name _ sid _; do
        in_pane "$id" "$pid" "$sid" && break
      done < <(awk -F'\t' -v p="$id" '$1 == p' "$REGISTRY" "$FLEET_FINISHED" 2>/dev/null) || name=""
    fi
    if [[ -z $name ]]; then OTHERS+=("$id ($(t display-message -p -t "$id" '#{pane_current_command}' 2>/dev/null))")
    elif [[ $name == "$FLEET_ORCH_NAME" ]]; then item orchestrator "$name" "$id" "$pid" -
    else item worker "$name" "$id" "$pid" -; fi
  done < <(printf '%s\n' "$out") # no here-string: a long one is a file, which a full disk has no room for
}
# Whether PANE, whose process is PID, runs recorded session SID now: its Claude Code names it, or the session's
# own process is in the pane. A row alone says nothing: a later tmux server hands the same pane numbers out.
in_pane() { # PANE PID SID
  local runs pid
  [[ $3 =~ $UUID_RE ]] || return 1
  runs=$(pane_claude "$1") && [[ $runs == "$3" ]] && return 0
  pane_runs "$1" "$3" && pid=$(session_pid "$3") && tree "$2" && in_tree "$pid"
}
# The records FILE of the jobs in FOLDER, each through JQ; "?" and the file for one that does not read.
records() { # FOLDER FILE JQ
  local f
  for f in "$FLEET_STATE/$1"/*/"$2"; do
    [[ -f $f ]] || continue
    { [[ -s $f ]] && jq -r "$3"' | map(tostring | gsub("[\\t\\n]"; " ")) | join("\t")' "$f" 2>/dev/null; } || printf '?\t%s\n' "$f"
  done
}
look_headless() {
  local f name unit began pid runs
  while IFS=$'\t' read -r f name unit began; do
    # Its runner's command line names it all the same.
    if [[ $f == '?' ]]; then f=$name name=${name%/job.json} name=${name##*/} unit=- began=0; fi
    f=${f%/job.json} pid="" runs=""
    [[ $f == */"$name" ]] || continue
    { read -r pid <"$f/pid"; } 2>/dev/null
    [[ $pid != gave-up ]] || continue
    if [[ $pid =~ ^[1-9][0-9]*$ ]] && tr '\0' ' ' 2>/dev/null <"/proc/$pid/cmdline" | grep -qF "headless.sh --run $name "; then
      runs=1
    else
      # No runner yet: one that still comes ends by itself at the stop file.
      [[ -z $pid && $began =~ ^[0-9]+$ ]] && (( EPOCHSECONDS - began < 60 )) && runs=1
      pid=-
    fi
    if scope_runs "$unit"; then runs=1; else unit=-; fi
    [[ -z $runs ]] || item headless "$name" - "$pid" "$unit"
  done < <(records headless job.json 'select(.state == "running") | [input_filename, .name, (.unit // "-"), (.started_epoch // 0)]')
}
look_delegates() {
  local f id pid start unit
  while IFS=$'\t' read -r f pid start unit; do
    if [[ $f == '?' ]]; then
      # A job's time limit is under 28 hours: an older one is over.
      [[ -z $(find "$pid" -mmin -1680 2>/dev/null) ]] || trouble "a delegate's record does not read, so it may still run: $pid (move it away once it is over)"
      continue
    fi
    id=${f%/meta.json} id=${id##*/}
    [[ $pid =~ ^[1-9][0-9]*$ ]] && alive "$pid:$start" || pid=-
    scope_runs "$unit" || unit=-
    [[ $pid == - && $unit == - ]] || item delegate "$id" - "$pid" "$unit"
  done < <(records delegate meta.json 'select(.runner) | [input_filename, .runner, (.runner_start // "-"), (.unit // "-" | if . == "" then "-" else . end)]')
}

# The CI watch runs a claude to triage a red run: what is below the watch ends, never the watch.
look_triages() {
  local f pid start
  for f in "$FLEET_STATE/ci/triaging-"*; do
    pid="" start=""
    { read -r pid start <"$f"; } 2>/dev/null
    [[ $pid =~ ^[1-9][0-9]*$ ]] && alive "$pid:$start" && item triage "${f##*/triaging-}" - "$pid" -
  done
  return 0
}

# The scopes already told to stop, asked about until they are empty: their pane or record may be gone before they are.
ENDED=()
look_ended() {
  local u
  for u in "${ENDED[@]}"; do
    [[ "${ITEMS[*]}$SEP" != *"$SEP${u%.scope}$SEP"* && "${ITEMS[*]} " != *"$SEP${u%.scope} "* ]] && any_unit "$u" && item scope "${u%.scope}" - - "${u%.scope}"
  done
  return 0
}

told_of() { # ITEM: how a line names it
  local kind name pane pid unit
  IFS=$SEP read -r kind name pane pid unit <<<"$1"
  if [[ $kind == orchestrator ]]; then printf 'orchestrator'; else printf '%s %s' "$kind" "$name"; fi
  if [[ $pane != - ]]; then printf ' (%s, pid %s)' "$pane" "$pid"
  elif [[ $pid != - ]]; then printf ' (pid %s)' "$pid"; fi
}

# --- ending them ---

send_sig() { # SIG PID:START...
  local sig=$1 p
  shift
  for p in "$@"; do alive "$p" && kill -s "$sig" -- "${p%%:*}" 2>/dev/null; done
}
any_alive() { # PID:START...
  local p
  for p in "$@"; do alive "$p" && return 0; done
  return 1
}
# End the agents given: TERM, the wait, then KILL for what stays. Their panes close with them.
end_all() { # ITEM...
  local it kind name pane pid unit u p until
  local -a procs=() units=() panes=() later=()
  for it in "$@"; do
    IFS=$SEP read -r kind name pane pid unit <<<"$it"
    [[ $unit == - ]] || units+=("$unit.scope")
    if [[ $pid != - ]] && tree "$pid"; then
      [[ $kind != triage ]] || TREE=("${TREE[@]:1}")
      # A delegate's own script says how its job ended once its engine is gone, so it gets no TERM.
      if [[ $kind == delegate && $unit != - ]]; then later+=("${TREE[@]}"); else procs+=("${TREE[@]}"); fi
      while IFS= read -r u; do units+=("$u"); done < <(scopes_of "$([[ $kind == worker || $kind == orchestrator ]] || printf '%s-' "$kind")$name")
    fi
    if [[ $pane != - ]]; then
      panes+=("$pane $pid")
      # It closes as its process ends, so that pane-died does not show this as a crash.
      t if-shell -t "$pane" -F "#{==:#{pane_pid},$pid}" "set-option -p -t $pane remain-on-exit off" 2>/dev/null
    fi
  done
  for u in "${units[@]}"; do [[ " ${ENDED[*]} " == *" $u "* ]] || ENDED+=("$u"); done
  (( ${#units[@]} == 0 )) || timeout 20 "$SC" --user stop --no-block "${units[@]}" 2>/dev/null
  send_sig TERM "${procs[@]}"
  until=$((SECONDS + WAIT_S))
  while { any_alive "${procs[@]}" "${later[@]}" || any_unit "${units[@]}"; } && (( SECONDS < until )); do sleep 0.2; done
  if any_alive "${procs[@]}" "${later[@]}" || any_unit "${units[@]}"; then
    (( ${#units[@]} == 0 )) || timeout 20 "$SC" --user kill --signal=KILL "${units[@]}" 2>/dev/null
    # With what they started since, which no list has yet.
    for p in "${procs[@]}" "${later[@]}"; do alive "$p" && tree "${p%%:*}" && send_sig KILL "${TREE[@]}"; done
    sleep 0.5
  elif (( ${#procs[@]} + ${#later[@]} + ${#units[@]} == 0 )); then
    sleep 2 # a scope or a runner on its way, with no process to watch yet
  fi
  for p in "${panes[@]}"; do
    t if-shell -t "${p% *}" -F "#{==:#{pane_pid},${p#* }}" "kill-pane -t ${p% *}" 2>/dev/null
  done
  for it in "$@"; do
    say "ending: $(told_of "$it")"
    flog INFO "fleet stop ended an agent" event=fleet.stop.agent_ended agent="$(told_of "$it")" 2>/dev/null
  done
}

# The stop file. Being there is enough, so it is made first and filled after; one that says something keeps it.
write_stop_file() { # BY WHY
  local tmp
  [[ -e $STOP_F || -L $STOP_F ]] || (umask 077; set -C; : >"$STOP_F") 2>/dev/null
  if [[ -f $STOP_F && ! -s $STOP_F ]] && tmp=$(mktemp "$STOP_F.XXXXXX" 2>/dev/null); then
    { printf '%s\t%s\t%s\n' "$EPOCHSECONDS" "$1" "$2" >"$tmp" && mv -f -- "$tmp" "$STOP_F"; } 2>/dev/null || rm -f -- "${tmp:?}"
  fi
  [[ -e $STOP_F || -L $STOP_F ]]
}

# The orchestrator's own call would end with him, so it goes on in a scope and a session of its own. He waits
# for it, for as long as he lasts. Returns only when it did not begin.
on_its_own() { # WHY
  local log
  local -a run=()
  mkdir -p -- "$FLEET_STATE/log" 2>/dev/null
  log=$(mktemp "$FLEET_STATE/log/stop-XXXXXX.log" 2>/dev/null || mktemp) || return 1
  [[ ${FLEET_SCOPE:-1} == 0 ]] || run=("$RUN" --user --scope --quiet --collect --unit="klepsydra-stop-$$-$EPOCHSECONDS" --) # no agent's scope begins so
  # shellcheck disable=SC2016 # $@ is the inner shell's
  setsid -f env -u CLAUDECODE -u KLEPSYDRA_AGENT -u KLEPSYDRA_SESSION -u KLEPSYDRA_HEADLESS -u TMUX -u TMUX_PANE \
    FLEET_STOP_BY="the orchestrator" "${run[@]}" bash -c 'trap "" HUP; bash "$@"; echo "exit $?"' stop \
    "$here/stop.sh" stop --all "$1" </dev/null >"$log" 2>&1
  for _ in $(seq 50); do
    grep -q '^stopping the fleet' "$log" 2>/dev/null && break
    sleep 0.2
  done
  grep -q '^stopping the fleet' "$log" 2>/dev/null || { cat -- "$log" >&2; return 1; }
  say "the stop runs on its own and ends this session last. Its output: $log"
  until grep -q '^exit [0-9]*$' "$log"; do sleep 1; done
  cat -- "$log"
  exit "$(sed -n 's/^exit //p' "$log" | tail -n 1)"
}

stop_all() { # BY WHY
  local by=$1 why=$2 wrote=1 lock="" launches="" pass it left=""
  local -a others
  trap '' HUP PIPE # a terminal that closes does not leave it half done
  say "stopping the fleet: $why"
  if ! write_stop_file "$by" "$why"; then
    wrote=0
    err "the stop file could not be written in $FLEET_STATE, so nothing keeps the agents stopped; they are ended all the same"
  fi
  { exec {lock}>>"$FLEET_STATE/.stop.lock"; } 2>/dev/null || lock=""
  if [[ -n $lock ]] && ! flock -n "$lock"; then
    err "another fleet stop --all is running and ends the agents; the stop file is there"
    exit 1
  fi
  flog WARN "fleet stop: every agent is being ended" event=fleet.stop.began by="$by" why="$why" written="$wrote" 2>/dev/null
  # A launch opens its window under this lock and asks for the file there: after one turn none can still open one.
  if { exec {launches}>>"$FLEET_STATE/.launch.lock"; } 2>/dev/null; then
    flock -w "$WAIT_S" "$launches"
    exec {launches}>&-
  fi
  for (( pass = 1; pass <= PASSES; pass++ )); do
    look
    if nothing_left; then
      sleep "$SETTLE_S" # a start on its way shows itself
      look
      nothing_left && break
    fi
    others=()
    for it in "${ITEMS[@]}"; do [[ $it == orchestrator"$SEP"* ]] || others+=("$it"); done
    # He goes once the others have, or once they had their tries.
    if (( ${#others[@]} && pass <= PASSES / 2 )); then end_all "${others[@]}"
    elif (( ${#ITEMS[@]} )); then end_all "${ITEMS[@]}"
    else sleep 1; fi
  done
  nothing_left || look # the last pass ended some
  (( ${#OTHERS[@]} == 0 )) || say "left as they are, not started by the fleet: ${OTHERS[*]}"
  if ! nothing_left; then
    for it in "${ITEMS[@]}"; do left+="${left:+, }$(told_of "$it")"; done
    left+="${TROUBLE:+${left:+; }$TROUBLE}"
    flog ERROR "fleet stop could not end everything" event=fleet.stop.incomplete left="$left" 2>/dev/null
    err "could not end: $left"
    say "NOT STOPPED: see what is named above, then run fleet stop --all again."
    return 1
  fi
  if (( ! wrote )) && ! write_stop_file "$by" "$why"; then
    flog ERROR "fleet stop ended the agents, but could not write its file" event=fleet.stop.not_written folder="$FLEET_STATE" 2>/dev/null
    say "NOT STOPPED for good: no agent runs now, but the stop file could not be written in $FLEET_STATE, so the fleet may start some again. Make room there and run fleet stop --all again, or end its services: systemctl --user stop fleet-resume-at-reset.service fleet-keepalive.timer fleet-tmux-watch.timer fleet-schedule.timer fleet-ci-watch.service"
    return 1
  fi
  flog WARN "the fleet is stopped" event=fleet.stop.done by="$by" why="$why" 2>/dev/null
  say "the fleet is stopped: no agent runs, and none starts until fleet start in a terminal."
}
nothing_left() { (( ${#ITEMS[@]} == 0 )) && [[ -z $TROUBLE ]]; }

start() {
  local lock tmp was=""
  [[ $CALLER == terminal && -t 0 ]] || { err "fleet start is for a person: run it in a terminal, outside an agent's session"; exit 2; }
  if ! fleet_stopped; then say "the fleet is not stopped"; return 0; fi
  if { exec {lock}>>"$FLEET_STATE/.stop.lock"; } 2>/dev/null && ! flock -n "$lock"; then
    err "fleet stop --all is still running; wait for it to end"
    exit 1
  fi
  # What the file said stays beside it, after the time the stop ended: fleet recover's briefs give it as the reason.
  [[ ! -f $STOP_F ]] || { IFS= read -r was <"$STOP_F"; } 2>/dev/null || :
  if tmp=$(mktemp "$STOP_F.last.XXXXXX" 2>/dev/null); then
    { printf '%s\t%s\n' "$EPOCHSECONDS" "$was" >"$tmp" && mv -f -- "$tmp" "$STOP_F.last"; } 2>/dev/null || rm -f -- "${tmp:?}"
  fi
  rm -f -- "${STOP_F:?}" 2>/dev/null
  if fleet_stopped; then
    err "the stop could not be ended, $STOP_F cannot be removed: $STOPPED_SAID"
    exit 1
  fi
  flog INFO "the stop is over" event=fleet.stop.ended was="$was" 2>/dev/null
  say "the stop is over. No agent was started."
  say "fleet recover brings the workers and the orchestrator back, each from its brief and transcript. Left alone, fleet keepalive does so at its next pass, within 10 minutes, and fleet schedule sends what fell due."
  say "Headless and delegate jobs do not come back: fleet headless --status lists them, and their worktrees are still there."
}

# --- the call ---

whole_environment || exit 2
case $verb in
  start)
    case ${1:-} in -h | --help) say "$USAGE"; exit 0 ;; esac
    (( $# == 0 )) || { err "$USAGE"; exit 2; }
    caller
    start
    exit ;;
  stop) ;;
  *) err "$USAGE"; exit 2 ;;
esac
all=0 dry=0 why=""
for a in "$@"; do
  case $a in
    --all) all=1 ;;
    --dry-run) dry=1 ;;
    -h | --help) say "$USAGE"; sed -n '2,/^# research/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) fleet_unknown_opt "$a" "$USAGE" ;;
    *) why+="${why:+ }$a" ;;
  esac
done
(( all )) || { err "$USAGE"; exit 2; }
WAIT_S=$(num_env FLEET_STOP_WAIT_S 15 1 300) || exit 2
PASSES=$(num_env FLEET_STOP_PASSES 6 2 50) || exit 2
SETTLE_S=$(num_env FLEET_STOP_SETTLE_S 1 0 60) || exit 2
why=${why//[[:cntrl:]]/ }
why=${why:-no reason given}
caller
[[ $CALLER != agent ]] || { err "a worker cannot stop the fleet: ask the orchestrator, or run fleet stop --all in a terminal"; exit 2; }
if (( dry )); then
  look
  (( ${#ITEMS[@]} )) || say "no agent of the fleet runs"
  for it in "${ITEMS[@]}"; do say "would end: $(told_of "$it")"; done
  (( ${#OTHERS[@]} == 0 )) || say "would stay, not started by the fleet: ${OTHERS[*]}"
  [[ -z $TROUBLE ]] || { err "$TROUBLE"; exit 1; }
  exit 0
fi
if [[ $CALLER == orchestrator ]]; then
  on_its_own "$why"
  # It did not begin: on, in his own session, where a TERM meant for him does not end it.
  trap '' TERM
fi
stop_all "${FLEET_STOP_BY:-$([[ $CALLER == orchestrator ]] && echo "the orchestrator" || echo "$(id -un) in a terminal")}" "$why"
