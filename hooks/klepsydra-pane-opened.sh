#!/usr/bin/env bash
# klepsydra-pane-opened.sh SERVER PANE PID DIR [COMMAND]: tmux's hook for each pane the
# fleet's server opens (klepsydra-tmux.conf). One line in tmux-panes, in the fleet's state
# folder, so that when the server ends its last panes are known (#1264): when (epoch), the
# server's pid, the pane, its process, its folder and its command, tab-separated. An agent's
# long command is written as "the agent NAME". In any other, a value given to a name (A=...)
# or to an option named like a secret is left out. Says nothing: tmux would show it in a pane.
set -u
now=$EPOCHSECONDS
state=${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}
[[ -d $state ]] || exit 0 # no fleet here
(( $# >= 4 )) && [[ $1 =~ ^[0-9]+$ && $2 =~ ^%[0-9]+$ && $3 =~ ^[0-9]+$ ]] || exit 0
KEEP=50 MOST=200 # past MOST lines the file is cut to its last KEEP
dir=${4//[[:cntrl:]]/ } cmd=${*:5}
cmd=${cmd//[[:cntrl:]]/ }
# tmux gives a command that was one string in quotes, with \ before ", \ and $.
one='^"(([^"\]|\\.)*)"$'
[[ $cmd =~ $one ]] && cmd=$(sed -E 's/\\(["$\])/\1/g' <<<"${BASH_REMATCH[1]}")
if [[ $cmd =~ (^|[^A-Za-z0-9_])KLEPSYDRA_AGENT=([A-Za-z0-9._-]+) ]]; then
  cmd="the agent ${BASH_REMATCH[2]}"
elif [[ -n $cmd ]]; then
  cmd=$(LC_ALL=C sed -E \
    -e 's/ -u [A-Za-z_][A-Za-z0-9_]*//g' \
    -e 's/([A-Za-z_][A-Za-z0-9_-]*)=(\\"[^"]*"|"[^"]*"|'\''[^'\'']*'\''|[^[:space:]"'\''\\]|\\.)+/\1=[...]/g' \
    -e 's/(--?[A-Za-z0-9_-]*(key|token|secret|passw|auth|cred)[A-Za-z0-9_-]* )("[^"]*"|'\''[^'\'']*'\''|[^[:space:]]+)/\1[...]/Ig' <<<"$cmd")
fi
umask 077
f=$state/tmux-panes
{
  exec 9>>"$f.lock" && flock -w 5 9
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$now" "$1" "$2" "$3" "${dir:0:200}" "${cmd:0:200}" >>"$f"
  mapfile -t lines <"$f"
  if (( ${#lines[@]} > MOST )); then
    printf '%s\n' "${lines[@]: -KEEP}" >"$f.$$" && mv -f -- "$f.$$" "$f"
  fi
} >/dev/null 2>&1
exit 0
