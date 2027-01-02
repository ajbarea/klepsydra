#!/usr/bin/env bash
# launch.sh NAME TEXTFILE [claude args...]: open a fleet tmux window running
# claude, with a session id of its own, inside a memory- and task-capped systemd
# scope in the fleet's slice, whose cap holds every scope's total: a runaway test
# or build is killed there instead of freezing WSL, and claude, ranked last for
# the OOM killer, outlives it (lib.sh, oom-tool.sh); with Remote Control on
# (--remote-control NAME) and TEXTFILE as its first prompt; nothing is typed into
# the pane. Registers the pane, session and folder in panes.tsv for NAME when NAME
# is a fleet agent (a row exists, or task-NAME.src).
# The session runs on FLEET_ACCOUNT's config folder when set, else on the
# first logged-in account with room and a free slot under the worker cap, in
# FLEET_ACCOUNTS order (cap_best_account).
# The whole launch has FLEET_LAUNCH_DEADLINE seconds (a session that takes no
# keys fails in bounded time instead of holding its caller), and only the
# window's creation is serialised with other launches.
# Prints one line: pane=%N session=UUID account=DIR avail=MiB brief=started|blocked-by-limit|login-expired|NOT-DELIVERED.
# A brief Claude Code answers with an expired login prints pane=none and
# brief=login-expired and exits 1: the pane is closed, the folder marked
# (mark_login_expired, so the next pick skips it) and NAME's row left as it was.
# A folder already marked opens no pane and prints the same.
# The worker cap (fleet/cap.sh) holds every launch but the orchestrator's:
# over its account's cap a launch is refused, printing "CAP: " and who runs
# (exit 2); --force REASON first launches anyway and logs REASON. FLEET_REPLACES
# names the pane a fresh session replaces (fresh()), which adds no worker; a
# NAME already running in another pane is refused, since its row would move and
# leave the old session running uncounted.
set -u
FLEET_TARGET=fleet::launch
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: launch.sh [--force REASON] NAME TEXTFILE [claude args...]"
force="" forced=0
case ${1:-} in
  --force) forced=1 force=${2:-}; shift; (( $# )) && shift ;;
  --force=*) forced=1 force=${1#--force=}; shift ;;
esac
if (( forced )) && [[ $force != *[![:space:]]* || $force == -* ]]; then
  err "launch.sh: --force needs a reason, the next argument"; exit 2
fi
fleet_guard_positional "$usage" 0 "${@:1:2}"
(( $# >= 2 )) || { err "$usage"; exit 2; }
# A refused brief, on stderr and in the fleet log (fleet recover keeps no stderr).
refuse() { err "$1"; flog ERROR "launch refused: $1" event=fleet.launch.refused name="$name"; exit 2; }
name=$1 txt=$2
shift 2
stopped_out() { # the fleet is stopped: nothing starts
  stop_refuses "launch of $name refused" || return 0
  echo "launch refused: the fleet is stopped since $STOPPED_AT, by $STOPPED_BY" # logcheck: ignore[stderr-for-errors] # the result line callers read
  exit 2
}
stopped_out
# A face's name launches the orchestrator wearing that face: under any
# other name he would run as a worker (worker slice, settings and a worker face).
case ${name,,} in
  athena | hephaestus)
    # The name decides the face, over a FLEET_VOICE the launcher left set.
    [[ ${name,,} == athena ]] && FLEET_VOICE=bf_emma || FLEET_VOICE=am_michael
    FLEET_SETTINGS=${FLEET_SETTINGS-}
    flog INFO "launch: a face's name starts the orchestrator" event=fleet.launch.face_renamed asked="$name" name="$FLEET_ORCH_NAME" voice="$FLEET_VOICE"
    name=$FLEET_ORCH_NAME
    ;;
esac
# The pane's shell reads the brief from the session's folder, not this one.
src=$txt
txt=$(readlink -f -- "$src") || refuse "no brief at $src"
[[ -r $txt ]] || refuse "no brief at $txt"
# It goes on claude's command line, where one argument holds at most 128 KiB.
fits() { (( $1 <= ${FLEET_BRIEF_MAX:-120000} )) || refuse "the brief is $1 bytes, over the ${FLEET_BRIEF_MAX:-120000} a command line argument holds: $txt"; }
fits "$(stat -c %s -- "$txt")"
# Text and nothing else, as a message is: PLAIN goes in, and is what the checks read.
plain_text "name=$name" <"$txt" || refuse "the brief could not be cleaned, so nothing starts: $txt"
[[ $PLAIN == *[![:space:]]* ]] || refuse "no brief at $txt"
# claude would read a brief that starts with "-" as an option.
[[ $PLAIN != -* ]] || refuse "a brief cannot start with -: $txt"
fits "$(LC_ALL=C; printf '%s' "${#PLAIN}")"
avail=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
if (( avail < ${FLEET_MIN_AVAIL_MB:-3000} )); then
  flog WARN "launch held: too little memory" event=fleet.launch.held name="$name" avail_mb="$avail"
  echo "HOLD: only ${avail} MiB available" # logcheck: ignore[stderr-for-errors] # the result line callers read; flog has it on stderr
  exit 2
fi
dir=${FLEET_DIR:-$HOME/ajsoftworks}
sid=$(cat /proc/sys/kernel/random/uuid)
replaces=${FLEET_REPLACES:-}
account=${FLEET_ACCOUNT:-}
if [[ -z $account ]]; then
  if [[ $name == "$FLEET_ORCH_NAME" ]]; then account=$(as_heph best_account "$(date +%s)")
  else account=$(cap_best_account "$(date +%s)" "$name" "$replaces"); fi
fi
account=${account:-$FLEET_DEFAULT_CONFIG}
account=$(cap_folder "$account") # "~/.claude/" is the default too, which must not set CLAUDE_CONFIG_DIR
# A folder already marked (every folder is, when the pick fell back to one):
# no pane. AJ was told when it was marked, so this is no new ERROR.
if login_expired "$account"; then
  flog INFO "launch skipped: the login on its config folder expired and is not renewed yet" event=fleet.launch.login_expired name="$name" account="$account" command="$(login_cmd "$account")"
  echo "pane=none session=$sid account=$account avail=${avail}MiB brief=login-expired" # logcheck: ignore[stderr-for-errors] # the result line
  exit 1
fi
# The worker cap. The reservation counts this launch until it exits,
# by when its row names the new pane.
marker="" told=""
on_exit() {
  # The caller takes the mark away (FLEET_KEEP_MARK) once it was told of the pane, not before.
  [[ -n $marker && ( ${FLEET_KEEP_MARK:-0} != 1 || -z $told ) ]] && rm -f -- "$marker"
  cap_release "$name" $$
}
trap on_exit EXIT
if [[ $name != "$FLEET_ORCH_NAME" ]]; then
  if ! cap_reserve "$account" "$name" $$ "$replaces" "$forced"; then
    case $CAP_WHY in
      running | starting)
        # A second session under one name: the row would follow the new one
        # and leave the old running, counted nowhere.
        where="runs in $CAP_WHERE"
        [[ $CAP_WHY == starting ]] && where="is being started (pid $CAP_WHERE)"
        flog WARN "launch refused: the agent already runs" event=fleet.launch.refused name="$name" why="$CAP_WHY" where="$CAP_WHERE"
        err "launch refused: $name already $where; relaunch-fresh.sh replaces it, fleet done ends it"
        echo "launch refused: $name already $where" # logcheck: ignore[stderr-for-errors] # the result line
        ;;
      *)
        said=$(cap_said "$account")
        flog WARN "launch refused: the worker cap" event=fleet.launch.refused name="$name" account="$account" running="$CAP_N" cap="$CAP_MAX" who="$CAP_WHO" waiting="$CAP_WAITING"
        err "launch refused: $said. Wait for one to finish (fleet done), or pass --force REASON first."
        echo "CAP: $said" # logcheck: ignore[stderr-for-errors] # the result line callers read
        ;;
    esac
    exit 2
  fi
  (( forced )) && flog WARN "launch over the worker cap: forced" event=fleet.launch.forced name="$name" account="$account" reason="$force" running="$CAP_N" cap="$CAP_MAX" who="$CAP_WHO"
fi
# Workers bypass permissions and the orchestrator does not, so the orchestrator's SendMessage would wait
# for AJ's approval; worker-settings.json accepts it (AJ approved).
# The subagent cap is the brief tail's own number (fleet/test_fleet.sh compares them).
# FLEET_SETTINGS="" starts it without them (the orchestrator, fleet recover).
# Who speaks is keryx's own setting, which `fleet voices` keeps in line with
# Settings' Voices mode, so no session is started with KERYX_ENABLED.
settings=${FLEET_SETTINGS-$FLEET_STATE/worker-settings.json}
# A worker gets the shared rules (brief-tail.md, rendered for this machine's
# briefing folder) in its system prompt, which compaction keeps and a /clear
# builds again (#317); the orchestrator has his state file.
rules=""
if [[ $name != "$FLEET_ORCH_NAME" ]]; then
  rules_src=$FLEET_STATE/brief-tail.md
  [[ -e $rules_src || -L $rules_src ]] || rules_src=$here/brief-tail.md
  if [[ ! -r $rules_src ]]; then
    flog ERROR "launch refused: the shared rules file is missing, empty or has no Resources: line" event=fleet.launch.refused name="$name" rules="$rules_src"
    err "no shared rules at $rules_src; nothing launched"
    exit 2
  fi
  mkdir -p -- "$FLEET_STATE" 2>/dev/null
  rules=$FLEET_STATE/brief-tail.rendered.md
  if ! rules_tmp=$(mktemp -- "$FLEET_STATE/brief-tail.rendered.XXXXXX" 2>/dev/null); then
    flog ERROR "launch refused: the shared rules file could not be staged" event=fleet.launch.refused name="$name" rules="$rules"
    err "could not write shared rules at $rules; nothing launched"
    exit 2
  fi
  if ! briefing_paths <"$rules_src" >"$rules_tmp" || ! grep -q '^Resources: ' "$rules_tmp" 2>/dev/null; then
    rm -f -- "${rules_tmp:?}"
    flog ERROR "launch refused: the shared rules file is missing, empty or has no Resources: line" event=fleet.launch.refused name="$name" rules="$rules_src"
    err "no shared rules at $rules_src; nothing launched"
    exit 2
  fi
  if [[ -f $rules ]] && cmp -s -- "$rules_tmp" "$rules"; then
    rm -f -- "${rules_tmp:?}"
  elif ! mv -fT -- "$rules_tmp" "$rules"; then
    rm -f -- "${rules_tmp:?}"
    flog ERROR "launch refused: the shared rules file could not be written" event=fleet.launch.refused name="$name" rules="$rules"
    err "could not write shared rules at $rules; nothing launched"
    exit 2
  fi
fi
# Never the launcher's own KERYX_VOICE: a session launching another (the orchestrator a
# worker) would hand it its own voice. A worker needs none: keryx speaks in the
# face the fleet hook gives its card (docs/faces.md).
voice=${FLEET_VOICE:-}
if [[ -z $voice && $name == "$FLEET_ORCH_NAME" ]]; then
  # The face the fleet hook will give this session's card (allocate_face), so
  # the voice keryx speaks in matches the card; the hint file alone can differ.
  if [[ -r $FLEET_HOOK_DIR/klepsydra-fleet.sh ]]; then
    voice=$(bash "$FLEET_HOOK_DIR/klepsydra-fleet.sh" face "$sid" "${FLEET_SUCCEEDS:-}" </dev/null 2>/dev/null)
    [[ $voice == am_michael || $voice == bf_emma ]] || voice=""
  fi
  if [[ -z $voice ]]; then
    case $(tr -d '\r\n ' <"$FLEET_STATE/orchestrator.face" 2>/dev/null) in
      athena|Athena) voice=bf_emma ;;
      *) voice=am_michael ;;
    esac
  fi
