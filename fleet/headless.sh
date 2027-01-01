#!/usr/bin/env bash
# headless.sh (`fleet headless`): run one fleet job as a one-shot `claude -p` on
# the API credit, never on the subscription and never interactive.
#   fleet headless NAME BRIEF [--budget USD] [--model MODEL] [--repo DIR] [--wait]
#   fleet headless --status
# NAME takes letters, digits, `.`, `_` and `-`, and is used once. BRIEF is a
# file (or - for stdin) whose text is the job's prompt. The job gets a fresh git
# worktree, <repo>/.claude/worktrees/headless-NAME on branch headless-NAME from
# the repo's default branch (--repo: default the git repo holding the current
# folder). claude runs there on the config folder FLEET_HEADLESS_CONFIG
# (~/.claude-api, whose apiKeyHelper prints the ant profile's token), with
# --max-budget-usd (default 10, at most FLEET_HEADLESS_MAX_USD, 50) and
# stream-json output, in the memory- and task-capped scope workers get (lib.sh),
# under a wall-clock limit (FLEET_HEADLESS_TIMEOUT seconds, 6 h). It refuses to
# start without an ant login for FLEET_HEADLESS_PROFILE (ldqis) and says the
# command that fixes it. It returns once the job has started, unless --wait.
# The prompt is headless-rules.md, then the brief: foreground only, every tool
# call under 9 minutes, the heavy lock per command, and a final message that
# starts with `FINAL REPORT:`. A run whose last message lacks it (or says it is
# waiting) is resumed (`claude -p --resume`) up to FLEET_HEADLESS_RESUMES times
# (4) within the budget, and then the job reads stalled. A run that ends on the
# API spend limit's 400 ends the job at once as credit-exhausted, with the reset
# the error names (else the 1st of next month, 00:00 UTC), and until then no
# job starts unless FLEET_HEADLESS_IGNORE_CREDIT=1. After every run, what
# claude left behind in the job's scope or its session is stopped.
# Each job keeps job.json, brief.md, stream.jsonl and stderr.log in
# $FLEET_STATE/headless/NAME/; when it ends, one line with its name, model,
# total_cost_usd, duration and exit goes to the fleet log and to
# $FLEET_STATE/headless/ledger.jsonl, which --status reads with the running jobs.
set -u
FLEET_TARGET=fleet::headless
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
HDIR=$FLEET_STATE/headless
LEDGER=$HDIR/ledger.jsonl
MAX_USD=${FLEET_HEADLESS_MAX_USD:-50}
USD_RE='^(0|[1-9][0-9]{0,5})(\.[0-9]{1,2})?$' # dollars: no sign, exponent or leading zero
NAME_RE='^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
# Dollars as the status shows them: four places, or ? when the run left none.
USD_JQ='def usd: if type == "number" then (. * 10000 | round / 10000 | tostring) else "?" end;'
usage_text() { sed -n 's/^#   \(fleet headless .*\)/usage: \1/p' "$0"; }
usage() { usage_text >&2; exit 2; }

# The job's preamble (headless-rules.md) and its end: a job is done only when
# its last message starts with MARK (a run whose turn ended on a background
# wait, or on a call Claude Code moved to the background at its tool timeout,
# would otherwise end the job half done).
RULES=$here/headless-rules.md
MARK='FINAL REPORT:'
# A first-person line that says the job goes on later, in a report's last
# lines: such a report is resumed once ("Merge it once review is done" is not
# one).
Q="(?:'|’)"
WAIT_RE="\\b(I${Q}ll|I will|I${Q}m going to|I am going to|I${Q}d|let me|I need to|I have to) (now |then |just )?(continue|resume|check back|report back|come back|wait|pick (it|this|that) (back )?up|follow up|finish (it|this|the rest) (once|when|after))|\\b(I${Q}m|I am) (now |still )?(waiting|polling)"
# The resumes need a session's cost to carry across runs, which claude -p does
# from 2.1.277 (code.claude.com/docs/en/agent-sdk/cost-tracking); before it,
# each resume would start the budget over.
RESUME_MIN_VERSION=2.1.277
CONTINUE="Your last turn ended before the job was done: its message did not start with \`$MARK\`, or it said it was waiting. Nothing wakes a headless run, so continue the job to the end now, in the foreground only: no background jobs, watchers or monitors, each command under 8 minutes, the heavy lock per command (\`flock -o -E 75 -w 420 /tmp/fleet-heavy.lock timeout 480 <one command>\`, issued again on exit 75). A command from before may have been stopped or lost: check its result and run it again in the foreground if needed. When the whole job is done, your final message starts with \`$MARK\`."

