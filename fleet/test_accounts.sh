#!/usr/bin/env bash
# Tests for `fleet accounts`: every allowance from one command, against
# stub gh, ant and curl that serve responses saved in fleet/fixtures (GitHub's
# and the 403 saved live; the Admin API's 200s shaped after its docs, with
# no org:admin login to save them from). Starts no tmux server and touches no
# network, so it runs without the heavy lock.
# Run: bash fleet/test_accounts.sh
set -uo pipefail
# The stub curl reads its headers from stdin; no case may wait on a terminal's.
exec </dev/null
unset KERYX_VOICE ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_PROFILE FLEET_COPILOT_ALLOWANCE FLEET_GITHUB_USER FLEET_NOW

here=$(cd "$(dirname "$0")" && pwd)
fx=$here/fixtures
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
cleanup() { keep_logs; rm -rf -- "${work:?}"; }
trap cleanup EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE

mkdir -p "$work/bin" "$work/state" "$work/rec" "$work/home" "$work/cfg-a" "$work/cfg-b" "$work/kd/accounts"
export HOME="$work/home" FLEET_STATE="$work/state" FLEET_SOCK="acct-test-$$" KLEPSYDRA_DIR="$work/kd"
export FLEET_DEFAULT_CONFIG="$work/cfg-a" FLEET_DEFAULT_JSON="$work/cfg-a.json" FLEET_ACCOUNTS="$work/cfg-a $work/cfg-b"
export FLEET_HEADLESS_CONFIG="$work/no-api" FLEET_LIVE_CONF=0 FLEET_VOICES=0
# Never AJ's briefing: an expired login writes a needs-you line (#836).
export FLEET_BRIEFING="$work/briefing" FLEET_NEEDS_YOU="$work/briefing/needs-you.md" FLEET_LOG="$work/fleet.log"
unset NEEDS_YOU
export FLEET_GH="$work/bin/gh" FLEET_ANT="$work/bin/ant" FLEET_CURL="$work/bin/curl" REC="$work/rec" FX="$fx"
# 2026-11-30 12:00 UTC: the fixtures' month.
export FLEET_NOW=1796040000
# The review queue: one sister, read fresh every time.
export FLEET_TECHNE_TOML="$work/techne.toml" FLEET_REVIEW_CAP_TTL=0
printf 'github_user = "ajbarea"\n[[sisters]]\nname = "one"\nstatus = "active"\n' >"$FLEET_TECHNE_TOML"
# graphql N: a reply with N open agy PRs in sister one, PR k opened k days ago
# (by the clock: review_queue.py ages PRs against now, not FLEET_NOW).
graphql() {
  jq -cn --argjson n "$1" '{data: {r0: {nameWithOwner: "ajbarea/one", pullRequests: {pageInfo: {hasNextPage: false},
    nodes: [range(1; $n + 1) | {number: ., title: "pr", url: "u", isDraft: false, author: {login: "ajbarea"},
      createdAt: (now - . * 86400 | todate), labels: {nodes: [{name: "engine:agy"}]}}]}}}}' >"$REC/graphql.json"
}

# gh: `config get` names the user; `api PATH` serves the fixture for PATH as
# $REC/gh-mode says (ok; empty: no AI credits this month; 404; hang; garbage;
# stubborn: a hang no TERM ends; stopper: one that has $REC/stop-pid stopped).
# A stand-in that hangs and is waited out, not cut off, says so in
# $REC/outlived: the cases check that, never how long a loaded machine took.
# shellcheck disable=SC2016 # the stand-ins expand it
export HANG='hang() { sleep 30; echo "${0##*/}" >>"$REC/outlived"; }'
outlived() { cat "$REC/outlived" 2>/dev/null || echo none; rm -f -- "$REC/outlived"; }
# A timeout that notes what it was asked, for a limit no answer shows.
mkdir -p "$work/noted"
# shellcheck disable=SC2016 # the stand-in expands it
printf '#!/usr/bin/env bash\necho "$*" >>"$REC/timeouts"\nexec %q "$@"\n' "$(command -v timeout)" >"$work/noted/timeout"
chmod +x "$work/noted/timeout"
cat >"$work/bin/gh" <<'EOF'
#!/usr/bin/env bash
eval "$HANG"
echo "$*" >>"$REC/gh-calls"
if [[ $1 == config ]]; then [[ -f $REC/gh-nouser ]] || echo ajbarea; exit 0; fi
mode=$(cat "$REC/gh-mode" 2>/dev/null || echo ok)
# The quota fallback (#849) as $REC/gh-internal says: spent (the 12-20 answer),
# room (that answer with 61.5% left), 404, hang; none answers nothing.
if [[ $2 == /copilot_internal/user ]]; then
  case $(cat "$REC/gh-internal" 2>/dev/null) in
    spent) cat "$FX/github-copilot-internal-user-2026-12-20.json" ;;
    room) jq '.quota_snapshots.premium_interactions |= (.percent_remaining = 61.5 | .credits_used = 77)' "$FX/github-copilot-internal-user-2026-12-20.json" ;;
    over) jq '.quota_snapshots.premium_interactions.percent_remaining = 150' "$FX/github-copilot-internal-user-2026-12-20.json" ;;
    # GitHub's own unlimited shape (its chat snapshot, live 12-20): entitlement 0.
    unlimited) jq '.quota_snapshots.premium_interactions |= (.unlimited = true | .entitlement = 0 | .percent_remaining = 100)' "$FX/github-copilot-internal-user-2026-12-20.json" ;;
    # Fields missing, and the offset time GitHub sent once (live 12-19).
    sparse) jq '.quota_snapshots.premium_interactions |= (del(.credits_used) | .percent_remaining = 61.5 | .timestamp_utc = "2026-12-19T23:06:45.458-08:00") | del(.quota_reset_date_utc)' "$FX/github-copilot-internal-user-2026-12-20.json" ;;
    404) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
    hang) hang ;;
  esac
  exit 0
fi
# The review queue's one GraphQL read (#618): $REC/graphql.json, else a failure.
if [[ $2 == graphql ]]; then [[ $mode == ok && -f $REC/graphql.json ]] || { echo 'HTTP 502' >&2; exit 1; }; cat "$REC/graphql.json"; exit 0; fi
case $mode in
  hang) hang ;;
  stubborn) trap '' TERM; hang; exit 0 ;;
  stopper) trap '' TERM; echo $$ >"$REC/gh-hung"; kill -TERM "$(cat "$REC/stop-pid")"; hang; exit 0 ;;
  404) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
  403) echo 'gh: Resource not accessible by integration (HTTP 403) ghp_SECRETSECRET' >&2; exit 1 ;;
  garbage) echo '<html>'; exit 0 ;;
esac
case $2 in
  */ai_credit/usage*)
    if [[ $mode == empty ]]; then jq '.usageItems = []' "$FX/github-ai-credit-usage-2026-11.json"
    else cat "$FX/github-ai-credit-usage-2026-11.json"; fi ;;
  */premium_request/usage*)
    case $(cat "$REC/gh-premium" 2>/dev/null) in
      404) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
      empty) cat "$FX/github-premium-request-usage-2026-11.json" ;;
      *) cat "$FX/github-premium-request-usage-2026-03.json" ;;
    esac ;;
