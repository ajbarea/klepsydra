#!/usr/bin/env bash
# klepsydra-guards.sh agy|copilot [--managed DIR]: the guards on a tool call of Antigravity or
# Copilot CLI, as its PreToolUse hook (klepsydra-agy.json, klepsydra-copilot.json).
#
# The engine's call goes to phylax's adapter (techne: plugins/phylax/hooks/engine_guard.sh), which
# puts it in Claude Code's form, runs phylax's guards with the options saved in Claude Code, and
# then the fleet guard, by the entry Claude Code's managed settings hold for it. So a call gets
# the verdict, and the reason, it gets in Claude Code. The copy of phylax is the one Claude Code
# has installed, looked up on each call: an update there reaches every engine at once.
#
# The fleet guard's entry stays in root's folder. --managed names another one for the tests: an
# argument, since a session could set a variable.
# With neither phylax nor the fleet guard installed there is nothing to run, and the call goes on.
# With one of them there and no adapter to run it, or no way to tell, the call is refused.
set -u
engine=${1:-} managed=/etc/claude-code/managed-settings.d
[[ ${2:-} == --managed && -n ${3:-} ]] && managed=$3
fleet=$managed/50-fleet-guard.json

deny() { # WHY, with no quote or backslash: the refusal in the engine's own form
  local why="klepsydra-guards: $1, so no guard could check this call; it was not run."
  if [[ $engine == copilot ]]; then
    printf '{"permissionDecision": "deny", "permissionDecisionReason": "%s"}\n' "$why"
  else
    printf '{"decision": "deny", "reason": "%s"}\n' "$why"
  fi
  exit 0
}
[[ $engine == agy || $engine == copilot ]] || deny "the hook names no engine this file knows"

there() { # FILE WHAT: whether FILE is there; the call is refused when that cannot be seen
  local why
  [[ ! -e $1 ]] || return 0
  # In C, for these words: translated, a file that is only absent would refuse. No test can see it without a translation.
  why=$(LC_ALL=C; { : <"$1"; } 2>&1)
  [[ $why == *": No such file or directory" ]] || deny "$2"
  return 1
}
unread="Claude Code's list of plugins cannot be read (mend its installed_plugins.json)"

phylax="" found=0
folders=("${HOME:-}/.claude")
[[ ${CLAUDE_CONFIG_DIR:-} != /* ]] || folders+=("$CLAUDE_CONFIG_DIR")
for folder in "${folders[@]}"; do # the first list that names phylax
  plugins=$folder/plugins/installed_plugins.json
  [[ -z $phylax ]] || break
  there "$plugins" "$unread" || continue
  command -v jq >/dev/null 2>&1 || deny "jq is not installed (install jq)"
  # One object, as Claude Code writes it. The user's own install before one of a single project.
  phylax=$(jq -rs 'if length == 1 and (.[0] | type) == "object" then .[0] else error end | [.plugins // {} | to_entries[] | select(.key | startswith("phylax@")) | .value[]]
    | sort_by(.scope != "user") | .[0] | if . then .installPath // "" | if . == "" then "nowhere" else . end else "" end' "$plugins" 2>/dev/null) || deny "$unread"
done
[[ -z $phylax ]] || found=1
has_fleet=0
if there "$fleet" "the fleet guard's settings cannot be read (mend the managed settings folder)"; then has_fleet=1 found=1; fi
if (( !found )); then echo '{}'; exit 0; fi
[[ -n $phylax ]] || deny "phylax is not installed in Claude Code (claude plugin install phylax@techne)"
adapter=$phylax/hooks/engine_guard.sh
[[ $phylax == /* && -r $adapter ]] || deny "the phylax Claude Code has cannot check another engine's calls (claude plugin update phylax@techne)"
if ((has_fleet)); then set -- "$engine" "$fleet"; else set -- "$engine"; fi
exec sh "$adapter" "$@"
