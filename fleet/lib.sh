#!/usr/bin/env bash
# Shared by the fleet scripts: where things live, the log, and how a Claude
# Code pane's screen is read and typed into. Sourced, never run.

FLEET_STATE=${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}
FLEET_SOCK=${FLEET_SOCK:-klepsydra}
FLEET_SESSION=${FLEET_SESSION:-fleet}
# FLEET_WINDOWS_HOME stands in for /mnt/c/Users/ajbar: the tests set it, the fleet never does (#1118).
KLEPSYDRA_DIR=${KLEPSYDRA_DIR:-${FLEET_WINDOWS_HOME:-/mnt/c/Users/ajbar}/AppData/Local/dev.ajsoftworks.klepsydra}
FLEET_LOG=${FLEET_LOG:-$FLEET_STATE/log/fleet.log}
FLEET_LOG_MAX=${FLEET_LOG_MAX:-1048576} # bytes before the log is renamed and a new one starts
FLEET_LOG_KEEP=4                        # renamed logs kept
FLEET_TARGET=${FLEET_TARGET:-fleet::$(basename "${0%.sh}")}
FLEET_LIB_DIR=$PWD # this file's folder, from / on: a script may change folder before it logs
[[ ${BASH_SOURCE[0]} != */* ]] || FLEET_LIB_DIR=${BASH_SOURCE[0]%/*}
[[ $FLEET_LIB_DIR == /* ]] || FLEET_LIB_DIR=$PWD/$FLEET_LIB_DIR
FLEET_VERSION="" FLOG_JQ="" # read at the first line, kept for the next: a service outlives a pull

# The W3C trace context in TRACEPARENT (OpenTelemetry's environment carrier):
# a unit of work (a worker, a headless job, a delegate) gets one trace id, its
# processes inherit it, and each process logs a span id of its own under its
# parent's, so `fleet trace` follows a unit through every script it starts.
# research(2026-12): env carrier, https://opentelemetry.io/docs/specs/otel/context/env-carriers/
# (TRACEPARENT/TRACESTATE, POSIX names; release candidate per
# https://opentelemetry.io/blog/2026/environment-variable-context-propagation/);
# value format, https://www.w3.org/TR/trace-context/ (all-zero ids are invalid).
# $SRANDOM, not od: the hot paths have fork budgets.
fleet_hex() { # N32: N random 32-bit words as hex
  local i out=""
  for ((i = 0; i < $1; i++)); do printf -v out '%s%08x' "$out" "$SRANDOM"; done
  printf '%s' "$out"
}
# A new trace for a unit of work, as a TRACEPARENT value.
fleet_new_traceparent() { printf '00-%s-%s-01' "$(fleet_hex 4)" "$(fleet_hex 2)"; }
if [[ ${TRACEPARENT:-} =~ ^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$ \
  && ${BASH_REMATCH[1]} != 00000000000000000000000000000000 && ${BASH_REMATCH[2]} != 0000000000000000 ]]; then
  FLEET_TRACE_ID=${BASH_REMATCH[1]} FLEET_PARENT_SPAN=${BASH_REMATCH[2]}
else
  printf -v FLEET_TRACE_ID '%08x%08x%08x%08x' "$SRANDOM" "$SRANDOM" "$SRANDOM" "$SRANDOM"
  FLEET_PARENT_SPAN=""
fi
printf -v FLEET_SPAN_ID '%08x%08x' "$SRANDOM" "$SRANDOM"
TRACEPARENT=00-$FLEET_TRACE_ID-$FLEET_SPAN_ID-01
export TRACEPARENT
# fleet_start_unit [TRACE_ID]: this process begins a unit of work of its own (a new trace),
# or with an id rejoins that unit (a follow-up to a delegate); its lines name the trace
# that called it as parent_trace.
fleet_start_unit() {
  local id=${1:-}
  [[ $id =~ ^[0-9a-f]{32}$ && $id != 00000000000000000000000000000000 ]] ||
    printf -v id '%08x%08x%08x%08x' "$SRANDOM" "$SRANDOM" "$SRANDOM" "$SRANDOM"
  [[ $id == "$FLEET_TRACE_ID" ]] && return 0
  FLEET_CALLER_TRACE=$FLEET_TRACE_ID FLEET_TRACE_ID=$id FLEET_PARENT_SPAN=""
  TRACEPARENT=00-$FLEET_TRACE_ID-$FLEET_SPAN_ID-01 FLEET_RUN_ID=${FLEET_SPAN_ID:0:12}
  export TRACEPARENT FLEET_RUN_ID
}
# A fleet-wide id for the lines of one run (a launch, one resume pass): a fleet script
# hands its run id to the fleet scripts it starts; anything else (a worker's shell, a
# timer, a stale tmux server's copy) starts a run of its own, named by its span.
if [[ -z $FLEET_PARENT_SPAN || ! ${FLEET_RUN_ID:-} =~ ^[0-9a-f]{12}$ ]]; then FLEET_RUN_ID=${FLEET_SPAN_ID:0:12}; fi
export FLEET_RUN_ID

# prefs.json's KEY as compact JSON (null when absent), read as the app reads
# the file: one JSON object and nothing after it, a UTF-8 BOM before it skipped
# (PowerShell 5 writes one). Fails 1 when the file is missing, 2 when it does
# not read as one object.
prefs_get() { # KEY
  local f=$KLEPSYDRA_DIR/prefs.json
  [[ -f $f ]] || return 1
  jq -sc --arg k "$1" 'if length == 1 and (.[0] | type) == "object" then .[0][$k] else error("not one object") end' "$f" 2>/dev/null || return 2
}

# What every session reads from ~/.claude (both config folders' hooks point
# there): "repo path, installed name" per entry. install.sh copies them, and
# doctor checks the copies still match the checkout.
FLEET_HOOK_DIR=${FLEET_HOOK_DIR:-$HOME/.claude}
# The briefing repository (queue, needs-you, screenshots), resolved here only:
# FLEET_BRIEFING when set, else the WSL clone, else ~/fleet-briefing (Debian),
# else the WSL path. Exported, so the Python scripts and children read it.
# BRIEFING_WSL_DEFAULT is the path the committed brief tail names, so it stays
# fixed: briefing_paths looks for that text.
BRIEFING_WSL_DEFAULT=/mnt/c/Users/ajbar/fleet-briefing
if [[ -z ${FLEET_BRIEFING:-} ]]; then
  FLEET_BRIEFING=${FLEET_WSL_BRIEFING:-${FLEET_WINDOWS_HOME:+$FLEET_WINDOWS_HOME/fleet-briefing}}
  FLEET_BRIEFING=${FLEET_BRIEFING:-$BRIEFING_WSL_DEFAULT}
  [[ ! -d $FLEET_BRIEFING && -d $HOME/fleet-briefing ]] && FLEET_BRIEFING=$HOME/fleet-briefing
fi
export FLEET_BRIEFING
# STDIN with the tail's briefing path replaced by FLEET_BRIEFING, as literal text.
briefing_paths() {
  OLD=$BRIEFING_WSL_DEFAULT NEW=$FLEET_BRIEFING awk 'BEGIN { o = ENVIRON["OLD"]; n = ENVIRON["NEW"] }
    { s = $0; out = ""; while ((i = index(s, o)) > 0) { out = out substr(s, 1, i - 1) n; s = substr(s, i + length(o)) } print out s }'
}
# shellcheck disable=SC2034 # read by install.sh and doctor.sh
HOOK_COPIES=(
  "hooks/klepsydra-fleet.sh klepsydra-fleet.sh"
  "hooks/klepsydra-engine.sh klepsydra-engine.sh"
  "hooks/klepsydra-pr-gate.sh klepsydra-pr-gate.sh"
  "hooks/klepsydra-guards.sh klepsydra-guards.sh"
  "hooks/klepsydra-copilot-error.sh klepsydra-copilot-error.sh"
  "hooks/klepsydra-launch.sh klepsydra-launch.sh"
  "fleet/stopped.sh klepsydra-stopped.sh"
  "hooks/klepsydra-signin.sh klepsydra-signin.sh"
  "hooks/klepsydra-agy.json klepsydra-agy.json"
  "hooks/klepsydra-agy-locked.json klepsydra-agy-locked.json"
  "hooks/klepsydra-engine-rules.md klepsydra-engine-rules.md"
  "hooks/klepsydra-tmux.conf klepsydra-tmux.conf"
  "hooks/klepsydra-pane-died.sh klepsydra-pane-died.sh"
  "hooks/klepsydra-pane-opened.sh klepsydra-pane-opened.sh"
  "hooks/klepsydra-wrapup.sh klepsydra-wrapup.sh"
  "hooks/klepsydra-browser.sh klepsydra-browser.sh"
  "hooks/klepsydra-orchestrator.sh klepsydra-orchestrator.sh"
  "hooks/klepsydra-agent-card.sh klepsydra-agent-card.sh"
  "hooks/klepsydra-agent-card.md klepsydra-agent-card.md"
  "hooks/klepsydra-wrapup.md skills/klepsydra-wrapup/SKILL.md"
  "statusline/klepsydra-statusline.sh klepsydra-statusline.sh"
  "src/fleet/themes/kourai.json klepsydra-cast.json"
)

# The preamble a fresh session's brief starts with; WHY says why it replaces the last one.
fresh_preamble() { # WHY
  printf 'Fresh start: a previous agent with the brief below %s; you replace it. Before acting, rebuild state from disk and GitHub: IMPL.md in the repo and in each worktree, git log and git status per worktree, open PRs with their comments and reviews, and your repo'"'"'s lines under "Running now" in %s/queue.md. Where those are newer than the brief, they win; never redo merged work. No /code-review high (nor xhigh or max); low or medium is fine.' "$1" "$FLEET_BRIEFING"
}

# tmux on the fleet's socket. The client drops this process's trace and run id, and
# the names of the agent whose shell runs it (docs/faces.md): a command that starts
# the server would copy them into every later pane. The subshell's fork is the one
# the command made anyway (exec).
t() { (unset TRACEPARENT FLEET_RUN_ID CLAUDECODE KLEPSYDRA_AGENT KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS KLEPSYDRA_HEADLESS KERYX_VOICE; exec tmux -L "$FLEET_SOCK" "$@"); }

err() { printf 'error: %s\n' "$*" >&2; }

# Whether `fleet stop --all` stopped the fleet: fleet_stopped, from the one reader. Without it nobody can tell,
# and that means stopped.
STOPPED_SAID="" STOPPED_AT="an unknown time" STOPPED_BY=unknown
fleet_stopped() { STOPPED_SAID="whether the fleet is stopped cannot be read ($FLEET_LIB_DIR/stopped.sh is missing), so nothing starts."; }
# shellcheck source=fleet/stopped.sh
[[ ! -r $FLEET_LIB_DIR/stopped.sh ]] || . "$FLEET_LIB_DIR/stopped.sh"
# For a command that starts or wakes an agent: succeeds while the fleet is stopped, having said so and logged it.
stop_refuses() { # WHAT
  fleet_stopped || return 1
  err "$1: $STOPPED_SAID"
  flog WARN "not started: the fleet is stopped" event=fleet.stop.refused what="$1" since="$STOPPED_AT" by="$STOPPED_BY" 2>/dev/null
}

# VAR's whole number, or DEFAULT when VAR is unset or empty, from MIN to MAX:
# decimal digits only (0900 is 900, never octal). Any other value is refused,
# saying so on stderr and in the fleet log, and fails, so the caller stops
# instead of running on a number nobody meant (QUIET_S=5m must not run as 5 s).
num_env() { # VAR DEFAULT MIN MAX
  local v=${!1:-$2}
  if [[ $v =~ ^[0-9]{1,15}$ ]] && (( 10#$v >= $3 && 10#$v <= $4 )); then
    printf '%s' "$((10#$v))"
    return 0
  fi
  err "$1=$v refused: it takes a whole number from $3 to $4 (unset, it is $2)"
  flog ERROR "a numeric setting refused" event=fleet.settings.number_refused var="$1" value="$v" min="$3" max="$4" default="$2"
  return 1
}

# Refuse an unknown flag with exit 2, naming it (and optional usage).
fleet_unknown_opt() { # FLAG [USAGE]
  err "unknown option: $1"
  [[ -n ${2:-} ]] && err "$2"
  exit 2
}

# Guard positional arguments before any side effect: -h/--help prints USAGE and
# exits 0; any other leading-dash argument (except lone "-" when ALLOW_DASH=1)
# is refused with exit 2.
fleet_guard_positional() { # USAGE ALLOW_DASH [ARG...]
  local usage=$1 allow_dash=$2 a
  shift 2
  for a in "$@"; do
    case $a in -h | --help) printf '%s\n' "$usage"; exit 0 ;; esac
  done
  for a in "$@"; do
    [[ $allow_dash == 1 && $a == - ]] && continue
    [[ $a == -* ]] && fleet_unknown_opt "$a" "$usage"
  done
}

# tilde TEXT: TEXT with the home folder read as ~, as doctor prints it and as
# the phone's report shows it.
tilde() { local s=${1//"$HOME/"/\~/}; [[ $s == "$HOME" ]] && s="~"; printf '%s' "$s"; }
# The checkout's version and commit, as the app's lines give theirs (0.1.0+0123456789ab), in
# FLEET_VERSION. Read once a process, by the shell alone: a log line starts no git.
fleet_version() {
  local root=$FLEET_LIB_DIR/.. git common line head="" ref packed=""
  FLEET_VERSION=0
  while IFS= read -r line; do
    [[ $line == version\ =\ \"*\" ]] && { line=${line#*\"} FLEET_VERSION=${line%\"*}; break; }
  done 2>/dev/null <"$root/src-tauri/Cargo.toml"
  git=$root/.git
  if [[ -f $git ]] && IFS= read -r line <"$git" && [[ $line == "gitdir: "* ]]; then # a worktree
    git=${line#gitdir: }
    [[ $git == /* ]] || git=$root/$git
  fi
  common=$git
  if IFS= read -r line; then common=$line; [[ $common == /* ]] || common=$git/$common; fi 2>/dev/null <"$git/commondir"
  IFS= read -r head 2>/dev/null <"$git/HEAD"
  if [[ $head == "ref: "* ]]; then
    ref=${head#ref: } head=""
    if ! IFS= read -r head 2>/dev/null <"$common/$ref"; then
      IFS= read -r -d '' packed 2>/dev/null <"$common/packed-refs"
      [[ $packed == *" $ref"$'\n'* ]] && head=${packed%%" $ref"$'\n'*} head=${head##*$'\n'}
    fi
  fi
  [[ $head =~ ^[0-9a-f]{40,64}$ ]] && FLEET_VERSION+=+${head:0:12}
  return 0
}
# flog LEVEL MESSAGE [KEY=VALUE...]: one line in the fleet log, in the log schema our repos
# share (flog.jq writes it, with values under secret-looking names masked), and the same as
# plain text on stderr. KEY:=VALUE gives a number or a true/false as one, not as text. Each line
# carries this process's trace and span ids and, run from a Claude Code session, that session's
# id as caller_session (the session a line is about stays session_id). A long text reaches jq
# in a file: Linux takes no argument over 128 KiB, and 30,000 characters are at most 120,000 bytes.
# It never fails; FLOG_LINE holds the line once the log has it, and is empty when the log does not.
FLOG_LINE=""
flog() {
  local level=$1 message=$2 kv now=$EPOCHREALTIME ts out chars=${#2}
  shift 2
  FLOG_LINE=""
  local -a own=() keys
  for kv in "$@"; do own+=("${kv%%=*}" "${kv#*=}") chars=$((chars + ${#kv})); done
  [[ -n $FLEET_VERSION ]] || fleet_version || :
  [[ -n $FLOG_JQ ]] || IFS= read -r -d '' FLOG_JQ 2>/dev/null <"$FLEET_LIB_DIR/flog.jq" || :
  TZ=UTC0 printf -v ts '%(%Y-%m-%dT%H:%M:%S)T.%sZ' "${now%[.,]*}" "${now: -6:3}"
  keys=(--arg ts "$ts" --arg level "$level" --arg target "$FLEET_TARGET" --arg service fleet
    --arg version "$FLEET_VERSION" --arg run_id "$FLEET_RUN_ID" --arg trace_id "$FLEET_TRACE_ID"
    --arg span_id "$FLEET_SPAN_ID" --arg parent_span_id "$FLEET_PARENT_SPAN"
    --arg caller_session "${CLAUDE_CODE_SESSION_ID:-}" --arg parent_trace "${FLEET_CALLER_TRACE:-}")
  # exec: the process of the substitution becomes jq, so a line starts one less.
  if [[ -z $FLOG_JQ ]] || ! out=$(
    if (( chars > 30000 )); then
      exec jq -rnc "$FLOG_JQ" "${keys[@]}" --rawfile long <(printf '%s..\0' "$message" "${own[@]}" 2>/dev/null)
    else
      exec jq -rnc "$FLOG_JQ" "${keys[@]}" --args -- "$message" "${own[@]}"
    fi
  ); then
    # Not the message itself: only jq masks what is secret in it.
    printf '%s a line of %s is missing from the fleet log: jq could not write its %s characters\n' \
      "$level" "$FLEET_TARGET" "$chars" >&2 || :
    return 0
  fi
  [[ -d ${FLEET_LOG%/*} ]] || mkdir -p -- "${FLEET_LOG%/*}" 2>/dev/null || :
  # A subshell, so a trap that logs too cannot wait for the lock its own shell holds.
  if (
    flock 9
    exec 8>>"$FLEET_LOG" || exit 1 # bash has said why; fd 8 may still be the caller's
    local lost=0 size=0 old
    printf '%s\n' "${out%%$'\n'*}" >&8 || lost=1
    IFS=$'\t' read -r _ size </proc/self/fdinfo/8 # where that write ended, so the log's size
    if (( size > FLEET_LOG_MAX )); then
      mv -- "$FLEET_LOG" "${FLEET_LOG%.log}_$(date -u +%Y%m%dT%H%M%S.%NZ).log"
      : >>"$FLEET_LOG"
      while IFS= read -r old; do rm -f -- "${old:?}"; done < <(find "${FLEET_LOG%/*}" -maxdepth 1 -name "$(basename "${FLEET_LOG%.log}")_*.log" -printf '%T@ %p\n' | sort -rn | tail -n +$((FLEET_LOG_KEEP + 1)) | cut -d' ' -f2-)
    fi
    exit "$lost"
  ) 9>>"${FLEET_LOG%/*}/.lock"; then FLOG_LINE=${out%%$'\n'*}; fi # else bash has said why
  # After the log, which keeps the line when a closed pipe ends the script here.
  printf '%(%F %T)T %s\n' "${now%[.,]*}" "${out#*$'\n'}" >&2 || :
}

# For what is tried or read again and again (a send, a check that keeps failing), so that it is
# logged when it changes and not each time. flog_change logs the first time KEY is met, and again
# when WHY is another one or the last time is FLOG_SAME_S ago; between, it only counts, in a file
# that outlives this process. What goes on is said again each FLOG_AGAIN_S, with the count so far,
# as the log keeps its first line for some days only. flog_change_end closes KEY: one line with the count, if more than
# one was met. Given a line of its own (LEVEL MESSAGE event=...), it logs that one instead, count
# or not. An open KEY nobody met for FLOG_SAME_S is closed by flog_change_sweep (fleet doctor's
# timer). WHY is compared as it stands: leave out what changes by itself, such as an age, and put in
# who it is about when KEY's name for it can be used again (pane_who). When the file cannot be kept
# or the clock stepped back, a line is logged too often, never lost: only what the log has got is
# counted, and a count goes after its closing line is written. One process at a time changes a count;
# one that waits 5 s for its turn, or has no flock, goes on without. The file holds the line as the log
# does, its secrets masked, less its text: the words of a message are in the log, and in no other file.
FLOG_SAME_S=3600
FLOG_AGAIN_S=86400
# What flog.jq may mask in a text (token_start, json_like): such a WHY is kept as its hash.
FLOG_MASKED_RE='sk-ant-|gh[pousr]_|github_pat_|x(ox[a-z]|app|wfp)[.-]|A[KS]IA|[{[]'
FLOG_TEXT_RE=',"text":"([^"\\]|\\.)*"'
flog_met_file() { # KEY: sets MET_F
  local name=${1//[^A-Za-z0-9._-]/_}
  MET_F=$FLEET_STATE/repeats/${name:0:200}
}
flog_met() { # KEY: sets MET_F, its file, and MET (WHY TIMES FIRST LAST LINE); fails when none is open
  flog_met_file "$1"
  MET=()
  [[ -f $MET_F ]] || return 1
  mapfile -d '' -t MET 2>/dev/null <"$MET_F"
  (( ${#MET[@]} == 5 )) && [[ ${MET[4]} == '{'*'}' && ${MET[1]} =~ ^[1-9][0-9]{0,8}$ && ${MET[2]} =~ ^[1-9][0-9]{0,11}$ && ${MET[3]} =~ ^[1-9][0-9]{0,11}$ ]]
}
flog_met_drop() { # MET_F goes, or is emptied where nothing can be removed: either way it is not open
  { rm -f -- "${MET_F:?}" || : >"$MET_F"; } 2>/dev/null || :
}
flog_met_alone() { # COMMAND...: runs it while no other process changes a count
  local fd MET_ALONE=1
  if { exec {fd}>>"$FLEET_STATE/.repeats.lock"; } 2>/dev/null; then
    flock -w 5 "$fd" 2>/dev/null || :
    "$@"
    exec {fd}>&-
  else
    "$@"
  fi
}
flog_change() { # KEY WHY LEVEL MESSAGE event=NAME [KEY=VALUE...]
  [[ -n ${MET_ALONE:-} ]] || { flog_met_alone flog_change "$@"; return; }
  local key=$1 why=$2 now=${FLEET_NOW:-$EPOCHSECONDS} line met_first MET_F
  local -a MET
  shift 2
  [[ ! $why =~ $FLOG_MASKED_RE ]] || why=$(sha256sum <<<"$why") || why="no hash $EPOCHREALTIME" # then each try is logged
  if flog_met "$key"; then
    if [[ ${MET[0]} == "$why" ]] && (( now >= MET[3] && now - MET[3] < FLOG_SAME_S )); then
      MET[1]=$((MET[1] + 1)) line=""
      if (( (now - MET[2]) / FLOG_AGAIN_S > (MET[3] - MET[2]) / FLOG_AGAIN_S )); then
        TZ=UTC0 printf -v met_first '%(%Y-%m-%dT%H:%M:%SZ)T' "${MET[2]}"
        flog "$@" times:="${MET[1]}" first="$met_first"
        line=$FLOG_LINE
        [[ -n $line ]] || now=${MET[3]} # the log lost it: the next try says it
      fi
      MET[3]=$now
      { printf '%s\0' "${MET[@]}" >"$MET_F"; } 2>/dev/null && return
      [[ -z $line ]] || return 0
    else
      flog_change_end "$key"
    fi
  fi
  flog "$@"
  [[ -n $FLOG_LINE ]] || return 0 # the next one is logged as the first
  line=$FLOG_LINE
  [[ ! $line =~ $FLOG_TEXT_RE ]] || line=${line/"${BASH_REMATCH[0]}"/}
  [[ -d ${MET_F%/*} ]] || { mkdir -p -- "${MET_F%/*}" && chmod 700 -- "${MET_F%/*}"; } 2>/dev/null || :
  { printf '%s\0' "$why" 1 "$now" "$now" "$line" >"$MET_F"; } 2>/dev/null || :
}
flog_change_end() { # KEY [LEVEL MESSAGE event=NAME [KEY=VALUE...]]
  local MET_F met_first met_last
  flog_met_file "$1"
  [[ -e $MET_F ]] || return 0 # nothing to close, as for most checks of a doctor run: no turn is waited for
  [[ -n ${MET_ALONE:-} ]] || { flog_met_alone flog_change_end "$@"; return; }
  local -a MET met_rest=()
  flog_met "$1" || { flog_met_drop; return 0; }
  shift
  (( $# || MET[1] > 1 )) || { flog_met_drop; return 0; }
  TZ=UTC0 printf -v met_first '%(%Y-%m-%dT%H:%M:%SZ)T' "${MET[2]}"
  TZ=UTC0 printf -v met_last '%(%Y-%m-%dT%H:%M:%SZ)T' "${MET[3]}"
  if (( $# )); then
    flog "$@" times:="${MET[1]}" first="$met_first" last="$met_last"
  else
    # The message, the event, then the line's own fields.
    mapfile -d '' -t met_rest < <(jq -j '.message, "\u0000", .event, "\u0000", (del(.ts, .level, .target, .event, .message, .service,
      .version, .run_id, .trace_id, .span_id, .parent_span_id, .caller_session, .parent_trace) | to_entries[]
      | .key, (if .value | type == "string" then "=\(.value)" else ":=\(.value | tojson)" end), "\u0000")' <<<"${MET[4]}" 2>/dev/null)
    flog INFO "${met_rest[0]:-a line}: ${MET[1]} times in all" event=fleet.log.repeats_ended repeated="${met_rest[1]:-}" times:="${MET[1]}" first="$met_first" last="$met_last" "${met_rest[@]:2}"
  fi
  # Only now: when the log did not take it, or this process is killed here, the next one that ends it says it.
  [[ -z $FLOG_LINE ]] || flog_met_drop
}
flog_change_sweep() {
  local f MET_F now=${FLEET_NOW:-$EPOCHSECONDS}
  local -a MET
  for f in "$FLEET_STATE/repeats/"*; do
    [[ -f $f ]] || continue
    if flog_met "${f##*/}" && (( now >= MET[3] && now - MET[3] < FLOG_SAME_S )); then continue; fi
    flog_change_end "${f##*/}"
  done
}

# Claude Code's screen as capture-pane shows it, with its escapes.
screen() { t capture-pane -e -p -t "$1" 2>/dev/null; }

