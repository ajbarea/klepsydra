#!/usr/bin/env bash
# Fixture-driven tests for the fleet hook. Run: bash hooks/test_fleet.sh
set -uo pipefail
# A fleet session runs with its own of these; no test may inherit them.
unset KERYX_VOICE KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS

here=$(cd "$(dirname "$0")" && pwd)
hook="$here/klepsydra-fleet.sh"
fixtures="$here/fixtures"
work=$(mktemp -d)
real_home=$HOME
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" KERYX_SRC || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf "$work"' EXIT

# Every test runs with a tmux that only logs its calls, so no run can touch a real server.
stub="$work/stubbin"
mkdir -p "$stub"
# $work/tmux.mode: "fail" exits 1; "hang" sleeps past the hook's timeout, and
# writes tmux.outlived if it was waited out; "hold" hangs, whatever the hook's
# timeout, from writing tmux.held until that timeout has come (tmux.termed)
# and tmux.release is there, or a minute, then writes tmux.over; else it succeeds.
# shellcheck disable=SC2016 # the stub script expands its own variables
# capture-pane prints $work/screen, or, while $work/screens lists any, the next
# of them in turn (the last one stays): each line is a screen file and,
# optionally, a script run before it is shown; a line GONE fails the capture,
# as a closed pane does, so a watcher ends after a known number of looks
# (a 1 s limit gave it anywhere from 0 to 1 s). setsid only
# logs, so no test starts a real watcher.
cat >"$stub/tmux" <<STUB
#!/bin/sh
echo "\$*" >>"$work/tmux.log"
case \$(cat "$work/tmux.mode" 2>/dev/null) in
  fail) exit 1;;
  hang) sleep 30; echo >"$work/tmux.outlived"; exit;;
  hold) trap 'echo >"$work/tmux.termed"' TERM; echo >"$work/tmux.held"; i=0
    while { [ ! -e "$work/tmux.release" ] || [ ! -e "$work/tmux.termed" ]; } && [ \$i -lt 600 ]; do sleep 0.1; i=\$((i + 1)); done
    echo >"$work/tmux.over";;
esac
case "\$*" in *capture-pane*)
  if [ -s "$work/screens" ]; then
    set -- \$(head -n 1 "$work/screens")
    [ "\$(wc -l <"$work/screens")" -gt 1 ] && sed -i 1d "$work/screens"
    [ "\$1" = GONE ] && exit 1
    [ -n "\${2:-}" ] && sh "\$2"
    cat "\$1"
  else
    cat "$work/screen" 2>/dev/null
  fi;;
esac
STUB
printf '#!/bin/sh\necho "$*" >>"%s/setsid.log"\n' "$work" >"$stub/setsid"
chmod +x "$stub/tmux" "$stub/setsid"
export PATH="$stub:$PATH"
tlog="$work/tmux.log"

pass=0 fail=0

check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
  fi
}

cp "$here/../src/fleet/themes/kourai.json" "$work/test-cast.json"
# The boot the hook sees unless a test says otherwise, whatever runs it.
boot_file="$work/boot_id"
printf '%s\n' 0b6e1c5a-1111-4222-8333-444455556666 >"$boot_file"
# Every run keeps its locks in the suite's own state folder, and the sourced
# hook is on the same boot as fire, so its LOCK and PRUNE_STAMP are the suite's,
# never the caller's live ones.
host_file="$work/hostname"
printf 'testhost\n' >"$host_file"
# A data dir of the suite's own, so nothing sourced reaches the live one.
export KLEPSYDRA_STATE="$work/state" KLEPSYDRA_BOOT_ID="$boot_file" KLEPSYDRA_HOSTNAME="$host_file" KLEPSYDRA_DIR="$work/no-live-dir"
# shellcheck source=hooks/klepsydra-fleet.sh
source "$hook"
# shellcheck source=scripts/cpu-ms.sh
. "$here/../scripts/cpu-ms.sh"

echo "processor time"
check "a cost that cannot be measured is over every limit" \
  "$(TMPDIR="$work/no-such-dir" cpu_least 1 true 2>/dev/null; echo "$?$((REPLY > 100000))")" "11"
burns=0
burn() { python3 -c "import time
while time.process_time() < $((burns++ == 1 ? 1 : 3)) / 10: pass"; }
cpu_least 3 burn
check "a child's work counts, and the least of the runs is kept" \
  "$burns $((REPLY >= 100 && REPLY < 300))" "3 1"
check "a full disk is not a cost of nothing" \
  "$(mktemp() { ln -s /dev/full "$work/full" && echo "$work/full"; }; cpu_least 1 true; echo "$?$((REPLY > 100000))")" "11"

echo "where"

# Repos laid out by git itself: a main checkout with a linked worktree, a
# superproject with a submodule, and a folder outside any repo.
g() { git -c user.name=t -c user.email=t@example.com -c init.defaultBranch=main \
  -c protocol.file.allow=always "$@"; }
repos="$work/repos"
mkdir -p "$repos/loose/notes"
for r in klepsydra ideas subsrc; do
  g init -q "$repos/$r" && g -C "$repos/$r" commit -q --allow-empty -m init
done
g -C "$repos/klepsydra" worktree add -q -b feat/fleet-visualizer "$repos/klepsydra/.claude/worktrees/fleet"
mkdir -p "$repos/klepsydra/src/deep" "$repos/klepsydra/.claude/worktrees/fleet/src"
g -C "$repos/ideas" submodule add -q "$repos/subsrc" vendor/subsrc >/dev/null 2>&1
g -C "$repos/subsrc" checkout -q --detach
# A .git file saved with CRLF still leads to its main checkout.
mkdir -p "$repos/crlf"
printf 'gitdir: %s\r\n' "$repos/klepsydra/.git/worktrees/fleet" >"$repos/crlf/.git"

where() { git_where "$1"; printf '%s|%s|%s' "$where_repo" "$where_worktree" "$where_branch"; }
# The branch as git reports it, or a detached commit's first 7 characters.
git_branch() { git -C "$1" symbolic-ref --short -q HEAD || git -C "$1" rev-parse --short=7 HEAD; }

check "plain repo" "$(where "$repos/klepsydra")" "klepsydra||main"
check "repo subdir" "$(where "$repos/klepsydra/src/deep")" "klepsydra||main"
check "linked worktree" "$(where "$repos/klepsydra/.claude/worktrees/fleet")" \
  "klepsydra|fleet|feat/fleet-visualizer"
check "worktree subdir" "$(where "$repos/klepsydra/.claude/worktrees/fleet/src")" \
  "klepsydra|fleet|feat/fleet-visualizer"
check "file not written yet" "$(where "$repos/klepsydra/.claude/worktrees/fleet/src/new.rs")" \
  "klepsydra|fleet|feat/fleet-visualizer"
check "submodule" "$(where "$repos/ideas/vendor/subsrc")" \
  "subsrc||$(git_branch "$repos/ideas/vendor/subsrc")"
check "detached HEAD" "$(where "$repos/subsrc")" "subsrc||$(git_branch "$repos/subsrc")"
check "outside any repo" "$(where "$repos/loose/notes")" "notes||"
check "filesystem root" "$(where /)" "||"
check "a CRLF .git file" "$(where "$repos/crlf")" "klepsydra|crlf|feat/fleet-visualizer"

# The folder the session works in, and its GitHub page from origin.
dirgh() { git_where "$1"; printf '%s|%s' "$where_dir" "$where_remote"; }
g -C "$repos/klepsydra" remote add origin https://github.com/ajbarea/klepsydra.git
g -C "$repos/ideas" remote add origin git@github.com:ajbarea/ideas.git
g -C "$repos/subsrc" remote add origin https://gitlab.com/x/subsrc.git
check "#149: a repo's folder and its GitHub page (https origin)" "$(dirgh "$repos/klepsydra/src/deep")" "$repos/klepsydra|https://github.com/ajbarea/klepsydra"
check "#149: a worktree's own folder, the main checkout's origin" "$(dirgh "$repos/klepsydra/.claude/worktrees/fleet/src")" \
  "$repos/klepsydra/.claude/worktrees/fleet|https://github.com/ajbarea/klepsydra"
check "#149: an ssh origin" "$(dirgh "$repos/ideas")" "$repos/ideas|https://github.com/ajbarea/ideas"
check "#149: another host's origin, no page" "$(dirgh "$repos/subsrc")" "$repos/subsrc|"
check "#149: outside any repo, neither" "$(dirgh "$repos/loose/notes")" "|"
g -C "$repos/klepsydra" config --add remote.upstream.url https://github.com/someone/else
g -C "$repos/klepsydra" remote set-url origin 'https://github.com/a/b;rm -rf ~'
check "#149: an origin that is not a plain owner/repo gives no page" "$(dirgh "$repos/klepsydra")" "$repos/klepsydra|"
for odd in https://github.com/a/b/c https://github.com/a/b+c 'https://github.com/a/b%20c' ../sibling /srv/git/k.git; do
  g -C "$repos/klepsydra" remote set-url origin "$odd"
  check "#149: origin $odd gives no page" "$(dirgh "$repos/klepsydra")" "$repos/klepsydra|"
done
g -C "$repos/klepsydra" remote set-url origin https://github.com/ajbarea/klepsydra.git

# keryx names the same repos; when its source is here, ask it directly. A
# KERYX_SRC that names no source fails, so CI cannot skip the parity.
keryx_src=${KERYX_SRC:-$real_home/ajsoftworks/keryx/src}
if [[ -f "$keryx_src/keryx/hook.py" ]]; then
  for p in klepsydra klepsydra/src/deep klepsydra/.claude/worktrees/fleet ideas/vendor/subsrc subsrc loose/notes crlf; do
    got=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from keryx.hook import source_name; print(source_name(sys.argv[2]))' \
      "$keryx_src" "$repos/$p")
    git_where "$repos/$p"
    check "keryx agrees: $p" "$where_repo" "$got"
  done
elif [[ -n ${KERYX_SRC:-} ]]; then
  check "keryx source at \$KERYX_SRC" "missing" "$keryx_src/keryx/hook.py"
else
  echo "  skip keryx parity: no keryx source at $keryx_src"
fi

echo "identity"

# A /proc tree: pid, parent, name, start time, state, then argv.
mkproc() {
  local d="$work/proc/$1"
  mkdir -p "$d"
  printf '%s (%s) %s %s 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 %s 1000 100\n' \
    "$1" "$3" "${5:-S}" "$2" "$4" >"$d/stat"
  printf '%s\n' "$3" >"$d/comm"
  if (( $# > 5 )); then printf '%s\0' "${@:6}" >"$d/cmdline"; else : >"$d/cmdline"; fi
}
mkproc 1 0 systemd 1
mkproc 500 1 claude 8717628 S claude
mkproc 550 500 'sh) (x' 8717700 S /bin/sh -c "$hook"
mkproc 600 550 klepsydra-fleet 8717701 S bash "$hook"
mkproc 700 1 node 9000000 S node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js
mkproc 710 700 bash 9000001 S bash "$hook"
mkproc 800 1 bash 9100000 S bash
mkproc 810 800 bash 9100001 S bash "$hook"
PROC_ROOT="$work/proc"

ancestor() { claude_ancestor "$1"; printf '%s:%s' "$found_pid" "$found_start"; }
check "nearest claude above the hook" "$(ancestor 600)" "500:8717628"
check "an npm install found by its argv" "$(ancestor 710)" "700:9000000"
check "no claude above" "$(ancestor 810)" ":"
# Copilot as it runs: node starts its native binary, whose comm is
# MainThread; only a path part of its argv names it.
mkproc 900 1 MainThread 9200000 S node /home/u/.nvm/versions/node/v24.18.0/bin/copilot --allow-all-tools
mkproc 910 900 MainThread 9200001 S /home/u/.nvm/versions/node/v24.18.0/lib/node_modules/@github/copilot/node_modules/@github/copilot-linux-x64/copilot --allow-all-tools
mkproc 920 910 bash 9200002 S bash "$hook"
mkproc 930 1 MainThread 9300000 S /opt/github.copilot-chat-0.30/server --stdio
mkproc 940 930 bash 9300001 S bash "$hook"
check "#561: Copilot's native binary, found by its argv" "$(ancestor 920)" "910:9200001"
check "#561: a path naming copilot only inside a longer part is no engine" "$(ancestor 940)" ":"
check "a missing pid" "$(ancestor 999)" ":"

# With HOME unset: no output, no abort.
# shellcheck disable=SC2016 # the script is for the child shell to expand
out=$(env -u HOME -u XDG_CACHE_HOME KLEPSYDRA_PROC="$work/proc" \
  bash -uc 'source "$1"; claude_ancestor 600; printf "[%s:%s]" "$found_pid" "$found_start"' _ "$hook" 2>&1); rc=$?
check "unset HOME: identity exit 0" "$rc" "0"
check "unset HOME: the identity, no other output" "$out" "[500:8717628]"

echo "session file"

S=11111111-2222-4333-8444-555555555555
dir="$work/dev.ajsoftworks.klepsydra"
file="$dir/fleet/$S.json"
now=1792353000
wt="$repos/klepsydra/.claude/worktrees/fleet"

# The host the hook sees unless a test says otherwise, whatever runs it
# (its boot is boot_file, above).

# Fire one fixture event at the hook, edited by an optional jq filter, as
# Claude Code would from the terminal held by pid 500.
fire() { # fixture [filter] [VAR=value...]; FIRE_TIMEOUT=S kills the hook after S seconds
  local fixture=$1 filter=${2:-.}
  shift; (( $# )) && shift
  jq -c --arg cwd "$wt" "if .cwd then .cwd = \$cwd else . end | $filter" "$fixtures/$fixture" |
    ${FIRE_TIMEOUT:+timeout "$FIRE_TIMEOUT"} env KLEPSYDRA_DIR="$dir" KLEPSYDRA_NOW="$now" KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_PID=600 \
      XDG_RUNTIME_DIR="$work/no-runtime" KLEPSYDRA_CAST="$work/test-cast.json" \
      KLEPSYDRA_BOOT_ID="$boot_file" TMUX= TMUX_PANE= WSL_DISTRO_NAME= CLAUDE_CONFIG_DIR="$work/nocfg" \
      FLEET_STATE="$work/fleet-state" KLEPSYDRA_AGENT= KLEPSYDRA_ASK_WATCH=0 "$@" bash "$hook"
}
field() { jq -c "$1" "$file"; }
mtime() { stat -c %Y "$file"; }
# A record that already wears FACE ("" for one from before faces), for a case about what follows from it.
wearing() { # ID FACE [jq object to add]
  jq -nc --arg id "$1" --arg f "$2" --argjson now "$now" --argjson more "${3:-{\}}" '{v: 1, session_id: $id, started_at: $now, state: "new",
    state_at: $now, written_at: $now} + (if $f == "" then {} else {face: $f} end) + $more' >"$dir/fleet/$1.json"
}

out=$(umask 022; fire session-start.json); rc=$?
check "start: exit 0" "$rc" "0"
check "#968: a session's file, which holds what was said, is its owner's alone" "$(stat -c %a "$file")" "600"
check "start: prints nothing" "$out" ""
check "start: not started" "$(field '[.v, .state, .reason, .state_at, .started_at]')" "[1,\"new\",null,$now,$now]"
check "start: launch dir" "$(field .launch_dir)" "\"$wt\""
check "start: claude" "$(field .claude)" '{"pid":500,"start":8717628}'
first_face=$(field .face)
check "start: a worker's face of the theme, never Hephaestus's or Athena's" \
  "$(jq --argjson f "$first_face" '(.characters | has($f)) and ($f | IN("am_michael", "bf_emma") | not)' "$work/test-cast.json")" "true"
check "start: nothing of keryx in the record" "$(field 'has("voice") or has("voice_from") or has("orchestrator_face")')" "false"
check "start: where" "$(field '.where | [.repo, .worktree, .branch, .by, .at]')" \
  "[\"klepsydra\",\"fleet\",\"feat/fleet-visualizer\",\"cwd\",$now]"
check "#149: where names the folder and its GitHub page" "$(field '.where | [.dir, .github]')" "[\"$wt\",\"https://github.com/ajbarea/klepsydra\"]"
check "start: nothing asked yet" "$(field '[.prompt, .reply, .needs, .error, .ended]')" "[null,null,null,null,null]"
check "start: no turn yet" "$(field .turn_at)" "null"

touch -d @1 "$file"
now=1792353005 fire notification-permission.json
check "permission_prompt notification: no write" "$(mtime)" "1"
now=1792353005 fire post-tool-bash.json
check "a tool in the same place: no write" "$(mtime)" "1"

now=1792353010
fire user-prompt.json
check "prompt: working" "$(field '[.state, .state_at]')" "[\"working\",$now]"
check "prompt: stored" "$(field .prompt)" \
  "{\"text\":\"i just want to be able to VIZ them, one glance at the screen\",\"at\":$now}"
check "prompt: a turn begins" "$(field .turn_at)" "$now"
check "#444 review 5: the card keeps where Claude Code writes the transcript (the rotation's quiet reads it)" \
  "$(field .transcript_path)" "\"$(jq -r .transcript_path "$here/fixtures/user-prompt.json")\""

now=1792353020
fire task-notification.json
check "subagent report: still working" "$(field .state)" '"working"'
check "subagent report: keeps AJ's prompt" "$(field .prompt.at)" "1792353010"
check "subagent report: a turn begins all the same" "$(field .turn_at)" "$now"
fire pasted-content.json
check "pasted text quoting a report is AJ's prompt" "$(field '.prompt.text | startswith("why did this fire?")')" "true"

kept=$(sed -n 's/^PROMPT_CHARS=//p' "$hook") # one more than a card shows, so that the card knows where a text goes on
printf -v long '%*s' "$((kept - 10))" ''
long=${long// /x}$(printf '🙂%.0s' {1..20})
fire user-prompt.json ".prompt = \"$long\""
check "prompt: its first characters, one more than a card shows" "$(field '.prompt.text | length')" "$kept"
for n in 299 300; do # 300 is where the hook cut until 2027: the reader takes such a prompt for cut unless the whole is beside it
  fire user-prompt.json ".prompt = (\"y\" * $n)"
  check "prompt: $n characters are kept whole" "$(field '.prompt.text | length')" "$n"
  check "prompt: whether one of $n says that it is whole" "$(field '.prompt.whole == .prompt.text')" "$([[ $n == 300 ]] && echo true || echo false)"
done
fire user-prompt.json ".prompt = \"$long\""
check "prompt: a longer one after it has no whole beside it" "$(field '.prompt | has("whole")')" "false"
check "prompt: cut on a character, not a byte" "$(field '.prompt.text | endswith("🙂")')" "true"

now=1792353030
fire permission-request.json
check "permission request: needs you" "$(field '[.state, .reason, .state_at]')" "[\"needs_you\",\"approve Bash\",$now]"
check "permission request: prints nothing, so decides nothing" "$(fire permission-request.json)" ""
check "other events leave the turn's start" "$(field .turn_at)" "1792353020"
check "tool input never recorded" "$(grep -c SECRET "$file")" "0"

now=1792353040
fire post-tool-bash.json '.tool_name = "Read"'
check "another tool finishing leaves it waiting" "$(field .state)" '"needs_you"'
fire post-tool-bash.json '.agent_id = "agent-7" | .agent_type = "Explore"'
check "a subagent's tool finishing leaves it waiting" "$(field .state)" '"needs_you"'
fire post-tool-bash.json
check "its own tool finishing clears it" "$(field '[.state, .reason, .needs]')" '["working",null,null]'
check "tool output never recorded" "$(grep -c SECRET "$file")" "0"
fire permission-request.json
fire post-tool-bash.json '.tool_response = "text"'
check "a text tool response still clears it" "$(field '[.state, .reason, .needs]')" '["working",null,null]'

fire permission-request.json
fire post-tool-bash.json '.hook_event_name = "PostToolUseFailure"'
check "a failed tool call ends the wait it was approved from" "$(field '[.state, .reason, .needs]')" '["working",null,null]'
fire permission-request.json
fire post-tool-bash.json '.hook_event_name = "PostToolUseFailure" | .tool_name = "Read"'
check "another tool failing leaves it waiting" "$(field .state)" '"needs_you"'
fire post-tool-bash.json '.hook_event_name = "PostToolUseFailure" | .agent_id = "agent-7"'
check "a subagent's failing tool leaves it waiting" "$(field .state)" '"needs_you"'
fire post-tool-bash.json '.hook_event_name = "PostToolUseFailure"'
check "its own failure clears it" "$(field .state)" '"working"'
fire post-tool-edit.json '.hook_event_name = "PostToolUseFailure" | .tool_input.file_path = "'"$repos"'/ideas/x"'
check "a failed edit moves nothing" "$(field '.where.repo')" '"klepsydra"'

pw=mcp__plugin_playwright_playwright__browser
fire post-tool-bash.json ".tool_name = \"${pw}_navigate\""
check "#533: a Playwright browser step marks the shared browser used" "$(field .browser)" '"used"'
fire post-tool-bash.json
check "#533: another tool keeps the mark" "$(field .browser)" '"used"'
jq -c '.browser = "open"' "$file" >"$file.t" && mv "$file.t" "$file"
fire post-tool-bash.json ".tool_name = \"${pw}_click\""
check "#533: a browser step keeps a confirmed mark open" "$(field .browser)" '"open"'
fire post-tool-bash.json ".hook_event_name = \"PostToolUseFailure\" | .tool_name = \"${pw}_click\""
check "#533: a failed browser step keeps it (the sync judges the window)" "$(field .browser)" '"open"'
jq -c '.browser = "closed"' "$file" >"$file.t" && mv "$file.t" "$file"
fire post-tool-bash.json ".tool_name = \"${pw}_navigate\""
check "#533: a browser step after a close marks it used again" "$(field .browser)" '"used"'
fire post-tool-bash.json ".tool_name = \"${pw}_close\""
check "#533: browser_close drops it" "$(field .browser)" "null"
fire post-tool-bash.json '.tool_name = "mcp__chrome__browser_navigate"'
check "#533: another server's browser tool does not mark it" "$(field .browser)" "null"
fire post-tool-bash.json '.tool_name = "mcp__playwright__browser_snapshot"'
check "#533: a plain playwright server's tool marks it" "$(field .browser)" '"used"'

fire pre-tool-question.json
check "question" "$(field '[.state, .reason]')" '["needs_you","question"]'
fire post-tool-bash.json '.tool_name = "AskUserQuestion"'
check "answered" "$(field .state)" '"working"'
fire pre-tool-plan.json
check "plan" "$(field '[.state, .reason]')" '["needs_you","approve plan"]'
plan_at=$(field .state_at)
now=$((now + 1)) fire permission-request.json '.tool_name = "ExitPlanMode"'
check "plan permission request keeps reason and state_at" "$(field '[.reason, .state_at]')" "[\"approve plan\",$plan_at]"
fire post-tool-bash.json '.tool_name = "ExitPlanMode"'
check "plan approved" "$(field .state)" '"working"'
fire notification-elicitation.json
check "MCP elicitation" "$(field '[.state, .reason]')" '["needs_you","question"]'
fire post-tool-bash.json '.tool_name = "mcp__memory__store"'
check "elicitation answered" "$(field .state)" '"working"'
fire notification-elicitation.json '.notification_type = "elicitation_url_dialog"'
check "MCP URL elicitation" "$(field '[.state, .reason]')" '["needs_you","question"]'
fire post-tool-bash.json '.tool_name = "mcp__memory__store"'
check "URL elicitation answered" "$(field .state)" '"working"'
fire permission-request.json '.agent_id = "agent-7"'
check "a subagent can need you" "$(field '[.state, .needs]')" '["needs_you",{"by":"agent-7","tool":"Bash"}]'
fire post-tool-bash.json
check "the main thread's tool does not clear a subagent's request" "$(field .state)" '"needs_you"'
fire post-tool-bash.json '.agent_id = "agent-7"'
check "the subagent's own tool does" "$(field .state)" '"working"'

now=1792353050
fire stop.json ".transcript_path = \"$fixtures/lagging-transcript.jsonl\""
check "stop: done" "$(field '[.state, .state_at]')" "[\"done\",$now]"
check "stop: one turn ended" "$(field .turns)" "1"
check "stop: the reply from last_assistant_message" "$(field .reply.text)" \
  '"That works with no model calls: the hook writes one file per session and the overlay reads them."'
check "stop: never the lagging transcript" "$(grep -c STALE "$file")" "0"
# The transcript lags the turn, so the reply never comes from it. Remote
# Control and the last request's size are all the hook reads there, each as a tail.
# shellcheck disable=SC2016 # literal text to find in the hook
check "the hook reads the transcript only for Remote Control and the context size" \
  "$(grep -c '"\$transcript"' "$hook") $(grep -c 'remote=$(remote_lines "$transcript")' "$hook") $(grep -c 'call_tokens=$(context_tokens "$transcript")' "$hook")" "2 1 1"
ctx_t="$work/ctx-transcript.jsonl"
printf '%s\n' '{"type":"user","message":{"content":"go"}}' \
  '{"type":"assistant","message":{"usage":{"input_tokens":2,"cache_read_input_tokens":300000,"cache_creation_input_tokens":5000,"output_tokens":90}}}' \
  '{"type":"assistant","isSidechain":true,"message":{"usage":{"input_tokens":7,"cache_read_input_tokens":20000}}}' >"$ctx_t"
fire stop.json ".session_id = \"66666666-2222-4333-8444-555555555555\" | .transcript_path = \"$ctx_t\""
check "#515: a turn's end records the context its last request carried, not a subagent's" "$(jq -c .call_tokens "$dir/fleet/66666666-2222-4333-8444-555555555555.json")" "305002"
fire post-tool-bash.json '.session_id = "66666666-2222-4333-8444-555555555555"'
check "#515: other events keep it" "$(jq -c .call_tokens "$dir/fleet/66666666-2222-4333-8444-555555555555.json")" "305002"
printf '%s\n' '{"type":"user","message":{"content":"go"}}' >"$ctx_t"
fire stop.json ".session_id = \"66666666-2222-4333-8444-555555555555\" | .transcript_path = \"$ctx_t\""
check "#515: a turn whose transcript shows no usage yet keeps the last one" "$(jq -c .call_tokens "$dir/fleet/66666666-2222-4333-8444-555555555555.json")" "305002"
fire session-start.json '.session_id = "66666666-2222-4333-8444-555555555555" | .source = "clear"'
check "#515: a fresh or cleared context starts with none" "$(jq -c .call_tokens "$dir/fleet/66666666-2222-4333-8444-555555555555.json")" "null"
rm -f -- "$dir/fleet/66666666-2222-4333-8444-555555555555.json"
now=$((now + 5)) fire stop.json '.last_assistant_message = ""'
check "stop with no text keeps the last reply" "$(field '[.reply.text, .reply.at]')" \
  '["That works with no model calls: the hook writes one file per session and the overlay reads them.",1792353050]'
check "stop with no text still ends a turn" "$(field .turns)" "2"

now=1792353060
fire stop-failure.json
check "failure: error" "$(field '[.state, .reason, .error]')" '["error","rate limit","API Error: Rate limit reached"]'
fire user-prompt.json
check "the next prompt clears the error" "$(field '[.state, .error]')" '["working",null]'

echo "mid-turn narration: said vs reply (#410)"
narrate_transcript="$work/narrate-transcript.jsonl"
cat >"$narrate_transcript" <<'EOF'
{"type":"user","message":{"role":"user","content":"do something"}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"I will now inspect the files"},{"type":"tool_use","name":"Bash"}]}}
EOF
now=1792353070
fire post-tool-bash.json ".transcript_path = \"$narrate_transcript\""
check "PostToolUse harvests narration from transcript into .said" \
  "$(field '[.said.text, .said.at]')" '["I will now inspect the files",1792353070]'
check "PostToolUse does not overwrite .reply" "$(field .reply.text)" \
  '"That works with no model calls: the hook writes one file per session and the overlay reads them."'

# Assistant text followed by a Write tool call (contains "content": in input) does not overwrite .said
write_transcript="$work/write-transcript.jsonl"
cat >"$write_transcript" <<'EOF'
{"type":"user","message":{"role":"user","content":"write the code"}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Writing the shared policy module, then wiring it into sisters and heuresis:"}]}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"toolu_01","name":"Write","input":{"file_path":"/tmp/foo.py","content":"def batch_ssh(): pass\n"}}]}}
{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"toolu_01","content":"File created"}]}}
EOF
now=1792353072
fire post-tool-bash.json ".transcript_path = \"$write_transcript\""
check "PostToolUse text followed by Write keeps assistant text in .said" \
  "$(field '[.said.text, .said.at]')" '["Writing the shared policy module, then wiring it into sisters and heuresis:",1792353072]'

# Meta user line after a Skill call does not clear narration
meta_transcript="$work/meta-transcript.jsonl"
cat >"$meta_transcript" <<'EOF'
{"type":"user","message":{"role":"user","content":"run skill"}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Invoking the skill now"}]}}
{"type":"user","isMeta":true,"message":{"role":"user","content":[{"type":"text","text":"<system-reminder>Skill directions</system-reminder>"}]}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"toolu_02","name":"Bash","input":{"command":"ls"}}]}}
EOF
now=1792353074
fire post-tool-bash.json ".transcript_path = \"$meta_transcript\""
check "meta user line does not clear .said" \
  "$(field '[.said.text, .said.at]')" '["Invoking the skill now",1792353074]'

# Malformed transcript line shapes do not crash jq or block session write
malformed_transcript1="$work/malformed1.jsonl"
cat >"$malformed_transcript1" <<'EOF'
{"type":"user","message":{"role":"user","content":"hi"}}
{"type":"assistant","message":"not an object with content"}
EOF
now=1792353076
fire post-tool-bash.json ".transcript_path = \"$malformed_transcript1\""
check "malformed assistant string message does not crash jq or abort write" "$(field .session_id)" '"11111111-2222-4333-8444-555555555555"'

malformed_transcript2="$work/malformed2.jsonl"
cat >"$malformed_transcript2" <<'EOF'
{"type":"USER_INPUT","content":"hi"}
{"type":"PLANNER_RESPONSE","content":["malformed string in content array"]}
EOF
now=1792353078
fire post-tool-bash.json ".transcript_path = \"$malformed_transcript2\""
check "malformed planner content array does not crash jq or abort write" "$(field .session_id)" '"11111111-2222-4333-8444-555555555555"'

# Unchanged narration event keeps said.at and does not rewrite file
unchanged_transcript="$work/unchanged-transcript.jsonl"
cat >"$unchanged_transcript" <<'EOF'
{"type":"user","message":{"role":"user","content":"do work"}}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Narration constant"}]}}
EOF
now=1792353080
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "PostToolUse writes .said and stamps written_at" "$(field '[.said.text, .said.at, .written_at]')" '["Narration constant",1792353080,1792353080]'

now=1792353082
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "unchanged PostToolUse does not rewrite file: written_at and said.at kept" \
  "$(field '[.said.text, .said.at, .written_at]')" '["Narration constant",1792353080,1792353080]'

cat >>"$unchanged_transcript" <<'EOF'
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Narration updated"}]}}
EOF
now=1792353084
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "changed PostToolUse rewrites file with new said and updated at" \
  "$(field '[.said.text, .said.at, .written_at]')" '["Narration updated",1792353084,1792353084]'

# A message past the card's cut is kept nearly whole beside it, for the session view (#968).
long_msg=$(printf 'm%.0s' {1..8100})
jq -cn --arg t "$long_msg" '{type:"assistant",message:{role:"assistant",content:[{type:"text",text:$t}]}}' >>"$unchanged_transcript"
now=1792353085
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "a long message: cut on the card, kept to 8000 characters beside it" \
  "$(field '[(.said.text | length), (.said.whole | length), .said.at]')" "[$kept,8000,1792353085]"
