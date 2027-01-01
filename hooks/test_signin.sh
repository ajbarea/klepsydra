#!/usr/bin/env bash
# Tests for the launcher's sign-in verbs, against fake claude, agy, gh, copilot
# and wt.exe in a home of their own: no real login is asked, started or ended.
# Run: bash hooks/test_signin.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
launch="$here/klepsydra-launch.sh"
work=$(mktemp -d) || exit 1
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
# Every process this suite started that still runs, however it was detached: each has this
# run's own T. A suite cut short, or a launcher broken on purpose, leaves its logins to this.
started() { env -u T grep -lsxzF -- "T=$work/t" /proc/[0-9]*/environ | cut -d/ -f3; }
end_started() {
  local _ p
  for _ in {1..5}; do
    mapfile -t p < <(started)
    (( ${#p[@]} )) || return 0
    kill -KILL "${p[@]}" 2>/dev/null
  done
}
trap 'end_started; keep_logs; rm -rf -- "${work:?}"' EXIT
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
  printf '{"token":"%s"}' "$TOKEN" >"$1/.credentials.json" # logcheck: ignore[secret-in-log] # made up, into the test's own folder: no log line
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
  "auth logout") [[ -e $T/logout.odd ]] && { echo garbage >"$T/status.${dir##*/}"; exit; }
    [[ -e $T/logout.stuck ]] && exit
    # Claude Code 2.1.354 takes the login's file and the account out of the config.
    echo '{"loggedIn":false,"authMethod":"none"}' >"$T/status.${dir##*/}"
    json=$dir/.claude.json; [[ -n ${CLAUDE_CONFIG_DIR:-} ]] || json=$HOME/.claude.json
    rm -f "$dir/.credentials.json"; left=$(jq -c 'del(.oauthAccount)' "$json") && echo "$left" >"$json" ;;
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
  "login --status") [[ -e $T/agy.slow ]] && sleep 30; cat "$T/agy.said" 2>/dev/null; exit "$(cat "$T/agy.rc" 2>/dev/null || echo 0)" ;;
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
    if [[ $* == *--help* ]]; then
      echo "  -h, --hostname string   Check only a specific hostname's auth status"
      [[ -e $T/gh.old ]] || echo "      --no-refresh        Do not automatically refresh expired tokens"
      exit 0
    fi
    if [[ $* == *--json* ]]; then
      [[ -e $T/gh.old ]] && { echo "unknown flag: --no-refresh" >&2; exit 1; }
      [[ -e $T/gh.slow ]] && sleep 30
      [[ -e $T/gh.broken ]] && { echo "error connecting to api.github.com" >&2; exit 1; }
      cat "$T/gh.json"; exit 0
    fi
    cat "$T/gh.old" >&2; exit "$(cat "$T/gh.rc" 2>/dev/null || echo 0)" ;;
  "auth login") . "$T/login" >&2 ;; # gh writes its code and its page there (internal/authflow/flow.go)
  "auth logout")
    [[ -e $T/logout.stuck ]] && exit 1
    [[ -e $T/logout.slow ]] && sleep 2.5
    # The account named goes; another one there becomes the active one.
    jq -c --arg u "${*: -1}" '.hosts."github.com" |= (map(select(.login != $u)) | if length > 0 then .[0].active = true else . end)' "$T/gh.json" >"$T/gh.next" &&
      mv "$T/gh.next" "$T/gh.json" ;;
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
    echo $$ >"$T/copilot.pid"
    [[ -e $T/copilot.silent ]] && { sleep 30; exit; }
    read -r h; read -r _
    IFS= read -r -N "$(tr -dc 0-9 <<<"$h")" ask
    [[ $(jq -r .method <<<"$ask") == auth.getStatus ]] || exit 1
    say() { printf 'Content-Length: %d\r\n\r\n%s' "${#1}" "$1"; }
    say '{"jsonrpc":"2.0","method":"log","params":{"note":"starting"}}'
    say "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":$(<"$T/copilot")}"
    exec sleep 30 ;; # it stays until it is ended, as the real one may
