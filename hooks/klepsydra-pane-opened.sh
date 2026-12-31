#!/usr/bin/env bash
# klepsydra-pane-opened.sh SERVER PANE PID DIR [COMMAND]: tmux's hook for each pane the
# fleet's server opens (klepsydra-tmux.conf). One line in tmux-panes, in the fleet's state
# folder, so that when the server ends its last panes are known (#1264): when (epoch), the
# server's pid, the pane, its process, its folder and its command, tab-separated. The line is
# read into the log and other agents' briefs, so a command is never copied: written are the
# program's name and each word that names a file which is there, "..." for all else (a word may be
# a password, or read as an instruction). An agent that fleet/launch.sh started is "the agent
# NAME". Says nothing: tmux would show it in a pane.
set -u
LC_ALL=C now=$EPOCHSECONDS
state=${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}
[[ -d $state ]] || exit 0 # no fleet here
(( $# >= 4 )) && [[ $1 =~ ^[0-9]+$ && $2 =~ ^%[0-9]+$ && $3 =~ ^[0-9]+$ ]] || exit 0
KEEP=50 MOST=200 # past MOST lines the file is cut to its last KEEP
dir=${4//[^A-Za-z0-9._\/@+~ -]/_} cmd=${*:5}
cmd=${cmd//[[:cntrl:]]/ }
one='^"(([^"\]|\\.)*)"$' # tmux gives a command that was one string in quotes
[[ $cmd =~ $one ]] && cmd=${BASH_REMATCH[1]}
agent='(^| )KLEPSYDRA_AGENT=([A-Za-z0-9._-]+) KLEPSYDRA_SESSION=[0-9a-f-]{36} '
if [[ $cmd =~ $agent ]]; then
  cmd="the agent ${BASH_REMATCH[2]}"
elif [[ -n $cmd ]]; then
  # A=value before the program is left out. Any but a plain value (none, quotes, $(...)) may hold a
  # space, so what follows it is not known to be the program: "..." from there.
  set_first='^[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9._/:,@%+=~-]+$' word='^[A-Za-z0-9._/~+-]{1,120}$'
  read -ra words <<<"${cmd:0:4000}"
  cmd=""
  for w in "${words[@]:0:40}"; do
    [[ -z $cmd && $w =~ $set_first ]] && continue
    if [[ $w =~ $word ]] && { [[ -z $cmd ]] || [[ $w == *[A-Za-z0-9]* && $w != -* && ( -e $4/$w || $w == /* && -e $w ) ]]; }; then
      cmd+="${cmd:+ }$w"
    elif [[ $cmd != *... ]]; then
      cmd+="${cmd:+ }..."
    fi
  done
  cmd=${cmd:-...}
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