esac
EOF
# ant: the saved status (its token redacted), with org:admin when
# $REC/ant-admin exists; print-credentials hands a token.
cat >"$work/bin/ant" <<'EOF'
#!/usr/bin/env bash
eval "$HANG"
echo "$*" >>"$REC/ant-calls"
if [[ " $* " == *" messages create "* ]]; then
  case $(cat "$REC/ant-credit" 2>/dev/null) in
    ok) echo '{"type":"message","stop_reason":"max_tokens"}'; exit 0 ;;
    empty) echo 'POST "https://api.anthropic.com/v1/messages": 400 Bad Request' >&2; echo '{"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API."}}'; exit 1 ;;
    limit) echo 'POST "https://api.anthropic.com/v1/messages": 400 Bad Request' >&2; printf '{\n  "error": {\n    "message": "You have reached your specified workspace API usage limits. You will regain access on 2026-12-15 at 00:00 UTC."\n  }\n}\n'; exit 1 ;;
    hang) hang ;;
    leak) printf 'panic: bad token sk-ant-oat01-SECRETSECRET Bearer eyJSECRET.x\ngoroutine 1\nmain.go\n' >&2; exit 2 ;;
  esac
  printf 'POST "https://api.anthropic.com/v1/messages": 529\n{\n  "error": {\n    "message": "Overloaded"\n  }\n}\n'; exit 1
fi
if [[ " $* " == *" print-credentials "* ]]; then [[ -f $REC/ant-notoken ]] && exit 1; echo sk-ant-oat01-SECRETSECRET; exit 0; fi
[[ -f $REC/ant-hang ]] && hang
if [[ -f $REC/ant-admin ]]; then sed 's/scope: *user:developer /&org:admin /' "$FX/ant-2.9.0-auth-status-ldqis.txt"
else cat "$FX/ant-2.9.0-auth-status-ldqis.txt"; fi
EOF
# curl: writes the fixture for the URL's path to -o, prints its code (-w); the
# headers on stdin go to $REC/curl-stdin, the argv to $REC/curl-calls.
cat >"$work/bin/curl" <<'EOF'
#!/usr/bin/env bash
eval "$HANG"
echo "$*" >>"$REC/curl-calls"
cat >>"$REC/curl-stdin"
out=/dev/null url=
while (( $# )); do case $1 in -o) out=$2; shift 2 ;; --) url=$2; shift 2 ;; *) shift ;; esac; done
path=${url#*://*/}; path=${path%%\?*}
mode=$(cat "$REC/curl-mode-${path##*/}" 2>/dev/null || echo ok)
case $mode in
  hang) hang ;;
  403) cat "$FX/anthropic-cost-report-403-no-admin.json" >"$out"; printf 403; exit 0 ;;
  refused) echo 'curl: (7) Failed to connect to api.anthropic.com port 443: Connection refused' >&2; printf 000; exit 7 ;;
  big) jq '.data |= [range(31) as $d | {starting_at: "2026-11-01T00:00:00Z", ending_at: "2026-11-02T00:00:00Z",
          results: [range(40) as $w | {amount: "100", currency: "USD", workspace_id: (if $w == 0 then null else "wrkspc_01FLEETTEST0000000000001" end),
          description: "Claude Opus 5.5 Usage - Input Tokens and a long description to make the row wide"}]}]' \
         "$FX/anthropic-cost-report-docs-shape.json" >"$out"; printf 200; exit 0 ;;
esac
case $path in
  v1/organizations/cost_report) cat "$FX/anthropic-cost-report-docs-shape.json" ;;
  v1/organizations/workspaces) cat "$FX/anthropic-workspaces-docs-shape.json" ;;
  v1/organizations/spend_limits) cat "$FX/anthropic-spend-limits-docs-shape.json" ;;
  *) echo '{}' ;;
esac >"$out"
printf 200
EOF
chmod +x "$work/bin/gh" "$work/bin/ant" "$work/bin/curl"

login() { # a|b ID
  local j=$work/cfg-$1/.claude.json
  [[ $1 == a ]] && j=$FLEET_DEFAULT_JSON
  : >"$work/cfg-$1/.credentials.json"
  jq -n --arg u "$2" '{oauthAccount: {accountUuid: $u}}' >"$j"
}
reading() { # ID LABEL FIVE_USED SEVEN_USED
  mkdir -p "$KLEPSYDRA_DIR/accounts/$1"
  jq -n --arg l "$2" --argjson f "$3" --argjson s "$4" --argjson r "$((FLEET_NOW + 3600))" \
    '{label: $l, windows: {five_hour: {used_percentage: $f, resets_at: $r}, seven_day: {used_percentage: $s, resets_at: ($r + 86400)}}}' \
    >"$KLEPSYDRA_DIR/accounts/$1/s.json"
}
login a rit; login b personal
reading rit RIT 100 50; reading personal Personal 57 7; reading agy-primary "Google AI Pro" 0 98
acc() { bash "$here/fleet" accounts "$@" 2>&1; }

echo "fleet accounts: the Claude and agy lines"
out=$(acc)
check "each config folder, its room and who prefers it, as before #588" "$(sed -n 1,2p <<<"$out")" \
"  $work/cfg-a: RIT, five-hour room 0%, weekly room 50% (workers prefer)
* $work/cfg-b: Personal, five-hour room 43%, weekly room 93% (the orchestrator prefers)"
check "agy's windows, comma-separated with no trailing comma (main left one)" "$(sed -n 3p <<<"$out")" \
  "  agy-primary: Google AI Pro, five_hour room 100%, seven_day room 2%"
rm -f "$work/cfg-b/.credentials.json"
check "a folder not logged in says how to log in" "$(acc | grep -c "cfg-b: not logged in (CLAUDE_CONFIG_DIR=$work/cfg-b claude auth login)")" 1
login b personal
# #836: a folder whose login expired (marked by a launch) is no room: it says so, with the command.
bash -c '. "$1/lib.sh"; mark_login_expired "$2"' _ "$here" "$work/cfg-b" 2>/dev/null
out=$(acc)
check "#836: a folder whose login expired says so with the command, is no pick, and its account is no reading line" \
  "$(grep -c "^  $work/cfg-b: login expired (CLAUDE_CONFIG_DIR=$work/cfg-b claude auth login)" <<<"$out") $(grep -c '^\*' <<<"$out") $(grep -c '^  personal:' <<<"$out")" "1 1 0"
check "#836: and --json marks it login_expired, with no room" \
  "$(acc --json | jq -c '.[] | select(.dir == "'"$work/cfg-b"'") | [.login_expired, .logged_in, .five_hour_room]')" "[true,false,null]"
touch -d '+1 min' "$work/cfg-b/.credentials.json"
check "#836: signed in again, it has its room back" "$(acc | grep -c "cfg-b: Personal, five-hour room 43%")" 1

echo "fleet accounts: Copilot from GitHub's AI credit usage (#588)"
rm -f "$REC/gh-calls"; out=$(acc)
check "the month's AI credits, inside the plan and billed, from the 11-30 response" "$(grep copilot <<<"$out")" \
  "  copilot (ajbarea): 200 AI credits used in 2026-11, 200 inside the plan, \$0.00 billed; allowance unknown: GitHub reports use, not the plan's size (set FLEET_COPILOT_ALLOWANCE); resets 2026-12-01 00:00 UTC"