esac
EOF
cat >"$work/bin/wt.exe" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$T/wt"
EOF
chmod +x "$work/bin/"*
export KLEPSYDRA_CLAUDE="$work/bin/claude" KLEPSYDRA_AGY="$work/bin/agy" KLEPSYDRA_GH="$work/bin/gh" KLEPSYDRA_COPILOT="$work/bin/copilot" KLEPSYDRA_WT="$work/bin/wt.exe"
export PATH="$work/bin:$PATH" # so no name typed here can start a real tool
export KLEPSYDRA_SIGNIN_ASK=3
export FLEET_ENGINE_PASS="T A B C MAIL TOKEN LOGIN" # what the stand-ins for agy and Copilot read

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
for plan in ',"subscriptionType":null' '' ',"subscriptionType":7'; do
  status .claude "{\"loggedIn\":true,\"authMethod\":\"claude.ai\"$plan}"
  check "claude: signed in with no plan it names ('$plan') is signed in" "$(row "$home_key" | jq -c '[.state, has("plan")]')" '["in",false]'
done
for bad in '' 'Not logged in' '[]' '{"loggedIn":"yes"}' 'null'; do
  status .claude "$bad"
  check "claude: an answer that is no status ('$bad') could not be checked" "$(state "$home_key")" unknown
done
status .claude "$(claude_in null)"; touch "$T/status.slow"
check "claude: no answer in time could not be checked, and holds up nothing" "$(rows | jq -c '[.rows[].state]')" '["unknown","unknown","in","in","in"]'
rm -f "$T/status.slow"
check "claude: a variable of the caller's named CLAUDE changes nothing" "$(CLAUDE=yes state "$home_key")" in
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
touch "$T/agy.slow"; start=$SECONDS
check "agy: no answer in time could not be checked, and is not waited for" "$(state agy) $((SECONDS - start < 12))" "unknown 1"; rm -f "$T/agy.slow"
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
echo 0 >"$T/gh.rc"; check "gh: an old one signed in, which names nobody" "$(row gh | jq -c '[.state, .old]')" '["in",true]'
check "gh: an old one is not asked for its token either" "$(grep -c -- 'show-token\|auth token' "$T/calls")" 0
rm -f "$T/gh.old" "$T/gh.rc"
for how in slow broken; do # a refresh cut short can lose the login: a gh that has --no-refresh is never asked without it
  : >"$T/calls"; touch "$T/gh.$how"
  check "gh: a $how answer could not be checked, and gh is not asked in a way that renews" "$(state gh) $(grep '^gh auth status' "$T/calls" | grep -vc -- '--no-refresh\|--help')" "unknown 0"
  rm -f "$T/gh.$how"
done
gh_json "{\"state\":\"success\",\"active\":true,\"login\":\"$LOGIN\",\"tokenSource\":\"keyring\"}"
check "gh: not installed" "$(KLEPSYDRA_GH=no-gh state gh)" missing

cp_case() { echo "$2" >"$T/copilot"; check "copilot: $1" "$(row copilot | jq -c '[.state, .via]')" "$3"; }
cp_case "signed out" '{"isAuthenticated":false}' '["out",null]'
cp_case "signed in through gh says so" "{\"isAuthenticated\":true,\"authType\":\"gh-cli\",\"login\":\"$LOGIN\"}" '["in","gh"]'
cp_case "a token from the shell" '{"isAuthenticated":true,"authType":"env"}' '["other",null]'
cp_case "an answer that is no status" '{"error":"x"}' '["unknown",null]'
touch "$T/copilot.silent"; check "copilot: no answer in time" "$(state copilot)" unknown; rm -f "$T/copilot.silent"
start=$SECONDS
KLEPSYDRA_SIGNIN_ASK=12 state copilot >/dev/null # long enough that only being ended ends it
took=$((SECONDS - start))
for _ in {1..30}; do kill -0 "$(<"$T/copilot.pid")" 2>/dev/null || break; sleep 0.1; done
check "copilot: the server asked is ended with its answer, and not waited for" "$(kill -0 "$(<"$T/copilot.pid")" 2>/dev/null; echo $?) $((took < 10))" "1 1"
check "copilot: not installed" "$(KLEPSYDRA_COPILOT=no-copilot state copilot)" missing
echo "{\"isAuthenticated\":true,\"authType\":\"user\",\"login\":\"$LOGIN\",\"statusMessage\":\"$GHTOKEN\"}" >"$T/copilot"
: >"$T/status.slow"
bash "$launch" signins </dev/null >/dev/null 2>&1 & run=$!
for _ in {1..50}; do [[ -n $(find "$TMPDIR" -mindepth 1 -maxdepth 1 -type d) ]] && break; sleep 0.1; done
held=$(find "$TMPDIR" -mindepth 1 -maxdepth 1 -type d | wc -l)
kill -TERM "$run" 2>/dev/null; wait "$run" 2>/dev/null; rm -f "$T/status.slow"
check "a check that is ended leaves no folder" "$held $(find "$TMPDIR" -mindepth 1 | wc -l)" "1 0"
mkdir "$work/callers"
SIGNIN_WORK="$work/callers" TMPDIR="$work/no-such" L signins >/dev/null 2>&1
check "a check that cannot start removes nothing of the caller's" "$([[ -d $work/callers ]] && echo kept)" kept
setsid sleep 60 & theirs=$!; setsid sleep 60 & others=$!
WATCH_PID=$theirs TOOL_PID=$others L signins >/dev/null 2>&1
check "nor ends a process the caller's names point at" "$(kill -0 "$theirs" 2>&1 && kill -0 "$others" 2>&1 && echo both run)" "both run"
kill "$theirs" "$others" 2>/dev/null; wait "$theirs" "$others" 2>/dev/null
check "no status names a person or holds a token" "$(grep -cE "$MAIL|$TOKEN|$GHTOKEN|$LOGIN|Quarry" "$T/said")" 0