now=1792353086
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "the same long message again rewrites nothing" "$(field '[.said.at, (.said.whole | length)]')" '[1792353085,8000]'
cat >>"$unchanged_transcript" <<'EOF'
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Narration updated"}]}}
EOF
now=1792353084
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "a short message after it leaves no long one behind" "$(field '[.said.text, .said.whole]')" '["Narration updated",null]'''
fire stop.json ".last_assistant_message = \"${long_msg:0:kept}\""
check "a message exactly as long as the card's cut is kept beside it too, so the view knows it is whole" "$(field '[(.reply.text | length), .reply.whole == .reply.text]')" "[$kept,true]"
fire stop.json ".last_assistant_message = \"${long_msg:0:kept-1}\""
check "one character shorter is not" "$(field '[(.reply.text | length), .reply.whole]')" "[$((kept - 1)),null]"
# Any user may read a command line: no words of a session's file, nor of the event, are ever in one.
mkdir -p "$work/jq-args"
printf '#!/bin/bash\nprintf "%%s\\n" "$@" >>"%s/jq-args.log"\nexec "%s" "$@"\n' "$work" "$(command -v jq)" >"$work/jq-args/jq"
chmod +x "$work/jq-args/jq"
fire stop.json '.last_assistant_message = "said in private"'
jq -cn '{type:"assistant",message:{role:"assistant",content:[{type:"text",text:"said in private, on the way"}]}}' >"$work/private.jsonl"
for event in user-prompt pre-tool-question post-tool-bash stop; do
  now=$((now + 1))
  fire "$event.json" ".transcript_path = \"$work/private.jsonl\" | if .hook_event_name == \"Stop\" then .last_assistant_message = \"said in private too\" else . end" PATH="$work/jq-args:$PATH"
  [[ $event == post-tool-bash ]] && private_said=$(field .said.text)
done
check "#968: what was said never shows on a command line" \
  "$private_said $(field .reply.text) $(($(grep -c -- --rawfile "$work/jq-args.log") >= 4)) $(grep -c 'said in private' "$work/jq-args.log")" \
  '"said in private, on the way" "said in private too" 1 0'
# A reply keeps its own whole text, through the narration and the prompt that come after it.
now=1792353084
fire stop.json ".last_assistant_message = \"$long_msg\""
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""
check "a long reply is kept whole, and a short narration after it leaves it be" \
  "$(field '[(.reply.text | length), (.reply.whole | length), .said.whole]')" "[$kept,8000,null]"
fire user-prompt.json
check "a new prompt drops the narration and keeps the reply's whole text" "$(field '[.said, (.reply.whole | length)]')" '[null,8000]'
# Both at their longest, in characters JSON writes as six: the file still reaches jq whole.
esc_msg=$(printf '\\u0001%.0s' {1..8100})
fire stop.json ".last_assistant_message = \"$esc_msg\""
fire post-tool-bash.json "del(.transcript_path) | .last_assistant_message = \"$esc_msg\""
now=1792353085
fire stop.json '.last_assistant_message = "Short again"'
check "a session file with both at their longest is still read and written" "$(field '[.reply.text, .reply.whole, (.said.whole | length)]')" '["Short again",null,8000]'
now=1792353084
fire post-tool-bash.json ".transcript_path = \"$unchanged_transcript\""

now=1792353086
empty_transcript="$work/empty-transcript.jsonl"
cat >"$empty_transcript" <<'EOF'
{"type":"user","message":{"role":"user","content":"hello"}}
EOF
fire post-tool-bash.json ".transcript_path = \"$empty_transcript\""
check "empty tail leaves existing .said alone" \
  "$(field '[.said.text, .said.at]')" '["Narration updated",1792353084]'

now=1792353088
sub_transcript="$work/sub-transcript.jsonl"
cat >"$sub_transcript" <<'EOF'
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Subagent chatter"}]}}
EOF
fire post-tool-bash.json ".agent_id = \"subagent-1\" | .transcript_path = \"$sub_transcript\""
check "subagent PostToolUse does not overwrite main session .said" \
  "$(field '[.said.text, .said.at]')" '["Narration updated",1792353084]'

now=1792353090
agy_transcript="$work/agy-transcript.jsonl"
cat >"$agy_transcript" <<'EOF'
{"type":"USER_INPUT","content":"agy prompt"}
{"type":"PLANNER_RESPONSE","content":"I am planning the changes now"}
EOF
fire post-tool-bash.json ".transcript_path = \"$agy_transcript\""
check "PostToolUse harvests AGY PLANNER_RESPONSE narration into .said" \
  "$(field '[.said.text, .said.at]')" '["I am planning the changes now",1792353090]'

now=1792353092
fire stop.json '.last_assistant_message = "All tasks finished successfully"'
check "Stop writes .reply" "$(field '[.reply.text, .reply.at]')" '["All tasks finished successfully",1792353092]'
check "Stop keeps .said distinct" "$(field '[.said.text, .said.at]')" '["I am planning the changes now",1792353090]'

now=1792353095
fire user-prompt.json
check "UserPromptSubmit clears .said" "$(field .said)" "null"

echo "where moves, identity stays"
now=1792353100
fire post-tool-edit.json ".tool_input.file_path = \"$repos/ideas/README.md\""
check "an edit moves where" "$(field '.where | [.repo, .by, .at]')" "[\"ideas\",\"edit\",$now]"
check "the old place is touched" "$(field '.touched')" "[{\"repo\":\"klepsydra\",\"at\":$now}]"
now=1792353110
fire post-tool-notebook.json ".tool_input.notebook_path = \"$repos/loose/notes/nb.ipynb\""
check "an edit outside any repo leaves where alone" "$(field '.where | [.repo, .at]')" "[\"ideas\",1792353100]"
fire post-tool-edit.json '.tool_input.file_path = "/tmp/x.rs"'
check "a file directly under /tmp leaves where alone" "$(field '.where.repo')" '"ideas"'
check "and touched" "$(field '[.touched[].repo]')" '["klepsydra"]'
fire post-tool-notebook.json ".tool_input.notebook_path = \"$repos/subsrc/nb.ipynb\""
check "a notebook edit in a repo moves where" "$(field '.where.repo')" '"subsrc"'
fire user-prompt.json ".cwd = \"$repos/klepsydra\""
check "after an edit, cwd does not move where" "$(field '.where.repo')" '"subsrc"'
check "identity unchanged across three repos" "$(field '[.face, .claude.pid]')" "[$first_face,500]"
check "touched, newest first" "$(field '[.touched[].repo]')" '["ideas","klepsydra"]'
for i in 1 2 3 4 5 6 7; do
  mkdir -p "$repos/r$i/.git"
  now=$((1792353200 + i)) fire post-tool-edit.json ".tool_input.file_path = \"$repos/r$i/f\""
done
check "touched keeps six" "$(field '[.touched[].repo]')" '["r6","r5","r4","r3","r2","r1"]'
# shellcheck disable=SC2016  # a jq variable
check "where is not touched" "$(field '.where.repo as $w | [.touched[].repo] | index($w)')" "null"

fire post-tool-bash.json . KERYX_VOICE=af_bella
check "a voice never sets a face" "$(field .face)" "$first_face"

echo "a face for life (#884)"
H=22222222-3333-4444-8555-666666666666
hfile="$dir/fleet/$H.json"
hfield() { jq -c "$1" "$hfile"; }
rm -f "$hfile"
fire post-tool-bash.json ".session_id = \"$H\""
check "an event before the start creates the record and leaves the face" "$(hfield '[.state, .face]')" '["working",null]'
fire session-start.json ".session_id = \"$H\""
check "the start gives it" "$(hfield '.face | type')" '"string"'
rm -f "$hfile"
fire post-tool-bash.json ".session_id = \"$H\""
fire post-tool-bash.json ".session_id = \"$H\""
check "with no start heard, the next event does" "$(hfield '.face | type')" '"string"'
was=$(hfield .face)
fire session-end.json ".session_id = \"$H\""
fire session-start.json ".session_id = \"$H\" | .source = \"resume\""
check "an end and a resume keep it" "$(hfield .face)" "$was"
rm -f "$hfile"
fire session-start.json ".session_id = \"$H\"" KLEPSYDRA_CAST="$work/no-such-cast.json"
check "no theme file: no face yet, the record is written" "$(hfield '[.state, .face]')" '["new",null]'
printf 'not json' >"$work/broken-cast.json"
fire user-prompt.json ".session_id = \"$H\"" KLEPSYDRA_CAST="$work/broken-cast.json"
check "a theme file that does not parse: the same" "$(hfield '[.state, .face]')" '["working",null]'
fire user-prompt.json ".session_id = \"$H\""
check "the next event with a theme gives it" "$(hfield '.face | type')" '"string"'
# A record from before `face`: an orchestrator's face stays; keryx's fields go.
wearing "$H" "" '{"orchestrator": true, "orchestrator_face": "bf_emma", "voice": "am_puck", "voice_from": "home", "voice_repo": "x"}'
fire user-prompt.json ".session_id = \"$H\"" KLEPSYDRA_AGENT=heph
check "an older record: its orchestrator_face is its face, the fields that decided one go" \
  "$(hfield '[.face, has("orchestrator_face"), has("voice"), has("voice_from"), has("voice_repo")]')" '["bf_emma",false,false,false,false]'
wearing "$H" "" '{"voice": "am_puck", "voice_from": "hold"}'
fire user-prompt.json ".session_id = \"$H\""
check "an older worker's record: a face as if it had just started, not its voice's by right" \
  "$(hfield '[(.face | type), has("voice")]')" '["string",false]'
# A crash can leave a record truncated, blank or full of NULs.
wearing "$H" af_nova
printf '%s' "$(head -c -2 "$hfile")" >"$hfile.cut"; mv "$hfile.cut" "$hfile"
fire user-prompt.json ".session_id = \"$H\""
check "a truncated record is started over with its own face" "$(hfield '[.face, .state]')" '["af_nova","working"]'
for damage in '\n\n' '\0\0\0\0'; do
  # shellcheck disable=SC2059 # the format is the damage
  printf "$damage" >"$hfile"
  fire user-prompt.json ".session_id = \"$H\""; fire user-prompt.json ".session_id = \"$H\""
  check "a record of $damage is started over and given a face" "$(hfield '[(.face | type), .state]')" '["string","working"]'
done
# A record that is there and cannot be opened is left alone.
if (( EUID )); then
  wearing "$H" af_nova
  chmod 000 "$hfile"
  fire user-prompt.json ".session_id = \"$H\""
  chmod 600 "$hfile"
  check "a record that does not read is not started over" "$(hfield '[.face, .state]')" '["af_nova","new"]'
fi
: >"$hfile"
fire user-prompt.json ".session_id = \"$H\""
check "an empty record is" "$(hfield .state)" '"working"'
# The wall's Clear leaves a mark beside the record (clear.rs).
: >"${hfile%.json}.cleared"
fire user-prompt.json ".session_id = \"$H\" | .prompt = \"again\""
check "a cleared card's next event takes the mark away" "$([[ -e ${hfile%.json}.cleared ]] && echo there || echo gone)" "gone"
: >"${hfile%.json}.cleared"
fire session-end.json ".session_id = \"$H\""
check "its end leaves it: a silent card cleared stays cleared when it ends" "$([[ -e ${hfile%.json}.cleared ]] && echo there || echo gone)" "there"
: >"${hfile%.json}.cleared"
fire post-tool-bash.json ".session_id = \"$H\""
check "an event an ended session ignores leaves it" "$([[ -e ${hfile%.json}.cleared ]] && echo there || echo gone)" "there"
rm -f "$hfile" "${hfile%.json}.cleared"

W=33333333-4444-4555-8666-777777777777
wfile="$dir/fleet/$W.json"
wfield() { jq -c "$1" "$wfile"; }
wfire() { fire "$1" ".session_id = \"$W\" | .cwd = \"${3:-$repos/loose/notes}\" | ${2:-.}"; }
echo "a removed worktree"
wfire session-start.json
g -C "$repos/ideas" worktree add -q -b feat/gone "$repos/ideas-gone"
wfire post-tool-edit.json ".tool_input.file_path = \"$repos/ideas-gone/f.md\""
check "an edit in a worktree" "$(wfield '.where | [.repo, .worktree, .branch, .by]')" '["ideas","ideas-gone","feat/gone","edit"]'
check "its git dir is kept to tell when it is gone" "$(wfield .where.git)" "\"$repos/ideas/.git/worktrees/ideas-gone\""
wfire user-prompt.json
check "while it stands, where stays" "$(wfield '.where | [.repo, .worktree, .branch, .by]')" '["ideas","ideas-gone","feat/gone","edit"]'
g -C "$repos/ideas" worktree remove "$repos/ideas-gone" && g -C "$repos/ideas" branch -q -D feat/gone
now=$((now + 1)) wfire user-prompt.json
check "once removed, where falls back to the cwd's" "$(wfield '.where | [.repo, .worktree, .branch, .by]')" '["notes",null,null,"cwd"]'
check "the removed place is touched" "$(wfield '.touched[0].repo')" '"ideas"'
check "a folder outside any repo keeps no git dir" "$(wfield '.where | has("git")')" "false"
wfire post-tool-edit.json ".tool_input.file_path = \"$repos/klepsydra/x.rs\""
check "a main checkout's git dir" "$(wfield .where.git)" "\"$repos/klepsydra/.git\""
rm -f "$wfile"

echo "a helper's place is not its session's (#1178)"
# Claude Code names the subagent a tool call ran in by agent_id (hooks reference, common input fields).
as_helper='.agent_id = "agent-1178" | .agent_type = "general-purpose"'
place='.where | [.repo, .worktree, .branch, .by]'
now=1792353210 wfire session-start.json . "$repos/klepsydra"
now=1792353211 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/klepsydra/.claude/worktrees/fleet/x.rs\"" "$repos/klepsydra"
check "a helper that edits first leaves the card in the folder the session started in" "$(wfield "$place")" '["klepsydra",null,"main","cwd"]'
check "and its branch names no session" "$(wfield .name)" "null"
check "where it worked is kept apart" "$(wfield .helper_places)" '[{"repo":"klepsydra","branch":"feat/fleet-visualizer","at":1792353211}]'
now=1792353212 wfire post-tool-bash.json "$as_helper" "$repos/ideas"
check "a helper's folder moves nothing" "$(wfield "$place")" '["klepsydra",null,"main","cwd"]'
now=1792353213 wfire post-tool-edit.json ".agent_type = \"reviewer\" | .tool_input.file_path = \"$repos/ideas/x.md\"" "$repos/klepsydra"
check "the session's own edit does, one started with --agent too" "$(wfield "$place")" '["ideas",null,"main","edit"]'
now=1792353214 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/subsrc/x.md\"" "$repos/klepsydra"
check "a helper's later edit does not" "$(wfield "$place")" '["ideas",null,"main","edit"]'
check "nor is its project one the session touched" "$(wfield '[.touched[].repo]')" '["klepsydra"]'
now=1792353215 wfire post-tool-notebook.json "$as_helper | .tool_input.notebook_path = \"$repos/subsrc/x.ipynb\"" "$repos/klepsydra"
check "each place of its helpers is kept once, the newest first" "$(wfield '[.helper_places[] | [.repo, .at]]')" '[["subsrc",1792353214],["klepsydra",1792353211]]'
now=1792353216 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"/tmp/x.md\"" "$repos/klepsydra"
check "a helper's file outside any repo is no place" "$(wfield '.helper_places | length')" "2"
now=1792353216 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/klepsydra/x.md\"" "$repos/klepsydra"
check "another branch of one repo is another place" "$(wfield '[.helper_places[] | [.repo, .branch]] | .[0]')" '["klepsydra","main"]'
GIT_COMMITTER_DATE="@1792353216 +0000" g -C "$repos/klepsydra/.claude/worktrees/fleet" commit -q --allow-empty -m shipped
committed='.tool_input.command = "git commit -m shipped" | .duration_ms = 2000'
now=1792353216 wfire post-tool-bash.json ". | $committed" "$repos/klepsydra/.claude/worktrees/fleet"
check "the session's own commit is no helper's place" "$(wfield '.helper_places | length')" "3"
jq -c 'del(.helper_places)' "$wfile" >"$wfile.t" && mv "$wfile.t" "$wfile"
now=1792353216 wfire post-tool-bash.json "$as_helper | $committed" "$repos/klepsydra/.claude/worktrees/fleet"
check "a helper that writes only through Bash is found by its commit" "$(wfield '[.where.repo, (.helper_places[] | .repo, .branch)]')" '["ideas","klepsydra","feat/fleet-visualizer"]'
mkdir -p "$repos/ideas/docs"
g -C "$repos/ideas" checkout -q -b feat/by-helper
now=1792353217 wfire post-tool-bash.json "$as_helper" "$repos/ideas/docs"
check "a branch a helper checks out in the session's own checkout is the session's too" "$(wfield '.where | [.repo, .branch, .by, .at]')" '["ideas","feat/by-helper","edit",1792353217]'
now=1792353218 wfire post-tool-bash.json "$as_helper" "$repos/ideas/docs"
check "and its next event there is no new place" "$(wfield .where.at)" "1792353217"
g -C "$repos/ideas" checkout -q main
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13; do
  mkdir -p "$repos/h$i/.git"
  now=$((1792353220 + i)) wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/h$i/f\"" "$repos/klepsydra"
done
check "twelve places are kept" "$(wfield '[(.helper_places | length), .helper_places[0].repo, .helper_places[-1].repo]')" '[12,"h13","h2"]'

rm -f "$wfile"
now=1792353240 wfire subagent-start.json . "$repos/klepsydra/.claude/worktrees/fleet"
check "a record that a helper's event begins says no place, folder or name" "$(wfield '[.where, .launch_dir, .name]')" "[null,null,null]"
now=1792353241 wfire post-tool-bash.json . "$repos/klepsydra/.claude/worktrees/fleet"
check "the session's next event gives them" "$(wfield '[.where.branch, .launch_dir, .name]')" \
  "[\"feat/fleet-visualizer\",\"$repos/klepsydra/.claude/worktrees/fleet\",\"feat/fleet-visualizer\"]"

g -C "$repos/ideas" worktree add -q -b feat/own-gone "$repos/ideas-own"
now=1792353242 wfire post-tool-edit.json ".tool_input.file_path = \"$repos/ideas-own/f\"" "$repos/klepsydra"
g -C "$repos/ideas" worktree remove --force "$repos/ideas-own" && g -C "$repos/ideas" branch -q -D feat/own-gone
now=1792353243 wfire post-tool-bash.json "$as_helper" "$repos/subsrc"
check "a helper does not take the place of a removed worktree" "$(wfield "$place")" '["ideas","ideas-own","feat/own-gone","edit"]'
now=1792353244 wfire post-tool-bash.json . "$repos/klepsydra"
check "the session does" "$(wfield "$place")" '["klepsydra",null,"main","cwd"]'
now=1792353245 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/ideas-own/f\"" "$repos/klepsydra"
check "a helper whose folder is gone moves nothing" "$(wfield "$place")" '["klepsydra",null,"main","cwd"]'

# A record of the hook before #1178: it holds a helper's place and is named by its branch.
older() { # by name
  wearing "$W" af_nova "$(jq -nc --arg by "$1" --arg name "$2" --arg git "$repos/klepsydra/.git/worktrees/fleet" '{name: (if $name == "" then null else $name end), touched: [],
    where: {repo: "klepsydra", worktree: "fleet", branch: "feat/fleet-visualizer", by: $by, at: 1792353250, git: $git}}')"
}
for by in edit cwd; do
  older "$by" feat/fleet-visualizer
  now=1792353251 wfire post-tool-bash.json "$as_helper" "$repos/subsrc"
  check "an older record ($by): a helper's event changes neither place nor name" "$(wfield '[.where.branch, .name]')" '["feat/fleet-visualizer","feat/fleet-visualizer"]'
  now=1792353252 wfire post-tool-bash.json . "$repos/loose/notes"
  check "an older record ($by): the session's next event puts both right" "$(wfield '[.where.repo, .where.branch, .where.by, .name]')" '["notes",null,"cwd",null]'
  check "an older record ($by): the branch it gives up still finds the session" "$(wfield .helper_places)" '[{"repo":"klepsydra","branch":"feat/fleet-visualizer","at":1792353252}]'
done
older edit ""
now=1792353252 wfire post-tool-bash.json . "$repos/klepsydra/.claude/worktrees/fleet"
check "an older record with no name is still written, its place now the session's" "$(wfield "$place")" '["klepsydra","fleet","feat/fleet-visualizer","cwd"]'
now=1792353253 wfire post-tool-bash.json . "$repos/loose/notes"
check "so the card follows the session's folder" "$(wfield "$place")" '["notes",null,null,"cwd"]'
check "and the folder it was first heard from in stays" "$(wfield .launch_dir)" "\"$repos/klepsydra/.claude/worktrees/fleet\""
rm -f "$wfile"
now=1792353253 wfire session-start.json '.session_title = "own-title" | .cwd = ""'
now=1792353254 wfire post-tool-bash.json .
check "a session's first place takes no name away" "$(wfield '[.where.repo, .name]')" '["notes","own-title"]'
older edit ""
now=1792353252 wfire post-tool-edit.json ".tool_input.file_path = \"$repos/klepsydra/.claude/worktrees/fleet/x.rs\""
now=1792353253 wfire post-tool-bash.json .
check "an older record's place the session edits in itself is its own from then on" "$(wfield "$place")" '["klepsydra","fleet","feat/fleet-visualizer","edit"]'
check "a place that proves to be its own is no helper's" "$(wfield .helper_places)" "null"
jq -c '.helper_places = "none"' "$wfile" >"$wfile.t" && mv "$wfile.t" "$wfile"
now=1792353254 wfire post-tool-edit.json "$as_helper | .tool_input.file_path = \"$repos/subsrc/x.md\""
check "a list that does not read is started over, the event kept" "$(wfield '[.helper_places[].repo]')" '["subsrc"]'
older edit "Fix agy cards"
now=1792353253 wfire post-tool-bash.json .
check "a name in words is no branch, and stays" "$(wfield '[.where.repo, .name]')" '["notes","Fix agy cards"]'
now=1792353254 wfire user-prompt.json '.session_title = "own-title"'
now=1792353255 wfire post-tool-bash.json .
check "a one-word name given since then stays" "$(wfield .name)" '"own-title"'
older edit own-title
now=1792353256 wfire post-tool-bash.json '.cwd = ""'
check "an event that names no folder leaves an older record as it is" "$(wfield '[.where.branch, .name]')" '["feat/fleet-visualizer","own-title"]'
rm -f "$wfile"

echo "lifecycle"
now=1792353300
fire session-end.json
check "#533: the end drops the browser mark" "$(field .browser)" "null"
check "end" "$(field '[.state, .reason, .ended]')" "[\"ended\",\"exited\",{\"reason\":\"prompt_input_exit\",\"at\":$now}]"
touch -d @1 "$file"
fire stop.json
fire permission-request.json
fire user-prompt.json
check "a late stop, request or prompt cannot revive it" "$(mtime):$(field .state)" '1:"ended"'
turns_before_resume=$(field .turns)
now=1792353400 fire session-start.json '.source = "resume"'
check "resumed: done, since it has a prompt" "$(field '[.state, .ended]')" '["done",null]'
check "resumed: no turn ended" "$(field .turns)" "$turns_before_resume"
jq -c '.browser = "open"' "$file" >"$file.t" && mv "$file.t" "$file"
now=1792353401 fire session-start.json '.source = "compact"'
check "#533: a compaction keeps the browser mark" "$(field .browser)" '"open"'
now=1792353402 fire session-start.json '.source = "resume"'
check "#533: a new process drops it" "$(field .browser)" "null"
now=1792353405 fire session-start.json '.source = "resume"' KLEPSYDRA_PID=710
check "resumed in another terminal: the new claude" "$(field .claude)" '{"pid":700,"start":9000000}'
fire user-prompt.json
now=1792353410 fire session-start.json '.source = "compact"'
check "compaction keeps the state" "$(field .state)" '"working"'
check "compaction keeps the claude" "$(field .claude.pid)" "700"

rm -f "$file"
now=1792353500 fire user-prompt.json
check "installed mid-session: created from any event" "$(field '[.state, .started_at, .prompt.at]')" \
  '["working",1792353500,1792353500]'
rm -f "$file"
fire session-end.json
check "an end for an unknown session writes nothing" "$([[ -e $file ]] && echo written || echo none)" "none"

fire session-start.json '.session_title = "fleet-plan"'
check "a custom title names it" "$(field .name)" '"fleet-plan"'

# Session name fallback: engine title > worktree branch > brief first line (Claude and agy)
rm -f "$file"
fire session-start.json
check "worktree branch fallback names it" "$(field .name)" '"feat/fleet-visualizer"'

mkdir -p "$work/briefs"
printf '# Fix agy cards\nDo something\n' >"$work/briefs/brief.md"
rm -f "$file"
fire session-start.json ".cwd = \"$repos/klepsydra\""
now=1792353510 fire user-prompt.json ".cwd = \"$repos/klepsydra\" | .prompt = \"Read your brief at $work/briefs/brief.md\""
check "brief first line fallback names it" "$(field .name)" '"Fix agy cards"'

# The name stays the first task; `task` follows each new brief, and nothing else a prompt says.
rm -f "$file"
fire session-start.json '.session_title = "first-work"'
check "no brief yet, no task" "$(field .task)" null
now=1792353512 fire user-prompt.json '.prompt = "# Task: second work (Opus)  \n\nDo it"'
check "a brief's heading is the task" "$(field '[.name, .task]')" '["first-work","second work (Opus)"]'
now=1792353514 fire user-prompt.json '.prompt = "yes, go on\n# not a brief"'
check "an answer keeps the task" "$(field .task)" '"second work (Opus)"'
now=1792353516 fire user-prompt.json '.prompt = "## third work"'
check "the next brief replaces it" "$(field .task)" '"third work"'
now=1792353518 fire user-prompt.json '.prompt = "# install the deps\napt install x\n\n# then\n"'
check "a pasted script's comment is no brief" "$(field .task)" '"third work"'
now=1792353520 fire user-prompt.json '.prompt = "# Task:"'
check "an empty heading is no brief" "$(field .task)" '"third work"'
now=1792353522 fire user-prompt.json '.prompt = "# Task: with its text at once\r\nDo it"'
check "a heading that says Task is a brief whatever follows" "$(field .task)" '"with its text at once"'
now=1792353524 fire user-prompt.json ".prompt = \"Read your brief at $work/briefs/brief.md\""
check "a brief in a file gives its heading, and the name stays" "$(field '[.name, .task]')" '["first-work","Fix agy cards"]'
now=1792353526 fire user-prompt.json ".prompt = \"Read your brief at $work/briefs/gone.md\""
check "a brief that cannot be read keeps the task" "$(field .task)" '"Fix agy cards"'
now=1792353528 fire user-prompt.json '.prompt = "Task: no hash\nDo it"'
check "a Task line is a brief without a hash too" "$(field .task)" '"no hash"'
now=1792353530 fire user-prompt.json ".prompt = \"The log says Read your brief at $work/briefs/brief.md and stops\""
check "a mention of a brief is no brief" "$(field .task)" '"no hash"'
now=1792353532 fire user-prompt.json ".prompt = \"Read your brief at \`$work/briefs/brief.md\`.\""
check "a brief's path in quotes, at a sentence's end" "$(field .task)" '"Fix agy cards"'
printf -- '---\nowner: x\n---\n# Late title\n' >"$work/briefs/front.md"
now=1792353534 fire user-prompt.json ".prompt = \"Read your brief at $work/briefs/front.md\""
check "front matter is no title" "$(field .task)" '"Fix agy cards"'
brief_at=1792353540
printf '## Task: Deep heading\n' >"$work/briefs/deep.md"
now=1792353535 fire user-prompt.json ".prompt = \"Read your brief at $work/briefs/deep.md\""
check "a deeper heading is a title too" "$(field .task)" '"Deep heading"'
for long in '"/x" + "." * 1000000' '"/x" + "a" * 1000000' '"~" + "a" * 1000000'; do
  SECONDS=0
  now=$((++brief_at)) fire user-prompt.json ".prompt = (\"Read your brief at \" + $long)"
  check "a word of 1 MB for a path takes no time ($long)" "$((SECONDS < 10)) $(field .prompt.at)" "1 $brief_at"
done
SECONDS=0
blanks=$(head -c 100000 /dev/zero | tr '\0' ' ')
now=1792353545 fire user-prompt.json ".prompt = \"# Task: far${blanks}off\""
check "a heading with 100,000 spaces in it takes no time" "$((SECONDS < 10)) $(field .task)" '1 "far"'
{ printf '# Long '; head -c 5000000 /dev/zero | tr '\0' x; } >"$work/briefs/long.md"
SECONDS=0
now=1792353546 fire user-prompt.json ".prompt = \"Read your brief at $work/briefs/long.md\""
check "a brief with one line of 5 MB is read in part, at once" "$(field '.task[0:8]') $((SECONDS < 10)) $(field .prompt.at)" '"Long xxx" 1 1792353546'
rm -f "$work/briefs/long.md"

rm -f "$file"
fire session-start.json '.engine = "agy" | .session_title = "custom-agy"'
check "agy engine title names it" "$(field .name)" '"custom-agy"'

rm -f "$file"
fire session-start.json '.engine = "agy"'
check "agy worktree fallback names it" "$(field .name)" '"feat/fleet-visualizer"'
at=$(field '[.where.repo, .where.worktree]')
rm -f "$file"
fire session-start.json '.engine = "agy" | .delegated = true | .session_title = "Review it"'
check "#1185: a delegated job has the repo it was sent to and no branch of it" "$(field '[.name, .where.repo, .where.worktree, .where.branch]')" "$(jq -c '["Review it"] + . + [null]' <<<"$at")"
fire session-start.json '.engine = "agy" | .delegated = true | .hook_event_name = "UserPromptSubmit" | .prompt = "go"'
check "#1185: nor at a later event" "$(field .where.branch)" null

rm -f "$file"
fire session-start.json ".engine = \"agy\" | .cwd = \"$repos/klepsydra\""
now=1792353520 fire user-prompt.json ".engine = \"agy\" | .cwd = \"$repos/klepsydra\" | .prompt = \"Read your brief at $work/briefs/brief.md\""
check "agy brief first line fallback names it" "$(field .name)" '"Fix agy cards"'

# agy says PreInvocation before every call of the model (#1191). Two jobs side by side, ten minutes through the
# engine hook as agy calls it: each keeps the time its turn began, so their order never changes, and no gap between two
# writes comes near the 90 s after which view.rs calls a session silent.
twins=(a1910000-0000-4000-8000-000000000001 a1910000-0000-4000-8000-000000000002) t0=1792353600
said() { # ENGINE SESSION EVENT NOW PROMPT_JSON [EXTRA JSON]
  printf '{"conversationId":"%s","workspacePaths":["%s"],"lastUserInput":%s%s}' "$2" "$repos/klepsydra" "$5" "${6:-}" |
    env KLEPSYDRA_DIR="$dir" KLEPSYDRA_NOW="$4" KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_PID=600 XDG_RUNTIME_DIR="$work/no-runtime" \
      KLEPSYDRA_CAST="$work/test-cast.json" TMUX= TMUX_PANE= WSL_DISTRO_NAME= CLAUDE_CONFIG_DIR="$work/nocfg" \
      FLEET_STATE="$work/fleet-state" KLEPSYDRA_AGENT= KLEPSYDRA_ASK_WATCH=0 bash "$here/klepsydra-engine.sh" "$1" "$3" >/dev/null 2>&1
}
agy_says() { said agy "$1" "$2" "$3" "${4:-\"Read TASK.md\"}" "${5:-}"; } # SESSION EVENT NOW [PROMPT_JSON] [EXTRA JSON]
twin() { jq -c "$2" "$dir/fleet/${twins[$1]}.json"; } # 0|1 JQ
for i in 0 1; do agy_says "${twins[i]}" SessionStart $((t0 + i)); agy_says "${twins[i]}" PreInvocation $((t0 + 2 + i)); done
moved="" quiet="" want="[\"working\",$((t0 + 2)),$((t0 + 2)),$((t0 + 2))] [\"working\",$((t0 + 3)),$((t0 + 3)),$((t0 + 3))]"
call=',"toolCall":{"name":"run_command","args":{"CommandLine":"ls"}},"lastAssistantMessage":"Looking."'
for ((at = 55; at <= 600; at += 55)); do
  for i in 0 1; do
    agy_says "${twins[i]}" PreToolUse $((t0 + at + 3 * i)) "" "$call"
    agy_says "${twins[i]}" PostToolUse $((t0 + at + 3 * i + 1)) "" "$call"
    agy_says "${twins[i]}" PreInvocation $((t0 + at + 3 * i + 2))
    [[ $(twin "$i" .written_at) == $((t0 + at + 3 * i + 2)) ]] || quiet+="$at/$i "
  done
  got="$(twin 0 '[.state, .state_at, .turn_at, .prompt.at]') $(twin 1 '[.state, .state_at, .turn_at, .prompt.at]')"
  [[ $got == "$want" ]] || moved+="$at: $got; "
