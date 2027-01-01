#!/usr/bin/env bash
# accounts.sh (`fleet accounts`): every allowance the fleet routes work on, from
# one reading.
#   fleet accounts [--json]
# One line per source: each config folder in FLEET_ACCOUNTS with its Claude
# account and room (* where a new worker starts; workers prefer the first, the orchestrator
# the last), each other account klepsydra holds a reading of (agy's statusLine),
# Duet's promo credit as its usage page was last read, Copilot's AI credits this month,
# and the API credit of the ant profile FLEET_HEADLESS_PROFILE (ldqis): whether it answers
# a one-token request, with this month's spend against each workspace cap, then the review queue: the free-engine PRs waiting for review against
# FLEET_REVIEW_CAP. A source that cannot be read says `unknown: <why>`. The network sources
# run side by side, each bounded to FLEET_ALLOWANCE_TIMEOUT seconds (10, at most
# 10), and never hold back the Claude and agy lines. --json prints the same as
# one JSON array of records, one per line above, with each window's reset
# (epoch, null when unknown or past) beside its room.
set -u
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
json=0
usage="usage: fleet accounts [--json] | fleet accounts sync [--check] [--headless] [DIR...]"
for a in "$@"; do
  case $a in -h | --help) echo "$usage"; exit 0 ;; esac
done
for a in "$@"; do
  case $a in
    --json) json=1 ;;
    -*) fleet_unknown_opt "$a" "$usage" ;;
    *) err "$usage"; exit 2 ;;
  esac
