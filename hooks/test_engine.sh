#!/usr/bin/env bash
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf "$work"' EXIT

cat >"$work/fleet.sh" <<'EOF'
#!/usr/bin/env bash
jq -c .
EOF
chmod +x "$work/fleet.sh"

run() {
  printf '%s\n' "$2" |
    KLEPSYDRA_FLEET_HOOK="$work/fleet.sh" \
    bash "$here/klepsydra-engine.sh" "$1" "$3"
}

check() {
  [[ "$1" == "$2" ]] || {
    printf 'FAIL\nwant: %s\ngot:  %s\n' "$2" "$1"
    exit 1
  }
}

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","workspacePaths":["/repo"],"lastUserInput":"hello"}' PreInvocation)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"UserPromptSubmit","cwd":"/repo","transcript_path":"","prompt":"hello","last_assistant_message":"","tool_name":"","tool_input":{},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

# AGY tool mapping & input normalization
check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"run_command","args":{"CommandLine":"make test"}}}' PreToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PreToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"Bash","tool_input":{"CommandLine":"make test","command":"make test"},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"edit_file","args":{"Path":"/repo/file.txt"}}}' PostToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PostToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"Edit","tool_input":{"Path":"/repo/file.txt","file_path":"/repo/file.txt"},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"write_file","args":{"Path":"/repo/file.txt"}}}' PostToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PostToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"Write","tool_input":{"Path":"/repo/file.txt","file_path":"/repo/file.txt"},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"invoke_subagent","args":{"Prompt":"do task","TypeName":"general"}}}' PreToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PreToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"Agent","tool_input":{"Prompt":"do task","TypeName":"general","prompt":"do task","subagent_type":"general"},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"ask_question","args":{"questions":[{"question":"choice?"}]}}}' PreToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PreToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"AskUserQuestion","tool_input":{"questions":[{"question":"choice?"}]},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","toolCall":{"name":"manage_task","args":{"Action":"kill","TaskId":"task-1"}}}' PostToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PostToolUse","cwd":"","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"TaskStop","tool_input":{"Action":"kill","TaskId":"task-1","task_id":"task-1"},"tool_response":null,"agent_id":"","engine":"agy","source":""}'

# A `fleet delegate` job (#1185): the card has the name in the job's record and the repo it was started for,
# never its snapshot folder.
jobs="$work/state/delegate"
job() { # ENGINE EVENT CWD [EXTRA JSON]: [title, cwd] as the card's hook gets them
  FLEET_STATE="$work/state" run "$1" "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"workspacePaths\":[\"$3\"]${4:-}}" "$2" | jq -c '[.session_title, .cwd]'
}
mkdir -p "$jobs/1227-083807-361e/work" "$jobs/1227-083807-0001" "$jobs/1227-083807-0002" "$jobs/1227-083807-0003"
# shellcheck disable=SC2016 # a name that looks like code, as typed
printf '%s' '{"kind":"research","dir":"/repo/klepsydra","name":"Papers <b>on</b> $(id), \"Dec 27\""}' >"$jobs/1227-083807-361e/meta.json"
# shellcheck disable=SC2016 # a name that looks like code, as typed
check "$(job agy SessionStart "$jobs/1227-083807-361e/work")" '["Papers <b>on</b> $(id), \"Dec 27\"","/repo/klepsydra"]'
# shellcheck disable=SC2016 # a name that looks like code, as typed
check "$(job agy PreInvocation "$jobs/1227-083807-361e/work/" ',"title":"what the engine calls it"')" '["Papers <b>on</b> $(id), \"Dec 27\"","/repo/klepsydra"]'
printf '%s' '{"kind":"ci","dir":"/repo/x"}' >"$jobs/1227-083807-0001/meta.json"
check "$(job copilot sessionStart "$jobs/1227-083807-0001/work")" '["CI triage, Copilot","/repo/x"]' # an old job
printf '%s' '{"kind":' >"$jobs/1227-083807-0002/meta.json"
check "$(job agy SessionStart "$jobs/1227-083807-0002/work")" "[\"Antigravity\",\"$jobs/1227-083807-0002/work\"]" # a damaged record
check "$(job agy SessionStart "$jobs/1227-083807-0003/work")" "[null,\"$jobs/1227-083807-0003/work\"]"          # none
delegated() { FLEET_STATE="$work/state" run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"workspacePaths\":[\"$1\"]}" SessionStart | jq -c .delegated; }
check "$(delegated "$jobs/1227-083807-361e/work") $(delegated /repo)" "true null" # only a job's card goes without the branch
# Any other folder keeps its own name and place, one that only looks like a job's too.
for d in /repo "$jobs/1227-083807-361e" "$jobs/1227-083807-361e/work/sub" "$jobs/../delegate/1227-083807-361e/work" "/else/delegate/1227-083807-361e/work"; do
  check "$(job agy SessionStart "$d" ',"title":"own"')" "[\"own\",\"$d\"]"
