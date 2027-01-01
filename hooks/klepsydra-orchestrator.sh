#!/usr/bin/env bash
# klepsydra-orchestrator.sh: Claude Code hooks for the fleet's orchestrator alone,
# the session orchestrator.session names. Any other session, nothing.
#   PreToolUse (matcher CronCreate): refused. A session's crons die with it, so a
#     rotation lost them; `fleet schedule add` keeps them in the fleet instead.
#   PreToolUse (Agent, and with --git a Bash call that runs git; Edit, Write and
#     NotebookEdit): his subagents review and look up, and write no code (#781).
#     fleet/orch_guard.py judges; one that breaks, hangs or is not there lets the
#     call through, with a line in the fleet log.
#   SubagentStart: that rule, told to each subagent of his before its first call.
#   PreCompact: a rotation, not a summary, follows a full context. The first
#     automatic compaction (idle compaction too) of his session is blocked, unless
#     the context is past FLEET_ORCH_COMPACT_LET tokens or cannot be read (a
#     window smaller than 1M, or a request already failed on the limit, would
#     fail without it); any later one, and a manual /compact, goes on. Either
#     way a rotation is marked due in
#     orchestrator.rotate ("SID<TAB>WHY<TAB>EPOCH"; the resume service adds a
#     fourth field, the senders' hold), which it acts on at his next idle moment.
#   SessionStart (startup, clear, compact): the handoff state
#     (handoff.json, fleet/handoff.py render) as context, each stale section
#     marked "unverified since HH:MM"; for a session launched as the orchestrator
#     too, which a move puts on record only after its start.
#   Stop: the session crons he still holds (the input's session_crons) go to
#     orchestrator.crons, which his move adds to fleet schedule once this session
#     has closed, so none dies with it.
# Installed by `fleet install --hooks`; registered in settings by `fleet install`.
set -u
FLEET_STATE=${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator}
LET=${FLEET_ORCH_COMPACT_LET:-850000}
TAIL=${FLEET_ORCH_TAIL:-4000000}
orch=""
{ read -r orch <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
orch=${orch//[$'\r\t ']/}
input=$(</dev/stdin) # no cat: this runs at every session's edits
# SessionStart: the handoff state for the orchestrator on record (after a
# /clear or a compaction), or a session launched as one (heph, as launch.sh
# starts a face's name too: the move's new face, not yet on record). Any other
# session, nothing: a headless job named athena is no orchestrator.
if [[ $input == *'"SessionStart"'* ]] && [[ $(jq -r '.hook_event_name // empty' <<<"$input" 2>/dev/null) == SessionStart ]]; then
  agent=${KLEPSYDRA_AGENT:-}
  # Exactly heph, as launch.sh and the fleet hook read it: Heph or HEPH starts a worker.
  case $agent in heph) launched=1 ;; *) launched=0 ;; esac
  sid=$(jq -r '.session_id // empty' <<<"$input" 2>/dev/null)
  (( launched )) || [[ -n $sid && $sid == "$orch" ]] || exit 0
  # A `claude -p` the orchestrator starts from Bash inherits his KLEPSYDRA_AGENT
  # but is no orchestrator: a second Claude Code process above this
  # hook's own means a nested session, which gets nothing.
  proc=${KLEPSYDRA_PROC:-/proc} pid=$PPID engines=0
  for ((i = 0; i < 32 && pid > 1; i++)); do
    raw="" comm="" argv=()
    { IFS= read -r raw <"$proc/$pid/stat"; } 2>/dev/null
    [[ $raw == *") "* ]] || break
    { IFS= read -r comm <"$proc/$pid/comm"; } 2>/dev/null
    { mapfile -d '' -t -n 2 argv <"$proc/$pid/cmdline"; } 2>/dev/null
    # The native binary, or node running the npm package's bin (argv[1] .../claude).
    a0=${argv[0]:-}
    if [[ $comm == claude || ${a0##*/} == claude || ${argv[1]:-} == */claude ]]; then
      engines=$((engines + 1))
      (( engines > 1 )) && exit 0
    fi
    read -r -a st <<<"${raw##*") "}"
    pid=${st[1]:-0}
  done
  py=${FLEET_HANDOFF_PY:-$FLEET_STATE/handoff.py}
  state=${FLEET_HANDOFF:-$FLEET_STATE/handoff.json}
  if ! text=$(timeout 8 python3 -I "$py" render "$state" 2>&1); then
    text="Fleet handoff state (klepsydra#582): none valid at $state (${text##*: }). \`fleet handoff --resume\` rebuilds it from the live fleet and records this session as the orchestrator; it is a new orchestrator session's first step."
  fi
  jq -cn --arg c "$text" '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $c}}'
  exit 0
fi
# Every other session's event (each worker's Stop) ends here, before any jq.
[[ $orch =~ ^[0-9a-f-]{36}$ && $input == *"$orch"* ]] || exit 0
# Fields joined by the unit separator: IFS whitespace (a tab) would fold an empty one away.
IFS=$'\x1f' read -r sid event tool trigger transcript agent < <(jq -r '[.session_id // "", .hook_event_name // "",
  .tool_name // "", .trigger // "", .transcript_path // "", .agent_id // ""] | map(tostring | gsub("[\u001f\n]"; " ")) | join("\u001f")' <<<"$input" 2>/dev/null)
[[ -n ${sid:-} && $sid == "$orch" ]] || exit 0

# The subagents' check: what orch_guard.py prints is the answer.
guard() {
  local py=${FLEET_ORCH_GUARD:-$FLEET_STATE/orch_guard.py} out rc=0 lib
  out=$(timeout "${FLEET_ORCH_GUARD_S:-8}" python3 -I "$py" <<<"$input" 2>/dev/null) || rc=$?
  if (( rc == 0 )); then [[ -z $out ]] || printf '%s\n' "$out"; return; fi
  lib=$(dirname -- "$(readlink -f -- "${FLEET_STATE}/handoff.py")")/lib.sh
  [[ -r $lib ]] || return
  # shellcheck source=/dev/null
  ( . "$lib" && FLEET_TARGET=fleet::orch-guard flog WARN "the check on the orchestrator's subagents did not run; the call goes on" \
    event=fleet.orch_guard.skipped tool="$tool" agent_id="$agent" session_id="$sid" code="$rc" ) >/dev/null 2>&1
}

# Write FILE whole (a temp file renamed) from stdin.
put() { # FILE
  mkdir -p -- "$FLEET_STATE" 2>/dev/null || return 0
  if ! { cat >"$1.$$" && mv -f -- "$1.$$" "$1"; }; then rm -f -- "$1.$$"; fi
}

case $event in
  PreToolUse)
    case $tool in
      CronCreate) ;;
      Agent) guard; exit 0 ;;
      Edit | Write | MultiEdit | NotebookEdit) [[ -z $agent ]] || guard; exit 0 ;;
      Bash) [[ -z $agent || $input != *@(commit|push|merge|rebase|cherry-pick|revert|pull| am )* ]] || guard; exit 0 ;; # most git calls only read
      *) exit 0 ;;
    esac
    jq -cn --arg r "The orchestrator keeps no session crons: they die with this session at the next rotation. Use \`fleet schedule add ID --cron \"M H DOM MON DOW\" --prompt TEXT\` (or --at \"YYYY-MM-DD HH:MM\" / --in 20m for a one-shot); \`fleet schedule list\` shows them." \
      '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
    ;;
  SubagentStart)
    [[ $(jq -r '.agent_type // empty' <<<"$input" 2>/dev/null) != *:* ]] || exit 0 # a plugin's agent writes where its skill says
    jq -cn --arg c "You are a subagent of the fleet's orchestrator: you review or look something up, and write no code (klepsydra#781). Write a report in your scratch folder, the briefing folder or any folder in no repo. In a repo, edits, commits and pushes are refused but in a review worktree of your own with no branch: git -C REPO worktree add --detach SCRATCH/rev-NAME origin/BRANCH. If the task is to change code, say so in your report instead of starting: a worker does it." \
      '{hookSpecificOutput: {hookEventName: "SubagentStart", additionalContext: $c}}'
    ;;
  PreCompact)
    tokens=0
    if [[ $transcript == /*.jsonl && -r $transcript ]]; then
      tokens=$(tail -c "$TAIL" -- "$transcript" 2>/dev/null |
        LC_ALL=C awk 'index($0, "\"type\":\"assistant\"") && index($0, "\"usage\"") && !index($0, "\"isSidechain\":true") { l = $0 } END { if (l != "") print l }' |
        jq -r '.message.usage | (.input_tokens // 0) + (.cache_read_input_tokens // 0) + (.cache_creation_input_tokens // 0) | floor' 2>/dev/null)
      [[ $tokens =~ ^[0-9]+$ ]] || tokens=0
    fi
    why="compaction (${trigger:-unknown}) at $tokens tokens"
    # Blocked once per session: a mark already standing for it (a compaction
    # before, or fleet rotate --now) means a rotation is under way, so it goes on,
    # and that mark stays as it is: its hold, the hour it has used and a give-up
    # belong to the rotation, which this compaction does not start over.
    marked=""
    { IFS=$'\t' read -r marked _ <"$FLEET_STATE/orchestrator.rotate"; } 2>/dev/null
    [[ $marked == "$sid" ]] || printf '%s\t%s\t%s\n' "$sid" "$why" "$(date +%s)" | put "$FLEET_STATE/orchestrator.rotate"
    if [[ $trigger == auto && $marked != "$sid" ]] && (( tokens > 0 && tokens < LET )); then
      jq -cn --arg r "The fleet rotates the orchestrator instead of compacting him: a fresh face takes over from ORCHESTRATOR.md at the next idle moment (fleet rotate status)." \
        '{decision: "block", reason: $r}'
    fi
    ;;
  Stop)
    # Each entry as the hooks reference gives it (id, schedule, recurring, prompt); an
    # entry with no schedule is no cron and is left out. Rewritten at every stop, so a
    # deleted cron leaves the list too. A stop without the list (the task registry
    # out of reach, an older Claude Code) says nothing, so the last record stands.
    crons=$(jq -c --arg s "$sid" --argjson at "$(date +%s)" 'select(.session_crons | type == "array") | {session: $s, at: $at,
      crons: [.session_crons[] | objects | {id: (.id // "" | tostring), schedule: (.schedule // .cron // "" | tostring),
        recurring: (.recurring != false), prompt: (.prompt // "" | tostring)} | select(.schedule != "" and .prompt != "")]}' <<<"$input" 2>/dev/null) || exit 0
    [[ -n $crons ]] && printf '%s\n' "$crons" | put "$FLEET_STATE/orchestrator.crons"
    ;;
esac
exit 0