fi
# KLEPSYDRA_AGENT names the session's agent to the fleet hook, and
# KLEPSYDRA_SESSION its first session: a helper started from this one's shell
# inherits both, but not --session-id on its command line (docs/faces.md).
# No KERYX_ENABLED from the tmux server's environment either (a server started
# from a session with keryx off would pass it on and outrank keryx's setting).
# FLEET_SUCCEEDS (a session id) names the orchestrator a move replaces.
# KLEPSYDRA_WORKER marks a session started with worker settings, so start-up
# hooks meant for the orchestrator (the stale-PR list) skip it.
# Subscription only: an interactive session never starts on an API
# credential. A key, token or named profile in this environment is dropped
# (NO_KEY_ENV), and a config folder or settings that set one are refused, since
# a session on a key loses the claude.ai login, its connectors and Remote
# Control, and the promotional credit does not cover interactive use.
shown() { # SETTINGS: a file by its name, JSON by its length alone, as the key may be in it
  if [[ ! -f $1 && $1 == *[{}]* ]]; then printf 'JSON, %s characters' "${#1}"; else printf '%s' "$1"; fi
}
for s in "$(keyed_settings "$account" "$dir")" ${settings:+"$settings"}; do
  if [[ -n $s ]] && key_settings "$s"; then
    flog ERROR "launch refused: its settings hold an API key helper or key; interactive sessions run on the subscription only (fleet headless runs key jobs)" event=fleet.launch.refused name="$name" settings="$(shown "$s")"
    echo "launch refused: $(shown "$s") sets an API credential" # logcheck: ignore[stderr-for-errors] # the result line
    exit 2
  fi