echo "== who"
check "claude: the address, when asked" "$(L signin-name "$home_key")" "$MAIL"
check "gh: the account name" "$(L signin-name gh)" "$LOGIN"
check "copilot: the account name" "$(L signin-name copilot)" "$LOGIN"
check "gh: a name is asked for without renewing the login" "$(: >"$T/calls"; L signin-name gh >/dev/null; grep '^gh auth status' "$T/calls" | grep -c -- '--no-refresh') $(grep -c '^gh' "$T/calls")" "1 1"
status .claude "{\"loggedIn\":true,\"authMethod\":\"api_key\",\"email\":\"$MAIL\"}"
check "claude: a key's address is not its account's" "$(L signin-name "$home_key" 2>&1)" "Its tool did not say who is signed in."
status .claude '{"loggedIn":true,"authMethod":"claude.ai","email":"a\nb"}'
check "claude: more than one line is no address" "$(L signin-name "$home_key" 2>&1)" "Its tool did not say who is signed in."
status .claude "{\"loggedIn\":true,\"authMethod\":\"claude.ai\",\"email\":\"$(printf 'a%.0s' {1..255})\"}"
check "claude: nor is a page of text" "$(L signin-name "$home_key" 2>&1)" "Its tool did not say who is signed in."
status .claude "$(claude_in null)"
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
  L signin "$1" 2>"$T/err" <"$fifo" | tee -a "$T/said" "$T/all" | grep -v $'^ended\t$'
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
check "it says when the tool is over, before who came back is known" "$(tail -2 "$T/all")" $'ended\t\ndone\tin'
: >"$T/calls"; CLAUDE_CONFIG_DIR=/nowhere CLAUDE_CODE_OAUTH_TOKEN=x ANTHROPIC_API_KEY=y sign_quick "$home_key" >/dev/null
check "claude: the shell's own folder and tokens do not reach a login" "$(grep 'auth login' "$T/calls")" "claude [default] auth login --claudeai --email $MAIL env=0"
was=$MAIL
for bad in '--console@quarry.example' '-x@y.example' 'ada @y.example' 'ada'; do # an address is never an option
  MAIL=$bad folder "$HOME/.claude" "$A"; : >"$T/calls"; echo : >"$T/login"; sign_quick "$home_key" >/dev/null
  check "claude: '$bad' is not passed as an address" "$(grep -c -- '--email' "$T/calls")" 0
done
MAIL=$was; folder "$HOME/.claude" "$A"
printf 'xdg-open %q\n' "$AUTH" >"$T/login"
check "a tool that calls xdg-open reaches the same place" "$(sign_quick "$home_key" | head -1)" $'open\t'"$AUTH"
printf 'printf "\\036open https://claude.com/cut"; sleep 1.2; echo /short\n' >"$T/login"
check "an address that comes in two halves is opened whole, once" "$(sign_quick "$home_key" | grep open)" $'open\thttps://claude.com/cut/short'
cat >"$T/login" <<'EOF'
(trap 'echo /not-sent; exit' TERM; printf '\036open https://claude.com/cut'; for _ in {1..1200}; do sleep 0.05; done) &
sleep 1.3
EOF
check "nor is one put together from half a line and what an ended child prints" "$(sign_quick "$home_key")" $'done\tin'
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
check "claude: even where this folder had another" "$(sign_quick "$team_key" | tail -1)" $'done\ttwin'
echo '{}' >"$HOME/.claude-team/.claude.json"; echo '{}' >"$HOME/.claude.json"; echo : >"$T/login"
check "claude: two folders that name no account do not share one" "$(sign_quick "$team_key")" $'done\tin'
folder "$HOME/.claude" "$A"; folder "$HOME/.claude-team" "$B"
echo 'exit 1' >"$T/login"; check "a login that failed" "$(sign_quick "$home_key")" $'done\tfailed'
echo 'exit 0' >"$T/login"; status .claude '{"loggedIn":false}'
check "a login that says it worked and did not" "$(sign_quick "$home_key")" $'done\tfailed'
status .claude "$(claude_in null)"
# It finished, and its tool cannot say who is signed in: that is not a sign-in that did not finish.
status .claude "not a status"
check "claude: a finished login that could not be checked says so" "$(sign_quick "$home_key")" $'done\tunchecked'
check "and in the terminal too" "$(bash "$here/klepsydra-signin.sh" signin-here "$home_key" </dev/null 2>&1 | tail -1)" \
  "The sign-in finished, but who is signed in could not be checked. You can close this tab. Press Enter."
