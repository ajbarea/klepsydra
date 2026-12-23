#!/usr/bin/env bash
# Tests for the launcher's sign-in verbs, against fake claude, agy, gh, copilot
# and wt.exe in a home of their own: no real login is asked, started or ended.
# Run: bash hooks/test_signin.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
launch="$here/klepsydra-launch.sh"
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
# Nothing of the caller's logins or folders reaches a case.
for v in $(compgen -e); do
  [[ $v == CLAUDE* || $v == ANTHROPIC* || $v == GH_* || $v == GITHUB_* || $v == COPILOT_* || $v == FLEET_* || $v == KLEPSYDRA_* ]] && unset "$v"
done
export HOME="$work/home" WSL_DISTRO_NAME=Test T="$work/t" TMPDIR="$work/tmp"
mkdir -p "$TMPDIR" "$HOME/.claude" "$HOME/.claude-team" "$HOME/.claude-notes" "$work/bin" "$T"

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}

A=aaaa1111-0000-0000-0000-000000000001 B=bbbb2222-0000-0000-0000-000000000002 C=cccc3333-0000-0000-0000-000000000003
MAIL=ada@quarry.example TOKEN=sk-ant-oat01-NEVERSHOWN GHTOKEN=gho_NEVERSHOWN LOGIN=ada-quarry
export A B C MAIL TOKEN GHTOKEN LOGIN
folder() { # DIR ACCOUNT: a folder signed in to ACCOUNT, as Claude Code leaves it
  local json=$1/.claude.json
  [[ $1 == "$HOME/.claude" ]] && json=$HOME/.claude.json
  printf '{"oauthAccount":{"accountUuid":"%s","emailAddress":"%s"}}' "$2" "$MAIL" >"$json"
  printf '{"token":"%s"}' "$TOKEN" >"$1/.credentials.json"
}

# claude: `auth status` prints $T/status.<folder name>; `auth login` does what
# $T/login says. Every call and its folder go to $T/calls.
cat >"$work/bin/claude" <<'EOF'
#!/usr/bin/env bash
dir=${CLAUDE_CONFIG_DIR:-$HOME/.claude}
echo "claude [${CLAUDE_CONFIG_DIR:-default}] $* env=$(compgen -e | grep -cE '^(CLAUDE_CODE|ANTHROPIC)')" >>"$T/calls"
case "$1 $2" in
  "auth status")
    [[ -e $T/status.slow ]] && sleep 30
    cat "$T/status.${dir##*/}" 2>/dev/null
    exit "$(cat "$T/status.rc" 2>/dev/null || echo 0)" ;;
  "auth logout") [[ -e $T/logout.stuck ]] || echo '{"loggedIn":false,"authMethod":"none"}' >"$T/status.${dir##*/}" ;;
  "auth login")
    echo "Opening browser to sign in as $MAIL with $TOKEN"
    [[ -t 0 ]] && echo tty >>"$T/calls"
    . "$T/login" ;;
esac
EOF
cat >"$work/bin/agy" <<'EOF'
#!/usr/bin/env bash
echo "agy $*" >>"$T/calls"
case $* in
  "login --status") cat "$T/agy.said" 2>/dev/null; exit "$(cat "$T/agy.rc" 2>/dev/null || echo 0)" ;;
  login) . "$T/login" ;;
  logout) echo 1 >"$T/agy.rc"; echo "Error: not signed in; run 'agy login' to sign in" >"$T/agy.said" ;;
esac
EOF
cat >"$work/bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "gh $*" >>"$T/calls"
case "$1 $2" in
  "config get") cat "$T/gh.proto" 2>/dev/null ;;
  "auth status")
    if [[ $* == *--json* ]]; then
      [[ -e $T/gh.old ]] && { echo "unknown flag: --json" >&2; exit 1; }
      cat "$T/gh.json"; exit 0
    fi
    cat "$T/gh.old" >&2; exit "$(cat "$T/gh.rc" 2>/dev/null || echo 0)" ;;
  "auth login") . "$T/login" ;;
  "auth logout") echo '{"hosts":{}}' >"$T/gh.json" ;;
