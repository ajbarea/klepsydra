#!/bin/bash
# fleet-guard.sh: the fleet guard (#709, #705), a PreToolUse hook on Bash, Write,
# Edit, MultiEdit and NotebookEdit in every session. Installed root-owned at
# /usr/local/lib/fleet-guard/ beside fleet_guard.py, and registered in
# /etc/claude-code/managed-settings.d/50-fleet-guard.json, which no session
# running as the user can change. fleet_guard.py says what it refuses.
# A call that names none of its triggers leaves here, in bash alone: this runs
# on every call. Anything it cannot read is refused (fail closed), with the
# reason; the managed entry's onFailure "block" covers a crash or a timeout.
# The managed entry runs it as: env -i PATH=/usr/bin:/bin /bin/bash THIS, so no
# variable from a session (BASH_ENV, PATH, PYTHON*) reaches it.
# Run: bash fleet-guard.sh [--home DIR] < payload   (--home: the tests' home)
here=${BASH_SOURCE[0]%/*}
[[ $here == "${BASH_SOURCE[0]}" ]] && here=.
deny() { # REASON: a deny the hook output schema accepts, built without jq
  local r=${1//[$'\001'-$'\037']/ } # a traceback's newlines and tabs: JSON allows none raw
  r=${r//\\/\\\\}
  r=${r//\"/\\\"}
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"fleet-guard (malformed): %s Do not rephrase the command to get past this check."}}\n' "$r"
  exit 0
}
IFS= read -r -d '' payload || [[ -n $payload ]] || deny "the hook input was empty."
# The tool and, for Bash, the command as JSON text. A value with an escape the
# check below cannot see through (\u....) goes to the full check.
[[ $payload =~ \"tool_name\":[[:space:]]*\"([A-Za-z]+)\" ]] || deny "the hook input names no tool."
tool=${BASH_REMATCH[1]}
case $tool in
  Bash) ;;
  Write | Edit | MultiEdit | NotebookEdit) full=1 ;;
  *) exit 0 ;;
esac
if [[ -z ${full:-} && $payload =~ \"command\":[[:space:]]*\"(([^\"\\]|\\.)*)\" ]]; then
  # Quotes and backslashes go first: bash joins cl'au'de into claude.
  raw=${BASH_REMATCH[1]}
  cmd=${raw//[\'\"\\]/}
  cwd=klepsydra # no plain cwd string: the full check reads the input
  [[ $payload =~ \"cwd\":[[:space:]]*\"([^\"\\]*)\" ]] && cwd=${BASH_REMATCH[1]}
  # A word that names a folder holding the fleet's files: ~, /, /home.
  wide='(^|[[:space:]])(~|/|/home|/home/[^/[:space:]]+)/?([[:space:]]|$)'
  # Triggers: the words the full check acts on, a $'...', \u or backslash it
  # must decode (cla\<newline>ude is claude; stripping the backslash would not be),
  # an expansion that can join pieces into a word ($X$Y),
  # a glob or brace that can name a path, and a call standing where relative
  # paths can name a protected file (the checkout, the state folder, ~/.local/bin,
  # ~/.claude).
  if [[ $cmd != *claude* && $cmd != *tmux* && $cmd != *send* && $cmd != *paste* &&
    $cmd != *respawn* && $cmd != *klepsydra* && $cmd != *fleet* && $cmd != *ajsoftworks* &&
    $cmd != *needs-you* && $cmd != *.local* && $cmd != *[*?[\{]* && ! $cmd =~ $wide && $raw != *'\u'* && $raw != *"\\\\"* &&
    ! $cmd =~ \$[{A-Za-z_0-9] && $cwd != *klepsydra* && $cwd != *fleet-orchestrator* &&
    $cwd != *.local/bin* && $cwd != *.claude* ]]; then
    exit 0
  fi
fi
py=/usr/bin/python3
[[ -x $py ]] || deny "the guard's interpreter $py is missing."
out=$(printf '%s' "$payload" | "$py" -I -S "$here/fleet_guard.py" "$@" 2>&1) || deny "the guard's check failed: ${out:0:300}"
[[ -z $out || $out == '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", '* ]] ||
  deny "the guard's check printed something it never prints: ${out:0:200}"
[[ -n $out ]] && printf '%s\n' "$out"
exit 0
