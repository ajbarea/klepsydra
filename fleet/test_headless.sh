#!/usr/bin/env bash
# Tests for `fleet headless` and the subscription-only rule for
# interactive launches, against stub claude, ant and systemd-run binaries and a
# scratch git repo. Starts no tmux server, so it runs without the heavy lock.
# Run: bash fleet/test_headless.sh
set -uo pipefail
# A fleet session runs with its own KERYX_VOICE; no test may inherit it.
unset KERYX_VOICE

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS HEADLESS_SCOPE || exit 2 # never this machine's own fleet
# The way to the user's systemd is for one case, the scope's reaper: no other may reach it.
# Only what is set: sd-bus takes an empty address for one, and does not look in the runtime folder then.
user_bus=()
for v in XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS; do [[ -z ${!v:-} ]] || user_bus+=("$v=${!v}"); done
unset XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS
cleanup() {
  local p # the lock holders still running, and what each runs: one may be stopped
  for p in $(jobs -p); do { ps -o pid= --ppid "$p"; echo "$p"; } | xargs kill -KILL 2>/dev/null; done
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}
has() { grep -q -- "$2" <<<"$1" && echo yes || echo no; } # TEXT PATTERN

mkdir -p "$work/bin" "$work/state" "$work/rec" "$work/home" "$work/api" "$work/sub"
# A headless job may run this suite: its own job's variables stay out.
unset CLAUDE_CONFIG_DIR ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_PROFILE KLEPSYDRA_HEADLESS KLEPSYDRA_AGENT
export FLEET_PRS=0 HOME="$work/home" FLEET_STATE="$work/state" FLEET_SOCK="hl-test-$$" FLEET_SCOPE=0
export FLEET_ANT="$work/bin/ant" FLEET_CLAUDE="$work/bin/claude" FLEET_HEADLESS_CONFIG="$work/api"
export FLEET_DEFAULT_CONFIG="$work/sub" FLEET_ACCOUNTS="$work/sub" REC="$work/rec"
# The wall's data folder: a scratch one, never the real wall's day log.
export KLEPSYDRA_DIR="$work/kd"
mkdir -p "$KLEPSYDRA_DIR/history"
printf '{"apiKeyHelper": "ant --profile ldqis auth print-credentials --access-token"}\n' >"$work/api/settings.json"
printf '{"env": {"OTEL_METRICS_EXPORTER": "otlp", "CLAUDE_CODE_ENABLE_TELEMETRY": "1", "UNRELATED": "x"}}\n' >"$work/sub/settings.json"

# ant: logged in unless $REC/ant-out says otherwise. print-credentials prints
# the token and exits 1 without a login; status exits 0 either way and, after a
# token refresh (2.9.0), has no "Logged in to" line. No token may reach the
# runner's output.
cat >"$work/bin/ant" <<'EOF'
#!/usr/bin/env bash
if [[ " $* " == *" print-credentials "* ]]; then
  echo "${ANTHROPIC_BASE_URL-unset}" >"$REC/ant-base"
  [[ -f $REC/ant-out ]] && { echo 'error: profile "ldqis" not configured' >&2; exit 1; }
  case $(cat "$REC/ant-mode" 2>/dev/null) in
    refail) echo 'warning: token for profile "ldqis" expired at 2026-11-17T03:00:00Z and refresh failed: invalid_grant' >&2 ;;
    norefresh) echo 'warning: token for profile "ldqis" expired at 2026-11-17T03:00:00Z and no refresh_token is stored; run `ant auth login`' >&2 ;;
    early) echo 'warning: token for profile "ldqis" expires at 2026-11-17T03:01:00Z and refresh failed: 500' >&2 ;;
    hang) sleep 5 ;;
  esac
  echo sk-ant-oat01-SECRETSECRET; exit 0
fi
if [[ -f $REC/ant-out ]]; then echo '  (profile "ldqis" not configured — run `ant auth login` to set it up)'; exit 0; fi
printf 'Credentials\n  (active) * Profile (user_oauth) sk-ant-oat01-SECRETSECRET\n'
EOF
# claude: records how it was started (each start's argv also appended to
# $REC/calls, one line); $REC/mode says how it ends.
cat >"$work/bin/claude" <<'EOF'
#!/usr/bin/env bash
[[ $1 == --version ]] && { echo "${STUB_VERSION:-2.1.316} (Claude Code)"; exit 0; }
printf '%s\n' "$@" >"$REC/argv"
echo "$*" >>"$REC/calls"
env | sort >"$REC/env"
pwd >"$REC/cwd"
cat >"$REC/stdin"
resumed=no; [[ " $* " == *" --resume "* ]] && resumed=yes
res() { # SUBTYPE COST TEXT
  jq -nc --arg st "$1" --argjson c "$2" --arg t "$3" '{type: "result", subtype: $st, is_error: false, total_cost_usd: $c, duration_ms: 1000, num_turns: 2, session_id: "sess-1", result: $t}'
}
case $(cat "$REC/mode" 2>/dev/null || echo ok) in
  ok) printf '%s\n' '{"type":"system","subtype":"init"}' 'not json' \
        '{"type":"result","subtype":"success","is_error":false,"total_cost_usd":0.4213,"duration_ms":5000,"num_turns":3,"session_id":"sess-1","result":"FINAL REPORT: done."}' ;;
  # Ends its first turn on a background wait, as cards-247 did on 11-13; a
  # resume finishes. The session's cost accumulates across runs.
  early) if [[ $resumed == no ]]; then res success 1.25 $'Started the browser suite in the background.\nI\'ll continue once it finishes.'
         else res success 1.5 $'FINAL REPORT: suite green, PR opened.'; fi ;;
  # Marked, but its last lines say it waits on a background run.
  waits) if [[ $resumed == no ]]; then res success 0.5 $'FINAL REPORT: so far so good.\nI\'m still waiting for the tests in the background.'
         else res success 0.6 'FINAL REPORT: all done.'; fi ;;
  # Says it waits every time: resumed once, then taken as final.
  waits2) res success 0.5 $'FINAL REPORT: so far.\nI\'ll continue once the suite finishes.' ;;
  # The text in $REC/text, marked or not.
  text) res success 0.3 "$(cat "$REC/text")" ;;
  # $REC/text without the report, then a resume finishes.
  textlate) if [[ $resumed == no ]]; then res success 0.3 "$(cat "$REC/text")"; else res success 0.4 'FINAL REPORT: ok.'; fi ;;
  # Spends, then its resume crashes with a zeroed cost.
  crashlate) if [[ $resumed == no ]]; then res success 6 'Working.'
             else jq -nc '{type: "result", subtype: "error_during_execution", is_error: true, total_cost_usd: 0, session_id: "sess-1"}'; exit 1; fi ;;
  # Spends, then its resume dies with no result at all.
  dielate) if [[ $resumed == no ]]; then res success 1 'Working.'; else exit 3; fi ;;
  # A result with no cost.
  nocost) jq -nc '{type: "result", subtype: "success", session_id: "sess-1", result: "Working."}' ;;
  # Slow and never reports: the job's deadline ends it.
  slownever) sleep 2; res success 0.1 'Working.' ;;
  # Never reports: each run adds 0.5 to the session's spend.
  never) n=$(wc -l <"$REC/calls"); res success "$(awk -v n="$n" 'BEGIN { print n * 0.5 }')" 'Still working on it.' ;;
  # Leaves a child that holds a file open, then reports.
  leaver) nohup sleep 300 >/dev/null 2>&1 & echo $! >"$REC/leftover"
          res success 0.1 'FINAL REPORT: done, left a sleep.' ;;
  # Leaves a child in a session of its own, as Claude Code runs each Bash
  # command: the job's variables find it.
  escaper) setsid -f bash -c 'echo $$ >"$REC/leftover"; exec sleep 300' >/dev/null 2>&1
           for _ in 1 2 3 4 5 6 7 8 9 10; do [[ -s $REC/leftover ]] && break; sleep 0.1; done
           res success 0.1 'FINAL REPORT: done, left an escaped sleep.' ;;
  # Leaves a child with no environment in claude's session: the session finds it.
  envclear) env -i nohup sleep 300 >/dev/null 2>&1 & echo $! >"$REC/leftover"
            res success 0.1 'FINAL REPORT: done, left a bare sleep.' ;;
  # Both: only the job's scope finds it.
  ghost) setsid -f env -i bash -c 'echo $$ >"$1"; exec sleep 300' _ "$REC/leftover" >/dev/null 2>&1
         for _ in 1 2 3 4 5 6 7 8 9 10; do [[ -s $REC/leftover ]] && break; sleep 0.1; done
         res success 0.1 'FINAL REPORT: done, left a ghost.' ;;
  # Ends every run on the result line in $REC/line.
  line) cat "$REC/line" ;;
  # Stopped mid-run, it still writes the result line in $REC/line.
  termline) trap 'cat "$REC/line"; exit 1' TERM; sleep 30 & wait $! ;;
  # Works, then its resume ends on the result line in $REC/line.
  linelate) if [[ $resumed == no ]]; then res success 1 'Working.'; else cat "$REC/line"; fi ;;
  budget) printf '%s\n' '{"type":"result","subtype":"error_max_budget_usd","is_error":true,"total_cost_usd":2.51,"duration_ms":9000,"num_turns":9}'; exit 1 ;;
  crash) echo boom >&2; exit 3 ;;
  slow) sleep 2; printf '%s\n' '{"type":"result","subtype":"success","total_cost_usd":0.01,"duration_ms":2000}' ;;