check "it asks for this month's AI credits, for the gh user" "$(grep -c '^api /users/ajbarea/settings/billing/ai_credit/usage?year=2026&month=11$' "$REC/gh-calls")" 1
check "a set allowance gives the room left" "$(FLEET_COPILOT_ALLOWANCE=300 acc | grep -o 'room [0-9]*% of 300')" "room 33% of 300"
check "used past the allowance reads 0%, never negative" "$(FLEET_COPILOT_ALLOWANCE=150 acc | grep -o 'room [-0-9]*% of 150')" "room 0% of 150"
check "an allowance that is no count is ignored" "$(FLEET_COPILOT_ALLOWANCE=-5 acc | grep -c 'allowance unknown')" 1
echo empty >"$REC/gh-mode"
pr=$(jq '.usageItems | map(.grossQuantity) | add * 100 | round / 100' "$fx/github-premium-request-usage-2026-03.json")
check "no AI credits this month: a plan still on premium requests is read" "$(acc | grep -o 'copilot (ajbarea): [0-9.]* premium requests')" "copilot (ajbarea): $pr premium requests"
check "the allowance counts AI credits, so premium requests get no room from it" "$(FLEET_COPILOT_ALLOWANCE=300 acc | grep copilot | grep -o 'premium requests used\|room [0-9]*%\|allowance unknown: .*;')" \
  "premium requests used
allowance unknown: FLEET_COPILOT_ALLOWANCE counts AI credits, not premium requests;"
check "and --json gives no room" "$(FLEET_COPILOT_ALLOWANCE=300 acc --json | jq -c '.[] | select(.source == "copilot") | [.unit, .room_pct, .allowance]')" '["premium requests",null,null]'
echo empty >"$REC/gh-premium"
check "no credits and no requests (a month's first hours): 0 AI credits, not 0 requests" "$(acc | grep -o 'copilot (ajbarea): [0-9.]* [A-Za-z ]* used')" "copilot (ajbarea): 0 AI credits used"
echo 404 >"$REC/gh-premium"
check "a failed fallback keeps the credits' answer" "$(acc | grep -o 'copilot (ajbarea): [0-9.]* [A-Za-z ]* used')" "copilot (ajbarea): 0 AI credits used"
rm -f "$REC/gh-premium"
echo 404 >"$REC/gh-mode"
check "a 404 is reported as GitHub said it" "$(acc | grep copilot)" "  copilot: unknown: GitHub's ai_credit usage API answered: gh: Not Found (HTTP 404)"
echo 403 >"$REC/gh-mode"
out=$(acc)
check "a missing scope too, with no token-shaped word" "$(has "$out" 'HTTP 403') $(has "$out" SECRET)" "yes no"
echo garbage >"$REC/gh-mode"
check "an answer with no usage items is unknown, not zero" "$(acc | grep copilot)" "  copilot: unknown: GitHub's ai_credit usage API answered no usageItems"
rm -f "$REC/gh-mode"; touch "$REC/gh-nouser"
check "no gh login names no user" "$(acc | grep copilot)" "  copilot: unknown: no GitHub user: gh auth login"
check "a user that could be an option is never passed to gh" "$(rm -f "$REC/gh-calls"; FLEET_GITHUB_USER=--paginate acc | grep -c 'no GitHub user'; cat "$REC/gh-calls" 2>/dev/null | grep -c '^api /users')" "1
0"
rm -f "$REC/gh-nouser"
check "gh missing" "$(FLEET_GH="$work/no-gh" acc | grep copilot)" "  copilot: unknown: gh not found"

echo "fleet accounts: Copilot's room from a refusal, its allowance or the quota fallback (#849)"
cr=$KLEPSYDRA_DIR/accounts/copilot-primary
spent() { bash -c '. "$1/lib.sh"; spent_mark copilot "$2" "$3"' _ "$here" "$@"; } # RESET SOURCE
dec1=$(date -u -d 2026-12-01 +%s)
rm -f "$REC/gh-calls"; echo spent >"$REC/gh-internal"; out=$(acc)
check "the fallback's 0% left is no room, of its allowance, named as the undocumented API it is" "$(grep copilot <<<"$out")" \
  "  copilot (ajbarea): 200 AI credits used in 2026-11, 200 inside the plan, \$0.00 billed; room 0% of 200 (GitHub's undocumented copilot_internal API, read 2026-12-20 06:17 UTC); resets 2027-01-01 00:00 UTC"
check "it is read once, beside the billing API" "$(grep -c '^api /copilot_internal/user$' "$REC/gh-calls")" 1
check "and --json carries the room, its source and the reading's time" \
  "$(acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .allowance, .room_source, (.observed_at | todate)]')" '[0,200,"copilot_internal","2026-12-20T06:17:08Z"]'
check "the gauge gets it as a Copilot reading: 100% used, its time and source" \
  "$(jq -c '[.account, .harness, .windows.ai_credits.used_percentage, .windows.ai_credits.resets_at, (.observed_at | todate), .source]' "$cr/fleet-accounts.json")" \
  '["copilot-primary","copilot",100,1798761600,"2026-12-20T06:17:08Z","copilot_internal"]'
check "and it names no one: Settings shows an account name only while its button is held (#1028)" "$(jq -r .label "$cr/fleet-accounts.json") $(grep -c ajbarea "$cr/fleet-accounts.json")" "GitHub Copilot 0"
echo room >"$REC/gh-internal"
check "room left reads as the fallback says, whole percent" "$(acc | grep -o 'room [0-9]*% of [0-9]*')" "room 61% of 200"
check "a documented allowance wins over the fallback" "$(FLEET_COPILOT_ALLOWANCE=300 acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .room_source]')" '[33,"allowance"]'
echo 404 >"$REC/gh-mode"
check "billing unread, the fallback still gives the room and the credits used" "$(acc | grep copilot)" \
  "  copilot (ajbarea): 77 AI credits used in 2026-11 (billing unread: GitHub's ai_credit usage API answered: gh: Not Found (HTTP 404)); room 61% of 200 (GitHub's undocumented copilot_internal API, read 2026-12-20 06:17 UTC); resets 2027-01-01 00:00 UTC"
echo unlimited >"$REC/gh-internal"
check "an unlimited plan (entitlement 0) is full room, no allowance" "$(acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .allowance, .room_source]')" '[100,null,"copilot_internal"]'
echo over >"$REC/gh-internal"
check "a percent past 100 is full room, never more" "$(acc --json | jq -c '.[] | select(.source == "copilot") | .room_pct')" "100"
echo sparse >"$REC/gh-internal"
check "a field missing drops only that field; an offset time and a date-only reset still read" \
  "$(acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .used, (.observed_at | todate), .resets_at]')" '[61,null,"2026-12-20T07:06:45Z","2027-01-01T00:00:00Z"]'
rm -f "$REC/gh-mode"
echo spent >"$REC/gh-internal"
spent "$dec1" delegate
# One value drives what the line shows and what auto skips: the mark's own reset,
# never the quota API's (here 2027-01-01, a month past the mark's 12-01).
check "a refusal shows the reset auto acts on, the mark's, not the quota API's" \
  "$(acc --json | jq -r '.[] | select(.source == "copilot") | [.room_source, .resets_at] | join(" ")') $(bash -c '. "$1/lib.sh"; spent_until copilot "$2" | cut -d" " -f1' _ "$here" "$FLEET_NOW" | xargs -I{} date -u -d @{} +%FT%TZ)" \
  "refusal 2026-12-01T00:00:00Z 2026-12-01T00:00:00Z"