esac
EOF
# copilot: a JSON-RPC server that answers auth.getStatus with $T/copilot.
cat >"$work/bin/copilot" <<'EOF'
#!/usr/bin/env bash
echo "copilot $*" >>"$T/calls"
case $1 in
  login) . "$T/login" ;;
  --headless)
    LC_ALL=C
    [[ -e $T/copilot.silent ]] && { sleep 30; exit; }
    read -r h; read -r _
    IFS= read -r -N "$(tr -dc 0-9 <<<"$h")" ask
    [[ $(jq -r .method <<<"$ask") == auth.getStatus ]] || exit 1
    say() { printf 'Content-Length: %d\r\n\r\n%s' "${#1}" "$1"; }
    say '{"jsonrpc":"2.0","method":"log","params":{"note":"starting"}}'
    say "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":$(<"$T/copilot")}"
    cat >/dev/null ;;
esac
EOF
cat >"$work/bin/wt.exe" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$T/wt"
EOF
chmod +x "$work/bin/"*
export KLEPSYDRA_CLAUDE="$work/bin/claude" KLEPSYDRA_AGY="$work/bin/agy" KLEPSYDRA_GH="$work/bin/gh" KLEPSYDRA_COPILOT="$work/bin/copilot" KLEPSYDRA_WT="$work/bin/wt.exe"
export KLEPSYDRA_SIGNIN_ASK=3

L() { bash "$launch" "$@"; }
key() { printf 'claude-%s' "$(printf '%s' "$1" | sha256sum | cut -c1-12)"; }
home_key=$(key "$HOME/.claude") team_key=$(key "$HOME/.claude-team")
rows() { L signins 2>&1 | tee -a "$T/said"; }
row() { rows | jq -c --arg k "$1" '.rows[] | select(.key == $k)'; } # KEY
state() { row "$1" | jq -r .state; }
status() { printf '%s' "$2" >"$T/status.$1"; } # FOLDER JSON
claude_in() { printf '{"loggedIn":true,"authMethod":"claude.ai","email":"%s","orgName":"Quarry","subscriptionType":"max","loginExpiresAt":%s,"storedClaudeAiLogin":true}' "$MAIL" "$1"; }
iso() { date -u -d "$1" +'"%Y-%m-%dT%H:%M:%S.772Z"'; }
gh_json() { printf '{"hosts":{"github.com":[%s]}}' "$1" >"$T/gh.json"; }

folder "$HOME/.claude" "$A"; folder "$HOME/.claude-team" "$B"
status .claude "$(claude_in "$(iso '+30 days')")"; status .claude-team "$(claude_in "$(iso '+2 days')")"
gh_json "{\"state\":\"success\",\"active\":true,\"login\":\"$LOGIN\",\"tokenSource\":\"keyring\"}"
echo "{\"isAuthenticated\":true,\"authType\":\"user\",\"login\":\"$LOGIN\",\"statusMessage\":\"$GHTOKEN\"}" >"$T/copilot"

echo "== status"
out=$(rows)
check "every account has one row, in order" "$(jq -c '[.rows[] | [.key, .tool, .state]]' <<<"$out")" \
  "[[\"$home_key\",\"claude\",\"in\"],[\"$team_key\",\"claude\",\"in\"],[\"agy\",\"agy\",\"in\"],[\"gh\",\"gh\",\"in\"],[\"copilot\",\"copilot\",\"in\"]]"
check "a Claude row names its folder, account, plan and end" "$(jq -c '.rows[0] | [.folder, .account, .plan, (.ends - now | . / 86400 | round)]' <<<"$out")" "[\"~/.claude\",\"$A\",\"max\",30]"
check "it is one line" "$(wc -l <<<"$out")" 1
check "a folder that never signed in is no account" "$(grep -c notes <<<"$out")" 0
check "each folder is asked by itself, the default one with the variable unset" "$(grep -c "claude \[default\] auth status\|claude \[$HOME/.claude-team\] auth status" "$T/calls")" 2
check "a login in the shell's own variables does not answer for a folder" \
  "$(: >"$T/calls"; CLAUDE_CODE_OAUTH_TOKEN=x ANTHROPIC_API_KEY=y CLAUDE_CONFIG_DIR=/nowhere rows >/dev/null; grep -c "auth status --json env=0" "$T/calls") $(grep -c nowhere "$T/calls")" "2 0"
