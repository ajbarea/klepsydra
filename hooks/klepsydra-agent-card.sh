#!/usr/bin/env bash
# klepsydra-agent-card.sh: Claude Code SessionStart and SubagentStart hook (#1011).
# Gives each new agent klepsydra-agent-card.md, the command forms the fleet guard
# passes, as context before its first call. The card is built by
# fleet/guard/agent_card.py; `fleet install` copies both files and registers this.
# It always exits 0: without its card or jq, an agent starts without one.
card=${BASH_SOURCE[0]%.sh}.md
event=$(jq -r '.hook_event_name // empty' 2>/dev/null)
case $event in SessionStart | SubagentStart) ;; *) exit 0 ;; esac
[[ -s $card ]] || exit 0
jq -n --arg e "$event" --rawfile c "$card" '{hookSpecificOutput: {hookEventName: $e, additionalContext: $c}}' 2>/dev/null
exit 0