done
check "#1191: two agy jobs keep the time their turn began, whatever they report" "[$moved]" "[]"
check "#1191: each call of the model is a sign of life at once, and leaves what was said" "[$quiet] $(twin 1 .said.text)" '[] "Looking."'
# The service marks a turn whose command still runs (resume-at-reset.sh agy_state); a call of the model says it is over.
jq -c '.reason = "background" | .shells_live = 1' "$dir/fleet/${twins[1]}.json" >"$work/twin.t" && mv -f "$work/twin.t" "$dir/fleet/${twins[1]}.json"
agy_says "${twins[1]}" PreInvocation $((t0 + 700))
check "#1191: a command that ran on in the turn moves no time either" "$(twin 1 '[.state, .reason, .state_at, .turn_at, .said.text]')" "[\"working\",null,$((t0 + 3)),$((t0 + 3)),\"Looking.\"]"
agy_says "${twins[1]}" PreInvocation $((t0 + 705)) '""'
check "#1191: a call that says no prompt is none" "$(twin 1 .turn_at)" "$((t0 + 3))"
agy_says "${twins[0]}" Stop $((t0 + 710)) "" ',"fullyIdle":true'
check "#1191: the turn ends" "$(twin 0 '[.state, .state_at]')" "[\"done\",$((t0 + 710))]"
agy_says "${twins[0]}" PreInvocation $((t0 + 720))
check "#1191: after its turn ended the same words are a new one" "$(twin 0 '[.state, .state_at, .turn_at]')" "[\"working\",$((t0 + 720)),$((t0 + 720))]"
long="\"$(printf 'word %.0s' $(seq 400))\""
agy_says "${twins[1]}" PreInvocation $((t0 + 730)) "$long"
check "#1191: other words in a turn that was broken off are a new one" "$(twin 1 '[.prompt.text[:9], .state_at, .turn_at]')" "[\"word word\",$((t0 + 730)),$((t0 + 730))]"
agy_says "${twins[1]}" PreInvocation $((t0 + 740)) "$long"
check "#1191: a prompt longer than the card keeps is the same one again" "$(twin 1 .turn_at)" "$((t0 + 730))"
# A Stop with a command still alive frees the prompt then, though the service may have marked the turn before.
at=$((t0 + 800))
for was in null '"background"'; do
  jq -c --argjson w "$was" '.state = "working" | .reason = $w' "$dir/fleet/${twins[1]}.json" >"$work/twin.t" && mv -f "$work/twin.t" "$dir/fleet/${twins[1]}.json"
  agy_says "${twins[1]}" Stop "$at" "$long" ',"fullyIdle":false,"backgroundTasks":[{"id":"s1","type":"shell","status":"running","command":"sleep 600"}]'
  check "#1191: a turn that ends with a command still alive ends then, marked before as $was" "$(twin 1 '[.state, .reason, .state_at]')" "[\"working\",\"background\",$at]"
  at=$((at + 100))
done
rm -f -- "${dir:?}/fleet/${twins[0]:?}.json" "${dir:?}/fleet/${twins[1]:?}.json"
agy_says "${twins[0]}" PreToolUse "$t0" "" "$call"; agy_says "${twins[0]}" PreInvocation $((t0 + 5))
check "#1191: a card first seen in the middle of a turn takes the first call as its prompt" "$(twin 0 '[.prompt.text, .turn_at]')" "[\"Read TASK.md\",$((t0 + 5))]"
rm -f -- "${dir:?}/fleet/${twins[0]:?}.json"
agy_says "${twins[0]}" PreToolUse "$t0" '""' "$call"; agy_says "${twins[0]}" PreInvocation $((t0 + 5)) '""'
check "#1191: and with no prompt told, the turn begins at that call" "$(twin 0 .turn_at)" "$((t0 + 5))"
said copilot "${twins[1]}" userPromptSubmitted "$t0" '"go on"'; said copilot "${twins[1]}" userPromptSubmitted $((t0 + 50)) '"go on"'
check "#1191: Copilot says a prompt once, so the same words are a new one" "$(twin 1 '[.engine, .turn_at]')" "[\"copilot\",$((t0 + 50))]"
rm -f -- "${dir:?}/fleet/${twins[0]:?}.json" "${dir:?}/fleet/${twins[1]:?}.json"

# agy's tasks are its child shells. The tree as agy 1.5.17 draws it:
# MCP servers as npm and uv, never a shell; each tool call as
# `bash -c CMD`, whatever its command line says (an "mcp" or ".server" in it
# is no server). The hook runs as a child too and never counts.
mkproc 680 1 agy 8717628 S agy
mkproc 681 680 klepsydra-fleet 8717701 S bash "$hook"
mkproc 682 680 npm 8717630 S npm exec @playwright/mcp@latest --browser chrome
mkproc 684 680 uv 8717632 S uv run --quiet --directory /home/user/.gemini/config/plugins/epistole python -m epistole.server
mkproc 683 680 bash 8717631 S bash -c "make test-mcp"
mkproc 685 680 bash 8717633 S bash -c "python3 -m http.server"
mkdir -p "$work/proc/680/task/680"
printf '%s ' 681 682 683 684 685 >"$work/proc/680/task/680/children"
rm -f "$file"
fire session-start.json '.engine = "agy"' KLEPSYDRA_PID=681
fire user-prompt.json '.engine = "agy"' KLEPSYDRA_PID=681
fire stop.json '.engine = "agy" | del(.background_tasks)' KLEPSYDRA_PID=681
check "#416: agy's two live calls count, its MCP servers and the hook do not; the turn stays working" "$(field '[.state, .reason, .shells_live]')" '["working","background",2]'
printf '%s ' 681 682 684 >"$work/proc/680/task/680/children"
fire stop.json '.engine = "agy" | del(.background_tasks)' KLEPSYDRA_PID=681
check "#416: no call left, only servers: the turn is done" "$(field '[.state, .reason, .shells_live]')" '["done",null,0]'
rm -rf -- "${work:?}/proc/680" "${work:?}/proc/681" "${work:?}/proc/682" "${work:?}/proc/683" "${work:?}/proc/684" "${work:?}/proc/685"

echo "lock folder (#517)"
# One folder per host and boot in the state folder, whatever XDG_RUNTIME_DIR
# says, so a launch before logind made the runtime folder and one after share one lock.
lsid() { printf '%08d-0000-4000-8000-0000000005170' "$1" | cut -c1-36; }
lb=0b6e1c5a-1111-4222-8333-444455556666
lrun="$work/state/run-testhost-$lb"
check "#517: the sourced hook locks in this host's and boot's folder" "$LOCK" "$lrun/klepsydra-fleet-$UID.lock"
check "#517: it and the folder above it are mode 0700" "$(stat -c %a -- "$lrun" "$work/state" | paste -sd' ')" "700 700"
# shellcheck disable=SC2016 # the inner shell expands its own variables
ld() { # [env args...]: lock_dir's status and LOCK_DIR, in a fresh shell on boot_file's boot
  env "$@" KLEPSYDRA_DIR="$work/ld-dir" bash -c 'source "$1" </dev/null; lock_dir; printf "%s %s" "$?" "$LOCK_DIR"' _ "$hook"
}
# shellcheck disable=SC2016 # the inner shell expands its own variables
lw() { # [env args...]: lock_dir's status and LOCK_WHY, the reason it gives
  env "$@" LC_ALL=C KLEPSYDRA_DIR="$work/ld-dir" bash -c 'source "$1" </dev/null; lock_dir; printf "%s %s" "$?" "$LOCK_WHY"' _ "$hook"
}
mkdir -m 775 "$work/gw-run"
check "#517 B2: a missing, a foreign or a group-writable XDG_RUNTIME_DIR moves no lock" \
  "$(ld XDG_RUNTIME_DIR="$work/none"); $(ld XDG_RUNTIME_DIR=/usr); $(ld XDG_RUNTIME_DIR="$work/gw-run"); $(ld -u XDG_RUNTIME_DIR)" \
  "0 $lrun; 0 $lrun; 0 $lrun; 0 $lrun"
check "#518: a folder it can use gives no reason" "$(lw)" "0 "
check "#517: by default the folder is HOME's" "$(ld -u KLEPSYDRA_STATE HOME="$work/h")" \
  "0 $work/h/.local/state/klepsydra/run-testhost-$lb"
# Without HOME, bash's ~ is the password file's home. Only the block runs, with
# a mkdir that only logs (to fd 3) and fails, so the real home is never written.
pwhome=$(getent passwd "$UID" | cut -d: -f6)
# shellcheck disable=SC2016 # the inner shell expands its own variables
check "#517: with HOME unset the folder is the password file's home's" \
  "$(env -u HOME -u KLEPSYDRA_STATE bash -c 'eval "$(sed -n "/^# --- lock dir/,/^# --- end lock dir ---\$/p" "$1")"
    mkdir() { printf "%s\n" "${@: -1}" >&3; return 1; }; lock_dir 3>&1; echo "rc=$? [$LOCK_DIR] $LOCK_WHY"' _ "$hook" |
    grep -c "^$pwhome/.local/state\(/klepsydra/run-testhost-$lb\)\?$\|^rc=1 \[\] cannot make $pwhome/.local/state/klepsydra\(/run-testhost-$lb\)\?$")" "2"
check "#517: a relative KLEPSYDRA_STATE is refused" "$(ld KLEPSYDRA_STATE=state)" "1 "
check "#518: and says so" "$(lw KLEPSYDRA_STATE=state)" "1 the state folder 'state' is not an absolute path"
check "#518 review: / is refused as /" "$(lw KLEPSYDRA_STATE=/); $(lw KLEPSYDRA_STATE=//)" "1 the state folder cannot be /; 1 the state folder cannot be /"
ln -s "$work/state" "$work/state-link"
check "#517 N4: a symlinked state folder is refused" "$(ld KLEPSYDRA_STATE="$work/state-link")" "1 "
check "#518: and says so" "$(lw KLEPSYDRA_STATE="$work/state-link")" "1 $work/state-link is a symlink"
: >"$work/s-file"
check "#518: a state folder that is a file is refused, and says so" "$(lw KLEPSYDRA_STATE="$work/s-file")" "1 $work/s-file is not a folder"
mkdir -m 700 "$work/s-runlink" "$work/s-target"
ln -s "$work/s-target" "$work/s-runlink/run-testhost-$lb"
check "#517 N4: a symlinked boot folder is refused, even to a folder of ours" "$(ld KLEPSYDRA_STATE="$work/s-runlink")" "1 "
check "#518: and says so" "$(lw KLEPSYDRA_STATE="$work/s-runlink")" "1 $work/s-runlink/run-testhost-$lb is a symlink"
mkdir -m 700 "$work/s-ro" "$work/s-ro/run-testhost-$lb"; chmod 500 "$work/s-ro/run-testhost-$lb"
check "#518: a boot folder it cannot write to is refused, and says so" "$(lw KLEPSYDRA_STATE="$work/s-ro")" \
  "1 $work/s-ro/run-testhost-$lb is not writable (mode dr-x------)"
chmod 700 "$work/s-ro/run-testhost-$lb"
# The reason mkdir gives is passed on: a full disk is not a symlink.
mkdir -m 700 "$work/s-full"
# shellcheck disable=SC2016 # the inner shell expands its own variables
check "#518: a boot folder mkdir cannot make says mkdir's reason" \
  "$(KLEPSYDRA_STATE="$work/s-full" bash -c 'eval "$(sed -n "/^# --- lock dir/,/^# --- end lock dir ---\$/p" "$1")"
    mkdir() { printf "mkdir: cannot create directory %s: No space left on device\n" "${@: -1}" >&2; return 1; }
    lock_dir; printf "%s %s" "$?" "$LOCK_WHY"' _ "$hook")" "1 cannot make $work/s-full/run-testhost-$lb: No space left on device"
# Another caller's mkdir winning the race is no refusal: the folder is there.
# State folder race: two callers, the loser sees "File exists" but the folder is there.
rm -rf "$work/s-base-race"
# shellcheck disable=SC2016 # the inner shell expands its own variables
check "#518: a state folder another caller made first is used" \
  "$(KLEPSYDRA_STATE="$work/s-base-race" bash -c 'eval "$(sed -n "/^# --- lock dir/,/^# --- end lock dir ---\$/p" "$1")"
    mkdir() { command mkdir "$@"; [[ $1 == -p ]] && return 0; echo "mkdir: cannot create directory: File exists" >&2; return 1; }
    lock_dir; printf "%s %s|%s" "$?" "$LOCK_DIR" "$LOCK_WHY"' _ "$hook")" "0 $work/s-base-race/run-testhost-$lb|"
mkdir -m 700 "$work/s-race"
# shellcheck disable=SC2016 # the inner shell expands its own variables
check "#518: a boot folder another caller made first is used" \
  "$(KLEPSYDRA_STATE="$work/s-race" bash -c 'eval "$(sed -n "/^# --- lock dir/,/^# --- end lock dir ---\$/p" "$1")"
    mkdir() { command mkdir "$@"; echo "mkdir: cannot create directory: File exists" >&2; return 1; }
    lock_dir; printf "%s %s|%s" "$?" "$LOCK_DIR" "$LOCK_WHY"' _ "$hook")" "0 $work/s-race/run-testhost-$lb|"
# /tmp is root's: lock_dir neither locks in it nor makes a folder there. The
# boot is a fresh one, so no other run's folder is touched.
fboot="$work/boot-foreign"; cat /proc/sys/kernel/random/uuid >"$fboot"; fb=$(<"$fboot")
if [[ ! -O /tmp ]]; then
  check "#517 N4: a foreign state folder is refused, and nothing is made in it" \
    "$(ld KLEPSYDRA_BOOT_ID="$fboot" KLEPSYDRA_STATE=/tmp)|$([[ -e /tmp/run-testhost-$fb ]] && echo made)" "1 |"
  check "#518: and says so" "$(lw KLEPSYDRA_BOOT_ID="$fboot" KLEPSYDRA_STATE=/tmp)" "1 /tmp belongs to another user"
  mkdir -m 700 "/tmp/run-testhost-$fb"
  check "#517 N4: and refused with this boot's folder already in it" \
    "$(ld KLEPSYDRA_BOOT_ID="$fboot" KLEPSYDRA_STATE=/tmp)" "1 "
  rm -rf -- "/tmp/run-testhost-${fb:?}"
else echo "skip: /tmp is this user's, so it is no foreign folder"; fi
# A boot folder someone else owns: root makes one with sudo; without sudo, a
# user namespace shows a bind of /etc (root's, unmapped there) as nobody's.
userns=0
unshare -rm true 2>/dev/null && userns=1
mkdir -m 700 "$work/s-foreign"
if sudo -n install -d -m 700 -o root "$work/s-foreign/run-testhost-$lb" 2>/dev/null; then
  check "#517 N4: a foreign boot folder is refused" "$(ld KLEPSYDRA_STATE="$work/s-foreign")" "1 "
  check "#518: and says so" "$(lw KLEPSYDRA_STATE="$work/s-foreign")" "1 $work/s-foreign/run-testhost-$lb belongs to another user"
  sudo -n rm -rf -- "${work:?}/s-foreign/run-testhost-$lb"
elif (( userns )); then
  mkdir -m 700 "$work/s-foreign/run-testhost-$lb"
  # shellcheck disable=SC2016 # the inner shell expands its own variables
  check "#517 N4: a foreign boot folder is refused, and says so (user namespace)" \
    "$(LC_ALL=C KLEPSYDRA_DIR="$work/ld-dir" KLEPSYDRA_STATE="$work/s-foreign" unshare -rm bash -c 'mount --rbind /etc "$2" || exit 9
      source "$1" </dev/null; lock_dir; printf "%s %s|%s" "$?" "$LOCK_WHY" "$LOCK_DIR"' _ "$hook" "$work/s-foreign/run-testhost-$lb")" \
    "1 $work/s-foreign/run-testhost-$lb belongs to another user|"
else echo "skip: neither sudo nor a user namespace to make a foreign boot folder"; fi
# A read-only and a full disk, for real: tmpfs mounts in a user namespace.
if (( userns )); then
  mkdir -p "$work/mnt"
  # shellcheck disable=SC2016 # the inner shell expands its own variables
  udisk() { # tmpfs options: lock_dir on a fresh tmpfs, from a user namespace
    LC_ALL=C KLEPSYDRA_DIR="$work/ld-dir" unshare -rm bash -c 'mount -t tmpfs -o "$3,mode=700" tmpfs "$2" || exit 9
      source "$1" </dev/null; KLEPSYDRA_STATE=$2/state lock_dir; printf "%s %s" "$?" "$LOCK_WHY"' _ "$hook" "$work/mnt" "$1"
  }
  check "#518: a read-only HOME is refused, and says so" "$(udisk ro)" "1 cannot make $work/mnt/state: Read-only file system"
  check "#518: a full disk is refused, and says so" "$(udisk nr_inodes=2)" \
    "1 cannot make $work/mnt/state/run-testhost-$lb: No space left on device"
  # A boot folder that is there, on a file system remounted read-only.
  mkdir -m 700 "$work/s-rofs" "$work/s-rofs/run-testhost-$lb"
  # shellcheck disable=SC2016 # the inner shell expands its own variables
  check "#518: a boot folder on a read-only file system is refused, and says so" \
    "$(LC_ALL=C KLEPSYDRA_DIR="$work/ld-dir" unshare -rm bash -c 'mount --bind "$2" "$2" && mount -o remount,bind,ro "$2" || exit 9
      source "$1" </dev/null; KLEPSYDRA_STATE=$2 lock_dir; printf "%s %s" "$?" "$LOCK_WHY"' _ "$hook" "$work/s-rofs")" \
    "1 $work/s-rofs/run-testhost-$lb cannot be written (a read-only file system, or locked)"
else echo "skip: no user namespace for a read-only or full tmpfs"; fi
# Making this boot's folder removes this host's folders of boots that ended
# (last changed before this boot began), and nothing else: never a look-alike,
# a link, its target or another host's folder (a HOME two machines share).
pb="$work/s-prune"; mkdir -m 700 "$pb" && mkdir -m 700 "$pb/run-testhost-$(lsid 1)" "$pb/run-testhost-$(lsid 6)" "$pb/run-notes" \
  "$pb/run-testhost-unknown" "$pb/run-other-$(lsid 8)" "$pb/run-$(lsid 9)" "$pb/keep" "$work/p-target"
: >"$pb/run-testhost-$(lsid 1)/klepsydra-fleet-$UID.lock"; : >"$work/p-target/x"
ln -s "$work/p-target" "$pb/run-testhost-$(lsid 2)"
touch -h -d @1000000000 "$pb/run-testhost-$(lsid 1)" "$pb/run-testhost-$(lsid 2)" "$pb/run-notes" "$pb/run-testhost-unknown" \
  "$pb/run-other-$(lsid 8)" "$pb/run-$(lsid 9)" "$pb/keep"
check "#517: a new boot's folder is made" "$(ld KLEPSYDRA_STATE="$pb")" "0 $pb/run-testhost-$lb"
check "#517: and an ended boot's goes, but not a live one, a look-alike, a link or its target, nor another host's" \
  "$(for n in "run-testhost-$(lsid 1)" "run-testhost-$(lsid 6)" run-notes run-testhost-unknown keep "run-testhost-$(lsid 2)" \
    "run-other-$(lsid 8)" "run-$(lsid 9)"; do [[ -e $pb/$n || -L $pb/$n ]] && printf '%s ' kept || printf '%s ' gone; done
    [[ -e $work/p-target/x ]] && echo target)" \
  "gone kept kept kept kept kept kept kept target"
# A second machine on this HOME, booted after this one's folder last
# changed, makes its own folder and leaves this host's live one.
touch -d @1000000000 "$pb/run-testhost-$lb"
cat /proc/sys/kernel/random/uuid >"$work/boot-other"; printf 'other\n' >"$work/host-other"
check "#518 N1: another host never removes this host's live folder, however old" \
  "$(ld KLEPSYDRA_STATE="$pb" KLEPSYDRA_BOOT_ID="$work/boot-other" KLEPSYDRA_HOSTNAME="$work/host-other")|$([[ -d $pb/run-testhost-$lb ]] && echo kept)" \
  "0 $pb/run-other-$(<"$work/boot-other")|kept"
pu="$work/s-unknown"; mkdir -m 700 "$pu" "$pu/run-testhost-$(lsid 7)" "$pu/run-unknown-$(lsid 7)"
touch -d @1000000000 "$pu/run-testhost-$(lsid 7)" "$pu/run-unknown-$(lsid 7)"
printf 'not a boot id\n' >"$work/boot-bad"
check "#517: an unreadable boot locks in run-<host>-unknown, and removes no boot's folder" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_BOOT_ID="$work/boot-bad") $([[ -d $pu/run-testhost-$(lsid 7) ]] && echo kept)" "0 $pu/run-testhost-unknown kept"
printf 'not a host!\n' >"$work/host-bad"
mkdir -m 700 "$pu/run-_-$(lsid 7)"; touch -d @1000000000 "$pu/run-_-$(lsid 7)"
check "#518 N1: an unusable hostname locks in run-_-<boot>, and removes no folder" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_HOSTNAME="$work/host-bad") $([[ -d $pu/run-_-$(lsid 7) ]] && echo kept)" "0 $pu/run-_-$lb kept"
# A host really named unknown prunes its own ended boots, never the folders of
# hosts whose names were unusable.
printf 'unknown\n' >"$work/host-unknown"; cat /proc/sys/kernel/random/uuid >"$work/boot-u"
check "#518 review: a host named unknown leaves the unusable hosts' folders" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_HOSTNAME="$work/host-unknown" KLEPSYDRA_BOOT_ID="$work/boot-u" | cut -c1-2)$([[ -d $pu/run-_-$(lsid 7) ]] && echo kept)$([[ -d $pu/run-unknown-$(lsid 7) ]] || echo ' own pruned')" \
  "0 kept own pruned"
# Hostname boundaries: valid hostname with dots and dashes, invalid names fall back to _
printf 'node-1.example.com\n' >"$work/host-fqdn"
check "#518: a domain-style hostname is valid" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_HOSTNAME="$work/host-fqdn")" "0 $pu/run-node-1.example.com-$lb"
printf 'trailing-dash-\n' >"$work/host-dash"
check "#518: a hostname with trailing dash is unusable" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_HOSTNAME="$work/host-dash")" "0 $pu/run-_-$lb"
h254=$(printf 'a%.0s' {1..254})
printf '%s\n' "$h254" >"$work/host-254"
check "#518: a 254-character hostname is unusable" \
  "$(ld KLEPSYDRA_STATE="$pu" KLEPSYDRA_HOSTNAME="$work/host-254")" "0 $pu/run-_-$lb"
mkdir -m 775 "$work/s-gw"
check "#517 review: a state folder others can write to is refused, and no boot folder made in it" \
  "$(ld KLEPSYDRA_STATE="$work/s-gw")|$(find "$work/s-gw" -mindepth 1 | wc -l)" "1 |0"
check "#518: and says so" "$(lw KLEPSYDRA_STATE="$work/s-gw")" "1 $work/s-gw is writable by its group or others (mode 775)"
# The hook: never waits, never prints, and with no folder of its own writes nothing.
s=$EPOCHREALTIME
out=$(fire user-prompt.json ".session_id = \"$(lsid 3)\"" XDG_RUNTIME_DIR="$work/not-yet" 2>&1); rc=$?
e=$EPOCHREALTIME
check "#517 B1: a runtime folder not made yet: the hook writes at once, silently" \
  "$rc|$out|$([[ -f $dir/fleet/$(lsid 3).json ]] && echo written)|$(( (${e/./} - ${s/./}) < 3000000 ))" "0||written|1"
check "#518: and a hook that locks leaves no trace" "$([[ -e $dir/lock-refused ]] && echo trace)" ""
out=$(fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/state-link" 2>&1); rc=$?
check "#517: no lock folder of its own: exit 0, silent, nothing written" \
  "$rc|$out|$([[ -e $dir/fleet/$(lsid 4).json ]] && echo written)" "0||"
# ...but one line saying why, for fleet doctor, at most every 600 s.
check "#518: and one line in lock-refused saying when and why" "$(cat "$dir/lock-refused" 2>/dev/null)" "$now $work/state-link is a symlink"
fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-gw" KLEPSYDRA_NOW=$((now + 599)) >/dev/null 2>&1
check "#518: a second refusal within 600 s writes nothing more" "$(cat "$dir/lock-refused")" "$now $work/state-link is a symlink"
fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-gw" KLEPSYDRA_NOW=$((now + 600)) >/dev/null 2>&1
check "#518: one 600 s on replaces it" "$(cat "$dir/lock-refused")" "$((now + 600)) $work/s-gw is writable by its group or others (mode 775)"
printf '%s junk\n' $((now + 5000)) >"$dir/lock-refused"
fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-gw" >/dev/null 2>&1
check "#518: one stamped in the future (a clock step) is replaced" "$(cut -d' ' -f1 "$dir/lock-refused")" "$now"
# A folder it can use but a lock it cannot open: traced too.
mkdir -m 700 "$work/s-badlock" "$work/s-badlock/run-testhost-$lb" "$work/s-badlock/run-testhost-$lb/klepsydra-fleet-$UID.lock"
rm -f -- "$dir/lock-refused"
fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-badlock" >/dev/null 2>&1
check "#518: a lock it cannot open: nothing written, traced" \
  "$([[ -e $dir/fleet/$(lsid 4).json ]] && echo written)|$(cat "$dir/lock-refused" 2>/dev/null)" \
  "|$now cannot open $work/s-badlock/run-testhost-$lb/klepsydra-fleet-$UID.lock"
rm -f -- "$dir/lock-refused"
ln -s "$work/p-target/x" "$dir/lock-refused"
fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-gw" >/dev/null 2>&1
check "#518: a symlink planted as the trace is not written through" "$(cat "$work/p-target/x")" ""
rm -f -- "$dir/lock-refused"
: >"$work/p-target/x"
jq -c --arg cwd "$wt" --arg sid "$(lsid 4)" '.cwd = $cwd | .session_id = $sid' "$fixtures/user-prompt.json" >"$work/up-trace.json"
# shellcheck disable=SC2016 # the child shell expands its own variables
out=$(env KLEPSYDRA_DIR="$dir" KLEPSYDRA_STATE="$work/state-link" KLEPSYDRA_NOW="$now" KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_PID=600 \
  XDG_RUNTIME_DIR="$work/no-runtime" KLEPSYDRA_CAST="$work/test-cast.json" \
  KLEPSYDRA_BOOT_ID="$boot_file" TMUX= TMUX_PANE= WSL_DISTRO_NAME= CLAUDE_CONFIG_DIR="$work/nocfg" \
  FLEET_STATE="$work/fleet-state" KLEPSYDRA_AGENT= KLEPSYDRA_ASK_WATCH=0 \
  bash -c 'ln -s "$1" "$KLEPSYDRA_DIR/lock-refused.$$.tmp"; exec bash "$2" <"$3"' \
  _ "$work/p-target/x" "$hook" "$work/up-trace.json" 2>&1); rc=$?
check "#518 r4: a symlink at the temp name is not written through" "$rc|$out|$(cat "$work/p-target/x")" "0||"
rm -f -- "$dir/lock-refused" "$dir/lock-refused."*".tmp"
mkdir -p "$work/ro-data/dev.ajsoftworks.klepsydra"
chmod 500 "$work/ro-data/dev.ajsoftworks.klepsydra"
out=$(fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_DIR="$work/ro-data/dev.ajsoftworks.klepsydra" KLEPSYDRA_STATE="$work/state-link" 2>&1); rc=$?
check "#518 r4: unwritable data dir: silent, no trace, no tmp" \
  "$rc|$out|$(find "$work/ro-data/dev.ajsoftworks.klepsydra" -mindepth 1 | wc -l)" "0||0"
chmod 700 "$work/ro-data/dev.ajsoftworks.klepsydra"
mkdir -p "$work/other-data"
out=$(fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_DIR="$work/other-data" KLEPSYDRA_STATE="$work/state-link" 2>&1); rc=$?
check "#518 r4: a data dir with another name gets no trace" \
  "$rc|$out|$([[ -e $work/other-data/lock-refused ]] && echo trace)" "0||"
mkdir -p "$work/full-trace/dev.ajsoftworks.klepsydra"
( KLEPSYDRA_DIR="$work/full-trace/dev.ajsoftworks.klepsydra"; trap '' XFSZ; ulimit -f 0; lock_trace "x" ) 2>/dev/null
check "#518 r4: lock_trace: a failed write leaves no tmp file" \
  "$(find "$work/full-trace/dev.ajsoftworks.klepsydra" -name '*.tmp' | wc -l)" "0"
mkfifo "$dir/lock-refused"
s=$EPOCHREALTIME
out=$(FIRE_TIMEOUT=5 fire user-prompt.json ".session_id = \"$(lsid 4)\"" KLEPSYDRA_STATE="$work/s-gw" 2>&1); rc=$?
e=$EPOCHREALTIME
check "#518 review: a FIFO planted as the trace neither hangs the hook nor is written" \
  "$rc|$out|$(( (${e/./} - ${s/./}) < 3000000 ))|$([[ -p $dir/lock-refused ]] && echo fifo)" "0||1|fifo"
rm -f -- "$dir/lock-refused"
# B3: an installed copy stands alone, with no fleet/lib.sh anywhere to find.
mkdir -p "$work/solo"; cp "$hook" "$work/solo/klepsydra-fleet.sh"
out=$(hook="$work/solo/klepsydra-fleet.sh" fire user-prompt.json ".session_id = \"$(lsid 5)\"" FLEET_BIN="$work/none" HOME="$work/h" 2>&1); rc=$?
check "#517 B3: a copy alone in a folder still writes, silently" \
  "$rc|$out|$([[ -f $dir/fleet/$(lsid 5).json ]] && echo written)" "0||written"

echo "bad input"
out=$(KLEPSYDRA_DIR="$dir" bash "$hook" <"$fixtures/malformed.json"); rc=$?
check "malformed: exit 0" "$rc" "0"
check "malformed: silent" "$out" ""
fire user-prompt.json '.session_id = "../../evil"'
check "a session id that is not a uuid writes nothing" "$(find "$work" -name 'evil*' | wc -l)" "0"
out=$(fire user-prompt.json '.' KLEPSYDRA_DIR=/proc/nonexistent); rc=$?
check "unwritable dir: exit 0" "$rc" "0"
check "no tmp litter" "$(find "$dir" -name '*.tmp' | wc -l)" "0"
mkdir -p "$work/full"
# shellcheck disable=SC1090
( source "$hook"; trap '' XFSZ; ulimit -f 0; write_atomic "$work/full/x.json" '{}' ) 2>/dev/null
check "a failed write leaves no tmp file" "$(find "$work/full" -type f | wc -l)" "0"

echo "concurrency"
rm -f "$file"
now=1792354000 fire session-start.json
for i in $(seq 1 12); do mkdir -p "$repos/c$i/.git"; done
for i in $(seq 1 12); do
  now=$((1792354000 + i)) fire post-tool-edit.json ".tool_input.file_path = \"$repos/c$i/f\"" &
done
wait
check "parallel events: the file parses" "$(jq -e .v "$file" >/dev/null && echo ok)" "ok"
check "parallel events: no update lost" "$(field '.touched | length')" "6"
check "parallel events: where and touched are seven repos" \
  "$(field '[.where.repo] + [.touched[].repo] | unique | length')" "7"


echo "self-heal and heartbeat"
rm -f "$file"
now=1792355000
fire post-tool-bash.json
check "created from a tool event: working" "$(field '[.state, .state_at, .written_at]')" "[\"working\",$now,$now]"
check "tool output never recorded (created mid-turn)" "$(grep -c SECRET "$file")" "0"
jq -c '.face = "bm_george"' "$file" >"$work/n" && mv "$work/n" "$file" # its next event would give it one
touch -d @1 "$file"
now=1792355030
fire post-tool-bash.json
check "two events 30 s apart: one write" "$(mtime):$(field .written_at)" "1:1792355000"
now=1792355061
fire post-tool-bash.json
check "61 s apart: written_at moves" "$(field '[.written_at, .state_at]')" "[1792355061,1792355000]"
now=1792355062
fire user-prompt.json
now=1792355063
fire notification-idle.json
check "idle prompt right after a prompt: still working" "$(field .state)" '"working"'
turns_before_idle=$(field .turns)
now=1792355123
fire notification-idle.json
check "idle prompt: working becomes done" "$(field '[.state, .reason, .state_at]')" "[\"done\",null,$now]"
check "idle prompt: done, but no turn ended" "$(field .turns)" "$turns_before_idle"
fire permission-request.json
now=1792355130
fire notification-idle.json
check "idle prompt right after a request: still needs_you" "$(field .state)" '"needs_you"'
now=1792355200
fire notification-idle.json
check "idle prompt: needs_you becomes done" "$(field '[.state, .reason, .state_at]')" "[\"done\",null,$now]"
now=1792355090
fire stop-failure.json
now=1792355095
fire notification-idle.json
check "idle prompt leaves an error alone" "$(field .state)" '"error"'
fire session-end.json
now=1792355100
fire notification-idle.json
check "idle prompt leaves ended alone" "$(field .state)" '"ended"'

rm -f "$file"
now=1792355200
fire stop-failure.json '.last_assistant_message = ""'
check "failure with no text falls back to error_details" "$(field .error)" '"429 Too Many Requests"'
fire session-start.json '.source = "resume"'
check "resume clears the error" "$(field '[.state, .error]')" '["new",null]'

rm -f "$file"
fire post-tool-edit.json
check "edit input never recorded" "$(grep -c SECRET "$file")" "0"
rm -f "$file"
fire post-tool-notebook.json
check "notebook input never recorded" "$(grep -c SECRET "$file")" "0"

echo "pruning"
# Sessions in a scratch data dir, each a pid:start, a last event, and a beat age.
pd="$work/prune/dev.ajsoftworks.klepsydra"
pnow=1792400000
day=86400
mksession() { # id pid start last-event [beat-mtime]
  printf '{"v":1,"session_id":"%s","claude":{"pid":%s,"start":%s},"started_at":%s,"state_at":%s}\n' \
    "$1" "$2" "$3" "$4" "$4" >"$pd/fleet/$1.json"
  if [[ -n ${5:-} ]]; then printf 'name\t1\n' >"$pd/fleet/$1.beat"; touch -d "@$5" "$pd/fleet/$1.beat"; fi
}
id() { printf '%08d-0000-4000-8000-000000000000' "$1"; }
reset_prune() {
  rm -rf "$work/prune"
  mkdir -p "$pd/fleet"
  mksession "$(id 1)" 999 1 $((pnow - 2 * day))                  # gone, old: deleted
  mksession "$(id 2)" 500 8717628 $((pnow - 3 * day))            # live claude: kept
  mksession "$(id 3)" 500 1234 $((pnow - 3 * day))               # pid reused: deleted
  mksession "$(id 4)" 999 1 $((pnow - 3600))                     # gone, recent: kept
  mksession "$(id 5)" 999 1 $((pnow - 2 * day)) $((pnow - 60))   # beat still fresh: kept
  mksession "$(id 6)" 999 1 $((pnow - 2 * day)) $((pnow - 2 * day))  # gone, old, old beat: both deleted
  printf 'n\t1\n' >"$pd/fleet/$(id 7).beat"; touch -d "@$((pnow - 2 * day))" "$pd/fleet/$(id 7).beat"  # orphan, old
  printf 'n\t1\n' >"$pd/fleet/$(id 8).beat"                       # orphan, fresh
  touch -d "@$pnow" "$pd/fleet/$(id 8).beat"
  printf '{"v":1}' >"$pd/fleet/notes.json"; touch -d @1 "$pd/fleet/notes.json"  # not a session
  printf 'x' >"$pd/fleet/abc.beat"; touch -d @1 "$pd/fleet/abc.beat"
  printf 'not json' >"$pd/fleet/$(id 9).json"; touch -d @1 "$pd/fleet/$(id 9).json"  # unreadable
  ln -s "$pd/fleet/$(id 2).json" "$pd/fleet/$(id 10).json"           # a link
}
names() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort | tr '\n' ' '; }
listing() { names "$pd/fleet"; }
mkproc 501 1 claude 4321 Z claude
reset_prune
before=$(listing)