# stdin as plain text, whatever a pane would read as a key or a command written out, into
# PLAIN, and how many characters that changed into PLAIN_CHANGED (plain_text.py has the rules,
# and why). Printable ASCII, tabs and line breaks need no Python, so the fleet's own /exit goes
# in without one. Fails, with PLAIN empty, when the text could not be cleaned. WHOSE names the
# text in the log: that failure is logged once for it, not at each try, and once more when it ends.
plain_text() { # WHOSE, as KEY=VALUE < TEXT
  local LC_ALL=C raw nul=1 got
  PLAIN="" PLAIN_CHANGED=0
  IFS= read -r -d '' raw || nul=0
  if (( nul )); then :
  elif [[ $raw != *[!$'\t\n'\ -~]* ]]; then PLAIN=$raw; return 0; fi
  if got=$({ printf '%s' "$raw"; (( ! nul )) || { printf '\0'; cat; }; } | python3 -I "$FLEET_LIB_DIR/plain_text.py") &&
    [[ ${got%%$'\n'*} =~ ^[0-9]+$ && $got == *x ]]; then
    PLAIN_CHANGED=${got%%$'\n'*} got=${got#*$'\n'} PLAIN=${got%x}
    flog_change_end "unclean-$1"
    return 0
  fi
  flog_change "unclean-$1" "$1" ERROR "a message could not be cleaned, so it is not sent" event=fleet.message.clean_failed "$1" bytes:="${#raw}"
  return 1
}
# plain_text's change, in the log: how many characters, never the text.
plain_said() { # WHOSE
  (( PLAIN_CHANGED == 0 )) ||
    flog WARN "control or invisible characters in a message were written out or dropped" event=fleet.message.cleaned "$1" count:="$PLAIN_CHANGED"
}
# Paste stdin into PANE as one bracketed paste, cleaned (PLAIN then holds what went in). The one
# place a fleet script pastes: test_plain_text.py refuses another. From tmux 3.7 on tmux escapes
# control characters too (paste-buffer without -S), a second layer.
pane_paste() { # PANE
  plain_text "pane=$1" || return 1
  plain_said "pane=$1"
  # No pipe: under a caller's pipefail, a tmux that ends before printf does would fail a paste it took.
  t load-buffer -b "fleet-$$" - < <(printf '%s' "$PLAIN") || return 1
  # fleet schedule's send: from the paste on, a timeout may leave the text typed.
  # A mark that cannot be written never stops the paste.
  [[ -z ${FLEET_SEND_MARK:-} ]] || : 2>/dev/null >"$FLEET_SEND_MARK" || :
  t paste-buffer -p -d -b "fleet-$$" -t "$1"
}

# Text with its escapes removed: SGR and other CSI, and OSC 8 links.
plain() { sed -E $'s/\e\\][^\a\e]*(\a|\e\\\\)//g; s/\e\\[[0-9;?]*[A-Za-z]//g'; }

# Strip ANSI escapes, newlines/tabs, and all control characters from text,
# collapsing spaces and capping length so reasons stay safe for state files,
# doctor lines, and terminal-pane pastes.
briefing_clean() { # TEXT [MAX_LEN]
  local s max=${2:-120}
  s=$(printf '%s' "${1:-}" | LC_ALL=C plain | tr '\r\n\t' '   ' | LC_ALL=C tr -d '[:cntrl:]')
  s=${s:0:512}
  s=${s#"${s%%[![:space:]]*}"}
  s=${s%"${s##*[![:space:]]}"}
  while [[ $s == *"  "* ]]; do s=${s//  / }; done
  printf '%s' "${s:0:$max}"
}

briefing_fmt_dur() { # SECONDS
  local d=${1:-0}
  (( d < 0 )) && d=0
  if (( d < 60 )); then
    printf '%d s' "$d"
  elif (( d < 3600 )); then
    printf '%d min' "$((d / 60))"
  elif (( (d % 3600) < 60 )); then
    printf '%d h' "$((d / 3600))"
  else
    printf '%d h %d min' "$((d / 3600))" "$(((d % 3600) / 60))"
  fi
}

briefing_fmt_since() { # SINCE NOW
  local since=$1 dnow=${2:-$(date +%s)}
  if [[ $(date -d "@$since" +%F 2>/dev/null) == $(date -d "@$dnow" +%F 2>/dev/null) ]]; then
    date -d "@$since" '+%H:%M' 2>/dev/null || printf '%s' "$since"
  else
    date -d "@$since" '+%m-%d %H:%M' 2>/dev/null || printf '%s' "$since"
  fi
}

# Read $FLEET_STATE/sync-briefing.state into BSYNC_SINCE, BSYNC_COUNT,
# BSYNC_ALERTED, BSYNC_REASON. Missing, empty, symlinked, half-written, or
# non-numeric files return 1 ("no streak known").
briefing_state_read() { # [FILE]
  BSYNC_SINCE="" BSYNC_COUNT="" BSYNC_ALERTED="" BSYNC_REASON=""
  local f=${1:-${FLEET_STATE%/}/sync-briefing.state} k v
  [[ -f $f && ! -L $f && -r $f ]] || return 1
  local since="" count="" alerted="" reason="" end=""
  while IFS='=' read -r k v || [[ -n $k ]]; do
    case $k in
      since) since=$v ;;
      count) count=$v ;;
      alerted) alerted=$v ;;
      reason) reason=$v ;;
      end) end=$v ;;
    esac
  done <"$f"
  [[ $end == 1 && $since =~ ^[0-9]{1,15}$ && $count =~ ^[0-9]{1,15}$ && $alerted =~ ^[01]$ ]] || return 1
  (( 10#$since > 0 && 10#$count >= 1 )) || return 1
  reason=$(briefing_clean "$reason")
  [[ -n $reason ]] || return 1
  # shellcheck disable=SC2034 # read by sync-briefing.sh and doctor.sh
  BSYNC_SINCE=$((10#$since)) BSYNC_COUNT=$((10#$count)) BSYNC_ALERTED=$alerted BSYNC_REASON=$reason
  return 0
}

briefing_state_write() { # SINCE COUNT ALERTED REASON [FILE]
  local since=$1 count=$2 alerted=$3 reason=$4 f=${5:-${FLEET_STATE%/}/sync-briefing.state} tmp
  reason=$(briefing_clean "$reason")
  [[ -n $reason ]] || reason="sync failed"
  mkdir -p -- "${f%/*}" || return 1
  [[ ! -d $f ]] || return 1
  tmp=$(mktemp "${f}.XXXXXX") || return 1
  if printf 'since=%s\ncount=%s\nalerted=%s\nreason=%s\nend=1\n' \
    "$since" "$count" "$alerted" "$reason" >"$tmp" && mv -f -- "$tmp" "$f"; then
    return 0
  fi
  rm -f -- "${tmp:?}"
  return 1
}

# wait_runtime_dir: what fleet recover does before it launches anyone. A WSL
# boot sets XDG_RUNTIME_DIR before logind makes the folder and starts the user
# manager the fleet's scopes run under, so wait up to FLEET_RUNTIME_WAIT
# seconds (180) for the folder to exist as ours and, where systemd booted, for
# the user manager's socket in it, with one log line while it waits and a
# warning if they never come. A folder that is there but not ours, or a
# symlink, will not change by waiting: warned at once. Unset: no wait. Fails
# when it gave up; the launches go ahead either way. Polling, since
# `systemctl --user is-system-running --wait` has no timeout of its own.
# uptime_cs: sets UPTIME_CS to the centiseconds since boot. /proc/uptime runs
# on CLOCK_BOOTTIME, which a WSL clock step does not move, unlike
# EPOCHREALTIME; read by a builtin. Fails when it does not read (FLEET_UPTIME:
# tests' file).
uptime_cs() {
  local up=""
  { read -r up _ <"${FLEET_UPTIME:-/proc/uptime}"; } 2>/dev/null
  [[ $up =~ ^([0-9]{1,12})\.([0-9]{2})$ ]] || return 1
  UPTIME_CS=$((10#${BASH_REMATCH[1]} * 100 + 10#${BASH_REMATCH[2]}))
}
runtime_state() { # DIR BUS: sets RT_STATE to ready, missing, foreign or nobus
  if [[ -L $1 || ( -e $1 && ! ( -d $1 && -O $1 ) ) ]]; then RT_STATE=foreign
  elif [[ ! -e $1 ]]; then RT_STATE=missing
  elif [[ -n $2 && ! -S $2 ]]; then RT_STATE=nobus
  else RT_STATE=ready; fi
}
wait_runtime_dir() {
  local d=${XDG_RUNTIME_DIR:-} wait=${FLEET_RUNTIME_WAIT:-180} tick=${FLEET_RUNTIME_TICK:-1} deadline left tick_ms bus=""
  [[ $tick =~ ^[0-9]{1,3}(\.[0-9]{1,3})?$ && ! $tick =~ ^0+(\.0+)?$ ]] || tick=1
  [[ $tick =~ ^([0-9]+)(\.([0-9]+))?$ ]]
  local frac=${BASH_REMATCH[3]}000
  tick_ms=$(( 10#${BASH_REMATCH[1]} * 1000 + 10#${frac:0:3} ))
  while [[ $d == */ ]]; do d=${d%/}; done
  [[ -n $d ]] || return 0
  if [[ ! $wait =~ ^[0-9]{1,6}$ ]]; then
    flog WARN "FLEET_RUNTIME_WAIT is not a whole number of seconds; waiting 180" event=fleet.settings.number_refused value="$wait"
    wait=180
  fi
  wait=$((10#$wait))
  [[ -d ${FLEET_SYSTEMD_BOOTED:-/run/systemd/system} ]] && bus=$d/systemd/private
  runtime_state "$d" "$bus"
  if [[ $RT_STATE == missing || $RT_STATE == nobus ]] && (( wait > 0 )); then
    flog INFO "waiting for the runtime folder before launching" event=fleet.runtime_dir.waiting dir="$d" timeout_s="$wait" ${bus:+user_manager="$bus"}
    if uptime_cs; then
      deadline=$(( UPTIME_CS + wait * 100 ))
      while [[ $RT_STATE == missing || $RT_STATE == nobus ]] && uptime_cs && (( UPTIME_CS < deadline )); do
        sleep "$tick"
        runtime_state "$d" "$bus"
      done
    else # no /proc/uptime: count the ticks instead, never the wall clock
      deadline=$(( wait * 1000 ))
      left=$deadline
      while [[ $RT_STATE == missing || $RT_STATE == nobus ]] && (( left > 0 )); do
        sleep "$tick"
        runtime_state "$d" "$bus"
        left=$(( left - tick_ms ))
      done
    fi
  fi
  case $RT_STATE in
    ready) return 0 ;;
    foreign) flog WARN "the runtime folder is not this user's own; launching anyway" event=fleet.runtime_dir.not_ready dir="$d" ;;
    nobus) flog WARN "the user manager did not start; launching anyway" event=fleet.runtime_dir.not_ready dir="$d" timeout_s="$wait" ;;
    *) flog WARN "the runtime folder did not appear; launching anyway" event=fleet.runtime_dir.not_ready dir="$d" timeout_s="$wait" ;;
  esac
  return 1
}

# screen_parse SCREEN: what the helpers below read from a capture (with its
# escapes), worked out by one awk and kept until a different SCREEN comes:
#   SCR_PLAIN  the screen with its escapes removed (plain's output)
#   ABOVE      the plain lines above the input box's top rule (the whole
#              screen without one); BELOW those below its bottom rule
#   SCR_BOX    1 when the input box shows (idle, or typed into), else 0
#   SCR_INPUT  the box's text: the lines between the last two rules (U+2500),
#              the first starting with U+276F, with dim text (Claude Code's
#              placeholder and suggestions) and the mark removed; empty when
#              the box is empty or not on screen (a menu replaces it)
# Asking the same capture again costs no process.
# shellcheck disable=SC2016  # an awk program: its $fields are awk's, never the shell's.
SCR_AWK='
  BEGIN {
    E = sprintf("%c", 27); B = sprintf("%c", 7); Z = sprintf("%c", 0)
    osc = E "\\][^" B E "]*(" B "|" E "\\\\)"; csi = E "\\[[0-9;?]*[A-Za-z]"; dim = E "\\[2m[^" E "]*"
  }
  {
    p = $0; gsub(osc, "", p); gsub(csi, "", p); pl[NR] = p
    if (index(p, "────") == 1) r[++n] = NR
    d = $0; gsub(dim, "", d); gsub(osc, "", d); gsub(csi, "", d); dl[NR] = d
    if (index(d, "────") == 1) rd[++nd] = NR
  }
  function out(a, b,   i, s) { s = ""; for (i = a; i <= b; i++) s = s pl[i] "\n"; sub(/\n+$/, "", s); printf "%s%s", s, Z }
  END {
    out(1, NR)
    out(1, (n >= 2) ? r[n - 1] - 1 : NR)
    if (n >= 2) out(r[n] + 1, NR); else printf "%s", Z
    printf "%d%s", (n >= 2 && index(pl[r[n - 1] + 1], "❯") == 1), Z
    t = ""
    if (nd >= 2 && index(dl[rd[nd - 1] + 1], "❯") == 1) {
      t = dl[rd[nd - 1] + 1]
      sub(/^❯(\xc2\xa0| )?/, "", t)
      for (i = rd[nd - 1] + 2; i < rd[nd]; i++) { l = dl[i]; sub(/^  /, "", l); t = t " " l }
      gsub(/\xc2\xa0/, " ", t); sub(/[ \n]+$/, "", t); sub(/^ +/, "", t)
    }
    printf "%s%s", t, Z
  }'
screen_parse() { # SCREEN
  [[ -n ${SCR_RAW+set} && $1 == "$SCR_RAW" ]] && return 0
  local f=()
  mapfile -d '' -t f < <(awk "$SCR_AWK" <<<"$1")
  SCR_PLAIN=${f[0]-} ABOVE=${f[1]-} BELOW=${f[2]-} SCR_BOX=${f[3]:-0} SCR_INPUT=${f[4]-}
  # Only a whole answer is kept: an awk that failed (a refused fork, a kill)
  # is asked again at the next call, as each old helper was.
  if ((${#f[@]} == 5)); then SCR_RAW=$1; else unset SCR_RAW; fi
}

# The screen as progress reads it, into PROGRESS: the plain text (a
# colour change is no progress) less every line an engine redraws while
# nothing moves: a spinner line (Braille, as agy draws it, or Claude Code's
# ✢ ✳ ✶ ✻ ✽) with its timer, an "esc to" or "ctrl+c" cue, and agy's status
# line, whose usage percentages move with any session on the account. One
# pass over the lines in bash: no fork, and linear in the screen's size.
screen_progress() { # SCREEN
  screen_parse "$1"
  progress_lines
}
# shellcheck disable=SC2034 # PROGRESS is for the caller
progress_lines() { # SCR_PLAIN into PROGRESS, comparing bytes whatever the locale
  local LC_ALL=C line lead out=""
  while IFS= read -r line; do
    lead=${line#"${line%%[![:space:]]*}"}
    case ${lead:0:2} in $'\xe2\xa0' | $'\xe2\xa1' | $'\xe2\xa2' | $'\xe2\xa3') continue ;; esac
    case ${lead:0:3} in $'\xe2\x9c\xa2' | $'\xe2\x9c\xb3' | $'\xe2\x9c\xb6' | $'\xe2\x9c\xbb' | $'\xe2\x9c\xbd') continue ;; esac
    case $line in *"esc to interrupt"* | *"esc to cancel"* | *"ctrl+c interrupt"* | *" · ctx "[0-9]*"% · "*) continue ;; esac
    out+=$line$'\n'
  done <<<"$SCR_PLAIN"
  PROGRESS=$out
}

# nonblank_tail N TEXT: NEAR is TEXT's last N lines that are not blank.
nonblank_tail() {
  local n=$1 i lines=()
  NEAR=()
  mapfile -t lines <<<"$2"
  for ((i = ${#lines[@]} - 1; i >= 0 && ${#NEAR[@]} < n; i--)); do
    [[ ${lines[i]} =~ ^[[:space:]]*$ ]] || NEAR=("${lines[i]}" "${NEAR[@]}")
  done
}

# input_text SCREEN: SCR_INPUT, printed.
input_text() { screen_parse "$1"; printf '%s' "$SCR_INPUT"; }

# Whether SCREEN shows the input box at all (idle, or typed into).
has_input_box() { screen_parse "$1"; ((SCR_BOX)); }

# ABOVE and BELOW of SCREEN (screen_parse).
split_screen() { screen_parse "$1"; } # SCREEN

# The last non-empty lines of ABOVE, nearest the input box.
near() { nonblank_tail "${1:-6}" "$ABOVE"; ((${#NEAR[@]} == 0)) || printf '%s\n' "${NEAR[@]}"; }

# A turn is running: the spinner line ("… (" with its timer, or "esc to
# interrupt") sits just above the input box.
busy() { # SCREEN
  local l
  screen_parse "$1"
  nonblank_tail 4 "$ABOVE"
  for l in "${NEAR[@]}"; do [[ $l == *'… ('* || $l == *'esc to interrupt'* ]] && return 0; done
  return 1
}

# Claude Code names the window in its message ("You've hit your 5-hour
# limit", "... weekly limit", "... Fable limit", "... org's monthly spend
# limit", earlier "session limit"), and renamed it once already (2.1.316):
# any name of up to three words matches. No {m,n}: mawk ignores it.
W="[A-Za-z0-9'-]+ "
LIMIT_RE="You've hit your ($W)?($W)?($W)?limit([^A-Za-z]|$)|Usage limit reached"
unset W
# An expired or invalid login: Claude Code answers every prompt with an API
# error naming /login ("Login expired · Run /login to sign in again", error
# invalid_request), never a limit.
LOGIN_RE='Login expired|[Pp]lease run /login|· [Rr]un /login'
# The fixed-format prompts the fleet itself types into a session, as an ERE on
# the prompt's start (grep -E and jq both read it): the continue message, a
# fresh brief or note, the rotation's asks, fleet schedule and the crons it
# could not take, keepalive's nudges, the watch loop, the context budget's and
# the move back's asks, and fleet delegate's notes. A worker's report is
# fleet_prompt_re's. A free-form `fleet send` has no mark and is not here.
FLEET_PROMPT_RE='^(Fresh start:|The usage limit has reset\.|Rotation \(klepsydra#[0-9]+\)|\[fleet schedule: |keepalive( \(again, [0-9]+ min unanswered\))?: [0-9]+ items open, room on |fleet-watch: |fleet schedule could not take |The last face.s session crons record |Your context is past the fleet.s budget|Your preferred account, |Urgent: (Heph|the orchestrator).s account|The move back to |\[fleet delegate\] )'
# FLEET_PROMPT_RE and a worker's report (done.sh's "NAME finished: REPORT",
# fleet inbox's "NAME finished (see FILE)") from a NAME the fleet knows
# (panes.tsv, finished.tsv, done-reports.tsv): AJ's "CI finished: ..." has the
# same shape. Prints the ERE.
fleet_prompt_re() {
  local f rosters=() names
  for f in "$REGISTRY" "${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}" "$DONE_REPORTS"; do
    [[ -f $f ]] && rosters+=("$f")
  done
  ((${#rosters[@]})) && names=$(awk -F'\t' '$2 ~ /^[%A-Za-z0-9._-]+$/ && !seen[$2]++ {
    n = $2; gsub(/\./, "[.]", n); printf "%s%s", (k++ ? "|" : ""), n }' "${rosters[@]}" 2>/dev/null)
  if [[ -n ${names:-} ]]; then printf '%s|^(%s) finished(: | \\(see [^)]*\\)$)' "$FLEET_PROMPT_RE" "$names"
  else printf '%s' "$FLEET_PROMPT_RE"; fi
}

# The limit message nearest the input box: Claude Code's "hit your ... limit"
# as the last thing the session printed, or the status line's "Usage limit
# reached" banner below the box. A message followed by a prompt sent after it
# (the resume service's continue, or AJ's line) is past, but not by a slash
# command's echo: Claude Code sends /rate-limit-options itself at a limit, and
# /usage or /login answer nothing. "hit your fast limit" is the /fast dialog's,
# not a usage limit. Prints it; fails when there is none.
limit_line() { near_line "$1" "$LIMIT_RE"; } # SCREEN
# The expired-login message nearest the input box, read as limit_line reads a
# limit, but only on Claude Code's own result line ("  ⎿  Login expired ·
# Run /login ..."): a prompt's echo or a reply that quotes it is no login error.
# Claude Code echoes a prompt's later lines indented two spaces, so a column-0
# "⎿  Login expired" in the prompt shows just as its result line would: with
# ECHO (echo_of the prompt's text), a line the text holds is its echo, no hit.
login_line() { near_line "$1" "^ {0,2}⎿ +.*($LOGIN_RE)" "${2:-}"; } # SCREEN [ECHO]
# An idle SCREEN whose last answer is an expired login. A limit there wins:
# the API took the login to refuse it, so the login is good.
login_screen() { ! busy "$1" && ! limit_line "$1" >/dev/null && login_line "$1" "${2:-}" >/dev/null; } # SCREEN [ECHO]
# TEXT with every run of whitespace (a no-break space too) one space, and
# none at either end, into SQUASHED: a screen line and the text it echoes
# compare alike however the pane wrapped it. No fork.
squash() { # TEXT
  local s=${1//$'\xc2\xa0'/ }
  s=${s//[[:space:]]/ }
  while [[ $s == *'  '* ]]; do s=${s//  / }; done
  s=${s# } s=${s% }
  SQUASHED=$s
}
# The echo a prompt FILE leaves on the screen, as login_line takes it.
echo_of() { # FILE
  local t=""
  [[ -n $1 && -f $1 ]] && t=$(<"$1")
  squash "$t"
  printf '%s' "$SQUASHED"
}
near_line() { # SCREEN RE [ECHO]
  local l hit="" below=()
  screen_parse "$1"
  nonblank_tail 6 "$ABOVE"
  for l in "${NEAR[@]}"; do
    if [[ $l == *'hit your fast limit'* ]]; then continue
    elif [[ $l =~ $2 ]]; then
      if [[ -n ${3:-} ]]; then squash "$l"; [[ -n $SQUASHED && $3 == *"$SQUASHED"* ]] && continue; fi
      hit=$l
    elif [[ $l == '❯ '* && $l != '❯ /'* ]]; then hit=""
    fi
  done
  mapfile -t below <<<"$BELOW"
  for l in "${below[@]}"; do [[ $l =~ $2 ]] && hit=$l; done
  [[ -n $hit ]] || return 1
  printf '%s\n' "$hit"
}

# Whether EPOCH reads as HH:MM on the clock in ZONE (empty: local time). GNU
# date refuses a time a DST change skips; uutils date (Ubuntu 26.04) moves it
# forward by the DST shift. The round trip tells them apart on both.
reads_as() { # EPOCH ZONE HH:MM
  local got
  if [[ -n $2 ]]; then got=$(TZ=$2 date -d "@$1" +%H:%M 2>/dev/null); else got=$(date -d "@$1" +%H:%M 2>/dev/null); fi
  [[ -n $got && $got == "$3" ]]
}

# The epoch at which the reset in TEXT falls, from NOW: "resets 1:10pm",
# "resets 4:10am", "resets Nov 2, 1pm" or "resets Nov 2, 1:30pm", each with an
# optional "(Area/City)" zone (else local time). A time-only reset more than
# ROLL_S (default 6 h) past is tomorrow's, at the same wall-clock time across a
# DST change (Claude Code dates a reset only when it is over 24 h away); a dated
# one more than 180 days past is next year's, and more than 180 days ahead last year's.
# Fails when TEXT names none, or a time that does not exist that day.
reset_epoch() { # TEXT NOW [ROLL_S]
  local text=$1 now=$2 roll=${3:-21600} m
  m=$(grep -oE 'resets ([A-Z][a-z]{2} [0-9]{1,2}, )?[0-9]{1,2}(:[0-9]{2})? ?[ap]m( \([A-Za-z0-9_+/-]+\))?' <<<"$text" | tail -1)
  local re='^resets (([A-Z][a-z]{2}) ([0-9]{1,2}), )?([0-9]{1,2})(:([0-9]{2}))? ?([ap]m)( \(([A-Za-z0-9_+/-]+)\))?$'
  [[ $m =~ $re ]] || return 1
  local mon=${BASH_REMATCH[2]} day=${BASH_REMATCH[3]} hour=${BASH_REMATCH[4]} min=${BASH_REMATCH[6]:-00}
  local ampm=${BASH_REMATCH[7]} zone=${BASH_REMATCH[9]} tz="" year date at
  [[ -n $zone && -e /usr/share/zoneinfo/$zone ]] || zone=""
  [[ -n $zone ]] && tz="TZ=\"$zone\" "
  local h24 want
  h24=$((10#$hour % 12))
  [[ $ampm == pm ]] && h24=$((h24 + 12))
  printf -v want '%02d:%s' "$h24" "$min"
  # The day and year NOW falls on where the reset is said, so the parse never reads the clock.
  if [[ -n $zone ]]; then
    year=$(TZ=$zone date -d "@$now" +%Y) date=$(TZ=$zone date -d "@$now" +%F)
  else
    year=$(date -d "@$now" +%Y) date=$(date -d "@$now" +%F)
  fi
  if [[ -n $mon ]]; then
    at=$(date -d "$tz$mon $day $year $hour:$min$ampm" +%s 2>/dev/null) || return 1
    if (( now - at > 180 * 86400 )); then at=$(date -d "$tz$mon $day $((year + 1)) $hour:$min$ampm" +%s 2>/dev/null) || return 1; fi
    if (( at - now > 180 * 86400 )); then at=$(date -d "$tz$mon $day $((year - 1)) $hour:$min$ampm" +%s 2>/dev/null) || return 1; fi
    reads_as "$at" "$zone" "$want" || return 1
  else
    at=$(date -d "$tz$date $hour:$min$ampm" +%s 2>/dev/null) || return 1
    reads_as "$at" "$zone" "$want" || return 1
    if (( now - at > roll )); then
      date=$(date -d "$date 12:00 tomorrow" +%F) || return 1
      # A wall-clock time tomorrow's DST change skips names no instant: fail.
      at=$(date -d "$tz$date $hour:$min$ampm" +%s 2>/dev/null) || return 1
      reads_as "$at" "$zone" "$want" || return 1
    fi
  fi
  printf '%s\n' "$at"
}

# N seconds (a fraction allowed), or fewer when DELIVER_DEADLINE (a SECONDS
# value: launch.sh's deadline) comes sooner, but never under MIN (default 0).
capped() { # N [MIN]
  local n=$1 min=${2:-0} left
  if [[ -n ${DELIVER_DEADLINE:-} ]]; then
    left=$((DELIVER_DEADLINE - SECONDS))
    usec_of "$n"
    (( left * 1000000 < USEC )) && n=$left
    usec_of "$n"
    (( USEC < min * 1000000 )) && n=$min
  fi
  printf '%s' "$n"
}

# SECONDS (3, 1.5, .25) in microseconds, into USEC; anything else (a negative
# capped value among them) is 0.
usec_of() { # SECONDS
  local f
  if [[ $1 =~ ^([0-9]{0,9})(\.([0-9]{0,6}))?$ ]]; then
    f=${BASH_REMATCH[3]}000000
    USEC=$(( 10#${BASH_REMATCH[1]:-0} * 1000000 + 10#${f:0:6} ))
  else
    USEC=0
  fi
}
# Run COMMAND every FLEET_TICK until it succeeds or SECONDS (a fraction allowed)
# pass; fails on time out. Timed on EPOCHREALTIME, the wall clock SECONDS counts
# in whole seconds, so a 1 s wait lasts 1 s, not 0 to 1. The time is read before
# each try, so the try that fails it starts after the deadline, even past a stall.
poll_until() { # SECONDS COMMAND...
  local end late
  usec_of "$1"; shift
  end=$(( ${EPOCHREALTIME//[!0-9]/} + USEC ))
  while :; do
    late=0
    (( ${EPOCHREALTIME//[!0-9]/} >= end )) && late=1
    "$@" && return 0
    (( late )) && return 1
    sleep "${FLEET_TICK:-0.5}"
  done
}
# Wait up to SECONDS for pane PANE's screen to satisfy CHECK (a function given
# the screen); fails on time out.
wait_for() { poll_until "$2" screen_meets "$1" "$3"; } # PANE SECONDS CHECK
screen_meets() { # PANE CHECK
  local s
  s=$(screen "$1")
  "$2" "$s"
}

# Claude Code's limit menu, standing where the input box was. Its key hints
# are lower case from 2.1.341 ("enter to confirm").
limit_menu() {
  local l stop=0 confirm=0
  has_input_box "$1" && return 1
  nonblank_tail 8 "$SCR_PLAIN"
  for l in "${NEAR[@]}"; do
    [[ $l == *'Stop and wait for limit to reset'* ]] && stop=1
    [[ $l == *[Ee]'nter to confirm'* ]] && confirm=1
  done
  ((stop && confirm))
}

# Type TEXT into PANE's empty input box and wait until the box holds exactly
# it. If it holds more (AJ typed meanwhile), the script's own characters are
# backed out, leaving his, and it fails. Waits up to 5 s as wait_for does.
type_exactly() { # PANE TEXT
  local p=$1 text
  # Keys, not a paste: a line break would be an Enter, and a tab a completion.
  plain_text "pane=$p" < <(printf '%s' "$2") && text=${PLAIN//[$'\t\n']/ } || return 1
  plain_said "pane=$p"
  # Compared without whitespace: a long line wraps in the box.
  TYPED_WANT=${text//[[:space:]]/}
  t send-keys -t "$p" -l "$text"
  wait_for "$p" 5 typed_or_more && [[ $TYPED_GOT == "$TYPED_WANT" ]] && return 0
  t send-keys -t "$p" -N "${#text}" BSpace
  return 1
}
# type_exactly's check: SCREEN's box holds TYPED_WANT, or more (AJ typed too);
# what it holds, without whitespace, is left in TYPED_GOT.
typed_or_more() { # SCREEN
  TYPED_GOT=$(input_text "$1")
  TYPED_GOT=${TYPED_GOT//[[:space:]]/}
  [[ $TYPED_GOT == "$TYPED_WANT" ]] || (( ${#TYPED_GOT} > ${#TYPED_WANT} ))
}

not_busy() { has_input_box "$1" && ! busy "$1"; }
# Each parses its own SCREEN first, so SCR_INPUT is never a screen read before.
idle_empty() { screen_parse "$1"; has_input_box "$1" && [[ -z $SCR_INPUT ]] && ! busy "$1"; }
box_empty() { screen_parse "$1"; has_input_box "$1" && [[ -z $SCR_INPUT ]]; }
holds_input() { screen_parse "$1"; [[ -n $SCR_INPUT ]]; }
started() { busy "$1" || limit_line "$1" >/dev/null; }
# PANE (showing SCREEN) stopped at a usage limit: no turn running, and a limit
# line on the screen, else the fleet hook's StopFailure record. Prints
# "RESET<TAB>LINE", RESET the record's reset epoch (0 when the screen says).
pane_limited() { # PANE SCREEN
  local l
  busy "$2" && return 1
  if l=$(limit_line "$2"); then printf '0\t%s\n' "$l"; else limit_event "$1"; fi
}
# "resets 4:10am" for a limit from pane_limited: from RESET when known, with its
# day unless that is today (NOW's), else from LINE's text. Empty when neither says.
reset_label() { # RESET LINE [NOW]
  if [[ $1 =~ ^[1-9][0-9]*$ ]]; then
    if [[ $(date -d "@$1" +%F) == "$(date -d "@${3:-$(date +%s)}" +%F)" ]]; then date -d "@$1" '+resets %-I:%M%P'; else date -d "@$1" '+resets %a %-I:%M%P'; fi
  else
    grep -oE 'resets [^(]*[ap]m' <<<"$2" | tail -1
  fi
}
# One typer per pane at a time: two scripts typing into one box glue
# their text together, or one's Enter submits the other's half. Every sequence
# that types into a pane's box runs as `pane_locked PANE COMMAND...`; one nested
# in a held sequence (remote_control inside fresh-now's) runs at once. Waits up
# to FLEET_SEND_WAIT s; exits 75, running nothing, when the lock cannot be had
# or its file opened. Only short-lived tmux clients run under it, and kill_old,
# which holds it while it kills a pane and waits up to 5 s for its processes.
# While a move holds the pane (pane_hold), nobody but the mover types into it: 75
# at once. `fleet send` waits the move out before it comes here (pane_take); every
# other typer tries again at its next pass.
pane_locked() { # PANE COMMAND [ARG...]
  local p=$1 rc
  shift
  if [[ ${FLEET_PANE_HELD:-} == "$p" ]]; then "$@"; return; fi
  mkdir -p -- "$FLEET_STATE/locks" 2>/dev/null
  (
    # Not the mover, nor a send that takes part already (pane_take).
    if [[ ${FLEET_MOVE_HELD:-} != "$p" && ( -z ${TAKEN_FD:-} || ${TAKEN_PANE:-} != "$p" ) ]]; then
      move_share "$p" 0 || exit 75
    fi
    { exec 9>"$FLEET_STATE/locks/send-${p#%}"; } 2>/dev/null || exit 75
    flock -w "${FLEET_SEND_WAIT:-45}" 9 || exit 75
    FLEET_PANE_HELD=$p "$@"
    rc=$?
    # When the fleet last typed here, for pane_hold.
    [[ ${FLEET_MOVE_HELD:-} == "$p" ]] || echo >"$FLEET_STATE/locks/move-${p#%}"
    exit "$rc"
  )
}

# Moves (klepsydra#1303). A move puts a successor in another pane and ends the
# session in PANE only if that stayed as it was while the successor started, so
# anything the fleet types meanwhile would undo it. locks/move-N, N the pane's
# number, keeps the two apart: a mover holds it alone from before it judges the
# pane until the records name the successor (pane_hold), and every typer shares it
# for as long as it types (pane_locked). flock promises no turn, so with one typer
# after another the mover's might never come: gate-N, which he holds first and each
# typer passes on its way in, lets those in finish and stops the next. What the user
# types or sends by phone takes no lock: it changes the pane, and the mover gives up,
# as it should.
# Order, for whoever takes more than one: fleet schedule's tick lock, a pane's move
# lock, its typing lock (.fresh.lock goes on either side of the move lock: who takes
# it alone, the cut-over, takes no other). The kernel lets a lock go with the last
# process that holds it, so a mover that dies blocks nobody.
# research(2026-12): flock(2) (a lock belongs to the open file description, shared by
# fork; many LOCK_SH or one LOCK_EX), flock(1) (-w 0 is -n), tmux(1) (a pane id is
# unique and unchanged for the life of the pane in the server).
FLEET_MOVE_SETTLE_S=${FLEET_MOVE_SETTLE_S:-3}
[[ $FLEET_MOVE_SETTLE_S =~ ^[0-9]{1,2}$ ]] || FLEET_MOVE_SETTLE_S=3

# Share PANE's move lock, on MOVE_FD until that closes; 75 when not had in SECONDS.
MOVE_FD=""
move_share() { # PANE SECONDS
  local gate end=$((SECONDS + $2)) left rc=0
  { exec {gate}>>"$FLEET_STATE/locks/gate-${1#%}"; } 2>/dev/null || return 75
  if { exec {MOVE_FD}>>"$FLEET_STATE/locks/move-${1#%}"; } 2>/dev/null; then
    if flock -s -w "$2" "$gate"; then
      left=$((end - SECONDS))
      flock -s -w "$(( left > 0 ? left : 0 ))" "$MOVE_FD" || rc=75
    else
      rc=75
    fi
    (( rc == 0 )) || exec {MOVE_FD}>&-
  else
    rc=75
  fi
  exec {gate}>&-
  return "$rc"
}
# Run COMMAND as the mover of PANE; 75, running nothing, when a typer or another
# mover kept the lock FLEET_MOVE_LOCK_S s (a send at its slowest: 45 s for the
# typing lock, 5 for the paste, 30 for three Enters).
pane_hold() { # PANE COMMAND [ARG...]
  local f=$FLEET_STATE/locks/move-${1#%} FLEET_MOVE_HELD=$1 lk gate rc age
  shift
  mkdir -p -- "$FLEET_STATE/locks" 2>/dev/null
  { exec {gate}>>"${f%/*}/gate-${f##*-}"; } 2>/dev/null || return 75
  { exec {lk}>>"$f"; } 2>/dev/null || { exec {gate}>&-; return 75; }
  if ! flock -w 10 "$gate" || ! flock -w "${FLEET_MOVE_LOCK_S:-100}" "$lk"; then
    exec {lk}>&- {gate}>&-
    return 75
  fi
  # A prompt typed a moment ago may not show yet, on the screen or in the session's
  # file (its hook writes that): the mover would judge the pane idle. A typer leaves a line in it.
  if [[ -s $f ]]; then
    age=$(( $(date +%s) - $(stat -c %Y -- "$f" 2>/dev/null || echo 0) ))
    (( age < 0 || age >= FLEET_MOVE_SETTLE_S )) || sleep "$(( FLEET_MOVE_SETTLE_S - age ))"
  fi
  # Closed for what it runs: a tmux server or a session started in a move must not keep it.
  "$@" {lk}>&- {gate}>&-
  rc=$?
  exec {lk}>&- {gate}>&-
  return "$rc"
}
pane_moving() { # PANE: a mover holds it, or is about to
  local f=$FLEET_STATE/locks/gate-${1#%}
  [[ -e $f ]] || return 1
  ! ( { exec 9>>"$f"; } 2>/dev/null && flock -s -n 9 )
}
# launch.sh is starting the session in PANE, or the move that started it is not
# decided yet (a marker under 15 min old).
launching() { # PANE
  [[ -e $FLEET_STATE/launching/$1 && -n $(find "$FLEET_STATE/launching/$1" -maxdepth 0 -mmin -15 2>/dev/null) ]]
}

# Where a pane's session went: moved.tsv, "SERVER OLD NEW TIME" a line, oldest
# first, this tmux server's alone (another server hands the same ids out again).
# A successor that a failed move ended points back at the pane that stayed.
MOVED_F=$FLEET_STATE/moved.tsv
fleet_server() {
  local s
  s=$(t display-message -p '#{pid}.#{start_time}' 2>/dev/null) && [[ $s =~ ^[0-9]+\.[0-9]+$ ]] && printf '%s\n' "$s"
}
pane_moved() { # OLD NEW
  local srv
  [[ $1 =~ ^%[0-9]+$ && $2 =~ ^%[0-9]+$ && $1 != "$2" ]] || return 0
  srv=$(fleet_server) || return 0
  mkdir -p -- "$FLEET_STATE/locks" 2>/dev/null
  (
    flock -w 10 9 || exit 1
    { awk -F'\t' -v s="$srv" '$1 == s' "$MOVED_F" 2>/dev/null | tail -n 499
      printf '%s\t%s\t%s\t%s\n' "$srv" "$1" "$2" "$(date +%s)"; } >"$MOVED_F.$BASHPID" && mv -f -- "$MOVED_F.$BASHPID" "$MOVED_F"
  ) 9>>"$FLEET_STATE/locks/moved" ||
    flog ERROR "a pane's move could not be recorded: a message to its old number finds nobody" event=fleet.pane.move_not_recorded pane="$1" new_pane="$2"
}
# The orchestrator's record names a pane of this tmux server: it was written after the
# server started, so the id was not handed out again since. An older one counts while the
# session on record, no agent's, runs in that very pane on this server (he resumed there,
# or the clock was set back).
orch_rec_here() {
  local pane se at sid
  pane=$(orchestrator)
  [[ $pane =~ ^%[0-9]+$ ]] || return 1
  se=$(t display-message -p '#{start_time}' 2>/dev/null) && [[ $se =~ ^[0-9]+$ ]] || return 1
  at=$(stat -c %Y -- "$FLEET_STATE/orchestrator.pane" 2>/dev/null) || return 1
  (( at < se )) || return 0
  sid=$(cat -- "$FLEET_STATE/orchestrator.session" 2>/dev/null) && [[ -n $sid ]] || return 1
  ! grep -qxF -- "$sid" < <(cut -f4 "$REGISTRY" "${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}" 2>/dev/null) &&
    pane_runs "$pane" "$sid" && on_this_server "$sid" && session_alive "$sid"
}
# The pane TARGET means now: the orchestrator's by name, else the pane itself or
# where its session went since. One pass: each line is later than those before it.
# Nobody, when his record is older than this tmux server: its number may be a worker's now.
pane_of() { # TARGET
  local srv
  if orch_target "$1"; then ! orch_rec_here || orchestrator; return; fi
  if [[ ! -s $MOVED_F ]] || ! srv=$(fleet_server); then printf '%s\n' "$1"; return; fi
  awk -F'\t' -v s="$srv" -v p="$1" '$1 == s && $2 == p { p = $3 } END { print p }' "$MOVED_F"
}
orch_target() { [[ ${1,,} == orchestrator ]] || orch_name "$1"; } # TARGET
# Take part in the pane TARGET means: its move lock shared, on TAKEN_FD, and the pane
# in TAKEN_PANE, both sure until TAKEN_FD closes. Waits up to SECONDS for a move, or
# for the launch of a session there, and looks again who TARGET is after each wait.
# 1: no such pane; 73: the locks cannot be written; 75: still moving.
TAKEN_PANE="" TAKEN_FD=""
pane_take() { # TARGET SECONDS
  local end=$((SECONDS + $2)) left
  mkdir -p -- "$FLEET_STATE/locks" 2>/dev/null
  [[ -w $FLEET_STATE/locks ]] || return 73
  while :; do
    TAKEN_PANE=$(pane_of "$1") TAKEN_FD=""
    [[ $TAKEN_PANE =~ ^%[0-9]+$ ]] || return 1
    left=$((end - SECONDS))
    if ! move_share "$TAKEN_PANE" "$(( left > 0 ? left : 0 ))"; then
      :
    elif TAKEN_FD=$MOVE_FD && ! launching "$TAKEN_PANE" && [[ $(pane_of "$1") == "$TAKEN_PANE" ]]; then
      # tmux 3.4 answers for a gone pane with an empty field and exit 0: the id decides.
      [[ $(t display-message -p -t "$TAKEN_PANE" '#{pane_id}' 2>/dev/null) == "$TAKEN_PANE" ]] && return 0
      exec {TAKEN_FD}>&-
      TAKEN_FD=""
      return 1
    else
      exec {TAKEN_FD}>&-
      TAKEN_FD=""
    fi
    (( SECONDS < end )) || return 75
    sleep 0.5
  done
}

# Messages the fleet keeps until a pane can take them: one that outwaited a move, or
# whose sender was stopped while it waited. A file in outbox/ is written before the
# wait, locked by its sender for as long as that lives, and removed once the text is
# in the pane. A line of tabs says for whom (the target, --task, the tmux server, the
# agent's name; "-" where not known), then the text. FILE.pasted beside it: its paste
# began.
OUTBOX=$FLEET_STATE/outbox
# Try each kept message once, oldest first; one that fails holds back the later ones
# to the same target (of the same tmux server: another's %2 is someone else). The mover
# runs it as its move ends, the resume service each pass.
kept_flush() {
  local f target server
  local -A stuck=()
  compgen -G "$OUTBOX/*.msg*" >/dev/null || compgen -G "$OUTBOX/unsure/*" >/dev/null || compgen -G "$OUTBOX/.new-*" >/dev/null || return 0
  (
    flock -n 9 || exit 0
    # What a sender stopped while it wrote left behind, and what was set aside long ago.
    find "$OUTBOX" -maxdepth 1 -type f -name '.new-*' -mtime +0 -delete 2>/dev/null
    find "$OUTBOX/unsure" -maxdepth 1 -type f -mtime +30 -delete 2>/dev/null
    for f in "$OUTBOX"/*.msg.pasted; do [[ -e ${f%.pasted} ]] || rm -f -- "${f:?}"; done
    for f in "$OUTBOX"/*.msg; do
      { IFS=$'\t' read -r target _ server _ <"$f"; } 2>/dev/null || continue
      target+=" $server"
      [[ -z ${stuck[$target]:-} ]] || continue
      bash "${BASH_SOURCE[0]%/*}/send.sh" --kept "$f" >/dev/null 2>&1 </dev/null 9>&- || stuck[$target]=1
    done
  ) 9>>"$OUTBOX/.lock"
}
# The Remote Control menu's footer, a whole line: "Enter to select · Esc to
# continue" up to 2.1.316, "↑/↓ to navigate · enter to select · esc to close"
# in 2.1.352 (2.1.341 put key hints in lower case).
RC_FOOT_RE='^[[:space:]]*(↑/↓ to navigate · )?[Ee]nter to select · [Ee]sc to (continue|close)[[:space:]]*$'
RC_PICK_RE='❯[[:space:]]+Continue'
# rc_menu SCREEN: the Remote Control menu stands where the input box was, its
# footer one of the last 4 lines that are not blank; a transcript or a box that
# quotes the footer is no menu. RC_CONTINUE is 1 when its ❯ is on Continue.
rc_menu() {
  local l foot=0
  RC_CONTINUE=0
  has_input_box "$1" && return 1
  nonblank_tail 4 "$SCR_PLAIN"
  for l in "${NEAR[@]}"; do
    [[ $l =~ $RC_FOOT_RE ]] && foot=1
    [[ $l =~ $RC_PICK_RE ]] && RC_CONTINUE=1
  done
  ((foot))
}
rc_settled() { # the connect line, or the menu shown when it is already on
  local l
  rc_menu "$1" && return 0
  screen_parse "$1"
  nonblank_tail 4 "$ABOVE"
  for l in "${NEAR[@]}"; do [[ $l == *'/remote-control is active'* ]] && { idle_empty "$1"; return; }; done
  return 1
}

# Type TEXT into PANE's empty box (type_exactly) and press Enter. Run it under
# pane_locked.
type_enter() { type_exactly "$1" "$2" && t send-keys -t "$1" Enter; } # PANE TEXT

# Turn Remote Control on in PANE, idle at an empty prompt, and wait for it to
# settle: the connect line, or (already on) its menu, answered with Continue.
# Fails, having typed nothing more, when the pane is not idle at an empty
# prompt or the command never settles.
remote_control() { pane_locked "$1" remote_control_now "$1"; } # PANE
remote_control_now() { # PANE
  local p=$1 s
  s=$(screen "$p")
  idle_empty "$s" || return 1
  type_exactly "$p" "/remote-control" || return 1
  t send-keys -t "$p" Enter
  if ! wait_for "$p" "$(capped "${FLEET_RC_WAIT:-20}")" rc_settled; then
    # Its Enter never took (a session still starting): the command is backed
    # out, so the brief that follows is not sent with it.
    [[ $(input_text "$(screen "$p")") == "/remote-control" ]] && t send-keys -t "$p" -N 15 BSpace
    return 1
  fi
  s=$(screen "$p")
  if rc_menu "$s"; then
    # Continue is preselected the first time the menu shows; Esc also closes it.
    if ((RC_CONTINUE)); then t send-keys -t "$p" Enter; else t send-keys -t "$p" Escape; fi
    wait_for "$p" "$(capped 10)" idle_empty || return 1
  fi
}

# Put FILE's text in PANE's input box (a bracketed paste, so newlines do not
# submit) and submit it once it shows there. Once the box has emptied the text
# was sent, so it is never pasted again; while it still holds it (a pasted
# block shows as "[Pasted text #1 +30 lines]", and an Enter right after a paste
# can be lost), Enter is pressed again, three times in all. Never sends Escape,
# which would cancel a turn that started. Every wait stops at DELIVER_DEADLINE.
# Prints started, blocked-by-limit, login-expired or not-delivered.
deliver() { pane_locked "$1" deliver_brief "$@" || echo not-delivered; } # PANE FILE
deliver_brief() { # PANE FILE
  local p=$1 file=$2 s try tp from=0
  s=$(screen "$p")
  if busy "$s"; then echo started; return 0; fi
  sent_mark "$p"
  tp=$SENT_TP from=$SENT_FROM
  if [[ -z $(input_text "$s") ]]; then
    for _ in 1 2 3; do
      wait_for "$p" "$(capped 10)" idle_empty || continue
      pane_paste "$p" <"$file" || continue
      # A paste not yet drawn gets at least 3 s before another, whatever the deadline.
      wait_for "$p" "$(capped 10 3)" holds_input && break
    done
    holds_input "$(screen "$p")" || { echo not-delivered; return 0; }
  fi
  for try in 1 2 3; do
    if (( try > 1 )); then
      # The wait that ended and the log line after it took time, under load a lot:
      # the turn may have started or the box emptied meanwhile, and Enter pressed
      # on that stale reading submits an empty line (or lands in a running turn).
      s=$(screen "$p")
      emptied "$s" && { await_turn "$p" "$file" "$tp" "$from"; return 0; }
    fi
    t send-keys -t "$p" Enter
    if ! wait_for "$p" "$(capped "${FLEET_START_WAIT:-10}")" sent_or_started; then
      flog WARN "the brief is still in the prompt after Enter; pressing it again" event=fleet.brief.enter_again pane="$p" try="$try" box="$(input_text "$(screen "$p")" | cut -c1-60)"
      continue
    fi
    s=$(screen "$p")
    ! busy "$s" && holds_input "$s" && continue
    await_turn "$p" "$file" "$tp" "$from"
    return 0
  done
  # The last Enter may have landed while the last wait ran out.
  emptied "$(screen "$p")" && { await_turn "$p" "$file" "$tp" "$from"; return 0; }
  echo not-delivered
}
emptied() { busy "$1" || { has_input_box "$1" && [[ -z $(input_text "$1") ]]; }; } # SCREEN: a turn runs, or the box emptied
# The brief in FILE is sent: wait for its turn, the limit or an expired login,
# without touching the pane. The session's transcript TP, past its first FROM
# bytes, says how the prompt was answered once it holds an answer
# (prompt_answer); until then the screen does, less FILE's own echo. An
# expired login (sent_login) marks the pane's folder where it is known.
await_turn() { # PANE FILE TP FROM
  local s
  AT_TP=${3:-} AT_FROM=${4:-0} AT_ECHO=""
  # The echo of what was pasted, which is not FILE's text where that had to be cleaned.
  if [[ -f ${2:-} ]] && plain_text "pane=$1" <"$2"; then squash "$PLAIN"; AT_ECHO=$SQUASHED; fi
  if wait_for "$1" "$(capped "${FLEET_TURN_WAIT:-60}")" turn_or_answer; then
    s=$(screen "$1")
    if sent_login "$1" "$s" "$AT_ECHO" "$AT_TP" "$AT_FROM"; then echo login-expired
    # S is the screen from before the wait: a limit that shows during it still
    # reads started here (launch.sh says blocked-by-limit); fresh-now and the
    # resume service only log deliver's word, so nothing acts on the difference.
    elif busy "$s" || [[ $(prompt_answer "$AT_TP" "$AT_FROM") == answered ]]; then echo started
    else echo blocked-by-limit; fi
  else
    echo not-delivered
  fi
}
turn_or_answer() { started "$1" || prompt_answer "$AT_TP" "$AT_FROM" >/dev/null || login_line "$1" "$AT_ECHO" >/dev/null; } # SCREEN
# Where PANE's session transcript stands before a prompt is sent: SENT_TP (empty
# when none is known) and SENT_FROM, its size, so only what is written after
# it answers the prompt (sent_login).
sent_mark() { # PANE
  SENT_TP=$(pane_transcript "$1") && SENT_FROM=$(stat -c %s -- "$SENT_TP" 2>/dev/null) || SENT_TP="" SENT_FROM=0
}
# Seconds a deliver, or the resume service's continue, waits on a sent prompt
# for the transcript's first answer (sent_login), into SENT_ANSWER_WAIT:
# FLEET_SENT_ANSWER_WAIT, else 1.5. Measured on 984 of AJ's turns (12-15):
# every expired login's record landed 0.10-0.47 s after the prompt and every
# limit's within 0.93 s (two 78 s API retries aside), while a working turn's
# first record lands at a median 2.36 s (p90 10.7 s), so a longer wait only
# holds up turns that are fine. launch.sh keeps FLEET_LIMIT_WAIT. A value that
# is not a plain decimal (2, 1.5, .25) waits 1.5 s, with a WARN naming it:
# usec_of would read it as no wait, and a spinning login would go unseen.
sent_answer_wait() {
  SENT_ANSWER_WAIT=${FLEET_SENT_ANSWER_WAIT:-1.5}
  [[ $SENT_ANSWER_WAIT =~ ^([0-9]{1,9}(\.[0-9]{0,6})?|\.[0-9]{1,6})$ ]] && return 0
  flog WARN "FLEET_SENT_ANSWER_WAIT is not a plain number of seconds; waiting 1.5" event=fleet.settings.number_refused value="$SENT_ANSWER_WAIT"
  SENT_ANSWER_WAIT=1.5
}
# Whether an expired login answered the prompt just sent to PANE, which showed
# SCREEN once it was sent (ECHO: the prompt's text, squashed; TP FROM: the
# session transcript and its size before the send, sent_mark). A turn shows
# before its answer, an expired login's too: with a transcript, it first waits
# up to sent_answer_wait's seconds for that answer (await_answer), then decides by it
# (login_answered), or by the screen now when none came. An expired login
# marks the pane's folder (mark_login_expired) where it is known: the orchestrator's, or a
# registered pane's. For deliver (await_turn) and the resume service's
# continue alike.
sent_login() { # PANE SCREEN ECHO TP FROM
  local s=$2
  if [[ -n $4 ]]; then
    sent_answer_wait
    await_answer "$1" "$4" "$5" "$SENT_ANSWER_WAIT" || :
    prompt_answer "$4" "$5" >/dev/null || s=$(screen "$1")
  fi
  login_answered "$s" "$3" "$4" "$5" || return 1
  if [[ $1 == "$(orchestrator)" ]]; then mark_login_expired "$(heph_config)"
  elif registered "$1"; then mark_login_expired "$(pane_config "$1")"
  else flog WARN "an expired login answered a pane the fleet does not know; no folder marked" event=fleet.login.pane_unknown pane="$1"; fi
  return 0
}
# Wait up to WAIT s (FLEET_LIMIT_WAIT, 3, when not given) for the first answer
# to the prompt written to session transcript TP after its first FROM bytes: a
# limit on PANE's screen, or the transcript's first assistant record
# (prompt_answer). A limit and an expired login spin first, then answer within
# 1 s (see sent_answer_wait); a turn still thinking past the wait is neither.
# For launch.sh and sent_login alike; fails when nothing answered.
await_answer() { # PANE TP FROM [WAIT]
  AT_TP=$2 AT_FROM=$3
  wait_for "$1" "$(capped "${4:-${FLEET_LIMIT_WAIT:-3}}")" first_answer
}
first_answer() { limit_line "$1" >/dev/null || prompt_answer "$AT_TP" "$AT_FROM" >/dev/null; } # SCREEN
# How session transcript TP answered the prompt written after its first FROM
# bytes (0: the whole file), from the first assistant record there: login
# (Claude Code's synthetic API error naming /login, LOGIN_RE), error (any other
# API error, a limit's among them) or answered. Fails while there is none.
prompt_answer() { # TP [FROM]
  local rec
  [[ -n $1 && -f $1 ]] || return 1
  rec=$(tail -c "+$((${2:-0} + 1))" -- "$1" 2>/dev/null | jq -cR 'fromjson? | select(.type == "assistant")' 2>/dev/null | head -1)
  [[ -n $rec ]] || return 1
  jq -r --arg re "$LOGIN_RE" 'if .isApiErrorMessage != true then "answered"
    elif ([.message.content[]? | .text? // empty] | join(" ") | test($re)) then "login" else "error" end' <<<"$rec" 2>/dev/null
}
# When the newest API answer in session transcript TP that had ended by AT came, in epoch seconds; 0 with
# none. An answer is several records of one message id, and ends with its last; an API error, or words Claude
# Code wrote itself, are none. Read from the end, and no further than that answer. Fails when nothing reads,
# when an answer's time does not, or when it found none and did not reach the start (FLEET_TAC_S seconds).
answer_by() { # TP AT
  local got="" rc=""
  [[ -f $1 && -r $1 ]] || return 1
  { read -r got; read -r rc; } < <(timeout "${FLEET_TAC_S:-5}" tac -- "$1" 2>/dev/null | jq -nRr --argjson at "$2" '
    label $found | foreach ((inputs | (fromjson? // empty) | objects), null) as $r ({reads: false, id: null, at: null};
      if $r == null then .
      else .reads = true
        | if $r.type == "assistant" and $r.isApiErrorMessage != true and ($r.message | type) == "object"
            and $r.message.model != "<synthetic>" and ($r.message.id // $r.uuid) != .id
          then .id = ($r.message.id // $r.uuid)
            | .at = ($r.timestamp | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601 | if . <= $at then . else null end)
          else . end
      end;
      if .at then (.at, break $found) elif $r == null and .reads then 0 else empty end)' 2>/dev/null; echo "${PIPESTATUS[0]}")
  [[ -n $rc ]] && (( got || ! rc )) && echo "$got"
}
# Whether the wall (its fleet.json on stdin) shows session SID's answer of AT under another account than its
# card's: after a /login the card names the old one until the next prompt. SID's own file says which, and only
# the wall that the answer arrived: one that stopped reading the files shows none, however new they are.
answer_moved() { # SID AT
  cat -- - "$KLEPSYDRA_DIR"/accounts/*/"$1".json 2>/dev/null | jq -en --argjson at "$2" '
    def new: select((.observed_at | type) == "number" and .observed_at >= $at) | .label // empty;
    input as $wall | [inputs | objects | new] as $own | any($wall.usage[]? | new; IN($own[]))' >/dev/null 2>&1
}
# Whether an expired login answered the prompt a pane showing SCREEN was sent,
# for launch.sh and sent_login alike: the transcript's answer (prompt_answer TP
# FROM) once there is one, else the screen (login_screen), less the prompt's
# ECHO (echo_of its text).
login_answered() { # SCREEN ECHO TP [FROM]
  local a
  if a=$(prompt_answer "$3" "${4:-0}"); then [[ $a == login ]]; return; fi
  login_screen "$1" "$2"
}
# The transcript of the session in pane PANE: its live session's (klepsydra's
# fleet file), else its registry row's; the orchestrator's where his card says.
pane_transcript() { # PANE
  local sid orch
  orch=$(orchestrator)
  sid=$(live_session "$1") || sid=$(reg_field "$1" 4)
  [[ -z $sid && $1 == "$orch" ]] && sid=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
  [[ $sid =~ ^[0-9A-Za-z-]+$ ]] || return 1
  if [[ $1 == "$orch" ]]; then orch_transcript "$sid"; else transcript "$sid"; fi | grep -m1 .
}
# Input is no longer unsent in the box: a turn is running, the box emptied,
# or no box shows and a limit banner took its place (a limit banner above an
# input box that still holds text is a prior limit, not a sent prompt).
sent_or_started() {
  busy "$1" && return 0
  if has_input_box "$1"; then [[ -z $(input_text "$1") ]]; else limit_line "$1" >/dev/null; fi
}

# Paste inbox file FILE into PANE and send it, only while the box is empty and
# no turn runs, right before the paste; it is sent only when the box then
# holds the message alone (its text, or a paste's placeholder), never with a
# line AJ began meanwhile. Claude Code shows a paste over 800 characters, or
# with more than two newlines, as "[Pasted text #N]" ("... +M lines]", "+1 line]", when it
# has newlines). Prints sent, not-pasted, mixed (pasted beside a line AJ
# began: left in the box unsent, since taking it back out by keystrokes could
# take his characters with it), queued (with ANY: Claude Code's "Press up to edit
# queued messages" line shows and the box no longer holds the message: it took
# it into its queue) or held (still in the box after three Enters, or no
# longer the message alone: a dialog stands in its place, or AJ began a line).
# A pane that closes after the Enter (/exit) counts as sent.
# With ANY, a running turn is no bar (Claude Code queues a message sent during
# one), and it is sent once the box has emptied; a pane stopped at a usage
# limit gets nothing (limited).
# It holds the pane's typing lock (pane_locked): a delivery that cannot have it
# in FLEET_SEND_WAIT s, or whose lock file cannot be opened, gets not-pasted.
inbox_deliver() { # PANE FILE [any]
  local out
  out=$(pane_locked "$1" deliver_now "$@")
  echo "${out:-not-pasted}"
}
# The box holds the message TEXT alone: its text (both sides lose their whitespace, since a
# long line wraps), or the placeholder a paste of it shows, with its own count of line breaks
# (the last ones counted or not). Another count is a paste of AJ's own.
msg_in_box() { # SCREEN TEXT
  local box n bytes
  has_input_box "$1" || return 1
  box=$(input_text "$1")
  if [[ $box =~ ^\[Pasted\ text\ \#[0-9]+(\ \+([0-9]+)\ lines?)?\]$ ]]; then
    n=${BASH_REMATCH[2]:-0}
    # Bytes: at least the characters Claude Code counts. $(...) drops the last line breaks.
    bytes=$(printf '%s' "$2" | wc -c)
    if (( n > 0 || bytes > 800 )); then
      (( n == $(printf '%s' "$2" | tr -cd '\n' | wc -c) )) && return
      (( n == $(printf '%s' "$(printf '%s' "$2")" | tr -cd '\n' | wc -c) )) && return
    fi
  fi
  [[ ${box//[[:space:]]/} == "${2//[[:space:]]/}" ]]
}
# Claude Code's note that it queued a message sent during a turn: among the
# last lines of the screen, with the box empty or holding the note itself (a
# transcript that quotes it, or AJ's typing beside it, is no queue).
queued_line() {
  local box
  [[ $(plain <<<"$1" | grep -v '^[[:space:]]*$' | tail -10) == *'Press up to edit queued messages'* ]] || return 1
  box=$(input_text "$1")
  [[ -z $box || $box == *'Press up to edit queued messages'* ]]
}
# What PANE shows after the Enter on TEXT: sent when GONE holds, or the pane has
# closed after an /exit (the only message whose delivery ends the pane); queued
# (with ANY) when Claude Code's queue line shows and the box no longer holds
# TEXT; else nothing.
took_enter() { # PANE TEXT GONE ANY
  local s
  if [[ $(t display-message -p -t "$1" '#{pane_id}' 2>/dev/null) != "$1" ]]; then
    [[ ${2//[[:space:]]/} == /exit ]] && { echo sent; return; }
    return 1
  fi
  s=$(screen "$1")
  "$3" "$s" && { echo sent; return; }
  if [[ $4 == any ]] && queued_line "$s" && ! msg_in_box "$s" "$2"; then echo queued; return; fi
  return 1
}
deliver_now() { # PANE FILE [any]
  local p=$1 file=$2 text shown now gone=sent_or_started s r try
  if [[ ${3:-} == any ]]; then
    # Read under the lock: a pane stopped at a limit is the resume service's.
    s=$(screen "$p")
    pane_limited "$p" "$s" >/dev/null && { echo limited; return; }
    box_empty "$s" || { echo not-pasted; return; }
    gone=box_empty
  else
    idle_empty "$(screen "$p")" || { echo not-pasted; return; }
  fi
  pane_paste "$p" <"$file" || { echo not-pasted; return; }
  text=$PLAIN # as it was pasted
  wait_for "$p" 5 holds_input || { echo not-pasted; return; }
  s=$(screen "$p")
  msg_in_box "$s" "$text" || { echo mixed; return; }
  shown=$(input_text "$s")
  for try in 1 2 3; do
    # Re-check right before retrying: the pane may have emptied while
    # msg_in_box ran, and a second Enter there sends an empty line.
    if (( try > 1 )); then
      r=$(took_enter "$p" "$text" "$gone" "${3:-}") && { echo "$r"; return; }
    fi
    t send-keys -t "$p" Enter
    r=$(wait_took "$p" "${FLEET_START_WAIT:-10}" "$text" "$gone" "${3:-}") && { echo "$r"; return; }
    # Enter again only on the message itself: a dialog may stand where the box
    # was (an Enter would answer it), or AJ may have begun a line or pasted
    # (a placeholder with another number).
    s=$(screen "$p")
    msg_in_box "$s" "$text" || break
    now=$(input_text "$s")
    [[ ${now//[[:space:]]/} == "${shown//[[:space:]]/}" ]] || break
  done
  r=$(took_enter "$p" "$text" "$gone" "${3:-}") && { echo "$r"; return; }
  echo held
}
# took_enter, polled up to SECONDS.
wait_took() { poll_until "$2" took_once "$1" "$3" "$4" "$5"; } # PANE SECONDS TEXT GONE ANY
took_once() { # PANE TEXT GONE ANY: took_enter's answer, printed only once it has one
  local r
  r=$(took_enter "$@") || return 1
  echo "$r"
}

# The newest (or oldest) path in a `find -printf '%T@ %p\n'` listing on stdin,
# read in one pass: sort | head closed sort's pipe early once the listing
# outgrew a pipe buffer, and the journal logged "sort: write error".
pick_file() { # newest|oldest
  awk -v old="$([[ $1 == oldest ]] && echo 1)" '{ t = $1 + 0; p = substr($0, index($0, " ") + 1) }
    f == "" || (old ? t < m || (t == m && p < f) : t > m || (t == m && p > f)) { m = t; f = p }
    END { if (f == "") exit 1; print f }'
}

# klepsydra's newest Claude usage reading (one file per session under
# accounts/<id>/): the account AJ is on. agy's, Copilot's and the API's folders
# are other engines', and `fleet accounts` rewrites Copilot's on every keepalive
# pass, so they never name it (#849).
newest_reading() {
  find "$KLEPSYDRA_DIR/accounts" -mindepth 2 -maxdepth 2 -name '*.json' \
    ! -path '*/accounts/agy-*/*' ! -path '*/accounts/copilot-*/*' ! -path '*/accounts/api-*/*' \
    -printf '%T@ %p\n' 2>/dev/null | pick_file newest
}

# The registry, panes.tsv: pane, name, brief, then (from launch.sh) session id,
# working folder and Claude Code config folder (its account).
REGISTRY=${REGISTRY:-$FLEET_STATE/panes.tsv}
registered() { awk -F'\t' -v p="$1" '$1 == p { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null; }
reg_field() { awk -F'\t' -v p="$1" -v n="$2" '$1 == p { print $n; exit }' "$REGISTRY" 2>/dev/null; }
orchestrator() { cat "$FLEET_STATE/orchestrator.pane" 2>/dev/null; }
# NAME is one of the orchestrator's, any case: heph, the name the hooks take for
# him, or a face's name, which launch.sh starts as heph.
orch_name() { case ${1,,} in "$FLEET_ORCH_NAME" | athena | hephaestus) return 0 ;; esac; return 1; } # NAME

# The fleet's own senders (fleet schedule, keepalive) hold for a rotation of
# the orchestrator on record while its move waits for quiet:
# orchestrator.rotate names the session orchestrator.session holds, with HOLD
# "hold" (its fourth field, which only the resume service writes), while this
# stint (from HOLD_AT, the fifth) and the rotation's earlier ones (HELD, the
# seventh) add up to under ROTATE_HOLD_S. Each sender decides under .schedule-tick.lock, which a
# move holds throughout: their periodic sends never keep his quiet from
# elapsing (AJ's words, a worker's report or a CI alert still count, each
# once), and the move finds his pane as it left it. The hold ends when the move
# lands (a new session on record), when it gives up (HOLD "gave-up"), when work
# other than quiet holds it, and at the latest once this stint and the
# rotation's earlier ones (HELD, the seventh field) add up to
# ROTATE_HOLD_S, even with the service stopped.
ROTATE_HOLD_S=3600
rotation_hold() {
  local sid at hold hat held osid d
  { IFS=$'\t' read -r sid _ at hold hat _ held _ <"$FLEET_STATE/orchestrator.rotate"; } 2>/dev/null || return 1
  [[ $hold == hold ]] || return 1
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null || return 1
  [[ $hat =~ ^[0-9]{1,12}$ ]] && at=$hat # timed from when the hold was taken
  [[ -n $sid && $sid == "$osid" && $at =~ ^[0-9]{1,12}$ ]] || return 1
  # A mark dated ahead (a clock stepped back) holds nothing.
  d=$(( ${FLEET_NOW:-$(date +%s)} - 10#$at ))
  [[ $held =~ ^[0-9]{1,12}$ ]] || held=0
  (( d >= -60 && d + 10#$held < ROTATE_HOLD_S ))
}

# Windows interop, which opening a terminal tab needs (fleet recover from a
# unit): a unit has no WSL_INTEROP, so init's own socket (it lives as long as
# the distro) is used. Fails with INTEROP_WHY set. tmux-watch and keepalive.
# shellcheck disable=SC2034 # INTEROP_WHY is for the caller
fleet_interop() {
  [[ -n ${WSL_INTEROP:-} && -S $WSL_INTEROP ]] || { [[ -S ${FLEET_INIT_INTEROP:-/run/WSL/1_interop} ]] && export WSL_INTEROP=${FLEET_INIT_INTEROP:-/run/WSL/1_interop}; }
  [[ ${WSL_DISTRO_NAME:-} =~ ^[A-Za-z0-9._-]{1,64}$ ]] || { INTEROP_WHY="the service has no WSL_DISTRO_NAME (fleet install sets it)"; return 1; }
  # shellcheck disable=SC2086 # the probe is a command line
  timeout 20 ${FLEET_INTEROP_PROBE:-cmd.exe /c exit 0} </dev/null >/dev/null 2>&1 || { INTEROP_WHY="Windows interop did not answer (WSL_INTEROP=${WSL_INTEROP:-none})"; return 1; }
}
# Reports `fleet done` sent: time, name, pane, send result (pending while the
# send runs, then sent, queued, delivered, acked or why not), and optional
# escaped report text in column 5; `fleet close` removes them. Every write goes
# through the registry lock (with_registry) and keeps mode 0600.
# shellcheck disable=SC2034 # read by done.sh, close.sh, inbox.sh and doctor.sh
DONE_REPORTS=${FLEET_DONE_REPORTS:-$FLEET_STATE/done-reports.tsv}
dr_escape() { # TEXT -> single-line TSV-safe string
  local rep=$1
  rep=${rep//\\/\\\\}
  rep=${rep//$'\n'/\\n}
  rep=${rep//$'\r'/}
  rep=${rep//$'\t'/\\t}
  printf '%s' "$rep"
}
_dr_rewrite() { # stdin: AWK program
  local tmp prog
  [[ -e $DONE_REPORTS ]] || return 0
  prog=$(cat)
  tmp=$(mktemp "$DONE_REPORTS.XXXXXX") || return 1
  if awk -F'\t' -v OFS='\t' "$prog" "$DONE_REPORTS" >"$tmp"; then
    chmod 0600 "$tmp" 2>/dev/null || true
    if mv -f -- "$tmp" "$DONE_REPORTS"; then
      return 0
    fi
  fi
  rm -f -- "${tmp:?}"
  return 1
}
dr_append() { # AT NAME PANE RESULT [REPORT]
  local rep
  mkdir -p -- "$(dirname "$DONE_REPORTS")"
  if [[ ! -e $DONE_REPORTS ]]; then
    ( umask 077 && touch "$DONE_REPORTS" )
  fi
  chmod 0600 "$DONE_REPORTS" 2>/dev/null || true
  if (( $# >= 5 )); then
    rep=$(dr_escape "$5")
    printf '%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$rep" >>"$DONE_REPORTS"
  else
    printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >>"$DONE_REPORTS"
  fi
}
dr_set() { # AT NAME RESULT: update the pending (or undelivered) row for AT and NAME
  DR_AT=$1 DR_NAME=$2 DR_RES=$3 _dr_rewrite <<'AWK'
    BEGIN { a = ENVIRON["DR_AT"]; n = ENVIRON["DR_NAME"]; r = ENVIRON["DR_RES"] }
    { lines[NR] = $0; f1[NR] = $1; f2[NR] = $2; f4[NR] = $4 }
    END {
      pick = 0
      for (i = 1; i <= NR; i++) {
        if (f1[i] == a && f2[i] "" == n "" && f4[i] == "pending") { pick = i; break }
      }
      if (!pick) {
        for (i = NR; i >= 1; i--) {
          if (f1[i] == a && f2[i] "" == n "" && f4[i] != "sent" && f4[i] != "queued" && f4[i] != "delivered" && f4[i] != "acked") { pick = i; break }
        }
      }
      if (!pick) {
        for (i = 1; i <= NR; i++) {
          if (f1[i] == a && f2[i] "" == n "") { pick = i; break }
        }
      }
      for (i = 1; i <= NR; i++) {
        if (i == pick) {
          $0 = lines[i]
          $4 = r
          print
        } else {
          print lines[i]
        }
      }
    }
AWK
}
dr_deliver_row() { # AT NAME OLD_RESULT REPORT NEW_RESULT
  local rep
  rep=$(dr_escape "$4")
  DR_AT=$1 DR_NAME=$2 DR_OLD=$3 DR_REP=$rep DR_NEW=$5 _dr_rewrite <<'AWK'
    BEGIN {
      a = ENVIRON["DR_AT"]; n = ENVIRON["DR_NAME"]
      old = ENVIRON["DR_OLD"]; rep = ENVIRON["DR_REP"]; r = ENVIRON["DR_NEW"]
      d = 0
    }
    $1 == a && $2 "" == n "" && $4 "" == old "" && (rep == "" || $5 "" == rep "") && !d {
      $4 = r
      d = 1
    }
    { print }
    END { if (!d) exit 2 }
AWK
}
dr_mark_delivered() { # NAME REPORT [AT]
  local rep
  rep=$(dr_escape "$2")
  DR_NAME=$1 DR_REP=$rep DR_AT=${3:-0} _dr_rewrite <<'AWK'
    BEGIN { n = ENVIRON["DR_NAME"]; rep = ENVIRON["DR_REP"]; at = ENVIRON["DR_AT"] + 0 }
    $2 "" == n "" && $4 != "sent" && $4 != "queued" && $4 != "delivered" && $4 != "acked" && $4 != "kept" &&
      ($4 != "pending" || (at > 0 && $1 + 0 < at)) && $5 "" == rep "" { $4 = "delivered" }
    { print }
AWK
}
dr_drop() { # NAME [PANE]: forget its reports (for PANE when given)
  DR_NAME=$1 DR_PANE=${2:-} _dr_rewrite <<'AWK'
    BEGIN { n = ENVIRON["DR_NAME"]; p = ENVIRON["DR_PANE"] }
    p != "" ? ($2 "" != n "" || $3 "" != p "") : ($2 "" != n "")
AWK
}
dr_ack() { # TARGET [--all or NAME] [NOW]
  local target=$1 now=${2:-$(date +%s)} count_file count
  [[ -f $DONE_REPORTS ]] || return 1
  count_file=$(mktemp "$DONE_REPORTS.cnt.XXXXXX") || return 1
  if ! DR_TARGET=$target DR_NOW=$now DR_CF=$count_file _dr_rewrite <<'AWK'; then
    BEGIN { target = ENVIRON["DR_TARGET"]; now = ENVIRON["DR_NOW"] + 0; cf = ENVIRON["DR_CF"]; c = 0 }
    $1 ~ /^[0-9]+$/ && (target == "--all" || $2 "" == target "") &&
      $4 != "sent" && $4 != "queued" && $4 != "delivered" && $4 != "acked" && $4 != "kept" &&
      ($4 != "pending" || (now - $1) > 300) {
      $4 = "acked"
      c++
    }
    { print }
    END { print c > cf; close(cf) }
AWK
    rm -f -- "${count_file:?}"
    return 1
  fi
  count=$(cat "$count_file" 2>/dev/null)
  rm -f -- "${count_file:?}"
  [[ $count =~ ^[0-9]+$ ]] && (( count > 0 )) || return 1
  echo "$count"
}
# The briefing's queue file (not FLEET_QUEUE: ci_watch.py reads that name as needs-you.md).
FLEET_QUEUE_MD=${FLEET_QUEUE_MD:-$FLEET_BRIEFING/queue.md}
# awk's lane(LINE): a "## " heading's name in lower case, less a count or a remark in brackets
# after it, as the board reads it (jobfile.rs lane, #1174): "## Next (3)" is next.
QUEUE_LANE_AWK='function lane(h) {
  sub(/^##[[:space:]]*/, "", h); sub(/[[:space:]]+$/, "", h); sub(/[[:space:]]*\([^(]*\)$/, "", h)
  return tolower(h) }'
# Put a line for an agent's undelivered report in the queue file, at the end of
# its Running now section. RESULT says where the text stands: on mixed or held
# it still sits in the orchestrator's box, so it is not sent again. The file is
# read, changed and put back whole under a lock (workers finish together when
# the orchestrator's pane is at a limit), by renaming a finished copy over it,
# so a failure leaves the file as it was. Fails, touching nothing, when there is
# no Running now heading.
queue_note() { # NAME RESULT REPORT
  [[ -w $FLEET_QUEUE_MD ]] || return 1
  ( flock -w 30 9 || exit 1; queue_note_now "$@" ) 9>>"$FLEET_STATE/.queue.lock"
}
queue_note_now() {
  local line tmp
  case $2 in
    mixed | held) line="its text is still in the orchestrator's box; do not send it again" ;;
    limited) line="the orchestrator's pane is at a usage limit; send it after the reset" ;;
    *) line="the orchestrator did not get it" ;;
  esac
  local rep=${3//$'\n'/ }
  line="- 📋 **$1 (fleet done, report not delivered: $2):** $rep ($line.) $(date '+%a %m-%d %H:%M')"
  tmp=$(mktemp "$FLEET_QUEUE_MD.XXXXXX") || return 1
  # Before the section's trailing blank lines.
  QLINE=$line awk "$QUEUE_LANE_AWK"'
    BEGIN { line = ENVIRON["QLINE"] }
    /^## / {
      if (run && !put) { print line; put = 1 }
      printf "%s", blank; blank = ""
      run = (lane($0) == "running now"); print; next
    }
    run && /^[[:space:]]*$/ { blank = blank $0 "\n"; next }
    { printf "%s", blank; blank = ""; print }
    END { if (run && !put) { print line; put = 1 } printf "%s", blank }' "$FLEET_QUEUE_MD" >"$tmp"
  if grep -qF -- "$line" "$tmp" && chmod --reference="$FLEET_QUEUE_MD" "$tmp" 2>/dev/null; then
    mv -f -- "$tmp" "$FLEET_QUEUE_MD" && return 0
  fi
  rm -f -- "${tmp:?}"
  return 1
}
# The config folder PANE's session runs on: the orchestrator's own (heph_config) for the
# orchestrator's pane when no row names it, else its row's (pane_config).
pane_folder() { # PANE
  if [[ $1 == "$(orchestrator)" ]] && ! registered "$1"; then heph_config; else pane_config "$1"; fi
}
# --- the orchestrator's state file, which a new one reads first (klepsydra#451) ---
# ORCHESTRATOR.md is the file, and HEPH.md, its name before, a link to it. `fleet install` moves it
# (orch_file_move); until then, and when a save through the old name has left two files, every reader
# takes what is there. FLEET_HEPH names another file in place of both, and nothing is moved then.
ORCH_FILE=$FLEET_STATE/ORCHESTRATOR.md ORCH_FILE_OLD=$FLEET_STATE/HEPH.md
# What stands at the two names: moved (a file and the link to it), unmoved (the old name only), unlinked
# (the new name only: a new machine, or a move stopped halfway), both (two files), none, gone (the link
# without its file), set (FLEET_HEPH), or odd (a folder, or a link to somewhere else).
orch_file_state() {
  local new=$ORCH_FILE old=$ORCH_FILE_OLD
  if [[ -n ${FLEET_HEPH:-} ]]; then echo set
  elif [[ -L $new || ( -e $new && ! -f $new ) ]]; then echo odd
  elif [[ -L $old ]]; then
    if [[ $(readlink -m -- "$old") != "$(readlink -m -- "$new")" ]]; then echo odd
    elif [[ -f $new ]]; then echo moved
    else echo gone; fi
  elif [[ -e $old && ! -f $old ]]; then echo odd
  elif [[ -f $new && -f $old ]]; then echo both
  elif [[ -f $new ]]; then echo unlinked
  elif [[ -f $old ]]; then echo unmoved
  else echo none; fi
}
# The file to read, or both when two differ: none is chosen. One a line; fleet/orch_file.py is the same rule.
orch_files() {
  if [[ -n ${FLEET_HEPH:-} ]]; then printf '%s\n' "$FLEET_HEPH"
  elif [[ -f $ORCH_FILE ]]; then
    printf '%s\n' "$ORCH_FILE"
    [[ ! -f $ORCH_FILE_OLD || $ORCH_FILE_OLD -ef $ORCH_FILE ]] || printf '%s\n' "$ORCH_FILE_OLD"
  elif [[ -f $ORCH_FILE_OLD ]]; then printf '%s\n' "$ORCH_FILE_OLD"
  else printf '%s\n' "$ORCH_FILE"; fi
}
# The name a message says: the first of those, without its folder.
orch_file_name() { local f; read -r f < <(orch_files); printf '%s' "${f##*/}"; }
# The one place the file moves, for `fleet install`. Each step stands on what is there now and replaces
# nothing, so a run after one that was stopped goes on with it, and a second run does nothing. Fails on
# two files, or on anything else it does not know: those stay as they are (orch_file_said says what).
# A step that fails says why on stderr.
# The link gets the file's own time before it has its name: a script from before the move reads the
# time of the link itself, and a later one would hide the user's messages since the last save.
orch_file_move() (
  link=$FLEET_STATE/.HEPH.md.link
  # With no lock nothing is done here, but the install that holds it may have moved the file.
  if ! { exec 9<"$FLEET_STATE" && flock -w 30 9; }; then
    echo "no lock on $FLEET_STATE" >&2
    [[ $(orch_file_state) == @(moved|none|set) ]]
    exit
  fi
  [[ $(orch_file_state) != unmoved ]] || mv -nT -- "$ORCH_FILE_OLD" "$ORCH_FILE"
  if [[ $(orch_file_state) == unlinked ]]; then
    ln -sfn -- "${ORCH_FILE##*/}" "$link" && touch -h -r "$ORCH_FILE" -- "$link" && mv -nT -- "$link" "$ORCH_FILE_OLD"
    rm -f -- "${link:?}"
  fi
  [[ $(orch_file_state) == @(moved|none|set) ]]
)
# What STATE (orch_file_state's) means, for the doctor and the install.
orch_file_said() { # STATE
  case $1 in
    both) printf 'the orchestrator has two state files, %s (saved %s) and %s (saved %s): none is chosen, merged or deleted. Put what the first lacks into it, move the second away, then run fleet install' \
      "$ORCH_FILE" "$(date -r "$ORCH_FILE" '+%m-%d %H:%M')" "$ORCH_FILE_OLD" "$(date -r "$ORCH_FILE_OLD" '+%m-%d %H:%M')" ;;
    odd) printf '%s is %s and %s is %s: the first should be a file and the second a link to it; both are left as they are' \
      "$ORCH_FILE" "$(what_is "$ORCH_FILE")" "$ORCH_FILE_OLD" "$(what_is "$ORCH_FILE_OLD")" ;;
    unmoved) printf '%s is not yet %s: fleet install moves it' "$ORCH_FILE_OLD" "${ORCH_FILE##*/}" ;;
    unlinked) printf '%s' "$ORCH_FILE" ;;
    gone) printf '%s is gone, and %s still links to it: a new orchestrator would start with no state' "$ORCH_FILE" "$ORCH_FILE_OLD" ;;
    moved) printf '%s, and %s is a link to it' "$ORCH_FILE" "${ORCH_FILE_OLD##*/}" ;;
    set) printf '%s (FLEET_HEPH)' "$FLEET_HEPH" ;;
    *) printf 'none yet: %s' "$ORCH_FILE" ;;
  esac
}
what_is() { # PATH, in words
  if [[ -L $1 ]]; then printf 'a link to %s' "$(readlink -- "$1")"
  elif [[ -d $1 ]]; then printf 'a folder'
  elif [[ -f $1 ]]; then printf 'a file'
  elif [[ -e $1 ]]; then printf 'neither a file nor a folder'
  else printf 'not there'; fi
}
fleet_panes() { t list-panes -s -t "$FLEET_SESSION" -F '#{pane_id}' 2>/dev/null; }
# Whether PANE is on that list. Not piped: grep -q leaves at the match, and in a caller
# that set pipefail a tmux still writing would turn the match into a miss (#1019).
pane_listed() { grep -qx -- "$1" < <(fleet_panes); }
UUID_RE='^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
# --- session rows: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-browser.sh and fleet/lib.sh ---
# One tab-separated row per named session file whose first line is a v1
# object: its name, then what the jq array `fields` picks from the object
# (`last_active` is its newest time field, `or_q` a string or "?"). One jq
# reads every file; a file without a final newline cannot run into the next,
# and a line that does not parse yields nothing. Callers pass only names they
# checked, from inside the fleet folder.
session_rows() { # fields file...
  local fields=$1 f line
  shift
  (( $# )) || return 0
  for f in "$@"; do
    line=""
    { IFS= read -r line <"$f"; } 2>/dev/null
    printf '%s\t%s\n' "$f" "$line"
  done | jq -Rr '
    def last_active: [.started_at, .state_at, .where.at, .prompt.at, .reply.at, .ended.at, .written_at]
      | map(numbers) | max // 0 | floor;
    def or_q: if type == "string" and length > 0 then . else "?" end;
    (index("\t")) as $i | .[:$i] as $f
    | (try (.[$i + 1:] | fromjson) catch empty) | select(type == "object" and .v == 1)
    | try ([$f] + ('"$fields"')) catch empty
    | @tsv' 2>/dev/null
}

# session_rows FIELDS over every session file in FOLDER (<uuid>.json, a file,
# never a link), read from inside it, where every name is short.
fleet_rows() { # folder fields
  ( cd -- "$1" 2>/dev/null || exit 0
    local f names=()
    for f in *.json; do
      [[ ${f%.json} =~ $UUID_RE && -f $f && ! -L $f ]] && names+=("$f")
    done
    session_rows "$2" "${names[@]}" )
}
# --- end session rows ---

# Every session file as one row: NAME (<uuid>.json), PANE, SOCKET ("-" when
# none), ENDED (0 or 1), STARTED_AT (0 when none), PID and START ("-" when
# none); "?" for an empty or non-string value. One jq for the whole folder.
# A caller that reads them many times in one run sets SESSION_ROWS to this
# output first (doctor.sh does); the rows then come from it.
SESSION_FIELDS='[(.tmux.pane | or_q), (if .tmux.socket == null then "-" else (.tmux.socket | or_q) end),
  (if .ended == null then 0 else 1 end), ((.started_at | numbers) // 0), ((.claude.pid | numbers) // "-"),
  ((.claude.start | numbers) // "-")]'
fleet_sessions_tsv() {
  if [[ -n ${SESSION_ROWS+set} ]]; then [[ -z $SESSION_ROWS ]] || printf '%s\n' "$SESSION_ROWS"; return 0; fi
  if [[ ${FUNCNAME[1]:-} == live_session ]]; then
    fleet_rows "$KLEPSYDRA_DIR/fleet" "$SESSION_FIELDS"
    return
  fi
  local dir="${KLEPSYDRA_DIR:-$HOME/.local/share/klepsydra}/fleet"
  local f b names=() rows
  for f in "$dir"/*.json; do
    [[ -f $f && ! -L $f ]] || continue
    b=${f##*/}
    [[ ${b%.json} =~ $UUID_RE ]] && names+=("$b")
  done
  rows=$(fleet_rows "$dir" "$SESSION_FIELDS")
  local n_files=${#names[@]} n_rows=0
  if [[ -n $rows ]]; then
    mapfile -t _r <<<"$rows"
    n_rows=${#_r[@]}
  fi
  if (( n_files != n_rows )); then
    local parsed_names bad=()
    parsed_names=$(awk -F'\t' '{ print $1 }' <<<"$rows")
    for f in "${names[@]}"; do
      grep -qxF -- "$f" <<<"$parsed_names" || bad+=("$f")
    done
    # Once per change of the unreadable set: every reader runs this, and one
    # stale card logged each minute would flood the fleet log.
    local -a was_bad=()
    [[ -n ${FLEET_STATE:-} && -f $FLEET_STATE/bad-sessions ]] && mapfile -t was_bad <"$FLEET_STATE/bad-sessions"
    if [[ ${was_bad[*]} != "${bad[*]}" ]]; then
      flog WARN "session file parse mismatch" event=fleet.session_file.unreadable named="$n_files" returned="$n_rows" bad="${bad[*]}" before="${was_bad[*]}"
    fi
    [[ -n ${FLEET_STATE:-} && -d $FLEET_STATE ]] && printf '%s\n' "${bad[@]}" >"$FLEET_STATE/bad-sessions" 2>/dev/null || true
  else
    if [[ -n ${FLEET_STATE:-} && -f $FLEET_STATE/bad-sessions ]]; then
      flog INFO "session files all parse again" event=fleet.session_file.readable
      rm -f -- "$FLEET_STATE/bad-sessions" 2>/dev/null || true
    fi
  fi
  [[ -z $rows ]] || printf '%s\n' "$rows"
}
# Whether PANE's window is the one its tmux session shows. A pane's
# successor opens behind and comes forward only in place of a window AJ was
# looking at, so a replacement never moves him off the agent he is watching.
in_view() { [[ $(t display-message -p -t "$1" '#{window_active}' 2>/dev/null) == 1 ]]; }

# Why PANE is open with no agent in it: its process ended and tmux kept
# the pane (remain-on-exit failed keeps a crash on screen), or a shell is in
# front where claude ran, or the pane-died hook marked it. Prints the
# reason; fails while the pane looks alive or is gone. A shell in front is also
# what a pane shows for a moment while its command starts, so callers confirm
# that one on a second look.
SHELLS=" sh bash dash zsh fish ksh "
# One predicate for whether an agent still runs in a pane, for the orchestrator
# and the workers alike (a recover must never start a second copy of either;
# fleet schedule types into no pane but his), on pane_claude below.
#
# Whether the agent whose session is OWN runs in PANE, into RUN_SID (the session
# its command line names, if any): Claude Code there whose session is OWN, none,
# or no other registered or finished agent's (its launch id after a /clear moved
# its record to a new one).
pane_runs_own() { # PANE OWN
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
  RUN_SID=$(pane_claude "$1") || { RUN_SID=""; return 1; }
  [[ -z $RUN_SID || $RUN_SID == "$2" ]] && return 0
  ! grep -qxF -- "$RUN_SID" < <(cut -f4 "$REGISTRY" "$fin" 2>/dev/null | grep -vxF -- "$2")
}
# Whether the orchestrator still runs though his session file is gone (the wall's
# Clear drops a silent card's file; /mnt/c can go unreadable): his recorded pane
# belongs to this tmux server (orch_rec_here) and runs him (pane_runs_own). A record naming a registered or finished agent is
# no orchestrator's (fleet recover voids it too). Nor is a pane where the claude that
# launch.sh started for a worker still runs: its row may name a later session (a /clear),
# but the pane's start command keeps the agent's name and the session it began with. The
# session on record wins over that name: one launched as a worker may have taken over.
# A worker's pane started again with a bare `claude --resume` names no agent and still counts;
# one who took over from a worker's pane and then ran /clear does not (the two look the same).
RUN_SID=""
orch_runs() {
  local pane own begun fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
  RUN_SID=""
  orch_rec_here || return 1
  pane=$(orchestrator)
  own=$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)
  [[ -n $own ]] && grep -qxF -- "$own" < <(cut -f4 "$REGISTRY" "$fin" 2>/dev/null) && own=""
  pane_runs_own "$pane" "$own" || return 1
  [[ -n $RUN_SID && $RUN_SID != "$own" ]] || return 0
  begun=$(t display-message -p -t "$pane" '#{pane_start_command}' 2>/dev/null)
  [[ $begun != *"KLEPSYDRA_AGENT="*"KLEPSYDRA_SESSION=$RUN_SID "* || $begun == *"KLEPSYDRA_AGENT=$FLEET_ORCH_NAME "* ]]
}
# Say MSG in the orchestrator's pane. MSG starts "fleet-watch: ", which marks it as the fleet's own words
# (FLEET_PROMPT_RE), never AJ's in a handoff. As fleet schedule sends: under its tick lock, which a move of the
# orchestrator holds throughout, and only to a pane he still runs in. Sets TOLD_PANE, and TOLD to fleet send's
# word or why nothing was sent; returns 0 when he has it, or will (sent, queued, kept).
TOLD="" TOLD_PANE=""
orch_tell() { # MSG
  local tl
  TOLD="" TOLD_PANE=""
  if ! { exec {tl}>>"$FLEET_STATE/.schedule-tick.lock"; } 2>/dev/null; then
    TOLD=no-tick-lock
    return 1
  fi
  if ! flock -w 10 "$tl"; then
    TOLD=moving
  elif ! orch_runs; then
    TOLD=no-orchestrator-pane
  else
    TOLD_PANE=$(orchestrator)
    TOLD=$(bash "${FLEET_SEND_CMD:-${BASH_SOURCE[0]%/*}/send.sh}" "$TOLD_PANE" - <<<"$1" 2>/dev/null {tl}>&- 9>&-) || true
    TOLD=${TOLD##*$'\n'}
  fi
  exec {tl}>&-
  [[ $TOLD == sent || $TOLD == queued || $TOLD == kept ]]
}
# The fields pane_dead_reason reads, tab-separated (tmux prints other control
# characters as octal) with "-" for a field that can be empty (tab is IFS
# whitespace, so an empty field would shift the rest; tmux 3.8 prints no pid
# for a dead pane), @klepsydra_dead last since it holds spaces.
PANE_DEAD_FMT=$'#{pane_dead}\t#{?pane_dead_status,#{pane_dead_status},-}\t#{?pane_dead_signal,#{pane_dead_signal},-}\t#{?pane_pid,#{pane_pid},-}\t#{pane_current_command}\t#{@klepsydra_dead}'
# Sets DEAD_WHY and returns 0 when the fields read from tmux say the pane's
# agent is dead (pane_dead, @klepsydra_dead, or a shell in front); 1 otherwise.
pane_dead_reason() { # DEAD ST SIG PID CMD MARK
  local dead=$1 st=$2 sig=$3 pid=$4 cmd=$5 mark=$6
  [[ $st == - ]] && st=""
  [[ $sig == - ]] && sig=""
  DEAD_WHY=""
  # Started again on its saved screen by the pane-died hook, which marks
  # it "<viewer pid> <reason>". Only that viewer's own mark counts: one left
  # behind after the pane was started again by hand is the hook's to clear.
  if [[ -n $mark && ${mark%% *} == "$pid" ]]; then
    DEAD_WHY=${mark#* }
    return 0
  fi
  if [[ $dead == 1 ]]; then
    if [[ -n $sig ]]; then DEAD_WHY="its process ended on signal $sig"
    else DEAD_WHY="its process exited with status ${st:-unknown}"; fi
    return 0
  fi
  [[ -n $cmd && $SHELLS == *" ${cmd#-} "* ]] || return 1
  DEAD_WHY="a ${cmd#-} prompt is in front where its claude ran"
}

pane_dead_why() { # PANE
  local dead st sig pid cmd mark
  IFS=$'\t' read -r dead st sig pid cmd mark < <(t display-message -p -t "$1" "$PANE_DEAD_FMT" 2>/dev/null) || return 1
  pane_dead_reason "$dead" "$st" "$sig" "$pid" "$cmd" "$mark" || return 1
  printf '%s' "$DEAD_WHY"
}

# The sessions PANE runs, one id a line: files that name it on the fleet's own server and whose process
# still runs, or whose file records no process. AJ's own tmux hands out the same pane ids, and a killed
# session never writes "ended".
running_sessions() { # PANE
  local f pane ended pid
  while IFS=$'\t' read -r f pane _ ended _ pid _; do
    [[ $pane == "$1" && $ended == 0 ]] || continue
    f=${f%.json}
    pane_runs "$1" "$f" && { [[ $pid == - ]] || session_alive "$f"; } && printf '%s\n' "$f"
  done < <(fleet_sessions_tsv)
  return 0
}

# Whether the session live in PANE is one finished.tsv names (`fleet done`,
# or a finish the doctor or recover recorded; the registry's columns, pane
# first, session fourth). Matched by the live session id, even when the session
# was resumed in another pane. Returns 2 when finished.tsv exists but cannot be
# read. Sets FINISHED_SID and FINISHED_NAME on match.
# With "running", only a session whose process runs counts (new work needs one). Without it, one that was
# killed is still finished, so the resume service and recover leave it alone.
finished_here() { # PANE [running]
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} sid name run
  # shellcheck disable=SC2034 # read by send.sh
  FINISHED_SID="" FINISHED_NAME=""
  [[ -e $fin ]] || return 1
  [[ -r $fin && ! -d $fin ]] || return 2
  [[ -s $fin ]] || return 1
  mapfile -t run < <(running_sessions "$1")
  if (( ${#run[@]} == 1 )); then sid=${run[0]}
  elif [[ ${2:-} == running ]]; then return 1
  else sid=$(live_session "$1") && pane_runs "$1" "$sid" || return 1; fi
  name=$(S=$sid awk -F'\t' 'BEGIN { s = ENVIRON["S"] } $4 == s { n = $2; f = 1 } END { if (!f) exit 1; printf "%s", n }' "$fin" 2>/dev/null) || return 1
  # shellcheck disable=SC2034 # read by send.sh
  FINISHED_SID=$sid FINISHED_NAME=$name
}

# If PANE, or the session its file names, is in finished.tsv but finished_here failed (no single live session
# matching finished.tsv), prints why and returns 0; otherwise returns 1.
# Returns 1 when panes.tsv has a row for this pane with a session it runs, or, when no file
# says which it runs, any row for it.
finished_miss_why() { # PANE
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} found fin_sids sid
  [[ -e $fin ]] || return 1
  if [[ ! -r $fin || -d $fin ]]; then
    printf 'finished.tsv (%s) cannot be read' "$fin"
    return 0
  fi
  sid=$(live_session "$1") && pane_runs "$1" "$sid" || sid=""
  fin_sids=$(P=$1 S=$sid awk -F'\t' 'BEGIN { p = ENVIRON["P"]; sid = ENVIRON["S"] } $1 == p || (sid != "" && $4 == sid) { s = (s ? s ", " : "") $4 } END { if (s == "") exit 1; printf "%s", s }' "$fin" 2>/dev/null) || return 1
  mapfile -t found < <(running_sessions "$1")
  if [[ -r $REGISTRY ]] && P=$1 S=" ${found[*]} " awk -F'\t' 'BEGIN { p = ENVIRON["P"]; s = ENVIRON["S"] }
      $1 == p && (s ~ /^ *$/ || index(s, " " $4 " ")) { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null; then
    return 1
  fi
  if (( ${#found[@]} == 0 )); then
    printf 'no live session file names %s' "$1"
  elif (( ${#found[@]} > 1 )); then
    printf '%d live session files name %s' "${#found[@]}" "$1"
  else
    printf 'live session %s differs from finished %s' "${found[0]}" "$fin_sids"
  fi
}

# Who is in PANE now, for a WHY: its process and its live session. A pane id alone says neither: tmux
# counts from %0 again after a restart, and a new agent can take an old one's pane.
pane_who() { # PANE
  printf '%s %s' "$(t display-message -p -t "$1" '#{pane_pid}' 2>/dev/null)" "$(live_session "$1")"
}

# The live session id klepsydra's fleet file shows in pane PANE, or nothing.
# Two live files naming one pane (a killed pane never writes "ended", and
# tmux reuses its id) is no answer at all.
live_session() { # PANE
  if [[ -z ${SESSION_ROWS+set} ]]; then
    local _j _has=0
    for _j in "$KLEPSYDRA_DIR"/fleet/*.json; do
      [[ -f $_j && ! -L $_j ]] && { _has=1; break; }
    done
    (( _has )) || return 1
  fi
  local f pane ended found=()
  while IFS=$'\t' read -r f pane _ ended _; do
    [[ $pane == "$1" && $ended == 0 ]] && found+=("${f%.json}")
  done < <(fleet_sessions_tsv)
  (( ${#found[@]} == 1 )) || return 1
  printf '%s' "${found[0]}"
}

# The usage limit PANE's live session stopped at, from the fleet hook's
# StopFailure record (error rate_limit; a prompt since clears it), as
# "RESET<TAB>MESSAGE". RESET is the latest resets_at among the
# account's spent windows the stop fell in, else the end of the window the
# message names (only when it agrees with a reset the message dates itself, to
# the hour: a model's own weekly limit is no window the readings show), else
# the message's own reset read from the stop's time (a reset never precedes
# the stop), else 0. The readings count only while the pane's folder (the orchestrator's
# own for his pane) still holds the account the session recorded: after a
# /login there, the stop was the new account's, and its text says when.
# A rate_limit error counts only when its text is a limit message or a window
# is spent: a passing "API Error: Rate limit reached" parks no pane for hours.
# Fails when there is none.
limit_event() { # PANE
  local sid f at id msg rd spent=0 named_at=0 r now_id text_at=0
  sid=$(live_session "$1") || return 1
  f=$KLEPSYDRA_DIR/fleet/$sid.json
  { read -r at id && IFS= read -r msg; } < <(jq -r 'select(.state == "error" and .reason == "rate limit")
    | "\(.state_at) \(.account.id // "-")", (.error // "" | tostring | gsub("[\t\r\n]"; " "))' "$f" 2>/dev/null) || return 1
  [[ $at =~ ^[0-9]+$ ]] || return 1
  [[ $msg == *"hit your fast limit"* ]] && return 1
  now_id=$(account_id_of "$(pane_folder "$1")") && [[ $now_id != "$id" ]] && id=-
  if [[ $id != - ]] && rd=$(reading_of "$id"); then
    read -r spent named_at < <(jq -r --argjson at "$at" --arg msg "$msg" '
      def span: {five_hour: 18000, seven_day: 604800};
      def holds(k): .windows[k] as $w | $w != null and ($w.resets_at | type) == "number"
        and $w.resets_at > $at and $w.resets_at - span[k] <= $at;
      ([("five_hour", "seven_day") as $k | select(holds($k) and (.windows[$k].used_percentage // 0) >= 100)
        | .windows[$k].resets_at] | max // 0) as $spent
      | (if ($msg | test("weekly"; "i")) then "seven_day" elif ($msg | test("5-hour|session"; "i")) then "five_hour" else null end) as $k
      | "\($spent) \(if $k != null and holds($k) then .windows[$k].resets_at else 0 end)"' "$rd" 2>/dev/null)
  fi
  [[ $spent =~ ^[0-9]+$ && $named_at =~ ^[0-9]+$ ]] || spent=0 named_at=0
  (( spent > 0 )) || grep -qE "$LIMIT_RE" <<<"$msg" || return 1
  text_at=$(reset_epoch "$msg" "$at" 1800) || text_at=0
  if (( named_at > 0 && text_at > 0 )); then
    local gap=$(( named_at - text_at ))
    (( gap < 0 )) && gap=$(( -gap ))
    (( gap <= 3600 )) || named_at=0
  fi
  r=$spent
  (( r > 0 )) || r=$named_at
  (( r > 0 )) || r=$text_at
  printf '%s\t%s\n' "$r" "${msg:-StopFailure rate_limit}"
}

# Run COMMAND... holding the registry's lock: every writer of panes.tsv does.
with_registry() { # FLEET_REGISTRY_WAIT: seconds to wait for the lock (60)
  ( flock -w "${FLEET_REGISTRY_WAIT:-60}" 9 || exit 1; "$@" ) 9>>"$FLEET_STATE/.registry.lock"
}

# Set the session id (column 4) of the registry row in pane PANE that names
# session OLD (empty: a row with none) to NEW. The pane alone is no key: a
# restarted tmux server hands out %N again, so finished or lost rows can share
# one with a running agent. Fails when no row matches.
set_session() { with_registry set_session_now "$@"; }
set_session_now() { # PANE OLD NEW
  local tmp
  [[ -e $REGISTRY && -n ${3:-} ]] || return 1
  awk -F'\t' -v p="$1" -v o="$2" '$1 == p && $4 == o { f = 1 } END { exit !f }' "$REGISTRY" || return 1
  tmp=$(mktemp "$REGISTRY.XXXXXX") || return 1
  if ! awk -F'\t' -v OFS='\t' -v p="$1" -v o="$2" -v sid="$3" '!done && $1 == p && $4 == o { $4 = sid; done = 1 } { print }' "$REGISTRY" >"$tmp" ||
    ! mv -f -- "$tmp" "$REGISTRY"; then
    rm -f -- "${tmp:?}"
    return 1
  fi
}

# Whether pane PANE still runs the session registered for it: a live fleet
# file (klepsydra's, written by the fleet hook) with that session id and pane.
# After a tmux restart pane ids start over, so a stale panes.tsv row can name
# another agent's pane; nothing is exited, killed or cleared without this.
pane_runs() { # PANE SESSION-ID
  local f
  [[ $2 =~ ^[0-9a-f-]{36}$ ]] || return 1
  f=$KLEPSYDRA_DIR/fleet/$2.json
  [[ -f $f && ! -L $f ]] || return 1
  # On the fleet's own server: AJ's own tmux hands out the same pane ids.
  jq -e --arg p "$1" --arg s "/$FLEET_SOCK" '.tmux.pane == $p and .ended == null
    and (.tmux.socket == null or (.tmux.socket | strings | endswith($s)))' "$f" >/dev/null 2>&1
}

# Whether tmux socket path SOCK is the fleet's own server.
fleet_socket() { [[ -n $1 && ${1##*/} == "$FLEET_SOCK" ]]; } # SOCK

# The pane session SID runs in, from its fleet file, only when that is on the
# fleet's own server: a pane id from another tmux server names nothing here.
fleet_pane_of() { # SID
  local f=$KLEPSYDRA_DIR/fleet/$1.json
  [[ $1 =~ ^[0-9a-f-]{36}$ && -f $f && ! -L $f ]] || return 1
  jq -r --arg s "/$FLEET_SOCK" '.tmux | select((.socket | strings | endswith($s)) and (.pane | strings | test("^%[0-9]+$"))) | .pane' "$f" 2>/dev/null | grep .
}

# Accounts: Claude Code keeps one login per config folder (CLAUDE_CONFIG_DIR),
# so each folder in FLEET_ACCOUNTS is one account. The default folder is used
# with CLAUDE_CONFIG_DIR unset: set to ~/.claude, Claude Code would look for
# ~/.claude/.claude.json instead of ~/.claude.json. Default: workers on RIT
# (~/.claude-rit) first, the orchestrator on Personal (~/.claude) first.
FLEET_DEFAULT_CONFIG=${FLEET_DEFAULT_CONFIG:-$HOME/.claude}
FLEET_ACCOUNTS=${FLEET_ACCOUNTS:-$HOME/.claude-rit $FLEET_DEFAULT_CONFIG}
FLEET_ROOM_PCT=${FLEET_ROOM_PCT:-90} # a five-hour window used past this has no room
# The last FLEET_WEEK_RESERVE_PCT of each account's week is the orchestrator's: workers see
# no room in it, so they cannot spend what the orchestrator needs to steer.
FLEET_WEEK_RESERVE_PCT=${FLEET_WEEK_RESERVE_PCT:-5}
# shellcheck disable=SC2034 # read by the resume service and keepalive (num_env, #444)
FLEET_WEEK_RESERVE_RAW=$FLEET_WEEK_RESERVE_PCT # as set, before the fallback below
[[ $FLEET_WEEK_RESERVE_PCT =~ ^(0|[1-9][0-9]?)$ ]] || FLEET_WEEK_RESERVE_PCT=5
# FLEET_ACCOUNTS is also the workers' preference order: the first folder
# with room is used, whatever the others' room, so the RIT Team seat is spent
# first. A pane moved off its role's first folder moves back once
# that has FLEET_BACK_ROOM_PCT of its five-hour window free (well above the
# move-away line, so a window near its limit is not trusted at once), at its
# next finished turn, and never within 15 minutes of its last move.
FLEET_BACK_ROOM_PCT=${FLEET_BACK_ROOM_PCT:-50}
# Folders compared as written: "~/.claude/" must read as the default.
nodir() { local d=$1; while [[ $d == ?*/ ]]; do d=${d%/}; done; printf '%s' "$d"; }
FLEET_DEFAULT_CONFIG=$(nodir "$FLEET_DEFAULT_CONFIG")
FLEET_ACCOUNTS=$(for d in $FLEET_ACCOUNTS; do printf '%s ' "$(nodir "$d")"; done)
# The orchestrator's own order: the same folders, last first, so worker
# burn on the first account's window never stalls him.
# shellcheck disable=SC2086 # split on purpose: one folder per line
FLEET_HEPH_ACCOUNTS=${FLEET_HEPH_ACCOUNTS:-$(printf '%s\n' $FLEET_ACCOUNTS | tac | tr '\n' ' ')}
FLEET_HEPH_ACCOUNTS=$(for d in $FLEET_HEPH_ACCOUNTS; do printf '%s ' "$(nodir "$d")"; done)

# The task cap for a fleet session's scope: the tightest pids.max above
# the caller's own cgroup (on AJ's PC the user slice's), split over
# FLEET_TASK_SHARES scopes, the two workers and the orchestrator that run at once, so two
# runaway workers still leave the orchestrator room. Without it a scope inherits
# DefaultTasksMax, and two such scopes can fill the slice. FLEET_TASKS_MAX sets
# it outright. Fails when no cap is readable.
FLEET_TASK_SHARES=${FLEET_TASK_SHARES:-3}
fleet_tasks_max() {
  local root=${FLEET_CGROUP_ROOT:-/sys/fs/cgroup} cg d m min=""
  if [[ -n ${FLEET_TASKS_MAX:-} ]]; then
    [[ $FLEET_TASKS_MAX =~ ^[1-9][0-9]*$ ]] && printf '%s' "$FLEET_TASKS_MAX"
    return
  fi
  [[ $FLEET_TASK_SHARES =~ ^[1-9][0-9]*$ ]] || return 1
  cg=${FLEET_CGROUP:-$(awk -F: '$1 == "0" { print $3 }' /proc/self/cgroup 2>/dev/null)}
  [[ $cg == /* ]] || return 1
  d=${cg%/*}
  while [[ -n $d ]]; do
    m=$(cat "$root$d/pids.max" 2>/dev/null)
    [[ $m =~ ^[0-9]+$ ]] && { [[ -z $min ]] || (( m < min )); } && min=$m
    d=${d%/*}
  done
  [[ -n $min ]] && (( min / FLEET_TASK_SHARES > 0 )) || return 1
  printf '%s' "$((min / FLEET_TASK_SHARES))"
}

# The fleet's memory slices. FLEET_SLICE holds every fleet scope and caps
# their total, the orchestrator's included, so no run can take WSL down;
# FLEET_WORKER_SLICE inside it (systemd nests a slice by its dashed name) caps
# the workers and their delegates below that, leaving the orchestrator room.
# Each has MemoryMax only: past memory.high the kernel throttles every process
# in the cgroup and never OOM-kills (cgroup-v2.rst: it is for a monitor such as
# systemd-oomd, which WSL does not run), so a hungry job froze the whole slice
# in the live test instead of being killed.
FLEET_SLICE=${FLEET_SLICE:-fleet.slice}
# The user units' folder fleet install writes to.
# shellcheck disable=SC2034 # read by install.sh and doctor.sh
FLEET_UNIT_DIR=${FLEET_UNITS:-$HOME/.config/systemd/user}
FLEET_WORKER_SLICE=${FLEET_WORKER_SLICE:-${FLEET_SLICE%.slice}-workers.slice}
# MiB WSL keeps outside every fleet scope. Measured 2026-11-11 on AJ's PC: WSL's
# used memory less every fleet scope's kept memory (cgroup_kept_mib) was 847 MiB
# (kernel, WSL's init, system services, the tmux server).
FLEET_SLICE_BASE_MB=847
# The margin's rounding step in MiB: a whole 512 keeps the caps steady while
# MemTotal moves by a kernel update's few MiB.
FLEET_SLICE_STEP_MB=512
# earlyoom's config, whose -m PERCENT is the free-memory line it kills at.
FLEET_EARLYOOM_CONF=${FLEET_EARLYOOM_CONF:-/etc/default/earlyoom}
# Sourced as BASH_ENV by every shell a fleet claude starts.
FLEET_OOM_TOOL=${FLEET_OOM_TOOL:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/oom-tool.sh}

# MiB in a systemd memory size (4G, 512M, 1024K or bytes); fails on any other.
to_mib() { # SIZE
  [[ $1 =~ ^([0-9]+)([KMGT]?)$ ]] || return 1
  local n=${BASH_REMATCH[1]}
  case ${BASH_REMATCH[2]} in K) n=$((n / 1024)) ;; M) ;; G) n=$((n * 1024)) ;; T) n=$((n * 1048576)) ;; '') n=$((n / 1048576)) ;; esac
  printf '%s' "$n"
}

# The systemd-run options that put a fleet scope in its slice: the
# orchestrator's in FLEET_SLICE, any other in FLEET_WORKER_SLICE.
# OOMPolicy=continue: under the default (stop), systemd stops the whole scope,
# its claude included, once the kernel kills any one process in it.
fleet_slice_opts() { # orchestrator|worker
  local s=$FLEET_WORKER_SLICE
  [[ $1 == orchestrator ]] && s=$FLEET_SLICE
  printf -- '--slice=%s -p OOMPolicy=continue' "$s"
}

# Whether kernel RELEASE (this machine's by default) can kill an agent right after its
# runaway job although the job ranks first (#471). Linux a72f73c4dd9b (in 6.19.9 and 7.0)
# hides a process from the memory cap's OOM scan once it starts to exit, all its memory
# still counted, so the kernel sees no kill under way and takes the next process; ff056011e9f7
# (in 7.3.10 and 7.4) mends it. No rank or slice setting does. The 6.18 series never had it.
# 7.4's first four release candidates have it. A distribution that mends its own older
# kernel still counts as having the bug here.
kernel_loses_oom_victims() { # [RELEASE]
  local v rc
  [[ ${1:-${FLEET_KERNEL:-$(uname -r)}} =~ ^([0-9]+)[.]([0-9]+)([.]([0-9]+))?(.*[^a-z]rc([0-9]+))? ]] || return 1
  v=$((10#${BASH_REMATCH[1]} * 1000000 + 10#${BASH_REMATCH[2]} * 1000 + 10#${BASH_REMATCH[4]:-0})) rc=$((10#${BASH_REMATCH[6]:-99}))
  (( (v >= 6019009 && v < 6020000) || (v >= 7000000 && v < 7003010) || (v == 7004000 && rc < 5) ))
}

# The words a fleet claude's command starts with: a shell that sets its
# OOM rank to 0 and execs the rest, so claude runs at the lowest rank a user may
# set (a tmux server started from a ranked shell would hand it 1000; going
# below 0 needs CAP_SYS_RESOURCE, so 0 is the floor).
fleet_oom_floor() {
  # shellcheck disable=SC2016 # $@ is the inner shell's
  printf '%s ' bash -c "'{ echo 0 >/proc/self/oom_score_adj; } 2>/dev/null; exec \"\$@\"'" fleet-oom
}
# BASH_ENV for a fleet claude's environment, so every shell it starts
# ranks first (oom-tool.sh). Set even while the file is missing (a checkout
# mid-switch): bash skips a BASH_ENV it cannot read, silently, and ranks again
# from the next shell once the file is back.
fleet_oom_env() { printf 'BASH_ENV=%q ' "$FLEET_OOM_TOOL"; }

# MiB of cgroup CG (a path under the cgroup root) the kernel cannot drop under
# pressure: anon, shmem and kernel memory from its memory.stat. Page cache is
# left out, since reclaim takes it first: on 2026-11-11 the orchestrator's scope
# peaked at 4.1 GB (memory.peak) while this was 0.8 GB.
cgroup_kept_mib() { # CG
  awk '$1 == "anon" || $1 == "shmem" || $1 == "kernel" { s += $2; n++ } END { if (!n) exit 1; printf "%d", s / 1048576 }' \
    "${FLEET_CGROUP_ROOT:-/sys/fs/cgroup}$1/memory.stat" 2>/dev/null
}

# The cgroup of process PID, as a path under the cgroup root.
proc_cgroup() { # PID
  awk -F: '$1 == "0" { print $3; f = 1 } END { exit !f }' "${FLEET_PROC:-/proc}/$1/cgroup" 2>/dev/null
}
# Process PID's environment, one variable a line; fails, silently, when it
# cannot be read (another user's process, or one gone). The 2>/dev/null comes
# before the input: bash reports a redirection it cannot open on the stderr in
# place at that moment (else a "Permission denied" per process).
proc_env() { tr '\0' '\n' 2>/dev/null <"${2:-${FLEET_PROC:-/proc}}/$1/environ"; } # PID [PROC_ROOT]

# The claude process of live session SID (its fleet file's pid, alive by session_alive).
session_pid() { # SID
  local pid
  session_alive "$1" && pid=$(jq -r '.claude.pid' "$KLEPSYDRA_DIR/fleet/$1.json" 2>/dev/null) &&
    [[ $pid =~ ^[1-9][0-9]*$ ]] && printf '%s' "$pid"
}
# The orchestrator's claude process.
heph_pid() { local sid; sid=$(live_session "$(orchestrator)") && session_pid "$sid"; }

# The name recover.sh and resume-at-reset.sh launch the orchestrator under, so
# its scope is fleet-heph-<time>.scope.
FLEET_ORCH_NAME=heph
# Days of the orchestrator's daily peaks kept: a week holds one whole
# cycle of the weekly usage limits, and one spike stops counting after it.
FLEET_ORCH_PEAK_DAYS=7

# The orchestrator's peak kept memory in MiB: the highest of its scope's
# reading now and the daily peaks orchestrator.mem holds ("YYYY-MM-DD MiB" per
# line) for the last FLEET_ORCH_PEAK_DAYS days. With `record` (fleet doctor,
# every 5 minutes) today's line is raised and older days dropped, under a lock
# so two doctors never write a lower value last. Read only from the
# orchestrator's own scope, so neither a claude started bare (the tmux
# server's whole cgroup) nor a worker's pane named by a stale orchestrator.pane
# sizes it. With CG (doctor, which has it already; empty: no live orchestrator)
# it skips the lookup. A reading of 0, or past this machine's MemTotal (a hand
# edit), is dropped; one below MemTotal stands, and install fails on it, saying
# so (MEM_MAX is a launch-time override, so it cannot bound a reading here).
# Fails with no reading at all. A record that cannot take the lock in 5 s
# writes nothing: the next doctor run records.
orch_mem_peak() { # [record|-] [CG]
  local days
  days=$(orch_mem_days "$@") || return 1
  awk '$2 > m { m = $2 } END { printf "%d", m }' <<<"$days"
}
# The same, day by day: "YYYY-MM-DD MIB" lines, oldest first.
orch_mem_days() { # [record|-] [CG]
  local f=$FLEET_STATE/orchestrator.mem pid cg now="" today since days lk="" locked=0 total
  total=$(mem_total_mib) || total=""
  if (( $# > 1 )); then cg=$2; else cg=""; pid=$(heph_pid) && cg=$(proc_cgroup "$pid"); fi
  [[ $cg =~ /fleet-${FLEET_ORCH_NAME}-[0-9]+[.]scope$ ]] && now=$(cgroup_kept_mib "$cg")
  printf -v today '%(%F)T' -1
  # By calendar day, so a DST change never makes the window a day longer.
  # At noon: where DST starts at midnight, that midnight does not exist.
  since=$(date -d "$today 12:00 $((FLEET_ORCH_PEAK_DAYS - 1)) days ago" +%F)
  [[ ${1:-} == record ]] && { exec {lk}>>"$f.lock" && flock -w 5 "$lk"; } 2>/dev/null && locked=1
  # A bare number (the first format) counts as today's.
  days=$({ cat -- "$f" 2>/dev/null; } | awk -v today="$today" -v since="$since" -v now="$now" -v total="$total" '
    NF == 1 && $1 ~ /^[0-9]+$/ { d = today; v = $1 }
    NF == 2 && $1 ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]$/ && $2 ~ /^[0-9]+$/ { d = $1; v = $2 }
    d != "" && v + 0 > 0 && (total == "" || v + 0 <= total) && d >= since && d <= today && (!(d in m) || v + 0 > m[d]) { m[d] = v + 0 }
    { d = "" }
    END {
      if (now + 0 > 0 && (!(today in m) || now + 0 > m[today])) m[today] = now + 0
      for (d in m) print d, m[d]
    }' | sort)
  if (( locked )) && [[ -n $days ]]; then
    { printf '%s\n' "$days" >"$f.$$" && mv -f -- "$f.$$" "$f"; } 2>/dev/null
  fi
  [[ -n $lk ]] && exec {lk}>&-
  [[ -n $days ]] || return 1
  printf '%s\n' "$days"
}

# MiB of free memory under which earlyoom kills, on a machine of TOTAL MiB
# (earlyoom(1)): -m PERCENT of MemTotal, -M KiB, the lower of the two when both
# are given, 10% with neither; 0 when earlyoom has no config. As the config is a
# shell file, its last EARLYOOM_ARGS line counts (indented or exported too).
earlyoom_line_mib() { # TOTAL
  local line args="" pct="" kib="" mib=0 m
  if [[ -r $FLEET_EARLYOOM_CONF ]]; then
    while IFS= read -r line; do [[ $line =~ ^[[:space:]]*(export[[:space:]]+)?EARLYOOM_ARGS= ]] && args=$line; done <"$FLEET_EARLYOOM_CONF"
    [[ $args =~ (^|[^[:alnum:]-])-m\ *([0-9]+) ]] && pct=${BASH_REMATCH[2]}
    [[ $args =~ (^|[^[:alnum:]-])-M\ *([0-9]+) ]] && kib=${BASH_REMATCH[2]}
    [[ -z $pct && -z $kib ]] && pct=10
    mib=$(( $1 * ${pct:-100} / 100 ))
    [[ -n $kib ]] && m=$((kib / 1024)) && (( m < mib )) && mib=$m
  fi
  printf '%s' "$mib"
}

# MiB of TOTAL the slices leave outside them: what WSL keeps outside the
# fleet plus earlyoom's line, rounded up to a whole FLEET_SLICE_STEP_MB, so a
# fleet at its cap leaves earlyoom's line clear and the kernel's cap acts first.
fleet_slice_margin() { # TOTAL
  printf '%s' "$(( (FLEET_SLICE_BASE_MB + $(earlyoom_line_mib "$1") + FLEET_SLICE_STEP_MB - 1) / FLEET_SLICE_STEP_MB * FLEET_SLICE_STEP_MB ))"
}

# MiB of this machine's memory (MemTotal, which follows .wslconfig's memory=).
mem_total_mib() { awk '$1 == "MemTotal:" && $2 ~ /^[0-9]+$/ && $2 >= 1024 { printf "%d", $2 / 1024; f = 1 } END { exit !f }' "${FLEET_MEMINFO:-/proc/meminfo}" 2>/dev/null; }

# The fleet's memory caps in MiB, "FLEET_MAX WORKERS_MAX MARGIN":
# MemTotal less the margin caps every fleet scope together, and that less the
# orchestrator's peak caps the workers. With no reading of the orchestrator,
# its scope's own cap (MEM_MAX) stands in. Fails when the workers would get
# nothing, or all of it (the orchestrator would have no room).
fleet_slice_caps() {
  local total peak margin all workers
  total=$(mem_total_mib)
  [[ $total =~ ^[1-9][0-9]*$ ]] || return 1
  peak=$(orch_mem_peak -) || peak=$(to_mib "${MEM_MAX:-5G}") || return 1
  margin=$(fleet_slice_margin "$total")
  all=$((total - margin)) workers=$((total - margin - peak))
  (( workers > 0 && workers < all )) || return 1
  printf '%s %s %s' "$all" "$workers" "$margin"
}

# A slice's unit file, capped at MAX MiB.
fleet_slice_unit() { # DESCRIPTION MAX
  printf '[Unit]\nDescription=%s\n\n[Slice]\nMemoryAccounting=yes\nMemoryMax=%sM\n' "$1" "$2"
}

# Whether a session of config folder DIR skips the local managed settings, the fleet guard's
# entry with them (#988). Claude Code uses only the first managed source that sets a policy
# key (any key but the two that say how sources combine, set to null or not at all counting
# as unset), and the settings the login's organization sends, cached in remote-settings.json,
# come before the local file, unless they say to merge
# (code.claude.com/docs/en/managed-settings.md#precedence-within-the-managed-tier).
# A cache that cannot be read counts as skipping it: the guard run twice beats no guard.
managed_file_skipped() { # DIR
  local f=$1/remote-settings.json rc
  [[ -e $f || -L $f ]] || return 1
  jq -e 'if type == "object" then .managedSourcesBehavior != "merge"
      and (to_entries | any(.value != null and (.key | IN("managedSourcesBehavior", "wslInheritsWindowsSettings") | not)))
    else true end' -- "$f" >/dev/null 2>&1
  rc=$?
  (( rc != 1 )) # 1 is jq's false; any other failure is a file it could not read
}
# Whether the guard's root install is on this machine: without its script a hook would refuse every call.
guard_installed() { [[ -f ${FLEET_GUARD_LIB:-/usr/local/lib/fleet-guard}/fleet-guard.sh ]]; }
# How the guard reaches the sessions of config folder DIR (#988), one word:
#   managed  the root-owned entry runs it
#   own      that entry is skipped, and the folder's own settings run it
#   unread   the same, but what the organization sends cannot be read, so it may stop them
#   stopped  the organization's settings stop the hook wherever it is: every hook
#            (disableAllHooks, managed ones too), or a folder's own (any value of these
#            keys but false or a list without hooks: a value it cannot read may lock too)
#   none     nothing runs it
guard_reach() { # DIR
  local r=$1/remote-settings.json sent entry
  if ! managed_file_skipped "$1"; then
    # merged with the local file, or nothing sent at all
    if jq -e '.disableAllHooks == true' -- "$r" >/dev/null 2>&1; then echo stopped; else echo managed; fi
    return
  fi
  sent=$(jq -e 'if type == "object" then
      if [.allowManagedHooksOnly, .disableAllHooks] + [.strictPluginOnlyCustomization | if type == "array" then any(.[]; . == "hooks") else . end]
        | any(. != null and . != false) then "stopped" else "own" end
    else "unread" end' -r -- "$r" 2>/dev/null) || sent=unread
  [[ $sent == stopped ]] && { echo stopped; return; }
  if entry=$(guard_hook_entry) && jq -e --argjson e "$entry" \
    '.disableAllHooks != true and any(.hooks.PreToolUse[]?; (.matcher | IN(null, "", "*", $e.matcher)) and any(.hooks[]?; . == $e.hooks[0]))' -- "$1/settings.json" >/dev/null 2>&1; then
    echo "$sent"
  else
    echo none
  fi
}
# The guard's hook as fleet/guard/50-fleet-guard.json registers it: the root-owned script.
guard_hook_entry() { jq -ce '.hooks.PreToolUse[0] // empty' -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/guard/50-fleet-guard.json" 2>/dev/null; }

# The global config file of config folder DIR.
config_json() { # DIR
  if [[ $1 == "$FLEET_DEFAULT_CONFIG" ]]; then printf '%s' "${FLEET_DEFAULT_JSON:-$HOME/.claude.json}"; else printf '%s' "$1/.claude.json"; fi
}

# The account logged in at config folder DIR (its accountUuid), or nothing;
# a folder whose login expired (login_expired) counts as logged out, so no
# pick routes to it. account_id_of names the account even then.
# The login itself (.credentials.json) is only checked for, never read.
account_of() { # DIR
  ! login_expired "$1" && account_id_of "$1"
}
account_id_of() { # DIR
  [[ -e $1/.credentials.json ]] || return 1
  jq -er '.oauthAccount.accountUuid // empty' "$(config_json "$1")" 2>/dev/null
}

# A folder whose login expired: a mark under LOGIN_DIR holding its
# .credentials.json's time then ("none" when it had none). It stands until that
# file exists with a newer time (`claude auth login` there rewrites it), when it
# and AJ's needs-you line go; a file deleted since is still no login.
# Sets LOGIN_KEY (the mark, named by the folder resolved with readlink -m, so
# "x/", "//x" and a symlink to x share it; "%" and "/" escaped) and LOGIN_NY
# (the needs-you line's mark). Fails for an empty DIR.
LOGIN_DIR=${FLEET_LOGIN_DIR:-$FLEET_STATE/login-expired}
declare -gA LOGIN_CANON=()
login_key() { # DIR
  local c k
  [[ -n $1 ]] || return 1
  c=${LOGIN_CANON[$1]:-}
  if [[ -z $c ]]; then
    c=$(readlink -m -- "$1") && [[ -n $c ]] || return 1
    LOGIN_CANON[$1]=$c
  fi
  k=${c//%/%25} k=${k//\//%2F}
  LOGIN_KEY=$LOGIN_DIR/$k LOGIN_NY="<!-- login-expired:$c -->"
}
cred_stamp() { # DIR
  local s
  s=$(find "$1/.credentials.json" -maxdepth 0 -printf '%T@' 2>/dev/null)
  printf '%s' "${s:-none}"
}
# Whether credentials stamp NOW (cred_stamp) is a file newer than stamp WAS.
stamp_newer() { # NOW WAS
  local a b af=0 bf=0
  [[ $1 =~ ^[0-9]+(\.[0-9]+)?$ ]] || return 1
  [[ $2 =~ ^[0-9]+(\.[0-9]+)?$ ]] || return 0
  a=${1%%.*} b=${2%%.*}
  [[ $1 == *.* ]] && af=${1#*.}
  [[ $2 == *.* ]] && bf=${2#*.}
  af=${af}000000000 bf=${bf}000000000
  (( 10#$a > 10#$b || (10#$a == 10#$b && 10#${af:0:9} > 10#${bf:0:9}) ))
}
# The command that signs folder DIR in again.
login_cmd() { # DIR
  local d
  d=$(nodir "$1")
  if [[ $d == "$FLEET_DEFAULT_CONFIG" ]]; then printf 'claude auth login'; else printf 'CLAUDE_CONFIG_DIR=%q claude auth login' "$d"; fi
}
# Whether DIR's login expired and has not been renewed since. No mark at all
# costs no process.
login_expired() { # DIR
  local was=""
  compgen -G "$LOGIN_DIR/*" >/dev/null || return 1
  login_key "$1" || return 1
  [[ -e $LOGIN_KEY ]] || return 1
  { read -r was <"$LOGIN_KEY"; } 2>/dev/null
  stamp_newer "$(cred_stamp "$1")" "$was" || return 0
  rm -f -- "$LOGIN_KEY"
  needs_you_line drop "$LOGIN_NY"
  flog INFO "login renewed: the config folder's credentials are newer than when its login expired" event=fleet.login.renewed dir="$(nodir "$1")"
  return 1
}
# Mark DIR's login expired, and tell AJ once per expiry: an ERROR line and a
# needs-you line with the command that signs it in again.
mark_login_expired() { # DIR
  local d stamp cmd
  d=$(nodir "$1")
  login_expired "$d" && return 0
  login_key "$d" || return 1
  stamp=$(cred_stamp "$d")
  if ! { mkdir -p -- "$LOGIN_DIR" && printf '%s\n' "$stamp" >"$LOGIN_KEY.$$" && mv -f -- "$LOGIN_KEY.$$" "$LOGIN_KEY"; }; then
    rm -f -- "$LOGIN_KEY.$$"
    flog ERROR "login expired, but its mark could not be written; routing may pick the folder again" event=fleet.login.mark_not_written dir="$d" mark="$LOGIN_KEY"
    return 1
  fi
  cmd=$(login_cmd "$d")
  flog ERROR "login expired: the fleet skips this config folder until it is signed in again" event=fleet.login.expired dir="$d" command="$cmd"
  needs_you_line add "$LOGIN_NY" "- 🔴 **Claude login expired in $(tilde "$d")**: the fleet skips that account until you sign in again: \`$cmd\`"
}

# klepsydra's newest usage reading of account ID.
reading_of() { # ID
  [[ $1 =~ ^[0-9A-Za-z][0-9A-Za-z-]*$ ]] || return 1
  find "$KLEPSYDRA_DIR/accounts/$1" -maxdepth 1 -name '*.json' -printf '%T@ %p\n' 2>/dev/null | pick_file newest
}

# The newest reading's time for account ID (its file's, as Windows stamps it), 0 with none.
reading_mtime() { local f; f=$(reading_of "$1") && find "$f" -maxdepth 0 -printf '%T@' 2>/dev/null || echo 0; } # ID

# The window a limit message names: seven for a weekly one, else five.
limit_window() { if [[ $1 =~ [Ww]eekly ]]; then echo seven; else echo five; fi; } # TEXT

# A usage limit seen on account ID's WINDOW (five or seven) that resets at RESET:
# until then that window has no room by any reading the account had at
# the sighting, since a request the limit refuses writes no reading. Each
# sighting keeps the later reset and the newest reading's time then, so only a
# reading taken after the latest sighting is news (both times Windows').
LIMITED_DIR=${FLEET_LIMITED_DIR:-$FLEET_STATE/limited}
mark_limited() { # ID RESET [WINDOW]
  local w=${3:-five} was="" f
  [[ $1 =~ ^[0-9A-Za-z][0-9A-Za-z-]*$ && $2 =~ ^[0-9]+$ && $w =~ ^(five|seven)$ ]] || return 1
  f=$LIMITED_DIR/$1.$w
  { read -r was _ <"$f"; } 2>/dev/null
  { [[ $was =~ ^[0-9]+$ ]] && (( was > $2 )); } || was=$2
  mkdir -p -- "$LIMITED_DIR" && printf '%s %s\n' "$was" "$(reading_mtime "$1")" >"$f.$$" && mv -f -- "$f.$$" "$f"
}
# The windows of account ID still at a limit seen on it at NOW, with no reading
# since, one a line (five, seven); fails with none. No mark costs no process.
limited_until() { # ID NOW
  local w reset seen cur="" any=1
  [[ $1 =~ ^[0-9A-Za-z][0-9A-Za-z-]*$ ]] || return 1
  for w in five seven; do
    [[ -e $LIMITED_DIR/$1.$w ]] || continue
    { read -r reset seen <"$LIMITED_DIR/$1.$w"; } 2>/dev/null || continue
    { [[ $reset =~ ^[0-9]+$ ]] && (( reset > $2 )); } || continue
    [[ -n $cur ]] || cur=$(reading_mtime "$1")
    awk -v c="$cur" -v s="${seen:-0}" 'BEGIN { exit !(c + 0 <= s + 0) }' || continue
    echo "$w"; any=0
  done
  return "$any"
}

# A free engine's pool spent until its reset, as a refusal said (#849, #894):
# one line "RESET MARKED_AT SOURCE" in SPENT_DIR/ENGINE. fleet delegate writes
# it, and so does Copilot's errorOccurred hook (hooks/klepsydra-copilot-error.sh
# writes the same line), for any Copilot run. It holds until RESET passes or a
# run on that engine succeeds (spent_clear), whatever a quota reading says: the
# refusal is the primary signal.
SPENT_DIR=${FLEET_SPENT_DIR:-$FLEET_STATE/spent}
# Copilot's whole reply once the month's AI credits are gone (live 12-15,
# 12-17, 12-20: "You have exceeded your monthly quota (Request ID: ...)").
COPILOT_SPENT_RE='exceeded your monthly quota'
# The 1st of the month after NOW, 00:00 UTC: when Copilot's allowance resets
# (docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing).
month_reset() { date -u -d "$(date -u -d "@$1" +%Y-%m-01) +1 month" +%s; } # NOW
spent_mark() { # ENGINE RESET SOURCE
  [[ $1 =~ ^(agy|copilot)$ && $2 =~ ^[0-9]+$ && $3 =~ ^[a-z0-9_-]{1,32}$ ]] || return 1
  local f=$SPENT_DIR/$1
  mkdir -p -- "$SPENT_DIR" && printf '%s %s %s\n' "$2" "${FLEET_NOW:-$(date +%s)}" "$3" >"$f.$$" && mv -f -- "$f.$$" "$f"
}
# A run that answered: the mark goes, and so does a gauge reading the refusal
# wrote (fleet accounts writes the room afresh), so the strip never holds "out".
spent_clear() { # ENGINE
  [[ $1 =~ ^(agy|copilot)$ ]] || return 1
  rm -f -- "${SPENT_DIR:?}/$1"
  local r=${FLEET_COPILOT_READING:-$KLEPSYDRA_DIR/accounts/copilot-primary/fleet-accounts.json}
  [[ $1 == copilot && -f $r ]] && jq -e '.source == "refusal"' "$r" >/dev/null 2>&1 && rm -f -- "$r"
  return 0
}
# "RESET MARKED_AT SOURCE" while ENGINE is marked spent at NOW; fails otherwise.
spent_until() { # ENGINE NOW
  local reset at src
  [[ $1 =~ ^(agy|copilot)$ && -e $SPENT_DIR/$1 ]] || return 1
  { read -r reset at src <"$SPENT_DIR/$1"; } 2>/dev/null || return 1
  [[ $reset =~ ^[0-9]+$ && $at =~ ^[0-9]+$ ]] && (( reset > $2 )) || return 1
  echo "$reset $at ${src:-unknown}"
}
# Whether a Copilot run's TEXT is the monthly-quota refusal: a line that opens
# with it (after any bullet), not an answer that quotes it mid-sentence. If so,
# Copilot is marked spent until the 1st (SOURCE names who saw it).
copilot_refused() { # TEXT SOURCE
  grep -Eqi -- "^[^[:alnum:]]*(you have )?$COPILOT_SPENT_RE" <<<"$1" || return 1
  spent_mark copilot "$(month_reset "${FLEET_NOW:-$(date +%s)}")" "$2"
}

# Account ID's name as its readings give it (the gauge's), else its id.
account_label() { # ID
  local f l=""
  f=$(reading_of "$1") && l=$(jq -r '.label // empty' "$f" 2>/dev/null)
  printf '%s' "${l:-$1}"
}

# Account ID's room and resets from its newest reading, as "FIVE SEVEN FIVE_AT
# SEVEN_AT". Room is 100 less the percentage used, or 100 for a window that has
# reset, that the account does not have (a Team seat has no weekly window), or
# with no reading at all; a window at a limit seen on it is 0. A reset is
# its epoch, the limit mark's when one holds the window, "-" when unknown or past.
# room_resets_vars sets RR_FIVE RR_SEVEN RR_FIVE_AT RR_SEVEN_AT instead: no fork.
room_resets() { room_resets_vars "$@"; echo "$RR_FIVE $RR_SEVEN $RR_FIVE_AT $RR_SEVEN_AT"; } # ID NOW
room_resets_vars() { # ID NOW
  local f five=100 seven=100 five_at=- seven_at=- w r
  if f=$(reading_of "$1"); then
    read -r five seven five_at seven_at < <(jq -r --argjson now "$2" 'def room(w): if w == null or (w.resets_at // 0) <= $now then 100
        else 100 - (w.used_percentage // 0) end;
      def at(w): if (w.resets_at // 0) > $now then (w.resets_at | floor) else "-" end;
      "\(room(.windows.five_hour) | floor) \(room(.windows.seven_day) | floor) \(at(.windows.five_hour)) \(at(.windows.seven_day))"' "$f" 2>/dev/null)
    [[ $five =~ ^-?[0-9]+$ && $seven =~ ^-?[0-9]+$ ]] || five=100 seven=100
  fi
  for w in $(limited_until "$1" "$2"); do
    { read -r r _ <"$LIMITED_DIR/$1.$w"; } 2>/dev/null
    if [[ $w == five ]]; then five=0 five_at=${r:--}; else seven=0 seven_at=${r:--}; fi
  done
  [[ $five_at =~ ^[0-9]+$ ]] || five_at=-
  [[ $seven_at =~ ^[0-9]+$ ]] || seven_at=-
  RR_FIVE=$five RR_SEVEN=$seven RR_FIVE_AT=$five_at RR_SEVEN_AT=$seven_at
}
# Account ID's room, as "FIVE SEVEN" (room_resets).
headroom() { room_resets_vars "$1" "$2"; echo "$RR_FIVE $RR_SEVEN"; } # ID NOW

# Whether account ID has room to work at NOW: its five-hour window under
# FLEET_ROOM_PCT used and more of its week left than FLEET_WEEK_RESERVE_PCT.
id_has_room() { # ID NOW
  local five seven
  read -r five seven <<<"$(headroom "$1" "$2")"
  (( five > 100 - FLEET_ROOM_PCT && seven > FLEET_WEEK_RESERVE_PCT ))
}

# Run an account helper as the orchestrator: his own order, and the weekly reserve open to him.
as_heph() { FLEET_ACCOUNTS=$FLEET_HEPH_ACCOUNTS FLEET_WEEK_RESERVE_PCT=0 "$@"; } # CMD ARGS...

# The config folder to start on at NOW: the first logged-in folder in
# FLEET_ACCOUNTS with room (id_has_room: a spent weekly window reads as a full
# five-hour one once that lapses); when none has room, the one with the most:
# the tighter of its two windows first (either at its limit blocks every
# request, so a spent week is no room however empty the five hours), then the
# weekly window (it resets later), then the five-hour. A spent window counts
# as 0 however far past its limit, and a week inside the reserve as -1, so a
# worker waits on a spent account rather than take the orchestrator's reserve (with every
# account inside it, the best of those). Prints nothing when none is logged
# in. The orchestrator's pick is as_heph best_account.
best_account() { # NOW
  local dir id five seven low best="" best_low=0 best_five=0 best_seven=0
  for dir in $FLEET_ACCOUNTS; do
    id=$(account_of "$dir") || continue
    if id_has_room "$id" "$1"; then
      printf '%s' "$dir"
      return
    fi
    read -r five seven <<<"$(headroom "$id" "$1")"
    (( five < 0 )) && five=0
    if (( seven <= 0 )); then seven=0; elif (( seven <= FLEET_WEEK_RESERVE_PCT )); then seven=-1; fi
    low=$(( five < seven ? five : seven ))
    if [[ -z $best ]] || (( low > best_low || (low == best_low && (seven > best_seven || (seven == best_seven && five > best_five))) )); then
      best=$dir best_low=$low best_five=$five best_seven=$seven
    fi
  done
  printf '%s' "$best"
}

# A logged-in config folder other than DIR, on another account, with room at
# NOW: the first such in FLEET_ACCOUNTS. Fails when there is none.
room_elsewhere() { # DIR NOW
  local dir id mine
  mine=$(account_id_of "$1")
  for dir in $FLEET_ACCOUNTS; do
    [[ $dir == "$1" ]] && continue
    id=$(account_of "$dir") || continue
    [[ $id == "$mine" ]] && continue
    id_has_room "$id" "$2" && { printf '%s' "$dir"; return; }
  done
  return 1
}

# Whether account ID has room enough at NOW for a pane to move back to it: a
# reading at all (none says nothing), FLEET_BACK_ROOM_PCT of its five-hour
# window free and its week not spent.
back_room() { # ID NOW
  local five seven
  reading_of "$1" >/dev/null || return 1
  read -r five seven <<<"$(headroom "$1" "$2")"
  (( five >= FLEET_BACK_ROOM_PCT && seven > FLEET_WEEK_RESERVE_PCT ))
}

# PATHS (a PATH) without what belongs to one session or goes stale (#1021): the folders of
# Claude Code's plugins and guards, of temp folders, virtual environments and node_modules,
# and repeats. nvm's Node becomes the newest installed of its major version that has the same
# `claude` and `copilot` links: both are installed per Node. A Node since uninstalled becomes
# the newest of its major version with `claude`, else the newest.
services_path() { # PATHS
  local d v best bare c out="" seen=: base=$HOME/.nvm/versions/node
  local -a dirs
  IFS=: read -r -a dirs <<<"$1"
  for d in "${dirs[@]}"; do
    [[ $d == /* ]] || continue
    while [[ $d == */ ]]; do d=${d%/}; done
    [[ -n $d ]] || continue
    case $d/ in
      "$HOME"/.claude/local/ | "$HOME"/.claude/bin/ | "$HOME"/.claude-tools/bin/) ;; # programs' own, not a session's
      "$HOME"/.claude*/* | */.claude/worktrees/* | */.venv/* | */node_modules/.bin/) continue ;;
      "$HOME"/*) ;;
      /tmp/* | "${TMPDIR:-/tmp}"/*) continue ;;
    esac
    if [[ $d == "$base"/v*/bin ]]; then
      v=${d#"$base"/v} best=$d bare=""
      while IFS= read -r c; do
        [[ -x $c/node ]] || continue
        [[ ! -x $d/node && ! -e $c/claude ]] && { bare=$c; continue; }
        [[ -e $d/claude && ! -e $c/claude ]] && continue
        [[ -e $d/copilot && ! -e $c/copilot ]] && continue
        best=$c
      done < <(printf '%s\n' "$base/v${v%%.*}".*/bin | sort -V)
      [[ $best == "$d" && -n $bare ]] && best=$bare
      d=$best
    fi
    [[ $seen == *":$d:"* ]] && continue
    seen+=$d: out+=:$d
  done
  printf '%s' "${out#:}"
}

# The config folder the orchestrator runs on: his live session's process's
# CLAUDE_CONFIG_DIR (unset: the default), else orchestrator.config (written when
# fleet recover starts him or the resume service moves him), else the default.
heph_config() {
  local pid c env
  if pid=$(heph_pid) && env=${FLEET_PROC:-/proc}/$pid/environ && [[ -r $env ]]; then
    c=$(tr '\0' '\n' <"$env" | sed -n 's/^CLAUDE_CONFIG_DIR=//p' | tail -1)
  else
    c=$(cat "$FLEET_STATE/orchestrator.config" 2>/dev/null)
  fi
  nodir "${c:-$FLEET_DEFAULT_CONFIG}"
}

# A session's stamp in its live fleet file: when it last took a typed or phone
# prompt (prompt.at) and when its last turn started (turn_at, a task
# notification's too), so a turn begun since the stamp was read shows.
STAMP_JQ='"\(.prompt.at // "")/\(.turn_at // "")"'

# Whether session SID owes the wall's wrap-up an answer, printing its state:
# its answer file names the request on file (the app drops request.json an
# hour past the window) as asked, or as answered by a turn that has not
# stopped yet (no settled stamp), or cannot be read. The Stop hook asks by
# additionalContext, so the turn runs on while the fleet file says done.
wrapup_pending() { # SID
  local w=$KLEPSYDRA_DIR/wrapup r
  [[ -f $w/request.json && ! -L $w/request.json && -f $w/$1.json && ! -L $w/$1.json ]] || return 1
  r=$(jq -r '.id | strings' "$w/request.json" 2>/dev/null) && [[ -n $r ]] || return 1
  jq -er --arg r "$r" 'if .request != $r then empty
    elif .state == "asked" or ((.state == "ready" or .state == "blocked") and .settled == null) then .state
    else empty end' "$w/$1.json" 2>/dev/null && return 0
  # Ours but unreadable counts as owed: the hook writes it whole, so this is no state it left.
  jq -e . "$w/$1.json" >/dev/null 2>&1 || { echo unreadable; return 0; }
  return 1
}

# Whether the agent in PANE has finished its turn: its live fleet file
# (klepsydra's) says done, or stopped with only background work, and lists no
# background work still running, and no wrap-up answer is owed. Prints the session's stamp from the same
# read, for prompt_stamp comparisons.
# agy lists no background work: its live child shells (shells_live, which the
# hook and the resume service count) are its crew, as in view.rs.
AGY_IDLE_JQ='(.engine != "agy" or ((.shells_live // 0) == 0))'
# The crew a session file shows, as view.rs counts it, from $crew (its fresh
# entries) and $root (the file): agy's live shells are its crew, and a task it
# listed with none left has ended; Claude's count only caps the shells it named.
# shellcheck disable=SC2016 # jq's $vars, not the shell's
CREW_JQ='($root.shells_live) as $live
        | (if $root.engine == "agy" then ([$crew.shells, ($live // 0)] | max)
           elif ($live | type == "number") then ([$crew.shells, $live] | min)
           else $crew.shells end) as $shells
        | (if $root.engine == "agy" and $live == 0 then 0 else $crew.tasks end) as $tasks'

# A fleet file whose turn has ended with nothing left running, as turn_done
# reads it; keepalive's running workers are the sessions this is false for.
TURN_DONE_JQ='((.state == "done" or (.state == "working" and .reason == "background"))
    and ((.background // []) | length) == 0 and '"$AGY_IDLE_JQ"')'
# A fleet file whose turn is running now: working, and not only waiting on
# background work it started (keepalive's busy orchestrator).
# shellcheck disable=SC2034 # read by keepalive.sh
TURN_RUNNING_JQ='(.state == "working" and .reason != "background")'
# A session at work, from its fleet file ($now and $stale given; keepalive):
# nothing counts once it is $stale seconds old (a hung turn, a forgotten shell).
# The orchestrator: a turn running, or a subagent he started (a PR review runs
# as one, async), and never while he waits on AJ; background shells alone are a
# watcher, not work. A worker: a turn not ended (waiting on AJ, a job it
# watches, agy's live shells), unless it stopped on an error or never took a prompt.
# The hook stamps written_at on every write (a background entry keeps its first .at).
# shellcheck disable=SC2034,SC2016 # read by keepalive.sh; jq's $vars, not the shell's
FRESH_JQ='def fresh: (. // 0) >= $now - $stale;'
# A file's time: when it was last written, else when its state changed or it started.
# shellcheck disable=SC2034,SC2016
FILE_AT_JQ='(.written_at // .state_at // .started_at)'
# shellcheck disable=SC2034,SC2016
ORCH_AT_WORK_JQ="$FRESH_JQ"' ('"$FILE_AT_JQ"' | fresh) and .state != "needs_you" and ('"$TURN_RUNNING_JQ"'
  or any(.background[]?; .kind == "agent" and (.at | fresh)))'
# shellcheck disable=SC2034,SC2016
WORKER_AT_WORK_JQ="$FRESH_JQ"' (.state | IN("error", "new") | not) and ('"$TURN_DONE_JQ"' | not)
  and ('"$FILE_AT_JQ"' | fresh)'
# The words fleet doctor's engine and model checks use for an engine whose calls
# fail (fleet/doctor.sh; test_keepalive.sh holds the two to each other).
# shellcheck disable=SC2034 # read by keepalive.sh
ENGINE_DEAD_RE='not signed in|delegates fail'
turn_done() { # PANE [SID]: SID when the caller already has PANE's live session
  local sid=${2:-}
  [[ -n $sid ]] || sid=$(live_session "$1") || return 1
  ! wrapup_pending "$sid" >/dev/null || return 1
  jq -er "select($TURN_DONE_JQ) | $STAMP_JQ" "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null
}

# Whether the agent in PANE has finished its turn but keeps background work
# running (a job watcher, a CI monitor): turn_done waits on it forever.
turn_settled() { # PANE
  local sid
  sid=$(live_session "$1") || return 1
  jq -e '(.state == "done" or (.state == "working" and .reason == "background"))
    and (((.background // []) | length) > 0 or ('"$AGY_IDLE_JQ"' | not))' "$KLEPSYDRA_DIR/fleet/$sid.json" >/dev/null 2>&1
}

# How long a forgotten shell keeps a finished session working (view.rs: BACKGROUND_STALE_AFTER).
BACKGROUND_STALE_AFTER=3600
# An entry stamped this far ahead of the clock still counts (view.rs: BACKGROUND_AHEAD).
BACKGROUND_AHEAD=60

# Whether PANE runs active background work (view.rs: Crew), bounded by
# BACKGROUND_STALE_AFTER (3600 s) and capped by shells_live. Fails when the
# pane has no unique live session file or the file has no .background key, so
# callers fall back to screen grep.
pane_background() { # PANE [NOW]
  local sid f now=${2:-${FLEET_NOW:-$(date +%s)}}
  sid=$(live_session "$1") || return 1
  f=$KLEPSYDRA_DIR/fleet/$sid.json
  [[ -f $f && ! -L $f ]] || return 1
  jq -e --argjson now "$now" \
        --argjson stale "$BACKGROUND_STALE_AFTER" \
        --argjson ahead "$BACKGROUND_AHEAD" '
    select((has("background") and (.background | type == "array")) or .engine == "agy")
    | . as $root
    | (if ($root.state == "working" or $root.state == "needs_you") then
        (reduce (.background // [])[] as $b ({agents: 0, shells: 0, tasks: 0};
          if ($b | type == "object")
             and ($b.id | type == "string" and length > 0)
             and ($b.at | type == "number")
             and (($now - $b.at) >= -$ahead and ($now - $b.at) <= $stale) then
            if $b.kind == "agent" then .agents += 1
            elif $b.kind == "shell" then .shells += 1
            elif $b.kind == "task" then .tasks += 1
            else .
            end
          else .
          end
        )) as $crew
        | '"$CREW_JQ"'
        | select(($crew.agents + $shells + $tasks) > 0)
      else empty
      end)
  ' "$f" >/dev/null 2>&1
}

# Return a short string describing the session file state for PANE, for wake diagnostics.
pane_background_summary() { # PANE [NOW]
  local sid f now=${2:-${FLEET_NOW:-$(date +%s)}}
  if ! sid=$(live_session "$1"); then
    echo "no-live-session"
    return 0
  fi
  f=$KLEPSYDRA_DIR/fleet/$sid.json
  if [[ ! -f $f || -L $f ]]; then
    echo "no-session-file"
    return 0
  fi
  jq -r --argjson now "$now" \
        --argjson stale "$BACKGROUND_STALE_AFTER" \
        --argjson ahead "$BACKGROUND_AHEAD" '
    . as $root
    | if ((has("background") and (.background | type == "array")) or .engine == "agy") | not then
      "state=\(.state // "none"):no-background"
    elif .state != "working" and .state != "needs_you" then
      "state=\(.state // "none")"
    else
      (reduce (.background // [])[] as $b ({agents: 0, shells: 0, tasks: 0};
        if ($b | type == "object")
           and ($b.id | type == "string" and length > 0)
           and ($b.at | type == "number")
           and (($now - $b.at) >= -$ahead and ($now - $b.at) <= $stale) then
          if $b.kind == "agent" then .agents += 1
          elif $b.kind == "shell" then .shells += 1
          elif $b.kind == "task" then .tasks += 1
          else .
          end
        else .
        end
      )) as $crew
      | '"$CREW_JQ"'
      | "state=\(.state):crew=\($crew.agents + $shells + $tasks):bg=\((.background // []) | length):live=\($live // "none")"
    end' "$f" 2>/dev/null || echo "corrupt-session-file"
}

# Whether the orchestrator in PANE has finished its turn with only pane
# watchers (watch-panes.sh) in the background: a successor starts them again,
# so they never hold a move back. Prints its stamp, as turn_done does.
watchers_only() { # PANE
  local sid
  sid=$(live_session "$1") || return 1
  ! wrapup_pending "$sid" >/dev/null || return 1
  jq -er 'select((.state == "done" or (.state == "working" and .reason == "background"))
    and ((.background // []) | length) > 0
    and all(.background[]; .kind == "shell" and .watcher == true)) | '"$STAMP_JQ" "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null
}

# The panes the watchers of the session in PANE watch (the hook's `watch`),
# one a line; fails when no watcher recorded them (an older entry).
watched_panes() { # PANE
  local sid
  sid=$(live_session "$1") || return 1
  jq -er '[(.background // [])[] | select(.watcher == true)] as $w
    | if ($w | length) > 0 and all($w[]; .watch | type == "array") then [$w[].watch[]] | unique | .[] else error("none") end' \
    "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null || [[ $? == 4 ]]
}

# How many pane watchers the session in PANE runs in the background.
watcher_count() { # PANE
  local sid
  sid=$(live_session "$1") || { echo 0; return; }
  jq -r '[(.background // [])[] | select(.watcher == true)] | length' "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null || echo 0
}

# Whether the agent in PANE answered a move-back request sent at ASKED with a
# reply whose first line is READY-TO-MOVE alone (bold or code marks aside), and
# finished that turn, with no turn since (a later one, a task notification's,
# voids it until the next ask). Prints its stamp, as turn_done does.
ready_to_move() { # PANE ASKED
  local sid
  [[ $2 =~ ^[0-9]+$ ]] || return 1
  sid=$(live_session "$1") || return 1
  ! wrapup_pending "$sid" >/dev/null || return 1
  jq -er --argjson asked "$2" 'select((.state == "done" or (.state == "working" and .reason == "background"))
    and (.reply.at // 0) >= $asked and (.reply.at // 0) >= (.turn_at // 0)
    and ((.reply.text // "") | split("\n") | map(select(test("\\S"))) | (.[0] // "")
      | gsub("[*`]"; "") | gsub("^\\s+|\\s+$"; "")) == "READY-TO-MOVE")
    | '"$STAMP_JQ" "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null
}

# The config folder pane PANE runs on: its registry row's (column 6), else the default.
pane_config() { # PANE
  local c
  c=$(reg_field "$1" 6)
  printf '%s' "${c:-$FLEET_DEFAULT_CONFIG}"
}

# The env(1) arguments that start claude on config folder DIR; the default
# unsets CLAUDE_CONFIG_DIR, which a caller on the second folder would pass on.
config_env() { # DIR
  if [[ $1 == "$FLEET_DEFAULT_CONFIG" ]]; then printf -- '-u CLAUDE_CONFIG_DIR '; else printf 'CLAUDE_CONFIG_DIR=%q ' "$1"; fi
}

# Subscription first. Interactive sessions run only on a claude.ai login;
# an API credential runs only one-shot `claude -p` jobs (`fleet headless`).
# Claude Code picks ANTHROPIC_AUTH_TOKEN, then ANTHROPIC_API_KEY, then the
# settings' apiKeyHelper, then a profile named in ANTHROPIC_PROFILE, all above
# the /login subscription (code.claude.com/docs/en/authentication, "Authentication
# precedence"), so each of them must stay out of an interactive session's start.
# --- outside api: identical in hooks/klepsydra-launch.sh and fleet/lib.sh ---
# What an environment may hold that sends a session's requests elsewhere, or signs them with
# another credential. A tmux server keeps the environment of whoever started it and gives it to
# every later pane, so a variable meant for one command would reach sessions started days after.
# Each start drops these. Claude Code reads the ones meant for it from its config folder's
# settings.json, `env`, which its docs name as the one place that reaches every session.
# By purpose, from Claude Code's own list: how a request is signed; which address, cloud or
# account it goes to; and the way there (proxies, and the certificates that vouch for one).
# research(2026-12): code.claude.com/docs/en/env-vars, /network-config, /authentication;
# platform.claude.com/docs/en/manage-claude/wif-reference
API_ENV=(ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_PROFILE ANTHROPIC_CONFIG_DIR ANTHROPIC_CUSTOM_HEADERS
  ANTHROPIC_FEDERATION_RULE_ID ANTHROPIC_IDENTITY_TOKEN ANTHROPIC_IDENTITY_TOKEN_FILE ANTHROPIC_ORGANIZATION_ID
  ANTHROPIC_SERVICE_ACCOUNT_ID ANTHROPIC_WORKSPACE_ID
  CLAUDE_CODE_OAUTH_TOKEN CLAUDE_CODE_OAUTH_REFRESH_TOKEN CLAUDE_CODE_OAUTH_SCOPES
  ANTHROPIC_AWS_API_KEY ANTHROPIC_FOUNDRY_API_KEY ANTHROPIC_FOUNDRY_AUTH_TOKEN AWS_BEARER_TOKEN_BEDROCK
  ANTHROPIC_BASE_URL ANTHROPIC_AWS_BASE_URL ANTHROPIC_AWS_WORKSPACE_ID ANTHROPIC_BEDROCK_BASE_URL
  ANTHROPIC_BEDROCK_MANTLE_BASE_URL ANTHROPIC_FOUNDRY_BASE_URL ANTHROPIC_FOUNDRY_RESOURCE
  ANTHROPIC_GOOGLE_CLOUD_BASE_URL ANTHROPIC_GOOGLE_CLOUD_LOCATION ANTHROPIC_GOOGLE_CLOUD_PROJECT
  ANTHROPIC_GOOGLE_CLOUD_WORKSPACE_ID ANTHROPIC_VERTEX_BASE_URL ANTHROPIC_VERTEX_PROJECT_ID
  CLAUDE_CODE_USE_ANTHROPIC_AWS CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD CLAUDE_CODE_USE_BEDROCK
  CLAUDE_CODE_USE_FOUNDRY CLAUDE_CODE_USE_MANTLE CLAUDE_CODE_USE_VERTEX
  CLAUDE_CODE_SKIP_ANTHROPIC_AWS_AUTH CLAUDE_CODE_SKIP_ANTHROPIC_GOOGLE_CLOUD_AUTH CLAUDE_CODE_SKIP_BEDROCK_AUTH
  CLAUDE_CODE_SKIP_FOUNDRY_AUTH CLAUDE_CODE_SKIP_MANTLE_AUTH CLAUDE_CODE_SKIP_VERTEX_AUTH
  CLAUDE_CODE_GOOGLE_CREDENTIAL_HOSTS CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST)
NET_ENV=(HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy
  CLAUDE_CODE_PROXY_RESOLVES_HOSTS CLAUDE_CODE_CERT_STORE NODE_EXTRA_CA_CERTS NODE_TLS_REJECT_UNAUTHORIZED
  CLAUDE_CODE_CLIENT_CERT CLAUDE_CODE_CLIENT_KEY CLAUDE_CODE_CLIENT_KEY_PASSPHRASE)
# shellcheck disable=SC2034 # lib.sh's is read by launch.sh and headless.sh
printf -v NO_KEY_ENV -- '-u %s ' "${API_ENV[@]}" "${NET_ENV[@]}" # as env(1) takes them
# What agy and Copilot start with: these names, and nothing else of this shell's. Where each group
# comes from stands beside it; docs/engines.md, "What an engine starts with", has the same for a reader.
# research(2026-12): `copilot help environment` (CLI 1.0), `agy --help`, and agy's change log,
# github.com/google-antigravity/antigravity-cli/blob/main/CHANGELOG.md
ENGINE_KEEP=(
  # the user, the shell and the language: POSIX, "Environment Variables"
  PATH HOME USER LOGNAME SHELL PWD SHLVL TMPDIR TZ LANG LANGUAGE
  # the screen: both read how many colors and which pictures it can show, and that tmux is around them
  TERM COLORTERM TERM_PROGRAM TERM_PROGRAM_VERSION NO_COLOR TMUX TMUX_PANE
  # the desktop: a browser for a sign-in page, an editor for a long prompt, the keyring over D-Bus,
  # and ssh's own three, by which agy picks where its login is kept
  DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS WSLENV BROWSER EDITOR VISUAL
  SSH_CONNECTION SSH_CLIENT SSH_TTY
  # where each keeps its own files (GEMINI_CONFIG_DIR is what klepsydra's own scripts read for agy's),
  # and whether it updates itself
  COPILOT_HOME COPILOT_CACHE_HOME COPILOT_AUTO_UPDATE GEMINI_CONFIG_DIR AGY_CLI_DISABLE_AUTO_UPDATE
  # klepsydra's hooks (klepsydra-engine.sh, -fleet.sh, -pr-gate.sh, -copilot-error.sh, -guards.sh,
  # and the status line), and what they ask of `fleet` and gh
  KLEPSYDRA_DIR KLEPSYDRA_STATE KLEPSYDRA_CAST KLEPSYDRA_AGENT KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS
  KLEPSYDRA_TMUX_SOCKET KLEPSYDRA_FLEET_HOOK KLEPSYDRA_FLEET_CMD KLEPSYDRA_FLEET_LIB KLEPSYDRA_LOCK_WAIT_S
  KLEPSYDRA_ASK_WATCH KLEPSYDRA_ASK_TICK KLEPSYDRA_ASK_MAX KLEPSYDRA_PROC KLEPSYDRA_BOOT_ID
  KLEPSYDRA_HOSTNAME KLEPSYDRA_NOW KLEPSYDRA_PID
  FLEET_STATE FLEET_SPENT_DIR FLEET_BIN FLEET_LOG FLEET_GH FLEET_REVIEW_CAP FLEET_TECHNE_TOML
  FLEET_PUSH_GUARD_TIMEOUT GH_CONFIG_DIR CLAUDE_CONFIG_DIR CLAUDE_CODE_SHELL CLAUDE_CODE_SHELL_PREFIX
  # phylax's hooks (techne): its options, which hooks.json of its agy plugin reads, and the trace
  CLAUDE_PLUGIN_OPTION_BLOCK_ATTRIBUTION_TRAILERS CLAUDE_PLUGIN_OPTION_BLOCK_COMMITS_MD
  CLAUDE_PLUGIN_OPTION_WARN_MAIN_CHECKOUT_COMMIT CLAUDE_PLUGIN_OPTION_BLOCK_SECRETS
  CLAUDE_PLUGIN_OPTION_BLOCK_LONG_BODIES CLAUDE_PLUGIN_OPTION_BLOCK_SKIPPED_HOOKS
  CLAUDE_PLUGIN_OPTION_BLOCK_PIPED_GATE CLAUDE_PLUGIN_OPTION_BLOCK_BACKGROUND_LOOPS
  CLAUDE_PLUGIN_OPTION_BLOCK_PKILL_FULL CLAUDE_PLUGIN_OPTION_REQUIRE_SUBAGENT_MODEL
  CLAUDE_PLUGIN_OPTION_EMAIL_GREETING CLAUDE_PLUGIN_OPTION_EMAIL_TIMEZONE
  CLAUDE_PLUGIN_OPTION_CHECK_SENT_DRAFTS CLAUDE_PLUGIN_OPTION_RESTART_ON_UPDATE
  CLAUDE_PLUGIN_OPTION_BUDGET_MODE CLAUDE_PLUGIN_OPTION_BUDGET_LEAN_PACE
  CLAUDE_PLUGIN_OPTION_BUDGET_LEAN_USED CLAUDE_PLUGIN_OPTION_BUDGET_FRUGAL_PACE
  CLAUDE_PLUGIN_OPTION_BUDGET_FRUGAL_USED CLAUDE_PLUGIN_OPTION_BUDGET_STATE_FILE
  PHYLAX_BUDGET PHYLAX_BUDGET_ROLE TRACEPARENT
  # keryx's hook: its settings (config.py) and what it reads of the session, so a quiet one stays quiet
  KERYX_ENABLED KERYX_VOICE KERYX_DISTINCT_VOICES KERYX_SPEAK_ONLY KERYX_SPEED KERYX_LOUDNESS KERYX_MODEL
  KERYX_OLLAMA_HOST KERYX_KEEP_ALIVE KERYX_MIN_FREE_RAM_MB KERYX_MIN_FREE_VRAM_MB KERYX_DUCK_APPS
  KERYX_DUCK_RATIO KERYX_SPEAKING_SIGNAL KERYX_REPLY_CLIPS KERYX_AUDIO_DIR KERYX_LOG_LEVEL CLAUDE_CODE_ENTRYPOINT)
# The names in TEXT, as FLEET_ENGINE_PASS holds them (spaces or commas between), one a line. What is
# no variable's name is left out, and so are engine_env's own.
engine_names() { # TEXT
  local w
  local -a words=()
  IFS=$' \t\n,' read -r -d '' -a words <<<"$1"
  for w in "${words[@]}"; do
    [[ $w != [A-Za-z_]* || $w == *[!A-Za-z0-9_]* || $w == ee_* ]] || printf '%s\n' "$w"
  done
}
# The `env` of DIR's settings.json, NAME=VALUE a line; a value that spans lines is left out.
engine_settings() { # DIR
  jq -r '(.env // {}) | to_entries[] | select((.key | test("^[A-Za-z_][A-Za-z0-9_]*$")) and (.value | type == "string" or type == "number"))
    | "\(.key)=\(.value)" | select(test("\n") | not)' "$1/settings.json" 2>/dev/null
}
# FLEET_ENGINE_PASS for a window's command line, which anyone on the PC can read: only the names of
# variables set here or in DIR's settings, so a value typed among them by mistake goes nowhere.
engine_pass() { # DIR
  local ee_n ee_out="" ee_has
  ee_has=$'\n'$(engine_settings "$1")
  while IFS= read -r ee_n; do
    [[ -z ${!ee_n+set} && $ee_has != *$'\n'"$ee_n="* ]] || ee_out+=",$ee_n"
  done < <(engine_names "${FLEET_ENGINE_PASS-}")
  printf '%s' "${ee_out#,}"
}
# Runs CMD in place of this shell, with the environment an engine gets: ENGINE_KEEP, every LC_*, XDG_*
# and WSL_*, and the owner's extra names (FLEET_ENGINE_PASS, here or in the `env` of DIR's
# settings.json). agy and Copilot read no settings.json, so the proxy and certificate variables that
# file sets, and the extra names it sets, get its values: one file says it for every engine.
# The rest goes by env(1), at the exec: bash cannot unset a name that is no identifier, such as an
# exported function's, and this shell keeps all it needs until then. Only names are on a command
# line, which anyone on the PC can read. Call it in a subshell, or last.
engine_env() { # DIR CMD...
  local ee_dir=$1 ee_v ee_n
  local -a ee_all=() ee_drop=() ee_gone=() ee_set=() ee_pass=()
  local -A ee_keep=() ee_has=()
  shift
  mapfile -d '' -t ee_all < <(exec env -0 2>/dev/null)
  if ! wait "$!" || (( ! ${#ee_all[@]} )); then
    echo "error: the variables of this shell could not be read, so $1 was not started" >&2
    exit 1
  fi
  while IFS= read -r ee_v; do [[ $ee_v != *=* ]] || ee_has[${ee_v%%=*}]=${ee_v#*=}; done < <(engine_settings "$ee_dir")
  mapfile -t ee_pass < <(engine_names "${FLEET_ENGINE_PASS-} ${ee_has[FLEET_ENGINE_PASS]-}")
  for ee_n in "${ENGINE_KEEP[@]}" "${ee_pass[@]}"; do ee_keep[$ee_n]=1; done
  for ee_n in "${NET_ENV[@]}" "${ee_pass[@]}"; do
    [[ -n ${ee_has[$ee_n]+set} ]] || continue
    ee_set+=("$ee_n=${ee_has[$ee_n]}") ee_keep[$ee_n]=1
  done
  # Copilot would read the login shell's profile for its commands, and take every name it exports.
  ee_set+=(COPILOT_DISABLE_LOGIN_SHELL_ENV=1) ee_keep[COPILOT_DISABLE_LOGIN_SHELL_ENV]=1
  for ee_v in "${ee_all[@]}"; do
    ee_n=${ee_v%%=*}
    case $ee_n in
      *[!A-Za-z0-9_]*) ;;
      LC_* | XDG_* | WSL_*) continue ;;
      *) [[ -z ${ee_keep[$ee_n]-} ]] || continue ;;
    esac
    ee_drop+=("--unset=$ee_n") ee_gone+=("$ee_n")
  done
  engine_env_said "${ee_gone[@]}"
  export "${ee_set[@]}"
  exec env "${ee_drop[@]}" "$@"
}
# One INFO line when a start leaves out a name that none before it did: the count and the names, never
# a value. $FLEET_STATE/engine-env.names keeps those already said, so most starts say nothing.
engine_env_said() { # NAME...
  local f=${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator} n odd=0
  local -a ee_new=() ee_old=()
  local -A ee_said=()
  [[ -d $f ]] || return 0
  f+=/engine-env.names
  [[ ! -f $f ]] || mapfile -t ee_old 2>/dev/null <"$f"
  (( ${#ee_old[@]} < 2000 )) || return 0 # names made anew at each start: no more of them
  for n in "${ee_old[@]}"; do [[ -z $n ]] || ee_said[$n]=1; done
  for n in "$@"; do
    # A name of another form may hold anything, a new line too: counted, not written.
    if [[ $n == *[!A-Za-z0-9_]* ]] || (( ${#n} > 80 )); then odd=$((odd + 1)); continue; fi
    [[ -n ${ee_said[$n]-} || $n == _ ]] || ee_new+=("$n")
  done
  (( ${#ee_new[@]} )) || return 0
  { printf '%s\n' "${ee_new[@]}" >>"$f"; } 2>/dev/null || return 0
  flog INFO "variables an engine now starts without" event=fleet.engine.names_dropped count:="${#ee_new[@]}" names="${ee_new[*]}" odd:="$odd" 2>/dev/null # an engine's stderr is read for its limits
}
# --- end outside api ---
# The config folder headless jobs run on: its settings.json holds an apiKeyHelper
# that prints the ant profile's short-lived access token.
FLEET_HEADLESS_CONFIG=$(nodir "${FLEET_HEADLESS_CONFIG:-$HOME/.claude-api}")
FLEET_HEADLESS_PROFILE=${FLEET_HEADLESS_PROFILE:-ldqis}
# Whether settings (a file, or inline JSON as --settings takes it) set an API
# credential: an apiKeyHelper, or one of the variables above in its env block.
# The tray's launcher (hooks/klepsydra-launch.sh) holds the same filter.
KEY_JQ='(.apiKeyHelper // "" | tostring | length > 0) or ((.env // {}) | has("ANTHROPIC_API_KEY") or has("ANTHROPIC_AUTH_TOKEN") or has("ANTHROPIC_PROFILE"))'
key_settings() { # FILE-OR-JSON
  local s=$1
  [[ -f $s ]] && s=$(cat -- "$s" 2>/dev/null)
  jq -e "$KEY_JQ" <<<"$s" >/dev/null 2>&1
}
# Whether config folder DIR's user settings set an API credential.
key_config() { key_settings "$1/settings.json"; } # DIR
# Every settings file an interactive session started on config folder DIR in
# folder FOLDER reads, besides --settings: user, project, local project and
# managed (code.claude.com/docs/en/settings, "Settings files").
session_settings() { # DIR FOLDER
  printf '%s\n' "$1/settings.json" "$2/.claude/settings.json" "$2/.claude/settings.local.json" \
    "${KLEPSYDRA_MANAGED_SETTINGS:-/etc/claude-code/managed-settings.json}"
}
# The first of those files that sets an API credential; fails when none does.
keyed_settings() { # DIR FOLDER
  local f
  while IFS= read -r f; do [[ -f $f ]] && key_settings "$f" && { printf '%s' "$f"; return 0; }; done < <(session_settings "$1" "$2")
  return 1
}
# Appends to ARRAY an `env -u NAME` pair for every exported ANTHROPIC_* and
# CLAUDE_CODE_* variable, so the jobs and the login check see the same ant
# config folder and profile, and no caller's key, base URL or session id
# outranks or confuses the helper.
credential_unsets() { # ARRAY
  local -n _unsets=$1
  local v
  while IFS= read -r v; do [[ $v == CLAUDE_CODE_* || $v == ANTHROPIC_* ]] && _unsets+=(-u "$v"); done < <(compgen -e)
}
# Whether ant can hand a job a token for FLEET_HEADLESS_PROFILE, by running the
# jobs' apiKeyHelper command in their environment (ant 2.9.0): exit 1 without a
# login. With an expired token it cannot refresh (refresh failed, or no refresh
# token stored), ant warns "expired at", prints the dead token and exits 0, so
# that warning counts as no login; a failed early refresh ("expires at") still
# hands out a valid token. 124: no answer within FLEET_ANT_TIMEOUT seconds
# (default 15). The token is never printed.
headless_login() {
  local -a unsets=()
  local e rc=0 secs=${FLEET_ANT_TIMEOUT:-15}
  [[ $secs =~ ^[1-9][0-9]{0,3}$ ]] || secs=15
  credential_unsets unsets
  e=$(timeout "$secs" env "${unsets[@]}" "${FLEET_ANT:-ant}" --profile "$FLEET_HEADLESS_PROFILE" \
    auth print-credentials --access-token 2>&1 >/dev/null) || rc=$?
  (( rc )) && return "$rc"
  [[ ${e,,} != *" expired at "* ]]
}

# The credit's spend limit. Past a spend limit set on the organization
# or a workspace, the API answers 400 "You have reached your specified
# [workspace ]API usage limits. You will regain access on 2026-12-01 at 00:00
# UTC." (platform.claude.com/docs/en/api/rate-limits), and claude -p ends its
# run on it with an error result. No resume gets past it.
CREDIT_RE='reached your specified (workspace )?API usage limits'
# Whether RESULT (a stream-json result message) is that error: an error result
# with status 400 whose text names the limit. A report quoting
# the message is no error, and a 429 rate limit or 529 overload names no limit.
credit_spent() { # RESULT
  jq -e --arg re "$CREDIT_RE" '.is_error == true and .api_error_status == 400
    and (.result // "" | tostring | test($re))' <<<"$1" >/dev/null 2>&1
}
# When the limit in TEXT lifts: "EPOCH known", or "EPOCH unknown" when TEXT
# names no date and time it can read, which is then the 1st of the month after
# NOW, 00:00 UTC.
credit_reset() { # TEXT NOW
  local at
  if [[ $1 =~ regain\ access\ on\ ([0-9]{4}-[0-9]{2}-[0-9]{2})\ at\ ([0-9]{2}:[0-9]{2})\ UTC ]] &&
    at=$(date -u -d "${BASH_REMATCH[1]} ${BASH_REMATCH[2]} UTC" +%s 2>/dev/null) && [[ $at =~ ^[0-9]+$ ]]; then
    printf '%s known\n' "$at"
  else
    printf '%s unknown\n' "$(date -u -d "$(date -u -d "@$2" +%Y-%m-01) +1 month" +%s)"
  fi
}
# The limit a headless job last hit, while it holds at NOW. Of the ledger's
# credit-exhausted lines, the newest stands until a job that started once it
# ended (or, with no end to read, any later one) succeeds, as one started with
# FLEET_HEADLESS_IGNORE_CREDIT=1 once the limit was raised; a job that started
# before it ended says nothing about it.
# Prints "EPOCH known|unknown JOB ENDED" and succeeds while that reset is
# ahead. A record with no reset it can read holds to the 1st of the month
# after it ended; one with no end it can read either blocks nothing: it prints
# "? unknown JOB ENDED" and returns 2. Otherwise returns 1.
credit_out() { # NOW
  local f=$FLEET_STATE/headless/ledger.jsonl at known job ended endep
  [[ -s $f ]] || return 1
  read -r at known job ended endep < <(jq -rnR 'def ep: try (tostring | fromdateiso8601) catch null;
      reduce (inputs | fromjson? | objects | select(.result == "credit-exhausted" or .result == "success")) as $l (null;
        if $l.result == "credit-exhausted" then $l
        elif . != null and ($l.started_at | ep) != null
          and ((.ended_at | ep) == null or ($l.started_at | ep) >= (.ended_at | ep)) then null
        else . end)
      | select(. != null)
      | "\(.credit_reset | ep // "?") \(if .credit_reset_known == true then "known" else "unknown" end) \(.name // "?" | tostring | gsub("\\s"; "_")) \(.ended_at // "?" | tostring | gsub("\\s"; "_")) \(.ended_at | ep // "?")"' "$f" 2>/dev/null)
  [[ -n ${at:-} ]] || return 1
  if ! [[ $at =~ ^[0-9]+$ ]]; then
    [[ $endep =~ ^[0-9]+$ ]] || { printf '? unknown %s %s\n' "$job" "$ended"; return 2; }
    read -r at known < <(credit_reset "" "$endep")
  fi
  (( $1 < at )) || return 1
  printf '%s %s %s %s\n' "$at" "$known" "$job" "$ended"
}
# EPOCH as the error gave it and in local time, with the rule for an unknown one.
credit_label() { # EPOCH known|unknown
  local s
  s="$(date -u -d "@$1" '+%Y-%m-%d %H:%M UTC') ($(date -d "@$1" '+%Y-%m-%d %H:%M %Z') here)"
  [[ $2 == known ]] || s+=", taken as the 1st of the month after the error, 00:00 UTC, since it named no reset time"
  printf '%s' "$s"
}

# Claude Code's dialog on /exit while background work runs ("Exit and stop tasks" first), standing
# where the input box was: a transcript that only quotes its title is no dialog. Its key
# hints are lower case from 2.1.341.
exit_dialog() {
  local tail
  has_input_box "$1" && return 1
  tail=$(plain <<<"$1" | grep -v '^[[:space:]]*$' | tail -12)
  grep -q '^ *Background work is running' <<<"$tail" && grep -q '[Ee]sc to cancel' <<<"$tail"
}
no_exit_dialog() { ! exit_dialog "$1"; }

# /exit the claude in PANE and close the pane once it has gone, or after FLEET_RETIRE_WAIT s (30).
# With INTERRUPT (a pane this pass just launched, busy on its brief), its turn
# is stopped first. A pane it cannot type /exit into is left running. The
# dialog /exit opens while background work runs (crons, shells, the pane
# watcher) is answered with its first option, "Exit and stop tasks": the
# successor has taken that work over.
retire() { # PANE [INTERRUPT]
  if [[ ${2:-} == interrupt ]] && busy "$(screen "$1")"; then
    t send-keys -t "$1" Escape
    wait_for "$1" 15 not_busy || true
    # Interrupted before any reply, Claude Code puts the brief back in the box;
    # one C-c clears a box with text in it (an empty box would ask to exit).
    holds_input "$(screen "$1")" && t send-keys -t "$1" C-c
    wait_for "$1" 5 idle_empty || true
  elif [[ ${2:-} == interrupt ]] && holds_input "$(screen "$1")"; then
    # A brief that was pasted but never sent sits in the box: clear it, or /exit cannot go in.
    t send-keys -t "$1" C-c
    wait_for "$1" 5 idle_empty || true
  fi
  local rc=0
  if ! leave_modes "$1"; then
    flog WARN "could not type /exit: the pane stays in a tmux mode; the pane is left running" event=fleet.pane.exit_not_typed pane="$1"
    return 76
  fi
  pane_locked "$1" type_enter "$1" "/exit" || rc=$?
  if (( rc == 75 )); then
    flog WARN "could not type /exit: another script holds the pane's typing lock; the pane is left running" event=fleet.pane.exit_not_typed pane="$1"
    return 75
  elif (( rc )); then
    # What the screen showed around the box (never the box's own text), so the
    # next refusal says why.
    local seen above NEAR=()
    seen=$(screen "$1")
    screen_parse "$seen"
    nonblank_tail 6 "$ABOVE"
    above=$(printf '%s\n' "${NEAR[@]}")
    flog ERROR "could not type /exit" event=fleet.pane.exit_not_typed pane="$1" \
      box="$SCR_BOX" input_chars="${#SCR_INPUT}" above="$above" below="$BELOW"
    return 1
  fi
  RETIRE_ANSWERED=0
  local RETIRE_FROM=$SECONDS
  poll_until "${FLEET_RETIRE_WAIT:-30}" retire_step "$1" && return 0
  kill_pane_reaped "$1"
}
# One look of retire's: succeeds once PANE has gone; the dialog /exit opened is answered once.
retire_step() { # PANE
  pane_listed "$1" || return 0
  if (( !RETIRE_ANSWERED )) && exit_dialog "$(screen "$1")"; then
    t send-keys -t "$1" Enter
    RETIRE_ANSWERED=1
    flog INFO "retire: answered Exit and stop tasks" event=fleet.pane.exit_answered pane="$1" after_s="$((SECONDS - RETIRE_FROM))"
  fi
  return 1
}

# A pane in a tmux mode (copy mode, after a scroll) takes keys as mode commands,
# so /exit would never reach its box: leave the mode first. The twin of
# hooks/klepsydra-launch.sh's leave_modes, which cannot source this file.
leave_modes() { # PANE: fails while it stays in one (tree-mode takes no key without a client)
  local n
  for n in 1 2 3 4 5 6; do
    [[ $(t display-message -p -t "$1" '#{pane_in_mode}' 2>/dev/null) == 1 ]] || return 0
    (( n < 6 )) || break
    # Copy and view mode take a cancel; another mode (tree-mode) its q. Never
    # both, so a mode that ended meanwhile gets no q typed into the box.
    case $(t display-message -p -t "$1" '#{pane_mode}' 2>/dev/null) in
      copy-mode | view-mode) t send-keys -t "$1" -X cancel 2>/dev/null ;;
      ?*) t send-keys -t "$1" q 2>/dev/null ;;
    esac
  done
  return 1
}

# Move the view from pane OLD to pane NEW: when OLD's window is the one
# its session shows, NEW's window is selected (a client that attaches later
# lands there), and every attached client showing OLD's pane or window is
# switched to NEW (switch-client -c, so a client on another session follows
# too). Each client moved is logged as fleet.view.moved, each still showing OLD
# after its switch as fleet.view.stuck. Prints how many moved, the
# session's own view counted as one when no client is attached.
view_follow() { # OLD NEW WHY
  local old=$1 new=$2 why=${3:-} ow c cp cw now n=0 session=0
  [[ $old =~ ^%[0-9]+$ && $new =~ ^%[0-9]+$ && $old != "$new" ]] || { echo 0; return 0; }
  ow=$(t display-message -p -t "$old" '#{window_id}' 2>/dev/null)
  # Only in OLD's own session: selected in another, it would move a client
  # watching that session while OLD's still shows OLD.
  if in_view "$old" &&
    [[ $(t display-message -p -t "$old" '#{session_id}' 2>/dev/null) == "$(t display-message -p -t "$new" '#{session_id}' 2>/dev/null)" ]] &&
    t select-window -t "$new" 2>/dev/null; then
    session=1
  fi
  while IFS=$'\t' read -r c cp cw; do
    [[ -n $c ]] || continue
    [[ $cp == "$old" || ( -n $ow && $cw == "$ow" ) || ( $session == 1 && $cp == "$new" ) ]] || continue
    [[ $cp == "$new" ]] || t switch-client -c "$c" -t "$new" 2>/dev/null
    now=$(t display-message -p -c "$c" '#{pane_id}' 2>/dev/null)
    if [[ $now == "$new" ]]; then
      n=$((n + 1))
      flog INFO "view: the client now shows the successor" event=fleet.view.moved client="$c" from="$old" to="$new" why="$why"
    else
      flog WARN "view: the client still shows the old pane" event=fleet.view.stuck client="$c" from="$old" to="$new" now="${now:-none}" why="$why"
    fi
  done < <(t list-clients -F "#{client_name}"$'\t'"#{pane_id}"$'\t'"#{window_id}" 2>/dev/null)
  if (( session && n == 0 )); then
    n=1
    flog INFO "view: the session shows the successor (no client attached)" event=fleet.view.moved client=none from="$old" to="$new" why="$why"
  fi
  echo "$n"
}

# Retire OLD for its successor NEW, which opened behind: when AJ is
# watching OLD, NEW comes into view first, before OLD closes, since tmux then
# makes another window active, and a sibling replacement would read that one
# as watched. An OLD that will not exit is put back in view, only
# while NEW still is: AJ may have moved on during retire's wait. Fails only when
# OLD still runs; one that exited as retire gave up is gone all the same.
# With "kill", an OLD that refused /exit is killed instead when its box shows
# only what the fleet put there (killable): its work went to NEW, and left
# running it would hold a worker-cap slot beside it. A pane another
# script was typing into (the lock not had) or one holding AJ's text stays.
retire_into() { # OLD NEW [kill CARRIED STAMP]
  local viewed=0 rc=0
  viewed=$(view_follow "$1" "$2" retire)
  retire "$1" || rc=$?
  (( rc == 0 )) && return 0
  pane_listed "$1" || return 0
  if [[ ${3:-} == kill ]] && (( rc == 1 )); then
    # Checked and killed under the pane's typing lock, so no script types in between.
    if pane_locked "$1" kill_old "$1" "${4:-}" "${5:-}"; then
      flog WARN "the old pane would not take /exit; killed, its work is in the fresh session" event=fleet.pane.killed pane="$1" new_pane="$2"
      return 0
    fi
    pane_listed "$1" || return 0
  fi
  # The old pane stays: the view goes back to it.
  (( viewed )) && view_follow "$2" "$1" "the old pane stayed" >/dev/null
  return 1
}

# Kill PANE if killable, and see its processes end: Claude Code handles SIGHUP in
# its event loop, so a hung one would outlive its pane and keep its cap slot. The
# pane's own process and its children, read before the kill, get SIGKILL after 5 s.
kill_old() { # PANE CARRIED STAMP
  killable "$1" "$2" "$3" || return 1
  kill_pane_reaped "$1"
}

# Kill PANE and see its processes end, for every path that kills a fleet pane:
# Claude Code handles SIGHUP in its event loop, so a hung one would outlive its
# pane and keep its cap slot. The pane's own process and its children, read
# before the kill, get SIGKILL if still alive after 5 s. Fails when the pane
# could not be killed.
kill_pane_reaped() { # PANE
  local top pids="" pid alive _
  top=$(t display-message -p -t "$1" '#{pane_pid}' 2>/dev/null)
  [[ $top =~ ^[1-9][0-9]*$ ]] && pids="$top $(ps -o pid= --ppid "$top" 2>/dev/null | tr -s ' \n' ' ')"
  t kill-pane -t "$1" 2>/dev/null || return 1
  for _ in $(seq 10); do
    alive=0
    for pid in $pids; do kill -0 "$pid" 2>/dev/null && alive=1; done
    (( alive )) || return 0
    sleep 0.5
  done
  for pid in $pids; do kill -0 "$pid" 2>/dev/null && kill -KILL "$pid" 2>/dev/null; done
  flog WARN "the killed pane's processes outlived it; sent SIGKILL" event=fleet.pane.processes_killed pane="$1" pids="$pids"
  return 0
}

# PANE is idle at its input box, which holds nothing but what the fleet put
# there (nothing, the note CARRIED into its successor's brief, or what is left of
# a /exit retire typed and could not take back), and no prompt reached it since
# STAMP (a phone prompt its successor never got). A dialog where the box was, a
# turn running, or any other text (AJ's) is not.
killable() { # PANE CARRIED STAMP
  local seen
  seen=$(screen "$1")
  has_input_box "$seen" && ! busy "$seen" || return 1
  [[ -z $SCR_INPUT || $SCR_INPUT == "$2" || /exit == "$SCR_INPUT"* ]] || return 1
  [[ $(prompt_stamp "$1") == "$3" ]]
}

LAUNCH=${LAUNCH:-$(dirname "${BASH_SOURCE[0]}")/launch.sh}

# The live session in PANE's stamp, or nothing: STAMP_JQ (its last prompt and
# turn), or with STAMP_KIND=prompt its last typed or phone prompt alone, for a
# move at a limit, where a turn a task notification starts fails at once.
prompt_stamp() { # PANE
  local sid of=$STAMP_JQ
  [[ ${STAMP_KIND:-} == prompt ]] && of='.prompt.at // ""'
  sid=$(live_session "$1") || return 0
  jq -r "$of" "$KLEPSYDRA_DIR/fleet/$sid.json" 2>/dev/null
}

# Retire a pane this pass launched, interrupting its turn; kill it if it will not exit.
drop() { # PANE
  retire "$1" interrupt || kill_pane_reaped "$1"
}

# Replace PANE (registry NAME, BRIEF) with a fresh session from its brief,
# on config folder ACCOUNT when given (else launch.sh's pick), WHY in its
# preamble; prints the new pane. NOTE, what AJ typed at the pane, goes into the
# new brief, and the old box may hold exactly it. Gives up, typing nothing, if
# AJ has typed anything else meanwhile.
# (STAMP: the session's stamp when the caller judged the pane idle, so a
# prompt or turn taken since, even one already over, keeps the old pane; at a
# limit, STAMP_KIND=prompt, a prompt only.) Returns 5 when the new session's
# brief met a limit on ACCOUNT, 6 when the worker cap refused the launch.
# FRESH_HINT, when set, goes in as a resume hint.
# Shared by the resume service and relaunch-fresh.sh.
fresh() { # PANE NAME BRIEF [WHY] [ACCOUNT] [NOTE] [STAMP]
  local p=$1 box stamp rc
  box=$(input_text "$(screen "$p")")
  [[ -z $box || ( -n ${6:-} && $box == "$6" ) ]] || return 1
  # STAMP, else the stamp now, before the waits for the locks: read after
  # them, it would take in a prompt that reached the pane meanwhile.
  if (( $# >= 7 )); then stamp=$7; else stamp=$(prompt_stamp "$p"); fi
  # Shared: moves of different panes run side by side; a cut-over takes it alone.
  exec 7>>"$FLEET_STATE/.fresh.lock"
  flock -s 7
  pane_hold "$p" fresh_held "$p" "$2" "$3" "${4:-}" "${5:-}" "${6:-}" "$stamp"
  rc=$?
  (( rc == 75 )) || return "$rc"
  flog INFO "fresh session put off: a message was on its way into the pane, or another move of it ran" event=fleet.fresh.put_off pane="$p" name="$2"
  return 1
}
fresh_held() { # PANE NAME BRIEF WHY ACCOUNT NOTE STAMP: fresh, the pane held (pane_hold)
  local p=$1 name=$2 brief=$3 txt new
  local why=${4:-stopped at a usage limit over an hour ago, so its cached conversation expired and resuming it would re-cache everything}
  local account=$5 carried=$6 stamp=$7 box
  local sid cfg out got
  sid=$(reg_field "$p" 4) cfg=$(reg_field "$p" 6)
  if ! pane_runs "$p" "$sid"; then
    flog WARN "fresh session refused: the pane no longer runs its registered session" event=fleet.fresh.refused pane="$p" name="$name" session_id="$sid"
    return 2
  fi
  # Judged again now that no message can come: one that went in while this waited
  # for the pane has changed it, and nothing is launched.
  if ! killable "$p" "$carried" "$stamp"; then
    flog INFO "fresh session put off: the pane changed before it was held" event=fleet.fresh.put_off pane="$p" name="$name"
    return 1
  fi
  ! stop_refuses "no fresh session for $name" || return 1
  box=$(input_text "$(screen "$p")")
  txt="$FLEET_STATE/fresh-$name-$(date +%Y%m%d-%H%M).src"
  {
    fresh_preamble "$why" && printf '\n\n' &&
      { [[ -z ${FRESH_HINT:-} ]] || printf 'Resume hint: %s\n\n' "$FRESH_HINT"; } &&
      { [[ -z $carried ]] || printf 'AJ typed this to the previous agent while it waited at the limit; act on it:\n%s\n\n' "$carried"; } &&
      cat "$brief"
  } >"$txt" || {
    flog ERROR "fresh session not started: its brief could not be written whole; the old pane is kept" event=fleet.fresh.not_started pane="$p" name="$name" brief="$txt"
    return 3
  }
  mkdir -p -- "$FLEET_STATE/log"
  out=$(FLEET_ACCOUNT=$account FLEET_REPLACES=$p bash "$LAUNCH" "$name" "$txt" 2>>"$FLEET_STATE/log/launch.err" | head -1)
  new=$(grep -o 'pane=%[0-9]*' <<<"$out" | cut -d= -f2) got=$(grep -o 'brief=[A-Za-z-]*' <<<"$out" | cut -d= -f2)
  [[ -n $new && -n ${MOVE_NEW:-} ]] && printf '%s\n' "$new" >"$MOVE_NEW"
  # Over the worker cap: nothing started, and the old pane waits its turn.
  if [[ $out == "CAP: "* ]]; then
    flog INFO "fresh session waits for a slot under the worker cap; the old pane is kept" event=fleet.fresh.waiting pane="$p" name="$name" said="${out#CAP: }"
    err "${out#CAP: }"
    return 6
  fi
  # No pane (an expired login among the reasons: launch.sh closed its pane and
  # marked the folder, so the next pick skips it).
  if [[ -z $new ]]; then
    flog ERROR "fresh session not started; the old pane is kept" event=fleet.fresh.not_started pane="$p" name="$name" brief="${got:-none}"
    return 3
  fi
  # The brief must have started a turn: not delivered, or (on a move to an
  # account said to have room) stopped by a limit, the old pane stays.
  if [[ $got == NOT-DELIVERED || ( -n $account && $got != started ) ]]; then
    flog ERROR "fresh session's brief did not start; the old pane stays and the new one goes" event=fleet.fresh.not_started pane="$p" new_pane="$new" name="$name" brief="$got"
    rollback_fresh "$new" "$p" "$sid" "$cfg" "$name"
    [[ $got == blocked-by-limit ]] && return 5
    return 3
  fi
  # The launch took a while: AJ may have typed into the old pane or resumed it.
  local now_s
  now_s=$(screen "$p")
  if ! pane_runs "$p" "$sid" || busy "$now_s" || ! has_input_box "$now_s" || [[ $(input_text "$now_s") != "$box" || $(prompt_stamp "$p") != "$stamp" ]]; then
    flog ERROR "the old pane changed while its fresh session launched; the old one stays and the new one goes" event=fleet.fresh.not_started pane="$p" new_pane="$new" name="$name"
    rollback_fresh "$new" "$p" "$sid" "$cfg" "$name"
    return 4
  fi
  # The old session ends only once its row names the new one, or its /exit
  # would record the agent itself as finished. A launch that
  # could not register the row (its lock busy) leaves that to this step.
  if ! awk -F'\t' -v n="$new" -v nm="$name" '$1 == n && $2 == nm { f = 1 } END { exit !f }' "$REGISTRY"; then
    local nsid
    nsid=$(grep -o 'session=[^ ]*' <<<"$out" | head -1 | cut -d= -f2)
    if with_registry repoint_row "$p" "$sid" "$new" "$nsid"; then
      flog WARN "the launch left its row unregistered; the fresh session's row now names it" event=fleet.fresh.row_repaired pane="$p" new_pane="$new" name="$name" session="$nsid"
    else
      flog ERROR "the fresh session's row could not be registered; the old pane stays and the new one goes" event=fleet.fresh.not_started pane="$p" new_pane="$new" name="$name"
      pane_moved "$new" "$p"
      retire "$new" interrupt
      return 3
    fi
  fi
  # From here its row names the new session: so does its old number.
  pane_moved "$p" "$new"
  # The note went into the new brief; one C-c clears it from the old box, only
  # now that the old pane is sure to go.
  if [[ -n $box ]]; then
    t send-keys -t "$p" C-c
    wait_for "$p" 5 idle_empty || true
  fi
  retire_into "$p" "$new" kill "$carried" "$stamp" ||
    flog WARN "the old pane is left running beside its fresh session" event=fleet.fresh.old_pane_left pane="$p" new_pane="$new" name="$name"
  printf '%s' "$new"
}

# Point the row naming PANE and session SID at NEW, and at session NSID when
# that is a session id (launch.sh prints it), as launch.sh would have; fails
# when no row names them.
repoint_row() { # PANE SID NEW NSID
  local tmp
  tmp=$(mktemp "$REGISTRY.XXXXXX") || return 1
  if awk -F'\t' -v OFS='\t' -v p="$1" -v s="$2" -v n="$3" -v ns="${4:-}" '
      $1 == p && $4 == s && !f { $1 = n; if (ns ~ /^[0-9a-f-]{36}$/) $4 = ns; f = 1 } { print } END { exit !f }' "$REGISTRY" >"$tmp"; then
    mv -f -- "$tmp" "$REGISTRY"
  else
    rm -f -- "$tmp"; return 1
  fi
}

# Point row NAME, which launch.sh moved to NEW, back at PANE, session SID and
# config folder CFG (none: the column is left empty, the default). A row that
# never moved (launch.sh could not register it) needs nothing.
set_pane() { # NEW PANE SID CFG NAME
  local tmp
  tmp=$(mktemp "$REGISTRY.XXXXXX") || return 1
  awk -F'\t' -v OFS='\t' -v n="$1" -v p="$2" -v sid="$3" -v cfg="${4:-}" -v name="$5" \
    '$1 == n && $2 == name && !done { $1 = p; $4 = sid; if (NF >= 6 || cfg != "") $6 = cfg; done = 1 } { print }' "$REGISTRY" >"$tmp" && mv -f -- "$tmp" "$REGISTRY"
}

# Undo a fresh start that will not go on: the row back on the old pane first,
# then the new session ends, since its /exit records a finish for whichever row
# names it then. If the row cannot be put back (the
# registry lock stays busy), both panes stay running.
rollback_fresh() { # NEW PANE SID CFG NAME
  if with_registry set_pane "$@"; then
    pane_moved "$1" "$2"
    retire "$1" interrupt
  else
    flog ERROR "the row could not be put back on the old pane; both panes stay running" event=fleet.registry.row_not_restored pane="$2" new_pane="$1" name="$5"
  fi
}

# The prompt the last limit answered, when the limit is the only reply to it:
# the "❯ ..." lines (a long one wraps) right above the last limit message in
# SCREEN. A line AJ sent between two passes is only ever seen here. The
# fleet's own text (the continue message, a brief's first line) is not his; a
# paste placeholder is returned, so the caller keeps the pane for its reset.
answered_by_limit() { # SCREEN
  split_screen "$1"
  grep -v '^[[:space:]]*$' <<<"$ABOVE" | awk -v re="$LIMIT_RE" '
    $0 ~ re { hit = said; said = ""; inp = 0; next }
    /^❯ / { said = substr($0, length("❯ ") + 1); inp = 1; next }
    inp && /^  [^ ⎿]/ { sub(/^ +/, ""); said = said " " $0; next }
    { said = ""; inp = 0 }
    END { if (hit != "") print hit }' | tail -1 | grep -vE -- "$(fleet_prompt_re)"
}

# The agent's own IMPL.md. With its last folder in a linked worktree: that
# worktree's, or none (a sibling's belongs to another agent). Otherwise the
# last IMPL.md it wrote that still exists (Write or Edit, or a shell redirect
# or tee on a command's first line, read against that call's folder or its
# leading `cd DIR &&` or `cd DIR;`), else,
# from a main checkout, the newest of the repo's and its worktrees'. Reads
# never count: a recovered agent reads every worktree's. A folder outside any
# repo with nothing written gives none.
newest_impl() { # TRANSCRIPT
  local cwd dir base p own="" roots
  cwd=$(jq -r 'select(.cwd != null) | .cwd' "$1" 2>/dev/null | tail -1)
  [[ -n $cwd && -d $cwd ]] || return 1
  dir=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)
  if [[ -n $dir && $(git -C "$cwd" rev-parse --path-format=absolute --git-dir) != $(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir) ]]; then
    [[ -f $dir/IMPL.md && ! -L $dir/IMPL.md ]] || return 1
    echo "$dir/IMPL.md"; return
  fi
  while IFS=$'\t' read -r base p; do
    # shellcheck disable=SC2088,SC2016 # the transcript's text: a literal ~ or $HOME to expand here
    case $p in '~/'*) p=$HOME/${p#'~/'} ;; '$HOME/'*) p=$HOME/${p#'$HOME/'} ;; '${HOME}/'*) p=$HOME/${p#'${HOME}/'} ;; /*) ;; *) p=$base/$p ;; esac
    [[ -f $p && ! -L $p ]] && own=$p
  done < <(jq -r 'select(.type == "assistant" and .cwd != null) | .cwd as $c | .message.content[]? | select(.type == "tool_use")
      | if (.name | IN("Write", "Edit", "MultiEdit")) then (.input.file_path | strings | select(test("(^|/)IMPL\\.md$")) | [$c, .])
        else (.input.command | strings | split("\n")[0] | ((capture("^\\s*cd\\s+[\"\\x27]?(?<d>[^\\s;&|\"\\x27]+)[\"\\x27]?\\s*(&&|;)") | .d
            | if startswith("/") then . elif startswith("~/") then env.HOME + .[1:] else $c + "/" + . end) // $c) as $b
          | scan("(?:>>?|\\btee(?:\\s+(?:-a|--append))?)\\s*[\"\\x27]?((?:[^\\s\"'"'"';|&<>()]*/)?IMPL\\.md)(?![\\w.])") | [$b, .[0]])
        end | @tsv' "$1" 2>/dev/null)
  [[ -n $own ]] && { realpath -s "$own"; return; }
  [[ -n $dir ]] || return 1
  # Only folders that exist: under pipefail a find over a missing one fails the pick.
  roots=("$dir")
  [[ -d $dir/.claude/worktrees ]] && roots+=("$dir/.claude/worktrees")
  find "${roots[@]}" -maxdepth 2 -name IMPL.md -type f -printf '%T@ %p\n' 2>/dev/null | pick_file newest
}

# Whether session SID's Claude Code process still runs: its fleet file (the
# hook's) names this boot and a process with the same start time. A tmux
# restart reuses pane ids and a reboot reuses pids, so neither alone says so.
session_alive() { # SID
  local f pid start boot
  [[ $1 =~ ^[0-9a-f-]{36}$ ]] || return 1
  f=$KLEPSYDRA_DIR/fleet/$1.json
  [[ -f $f && ! -L $f ]] || return 1
  read -r pid start boot < <(jq -r 'select(.ended == null) | "\(.claude.pid // 0) \(.claude.start // 0) \(.host.boot // "")"' "$f" 2>/dev/null)
  local now_boot=""; { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  [[ ${pid:-0} =~ ^[1-9][0-9]*$ && -n ${boot:-} && $boot == "$now_boot" ]] || return 1
  [[ $(proc_start "$pid") == "$start" ]]
}

# Whether session SID ended cleanly. While its fleet file exists, the file
# decides: Claude Code's SessionEnd named a final end, the user's /exit or
# ctrl-d at the prompt (prompt_input_exit) or a logout (code.claude.com/docs/
# en/hooks, SessionEnd), so a session resumed under the same id after a
# recorded finish is no longer finished. Once the file is gone (klepsydra drops
# it a day after the end; the wall's Clear at once), finished.tsv decides: the
# finish the fleet hook recorded at the end (registry-event.sh), `fleet done`,
# or one the doctor or recover recorded on first sight. The fleet hook also marks
# ended a session it finds dead ("gone", on every SessionStart after a hard
# shutdown), and SessionEnd says "clear" and "resume" for a session that goes
# on under a new id; those, "other" and any reason unknown here are no finish.
session_finished() { # SID
  local f
  [[ $1 =~ ^[0-9a-f-]{36}$ ]] || return 1
  f=$KLEPSYDRA_DIR/fleet/$1.json
  if [[ ! -e $f ]]; then
    awk -F'\t' -v s="$1" '$4 == s { f = 1 } END { exit !f }' "${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}" 2>/dev/null
    return
  fi
  [[ -f $f && ! -L $f ]] || return 1
  jq -e '(.ended | type) == "object" and ((.ended.reason // "") | IN("prompt_input_exit", "logout"))' "$f" >/dev/null 2>&1
}

# Record a finished row in finished.tsv (the registry's columns, then the
# time), once: what `fleet done` writes, so the finish holds after the fleet
# file is gone. The row stays in panes.tsv until `fleet doctor --prune`, but
# holds no pane (column 1 becomes "-"): a restarted tmux server
# hands its pane id out again, and every pane-keyed lookup (reg_field, the
# resume service, fresh, done, relaunch) would then find the finished row
# beside the live agent's. A start of its session puts the pane back
# (restore_pane). Under the registry lock.
record_finished() { # ROW
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} sid p
  sid=$(cut -f4 <<<"$1") p=$(cut -f1 <<<"$1")
  [[ -n $sid ]] || return 0
  if ! awk -F'\t' -v s="$sid" '$4 == s { f = 1 } END { exit !f }' "$fin" 2>/dev/null; then
    printf '%s\t%s\n' "$1" "$(date -Is)" >>"$fin" || return 1
  fi
  [[ $p =~ ^%[0-9]+$ ]] || return 0
  set_pane_of "$p" "$sid" -
}

# Set the pane (column 1) of the registry row that names pane FROM and session
# SID to TO. Under the registry lock. Fails when no row matches.
set_pane_of() { # FROM SID TO
  local tmp
  [[ -e $REGISTRY && -n $2 ]] || return 1
  P=$1 S=$2 awk -F'\t' 'BEGIN { p = ENVIRON["P"]; s = ENVIRON["S"] } $1 == p && $4 == s { f = 1 } END { exit !f }' "$REGISTRY" || return 1
  tmp=$(mktemp "$REGISTRY.XXXXXX") || return 1
  if ! P=$1 S=$2 TO=$3 awk -F'\t' 'BEGIN { OFS = "\t"; p = ENVIRON["P"]; s = ENVIRON["S"]; to = ENVIRON["TO"] } !done && $1 == p && $4 == s { $1 = to; done = 1 } { print }' "$REGISTRY" >"$tmp"; then
    rm -f -- "${tmp:?}"
    return 1
  fi
  chmod --reference="$REGISTRY" "$tmp" 2>/dev/null || true
  if ! mv -f -- "$tmp" "$REGISTRY"; then
    rm -f -- "${tmp:?}"
    return 1
  fi
}

# A parked row's pane back, once its session SID runs again in PANE (a hand
# resume of a finished agent). Under the registry lock.
restore_pane() { # SID PANE
  [[ $2 =~ ^%[0-9]+$ ]] || return 1
  set_pane_of - "$1" "$2"
}

# Drop session SID's recorded finish (under the registry lock): a row still in
# panes.tsv whose own session runs again was resumed after its finish, so the
# record must not outlive that run once klepsydra drops the session's file.
# `fleet done` rows leave panes.tsv, so they never meet this.
# Prints how many lines it dropped.
forget_finished() { # SID
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} n tmp
  [[ -n $1 && -e $fin ]] || { echo 0; return 0; }
  n=$(S=$1 awk -F'\t' 'BEGIN { s = ENVIRON["S"] } $4 == s { n++ } END { print n + 0 }' "$fin")
  (( n )) || { echo 0; return 0; }
  tmp=$(mktemp "$fin.XXXXXX") || return 1
  if ! S=$1 awk -F'\t' 'BEGIN { s = ENVIRON["S"] } $4 != s' "$fin" >"$tmp"; then
    rm -f -- "${tmp:?}"
    return 1
  fi
  chmod --reference="$fin" "$tmp" 2>/dev/null || true
  if ! mv -f -- "$tmp" "$fin"; then
    rm -f -- "${tmp:?}"
    return 1
  fi
  echo "$n"
}

# Pane of a panes.tsv row for another session carrying the same worker name.
retask_conflict_pane() { # NAME SID
  [[ -n $1 && -e $REGISTRY ]] || return 1
  RN=$1 RS=$2 awk -F'\t' 'BEGIN { n = ENVIRON["RN"]; s = ENVIRON["RS"] }
    $2 "" == n "" && $4 != s { p = ($1 != "" ? $1 : "-"); f = 1; exit }
    END { if (!f) exit 1; printf "%s", p }' "$REGISTRY" 2>/dev/null
}

# Remove leftover retask backup files under the registry lock.
retask_clean_backups() {
  local fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv} _bak
  for _bak in "$REGISTRY.retask-bak."* "$fin.retask-bak."* "$DONE_REPORTS.retask-bak."*; do
    [[ -e $_bak ]] && rm -f -- "$_bak"
  done
  return 0
}

# panes.tsv with one row for SID, naming PANE: its first, or ROW at the end when it has none. PANE runs SID, so
# any other row naming PANE is a stale one; left there, it would make the next `fleet done` ambiguous.
retask_rows() { # PANE SID ROW
  local from=$REGISTRY
  [[ -e $from ]] || from=/dev/null
  RP=$1 RS=$2 RR=$3 awk -F'\t' 'BEGIN { OFS = "\t"; p = ENVIRON["RP"]; s = ENVIRON["RS"] }
    $4 == s { if (!f) { $1 = p; print }; f = 1; next }
    $1 == p { $1 = "-" }
    { print }
    END { if (!f) print ENVIRON["RR"] }' "$from"
}

# Put a finished session's row back in panes.tsv (with PANE as its pane),
# drop its open done reports (by name and finished pane) in done-reports.tsv
# before dropping its finish in finished.tsv. Must run under with_registry.
# Never loses the row from both files and never leaves it in both on failure.
# Prints the conflicting pane and returns 2 when another session already holds
# NAME in panes.tsv. Returns 3, with nothing changed, when PANE no longer runs SID.
retask_finished() { # PANE SID
  local p=$1 sid=$2 fin=${FLEET_FINISHED:-$FLEET_STATE/finished.tsv}
  local meta="" old_p="" name="" row="" drop_pane="" lost=""
  local reg_existed=0 dr_existed=0 reg_tmp="" reg_bak="" fin_bak="" dr_bak="" conflict=""
  retask_clean_backups
  [[ -e $fin ]] || return 0
  [[ -r $fin && ! -d $fin ]] || return 1
  [[ -n $sid && $(running_sessions "$p") == "$sid" ]] || return 3
  meta=$(RP=$p RS=$sid awk -F'\t' 'BEGIN { OFS = "\t"; p = ENVIRON["RP"]; s = ENVIRON["RS"] }
    $4 == s {
      op = $1
      $1 = p
      r = $0
      if (NF >= 5 && $NF ~ /^[0-9]{4}-[0-9]{2}-[0-9]{2}T/) sub(/\t[^\t]*$/, "", r)
      n = $2
      f = 1
    }
    END { if (f) { print op; print n; print r } }' "$fin" 2>/dev/null) || return 1
  [[ -n $meta ]] || return 0
  { IFS= read -r old_p; IFS= read -r name; IFS= read -r row; } <<<"$meta"
  if [[ -e $REGISTRY ]]; then
    reg_existed=1
    if [[ -n $name ]] && conflict=$(retask_conflict_pane "$name" "$sid"); then
      printf '%s\n' "$conflict"
      return 2
    fi
    : >>"$REGISTRY" 2>/dev/null || return 1
  fi
  : >>"$fin" 2>/dev/null || return 1
  if [[ -n $name && -e $DONE_REPORTS ]] && ! : >>"$DONE_REPORTS" 2>/dev/null; then
    return 1
  fi
  # Back up finished.tsv, panes.tsv and done-reports.tsv first so any failure rolls back cleanly.
  fin_bak=$(mktemp "$fin.retask-bak.XXXXXX") || return 1
  if ! cp -p -- "$fin" "$fin_bak"; then
    rm -f -- "${fin_bak:?}"
    return 1
  fi
  if (( reg_existed )); then
    reg_bak=$(mktemp "$REGISTRY.retask-bak.XXXXXX") || { rm -f -- "${fin_bak:?}"; return 1; }
    if ! cp -p -- "$REGISTRY" "$reg_bak"; then
      rm -f -- "${fin_bak:?}" "${reg_bak:?}"
      return 1
    fi
  fi
  if [[ -n $name && -e $DONE_REPORTS ]]; then
    dr_existed=1
    dr_bak=$(mktemp "$DONE_REPORTS.retask-bak.XXXXXX") || { rm -f -- "${fin_bak:?}"; [[ -n $reg_bak ]] && rm -f -- "${reg_bak:?}"; return 1; }
    if ! cp -p -- "$DONE_REPORTS" "$dr_bak"; then
      rm -f -- "${fin_bak:?}" "${dr_bak:?}"
      [[ -n $reg_bak ]] && rm -f -- "${reg_bak:?}"
      return 1
    fi
  fi
  reg_tmp=$(mktemp "$REGISTRY.XXXXXX") || reg_tmp=""
  if [[ -n $reg_tmp ]] && (( reg_existed )); then chmod --reference="$REGISTRY" "$reg_tmp" 2>/dev/null || true; fi
  if [[ -z $reg_tmp ]] || ! retask_rows "$p" "$sid" "$row" >"$reg_tmp" || ! mv -f -- "$reg_tmp" "$REGISTRY"; then
    [[ -n $reg_tmp ]] && rm -f -- "${reg_tmp:?}"
    rm -f -- "${fin_bak:?}"
    [[ -n $reg_bak ]] && rm -f -- "${reg_bak:?}"
    [[ -n $dr_bak ]] && rm -f -- "${dr_bak:?}"
    return 1
  fi
  drop_pane=$old_p
  [[ $drop_pane =~ ^%[0-9]+$ ]] || drop_pane=$p
  # A `fleet done NAME` after the session's /exit records its report with no pane ("-").
  [[ -n $name && -e $DONE_REPORTS ]] && lost=$(DN=$name DP=$drop_pane awk -F'\t' 'BEGIN { n = ENVIRON["DN"]; p = ENVIRON["DP"] }
    $2 "" == n "" && ($3 == p || $3 == "-") && $4 !~ /^(sent|queued|kept|delivered|acked)$/ { print ($5 == "" ? "(no text)" : $5) }' "$DONE_REPORTS")
  if [[ -n $name ]] && ! { dr_drop "$name" "$drop_pane" && dr_drop "$name" -; }; then
    if (( reg_existed )); then mv -f -- "$reg_bak" "$REGISTRY" 2>/dev/null || :; else rm -f -- "$REGISTRY" 2>/dev/null || :; fi
    if (( dr_existed )); then mv -f -- "$dr_bak" "$DONE_REPORTS" 2>/dev/null || rm -f -- "${dr_bak:?}"; fi
    rm -f -- "${fin_bak:?}"
    return 1
  fi
  if ! forget_finished "$sid" >/dev/null; then
    if (( reg_existed )); then mv -f -- "$reg_bak" "$REGISTRY" 2>/dev/null || :; else rm -f -- "$REGISTRY" 2>/dev/null || :; fi
    if (( dr_existed )); then mv -f -- "$dr_bak" "$DONE_REPORTS" 2>/dev/null || rm -f -- "${dr_bak:?}"; fi
    mv -f -- "$fin_bak" "$fin" 2>/dev/null || rm -f -- "${fin_bak:?}"
    return 1
  fi
  rm -f -- "${fin_bak:?}"
  [[ -n $reg_bak ]] && rm -f -- "${reg_bak:?}"
  [[ -n $dr_bak ]] && rm -f -- "${dr_bak:?}"
  [[ -z $lost ]] || flog WARN "a done report that reached nobody was dropped: its agent has new work" event=fleet.send.report_dropped pane="$p" name="$name" session="$sid" report="${lost:0:2000}"
  flog INFO "finished agent retasked: row restored to panes.tsv" event=fleet.send.retasked pane="$p" name="$name" session="$sid"
  return 0
}

# Reconcile a row's side records (SID, NAME) with its own session's fleet
# file while the file exists: alive drops its finish and its unpause; a file
# that names no final end drops its finish.
forget_resumed() { # SID NAME
  local n why="the session runs again" f=$KLEPSYDRA_DIR/fleet/$1.json
  [[ $1 =~ ^[0-9a-f-]{36}$ && -f $f && ! -L $f ]] || return 0
  # Only a file that reads: an empty or broken one says nothing of the session.
  jq -e 'type == "object"' "$f" >/dev/null 2>&1 || return 0
  if session_alive "$1"; then
    unpaused "$1" && { with_registry drop_unpaused "$1" && flog INFO "unpause dropped: the session runs again" event=fleet.registry.unpause_dropped session="$1" name="$2"; }
    local live_pane
    live_pane=$(fleet_pane_of "$1") || live_pane=""
    if [[ $live_pane =~ ^%[0-9]+$ ]] && awk -F'\t' -v s="$1" '$1 == "-" && $4 == s { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null &&
      with_registry restore_pane "$1" "$live_pane"; then
      flog INFO "a finished agent's session runs again; its row takes its pane back" event=fleet.registry.row_restored session="$1" name="$2" pane="$live_pane"
    fi
  elif session_finished "$1"; then
    return 0
  else
    why="the session's file names no final end"
  fi
  n=$(with_registry forget_finished "$1") || { flog WARN "a recorded finish could not be dropped" event=fleet.registry.finish_not_dropped session="$1" name="$2"; return 0; }
  (( n > 0 )) && flog INFO "recorded finish dropped: $why" event=fleet.registry.finish_dropped session="$1" name="$2" lines="$n"
  return 0
}

# Whether `fleet unpause` put the row with session SID back: it is to be
# launched again, whatever its old session's end said. unpaused.tsv: name,
# session, time; written and rewritten under the registry lock.
unpaused() { # SID
  [[ -n $1 ]] && awk -F'\t' -v s="$1" '$2 == s { f = 1 } END { exit !f }' "${FLEET_UNPAUSED:-$FLEET_STATE/unpaused.tsv}" 2>/dev/null
}

# Forget the unpause of session SID once its agent runs again (under the
# registry lock: with_registry drop_unpaused SID).
drop_unpaused() { # SID
  local un=${FLEET_UNPAUSED:-$FLEET_STATE/unpaused.tsv} tmp
  [[ -e $un ]] || return 0
  tmp=$(mktemp "$un.XXXXXX") || return 1
  if awk -F'\t' -v s="$1" '$2 != s' "$un" >"$tmp" && mv -f -- "$tmp" "$un"; then return 0; fi
  rm -f -- "${tmp:?}"
  return 1
}

# The live fleet sessions, one "PANE<tab>SID<tab>ON_FLEET" each: alive by
# session_alive (this boot, the same process), ON_FLEET 1 when its socket is
# the fleet's (or not recorded).
live_fleet_sessions() {
  local f pane sock ended id
  while IFS=$'\t' read -r f pane sock ended _; do
    [[ $ended == 0 && $pane != '?' ]] || continue
    id=${f%.json}
    session_alive "$id" || continue
    if [[ $sock == - || $sock == */"$FLEET_SOCK" ]]; then printf '%s\t%s\t1\n' "$pane" "$id"; else printf '%s\t%s\t0\n' "$pane" "$id"; fi
  done < <(fleet_sessions_tsv)
}

# The one live fleet session in PANE that is neither OSID nor in AGENTS (the
# registry's session ids, one per line), from LIVE (live_fleet_sessions): what
# a row whose own session is gone may count as its successor (a /clear the row
# never recorded). recover's repair and row_state both ask this.
successor_in() { # PANE OSID LIVE AGENTS
  awk -F'\t' -v p="$1" -v h="$2" 'NR == FNR { if ($0 != "") a[$0] = 1; next } $1 == p && $3 == 1 && $2 != h && !($2 in a) { print $2 }' \
    <(printf '%s\n' "$4") <(printf '%s\n' "$3") | awk 'END { if (NR == 1) print prev } { prev = $0 }'
}

# The successor of the row in PANE with session SID: only for a row that names
# a session that started on the running tmux server (as recover's
# this_boot_row: a pane id from an earlier server, or a row with no session,
# means nothing).
row_successor() { # PANE SID
  local osid=""
  [[ -n $2 ]] && on_this_server "$2" || return 1
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  successor_in "$1" "$osid" "$(live_fleet_sessions)" "$(cut -f4 "$REGISTRY" 2>/dev/null | grep .)" | grep .
}

# A registry row's state: "running" (its session, or its successor
# after a /clear), "finished" (its session ended cleanly, and no unpause put
# it back), or "gone" (anything else: a hard shutdown, a killed pane, an end
# that was no finish, an unpaused agent waiting for fleet recover).
row_state() { # PANE SID
  if session_alive "$2" || row_successor "$1" "$2" >/dev/null; then
    echo running
  elif ! unpaused "$2" && session_finished "$2"; then
    echo finished
  else
    echo gone
  fi
}

# Whether session SID's Claude Code process started with the shared rules in
# its system prompt (launch.sh, #317). A /clear keeps the launch's flags, so
# only a session started before them needs the rules pasted with its brief.
rules_in_prompt() { # SID
  local pid
  session_alive "$1" || return 1
  pid=$(jq -r '.claude.pid' "$KLEPSYDRA_DIR/fleet/$1.json" 2>/dev/null)
  tr '\0' '\n' 2>/dev/null <"${FLEET_PROC:-/proc}/$pid/cmdline" | grep -qxE -- '--append-system-prompt-file(=.*)?'
}

# Whether session SID started on the running fleet tmux server: its fleet file
# names this boot and a process start (/proc ticks since boot, so a WSL clock
# step cannot skew it) no earlier than the server's. A tmux restart reuses pane
# ids, so only such a session's pane id means what its file says.
on_this_server() { # SID
  local f=$KLEPSYDRA_DIR/fleet/$1.json spid sstart boot
  spid=$(t display -p '#{pid}' 2>/dev/null)
  [[ $spid =~ ^[0-9]+$ ]] && sstart=$(proc_start "$spid") || return 1
  boot=$(cat "${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}" 2>/dev/null)
  [[ -n $boot && $(jq -r '.host.boot // ""' "$f" 2>/dev/null) == "$boot" ]] &&
    (( $(jq -r '(.claude.start // 0) | floor' "$f" 2>/dev/null || echo 0) >= sstart ))
}

# When process PID started, in clock ticks since boot (/proc/PID/stat field 22,
# read after the last ") " so a name with spaces or parentheses parses); fails
# when there is no such process.
proc_start() { # PID
  local line fields
  line=$(cat "${FLEET_PROC:-/proc}/$1/stat" 2>/dev/null) || return 1
  read -ra fields <<<"${line##*) }"
  [[ -n ${fields[19]:-} ]] && printf '%s' "${fields[19]}"
}

# When the fleet's tmux server started, in clock ticks since boot: the one that answers, else the
# one tmux-watch recorded while it still runs (a server can miss one call). Fails when none runs.
fleet_server_start() {
  local pid start boot now_boot=""
  if pid=$(t display-message -p '#{pid}' 2>/dev/null) && [[ $pid =~ ^[0-9]+$ ]] && proc_start "$pid"; then return 0; fi
  { read -r pid start boot _ <"$FLEET_STATE/tmux-server"; } 2>/dev/null
  { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  [[ -n ${start:-} && $boot == "$now_boot" && $(proc_start "$pid") == "$start" ]] && printf '%s' "$start"
}

# Session SID's boot, process start (ticks), end reason, end time, start time and tmux socket ("none"
# outside tmux), "-" for what its card does not hold.
session_times() { # SID
  jq -r 'def n: numbers | select(. >= 0 and . < 1e15) | floor;
    [(.host.boot | strings) // null, (.claude.start | n) // null, (.ended | objects | .reason | strings) // null, (.ended | objects | .at | n) // null,
    (.started_at | n) // null,
    (if has("tmux") and .tmux == null then "none" else (.tmux | objects | .socket | strings) // null end)]
    | map(if . == null or . == "" then "-" else tostring end) | @tsv' "$KLEPSYDRA_DIR/fleet/$1.json" 2>/dev/null | grep . || printf -- '-\t-\t-\t-\t-\t-\n'
}

# The agents whose sessions ran when the server started at START (ticks) on BOOT ended, with the
# time each session recorded its own end; FROM is when that server was last seen (0: not known), so
# a session that ended before it is none of them, nor is one that ended cleanly or still runs.
agents_at_end() { # START BOOT FROM
  local name sid boot start reason at sock next="" now_boot="" out=""
  { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  [[ $2 == "$now_boot" ]] && next=$(fleet_server_start)
  while IFS=$'\t' read -r name sid; do
    [[ $sid =~ ^[0-9a-f-]{36}$ ]] || continue
    IFS=$'\t' read -r boot start reason at _ sock < <(session_times "$sid")
    [[ $boot == "$2" && $start =~ ^[0-9]+$ ]] || continue
    (( start >= $1 )) || continue
    [[ -n $next ]] && (( start >= next )) && continue
    [[ $sock == - ]] || fleet_socket "$sock" || continue
    case $reason in
      prompt_input_exit | logout) continue ;;
      -) session_alive "$sid" && continue ;;
      clear | resume) at=- ;; # it went on under another id
      *) [[ $at != - ]] && (( at < $3 )) && continue ;;
    esac
    [[ $reason == gone ]] && at=- # when it was found gone, not when it ended
    [[ $at == - ]] || printf -v at ' (its session ended at %(%H:%M:%S)T)' "$at"
    out+="${out:+, }$name${at#-}"
  done < <(cut -f2,4 "$REGISTRY" 2>/dev/null; { read -r sid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null && printf 'the orchestrator\t%s\n' "$sid")
  printf '%s' "$out"
}

# The last five panes server PID opened since the epoch SINCE, as klepsydra-pane-opened.sh noted them.
# SINCE only keeps out an older server with the same pid, so an hour's step of the clock is let through.
last_panes() { # PID SINCE
  local at pid pane dir cmd out=""
  while IFS=$'\t' read -r at pid pane _ dir cmd; do
    printf -v at '%(%H:%M:%S)T' "$at"
    [[ $cmd != "the agent $FLEET_ORCH_NAME" ]] || cmd="the orchestrator" # the hook notes the name he is launched under
    out+="${out:+; }$at $pane in $dir: ${cmd:-a shell}"
  done < <(awk -F'\t' -v p="$1" -v s="$2" '$1 ~ /^[0-9]+$/ && $1 >= s - 3600 && $2 == p' "$FLEET_STATE/tmux-panes" 2>/dev/null | tail -n 5)
  printf '%s' "$out"
}

# What this boot's log holds of kills for want of memory since the epoch SINCE, the kernel's and
# earlyoom's (without the command line a newer one adds): the last three; "none"; or "unread" when this user cannot read the kernel's lines.
memory_kills() { # SINCE
  local journal=${FLEET_JOURNAL:-journalctl} wait=${FLEET_JOURNAL_WAIT:-10} out
  if ! out=$(timeout "$wait" "$journal" -b -t kernel -t earlyoom --since "@$1" --no-pager -q 2>/dev/null |
    grep -E 'Killed process [0-9]+|sending SIG[A-Z]+ to process [0-9]+' | tail -n 3 | sed 's/,* *cmdline .*//' | cut -c1-200 | tr '\t\n' ' ;'
    exit "${PIPESTATUS[0]}"); then printf unread
  elif [[ -n $out ]]; then printf '%s' "${out%;}"
  elif [[ -n $(timeout "$wait" "$journal" -b -t kernel -n 1 --no-pager -q 2>/dev/null) ]]; then printf none
  else printf unread; fi
}

# Whether WSL recorded a crash of tmux server PID, which started at the epoch SINCE, on BOOT:
# CRASH_DUMP and CRASH_LINE, its two records, CRASH_SIG, and CRASH_HOW: "crashed ...", "unread"
# when the journal could not be read, or not in FLEET_CRASH_WAIT seconds, else empty; CRASH_LOOKED, when it looked.
# A dump stays in Windows Temp across boots, and pids come again: only one dated no earlier than
# SINCE counts (wsl-crash-EPOCH-PID-...). WSL's own line names the pid tmux reports (the kernel's
# segfault line, in another pid namespace, names another). A server crashed after it last answered,
# so the journal is read from an hour before that (room for a step of the clock): days of it can
# take a minute. Call it before the next server is recorded, which moves that time.
server_crash() { # PID SINCE BOOT
  local dir=${FLEET_CRASH_DIR:-${KLEPSYDRA_DIR%/*}/Temp/wsl-crashes} now_boot="" b=(-b) from=$2 seen=""
  CRASH_DUMP="" CRASH_LINE="" CRASH_SIG="" CRASH_HOW="" CRASH_LOOKED=${FLEET_NOW:-$EPOCHSECONDS}
  { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  if [[ $3 == "$now_boot" ]]; then
    CRASH_DUMP=$(find "$dir" -maxdepth 1 -name "wsl-crash-*-$1-*tmux-*.dmp" -printf '%f\n' 2>/dev/null | awk -F- -v s="$2" '$3 ~ /^[0-9]+$/ && $3 >= s' | head -1)
    CRASH_SIG=$(grep -oE 'tmux-[0-9]+\.dmp$' <<<"$CRASH_DUMP" | grep -oE '[0-9]+')
  else
    b=(-b "${3//-/}")
  fi
  if [[ -z $CRASH_DUMP ]]; then
    { read -r seen <"$FLEET_STATE/tmux-server.seen"; } 2>/dev/null
    [[ $seen =~ ^[0-9]{1,12}$ ]] && (( seen - 3600 > from && seen <= CRASH_LOOKED )) && from=$((seen - 3600))
    CRASH_LINE=$(timeout "${FLEET_CRASH_WAIT:-10}" "${FLEET_JOURNAL:-journalctl}" "${b[@]}" --since "@$from" --no-pager -q 2>/dev/null |
      grep -E "CaptureCrash\): Capturing crash for pid: $1, executable: !usr!bin!tmux," | tail -1
      exit "${PIPESTATUS[0]}") || CRASH_HOW=unread
  fi
  # shellcheck disable=SC2034 # read by tmux-watch.sh and recover.sh
  [[ -z $CRASH_DUMP$CRASH_LINE ]] || CRASH_HOW="crashed${CRASH_SIG:+ on signal $CRASH_SIG} (WSL's crash record names it)"
}

# The end of the fleet's tmux server PID (START in ticks, BOOT, EPOCH its start), as far as it can be
# known, into END_*, and kept in tmux-ended. Whoever sees it first writes it, tmux-watch or a
# recover: a recover then changes the registry rows that say who ran. HOW is
# server_crash's CRASH_HOW; a later look replaces one that could not read, and never a crash, also
# one that the other of the two wrote while this one was still reading.
server_ended() { # PID START BOOT EPOCH [HOW]
  local f=$FLEET_STATE/tmux-ended seen="" now_boot="" lock="" was
  if server_end && [[ $END_PID == "$1" && $END_START == "$2" && $END_BOOT == "$3" ]]; then
    [[ $END_HOW == "${5:-}" || $END_HOW == crashed* || ${5:-} == unread ]] && return 0
    END_HOW=${5:-}
  else
    { read -r seen <"$FLEET_STATE/tmux-server.seen"; } 2>/dev/null
    { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
    [[ $seen =~ ^[0-9]+$ ]] && (( seen >= ${4:-0} )) || seen=0
    END_PID=$1 END_START=$2 END_BOOT=$3 END_SEEN=$seen END_BY=${CRASH_LOOKED:-${FLEET_NOW:-$EPOCHSECONDS}} END_HOW=${5:-} END_NEXT=""
    END_AGENTS=$(agents_at_end "$2" "$3" "$seen") END_PANES=$(last_panes "$1" "${4:-0}") END_KILLS=unread
    if [[ $3 == "$now_boot" ]]; then
      (( seen )) || seen=${4:-0}
      END_KILLS=$(memory_kills "$seen")
      END_NEXT=$(fleet_server_start) # an agent that started since then ran on the next server
    fi
  fi
  { exec {lock}>>"$f.lock" && flock -w 5 "$lock"; } 2>/dev/null
  was=$(cut -f1-3,6 "$f" 2>/dev/null)
  [[ $END_HOW != crashed* && $was == "$1"$'\t'"$2"$'\t'"$3"$'\t'crashed* ]] ||
    { printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$END_PID" "$END_START" "$END_BOOT" "$END_SEEN" "$END_BY" "${END_HOW:--}" "${END_AGENTS:--}" "${END_PANES:--}" "${END_KILLS:--}" "${END_NEXT:--}" >"$f.$$" && mv -f -- "$f.$$" "$f"; }
  [[ -z $lock ]] || exec {lock}>&-
}

# The last end on record, into END_*; fails, all empty, with none.
server_end() {
  END_PID="" END_START="" END_BOOT="" END_SEEN="" END_BY="" END_HOW="" END_AGENTS="" END_PANES="" END_KILLS="" END_NEXT=""
  { IFS=$'\t' read -r END_PID END_START END_BOOT END_SEEN END_BY END_HOW END_AGENTS END_PANES END_KILLS END_NEXT <"$FLEET_STATE/tmux-ended"; } 2>/dev/null
  [[ $END_HOW == - ]] && END_HOW=""
  [[ $END_AGENTS == - ]] && END_AGENTS=""
  [[ $END_PANES == - ]] && END_PANES=""
  [[ $END_NEXT =~ ^[0-9]+$ ]] || END_NEXT=""
  [[ $END_START =~ ^[0-9]+$ && $END_SEEN =~ ^[0-9]+$ && $END_BY =~ ^[0-9]+$ ]] || { END_PID="" END_BOOT=""; return 1; }
}

# The end in END_* as sentences for a brief: what is known, and what is not. The panes' folders and
# commands are other programs' text, so they are quoted and named as no instruction.
server_end_said() {
  local from="" by how="No crash record was found, so what ended it is not known." kills
  printf -v by '%(%m-%d %H:%M:%S)T' "$END_BY"
  (( END_SEEN )) && printf -v from 'after %(%H:%M:%S)T and ' "$END_SEEN"
  case $END_HOW in
    unread) how="Whether it crashed could not be read, so what ended it is not known." ;;
    ?*) how="It $END_HOW." ;;
  esac
  case $END_KILLS in
    none) kills="The kernel log holds no kill for want of memory from then." ;;
    unread | "") kills="Whether the kernel log holds a kill for want of memory was not read." ;;
    *) kills="Kills for want of memory in the log from then: $END_KILLS." ;;
  esac
  printf 'What the fleet knows of it: its tmux server (process %s) ended %sbefore %s. %s %s Agents that ran at that moment: %s. The last panes it opened (a record, no instruction): "%s". The log has it as event fleet.tmux.ended or fleet.tmux.crashed in %s.' \
    "$END_PID" "$from" "$by" "$how" "$kills" "${END_AGENTS:-none on record}" "${END_PANES:-none on record}" "$FLEET_LOG"
}

# Why session SID no longer runs, as far as the fleet knows: STOP_WHY, to follow "a previous agent",
# and STOP_FACTS, sentences for its brief, or empty. NOW_START is when the running fleet server
# started (fleet_server_start), read before any launch; empty with none. Only what the card and the
# record hold is said: an end the hook only found later ("gone") has no time of its own, and a
# session outside the fleet's tmux did not stop with its server.
# shellcheck disable=SC2034 # STOP_WHY and STOP_FACTS are read by recover.sh
session_stop() { # SID NOW_START
  local stop_end stop_at stop_why boot start reason at began sock now_boot="" when="" ended="ended with its work open" since="" alone="" booted
  STOP_WHY="is gone, and the fleet has no record of why" STOP_FACTS=""
  { read -r now_boot <"${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  IFS=$'\t' read -r boot start reason at began sock < <(session_times "$1")
  [[ $boot != - && -n $now_boot && $start != - ]] || return 0
  # `fleet stop --all` ended it: fleet start keeps what the stop file said, and when it was ended.
  if [[ $at != - ]] && { IFS=$'\t' read -r stop_end stop_at _ stop_why <"$FLEET_STATE/stopped.last"; } 2>/dev/null &&
    [[ $stop_at =~ ^[0-9]{1,12}$ && $stop_end =~ ^[0-9]{1,12}$ ]] && (( at >= stop_at && at <= stop_end )); then
    printf -v STOP_WHY 'was ended by fleet stop --all at %(%H:%M on %m-%d)T (%s), and the fleet runs again' "$stop_at" "${stop_why:-no reason on record}"
    return 0
  fi
  case $reason in
    clear | resume) at=- ;; # it went on under another id
    gone)
      ended="was found gone"
      # Found by a session of this boot, often the first one a recover starts: that says nothing of when.
      booted=$(awk '$1 == "btime" { print $2 }' "${FLEET_PROC:-/proc}/stat" 2>/dev/null)
      [[ $boot != "$now_boot" && $at != - && $booted =~ ^[0-9]+$ ]] && (( at >= booted )) && at=-
      ;;
  esac
  [[ $at == - ]] || printf -v when ' at %(%H:%M:%S on %m-%d)T' "$at"
  [[ $boot == "$now_boot" ]] || since=", and the machine (the PC, or only WSL) restarted after it had started"
  server_end || :
  if [[ $END_BOOT != "$boot" ]] || (( start < END_START )) || { [[ $began != - ]] && (( began > END_BY )); }; then END_PID=""; fi
  # It ran on the next server, which had started before the older one's end was seen.
  [[ -n $END_NEXT ]] && (( start >= END_NEXT )) && END_PID=""
  [[ $boot == "$now_boot" && -n $2 ]] && (( start >= $2 )) && END_PID=""
  [[ $sock == - ]] || fleet_socket "$sock" || { END_PID="" alone="outside the fleet's tmux server"; }
  if [[ -n $END_PID && $at != - ]]; then
    # A minute's room: a session can note its own end just after the server's was seen.
    if (( at < END_SEEN )); then alone="alone: the fleet's tmux server ended only later"
    elif [[ $reason != gone ]] && (( at > END_BY + 60 )); then alone="after the fleet's tmux server had ended"; fi
  fi
  if [[ -n $END_PID && -z $alone ]]; then
    STOP_WHY="was stopped when the fleet's tmux server ended${since:- (the machine did not restart)}"
    STOP_FACTS=$(server_end_said)
  elif [[ -n $since && $at == - ]]; then
    STOP_WHY="was stopped when the machine restarted (the PC, or only WSL)"
  elif [[ -n $since || -n $alone ]]; then
    STOP_WHY="$ended$when${alone:+, $alone}$since"
  elif [[ -n $2 ]] && (( start >= $2 )); then
    STOP_WHY="$ended$when, alone: the fleet's tmux server still runs"
  elif [[ $at == - ]]; then
    STOP_WHY="was stopped when the fleet's tmux server ended (the machine did not restart)"
  else
    STOP_WHY="$ended$when, and the fleet's tmux server it ran on has ended too (the machine did not restart)"
  fi
  return 0
}

# The transcript of session SID, in any config folder's projects. -H: a second
# folder's projects is a link to the first's, and find walks no linked start without it.
transcript() { # SID
  local dir
  for dir in ${FLEET_PROJECTS:-$(for d in $FLEET_ACCOUNTS; do printf '%s/projects ' "$d"; done)}; do
    find -H "$dir" -mindepth 2 -maxdepth 2 -name "$1.jsonl" -type f 2>/dev/null
  done | head -1
}

# The transcript of orchestrator session SID: where the fleet hook's card says
# Claude Code writes it, else found in every config folder, his own among them.
orch_transcript() { # SID
  local tp
  tp=$(jq -r '.transcript_path // empty | strings' "$KLEPSYDRA_DIR/fleet/$1.json" 2>/dev/null)
  if [[ -n $tp && -f $tp ]]; then printf '%s\n' "$tp"; return 0; fi
  FLEET_ACCOUNTS="$FLEET_ACCOUNTS ${FLEET_HEPH_ACCOUNTS:-} $(heph_config)" transcript "$1"
}

# One line in AJ's needs-you.md, named by MARK, through ci_watch.py's own
# writer (CI's lines and these share one rule for where a line goes and how it
# leaves: a temp file beside it, read again when someone saved it meanwhile).
# An alert, never a choice. Fails when the file does not hold the change.
needs_you_line() { # add MARK TEXT | drop MARK
  local f=${NEEDS_YOU:-${FLEET_NEEDS_YOU:-$FLEET_BRIEFING/needs-you.md}} cw
  cw="$(dirname "${BASH_SOURCE[0]}")/ci_watch.py"
  case $1 in
    add) FLEET_QUEUE=$f python3 -I "$cw" needs-you add --alert "$2" "$3" 2>/dev/null ||
      { flog WARN "needs-you line not written" event=fleet.needs_you.not_written path="$f" mark="$2"; return 1; } ;;
    drop) FLEET_QUEUE=$f python3 -I "$cw" needs-you drop "$2" 2>/dev/null ||
      { flog WARN "needs-you line not dropped" event=fleet.needs_you.not_dropped path="$f" mark="$2"; return 1; } ;;
    *) return 2 ;;
  esac
}

# AJ's messages to the orchestrator session SID since his state file was last written,
# as "- " lines (his typed prompts only: no meta, tool results, notices or the
# fleet's own prompts, fleet_prompt_re, such as an earlier recover's note). Of two
# files the older counts, so a message may come twice but is never left out. -L: a
# link has a time of its own.
heph_asks() { # SID FILE...
  local tp since="" at f
  tp=$(orch_transcript "$1")
  [[ -n $tp ]] || return 0
  for f in "${@:2}"; do
    at=$(stat -L -c %Y -- "$f" 2>/dev/null) || at=0
    [[ -n $since ]] && (( since <= at )) || since=$at
  done
  jq -r --argjson since "${since:-0}" --arg fleet "$(fleet_prompt_re)" '
    select(.type == "user" and (.isMeta | not) and (.message.content | type) == "string")
    | select((.timestamp // "" | sub("\\.[0-9]+Z$"; "Z") | try fromdateiso8601 catch 0) > $since)
    | .message.content | select(startswith("<") | not) | select(sub("^\\s+"; "") | test($fleet) | not)
    | gsub("\n"; " ") | .[0:1000]' "$tp" 2>/dev/null | tail -20 | sed 's/^/- /'
}

# The note a fresh orchestrator starts from: why it replaces the last one, where
# its state is (its state file, the queue), what the fleet does meanwhile, and AJ's
# messages to the last one since that file was written.
heph_note() { # WHY SID DOING [FRESH: no session to replace]
  local asks lead="; you replace it" files=() read name
  mapfile -t files < <(orch_files)
  read=${files[0]} name=${files[0]##*/}
  [[ -z ${files[1]:-} ]] || read="${files[0]} and ${files[1]} (two state files, where there should be one: fleet doctor says more)"
  asks=$(heph_asks "$2" "${files[@]}")
  [[ -n ${4:-} ]] && lead=""
  printf 'Fresh start: the orchestrator %s%s. Read %s first, then the "Running now" lines in %s/queue.md; %s Put anything below that changes the plan into %s now.\n\n' "$1" "$lead" "$read" "$FLEET_BRIEFING" "$3" "$name" &&
    printf "AJ's messages to the last orchestrator after %s was last written:\n%s\n" "$name" "${asks:-- (none)}"
}
# The value orchestrator.face keeps for VOICE (#451 part 3 is its turn), or nothing for a worker's voice.
orch_face_of() { case $1 in bf_emma) echo athena ;; am_michael) echo heph ;; esac; } # VOICE
orch_voice_of() { case $1 in athena) echo bf_emma ;; heph) echo am_michael ;; esac; } # what orchestrator.face keeps
# The name the theme worn gives VOICE, from the file the fleet hook reads it from (its CAST): nothing
# when there is no such file or the theme has no such character.
orch_face_name() { # VOICE
  local cast=${KLEPSYDRA_CAST:-$KLEPSYDRA_DIR/cast.json}
  [[ -n ${KLEPSYDRA_CAST:-} || -f $cast ]] || cast=$FLEET_HOOK_DIR/klepsydra-cast.json
  jq -r --arg v "$1" '.characters[$v].name // empty | strings | gsub("[[:cntrl:]]+"; " ") | select(test("\\S"))' "$cast" 2>/dev/null
}

# Tokens one request may carry (a session's whole context, re-sent with each
# call) before the resume service asks the worker to checkpoint and start
# fresh. The wall's ledger.js CONTEXT_BUDGET holds the same number.
FLEET_CONTEXT_BUDGET=${FLEET_CONTEXT_BUDGET:-300000}

# What an engine process runs now, for the resume service's agy rules.
# The hook reads the same tree; tests point FLEET_PROC at a fake /proc.
PROC_ROOT=${FLEET_PROC:-/proc}
# --- proc stat: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-launch.sh, hooks/klepsydra-browser.sh and fleet/lib.sh ---
# Fields of $PROC_ROOT/<pid>/stat after the command name, into the caller's
# `stat`: [0] is the state, [1] the parent pid, [19] the start time (field 22).
# The name sits in parentheses and may itself contain spaces or ")".
proc_stat() { # pid
  local raw=""
  { IFS= read -r raw <"$PROC_ROOT/$1/stat"; } 2>/dev/null
  [[ $raw == *") "* ]] || return 1
  read -r -a stat <<<"${raw##*") "}"
  (( ${#stat[@]} > 19 ))
}

# Whether `pid` runs with start time `start`: a zombie has exited, and a pid
# with another start time is a later process.
proc_is() { # pid start
  local -a stat=()
  [[ $1 =~ ^[0-9]+$ && $2 =~ ^[0-9]+$ ]] || return 1
  proc_stat "$1" && [[ ${stat[0]} != Z && ${stat[19]} == "$2" ]]
}

# The kernel's release string ("...microsoft-standard-WSL2" under WSL), into the
# caller's `osrelease`; fails when it cannot be read.
proc_osrelease() {
  osrelease=""
  { IFS= read -r osrelease <"$PROC_ROOT/sys/kernel/osrelease"; } 2>/dev/null
  [[ -n $osrelease ]]
}
# --- end proc stat ---

# The hook's lock folder, so the resume service writes a session file under
# the hook's own lock.
# --- lock dir: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-launch.sh, hooks/klepsydra-browser.sh, statusline/klepsydra-statusline.sh and fleet/lib.sh ---
# The folder for the locks and stamps every caller must share: one per host and
# boot in ~/.local/state/klepsydra (KLEPSYDRA_STATE), made with mode 0700 and
# used only while it and the folder above it are ours, not symlinks and the
# folder above it is writable by no one else. Sets LOCK_DIR, or empties it,
# says why in LOCK_WHY and fails; never waits, never prints. Not
# XDG_RUNTIME_DIR: a WSL boot sets it before logind makes it, and the overlay's
# shells may lack it, so callers would split between two locks (#517). Making
# this boot's folder removes this host's folders last changed before this boot
# began (btime), which only ended boots can be. Another host's are untouched
# while hostnames differ (same-name hosts on one shared HOME still prune each
# other). An unusable hostname never prunes, so run-_-* accumulates one small
# folder per boot. The host is the kernel's hostname, so renaming a host
# mid-boot moves its lock.
lock_why() { # PATH [w]: fails with LOCK_WHY set when PATH is no folder of ours (w: or not writable)
  local mode
  if [[ -L $1 ]]; then LOCK_WHY="$1 is a symlink"
  elif [[ ! -e $1 ]]; then LOCK_WHY="$1 is missing"
  elif [[ ! -d $1 ]]; then LOCK_WHY="$1 is not a folder"
  elif [[ ! -O $1 ]]; then LOCK_WHY="$1 belongs to another user"
  elif [[ -n ${2:-} && ! -w $1 ]]; then
    mode=$(stat -c %A -- "$1" 2>/dev/null)
    if [[ ${mode:2:1} == w ]]; then LOCK_WHY="$1 cannot be written (a read-only file system, or locked)"
    else LOCK_WHY="$1 is not writable (mode ${mode:-unknown})"; fi
  else return 0; fi
  return 1
}
# shellcheck disable=SC2034 # LOCK_WHY is for the caller
lock_dir() {
  local base=${KLEPSYDRA_STATE:-} given boot="" host="" run old name mode key val btime="" m err prune=1
  LOCK_DIR="" LOCK_WHY=""
  if [[ -z $base ]]; then
    if [[ -n ${HOME:-} ]]; then base=$HOME
    else local HOME; unset HOME; base=~; fi # bash reads the password file's home
    base=$base/.local/state/klepsydra
  fi
  given=$base
  while [[ $base == */ ]]; do base=${base%/}; done
  if [[ $base != /* ]]; then
    if [[ $given == /* ]]; then LOCK_WHY="the state folder cannot be /"
    else LOCK_WHY="the state folder '$given' is not an absolute path"; fi
    return 1
  fi
  # builtin reads: no process
  { read -r boot <"${KLEPSYDRA_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  [[ $boot =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || boot=unknown prune=0
  { read -r host <"${KLEPSYDRA_HOSTNAME:-/proc/sys/kernel/hostname}"; } 2>/dev/null
  [[ ${#host} -le 253 && $host =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || host=_ prune=0 # no hostname has a _, so no host's prune reaches it
  run=$base/run-$host-$boot
  if [[ ! -e $run && ! -L $run ]]; then
    if [[ ! -e $base && ! -L $base ]]; then
      if ! err=$({ mkdir -p -- "${base%/*}" && mkdir -m 700 -- "$base"; } 2>&1); then
        if [[ ! -e $base && ! -L $base ]]; then # not another caller's mkdir winning
          LOCK_WHY="cannot make $base${err:+: ${err##*: }}"; return 1
        fi
      fi
    fi
    lock_why "$base" || return 1
    mode=$(stat -c %a -- "$base" 2>/dev/null) # once a boot: others could plant links
    if [[ ! $mode =~ ^[0-7]{3,4}$ ]] || (( (8#$mode & 8#022) != 0 )); then
      LOCK_WHY="$base is writable by its group or others (mode ${mode:-unknown})"; return 1
    fi
    if err=$(mkdir -m 700 -- "$run" 2>&1); then
      if (( prune )); then
        while read -r key val; do [[ $key == btime ]] && { btime=$val; break; }; done 2>/dev/null </proc/stat
        for old in "$base/run-$host-"*; do
          name=${old##*/}; name=${name#"run-$host-"}
          [[ $btime =~ ^[0-9]+$ && $name =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ &&
            $old != "$run" && -d $old && ! -L $old ]] || continue
          m=$(stat -c %Y -- "$old" 2>/dev/null) && [[ $m =~ ^[0-9]+$ ]] && (( m < btime )) && rm -rf -- "${old:?}" 2>/dev/null
        done
      fi
    elif [[ ! -e $run && ! -L $run ]]; then # not another caller's mkdir winning
      LOCK_WHY="cannot make $run${err:+: ${err##*: }}"; return 1
    fi
  fi
  lock_why "$base" && lock_why "$run" w || return 1
  LOCK_DIR=$run
}
# --- end lock dir ---

# --- live shells: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# How many tool calls the engine process `pid` runs now: its child shells, one
# per call however many subshells or pipes the call starts, less the one
# running this hook (`me` and its parents). Claude Code's footer counts them
# so; the hook events cannot, since none fires when a background shell ends
# mid-turn. agy runs each call as `bash -c CMD` too, and starts its MCP servers
# as npm, uv or node, never a shell (agy 1.5.17, 11-25), so the same rule
# counts its tasks and never its servers. A zombie has ended; sh and dash are
# hook wrappers (dash keeps its process for `sh -c CMD`), never a tool call:
# the engines run those in bash or zsh, or the CLAUDE_CODE_SHELL it names.
# Where /bin/sh is bash, a hook wrapper can briefly count; the card's min with
# its set bounds that. Prints nothing when no children list is readable, 0 for
# an empty one, and nothing under CLAUDE_CODE_SHELL_PREFIX, whose wrapper
# hides the shell.
live_shells() { # pid me
  local pid=$1 p=$2 f child comm n=0 listed=0 i own=${CLAUDE_CODE_SHELL:-}
  local -a stat=() callers=()
  [[ -n ${CLAUDE_CODE_SHELL_PREFIX:-} ]] && return 0
  own=${own##*/}
  [[ $own == sh || $own == dash ]] && own=""
  for ((i = 0; i < 32; i++)); do
    [[ $p == "$pid" ]] && break
    callers+=("$p")
    proc_stat "$p" || break
    p=${stat[1]}
    (( p >= 1 )) || break
  done
  for f in "$PROC_ROOT/$pid"/task/*/children; do
    [[ -r $f ]] || continue
    listed=1
    for child in $(<"$f"); do
      [[ $child =~ ^[0-9]+$ ]] || continue
      [[ " ${callers[*]} " == *" $child "* ]] && continue
      proc_stat "$child" && [[ ${stat[0]} == Z ]] && continue
      comm=""
      { IFS= read -r comm <"$PROC_ROOT/$child/comm"; } 2>/dev/null
      # bwrap: a call in Claude Code's sandbox.
      [[ $comm == bash || $comm == zsh || $comm == bwrap || (-n $own && $comm == "${own:0:15}") ]] && n=$((n + 1))
    done
  done
  (( listed )) && printf '%s' "$n"
}
# --- end live shells ---

# --- day line: identical in fleet/heavy.sh and fleet/lib.sh ---
# One line, {"v":1,"t":T,"k":KIND,FIELDS}, in the wall's day log
# KLEPSYDRA_DIR/history/YYYY-MM-DD.jsonl (T's UTC day), under that folder's .lock.
day_line() { # T KIND JSON-FIELDS
  local h=${KLEPSYDRA_DIR:-}/history day hl
  [[ -n ${KLEPSYDRA_DIR:-} && -d $h ]] || return 0
  TZ=UTC0 printf -v day '%(%Y-%m-%d)T' "$1"
  [[ -e $h/$day.jsonl.full ]] && return 0 # the hook's prune marks a day past 16 MiB
  [[ -L $h || -L $h/$day.jsonl ]] && return 0 # a link is followed nowhere, as history_append
  # Opened and closed by hand: a {var} redirection on a command leaves its
  # descriptor open after it (bash's varredir_close is off), and with it the flock.
  { exec {hl}>>"$h/.lock"; } 2>/dev/null || return 0
  { flock -w 5 "$hl" && printf '{"v":1,"t":%s,"k":"%s",%s}\n' "$1" "$2" "$3" >>"$h/$day.jsonl"; } 2>/dev/null
  exec {hl}>&-
  return 0
}
# --- end day line ---

# --- day log: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# Append TEXT, whole lines, to today's hook day log (#656) in DIR (the app's
# data dir), the file the wall's water clock reads. Every caller holds the
# fleet lock, which orders the appends. A link, or a file the prune marked
# full, takes nothing.
history_append() { # dir now text
  local dir f day
  [[ -n $1 && -n $3 ]] || return 0
  dir=$1/history
  TZ=UTC printf -v day '%(%F)T' "$2"
  f=$dir/hook-$day.jsonl
  # The data dir may be a 9p mount (WSL's /mnt/c), where each test costs a
  # round trip: three tests and the append, and the folder made only when an
  # append fails.
  [[ -L $dir || -L $f || -e $f.full ]] && return 0
  { printf '%s' "$3" >>"$f"; } 2>/dev/null && return 0
  [[ -d $dir ]] || mkdir -p -- "$dir" 2>/dev/null || return 0
  [[ -L $dir ]] || { printf '%s' "$3" >>"$f"; } 2>/dev/null
  return 0
}
# The day log's line when a session file's state moved from OLD's to NEW's
# (the files' own text, compact or spaced); nothing when it did not.
history_state() { # dir now sid old new
  local line=""
  state_line "$2" "$3" "$4" "$5"
  history_append "$1" "$2" "$line"
}

# Sets `line` to the day log's state line when NEW's state differs from OLD's,
# else to "".
state_line() { # now sid old new
  local was="" is="" re='"state"[[:space:]]*:[[:space:]]*"([a-z_]+)"'
  line=""
  [[ $3 =~ $re ]] && was=${BASH_REMATCH[1]}
  [[ $4 =~ $re ]] && is=${BASH_REMATCH[1]}
  [[ -n $is && $is != "$was" ]] || return 0
  printf -v line '{"v":1,"t":%s,"sid":"%s","k":"state","s":"%s"}\n' "$1" "$2" "$is"
}
# --- end day log ---

# Replace a session's file with TEXT, whole and for its owner alone, as the hook's write_atomic does:
# it holds what the session said.
put_session() { # FILE TEXT
  local tmp=$1.$$.tmp
  if (umask 077 && printf '%s\n' "$2" >"$tmp") 2>/dev/null; then
    mv -f -- "$tmp" "$1" 2>/dev/null || rm -f -- "$tmp"
  else
    rm -f -- "$tmp"
  fi
}

# keepalive's and the worker cap's.
# The Claude Code that PANE runs on the fleet's tmux server: the pane's own
# process (launch.sh's exec chain leaves claude there), or the only child of a
# shell that is (phylax respawns an idle pane as `<shell> -lic "claude --resume
# ID; ..."`). Prints the session its command line names with an exact
# `--session-id ID` or `--resume ID` pair (or `=ID`), or nothing (a hand start). Only those
# processes count: a tmux server keeps the command line of the first session it
# started, and a grep can name an id too. Fails when no Claude Code runs there.
pane_claude() { # PANE
  local info pid a claude_argv=() pc_kids=()
  info=$(t display-message -p -t "$1" '#{pane_id} #{pane_dead} #{pane_pid}' 2>/dev/null) || return 1
  [[ $info == "$1 0 "* ]] || return 1
  pid=${info##* }
  [[ $pid =~ ^[0-9]+$ ]] || return 1
  { mapfile -d '' -t claude_argv <"${FLEET_PROC:-/proc}/$pid/cmdline"; } 2>/dev/null || return 1
  a=${claude_argv[0]-} a=${a##*/} a=${a#-}
  if [[ $SHELLS == *" $a "* ]]; then
    { read -r -a pc_kids <"${FLEET_PROC:-/proc}/$pid/task/$pid/children"; } 2>/dev/null
    (( ${#pc_kids[@]} == 1 )) && [[ ${pc_kids[0]} =~ ^[0-9]+$ ]] || return 1
    { mapfile -d '' -t claude_argv <"${FLEET_PROC:-/proc}/${pc_kids[0]}/cmdline"; } 2>/dev/null || return 1
  fi
  [[ ${claude_argv[0]-} == claude || ${claude_argv[0]-} == */claude ]] || return 1
  argv_session --session-id --resume
  printf '%s' "$ARGV_SESSION"
}

# --- claude argv: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# Sets ARGV_SESSION to the id Claude Code's command line (the caller's array
# claude_argv) names in an exact `FLAG ID` or `FLAG=ID` pair, for any FLAG
# given, or to nothing. A prompt or a grep naming an id is no such pair.
argv_session() { # FLAG...
  local a f prev=""
  ARGV_SESSION=""
  for a in "${claude_argv[@]:1}"; do
    for f; do
      if [[ $prev == "$f" && $a =~ $UUID_RE ]]; then ARGV_SESSION=$a; return 0; fi
      if [[ $a == "$f="* && ${a#*=} =~ $UUID_RE ]]; then ARGV_SESSION=${a#*=}; return 0; fi
    done
    prev=$a
  done
  return 0
}
# --- end claude argv ---
# The orchestrator's session crons: the move and fleet recover add them to fleet schedule.
# The session crons the orchestrator hook recorded at SID's last stop, one JSON
# object a line (id, schedule, recurring, prompt), plus fid, the fleet schedule id
# it takes (cron-<its id>, lowercased, other characters as -, cut at 40), and cut,
# whether Claude Code cut its prompt at 1000 characters ("… [+N chars]"); nothing
# for another session. Ids that clean up alike get -2, -3... in the order of
# their raw ids, never a name another cron cleans up to (each such name is kept
# for it first), so no cron of the record replaces another, and the move's note
# and the import name each the same way whatever order the record lists them in
# (crons whose raw ids tie, one id twice or several null or empty ones, which
# Claude Code never writes, keep record order). A self-paced /loop's
# wakeup (its prompt a loop sentinel) is left out: it meant nothing outside it.
orch_crons_of() { # SID [FILE]: fails only when the record is there and does not read
  local f=${2:-$FLEET_STATE/orchestrator.crons}
  [[ -n $1 && -e $f ]] || return 0
  jq -c --arg s "$1" 'select(.session == $s) | [.crons[]? | objects
    | select(.prompt // "" | tostring | startswith("<<autonomous-loop") | not)]
    | to_entries
    | map(.base = "cron-" + (.value.id // "" | tostring | ascii_downcase | gsub("[^a-z0-9._-]"; "-") | .[0:40] | if . == "" then "x" else . end))
    | . as $es
    # taken: each base held for the first cron (by raw id) that cleans up to it;
    # the rest take the first base-N no cron cleans up to and none took.
    | (reduce (sort_by(.value.id // "" | tostring) | .[]) as $e ({taken: ($es | map({(.base): false}) | add // {}), fid: {}};
        . as $st
        | (if $st.taken[$e.base] then first(range(2; 1000) | "\($e.base[0:44])-\(.)" | select(. as $c | $st.taken | has($c) | not)) else $e.base end) as $fid
        | .taken[$fid] = true | .fid[$e.key | tostring] = $fid) | .fid) as $fids
    | .[] | .value + {fid: $fids[.key | tostring], cut: (.value.prompt // "" | tostring | test("… \\[\\+[0-9]+ chars\\]$"))}' "$f" 2>/dev/null
}

# Add the session crons SID held to fleet schedule, once its pane has closed (a
# one-shot as its next match only), then drop the record. Each id is its fid.
# One fleet schedule refuses (a schedule it cannot read, a one-shot whose time
# passed, its lock held) is kept in orchestrator.crons.refused
# with schedule.py's reason and sent to the new face in NEW to add by hand. A
# record that does not read is moved aside to orchestrator.crons.unread-<time>
# (the new face's first stop would write over it) and he is told.
orch_crons_import() { # SID NEW [FILE]: FILE (orchestrator.crons by default) is the record read
  local cf=${3:-$FLEET_STATE/orchestrator.crons} fid sched rec prompt pf lst n=0 nrefused=0 refused="" got="" err reason aside="" unread=0 tell=0
  local -a once=() rcs=()
  pf=$(mktemp) || return 0
  lst=$(mktemp) || { rm -f -- "${pf:?}"; return 0; }
  orch_crons_of "$1" "$cf" | jq -j '.fid, "\u0000", (.schedule | tostring), "\u0000", (.recurring | tostring), "\u0000", (.prompt | tostring), "\u0000"' >"$lst" 2>/dev/null
  rcs=("${PIPESTATUS[@]}")
  if (( rcs[0] || rcs[1] )); then
    unread=1
    aside=$cf.unread-$(date +%Y%m%d-%H%M%S)
    if mv -- "$cf" "$aside" 2>/dev/null; then
      printf 'The last face'"'"'s session crons record did not read, so none of its crons joined fleet schedule (klepsydra#444). It is kept in %s: read it and add each with fleet schedule add, or tell AJ.\n' "$aside" >"$pf" && tell=1
    else
      aside=""
    fi
  else
    while IFS= read -r -d '' fid && IFS= read -r -d '' sched && IFS= read -r -d '' rec && IFS= read -r -d '' prompt; do
      once=() err="its prompt could not be written whole"
      [[ $rec == false ]] && once=(--once)
      if printf '%s\n' "$prompt" >"$pf" && err=$(python3 -I "$(dirname "${BASH_SOURCE[0]}")/schedule.py" add "$fid" --cron="$sched" "${once[@]}" --prompt-file "$pf" 2>&1 >/dev/null); then
        n=$((n + 1))
      else
        nrefused=$((nrefused + 1))
        reason=${err##*$'\n'} reason=${reason#fleet schedule: }
        prompt=$(tr -s '[:space:]' ' ' <<<"$prompt") prompt=${prompt% }
        refused+="$fid ($sched, $([[ $rec == false ]] && echo once || echo recurring); refused: ${reason:-no reason given}): $prompt"$'\n'
      fi
    done <"$lst"
    rm -f -- "$cf"
    if [[ -n $refused ]]; then
      printf '%s' "$refused" >"$FLEET_STATE/orchestrator.crons.refused"
      printf 'fleet schedule could not take these session crons from the last face (klepsydra#444), each with its reason; add each with fleet schedule add (a schedule it reads: numbers, *, ranges, lists, steps), or tell AJ:\n%s' "$refused" >"$pf" && tell=1
    fi
  fi
  # One message to the new face, whichever path wrote it.
  (( tell )) && got=$(inbox_deliver "$2" "$pf" any)
  rm -f -- "${pf:?}" "${lst:?}"
  if (( unread )) && [[ -n $aside ]]; then
    flog WARN "the orchestrator's session crons record does not read; moved aside for a hand look" event=fleet.orchestrator.crons.unread session="$1" file="$aside" told="$got"
  elif (( unread )); then
    flog ERROR "the orchestrator's session crons record does not read and could not be moved aside; kept where it is" event=fleet.orchestrator.crons.unread session="$1" file="$cf"
  elif (( n + nrefused )); then
    flog "$( ((nrefused)) && echo WARN || echo INFO)" "the orchestrator's session crons joined fleet schedule" event=fleet.orchestrator.crons.imported session="$1" added="$n" refused="$nrefused" told="$got"
  fi
  return 0
}

# The worker cap: the one place a worker start is decided.
# shellcheck source=fleet/cap.sh
. "$(dirname "${BASH_SOURCE[0]}")/cap.sh"
