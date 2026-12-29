#!/usr/bin/env bash
# klepsydra-pane-died.sh SOCKET PANE: tmux's pane-died hook on the fleet's
# server (klepsydra-tmux.conf). tmux 3.4 crashes when a focus event
# reaches a pane whose process has ended (fixed in 3.5a), and remain-on-exit
# failed keeps such a pane, so it is started again at once: its last screen is
# saved to a file and shown again, with the reason, until Enter closes it. A
# pane a viewer was on (the viewer goes to the orchestrator's pane) or a former
# orchestrator's is closed instead, its screen still saved. The
# pane option @klepsydra_dead holds the viewer's pid and the reason: the hook
# closes a killed viewer, and only that one (a program started there since is
# a new death). Saved screens older than a week are removed. Logged to the
# fleet log when the fleet is installed.
set -u
sock=${1:?usage: klepsydra-pane-died.sh SOCKET PANE} pane=${2:?usage: klepsydra-pane-died.sh SOCKET PANE}
lib=${KLEPSYDRA_FLEET_LIB:-$(dirname "$(readlink -f "${FLEET_BIN:-$HOME/.local/bin}/fleet" 2>/dev/null || echo /nonexistent/fleet)")/lib.sh}
if [[ -f $lib ]]; then
  FLEET_TARGET=fleet::pane-died
  # shellcheck source=fleet/lib.sh
  . "$lib"
else
  flog() { printf '%s %s %s\n' "$(date '+%F %T')" "$1" "$2" >&2; }
fi
# After lib.sh, whose own t() is the fleet's socket.
t() { tmux -S "$sock" "$@"; }

# Tab-separated (tmux prints other control characters as octal), "-" for an empty field.
# tmux 3.8 prints an empty #{pane_pid} for a dead pane (format.c: it needs the pty
# open, wp->fd != -1); 3.7c and earlier, Debian 13's 3.5a too, print the old pid.
IFS=$'\t' read -r dead ppid st sig cmd < <(t display-message -p -t "$pane" $'#{pane_dead}\t#{?pane_pid,#{pane_pid},-}\t#{?pane_dead_status,#{pane_dead_status},-}\t#{?pane_dead_signal,#{pane_dead_signal},-}\t#{pane_start_command}' 2>/dev/null)
[[ ${ppid:-} == - ]] && ppid=""
[[ ${st:-} == - ]] && st=""
[[ ${sig:-} == - ]] && sig=""
[[ ${dead:-} == 1 ]] || exit 0
# The viewer this hook started ended without Enter (killed): closed, never
# shown again. A mark left by an older viewer (the pane started again by hand) goes.
mark=$(t show -pqv -t "$pane" @klepsydra_dead 2>/dev/null)
if [[ -n $mark ]]; then
  # With no pid to compare (3.8), the viewer is told by its command: it holds `read -r _`.
  if [[ ${mark%% *} == "${ppid:-}" || ( -z ${ppid:-} && ${cmd:-} == *"read -r _"* ) ]]; then
    t kill-pane -t "$pane" 2>/dev/null
    flog INFO "a dead pane's viewer ended; closed it" event=fleet.pane.viewer_ended pane="$pane"
    exit 0
  fi
  t set -pu -t "$pane" @klepsydra_dead 2>/dev/null
fi
if [[ -n ${sig:-} ]]; then why="its process ended on signal $sig"; else why="its process exited with status ${st:-unknown}"; fi
# Who saw it die, then where they go: a dead pane never holds the
# view. Its viewers are switched to the orchestrator's pane, and a pane they
# were moved off, or a former orchestrator's (orchestrator.previous), is closed
# once its screen is saved rather than started again.
viewers=$(t list-clients -F '#{client_name} #{pane_id}' 2>/dev/null | awk -v p="$pane" '$2 == p { printf "%s%s", s, $1; s = "," }')
flog WARN "pane died" event=fleet.pane.died pane="$pane" status="${st:-}" signal="${sig:-}" viewers="${viewers:-none}" command="${cmd:-}"
drop=0 former=0
# Only on the fleet's own server: orchestrator.pane names a pane there, and the
# conf goes on every server the launcher starts.
if declare -F view_follow >/dev/null && declare -F orchestrator >/dev/null && fleet_socket "$sock"; then
  grep -q "^$pane"$'\t' "${FLEET_STATE:-}/orchestrator.previous" 2>/dev/null && former=1 drop=1
  orch=$(orchestrator)
  # A former orchestrator's pane gives up its session's view too, watched or not.
  if [[ -n $viewers || $former == 1 ]] && [[ $orch =~ ^%[0-9]+$ && $orch != "$pane" ]] &&
    [[ $(t display-message -p -t "$orch" '#{pane_dead}' 2>/dev/null) == 0 ]]; then
    (( $(view_follow "$pane" "$orch" "pane died") > 0 )) && drop=1
  fi
fi
dir=${KLEPSYDRA_DEAD_DIR:-${FLEET_STATE:-$HOME/.local/state/fleet-orchestrator}/dead-panes}
saved=$dir/$(date +%Y%m%d-%H%M%S)-${pane#%}.txt
if mkdir -p -- "$dir" && { printf 'Pane %s: %s at %s.\nCommand: %s\n\n' "$pane" "$why" "$(date '+%F %T')" "${cmd:-}"; t capture-pane -p -J -S -500 -t "$pane"; } >"$saved" 2>/dev/null; then
  show="cat $(printf '%q' "$saved")"
else
  saved="" show=":"
fi
find "${dir:?}" -maxdepth 1 -name '*.txt' -mtime +7 -delete 2>/dev/null
if (( drop )); then
  t kill-pane -t "$pane" 2>/dev/null
  flog INFO "a dead pane in view or a former orchestrator's is closed; its screen is saved" event=fleet.pane.dropped pane="$pane" reason="$why" saved="$saved"
  exit 0
fi
note="[klepsydra] This pane's process ${why#its process }.${saved:+ Its last screen is saved in $saved.} Press Enter to close."
# After Enter the viewer closes its own pane: tmux before 3.6 can miss that a
# process ended, which would leave the pane dead (#867).
close=:
[[ $pane =~ ^%[0-9]+$ ]] && close=$(printf '%q -S %q kill-pane -t %q' "$(command -v tmux || echo tmux)" "$sock" "$pane")
if t respawn-pane -t "$pane" "$show; printf '\\n%s\\n' $(printf '%q' "$note"); read -r _; $close"; then
  t set -p -t "$pane" @klepsydra_dead "$(t display-message -p -t "$pane" '#{pane_pid}' 2>/dev/null) $why"
  flog WARN "pane died; started again on its saved screen so tmux 3.4 cannot crash on it" event=fleet.pane.restarted pane="$pane" reason="$why" saved="$saved"
else
  # Never left exited: a focus event on it would take the server down. Only a
  # pane still dead: one started again meanwhile is someone's, and stays.
  if [[ $(t display-message -p -t "$pane" '#{pane_dead}' 2>/dev/null) == 1 ]]; then
    t kill-pane -t "$pane" 2>/dev/null
    flog ERROR "pane died and could not be started again; closed it" event=fleet.pane.not_restarted pane="$pane" reason="$why" saved="$saved"
  else
    flog WARN "pane died, and someone else started it again first; left it" event=fleet.pane.restarted_elsewhere pane="$pane" reason="$why" saved="$saved"
  fi
fi
