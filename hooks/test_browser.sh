#!/usr/bin/env bash
# shellcheck disable=SC2016 # the mutation sed scripts match the code's literal $ signs
# Tests for the Playwright MCP browser closer against a fake /proc and a
# fake kill: no real process is ever signalled. Run: bash hooks/test_browser.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
script="$here/klepsydra-browser.sh"
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf "$work"' EXIT

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
  fi
}

P=$work/proc H=$work/home NOW=1800000000
cache=$H/.cache/ms-playwright-mcp
# proc PID PPID COMM ARG...: a fake process (start time PID*10, so a reused pid
# differs), listed in its parent's task children file unless NOKIDS=1. A browser
# gets the argument Playwright drives it by, unless BYHAND=1.
proc() {
  local pid=$1 ppid=$2 comm=$3
  shift 3
  [[ $comm =~ ^(chrome|msedge)$ && ${BYHAND:-0} == 0 ]] && set -- "$@" --remote-debugging-pipe
  mkdir -p "$P/$pid/task/$pid"
  [[ ${NOKIDS:-0} == 1 ]] || { mkdir -p "$P/$ppid/task/$ppid"; printf '%s ' "$pid" >>"$P/$ppid/task/$ppid/children"; }
  printf '%s (%s) S %s %s %s\n' "$pid" "$comm" "$ppid" "$(seq -s ' ' 2 18)" "$((pid * 10))" >"$P/$pid/stat"
  printf '%s\n' "$comm" >"$P/$pid/comm"
  printf '%s\0' "$@" >"$P/$pid/cmdline"
}
profile() { mkdir -p "$1/Default"; touch -d "@$2" "$1" "$1/Default" "$1/Default/History"; }
tree() {
  rm -rf -- "${P:?}"
  proc 1 0 systemd /sbin/init
  proc 50 1 tmux tmux
  # This session: claude, npm exec, sh, the node server, its Chrome and a renderer.
  proc 100 50 claude claude
  proc 200 100 npm-exec npm exec @playwright/mcp@latest
  proc 201 200 sh sh -c playwright-mcp
  proc 202 201 node node "$H/.npm/_npx/98/node_modules/.bin/playwright-mcp"
  proc 300 202 chrome /opt/google/chrome/chrome --no-first-run "--user-data-dir=$cache/mcp-chrome-c35bcf5" about:blank
  proc 301 300 chrome /opt/google/chrome/chrome --type=renderer "--user-data-dir=$cache/mcp-chrome-c35bcf5"
  # AJ's own browsers, reparented to init as an orphan would be.
  proc 400 1 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.config/google-chrome"
  proc 401 1 msedge /opt/microsoft/msedge/msedge "--user-data-dir=$H/.config/microsoft-edge"
  proc 402 1 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.config/google-chrome/../../.cache/ms-playwright-mcp/mcp-chrome-up"
  proc 403 1 chrome /opt/google/chrome/chrome "--app=--user-data-dir=$cache/mcp-chrome-zz"
  proc 404 1 chrome /opt/google/chrome/chrome "--user-data-dir=$H/notes/mcp-chrome-notes"
  proc 405 1 chrome /opt/google/chrome/chrome
  # One AJ opened by hand on an MCP profile, to sign in, its launcher gone.
  BYHAND=1 proc 407 1 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile" --no-first-run
  BYHAND=1 proc 408 1 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5" --remote-debugging-port=9222
  # An orphan in the older profile folder, and one whose launcher is not init.
  proc 500 1 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-chrome-old1"
  proc 600 50 bash bash
  proc 501 600 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-byhand"
  # Another session's browser, under a node .../@playwright/mcp/cli.js server.
  proc 700 50 claude claude
  proc 702 700 node node "$H/n/node_modules/@playwright/mcp/cli.js"
  proc 710 702 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-other"
}
profile "$cache/mcp-chrome-c35bcf5" $((NOW - 2700))
profile "$cache/mcp-chrome-other" $((NOW - 60))
cat >"$work/kill" <<EOF
#!/usr/bin/env bash
# The fake kill: logs "SIG PID"; a pid listed in stubborn survives TERM.
echo "\${1#-} \$2" >>"$work/kills"
[[ \$1 == -TERM ]] && grep -qx "\$2" "$work/stubborn" 2>/dev/null && exit 0
rm -rf -- "$P/\$2"
EOF
chmod +x "$work/kill"
export KLEPSYDRA_PROC=$P KLEPSYDRA_KILL=$work/kill KLEPSYDRA_NOW=$NOW KLEPSYDRA_BROWSER_WAIT_S=0
kills() { paste -sd, "$work/kills" 2>/dev/null; }
run() { : >"$work/kills"; "$@"; }

echo "--list"
tree
out=$(bash "$script" --list | sort -n)
check "lists the MCP browsers' main processes only" "$(cut -f1 <<<"$out" | paste -sd,)" "300,500,501,710"
check "this session's: its node server, its claude, idle since the profile's last write" "$(grep '^300' <<<"$out")" \
  "$(printf '300\t202\t100\t2700\t%s\t-' "$cache/mcp-chrome-c35bcf5")"
check "an @playwright/mcp/cli.js server is a server" "$(grep '^710' <<<"$out" | cut -f2,3,4)" "$(printf '702\t700\t60')"
check "an orphan has no server nor claude; a profile gone reads idle -" "$(grep '^500' <<<"$out" | cut -f2-4)" "$(printf -- '-\t-\t-')"
check "AJ's Chrome, Edge, a .. path, a look-alike argument or folder: never listed" "$(grep -cE '^40[0-8]' <<<"$out")" "0"
proc 302 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-zombie"
sed -i 's/ S 202 / Z 202 /' "$P/302/stat"
check "a zombie is not listed" "$(bash "$script" --list | grep -c '^302')" "0"
check "no browser: nothing printed" "$(KLEPSYDRA_PROC=$work/none bash "$script" --list)" ""

echo "SessionEnd hook"
tree
run env KLEPSYDRA_PPID=201 bash "$script" </dev/null; rc=$?
check "closes this session's browser and no other" "$(kills)" "TERM 300"
check "exit 0" "$rc" "0"
tree
run env KLEPSYDRA_PPID=702 bash "$script" <<<'{"hook_event_name":"SessionEnd","reason":"exit"}'
check "the other session closes only its own" "$(kills)" "TERM 710"
tree
echo 300 >"$work/stubborn"
run env KLEPSYDRA_PPID=100 bash "$script" </dev/null
check "a browser still up after the wait gets KILL" "$(kills)" "TERM 300,KILL 300"
rm -f "$work/stubborn"
tree
run env KLEPSYDRA_PPID=600 bash "$script" </dev/null
check "a hook outside any claude does nothing" "$(kills)" ""
tree
rm -rf -- "${P:?}/202"
run env KLEPSYDRA_PPID=100 bash "$script" </dev/null
check "a browser whose server is gone is left to the reaper" "$(kills)" ""