echo room >"$REC/gh-internal"
out=$(FLEET_COPILOT_ALLOWANCE=300 acc)
check "a refusal on record is no room, over the allowance and the fallback, until the reset" "$(grep copilot <<<"$out")" \
  "  copilot (ajbarea): 200 AI credits used in 2026-11, 200 inside the plan, \$0.00 billed; spent: a run was refused with \"exceeded your monthly quota\" at 2026-11-30 12:00 UTC (delegate), so no room until the reset; resets 2026-12-01 00:00 UTC"
check "and the gauge reading says spent, read now, by the refusal" \
  "$(jq -c '[.windows.ai_credits.used_percentage, .observed_at, .source]' "$cr/fleet-accounts.json")" "[100,$FLEET_NOW,\"refusal\"]"
echo 404 >"$REC/gh-mode"; rm -f "$REC/gh-internal"
check "a refusal on record with nothing readable is still no room, never unknown, until the 1st" \
  "$(acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .room_source, .unknown, .resets_at]')" '[0,"refusal",null,"2026-12-01T00:00:00Z"]'
rm -f "$REC/gh-mode"
spent "$FLEET_NOW" delegate
check "a refusal whose reset has passed holds nothing" "$(acc --json | jq -c '.[] | select(.source == "copilot") | [.room_pct, .room_source]')" '[null,null]'
rm -rf -- "${FLEET_STATE:?}/spent"
lib() { bash -c '. "$1/lib.sh"; shift; "$@"' _ "$here" "$@"; } # FN ARG...
spent "$dec1" delegate; acc >/dev/null
check "a cleared mark takes the refusal's gauge reading with it" \
  "$(jq -r .source "$cr/fleet-accounts.json") $(lib spent_clear copilot; [[ -e $cr/fleet-accounts.json ]] && echo kept || echo gone)" "refusal gone"
echo room >"$REC/gh-internal"; acc >/dev/null
check "and keeps a reading another source wrote" "$(lib spent_clear copilot; jq -r .source "$cr/fleet-accounts.json")" "copilot_internal"
check "the refusal is the line's own start; a quote mid-sentence is no refusal" \
  "$(for t in 'You have exceeded your monthly quota (Request ID: x)' ' ● you have exceeded your monthly quota' 'The error says: You have exceeded your monthly quota'; do
      FLEET_SPENT_DIR="$work/sp" lib copilot_refused "$t" test && echo y || echo n; done | paste -sd' ')" "y y n"
rm -rf -- "${work:?}/sp"
# resume-at-reset's account AJ is on is a Claude one: Copilot's reading, rewritten
# on every keepalive pass, and agy's are always newer and never name it.
check "newest_reading reads Claude readings only" \
  "$(touch -d '+1 min' "$cr/fleet-accounts.json"; mkdir -p "$KLEPSYDRA_DIR/accounts/api-ldqis"; : >"$KLEPSYDRA_DIR/accounts/api-ldqis/k.json"
     touch -d '+2 min' "$KLEPSYDRA_DIR/accounts/agy-primary/s.json" "$KLEPSYDRA_DIR/accounts/api-ldqis/k.json"; lib newest_reading | sed "s|$KLEPSYDRA_DIR/||")" "accounts/personal/s.json"
rm -rf -- "${KLEPSYDRA_DIR:?}/accounts/api-ldqis"
rm -f "$cr/fleet-accounts.json" "$REC/gh-internal"
check "an unknown room writes no gauge reading" "$(acc >/dev/null; [[ -e $cr/fleet-accounts.json ]] && echo written || echo none)" none
jq -n '{label: "GitHub Copilot (ajbarea)", observed_at: 1796117502, windows: {ai_credits: {used_percentage: 19.15, resets_at: 1798761600}}}' >"$cr/probe.json"
out=$(acc)
check "an old Copilot reading (the 12-01 probe) is no room line of its own" "$(grep -c 'copilot-primary\|ai_credits room' <<<"$out")" 0
check "nor a record in --json" "$(acc --json | jq '[.[] | select(.account == "copilot-primary")] | length')" 0
rm -f "$cr/probe.json"
echo hang >"$REC/gh-internal"
out=$(FLEET_ALLOWANCE_TIMEOUT=5 acc)
check "a hung fallback is cut off in the billing API's share and the billing still reads" "$(outlived) $(grep -c 'copilot (ajbarea): 200 AI credits used.*allowance unknown' <<<"$out")" "none 1"
rm -f "$REC/gh-internal"

echo "fleet accounts: the API credit answers a one-token request, or does not (#781)"
probe() { # CREDIT: what ant answers; prints the line, the state kept, and the requests sent
  : >"$REC/ant-calls"; echo "$1" >"$REC/ant-credit"
  acc | grep '^  API credit' | cut -d';' -f1
  echo "$(jq -r .state "$FLEET_STATE/api-credit.json" 2>/dev/null || echo none) $(grep -c 'messages create' "$REC/ant-calls")"
}
rm -f -- "$FLEET_STATE"/api-credit.*
check "no answer about the credit: unknown, and nothing is kept" "$(probe overloaded)" "  API credit (LDQIS): unknown: Overloaded
none 1"
check "and it is not asked again within the hour, though it said nothing" "$(probe ok)" "  API credit (LDQIS): unknown: Overloaded
none 0"
rm -f -- "$FLEET_STATE"/api-credit.*
echo ok >"$REC/ant-credit"; : >"$REC/ant-calls"
acc >/dev/null & acc >/dev/null & wait
check "two runs at once send one request" "$(grep -c 'messages create' "$REC/ant-calls")" 1
rm -f -- "$FLEET_STATE"/api-credit.*
exec 8>"$FLEET_STATE/api-credit.lock"; flock 8
check "while another run asks, none is sent, and the wait ends inside the budget" "$(FLEET_ALLOWANCE_TIMEOUT=4 probe ok)" "  API credit (LDQIS): unknown: another run is asking
none 0"
touch "$REC/ant-admin"
check "and the spend still shows meanwhile" "$(FLEET_ALLOWANCE_TIMEOUT=4 acc | grep -c 'API spend (LDQIS) in 2026-11')" 1
rm -f -- "$REC/ant-admin" "$REC/curl-calls" "$REC/curl-stdin"
exec 8>&-
check "a reason shows no token, and one line" "$(probe leak)" "  API credit (LDQIS): unknown: panic: bad token <redacted> Bearer <redacted>
none 1"
rm -f -- "$FLEET_STATE"/api-credit.*
for r in '{"state":"ok","observed_at":1890000000}' '{"state":"ok","observed_at":"x"}' '{"state":"empty","observed_at":1796039000,"resets_at":1796039900}' '{"sta'; do
  echo "$r" >"$FLEET_STATE/api-credit.json"
  check "a kept answer that cannot stand is asked again: $r" "$(probe empty | tail -1)" "empty 1"
  rm -f -- "$FLEET_STATE"/api-credit.*
