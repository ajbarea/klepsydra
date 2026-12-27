#!/usr/bin/env bash
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
fleet=${KLEPSYDRA_FLEET_HOOK:-"$here/klepsydra-fleet.sh"}

fail() { printf 'klepsydra: %s\n' "$1" >&2; exit 0; }

engine=${1:-}
source_event=${2:-}
case "$engine:$source_event" in
  agy:SessionStart) target_event=SessionStart ;;
  agy:PreInvocation) target_event=UserPromptSubmit ;;
  agy:PreToolUse) target_event=PreToolUse ;;
  agy:PostToolUse) target_event=PostToolUse ;;
  agy:Stop) target_event=Stop ;;
  copilot:sessionStart) target_event=SessionStart ;;
  copilot:userPromptSubmitted) target_event=UserPromptSubmit ;;
  copilot:preToolUse) target_event=PreToolUse ;;
  copilot:postToolUse) target_event=PostToolUse ;;
  copilot:agentStop) target_event=Stop ;;
  copilot:sessionEnd) target_event=SessionEnd ;;
  *) fail "unknown engine event" ;;
esac

input=$(cat)
# The review cap: a free engine's call that opens a PR over the
# cap or without its engine label is denied (klepsydra-pr-gate.sh); the card
# still sees the call. Every other call goes on unchanged.
deny=""
if [[ $target_event == PreToolUse ]]; then
  if [[ -f $here/klepsydra-pr-gate.sh ]]; then
    # shellcheck source=hooks/klepsydra-pr-gate.sh
    . "$here/klepsydra-pr-gate.sh"
    deny=$(pr_gate_payload "$engine" "$input")
  elif [[ $input == *gh* && ( $input == *pr* || $input == *pulls* ) ]]; then
    deny="klepsydra-pr-gate.sh is missing beside this hook, so the review cap cannot check this call (klepsydra#618)"
    pr_decision() { printf '%s\n' "{\"decision\":\"deny\",\"reason\":\"$2\",\"permissionDecision\":\"deny\",\"permissionDecisionReason\":\"$2\"}"; }
  fi
fi

if ! command -v jq >/dev/null 2>&1; then
  [[ -z $deny ]] || pr_decision "$engine" "$deny"
  fail "jq is not installed"
fi
[[ -f "$fleet" ]] || { [[ -z $deny ]] || pr_decision "$engine" "$deny"; fail "fleet hook is missing"; }

last_msg=""
if [[ "$engine" == "agy" && ( "$target_event" == "Stop" || "$target_event" == "PostToolUse" ) ]]; then
  t_path=$(printf '%s' "$input" | jq -r '. as $root | ($root.lastAssistantMessage // $root.last_assistant_message // $root.response // "") | if type == "string" and . != "" then "" else (($root.transcriptPath // $root.transcript_path // "") | if type == "string" then . else "" end) end' 2>/dev/null || true)
  if [[ -n "$t_path" ]]; then
    target_t="$t_path"
    [[ -f "${t_path%/*}/transcript_full.jsonl" ]] && target_t="${t_path%/*}/transcript_full.jsonl"
    if [[ -f "$target_t" ]]; then
      # The transcript grows all session: its last MiB, newest line first, up to the
      # first reply or the turn boundary. The echo keeps a line still being written apart
      # from the one before.
      last_msg=$({ tail -c 1048576 -- "$target_t"; echo; } 2>/dev/null | tac | jq -nrR 'label $done | first(foreach (inputs | fromjson? | objects) as $x (null; if $x.type == "USER_INPUT" then break $done elif $x.type == "PLANNER_RESPONSE" and ($x.content | type == "string") and ($x.content != "") then $x.content else null end; select(. != null))) // empty' 2>/dev/null || true)
    fi
  fi
fi