# Refusals first: none of these may delete anything.
prune_fleet "" "$pnow"; rc=$?
check "unset dir: refused" "$rc|$(listing)" "1|$before"
prune_fleet "prune/dev.ajsoftworks.klepsydra" "$pnow"; rc=$?
check "relative dir: refused" "$rc|$(listing)" "1|$before"
mkdir -p "$work/other/fleet" && cp "$pd/fleet/$(id 1).json" "$work/other/fleet/"
prune_fleet "$work/other" "$pnow"; rc=$?
check "wrong name: refused" "$rc|$(names "$work/other/fleet")" "1|$(id 1).json "
mv "$pd/fleet" "$work/real-fleet" && ln -s "$work/real-fleet" "$pd/fleet"
prune_fleet "$pd" "$pnow"; rc=$?
check "linked fleet dir: refused" "$rc|$(names "$work/real-fleet")" "1|$before"
rm "$pd/fleet" && mv "$work/real-fleet" "$pd/fleet"
prune_fleet "$pd" "not-a-time"; rc=$?
check "no clock: refused" "$rc|$(listing)" "1|$before"

prune_fleet "$pd/" "$pnow"; rc=$?
check "prune ran" "$rc" "0"
check "kept: live, recent, fresh beat, non-sessions, unreadable, link" "$(listing)" \
  "$(id 2).json $(id 4).json $(id 5).beat $(id 5).json $(id 8).beat $(id 9).json $(id 10).json abc.beat notes.json "
check "the linked file's target survives" "$(jq -r .session_id "$pd/fleet/$(id 2).json")" "$(id 2)"

reset_prune
mksession "$(id 11)" 501 4321 $((pnow - 2 * day))
prune_fleet "$pd" "$pnow"
check "a zombie is gone" "$([[ -e $pd/fleet/$(id 11).json ]] && echo kept || echo deleted)" "deleted"

# A link to a dead, old session is neither followed nor deleted.
reset_prune
printf '{"v":1,"claude":{"pid":999,"start":1},"started_at":1,"state_at":1}\n' >"$work/outside.json"
ln -s "$work/outside.json" "$pd/fleet/$(id 14).json"
printf x >"$work/outside.beat"; touch -d @1 "$work/outside.beat"
ln -s "$work/outside.beat" "$pd/fleet/$(id 15).beat"
prune_fleet "$pd" "$pnow"
check "linked session and beat files stay, targets untouched" \
  "$([[ -L $pd/fleet/$(id 14).json && -L $pd/fleet/$(id 15).beat && -e $work/outside.json && -e $work/outside.beat ]] && echo kept || echo gone)" "kept"

# written_at is last activity too.
reset_prune
printf '{"v":1,"claude":{"pid":999,"start":1},"started_at":%s,"state_at":%s,"written_at":%s}\n' \
  $((pnow - 3 * day)) $((pnow - 3 * day)) $((pnow - 60)) >"$pd/fleet/$(id 13).json"
prune_fleet "$pd" "$pnow"
check "a recent written_at keeps a dead session" "$([[ -e $pd/fleet/$(id 13).json ]] && echo kept || echo deleted)" "kept"

# Write litter: <uuid>.json.<digits>.tmp older than a day.
reset_prune
old=$((pnow - 2 * day))
printf x >"$pd/fleet/$(id 20).json.123.tmp"; touch -d "@$old" "$pd/fleet/$(id 20).json.123.tmp"
printf x >"$pd/fleet/$(id 21).json.123.tmp"; touch -d "@$((pnow - 60))" "$pd/fleet/$(id 21).json.123.tmp"
for n in notes.tmp "$(id 22).json.tmp" "$(id 22).json.12.tmp.bak" "$(id 22).json.1x.tmp" "x$(id 22).json.12.tmp"; do
  printf x >"$pd/fleet/$n"; touch -d "@$old" "$pd/fleet/$n"
done
ln -s "$pd/fleet/$(id 2).json" "$pd/fleet/$(id 23).json.9.tmp"
touch -h -d "@$old" "$pd/fleet/$(id 23).json.9.tmp"
prune_fleet "$pd" "$pnow"
check "old tmp removed" "$([[ -e $pd/fleet/$(id 20).json.123.tmp ]] && echo kept || echo deleted)" "deleted"
check "fresh tmp, other names and a linked tmp stay" "$(names "$pd/fleet" | tr ' ' '\n' | grep -c 'tmp')" "7"
check "the linked tmp's target survives" "$(jq -r .session_id "$pd/fleet/$(id 2).json")" "$(id 2)"

# More refusals and skips.
reset_prune
before=$(listing)
for bad in / // "$pd/../dev.ajsoftworks.klepsydra" "$pd/.." "$work/prune/x/../dev.ajsoftworks.klepsydra"; do
  prune_fleet "$bad" "$pnow"; rc=$?
  check "refused dir $bad" "$rc|$(listing)" "1|$before"
done
mkdir -p "$work/linked" && ln -s "$pd" "$work/linked/dev.ajsoftworks.klepsydra"
prune_fleet "$work/linked/dev.ajsoftworks.klepsydra" "$pnow"; rc=$?
check "a linked data dir: refused" "$rc|$(listing)" "1|$before"
prune_fleet "$pd//" "$pnow"; rc=$?
check "trailing slashes on the real name: pruned" "$rc|$([[ -e $pd/fleet/$(id 1).json ]] && echo kept || echo deleted)" "0|deleted"
rm -rf "$work/empty" && mkdir -p "$work/empty/dev.ajsoftworks.klepsydra/fleet"
prune_fleet "$work/empty/dev.ajsoftworks.klepsydra" "$pnow"; rc=$?
check "an empty fleet dir: nothing to do" "$rc" "0"
rm -rf "$work/empty/dev.ajsoftworks.klepsydra/fleet" && printf x >"$work/empty/dev.ajsoftworks.klepsydra/fleet"
prune_fleet "$work/empty/dev.ajsoftworks.klepsydra" "$pnow"; rc=$?
check "fleet as a regular file: left alone" "$rc|$(cat "$work/empty/dev.ajsoftworks.klepsydra/fleet")" "0|x"

reset_prune
printf '{"v":2,"claude":{"pid":999,"start":1},"started_at":1,"state_at":1}\n' >"$pd/fleet/$(id 16).json"
printf '{"v":1,"claude":{"pid":999,"start":1}}\n' >"$pd/fleet/$(id 17).json"
printf '{"v":1,"claude":{"pid":999,"start":1},"started_at":1}' >"$pd/fleet/$(id 18).json"  # no final newline
printf '{"v":1,"claude":{"pid":999,"start":1},"started_at":1}\n' >"$pd/fleet/$(id 19).json"
prune_fleet "$pd" "$pnow"
check "unknown v and no timestamps kept; a missing final newline does not hide the next file" \
  "$(for n in 16 17 18 19; do [[ -e $pd/fleet/$(id $n).json ]] && printf kept || printf gone; done)" "keptkeptgonegone"

# A process that is not Claude Code is not Claude Code, whatever its pid and start.
mkproc 502 1 vim 7777 S vim
reset_prune
mksession "$(id 24)" 502 7777 $((pnow - 2 * day))
prune_fleet "$pd" "$pnow"
check "a reused pid running another program is gone" "$([[ -e $pd/fleet/$(id 24).json ]] && echo kept || echo deleted)" "deleted"

# Heartbeat write litter.
reset_prune
printf x >"$pd/fleet/$(id 25).beat.55.tmp"; touch -d "@$((pnow - 2 * day))" "$pd/fleet/$(id 25).beat.55.tmp"
prune_fleet "$pd" "$pnow"
check "old beat tmp removed" "$([[ -e $pd/fleet/$(id 25).beat.55.tmp ]] && echo kept || echo deleted)" "deleted"

# A forged session file cannot name what gets deleted.
reset_prune
mkdir -p "$work/outside" && printf v >"$work/outside/victim" && printf v >"$work/outside/victim.beat"
jq -nc --arg p "0
$work/outside/victim	999	1	5
" '{v:1,claude:{pid:$p,start:1},started_at:1}' >"$pd/fleet/$(id 27).json"
jq -nc --arg p "0
$pd/fleet/$(id 2).json	999	1	5
" '{v:1,claude:{pid:$p,start:1},started_at:1}' >"$pd/fleet/$(id 28).json"
jq -nc --arg p "0
$(id 2).json	999	1	5
" '{v:1,claude:{pid:$p,start:"x"},started_at:1}' >"$pd/fleet/$(id 29).json"
out=$(prune_fleet "$pd" "$pnow" 2>&1); rc=$?
check "forged pid text: rc 0, no output" "$rc|$out" "0|"
check "forged paths delete nothing outside the glob" \
  "$(names "$work/outside")|$([[ -e $pd/fleet/$(id 2).json ]] && echo kept)" "victim victim.beat |kept"

# A file named like a stat line cannot turn a FIFO into a regular file, which
# the prune would then block on with the lock held.
reset_prune
mkfifo "$pd/fleet/$(id 40).json"
: >"$pd/fleet/zz.json"$'\n'"regular file|1|$(id 40).json"
# shellcheck disable=SC2016  # expanded by the inner shell
timeout 10 bash -c 'source "$1"; prune_fleet "$2" "$3"' _ "$hook" "$pd" "$pnow"; rc=$?
check "a stat line planted in a file name does not hang the prune" "$rc" "0"
check "the FIFO is left alone" "$([[ -p $pd/fleet/$(id 40).json ]] && echo kept)" "kept"

# Zero-byte beats and litter are files too.
reset_prune
: >"$pd/fleet/$(id 1).beat"; touch -d "@$((pnow - 2 * day))" "$pd/fleet/$(id 1).beat"
: >"$pd/fleet/$(id 30).beat"; touch -d "@$((pnow - 2 * day))" "$pd/fleet/$(id 30).beat"
: >"$pd/fleet/$(id 31).json.7.tmp"; touch -d "@$((pnow - 2 * day))" "$pd/fleet/$(id 31).json.7.tmp"
prune_fleet "$pd" "$pnow"
check "empty beat of a dead old session, empty orphan beat and empty tmp are pruned" \
  "$(for n in $(id 1).json $(id 1).beat $(id 30).beat $(id 31).json.7.tmp; do [[ -e $pd/fleet/$n ]] && printf kept || printf gone; done)" "gonegonegonegone"

stamp="$LOCK_DIR/klepsydra-fleet-$UID.pruned"
reset_prune; rm -f "$stamp"
out=$(fire session-start.json ".session_id = \"$(id 12)\"" KLEPSYDRA_DIR="$pd" KLEPSYDRA_NOW="$pnow"); rc=$?
check "session start prunes" "$([[ -e $pd/fleet/$(id 1).json ]] && echo kept || echo deleted)" "deleted"
check "the prune path prints nothing and exits 0" "$rc|$out" "0|"
check "session start writes its own file" "$(jq -r .state "$pd/fleet/$(id 12).json")" "new"
reset_prune
fire session-start.json ".session_id = \"$(id 12)\"" KLEPSYDRA_DIR="$pd" KLEPSYDRA_NOW="$((pnow + 60))"
check "no second prune within the hour" "$([[ -e $pd/fleet/$(id 1).json ]] && echo kept || echo deleted)" "kept"
fire session-start.json ".session_id = \"$(id 12)\"" KLEPSYDRA_DIR="$pd" KLEPSYDRA_NOW="$((pnow + 3600))"
check "prunes again after an hour" "$([[ -e $pd/fleet/$(id 1).json ]] && echo kept || echo deleted)" "deleted"
reset_prune; rm -f "$stamp"
fire user-prompt.json ".session_id = \"$(id 12)\"" KLEPSYDRA_DIR="$pd" KLEPSYDRA_NOW="$pnow"
check "other events do not prune" "$([[ -e $pd/fleet/$(id 1).json ]] && echo kept || echo deleted)" "kept"

# A resumed session (dead, over a day idle) is written before the prune looks.
reset_prune; rm -f "$stamp"
printf '{"v":1,"session_id":"%s","claude":{"pid":999,"start":1},"started_at":%s,"state_at":%s,"state":"done"}\n' \
  "$(id 26)" $((pnow - 5 * day)) $((pnow - 5 * day)) >"$pd/fleet/$(id 26).json"
fire session-start.json ".session_id = \"$(id 26)\"" KLEPSYDRA_DIR="$pd" KLEPSYDRA_NOW="$pnow"
check "a resumed old session keeps its history" "$(jq -r .started_at "$pd/fleet/$(id 26).json" 2>&1)" "$((pnow - 5 * day))"