check "gh is never asked to renew a login, or for its token" "$(grep '^gh auth status' "$T/calls" | grep -vc -- '--no-refresh') $(grep -c -- 'show-token\|auth token' "$T/calls")" "0 0"

status .claude '{"loggedIn":false,"authMethod":"none"}'
check "claude: signed out" "$(state "$home_key")" out
status .claude "$(claude_in "$(iso '-1 hour')")"
check "claude: past its end is expired, not signed in" "$(state "$home_key")" expired
status .claude '{"loggedIn":false,"authMethod":"none","storedClaudeAiLogin":true}'
check "claude: a stored login that no longer works is expired" "$(state "$home_key")" expired
status .claude '{"loggedIn":true,"authMethod":"oauth_token","loginExpiresAt":null}'
check "claude: a token from elsewhere is not its account's login" "$(state "$home_key")" other
status .claude "$(claude_in null)"
check "claude: no known end is no end" "$(row "$home_key" | jq -c '[.state, has("ends")]')" '["in",false]'
for bad in '' 'Not logged in' '[]' '{"loggedIn":"yes"}' 'null'; do
  status .claude "$bad"
  check "claude: an answer that is no status ('$bad') could not be checked" "$(state "$home_key")" unknown
done
status .claude "$(claude_in null)"; touch "$T/status.slow"
check "claude: no answer in time could not be checked, and holds up nothing" "$(rows | jq -c '[.rows[].state]')" '["unknown","unknown","in","in","in"]'
rm -f "$T/status.slow"
check "claude: not installed" "$(KLEPSYDRA_CLAUDE=no-claude state "$home_key")" missing
mark="$HOME/.local/state/fleet-orchestrator/login-expired/$(printf '%s' "$HOME/.claude" | sed 's/%/%25/g; s#/#%2F#g')"
mkdir -p "${mark%/*}"; find "$HOME/.claude/.credentials.json" -printf '%T@\n' >"$mark"
check "claude: a login the fleet saw refused is expired" "$(state "$home_key")" expired
touch -d '+1 minute' "$HOME/.claude/.credentials.json"
check "claude: and signed in again once it is renewed" "$(state "$home_key")" in
rm -f "$mark"

echo "Error: not signed in; run 'agy login' to sign in" >"$T/agy.said"; echo 1 >"$T/agy.rc"
check "agy: signed out" "$(state agy)" out
echo 'Error: could not verify saved credentials: Post "https://oauth2.googleapis.com/token": context deadline exceeded' >"$T/agy.said"
check "agy: no network is not signed out, though it exits the same" "$(state agy)" unknown
echo 3 >"$T/agy.rc"; echo "not signed in" >"$T/agy.said"
check "agy: an exit code it does not document could not be checked" "$(state agy)" unknown
check "agy: not installed" "$(KLEPSYDRA_AGY=no-agy state agy)" missing
rm -f "$T/agy.rc" "$T/agy.said"