# shellcheck disable=SC2016
printf 'printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "$C" >"$HOME/.claude.json"\n' >"$T/login"
check "claude: another account is said though the tool could not be asked" "$(sign_quick "$home_key")" $'done\tother'
folder "$HOME/.claude" "$A"; echo 'exit 1' >>"$T/login"
check "claude: or failed after it" "$(sign_quick "$home_key")" $'done\tother'
folder "$HOME/.claude" "$A"; status .claude "$(claude_in null)"; echo 'exit 0' >"$T/login"
status .claude '{"loggedIn":true,"authMethod":"api_key"}'
check "claude: a key found where the login should be is no sign-in" "$(sign_quick "$home_key")" $'done\tfailed'
status .claude "$(claude_in null)"
echo 1 >"$T/agy.rc"; echo "Error: could not verify saved credentials: no route to host" >"$T/agy.said"
check "agy: the same, with no network at the end" "$(sign_quick agy)" $'done\tunchecked'
rm -f "$T/agy.rc" "$T/agy.said"
check "this test reaches no real tool" "$(for t in claude agy gh copilot; do command -v "$t"; done | grep -vc "^$work/bin/")" 0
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
: >"$T/calls"
check "copilot: a prompt with no line end is read too" "$(sign_quick copilot)" $'url\thttps://github.com/login/device\ncode\tWXYZ-7890\ndone\tin'
check "copilot: asked for a code to type, never a page of its own" "$(grep '^copilot login' "$T/calls")" "copilot login --device-code"
# A spinner: 6000 turns in one line that never ends, then the code.
cat >"$T/login" <<'EOF'
for _ in {1..6000}; do printf '\e[2K\r/'; done
for _ in {1..4}; do sleep 0.6; printf '\e[2K\r-'; done
printf ' Enter code WXYZ-7890 '; sleep 1
EOF
took=$( { TIMEFORMAT=%U; time L signin copilot < <(exec sleep 20 2>/dev/null) >"$T/spun" 2>/dev/null; } 2>&1)
check "copilot: a line that never ends is read to its end, and little of it is kept" "$(grep code "$T/spun") $(awk -v t="$took" 'BEGIN { print (t < 1.5) ? "quick" : t }')" $'code\tWXYZ-7890 quick'
echo 'echo "code WXYZ-7890"' >"$T/login"
check "a code from a tool that has none is not passed on" "$(sign_quick agy)" $'done\tin'
# shellcheck disable=SC2016
echo 'echo "https://t.example/${GH_TOKEN:-none}-${GITHUB_TOKEN:-none}-${COPILOT_GITHUB_TOKEN:-none}"; [[ $GH_BROWSER == "$BROWSER" ]] && echo "https://t.example/browser"' >"$T/login"
check "a login keeps no token of the shell's, nor its browser" "$(GH_TOKEN=x GITHUB_TOKEN=y COPILOT_GITHUB_TOKEN=z GH_BROWSER=/bin/true sign_quick gh)" \
  $'url\thttps://t.example/none-none-none\nurl\thttps://t.example/browser\ndone\tin'