echo "background work"
A=abd38d40cac785715 B=biwpk3ab6
bg() { field '[(.background // [])[] | "\(.kind):\(.id)"] | join(",")'; }
rm -f "$file"
now=1792356000
fire session-start.json
fire user-prompt.json
check "no background work: no field" "$(field 'has("background")')" "false"
now=1792356001 fire post-tool-bash-background.json
check "a background shell is added by its task id" "$(bg)" "\"shell:$B\""
check "added at its time" "$(field '.background[0].at')" "1792356001"
now=1792356002 fire subagent-start.json
check "a subagent start adds the agent" "$(bg)" "\"shell:$B,agent:$A\""
now=1792356003 fire post-tool-agent-background.json
check "the async launch of a known agent adds nothing" "$(bg)" "\"shell:$B,agent:$A\""
now=1792356004 fire post-tool-bash.json
check "a foreground shell adds nothing" "$(bg)" "\"shell:$B,agent:$A\""
check "working during the turn, no reason" "$(field '[.state, .reason]')" '["working",null]'
now=1792356005 fire stop.json '.background_tasks = null'
check "stop with work out: working in background" "$(field '[.state, .reason, .state_at]')" '["working","background",1792356005]'
check "stop with work out: the reply is kept" "$(field .reply.at)" "1792356005"
now=1792356010 fire notification-idle.json
now=1792356100 fire notification-idle.json
check "idle prompt with work out: still working" "$(field '[.state, .reason]')" '["working","background"]'
now=1792356200 fire post-tool-bash.json ".agent_id = \"$A\""
check "the subagent's own event refreshes its time" "$(field "[.background[] | select(.id == \"$A\") | .at][0]")" "1792356200"
check "a shell's time never moves" "$(field "[.background[] | select(.id == \"$B\") | .at][0]")" "1792356001"
now=1792356230 fire post-tool-bash.json ".agent_id = \"$A\""
check "refreshed at most once a minute" "$(field "[.background[] | select(.id == \"$A\") | .at][0]")" "1792356200"
now=1792356300 fire subagent-stop.json
check "a subagent stop removes it" "$(bg)" "\"shell:$B\""
check "a subagent's reply is not the session's" "$(grep -c SUBAGENT-REPLY "$file")" "0"
check "still working in background" "$(field '[.state, .reason]')" '["working","background"]'
now=1792356310 fire task-notification-background.json
check "its notification starts a turn" "$(field '[.state, .reason]')" '["working",null]'
check "and keeps AJ's prompt" "$(field .prompt.text | grep -c task-notification)" "0"
now=1792356320 fire stop.json '.background_tasks = null'
check "the shell still out keeps it working" "$(field '[.state, .reason]')" '["working","background"]'
now=1792356330 fire user-prompt.json ".prompt = \"<task-notification>\n<task-id>$B</task-id>\n<status>completed</status>\n</task-notification>\""
check "a shell's notification removes it" "$(field 'has("background")')" "false"
now=1792356340 fire stop.json '.background_tasks = null'
check "stop with nothing out: done" "$(field '[.state, .reason]')" '["done",null]'

# Every removal path, one entry at a time.
now=1792356400 fire user-prompt.json
fire post-tool-bash-background.json
now=1792356401 fire post-tool-task-stop.json
check "TaskStop removes the shell" "$(bg)" '""'
fire post-tool-bash-background.json
fire post-tool-task-stop.json '.tool_name = "KillShell" | .tool_input = {shell_id: "biwpk3ab6"} | .tool_response = "Killed"'
check "KillShell removes it by shell_id" "$(bg)" '""'
fire post-tool-bash-timed-out.json
check "a shell moved to the background at its timeout is added" "$(bg)" '"shell:bfc4dro89"'
fire post-tool-task-stop.json '.tool_input = {task_id: "bfc4dro89"} | .tool_response = {task_id: "bfc4dro89"}'
fire post-tool-bash-timed-out.json '.tool_response |= (del(.timedOutAfterMs) | .backgroundedToDeliverMessage = true)'
check "and one moved there to deliver a message" "$(bg)" '"shell:bfc4dro89"'
fire post-tool-task-stop.json '.tool_input = {task_id: "bfc4dro89"} | .tool_response = {task_id: "bfc4dro89"}'
fire post-tool-bash-timed-out.json '.tool_response.backgroundTaskId = null'
check "a foreground shell that finished adds nothing" "$(bg)" '""'
fire post-tool-bash-background.json '.tool_response.backgroundTaskId = null'
check "no task id: the tool use id stands in" "$(bg)" '"shell:toolu_01G3isFBmhUydH4YMNewPyaP"'
fire user-prompt.json '.prompt = "<task-notification>\n<tool-use-id>toolu_01G3isFBmhUydH4YMNewPyaP</tool-use-id>\n<status>completed</status>\n</task-notification>"'
check "and its notification's tool use id removes it" "$(bg)" '""'
fire post-tool-bash-background.json
fire subagent-start.json
fire user-prompt.json ".prompt = \"<task-notification><task-id>$A</task-id></task-notification>\n<task-notification><task-id>$B</task-id></task-notification>\""
check "several notifications in one prompt remove each" "$(bg)" '""'
fire post-tool-bash-background.json
fire user-prompt.json ".prompt = \"why did <task-id>$B</task-id> fire?\""
check "a task id outside a notification removes nothing" "$(bg)" "\"shell:$B\""
fire subagent-start.json
now=1792356410 fire session-start.json '.source = "compact"'
check "compaction keeps the work out" "$(bg)" "\"shell:$B,agent:$A\""
now=1792356420 fire session-end.json
check "session end clears it" "$(field '[has("background"), .state]')" '[false,"ended"]'
now=1792356430 fire session-start.json '.source = "resume"'
fire user-prompt.json
fire post-tool-bash-background.json
now=1792356440 fire session-start.json '.source = "resume"'
check "a new process starts with none" "$(field 'has("background")')" "false"


# The shells Claude Code still runs cap the set. The hook's own sh (550)
# is a child too, and never counts; MCP servers are not shells.
kids() { mkdir -p "$work/proc/500/task/500"; printf '%s\n' "$*" >"$work/proc/500/task/500/children"; }
mkproc 901 500 bash 8717800 S /bin/bash -c "make test"
mkproc 902 500 bash 8717801 S /bin/bash -c "sleep 60"
mkproc 903 500 node 8717802 S node mcp-server.js
fire user-prompt.json
now=1792356450 fire post-tool-bash-background.json '.tool_response.backgroundTaskId = "s1"'
now=1792356451 fire post-tool-bash-background.json '.tool_response.backgroundTaskId = "s2"'
now=1792356452 fire post-tool-bash-background.json '.tool_response.backgroundTaskId = "s3"'
check "#167: without /proc's children list the set stands" "$(bg)" '"shell:s1,shell:s2,shell:s3"'
kids 550 901 902 903
fire post-tool-bash.json
check "#167: three background runs, two shells alive: all kept (a count cannot say which ended), two recorded live (the hook's sh and an MCP server do not count)" "$(bg) $(field .shells_live)" '"shell:s1,shell:s2,shell:s3" 2'
fire subagent-start.json
kids 550 903
fire post-tool-bash.json
check "#167: none alive: every shell goes, an agent stays" "$(bg) $(field .shells_live)" "\"agent:$A\" 0"
kids 550 901 902
now=1792356460 fire post-tool-bash-background.json '.tool_response.backgroundTaskId = "s4"'
check "#167: more shells alive than the set names (a foreground call) adds none" "$(bg)" "\"agent:$A,shell:s4\""
kids 550 903
fire stop-background.json
check "#167 review 2: a Stop's own list stands even when no shell runs (a job exec'd into a program)" "$(field '[.background[] | select(.kind == "shell")] | length > 0')" "true"
check "#167 review 3: and no live count caps it on the card" "$(field 'has("shells_live")')" "false"
mkproc 904 500 bash 8717803 Z bash
mkproc 905 500 bwrap 8717804 S bwrap --ro-bind / / bash -c "make test"
mkproc 906 500 dash 8717805 S /bin/sh -c "keryx hook"
mkproc 907 500 sh 8717808 S /bin/sh -c "poll-loop hook"
kids 550 901 904 905 906 907
fire post-tool-bash.json
check "#167 review 3: a sandboxed call counts; a zombie and another hook's sh or dash wrapper do not" "$(field .shells_live)" "2"
mkproc 908 500 bash-5.2 8717809 S /opt/bin/bash-5.2 -c "make test"
kids 550 901 907 908
fire post-tool-bash.json . CLAUDE_CODE_SHELL=/opt/bin/bash-5.2
check "#167 review 4: the shell CLAUDE_CODE_SHELL names counts" "$(field .shells_live)" "2"
fire post-tool-bash.json . CLAUDE_CODE_SHELL=/bin/sh
check "#167 review 4: but never sh, which Claude Code will not run calls in" "$(field .shells_live)" "1"
fire post-tool-bash.json . CLAUDE_CODE_SHELL_PREFIX=/usr/local/bin/audit
check "#167 review 4: under a shell prefix the count is unknown" "$(field 'has("shells_live")')" "false"
mkproc 560 500 bash 8717806 S bash -c "$hook"
mkproc 561 560 klepsydra-fleet 8717807 S bash "$hook"
kids 560 901
fire post-tool-bash.json . KLEPSYDRA_PID=561
check "#167 review 3: the hook's own wrapper, a bash, is not counted" "$(field .shells_live)" "1"
fire post-tool-task-stop.json '.tool_input = {task_id: "biwpk3ab6"} | .tool_response = {task_id: "biwpk3ab6"}'
fire post-tool-task-stop.json '.tool_input = {task_id: "abd38d40cac785715"} | .tool_response = {task_id: "abd38d40cac785715"}'
rm -rf -- "${work:?}/proc/500/task"
fire post-tool-bash.json
check "#167: without the children list no live count is kept" "$(field 'has("shells_live")')" "false"
# agy's "no live child, no task" rule is agy's alone. A Claude Stop that
# lists a running workflow, then the idle prompt with no shell alive, keeps
# the workflow and the turn working, as before.
kids 550
fire user-prompt.json
now=1792356500 fire stop.json '.background_tasks = [{id: "wf1", type: "workflow", status: "running", description: "review"}]'
now=1792356540 fire notification-idle.json
check "#416: a Claude workflow with no shell alive still runs: working, its task kept" "$(field '[.state, .reason, ([.background[] | .kind] | join(","))]')" '["working","background","task"]'
# A live shell keeps a turn working only for agy, which lists no work of its
# own: a Claude Stop with no task list and a Bash call alive reads done, as before.
kids 901
now=1792356550 fire stop.json '.background_tasks = []' # Stop's empty list ends the workflow
fire user-prompt.json
now=1792356560 fire stop.json 'del(.background_tasks)'
check "#416: a Claude Stop with a live shell but no work listed is done" "$(field '[.state, .shells_live]')" '["done",1]'
rm -rf -- "${work:?}/proc/500/task" # as before it: no children list
# Stop's own list of running tasks is the truth.
fire user-prompt.json
now=1792356450 fire subagent-start.json
now=1792356500 fire stop-background.json
check "stop's list adds a shell the hook missed" "$(bg)" "\"shell:$B,agent:$A\""
check "and keeps a known entry's time" "$(field "[.background[] | select(.id == \"$A\") | .at][0]")" "1792356450"
check "a missed one is added at the stop" "$(field "[.background[] | select(.id == \"$B\") | .at][0]")" "1792356500"
check "stop's list: working in background" "$(field '[.state, .reason]')" '["working","background"]'
fire user-prompt.json
now=1792356510 fire stop.json
check "an empty list clears a missed stop: done" "$(field '[has("background"), .state]')" '[false,"done"]'
fire user-prompt.json
fire stop-background.json '.background_tasks[0].status = "completed" | .background_tasks[1].status = "killed"'
check "finished tasks in the list do not count" "$(field '[has("background"), .state]')" '[false,"done"]'

# A background shell that is the fleet's pane watcher alone is marked, so
# the orchestrator's move back is not held by it; anything else is other work.
wflag() { field '[(.background // [])[] | "\(.id):\(.watcher // false)"] | join(",")'; }
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "IDLE_S=300 bash /home/aj/.local/state/fleet-orchestrator/watch-panes.sh %3 %4"'
check "#215: a background watch-panes.sh is a watcher" "$(wflag)" '"biwpk3ab6:true"'
check "#215 review: with the panes it watches" "$(field '[.background[].watch]')" '[["%3","%4"]]'
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "watch-panes.sh %1\nnpm test"'
check "#215 review: a second command on a new line is other work" "$(wflag)" '"biwpk3ab6:false"'
fire stop.json; fire user-prompt.json
# shellcheck disable=SC2016 # the command text holds a literal $( ), unexpanded on purpose
fire post-tool-bash-background.json '.tool_input.command = "watch-panes.sh $(make test)"'
check "#215 review: so is a command substitution in its arguments" "$(wflag)" '"biwpk3ab6:false"'
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "BASH_ENV=/tmp/e.sh bash /x/watch-panes.sh %1"'
check "#215 verify: so is one whose prefix runs a file first" "$(wflag)" '"biwpk3ab6:false"'
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "FLEET_SOCK=%5 IDLE_S=300 bash /x/watch-panes.sh %1"'
check "#215 verify: the panes come from its arguments, not its prefixes" "$(wflag) $(field '[.background[].watch]')" '"biwpk3ab6:true" [["%1"]]'
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "grep watch-panes.sh notes.md"'
check "#215: a command that only names it is not" "$(wflag)" '"biwpk3ab6:false"'
fire stop.json; fire user-prompt.json
fire post-tool-bash-background.json '.tool_input.command = "/x/watch-panes.sh %1; rm -rf /tmp/y"'
check "#215: nor one that runs more after it" "$(wflag)" '"biwpk3ab6:false"'
fire stop.json; fire user-prompt.json
fire stop-background.json '.background_tasks[0].command = "/home/aj/.local/state/fleet-orchestrator/watch-panes.sh %20 %21" | .background_tasks[1].command = "watch-panes.sh"'
check "#215: Stop's list marks a watcher shell, never a subagent" "$(wflag)" "\"$B:true,$A:false\""
check "#215 verify: and records the panes it watches" "$(field '[.background[].watch]')" '[["%20","%21"],null]'
fire stop.json; fire user-prompt.json
fire stop-background.json '.background_tasks[0].command = null'
check "#215: a shell with no command is other work" "$(wflag)" "\"$B:false,$A:false\""

# Malformed and absent fields change nothing and never abort.
fire user-prompt.json
fire subagent-start.json '.agent_id = null'
fire subagent-start.json '.agent_id = 42'
fire subagent-start.json 'del(.agent_id)'
fire post-tool-bash-background.json '.tool_response = "text" | .tool_use_id = null'
fire post-tool-bash-background.json '.tool_input.run_in_background = "true" | .tool_response.backgroundTaskId = null'
fire post-tool-bash-timed-out.json '.tool_response.backgroundTaskId = ["x1"]'
fire post-tool-bash-timed-out.json '.tool_response = "text"'
fire post-tool-agent-background.json '.tool_response.agentId = ["x"]'
fire stop-background.json '.background_tasks = [42, null, {"status": "running"}, {"id": 7, "status": "running"}]'
check "malformed adds: nothing added, done" "$(field '[has("background"), .state]')" '[false,"done"]'
fire user-prompt.json
fire subagent-start.json
fire subagent-stop.json '.agent_id = null'
fire post-tool-task-stop.json '.tool_input = "x" | .tool_response = null'
fire user-prompt.json '.prompt = 42'
fire stop.json '.background_tasks = "none"'
check "malformed removes: the agent stays" "$(field '[.background[].id, .state, .reason]')" "[\"$A\",\"working\",\"background\"]"
jq -c '.background = [{"id":"k","kind":"agent","at":1}, "junk", {"id":"x","kind":"cron","at":1}, {"id":"y","kind":"shell","at":"soon"}]' "$file" >"$file.new" && mv "$file.new" "$file"
fire user-prompt.json
check "a hand-broken set keeps only well-formed entries" "$(bg)" '"agent:k"'
for i in $(seq 1 70); do printf '{"id":"s%s","kind":"shell","at":1}\n' "$i"; done | jq -s '.' >"$work/many.json"
jq -c --slurpfile m "$work/many.json" '.background = $m[0]' "$file" >"$file.new" && mv "$file.new" "$file"
fire user-prompt.json
check "the set keeps at most 64, newest last" "$(field '[(.background | length), .background[0].id, .background[-1].id]')" '[64,"s7","s70"]'

# needs_you outranks everything.
fire user-prompt.json
jq -c 'del(.background)' "$file" >"$file.new" && mv "$file.new" "$file"
fire subagent-start.json
fire permission-request.json ".agent_id = \"$A\""
now=1792356600 fire stop.json '.background_tasks = null'
check "stop leaves a subagent's open request" "$(field '[.state, .reason]')" '["needs_you","approve Bash"]'
fire permission-request.json
now=1792356610 fire stop.json '.background_tasks = null'
check "the main thread's request ends with its turn, as before" "$(field '[.state, .reason]')" '["working","background"]'
fire permission-request.json
check "a request outranks background work" "$(field .state)" '"needs_you"'

# Review fixes: each pins a path the first version got wrong.
rm -f "$file"
now=1792357000 fire session-start.json
now=1792357001 fire user-prompt.json
now=1792357002 fire subagent-start.json
now=1792357002 fire post-tool-agent-background.json
now=1792357003 fire permission-request.json ".agent_id = \"$A\""
now=1792357100 fire notification-idle.json
check "idle prompt leaves a subagent's open request, as Stop does" "$(field '[.state, .reason]')" '["needs_you","approve Bash"]'
rm -f "$file"
now=1792357104 fire session-start.json
now=1792357105 fire user-prompt.json
now=1792357106 fire subagent-start.json
now=1792357107 fire permission-request.json ".agent_id = \"$A\""
now=1792357110 fire stop.json '.background_tasks = null'
check "the held stop keeps needs you" "$(field '[.state, .reason]')" '["needs_you","approve Bash"]'
now=1792357120 fire post-tool-bash.json ".agent_id = \"$A\""
check "answering it after the turn ended restores prompt free" "$(field '[.state, .reason]')" '["working","background"]'
fire subagent-stop.json
fire user-prompt.json
now=1792357200 fire permission-request.json
now=1792357210 fire post-tool-bash.json
check "answering the main thread mid-turn stays an open turn" "$(field '[.state, .reason]')" '["working",null]'

# Esc during a foreground subagent: no Stop, no SubagentStop; the idle prompt ends it.
rm -f "$file"
now=1792357300 fire session-start.json
now=1792357301 fire user-prompt.json
now=1792357302 fire subagent-start.json
now=1792357400 fire notification-idle.json
check "an interrupted foreground subagent: idle prompt gives done" "$(field '[.state, .reason, has("background")]')" '["done",null,false]'
now=1792357401 fire user-prompt.json
now=1792357402 fire subagent-start.json
now=1792357402 fire post-tool-agent-background.json
now=1792357403 fire post-tool-bash-background.json
now=1792357500 fire notification-idle.json
check "a launched background agent and a shell survive the idle prompt" "$(bg)" "\"agent:$A,shell:$B\""
check "and keep it working" "$(field '[.state, .reason]')" '["working","background"]'
now=1792357501 fire user-prompt.json
now=1792357502 fire post-tool-agent-background.json
now=1792357502 fire subagent-start.json
now=1792357600 fire notification-idle.json
check "the launch confirmed before its start still counts" "$(field "[.background[] | select(.id == \"$A\") | .kind][0]")" '"agent"'

# Other task types count as tasks; only a finished status drops one.
rm -f "$file"
now=1792357700 fire session-start.json
now=1792357701 fire user-prompt.json
now=1792357702 fire stop-background.json '.background_tasks += [{"id": "m1", "type": "monitor", "status": "running"}, {"id": "w1", "type": "workflow", "status": "backgrounded"}, {"id": "n1", "type": "shell"}, {"id": "f1", "type": "shell", "status": "finished"}, {"id": "x1", "type": "shell", "status": "failed"}, {"id": "k1", "type": "shell", "status": "killed"}]'
check "monitor and workflow are tasks; backgrounded and no status stay" "$(bg)" "\"shell:$B,agent:$A,task:m1,task:w1,shell:n1\""

# A SubagentStop handled before its SubagentStart leaves no phantom.
rm -f "$file"
now=1792357800 fire session-start.json
now=1792357801 fire user-prompt.json
now=1792357802 fire subagent-stop.json
now=1792357802 fire subagent-start.json
now=1792357802 fire post-tool-agent-background.json
check "a start after its own stop adds nothing" "$(field 'has("background")')" "false"
now=$((1792357802 + 61)) fire subagent-start.json
check "past the tombstone's minute, a start counts again" "$(bg)" "\"agent:$A\""
check "the tombstone is gone once expired" "$(field 'has("background_stopped")')" "false"

# Agents the set never saw start are adopted from their own events.
rm -f "$file"
now=1792358000 fire session-start.json
now=1792358001 fire user-prompt.json
now=1792358002 fire post-tool-bash.json '.agent_id = "agent-unseen"'
check "an unseen agent's tool event adopts it" "$(bg)" '"agent:agent-unseen"'
now=1792358003 fire permission-request.json '.agent_id = "agent-asks"'
check "an unseen agent's request adopts it and keeps needs you" "$(field '[.state, ([.background[].id] | join(","))]')" '["needs_you","agent-unseen,agent-asks"]'
now=1792358004 fire post-tool-bash.json '.agent_id = "agent-asks"'
now=1792358005 fire subagent-stop.json '.agent_id = "agent-unseen"'
now=1792358006 fire post-tool-bash.json '.agent_id = "agent-unseen"'
check "a late event from a stopped agent does not bring it back" "$(bg)" '"agent:agent-asks"'
now=1792358007 fire post-tool-bash.json '.agent_id = null'
now=1792358008 fire post-tool-bash.json '.agent_id = 42'
check "no id, or one that is not text, adopts nothing" "$(bg)" '"agent:agent-asks"'

# A real background agent the idle prompt dropped (its async launch lost, and a
# Stop without a task list) comes back with its next event.
rm -f "$file"
now=1792358100 fire session-start.json
now=1792358101 fire user-prompt.json
now=1792358102 fire subagent-start.json
now=1792358103 fire stop.json '.background_tasks = null'
now=1792358200 fire notification-idle.json
check "the idle prompt drops an agent never seen to launch async" "$(field '[.state, has("background")]')" '["done",false]'
now=1792358210 fire post-tool-bash.json ".agent_id = \"$A\""
check "its next event adopts it again" "$(bg)" "\"agent:$A\""
check "and the card works in background again" "$(field '[.state, .reason]')" '["working","background"]'

# Every SubagentStop leaves a tombstone, not only one before its start.
rm -f "$file"
now=1792358300 fire session-start.json
now=1792358301 fire user-prompt.json
now=1792358302 fire subagent-start.json
now=1792358303 fire subagent-stop.json
now=1792358304 fire post-tool-agent-background.json
check "a late async launch after start and stop adds no phantom" "$(field 'has("background")')" "false"

# Tombstones are capped, and a fresh start clears them.
for i in $(seq 1 300); do
  printf '{"id":"t%s","at":1792358400}\n' "$i"
done | jq -s '.' >"$work/tombs.json"
jq -c --slurpfile t "$work/tombs.json" '.background_stopped = $t[0]' "$file" >"$file.new" && mv "$file.new" "$file"
now=1792358401 fire subagent-stop.json '.agent_id = "t-new"'
check "the tombstones keep at most 64, newest last" "$(field '[(.background_stopped | length), .background_stopped[-1].id]')" '[64,"t-new"]'
now=1792358402 fire session-start.json '.source = "startup"'
check "a fresh start clears the tombstones" "$(field 'has("background_stopped")')" "false"
now=1792358403 fire subagent-stop.json '.agent_id = "t-compact"'
now=1792358404 fire session-start.json '.source = "compact"'
check "a compaction keeps them" "$(field '[.background_stopped[].id]')" '["t-compact"]'

# A foreground agent nested in a background agent asks AJ; the idle prompt
# keeps the one asking, so its request is not lost.
rm -f "$file"
now=1792358500 fire session-start.json
now=1792358501 fire user-prompt.json
now=1792358502 fire subagent-start.json
now=1792358502 fire post-tool-agent-background.json
now=1792358503 fire subagent-start.json '.agent_id = "nested-1"'
now=1792358504 fire permission-request.json '.agent_id = "nested-1"'
now=1792358505 fire stop.json '.background_tasks = null'
now=1792358600 fire notification-idle.json
check "the idle prompt keeps a nested agent's open request" "$(field '[.state, .reason, .needs.by]')" '["needs_you","approve Bash","nested-1"]'
check "and keeps the agent asking" "$(bg)" "\"agent:$A,agent:nested-1\""

# Adoption paths, each pinned.
# Esc with a foreground agent's request open: the idle prompt ends it, as before.
rm -f "$file"
now=1792359000 fire session-start.json
now=1792359001 fire user-prompt.json
now=1792359002 fire subagent-start.json
now=1792359003 fire permission-request.json ".agent_id = \"$A\""
now=1792359100 fire notification-idle.json
check "Esc on a foreground agent's request: the idle prompt gives done" "$(field '[.state, .reason, has("background")]')" '["done",null,false]'

# An async agent stopped and resumed under its id within the minute counts again.
rm -f "$file"
now=1792359200 fire session-start.json
now=1792359201 fire user-prompt.json
now=1792359202 fire subagent-start.json
now=1792359202 fire post-tool-agent-background.json
now=1792359203 fire stop.json '.background_tasks = null'
now=1792359210 fire subagent-stop.json
now=1792359212 fire subagent-start.json
now=1792359212 fire post-tool-agent-background.json
now=1792359213 fire post-tool-bash.json ".agent_id = \"$A\""
now=1792359214 fire stop.json '.background_tasks = null'
check "a resumed async agent counts again" "$(field '[.state, .reason]')" '["working","background"]'
check "and is in the set" "$(bg)" "\"agent:$A\""

# A Stop's task list is the truth until the next turn: a late event from a
# finished foreground agent, applied after it, adopts nothing.
rm -f "$file"
now=1792359300 fire session-start.json
now=1792359301 fire user-prompt.json
now=1792359302 fire stop.json '.background_tasks = []'
now=1792359302 fire post-tool-bash.json '.agent_id = "fg-late"'
check "after a listed Stop, a late event adopts nothing" "$(field '[.state, has("background")]')" '["done",false]'
now=1792359303 fire subagent-stop.json '.agent_id = "fg-late"'
check "and its late stop leaves it done" "$(field '[.state, .reason]')" '["done",null]'
now=1792359310 fire user-prompt.json
now=1792359311 fire post-tool-bash.json '.agent_id = "next-turn"'
check "the next turn adopts again" "$(bg)" '"agent:next-turn"'

# An agent adopted after its turn ended outlives the turn: it is async, so the
# next idle prompt keeps it.
rm -f "$file"
now=1792359400 fire session-start.json
now=1792359401 fire user-prompt.json
now=1792359402 fire subagent-start.json
now=1792359403 fire stop.json '.background_tasks = null'
now=1792359500 fire notification-idle.json
now=1792359510 fire post-tool-bash.json ".agent_id = \"$A\""
check "adopted after the turn: marked async" "$(field "[.background[] | select(.id == \"$A\") | .async][0]")" "true"
now=1792359600 fire notification-idle.json
check "the next idle prompt keeps it" "$(field '[.state, .reason]')" '["working","background"]'

# A foreground agent adopted during the turn, its stop lost, and a Stop with no
# task list: dropped, as main did; a real background one comes back on its next event.
rm -f "$file"
now=1792359700 fire session-start.json
now=1792359701 fire user-prompt.json
now=1792359702 fire post-tool-bash.json '.agent_id = "fg-1"'
now=1792359703 fire stop.json '.background_tasks = null'
check "a Stop with no list drops an agent adopted in the turn" "$(field '[.state, .reason, has("background")]')" '["done",null,false]'

# The idle prompt keeps a nested agent's request while a background agent is out.
rm -f "$file"
now=1792359800 fire session-start.json
now=1792359801 fire user-prompt.json
now=1792359802 fire subagent-start.json '.agent_id = "parent-bg"'
now=1792359802 fire post-tool-agent-background.json '.tool_response.agentId = "parent-bg"'
now=1792359803 fire subagent-start.json '.agent_id = "child-fg"'
now=1792359804 fire permission-request.json '.agent_id = "child-fg"'
now=1792359805 fire stop.json '.background_tasks = null'
now=1792359900 fire notification-idle.json
check "a nested request under a background agent survives the idle prompt" "$(field '[.state, .needs.by]')" '["needs_you","child-fg"]'

# Esc on a foreground agent's request while a background agent is out: no
# Stop ran, so the request did not outlive the turn and ends with it.
rm -f "$file"
now=1792360000 fire session-start.json
now=1792360001 fire user-prompt.json
now=1792360002 fire subagent-start.json '.agent_id = "bg-1"'
now=1792360002 fire post-tool-agent-background.json '.tool_response.agentId = "bg-1"'
now=1792360003 fire subagent-start.json '.agent_id = "fg-1"'
now=1792360004 fire permission-request.json '.agent_id = "fg-1"'
now=1792360100 fire notification-idle.json
check "Esc on a request beside a background agent: working in background" "$(field '[.state, .reason]')" '["working","background"]'
check "and only the background agent stays" "$(bg)" '"agent:bg-1"'

# A foreground agent stopped and resumed (SendMessage) under its id within the
# minute: its start counts at once.
rm -f "$file"
now=1792360200 fire session-start.json
now=1792360201 fire user-prompt.json
now=1792360202 fire subagent-start.json '.agent_id = "fg-r"'
now=1792360210 fire subagent-stop.json '.agent_id = "fg-r"'
now=1792360215 fire subagent-start.json '.agent_id = "fg-r"'
check "a resumed foreground agent's start counts" "$(bg)" '"agent:fg-r"'
now=1792360216 fire stop.json '.background_tasks = null'
check "a Stop with no list leaves no listed mark" "$(field 'has("background_listed")')" "false"

# A finished async agent's late tool event, after a Stop with no list, adds no phantom.
rm -f "$file"
now=1792360300 fire session-start.json
now=1792360301 fire user-prompt.json
now=1792360302 fire subagent-start.json
now=1792360302 fire post-tool-agent-background.json
now=1792360303 fire stop.json '.background_tasks = null'
now=1792360310 fire subagent-stop.json
now=1792360311 fire task-notification-background.json
now=1792360312 fire stop.json '.background_tasks = null'
now=1792360313 fire post-tool-bash.json ".agent_id = \"$A\""
check "a late event from a stopped async agent adds no phantom" "$(field '[.state, has("background")]')" '["done",false]'
# Repeated stops of one id keep one tombstone.
for i in 1 2 3; do now=$((1792360320 + i)) fire subagent-stop.json '.agent_id = "teammate"'; done
check "one tombstone per id" "$(field '[.background_stopped[] | select(.id == "teammate")] | length')" "1"

# An old file, written before the field existed, reads and updates.
rm -f "$file"
printf '{"v":1,"session_id":"%s","name":null,"started_at":1792356000,"launch_dir":null,"claude":null,"tmux":null,"host":null,"voice":null,"voice_from":null,"state":"working","reason":null,"needs":null,"state_at":1792356000,"where":null,"touched":[],"prompt":null,"reply":null,"error":null,"ended":null,"written_at":1792356000}\n' "$S" >"$file"
now=1792356700 fire stop.json
check "an old file: stop gives done" "$(field '[.state, has("background")]')" '["done",false]'
check "an old file: it starts counting turns" "$(field .turns)" "1"
check "the count is stamped with the write" "$(field '.turns_at == .written_at')" "true"

echo "install block"
# README.md's settings block is what users paste; it must register every
# event the hook handles, each async, with the statusline's 30 s heartbeat.
settings=$(sed -n '/^<!-- fleet-settings:start -->$/,/^<!-- fleet-settings:end -->$/p' "$here/../README.md" |
  grep -v -e '^<!--' -e '^```')
check "settings: parses" "$(jq -r 'type' <<<"$settings" 2>/dev/null)" "object"
check "settings: heartbeat every 30 s" "$(jq '.statusLine.refreshInterval' <<<"$settings")" "30"
check "settings: statusline command kept" "$(jq -r '.statusLine.command | ltrimstr("~")' <<<"$settings")" "/.claude/klepsydra-statusline.sh"
check "settings: the events" "$(jq -c '.hooks | keys' <<<"$settings")" \
  '["Notification","PermissionRequest","PostToolUse","PostToolUseFailure","PreToolUse","SessionEnd","SessionStart","Stop","StopFailure","SubagentStart","SubagentStop","UserPromptSubmit"]'
check "settings: every fleet hook is async" \
  "$(jq '[.hooks[][].hooks[]] | length > 0 and all(.async == true and (.command | endswith("/klepsydra-fleet.sh")))' <<<"$settings")" "true"
check "settings: questions and plans only" "$(jq -r '.hooks.PreToolUse[0].matcher' <<<"$settings")" "AskUserQuestion|ExitPlanMode"
check "settings: input requests and the idle self-heal" "$(jq -r '.hooks.Notification[0].matcher' <<<"$settings")" "elicitation_dialog|elicitation_url_dialog|idle_prompt"
check "settings: every tool after use" "$(jq -r '.hooks.PostToolUse[0].matcher // "*"' <<<"$settings")" "*"
check "settings: every tool after failure" "$(jq -r '.hooks.PostToolUseFailure[0].matcher // "*"' <<<"$settings")" "*"
check "the hook handles exactly the events registered" \
  "$(tr ' ' '\n' <<<"$EVENTS" | LC_ALL=C sort | paste -sd, -)" "$(jq -r '.hooks | keys | join(",")' <<<"$settings")"

block() { sed -n '/^# --- klepsydra dir/,/^# --- end klepsydra dir ---$/p' "$1"; }
check "dir block present" "$([[ -n "$(block "$hook")" ]] && echo yes)" "yes"
check "sourceable from a set -e script" \
  "$(KLEPSYDRA_DIR=/x/dev.ajsoftworks.klepsydra bash -ec 'source "$1"; echo "$KLEPSYDRA_DIR"' _ "$hook")" \
  "/x/dev.ajsoftworks.klepsydra"
check "dir block identical in the statusline" "$(block "$hook")" "$(block "$here/../statusline/klepsydra-statusline.sh")"
lblock() { sed -n '/^# --- lock dir/,/^# --- end lock dir ---$/p' "$1"; }
check "lock dir block present" "$([[ -n "$(lblock "$hook")" ]] && echo yes)" "yes"
check "lock dir block identical in the launcher" "$(lblock "$hook")" "$(lblock "$here/klepsydra-launch.sh")"
check "lock dir block identical in the statusline" "$(lblock "$hook")" "$(lblock "$here/../statusline/klepsydra-statusline.sh")"
check "lock dir block identical in the fleet scripts (#416)" "$(lblock "$hook")" "$(lblock "$here/../fleet/lib.sh")"
hblock() { sed -n '/^# --- day log/,/^# --- end day log ---$/p' "$1"; }
check "day log block present (#656)" "$([[ -n "$(hblock "$hook")" ]] && echo yes)" "yes"
check "day log block identical in the fleet scripts (#656)" "$(hblock "$hook")" "$(hblock "$here/../fleet/lib.sh")"
for b in "the tools" "config folders"; do
  bblock() { sed -n "/^# --- $b: /,/^# --- end $b ---\$/p" "$1"; }
  check "$b block present (#972)" "$([[ -n "$(bblock "$here/klepsydra-launch.sh")" ]] && echo yes)" "yes"
  check "$b block identical in the sign-in script (#972)" "$(bblock "$here/klepsydra-signin.sh")" "$(bblock "$here/klepsydra-launch.sh")"
done
# shellcheck disable=SC2016 # literal names, as the scripts spell them
check "#517 B3, N3, N5: the hooks and statusline source nothing, read no XDG_RUNTIME_DIR and name no /tmp path" \
  "$(cat "$hook" "$here/klepsydra-launch.sh" "$here/klepsydra-signin.sh" "$here/../statusline/klepsydra-statusline.sh" | grep -v '^[[:space:]]*#' | grep -cE '^[[:space:]]*(\.|source)[[:space:]]+["$/~]|XDG_RUNTIME_DIR|runtime_dir|/tmp')" "0"
pblock() { sed -n '/^# --- proc stat/,/^# --- end proc stat ---$/p' "$1"; }
check "proc stat block present" "$([[ -n "$(pblock "$hook")" ]] && echo yes)" "yes"
check "proc stat block identical in the launcher" "$(pblock "$hook")" "$(pblock "$here/klepsydra-launch.sh")"
check "proc stat block identical in the fleet scripts (#416)" "$(pblock "$hook")" "$(pblock "$here/../fleet/lib.sh")"
sblock() { sed -n '/^# --- live shells/,/^# --- end live shells ---$/p' "$1"; }
check "live shells block present" "$([[ -n "$(sblock "$hook")" ]] && echo yes)" "yes"
check "live shells block identical in the fleet scripts (#416)" "$(sblock "$hook")" "$(sblock "$here/../fleet/lib.sh")"
ablock() { sed -n '/^# --- claude argv/,/^# --- end claude argv ---$/p' "$1"; }
check "claude argv block present" "$([[ -n "$(ablock "$hook")" ]] && echo yes)" "yes"
check "claude argv block identical in the fleet scripts (#884)" "$(ablock "$hook")" "$(ablock "$here/../fleet/lib.sh")"
# shellcheck disable=SC2016 # a literal $PROC_ROOT, as the scripts spell it
check "the launcher parses /proc only in the block (and the lock dir block's boot id and btime)" \
  "$(sed -e '/^# --- proc stat/,/^# --- end proc stat ---$/d' -e '/^# --- lock dir/,/^# --- end lock dir ---$/d' "$here/klepsydra-launch.sh" | grep -cE 'read -r -a stat|<"?(/proc|\$PROC_ROOT)/')" "0"

# A hook must stay silent and exit 0 even when its environment is bare.
out=$(env -u USER -u HOME bash "$hook" </dev/null 2>&1); rc=$?
check "unset USER and HOME: exit 0" "$rc" "0"
check "unset USER and HOME: no output" "$out" ""

echo "tmux and host"
rm -f "$file"
fire session-start.json . "TMUX=$work/sock/klepsydra,4242,0" TMUX_PANE=%3 \
  WSL_DISTRO_NAME=Ubuntu KLEPSYDRA_BOOT_ID="$boot_file" >/dev/null
check "tmux recorded" "$(field .tmux)" "{\"socket\":\"$work/sock/klepsydra\",\"pane\":\"%3\"}"
check "host recorded" "$(field .host)" '{"boot":"0b6e1c5a-1111-4222-8333-444455556666","distro":"Ubuntu"}'
rm -f "$file"
fire session-start.json . TMUX= TMUX_PANE= WSL_DISTRO_NAME= KLEPSYDRA_BOOT_ID="$boot_file" >/dev/null
check "outside tmux: no tmux" "$(field .tmux)" "null"
check "no distro: null distro" "$(field .host.distro)" "null"
rm -f "$file"
fire session-start.json . 'TMUX=/tmp/x,1,0' 'TMUX_PANE=%3;rm -rf' KLEPSYDRA_BOOT_ID="$boot_file" >/dev/null
check "a malformed pane is not recorded" "$(field .tmux)" "null"
rm -f "$file"
fire session-start.json . 'TMUX=rel/sock,1,0' TMUX_PANE=%3 KLEPSYDRA_BOOT_ID="$boot_file" >/dev/null
check "a relative socket is not recorded" "$(field .tmux)" "null"
rm -f "$file"
fire session-start.json . KLEPSYDRA_BOOT_ID="$work/no-such-file" >/dev/null
check "no boot id: no host" "$(field .host)" "null"

echo "gone"
put() { # id state boot distro pid start
  jq -nc --arg id "$1" --arg st "$2" --arg b "$3" --arg d "$4" --argjson p "$5" --argjson s "$6" --argjson now "$now" \
    '{v:1, session_id:$id, state:$st, state_at:($now-100), written_at:($now-100),
      claude:{pid:$p, start:$s}, host:{boot:$b, distro:(if $d == "" then null else $d end)}}' \
    >"$dir/fleet/$1.json"
}
state_of() { jq -r '[.state, (.reason // "-")] | join("/")' "$dir/fleet/$1.json"; }
B=0b6e1c5a-1111-4222-8333-444455556666; OLD=99999999-1111-4222-8333-444455556666
A1=aaaaaaaa-0000-4000-8000-000000000001 # an earlier boot
A2=aaaaaaaa-0000-4000-8000-000000000002 # this boot and distro, pid dead
A3=aaaaaaaa-0000-4000-8000-000000000003 # this boot and distro, alive (pid 500)
A4=aaaaaaaa-0000-4000-8000-000000000004 # this boot, another distro, pid dead here
A5=aaaaaaaa-0000-4000-8000-000000000005 # this boot and distro, pid reused by a later process
A6=aaaaaaaa-0000-4000-8000-000000000006 # already ended, an earlier boot
A7=aaaaaaaa-0000-4000-8000-000000000007 # no distro, an earlier boot
A8=aaaaaaaa-0000-4000-8000-000000000008 # no distro, this boot, pid dead
A9=aaaaaaaa-0000-4000-8000-000000000009 # this boot and distro, claude unknown
A10=aaaaaaaa-0000-4000-8000-000000000010 # an earlier boot, claude unknown
A11=aaaaaaaa-0000-4000-8000-000000000011 # an earlier boot, idle over a day: left to the prune
put $A1 working $OLD Ubuntu 500 8717628
put $A2 'done' $B Ubuntu 4999 1
jq -c '.browser = "open"' "$dir/fleet/$A2.json" >"$dir/fleet/$A2.t" && mv "$dir/fleet/$A2.t" "$dir/fleet/$A2.json"
put $A3 working $B Ubuntu 500 8717628
put $A4 working $B Debian 4999 1
put $A5 working $B Ubuntu 500 1
put $A6 ended $OLD Ubuntu 500 8717628
put $A7 working $OLD "" 4999 1
put $A8 working $B "" 4999 1
put $A9 working $B Ubuntu 4999 1
put $A10 working $OLD Ubuntu 4999 1
put $A11 working $OLD Ubuntu 4999 1
jq -c --argjson t $((now - 2 * 86400)) '.state_at = $t | .written_at = $t' "$dir/fleet/$A11.json" >"$work/n" && mv "$work/n" "$dir/fleet/$A11.json"
jq -c '.needs = {by: "", tool: "Bash"}' "$dir/fleet/$A1.json" >"$work/n" && mv "$work/n" "$dir/fleet/$A1.json"
for n in $A9 $A10; do jq -c '.claude = null' "$dir/fleet/$n.json" >"$work/n" && mv "$work/n" "$dir/fleet/$n.json"; done
jq -c '.reason = "exited"' "$dir/fleet/$A6.json" >"$work/a6" && mv "$work/a6" "$dir/fleet/$A6.json"
rm -f "$file"
printf '%s\n' "$now" >"$stamp" # no prune in this section
fire session-start.json . WSL_DISTRO_NAME=Ubuntu >/dev/null
check "an earlier boot is gone" "$(state_of $A1)" "ended/gone"
check "same distro, pid dead: gone" "$(state_of $A2)" "ended/gone"
check "same distro, alive: unchanged" "$(state_of $A3)" "working/-"
check "another distro: unchanged" "$(state_of $A4)" "working/-"
check "same distro, pid reused: gone" "$(state_of $A5)" "ended/gone"
check "already ended: unchanged" "$(state_of $A6)" "ended/exited"
check "no distro, earlier boot: gone" "$(state_of $A7)" "ended/gone"
check "no distro, this boot: unchanged" "$(state_of $A8)" "working/-"
check "this boot, claude unknown: unchanged" "$(state_of $A9)" "working/-"
check "earlier boot, claude unknown: gone" "$(state_of $A10)" "ended/gone"
check "idle over a day: left to the prune" "$(state_of $A11)|$(jq -c .written_at "$dir/fleet/$A11.json")" "working/-|$((now - 2 * 86400))"
check "gone clears needs" "$(jq -c .needs "$dir/fleet/$A1.json")" "null"
check "#533: gone drops the browser mark (no chip on an ended card)" "$(jq -c .browser "$dir/fleet/$A2.json")" "null"
check "gone stamps when" "$(jq -c '[.ended.at, .state_at]' "$dir/fleet/$A1.json")" "[$now,$now]"
rm -f "$dir"/fleet/aaaaaaaa-*.json
# The firing session's own file is never marked, even with a dead pid on record
# and no Claude process found above the hook.
put $S working $B Ubuntu 4999 1
fire session-start.json '.source = "compact"' WSL_DISTRO_NAME=Ubuntu >/dev/null
check "the firing session is not marked gone" "$(field '[.state, .claude.pid]')" '["working",4999]'

# A resumed session whose Claude process is not found loses its stale pid, so
# another session's start does not mark it gone.
put $S working $B Ubuntu 4999 1
jq -c '.tmux = {socket: "/tmp/old", pane: "%9"}' "$file" >"$work/n" && mv "$work/n" "$file"
fire session-start.json . KLEPSYDRA_PID=999 WSL_DISTRO_NAME=Ubuntu >/dev/null
check "resumed, no claude found: pid, pane cleared" "$(field '[.claude, .tmux, .host.boot]')" '[null,null,"0b6e1c5a-1111-4222-8333-444455556666"]'
fire session-start.json ".session_id = \"$A1\"" WSL_DISTRO_NAME=Ubuntu >/dev/null
check "resumed, no claude found: not marked gone" "$(field .state)" '"new"'
rm -f "$dir/fleet/$A1.json"

# Native Linux: no distro on either side, so the pid decides.
put $A1 working $B "" 4999 1
put $A2 working $B "" 500 8717628
put $A3 working $B Ubuntu 4999 1
rm -f "$file"
fire session-start.json . >/dev/null
check "no distro either side, pid dead: gone" "$(state_of $A1)" "ended/gone"
check "no distro either side, alive: unchanged" "$(state_of $A2)" "working/-"
check "a distro the host lacks: unchanged" "$(state_of $A3)" "working/-"
rm -f "$dir"/fleet/aaaaaaaa-*.json

# `klepsydra-fleet.sh mark-gone` marks dead sessions without a SessionStart.
put $A1 'done' $B Ubuntu 4999 1
put $A2 working $B Ubuntu 500 8717628
KLEPSYDRA_DIR=$dir KLEPSYDRA_NOW=$now KLEPSYDRA_PROC=$work/proc KLEPSYDRA_BOOT_ID=$boot_file \
  WSL_DISTRO_NAME=Ubuntu bash "$hook" mark-gone
check "mark-gone subcommand: dead pid is ended/gone, alive pid unchanged" \
  "$(state_of $A1) $(state_of $A2)" "ended/gone working/-"
# A live Copilot session, quiet past its turn, stays as it is: its process
# is an engine's, so mark-gone keeps it.
put $A3 working $B Ubuntu 910 9200001
KLEPSYDRA_DIR=$dir KLEPSYDRA_NOW=$now KLEPSYDRA_PROC=$work/proc KLEPSYDRA_BOOT_ID=$boot_file \
  WSL_DISTRO_NAME=Ubuntu bash "$hook" mark-gone
check "#561: a live Copilot session is left working" "$(state_of $A3)" "working/-"
rm -f "$dir"/fleet/aaaaaaaa-*.json

# The listing reads every file with one jq, however many there are; only a
# session it marks costs another.
gd="$work/many/dev.ajsoftworks.klepsydra"
mkdir -p "$gd/fleet" "$work/jqshim"
# shellcheck disable=SC2016 # the shim expands these when it runs
printf '#!/usr/bin/env bash\nprintf x >>"$JQ_CALLS"\nexec %q "$@"\n' "$(command -v jq)" >"$work/jqshim/jq"
chmod +x "$work/jqshim/jq"
for i in $(seq 10 29); do
  jq -nc --arg id "aaaaaaaa-0000-4000-8000-0000000000$i" --arg b "$B" --argjson now "$now" \
    '{v:1, session_id:$id, state:"working", state_at:($now-100), written_at:($now-100),
      claude:{pid:500, start:8717628}, host:{boot:$b, distro:"Ubuntu"}}' >"$gd/fleet/aaaaaaaa-0000-4000-8000-0000000000$i.json"
done
for i in 30 31; do
  jq -nc --arg id "aaaaaaaa-0000-4000-8000-0000000000$i" --arg b "$OLD" --argjson now "$now" \
    '{v:1, session_id:$id, state:"working", state_at:($now-100), written_at:($now-100),
      claude:{pid:500, start:8717628}, host:{boot:$b, distro:"Ubuntu"}}' >"$gd/fleet/aaaaaaaa-0000-4000-8000-0000000000$i.json"
done
: >"$work/jq_calls"
( host_boot=$B host_distro=Ubuntu JQ_CALLS="$work/jq_calls" PATH="$work/jqshim:$PATH" mark_gone "$gd" "$now" "$S" )
check "mark_gone: one jq lists 22 files, one more per gone session" "$(wc -c <"$work/jq_calls")" "3"
check "mark_gone: the two of an earlier boot are gone, the 20 alive are not" \
  "$(cat "$gd"/fleet/*.json | jq -r .state | sort | uniq -c | awk '{printf "%s:%s ", $2, $1}')" "ended:2 working:20 "

# What mark_gone must leave alone. Each case holds a session of an earlier boot
# that would otherwise be marked gone.
old_session() { # file id: a v1 file on an earlier boot with a dead pid
  jq -nc --arg id "$2" --arg b "$OLD" --argjson now "$now" \
    '{v:1, session_id:$id, state:"working", state_at:($now-100), written_at:($now-100),
      claude:{pid:4999, start:1}, host:{boot:$b, distro:"Ubuntu"}}' >"$1"
}
untouched() { # name dir-with-fleet [fire args...]: fire a start, compare the fleet folder's files
  local name=$1 d=$2 before after; shift 2
  before=$(cd -- "$d/fleet" && for f in *; do [[ $f == "$S.json" ]] || printf '%s:%s\n' "$(stat -c %F "$f")" "$(md5sum <"$f")"; done)
  fire session-start.json . KLEPSYDRA_DIR="$d" WSL_DISTRO_NAME=Ubuntu "$@" >/dev/null
  after=$(cd -- "$d/fleet" && for f in *; do [[ $f == "$S.json" ]] || printf '%s:%s\n' "$(stat -c %F "$f")" "$(md5sum <"$f")"; done)
  check "$name" "$([[ -n $before && $before == "$after" ]] && echo untouched || printf 'changed\n%s\n--\n%s' "$before" "$after")" "untouched"
}
g1="$work/guard/dev.ajsoftworks.klepsydra"
mkdir -p "$g1/fleet" "$work/guard/target"
old_session "$work/guard/target/t.json" $A1
ln -s "$work/guard/target/t.json" "$g1/fleet/$A1.json"
untouched "a symlinked session file is left alone" "$g1"
check "the symlink's target is unchanged" "$(jq -r .state "$work/guard/target/t.json")" "working"

g2="$work/guard2/dev.ajsoftworks.klepsydra"
mkdir -p "$g2" "$work/guard2/real"
old_session "$work/guard2/real/$A1.json" $A1
ln -s "$work/guard2/real" "$g2/fleet"
before=$(md5sum <"$work/guard2/real/$A1.json")
fire session-start.json . KLEPSYDRA_DIR="$g2" WSL_DISTRO_NAME=Ubuntu >/dev/null
check "a symlinked fleet folder is left alone" "$(md5sum <"$work/guard2/real/$A1.json")" "$before"

g3="$work/guard3/not-the-overlay"
mkdir -p "$g3/fleet"
old_session "$g3/fleet/$A1.json" $A1
untouched "a data dir that is not the overlay's is left alone" "$g3"

g4="$work/guard4/dev.ajsoftworks.klepsydra"
mkdir -p "$g4/fleet"
old_session "$g4/fleet/$A1.json" $A1
: >"$work/empty_boot"
untouched "an empty boot id marks nothing" "$g4" KLEPSYDRA_BOOT_ID="$work/empty_boot"
untouched "a missing boot id marks nothing" "$g4" KLEPSYDRA_BOOT_ID="$work/no-such-file"
printf 'not-a-boot-id\n' >"$work/bad_boot"
untouched "a malformed boot id marks nothing" "$g4" KLEPSYDRA_BOOT_ID="$work/bad_boot"

g5="$work/guard5/dev.ajsoftworks.klepsydra"
mkdir -p "$g5/fleet"
printf 'not json\n' >"$g5/fleet/$A1.json"
old_session "$g5/fleet/${A1%1}2.json" ${A1%1}2
jq -c '.v = 2' "$g5/fleet/${A1%1}2.json" >"$work/n" && mv "$work/n" "$g5/fleet/${A1%1}2.json"
old_session "$g5/fleet/notes.json" notes
untouched "malformed, non-v1 and non-uuid files are left alone" "$g5"
check "all three kept their bytes" "$(cat "$g5/fleet/$A1.json"; jq -c .v "$g5/fleet/${A1%1}2.json"; jq -r .state "$g5/fleet/notes.json")" $'not json\n2\nworking'

echo "window colours"

cast_src="$here/../src/fleet/themes/kourai.json"
fsock=$work/sock/klepsydra
C1=aaaaaaaa-2222-4333-8444-555555555551
C2=aaaaaaaa-2222-4333-8444-555555555552
C3=aaaaaaaa-2222-4333-8444-555555555553
C4=aaaaaaaa-2222-4333-8444-555555555554
cfire() { # fixture session [VAR=value...]; a pane on the fleet socket unless TMUX is overridden
  local fx=$1 id=$2
  shift 2
  : >"$tlog"
  fire "$fx" ".session_id = \"$id\"" KLEPSYDRA_CAST="$cast_src" TMUX="$fsock,1,0" TMUX_PANE=%3 "$@"
}

for id in $C1 $C2 $C4; do wearing "$id" bm_george; done
cfire session-start.json $C1
check "a kourai face sets both options" "$(cat "$tlog")" \
  "-S $fsock set-option -w -t %3 window-status-style fg=#F0E442
-S $fsock set-option -w -t %3 window-status-current-style bg=#F0E442,fg=#000000,bold"

cfire user-prompt.json $C1
check "a later event: no tmux call" "$(cat "$tlog")" ""

cfire session-start.json $C2 TMUX=/tmp/tmux-1000/default,1,0
check "a foreign socket: no tmux call" "$(cat "$tlog")" ""

wearing $C3 not_cast
cfire session-start.json $C3
check "a face with no character unsets both options" "$(cat "$tlog")" \
  "-S $fsock set-option -w -u -t %3 window-status-style
-S $fsock set-option -w -u -t %3 window-status-current-style"

wearing $C3 ""
cfire user-prompt.json $C3
check "a face given at a later event colours the window" "$(wc -l <"$tlog")" "2"
cfire user-prompt.json $C3
check "and only once" "$(cat "$tlog")" ""

for bad in "#DA8C20; run-shell x" $'#DA8C20\n' "red" "#DA8C2" 5; do
  jq --arg a "$bad" '.characters.bm_george.accent = $a' "$cast_src" >"$work/bad-cast.json"
  cfire session-start.json $C4 KLEPSYDRA_CAST="$work/bad-cast.json"
  check "a bad accent ($(printf %q "$bad")): no tmux call" "$(cat "$tlog")" ""
done
cfire session-start.json $C4 KLEPSYDRA_CAST="$work/no-such-cast.json"
check "no cast: no tmux call" "$(cat "$tlog")" ""

# The overlay keeps the theme worn in its data dir (cast.json, written on
# every switch): the hook reads it there before ~/.claude's copy, and a cast
# newer than a session's file recolours that window at its next event, once.
themes="$here/../src/fleet/themes"
accent_of() { jq -r --arg v bm_george '.characters[$v].accent' "$themes/$1.json"; }
cp "$themes/professions.json" "$dir/cast.json"
touch -d '-20 min' "$dir/cast.json"
cfire session-start.json $C1 KLEPSYDRA_CAST=
check "the data dir's cast colours a start" "$(head -1 "$tlog")" "-S $fsock set-option -w -t %3 window-status-style fg=$(accent_of professions)"
cfire user-prompt.json $C1 KLEPSYDRA_CAST=
check "an older cast on a later event: no tmux call" "$(cat "$tlog")" ""
cp "$themes/dicebear.json" "$dir/cast.json"
touch -d '-10 min' "$dir/cast.json"
touch -d '-15 min' "$dir/fleet/$C1.json"
cfire user-prompt.json $C1 KLEPSYDRA_CAST=
check "a switch recolours at the next event" "$(head -1 "$tlog")" "-S $fsock set-option -w -t %3 window-status-style fg=$(accent_of dicebear)"
cfire user-prompt.json $C1 KLEPSYDRA_CAST=
check "and only once" "$(cat "$tlog")" ""
rm -f -- "${dir:?}/cast.json"
mkdir -p "$work/home/.claude" && cp "$themes/kourai.json" "$work/home/.claude/klepsydra-cast.json"
cfire session-start.json $C2 KLEPSYDRA_CAST= HOME="$work/home"
check "without the overlay's cast, ~/.claude's" "$(head -1 "$tlog")" "-S $fsock set-option -w -t %3 window-status-style fg=$(accent_of kourai)"

# A tmux that fails changes nothing the hook says or does.
echo fail >"$work/tmux.mode"
out=$(cfire session-start.json $C4); rc=$?
check "a failing tmux: exit 0" "$rc" "0"
check "a failing tmux: prints nothing" "$out" ""
check "a failing tmux: the session file is written" "$(jq -r .session_id "$dir/fleet/$C4.json")" "$C4"

# A tmux that hangs holds neither the hook for long nor the fleet lock: another
# session's start still writes its file while the first is stuck in tmux. The
# first is held there until the second is done, so this is order, not speed.
echo hold >"$work/tmux.mode"
C5=aaaaaaaa-2222-4333-8444-555555555555
C6=aaaaaaaa-2222-4333-8444-555555555556
( cfire session-start.json $C5 >/dev/null ) &
hung=$!
t_end=$(( SECONDS + 60 )) # only ends a wait that will never succeed
until [[ -e $work/tmux.held ]] || (( SECONDS >= t_end )); do read -r -t 0.05 <> <(:) || true; done
stuck="no hook ever hung in tmux"; [[ -e $work/tmux.held ]] && stuck="first in tmux"
fire session-start.json ".session_id = \"$C6\"" >/dev/null
[[ -e $work/tmux.over ]] && stuck="first let go before the second ended"
check "a hung tmux does not hold the lock: another session is written while it hangs" \
  "$stuck: $(jq -r .session_id "$dir/fleet/$C6.json" 2>/dev/null)" "first in tmux: $C6"
# The first hook's next tmux call hangs too, and only the hook's own timeout ends that
# one; the first call's timeout came as well, though the stand-in sat it out.
echo hang >"$work/tmux.mode"; : >"$work/tmux.release"
wait "$hung"; rc=$?
check "a hung tmux is cut off, not waited out, at each call" \
  "$(wc -l <"$tlog") $([[ -e $work/tmux.termed ]] && echo "cut off" || echo "never stopped"), $([[ -e $work/tmux.outlived ]] && echo "waited out" || echo "cut off")" "2 cut off, cut off"
check "a hung tmux: the hook still exits 0" "$rc" "0"
check "a hung tmux: its own file is written" "$(jq -r .session_id "$dir/fleet/$C5.json")" "$C5"
rm -f "$work/tmux.mode" "$work/tmux.held" "$work/tmux.termed" "$work/tmux.release" "$work/tmux.over" "$work/tmux.outlived"

# The hook's ink is contrast.js's, for every character and for two colours
# either side of the black/white switch (relative luminance about 0.179).
jq '.characters += {zz_dark: {name: "Dark", face: "x", accent: "#747474", gender: "f"},
                    zz_light: {name: "Light", face: "x", accent: "#777777", gender: "f"}}' "$cast_src" >"$work/parity-cast.json"
# shellcheck disable=SC2016 # the script is for node, not the shell
want=$(node --input-type=module -e '
import { inkOn } from "./src/fleet/contrast.js";
import { readFileSync } from "node:fs";
const cast = JSON.parse(readFileSync(process.argv[1], "utf8"));
for (const [v, c] of Object.entries(cast.characters)) console.log(`${v} ${c.accent} ${inkOn(c.accent)}`);' "$work/parity-cast.json" 2>/dev/null || true)
got=""
while read -r v acc ink; do
  : >"$tlog"
  wearing "$C4" "$v"
  fire session-start.json ".session_id = \"$C4\"" KLEPSYDRA_CAST="$work/parity-cast.json" TMUX="$fsock,1,0" TMUX_PANE=%3 >/dev/null
  got+="$v $acc $(sed -n 's/.*current-style bg=#[0-9A-Fa-f]*,fg=\(#[0-9a-f]*\),bold/\1/p' "$tlog")"$'\n'
done <<<"$want"
check "the hook's ink matches contrast.js for all eighteen" "$got" "$want"$'\n'
check "all eighteen were compared" "$(wc -l <<<"$want")" "18"

echo "fleet identity (#172)"
mkdir -p "$work/fleet-state" "$work/sock"
printf '%%7\n' >"$work/fleet-state/orchestrator.pane"
H=55555555-4444-4555-8666-777777777777
hfile="$dir/fleet/$H.json"
hfire() { fire "$1" ".session_id = \"$H\"" "${@:2}" >/dev/null; }
hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "the session in the orchestrator's pane on the fleet's server is Heph" "$(jq -c '[.orchestrator, .fleet_name]' "$hfile")" '[true,null]'
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/default,1,0" TMUX_PANE=%7
check "the same pane id on another tmux server is not" "$(jq -c .orchestrator "$hfile")" "false"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%8 KLEPSYDRA_AGENT=techne-evals
check "a worker names its agent and is not Heph" "$(jq -c '[.orchestrator, .fleet_name]' "$hfile")" '[false,"techne-evals"]'
hfire post-tool-bash.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%8
check "its agent stays through later events" "$(jq -r .fleet_name "$hfile")" "techne-evals"
rm -f "$hfile"; hfire session-start.json KLEPSYDRA_AGENT='../evil name'
check "an agent name that is not a plain name is not written" "$(jq -c .fleet_name "$hfile")" "null"
printf '%s\n' "$H" >"$work/fleet-state/orchestrator.session"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%9
check "review 1: with a session on record, that session is Heph wherever its pane" "$(jq -c .orchestrator "$hfile")" "true"
rm -f "$hfile"; hfire session-start.json
check "an orchestrator session on record outside tmux is Heph" "$(jq -c .orchestrator "$hfile")" "true"
W=66666666-4444-4555-8666-777777777777
wfile="$dir/fleet/$W.json"
fire session-start.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=sphragis >/dev/null
check "review 1: a worker relaunched into the old orchestrator pane after a tmux restart is not Heph" "$(jq -c .orchestrator "$wfile")" "false"
check "a window wears the record's face, never one a prompt quotes" \
  "[$(file_face '{"prompt":"\"face\":\"am_michael\"","face":"bf_isabella"}')] [$(file_face '{"face":null}')]" "[bf_isabella] []"
fire session-start.json ".session_id = \"$W\" | .source = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 >/dev/null
check "review 2: a /clear in the orchestrator's pane is Heph before the new session is recorded" "$(jq -c .orchestrator "$wfile")" "true"
fire post-tool-bash.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 >/dev/null
check "review 3: and stays Heph on its later events" "$(jq -c .orchestrator "$wfile")" "true"
fire post-tool-bash.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=sphragis >/dev/null
check "review 3: but not under a worker's agent name" "$(jq -c .orchestrator "$wfile")" "false"
fire post-tool-bash.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%8 >/dev/null
check "review 3: but not once it is in another pane" "$(jq -c .orchestrator "$wfile")" "false"
rm -f "$wfile"
fire session-start.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 KLEPSYDRA_AGENT=heph >/dev/null
check "review 2: a session launched as heph (a move, a recovery) is Heph at once" "$(jq -c .orchestrator "$wfile")" "true"
rm -f "$wfile"
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph >/dev/null
check "a session launched as heph outside tmux is Heph" "$(jq -c .orchestrator "$wfile")" "true"
# A `claude -p` that Heph runs from his Bash tool inherits his
# KLEPSYDRA_AGENT and TMUX_PANE, but it is a helper under his process: never
# the orchestrator, and it names no pane (so it never stands for his).
mkproc 1700 500 bash 8718000 S /bin/bash -c "claude -p review"
mkproc 1710 1700 claude 8718001 S claude -p review
mkproc 1720 1710 klepsydra-fleet 8718002 S bash "$hook"
NS=33333333-4444-4555-8666-777777777333
nsfile="$dir/fleet/$NS.json"
was_pane=$(cat "$work/fleet-state/orchestrator.pane" 2>/dev/null)
for on_record in "$W" ""; do
  if [[ -n $on_record ]]; then printf '%s\n' "$on_record" >"$work/fleet-state/orchestrator.session"; else rm -f "$work/fleet-state/orchestrator.session"; fi
  printf '%%3\n' >"$work/fleet-state/orchestrator.pane"
  rm -f "$nsfile"
  fire session-start.json ".session_id = \"$NS\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 KLEPSYDRA_AGENT=heph KLEPSYDRA_PID=1720 >/dev/null
  fire post-tool-bash.json ".session_id = \"$NS\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 KLEPSYDRA_AGENT=heph KLEPSYDRA_PID=1720 >/dev/null
  check "#333 ($([[ -n $on_record ]] && echo "session on record" || echo "no session on record")): Heph's claude -p is no orchestrator, wears a worker's face, names no pane" \
    "$(jq -c '[.orchestrator, (.face | . != "am_michael" and . != "bf_emma"), .tmux, .claude.pid]' "$nsfile")" '[false,true,null,1710]'
done
rm -f "$nsfile"
if [[ -n $was_pane ]]; then printf '%s\n' "$was_pane" >"$work/fleet-state/orchestrator.pane"; else rm -f "$work/fleet-state/orchestrator.pane"; fi
rm -f "$work/fleet-state/orchestrator.session" "$wfile"
fire session-start.json ".session_id = \"$W\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=sphragis >/dev/null
check "review 2: an agent launched under another name is never Heph, even in the orchestrator's pane" "$(jq -c .orchestrator "$wfile")" "false"
check "#222: a worker wears neither orchestrator face" "$(jq -c '.face | . == "am_michael" or . == "bf_emma"' "$wfile")" "false"
rm -f "$wfile"

# A helper detached from his shell has no Claude Code process above it; the
# session id launch.sh gave him tells it apart (12-21: an agy worker wore Athena).
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KERYX_VOICE=bf_emma >/dev/null
check "#884: a detached helper with his name and voice is a worker with a worker's face" \
  "$(jq -c '[.orchestrator, (.face | . != "bf_emma" and . != "am_michael")]' "$wfile")" '[false,true]'
mkproc 1500 1 claude 9400000 S claude -p review
mkproc 1510 1500 bash 9400001 S bash "$hook"
rm -f "$wfile"
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 >/dev/null
fire session-start.json ".session_id = \"$NS\" | .source = \"clear\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 >/dev/null
check "#884: and so is what its own /clear starts" "$(jq -c .orchestrator "$nsfile")" "false"
rm -f "$wfile" "$nsfile"
fire session-start.json ".session_id = \"$NS\" | .source = \"clear\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 >/dev/null
check "#884: a helper whose first record is missing is no orchestrator after a /clear either" "$(jq -c .orchestrator "$nsfile")" "false"
rm -f "$nsfile"
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 >/dev/null
check "#884: a detached helper is not in the pane it inherits, and leaves its colour alone" "$(jq -c .tmux "$wfile")" "null"
rm -f "$wfile"
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=sphragis KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 >/dev/null
check "#884: nor is a worker's" "$(jq -c .tmux "$wfile")" "null"
rm -f "$wfile"
for argv in "-p|check|$H|please" "--resume|$H|--fork-session|-p|review" "--resume=$H|-p|review"; do
  IFS='|' read -ra words <<<"$argv"
  mkproc 1500 1 claude 9400000 S claude "${words[@]}"
  fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=1510 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 >/dev/null
  check "#884: a helper whose command line names his id otherwise is still a helper: ${words[0]}" \
    "$(jq -c '[.orchestrator, .tmux, (.face | . != "bf_emma" and . != "am_michael")]' "$wfile")" '[false,null,true]'
  rm -f "$wfile"
done
mkproc 1500 1 claude 9400000 S claude "--session-id=$W" -p review
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$W" KLEPSYDRA_PID=1510 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 >/dev/null
check "#884: --session-id=ID is his launch too" "$(jq -c '[.orchestrator, .tmux.pane]' "$wfile")" '[true,"%3"]'
rm -f "$wfile"
mkproc 1500 1 claude 9400000 S claude -p review
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$H" KLEPSYDRA_PID=999 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 >/dev/null
check "#884: with no process found, the name decides, pane and all" "$(jq -c '[.orchestrator, .tmux.pane]' "$wfile")" '[true,"%3"]'
rm -f "$wfile"
# He keeps the role and the face in his own process, however a session starts
# there, whichever of its events lands first, and whatever became of the record
# of the one before. Started by hand, the record is all there is to go by.
mkproc 1500 1 claude 9400000 S claude --session-id "$W" --remote-control heph
for by_hand in "" 1; do
  me=("TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 KLEPSYDRA_PID=1510)
  [[ -n $by_hand ]] || me+=(KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$W")
  printf '%s\n' "$W" >"$work/fleet-state/orchestrator.session"
  printf '%%3\n' >"$work/fleet-state/orchestrator.pane"
  for how in clear fork resume early1 early2; do
    for before in whole damaged gone; do
      [[ -n $by_hand && $before != whole ]] && continue
      fire session-start.json ".session_id = \"$W\"" "${me[@]}" >/dev/null
      was=$(jq -c .face "$wfile")
      [[ $before == damaged ]] && printf '{"v":1,' >"$wfile"
      [[ $before == gone ]] && rm -f "$wfile"
      [[ $how == early* ]] && fire user-prompt.json ".session_id = \"$NS\"" "${me[@]}" >/dev/null
      [[ $how == early2 ]] && fire post-tool-bash.json ".session_id = \"$NS\"" "${me[@]}" >/dev/null
      fire session-start.json ".session_id = \"$NS\" | .source = \"${how/early?/clear}\"" "${me[@]}" >/dev/null
      fire post-tool-bash.json ".session_id = \"$NS\"" "${me[@]}" >/dev/null
      check "#884: the orchestrator${by_hand:+ started by hand} stays it, in his pane, with a reserved face: $how, his last record $before" \
        "$(jq -c '[.orchestrator, .tmux.pane, (.face | . == "am_michael" or . == "bf_emma")]' "$nsfile")" '[true,"%3",true]'
      [[ $before == whole ]] && check "#884: and it is the same face" "$(jq -c .face "$nsfile")" "$was"
      rm -f "$wfile" "$nsfile"
    done
  done
done
rm -f "$work/fleet-state/orchestrator.session"
if [[ -n $was_pane ]]; then printf '%s\n' "$was_pane" >"$work/fleet-state/orchestrator.pane"; else rm -f "$work/fleet-state/orchestrator.pane"; fi
fire session-start.json ".session_id = \"$W\"" KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION="$W" >/dev/null
check "#884: the session launch.sh started is the orchestrator" "$(jq -c .orchestrator "$wfile")" "true"
rm -f "$wfile"

echo "the orchestrator's face (#222)"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "no orchestrator.face: the orchestrator wears Hephaestus" "$(jq -r .face "$hfile")" "am_michael"
printf 'athena\n' >"$work/fleet-state/orchestrator.face"
hfire post-tool-bash.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "a session keeps the face it started with when the file changes" "$(jq -r .face "$hfile")" "am_michael"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "a new session reads athena: Athena" "$(jq -r .face "$hfile")" "bf_emma"
printf 'hephaestus\n' >"$work/fleet-state/orchestrator.face"
hfire post-tool-bash.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "and stays Athena through its later events" "$(jq -r .face "$hfile")" "bf_emma"
printf 'zeus\n' >"$work/fleet-state/orchestrator.face"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "an unknown name is Hephaestus" "$(jq -r .face "$hfile")" "am_michael"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=heph KERYX_VOICE=af_bella
check "#395 review: a launch voice that is no orchestrator face is ignored" "$(jq -r .face "$hfile")" "am_michael"
# Heph launched with a face voice wears it outright, so a card that
# shows up between launch.sh's face_now and this first event cannot flip it.
A=99999999-8888-4777-8666-555555555555
printf '%s\n' "{\"v\":1,\"session_id\":\"$A\",\"orchestrator\":true,\"face\":\"bf_emma\",\"ended\":{\"at\":1},\"last_active\":5}" >"$dir/fleet/$A.json"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=heph
check "#417 review: with Athena's card shown, a new Heph would wear Hephaestus" "$(jq -r .face "$hfile")" "am_michael"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=heph KERYX_VOICE=bf_emma
check "#417 review: launched with Athena's voice, Heph wears Athena" "$(jq -r .face "$hfile")" "bf_emma"
rm -f "$hfile" "$dir/fleet/$A.json"
# The handover launches the other face by her name, which launch.sh starts as
# heph in her voice; Hephaestus's card is still shown.
printf '%s\n' "{\"v\":1,\"session_id\":\"$A\",\"orchestrator\":true,\"face\":\"am_michael\",\"ended\":{\"at\":1},\"last_active\":5}" >"$dir/fleet/$A.json"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=heph KERYX_VOICE=bf_emma
check "#577: launched as athena (heph in her voice), he is the orchestrator wearing Athena" \
  "$(jq -c '[.orchestrator, .face]' "$hfile")" '[true,"bf_emma"]'
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=athena KLEPSYDRA_WORKER=1
check "#770: an agent named athena (a headless job) is no orchestrator" "$(jq -c .orchestrator "$hfile")" "false"
rm -f "$hfile" "$dir/fleet/$A.json"
printf '%s\n' "$H" >"$work/fleet-state/orchestrator.session"
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%9 KLEPSYDRA_AGENT=sphragis
check "#577: the session orchestrator.session names is the orchestrator whatever its launch name" "$(jq -c .orchestrator "$hfile")" "true"
rm -f "$hfile" "$work/fleet-state/orchestrator.session"
printf 'athena\n' >"$work/fleet-state/orchestrator.face"
# A worker made the orchestrator keeps its face; one who starts as him has his.
rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%9 KLEPSYDRA_AGENT=sphragis
was=$(jq -r .face "$hfile")
printf '%s\n' "$H" >"$work/fleet-state/orchestrator.session"
hfire post-tool-bash.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%9 KLEPSYDRA_AGENT=sphragis
check "a worker promoted to orchestrator keeps its face" "$(jq -c '[.orchestrator, .face]' "$hfile")" "[true,\"$was\"]"
rm -f "$work/fleet-state/orchestrator.session"
rm -f "$hfile" "$work/fleet-state/orchestrator.face"

echo "equal orchestrators (#244)"
B1=0b6e1c5a-1111-4222-8333-444455556666 B0=0b6e1c5a-0000-4222-8333-444455556666
O1=77777777-4444-4555-8666-777777777771 O2=77777777-4444-4555-8666-777777777772
# Its Claude process is pid PID (500, the fixtures' running claude, by default; 0 for none) in tmux pane PANE.
card() { # ID FACE open|ended BOOT LAST [PID] [PANE]: another orchestrator's card ("worker": a worker's)
  jq -nc --arg f "$2" --arg e "$3" --arg b "$4" --argjson last "$5" --argjson pid "${6:-500}" --arg pane "${7:-%1}" '{v: 1, session_id: "x", orchestrator: ($f != "worker"),
    started_at: $last, state_at: $last, host: {boot: $b, distro: null}, claude: {pid: $pid, start: 8717628}, tmux: {socket: "s", pane: $pane},
    ended: (if $e == "ended" then {reason: "other", at: $last} else null end)}
    + {face: (if $f == "worker" then "bm_george" else $f end)}' >"$dir/fleet/$1.json"
}
newface() { rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7; jq -r .face "$hfile"; rm -f "$hfile" "$dir/fleet/$O1.json" "$dir/fleet/$O2.json"; }
card "$O1" am_michael open "$B1" $((now - 60))
check "a live Hephaestus on the wall: the new orchestrator is Athena" "$(newface)" "bf_emma"
printf 'athena\n' >"$work/fleet-state/orchestrator.face"; card "$O1" bf_emma open "$B1" $((now - 60))
check "a live Athena: Hephaestus, whatever orchestrator.face says" "$(newface)" "am_michael"
rm -f "$work/fleet-state/orchestrator.face"
card "$O1" am_michael open "$B0" $((now - 600))
check "after a reboot, Hephaestus's card from the last boot still shown: Athena" "$(newface)" "bf_emma"
card "$O1" bf_emma open "$B1" $((now - 60)); card "$O2" am_michael ended "$B1" $((now - 10))
check "a live one counts before an ended one" "$(newface)" "am_michael"
card "$O1" bf_emma ended "$B1" $((now - 500)); card "$O2" am_michael ended "$B1" $((now - 50))
check "both shown, neither live: the face seen least recently" "$(newface)" "bf_emma"
card "$O1" worker open "$B1" $((now - 60))
check "a worker's card never counts" "$(newface)" "am_michael"
card "$O1" am_michael open "$B1" $((now - 900)) 4242; card "$O2" bf_emma ended "$B1" $((now - 30))
check "review: an open card whose Claude process is gone (a crash) is shown, not live" "$(newface)" "am_michael"
card "$O1" bf_emma open "$B0" $((now - 900)); card "$O2" am_michael ended "$B1" $((now - 60))
check "review: an open card from the last boot is shown, not live" "$(newface)" "bf_emma"
card "$O1" bf_emma ended "$B1" $((now - 300)); card "$O2" am_michael ended "$B1" $((now - 300))
check "review: seen at the same time: orchestrator.face's, Hephaestus with none" "$(newface)" "am_michael"
printf 'athena\n' >"$work/fleet-state/orchestrator.face"
card "$O1" bf_emma ended "$B1" $((now - 300)); card "$O2" am_michael ended "$B1" $((now - 300))
check "review 2: seen at the same time, orchestrator.face says athena: Athena" "$(newface)" "bf_emma"
rm -f "$work/fleet-state/orchestrator.face"
# A move (heph_move): the new session starts while the old active one and the warm backup both run.
mv_face() { # SUCCEEDS-SID: a new "heph" session's face, the move naming the session it replaces
  rm -f "$hfile"; hfire session-start.json "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_AGENT=heph ${1:+KLEPSYDRA_SUCCEEDS=$1}
  jq -r .face "$hfile"; rm -f "$hfile"
}
card "$O1" am_michael open "$B1" $((now - 5)); card "$O2" bf_emma open "$B1" $((now - 600))
check "review 3: a move from a busy Hephaestus, Athena the idle backup: the new one is Hephaestus" "$(mv_face "$O1")" "am_michael"
card "$O1" am_michael open "$B1" $((now - 600)); card "$O2" bf_emma open "$B1" $((now - 5))
check "review 3: and from a busy Athena, Hephaestus the backup: Athena" "$(mv_face "$O2")" "bf_emma"
card "$O1" am_michael open "$B1" $((now - 5)); card "$O2" bf_emma open "$B1" $((now - 600))
printf '%s\n' "$O1" >"$work/fleet-state/orchestrator.session"
check "review 4: a new backup started while both run (no move) is no successor: the face seen least recently" "$(mv_face "")" "bf_emma"
rm -f "$work/fleet-state/orchestrator.session"
rm -f "$dir/fleet/$O2.json"; card "$O1" am_michael open "$B1" $((now - 60))
check "review 3: with no backup, a move still takes the face that is free" "$(mv_face "$O1")" "bf_emma"
rm -f "$dir/fleet/$O1.json" "$dir/fleet/$O2.json"
printf 'Athena\r\n' >"$work/fleet-state/orchestrator.face"
check "none shown: orchestrator.face, read in any case and with a Windows line end" "$(newface)" "bf_emma"
rm -f "$work/fleet-state/orchestrator.face"
X1=88888888-4444-4555-8666-777777777771 X2=88888888-4444-4555-8666-777777777772
# fleet recover after a power cut: last boot's Hephaestus card still shows; Heph comes back as "heph", a worker as itself.
card "$O1" am_michael open "$B0" $((now - 900))
fire session-start.json ".session_id = \"$X1\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%3 KLEPSYDRA_AGENT=heph >/dev/null
fire session-start.json ".session_id = \"$X2\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%4 KLEPSYDRA_AGENT=sphragis >/dev/null
check "a recovery: the orchestrator wears the face that is free, the worker neither" \
  "$(jq -c '[.orchestrator, .face]' "$dir/fleet/$X1.json") $(jq -c '[.orchestrator, (.face | . == "am_michael" or . == "bf_emma")]' "$dir/fleet/$X2.json")" \
  '[true,"bf_emma"] [false,false]'
rm -f "$dir/fleet/$X1.json" "$dir/fleet/$X2.json" "$dir/fleet/$O1.json"
# A /clear: the same Claude process (its own, as the remote-link fixtures do) starts another id.
mkproc 1600 1 claude 9300000 S claude
mkproc 1610 1600 klepsydra-fleet 9300001 S bash "$hook"
card "$O1" am_michael open "$B1" $((now - 60))
fire session-start.json ".session_id = \"$X1\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=1610 >/dev/null
fire session-end.json ".session_id = \"$X1\" | .reason = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=1610 >/dev/null
rm -f "$dir/fleet/$O1.json"
fire session-start.json ".session_id = \"$X2\" | .source = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=1610 >/dev/null
check "a /clear keeps the cleared session's face, though that card still shows it" \
  "$(jq -r .face "$dir/fleet/$X1.json") $(jq -r .face "$dir/fleet/$X2.json")" "bf_emma bf_emma"
rm -f "$dir/fleet/$X1.json" "$dir/fleet/$X2.json"
card "$O1" bf_emma ended "$B1" $((now - 30)) 0 %7
fire session-start.json ".session_id = \"$X2\" | .source = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=810 >/dev/null
check "review: a /clear whose cleared session is not found keeps the face of its pane's newest orchestrator card" \
  "$(jq -r .face "$dir/fleet/$X2.json")" "bf_emma"
rm -f "$dir/fleet/$X2.json"
fire session-start.json ".session_id = \"$X2\" | .source = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=1610 >/dev/null
check "review 2: and so does one whose Claude process is known but matches no card" \
  "$(jq -r .face "$dir/fleet/$X2.json")" "bf_emma"
rm -f "$dir/fleet/$X2.json"
card "$O1" am_michael ended "$B0" $((now - 30)) 0 %7; card "$O2" am_michael open "$B1" $((now - 60))
fire session-start.json ".session_id = \"$X2\" | .source = \"clear\"" "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 KLEPSYDRA_PID=1610 >/dev/null
check "review 2: a card from the last boot in that pane is not its face; the free one is" \
  "$(jq -r .face "$dir/fleet/$X2.json")" "bf_emma"
rm -f "$dir/fleet/$X2.json" "$dir/fleet/$O1.json" "$dir/fleet/$O2.json"

echo "account"
mkdir -p "$work/cfg-team" "$work/cfg-me" "$work/cfg-bad"
jq -n '{oauthAccount: {accountUuid: "96130a18-106b-49a2-9b8e-a0b4d52aa214", organizationType: "claude_team", organizationName: "RIT-CS-DQL"}}' >"$work/cfg-team/.claude.json"
jq -n '{oauthAccount: {accountUuid: "6f5fe38b-9f23-4588-b57a-6efd1225cadd", organizationType: "claude_max"}}' >"$work/cfg-me/.claude.json"
jq -n '{oauthAccount: {accountUuid: "../x"}}' >"$work/cfg-bad/.claude.json"
A=44444444-4444-4555-8666-777777777777
afile="$dir/fleet/$A.json"
afire() { fire "$1" ".session_id = \"$A\"" "${@:2}" >/dev/null; }
afire session-start.json CLAUDE_CONFIG_DIR="$work/cfg-team"
check "account: a session names the account its config folder is logged in to" "$(jq -c .account "$afile")" '{"id":"96130a18-106b-49a2-9b8e-a0b4d52aa214","label":"RIT-CS-DQL"}'
afire post-tool-bash.json CLAUDE_CONFIG_DIR="$work/nowhere"
check "account: other events keep it without reading the config" "$(jq -r .account.label "$afile")" "RIT-CS-DQL"
afire user-prompt.json CLAUDE_CONFIG_DIR="$work/cfg-me"
check "account: a prompt reads it again" "$(jq -c .account "$afile")" '{"id":"6f5fe38b-9f23-4588-b57a-6efd1225cadd","label":"Personal"}'
afire user-prompt.json CLAUDE_CONFIG_DIR="$work/nowhere"
check "account: a config that cannot be read keeps the one it had" "$(jq -r .account.label "$afile")" "Personal"
rm -f "$afile"; afire session-start.json CLAUDE_CONFIG_DIR="$work/cfg-bad"
check "account: an id that is not a plain id is not written" "$(jq 'has("account")' "$afile")" "false"
rm -f "$afile"; afire session-start.json
check "account: no config, no account" "$(jq 'has("account")' "$afile")" "false"
mkdir -p "$work/cfg-ctl"; jq -n '{oauthAccount: {accountUuid: "a1", organizationType: "claude_team", organizationName: "RIT\nCS\u0007"}}' >"$work/cfg-ctl/.claude.json"
rm -f "$afile"; afire session-start.json CLAUDE_CONFIG_DIR="$work/cfg-ctl"
check "account: control characters leave a Team name, as the crate requires" "$(jq -r .account.label "$afile")" "RITCS"
mkdir -p "$work/cfg-two"; { cat "$work/cfg-team/.claude.json"; cat "$work/cfg-me/.claude.json"; } >"$work/cfg-two/.claude.json"
rm -f "$afile"; afire session-start.json CLAUDE_CONFIG_DIR="$work/cfg-two"
check "account: a config holding two documents is read by its first, and the event is still written" "$(jq -r .account.label "$afile") $(jq -r .state "$afile")" "RIT-CS-DQL new"
rm -f "$afile"

echo "remote control"

# The transcript's Remote Control lines (fixtures/remote-control.jsonl, one of
# each shape Claude Code writes, ids replaced by placeholders), appended one at
# a time to a transcript as Claude Code would, with a hook event after each.
R=33333333-4444-4555-8666-777777777777
rfile="$dir/fleet/$R.json"
tp="$work/projects/-home-aj-repo/$R.jsonl"
mkdir -p "${tp%/*}"
rc_line() { sed -n "${1}p" "$fixtures/remote-control.jsonl"; }
rc_fire() { # fixture now [filter]
  fire "$1" ".session_id = \"$R\" | .transcript_path = \"$tp\" | ${3:-.}" KLEPSYDRA_NOW="$2" >/dev/null
}
rc_url() { jq -r '.remote_url // "none"' "$rfile"; }
rnow=1792353000 # 19:50:00Z; the fixture's lines run from 19:50:10Z

: >"$tp"
rc_fire session-start.json "$rnow"
check "remote: none at start" "$(rc_url) $(jq .remote_since "$rfile")" "none $((rnow - 30))"
rc_line 1 >>"$tp"; rc_fire user-prompt.json $((rnow + 15))
check "remote: /remote-control connects" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 2 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 25))
check "remote: the bridge still up keeps the link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 3 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 35))
check "remote: the bridge gone drops it" "$(rc_url)" "none"
rc_line 4 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 45))
check "remote: a reconnect brings the new link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERagain"
rc_line 5 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 55))
check "remote: a disconnected notice drops it" "$(rc_url)" "none"
rc_line 6 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 65))
check "remote: an attributed attachment's url is the link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERattrib"
rc_line 7 >>"$tp"; rc_fire post-tool-bash.json $((rnow + 75))
check "remote: a link off claude.ai/code is dropped" "$(rc_url)" "none"
rc_line 4 | jq -c '.timestamp = "2026-10-18T19:51:30.000Z"' >>"$tp"; rc_line 8 >>"$tp"
rc_fire post-tool-bash.json $((rnow + 95))
check "remote: a line quoted in a reply is not Remote Control" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERagain"

