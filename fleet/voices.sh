#!/usr/bin/env bash
# voices.sh [MODE | --if-changed | --check] (`fleet voices`): make keryx follow
# Settings' Voices mode, for running sessions too. MODE (heph, everyone or off)
# is saved to klepsydra's prefs.json first; with none, the saved mode applies.
#   off       keryx off (keryx's own switch: its daemon stops, the GPU is freed)
#   heph      keryx on; only the orchestrator's session speaks (keryx
#             speak_only reads orchestrator.session, which the fleet keeps current)
#   everyone  keryx on; every session speaks
# A plain run (Settings', AJ's) always applies the mode. --if-changed (the
# resume service, every pass) applies it only when it differs from the mode
# last applied, so a deliberate `keryx off` between changes is left alone.
# --check says whether the saved mode has been applied (exit 1 when not); it
# writes nothing. The others first name keryx's config for Settings.
# keryx is changed only where it differs; each change logs the values decided on.
set -u
FLEET_TARGET=fleet::voices
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
PREFS=$KLEPSYDRA_DIR/prefs.json
KERYX_CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/keryx/config.json
ORCH_SESSION=$(realpath -m -- "$FLEET_STATE/orchestrator.session")
APPLIED=$FLEET_STATE/voices.applied
KERYX_WAIT_S=${KERYX_WAIT_S:-120} # a new keryx's first run syncs its environment

# The keryx command: the newest version in either account's plugin cache (a
# unit's PATH can pin an old one), else keryx on PATH. FLEET_KERYX (tests):
# that file, or none when it is not one.
keryx_bin() {
  local b
  if [[ -n ${FLEET_KERYX+x} ]]; then [[ -x ${FLEET_KERYX} && -f ${FLEET_KERYX} ]] && printf '%s' "$FLEET_KERYX"; return; fi
  b=$(find "$HOME"/.claude*/plugins/cache/*/keryx/*/bin/keryx -maxdepth 0 -type f 2>/dev/null |
    awk -F/ '{ print $(NF-2) "\t" $0 }' | sort -V -k1,1 | tail -1 | cut -f2-)
  [[ -z $b ]] && b=$(command -v keryx 2>/dev/null)
  [[ -n $b ]] && printf '%s' "$b"
}
# Whether keryx BIN has speak_only (0.12.0 and later): read from its source
# beside it, never by running it.
has_speak_only() { # BIN
  local src
  src=$(dirname -- "$(readlink -f -- "$1")")/../src/keryx/__main__.py
  [[ -f $src ]] && grep -q '"speak-only"' -- "$src"
}

# The saved mode: prefs.json's "voices" when it is one of the three, else heph
# (the app's default).
saved_mode() {
  case $(prefs_get voices) in '"everyone"') echo everyone ;; '"off"') echo off ;; *) echo heph ;; esac
}

usage="usage: fleet voices [heph|everyone|off|--if-changed|--check]"
run=apply mode=${1:-}
case $mode in
  -h | --help) echo "$usage"; exit 0 ;;
  --check) run=check mode="" ;;
  --if-changed) run=if-changed mode="" ;;
  -*) fleet_unknown_opt "$mode" "$usage" ;;