echo "--reap"
tree
state=$work/reaped
run env KLEPSYDRA_BROWSER_GRACE_S=10 bash "$script" --reap "$state" >"$work/out"
check "an orphan gets TERM; AJ's, live sessions' and a non-init launcher's are left" "$(kills)" "TERM 500"
check "the action is printed" "$(cat "$work/out")" "$(printf 'term\t500\t%s\t0' "$H/.cache/ms-playwright/mcp-chrome-old1")"
tree
echo 500 >"$work/stubborn"
run env KLEPSYDRA_BROWSER_GRACE_S=10 bash "$script" --reap "$state" >/dev/null
check "within the grace: TERM is not repeated, no KILL" "$(kills)" ""
run env KLEPSYDRA_NOW=$((NOW + 10)) KLEPSYDRA_BROWSER_GRACE_S=10 bash "$script" --reap "$state" >"$work/out"
check "past the grace: KILL" "$(kills)" "KILL 500"
check "the KILL is printed with the time since TERM" "$(cut -f1,2,4 "$work/out")" "$(printf 'kill\t500\t10')"
run env KLEPSYDRA_NOW=$((NOW + 70)) bash "$script" --reap "$state" >"$work/out"
check "once gone: closed, and the state is cleared" "$(cut -f1,2,4 "$work/out"; [[ -e $state ]] && echo kept)" "$(printf 'closed\t500\t70')"
rm -f "$work/stubborn"
tree
printf '500 %s %s\n' 4242 $((NOW - 100)) >"$state"
run bash "$script" --reap "$state" >"$work/out"
check "a reused pid (another start time) is TERMed afresh, never KILLed" "$(kills)" "TERM 500"
tree
proc 1500 1 init /init
proc 503 1500 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-wsl"
rm -f "$state"
run bash "$script" --reap "$state" >/dev/null
check "an orphan reparented to WSL's init is reaped too" "$(kills)" "TERM 500,TERM 503"
check "usage on a bad mode exits 1, which never blocks a hook" "$(bash "$script" --bogus 2>&1; echo "rc=$?")" "usage: klepsydra-browser.sh [--list | --reap STATE | --sync | --pre-tool | --stop | --waiting SESSION]
rc=1"

echo "holders (#533)"
K=$work/dev.ajsoftworks.klepsydra BOOT=aaaaaaaa-1111-4111-8111-111111111111
printf '%s\n' "$BOOT" >"$work/boot_id"
export KLEPSYDRA_DIR=$K KLEPSYDRA_STATE=$work/state KLEPSYDRA_BOOT_ID=$work/boot_id WSL_DISTRO_NAME=Test
S1=11111111-1111-4111-8111-111111111111 S2=22222222-2222-4222-8222-222222222222 S3=33333333-3333-4333-8333-333333333333
# sess SID CLAUDE_PID START [MARK [ENDED [DISTRO]]]: a session file as the fleet hook writes it (one line).
sess() {
  mkdir -p "$K/fleet"
  jq -nc --arg s "$1" --argjson p "$2" --argjson st "$3" --arg m "${4:-}" --argjson e "${5:-null}" --arg b "$BOOT" --arg d "${6:-Test}" \
    '{v: 1, session_id: $s, claude: {pid: $p, start: $st}, host: {boot: $b, distro: $d}, ended: $e} + (if $m == "" then {} else {browser: $m} end)' >"$K/fleet/$1.json"
}
mark() { jq -r '.browser // "-"' "$K/fleet/$1.json"; }
sessions() { rm -rf -- "${K:?}/fleet"; sess $S1 100 1000; sess $S2 700 7000; sess $S3 100 999 open; }
tree; sessions
bash "$script" --sync
check "a sync marks each live session whose claude holds a browser open" "$(mark $S1),$(mark $S2)" "open,open"
check "a written session's file is its owner's alone" "$(stat -c %a "$K/fleet/$S1.json")" "600"
check "an earlier claude on a reused pid (another start time) died: its mark goes" "$(mark $S3)" "-"
before=$(stat -c '%i %Y' "$K/fleet/$S1.json"); touch -d @1 "$K/fleet/$S1.json"; before=$(stat -c '%i %Y' "$K/fleet/$S1.json")
bash "$script" --sync
check "an unchanged sync writes nothing" "$(stat -c '%i %Y' "$K/fleet/$S1.json")" "$before"
rm -rf -- "${P:?}/300"
bash "$script" --sync
check "a window gone under a live session: closed; the other stays open" "$(mark $S1),$(mark $S2)" "closed,open"
rm -rf -- "${P:?}/700"
bash "$script" --sync
check "a claude that died (no SessionEnd): its mark goes" "$(mark $S2)" "-"
tree; sessions; sess $S2 700 7000 open '{"at":1}'
rm -rf -- "${P:?}/710"
bash "$script" --sync
check "an ended session's file is never written" "$(mark $S2)" "open"
tree; sessions
S4=44444444-4444-4444-8444-444444444444
tree; sessions; sess $S4 700 7000 open null Other-Distro; rm -rf -- "${P:?}/700"
bash "$script" --sync
check "another distro's session (its pids not in this /proc) is never written" "$(mark $S4)" "open"
rm -f -- "$K/fleet/$S4.json"
tree; sessions
check "no data dir of the overlay's own: a sync writes nothing" "$(KLEPSYDRA_DIR=$work/elsewhere bash "$script" --sync; mark $S1)" "-"
# A sessions folder that is a symlink is not the overlay's own (the fleet hook refuses it too).
tree; sessions; mv -- "$K/fleet" "$work/fleet-real"; ln -s "$work/fleet-real" "$K/fleet"
bash "$script" --sync
check "a symlinked sessions folder: a sync writes nothing through it" "$(jq -r '.browser // "-"' "$work/fleet-real/$S1.json")" "-"
jq -c '.browser = "open"' "$work/fleet-real/$S1.json" >"$work/s1.tmp" && mv -f -- "$work/s1.tmp" "$work/fleet-real/$S1.json"
printf '{"session_id":"%s","hook_event_name":"PreToolUse","tool_name":"mcp__plugin_playwright_playwright__browser_close","tool_input":{}}' "$S1" | bash "$script" --pre-tool
check "  nor does browser_close's pre-tool" "$(jq -r '.browser // "-"' "$work/fleet-real/$S1.json")" "open"
rm -f -- "$K/fleet"; rm -rf -- "${work:?}/fleet-real"
tree; sessions
lockfile=$(echo "$work"/state/run-*/klepsydra-fleet-"$UID".lock)
exec {held}>>"$lockfile"; flock "$held"
KLEPSYDRA_LOCK_WAIT_S=0.2 bash "$script" --sync
check "the fleet hook's lock held: the sync writes nothing" "$(mark $S1)" "-"
exec {held}>&-
bash "$script" --sync
check "the lock free: it writes" "$(mark $S1)" "open"