done
check "it answers" "$(probe ok)" "  API credit (LDQIS): answers a one-token request (2026-11-30 12:00 UTC)
ok 1"
check "a reading within the hour stands, and no request is sent" "$(probe empty)" "  API credit (LDQIS): answers a one-token request (2026-11-30 12:00 UTC)
ok 0"
rm -f -- "$FLEET_STATE"/api-credit.*
check "a balance too low is empty" "$(probe empty)" "  API credit (LDQIS): empty: a one-token request was refused (2026-11-30 12:00 UTC)
empty 1"
rm -f -- "$FLEET_STATE"/api-credit.*
limit_at() { FLEET_NOW=1797293400 probe limit; } # 2026-12-15 00:10 UTC: the end the stub names has just passed
check "a limit past its stated end is empty with no end" "$(limit_at)" "  API credit (LDQIS): empty: a one-token request was refused (2026-12-15 00:10 UTC)
empty 1"
check "and is not asked again on every run" "$(limit_at | tail -1)" "empty 0"
rm -f -- "$FLEET_STATE"/api-credit.*
mkdir "$FLEET_STATE/api-credit.asked"; touch "$FLEET_STATE/api-credit.asked/x"
check "what cannot be kept is not asked" "$(probe ok)" "  API credit (LDQIS): unknown: the state folder cannot be written
none 0"
rm -rf -- "${FLEET_STATE:?}/api-credit.asked"
rm -f -- "$FLEET_STATE"/api-credit.*
mkdir "$FLEET_STATE/api-credit.lock"
check "nor with no lock to take" "$(probe ok)" "  API credit (LDQIS): unknown: the state folder cannot be written
none 0"
rmdir "$FLEET_STATE/api-credit.lock"
check "so is a spend limit, with its end" "$(probe limit)" "  API credit (LDQIS): empty until 2026-12-15 00:00 UTC: a one-token request was refused (2026-11-30 12:00 UTC)
empty 1"
rm -f -- "$FLEET_STATE"/api-credit.*
check "one that hangs is cut off, and the other sources still read" "$(FLEET_ALLOWANCE_TIMEOUT=4 probe hang | tail -1) $(outlived)" "none 1 none"
check "one token of the small model, on the headless profile" "$(grep 'messages create' "$REC/ant-calls" | grep -c -- '--profile ldqis .*--model claude-haiku-5-5 --max-tokens 1 ')" 1
rm -f -- "$REC/ant-credit"

echo "fleet accounts: Duet's credit (#781)"
printf 'account\tused_usd\tweekly_usd\tresets\tday_used_usd\tday_cap_usd\tday_resets\tends\tread_at\tsource\n%b%b' \
  'personal\t100\t500\t2026-12-02T13:00-05:00\t\t\t\t2027-01-08T23:59-08:00\t2026-11-30T05:00:00-05:00\tx\n' \
  'rit\t1\t500\t2026-12-02T13:00-05:00\t5\t75\t2026-12-01T13:00-05:00\t2027-01-08T23:59-08:00\t2026-11-28T05:00:00-05:00\tx\n' >"$FLEET_STATE/duet-credit.tsv"
check "each account's credit, with its age" "$(acc | grep Duet)" "  Duet Personal: \$400 of \$500 (read 2 h ago)
  Duet RIT: unknown (read 2 d ago)"
check "and as records" "$(acc --json | jq -c '[.[] | select(.source == "duet") | [.name, .room]]')" '[["Duet Personal",true],["Duet RIT",false]]'
rm -f -- "$FLEET_STATE/duet-credit.tsv"
check "with no row, Duet is unknown, not gone" "$(acc | grep Duet)" "  Duet: unknown (no reading)"

echo "fleet accounts: the API credit (#588)"
rm -f -- "$FLEET_STATE"/api-credit.*
out=$(acc)
check "without org:admin: the balance has no API, the spend needs an admin login" "$(grep API <<<"$out")" \
"  API credit (LDQIS): unknown: Overloaded; balance unknown: no Admin API endpoint returns the credit balance or its expiry; the Console's Billing page shows them
  API spend (LDQIS): unknown: needs ant auth login --admin --profile ldqis"
check "and no token is asked for or sent" "$(grep -c print-credentials "$REC/ant-calls") $([[ -e $REC/curl-calls ]] && echo sent || echo none)" "0 none"
touch "$REC/ant-admin"
check "the stub's admin status names org:admin" "$("$work/bin/ant" auth status | grep -c 'scope:.* org:admin ')" 1
out=$(acc)
check "with org:admin: each workspace's month against its cap, the default first, the archived one gone" "$(grep 'API spend' <<<"$out")" \
  "  API spend (LDQIS) in 2026-11: Default \$12.35 (no cap), fleet \$3.50 of \$50.00 cap, idle \$0.00 (no cap); org cap \$100.00; tier cap \$500.00; resets 2026-12-01 00:00 UTC"
check "the token goes on stdin only, never on a command line" \
  "$(grep -c SECRETSECRET "$REC/curl-calls") $(grep -c '^Authorization: Bearer sk-ant-oat01-SECRETSECRET$' "$REC/curl-stdin") $(has "$out" SECRET)" "0 3 no"
check "the spend limits are read with their beta header" "$(grep spend_limits "$REC/curl-calls" | grep -c 'anthropic-beta: spend-limit-reads-2026-09-26')" 1
check "the cost report covers the month from its 1st, by workspace" "$(grep -c 'cost_report?starting_at=2026-11-01T00:00:00Z&bucket_width=1d&limit=31&group_by%5B%5D=workspace_id' "$REC/curl-calls")" 1
echo 403 >"$REC/curl-mode-spend_limits"
check "spend limits in early access only: the spend still shows, the caps say why" "$(acc | grep 'API spend')" \
  "  API spend (LDQIS) in 2026-11: Default \$12.35, fleet \$3.50, idle \$0.00; caps unknown: the spend limits: HTTP 403, Authentication method not allowed for this endpoint.; resets 2026-12-01 00:00 UTC"
rm -f "$REC/curl-mode-spend_limits"; echo 403 >"$REC/curl-mode-cost_report"
check "a 403 on the cost report is unknown with the API's words" "$(acc | grep 'API spend')" \
  "  API spend (LDQIS): unknown: the cost report: HTTP 403, Authentication method not allowed for this endpoint."
echo refused >"$REC/curl-mode-cost_report"
check "no connection says curl's reason" "$(acc | grep 'API spend')" \
  "  API spend (LDQIS): unknown: the cost report: no answer (curl exit 7: curl: (7) Failed to connect to api.anthropic.com port 443: Connection refused)"
echo big >"$REC/curl-mode-cost_report"
check "a cost report past 128 KiB still reads (31 days x 40 rows)" "$(( $(FLEET_CURL="$work/bin/curl" bash -c 'echo big >"$REC/curl-mode-cost_report"; "$FLEET_CURL" -o /dev/stdout -- https://x/v1/organizations/cost_report' | wc -c) > 131072 )) $(acc | grep -o 'Default [^,]*, fleet \$[0-9.]*')" "1 Default \$31.00 (no cap), fleet \$1209.00"
rm -f "$REC/curl-mode-cost_report"; touch "$REC/ant-notoken"
check "no token from ant" "$(acc | grep 'API spend')" "  API spend (LDQIS): unknown: ant gave no token; needs ant auth login --admin --profile ldqis"
rm -f "$REC/ant-notoken"
check "ant missing" "$(FLEET_ANT="$work/no-ant" acc | grep 'API credit')" "  API credit: unknown: ant not found; needs ant auth login --admin --profile ldqis"