echo "== ending one"
cat >"$T/login" <<'EOF'
echo $$ >"$T/pid"
sleep 60 & echo $! >>"$T/pid"
echo "https://claude.com/x"
wait
EOF
# The login lands, the tool lingers, and the user cancels: who came back is said all the same.
lands() { # ACCOUNT KEY
  # shellcheck disable=SC2016
  printf 'j="${CLAUDE_CONFIG_DIR:+$CLAUDE_CONFIG_DIR/.claude.json}"; printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" %q >"${j:-$HOME/.claude.json}"; sleep 60\n' "$1" >"$T/login"
  (sleep 1.5) | L signin "$2" 2>&1 | grep -v '^\(url\|open\)' | tr '\n\t' ' :'
}
cp "$T/login" "$T/login.wait"
check "cancelled after another account came" "$(lands "$C" "$home_key")" "ended: done:other "
folder "$HOME/.claude" "$A"; rm -f "$HOME/.claude-team/.claude.json"
check "cancelled after another folder's account came" "$(lands "$A" "$team_key")" "ended: done:twin "
rm -f "$HOME/.claude-team/.claude.json" "$HOME/.local/state/klepsydra/accounts/$team_key"
check "cancelled after the folder's first account came" "$(lands "$C" "$team_key")" "ended: done:in "
rm -f "$HOME/.claude-team/.claude.json"; status .claude-team '{"loggedIn":false,"authMethod":"none"}'
check "cancelled after an account came with no login is a cancel" "$(lands "$C" "$team_key")" "ended: done:cancelled "
status .claude-team "$(claude_in null)"; folder "$HOME/.claude-team" "$B"
check "cancelled with the same account there is a cancel" "$(lands "$B" "$team_key")" "done:cancelled "
folder "$HOME/.claude-team" "$B"; cp "$T/login.wait" "$T/login"
alive() { local p n=0; while read -r p; do kill -0 "$p" 2>/dev/null && n=$((n + 1)); done <"$T/pid"; echo "$n"; }
start=$SECONDS
out=$( (sleep 1.5) | L signin "$home_key" 2>&1)
check "cancelled when the app closes its input" "$out" $'url\thttps://claude.com/x\ndone\tcancelled'
check "within a few seconds, with nothing left running" "$((SECONDS - start < 8)) $(alive)" "1 0"
out=$(KLEPSYDRA_SIGNIN_FOR=2 sign_quick "$home_key")
check "given up when the time is over" "$(tail -1 <<<"$out") $(alive)" $'done\ttimeout 0'
cat >"$T/login" <<'EOF'
trap '' TERM
echo $$ >"$T/pid"
echo "https://claude.com/x"
for _ in {1..300}; do sleep 0.2; done # a minute at most, should this suite be killed outright
EOF
out=$( (sleep 1) | L signin "$home_key" 2>&1)
check "a login that ignores being asked to end is ended" "$(tail -1 <<<"$out") $(alive)" $'done\tcancelled 0'
cat >"$T/login" <<'EOF'
(trap '' PIPE; for _ in {1..1200}; do echo "still here"; sleep 0.05; done 2>/dev/null) & # it outlives its pipe: only being ended ends it
echo $! >"$T/pid"
EOF
start=$SECONDS; out=$(sign_quick "$home_key")
check "one that leaves a child printing is over at once, and the child with it" "$out $((SECONDS - start < 8)) $(alive)" $'done\tin 1 0'
cat >"$T/login" <<'EOF'
echo $$ >"$T/pid"
sleep 60 & echo $! >>"$T/pid"
echo "https://claude.com/x"
wait
EOF
mkfifo "$T/hold"; sleep 30 >"$T/hold" & hold=$!
bash "$launch" signin "$home_key" <"$T/hold" >"$T/killed" 2>&1 & run=$!
for _ in {1..50}; do [[ -s $T/killed ]] && break; sleep 0.1; done
kill -TERM "$run"; wait "$run" 2>/dev/null; kill "$hold" 2>/dev/null
check "a launcher that is ended ends the login too" "$(alive)" 0
cat >"$T/login" <<'EOF'
echo $$ >>"$T/pids"
exec sleep 47
EOF
: >"$T/pids"
for i in {0..15}; do # ended at every moment of its start: none outlives it
  bash "$here/klepsydra-signin.sh" signin agy < <(exec sleep 4) >/dev/null 2>&1 & run=$!
  sleep "0.$(printf '%02d' $((4 + i)))"
  kill -TERM "$run" 2>/dev/null; wait "$run" 2>/dev/null