# How a final message ends the job: 0 done, 1 no report, 2 a report whose last
# lines say it waits. The marker may be bold, a heading or in any case.
job_done() { # TEXT
  local text=$1 head
  text=${text#"${text%%[![:space:]]*}"}
  head=${text:0:40}
  while [[ $head == [#*_\ ]* ]]; do head=${head:1}; done
  [[ ${head^^} == "$MARK"* || ${head^^} == "${MARK%:}"'**:'* ]] || return 1
  tail -n 6 <<<"$text" | grep -Piq -- "$WAIT_RE" && return 2
  return 0
}

# The job's wall-clock limit in seconds (FLEET_HEADLESS_TIMEOUT, default 6 h).
job_limit() {
  local s=${FLEET_HEADLESS_TIMEOUT:-21600}
  [[ $s =~ ^[0-9]{1,7}$ ]] && echo "$((10#$s))" || echo 21600
}

# The job's line in the wall's day log (#784), from $dir/job.json: its start,
# its known spend after a run that did not end it, and its end. The API config
# folders run no hooks, so these lines are how the clock sees an API job.
job_day() { # start|spend|end [USD]
  local f t=$EPOCHSECONDS
  f=$(jq -c --arg e "$1" --argjson usd "${2:-null}" --argjson limit "$(job_limit)" '
      {e: $e, name, sid: (.session_id // "")}
      + if $e == "start" then {repo: (.repo // "" | split("/") | last), branch, model, budget: .budget_usd, limit: $limit}
        elif $e == "spend" then {usd: $usd}
        else {start: .started_epoch, result, exit, usd: .total_cost_usd, partial: (.cost_partial // false)} end' "$dir/job.json" 2>/dev/null) || return 0
  [[ $1 == start ]] && t=$(jq -r '.started_epoch // empty' "$dir/job.json" 2>/dev/null)
  [[ $t =~ ^[0-9]+$ ]] || return 0
  day_line "$t" headless "${f:1:${#f}-2}"
}

# Whether claude's version keeps a session's cost across resumes.
resumable_claude() {
  local v
  # shellcheck disable=SC2086 # FLEET_CLAUDE (tests) may be a command with words
  v=$(timeout 30 ${FLEET_CLAUDE:-claude} --version </dev/null 2>/dev/null | grep -oE '^[0-9]+\.[0-9]+\.[0-9]+' | head -n 1)
  [[ -n $v ]] && [[ $(printf '%s\n' "$RESUME_MIN_VERSION" "$v" | sort -V | head -n 1) == "$RESUME_MIN_VERSION" ]]
}

# Stop every process the job left (a sleep a job wrapped the heavy lock around
# can outlive it and hold the lock). Three nets, each
# the job's alone, and only processes started since this runner (no reused
# pid): the other processes of its own scope, when this runner runs in the
# unit headless.sh made for this job (never a cgroup it shares with its
# caller); every process carrying this job's KLEPSYDRA_AGENT with
# KLEPSYDRA_HEADLESS=1, which claude hands everything it starts (Claude Code
# puts each Bash command in a session of its own); and claude's session SID.
# TERM, then KILL what is left after FLEET_HEADLESS_REAP_S. Sets REAPED to the
# count it found.
REAPED=0
reap() { # SID UNIT (job.json's, or empty)
  local sid=$1 unit=$2 cg="" p f round sig alive mine env
  local -A seen=()
  local -a left st
  if [[ -n $unit ]] && cg=$(proc_cgroup "$$") && [[ ${cg##*/} == "$unit.scope" ]]; then
    cg=${FLEET_CGROUP_ROOT:-/sys/fs/cgroup}$cg
  else
    cg=""
  fi
  local reap_s=${FLEET_HEADLESS_REAP_S:-5}
  [[ $reap_s =~ ^[0-9]{1,3}$ ]] || reap_s=5
  for round in 1 2 3; do
    left=()
    if [[ -n $cg && -r $cg/cgroup.procs ]]; then
      while read -r p; do [[ $p =~ ^[0-9]+$ && $p != "$$" && $p != "$BASHPID" ]] && left+=("$p"); done <"$cg/cgroup.procs"
    fi
    for f in /proc/[0-9]*/stat; do
      p=${f#/proc/} p=${p%/stat}
      [[ $p == "$$" ]] && continue
      { read -r mine <"$f"; } 2>/dev/null || continue
      # After the name: state ppid pgrp session ... starttime (the 20th).
      read -r -a st <<<"${mine##*) }"
      (( ${st[19]:-0} >= RUNNER_START )) || continue
      if [[ $sid =~ ^[1-9][0-9]*$ && ${st[3]} == "$sid" ]]; then left+=("$p"); continue; fi
      env=$(proc_env "$p" /proc) || continue
      [[ $'\n'$env$'\n' == *$'\nKLEPSYDRA_HEADLESS=1\n'* && $'\n'$env$'\n' == *$'\nKLEPSYDRA_AGENT='"$JOB_NAME"$'\n'* ]] && left+=("$p")
    done
    (( ${#left[@]} )) || break
    for p in "${left[@]}"; do seen[$p]=1; done
    sig=TERM; (( round == 3 )) && sig=KILL
    kill -s "$sig" -- "${left[@]}" 2>/dev/null
    (( round < 3 )) && for _ in $(seq "$(( reap_s * 5 ))"); do
      alive=0
      for p in "${left[@]}"; do kill -0 "$p" 2>/dev/null && { alive=1; break; }; done
      (( alive )) || break
      sleep 0.2
    done
  done
  REAPED=${#seen[@]}
}

# now_cs: sets NOW_CS to a clock in centiseconds: /proc/uptime (uptime_cs,
# which a WSL clock step does not move), else EPOCHREALTIME, else whole SECONDS.
# The clock is chosen on the first call and kept (NOW_CS_SRC), so one job never
# mixes two; a later failed uptime read moves on from the last one by whole
# SECONDS. EPOCHREALTIME is
# read by its digits, whatever decimal mark the locale prints.
now_cs() {
  if [[ -z ${NOW_CS_SRC:-} ]]; then
    if uptime_cs; then NOW_CS_SRC=uptime NOW_CS=$UPTIME_CS NOW_CS_SEC=$SECONDS; return; fi
    if [[ ${EPOCHREALTIME:-} =~ ^[0-9]+[^0-9][0-9]{6}$ ]]; then NOW_CS_SRC=real; else NOW_CS_SRC=seconds; fi
  fi
  case $NOW_CS_SRC in
    uptime)
      if uptime_cs; then NOW_CS=$UPTIME_CS; else NOW_CS=$(( NOW_CS + (SECONDS - NOW_CS_SEC) * 100 )); fi
      NOW_CS_SEC=$SECONDS ;;
    real) local us=${EPOCHREALTIME//[!0-9]/}; NOW_CS=$(( 10#$us / 10000 )) ;;
    *) NOW_CS=$(( SECONDS * 100 )) ;;
  esac
  return 0
}

# The job's runner, inside its scope: claude, resumed until it ends with its
# report (at most FLEET_HEADLESS_RESUMES times, within the budget and the job's
# wall-clock limit), then the reaper and the record.
run_job() { # NAME
  local name=$1
  dir=$HDIR/$1 JOB_NAME=$1
  local job model budget wt unit mine jsid
  job=$(cat "$dir/job.json") || exit 1
  model=$(jq -r .model <<<"$job") budget=$(jq -r .budget_usd <<<"$job") wt=$(jq -r .worktree <<<"$job") unit=$(jq -r '.unit // ""' <<<"$job")
  # The session id the job was given at its start, so the wall knows the job's
  # session (and its live spend) from the first request.
  jsid=$(jq -r '.session_id // ""' <<<"$job")
  [[ $jsid =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || jsid=""
  # The pid file is the start's one owner (noclobber): a starter that gave up
  # waiting claims it first, and then this runner leaves the job alone.
  ( set -C; printf '%s\n' "$$" >"$dir/pid" ) 2>/dev/null || { err "the job $name was given up before its runner started"; exit 1; }
  read -r mine <"/proc/$$/stat"; read -r -a mine <<<"${mine##*) }"; RUNNER_START=${mine[19]}
  # The child's environment: no credential that outranks the helper, nothing a
  # calling claude session hands its children (CLAUDE_CODE_*: its session id,
  # messaging socket, entrypoint), and the telemetry settings of the default
  # config folder, so the job reaches the ledger like any session.
  local tp
  tp=$(jq -r '.traceparent // ""' <<<"$job")
  [[ $tp =~ ^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$ ]] || tp=$TRACEPARENT
  # A proxy comes from the credit folder's own settings.json, as for an interactive session.
  local -a envargs
  read -ra envargs <<<"$NO_KEY_ENV"
  envargs+=(-u FLEET_RUN_ID -u CLAUDECODE -u KERYX_ENABLED -u KLEPSYDRA_WORKER -u BASH_DEFAULT_TIMEOUT_MS -u BASH_MAX_TIMEOUT_MS -u FLEET_HEADLESS_IGNORE_CREDIT)
  local v
  credential_unsets envargs
  while IFS= read -r v; do [[ -n $v ]] && envargs+=("$v"); done < <(jq -r '(.env // {}) | to_entries[]
      | select(.key == "CLAUDE_CODE_ENABLE_TELEMETRY" or (.key | startswith("OTEL_"))) | "\(.key)=\(.value)"' \
      "$FLEET_DEFAULT_CONFIG/settings.json" 2>/dev/null)
  # No background work (code.claude.com/docs/en/env-vars, tools-reference): a
  # command at its tool timeout stops instead of moving to the background,
  # where the run would end without it, and no background session; Monitor,
  # which still runs in the background, and wakeups are not offered. The tool
  # timeout is 16 minutes, so a 7-minute wait on the heavy lock and an 8-minute
  # run fit in one call (headless-rules.md); Claude Code's own default is 2.
  envargs+=("TRACEPARENT=$tp")
  envargs+=("CLAUDE_CONFIG_DIR=$FLEET_HEADLESS_CONFIG" "BASH_ENV=$FLEET_OOM_TOOL" "KLEPSYDRA_AGENT=$name"
    KLEPSYDRA_HEADLESS=1 CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=2 CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1
    CLAUDE_CODE_DISABLE_AGENT_VIEW=1 BASH_DEFAULT_TIMEOUT_MS=960000 BASH_MAX_TIMEOUT_MS=960000)
  local timeout_s
  timeout_s=$(job_limit)
  local t0_cs deadline_cs left_cs
  now_cs; t0_cs=$NOW_CS deadline_cs=$((t0_cs + timeout_s * 100))
  local max_resumes=${FLEET_HEADLESS_RESUMES:-4}
  [[ $max_resumes =~ ^[0-9]{1,3}$ ]] && max_resumes=$((10#$max_resumes)) || max_resumes=4
  local rc=0 resumes=0 waits=0 spent=null sid="" outcome="" res="" last_res="" partial=false lines left rem input text said why=""
  local reset="" reset_known=""
  local -a args
  stopping=0 cpid=""
  # A stop (systemctl stop, Ctrl-C under --wait) ends claude, then the record
  # and the reaper still run.
  trap 'stopping=1; [[ -n $cpid ]] && kill -TERM -- "$cpid" 2>/dev/null' TERM INT HUP
  : >"$dir/stream.jsonl"; : >"$dir/stderr.log"
  while :; do
    (( stopping )) && { outcome=stopped; break; }
    if stop_refuses "headless job $name does not go on"; then rc=1 outcome=stopped; break; fi
    now_cs; left_cs=$((deadline_cs - NOW_CS))
    (( left_cs > 0 )) || { rc=124; outcome="timeout"; break; }
    printf -v left '%d.%02d' "$((left_cs / 100))" "$((left_cs % 100))"
    args=(-p --model "$model" --max-budget-usd "$budget")
    [[ -n $jsid ]] && args+=(--session-id "$jsid")
    input=$dir/brief.md
    if [[ -n $sid ]]; then
      args=(-p --resume "$sid" --model "$model" --max-budget-usd "$rem")
      input=$dir/continue.md
    fi
    lines=$(wc -l <"$dir/stream.jsonl")
    # The OOM floor shell ranks claude last, as launch.sh does for workers.
    # claude starts a session of its own (this subshell leads no process
    # group, so setsid does not fork): one of the reaper's handles.
    (
      cd -- "$wt" || exit 1
      # shellcheck disable=SC2016 # $@ is the inner shell's
      # shellcheck disable=SC2086 # FLEET_CLAUDE (tests) may be a command with words
      exec setsid timeout -k 60 "$left" bash -c '{ echo 0 >/proc/self/oom_score_adj; } 2>/dev/null; exec "$@"' fleet-oom \
        env "${envargs[@]}" ${FLEET_CLAUDE:-claude} "${args[@]}" \
        --permission-mode bypassPermissions --permission-prompts none --disallowedTools Monitor,ScheduleWakeup,CronCreate \
        --output-format stream-json --verbose <"$input" >>"$dir/stream.jsonl" 2>>"$dir/stderr.log"
    ) &
    cpid=$!
    while :; do
      wait "$cpid"; rc=$?
      kill -0 "$cpid" 2>/dev/null || break # a trapped signal ended the wait, not claude
    done
    # What claude left goes with it, before any resume.
    reap "$cpid" "$unit"
    REAPED_ALL=$(( ${REAPED_ALL:-0} + REAPED ))
    cpid=""
    # This run's last result message: its kind of end, cost (the session's
    # whole spend: a resumed run counts the earlier runs too), session and text.
    res=$(tail -n "+$((lines + 1))" "$dir/stream.jsonl" | jq -cR 'fromjson? | select(type == "object" and .type == "result")
        | {total_cost_usd, duration_ms, num_turns, subtype, is_error, api_error_status, session_id, result}' 2>/dev/null | tail -n 1)
    # The session's spend only grows: a crash's result may carry it as 0. A
    # resumed run whose result gives no cost, or less than the runs before it
    # spent, spent something unknown on top: the cost is a floor (#784).
    if [[ -n $res ]]; then
      (( resumes )) && jq -e --argjson prev "$spent" '(.total_cost_usd | type) != "number" or ($prev | type) == "number" and .total_cost_usd < $prev' <<<"$res" >/dev/null && partial=true
      spent=$(jq -c --argjson prev "$spent" '[.total_cost_usd, $prev] | map(select(type == "number")) | max' <<<"$res")
    fi
    if [[ -z $res ]]; then
      # A resumed run that left no result spent something unknown on top.
      (( resumes )) && partial=true
      res=$last_res
      if (( stopping )); then outcome=stopped; elif (( rc == 124 )); then outcome="timeout"; else outcome="no result"; fi
      break
    fi
    last_res=$res
    # A spent credit ends the job at once, with when it comes back.
    if credit_spent "$res"; then
      outcome="credit-exhausted"
      read -r reset reset_known < <(credit_reset "$(jq -r '.result // "" | tostring' <<<"$res")" "${FLEET_NOW:-$(date +%s)}")
      reset=$(date -u -d "@$reset" +%FT%TZ)
      break
    fi
    (( stopping )) && { outcome=stopped; break; }
    outcome=$(jq -r '.subtype // "no result"' <<<"$res")
    [[ $outcome == success ]] || break
    text=$(jq -r '.result // "" | tostring' <<<"$res")
    job_done "$text"
    case $? in
      0) break ;;
      2) (( waits )) && break; waits=1; why="its report said it was waiting" ;;
      *) why="its turn ended without $MARK" ;;
    esac
    # No report yet: resume the same session, while resumes are left, the
    # budget leaves at least a cent of a known spend, and claude keeps that
    # spend across resumes.
    outcome=stalled
    sid=$(jq -r '.session_id // "" | tostring' <<<"$res")
    if (( resumes >= max_resumes )); then break
    elif ! [[ $sid =~ ^[A-Za-z0-9-]+$ ]]; then flog WARN "headless job not resumed: no session id" event=fleet.headless.not_resumed name="$name"; break
    elif [[ $spent == null ]]; then flog WARN "headless job not resumed: its cost is unknown" event=fleet.headless.not_resumed name="$name"; break
    elif (( ! resumes )) && ! resumable_claude; then
      flog WARN "headless job not resumed: claude is older than $RESUME_MIN_VERSION, so a resume would start the budget over" event=fleet.headless.not_resumed name="$name"; break
    fi
    rem=$(awk -v b="$budget" -v s="$spent" 'BEGIN { r = int((b - s) * 100) / 100; if (r < 0) r = 0; printf "%.2f", r }')
    awk -v r="$rem" 'BEGIN { exit !(r < 0.01) }' && break
    resumes=$((resumes + 1))
    jq -c --argjson n "$resumes" '. + {resumes: $n}' "$dir/job.json" >"$dir/job.json.tmp" && mv -f -- "$dir/job.json.tmp" "$dir/job.json"
    job_day spend "$spent"
    said=$text
    if (( ${#text} > 200 )); then
      # Less the word the cut goes through: the end of a token has no form to mask it by.
      said=${text: -200}
      if [[ $said == *[[:space:]]* ]]; then said=${said#*[[:space:]]}; else said=""; fi
    fi
    flog WARN "headless job resumed: $why" event=fleet.headless.resumed name="$name" resume="$resumes/$max_resumes" \
      cost_usd="$spent" budget_left_usd="$rem" said="${said//$'\n'/ }"
  done
  trap - TERM INT HUP
  now_cs
  local secs=$(( (NOW_CS - t0_cs) / 100 )) last rec
  (( secs < 0 )) && secs=0
  last=${res:-'{}'}
  rec=$(jq -c --argjson res "$last" --argjson exit "$rc" --argjson secs "$secs" --arg ended "$(date -u +%FT%TZ)" \
    --arg outcome "$outcome" --argjson spent "$spent" --argjson resumes "$resumes" --argjson reaped "${REAPED_ALL:-0}" \
    --argjson partial "$partial" --arg reset "$reset" --arg known "$reset_known" '
    . + {state: "finished", exit: $exit, secs: $secs, ended_at: $ended,
         total_cost_usd: $spent, duration_ms: ($res.duration_ms // null),
         num_turns: ($res.num_turns // null), result: $outcome, resumes: $resumes, reaped: $reaped}
      + (if ($res.session_id // "") == "" then {} else {session_id: $res.session_id} end)
      + (if $partial then {cost_partial: true} else {} end)
      + (if $reset == "" then {} else {credit_reset: $reset, credit_reset_known: ($known == "known")} end)' "$dir/job.json")
  printf '%s\n' "$rec" >"$dir/job.json.tmp" && mv -f -- "$dir/job.json.tmp" "$dir/job.json"
  ( flock 9; printf '%s\n' "$(jq -c '{name, model, budget_usd, total_cost_usd, cost_partial, secs, exit, result, resumes, reaped, started_at, ended_at, worktree, credit_reset, credit_reset_known}
      | with_entries(select(if .key == "cost_partial" then .value elif (.key | startswith("credit_")) then .value != null else true end))' <<<"$rec")" >>"$LEDGER" ) 9>>"$HDIR/.lock"
  job_day end
  # The pid file stays: the claim is the runner's for good, so a starter that
  # gave up waiting can never claim it after the job ran.
  local level=INFO
  local -a creditlog=()
  [[ $outcome == stalled || $outcome == credit-exhausted ]] && level=WARN
  [[ -n $reset ]] && creditlog=(credit_reset="$reset" credit_reset_known="$reset_known")
  flog "$level" "headless job ended" event=fleet.headless.ended name="$name" model="$model" cost_usd="$(jq -r '.total_cost_usd // "unknown"' <<<"$rec")" \
    budget_usd="$budget" secs="$secs" exit="$rc" result="$outcome" resumes="$resumes" reaped="${REAPED_ALL:-0}" "${creditlog[@]}"
  # A stalled job, or one the credit ended, did not finish, whatever its last run's exit.
  [[ $outcome == stalled || $outcome == credit-exhausted ]] && (( rc == 0 )) && rc=1
  return "$rc"
}

# A job's runner is alive when its pid file names a live headless runner.
job_alive() { # DIR
  local p
  p=$(cat "$1/pid" 2>/dev/null) && [[ $p =~ ^[0-9]+$ ]] && kill -0 "$p" 2>/dev/null &&
    tr '\0' ' ' 2>/dev/null <"/proc/$p/cmdline" | grep -qF "headless.sh --run ${1##*/} "
}

status() {
  local d any=0 now credit at known job ended
  now=$(date +%s)
  credit=$(credit_out "${FLEET_NOW:-$now}")
  case $? in
    0) read -r at known job ended <<<"$credit"
       printf 'Credit: spent until %s; job %s hit the spend limit at %s\n' "$(credit_label "$at" "$known")" "$job" "$ended" ;;
    2) read -r _ _ job ended <<<"$credit"
       printf 'Credit: job %s ended credit-exhausted, but its record has no reset or end time to read (ended %s), so it blocks nothing\n' "$job" "$ended" ;;
  esac
  printf 'Running:\n'
  for d in "$HDIR"/*/; do
    [[ -f $d/job.json ]] || continue
    d=${d%/}
    [[ $(jq -r .state "$d/job.json" 2>/dev/null) == running ]] || continue
    [[ $(cat "$d/pid" 2>/dev/null) == gave-up ]] && continue
    any=1
    if job_alive "$d" || { [[ ! -e $d/pid ]] && (( now - $(jq -r '.started_epoch // 0' "$d/job.json") < 60 )); }; then
      jq -r --argjson now "$now" '"  \(.name)  \(.model)  budget $\(.budget_usd)  running \((($now - .started_epoch) / 60) | floor) min\(if (.resumes // 0) > 0 then ", resumed \(.resumes)x" else "" end)  \(.worktree)"' "$d/job.json"
    else
      jq -r '"  \(.name)  \(.model)  budget $\(.budget_usd)  DIED without a record (see runner.log and stderr.log beside its job.json)"' "$d/job.json"
    fi
  done
  (( any )) || printf '  none\n'
  printf 'Finished (newest last):\n'
  if [[ -s $LEDGER ]]; then
    tail -n "${FLEET_HEADLESS_SHOW:-20}" "$LEDGER" | jq -r "$USD_JQ"'"  \(.ended_at[0:16])  \(.name)  \(.model)  $\(.total_cost_usd | usd)\(if .cost_partial then "+" else "" end) of $\(.budget_usd)  \(.secs)s  exit \(.exit)  \(.result)\(if (.resumes // 0) > 0 then " after \(.resumes) resume\(if .resumes == 1 then "" else "s" end)" else "" end)\(if .result == "stalled" then ": STALLED, no FINAL REPORT (see stream.jsonl)" elif .result == "credit-exhausted" then ": API credit spent until \(.credit_reset // "?")\(if .credit_reset_known == false then " (no reset in the error)" else "" end)" else "" end)\(if (.reaped // 0) > 0 then ", \(.reaped) leftover process\(if .reaped == 1 then "" else "es" end) stopped" else "" end)"'
    jq -rs "$USD_JQ"'"Total: $\(map(.total_cost_usd // 0) | add | usd) over \(length) job\(if length == 1 then "" else "s" end)"' "$LEDGER"
  else
    printf '  none\n'
  fi
}

case ${1:-} in
  --status)
    shift
    fleet_guard_positional "usage: fleet headless --status" 0 "$@"
    (( $# == 0 )) || { err "usage: fleet headless --status"; exit 2; }
    status; exit 0 ;;
  --run)
    # Only a job this command just set up: a valid name, still running. Its pid
    # file (claimed in run_job) admits one runner, never after a starter gave up.
    [[ ${2:-} =~ $NAME_RE && -f $HDIR/$2/job.json ]] &&
      [[ $(jq -r .state "$HDIR/$2/job.json" 2>/dev/null) == running ]] || { err "--run takes a job fleet headless has just set up"; exit 2; }
    run_job "$2"; exit ;;
  -h | --help) usage_text; exit 0 ;;
  '') usage ;;
  -*) fleet_unknown_opt "$1" "usage: fleet headless NAME BRIEF [OPTIONS] | fleet headless --status" ;;
esac

name=$1 brief=${2:-}
fleet_guard_positional "usage: fleet headless NAME BRIEF [OPTIONS]" 0 "$name"
! stop_refuses "headless job $name refused" || exit 2
[[ -n $brief ]] && fleet_guard_positional "usage: fleet headless NAME BRIEF [OPTIONS]" 1 "$brief"
shift 2 2>/dev/null || usage
budget=10 model=claude-opus-5-5 repo="" wait=0
while (( $# )); do
  case $1 in
    --budget) budget=${2:-}; shift 2 || usage ;;
    --model) model=${2:-}; shift 2 || usage ;;
    --repo) repo=${2:-}; shift 2 || usage ;;
    --wait) wait=1; shift ;;
    -h | --help) usage_text; exit 0 ;;
    *) err "unknown option: $1"; usage ;;
  esac
done
[[ $name =~ $NAME_RE ]] || { err "NAME takes letters, digits, . _ and - (at most 64)"; exit 2; }
# The orchestrator's names are his: the hooks take a session named heph
# for him, and a face's name starts him through launch.sh.
orch_name "$name" && { err "NAME $name is the orchestrator's; give the job another"; exit 2; }
# Every job runs under a hard cap (default 10): a positive amount in dollars, at
# most MAX_USD, so a typo cannot lift it. A MAX_USD that is no amount refuses
# every job rather than comparing as text.
[[ $MAX_USD =~ $USD_RE ]] || { err "FLEET_HEADLESS_MAX_USD is not an amount in dollars: $MAX_USD"; exit 2; }
if ! [[ $budget =~ $USD_RE ]] || awk -v b="$budget" -v m="$MAX_USD" 'BEGIN { exit !(b <= 0 || b > m) }'; then
  err "--budget takes dollars above 0 and at most $MAX_USD (FLEET_HEADLESS_MAX_USD), such as 10 or 2.50"
  exit 2
fi
[[ $model =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { err "--model takes a model name, such as claude-opus-5-5"; exit 2; }
repo=${repo:-.}
repo=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) || { err "--repo is not a git repository"; exit 2; }
# A worktree's own checkout makes a worktree of its main repository.
common=$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) && [[ $common == */.git ]] && repo=${common%/.git}
# Text and nothing else, as a message is.
if [[ $brief == - ]]; then plain_text "name=$name"
else
  [[ -r $brief && -f $brief ]] || { err "no brief at $brief"; exit 2; }
  plain_text "name=$name" <"$brief"
fi || { err "the brief could not be cleaned, so nothing starts"; exit 2; }
text=$(printf '%s' "$PLAIN")
[[ $text == *[![:space:]]* ]] || { err "the brief is empty"; exit 2; }
[[ -r $RULES && -s $RULES ]] || { err "the headless rules are missing: $(tilde "$RULES")"; exit 2; }

# A spent credit refuses the job until the limit lifts: every job would
# end on its first request.
# FLEET_HEADLESS_IGNORE_CREDIT=1 starts it anyway, and the log says so.
credit=$(credit_out "${FLEET_NOW:-$(date +%s)}")
case $? in
  0) read -r at known job ended <<<"$credit"
     if [[ ${FLEET_HEADLESS_IGNORE_CREDIT:-0} == 1 ]]; then
       flog WARN "headless job started over a spent credit: FLEET_HEADLESS_IGNORE_CREDIT=1" event=fleet.headless.credit_ignored name="$name" credit_reset="$(date -u -d "@$at" +%FT%TZ)" credit_reset_known="$known" job="$job"
     else
       err "the API credit is spent until $(credit_label "$at" "$known"): job $job hit the spend limit at $ended. Jobs start again after that; once the limit is raised in the Console, FLEET_HEADLESS_IGNORE_CREDIT=1 starts one now"
       flog WARN "headless job refused: the API credit is spent" event=fleet.headless.refused name="$name" credit_reset="$(date -u -d "@$at" +%FT%TZ)" credit_reset_known="$known" job="$job"
       exit 2
     fi ;;
  2) read -r _ _ job ended <<<"$credit"
     flog WARN "headless: a credit-exhausted record has no reset or end time to read, so it blocks nothing" event=fleet.headless.credit_record_unread name="$name" job="$job" ended="$ended" ;;
esac
# The credit's login and helper, before anything is made.
if ! command -v "${FLEET_ANT:-ant}" >/dev/null; then
  err "the ant CLI is not installed (github.com/anthropics/anthropic-cli); headless jobs need it"
  exit 2
fi
login=0; headless_login || login=$?
if (( login == 124 )); then
  err "ant did not answer within ${FLEET_ANT_TIMEOUT:-15} s for profile $FLEET_HEADLESS_PROFILE; check the network, then start the job again"
  flog WARN "headless job refused: ant timed out" event=fleet.headless.refused name="$name" profile="$FLEET_HEADLESS_PROFILE"
  exit 2
elif (( login )); then
  err "no ant login for profile $FLEET_HEADLESS_PROFILE; run: ant --profile $FLEET_HEADLESS_PROFILE auth login"
  flog WARN "headless job refused: no ant login" event=fleet.headless.refused name="$name" profile="$FLEET_HEADLESS_PROFILE"
  exit 2
fi
if ! jq -e '.apiKeyHelper // "" | length > 0' "$FLEET_HEADLESS_CONFIG/settings.json" >/dev/null 2>&1; then
  err "$(tilde "$FLEET_HEADLESS_CONFIG")/settings.json has no apiKeyHelper; see docs/headless.md"
  exit 2
fi

# The name is claimed by making its folder, so two starts cannot share it.
mkdir -p -- "$HDIR"
dir=$HDIR/$name
mkdir -- "$dir" 2>/dev/null || { err "a job named $name exists ($(tilde "$dir")); pick another name"; exit 2; }
release() { rm -rf -- "${dir:?}"; }
# What a turn that ended early is told, and the prompt: the headless rules, then the brief. Both are
# written here, not by the runner, whose failure would come after "started".
printf '%s\n' "$CONTINUE" >"$dir/continue.md" || { release; err "$(tilde "$dir") takes no more text, so nothing starts"; exit 1; }
{ cat -- "$RULES" && printf '\n%s\n' "$text"; } >"$dir/brief.md" || { release; err "the brief could not be written whole in $(tilde "$dir"), so nothing starts"; exit 1; }
plain_said "name=$name"
wt=$repo/.claude/worktrees/headless-$name
branch=headless-$name
fetched=1
if git -C "$repo" remote get-url origin >/dev/null 2>&1 && ! timeout 60 git -C "$repo" fetch -q origin 2>/dev/null; then
  fetched=0
  flog WARN "headless: fetch failed; the worktree starts from the last fetched default branch" event=fleet.headless.fetch_failed name="$name"
fi
# The default branch: origin's HEAD, set from the remote when unset, else
# origin/main or origin/master; with no origin at all, the local main. Never
# the main checkout's current branch.
base=$(git -C "$repo" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null) ||
  { (( fetched )) && git -C "$repo" remote get-url origin >/dev/null 2>&1 && timeout 30 git -C "$repo" remote set-head origin -a >/dev/null 2>&1 && base=$(git -C "$repo" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null); } ||
  { git -C "$repo" rev-parse -q --verify origin/main >/dev/null && base=origin/main; } ||
  { git -C "$repo" rev-parse -q --verify origin/master >/dev/null && base=origin/master; } ||
  { ! git -C "$repo" remote get-url origin >/dev/null 2>&1 && git -C "$repo" rev-parse -q --verify refs/heads/main >/dev/null && base=main; } ||
  { release; err "$(tilde "$repo") has no default branch to start the job from (origin's HEAD, origin/main or origin/master; with no origin, a local main)"; exit 1; }
if ! out=$(git -C "$repo" worktree add -q -b "$branch" "$wt" "$base" 2>&1); then
  release
  err "could not make the worktree $(tilde "$wt"): $out"
  exit 1
fi
# The job's scope, named here so its runner can tell it from a caller's cgroup.
unit=""
[[ ${FLEET_SCOPE:-1} != 0 ]] && unit="fleet-headless-$name-$(date +%s)"
# The job is a unit of work with its own trace; parent_trace and caller_session
# name what started it.
job_tp=$(fleet_new_traceparent)
job_sid=$(cat /proc/sys/kernel/random/uuid 2>/dev/null)
jq -nc --arg name "$name" --arg model "$model" --argjson budget "$budget" --arg repo "$repo" --arg wt "$wt" \
  --arg branch "$branch" --arg at "$(date -u +%FT%TZ)" --argjson epoch "$(date +%s)" --arg unit "$unit" \
  --arg tp "$job_tp" --arg parent "$FLEET_TRACE_ID" --arg caller "${CLAUDE_CODE_SESSION_ID:-}" --arg sid "$job_sid" \
  '{name: $name, model: $model, budget_usd: $budget, repo: $repo, worktree: $wt, branch: $branch,
    state: "running", started_at: $at, started_epoch: $epoch, traceparent: $tp, trace_id: $tp[3:35],
    parent_trace: $parent} + (if $caller == "" then {} else {caller_session: $caller} end)
    + (if $unit == "" then {} else {unit: $unit} end)
    + (if $sid == "" then {} else {session_id: $sid} end)' >"$dir/job.json"
job_day start

# The runner logs under the job's own trace, not its starter's.
runner=(env -u FLEET_RUN_ID "TRACEPARENT=$job_tp" bash "$here/headless.sh" --run "$name")
if [[ ${FLEET_SCOPE:-1} != 0 ]]; then
  tasks=""
  tmax=$(fleet_tasks_max) && tasks="-p TasksMax=$tmax"
  # shellcheck disable=SC2206,SC2207 # the options are words
  runner=(${FLEET_SYSTEMD_RUN:-systemd-run} --user --scope --collect --quiet --unit="$unit"
    $(fleet_slice_opts worker) -p "MemoryMax=${MEM_MAX:-5G}" -p "MemorySwapMax=${MEM_SWAP:-1G}" $tasks "${runner[@]}")
fi
flog INFO "headless job started" event=fleet.headless.started name="$name" model="$model" budget_usd="$budget" worktree="$wt"
# A runner that never wrote its record: the job reads failed, with the reason.
failed_start() { # RC [REASON]
  # A number in the pid file: the runner started and died before its record,
  # so what it spent is unknown; otherwise it never started.
  local what="runner did not start"
  [[ $(cat "$dir/pid" 2>/dev/null) =~ ^[0-9]+$ ]] && what="runner died before its record"
  jq -c --argjson rc "$1" --arg what "$what" '. + {state: "failed", exit: $rc, result: $what, total_cost_usd: null}' "$dir/job.json" >"$dir/job.json.tmp" &&
    mv -f -- "$dir/job.json.tmp" "$dir/job.json"
  ( flock 9; jq -c '{name, model, budget_usd, total_cost_usd, secs: 0, exit, result, started_at, ended_at: (now | todate), worktree}' "$dir/job.json" >>"$LEDGER" ) 9>>"$HDIR/.lock"
  job_day end
  flog ERROR "headless job did not start" event=fleet.headless.not_started name="$name" said="$(head -c 300 "$dir/runner.log" 2>/dev/null)"
  err "the job failed: $what (exit $1)${2:+: $2}; its log: $(tilde "$dir")/runner.log"
}
if (( wait )); then
  "${runner[@]}" </dev/null 2> >(tee -a "$dir/runner.log" >&2)
  rc=$?
  [[ $(jq -r .state "$dir/job.json") == finished ]] || { failed_start "$rc"; exit "$(( rc ? rc : 1 ))"; }
  jq -r "$USD_JQ"'"\(.name): exit \(.exit), $\(.total_cost_usd | usd) of $\(.budget_usd), \(.secs)s, \(.result)\(if .credit_reset then " until \(.credit_reset)" else "" end)"' "$dir/job.json"
  exit "$rc"
fi
setsid -f "${runner[@]}" </dev/null >>"$dir/runner.log" 2>&1
# The runner writes its pid once claude is about to start; a scope that could
# not be made never does.
for _ in $(seq "$(( ${FLEET_HEADLESS_START_WAIT:-15} * 5 ))"); do
  [[ -e $dir/pid || $(jq -r .state "$dir/job.json") != running ]] && break
  sleep 0.2
done
# Still no runner: claim the start so a late one cannot run after this says it
# failed. A runner that claimed it first has started after all (it never gives
# its claim back).
if ( set -C; echo gave-up >"$dir/pid" ) 2>/dev/null; then
  failed_start 1 "$(head -n 1 "$dir/runner.log" 2>/dev/null)"
  exit 1
fi
echo "started $name: $(tilde "$wt"), budget \$$budget, model $model; fleet headless --status shows it"
