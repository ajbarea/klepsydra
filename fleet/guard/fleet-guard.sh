#!/bin/bash
# fleet-guard.sh: the fleet guard, a PreToolUse hook on Bash, Monitor,
# Write, Edit, MultiEdit and NotebookEdit in every session. Installed root-owned at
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
args=("$@")
# A refusal made here gets the fleet log line fleet_guard.py's own have (#941), so a guard
# that crashes leaves a trace. No command: its secrets are redacted only in the check, and
# the session's transcript holds it under the tool_use_id. Never fails the verdict.
record() { # ID REASON (JSON text)
  local home=~ log ts k ids="" ver why=$2 # (~: the user's own, from the password file, as the hook runs with no HOME)
  [[ ${args[0]:-} == --home && -n ${args[1]:-} ]] && home=${args[1]}
  log=$home/.local/state/fleet-orchestrator/log
  # A crash may quote the call, and text sent to a running shell may be a password (log_refusal).
  [[ $payload =~ \"typed\":[[:space:]]*true ]] && why="[text sent to a running shell]"
  TZ=UTC printf -v ts '%(%Y-%m-%dT%H:%M:%S)T.000Z' -1
  # The call's own ids stand before the tool's input, and its tool_use_id after it; only the
  # ends are read, as an input may hold the same names, or megabytes.
  local head=${payload:0:4096} tail=${payload:0-512}
  [[ -n $tail ]] || tail=$payload
  head=${head%%\"tool_input\":*} tail=\"tool_use_id\":${tail##*\"tool_use_id\":}
  for k in session_id agent_id; do
    [[ $head =~ \"$k\":[[:space:]]*\"([A-Za-z0-9_-]{1,80})\" ]] && ids+=", \"$k\": \"${BASH_REMATCH[1]}\""
  done
  [[ $tail =~ ^\"tool_use_id\":[[:space:]]*\"([A-Za-z0-9_-]{1,80})\" ]] && ids+=", \"tool_use_id\": \"${BASH_REMATCH[1]}\""
  {
    # Which copy of the guard refused: fleet_guard.py's guard_version, by the same files.
    ver=$(set -o pipefail; cat -- "$here/fleet-guard.sh" "$here/fleet_guard.py" "$here/shellpath.py" | sha256sum) && ver=0+${ver:0:12} || ver=0
    [[ -d $log ]] || mkdir -p -- "$log"
    printf '{"ts": "%s", "level": "WARN", "target": "fleet::guard", "event": "fleet.guard.refused", "message": "guard refused a call (malformed)", "service": "fleet", "version": "%s", "run_id": "%s", "rule": "malformed", "check": "entry", "tool": "%s", "reason": "%s"%s}\n' \
      "$ts" "$ver" "$1" "${tool:-}" "$why" "$ids" >>"$log/fleet.log"
  } 2>/dev/null
}
deny() { # REASON: a deny the hook output schema accepts, built without jq
  # Printable ASCII only: a traceback's newlines and tabs (JSON allows none raw)
  # and bytes past ASCII (a cut may split a UTF-8 character) become ?.
  local r=${1//[^ -~]/?} id
  r=${r//\\/\\\\}
  r=${r//\"/\\\"}
  printf -v id '%08x%04x' "$SRANDOM" "$((SRANDOM & 65535))"
  record "$id" "$r"
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"fleet-guard (malformed): %s Do not rephrase the command to get past this check. Wrong, or the way above fails? Run: fleet guard misfire %s '"'WHY'"'. Then use a harness tool (Read, Edit, Write) or ask the orchestrator."}}\n' "$r" "$id"
  exit 0
}
IFS= read -r -d '' payload || [[ -n $payload ]] || deny "the hook input was empty."
# The tool and, for Bash, the command as JSON text. A value with an escape the
# check below cannot see through (\u....) goes to the full check.
[[ $payload =~ \"tool_name\":[[:space:]]*\"([^\"\\]+)\" ]] || deny "the hook input names no tool."
tool=${BASH_REMATCH[1]}
case $tool in
  Bash | Monitor) ;; # Monitor runs a shell command too
  Write | Edit | MultiEdit | NotebookEdit) full=1 ;;
  *) exit 0 ;;
esac
if [[ -z ${full:-} && $payload =~ \"command\":[[:space:]]*\"(([^\"\\]|\\.)*)\" ]]; then
  raw=${BASH_REMATCH[1]}
  # A JSON tab, newline or return is a space between words; then quotes and
  # backslashes go (bash joins cl'au'de into claude).
  cmd=${raw//\\[tnr]/ }
  cmd=${cmd//[\'\"\\]/}
  cwd=klepsydra # no plain cwd string: the full check reads the input
  [[ $payload =~ \"cwd\":[[:space:]]*\"([^\"\\]*)\" ]] && cwd=${BASH_REMATCH[1]}
  # The full check runs on: a word it acts on; cd -, cd -L -, pushd -, popd or OLDPWD (a folder
  # an earlier call left); a program that deletes, moves, copies or links (a folder holding the fleet's files may be its target,
  # however it is spelled: ., .., ~user, /home); git, and fleet/lib.sh's t; an
  # expansion, substitution, glob, brace or ~; an escape it must decode (\u, an
  # escaped backslash: cla\<newline>ude is claude); a . or .. path or a bare /
  # or /home; and a call standing where a relative path can name a protected
  # file (the main checkout outside its worktrees, the state folder,
  # ~/.local/bin, git's config folder); a word that is, or passes through, a
  # link (a link's text names nothing the check can see).
  words='(^|[^A-Za-z0-9_.-])(rm|rmdir|mv|cp|ln|chmod|chown|chgrp|rsync|tar|unzip|patch|install|find|truncate|shred|unlink|dd|xargs|parallel|cpio|git|t|popd|pushd|eval|trap|OLDPWD|kill|pkill|killall|killall5|skill|fuser)([^A-Za-z0-9_.-]|$)|(^|[^A-Za-z0-9_])(cd|pushd)([[:space:]]+-[A-Za-z@]+)*[[:space:]]+-([^A-Za-z0-9_]|$)'
  # A cd the walk cannot place by order: in a loop, a case body or a function body
  # (pushd, eval and trap are trigger words above).
  loopcd='(^|[^A-Za-z0-9_])cd([^A-Za-z0-9_]|$).*(^|[^A-Za-z0-9_])(for|while|until|select|function|case|done|esac)([^A-Za-z0-9_]|$)|(^|[^A-Za-z0-9_])(for|while|until|select|function|case)([^A-Za-z0-9_]|$).*(^|[^A-Za-z0-9_])cd([^A-Za-z0-9_]|$)|\(\)'
  # A variable the walk reads with a built-in meaning, set by the command.
  varset='(^|[^A-Za-z0-9_])(HOME|OLDPWD|CDPATH|TMPDIR|DIRSTACK)(\[[^]]*\])?\+?='
  # A shell reading commands from a pipe, a here-string, /dev/stdin or <(..).
  stdinsh='\|&?[[:space:]]*([^|;&]*[[:space:]/({])?(ba|da|z|k|rba)?sh([[:space:]]|$|[;)}])|<<<|/dev/stdin|/dev/fd/|[<>]\(|\|&?[[:space:]]*(ed|ex)([[:space:]]|$)|-f[[:space:]]*-([[:space:]]|$)|--file=-'
  # sed's e command or s///e flag runs text as a shell command: an e may follow
  # any delimiter, so any e after a sed is read in full, as is a w (a file it
  # writes, through a link too), any script file (-f, --file: stdin, /dev or
  # /proc however spelled) and a lone -. With no quote or backslash in the
  # raw command and no redirect spelled with & or | (2>&1, &>, >|), ; | & end
  # sed's words, so the scan stops there (sed -n 1p f | wc).
  sedx='(e|w|W|/proc/|[[:space:]=f]-([[:space:]]|$)|[[:space:]]-[A-Za-z]*f|--f)'
  sede='(^|[^A-Za-z0-9_]|[[:space:]]-[A-Za-z]+)sed([^A-Za-z0-9_].*)?'$sedx
  [[ $raw == *[\'\"\\]* || $cmd == *'>&'* || $cmd == *'<&'* || $cmd == *'&>'* || $cmd == *'>|'* ]] || sede='(^|[^A-Za-z0-9_]|[[:space:]]-[A-Za-z]+)sed([^A-Za-z0-9_|;&][^|;&]*)?'$sedx
  # A test runner (a whole suite belongs in the heavy pool), or a timeout around the pool.
  suites='(^|[^A-Za-z0-9_-])(pytest|py\.test|g?make|cargo|playwright)([^A-Za-z0-9_-]|$)|timeout.*heavy'
  # A loop (or watch) in a command that names gh and pr: it may poll a pull request.
  polls='(^|[^A-Za-z0-9_-])(while|until|for|select|watch)([^A-Za-z0-9_-]|$)'
  dots='(^|[^A-Za-z0-9_-])\.\.?([^A-Za-z0-9_]|$)'
  wide='(^|[[:space:];&|()<>])/(home(/[^/[:space:];&|()<>]*)?)?/?([[:space:];&|()<>]|$)'
  if [[ $cmd != *claude* && $cmd != *tmux* && $cmd != *send* && $cmd != *paste* &&
    $cmd != *respawn* && $cmd != *klepsydra* && $cmd != *python* && $cmd != *node* && $cmd != *perl* && $cmd != *ruby* &&
    $cmd != *deno* && $cmd != *bun* && $cmd != *php* && $cmd != *lua* && $cmd != *tclsh* && $cmd != *Rscript* &&
    $cmd != *pypy* && $cmd != *irb* && $cmd != *wish* && $cmd != *expect* &&
    $cmd != *awk* && $cmd != *gitconfig* && $cmd != *.config/git* &&
    $cmd != *needs-you* && $cmd != *.local* && $cmd != *install* && $cmd != *[*?[\{~\$\`]* && $cmd != *[@!+]\(* &&
    ${cmd,,} != *wsl* && ${cmd,,} != *default-user* && ${cmd,,} != *lxss* &&
    ! ( $cmd == *gh*pr* && $cmd =~ $polls ) &&
    ! $cmd =~ $suites && ! $cmd =~ $words && ! $cmd =~ $loopcd && ! $cmd =~ $varset && ! $cmd =~ $dots && ! $cmd =~ $wide && ! $cmd =~ $stdinsh && ! $cmd =~ $sede &&
    $raw != *'\u'* && $raw != *"\\\\"* &&
    ($cwd != *klepsydra* || ($cwd == */klepsydra/.claude/worktrees/?* && $cwd != */.. && $cwd != */../*)) &&
    $cwd != *.local* && $cwd != *.config/git* && $cwd == /* ]]; then
    # Each word, each quoted string holding a space (bash keeps it one word),
    # and the cwd itself: a link in any of them goes to the full check.
    # Over 4 KB (a heredoc), the full check costs less than the walk below.
    (( ${#raw} > 4096 )) && q= || q=$raw
    read -ra cmd_words <<<"${cmd//[;&|()<>=:,]/ }"
    while [[ $q =~ (\\\"|\')([^\"\']*[[:space:]][^\"\']*)(\\\"|\') ]]; do
      cmd_words+=("${BASH_REMATCH[2]}")
      q=${q#*"${BASH_REMATCH[0]}"}
    done
    for w in "${cmd_words[@]}"; do [[ $w == -[A-Za-z]?* ]] && cmd_words+=("${w:2}"); done # -oFILE: FILE too
    # A long command (a heredoc) or a Windows cwd (/mnt/c: each lookup is slow)
    # costs the full check less than the walk.
    link=0 p=$cwd
    (( ${#cmd_words[@]} > 200 || ${#raw} > 4096 )) || [[ $cwd == /mnt/* ]] && link=1
    while [[ -n $p ]]; do [[ -L $p ]] && link=1; p=${p%/*}; done
    for w in "${cmd_words[@]}"; do
      (( link )) && break
      if [[ $w == /* ]]; then p=$w stop=; else p=$cwd/$w stop=$cwd; fi
      while [[ -n $p && $p != "$stop" ]]; do
        [[ -L $p ]] && { link=1; break; }
        p=${p%/*}
      done
    done
    (( link )) || exit 0
  fi
fi
# -W ignore -B: an interpreter warning or a bytecode write never reaches the
# verdict (a printed warning would read as a malformed answer and refuse every call).
# Imported, not run as a script, so the root install's bytecode cache is used (a
# script is compiled on every call); appended to the path, so the standard
# library always comes first.
py=/usr/bin/python3
[[ -x $py ]] || deny "the guard's interpreter $py is missing."
out=$(printf '%s' "$payload" | "$py" -I -S -B -W ignore -c \
  'import sys; sys.path.append(sys.argv[1]); import fleet_guard; sys.exit(fleet_guard.main(sys.argv[1:]))' \
  "$here" "$@" 2>&1) || deny "the guard's check failed: ${out:$((${#out} > 300 ? ${#out} - 300 : 0))}" # a traceback's tail names its error
[[ -z $out || $out == '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", '* ]] ||
  deny "the guard's check printed something it never prints: ${out:0:200}"
[[ -n $out ]] && printf '%s\n' "$out"
exit 0
