#!/usr/bin/env bash
# voices.sh [MODE | --if-changed | --check] (`fleet voices`): make keryx follow
# Settings' Voices mode, for running sessions too. MODE (orchestrator, everyone or off)
# is saved to klepsydra's prefs.json first; with none, the saved mode applies.
#   off       keryx off (keryx's own switch: its daemon stops, the GPU is freed)
#   orchestrator  keryx on; only the orchestrator's session speaks (keryx speak_only
#             reads orchestrator.session, which the fleet keeps current). Kept in the files as
#             heph, which MODE still takes (klepsydra#451)
#   everyone  keryx on; every session speaks
# A plain run (Settings', AJ's) always applies the mode. --if-changed (the
# resume service, every pass) applies it only when it differs from the mode
# last applied, so a deliberate `keryx off` between changes is left alone.
# --check says whether the saved mode has been applied (exit 1 when not, or when
# keryx has since lost it: it cannot read its config and so is off, or speaks for
# other sessions); it writes nothing. The others
# first name keryx's config for Settings.
# keryx is changed only where it differs; each change logs the values decided on.
# What it holds is its own answer (`keryx status`), before a change and after it:
# which config files are broken, and what that means, is keryx's to say.
set -u
FLEET_TARGET=fleet::voices
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
PREFS=$KLEPSYDRA_DIR/prefs.json
KERYX_CONFIG=$HOME/.config/keryx/config.json
[[ ${XDG_CONFIG_HOME:-} == /* ]] && KERYX_CONFIG=$XDG_CONFIG_HOME/keryx/config.json # keryx ignores a relative one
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
# keryx ($bin) with ARGS, all of one run's calls within KERYX_WAIT_S * 2. Without
# this session's own variables, which say nothing of the other sessions.
KERYX_END=$((SECONDS + KERYX_WAIT_S * 2))
keryx_run() { # ARG...
  local left=$((KERYX_END - SECONDS))
  (( left > KERYX_WAIT_S )) && left=$KERYX_WAIT_S
  (( left > 0 )) || left=1
  timeout "$left" env -u KERYX_ENABLED -u KERYX_SPEAK_ONLY "$bin" "$@" 8>&-
}
# What keryx holds now, by its own word: is_on, is_only, runs (its daemon does) and,
# when it cannot read its config (0.14.0 and later), problem. Fails, all empty, when it
# gives no answer. Its exit code is not one: that is 1 when any of its setup checks fails.
keryx_ask() {
  local got
  mapfile -t got < <(keryx_run status 2>/dev/null | jq -nr 'input | select(.enabled | type == "boolean")
    | .enabled, (.speak_only // [] | tojson), (.daemon | type == "object" or . == "running, but not answering"),
      (.problem // "" | gsub("\\s+"; " "))' 2>/dev/null)
  is_on=${got[0]:-} is_only=${got[1]:-} runs=${got[2]:-} problem=${got[3]:-}
  [[ -n $is_on ]]
}
# Set KEY through keryx ARGS: KEY joins `changed`, or the command `failed` and
# what keryx said of it is `said`.
keryx_set() { # KEY ARG...
  local out
  if out=$(keryx_run "${@:2}" 2>&1 >/dev/null); then changed+="$1 "; return; fi
  failed+="$2 "
  said=$(tr -s '[:space:]' ' ' <<<"$out")
  said=${said% } said=${said:0:300}
}

# The saved mode: prefs.json's "voices" when it is one of the three, else heph
# (the app's default).
saved_mode() {
  case $(prefs_get voices) in '"everyone"') echo everyone ;; '"off"') echo off ;; *) echo heph ;; esac
}

# A mode as a person reads and types it.
shown() { if [[ $1 == heph ]]; then echo orchestrator; else echo "$1"; fi; } # MODE

# What keryx should hold for MODE: want_on and want_only.
want() { # MODE
  want_on=true want_only='[]'
  case $1 in
    off) want_on=false ;;
    heph) want_only=$(jq -cn --arg f "$ORCH_SESSION" '[$f]') ;;
  esac
}

usage="usage: fleet voices [orchestrator|everyone|off|--if-changed|--check]"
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
  [[ $mode != orchestrator ]] || mode=heph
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
# (wslpath -w), else as it is. With them, what that config does not show: that no
# keryx is installed (missing), and why a keryx set to off may still speak
# (off_failed), kept until a mode is set. Rewritten only when it changes, one
# process at a time.
publish_paths() { # [OFF_FAILED, empty for none]
  local f=$KLEPSYDRA_DIR/keryx-paths.json cfg want tmp off missing=true
  [[ -d $KLEPSYDRA_DIR ]] || return 0
  exec 9>>"$FLEET_STATE/keryx-paths.lock"
  flock -w 5 9
  if (( $# )); then off=$1; else off=$(jq -r '.off_failed // "" | strings' "$f" 2>/dev/null); fi
  [[ -z $(keryx_bin) ]] || missing=false
  cfg=$(wslpath -w -- "$KERYX_CONFIG" 2>/dev/null) || cfg=$KERYX_CONFIG
  [[ -n $cfg ]] || cfg=$KERYX_CONFIG
  want=$(jq -cn --arg c "$cfg" --arg h "$ORCH_SESSION" --arg off "$off" --argjson missing "$missing" '{config: $c, heph: $h}
    + if $missing then {missing: $missing} else {} end + if $off == "" then {} else {off_failed: $off} end') || return 0
  [[ $(cat -- "$f" 2>/dev/null) == "$want" ]] && return 0
  tmp=$(mktemp "$f.XXXXXX") || return 0
  if printf '%s\n' "$want" >"$tmp"; then mv -f -- "$tmp" "$f"; else rm -f -- "${tmp:?}"; fi
}
# Record MODE as applied in one step (a lock-free --check never reads it half-written).
# Settings is told first: a run killed between the two is tried again.
record_applied() { (publish_paths ""); printf '%s\n' "$1" >"$APPLIED.tmp" && mv -f -- "$APPLIED.tmp" "$APPLIED"; rm -f -- "${FAILED:?}"; }
# Read-only first, without the lock (voices.applied changes only under it, and
# prefs.json, the app's too, by an atomic rename): --check, and the service's
# pass when nothing is to be done, never wait behind an apply.
[[ $run == check ]] || (publish_paths)
if [[ -z $mode ]]; then
  mode=$(saved_mode) applied=$(cat "$APPLIED" 2>/dev/null)
  if [[ $run == check ]]; then
    bin=$(keryx_bin)
    if [[ $applied == "$mode" ]]; then
      KERYX_END=$((SECONDS + 10)) # fleet doctor waits on it
      want "$mode"
      if [[ -z $bin ]]; then
        echo "applied $(shown "$mode"); keryx is not installed now"
      elif ! keryx_ask; then
        echo "applied $(shown "$mode"); keryx did not say whether it is on now"
      elif [[ $mode != off && -n $problem ]]; then
        echo "$(shown "$mode") was applied, but keryx is off now: $problem (fleet voices $(shown "$mode") turns it on, or says what to fix)" # logcheck: ignore[stderr-for-errors] # the answer --check gives; doctor reads it there
        exit 1
      elif [[ $is_on == false && $runs == true ]]; then
        echo "applied $(shown "$mode"); keryx is set to off, but still runs and may speak (keryx off stops it)" # logcheck: ignore[stderr-for-errors] # the answer --check gives; doctor reads it there
        exit 1
      elif [[ $mode == off ]]; then
        # Turned on by hand since: AJ's choice, as below.
        if [[ $is_on == true ]]; then echo "applied off; keryx is on now (turned on by hand?)"; else echo "applied off"; fi
      elif [[ $is_on == false ]]; then
        # Turned off by hand since: AJ's choice, named, not a fault.
        echo "applied $(shown "$mode"); keryx is off now (turned off by hand?)"
      elif [[ $is_only != "$want_only" ]]; then
        # Such as a `keryx on` over a broken config, which puts speak_only back to everyone.
        echo "$(shown "$mode") was applied, but keryx now speaks for other sessions than this mode names (fleet voices $(shown "$mode") sets it right)" # logcheck: ignore[stderr-for-errors] # the answer --check gives; doctor reads it there
        exit 1
      else
        echo "applied $(shown "$mode")"
      fi
      exit 0
    fi
    if [[ -z $bin ]]; then
      why="keryx is not installed"
    elif [[ $mode == heph ]] && ! has_speak_only "$bin"; then
      why="keryx at $bin has no speak_only: update the keryx plugin to 0.12.0 or later on both accounts"
    elif { read -r f_mode _ && read -r why; } 2>/dev/null <"$FAILED" && [[ $f_mode == "$mode" && -n $why ]]; then
      : # why the last try failed
    else
      why="fleet voices applies it"
    fi
    echo "$(shown "$mode") not applied (last applied: $(shown "${applied:-none}")): $why" # logcheck: ignore[stderr-for-errors] # the answer --check gives; doctor reads it there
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

bin=$(keryx_bin)
if [[ -z $bin ]]; then
  # Said once: the service does not ask again until a keryx is installed.
  printf '%s %s missing \n' "$mode" "$(date +%s)" >"$FAILED"
  flog WARN "voices: keryx is not installed; nothing to change" event=fleet.voices.not_installed mode="$mode"
  echo "keryx is not installed"
  exit 0
fi
# What keryx should hold for MODE, and what it holds now. A config it cannot read
# is always set anew: 0.14.0 takes it as off, but an older keryx, which an open
# session may still run, as on for every session. Off is off once its daemon ended.
want "$mode"
KERYX_END=$((SECONDS + KERYX_WAIT_S * 2))
keryx_ask
had_on=$is_on had_only=$is_only had_problem=$problem need_on=0 need_only=0
[[ $is_on != "$want_on" || -n $problem || ( $want_on == false && $runs == true ) ]] && need_on=1
[[ $want_on == true && $is_only != "$want_only" ]] && need_only=1
if (( !need_on && !need_only )); then
  record_applied "$mode"
  echo "voices: $(shown "$mode") (keryx already matches)"
  exit 0
fi

# From the first change on, no mode is applied until keryx holds one: a run that
# fails or is killed here leaves keryx in between.
rm -f -- "${APPLIED:?}"
# keryx's config says off before its daemon has ended.
(( need_on )) && [[ $want_on == false ]] && (publish_paths "fleet voices has not finished turning it off")
changed="" failed="" said=""
# Who may speak first, so nobody else does once keryx is on: speak-only sets a file
# keryx cannot read aside too, and the new one is off until `on`.
if (( need_only )); then
  if ! has_speak_only "$bin"; then
    failed+="speak_only(keryx<0.12.0) " said="update the keryx plugin to 0.12.0 or later on both accounts"
  elif [[ $want_only == '[]' ]]; then
    keryx_set speak_only speak-only --everyone
  else
    keryx_set speak_only speak-only "$ORCH_SESSION"
  fi
fi
if (( need_on )); then
  if [[ $want_on == false ]]; then
    keryx_set enabled off
  elif [[ $failed != "speak-only " ]]; then # else others than this mode names would speak
    keryx_set enabled on
  fi
fi
# keryx's word on what it holds now decides, not that its commands ran.
why=""
if ! keryx_ask; then
  why="keryx did not say whether it is on"
elif [[ $want_on == true && $is_on == false ]]; then
  why="keryx is still off, so nobody speaks"
elif [[ $is_on != "$want_on" ]]; then
  why="keryx is still on"
elif [[ $want_on == true && $is_only != "$want_only" ]]; then
  why="keryx is on, but not for the sessions this mode names"
elif [[ $want_on == false && ( -n $failed || $runs == true ) ]]; then
  why="keryx is set to off, but did not stop" # its daemon may still speak
fi
if [[ -n $why ]]; then
  # Not recorded as applied; the service tries again later (see FAILED), and
  # --check gives the reason, on the second line.
  kind=other
  [[ $failed == "speak_only(keryx<0.12.0) " ]] && kind=old
  [[ -n $problem$said ]] && why+=": ${problem:-$said}"
  [[ $want_on == true ]] || (publish_paths "$why")
  printf '%s %s %s %s\n%s\n' "$mode" "$(date +%s)" "$kind" "$bin" "$why" >"$FAILED"
  flog ERROR "voices: keryx could not be set to the saved mode" event=fleet.voices.not_set mode="$mode" failed="${failed% }" changed="${changed% }" why="$why" keryx="$bin" timeout_s="$KERYX_WAIT_S"
  err "voices: $(shown "$mode") not fully applied: $why"
  exit 1
fi
record_applied "$mode"
flog INFO "voices: keryx set to the saved mode" event=fleet.voices.set mode="$mode" changed="${changed% }" enabled="$want_on" speak_only="$want_only" was_enabled="$had_on" was_speak_only="$had_only" was_problem="$had_problem"
echo "voices: $(shown "$mode") (changed: ${changed% })"