done
secs=${FLEET_ALLOWANCE_TIMEOUT:-10}
[[ $secs =~ ^[1-9]$|^10$ ]] || secs=10
GH=${FLEET_GH:-gh}
CURL=${FLEET_CURL:-curl}
API=${FLEET_ANTHROPIC_API:-https://api.anthropic.com}
now=${FLEET_NOW:-$(date +%s)}
month=$(date -u -d "@$now" +%Y-%m)
# Both monthly allowances reset at the start of the next month, 00:00 UTC.
reset=$(date -u -d "$month-01 +1 month" +%Y-%m-%dT00:00:00Z)

unknown() { jq -cn --arg s "$1" --arg why "$2" '{source: $s, unknown: $why}'; } # SOURCE WHY
# A command's first line of stderr, for a reason: one line, no token-shaped word.
first_err() { head -n 1 | sed -E 's/(sk-ant-|gh[opsu]_|github_pat_)[A-Za-z0-9_-]+/<redacted>/g; s/([Bb]earer) [^ ]+/\1 <redacted>/g' | cut -c1-160; }

# Copilot.
# research(2026-11): Copilot moved every plan from premium requests to AI
# credits on 2026-06-01 (github.blog changelog 2026-04-27, "premium request units
# will be replaced by GitHub AI Credits"); only annual Pro and Pro+ plans kept
# requests. GET /users/{username}/settings/billing/ai_credit/usage
# (docs.github.com/en/rest/billing/usage) reports a month's credits per model:
# grossQuantity used, discountQuantity inside the plan, netAmount billed in USD.
# /premium_request/usage answers an empty list for ajbarea from June 2026 on
# (live, 11-30; March had requests), so it is read only when the credits are
# empty, for a plan still on requests. Neither reports the plan's size.
# Allowances reset on the 1st, 00:00 UTC
# (docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing).
# research(2026-12, #849, #894): the room, from the first of these that holds:
# 1. a refusal: a Copilot run refused with "exceeded your monthly quota" marked
#    it spent until the 1st (lib.sh spent_until): no room, whatever a reading says;
# 2. FLEET_COPILOT_ALLOWANCE (credits a month) less the billing API's credits used;
# 3. GET /copilot_internal/user's quota_snapshots.premium_interactions
#    (percent_remaining, entitlement, credits_used, quota_reset_date_utc): an
#    undocumented internal API, read only as this fallback. It answers without
#    spending a credit (live 12-20: 0% of 200, reset 2027-01-01). The documented
#    source with those fields, the Copilot SDK's account.getQuota
#    (docs.github.com/en/copilot/how-tos/copilot-sdk/features/usage-and-billing),
#    needs a Copilot CLI runtime started for each read, so it is not used.
# None of them: the room is unknown, and keepalive reads unknown as no room.
copilot() {
  local user out why="" y=${month%-*} m=$((10#${month#*-})) kind=ai_credit usage=null internal=null spent="" ip
  local allow=${FLEET_COPILOT_ALLOWANCE:-}
  local half=$(( (secs - 3) / 2 > 0 ? (secs - 3) / 2 : 1 ))
  command -v "$GH" >/dev/null 2>&1 || { unknown copilot "gh not found"; return; }
  user=${FLEET_GITHUB_USER:-$(timeout 2 "$GH" config get -h github.com user 2>/dev/null)}
  [[ $user =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]] || { unknown copilot "no GitHub user: gh auth login"; return; }
  [[ $allow =~ ^[1-9][0-9]{0,6}$ ]] || allow=null
  # The fallback reads beside the billing API, in the same budget.
  timeout "$half" "$GH" api /copilot_internal/user >"$tmp/copilot-internal.json" 2>/dev/null &
  ip=$!
  # One month's usage of KIND into out, else the reason into why.
  gh_usage() { # KIND
    local rc=0 err
    out=$(timeout "$half" "$GH" api "/users/$user/settings/billing/$1/usage?year=$y&month=$m" 2>"$tmp/copilot.err") || rc=$?
    if (( rc == 124 )); then why="no answer from GitHub in time"; return 1; fi
    if (( rc )); then err=$(first_err <"$tmp/copilot.err"); why="GitHub's $1 usage API answered: ${err:-exit $rc}"; return 1; fi
    jq -e '.usageItems | type == "array"' <<<"$out" >/dev/null 2>&1 || { why="GitHub's $1 usage API answered no usageItems"; return 1; }
  }
  if gh_usage ai_credit; then
    # No credits this month: a plan still on requests shows them; any miss there
    # keeps the credits' answer, zero.
    if [[ $(jq '.usageItems | length' <<<"$out") == 0 ]]; then
      local credits=$out
      if gh_usage premium_request && [[ $(jq '.usageItems | length' <<<"$out") != 0 ]]; then kind=premium_request
      else out=$credits; fi
    fi
    usage=$(jq -c 'def r2: . * 100 | round / 100;
      {used: (.usageItems | map(.grossQuantity // 0) | add // 0 | r2),
       in_plan: (.usageItems | map(.discountQuantity // 0) | add // 0 | r2),
       billed_usd: (.usageItems | map(.netAmount // 0) | add // 0 | r2)}' <<<"$out")
  fi
  wait "$ip" 2>/dev/null
  # The fallback cut to what it says of the month's credits; a time is epoch seconds.
  # Each field is its own or null: one missing field never drops the rest. A
  # time is "2027-01-01", "...T00:00:00.000Z" or, live once, "...T23:06:45.458-08:00".
  internal=$(jq -c 'def t: strings
      | (capture("^(?<d>[0-9]{4}-[0-9]{2}-[0-9]{2})$") | .d + "T00:00:00Z" | fromdateiso8601)
        // (capture("^(?<d>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(\\.[0-9]+)?(?<z>Z|(?<s>[+-])(?<h>[0-9]{2}):(?<m>[0-9]{2}))$")
            | (.d + "Z" | fromdateiso8601)
              - (if .z == "Z" then 0 else ((.h | tonumber) * 3600 + (.m | tonumber) * 60) * (if .s == "+" then 1 else -1 end) end));
    .quota_snapshots.premium_interactions as $q | select($q | type == "object")
    | {pct: (($q.percent_remaining | numbers | [0, ([100, .] | min)] | max) // null), unlimited: ($q.unlimited == true),
       entitlement: (($q.entitlement | numbers | select(. > 0)) // null), used: (($q.credits_used | numbers) // null),
       reset: (((.quota_reset_date_utc // .quota_reset_date) | t) // null), at: (($q.timestamp_utc | t) // null)}
    | select(.pct != null or .unlimited)' "$tmp/copilot-internal.json" 2>/dev/null | head -n 1)
  [[ -n $internal ]] || internal=null
  spent=$(spent_until copilot "$now") || spent=""
  # Nothing read and no refusal on record: unknown, with the billing API's reason.
  if [[ $usage == null && $internal == null && -z $spent ]]; then unknown copilot "$why"; return; fi
  # The allowance counts AI credits: premium requests get no room from it.
  jq -cn --arg user "$user" --arg month "$month" --arg reset "$reset" --arg kind "$kind" --argjson allow "$allow" \
    --argjson usage "$usage" --argjson q "$internal" --arg spent "$spent" --arg why "$why" --argjson now "$now" '
    def iso: todate;
    (if $kind == "ai_credit" then $allow else null end) as $allow
    | ($spent | split(" ")) as $sp
    | {source: "copilot", user: $user, month: $month,
       unit: (if $kind == "ai_credit" then "AI credits" else "premium requests" end),
       used: ($usage.used // $q.used), in_plan: $usage.in_plan, billed_usd: $usage.billed_usd}
    + (if $usage == null then {usage_unknown: $why} else {} end)
    + if $spent != "" then
        {allowance: ($allow // $q.entitlement), room_pct: 0, room_source: "refusal", observed_at: $now,
         spent: {since: ($sp[1] | tonumber), by: $sp[2]},
         resets_at: ($sp[0] | tonumber | iso)}
      elif $allow != null and $usage != null then
        {allowance: $allow, room_pct: ([0, 100 - ($usage.used * 100 / $allow)] | max | floor), room_source: "allowance",
         observed_at: $now, resets_at: $reset}
      elif $q != null and $kind == "ai_credit" then
        {allowance: $q.entitlement, room_pct: (if $q.unlimited then 100 else ([0, $q.pct] | max | floor) end),
         room_source: "copilot_internal", observed_at: ($q.at // $now),
         resets_at: (if ($q.reset // 0) > $now then $q.reset | iso else $reset end)}
      else
        {allowance: null, room_pct: null, room_source: null, resets_at: $reset,
         unknown_allowance: (if $kind != "ai_credit" then "FLEET_COPILOT_ALLOWANCE counts AI credits, not premium requests"
           else "GitHub reports use, not the plan'"'"'s size (set FLEET_COPILOT_ALLOWANCE)" end)}
      end'
}

# Whether the API credit answers: one token of the small model on FLEET_HEADLESS_PROFILE,
# the only reading there is (#648: under $0.001; "credit balance is too low" with none
# left). Asked at most once an hour (and when a limit ends), whatever the answer and however many runs there are
# (ant itself tries an overloaded API twice more). ok or empty is kept in api-credit.json,
# where `fleet route` reads it; any other answer (no network, an overload) is unknown, and
# only that it was asked, and why it failed, is kept (api-credit.asked).
CREDIT=$FLEET_STATE/api-credit.json
credit_probe() (
  asked=${CREDIT%.json}.asked
  wait=$((secs > 3 ? secs - 2 : 1)) # inside the budget, so the spend still shows; once the lock is had, the other run has asked
  # A kept answer that still stands: of the last hour, not from the future, its reset ahead.
  # shellcheck disable=SC2016 # jq's own $now
  hour='def hour: . > $now - 3600 and . <= $now + 300;'
  kept() {
    jq -ce --argjson now "$now" "$hour"' select((.observed_at | hour) and (.state | IN("ok", "empty")) and (.resets_at == null or .resets_at > $now))' "$CREDIT" 2>/dev/null
  }
  keep() { # FILE JSON
    if { printf '%s\n' "$2" >"$1.$BASHPID"; } 2>/dev/null && mv -fT -- "$1.$BASHPID" "$1" 2>/dev/null; then return; fi
    rm -f -- "$1.$BASHPID"; return 1
  }
  unknown_for() { # WHY, on one line with no token in it; kept with the time
    jq -cn --arg w "$(first_err <<<"$1")" '{unknown: (if $w == "" then "ant failed" else $w end)}'
  }
  kept && exit
  command -v "${FLEET_ANT:-ant}" >/dev/null 2>&1 || { unknown_for "ant not found"; exit; }
  no_state="the state folder cannot be written" # then nothing would stop the next run from asking too
  { exec 9>"${CREDIT%.json}.lock"; } 2>/dev/null || { unknown_for "$no_state"; exit; }
  flock -w "$wait" 9 || { unknown_for "another run is asking"; exit; }
  kept && exit
  jq -ce --argjson now "$now" "$hour"' select(.asked_at | hour) | {unknown}' "$asked" 2>/dev/null && exit
  ask() { jq -c --argjson at "$now" '. + {asked_at: $at}' <<<"$1"; }
  keep "$asked" "$(ask "$(unknown_for "the last request was cut off")")" || { unknown_for "$no_state"; exit; }
  unsets=() rc=0 until=null
  credential_unsets unsets
  e=$(timeout "$wait" env "${unsets[@]}" "${FLEET_ANT:-ant}" --profile "$FLEET_HEADLESS_PROFILE" messages create \
    --model claude-haiku-5-5 --max-tokens 1 --message '{role: user, content: hi}' 2>&1 </dev/null 9>&-) || rc=$? # its reason is on stdout
  if ((rc == 0)); then state=ok
  elif [[ ${e,,} == *"credit balance is too low"* ]]; then state=empty
  elif [[ $e =~ $CREDIT_RE ]]; then state=empty until=$(credit_reset "$e" "$now") until=${until%% *}; ((until > now)) || until=null # an end that has passed says nothing
  else
    if ((rc == 124)); then why="no answer in time"
    else why=$(grep -m1 '"message"' <<<"$e" | sed -E 's/^.*"message": *"([^"]*)".*/\1/' | grep .) || why=$e; fi
    e=$(unknown_for "$why")
    keep "$asked" "$(ask "$e")"
    printf '%s\n' "$e"
    exit
  fi
  e=$(jq -cn --arg s "$state" --argjson at "$now" --argjson u "$until" '{state: $s, observed_at: $at, resets_at: $u}')
  keep "$CREDIT" "$e" && rm -f -- "${asked:?}"
  printf '%s\n' "$e"
)
# The credit's answer beside what the Admin API says of the spend.
api() {
  local p
  credit_probe >"$tmp/probe.json" 2>/dev/null &
  p=$!
  api_credit >"$tmp/spend.json" 2>/dev/null
  wait "$p"
  jq -c --slurpfile p "$tmp/probe.json" '. + {answers: ($p[0] // {unknown: "its reader failed"})}' "$tmp/spend.json"
}

# The API credit of org FLEET_HEADLESS_PROFILE.
# research(2026-11): no Admin API endpoint returns the prepaid credit balance or
# its expiry (github.com/anthropics/claude-code/issues/111609, open 11-22), and
# the cost report's amount is "before any credits are applied"
# (platform.claude.com/docs/en/api/admin/cost_report/retrieve), so the balance
# reads unknown. This month's spend is GET /v1/organizations/cost_report
# (daily buckets, at most 31 a page, amount in cents as a decimal string,
# workspace_id null for the default workspace); the workspaces' names are GET
# /v1/organizations/workspaces; their caps are GET /v1/organizations/spend_limits
# (beta spend-limit-reads-2026-09-26, amount in cents, scope workspace,
# organization or usage_tier; platform.claude.com/docs/en/api/beta/organization/spend_limits),
# an early access preview for Console organizations. Each needs the login's
# org:admin scope (`ant auth login --admin`, ant 2.9.0); without it the cost
# report answers 403 "Authentication method not allowed" (live, 11-30).
api_credit() {
  local -a unsets=()
  local st org tok ws_rc=0 cost_rc=0 lim_rc=0 q
  local need="needs ant auth login --admin --profile $FLEET_HEADLESS_PROFILE"
  local balance="no Admin API endpoint returns the credit balance or its expiry; the Console's Billing page shows them"
  credential_unsets unsets
  command -v "${FLEET_ANT:-ant}" >/dev/null 2>&1 || { unknown api "ant not found; $need"; return; }
  # The status names the login's scope and organization. It also prints part
  # of the token, so only those two lines are kept.
  st=$(timeout 2 env "${unsets[@]}" "${FLEET_ANT:-ant}" --profile "$FLEET_HEADLESS_PROFILE" auth status 2>/dev/null) ||
    { [[ $? == 124 ]] && { unknown api "ant auth status gave no answer in 2 s"; return; }; }
  st=$(grep -E '^ *(scope|organization): ' <<<"$st")
  org=$(sed -nE 's/^ *organization: *([^(]*[^ (]).*/\1/p' <<<"$st" | head -n 1)
  org=${org:-$FLEET_HEADLESS_PROFILE}
  # A record whose spend is unknown for WHY.
  no_spend() { jq -cn --arg org "$org" --arg b "$balance" --arg w "$1" '{source: "api", org: $org, credit: {unknown: $b}, spend: {unknown: $w}}'; }
  grep -qE '^ *scope:.*[ :]org:admin( |$)' <<<"$st" || { no_spend "$need"; return; }
  tok=$(timeout 2 env "${unsets[@]}" "${FLEET_ANT:-ant}" --profile "$FLEET_HEADLESS_PROFILE" \
    auth print-credentials --access-token 2>/dev/null) && [[ -n $tok ]] || { no_spend "ant gave no token; $need"; return; }
  # One GET with the token on stdin, never on the command line.
  get() { # PATH OUT [BETA]
    printf 'Authorization: Bearer %s\n' "$tok" |
      timeout "$t" "$CURL" -sS -m "$t" -H @- -H 'anthropic-version: 2026-10-21' \
        ${3:+-H "anthropic-beta: $3"} -o "$2" -w '%{http_code}' -- "$API$1" 2>"$2.err"
  }
  # What is left of the budget after the two ant calls, less a second of slack.
  local t=$(( secs > 6 ? secs - 5 : 1 ))
  q="starting_at=$month-01T00:00:00Z&bucket_width=1d&limit=31&group_by%5B%5D=workspace_id"
  get "/v1/organizations/cost_report?$q" "$tmp/cost" >"$tmp/cost.code" & local p1=$!
  get "/v1/organizations/workspaces?limit=100&include_archived=true" "$tmp/ws" >"$tmp/ws.code" & local p2=$!
  get "/v1/organizations/spend_limits?limit=1000" "$tmp/lim" spend-limit-reads-2026-09-26 >"$tmp/lim.code" & local p3=$!
  wait "$p1" || cost_rc=$?; wait "$p2" || ws_rc=$?; wait "$p3" || lim_rc=$?
  unset tok
  # An answer as JSON into NAME.ans, or the reason it is none: {"unknown": WHY}.
  answer() { # NAME RC WHAT
    local code
    code=$(cat "$tmp/$1.code" 2>/dev/null)
    if [[ $code == 200 ]] && jq -e 'type == "object"' "$tmp/$1" >/dev/null 2>&1; then cat "$tmp/$1"
    elif (( $2 == 124 || $2 == 28 )); then jq -cn --arg w "no answer for $3 in $t s" '{unknown: $w}'
    elif [[ $code == 000 || -z $code ]]; then
      local e
      e=$(first_err <"$tmp/$1.err" 2>/dev/null)
      jq -cn --arg w "$3: no answer (curl exit $2${e:+: $e})" '{unknown: $w}'
    else
      jq -cn --arg w "$3: HTTP ${code:-none}" --arg m "$(jq -r '.error.message // empty' "$tmp/$1" 2>/dev/null | first_err)" \
        '{unknown: ($w + (if $m == "" then "" else ", " + $m end))}'
    fi
  }
  # The answers go to jq as files: a month of daily rows can pass the 128 KiB
  # a single argument may take.
  answer cost "$cost_rc" "the cost report" >"$tmp/cost.ans"
  answer ws "$ws_rc" "the workspace list" >"$tmp/ws.ans"
  answer lim "$lim_rc" "the spend limits" >"$tmp/lim.ans"
  jq -cn --arg org "$org" --arg b "$balance" --arg month "$month" --arg reset "$reset" \
    --slurpfile cost "$tmp/cost.ans" --slurpfile ws "$tmp/ws.ans" --slurpfile lim "$tmp/lim.ans" '
    $cost[0] as $cost | $ws[0] as $ws | $lim[0] as $lim |
    def usd: tonumber? // 0 | round / 100;
    def name($id): if $id == null then "Default" else (($ws.data // []) | map(select(.id == $id)) | first | .name) // $id end;
    # The first monthly cap of a scope that matches F, in dollars; null with none.
    def cap(f): if $lim.unknown then null else
        [($lim.data // [])[] | select(f and .period == "monthly" and .amount != null and .is_enabled != false)]
        | first | if . == null then null else .amount | usd end end;
    {source: "api", org: $org, credit: {unknown: $b}}
    + if $cost.unknown then {spend: {unknown: $cost.unknown}} else
        ([$cost.data[]?.results[]? | {id: .workspace_id, c: (.amount | tonumber? // 0)}]
         | group_by(.id) | map({id: .[0].id, c: (map(.c) | add)})) as $rows
        # Every live workspace, spent or not, and every one with spend; the default first.
        | ([null] + (($ws.data // []) | map(select(.archived_at == null) | .id)) + ($rows | map(.id))
           | unique | sort_by(. != null, name(.))) as $ids
        | {spend: ({month: $month, resets_at: $reset, partial: ($cost.has_more == true),
            workspaces: [$ids[] as $id | {id: $id, name: name($id),
              spent_usd: ([$rows[] | select(.id == $id) | .c] | add // 0 | usd),
              cap_usd: cap(.scope.type == "workspace" and .scope.workspace_id == $id)}],
            org_cap_usd: cap(.scope.type == "organization"),
            tier_cap_usd: cap(.scope.type == "usage_tier")}
          + (if $lim.unknown then {unknown_caps: $lim.unknown} else {} end)
          + (if $ws.unknown then {unknown_names: $ws.unknown} else {} end))}
      end'
}

# The review queue: free-engine PRs waiting for review, the cap, the
# oldest; review_queue.py reads GitHub once per FLEET_REVIEW_CAP_TTL (cached).
review() {
  local out rc=0
  out=$(FLEET_REVIEW_CAP_TIMEOUT=$(( secs > 2 ? secs - 1 : 1 )) python3 -I "$here/review_queue.py" cap 2>/dev/null) || rc=$?
  if (( rc == 0 || rc == 3 )) && jq -e '.count | numbers' >/dev/null 2>&1 <<<"$out"; then
    jq -c '{source: "review", count, cap, refuse,
      oldest: (.prs[0] | if . == null then null else {pr: "\(.repo)#\(.number)", age_days} end)}' <<<"$out"
  else
    unknown review "$(jq -r '.error // empty' <<<"$out" 2>/dev/null | first_err | grep . || echo "review_queue.py exit $rc")"
  fi
}

# Stop PID and every process under it: a reader that outlived its own timeout.
# Each is frozen before its children are listed, so none forks one unlisted,
# and the call returns once all are gone: SIGKILL lands asynchronously.
kill_tree() { # PID...
  local p c st left=() i
  for p in "$@"; do
    kill -STOP "$p" 2>/dev/null || continue
    left+=("$p")
    for c in $(pgrep -P "$p" 2>/dev/null); do kill_tree "$c"; done
    kill -KILL "$p" 2>/dev/null
  done
  # Up to a second for each to exit; a zombie has exited.
  for (( i = 0; i < 50 && ${#left[@]}; i++ )); do
    p=${left[0]}
    if st=$(ps -o stat= -p "$p" 2>/dev/null) && [[ $st != Z* ]]; then sleep 0.02; else left=("${left[@]:1}"); fi
  done
}

tmp=$(mktemp -d)
cop="" apid="" rvid=""
trap 'rm -rf -- "$tmp"' EXIT
# A caller that stops this command stops its readers too.
for sig in HUP INT TERM; do
  # shellcheck disable=SC2064 # the signal's name, fixed now
  trap "kill_tree \$cop \$apid \$rvid 2>/dev/null; exit \$(( 128 + \$(kill -l $sig) ))" "$sig"
done
usec() { echo "${EPOCHREALTIME/./}"; }
deadline=$(( $(usec) + secs * 1000000 ))
# The network sources start first and run while the local ones are read.
copilot >"$tmp/copilot.json" 2>/dev/null &
cop=$!
api >"$tmp/api.json" 2>/dev/null &
apid=$!
review >"$tmp/review.json" 2>/dev/null &
rvid=$!

# Claude: each config folder, then every other account with a reading (agy).
best=$(best_account "$now")
for dir in $FLEET_ACCOUNTS; do
  if login_expired "$dir"; then
    jq -cn --arg dir "$dir" --arg hint "$(login_cmd "$dir")" '{source: "claude", dir: $dir, logged_in: false, login_expired: true, hint: $hint}'
  elif id=$(account_of "$dir"); then
    read -r five seven five_at seven_at <<<"$(room_resets "$id" "$now")"
    jq -cn --arg dir "$dir" --arg id "$id" --arg label "$(account_label "$id")" --arg five "$five" --arg seven "$seven" \
      --arg five_at "$five_at" --arg seven_at "$seven_at" \
      --argjson best "$([[ $dir == "$best" ]] && echo true || echo false)" \
      --argjson workers "$([[ $dir == "${FLEET_ACCOUNTS%% *}" ]] && echo true || echo false)" \
      --argjson heph "$([[ $dir == "${FLEET_HEPH_ACCOUNTS%% *}" ]] && echo true || echo false)" \
      '{source: "claude", dir: $dir, account: $id, label: $label, five_hour_room: ($five | tonumber? // $five),
        weekly_room: ($seven | tonumber? // $seven), best: $best, workers_prefer: $workers, heph_prefers: $heph,
        five_hour_resets_at: ($five_at | tonumber? // null), weekly_resets_at: ($seven_at | tonumber? // null)}'
  else
    jq -cn --arg dir "$dir" --arg hint "$(login_cmd "$dir")" '{source: "claude", dir: $dir, logged_in: false, hint: $hint}'
  fi
done >"$tmp/local.jsonl"
for acct_dir in "$KLEPSYDRA_DIR"/accounts/*; do
  [[ -d $acct_dir ]] || continue
  acct=$(basename "$acct_dir")
  skip=0
  for dir in $FLEET_ACCOUNTS; do
    if id=$(account_id_of "$dir") && [[ $id == "$acct" ]]; then skip=1; break; fi
  done
  (( skip )) && continue
  # Copilot's reading is the one this command writes from its own line below.
  [[ $acct == copilot-* ]] && continue
  f=$(reading_of "$acct") || continue
  jq -c --arg acct "$acct" --arg label "$(account_label "$acct")" --argjson now "$now" '
    def room(w): if w == null or (w.resets_at // 0) <= $now then 100 else 100 - (w.used_percentage // 0) end;
    {source: "reading", account: $acct, label: $label,
     windows: (.windows // {} | with_entries(.value = (room(.value) | floor))),
     resets_at: (.windows // {} | with_entries(.value = (if (.value.resets_at // 0) > $now then (.value.resets_at | floor) else null end)))}
    | select(.windows != {})' "$f" 2>/dev/null
done >>"$tmp/local.jsonl"

# Duet's promo credit: the rows `fleet route` reads, with their age.
python3 -I "$here/duet_credit.py" "$FLEET_STATE/duet-credit.tsv" "$now" 86400 2>/dev/null |
  jq -Rc 'split("\t") | {source: "duet", name: .[0], text: .[1], room: (.[2] == "1")}' >>"$tmp/local.jsonl"

# The text, one line per record, as each source reads.
# shellcheck disable=SC2016 # jq's own $ and \(), not the shell's
TEXT_JQ='
def usd: tostring | if test("\\.") then (split(".") | .[0] + "." + (.[1] + "00")[0:2]) else . + ".00" end | "$" + .;
def when: .[0:10] + " " + .[11:16] + " UTC";
if .source == "claude" and .login_expired == true then "  \(.dir): login expired (\(.hint))"
elif .source == "claude" and .logged_in == false then "  \(.dir): not logged in (\(.hint))"
elif .source == "claude" then
  "\(if .best then "*" else " " end) \(.dir): \(.label), five-hour room \(.five_hour_room)%, weekly room \(.weekly_room)%\(if .workers_prefer then " (workers prefer)" else "" end)\(if .heph_prefers then " (the orchestrator prefers)" else "" end)"
elif .source == "reading" then
  "  \(.account): \(.label), \(.windows | to_entries | map("\(.key) room \(.value)%") | join(", "))"
elif .source == "duet" then "  \(.name): \(.text)"
elif .source == "copilot" and .unknown then "  copilot: unknown: \(.unknown)"
elif .source == "copilot" then
  "  copilot (\(.user)): "
  + (if .in_plan != null then "\(.used) \(.unit) used in \(.month), \(.in_plan) inside the plan, \(.billed_usd | usd) billed"
     elif .used != null then "\(.used) \(.unit) used in \(.month) (billing unread: \(.usage_unknown))"
     else "use unknown (\(.usage_unknown))" end) + "; "
  + (if .room_source == "refusal" then
       "spent: a run was refused with \"exceeded your monthly quota\" at \(.spent.since | todate | when) (\(.spent.by)), so no room until the reset"
     elif .room_pct == null then "allowance unknown: \(.unknown_allowance)"
     else "room \(.room_pct)%\(if .allowance != null then " of \(.allowance)" else "" end)"
       + (if .room_source == "copilot_internal" then " (GitHub'"'"'s undocumented copilot_internal API, read \(.observed_at | todate | when))" else "" end) end)
  + "; resets \(.resets_at | when)"
elif .source == "api" and .unknown then "  API credit: unknown: \(.unknown)"
elif .source == "api" then
  "  API credit (\(.org)): "
  + (.answers | if .state == "ok" then "answers a one-token request (\(.observed_at | todate | when))"
      elif .state == "empty" then "empty\(if .resets_at then " until " + (.resets_at | todate | when) else "" end): a one-token request was refused (\(.observed_at | todate | when))"
      else "unknown: \(.unknown)" end)
  + "; balance unknown: \(.credit.unknown)\n"
  + if .spend.unknown then "  API spend (\(.org)): unknown: \(.spend.unknown)" else
    "  API spend (\(.org)) in \(.spend.month)\(if .spend.partial then " (first 31 days only)" else "" end): "
    + ((.spend.unknown_caps != null) as $cu | .spend.workspaces | map("\(.name) \(.spent_usd | usd)"
        + (if .cap_usd != null then " of \(.cap_usd | usd) cap" elif $cu then "" else " (no cap)" end)) | join(", "))
    + (if .spend.org_cap_usd != null then "; org cap \(.spend.org_cap_usd | usd)" else "" end)
    + (if .spend.tier_cap_usd != null then "; tier cap \(.spend.tier_cap_usd | usd)" else "" end)
    + (if .spend.unknown_caps then "; caps unknown: \(.spend.unknown_caps)" else "" end)
    + "; resets \(.spend.resets_at | when)"
  end
elif .source == "review" and .unknown then "  review queue: unknown: \(.unknown)"
elif .source == "review" then
  "  review queue: \(.count) free-engine PRs wait for review, cap \(.cap)"
  + (if .oldest then ", oldest \(.oldest.pr) (\(.oldest.age_days)d)" else "" end)
  + (if .refuse then "; new free-engine PR jobs are refused" else "" end)
else empty end'

if (( ! json )); then
  # The local lines print now, before any network answer.
  jq -r "$TEXT_JQ" "$tmp/local.jsonl"
fi
# One deadline for all three, secs after they started: a source still running at
# it is stopped and reads unknown.
late=""
for s in copilot:$cop api:$apid review:$rvid; do
  p=${s#*:}
  while kill -0 "$p" 2>/dev/null && (( $(usec) < deadline )); do sleep 0.1; done
  # bash reports a killed job on stderr as soon as it reaps it.
  if kill -0 "$p" 2>/dev/null; then late+=" ${s%%:*}"; kill_tree "$p" 2>/dev/null; fi
  wait "$p" 2>/dev/null
done
for s in copilot api review; do
  if [[ " $late " == *" $s "* ]]; then unknown "$s" "no reading within $secs s" >"$tmp/$s.json"
  elif ! jq -e 'type == "object"' "$tmp/$s.json" >/dev/null 2>&1 || [[ $(wc -l <"$tmp/$s.json") != 1 ]]; then
    unknown "$s" "its reader failed (a bug in fleet/accounts.sh)" >"$tmp/$s.json"
  fi
  cat "$tmp/$s.json" >>"$tmp/net.jsonl"
done
# Copilot's room as a gauge reading in the app data dir (#849), the shape a
# statusLine reading has: the strip's Copilot chip reads it there. Each run
# (keepalive's pass, every 10 min) writes it afresh; an unknown room writes
# nothing, so the last one ages and the strip shows it stale.
COPILOT_READING=${FLEET_COPILOT_READING:-$KLEPSYDRA_DIR/accounts/copilot-primary/fleet-accounts.json}
if [[ -d $KLEPSYDRA_DIR/accounts ]] && r=$(jq -ce 'select(.source == "copilot" and (.room_pct | type) == "number")
    | {account: "copilot-primary", label: "GitHub Copilot", harness: "copilot", session: "fleet-accounts",
       written_at: .observed_at, observed_at: .observed_at, source: .room_source, allowance,
       windows: {ai_credits: {used_percentage: (100 - .room_pct), resets_at: (.resets_at | fromdateiso8601)}}}' "$tmp/copilot.json" 2>/dev/null); then
  mkdir -p -- "${COPILOT_READING%/*}" && printf '%s\n' "$r" >"$COPILOT_READING.$$" && mv -f -- "$COPILOT_READING.$$" "$COPILOT_READING"
fi
if (( json )); then
  cat "$tmp/local.jsonl" "$tmp/net.jsonl" | jq -s .
else
  jq -r "$TEXT_JQ" "$tmp/net.jsonl"
fi