# A job of `fleet delegate` runs in the snapshot folder beside its record: its card takes the record's name
# and the repo it was started for (fleet/delegate.sh; docs/engines.md).
record=/dev/null jobs=${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator}/delegate
if [[ $input == */delegate/*/work* ]]; then
  cwd=$(printf '%s' "$input" | jq -r '.cwd // .workingDirectory // .workspacePaths[0] | strings' 2>/dev/null)
  id=${cwd%/}; id=${id#"$jobs/"}; id=${id%/work}
  [[ $id =~ ^[0-9]{4}-[0-9]{6}-[0-9a-f]{4}$ && ${cwd%/} == "$jobs/$id/work" && -r $jobs/$id/meta.json ]] && record=$jobs/$id/meta.json
fi

# The reply goes in through a file descriptor: any user may read a command line.
printf '%s' "$input" | jq -c \
  --arg engine "$engine" \
  --arg event "$target_event" \
  --rawfile last_msg <(printf '%s' "$last_msg") \
  --arg record "$record" --rawfile job "$record" '
  def text: if type == "string" then . else "" end;
  # One with no name (from before names, or a task with no words) says its kind and engine, as `fleet delegate ls` does.
  def called: (.name | strings | select(. != "")) // ([
    {research: "Research", draft: "Draft", review: "Review", ci: "CI triage"}[.kind | text],
    {agy: "Antigravity", copilot: "Copilot"}[$engine]] | map(strings) | join(", "));
  (if $record == "/dev/null" then null else ($job | try fromjson catch {} | objects) // {} end) as $job
  | {
    session_id: ((.conversationId // .sessionId // .session_id) | text),
    hook_event_name: $event,
    cwd: (($job.dir | strings | select(startswith("/"))) // ((.cwd // .workingDirectory // (.workspacePaths[0])) | text)),
    transcript_path: ((.transcriptPath // .transcript_path) | text),
    prompt: ((.lastUserInput // .prompt) | text),
    last_assistant_message:
      (if $last_msg != "" then $last_msg else ((.lastAssistantMessage // .last_assistant_message // .response) | text) end),
    tool_name: (
      ((.toolName // .tool_name // .toolCall.name) | text) as $raw
      | if $engine == "agy" then
          if $raw == "run_command" then "Bash"
          elif $raw == "edit_file" then "Edit"
          elif $raw == "write_file" then "Write"
          elif $raw == "read_file" then "View"
          elif $raw == "invoke_subagent" then "Agent"
          elif $raw == "ask_question" then "AskUserQuestion"
          elif $raw == "manage_task" and ((.toolInput // .tool_input // .toolCall.args // {}).Action == "kill") then "TaskStop"
          else $raw end
        else $raw end
    ),
    tool_input: (
      ((.toolInput // .tool_input // .toolCall.args // {}) | if type == "object" then . else {} end) as $in
      | if $engine == "agy" then
          $in
          | if .CommandLine != null and .command == null then .command = .CommandLine else . end
          | if .Path != null and .file_path == null then .file_path = .Path else . end
          | if .Prompt != null and .prompt == null then .prompt = .Prompt else . end
          | if .TypeName != null and .subagent_type == null then .subagent_type = .TypeName else . end
          | if .TaskId != null and .task_id == null then .task_id = .TaskId else . end
        else $in end
    ),
    tool_response: (.toolResponse // .tool_response // null),
    agent_id: ((.agentId // .agent_id) | text),
    engine: $engine,
    source: ((.source // .reason) | text),
    session_title: (if $job then $job | called else (.sessionTitle // .session_title // .title) | text end),
    background_tasks: (
      if $engine == "agy" and .fullyIdle == true then []
      elif (.backgroundTasks // .background_tasks) != null then (.backgroundTasks // .background_tasks)
      else null end
    )
  }
  | if .background_tasks == null
    then del(.background_tasks)
    else .
    end
  # It reads a copy and reports back: the branch of that repo is never its own (klepsydra-fleet.sh).
  | if $job then .delegated = true else . end
  | if .hook_event_name == "UserPromptSubmit" and .prompt == ""
    then del(.prompt)
    else .
    end
  | if .hook_event_name == "SessionEnd" and .source == ""
    then del(.source)
    else .
    end
  | if .session_title == ""
    then del(.session_title)
    else .
    end
' | if [[ -z $deny ]]; then exec bash "$fleet"; else
  # The decision first, within the engine's hook timeout; the card's update
  # runs on in the background with no hold on the engine's pipe.
  pr_decision "$engine" "$deny"
  bash "$fleet" >/dev/null 2>&1 </dev/stdin &
fi
