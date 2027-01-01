#!/usr/bin/env bash
# Sign-in for Settings' Accounts rows (#972). klepsydra-launch.sh runs this script
# for its verbs signins, signin, signin-name, signin-here and signout, and asks it
# whether a key is known before it opens a tab.
#
# Each verb runs the tool's own command: `claude auth ...`, `agy login`,
# `gh auth ...`, `copilot login`. The sign-in itself happens on the company's
# page, between the browser and the tool. This file reads no credentials file and
# takes no password, token or pasted code. What a tool prints never leaves it as
# text, since it may name an address or hold a token: only a web address, a
# one-time code, a fixed word or a cut status goes on.
#
# research(2026-12-23): code.claude.com/docs/en/legal-and-compliance (signing in to the
# unmodified Claude Code binary is allowed; offering a Claude.ai login or holding its
# credentials is not), .../authentication, .../cli-reference; antigravity.google/docs/cli/reference;
# cli.github.com/manual/gh_auth_status and gh_auth_login; `copilot login --help`;
# docs.github.com/en/copilot/how-tos/copilot-sdk/troubleshooting/compatibility (getAuthStatus).

set -uo pipefail

# --- the tools: identical in hooks/klepsydra-launch.sh and hooks/klepsydra-signin.sh ---
CLAUDE=${KLEPSYDRA_CLAUDE:-claude}
AGY=${KLEPSYDRA_AGY:-agy}
COPILOT=${KLEPSYDRA_COPILOT:-copilot}
# Claude Code keeps one login per config folder; the default one runs with
# CLAUDE_CONFIG_DIR unset (fleet/lib.sh FLEET_DEFAULT_CONFIG, FLEET_ACCOUNTS).
DEFAULT_CONFIG=${FLEET_DEFAULT_CONFIG:-$HOME/.claude}
ACCOUNT_RE='^[0-9A-Za-z][0-9A-Za-z-]{0,63}$'
# --- end the tools ---
GH=${KLEPSYDRA_GH:-gh}
# agy and Copilot start through the launcher, with the variables an engine gets and no others
# (engine_env there). It takes this shell's place, so a time limit or a kill reaches the tool.
SIGNIN_LAUNCHER=$(dirname -- "$(readlink -f -- "$0")")/klepsydra-launch.sh # before any cd: $0 may be relative
signin_engine() { exec bash -- "$SIGNIN_LAUNCHER" __engine "$@"; }
# Seconds one tool may take to say whether it is signed in. agy gives up on a
# dead network by itself after about 16.
SIGNIN_ASK=${KLEPSYDRA_SIGNIN_ASK:-25}
# Seconds a sign-in may wait for the browser: GitHub's one-time code lives 900
# (docs.github.com, "Authorizing OAuth apps", expires_in).
SIGNIN_FOR=${KLEPSYDRA_SIGNIN_FOR:-900}
SIGNIN_KEY_RE='^(agy|gh|copilot|claude-[0-9a-f]{12})$'
# The id of the account each config folder last held, a file a folder: Claude
# Code's own logout takes the account out of the folder's config with the login.
SIGNIN_LAST=${KLEPSYDRA_STATE:-$HOME/.local/state/klepsydra}/accounts

# What signin_end ends and removes: never a value from the caller's own variables.
TOOL_PID="" WATCH_PID="" SIGNIN_WORK=""

fail() { printf '%s\n' "$*" >&2; exit 1; }

# --- config folders: identical in hooks/klepsydra-launch.sh and hooks/klepsydra-signin.sh ---
# The config folders a Claude login may live in, one per line: FLEET_ACCOUNTS
# when set (the fleet's own list), else the default folder and every ~/.claude-*.
account_dirs() {
  local d
  if [[ -n ${FLEET_ACCOUNTS:-} ]]; then
    # shellcheck disable=SC2086 # one folder per word, as fleet/lib.sh reads it
    printf '%s\n' $FLEET_ACCOUNTS
    return
  fi
  printf '%s\n' "$DEFAULT_CONFIG"
  for d in "$HOME"/.claude-*/; do [[ -d $d && ! -L ${d%/} ]] && printf '%s\n' "${d%/}"; done
}