done

check "$(job agy SessionStart "$jobs/1227-083807-361e" ',"title":"own","note":"/delegate/x/work"')" "[\"own\",\"$jobs/1227-083807-361e\"]"
printf '%s' '{"dir":"klepsydra","name":"No full path"}' >"$jobs/1227-083807-0001/meta.json"
check "$(job agy SessionStart "$jobs/1227-083807-0001/work")" "[\"No full path\",\"$jobs/1227-083807-0001/work\"]"
chmod 000 "$jobs/1227-083807-0001/meta.json" # one that cannot be read: the card still hears the event
check "$(job agy SessionStart "$jobs/1227-083807-0001/work" ',"title":"own"')" "[\"own\",\"$jobs/1227-083807-0001/work\"]"
chmod 600 "$jobs/1227-083807-0001/meta.json"

# AGY Stop and PostToolUse harvest assistant reply from transcript
mkdir -p "$work/logs"
cat >"$work/logs/transcript.jsonl" <<'EOF'
{"type":"USER_INPUT","content":"hello"}
{"type":"PLANNER_RESPONSE","content":"Hello! I can help you with that."}
EOF
check "$(run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs/transcript.jsonl\",\"toolCall\":{\"name\":\"run_command\",\"args\":{\"CommandLine\":\"ls\"}}}" PostToolUse)" \
  "{\"session_id\":\"11111111-2222-4333-8444-555555555555\",\"hook_event_name\":\"PostToolUse\",\"cwd\":\"\",\"transcript_path\":\"$work/logs/transcript.jsonl\",\"prompt\":\"\",\"last_assistant_message\":\"Hello! I can help you with that.\",\"tool_name\":\"Bash\",\"tool_input\":{\"CommandLine\":\"ls\",\"command\":\"ls\"},\"tool_response\":null,\"agent_id\":\"\",\"engine\":\"agy\",\"source\":\"\"}"

check "$(run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs/transcript.jsonl\"}" Stop)" \
  "{\"session_id\":\"11111111-2222-4333-8444-555555555555\",\"hook_event_name\":\"Stop\",\"cwd\":\"\",\"transcript_path\":\"$work/logs/transcript.jsonl\",\"prompt\":\"\",\"last_assistant_message\":\"Hello! I can help you with that.\",\"tool_name\":\"\",\"tool_input\":{},\"tool_response\":null,\"agent_id\":\"\",\"engine\":\"agy\",\"source\":\"\"}"

# The newest reply wins, past an empty one and a line still being written.
mkdir -p "$work/logs2"
printf '%s\n' '{"type":"PLANNER_RESPONSE","content":"older"}' '{"type":"PLANNER_RESPONSE","content":""}' \
  '{"type":"PLANNER_RESPONSE","content":"newest"}' >"$work/logs2/transcript.jsonl"
printf '{"type":"PLANNER_RESP' >>"$work/logs2/transcript.jsonl"
check "$(run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs2/transcript.jsonl\"}" Stop | jq -r .last_assistant_message)" "newest"
# Only the last MiB is read: a reply further back is not looked for.
{ printf '%s\n' '{"type":"PLANNER_RESPONSE","content":"far back"}'; head -c 1100000 /dev/zero | tr '\0' x; echo; } >"$work/logs2/transcript.jsonl"
check "$(run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs2/transcript.jsonl\"}" Stop | jq -r .last_assistant_message)" ""