done
prev=""
for a in "$@"; do
  v=""
  [[ $prev == --settings ]] && v=$a
  [[ $a == --settings=* ]] && v=${a#--settings=}
  # A relative file is read from the session's folder, not this one.
  if [[ -n $v ]] && { key_settings "$v" || { [[ $v != /* ]] && key_settings "$dir/$v"; }; }; then
    v=$(shown "$v")
    flog ERROR "launch refused: --settings holds an API key helper or key" event=fleet.launch.refused name="$name" settings="$v"
    echo "launch refused: --settings sets an API credential ($v)" # logcheck: ignore[stderr-for-errors] # the result line
    exit 2
  fi
  prev=$a
done
succeeds=""
[[ ${FLEET_SUCCEEDS:-} =~ ^[0-9a-f-]{36}$ ]] && succeeds="KLEPSYDRA_SUCCEEDS=$FLEET_SUCCEEDS "
pin=""
[[ $voice =~ ^[a-z0-9_+().-]+$ ]] && pin="KERYX_VOICE=$(printf '%q' "$voice") "
# The worker's own trace (TRACEPARENT): its hooks and every fleet command it
# runs log under it, and its run id is the trace's, not the tmux server's.
worker_tp=$(fleet_new_traceparent)
worker_trace=${worker_tp:3:32}
# The pane's shell reads the cleaned copy once its window is up, so it stays; one a day old goes.
mkdir -p -- "$FLEET_STATE/briefs"
find "$FLEET_STATE/briefs" -maxdepth 1 -type f -name 'given-*.txt' -mmin +1440 -delete 2>/dev/null
txt=$FLEET_STATE/briefs/given-$sid.txt
(umask 077 && printf '%s' "$PLAIN" >"$txt") || { rm -f -- "${txt:?}"; refuse "the brief could not be written whole in $FLEET_STATE/briefs, so nothing starts"; }
plain_said "name=$name"
cmd="$(fleet_oom_floor)env -u KERYX_ENABLED -u KERYX_VOICE -u KLEPSYDRA_WORKER ${NO_KEY_ENV}$(config_env "$account")$(fleet_oom_env)${pin}KLEPSYDRA_AGENT=$(printf '%q' "$name") KLEPSYDRA_SESSION=$sid TRACEPARENT=$worker_tp ${succeeds}${settings:+KLEPSYDRA_WORKER=1 }CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=3 ${FLEET_CLAUDE:-claude} --session-id $sid${settings:+ --settings $(printf '%q' "$settings")}${rules:+ --append-system-prompt-file $(printf '%q' "$rules")} $* --remote-control $(printf '%q' "$name") \"\$(cat -- $(printf '%q' "$txt"))\""
tmax="" role=""
if [[ ${FLEET_SCOPE:-1} != 0 ]]; then
  # A task cap of its own: inherited, it was DefaultTasksMax, which one
  # worker's scope could fill and abort its claude.
  tasks=""
  if tmax=$(fleet_tasks_max); then
    tasks="-p TasksMax=$tmax "
  else
    flog WARN "no task cap readable; the scope inherits DefaultTasksMax" event=fleet.launch.task_cap_unread name="$name"
  fi
  # The orchestrator (launched under FLEET_ORCH_NAME, as doctor and the fleet
  # hook know it) sits in the fleet's slice beside the workers'. No
  # MemoryHigh: past it the kernel throttles the scope, claude too, and never
  # kills (a worker froze there).
  role=worker
  [[ $name == "$FLEET_ORCH_NAME" ]] && role=orchestrator
  # The brief is an argument: a description of its own keeps it out of the unit's
  # name in the journal, and systemd 258 expands ${VAR} in a scope's arguments
  # unless told not to (the flag is new in 254).
  sdrun=${FLEET_SYSTEMD_RUN:-systemd-run} noexpand=""
  v=$($sdrun --version 2>/dev/null | awk 'NR == 1 { print $2 + 0 }')
  (( ${v:-0} >= 254 )) && noexpand="--expand-environment=no "
  cmd="$sdrun --user --scope --collect --unit=fleet-$name-$(date +%s) --description=$(printf '%q' "fleet $name") ${noexpand}$(fleet_slice_opts "$role") -p MemoryMax=${MEM_MAX:-5G} -p MemorySwapMax=${MEM_SWAP:-1G} ${tasks}$cmd"
fi
# The push gate: every repo under the session's folder pushes through the pre-push
# hook that refuses a tree make pre-push has not stamped; installed where it is missing.
gate_said=$(timeout 10 python3 -I "$here/ci_gate.py" ensure "$dir" 2>&1 >/dev/null) ||
  flog WARN "ci gate hook not on in every repo; fleet ci-gate doctor lists where" event=fleet.launch.ci_gate_incomplete dir="$dir" rc="$?" said="${gate_said:0:300}"
began=$SECONDS
DELIVER_DEADLINE=$((SECONDS + ${FLEET_LAUNCH_DEADLINE:-120}))
# Seconds since the launch began, for each line's timing.
took() { printf '%s' "$((SECONDS - began))"; }
# The lock covers only the window's creation, so the new pane is the one that
# appeared; each launch then waits on its own session in parallel.
exec 8>>"$FLEET_STATE/.launch.lock"
flock -w 120 8 || { flog ERROR "launch held: another launch kept the lock for 2 min" event=fleet.launch.held name="$name"; exit 1; }
# Asked again under the lock: fleet stop --all writes its file, then takes this lock once.
stopped_out
before=$(fleet_panes | sort)
# Every fleet launch opens behind the window in view. Its caller brings
# a replacement forward only where AJ was watching the window it replaces
# (fresh, heph_move, relaunch-fresh) or nothing has moved since a cold recover.
# No stdin for the launcher: a caller reading a list on it would lose the rest.
# Nor this launch's own FLEET_* settings: a tmux server the launcher starts copies
# its environment into every later pane, so the orchestrator's FLEET_SETTINGS='' would start
# each worker after him unmarked, on his account.
if ! out=$(cd ~ && env -u FLEET_SETTINGS -u FLEET_ACCOUNT -u FLEET_SUCCEEDS -u FLEET_VIEW_FOLLOW -u FLEET_REPLACES -u KERYX_VOICE -u TRACEPARENT -u FLEET_RUN_ID KLEPSYDRA_CLAUDE="$cmd" KLEPSYDRA_TMUX_SOCKET="$FLEET_SOCK" KLEPSYDRA_BACKGROUND=1 bash "${FLEET_LAUNCHER:-$HOME/.claude/klepsydra-launch.sh}" new "$dir" </dev/null 2>&1 7>&- 8>&-); then
  flog ERROR "launch failed: the launcher refused" event=fleet.launch.failed name="$name" said="$out"
  echo "launch failed: $out" # logcheck: ignore[stderr-for-errors] # the result line
  exit 1
fi
pane=$(comm -13 <(printf '%s\n' "$before") <(fleet_panes | sort) | grep . | head -1)
if [[ -z $pane ]]; then
  flog ERROR "launch failed: no new pane" event=fleet.launch.failed name="$name"
  echo "no new pane" # logcheck: ignore[stderr-for-errors] # the result line
  exit 1
fi
# The resume service leaves a pane alone while its launch runs.
mkdir -p -- "$FLEET_STATE/launching"
marker=$FLEET_STATE/launching/$pane
: >"$marker"
# A mover (the resume service) keeps the mark until it is done with the pane.
# (on_exit removes it.)
trap 'exit 143' TERM INT
exec 8>&-
flog INFO "window opened" event=fleet.worker.launched name="$name" pane="$pane" session_id="$sid" worker_trace="$worker_trace" account="$account" tasks_max="${tmax:-none}" slice="${role:-none}" took_s="$(took)"
# The brief went in as claude's first prompt, and Remote Control came up with
# it. The session's transcript says when the brief was taken (its first
# prompt record) and whether Remote Control is on; the screen only shows a limit.
tp=""
found() { [[ -n $tp ]] || tp=$(FLEET_PROJECTS="$account/projects" transcript "$sid"); [[ -n $tp ]]; }
taken() { limit_line "$1" >/dev/null || { found && grep '"type":"user"' "$tp" | grep -vq '"isMeta":true'; }; }
turned() { started "$1" || { found && grep -q '"type":"assistant"' "$tp"; }; }
# At a limit Claude Code spins, then writes a synthetic assistant record
# (isApiErrorMessage; how soon after the prompt, measured: lib.sh's
# sent_answer_wait) and shows the banner. So a turn counts once it settles: a banner or its first assistant record
# (await_answer, deliver's wait too).
refused() {
  limit_line "$(screen "$pane")" >/dev/null ||
    { found && grep -m1 '"type":"assistant"' "$tp" | grep -q '"isApiErrorMessage":true'; }
}
# An expired login writes the same synthetic record, its text naming /login.
# The first assistant record, once there, decides; only without one is the
# screen read (login_screen: idle, only Claude Code's own result line, and
# none the brief's own echo put there). One rule with deliver's (login_answered).
login_refused() {
  found
  login_answered "$(screen "$pane")" "$(echo_of "$txt")" "$tp" 0
}
# Started only once a turn shows: a brief taken but never answered is not delivered.
if ! wait_for "$pane" "$(capped "${FLEET_READY_WAIT:-60}")" taken; then
  brief=NOT-DELIVERED
elif ! wait_for "$pane" "$(capped "${FLEET_TURN_WAIT:-60}")" turned; then
  brief=NOT-DELIVERED
else
  found || :
  await_answer "$pane" "$tp" 0 || :
  if login_refused; then brief=login-expired
  elif refused; then brief=blocked-by-limit
  else brief=started; fi
fi
if found && grep -q '"subtype":"bridge_status"' "$tp"; then
  flog INFO "remote control on" event=fleet.remote_control.on name="$name" pane="$pane" took_s="$(took)"
else
  flog WARN "remote control not in the transcript" event=fleet.remote_control.not_seen name="$name" pane="$pane" took_s="$(took)"
fi
case $brief in
  started) flog INFO "brief delivered: a turn started" event=fleet.launch.brief_delivered name="$name" pane="$pane" session_id="$sid" account="$account" took_s="$(took)" ;;
  blocked-by-limit) flog WARN "brief delivered, but the account is at its limit; the resume service takes it from here" event=fleet.launch.brief_limited name="$name" pane="$pane" session_id="$sid" account="$account" took_s="$(took)" ;;
  login-expired) flog ERROR "brief refused: the login on its config folder expired; the pane closes and the folder is skipped until it is signed in again" event=fleet.launch.login_expired name="$name" pane="$pane" session_id="$sid" account="$account" took_s="$(took)" ;;
  *) flog ERROR "brief not delivered" event=fleet.launch.brief_not_delivered name="$name" pane="$pane" session_id="$sid" account="$account" took_s="$(took)" screen="$(screen "$pane" | plain | grep -v '^[[:space:]]*$' | tail -6)" ;;
esac

# An expired login holds no slot: its own pane closes, NAME's row stays as it
# was for the next recover, and the caller picks another folder.
if [[ $brief == login-expired ]]; then
  mark_login_expired "$account"
  kill_pane_reaped "$pane" || flog WARN "the expired login's pane would not close" event=fleet.launch.pane_not_closed name="$name" pane="$pane"
  rm -f -- "$marker"
  echo "pane=none session=$sid account=$account avail=${avail}MiB brief=login-expired" # logcheck: ignore[stderr-for-errors] # the result line
  exit 1
fi

# The registry row for NAME, repointed at this pane and session; a new row when
# task-NAME.src exists. Other rows are kept as they are.
row_brief=$(awk -F'\t' -v n="$name" '$2 "" == n "" { print $3; exit }' "$REGISTRY" 2>/dev/null)
[[ -z $row_brief && -f $FLEET_STATE/task-$name.src ]] && row_brief=$FLEET_STATE/task-$name.src
exec 9>>"$FLEET_STATE/.registry.lock"
if ! flock -w 60 9; then
  flog ERROR "registry not updated: its lock was held for a minute" event=fleet.registry.not_updated name="$name" pane="$pane" session_id="$sid"
  row_brief=""
fi
if [[ -n $row_brief ]]; then
  [[ -e $REGISTRY ]] || : >"$REGISTRY"
  tmp=$(mktemp "$REGISTRY.XXXXXX")
  awk -F'\t' -v OFS='\t' -v n="$name" -v row="$pane	$name	$row_brief	$sid	$dir	$account" '
    $2 "" == n "" { if (!done) print row; done = 1; next } { print } END { if (!done) print row }' "$REGISTRY" 2>/dev/null >"$tmp"
  mv -- "$tmp" "$REGISTRY"
fi
# A successor launched by hand (FLEET_SUCCEEDS naming the orchestrator on
# record) takes the view at once, once its brief started (one at a limit
# or not delivered leaves AJ on the live one); a move sets FLEET_VIEW_FOLLOW=0
# and hands the view over itself once it has checked the old pane.
if [[ $brief == started && ${FLEET_VIEW_FOLLOW:-1} != 0 && ${FLEET_SUCCEEDS:-} =~ ^[0-9a-f-]{36}$ ]] &&
  [[ $FLEET_SUCCEEDS == "$(tr -d '[:space:]' <"$FLEET_STATE/orchestrator.session" 2>/dev/null)" ]]; then
  view_follow "$(orchestrator)" "$pane" "launch succeeds the orchestrator" >/dev/null
fi
told=1
echo "pane=$pane session=$sid account=$account avail=${avail}MiB brief=$brief"
screen "$pane" | plain | grep -v '^[[:space:]]*$' | tail -6