done
sleep 0.3
check "nor does one ended while it starts" "$(left=0; while read -r p; do kill -0 "$p" 2>/dev/null && left=$((left + 1)); done <"$T/pids"; echo "$left")" 0
# The same for certain: its group is a second late, so there is none to end.
mkdir "$work/late"
# shellcheck disable=SC2016 # the fake expands these when it runs
printf '#!/usr/bin/env bash\necho $$ >>"$T/pids"\nsleep 1\nexec %q "$@"\n' "$(command -v setsid)" >"$work/late/setsid"; chmod +x "$work/late/setsid"
: >"$T/pids"
PATH="$work/late:$PATH" bash "$here/klepsydra-signin.sh" signin agy < <(exec sleep 4) >/dev/null 2>&1 & run=$!
for _ in {1..50}; do [[ -s $T/pids ]] && break; sleep 0.1; done
kill -TERM "$run"; wait "$run" 2>/dev/null; sleep 1.3
check "nor one ended before it has a group of its own" "$(wc -l <"$T/pids") $(kill -0 "$(tail -1 "$T/pids")" 2>/dev/null; echo $?)" "1 1"
# Ended while its folder is made: the name comes a second late, and the folder goes all the same.
# shellcheck disable=SC2016 # the fake expands these when it runs
printf '#!/usr/bin/env bash\nd=$(%q "$@") && echo "$d" >"$T/made" && sleep 1 && echo "$d"\n' "$(command -v mktemp)" >"$work/late/mktemp"; chmod +x "$work/late/mktemp"
for verb in "signin agy" signins; do
  rm -f "$T/made"
  # shellcheck disable=SC2086 # the verb and its key
  PATH="$work/late:$PATH" bash "$here/klepsydra-signin.sh" $verb < <(exec sleep 4) >/dev/null 2>&1 & run=$!
  for _ in {1..50}; do [[ -s $T/made ]] && break; sleep 0.1; done
  kill -TERM "$run"; wait "$run" 2>/dev/null; rc=$?; sleep 1.2
  check "$verb: ended as its folder is made, it leaves none" "$rc $(find "$TMPDIR" -mindepth 1 | wc -l)" "143 0"
done
check "no folder is left behind" "$(find "$TMPDIR" -mindepth 1 | wc -l)" 0
check "no sign-in passed on a person or a token" "$(grep -cE "$MAIL|$TOKEN|$GHTOKEN|$LOGIN|Opening|successful" "$T/said")" 0

echo "== a terminal, and signing out"
check "the login in a tab of its own" "$(L signin-tab "$team_key"; cat "$T/wt")" \
  "Finish signing in in the terminal tab."$'\n'"-w fleet new-tab --title Sign in wsl.exe -d Test -e bash -l $here/klepsydra-signin.sh signin-here $team_key"
echo : >"$T/login"
term() { : >"$T/calls"; bash "$here/klepsydra-signin.sh" signin-here "$team_key" </dev/null 2>&1; }
check "the tab says it is signed in" "$(term | tail -1)" "Signed in. You can close this tab. Press Enter."
check "a folder klepsydra does not know opens no tab" "$(: >"$T/wt"; L signin-tab claude-000000000000 2>&1; cat "$T/wt")" "That Claude Code folder is gone."
check "it runs the same command there" "$(term >/dev/null; grep 'auth login' "$T/calls")" "claude [$HOME/.claude-team] auth login --claudeai --email $MAIL env=0"
# shellcheck disable=SC2016
printf 'printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "$C" >"$CLAUDE_CONFIG_DIR/.claude.json"\n' >"$T/login"
check "and that another account came back" "$(term | grep -c 'a different account than before')" 1
# shellcheck disable=SC2016
printf 'printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "$A" >"$CLAUDE_CONFIG_DIR/.claude.json"\n' >"$T/login"
rm -f "$HOME/.claude-team/.claude.json" "$HOME/.local/state/klepsydra/accounts/$team_key"
check "and that another folder has it" "$(term | grep -c 'twice, in two folders')" 1
echo 'exit 1' >"$T/login"; check "and that it did not finish" "$(term | tail -1)" "The sign-in did not finish. You can close this tab. Press Enter."
folder "$HOME/.claude-team" "$B"
: >"$T/calls"
for who in "$A" - ''; do
  check "claude: an account the page did not ask about ('$who') stays signed in" "$(L signout "$team_key" "$who" 2>&1) $(grep -c logout "$T/calls")" \
    "That account is no longer signed in there. Nothing was signed out. 0"
done
echo '{}' >"$HOME/.claude-team/.claude.json"
for who in "$B" ''; do
  check "claude: nor is one signed out that the folder does not name ('$who')" "$(L signout "$team_key" "$who" 2>&1) $(grep -c logout "$T/calls")" \
    "Could not tell which account is signed in there. Nothing was signed out. 0"