gh_case() { gh_json "$2"; check "gh: $1" "$(state gh)" "$3"; }
printf '{"hosts":{}}' >"$T/gh.json"; check "gh: signed out" "$(state gh)" out
gh_case "no answer from GitHub in time" '{"state":"timeout","active":true}' unknown
gh_case "GitHub answers with an error of its own" '{"state":"error","error":"HTTP 503: try later","active":true}' unknown
gh_case "no network" '{"state":"error","error":"dial tcp: lookup api.github.com: no such host","active":true}' unknown
gh_case "a login GitHub refuses" '{"state":"error","error":"HTTP 401: Bad credentials","active":true}' expired
gh_case "a login whose renewal was refused" '{"state":"refresh_expired","active":true}' expired
gh_case "a login gh renews by itself" "{\"state\":\"error\",\"error\":\"HTTP 401: Bad credentials\",\"active\":true,\"refreshable\":true,\"refreshTokenExpiresAt\":$(iso '+9 days')}" in
gh_case "one whose renewal ran out" "{\"state\":\"error\",\"error\":\"HTTP 401: Bad credentials\",\"active\":true,\"refreshable\":true,\"refreshTokenExpiresAt\":$(iso '-9 days')}" expired
gh_case "a token from the shell" '{"state":"success","active":true,"tokenSource":"GH_TOKEN"}' other
gh_case "the active account of two" '{"state":"error","error":"HTTP 401","active":false},{"state":"success","active":true,"tokenSource":"keyring"}' in
echo garbage >"$T/gh.json"; echo "gh: could not connect" >"$T/gh.old"; echo 1 >"$T/gh.rc"
check "gh: an old one that cannot tell could not be checked" "$(state gh)" unknown
echo "You are not logged into any GitHub hosts. To log in, run: gh auth login" >"$T/gh.old"; check "gh: an old one signed out" "$(state gh)" out
echo 0 >"$T/gh.rc"; check "gh: an old one signed in" "$(state gh)" in
rm -f "$T/gh.old" "$T/gh.rc"; gh_json "{\"state\":\"success\",\"active\":true,\"login\":\"$LOGIN\",\"tokenSource\":\"keyring\"}"
check "gh: not installed" "$(KLEPSYDRA_GH=no-gh state gh)" missing

cp_case() { echo "$2" >"$T/copilot"; check "copilot: $1" "$(row copilot | jq -c '[.state, .via]')" "$3"; }
cp_case "signed out" '{"isAuthenticated":false}' '["out",null]'
cp_case "signed in through gh says so" "{\"isAuthenticated\":true,\"authType\":\"gh-cli\",\"login\":\"$LOGIN\"}" '["in","gh"]'
cp_case "a token from the shell" '{"isAuthenticated":true,"authType":"env"}' '["other",null]'
cp_case "an answer that is no status" '{"error":"x"}' '["unknown",null]'
touch "$T/copilot.silent"; check "copilot: no answer in time" "$(state copilot)" unknown; rm -f "$T/copilot.silent"
check "copilot: not installed" "$(KLEPSYDRA_COPILOT=no-copilot state copilot)" missing
echo "{\"isAuthenticated\":true,\"authType\":\"user\",\"login\":\"$LOGIN\",\"statusMessage\":\"$GHTOKEN\"}" >"$T/copilot"
check "no status names a person or holds a token" "$(grep -cE "$MAIL|$TOKEN|$GHTOKEN|$LOGIN|Quarry" "$T/said")" 0

echo "== who"
check "claude: the address, when asked" "$(L signin-name "$home_key")" "$MAIL"
check "gh: the account name" "$(L signin-name gh)" "$LOGIN"
check "copilot: the account name" "$(L signin-name copilot)" "$LOGIN"
check "agy does not say" "$(L signin-name agy 2>&1)" "Antigravity's CLI does not say which Google account it uses."
# shellcheck disable=SC2016 # a key as an attacker would write it
for bad in claude-000000000000 'claude-../../x' '$(id)' '' "agy x"; do
  check "a key klepsydra does not know ('$bad') is refused" "$(L signin "$bad" 2>&1 </dev/null | grep -c 'gone\|not an account'; grep -c "auth login" "$T/calls")" $'1\n0'
done

echo "== signing in"
AUTH='https://claude.com/cai/oauth/authorize?code=true&redirect_uri=http%3A%2F%2Flocalhost%3A54545%2Fcallback'
# Its input stays open, as the app's does, until the sign-in ends.
sign() { sleep 20 | L signin "$1" 2>"$T/err" | tee -a "$T/said"; }
sign_quick() { # KEY: `sign`, without waiting for the held input
  local fifo=$T/hold.$RANDOM pid
  mkfifo "$fifo"; sleep 30 >"$fifo" & pid=$!
  L signin "$1" 2>"$T/err" <"$fifo" | tee -a "$T/said"
  kill "$pid" 2>/dev/null; rm -f -- "${fifo:?}"
}
cat >"$T/login" <<EOF
"\$BROWSER" '$AUTH'
echo "If the browser didn't open, visit: https://claude.com/cai/oauth/authorize?code=true&manual=1"
sleep 0.3
echo "Login successful for \$MAIL"
EOF
status .claude "$(claude_in null)"; : >"$T/calls"
out=$(sign_quick "$home_key")
check "claude: the address it opens, the one it prints, then done" "$out" \
  $'open\t'"$AUTH"$'\nurl\thttps://claude.com/cai/oauth/authorize?code=true&manual=1\ndone\tin'
