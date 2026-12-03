#!/usr/bin/env bash
# pause.sh pause NAME WHY... | unpause NAME (`fleet pause`, `fleet unpause`):
# set an agent aside without losing it (#246). Pause moves its panes.tsv row to
# paused.tsv (name, note, then the row itself), so `fleet recover` and the
# doctor leave it alone; only an agent whose session no longer runs can be
# paused. Unpause puts the row back (and in unpaused.tsv), and the next
# `fleet recover` launches it fresh from its brief. Both run under the registry lock.
set -uo pipefail
FLEET_TARGET=fleet::pause
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
PAUSED=${FLEET_PAUSED:-$FLEET_STATE/paused.tsv}
cmd=${1:-}
shift || true
name="" why=""
case $cmd in
  pause)
    pause_usage="usage: fleet pause NAME WHY..."
    fleet_guard_positional "$pause_usage" 0 "${@:1:2}"
    name=${1:-}
    shift || true
    why="$*"
    [[ -n $name && -n ${why//[[:space:]]/} ]] || { err "$pause_usage"; exit 2; }
    ;;
  unpause)
    unpause_usage="usage: fleet unpause NAME"
    fleet_guard_positional "$unpause_usage" 0 "$@"
    name=${1:-}
    [[ -n $name && $# -eq 1 ]] || { err "$unpause_usage"; exit 2; }
    ;;
  -h | --help) echo "usage: fleet pause NAME WHY... | fleet unpause NAME"; exit 0 ;;
  -*) fleet_unknown_opt "$cmd" "usage: pause.sh pause NAME WHY... | unpause NAME" ;;
  *) err "usage: pause.sh pause NAME WHY... | unpause NAME"; exit 2 ;;
esac
[[ $name != *[[:space:]]* ]] || { err "fleet $cmd: a name has no spaces"; exit 2; }

# A refusal: logged with its reason, and said on stderr.
refuse() { flog WARN "fleet $cmd refused" name="$name" reason="$*"; err "fleet $cmd: $*"; }
# A write that failed: the work did not happen.
failed() { # FILE WHAT
  flog ERROR "fleet $cmd failed: $2" name="$name" file="$1"
  err "fleet $cmd: $2 ($1)"
}

# Writes FILE from awk's output on stdin, whole (temp file, then rename).
put() { # FILE
  local tmp
  tmp=$(mktemp "$1.XXXXXX") || return 1
  if cat >"$tmp" && mv -f -- "$tmp" "$1"; then return 0; fi
  rm -f -- "${tmp:?}"
  return 1
}

# shellcheck disable=SC2329 # run through with_registry
pause_now() {
  local rows row p sid
  rows=$(awk -F'\t' -v n="$name" '$2 "" == n ""' "$REGISTRY" 2>/dev/null)
  [[ -n $rows ]] || { refuse "no agent named $name in panes.tsv"; return 1; }
  (( $(grep -c . <<<"$rows") == 1 )) || { refuse "more than one row is named $name"; return 1; }
  row=$rows p=$(cut -f1 <<<"$row") sid=$(cut -f4 <<<"$row")
  # Unpause and recover follow an agent by its session id.
  [[ -n $sid ]] || { refuse "$name's row names no session, so it could not be followed back; fleet done NAME REPORT ends it"; return 1; }
  # A live fleet session in its pane may be the agent under a new id, but only
  # while the row is from this tmux server and the session is no other row's
  # nor the orchestrator's (after a reboot the pane id is another agent's).
  local osid="" others strangers=""
  { read -r osid <"$FLEET_STATE/orchestrator.session"; } 2>/dev/null
  others=$(cut -f4 "$REGISTRY" 2>/dev/null | grep . | grep -vxF -- "$sid")
  if on_this_server "$sid"; then
    strangers=$(live_fleet_sessions | awk -F'\t' -v p="$p" -v h="$osid" 'NR == FNR { if ($0 != "") a[$0] = 1; next }
      $1 == p && $3 == 1 && $2 != h && !($2 in a) { print $2 }' <(printf '%s\n' "$others") -)
  fi
  if [[ $(row_state "$p" "$sid") == running || -n $strangers ]]; then
    refuse "$name still runs in $p; end its session first"
    return 1
  fi
  awk -F'\t' -v n="$name" '$1 "" == n "" { f = 1 } END { exit !f }' "$PAUSED" 2>/dev/null &&
    { refuse "$name is already in paused.tsv"; return 1; }
  printf '%s\tPAUSED %s: %s\t%s\n' "$name" "$(date '+%m-%d %H:%M')" "${why//[$'\t\n']/ }" "$row" >>"$PAUSED" ||
    { failed "$PAUSED" "could not add the row to paused.tsv; nothing changed"; return 1; }
  if ! awk -F'\t' -v n="$name" '$2 "" != n ""' "$REGISTRY" | put "$REGISTRY"; then
    # Never in both files: take the line just added back out.
    awk -F'\t' -v n="$name" '$1 "" != n ""' "$PAUSED" | put "$PAUSED"
    failed "$REGISTRY" "could not rewrite panes.tsv; nothing changed"
    return 1
  fi
  flog INFO "agent paused" name="$name" pane="$p" session="$sid" why="$why"
  echo "paused: $name ($p): fleet unpause $name brings it back"
}

# shellcheck disable=SC2329 # run through with_registry
unpause_now() {
  local line row
  line=$(awk -F'\t' -v n="$name" '$1 "" == n ""' "$PAUSED" 2>/dev/null | head -1)
  [[ -n $line ]] || { refuse "no agent named $name in paused.tsv"; return 1; }
  row=$(cut -f3- <<<"$line")
  if [[ $(cut -f2 <<<"$row") != "$name" ]]; then
    refuse "$name was paused by hand, with no saved row; relaunch it from its brief (launch.sh)"
    return 1
  fi
  awk -F'\t' -v n="$name" '$2 "" == n "" { f = 1 } END { exit !f }' "$REGISTRY" 2>/dev/null &&
    { refuse "panes.tsv already has a row named $name"; return 1; }
  # Back as it was, and named in unpaused.tsv: its old session ended (pause
  # wants it ended), and fleet recover launches it fresh, with that session's
  # last replies as its hint. Its pane id is a past server's, so it holds none
  # (#261 review 10: a stale id named a live agent's pane twice).
  local old_pane
  old_pane=$(cut -f1 <<<"$row")
  row="-${row#"$old_pane"}"
  printf '%s\t%s\t%s\n' "$name" "$(cut -f4 <<<"$row")" "$(date -Is)" >>"${FLEET_UNPAUSED:-$FLEET_STATE/unpaused.tsv}" ||
    { failed "${FLEET_UNPAUSED:-$FLEET_STATE/unpaused.tsv}" "could not record the unpause; nothing changed"; return 1; }
  printf '%s\n' "$row" >>"$REGISTRY" ||
    { failed "$REGISTRY" "could not add the row back to panes.tsv; nothing changed"; return 1; }
  if ! awk -F'\t' -v n="$name" '$1 "" != n ""' "$PAUSED" | put "$PAUSED"; then
    failed "$PAUSED" "the row is back in panes.tsv but still in paused.tsv; remove its paused.tsv line by hand"
    return 1
  fi
  flog INFO "agent unpaused" name="$name" old_pane="$old_pane"
  echo "unpaused: $name: fleet recover launches it fresh from its brief once its account has a slot under the worker cap"
}

with_registry "${cmd}_now"