# The phrase typed or quoted by AJ is no notice, and fills none of the slots
# kept for Remote Control's own lines.
{ rc_line 1
  for i in 1 2 3 4 5; do
    jq -nc --arg t "Remote Control disconnected again? ($i)" --arg at "2026-10-18T19:51:3$i.000Z" \
      '{type: "user", message: {role: "user", content: $t}, timestamp: $at}'
  done; } >"$tp"
check "remote: (five prompts quote the notice)" "$(grep -c '"content":"Remote Control disconnected' "$tp")" "5"
rm -f "$rfile"; rc_fire session-start.json $((rnow - 60)); rc_fire user-prompt.json $((rnow + 98))
check "remote: the phrase in a prompt is not the notice" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"

# Latest wins within one read, and a tail with none keeps what the file knew.
{ rc_line 1; rc_line 4; } >"$tp"; rc_fire post-tool-bash.json $((rnow + 100))
check "remote: of several, the latest wins" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERagain"
head -c 1100000 /dev/zero | tr '\0' 'x' >>"$tp"; printf '\n' >>"$tp"
rc_fire post-tool-bash.json $((rnow + 110))
check "remote: past the tail, the link stays" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERagain"

# A line too long to be Remote Control's own is skipped, and the event is
# still written (an argument over 128 KiB would fail jq and lose it).
head -c 200000 /dev/zero | tr '\0' 'y' >"$work/pad"
rc_line 3 | jq -c --rawfile pad "$work/pad" '.pad = $pad' >>"$tp"
check "remote: the overlong line is in the transcript" "$(tail -n 1 "$tp" | wc -c)" "$(( $(rc_line 3 | wc -c) + 200009 ))"
rc_fire user-prompt.json $((rnow + 120)) '.prompt = "after a long line"'
check "remote: an overlong line is skipped" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERagain"
check "remote: and the event is written" "$(jq -r .prompt.text "$rfile")" "after a long line"