check "claude: its own login command, with the address filled in and no terminal" "$(grep login "$T/calls") $(grep -c tty "$T/calls")" "claude [default] auth login --claudeai --email $MAIL env=0 0"
check "nothing on stderr" "$(cat "$T/err")" ""
printf 'xdg-open %q\n' "$AUTH" >"$T/login"
check "a tool that calls xdg-open reaches the same place" "$(sign_quick "$home_key" | head -1)" $'open\t'"$AUTH"
printf "xdg-open 'file:///etc/passwd'; xdg-open 'http://x.example/'; xdg-open\n" >"$T/login"
check "only an https address is passed on" "$(sign_quick "$home_key")" $'done\tin'

# shellcheck disable=SC2016 # the fake login expands these when it runs
printf 'folder() { printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "$1" >"$HOME/.claude.json"; }\nfolder "$C"\n' >"$T/login"
check "claude: another account came back" "$(sign_quick "$home_key" | tail -1)" $'done\tother'
folder "$HOME/.claude" "$A"
# shellcheck disable=SC2016
printf 'printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "$A" >"$CLAUDE_CONFIG_DIR/.claude.json"\n' >"$T/login"
rm -f "$HOME/.claude-team/.claude.json"
check "claude: an account another folder already has" "$(sign_quick "$team_key" | tail -1)" $'done\ttwin'
folder "$HOME/.claude-team" "$B"
echo 'exit 1' >"$T/login"; check "a login that failed" "$(sign_quick "$home_key")" $'done\tfailed'
echo 'exit 0' >"$T/login"; status .claude '{"loggedIn":false}'
check "a login that says it worked and did not" "$(sign_quick "$home_key")" $'done\tfailed'
status .claude "$(claude_in null)"
check "a tool that is not installed" "$(KLEPSYDRA_AGY=no-agy sign_quick agy)" $'done\tmissing'

cat >"$T/login" <<'EOF'
printf '\n! First copy your one-time code: \e[1mAB12-CD34\e[0m\n'
echo "Open this URL to continue in your web browser: https://github.com/login/device"
sleep 0.2
echo "Logged in as $LOGIN with $GHTOKEN"
EOF
: >"$T/calls"
check "gh: the code and the page" "$(sign_quick gh)" $'code\tAB12-CD34\nurl\thttps://github.com/login/device\ndone\tin'
check "gh: asks nothing and keeps the protocol set" "$(grep 'auth login' "$T/calls")" "gh auth login --hostname github.com --web --git-protocol https --skip-ssh-key"
echo ssh >"$T/gh.proto"; sign_quick gh >/dev/null
check "gh: ssh stays ssh" "$(grep -c 'git-protocol ssh' "$T/calls")" 1
printf 'printf "To authenticate, visit https://github.com/login/device and enter code WXYZ-7890"; sleep 1.2\n' >"$T/login"
check "copilot: a prompt with no line end is read too" "$(sign_quick copilot)" $'url\thttps://github.com/login/device\ncode\tWXYZ-7890\ndone\tin'
echo 'echo "code WXYZ-7890"' >"$T/login"
check "a code from a tool that has none is not passed on" "$(sign_quick agy)" $'done\tin'
# shellcheck disable=SC2016
check "a login does not keep a token of the shell's" "$(echo 'echo "https://t.example/${GH_TOKEN:-none}"' >"$T/login"; GH_TOKEN=x sign_quick gh | head -1)" $'url\thttps://t.example/none'