# A config folder's global config file (fleet/lib.sh config_json).
config_json() { # DIR
  if [[ ${1%/} == "${DEFAULT_CONFIG%/}" ]]; then printf '%s' "${FLEET_DEFAULT_JSON:-$HOME/.claude.json}"; else printf '%s' "$1/.claude.json"; fi
}

# The account logged in at config folder DIR (fleet/lib.sh account_of). The
# login itself (.credentials.json) is only checked for, never read.
account_of() { # DIR
  [[ -e $1/.credentials.json ]] || return 1
  jq -er '.oauthAccount.accountUuid // empty' "$(config_json "$1")" 2>/dev/null
}
# --- end config folders ---

signin_main() { # VERB [KEY [WHO]]
  command -v jq >/dev/null 2>&1 || fail "jq is not installed in this distro."
  if [[ $1 == signins ]]; then
    (( $# == 1 )) || fail "usage: klepsydra-launch.sh signins"
    signin_rows
    return
  fi
  if [[ $1 == signout ]]; then (( $# == 3 )) || fail "usage: klepsydra-launch.sh signout KEY WHO"
  else (( $# == 2 )) || fail "usage: klepsydra-launch.sh $1 KEY"; fi
  signin_for "$2"
  case $1 in
    signin) signin_run ;;
    signin-name) signin_name ;;
    signin-known) ;; # signin_for has refused any other
    signin-here) signin_here ;;
    signout) signin_out "$3" ;;
    *) fail "usage: klepsydra-launch.sh signins | signin|signin-name KEY | signout KEY WHO" ;;
  esac
}

# A config folder's key: a hash, so the app passes no path back.
signin_key() { printf 'claude-%s' "$(printf '%s' "${1%/}" | sha256sum | cut -c1-12)"; } # DIR

# Set KEY, TOOL and, for Claude Code, DIR from a key the app sent. A key that
# names no folder here is refused.
signin_for() { # KEY
  local d
  [[ $1 =~ $SIGNIN_KEY_RE ]] || fail "That is not an account klepsydra can sign in."
  KEY=$1 TOOL=${1%%-*} DIR=""
  [[ $TOOL == claude ]] || return 0
  while IFS= read -r d; do
    [[ $(signin_key "$d") == "$KEY" ]] && { DIR=${d%/}; return 0; }
  done < <(signin_dirs)
  fail "That Claude Code folder is gone."
}

# The config folders that are, or were, an account's: the default one always.
signin_dirs() {
  local d
  while IFS= read -r d; do
    if [[ ${d%/} == "${DEFAULT_CONFIG%/}" || -e $d/.credentials.json ]] || [[ -n $(signin_account "$d") || -e $SIGNIN_LAST/$(signin_key "$d") ]]; then
      printf '%s\n' "${d%/}"
    fi
  done < <(account_dirs) | awk '!seen[$0]++'
}

# The account a folder last signed in to, from its config file; empty with none.
signin_account() { # DIR
  local id
  id=$(jq -r '.oauthAccount.accountUuid | strings' "$(config_json "${1%/}")" 2>/dev/null)
  [[ $id =~ $ACCOUNT_RE ]] && printf '%s' "$id"
}

# The account a folder held when its rows were last read, signed out since or not.
signin_last() { # DIR
  local id=""
  { read -r id <"$SIGNIN_LAST/$(signin_key "$1")"; } 2>/dev/null
  [[ $id =~ $ACCOUNT_RE ]] && printf '%s' "$id"
}
signin_remember() { # DIR
  local id
  id=$(signin_account "$1")
  # A login whose config names nobody keeps its row too, by a - that never replaces a name.
  if [[ -z $id ]]; then
    [[ -e $1/.credentials.json && ! -e $SIGNIN_LAST/$(signin_key "$1") ]] || return 0
    id=-
  fi
  [[ $id != "$(signin_last "$1")" ]] || return 0
  # Only into a folder of this user's own: a link planted there would be written through.
  (umask 077; mkdir -p -- "$SIGNIN_LAST" && [[ -O $SIGNIN_LAST && ! -L $SIGNIN_LAST ]] &&
    printf '%s\n' "$id" >"$SIGNIN_LAST/$(signin_key "$1")") 2>/dev/null
}