# The session ends: no link. A resume is a new process: the lines its
# transcript already holds are the last process's, so it starts with none.
rc_fire session-end.json $((rnow + 130))
check "remote: an ended session has none" "$(rc_url)" "none"
# A process killed with no SessionEnd, then resumed: its transcript ends with
# the old process's connect, which is not this one's.
rc_fire session-start.json $((rnow + 140)) '.source = "resume"'
rc_line 1 | jq -c '.timestamp = "2026-10-18T19:52:25.000Z"' >>"$tp"; rc_fire user-prompt.json $((rnow + 150))
check "remote: (a link before the kill)" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_fire session-start.json $((rnow + 3600)) '.source = "resume"'
check "remote: a resumed session starts with none" "$(rc_url)" "none"
rc_fire user-prompt.json $((rnow + 3610))
check "remote: the last process's lines stay the last process's" "$(rc_url)" "none"
rc_line 1 | jq -c '.timestamp = "2026-10-18T20:50:20.000Z"' >>"$tp"
rc_fire user-prompt.json $((rnow + 3630))
check "remote: then its own connect counts" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_fire session-start.json $((rnow + 3700)) '.source = "compact"'
check "remote: a compaction keeps the link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"

# A file from before the field reads every line; a bad stored link is dropped.
jq -c 'del(.remote_since) | .remote_url = "https://evil.example/x"' "$rfile" >"$rfile.new" && mv "$rfile.new" "$rfile"
: >"$tp"; rc_fire post-tool-bash.json $((rnow + 3710))
check "remote: a stored link off claude.ai is dropped" "$(rc_url)" "none"
rc_line 1 >"$tp"; rc_fire post-tool-bash.json $((rnow + 3720))
check "remote: an old file without remote_since reads every line" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"

# Remote Control on from startup, or /remote-control answered at its menu,
# writes no line of its own; Claude Code's bridge-session record (no
# timestamp, re-appended every few lines) names the link instead.
bridge() { jq -nc --arg id "$1" --arg s "$R" '{type: "bridge-session", sessionId: $s, bridgeSessionId: $id, lastSequenceNum: 0}'; }
stamp() { jq -nc --arg at "$1" '{type: "user", message: {role: "user", content: "x"}, timestamp: $at}'; }
rm -f "$rfile"; : >"$tp"
rc_fire session-start.json $((rnow + 4000))
{ stamp 2026-10-18T20:56:50.000Z; bridge cse_01PLACEHOLDERbridge; } >>"$tp"
rc_fire post-tool-bash.json $((rnow + 4020))
check "remote: with no line of its own, the bridge record names the link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERbridge"
rc_line 5 | jq -c '.timestamp = "2026-10-18T20:57:00.000Z"' >>"$tp"; bridge cse_01PLACEHOLDERbridge >>"$tp"
rc_fire post-tool-bash.json $((rnow + 4040))
check "remote: an off line wins over the record Claude Code re-appends after it" "$(rc_url)" "none"
{ head -c 1100000 /dev/zero | tr '\0' 'x'; printf '\n'; } >>"$tp"
{ stamp 2026-10-18T20:58:00.000Z; bridge cse_01PLACEHOLDERbridge; } >>"$tp"
rc_fire post-tool-bash.json $((rnow + 4100))
check "remote: past the tail, the off line still holds against the record" "$(rc_url)" "none"
rc_fire session-start.json $((rnow + 5000)) '.source = "resume"'
rc_fire user-prompt.json $((rnow + 5010))
check "remote: a resumed session ignores the last process's record" "$(rc_url)" "none"
{ stamp 2026-10-18T21:13:40.000Z; bridge cse_01PLACEHOLDERnew; } >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5050))
check "remote: then its own record counts" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERnew"
rc_line 1 | jq -c '.timestamp = "2026-10-18T21:14:00.000Z"' >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5070))
check "remote: and a /remote-control line wins over it" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 5 | jq -c '.timestamp = "2026-10-18T21:15:00.000Z"' >>"$tp"; bridge cse_01PLACEHOLDERnew >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5090))
check "remote: (off again, the record still re-appended)" "$(rc_url)" "none"
rc_line 2 | jq -c '.timestamp = "2026-10-18T21:16:00.000Z"' >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5100))
check "remote: back on at the menu with no record after it yet: no link to give" "$(rc_url)" "none"
bridge cse_01PLACEHOLDERback >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5110))
check "remote: back on at the menu (only the bridge-up attachment), the next record names the link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERback"
rm -f "$rfile"; : >"$tp"
rc_fire session-start.json $((rnow + 5200))
{ rc_line 1 | jq -c '.timestamp = "2026-10-18T21:17:00.000Z"'; rc_line 2 | jq -c '.timestamp = "2026-10-18T21:17:01.000Z"'; } >>"$tp"
rc_fire post-tool-bash.json $((rnow + 5210))
check "remote: a bridge-up attachment right after /remote-control keeps its link" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
for bad in 'cse_01x/../evil' 'session_01x' 'cse_'; do
  rm -f "$rfile"; : >"$tp"
  rc_fire session-start.json $((rnow + 6000))
  { stamp 2026-10-18T21:30:30.000Z; bridge "$bad"; } >>"$tp"
  rc_fire post-tool-bash.json $((rnow + 6010))
  check "remote: bridge id '$bad' makes no link" "$(rc_url)" "none"
done
: >"$tp"; bridge cse_01PLACEHOLDERnostamp >>"$tp"
rm -f "$rfile"; rc_fire session-start.json $((rnow + 6100)); rc_fire post-tool-bash.json $((rnow + 6110))
check "remote: a record with no stamped line before it in the tail is no link" "$(rc_url)" "none"

# Only an absolute .jsonl path is read: a relative one would be read from
# wherever the hook runs (here the repo root, where the fixture is).
rc_line 1 >"$work/connect.jsonl"; rc_line 1 >"$work/connect.txt"
for bad in "connect.jsonl" "$work/connect.txt"; do
  rm -f "$rfile"
  ( cd "$work" && rc_fire session-start.json $((rnow - 60)) ".transcript_path = \"$bad\""
    rc_fire user-prompt.json $((rnow + 15)) ".transcript_path = \"$bad\"" )
  check "remote: transcript '$bad' is not read" "$(rc_url)" "none"
done
( cd "$work" && rc_fire user-prompt.json $((rnow + 16)) ".transcript_path = \"$work/connect.jsonl\"" )
check "remote: (the same line read from its absolute path)" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"

# No transcript, a relative one, or one that reads as an option: no link, and no failure.
for bad in "" "relative/$R.jsonl" "-n" "$work/missing.jsonl" "$work/projects"; do
  rm -f "$rfile"
  out=$(fire session-start.json ".session_id = \"$R\" | .transcript_path = \"$bad\"" KLEPSYDRA_NOW="$rnow"); rc=$?
  check "remote: transcript '$bad' is ignored" "$rc|$out|$(rc_url)|$(jq -r .state "$rfile")" "0||none|new"
done

# /clear ends the session and starts another id in the same Claude process,
# whose Remote Control stays up; the new transcript's only line about it is an
# attachment with no link and sendUserFileHint true. A Claude process of
# their own, since every other fixture session shares pid 500.
mkproc 1500 1 claude 9200000 S claude
mkproc 1510 1500 klepsydra-fleet 9200001 S bash "$hook"
r1fire() { fire "$1" ".session_id = \"$R\" | .transcript_path = \"$tp\" | ${3:-.}" KLEPSYDRA_NOW="$2" KLEPSYDRA_PID=1510 >/dev/null; }
R2=33333333-4444-4555-8666-888888888888
rfile2="$dir/fleet/$R2.json"
tp2="${tp%/*}/$R2.jsonl"
rm -f "$rfile"
rc_line 1 >"$tp"; r1fire session-start.json "$rnow"; r1fire user-prompt.json $((rnow + 15))
check "remote: (a link before /clear)" "$(rc_url)" "https://claude.ai/code/session_01PLACEHOLDERconnect"
r1fire session-end.json $((rnow + 100)) '.reason = "clear"'
check "remote: a cleared session keeps its link on file" "$(jq -r '[.state, .remote_url] | join(" ")' "$rfile")" \
  "ended https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 2 | jq -c '.timestamp = "2026-10-18T19:51:45.000Z"' >"$tp2"
c2fire() { fire "$1" ".session_id = \"$R2\" | .transcript_path = \"$tp2\" | ${3:-.}" KLEPSYDRA_NOW="$2" KLEPSYDRA_PID=1510 "${@:4}" >/dev/null; }
c2fire session-start.json $((rnow + 101)) '.source = "clear"'
check "remote: /clear carries the link to the new session" "$(jq -r '.remote_url // "none"' "$rfile2")" \
  "https://claude.ai/code/session_01PLACEHOLDERconnect"
c2fire user-prompt.json $((rnow + 110))
check "remote: and keeps it on the next event" "$(jq -r '.remote_url // "none"' "$rfile2")" \
  "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 3 | jq -c '.timestamp = "2026-10-18T19:52:00.000Z"' >>"$tp2"; c2fire user-prompt.json $((rnow + 125))
check "remote: an off word after /clear drops it" "$(jq -r '.remote_url // "none"' "$rfile2")" "none"
rm -f "$rfile2"; : >"$tp2"
c2fire session-start.json $((rnow + 130)) '.source = "startup"'
check "remote: a new process takes no cleared link" "$(jq -r '.remote_url // "none"' "$rfile2")" "none"
rm -f "$rfile2"
c2fire session-start.json $((rnow + 131)) '.source = "clear"' KLEPSYDRA_PID=710
check "remote: another process's cleared link is not taken" "$(jq -r '.remote_url // "none"' "$rfile2")" "none"
# A link turned off after one /clear stays off after the next.
R3=33333333-4444-4555-8666-999999999999
rfile3="$dir/fleet/$R3.json"
tp3="${tp%/*}/$R3.jsonl"; : >"$tp3"
c3fire() { fire "$1" ".session_id = \"$R3\" | .transcript_path = \"$tp3\" | ${3:-.}" KLEPSYDRA_NOW="$2" KLEPSYDRA_PID=1510 >/dev/null; }
rm -f "$rfile2"; : >"$tp2"
c2fire session-start.json $((rnow + 200)) '.source = "clear"'
check "remote: (the next /clear carries it)" "$(jq -r '.remote_url // "none"' "$rfile2")" \
  "https://claude.ai/code/session_01PLACEHOLDERconnect"
rc_line 3 | jq -c '.timestamp = "2026-10-18T19:53:30.000Z"' >>"$tp2"; c2fire user-prompt.json $((rnow + 215))
c2fire session-end.json $((rnow + 220)) '.reason = "clear"'
c3fire session-start.json $((rnow + 221)) '.source = "clear"'
check "remote: a link turned off before /clear stays off" "$(jq -r '.remote_url // "none"' "$rfile3")" "none"
# Another distro or an earlier boot can reuse the pid and start time.
for host in '.host.distro = "Other"' '.host.boot = "0b6e1c5a-9999-4222-8333-444455556666"'; do
  for f in "$rfile" "$rfile2"; do
    jq -c "$host | .remote_url = \"https://claude.ai/code/session_01PLACEHOLDERconnect\" | .written_at = $((rnow + 300))" "$f" >"$f.new" && mv "$f.new" "$f"
  done
  rm -f "$rfile3"
  c3fire session-start.json $((rnow + 301)) '.source = "clear"'
  check "remote: a link from $host is not taken" "$(jq -r '.remote_url // "none"' "$rfile3")" "none"
  for f in "$rfile" "$rfile2"; do
    jq -c '.host.distro = null | .host.boot = "0b6e1c5a-1111-4222-8333-444455556666"' "$f" >"$f.new" && mv "$f.new" "$f"
  done
done

# Two sessions last active in the same second: the later started is the newer.
for f in "$rfile" "$rfile2"; do
  jq -c ".written_at = $((rnow + 400)) | .state_at = $((rnow + 400))" "$f" >"$f.new" && mv "$f.new" "$f"
done
jq -c ".started_at = $((rnow + 1)) | .remote_url = \"https://claude.ai/code/session_01PLACEHOLDERconnect\"" "$rfile" >"$rfile.new" && mv "$rfile.new" "$rfile"
jq -c ".started_at = $((rnow + 200)) | del(.remote_url)" "$rfile2" >"$rfile2.new" && mv "$rfile2.new" "$rfile2"
rm -f "$rfile3"
c3fire session-start.json $((rnow + 400)) '.source = "clear"'
check "remote: a same-second tie goes to the later started" "$(jq -r '.remote_url // "none"' "$rfile3")" "none"

echo "queue command"

# The command names the Queue panel's file in queue.json; under WSL it hands
# the Windows app a Windows path. A proc root without osrelease is not WSL.
qdir="$work/queue-data"
qproc="$work/queue-proc"
mkdir -p "$qproc/sys/kernel" "$work/wslbin"
queue() { KLEPSYDRA_DIR=$qdir KLEPSYDRA_PROC=$qproc bash "$hook" queue "$@"; }
out=$(queue set /home/aj/queue.md --by "Hermes (orchestrator)"); rc=$?
check "queue set: says so" "$rc|$out" "0|The Queue panel now reads /home/aj/queue.md, kept by Hermes (orchestrator)."
check "queue set: path and keeper" "$(jq -c . "$qdir/queue.json")" '{"path":"/home/aj/queue.md","by":"Hermes (orchestrator)","voice":null}'
check "queue set: no temp file left" "$(find "$qdir" -name '*.tmp' | wc -l)" "0"
queue set /home/aj/other.md >/dev/null
check "queue set: no --by keeps no one" "$(jq -c . "$qdir/queue.json")" '{"path":"/home/aj/other.md","by":null,"voice":null}'
# A keeper typed with --by is kept as typed. Without --by, run from a Claude
# Code session with a face, the hook names the keeper itself: the face, and
# that character's name in the theme worn, which the panel follows.
insession() { KLEPSYDRA_DIR=$qdir KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_PID=${PID:-600} KLEPSYDRA_CAST="$here/../src/fleet/themes/${THEME:-kourai}.json" bash "$hook" queue set "$@"; }
mkdir -p "$qdir/fleet"; QO="$qdir/fleet/99999999-4444-4555-8666-777777777779.json"
keeper_wears() { jq -nc --arg f "$1" '{v: 1, session_id: "x", face: $f, ended: null, claude: {pid: 500, start: 8717628}}' >"$QO"; }
keeper_wears am_michael
insession /home/aj/q.md --by "Heph (orchestrator)" >/dev/null
check "queue set --by in a session: as typed, no voice" "$(jq -c '[.by, .voice]' "$qdir/queue.json")" '["Heph (orchestrator)",null]'
out=$(insession /home/aj/q.md)
check "queue set in a session: the hook names the keeper" "$(jq -c '[.by, .voice]' "$qdir/queue.json")" '["Hephaestus","am_michael"]'
check "queue set in a session: and says so" "$out" "The Queue panel now reads /home/aj/q.md, kept by Hephaestus."
out=$(THEME=professions insession /home/aj/q.md)
check "queue set in a session: named in the theme worn" "$(jq -c '[.by, .voice]' "$qdir/queue.json")|$out" '["Foreman","am_michael"]|The Queue panel now reads /home/aj/q.md, kept by Foreman.'
keeper_wears bm_george
insession /home/aj/q.md >/dev/null
check "queue set in a worker's session: its own face" "$(jq -c '[.by, .voice]' "$qdir/queue.json")" '["Chronos","bm_george"]'
jq -c '.ended = {reason: "clear", at: 5}' "$QO" >"$QO.n" && mv "$QO.n" "$QO"
insession /home/aj/q.md >/dev/null
check "#226 review: an ended session of the same process names no one" "$(jq -r .by "$qdir/queue.json")" "null"
rm -f "$QO"
out=$(PID=810 insession /home/aj/q.md)
check "queue set outside any session: no keeper" "$(jq -c '[.by, .voice]' "$qdir/queue.json")|$out" '[null,null]|The Queue panel now reads /home/aj/q.md.'
( cd "$work" && queue set rel.md >/dev/null )
check "queue set: a relative path is made absolute" "$(jq -r .path "$qdir/queue.json")" "$work/rel.md"
check "queue show: prints queue.json" "$(queue show)" "$(cat "$qdir/queue.json")"
for args in "set" "set a b" "set a --by" "set a --by x y" "set --" "set -x" "nope" ""; do
  # shellcheck disable=SC2086 # each case is its words
  out=$(queue $args 2>&1); rc=$?
  check "queue $args: usage, exit 2" "$rc|${out%% *}" "2|usage:"
done
# --by follows the panel's rule (queue.rs `kept`), so a name it would drop is refused here.
queue set /home/aj/q.md --by "  Hermes  " >/dev/null
check "queue set --by: trimmed" "$(jq -r .by "$qdir/queue.json")" "Hermes"
long80=$(printf 'é%.0s' {1..80})
queue set /home/aj/q.md --by "$long80" >/dev/null
check "queue set --by: 80 characters, not bytes, is the cap" "$(jq -r '.by | length' "$qdir/queue.json")" "80"
before=$(cat "$qdir/queue.json")
for by in $'a\nb' "$long80é" "   " $'tab\there'; do
  out=$(queue set /home/aj/other.md --by "$by" 2>&1); rc=$?
  check "queue set --by $(printf %q "$by" | cut -c1-12): refused, nothing written" "$rc|${out%% --by*}|$(cat "$qdir/queue.json")" "2|klepsydra:|$before"
done
out=$(queue set "$work" 2>&1); rc=$?
check "queue set: a folder is refused" "$rc|${out##* is }" "2|a folder; name the queue file"
mkdir -p "$work/qblock/queue.json"
out=$(KLEPSYDRA_DIR=$work/qblock KLEPSYDRA_PROC=$qproc bash "$hook" queue set /home/aj/q.md 2>&1); rc=$?
check "queue set: an unwritable queue.json says so, and leaves nothing" "$rc|${out%%:*}|$(find "$work/qblock" -mindepth 1 | wc -l)" "1|klepsydra|1"
# The Needs you panel's file goes in needs.json the same way, and never
# touches queue.json.
needs() { KLEPSYDRA_DIR=$qdir KLEPSYDRA_PROC=$qproc bash "$hook" needs "$@"; }
qbefore=$(cat "$qdir/queue.json")
out=$(needs show)
check "#276 needs show: none yet, says where the panel reads" "$out" "No needs.json: the Needs you panel reads needs-you.md beside the queue file."
out=$(needs set /home/aj/asks.md --by "Athena"); rc=$?
check "#276 needs set: says so" "$rc|$out" "0|The Needs you panel now reads /home/aj/asks.md, kept by Athena."
check "#276 needs set: path and keeper in needs.json" "$(jq -c . "$qdir/needs.json")" '{"path":"/home/aj/asks.md","by":"Athena","voice":null}'
check "#276 needs set: queue.json untouched" "$(cat "$qdir/queue.json")" "$qbefore"
out=$(needs set "$work" 2>&1); rc=$?
check "#276 needs set: a folder is refused" "$rc|${out##* is }" "2|a folder; name the Needs you file"
out=$(needs set 2>&1); rc=$?
check "#276 needs: its own usage" "$rc|$out" "2|usage: klepsydra-fleet.sh needs set PATH [--by NAME] | clear | show"
out=$(needs clear)
check "#276 needs clear: back to the default, queue.json kept" "$out|$([[ -e $qdir/needs.json ]] && echo kept || echo gone)|$(cat "$qdir/queue.json")" \
  "The Needs you panel reads needs-you.md beside the queue file again.|gone|$qbefore"
