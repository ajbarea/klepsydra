#!/usr/bin/env bash
# shellcheck disable=SC2016 # jq programs: their $vars are jq's
# Tests for the orchestrator's hook (CronCreate refused, compaction turned into a rotation).
# Run: bash hooks/test_orchestrator.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
hook="$here/klepsydra-orchestrator.sh"
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'rm -rf "$work"' EXIT

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
  fi
}

export FLEET_STATE="$work/state"
mkdir -p "$FLEET_STATE"
ORCH=04582382-5791-441d-9d0c-0b2a90690941
OTHER=9a0cfa99-bff4-40f2-86d2-103ede2fa40b
printf '%s\n' "$ORCH" >"$FLEET_STATE/orchestrator.session"
transcript() { # TOKENS: a transcript whose last main-thread call carried TOKENS
  local f=$work/t-$1.jsonl
  {
    printf '{"type":"assistant","message":{"usage":{"input_tokens":1,"cache_read_input_tokens":5,"cache_creation_input_tokens":0}}}\n'
    printf '{"type":"assistant","message":{"usage":{"input_tokens":2,"cache_read_input_tokens":%s,"cache_creation_input_tokens":0}}}\n' "$(( $1 - 2 ))"
    printf '{"type":"assistant","isSidechain":true,"message":{"usage":{"input_tokens":9,"cache_read_input_tokens":9,"cache_creation_input_tokens":9}}}\n'
  } >"$f"
  printf '%s' "$f"
}
run() { jq -cn "$@" | bash "$hook"; }

echo "CronCreate"
out=$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate", tool_input: {cron: "* * * * *"}}')
check "the orchestrator's CronCreate is denied" "$(jq -r '.hookSpecificOutput.permissionDecision' <<<"$out")" "deny"
check "the reason names fleet schedule" "$(jq -r '.hookSpecificOutput.permissionDecisionReason | test("fleet schedule add")' <<<"$out")" "true"
check "another session's CronCreate goes on" "$(run --arg s "$OTHER" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}')" ""
check "the orchestrator's other tools go on" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "Bash"}')" ""
rm -f "$FLEET_STATE/orchestrator.session"
check "with no orchestrator on record, nothing is refused" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}')" ""
printf '%s\r\n' "$ORCH" >"$FLEET_STATE/orchestrator.session"
check "a record with a CR still names him" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}' | jq -r '.hookSpecificOutput.permissionDecision')" "deny"

echo "PreCompact"
t=$(transcript 300000)
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "an automatic compaction is blocked" "$(jq -r .decision <<<"$out")" "block"
IFS=$'\t' read -r msid mwhy mat <"$FLEET_STATE/orchestrator.rotate"
check "and a rotation is marked due for him, with the context it came at" "$msid|$mwhy|${mat//[0-9]/}" "$ORCH|compaction (auto) at 300000 tokens|"
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "a second one in his session goes on (once only: a window under 1M would overflow)" "$out" ""
# A mark the resume service carried on (a hold, the hour used, a give-up) stays as it is.
printf '%s\tcompaction (auto) at 300000 tokens\t1000\tgave-up\t-\t1\t3000\n' "$ORCH" >"$FLEET_STATE/orchestrator.rotate"
run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}' >/dev/null
check "#770: a compaction leaves his rotation's standing mark as it is, its give-up and its hour" \
  "$(cut -f3- "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|')" "1000|gave-up|-|1|3000"
printf 'aaaaaaaa-0000-4000-8000-0000000000ee\told\t900\tgave-up\t-\t1\t3000\n' >"$FLEET_STATE/orchestrator.rotate"
run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}' >/dev/null
check "#770: a mark for an earlier session is replaced by his" "$(cut -f1,2 "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|')" "$ORCH|compaction (manual) at 300000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}')
check "a manual /compact goes on" "$out" ""
check "and marks a rotation due too" "$(cut -f2 "$FLEET_STATE/orchestrator.rotate")" "compaction (manual) at 300000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" --arg t "$(transcript 900000)" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "near the window's end the compaction goes on (the request would fail)" "$out" ""
check "a rotation is still due" "$(cut -f2 "$FLEET_STATE/orchestrator.rotate")" "compaction (auto) at 900000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto"}')
check "with no transcript (no count) an automatic compaction goes on, the rotation still marked" "$out|$(cut -f1 "$FLEET_STATE/orchestrator.rotate")" "|$ORCH"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$OTHER" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "a worker compacts as ever" "$out" ""
check "and marks nothing" "$([[ -e $FLEET_STATE/orchestrator.rotate ]] && echo marked || echo none)" "none"
check "a field with a tab in it never shifts the rest" \
  "$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", tool_name: "a\tb", transcript_path: $t}' | jq -r .decision)" "block"
echo "Stop"
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop", session_crons: [
  {id: "c1", schedule: "47 6 * * *", recurring: true, prompt: "Duet sync"},
  {id: "c2", schedule: "27 16 3 12 *", recurring: false, prompt: "quiz watch"},
  {id: "c3", schedule: "", recurring: true, prompt: "no schedule"}, "junk"]}' >/dev/null
check "his session crons are recorded at each stop, for his successor" \
  "$(jq -c '[.session, (.crons | map([.id, .schedule, .recurring, .prompt]))]' "$FLEET_STATE/orchestrator.crons")" \
  "[\"$ORCH\",[[\"c1\",\"47 6 * * *\",true,\"Duet sync\"],[\"c2\",\"27 16 3 12 *\",false,\"quiz watch\"]]]"
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop"}' >/dev/null
check "a stop without the list (registry out of reach) keeps the last record" "$(jq -c '.crons | map(.id)' "$FLEET_STATE/orchestrator.crons")" '["c1","c2"]'
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop", session_crons: []}' >/dev/null
check "a stop with none left clears the list" "$(jq -c .crons "$FLEET_STATE/orchestrator.crons")" "[]"
rm -f "$FLEET_STATE/orchestrator.crons"
check "a worker's stop records nothing" \
  "$(run --arg s "$OTHER" '{session_id: $s, hook_event_name: "Stop", session_crons: [{id: "w", schedule: "* * * * *", prompt: "x"}]}'; [[ -e $FLEET_STATE/orchestrator.crons ]] && echo recorded || echo none)" "none"
check "nor one whose text only quotes his id" \
  "$(run --arg s "$OTHER" --arg o "$ORCH" '{session_id: $s, hook_event_name: "Stop", last_assistant_message: $o, session_crons: [{id: "w", schedule: "* * * * *", prompt: "x"}]}'; [[ -e $FLEET_STATE/orchestrator.crons ]] && echo recorded || echo none)" "none"
check "malformed input: nothing, exit 0" "$(printf 'not json' | bash "$hook"; echo "rc=$?")" "rc=0"

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
