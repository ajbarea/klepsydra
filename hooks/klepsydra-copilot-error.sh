#!/usr/bin/env bash
# klepsydra-copilot-error.sh: Copilot CLI's errorOccurred hook (#849). A model
# call refused because the month's AI credits are gone marks Copilot spent
# until the 1st, 00:00 UTC, for every Copilot run: a worker's, a delegate
# lane's, AJ's own. Copilot CLI 1.0.121 sends, live 12-20:
#   {"errorContext":"model_call","error":{"message":"{\"code\":\"quota_exceeded\",
#    ...\"message\":\"You have exceeded your monthly quota\"}",...},...}
# (docs.github.com/en/copilot/reference/hooks-reference: errorContext is
# model_call, tool_execution, system or user_input; the VS Code shape spells it
# error_context; the SDK's page gives error as a plain string.) Only a model
# call counts: a tool's output that quotes the words is no refusal.
# The mark is fleet/lib.sh's spent_mark line, "RESET MARKED_AT SOURCE" in
# $FLEET_STATE/spent/copilot (FLEET_SPENT_DIR). Copilot reads no output.
set -u
payload=$(head -c 65536)
# Nearly every call ends here, with no process started.
[[ ${payload,,} == *"exceeded your monthly quota"* ]] || exit 0
msg=$(jq -r 'select(((.errorContext // .error_context) // "model_call") == "model_call")
  | .error | if type == "object" then (.message // "") else (. // "") end | tostring' <<<"$payload" 2>/dev/null)
[[ ${msg,,} == *"exceeded your monthly quota"* ]] || exit 0
now=$(date +%s)
reset=$(date -u -d "$(date -u -d "@$now" +%Y-%m-01) +1 month" +%s) || exit 0
dir=${FLEET_SPENT_DIR:-${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator}/spent}
mkdir -p -- "$dir" 2>/dev/null || exit 0
printf '%s %s %s\n' "$reset" "$now" copilot-hook >"$dir/copilot.$$" 2>/dev/null && mv -f -- "$dir/copilot.$$" "$dir/copilot"
exit 0
