#!/usr/bin/env bash
# stop.sh stop --all [WHY] [--dry-run] (`fleet stop`): one command stops every agent the fleet started
# and keeps them stopped. stop.sh start (`fleet start`) ends that.
#   1. The stop file goes first ($FLEET_STATE/stopped: when, by whom, why). Every program that starts or
#      wakes an agent reads it (fleet/stopped.sh, fleet/stopped.py) and starts nothing.
#   2. Then the agents end: workers, headless and delegate jobs, a CI triage, and the orchestrator last. Each gets
#      TERM on its own scope and processes, FLEET_STOP_WAIT_S (15) to go, then KILL.
#   3. It looks again until one whole pass finds none, FLEET_STOP_PASSES (6) times at most, so a start that had
#      passed its check just before the file came ends too. What it could not end it names.
# Exits 0 only when nothing is left, no launch is on its way and the file is there, 1 otherwise, 2 for a call it refuses.
# An agent is what the fleet has a record of, compared with what runs now: a pane whose start command is
# fleet/launch.sh's and whose processes have that agent's variables, a fleet delegate's lane by the process on
# record, a pane on record that still runs its recorded session, a job's runner or scope, and what the CI watch
# triages with. Every other pane stays, such as a Claude window of your own; so does the tmux server. A pane that
# names an agent and whose environment does not read stays too, and the stop says so and exits 1. An agent that
# launch.sh started in this fleet's tmux server ends even when that server is gone, and one of another fleet, such as
# a test's, stays; a session on record that goes on in any other process stays, named, exit 1.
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

# The fleet of an agent is the one whose tmux server it was started in: tmux puts the path of its socket in TMUX, and
# it stays there when the server is gone.
SOCK_F=$(readlink -m -- "${TMUX_TMPDIR:-/tmp}/tmux-$UID/$FLEET_SOCK")
# The pid of this fleet's tmux server as ENV has it, a process's environment with a newline at each end; fails when
# ENV is of another server, or of none.
server_in() { # ENV
  local re=$'\nTMUX=([^\n]+),([0-9]+),[0-9]+\n' sock pid
  [[ $1 =~ $re ]] || return 1
  sock=${BASH_REMATCH[1]} pid=${BASH_REMATCH[2]}
  [[ $(readlink -m -- "$sock") == "$SOCK_F" ]] && printf '%s' "$pid"
}

# --- who calls ---