done
folder "$HOME/.claude-team" "$B"
check "claude: which account is always said" "$(L signout "$team_key" 2>&1) $(grep -c logout "$T/calls")" "usage: klepsydra-launch.sh signout KEY WHO 0"
check "claude signs out of the one folder" "$(L signout "$team_key" "$B" && echo ok) $(grep logout "$T/calls")" "ok claude [$HOME/.claude-team] auth logout env=0"
check "and the other stays signed in" "$(state "$home_key")" in
row_of() { L signins | jq -c --arg k "$team_key" '.rows[] | select(.key == $k) | [.folder, .state, .account]'; }
check "its row stays, signed out, on the account it was" "$(row_of)" "[\"~/.claude-team\",\"out\",\"$B\"]"
check "a folder no account was ever in has no row" "$(L signins | grep -c claude-notes)" 0
check "what is kept of it is the account's id alone, for this user only" \
  "$(cat "$HOME/.local/state/klepsydra/accounts/$team_key") $(stat -c %a "$HOME/.local/state/klepsydra/accounts/$team_key")" "$B 600"
# shellcheck disable=SC2016
comes() { printf 'printf "{\\"oauthAccount\\":{\\"accountUuid\\":\\"%%s\\"}}" "%s" >"$CLAUDE_CONFIG_DIR/.claude.json"; %s\n' "$1" "$2" >"$T/login"; }
status .claude-team "$(claude_in null)"
comes "$C" :; check "another account in its place is said" "$(sign_quick "$team_key")" $'done\tother'
echo '{}' >"$HOME/.claude-team/.claude.json"; echo "$B" >"$HOME/.local/state/klepsydra/accounts/$team_key"
check "and in the terminal's tab" "$(term | grep -c 'a different account than before')" 1
echo '{}' >"$HOME/.claude-team/.claude.json"; echo "$B" >"$HOME/.local/state/klepsydra/accounts/$team_key"
comes "$C" "bash $here/klepsydra-signin.sh signins >/dev/null"
check "even where the rows were read as it came" "$(sign_quick "$team_key")" $'done\tother'
echo '{}' >"$HOME/.claude-team/.claude.json"; echo "$B" >"$HOME/.local/state/klepsydra/accounts/$team_key"
comes "$B" :; check "and the same one is a sign-in" "$(sign_quick "$team_key")" $'done\tin'
echo '{}' >"$HOME/.claude-team/.claude.json"
comes "$B" 'exit 1'; check "even where its tool then failed" "$(sign_quick "$team_key")" $'done\tin'
echo '{}' >"$HOME/.claude-team/.claude.json"; status .claude-team '{"loggedIn":false,"authMethod":"none"}'
check "but not where the tool says nobody is signed in" "$(sign_quick "$team_key")" $'done\tfailed'
echo '{}' >"$HOME/.claude-team/.claude.json"; status .claude-team '{"loggedIn":true,"authMethod":"api_key"}'; comes "$B" :
check "nor where a key answers" "$(sign_quick "$team_key")" $'done\tfailed'
echo '{}' >"$HOME/.claude-team/.claude.json"; status .claude-team "not a status"; comes "$B" :
check "or could not be asked, which is said" "$(sign_quick "$team_key")" $'done\tunchecked'
folder "$HOME/.claude-team" "$B"; status .claude-team "$(claude_in null)"
kept="$HOME/.local/state/klepsydra/accounts/$team_key"
L signins >/dev/null; CLAUDE_CONFIG_DIR="$HOME/.claude-team" "$work/bin/claude" auth logout
check "signed out in a terminal, its row stays too" "$(row_of)" "[\"~/.claude-team\",\"out\",\"$B\"]"
rm "$kept"; echo '{}' >"$HOME/.claude-team/.claude.json"; echo '{}' >"$HOME/.claude-team/.credentials.json"
status .claude-team "$(claude_in null)"
check "a login whose config names nobody is signed out and keeps its row" "$(L signout "$team_key" - && echo ok) $(row_of)" "ok [\"~/.claude-team\",\"out\",null]"
folder "$HOME/.claude-team" "$B"; status .claude-team "$(claude_in null)"; L signins >/dev/null
echo '{}' >"$HOME/.claude-team/.claude.json"; L signins >/dev/null
check "and nobody never takes a name's place" "$(cat "$kept")" "$B"
folder "$HOME/.claude-team" "$B"
mkdir "$work/state" "$work/elsewhere"; ln -s "$work/elsewhere" "$work/state/accounts"
KLEPSYDRA_STATE="$work/state" L signins >/dev/null; rm "$work/state/accounts"
KLEPSYDRA_STATE="$work/state" L signins >/dev/null
check "nothing is kept through a link, only in a folder of its own" "$(find "$work/elsewhere" -type f | wc -l) $(stat -c %a "$work/state/accounts")" "0 700"
cat >"$work/bin/xterm" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$T/xterm"
EOF
chmod +x "$work/bin/xterm"; mkdir -p "$work/proc/sys/kernel"; echo 6.8.0-generic >"$work/proc/sys/kernel/osrelease"
(unset WSL_DISTRO_NAME; KLEPSYDRA_PROC="$work/proc" KLEPSYDRA_TERMINAL="$work/bin/xterm" bash "$launch" signin-tab gh >/dev/null 2>&1)
for _ in {1..50}; do [[ -s $T/xterm ]] && break; sleep 0.1; done
check "on a Linux desktop, in its own terminal" "$(cat "$T/xterm" 2>&1)" "-e bash -l $here/klepsydra-signin.sh signin-here gh"
touch "$T/logout.stuck"
check "a sign-out that did not happen says so" "$(L signout "$home_key" "$A" 2>&1)" "Its tool did not sign out."
check "gh: nor one that did not" "$(L signout gh "$LOGIN" 2>&1)" "Its tool did not sign out."
rm -f "$T/logout.stuck"
touch "$T/logout.odd"
check "a sign-out nobody can confirm says that" "$(L signout "$home_key" "$A" 2>&1)" "Could not confirm the sign-out. Check again."; rm -f "$T/logout.odd"
check "agy signs out" "$(L signout agy - && echo ok)" "ok"
two() { gh_json "{\"state\":\"success\",\"active\":$1,\"login\":\"$LOGIN\",\"tokenSource\":\"keyring\"},{\"state\":\"success\",\"active\":$2,\"login\":\"grace-quarry\",\"tokenSource\":\"keyring\"}"; }
for bad in '' - '--user' 'a b' "\$(id)"; do
  : >"$T/calls"; check "gh: '$bad' is no account to sign out" "$(L signout gh "$bad" 2>&1) $(grep -c logout "$T/calls")" "That is not a GitHub account name. 0"