check "an inherited LOCK is not the fleet hook's lock" "$(tree; sessions; LOCK='' bash "$script" --sync; mark $S1)" "open"

# Returns once a descendant of PID is a flock (the sync has read the files and
# waits on the lock), or after 10 s.
blocked() { # pid
  local i d ps_out
  for ((i = 0; i < 100; i++)); do
    ps_out=$(ps -o pid=,ppid=,comm= -u "$UID")
    d=$1
    for _ in 1 2 3; do
      d=$(awk -v p=" $(tr '\n' ' ' <<<"$d")" 'index(p, " " $2 " ") { print $1 }' <<<"$ps_out")
      [[ -n $d ]] || break
      awk -v p=" $(tr '\n' ' ' <<<"$d")" 'index(p, " " $1 " ") && $3 == "flock" { f = 1 } END { exit !f }' <<<"$ps_out" && return 0
    done
    sleep 0.1
  done
}
# A sync that read a mark, then waits for the lock while the file changes
# under it: RACE-SETUP runs while it waits; it never writes a stale change.
raced() { # SETUP [MARK (open)] [WINDOW: gone (default) or up]
  tree; sessions; sess $S1 100 1000 "${2-open}"
  [[ ${3:-gone} == up ]] || rm -rf -- "${P:?}/300"
  exec {held}>>"$lockfile"; flock "$held"
  ( exec {held}>&-; KLEPSYDRA_LOCK_WAIT_S=10 bash "$script" --sync ) & local bg=$!
  blocked "$bg"; "$1"; exec {held}>&-; wait "$bg"
  printf '%s %s' "$(mark $S1)" "$(jq -c '.ended != null' "$K/fleet/$S1.json")"
}
closed_by_hook() { jq -c 'del(.browser)' "$K/fleet/$S1.json" >"$K/t" && mv "$K/t" "$K/fleet/$S1.json"; }
ended_meanwhile() { jq -c '.ended = {at: 1}' "$K/fleet/$S1.json" >"$K/t" && mv "$K/t" "$K/fleet/$S1.json"; }
reopened() { proc 300 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"; }
closed_itself() { rm -rf -- "${P:?}/300"; }
race_drop() { raced closed_by_hook; }
race_end() { raced ended_meanwhile "" up; }
race_back() { raced reopened; }
race_close() { raced closed_itself "" up; }
check "a mark dropped while the sync waits stays dropped (no stale closed)" "$(race_drop)" "- false"
check "a session that ended while the sync waits is never written" "$(race_end)" "- true"
check "a window back while the sync waits is not called closed" "$(race_back)" "open false"
check "the agent's own close while the sync waits: no mark set open" "$(race_close)" "- false"
tree; sessions; jq -c '.written_at = 5 | .turns_at = 5' "$K/fleet/$S1.json" >"$K/t" && mv "$K/t" "$K/fleet/$S1.json"
check "a mark write moves written_at, and turns_at with it, as the fleet hook does" \
  "$(KLEPSYDRA_NOW=$NOW bash "$script" --sync; jq -c '[.browser, .written_at, .turns_at]' "$K/fleet/$S1.json")" "[\"open\",$NOW,$NOW]"

pw=mcp__plugin_playwright_playwright__browser
pre() { # SID TOOL [payload spacing]
  printf '{"session_id":%s"%s","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{}}' "${3:-}" "$1" "$2" | bash "$script" --pre-tool
  echo "rc=$?"
}
note() { jq -r '.hookSpecificOutput | [.hookEventName, (.additionalContext | test("closed.*Tell the user")), has("permissionDecision")] | @tsv' 2>/dev/null; }
tree; sessions; bash "$script" --sync
check "pre-tool: its window open: silent, exit 0" "$(pre $S1 ${pw}_navigate)" "rc=0"
check "pre-tool: another tool: silent" "$(rm -rf -- "${P:?}/300"; pre $S1 Bash)" "rc=0"
check "pre-tool: browser_close: silent, and it drops the mark at once" "$(pre $S1 ${pw}_close),$(mark $S1)" "rc=0,-"
sess $S1 100 1000 open
out=$(pre $S1 ${pw}_click)
check "pre-tool: its window closed: context for Claude, no decision, exit 0" "$(head -1 <<<"$out" | note),$(tail -1 <<<"$out")" "$(printf 'PreToolUse\ttrue\tfalse'),rc=0"
check "pre-tool: it says so once (the mark is dropped)" "$(mark $S1),$(pre $S1 ${pw}_click)" "-,rc=0"
check "pre-tool: the other session's open window: silent" "$(pre $S2 ${pw}_click)" "rc=0"
tree; sessions; sess $S1 100 1000 closed
check "pre-tool: a mark the sync set to closed tells it too" "$(rm -rf -- "${P:?}/300"; pre $S1 ${pw}_click | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 closed
check "pre-tool: closed but open again (relaunched): silent" "$(pre $S1 ${pw}_click)" "rc=0"
tree; sessions; sess $S1 100 1000 open
check "pre-tool: a never-marked session is never told" "$(rm -rf -- "${P:?}/300"; pre $S2 ${pw}_click; sess $S2 700 7000; pre $S2 ${pw}_click)" "rc=0
rc=0"
tree; sessions; sess $S1 100 1000 open
rm -rf -- "${P:?}/202"; proc 300 1 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"
check "pre-tool: after an MCP restart (server gone, window orphaned) it tells, never denies" "$(pre $S1 ${pw}_navigate | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 open
rm -rf -- "${P:?}/300"
proc 800 100 bash bash; proc 801 800 claude claude; proc 802 801 node node "$H/n/node_modules/@playwright/mcp/cli.js"
proc 810 802 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-nested"
check "pre-tool: a nested claude's browser is not its own" "$(pre $S1 ${pw}_navigate | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 open
check "pre-tool: JSON with spaces after the colons is read" "$(rm -rf -- "${P:?}/300"; pre $S1 ${pw}_navigate ' ' | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
NOKIDS=1 tree; sessions; sess $S1 100 1000 open
check "no children files: the scan decides (open: silent)" "$(pre $S1 ${pw}_click)" "rc=0"
check "no children files: the scan decides (closed: told)" "$(rm -rf -- "${P:?}/300"; pre $S1 ${pw}_click | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 open
mkdir -p "$work/elsewhere/fleet"; cp "$K/fleet/$S1.json" "$work/elsewhere/fleet/"
check "pre-tool: a session file outside the overlay's dir is never read" "$(rm -rf -- "${P:?}/300"; KLEPSYDRA_DIR=$work/elsewhere pre $S1 ${pw}_click)" "rc=0"
check "pre-tool: the same file in the overlay's dir is" "$(pre $S1 ${pw}_click | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 open
sed -i 's/ S 202 / Z 202 /' "$P/300/stat"
check "pre-tool: a zombie window is a closed one" "$(pre $S1 ${pw}_click | head -1 | note)" "$(printf 'PreToolUse\ttrue\tfalse')"
tree; sessions; sess $S1 100 1000 used
check "pre-tool: a used mark whose claude holds its MCP browser is confirmed open, silently" "$(pre $S1 ${pw}_click),$(mark $S1)" "rc=0,open"
# An --isolated server's Chrome has a temporary profile, never an mcp-chrome-* one.
tree; sessions; sess $S1 100 1000 used
proc 300 202 chrome /opt/google/chrome/chrome "--user-data-dir=/tmp/playwright_chromiumdev_profile-x1"
check "pre-tool: a used mark it cannot confirm (--isolated) is never told closed" "$(pre $S1 ${pw}_click),$(mark $S1)" "rc=0,used"
bash "$script" --sync
check "the sync drops a used mark it cannot confirm" "$(mark $S1)" "-"
tree; sessions; sess $S1 100 999 open; rm -rf -- "${P:?}/300"
check "pre-tool: a file for an earlier claude on that pid (another start) is not told" "$(pre $S1 ${pw}_click)" "rc=0"
check "pre-tool: a bad session id reads nothing" "$(pre ../$S1 ${pw}_click)" "rc=0"
check "pre-tool: no stdin at all: exit 0" "$(bash "$script" --pre-tool </dev/null; echo "rc=$?")" "rc=0"
# The registered command, with a script that has no --pre-tool (an older one exited 2,
# which blocks a PreToolUse call): `|| true` keeps every browser call going.
reg=$(sed -n '/^<!-- browser-settings:start -->$/,/^<!-- browser-settings:end -->$/p' "$here/../README.md" | grep -v -e '^<!--' -e '^```' |
  jq -r '.hooks.PreToolUse[0].hooks[0].command')
mkdir -p "$work/oldhome/.claude"; printf '#!/usr/bin/env bash\necho "usage" >&2; exit 2\n' >"$work/oldhome/.claude/klepsydra-browser.sh"
chmod +x "$work/oldhome/.claude/klepsydra-browser.sh"
check "the registered command exits 0 even when the installed script exits 2" "$(HOME=$work/oldhome bash -c "$reg" </dev/null 2>/dev/null; echo "rc=$?")" "rc=0"

# Each new guard, removed in a copy, must change an outcome above.
echo "holder mutations"
hmutant() { # NAME SED CHECK-FUNCTION WANT-FROM-THE-MUTANT
  local m=$work/hmutant.sh
  sed "$2" "$script" >"$m"
  cmp -s "$script" "$m" && { check "$1: the mutation applies" "unchanged" "changed"; return; }
  check "$1: caught" "$(script=$m "$3")" "$4"
}
locked_sync() {
  tree; sessions
  exec {held}>>"$lockfile"; flock "$held"
  KLEPSYDRA_LOCK_WAIT_S=0.2 bash "$script" --sync
  exec {held}>&-
  mark $S1
}
check "locked_sync on the real script writes nothing" "$(locked_sync)" "-"
hmutant "a sync that skips the fleet lock writes under it" 's/if flock -w "\${KLEPSYDRA_LOCK_WAIT_S:-5}" "\$lock" \&\&/if true \&\&/' locked_sync "open"
nested() {
  tree; sessions; sess $S1 100 1000 open; rm -rf -- "${P:?}/300"
  proc 800 100 bash bash; proc 801 800 claude claude; proc 802 801 node node "$H/n/node_modules/@playwright/mcp/cli.js"
  proc 810 802 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-nested"
  pre $S1 ${pw}_navigate | head -1 | note
}
check "nested on the real script tells" "$(nested)" "$(printf 'PreToolUse\ttrue\tfalse')"
hmutant "a walk into a nested claude takes its browser as the caller's (silent)" 's/is_claude "\$p" \&\& continue/:/' nested ""
scan_open() { NOKIDS=1 tree; sessions; sess $S1 100 1000 open; pre $S1 ${pw}_click; }
hmutant "no fallback scan: no children files reads as closed" 's/^    \[\[ \$claude == "\$root" \&\& \$server != - \]\] || continue$/    continue/' scan_open \
  "$(printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"%s"}}\nrc=0' "$(sed -n "s/^CLOSED_NOTE='\(.*\)'$/\1/p" "$script")")"
hmutant "closed decided without the mark read under the lock overwrites a drop made meanwhile" 's/    elif \[\[ \$cur == open \]\]; then to=closed/    elif true; then to=closed/' race_drop "closed false"
hmutant "a write without the ended check writes an ended session" 's/\[\[ \$cur == "live "\* \]\]; then/true; then/' race_end "open true"
hmutant "no walk under the lock calls a reopened window closed" 's/    elif holds_browser "\$pid" walk; then to=open/    elif false; then to=open/' race_back "closed false"
hmutant "open decided before the lock marks a window the agent just closed open" 's/    elif holds_browser "\$pid" walk; then to=open/    elif true; then to=open/' race_close "open false"
reused() { tree; sessions; sess $S1 100 999 open; rm -rf -- "${P:?}/300"; pre $S1 ${pw}_click | head -1 | note; }
hmutant "no liveness checks (pre-tool's and under the lock) tell a dead claude's file" 's/  proc_is "\$pid" "\$start" || return 0/  :/; s/ || ! proc_is "\$pid" "\$start"; then to=""/; then to=""/' reused "$(printf 'PreToolUse\ttrue\tfalse')"
other_distro() { tree; sessions; sess $S4 700 7000 open null Other-Distro; rm -rf -- "${P:?}/700"; bash "$script" --sync; mark $S4; }
hmutant "no host check drops another distro's mark" 's/^    on_this_host "\$boot" "\$distro" || continue$/    :/' other_distro "-"
crashed() { tree; sessions; sess $S2 700 7000 open; rm -rf -- "${P:?}/700"; bash "$script" --sync; mark $S2; }
hmutant "no liveness checks (the sync's and under the lock) keep a dead claude's mark" 's/if ! proc_is "\$cpid" "\$cstart"; then/if false; then/; s/ || ! proc_is "\$pid" "\$start"; then to=""/; then to=""/' crashed "closed"

echo "the end of a turn (#1273)"
# stop SID [MORE-FIELDS]: a Stop event through the hook; its words, then its exit code.
stop() {
  jq -nc --arg s "$1" --argjson more "${2:-{\}}" \
    '{session_id: $s, hook_event_name: "Stop", stop_hook_active: false, last_assistant_message: "Done. \"stop_hook_active\": true", background_tasks: []} + $more' |
    KLEPSYDRA_PPID=${KLEPSYDRA_PPID:-201} bash "$script" --stop
  echo "rc=$?"
}
sent_back() { jq -r --arg s "${1:-$S1}" '.hookSpecificOutput | [.hookEventName, (.additionalContext | contains("browser_close") and contains("--waiting " + $s))] | @tsv' 2>/dev/null; }
back=$(printf 'Stop\ttrue')
waiting() { KLEPSYDRA_PPID=${2:-100} bash "$script" --waiting "$1" 2>&1; echo "rc=$?"; }
marks() { find "$KLEPSYDRA_STATE" -path '*browser-waits/*' -type f ! -name '*.asked' 2>/dev/null | wc -l; }
asked_at() { jq -c --argjson at "$1" '.prompt = {text: "hi \"at\":9", at: $at} | .turn_at = $at' "$K/fleet/$S1.json" >"$K/t" && mv "$K/t" "$K/fleet/$S1.json"; }
fresh() { tree; sessions; sess $S1 100 1000 "${1:-open}"; asked_at $((NOW - 60)); rm -rf -- "${KLEPSYDRA_STATE:?}"; }
fresh
out=$(stop $S1)
check "stop: its own window open: sent back, with both ways out, exit 0" "$(head -1 <<<"$out" | sent_back),$(tail -1 <<<"$out")" "$back,rc=0"
check "stop: a window used and not yet confirmed counts" "$(fresh used; stop $S1 | head -1 | sent_back)" "$back"
fresh
check "stop: a hook has sent it back in this turn already: it ends" "$(stop $S1 '{"stop_hook_active": true}')" "rc=0"
check "stop: a session that used no browser: silent, though a window is open" "$(sess $S1 100 1000; stop $S1)" "rc=0"
check "stop: another session's window is not its own" "$(fresh; rm -rf -- "${P:?}/300"; stop $S1)" "rc=0"
other_profile() {
  fresh; rm -rf -- "${P:?}/300"
  proc 211 202 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile"
  stop $S1 | head -1 | sent_back
}
check "stop: a window of a second server, whose profile has another name" "$(other_profile)" "$back"
check "stop: a window that closed" "$(fresh; sed -i 's/ S 202 / Z 202 /' "$P/300/stat"; stop $S1)" "rc=0"
nested_window() {
  fresh; rm -rf -- "${P:?}/300"
  proc 800 100 bash bash; proc 801 800 claude claude; proc 802 801 node node "$H/n/node_modules/@playwright/mcp/cli.js"
  proc 810 802 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-nested"
  stop $S1 | head -1 | sent_back
}
check "stop: a nested claude's window is not its own" "$(nested_window)" ""
own_chrome() { # AJ's own Chrome, though started from this session's shell
  fresh; rm -rf -- "${P:?}/300"
  proc 820 100 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.config/google-chrome"
  stop $S1 | head -1 | sent_back
}
check "stop: the user's own Chrome is never meant" "$(own_chrome)" ""
byhand() { # opened from this session's shell on an MCP profile, to sign in (am-auth); or driven by a script of the agent's own
  tree; sessions; sess $S1 100 1000 "${2:-open}"; asked_at $((NOW - 60)); rm -rf -- "${KLEPSYDRA_STATE:?}" "${P:?}/300"
  proc 820 100 bash bash -c "cat $H/n/node_modules/@playwright/mcp/README.md; am-auth signin rit"
  BYHAND=$1 proc 821 820 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile"
}
byhand_stop() { byhand 1; stop $S1 | head -1 | sent_back; }
script_stop() { byhand 0; stop $S1 | head -1 | sent_back; }
check "stop: nor one opened by hand on an MCP profile, nor one a script drives there" "$(byhand_stop)$(script_stop)" ""
check "the sync marks neither as the session's" "$(byhand 1 used; bash "$script" --sync; mark $S1),$(byhand 0 used; bash "$script" --sync; mark $S1)" "-,-"
check "SessionEnd closes neither" "$(byhand 1; run env KLEPSYDRA_PPID=100 bash "$script" </dev/null; kills)$(byhand 0; run env KLEPSYDRA_PPID=100 bash "$script" </dev/null; kills)" ""
other_process() { fresh; KLEPSYDRA_PPID=700 stop $S1; } # its id open in a second claude, which the card does not name
check "stop: a hook under another claude than the card's is not asked" "$(other_process)" "rc=0"
headless() { local f; for f in -p -cp -pc --print; do fresh; printf '%s\0' claude "$f" x >"$P/100/cmdline"; stop $S1; done | sort -u; }
check "stop: a headless run is not: its last message is its result, and its end closes the window" "$(headless)" "rc=0"
served_by() { # ARGV...: the session's window under a server started so, driven as bidi channels are
  fresh; rm -rf -- "${P:?}/300" "${P:?}/202" "${P:?}/201" "${P:?}/200"
  proc 202 100 node "$@"
  BYHAND=1 proc 300 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5" --remote-debugging-port=0
  KLEPSYDRA_PPID=100 stop $S1 | head -1 | sent_back
}
check "stop: a server in a folder with a space" "$(served_by node "$H/My Projects/app/node_modules/.bin/playwright-mcp")" "$back"
check "stop: playwright's own mcp command" "$(served_by node "$H/n/node_modules/.bin/playwright" mcp),$(served_by node "$H/n/node_modules/playwright/cli.js" mcp)" "$back,$back"
check "stop: a server behind node's own options" "$(served_by node --max-old-space-size=512 -r /x/hook.js "$H/n/node_modules/@playwright/mcp/cli.js" --headed)" "$back"
readme=$H/n/node_modules/@playwright/mcp/README.md
no_server() {
  local text="cat $readme; node drive.js /x/playwright-mcp"
  served_by /bin/bash -c "$text"; served_by /bin/bash -c -l "$text"; served_by /bin/bash -lc -- "$text"; served_by node -e "$text"
  served_by bash x.sh "$readme"; served_by node drive.js "$H/n/node_modules/@playwright/mcp/cli.js"; served_by helper -v "$text"
}
check "stop: a process that only names the server is none" "$(no_server)" ""
nested() { # a nested claude whose brief names the server, its window driven by a script
  fresh; rm -rf -- "${P:?}/300" "${P:?}/202" "${P:?}/201" "${P:?}/200"
  proc 202 100 claude claude "$@"
  proc 300 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"
  run env KLEPSYDRA_PPID=100 bash "$script" </dev/null; kills
}
check "the end: a nested claude's window is not this session's, whatever its brief names" "$(nested -p "read $readme")$(nested "/techne:catchup microsoft/playwright-mcp")" ""
zombie() { # a child of claude that has ended and is not reaped: its command line reads empty
  fresh used; proc 199 100 sh sh; : >"$P/199/cmdline"; sed -i 's/ S 100 / Z 100 /' "$P/199/stat"
  printf '199 200 ' >"$P/100/task/100/children"
  stop $S1 | head -1 | sent_back; bash "$script" --sync; mark $S1
}
zombie_stop() { zombie 2>/dev/null | grep -c Stop; }
check "an ended child of claude's stops neither the hook nor the sync" "$(zombie)" "$back
open"
hmutant "an empty command line ends the script" 's/^  (( \${#argv\[@\]} )) \&\& engine_name/  engine_name/' zombie_stop "0"
command_nested() { nested "/techne:catchup microsoft/playwright-mcp"; }
hmutant "a nested claude's prompt names it a server" 's/^  (( \${#argv\[@\]} )) \&\& engine_name .*$/  :/' command_nested "TERM 300"
check "stop: a reply another script reads by its first line keeps it" "$(fresh; stop $S1 | grep -c 'its first line unchanged')" "1"
check "stop: another command of playwright's is no server" "$(served_by node "$H/n/node_modules/.bin/playwright" test mcp)" ""
fresh
task() { fresh; stop $S1 "{\"background_tasks\": [{\"id\": \"t1\", \"type\": \"$1\", \"status\": \"${2:-running}\", \"description\": \"x\"}]}" | head -1 | sent_back; }
check "stop: a subagent, a workflow or a kind not known here may be driving it: not asked" "$(task subagent)$(task workflow)$(task "MCP task")$(task new-kind)" ""
check "stop: a shell and a monitor cannot be" "$(task shell),$(task monitor)" "$back,$back"
monitors() { fresh; stop $S1 '{"background_tasks": [{"id": "t1", "type": "monitor", "status": "running", "server": "playwright-rit", "tool": "browser_snapshot"}]}'; }
check "stop: a monitor that watches a server may be" "$(monitors)" "rc=0"
fresh
odd() { local x; for x in '{}' '"x"' '["x"]' '[{"type": "shell"}, 7]'; do stop $S1 "{\"background_tasks\": $x}"; done | sort -u; }
check "stop: a list that is none, or holds something else: not asked" "$(odd)" "rc=0"
check "stop: nor can a subagent that has ended" "$(task subagent completed)" "$back"
check "stop: no list of tasks (an older Claude Code)" "$(fresh; jq -nc --arg s $S1 '{session_id: $s, hook_event_name: "Stop"}' | KLEPSYDRA_PPID=100 bash "$script" --stop | sent_back)" "$back"
check "stop: what cannot be read lets the turn end" \
  "$(bash "$script" --stop </dev/null; echo "rc=$?"; printf 'not json' | bash "$script" --stop; echo "rc=$?"; stop ../$S1; stop $S4; KLEPSYDRA_DIR=$work/elsewhere stop $S1; printf 'junk\n' >"$K/fleet/$S1.json"; stop $S1 | tail -1)" \
  "$(printf 'rc=0\n%.0s' 1 2 3 4 5 6)"
fresh
check "stop: a very long last message" "$(jq -nc --arg s $S1 '{session_id: $s, last_assistant_message: ("x" * 3000000)}' | KLEPSYDRA_PPID=100 bash "$script" --stop | sent_back)" "$back"

fresh
check "waiting: the session's own mark" "$(waiting $S1),$(marks)" "Marked: the browser window stays open for the user, until this session's next prompt. Say in your reply what they should do in it.
rc=0,1"
check "waiting: only its owner can read it" "$(find "$KLEPSYDRA_STATE" -name browser-waits -printf '%m')" "700"
check "stop: a marked window waits: not asked" "$(stop $S1)" "rc=0"
check "stop: nor in later turns with no new prompt" "$(KLEPSYDRA_NOW=$((NOW + 5000)) stop $S1)" "rc=0"
asked_at $((NOW + 10))
check "stop: the next prompt ends the mark: asked again, the mark gone" "$(stop $S1 | head -1 | sent_back),$(marks)" "$back,0"
closes() { # the window marked closes, by browser_close, by hand or by its limit, and the agent opens another
  fresh; waiting $S1 >/dev/null
  rm -rf -- "${P:?}/300"; proc 303 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"
  stop $S1 | head -1 | sent_back
}
check "waiting: the mark is the window's: another is asked about" "$(closes)" "$back"
# --list's last column (#1343): whether the window waits for the user, for the doctor.
listed() { bash "$script" --list | sort -n | cut -f1,6 | tr '\t\n' ': '; }
check "list: no mark: not waiting" "$(fresh; listed)" "300:- 500:- 501:- 710:- "
check "list: a marked window waits; another session's does not" "$(fresh; waiting $S1 >/dev/null; listed)" "300:waiting 500:- 501:- 710:- "
check "list: a mark for another window (the marked one closed, a new one opened)" \
  "$(fresh; waiting $S1 >/dev/null; rm -rf -- "${P:?}/300"; proc 303 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"; listed)" "303:- 500:- 501:- 710:- "