esac
if (( $# > 1 )); then
  fleet_guard_positional "$usage" 0 "${@:2}"
  err "$usage"
  exit 2
fi
if [[ -n $mode ]]; then
  [[ $mode == heph || $mode == everyone || $mode == off ]] || { err "$usage"; exit 2; }
fi
FAILED=$FLEET_STATE/voices.failed
# Whether the service should leave MODE alone after a failure: a keryx without
# speak_only (or none) until another is installed, any other failure for 15
# min, so a fault is logged once. (The path comes last: one with spaces reads whole.)
wait_after_failure() {
  local f_mode f_at f_kind f_bin
  [[ -f $FAILED ]] && read -r f_mode f_at f_kind f_bin <"$FAILED" && [[ $f_mode == "$mode" && $f_bin == "$(keryx_bin)" ]] &&
    { [[ $f_kind == old || $f_kind == missing ]] || (( $(date +%s) - ${f_at:-0} < 900 )); }
}
# Name keryx's config and the orchestrator's session file in klepsydra's data
# folder (keryx-paths.json), so Settings reads keryx's own state on each
# menu open with no process of its own: the config as a path Windows opens
# (wslpath -w), else as it is. Rewritten only when it changes.
publish_paths() {
  local f=$KLEPSYDRA_DIR/keryx-paths.json cfg want tmp
  [[ -d $KLEPSYDRA_DIR ]] || return 0
  cfg=$(wslpath -w -- "$KERYX_CONFIG" 2>/dev/null) || cfg=$KERYX_CONFIG
  [[ -n $cfg ]] || cfg=$KERYX_CONFIG
  want=$(jq -cn --arg c "$cfg" --arg h "$ORCH_SESSION" '{config: $c, heph: $h}') || return 0
  [[ $(cat -- "$f" 2>/dev/null) == "$want" ]] && return 0
  tmp=$(mktemp "$f.XXXXXX") || return 0
  if printf '%s\n' "$want" >"$tmp"; then mv -f -- "$tmp" "$f"; else rm -f -- "${tmp:?}"; fi
}
# Record MODE as applied in one step (a lock-free --check never reads it half-written).
record_applied() { printf '%s\n' "$1" >"$APPLIED.tmp" && mv -f -- "$APPLIED.tmp" "$APPLIED"; }
# Read-only first, without the lock (voices.applied changes only under it, and
# prefs.json, the app's too, by an atomic rename): --check, and the service's
# pass when nothing is to be done, never wait behind an apply.
[[ $run == check ]] || publish_paths
if [[ -z $mode ]]; then
  mode=$(saved_mode) applied=$(cat "$APPLIED" 2>/dev/null)
  if [[ $run == check ]]; then
    if [[ $applied == "$mode" ]]; then
      # Applied; keryx turned off by hand since is AJ's choice, named, not a fault.
      if [[ $mode != off && $(jq -r 'if .enabled == false then "off" else "on" end' "$KERYX_CONFIG" 2>/dev/null) == off ]]; then
        echo "applied $mode; keryx is off now (turned off by hand?)"
      else
        echo "applied $mode"
      fi
      exit 0
    fi
    b=$(keryx_bin)
    if [[ -z $b ]]; then
      why="keryx is not installed"
    elif [[ $mode == heph ]] && ! has_speak_only "$b"; then
      why="keryx at $b has no speak_only: update the keryx plugin to 0.12.0 or later on both accounts"
    else
      why="fleet voices applies it"
    fi
    echo "$mode not applied (last applied: ${applied:-none}): $why" # logcheck: ignore[stderr-for-errors] # the answer --check gives; doctor reads it there
    exit 1
  fi
  [[ $run == if-changed && $applied == "$mode" ]] && exit 0
  [[ $run == if-changed ]] && wait_after_failure && exit 0
  mode=""
fi

# One run at a time (two changes in Settings, one during a service pass): each
# saves or reads the mode, sets keryx and records it as one step.
exec 8>>"$FLEET_STATE/voices.lock"
flock -w $((KERYX_WAIT_S * 2 + 30)) 8 || { err "another fleet voices run holds the lock"; exit 1; }
if [[ -n ${1:-} && $run == apply ]]; then
  mode=$1
  # As the app writes it: a file that is not one JSON object is left as it is.
  prefs_get voices >/dev/null
  case $? in
    2) err "$PREFS does not read as one JSON object, so the mode is not saved and the file is left as it is: fix or remove it"; exit 1 ;;
    1) have=0 ;;
    *) have=1 ;;
  esac
  tmp=$(mktemp "$PREFS.XXXXXX") || { err "cannot write beside $PREFS"; exit 1; }
  if { if (( have )); then jq --arg m "$mode" '.voices = $m' "$PREFS"; else jq -n --arg m "$mode" '{voices: $m}'; fi; } >"$tmp"; then
    mv -f -- "$tmp" "$PREFS"
  else
    rm -f -- "${tmp:?}"
    err "could not save the mode to $PREFS"
    exit 1
  fi