echo "fleet accounts: slow sources never hold back the rest (#588)"
echo hang >"$REC/gh-mode"; echo hang >"$REC/curl-mode-cost_report"
out=$(FLEET_ALLOWANCE_TIMEOUT=6 acc)
check "two hung sources: neither is waited out" "$(outlived)" none
check "the Claude and agy lines still print" "$(grep -c 'room' <<<"$out" | awk '{print ($1 >= 3)}')" 1
check "the hung sources read unknown" "$(grep copilot <<<"$out") | $(grep 'API spend' <<<"$out")" \
  "  copilot: unknown: no answer from GitHub in time |   API spend (LDQIS): unknown: no answer for the cost report in 1 s"
rm -f "$REC/curl-mode-cost_report" "$REC/gh-mode"; touch "$REC/ant-hang"
# ant's own 2 s cut-off, with the 10 s deadline far from it: at 3 s the two
# raced, and a loaded runner lost the 1 s between them.
rm -f "$REC/timeouts"
out=$(PATH="$work/noted:$PATH" FLEET_ALLOWANCE_TIMEOUT=10 acc)
check "a hung ant status is cut off at 2 s, not at the deadline, and says so" "$(outlived) $(grep 'API credit' <<<"$out")" "none   API credit: unknown: ant auth status gave no answer in 2 s"
check "and 2 s is what it was given" "$(grep ' auth status$' "$REC/timeouts" | cut -d' ' -f1)" 2
rm -f "$REC/ant-hang"
echo stubborn >"$REC/gh-mode"
# Beside a run with a 10 s deadline, so the load slows both: the 3 s one ends first,
# though it starts 2 s later (were the two deadlines the same, it would end last).
( FLEET_ALLOWANCE_TIMEOUT=10 acc >"$work/ten.out"; : >"$work/ten.over" ) & ten=$!
sleep 2
out=$(FLEET_ALLOWANCE_TIMEOUT=3 acc)
order=first; [[ -e $work/ten.over ]] && order="not first"
wait "$ten"
check "a gh that outlives its own timeout is stopped at the deadline" "$(outlived) $(grep copilot <<<"$out")" "none   copilot: unknown: no reading within 3 s"
check "and a shorter deadline ends sooner" "$order $(grep copilot "$work/ten.out")" "first   copilot: unknown: no reading within 10 s"
check "and nothing of it is left running" "$(pgrep -f "$work/bin/gh api" | wc -l)" 0
# The hung gh sends the stop itself, so the run cannot have ended before it; and
# with the user named, no answer has to come in time for that gh to start.
echo stopper >"$REC/gh-mode"
( echo "$BASHPID" >"$REC/stop-pid"; exec env FLEET_GITHUB_USER=ajbarea bash "$here/fleet" accounts >/dev/null 2>&1 ) & k=$!
wait "$k"; rc=$?
check "a caller that stops it stops its readers too" \
  "$([[ -s $REC/gh-hung ]] && echo "stopped under a hung gh" || echo "no gh ever hung, so nothing was tested"): $rc $(pgrep -f "$work/bin/gh api" | wc -l)" "stopped under a hung gh: 143 0"
for p in $(pgrep -f "$work/bin/gh api"); do kill -KILL "$p" 2>/dev/null; done # none, unless that failed
rm -f "$REC/gh-mode" "$REC/stop-pid" "$REC/gh-hung"
touch "$REC/ant-admin"; echo hang >"$REC/curl-mode-cost_report"
check "a timeout past 10 s is held to 10, the cost report's share 5" "$(FLEET_ALLOWANCE_TIMEOUT=60 acc | grep -o 'no answer for the cost report in [0-9]* s')" "no answer for the cost report in 5 s"
rm -f "$REC/curl-mode-cost_report"

echo "fleet accounts: the review queue (#618)"
graphql 3
check "under the cap: the count, the cap and the oldest PR" "$(acc | grep 'review queue' | sed -E 's/\(([0-9]+)\.[0-9]d\)/(\1d)/')" "  review queue: 3 free-engine PRs wait for review, cap 10, oldest one#3 (3d)"
graphql 11
check "at or over the cap it says new free-engine PR jobs are refused" "$(acc | grep -c 'review queue: 11 free-engine PRs wait for review, cap 10, oldest one#11 .*; new free-engine PR jobs are refused$')" 1
check "and --json carries the numbers" "$(acc --json | jq -c '.[] | select(.source == "review") | [.count, .cap, .refuse, .oldest.pr]')" '[11,10,true,"one#11"]'
rm -f "$REC/graphql.json"
check "GitHub unreadable: unknown, with why" "$(acc | grep 'review queue')" "  review queue: unknown: GitHub cannot be read: gh exit 1: HTTP 502"
check "no sister list: unknown, with why" "$(FLEET_TECHNE_TOML=$work/none acc | grep -c 'review queue: unknown: cannot read the sister list')" 1

echo "fleet accounts --json (#588)"
j=$(acc --json)
check "one array, a record per line of the text" "$(jq -r 'map(.source) | join(" ")' <<<"$j")" "claude claude reading duet copilot api review"
check "numbers stay numbers" "$(jq -c '[.[0].five_hour_room, .[2].windows.seven_day, .[4].used, .[5].spend.workspaces[1].cap_usd]' <<<"$j")" "[0,2,200,50]"
check "an unknown source is a record with its reason" "$(echo 404 >"$REC/gh-mode"; acc --json | jq -r '.[] | select(.source == "copilot") | .unknown')" \
  "GitHub's ai_credit usage API answered: gh: Not Found (HTTP 404)"
rm -f "$REC/gh-mode"
usage="usage: fleet accounts [--json] | fleet accounts sync [--check] [--headless] [DIR...]"
check "an unknown flag is refused, named, with the usage" "$(acc --bogus; echo "rc $?")" "error: unknown option: --bogus
error: $usage
rc 2"
check "an unknown flag after --json is refused too" "$(acc --json --bogus >/dev/null; echo "rc $?")" "rc 2"
check "a stray argument is refused" "$(acc extra; echo "rc $?")" "error: $usage
rc 2"
check "--help prints the usage and exits 0" "$(acc --help; echo "rc $?")" "$usage
rc 0"

echo "fleet route"
rt=$work/route-kd agy=$work/route-kd/accounts/agy-primary/s.json cop=$work/route-kd/accounts/copilot-primary/fleet-accounts.json
mkdir -p "${agy%/*}" "${cop%/*}" "$rt/accounts/id-a" "$rt/accounts/id-b" "$work/r-a" "$work/r-b"
route() { FLEET_PS="${FLEET_PS:-true}" KLEPSYDRA_DIR=$rt FLEET_ACCOUNTS="$work/r-a $work/r-b" FLEET_SPENT_DIR="$work/r-spent" bash "$here/fleet" route "$@" 2>&1; }
reading() { # FILE LABEL FIVE-USED WEEK-USED
  jq -cn --arg l "$2" --argjson f "$3" --argjson w "$4" --argjson at "$((FLEET_NOW + 3600))" \
    '{label: $l, observed_at: ($at - 3600), windows: {five_hour: {used_percentage: $f, resets_at: $at}, seven_day: {used_percentage: $w, resets_at: $at}}}' >"$1"
}
credits() { jq -cn --argjson u "$1" --argjson at "$((FLEET_NOW - $2))" '{observed_at: $at, windows: {ai_credits: {used_percentage: $u}}}' >"$cop"; } # USED AGE
for x in a b; do
  touch "$work/r-$x/.credentials.json"
  jq -n --arg i "id-$x" '{oauthAccount: {accountUuid: $i}}' >"$work/r-$x/.claude.json"