done
two false true; : >"$T/calls"
check "gh signs out of the account asked about, though another is in use now" "$(L signout gh "$LOGIN") $(grep 'auth logout' "$T/calls")" \
  "Signed out. Another GitHub account is still signed in. gh auth logout --hostname github.com --user $LOGIN"
check "gh: the other one stays" "$(L signin-name gh)" grace-quarry
check "gh: and then the last" "$(L signout gh grace-quarry && echo ok) $(state gh)" "ok out"
check "gh: no call here could renew a login and be cut short" "$(grep '^gh auth status' "$T/calls" | grep -vc -- '--no-refresh') $(grep -c '^gh auth status' "$T/calls")" "0 4"
two true false; touch "$T/logout.slow"
check "gh: a slow sign-out is not cut short" "$(KLEPSYDRA_SIGNIN_ASK=1 L signout gh "$LOGIN" 2>&1)" "Signed out. Another GitHub account is still signed in."; rm -f "$T/logout.slow"
two true false; touch "$T/gh.broken"
check "gh: a sign-out nobody can confirm says that" "$(L signout gh "$LOGIN" 2>&1)" "Could not confirm the sign-out. Check again."; rm -f "$T/gh.broken"
printf '#!/bin/bash\nexit 0\n' >"$work/bin/copilot-gone"; chmod +x "$work/bin/copilot-gone"
check "copilot: one that is over at once could not be checked, and nothing is said on stderr" \
  "$(trap '' PIPE; KLEPSYDRA_COPILOT="$work/bin/copilot-gone" L signins 2>&1 | jq -c '.rows[] | select(.tool == "copilot") | .state')" '"unknown"'
check "copilot cannot from here" "$(L signout copilot - 2>&1)" "Copilot signs out only inside a session: type /logout there."
check "without its script the launcher says what to run" "$(cp "$launch" "$work/alone.sh"; bash "$work/alone.sh" signins 2>&1)" "The sign-in script is not installed. Run: fleet install"

# Named with its age in seconds, which says which case it is from. No grep here: it would find itself.
logins() { local p a; for p in $(started); do a=$(ps -o etimes=,args= -p "$p"); [[ $a != *"$work/bin/"*" login"* ]] || echo "$a"; done; }
check "no login this suite started is still running" "$(logins)" ""
(exec -a "$work/bin/seen login" sleep 60) & seen=$!
for _ in {1..50}; do [[ -n $(logins) ]] && break; sleep 0.1; done
check "and one that is would be named" "$(logins | sed 's/^ *[0-9]* //')" "$work/bin/seen login 60"
kill "$seen"; wait "$seen" 2>/dev/null

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