# ABOVE: the pid of each process above this one, nearest first.
ABOVE=()
look_above() {
  local p=$PPID line
  local -a f
  ABOVE=()
  while [[ $p =~ ^[0-9]+$ ]] && (( p > 1 )); do
    ABOVE+=("$p")
    { IFS= read -r line <"/proc/$p/stat"; } 2>/dev/null || return 0
    read -ra f <<<"${line##*) }"
    p=${f[1]-}
  done
}
# The agents this process runs under: the pid of each Claude Code, agy or Copilot above it, nearest first.
agents_above() {
  local p
  local -a argv
  for p in "${ABOVE[@]}"; do
    argv=()
    { mapfile -d '' -t argv <"/proc/$p/cmdline"; } 2>/dev/null
    case "${argv[0]-}" in
      claude | */claude | agy | */agy | copilot | */copilot) echo "$p" ;;
      node | */node | bun | */bun) case "${argv[1]-}" in *claude* | *copilot* | *agy*) echo "$p" ;; esac ;;
    esac
  done
}
# Whether an agent's names in this environment are its own. A tmux server that an agent's shell started hands
# them to every window, a person's too: what the server above this process has itself says nothing. tmux is not
# asked: nothing may hold up the stop file.
agent_names() {
  local v server env=""
  server=$(server_in $'\n'"TMUX=${TMUX:-}"$'\n')
  [[ -n $server && " ${ABOVE[*]} " == *" $server "* ]] && env=$'\n'$(proc_env "$server" /proc)$'\n'
  for v in CLAUDECODE KLEPSYDRA_AGENT KLEPSYDRA_HEADLESS; do
    [[ -z ${!v:-} || $env == *$'\n'"$v=${!v}"$'\n'* ]] || return 0
  done
  return 1
}
# Sets CALLER: terminal, orchestrator or agent. The name is in the agent's own process, as launch.sh started it.
CALLER=agent
caller() {
  local env pane
  local -a above
  look_above
  mapfile -t above < <(agents_above)
  if (( ${#above[@]} == 0 )); then
    # An agent's command that left its session behind still has its names, or its scope.
    ! agent_names || return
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

# As the library's, with a limit. A server that hangs keeps its client's output open, so a caller that reads it
# would wait on: the reader here has a limit of its own.
t() {
  (unset TMUX TRACEPARENT FLEET_RUN_ID CLAUDECODE KLEPSYDRA_AGENT KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS KLEPSYDRA_HEADLESS KERYX_VOICE
    exec timeout -k 1 "$ASK_S" tmux -L "$FLEET_SOCK" "$@") | timeout "$((ASK_S + 2))" cat
  return "${PIPESTATUS[0]}"
}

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
# UNITS: the fleet's scopes that hold a process, asked for once a look, however many records there are.
# UNITS_SAID: empty before the question, then 1, or 0 when systemd gave no answer.
UNITS="" UNITS_SAID=""
units_now() {
  UNITS=$(timeout 15 "$SC" --user list-units --type=scope --plain --no-legend --full \
    --state=active,activating,deactivating,reloading 'fleet-*' 2>/dev/null) && UNITS_SAID=1 || UNITS_SAID=0
}
scope_runs() { # UNIT OVER: UNIT as a job's record names it; OVER is 1 for a job that wrote its end
  [[ $1 =~ ^fleet-(headless|delegate)-[A-Za-z0-9._-]+-[0-9]+$ ]] || return 1
  [[ -n $UNITS_SAID ]] || units_now
  # A finished job alone is no reason to doubt the stop when systemd is silent.
  (( UNITS_SAID )) || { [[ $2 == 1 || $TROUBLE == *"systemd did not say"* ]] || trouble "systemd did not say whether $1.scope still runs"; return 1; }
  [[ $'\n'$UNITS$'\n' == *$'\n'"$1.scope "* ]]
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
  ITEMS=() OTHERS=() TROUBLE="" UNITS="" UNITS_SAID=""
  command -v jq >/dev/null || trouble "jq is missing, so the jobs' records cannot be read"
  look_panes
  look_headless
  look_delegates
  look_triages
  look_loose
  look_ended
}
AGENT_RE='(^|[ "])KLEPSYDRA_AGENT=([^ ]+) KLEPSYDRA_SESSION=([0-9a-f-]{36}) '
LANE_RE='^_eng-[a-z]+-([0-9]{4}-[0-9]{6}-[0-9a-f]{4})$'
# Whether the processes of a pane are the agent its start command names: 0 yes, 1 no, 2 not known (UNREAD is the
# process whose environment does not read). The command alone may be a window of a person's own that speaks of one.
UNREAD=""
runs_agent() { # PID SID
  local p env age
  local -a argv
  while :; do
    UNREAD=""
    tree "$1" || return 1
    for p in "${TREE[@]}"; do
      if env=$(proc_env "${p%%:*}" /proc); then
        env=$'\n'$env$'\n'
        [[ $env == *$'\nKLEPSYDRA_AGENT='* && $env == *$'\n'"KLEPSYDRA_SESSION=$2"$'\n'* ]] && return 0
      elif alive "$p"; then UNREAD=${p%%:*}; fi
      # On its way through launch.sh's command: the variable is a word of its own, for env to set.
      argv=()
      { mapfile -d '' -t argv <"/proc/${p%%:*}/cmdline"; } 2>/dev/null
      [[ $'\n'$(printf '%s\n' "${argv[@]}") == *$'\n'"KLEPSYDRA_SESSION=$2"$'\n'* ]] &&
        { [[ ${argv[0]##*/} == env ]] || printf '%s\n' "${argv[@]}" | grep -qxF fleet-oom; } && return 0
    done
    [[ -z $UNREAD ]] || return 2
    # A launch's shell looks like a person's until it has read its line, a moment after the window opens.
    age=$(ps -o etimes= -p "$1" 2>/dev/null) || return 1
    (( age < 5 )) || return 1
    sleep 0.2
  done
}
look_panes() {
  local out rc id pid dead win cmd orch="" name sid lane unread
  # The start command last, its control characters as _: it may hold any text.
  out=$(t list-panes -a \
    -F $'#{pane_id}\t#{pane_pid}\t#{pane_dead}\t_#{s/[^ -~]/_/:window_name}\t#{s/[^ -~]/_/:pane_start_command}' 2>&1)
  rc=$?
  if (( rc )); then
    case $out in
      *"no server running"* | *"No such file or directory"* | *"Connection refused"*) return 0 ;;
    esac
    trouble "the fleet's tmux server did not list its panes (${out:-no answer in $ASK_S s})"
    return 1
  fi
  orch=$(orchestrator)
  [[ -n $orch ]] && orch_runs || orch=""
  while IFS=$'\t' read -r id pid dead win cmd; do
    [[ $id =~ ^%[0-9]+$ && $pid =~ ^[1-9][0-9]*$ && $dead == 0 ]] || continue
    name="" unread=""
    if [[ $id == "$orch" ]]; then name=$FLEET_ORCH_NAME
    elif [[ $win =~ $LANE_RE && $cmd == *"/delegate.sh __engine "* && -f $FLEET_STATE/delegate/${BASH_REMATCH[1]}/meta.json ]]; then
      lane=${BASH_REMATCH[1]}
      # The process on record, once there is one: a window's name and command may be anyone's.
      if [[ $(jq -r '.pid // empty' "$FLEET_STATE/delegate/$lane/meta.json" 2>/dev/null) =~ ^("$pid")?$ ]]; then
        item delegate "$lane" "$id" "$pid" -
        continue
      fi
    elif [[ $cmd =~ $AGENT_RE ]]; then
      name=${BASH_REMATCH[2]}
      runs_agent "$pid" "${BASH_REMATCH[3]}"
      case $? in
        1) name="" ;;
        2) unread="$id was left: its start command names agent $name, but the environment of process $UNREAD in it does not read, so it may be a window of your own" name="" ;;
      esac
    fi
    if [[ -z $name ]]; then
      while IFS=$'\t' read -r _ name _ sid _; do
        in_pane "$id" "$pid" "$sid" && break
      done < <(awk -F'\t' -v p="$id" '$1 == p' "$REGISTRY" "$FLEET_FINISHED" 2>/dev/null) || name=""
    fi
    if [[ -z $name && -n $unread ]]; then trouble "$unread"
    elif [[ -z $name ]]; then OTHERS+=("$id ($(t display-message -p -t "$id" '#{pane_current_command}' 2>/dev/null))")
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
# The records FILE of the jobs in FOLDER, each through JQ, where `file` is its name; "?" and the file for one that
# does not read, "!" when none of them can be read. One jq reads them all: hundreds are kept.
records() { # FOLDER FILE JQ
  local f text
  for f in "$FLEET_STATE/$1"/*/"$2"; do
    [[ -f $f ]] || continue
    text=""
    { IFS= read -r -d '' text <"$f"; } 2>/dev/null
    printf '%s\t%s\n' "$f" "${text//[$'\n\r']/ }"
  done 2>/dev/null | jq -rR 'index("\t") as $i | .[:$i] as $f | def file: $f; .[$i + 1:] |
    try (if test("[^ ]") then fromjson else error("empty") end | '"$3"' | map(tostring | gsub("[\\t\\n]"; " ")) | join("\t"))
    catch "?\t\($f)"' 2>/dev/null || printf '!\n'
}
look_headless() {
  local f name unit began pid runs
  while IFS=$'\t' read -r f name unit began; do
    [[ $f != '!' ]] || { trouble "the headless jobs' records cannot be read"; break; }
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
    if scope_runs "$unit" 0; then runs=1; else unit=-; fi
    [[ -z $runs ]] || item headless "$name" - "$pid" "$unit"
  done < <(records headless job.json 'select(.state == "running") | [file, .name, (.unit // "-"), (.started_epoch // 0)]')
}
look_delegates() {
  local f id pid start unit over
  while IFS=$'\t' read -r f pid start unit over; do
    [[ $f != '!' ]] || { trouble "the delegates' records cannot be read"; break; }
    if [[ $f == '?' ]]; then
      # A job's time limit is under 28 hours: an older one is over.
      [[ -z $(find "$pid" -mmin -1680 2>/dev/null) ]] || trouble "a delegate's record does not read, so it may still run: $pid (move it away once it is over)"
      continue
    fi
    id=${f%/meta.json} id=${id##*/}
    [[ $pid =~ ^[1-9][0-9]*$ ]] && alive "$pid:$start" || pid=-
    scope_runs "$unit" "$over" || unit=-
    [[ $pid == - && $unit == - ]] || item delegate "$id" - "$pid" "$unit"
  done < <(records delegate meta.json 'select(.runner) | [file, .runner, (.runner_start // "-"), (.unit // "-" | if . == "" then "-" else . end),
    (if (.status // "running") == "running" then 0 else 1 end)]')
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

# Whether PID is an agent of this fleet, in its own process as launch.sh started it: 0 yes, 1 no, 2 not known, since
# its environment does not read. The session id that launch.sh chose is in the environment and on the command line,
# through every /clear; what runs from an agent's shell has the first alone (docs/faces.md). A test in a sandbox may
# have a socket of the same path: its processes see other files. Sets LAUNCHED, the agent's name.
LAUNCHED=""
launched() { # PID
  local env argv sid re
  env=$(proc_env "$1" /proc) || return 2
  env=$'\n'$env$'\n'
  server_in "$env" >/dev/null && [[ /proc/$1/ns/mnt -ef /proc/self/ns/mnt ]] || return 1
  re=$'\nKLEPSYDRA_SESSION=([0-9a-f-]{36})\n'
  [[ $env =~ $re ]] && sid=${BASH_REMATCH[1]} || return 1
  re=$'\nKLEPSYDRA_AGENT=([^\n]+)\n'
  [[ $env =~ $re ]] && LAUNCHED=${BASH_REMATCH[1]} || return 1
  argv=$'\n'$(tr '\0' '\n' 2>/dev/null <"/proc/$1/cmdline")$'\n'
  [[ $argv == *$'\n--session-id\n'"$sid"$'\n'* ]]
}
# The agents in none of what was found, whatever the records say: their tmux server is gone, or does not answer, and
# they stayed. Then the sessions on record that go on somewhere else, in a process that is no agent's: a person may
# have taken one up in a window of their own, so it stays and is a doubt.
look_loose() {
  local name sid pid p it kind orch at seen_pids=" "
  for it in "${ITEMS[@]}"; do
    IFS=$SEP read -r _ _ _ p _ <<<"$it"
    [[ $p != - ]] && tree "$p" && seen_pids+="${TREE[*]%%:*} "
  done
  orch=$(session_pid "$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)")
  while read -r pid; do
    [[ $seen_pids != *" $pid "* ]] || continue
    at=$(FLEET_PROC=/proc proc_start "$pid") || continue
    launched "$pid"
    case $? in
      1) continue ;;
      2) # Another user's process is no agent of this fleet.
        alive "$pid:$at" && grep -q "^Uid:[[:space:]]${UID}[[:space:]]" "/proc/$pid/status" 2>/dev/null &&
          trouble "process $pid was left: it was started as an agent is, with --session-id, but its environment does not read, so it may be a Claude window of your own"
        seen_pids+="$pid "
        continue ;;
    esac
    tree "$pid" && seen_pids+="${TREE[*]%%:*} "
    kind=worker
    [[ $LAUNCHED != "$FLEET_ORCH_NAME" && $pid != "$orch" ]] || kind=orchestrator
    item "$kind" "$LAUNCHED" - "$pid" -
  done < <(grep -lzxF -e --session-id /proc/[0-9]*/cmdline 2>/dev/null | cut -d/ -f3)
  while IFS=$'\t' read -r name sid; do
    pid=$(session_pid "$sid") && [[ $seen_pids != *" $pid "* ]] || continue
    { IFS= read -r -d '' p <"/proc/$pid/cmdline"; } 2>/dev/null || continue # ended, and its parent has not taken note
    seen_pids+="$pid "
    trouble "the session of $name runs on outside its pane (pid $pid) and was left: its process is not one that the fleet launched, so it may be in a window of your own"
  done < <({
    printf '%s\t%s\n' "$FLEET_ORCH_NAME" "$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)"
    awk -F'\t' '$4 != "" { print $2 "\t" $4 }' "$REGISTRY" 2>/dev/null
  })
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
# Takes the scope that holds the fleet's tmux server out of `units`: every window would end with it, a person's too.
SPARED=""
spare_server() {
  local srv u
  local -a kept=()
  srv=$(t display-message -p '#{pid}' 2>/dev/null) && srv=$(FLEET_PROC=/proc proc_cgroup "$srv") || return 0
  for u in "${units[@]}"; do
    if [[ $u == "${srv##*/}" ]]; then SPARED="$u was not stopped as a whole, since the fleet's tmux server and every window run in it"
    else kept+=("$u"); fi
  done
  units=("${kept[@]}")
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
  (( ${#units[@]} == 0 )) || spare_server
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

stop_there() { [[ -e $STOP_F || -L $STOP_F ]]; }
# The stop file. Being there is enough, so it is made first and filled after; one that says something keeps it.
write_stop_file() { # BY WHY
  local tmp
  [[ -e $STOP_F || -L $STOP_F ]] || (umask 077; set -C; : >"$STOP_F") 2>/dev/null
  if [[ -f $STOP_F && ! -s $STOP_F ]] && tmp=$(mktemp "$STOP_F.XXXXXX" 2>/dev/null); then
    { printf '%s\t%s\t%s\n' "$EPOCHSECONDS" "$1" "$2" >"$tmp" && mv -f -- "$tmp" "$STOP_F"; } 2>/dev/null || rm -f -- "${tmp:?}"
  fi
  stop_there
}
# Fails when the file had gone and was written anew: what started meanwhile is still to be looked for.
keep_stop_file() { # BY WHY
  ! stop_there || return 0
  write_stop_file "$1" "$2" || return 0 # said at the end
  flog WARN "the stop file was not there while the fleet was being stopped; written again" event=fleet.stop.file_rewritten file="$STOP_F" 2>/dev/null
  return 1
}
# The lock of a stop, or why not (HELD). fleet start holds it too, for a moment, and .start.lock before and
# after: once that is free, it is this stop's turn. Another stop keeps it until it has ended the agents.
HELD=""
stop_lock() { # FD
  local begin
  for _ in 1 2 3; do
    flock -n "$1" && return 0
    HELD="another fleet stop --all is running and ends the agents"
    { exec {begin}>>"$FLEET_STATE/.start.lock"; } 2>/dev/null || return 1
    flock -w 10 "$begin" || HELD="a fleet start has not ended for 10 s, so no agent was ended"
    exec {begin}>&-
  done
  return 1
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

# A launch opens its window under this lock and asks for the stop file there: after one turn none can still open one.
launches_done() {
  local launches rc
  { exec {launches}>>"$FLEET_STATE/.launch.lock"; } 2>/dev/null || return 0
  flock -w "$WAIT_S" "$launches"
  rc=$?
  exec {launches}>&-
  return "$rc"
}

stop_all() { # BY WHY
  local by=$1 why=$2 wrote=1 clean=0 launched=0 lock="" pass it left=""
  local -a others
  trap '' HUP PIPE # a terminal that closes does not leave it half done
  say "stopping the fleet: $why"
  if ! write_stop_file "$by" "$why"; then
    wrote=0
    err "the stop file could not be written in $FLEET_STATE, so nothing keeps the agents stopped; they are ended all the same"
  fi
  { exec {lock}>>"$FLEET_STATE/.stop.lock"; } 2>/dev/null || lock=""
  if [[ -n $lock ]] && ! stop_lock "$lock"; then
    err "$HELD; the stop file is $(stop_there && echo there || echo "not there, so agents may start")"
    exit 1
  fi
  keep_stop_file "$by" "$why" # a fleet start that had the lock took it away
  flog WARN "fleet stop: every agent is being ended" event=fleet.stop.began by="$by" why="$why" written="$wrote" 2>/dev/null
  for (( pass = 1; pass <= PASSES; pass++ )); do
    (( launched )) || { launches_done && launched=1; }
    look
    if nothing_left; then
      (( launched )) || continue
      sleep "$SETTLE_S" # a start on its way shows itself
      look
      if nothing_left; then
        keep_stop_file "$by" "$why" && { clean=1; break; }
        launched=0 # a launch that asked while the file was gone may be on its way: another turn at its lock
      fi
    fi
    others=()
    for it in "${ITEMS[@]}"; do [[ $it == orchestrator"$SEP"* ]] || others+=("$it"); done
    # He goes once the others have, or once they had their tries.
    if (( ${#others[@]} && pass <= PASSES / 2 )); then end_all "${others[@]}"
    elif (( ${#ITEMS[@]} )); then end_all "${ITEMS[@]}"
    else sleep 1; fi
  done
  if (( ! clean )); then # the last pass ended some, or wrote the file again
    (( launched )) || { launches_done && launched=1; }
    look
  fi
  (( launched )) || trouble "a launch still holds its lock, so its agent may still come"
  (( ${#OTHERS[@]} == 0 )) || say "left as they are, not started by the fleet: ${OTHERS[*]}"
  if ! nothing_left; then
    for it in "${ITEMS[@]}"; do left+="${left:+, }$(told_of "$it")"; done
    left+="${TROUBLE:+${left:+; }$TROUBLE}${SPARED:+; $SPARED}"
    flog ERROR "fleet stop could not end everything" event=fleet.stop.incomplete left="$left" 2>/dev/null
    err "could not end: $left"
    say "NOT STOPPED: see what is named above, then run fleet stop --all again."
    return 1
  fi
  if ! stop_there; then
    flog ERROR "fleet stop ended the agents, but could not write its file" event=fleet.stop.not_written folder="$FLEET_STATE" 2>/dev/null
    say "NOT STOPPED for good: no agent runs now, but there is no stop file in $FLEET_STATE (it could not be written, or was taken away), so the fleet may start some again. Make room there and run fleet stop --all again, or end its services: systemctl --user stop fleet-resume-at-reset.service fleet-keepalive.timer fleet-tmux-watch.timer fleet-schedule.timer fleet-ci-watch.service"
    return 1
  fi
  flog WARN "the fleet is stopped" event=fleet.stop.done by="$by" why="$why" 2>/dev/null
  say "the fleet is stopped: no agent runs, and none starts until fleet start in a terminal."
}
nothing_left() { (( ${#ITEMS[@]} == 0 )) && [[ -z $TROUBLE ]]; }

start() {
  local lock begin tmp was=""
  [[ $CALLER == terminal && -t 0 ]] || { err "fleet start is for a person: run it in a terminal, outside an agent's session"; exit 2; }
  if ! fleet_stopped; then say "the fleet is not stopped"; return 0; fi
  if { exec {begin}>>"$FLEET_STATE/.start.lock"; } 2>/dev/null && ! flock -w 5 "$begin"; then
    err "another fleet start is running"
    exit 1
  fi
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
ASK_S=$(num_env FLEET_STOP_ASK_S 15 1 60) || exit 2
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