done
reading "$rt/accounts/id-a/s.json" "RIT" 0 100
reading "$rt/accounts/id-b/s.json" "Personal" 12 17
check "nothing read of the free engines: both unknown, neither picked" "$(route research)" "Personal
Duet unknown (no reading); agy unknown (no reading); Copilot unknown (no reading within the hour); LDQIS unknown (no reading); RIT 5h 100%, week 0% (read 0 min ago); Personal 5h 88%, week 83% (read 0 min ago)"
echo '{"label": "Google", "windows": {"five_h' >"$agy"
check "nor is a reading of agy that is cut off" "$(route research | tr '\n' '|' | cut -d';' -f1,2)" "Personal|Duet unknown (no reading); agy unknown (no reading)"
jq -cn --argjson at "$((FLEET_NOW + 3600))" '{label: "Google", observed_at: 1, windows: {seven_day: {used_percentage: 5, resets_at: $at}}}' >"$agy"
check "nor is one with a window missing" "$(route research | tr '\n' '|' | cut -d';' -f1,2)" "Personal|Duet unknown (no reading); agy unknown (no reading)"
# agy's own shape once its week is spent: the five-hour window is gone (agy-primary, 12-28).
spent_week() { jq -cn --argjson at "$((FLEET_NOW + $1))" '{label: "Google", observed_at: ($at - 9000), windows: {seven_day: {used_percentage: 100, resets_at: $at}}}' >"$agy"; } # RESETS-IN
spent_week 600
check "a spent week, whose reading holds no five hours, is no room" "$(route code | tr '\n' '|' | cut -d';' -f1)" "Personal|agy 5h 100%, week 0%, about 0 jobs (read 2 h ago)"
spent_week -600
check "and is full again once it has reset" "$(route code | tr '\n' '|' | cut -d';' -f1)" "agy|agy 5h 100%, week 100%, about 9 jobs (read 2 h ago)"
jq -cn '{label: "Google", observed_at: 1890000000, windows: ({used_percentage: 5, resets_at: 1890000000} | {five_hour: ., seven_day: .})}' >"$agy"
check "nor is one from the future" "$(route code | head -1)" "Personal"
mkdir -p "$work/r-spent"; reading "$agy" "Google" 53 83; echo "$((FLEET_NOW + 86400)) $FLEET_NOW delegate" >"$work/r-spent/agy"
check "nor agy after a refusal, which names its reset" "$(route research | tr '\n' '|' | cut -d';' -f1,2)" "Personal|Duet unknown (no reading); agy spent until Dec 1"
rm -f -- "$work/r-spent/agy"
credits 20 60
check "agy with room goes first" "$(route code)" "agy
agy 5h 47%, week 17%, about 1 job (read 0 min ago); Copilot month 80% (read 1 min ago); LDQIS unknown (no reading); RIT 5h 100%, week 0% (read 0 min ago); Personal 5h 88%, week 83% (read 0 min ago)"
check "--json says it is free" "$(route research --json | jq -c '[.pick, .free, (.rooms | contains("; agy 5h 47%"))]')" '["agy",true,true]'
reading "$agy" "Google" 95 10
check "agy's five hours all but gone: Copilot" "$(route research | head -1)" "Copilot"
reading "$agy" "Google" 10 97
check "agy's week in its reserve: Copilot" "$(route research | head -1)" "Copilot"
credits 20 7200
check "an old Copilot reading is no room" "$(route research --json | jq -c '[.pick, .free]')" '["Personal",false]'
credits 100 60
check "nor are spent credits" "$(route research | head -1)" "Personal"
credits 20 60; echo "$((FLEET_NOW + 86400)) $FLEET_NOW delegate" >"$work/r-spent/copilot"
check "nor a reading after a refusal, which names its reset" "$(route research | tr '\n' '|' | cut -d';' -f2,3)" " agy 5h 90%, week 3%, about 0 jobs (read 0 min ago); Copilot spent until Dec 1"
reading "$rt/accounts/id-b/s.json" "Personal" 99 17
mv "$rt/accounts/id-b/s.json" "$work/r-b.json"
check "a Claude account with no reading is not picked" "$(route research | tr '\n' '|' | sed 's/.*; //; s/^/none? /') $(route research | head -1)" "none? id-b unknown (no reading)| none has room"
for r in '{"label":"P","windows":{"five_h' '{"label":"P"}' '{"label":"P","windows":{}}' \
  '{"label":"P","observed_at":1796039000,"windows":{"five_hour":{"used_percentage":"99"},"seven_day":{"used_percentage":1}}}' \
  '{"label":"P","observed_at":1890000000,"windows":{"five_hour":{"used_percentage":1},"seven_day":{"used_percentage":1}}}'; do
  echo "$r" >"$rt/accounts/id-b/s.json"
  check "nor one whose reading holds no window: $r" "$(route research | head -1)" "none has room"
done
mv "$work/r-b.json" "$rt/accounts/id-b/s.json"
check "no room anywhere: no pick" "$(route draft --json | jq -c '[.pick, .free]') $(route draft | head -1)" '[null,false] none has room'
check "no KIND, an unknown one and an unknown flag are refused" "$(for a in "" chores "code --x"; do read -ra w <<<"$a"; route "${w[@]}" >/dev/null; printf '%s ' $?; done)" "2 2 2 "