echo "== ending one"
cat >"$T/login" <<'EOF'
echo $$ >"$T/pid"
sleep 60 & echo $! >>"$T/pid"
echo "https://claude.com/x"
wait
EOF
alive() { local p n=0; while read -r p; do kill -0 "$p" 2>/dev/null && n=$((n + 1)); done <"$T/pid"; echo "$n"; }
start=$SECONDS
out=$( (sleep 1.5) | L signin "$home_key" 2>&1)
check "cancelled when the app closes its input" "$out" $'url\thttps://claude.com/x\ndone\tcancelled'
check "within a few seconds, with nothing left running" "$((SECONDS - start < 8)) $(alive)" "1 0"
out=$(KLEPSYDRA_SIGNIN_FOR=2 sign_quick "$home_key")
check "given up when the time is over" "$(tail -1 <<<"$out") $(alive)" $'done\ttimeout 0'
mkfifo "$T/hold"; sleep 30 >"$T/hold" & hold=$!
bash "$launch" signin "$home_key" <"$T/hold" >"$T/killed" 2>&1 & run=$!
for _ in {1..50}; do [[ -s $T/killed ]] && break; sleep 0.1; done
kill -TERM "$run"; wait "$run" 2>/dev/null; kill "$hold" 2>/dev/null
check "a launcher that is ended ends the login too" "$(alive)" 0
check "no folder is left behind" "$(find "$TMPDIR" -mindepth 1 | wc -l)" 0
check "no sign-in passed on a person or a token" "$(grep -cE "$MAIL|$TOKEN|$GHTOKEN|$LOGIN|Opening|successful" "$T/said")" 0

echo "== a terminal, and signing out"
check "the login in a tab of its own" "$(L signin-tab "$team_key"; cat "$T/wt")" \
  "Finish signing in in the terminal tab."$'\n'"-w fleet new-tab --title Sign in wsl.exe -d Test -e bash -l $here/klepsydra-signin.sh signin-here $team_key"
: >"$T/calls"; echo : >"$T/login"; bash "$here/klepsydra-signin.sh" signin-here "$team_key" </dev/null >/dev/null
check "a folder klepsydra does not know opens no tab" "$(: >"$T/wt"; L signin-tab claude-000000000000 2>&1; cat "$T/wt")" "That Claude Code folder is gone."
check "it runs the same command there" "$(cat "$T/calls")" "claude [$HOME/.claude-team] auth login --claudeai --email $MAIL env=0"
: >"$T/calls"
check "claude signs out of the one folder" "$(L signout "$team_key") $(grep logout "$T/calls")" "Signed out. claude [$HOME/.claude-team] auth logout env=0"
check "and the other stays signed in" "$(state "$home_key")" in
cat >"$work/bin/xterm" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$T/xterm"
EOF
chmod +x "$work/bin/xterm"; mkdir -p "$work/proc/sys/kernel"; echo 6.8.0-generic >"$work/proc/sys/kernel/osrelease"
(unset WSL_DISTRO_NAME; KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_TERMINAL="$work/bin/xterm" bash "$launch" signin-tab gh >/dev/null 2>&1)
for _ in {1..50}; do [[ -s $T/xterm ]] && break; sleep 0.1; done
check "on a Linux desktop, in its own terminal" "$(cat "$T/xterm" 2>&1)" "-e bash -l $here/klepsydra-signin.sh signin-here gh"
touch "$T/logout.stuck"
check "a sign-out that did not happen says so" "$(L signout "$home_key" 2>&1)" "Its tool did not sign out."
check "agy signs out" "$(L signout agy)" "Signed out."
: >"$T/calls"
check "gh signs out of the account in use" "$(L signout gh) $(grep 'auth logout' "$T/calls")" "Signed out. gh auth logout --hostname github.com --user $LOGIN"
check "copilot cannot from here" "$(L signout copilot 2>&1)" "Copilot signs out only inside a session: type /logout there."
check "without its script the launcher says what to run" "$(cp "$launch" "$work/alone.sh"; bash "$work/alone.sh" signins 2>&1)" "The sign-in script is not installed. Run: fleet install"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