else
  # Read again under the lock: a run it waited on may have changed it.
  mode=$(saved_mode)
fi
applied=$(cat "$APPLIED" 2>/dev/null)
if [[ $run == if-changed ]]; then
  [[ $applied == "$mode" ]] && exit 0
  wait_after_failure && exit 0
fi

# What keryx should hold for MODE, and what it holds now (its own file; a key
# it lacks is its default: enabled, every session).
want_on=true want_only='[]'
case $mode in
  off) want_on=false ;;
  heph) want_only=$(jq -cn --arg f "$ORCH_SESSION" '[$f]') ;;
esac
have_on=$(jq -r 'if .enabled == false then "false" else "true" end' "$KERYX_CONFIG" 2>/dev/null || echo true)
have_only=$(jq -c '.speak_only // [] | if type == "string" then [.] else . end' "$KERYX_CONFIG" 2>/dev/null || echo '[]')
need_only=0
[[ $want_on == true && $have_only != "$want_only" ]] && need_only=1
if [[ $have_on == "$want_on" ]] && (( !need_only )); then
  record_applied "$mode"
  echo "voices: $mode (keryx already matches)"
  exit 0
fi

bin=$(keryx_bin)
if [[ -z $bin ]]; then
  # Said once: the service does not ask again until a keryx is installed.
  printf '%s %s missing \n' "$mode" "$(date +%s)" >"$FAILED"
  flog WARN "voices: keryx is not installed; nothing to change" event=fleet.voices.not_installed mode="$mode"
  echo "keryx is not installed"
  exit 0
fi
changed="" failed=""
# On first, so a refused speak-only never leaves the orchestrator silent.
if [[ $have_on != "$want_on" ]]; then
  if [[ $want_on == true ]]; then verb=on; else verb=off; fi
  if timeout "$KERYX_WAIT_S" "$bin" "$verb" >/dev/null 2>&1 8>&-; then changed+="enabled "; else failed+="$verb "; fi
fi
if (( need_only )); then
  if ! has_speak_only "$bin"; then
    failed+="speak_only(keryx<0.12.0) "
  elif [[ $want_only == '[]' ]]; then
    if timeout "$KERYX_WAIT_S" "$bin" speak-only --everyone >/dev/null 2>&1 8>&-; then changed+="speak_only "; else failed+="speak_only "; fi
  else
    if timeout "$KERYX_WAIT_S" "$bin" speak-only "$ORCH_SESSION" >/dev/null 2>&1 8>&-; then changed+="speak_only "; else failed+="speak_only "; fi
  fi
fi
if [[ -n $failed ]]; then
  # Not recorded as applied; the service tries again later (see FAILED).
  kind=other
  [[ $failed == "speak_only(keryx<0.12.0) " ]] && kind=old
  printf '%s %s %s %s\n' "$mode" "$(date +%s)" "$kind" "$bin" >"$FAILED"
  flog ERROR "voices: keryx could not be set to the saved mode" event=fleet.voices.not_set mode="$mode" failed="${failed% }" changed="${changed% }" keryx="$bin" timeout_s="$KERYX_WAIT_S"
  err "voices: $mode not fully applied (failed: ${failed% })"
  exit 1
fi
record_applied "$mode"
rm -f -- "${FAILED:?}"
flog INFO "voices: keryx set to the saved mode" event=fleet.voices.set mode="$mode" changed="${changed% }" enabled="$want_on" speak_only="$want_only" was_enabled="$have_on" was_speak_only="$have_only"
echo "voices: $mode (changed: ${changed% })"