check "list: a mark a day old no longer counts" \
  "$(fresh; waiting $S1 >/dev/null; KLEPSYDRA_NOW=$((NOW + 86399)) listed; KLEPSYDRA_NOW=$((NOW + 86400)) listed)" "300:waiting 500:- 501:- 710:- 300:- 500:- 501:- 710:- "
check "list: a mark from after this clock's now does not count" "$(fresh; waiting $S1 >/dev/null; KLEPSYDRA_NOW=$((NOW - 1)) listed)" "300:- 500:- 501:- 710:- "
check "list: a limit with a leading 0 is not octal: the day holds" "$(fresh; waiting $S1 >/dev/null; KLEPSYDRA_BROWSER_WAIT_MAX_S=086400 listed)" "300:waiting 500:- 501:- 710:- "
check "list: the session's next prompt ends it" "$(fresh; waiting $S1 >/dev/null; asked_at $((NOW + 10)); listed)" "300:- 500:- 501:- 710:- "
two() { # a second server's window beside the first
  fresh
  proc 210 100 node node "$H/n/node_modules/.bin/playwright-mcp" --user-data-dir "$H/.cache/ms-playwright/mcp-rit-profile"
  proc 211 210 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile"
}
named() { jq -r '.hookSpecificOutput.additionalContext | capture("\\(profile (?<p>[^)]*)\\)").p' 2>/dev/null; }
check "stop: two windows are both named" "$(two; stop $S1 | head -1 | named)" "mcp-rit-profile, mcp-chrome-c35bcf5"
check "waiting: one of two closes: the other still waits" \
  "$(two; waiting $S1 >/dev/null; pre $S1 ${pw}_close; rm -rf -- "${P:?}/300"; sess $S1 100 1000 open; asked_at $((NOW - 60)); stop $S1)" "rc=0
