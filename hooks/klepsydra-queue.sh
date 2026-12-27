#!/usr/bin/env bash
# klepsydra-queue.sh: Claude Code PostToolUse hook (#1174). When a session has just changed the
# fleet's queue file, `fleet queue hook` names the lines the board cannot read, as context for its
# next step. `fleet install` copies this file and registers it, for calls that name queue.md alone.
# It always exits 0: without the fleet command, nothing is checked.
fleet=${FLEET_BIN:-$HOME/.local/bin}/fleet
[[ -x $fleet ]] && "$fleet" queue hook
exit 0