# Run claude on config folder DIR with none of this shell's own Claude or
# Anthropic variables: a token there would answer for the folder's login.
signin_claude() { # DIR ARGS...
  local dir=${1%/} v run=$CLAUDE # a caller's own CLAUDE goes with the rest
  shift
  (
    for v in $(compgen -e); do [[ $v == CLAUDE* || $v == ANTHROPIC* ]] && unset "$v"; done
    # shellcheck disable=SC2030 # for this one command only
    [[ $dir == "${DEFAULT_CONFIG%/}" ]] || export CLAUDE_CONFIG_DIR=$dir
    cd -- "$HOME" && exec timeout -k 2 "$SIGNIN_ASK" "$run" "$@" </dev/null 2>/dev/null
  )
}

# Whether the fleet saw DIR's login refused since it was last renewed
# (fleet/lib.sh mark_login_expired): the tool's own status is read on this PC
# and does not know.
signin_refused() { # DIR
  local mark was now
  mark=$(readlink -m -- "$1") || return 1
  mark=${mark//%/%25} mark=${mark//\//%2F}
  mark=${FLEET_LOGIN_DIR:-${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}/login-expired}/$mark
  { read -r was <"$mark"; } 2>/dev/null || return 1
  now=$(find "$1/.credentials.json" -maxdepth 0 -printf '%T@' 2>/dev/null)
  [[ ${now:-none} == "$was" ]]
}

# --- one row each ---
# {key, tool, state, ...}: state is missing, out, in, expired, other (a token or
# an API key from elsewhere) or unknown (it could not be checked, which is never "out").

signin_row() { # KEY TOOL STATE [JSON of more fields]
  jq -nc --arg key "$1" --arg tool "$2" --arg state "$3" --argjson more "${4:-{\}}" '{key: $key, tool: $tool, state: $state} + $more'
}

signin_row_claude() { # DIR
  local dir=${1%/} said folder refused=false row
  local -a base
  folder=$dir
  # shellcheck disable=SC2088 # a literal ~/ for the page
  [[ $dir == "$HOME"/* ]] && folder="~/${dir#"$HOME"/}"
  base=("$(signin_key "$dir")" claude)
  row=$(jq -nc --arg f "$folder" --arg a "$(signin_account "$dir")" '{folder: $f} + (if $a == "" then {} else {account: $a} end)')
  command -v "$CLAUDE" >/dev/null 2>&1 || { signin_row "${base[@]}" missing "$row"; return; }
  signin_refused "$dir" && refused=true
  said=$(signin_claude "$dir" auth status --json)
  jq -c --argjson row "$row" --argjson refused "$refused" --arg key "${base[0]}" --arg last "$(signin_last "$dir")" --argjson now "$(date +%s)" '
    if type != "object" or (.loggedIn | type) != "boolean" then error("no status") else . end
    | ((.loginExpiresAt | strings | sub("\\.[0-9]+Z$"; "Z") | try fromdateiso8601 catch null) // null) as $ends
    | (.loggedIn and .authMethod == "claude.ai") as $own
    | (if .loggedIn and ($own | not) then "other"
        elif ($ends != null and $ends <= $now) or (.loggedIn | not) and .storedClaudeAiLogin == true or ($own and $refused) then "expired"
        elif $own then "in" else "out" end) as $state
    | {key: $key, tool: "claude", state: $state}
      + (if $state == "out" and $last != "" then {account: $last} else {} end)
      + $row
      + (if $ends then {ends: $ends} else {} end)
      + (if $own and (.subscriptionType // "" | tostring | test("^[a-z_]{1,24}$")) then {plan: .subscriptionType} else {} end)
  ' <<<"$said" 2>/dev/null | grep . || signin_row "${base[@]}" unknown "$row"
}

# agy exits 1 both when signed out and when it cannot reach Google, so its
# words decide: only "not signed in" is signed out.
signin_row_agy() {
  local said rc
  command -v "$AGY" >/dev/null 2>&1 || { signin_row agy agy missing; return; }
  said=$(cd -- "$HOME" && signin_engine timeout -k 2 "$SIGNIN_ASK" "$AGY" login --status </dev/null 2>&1); rc=$?
  if (( rc == 0 )); then signin_row agy agy in
  elif (( rc == 1 )) && [[ ${said,,} == *"not signed in"* ]]; then signin_row agy agy out
  else signin_row agy agy unknown; fi
}

# --no-refresh: a refresh cut short can lose the login (gh's own warning), and
# this one is cut at SIGNIN_ASK. A login gh would renew by itself counts as signed in.
signin_gh() { (cd -- "$HOME" && exec timeout -k 2 "$SIGNIN_ASK" "$GH" "$@" </dev/null); }
signin_gh_old() { # its help came, and has no --no-refresh
  local help
  help=$(signin_gh auth status --help 2>&1)
  [[ $help == *--hostname* && $help != *--no-refresh* ]]
}
SIGNIN_GH_JQ='.hosts | objects | (."github.com" // []) | (map(select(.active)) + .)[0]'
signin_row_gh() {
  local said state rc more='{}'
  command -v "$GH" >/dev/null 2>&1 || { signin_row gh gh missing; return; }
  said=$(signin_gh auth status --no-refresh --json hosts 2>/dev/null); rc=$?
  state=$(jq -r --argjson now "$(date +%s)" "[$SIGNIN_GH_JQ]"' | if length == 0 then error("no status") else .[0] end
    | def at: strings | sub("\\.[0-9]+Z$"; "Z") | try fromdateiso8601 catch 0;
      if . == null then "out"
      elif .state == "success" then (if (.tokenSource // "" | endswith("_TOKEN")) then "other" else "in" end)
      elif .state == "refresh_expired" then "expired"
      elif .state == "error" and (.error // "" | test("HTTP 401")) then
        (if .refreshable == true and ((.refreshTokenExpiresAt | at) // 0) > $now then "in" else "expired" end)
      else "unknown" end' <<<"$said" 2>/dev/null | grep .) || state=unknown
  # A gh from before --no-refresh renews nothing: its exit code, and its words
  # for no login. One that has the flag is never asked without it, whatever went wrong.
  if (( rc == 1 )) && [[ -z $said ]] && signin_gh_old; then
    more='{"old": true}' # it names no account, so none can be shown or signed out by name
    if said=$(signin_gh auth status --hostname github.com 2>&1); then state=in
    elif [[ $said == *"not logged in"* ]]; then state=out; fi
  fi
  signin_row gh gh "$state" "$more"
}

# Copilot has no status command. GitHub's SDK asks its CLI over JSON-RPC
# (getAuthStatus), and so does this: one call, and the server ends with it.
signin_copilot_said() {
  local ask='{"jsonrpc":"2.0","id":1,"method":"auth.getStatus","params":{}}' h body n at _
  local LC_ALL=C CP CP_PID
  cd -- "$HOME" || return 1
  coproc CP { signin_engine timeout -k 2 "$SIGNIN_ASK" "$COPILOT" --headless --no-auto-update --stdio 2>/dev/null; }
  local out=${CP[0]:-} to=${CP[1]:-}
  [[ -n $out && -n $to ]] || return 0 # it is over already, and bash took its pipes back
  { printf 'Content-Length: %d\r\n\r\n%s' "${#ask}" "$ask" >&"$to"; } 2>/dev/null
  at=$((SECONDS + SIGNIN_ASK))
  for _ in {1..20}; do # a notification may come before the answer
    n=0
    while (( SECONDS < at )) && IFS= read -r -t "$SIGNIN_ASK" -u "$out" h 2>/dev/null; do
      h=${h%$'\r'}
      [[ -n $h ]] || break
      [[ $h =~ ^[Cc]ontent-[Ll]ength:\ *([0-9]{1,6})$ ]] && n=${BASH_REMATCH[1]}
    done
    (( n > 0 )) || break
    IFS= read -r -N "$n" -t "$SIGNIN_ASK" -u "$out" body 2>/dev/null || break
    jq -e '.id == 1' <<<"$body" >/dev/null 2>&1 || continue
    # Its answer, whatever it is: an error is no status, and nothing more comes.
    jq -c '.result | objects | select(.isAuthenticated | type == "boolean")' <<<"$body" 2>/dev/null
    break
  done
  [[ -z ${CP_PID:-} ]] || kill "$CP_PID" 2>/dev/null
}
signin_row_copilot() {
  local said
  command -v "$COPILOT" >/dev/null 2>&1 || { signin_row copilot copilot missing; return; }
  said=$(signin_copilot_said)
  [[ -n $said ]] || { signin_row copilot copilot unknown; return; }
  jq -c '{key: "copilot", tool: "copilot"} + (
    if .isAuthenticated | not then {state: "out"}
    elif .authType == "user" then {state: "in"}
    elif .authType == "gh-cli" then {state: "in", via: "gh"}
    else {state: "other"} end)' <<<"$said"
}

signin_row_now() { # the row of KEY, asked now
  case $TOOL in
    claude) signin_row_claude "$DIR" ;;
    *) "signin_row_$TOOL" ;;
  esac
}

# Every row as one line of JSON, all asked at once.
signin_rows() {
  local work d i=0
  signin_folder
  work=$SIGNIN_WORK
  while IFS= read -r d; do
    signin_remember "$d"
    signin_row_claude "$d" >"$work/$(printf '%03d' "$i")" &
    i=$((i + 1))
  done < <(signin_dirs)
  signin_row_agy >"$work/900" &
  signin_row_gh >"$work/901" &
  signin_row_copilot >"$work/902" &
  wait
  jq -sc '{v: 1, rows: .}' "$work"/*
}

# Who KEY is signed in as, asked only when the page's own button is clicked.
signin_name() {
  local who=""
  case $TOOL in
    claude) who=$(signin_claude "$DIR" auth status --json | jq -r 'select(.authMethod == "claude.ai") | .email | strings' 2>/dev/null) ;;
    gh) who=$(signin_gh auth status --no-refresh --json hosts 2>/dev/null | jq -r "$SIGNIN_GH_JQ"' | .login | strings' 2>/dev/null) ;;
    copilot) who=$(signin_copilot_said | jq -r '.login | strings' 2>/dev/null) ;;
    agy) fail "Antigravity's CLI does not say which Google account it uses." ;;
  esac
  [[ -n $who && $who != *$'\n'* && ${#who} -le 254 ]] || fail "Its tool did not say who is signed in."
  printf '%s\n' "$who"
}

# --- signing in ---

# KEY's own login command, into CMD.
signin_cmd() {
  local email proto
  case $TOOL in
    claude)
      CMD=("$CLAUDE" auth login --claudeai)
      email=$(jq -r '.oauthAccount.emailAddress | strings' "$(config_json "$DIR")" 2>/dev/null)
      [[ $email =~ ^[^[:space:]@-][^[:space:]@]*@[^[:space:]@]+$ ]] && CMD+=(--email "$email") ;;
    agy) CMD=("$AGY" login) ;;
    gh)
      # The protocol named is the one already set, so gh keeps it and asks nothing.
      proto=$(signin_gh config get git_protocol --host github.com 2>/dev/null)
      [[ $proto == ssh ]] || proto=https
      CMD=("$GH" auth login --hostname github.com --web --git-protocol "$proto" --skip-ssh-key) ;;
    copilot) CMD=("$COPILOT" login --device-code) ;;
  esac
}

# Run CMD in this process, clear of any login in this shell's own variables,
# which the tool would use or keep instead of a new one.
signin_exec() {
  local v
  if [[ $TOOL == agy || $TOOL == copilot ]]; then cd -- "$HOME" && signin_engine "$@"; fi
  for v in $(compgen -e); do
    [[ $v == CLAUDE* || $v == ANTHROPIC* || $v == GH_TOKEN || $v == GITHUB_TOKEN || $v == COPILOT_GITHUB_TOKEN ]] && unset "$v"
  done
  # shellcheck disable=SC2031
  [[ $TOOL != claude || $DIR == "${DEFAULT_CONFIG%/}" ]] || export CLAUDE_CONFIG_DIR=$DIR
  cd -- "$HOME" && exec "$@"
}

# One line of the tool's, or what there is of it (PART): the address or the code
# in it goes to the app, once each, and nothing else does. A page is opened only
# from a whole line, since the read's time limit can cut its address short.
signin_say() { # LINE [PART]
  local s=$1 u
  if [[ $s == *$'\036open '* ]]; then
    u=${s##*$'\036open '}
    [[ -z ${2:-} && $u =~ ^https://[^[:space:][:cntrl:]]+$ ]] && printf 'open\t%s\n' "$u"
    s=${s%%$'\036open '*}
  fi
  while [[ $s =~ $'\e'\[[0-9\;?]*[A-Za-z] ]]; do s=${s/"${BASH_REMATCH[0]}"/}; done
  if [[ $s =~ https://[^][:space:][:cntrl:]\"\'\<\>\)[]+ ]] && [[ ${BASH_REMATCH[0]} != "$SAID_URL" ]]; then
    SAID_URL=${BASH_REMATCH[0]}
    printf 'url\t%s\n' "$SAID_URL"
  fi
  [[ $TOOL == gh || $TOOL == copilot ]] || return 0
  if [[ $s =~ (^|[^A-Z0-9-])([A-Z0-9]{4}-[A-Z0-9]{4})($|[^A-Z0-9-]) ]] && [[ ${BASH_REMATCH[2]} != "$SAID_CODE" ]]; then
    SAID_CODE=${BASH_REMATCH[2]}
    printf 'code\t%s\n' "$SAID_CODE"
  fi
}

# A folder of its own, SIGNIN_WORK, that goes when this ends. The traps come
# first: bash runs one only once the line that makes the folder has its name.
signin_folder() {
  trap signin_end EXIT
  trap 'exit 143' TERM INT HUP
  SIGNIN_WORK=$(mktemp -d) || { SIGNIN_WORK=""; fail "No temporary folder for the sign-in."; }
}

# End the login's processes: its own, and any it left behind. One just started
# has no group of its own yet (setsid makes it), so it is ended by itself too,
# unless it is over (GONE), when its number may be another's.
signin_stop() { # [GONE]
  local _ all
  if [[ ${TOOL_PID:-} == next ]]; then # ended between its start and the line that names it
    TOOL_PID=$!
    [[ $TOOL_PID != "$WATCH_PID" ]] || TOOL_PID=""
  fi
  if [[ -n ${TOOL_PID:-} ]]; then
    all=("-$TOOL_PID")
    [[ -n ${1:-} ]] || all+=("$TOOL_PID")
    if kill -TERM -- "${all[@]}" 2>/dev/null; then
      for _ in {1..20}; do kill -0 -- "${all[@]}" 2>/dev/null || break; sleep 0.1; done
      kill -KILL -- "${all[@]}" 2>/dev/null
    fi
  fi
  TOOL_PID=""
}

# End the sign-in's processes and remove its folder.
signin_end() {
  signin_stop
  [[ -z ${WATCH_PID:-} ]] || kill "$WATCH_PID" 2>/dev/null
  [[ -z ${SIGNIN_WORK:-} ]] || rm -rf -- "${SIGNIN_WORK:?}"
  WATCH_PID="" SIGNIN_WORK=""
}

# Sign KEY in, saying one line at a time:
#   open URL    the tool asked for the browser: the app checks the address and opens it
#   url URL     the tool printed an address
#   code CODE   the one-time code to type on GitHub's page
#   ended       the tool is over, and is asked who came back
#   done WORD   in, other (another account came back), twin (an account another
#               folder has), unchecked (it finished, and the tool could not be
#               asked), failed, cancelled, timeout or missing
# with a tab after the first word. The app ends it by closing its input, so a
# closed app leaves no sign-in waiting.
signin_run() {
  local before last came word="" line="" buf="" until out app rc=1 n
  declare -g SAID_URL="" SAID_CODE="" TOOL_PID="" WATCH_PID="" SIGNIN_WORK=""
  signin_cmd
  command -v "${CMD[0]}" >/dev/null 2>&1 || { printf 'done\tmissing\n'; return; }
  before=$(signin_before) last=$(signin_before_last)
  signin_folder
  if ! mkfifo -m 600 -- "$SIGNIN_WORK/said" || ! mkdir -- "$SIGNIN_WORK/bin"; then fail "No pipe for the sign-in."; fi
  # The tool's browser: it hands the address to the app, which knows the PC's
  # own browser (inside WSL there may be another, or none).
  # shellcheck disable=SC2016 # the $1 is that program's own
  printf '#!/bin/bash\nprintf '"'"'\\036open %%s\\n'"'"' "${1:-}" >%q\n' "$SIGNIN_WORK/said" >"$SIGNIN_WORK/bin/xdg-open"
  chmod 700 -- "$SIGNIN_WORK/bin/xdg-open"
  for n in wslview x-www-browser www-browser sensible-browser; do ln -s xdg-open "$SIGNIN_WORK/bin/$n"; done
  exec {out}<>"$SIGNIN_WORK/said" {app}<&0
  { cat >/dev/null; : >"$SIGNIN_WORK/cancel"; } <&"$app" 2>/dev/null {out}>&- &
  WATCH_PID=$!
  TOOL_PID=next
  (
    export PATH="$SIGNIN_WORK/bin:$PATH" BROWSER="$SIGNIN_WORK/bin/xdg-open" GH_BROWSER="$SIGNIN_WORK/bin/xdg-open"
    signin_exec setsid "${CMD[@]}" </dev/null >"$SIGNIN_WORK/said" 2>&1 {out}>&- {app}<&-
  ) &
  TOOL_PID=$!
  until=$((SECONDS + SIGNIN_FOR))
  while [[ -z $word ]]; do
    if IFS= read -r -t 0.5 -u "$out" line; then signin_say "$buf$line"; buf=""
    elif [[ -n $line ]]; then # a prompt ends in no newline, and a spinner never does
      buf+=$line; (( ${#buf} <= 4096 )) || buf=${buf: -4096}
      signin_say "$buf" part
    fi
    if [[ -e $SIGNIN_WORK/cancel ]]; then word=cancelled
    elif ! kill -0 "$TOOL_PID" 2>/dev/null; then
      wait "$TOOL_PID"; rc=$?
      printf 'ended\t\n' # nothing is left to cancel: the rest is asking the tool who came back
      signin_stop gone # before its last lines are read: a child still printing would never let them end
      while IFS= read -r -t 0.1 -u "$out" line; do signin_say "$line"; done
      word=ended
    elif (( SECONDS >= until )); then word="timeout"; fi
  done
  exec {out}>&-
  signin_end
  if [[ $word == ended ]]; then word=$(signin_result "$rc" "$before" "$last")
  elif [[ $(signin_before) != "$before" ]]; then # the login landed first, and only the tool was ended
    printf 'ended\t\n'
    came=$(signin_result 0 "$before" "$last")
    [[ $came == failed ]] || word=$came
  fi
  printf 'done\t%s\n' "$word"
}

# The account KEY's folder had before a login; empty for a tool that names none.
signin_before() { [[ $TOOL != claude ]] || signin_account "$DIR"; }
# And the one it last had: read before the login, since any check of the rows
# that runs meanwhile puts the new account in its place.
signin_before_last() { [[ $TOOL != claude ]] || signin_last "$DIR"; }

# What a finished login came to, by asking the tool, not by its exit code alone.
signin_result() { # EXIT-CODE ACCOUNT-BEFORE LAST-ACCOUNT
  local state came="" new=""
  [[ $(signin_before) == "$2" ]] || new=1
  [[ $1 == 0 || -n $new ]] || { printf failed; return; }
  state=$(signin_row_now | jq -r .state)
  # Another account in the folder is said even where the tool failed after it, or could not be asked.
  if [[ -n $new || $state == @(in|unknown) ]]; then came=$(signin_came "$2" "$3"); fi
  case $state in
    in) printf '%s' "${came:-in}" ;;
    unknown) printf '%s' "${came:-unchecked}" ;;
    *) printf '%s' "${came:-failed}" ;;
  esac
}

# Whether the account in KEY's folder now is another folder's too, or else is not
# the one it had (or last had, where it was signed out): twin, other or nothing.
signin_came() { # ACCOUNT-BEFORE LAST-ACCOUNT
  local now d was=${1:-$2}
  [[ $TOOL == claude ]] || return 0
  now=$(signin_account "$DIR")
  [[ -n $now ]] || return 0
  while IFS= read -r d; do
    [[ $d != "$DIR" && $(account_of "$d") == "$now" ]] && { printf twin; return; }
  done < <(signin_dirs)
  [[ -z $was || $now == "$was" ]] || printf other
}

# The login itself, in the terminal tab the launcher opened (signin_tab there),
# for a tool that asks for something: typed to the tool, never to klepsydra.
signin_here() {
  local before last
  signin_cmd
  before=$(signin_before) last=$(signin_before_last)
  (signin_exec "${CMD[@]}")
  case $(signin_result "$?" "$before" "$last") in
    in) printf '\nSigned in.' ;;
    other) printf '\nYou signed in to a different account than before. To go back, sign in again with the first one.' ;;
    twin) printf '\nThis account is signed in to Claude Code twice, in two folders. To change that, sign in again with another one.' ;;
    unchecked) printf '\nThe sign-in finished, but who is signed in could not be checked.' ;;
    *) printf '\nThe sign-in did not finish.' ;;
  esac
  printf ' You can close this tab. Press Enter.'
  IFS= read -r _
}

# Sign KEY out with the tool's own command. WHO is the account the page asked
# about (a Claude account's id, a GitHub login, or - where none is known), and no
# other is signed out: another may have come in its place since. agy names none.
signin_out() { # WHO
  local who=$1 left now
  case $TOOL in
    claude)
      now=$(signin_account "$DIR")
      [[ -n $now || $who == - ]] || fail "Could not tell which account is signed in there. Nothing was signed out."
      [[ $now == "${who#-}" ]] || fail "That account is no longer signed in there. Nothing was signed out."
      signin_remember "$DIR"
      signin_claude "$DIR" auth logout >/dev/null ;;
    agy) (cd -- "$HOME" && signin_engine timeout -k 2 "$SIGNIN_ASK" "$AGY" logout </dev/null >/dev/null 2>&1) ;;
    gh)
      [[ $who =~ ^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$ ]] || fail "That is not a GitHub account name."
      # No time limit: gh may renew the login first, and cutting that short can lose it.
      (cd -- "$HOME" && exec "$GH" auth logout --hostname github.com --user "$who" </dev/null >/dev/null 2>&1)
      # gh may hold a second account, which stays: only this one has to be gone.
      left=$(signin_gh auth status --no-refresh --json hosts 2>/dev/null | jq -r --arg who "$who" '
        .hosts | objects | [."github.com" // [] | .[].login] | if index($who) then "still" elif length > 0 then "another" else "none" end' 2>/dev/null)
      case $left in
        none) ;; # its row says so
        another) echo "Signed out. Another GitHub account is still signed in." ;;
        still) fail "Its tool did not sign out." ;;
        *) fail "Could not confirm the sign-out. Check again." ;;
      esac
      return ;;
    copilot) fail "Copilot signs out only inside a session: type /logout there." ;;
  esac
  case $(signin_row_now | jq -r .state) in
    out | other) ;; # its row says so
    unknown) fail "Could not confirm the sign-out. Check again." ;;
    *) fail "Its tool did not sign out." ;;
  esac
}

signin_main "$@"