# Any user may read a command line: the reply is never in one (#968).
mkdir -p "$work/jq-args"
printf '#!/bin/bash\nprintf "%%s\\n" "$@" >>"%s/jq-args.log"\nexec "%s" "$@"\n' "$work" "$(command -v jq)" >"$work/jq-args/jq"
chmod +x "$work/jq-args/jq"
printf '%s\n' '{"type":"PLANNER_RESPONSE","content":"said in private"}' >"$work/logs2/transcript.jsonl"
check "$(PATH="$work/jq-args:$PATH" run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs2/transcript.jsonl\"}" Stop | jq -r .last_assistant_message)" "said in private"
# (two: the reply, and a job's record)
check "$(grep -c -- --rawfile "$work/jq-args.log") $(grep -c 'said in private' "$work/jq-args.log")" "2 0"

# Turn boundary stops the search: turn one reply does not leak into turn two narration
mkdir -p "$work/logs3"
cat >"$work/logs3/transcript.jsonl" <<'EOF'
{"type":"USER_INPUT","content":"turn one"}
{"type":"PLANNER_RESPONSE","content":"Turn one is finished: all green."}
{"type":"USER_INPUT","content":"turn two"}
{"type":"PLANNER_RESPONSE","content":null,"tool_calls":[{"name":"run_command"}]}
EOF
check "$(run agy "{\"conversationId\":\"11111111-2222-4333-8444-555555555555\",\"transcriptPath\":\"$work/logs3/transcript.jsonl\",\"toolCall\":{\"name\":\"run_command\",\"args\":{\"CommandLine\":\"ls\"}}}" PostToolUse | jq -r .last_assistant_message)" ""

check "$(run copilot '{"sessionId":"11111111-2222-4333-8444-555555555555","cwd":"/repo","toolName":"Read","toolInput":{"path":"x"}}' preToolUse)" \
  '{"session_id":"11111111-2222-4333-8444-555555555555","hook_event_name":"PreToolUse","cwd":"/repo","transcript_path":"","prompt":"","last_assistant_message":"","tool_name":"Read","tool_input":{"path":"x"},"tool_response":null,"agent_id":"","engine":"copilot","source":""}'

# Title pass-through when engine provides one
check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","sessionTitle":"custom-agy"}' SessionStart | jq -r .session_title)" "custom-agy"

# Stop passes background_tasks [] when fullyIdle is true
check "$(run agy '{"conversationId":"11111111-2222-4333-8444-555555555555","fullyIdle":true}' Stop | jq -c .background_tasks)" "[]"

check "$(run agy '{}' Nope)" ""
check "$(run nope '{}' SessionStart)" ""

# #849: Copilot's errorOccurred hook marks Copilot spent on the monthly refusal.
# The payload is Copilot CLI 1.0.121's own, live 12-20 (fixtures/).
err_hook() { # PAYLOAD: prints the mark it left, or "none"
  rm -rf -- "${work:?}/spent"
  printf '%s' "$1" | FLEET_SPENT_DIR="$work/spent" bash "$here/klepsydra-copilot-error.sh"
  [[ -e $work/spent/copilot ]] && cut -d' ' -f1,3 "$work/spent/copilot" || echo none
}
next1=$(date -u -d "$(date -u +%Y-%m-01) +1 month" +%s)
live=$(cat "$here/fixtures/copilot-error-quota-1.0.121.json")
check "$(err_hook "$live")" "$next1 copilot-hook"
check "$(err_hook "$(jq -c '.errorContext = "tool_execution"' <<<"$live")")" "none"
check "$(err_hook "$(jq -c '.error.message = "{\"code\":\"rate_limited\",\"message\":\"You have hit your rate limit\"}"' <<<"$live")")" "none"
check "$(err_hook '{"hook_event_name":"errorOccurred","session_id":"s","error_context":"model_call","error":"You have exceeded your monthly quota"}')" "$next1 copilot-hook"
check "$(err_hook 'not json, but it says: exceeded your monthly quota')" "none"
# The hook writes lib.sh's own spent line: spent_until reads it.
err_hook "$live" >/dev/null
check "$(FLEET_SPENT_DIR="$work/spent" FLEET_STATE="$work" bash -c '. "$1/../fleet/lib.sh"; spent_until copilot "$(date +%s)" | cut -d" " -f1,3' _ "$here")" "$next1 copilot-hook"

printf 'engine adapter tests passed\n'