rc=0"
check "waiting: a window opened beside a waiting one is asked about, alone" "$(fresh; waiting $S1 >/dev/null; proc 210 100 node node "$H/n/node_modules/.bin/playwright-mcp"
  proc 211 210 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile"; stop $S1 | head -1 | named)" "mcp-rit-profile"
in_place() { fresh; waiting $S1 >/dev/null; local f; f=$(find "$KLEPSYDRA_STATE" -name "$S1"); rm -f -- "${f:?}"; mkdir "$f"; waiting $S1 | tail -1; find "$f" "$f".* -mindepth 1 2>/dev/null; }
check "waiting: a folder in the mark's place: it says so, and leaves nothing" "$(in_place)" "rc=1"
fresh
check "waiting: another session's agent cannot set it" "$(waiting $S1 700),$(marks)" "Session $S1 is not the one running this; nothing was marked.
rc=1,0"
check "waiting: no window, no mark" "$(rm -rf -- "${P:?}/300"; waiting $S1),$(marks)" "This session has no Playwright browser open; nothing was marked.
rc=1,0"
check "waiting: a session id, or it says so" "$(waiting ../x)|$(waiting "")" "Not a session id: '../x'
rc=1|Not a session id: ''
rc=1"
check "waiting: a session not on record" "$(waiting $S4)" "No running session $S4 is on record here; nothing was marked.
rc=1"
linked() { # a link for the folder, made by someone else
  fresh; waiting $S1 >/dev/null
  local d; d=$(find "$KLEPSYDRA_STATE" -name browser-waits); mv "$d" "$work/moved"; ln -s "$work/moved" "$d"
  stop $S1 | head -1 | sent_back; waiting $S1 | tail -1
  rm -rf -- "${work:?}/moved"
}
check "a link in place of the folder is not read or written, and nothing is asked that cannot be written down" "$(linked)" "rc=1"
again() { fresh; stop $S1 '{"stop_hook_active": true}' | head -1 | sent_back; }
next_stop() { # what a second Stop says, with TURN the card's by then
  fresh; card_turn 5; stop $S1 >/dev/null; card_turn "$1"; stop $S1 | head -1 | sent_back
}
card_turn() { local f=$K/fleet/$S1.json; jq -c --argjson t "$1" '.turn_at = $t' "$f" >"$f.new" && mv -f -- "$f.new" "$f"; }
check "stop: a second Stop of the same turn is not asked, whatever the hook's input says" "$(next_stop 5)" ""
check "stop: the next turn is" "$(next_stop 6)" "$back"
same_turn() { next_stop 5; }
hmutant "the turn asked in is forgotten" 's/^  \[\[ \$asked == "\$turn" \]\] \&\& return 0$/  :/' same_turn "$back"
hmutant "sent back without end" 's/^  \[\[ \$payload =~ \\"stop_hook_active.*$/  :/' again "$back"
busy_agent() { fresh; task subagent; }
hmutant "a subagent's window is asked for" 's/(.type == "shell" or/(.type == "shell" or .type == "subagent" or/' busy_agent "$back"
hmutant "a monitor of a server is taken for a shell" 's/ and .server == null)/)/' monitors "$(fresh; stop $S1)"
hmutant "a window under no server is taken for the session's" 's/^        if \[\[ -n \$under \]\]; then$/        if true; then/' script_stop "$back"
dash_c() { served_by /bin/bash -c /x/playwright-mcp; }
hmutant "a shell command that names the server is taken for it" 's/^        -\*\[cep\]\*) return 1 ;;$/        -*[cep]*) continue ;;/' dash_c "$back"
spaced() { served_by node "$H/My Projects/app/node_modules/.bin/playwright-mcp"; }
hmutant "a server in a folder with a space is missed" 's/ \&\& \$1 != \/\* \]\] \&\& return 1$/ ]] \&\& return 1/' spaced ""
hmutant "any claude's hook asks for the card's" 's/^  run_by "\$pid" \&\& ! /  ! /' other_process "$(fresh; stop $S1)"
hmutant "a headless run is asked" 's/ ! is_headless "\$pid" \&\&//' headless "$({ fresh; stop $S1; } | sort -u)"
marked() { fresh; waiting $S1 >/dev/null; stop $S1 | head -1 | sent_back; }
check "marked on the real script waits" "$(marked)" ""
hmutant "a mark is not read" 's/^  drop_waiting "\$sid" "\$file"$/  :/' marked "$back"
forgotten() { fresh; waiting $S1 >/dev/null; asked_at $((NOW + 10)); stop $S1 | head -1 | sent_back; }
hmutant "a forgotten mark never ends" 's/ || (( asked > at ))//' forgotten ""
hmutant "a mark is for any window" 's/^    \[\[ " \${held\[\*\]:1} " == .*$/    :/' closes ""
stranger() { fresh; waiting $S1 700 | tail -1; }
hmutant "any session can mark" 's/^  run_by "\$pid" || .*$/  :/' stranger "rc=0"
gone() { fresh; rm -rf -- "${P:?}/300"; stop $S1 | head -1 | sent_back; }
hmutant "a window that is gone is asked for" 's/^    \[\[ -n \$how \]\] \&\& (( seen < 512 )) \&\& return 1$/    [[ $how != all ]] || { windows=(1:1:x); return 0; }/' gone "$back"
marked_list() { fresh; waiting $S1 >/dev/null; listed; }
other_window() { marked_list >/dev/null; rm -rf -- "${P:?}/300"; proc 303 202 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-c35bcf5"; listed; }
old_mark() { marked_list >/dev/null; KLEPSYDRA_NOW=$((NOW + 86400)) listed; }
new_prompt() { marked_list >/dev/null; asked_at $((NOW + 10)); listed; }
hmutant "list: the column is never set" 's/^      marked "\$pid:\$start:\${dir##\*\/}" && wait=waiting$/      :/' marked_list "300:- 500:- 501:- 710:- "
hmutant "list: a mark is for any window" 's/^    \[\[ " \${held\[\*\]:1} " == \*" \$1 "\* \]\] || continue$/    :/' other_window "303:waiting 500:waiting 501:waiting 710:waiting "
hmutant "list: a mark never grows old" 's/^    (( at <= n \&\& n - at < WAIT_MAX_S )) || continue$/    :/' old_mark "300:waiting 500:- 501:- 710:- "
hmutant "list: a newer prompt does not end it" 's/ \&\& (( asked <= at )) \&\& return 0$/ \&\& return 0/' new_prompt "300:waiting 500:- 501:- 710:- "
unset KLEPSYDRA_DIR KLEPSYDRA_STATE

# Mutation checks: each guard that keeps AJ's own browsers out, removed in a
# copy, must change what is listed, so the cases above would catch its loss.
echo "mutations"
tree
mutant() { # NAME SED
  local m=$work/mutant.sh
  sed "$2" "$script" >"$m"
  cmp -s "$script" "$m" && { check "$1: the mutation applies" "unchanged" "changed"; return; }
  check "$1: caught" "$(bash "$m" --list | cut -f1 | sort -n | paste -sd,)" "$3"
}
anywhere='s/grep -lsaF .* "\$PROC_ROOT"/grep -lsaF -- "" "$PROC_ROOT"/'
mutant "no profile-folder guard takes a look-alike folder" 's/\^\/\.\*\/ms-playwright(-mcp)?\/mcp-/mcp-/; '"$anywhere" "300,404,500,501,710"
mutant "no .. guard takes a path that climbs out of AJ's profile" 's/ \&\& \$dir != \*\.\.\*//' "300,402,500,501,710"
mutant "no profile guard and no pre-filter: AJ's Chrome and Edge are matched" '/ms-playwright(-mcp)?\/mcp-/d; '"$anywhere" \
  "300,400,401,402,403,404,405,500,501,710"
mutant "no --type= guard lists the renderer" 's/--type=\*) main=0 ;;/--type=*) ;;/' "300,301,500,501,710"
mutant "a loose --user-data-dir match takes a look-alike argument" \
  's/--user-data-dir=\*) dir=\${arg#--user-data-dir=}/*--user-data-dir=*) dir=${arg#*--user-data-dir=}/' "300,403,500,501,710"
proc 406 1 chrome /opt/google/chrome/chrome "--user-data-dir=$cache/mcp-chrome-x/nested/google-chrome"
mutant "a loose folder guard takes a nested folder" 's/mcp-\[^\/\]+\$/mcp-.+$/' "300,406,500,501,710"
check "with the guard, the nested folder is not listed" "$(bash "$script" --list | grep -c '^406')" "0"
# A second server, for another account, has a profile folder of its own name; its own argument may be one word.
tree
proc 210 100 node node "$H/.npm/_npx/98/node_modules/.bin/playwright-mcp" "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile"
proc 211 210 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-rit-profile" about:blank
check "a server's profile by another name is listed with its session, the server itself is not" \
  "$(bash "$script" --list | cut -f1-3 | grep -E '^21[01]' | tr '\t' ' ')" "211 210 100"
mutant "one opened by hand, or a server started with --user-data-dir=X, is taken for a browser" 's/(( main \&\& driven ))/(( main ))/' "210,211,300,407,408,500,501,710"
mutant "one opened by hand to debug is taken for Playwright's" 's/--remote-debugging-port=0)/--remote-debugging-port=*)/' "211,300,408,500,501,710"
proc 212 210 chrome /opt/google/chrome/chrome "--user-data-dir=$H/.cache/ms-playwright/mcp-two/" "https://www.npmjs.com/package/@playwright/mcp/v/0.0.88"
check "a profile named with a / at its end, open on a page about the server, is listed" "$(bash "$script" --list | grep '^212' | cut -f2,5)" "$(printf '210\t%s' "$H/.cache/ms-playwright/mcp-two")"
check "a profile dated ahead of this clock is idle for 0 s, with nothing on stderr" \
  "$(profile "$cache/mcp-chrome-c35bcf5" $((NOW + 50)); KLEPSYDRA_NOW=$NOW bash "$script" --list 2>&1 | grep '^300' | cut -f4)" "0"

echo "install block"
settings=$(sed -n '/^<!-- browser-settings:start -->$/,/^<!-- browser-settings:end -->$/p' "$here/../README.md" |
  grep -v -e '^<!--' -e '^```')
check "settings: PreToolUse, SessionEnd and Stop" "$(jq -c '.hooks | keys' <<<"$settings" 2>/dev/null)" '["PreToolUse","SessionEnd","Stop"]'
check "settings: the Stop hook is not async (its words would be dropped), never blocks on an older script, and is short" \
  "$(jq -c '.hooks.Stop[0].hooks[0] | [(.command | ltrimstr("~")), has("async"), .timeout <= 10]' <<<"$settings")" '["/.claude/klepsydra-browser.sh --stop || true",false,true]'
check "settings: the Playwright server's idle limit, 2 hours in milliseconds" "$(jq -c '.env' <<<"$settings")" '{"PLAYWRIGHT_MCP_IDLE_TIMEOUT":"7200000"}'
check "settings: pre-tool only on the Playwright browser tools, never blocking, a short timeout" \
  "$(jq -c '.hooks.PreToolUse[0] | [.matcher, .hooks[0].command, .hooks[0].timeout <= 10, has("async")]' <<<"$settings")" \
  '["mcp__.*playwright.*__browser_.*","~/.claude/klepsydra-browser.sh --pre-tool || true",true,false]'
m=$(jq -r '.hooks.PreToolUse[0].matcher' <<<"$settings")
check "the matcher takes the plugin's and a plain server's browser tools, not another browser server's" \
  "$(for n in mcp__plugin_playwright_playwright__browser_click mcp__playwright__browser_navigate mcp__chrome__browser_navigate Bash; do [[ $n =~ $m ]] && echo y || echo n; done | paste -sd,)" "y,y,n,n"
names=(mcp__plugin_playwright_playwright__browser_click mcp__playwright__browser_navigate mcp__chrome__browser_navigate Bash mcp__plugin_playwright_playwright__browser_close mcp__x__browser_playwright_y)
check "the hook's own tool test agrees with the matcher read as Claude Code reads it (a JavaScript RegExp, unanchored)" \
  "$(node -e 'const m = new RegExp(process.argv[1]); console.log(process.argv.slice(2).map((n) => (m.test(n) ? "y" : "n")).join(","))' "$m" "${names[@]}")" \
  "$(for n in "${names[@]}"; do [[ $n =~ ^mcp__.*playwright.*__browser_ ]] && echo y || echo n; done | paste -sd,)"
check "settings: the browser script, not async, a timeout that covers its wait" \
  "$(jq -c '.hooks.SessionEnd[0].hooks[0] | [(.command | ltrimstr("~")), has("async"), (.timeout >= 2)]' <<<"$settings")" '["/.claude/klepsydra-browser.sh",false,true]'
check "make install-hooks installs it" "$(grep -c '"hooks/klepsydra-browser.sh klepsydra-browser.sh"' "$here/../fleet/lib.sh")" "1"
pblock() { sed -n '/^# --- proc stat/,/^# --- end proc stat ---$/p' "$1"; }
check "proc stat block identical in the fleet hook" "$(pblock "$script")" "$(pblock "$here/klepsydra-fleet.sh")"
for b in "klepsydra dir" "lock dir" "session rows" "host facts" "engine process"; do
  blk() { sed -n "/^# --- $b/,/^# --- end $b ---\$/p" "$1"; }
  check "$b block identical in the fleet hook" "$( [[ -n $(blk "$script") ]] && blk "$script")" "$(blk "$here/klepsydra-fleet.sh")"
done

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