echo "fleet route: Duet, the API credit, jobs and ages (#781)"
rm -rf -- "${work:?}/r-spent"
reading "$agy" "Google" 53 83; credits 20 60
duet() { # PERSONAL-USED RESETS READ-AT [DAY-USED]
  { printf 'account\tused_usd\tweekly_usd\tresets\tday_used_usd\tday_cap_usd\tday_resets\tends\tread_at\tsource\n'
    printf 'personal\t%s\t500\t%s\t%s\t%s\t%s\t2027-01-08T23:59-08:00\t%s\tx\n' "$1" "$2" "${4:-}" "${4:+75}" "${4:+2026-12-01T13:00-05:00}" "$3"
  } >"$FLEET_STATE/duet-credit.tsv"
}
credit() { jq -cn --arg s "$1" --argjson at "$((FLEET_NOW - $2))" '{state: $s, observed_at: $at}' >"$FLEET_STATE/api-credit.json"; } # STATE AGE
part() { route "$1" --json | jq -r '.rooms' | tr ';' '\n' | sed 's/^ //' | grep "^$2"; } # KIND POOL
duet 100.40 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00
check "Duet with a reading of today goes first for research" "$(route research --json | jq -c '[.pick, .free]') $(part research Duet)" "[\"Duet Personal\",true] Duet Personal \$399 of \$500 (read 2 h ago)"
check "it is never picked for code or CI" "$(route code | head -1) $(route ci | head -1)" "agy agy"
check "and the way to hand it work is named" "$(route research --json | jq -r .how)" 'a request in the Google Doc "Duet requests (Personal)"'
duet 100 2026-12-02T13:00-05:00 2026-11-29T06:59:00-05:00
check "a reading older than a day is unknown" "$(route research | head -1) $(part research Duet)" "agy Duet Personal unknown (read 1 d ago)"
duet 499.99 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00
check "a spent week is no room" "$(route research | head -1)" "agy"
duet 499.99 2026-11-30T06:00-05:00 2026-11-30T05:00:00-05:00
check "until it has reset since" "$(route research | head -1)" "Duet Personal"
duet 10 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00 75
check "a spent day is no room either" "$(route research | head -1)" "agy"
duet -100 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00
check "less than nothing used is no reading" "$(part research Duet)" "Duet Personal unknown (its row cannot be read)"
for d in '75\t75\t2026-11-29T13:00-05:00' '\t75\t2026-12-01T13:00-05:00'; do
  { printf '\xef\xbb\xbfaccount\tused_usd\tweekly_usd\tresets\tday_used_usd\tday_cap_usd\tday_resets\tends\tread_at\tsource\n'
    printf 'rit\t1\t500\t2026-12-02T13:00-05:00\t%b\t2027-01-08T23:59-08:00\t2026-11-30T05:00:00-05:00\tx\n' "$d"; } >"$FLEET_STATE/duet-credit.tsv"
  check "nor is a day nobody updated: $d" "$(part research Duet)" "Duet RIT unknown (its row cannot be read)"
done
duet x 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00
check "a row that cannot be read is unknown" "$(part research Duet)" "Duet Personal unknown (its row cannot be read)"
duet 100 2026-12-02T13:00-05:00 2027-11-30T05:00:00-05:00
check "a reading from the future is unknown" "$(route research | head -1) $(part research Duet)" "agy Duet Personal unknown (read in the future)"
duet nan 2026-12-02T13:00-05:00 2026-11-30T05:00:00-05:00
printf 'rit\t1\t500\t2026-12-02T13:00-05:00\t\t\t\t2027-01-08T23:59-08:00\t2026-11-30T05:00:00-05:00\tx\n' >>"$FLEET_STATE/duet-credit.tsv"
check "one bad row leaves the other" "$(part research Duet | paste -sd,)" "Duet Personal unknown (its row cannot be read),Duet RIT \$499 of \$500 (read 2 h ago)"
duet 400 2026-11-29T13:00-05:00 2026-11-30T05:00:00-05:00
check "a reset older than the reading is a row nobody updated" "$(part research Duet)" "Duet Personal unknown (its row cannot be read)"
sed -i 1q -- "$FLEET_STATE/duet-credit.tsv"
check "a file with no row is no reading" "$(part research Duet)" "Duet unknown (no reading)"
FLEET_NOW=1799500000 duet 10 2027-01-11T13:00-05:00 2027-01-09T12:00:00-05:00
check "once the credit has ended there is no such pool" "$(FLEET_NOW=1799500000 part research Duet || echo none)" "none"
rm -f -- "$FLEET_STATE/duet-credit.tsv"
check "with no file, Duet is unknown" "$(part research Duet)" "Duet unknown (no reading)"

check "agy's room in jobs of the measured size, and its age" "$(part code agy)" "agy 5h 47%, week 17%, about 1 job (read 0 min ago)"
check "one job fits, two do not" "$(route code --jobs 1 | head -1) $(route code --jobs 2 | head -1)" "agy Copilot"
reading "$agy" "Google" 53 20
check "the five hours bound it too" "$(part code agy)" "agy 5h 47%, week 80%, about 3 jobs (read 0 min ago)"
check "--jobs wants a number" "$(for a in 0 x ""; do route code --jobs $a >/dev/null; printf '%s ' $?; done)" "2 2 2 "
rm -f -- "$FLEET_STATE"/api-credit.*
reading "$agy" "Google" 95 10; credits 100 60; credit ok 600; reading "$rt/accounts/id-b/s.json" "Personal" 12 17
check "the API credit that answers comes after them" "$(route research --json | jq -c '[.pick, .free, .how]') $(part research LDQIS)" \
  '["LDQIS",true,"fleet headless NAME BRIEF"] LDQIS answers (read 10 min ago)'
credit empty 600
check "an empty one is no room" "$(route research | head -1) $(part research LDQIS)" "Personal LDQIS empty (read 10 min ago)"
credit ok 600; mkdir -p "$FLEET_STATE/headless"
jq -cn --argjson n "$FLEET_NOW" '{state: "empty", observed_at: ($n - 90000), resets_at: ($n + 86400)}' >"$FLEET_STATE/api-credit.json"
check "a spend limit holds to its end, however old the answer" "$(part research LDQIS)" "LDQIS at its spend limit until Dec 1"
credit ok 600
jq -cn --argjson n "$FLEET_NOW" '{state: "empty", observed_at: ($n - 600), resets_at: ($n - 60)}' >"$FLEET_STATE/api-credit.json"
check "one whose end has passed is unknown" "$(part research LDQIS)" "LDQIS unknown (its limit has ended)"
echo "{\"unknown\":\"no credentials\",\"asked_at\":$((FLEET_NOW - 60))}" >"$FLEET_STATE/api-credit.asked"
credit ok 7200; check "an answer older than a request that failed is unknown" "$(part research LDQIS)" "LDQIS unknown (the last request failed)"
rm -f -- "$FLEET_STATE/api-credit.asked"
credit odd 600; check "so is a state nobody writes" "$(part research LDQIS)" "LDQIS unknown (no reading)"
credit ok 600
limit_hit() { jq -cn --argjson n "$FLEET_NOW" --argjson s "$1" '{name: "j", result: "credit-exhausted", started_at: ($n - $s - 60 | todate), ended_at: ($n - $s | todate), credit_reset: ($n + 86400 | todate), credit_reset_known: true}' >"$FLEET_STATE/headless/ledger.jsonl"; }
limit_hit 900; check "an answer since a headless job hit the spend limit stands" "$(route research | head -1)" "LDQIS"
limit_hit 60
check "nor one whose spend limit a headless job hit since" "$(route research | head -1) $(part research LDQIS)" "Personal LDQIS at its spend limit until Dec 1"
rm -f -- "$FLEET_STATE/headless/ledger.jsonl"
credit ok -7200
check "nor is an answer from the future" "$(route research | head -1) $(part research LDQIS)" "Personal LDQIS unknown (read in the future)"
credits 20 -7200
check "nor a Copilot reading from there" "$(part research Copilot)" "Copilot unknown (no reading within the hour)"
credits 100 60
credit ok 90000
check "nor is an old answer" "$(route research | head -1) $(part research LDQIS)" "Personal LDQIS unknown (read 1 d ago)"
printf '#!/bin/sh\necho "  12 agy\n  13 agy\n  14 bash"\n' >"$work/bin/ps-stub"; chmod +x "$work/bin/ps-stub"
check "what runs on an engine is counted" "$(FLEET_PS="$work/bin/ps-stub" part code agy)" "agy 5h 5%, week 90%, about 0 jobs, 2 running (read 0 min ago)"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