# shellcheck disable=SC2016 # the stub script expands its own arguments
printf '#!/bin/sh\n[ "$1" = -w ] && [ "$2" = -- ] && printf "C:%%s\\n" "$3"\n' >"$work/wslbin/wslpath"
chmod +x "$work/wslbin/wslpath"
echo "6.6.87.2-microsoft-standard-WSL2" >"$qproc/sys/kernel/osrelease"
PATH="$work/wslbin:$PATH" queue set /mnt/c/q.md >/dev/null
check "queue set under WSL: a Windows path" "$(jq -r .path "$qdir/queue.json")" "C:/mnt/c/q.md"
printf '#!/bin/sh\nexit 1\n' >"$work/wslbin/wslpath"
before=$(cat "$qdir/queue.json")
out=$(PATH="$work/wslbin:$PATH" queue set /nowhere.md 2>&1); rc=$?
check "queue set under WSL: no Windows path, nothing written" "$rc|$out|$(cat "$qdir/queue.json")" "1|klepsydra: /nowhere.md has no Windows path|$before"
rm -f "$qproc/sys/kernel/osrelease"
out=$(queue clear); rc=$?
check "queue clear: the default again" "$rc|$out|$([[ -e $qdir/queue.json ]] && echo kept || echo gone)" "0|The Queue panel reads its default file again.|gone"
check "queue show: none" "$(queue show)" "No queue.json: the Queue panel reads its default file."
out=$(KLEPSYDRA_DIR=""; queue_cmd show 2>&1); rc=$? # the sourced hook's: a run would find the real folder
check "queue: no data folder is an error" "$rc|$out" "1|klepsydra: no data folder (set KLEPSYDRA_DIR)"

echo "#217: an answer no hook reports"
# Its own per run, so two suites at once never see each other's watcher.
A=$(printf '21700000-0000-4000-8000-%012d' "$$")
afile="$dir/fleet/$A.json"
afield() { jq -c "$1" "$afile"; }
askfire() { # fixture [filter] [VAR=value...]; in pane %7 of the fleet socket
  local fx=$1 f=${2:-.}
  shift; (( $# )) && shift
  fire "$fx" ".session_id = \"$A\" | $f" TMUX="$work/sock/klepsydra,1,0" TMUX_PANE=%7 "$@"
}
watch_ask_run() { # [max seconds]
  env KLEPSYDRA_DIR="$dir" KLEPSYDRA_BOOT_ID="$boot_file" KLEPSYDRA_NOW="$now" KLEPSYDRA_ASK_TICK=0.05 \
    KLEPSYDRA_ASK_MAX="${1:-20}" bash "$hook" watch-ask "$A"
}
now=1792360000 askfire session-start.json
now=1792360010 askfire user-prompt.json
: >"$work/setsid.log"
now=1792360020 fire permission-request.json ".session_id = \"$A\"" KLEPSYDRA_ASK_WATCH=1
check "outside tmux: no watcher" "$(cat "$work/setsid.log")" ""
now=1792360020 askfire permission-request.json . KLEPSYDRA_ASK_WATCH=1
check "a permission prompt in a pane starts its watcher" "$(cat "$work/setsid.log")" "-f bash $hook watch-ask $A"
check "the file names the pane the watcher reads" "$(afield .tmux)" "{\"socket\":\"$work/sock/klepsydra\",\"pane\":\"%7\"}"
# With a real setsid, the watcher runs and the fleet-wide lock is free (a
# watcher that kept the hook's lock fd froze every card).
cp "$stub/setsid" "$work/setsid.stub"
printf '#!/bin/sh\nexec /usr/bin/setsid "$@"\n' >"$stub/setsid"
cp "$fixtures/pane-permission-2.1.302.txt" "$work/screen"
now=1792360025 askfire permission-request.json . KLEPSYDRA_ASK_WATCH=1 KLEPSYDRA_ASK_MAX=3 KLEPSYDRA_ASK_TICK=0.05
for _ in $(seq 60); do
  pgrep -f "watch-ask $A" >/dev/null && [[ -e "$LOCK_DIR/klepsydra-ask-$UID-$A.lock" ]] &&
    ! flock -w 0 "$LOCK_DIR/klepsydra-ask-$UID-$A.lock" true && break
  sleep 0.05
done
check "a real watcher starts and holds its ask lock" \
  "$(pgrep -f "watch-ask $A" >/dev/null && echo running) $(flock -w 0 "$LOCK_DIR/klepsydra-ask-$UID-$A.lock" true || echo held)" "running held"
check "a real watcher leaves the fleet lock free" \
  "$(pgrep -f "watch-ask $A" >/dev/null && echo running) $(flock -w 0 "$LOCK" true && echo free)" "running free"
for _ in $(seq 50); do pgrep -f "watch-ask $A" >/dev/null || break; sleep 0.1; done
check "and it ends at its time limit" "$(pgrep -f "watch-ask $A" >/dev/null && echo running || echo ended)" "ended"
mv -f -- "$work/setsid.stub" "$stub/setsid"

cp "$fixtures/pane-permission-2.1.302.txt" "$work/screen"
now=1792360030
watch_ask_run & wpid=$!
sleep 0.5
check "the dialog on screen: still needs you" "$(afield .state)" '"needs_you"'
cp "$fixtures/pane-working-tool-2.1.302.txt" "$work/screen"
timeout 10 tail --pid="$wpid" -f /dev/null
check "the dialog gone (approved): working, and the watcher ends" \
  "$(afield '[.state, .reason, .needs, .state_at]')|$(kill -0 "$wpid" 2>/dev/null && echo running || echo ended)" '["working",null,null,1792360030]|ended'

now=1792360040 askfire permission-request.json
iscreen=$fixtures/pane-idle-2.1.302.txt
printf '%s\n' "$iscreen" "$iscreen" "$iscreen" GONE >"$work/screens"
now=1792360045 watch_ask_run 20
rm -f -- "$work/screens"
check "a dialog never seen on screen is never cleared" "$(afield '[.state, .reason]')" '["needs_you","approve Bash"]'
cp "$fixtures/pane-permission-2.1.302.txt" "$work/screen"
echo fail >"$work/tmux.mode"
now=1792360046 watch_ask_run 5 & wpid=$!
timeout 2 tail --pid="$wpid" -f /dev/null
rm -f "$work/tmux.mode"
check "the pane gone: the watcher ends at once, the ask stays" \
  "$(kill -0 "$wpid" 2>/dev/null && echo running || echo ended) $(afield .state)" 'ended "needs_you"'
wait "$wpid" 2>/dev/null
before=$(<"$afile")
ask_answered "$afile" 1792360001 1792360047
check "an answer to an earlier ask changes nothing" "$(<"$afile")" "$before"
ask_answered "$afile" 1792360040 1792360047
check "the answer to this ask" "$(afield '[.state, .needs, .state_at]')" '["working",null,1792360047]'
check "and its turn count stamped with the write, as the hook stamps it" "$(afield '.turns_at == .written_at')" "true"
check "#230 review 2: the sourced hook's lock and prune stamp are the suite's own" "$([[ $LOCK == "$work"/* && $PRUNE_STAMP == "$work"/* ]] && echo own)" "own"
# An ask after the turn ended with nothing left running, its file holding no
# .background key (the hook deletes an empty one): done, as the hook reads it.
jq -c '.state = "needs_you" | .state_at = 1792360060 | .needs = {tool: "Bash", turn_over: true} | del(.background)' "$afile" >"$work/a.tmp" && mv -f -- "$work/a.tmp" "$afile"
ask_answered "$afile" 1792360060 1792360061
check "#230 review 2: answered after the turn, no background key: done" "$(afield '[.state, .reason]')" '["done",null]'
# A busy fleet lock when the answer is seen: the watcher tries again and the
# answer lands once the lock is free, never lost.
now=1792360062 askfire permission-request.json
cp "$fixtures/pane-permission-2.1.302.txt" "$work/screen"
now=1792360063 watch_ask_run 15 & wpid=$!
sleep 0.4
flock "$LOCK" sleep 6.5 & lpid=$!
sleep 0.2
cp "$fixtures/pane-working-tool-2.1.302.txt" "$work/screen"
sleep 2
check "#230 review 2: while the fleet lock is busy, the ask still waits" "$(afield .state)" '"needs_you"'
timeout 20 tail --pid="$wpid" -f /dev/null
kill "$wpid" 2>/dev/null; wait "$wpid" "$lpid" 2>/dev/null # a failed case leaves no watcher to act on later asks
check "#230 review 2: once it is free, the answer lands" "$(afield '[.state, .needs]')" '["working",null]'
# The dialog is both lines: the question alone, or the option alone, then gone,
# was never a dialog, so the ask stays.
grep -v '1\. Yes' "$fixtures/pane-permission-2.1.302.txt" >"$work/q-only.txt"
grep -v 'Do you want to proceed' "$fixtures/pane-permission-2.1.302.txt" >"$work/o-only.txt"
for half in q-only o-only; do
  now=1792360070 askfire permission-request.json
  printf '%s\n' "$work/$half.txt" "$iscreen" "$iscreen" "$iscreen" GONE >"$work/screens"
  now=1792360071 watch_ask_run 20
  rm -f -- "$work/screens"
  check "#230 review 2: $half on screen, then gone: never a dialog, the ask stays" "$(afield .state)" '"needs_you"'
done

pscreen=$fixtures/pane-permission-2.1.302.txt iscreen=$fixtures/pane-idle-2.1.302.txt
now=1792360048 askfire permission-request.json
# Two misses with the dialog back between them: each sighting starts the count again.
printf '%s\n' "$pscreen" "$iscreen" "$pscreen" "$iscreen" GONE >"$work/screens"
now=1792360049 watch_ask_run 20
check "one look without the dialog is not an answer, nor two looks apart" "$(afield '[.state, .reason]')" '["needs_you","approve Bash"]'
printf 'jq -c ".state_at = 1792360099" "%s" >"%s.new" && mv -f "%s.new" "%s"\n' "$afile" "$afile" "$afile" "$afile" >"$work/new-ask.sh"
printf '%s\n' "$pscreen $work/new-ask.sh" "$iscreen" "$iscreen" GONE >"$work/screens"
now=1792360100 watch_ask_run 20
check "a dialog seen for one ask is not seen for the next" "$(afield '[.state, .state_at]')" '["needs_you",1792360099]'
rm -f "$work/screens"

now=1792360110 askfire pre-tool-question.json
printf '%s\n' "$pscreen" "$iscreen" "$iscreen" GONE >"$work/screens"
now=1792360111 watch_ask_run 20
check "a question is not a permission: the watcher leaves it" "$(afield '[.state, .reason]')" '["needs_you","question"]'
rm -f "$work/screens"

echo "#217: a subagent's ask ends with it"
now=1792360160 askfire subagent-start.json '.agent_id = "agent-217"'
now=1792360161 askfire permission-request.json '.agent_id = "agent-217"'
now=1792360162 askfire subagent-stop.json '.agent_id = "agent-other"'
check "another subagent stopping leaves the ask" "$(afield '[.state, .needs.by]')" '["needs_you","agent-217"]'
now=1792360163 askfire subagent-stop.json '.agent_id = "agent-217"'
check "the asker stopping (denied, or done) ends its ask" "$(afield '[.state, .reason, .needs]')" '["working",null,null]'
now=1792360170 askfire permission-request.json
now=1792360171 askfire subagent-stop.json '.agent_id = null'
check "a subagent stop naming no agent leaves the session's own ask" "$(afield '[.state, .needs.by]')" '["needs_you",""]'

echo "the fleet registry follows a session at the event (#261)"
mkdir -p "$work/fleet-state"
printf '#!/usr/bin/env bash\nprintf "%%s|" "$@" >>"%s/reg-events"; echo >>"%s/reg-events"\n' "$work" "$work" >"$work/fleet-state/registry-event.sh"
rm -f "$work/reg-events" "$rfile" "$rfile2" "$rfile3"
r1fire session-start.json "$rnow"
check "with no agent registered, the registry is not called" "$(cat "$work/reg-events" 2>/dev/null)" ""
printf '%%7\tw\t/b.src\t%s\t/w\n' "$R" >"$work/fleet-state/panes.tsv"
fire session-end.json ".session_id = \"$R\" | .reason = \"clear\"" KLEPSYDRA_NOW=$((rnow + 10)) KLEPSYDRA_PID=1510 "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7 >/dev/null
c2fire session-start.json $((rnow + 11)) '.source = "clear"' "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
c2fire session-start.json $((rnow + 12)) '.source = "compact"'
c2fire session-end.json $((rnow + 13)) '.reason = "prompt_input_exit"' "TMUX=$work/sock/klepsydra,1,0" TMUX_PANE=%7
check "an end with its reason, a /clear with the session it cleared, its pane and its server, no compact" "$(cat "$work/reg-events")" \
"SessionEnd|$R|clear|%7||$work/sock/klepsydra|
SessionStart|$R2|clear|%7|$R|$work/sock/klepsydra|
SessionEnd|$R2|prompt_input_exit|%7||$work/sock/klepsydra|"
rm -f "$work/fleet-state/registry-event.sh" "$work/fleet-state/panes.tsv" "$work/reg-events" "$rfile" "$rfile2"

echo "day log (#656)"
hdir="$work/hist/dev.ajsoftworks.klepsydra"
H=22222222-3333-4444-8555-666666666666
hday() { TZ=UTC printf '%(%F)T' "$1"; }
hlog() { cat "$hdir/history/hook-$(hday "$1").jsonl" 2>/dev/null; }
hfire() { # now fixture [filter] [VAR=value...]
  local saved_dir=$dir saved_now=$now fx flt
  dir=$hdir now=$1
  fx=$2 flt=${3:-.}
  shift 2; (( $# )) && shift
  fire "$fx" ".session_id = \"$H\" | $flt" "$@" >/dev/null
  dir=$saved_dir now=$saved_now
}
hn=1792400000
hfire $hn session-start.json
hfire $((hn + 1)) user-prompt.json
hfire $((hn + 2)) post-tool-bash.json '.tool_input.command = "git add -A && git commit -m \"x\" && git push -u origin HEAD" | .duration_ms = 3000 | .tool_response.stdout = "[feat/x 1a2b3c4] x\n 1 file changed\n" | .tool_response.stderr = "To github.com:a/b.git\n * [new branch]      HEAD -> feat/x\nbranch '"'"'feat/x'"'"' set up to track '"'"'origin/feat/x'"'"'.\n"'
hfire $((hn + 300)) post-tool-bash.json '.tool_input.command = "cd /r && flock -o /tmp/fleet-heavy.lock make test" | .duration_ms = 240000'
hfire $((hn + 301)) post-tool-bash.json '.tool_input.command = "gh pr create --fill" | .tool_response.stdout = "https://github.com/ajbarea/klepsydra/pull/42\n"'
hfire $((hn + 302)) post-tool-bash.json '.hook_event_name = "PostToolUseFailure" | .tool_input.command = "git commit -m y"'
hfire $((hn + 303)) post-tool-bash-background.json '.tool_input.command = "git push"'
hfire $((hn + 304)) post-tool-bash-timed-out.json '.tool_input.command = "gh pr merge 42 --squash"'
hfire $((hn + 305)) post-tool-bash.json '.tool_input.command = "cat >m <<'"'"'EOF'"'"'\ngit commit -m z\nEOF\ngh pr merge 7" | .tool_response.stdout = "✓ Squashed and merged pull request ajbarea/klepsydra#7 (x)\n"'
hfire $((hn + 310)) pre-tool-question.json
hfire $((hn + 320)) stop.json
hfire $((hn + 330)) stop-failure.json
hfire $((hn + 340)) session-end.json
# Ships come from git's own reflog (reflog_ships, against real git below): these
# events run no git, so they log none.
check "a line per state change and long tool call; a call that ran no git ships nothing" "$(hlog $hn)" \
"{\"v\":1,\"t\":$hn,\"sid\":\"$H\",\"k\":\"state\",\"s\":\"new\"}
{\"v\":1,\"t\":$((hn + 1)),\"sid\":\"$H\",\"k\":\"state\",\"s\":\"working\"}
{\"v\":1,\"t\":$((hn + 300)),\"sid\":\"$H\",\"k\":\"tool\",\"from\":$((hn + 60)),\"note\":\"flock\"}
{\"v\":1,\"t\":$((hn + 304)),\"sid\":\"$H\",\"k\":\"tool\",\"from\":$((hn + 184)),\"note\":\"gh\"}
{\"v\":1,\"t\":$((hn + 310)),\"sid\":\"$H\",\"k\":\"state\",\"s\":\"needs_you\"}
{\"v\":1,\"t\":$((hn + 320)),\"sid\":\"$H\",\"k\":\"state\",\"s\":\"done\"}
{\"v\":1,\"t\":$((hn + 330)),\"sid\":\"$H\",\"k\":\"state\",\"s\":\"error\"}
{\"v\":1,\"t\":$((hn + 340)),\"sid\":\"$H\",\"k\":\"state\",\"s\":\"ended\"}"
check "every line is JSON with the fields the reader takes" \
  "$(hlog $hn | jq -c 'select((.v == 1) and (.t | type) == "number" and (.sid | length) == 36 and (.k | IN("state", "tool", "ship")))' | wc -l)" "8"
check "the log is the session's only new file in the history folder" "$(ls "$hdir/history")" "hook-$(hday $hn).jsonl"

hfire $((hn + 86400)) session-start.json '.source = "resume"'
check "a new UTC day starts a new file" "$(hlog $((hn + 86400)) | jq -r .s)" "done"

echo "day log: what shipped, against real git (#656)"
# Each case runs in real bash with real git, in a fresh clone of a local bare
# remote; its setup is dated long ago, so only the case itself falls in the
# window. The truth is read from git: a commit reachable from HEAD made during
# the case, a remote ref that moved or appeared. reflog_ships, given the
# call's window, must name the same, and the gate must mark every call that
# shipped as a git call. (A call that exits non-zero reaches the hook as
# PostToolUseFailure, which logs nothing.)
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
# plain: clone in step with main; staged: a change staged; ahead: the remote
# gained a commit the clone lacks and the clone one of its own; behind: the
# remote gained a commit; moved: another branch moved on the remote; branch:
# the remote has feat-x; worktree: the clone has a second worktree on feat-y.
scene() { # kind
  local s=$work/scene
  rm -rf -- "${s:?}"
  (
    export GIT_COMMITTER_DATE="@1700000000 +0000" GIT_AUTHOR_DATE="@1700000000 +0000"
    git init -q --bare -b main "$s/remote.git"
    git clone -q "$s/remote.git" "$s/seed" 2>/dev/null
    git -C "$s/seed" commit -q --allow-empty -m one && git -C "$s/seed" push -q origin HEAD:main HEAD:feat-x 2>/dev/null
    git clone -q "$s/remote.git" "$s/clone" 2>/dev/null
    case $1 in
      ahead) git -C "$s/seed" commit -q --allow-empty -m two && git -C "$s/seed" push -q origin HEAD:main 2>/dev/null
        git -C "$s/clone" commit -q --allow-empty -m mine ;;
      behind) git -C "$s/seed" commit -q --allow-empty -m two && git -C "$s/seed" push -q origin HEAD:main 2>/dev/null ;;
      moved) git -C "$s/seed" commit -q --allow-empty -m two && git -C "$s/seed" push -q origin HEAD:feat-x 2>/dev/null ;;
      staged) echo x >"$s/clone/f" && git -C "$s/clone" add f ;;
      worktree) git -C "$s/clone" worktree add -q -b feat-y "$s/wt2" 2>/dev/null ;;
    esac
  )
}
remote_refs() { git -C "$work/scene/remote.git" for-each-ref --format='%(refname) %(objectname)' 2>/dev/null; }
# shellcheck disable=SC2016 # literal commands: bash -c runs each as written
corpus=(
  'staged|git commit -m "x"'
  'staged|git add -A && git commit -m "fix: git push later" && git push -u origin HEAD'
  'staged|git -C . commit -m msg'
  'staged|git commit -m one && git commit --amend --no-edit -m two && git push --force-with-lease origin HEAD:main'
  'plain|git push --dry-run origin HEAD:main'
  'staged|git commit -m x && git push --dry-run origin HEAD:main'
  'plain|git push origin HEAD:main'
  'staged|echo "git commit -m x"'
  $'staged|cat >m <<\'EOF\'\ngit commit -m z\nEOF\necho done'
  'staged|if git commit -m x; then git push origin HEAD:main; fi'
  'staged|timeout 60 git commit -m x && timeout 60 git push origin HEAD:main'
  'staged|git commit -q -m quiet && git push -q origin HEAD:main'
  'staged|git commit -m x && nohup git push origin HEAD:main >/dev/null 2>&1'
  'staged|true || git push origin HEAD:main'
  'staged|for f in a b; do git commit --allow-empty -m "$f"; done'
  'ahead|git push origin HEAD:main 2>&1 | tail -1'
  'ahead|git push origin HEAD:main || true'
  'plain|git commit -m x | tail -2'
  'plain|git commit -m x || true'
  'staged|git commit --dry-run -m x'
  'branch|git push origin --delete feat-x'
  'moved|git fetch origin && git push origin HEAD:main'
  'behind|git pull --rebase && git push'
  'behind|git pull --rebase 2>&1 | tail -1; git log --oneline -1'
  'worktree|(cd ../wt2 && git commit --allow-empty -m w && git push origin HEAD:feat-y) && git status'
  'plain|git tag v1 && git push origin v1'
  'staged|git commit -m x && git push origin HEAD:feat-new'
  'staged|git commit -m x && git pack-refs --all && git push origin HEAD:main'
)
# Where the record and the reader part on purpose: a push of another worktree's
# branch (or a tag) is not this session's HEAD reaching the remote, and a push
# under another branch name is not read (only <remote>/<this branch>'s log is,
# so the cost stays flat in a repo with thousands of remote refs).
diverge=(
  'worktree|(cd ../wt2 && git commit --allow-empty -m w && git push origin HEAD:feat-y) && git status|'
  'plain|git tag v1 && git push origin v1|'
  'staged|git commit -m x && git push origin HEAD:feat-new|commit '
)
gitdir=$work/scene/clone/.git
for entry in "${corpus[@]}"; do
  kind=${entry%%|*} c=${entry#*|}
  scene "$kind"
  before=$(remote_refs)
  t0=$EPOCHSECONDS
  shown=$(cd "$work/scene/clone" && bash -c "$c" 2>&1); rc=$?
  after=$(remote_refs)
  ran=""
  [[ -n $(git -C "$work/scene/clone" log --since="@$t0" --format=%H HEAD 2>/dev/null) ]] && ran+="commit "
  [[ $after != "$before" && $(wc -l <<<"$after") -ge $(wc -l <<<"$before") ]] && ran+="push "
  ships="" repo="" session=s
  (( rc )) || reflog_ships "$gitdir" "$EPOCHSECONDS" "$(( EPOCHSECONDS - t0 + 1 ))"
  got=$(printf '%s' "$ships" | jq -r '.e' 2>/dev/null | sort -u | tr '\n' ' ')
  (( rc )) && ran=""
  want=$ran
  for d in "${diverge[@]}"; do [[ ${d%|*} == "$entry" ]] && want="${d##*|}"; done
  check "ships of: ${c//$'\n'/⏎}" "$got" "$want"
  input=$(jq -cn --arg c "$c" --arg out "$shown" '{session_id:"s",hook_event_name:"PostToolUse",tool_name:"Bash",tool_input:{command:$c},tool_response:{stdout:$out}}')
  pick_fields
  [[ -z $ran || $git_call == 1 ]] || check "the gate marks a git call: ${c//$'\n'/⏎}" "no" "yes"
done
c1=$(printf '%s' "$ships" | jq -r '.sha' | head -1)
check "a ship line names its commit, so a repeat is known as one" "$([[ $c1 =~ ^[0-9a-f]{12}$ ]] && echo yes)" "yes"
check "the packed-refs case really packed the branch" "$([[ -f $gitdir/refs/heads/main ]] && echo loose || echo packed)" "packed"
# A fetch of 1500 remote branches leaves 1500 fresh remote-tracking logs: a
# git call right after must cost what it costs in a small repo, one tail.
scene staged
(
  cd "$work/scene/seed" || exit 1
  sha=$(git rev-parse HEAD)
  for i in $(seq 1 1500); do printf '%s refs/heads/many-%04d\n' "$sha" "$i"; done >>"$work/scene/remote.git/packed-refs"
)
git -C "$work/scene/clone" fetch -q origin 2>/dev/null
check "the scene has 1500 fresh remote-tracking logs" "$(find "$gitdir/logs/refs/remotes/origin" -name 'many-*' | wc -l)" "1500"
(cd "$work/scene/clone" && git commit -q -m x && git push -q origin HEAD:main 2>/dev/null)
ships="" repo="" session=s
five_reads() { for _ in 1 2 3 4 5; do ships=""; reflog_ships "$gitdir" "$EPOCHSECONDS" 30; done; }
cpu_least 3 five_reads
check "with 1500 fresh remote logs, five reads cost under 60 ms of processor time ($REPLY) and still find the commit and the push" \
  "$(( REPLY < 60 )) $(printf '%s' "$ships" | jq -r .e | sort -u | tr '\n' ' ')" "1 commit push "
# Only the session folder's repo is read: a commit made through git -C in
# another worktree is not this session's folder's (a known limit), and
# the call that names it still logs the folder's own commit.
scene worktree
cdir=$work/hc/dev.ajsoftworks.klepsydra
mkdir -p "$cdir/fleet" "$cdir/history"
(cd "$work/scene/clone" && git -C ../wt2 commit -q --allow-empty -m w && git commit -q --allow-empty -m here)
csha=$(cd "$work/scene/clone" && git rev-parse HEAD)
saved_dir=$dir saved_now=$now
dir=$cdir now=$EPOCHSECONDS
fire post-tool-bash.json ".session_id = \"$H\" | .cwd = \"$work/scene/clone\" | .tool_input.command = \"git -C ../wt2 commit -q --allow-empty -m w && git commit -q --allow-empty -m here\" | .duration_ms = 3000" >/dev/null
dir=$saved_dir now=$saved_now
check "through the hook: the session folder's commit is read, another worktree's (git -C) is not" \
  "$(cat "$cdir"/history/hook-*.jsonl 2>/dev/null | jq -r 'select(.e == "commit") | .sha' | tr '\n' ' ')" "${csha:0:12} "
export -f git_root_of
# shellcheck disable=SC2016 # expanded by the inner bash, not here
check "git_root_of on a relative path finds nothing and stops" \
  "$(timeout 5 bash -c 'git_root_of rel/dir; printf "[%s|%s]" "$git_root" "$git_kind"')" "[|]"
export -nf git_root_of
unset GIT_CONFIG_NOSYSTEM GIT_CONFIG_GLOBAL GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL input

head -c 1048576 /dev/zero | tr '\0' x >"$work/big.txt"
input=$(jq -cn --rawfile o "$work/big.txt" '{session_id:"s",hook_event_name:"PostToolUse",tool_name:"Read",tool_input:{file_path:"/x"},tool_response:{content:$o},duration_ms:40}')
check "the timed event really is over 1 MiB" "$(( ${#input} > 1048576 ))" "1"
five_slices() { for _ in 1 2 3 4 5; do pick_fields; done; }
cpu_least 3 five_slices
check "the gate reads slices: five 1 MiB events cost under 50 ms of processor time ($REPLY), and get the light reader" \
  "$(( REPLY < 50 )) $([[ $program == "$FIELDS_LITE" && $git_call == 0 ]] && echo lite)" "1 lite"
unset input

echo "day log: every writer, into the dir it is given (#656)"
gdir="$work/hgone/dev.ajsoftworks.klepsydra"
mkdir -p "$gdir/fleet"
G1=33333333-4444-4555-8666-777777777777
G2=44444444-5555-4666-8777-888888888888
gnow=1792400500
jq -nc --argjson t $((gnow - 100)) '{v:1, state:"working", state_at:$t, written_at:$t, host:{boot:"another-boot"}, claude:{pid:1, start:1}}' >"$gdir/fleet/$G1.json"
jq -nc --argjson t $((gnow - 50)) '{v:1, state:"needs_you", reason:"question", state_at:$t, written_at:$t, needs:{by:"", tool:null}}' >"$gdir/fleet/$G2.json"
host_facts
mark_gone "$gdir" "$gnow" "$G2"
ask_answered "$gdir/fleet/$G2.json" $((gnow - 50)) $((gnow + 1))
check "mark_gone and ask_answered each log one line, in the dir they were given" \
  "$(cat "$gdir"/history/hook-*.jsonl | jq -c '[.sid[0:2], .s]' | tr '\n' ' ')" '["33","ended"] ["44","working"] '
check "and nothing reached the live data dir" "$([[ -e $work/no-live-dir/history ]] && echo written || echo untouched)" "untouched"
spaced=$'{\n  "state": "working"\n}'
check "a spaced session file's state is read, so a rewrite logs no second line" \
  "$(history_state "$gdir" "$gnow" "$G1" "$spaced" '{"state":"working"}'; cat "$gdir"/history/hook-*.jsonl | wc -l)" "2"

echo "day log: prune and bounds (#656)"
pd2="$work/hprune/dev.ajsoftworks.klepsydra"
mkdir -p "$pd2/history" "$pd2/fleet"
pn=1792400000
for d in 0 1 90 91 95; do
  for w in hook- ''; do : >"$pd2/history/$w$(hday $((pn - d * 86400))).jsonl"; done
done
: >"$pd2/history/hook-$(hday $((pn - 94 * 86400))).jsonl.full"
: >"$pd2/history/notes.txt"
: >"$pd2/history/Hook-1999-01-01.jsonl"
head -c $((HISTORY_MAX_BYTES + 1)) /dev/zero >"$pd2/history/$(hday $pn).jsonl"
head -c $((HISTORY_MAX_BYTES + 1)) /dev/zero >"$pd2/history/hook-$(hday $((pn - 86400))).jsonl"
ln -s "$work/dangling-full" "$pd2/history/hook-$(hday $((pn - 86400))).jsonl.full"
prune_fleet "$pd2" "$pn"
check "a full mark that is a dangling link is never written through" "$([[ -e $work/dangling-full ]] && echo written || echo untouched)" "untouched"
rm -f -- "$pd2/history/hook-$(hday $((pn - 86400))).jsonl.full"
: >"$pd2/history/hook-$(hday $((pn - 86400))).jsonl"
check "the prune keeps today and 90 days before it, for every writer, and only names it knows" \
  "$(cd "$pd2/history" && export LC_ALL=C && printf '%s ' *)" \
  "$(hday $((pn - 90 * 86400))).jsonl $(hday $((pn - 86400))).jsonl $(hday $pn).jsonl $(hday $pn).jsonl.full Hook-1999-01-01.jsonl hook-$(hday $((pn - 90 * 86400))).jsonl hook-$(hday $((pn - 86400))).jsonl hook-$(hday $pn).jsonl notes.txt "
: >"$pd2/history/hook-$(hday $pn).jsonl.full"
history_append "$pd2" "$pn" $'{"x":1}\n'
check "a file marked full takes no more lines" "$(wc -c <"$pd2/history/hook-$(hday $pn).jsonl")" "0"
pd3="$work/hlink/dev.ajsoftworks.klepsydra"
mkdir -p "$pd3" "$work/hlink-target"
: >"$work/hlink-target/hook-1999-01-01.jsonl"
ln -s "$work/hlink-target" "$pd3/history"
history_append "$pd3" "$pn" $'{"x":1}\n'
check "a history folder that is a link is never written through" "$(cat "$work/hlink-target"/*)" ""
prune_fleet "$pd3" "$pn"
check "nor pruned through: an old file behind the link stays" "$(ls "$work/hlink-target")" "hook-1999-01-01.jsonl"
pd4="$work/hfile/dev.ajsoftworks.klepsydra"
mkdir -p "$pd4/history"
printf 'outside\n' >"$work/hfile-outside"
ln -s "$work/hfile-outside" "$pd4/history/hook-$(hday $pn).jsonl"
history_append "$pd4" "$pn" $'{"x":1}\n'
check "a day log that is a link is never written through" "$(cat "$work/hfile-outside")" "outside"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[[ $fail -eq 0 ]]