esac
EOF
# systemd-run: records its options, then runs the command after them.
cat >"$work/bin/sdrun" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$REC/sdrun"
while (( $# )) && [[ $1 != bash ]]; do shift; done
exec "$@"
EOF
chmod +x "$work/bin/"*

repo=$work/repo
git init -q -b main "$repo" && git -C "$repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
printf 'Do the thing.\nSecond line.\n' >"$work/brief.md"
hl() { bash "$here/headless.sh" "$@"; }

echo "headless: refusals"
check "a bad budget word is refused" "$(hl j "$work/brief.md" --repo "$repo" --budget abc 2>&1 >/dev/null | head -c 20)" "error: --budget take"
for b in 0 0.00 -1 50.01 1e3 010 ''; do
  hl "b$RANDOM" "$work/brief.md" --repo "$repo" --budget "$b" >/dev/null 2>&1
  check "budget '$b' is refused" "$?" "2"
done
check "a ceiling that is no amount refuses every job" "$(FLEET_HEADLESS_MAX_USD=abc hl m1 "$work/brief.md" --repo "$repo" --budget 999999.99 >/dev/null 2>&1; echo $?)" "2"
check "no job was claimed by a refused budget" "$(find "$work/state" -name job.json | wc -l)" "0"
check "a bad name is refused" "$(hl '../x' "$work/brief.md" --repo "$repo" >/dev/null 2>&1; echo $?)" "2"
for n in heph Athena hephaestus; do
  check "#770: the orchestrator's name $n is refused, so the hooks never take the job for him" \
    "$(hl "$n" "$work/brief.md" --repo "$repo" 2>&1 >/dev/null | grep -c "is the orchestrator's"; hl "$n" "$work/brief.md" --repo "$repo" >/dev/null 2>&1; echo $?)" "1
2"
done
check "an empty brief is refused" "$(: >"$work/empty"; hl e1 "$work/empty" --repo "$repo" >/dev/null 2>&1; echo $?)" "2"
check "a folder outside git is refused" "$(hl g1 "$work/brief.md" --repo "$work/home" >/dev/null 2>&1; echo $?)" "2"
touch "$work/rec/ant-out"
out=$(hl nologin "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "no ant login: refused" "$rc" "2"
check "no ant login: says the one command" "$(has "$out" 'run: ant --profile ldqis auth login')" "yes"
check "no ant login: no worktree, no job" "$(git -C "$repo" worktree list | wc -l) $([[ -e $work/state/headless/nologin ]] && echo job || echo none)" "1 none"
rm -f "$work/rec/ant-out"
echo refail >"$work/rec/ant-mode"
out=$(hl refail "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "a failed token refresh: refused as no login" "$rc $(has "$out" 'run: ant --profile ldqis auth login')" "2 yes"
echo norefresh >"$work/rec/ant-mode"
out=$(hl norefresh "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "an expired token with no refresh token: refused as no login" "$rc $(has "$out" 'run: ant --profile ldqis auth login')" "2 yes"
echo hang >"$work/rec/ant-mode"
out=$(FLEET_ANT_TIMEOUT=1 hl hang "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "ant that does not answer: refused, and says so" "$rc $(has "$out" 'did not answer within 1 s')" "2 yes"
rm -f "$work/rec/ant-mode"
# shellcheck source=fleet/lib.sh
check "a bad timeout falls back to the default" "$(for t in abc 0 -1 99999; do (. "$here/lib.sh"; FLEET_HEADLESS_PROFILE=ldqis FLEET_ANT_TIMEOUT=$t headless_login; printf '%s ' "$?"); done)" "0 0 0 0 "
check "none of them made a job" "$(for j in refail norefresh hang; do [[ -e $work/state/headless/$j ]] && echo "$j"; done)" ""
rm -f "$work/rec/ant-mode"
mv "$work/api/settings.json" "$work/api/s.bak"
check "no apiKeyHelper: refused" "$(hl nohelper "$work/brief.md" --repo "$repo" >/dev/null 2>&1; echo $?)" "2"
mv "$work/api/s.bak" "$work/api/settings.json"

echo "headless: a job (--wait)"
rm -rf -- "${work:?}/state/headless"
# The main checkout sits on another branch: the job still starts from main.
git -C "$repo" checkout -q -b elsewhere && git -C "$repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m elsewhere
out=$(ANTHROPIC_BASE_URL=https://elsewhere.example ANTHROPIC_API_KEY=sk-bad ANTHROPIC_AUTH_TOKEN=tok ANTHROPIC_PROFILE=p CLAUDE_CODE_OAUTH_TOKEN=o CLAUDE_CODE_SESSION_ID=parent \
  hl job1 "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "the job exits as claude did" "$rc" "0"
check "it ran in a fresh worktree on its own branch" "$(cat "$work/rec/cwd") $(git -C "$repo" rev-parse --abbrev-ref headless-job1)" "$repo/.claude/worktrees/headless-job1 headless-job1"
argv=$(tr '\n' ' ' <"$work/rec/argv")
job=$work/state/headless/job1/job.json
# The id the first run was given (the stub's result then names its own, sess-1).
jsid=$(grep -A1 -- --session-id "$work/rec/argv" | tail -n 1)
check "#784: the job is given its session id up front" "$([[ $jsid =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] && echo uuid)" "uuid"
check "claude -p with the default budget and model, Monitor and wakeups off" "${argv/"$jsid"/SID}" "-p --model claude-opus-5-5 --max-budget-usd 10 --session-id SID --permission-mode bypassPermissions --permission-prompts none --disallowedTools Monitor,ScheduleWakeup,CronCreate --output-format stream-json --verbose "
check "it starts from main, not the checkout's branch" "$(git -C "$repo" rev-parse headless-job1)" "$(git -C "$repo" rev-parse main)"
check "the prompt is the headless rules, then the brief" "$(head -n "$(wc -l <"$here/headless-rules.md")" "$work/rec/stdin" | cmp -s - "$here/headless-rules.md" && echo rules) $(tail -n 2 "$work/rec/stdin" | tr '\n' '|')" "rules Do the thing.|Second line.|"
# shellcheck disable=SC2016 # backticks are the text sought
check "the rules carry the marker, the foreground rule and the per-command lock" "$(grep -c 'starts with `FINAL REPORT:`' "$here/headless-rules.md") $(grep -c 'Never start a background job' "$here/headless-rules.md") $(grep -c 'flock -o -E 75 -w 420 /tmp/fleet-heavy.lock timeout 480 <one command>' "$here/headless-rules.md")" "1 1 1"
check "the rules ask the job to log friction and list it in its final report" "$(grep -c '^6. Friction' "$here/headless-rules.md") $(grep -c 'ends with a .Friction:. list' "$here/headless-rules.md")" "1 1"
env=$(cat "$work/rec/env")
check "no key, token or profile reaches the child" "$(grep -cE '^(ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|ANTHROPIC_PROFILE|CLAUDE_CODE_OAUTH_TOKEN|CLAUDE_CODE_SESSION_ID|ANTHROPIC_BASE_URL)=' <<<"$env")" "0"
check "it runs on the credit's config folder" "$(grep '^CLAUDE_CONFIG_DIR=' <<<"$env")" "CLAUDE_CONFIG_DIR=$work/api"
check "the default folder's telemetry, and only that, is passed on" "$(grep -cE '^(OTEL_METRICS_EXPORTER=otlp|CLAUDE_CODE_ENABLE_TELEMETRY=1)$' <<<"$env") $(grep -c '^UNRELATED=' <<<"$env")" "2 0"
check "the subagent cap is set" "$(grep -c '^CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=2$' <<<"$env")" "1"
check "no background tasks or sessions, and a 16-minute tool timeout" "$(grep -cE '^(CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1|CLAUDE_CODE_DISABLE_AGENT_VIEW=1|BASH_DEFAULT_TIMEOUT_MS=960000|BASH_MAX_TIMEOUT_MS=960000)$' <<<"$env")" "4"
check "no token reaches the output" "$(has "$out" SECRET)" "no"
check "the login check does not get the caller's base URL" "$(cat "$work/rec/ant-base")" "unset"
check "the record: finished, cost, exit, result, no resume" "$(jq -r '[.state, .total_cost_usd, .exit, .result, .resumes] | join(" ")' "$job")" "finished 0.4213 0 success 0"
check "a job that reports at once runs claude once" "$(wc -l <"$work/rec/calls")" "1"
check "the ledger has one line" "$(jq -r '[.name, .model, .total_cost_usd, .exit] | join(" ")' "$work/state/headless/ledger.jsonl")" "job1 claude-opus-5-5 0.4213 0"
check "the fleet log has the end line" "$(jq -r 'select(.message == "headless job ended") | [.name, .model, .cost_usd, .exit] | join(" ")' "$work/state/log/fleet.log")" "job1 claude-opus-5-5 0.4213 0"
jtr=$(jq -r .trace_id "$job")
check "#702: the record names the job's own trace and the one that started it" \
  "$([[ $jtr =~ ^[0-9a-f]{32}$ ]] && echo valid) $(jq -r '.traceparent[3:35] == .trace_id and (.parent_trace | test("^[0-9a-f]{32}$")) and .parent_trace != .trace_id' "$job")" "valid true"
check "#702: claude runs under the job's recorded trace context, and no run id is handed down" \
  "$(grep '^TRACEPARENT=' <<<"$env" | cut -d= -f2) $(grep -c '^FLEET_RUN_ID=' <<<"$env")" "$(jq -r .traceparent "$job") 0"
check "#702: the runner's own lines are in the job's trace" \
  "$(jq -r 'select(.message == "headless job ended") | .trace_id' "$work/state/log/fleet.log")" "$jtr"
# The wall's day log (#784): the API config folder ($work/api, not the default
# $work/sub) runs no hooks, so the job's own lines are how the clock sees it.
dayl() { cat "$work/kd"/history/[0-9]*.jsonl 2>/dev/null | jq -rc --arg n "$1" "select(.k == \"headless\" and .name == \$n) | $2"; } # NAME FILTER
check "#784: a job under another config folder still reaches the wall's day log: its start" \
  "$(dayl job1 'select(.e == "start") | [.v, .sid, .repo, .branch, .model, .budget, .limit, .t] | map(tostring) | join(" ")')" \
  "1 $jsid $(basename "$repo") headless-job1 claude-opus-5-5 10 21600 $(jq .started_epoch "$job")"
check "#784: and its end, with the session, result and cost" \
  "$(dayl job1 'select(.e == "end") | [.sid, .start, .result, .exit, .usd]')" "[\"sess-1\",$(jq .started_epoch "$job"),\"success\",0,0.4213]"
check "#784: one start and one end, nothing else" "$(dayl job1 .e | tr -d '"' | tr '\n' ' ')" "start end "
check "a finished runner keeps its claim on the start" "$(grep -cE '^[0-9]+$' "$work/state/headless/job1/pid")" "1"
check "--run will not rerun a finished job" "$(hl --run job1 >/dev/null 2>&1; echo $?) $(wc -l <"$work/state/headless/ledger.jsonl")" "2 1"
check "--run takes no path" "$(hl --run ../../x >/dev/null 2>&1; echo $?)" "2"
check "the name is used once" "$(hl job1 "$work/brief.md" --repo "$repo" >/dev/null 2>&1; echo $?)" "2"

check "#784: the day line is one block in heavy.sh and lib.sh" \
  "$(sed -n '/^# --- day line: identical/,/^# --- end day line ---/p' "$here/heavy.sh" | md5sum)" \
  "$(sed -n '/^# --- day line: identical/,/^# --- end day line ---/p' "$here/lib.sh" | md5sum)"
check "#784: the block is there to compare" "$(sed -n '/^# --- day line: identical/,/^# --- end day line ---/p' "$here/lib.sh" | grep -c '^day_line()')" "1"
# lib.sh's day_line for the wall folder DIR, in a shell of its own: prints its exit.
dline() { KLEPSYDRA_DIR=$1 bash -c '. "$0" && day_line 1797768085 headless "\"name\":\"x\""; echo "rc=$?"' "$here/lib.sh"; } # DIR
names() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f ' | tr -s ' '; } # DIR: its entries' names
check "#784: no history folder, no day line and no error" \
  "$(d=$work/kd-none; mkdir -p "$d"; dline "$d"; names "$d")" "rc=0"
check "#784: a linked day file or history folder takes no line" \
  "$(d=$work/kd-link; mkdir -p "$d/history" "$d/real" "$d/l2"; : >"$d/elsewhere"
     ln -s "$d/elsewhere" "$d/history/2026-12-20.jsonl"; ln -s "$d/real" "$d/l2/history"
     dline "$d"; dline "$d/l2"; wc -c <"$d/elsewhere"; names "$d/real")" "rc=0
rc=0
0"
check "#784: a day the hook marked full takes no line" \
  "$(d=$work/kd-full; mkdir -p "$d/history"; : >"$d/history/2026-12-20.jsonl.full"; dline "$d" >/dev/null; names "$d/history")" "2026-12-20.jsonl.full "

echo "headless: budget, failure, scope"
echo budget >"$work/rec/mode"
hl job2 "$work/brief.md" --repo "$repo" --budget 2.5 --model claude-sonnet-5-5 --wait >/dev/null 2>&1; rc=$?
check "the budget reaches claude" "$(grep -A1 -- --max-budget-usd "$work/rec/argv" | tail -1) $(grep -A1 -- --model "$work/rec/argv" | tail -1)" "2.5 claude-sonnet-5-5"
check "a job stopped at its budget says so" "$rc $(jq -r '[.result, .total_cost_usd] | join(" ")' "$work/state/headless/job2/job.json")" "1 error_max_budget_usd 2.51"
echo crash >"$work/rec/mode"
hl job3 "$work/brief.md" --repo "$repo" --wait >/dev/null 2>&1
check "a crash without a result is recorded" "$(jq -r '[.exit, .result, .total_cost_usd] | join(" ")' "$work/state/headless/job3/job.json")" "3 no result "
echo ok >"$work/rec/mode"
FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/bin/sdrun" FLEET_TASKS_MAX=99 hl job4 "$work/brief.md" --repo "$repo" --wait >/dev/null 2>&1
sd=$(tr '\n' ' ' <"$work/rec/sdrun")
check "the job runs in a capped scope in the workers' slice" "$(has "$sd" '--slice=fleet-workers.slice')$(has "$sd" 'MemoryMax=5G')$(has "$sd" 'TasksMax=99')$(has "$sd" 'OOMPolicy=continue')" "yesyesyesyes"

out=$(FLEET_SCOPE=1 FLEET_SYSTEMD_RUN=false FLEET_HEADLESS_START_WAIT=1 hl job6 "$work/brief.md" --repo "$repo" 2>&1); rc=$?
check "a runner that cannot start is an error, not 'started'" "$rc $(has "$out" 'did not start') $(has "$out" started\ job6)" "1 yes no"
check "and its job reads failed" "$(jq -r '[.state, .result] | join(" ")' "$work/state/headless/job6/job.json")" "failed runner did not start"
check "#784: a job that never started still ends on the wall's day log" "$(dayl job6 '[.e, .result, .usd] | map(tostring) | join(" ")' | tr '\n' '|')" "start null null|end runner did not start null|"
rm -rf -- "${work:?}/state/headless/job6"

echo "headless: in the background, and --status"
echo slow >"$work/rec/mode"
out=$(hl job5 "$work/brief.md" --repo "$repo" 2>&1)
check "it returns once started" "$(has "$out" 'started job5')" "yes"
st=$(bash "$here/headless.sh" --status)
check "status lists it running" "$(grep -c '^  job5 .*running' <<<"$st")" "1"
for _ in $(seq 50); do [[ $(jq -r .state "$work/state/headless/job5/job.json") == finished ]] && break; sleep 0.2; done
st=$(bash "$here/headless.sh" --status)
check "then finished, with its cost" "$(grep -cF "job5  claude-opus-5-5  \$0.01 of \$10" <<<"$st")" "1"
check "status sums the spend" "$(grep '^Total' <<<"$st")" "Total: \$3.3626 over 6 jobs"
echo '{"name":"ghost","model":"m","budget_usd":1,"state":"running","started_epoch":1}' >"$work/state/headless/job3/job.json"
check "a runner gone without a record reads DIED" "$(bash "$here/headless.sh" --status | grep -c 'ghost .*DIED')" "1"

mkdir -p "$work/state/headless/job8"
jq -n --arg wt "$repo" '{name: "job8", model: "m", budget_usd: 1, worktree: $wt, state: "running", started_epoch: 1}' >"$work/state/headless/job8/job.json"
: >"$work/state/headless/job8/brief.md"; echo gave-up >"$work/state/headless/job8/pid"; rm -f -- "$work/rec/argv"
check "a runner that finds the start claimed leaves the job alone" "$(hl --run job8 >/dev/null 2>&1; echo $?) $([[ -e $work/rec/argv ]] && echo ran || echo never)" "1 never"

echo "headless: the report, the resume loop and the reaper (#260, 11-13)"
echo ok >"$work/rec/mode"
runj() { # NAME [ARGS...]: a --wait job; prints its exit
  local n=$1; shift
  rm -f -- "$work/rec/calls"
  hl "$n" "$work/brief.md" --repo "$repo" --wait "$@" >/dev/null 2>&1; echo $?
}
rec() { jq -r "$2" "$work/state/headless/$1/job.json"; } # NAME FILTER
echo early >"$work/rec/mode"
check "a run that ends its turn without the report is resumed and finishes" "$(runj r1)" "0"
check "claude ran twice, the second time resuming its session" "$(wc -l <"$work/rec/calls") $(sed -n 2p "$work/rec/calls" | grep -c -- '--resume sess-1')" "2 1"
check "the resume gets what is left of the budget" "$(sed -n 2p "$work/rec/calls" | grep -o -- '--max-budget-usd [0-9.]*')" "--max-budget-usd 8.75"
# shellcheck disable=SC2016 # backticks are the text sought
check "and is told to continue in the foreground to the report" "$(grep -c 'continue the job to the end now, in the foreground only' "$work/rec/stdin") $(grep -c 'starts with `FINAL REPORT:`' "$work/rec/stdin")" "1 1"
check "its record: success after one resume, the session's whole cost" "$(rec r1 '[.result, .resumes, .total_cost_usd] | join(" ")')" "success 1 1.5"
check "#784: the day log has its known spend between the runs, then its end" "$(dayl r1 '[.e, .usd] | map(tostring) | join(" ")' | tr '\n' '|')" "start null|spend 1.25|end 1.5|"
check "#784: only the first run names the session id; the resume resumes it" \
  "$(sed -n 1p "$work/rec/calls" | grep -c -- "--session-id $(dayl r1 'select(.e == "start") | .sid')") $(sed -n 2p "$work/rec/calls" | grep -c -- '--session-id')" "1 0"
check "the fleet log has the resume" "$(jq -r 'select(.message | startswith("headless job resumed")) | [.name, .resume] | join(" ")' "$work/state/log/fleet.log")" "r1 1/4"
said() { jq -r --arg n "$1" 'select((.message | startswith("headless job resumed")) and .name == $n) | .said' "$work/state/log/fleet.log"; } # NAME
check "and a short last text whole, on one line" "$(said r1)" "Started the browser suite in the background. I'll continue once it finishes."
echo textlate >"$work/rec/mode"
printf 'the key is sk-ant-%s\nand I wait' "$(printf 'EXAMPLE1%.0s' {1..40})" >"$work/rec/text"
check "a token that the cut of a long last text goes through is not in the log" "$(runj r1b) $(said r1b)" "0 and I wait"
printf 'sk-ant-%s' "$(printf 'EXAMPLE1%.0s' {1..40})" >"$work/rec/text"
check "nor one that is all of the text" "$(runj r1c) $(said r1c)" "0 "
echo waits >"$work/rec/mode"
check "a report whose last lines say it waits is resumed" "$(runj r2) $(wc -l <"$work/rec/calls") $(rec r2 '[.result, .resumes] | join(" ")')" "0 2 success 1"
echo waits2 >"$work/rec/mode"
check "a report that keeps saying it waits is resumed once, then taken" "$(runj r2b) $(wc -l <"$work/rec/calls") $(rec r2b '[.result, .resumes] | join(" ")')" "0 2 success 1"
check "#784: a resume whose cost equals the runs before it stays exact" "$(rec r2b '[.total_cost_usd, .cost_partial] | map(tostring) | join(" ")')" "0.5 null"
echo text >"$work/rec/mode"
i=0
while IFS= read -r t; do
  i=$((i + 1)); printf '%b' "$t" >"$work/rec/text"
  check "final as written: $(head -n 1 <<<"${t//\\n/ / }" | cut -c1-50)" "$(runj "r3-$i") $(wc -l <"$work/rec/calls")" "0 1"
done <<'EOF'
FINAL REPORT: PR #9 opened.\nIt is waiting on review from the team.
FINAL REPORT: PR #12 opened. Merge it once the review is done.
FINAL REPORT: done.\nCI checks are still running in the background on GitHub.
FINAL REPORT: PR opened, waiting for the checks on GitHub.
**FINAL REPORT:** all green.
## Final report: all green.
EOF
echo never >"$work/rec/mode"
check "a job that never reports is resumed N times, then stalls" "$(FLEET_HEADLESS_RESUMES=2 runj r4) $(wc -l <"$work/rec/calls") $(rec r4 '[.result, .resumes, .exit] | join(" ")')" "1 3 stalled 2 0"
check "#784: resumes whose cost grows keep it exact" "$(rec r4 '.cost_partial') $(dayl r4 'select(.e == "end") | .partial')" "null false"
check "the ledger and the fleet log say stalled" "$(jq -r 'select(.name == "r4") | [.result, .resumes] | join(" ")' "$work/state/headless/ledger.jsonl") $(jq -r 'select(.message == "headless job ended" and .name == "r4") | [.level, .result] | join(" ")' "$work/state/log/fleet.log")" "stalled 2 WARN stalled"
check "--status says it stalled" "$(bash "$here/headless.sh" --status | grep -c 'r4 .*stalled after 2 resumes: STALLED, no FINAL REPORT')" "1"
check "the budget ends the resumes first" "$(runj r5 --budget 1) $(wc -l <"$work/rec/calls") $(rec r5 '[.result, .resumes, .total_cost_usd] | join(" ")')" "1 2 stalled 1 1"
check "FLEET_HEADLESS_RESUMES=0 never resumes" "$(FLEET_HEADLESS_RESUMES=0 runj r6) $(wc -l <"$work/rec/calls")" "1 1"
check "FLEET_HEADLESS_RESUMES=08 is eight, not unlimited" "$(FLEET_HEADLESS_RESUMES=08 runj r6b) $(wc -l <"$work/rec/calls")" "1 9"
check "a claude older than 2.1.277 is not resumed" "$(STUB_VERSION=2.1.200 runj r6c) $(wc -l <"$work/rec/calls") $(rec r6c '[.result, .resumes] | join(" ")')" "1 1 stalled 0"
echo nocost >"$work/rec/mode"
check "a run with no cost is not resumed" "$(runj r6d) $(wc -l <"$work/rec/calls") $(rec r6d .result)" "1 1 stalled"
echo crashlate >"$work/rec/mode"
check "a resume's crash with a zeroed cost keeps the session's spend" "$(runj r6e) $(rec r6e '[.result, .total_cost_usd] | join(" ")')" "1 error_during_execution 6"
check "#784: a resume's zeroed cost makes the kept spend a floor, in the ledger and the day log" \
  "$(rec r6e '.cost_partial') $(dayl r6e 'select(.e == "end") | [.usd, .partial] | map(tostring) | join(" ")')" "true 6 true"
echo dielate >"$work/rec/mode"
check "a resume that dies without a result marks the cost partial" "$(runj r6f) $(rec r6f '[.result, .total_cost_usd, .cost_partial] | join(" ")')" "3 no result 1 true"
# shellcheck disable=SC2016 # dollars, not variables
check "--status shows a partial cost with +" "$(bash "$here/headless.sh" --status | grep -cF '$1+ of $10')" "1"
check "#784: the day log's end says the cost is a floor" "$(dayl r6f 'select(.e == "end") | [.usd, .partial] | map(tostring) | join(" ")')" "1 true"
echo slownever >"$work/rec/mode"
check "the job's deadline holds across resumes" "$(FLEET_HEADLESS_TIMEOUT=3 runj r6g) $(rec r6g '[.result, .resumes] | join(" ")')" "124 timeout 1"
check "the job's deadline holds without /proc/uptime" "$(FLEET_UPTIME="$work/no-uptime" FLEET_HEADLESS_TIMEOUT=3 runj r6g2) $(rec r6g2 '[.result, .resumes] | join(" ")')" "124 timeout 1"
# The job's clock, apart: chosen once, and in centiseconds on each fallback.
clock() { # CODE: runs CODE with headless.sh's now_cs and lib.sh's uptime_cs
  # shellcheck source=fleet/lib.sh
  (. "$here/lib.sh"; eval "$(sed -n '/^now_cs() {/,/^}/p' "$here/headless.sh")"; eval "$1")
}
echo "100.00 5" >"$work/uptime"
# shellcheck disable=SC2016 # clock evals the code, in its own shell
check "the clock reads /proc/uptime, and keeps to it when a later read fails" \
  "$(clock 'export FLEET_UPTIME=$work/uptime; now_cs; a=$NOW_CS; echo "101.50 5" >"$FLEET_UPTIME"; now_cs; b=$NOW_CS; rm -f -- "$FLEET_UPTIME"; now_cs; echo "$NOW_CS_SRC $a $b $(( NOW_CS >= b && NOW_CS <= b + 300 ))"')" "uptime 10000 10150 1"
# shellcheck disable=SC2016 # clock evals the code, in its own shell
check "without /proc/uptime it reads EPOCHREALTIME in hundredths" \
  "$(clock 'FLEET_UPTIME=$work/no-uptime; now_cs; e=${EPOCHREALTIME//[!0-9]/}; d=$(( e / 10000 - NOW_CS )); echo "$NOW_CS_SRC $(( d >= 0 && d < 1000 ))"')" "real 1"
echo ok >"$work/rec/mode"
KLEPSYDRA_HEADLESS=1 KLEPSYDRA_AGENT=r7e sleep 300 & before=$!
check "a process older than the job, though it carries its variables, is left alone" "$(runj r7e) $(kill -0 "$before" 2>/dev/null && echo alive || echo gone)" "0 alive"
kill "$before" 2>/dev/null; wait "$before" 2>/dev/null
gone() { kill -0 "$(cat "$work/rec/leftover" 2>/dev/null || echo 0)" 2>/dev/null && echo alive || echo gone; }
echo leaver >"$work/rec/mode"; rm -f -- "$work/rec/leftover"
# A process of the caller's own, beside the job: never the reaper's.
sleep 300 & mine=$!
check "a job's leftover child is stopped when it ends" "$(runj r7) $(gone) $(rec r7 .reaped)" "0 gone 1"
echo escaper >"$work/rec/mode"; rm -f -- "$work/rec/leftover"
check "with no scope, a leftover in a session of its own is stopped (the job's variables)" "$(runj r7c) $(gone)" "0 gone"
echo envclear >"$work/rec/mode"; rm -f -- "$work/rec/leftover"
check "with no scope, a leftover with no environment is stopped (claude's session)" "$(runj r7d) $(gone)" "0 gone"
echo leaver >"$work/rec/mode"
check "a runner with no scope of its own leaves its caller's processes alone" "$(kill -0 "$mine" 2>/dev/null && echo alive || echo gone)" "alive"
rm -f -- "$work/rec/leftover"
# A systemd-run that makes no scope: the runner shares its caller's cgroup,
# which the job's unit name does not match.
check "a runner outside the scope it was given leaves its caller's cgroup alone" "$(FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/bin/sdrun" runj r7b) $(gone) $(kill -0 "$mine" 2>/dev/null && echo alive || echo gone)" "0 gone alive"
kill "$mine" 2>/dev/null; wait "$mine" 2>/dev/null
echo slow >"$work/rec/mode"
hl r8 "$work/brief.md" --repo "$repo" >/dev/null 2>&1
for _ in $(seq 25); do [[ $(cat "$work/state/headless/r8/pid" 2>/dev/null) =~ ^[0-9]+$ ]] && break; sleep 0.2; done
sleep 0.5; kill -TERM "$(cat "$work/state/headless/r8/pid")"
for _ in $(seq 50); do [[ $(rec r8 .state) == finished ]] && break; sleep 0.2; done
check "a stopped runner still writes its record" "$(rec r8 '[.state, .result] | join(" ")')" "finished stopped"
# On GitHub's runner, where the user's systemd is the job's own; on a person's machine it is their fleet's too.
if [[ -z ${GITHUB_ACTIONS:-}${HEADLESS_SCOPE:-} ]]; then
  echo "  skip the scope's reaper: it runs in CI (HEADLESS_SCOPE=1 runs it here, in the user's own systemd)"
elif (( ${#user_bus[@]} )) && env "${user_bus[@]}" systemd-run --user --scope --quiet true 2>/dev/null; then
  echo ghost >"$work/rec/mode"; rm -f -- "$work/rec/leftover"
  check "in its scope, a leftover with neither session nor variables is stopped" "$(export "${user_bus[@]}"; FLEET_SCOPE=1 runj r9) $(gone) $(rec r9 '.unit | test("^fleet-headless-r9-[0-9]+$")')" "0 gone true"
else
  echo "  skip the scope's reaper: no systemd user manager"
fi
echo ok >"$work/rec/mode"

echo "headless: a spent API credit ends the job and refuses the next (#429)"
# A state folder of its own: a spent credit would refuse the later sections' jobs.
FLEET_STATE=$work/cstate
# The result claude -p wrote when the workspace hit its spend limit, copied from a real stream.jsonl.
real=$here/fixtures/headless-credit-spent-2.1.316.jsonl
line() { jq -c "$1" "$real" >"$work/rec/line"; } # FILTER over the real line
crec() { jq -r "$2" "$FLEET_STATE/headless/$1/job.json"; } # NAME FILTER
d1201=$(date -u -d '2026-12-01 00:00 UTC' +%s)
before=$((d1201 - 3600))
# Not the credit: each goes down the resume path as before.
echo line >"$work/rec/mode"
line '.api_error_status = 429 | .result = "API Error: 429 {\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"message\":\"This request would exceed the rate limit for your organization of 30,000 input tokens per minute.\"}}"'
check "a 429 rate limit is resumed, then stalls" "$(FLEET_HEADLESS_RESUMES=1 runj n1) $(wc -l <"$work/rec/calls") $(crec n1 '[.result, .resumes, (.credit_reset // "none")] | join(" ")')" "1 2 stalled 1 none"
line '.api_error_status = 529 | .result = "API Error: 529 overloaded_error, the request was retried three times and failed."'
check "a 529 overload is resumed, then stalls" "$(FLEET_HEADLESS_RESUMES=1 runj n2) $(wc -l <"$work/rec/calls") $(crec n2 '[.result, .resumes] | join(" ")')" "1 2 stalled 1"
line '.api_error_status = 429'
check "a 429 that names the spend limit is still no spent credit" "$(FLEET_HEADLESS_RESUMES=1 runj n3) $(crec n3 '[.result, .resumes] | join(" ")')" "1 stalled 1"
line '.is_error = false | del(.api_error_status) | .result = "FINAL REPORT: fixed #429; the job now reads You have reached your specified workspace API usage limits as spent."'
check "a report that quotes the message is a success" "$(runj n4) $(wc -l <"$work/rec/calls") $(crec n4 .result)" "0 1 success"
line '.subtype = "error_max_turns" | del(.api_error_status) | .result = "Stopped at max turns while reading: You have reached your specified workspace API usage limits."'
check "an error with no status that quotes the message is no spent credit" "$(runj n6) $(crec n6 '[.result, (.credit_reset // "none")] | join(" ")')" "0 error_max_turns none"
echo ok >"$work/rec/mode"
check "none of them refuses the next job" "$(FLEET_NOW=$before runj n5) $(crec n5 .result)" "0 success"
echo line >"$work/rec/mode"
# The credit.
cp -- "$real" "$work/rec/line"
check "the real 400 ends the job at once, with no resume" "$(runj c1) $(wc -l <"$work/rec/calls")" "1 1"
check "its record: credit-exhausted, the reset the error names, what it spent" "$(crec c1 '[.result, .resumes, .credit_reset, .credit_reset_known, .total_cost_usd] | join(" ")')" "credit-exhausted 0 2026-12-01T00:00:00Z true 0.8287540000000001"
check "the ledger keeps the reset" "$(jq -r 'select(.name == "c1") | [.result, .credit_reset, .credit_reset_known] | join(" ")' "$FLEET_STATE/headless/ledger.jsonl")" "credit-exhausted 2026-12-01T00:00:00Z true"
check "the fleet log warns, with the reset" "$(jq -r 'select(.message == "headless job ended" and .name == "c1") | [.level, .result, .credit_reset] | join(" ")' "$FLEET_STATE/log/fleet.log")" "WARN credit-exhausted 2026-12-01T00:00:00Z"
echo linelate >"$work/rec/mode"
check "a resume that meets it ends there" "$(FLEET_NOW=$d1201 runj c2) $(wc -l <"$work/rec/calls") $(crec c2 '[.result, .resumes, .credit_reset] | join(" ")')" "1 2 credit-exhausted 1 2026-12-01T00:00:00Z"
echo line >"$work/rec/mode"
out=$(FLEET_NOW=$d1201 hl c3 "$work/brief.md" --repo "$repo" --wait 2>/dev/null)
check "--wait says until when" "$out" "c3: exit 0, \$0.8288 of \$10, $(crec c3 .secs)s, credit-exhausted until 2026-12-01T00:00:00Z"
# The reset is unknown: the 1st of the month after the error, 00:00 UTC.
nov17=$(date -u -d '2026-11-17 10:22 UTC' +%s)
i=0
while IFS='|' read -r what t; do
  line ".result = $(jq -n --arg t "$t" '$t')"
  i=$((i + 1)) n="u$i"
  check "$what: the 1st of next month" "$(FLEET_HEADLESS_IGNORE_CREDIT=1 FLEET_NOW=$nov17 runj "$n" </dev/null) $(crec "$n" '[.result, .credit_reset, .credit_reset_known] | join(" ")')" "1 credit-exhausted 2026-12-01T00:00:00Z false"
done <<'EOF'
the organization's limit, with no date|API Error: 400 You have reached your specified API usage limits.
a date that does not exist|API Error: 400 You have reached your specified workspace API usage limits. You will regain access on 2026-13-45 at 00:00 UTC.
no date and time|API Error: 400 You have reached your specified workspace API usage limits. You will regain access soon.
EOF
line '.result = "API Error: 400 You have reached your specified API usage limits."'
check "late in December the 1st of next month is in January" "$(FLEET_NOW=$(date -u -d '2026-12-31 23:59 UTC' +%s) runj u9) $(crec u9 .credit_reset)" "1 2027-01-01T00:00:00Z"
check "the ledger keeps a reset the error did not name as false, not missing" "$(jq -r 'select(.name == "u9") | .credit_reset_known' "$FLEET_STATE/headless/ledger.jsonl")" "false"
rule='taken as the 1st of the month after the error, 00:00 UTC, since it named no reset time'
echo ok >"$work/rec/mode"
out=$(FLEET_NOW=$before hl k1 "$work/brief.md" --repo "$repo" 2>&1); rc=$?
check "an undated reset: the refusal states the rule" "$rc $(has "$out" "until 2027-01-01 00:00 UTC (.*here), $rule: job u9")" "2 yes"
st=$(FLEET_NOW=$before bash "$here/headless.sh" --status)
check "an undated reset: --status states it" "$(has "$(head -n 1 <<<"$st")" "^Credit: spent until 2027-01-01 00:00 UTC (.*here), $rule; job u9") $(grep -c 'u9 .*API credit spent until 2027-01-01T00:00:00Z (no reset in the error)' <<<"$st")" "yes 1"
check "an undated reset: doctor states it" "$(has "$(FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false FLEET_NOW=$before bash "$here/doctor.sh" 2>/dev/null | grep '^warn *auth mode:')" "until 2027-01-01 00:00 UTC (.*here), $rule: the headless credit is spent (job u9")" "yes"
echo line >"$work/rec/mode"
# The next start, while the credit is spent.
cp -- "$real" "$work/rec/line"; FLEET_HEADLESS_IGNORE_CREDIT=1 runj c4 >/dev/null
echo ok >"$work/rec/mode"; rm -f -- "$work/rec/calls"
out=$(FLEET_NOW=$before hl c5 "$work/brief.md" --repo "$repo" --wait 2>&1); rc=$?
check "a job before the reset is refused" "$rc $([[ -e $FLEET_STATE/headless/c5 ]] && echo job || echo none) $([[ -e $work/rec/calls ]] && echo ran || echo never)" "2 none never"
check "it says until when, in UTC and here, and which job hit it" "$(has "$out" "credit is spent until 2026-12-01 00:00 UTC ($(date -d "@$d1201" '+%Y-%m-%d %H:%M %Z') here): job c4 hit the spend limit at ")" "yes"
check "and how to start one once the limit is raised" "$(has "$out" 'FLEET_HEADLESS_IGNORE_CREDIT=1 starts one now')" "yes"
check "the fleet log has the refusal" "$(jq -r 'select(.message == "headless job refused: the API credit is spent" and .name == "c5") | [.name, .credit_reset, .job] | join(" ")' "$FLEET_STATE/log/fleet.log")" "c5 2026-12-01T00:00:00Z c4"
check "--status says the credit is spent" "$(FLEET_NOW=$before bash "$here/headless.sh" --status | head -n 1 | cut -c 1-46) $(FLEET_NOW=$before bash "$here/headless.sh" --status | grep -c 'c4 .*credit-exhausted: API credit spent until 2026-12-01T00:00:00Z')" "Credit: spent until 2026-12-01 00:00 UTC (2026 1"
check "at the reset, jobs start again" "$(FLEET_NOW=$d1201 runj c6) $(wc -l <"$work/rec/calls")" "0 1"
check "and --status no longer says it" "$(FLEET_NOW=$d1201 bash "$here/headless.sh" --status | grep -c '^Credit:')" "0"
# c6's success clears it: append a spent credit again.
cp -- "$real" "$work/rec/line"; echo line >"$work/rec/mode"; runj c7 >/dev/null; echo ok >"$work/rec/mode"
check "FLEET_HEADLESS_IGNORE_CREDIT=1 starts one before the reset" "$(FLEET_NOW=$before FLEET_HEADLESS_IGNORE_CREDIT=1 runj c8) $(crec c8 .result)" "0 success"
check "the override stays out of the job's environment" "$(grep -c '^FLEET_HEADLESS_IGNORE_CREDIT=' "$work/rec/env")" "0"
check "and the log says it skipped a spent credit" "$(jq -r 'select(.message == "headless job started over a spent credit: FLEET_HEADLESS_IGNORE_CREDIT=1" and .name == "c8") | [.level, .name, .credit_reset, .job] | join(" ")' "$FLEET_STATE/log/fleet.log")" "WARN c8 2026-12-01T00:00:00Z c7"
check "and its success clears the record" "$(FLEET_NOW=$before runj c9)" "0"
led=$FLEET_STATE/headless/ledger.jsonl
printf 'not json\n{"name":"c10","result":"credit-exhausted","ended_at":"2026-11-17T10:00:00Z"}\n[1]\n' >>"$led"
out=$(FLEET_NOW=$nov17 hl c11 "$work/brief.md" --repo "$repo" 2>&1); rc=$?
check "a record with no reset holds to the 1st of next month, and says that rule" "$rc $(has "$out" 'until 2026-12-01 00:00 UTC (.*here), taken as the 1st of the month after the error, 00:00 UTC, since it named no reset time: job c10')" "2 yes"
check "past it, jobs start" "$(FLEET_NOW=$d1201 runj c12)" "0"
doccredit() { FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>/dev/null | grep '^[a-zA-Z]* *auth mode:'; }
cp -- "$real" "$work/rec/line"; echo line >"$work/rec/mode"; runj c13 >/dev/null; echo ok >"$work/rec/mode"
out=$(FLEET_NOW=$before doccredit)
check "doctor: the credit is out until the reset, in UTC and here" "$(has "$out" "^warn auth mode: subscription only until 2026-12-01 00:00 UTC ($(date -d "@$d1201" '+%Y-%m-%d %H:%M %Z') here): the headless credit is spent (job c13 hit the API spend limit at ")" "yes"
check "doctor: at the reset, back to subscription + credit" "$(FLEET_NOW=$d1201 doccredit | cut -c1-46)" "ok   auth mode: subscription + headless credit"
rm -f -- "$led"
check "doctor: no ledger, no spent credit" "$(FLEET_NOW=$before doccredit | cut -c1-46)" "ok   auth mode: subscription + headless credit"
# Only a job that started once the record ended can clear it.
printf '%s\n' '{"name":"a1","result":"credit-exhausted","started_at":"2026-11-17T10:20:00Z","ended_at":"2026-11-17T10:26:12Z","credit_reset":"2026-12-01T00:00:00Z","credit_reset_known":true}' \
  '{"name":"b1","result":"success","started_at":"2026-11-17T09:00:00Z","ended_at":"2026-11-17T10:26:20Z"}' >"$led"
check "a success that started before the record ended does not clear it" "$(FLEET_NOW=$before hl o1 "$work/brief.md" --repo "$repo" >/dev/null 2>&1; echo $?)" "2"
printf '%s\n' '{"name":"b2","result":"success","started_at":"2026-11-17T10:30:00Z","ended_at":"2026-11-17T10:40:00Z"}' >>"$led"
check "one that started after it does" "$(FLEET_NOW=$before runj o2)" "0"
# A record with neither reset nor end to read blocks nothing, and says so.
for e in missing garbled; do
  if [[ $e == missing ]]; then j='{"name":"x1","result":"credit-exhausted"}'; else j='{"name":"x1","result":"credit-exhausted","ended_at":"Tuesday night"}'; fi
  printf '%s\n' "$j" >"$led"
  st=$(FLEET_NOW=$before bash "$here/headless.sh" --status | head -n 1)
  check "no reset, $e end: --status says it blocks nothing" "$(has "$st" '^Credit: job x1 ended credit-exhausted, but its record has no reset or end time to read .*, so it blocks nothing')" "yes"
  check "no reset, $e end: doctor warns it blocks nothing" "$(FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false FLEET_NOW=$before bash "$here/doctor.sh" 2>/dev/null | grep -c '^warn headless credit: job x1 ended credit-exhausted, .*so it blocks nothing')" "1"
  check "no reset, $e end: a job starts, and the log says why" "$(FLEET_NOW=$before runj "x-$e") $(jq -r --arg n "x-$e" 'select(.name == $n and (.message | startswith("headless: a credit-exhausted record has no reset"))) | .job' "$FLEET_STATE/log/fleet.log")" "0 x1"
  check "no reset, $e end: that job's success clears it" "$(FLEET_NOW=$before bash "$here/headless.sh" --status | grep -c '^Credit:')" "0"
done
# A stop mid-run that still ends on the credit's error reads credit-exhausted.
rm -f -- "$led" "$work/rec/stdin"; cp -- "$real" "$work/rec/line"; echo termline >"$work/rec/mode"
hl s1 "$work/brief.md" --repo "$repo" >/dev/null 2>&1
for _ in $(seq 25); do [[ $(cat "$FLEET_STATE/headless/s1/pid" 2>/dev/null) =~ ^[0-9]+$ && -e $work/rec/stdin ]] && break; sleep 0.2; done
sleep 0.5; kill -TERM "$(cat "$FLEET_STATE/headless/s1/pid")"
for _ in $(seq 50); do [[ $(crec s1 .state) == finished ]] && break; sleep 0.2; done
check "a stopped run that ended on the spend limit records it" "$(crec s1 '[.state, .result, .credit_reset] | join(" ")')" "finished credit-exhausted 2026-12-01T00:00:00Z"
echo ok >"$work/rec/mode"
FLEET_STATE=$work/state

echo "reading another process's /proc quietly (#429)"
if [[ $(id -u) != 0 && -e /proc/1/environ && ! -r /proc/1/environ ]]; then
  # shellcheck source=fleet/lib.sh
  check "an environment it cannot read fails, saying nothing" "$( (. "$here/lib.sh"; proc_env 1 >/dev/null; echo "rc=$?") 2>&1)" "rc=1"
else
  echo "  skip: /proc/1/environ is readable here"
fi
mkdir -p "$work/fproc/4242"; printf 'A=1\0B=2\0' >"$work/fproc/4242/environ"
# shellcheck source=fleet/lib.sh
check "it reads FLEET_PROC's folder when set" "$( (. "$here/lib.sh"; FLEET_PROC=$work/fproc proc_env 4242 | tr '\n' ' ') 2>&1)" "A=1 B=2 "
# shellcheck source=fleet/lib.sh
check "nor one that is gone" "$( (. "$here/lib.sh"; proc_env 999999999 >/dev/null; echo "rc=$?") 2>&1)" "rc=1"
# The shape that printed "Permission denied" per process: the input opened
# before 2>/dev/null takes effect.
check "no /proc read opens its input before silencing errors" "$(grep -nE '<"[^"]*(/proc|proc_root|FLEET_PROC)[^"]*" 2>/dev/null' "$here"/*.sh "$here/fleet" "$here"/../hooks/*.sh | grep -v '^[^:]*test_' || true)" ""

echo "launch: interactive sessions never get a key (#260)"
cat >"$work/bin/launcher" <<'EOF'
#!/usr/bin/env bash
printf '%s' "$KLEPSYDRA_CLAUDE" >"$REC/launch-cmd"
EOF
cat >"$work/bin/envdump" <<'EOF'
#!/usr/bin/env bash
env | sort >"$REC/launch-env"
EOF
chmod +x "$work/bin/launcher" "$work/bin/envdump"
launch() { FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" FLEET_DIR="$work" bash "$here/launch.sh" "$@" "$work/brief.md" 2>/dev/null; }
rm -f -- "$work/rec/launch-cmd"
ANTHROPIC_API_KEY=sk-bad ANTHROPIC_AUTH_TOKEN=tok ANTHROPIC_PROFILE=ldqis FLEET_CLAUDE="$work/bin/envdump" launch w1 >/dev/null
# The pane inherits the tmux server's environment, which may carry them too.
ANTHROPIC_API_KEY=sk-bad ANTHROPIC_AUTH_TOKEN=tok ANTHROPIC_PROFILE=ldqis bash -c "$(cat "$work/rec/launch-cmd")" </dev/null
check "the launched command drops every key, token and profile" "$(grep -cE '^ANTHROPIC_(API_KEY|AUTH_TOKEN|PROFILE)=' "$work/rec/launch-env")" "0"
check "and still starts claude" "$(grep -c '^KLEPSYDRA_AGENT=w1$' "$work/rec/launch-env")" "1"
rm -f -- "$work/rec/launch-cmd"
out=$(FLEET_ACCOUNT="$work/api" launch w2); rc=$?
check "a config folder with an API key helper is refused" "$rc $(has "$out" 'launch refused')" "2 yes"
check "and nothing was launched" "$([[ -e $work/rec/launch-cmd ]] && echo launched || echo none)" "none"
printf '{"env": {"ANTHROPIC_API_KEY": "sk"}}\n' >"$work/keyed.json"
check "worker settings with a key are refused" "$(FLEET_SETTINGS="$work/keyed.json" launch w3 >/dev/null; echo $?)" "2"
check "--settings FILE with a key is refused" "$(FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" bash "$here/launch.sh" w4 "$work/brief.md" --settings "$work/api/settings.json" >/dev/null 2>&1; echo $?)" "2"
check "--settings=JSON with a helper is refused" "$(FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" bash "$here/launch.sh" w5 "$work/brief.md" '--settings={"apiKeyHelper":"x"}' >/dev/null 2>&1; echo $?)" "2"
mkdir -p "$work/.claude"
printf '{"apiKeyHelper": "x"}\n' >"$work/.claude/settings.local.json"
check "a keyed project setting in the session's folder is refused" "$(launch w6 >/dev/null; echo $?)" "2"
rm -f -- "$work/.claude/settings.local.json"
cp "$work/keyed.json" "$work/.claude/rel.json"
check "a relative --settings is read from the session's folder" "$(cd "$work/home" && FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" FLEET_DIR="$work" bash "$here/launch.sh" w7 "$work/brief.md" --settings .claude/rel.json >/dev/null 2>&1; echo $?)" "2"
launch_all() { FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/bin/launcher" bash "$here/launch.sh" "$1" "$work/brief.md" "${@:2}"; }
keylog=$work/keys.log
json='{"env":{"ANTHROPIC_API_KEY":"made-up-0123456789"}}'
out=$(export FLEET_LOG=$keylog
  { FLEET_SETTINGS=$json launch_all w8; launch_all w8 "--settings=$json"; launch_all w8 --settings "$json"; } 2>&1)
check "a key given inline is shown neither on the screen nor in the log, which name the refusal" \
  "$(grep -c 'made-up' <<<"$out") $(grep -c 'made-up' "$keylog") $(grep -c "^launch refused: .*JSON, ${#json} characters" <<<"$out") $(jq -r 'select(.event == "fleet.launch.refused") | .settings' "$keylog" | sort | uniq -c | xargs)" \
  "0 0 3 3 JSON, ${#json} characters"
check "and none of them launched" "$([[ -e $work/rec/launch-cmd ]] && echo launched || echo none)" "none"

echo "doctor: the auth mode"
doc() { FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>/dev/null | grep '^[a-zA-Z]* *auth mode:'; }
check "subscription + headless credit" "$(doc | cut -c1-46)" "ok   auth mode: subscription + headless credit"
check "doctor prints no token" "$(FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>&1 | grep -c SECRET)" "0"
echo hang >"$work/rec/ant-mode"
check "doctor: ant that does not answer is a timeout, not a missing login" "$(FLEET_ANT_TIMEOUT=1 doc | grep -c '^warn auth mode: subscription only for now: ant did not answer')" "1"
echo early >"$work/rec/ant-mode"
check "doctor: a failed early refresh still has a valid token" "$(doc | cut -c1-46)" "ok   auth mode: subscription + headless credit"
rm -f "$work/rec/ant-mode"
touch "$work/rec/ant-out"
check "no ant login: subscription only, with the fix" "$(doc | grep -c '^warn auth mode: subscription only: .*ant --profile ldqis auth login')" "1"
check "no helper configured: subscription only" "$(FLEET_HEADLESS_CONFIG="$work/none" doc)" "ok   auth mode: subscription only (no headless credit configured in $work/none)"
check "a keyed interactive folder fails" "$(FLEET_ACCOUNTS="$work/sub $work/api" doc | cut -c1-15)" "FAIL auth mode:"

check "a keyed worker settings file fails" "$(FLEET_SETTINGS="$work/keyed.json" doc | cut -c1-15)" "FAIL auth mode:"

echo "the headless folder keeps ~/.claude's rules (#1255)"
m=$work/main h=$work/hl
hsync() { FLEET_DEFAULT_CONFIG="$m" FLEET_HEADLESS_CONFIG="$h" bash "$here/accounts-sync.sh" --headless "$@"; }
# A main folder whose deny list is A B C, and a headless one with a key helper, rules of its own and an old CLAUDE.md.
folders() {
  rm -rf -- "${m:?}" "${h:?}"; mkdir -p "$m" "$h"
  printf 'new rules\n' >"$m/CLAUDE.md"; printf 'old rules\n' >"$h/CLAUDE.md"
  printf '{"permissions": {"deny": ["A", "B", "C"], "defaultMode": "x"}, "model": "m"}\n' >"$m/settings.json"
  printf '{"zeta": 1, "apiKeyHelper": "print-SECRET", "permissions": {"deny": ["own", "B"], "allow": ["w"]}, "env": {"E": "1"}}\n' >"$h/settings.json"
  printf 'login' >"$h/.credentials.json"; printf '{"oauthAccount": 1}' >"$h/.claude.json"
}
tree() { (cd "$1" && find . -printf '%p %y %l %T@\n' | sort; find . -type f -exec sha256sum {} + | sort); } # every name, link, time and content

rm -rf -- "${h:?}"; mkdir -p "$m"
check "no headless folder: nothing said, nothing made" "$(hsync 2>&1; echo $?)$(hsync --check 2>&1; echo $?) $([[ -e $h ]] && echo made)" "00 "
folders; before=$(tree "$h")
out=$(hsync --check 2>&1); rc=$?
check "--check names both differences and writes nothing" "$rc $([[ $(tree "$h") == "$before" ]] && echo same) $out" \
  "1 same differs: $h/CLAUDE.md is not a link to $m/CLAUDE.md
differs: $h/settings.json lacks 2 of $m/settings.json's deny rules"
out=$(hsync 2>&1); rc=$?
kept=("$h"/CLAUDE.md.*)
check "a sync links CLAUDE.md, and the file that stood there is kept beside it, said by name" \
  "$rc $(readlink "$h/CLAUDE.md") ${#kept[@]} $(cat "${kept[0]}") $(grep -cxF "kept the old $h/CLAUDE.md as ${kept[0]}" <<<"$out")" "0 $m/CLAUDE.md 1 old rules 1"
check "the missing deny rules go last; the folder's own keep their order, and every other setting stays" \
  "$(jq -c . "$h/settings.json")" '{"zeta":1,"apiKeyHelper":"print-SECRET","permissions":{"deny":["own","B","A","C"],"allow":["w"]},"env":{"E":"1"}}'
check "it says how many, and shows no setting" "$(grep -c "^added 2 deny rules of $m/settings.json to $h/settings.json$" <<<"$out") $(grep -c SECRET <<<"$out")" "1 0"
check "the login, plugins, skills and the rest of the folder are left alone" \
  "$(cat "$h/.credentials.json" "$h/.claude.json") $(find "$h" -mindepth 1 -maxdepth 1 ! -name 'CLAUDE.md*' -printf '%f\n' | sort | xargs)" 'login{"oauthAccount": 1} .claude.json .credentials.json settings.json'
before=$(tree "$h"); out=$(hsync 2>&1); rc=$?
check "a second sync changes nothing, and --check is clean" "$rc $([[ $(tree "$h") == "$before" ]] && echo same) $(hsync --check 2>&1; echo $?)" "0 same 0"

ln -sfn "$h" "$work/other"; rm -f -- "$h/CLAUDE.md"; mkdir -p "$work/via"; ln -sfn "$m/CLAUDE.md" "$work/via/CLAUDE.md"; ln -s "$work/via/CLAUDE.md" "$h/CLAUDE.md"
check "a link that reaches the main file through another folder is in step" "$(hsync --check; echo $?) $(hsync >/dev/null; readlink "$h/CLAUDE.md")" "0 $work/via/CLAUDE.md"
folders; rm -f -- "$m/CLAUDE.md"; ln -s "$h/CLAUDE.md" "$m/CLAUDE.md"
check "a main CLAUDE.md that links to the headless one is not turned into a loop" "$(hsync >/dev/null; echo $?) $(cat "$m/CLAUDE.md") $(stat -c %F "$h/CLAUDE.md")" "0 old rules regular file"
folders; ln -sfn /elsewhere "$h/CLAUDE.md"; hsync >/dev/null; kept=("$h"/CLAUDE.md.*)
check "a link to elsewhere is kept too" "$(readlink "$h/CLAUDE.md") $(readlink "${kept[0]}")" "$m/CLAUDE.md /elsewhere"
folders; rm -f -- "$m/CLAUDE.md" "$m/settings.json"; before=$(tree "$h")
check "a main folder with neither file asks for nothing" "$(hsync >/dev/null; echo $?) $([[ $(tree "$h") == "$before" ]] && echo same)" "0 same"
folders; rm -f -- "$h/settings.json"; hsync >/dev/null
check "a folder with no settings yet gets the rules alone, readable by its owner only" "$(jq -c . "$h/settings.json") $(stat -c %a "$h/settings.json")" '{"permissions":{"deny":["A","B","C"]}} 600'
folders; mv "$h/settings.json" "$work/dot.json"; chmod 640 "$work/dot.json"; ln -s "$work/dot.json" "$h/settings.json"; hsync >/dev/null
check "settings that are a link stay one, with their mode" "$(readlink "$h/settings.json") $(stat -c %a "$work/dot.json") $(jq -c .permissions.deny "$work/dot.json")" "$work/dot.json 640 [\"own\",\"B\",\"A\",\"C\"]"
folders; mv "$h/settings.json" "$m/api.json"; ln -s "$m/api.json" "$h/settings.json"; before=$(tree "$m"); out=$(hsync 2>&1); rc=$?
check "settings that are a link into the main folder are not written there, and said" "$rc $([[ $(tree "$m") == "$before" ]] && echo same) $(grep -c "it links into $m; $h/settings.json is left as it is" <<<"$out") $(grep -c SECRET <<<"$out") $(hsync --check | grep -c "^differs: $h/settings.json cannot be compared: it links into $m")" "1 same 1 0 1"
folders; ln -sfn "$m/settings.json" "$h/settings.json"; before=$(tree "$m")
check "settings that are the main ones by a link are in step" "$(hsync >/dev/null; echo $?) $([[ $(tree "$m") == "$before" ]] && echo same) $(hsync --check; echo $?)" "0 same 0"
for v in '{"apiKeyHelper": "print-SECRET"' '' '[]' '{"permissions": "SECRET"}' '{"permissions": {"deny": "SECRET"}}' '{} {}'; do
  folders; printf '%s' "$v" >"$h/settings.json"; out=$(hsync 2>&1); rc=$?
  check "headless settings it cannot add to are left as they are, said without showing them: ${v:-an empty file}" \
    "$rc $([[ $(cat "$h/settings.json") == "$v" ]] && echo same) $(grep -c "$h/settings.json" <<<"$out") $(grep -c SECRET <<<"$out") $(hsync --check | grep -c '^differs: .*settings.json cannot be compared')" "1 same 1 0 1"
done
# A ! rule opens paths that the rules before it close, so one put last would open what the folder's own rules refuse.
folders; printf '{"permissions": {"deny": ["Read(sample.env)", "Read(!sample.env)", "Edit(!x)", "Read( !y)", "Read(/keys/**)", "Edit(/y)", "Cd(/z)", "Read(//etc/k)", "Bash(/bin/x)", "Bash(!x)"]}}' >"$m/settings.json"
printf '{"permissions": {"deny": ["Read(*.env)"]}}' >"$h/settings.json"; out=$(hsync 2>&1); rc=$?
check "a rule that opens a path is left out and said; one about the main folder's own files still names them" \
  "$rc $(jq -c .permissions.deny "$h/settings.json") $(grep -c "^left out 3 deny rules of $m/settings.json that open a path (!)" <<<"$out")" \
  "0 [\"Read(*.env)\",\"Read(sample.env)\",\"Read(/$m/keys/**)\",\"Edit(/$m/y)\",\"Cd(/$m/z)\",\"Read(//etc/k)\",\"Bash(/bin/x)\",\"Bash(!x)\"] 1"
before=$(tree "$h")
check "and such a rule is no difference: --check is clean, and a second sync changes nothing" "$(hsync --check; echo $?) $(hsync >/dev/null 2>&1; echo $?) $([[ $(tree "$h") == "$before" ]] && echo same)" "0 0 same"
# In one list a ! rule reaches only the rules before it, so a main rule counts as there only after the folder's last one.
for v in '["Read(*.env)","Read(!prod.env)"]' '["Read(!prod.env)"]' '["Read(!prod.env)","Read(*.env)"]' '["Read(*.env)","Read(!prod.env)","Read(*.env)"]' '["Read(!x)","Read(*.env)","Read(!prod.env)"]'; do
  folders; printf '{"permissions": {"deny": ["Read(*.env)", "B"]}}' >"$m/settings.json"; printf '{"permissions": {"deny": %s}}' "$v" >"$h/settings.json"
  hsync --check >/dev/null; rc=$?; hsync >/dev/null 2>&1; before=$(tree "$h"); hsync >/dev/null 2>&1
  check "what the main folder refuses, the folder's own ! rule does not open: $v" \
    "$rc $(jq -c '.permissions.deny | [(rindex("Read(*.env)") > rindex("Read(!prod.env)")), (rindex("B") != null)]' "$h/settings.json") $(jq -c --argjson v "$v" '.permissions.deny[:($v | length)] == $v' "$h/settings.json") $([[ $(tree "$h") == "$before" ]] && echo settled) $(hsync --check; echo $?)" \
    "1 [true,true] true settled 0"
done
folders; printf '{"permissions": {"deny": ["Read(/k)"]}}' >"$work/one.json"; ln -sfn "$work/one.json" "$m/settings.json"; ln -sfn "$work/one.json" "$h/settings.json"; before=$(cat "$work/one.json")
check "one settings file behind both folders is in step, and is not written" "$(hsync >/dev/null; echo $?) $([[ $(cat "$work/one.json") == "$before" ]] && echo same) $(hsync --check; echo $?)" "0 same 0"
folders; printf '{} {}' >"$m/settings.json"
check "main settings that hold two documents are the file named" "$(hsync 2>&1 | grep -c "the deny rules of $m/settings.json cannot be read")" "1"
for v in '{"permissions"' '{"permissions": {"deny": "A"}}'; do
  folders; printf '%s' "$v" >"$m/settings.json"; before=$(cat "$h/settings.json")
  check "main settings whose rules cannot be read fail the sync and change none: $v" "$(hsync >/dev/null 2>&1; echo $?) $([[ $(cat "$h/settings.json") == "$before" ]] && echo same) $(hsync --check >/dev/null; echo $?)" "1 same 1"
done
folders; chmod a-w "$h"
check "a folder it cannot write to fails the sync, with its files as they were" "$(hsync >/dev/null 2>&1; echo $?) $(cat "$h/CLAUDE.md") $(jq -c .permissions.deny "$h/settings.json")" '1 old rules ["own","B"]'
chmod u+w "$h"
folders; before=$(tree "$m")
check "the main folder as the headless one: nothing to do, nothing changed" "$(FLEET_DEFAULT_CONFIG="$m" FLEET_HEADLESS_CONFIG="$m" bash "$here/accounts-sync.sh" --headless 2>&1; echo $?) $([[ $(tree "$m") == "$before" ]] && echo same)" "0 same"
mkdir -p "$m/in"
check "a headless folder inside the main one is refused, and one named that is not there" "$(hsync "$m/in" >/dev/null 2>&1; echo $?) $(hsync "$work/none" >/dev/null 2>&1; echo $?) $([[ -e $work/none ]] && echo made)" "2 2 "
folders; mkdir -p "$work/hl2"; hsync "$work/hl2" >/dev/null
check "another headless folder is synced by name, and only it" "$(readlink "$work/hl2/CLAUDE.md") $(cat "$h/CLAUDE.md")" "$m/CLAUDE.md old rules"

echo "fleet install and fleet doctor on the headless folder (#1255)"
hinstall() { FLEET_DEFAULT_CONFIG="$m" FLEET_HEADLESS_CONFIG="$h" FLEET_HOOK_DIR="$work/hooks" FLEET_LIVE_CONF=0 GEMINI_CONFIG_DIR="$work/no/gemini" FLEET_COPILOT_HOOKS="$work/no/copilot/hooks" \
  bash "$here/install.sh" --hooks --force "$@" 2>&1; }
folders; before=$(tree "$h"); out=$(hinstall --dry-run)
check "install --hooks --dry-run says what it would mend and writes nothing" "$(grep -c "^would mend: $h/" <<<"$out") $([[ $(tree "$h") == "$before" ]] && echo same)" "2 same"
out=$(hinstall); rc=$?
check "install --hooks brings the folder in step and says what it kept" "$rc $(readlink "$h/CLAUDE.md") $(jq -c .permissions.deny "$h/settings.json") $(grep -c "^kept the old $h/CLAUDE.md as " <<<"$out")" "0 $m/CLAUDE.md [\"own\",\"B\",\"A\",\"C\"] 1"
folders; printf '{' >"$h/settings.json"
check "a dry run does not promise to mend settings it cannot" "$(hinstall --dry-run | grep -c -e "^would mend: .*settings.json" -e "^cannot mend: $h/settings.json cannot be compared") $(hinstall --dry-run | grep -c "^cannot mend: ")" "1 1"
check "settings it cannot mend are a warning, and the install goes on" "$(hinstall >/dev/null; echo $?) $(hinstall | grep -c 'WARN.*headless')" "0 1"
rm -rf -- "${h:?}"
check "install on a PC with no headless folder says nothing of one" "$(hinstall | grep -c -e "$h" -e "headless config") $([[ -e $h ]] && echo made)" "0 "
hdoc() { FLEET_DEFAULT_CONFIG="$m" FLEET_HEADLESS_CONFIG="${1:-$h}" FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>/dev/null | grep '^[a-zA-Z]* *headless folder'; }
check "doctor with no headless folder has no line for it" "$(hdoc)" ""
folders
check "doctor names each difference and the command that mends it" "$(hdoc)" \
  "FAIL headless folder $h: $h/CLAUDE.md is not a link to $m/CLAUDE.md; $h/settings.json lacks 2 of $m/settings.json's deny rules: fleet accounts sync --headless"
FLEET_DEFAULT_CONFIG="$m" FLEET_HEADLESS_CONFIG="$h" bash "$here/fleet" accounts sync --headless >/dev/null 2>&1
check "and that command mends it" "$(hdoc)" "ok   headless folder $h: it lacks nothing of $m's CLAUDE.md and deny rules"
check "doctor with the main folder as the headless one has no line for it" "$(hdoc "$m")" ""
check "a folder the sync will not run on is said to be that, not a difference of nothing" "$(mkdir -p "$m/in"; hdoc "$m/in")" \
  "FAIL headless folder $m/in: it cannot be compared, and the sync says why: fleet accounts sync --headless"
rm -rf -- "${h:?}" "${m:?}" "$work/hl2" "$work/other" "$work/via" "$work/hooks" "$work/dot.json"

echo "doctor: the heavy lock's holder (#260, 11-13)"
lock=$work/heavy.lock
# The stand-in holders run until they are ended, or this suite is (--pid, cleanup): one that slept
# 30 s was gone before the third doctor on a busy machine, which takes 6 s a run (#913).
stay=(tail "--pid=$$" -f /dev/null)
doclock() { FLEET_HEAVY_LOCK="$lock" FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>/dev/null | grep '^[a-zA-Z]* *heavy lock:'; }
held() { for _ in $(seq 50); do flock -n "$lock" true || return 0; sleep 0.1; done; } # wait until it is taken
check "no lock file: free" "$(doclock)" "ok   heavy lock: free"
: >"$lock"; chmod 000 "$lock"
check "a lock file it cannot open is said, not read as held" "$(doclock | grep -c '^warn heavy lock: could not try ')" "1"
rm -f -- "$lock"
: >"$lock"
check "an untaken lock: free" "$(doclock)" "ok   heavy lock: free"
flock -o "$lock" "${stay[@]}" & h=$!; held
out=$(doclock)
# doctor cuts a command at 80 characters, which a long TMPDIR reaches.
cmd="flock -o $lock ${stay[*]}"; cmd=${cmd:0:80}
check "a per-command holder is named, with its age and scope" "$(has "$out" "^ok   heavy lock: held by pid $h (${cmd% }), [0-9]* s, [^,]*")" "yes"
flock -o -w 600 "$lock" true & w=$!; sleep 0.3
check "a run queued on it is counted, not named a holder" "$(doclock | grep -o '; 1 queued$') $(has "$(doclock)" "pid $w ")" "; 1 queued no"
kill "$h" "$w" 2>/dev/null; wait "$h" "$w" 2>/dev/null
# heavy.sh's shape: a flock(1) on an inherited file takes it and exits, so
# /proc/locks hides the lock; and a second one queues through its own flock.
# shellcheck disable=SC2016 # the inner shells' own code
bash -c 'exec 9>>"$1"; flock 9; exec tail "--pid=$2" -f /dev/null' _ "$lock" "$$" & h=$!; held
# shellcheck disable=SC2016
bash -c 'exec 9>>"$1"; flock -w 600 9; true' _ "$lock" & w=$!; sleep 0.3
out=$(doclock)
check "a lock whose taker exited still reads held, by the shell that holds it" "$(has "$out" "^ok   heavy lock: held by pid $h (${stay[*]})")" "yes"
check "a run queued through a child flock is neither holder nor free" "$(has "$out" "pid $w ") $(grep -o '; 1 queued$' <<<"$out")" "no ; 1 queued"
kill "$h" "$w" 2>/dev/null; wait "$h" "$w" 2>/dev/null
# A real shape: the lock wrapped around a sleep, held across commands.
flock "$lock" -c "exec sleep 600" & h=$!; held
s=""; for _ in $(seq 20); do s=$(pgrep -P "$h" -x sleep) && break; sleep 0.1; done
out=$(doclock)
check "a bare sleep holding it warns, naming the pid to stop" "$(cut -c1-37 <<<"$out") $(has "$out" "pid $s is a bare sleep (sleep 600, [0-9]* s[^)]*): kill $s")" "warn heavy lock: held for nobody: pid yes"
kill "$s" "$h" 2>/dev/null; wait "$h" 2>/dev/null
mkdir -p "$work/state/headless/oldjob"
echo '{"name":"oldjob","state":"finished"}' >"$work/state/headless/oldjob/job.json"
KLEPSYDRA_HEADLESS=1 KLEPSYDRA_AGENT=oldjob flock -o "$lock" "${stay[@]}" & h=$!; held
check "a holder whose headless job has ended warns" "$(has "$(doclock)" "^warn heavy lock: held for nobody: pid $h outlived its job oldjob (finished; ")" "yes"
echo '{"name":"oldjob","state":"running"}' >"$work/state/headless/oldjob/job.json"; echo "$$" >"$work/state/headless/oldjob/pid"
check "one whose job still runs is named with its job" "$(has "$(doclock)" "^ok   heavy lock: held by pid $h .*, job oldjob$")" "yes"
kill "$h" 2>/dev/null; wait "$h" 2>/dev/null

echo "doctor: the heavy pool (#423)"
plog=$work/heavy-runs.tsv
docpool() { FLEET_HEAVY_LOCK="$lock" FLEET_HEAVY_LOG="$plog" FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_CPUS=8 FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false bash "$here/doctor.sh" 2>/dev/null | grep '^[a-zA-Z]* *heavy pool:'; }
check "an idle pool: its size, no one in line, no log yet" "$(has "$(docpool)" '^ok   heavy pool: [0-9]* slots .*; 0 in line; last 24 h: no run')" "yes"
now=$EPOCHSECONDS
printf '%s\t2\t0\t60\t300\t30\t0\t-\tklepsydra: a\n%s\t2\t600\t60\t300\t30\t0\tmemory\tklepsydra: b\n%s\t1\t9000\t60\t300\t30\t0\tslots\tklepsydra: old\n' \
  "$now" "$now" $((now - 90000)) >"$plog"
check "the last 24 hours of waits, from the run log" "$(has "$(docpool)" 'last 24 h: 2 runs, 1 waited 10 min in all [(]longest 10 min, for memory[)]$')" "yes"
mkdir -p "$lock.d"; : >"$lock.2"
FLEET_HEAVY_SLOTS=2 FLEET_HEAVY_CPUS=8 FLEET_HEAVY_LOCK="$lock" FLEET_HEAVY_LOG="$plog" FLEET_HEAVY_CGROUP=/none bash "$here/heavy.sh" "${stay[@]}" 2>/dev/null & h=$!
for _ in $(seq 50); do [[ -s $lock.d/run.2 ]] && break; sleep 0.1; done
printf '%s 0 x\n' $((EPOCHSECONDS + 60)) >"$lock.d/w.$(( (EPOCHSECONDS - 3700) * 1000000 )).$$"
printf '%s 0 x\n' $((EPOCHSECONDS - 1)) >"$lock.d/w.$(( (EPOCHSECONDS - 7400) * 1000000 )).$$"
myns=$(readlink /proc/self/ns/pid); myns=${myns//[!0-9]/}
printf '%s %s x\n' $((EPOCHSECONDS + 60)) "$myns" >"$lock.d/w.$(( (EPOCHSECONDS - 7400) * 1000000 )).999999999"
printf '%s 1 x\n' $((EPOCHSECONDS + 60)) >"$lock.d/w.$(( (EPOCHSECONDS - 60) * 1000000 )).999999998"
out=$(docpool)
check "a pool slot's holder is named with its target, age and memory" "$(has "$out" "slot 2 pid $h ([^:]*: ${stay[*]}, [0-9]* min, [0-9]* of ~[0-9]* MiB)")" "yes"
check "a waiter in line past an hour warns; an expired ticket, or a dead pid's here, is not in line; one from another pid namespace is" "$(has "$out" '^warn heavy pool: .*; 2 in line [(]first waiting 61 min[)]')" "yes"
rm -f -- "$lock.d/w."*
check "a running pool warns on nothing" "$(has "$(docpool)" '^ok   heavy pool: ')" "yes"
kill -STOP "$h"
for _ in $(seq 100); do st=$(cat "/proc/$h/stat") st=${st##*) }; [[ ${st:0:1} == T ]] && break; sleep 0.1; done # it stops when it next runs
check "a stopped holder of a pool slot warns, naming the pid to continue or stop" "$(has "$(docpool)" "^warn heavy pool: [^;]*; pid $h holds ${lock##*/}.2 stopped: kill -CONT $h or kill $h; ")" "yes"
kill -CONT "$h"
kill "$h" 2>/dev/null; wait "$h" 2>/dev/null

echo "the tray's launcher drops the same variables as launch.sh"
# The list itself, and that both hold the same one, is test_worker_env.py's.
# shellcheck disable=SC2016 # literal names, as the script spells them
check "klepsydra-launch.sh starts claude without them" "$(grep -cF 'cmd="env ${NO_KEY_ENV}$cmd"' "$here/../hooks/klepsydra-launch.sh")" "1"

check "both hold the same settings filter" "$(grep -cF "key_jq='$(bash -c ". '$here/lib.sh' && printf %s \"\$KEY_JQ\"")'" "$here/../hooks/klepsydra-launch.sh")" "1"
mkdir -p "$work/tray/.claude"
printf '{"apiKeyHelper": "x"}\n' >"$work/tray/.claude/settings.local.json"
out=$(KLEPSYDRA_WT="$work/no-wt" KLEPSYDRA_CLAUDE=true KLEPSYDRA_TMUX_SOCKET="hl-tray-$$" bash "$here/../hooks/klepsydra-launch.sh" new "$work/tray" 2>&1); rc=$?
check "the tray refuses a folder whose settings set a key" "$rc $(has "$out" 'Not started: .*settings.local.json')" "1 yes"
check "and started no tmux server" "$(tmux -L "hl-tray-$$" ls >/dev/null 2>&1 && echo started || echo none)" "none"
out=$(KLEPSYDRA_WT="$work/no-wt" CLAUDE_CONFIG_DIR="$work/api" KLEPSYDRA_CLAUDE=true KLEPSYDRA_TMUX_SOCKET="hl-tray-$$" bash "$here/../hooks/klepsydra-launch.sh" new "$work/home" 2>&1)
check "the tray refuses a session on a keyed config folder" "$(has "$out" "Not started: $work/api/settings.json")" "yes"
out=$(WSL_DISTRO_NAME=Test KLEPSYDRA_BACKGROUND=1 KLEPSYDRA_WT="$work/no-wt" CLAUDE_CONFIG_DIR="$work/api" KLEPSYDRA_CLAUDE=true KLEPSYDRA_TMUX_SOCKET="hl-tray-$$" bash "$here/../hooks/klepsydra-launch.sh" new "$work/home" 2>&1)
check "a fleet launch from a keyed caller is not judged by the caller's folder" "$(has "$out" 'Not started') $(has "$out" 'wt.exe was not found')" "no yes"

echo "headless: a slow runner loses the start to a starter that gave up"
# shellcheck disable=SC2016 # the stub's own code
printf '%s\n' '#!/usr/bin/env bash' 'sleep 2' 'while (( $# )) && [[ $1 != bash ]]; do shift; done' 'exec "$@"' >"$work/bin/sdslow"
chmod +x "$work/bin/sdslow"
echo ok >"$work/rec/mode"; rm -f -- "$work/rec/argv" "$work/rec/ant-out"
out=$(FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/bin/sdslow" FLEET_HEADLESS_START_WAIT=1 hl job7 "$work/brief.md" --repo "$repo" 2>&1); rc=$?
sleep 3
check "the starter says it failed, and claude never ran" "$rc $([[ -e $work/rec/argv ]] && echo ran || echo never)" "1 never"
check "the record stays failed, and status lists it" "$(jq -r .state "$work/state/headless/job7/job.json") $(bash "$here/headless.sh" --status | grep -c 'job7 .*runner did not start')" "failed 1"

echo "fleet headless --help (#554)"
check "--help prints both usage lines and exits 0" "$(bash "$here/headless.sh" --help; echo "rc $?")" "usage: fleet headless NAME BRIEF [--budget USD] [--model MODEL] [--repo DIR] [--wait]
usage: fleet headless --status
rc 0"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
