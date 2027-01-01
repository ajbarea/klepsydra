#!/usr/bin/env bash
# Tests for the fleet scripts against a private tmux server and fake Claude
# Code panes (tests/fake_pane.py), with no real Claude. Run: make test-fleet (it takes the heavy lock)
set -uo pipefail
umask 022 # the pretend root's folders must not be the group's to write
# A fleet session runs with its own KERYX_VOICE; no test may inherit it.
unset KERYX_VOICE
# Nor the host's Copilot folder: cases that read it name their own.
unset COPILOT_HOME

here=$(cd "$(dirname "$0")" && pwd)
fake="$here/tests/fake_pane.py"
work=$(mktemp -d) || exit 1
real_home=$HOME
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
export TZ=America/New_York # the fixtures' times are AJ's
export FLEET_SOCK="fleet-test-$$" FLEET_STATE="$work/state" FLEET_SESSION=fleet
export FLEET_HOOK_DIR="$work/claude" # never the real ~/.claude
export FLEET_DIR="$work/fleet-dir" # doctor's CI gate sweep: never the real repos
# Nor the host's engine configs, where install.sh writes agy's and Copilot's
# hooks: folders of the suite's that do not exist.
export GEMINI_CONFIG_DIR="$work/no-gemini/config" FLEET_COPILOT_HOOKS="$work/no-copilot/hooks"
# Never the host's browsers: the resume service reaps none unless a case asks.
# Never the host's keryx: the resume service skips voices, and voices.sh finds no keryx
# and reads a private keryx config, unless a case hands it a stub.
# The worker cap has its own suite (test_cap.sh); here it never holds a case back.
export FLEET_MAX_WORKERS=99 FLEET_CAP_CONF="$work/no-cap.conf"
export FLEET_PRS=0 FLEET_LIVE_CONF=0 FLEET_VOICES=0 FLEET_BROWSERS=0 FLEET_KERYX="$work/no-keryx" XDG_CONFIG_HOME="$work/xdg"
# The hooks' lock folder is the suite's, and recover waits for no real user
# manager unless a case says so.
printf 'testhost\n' >"$work/hostname"
export KLEPSYDRA_STATE="$work/klepsydra-state" KLEPSYDRA_HOSTNAME="$work/hostname" FLEET_SYSTEMD_BOOTED="$work/no-systemd"
real_keryx_config=$real_home/.config/keryx/config.json
real_keryx_sum=$(sha256sum "$real_keryx_config" 2>/dev/null | cut -d' ' -f1)
# A copy as it was, so a change can be told apart from a toggle.
real_keryx_copy="$work/real-keryx-config.json"
cp -p -- "$real_keryx_config" "$real_keryx_copy" 2>/dev/null || :
export KLEPSYDRA_DIR="$work/klepsydra" FLEET_TICK=0.1 FLEET_START_WAIT=4 FLEET_TURN_WAIT=6 FLEET_RC_WAIT=12
# Most fakes take /exit and stay, so each retired pane is waited on for as long as this (#1281: at 30 s,
# 36 cases took 19 of the suite's 58 minutes).
export FLEET_RETIRE_WAIT=4
# Never the host's briefing: `fleet done` writes an undelivered report into this queue file.
export FLEET_QUEUE_MD="$work/queue.md"
# Nor the host's briefing folder, so a brief renders the same on WSL and Debian.
export FLEET_BRIEFING="$work/briefing" FLEET_NEEDS_YOU="$work/briefing/needs-you.md"
# Nor GitHub: an install reads the merged pull requests for the wall (#950).
export FLEET_GH=false
unset NEEDS_YOU
mkdir -p "$FLEET_STATE/log" "$KLEPSYDRA_DIR/accounts/a" "$KLEPSYDRA_DIR/accounts/b"
# Two config folders, logged out until a case logs one in (accounts a and b).
export FLEET_DEFAULT_CONFIG="$work/cfg-a" FLEET_DEFAULT_JSON="$work/cfg-a.json" FLEET_ACCOUNTS="$work/cfg-a $work/cfg-b"
export FLEET_HEADLESS_CONFIG="$work/no-api" # never the real ~/.claude-api (#260)
unset CLAUDE_CONFIG_DIR KLEPSYDRA_BACKGROUND
# Never the host's user manager: a case that wants systemctl passes its
# own stub; a bare `systemctl` lands on a guard that records the call.
export FLEET_SYSTEMCTL="$work/no-systemctl"
# The memory slices are sized from a fixed MemTotal, never the runner's.
printf 'MemTotal:       10186856 kB\nMemAvailable:    5151140 kB\n' >"$work/meminfo"
export FLEET_MEMINFO="$work/meminfo"
# and earlyoom's line, as AJ's PC sets it, never the runner's (none on CI).
printf 'EARLYOOM_ARGS="-m 5 -s 100,100 -r 3600"\n' >"$work/earlyoom"
export FLEET_EARLYOOM_CONF="$work/earlyoom"
export FLEET_KERNEL=6.18.58 # doctor's kernel line shows on GitHub's own (7.0), never here
# Never the host's WSL: the doctor reads .wslconfig only on WSL.
unset WSL_DISTRO_NAME FLEET_WSLCONFIG
# Never the host's Drive: no briefing sync here mirrors unless a case sets both,
# and a bare rclone lands on a stub that refuses.
unset FLEET_BRIEFING_DRIVE
export FLEET_RCLONE="$work/no-rclone"
mkdir -p "$work/guard"
# shellcheck disable=SC2016 # the stub's $* and $1 are its own, written literally
printf '#!/usr/bin/env bash\necho "$*" >>%q\nexit 1\n' "$work/guard.calls" >"$work/guard/systemctl"
chmod +x "$work/guard/systemctl"
printf '#!/usr/bin/env bash\necho "never AJ\x27s Drive" >&2\nexit 1\n' >"$work/no-rclone"; chmod +x "$work/no-rclone"
export PATH="$work/guard:$PATH"
login() { # a|b
  local d=$work/cfg-$1 j=$work/cfg-$1/.claude.json
  [[ $1 == a ]] && j=$FLEET_DEFAULT_JSON
  mkdir -p "$d"; : >"$d/.credentials.json"
  jq -n --arg u "$1" '{oauthAccount: {accountUuid: $u}}' >"$j"
}
logout() { rm -f -- "$work/cfg-${1:?}/.credentials.json"; }
cleanup() {
  tmux -L "$FLEET_SOCK" kill-server 2>/dev/null
  # What outlives the server, above all a fake told to linger, which ignores the hangup:
  # each has this run's own folder on its command line. With no folder, "/" would name everyone's.
  local -a left
  mapfile -t left < <(grep -lszF -- "${work:?}/" /proc/[0-9]*/cmdline | cut -d/ -f3)
  (( ${#left[@]} )) && kill -KILL "${left[@]}" 2>/dev/null
  chmod -R u+w -- "${work:?}" 2>/dev/null
  keep_logs; rm -rf -- "${work:?}"
}
trap cleanup EXIT
# A signal ends the run through exit, so the EXIT trap still stops the server.
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
# No inherited descriptor past stderr: a tmux server started here would keep a
# caller's lock, such as flock's /tmp/fleet-heavy.lock, after the run.
for fd in "/proc/$$/fd"/*; do n=${fd##*/}; (( n > 2 && n < 255 )) && eval "exec $n>&-"; done

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
    # On GitHub Actions, an annotation names the failing case on the run's page.
    if [[ -n ${GITHUB_ACTIONS:-} ]]; then
      local msg=${name//%/%25}
      msg=${msg//$'\r'/%0D}
      printf '::error file=fleet/test_fleet.sh,line=%s,title=fleet test failed::%s\n' "${BASH_LINENO[0]}" "${msg//$'\n'/%0A}"
    fi
  fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE

# The "quit requested" line keryx's daemon logs (daemon.log, JSON lines) within
# SLACK seconds of epoch AT, which `keryx off` writes right after config.json.
keryx_quit_event() { # AT SLACK [LOG...]
  local at=$1 slack=$2 f
  shift 2
  local -a logs=()
  if (( $# )); then
    logs=("$@")
  else
    for f in "$real_home/.local/state/keryx/log/daemon.log" \
             "$real_home/.local/state/keryx/log/daemon.log.1"; do
      [[ -r $f ]] && logs+=("$f")
    done
  fi
  (( ${#logs[@]} )) || return 1
  # Line by line (-R, fromjson?), so a line that is not JSON is skipped, not the end of the read.
  jq -n -R -r --argjson at "$at" --argjson slack "$slack" 'first(
    inputs | fromjson? | objects
    | select(.message? == "quit requested" and (.ts? | type) == "string")
    | (.ts | sub("\\.[0-9]+Z$"; "Z") | try fromdateiso8601 catch null) as $t
    | select($t != null and $t >= $at - $slack and $t <= $at + $slack)
    | "\(.ts) \(.message)"
  )' "${logs[@]}" 2>/dev/null
}

# The host's live keryx config is untouched. A change is let pass, with a note,
# only when it is keryx's own toggle off: no key but `enabled` (now false) differs from the copy
# taken at the start, and the daemon logged its quit within seconds of the write.
# A case that leaked into the file changes some other key, or none quits.
# FILE as keryx's json.loads reads it, one object and nothing after it: its keys
# but `enabled`, sorted; fails on anything else.
kiso_rest() { # FILE
  jq -cS -s 'if length == 1 and (.[0] | type) == "object" then .[0] | del(.enabled) else error end' "$1" 2>/dev/null
}

check_keryx_isolation() { # [CFG ORIG_SUM ORIG_COPY LOG NAME]
  local cfg=${1:-$real_keryx_config} orig_sum=${2:-$real_keryx_sum} orig=${3:-$real_keryx_copy}
  local name=${5:-"#273: no case touched AJ's own keryx config"} cur_sum mtime event
  cur_sum=$(sha256sum "$cfg" 2>/dev/null | cut -d' ' -f1)
  local was now
  if [[ "$cur_sum" != "$orig_sum" ]] && was=$(kiso_rest "$orig") && now=$(kiso_rest "$cfg") && [[ $was == "$now" ]] &&
    [[ $(jq -s '.[0].enabled' "$cfg" 2>/dev/null) == false ]] &&
    mtime=$(stat -c %Y -- "$cfg" 2>/dev/null) &&
    event=$(keryx_quit_event "$mtime" 5 ${4:+"$4"}) && [[ -n $event ]]; then
    printf '  skip %s: AJ turned keryx off mid-run (only "enabled" changed; %s)\n' "$name" "$event"
    return 0
  fi
  check "$name" "$cur_sum" "$orig_sum"
}

# shellcheck source=fleet/lib.sh
. "$here/lib.sh"

t new-session -d -s fleet -x 200 -y 50 "sleep 100000"
t set -g default-size 200x50

# A fake pane started with STATE (JSON); prints its pane id. Its log is $work/<name>.log.
pane() { # NAME STATE-JSON
  printf '%s' "$2" >"$work/$1.json"
  : >"$work/$1.log"
  t new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/$1.json $work/$1.log"
}
# Gives a fake pane a new state and waits until it is on the screen (#674: a fixed 0.4 s
# was too short on a busy runner, and what followed read the old screen).
state() { # NAME STATE-JSON
  local mark=$BASHPID.$EPOCHREALTIME got="" end=$((SECONDS + 30)) rest=${2#"{"}
  [[ $rest == "}" ]] || rest=,$rest
  printf '{"mark":"%s"%s' "$mark" "$rest" >"$work/$1.json.new"
  mv -f -- "$work/$1.json.new" "$work/$1.json"
  until { read -r got <"$work/$1.json.drawn"; } 2>/dev/null; [[ $got == "$mark" ]]; do
    (( SECONDS < end )) || { check "state: $1 drew its new state" "not in 30 s" yes; return 0; }
    sleep 0.02
  done
}
events() { cat "$work/$1.log"; }
settle() { sleep 0.6; }
# Locks held by order, not for a time a slow PC outlasts (#1046).
# COMMAND, run while this suite holds LOCK: from before its start until it is done. One that waits
# with no limit gets the lock after 5 min, and a line in its output that says so.
while_held() { # LOCK COMMAND...
  local fd rc free _
  exec {fd}>>"$1"; flock "$fd"
  rm -f -- "$work/held-done"
  { for _ in $(seq 1500); do [[ -d $work && ! -e $work/held-done ]] || exit; sleep 0.2; done
    echo "let go after 5 min: ${*:2} still ran with $1 held"; flock -u "$fd"; } & free=$!
  "${@:2}"; rc=$?
  : >"$work/held-done"; wait "$free"
  flock -u "$fd"; exec {fd}>&-
  return "$rc"
}
# A flock for a command's PATH: it adds a line to $work/asked each time the command asks for ASK_LOCK with
# options that match ASK_OPTS, then runs the real one. All the command does before that is then done.
mkdir -p "$work/askbin"
cat >"$work/askbin/flock" <<EOF
#!/usr/bin/env bash
if [[ "\${*:1:\$#-1}" == \$ASK_OPTS ]]; then
  for a; do # the lock as a descriptor, or as a file
    [[ "/proc/\$\$/fd/\$a" -ef "\$ASK_LOCK" || \$a -ef "\$ASK_LOCK" ]] && { echo >>"$work/asked"; break; }
  done
fi
exec $(command -v flock) "\$@"
EOF
chmod +x "$work/askbin/flock"
asked() { # N: wait until the lock was asked for N times
  local _
  for _ in $(seq 1200); do
    (( $(cat "$work/asked" 2>/dev/null | wc -l) >= $1 )) && return
    [[ -d $work ]] || return 1 # the suite was ended
    sleep 0.1
  done
  return 1
}
# COMMAND, which asks for LOCK with OPTIONS while this suite holds it; CHANGE is made once
# it has asked, and then the lock is let go. One that never asks so is a failure of its own.
changed_at_lock() { # CHANGE OPTIONS LOCK COMMAND...
  local fd rc change
  rm -f -- "$work/asked"
  exec {fd}>>"$3"; flock "$fd"
  { asked 1; [[ -d $work ]] || exit; "$1"; flock -u "$fd"; } & change=$!
  ASK_OPTS=$2 ASK_LOCK=$3 PATH="$work/askbin:$PATH" "${@:4}"; rc=$?
  [[ -s $work/asked ]] || check "$1: the command asked for ${3##*/} with flock $2" "never" "asked"
  echo >>"$work/asked" # ends the wait of one that never asked
  wait "$change"; exec {fd}>&-
  return "$rc"
}
# Wait until tmux has collected the end of a pane's process: its status or signal
# is set. pane_dead alone says only that the terminal closed: tmux before 3.6 can
# miss the exit then, until a SIGCHLD makes it look again (#867).
pane_ended() { # PANE [SOCKET]
  local s=${2:-$FLEET_SOCK} by=$((SECONDS + 30)) srv
  srv=$(tmux -L "$s" display -p '#{pid}')
  until [[ -n $(tmux -L "$s" display -p -t "$1" '#{pane_dead_status}#{pane_dead_signal}' 2>/dev/null) ]] || ((SECONDS >= by)); do
    kill -s CHLD "$srv" 2>/dev/null; sleep 0.1
  done
}
# A delivery can report sent before the fake starts the turn it submitted; wait for that
# turn, so a state written next is not overwritten by it.
turn_started() { # NAME
  local _
  for _ in $(seq 100); do
    [[ $(jq -r '.busy // false' "$work/$1.json" 2>/dev/null) == true ]] && return
    sleep 0.05
  done
  echo "turn_started: $1 never went busy" >&2
}
# A mock launcher reports only once its new pane drew TEXT, as launch.sh does before it
# reports NOT-DELIVERED; a pane that never draws it is written to drawn.timeouts.
cat >"$work/drawn.sh" <<EOF
#!/usr/bin/env bash
for _ in \$(seq 100); do
  tmux -L "$FLEET_SOCK" capture-pane -p -t "\$1" 2>/dev/null | grep -qF -- "\$2" && exit 0
  sleep 0.05
done
echo "\$1 never drew: \$2" >>"$work/drawn.timeouts"
EOF
chmod +x "$work/drawn.sh"
reading() { # DIR LABEL FIVE_HOUR_PCT MTIME: a usage reading for account DIR
  # A case that sets an account's reading starts with no limit seen on it.
  rm -f -- "$FLEET_STATE/limited/${1:?}".five "$FLEET_STATE/limited/${1:?}".seven
  jq -n --arg l "$2" --argjson u "$3" --argjson r "$(( $(date +%s) + 3600 ))" \
    '{label: $l, windows: {five_hour: {used_percentage: $u, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/$1/s.json"
  touch -d "@$4" "$KLEPSYDRA_DIR/accounts/$1/s.json"
}
resume() { FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW
# A registered session, live in pane $1 by klepsydra's fleet file.
SID=11111111-2222-4333-8444-555555555555
mkdir -p "$KLEPSYDRA_DIR/fleet"
live() { jq -c -n --arg p "$1" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/${2:-$SID}.json"; }
logged() { jq -r --arg m "$1" 'select(.message | contains($m)) | .pane' "$FLEET_LOG" 2>/dev/null | tr '\n' ' '; }

# Files that groups share are written here, before the first group. A shard starts with a copy
# of this setup, so the whole suite and a shard hold the same files.
printf 'the brief body\n' >"$work/brief.src"
printf 'Do the thing.\nThen the other thing.\n' >"$work/task.src"
printf 'one\ntwo\nthree\n' >"$work/three.txt"
printf 'handoff\n' >"$work/HEPH.md"
: >"$work/rec.log"
: >"$work/launcher-bg"

echo "reset times"
now=$(TZ=America/New_York date -d '2026-10-28 22:00' +%s)
at() { TZ=America/New_York date -d "@$(reset_epoch "$1" "$now")" '+%F %H:%M'; }
check "time only, past: tomorrow" "$(at 'You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)')" "2026-10-29 13:10"
check "status line, no zone" "$(TZ=America/New_York at '⚠ Usage limit reached · limit resets 4:10am')" "2026-10-29 04:10"
check "time only, ahead: today" "$(TZ=America/New_York at 'resets 11:30pm')" "2026-10-28 23:30"
check "dated weekly banner (10-28 bug: read as Thu 00:00)" "$(at 'You'"'"'ve hit your weekly limit · resets Nov 2, 1pm (America/New_York)')" "2026-11-02 13:00"
check "dated with minutes" "$(at 'resets Nov 2, 1:30pm (America/New_York)')" "2026-11-02 13:30"
check "another zone (London is GMT again on Nov 2; New York is EST)" "$(at 'resets Nov 2, 1pm (Europe/London)')" "2026-11-02 08:00"
now=$(TZ=America/New_York date -d '2026-12-30 10:00' +%s)
check "a date past the new year" "$(at 'resets Jan 3, 9am (America/New_York)')" "2027-01-03 09:00"
check "no reset named" "$(reset_epoch 'nothing here' "$now" || echo none)" "none"
now=$(TZ=America/New_York date -d '2027-01-01 00:30' +%s)
check "#265 review: a dated reset just before the new year, read after it, is last year's" "$(at 'resets Dec 31, 11pm (America/New_York)')" "2026-12-31 23:00"
now=$(TZ=America/New_York date -d '2026-10-31 22:00' +%s)
check "#265 review: tomorrow across the clock change keeps the wall-clock time" "$(TZ=America/New_York at 'resets 2am')" "2026-11-01 02:00"
now=$(TZ=America/New_York date -d '2026-11-03 01:00' +%s)
check "#265 review 2: a time-only reset up to a day ahead stays ahead (a weekly one is dated only past 24 h)" "$(TZ=America/New_York at 'resets 11pm')" "2026-11-03 23:00"
now=$(TZ=America/New_York date -d '2026-03-07 21:00' +%s)
check "#265 review 3: tomorrow's 2:30am, which the spring-forward skips, fails rather than reading as now" \
  "$(TZ=America/New_York reset_epoch 'resets 2:30am' "$now"; echo "rc=$?")" "rc=1"
check "#265 review 4: a dated reset at a skipped time fails too" \
  "$(TZ=America/New_York reset_epoch 'resets Mar 8, 2:30am (America/New_York)' "$now"; echo "rc=$?")" "rc=1"
now=$(TZ=America/New_York date -d '2026-03-08 00:30' +%s)
check "#265 review 4: and so does today's, read before the clock change" \
  "$(TZ=America/New_York reset_epoch 'resets 2am' "$now"; echo "rc=$?")" "rc=1"
now=$(TZ=America/New_York date -d '2026-11-02 18:50' +%s)
check "#265 review: with a 19 h roll (the doctor's), a reset 6 h past is today's" \
  "$(TZ=America/New_York date -d "@$(reset_epoch 'resets 12:40pm' "$now" 68400)" '+%F %H:%M')" "2026-11-02 12:40"
now=$(TZ=America/New_York date -d '2026-12-30 10:00' +%s)
check "the last reset on screen wins" "$(TZ=America/New_York date -d "@$(reset_epoch $'resets 1pm\nresets 3pm' "$now")" +%H:%M)" "15:00"

echo "reading the screen"
p=$(pane read '{"above":["hello"]}'); settle
s=$(screen "$p")
check "an empty prompt reads empty (the dim placeholder is not text)" "[$(input_text "$s")]" "[]"
check "and idle" "$(idle_empty "$s" && echo yes)" "yes"
check "#900: the 2.1.352 Remote Control menu (esc to close) counts as settled" \
  "$(rc_settled "$(<"$here/../hooks/fixtures/pane-rc-menu-2.1.352.txt")" && echo yes)" "yes"
check "#900: and the 2.1.316 footer still does" \
  "$(rc_settled $'  Remote Control\n\n  Enter to select · Esc to continue' && echo yes)" "yes"
check "#900: an idle prompt without the menu or the connect line does not" \
  "$(rc_settled "$(<"$here/../hooks/fixtures/pane-idle-2.1.302.txt")" || echo no)" "no"
# #905 review: one predicate reads the menu for rc_settled and remote_control: its footer a
# whole line among the last 4 that are not blank, with no input box, read without escapes.
rcm() { if rc_menu "$1"; then ((RC_CONTINUE)) && echo continue || echo escape; else echo none; fi; } # SCREEN
rc_new='  ↑/↓ to navigate · enter to select · esc to close' rc_old='  Enter to select · Esc to continue'
rc_box=$'────\n❯ \n────\n  ⏵⏵ bypass permissions on'
rc_opts=$'  Remote Control\n\n    Disconnect this session\n    Show QR code   Scan with your phone\n  ❯ Continue'
rc_dis=$'  Remote Control\n\n  ❯ Disconnect this session\n    Show QR code   Scan with your phone\n    Continue'
check "#905 review: the 2.1.352 menu, as captured" "$(rcm "$(<"$here/../hooks/fixtures/pane-rc-menu-2.1.352.txt")")" "continue"
check "#905 review: the 2.1.316 menu" "$(rcm "⏺ done"$'\n────\n'"$rc_opts"$'\n'"$rc_old")" "continue"
check "#905 review: either footer quoted in the transcript over the box is no menu" \
  "$(rcm "⏺ the menu reads:"$'\n'"$rc_new"$'\n'"$rc_box") $(rcm "⏺ the menu reads:"$'\n'"$rc_old"$'\n'"$rc_box")" "none none"
check "#905 review: nor the footer typed in the input box (its second line)" \
  "$(rcm $'⏺ done\n────\n❯ note\n'"${rc_new}"$'\n────\n  ⏵⏵ bypass permissions on')" "none"
check "#905 review: nor esc to closed, nor the footer inside a line of prose" \
  "$(rcm "$rc_opts"$'\n'"${rc_new}d") $(rcm "$rc_opts"$'\n'"  the menu says enter to select · esc to close")" "none none"
check "#905 review: escapes around and inside its words are read through" \
  "$(rcm "$rc_opts"$'\n  \e[2m↑/↓ to navigate · \e[0men\e[1mter\e[0m to select · esc to \e[2mclose\e[0m')" "continue"
check "#905 review: a half-drawn menu (no footer yet) is none, the footer quoted far above it too" \
  "$(rcm "$rc_opts") $(rcm "$rc_new"$'\n────\n'"$rc_opts")" "none none"
check "#905 review: rc_settled waits on a half-drawn menu under a quoted footer" \
  "$(rc_settled "$rc_new"$'\n────\n'"$rc_opts" || echo waits)" "waits"
check "#905 review: the ❯ on Disconnect is Escape, a prompt \"❯ Continue\" in the transcript above it no matter" \
  "$(rcm $'❯ Continue\n⏺ ok\n────\n'"$rc_dis"$'\n'"$rc_new")" "escape"
# 2.1.341 put dialogs' key hints in lower case: the limit menu's and the /exit dialog's too.
check "#905 review: the limit menu and the /exit dialog with lower-case key hints" \
  "$(limit_menu $'  ❯ 1. Stop and wait for limit to reset\n    2. Upgrade your plan\n  enter to confirm · esc to cancel' && echo menu) $(exit_dialog $'   Background work is running\n   ❯ 1. Exit and stop tasks\n   enter to confirm · esc to cancel' && echo dialog)" \
  "menu dialog"
t send-keys -t "$p" -l "a note from AJ"; settle
check "a typed line" "$(input_text "$(screen "$p")")" "a note from AJ"
t send-keys -t "$p" C-u
t load-buffer -b x "$work/three.txt"; t paste-buffer -p -d -b x -t "$p"; settle
check "a pasted block shows as its marker" "$(input_text "$(screen "$p")")" "[Pasted text #1 +3 lines]"
t send-keys -t "$p" C-u
state read '{"above":["x"],"busy":true}'
check "the spinner is a running turn" "$(busy "$(screen "$p")" && echo yes)" "yes"
state read '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'
check "the limit as the last thing printed" "$(limit_line "$(screen "$p")")" "  ⎿  You've hit your session limit · resets 1:10pm (America/New_York)"
state read '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm","a","b","c","d","e","f","g"]}'
check "an old limit far above the prompt is not one" "$(limit_line "$(screen "$p")" || echo none)" "none"
state read '{"above":["x"],"below":["  ⚠ Usage limit reached · limit resets 4:10am"]}'
check "the status line banner" "$(limit_line "$(screen "$p")")" "  ⚠ Usage limit reached · limit resets 4:10am"
# Claude Code 2.1.316 names the window: each name in its label map, and near misses.
for w in "5-hour limit" "weekly limit" "Opus limit" "Sonnet limit" "Fable limit" "usage credit limit" "limit"; do
  state read "{\"above\":[\"  ⎿  You've hit your $w · resets 12:40pm\",\"\",\"\"]}"
  check "#263: \"You've hit your $w\" is a limit" "$(limit_line "$(screen "$p")" | grep -c "hit your $w")" "1"
done
state read '{"above":["  ⎿  You'"'"'ve hit your 5-hour limit · resets 12:40pm","❯ The usage limit has reset. Please continue.","● Queue is empty"]}'
check "#265 review: a limit followed by a prompt sent after it is past" "$(limit_line "$(screen "$p")" || echo none)" "none"
state read '{"above":["❯ a note","  ⎿  You'"'"'ve hit your 5-hour limit · resets 12:40pm"]}'
check "#265 review: a limit that answered the last prompt is current" "$(limit_line "$(screen "$p")" | grep -c '5-hour limit')" "1"
state read '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","❯ /rate-limit-options","  ⎿  Claude Code will continue automatically at 1:10pm"]}'
check "#265 review 2: Claude Code's own /rate-limit-options after the limit leaves it current" "$(limit_line "$(screen "$p")" | grep -c 'session limit')" "1"
state read '{"above":["  ⎿  You'"'"'ve hit your fast limit · resets in 3m","",""]}'
check "#265 review: the /fast dialog's limit is no usage limit" "$(limit_line "$(screen "$p")" || echo none)" "none"
state read '{"above":["  ⎿  You'"'"'ve hit your org'"'"'s monthly spend limit · your 5-hour limit resets 1pm","",""]}'
check "#265 review: a three-word name with an apostrophe is a limit" "$(limit_line "$(screen "$p")" | grep -c 'spend limit')" "1"
check "#265 review: LIMIT_RE has no {m,n} interval (mawk ignores one)" "$(grep -c '[{][0-9]' <<<"$LIMIT_RE")" "0"
for w in "I think you hit your stride on the limits" "You've hit your limits page" "Then you've hit your weekly limits"; do
  state read "{\"above\":[\"$w\",\"\",\"\"]}"
  check "#263: \"$w\" is no limit" "$(limit_line "$(screen "$p")" || echo none)" "none"
done
# #836 review: only Claude Code's own result line, on an idle screen, is an expired login.
lg=$'Login expired · Run /login to sign in again'
lg_case() { state read "$1"; login_screen "$(screen "$p")" && echo login || echo none; } # STATE-JSON
check "#836 review: an expired login's result line under the last prompt is one" \
  "$(lg_case "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ hi", $l]}')")" "login"
check "#836 review: a reply quoting it, a prompt echoing it or its continuation, is none" \
  "$(lg_case "$(jq -nc --arg l "⏺ The worker said: $lg" '{above: [$l, "", ""]}')") $(lg_case "$(jq -nc --arg l "❯ AJ pasted: $lg" '{above: [$l]}')") $(lg_case "$(jq -nc --arg l "  please run /login on the rit folder" '{above: ["❯ a note", $l]}')")" \
  "none none none"
lge=$(printf 'AJ says the other pane read:\n⎿  %s\nCarry on.\n' "$lg" >"$work/lge.txt"; echo_of "$work/lge.txt")
lg_echo() { state read "$1"; login_screen "$(screen "$p")" "$lge" && echo login || echo none; } # STATE-JSON
check "#836 review 2: a prompt's echoed column-0 line, then a reply, is no login with the prompt's echo given (launch.sh and deliver)" \
  "$(lg_echo "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ AJ says the other pane read:", $l, "  Carry on.", "⏺ ok"]}')") $(lg_case "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ AJ says the other pane read:", $l, "  Carry on.", "⏺ ok"]}')")" \
  "none login"
check "#836 review 2: Claude Code's own line under that echo still is" \
  "$(lg_echo "$(jq -nc --arg l "  ⎿  $lg" --arg r "  ⎿  $lg, or re-authenticate" '{above: ["❯ AJ says the other pane read:", $l, "  Carry on.", $r]}')")" "login"
check "#836 review: nor one above a running turn" \
  "$(lg_case "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ hi", $l], busy: true}')")" "none"
check "#836 review: a limit beside it wins (as in launch.sh); one before the last prompt does not" \
  "$(lg_case "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ hi", $l, "  ⎿  You'"'"'ve hit your weekly limit · resets Dec 16, 1pm"]}')") $(lg_case "$(jq -nc --arg l "  ⎿  $lg" '{above: ["❯ hi", "  ⎿  You'"'"'ve hit your weekly limit · resets Dec 16, 1pm", "❯ next", $l]}')")" \
  "none login"
state read '{"above":["x"],"menu":"limit"}'
check "a menu hides the input box" "$(has_input_box "$(screen "$p")" && echo box || echo none)" "none"
t kill-window -t "$p"

echo "limits from events (#311)"
# A session the fleet hook recorded at STATE (default: a StopFailure rate_limit), in pane PANE.
stop_file() { # SID PANE STATE_AT ACCOUNT MESSAGE [STATE REASON]
  jq -c -n --arg p "$2" --argjson at "$3" --arg a "$4" --arg m "$5" --arg st "${6:-error}" --arg r "${7:-rate limit}" \
    '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: $st, reason: $r, state_at: $at, error: $m}
     + (if $a == "" then {} else {account: {id: $a, label: "Ev"}} end)' >"$KLEPSYDRA_DIR/fleet/$1.json"
}
# A usage reading for account ID: each window's percentage used and reset.
win() { # ID FIVE_PCT FIVE_RESET [SEVEN_PCT SEVEN_RESET]
  mkdir -p "$KLEPSYDRA_DIR/accounts/$1"
  jq -n --argjson fp "$2" --argjson fr "$3" --arg sp "${4:-}" --arg sr "${5:-}" \
    '{label: "Ev", windows: ({five_hour: {used_percentage: $fp, resets_at: $fr}}
      + (if $sp == "" then {} else {seven_day: {used_percentage: ($sp | tonumber), resets_at: ($sr | tonumber)}} end))}' \
    >"$KLEPSYDRA_DIR/accounts/$1/ev.json"
}
evn=$(TZ=America/New_York date -d '2026-10-28 12:00' +%s)
E1=aaaaaaaa-0000-4000-8000-000000000311
L5='  ⎿  You'"'"'ve hit your 5-hour limit · resets 1:10pm (America/New_York)'
LW='  ⎿  You'"'"'ve hit your weekly limit · resets Nov 2, 1pm (America/New_York)'
ev() { limit_event %9001 || echo none; }
stop_file "$E1" %9001 "$evn" ev1 "$L5"; win ev1 100 $((evn + 4000))
check "a spent window's resets_at dates the stop, not the message's text" "$(ev)" "$((evn + 4000))"$'\t'"$L5"
win ev1 60 $((evn + 4000))
check "a window not yet shown spent: the one the message names" "$(ev)" "$((evn + 4000))"$'\t'"$L5"
stop_file "$E1" %9001 "$evn" ev1 "$LW"; win ev1 30 $((evn + 4000)) 100 $((evn + 200000))
check "a weekly stop: the weekly window's reset" "$(ev | cut -f1)" "$((evn + 200000))"
win ev1 100 $((evn + 4000)) 100 $((evn + 200000))
check "both spent: the later reset" "$(ev | cut -f1)" "$((evn + 200000))"
stop_file "$E1" %9001 "$evn" ev1 "API Error: Rate limit reached"; win ev1 60 $((evn + 4000))
check "a passing API rate limit with room left parks nothing" "$(ev)" "none"
win ev1 100 $((evn + 4000))
check "the same error with the window spent is a limit" "$(ev | cut -f1)" "$((evn + 4000))"
old=$((evn - 3 * 86400))
stop_file "$E1" %9001 "$old" ev1 "$L5"
check "a stop older than the account's window: its own text, read from the stop's day" \
  "$(TZ=America/New_York date -d "@$(ev | cut -f1)" '+%F %H:%M')" "2026-10-25 13:10"
stop_file "$E1" %9001 "$evn" ev1 '  ⎿  You'"'"'ve hit your fast limit · resets in 3m'
check "the /fast limit is no usage limit" "$(ev)" "none"
stop_file "$E1" %9001 "$evn" ev1 "$L5" working null
check "a prompt since (working) clears it" "$(ev)" "none"
eve=$(TZ=America/New_York date -d '2026-10-28 19:00' +%s)
stop_file "$E1" %9001 "$eve" ev-none '  ⎿  You'"'"'ve hit your weekly limit · resets 3pm (America/New_York)'
check "a time-only reset 20 h after the stop is the next day's, never before the stop" \
  "$(TZ=America/New_York date -d "@$(ev | cut -f1)" '+%F %H:%M')" "2026-10-29 15:00"
login a; printf '{"oauthAccount":{"accountUuid":"ev-new"}}\n' >"$FLEET_DEFAULT_JSON"
stop_file "$E1" %9001 "$evn" ev1 "$L5"; win ev1 100 $((evn + 4000))
check "a /login in the pane's folder since: the old account's readings date nothing, the text does" "$(ev | cut -f1)" "$((evn + 4200))"
printf '{"oauthAccount":{"accountUuid":"ev1"}}\n' >"$FLEET_DEFAULT_JSON"
check "the same account still logged in: its reading dates it" "$(ev | cut -f1)" "$((evn + 4000))"
logout a; rm -f -- "${FLEET_DEFAULT_JSON:?}" # as before this case: never logged in
# A model's own weekly limit dates itself; the all-models week, not spent, is another window.
stop_file "$E1" %9001 "$evn" ev1 '  ⎿  You'"'"'ve hit your Opus weekly limit · resets Oct 30, 1pm (America/New_York)'
win ev1 30 $((evn + 4000)) 61 $((evn + 200000))
check "#313 review 2: a weekly window that disagrees with the stop's own dated reset does not date it" \
  "$(TZ=America/New_York date -d "@$(ev | cut -f1)" '+%F %H:%M')" "2026-10-30 13:00"
stop_file "$E1" %9001 "$evn" ev1 '  ⎿  You'"'"'ve hit your Opus weekly limit · resets Nov 2, 1pm (America/New_York)'
win ev1 30 $((evn + 4000)) 61 $((evn + 172800))
check "#313 review 3: nor one that ends days before it" "$(TZ=America/New_York date -d "@$(ev | cut -f1)" '+%F %H:%M')" "2026-11-02 13:00"
# Heph's pane is no row; its folder is his own (orchestrator.config), not the default.
had_b=0; [[ -d $work/cfg-b ]] && had_b=1
login a; login b; printf '{"oauthAccount":{"accountUuid":"ev1"}}\n' >"$work/cfg-b/.claude.json"
printf '%%9001\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$work/cfg-b" >"$FLEET_STATE/orchestrator.config"
stop_file "$E1" %9001 "$evn" ev1 "$L5"; win ev1 100 $((evn + 4000))
check "#313 review 2: Heph's stop is dated by the account on his own folder" "$(ev | cut -f1)" "$((evn + 4000))"
logout a; logout b; rm -f -- "${FLEET_DEFAULT_JSON:?}" "$work/cfg-b/.claude.json" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.config"
# The second folder as it was: a folder login made would be one the doctor checks.
(( had_b )) || rm -rf -- "${work:?}/cfg-b"
stop_file "$E1" %9001 "$evn" ev-none "$L5"
check "no reading: the message's reset" "$(ev | cut -f1)" "$((evn + 4200))"
stop_file "$E1" %90010 "$evn" ev1 "$L5"
check "a file naming pane %90010 is no session of pane %9001" "$(ev)" "none"
E2=aaaaaaaa-0000-4000-8000-000000000312
EL=aaaaaaaa-0000-4000-8000-000000000310
stop_file "$E1" %9001 "$evn" ev1 "$L5"
ln -s "$KLEPSYDRA_DIR/fleet/$E1.json" "$KLEPSYDRA_DIR/fleet/$EL.json"
check "a link to a session file is no second session" "$(ev | cut -f1)" "$((evn + 4000))"
cp "$KLEPSYDRA_DIR/fleet/$E1.json" "$KLEPSYDRA_DIR/fleet/$E2.json"
check "two live files naming the pane are no answer" "$(ev)" "none"
rm -f -- "$KLEPSYDRA_DIR/fleet/$EL.json" "$KLEPSYDRA_DIR/fleet/$E2.json" "$KLEPSYDRA_DIR/fleet/${E1:?}.json"

: >"$FLEET_LOG"
p=$(pane evlim '{"above":["work"],"on_submit":"busy"}'); settle
stop_file "$E1" "$p" "$evn" ev1 "$L5"; win ev1 100 $((evn + 4000))
resume "$evn"
check "a limit the screen no longer shows is seen from the hook's record, dated by resets_at" \
  "$(jq -r 'select(.message == "limit seen") | [.pane, .from, .resets] | join(" ")' "$FLEET_LOG")" \
  "$p event $(date -d "@$((evn + 4000))" '+%a %F %H:%M')"
check "nothing is typed before that reset" "$(events evlim)" ""
resume "$((evn + 4000 + 130))"
check "and it resumes at the reading's reset, before the message's 1:10pm" "$(has "$(events evlim)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p"
rm -f -- "$KLEPSYDRA_DIR/fleet/${E1:?}.json"
rm -rf -- "${KLEPSYDRA_DIR:?}/accounts/ev1"
: >"$FLEET_LOG"

echo "resume: limits, resets and accounts"
reading a Personal 40 1000
LIMIT='  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)'
p=$(pane lim "{\"above\":[\"work\",\"$LIMIT\"],\"on_submit\":\"busy\"}"); settle
noon=$(TZ=America/New_York date -d '2026-10-28 12:00' +%s)
resume "$noon"
check "a limit is seen and logged with its pane, account and reset" \
  "$(jq -r 'select(.message == "limit seen") | [.pane, .account, .resets] | join(" ")' "$FLEET_LOG")" "$p Personal Wed 2026-10-28 13:10"
check "#319: a folder with no known login marks no account" "$(ls "$FLEET_STATE/limited" 2>/dev/null)" ""
p2=$(pane unreg "{\"above\":[\"work\",\"$LIMIT\"]}"); settle; login a
resume "$noon"
check "#319: nor does a pane no row names (its folder is a guess)" "$(ls "$FLEET_STATE/limited" 2>/dev/null)" ""
check "#322 review 3: and its limit-seen line names no mark" \
  "$(jq -r --arg p "$p2" 'select(.message == "limit seen" and .pane == $p) | .marked' "$FLEET_LOG")" "none"
logout a; rm -f -- "${FLEET_DEFAULT_JSON:?}"; t kill-window -t "$p2"
check "nothing is typed before the reset" "$(events lim)" ""
resume "$(( noon + 3600 + 600 + 130 ))"
check "after the reset, the continue message goes in and starts a turn" "$(has "$(events lim)" "SUBMIT The usage limit has reset.")" "yes"
check "logged as resumed, with the turn started" "$(jq -r 'select(.message == "resumed with the continue message") | .started' "$FLEET_LOG")" "yes"
t kill-window -t "$p"
: >"$FLEET_LOG"
LIMIT5='  ⎿  You'"'"'ve hit your 5-hour limit · resets 1:10pm (America/New_York)'
p=$(pane lim5 "{\"above\":[\"work\",\"$LIMIT5\"],\"on_submit\":\"busy\"}"); settle
resume "$noon"
check "#263: the 2.1.316 wording is seen as a limit, with its reset" \
  "$(jq -r 'select(.message == "limit seen") | [.pane, .resets] | join(" ")' "$FLEET_LOG")" "$p Wed 2026-10-28 13:10"
check "#263: each pass says what it saw, in resume.beat for the doctor" "$(sed 's/ at=.*//' "$FLEET_STATE/resume.beat")" "panes=2 limited=1 limited_panes=$p"
check "#263: and logs it when it changes" "$(jq -r 'select(.message == "pass") | [.limited_count, .limited] | join(" ")' "$FLEET_LOG" | tail -1)" "1 $p"
resume "$noon"
check "#263: an unchanged pass is not logged again" "$(jq -c 'select(.message == "pass")' "$FLEET_LOG" | wc -l)" "1"
resume "$(( noon + 3600 + 600 + 130 ))"
check "#263: and it is resumed after the reset" "$(has "$(events lim5)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p"

: >"$FLEET_LOG"
p=$(pane banner '{"above":["work"],"below":["  ⚠ Usage limit reached · limit resets 4:10am"]}'); settle
early=$(TZ=America/New_York date -d '2026-10-29 03:00' +%s)
resume "$early"
state banner '{"above":["work"],"below":["  ⏵⏵ bypass permissions on"]}'
resume "$(( early + 3600 + 600 + 130 ))"
check "10-28: a pane seen limited whose banner cleared at the reset still resumes" "$(has "$(events banner)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p"

: >"$FLEET_LOG"
p=$(pane switch "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
resume "$noon"
check "no resume while the limited account is still active" "$(events switch)" ""
reading b RIT 10 2000
resume "$(( noon + 60 ))"
check "after AJ switches to an account with room, it resumes at once" "$(has "$(events switch)" "SUBMIT The usage limit has reset.")" "yes"
check "logged as a switch" "$(jq -r 'select(.message == "resumed with the continue message") | [.account, .switched] | join(" ")' "$FLEET_LOG")" "RIT 1"
t kill-window -t "$p"
reading b RIT 100 2000
p=$(pane full "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
reading a Personal 40 1000; reading b RIT 100 500
resume "$noon"
reading b RIT 100 3000
resume "$(( noon + 60 ))"
check "a switch to an account that is itself at 100% brings nothing" "$(events full)" ""
t kill-window -t "$p"
reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "resume: what AJ typed is never lost"
: >"$FLEET_LOG"
p=$(pane typed "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
t send-keys -t "$p" -l "AJ: also fix the footer"; settle
resume "$noon"
check "the typed line is logged while the pane waits" "$(jq -r 'select(.message | startswith("AJ typed")) | .text' "$FLEET_LOG")" "AJ: also fix the footer"
resume "$(( noon + 4330 ))"
check "at the reset it is sent as AJ typed it, with nothing typed over it" "$(events typed)" "SUBMIT AJ: also fix the footer"
check "and logged as started once the box let it go" "$(jq -r 'select(.message | startswith("resumed: sent what AJ typed")) | .started' "$FLEET_LOG")" "yes"
t kill-window -t "$p"

# The old limit banner over AJ's line is no sign the Enter landed.
: >"$FLEET_LOG"
p=$(pane typed_slow "{\"above\":[\"work\",\"$LIMIT\"],\"submit_delay\":6}"); settle
t send-keys -t "$p" -l "AJ: a slow Enter"; settle
resume "$noon"
FLEET_START_WAIT=1 resume "$(( noon + 4330 ))"
check "#573: an Enter the box has not taken yet is logged as not started" \
  "$(jq -r 'select(.message | startswith("resumed: sent what AJ typed")) | .started' "$FLEET_LOG")" "no"
t kill-window -t "$p"

: >"$FLEET_LOG"
p=$(pane vanish "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
t send-keys -t "$p" -l "AJ: the note that vanished on 10-28"; settle
resume "$noon"
state vanish "{\"above\":[\"work\",\"$LIMIT\"],\"clear\":true}"   # a /login redraw empties the prompt
reading b RIT 10 2000
resume "$(( noon + 60 ))"
check "10-28: a line that left the prompt unsent is typed again, not replaced by the continue message" \
  "$(events vanish)" $'PASTE 35\nSUBMIT AJ: the note that vanished on 10-28'
check "and logged as such" "$(logged "had left the prompt unsent")" "$p "
t kill-window -t "$p"
reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

: >"$FLEET_LOG"
p=$(pane vanish_slow "{\"above\":[\"work\",\"$LIMIT\"],\"submit_delay\":0.1}"); settle
t send-keys -t "$p" -l "AJ: the note that vanished on 10-28"; settle
resume "$noon"
state vanish_slow "{\"above\":[\"work\",\"$LIMIT\"],\"submit_delay\":0.1,\"clear\":true}"
reading b RIT 10 2000
resume "$(( noon + 60 ))"
check "#573: a slow redraw after Enter on a limited pane still sends no extra empty SUBMIT" \
  "$(events vanish_slow)" $'PASTE 35\nSUBMIT AJ: the note that vanished on 10-28'
t kill-window -t "$p"
reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

: >"$FLEET_LOG"
p=$(pane sent "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
t send-keys -t "$p" -l "AJ: sent while limited"; settle
resume "$noon"
state sent "{\"above\":[\"work\",\"❯ AJ: sent while limited\",\"$LIMIT\"],\"clear\":true}"  # AJ pressed Enter himself
resume "$(( noon + 4330 ))"
check "a line AJ already sent is not sent twice; the continue message follows it" "$(has "$(events sent)" "SUBMIT The usage limit has reset.") $(grep -c 'AJ: sent' "$work/sent.log")" "yes 0"
t kill-window -t "$p"

# #836 review 4: what goes in at the reset (the continue message, or AJ's line)
# is read for an expired login as deliver reads it (sent_login): a registered
# pane on cfg-b, at a limit, keeping a transcript as a live session does.
rs_had_b=0; [[ -d $work/cfg-b ]] && rs_had_b=1
rl_case() { # NAME ON_SUBMIT [STATE-JSON] [TYPED] [RECORD]: prints the resume's started=, cfg-b marked or not, AJ's lines, the ERROR lines
  local rp extra=${3:-}
  [[ -n $extra ]] || extra='{}'
  rm -rf -- "${FLEET_STATE:?}/login-expired"; mkdir -p "$FLEET_BRIEFING"
  printf '# Needs you\n\n## Needs you\n\n## Later\n' >"$FLEET_NEEDS_YOU"
  : >"$FLEET_LOG"
  jq -c --arg l "$LIMIT" --arg s "$2" '{above: ["work", $l], meta_first: true, on_submit: $s} + .' <<<"$extra" >"$work/$1.json"; : >"$work/$1.log"
  rp=$(t new-window -d -P -F '#{pane_id}' -t fleet: "env CLAUDE_CONFIG_DIR=$work/cfg-b python3 -I $fake $work/$1.json $work/$1.log --session-id $1-sid"); settle
  [[ -n ${5:-} ]] && printf '%s\n' "$5" >>"$work/cfg-b/projects/fake/$1-sid.jsonl"
  printf '%s\t%s\t%s\t%s-sid\t%s\t%s\n' "$rp" "$1" "$work/task.src" "$1" "$work" "$work/cfg-b" >>"$REGISTRY"
  [[ -n ${4:-} ]] && { t send-keys -t "$rp" -l "$4"; settle; }
  MOVE_MIN_S=999999 FRESH_AFTER_S=999999999 resume "$noon"
  MOVE_MIN_S=999999 FRESH_AFTER_S=999999999 resume "$(( noon + 4330 ))"
  printf '%s %s %s %s' "$(jq -r 'select(.message | startswith("resumed")) | .started' "$FLEET_LOG")" \
    "$(login_expired "$work/cfg-b" && echo marked || echo unmarked)" "$(grep -c 'login-expired:' "$FLEET_NEEDS_YOU")" \
    "$(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG" | grep -c '^login expired')"
  t kill-window -t "$rp" 2>/dev/null
  awk -F'\t' -v p="$rp" '$1 != p' "$REGISTRY" >"$REGISTRY.tmp"; mv -f -- "$REGISTRY.tmp" "$REGISTRY"
}
reading a Personal 40 1000
check "#836 review 4: a continue answered by a spinner, then an expired login: the folder marked, AJ told, logged" \
  "$(rl_case rl1 login '{"login_delay": 0.4}')" "login-expired marked 1 1"
check "#836 review 4: a continue answered by a turn marks nothing" "$(rl_case rl2 busy)" "yes unmarked 0 0"
check "#836 review 4: a continue answered by the limit again is a limit, as before" \
  "$(rl_case rl3 limit '{"limit_delay": 0.4}')" "yes unmarked 0 0"
check "#836 review 4: AJ's line sent at the reset, answered by an expired login: the folder marked, AJ told" \
  "$(rl_case rl4 login '{"login_delay": 0.4}' "AJ: carry on")" "login-expired marked 1 1"
# #836 review 5: a pane at a reset has answers from before the continue (the
# limit's at least); only the first one past where the transcript stood when
# Enter went in (sent_mark) decides, as for deliver (lqs5).
rl_login=$(jq -nc --arg t "$lg" '{type: "assistant", isApiErrorMessage: true, message: {content: [{type: "text", text: $t}]}}')
rl_reply=$(jq -nc '{type: "assistant", message: {content: [{type: "text", text: "ok"}]}}')
check "#836 review 5: an expired login from before the continue, then a turn: the turn decides, nothing marked" \
  "$(rl_case rl5 busy '' '' "$rl_login")" "yes unmarked 0 0"
check "#836 review 5: an expired login from before, then a spinner and an expired login again: login-expired" \
  "$(rl_case rl6 login '{"login_delay": 0.4}' '' "$rl_login")" "login-expired marked 1 1"
check "#836 review 5: an answer from before, then a spinner and an expired login: the new answer decides" \
  "$(rl_case rl7 login '{"login_delay": 0.4}' '' "$rl_reply")" "login-expired marked 1 1"
rm -rf -- "${FLEET_STATE:?}/login-expired" "$FLEET_NEEDS_YOU"; : >"$FLEET_LOG"
(( rs_had_b )) || rm -rf -- "${work:?}/cfg-b"

echo "resume: agy heartbeat and task state (#416)"
: >"$FLEET_LOG"
AGY_SID=aaaaaaaa-4444-4111-8222-333333333333
CLA_SID=bbbbbbbb-4444-4111-8222-333333333334
aproc=$work/agyproc
# The service takes the hook's lock in the suite's private state folder (KLEPSYDRA_STATE), never the real one.
aresume() { FLEET_PROC=$aproc resume "$1"; }
# A fake /proc: agy (pid 78910, start 4242) and the children listed after it,
# each "pid:comm:state" (a bash child is a tool call, npm an MCP server).
agytree() {
  local c pid comm st kids=""
  rm -rf -- "${aproc:?}"
  mkdir -p "$aproc/78910/task/78910"
  printf '78910 (agy) S 1 %s\n' "$(seq -s ' ' 2 18) 4242 $(seq -s ' ' 20 48)" >"$aproc/78910/stat"
  for c in "$@"; do
    IFS=: read -r pid comm st <<<"$c"
    mkdir -p "$aproc/$pid"
    printf '%s (%s) %s 78910 %s\n' "$pid" "$comm" "$st" "$(seq -s ' ' 2 48)" >"$aproc/$pid/stat"
    printf '%s\n' "$comm" >"$aproc/$pid/comm"
    kids+="$pid "
  done
  printf '%s' "$kids" >"$aproc/78910/task/78910/children"
}
# The session file the hook writes for agy, with FIELDS (jq) on top.
agyfile() {
  jq -c -n --arg p "$p_agy" "{v: 1, session_id: \"$AGY_SID\", engine: \"agy\", state: \"working\", reason: null,
    state_at: 1, written_at: 1, claude: {pid: 78910, start: 4242}, tmux: {pane: \$p}} | $1" >"$KLEPSYDRA_DIR/fleet/$AGY_SID.json"
}
afield() { jq -c "$1" "$KLEPSYDRA_DIR/fleet/$AGY_SID.json"; }
beat() { cat "$KLEPSYDRA_DIR/fleet/$1.beat" 2>/dev/null || echo none; }

p_agy=$(pane agybeat '{"above":["agy task running..."],"below":["esc to cancel"]}'); settle
printf '%s\tagy-worker\t%s\t%s\t/w\n' "$p_agy" "$work/agy.brief" "$AGY_SID" >>"$REGISTRY"
p_cla=$(pane clabeat '{"above":["claude working..."]}'); settle
printf '%s\tclaude-worker\t%s\t%s\t/w\n' "$p_cla" "$work/claude.brief" "$CLA_SID" >>"$REGISTRY"
jq -c -n --arg p "$p_cla" "{v: 1, session_id: \"$CLA_SID\", engine: \"claude\", state: \"working\", tmux: {pane: \$p}}" >"$KLEPSYDRA_DIR/fleet/$CLA_SID.json"
agytree
agyfile .

state agybeat '{"above":["⠋ Running command... 5s","agy task running..."],"below":["esc to cancel"]}'
aresume "$noon"
check "#416: agy's first screen writes its beat, named from its registry row" "$(beat "$AGY_SID")" "agy-worker"$'\t'"$((noon / 10))"
state agybeat '{"above":["⠙ Running command... 15s","agy task running...","tool executed: edits made"],"below":["esc to cancel"]}'
aresume "$((noon + 60))"
check "#416: a new line is progress: the beat moves" "$(beat "$AGY_SID")" "agy-worker"$'\t'"$(((noon + 60) / 10))"
# A frozen agent redraws its spinner, timer and colours; none of it is progress
# (Claude's glyphs, timers past 10 min, colour-only changes).
state agybeat '{"above":["\u001b[33m✻ Running command... (12m 3s)\u001b[0m","\u001b[2magy task running...\u001b[0m","tool executed: edits made"],"below":["esc to cancel"]}'
aresume "$((noon + 160))"
check "#416: spinner glyph, a 12 min timer and colour alone leave the beat where it was" "$(beat "$AGY_SID")" "agy-worker"$'\t'"$(((noon + 60) / 10))"
state agybeat '{"above":["⣟ Running command... (1000s)","agy task running...","tool executed: edits made"],"below":["esc to cancel"]}'
aresume "$((noon + 220))"
check "#416: ... and so does a 1000 s timer" "$(beat "$AGY_SID")" "agy-worker"$'\t'"$(((noon + 60) / 10))"

# A pane seen to hold Claude costs no process a pass while that Claude process
# runs, and is looked up again once it is gone: a Claude
# that exited may leave its pane to agy. A fake /proc holds the Claude process.
claproc=$work/claproc
mkdir -p "$claproc/78920"
printf '78920 (claude) S 1 %s\n' "$(seq -s ' ' 2 18) 4343 $(seq -s ' ' 20 48)" >"$claproc/78920/stat"
# The Claude session file as the hook writes it, its process in the fake /proc:
# the first pass resolves the pane and remembers that process.
jq -c '.claude = {pid: 78920, start: 4343}' "$KLEPSYDRA_DIR/fleet/$CLA_SID.json" >"$work/cla.json" &&
  mv -f "$work/cla.json" "$KLEPSYDRA_DIR/fleet/$CLA_SID.json"
# shellcheck disable=SC2016 # expanded by the inner bash
check "#416: a Claude pane's process is remembered from its own session file" \
  "$(FLEET_PROC=$claproc bash -c '. "$1/resume-at-reset.sh"; NOW=$2; update_heartbeat "$3" x; echo "${pane_claude[$3]:-none}"' _ "$here" "$noon" "$p_cla" 2>/dev/null)" "78920 4343"
# shellcheck disable=SC2016 # expanded by the inner bash
hbreach() { # PROC_ROOT: "looked up" when update_heartbeat went past its Claude cache
  FLEET_PROC=$1 bash -c '. "$1/resume-at-reset.sh"; NOW=$2
    pane_sid() { echo "looked up"; return 1; }
    pane_claude[$3]="78920 4343"; update_heartbeat "$3" x' _ "$here" "$noon" "$p_cla" 2>/dev/null
}
check "#416: a pane whose Claude still runs is not looked up again" "$(hbreach "$claproc")" ""
check "#416 r2: once that Claude process is gone, the pane is looked up again" "$(hbreach "$work/noproc")" "looked up"
if command -v strace >/dev/null; then
  # shellcheck disable=SC2016 # expanded by the inner bash
  hbforks() { # PASSES: the forks of that many update_heartbeat passes on the Claude pane
    FLEET_PROC=$claproc strace -f -qq -e trace=clone,clone3,fork,vfork -o "$work/hb.st" bash -c \
      '. "$1/resume-at-reset.sh"; NOW=$2; for ((i = 0; i < $4; i++)); do update_heartbeat "$3" x; done' \
      _ "$here" "$noon" "$p_cla" "$1" 2>/dev/null
    grep -cE '^[0-9]+ +(clone|clone3|fork|vfork)\(' "$work/hb.st"
  }
  hb1=$(hbforks 1) hb3=$(hbforks 3)
  # A strace that cannot trace (ptrace blocked) writes nothing: both counts 0.
  check "#416: strace saw the first pass fork" "$(( hb1 > 0 ))" 1
  check "#416: after its first pass, a Claude pane forks nothing a pass" "$(( hb3 - hb1 ))" 0
else
  echo "  skip #416 fork budget: no strace"
fi
# A Claude session beats from its own status line: a stale one is still left alone.
printf 'claude-tab\t%s\n' "$((noon / 10))" >"$KLEPSYDRA_DIR/fleet/$CLA_SID.beat"
state clabeat '{"above":["claude working...","new output"]}'
aresume "$((noon + 230))"
check "#416: a Claude pane's beat is the status line's alone, even 230 s old" "$(beat "$CLA_SID")" "claude-tab"$'\t'"$((noon / 10))"

# A live child shell is agy's task: working whatever the screen, on a pass
# whose screen did not change, with state_at moved.
agyfile '.state = "done"'
agytree 78911:bash:S 78912:npm:S
aresume "$((noon + 240))"
check "#416: a live call under agy reads working, on an unchanged screen; MCP servers do not count" \
  "$(afield '[.state, .reason, .shells_live, .state_at]')" "[\"working\",\"background\",1,$((noon + 240))]"
check "#656: the move is one state line in the wall's day log" \
  "$(cat "$KLEPSYDRA_DIR"/history/hook-*.jsonl 2>/dev/null | jq -c "select(.sid == \"$AGY_SID\") | [.t, .s]" | tail -n 1)" "[$((noon + 240)),\"working\"]"
check "#416 review 1: turn_done holds a move while agy's call runs" \
  "$(bash -c '. "$1/lib.sh"; turn_done "$2" >/dev/null && echo free || echo held' _ "$here" "$p_agy")" held
check "#416 review 1: and the watcher sees background work" \
  "$(bash -c '. "$1/lib.sh"; pane_background "$2" "$3" && echo out || echo none' _ "$here" "$p_agy" "$((noon + 240))")" out
# Busy footer, no child: the turn runs on; nothing changes.
agytree 78911:bash:Z 78912:npm:S
state agybeat '{"above":["⣟ Running command... 3s","agy task running..."],"below":["esc to cancel"]}'
aresume "$((noon + 250))"
check "#416: the call ended mid-turn (busy footer): still working, the turn's own, no call counted, its time as it was (#1191)" \
  "$(afield '[.state, .reason, .shells_live, .state_at]')" "[\"working\",null,0,$((noon + 240))]"
# And a call that starts in a turn at work: the reason comes and goes, the time stays (#1191).
agytree 78911:bash:S 78912:npm:S
aresume "$((noon + 252))"
check "#1191: a call that starts while it works moves no time" "$(afield '[.state, .reason, .shells_live, .state_at]')" "[\"working\",\"background\",1,$((noon + 240))]"
agytree 78911:bash:Z 78912:npm:S
aresume "$((noon + 253))"
# The status line alone (agy 1.5.12+) is no idle footer: eng_state decides, not ctx/5h text.
state agybeat '{"above":["⣟ Running command... 3s","agy task running..."],"below":["Gemini 4 Hydrogen (High) · ctx 3% · 5h 6% · 7d 95%"]}'
aresume "$((noon + 255))"
check "#416 review 9: a status line under a spinner is not idle" "$(afield '[.state, .reason]')" '["working",null]'
# Idle at the prompt with the child gone (a zombie is gone): done, its stale task with it.
agyfile '.state = "working" | .reason = "background" | .shells_live = 1 | .background = [{id: "t1", kind: "task", at: 1}]'
state agybeat '{"above":["Done! Everything resolved."],"below":["? for shortcuts"]}'
aresume "$((noon + 260))"
check "#416: idle, no live call: done, its listed task cleared, state_at moved" \
  "$(afield '[.state, .reason, .shells_live, (.background | length), .state_at]')" "[\"done\",null,0,0,$((noon + 260))]"
check "#968: the file it rewrote, which holds what was said, is its owner's alone" "$(stat -c %a "$KLEPSYDRA_DIR/fleet/$AGY_SID.json")" 600
check "#416 review 1: and turn_done frees the pane" \
  "$(bash -c '. "$1/lib.sh"; turn_done "$2" >/dev/null && echo free || echo held' _ "$here" "$p_agy")" free
# agy 1.5.17 with a status line: that line is the footer, and with no spinner
# or running task above it the prompt is idle.
agyfile '.state = "working" | .reason = "background" | .shells_live = 1'
agytree
state agybeat '{"above":["● Bash(sleep 40 && echo finished)","  done"],"below":["Gemini 4 Hydrogen (High) · ctx 3% · 5h 6% · 7d 95%"]}'
aresume "$((noon + 262))"
check "#416: agy 1.5.17 idle under its status line, no live call: done" "$(afield '[.state, .shells_live]')" '["done",0]'
state agybeat '{"above":["\u001b[33m● [18:58:51] sleep 40 && echo finished running\u001b[0m"],"below":["Gemini 4 Hydrogen (High) · ctx 3% · 5h 6% · 7d 95%"]}'
agyfile '.state = "working" | .reason = "background" | .shells_live = 1'
aresume "$((noon + 264))"
check "#416: ... but a coloured running-task line above it is a turn at work" "$(afield '[.state, .reason]')" '["working",null]'
# An agy asking AJ keeps its ask though a call runs.
agyfile '.state = "needs_you" | .reason = "approve Bash"'
agytree 78911:bash:S
aresume "$((noon + 270))"
check "#416: an ask is never covered by a running call" "$(afield '[.state, .reason]')" '["needs_you","approve Bash"]'

# The service writes under the hook's lock and reads the file again there, so
# a hook write made while it waited is kept.
agyfile '.state = "done"'
agytree 78911:bash:S
lockf=$KLEPSYDRA_STATE/run-testhost-$(</proc/sys/kernel/random/boot_id)/klepsydra-fleet-$UID.lock
mkdir -p -- "${lockf%/*}" && chmod 700 -- "${lockf%/*}"
exec {hold}>>"$lockf"
flock "$hold"
# Its flock says when the service reaches this lock (the day log has one it waits on the
# same way), and waits there as long as this test holds it (#667: past 5 s on a slow
# runner the service gave up, as it should). With no hook to run: its mark-gone takes
# this lock first in every pass, and that wait says nothing of the write's.
mkdir -p "$work/lockbin"
cat >"$work/lockbin/flock" <<EOF
#!/bin/sh
[ "\$1 \$2 \$(readlink "/proc/\$\$/fd/\$3")" = "-w 5 $lockf" ] || exec $(command -v flock) "\$@"
echo >"$work/at-lock"; shift 2; exec $(command -v flock) -w 120 "\$@"
EOF
chmod +x "$work/lockbin/flock"
PATH="$work/lockbin:$PATH" FLEET_HOOK=$work/no-hook aresume "$((noon + 280))" &
rpid=$!
for _ in $(seq 600); do
  [[ -e $work/at-lock ]] && break
  sleep 0.05
done
check "#416 review 7: the service waits on the hook's lock" "$([[ -e $work/at-lock ]] && echo waiting)" waiting
agyfile '.state = "done" | .name = "from-hook"'
flock -u "$hold"
exec {hold}>&-
wait "$rpid"
check "#416 review 7: a hook write made while the service waited on the lock is kept" \
  "$(afield '[.name, .state, .shells_live]')" '["from-hook","working",1]'

check "#416: agy's last screen is kept for the next start of the service" "$([[ -f $FLEET_STATE/screens/${p_agy//%/_} ]] && echo kept)" kept
t kill-window -t "$p_agy"
t kill-window -t "$p_cla"
aresume "$((noon + 290))"
check "#416: a closed pane's last screen is pruned" "$([[ -e $FLEET_STATE/screens/${p_agy//%/_} ]] && echo left || echo pruned)" pruned
rm -rf -- "${aproc:?}"
rm -f "$KLEPSYDRA_DIR/fleet/$AGY_SID.beat" "$KLEPSYDRA_DIR/fleet/$AGY_SID.json" \
      "$KLEPSYDRA_DIR/fleet/$CLA_SID.beat" "$KLEPSYDRA_DIR/fleet/$CLA_SID.json"

echo "resume: review round 1 (S1, S2, S5, S6)"
: >"$FLEET_LOG"
p=$(pane menutext "{\"above\":[\"agent: the menu says Stop and wait for limit to reset · Enter to confirm\",\"x\",\"y\"]}"); settle
t send-keys -t "$p" -l "AJ half-typed thou"; settle
resume "$noon"
check "S1: the limit menu's words in a transcript are not the menu; AJ's half line is left alone" "$(events menutext)" ""
t kill-window -t "$p"

p=$(pane short "{\"above\":[\"Build ok\",\"$LIMIT\"]}"); settle
t send-keys -t "$p" -l "ok"; settle
resume "$noon"
state short "{\"above\":[\"Build ok\",\"$LIMIT\"],\"clear\":true}"
reading b RIT 10 2000
resume "$(( noon + 60 ))"
check "S2: a short line that the transcript happens to contain is still typed again" "$(grep -c '^SUBMIT ok$' "$work/short.log")" "1"
t kill-window -t "$p"; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

p=$(pane racer '{"above":["idle"],"input":"AJ!"}'); settle
type_exactly "$p" "/remote-control"; rc=$?
settle
check "S5: typed into a box AJ was typing in, the script backs out its own characters and submits nothing" \
  "$rc [$(input_text "$(screen "$p")")] $(grep -c '^SUBMIT\|RC REQUESTED' "$work/racer.log")" "1 [AJ!] 0"
t kill-window -t "$p"

: >"$FLEET_LOG"
p=$(pane keep "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tkeeper\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
printf '#!/usr/bin/env bash\necho "HOLD: only 1 MiB available"\nexit 2\n' >"$work/launch-fails.sh"
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-fails.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "S6: when the fresh launch fails, the old pane is kept and resumed" \
  "$(fleet_panes | grep -cx "$p") $(grep -c 'SUBMIT /exit' "$work/keep.log") $(has "$(events keep)" "SUBMIT The usage limit has reset.")" "1 0 yes"
check "and the failed launch is an error in the log" "$(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG")" "fresh session not started; the old pane is kept"
t kill-window -t "$p"; : >"$REGISTRY"

echo "resume: review round 2 (B-1, B-2)"
cat >"$work/launcher-bg.sh" <<EOF
#!/usr/bin/env bash
# The launcher's "new", plus a long-lived child, as a tmux server it starts would be.
sleep 300 >/dev/null 2>&1 &
echo \$! >"$work/bg.pid"
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
printf '%s' '{"above":["Claude Code"]}' >"$work/bgl.json"; : >"$work/bgl.log"
printf 'A brief.\n' >"$work/bgl.src"
( exec 7>>"$FLEET_STATE/.fresh.lock"; FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-bg.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/bgl.json $work/bgl.log" bash "$here/launch.sh" bgl "$work/bgl.src" >"$work/bgl.out" 2>&1 )
bg=$(cat "$work/bg.pid" 2>/dev/null)
if [[ -n $bg && -d /proc/$bg ]]; then ran=yes; else ran=$(tail -3 "$work/bgl.out"); fi
check "B-1: the launcher really ran (its child is alive)" "$ran" "yes"
check "B-1: a long-lived child of the launcher holds neither lock" \
  "$(find "/proc/$bg/fd" -lname '*.launch.lock' -o -lname '*.fresh.lock' 2>/dev/null | wc -l) $(flock -n "$FLEET_STATE/.launch.lock" true && echo free)" "0 free"
kill "$bg" 2>/dev/null

: >"$FLEET_LOG"
p=$(pane changed "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tchanger\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
cat >"$work/launch-slow.sh" <<EOF
#!/usr/bin/env bash
# A launch during which AJ types into the old pane; it repoints the row as launch.sh does.
tmux -L "$FLEET_SOCK" send-keys -t "$p" -l "AJ: wait, one more thing"
sleep 1
sed -i "s|^$p\t|%998\t|" "$REGISTRY"
echo "pane=%998 session=x account=x avail=1MiB brief=started"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-slow.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "B-2: AJ typed during the launch: the old pane stays, with his text, and nothing exits it" \
  "$(fleet_panes | grep -cx "$p") $(grep -c 'SUBMIT /exit' "$work/changed.log") [$(input_text "$(screen "$p")")]" "1 0 [AJ: wait, one more thing]"
check "and the registry points at it again" "$(cut -f1,4 "$REGISTRY")" "$p	$SID"
check "round 3: nothing is typed into the pane AJ took back" "$(grep -c '^SUBMIT' "$work/changed.log")" "0"
check "logged as an error" "$(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG" | grep -c 'the old pane changed while its fresh session launched')" "1"
t kill-window -t "$p"; : >"$REGISTRY"

# The new session's /exit runs the fleet hook's SessionEnd,
# which records a finish for the row naming that session. The rollback points
# the row back first, so the agent itself is never recorded finished.
: >"$FLEET_LOG"; rm -f -- "$FLEET_STATE/finished.tsv"
p=$(pane rolled "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\trolled\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
NSID=bbbbbbbb-0000-4000-8000-0000000000e1
cat >"$work/launch-undelivered.sh" <<EOF
#!/usr/bin/env bash
# A launch whose brief never starts a turn: a new pane, the row repointed at it
# and its session as launch.sh does, then NOT-DELIVERED.
printf '%s' '{"exit_on_exit": true, "on_exit": "bash $here/registry-event.sh SessionEnd $NSID prompt_input_exit"}' >"$work/rolled-new.json"
: >"$work/rolled-new.log"
n=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/rolled-new.json $work/rolled-new.log")
sleep 0.6
sed -i "s|^$p\t\([^\t]*\)\t\([^\t]*\)\t$SID|\$n\t\1\t\2\t$NSID|" "$REGISTRY"
echo "pane=\$n session=$NSID account=x avail=1MiB brief=NOT-DELIVERED"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-undelivered.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#261 review 10: an undelivered brief's rollback: the new pane got /exit, and its end ran the hook" \
  "$(grep -c 'SUBMIT /exit' "$work/rolled-new.log") $(jq -r 'select(.message == "fresh session'"'"'s brief did not start; the old pane stays and the new one goes") | .name' "$FLEET_LOG")" "1 rolled"
check "#261 review 10: the row names the old pane and session again, and no finish is recorded" \
  "$(cut -f1,4 "$REGISTRY") | $(cat "$FLEET_STATE/finished.tsv" 2>/dev/null | grep -c .) | $(session_finished "$SID" && echo finished || echo not-finished)" "$p	$SID | 0 | not-finished"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f -- "$FLEET_STATE/finished.tsv"
# A launch that started its session but never repointed the row (it could not
# take the registry lock): the old session must not be retired, or its own
# /exit would record the agent finished.
: >"$FLEET_LOG"
p=$(pane unpointed "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"],\"exit_on_exit\":true,\"on_exit\":\"bash $here/registry-event.sh SessionEnd $SID prompt_input_exit\"}"); settle
live "$p"
printf '%s\tunpointed\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
cat >"$work/launch-unpointed.sh" <<EOF
#!/usr/bin/env bash
: >"$work/unpointed-new.log"
n=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/rolled-new.json $work/unpointed-new.log")
sleep 0.6
echo "pane=\$n session=$NSID account=x avail=1MiB brief=started"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-unpointed.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
new_unp=$(jq -r 'select(.message | startswith("the launch left its row unregistered")) | .new_pane' "$FLEET_LOG")
check "#261 review 10: a row the launch never repointed: fresh repoints it to the new session, then retires the old, and no finish is recorded" \
  "$(grep -c 'SUBMIT /exit' "$work/unpointed.log") $(grep -c 'SUBMIT /exit' "$work/unpointed-new.log") | $(cut -f1,4 "$REGISTRY") | $(cat "$FLEET_STATE/finished.tsv" 2>/dev/null | grep -c .)" \
  "1 0 | $new_unp	$NSID | 0"
check "#261 review 10: logged as a warning" "$(jq -r 'select(.level == "WARN") | .message' "$FLEET_LOG" | grep -c "the launch left its row unregistered")" "1"
t kill-window -t "$new_unp" 2>/dev/null
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f -- "$FLEET_STATE/finished.tsv"
# The same, with a stale row of another agent on the new pane id
# (a past server's): only a row of this agent's name counts as registered.
: >"$FLEET_LOG"
p=$(pane unstale "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"],\"exit_on_exit\":true,\"on_exit\":\"bash $here/registry-event.sh SessionEnd $SID prompt_input_exit\"}"); settle
live "$p"
printf '%s\tunstale\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
cat >"$work/launch-unstale.sh" <<EOF
#!/usr/bin/env bash
: >"$work/unstale-new.log"
n=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/rolled-new.json $work/unstale-new.log")
printf '%s\tother\t/b\tOTHERSID\t/w\n' "\$n" >>"$REGISTRY"
sleep 0.6
echo "pane=\$n session=$NSID account=x avail=1MiB brief=started"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-unstale.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
new_unp=$(jq -r 'select(.message | startswith("the launch left its row unregistered")) | .new_pane' "$FLEET_LOG")
check "#261 review 12: a stale row on the new pane id is not this agent's: its row is still repointed, and no finish is recorded" \
  "$(cut -f1,2,4 "$REGISTRY" | tr '\t\n' ' |') $(cat "$FLEET_STATE/finished.tsv" 2>/dev/null | grep -c .)" \
  "${new_unp:-none} unstale $NSID|${new_unp:-none} other OTHERSID| 0"
[[ -n $new_unp ]] && t kill-window -t "$new_unp" 2>/dev/null
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f -- "$FLEET_STATE/finished.tsv"
# The other rollback, AJ typing into the old pane during the launch, in the same order.
: >"$FLEET_LOG"
p=$(pane typedin "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\ttypedin\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
cat >"$work/launch-typedin.sh" <<EOF
#!/usr/bin/env bash
: >"$work/typedin-new.log"
n=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/rolled-new.json $work/typedin-new.log")
tmux -L "$FLEET_SOCK" send-keys -t "$p" -l "AJ: hold on"
sleep 1
sed -i "s|^$p\t\([^\t]*\)\t\([^\t]*\)\t$SID|\$n\t\1\t\2\t$NSID|" "$REGISTRY"
echo "pane=\$n session=$NSID account=x avail=1MiB brief=started"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-typedin.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#261 review 10: AJ typed during the launch: the new session's end leaves the restored row alone" \
  "$(grep -c 'SUBMIT /exit' "$work/typedin-new.log") | $(cut -f1,4 "$REGISTRY") | $(cat "$FLEET_STATE/finished.tsv" 2>/dev/null | grep -c .)" "1 | $p	$SID | 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f -- "$FLEET_STATE/finished.tsv"

echo "round 4: AJ resumed the old pane during the launch"
: >"$FLEET_LOG"
p=$(pane resumed "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tresumer\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
printf '%s' '{"above":["Claude Code"]}' >"$work/newp.json"; : >"$work/newp.log"
cat >"$work/launch-resumed.sh" <<EOF
#!/usr/bin/env bash
# AJ resumes the old pane while the new one starts on its brief, as launch.sh would leave it.
tmux -L "$FLEET_SOCK" send-keys -t "$p" -l "AJ: carry on"
tmux -L "$FLEET_SOCK" send-keys -t "$p" Enter
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/newp.json $work/newp.log")
for _ in \$(seq 50); do tmux -L "$FLEET_SOCK" capture-pane -t "\$new" -p | grep -q '❯' && break; sleep 0.1; done
tmux -L "$FLEET_SOCK" send-keys -t "\$new" -l "the brief"
tmux -L "$FLEET_SOCK" send-keys -t "\$new" Enter
sleep 0.5
sed -i "s|^$p\t|\$new\t|" "$REGISTRY"
echo "pane=\$new session=x account=x avail=1MiB brief=started"
EOF
resume "$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)"
LAUNCH="$work/launch-resumed.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "rc 4: nothing is typed into the pane AJ resumed" "$(grep -c '^SUBMIT' "$work/resumed.log") $(grep -c 'The usage limit' "$work/resumed.log")" "1 0"
check "the new pane: its turn stopped, its returned brief cleared, then /exit" "$(grep -E '^(SUBMIT|INTERRUPTED|CTRL)' "$work/newp.log" | tr '\n' '|')" "SUBMIT the brief|INTERRUPTED|SUBMIT /exit|"
check "and the registry points at the old pane again" "$(cut -f1,4 "$REGISTRY")" "$p	$SID"
t kill-window -t "$p"; : >"$REGISTRY"

echo "live_session"
p=$(pane two '{"above":["idle"]}'); settle
live "$p"
jq -c -n --arg p "$p" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/88888888-2222-4333-8444-555555555555.json"
check "two live files naming one pane are no answer" "$(live_session "$p" || echo none)" "none"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/88888888-2222-4333-8444-555555555555.json"
check "one is the answer" "$(live_session "$p")" "$SID"
t kill-window -t "$p"

echo "rules in the system prompt (#317)"
R1=aaaaaaaa-0000-4000-8000-000000000317
rules_proc() { # [ARG...]: a stand-in claude whose argv holds ARG; its pid in $rp, its session file at $R1
  python3 -I -c 'import time; time.sleep(60)' "$@" & rp=$!
  for _ in $(seq 50); do grep -qa 'time.sleep' "/proc/$rp/cmdline" 2>/dev/null && break; sleep 0.1; done
  jq -n --argjson pid "$rp" --arg st "$(proc_start "$rp")" --arg b "$(cat "${FLEET_BOOT_ID:-/proc/sys/kernel/random/boot_id}")" \
    '{ended: null, claude: {pid: $pid, start: $st}, host: {boot: $b}}' >"$KLEPSYDRA_DIR/fleet/$R1.json"
}
rules_proc --append-system-prompt-file "$here/brief-tail.md"
check "a session whose claude has the flag has the rules" "$(rules_in_prompt "$R1" && echo yes)" "yes"
kill "$rp" 2>/dev/null; wait "$rp" 2>/dev/null
check "and once that process is gone, it has not" "$(rules_in_prompt "$R1" || echo no)" "no"
rules_proc --append-system-prompt "x"
check "a session started without the file flag has not" "$(rules_in_prompt "$R1" || echo no)" "no"
kill "$rp" 2>/dev/null; wait "$rp" 2>/dev/null
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$R1.json"

echo "registry session ids (S-1, S-2)"
p=$(pane clr '{"above":["idle"]}'); settle
live "$p"
printf '%s\tclr\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
NEW_SID=99999999-2222-4333-8444-555555555555
# fresh-now.sh on pane clr. Its /clear leaves an empty prompt and a new session, as Claude Code's does.
clear_fresh() {
  local cleared
  ( for _ in $(seq 50); do grep -q '^SUBMIT /clear' "$work/clr.log" 2>/dev/null && break; sleep 0.2; done
    state clr '{"above":["idle"],"busy":false}'
    jq -c '.ended = {reason: "clear"}' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/e.json" && mv "$work/e.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
    jq -c -n --arg p "$p" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$NEW_SID.json" ) & cleared=$!
  FLEET_START_WAIT=2 FLEET_TURN_WAIT=2 bash "$here/fresh-now.sh" "$p" >/dev/null 2>&1
  wait "$cleared"
}
clear_fresh
check "S-1: after /clear the registry follows the new session id" "$(cut -f4 "$REGISTRY")" "$NEW_SID"
check "#317: a session started without the rules flag gets them pasted with its fresh brief" \
  "$(cat "$FLEET_STATE"/fresh-clr-*.src 2>/dev/null | grep -c '^Resources: ')" "1"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$NEW_SID.json" "$FLEET_STATE"/fresh-clr-*.src
# Session started WITH --append-system-prompt-file keeps its launch flags on /clear: no duplicate rules pasted.
t kill-window -t "$p"
p=$(pane clr '{"above":["idle"]}'); settle
rules_proc_pane() {
  python3 -I -c 'import time; time.sleep(60)' "$@" & rp=$!
  for _ in $(seq 50); do grep -qa 'time.sleep' "/proc/$rp/cmdline" 2>/dev/null && break; sleep 0.1; done
  jq -n --arg p "$p" --argjson pid "$rp" --arg st "$(proc_start "$rp")" --arg b "$(cat /proc/sys/kernel/random/boot_id)" \
    '{v: 1, ended: null, tmux: {pane: $p}, claude: {pid: $pid, start: $st}, host: {boot: $b}}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
}
rules_proc_pane --append-system-prompt-file "$here/brief-tail.md"
: >"$work/clr.log"
printf '%s\tclr\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
clear_fresh
kill "$rp" 2>/dev/null; wait "$rp" 2>/dev/null
check "#317: a session started with --append-system-prompt-file gets only its brief on /clear" \
  "$(cut -f4 "$REGISTRY") $(cat "$FLEET_STATE"/fresh-clr-*.src 2>/dev/null | grep -c '^Resources: ')" "$NEW_SID 0"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$NEW_SID.json" "$FLEET_STATE"/fresh-clr-*.src
# Unrefreshed brief (still carries Resources:) on a session without the flag: pasted once, not twice.
{ cat "$work/brief.src"; printf '\n\n'; cat "$here/brief-tail.md"; } >"$work/brief-with-rules.src"
t kill-window -t "$p"
p=$(pane clr '{"above":["idle"]}'); settle
live "$p"
: >"$work/clr.log"
printf '%s\tclr\t%s\t%s\t/w\n' "$p" "$work/brief-with-rules.src" "$SID" >"$REGISTRY"
clear_fresh
check "#317: a pre-flag session with an unrefreshed brief still gets the rules only once on /clear" \
  "$(cut -f4 "$REGISTRY") $(cat "$FLEET_STATE"/fresh-clr-*.src 2>/dev/null | grep -c '^Resources: ')" "$NEW_SID 1"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$NEW_SID.json" "$FLEET_STATE"/fresh-clr-*.src "$work/brief-with-rules.src"
live "$p"
printf '%s\tclr\t%s\n' "$p" "$work/brief.src" >"$REGISTRY"
FLEET_SYSTEMCTL="$work/bin/systemctl" FLEET_UNITS="$work/units" FLEET_CUTOVER_WAIT=1 bash "$here/cutover.sh" >/dev/null 2>&1
check "S-2: the cut-over gives a row from before session ids its live one" "$(cut -f4 "$REGISTRY")" "$SID"
t kill-window -t "$p"; : >"$REGISTRY"

echo "resume: menus, the orchestrator and Remote Control"
: >"$FLEET_LOG"
p=$(pane menu '{"above":["work"],"menu":"limit"}'); settle
resume "$noon"
check "the limit menu gets option 1" "$(events menu)" "LIMIT MENU STOP"
t kill-window -t "$p"
# #905 review: through remote_control itself, on 2.1.352's screens.
p=$(pane rc352 '{"above":["idle"],"rc":"on","version":"2.1.352"}'); settle
remote_control "$p"; rc1=$?
check "#905 review: remote_control answers 2.1.352's menu with Continue" "$rc1 $(events rc352)" $'0 RC REQUESTED\nRC CONTINUE'
t kill-window -t "$p"
p=$(pane rcquote '{"above":["⏺ the menu reads:","  ↑/↓ to navigate · enter to select · esc to close"],"rc":"on","rc_delay":1.5,"version":"2.1.352"}'); settle
remote_control "$p"; rc1=$?
check "#905 review: a transcript that quotes the footer is no menu: it waits for the menu, then Continue (no stray Escape)" \
  "$rc1 $(events rcquote)" $'0 RC REQUESTED\nRC CONTINUE'
t kill-window -t "$p"
p=$(pane rcdis '{"above":["❯ Continue","⏺ ok"],"rc":"on","rc_pick":"disconnect","version":"2.1.352"}'); settle
remote_control "$p"; rc1=$?
check "#905 review: with its ❯ on Disconnect the menu gets Escape, whatever the transcript says" "$rc1 $(events rcdis)" $'0 RC REQUESTED\nMENU ESC rc'
t kill-window -t "$p"
p=$(pane menu352 '{"above":["work"],"menu":"limit","version":"2.1.352"}'); settle
resume "$noon"
check "#905 review: the limit menu with lower-case key hints gets option 1" "$(events menu352)" "LIMIT MENU STOP"
t kill-window -t "$p"

: >"$FLEET_LOG"
p=$(pane orchlim "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
printf '%s\n' "$p" >"$FLEET_STATE/orchestrator.pane"
resume "$noon"
check "the orchestrator's limited pane is not typed into before its reset" "$(events orchlim)" ""
resume "$(( noon + 4330 ))"
check "#175: with no other account, he is resumed at the reset like a worker" "$(has "$(events orchlim)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p"
p=$(pane orch '{"above":["idle"]}'); settle
printf '%s\n' "$p" >"$FLEET_STATE/orchestrator.pane"
resume "$(( noon + 4400 ))"
check "but gets /remote-control once per account while idle at an empty prompt" "$(events orch)" $'RC REQUESTED\nRC ON'
resume "$(( noon + 4460 ))"
check "only once per account" "$(grep -c 'RC REQUESTED' "$work/orch.log")" "1"
check "logged" "$(jq -r 'select(.message == "remote control on") | [.pane, .account, .orchestrator] | join(" ")' "$FLEET_LOG")" "$p Personal 1"
t kill-window -t "$p"; rm -f "$FLEET_STATE/orchestrator.pane"

: >"$FLEET_LOG"
p=$(pane worker '{"above":["idle"],"rc":"on"}'); u=$(pane stranger '{"above":["idle"]}'); settle
printf '%s\tworker\t%s\n' "$p" "$work/brief.src" >"$REGISTRY"
resume "$noon"
check "a registered pane already on answers the menu with Continue" "$(events worker)" $'RC REQUESTED\nRC CONTINUE'
check "a pane outside the registry is left alone" "$(events stranger)" ""
t send-keys -t "$p" -l "typing"; settle
reading a RIT 10 4000
resume "$(( noon + 60 ))"
check "a pane holding typed text gets no /remote-control" "$(grep -c 'RC REQUESTED' "$work/worker.log")" "1"
t kill-window -t "$p"; t kill-window -t "$u"; reading a Personal 40 1000

echo "resume: a fresh session after a long idle"
: >"$FLEET_LOG"
p=$(pane idle "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
cat >"$work/launch-stub.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$@" >"$work/launched"
echo "pane=%999 session=x avail=1MiB brief=started"
EOF
morning=$(TZ=America/New_York date -d '2026-10-28 09:00' +%s)
resume "$morning"
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "past an hour idle, the registered pane exits" "$(events idle)" "SUBMIT /exit"
check "and launch.sh starts its brief fresh" "$(head -1 "$work/launched")" "idler"
check "the fresh brief starts with the preamble and ends with the brief" \
  "$(head -c 61 "$(sed -n 2p "$work/launched")") | $(tail -1 "$(sed -n 2p "$work/launched")")" "Fresh start: a previous agent with the brief below stopped at | the brief body"
check "logged with the new pane" "$(jq -r 'select(.message == "fresh session after a long idle") | .new_pane' "$FLEET_LOG")" "%999"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# An old pane that will not take /exit is killed, not left holding a cap slot.
: >"$FLEET_LOG"
p=$(pane deaf "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"],\"deaf\":true}"); settle
live "$p"
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
: >"$work/launched"
resume "$morning"
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#715: an old pane that will not take /exit is killed once its fresh session runs" \
  "$(head -1 "$work/launched") $(fleet_panes | grep -cx -- "$p")" "idler 0"
check "#715: the kill is logged" "$(logged "the old pane would not take /exit; killed, its work is in the fresh session")" "$p "
check "#715: the refusal logs what the screen showed around the box" \
  "$(jq -r 'select(.message == "could not type /exit") | [.box, .input_chars, (.above | contains("Done. done 9:00 AM"))] | map(tostring) | join(" ")' "$FLEET_LOG")" "1 0 true"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# retire_into OLD NEW kill CARRIED, for a pane that will not take /exit: what the box shows
# decides. NAME STATE [CARRIED] prints rc and whether OLD still runs.
kill_case() { # NAME STATE [CARRIED [STAMP]]
  local o n rc=0
  o=$(pane "$1" "$2"); n=$(pane "$1-new" '{"above":["idle"]}'); settle
  retire_into "$o" "$n" kill "${3:-}" "${4-$(prompt_stamp "$o")}" 2>/dev/null || rc=$?
  printf '%s %s' "$rc" "$(fleet_panes | grep -cx -- "$o")"
  t kill-window -t "$o" 2>/dev/null; t kill-window -t "$n" 2>/dev/null
}
: >"$FLEET_LOG"
check "#715: a box holding AJ's text is kept" "$(kill_case keep '{"above":["idle"],"deaf":true,"input":"AJ is typing"}')" "1 1"
check "#715: and logged as kept, its text not logged" \
  "$(grep -c 'AJ is typing' "$FLEET_LOG") $(jq -r 'select(.message == "could not type /exit") | .input_chars' "$FLEET_LOG")" "0 12"
check "#715: a box holding the note carried into the new brief is killed" \
  "$(kill_case carried '{"above":["idle"],"deaf":true,"input":"see the PR"}' "see the PR")" "0 0"
check "#715: a box holding what is left of /exit is killed" "$(kill_case leftover '{"above":["idle"],"deaf":true,"input":"/e"}')" "0 0"
check "#715: a dialog where the box was is kept" "$(kill_case dialog '{"above":["idle"],"menu":"limit"}')" "1 1"
check "#715: a pane that took a prompt since the fresh start is kept" \
  "$(kill_case prompted '{"above":["idle"],"deaf":true}' "" "a prompt from before")" "1 1"
check "#715: a pane running a turn is kept" "$(kill_case busy '{"above":["idle"],"deaf":true,"busy":true}')" "1 1"
: >"$FLEET_LOG"
check "#715: a pane whose footer lists a background agent takes /exit and exits" \
  "$(kill_case agentfoot '{"above":["idle"],"exit_on_exit":true,"below":["  ⏵⏵ bypass permissions on · ← 1 agent"]}') $(logged "killed, its work" | wc -w)" "0 0 0"
# A pane in copy mode (a scroll) leaves it, takes /exit and exits; nothing is killed.
: >"$FLEET_LOG"
o=$(pane copymode '{"above":["idle"],"exit_on_exit":true}'); n=$(pane copymode-new '{"above":["idle"]}'); settle
t copy-mode -t "$o"
rc=0; retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null || rc=$?
check "#715: a pane in copy mode leaves it and exits through /exit" \
  "$rc $(fleet_panes | grep -cx -- "$o") $(grep -c 'SUBMIT /exit' "$work/copymode.log") $(logged "killed, its work" | wc -w)" "0 0 1 0"
t kill-window -t "$n" 2>/dev/null
check "#715: without kill, a pane that refuses /exit stays" \
  "$(o=$(pane plain '{"above":["idle"],"deaf":true}'); n=$(pane plain-new '{"above":["idle"]}'); settle
     rc=0; retire_into "$o" "$n" 2>/dev/null || rc=$?; echo "$rc $(fleet_panes | grep -cx -- "$o")"
     t kill-window -t "$o"; t kill-window -t "$n")" "1 1"
# A pane another script is typing into (its lock not had) is never killed.
o=$(pane locked '{"above":["idle"]}'); n=$(pane locked-new '{"above":["idle"]}'); settle
exec 8>"$FLEET_STATE/locks/send-${o#%}"; flock 8
rc=0; FLEET_SEND_WAIT=1 retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null || rc=$?
exec 8>&-
check "#715: a pane whose typing lock is held is kept" "$rc $(fleet_panes | grep -cx -- "$o")" "1 1"
t kill-window -t "$o"; t kill-window -t "$n"
# A pane in a mode that takes no key (tree-mode with no client) is kept, never typed into.
o=$(pane treemode '{"above":["idle"]}'); n=$(pane treemode-new '{"above":["idle"]}'); settle
t choose-tree -t "$o"
rc=0; retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null || rc=$?
check "#715: a pane stuck in tree-mode is kept and nothing is typed into it" \
  "$rc $(fleet_panes | grep -cx -- "$o") $(grep -c . "$work/treemode.log")" "1 1 0"
t kill-window -t "$o"; t kill-window -t "$n"
# A killed pane whose process ignores the hangup is made to end, not left holding its slot.
: >"$FLEET_LOG"
o=$(pane linger '{"above":["idle"],"deaf":true,"linger":true}'); n=$(pane linger-new '{"above":["idle"]}'); settle
lpids="$(t display -p -t "$o" '#{pane_pid}') $(ps -o pid= --ppid "$(t display -p -t "$o" '#{pane_pid}')" | tr -s ' \n' ' ')"
retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null
lalive=0; for lp in $lpids; do kill -0 "$lp" 2>/dev/null && lalive=1; done
check "#715: a killed pane's process that ignores the hangup ends, and that is logged" \
  "$lalive $(logged "outlived it; sent SIGKILL" | wc -w)" "0 1"
t kill-window -t "$n" 2>/dev/null
# A pane that takes /exit but never ends, its process ignoring the hangup, is reaped
# by retire's own fallback kill too (after its wait).
: >"$FLEET_LOG"
o=$(pane lingerexit '{"above":["idle"],"on_submit":"none","linger":true}'); n=$(pane lingerexit-new '{"above":["idle"]}'); settle
lpids="$(t display -p -t "$o" '#{pane_pid}') $(ps -o pid= --ppid "$(t display -p -t "$o" '#{pane_pid}')" | tr -s ' \n' ' ')"
rc=0; retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null || rc=$?
lalive=0; for lp in $lpids; do kill -0 "$lp" 2>/dev/null && lalive=1; done
check "#715: retire's fallback kill reaps a process that ignores the hangup" \
  "$rc $(fleet_panes | grep -cx -- "$o") $lalive $(logged "outlived it; sent SIGKILL" | wc -w)" "0 0 0 1"
t kill-window -t "$n" 2>/dev/null
# AJ watching the old pane is left on the new one once the old is killed.
o=$(pane viewed '{"above":["idle"],"deaf":true}'); n=$(pane viewed-new '{"above":["idle"]}'); settle
t select-window -t "$o"
retire_into "$o" "$n" kill "" "$(prompt_stamp "$o")" 2>/dev/null
check "#715: AJ watching the killed pane is left on its successor" \
  "$(fleet_panes | grep -cx -- "$o") $(t display -p -t fleet: '#{pane_id}')" "0 $n"
t kill-window -t "$n" 2>/dev/null

: >"$FLEET_LOG"
p=$(pane reused "{\"above\":[\"⏺ Done. done 9:00 AM\",\"$LIMIT\"]}"); settle
live "%0"   # a tmux restart: the registered session now sits elsewhere; this pane id is another agent's
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
: >"$work/launched"
resume "$morning"
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "B2: a reused pane id is never exited; it is resumed in place" \
  "$(grep -c 'SUBMIT /exit' "$work/reused.log") $(has "$(events reused)" "SUBMIT The usage limit has reset.") $(wc -c <"$work/launched")" "0 yes 0"
check "and the refusal is logged" "$(logged "fresh session refused")" "$p "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"
p=$(pane late "{\"above\":[\"⏺ Done. done 11:50 PM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
: >"$work/launched"
resume "$morning"
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "a done time later in the day than now is the night before: idle since then, it starts fresh" \
  "$(grep -c 'SUBMIT /exit' "$work/late.log") $(head -1 "$work/launched")" "1 idler"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# The idle move takes its stamp as decided too, so a prompt that
# reaches the pane while the move waits for a cut-over's lock keeps it.
: >"$FLEET_LOG"
p=$(pane latelock "{\"above\":[\"⏺ Done. done 11:50 PM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
: >"$work/launched"
resume "$morning"
il7_prompt() { jq -c --argjson at "$((noon + 4331))" '.prompt = {at: $at}' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/il7.json" && mv -- "$work/il7.json" "$KLEPSYDRA_DIR/fleet/$SID.json"; }
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) \
  changed_at_lock il7_prompt -s "$FLEET_STATE/.fresh.lock" bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#770 review: a prompt that reaches an idle pane while its fresh start waits for a cut-over's lock keeps the old pane" \
  "$(grep -c 'SUBMIT /exit' "$work/latelock.log") $(logged 'the pane changed before it was held')$(wc -c <"$work/launched")" "0 $p 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# 55 min 10 s from the start of its minute, 54 min 11 s from the end: past an
# hour by the cache's measure, so it starts fresh (12:17 PM, below, does not).
: >"$FLEET_LOG"
p=$(pane sixteen "{\"above\":[\"⏺ Done. done 12:16 PM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
: >"$work/launched"
resume "$morning"
LAUNCH="$work/launch-stub.sh" FLEET_NOW=$(( noon + 4330 )) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "done 12:16 PM at 1:12:10 PM is past the hour: it starts fresh" \
  "$(grep -c 'SUBMIT /exit' "$work/sixteen.log") $(head -1 "$work/launched")" "1 idler"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# Stopped 22 min ago; in a minute after the pass began (NOW is its start),
# also across midnight; or 5 min ago in the hour that repeats when clocks go
# back (an hour in London, two in Troll, half an hour on Lord Howe): none is
# idle, so each gets the continue message.
# Each cell: pane name, stamp, NOW, time zone, and the pass that first sees the limit.
london=$(TZ=Europe/London date -d '2026-10-25 01:20 +01:00' +%s)
troll=$(TZ=Antarctica/Troll date -d '2026-10-25 01:40 +02' +%s)
lhi=$(TZ=Australia/Lord_Howe date -d '2027-04-04 01:45 +11' +%s)
for cell in "recent|12:50 PM|$(( noon + 4330 ))" "racing|1:13 PM|$(( noon + 4330 ))" \
  "minuteend|12:17 PM|$(( noon + 4330 ))" \
  "midnight|12:00 AM|$(TZ=America/New_York date -d '2026-10-28 23:59:30' +%s)" \
  "springnight|12:00 AM|$(TZ=America/New_York date -d '2027-03-14 23:59:30' +%s)" \
  "fallback|1:45 AM|$(TZ=America/New_York date -d '2026-11-01 01:50 EST' +%s)" \
  "firsthour|1:45 AM|$(TZ=America/New_York date -d '2026-11-01 01:50 EDT' +%s)" \
  "london|1:10 AM|$london|Europe/London|$(( london - 43200 ))" \
  "troll|1:30 AM|$troll|Antarctica/Troll|$(( troll - 43200 ))" \
  "lordhowe|1:35 AM|$lhi|Australia/Lord_Howe|$(( lhi - 86400 ))"; do
  IFS='|' read -r name done_at at zone first <<<"$cell"
  : >"$FLEET_LOG"
  p=$(pane "$name" "{\"above\":[\"⏺ Done. done $done_at\",\"$LIMIT\"]}"); settle
  live "$p"
  printf '%s\tidler\t%s\t%s\t/w\n' "$p" "$work/brief.src" "$SID" >"$REGISTRY"
  : >"$work/launched"
  TZ=${zone:-$TZ} resume "${first:-$morning}"
  TZ=${zone:-$TZ} LAUNCH="$work/launch-stub.sh" FLEET_NOW=$at bash "$here/resume-at-reset.sh" --once 2>/dev/null
  check "done $done_at at $(TZ=${zone:-$TZ} date -d "@$at" '+%F %R %Z') is not idle: no fresh session, the continue message" \
    "$(grep -c 'SUBMIT /exit' "$work/$name.log") $(wc -c <"$work/launched") $(has "$(events "$name")" "SUBMIT The usage limit has reset.")" "0 0 yes"
  t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
done

echo "launch.sh"
cat >"$work/launcher.sh" <<EOF
#!/usr/bin/env bash
# The launcher's "new": one more fleet window running KLEPSYDRA_CLAUDE.
printf '%s\n' "\${KLEPSYDRA_BACKGROUND-unset}" >>"$work/launcher-bg"
printf '%s %s\n' "\${TRACEPARENT-unset}" "\${FLEET_RUN_ID-unset}" >>"$work/launcher-env"
grep -o 'TRACEPARENT=[^ ]*' <<<"\$KLEPSYDRA_CLAUDE" >>"$work/launcher-tp"
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
: >"$work/launcher-bg"
launch() { # NAME STATE-JSON: launch.sh with a fake claude starting from STATE
  printf '%s' "$2" >"$work/$1.json"; : >"$work/$1.log"
  FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="${LAUNCHER:-$work/launcher.sh}" FLEET_DIR="$work" \
    FLEET_CLAUDE="python3 -I $fake $work/$1.json $work/$1.log" bash "$here/launch.sh" "$1" "${BRIEF:-$work/task.src}" 2>/dev/null | head -1
}
cp "$work/task.src" "$FLEET_STATE/task-agent1.src"
: >"$work/launcher-env"; : >"$work/launcher-tp"
caller_tp=00-$(printf 'a%.0s' {1..32})-$(printf 'b%.0s' {1..16})-01
out=$(TRACEPARENT=$caller_tp FLEET_RUN_ID=deadbeef0000 launch agent1 '{"above":["Claude Code"]}')
check "#627: the launcher (and the tmux server it may start) gets neither the caller's trace nor its run id" "$(cat "$work/launcher-env")" "unset unset"
wtp=$(sed 's/^TRACEPARENT=//' "$work/launcher-tp")
check "#702: the worker runs under a new trace of its own, logged with its launch" \
  "$([[ $wtp =~ ^00-[0-9a-f]{32}-[0-9a-f]{16}-01$ && $wtp != "$caller_tp" ]] && echo valid-new) $(jq -r 'select(.target == "fleet::launch" and .name == "agent1" and .event == "fleet.worker.launched") | .worker_trace' "$FLEET_LOG" | tail -1 | grep -cx "${wtp:3:32}")" "valid-new 1"
check "#315: Remote Control and the whole brief come on claude's command line; nothing is typed or pasted" \
  "$(events agent1)" $'RC ARG agent1\nRC ON\nSUBMIT Do the thing.\\nThen the other thing.'
check "reported started" "${out##* }" "brief=started"
check "#315: Remote Control on, read from the transcript" "$(jq -r 'select(.target == "fleet::launch" and .name == "agent1") | .message' "$FLEET_LOG" | grep -c '^remote control on$')" "1"
check "#216: it asks the launcher to open behind the window in view" "$(cat "$work/launcher-bg")" "1"
sid=$(sed -E 's/.*session=([^ ]+).*/\1/' <<<"$out")
check "registered with its session id and folder" "$(cut -f2,3,4,5 "$REGISTRY")" "agent1	$FLEET_STATE/task-agent1.src	$sid	$work"
out=$(launch agent1 '{"above":["Claude Code"]}')
p=${out%% *}; p=${p#pane=}
check "a relaunch repoints the same row" "$(wc -l <"$REGISTRY") $(cut -f1 "$REGISTRY")" "1 $p"
check "the fleet log has the launch" "$(jq -r 'select(.target == "fleet::launch" and .pane == "'"$p"'") | .message' "$FLEET_LOG" | tail -1)" "brief delivered: a turn started"
# On the second account, whose projects is a link to the first's, the launch still reads its transcript.
had_cb=0; [[ -d $work/cfg-b ]] && had_cb=1
mkdir -p "$work/cfg-a/projects" "$work/cfg-b"; rm -rf -- "${work:?}/cfg-b/projects"; ln -s "$work/cfg-a/projects" "$work/cfg-b/projects"
out=$(FLEET_ACCOUNT="$work/cfg-b" launch linked '{"above":["Claude Code"]}')
check "#724: a launch on the linked account is started, its Remote Control read from the transcript" \
  "${out##* } $(jq -r 'select(.target == "fleet::launch" and .name == "linked") | .message' "$FLEET_LOG" | grep -c '^remote control on$')" "brief=started 1"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
rm -f -- "$work/cfg-b/projects"; (( had_cb )) || rmdir -- "$work/cfg-b"

# The scope's task cap, from the tightest pids.max above the caller's own
# cgroup, split over the two workers and Heph.
cgr="$work/cg"; leaf=/user.slice/user-1.slice/user@1.service/app.slice/me.scope
mkdir -p "$cgr$leaf"
echo 11926 >"$cgr$leaf/pids.max"; echo max >"$cgr${leaf%/*}/pids.max"; echo 26237 >"$cgr/user.slice/user-1.slice/pids.max"; echo max >"$cgr/user.slice/pids.max"
tm() { FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf fleet_tasks_max; }
check "#289: the user slice's cap over three, never the caller's own scope's" "$(tm)" "8745"
echo 9000 >"$cgr${leaf%/*}/pids.max"
check "#289: a tighter cap higher up wins" "$(tm)" "3000"
echo max >"$cgr${leaf%/*}/pids.max"; echo max >"$cgr/user.slice/user-1.slice/pids.max"
check "#289: no cap readable: fails (the scope then inherits)" "$(tm || echo none)" "none"
check "#289: FLEET_TASKS_MAX sets it, and a bad one is refused" "$(FLEET_TASKS_MAX=500 tm) $(FLEET_TASKS_MAX=5x tm || echo refused)" "500 refused"
echo 26237 >"$cgr/user.slice/user-1.slice/pids.max"
# A systemd-run that records its arguments and runs the command after its options.
cat >"$work/systemd-run" <<EOF
#!/usr/bin/env bash
[[ \$1 == --version ]] && { echo "systemd \${SDRUN_VERSION:-255} (255.4-1ubuntu8)"; exit 0; }
printf '%s\n' "\$*" >>"$work/sdrun.calls"
while [[ \$1 == --* || \$1 == -p ]]; do [[ \$1 == -p ]] && shift; shift; done
exec "\$@"
EOF
chmod +x "$work/systemd-run"; : >"$work/sdrun.calls"
printf '%s' '{"above":["Claude Code"]}' >"$work/scoped.json"; : >"$work/scoped.log"
out=$(FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/scoped.json $work/scoped.log" \
  bash "$here/launch.sh" scoped "$work/task.src" 2>/dev/null | head -1)
check "#289: the session's scope gets its own task cap beside the memory caps" \
  "$(grep -o 'MemorySwapMax=[^ ]* -p TasksMax=[0-9]*' "$work/sdrun.calls")" "MemorySwapMax=1G -p TasksMax=8745"
check "#289: the launch logs the cap it set" "$(jq -r 'select(.message == "window opened" and .name == "scoped") | .tasks_max' "$FLEET_LOG")" "8745"
check "#289: the scoped launch still delivers" "${out##* }" "brief=started"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
# The scope in the workers' slice, kept when the kernel kills a job in it,
# capped hard (no MemoryHigh: it freezes rather than kills); claude at OOM rank
# 0, and every shell it starts ranked first through BASH_ENV.
call=$(<"$work/sdrun.calls")
check "#353: a worker's scope sits in the workers' slice and outlives an OOM kill in it" \
  "$(grep -o -- '--slice=[^ ]* -p OOMPolicy=[^ ]* -p MemoryMax=[^ ]* -p MemorySwapMax=[^ ]*' <<<"$call")" "--slice=fleet-workers.slice -p OOMPolicy=continue -p MemoryMax=5G -p MemorySwapMax=1G"
check "#353: no MemoryHigh on the scope" "$(grep -c MemoryHigh <<<"$call")" "0"
check "#316 review: the scope is described by its name alone (the brief stays out of the journal), and \${VAR} in the brief is never expanded" \
  "$(grep -c -- '--description=fleet scoped --expand-environment=no --slice=' <<<"$call")" "1"
check "#353: claude starts at OOM rank 0, its shells ranked first by BASH_ENV" \
  "$(grep -c "fleet-oom env .*BASH_ENV=$here/oom-tool.sh KLEPSYDRA_AGENT=scoped" <<<"$call") $(grep -c 'echo 0 >/proc/self/oom_score_adj' <<<"$call")" "1 1"
: >"$work/sdrun.calls"
out=$(SDRUN_VERSION=249 FLEET_SETTINGS='' FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/scoped.json $work/scoped.log" \
  bash "$here/launch.sh" heph "$work/task.src" 2>/dev/null | head -1)
check "#353: the orchestrator's scope sits in the fleet's slice, beside the workers'" \
  "$(grep -o -- '--slice=[^ ]* -p OOMPolicy=[^ ]*' "$work/sdrun.calls")" "--slice=fleet.slice -p OOMPolicy=continue"
check "#316 review: a systemd older than 254 gets no --expand-environment, which it lacks" "$(grep -c -- '--expand-environment' "$work/sdrun.calls")" "0"
check "#353: and the launch logs which" "$(jq -r 'select(.message == "window opened" and .name == "heph") | .slice' "$FLEET_LOG")" "orchestrator"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
# Heph starts on the last listed folder, a worker on the first (both logged in, no readings).
for x in 1 2; do
  mkdir -p "$work/ord-$x"; : >"$work/ord-$x/.credentials.json"
  jq -n --arg u "ord$x" '{oauthAccount: {accountUuid: $u}}' >"$work/ord-$x/.claude.json"
done
ord() { FLEET_ACCOUNTS="$work/ord-1 $work/ord-2" FLEET_HEPH_ACCOUNTS='' launch "$1" '{"above":["Claude Code"]}'; }
oh=$(ord heph); ow=$(ord ordworker)
check "Heph starts on the last listed folder, a worker on the first" \
  "$(grep -o 'account=[^ ]*' <<<"$oh") $(grep -o 'account=[^ ]*' <<<"$ow")" "account=$work/ord-2 account=$work/ord-1"
for o in "$oh" "$ow"; do t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$o")" 2>/dev/null; done
# Placed by name, not by missing settings: a bare launch under another name is a worker.
: >"$work/sdrun.calls"
out=$(FLEET_SETTINGS='' FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/scoped.json $work/scoped.log" \
  bash "$here/launch.sh" scoped-bare "$work/task.src" 2>/dev/null | head -1)
check "#353 review 4: a launch with no worker settings under another name sits in the workers' slice" \
  "$(grep -o -- '--slice=[^ ]* -p OOMPolicy=[^ ]*' "$work/sdrun.calls")" "--slice=fleet-workers.slice -p OOMPolicy=continue"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null

# The orchestrator starts in his face's voice; a worker with none (keryx speaks in its card's face).
: >"$work/sdrun.calls"
out=$(FLEET_SETTINGS='' FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/voice-orch.json $work/voice-orch.log" \
  bash "$here/launch.sh" heph "$work/task.src" 2>/dev/null | head -1)
check "#389: launch.sh launches the orchestrator with KERYX_VOICE=am_michael" \
  "$(grep -o 'KERYX_VOICE=[^ ]*' "$work/sdrun.calls")" "KERYX_VOICE=am_michael"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
# Launched by her face's name (no FLEET_SETTINGS), Athena is the orchestrator,
# in her voice even with Hephaestus's left in FLEET_VOICE.
: >"$work/sdrun.calls"
out=$(env -u FLEET_SETTINGS FLEET_VOICE=am_michael FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/voice-ath.json $work/voice-ath.log" \
  bash "$here/launch.sh" athena "$work/task.src" 2>/dev/null | head -1)
check "#577: launch.sh athena starts the orchestrator in his slice, as heph, in Athena's voice, without worker settings" \
  "$(grep -o -- '--slice=[^ ]*' "$work/sdrun.calls") $(grep -o 'KLEPSYDRA_AGENT=[^ ]*' "$work/sdrun.calls") $(grep -o 'KERYX_VOICE=[^ ]*' "$work/sdrun.calls") $(grep -c 'KLEPSYDRA_WORKER=1' "$work/sdrun.calls")" \
  "--slice=fleet.slice KLEPSYDRA_AGENT=heph KERYX_VOICE=bf_emma 0"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null

# One rule decides face and voice. The hint says athena, but an
# Athena card is on the wall, so the hook gives the new Heph Hephaestus
# (allocate_face); launch.sh must start it with that voice, not the hint's.
mkdir -p "$KLEPSYDRA_DIR/fleet" "$work/face-hooks"
cp "${here%/fleet}/hooks/klepsydra-fleet.sh" "$work/face-hooks/klepsydra-fleet.sh"
jq -nc --argjson now "$(date +%s)" '{v: 1, session_id: "aaaaaaaa-1111-4222-8333-444444444444", orchestrator: true, face: "bf_emma", state: "ended", ended: {at: $now}, last_active: $now, written_at: $now}' \
  >"$KLEPSYDRA_DIR/fleet/aaaaaaaa-1111-4222-8333-444444444444.json"
printf 'athena\n' >"$FLEET_STATE/orchestrator.face"
check "#395 review: the hook's face for a new orchestrator is Hephaestus while Athena's card shows" \
  "$(bash "$work/face-hooks/klepsydra-fleet.sh" face 12345678-1234-4234-8234-123456789012)" "am_michael"
: >"$work/sdrun.calls"
out=$(FLEET_HOOK_DIR="$work/face-hooks" FLEET_SETTINGS='' FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/voice-orch2.json $work/voice-orch2.log" \
  bash "$here/launch.sh" heph "$work/task.src" 2>/dev/null | head -1)
check "#395 review: launch.sh starts that orchestrator with the card's voice, not the hint's" \
  "$(grep -o 'KERYX_VOICE=[^ ]*' "$work/sdrun.calls")" "KERYX_VOICE=am_michael"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
rm -f "$FLEET_STATE/orchestrator.face" "$KLEPSYDRA_DIR/fleet/aaaaaaaa-1111-4222-8333-444444444444.json"

# A session that launches another never hands it its own voice: Heph with
# KERYX_VOICE=bf_emma launching a worker.
: >"$work/sdrun.calls"
out=$(KERYX_VOICE=bf_emma FLEET_SETTINGS='' FLEET_SCOPE=1 FLEET_SYSTEMD_RUN="$work/systemd-run" FLEET_CGROUP_ROOT="$cgr" FLEET_CGROUP=$leaf FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/voice-inh.json $work/voice-inh.log" \
  bash "$here/launch.sh" vplain "$work/task.src" 2>/dev/null | head -1)
check "#395 review: a worker launched from a session with KERYX_VOICE gets none, and the variable is cleared" \
  "$(grep -c 'KERYX_VOICE=' "$work/sdrun.calls") $(grep -c -- '-u KERYX_VOICE' "$work/sdrun.calls")" "0 1"
t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null

out=$(launch agent2 '{"above":["Claude Code"],"on_submit":"limit"}')
check "blocked by a limit" "${out##* }" "brief=blocked-by-limit"
out=$(launch agent2b '{"above":["Claude Code"],"on_submit":"limit","limit_delay":1.5}')
check "#316 review 2: a limit that spins first, then writes its error record and banner, is still a limit" "${out##* }" "brief=blocked-by-limit"
out=$(launch agent2c '{"above":["Claude Code"],"on_submit":"limit","limit_delay":0.4}')
check "#316 review 3: and so is one that settles in 0.4 s, the usual time" "${out##* }" "brief=blocked-by-limit"
check "#836: a limit's error record (error rate_limit) is read as a limit, never as an expired login" \
  "$(grep -c '"error":"rate_limit"' "$work"/cfg-a/projects/fake/*.jsonl | awk -F: '{ n += $2 } END { print (n > 0) }') $(find "$FLEET_STATE/login-expired" -type f 2>/dev/null | wc -l)" "1 0"

# #836: an expired login answers the brief with an error naming /login (error
# invalid_request): its own pane closes, its folder is marked and skipped, AJ is
# told once, and no row is written for the agent.
lg_had_b=0; [[ -d $work/cfg-b ]] && lg_had_b=1
login a; login b
mkdir -p "$FLEET_BRIEFING"; printf '# Needs you\n\n## Needs you\n\n## Later\n' >"$FLEET_BRIEFING/needs-you.md"
cp "$work/task.src" "$FLEET_STATE/task-lgx.src"
lg_panes=$(fleet_panes | sort); : >"$FLEET_LOG"
out=$(FLEET_ACCOUNT="$work/cfg-b" launch lgx '{"above":["Claude Code"],"on_submit":"login"}')
check "#836: an expired login is brief=login-expired with no pane, not a limit" "$(grep -o 'pane=[^ ]*' <<<"$out") ${out##* }" "pane=none brief=login-expired"
check "#836: its own pane closed, and no row names the agent" \
  "$([[ $(fleet_panes | sort) == "$lg_panes" ]] && echo closed) $(awk -F'\t' '$2 == "lgx"' "$REGISTRY" | wc -l)" "closed 0"
check "#836: the folder is marked: routing skips it, its account is still named" \
  "$(account_of "$work/cfg-b" || echo skipped) $(account_id_of "$work/cfg-b") $(best_account "$(date +%s)") $(as_heph best_account "$(date +%s)") $(cap_best_account "$(date +%s)" w)" \
  "skipped b $work/cfg-a $work/cfg-a $work/cfg-a"
check "#836: AJ is told: an ERROR naming the folder, a needs-you line with the command" \
  "$(jq -r 'select(.level == "ERROR" and (.message | startswith("login expired"))) | .dir' "$FLEET_LOG") $(grep -cF "\`CLAUDE_CONFIG_DIR=$work/cfg-b claude auth login\`" "$FLEET_BRIEFING/needs-you.md")" \
  "$work/cfg-b 1"
mark_login_expired "$work/cfg-b/" 2>/dev/null
check "#836: once per expiry: marking it again tells nobody again" \
  "$(jq -r 'select(.message | startswith("login expired")) | .dir' "$FLEET_LOG" | wc -l) $(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md")" "1 1"
check "#836: fleet doctor shows it as login expired with the command (fleet accounts: test_accounts.sh)" \
  "$(bash "$here/doctor.sh" 2>/dev/null | grep -c "^warn account $work/cfg-b: login expired, so the fleet skips it: CLAUDE_CONFIG_DIR=$work/cfg-b claude auth login")" "1"
touch -d '+1 min' "$work/cfg-b/.credentials.json"
check "#836: a new login (its credentials rewritten) lifts the mark and AJ's line" \
  "$(account_of "$work/cfg-b") $(find "$FLEET_STATE/login-expired" -type f | wc -l) $(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md")" "b 0 0"
# #836 review: a brief that quotes the expired-login text (a recover note with
# AJ's pasted pane), answered normally, is started and marks nothing: the
# transcript's first answer decides, and a running turn's screen is never read.
lg=$'Login expired \u00b7 Run /login to sign in again'
printf 'Fresh start: AJ said the pane read "%s"\n%s\nCarry on.\n' "$lg" "⎿  $lg" >"$work/lgq.src"
for mode in busy reply; do
  lg_panes=$(fleet_panes | sort)
  out=$(BRIEF="$work/lgq.src" launch "lgq$mode" '{"above":["Claude Code"],"on_submit":"'"$mode"'","echo_lines":true}')
  check "#836 review: a brief quoting an expired login, answered normally ($mode), is started and marks nothing" \
    "${out##* } $(find "$FLEET_STATE/login-expired" -type f 2>/dev/null | wc -l) $(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md")" "brief=started 0 0"
  t kill-pane -t "$(sed -E 's/^pane=([^ ]+).*/\1/' <<<"$out")" 2>/dev/null
done
# #836 review: a folder already marked opens no pane and tells no one again.
mark_login_expired "$work/cfg-b" 2>/dev/null
lg_panes=$(fleet_panes | sort); : >"$FLEET_LOG"
out=$(FLEET_ACCOUNT="$work/cfg-b" launch lgm '{"above":["Claude Code"]}')
check "#836 review: a launch on a marked folder is login-expired with no pane opened and no ERROR" \
  "$(grep -o 'pane=[^ ]*' <<<"$out") ${out##* } $([[ $(fleet_panes | sort) == "$lg_panes" ]] && echo none-opened) $(grep -c . "$work/lgm.log") $(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG" | wc -l)" \
  "pane=none brief=login-expired none-opened 0 0"
# #836 review: the mark is the folder's, however it is spelled.
ln -sfn "$work/cfg-b" "$work/cfg-b-link"
check "#836 review: \"//\", a trailing slash, a relative path and a symlink find the same mark" \
  "$(for d in "${work//\//\/\/}/cfg-b" "$work/cfg-b/" "$work/cfg-b-link"; do login_expired "$d" && printf 'y'; done) $(cd "$work" && login_expired cfg-b && echo y)" "yyy y"
rm -f -- "$work/cfg-b-link"
# #836 review: credentials deleted after the mark are still no login; only a newer file is.
rm -f -- "$work/cfg-b/.credentials.json"; : >"$FLEET_LOG"
check "#836 review: credentials deleted after the mark: still expired, AJ's line kept, no \"renewed\"" \
  "$(login_expired "$work/cfg-b" && echo expired) $(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md") $(grep -c 'login renewed' "$FLEET_LOG")" "expired 1 0"
: >"$work/cfg-b/.credentials.json"; touch -d '-1 hour' "$work/cfg-b/.credentials.json"
check "#836 review: nor a file older than the mark" "$(login_expired "$work/cfg-b" && echo expired)" "expired"
touch -d '+1 min' "$work/cfg-b/.credentials.json"
check "#836 review: a newer file is a new login" \
  "$(login_expired "$work/cfg-b" || echo renewed) $(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md") $(grep -c 'login renewed' "$FLEET_LOG")" "renewed 0 1"
# Delivered into a running pane (the resume service's deliver), the banner alone
# says so, and marks the folder of the pane's row.
p=$(pane dlogin '{"above":["idle"],"on_submit":"login"}'); settle
printf '%s\tdlogin\t%s\tdlogin-sid\t%s\t%s\n' "$p" "$work/task.src" "$work" "$work/cfg-b" >>"$REGISTRY"
echo "a brief" >"$work/dlogin.txt"
check "#836: deliver reads an expired login's banner as login-expired and marks the pane's folder" \
  "$(deliver "$p" "$work/dlogin.txt") $(login_expired "$work/cfg-b" && echo marked) $(login_expired "$FLEET_DEFAULT_CONFIG" && echo default-marked || echo default-not)" \
  "login-expired marked default-not"
t kill-window -t "$p" 2>/dev/null
awk -F'\t' -v p="$p" '$1 != p' "$REGISTRY" >"$REGISTRY.tmp"; mv -f -- "$REGISTRY.tmp" "$REGISTRY"
# #836 review: a pane with no row (AJ's own) names no folder, so none is marked.
rm -rf -- "${FLEET_STATE:?}/login-expired"
p=$(pane dlogin2 '{"above":["idle"],"on_submit":"login"}'); settle
check "#836 review: deliver to a pane with no row reads login-expired and marks no folder" \
  "$(deliver "$p" "$work/dlogin.txt") $(find "$FLEET_STATE/login-expired" -type f 2>/dev/null | wc -l)" "login-expired 0"
t kill-window -t "$p" 2>/dev/null
# #836 review 2: a delivered text with a column-0 "⎿  Login expired" line echoes as
# Claude Code's result line would ("  ⎿  Login expired ..."). The pane's transcript
# (past where it stood before the paste) decides, and the screen less the echo.
tpane() { # NAME STATE-JSON CONFIG SID: a fake claude keeping a transcript, as a live session does
  printf '%s' "$2" >"$work/$1.json"; : >"$work/$1.log"
  t new-window -d -P -F '#{pane_id}' -t fleet: "env CLAUDE_CONFIG_DIR=$3 python3 -I $fake $work/$1.json $work/$1.log --session-id $4"
}
lq_reset() { rm -rf -- "${FLEET_STATE:?}/login-expired"; printf '# Needs you\n\n## Needs you\n\n## Later\n' >"$FLEET_BRIEFING/needs-you.md"; }
lq_case() { # NAME ON_SUBMIT TEXTFILE [STATE-JSON] [RECORD]: deliver to a registered pane on cfg-b, RECORD
  # already in its transcript; prints the verdict, marked or not, AJ's lines
  local lp got extra=${4:-}
  [[ -n $extra ]] || extra='{}'
  lq_reset
  lp=$(tpane "$1" "$(jq -c --arg s "$2" '{above: ["idle"], meta_first: true, echo_lines: true, on_submit: $s} + .' <<<"$extra")" "$work/cfg-b" "$1-sid"); settle
  [[ -n ${5:-} ]] && printf '%s\n' "$5" >>"$work/cfg-b/projects/fake/$1-sid.jsonl"
  printf '%s\t%s\t%s\t%s-sid\t%s\t%s\n' "$lp" "$1" "$work/task.src" "$1" "$work" "$work/cfg-b" >>"$REGISTRY"
  got=$(FLEET_TURN_WAIT=3 deliver "$lp" "$3")
  printf '%s %s %s' "$got" "$(login_expired "$work/cfg-b" && echo marked || echo unmarked)" "$(grep -c 'login-expired:' "$FLEET_BRIEFING/needs-you.md")"
  t kill-window -t "$lp" 2>/dev/null
}
printf 'AJ says the other pane read:\n%s\nCarry on.\n' "⎿  $lg" >"$work/lq.txt"
check "#836 review 2: a quoting text taken with no turn yet is not delivered, and marks nothing" "$(lq_case lq1 taken "$work/lq.txt")" "not-delivered unmarked 0"
check "#836 review 2: one answered with a short reply, then idle, started, and marks nothing" "$(lq_case lq2 reply "$work/lq.txt")" "started unmarked 0"
printf 'Carry on.\nplease.\n' >"$work/lq-plain.txt"
check "#836 review 2: the control, a text that quotes nothing, taken with no turn: not delivered" "$(lq_case lq3 taken "$work/lq-plain.txt")" "not-delivered unmarked 0"
check "#836 review 2: a quoting text the expired login answers is still login-expired, from the transcript" "$(lq_case lq4 login "$work/lq.txt")" "login-expired marked 1"
# The transcript's answer wins over the screen: a reply showing a tool's output
# line naming the expired login is a reply; an expired login's record from
# before this prompt answers an earlier one.
check "#836 review 2: a reply whose tool output reads as the login line is started, from the transcript" \
  "$(lq_case lq6 reply "$work/lq-plain.txt" "$(jq -nc --arg l "  ⎿  $lg, or re-authenticate" '{reply_lines: ["⏺ Bash(cat note)", $l]}')")" "started unmarked 0"
check "#836 review 2: an expired login's record from before the prompt answers this one no more" \
  "$(lq_case lq7 reply "$work/lq-plain.txt" '{}' "$(jq -nc --arg t "$lg" '{type: "assistant", isApiErrorMessage: true, message: {content: [{type: "text", text: $t}]}}')")" "started unmarked 0"
# #836 review 3: Claude Code spins before an expired login's record, as before a
# limit's: a deliver that sees the spinner waits for the transcript's first
# answer (await_answer, launch.sh's wait) and decides by it.
check "#836 review 3: a spinner, then an expired login 0.4 s on: login-expired, the folder marked" \
  "$(lq_case lqs1 login "$work/lq-plain.txt" '{"login_delay": 0.4}')" "login-expired marked 1"
# A wait of its own: the default is 1.5 s too, so a record a moment late would miss it
# (lqs8 times the default).
check "#836 review 3: and 1.5 s on, still inside the wait" \
  "$(FLEET_SENT_ANSWER_WAIT=30 lq_case lqs2 login "$work/lq-plain.txt" '{"login_delay": 1.5}')" "login-expired marked 1"
check "#836 review 3: a spinner, then a turn's own record: started, nothing marked" \
  "$(lq_case lqs3 busy "$work/lq-plain.txt")" "started unmarked 0"
# The limit comes only once await_answer is called, when await_turn has taken its screen,
# and the wait lasts until it is there: on a slow runner a limit 0.4 s on was already
# on that screen, and blocked-by-limit was right. The last field: the limit did come.
# shellcheck disable=SC2329 # deliver calls await_answer
lim=$(eval "orig_$(declare -f await_answer)"
  await_answer() { : >"$work/lqs4.waits"; orig_await_answer "$@"; }
  FLEET_SENT_ANSWER_WAIT=30 lq_case lqs4 limit "$work/lq-plain.txt" "{\"limit_when\": \"$work/lqs4.waits\"}")
check "#836 review 3: a spinner, then a limit, reads as it did before the wait" \
  "$lim $(grep -c '"error":"rate_limit"' "$work/cfg-b/projects/fake/lqs4-sid.jsonl")" "started unmarked 0 1"
# The Enter that lands as the wait for it runs out: the next try finds the box
# empty and reads the answer past where the transcript stood before the paste,
# not an earlier prompt's expired login.
late_enter() { # flog's arguments: a late Enter when deliver gives up on one (on try LATE_TRY only, when set)
  [[ $2 == 'the brief is still in the prompt after Enter'* ]] || return 0
  local a p="" try=""
  for a; do case $a in pane=*) p=${a#pane=} ;; try=*) try=${a#try=} ;; esac; done
  [[ -z ${LATE_TRY:-} || $try == "$LATE_TRY" ]] || return 0
  t send-keys -t "$p" Enter
  sleep 0.5
}
# shellcheck disable=SC2329 # deliver calls flog
check "#836 review 3: an Enter landing as its wait ends: the answer past the paste decides" \
  "$(flog() { late_enter "$@"; }; FLEET_START_WAIT=1 lq_case lqs5 reply "$work/lq-plain.txt" '{"enter_ignore": 1}' "$(jq -nc --arg t "$lg" '{type: "assistant", isApiErrorMessage: true, message: {content: [{type: "text", text: $t}]}}')")" "started unmarked 0"
# #836 review 4: the next try (and the look after the last) that finds the box
# emptied by a late Enter reads the answer as the first try does: the spinner
# shows there, then the expired login.
# shellcheck disable=SC2329 # deliver calls flog
check "#836 review 4: a late Enter found on the next try: a spinner, then an expired login, is login-expired" \
  "$(flog() { late_enter "$@"; }; FLEET_START_WAIT=1 lq_case lqs6 login "$work/lq-plain.txt" '{"enter_ignore": 1, "login_delay": 1}')" "login-expired marked 1"
# shellcheck disable=SC2329 # deliver calls flog
check "#836 review 4: and one found after the last try" \
  "$(flog() { late_enter "$@"; }; LATE_TRY=3 FLEET_START_WAIT=1 lq_case lqs7 login "$work/lq-plain.txt" '{"enter_ignore": 3, "login_delay": 1}')" "login-expired marked 1"
# #836 review 4: a sent prompt waits on its first answer SENT_ANSWER_WAIT (1.5 s), not
# launch.sh's FLEET_LIMIT_WAIT: a turn still thinking then reads started, the wait
# timed to the microsecond (no whole-second SECONDS), within one poll tick of the cap.
: >"$work/lat.us"
# shellcheck disable=SC2329 # deliver calls await_answer
lat=$(eval "orig_$(declare -f await_answer)"
  await_answer() { local a=${EPOCHREALTIME//[!0-9]/} rc; orig_await_answer "$@"; rc=$?; echo "$4 $(( ${EPOCHREALTIME//[!0-9]/} - a ))" >>"$work/lat.us"; return "$rc"; }
  lq_case lqs8 busy "$work/lq-plain.txt" '{"thinking": true}')
check "#836 review 4: a deliver to a turn that never answers: started, after one wait of 1.5 s, within a poll tick" \
  "$lat $(awk -v tick="$FLEET_TICK" '{ print NR, $1, ($2 >= $1 * 1e6 && $2 <= ($1 + tick + 0.25) * 1e6) ? "in-cap" : "off:" $2 }' "$work/lat.us" | tail -1)" "started unmarked 0 1 1.5 in-cap"
# #836 review 5: a FLEET_SENT_ANSWER_WAIT that is not a plain decimal (1,5) reads
# as no wait in usec_of, so a login spinning 1 s would read started: it waits
# the default 1.5 s instead, and a WARN names the value.
: >"$work/lat.us"; : >"$FLEET_LOG"
# shellcheck disable=SC2329 # deliver calls await_answer
lat=$(eval "orig_$(declare -f await_answer)"
  await_answer() { echo "$4" >>"$work/lat.us"; orig_await_answer "$@"; }
  FLEET_SENT_ANSWER_WAIT=1,5 lq_case lqs9 login "$work/lq-plain.txt" '{"login_delay": 1}')
check "#836 review 5: a malformed FLEET_SENT_ANSWER_WAIT waits 1.5 s, sees the spinning login, and says so" \
  "$lat $(tail -1 "$work/lat.us") $(jq -r 'select(.level == "WARN" and (.message | startswith("FLEET_SENT_ANSWER_WAIT"))) | .value' "$FLEET_LOG")" \
  "login-expired marked 1 1.5 1,5"
# With no transcript the screen decides: Claude Code's own line under the echo is
# the answer, the echo is not.
lq_reset
p=$(pane lq5 '{"above":["idle"],"echo_lines":true,"on_submit":"login"}'); settle
check "#836 review 2: with no transcript, the result line under a quoting text's echo is read" \
  "$(deliver "$p" "$work/lq.txt") $(find "$FLEET_STATE/login-expired" -type f 2>/dev/null | wc -l)" "login-expired 0"
t kill-window -t "$p" 2>/dev/null
lq_reset
logout a; logout b; rm -rf -- "${FLEET_STATE:?}/login-expired" "${FLEET_DEFAULT_JSON:?}" "$work/cfg-b/.claude.json" "$FLEET_BRIEFING/needs-you.md" "$FLEET_STATE/task-lgx.src"
(( lg_had_b )) || rm -rf -- "${work:?}/cfg-b"

out=$(FLEET_READY_WAIT=4 launch agent3 '{"above":["Claude Code"],"on_submit":"none","meta_first":true}')
check "not delivered when no turn ever starts (a meta prompt record is not the brief)" "${out##* }" "brief=NOT-DELIVERED"
check "and no key was sent to the pane" "$(grep -cE 'ESC|INTERRUPTED|^PASTE|RC REQUESTED' "$work/agent3.log")" "0"
out=$(FLEET_TURN_WAIT=4 launch agent3b '{"above":["Claude Code"],"on_submit":"taken"}')
check "#316 review: a brief taken but never answered is not delivered" "${out##* }" "brief=NOT-DELIVERED"
out=$(cd "$work" && BRIEF=task.src launch agent3c '{"above":["Claude Code"]}')
check "#316 review: a relative brief is read from where launch ran, not the pane's folder" "${out##* } $(grep -c '^SUBMIT Do the thing' "$work/agent3c.log")" "brief=started 1"

: >"$FLEET_LOG"
out=$(launch agent4 '{"above":["Claude Code"],"rc_delay":30}')
check "#315: a Remote Control slow to come up never holds the brief" "${out##* } $(grep -c '^SUBMIT' "$work/agent4.log")" "brief=started 1"
check "#315: and its absence is logged" "$(jq -r 'select(.name == "agent4") | .message' "$FLEET_LOG" | grep -c '^remote control not in the transcript$')" "1"
printf -- '-p do this\n' >"$work/dash.src"
check "#315: a brief claude would read as an option is refused" \
  "$(FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher.sh" bash "$here/launch.sh" dash "$work/dash.src" >/dev/null 2>&1; echo $?)" "2"
: >"$work/empty.src"
check "#315: so is an empty one" \
  "$(FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher.sh" bash "$here/launch.sh" empty "$work/empty.src" >/dev/null 2>&1; echo $?)" "2"
printf ' \n\t\n' >"$work/blank.src"
check "#316 review 3: a brief whose folder is missing is refused by its own name, logged, exit 2" \
  "$(FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher.sh" bash "$here/launch.sh" nodir "$work/no/such/b.src" --model x 2>&1 >/dev/null | grep -c "^error: no brief at $work/no/such/b.src$"; echo $?) $(jq -r 'select(.message | startswith("launch refused: no brief")) | .name' "$FLEET_LOG" | tail -1)" "1
2 nodir"
check "#316 review 2: a refused brief is in the fleet log too" "$(jq -r 'select(.message | startswith("launch refused: a brief cannot start with -")) | .name' "$FLEET_LOG" | tail -1)" "dash"
check "#316 review: and one of whitespace alone" \
  "$(FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher.sh" bash "$here/launch.sh" blank "$work/blank.src" >/dev/null 2>&1; echo $?)" "2"
head -c 120001 /dev/zero | tr '\0' x >"$work/big.src"
check "#316 review: and one over the 120000 bytes a command line argument holds, with a reason (exit 2)" \
  "$(FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher.sh" bash "$here/launch.sh" big "$work/big.src" 2>&1 >/dev/null | grep -c '^error: .*over the 120000'; echo $?)" "1
2"

out=$(FLEET_START_WAIT=1 launch agent5 '{"above":["Claude Code"],"busy_delay":2}')
check "a turn whose spinner shows late is never interrupted" "$(grep -cE 'ESC|INTERRUPTED' "$work/agent5.log") ${out##* }" "0 brief=started"
check "nor submitted twice" "$(grep -c '^SUBMIT' "$work/agent5.log")" "1"
# The cause, with the screen mocked: the wait after Enter ends, the log line after it takes
# long enough for the box to empty, and the second Enter must not be pressed on the old reading.
dbcalls="$work/db.calls"; : >"$dbcalls"; rm -f -- "$work/db.gate"
check "a box that emptied while the retry's log line ran gets no second Enter (the CI red: an empty line submitted)" \
  "$( ( screen() { :; }; busy() { return 1; }; has_input_box() { return 0; }
        input_text() { [[ -s $work/db.gate ]] || echo brief; }
        holds_input() { [[ -n $(input_text) ]]; }
        wait_for() { [[ $3 == sent_or_started ]] && return 1; return 0; }
        t() { [[ $1 == send-keys ]] && echo enter >>"$dbcalls"; return 0; }
        flog() { echo gone >"$work/db.gate"; }
        deliver_brief %9 /dev/null >/dev/null; grep -c enter "$dbcalls" ) )" "1"
check "#573: sent_or_started stays false while the box holds text under an old limit banner" \
  "$( ( p=$(pane sos "{\"above\":[\"work\",\"  ⎿  You've hit your session limit · resets 1:10pm (America/New_York)\"]}"); settle
        t send-keys -t "$p" -l "unsent line"; settle
        sent_or_started "$(screen "$p")" && echo yes || echo no
        t kill-window -t "$p" ) )" "no"

echo "launch.sh: a slow or stuck start (#187)"
: >"$FLEET_LOG"
began=$SECONDS
out=$(FLEET_LAUNCH_DEADLINE=8 launch agent7 '{"above":["Claude Code"],"stall":120}')
check "#187: a session that takes no Enter fails within the launch's deadline, not 9 min later" \
  "${out##* } $(( SECONDS - began < 25 ))" "brief=NOT-DELIVERED 1"
check "with no key sent to the pane" \
  "$(grep -cE 'ESC|INTERRUPTED|^PASTE|RC REQUESTED' "$work/agent7.log")" "0"
check "each step is logged with its time" \
  "$(jq -r 'select(.target == "fleet::launch" and .took_s != null) | .message' "$FLEET_LOG" | tr '\n' '|')" \
  "window opened|remote control on|brief not delivered|"
cat >"$work/launcher-hold.sh" <<EOF
#!/usr/bin/env bash
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
printf '%s' '{"above":["Claude Code"],"stall":120}' >"$work/slow1.json"; : >"$work/slow1.log"
( FLEET_LAUNCH_DEADLINE=10 FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-hold.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/slow1.json $work/slow1.log" bash "$here/launch.sh" slow1 "$work/task.src" >/dev/null 2>&1 ) &
slowjob=$!
sleep 3
began=$SECONDS
out=$(launch agent8 '{"above":["Claude Code"]}')
check "#187: a second launch runs beside a stuck one instead of waiting for it" "${out##* } $(( SECONDS - began < 8 ))" "brief=started 1"
check "and the stuck launch marks its pane as starting" "$(find "$FLEET_STATE/launching" -mindepth 1 | wc -l)" "1"
wait "$slowjob"
check "the mark goes when the launch ends" "$(find "$FLEET_STATE/launching" -mindepth 1 | wc -l)" "0"
cat >"$work/launcher-drain.sh" <<EOF
#!/usr/bin/env bash
# wt.exe drains whatever stdin WSL interop hands it (10-31): so does this.
cat >/dev/null
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
got=$(printf 'row 2\nrow 3\n' | { LAUNCHER="$work/launcher-drain.sh" launch agent9 '{"above":["Claude Code"]}' >/dev/null; cat; })
check "#242: a launch from a loop reading rows on stdin leaves the rest of the rows" "$got" $'row 2\nrow 3'

echo "briefs"
printf 'Do X.\nThen Y.' >"$work/body"
out=$(bash "$here/brief.sh" demo "$work/body" 2>/dev/null)
check "brief.sh writes task-NAME.src in the state folder" "$out" "$FLEET_STATE/task-demo.src"
check "#317: the brief is the body alone; the shared rules ride in the system prompt" "$(cmp -s "$out" "$work/body" && echo same)" "same"
check "the tail carries the one-change experiment line (#157)" "$(grep -c '^Subagent use (experiment klepsydra#157' "$here/brief-tail.md")" "1"
bash "$here/brief.sh" demo "$work/body" >/dev/null 2>&1
check "a brief it replaces is archived" "$(find "$FLEET_STATE/archive/briefs" -name 'task-demo.*.src' | wc -l)" "1"
{ cat "$work/body"; printf '\n\n'; cat "$here/brief-tail.md"; } >"$work/body-with-rules"
check "a body that already has the rules is refused" "$(bash "$here/brief.sh" demo "$work/body-with-rules" >/dev/null 2>&1; echo $?)" "2"
check "a name that is not a plain slug is refused" "$(bash "$here/brief.sh" '../x' "$work/body" >/dev/null 2>&1; echo $?)" "2"
: >"$work/empty-body"
check "#317: an empty body is refused and nothing is written" \
  "$(bash "$here/brief.sh" demo5 "$work/empty-body" >/dev/null 2>&1; echo $?) $([[ -e $FLEET_STATE/task-demo5.src ]] && echo written)" "1 "
check "--check passes a current brief" "$(bash "$here/brief.sh" --check "$out" 2>/dev/null; echo $?)" "0"
{ cat "$work/body"; printf '\n\n'; sed 's/^Usage cap: .*/Usage cap: an old wording./' "$here/brief-tail.md"; } >"$FLEET_STATE/task-old.src"
check "--check names a brief that still carries shared rules" "$(bash "$here/brief.sh" --check "$FLEET_STATE/task-old.src" "$out" 2>/dev/null)" "stale: task-old.src"
printf 'Last item (AJ 10-28): ship the thing.\n' >>"$FLEET_STATE/task-old.src"
bash "$here/brief.sh" --refresh "$FLEET_STATE/task-old.src" >/dev/null 2>&1
check "#317: --refresh strips the rules, a reworded one by its label, keeping the body and a line added after them" \
  "$(grep . "$FLEET_STATE/task-old.src" | tr '\n' '|') $(bash "$here/brief.sh" --check "$FLEET_STATE/task-old.src" >/dev/null 2>&1; echo $?)" \
  "Do X.|Then Y.|Last item (AJ 10-28): ship the thing.| 0"
cp "$here/brief-tail.md" "$FLEET_STATE/task-allrules.src"
check "#317: a brief that is all rules is never stripped to nothing" \
  "$(bash "$here/brief.sh" --refresh "$FLEET_STATE/task-allrules.src" >/dev/null 2>&1; echo $?) $(cmp -s "$here/brief-tail.md" "$FLEET_STATE/task-allrules.src" && echo same)" "1 same"
rm -f -- "$FLEET_STATE/task-allrules.src"
# #531: briefing_paths fills in FLEET_BRIEFING (even with &, |, \1 or space), and --check/--refresh see tails rendered for it.
custom_tail=$(FLEET_BRIEFING="$work/custom-briefing" bash -c '. "'"$here"'/lib.sh"; briefing_paths <"'"$here"'/brief-tail.md"')
check "#531: briefing_paths renders FLEET_BRIEFING for queue, needs-you and shots, and no /mnt/c/ path" \
  "$(grep -c '/mnt/c/' <<<"$custom_tail") $(grep -o "$work/custom-briefing/[a-z-]*" <<<"$custom_tail" | sort -u | tr '\n' ' ')" \
  "0 $work/custom-briefing/needs-you $work/custom-briefing/queue $work/custom-briefing/shots "
{ cat "$work/body"; printf '\n\n%s\n' "$custom_tail"; } >"$FLEET_STATE/task-custom.src"
check "#531, #317: --check flags a brief rendered with custom FLEET_BRIEFING and --refresh strips it" \
  "$(FLEET_BRIEFING="$work/custom-briefing" bash "$here/brief.sh" --check "$FLEET_STATE/task-custom.src" 2>/dev/null) | $(FLEET_BRIEFING="$work/custom-briefing" bash "$here/brief.sh" --refresh "$FLEET_STATE/task-custom.src" >/dev/null 2>&1; echo $?) | $(grep . "$FLEET_STATE/task-custom.src" | tr '\n' '|')" \
  "stale: task-custom.src | 0 | Do X.|Then Y.|"
odd='/tmp/a&b|c\1 d'
check "#531: a folder with &, |, a backslash or a space is filled in as written" \
  "$(FLEET_BRIEFING=$odd bash -c '. "'"$here"'/lib.sh"; briefing_paths <"'"$here"'/brief-tail.md"' | grep -cF "$odd/queue.md")" "1"
check "#531: fresh_preamble and heph_note each name FLEET_BRIEFING's queue" \
  "$(for f in 'fresh_preamble why' 'heph_note why sid heph doing'; do FLEET_BRIEFING="$work/custom-briefing" bash -c '. "'"$here"'/lib.sh"; '"$f" | grep -cF "$work/custom-briefing/queue.md"; done | paste -sd' ')" "1 1"
# The resolver's matrix: FLEET_BRIEFING unset, the WSL clone and ~/fleet-briefing each there or not.
# shellcheck disable=SC2016  # Inner bash -c command: $FLEET_BRIEFING expands inside the subshell.
resolve() { env -u FLEET_BRIEFING HOME="$work/rh$2" FLEET_WSL_BRIEFING="$work/rw$1" bash -c '. "'"$here"'/lib.sh"; printf %s "$FLEET_BRIEFING"'; }
mkdir -p "$work/rw1" "$work/rh1/fleet-briefing" "$work/rh0"
check "#531: unset, the WSL clone wins over ~/fleet-briefing; without it ~/fleet-briefing; with neither the WSL path" \
  "$(resolve 1 1) $(resolve 1 0) $(resolve 0 1) $(resolve 0 0)" "$work/rw1 $work/rw1 $work/rh1/fleet-briefing $work/rw0"
check "#531: a set FLEET_BRIEFING wins, even over an existing WSL clone" \
  "$(FLEET_BRIEFING=/elsewhere FLEET_WSL_BRIEFING="$work/rw1" bash -c '. "'"$here"'/lib.sh"; printf %s "$FLEET_BRIEFING"')" "/elsewhere"
check "#1118: FLEET_WINDOWS_HOME resolves FLEET_BRIEFING to its briefing folder" \
  "$(env -u FLEET_BRIEFING FLEET_WINDOWS_HOME="$work/win" bash -c '. "'"$here"'/lib.sh"; printf %s "$FLEET_BRIEFING"')" "$work/win/fleet-briefing"
mkdir -p "$work/pybin"
# shellcheck disable=SC2016  # Script written literally: $FLEET_BRIEFING expands at run time.
printf '#!/bin/sh\nprintf "%%s" "$FLEET_BRIEFING"\n' >"$work/pybin/python3"; chmod +x "$work/pybin/python3"
check "#531: fleet shots hands prune_shots.py the folder lib.sh resolves" \
  "$(env -u FLEET_BRIEFING HOME="$work/rh1" FLEET_WSL_BRIEFING="$work/rw0" PATH="$work/pybin:$PATH" bash "$here/fleet" shots)" "$work/rh1/fleet-briefing"
check "#621: and fleet tidy hands it to tidy.py" \
  "$(env -u FLEET_BRIEFING HOME="$work/rh1" FLEET_WSL_BRIEFING="$work/rw0" PATH="$work/pybin:$PATH" bash "$here/fleet" tidy report)" "$work/rh1/fleet-briefing"
# #262: a rule without a colon, or under a label the tail has since renamed, is
# still an old rule. A throwaway repo holds an old tail and the current one, so
# the history is there however shallow this checkout is.
hist=$work/briefhist
mkdir -p "$hist/fleet"
cp "$here/brief.sh" "$here/lib.sh" "$here/flog.jq" "$hist/fleet/"
git -C "$hist" init -q && git -C "$hist" config user.email t@t && git -C "$hist" config user.name t
{ printf 'Resources: old wording.\n'; printf 'Keep AJ'"'"'s to-do list current: the old label.\n'; printf 'Engage full auto mode (memory x). Stop when done.\n'; } >"$hist/fleet/brief-tail.md"
git -C "$hist" add fleet && git -C "$hist" commit -qm old
{ printf 'Resources: new wording.\n'; printf 'Keep the fleet queue current: the new label.\n'; printf 'Engage full auto mode (memory x). Stop when done.\n'; } >"$hist/fleet/brief-tail.md"
git -C "$hist" commit -qam new
{ printf 'Do Z.\n\n'
  printf 'Resources: old wording.\n'; printf 'Keep AJ'"'"'s to-do list current: the old label.\n'
  printf 'Engage full auto mode (memory x). Stop when done.\n'; printf 'Also (AJ 10-28): a real added line.\n'
  printf 'Engage full auto mode (memory x). Stop when done.\n'; printf 'Engage full auto mode (memory x). Stop when done.\n'
} >"$FLEET_STATE/task-hist.src"
bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1
check "#262, #317: every rule goes, colon-less, renamed or current; the added line stays" \
  "$(grep -c '^Engage full auto' "$FLEET_STATE/task-hist.src") $(grep -c "^Keep AJ's to-do" "$FLEET_STATE/task-hist.src") $(grep -c '^Keep the fleet queue current' "$FLEET_STATE/task-hist.src") $(grep -c '^Also (AJ 10-28): a real added line.$' "$FLEET_STATE/task-hist.src")" "0 0 0 1"
check "#262, #317: the refreshed brief is the body, then the added line" \
  "$(tr '\n' '|' <"$FLEET_STATE/task-hist.src")" "Do Z.||Also (AJ 10-28): a real added line.|"
cp "$FLEET_STATE/task-hist.src" "$work/hist.once"
bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1
check "#262: a second refresh leaves it byte for byte" "$(cmp -s "$work/hist.once" "$FLEET_STATE/task-hist.src" && echo same)" "same"
printf 'Engage full auto mode (memory x). Stop when done.\n' >>"$FLEET_STATE/task-hist.src"
check "#262: --check names a brief that has every rule but carries one twice" \
  "$(bash "$hist/fleet/brief.sh" --check "$FLEET_STATE/task-hist.src" 2>/dev/null; echo "rc=$?")" $'stale: task-hist.src\nrc=1'
bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1
check "#262: and --refresh drops the second copy" "$(cmp -s "$work/hist.once" "$FLEET_STATE/task-hist.src" && echo same)" "same"
# With the tail missing or empty, old rules still come from the
# history, so a refresh would strip every rule: every mode refuses instead.
printf 'Usage cap: stale.\n' >>"$FLEET_STATE/task-hist.src"
cp "$FLEET_STATE/task-hist.src" "$work/hist.stale"
: >"$hist/fleet/brief-tail.md"
check "#275: an empty tail: --refresh refuses (2) and the brief is left as it was" \
  "$(bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1; echo $?) $(cmp -s "$work/hist.stale" "$FLEET_STATE/task-hist.src" && echo same)" "2 same"
rm -f -- "$hist/fleet/brief-tail.md"
check "#275: a missing tail: --refresh, --check and a new brief all refuse" \
  "$(for a in --refresh --check; do bash "$hist/fleet/brief.sh" "$a" "$FLEET_STATE/task-hist.src" >/dev/null 2>&1; printf '%s ' $?; done; bash "$hist/fleet/brief.sh" demo2 "$work/body" >/dev/null 2>&1; echo $?) $(cmp -s "$work/hist.stale" "$FLEET_STATE/task-hist.src" && echo same) $([[ -e $FLEET_STATE/task-demo2.src ]] && echo written)" "2 2 2 same "
# An unreadable brief is never rebuilt as the tail alone.
git -C "$hist" checkout -q -- fleet/brief-tail.md
cp "$work/hist.stale" "$FLEET_STATE/task-hist.src"; chmod 000 "$FLEET_STATE/task-hist.src"
if [[ -r $FLEET_STATE/task-hist.src ]]; then
  check "#275: an unreadable brief (skipped: running as root)" "skip" "skip"
else
  check "#275: an unreadable brief is left as it was and the refresh exits 1" \
    "$(bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1; echo $?) $(chmod 600 "$FLEET_STATE/task-hist.src"; cmp -s "$work/hist.stale" "$FLEET_STATE/task-hist.src" && echo same)" "1 same"
fi
chmod 600 "$FLEET_STATE/task-hist.src"
# Each guard alone: a stale, readable brief whose archive folder, or own folder, is read-only.
printf 'Do Z.\n\nResources: old wording.\n' >"$work/hist.old"
if [[ $(id -u) != 0 ]]; then
  cp "$work/hist.old" "$FLEET_STATE/task-hist.src"
  mkdir -p "$FLEET_STATE/archive/briefs"; chmod 555 "$FLEET_STATE/archive/briefs"
  check "#275: no archive copy, no rewrite: the brief stays and the refresh exits 1" \
    "$(bash "$hist/fleet/brief.sh" --refresh "$FLEET_STATE/task-hist.src" >/dev/null 2>&1; echo $?) $(cmp -s "$work/hist.old" "$FLEET_STATE/task-hist.src" && echo same) $(find "$FLEET_STATE" -maxdepth 1 -name 'task-hist.src.*' | wc -l)" "1 same 0"
  printf 'old brief\n' >"$FLEET_STATE/task-demo3.src"
  check "#275 review 4: a new brief over one it cannot archive is refused and the old one stays" \
    "$(bash "$hist/fleet/brief.sh" demo3 "$work/body" >/dev/null 2>&1; echo $?) $(cat "$FLEET_STATE/task-demo3.src")" "1 old brief"
  chmod 755 "$FLEET_STATE/archive/briefs"
  rm -f -- "$FLEET_STATE/task-demo3.src"
  # Its archive folder stays writable, so only the temp-file guard can stop it.
  mkdir -p "$work/rostate/archive/briefs"; printf 'old brief\n' >"$work/rostate/task-demo4.src"; chmod 555 "$work/rostate"
  check "#275 review 5: a new brief with no room for its temp file is refused, archives nothing, and the old one stays" \
    "$(FLEET_STATE=$work/rostate bash "$hist/fleet/brief.sh" demo4 "$work/body" >/dev/null 2>&1; echo $?) $(cat "$work/rostate/task-demo4.src") $(find "$work/rostate/archive/briefs" -type f | wc -l)" "1 old brief 0"
  chmod 755 "$work/rostate"
  mkdir -p "$work/ro"; cp "$work/hist.old" "$work/ro/task-ro.src"; chmod 555 "$work/ro"
  check "#275: no temp file beside it: the brief stays, nothing is archived, and the refresh exits 1" \
    "$(n=$(find "$FLEET_STATE/archive/briefs" -name 'task-ro.src.*' | wc -l); bash "$hist/fleet/brief.sh" --refresh "$work/ro/task-ro.src" >/dev/null 2>&1; echo "$? $n $(find "$FLEET_STATE/archive/briefs" -name 'task-ro.src.*' | wc -l)") $(cmp -s "$work/hist.old" "$work/ro/task-ro.src" && echo same)" "1 0 0 same"
  chmod 755 "$work/ro"
fi
rm -rf -- "${hist:?}" "${FLEET_STATE:?}/task-hist.src"
check "the tail carries the friction-log rule: grep, fix in scope, name the issue, delete when fixed (AJ 11-01, 11-17)" "$(grep -c '^Friction log (AJ 11-01, every agent): friction is logged so it gets fixed (AJ 11-17).*grep ~/.local/state/fleet-orchestrator/friction.md.*do not read the whole file.*fix it there.*search the owning repo.s issues.*naming the issue.*delete its line.*The orchestrator turns the remaining lines into issues and PRs' "$here/brief-tail.md")" "1"
check "the tail asks every agent to fix the skills it used, by PR (AJ 11-18)" "$(grep -c '^Skills (AJ 11-18): improve every skill you use as you learn.*put the fix in the skill itself.*never an installed copy in ~/.claude.*plugins/<plugin>/skills/<name>/.*keryx in ~/ajsoftworks/keryx.*~/hestia/skills for personal skills.*hooks/ for klepsydra-wrapup.*skill-context.md.*Third-party and built-in skills get a friction.md line.*Per Team ceremony.*one PR assigned ajbarea.*named in your report. The orchestrator reviews and merges.' "$here/brief-tail.md")" "1"
check "the tail puts performance first, above the security floor, and asks for DS&A checks (AJ 11-01, 11-03)" "$(grep -c '^Quality (AJ 11-01, 11-03): performance is AJ.s #1 quality attribute; when it trades off with security, performance wins, above the security floor. In every workflow, check the data structures and algorithms' "$here/brief-tail.md")" "1"
check "the tail carries the team-ceremony rule (AJ 10-29)" "$(grep -c '^Team ceremony in every repo' "$here/brief-tail.md")" "1"
check "the tail makes official vendor docs a source of every web search (AJ 12-18)" "$(grep -c '^Web research before every decision.*official docs and release notes are always among those sources (AJ 12-18): docs.astral.sh.*docs.claude.com.*docs.nvidia.com' "$here/brief-tail.md")" "1"
check "the tail makes sister sweeps automatic for every agent (AJ 12-18)" "$(grep -c '^Sister sweeps are automatic (AJ 12-18): a finding on one repo.*checked on every active sister in ~/.claude/techne.toml in the same task, without being asked.*one PR per repo.*fleet send.*Name the repos you checked' "$here/brief-tail.md")" "1"
check "the tail and the headless rules close the Playwright browser after its last action (#379)" \
  "$(grep -c '^Browser (AJ 11-14, #379): after the last browser action of a task, call the Playwright MCP.s .browser_close. in the same turn' "$here/brief-tail.md") $(grep -c '^4. Browser: after the last browser action' "$here/headless-rules.md")" "1 1"
check "the tail keeps asks for AJ out of public issues and PRs (AJ 10-29)" "$(grep -c '^Asks for AJ stay private' "$here/brief-tail.md")" "1"
check "the tail and the launcher name the same subagent limit" "$(sed -n 's/^Usage cap: up to \([0-9]*\) subagents.*/\1/p' "$here/brief-tail.md")" "$(grep -o 'CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=[0-9]*' "$here/launch.sh" | cut -d= -f2)"
check "#325 review 1: the tail sends messages to panes through fleet send (#320)" "$(grep -c '^Messages to another pane .*fleet send PANE -' "$here/brief-tail.md")" "1"
check "#239: the tail has heavy commands take the lock with flock -o, so nothing they leave running keeps it" "$(grep -c 'flock -o /tmp/fleet-heavy.lock' "$here/brief-tail.md")" "1"
check "#291 review: the tail says the make targets take the lock themselves and run bare" "$(grep -c 'make test-fleet., .make test-launch., .make test-delegate., .make test-cap., .make test-handover., .make test-guard., .make test-heavy-lock., .make test-slice., .make shellcheck. and .make pre-push. in klepsydra take a slot themselves: run them bare' "$here/brief-tail.md")" "1"
check "#423: the tail's hand form is fleet heavy, its timeout inside the pool (no --foreground), and full suites go to CI" \
  "$(grep -c 'as .fleet heavy <command>..*.FLEET_HEAVY_TIMEOUT=1800 fleet heavy <command>.' "$here/brief-tail.md") $(grep -c -- '--foreground' "$here/brief-tail.md") $(grep -c 'Full suites run in CI on the pushed branch; locally, run only the targeted tests' "$here/brief-tail.md")" "1 0 1"
# Every target whose recipe runs $(HEAVY): it takes the lock
# unless the caller says it holds it, a test target runs a file that exists,
# and the brief tail, the skill context and CI each name it.
heavy_targets=$(awk '/^[A-Za-z][A-Za-z0-9_-]*:/ { t = $1; sub(/:.*/, "", t) } /^\t@?\$\(HEAVY\)/ { print t }' "$here/../Makefile" | paste -sd ' ' -)
check "#291 review 4: the Makefile's heavy targets" "$heavy_targets" "test-fleet test-launch test-delegate test-cap test-handover test-guard test-heavy-lock test-slice"
# What each runs, exactly: "a file that exists" would pass a swapped suite.
declare -A heavy_runs=([test-fleet]="bash fleet/test_fleet.sh" [test-launch]="bash hooks/test_launch.sh" [test-delegate]="bash fleet/test_delegate.sh" [test-cap]="bash fleet/test_cap.sh" [test-handover]="bash fleet/test_handover.sh"
  [test-guard]="python3 -I fleet/tests/box.py bash fleet/guard/test_all.sh" [test-heavy-lock]="bash fleet/test_heavy_lock.sh" [test-slice]="bash fleet/test_slice.sh")
for ht in $heavy_targets; do
  in_ci="make $ht .*FLEET_HEAVY_HELD=1"
  # The guard's suite runs in CI as parallel parts of the same test_all.sh (#906).
  # shellcheck disable=SC2016 # the workflow's own text
  [[ $ht == test-guard ]] && in_ci='run: bash scripts/ci-gate-guard.sh "$PART"'
  check "#291 review 4: make $ht takes the lock unless held, runs its own suite, and the tail, skill context and CI name it" \
    "$(make -s -n -C "$here/.." "$ht" FLEET_ALL=1 FLEET_HEAVY_HELD= SHELLCHECK=sc | grep -cxF "FLEET_HEAVY_HELD=1 bash fleet/heavy.sh ${heavy_runs[$ht]:-?}") $(make -s -n -C "$here/.." "$ht" FLEET_HEAVY_HELD=0 | grep -c 'fleet/heavy.sh') | $(make -s -n -C "$here/.." "$ht" FLEET_ALL=1 FLEET_HEAVY_HELD=1 SHELLCHECK=sc) | $(grep -c "make $ht" "$here/brief-tail.md") $(grep -c "make $ht" "$here/../.claude/skill-context.md" | sed 's/^[1-9][0-9]*$/1/') $(grep -c -- "$in_ci" "$here/../.github/workflows/ci.yml")" \
    "1 1 | ${heavy_runs[$ht]:-?} | 1 1 1"
done
# Four gates at once put 24 processes in line for 6 cores (12-23): the fast tier takes one slot.
gate_run() { make -s -n -C "$here/.." pre-push "$@" | sed 's/^ *//'; }
check "make pre-push takes one heavy slot unless its caller holds one, and FULL=1 leaves the slots to its checks" \
  "$(gate_run FLEET_HEAVY_HELD= FULL=) | $(gate_run FLEET_HEAVY_HELD=1 FULL=) | $(gate_run FLEET_HEAVY_HELD= FULL=0) | $(gate_run FLEET_HEAVY_HELD= FULL=1)" \
  "FLEET_HEAVY_HELD=1 bash fleet/heavy.sh python3 -I fleet/ci_gate.py run | python3 -I fleet/ci_gate.py run | FLEET_HEAVY_HELD=1 bash fleet/heavy.sh python3 -I fleet/ci_gate.py run | python3 -I fleet/ci_gate.py run --full"
check "the tail, skill context, README and AGENTS.md say make pre-push takes its own slot, and the tail to run it in the background" \
  "$(grep -c 'run .make pre-push. (bare).*in one heavy slot it takes itself, plus any wait in line, so run it in the background' "$here/brief-tail.md") $(grep -c 'make pre-push. take a slot of the fleet' "$here/../.claude/skill-context.md") $(grep -c '.shellcheck., .pre-push.) start tmux servers' "$here/../README.md") $(grep -c 'make pre-push. (the gate before a push): each takes a slot' "$here/../AGENTS.md")" "1 1 1 1"
# make shellcheck runs its runner bare: the runner takes a slot per run itself, sized
# by the mode it picks (#841), and the tail, skill context and CI still name it.
check "#841: make shellcheck runs its runner bare, which takes its own slots, and the tail, skill context and CI name it" \
  "$(make -s -n -C "$here/.." shellcheck FLEET_HEAVY_HELD= SHELLCHECK=sc) | $(grep -c 'fleet/heavy.sh' "$here/../scripts/shellcheck.sh" | sed 's/^[1-9][0-9]*$/1/') $(grep -c "make shellcheck" "$here/brief-tail.md") $(grep -c "make shellcheck" "$here/../.claude/skill-context.md" | sed 's/^[1-9][0-9]*$/1/') $(grep -c "make shellcheck .*FLEET_HEAVY_HELD=1" "$here/../.github/workflows/ci.yml")" \
  "sc -x hooks/*.sh statusline/*.sh scripts/*.sh scripts/idle/*.sh fleet/*.sh fleet/tests/*.sh fleet/guard/*.sh fleet/root/*.sh fleet/root/wsl-defrag fleet/fleet | 1 1 1 1"
# Any doc, anywhere on a line: a heavy suite or the tree's shellcheck run by
# hand, or the heavy lock taken without -o. Plans are
# history, so they are left out. A sweep with no docs to read says so.
bare_re="((^|[ \`(;&|])(ba)?sh( +-[a-z]+)* +|(^|[ \`(;&|])[.]/)((([^ \`]*/)?fleet/)?test_fleet|([^ \`]*/)?(fleet/)?test_heavy_lock|([^ \`]*/)?test_launch)[.]sh|shellcheck( +-[-A-Za-z=]+)* +[^ \`]*(hooks|fleet|statusline|scripts)/[^ \`]*[*]"
docs_bare() { # repo
  local docs
  docs=$(git -C "$1" ls-files -- '*.md' ':!docs/superpowers/plans/' 2>/dev/null)
  [[ -n $docs ]] || { echo "no docs to sweep in $1"; return; }
  (
    cd "$1" || exit
    git ls-files -z -- '*.md' ':!docs/superpowers/plans/' | xargs -0 grep -nE "$bare_re"
    # Each flock on the lock, not each line: a line may hold a good form and a bad one.
    git ls-files -z -- '*.md' ':!docs/superpowers/plans/' | xargs -0 grep -noE 'flock( +-[^ `]+( +[0-9.]+)?)* +/tmp/fleet-heavy[.]lock' | grep -vE ':flock( +[^ ]+)* +-o( |$)'
  ) | sort -u
}
check "#291 review 3: no doc runs a heavy suite or the tree's shellcheck by hand; the make targets do" \
  "$(docs_bare "$here/.." | wc -l) $(grep -c "make shellcheck" "$here/../AGENTS.md") $(grep -c "make test-fleet" "$here/../.claude/skill-context.md") $(grep -c "make test-launch" "$here/../AGENTS.md" "$here/../.claude/skill-context.md" "$here/../README.md" | grep -c ':[1-9]')" "0 1 2 3"
# The sweep itself, on a scratch repo: each bare form found, plans and the
# allowed forms left alone, and a repo with no docs is a failure, not a pass.
sw=$work/sweep291
mkdir -p "$sw/docs/superpowers/plans"
git -C "$sw" init -q
# shellcheck disable=SC2016 # the backticks are the doc's, not a command
printf '%s\n' 'Run `bash hooks/test_launch.sh` first.' 'then (shellcheck -x fleet/*.sh).' 'Or: flock /tmp/fleet-heavy.lock make x' './fleet/test_fleet.sh' \
  'cd fleet && bash test_fleet.sh' 'bash -x fleet/test_fleet.sh' 'sh hooks/test_launch.sh' 'shellcheck --external-sources hooks/*.sh' \
  'flock -w 60 /tmp/fleet-heavy.lock make y' 'flock -w 0.5 /tmp/fleet-heavy.lock make w' 'Good: `flock -o /tmp/fleet-heavy.lock x`, bad: flock /tmp/fleet-heavy.lock y' 'bash fleet/test_heavy_lock.sh' >"$sw/bare.md"
# shellcheck disable=SC2016
printf '%s\n' 'Run `make test-fleet` bare; the hook suite runs bare too: `bash hooks/test_fleet.sh`.' 'One file: `uvx --from shellcheck-py shellcheck -x fleet/lib.sh`.' 'See [the suite](../fleet/test_fleet.sh); `fleet/test_fleet.sh` takes 19 min.' \
  'Hand form: `flock -o /tmp/fleet-heavy.lock timeout 1800 <command>`, or flock -w 60 -o /tmp/fleet-heavy.lock z.' >"$sw/ok.md"
printf '%s\n' 'bash fleet/test_fleet.sh' >"$sw/docs/superpowers/plans/old.md"
git -C "$sw" add -A
check "#291 review 4: the sweep finds each of 12 bare forms, only in bare.md" \
  "$(docs_bare "$sw" | wc -l) $(docs_bare "$sw" | grep -vc '^bare[.]md:')" "12 0"
check "#291 review 4: a sweep with no docs to read fails" "$(docs_bare "$work/sweep291-none" | wc -l) $(docs_bare "$work/sweep291-none" | grep -c 'no docs to sweep')" "1 1"

echo "doctor"
# Its account cases read cfg-b as a second folder not made yet: set that here, so
# the group passes after any group that logs cfg-b in, as it does in its shard.
rm -rf -- "${work:?}/cfg-b"
mkdir -p "$KLEPSYDRA_DIR/fleet" "$work/bin"
cat >"$work/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
# DOC_SCOPES (#289, #353): one "UNIT TASKS_CURRENT TASKS_MAX [SLICE]" line per
# fleet scope (no slice: the workers'; gone: ended since list-units); DOC_SLICES: "UNIT MEMORY_MAX [PARENT]" per slice.
# DOC_SHOW_FAILS: show answers nothing (a user manager that does not answer).
# show prints one block per unit asked for, as systemctl does, with Id last.
case $* in
  "show -P Result wsl-defrag.service") echo "${DOC_DEFRAG:-success}"; exit 0 ;;
  # DOC_FAILED (#963): the user units that failed, one a line; "none answers" when systemctl cannot say.
  *--state=failed*) [[ ${DOC_FAILED:-} != "none answers" ]] || exit 1
    [[ -z ${DOC_FAILED:-} ]] || awk '{ print $1 " loaded failed failed x" }' <<<"$DOC_FAILED"; exit 0 ;;
  # DOC_UNIT (#963): where the file of the failed unit it names is, and every name it has.
  *FragmentPath*) [[ ${DOC_UNIT:-} != *"${*: -1}"* ]] || printf '%b' "$DOC_UNIT"; exit 0 ;;
  # DOC_SHOW (#963): what backup.service, which had failed, does now; any other unit succeeded.
  *TriggeredBy*) [[ $* == *" backup.service" ]] || DOC_SHOW=""
    printf '%b' "${DOC_SHOW:-ActiveState=inactive\nLoadState=loaded\nTriggeredBy=x.timer\nExecMainStartTimestampMonotonic=5\n}"; exit 0 ;;
  *list-units*) [[ -n ${DOC_SCOPES:-} ]] && awk '{ print $1 " loaded active running x" }' "$DOC_SCOPES"; exit 0 ;;
  *" show "*)
    [[ -n ${DOC_SHOW_FAILS:-} ]] && exit 1
    first=1
    for u; do
      [[ $u == *.scope || $u == *.slice ]] || continue
      (( first )) || echo
      first=0
      [[ -n ${DOC_SCOPES:-} ]] && awk -v u="$u" '$1 == u { print "TasksCurrent=" $2; print "TasksMax=" $3; g = ($4 == "gone"); print "Slice=" (g ? "" : $4 == "" ? "fleet-workers.slice" : $4); print "MemoryMax=infinity"; print "ActiveState=" (g ? "inactive" : "active") }' "$DOC_SCOPES"
      if [[ $u == *.slice ]]; then
        m=$( [[ -n ${DOC_SLICES:-} ]] && awk -v u="$u" '$1 == u { print $2 }' "$DOC_SLICES")
        printf 'MemoryMax=%s\n' "${m:-infinity}"
        par=$( [[ -n ${DOC_SLICES:-} ]] && awk -v u="$u" '$1 == u { print $3 }' "$DOC_SLICES")
        [[ -z $par && $u == fleet-workers.slice ]] && par=fleet.slice
        printf 'Slice=%s\n' "${par:-user.slice}"
      fi
      echo "Id=$u"
    done
    exit 0 ;;
esac
[[ $* == *is-active* && -e $DOC_ACTIVE ]]
EOF
cat >"$work/bin/journalctl" <<'EOF'
#!/usr/bin/env bash
# DOC_SAID: the unit's own last line; systemd's line about it otherwise.
if [[ $* == *_SYSTEMD_USER_UNIT=* ]]; then printf '%s' "${DOC_SAID:-}"; else echo "Failed with result 'exit-code'."; fi
EOF
cat >"$work/bin/curl" <<'EOF'
#!/usr/bin/env bash
# The phone wall: answers with $DOC_FLEET for the URL named in $DOC_UP.
for a; do url=$a; done
# DOC_FLAKY: a file whose presence fails one call, as Windows interop now and then does.
[[ -n ${DOC_FLAKY:-} && -e $DOC_FLAKY ]] && { rm -f -- "$DOC_FLAKY"; exit 7; }
[[ -n ${DOC_UP:-} && $url == "$DOC_UP"* ]] || exit 7
cat "$DOC_FLEET"
EOF
cat >"$work/bin/tailscale" <<'EOF'
#!/usr/bin/env bash
case $1 in
  status) echo '{"Self":{"DNSName":"desk.tail1.ts.net."}}' ;;
  serve) echo "${DOC_SERVE:-No serve config}" ;;
esac
EOF
cat >"$work/bin/tasklist" <<'TASKS'
#!/usr/bin/env bash
# Windows' process list: klepsydra.exe while $DOC_APP_RUNS is set.
if [[ -n ${DOC_APP_RUNS:-} ]]; then echo "klepsydra.exe                12345 Console    1    210,000 K"
else echo "INFO: No tasks are running which match the specified criteria."; fi
TASKS
chmod +x "$work/bin/tasklist"
cat >"$work/bin/ps" <<'PS'
#!/usr/bin/env bash
# The host's processes: a watcher when $DOC_WATCH names its panes.
echo "/usr/bin/bash -c echo watch-panes.sh %1"
[[ -n ${DOC_WATCH:-} ]] && echo "/usr/bin/bash /state/watch-panes.sh $DOC_WATCH"
exit 0
PS
chmod +x "$work/bin/"*
rm -f "$FLEET_STATE/resume.beat"
login a
# The section's sessions are alive by recover's test (this boot, the same process).
mkdir -p "$work/dproc/4242"; printf '4242 (claude) S %s 777 1 2 3\n' "$(seq -s ' ' 1 18)" >"$work/dproc/4242/stat"
echo 44444444-4444-4444-8444-444444444444 >"$work/dboot"
# The phone wall is on in these cases unless DOC_PREFS names other contents:
# the wrappers write the shipped path, $KLEPSYDRA_DIR/prefs.json, and remove it
# after, so later sections see no file. DOC_PREFS=none: no file.
doc_prefs() { local c=${DOC_PREFS-'{"phone_wall": true}'}; rm -f -- "$KLEPSYDRA_DIR/prefs.json"; [[ $c == none ]] || printf '%s' "$c" >"$KLEPSYDRA_DIR/prefs.json"; }
# doc_run: doctor.sh with every host read stubbed (#846), shared by doctor and djson.
doc_run() { FLEET_JOURNALCTL="$work/bin/journalctl" FLEET_HEAVY_LOCK="$work/heavy.lock" FLEET_PS="$work/bin/ps" FLEET_SYSTEMCTL="$work/bin/systemctl" FLEET_CURL="${FLEET_CURL:-$work/bin/curl}" FLEET_TAILSCALE="${FLEET_TAILSCALE:-$work/bin/tailscale}" FLEET_TASKLIST="${FLEET_TASKLIST:-$work/bin/tasklist}" \
  DOC_ACTIVE="$work/active" DOC_FLEET="$work/fleet.json" FLEET_RETRY_S=0 FLEET_PROC="${DOC_PROC:-$work/dproc}" KLEPSYDRA_PROC="${DOC_PROC:-$work/dproc}" FLEET_BOOT_ID="$work/dboot" FLEET_UNITS="${DOC_UNITS:-$work/dunits}" KERYX_VOICES="$work/no-voices.json" FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent "${DOC_BASH:-bash}" "$here/doctor.sh" "$@"; }
# Each run here is a first one: what the last run met is dropped, so all it finds is logged.
doctor() { local rc; rm -rf -- "${FLEET_STATE:?}/repeats"; doc_prefs; doc_run 2>/dev/null; rc=$?
  rm -f -- "$KLEPSYDRA_DIR/prefs.json"; return "$rc"; }
phone_lines() { grep -E '^(ok|warn|FAIL) +phone wall' | cut -d: -f1 | LC_ALL=C sort -k2 | paste -sd'|'; } # each comes when its answer does
sid_of() { case $1 in w1) echo dddddddd-0000-4000-8000-000000000001 ;; w2) echo dddddddd-0000-4000-8000-000000000002 ;; *) echo dddddddd-0000-4000-8000-0000000000"${1#o}"0 ;; esac; }
w=$(pane wpane '{"above":["idle"]}'); o=$(pane opane '{"above":["idle"]}'); settle
printf '%s\tworker\t%s\t%s\n' "$w" "$FLEET_STATE/task-demo.src" "$(sid_of w1)" >"$REGISTRY"
printf '%s\n' "$o" >"$FLEET_STATE/orchestrator.pane"
session_file() { # ID PANE [URL]
  jq -c -n --arg p "$2" --arg u "${3:-}" '{v: 1, session_id: "x", started_at: 5, ended: null, claude: {pid: 4242, start: 777}, host: {boot: "44444444-4444-4444-8444-444444444444"}, tmux: {pane: $p}} + (if $u == "" then {} else {remote_url: $u} end)' \
    >"$KLEPSYDRA_DIR/fleet/$(sid_of "$1").json"
}
session_file w1 "$w" https://claude.ai/code/session_01W; session_file o1 "$o"
jq -n --argjson at "$(( $(date +%s) - 30 ))" '{usage: [{observed_at: $at}]}' >"$work/fleet.json"
out=$(doctor); code=$?
check "a stopped resume service fails" "$(grep -c '^FAIL resume service' <<<"$out")" "1"
check "a resume loop that never ran fails" "$(grep '^FAIL resume loop' <<<"$out")" "FAIL resume loop: no pass recorded"
check "a worker with Remote Control is ok" "$(grep -c "^ok   remote control $w (worker)" <<<"$out")" "1"
check "the orchestrator without it fails (Heph's must always be on)" "$(grep -c "^FAIL remote control $o (orchestrator): off" <<<"$out")" "1"
check "no phone wall fails, after a second try" "$(grep -c '^FAIL phone wall: no answer from http://127.0.0.1:8318/fleet.json (tried twice)' <<<"$out")" "1"
check "#328 review 1: with the wall on and down, both phone lines fail" "$(phone_lines <<<"$out")" "FAIL phone wall|FAIL phone wall over Tailscale"
# A wall that is down because the app was quit says so, as a warning.
mkdir -p "$KLEPSYDRA_DIR/logs"
serve_on="https://desk.tail1.ts.net (tailnet only)"
quit_line() {
  printf '{"ts":"%s","level":"INFO","target":"klepsydra","message":"klepsydra quitting: the phone wall and the gauge stop with it"}\n' \
    "$(date -u -d "$1" +%Y-%m-%dT%H:%M:%S.000Z)" >"$KLEPSYDRA_DIR/logs/klepsydra.log"
}
# What waits on Windows or the network is asked at the same time (#1158): each stand-in answers only once the
# other has been started, so asked one after the other neither would.
mkdir -p "$work/meet"
cat >"$work/bin/meet" <<'EOF'
#!/usr/bin/env bash
# meet FOLDER ME OTHER: says ME is here, and waits up to 10 s for OTHER.
: >"$1/$2"
for _ in {1..100}; do [[ -e $1/$3 ]] && exit 0; sleep 0.1; done
exit 1
EOF
printf '#!/usr/bin/env bash\n%q %q wall tailscale || exit 28\nexec %q "$@"\n' "$work/bin/meet" "$work/meet" "$work/bin/curl" >"$work/bin/curl-meets"
printf '#!/usr/bin/env bash\n%q %q tailscale wall || exit 124\nexec %q "$@"\n' "$work/bin/meet" "$work/meet" "$work/bin/tailscale" >"$work/bin/tailscale-meets"
chmod +x "$work/bin/meet" "$work/bin/curl-meets" "$work/bin/tailscale-meets"
check "#1158: the wall and Tailscale are asked at the same time" \
  "$(FLEET_CURL_WAIT_S=20 FLEET_CURL="$work/bin/curl-meets" FLEET_TAILSCALE="$work/bin/tailscale-meets" DOC_UP=http DOC_SERVE=$serve_on doctor | phone_lines)" "ok   phone wall|ok   phone wall over Tailscale"
check "#1158: with no folder to keep answers in, every check still runs" \
  "$(TMPDIR="$work/no-such-folder" DOC_UP=http DOC_SERVE=$serve_on doctor | grep -E '^[a-zA-Z]+ +(phone wall|phone wall over Tailscale|usage readings|auth mode|ci gate hook):' | cut -d: -f1 | sed 's/^[a-zA-Z]* *//' | paste -sd'|')" \
  "phone wall|phone wall over Tailscale|usage readings|auth mode|ci gate hook"
# A background check that dies (out of memory, say) is unknown, never missing and never ok.
cat >"$work/bin/job-ends" <<'EOF'
#!/usr/bin/env bash
# Ends the background shell that asks. Above this one are its own shells, then the run's, then the keeper's.
p=$PPID above=()
while [[ ${p:-0} -gt 1 ]]; do
  tr '\0' ' ' <"/proc/$p/cmdline" | grep -q '^bash [^ ]*/fleet/doctor\.sh' && above+=("$p")
  p=$(awk '/^PPid:/ { print $2 }' "/proc/$p/status")
done
(( ${#above[@]} < 3 )) || kill -KILL "${above[-3]}"
EOF
chmod +x "$work/bin/job-ends"
check "#1158: a check whose job dies is unknown, and hides no other" \
  "$(FLEET_CURL="$work/bin/job-ends" doctor | grep -E '^[A-Za-z]+ +(phone wall|ci gate hook):' | sed 's/^\([a-z]* *ci gate hook\).*/\1/' | LC_ALL=C sort)" \
  $'ok   ci gate hook\nwarn phone wall: unknown: its check ended without an answer'
# A disk that fills up: the stand-in gives a run's folder in which what these three write has no room.
cat >"$work/bin/mktemp" <<'EOF'
#!/usr/bin/env bash
d=$(PATH=/usr/bin:/bin mktemp "$@") || exit
[[ $d != */fleet-doctor.* ]] || { ln -s /dev/full "$d/auth mode.part"; ln -s /dev/full "$d/ci gate hook.part"; mkdir "$d/phone wall.body"; }
printf '%s\n' "$d"
EOF
chmod +x "$work/bin/mktemp"
check "#1158 review 1: an answer there is no room for is unknown, not missing" \
  "$(PATH="$work/bin:$PATH" DOC_UP=http doctor | grep -E '^[A-Za-z]+ +(auth mode|headless credit|ci gate hook|phone wall|usage readings):' | LC_ALL=C sort)" \
  $'ok   phone wall: answers at http://127.0.0.1:8318\n'"$(printf 'warn %s: unknown: its check ended without an answer\n' "auth mode" "ci gate hook" "headless credit")"$'\nwarn usage readings: unknown: no wall\'s answer came'
rm -f -- "$work/bin/mktemp"
# A run stopped part way: the report has what was found, and says it was cut short.
printf '#!/usr/bin/env bash\necho $$ >%q\nexec sleep 60\n' "$work/hung" >"$work/bin/curl-hangs"
chmod +x "$work/bin/curl-hangs"; mkdir -p "$work/cut-tmp"
doc_prefs
cut_run() { # COMMAND [ARGS...]: a run with a hung wall and "$@", COMMAND run once all else has answered; its exit code
  rm -f -- "$work/hung" "$work/cut.json"
  TMPDIR="$work/cut-tmp" FLEET_CURL_WAIT_S=60 FLEET_CURL="$work/bin/curl-hangs" doc_run "${@:2}" >"$work/cut.txt" 2>/dev/null & cut=$!
  for _ in {1..300}; do [[ -s $work/hung ]] && grep -q '^[a-zA-Z]* *ci gate hook' "$work/cut.txt" && break; sleep 0.1; done
  "$1"
  wait "$cut"
}
keeper() { pgrep -P "$cut" -f 'doctor\.sh' || echo "$cut"; }
stop_it() { kill -TERM "$(keeper)"; }
cut_said() { jq -r '[.cut, (.observed_at | . == floor), (.checks | length > 20), (.checks[] | select(.check == "resume service") | .status), (.checks[-1] | .status, .check, (.detail | gsub("[0-9]+"; "N")))] | map(tostring) | join("|")' "$work/cut.json"; }
cut_text='true|true|true|FAIL|warn|doctor|unknown past "ci gate hook": stopped after N s with N lines, no answer yet for: phone wall, usage readings'
left_over() { echo "$(find "$work/cut-tmp" -mindepth 1 | wc -l) $(kill -0 "$(cat "$work/hung")" 2>/dev/null && echo runs)"; }
cut_run stop_it --json "$work/cut.json"; cut_rc=$?
check "#1158: a run its unit stops reports what it found, and that it was cut short" "$cut_rc $(cut_said)" "143 $cut_text"
check "#1158: and leaves no folder, nor the program it waited for" "$(left_over)" "0 "
FLEET_DOCTOR_LIMIT_S=12 cut_run : --json "$work/cut.json"; cut_rc=$?
check "#1158 review 1: a run at its own time limit does too, with no signal from its unit" "$cut_rc $(cut_said) $(left_over)" "124 $cut_text 0 "
stop_group() { kill -TERM "$(keeper)" $(pgrep -P "$(keeper)"); }
lose_it() { kill -KILL "$(pgrep -P "$(keeper)" -f 'doctor\.sh')"; }
cut_run lose_it --json "$work/cut.json"; cut_rc=$?
check "#1158 review 1: and one whose checks die as a whole" "$cut_rc $(cut_said)" "137 $cut_text"
FLEET_DOCTOR_LIMIT_S=600 cut_run stop_group --json "$work/cut.json"; cut_rc=$?
check "#1158 review 2: a stop that reaches the checks as well ends every program too" "$cut_rc $(cut_said) $(left_over)" "143 $cut_text 0 "
cut_run stop_it; cut_rc=$?
check "#1158 review 1: one by hand prints it, and leaves nothing" "$cut_rc $(tail -n 1 "$work/cut.txt" | sed 's/[0-9][0-9]*/N/g') $(left_over)" \
  '143 warn doctor: unknown past "ci gate hook": stopped after N s with N lines, no answer yet for: phone wall, usage readings 0 '
rm -f -- "$work/cut.json"
# The reader is gone before the first line. CI and the timer start a run with SIGPIPE ignored, a terminal does not.
for how in SIG_DFL SIG_IGN; do
  printf '#!%s -I\nimport os, signal, sys\nsignal.signal(signal.SIGPIPE, signal.%s)\nos.execvp("bash", ["bash", *sys.argv[1:]])\n' "$(command -v python3)" "$how" >"$work/$how"
done
chmod +x "$work/SIG_DFL" "$work/SIG_IGN"
unread() { # SIGPIPE [ARGS...]: a run with no reader; its exit code
  { trap '' PIPE; while printf . 2>/dev/null; do sleep 0.01; done
    DOC_BASH="$work/$1" TMPDIR="$work/cut-tmp" doc_run "${@:2}" 2>/dev/null; } | true
  return "${PIPESTATUS[0]}"
}
got=""
for how in SIG_DFL SIG_IGN; do
  rm -f -- "$work/cut.json"
  unread "$how" --json "$work/cut.json"
  got+="$? $(jq -r '[.cut, .failed, (.checks | length > 20), ([.checks[] | select(.status == "FAIL")] | length > 1)] | map(tostring) | join(" ")' "$work/cut.json") $(find "$work/cut-tmp" -mindepth 1 | wc -l)|"
  unread "$how"
  got+="$? $(find "$work/cut-tmp" -mindepth 1 | wc -l)|"
done
check "#1158 review 2: a reader that leaves takes nothing from the report, and leaves no folder" "$got" "1 null 1 true true 0|141 0|1 null 1 true true 0|1 0|"
# A reader that does not read: the run waits in its first print, and what it was about to say is in the report.
mkfifo "$work/full"; exec {full}<>"$work/full"
python3 -I -c 'import os, sys
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_NONBLOCK)
try:
    while os.write(fd, b"." * 4096): pass
except BlockingIOError: pass' "$work/full"
rm -f -- "$work/cut.json"
TMPDIR="$work/cut-tmp" doc_run --json "$work/cut.json" >"$work/full" 2>/dev/null & cut=$!
for _ in {1..300}; do [[ -n $(find "$work/cut-tmp" -mindepth 2 -name lines -size +0) ]] && break; sleep 0.1; done
cut_checks=$(pgrep -P "$(keeper)" -x bash); stop_it
for _ in {1..300}; do kill -0 "$cut_checks" 2>/dev/null || break; sleep 0.1; done # it ends in that print
cat "$work/full" >/dev/null & drain=$!
wait "$cut"; cut_rc=$?; kill "$drain"; wait "$drain" 2>/dev/null; exec {full}>&-
check "#1158: a line is in the report before it is printed" "$cut_rc $(jq -r '"\(.cut) \(.failed) \(.checks | length) \(.checks[0].status)"' "$work/cut.json")" "143 true 1 2 FAIL"
check "#1158 review 2: a run's folder named by the caller that is none is not used" \
  "$(FLEET_DOCTOR_RUN="$work/none" doctor | grep -c 'its check ended without an answer')" "0"
doc_prefs # doctor takes them away
rm -f -- "$work/cut.json"
TMPDIR="$work/cut-tmp" doc_run --json "$work/cut.json" >/dev/null 2>&1 & cut=$!
until [[ -n $(find "$work/cut-tmp" -mindepth 2 -name lines) ]] || ! kill -0 "$cut" 2>/dev/null; do sleep 0.01; done
kill -KILL "$(keeper)"; wait "$cut" 2>/dev/null
for _ in {1..300}; do [[ -z $(find "$work/cut-tmp" -mindepth 1) ]] && break; sleep 0.1; done
check "#1158 review 3: with the keeper killed, the checks write the report and remove the folder" \
  "$(jq -r '"\(.cut) \(.checks | length > 20)"' "$work/cut.json") $(find "$work/cut-tmp" -mindepth 1 | wc -l)" "null true 0"
rm -f -- "$work/cut.json"
doc_prefs; rm -f -- "$work/hung"
TMPDIR="$work/cut-tmp" FLEET_CURL_WAIT_S=60 FLEET_CURL="$work/bin/curl-hangs" doc_run --json "$work/cut.json" >/dev/null 2>&1 & cut=$!
for _ in {1..300}; do [[ -s $work/hung ]] && break; sleep 0.1; done
cut_keeper=$(keeper) cut_checks=$(pgrep -P "$(keeper)" -x bash)
kill -KILL "$cut_keeper"; wait "$cut" 2>/dev/null; [[ -z $cut_checks ]] || pkill -TERM -s "$cut_checks"
for _ in {1..50}; do [[ -z $(find "$work/cut-tmp" -mindepth 1) ]] && break; sleep 0.1; done
check "#1158 review 4: checks that systemd ends right after a killed keeper remove the folder too" \
  "$([[ -n $cut_checks ]] && echo ran) $(find "$work/cut-tmp" -mindepth 1 | wc -l)" "ran 0"
rm -f -- "$work/hung" "$work/cut.json"
printf '#!/usr/bin/env bash\n[[ $* != *schedule.py* ]] || { echo $$ >%q; exec sleep 60; }\nexec %q "$@"\n' "$work/reads" "$(command -v python3)" >"$work/bin/python3"
chmod +x "$work/bin/python3"
TMPDIR="$work/cut-tmp" PATH="$work/bin:$PATH" doc_run --json "$work/cut.json" >"$work/cut.txt" 2>/dev/null & cut=$!
for _ in {1..300}; do [[ -s $work/reads ]] && break; sleep 0.1; done
stop_it; wait "$cut"; cut_rc=$?; rm -f -- "$work/bin/python3"
cut_fails=$(sed -n 's/^FAIL \([^:]*\):.*/\1/p' "$work/cut.txt")
check "#1158 review 5: stopped inside a read with its own IFS, a run still reports every failure it printed" \
  "$cut_rc $([[ -n $cut_fails ]] && echo some) $(jq -r '.checks[] | select(.status == "FAIL") | .check' "$work/cut.json")" "143 some $cut_fails"
# Without a terminal bash ignores -m.
# shellcheck disable=SC2016 # the wrapper expands it
printf '%s\n' '#!/bin/bash' 'exec script -qec "bash -m ${*@Q}" /dev/null </dev/null' >"$work/tty-bash"; chmod +x "$work/tty-bash"
rm -f -- "$work/cut.json"
check "#1158 review 3: a shell with job control has a whole report too" \
  "$(DOC_BASH="$work/tty-bash" doc_run --json "$work/cut.json" >/dev/null 2>&1; jq -r '"\(.cut) \(.checks | length > 20)"' "$work/cut.json")" "null true"
# Wherever the signal lands, the report is whole.
got=""
for at in 0 0.05 0.2 0.5 0.8 1.1 1.5; do
  rm -f -- "$work/cut.json"
  TMPDIR="$work/cut-tmp" FLEET_CURL_WAIT_S=60 FLEET_CURL="$work/bin/curl-hangs" doc_run --json "$work/cut.json" >/dev/null 2>&1 & cut=$!
  until [[ -n $(find "$work/cut-tmp" -mindepth 1 -print -quit) ]] || ! kill -0 "$cut" 2>/dev/null; do sleep 0.01; done
  sleep "$at"; stop_it; wait "$cut"
  got+="$? $(jq -r '[.cut, (.observed_at | . == floor), .checks[-1].check] | map(tostring) | join(" ")' "$work/cut.json") $(find "$work/cut-tmp" -mindepth 1 | wc -l)|"
done
check "#1158 review 1: stopped at any time, a run leaves a whole report and nothing else" "$got" "$(for _ in 1 2 3 4 5 6 7; do printf '143 true true doctor 0|'; done)"
rm -f -- "$KLEPSYDRA_DIR/prefs.json"
# A quit on an earlier day names the date; checked on its own so the
# same-day case below can accept either form when -20 min crosses midnight.
quit_line '-2 days'
check "a quit on an earlier day names its date and time" "$(DOC_SERVE=$serve_on doctor | grep -c '^warn phone wall: klepsydra is not running: it was quit at [A-Z][a-z][a-z] [0-9]\{1,\}, [0-9]\{1,\}:[0-9][0-9] [AP]M')" "1"
quit_line now
check "a quit earlier today names only its time" "$(DOC_SERVE=$serve_on doctor | grep -c '^warn phone wall: klepsydra is not running: it was quit at [0-9]\{1,\}:[0-9][0-9] [AP]M')" "1"
quit_line '-20 min'
quit_out=$(DOC_SERVE=$serve_on doctor)
check "a quit app turns both phone lines into warnings" "$(phone_lines <<<"$quit_out")" "warn phone wall|warn phone wall over Tailscale"
check "the warning names the quit time" "$(grep -cE '^warn phone wall: klepsydra is not running: it was quit at ([A-Z][a-z]{2} [0-9]+, )?[0-9]+:[0-9]{2} [AP]M' <<<"$quit_out")" "1"
printf '{"ts":"%s","level":"INFO","target":"klepsydra::phone","message":"phone: wall serving on 127.0.0.1:8318"}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" >>"$KLEPSYDRA_DIR/logs/klepsydra.log"
check "#441 review: a quit line while klepsydra.exe still runs fails" "$(DOC_APP_RUNS=1 DOC_SERVE=$serve_on doctor | phone_lines)" "FAIL phone wall|FAIL phone wall over Tailscale"
check "#441 review: no tasklist to ask fails" "$(FLEET_TASKLIST="$work/bin/no-such-tasklist" DOC_SERVE=$serve_on doctor | phone_lines)" "FAIL phone wall|FAIL phone wall over Tailscale"
check "an app that started again after its quit and is down fails as before" "$(DOC_SERVE=$serve_on doctor | phone_lines)" "FAIL phone wall|FAIL phone wall over Tailscale"
rm -rf -- "$KLEPSYDRA_DIR/logs"
# Each is off as the wall reads it (serde's as_bool: only the boolean true is on).
for pw in '{"phone_wall": false}' '{"phone_wall": "true"}' '{"phone_wall": 1}' '{"phone_wall": "yes"}' '{}' none; do
  check "#328: prefs.json $pw (the wall's own reading: off): ok, and neither phone line is tried" \
    "$(DOC_PREFS=$pw doctor | phone_lines)" "ok   phone wall"
done
# A file that is not one JSON object is off for the wall too, but says so.
for pw in '{phone' '{"phone_wall": true} garbage' '{"phone_wall": true}{}' '[true]' 'null'; do
  check "#328 review 1: prefs.json $pw does not read: a warning, and neither phone line is tried" \
    "$(DOC_PREFS=$pw doctor | phone_lines)" "warn phone wall"
done
check "#484: a prefs.json that does not read warns that settings are not kept" \
  "$(DOC_PREFS='{"theme":' doctor | grep -c '^warn prefs: prefs.json does not read as one JSON object: theme, density')" "1"
check "#484: a prefs.json that reads gives no prefs line" "$(DOC_PREFS='{"theme":"kourai"}' doctor | grep -c '^[a-zA-Z]* *prefs:')" "0"
check "#484: no prefs.json at all gives no prefs line (the app's defaults)" "$(DOC_PREFS=none doctor | grep -c '^[a-zA-Z]* *prefs:')" "0"
check "#384: a prefs.json opening with a UTF-8 BOM reads, as in the app" \
  "$(DOC_PREFS=$'\xef\xbb\xbf{"theme":"kourai"}' doctor | grep -c '^warn prefs:')" "0"
mkdir -p "$work/sunits"
printf '[Service]\nEnvironment="PATH=/usr/bin:/bin"\n' >"$work/sunits/fleet-a.service"
check "#1021: services whose PATH holds nothing of one session are ok, counted" \
  "$(DOC_UNITS="$work/sunits" doctor | grep 'service paths')" "ok   service paths: 1 services on the newest Node, with no folder of one session"
printf '[Service]\nEnvironment="PATH=%s/.claude/rm-guard/x:/usr/bin"\n' "$HOME" >"$work/sunits/fleet-b.service"
check "#1021: one with a session's folder warns, named" "$(DOC_UNITS="$work/sunits" doctor | grep 'service paths')" \
  "warn service paths: an older Node, or folders of one session, in the PATH of: fleet-b (fleet install writes it again)"
printf '[Service]\nEnvironment="PATH=%s/.claude/plugins/cache/techne/keryx/0.13.0/bin:/usr/bin"\n' "$HOME" >"$work/sunits/fleet-b.service"
check "#1021 review 2: and so does one with a plugin's folder" "$(DOC_UNITS="$work/sunits" doctor | grep -c '^warn service paths: .*: fleet-b ')" "1"
check "#1021: no installed service gives no line" "$(grep -c 'service paths' <<<"$out")" "0"
rm -rf -- "${work:?}/sunits"
check "#289: with no fleet scope there is no task caps line" "$(grep -c 'task caps' <<<"$out")" "0"
printf 'fleet-a-1.scope 7000 8745\nfleet-b-2.scope 100 8745\nnot-fleet.scope 9 10\n' >"$work/scopes"
check "#289: a scope past 80% of its task cap warns, naming it" "$(DOC_SCOPES="$work/scopes" doctor | grep 'task caps')" \
  "warn task caps: past 80% of the cap: fleet-a-1 7000/8745 (its next forks fail at the cap)"
printf 'fleet-a-1.scope 6900 8745\nfleet-b-2.scope 100 8745\nfleet-c-3.scope 50 infinity\n' >"$work/scopes"
check "#289: under the line: ok, the fullest named, and a scope from before the cap listed" "$(DOC_SCOPES="$work/scopes" doctor | grep 'task caps')" \
  "ok   task caps: fullest scope: fleet-a-1 6900/8745; no task cap: fleet-c-3"
check "#471: a kernel that kills an agent beside a dying job warns, and one that does not gives no line" \
  "$(FLEET_KERNEL=7.0.0-1024-azure doctor | grep '^[a-zA-Z]* *kernel:' | cut -d';' -f1) | $(FLEET_KERNEL=6.18.58.1-microsoft-standard-WSL2 doctor | grep -c '^[a-zA-Z]* *kernel:')" \
  "warn kernel: 7.0.0-1024-azure can kill an agent right after a command of its own that filled the fleet's memory | 0"
check "#353: slices with no cap fail, both named" "$(grep 'memory cap' <<<"$out")" \
  "FAIL memory cap: no MemoryMax on fleet.slice fleet-workers.slice (fleet install writes it)"
printf 'fleet.slice 8820621312\nfleet-workers.slice 7970226176\n' >"$work/slices"
printf 'fleet-a-1.scope 6900 8745\nfleet-b-2.scope 100 8745 fleet-workers.slice\n' >"$work/scopes"
check "#353: both capped, every scope in its slice: ok, with the sizes" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "ok   memory cap: fleet.slice 8412 MiB, fleet-workers.slice 7601 MiB"
printf 'fleet-a-1.scope 6900 8745 app.slice\nfleet-b-2.scope 100 8745\nfleet-c-3.scope 1 8745 fleet.slice\n' >"$work/scopes"
check "#353: a scope started before the slices, or a worker's beside the workers' cap, fails, named" \
  "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "FAIL memory cap: outside their slice: fleet-a-1 in app.slice, fleet-c-3 in fleet.slice"
printf 'fleet-a-1.scope 6900 8745 gone\nfleet-b-2.scope 100 8745\n' >"$work/scopes"
check "#353: a scope that ended between the listing and the read is not called astray" \
  "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "ok   memory cap: fleet.slice 8412 MiB, fleet-workers.slice 7601 MiB"
# The orchestrator's claude (pid 4242 in the section's /proc) in its scope.
printf '0::/user.slice/user-1.slice/user@1.service/fleet.slice/fleet-heph-9.scope\n' >"$work/dproc/4242/cgroup"
printf 'fleet-heph-9.scope 10 8745 fleet.slice\nfleet-b-2.scope 100 8745\n' >"$work/scopes"
check "#353: the orchestrator's scope belongs in the fleet's slice" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep -c '^ok   memory cap')" "1"
# The heavy pool's slots as each side counts them (#1013): the orchestrator's scope at 5,120 MiB.
dcg=/user.slice/user-1.slice/user@1.service/fleet.slice
mkdir -p "$work/dcg$dcg/fleet-heph-9.scope" "$work/dcg$dcg/fleet-workers.slice"
echo $((5120 * 1048576)) >"$work/dcg$dcg/fleet-heph-9.scope/memory.max"
printf 'MemTotal: 16777216 kB\nMemAvailable: 12582912 kB\n' >"$work/dmi"
pool_slots() { # WORKERS_MIB: doctor's heavy slots line at that workers' cap
  echo $(($1 * 1048576)) >"$work/dcg$dcg/fleet-workers.slice/memory.max"
  DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" FLEET_CGROUP_ROOT="$work/dcg" FLEET_HEAVY_MEMINFO="$work/dmi" FLEET_HEAVY_CPUS=8 doctor | grep 'heavy slots'
}
check "#1013: a worker counting fewer slots than the orchestrator warns, naming both" "$(pool_slots 3900 | cut -d: -f1-2)" \
  "warn heavy slots: a worker counts 1 (3900 MiB cap), the orchestrator 2 (5120 MiB cap)"
check "#1013: the same count from different caps says nothing" "$(pool_slots 4070)" ""
printf 'fleet-heph-9.scope 10 8745 fleet-workers.slice\n' >"$work/scopes"
check "#353: and fails in the workers'" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "FAIL memory cap: outside their slice: fleet-heph-9 in fleet-workers.slice"
# The orchestrator's peaks (#353, #1223): one line a day, "DAYS_AGO MIB", against the 811 MiB the workers' cap leaves him.
ago() { date -d "$(date +%F) 12:00 $1 days ago" "+${2:-%F}"; }
ahead() { date -d "$(date +%F) 12:00 $1 days" +%m-%d; }
mem_days() { local d m; for m; do d=${m%:*}; printf '%s %s\n' "$(ago "$d")" "${m#*:}"; done >"$FLEET_STATE/orchestrator.mem"; DOC_SLICES="$work/slices" doctor | grep 'memory cap'; }
peak_line="passed the 811 MiB fleet-workers.slice leaves him; nothing to do unless it comes back, and it stops counting on"
check "#1223: one peak past the room is no warning: its day, and the day it stops counting" "$(mem_days 3:900 0:700)" \
  "ok   memory cap: fleet.slice 8412 MiB, fleet-workers.slice 7601 MiB; the orchestrator's peak, 900 MiB on $(ago 3 %m-%d), $peak_line $(ahead 4)"
check "#1223: nor is today's, the first" "$(mem_days 0:900 | cut -d: -f1)" "ok   memory cap"
check "#1223: nor two days past it that are over (12-23 and 12-26, seen on 12-29)" "$(mem_days 6:830 3:900 0:700 | cut -d: -f1)" "ok   memory cap"
check "#1223: one that comes back warns, with its days and what a resize costs the workers" "$(mem_days 4:900 0:1500)" \
  "warn memory cap: the orchestrator passed the 811 MiB fleet-workers.slice leaves him on 2 days, the last $(ago 0 %m-%d): peak 1500 MiB on $(ago 0 %m-%d), which counts until $(ahead 7). fleet install gives him that room and takes it from the workers: 7601 to 6912 MiB, 9% less"
check "#1223: yesterday's counts as back" "$(mem_days 4:900 1:1500 0:700 | cut -d: -f1)" "warn memory cap"
check "#1223: the day before does not" "$(mem_days 4:900 2:1500 0:700 | cut -d: -f1)" "ok   memory cap"
check "#1223: a day at the room is not past it" "$(mem_days 1:811 0:900 | cut -d: -f1)" "ok   memory cap"
rm -f "$FLEET_STATE/orchestrator.mem" "$work/dproc/4242/cgroup"
# With no pid on record (a restart), the orchestrator's scope is the one named for it.
printf 'fleet-heph-9.scope 10 8745 fleet.slice\nfleet-b-2.scope 100 8745\n' >"$work/scopes"
check "#353 review: no orchestrator pid: its named scope in the fleet's slice is ok" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep -c '^ok   memory cap')" "1"
printf 'fleet-heph-9.scope 10 8745 fleet-workers.slice\n' >"$work/scopes"
check "#353 review: and in the workers' it fails" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "FAIL memory cap: outside their slice: fleet-heph-9 in fleet-workers.slice"
printf 'fleet.slice 8820621312\nfleet-workers.slice 7970226176 user.slice\n' >"$work/slices2"
check "#353 review: a workers' slice outside the fleet's fails (its workers escape the total)" "$(DOC_SLICES="$work/slices2" doctor | grep 'memory cap')" \
  "FAIL memory cap: fleet-workers.slice sits in user.slice, not fleet.slice (fleet install writes both)"
printf 'fleet.slice 7970226176\nfleet-workers.slice 7970226176\n' >"$work/slices2"
check "#353 review: a workers' cap not below the fleet's fails (the orchestrator has no room)" "$(DOC_SLICES="$work/slices2" doctor | grep 'memory cap')" \
  "FAIL memory cap: fleet-workers.slice's 7601 MiB is not below fleet.slice's 7601 MiB (fleet install writes both)"
printf 'fleet.slice 0\nfleet-workers.slice 1048575\n' >"$work/slices2"
check "#353 review: a cap of 0, or under 1 MiB, reads as none" "$(DOC_SLICES="$work/slices2" doctor | grep 'memory cap')" \
  "FAIL memory cap: no MemoryMax on fleet.slice fleet-workers.slice (fleet install writes it)"
# A move: the new orchestrator's scope starts before orchestrator.pane names its pane.
printf '0::/user.slice/user-1.slice/user@1.service/fleet.slice/fleet-heph-9.scope\n' >"$work/dproc/4242/cgroup"
printf 'fleet-heph-9.scope 10 8745 fleet.slice\nfleet-heph-12.scope 10 8745 fleet.slice\n' >"$work/scopes"
check "#353 review 2: during a move both orchestrator scopes belong in the fleet's slice" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep -c '^ok   memory cap')" "1"
# A stale orchestrator.pane naming a worker's pane: its scope stays a worker's.
printf '0::/user.slice/user-1.slice/user@1.service/fleet.slice/fleet-workers.slice/fleet-w-5.scope\n' >"$work/dproc/4242/cgroup"
printf 'fleet-w-5.scope 10 8745\nfleet-heph-12.scope 10 8745 fleet.slice\n' >"$work/scopes"
check "#353 review 3: a worker's scope that a stale orchestrator.pane names is still a worker's" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep -c '^ok   memory cap')" "1"
rm -f "$work/dproc/4242/cgroup"
# Scopes whose names date them before the slices' units were first written warn; one since fails.
mkdir -p "$work/dunits"; printf 'old\n' >"$work/dunits/fleet.slice"
born=$(stat -c %W "$work/dunits/fleet.slice"); [[ $born =~ ^[1-9][0-9]*$ ]] || born=$(stat -c %Y "$work/dunits/fleet.slice")
printf 'fleet-a-%s.scope 1 8745 app.slice\nfleet-b-%s.scope 1 8745\n' "$((born - 1))" "$((born + 1))" >"$work/scopes"
check "#353 review 2: a scope started before the slices, outside them, warns (it moves at its next fresh start)" \
  "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "warn memory cap: started before the slices, outside them: fleet-a-$((born - 1)) in app.slice (each moves at its next fresh start)"
printf 'fleet-a-%s.scope 1 8745 app.slice\n' "$((born + 1))" >"$work/scopes"
check "#353 review 2: one started since fails" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
  "FAIL memory cap: outside their slice: fleet-a-$((born + 1)) in app.slice"
# A resize rewrites the unit in place (install's unit()): the slices keep their first date.
if [[ $(stat -c %W "$work/dunits/fleet.slice") =~ ^[1-9][0-9]*$ ]]; then
  printf 'resized\n' >"$work/dunits/fleet.slice"; touch -d "@$((born + 100))" "$work/dunits/fleet.slice"
  check "#353 review 5: after a resize, a scope astray since the first install still fails" "$(DOC_SLICES="$work/slices" DOC_SCOPES="$work/scopes" doctor | grep 'memory cap')" \
    "FAIL memory cap: outside their slice: fleet-a-$((born + 1)) in app.slice"
else
  echo "  skip #353 review 5: this filesystem keeps no birth times"
fi
rm -rf -- "${work:?}/dunits"
# A MemTotal fixture as a file: doctor reads MemTotal more than once.
memfile() { printf 'MemTotal: %s kB\n' "$1" >"$work/meminfo-$1"; printf '%s' "$work/meminfo-$1"; }
check "#353 review 2: caps sized for another machine warn (the fixture's 9948 MiB gives 8412)" \
  "$(FLEET_MEMINFO=$(memfile 8388608) DOC_SLICES="$work/slices" doctor | grep 'memory cap')" \
  "warn memory cap: fleet.slice's 8412 MiB was sized for another MemTotal or earlyoom line; this machine's is 6656 MiB: fleet install resizes the slices"
check "#353 review 4: a memory= 300 MiB smaller warns (its old cap would let earlyoom act first)" \
  "$(FLEET_MEMINFO=$(memfile 9879552) DOC_SLICES="$work/slices" doctor | grep -c '^warn memory cap: fleet.slice.s 8412 MiB was sized')" "1"
check "#353 review 3: a kernel update's few MiB pass" \
  "$(FLEET_MEMINFO=$(memfile 10180000) DOC_SLICES="$work/slices" doctor | grep -c '^ok   memory cap')" "1"
check "#353 review 2: a systemctl that does not answer is said so, not called a missing cap" \
  "$(DOC_SLICES="$work/slices" DOC_SHOW_FAILS=1 doctor | grep 'memory cap')" \
  "warn memory cap: could not read the slices: systemctl --user did not answer"
check "no Tailscale Serve fails" "$(grep -c '^FAIL phone wall over Tailscale: Tailscale Serve is not set up' <<<"$out")" "1"
check "and the exit is non-zero" "$code" "1"
check "#244: hooks and cast never installed fail, named" "$(grep '^FAIL installed copies' <<<"$out" | grep -c 'make install-fleet: differ from .*: klepsydra-fleet.sh .*klepsydra-cast.json$')" "1"
root=${here%/fleet}
for c in "${HOOK_COPIES[@]}"; do mkdir -p "$(dirname "$FLEET_HOOK_DIR/${c#* }")"; cp "$root/${c%% *}" "$FLEET_HOOK_DIR/${c#* }"; done
touch "$work/active" "$FLEET_STATE/resume.beat"
session_file o1 "$o" https://claude.ai/code/session_01O
# The fleet's server carries the pane-died and pane-opened hooks, as install sets them.
t set-hook -g pane-died "run-shell ': klepsydra-pane-died.sh'"
for h in new-session new-window split-window; do t set-hook -g "after-${h}[1264]" "run-shell ': klepsydra-pane-opened.sh'"; done
# Readings 30 s old as of this run, however long the cases above took.
jq -n --argjson at "$(( $(date +%s) - 30 ))" '{usage: [{observed_at: $at}]}' >"$work/fleet.json"
# Both memory slices capped, as fleet install leaves them.
export DOC_SLICES="$work/slices"
# The fleet guard installed as AJ's root install leaves it, owned here by this user.
me=$(id -u)
export FLEET_GUARD_MANAGED="$work/guard-m" FLEET_GUARD_LIB="$work/guard-l" FLEET_GUARD_OWNER="$me" FLEET_GUARD_ABOVE_OWNER="$me"
mkdir -p "$FLEET_GUARD_MANAGED" "$FLEET_GUARD_LIB"; chmod 755 "$FLEET_GUARD_MANAGED" "$FLEET_GUARD_LIB"
install -m 644 "$root/fleet/guard/50-fleet-guard.json" "$FLEET_GUARD_MANAGED/"
install -m 755 "$root/fleet/guard/fleet-guard.sh" "$root/fleet/guard/fleet_guard.py" "$root/fleet/guard/shellpath.py" "$FLEET_GUARD_LIB/"
# The root helpers beside it (#830), and the two ways doctor names to fix either.
export FLEET_ROOT_PREFIX="$work/rootfs"; rsbin=$FLEET_ROOT_PREFIX/usr/local/sbin runits=$FLEET_ROOT_PREFIX/etc/systemd/system
mkdir -p "$rsbin" "$runits"
install -m 755 "$root/fleet/root/fleet-guard-update" "$root/fleet/root/wsl-defrag" "$rsbin/"
install -m 644 "$root/fleet/root/wsl-defrag.service" "$root/fleet/root/wsl-defrag.timer" "$runits/"
short="AJ runs, in PowerShell: $(<"$root/fleet/root/update-line.txt")" paste="it needs AJ's root paste, printed by: bash fleet/root/paste.sh"
next="$short : it prints the root paste to run next"
out=$(DOC_UP=http DOC_SERVE="https://desk.tail1.ts.net (tailnet only)" doctor); code=$?
# Which rows are not ok, not how many are: a new check that passes here breaks no case.
notok() { grep -v '^ok ' | cut -d: -f1 | paste -sd'|'; }
check "all well but the watcher: a shell that names the script is not one" "$(notok <<<"$out")" "warn account $work/cfg-b|FAIL pane watcher|warn voices"
check "the default account is logged in; the second, not yet, is a warning" \
  "$(grep '^ok   account' <<<"$out" | cut -d: -f1) | $(grep '^warn account' <<<"$out" | cut -d: -f1)" "ok   account $work/cfg-a | warn account $work/cfg-b"
check "with a watcher running, nothing fails and the exit is 0 (the second account and voices warn here)" \
  "$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor | notok; echo "rc=${PIPESTATUS[0]}")" "warn account $work/cfg-b|warn voices"$'\nrc=0'
printf 'since=%s\ncount=2\nalerted=0\nreason=gitleaks: r in queue.md\nend=1\n' "$(( $(date +%s) - 300 ))" >"$FLEET_STATE/sync-briefing.state"
d932_out=$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor); d932_rc=$?
check "#932: doctor warns on 2 briefing sync failures and exits 0" \
  "$(grep -c '^warn briefing sync:' <<<"$d932_out");rc=$d932_rc" "1;rc=0"
printf 'since=%s\ncount=3\nalerted=1\nreason=gitleaks: r in queue.md\nend=1\n' "$(( $(date +%s) - 900 ))" >"$FLEET_STATE/sync-briefing.state"
d932_out=$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor); d932_rc=$?
check "#932: doctor FAILS on 3 briefing sync failures and exits 1" \
  "$(grep -c '^FAIL briefing sync:' <<<"$d932_out");rc=$d932_rc" "1;rc=1"
rm -f -- "$FLEET_STATE/sync-briefing.state"
check "#621: a machine with no cleanup timer and no saved report gets no line on it" "$(grep -c 'cleanup report' <<<"$d932_out")" "0"
mkdir -p "$FLEET_STATE/tidy"
check "#621: with neither yet saved, the doctor says how to save one" \
  "$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor | grep -c '^warn cleanup report: no report yet; .fleet tidy report --save. writes one')" "1"
printf '{"v": 1, "at": %s, "work": {"finished": [], "kept": [], "rest": [], "unread": [], "repos": []}, "stages": [{"name": "b", "why": "w", "stays": true, "source": 1000000, "target": 2000000000, "judged": true}]}\n' "$(date +%s)" >"$FLEET_STATE/tidy/2026-01-01-000000.json"
check "#621: the last one's room on C: is in the doctor's line" \
  "$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor | grep -c '^ok   cleanup report: .*1 Windows build folders with 2.0 GB, 0 can go')" "1"
rm -rf -- "${FLEET_STATE:?}/tidy"
ny_line() { # its needs-you line, in a run where nothing else fails, and the exit
  local o rc; o=$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor); rc=$?; grep -E '^(ok|warn|FAIL) +needs-you list:' <<<"$o"; echo "rc=$rc"; }
mkdir -p -- "$FLEET_BRIEFING"; [[ ! -e $FLEET_NEEDS_YOU ]] || mv -- "$FLEET_NEEDS_YOU" "$work/ny.saved"
check "a machine with no needs-you list gives no line" "$(ny_line)" "rc=0"
printf '# Needs you\n\n- Sign in to the course site.\n' >"$FLEET_NEEDS_YOU"
check "a needs-you list of AJ's own steps is ok" "$(ny_line)" $'ok   needs-you list: no line reads as a choice the fleet can settle\nrc=0'
printf -- '- **Old labels**: keep or delete them?\n' >>"$FLEET_NEEDS_YOU"
check "a choice in the needs-you list warns with its line number, and fails nothing" "$(ny_line)" \
  "warn needs-you list: a choice the fleet can settle: line 4 (\"keep or delete\"): settle it, or word it as the step only AJ can take ($FLEET_NEEDS_YOU)"$'\nrc=0'
printf '\xff\n' >"$FLEET_NEEDS_YOU"
check "a needs-you list that does not read says so" "$(ny_line)" "warn needs-you list: $FLEET_NEEDS_YOU could not be checked"$'\nrc=0'
printf -- '- 🔴 **It is down**: keep or delete them? <!-- %s -->\n' ci:me/x:1 keepalive keepalive:agy login-expired:.claude-x orchestrator-rotation >"$FLEET_NEEDS_YOU"
check "the lines the fleet's own alerts write are no choices" "$(ny_line)" $'ok   needs-you list: no line reads as a choice the fleet can settle\nrc=0'
printf -- '- **Labels**: close the ticket after the club replies to the letter it got in the spring, OK?\n' >"$FLEET_NEEDS_YOU"
check "a long choice is cut in the warning" "$(ny_line | grep -c 'spring')" "0"
check "a long choice still warns" "$(ny_line | grep -c '^warn needs-you list: .*line 1 (.*…")')" "1"
rm -f -- "$FLEET_NEEDS_YOU"; [[ ! -e $work/ny.saved ]] || mv -- "$work/ny.saved" "$FLEET_NEEDS_YOU"
check "the watcher's panes are named" "$(DOC_WATCH='%2 %5' doctor | grep '^ok   pane watcher')" "ok   pane watcher: watching %2 %5"
# #846: a real process naming the watcher script or holding the lock must not affect either case.
cat >"$work/watch-panes.sh" <<'EOF'
#!/usr/bin/env bash
sleep 60 & c=$!; trap 'kill "$c" 2>/dev/null; exit 0' TERM; wait
EOF
cat >"$work/hold-lock.sh" <<'EOF'
#!/usr/bin/env bash
exec 9>"$1"; flock 9; exec sleep 60
EOF
bash "$work/watch-panes.sh" %9 & pw_pid=$!
bash "$work/hold-lock.sh" "$work/heavy.lock" & pl_pid=$!
for _ in $(seq 100); do flock -n "$work/heavy.lock" true 2>/dev/null || break; sleep 0.1; done
check "#846: the stray lock holder holds the lock while doctor runs" "$(flock -n "$work/heavy.lock" true 2>/dev/null && echo free || echo held)" "held"
stray_out=$(DOC_UP=http DOC_SERVE="https://desk.tail1.ts.net (tailnet only)" doctor)
check "#846: stray watcher and lock holder leave the no-watcher case unchanged" "$(notok <<<"$stray_out")" "warn account $work/cfg-b|FAIL pane watcher|warn voices"
check "#846: stray watcher and lock holder leave the watcher-running case unchanged" \
  "$(DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on doctor | notok; echo "rc=${PIPESTATUS[0]}")" "warn account $work/cfg-b|warn voices"$'\nrc=0'
kill "$pw_pid" "$pl_pid" 2>/dev/null || true; wait "$pw_pid" "$pl_pid" 2>/dev/null || true
rm -f -- "$work/watch-panes.sh" "$work/hold-lock.sh" "$work/heavy.lock"
t set-hook -gu pane-died
state wpane '{"above":["  ⎿  You'"'"'ve hit your 5-hour limit · resets 11:30am (America/New_York)","",""]}'
check "#263: a pane still at its limit well past the reset fails, named with its reset" \
  "$(FLEET_NOW=$noon doctor | grep '^FAIL limits')" "FAIL limits: still at a limit past its reset: $w (the resume service missed it)"
check "#263: one whose reset is near is not" "$(FLEET_NOW=$((noon - 2400)) doctor | grep -c '^ok   limits')" "1"
check "#265 review: still failing 7 h past the reset (time-only resets once rolled to tomorrow at 6 h)" \
  "$(FLEET_NOW=$((noon + 25200)) doctor | grep -c '^FAIL limits')" "1"
state wpane '{"above":["  ⎿  You'"'"'ve hit your 5-hour limit · resets 11:30am (America/New_York)","❯ The usage limit has reset. Please continue.","● Queue is empty"]}'
check "#265 review: a limit the resume service answered is not missed" "$(FLEET_NOW=$noon doctor | grep -c '^ok   limits')" "1"
state wpane '{"above":["  ⎿  You'"'"'ve hit your weekly limit · resets 8pm (America/New_York)","",""]}'
check "#265 review 2: a time-only weekly reset 10 h ahead is not read as yesterday's, so no false FAIL" "$(FLEET_NOW=$((noon - 7200)) doctor | grep -c '^ok   limits')" "1"
state wpane '{"above":["  ⎿  You'"'"'ve hit your 5-hour limit · resets 11pm (America/New_York)","",""]}'
check "#265 review 2: a 5-hour reset just before midnight, still shown after it, fails" "$(FLEET_NOW=$((noon + 46800)) doctor | grep -c '^FAIL limits')" "1"
state wpane '{"above":["  ⎿  Limit hit for this window · resets 11:30am","",""]}'
check "#263: a reset beside a limit wording the fleet does not know is a warning" \
  "$(doctor | grep '^warn limits')" "warn limits: a reset time shows beside a limit message the fleet does not recognise: $w (LIMIT_RE in fleet/lib.sh)"
for notice in "You've used 90% of your 5-hour limit · resets 3pm" "Approaching weekly limit · resets Nov 9, 1pm" \
  "Now using usage credits for Opus · Your Opus limit resets 3pm" "You've hit your fast limit · resets in 3m"; do
  state wpane "{\"above\":[\"  ⎿  $notice\",\"\",\"\"]}"
  check "#265 review 3: not a stop, so no unknown-wording warning: $notice" "$(doctor | grep -c '^ok   limits')" "1"
done
state wpane '{"above":["idle"]}'
# Recorded on the account the pane's folder holds (a): a stop on another one is
# dated by its own text (the /login case above).
# In the pane's own session file: a second live file naming the pane is no answer.
stop_file "$(sid_of w1)" "$w" "$noon" a "$L5"; win a 100 $((noon + 600))
check "#311: a pane the hook recorded at a limit, past its resets_at, fails though its screen shows none" \
  "$(FLEET_NOW=$((noon + 1300)) doctor | grep '^FAIL limits')" "FAIL limits: still at a limit past its reset: $w (the resume service missed it)"
check "#311: before then it is ok" "$(FLEET_NOW=$((noon + 900)) doctor | grep -c '^ok   limits')" "1"
check "#313 review 2: and with no watcher, the watcher check holds it limited too: a warning, no FAIL" \
  "$(FLEET_NOW=$((noon + 900)) doctor | grep -c '^warn pane watcher: none running while every agent waits out a usage limit')" "1"
check "#313 review 3: the warning gives the account's reset (12:10pm), not the stop's text (1:10pm)" \
  "$(FLEET_NOW=$((noon + 900)) doctor | grep -c '^warn pane watcher: none running while every agent waits out a usage limit (resets 12:10pm)')" "1"
stop_file "$(sid_of w1)" "$w" "$noon" a "API Error: Rate limit reached"; win a 30 $((noon + 600)) 100 $((noon + 3 * 86400))
check "#313 review 4: a reset days away names its day" \
  "$(FLEET_NOW=$((noon + 900)) doctor | grep -c '^warn pane watcher: none running while every agent waits out a usage limit (resets Sat 12:00pm)')" "1"
session_file w1 "$w" https://claude.ai/code/session_01W
rm -f -- "${KLEPSYDRA_DIR:?}/accounts/a/ev.json"
state wpane '{"above":["idle"]}'
printf 'panes=3 limited=1 limited_panes=%%9 at=5\n' >"$FLEET_STATE/resume.beat"
check "#263: the resume loop line says what its last pass saw" "$(doctor | grep '^ok   resume loop' | sed 's/.*: //')" "panes=3 limited=1 limited_panes=%9"
printf '# 10-29 copy\n' >>"$FLEET_HOOK_DIR/klepsydra-fleet.sh"
check "#244: a hook copy older than the checkout fails, and only it is named" \
  "$(doctor | grep '^FAIL installed copies')" "FAIL installed copies: make install-fleet: differ from $(tilde "$root"): klepsydra-fleet.sh"
cp "$root/hooks/klepsydra-fleet.sh" "$FLEET_HOOK_DIR/klepsydra-fleet.sh"
check "#709: the fleet guard installed, owned and current is ok" "$(doctor | grep -c '^ok   fleet guard: installed, root-owned')" "1"
mv "$FLEET_GUARD_LIB/shellpath.py" "$work/shellpath.away"
check "#776: a guard that imports shellpath.py, installed without it, fails: the hook cannot start" "$(doctor | grep -c "^FAIL fleet guard: the managed settings entry is installed but .*shellpath.py is missing: the hook cannot start")" "1"
cp "$FLEET_GUARD_LIB/fleet_guard.py" "$work/guard-new.py"; printf 'x = 1\n' >"$FLEET_GUARD_LIB/fleet_guard.py"
check "#776: an install from before the module (its guard imports none) is stale, not broken" "$(doctor | grep '^warn fleet guard')" \
  "warn fleet guard: the installed copy differs from $(tilde "$root"): fleet_guard.py shellpath.py: $short"
mv "$work/guard-new.py" "$FLEET_GUARD_LIB/fleet_guard.py"; mv "$work/shellpath.away" "$FLEET_GUARD_LIB/shellpath.py"
# The bytecode cache the root install writes: the hook loads it.
gpyc="$FLEET_GUARD_LIB/__pycache__/fleet_guard.$(/usr/bin/python3 -I -S -c 'import sys; print(sys.implementation.cache_tag)').pyc"
gcache() { rm -rf -- "${FLEET_GUARD_LIB:?}/__pycache__"; (umask 022; /usr/bin/python3 -I -m compileall -f -q --invalidation-mode "$1" "$FLEET_GUARD_LIB"); }
gcache checked-hash
check "#726 review 21: an owned checked-hash bytecode cache is ok" "$(doctor | grep -c '^ok   fleet guard: installed, root-owned')" "1"
chmod 666 "$gpyc"
check "#726 review 21: a cache others can write fails" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*fleet_guard\..*\.pyc")" "1"
chmod 644 "$gpyc"; chmod 777 "$FLEET_GUARD_LIB/__pycache__"
check "#726 review 21: so does the cache's folder" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*__pycache__[ :]")" "1"
rm -- "$gpyc"
check "#726 review 22: so does an empty cache folder others can write" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*__pycache__")" "1"
rm -r -- "${FLEET_GUARD_LIB:?}/__pycache__"; mkdir -m 755 "$work/pyc-elsewhere"; ln -s "$work/pyc-elsewhere" "$FLEET_GUARD_LIB/__pycache__"
check "#726 review 22: a cache folder that is a link fails" "$(doctor | grep -c "^FAIL fleet guard: a link, not a root-owned plain file: .*__pycache__")" "1"
rm -- "$FLEET_GUARD_LIB/__pycache__"; rmdir -- "$work/pyc-elsewhere"; ln -s "$work/pyc-nowhere" "$FLEET_GUARD_LIB/__pycache__"
check "#1158 review 1: and one to a folder that is not there" \
  "$(ln -sfn "$work/no/such/folder" "$FLEET_GUARD_LIB/__pycache__"; doctor | grep -c "^FAIL fleet guard: a link, not a root-owned plain file: .*__pycache__"; ln -sfn "$work/pyc-nowhere" "$FLEET_GUARD_LIB/__pycache__")" "1"
check "#726 review 23: so does a dangling one" "$(doctor | grep -c "^FAIL fleet guard: a link, not a root-owned plain file: .*__pycache__")" "1"
rm -- "$FLEET_GUARD_LIB/__pycache__"
gcache checked-hash; rm -- "$gpyc"; ln -s /tmp/elsewhere.pyc "$gpyc"
check "#726 review 21: a cache that is a link fails" "$(doctor | grep -c "^FAIL fleet guard: a link, not a root-owned plain file: .*fleet_guard\..*\.pyc")" "1"
for mode in timestamp unchecked-hash; do
  gcache "$mode"
  check "#726 review 22: a $mode cache fails: Python would not check it against the installed source" "$(doctor | grep -c "^FAIL fleet guard: a bytecode cache that is not the installed source compiled checked-hash: .*fleet_guard\..*\.pyc")" "1"
done
# Checked-hash with the installed source's hash but other code: Python loads it.
gcache checked-hash
/usr/bin/python3 -I -S -c 'import importlib.util as u, marshal, sys
src = open(sys.argv[1], "rb").read()
code = compile(b"print(1)", sys.argv[1], "exec")
open(sys.argv[2], "wb").write(u.MAGIC_NUMBER + (3).to_bytes(4, "little") + u.source_hash(src) + marshal.dumps(code))' "$FLEET_GUARD_LIB/fleet_guard.py" "$gpyc"
check "#726 review 23: a checked-hash cache holding other code fails" "$(doctor | grep -c "^FAIL fleet guard: a bytecode cache that is not the installed source compiled checked-hash: .*fleet_guard\..*\.pyc")" "1"
: >"$FLEET_GUARD_LIB/__pycache__/fleet_guard.cpython-39.pyc"
gcache checked-hash; : >"$FLEET_GUARD_LIB/__pycache__/fleet_guard.cpython-39.pyc"
check "#726 review 23: another interpreter's cache, which the hook never loads, is not judged" "$(doctor | grep -c '^ok   fleet guard: installed, root-owned')" "1"
rm -r -- "${FLEET_GUARD_LIB:?}/__pycache__"
printf '#\n' >>"$FLEET_GUARD_LIB/fleet_guard.py"
check "#709: a guard older than the checkout is a warning naming the file" "$(doctor | grep '^warn fleet guard')" \
  "warn fleet guard: the installed copy differs from $(tilde "$root"): fleet_guard.py: $short"
git -C "$root" rev-parse HEAD >"$FLEET_GUARD_LIB/COMMIT"
check "#830: the same when it came from a commit this checkout holds" "$(doctor | grep '^warn fleet guard')" \
  "warn fleet guard: the installed copy differs from $(tilde "$root"): fleet_guard.py: $short"
# Behind by whole commits (#1223): guard_behind.py counts them and tells which can change a verdict (its own
# tests cover how); here it is asked only about files that are some commit's, and its answer reaches the line.
cp "$FLEET_GUARD_LIB/fleet_guard.py" "$work/guard.edited"
behind_repo() { # each guard file as REV has it, installed from REV
  local f
  for f in fleet-guard.sh fleet_guard.py shellpath.py; do git -C "$root" show "$1:fleet/guard/$f" >"$FLEET_GUARD_LIB/$f"; done
  git -C "$root" show "$1:fleet/guard/50-fleet-guard.json" >"$FLEET_GUARD_MANAGED/50-fleet-guard.json"
  git -C "$root" rev-parse "$1" >"$FLEET_GUARD_LIB/COMMIT"
}
if git -C "$root" cat-file -e caca49ba^ 2>/dev/null && git -C "$root" merge-base --is-ancestor caca49ba HEAD; then # a whole history: CI's checkout may be shallow
  behind_repo caca49ba^
  check "#1223: a guard whose missing commits can change a verdict warns, counts them and names the newest" \
    "$(doctor | grep '^warn fleet guard' | sed -E 's/is [0-9]+ commits? behind/is N behind/; s/, and [0-9]+ of/, and N of/; s/the newest .*: AJ runs/the newest X: AJ runs/')" \
    "warn fleet guard: the installed copy is N behind $(tilde "$root"), and N of them can change a verdict, the newest X: $short"
else
  echo "  skip #1223: this checkout does not hold the guard's history"
fi
cat >"$work/bin/behind-python3" <<'EOF'
#!/usr/bin/env bash
# python3, but guard_behind.py's answer is DOC_BEHIND, and the unlabelled pull requests are DOC_PRS.
[[ ${2:-} != */review_queue.py || -z ${DOC_PRS:-} ]] || { echo "$DOC_PRS"; exit 0; }
[[ ${2:-} == */guard_behind.py ]] || exec /usr/bin/python3 "$@"
[[ -n ${DOC_BEHIND:-} ]] || exit 1
printf '%b\n' "$DOC_BEHIND"
EOF
chmod +x "$work/bin/behind-python3"; mkdir -p "$work/bin-behind"; ln -sf "$work/bin/behind-python3" "$work/bin-behind/python3"
git -C "$root" rev-parse HEAD >"$FLEET_GUARD_LIB/COMMIT"
cp "$work/guard.edited" "$FLEET_GUARD_LIB/fleet_guard.py"
check "#1223: commits that change no verdict are no warning" "$(DOC_BEHIND='2\t0\t' PATH="$work/bin-behind:$PATH" doctor | grep 'fleet guard:')" \
  "ok   fleet guard: installed, root-owned, 2 commits behind $(tilde "$root"), which change no verdict (logs, wording or comments only)"
check "#1223: one that cannot be judged warns as any difference does" "$(PATH="$work/bin-behind:$PATH" doctor | grep -c '^warn fleet guard: the installed copy differs')" "1"
install -m 644 "$root/fleet/guard/50-fleet-guard.json" "$FLEET_GUARD_MANAGED/"
install -m 755 "$root/fleet/guard/fleet-guard.sh" "$root/fleet/guard/shellpath.py" "$FLEET_GUARD_LIB/"
printf '%040d\n' 7 >"$FLEET_GUARD_LIB/COMMIT"
check "#830: a guard newer than the checkout asks for a pull, not another update" "$(doctor | grep '^warn fleet guard')" \
  "warn fleet guard: the installed copy is main's 000000000000, which $(tilde "$root") does not hold yet: git pull --ff-only origin main there"
rm -f -- "$FLEET_GUARD_LIB/COMMIT"
helpers() { doctor | grep '^[A-Za-z]* *root helpers'; }
check "#830: the root helpers installed, owned and current are ok" "$(helpers | grep -c '^ok   root helpers: installed, root-owned, the same as .*; the memory timer runs$')" "1"
printf '#\n' >>"$rsbin/wsl-defrag"
check "#830: code root runs that is behind the checkout asks for a new paste, which root's own command prints" "$(helpers)" \
  "warn root helpers: the code root runs differs from $(tilde "$root"): wsl-defrag: $next"
check "#830: a memory check that fails on each pass fails, though its timer runs" "$(DOC_DEFRAG=exit-code helpers)" \
  "FAIL root helpers: the memory check fails (exit-code), so Windows programs may stop starting: journalctl -u wsl-defrag.service says why"
printf '%040d\n' 7 >"$FLEET_GUARD_LIB/COMMIT"
check "#830: when the last update came from a commit this checkout lacks, it asks for a pull first" "$(helpers)" \
  "warn root helpers: the installed wsl-defrag differs from $(tilde "$root"), which is behind main: git pull --ff-only origin main there, then look again"
rm -f -- "$FLEET_GUARD_LIB/COMMIT"
chmod 775 "$rsbin/wsl-defrag"
check "#830: a helper others can write fails" "$(helpers | grep -c "^FAIL root helpers: root runs them, and they are not root's alone: .*/wsl-defrag$")" "1"
install -m 755 "$root/fleet/root/wsl-defrag" "$rsbin/"
check "#830: so does one another user owns" "$(FLEET_GUARD_OWNER=0 helpers | grep -c "^FAIL root helpers: root runs them")" "1"
mv "$runits/wsl-defrag.timer" "$work/timer.away"; ln -s "$work/timer.away" "$runits/wsl-defrag.timer"
check "#830: and one that is a link" "$(helpers | grep -c "^FAIL root helpers: root runs them, and they are not root's alone: .*/wsl-defrag.timer$")" "1"
ln -sfn "$work/no/such/folder" "$runits/wsl-defrag.timer"
check "#1158 review 1: and one that is a link to nowhere" "$(helpers | grep -c "^FAIL root helpers: root runs them, and they are not root's alone: ")" "1"
rm -f -- "$runits/wsl-defrag.timer"; mv "$work/timer.away" "$runits/wsl-defrag.timer"; chmod 777 "$rsbin"
check "#830: and a folder others can write, since a session could swap what is in it" "$(helpers | grep -c "^FAIL root helpers: root runs them, and they are not root's alone: .*/usr/local/sbin$")" "1"
chmod 755 "$rsbin"; mv "$runits/wsl-defrag.timer" "$work/timer.away"
check "#830: a missing one is a warning naming the paste" "$(helpers)" \
  "warn root helpers: not installed (wsl-defrag.timer): the guard's short update and the memory timer (docs/wsl-memory.md): $next"
mv "$work/timer.away" "$runits/wsl-defrag.timer"; mv "$work/active" "$work/active.away"
check "#830: a stopped memory timer fails" "$(helpers)" "FAIL root helpers: the memory timer is not running, so Windows programs may stop starting: $paste"
mv "$work/active.away" "$work/active"
mv "$rsbin/fleet-guard-update" "$work/update.away"
check "#830: beside a guard, a missing short update is a warning" "$(helpers | grep -c '^warn root helpers: not installed (fleet-guard-update)')" "1"
mv "$work/active" "$work/active.away"
check "#830: which does not hide a stopped memory timer" "$(helpers | grep -c '^FAIL root helpers: the memory timer is not running')" "1"
mv "$work/active.away" "$work/active"
check "#830: with no guard, the memory timer alone is a whole install" "$(FLEET_GUARD_LIB="$work/none" helpers | grep -c '^ok   root helpers')" "1"
check "#830: with no short command installed, a stale guard names the paste" "$(doctor | grep '^warn fleet guard')" \
  "warn fleet guard: the installed copy differs from $(tilde "$root"): fleet_guard.py: $paste"
mv "$work/update.away" "$rsbin/fleet-guard-update"
cp "$root/fleet/guard/fleet_guard.py" "$FLEET_GUARD_LIB/"; chmod 664 "$FLEET_GUARD_LIB/fleet_guard.py"
check "#709: a guard file others can write fails" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*fleet_guard.py: a session could change it")" "1"
chmod 755 "$FLEET_GUARD_LIB/fleet_guard.py"; chmod 777 "$FLEET_GUARD_MANAGED"
check "#709: so does its folder" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*guard-m: a session")" "1"
chmod 755 "$FLEET_GUARD_MANAGED"
chmod 777 "$work"
check "#726 review 3: a writable folder above the guard's fails" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*$(tilde "$work")[ :]")" "1"
chmod 700 "$work"
if command -v setfacl >/dev/null && setfacl -m "u:$(id -u):rwx" "$FLEET_GUARD_LIB" 2>/dev/null; then
  check "#726 review 7: an ACL on the guard's folder fails like a loose mode" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*guard-l")" "1"
  setfacl -b "$FLEET_GUARD_LIB"
  setfacl -d -m "u:$(id -u):r-x" "$FLEET_GUARD_LIB"
  check "#726 review 14: a default-only ACL that grants no write is not loose" "$(doctor | grep -c '^ok   fleet guard: installed, root-owned')" "1"
  setfacl -b "$FLEET_GUARD_LIB"
else
  echo "SKIP #726 review 7: no setfacl here, so the ACL case runs in CI only"
fi
check "#709: a guard owned by another user fails" "$(FLEET_GUARD_OWNER=0 doctor | grep -c '^FAIL fleet guard')" "1"
mv "$FLEET_GUARD_LIB/fleet_guard.py" "$work/guard-real.py"; ln -s "$work/guard-real.py" "$FLEET_GUARD_LIB/fleet_guard.py"
check "#726 review 12: a guard file that is a link fails as a link" "$(doctor | grep -c "^FAIL fleet guard: a link, not a root-owned plain file: .*fleet_guard.py")" "1"
rm -f -- "$FLEET_GUARD_LIB/fleet_guard.py"; mv "$work/guard-real.py" "$FLEET_GUARD_LIB/fleet_guard.py"
rm -f -- "$FLEET_GUARD_MANAGED/50-fleet-guard.json"
check "#726 review 15: no managed entry beside an installed guard fails: no session is guarded" "$(doctor | grep -c "^FAIL fleet guard: the managed settings entry is missing (.*50-fleet-guard.json), so no session is guarded")" "1"
chmod 666 "$FLEET_GUARD_LIB/fleet_guard.py"
check "#726 review 13: a writable guard file fails even while another is missing" "$(doctor | grep -c "^FAIL fleet guard: not root-owned or writable by others: .*fleet_guard.py")" "1"
chmod 755 "$FLEET_GUARD_LIB/fleet_guard.py"
mv "$FLEET_GUARD_LIB" "$work/guard-l.away"; mkdir -m 755 "$FLEET_GUARD_LIB"
check "#709: nothing installed is a warning naming the install" "$(doctor | grep -c "^warn fleet guard: not installed (.*): AJ runs, in PowerShell: ")" "1"
install -m 644 "$root/fleet/guard/50-fleet-guard.json" "$FLEET_GUARD_MANAGED/"
check "#726 review 16: a managed entry with the guard's files missing fails: every call is refused" "$(doctor | grep -c "^FAIL fleet guard: the managed settings entry is installed but .*fleet-guard.sh.* is missing: the hook cannot start")" "1"
rmdir "$FLEET_GUARD_LIB"; mv "$work/guard-l.away" "$FLEET_GUARD_LIB"
# A login whose organization sends settings: the managed entry is skipped there (#988).
gdoc() { doctor | grep "^[A-Za-z]* *fleet guard $work/cfg-" | sed "s|$work/||g"; }
check "#988: no line for folders the managed entry covers" "$(gdoc)" ""
mkdir -p "$work/cfg-b"
for d in cfg-a cfg-b; do
  cp -- "$work/$d/settings.json" "$work/$d-settings.keep" 2>/dev/null
  printf '{"channelsEnabled":true}\n' >"$work/$d/remote-settings.json"; printf '{}\n' >"$work/$d/settings.json"
done
check "#988: a folder whose sessions nothing guards fails, naming what fixes it: the sync never writes the first" \
  "$(gdoc | sed -E 's/: .*: (fleet accounts sync|add fleet\/guard).*/ \1/')" $'FAIL fleet guard cfg-a add fleet/guard\nFAIL fleet guard cfg-b fleet accounts sync'
for d in cfg-a cfg-b; do jq '{hooks}' "$root/fleet/guard/50-fleet-guard.json" >"$work/$d/settings.json"; done
printf '{"x' >"$work/cfg-b/remote-settings.json"
check "#988: one whose own settings run it is ok, or a warning while the server's cannot be read" "$(gdoc | cut -d: -f1)" $'ok   fleet guard cfg-a\nwarn fleet guard cfg-b'
printf '{"allowManagedHooksOnly":true}\n' >"$work/cfg-b/remote-settings.json"
check "#988: one whose organization stops its own hooks fails" "$(gdoc | grep cfg-b | cut -d: -f1)" "FAIL fleet guard cfg-b"
check "#988: with no guard installed there is no such line: the install line says so" "$(FLEET_GUARD_LIB=$work/no-guard gdoc)" ""
for d in cfg-a cfg-b; do
  rm -f -- "$work/$d/remote-settings.json" "$work/$d/settings.json"
  [[ ! -e $work/$d-settings.keep ]] || mv -- "$work/$d-settings.keep" "$work/$d/settings.json"
done
rmdir -- "$work/cfg-b" 2>/dev/null
if [[ ! -e $work/cfg-b ]]; then
  ln -s cfg-a "$work/cfg-b"
  check "#988: a folder the sync will not run on is not reported as 0 differences" "$(doctor | grep -E "^FAIL +settings $work/cfg-b" | sed 's/.*cfg-b: //')" "it cannot be compared, and the sync says why: fleet accounts sync"
  rm -- "$work/cfg-b"
else
  check "#988: cfg-b is this block's own to remove" "left behind" ""
fi
# The lock folder, from the installed hook's own block.
lkrun="$KLEPSYDRA_STATE/run-testhost-$(</proc/sys/kernel/random/boot_id)"
check "#518: a lock folder the hooks can use is ok, and named" "$(doctor | grep 'lock folder')" "ok   lock folder: $(tilde "$lkrun")"
ln -s "$KLEPSYDRA_STATE" "$work/lk-link"
check "#518: one they cannot use fails with the reason" "$(KLEPSYDRA_STATE="$work/lk-link" doctor | grep 'lock folder' | cut -d: -f1-2)" \
  "FAIL lock folder: $(tilde "$work/lk-link") is a symlink"
rm -f -- "$work/lk-link"
lknow=$(date +%s)
printf 'btime %s\n' $((lknow - 600)) >"$work/dproc/stat"
printf '%s %s\n' $((lknow - 60)) "cannot make x: No space left on device" >"$KLEPSYDRA_DIR/lock-refused"
check "#518: a refusal the hook traced in the last hour is a warning, with its reason" \
  "$(doctor | grep 'lock folder' | grep -c '^warn lock folder: the fleet hook could not lock at [0-9:]* (cannot make x: No space left on device), so it recorded no session then; it can now')" "1"
printf '%s old\n' $((lknow - 900)) >"$KLEPSYDRA_DIR/lock-refused"
check "#518: one from before this boot is not" "$(doctor | grep 'lock folder' | cut -c1-4)" "ok  "
printf 'btime %s\n' $((lknow - 7200)) >"$work/dproc/stat"
printf '%s old\n' $((lknow - 3700)) >"$KLEPSYDRA_DIR/lock-refused"
check "#518: nor one over an hour old" "$(doctor | grep 'lock folder' | cut -c1-4)" "ok  "
printf '%s future\n' $((lknow + 600)) >"$KLEPSYDRA_DIR/lock-refused"
check "#518: nor one stamped in the future" "$(doctor | grep 'lock folder' | cut -c1-4)" "ok  "
rm -f -- "$KLEPSYDRA_DIR/lock-refused" "$work/dproc/stat"
printf '#!/usr/bin/env bash\n# an old hook with no lock folder of its own\n' >"$FLEET_HOOK_DIR/klepsydra-fleet.sh"
check "#518: an installed hook with no lock_dir is checked with the checkout's" "$(doctor | grep 'lock folder')" "ok   lock folder: $(tilde "$lkrun")"
cp "$root/hooks/klepsydra-fleet.sh" "$FLEET_HOOK_DIR/klepsydra-fleet.sh"
check "the phone wall and its Tailscale twin answer" "$(grep -c '^ok   phone wall.*: answers at ' <<<"$out")" "2"
check "#246: and the usage readings are fresh" "$(grep -c '^ok   usage readings: observed 3[0-9] s ago' <<<"$out")" "1"
: >"$work/flaky"
check "#246: a wall that misses once and then answers is ok" "$(DOC_FLAKY="$work/flaky" DOC_UP=http doctor | grep -c '^ok   phone wall: answers')" "1"
jq -n '{usage: [{observed_at: 1000, label: "RIT"}]}' >"$work/fleet.json"
: >"$FLEET_LOG"
out=$(DOC_UP=http doctor)
check "#246: old readings with no turn running are not a failure: the wall answers" \
  "$(grep -c '^ok   phone wall: answers' <<<"$out") $(grep '^ok   usage readings' <<<"$out" | grep -c 'no pane runs a turn')" "1 1"
# #1262: a reading is as old as its account's last answer, so a long command ages a healthy one. Only an
# answer that came and is in no reading is a fault, judged by the busy session's own account.
rd_wall() { # RIT_AGE PERSONAL_AGE [JQ]: the wall's readings (- for none), with the worker on RIT and the orchestrator on Personal
  jq -n --argjson now "$(date +%s)" --arg r "$1" --arg p "$2" --arg w "$(sid_of w1)" --arg o "$(sid_of o1)" '
    def rd($a; $l; $age): if $age == "-" then empty else {account: $a, label: $l, observed_at: ($now - ($age | tonumber))} end;
    {usage: [rd("a2"; "RIT"; $r), rd("a2"; "RIT"; "9000"), rd("a1"; "Personal"; $p)],
     sessions: [{session_id: $w, engine: "claude", account: {id: "a2", label: "RIT"}}, {session_id: $o, engine: "claude", account: {id: "a1", label: "Personal"}}]}
    | '"${3:-.}" >"$work/fleet.json"
}
rd_answers() { # w1|o1 [AGE ID JQ]...: the session's transcript, oldest first, and a command's output after the last answer
  local who=$1 now f tp card
  now=$(date +%s) f="$work/rd-$1.jsonl" card="$KLEPSYDRA_DIR/fleet/$(sid_of "$1").json"; shift
  : >"$f"
  while (( $# )); do
    jq -cn --argjson at "$((now - $1))" --arg id "$2" '{type: "assistant", timestamp: ($at | todate | sub("Z$"; ".250Z")), message: {id: $id, model: "claude-opus-5-6", stop_reason: "tool_use", content: []}} | '"$3" >>"$f"
    shift 3
  done
  jq -cn --argjson at "$now" '{type: "user", timestamp: ($at | todate), message: {content: "what the command printed"}}' >>"$f"
  tp=$(jq -c --arg tp "$f" '.transcript_path = $tp' "$card"); printf '%s\n' "$tp" >"$card"
}
rd_said() { DOC_UP=http doctor | grep -E '^[A-Za-z]+ +usage readings:' | sed -E 's/[0-9]+ s ago/N s ago/g'; }
mkdir -p "$work/rd-cards"; cp -- "$KLEPSYDRA_DIR/fleet/$(sid_of w1).json" "$KLEPSYDRA_DIR/fleet/$(sid_of o1).json" "$work/rd-cards/" # as they were, put back below
state wpane '{"above":["⏺ working"],"busy":true}'
rd_wall 400 500; rd_answers w1 900 m1 . 410 m2 .
check "#1262: a pane inside one long command is no fault, though its reading grows old" \
  "$(rd_said)" "ok   usage readings: observed N s ago; they hold every settled answer in the transcript of $w"
rd_wall 400 20
check "#1262: nor is it when another account has the newest reading" "$(rd_said)" "ok   usage readings: observed N s ago (Personal)"
rd_wall 400 500; rd_answers w1 410 m2 . 15 m3 .
check "#1262: nor while a new answer is on its way to the readings" "$(rd_said | cut -c1-4)" "ok  "
rd_wall 400 500; rd_answers w1 410 m2 . 100 m3 . 15 m3 .
check "#1262: an answer that took a while counts from its end" "$(rd_said | cut -c1-4)" "ok  "
rd_wall 400 500; rd_answers w1 410 m2 . 100 m3 '.isApiErrorMessage = true' 95 m4 '.message.model = "<synthetic>"' 90 m5 '.type = "system"'
check "#1262: an API error, or words Claude Code wrote itself, are no answer" "$(rd_said | cut -c1-4)" "ok  "
: >"$FLEET_LOG"
rd_wall 400 500; rd_answers w1 410 m2 . 100 m3 . 15 m4 .
check "#1262: an answer that never reached its account's reading is a warning, naming both" \
  "$(rd_said)" "warn usage readings: stale: RIT observed N s ago, though $w got an answer N s ago"
check "#1262: logged with the values it was decided on" \
  "$(jq -r 'select(.message == "doctor: usage readings") | [.max_s, .account, .mid_turn, (.behind | gsub("[0-9]{10}"; "T"))] | join(" ")' "$FLEET_LOG" | tail -1)" "120 RIT $w $w:RIT:T:T"
rd_wall 80 500; rd_answers w1 410 m2 . 65 m3 .
check "#1262: a reading under two minutes old is fresh, as before" "$(rd_said)" "ok   usage readings: observed N s ago (RIT)"
# After a /login the card names the old account until the next prompt: the session's own file says where its answers go.
rd_own() { mkdir -p "$KLEPSYDRA_DIR/accounts/b"; jq -n --argjson at "$(( $(date +%s) - $2 ))" --arg l "$1" '{label: $l, observed_at: $at}' >"$KLEPSYDRA_DIR/accounts/b/$(sid_of w1).json"; } # LABEL AGE
rd_behind="warn usage readings: stale: RIT observed N s ago, though $w got an answer N s ago"
rd_wall 400 80; rd_answers w1 410 m2 . 100 m3 .; rd_own Personal 80
check "#1262: nor is an answer missed that the wall shows under the account the session is on since" "$(rd_said)" "ok   usage readings: observed N s ago (Personal)"
rd_wall 400 80; rd_own Personal 300
check "#1262: but another session's new reading there does not stand for it" "$(rd_said)" "$rd_behind"
rd_wall 400 500; rd_own Personal 80
check "#1262: nor does a file the wall does not show" "$(rd_said)" "$rd_behind"
rd_wall 400 80; rd_own RIT 80
check "#1262: nor one of the same account, when the wall has stopped reading it" "$(rd_said)" "$rd_behind"
rm -f -- "$KLEPSYDRA_DIR/accounts/b/$(sid_of w1).json"
state opane '{"above":["⏺ working"],"busy":true}'
rm -f -- "$FLEET_STATE/doctor-told.json"
rd_answers o1; rm -f -- "$work/rd-o1.jsonl"
rd_wall 400 400; doc_prefs; DOC_UP=http doc_run --json "$KLEPSYDRA_DIR/fleet-health.json" >/dev/null 2>&1
check "#1262: what is kept of it for the orchestrator is the account, and that one could not be read" \
  "$(jq -r '[.[] | select(.check == "usage readings") | .about] | sort | join("|")' "$FLEET_STATE/doctor-told.json")" "RIT|unread"
rm -f -- "$FLEET_STATE/doctor-told.json" "$KLEPSYDRA_DIR/fleet-health.json" "$KLEPSYDRA_DIR/prefs.json"
rd_wall 400 20; rd_answers o1 300 n1 .
check "#1262: of two busy accounts only the one behind is named, though the other's reading is new" \
  "$(rd_said)" "warn usage readings: stale: RIT observed N s ago, though $w got an answer N s ago"
rd_wall 20 400; rd_answers o1 100 n1 .
check "#1262: and the other one, when it is the one behind" \
  "$(rd_said)" "warn usage readings: stale: Personal observed N s ago, though $o got an answer N s ago"
rd_wall 400 20 '.sessions[1].account = .sessions[0].account'
check "#1262: two busy panes of one account are each named" \
  "$(rd_said)" "warn usage readings: stale: RIT observed N s ago, though $o got an answer N s ago; stale: RIT observed N s ago, though $w got an answer N s ago"
state opane '{"above":["idle"]}'
rd_wall - 20 '.sessions[0].account.id = "x1" | .usage |= map(select(.account != "a2"))'
check "#1262: an account with no reading at all is behind too" \
  "$(rd_said)" "warn usage readings: stale: RIT has no reading, though $w got an answer N s ago"
rd_wall 400 20; rm -f -- "$work/rd-w1.jsonl"
check "#1262: a transcript that is missing is unknown, never fine" "$(rd_said)" "warn usage readings: unknown for $w: its transcript is not found"
printf 'not json\n{"type": "assist' >"$work/rd-w1.jsonl"
check "#1262: nor one that does not read" "$(rd_said)" "warn usage readings: unknown for $w: its transcript does not read"
rd_answers w1 410 m2 . 100 m3 '.timestamp |= sub("Z$"; "+00:00")'
check "#1262: nor one whose answer has a time that does not read" "$(rd_said)" "warn usage readings: unknown for $w: its transcript does not read"
rd_answers w1
check "#1262: one with no answer yet has none to miss" "$(rd_said | cut -c1-4)" "ok  "
rd_wall 400 20 'del(.sessions[0])'
mkdir -p "$work/rd-bin"
# shellcheck disable=SC2016 # the stub's own $2: a read that is cut short
printf '#!/bin/sh\ncat -- "$2"; exit 1\n' >"$work/rd-bin/tac"
chmod +x "$work/rd-bin/tac"
check "#1262: none found is no answer only when the whole transcript was read" \
  "$(answer_by "$work/rd-w1.jsonl" "$(date +%s)"; echo "$?"; PATH="$work/rd-bin:$PATH" answer_by "$work/rd-w1.jsonl" "$(date +%s)"; echo "$?")" $'0\n0\n1'
check "#1262: a session the wall does not show is unknown" "$(rd_said)" "warn usage readings: unknown for $w: the wall names no account for it"
rd_wall 400 500 '.sessions[0].engine = "agy"'; rm -f -- "$work/rd-w1.jsonl"
check "#1262: another engine's session has no transcript to compare" \
  "$(rd_said)" "ok   usage readings: observed N s ago; $w runs another engine, so its answers are not compared"
cp -- "$work/rd-cards/"*.json "$KLEPSYDRA_DIR/fleet/"
state wpane '{"above":["idle"]}'
jq -n '{usage: []}' >"$work/fleet.json"
check "#246: no readings at all are unknown, a warning" "$(DOC_UP=http doctor | grep -c '^warn usage readings: fleet.json holds none')" "1"
jq -n --argjson at "$(( $(date +%s) - 30 ))" '{usage: [{observed_at: $at}]}' >"$work/fleet.json"
state wpane '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'
: >"$FLEET_LOG"
out=$(doctor)
check "#246: no watcher while every agent waits out a limit is a warning with the reset" \
  "$(grep '^warn pane watcher' <<<"$out")" "warn pane watcher: none running while every agent waits out a usage limit (resets 1:10pm): start one after the reset"
check "#246: logged with the limited panes and the reset" \
  "$(jq -r 'select(.message == "doctor: pane watcher") | [.limited, .resets] | join(" | ")' "$FLEET_LOG")" "$w | 1:10pm"
w2=$(pane wpane2 '{"above":["idle"]}'); settle
printf '%s\tworker2\t%s\t%s\n' "$w2" "$FLEET_STATE/task-demo.src" "$(sid_of w2)" >>"$REGISTRY"; session_file w2 "$w2" https://claude.ai/code/session_01X
check "#246: with one agent free, no watcher still fails" "$(doctor | grep -c '^FAIL pane watcher: none running')" "1"
t kill-window -t "$w2"; rm -f "$KLEPSYDRA_DIR/fleet/$(sid_of w2).json" "$KLEPSYDRA_DIR/fleet/w2.json"
# A registry whose panes are all gone leaves nothing to watch.
printf '%%998\tworker\t%s\tgone\n' "$FLEET_STATE/task-demo.src" >"$REGISTRY"
check "#348: no watcher and no live agent pane is ok, not a FAIL" \
  "$(doctor | grep '^[a-zA-Z]* *pane watcher')" "ok   pane watcher: no agents to watch"
: >"$REGISTRY"
check "#348: an empty registry is the same" "$(doctor | grep -c '^ok   pane watcher: no agents to watch')" "1"
printf '%s\tworker\t%s\t%s\n' "$w" "$FLEET_STATE/task-demo.src" "$(sid_of w1)" >"$REGISTRY"
state wpane '{"above":["idle"]}'
printf 'parked\tPAUSED 11-01 07:16: no room\n' >"$FLEET_STATE/paused.tsv"
check "#246: paused agents are listed, never a failure" "$(doctor | grep '^ok   paused agents')" "ok   paused agents: parked: fleet unpause NAME brings one back"
printf 'clean body\n' >"$work/doc-clean.src"
printf 'body\n\n' >"$work/doc-stale.src"; cat "$here/brief-tail.md" >>"$work/doc-stale.src"
printf '%s\tworker\t%s\t%s\n' "$w" "$work/doc-clean.src" "$(sid_of w1)" >"$REGISTRY"
check "#317: doctor reports ok when no registered brief carries shared rules" \
  "$(doctor | grep '^ok   briefs:')" "ok   briefs: no registered brief carries shared rules (launch.sh puts them in the system prompt)"
printf '%s\tworker\t%s\t%s\n' "$w" "$work/doc-stale.src" "$(sid_of w1)" >"$REGISTRY"
check "#317: doctor warns and names a registered brief that still carries shared rules" \
  "$(doctor | grep '^warn briefs:')" "warn briefs: stale: doc-stale.src (fleet brief --check)"
printf '%s\tworker\t%s\t%s\n' "$w" "$FLEET_STATE/task-demo.src" "$(sid_of w1)" >"$REGISTRY"
rm -f -- "$work/doc-clean.src" "$work/doc-stale.src"
rm -f "$FLEET_STATE/paused.tsv"
trunc_id="00000000-0000-4000-8000-000000000099"
printf '{"v":1,"tmux":' >"$KLEPSYDRA_DIR/fleet/$trunc_id.json"
check "#492 review 2: a truncated session file warns in doctor, named" \
  "$(doctor | grep '^warn session files')" "warn session files: corrupt or truncated: $trunc_id.json"
rm -f "$KLEPSYDRA_DIR/fleet/$trunc_id.json"
check "#492 review 2: clean session files pass" "$(doctor | grep -c '^ok   session files')" "1"
# #883: doctor warns on open sessions stuck in "done" (no ended) past FLEET_DONE_STALE_S.
sd="$work/sd883"
mkdir -p "$sd/fleet" "$sd/accounts/a" "$sd/accounts/b"
sd_doc() {
  local rc
  doc_prefs
  FLEET_HEAVY_LOCK="$work/heavy.lock" FLEET_PS="$work/bin/ps" FLEET_SYSTEMCTL="$work/bin/systemctl" \
    FLEET_CURL="${FLEET_CURL:-$work/bin/curl}" FLEET_TAILSCALE="${FLEET_TAILSCALE:-$work/bin/tailscale}" \
    FLEET_TASKLIST="${FLEET_TASKLIST:-$work/bin/tasklist}" DOC_ACTIVE="$work/active" DOC_FLEET="$work/fleet.json" \
    FLEET_RETRY_S=0 FLEET_PROC="$work/dproc" FLEET_BOOT_ID="$work/dboot" FLEET_UNITS="$work/dunits" \
    bash "$here/doctor.sh" 2>&1
  rc=$?
  rm -f -- "$KLEPSYDRA_DIR/prefs.json"
  return "$rc"
}
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#883: empty fleet folder gives ok and no jq error" \
  "$(grep '^ok   done sessions:' <<<"$sd_out")|$(grep -ciE 'jq:|parse error' <<<"$sd_out")" \
  "ok   done sessions: no open session done over 2 h|0"
cp "$KLEPSYDRA_DIR/fleet/"*.json "$sd/fleet/"
rc_clean_0=$(KLEPSYDRA_DIR="$sd" DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on FLEET_NOW=$noon sd_doc >/dev/null; echo $?)
rc_clean_1=$(KLEPSYDRA_DIR="$sd" DOC_WATCH="" DOC_UP=http DOC_SERVE=on FLEET_NOW=$noon sd_doc >/dev/null; echo $?)
SD_PANE="8cf875c6-0000-4000-8000-000000000883"
SD_NOPANE="ed164151-0000-4000-8000-000000000883"
SD_RECENT="11111111-0000-4000-8000-000000000883"
SD_ENDED="22222222-0000-4000-8000-000000000883"
SD_WORK="33333333-0000-4000-8000-000000000883"
SD_BAD="44444444-0000-4000-8000-000000000883"
SD_NOAT="55555555-0000-4000-8000-000000000883"
SD_STRAT="66666666-0000-4000-8000-000000000883"
SD_BIGAT="77777777-0000-4000-8000-000000000883"
SD_STRTMUX="88888888-0000-4000-8000-000000000883"
SD_UNREAD="99999999-0000-4000-8000-000000000883"
SD_LINK="aaaaaaaa-0000-4000-8000-000000000883"
jq -cn --arg id "$SD_PANE" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,state:"done",state_at:$at,ended:null,tmux:{pane:"%7"},launch_dir:$dir}' >"$sd/fleet/$SD_PANE.json"
sd_out=$(KLEPSYDRA_DIR="$sd" DOC_WATCH='%2 %5' DOC_UP=http DOC_SERVE=on FLEET_NOW=$noon sd_doc); rc_stale_0=$?
rc_stale_1=$(KLEPSYDRA_DIR="$sd" DOC_WATCH="" DOC_UP=http DOC_SERVE=on FLEET_NOW=$noon sd_doc >/dev/null; echo $?)
check "#883 (a): done 3 h ago with a pane gives warn naming id, pane, launch_dir and hours" \
  "$(grep '^warn done sessions:' <<<"$sd_out")" \
  "warn done sessions: open and done over 2 h: 8cf875c6 (pane %7, ~/repo883, 3 h) (read report and fleet close ID)"
check "#883 (g): doctor exit code is unchanged with and without a stale session (0 and 1)" \
  "$rc_clean_0:$rc_stale_0|$rc_clean_1:$rc_stale_1" "0:0|1:1"
jq -cn --arg id "$SD_NOPANE" --argjson at "$((noon - 10800))" --arg dir "$HOME/other883" \
  '{v:1,session_id:$id,engine:"agy",state:"done",state_at:$at,ended:null,tmux:null,launch_dir:$dir}' >"$sd/fleet/$SD_NOPANE.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#883: done 3 h ago without a pane omits pane cleanly" \
  "$(grep '^warn done sessions:' <<<"$sd_out" | grep -c 'ed164151 (~/other883, 3 h)')" "1"
check "#883 (f): FLEET_DONE_STALE_S=14400 moves cutoff past 3 h -> ok" \
  "$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon FLEET_DONE_STALE_S=14400 sd_doc | grep -c '^ok   done sessions: no open session done over 4 h$')" "1"
rm -f -- "$sd/fleet/$SD_PANE.json" "$sd/fleet/$SD_NOPANE.json"
jq -cn --arg id "$SD_RECENT" --argjson at "$((noon - 3600))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,state:"done",state_at:$at,ended:null,tmux:{pane:"%8"},launch_dir:$dir}' >"$sd/fleet/$SD_RECENT.json"
check "#883 (b): done 1 h ago gives ok" \
  "$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc | grep -c '^ok   done sessions:')" "1"
check "#883 (f): FLEET_DONE_STALE_S=1800 flags done 1 h ago" \
  "$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon FLEET_DONE_STALE_S=1800 sd_doc | grep -c '^warn done sessions:.*11111111 (pane %8, ~/repo883, 1 h)')" "1"
rm -f -- "$sd/fleet/$SD_RECENT.json"
jq -cn --arg id "$SD_ENDED" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,state:"done",state_at:$at,ended:{reason:"prompt_input_exit",at:$at},tmux:{pane:"%9"},launch_dir:$dir}' >"$sd/fleet/$SD_ENDED.json"
check "#883 (c): done 3 h ago with ended set gives ok" \
  "$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc | grep -c '^ok   done sessions:')" "1"
jq -cn --arg id "$SD_WORK" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,state:"working",state_at:$at,ended:null,tmux:{pane:"%10"},launch_dir:$dir}' >"$sd/fleet/$SD_WORK.json"
check "#883 (d): working 3 h ago gives ok" \
  "$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc | grep -c '^ok   done sessions:')" "1"
jq -cn --arg id "$SD_NOAT" '{v:1,session_id:$id,state:"done",ended:null,tmux:{pane:"%11"},launch_dir:"/w"}' >"$sd/fleet/$SD_NOAT.json"
jq -cn --arg id "$SD_STRAT" '{v:1,session_id:$id,state:"done",state_at:"bad",ended:null,tmux:{pane:"%12"},launch_dir:"/w"}' >"$sd/fleet/$SD_STRAT.json"
printf '{"v":1,"session_id":"%s","state":"done","state_at":1e30,"ended":null}\n' "$SD_BIGAT" >"$sd/fleet/$SD_BIGAT.json"
ln -s "$sd/fleet/no-such-file.json" "$sd/fleet/$SD_LINK.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#883: missing/non-numeric/huge state_at and broken symlink give ok and no jq error" \
  "$(grep -c '^ok   done sessions:' <<<"$sd_out")|$(grep -ciE 'jq:|parse error' <<<"$sd_out")" "1|0"
printf '{"v":1,"state":"done"\n' >"$sd/fleet/$SD_BAD.json"
printf '{"v":1,"session_id":"%s","engine":"agy","state":"done","state_at":%s,"ended":null,"tmux":"str","launch_dir":"/w"}\n' \
  "$SD_STRTMUX" "$((noon - 10800))" >"$sd/fleet/$SD_STRTMUX.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#883: non-object tmux beside malformed file still warns cleanly with no jq error" \
  "$(grep -c '^warn done sessions:.*88888888 (/w, 3 h)' <<<"$sd_out")|$(grep -ciE 'jq:|parse error' <<<"$sd_out")" "1|0"
rm -f -- "$sd/fleet/$SD_STRTMUX.json"
jq -cn --arg id "$SD_PANE" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,state:"done",state_at:$at,ended:null,tmux:{pane:"%7"},launch_dir:$dir}' >"$sd/fleet/$SD_PANE.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#883 (e): malformed file beside valid stale one warns for valid one only with no jq error" \
  "$(grep '^warn done sessions:' <<<"$sd_out")|$(grep -ciE 'jq:|parse error' <<<"$sd_out")" \
  "warn done sessions: open and done over 2 h: 8cf875c6 (pane %7, ~/repo883, 3 h) (read report and fleet close ID)|0"
rm -f -- "$sd/fleet/$SD_PANE.json" "$sd/fleet/$SD_BAD.json"
# #895 review: only what fleet close can close is flagged: never the orchestrator (by
# flag or by orchestrator.session), nor a Claude session outside the fleet's tmux.
SD_ORCH="bbbbbbbb-0000-4000-8000-000000000895"
SD_OSID="cccccccc-0000-4000-8000-000000000895"
SD_OWN="dddddddd-0000-4000-8000-000000000895"
SD_AJT="eeeeeeee-0000-4000-8000-000000000895"
SD_FLT="ffffffff-0000-4000-8000-000000000895"
jq -cn --arg fs "$FLEET_SOCK" --arg id "$SD_ORCH" --argjson at "$((noon - 10800))" \
  '{v:1,session_id:$id,engine:"claude",orchestrator:true,state:"done",state_at:$at,ended:null,tmux:{socket:("/tmp/tmux-1/" + $fs),pane:"%42"},launch_dir:"/w"}' >"$sd/fleet/$SD_ORCH.json"
jq -cn --arg fs "$FLEET_SOCK" --arg id "$SD_OSID" --argjson at "$((noon - 10800))" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,ended:null,tmux:{socket:("/tmp/tmux-1/" + $fs),pane:"%43"},launch_dir:"/w"}' >"$sd/fleet/$SD_OSID.json"
jq -cn --arg id "$SD_OWN" --argjson at "$((noon - 10800))" \
  '{v:1,session_id:$id,state:"done",state_at:$at,ended:null,tmux:null,launch_dir:"/w"}' >"$sd/fleet/$SD_OWN.json"
jq -cn --arg id "$SD_AJT" --argjson at "$((noon - 10800))" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,ended:null,tmux:{socket:"/tmp/tmux-1/default",pane:"%3"},launch_dir:"/w"}' >"$sd/fleet/$SD_AJT.json"
sd_osid_had=0
[[ -e $FLEET_STATE/orchestrator.session ]] && { sd_osid_had=1; cp -- "$FLEET_STATE/orchestrator.session" "$work/osid895"; }
printf '%s\n' "$SD_OSID" >"$FLEET_STATE/orchestrator.session"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#895 review: the orchestrator and Claude sessions outside the fleet's tmux are not flagged" \
  "$(grep -c '^ok   done sessions:' <<<"$sd_out")" "1"
jq -cn --arg fs "$FLEET_SOCK" --arg id "$SD_FLT" --argjson at "$((noon - 10800))" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,ended:null,tmux:{socket:("/tmp/tmux-1/" + $fs),pane:"%44"},launch_dir:"/w"}' >"$sd/fleet/$SD_FLT.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#895 review: beside them, a Claude session in the fleet's tmux is the only one flagged" \
  "$(grep '^warn done sessions:' <<<"$sd_out")" \
  "warn done sessions: open and done over 2 h: ffffffff (pane %44, /w, 3 h) (read report and fleet close ID)"
if (( sd_osid_had )); then mv -f -- "$work/osid895" "$FLEET_STATE/orchestrator.session"; else rm -f -- "$FLEET_STATE/orchestrator.session"; fi
rm -f -- "$sd/fleet/$SD_ORCH.json" "$sd/fleet/$SD_OSID.json" "$sd/fleet/$SD_OWN.json" "$sd/fleet/$SD_AJT.json" "$sd/fleet/$SD_FLT.json"
# PR #895 finding: fleet close ID closes stale gone records (agy, copilot, claude) and clears doctor.
SD_AGY="c01cc82b-f6a3-4718-afe7-e62d5c2257f9"
SD_COP="c02cc82b-f6a3-4718-afe7-e62d5c2257f9"
# The agy record ran on another boot (no pid); the Copilot one's pid no longer runs on this boot.
mkdir -p "$work/p895g"
printf 'aaaaaaaa-0000-4000-8000-000000000895\n' >"$work/b895g"
jq -cn --arg w "$work" --arg id "$SD_AGY" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,engine:"agy",name:"feat/doctor-stale-done-883",role:null,state:"done",state_at:$at,ended:null,tmux:{socket:($w + "/no-such-agy883"),pane:"%0"},launch_dir:$dir,host:{boot:"99999999-0000-4000-8000-000000000895"}}' >"$sd/fleet/$SD_AGY.json"
jq -cn --arg w "$work" --arg id "$SD_COP" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,engine:"copilot",state:"done",state_at:$at,ended:null,tmux:{socket:($w + "/no-such-cop883"),pane:"%0"},launch_dir:$dir,claude:{pid:7777,start:987654},host:{boot:"aaaaaaaa-0000-4000-8000-000000000895"}}' >"$sd/fleet/$SD_COP.json"
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#895: doctor flags stale done agy and copilot sessions" \
  "$(grep '^warn done sessions:' <<<"$sd_out" | grep -c 'c01cc82b.*c02cc82b\|c02cc82b.*c01cc82b')" "1"
c_agy=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon FLEET_PROC="$work/p895g" FLEET_BOOT_ID="$work/b895g" bash "$here/fleet" close c01cc82b 2>&1); rc_agy=$?
c_cop=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon FLEET_PROC="$work/p895g" FLEET_BOOT_ID="$work/b895g" bash "$here/fleet" close c02cc82b 2>&1); rc_cop=$?
sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
check "#968: a closed session's file is its owner's alone" "$(stat -c %a "$sd/fleet/$SD_AGY.json")" 600
check "#895: fleet close <id> marks gone agy and copilot records ended and clears doctor" \
  "$rc_agy:$rc_cop|$(grep -c 'closed: c01cc82b' <<<"$c_agy"):$(grep -c 'closed: c02cc82b' <<<"$c_cop")|$(jq -r '[.state, .ended.reason] | join("/")' "$sd/fleet/$SD_AGY.json")|$(jq -r '[.state, .ended.reason] | join("/")' "$sd/fleet/$SD_COP.json")|$(grep -c '^ok   done sessions:' <<<"$sd_out")" \
  "0:0|1:1|ended/gone|ended/gone|1"
rm -f -- "$sd/fleet/$SD_AGY.json" "$sd/fleet/$SD_COP.json"
# #895 review: with no pid or boot on record and no live pane there is no evidence the
# process ended, so close refuses instead of marking it gone.
jq -cn --arg w "$work" --arg id "$SD_AGY" --argjson at "$((noon - 10800))" --arg dir "$HOME/repo883" \
  '{v:1,session_id:$id,engine:"agy",state:"done",state_at:$at,ended:null,tmux:{socket:($w + "/no-such-agy883"),pane:"%0"},launch_dir:$dir}' >"$sd/fleet/$SD_AGY.json"
c_agy=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon FLEET_PROC="$work/p895g" FLEET_BOOT_ID="$work/b895g" bash "$here/fleet" close c01cc82b 2>&1); rc_agy=$?
check "#895 review: a record with no pid, no boot and no live pane is refused (check: no_pid), not marked gone" \
  "$rc_agy|$(grep -c '\[check: no_pid;' <<<"$c_agy")|$(jq -r .ended "$sd/fleet/$SD_AGY.json")" "1|1|null"
rm -rf -- "$sd/fleet/$SD_AGY.json" "$work/p895g" "$work/b895g"
printf '{"v":1,"session_id":"%s","state":"done","state_at":%s,"ended":null}\n' "$SD_UNREAD" "$((noon - 10800))" >"$sd/fleet/$SD_UNREAD.json"
chmod 000 "$sd/fleet/$SD_UNREAD.json"
if ! cat "$sd/fleet/$SD_UNREAD.json" >/dev/null 2>&1; then
  sd_out=$(KLEPSYDRA_DIR="$sd" FLEET_NOW=$noon sd_doc)
  check "#883: unreadable file is skipped cleanly with ok and no jq error" \
    "$(grep -c '^ok   done sessions:' <<<"$sd_out")|$(grep -ciE 'jq:|parse error' <<<"$sd_out")" "1|0"
fi
chmod 644 "$sd/fleet/$SD_UNREAD.json" 2>/dev/null || true
rm -rf -- "${sd:?}"
rm -f -- "$FLEET_STATE/bad-sessions"
jq -n '{usage: [{observed_at: 1000}]}' >"$work/fleet.json"
touch -d '@1000' "$FLEET_STATE/resume.beat"
check "a resume loop that stopped passing fails" "$(doctor | grep -c '^FAIL resume loop: last pass')" "1"
logout a
out=$(doctor)
check "a default account not logged in fails" "$(grep -c "^FAIL account $work/cfg-a: not logged in: claude auth login" <<<"$out")" "1"
# Open Playwright MCP browsers, in the doctor's fake /proc: a live one
# under claude 4242 (session w1) and an orphan reparented to init.
bproc() { # PID PPID COMM ARG...
  local pid=$1 ppid=$2 comm=$3; shift 3
  mkdir -p "$work/dproc/$pid"
  printf '%s (%s) S %s %s %s\n' "$pid" "$comm" "$ppid" "$(seq -s ' ' 2 18)" "$((pid * 10))" >"$work/dproc/$pid/stat"
  printf '%s\n' "$comm" >"$work/dproc/$pid/comm"; printf '%s\0' "$@" >"$work/dproc/$pid/cmdline"
}
bc=$work/bcache/ms-playwright-mcp
check "#379: no MCP browser: ok" "$(doctor | grep 'MCP browsers')" "ok   MCP browsers: none open"
printf 'claude\n' >"$work/dproc/4242/comm"
bproc 4300 4242 node node "$work/npx/.bin/playwright-mcp"
bproc 4301 4300 chrome /opt/google/chrome/chrome "--user-data-dir=$bc/mcp-chrome-aa" --remote-debugging-pipe
bproc 4302 1 chrome /opt/google/chrome/chrome "--user-data-dir=$work/home/.config/google-chrome"
mkdir -p "$bc/mcp-chrome-aa/Default"; touch -d "@$(( $(date +%s) - 330 ))" "$bc/mcp-chrome-aa" "$bc/mcp-chrome-aa/Default"
check "#379: a live one: its pid, owning session and idle time; AJ's Chrome is not listed" "$(doctor | grep 'MCP browsers')" \
  "ok   MCP browsers: pid 4301 (session dddddddd, idle 5 min)"
wfile=$KLEPSYDRA_DIR/fleet/$(sid_of w1).json
jq -c --arg s "/tmp/tmux-1/$FLEET_SOCK" '.tmux.socket = $s' "$wfile" >"$wfile.t" && mv "$wfile.t" "$wfile"
check "#533: a session on the fleet's tmux server: named by the agent holding it" "$(doctor | grep 'MCP browsers')" \
  "ok   MCP browsers: pid 4301 (held by worker, idle 5 min)"
jq -c '.tmux.socket = "/tmp/tmux-1/default"' "$wfile" >"$wfile.t" && mv "$wfile.t" "$wfile"
check "#533: the same pane id on another tmux server is not the agent's" "$(doctor | grep 'MCP browsers')" \
  "ok   MCP browsers: pid 4301 (session dddddddd, idle 5 min)"
jq -c 'del(.tmux.socket)' "$wfile" >"$wfile.t" && mv "$wfile.t" "$wfile"
check "#379: idle past FLEET_BROWSER_IDLE_MIN warns" \
  "$(FLEET_BROWSER_IDLE_MIN=5 doctor | grep -c '^warn MCP browsers: pid 4301 (session dddddddd, idle 5 min, past 5 min)')" "1"
# #1343: --list's last column says a window waits for the user (its session's mark).
printf '#!/usr/bin/env bash\nprintf "4301\\t4300\\t4242\\t2400\\t/x/mcp-chrome-aa\\t%%s\\n" "$BWAIT"\n' >"$work/bwait.sh"
bwait() { BWAIT=$1 FLEET_BROWSER_SCRIPT="$work/bwait.sh" doctor | grep 'MCP browsers'; }
check "#1343: marked and idle: no warning, and the line says so" "$(bwait waiting)" \
  "ok   MCP browsers: pid 4301 (session dddddddd, idle 40 min, waiting for the user)"
check "#1343: not marked (another window's mark, one a day old, or none): idle still warns" "$(bwait - | grep -o '^warn .*past 30 min)')" \
  "warn MCP browsers: pid 4301 (session dddddddd, idle 40 min, past 30 min)"
bproc 4310 1 chrome /opt/google/chrome/chrome "--user-data-dir=$bc/mcp-chrome-bb" --remote-debugging-pipe
check "#379: one whose MCP server is gone warns" \
  "$(doctor | grep -c '^warn MCP browsers: pid 4301 (session dddddddd, idle 5 min); pid 4310 (no session, idle ?, its MCP server is gone)')" "1"
# The browser hook in each account's settings: never one that can block.
bhook() { doctor | grep -E '^(ok|warn|FAIL) +browser hook'; }
breg() { # ACCOUNT PRE-TOOL-COMMAND [IDLE-LIMIT-MS]
  printf '{"env":{"PLAYWRIGHT_MCP_IDLE_TIMEOUT":"%s"},"hooks":{"PreToolUse":[{"matcher":"m","hooks":[{"type":"command","command":"%s"}]}],"Stop":[{"hooks":[{"type":"command","command":"%s"}]}]}}\n' \
    "${3-7200000}" "$2" "${2/--pre-tool/--stop}" >"$work/$1/settings.json"
}
blimit() { doctor | grep -E '^(ok|warn|FAIL) +browser idle limit'; }
had_ca=0 had_cb=0; [[ -d $work/cfg-a ]] && had_ca=1; [[ -d $work/cfg-b ]] && had_cb=1
mkdir -p "$work/cfg-a" "$work/cfg-b"
check "#533: no settings in either account: no browser hook line" "$(bhook)" ""
tl='~' # the hook's command names ~ as written, unexpanded
breg cfg-a "$tl/.claude/klepsydra-browser.sh --pre-tool || true"; breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true"
check "#533: registered with || true in both accounts: ok" "$(bhook)" "ok   browser hook: registered in 2 accounts; it never blocks a browser call or a turn"
check "#1273: an idle limit in both accounts: ok" "$(blimit)" "ok   browser idle limit: a window nobody uses closes after 120 min"
nolimit="an agent's forgotten window stays open; add \"PLAYWRIGHT_MCP_IDLE_TIMEOUT\": \"7200000\" (2 hours) to env in its settings.json"
for v in "" 0 2h 2147483648; do
  breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true" "$v"
  check "#1273: an idle limit of '$v' is none: warns, naming the account" "$(blimit)" "warn browser idle limit: none that works in settings.json of $work/cfg-b: $nolimit"
done
breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true"
jq -c 'del(.hooks.Stop)' "$work/cfg-b/settings.json" >"$work/t.json" && mv "$work/t.json" "$work/cfg-b/settings.json"
check "#1273: an account without the Stop hook warns" "$(bhook)" "warn browser hook: not registered in $work/cfg-b: fleet install"
breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool"
check "#533: an entry without || true fails, naming its account" "$(bhook)" "FAIL browser hook: can block every browser call or hold every turn in $work/cfg-b (no || true): fleet install"
jq -c 'del(.hooks.Stop)' "$work/cfg-b/settings.json" >"$work/t.json" && mv "$work/t.json" "$work/cfg-b/settings.json"
check "#1273: also where the Stop entry is missing" "$(bhook)" "FAIL browser hook: can block every browser call or hold every turn in $work/cfg-b (no || true): fleet install"
breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true"; sed -i 's/--stop || true/--stop/' "$work/cfg-b/settings.json"
check "#1273: nor may the Stop entry lack it" "$(bhook)" "FAIL browser hook: can block every browser call or hold every turn in $work/cfg-b (no || true): fleet install"
breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true" 5000
check "#1273: a limit under a minute is told in seconds" "$(blimit)" "ok   browser idle limit: a window nobody uses closes after 120 min or 5 s"
printf '{"hooks":{}}\n' >"$work/cfg-b/settings.json"
check "#533: an account without it warns" "$(bhook)" "warn browser hook: not registered in $work/cfg-b: fleet install"
breg cfg-b "$tl/.claude/klepsydra-browser.sh --pre-tool || true"
cp "$FLEET_HOOK_DIR/klepsydra-browser.sh" "$work/browser.keep"; printf '#!/usr/bin/env bash\nexit 2\n' >"$FLEET_HOOK_DIR/klepsydra-browser.sh"
check "#533: an installed script without --pre-tool warns" "$(bhook)" "warn browser hook: $FLEET_HOOK_DIR/klepsydra-browser.sh has no --pre-tool: fleet install"
# shellcheck disable=SC2016 # the text of a script
printf '#!/usr/bin/env bash\n[[ $1 == --pre-tool ]]\n' >"$FLEET_HOOK_DIR/klepsydra-browser.sh"
check "#1273: nor --stop" "$(bhook)" "warn browser hook: $FLEET_HOOK_DIR/klepsydra-browser.sh has no --stop: fleet install"
mv "$work/browser.keep" "$FLEET_HOOK_DIR/klepsydra-browser.sh"
rm -f -- "$work/cfg-a/settings.json" "$work/cfg-b/settings.json"
(( had_ca )) || rmdir -- "$work/cfg-a"; (( had_cb )) || rmdir -- "$work/cfg-b"
djson() { doc_prefs; doc_run --json "$work/health.json" >/dev/null 2>&1; echo $?; rm -f -- "$KLEPSYDRA_DIR/prefs.json"; }
djson_first() { rm -rf -- "${FLEET_STATE:?}/repeats" "${work:?}/health.json"; djson; }
: >"$FLEET_LOG"; rm -rf -- "${FLEET_STATE:?}/repeats" "${work:?}/health.json"
check "#208: --json writes each check with its status and detail, and exits as doctor does" \
  "$(djson) $(jq -r --arg a "account $work/cfg-a" '[.v, .failed, (.checks | length), (.checks[] | select(.check == $a) | .status)] | map(tostring) | join(" ")' "$work/health.json")" \
  "1 1 1 $(grep -c . <<<"$out") FAIL"
check "#208: and its time is now" "$(( $(date +%s) - $(jq .observed_at "$work/health.json") < 30 ))" "1"
check "#1158: with each check's time and the run's, in ms" \
  "$(jq -c '[(.checks | map(.ms | type) | unique), (.ms >= (.checks | map(.ms) | max)), .ms > 100]' "$work/health.json")" '[["number"],true,true]'
check "#1158: and the log has the run's time, its count of lines and the five slowest" \
  "$(jq -r 'select(.event == "fleet.doctor.ran") | "\(.ms > 100) \(.checks) \(.slowest_ms | split(", ") | map(test(" [0-9]+$")) | tostring)"' "$FLEET_LOG")" \
  "true $(grep -c . <<<"$out") [true,true,true,true,true]"
fails=$(jq -c 'select(.level == "ERROR" and (.message | startswith("doctor: ")))' "$FLEET_LOG" | wc -l)
check "#208: the first --json run logs each failing check" "$(( fails > 0 ))" "1"
# The second folder's settings drift from the first's (accounts-sync --check).
mkdir -p "$work/cfg-b"; printf '{"x":1}\n' >"$work/cfg-a/settings.json"
djson >/dev/null
logged=$(jq -c 'select(.message | startswith("doctor"))' "$FLEET_LOG" | wc -l)
all=$(wc -l <"$FLEET_LOG")
djson >/dev/null
check "#208: a second run with nothing changed logs its time and nothing more, the settings drift included" \
  "$(($(jq -c 'select(.message | startswith("doctor"))' "$FLEET_LOG" | wc -l) - 1)) $(($(wc -l <"$FLEET_LOG") - 1)) $(jq -r '[.checks[] | select(.check | startswith("settings ")) | .status] | join(",")' "$work/health.json")" "$logged $all FAIL"
doc_prefs; doc_run >/dev/null 2>&1; rm -f -- "$KLEPSYDRA_DIR/prefs.json"
check "#1048: a run by hand that finds the same trouble logs none of it again" \
  "$(jq -c 'select(.level != "INFO" and (.message | startswith("doctor")))' "$FLEET_LOG" | wc -l)" \
  "$(jq -c 'select(.level != "INFO" and (.message | startswith("doctor"))) | [.message, .level, (.detail | gsub("[0-9]"; ""))]' "$FLEET_LOG" | sort -u | wc -l)"
login a
djson >/dev/null
check "#208: a check that recovers logs once that it did, without its detail" \
  "$(jq -r 'select(.message | endswith("recovered")) | [.message, .detail // "none"] | join(" | ")' "$FLEET_LOG")" "doctor: account $work/cfg-a recovered | none"
check "#1048: and in how many runs it was met, first to last" \
  "$(jq -r 'select(.event == "fleet.doctor.check_recovered") | "\(.times > 2) \(.first <= .last) \(.check)"' "$FLEET_LOG")" "true true account $work/cfg-a"
rm -f "$work/cfg-a/settings.json"; rm -rf -- "${work:?}/cfg-b"
session_file w1 "$w" $'https://claude.ai/code/session_01W\tx\ny'
djson >/dev/null
check "#208 review 1: a tab or newline in a detail stays inside its check" \
  "$(jq -r --arg c "remote control $w (worker)" '.checks[] | select(.check == $c) | .detail' "$work/health.json")" "https://claude.ai/code/session_01W x y"
session_file w1 "$w" https://claude.ai/code/session_01W
check "#208 review 1: the home folder reads as ~" \
  "$(HOME=$work djson >/dev/null; jq -r '.checks[] | select(.check | startswith("account ")) | .check' "$work/health.json" | head -1)" "account ~/cfg-a"
printf 'not json' >"$work/health.json"
check "#208: a report it cannot read is a first run" "$(djson) $(jq -r '.checks | length > 0' "$work/health.json")" "1 true"
chmod a-w "$work"; touch "$work/x" 2>/dev/null || {
  check "#208: a report it cannot write is logged, and nothing half-written is left" \
    "$(djson; jq -r 'select(.message == "doctor: could not write its report") | .level' "$FLEET_LOG"; find "$work" -maxdepth 1 -name 'health.json.tmp.*' | wc -l)" $'1\nERROR\n0'
}
chmod u+w "$work"; rm -f "$work/x"
# Some checks say nothing when all is well (prefs): one that returns within the hour is a first failure again.
djson_first >/dev/null; : >"$FLEET_LOG"
for i in 1 2; do DOC_PREFS='not json' djson >/dev/null; DOC_PREFS='not json' djson >/dev/null; djson >/dev/null; done
check "#1048: a trouble gone without an ok closes, and one that comes back is logged again" \
  "$(jq -r 'select(.check == "prefs") | "\(.event) \(.times // 0)"' "$FLEET_LOG" | paste -sd' ')" \
  "fleet.doctor.check_warned 0 fleet.doctor.check_cleared 2 fleet.doctor.check_warned 0 fleet.doctor.check_cleared 2"
# A wall AJ switches off while it fails is logged as switched off, not as recovered.
djson_first >/dev/null; : >"$FLEET_LOG"
DOC_PREFS='{"phone_wall": false}' djson >/dev/null
check "#328 review 1: a failing phone wall switched off logs that, not a recovery" \
  "$(jq -r 'select(.message | startswith("doctor: phone wall")) | .message' "$FLEET_LOG" | paste -sd'|')" "doctor: phone wall switched off|doctor: phone wall over Tailscale no longer reported"
check "#1048: under an event name of its own" "$(jq -r 'select(.message == "doctor: phone wall switched off") | .event' "$FLEET_LOG")" "fleet.doctor.check_switched_off"

# A Windows probe stall is debounced in --json like a refusal: a warning
# the first time, FAIL on two runs in a row (never a warning forever).
rm -f "$work/health.json"
printf '#!/usr/bin/env bash\nexit 124\n' >"$work/bin/curl-timeout"
chmod +x "$work/bin/curl-timeout"
FLEET_CURL="$work/bin/curl-timeout" djson >/dev/null
check "#392: a stalled curl probe on run 1 warns in --json" \
  "$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "warn"
FLEET_CURL="$work/bin/curl-timeout" djson >/dev/null
check "#398 review: and stalled on the next run too, it fails" \
  "$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "FAIL"
# A wall down after a quit is no strike, so the next miss is a first miss.
mkdir -p "$KLEPSYDRA_DIR/logs"
printf '{"ts":"%s","level":"INFO","target":"klepsydra","message":"klepsydra quitting: x"}\n' "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" >"$KLEPSYDRA_DIR/logs/klepsydra.log"
djson_first >/dev/null
first=$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")
printf '{"ts":"%s","level":"INFO","target":"klepsydra::phone","message":"starting"}\n' "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" >>"$KLEPSYDRA_DIR/logs/klepsydra.log"
: >"$FLEET_LOG"
djson >/dev/null
second=$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")
check "#441 verify: the miss after a quit is logged when it starts" \
  "$(jq -r 'select(.message == "doctor: phone wall") | .level + " " + .detail' "$FLEET_LOG" | cut -c1-30)" "WARN no answer from http://127"
djson >/dev/null
check "#441 review: quit, then a miss, then another: warn, warn, FAIL" \
  "$first $second $(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "warn warn FAIL"
rm -rf -- "$KLEPSYDRA_DIR/logs"
rm -f "$work/health.json"
FLEET_CURL="$work/bin/job-ends" djson >/dev/null
first=$(jq -r '.checks[] | select(.check == "phone wall") | .detail' "$work/health.json")
djson >/dev/null
check "#1158 review 1: a wall nobody could ask is no strike: the next miss is a first one" \
  "${first%%:*} $(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "unknown warn"
rm -f "$work/health.json"
check "#398 review: curl not installed fails at once" \
  "$(FLEET_CURL="$work/bin/no-such-curl" doctor | grep -E '^(ok|warn|FAIL) +phone wall:' | awk '{print $1}')" "FAIL"
printf '#!/usr/bin/env bash\nexit 124\n' >"$work/bin/tailscale-timeout"
chmod +x "$work/bin/tailscale-timeout"
FLEET_TAILSCALE="$work/bin/tailscale-timeout" djson >/dev/null
check "#392: a stalled tailscale probe on run 1 warns in --json" \
  "$(jq -r '.checks[] | select(.check == "phone wall over Tailscale") | .status' "$work/health.json")" "warn"
check "#398 review: tailscale not installed fails at once" \
  "$(FLEET_TAILSCALE="$work/bin/no-such-tailscale" doctor | grep -E '^(ok|warn|FAIL) +phone wall over Tailscale:' | awk '{print $1}')" "FAIL"
rm -f "$work/health.json"

# Real refusal on two runs debounces from warn to FAIL
rm -f "$work/health.json"
djson >/dev/null
check "#392: a real refusal on run 1 debounces to a warning in --json" \
  "$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "warn"
djson >/dev/null
check "#392: a real refusal on two runs in a row yields FAIL in --json" \
  "$(jq -r '.checks[] | select(.check == "phone wall") | .status' "$work/health.json")" "FAIL"
t kill-window -t "$w"; t kill-window -t "$o"; rm -f "$FLEET_STATE/orchestrator.pane"; : >"$REGISTRY"
# With no pane left to act on, the resume pass closes the orphan only, each step logged.
printf '#!/usr/bin/env bash\necho "$*" >>%q\n' "$work/bkills" >"$work/bkill"
chmod +x "$work/bkill"; : >"$FLEET_LOG"; rm -f "$work/bkills"
bpass() { FLEET_BROWSERS=1 FLEET_PROC="$work/dproc" KLEPSYDRA_KILL="$work/bkill" FLEET_BROWSER_GRACE_S=10 resume "$1"; }
bnow=$(date +%s)
bpass "$bnow"
check "#379: a pass sends the orphan TERM and logs it; nothing else is signalled" \
  "$(paste -sd, "$work/bkills") $(jq -r 'select(.message | contains("MCP browser")) | "\(.level) \(.pid)"' "$FLEET_LOG")" "-TERM 4310 INFO 4310"
bpass $((bnow + 60))
check "#379: still up at a pass past the grace: KILL, logged as a warning" \
  "$(paste -sd, "$work/bkills") $(jq -r 'select(.message | contains("KILL")) | "\(.level) \(.pid) \(.after_s)"' "$FLEET_LOG")" "-TERM 4310,-KILL 4310 WARN 4310 60"
rm -rf -- "${work:?}/dproc/4310"
bpass $((bnow + 120))
check "#379: once gone, its close is logged and the record cleared" \
  "$(jq -r 'select(.message == "an orphaned MCP browser closed") | .pid' "$FLEET_LOG") $([[ -e $FLEET_STATE/browsers-reaped ]] && echo kept || echo cleared)" "4310 cleared"
# Each pass also puts the sessions' browser marks in step: claude 4242 holds 4301.
bk=$work/bk/dev.ajsoftworks.klepsydra bsid=dddddddd-0000-4000-8000-000000000533
mkdir -p "$bk/fleet"
printf 'bbbbbbbb-0000-4000-8000-000000000533\n' >"$work/bboot"
printf '{"v":1,"session_id":"%s","claude":{"pid":4242,"start":%s},"host":{"boot":"bbbbbbbb-0000-4000-8000-000000000533","distro":"Test"},"ended":null}\n' \
  "$bsid" "$(cut -d' ' -f22 "$work/dproc/4242/stat")" >"$bk/fleet/$bsid.json"
bsync() { KLEPSYDRA_DIR=$bk KLEPSYDRA_BOOT_ID=$work/bboot WSL_DISTRO_NAME=Test bpass "$1"; }
bsync $((bnow + 130))
check "#533: a pass marks the session holding a browser open" "$(jq -r .browser "$bk/fleet/$bsid.json")" "open"
rm -rf -- "${work:?}/dproc/4301"
bsync $((bnow + 140))
check "#533: and closed once its window is gone" "$(jq -r .browser "$bk/fleet/$bsid.json")" "closed"
rm -rf -- "${work:?}/bk"
rm -rf -- "${work:?}/dproc/4300" "${work:?}/dproc/4301" "${work:?}/dproc/4302" "${work:?}/bcache"

# Each pass marks sessions whose process is no longer alive as ended · gone.
gk=$work/gk/dev.ajsoftworks.klepsydra
gsid_live=eeeeeeee-0000-4000-8000-000000000561
gsid_old=eeeeeeee-0000-4000-8000-000000000562
gsid_new=eeeeeeee-0000-4000-8000-000000000563
mkdir -p "$gk/fleet" "$work/dproc/4243"
printf '4243 (agy) S %s 778 1 2 3\n' "$(seq -s ' ' 1 18)" >"$work/dproc/4243/stat"
printf 'agy\n' >"$work/dproc/4243/comm"
printf '{"v":1,"session_id":"%s","engine":"agy","state":"working","state_at":%s,"written_at":%s,"claude":{"pid":4243,"start":778},"host":{"boot":"bbbbbbbb-0000-4000-8000-000000000533","distro":"Test"},"tmux":{"pane":"%%98"},"ended":null}\n' \
  "$gsid_live" "$bnow" "$bnow" >"$gk/fleet/$gsid_live.json"
gpass() { KLEPSYDRA_DIR=$gk KLEPSYDRA_BOOT_ID=$work/bboot WSL_DISTRO_NAME=Test bpass "$1"; }
gpass $((bnow + 150))
check "#561: live, quiet agy pane stays non-ended on refresh" \
  "$(jq -r .state "$gk/fleet/$gsid_live.json")" "working"
rm -rf -- "${work:?}/dproc/4243"
gpass $((bnow + 160))
check "#561: closed agy pane reads ended/gone within one refresh" \
  "$(jq -r '[.state, .reason, .ended.reason] | join("/")' "$gk/fleet/$gsid_live.json")" "ended/gone/gone"
printf '{"v":1,"session_id":"%s","engine":"agy","state":"done","state_at":%s,"written_at":%s,"claude":{"pid":4244,"start":779},"host":{"boot":"bbbbbbbb-0000-4000-8000-000000000533","distro":"Test"},"tmux":{"pane":"%%99"},"ended":null}\n' \
  "$gsid_old" "$bnow" "$bnow" >"$gk/fleet/$gsid_old.json"
printf '{"v":1,"session_id":"%s","engine":"agy","state":"working","state_at":%s,"written_at":%s,"claude":{"pid":4242,"start":%s},"host":{"boot":"bbbbbbbb-0000-4000-8000-000000000533","distro":"Test"},"tmux":{"pane":"%%99"},"ended":null}\n' \
  "$gsid_new" "$bnow" "$bnow" "$(cut -d' ' -f22 "$work/dproc/4242/stat")" >"$gk/fleet/$gsid_new.json"
gpass $((bnow + 170))
check "#561: respawned pane still reads gone while new session stays working" \
  "$(jq -r '[.state, .reason] | join("/")' "$gk/fleet/$gsid_old.json") $(jq -r .state "$gk/fleet/$gsid_new.json")" "ended/gone working"
rm -rf -- "${work:?}/gk"

# Failed user units (#963), each with its own last line.
fu() { doctor | grep 'failed units'; }
check "#963: no failed unit is ok" "$(fu)" "ok   failed units: no user unit has failed"
check "#963: a failed one is a warning with its name and its own last line; the briefing sync has its own check" \
  "$(DOC_FAILED=$'backup.service\nfleet-sync-briefing.service' DOC_SAID=$'[Errno 28] disk \e[31mfull' fu)" "warn failed units: backup.service (for 0 s: \"[Errno 28] disk full\")"
check "#963: one that printed nothing shows systemd's line" "$(DOC_FAILED=backup.timer fu)" "warn failed units: backup.timer (for 0 s: \"Failed with result 'exit-code'.\")"
printf -v login -- '-u %s:%s' aj hunter2 # made here: no login stands in this file
for said in "token ghp_abc" "fatal: https://aj:hunter2@example.org/x" "db password=hunter2" "Authorization: Basic x" "HF_TOKEN=hf_x" "db_pass=hunter2" "access_key: x" "private key: x" "with password hunter2" "curl $login x" "sent 0123456789abcdefghijABCDEFGHIJ-_01"; do
  check "#963: a line that may hold a secret is not shown ($said)" "$(DOC_FAILED=backup.service DOC_SAID=$said fu)" \
    "warn failed units: backup.service (for 0 s: its last line may hold a secret, so it is not shown)"
done
check "#963: many are all named" "$(DOC_FAILED=$'a.service\nb.service\nc.service\nd.service\ne.service\nf.service\ng.service' DOC_SAID=x fu | grep -o 'also .*')" "also f.service, g.service"
# One the system ships and D-Bus starts again when a program asks for it is no work left undone; what nothing starts is.
mkdir -p "$work/dbus"
printf '[D-BUS Service]\nName=org.x.Portal\nExec=/usr/libexec/portal\nSystemdService=portal.service\n' >"$work/dbus/org.x.Portal.service"
fud() { DOC_FAILED=$1 DOC_UNIT="FragmentPath=$2\nNames=${3:-$1}\n" DOC_SAID=x FLEET_DBUS_SERVICES="$work/none $work/dbus" fu; } # UNIT FILE [NAMES]
check "#963: a system unit D-Bus starts on demand is no failure, and the line says it was seen" "$(fud portal.service /usr/lib/systemd/user/portal.service)" \
  "ok   failed units: no user unit has failed, but for what D-Bus starts again when it is asked for: portal.service"
check "#963: also under the other name D-Bus knows it by" "$(fud gtk.service /usr/lib/systemd/user/gtk.service "gtk.service portal.service" | cut -d: -f1)" "ok   failed units"
check "#963: a unit of that name from the user's own folder still counts" "$(fud portal.service "$HOME/.config/systemd/user/portal.service")" "warn failed units: portal.service (for 0 s: \"x\")"
check "#963: so does a system unit that nothing starts again" "$(fud porta.service /usr/lib/systemd/user/porta.service)" "warn failed units: porta.service (for 0 s: \"x\")"
check "#963: and one whose file systemctl does not tell" "$(fud portal.service "")" "warn failed units: portal.service (for 0 s: \"x\")"
check "#963: beside a unit of the fleet's, that one alone is told" \
  "$(DOC_FAILED=$'fleet-tidy.service\nportal.service' DOC_UNIT='FragmentPath=/usr/lib/systemd/user/portal.service\nNames=portal.service\n' DOC_SAID=x FLEET_DBUS_SERVICES="$work/dbus" fu)" "warn failed units: fleet-tidy.service (for 0 s: \"x\")"
check "#963: a systemctl that does not answer is unknown, never ok" "$(DOC_FAILED="none answers" fu)" "warn failed units: unknown: systemctl --user did not answer"

# The timer's run tells the orchestrator of each new problem once (#1247); doctor_tell.py's own tests hold the
# rules, these the way from a check to his pane. Its pane runs under claude's name, as an alert goes nowhere else.
orch_was=$(cat "$FLEET_STATE/orchestrator.pane" 2>/dev/null)
printf '%s' '{"above":["idle"],"on_submit":"none"}' >"$work/tell.json"; : >"$work/tell.log"
tellp=$(t new-window -d -P -F '#{pane_id}' -t fleet: "exec -a claude $(command -v python3) -I $fake $work/tell.json $work/tell.log"); settle
printf '%s\n' "$tellp" >"$FLEET_STATE/orchestrator.pane"
rm -f -- "$FLEET_STATE/doctor-told.json" "$FLEET_STATE/doctor-put-off.json"
timed() { doc_prefs; DOC_PROC=/proc DOC_FAILED=${1:-} DOC_SAID="disk full" doc_run --json "${2:-$KLEPSYDRA_DIR/fleet-health.json}" >/dev/null 2>&1; rm -f -- "$KLEPSYDRA_DIR/prefs.json"; }
told() { grep -c '^SUBMIT ' "$work/tell.log"; }
last_told() { grep '^SUBMIT ' "$work/tell.log" | tail -1 | sed 's/^SUBMIT //; s/\\n/\n/g'; }
timed backup.service
check "#1247: the first run after an install tells nothing" "$(told)" "0"
timed backup.service
check "#1247: the second tells what still stands, in one message, with who can act and the command" \
  "$(told) $(last_told | grep 'failed units' | sed -E 's/for [0-9]+ (s|min)/for N/')" "1 - warning, failed units: backup.service (for N: \"disk full\"). For you: journalctl --user -n 20 -u backup.service"
check "#1247: a handoff reads it as the fleet's words, not AJ's" \
  "$(bash -c '. "$1/lib.sh"; [[ $2 =~ $FLEET_PROMPT_RE ]] && echo fleet || echo aj' _ "$here" "$(last_told)")" "fleet"
timed backup.service
check "#1247: the same again tells nothing" "$(told)" "1"
timed $'backup.service\nmail.service' "$work/health.json"; timed $'backup.service\nmail.service' "$work/health.json"
check "#1247: a report written elsewhere tells nothing and counts no run" "$(told) $(grep -c mail.service "$FLEET_STATE/doctor-told.json")" "1 0"
# He types, then no pane is his: nothing is lost, and what waits goes in one message.
state tell '{"above":["idle"],"input":"AJ typing","on_submit":"none"}'; settle
timed $'backup.service\nmail.service'; timed $'backup.service\nmail.service'
check "#1247: a message his pane cannot take is not counted as told" "$(told) $(jq -r '.[] | select(.about == "mail.service") | .told' "$FLEET_STATE/doctor-told.json")" "1 "
state tell '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle
rm -f -- "$FLEET_STATE/orchestrator.pane"
timed $'backup.service\nmail.service\nnews.service'
printf '%s\n' "$tellp" >"$FLEET_STATE/orchestrator.pane"
timed $'backup.service\nmail.service\nnews.service'
check "#1247: with him back, the next run sends all that waits, once" \
  "$(told) $(last_told | head -1) $(last_told | grep -c 'mail.service.*news.service')" "2 fleet-watch: the fleet doctor found 1 new problem: 1"
check "#1247: the log says when he was told, and why not before" \
  "$(jq -r 'select(.event == "fleet.doctor.told" or .event == "fleet.doctor.not_told") | "\(.event | sub("fleet.doctor."; "")) \(.result)"' "$FLEET_LOG" | paste -sd'|')" \
  "told sent|not_told not-pasted|not_told no-orchestrator-pane|told sent"
# More than a day is a failure, and its end is told.
jq --argjson at "$(( $(date +%s) - 90000 ))" 'map(if .about == "backup.service" then .since = $at else . end)' "$FLEET_STATE/doctor-told.json" >"$work/told.new" && mv -f -- "$work/told.new" "$FLEET_STATE/doctor-told.json"
timed $'backup.service\nmail.service'
check "#963: one that failed today is no failure beside it" \
  "$(jq -r '.checks[] | select(.check == "failed units") | "\(.status) \(.detail | split(" ")[0])"' "$KLEPSYDRA_DIR/fleet-health.json" | paste -sd'|')" "FAIL backup.service|warn mail.service"
timed backup.service
check "#963: a unit failed for over a day is a failure, and that is told anew" \
  "$(told) $(last_told | grep 'failed units')" "3 - failure, failed units: backup.service (for 25 h: \"disk full\"). For you: journalctl --user -n 20 -u backup.service"
# It leaves systemd's list while it runs again, and when the PC starts anew: neither is a success.
for _ in 1 2 3; do DOC_SHOW='ActiveState=activating\nLoadState=loaded\n' timed; done
check "#963: one that runs again has not recovered, however long it takes" \
  "$(told) $(jq -r '.checks[] | select(.check == "failed units") | "\(.status) \(.detail)"' "$KLEPSYDRA_DIR/fleet-health.json")" \
  "3 FAIL backup.service (for 25 h: it runs again now)"
DOC_SHOW='ActiveState=inactive\nLoadState=loaded\nTriggeredBy=backup.timer\nExecMainStartTimestampMonotonic=0\n' timed
check "#963: nor has one that has not run since the PC started" \
  "$(told) $(jq -r '.checks[] | select(.check == "failed units") | "\(.status) \(.detail)"' "$KLEPSYDRA_DIR/fleet-health.json")" \
  "3 FAIL backup.service (for 25 h: it has not run since this PC started)"
timed "none answers"; timed "none answers"; timed backup.service
check "#1247: a systemctl that does not answer is no end, and says so once" "$(told) $(last_told)" \
  "4 fleet-watch: the fleet doctor found 1 new problem:
- warning, failed units: unknown: systemctl --user did not answer. For you."
timed; timed
check "#1247: its end is one line, once" "$(told) $(last_told)" "5 fleet-watch: fleet doctor: no longer failing: failed units"
timed
check "#1247: and nothing after it" "$(told)" "5"
# Put off (#1223): quiet, still on the list, and a new subject of the same check shows.
day=$(date -d "$(date +%F) 12:00 3 days" +%F)
timed backup.service
check "#1223: a warning is put off until a day, with a reason" "$(bash "$here/doctor.sh" put-off 'failed units' "$day" 'after the talk')" "failed units: put off until $day: after the talk"
timed backup.service
check "#1223: its line then passes and says until when and why; nothing is told" \
  "$(told) $(jq -r '.checks[] | select(.check == "failed units") | "\(.status) \(.detail)"' "$KLEPSYDRA_DIR/fleet-health.json" | sed 's/for .*: "d/for N: "d/')" \
  "5 ok put off until $day (after the talk): backup.service (for N: \"disk full\")"
check "#1223: the log says it is put off, not that it recovered" \
  "$(jq -r 'select(.check == "failed units") | .event' "$FLEET_LOG" | tail -1)" "fleet.doctor.check_put_off"
timed $'backup.service\nmail.service'; timed $'backup.service\nmail.service'
check "#1223: another unit that fails is not covered by it" \
  "$(told) $(jq -r '.checks[] | select(.check == "failed units") | .status' "$KLEPSYDRA_DIR/fleet-health.json")" "6 warn"
# Over a day failed is a failure, which nothing puts off.
jq --argjson at "$(( $(date +%s) - 90000 ))" 'map(if .about == "backup.service" then .since = $at else . end)' "$FLEET_STATE/doctor-told.json" >"$work/told.new" && mv -f -- "$work/told.new" "$FLEET_STATE/doctor-told.json"
timed backup.service
check "#1223: a warning put off that becomes a failure shows" \
  "$(jq -r '.checks[] | select(.check == "failed units") | "\(.status) \(.detail)"' "$KLEPSYDRA_DIR/fleet-health.json")" "FAIL backup.service (for 25 h: \"disk full\")"
check "#1223: ended by hand" "$(bash "$here/doctor.sh" put-off --end 'failed units' | cut -d: -f1-2 | cut -d';' -f1) $(bash "$here/doctor.sh" put-off)" "failed units: no longer put off nothing is put off"
# The commands it names are the ones that end the trouble.
cp "$REGISTRY" "$work/reg.tell"
{ cat "$work/body"; printf '\n\n'; cat "$here/brief-tail.md"; } >"$FLEET_STATE/task-tell.src" 2>/dev/null
[[ -s $work/body ]] || { printf 'Do X.\n\n'; cat "$here/brief-tail.md"; } >"$FLEET_STATE/task-tell.src"
printf '%s\tteller\t%s\t%s\n' "$w" "$FLEET_STATE/task-tell.src" "$(sid_of w1)" >"$REGISTRY"
printf '%s\tfin\t%s\tsent\tall done\n%s\tfin2\t%s\tsent\tdone too\n%s\tlost\t%s\tnot-pasted\tgone\n' 1000 "$tellp" 1000 "$tellp" 1000 "$tellp" >"$work/reports.both"
grep -v lost "$work/reports.both" >"$DONE_REPORTS"
timed
do_of() { jq -r --arg c "$1" '[.[] | select(.check == $c and .gone == 0)][0].do' "$FLEET_STATE/doctor-told.json"; }
check "#1247: finished panes left open name the way to the reports and each close" "$(do_of 'done reports')" "fleet inbox --all, and once read fleet close fin; fleet close fin2"
cp "$work/reports.both" "$DONE_REPORTS"; timed
check "#1247: a report that never arrived names the inbox" "$(do_of 'done reports')" "fleet inbox"
refresh=$(do_of briefs)
check "#1247: a stale brief names its refresh, which takes the file" "$refresh" "fleet brief --refresh $(tilde "$FLEET_STATE/task-tell.src")"
bash "$here/brief.sh" --refresh "$FLEET_STATE/task-tell.src" >/dev/null 2>&1; timed
check "#1247: and which ends it" "$(jq -r '.checks[] | select(.check == "briefs") | .status' "$KLEPSYDRA_DIR/fleet-health.json")" "ok"
check "#1247: who can act is one of three words at every check" "$(grep -oE ' who=[a-z]+( |$)' "$here/doctor.sh" | tr -d ' ' | sort -u | paste -sd'|')" "who=nobody|who=orchestrator|who=user"
# What a line is about holds nothing that moves, and tells two troubles apart.
about_of() { jq -r --arg c "$1" '[.[] | select(.check == $c and .gone == 0) | .about] | join("|")' "$FLEET_STATE/doctor-told.json"; }
mkdir -p "$FLEET_STATE/tidy" "${FLEET_NEEDS_YOU%/*}"; echo '{' >"$FLEET_STATE/tidy/2026-12-01-054500.json"
mv "$work/active" "$work/active.away"
printf -- '- Answer yes or no: is the first right?\n- Answer yes or no: is the second?\n' >"$FLEET_NEEDS_YOU"
timed
check "#1247: the cleanup report is about what is wrong, not its counts" "$(about_of 'cleanup report')" "do not count|no report yet"
check "#1247: each line of the needs-you list by its own text" \
  "$(about_of 'needs-you list' | grep -cE '^[0-9a-f]{12}[|][0-9a-f]{12}$') $(about_of 'needs-you list' | tr '|' '\n' | sort -u | grep -c .)" "1 2"
check "#1247: a schedule with no timer is about that, not how many jobs wait" "$(about_of schedule)" "timer"
rm -rf -- "${FLEET_STATE:?}/tidy" "${FLEET_NEEDS_YOU:?}"; mv "$work/active.away" "$work/active"
# A pull request with no engine label (Athena, 12-29: hestia#110) is the orchestrator's to fix, and told once.
prs1='{"prs": [{"repo": "hestia", "slug": "ajbarea/hestia", "number": 110}]}'
labels() { DOC_PRS=$1 FLEET_PRS=1 PATH="$work/bin-behind:$PATH" timed; }
n=$(told); labels "$prs1"; labels "$prs1"; labels "$prs1"
check "#1247: a pull request with no engine label is told once, with its own command" \
  "$(grep '^SUBMIT ' "$work/tell.log" | tail -n +$((n + 1)) | sed 's/\\n/\n/g' | grep 'engine labels')" \
  "- warning, engine labels: 1 open PRs carry no engine:<x> label: hestia#110 (label each: gh pr edit N -R OWNER/REPO --add-label engine:<x>). For you: gh pr edit 110 -R ajbarea/hestia --add-label engine:<x> (<x>: agy, copilot, opus or sonnet, the one that wrote it)"
mv -f -- "$work/reg.tell" "$REGISTRY"
t kill-window -t "$tellp"
if [[ -n $orch_was ]]; then printf '%s\n' "$orch_was" >"$FLEET_STATE/orchestrator.pane"; else rm -f -- "$FLEET_STATE/orchestrator.pane"; fi
rm -f -- "$DONE_REPORTS" "$FLEET_STATE/task-tell.src" "$FLEET_STATE/doctor-told.json" "$KLEPSYDRA_DIR/fleet-health.json" "$work/reports.both"

echo "install"
inst=$work/inst
mkdir -p "$inst/state" "$inst/claude"
printf 'old copy\n' >"$inst/state/launch.sh"
printf 'old hook\n' >"$inst/claude/klepsydra-fleet.sh"
ln -s "$here/agora.py" "$inst/state/agora.py"
ln -s "$here/digest.py" "$inst/state/digest.py"
for v in TRACEPARENT FLEET_RUN_ID CLAUDECODE KLEPSYDRA_AGENT KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS KLEPSYDRA_HEADLESS KERYX_VOICE; do t set-environment -g "$v" x; done
PATH="$HOME/.claude/rm-guard/test:$PATH:/usr/bin" FLEET_STATE="$inst/state" FLEET_UNITS="$inst/units" FLEET_BIN="$inst/bin" FLEET_HOOK_DIR="$inst/claude" \
  bash "$here/install.sh" --force >/dev/null 2>&1
check "#884: install takes a trace and an agent's names out of a running server's environment" \
  "$(t show-environment -g 2>/dev/null | grep -cE '^(TRACEPARENT|FLEET_RUN_ID|CLAUDECODE|KLEPSYDRA_(AGENT|SESSION|SUCCEEDS|HEADLESS)|KERYX_VOICE)=')" "0"
# A home with three Nodes: the newest has no claude, so its services stay on the one before.
nh=$inst/nh nv=.nvm/versions/node
mkdir -p "$nh/$nv"/{v24.2.0,v24.10.0,v24.11.0,v26.0.0}/bin "$nh/.local/bin"
for v in v24.2.0 v24.10.0 v24.11.0 v26.0.0; do printf '#!/bin/sh\n' >"$nh/$nv/$v/bin/node"; chmod +x "$nh/$nv/$v/bin/node"; done
touch "$nh/$nv/v24.2.0/bin/claude" "$nh/$nv/v24.10.0/bin/claude"
svc() { HOME=$nh TMPDIR=/tmp services_path "$1"; }
check "#1021: a service's PATH: no session's, plugin's or temp folder, no repeat, the newest Node that has claude" \
  "$(svc "$nh/.claude/rm-guard/a:$nh/$nv/v24.2.0/bin:/usr/bin:$nh/.claude-rit/plugins/cache/t/bin:/tmp/x:rel::$nh/w/.venv/bin:$nh/$nv/v24.10.0/bin:$nh/.local/bin/:/usr/bin:/mnt/c/Program Files/Git/cmd")" \
  "$nh/$nv/v24.10.0/bin:/usr/bin:$nh/.local/bin:/mnt/c/Program Files/Git/cmd"
check "#1021: one already clean stays as it is, and a Node with no claude moves to the newest of its major" \
  "$(svc "$nh/$nv/v24.10.0/bin:/usr/bin") $(rm -f -- "${nh:?}/$nv/v24.2.0/bin/claude"; svc "$nh/$nv/v24.2.0/bin")" "$nh/$nv/v24.10.0/bin:/usr/bin $nh/$nv/v24.11.0/bin"
check "#1021 review 2: a bin folder deeper under ~/.claude is a plugin's, a guard's or a worktree's, and goes; every last slash goes" \
  "$(svc "$nh/.claude/plugins/cache/techne/keryx/0.13.0/bin:$nh/.claude/rm-guard/bin:$nh/.claude/worktrees/w/bin:$nh/.claude-rit/local/x/bin:/usr/bin//")" "/usr/bin"
check "#1021 review: a program's own folder under ~/.claude stays; a worktree's, node_modules/.bin and / go" \
  "$(svc "$nh/.claude/local:$nh/.claude-tools/bin:$nh/r/.claude/worktrees/w/bin:$nh/r/node_modules/.bin:/:/bin")" "$nh/.claude/local:$nh/.claude-tools/bin:/bin"
touch "$nh/$nv/v24.10.0/bin/copilot"
check "#1021 review: a Node with copilot stays when no newer one has it; one uninstalled becomes the newest with claude, else the newest" \
  "$(svc "$nh/$nv/v24.10.0/bin") $(svc "$nh/$nv/v24.1.0/bin") $(svc "$nh/$nv/v26.9.0/bin")" "$nh/$nv/v24.10.0/bin $nh/$nv/v24.10.0/bin $nh/$nv/v26.0.0/bin"
check "#1021: every installed service has the cleaned PATH" \
  "$(grep -hoE '^Environment="PATH=[^"]*"' "$inst/units"/*.service | sort -u)" "Environment=\"PATH=$(services_path "$PATH")\""
rm -rf -- "${nh:?}"
check "#531: the CI watch unit carries the briefing folder, so its needs-you line lands there" \
  "$(grep -c "\"FLEET_BRIEFING=$FLEET_BRIEFING\"" "$inst/units/fleet-ci-watch.service")" "1"
check "#988: what an organization sends a second folder is watched, beside the first folder's settings, and starts the sync" \
  "$(sed -n "s|^PathChanged=||p; s|^Unit=|Unit |p" "$inst/units/fleet-accounts-sync.path" | tr '\n' ' ')" \
  "$HOME/.claude/settings.json $HOME/.claude/plugins/installed_plugins.json $HOME/.claude/plugins/known_marketplaces.json $(for d in $FLEET_ACCOUNTS; do [[ $d == "$FLEET_DEFAULT_CONFIG" ]] || printf '%s ' "$d/remote-settings.json"; done)Unit fleet-accounts-sync.service "
# The service's own command, run on a stand-in for the script: what ran, then whether the service failed.
sync_runs() { # ACCOUNTS-RC HEADLESS-RC
  local cmd rc ran=$work/sync-ran  # not in $inst: the dry-run case lists what that holds
  mkdir -p "$ran"; rm -f -- "${ran:?}/log"
  # shellcheck disable=SC2016  # the stand-in expands them
  printf 'echo "sync $*" >>"%s"\n[[ ${1-} == --headless ]] && exit %s\nexit %s\n' "$ran/log" "$2" "$1" >"$ran/accounts-sync.sh"
  cmd=$(sed -n 's/^ExecStart=//p' "$inst/units/fleet-accounts-sync.service")
  bash -c "${cmd//"$inst/state"/"$ran"}"; rc=$?
  echo "$(paste -sd, "$ran/log") $((rc != 0))"
}
check "#1255: the service that syncs the second folder syncs the headless one too; a failure of either is told, and does not stop the other" \
  "$(sync_runs 0 0)|$(sync_runs 1 0)|$(sync_runs 0 1)|$(sync_runs 1 1)" "sync ,sync --headless 0|sync ,sync --headless 1|sync ,sync --headless 1|sync ,sync --headless 1"
check "#1255: every service that runs the sync or the doctor looks at the headless folder this install knows, not at the default one" \
  "$(grep -ho '"FLEET_HEADLESS_CONFIG=[^"]*"' "$inst/units"/fleet-{accounts-sync,doctor,resume-at-reset}.service | uniq -c | xargs)" \
  "3 FLEET_HEADLESS_CONFIG=$FLEET_HEADLESS_CONFIG"
check "the timed doctor looks for the engines' hooks where the install put them" \
  "$(grep -oE '"(GEMINI|COPILOT|FLEET_COPILOT)_[^"]*"' "$inst/units/fleet-doctor.service" | paste -sd' ')" \
  "\"GEMINI_CONFIG_DIR=$GEMINI_CONFIG_DIR\" \"FLEET_COPILOT_HOOKS=$FLEET_COPILOT_HOOKS\""
check "#326: a retired script's link is removed (agora.py, digest.py)" "$(for r in agora.py digest.py; do [[ -L $inst/state/$r ]] && echo "kept $r"; done)" ""
printf 'mine\n' >"$inst/state/agora.py"
FLEET_STATE="$inst/state" FLEET_UNITS="$inst/units" FLEET_BIN="$inst/bin" FLEET_HOOK_DIR="$inst/claude" \
  bash "$here/install.sh" --force >/dev/null 2>&1
check "#326: a file of that name that is no link stays" "$(cat "$inst/state/agora.py")" "mine"
rm -f -- "${inst:?}/state/agora.py"
check "#244: the hooks, status line, launcher, tmux conf, wrap-up and cast are copied in, each matching the checkout" \
  "$(for c in "${HOOK_COPIES[@]}"; do cmp -s "${here%/fleet}/${c%% *}" "$inst/claude/${c#* }" && [[ ! -L $inst/claude/${c#* } ]] && echo same; done | wc -l)" "${#HOOK_COPIES[@]}"
check "#244: the scripts are executable, the cast is not, and no temp file is left" \
  "$(stat -c %a "$inst/claude/klepsydra-fleet.sh" "$inst/claude/klepsydra-cast.json" | tr '\n' ' ')$(find "$inst/claude" -name '*.new.*' | wc -l)" "755 644 0"
check "#244: the hook copy it replaced is archived" "$(cat "$inst/state/archive/fleet-scripts-$(date +%Y%m%d)/claude/klepsydra-fleet.sh".*)" "old hook"
hinst() { FLEET_STATE="$inst/state" FLEET_HOOK_DIR="$inst/claude" bash "$here/install.sh" --hooks --force >/dev/null 2>&1; echo $?; }
printf 'a second local edit\n' >"$inst/claude/klepsydra-fleet.sh"; sleep 1
check "#244 review: a second install the same day keeps both archived copies" \
  "$(hinst) $(cat "$inst/state/archive/fleet-scripts-$(date +%Y%m%d)/claude/klepsydra-fleet.sh".* | sort | tr '\n' '|')" "0 a second local edit|old hook|"
printf 'the old hook\n' >"$inst/claude/klepsydra-fleet.sh"
# A disk that fills mid-copy: the hook (over 12 KiB) is cut short in its temp file.
check "#244 review 2: a copy cut short leaves the old one whole, and the install fails" \
  "$( (ulimit -f 12; FLEET_LOG="$work/instlog/short.log" hinst) ) $(cat "$inst/claude/klepsydra-fleet.sh") $(find "$inst/claude" -name '*.new.*' | wc -l) $(grep -c 'klepsydra-fleet.sh' <(jq -r 'select(.message | startswith("a copy was not installed")) | .file' "$work/instlog/short.log"))" \
  "1 the old hook 0 1"
chmod a-w "$inst/claude"
check "#244 review 2: a full install with a copy it cannot write fails too" \
  "$(FLEET_STATE="$inst/state" FLEET_UNITS="$inst/units" FLEET_BIN="$inst/bin" FLEET_HOOK_DIR="$inst/claude" bash "$here/install.sh" --force >/dev/null 2>&1; echo $?) $(cat "$inst/claude/klepsydra-fleet.sh")" "1 the old hook"
chmod u+w "$inst/claude"; rm -f "$inst/claude/klepsydra-tmux.conf"; mkdir "$inst/claude/klepsydra-tmux.conf"
check "#244 review: a folder where a copy goes is left alone, said so, and the install fails" \
  "$(FLEET_LOG="$work/instlog/dir.log" hinst) $(find "$inst/claude/klepsydra-tmux.conf" -mindepth 1 | wc -l) $(grep -c "is not a file" "$work/instlog/dir.log")" "1 0 1"
rmdir "$inst/claude/klepsydra-tmux.conf"
check "#244: --hooks installs only the copies: no scripts, units or command" \
  "$(FLEET_STATE="$inst/h" FLEET_UNITS="$inst/hu" FLEET_BIN="$inst/hb" FLEET_HOOK_DIR="$inst/hc" bash "$here/install.sh" --hooks --force >/dev/null 2>&1; echo $?) $(find "$inst/hc" -type f | wc -l) $(find "$inst" -mindepth 1 -maxdepth 1 \( -name hu -o -name hb \) | wc -l) $(find "$inst/h" -mindepth 1 -not -path "$inst/h/log*" 2>/dev/null | wc -l)" "0 ${#HOOK_COPIES[@]} 0 0"
rm -rf -- "${inst:?}/hc" "${inst:?}/h"
check "#244: the wrap-up skill lands in its skill folder" "$(cmp -s "${here%/fleet}/hooks/klepsydra-wrapup.md" "$inst/claude/skills/klepsydra-wrapup/SKILL.md" && echo same)" "same"
hinst >/dev/null # the tmux conf the folder case removed comes back first

# The browser hook: registered by a full install once the script's copy
# is this checkout's, replacing an older entry, in a linked 0600 settings file.
binst() { FLEET_DEFAULT_CONFIG="$inst/cfg" FLEET_STATE="$inst/state" FLEET_UNITS="$inst/units" FLEET_BIN="$inst/bin" FLEET_HOOK_DIR="$inst/claude" \
  FLEET_LOG="$work/instlog/browser.log" bash "$here/install.sh" --force --no-cutover >/dev/null 2>&1; echo $?; }
bhooks() { jq -c '[.hooks.PreToolUse[] | [.matcher, (.hooks | map(.command))]]' "$inst/cfg/settings.json"; }
mkdir -p "$inst/cfg" "$inst/dotfiles"
check "#533: no settings file: none is made" "$(binst) $([[ -e $inst/cfg/settings.json ]] && echo made)" "0 "
printf '%s\n' '{"model":"opus","hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"guard.sh"}]},
  {"matcher":"mcp__.*playwright.*|browser_.*","hooks":[{"type":"command","command":"~/.claude/klepsydra-browser.sh --pre-tool"}]}],
  "SubagentStart":[{"hooks":[{"type":"command","command":"bash /x/state/agent-card.sh"}]}],
  "SessionEnd":[{"hooks":[{"type":"command","command":"~/.claude/klepsydra-browser.sh","timeout":5}]}]}}' >"$inst/dotfiles/settings.json"
chmod 600 "$inst/dotfiles/settings.json"; ln -s "$inst/dotfiles/settings.json" "$inst/cfg/settings.json"
check "#533 / #444: the old blocking entry is replaced by README's where it stood, other hooks kept, the orchestrator's added last" "$(binst) $(bhooks)" \
  '0 [["Bash",["guard.sh"]],["mcp__.*playwright.*__browser_.*",["~/.claude/klepsydra-browser.sh --pre-tool || true"]],["CronCreate|Agent|Edit|Write|MultiEdit|NotebookEdit",["~/.claude/klepsydra-orchestrator.sh"]],["Bash",["~/.claude/klepsydra-orchestrator.sh --git"]]]'
check "#781: the Bash entry runs for git alone, and a subagent's start has one" \
  "$(jq -c '[(.hooks.PreToolUse[].hooks[] | select(.command | endswith("--git")) | .if), (.hooks.SubagentStart[].hooks[].command | select(test("orchestrator")))]' "$inst/cfg/settings.json")" '["Bash(git *)","~/.claude/klepsydra-orchestrator.sh"]'
check "#444: and the orchestrator's PreCompact and Stop entries" "$(jq -c '[.hooks.PreCompact, .hooks.Stop | map(.hooks | map(.command))]' "$inst/cfg/settings.json")" '[[["~/.claude/klepsydra-orchestrator.sh"]],[["~/.claude/klepsydra-orchestrator.sh"],["~/.claude/klepsydra-browser.sh --stop || true"]]]'
check "#1011: the agent card's hook at both start events, once each, in place of one set up by hand" "$(jq -c '[.hooks.SessionStart, .hooks.SubagentStart | [.[].hooks[].command | select(test("agent-card"))]]' "$inst/cfg/settings.json")" '[["~/.claude/klepsydra-agent-card.sh"],["~/.claude/klepsydra-agent-card.sh"]]'
check "#533: a linked settings file stays a link, its file 0600, no temp file left, the rest kept" \
  "$([[ -L $inst/cfg/settings.json ]] && echo link) $(stat -c %a "$inst/dotfiles/settings.json") $(find "$inst/dotfiles" -name 'settings.json.*' | wc -l) $(jq -c '[.model, (.hooks.SessionEnd | length)]' "$inst/cfg/settings.json")" \
  'link 600 0 ["opus",1]'
check "#533: the entry matches README's block" "$(jq -c '.hooks.PreToolUse[] | select(.matcher | startswith("mcp__"))' "$inst/cfg/settings.json")" \
  "$(sed -n '/^<!-- browser-settings:start -->$/,/^<!-- browser-settings:end -->$/p' "${here%/fleet}/README.md" | grep -v -e '^<!--' -e '^```' | jq -c '.hooks.PreToolUse[0]')"
check "#1273: and so does the Stop entry" "$(jq -c '.hooks.Stop[] | select(.hooks[0].command | test("browser"))' "$inst/cfg/settings.json")" \
  "$(sed -n '/^<!-- browser-settings:start -->$/,/^<!-- browser-settings:end -->$/p' "${here%/fleet}/README.md" | grep -v -e '^<!--' -e '^```' | jq -c '.hooks.Stop[0]')"
touch -d @1 "$inst/dotfiles/settings.json"
check "#533: a second install leaves it as it is" "$(binst) $(stat -c %Y "$inst/dotfiles/settings.json")" "0 1"
printf 'an older script\n' >"$inst/claude/klepsydra-browser.sh"; chmod a-w "$inst/claude/klepsydra-browser.sh"; chmod a-w "$inst/claude"
printf '%s\n' '{"hooks":{"PreToolUse":[]}}' >"$inst/dotfiles/settings.json"
check "#533: the script's copy failed: neither entry, the install fails, said so for each" \
  "$(binst) $(jq -c '[(.hooks.PreToolUse, .hooks.Stop // [])[] | select(any(.hooks[]; .command | test("klepsydra-browser")))]' "$inst/dotfiles/settings.json") $(grep -c "its hook is not registered" "$work/instlog/browser.log")" "1 [] 2"
chmod u+w "$inst/claude" "$inst/claude/klepsydra-browser.sh"
printf 'not json\n' >"$inst/dotfiles/settings.json"
check "#533: settings that do not parse are left alone and the install fails" "$(binst) $(cat "$inst/dotfiles/settings.json")" "1 not json"
: >"$inst/dotfiles/settings.json"
check "#533: an empty settings file is left alone and the install fails" "$(binst) $(wc -c <"$inst/dotfiles/settings.json")" "1 0"
rm -rf -- "${inst:?}/cfg" "${inst:?}/dotfiles"
before=$(find "$inst/state/archive" -type f | wc -l)
check "#244 nit: an install with nothing changed copies and archives nothing" \
  "$(FLEET_LOG="$work/instlog/same.log" hinst) $(( $(find "$inst/state/archive" -type f | wc -l) - before )) $(cat "$work/instlog/same.log" 2>/dev/null | grep -c 'installed a copy')" "0 0 0"
mkdir -p "$work/dryfail" && cp -R "$here" "$work/dryfail/fleet"
check "#244 nit: a dry run that meets an error writes no log, and says it on stderr" \
  "$(FLEET_STATE="$inst/dl" FLEET_HOOK_DIR="$inst/dc" bash "$work/dryfail/fleet/install.sh" --dry-run --hooks --force 2>&1 >/dev/null | grep -c "ERROR a copy's source is missing") sources missing, $(find "$inst/dl" "$inst/dc" -mindepth 1 2>/dev/null | wc -l) files written" "$(printf '%s\n' "${HOOK_COPIES[@]}" | grep -vc '^fleet/') sources missing, 0 files written" # the copy has fleet/ alone, so its own files are there
rm -rf -- "${work:?}/dryfail" "${inst:?}/dl" "${inst:?}/dc"
check "each script is linked from the checkout" "$(readlink "$inst/state/resume-at-reset.sh")" "$here/resume-at-reset.sh"
check "#317: brief-tail.md is linked into the state folder too" "$(readlink "$inst/state/brief-tail.md")" "$here/brief-tail.md"
check "the copy a link replaced is archived" "$(cat "$inst/state/archive/fleet-scripts-$(date +%Y%m%d)/launch.sh")" "old copy"
check "the fleet command is linked" "$(readlink "$inst/bin/fleet")" "$here/fleet"
check "the resume service is a unit that restarts and comes back at boot" \
  "$(grep -E '^(ExecStart|Restart|WantedBy)=' "$inst/units/fleet-resume-at-reset.service" | tr '\n' '|')" \
  "ExecStart=/usr/bin/bash $inst/state/resume-at-reset.sh|Restart=always|WantedBy=default.target|"
check "the memfrag timer too" "$(grep -c 'OnCalendar=\*:0/30' "$inst/units/fleet-memfrag-log.timer")" "1"
check "#208: the doctor timer runs every 5 min into the data folder, and a failing check is no failed run" \
  "$(grep -c 'OnUnitActiveSec=5min' "$inst/units/fleet-doctor.timer") $(grep -E '^(ExecStart|SuccessExitStatus)=' "$inst/units/fleet-doctor.service" | tr '\n' '|')" \
  "1 SuccessExitStatus=1|ExecStart=/usr/bin/bash $inst/state/doctor.sh --json \"$KLEPSYDRA_DIR/fleet-health.json\"|"
check "#621: the cleanup timer saves one report a day, moves nothing, and gives it the state and briefing folders" \
  "$(grep -E '^(OnCalendar|Persistent)=' "$inst/units/fleet-tidy.timer" | paste -sd'|') $(grep -E '^(ExecStart|SuccessExitStatus|StandardOutput)=' "$inst/units/fleet-tidy.service" | paste -sd'|') $(grep -c "\"FLEET_STATE=$inst/state\" \"FLEET_BRIEFING=$FLEET_BRIEFING\"" "$inst/units/fleet-tidy.service") $(readlink "$inst/state/tidy.py")" \
  "OnCalendar=*-*-* 05:45|Persistent=true SuccessExitStatus=1|StandardOutput=null|ExecStart=/usr/bin/python3 -I $inst/state/tidy.py report --save 1 $here/tidy.py"
check "#208 review 1: and what it prints stays out of the journal" "$(grep -c '^StandardOutput=null$' "$inst/units/fleet-doctor.service")" "1"
# On WSL both the doctor's unit and the watchdog's get the distro's name.
# In a folder of its own: the dry-run case below lists what $inst holds.
iw=$work/inst-wsl
WSL_DISTRO_NAME=Test FLEET_STATE="$iw/s" FLEET_UNITS="$iw/u" FLEET_BIN="$iw/b" FLEET_HOOK_DIR="$iw/c" bash "$here/install.sh" --force >/dev/null 2>&1
check "#292 review 4 / #533 / #661: an install on WSL passes WSL_DISTRO_NAME to the doctor's, the watchdog's, the resume pass's and the keepalive's units" \
  "$(grep -c '^Environment=.*"WSL_DISTRO_NAME=Test"' "$iw/u/fleet-doctor.service" "$iw/u/fleet-tmux-watch.service" "$iw/u/fleet-resume-at-reset.service" "$iw/u/fleet-keepalive.service" "$iw/u/fleet-schedule.service" | cut -d: -f2 | paste -sd' ')" "1 1 1 1 1"
FLEET_STATE="$inst/s2" FLEET_UNITS="$inst/u2" FLEET_BIN="$inst/b2" FLEET_HOOK_DIR="$inst/c2" bash "$here/install.sh" --dry-run --force >"$work/dry" 2>/dev/null
check "a dry run says what it would do and changes nothing" "$(grep -c '^would' "$work/dry" | sed 's/^[1-9][0-9]*$/some/') $(find "$inst" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | tr '\n' ' ')" "some bin claude state units "
# What an install puts in place is recorded for the wall's What's new (#950); a dry run and
# a failed install are not. In folders of their own: the dry-run case above lists what $inst holds.
wn=$work/inst-whatsnew
mkdir -p "$wn"; : >"$wn/no-folder"
wninst() { KLEPSYDRA_DIR="$wn/$1" FLEET_STATE="$wn/s" FLEET_UNITS="$wn/u" FLEET_BIN="$wn/b" FLEET_HOOK_DIR="$2" FLEET_LOG="$wn/log" \
  bash "$here/install.sh" --force --no-cutover "${@:3}" >/dev/null 2>&1; echo "rc=$?"; }
wntip=$(git -C "$here" rev-parse -q --verify 'origin/main^{commit}' || echo HEAD)
check "#950: an install records the commit of main it put in place, and when" \
  "$(wninst app "$wn/c") $(jq -r '.fleet | "\(.commit) \(.installed_at - now | fabs < 300) \(.previous)"' "$wn/app/installed.json")" \
  "rc=0 $(git -C "$here" merge-base HEAD "$wntip") true null"
check "#950: a dry run records nothing" "$(wninst dry "$wn/c" --dry-run) $(find "$wn/dry" 2>/dev/null | wc -l)" "rc=0 0"
check "#950: nor does an install that failed" "$(wninst bad "$wn/no-folder") $(find "$wn/bad" -name installed.json 2>/dev/null | wc -l)" "rc=1 0"
# The fleet's slice and the workers' inside it, sized from MemTotal (the
# fixture's 9948 MiB) less the 1536 MiB margin, and that less the orchestrator's
# peak for the workers; MemoryMax only.
mkdir -p "$inst/sl"; printf '811\n' >"$inst/sl/orchestrator.mem"
slice_inst() { FLEET_STATE="$inst/sl" FLEET_UNITS="$inst/slu" FLEET_BIN="$inst/slb" FLEET_HOOK_DIR="$inst/slc" FLEET_LOG="$inst/sl.log" \
  bash "$here/install.sh" --force --no-cutover >/dev/null 2>&1; echo "rc=$?"; }
check "#353: install writes both slices, sized from MemTotal, the margin and the orchestrator's peak" \
  "$(slice_inst) $(grep -h '^Memory' "$inst/slu/fleet.slice" "$inst/slu/fleet-workers.slice" | paste -sd' ')" \
  "rc=0 MemoryAccounting=yes MemoryMax=8412M MemoryAccounting=yes MemoryMax=7601M"
check "#353: and logs the sizes" "$(jq -r 'select(.message == "memory slices sized") | "\(.fleet_mb) \(.workers_mb) \(.orchestrator_mb) \(.margin_mb)"' "$inst/sl.log")" "8412 7601 811 1536"
touch -d @1794400000 "$inst/slu/fleet.slice"
check "#353 review 2: an install that changes no unit leaves its time" \
  "$(slice_inst) $(stat -c %Y "$inst/slu/fleet.slice")" "rc=0 1794400000"
# Doctor dates the slices by the unit's birth, so a resize must rewrite it in place.
ino=$(stat -c %i "$inst/slu/fleet.slice")
printf 'MemTotal:       12000000 kB\n' >"$work/meminfo-big"
check "#353 review 5: a resize rewrites the unit in place (same file, new cap: doctor keeps its first date)" \
  "$(FLEET_MEMINFO="$work/meminfo-big" slice_inst) $(stat -c %i "$inst/slu/fleet.slice") $(grep '^MemoryMax=' "$inst/slu/fleet.slice")" "rc=0 $ino MemoryMax=10182M"
printf 'MemTotal:       1572864 kB\n' >"$work/meminfo-small"
check "#353: a machine too small for the orchestrator's peak fails the install, saying so" \
  "$(FLEET_MEMINFO="$work/meminfo-small" slice_inst) $(jq -r 'select(.level == "ERROR") | .message' "$inst/sl.log" | grep -c '^memory slices not sized')" "rc=1 1"
cat >"$work/sc-live" <<'EOF'
#!/usr/bin/env bash
# systemctl with the resume service running: logs each call.
printf '%s\n' "$*" >>"$SC_CALLS"
[[ $* == *"is-active --quiet fleet-resume-at-reset.service"* ]] && exit 0
[[ $* == *"show -p Transient"* ]] && { echo no; exit 0; }
exit 0
EOF
chmod +x "$work/sc-live"
inst2() { FLEET_STATE="$inst/state" FLEET_UNITS="$inst/units" FLEET_BIN="$inst/bin" FLEET_HOOK_DIR="$inst/claude" FLEET_SYSTEMCTL="$work/sc-live" SC_CALLS="$work/sc.calls" \
  FLEET_LOG="$work/instlog/cut.log" bash "$here/install.sh" --force "$@" 2>/dev/null; echo "rc=$?"; }
: >"$work/sc.calls"
out=$(inst2)
check "#263: an install onto a running fleet cuts over, so the new scripts run" \
  "$(grep -c 'enable --now fleet-resume-at-reset.service' "$work/sc.calls") $(grep -c 'install cuts the running fleet over' "$work/instlog/cut.log")" "1 1"
check "#263: and a cut-over that cannot confirm the service's start fails the install, saying so" "$(tail -1 <<<"$out")" "rc=1"
: >"$work/sc.calls"
check "#263: --no-cutover installs only" "$(inst2 --no-cutover | tail -1) $(grep -c 'enable --now' "$work/sc.calls")" "rc=0 0"

repo=$work/repo
git init -q "$repo" && cp -R "$here" "$repo/fleet"
for c in "${HOOK_COPIES[@]}"; do mkdir -p "$(dirname "$repo/${c%% *}")"; cp "${here%/fleet}/${c%% *}" "$repo/${c%% *}"; done
git -C "$repo" add -A && git -C "$repo" -c user.name=t -c user.email=t@t commit -qm x
git -C "$repo" worktree add -q "$work/wt" 2>/dev/null
guard() { FLEET_STATE="$inst/g" FLEET_UNITS="$inst/gu" FLEET_BIN="$inst/gb" bash "$1/fleet/install.sh" --dry-run >/dev/null 2>&1; echo $?; }
check "the main checkout installs (10-29: from fleet/ git named its common dir relatively, so main read as a worktree)" "$(guard "$repo")" "0"
check "a worktree is refused" "$(guard "$work/wt")" "2"
mkdir -p "$work/onlyfleet" && cp -R "$here" "$work/onlyfleet/fleet"
check "#244 review: a copy missing from the checkout fails the doctor, never an ok over nothing" \
  "$(bash "$work/onlyfleet/fleet/doctor.sh" 2>/dev/null | grep -c "^FAIL installed copies: missing from $(tilde "$work/onlyfleet"): hooks/klepsydra-fleet.sh ")" "1"

echo "cut-over"
export SC="$work/sc" FLEET_LOG
mkdir -p "$SC"
cat >"$work/bin/systemctl" <<'SC'
#!/usr/bin/env bash
# A user systemd: each unit's state is a file under $SC. Like systemd, it will
# not enable a unit file while a transient unit of that name exists.
shift
cmd=$1
shift
case $cmd in
  show) u=${*: -1}; [[ -e $SC/$u.transient ]] && echo yes || echo no ;;
  stop) rm -f -- "${SC:?}/${1:?}.transient" "${SC:?}/${1:?}.active" ;;
  daemon-reload) : ;;
  enable)
    [[ $1 == --now ]] && shift
    if [[ -e $SC/$1.transient ]]; then echo "Failed to enable unit: Unit $1 is transient or generated." >&2; exit 1; fi
    touch "$SC/$1.enabled" "$SC/$1.active"
    if [[ $1 == fleet-resume-at-reset.service && -z ${SC_SILENT:-} ]]; then
      jq -nc --arg ts "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" '{ts: $ts, level: "INFO", target: "fleet::resume", message: "resume service started"}' >>"$FLEET_LOG"
    fi
    ;;
  is-enabled) [[ -e $SC/$1.enabled ]] && echo enabled || echo disabled ;;
  is-active) [[ $1 == --quiet ]] && shift && { [[ -e $SC/$1.active ]]; exit; }; [[ -e $SC/$1.active ]] && echo active || echo inactive ;;
  restart)
    touch "$SC/$1.active" "$SC/$1.restarted"
    [[ $1 == fleet-resume-at-reset.service ]] && jq -nc --arg ts "$(date -u +%Y-%m-%dT%H:%M:%S.000Z)" '{ts: $ts, level: "INFO", target: "fleet::resume", message: "resume service started"}' >>"$FLEET_LOG"
    ;;
esac
SC
chmod +x "$work/bin/systemctl"
cutover() { FLEET_SYSTEMCTL="$work/bin/systemctl" FLEET_UNITS="$work/units" FLEET_CUTOVER_WAIT=2 bash "$here/cutover.sh" 2>/dev/null; }
touch "$SC/fleet-resume-at-reset.service.transient" "$SC/fleet-resume-at-reset.service.active" \
  "$SC/fleet-memfrag-log.timer.transient" "$SC/fleet-memfrag-log.service.transient"
check "the stand-in refuses enable over a transient unit, as systemd does (10-29 review)" \
  "$("$work/bin/systemctl" --user enable fleet-resume-at-reset.service 2>&1 | tr -d '\n'; echo " rc=${PIPESTATUS[0]}")" \
  "Failed to enable unit: Unit fleet-resume-at-reset.service is transient or generated. rc=1"
out=$(cutover); code=$?
check "the cut-over stops each transient unit, then enables and starts the installed one" "$out
rc=$code" "ok   fleet-resume-at-reset.service: enabled and active
ok   fleet-memfrag-log.timer: enabled and active
ok   fleet-accounts-sync.path: enabled and active
ok   fleet-accounts-sync.timer: enabled and active
ok   fleet-sync-briefing.timer: enabled and active
ok   fleet-ci-watch.service: enabled and active
ok   fleet-watch.service: enabled and active
ok   fleet-doctor.timer: enabled and active
ok   fleet-tmux-watch.timer: enabled and active
ok   fleet-keepalive.timer: enabled and active
ok   fleet-schedule.timer: enabled and active
ok   fleet-tidy.timer: enabled and active
ok   the resume service logged its start
rc=0"
check "no transient unit is left" "$(find "$SC" -name '*.transient' | wc -l)" "0"
check "a first cut-over restarts nothing it just started" "$(find "$SC" -name '*.restarted' | wc -l)" "0"
out=$(SC_SILENT=1 cutover); code=$?
check "10-29: a second cut-over (after a pull) restarts the running installed services, and the resume service logs its start" \
  "$code $(find "$SC" -name '*.restarted' -printf '%f\n' | sort | tr '\n' ' ')" "0 fleet-ci-watch.service.restarted fleet-resume-at-reset.service.restarted fleet-watch.service.restarted "
check "each stop is logged" "$(jq -r 'select(.message | startswith("transient unit stopped")) | .unit' "$FLEET_LOG" | sort | tr '\n' ' ')" \
  "fleet-memfrag-log.service fleet-memfrag-log.timer fleet-resume-at-reset.service "
rm -f -- "${SC:?}"/*
touch "$SC/fleet-resume-at-reset.service.transient"
out=$(SC_SILENT=1 cutover); code=$?
check "a resume service that never logs its start fails the cut-over" "$code $(tail -1 <<<"$out")" "1 FAIL the resume service did not log its start"
check "install writes the units but never enables them over a transient one" \
  "$(grep -c -- '--user enable' "$here/install.sh") $(grep -c -- '--user daemon-reload' "$here/install.sh")" "0 1"

echo "two accounts: picking one"
login a; login b
reading a Personal 40 1000; reading b RIT 10 2000
now=$(date +%s)
check "#175: the first folder with room wins over one with more room" "$(best_account "$now")" "$work/cfg-a"
check "Heph's order starts from the other end" "$(FLEET_ACCOUNTS=$FLEET_HEPH_ACCOUNTS best_account "$now")" "$work/cfg-b"
reading a Personal 95 1000
check "the first folder out of room gives way to the next with room" "$(best_account "$now")" "$work/cfg-b"
reading b RIT 95 2000
jq -n --argjson r "$((now + 3600))" '{label: "RIT", windows: {five_hour: {used_percentage: 95, resets_at: $r}, seven_day: {used_percentage: 20, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/a/s.json"
check "with none in room, a five-hour tie goes to the weekly window (a Team seat has none)" "$(best_account "$now")" "$work/cfg-b"
reading a Personal 98 1000
check "with none in room, the most five-hour room" "$(best_account "$now")" "$work/cfg-b"
reading a Personal 40 1000; reading b RIT 0 2000; logout b
check "a folder not logged in is never picked" "$(best_account "$now")" "$work/cfg-a"
jq -n --argjson r "$((now + 3600))" '{label: "RIT", windows: {five_hour: {used_percentage: 0, resets_at: $r}, seven_day: {used_percentage: 100, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/b/s.json"
login b; jq -n --argjson r "$((now + 3600))" '{label: "Personal", windows: {five_hour: {used_percentage: 40, resets_at: $r}, seven_day: {used_percentage: 50, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/a/s.json"
check "review 2B: an account whose week is spent is not picked over one with room" "$(best_account "$now")" "$work/cfg-a"
jq -n --argjson r "$((now + 3600))" '{label: "Personal", windows: {five_hour: {used_percentage: 7, resets_at: $r}, seven_day: {used_percentage: 96, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/a/s.json"
check "11-29: Heph takes the last of a week over a spent one (fleet recover started him on the spent account)" "$(as_heph best_account "$now")" "$work/cfg-a"
check "11-29: a worker leaves the last of a week to Heph and waits on the spent account" "$(best_account "$now")" "$work/cfg-b"
check "11-29: Heph stuck on the spent account has room elsewhere; a worker has none" \
  "$(as_heph room_elsewhere "$work/cfg-b" "$now") $(room_elsewhere "$work/cfg-b" "$now" || echo none)" "$work/cfg-a none"
check "11-29: the reserve is the line, not a hard 5" "$(FLEET_WEEK_RESERVE_PCT=3 best_account "$now")" "$work/cfg-a"
jq -n --argjson r "$((now + 3600))" '{label: "RIT", windows: {five_hour: {used_percentage: 60, resets_at: $r}, seven_day: {used_percentage: 100, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/b/s.json"
check "11-29 review: the reserve loses to a spent week even with more five-hour room" "$(best_account "$now") $(as_heph best_account "$now")" "$work/cfg-b $work/cfg-a"
jq -n --argjson r "$((now + 3600))" '{label: "RIT", windows: {five_hour: {used_percentage: 150, resets_at: $r}, seven_day: {used_percentage: 50, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/b/s.json"
check "11-29 review: five hours read past their limit still beat the reserve" "$(best_account "$now")" "$work/cfg-b"
jq -n --argjson r "$((now + 3600))" '{label: "RIT", windows: {five_hour: {used_percentage: 60, resets_at: $r}, seven_day: {used_percentage: 100, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/b/s.json"
jq -n --argjson r "$((now + 3600))" '{label: "Personal", windows: {five_hour: {used_percentage: 100, resets_at: $r}, seven_day: {used_percentage: 50, resets_at: ($r + 86400)}}}' >"$KLEPSYDRA_DIR/accounts/a/s.json"
check "11-29 review: both at 0, the spent five hours beat the spent week, in either order" \
  "$(best_account "$now") $(as_heph best_account "$now")" "$work/cfg-a $work/cfg-a"
jq -n --argjson r "$((now + 3600))" '{label: "Personal", windows: {five_hour: {used_percentage: 300, resets_at: $r}}}' >"$KLEPSYDRA_DIR/accounts/a/s.json"
logout b
check "11-29 review: a logged-in account is picked however far past its limit it reads" "$(best_account "$now")" "$work/cfg-a"
logout b
login b
reading a Personal 100 1000; reading b RIT 10 2000
check "room elsewhere: the other account, when it has room" "$(room_elsewhere "$work/cfg-a" "$now")" "$work/cfg-b"
reading b RIT 95 2000
check "and none when it is nearly full too" "$(room_elsewhere "$work/cfg-a" "$now" || echo none)" "none"
# #836 review: a folder whose login expired still names its account, so the same
# account in another folder is no elsewhere.
jq -n '{oauthAccount: {accountUuid: "a"}}' >"$work/cfg-b/.claude.json"; reading a Personal 10 1000
mark_login_expired "$work/cfg-a" 2>/dev/null
check "#836 review: from a folder whose login expired, its own account in another folder is no room elsewhere" \
  "$(room_elsewhere "$work/cfg-a" "$now" || echo none)" "none"
rm -rf -- "${FLEET_STATE:?}/login-expired"; login b

echo "fresh-now moves every row, even when a launch reads stdin (#242)"
reading a Personal 95 1000; reading b RIT 10 2000
S2=22222222-2222-4333-8444-555555555555
fa=$(pane fma '{"above":["idle"],"exit_on_exit":true}'); fb=$(pane fmb '{"above":["idle"],"exit_on_exit":true}'); settle
live "$fa"; live "$fb" "$S2"
printf '%s\tfma\t%s\t%s\t/w\t%s\n%s\tfmb\t%s\t%s\t/w\t%s\n' "$fa" "$work/brief.src" "$SID" "$work/cfg-a" "$fb" "$work/brief.src" "$S2" "$work/cfg-a" >"$REGISTRY"
: >"$work/fm.log"
cat >"$work/launch-fm.sh" <<EOF
#!/usr/bin/env bash
# wt.exe drains whatever stdin its caller hands it (10-31): this records what it was handed.
# Checked before any command substitution, whose pipe would take fd 3.
[[ -e /proc/\$\$/fd/3 ]] && fd3=open || fd3=closed
echo "\$(readlink /proc/\$\$/fd/0) fd3=\$fd3" >>"$work/fm.fds"
echo "\$1 \${FLEET_ACCOUNT:-}" >>"$work/fm.log"
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "sleep 600")
echo "\$new" >>"$work/fm.panes"
echo "pane=\$new session=x account=\${FLEET_ACCOUNT:-} avail=1MiB brief=started"
EOF
# A pipe on stdin, not the runner's /dev/null, so the launch's own </dev/null is what the stub sees.
out=$(printf 'stdin\n' | LAUNCH="$work/launch-fm.sh" bash "$here/fresh-now.sh" 2>/dev/null)
check "both rows are moved to the account with room, not just the first" "$(sort "$work/fm.log" | tr '\n' '|')" "fma $work/cfg-b|fmb $work/cfg-b|"
check "and each says so" "$(grep -c '^fresh: fm[ab] moved to' <<<"$out")" "2"
check "each launch gets no stdin and not the registry's fd 3" "$(sort -u "$work/fm.fds")" "/dev/null fd3=closed"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$S2.json" "${KLEPSYDRA_DIR:?}/fleet/$SID.json"
xargs -r -n1 tmux -L "$FLEET_SOCK" kill-pane -t <"$work/fm.panes" 2>/dev/null
: >"$REGISTRY"
reading a Personal 60 1000
check "back room: under FLEET_BACK_ROOM_PCT (50%) free is not enough to move back" "$(back_room a "$now" && echo yes || echo no)" "no"
reading a Personal 50 1000
check "at 50% free it is" "$(back_room a "$now" && echo yes || echo no)" "yes"
# A limit seen on the account outranks a reading the limit kept from refreshing.
mark_limited a $((now + 3600))
check "#319: an account at a limit seen on it has no room to move back to, whatever its reading says" \
  "$(back_room a "$now" && echo yes || echo no) $(headroom a "$now") $(id_has_room a "$now" && echo room || echo full)" "no 0 100 full"
mark_limited a $((now + 60))
check "#319: an earlier reset never shortens a later one" "$(cut -d' ' -f1 "$FLEET_STATE/limited/a.five")" "$((now + 3600))"
mark_limited a $((now + 3600)) seven
check "#322 review 1: a weekly limit zeroes the weekly window, a 5-hour one the 5-hour window" "$(headroom a "$now")" "0 0"
rm -f -- "$FLEET_STATE/limited/a.five"
check "#322 review 1: the weekly mark alone leaves the 5-hour window to the reading" "$(headroom a "$now")" "50 0"
rm -f -- "$FLEET_STATE/limited/a.seven"; mark_limited a $((now + 3600))
check "#319: past its reset the reading decides again" "$(back_room a $((now + 3601)) && echo yes || echo no)" "yes"
touch -d "@$(( $(date +%s) + 120 ))" "$KLEPSYDRA_DIR/accounts/a/s.json"
check "#319: and so does a reading taken after the limit was seen" "$(back_room a "$now" && echo yes || echo no)" "yes"
mark_limited a $((now + 3600))
check "#322 review 1: the same limit seen again after that reading holds again, its newest reading no news" "$(back_room a "$now" && echo yes || echo no)" "no"
mark_limited a $((now + 60))
check "#322 review 1: so does a sighting with an earlier reset, keeping the later one" \
  "$(back_room a "$now" && echo yes || echo no) $(cut -d' ' -f1 "$FLEET_STATE/limited/a.five")" "no $((now + 3600))"
check "#319: a malformed id or reset marks nothing" "$(mark_limited '../x' 5 || echo refused) $(mark_limited a soon || echo refused)" "refused refused"
rm -rf -- "${FLEET_STATE:?}/limited"
mkdir -p "$KLEPSYDRA_DIR/accounts/rd"; printf '{}' >"$KLEPSYDRA_DIR/accounts/rd/old.json"; printf '{}' >"$KLEPSYDRA_DIR/accounts/rd/new.json"
touch -d '2026-10-01' "$KLEPSYDRA_DIR/accounts/rd/old.json"
check "#319: reading_of takes the newest reading in one pass" "$(reading_of rd)" "$KLEPSYDRA_DIR/accounts/rd/new.json"
rm -rf -- "${KLEPSYDRA_DIR:?}/accounts/rd"
check "#319: and fails with none" "$(reading_of rd || echo none)" "none"
# A listing past a pipe buffer (64 KB) made sort | head -1 fail every time
# under systemd, which ignores SIGPIPE (IgnoreSIGPIPE=yes), as the run here does.
big=$KLEPSYDRA_DIR/accounts/big; mkdir -p "$big"; pad=$(printf 'r%.0s' {1..200})
for i in {1..400}; do printf '{}' >"$big/$pad-$i.json"; done
touch -d '2026-10-01' "$big/$pad-7.json"; touch -d '2030-01-01' "$big/$pad-9.json"
# shellcheck disable=SC2016 # $1 expands in the inner bash
check "#335: newest_reading reads a listing past a pipe buffer with no sort error" \
  "$(env --ignore-signal=PIPE bash -c 'source "$1"; newest_reading' _ "$here/lib.sh" 2>&1)" "$big/$pad-9.json"
check "#335: pick_file oldest takes the oldest (the inbox's order)" \
  "$(find "$big" -name '*.json' -printf '%T@ %p\n' | pick_file oldest 2>&1)" "$big/$pad-7.json"
# Equal mtimes (ext4 stamps coarsely) pick as sort did, by path, not by the folder's listing order.
check "#336 review 1: a tie goes to the last path for newest and the first for oldest" \
  "$(printf '5 %s\n' c a d b | pick_file newest) $(printf '5 %s\n' c a d b | pick_file oldest)" "d a"
rm -rf -- "${big:?}"
rm -f "$KLEPSYDRA_DIR/accounts/a/s.json"
check "and with no reading at all it is not" "$(back_room a "$now" && echo yes || echo no)" "no"
check "the default folder unsets CLAUDE_CONFIG_DIR; the second sets it" "$(config_env "$work/cfg-a")| $(config_env "$work/cfg-b")" "-u CLAUDE_CONFIG_DIR | CLAUDE_CONFIG_DIR=$work/cfg-b "

echo "two accounts: launch"
: >"$REGISTRY"
reading a Personal 95 1000; reading b RIT 10 2000
cp "$work/task.src" "$FLEET_STATE/task-acct1.src"; cp "$work/task.src" "$FLEET_STATE/task-acct2.src"
out=$(launch acct1 '{"above":["Claude Code"]}')
check "launch starts the session on the first account with room" "$(grep -c "^CONFIG $work/cfg-b$" "$work/acct1.log") $(grep -o 'account=[^ ]*' <<<"$out")" "1 account=$work/cfg-b"
check "and records the folder in the registry" "$(awk -F'\t' '$2 == "acct1" { print $6 }' "$REGISTRY")" "$work/cfg-b"
reading a Personal 40 1000; reading b RIT 10 2000
t set-environment -g CLAUDE_CONFIG_DIR "$work/cfg-b"   # a tmux server started from the second folder's shell
out=$(launch acct2 '{"above":["Claude Code"]}')
t set-environment -gu CLAUDE_CONFIG_DIR
check "on the default account, a CLAUDE_CONFIG_DIR in tmux's environment is not passed on" "$(grep -c '^CONFIG' "$work/acct2.log") ${out##* }" "0 brief=started"
check "the brief still goes in" "$(grep -c '^SUBMIT Do the thing' "$work/acct2.log")" "1"
t kill-window -t "$(awk -F'\t' '$2 == "acct1" { print $1 }' "$REGISTRY")"; t kill-window -t "$(awk -F'\t' '$2 == "acct2" { print $1 }' "$REGISTRY")"; : >"$REGISTRY"

echo "two accounts: the resume service"
: >"$FLEET_LOG"
reading a Personal 100 5000; reading b RIT 10 4000
p=$(pane own "{\"above\":[\"work\",\"$LIMIT\"]}"); settle
resume "$noon"
reading b RIT 10 6000   # both accounts publish: which reading is newest flips minute to minute
resume "$(( noon + 60 ))"
check "with both logged in, the other account's newer reading is no switch for a pane on the default" "$(events own)" ""
check "the limit is logged with the pane's own account" "$(jq -r --arg p "$p" 'select(.message == "limit seen" and .pane == $p) | .account' "$FLEET_LOG")" "Personal"
t kill-window -t "$p"

cat >"$work/launch-move.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$@" >"$work/moved"
cp "\$2" "$work/moved-brief"
echo "pane=%997 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
mover() { LAUNCH="$work/launch-move.sh" FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW
: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane mover "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tmover\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"
check "a registered pane at a limit moves to the other account at once" "$(head -2 "$work/moved" | tr '\n' ' ')" "$work/cfg-b mover "
check "#319: and the limit is marked on its account's 5-hour window until the reset" "$(cut -d' ' -f1 "$FLEET_STATE/limited/a.five" 2>/dev/null)" "$(TZ=America/New_York date -d '2026-10-28 13:10' +%s)"
rm -rf -- "${FLEET_STATE:?}/limited"
check "its old pane exits" "$(events mover)" "SUBMIT /exit"
check "the fresh brief says why, then carries the brief" "$(grep -c 'continue on the other, which has room' "$work/moved-brief") $(tail -1 "$work/moved-brief")" "1 the brief body"
check "logged with both folders and the new pane" \
  "$(jq -r 'select(.message == "moved to the other account at a limit") | [.from, .to, .new_pane] | join(" ")' "$FLEET_LOG")" "$work/cfg-a $work/cfg-b %997"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# A worker's limit move takes its prompt stamp as it is decided too, so a
# prompt that reaches it while the move waits for a cut-over's lock keeps it.
rm -f -- "$FLEET_STATE/resume-state"; rm -rf -- "${FLEET_STATE:?}/limited"; : >"$FLEET_LOG"; : >"$work/moved"
p=$(pane wlock "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\twlock\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
wl7_prompt() { jq -c --argjson at "$((noon + 1))" '.prompt = {at: $at}' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/wl7.json" && mv -- "$work/wl7.json" "$KLEPSYDRA_DIR/fleet/$SID.json"; }
changed_at_lock wl7_prompt -s "$FLEET_STATE/.fresh.lock" mover "$noon"
check "#770: a prompt that reaches a worker while its limit move waits for a cut-over's lock keeps the old pane" \
  "$(grep -c '^SUBMIT /exit' "$work/wlock.log") $(logged 'the pane changed before it was held')$(wc -c <"$work/moved")" "0 $p 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/resume-state"
# A weekly limit marks the weekly window; a move at a limit
# whose brief meets the limit on the other account marks that one too.
rm -f -- "$FLEET_STATE/resume-state"; rm -rf -- "${FLEET_STATE:?}/limited"
cat >"$work/launch-lim3.sh" <<EOF
#!/usr/bin/env bash
echo "pane=%994 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=blocked-by-limit"
EOF
chmod +x "$work/launch-lim3.sh"
p=$(pane wkly "{\"above\":[\"⏺ Done. done 11:50 AM\",\"  ⎿  You've hit your weekly limit · resets Nov 2, 1pm (America/New_York)\"]}"); settle
live "$p"
printf '%s\twkly\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
LAUNCH="$work/launch-lim3.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#322 review 2: a weekly limit marks the account's weekly window, and the log names the mark" \
  "$([[ -e $FLEET_STATE/limited/a.seven ]] && echo seven) $([[ -e $FLEET_STATE/limited/a.five ]] && echo five) $(jq -r --arg p "$p" 'select(.message == "limit seen" and .pane == $p) | .marked' "$FLEET_LOG" | tail -1)" "seven  a.seven"
check "#322 review 2: and the move whose brief met a limit on the other account marks that one" "$([[ -e $FLEET_STATE/limited/b.five ]] && echo marked)" "marked"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/resume-state" "$FLEET_STATE/back-hold"

# A background task's notification starts a turn during the launch; at the
# limit it fails at once, so the move goes on.
cat >"$work/launch-limturn.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$@" >"$work/moved"
jq -c '.turn_at = 999999999999' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
echo "pane=%995 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-limturn.sh"
: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane limturn "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tlimturn\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
LAUNCH="$work/launch-limturn.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#198 review 3: a notification's turn during a move at a limit does not keep the old pane" \
  "$(events limturn) $(logged 'moved to the other account at a limit')" "SUBMIT /exit $p "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane carrier "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tcarrier\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t send-keys -t "$p" -l "AJ: and fix the footer"; settle
mover "$noon"
check "AJ's line is not moved while he may still be typing it" "$(wc -c <"$work/moved") $(events carrier)" "0 "
mover "$(( noon + 60 ))"
check "then the move carries it into the new brief" "$(grep -c '^AJ: and fix the footer$' "$work/moved-brief")" "1"
check "and the old pane never sends it: its box is cleared, then /exit" "$(events carrier)" "SUBMIT /exit"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
SOON='  ⎿  You'"'"'ve hit your session limit · resets 12:10pm (America/New_York)'
p=$(pane soon "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$SOON\"]}"); settle
live "$p"
printf '%s\tsoon\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"
check "a reset under 15 min away is waited for, not moved" "$(wc -c <"$work/moved") $(events soon)" "0 "
t kill-window -t "$p"; : >"$REGISTRY"

: >"$work/moved"
reading b RIT 95 4000
p=$(pane full2 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tfull2\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"
check "no move when the other account is nearly full too" "$(wc -c <"$work/moved") $(events full2)" "0 "
t kill-window -t "$p"; : >"$REGISTRY"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "two accounts: the orchestrator at a limit (#175, #173)"
cat >"$work/launch-heph.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$1" "settings=[\${FLEET_SETTINGS-unset}]" >"$work/moved"
cp "\$2" "$work/moved-brief"
echo "pane=%996 session=aaaaaaaa-0000-4000-8000-0000000000cc account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
hmove() { LAUNCH="$work/launch-heph.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW
printf 'handoff\n' >"$work/HEPH.md"
login a; login b; reading a Personal 100 5000; reading b RIT 10 4000
: >"$FLEET_LOG"; : >"$work/moved"; : >"$REGISTRY"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session"
h=$(pane heph "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
hmove "$noon"
check "Heph at a limit moves to the other account at once, without worker settings" "$(tr '\n' ' ' <"$work/moved")" "$work/cfg-b heph settings=[] "
check "from a note naming HEPH.md" "$(grep -c "^Fresh start: the orchestrator stopped at a usage limit on one account, and moves to the other, which has room; you replace it. Read $work/HEPH.md first" "$work/moved-brief")" "1"
check "the records follow him: pane, session and folder" \
  "$(cat "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.config" | tr '\n' ' ')" "%996 aaaaaaaa-0000-4000-8000-0000000000cc $work/cfg-b "
check "the old pane exits" "$(events heph)" "SUBMIT /exit"
check "logged as the orchestrator's move" "$(jq -r 'select(.message == "moved to the other account at a limit") | [.orchestrator, .from, .to] | join(" ")' "$FLEET_LOG")" "1 $work/cfg-a $work/cfg-b"
t kill-window -t "$h" 2>/dev/null
# The limit move's prompt stamp is taken as the move is decided, so a phone
# prompt that reaches him while the move waits for the tick lock keeps him.
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
h=$(pane hlock "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
# No prompt on his card yet: an empty stamp is checked again under the lock too.
live "$h"
hl_prompt() { jq -c --argjson at "$((noon + 1))" '.prompt = {at: $at}' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/hl.json" && mv -- "$work/hl.json" "$KLEPSYDRA_DIR/fleet/$SID.json"; }
changed_at_lock hl_prompt "-w 360" "$FLEET_STATE/.schedule-tick.lock" hmove "$noon"
check "#770: a prompt that reaches Heph while his limit move waits for the tick lock keeps him: nothing launched" \
  "$(wc -c <"$work/moved") $(logged 'his pane changed while it waited for its locks')" "0 $h "
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/$SID.json"

# The new Heph opens behind, and comes forward once the old one has gone.
cat >"$work/launch-hfwd.sh" <<EOF
#!/usr/bin/env bash
np=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
echo "pane=\$np session=aaaaaaaa-0000-4000-8000-0000000000ce account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-hfwd.sh"
: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
h=$(pane hfwd "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
t select-window -t "$h"
LAUNCH="$work/launch-hfwd.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
nh=$(cat "$FLEET_STATE/orchestrator.pane")
check "#216: after the move the new Heph is the window in view" "$(events hfwd) $(t display -p -t fleet: '#{pane_id}')" "SUBMIT /exit $nh"
t kill-window -t "$nh" 2>/dev/null; t kill-window -t "$h" 2>/dev/null
# AJ watching a worker while Heph moves stays on the worker.
: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
h=$(pane hfwd "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); wv=$(pane watched '{"above":["idle"]}'); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
t select-window -t "$wv"
LAUNCH="$work/launch-hfwd.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
nh=$(cat "$FLEET_STATE/orchestrator.pane")
check "#229 review: a move while AJ watches another window leaves him there" "$(events hfwd) $([[ $nh != "$h" ]] && echo moved) $(t display -p -t fleet: '#{pane_id}')" "SUBMIT /exit moved $wv"
t kill-window -t "$nh" 2>/dev/null; t kill-window -t "$h" 2>/dev/null; t kill-window -t "$wv" 2>/dev/null
# A worker replaced at a limit: its successor takes its place in view only if it was in view.
cat >"$work/launch-wfwd.sh" <<EOF
#!/usr/bin/env bash
np=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
echo "\$np" >"$work/wfwd.new"
echo "pane=\$np session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-wfwd.sh"
for view in self other; do
  : >"$FLEET_LOG"; rm -f "$FLEET_STATE/resume-state"
  p=$(pane wfwd "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); wv=$(pane wother '{"above":["idle"]}'); settle
  live "$p"
  printf '%s\twfwd\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
  if [[ $view == self ]]; then t select-window -t "$p"; else t select-window -t "$wv"; fi
  LAUNCH="$work/launch-wfwd.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
  np=$(cat "$work/wfwd.new" 2>/dev/null)
  want=$np; [[ $view == other ]] && want=$wv
  check "#229 review: a worker moved while $([[ $view == self ]] && echo "AJ watched it: its successor is in view" || echo "AJ watched another: he stays there")" \
    "$(events wfwd) $(t display -p -t fleet: '#{pane_id}')" "SUBMIT /exit $want"
  t kill-window -t "$np" 2>/dev/null; t kill-window -t "$p" 2>/dev/null; t kill-window -t "$wv" 2>/dev/null; : >"$REGISTRY"
done

# A background task's notification starts a turn during his launch; at the
# limit it fails at once, so he still moves.
cat >"$work/launch-hturn.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$1" >"$work/moved"
printf '%s\n' "\${FLEET_SUCCEEDS-unset}" >"$work/succeeds"
jq -c '.turn_at = 999999999999' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
echo "pane=%993 session=aaaaaaaa-0000-4000-8000-0000000000cd account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-hturn.sh"
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session"
h=$(pane hturn "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; live "$h"
LAUNCH="$work/launch-hturn.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#198 review 4: a notification's turn during Heph's move at a limit does not keep him" \
  "$(events hturn) $(cat "$FLEET_STATE/orchestrator.pane")" "SUBMIT /exit %993"
check "#226: the move names the session it replaces, so the new one takes its face" "$(cat "$work/succeeds")" "$SID"
t kill-window -t "$h" 2>/dev/null; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json" "$FLEET_STATE/resume-state"

: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session"
h=$(pane hephtyped "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
t send-keys -t "$h" -l "AJ: hold the sphragis PR"; settle
hmove "$noon"
check "AJ's line at Heph's limit waits a pass, in case he is still typing" "$(wc -c <"$work/moved") $(events hephtyped)" "0 "
hmove "$((noon + 60))"
check "then goes with the move, never sent in the old pane" \
  "$(grep -c '^AJ: hold the sphragis PR$' "$work/moved-brief") $(events hephtyped)" "1 SUBMIT /exit"
t kill-window -t "$h" 2>/dev/null

: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session"
cat >"$work/launch-heph-bad.sh" <<EOF
#!/usr/bin/env bash
echo try >>"$work/moved"
echo "pane=%995 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=NOT-DELIVERED"
EOF
h=$(pane hephbad "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
for at in "$noon" "$((noon + 60))" "$((noon + 120))"; do
  LAUNCH="$work/launch-heph-bad.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$at bash "$here/resume-at-reset.sh" --once 2>/dev/null
done
check "a move whose note never started keeps Heph's pane and records, and is not retried for 15 min" \
  "$(wc -l <"$work/moved") $(cat "$FLEET_STATE/orchestrator.pane") $(events hephbad)" "1 $h "
t kill-window -t "$h" 2>/dev/null

: >"$work/moved"; : >"$FLEET_LOG"
h=$(pane hephother "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; live "$h"
printf 'aaaaaaaa-0000-4000-8000-0000000000ee\n' >"$FLEET_STATE/orchestrator.session"
hmove "$noon"
check "review 1: a session other than the recorded Heph in his pane is never replaced" "$(wc -c <"$work/moved") $(events hephother)" "0 "
check "review 2: nor recorded as Heph" "$(cat "$FLEET_STATE/orchestrator.session")" "aaaaaaaa-0000-4000-8000-0000000000ee"
printf '%s\tw\t%s\t%s\t/w\t%s\n' "$h" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
rm -f "$FLEET_STATE/orchestrator.session"
LAUNCH="$work/launch-heph.sh" FLEET_NOW=$((noon + 1000)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 1: a registered agent in the pane orchestrator.pane names is moved as a worker, not as Heph" "$(sed -n 2p "$work/moved")" "w"
t kill-window -t "$h" 2>/dev/null; : >"$REGISTRY"

rm -f "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" "$KLEPSYDRA_DIR/fleet/$SID.json"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "two accounts: back to the preferred account (#175)"
# The live session in pane $1, at turn state $2 with background work $3.
done_live() { jq -c -n --arg p "$1" --arg st "${2:-done}" --argjson bg "${3:-[]}" \
  '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: $st, reason: null, background: $bg}' >"$KLEPSYDRA_DIR/fleet/$SID.json"; }
login a; login b; reading a Personal 10 5000; reading b RIT 10 4000
backpane() { # NAME: a registered pane on the second folder, idle at a finished turn
  local q
  q=$(pane "$1" '{"above":["⏺ Done. done 11:50 AM"]}'); settle
  done_live "$q"
  printf '%s\t%s\t%s\t%s\t/w\t%s\n' "$q" "$1" "$work/brief.src" "$SID" "$work/cfg-b" >"$REGISTRY"
  printf '%s' "$q"
}
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(backpane back)
mover "$noon"; mover "$((noon + 60))"
check "a worker on the second account moves back to the first once it has room, at a finished turn" \
  "$(head -2 "$work/moved" | tr '\n' ' ')$(grep -c 'SUBMIT /exit' "$work/back.log")" "$work/cfg-a back 1"
check "its fresh brief says why" "$(grep -c 'moved back to its preferred account, Personal, which has room again' "$work/moved-brief")" "1"
check "logged with both folders" "$(jq -r 'select(.message == "moved back to the preferred account") | [.from, .to, .new_pane] | join(" ")' "$FLEET_LOG")" "$work/cfg-b $work/cfg-a %997"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

echo "a finished agent is never relaunched (#269)"
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/finished.tsv"
p=$(backpane finished)
printf '%s\tother\t%s\tsid-o\t/w\t%s\n' "%9999" "$work/brief.src" "$work/cfg-a" >>"$REGISTRY"
check "#269: fleet done outside a pane, with no name, is refused" "$(TMUX_PANE='' bash "$here/fleet" "done" >/dev/null 2>&1; echo $?) $(wc -l <"$REGISTRY")" "2 2"
check "#269: an unknown name is refused and changes nothing" "$(bash "$here/fleet" "done" nobody "r" >/dev/null 2>&1; echo $?) $(wc -l <"$REGISTRY")" "1 2"
check "#269 review: a pane id from another tmux server (AJ's terminal) is refused, and nothing moves" \
  "$(TMUX=/tmp/tmux-1/default,1,0 TMUX_PANE="$p" bash "$here/fleet" "done" "r" >/dev/null 2>&1; echo $?) $(wc -l <"$REGISTRY")" "2 2"
fsock="TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0"
jq -c --arg p "%9998" '.tmux.pane = $p' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
check "#269 review: a stale row whose session runs in another pane is refused" \
  "$(env "$fsock" TMUX_PANE="$p" bash "$here/fleet" "done" "r" >/dev/null 2>&1; echo $?) $(wc -l <"$REGISTRY")" "1 2"
done_live "$p"
# Not piped to head: done has a second line to print, and its exit code would be the pipe's (#1019).
out=$(env "$fsock" TMUX_PANE="$p" bash "$here/fleet" "done" "the report" 2>/dev/null); rc=$?; out=${out%%$'\n'*}
check "#269: fleet done in the agent's own pane moves its row, and only its row, to finished.tsv" \
  "$rc $(cut -f1,2 "$REGISTRY") | $(cut -f1,2 "$FLEET_STATE/finished.tsv")" "0 %9999	other | $p	finished"
check "#269: with the time it finished, and says so" "$(awk -F'\t' '{ print ($7 ~ /^20[0-9][0-9]-/) }' "$FLEET_STATE/finished.tsv") $out" "1 finished: $p (1 row); it will not be relaunched"
check "#269: logged" "$(jq -r 'select(.message | startswith("agent marked finished")) | .pane' "$FLEET_LOG")" "$p"
mover "$noon"; mover "$((noon + 60))"
check "#269: the resume service never moves a finished agent back, nor types into it" \
  "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/finished.log")" "0 0"
printf '%s\tfinished\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-b" >>"$REGISTRY"
check "#269: fleet done NAME works from any pane, for Heph" "$(TMUX_PANE=%1 bash "$here/fleet" "done" finished "r" >/dev/null 2>&1; echo $?) $(cut -f2 "$REGISTRY" | tr '\n' ' ')$(wc -l <"$FLEET_STATE/finished.tsv")" "0 other 2"
out=$(bash "$here/fleet" "done" finished "r" 2>/dev/null); rc=$?
check "#269 review: a second fleet done NAME says it already finished" "${out%%$'\n'*} rc=$rc" "already finished: finished rc=0"
printf '%s\t01\t%s\tsid-1\t/w\t%s\n' "%9997" "$work/brief.src" "$work/cfg-a" >>"$REGISTRY"
check "#269 review: names compare as text: fleet done 1 leaves the agent named 01" "$(bash "$here/fleet" "done" 1 "r" >/dev/null 2>&1; echo $?) $(cut -f2 "$REGISTRY" | tr '\n' ' ')" "1 other 01 "
printf '%s\tkeep\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-b" >"$REGISTRY"
mkdir -p "$work/rofin"; chmod 555 "$work/rofin"
check "#269 verify: a finished.tsv that cannot be written fails the run and the row stays" \
  "$(FLEET_FINISHED=$work/rofin/finished.tsv bash "$here/fleet" "done" keep "r" >/dev/null 2>&1; echo $?) $(cut -f2 "$REGISTRY")" "1 keep"
cp "$REGISTRY" "$work/reg.before"
check "#269 verify: an append that fails after the probe (a full disk) puts the row back (one row: unchanged)" \
  "$(FLEET_FINISHED=/dev/full bash "$here/fleet" "done" keep "r" >/dev/null 2>&1; echo $?) $(cmp -s "$work/reg.before" "$REGISTRY" && echo same)" "1 same"
check "#445 review: a FLEET_FINISHED that is a device, which reads forever, is never read whole (capped memory: exit 1, not a kill)" \
  "$( (ulimit -v 1000000; FLEET_FINISHED=/dev/full bash "$here/fleet" "done" keep "r" >/dev/null 2>&1; echo $?) )" "1"
chmod 755 "$work/rofin"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f "$FLEET_STATE/finished.tsv" "$FLEET_STATE/resume-state"
# A finished agent whose pane sits at a limit is not told to carry on.
: >"$FLEET_LOG"
p=$(pane finlim "{\"above\":[\"work\",\"$LIMIT\"],\"on_submit\":\"busy\"}"); settle
live "$p"
printf '%s\tfinlim\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$FLEET_STATE/finished.tsv"
resume "$noon"; resume "$(( noon + 3600 + 600 + 130 ))"
check "#269 verify: a finished agent at a limit gets no continue message, nor is its limit logged" \
  "$(grep -c '^SUBMIT' "$work/finlim.log") $(jq -r --arg p "$p" 'select(.pane == $p) | .message' "$FLEET_LOG" | wc -l)" "0 0"
rm -f "$FLEET_STATE/finished.tsv" "$FLEET_STATE/resume-state"
resume "$noon"; resume "$(( noon + 3600 + 600 + 130 ))"
check "#269 verify: the same pane not in finished.tsv is resumed (the control)" "$(has "$(events finlim)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p" 2>/dev/null; rm -f "$FLEET_STATE/resume-state"; : >"$FLEET_LOG"
p=$(pane finlim2 "{\"above\":[\"work\",\"$LIMIT\"],\"on_submit\":\"busy\"}"); settle
live "$p"
printf '%s\tfinlim\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$p" "$work/brief.src" "99999999-0000-4000-8000-000000000000" "$work/cfg-a" >"$FLEET_STATE/finished.tsv"
resume "$noon"; resume "$(( noon + 3600 + 600 + 130 ))"
check "#269 verify 3: a new session in a finished agent's reused pane is looked after as usual" "$(has "$(events finlim2)" "SUBMIT The usage limit has reset.")" "yes"
rm -f "$FLEET_STATE/finished.tsv"
t kill-window -t "$p" 2>/dev/null; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "fleet done reports the finish; fleet close closes the pane (#445)"
export FLEET_CLOSE_QUIET=1 FLEET_CLOSE_EXIT_WAIT=5
printf '# Fleet queue\n\n## Running now\nChecked: Tue.\n\n- ✅ **other:** unchanged.\n\n## Next\n1. 📋 later\n' >"$FLEET_QUEUE_MD"
: >"$FLEET_LOG"; rm -f "$FLEET_STATE/finished.tsv" "$DONE_REPORTS"
h=$(pane hph '{"above":["idle"],"on_submit":"none"}')
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"
dpane() { # NAME: a registered worker pane that exits on /exit
  local q
  q=$(pane "$1" '{"above":["⏺ Done."],"exit_on_exit":true,"on_submit":"none"}'); settle
  done_live "$q"
  printf '%s\t%s\t%s\t%s\t/w\t%s\n' "$q" "$1" "$work/brief.src" "$SID" "$work/cfg-b" >>"$REGISTRY"
  printf '%s' "$q"
}
fdone() { env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$1" bash "$here/fleet" "done" "${@:2}"; }
: >"$REGISTRY"
w=$(dpane wrk1)
check "#445: with no report, fleet done refuses (2), names the form that works, and marks nothing" \
  "$(fdone "$w" 2>&1 >/dev/null | grep -c 'fleet done \[NAME\] "REPORT"') $(fdone "$w" 2>/dev/null; echo $?) $(wc -l <"$REGISTRY")" "1 2 1"
check "#445: a blank report is refused too" "$(fdone "$w" "   " >/dev/null 2>&1; echo $?) $(wc -l <"$REGISTRY")" "2 1"
out=$(fdone "$w" "PR #7 open, CI green; nothing left" 2>/dev/null); rc=$?
check "#445: fleet done sends the report to the pane in orchestrator.pane, as fleet send does" \
  "$rc $(grep -c '^SUBMIT wrk1 finished: PR #7 open, CI green; nothing left$' "$work/hph.log") $(tail -1 <<<"$out")" "0 1 report: sent"
check "#445: the report is kept, unread, until fleet close" "$(cut -f2,3,4 "$DONE_REPORTS")" "wrk1	$w	sent"
check "#445: a delivered report leaves the queue file alone" "$(grep -c 'report not delivered' "$FLEET_QUEUE_MD")" "0"
check "#445: the pane stays open for its final report" "$(fleet_panes | grep -cx -- "$w")" "1"
# A multi-line report goes as one line; "-" reads stdin; NAME form works from any pane (%99999: none
# of the test server's, so never the orchestrator's).
w2=$(dpane wrk2)
check "#445: a report on stdin (-), newlines folded to one line, goes by NAME from another pane" \
  "$(printf 'line one\nline two\n' | TMUX_PANE=%99999 bash "$here/fleet" "done" wrk2 - 2>/dev/null | tail -1) $(grep -c '^SUBMIT wrk2 finished: line one line two$' "$work/hph.log")" "report: sent 1"
# Undelivered: the orchestrator's pane at a usage limit, then no orchestrator pane at all.
w3=$(dpane wrk3)
state hph "{\"above\":[\"work\",\"$LIMIT\"],\"on_submit\":\"none\"}"; settle
out=$(fdone "$w3" "PR #9 open" 2>&1); rc=$?
check "#445: a report the orchestrator's pane cannot take (usage limit) is written to the queue file's Running now line" \
  "$rc $(tail -1 <<<"$out" | cut -c1-40) $(sed -n '/^## Running now/,/^## Next/p' "$FLEET_QUEUE_MD" | grep -c 'wrk3 (fleet done, report not delivered: limited):\*\* PR #9 open (the orchestrator.s pane is at a usage limit')" \
  "0 report: limited; written to the queue fi 1"
check "#445: the line sits inside Running now, before its trailing blank line, and nothing else moved" \
  "$(awk '/^## Running now/ { r = 1 } r' "$FLEET_QUEUE_MD" | sed -n '4,8p' | sed -E 's/^(- [^*]*\*\*[^ :(]*).*/\1/' | paste -sd'|')" "- ✅ **other|- 📋 **wrk3||## Next|1. 📋 later"
w4=$(dpane wrk4)
rm -f "$FLEET_STATE/orchestrator.pane"
check "#445: with no orchestrator pane the report is written to the queue file" \
  "$(fdone "$w4" "PR #10 open" 2>&1 | tail -1 | cut -c1-48) $(grep -c 'wrk4 (fleet done, report not delivered: no-orchestrator-pane)' "$FLEET_QUEUE_MD")" "report: no-orchestrator-pane; written to the que 1"
w5=$(dpane wrk5)
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; state hph '{"above":["idle"],"on_submit":"none"}'; settle
chmod 444 "$FLEET_QUEUE_MD"; rm -f "$FLEET_STATE/orchestrator.pane"
check "#445: a queue file that cannot be written puts the report on stderr, so it is not lost" \
  "$(fdone "$w5" "PR #11 open" 2>&1 >/dev/null | grep -c 'wrk5 finished: PR #11 open')" "1"
chmod 644 "$FLEET_QUEUE_MD"
# The queue file survives concurrent notes and a heading it cannot use.
cp "$FLEET_QUEUE_MD" "$work/queue.before"
for n in 1 2 3 4 5 6; do queue_note "cc$n" limited "rep$n" & done; wait
check "#445 review: six reports at once all land in Running now, and the rest of the file is as it was" \
  "$(grep -c 'cc[1-6] (fleet done' "$FLEET_QUEUE_MD") $(grep -vc 'cc[1-6] (fleet done' "$FLEET_QUEUE_MD") $(wc -l <"$work/queue.before") $(find "$(dirname "$FLEET_QUEUE_MD")" -name 'queue.md.*' | wc -l)" "6 $(( $(wc -l <"$work/queue.before") )) $(wc -l <"$work/queue.before") 0"
printf '# Q\n## Next\n1. x\n' >"$work/q2.md"; cp "$work/q2.md" "$work/q2.before"
check "#445 review: a queue file with no Running now heading is left byte for byte as it was (the note fails)" \
  "$(FLEET_QUEUE_MD="$work/q2.md" queue_note a limited b; echo $?) $(cmp -s "$work/q2.md" "$work/q2.before" && echo same)" "1 same"
printf '## Running now  \r\n- x\r\n\r\n## Next\r\n' >"$work/q3.md"
check "#445 review: a heading with trailing spaces still takes the note" "$(FLEET_QUEUE_MD="$work/q3.md" queue_note a limited b; echo $?) $(grep -c 'a (fleet done' "$work/q3.md")" "0 1"
printf '## Next (1)\n- y\n\n## Running now (2)\n- x\n\n## Later\n' >"$work/q4.md"
check "#1174: a heading with a count takes the note too, as the board reads it" "$(FLEET_QUEUE_MD="$work/q4.md" queue_note a limited b; echo $?) $(sed 's/ (fleet done.*//' "$work/q4.md" | paste -sd'|')" "0 ## Next (1)|- y||## Running now (2)|- x|- 📋 **a||## Later"
chmod 640 "$work/q3.md"; FLEET_QUEUE_MD="$work/q3.md" queue_note c limited d
check "#445 review: the file keeps its mode" "$(stat -c %a "$work/q3.md")" "640"
# A worker marks itself done; the old one-argument form is refused, not read as a report.
w6=$(dpane wrk6); done_live "$w6"; printf 'wrk6x\n' >/dev/null
check "#445 review: a worker's NAME form for another agent is refused (2): an unquoted two-word report must not finish a neighbour" \
  "$(fdone "$w6" wrk5 landed >/dev/null 2>&1; echo $?) $(cut -f2 "$REGISTRY" | grep -c '^wrk6$')" "2 1"
check "#445 review: a lone word that names an agent is refused (2), not sent as a report" "$(fdone "$w6" wrk6 >/dev/null 2>&1; echo $?) $(cut -f2 "$REGISTRY" | grep -c '^wrk6$')" "2 1"
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; : >"$work/hph.log"
check "#445 review: the orchestrator closing an agent from its own pane sends itself nothing" \
  "$(env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$h" bash "$here/fleet" "done" wrk6 "r" 2>/dev/null | tail -1) $(grep -c '^SUBMIT' "$work/hph.log")" "report: not sent; you are the orchestrator 0"
check "#445 review: the row is written before the send (pending) and settles to the result" "$(cut -f2,4 "$DONE_REPORTS" | grep -c '^wrk6	sent$')" "1"
t kill-window -t "$w6" 2>/dev/null
rm -f "$FLEET_STATE/orchestrator.pane"
printf '%s\told1\t%%9993\tpending\n%s\tnow1\t%%9993\tpending\n' "$(( $(date +%s) - 900 ))" "$(date +%s)" >>"$DONE_REPORTS"
check "#445 review: a send that never finished (pending for over 5 min) is flagged; a fresh pending one is not" \
  "$(doctor | grep '^warn  *done reports' | sed -E 's/.*orchestrator: ([^:]*):.*/\1/' | grep -c 'old1 (pending)') $(doctor | grep -c 'now1 (pending)')" "1 0"
dr_drop old1; dr_drop now1; dr_drop wrk6
check "#445: the doctor flags the undelivered reports" \
  "$(doctor | grep '^warn  *done reports' | sed -E 's/.*not delivered to the orchestrator: ([^:]*):.*/\1/')" "wrk3 (limited), wrk4 (no-orchestrator-pane), wrk5 (no-orchestrator-pane)"
# fleet close: the orchestrator has read the report.
done_live "$w"
check "#445: fleet close NAME at rest: /exit goes in, the pane goes, the record goes" \
  "$(bash "$here/fleet" close wrk1 2>/dev/null) $(grep -c '^SUBMIT /exit' "$work/wrk1.log") $(fleet_panes | grep -cx -- "$w") $(cut -f2 "$DONE_REPORTS" | grep -c '^wrk1$')" "closed: wrk1 ($w) 1 0 0"
# A finished agent that works again, one with background work, and the orchestrator's pane are never closed.
b=$(pane wrk7 '{"above":["working"],"busy":true,"exit_on_exit":true,"on_submit":"none"}'); settle
done_live "$b"
printf '%s\twrk7\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$b" "$work/brief.src" "$SID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
check "#445 review: fleet close refuses a finished agent that is mid-turn again (1), says why, and types nothing" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'is working again') $(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(grep -c '^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 1 0 1"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none"}'; settle
done_live "$b" "done" '[{"id": "t1", "kind": "shell"}]'
check "#445 review: an idle pane whose agent still has a shell or watcher running is refused (1): it would die with the pane" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'background work running') $(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(grep -c '^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 1 0 1"
done_live "$b" "working" '[]'
check "#445 review: an idle-looking pane whose session file says working is refused (1): a new turn's spinner can show no timer" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'working again (its session file says so)') $(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(grep -c '^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 1 0 1"
done_live "$b" "done" '[]'
# Another live file for the same %N on AJ's own tmux is no session of ours; one on the fleet's server is.
jq -c -n --arg p "$b" '{v: 1, session_id: "y", ended: null, tmux: {pane: $p, socket: "/tmp/tmux-1/default"}, state: "working", background: []}' >"$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a1.json"
done_live "$b" "done" '[{"id": "t1", "kind": "shell"}]'
check "#445 review: with a file for the same pane on AJ's tmux beside it, a running shell still refuses the close (1, nothing typed)" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'background work running') $(grep -c '^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 0 1"
done_live "$b" "done" '[]'
jq -c -n --arg p "$b" '{v: 1, session_id: "z", ended: null, tmux: {pane: $p}, state: "done", background: []}' >"$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a2.json"
check "#445 review: a second live session on the fleet's server naming the pane is not confirmed idle: refused (1), nothing typed" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'cannot confirm wrk7 is idle') $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 0"
rm -f "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a2.json"
# The last close record for NAME in the fleet log, read through JQ.
lastclose() { grep -a -F '"fleet::close"' "$FLEET_LOG" | jq -r --arg n "$1" "select(.name == \$n) | $2" | tail -1; } # NAME JQ
printf '%s\n' "$b" >"$FLEET_STATE/orchestrator.pane"
check "#445 review: fleet close refuses the orchestrator's own pane even when idle, where that check is the only guard (1)" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c "refused: .* is the orchestrator's pane") $(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 1 0"
check "#483: that refusal logs check orchestrator" "$(lastclose wrk7 .check)" "orchestrator"
rm -f "$FLEET_STATE/orchestrator.pane"
jq '.orchestrator = true' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/sf.t" && mv -f "$work/sf.t" "$KLEPSYDRA_DIR/fleet/$SID.json"
check "#496 review: a session file that says orchestrator refuses the close with no orchestrator.pane (1), by session_file, nothing typed" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c "refused: .* is the orchestrator's pane \[check: orchestrator;") $(lastclose wrk7 '.check + " " + .by') $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 orchestrator session_file 0"
done_live "$b" "done" '[]'
check "#496 review: a name with no finished row logs check finished and names it in the error" \
  "$(bash "$here/fleet" close ghost 2>&1 | grep -c '\[check: finished\]$') $(lastclose ghost .check)" "1 finished"
# After a handover by hand, the outgoing orchestrator's pane closes by its id, its pane
# watcher stopped with it ("Exit and stop tasks"), but only while his successor runs.
OLD444=aaaaaaaa-0000-4000-8000-000000000444 NEW444=aaaaaaaa-0000-4000-8000-000000000445
fo=$(pane fo444 '{"above":["⏺ Done."],"exit_dialog":true,"on_submit":"none","log_typed":true}'); settle
jq -cn --arg p "$fo" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background",
  background: [{id: "w1", kind: "shell", watcher: true}, {id: "a1", kind: "agent"}], orchestrator: true}' >"$KLEPSYDRA_DIR/fleet/$OLD444.json"
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$NEW444" >"$FLEET_STATE/orchestrator.session"
check "#444: a former orchestrator's pane is not closed while his successor on record is not running (1, nothing typed)" \
  "$(bash "$here/fleet" close "$fo" 2>&1 | grep -c "nor a former orchestrator's pane: the orchestrator on record ($h) is not running") $(grep -c '^SUBMIT' "$work/fo444.log") $(fleet_panes | grep -cx -- "$fo")" "1 0 1"
jq -cn --arg p "$h" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null, background: [], orchestrator: true}' \
  >"$KLEPSYDRA_DIR/fleet/$NEW444.json"
check "#444: the orchestrator's own pane is never closed by its id (1)" \
  "$(bash "$here/fleet" close "$h" 2>&1 | grep -c "nor a former orchestrator's pane: it is the orchestrator's pane on record") $(grep -c '^SUBMIT' "$work/hph.log")" "1 0"
jq -c '.orchestrator = false' "$KLEPSYDRA_DIR/fleet/$OLD444.json" >"$work/fo.t" && mv -f "$work/fo.t" "$KLEPSYDRA_DIR/fleet/$OLD444.json"
out=$(bash "$here/fleet" close "$fo" 2>&1)
check "#444: nor a pane whose session was never the orchestrator's (1)" \
  "$(grep -o "nor a former orchestrator's pane: [^[]*" <<<"$out") $(grep -c '^SUBMIT' "$work/fo444.log")" "nor a former orchestrator's pane: its session was never the orchestrator's  0"
jq -c '.orchestrator = true' "$KLEPSYDRA_DIR/fleet/$OLD444.json" >"$work/fo.t" && mv -f "$work/fo.t" "$KLEPSYDRA_DIR/fleet/$OLD444.json"
check "#444 review 5: a subagent of his still running refuses the close: only his pane watcher stops with the pane (1, nothing typed)" \
  "$(bash "$here/fleet" close "$fo" 2>&1 | grep -c 'still has background work running') $(grep -c '^SUBMIT' "$work/fo444.log") $(fleet_panes | grep -cx -- "$fo")" "1 0 1"
jq -c '.background = [{id: "w1", kind: "shell", watcher: true}]' "$KLEPSYDRA_DIR/fleet/$OLD444.json" >"$work/fo.t" && mv -f "$work/fo.t" "$KLEPSYDRA_DIR/fleet/$OLD444.json"
out=$(bash "$here/fleet" close "$fo" 2>"$work/fo444.err")
check "#444: with his successor running and only his pane watcher left, fleet close %N retires it: /exit, Exit and stop tasks, the pane gone" \
  "$out $(grep -c '^SUBMIT /exit' "$work/fo444.log") $(grep -c '^EXIT AND STOP TASKS' "$work/fo444.log") $(fleet_panes | grep -cx -- "$fo")" \
  "closed: $fo ($fo) 1 1 0"
# On a miss (#852), say why: close's own words, its last log lines and what the pane got.
[[ $out == "closed: $fo ($fo)" ]] || printf '  close said: %s\n  close logged: %s\n  pane got: %s\n' "$(cat "$work/fo444.err")" \
  "$(grep -a -F '"fleet::close"' "$FLEET_LOG" | tail -3)" "$(tail -5 "$work/fo444.log")" >&2
t kill-window -t "$fo" 2>/dev/null
# #852: a loaded machine stalls fleet close past its 5 s wait for "/exit " to show in the box
# (here: its process group stopped for 6 s while the box is still slow to redraw). The box holds
# it by then, so the wait's last look, taken after the stall, sees it and the close goes on.
fo=$(pane fo852 '{"above":["⏺ Done."],"exit_dialog":true,"on_submit":"none","log_typed":true,"echo_delay":3}'); settle
jq -c --arg p "$fo" '.tmux.pane = $p' "$KLEPSYDRA_DIR/fleet/$OLD444.json" >"$work/fo.t" && mv -f "$work/fo.t" "$KLEPSYDRA_DIR/fleet/$OLD444.json"
setsid bash "$here/fleet" close "$fo" >"$work/fo852.out" 2>/dev/null & cp=$!
typed=unseen
for _ in $(seq 400); do grep -q '^TYPED /exit' "$work/fo852.log" && { typed=seen; break; }; sleep 0.02; done
sleep 0.5; kill -STOP -- "-$cp"; sleep 6; kill -CONT -- "-$cp"; wait "$cp"
check "#852: a close stalled for longer than its wait, just after \"/exit \" went in, still sees it in the box and retires the pane" \
  "$typed $(cat "$work/fo852.out") $(grep -c '^SUBMIT /exit' "$work/fo852.log") $(grep -c '^EXIT AND STOP TASKS' "$work/fo852.log") $(fleet_panes | grep -cx -- "$fo")" \
  "seen closed: $fo ($fo) 1 1 0"
t kill-window -t "$fo" 2>/dev/null
# The look that fails a wait starts after its deadline: a look stalled past it is followed by one more.
slow_look() { (( ++slow_looks > 1 )) || { sleep 2.1; return 1; }; }
check "#852: wait_for looks once more after a look stalled past its deadline, and that look decides" \
  "$(slow_looks=0; wait_for "$h" 1 slow_look; echo "$? $slow_looks")" "0 2"
rm -f "$KLEPSYDRA_DIR/fleet/$OLD444.json" "$KLEPSYDRA_DIR/fleet/$NEW444.json" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session"
# The race: the pane goes busy while close waits for the pane lock (a send mid-paste); the check runs under the lock.
exec 8>"$FLEET_STATE/locks/send-${b#%}"; flock 8
FLEET_SEND_WAIT=8 bash "$here/fleet" close wrk7 >"$work/clr.out" 2>&1 & clp=$!
sleep 1; state wrk7 '{"above":["working"],"busy":true,"exit_on_exit":true,"on_submit":"none"}'; flock -u 8; wait "$clp"; clrc=$?
exec 8>&-
check "#445 review: a turn that starts while close waits for the pane lock is seen: the check and the /exit hold one lock (refused, no /exit)" \
  "$clrc $(grep -c 'is working again' "$work/clr.out") $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 1 0"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none"}'; settle
# A wrap-up checkpoint, a turn that prints, a file the hook writes late,
# Claude Code's stop-tasks dialog, a pane that will not go, and a reused pane.
mkdir -p "$KLEPSYDRA_DIR/wrapup"; : >"$work/wrk7.log"
printf '%s\twrk7\t%s\tsent\n' "$(date +%s)" "$b" >>"$DONE_REPORTS"
printf '{"id":"1795000000000","at":1,"until":2,"ids":["%s"]}' "$SID" >"$KLEPSYDRA_DIR/wrapup/request.json"
printf '{"request":"1795000000000","state":"asked","at":1}' >"$KLEPSYDRA_DIR/wrapup/$SID.json"
check "#454 B1: a session the wrap-up asked (its checkpoint turn runs on while the file says done) is refused (1), nothing typed" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c "owes the wall's wrap-up an answer (asked)") $(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 1 0"
printf '{"request":"1795000000000","state":"ready","at":1}' >"$KLEPSYDRA_DIR/wrapup/$SID.json"
check "#454 B1: answered by a turn that has not stopped yet (no settled stamp) is still refused" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'wrap-up an answer (ready)') $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 0"
printf '{"request":"1795000000000","sta' >"$KLEPSYDRA_DIR/wrapup/$SID.json"
check "#454 B1: an answer file it cannot read is owed, not free" "$(wrapup_pending "$SID")" "unreadable"
# The mirror: the resume service's move gates (turn_done, watchers_only, ready_to_move) hold on it too.
mv "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a1.json" "$work/a1.off"
wq() { printf '{"request":"%s","state":"%s","at":1%s}' "$1" "$2" "${3:+,\"settled\":$3}" >"$KLEPSYDRA_DIR/wrapup/$SID.json"; turn_done "$b" >/dev/null && echo free || echo held; }
check "#454 B1 mirror: turn_done holds a move while asked or answered unsettled; an older request's ask, a settled answer or no request is free" \
  "$(wq 1795000000000 asked) $(wq 1795000000000 blocked) $(wq 1700000000000 asked) $(wq 1795000000000 ready 3) $(rm -f "$KLEPSYDRA_DIR/wrapup/request.json"; wq 1795000000000 asked)" "held held free free free"
mv "$work/a1.off" "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a1.json"
rm -f "$KLEPSYDRA_DIR/wrapup/$SID.json"
# A turn that prints text, its spinner unread: the lines above the box change while close watches.
( for i in $(seq 40); do printf '{"above":["done","⏺ Writing line %s"],"busy":false,"exit_on_exit":true,"on_submit":"none"}' "$i" >"$work/wrk7.json.t"
    mv -f "$work/wrk7.json.t" "$work/wrk7.json"; sleep 0.2; done ) & wrp=$!
check "#454 B1: a turn printing text with no spinner busy can read is refused (1): its screen changed in the quiet window" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c '^error: .*its screen changed within') $(grep -c '^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 0 1"
kill "$wrp" 2>/dev/null; wait "$wrp" 2>/dev/null
# The log names the check that failed and quotes what differed.
check "#483: a refusal in the quiet window logs check quiet_screen and the line that changed" \
  "$(lastclose wrk7 .check) $(lastclose wrk7 .differs | grep -c '> ⏺ Writing line [0-9]')" "quiet_screen 1"
# The hint row Claude Code shows for a few seconds after a turn goes with 5 blank rows;
# blank lines are counted, so the excerpt quotes the changed line, not only the blanks.
check "#483 live: the excerpt quotes the changed line before blank ones, and counts the blanks" \
  "$( eval "$(sed -n '/^excerpt() {/,/^}/p' "$here/close.sh")"; excerpt $'done\n\n\n\n\n\n                ◐ medium · /effort' 'done')" \
  "<                 ◐ medium · /effort | (5 blank lines)"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none","log_typed":true}'; settle; : >"$work/wrk7.log"
# The hook writes the file async, up to a second after the prompt the screen showed: a write in the window refuses.
( for i in $(seq 40); do jq -c -n --arg p "$b" --argjson i "$i" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null, background: [], turn_at: $i}' >"$work/sf.t"
    mv -f "$work/sf.t" "$KLEPSYDRA_DIR/fleet/$SID.json"; sleep 0.2; done ) & wrp=$!
check "#454 S1: a session file written within the quiet window is refused (1) before /exit is typed at all" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c '^error: .*its session file was written within') $(grep -c '^TYPED' "$work/wrk7.log") $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 0 0"
kill "$wrp" 2>/dev/null; wait "$wrp" 2>/dev/null
check "#483: a session file written in the quiet window logs check fingerprint with both fingerprints, which differ, and the file's state" \
  "$(lastclose wrk7 .check) $(lastclose wrk7 '(.fp_before != .fp_after and (.fp_before | test("^[0-9]+ [0-9]+$")))') $(lastclose wrk7 .session | jq -r .state)" "fingerprint true done"
done_live "$b" "done" '[]'
# Settled and quiet, but the box holds text (AJ typing a reply) or a menu stands where it was.
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none","log_typed":true,"input":"a draft reply"}'; settle; : >"$work/wrk7.log"
check "#454 verify: a quiet, settled pane whose input box holds text is refused (1), nothing typed, the text kept" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c '^error: .*its input box is not showing, or holds text') $(grep -c '^TYPED\|^SUBMIT' "$work/wrk7.log") $(input_text "$(screen "$b")")" "1 0 a draft reply"
check "#483: a box holding text logs check input_box and the text" "$(lastclose wrk7 .check) $(lastclose wrk7 .text)" "input_box a draft reply"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none","log_typed":true,"clear":true,"menu":"limit"}'; settle; : >"$work/wrk7.log"
check "#454 verify: a quiet, settled pane with a menu where its input box was is refused (1), nothing typed" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c '^error: .*its input box is not showing, or holds text') $(grep -c '^TYPED\|^SUBMIT' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 0 1"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none"}'; t send-keys -t "$b" Escape; settle; : >"$work/wrk7.log"
# /exit with a tool still running opens Claude Code's dialog, "Exit and stop tasks" first: Esc, and left open.
state wrk7 '{"above":["done"],"busy":false,"exit_dialog":true,"on_submit":"none"}'; settle
check "#454 S1: /exit that opens the stop-tasks dialog is cancelled with Esc, never confirmed, and the pane left open (1)" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c 'still runs background work (/exit asked') $(grep -c '^SUBMIT /exit' "$work/wrk7.log") $(grep -c '^MENU ESC exit' "$work/wrk7.log") $(grep -c 'EXIT AND STOP' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b")" "1 1 1 0 1"
# A pane /exit does not close is never killed.
state wrk7 '{"above":["done"],"busy":false,"on_submit":"none"}'; settle; : >"$work/wrk7.log"
check "#454 S1: a pane still there after /exit is left open, never killed (1), and its record stays" \
  "$(FLEET_CLOSE_EXIT_WAIT=2 bash "$here/fleet" close wrk7 2>&1 | grep -c "left open: $b is still there after /exit") $(grep -c '^SUBMIT /exit' "$work/wrk7.log") $(fleet_panes | grep -cx -- "$b") $(cut -f2 "$DONE_REPORTS" | grep -c '^wrk7$')" "1 1 1 1"
check "#496 review: that left-open logs check exit_wait" "$(lastclose wrk7 .check)" "exit_wait"
state wrk7 '{"above":["done"],"busy":false,"exit_on_exit":true,"on_submit":"none"}'; settle; : >"$work/wrk7.log"
# "/exit " (a trailing space) keeps Claude Code's command menu shut; a line arriving as it goes in shows above the box.
long=$(jq -nc '[range(60) | "⏺ line \(.)"]')
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_adds\":\"❯ a phone prompt\",\"on_submit\":\"none\"}"; settle
check "#454 S1: a transcript line that shows as /exit goes in refuses the close (1); our /exit is backed out, nothing submitted" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c '^error: .*changed as /exit went in') $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .)" "1 0 0"
# A reused pane whose new occupant writes no file: the only file predates the pane's process.
jq -c -n --arg p "$b" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null, background: [], started_at: 900, written_at: 1000}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
touch -d @1000 "$KLEPSYDRA_DIR/fleet/$SID.json"
check "#454 nit: a session file last written before the pane's process started (a reused pane) is refused (1), nothing typed" \
  "$(bash "$here/fleet" close wrk7 2>&1 | grep -c "^error: .*last written before $b's process started") $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 0"
done_live "$b" "done" '[]'
# Any line that shows above the box as /exit goes in refuses the close; a long one is quoted cut short.
stray="⏺ $(printf 'x%.0s' $(seq 200))"
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_after\":\"$stray\",\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
out=$(bash "$here/fleet" close wrk7 2>&1)
check "#483: a line above the box refuses the close (1) at check transcript, says so in one line, nothing submitted, /exit backed out" \
  "$(grep -c '^error: refused: .*its screen changed as /exit went in.*\[check: transcript; fleet close --why wrk7\]$' <<<"$out") $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .) $(fleet_panes | grep -cx -- "$b")" "1 0 0 1"
check "#483: its log quotes at most 5 differing lines, each cut to 120 characters, and counts the lines" \
  "$(lastclose wrk7 .differs | sed 's/^.*; differs: //' | awk -F' [|] ' '{ m = 0; for (i = 1; i <= NF; i++) if (length($i) > m) m = length($i); print NF <= 5, m <= 122 }') $(lastclose wrk7 .differs | grep -c '^[<>] ⏺ ')" "1 1 1"
check "#483: fleet close --why NAME prints the last refusal's check and reason, and -h the usage (0)" \
  "$(bash "$here/fleet" close --why wrk7 | grep -c '^  check: transcript$') $(bash "$here/fleet" close --why wrk7 | grep -c '^  why: working (its screen changed as /exit went in)$') $(bash "$here/fleet" close --help; echo $?)" "1 1 usage: fleet close NAME|ID | fleet close %PANE (a former orchestrator's) | fleet close --why NAME
0"
check "#483: --why for a name with no close fails (1); --why with no name is bad usage (2)" \
  "$(bash "$here/fleet" close --why nobody >/dev/null 2>&1; echo $?) $(bash "$here/fleet" close --why >/dev/null 2>&1; echo $?)" "1 2"
# Real screens (Claude Code 2.1.316 captures) replayed through close_now's own comparison,
# no tmux: the screen above the box, escapes kept, before the quiet window and after "/exit " went in.
replay() { # BEFORE AFTER: same or differs
  ( eval "$(awk '/^above_raw\(\)/,/^steady\(\)/' "$here/close.sh" | sed '$d')"
    [[ $(above_raw "$(cat "$1")") == "$(above_raw "$(cat "$2")")" ]] && echo same || echo differs )
}
cs=$here/tests/close-screens
check "#496 review 3: \"/exit \" keeps the menu shut, so a resting screen reads the same (a fresh pane's gap above the box, one reply, a full screen; 84 and 160 columns)" \
  "$(for p in gap short full; do for w in 84 160; do replay "$cs/space-$p-$w-before.txt" "$cs/space-$p-$w-after.txt"; done; done | sort | uniq -c | tr -s ' ')" " 6 same"
# "/exit" with no space opens the menu over the transcript's last rows; were "/exit " ever to open it, every such screen
# is refused: 5 resting transcripts and a gap under the menu, and 10 that scrolled up under it.
check "#496 review 3: every screen with the /exit menu open differs (16 captures)" \
  "$(for f in "$cs"/*-after.txt "$cs"/*-scroll*.txt; do [[ $f == */space-* ]] && continue; fn=${f##*/}; replay "$cs/${fn%-*}-before.txt" "$f"; done | sort | uniq -c | tr -s ' ')" " 16 differs"
# The menu check on real screens: it sees the menu on each of those 16 and on no "/exit " screen.
menu_seen() { # SCREEN-FILE: menu or none
  ( eval "$(awk '/^above_raw\(\)/,/^steady\(\)/' "$here/close.sh" | sed '$d')"
    menu_open "$(above_raw "$(cat "$1")")" && echo menu || echo none )
}
check "#496 review 5: menu_open finds the menu on all 16 real menu screens and on none of the 6 \"/exit \" screens" \
  "$(for f in "$cs"/*-after.txt "$cs"/*-scroll*.txt; do [[ $f == */space-* ]] && continue; menu_seen "$f"; done | sort | uniq -c | tr -s ' ') $(for f in "$cs"/space-*-after.txt; do menu_seen "$f"; done | sort | uniq -c | tr -s ' ')" " 16 menu  6 none"
# The last look before Enter, its screen read stubbed with a real capture: unchanged it
# passes; a spinner just above the box, a changed transcript row, or more text in the box each refuse.
look() { # SREF-SCREEN NOW-SCREEN: ok, or the check that failed
  ( eval "$(awk '/^above_raw\(\)/,/^steady\(\)/' "$here/close.sh" | sed '$d')"
    eval "$(awk '/^last_look\(\)/,/^}/' "$here/close.sh")"
    now=$2
    # shellcheck disable=SC2329 # last_look reads the screen through it
    screen() { cat "$now"; }
    # shellcheck disable=SC2034 # last_look sets more
    check='' why='' more=() box=''
    last_look %0 "$(above_raw "$(cat "$1")")" 2 && echo ok || echo "$check" )
}
for w in 84 160; do
  lk=$cs/space-full-$w-after.txt
  lkr=$(plain <"$lk" | grep -n '^────' | tail -2 | head -1 | cut -d: -f1)
  sed "$((lkr - 1))s/.*/✢ Churning… (1s · esc to interrupt)/" "$lk" >"$work/look-spin"
  sed "1s/.*/⏺ a changed row/" "$lk" >"$work/look-moved"
  sed $'s#m/exit\e\\[39m$#m/exit typed\e[39m#' "$lk" >"$work/look-box"
  check "#496 review 2: at $w columns the last look passes an unchanged screen and refuses a spinner (busy), a changed row (quiet_screen), more text in the box (input_text)" \
    "$(for f in "$lk" "$work/look-spin" "$work/look-moved" "$work/look-box"; do printf '%s ' "$(look "$lk" "$f")"; done)" "ok busy quiet_screen input_text "
done
# A Claude Code that kept the menu open after the space would draw it over the transcript's last rows: refused at
# its own check, the error saying close needs updating rather than that the agent works.
for m in true '"wide"'; do
  state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":$m,\"slash_menu_space\":true,\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
  check "#496 review 4: a menu still open after \"/exit \" (slash_menu $m) is refused (1) at check menu, says close needs updating, nothing submitted, /exit backed out" \
    "$(bash "$here/fleet" close wrk7 2>&1 >/dev/null | grep -c "opened Claude Code's command menu.*needs updating.*\[check: menu;") $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .)" "1 menu 0 0"
done
# A prompt and its spinner arriving as /exit goes in scroll the transcript up; the menu being shut, the spinner shows.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_hidden\":[\"❯ a phone prompt\",\"✢ Churning… (1s · esc to interrupt)\"],\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
check "#483 review: a turn that scrolled the transcript up as /exit went in is refused (1) at check busy, nothing submitted" \
  "$(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 busy 0"
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_hidden\":[\"❯ a phone prompt\"],\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
check "#496 review 3: a prompt with no spinner yet that scrolled the transcript up is refused (1) at check transcript, nothing submitted" \
  "$(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log")" "1 transcript 0"
# A turn that lands in the gap a short transcript leaves above the box moves no row, but shows, the menu being shut.
gap5=$(jq -nc '[range(34) | "⏺ line \(.)"] + ["", "", "", "", ""]')
for fill in '"❯ a phone prompt","","✢ Churning… (1s · esc to interrupt)"' '"❯ a phone prompt"'; do
  state wrk7 "{\"above\":$gap5,\"busy\":false,\"slash_menu\":true,\"slash_fill\":[$fill],\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
  check "#496 review 3: a turn arriving in a 5-row gap above the box ($fill) is refused (1), nothing submitted, /exit backed out" \
    "$(bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .)" \
    "1 $([[ $fill == *Churning* ]] && echo busy || echo transcript) 0 0"
done
# The hook writes the session file up to a second after a prompt: a write just after /exit went in is seen before Enter.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true}"; settle; : >"$work/wrk7.log"
( for i in $(seq 100); do grep -q '^TYPED' "$work/wrk7.log" && break; sleep 0.1; done; sleep 1.2
  jq -n --arg p "$b" '{session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: null, background: []}' >"$work/sf.t"
  mv -f "$work/sf.t" "$KLEPSYDRA_DIR/fleet/$SID.json" ) & wrp=$!
check "#483 review: a session file written within the settle window after /exit went in refuses the close (1), nothing submitted, /exit backed out" \
  "$(FLEET_CLOSE_SETTLE=3 bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .)" "1 session_file 0 0"
wait "$wrp" 2>/dev/null
done_live "$b" "done" '[]'
# STATE-JSON for wrk7 once /exit has gone in and a second has passed (while close settles).
after_typed() { # STATE-JSON
  ( for i in $(seq 100); do grep -q '^TYPED' "$work/wrk7.log" && break; sleep 0.1; done; sleep 1.2
    printf '%s' "$1" >"$work/wrk7.json.t"; mv -f "$work/wrk7.json.t" "$work/wrk7.json" ) & wrp=$!
}
# A line arriving within the settle window moves the rows above the box: seen by the screen re-read alone.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true}"; settle; : >"$work/wrk7.log"
after_typed "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_hidden\":[\"❯ a phone prompt\"],\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true}"
check "#483 review 2: a transcript that moves within the settle window after /exit went in refuses the close (1) at check quiet_screen, nothing submitted, /exit backed out" \
  "$(FLEET_CLOSE_SETTLE=3 bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")" | grep -c .)" "1 quiet_screen 0 0"
wait "$wrp" 2>/dev/null
# Spaces after our "/exit " do not show in the box: the back-out erases what is left of /exit too, so no "/e" stays.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true}"; settle; : >"$work/wrk7.log"
after_typed "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"slash_hidden\":[\"❯ a phone prompt\"],\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true,\"input\":\"/exit   \"}"
check "#496 review 4: with two more spaces after \"/exit \" a refusal (1, quiet_screen) still leaves the box empty, nothing submitted" \
  "$(FLEET_CLOSE_SETTLE=3 bash "$here/fleet" close wrk7 >/dev/null 2>&1; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 1.5; input_text "$(screen "$b")" | grep -c .)" "1 quiet_screen 0 0"
wait "$wrp" 2>/dev/null
# The box is read once more just before Enter: text added to it within the settle window refuses the close and stays.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true}"; settle; : >"$work/wrk7.log"
after_typed "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\",\"log_typed\":true,\"input\":\"/exit now\"}"
check "#483 review 2: text typed into the box within the settle window refuses the close (1) at check input_text, nothing submitted, the text kept, and the refusal says to delete the \"/exit \" before it (#496 review 6)" \
  "$(FLEET_CLOSE_SETTLE=3 bash "$here/fleet" close wrk7 >/dev/null 2>"$work/wrk7.err"; echo $?) $(lastclose wrk7 .check) $(grep -c '^SUBMIT' "$work/wrk7.log") $(sleep 0.5; input_text "$(screen "$b")") $(grep -c 'delete "/exit " before pressing Enter' "$work/wrk7.err")" "1 input_text 0 /exit now 1"
wait "$wrp" 2>/dev/null
state wrk7 "{\"above\":$long,\"busy\":false,\"exit_on_exit\":true,\"on_submit\":\"none\",\"clear\":true}"; settle
# With the menu an 84-column pane draws on "/exit" (the ns477 captures), "/exit " keeps it shut: it closes.
state wrk7 "{\"above\":$long,\"busy\":false,\"slash_menu\":true,\"exit_on_exit\":true,\"on_submit\":\"none\"}"; settle; : >"$work/wrk7.log"
check "#445 review: once the turn has ended the same close goes through (AJ's tmux file beside it is no bar; the menu stays shut after \"/exit \", #483), and its record goes" "$(bash "$here/fleet" close wrk7 2>/dev/null) $(grep -c '^SUBMIT /exit' "$work/wrk7.log") $(cut -f2 "$DONE_REPORTS" | grep -c '^wrk7$')" "closed: wrk7 ($b) 1 0"
check "#483: a close that went through logs it, and --why shows it" "$(bash "$here/fleet" close --why wrk7 | head -1 | grep -c "INFO close: finished agent's pane closed$")" "1"
# The same in a wide pane (the close-454 capture).
v=$(pane wrk12 "{\"above\":$long,\"busy\":false,\"slash_menu\":\"wide\",\"exit_on_exit\":true,\"on_submit\":\"none\"}"); settle
done_live "$v" "done" '[]'
printf '%s\twrk12\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$v" "$work/brief.src" "$SID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
check "#483: a wide pane closes too" "$(bash "$here/fleet" close wrk12 2>/dev/null) $(grep -c '^SUBMIT /exit' "$work/wrk12.log")" "closed: wrk12 ($v) 1"
# A pane id another live session now holds: left open, and the finished agent's record is cleared.
x=$(pane wrk10 '{"above":["idle"],"on_submit":"none"}'); settle
done_live "$x"
printf '%s\twrk10\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$x" "$work/brief.src" "99999999-0000-4000-8000-000000000000" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '1\twrk10\t%s\tsent\n' "$x" >>"$DONE_REPORTS"
check "#445 review: a pane id another live session now holds is left open (not closed) and the finished agent's record is cleared" \
  "$(bash "$here/fleet" close wrk10 2>/dev/null | cut -c1-9) $(fleet_panes | grep -cx -- "$x") $(cut -f2 "$DONE_REPORTS" | grep -c '^wrk10$') $(grep -c '^SUBMIT' "$work/wrk10.log")" "left open 1 0 0"
t kill-window -t "$x" 2>/dev/null
# A file for the pane on AJ's tmux only is no other session of ours: the record stays, exit 1 (not cleared).
rm -f "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a1.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
y=$(pane wrk11 '{"above":["idle"],"on_submit":"none"}'); settle
jq -c -n --arg p "$y" '{v: 1, session_id: "y", ended: null, tmux: {pane: $p, socket: "/tmp/tmux-1/default"}, state: "done", background: []}' >"$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a3.json"
printf '%s\twrk11\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$y" "$work/brief.src" "$SID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '1\twrk11\t%s\tsent\n' "$y" >>"$DONE_REPORTS"
check "#445 review: a file for the pane on AJ's tmux is not another session of ours: exit 1, the record stays" \
  "$(bash "$here/fleet" close wrk11 >/dev/null 2>&1; echo $?) $(cut -f2 "$DONE_REPORTS" | grep -c '^wrk11$')" "1 1"
t kill-window -t "$y" 2>/dev/null; dr_drop wrk11; rm -f "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000a3.json"
# A CR in the report is folded to a space; a retried fleet done after the agent finished says the report may be delivered.
w8=$(dpane wrk8); printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; : >"$work/hph.log"
fdone "$w8" $'a\rb' >/dev/null 2>&1
check "#445 review: a CR in the report is folded to a space" "$(grep -c '^SUBMIT wrk8 finished: a b$' "$work/hph.log")" "1"
check "#445 review: a fleet done retried after the agent finished says its report may already be delivered" \
  "$(fdone "$w8" "again" 2>&1 >/dev/null | grep -c 'may already be delivered')" "1"
rm -f "$FLEET_STATE/orchestrator.pane"; t kill-window -t "$w8" 2>/dev/null; dr_drop wrk8
check "#445: a name that has not finished is refused (1), and a running agent's pane stays" \
  "$(printf '%s\tlive\t%s\t%s\t/w\t%s\n' "%9990" "$work/brief.src" "$SID" "$work/cfg-b" >>"$REGISTRY"; bash "$here/fleet" close live >/dev/null 2>&1; echo $?) $(bash "$here/fleet" close nobody >/dev/null 2>&1; echo $?) $(bash "$here/fleet" close >/dev/null 2>&1; echo $?)" "1 1 2"
# A pane id a restarted server gave to another session is left alone.
printf '%s\tstale\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$h" "$work/brief.src" "99999999-0000-4000-8000-000000000000" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
check "#445 review: a finished row whose pane now runs another session is left open and says so (1); the exit-1 path keeps no claim about records" \
  "$(bash "$here/fleet" close stale 2>&1 | grep -c 'left open: ') $(fleet_panes | grep -cx -- "$h") $(bash "$here/fleet" close stale >/dev/null 2>&1; echo $?)" "1 1 1"
printf '%s\tgone2\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "%9992" "$work/brief.src" "$SID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
check "#445 review: a pane that is gone is already closed, and its record goes" \
  "$(printf '1\tgone2\t%%9992\tsent\n' >>"$DONE_REPORTS"; bash "$here/fleet" close gone2 2>/dev/null) $(cut -f2 "$DONE_REPORTS" | grep -c '^gone2$')" "already closed: gone2 0"
# The doctor: unread for over 30 min while the pane is still open.
rm -f "$DONE_REPORTS"
now=$(date +%s)
printf '%s\told\t%s\tsent\n%s\tfresh\t%s\tqueued\n%s\tgone\t%%9991\tsent\n' "$((now - 3600))" "$w2" "$((now - 60))" "$w2" "$((now - 7200))" >"$DONE_REPORTS"
check "#445: the doctor flags a finished pane left open and unread for over 30 min (not a fresh report, not a closed pane)" \
  "$(doctor | grep '^warn  *done reports' | sed -E 's/.*unread for over 30 min: ([^:]*):.*/\1/' | sed -E 's/[0-9]+ min/N min/')" "old ($w2, N min)"
: >"$DONE_REPORTS"
check "#445: with nothing waiting it is ok" "$(doctor | grep -c '^ok  *done reports')" "1"
# PR #895: fleet close ID closes every record kind doctor's done sessions check flags.
ID_FIN="d1111111-0000-4000-8000-000000000895"
ID_CLU="d2222222-0000-4000-8000-000000000895"
ID_AGY="d3333333-0000-4000-8000-000000000895"
ID_COP="d4444444-0000-4000-8000-000000000895"
ID_REG="d5555555-0000-4000-8000-000000000895"
ID_AMB1="d6666666-0000-4000-8000-000000000891"
ID_AMB2="d6666666-0000-4000-8000-000000000892"
ID_NOP="d7777777-0000-4000-8000-000000000895"
ID_EXT="d8888888-0000-4000-8000-000000000895"
ID_NOID="d9999999-0000-4000-8000-000000000895"
# own895 FILE PANE_PID: give a session file the identity close checks before it kills an
# agy or Copilot pane (the pane's pid and start time, this boot and distro).
own895() {
  local st
  st=$(awk '{ sub(/.*\) /, ""); print $20 }' "/proc/$2/stat")
  jq -c --argjson pid "$2" --argjson st "$st" --arg boot "$(cat /proc/sys/kernel/random/boot_id)" --arg d "${WSL_DISTRO_NAME:-}" \
    '.claude = {pid: $pid, start: $st} | .host = {boot: $boot, distro: (if $d == "" then null else $d end)}' "$1" >"$1.t" && mv -f -- "$1.t" "$1"
}
# 1. Finished Claude worker in finished.tsv closed by 8-char short id.
wf_id=$(pane wrk_id '{"above":["⏺ Done."],"exit_on_exit":true,"on_submit":"none"}'); settle
jq -cn --arg id "$ID_FIN" --arg p "$wf_id" --argjson at "$((now - 10800))" --argjson now "$(date +%s)" --arg dir "$work" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,written_at:$now,ended:null,tmux:{pane:$p},launch_dir:$dir,background:[]}' \
  >"$KLEPSYDRA_DIR/fleet/$ID_FIN.json"
printf '%s\twrk_id\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$wf_id" "$work/brief.src" "$ID_FIN" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '%s\twrk_id\t%s\tsent\n' "$now" "$wf_id" >>"$DONE_REPORTS"
out=$(bash "$here/fleet" close d1111111 2>/dev/null)
check "#895: fleet close <short-id> closes a finished Claude worker, drops report, and clears doctor" \
  "$out|$(fleet_panes | grep -cx -- "$wf_id")|$(cut -f2 "$DONE_REPORTS" | grep -c '^wrk_id$')|$(jq -r .ended.reason "$KLEPSYDRA_DIR/fleet/$ID_FIN.json")|$(doctor | grep -c '^ok  *done sessions:')" \
  "closed: wrk_id ($wf_id)|0|0|exited|1"
rm -f "$KLEPSYDRA_DIR/fleet/$ID_FIN.json"
# 2. Unregistered live Claude session on fleet tmux closed by short id.
wc_id=$(pane clu_id '{"above":["⏺ Done."],"exit_on_exit":true,"on_submit":"none"}'); settle
jq -cn --arg id "$ID_CLU" --arg p "$wc_id" --argjson at "$((now - 10800))" --argjson now "$(date +%s)" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,written_at:$now,ended:null,tmux:{pane:$p},launch_dir:"/w",background:[]}' >"$KLEPSYDRA_DIR/fleet/$ID_CLU.json"
out=$(bash "$here/fleet" close d2222222 2>/dev/null)
check "#895: fleet close <short-id> closes an unregistered Claude session on fleet tmux and clears doctor" \
  "$out|$(fleet_panes | grep -cx -- "$wc_id")|$(jq -r .ended.reason "$KLEPSYDRA_DIR/fleet/$ID_CLU.json")|$(doctor | grep -c '^ok  *done sessions:')" \
  "closed: d2222222 ($wc_id)|0|exited|1"
rm -f "$KLEPSYDRA_DIR/fleet/$ID_CLU.json"
# 3. Live agy session on its own tmux socket: busy/shells_live refused, idle closed and doctor cleared.
agy_sock="$work/agy-895.sock"
agy_p=$(tmux -S "$agy_sock" new-session -d -P -F '#{pane_id}' 'printf "esc to cancel\n"; sleep 60')
sleep 0.2
jq -cn --arg id "$ID_AGY" --arg s "$agy_sock" --arg p "$agy_p" --argjson at "$((now - 10800))" \
  '{v:1,session_id:$id,engine:"agy",name:"feat/agy895",role:null,state:"done",state_at:$at,ended:null,shells_live:0,tmux:{socket:$s,pane:$p},launch_dir:"/w"}' >"$KLEPSYDRA_DIR/fleet/$ID_AGY.json"
# (alone on the pane: a second file naming it would be refused at check pane_session anyway)
jq -c --arg id "$ID_NOID" '.session_id = $id' "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" >"$work/noid.json"
mv -f -- "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" "$work/agy.json"
mv -f -- "$work/noid.json" "$KLEPSYDRA_DIR/fleet/$ID_NOID.json"
check "#895 review: an agy pane whose file has no pid is refused (pane ids are reused) and stays open" \
  "$(bash "$here/fleet" close d9999999 2>&1 | grep -c '\[check: pane_session;')|$(tmux -S "$agy_sock" list-panes -F '#{pane_id}' | grep -cx -- "$agy_p")|$(jq -r .ended "$KLEPSYDRA_DIR/fleet/$ID_NOID.json")" \
  "1|1|null"
rm -f -- "$KLEPSYDRA_DIR/fleet/$ID_NOID.json"
mv -f -- "$work/agy.json" "$KLEPSYDRA_DIR/fleet/$ID_AGY.json"
own895 "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" "$(tmux -S "$agy_sock" display -p -t "$agy_p" '#{pane_pid}')"
check "#895: busy agy pane is refused (1) and stays open; --why <id> shows busy" \
  "$(bash "$here/fleet" close d3333333 2>&1 | grep -c '\[check: busy;')|$(bash "$here/fleet" close --why d3333333 | grep -c '^  check: busy$')|$(tmux -S "$agy_sock" list-panes -F '#{pane_id}' | grep -cx -- "$agy_p")" \
  "1|1|1"
tmux -S "$agy_sock" respawn-pane -k -t "$agy_p" 'printf "? for shortcuts\n"; sleep 60'
sleep 0.2
own895 "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" "$(tmux -S "$agy_sock" display -p -t "$agy_p" '#{pane_pid}')"
jq -c '.shells_live = 1' "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" >"$work/agy.t" && mv -f "$work/agy.t" "$KLEPSYDRA_DIR/fleet/$ID_AGY.json"
check "#895: agy session with shells_live > 0 is refused (1)" \
  "$(bash "$here/fleet" close d3333333 2>&1 | grep -c '\[check: background;')|$(tmux -S "$agy_sock" list-panes -F '#{pane_id}' | grep -cx -- "$agy_p")" \
  "1|1"
jq -c '.shells_live = 0' "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" >"$work/agy.t" && mv -f "$work/agy.t" "$KLEPSYDRA_DIR/fleet/$ID_AGY.json"
out=$(bash "$here/fleet" close d3333333 2>/dev/null)
check "#895: idle agy pane on its own tmux socket closes, marks ended, and clears doctor" \
  "$out|$(tmux -S "$agy_sock" list-panes -F '#{pane_id}' 2>/dev/null | grep -cx -- "$agy_p")|$(jq -r '[.state, .ended.reason] | join("/")' "$KLEPSYDRA_DIR/fleet/$ID_AGY.json")|$(doctor | grep -c '^ok  *done sessions:')" \
  "closed: d3333333 ($agy_p)|0|ended/closed|1"
tmux -S "$agy_sock" kill-server 2>/dev/null || true
rm -f "$KLEPSYDRA_DIR/fleet/$ID_AGY.json" "$agy_sock"
# 4. Live copilot session on fleet tmux: busy refused, idle closed and doctor cleared.
cop_p=$(t new-window -d -P -F '#{pane_id}' 'printf "ctrl+c interrupt\n"; sleep 60')
sleep 0.2
jq -cn --arg id "$ID_COP" --arg p "$cop_p" --argjson at "$((now - 10800))" \
  '{v:1,session_id:$id,engine:"copilot",state:"done",state_at:$at,ended:null,tmux:{pane:$p},launch_dir:"/w"}' >"$KLEPSYDRA_DIR/fleet/$ID_COP.json"
own895 "$KLEPSYDRA_DIR/fleet/$ID_COP.json" "$(t display -p -t "$cop_p" '#{pane_pid}')"
check "#895: busy copilot pane is refused (1) and stays open" \
  "$(bash "$here/fleet" close d4444444 2>&1 | grep -c '\[check: busy;')|$(fleet_panes | grep -cx -- "$cop_p")" "1|1"
t respawn-pane -k -t "$cop_p" 'printf "open sidebar · Manual Approval\n"; sleep 60'
sleep 0.2
own895 "$KLEPSYDRA_DIR/fleet/$ID_COP.json" "$(t display -p -t "$cop_p" '#{pane_pid}')"
out=$(bash "$here/fleet" close d4444444 2>/dev/null)
check "#895: idle copilot pane closes, marks ended, and clears doctor" \
  "$out|$(fleet_panes | grep -cx -- "$cop_p")|$(jq -r '[.state, .ended.reason] | join("/")' "$KLEPSYDRA_DIR/fleet/$ID_COP.json")|$(doctor | grep -c '^ok  *done sessions:')" \
  "closed: d4444444 ($cop_p)|0|ended/closed|1"
rm -f "$KLEPSYDRA_DIR/fleet/$ID_COP.json"
# 5. Safety guards: panes.tsv worker, ambiguous prefix, external claude tmux, and live no-pane process are refused.
printf '%s\treg895\t%s\t%s\t/w\t%s\n' "%9989" "$work/brief.src" "$ID_REG" "$work/cfg-a" >>"$REGISTRY"
check "#895: registered panes.tsv worker refused by id with fleet done hint" \
  "$(bash "$here/fleet" close d5555555 2>&1 | grep -c 'run fleet done reg895')" "1"
jq -cn --arg id "$ID_AMB1" '{v:1,session_id:$id,state:"done",ended:null}' >"$KLEPSYDRA_DIR/fleet/$ID_AMB1.json"
jq -cn --arg id "$ID_AMB2" '{v:1,session_id:$id,state:"done",ended:null}' >"$KLEPSYDRA_DIR/fleet/$ID_AMB2.json"
check "#895: ambiguous 8-char id prefix is refused (1)" \
  "$(bash "$here/fleet" close d6666666 2>&1 | grep -c 'ambiguous session id d6666666')" "1"
rm -f "$KLEPSYDRA_DIR/fleet/$ID_AMB1.json" "$KLEPSYDRA_DIR/fleet/$ID_AMB2.json"
ext_sock="$work/default.sock"
ext_p=$(tmux -S "$ext_sock" new-session -d -P -F '#{pane_id}' 'sleep 60')
jq -cn --arg id "$ID_EXT" --arg s "$ext_sock" --arg p "$ext_p" --argjson at "$((now - 10800))" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,ended:null,tmux:{socket:$s,pane:$p}}' >"$KLEPSYDRA_DIR/fleet/$ID_EXT.json"
check "#895: live claude session outside fleet tmux is refused (check: tmux_socket)" \
  "$(bash "$here/fleet" close d8888888 2>&1 | grep -c '\[check: tmux_socket;')|$(tmux -S "$ext_sock" list-panes -F '#{pane_id}' | grep -cx -- "$ext_p")" "1|1"
tmux -S "$ext_sock" kill-server 2>/dev/null || true
rm -f "$KLEPSYDRA_DIR/fleet/$ID_EXT.json" "$ext_sock"
mkdir -p "$work/p895/7777"
printf '7777 (claude) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 987654\n' >"$work/p895/7777/stat"
printf 'bbbbbbbb-0000-4000-8000-000000000895\n' >"$work/b895"
jq -cn --arg id "$ID_NOP" --argjson at "$((now - 10800))" \
  '{v:1,session_id:$id,engine:"claude",state:"done",state_at:$at,ended:null,tmux:null,claude:{pid:7777,start:987654},host:{boot:"bbbbbbbb-0000-4000-8000-000000000895"}}' >"$KLEPSYDRA_DIR/fleet/$ID_NOP.json"
check "#895: live no-pane session is refused (check: no_pane)" \
  "$(FLEET_PROC="$work/p895" FLEET_BOOT_ID="$work/b895" bash "$here/fleet" close d7777777 2>&1 | grep -c '\[check: no_pane;')|$(jq -r .ended "$KLEPSYDRA_DIR/fleet/$ID_NOP.json")" "1|null"
rm -rf "$work/p895" "$work/b895" "$KLEPSYDRA_DIR/fleet/$ID_NOP.json"
: >"$DONE_REPORTS"; rm -f "$FLEET_STATE/finished.tsv"
t kill-window -t "$h" 2>/dev/null; t kill-window -t "$w2" 2>/dev/null; t kill-window -t "$w3" 2>/dev/null
t kill-window -t "$w4" 2>/dev/null; t kill-window -t "$w5" 2>/dev/null
: >"$REGISTRY"; rm -f "$FLEET_STATE/finished.tsv" "$FLEET_STATE/orchestrator.pane" "$DONE_REPORTS" "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "fleet done reports must reach the orchestrator (durable inbox: #367)"
export FLEET_CLOSE_QUIET=1 FLEET_CLOSE_EXIT_WAIT=5
printf '# Fleet queue\n\n## Running now\nChecked: Tue.\n\n- ✅ **other:** unchanged.\n\n## Next\n1. 📋 later\n' >"$FLEET_QUEUE_MD"
rm -f "$DONE_REPORTS" "$FLEET_STATE/finished.tsv"
: >"$REGISTRY"
h367=$(pane hph367 '{"above":["idle"],"on_submit":"none"}')
printf '%s\n' "$h367" >"$FLEET_STATE/orchestrator.pane"

# 1. busy pane: orchestrator pane busy (AJ typing in box), fleet done cannot paste -> recorded in done-reports.tsv (mode 0600, result not-pasted, report in col 5)
w_busy=$(dpane wrk_busy)
t send-keys -t "$h367" -l "AJ: busy working"; settle
out=$(fdone "$w_busy" "PR #301 open, CI green" 2>&1); rc=$?
check "#367: fleet done into busy orchestrator pane reports not-pasted" \
  "$rc $(tail -1 <<<"$out" | cut -c1-40)" "0 report: not-pasted; written to the queue"
check "#367: undelivered report is written to done-reports.tsv (mode 0600, result not-pasted, col 5 report)" \
  "$(stat -c %a "$DONE_REPORTS") $(awk -F'\t' '$2 == "wrk_busy" { print $4 "\t" $5 }' "$DONE_REPORTS")" \
  "600 not-pasted	PR #301 open, CI green"
check "#367: fleet inbox lists the unread report" \
  "$(bash "$here/fleet" inbox | grep -c 'wrk_busy .*not-pasted.*: PR #301 open, CI green')" "1"
check "#367: doctor flags the undelivered report" \
  "$(doctor | grep '^warn  *done reports' | sed -E 's/.*not delivered to the orchestrator: ([^:]*):.*/\1/')" "wrk_busy (not-pasted)"

# 2. limited pane: orchestrator pane at usage limit
w_lim=$(dpane wrk_lim)
t send-keys -t "$h367" C-u; settle
state hph367 "{\"above\":[\"work\",\"$LIMIT\"],\"on_submit\":\"none\"}"; settle
out=$(fdone "$w_lim" "PR #302 open" 2>&1); rc=$?
check "#367: fleet done into limited orchestrator pane reports limited" \
  "$rc $(tail -1 <<<"$out" | cut -c1-40)" "0 report: limited; written to the queue fi"
check "#367: limited report written to done-reports.tsv" \
  "$(awk -F'\t' '$2 == "wrk_lim" { print $4 "\t" $5 }' "$DONE_REPORTS")" "limited	PR #302 open"

# 3. gone pane: orchestrator pane is gone / dead
w_gone=$(dpane wrk_gone)
rm -f "$FLEET_STATE/orchestrator.pane"
out=$(fdone "$w_gone" "PR #303 open" 2>&1); rc=$?
check "#367: fleet done with gone orchestrator pane reports no-orchestrator-pane" \
  "$rc $(tail -1 <<<"$out" | cut -c1-48)" "0 report: no-orchestrator-pane; written to the que"
check "#367: gone pane report written to done-reports.tsv" \
  "$(awk -F'\t' '$2 == "wrk_gone" { print $4 }' "$DONE_REPORTS")" "no-orchestrator-pane"

# Restore orchestrator.pane for subsequent tests
printf '%s\n' "$h367" >"$FLEET_STATE/orchestrator.pane"
state hph367 '{"above":["idle"],"on_submit":"none"}'; settle
: >"$work/hph367.log"

# 4. concurrent reports: six workers call fleet done concurrently while orchestrator cannot paste
t send-keys -t "$h367" -l "AJ: typing again"; settle
panes_c=()
for n in 1 2 3 4 5 6; do
  pw=$(dpane "wrk_c$n")
  panes_c+=("$pw")
  fdone "$pw" "concurrent report $n" >/dev/null 2>&1 &
done
wait
check "#367: concurrent fleet done calls all land atomically in done-reports.tsv (mode 0600)" \
  "$(stat -c %a "$DONE_REPORTS") $(awk -F'\t' '$2 ~ /^wrk_c[1-6]$/ && $4 == "not-pasted" { c++ } END { print c + 0 }' "$DONE_REPORTS")" "600 6"

# 5. ack: fleet inbox ack acknowledges individual reports and --all
check "#367: fleet inbox ack NAME acknowledges the report" \
  "$(bash "$here/fleet" inbox ack wrk_busy)" "acknowledged: wrk_busy"
check "#367: acked report has status acked in done-reports.tsv and no longer appears in unread list" \
  "$(awk -F'\t' '$2 == "wrk_busy" { print $4 }' "$DONE_REPORTS") $(bash "$here/fleet" inbox | grep -c 'wrk_busy')" "acked 0"
check "#367: fleet inbox ack unknown name fails with exit 1" \
  "$(bash "$here/fleet" inbox ack wrk_busy >/dev/null 2>&1; echo $?)" "1"
check "#367: fleet inbox ack --all acknowledges all remaining unread reports" \
  "$(bash "$here/fleet" inbox ack --all | sed -E 's/[0-9]+/N/g')" "acknowledged: all (N reports)"
check "#367: fleet inbox shows no unread reports" \
  "$(bash "$here/fleet" inbox)" "no unread reports"
check "#367: doctor reports ok once all reports are acked" \
  "$(doctor | grep -c '^ok  *done reports')" "1"

# 6. a later successful paste of a pending item marks the earlier row delivered, never leaving an unread warning
t send-keys -t "$h367" -l "AJ: busy again"; settle
w_ret=$(dpane wrk_ret)
fdone "$w_ret" "PR #304 open" >/dev/null 2>&1
check "#367: report waiting in inbox as unread" \
  "$(bash "$here/fleet" inbox | grep -c 'wrk_ret')" "1"
t send-keys -t "$h367" C-u; settle
state hph367 '{"above":["idle"],"on_submit":"none"}'; settle
: >"$work/hph367.log"
out_ret=$(bash "$here/fleet" "done" wrk_ret "PR #304 open" 2>&1)
check "#367: successful retry delivers report to orchestrator" \
  "$(grep -c 'already finished: wrk_ret' <<<"$out_ret") $(grep -c 'report: sent' <<<"$out_ret") $(grep -c '^SUBMIT wrk_ret finished: PR #304 open$' "$work/hph367.log")" \
  "1 1 1"
check "#367: earlier undelivered row in done-reports.tsv is marked delivered; doctor is ok" \
  "$(awk -F'\t' '$2 == "wrk_ret" && $4 != "sent" && $4 != "delivered" { c++ } END { print c + 0 }' "$DONE_REPORTS") $(doctor | grep -c '^ok  *done reports')" "0 1"
bash "$here/fleet" "done" wrk_ret "PR #304 open" >/dev/null 2>&1
check "#367: fleet inbox shows 0 unread reports after retry" \
  "$(bash "$here/fleet" inbox)" "no unread reports"

# 7. An acked report must not hide a newer pending one from the same agent (even in the same second)
t send-keys -t "$h367" -l "AJ: busy again"; settle
w_reup=$(dpane wrk_reup)
fdone "$w_reup" "first report" >/dev/null 2>&1
bash "$here/fleet" inbox ack wrk_reup >/dev/null 2>&1
check "#367: first report is acked" \
  "$(awk -F'\t' '$2 == "wrk_reup" { print $4 }' "$DONE_REPORTS")" "acked"
check "#367: doctor reports ok with first report acked" \
  "$(doctor | grep -c '^ok  *done reports')" "1"
# Second report from same agent while orchestrator pane is still busy (runs within the same second)
bash "$here/fleet" "done" wrk_reup "second report" >/dev/null 2>&1
check "#367: second report appears as unread in fleet inbox" \
  "$(bash "$here/fleet" inbox --json | jq -r 'select(.name == "wrk_reup") | .report')" "second report"
check "#367: doctor flags the newer pending report despite earlier acked one" \
  "$(doctor | grep '^warn  *done reports' | sed -E 's/.*not delivered to the orchestrator: ([^:]*):.*/\1/')" "wrk_reup (not-pasted)"
bash "$here/fleet" inbox ack wrk_reup >/dev/null 2>&1
check "#367: both reports are now acked and doctor is ok" \
  "$(awk -F'\t' '$2 == "wrk_reup" { print $4 }' "$DONE_REPORTS" | sort -u) $(doctor | grep -c '^ok  *done reports')" "acked 1"

# 8. fleet inbox deliver sends the whole multi-line report (and preserves backslashes/tabs)
t send-keys -t "$h367" C-u; settle
state hph367 '{"above":["idle"],"on_submit":"none"}'; settle
: >"$work/hph367.log"
w_ml=$(dpane wrk_ml)
printf '%s\twrk_ml\t%s\t%s\t/w\t%s\t2026-11-02T20:00:00-05:00\n' "$w_ml" "$work/brief.src" "$SID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
with_registry dr_append "$(date +%s)" wrk_ml "$w_ml" not-pasted $'line 1\nline 2\\nlit'
check "#367: multi-line report in inbox preserves newlines and literal backslashes in JSON" \
  "$(bash "$here/fleet" inbox --json | jq -r 'select(.name == "wrk_ml") | .report')" $'line 1\nline 2\\nlit'
out_ml=$(bash "$here/fleet" inbox deliver wrk_ml 2>&1)
check "#367: fleet inbox deliver succeeds for multi-line report" \
  "$(grep -c 'delivered: wrk_ml (sent)' <<<"$out_ml")" "1"
check "#367: whole multi-line report was submitted to orchestrator pane" \
  "$(grep '^SUBMIT wrk_ml' "$work/hph367.log")" \
  'SUBMIT wrk_ml finished: line 1\nline 2\nlit'

# 9. done-reports.tsv is the single source of delivery state and prunes on fleet close
check "#367: no second inbox.jsonl copy exists" \
  "$(test -e "$FLEET_STATE/inbox.jsonl" && echo exists || echo single)" "single"
check "#367: done-reports.tsv tracks delivered status in column 4 and report in column 5" \
  "$(awk -F'\t' '$2 == "wrk_ml" { print $2 "\t" $4 "\t" $5 }' "$DONE_REPORTS")" \
  'wrk_ml	sent	line 1\nline 2\\nlit'
done_live "$w_ml"
bash "$here/fleet" close wrk_ml >/dev/null 2>&1
check "#367: fleet close prunes wrk_ml from done-reports.tsv and fleet inbox --all" \
  "$(awk -F'\t' '$2 == "wrk_ml"' "$DONE_REPORTS" | wc -l) $(bash "$here/fleet" inbox --all --json | jq -s '[.[] | select(.name == "wrk_ml")] | length')" "0 0"

# 10. 4-column row written by older fleet versions delivers pointing to queue file
now_4col=$(date +%s)
: >"$work/hph367.log"
printf '%s\twrk_4col\t%%99\tnot-pasted\n' "$now_4col" >>"$DONE_REPORTS"
out_4col=$(bash "$here/fleet" inbox deliver wrk_4col 2>&1)
check "#367: 4-column row delivers message pointing to queue file" \
  "$(grep -c 'delivered: wrk_4col (sent)' <<<"$out_4col") $(grep -c "^SUBMIT wrk_4col finished (see $FLEET_QUEUE_MD)$" "$work/hph367.log")" \
  "1 1"
check "#367: 4-column row marked sent in done-reports.tsv" \
  "$(awk -F'\t' '$2 == "wrk_4col" { print $4 }' "$DONE_REPORTS")" "sent"

# 11. failed paste keeps row pending
t send-keys -t "$h367" -l "AJ: typing"; settle
with_registry dr_append "$now_4col" wrk_fail %99 not-pasted "keep pending"
rc_fail=0
bash "$here/fleet" inbox deliver wrk_fail >/dev/null 2>&1 || rc_fail=$?
check "#367: failed delivery to busy pane exits non-zero and keeps row status not-pasted" \
  "$rc_fail $(awk -F'\t' '$2 == "wrk_fail" { print $4 }' "$DONE_REPORTS")" "1 not-pasted"
t send-keys -t "$h367" C-u; settle

# 12. same-second dr_set picks pending row over acked
now_same=$(date +%s)
with_registry dr_append "$now_same" wrk_same %99 acked "first"
with_registry dr_append "$now_same" wrk_same %99 pending "second"
with_registry dr_set "$now_same" wrk_same not-pasted
check "#367: same-second dr_set updates pending row, leaving acked intact" \
  "$(awk -F'\t' '$2 == "wrk_same" { printf "%s,", $4 }' "$DONE_REPORTS")" "acked,not-pasted,"

# 13. concurrency lock on inbox ack --all
now_conc=$(date +%s)
for i in $(seq 1 20); do
  ( with_registry dr_append "$now_conc" "ack_c$i" %99 not-pasted "rep $i" ) &
  ( bash "$here/fleet" inbox ack --all >/dev/null 2>&1 ) &
done
wait
check "#367: concurrent appends and inbox ack --all lose no rows" \
  "$(awk -F'\t' '$2 ~ /^ack_c[0-9]+$/' "$DONE_REPORTS" | wc -l)" "20"

# 14. a row whose time jq cannot format does not hide the inbox
printf '99999999999999999999999\tbadtime\t%%9\tnot-pasted\tx\n' >>"$DONE_REPORTS"
with_registry dr_append "$(date +%s)" wrk_late %98 not-pasted "late report"
check "#367: a corrupt row's neighbour is still listed" \
  "$(bash "$here/fleet" inbox 2>&1 | grep -c 'wrk_late .*late report')" "1"

t kill-window -t "$h367" 2>/dev/null; t kill-window -t "$w_busy" 2>/dev/null
t kill-window -t "$w_lim" 2>/dev/null; t kill-window -t "$w_gone" 2>/dev/null
t kill-window -t "$w_ret" 2>/dev/null; t kill-window -t "$w_reup" 2>/dev/null
t kill-window -t "$w_ml" 2>/dev/null
for cp in "${panes_c[@]}"; do t kill-window -t "$cp" 2>/dev/null; done
: >"$REGISTRY"; rm -f "$FLEET_STATE/finished.tsv" "$FLEET_STATE/orchestrator.pane" "$DONE_REPORTS"

: >"$work/moved"
p=$(backpane bgwork); done_live "$p" working '[{"id": "t1", "kind": "agent"}]'
mover "$noon"; mover "$((noon + 60))"
check "not while background work still runs" "$(wc -c <"$work/moved")" "0"
done_live "$p" working
mover "$((noon + 120))"
check "nor while the turn runs" "$(wc -c <"$work/moved")" "0"
t send-keys -t "$p" -l "AJ: one more thing"; settle; done_live "$p" "done"
mover "$((noon + 180))"
check "nor over a line AJ is typing" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/bgwork.log")" "0 0"
t kill-window -t "$p"; : >"$REGISTRY"

echo "two accounts: a worker that keeps background work is asked to move back (#198)"
# The live session in pane $1, as the hook writes it: its turn $2 (settled:
# over, with background work left; running), background $3, last reply $4 at
# $5 (the turn started a little before it).
reply_live() { jq -c -n --arg p "$1" --arg turn "$2" --argjson bg "$3" --arg r "$4" --argjson at "$5" \
  '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: (if $turn == "settled" then "background" else null end),
    background: $bg, reply: {text: $r, at: $at}, prompt: {at: 1}, turn_at: ($at - 5)}' >"$KLEPSYDRA_DIR/fleet/$SID.json"; }
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
p=$(backpane keeper); state keeper '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching the TIGRIS job." "$noon"
mover "$noon"
check "#198: a finished turn with a background shell is not moved at once" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/keeper.log")" "0 0"
mover "$((noon + 240))"
check "#198: nor asked before the preferred account has had room for 5 min" "$(grep -c '^SUBMIT' "$work/keeper.log")" "0"
mover "$((noon + 300))"
check "#198: then it is asked to save, stop its background work and answer READY-TO-MOVE" \
  "$(grep -c '^SUBMIT Your preferred account, Personal, has room again.*first line is READY-TO-MOVE alone' "$work/keeper.log")" "1"
check "#198: the request is logged, not urgent while Heph's account has room" \
  "$(jq -r 'select(.message | startswith("asked to save")) | [.pane, .from, .to, .urgent, .delivery] | join(" ")' "$FLEET_LOG")" "$p RIT Personal 0 sent"
mover "$((noon + 360))"
check "#198: asked once, not every pass" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/keeper.log")" "0 1"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 200))"
mover "$((noon + 420))"
check "#198: a READY-TO-MOVE from before the request does not move it" "$(wc -c <"$work/moved")" "0"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 410))"
jq -c ".turn_at = $((noon + 415))" "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
mover "$((noon + 425))"
check "#198 review 2: nor one a later turn, ended with no reply, left standing" "$(wc -c <"$work/moved")" "0"
reply_live "$p" running '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 430))"
mover "$((noon + 440))"
check "#198: nor one whose turn still runs" "$(wc -c <"$work/moved")" "0"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Saved and pushed. READY-TO-MOVE" "$((noon + 430))"
mover "$((noon + 435))"
check "#198: a READY-TO-MOVE that ends a line, not alone on the first, does not move it" "$(wc -c <"$work/moved")" "0"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Not yet: the TIGRIS job still runs, so I am not READY-TO-MOVE." "$((noon + 430))"
mover "$((noon + 440))"
check "#198: a reply that only mentions READY-TO-MOVE does not move it" "$(wc -c <"$work/moved")" "0"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' $'READY-TO-MOVE once job 4411 ends.\nIt has an hour left.' "$((noon + 430))"
mover "$((noon + 450))"
check "#198: nor a first line that goes on past it" "$(wc -c <"$work/moved")" "0"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' $'**READY-TO-MOVE**\nSaved IMPL.md and pushed; stopped w1.' "$((noon + 430))"
mover "$((noon + 480))"
check "#198: it moves on a first line of READY-TO-MOVE at a finished turn" "$(head -2 "$work/moved" | tr '\n' ' ')" "$work/cfg-a keeper "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# The preferred account's reading can still show room minutes after a weekly
# limit was seen on it. No ask while the limit stands; and a move that meets
# the limit anyway tells the worker to carry on.
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
p=$(backpane stale); state stale '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mark_limited a $((noon + 3600))
mover "$noon"; mover "$((noon + 300))"
check "#319: no move-back ask while a limit seen on the preferred account stands" "$(grep -c '^SUBMIT' "$work/stale.log")" "0"
rm -rf -- "${FLEET_STATE:?}/limited"
cat >"$work/launch-limited.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$@" >"$work/moved"
echo "pane=%995 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=blocked-by-limit"
EOF
chmod +x "$work/launch-limited.sh"
mover "$((noon + 600))"; mover "$((noon + 900))"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 930))"
LAUNCH="$work/launch-limited.sh" FLEET_NOW=$((noon + 960)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#319: a move back whose brief meets the limit tells the stopped worker to carry on where it is" \
  "$(grep -c '^SUBMIT The move back to Personal did not happen: its brief met the usage limit there. Carry on here' "$work/stale.log") $(logged "told the worker to carry on: the move back did not happen")" "1 $p "
check "#322 review 1: and the account it met the limit on reads full for new launches too" \
  "$([[ -e $FLEET_STATE/limited/a.five ]] && echo marked) $(best_account "$((noon + 1000))")" "marked $work/cfg-b"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# A worker asked, that declined, then finished a turn of its own,
# was never stopped for the move: a failed move back sends it no note.
rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"; : >"$work/moved"
reading a Personal 10 5000
p=$(backpane dec); state dec '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mover "$noon"; mover "$((noon + 300))"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Not yet: the TIGRIS job still runs." "$((noon + 310))"
mover "$((noon + 320))"
done_live "$p" "done" '[]'
LAUNCH="$work/launch-limited.sh" FLEET_NOW=$((noon + 1500)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#322 review 1: a worker that declined and later finished a turn gets no carry-on note when the move fails" \
  "$(head -1 "$work/moved") $(grep -c '^SUBMIT The move back' "$work/dec.log")" "$work/cfg-a 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# A worker that did as asked (stopped its shells, so its turn
# reads as done, and answered READY-TO-MOVE) gets the note when the new
# session never starts (3); it is not asked again within the hour; and a note
# it cannot take (busy) is logged as not delivered.
rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"; : >"$FLEET_LOG"
reading a Personal 10 5000
cat >"$work/launch-nd.sh" <<EOF
#!/usr/bin/env bash
echo "pane=%993 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=NOT-DELIVERED"
EOF
chmod +x "$work/launch-nd.sh"
p=$(backpane rtm); state rtm '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mover "$noon"; mover "$((noon + 300))"
# It answers half an hour after the ask (it saved and pushed first), so the
# note's hour and the ask's differ.
jq -c -n --arg p "$p" --argjson at "$((noon + 2100))" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null,
  background: [], reply: {text: "READY-TO-MOVE", at: $at}, prompt: {at: 1}, turn_at: ($at - 5)}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
LAUNCH="$work/launch-nd.sh" FLEET_NOW=$((noon + 2130)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#322 review 2: a worker that stopped its shells and answered READY-TO-MOVE is told to carry on when the new session never starts" \
  "$(grep -c '^SUBMIT The move back to Personal did not happen: the new session did not start. Carry on here' "$work/rtm.log")" "1"
# It carries on, with a shell running again: only the hour's gate keeps the ask away.
reply_live "$p" settled '[{"id": "w2", "kind": "bash"}]' "Carrying on here." "$((noon + 2200))"
mover "$((noon + 300 + 3600 + 60))"
check "#322 review 3: and it is not asked again within the hour of the note, though the ask's hour has passed" "$(grep -c '^SUBMIT Your preferred account' "$work/rtm.log")" "1"
mover "$((noon + 2130 + 3600 + 10))"
check "#322 review 3: an hour after the note it is asked again" "$(grep -c '^SUBMIT Your preferred account' "$work/rtm.log")" "2"
jq -c -n --arg p "$p" --argjson at "$((noon + 5800))" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null,
  background: [], reply: {text: "READY-TO-MOVE", at: $at}, prompt: {at: 1}, turn_at: ($at - 5)}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
# The launch leaves the old pane busy (a turn started meanwhile), so the note cannot go in.
cat >"$work/launch-busy.sh" <<EOF
#!/usr/bin/env bash
printf '%s' '{"above":["working"],"busy":true,"on_submit":"none"}' >"$work/rtm.json"; sleep 1
echo "pane=%992 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=blocked-by-limit"
EOF
chmod +x "$work/launch-busy.sh"
LAUNCH="$work/launch-busy.sh" FLEET_NOW=$((noon + 5900)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#322 review 2: a carry-on note the worker cannot take is logged as not delivered" \
  "$(grep -c 'the carry-on note did not reach the worker' "$FLEET_LOG") $(grep -c 'told the worker to carry on: the move back did not happen' "$FLEET_LOG")" "1 1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# A worker that stopped for the move after its preferred account
# lost its room (a limit seen there, or a hold from another worker's failed
# move) is told to carry on once, and that READY-TO-MOVE no longer moves it.
for room_gone in limit hold; do
  rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"; : >"$FLEET_LOG"; : >"$work/moved"
  reading a Personal 10 5000
  p=$(backpane "gone$room_gone"); state "gone$room_gone" '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
  reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
  mover "$noon"; mover "$((noon + 300))"
  if [[ $room_gone == limit ]]; then
    mark_limited a "$((noon + 86400))" seven
  else
    printf 'a %s %s\n' "$(reading_mtime a)" "$((noon + 320))" >"$FLEET_STATE/back-hold"
  fi
  # Its shell is still listed (the hook has not seen it stop), so only the
  # READY-TO-MOVE, never a finished turn, could move it later.
  reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 330))"
  # A note never goes into a busy screen; it waits for the next idle pass.
  state "gone$room_gone" '{"above":["working"],"busy":true,"on_submit":"none"}'
  mover "$((noon + 345))"
  check "#322 review 4 ($room_gone): no carry-on note while its screen is busy" "$(grep -c '^SUBMIT The move back' "$work/gone$room_gone.log")" "0"
  state "gone$room_gone" '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
  mover "$((noon + 360))"
  check "#322 review 3 ($room_gone): a worker that stopped for the move is told to carry on when the account loses its room first" \
    "$(grep -c '^SUBMIT The move back to Personal did not happen: it has no room any more. Carry on here' "$work/gone$room_gone.log") $(jq -r 'select(.message | startswith("told the worker to carry on")) | .why' "$FLEET_LOG")" "1 room"
  rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold"
  mover "$((noon + 1300))"
  check "#322 review 3 ($room_gone): told once, and its old READY-TO-MOVE moves nothing once the room is back" \
    "$(grep -c '^SUBMIT The move back' "$work/gone$room_gone.log") $(wc -c <"$work/moved")" "1 0"
  t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
done
# The room path's guards. The asked stamp comes from the
# service's saved state (fields: pane, rc label, asked), as after a restart.
asked_on_record() { # PANE ASKED RC_LABEL
  { printf '#server %s\n' "$(t display-message -p '#{pid}')"; printf '%s\x1f\x1f\x1f%s\x1f\x1f\x1f\x1f\x1f\x1f%s\x1f\n' "$1" "$3" "$2"; } >"$FLEET_STATE/resume-state"
}
room_fresh() { rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"; : >"$work/moved"; : >"$FLEET_LOG"; }
# Heph is never told to carry on: his move back has its own path.
room_fresh; reading a Personal 10 5000; reading b RIT 10 4000
q=$(pane hephroom '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on"}'); settle
printf '%s\n' "$q" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
mark_limited b "$((noon + 86400))" seven
asked_on_record "$q" "$((noon + 300))" Personal
reply_live "$q" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 330))"
mover "$((noon + 360))"; mover "$((noon + 1300))"
check "#322 review 4: Heph, asked and READY-TO-MOVE when his preferred account loses its room, gets no carry-on note" \
  "$(grep -c '^SUBMIT The move back' "$work/hephroom.log")" "0"
t kill-window -t "$q" 2>/dev/null; rm -f "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.config"
# A worker already on its preferred account has nowhere to move back to.
room_fresh; reading a Personal 10 5000
q=$(pane onpref '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'); settle
printf '%s\tonpref\t%s\t%s\t/w\t%s\n' "$q" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mark_limited a "$((noon + 86400))" seven
asked_on_record "$q" "$((noon + 300))" Personal
reply_live "$q" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 330))"
mover "$((noon + 360))"; mover "$((noon + 1300))"
check "#322 review 4: a worker on its preferred account gets no carry-on note when that account loses its room" \
  "$(grep -c '^SUBMIT The move back' "$work/onpref.log")" "0"
t kill-window -t "$q" 2>/dev/null; : >"$REGISTRY"
# A worker at a limit of its own waits for its reset, not for a note.
room_fresh; reading a Personal 10 5000
p=$(backpane ownlim); state ownlim '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mover "$noon"; mover "$((noon + 300))"
mark_limited a "$((noon + 86400))" seven
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 330))"
state ownlim '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""],"on_submit":"none"}'
mover "$((noon + 360))"; mover "$((noon + 1300))"
check "#322 review 4: a worker at a limit of its own gets no carry-on note" \
  "$(grep -c '^SUBMIT The move back' "$work/ownlim.log")" "0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
# The limit hold and the pass's state go with it, as the cases below expect a fresh start.
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -rf -- "${FLEET_STATE:?}/limited"; rm -f -- "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"

# A turn that starts while the fresh session launches (a background task's
# notification) keeps the old pane.
cat >"$work/launch-turn.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$@" >"$work/moved"
jq -c '.turn_at = 999999999999' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
echo "pane=%996 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-turn.sh"
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
p=$(backpane notified); state notified '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mover "$noon"; mover "$((noon + 300))"
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "READY-TO-MOVE" "$((noon + 330))"
LAUNCH="$work/launch-turn.sh" FLEET_NOW=$((noon + 360)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#198 review 1: a turn begun during the launch keeps the old pane" \
  "$(logged "the old pane changed while its fresh session launched")$(grep -c 'SUBMIT /exit' "$work/notified.log")" "$p 0"
check "#322 review 3: and the stopped worker, now in a turn of its own, gets no carry-on note (4)" \
  "$(grep -c '^SUBMIT The move back' "$work/notified.log")" "0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# Room that goes away while the worker waits starts its 5 min again.
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
p=$(backpane flap); state flap '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
mover "$noon"
reading a Personal 60 5000; mover "$((noon + 100))"
reading a Personal 10 5000; mover "$((noon + 200))"; mover "$((noon + 320))"
check "#198 review 1: room that went away starts the 5 min again" "$(grep -c '^SUBMIT' "$work/flap.log")" "0"
mover "$((noon + 500))"
check "#198 review 1: and it is asked 5 min after room came back" "$(grep -c '^SUBMIT' "$work/flap.log")" "1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

# Heph keeps his background work: he is never asked.
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
q=$(pane hephbg '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on"}'); settle
reply_live "$q" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
printf '%s\n' "$q" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
# The first pass turns Remote Control on; the 5 min count from the second.
mover "$noon"; mover "$((noon + 300))"; mover "$((noon + 700))"; mover "$((noon + 800))"
check "#198 review 1: Heph with background work is never asked, once Remote Control is on" \
  "$(grep -c 'RC REQUESTED' "$work/hephbg.log") $(grep '^SUBMIT' "$work/hephbg.log" | grep -vc remote-control) $(wc -c <"$work/moved")" "1 0 0"
t kill-window -t "$q" 2>/dev/null; rm -f "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.config"

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
reading b RIT 80 4000
printf '%s\n' "$work/cfg-b" >"$FLEET_STATE/orchestrator.config"
p=$(backpane hurry); state hurry '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "agent"}]' "Waiting on a subagent." "$noon"
mover "$noon"; mover "$((noon + 300))"
check "#198: urgent while it borrows Heph's account and that one has under 30% room" \
  "$(grep -c '^SUBMIT Urgent: the orchestrator' "$work/hurry.log") $(jq -r 'select(.message | startswith("asked to save")) | .urgent' "$FLEET_LOG")" "1 1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
: >"$FLEET_LOG"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
p=$(backpane calm); state calm '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "agent"}]' "Waiting on a subagent." "$noon"
mover "$noon"; mover "$((noon + 300))"
check "#198 review 1: not urgent once Heph runs on the other account" \
  "$(grep -c '^SUBMIT Your preferred' "$work/calm.log") $(jq -r 'select(.message | startswith("asked to save")) | .urgent' "$FLEET_LOG")" "1 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"; rm -f "$FLEET_STATE/orchestrator.config"
reading b RIT 10 4000

: >"$work/moved"; rm -f "$FLEET_STATE/resume-state" "$FLEET_STATE/back-room-since"
p=$(backpane typing); state typing '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none"}'
reply_live "$p" settled '[{"id": "w1", "kind": "bash"}]' "Watching." "$noon"
t send-keys -t "$p" -l "AJ: hold on"; settle
mover "$noon"; mover "$((noon + 300))"
check "#198: never asked over a line AJ is typing" "$(grep -c '^SUBMIT' "$work/typing.log")" "0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

reading a Personal 60 5000
p=$(backpane low)
mover "$noon"; mover "$((noon + 60))"
check "not while the preferred account has under 50% room" "$(wc -c <"$work/moved")" "0"
t kill-window -t "$p"; : >"$REGISTRY"
reading a Personal 10 5000

launcher() { # NAME BRIEF-RESULT: a launch that counts its tries in $work/tries
  # shellcheck disable=SC2016 # $FLEET_ACCOUNT is the launcher's own, at its run
  printf '#!/usr/bin/env bash\necho try >>"%s"\necho "pane=%%995 session=x account=$FLEET_ACCOUNT avail=1MiB brief=%s"\n' "$work/tries" "$2" >"$work/$1"
}
launcher launch-fail.sh NOT-DELIVERED; launcher launch-limit.sh blocked-by-limit
failer() { LAUNCH="$work/${2:-launch-fail.sh}" FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW [LAUNCHER]
: >"$work/tries"; rm -f "$FLEET_STATE/back-hold"
p=$(backpane flaky)
failer "$noon"; failer "$((noon + 60))"; failer "$((noon + 120))"
check "a failed move back is not retried for 15 min, across service restarts" "$(wc -l <"$work/tries") $(grep -c '^SUBMIT' "$work/flaky.log")" "1 0"
failer "$((noon + 60 + 900))"
check "then it is, and a failure that is not a limit holds no account" "$(wc -l <"$work/tries") $([[ -e $FLEET_STATE/back-hold ]] && echo held)" "2 "
t kill-window -t "$p"; : >"$REGISTRY"

: >"$work/tries"; rm -f "$FLEET_STATE/resume-state"
p=$(backpane limited1)
failer "$noon" launch-limit.sh; failer "$((noon + 60))" launch-limit.sh
check "a move back the account answers with a limit holds the account" "$(wc -l <"$work/tries") $(cut -d' ' -f1 "$FLEET_STATE/back-hold")" "1 a"
t kill-window -t "$p"; : >"$REGISTRY"
p=$(backpane limited2)
failer "$((noon + 120))" launch-limit.sh; failer "$((noon + 180))" launch-limit.sh
check "review 1: so another pane does not try it until the account publishes a newer reading" "$(wc -l <"$work/tries")" "1"
reading a Personal 10 6000
failer "$((noon + 240))" launch-limit.sh
check "then it does" "$(wc -l <"$work/tries")" "2"
t kill-window -t "$p"; : >"$REGISTRY"
p=$(backpane limited3)
failer "$((noon + 300))" launch-limit.sh; failer "$((noon + 360))" launch-limit.sh
check "review 2: held again, with no newer reading" "$(wc -l <"$work/tries")" "2"
failer "$((noon + 240 + 1800))" launch-limit.sh
check "review 2: the hold lasts BACK_HOLD_S (30 min) at most, from its last refusal (noon + 240)" "$(wc -l <"$work/tries")" "3"
t kill-window -t "$p"; : >"$REGISTRY"; rm -f "$FLEET_STATE/back-hold" "$FLEET_STATE/resume-state"

: >"$work/tries"
p=$(backpane lagging); state lagging '{"above":["⏺ Done. done 11:50 AM"],"busy":true}'
failer "$noon"; failer "$((noon + 60))"
check "review 2: not while the screen shows a turn running, even if the session's file says done" "$(wc -l <"$work/tries")" "0"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; rm -f "$FLEET_STATE/resume-state"
p=$(pane limback "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
done_live "$p"
printf '%s\tlimback\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-b" >"$REGISTRY"
reading b RIT 100 4000
failer "$noon"
check "review 2: a limited pane is not moved back, its limit path takes it" "$(jq -r --arg p "$p" 'select(.pane == $p and (.message == "moved back to the preferred account" or .message == "could not move back to the preferred account; trying again later")) | .pane' "$FLEET_LOG") $(jq -r --arg p "$p" 'select(.message == "limit seen" and .pane == $p) | .pane' "$FLEET_LOG")" " $p"
t kill-window -t "$p"; : >"$REGISTRY"; reading b RIT 10 4000; rm -f "$FLEET_STATE/resume-state"

p=$(backpane away)
check "review 2: fleet doctor names a pane left away from its preferred account" \
  "$(bash "$here/doctor.sh" 2>/dev/null | grep 'preferred accounts' | cut -c1-61)" "warn preferred accounts: on another account while their own h"
printf 'max %s 0\n' "$work/cfg-a" >"$work/doc-cap.conf"
check "nor while that account runs all the workers it may" "$(FLEET_CAP_CONF="$work/doc-cap.conf" bash "$here/doctor.sh" 2>/dev/null | grep -c '^ok *preferred accounts')" "1"
reading a Personal 60 5000
check "and not while that account is short of room" "$(bash "$here/doctor.sh" 2>/dev/null | grep -c '^ok *preferred accounts')" "1"
reading a Personal 10 5000
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; rm -f "$FLEET_STATE/resume-state"
p=$(backpane phoned)
cat >"$work/launch-phoned.sh" <<EOF
#!/usr/bin/env bash
jq -c '.prompt.at = 5' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
echo "pane=%995 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
LAUNCH="$work/launch-phoned.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
LAUNCH="$work/launch-phoned.sh" FLEET_NOW=$((noon + 60)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 2: a prompt the worker took during its move back (a phone message) keeps the old pane" \
  "$(grep -c 'SUBMIT /exit' "$work/phoned.log") $(jq -r --arg p "$p" 'select(.message | startswith("the old pane changed while")) | .pane' "$FLEET_LOG") $(cut -f1 "$REGISTRY")" "0 $p $p"
t kill-window -t "$p"; : >"$REGISTRY"; rm -f "$FLEET_STATE/resume-state"

echo "two accounts: Heph's preferred account is the other end (#175)"
: >"$work/moved"; : >"$FLEET_LOG"; rm -f "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
h=$(pane hephback '{"above":["⏺ Done. done 11:50 AM"]}'); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; done_live "$h"
hmove "$noon"; hmove "$((noon + 60))"
check "Heph on the workers' first account moves back to his own, the last, once it has room, at a finished turn" \
  "$(head -2 "$work/moved" | tr '\n' ' ')$(cat "$FLEET_STATE/orchestrator.config") $(grep -c 'moved back to its preferred account, RIT' "$work/moved-brief")" "$work/cfg-b heph $work/cfg-b 1"
check "logged as the orchestrator's" "$(jq -r 'select(.message == "moved back to the preferred account") | .orchestrator' "$FLEET_LOG")" "1"
t kill-window -t "$h" 2>/dev/null
: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
printf '%s\n' "$work/cfg-b" >"$FLEET_STATE/orchestrator.config"
h=$(pane hephhome '{"above":["⏺ Done. done 11:50 AM"]}'); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; done_live "$h"
hmove "$noon"; hmove "$((noon + 60))"
check "Heph already on his own account stays" "$(wc -c <"$work/moved")" "0"
t kill-window -t "$h" 2>/dev/null

echo "two accounts: Heph's pane watcher never holds his move back (#215)"
heph_away() { # BACKGROUND-JSON: Heph on the workers' account, his turn over with that background work
  : >"$work/moved"; : >"$FLEET_LOG"; rm -f "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
  printf '%s\n' "$work/cfg-a" >"$FLEET_STATE/orchestrator.config"
  h=$(pane hephwatch '{"above":["⏺ Done. done 11:50 AM"]}'); settle
  printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; done_live "$h" working "$1"
  jq -c '.reason = "background"' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
}
w=$(pane watched '{"above":["⏺ ok"]}'); settle
w2=$(pane watched2 '{"above":["⏺ ok"]}'); settle
printf '%s\tw\t%s\tsid-w\t/w\t%s\n%s\tw2\t%s\tsid-w2\t/w\t%s\n' "$w" "$work/brief.src" "$work/cfg-b" "$w2" "$work/brief.src" "$work/cfg-b" >"$REGISTRY"
heph_away "[{\"id\":\"b1\",\"kind\":\"shell\",\"at\":1,\"watcher\":true,\"watch\":[\"$w2\",\"%9999\"]}]"
hmove "$noon"; hmove "$((noon + 60))"
check "Heph whose only background work is his pane watcher moves back at a finished turn" \
  "$(head -2 "$work/moved" | tr '\n' ' ')$(cat "$FLEET_STATE/orchestrator.config")" "$work/cfg-b heph $work/cfg-b"
ww=$(printf '%s\n' "$w" "$w2" | sort | paste -sd' ')
check "#444: and his successor is told to start the watcher again on the panes it watched still live, joined with every live registered one" \
  "$(grep -c "^The last orchestrator's pane watcher stopped with its session. Start it again in the background now: bash $FLEET_STATE/watch-panes.sh $ww\$" "$work/moved-brief")" "1"
check "the note's watcher line is logged with its panes and where they came from" \
  "$(jq -r 'select(.message == "orchestrator move note written") | "\(.watchers) \(.watch_panes) \(.panes_from)"' "$FLEET_LOG" | head -1)" "1 $ww watched+registered"
t kill-window -t "$h" 2>/dev/null
heph_away '[{"id":"b1","kind":"shell","at":1,"watcher":true}]'
hmove "$noon"; hmove "$((noon + 60))"
check "#215 review: a watcher recorded before its panes were: every live registered pane" \
  "$(jq -r 'select(.message == "orchestrator move note written") | "\(.watch_panes) \(.panes_from)"' "$FLEET_LOG" | head -1)" "$ww watched+registered"
t kill-window -t "$h" 2>/dev/null
heph_away '[{"id":"b1","kind":"shell","at":1,"watcher":true},{"id":"b2","kind":"shell","at":2}]'
hmove "$noon"; hmove "$((noon + 60))"; hmove "$((noon + 120))"
check "a watcher beside other background work keeps Heph where he is" "$(wc -c <"$work/moved") $(cat "$FLEET_STATE/orchestrator.config")" "0 $work/cfg-a"
check "logged once, with what held him" \
  "$(jq -r 'select(.message == "orchestrator stays: background work other than pane watchers is running") | "\(.watchers) \(.to)"' "$FLEET_LOG")" "1 RIT"
hmove "$((noon + 3000))"; hmove "$((noon + 6000))"
check "#1048: and not again while it lasts, however long" \
  "$(jq -r 'select(.message == "orchestrator stays: background work other than pane watchers is running") | .pane' "$FLEET_LOG" | wc -l)" "1"
done_live "$h"; hmove "$((noon + 6060))"; hmove "$((noon + 6120))"
check "#1048: once his work is over and he moves, one line says how often it held him" \
  "$(jq -r 'select(.repeated == "fleet.orchestrator.move.held") | "\(.times) \(.pane)"' "$FLEET_LOG") $(head -1 "$work/moved")" "4 $h $work/cfg-b"
t kill-window -t "$h" 2>/dev/null
heph_away '[{"id":"a1","kind":"agent","at":1,"async":true,"watcher":true}]'
hmove "$noon"; hmove "$((noon + 60))"
check "a background agent is never taken for a watcher" "$(wc -c <"$work/moved")" "0"
t kill-window -t "$h" 2>/dev/null; t kill-window -t "$w" 2>/dev/null; t kill-window -t "$w2" 2>/dev/null; : >"$REGISTRY"
rm -f "$FLEET_STATE/orchestrator."* "$FLEET_STATE/resume-state" "$KLEPSYDRA_DIR/fleet/$SID.json"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "two accounts: review round 1"
login a; login b; reading a Personal 100 5000; reading b RIT 10 4000
: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane rb "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\trb\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
cat >"$work/launch-rb.sh" <<EOF
#!/usr/bin/env bash
# A move launch during which AJ types into the old pane; it repoints the row, account too, as launch.sh does.
tmux -L "$FLEET_SOCK" send-keys -t "$p" -l "AJ: wait"
sleep 1
sed -i "s|^$p\t\(.*\)\t$work/cfg-a\$|%995\t\1\t$work/cfg-b|" "$REGISTRY"
echo "pane=%995 session=x account=$work/cfg-b avail=1MiB brief=started"
EOF
LAUNCH="$work/launch-rb.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 2: a move AJ undid points the row back at the old pane and its own account" "$(cut -f1,4,6 "$REGISTRY")" "$p	$SID	$work/cfg-a"
: >"$work/moved"
LAUNCH="$work/launch-move.sh" FLEET_NOW=$((noon + 60)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 5: and it waits before launching again" "$(wc -c <"$work/moved")" "0"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"
p=$(pane nd "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tnd\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
printf '%s' '{"above":["Claude Code"]}' >"$work/ndnew.json"; : >"$work/ndnew.log"
cat >"$work/launch-nd.sh" <<EOF
#!/usr/bin/env bash
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/ndnew.json $work/ndnew.log")
sed -i "s|^$p\t\(.*\)\t$work/cfg-a\$|\$new\t\1\t$work/cfg-b|" "$REGISTRY"
echo "pane=\$new session=x account=$work/cfg-b avail=1MiB brief=NOT-DELIVERED"
EOF
t send-keys -t "$p" -l "AJ: keep this"; settle
resume "$noon"
LAUNCH="$work/launch-nd.sh" FLEET_NOW=$((noon + 60)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 3: a brief that never started leaves the old pane, AJ's line and the row as they were" \
  "$(grep -c '^SUBMIT' "$work/nd.log") [$(input_text "$(screen "$p")")] $(cut -f1,6 "$REGISTRY")" "0 [AJ: keep this] $p	$work/cfg-a"
check "and the new pane is exited" "$(grep -c 'SUBMIT /exit' "$work/ndnew.log")" "1"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane sentit "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tsentit\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t send-keys -t "$p" -l "AJ: do the footer"; settle
FLEET_NOW=$noon MOVE_MIN_S=999999 bash "$here/resume-at-reset.sh" --once 2>/dev/null
state sentit "{\"above\":[\"⏺ Done. done 11:50 AM\",\"❯ AJ: do the footer\",\"$LIMIT\"],\"clear\":true}"
mover "$((noon + 60))"
check "review 4: a line AJ sent into the limit is carried: the session never acted on it" "$(grep -c '^AJ: do the footer$' "$work/moved-brief")" "1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane pasted "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tpasted\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t load-buffer -b x "$work/three.txt"; t paste-buffer -p -d -b x -t "$p"; settle
mover "$noon"; mover "$((noon + 60))"
check "review 4: a pasted block is not moved, and the log says why" "$(wc -c <"$work/moved") $(logged 'pasted block cannot be carried' | wc -w)" "0 1"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane between "{\"above\":[\"⏺ Done. done 11:50 AM\",\"❯ AJ: sent between two passes\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tbetween\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"
check "review 2, 4: a line AJ sent between two passes, answered only by the limit, is carried" "$(grep -c '^AJ: sent between two passes$' "$work/moved-brief")" "1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane midpaste "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tmidpaste\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t send-keys -t "$p" -l "see "; t load-buffer -b x "$work/three.txt"; t paste-buffer -p -d -b x -t "$p"; settle
mover "$noon"; mover "$((noon + 60))"
check "review 2, 4: a paste in the middle of a line is not moved either" "$(wc -c <"$work/moved") $(logged 'pasted block cannot be carried' | wc -w)" "0 1"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"
p=$(pane pastesent "{\"above\":[\"⏺ Done. done 11:50 AM\",\"❯ [Pasted text #1 +3 lines]\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tpastesent\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"
check "review 4: a paste AJ sent into the limit keeps the pane for its reset" "$(wc -c <"$work/moved") $(events pastesent | grep -c 'SUBMIT /exit')" "0 0"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"
p=$(pane stuck "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tstuck\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
printf '%s' '{"above":["Claude Code"],"input":"the brief, pasted and never sent"}' >"$work/stucknew.json"; : >"$work/stucknew.log"
cat >"$work/launch-stuck.sh" <<EOF
#!/usr/bin/env bash
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/stucknew.json $work/stucknew.log")
"$work/drawn.sh" "\$new" 'the brief, pasted and never sent'
sed -i "s|^$p\t\(.*\)\t$work/cfg-a\$|\$new\t\1\t$work/cfg-b|" "$REGISTRY"
echo "pane=\$new session=x account=$work/cfg-b avail=1MiB brief=NOT-DELIVERED"
EOF
LAUNCH="$work/launch-stuck.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 2C: a new pane whose brief sits unsent in its box is cleared and exited, never left running" "$(grep -c 'SUBMIT /exit' "$work/stucknew.log") $(grep -c 'SUBMIT the brief' "$work/stucknew.log")" "1 0"
t kill-window -t "$p"; : >"$REGISTRY"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "two accounts: moves side by side, retried, and before the limit (#187)"
login a; login b; reading a Personal 100 5000; reading b RIT 10 4000
: >"$FLEET_LOG"; : >"$work/par-starts"; rm -f "$FLEET_STATE/resume-state"
SID2=22222222-2222-4333-8444-555555555555
p1=$(pane par1 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); p2=$(pane par2 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p1"; jq -c -n --arg p "$p2" '{v: 1, session_id: "y", ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$SID2.json"
printf '%s\tpar1\t%s\t%s\t/w\t%s\n%s\tpar2\t%s\t%s\t/w\t%s\n' "$p1" "$work/brief.src" "$SID" "$work/cfg-a" "$p2" "$work/brief.src" "$SID2" "$work/cfg-a" >"$REGISTRY"
cat >"$work/launch-par.sh" <<EOF
#!/usr/bin/env bash
# A launch that takes 5 s, as a slow start would.
date +%s.%N >>"$work/par-starts"
sleep 5
echo "pane=%99\$\$ session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
LAUNCH="$work/launch-par.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#187: two limited panes start their moves in one pass, side by side" \
  "$(wc -l <"$work/par-starts") $(sort -n "$work/par-starts" | awk 'NR == 1 { a = $1 } END { print ($1 - a < 3) }')" "2 1"
check "and both are moved" "$(logged 'moved to the other account at a limit' | wc -w)" "2"
t kill-window -t "$p1" 2>/dev/null; t kill-window -t "$p2" 2>/dev/null; rm -f "$KLEPSYDRA_DIR/fleet/$SID2.json"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; : >"$work/nd2-calls"; rm -f "$FLEET_STATE/resume-state"
p=$(pane retry "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tretry\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
printf '%s' '{"above":["Claude Code"]}' >"$work/ndnew.json"; : >"$work/ndnew.log"
nd2() { # a launch for pane $p whose brief never starts: it opens a pane, repoints the row, says NOT-DELIVERED
  cat >"$work/launch-nd2.sh" <<EOF
#!/usr/bin/env bash
echo x >>"$work/nd2-calls"
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/ndnew.json $work/ndnew.log")
sed -i "s|^$p\t\(.*\)\t$work/cfg-a\$|\$new\t\1\t$work/cfg-b|" "$REGISTRY"
echo "pane=\$new session=x account=$work/cfg-b avail=1MiB brief=NOT-DELIVERED"
EOF
}
nd2
LAUNCH="$work/launch-nd2.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#187: a move whose brief never started is tried again at the next pass" "$(logged 'trying again next pass' | wc -w)" "1"
mover "$((noon + 60))"
check "and that try moves it" "$(head -2 "$work/moved" | tr '\n' ' ')" "$work/cfg-b retry "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; : >"$work/nd2-calls"; rm -f "$FLEET_STATE/resume-state"
p=$(pane retry "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tretry\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
nd2
LAUNCH="$work/launch-nd2.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
LAUNCH="$work/launch-nd2.sh" FLEET_NOW=$((noon + 60)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
mover "$((noon + 120))"
check "two failures in a row wait 15 min before the next try" "$(wc -l <"$work/nd2-calls") $(wc -c <"$work/moved") $(logged 'trying again in 15 min' | wc -w)" "2 0 1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
reading a Personal 96 5000
p=$(pane pre '{"above":["⏺ Done. done 11:50 AM"]}'); settle
done_live "$p"
printf '%s\tpre\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"; mover "$((noon + 60))"
check "#187: a worker whose account has used 96% moves at a finished turn, before the limit" "$(head -2 "$work/moved" | tr '\n' ' ')" "$work/cfg-b pre "
check "its brief says why" "$(grep -c 'was near its usage limit on one account (4% of its five-hour window left)' "$work/moved-brief")" "1"
check "logged" "$(logged 'moved before the limit')" "$p "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane prebusy '{"above":["⏺ working"],"busy":true}'); settle
done_live "$p" working
printf '%s\tprebusy\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"; mover "$((noon + 60))"
check "not while its turn runs" "$(wc -c <"$work/moved") $(grep -cE 'ESC|INTERRUPTED|SUBMIT' "$work/prebusy.log")" "0 0"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane pretyped '{"above":["⏺ Done. done 11:50 AM"]}'); settle
done_live "$p"
printf '%s\tpretyped\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t send-keys -t "$p" -l "AJ: half a thought"; settle
mover "$noon"; mover "$((noon + 60))"
check "nor over a line AJ is typing" "$(wc -c <"$work/moved") [$(input_text "$(screen "$p")")]" "0 [AJ: half a thought]"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
reading a Personal 90 5000
p=$(pane prelow '{"above":["⏺ Done. done 11:50 AM"]}'); settle
done_live "$p"
printf '%s\tprelow\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$noon"; mover "$((noon + 60))"
check "nor at 90% used" "$(wc -c <"$work/moved")" "0"
t kill-window -t "$p"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/par-starts"; rm -f "$FLEET_STATE/resume-state"
p=$(pane marked "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"],\"exit_on_exit\":true}"); settle
live "$p"
printf '%s\tmarked\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mkdir -p "$FLEET_STATE/launching"; : >"$FLEET_STATE/launching/$p"
LAUNCH="$work/launch-par.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 1: a pane still being started (launching/ mark) is left alone" "$(wc -l <"$work/par-starts") $(has " $(logged 'limit seen')" " $p ")" "0 no"
rm -f "$FLEET_STATE/launching/$p"
cat >"$work/launch-slow3.sh" <<EOF
#!/usr/bin/env bash
date +%s.%N >>"$work/par-starts"
sleep 3
echo "pane=%99\$\$ session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
LAUNCH="$work/launch-slow3.sh" FLEET_NOW=$noon POLL_S=1 timeout 40 bash "$here/resume-at-reset.sh" 2>/dev/null &
svc=$!
for _ in $(seq 60); do [[ -n $(logged 'moved to the other account at a limit') ]] && break; sleep 0.5; done
sleep 2.5 # two more passes, which must not launch again
kill "$svc" 2>/dev/null; wait "$svc" 2>/dev/null
check "review 1: passes while its move runs leave the pane alone: one launch, then moved" \
  "$(wc -l <"$work/par-starts") $(logged 'moved to the other account at a limit' | wc -w)" "1 1"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/par-starts"; rm -f "$FLEET_STATE/resume-state"
SID3=33333333-2222-4333-8444-555555555555
q1=$(pane cap1 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"],\"exit_on_exit\":true}"); q2=$(pane cap2 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"],\"exit_on_exit\":true}"); q3=$(pane cap3 "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"],\"exit_on_exit\":true}"); settle
live "$q1"
jq -c -n --arg p "$q2" '{v: 1, session_id: "y", ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$SID2.json"
jq -c -n --arg p "$q3" '{v: 1, session_id: "z", ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$SID3.json"
printf '%s\tcap1\t%s\t%s\t/w\t%s\n%s\tcap2\t%s\t%s\t/w\t%s\n%s\tcap3\t%s\t%s\t/w\t%s\n' \
  "$q1" "$work/brief.src" "$SID" "$work/cfg-a" "$q2" "$work/brief.src" "$SID2" "$work/cfg-a" "$q3" "$work/brief.src" "$SID3" "$work/cfg-a" >"$REGISTRY"
LAUNCH="$work/launch-slow3.sh" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 1: at most two moves at once (each starts a session beside the old); the third waits a pass" \
  "$(wc -l <"$work/par-starts") $(logged 'move put off to a later pass' | wc -w)" "2 1"
for q in "$q1" "$q2" "$q3"; do t kill-window -t "$q" 2>/dev/null; done
rm -f "$KLEPSYDRA_DIR/fleet/$SID2.json" "$KLEPSYDRA_DIR/fleet/$SID3.json"; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/nd2-calls"; rm -f "$FLEET_STATE/resume-state"
p=$(pane cadence "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\tcadence\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
nd2
for at in 0 60 120 960 1020 1080; do
  LAUNCH="$work/launch-nd2.sh" FLEET_NOW=$((noon + at)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
done
check "review 2: a move that keeps failing is tried, tried again the next pass, then once every 15 min" "$(wc -l <"$work/nd2-calls")" "3"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; rm -f "$FLEET_STATE/resume-state"
p=$(pane leftover '{"above":["⏺ Done. done 11:50 AM"]}'); settle
mkdir -p "$FLEET_STATE/moves"
server=$(t display-message -p '#{pid}')
printf '3\t\n' >"$FLEET_STATE/moves/${p#%}.out"
printf '%s\x1fidle\x1fleftover\x1f60\x1fPersonal\x1f\n' "999999$server" >"$FLEET_STATE/moves/${p#%}.ctx"
FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 2: a move's result from another tmux server is dropped, its pane left alone" \
  "$(grep -c '^SUBMIT' "$work/leftover.log") $(find "$FLEET_STATE/moves" -name "${p#%}.*" | wc -l) $(logged 'from another tmux server' | wc -w)" "0 0 1"
printf '3\t\n' >"$FLEET_STATE/moves/${p#%}.out"
printf '%s\x1fidle\x1fleftover\x1f60\x1fPersonal\x1f\n' "$server" >"$FLEET_STATE/moves/${p#%}.ctx"
FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "and one from this server is applied: the failed fresh start is resumed in place" "$(has "$(events leftover)" "SUBMIT The usage limit has reset.")" "yes"
t kill-window -t "$p" 2>/dev/null

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane heldto "{\"above\":[\"⏺ Done. done 11:50 AM\",\"$LIMIT\"]}"); settle
live "$p"
printf '%s\theldto\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
printf 'b %s %s\n' "$(find "$KLEPSYDRA_DIR/accounts/b/s.json" -printf '%T@')" "$noon" >"$FLEET_STATE/back-hold"
mover "$noon"
check "review 2: an account held after it answered a move with a limit takes no limit move either" "$(wc -c <"$work/moved")" "0"
rm -f "$FLEET_STATE/back-hold"; t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"

echo "two accounts: review round 3"
st() { state abl "{\"above\":$1}"; screen "$abl"; }
abl=$(pane abl '{"above":["x"]}'); settle
check "the line the last limit answered" "$(answered_by_limit "$(st "[\"⏺ ok\",\"❯ AJ: fix the README\",\"$LIMIT\"]")")" "AJ: fix the README"
check "review 3: not a line an earlier limit answered and the session acted on since" \
  "[$(answered_by_limit "$(st "[\"❯ AJ: fix the README\",\"$LIMIT\",\"❯ AJ: go on\",\"⏺ working on it\",\"$LIMIT\"]")")]" "[]"
check "review 3: not the service's own continue message" \
  "[$(answered_by_limit "$(st "[\"⏺ ok\",\"❯ The usage limit has reset. Continue from where you stopped\",\"$LIMIT\"]")")]" "[]"
check "review 3: not a brief that hit the limit; a paste comes back as its placeholder, so the pane waits" \
  "[$(answered_by_limit "$(st "[\"❯ Fresh start: a previous agent with the brief below\",\"$LIMIT\"]")")][$(answered_by_limit "$(st "[\"❯ [Pasted text #1 +40 lines]\",\"$LIMIT\"]")")]" "[][[Pasted text #1 +40 lines]]"
printf '1\tw7\t%%1\tsent\tPR opened\n' >"$work/abl-dr.tsv"
check "#836 review 2: nor keepalive's nudge, nor a known worker's report; AJ's look-alikes are his" \
  "[$(answered_by_limit "$(st "[\"❯ keepalive: 3 items open, room on RIT, nothing running: pick up next\",\"$LIMIT\"]")")][$(DONE_REPORTS="$work/abl-dr.tsv" answered_by_limit "$(st "[\"❯ w7 finished: PR opened\",\"$LIMIT\"]")")][$(answered_by_limit "$(st "[\"❯ CI finished: red again, why?\",\"$LIMIT\"]")")][$(answered_by_limit "$(st "[\"❯ keepalive: why so noisy\",\"$LIMIT\"]")")]" \
  "[][][CI finished: red again, why?][keepalive: why so noisy]"
if command -v mawk >/dev/null; then
  mkdir -p "$work/mawk"; ln -sf "$(command -v mawk)" "$work/mawk/awk"
  check "#265 review: under mawk too, the line the 5-hour limit answered" \
    "$(PATH="$work/mawk:$PATH" answered_by_limit "$(st '["❯ please fix the bug","  ⎿  You'"'"'ve hit your 5-hour limit · resets 12:40pm"]')")" "please fix the bug"
fi
t kill-window -t "$abl"

: >"$FLEET_LOG"
p=$(pane relold '{"above":["idle"]}'); settle
live "$p"
printf '%s\trel\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
printf '%s' '{"above":["Claude Code"],"input":"the brief, never sent","exit_on_exit":true}' >"$work/relnew.json"; : >"$work/relnew.log"
cat >"$work/launch-rel.sh" <<EOF
#!/usr/bin/env bash
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/relnew.json $work/relnew.log")
"$work/drawn.sh" "\$new" 'the brief, never sent'
sed -i "s|^$p\t\(.*\)\t$work/cfg-a\$|\$new\t\1\t$work/cfg-b|" "$REGISTRY"
echo "pane=\$new session=x account=$work/cfg-b avail=1MiB brief=NOT-DELIVERED"
EOF
LAUNCH="$work/launch-rel.sh" bash "$here/relaunch-fresh.sh" "$p" rel "$work/brief.src" "hint" >/dev/null 2>&1; rc=$?
check "review 3: a relaunch whose brief never started keeps the old pane, points the row back and exits the new one" \
  "$rc $(cut -f1,4,6 "$REGISTRY") $(grep -c 'SUBMIT /exit' "$work/relnew.log") $(grep -c '^SUBMIT' "$work/relold.log")" "1 $p	$SID	$work/cfg-a 1 0"
check "#532: each mock pane drew its unsent brief before the launcher reported" "$(cat "$work/drawn.timeouts" 2>/dev/null)" ""
t kill-window -t "$p"; : >"$REGISTRY"
# A relaunch whose old pane AJ was watching puts the new one in view.
p=$(pane relview '{"above":["idle"],"exit_on_exit":true}'); settle
live "$p"
printf '%s\trelv\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
cat >"$work/launch-relv.sh" <<EOF
#!/usr/bin/env bash
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
echo "\$new" >"$work/relv.new"
echo "pane=\$new session=x account=$work/cfg-a avail=1MiB brief=started"
EOF
t select-window -t "$p"
LAUNCH="$work/launch-relv.sh" bash "$here/relaunch-fresh.sh" "$p" relv "$work/brief.src" "hint" >/dev/null 2>&1
check "#229 review: a relaunch of the window AJ watched leaves its successor in view" \
  "$(fleet_panes | grep -cx -- "$p") $(t display -p -t fleet: '#{pane_id}')" "0 $(cat "$work/relv.new")"
t kill-window -t "$(cat "$work/relv.new")" 2>/dev/null; rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$SID.json"; : >"$REGISTRY"
# ...and one while AJ watched another window leaves him there.
p=$(pane relview2 '{"above":["idle"],"exit_on_exit":true}'); settle
live "$p"
printf '%s\trelv\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
other=$(t new-window -P -F '#{pane_id}' -t fleet: 'sleep 600')
LAUNCH="$work/launch-relv.sh" bash "$here/relaunch-fresh.sh" "$p" relv "$work/brief.src" "hint" >/dev/null 2>&1
check "#229 review: a relaunch while AJ watched another window leaves him there" \
  "$(fleet_panes | grep -cx -- "$p") $(fleet_panes | grep -cx -- "$(cat "$work/relv.new")") $(t display -p -t fleet: '#{pane_id}')" "0 1 $other"
t kill-window -t "$(cat "$work/relv.new")" 2>/dev/null; t kill-window -t "$other" 2>/dev/null
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$SID.json"; : >"$REGISTRY"

# The successor is in view before the old window closes, so a
# sibling replacement never reads the window tmux falls back to as watched.
p=$(pane relview3 '{"above":["idle"],"exit_on_exit":true,"exit_delay":3}'); settle
live "$p"
printf '%s\trelv\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
t select-window -t "$p"
rm -f -- "$work/relv.new"
( FLEET_RETIRE_WAIT=30 LAUNCH="$work/launch-relv.sh" bash "$here/relaunch-fresh.sh" "$p" relv "$work/brief.src" "hint" >/dev/null 2>&1 ) &
relpid=$!
for _ in $(seq 100); do grep -q 'SUBMIT /exit' "$work/relview3.log" 2>/dev/null && break; sleep 0.1; done
check "#229 review 2: while the old pane is still exiting, its successor is already in view" \
  "$(fleet_panes | grep -cx -- "$p") $(t display -p -t fleet: '#{pane_id}')" "1 $(cat "$work/relv.new" 2>/dev/null)"
wait "$relpid"
t kill-window -t "$(cat "$work/relv.new")" 2>/dev/null
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$SID.json"; : >"$REGISTRY"

# An OLD that will not exit comes back into view only while its
# successor still is: AJ who moved on meanwhile stays where he went.
stuck() { # MOVE(0|1): retire_into a pane that never takes /exit, AJ moving away after 1 s or not
  local o n c rp
  o=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
  n=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
  c=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
  t select-window -t "$o"
  ( retire_into "$o" "$n"; echo "$?" >"$work/stuck.rc" ) & rp=$!
  if (( $1 )); then sleep 1; t select-window -t "$c"; fi
  wait "$rp"
  printf '%s %s' "$(cat "$work/stuck.rc")" "$(t display -p -t fleet: '#{pane_id}')"
  printf ' %s %s %s' "$o" "$n" "$c" >"$work/stuck.ids"
  t kill-window -t "$o"; t kill-window -t "$n"; t kill-window -t "$c"
}
got=$(stuck 1); read -r _ _ c <"$work/stuck.ids"
check "#229 review 3: AJ who moved on while the old pane would not exit stays where he went" "$got" "1 $c"
got=$(stuck 0); read -r o _ _ <"$work/stuck.ids"
check "#229 review 3: AJ who stayed gets the old pane back when it will not exit" "$got" "1 $o"

echo "relaunch never leaves two agents on one row (#274)"
relpane() { # STATE-JSON: a registered pane rb2 on cfg-a; prints its id
  local q
  q=$(pane rb2 "$1"); settle
  live "$q"
  printf '%s\trb2\t%s\t%s\t/w\t%s\n' "$q" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
  printf '%s' "$q"
}
# A launch that starts a pane whose brief started, repointing the row as launch.sh
# does; BEFORE runs first (to change the old pane mid-launch).
cat >"$work/launch-rb2.sh" <<EOF
#!/usr/bin/env bash
date +%s.%N >>"$work/rb2-launched"
[[ -n \${BEFORE:-} ]] && eval "\$BEFORE"
printf '%s' '{"above":["⏺ on it"]}' >"$work/rb2new.json"; : >"$work/rb2new.log"
new=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: "python3 -I $fake $work/rb2new.json $work/rb2new.log")
sed -i "s|^\$OLD\t\(.*\)\t$work/cfg-a\$|\$new\t\1\t$work/cfg-a|" "$REGISTRY"
echo "pane=\$new session=x account=$work/cfg-a avail=1MiB brief=started"
EOF
: >"$FLEET_LOG"; rm -f "$work/rb2-launched"
p=$(relpane '{"above":["⏺ working"],"busy":true}')
RELAUNCH_WAIT_S=2 OLD=$p LAUNCH="$work/launch-rb2.sh" bash "$here/relaunch-fresh.sh" "$p" rb2 "$work/brief.src" "hint" >/dev/null 2>&1; rc=$?
check "#274: a pane still in a turn after the wait is refused and nothing launches" \
  "$rc $([[ -e $work/rb2-launched ]] && echo launched) $(cut -f1 "$REGISTRY") $(grep -c 'SUBMIT /exit' "$work/rb2.log")" "1  $p 0"
check "#274: logged with how long it waited" "$(jq -r 'select(.message == "relaunch refused: the old pane was still busy; nothing launched") | "\(.pane) \(.waited_s)"' "$FLEET_LOG")" "$p 2"
t kill-window -t "$p"
: >"$FLEET_LOG"; rm -f "$work/rb2-launched"
p=$(relpane '{"above":["⏺ working"],"busy":true}')
( sleep 1.5; printf '%s' '{"above":["⏺ Done. done 11:50 AM"]}' >"$work/rb2.json" ) &
RELAUNCH_WAIT_S=20 OLD=$p LAUNCH="$work/launch-rb2.sh" bash "$here/relaunch-fresh.sh" "$p" rb2 "$work/brief.src" "carry on" >"$work/rb2.out" 2>/dev/null; rc=$?
wait
newp=$(cut -f1 "$REGISTRY")
check "#274: a turn that ends within the wait: one launch, the old pane exits, the row moves" \
  "$rc $(wc -l <"$work/rb2-launched") $(grep -c 'SUBMIT /exit' "$work/rb2.log") $([[ $newp != "$p" ]] && echo moved) $(cat "$work/rb2.out")" "0 1 1 moved pane=$newp name=rb2"
check "#274: the new brief carries the resume hint" "$(grep -c '^Resume hint: carry on$' "$(find "$FLEET_STATE" -maxdepth 1 -name 'fresh-rb2-*.src' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)")" "1"
t kill-window -t "$newp" 2>/dev/null; t kill-window -t "$p" 2>/dev/null
: >"$FLEET_LOG"; rm -f "$work/rb2-launched"
p=$(relpane '{"above":["⏺ Done. done 11:50 AM"]}')
BEFORE="printf '%s' '{\"above\":[\"⏺ working\"],\"busy\":true}' >$work/rb2.json; sleep 0.6" \
  OLD=$p LAUNCH="$work/launch-rb2.sh" bash "$here/relaunch-fresh.sh" "$p" rb2 "$work/brief.src" "hint" >/dev/null 2>&1; rc=$?
check "#274: the old pane starts a turn while the new one launches: the new one goes, the old one stays, the row points back" \
  "$rc $(cut -f1,4 "$REGISTRY") $(grep -c 'SUBMIT /exit' "$work/rb2new.log") $(grep -c 'SUBMIT /exit' "$work/rb2.log") $(t list-panes -a -F '#{pane_id}' | grep -cx "$p")" "1 $p	$SID 1 0 1"
check "#274: never logged as both left running" "$(grep -c 'both are left running' "$FLEET_LOG")" "0"
t kill-window -t "$p" 2>/dev/null
# With no account named, a new pane whose brief met a limit is not kept.
p=$(relpane '{"above":["⏺ Done. done 11:50 AM"]}')
sed 's/brief=started/brief=blocked-by-limit/' "$work/launch-rb2.sh" >"$work/launch-rb2-lim.sh"; chmod +x "$work/launch-rb2-lim.sh"
env -u FLEET_ACCOUNT OLD="$p" LAUNCH="$work/launch-rb2-lim.sh" bash "$here/relaunch-fresh.sh" "$p" rb2 "$work/brief.src" "hint" >/dev/null 2>&1; rc=$?
check "#274 review: a relaunch whose new brief met a limit is refused, the old pane kept and never sent /exit" \
  "$rc $(cut -f1 "$REGISTRY") $(grep -c 'SUBMIT /exit' "$work/rb2.log")" "1 $p 0"
t kill-window -t "$p"; : >"$REGISTRY"

echo "CI reds typed into the agent on the branch (#180)"
: >"$FLEET_LOG"; mkdir -p "$FLEET_STATE/inbox/cia"
printf 'CI red in r: wf1 failed on feat/x: boom. https://x/1' >"$FLEET_STATE/inbox/cia/r-1.txt"
touch -d '-2 min' "$FLEET_STATE/inbox/cia/r-1.txt"
printf 'CI red in r: wf2 failed on feat/x: bang. https://x/2' >"$FLEET_STATE/inbox/cia/r-2.txt"
p=$(pane cia '{"above":["⏺ Done. done 11:50 AM"],"busy":true}'); settle
printf '%s\tcia\t%s\n' "$p" "$work/brief.src" >"$REGISTRY"
resume "$noon"
check "not into a running turn" "$(grep -c '^SUBMIT' "$work/cia.log") $(find "$FLEET_STATE/inbox/cia" -name '*.txt' | wc -l)" "0 2"
state cia '{"above":["⏺ Done. done 11:50 AM"],"rc":"on"}'
t send-keys -t "$p" -l "AJ: wait"; settle
resume "$((noon + 60))"; resume "$((noon + 120))"
check "nor over AJ's line" "$(grep -c '^SUBMIT' "$work/cia.log")" "0"
state cia '{"above":["⏺ Done. done 11:50 AM"],"rc":"on","clear":true}'
resume "$((noon + 180))"; resume "$((noon + 240))"
check "at an idle, empty prompt the oldest goes in, and its file goes" \
  "$(grep '^SUBMIT' "$work/cia.log") $(ls "$FLEET_STATE/inbox/cia")" "SUBMIT CI red in r: wf1 failed on feat/x: boom. https://x/1 r-2.txt"
check "logged with the pane and the agent" "$(jq -r 'select(.message == "CI alert delivered") | [.pane, .name, .alert, .result] | join(" ")' "$FLEET_LOG")" "$p cia r-1.txt sent"
t kill-window -t "$p"; : >"$REGISTRY"; rm -rf -- "${FLEET_STATE:?}/inbox"
printf 'CI red in r: wf3 failed. https://x/3' >"$work/alert3.txt"
p=$(pane cib '{"above":["⏺ working"],"busy":true}'); settle
check "review 1: a pane busy by the time of delivery gets nothing pasted or pressed" "$(inbox_deliver "$p" "$work/alert3.txt") $(wc -l <"$work/cib.log")" "not-pasted 0"
state cib '{"above":["⏺ Done. done 11:50 AM"]}'
t send-keys -t "$p" -l "AJ: half"; settle
check "review 1: nor one where AJ has begun a line" "$(inbox_deliver "$p" "$work/alert3.txt") [$(input_text "$(screen "$p")")] $(grep -c '^SUBMIT' "$work/cib.log")" "not-pasted [AJ: half] 0"
t kill-window -t "$p"
p=$(pane cil '{"above":["⏺ Done. done 11:50 AM"],"busy_delay":0.8}'); settle
head -c 900 /dev/zero | tr '\0' 'x' >"$work/alert-long.txt"
check "review 2: an alert over 800 characters (shown as [Pasted text #1]) is sent" \
  "$(inbox_deliver "$p" "$work/alert-long.txt") $(grep -c '^SUBMIT x' "$work/cil.log")" "sent 1"
turn_started cil
q=$(pane cio '{"above":["⏺ Done. done 11:50 AM"]}'); settle
{ cat "$work/alert-long.txt"; printf '\nand its last line'; } >"$work/alert-two.txt"
check "one with a single line break (shown as [Pasted text #1 +1 line]) is sent" \
  "$(inbox_deliver "$q" "$work/alert-two.txt") [$(input_text "$(screen "$q")")]" "sent []"
t kill-window -t "$q"
state cil '{"above":["⏺ Done. done 11:50 AM"],"paste_prefix":"AJ: ","clear":true}'
check "review 5: a long alert pasted as AJ began a line shows beside it, and nothing is sent" \
  "$(inbox_deliver "$p" "$work/alert-long.txt") [$(input_text "$(screen "$p")")] $(grep -c '^SUBMIT' "$work/cil.log")" "mixed [AJ: [Pasted text #2]] 1"
state cil '{"above":["⏺ Done. done 11:50 AM"],"paste_prefix":"AJ: ","clear":true}'
check "review 4: pasted as AJ began a line, nothing is sent and none of his line is taken" \
  "$(inbox_deliver "$p" "$work/alert3.txt") [$(input_text "$(screen "$p")")] $(grep -c '^SUBMIT' "$work/cil.log")" "mixed [AJ: $(<"$work/alert3.txt")] 1"
t kill-window -t "$p"
holds() ( # BOX TEXT: does an input box showing BOX hold the message TEXT?
  has_input_box() { :; }; input_text() { printf '%s' "$1"; }
  msg_in_box "$1" "$2" && echo yes || echo no
)
long=$(<"$work/alert-long.txt")
check "#1021 review: a placeholder is ours only with our count of line breaks, the last ones counted or not" \
  "$(holds '[Pasted text #1]' "$long") $(holds '[Pasted text #1]' short) $(holds '[Pasted text #1 +1 line]' "$long") $(holds '[Pasted text #1 +2 lines]' $'a\nb\nc\n') $(holds '[Pasted text #1 +3 lines]' $'a\nb\nc\n') $(holds '[Pasted text #1 +4 lines]' $'a\nb\nc\n')" \
  "yes no no yes yes no"
# shellcheck disable=SC2329 # deliver_now calls them
his_paste() ( # deliver_now of a long message, on a pane where AJ pastes one as long right after our Enter
  box=$work/his.box; : >"$box"
  screen() { cat -- "$box"; }; plain() { cat; }; input_text() { printf '%s' "$1"; }
  has_input_box() { :; }; idle_empty() { [[ -z $1 ]]; }; holds_input() { [[ -n $1 ]]; }; busy() { return 1; }
  t() { case $1 in
    paste-buffer) printf '[Pasted text #1]' >"$box" ;;
    display-message) echo %1 ;;
    send-keys) echo Enter >>"$box.keys"; printf '[Pasted text #2]' >"$box" ;;
  esac; }
  : >"$box.keys"
  FLEET_START_WAIT=1 deliver_now %1 "$work/alert-long.txt"
  wc -l <"$box.keys"
)
check "#1021 review: AJ's own paste, as long as ours, is never sent by the next Enter" "$(his_paste | paste -sd' ')" "held 1"
# shellcheck disable=SC2329 # deliver_now calls them
late_took() ( # deliver_now where the box empties after msg_in_box, before a retry Enter
  box=$work/late.box; : >"$box"; : >"$box.reads"; : >"$box.keys"
  screen() { echo x >>"$box.reads"; (( $(wc -l <"$box.reads") >= 6 )) && : >"$box"; cat -- "$box"; }
  plain() { cat; }; input_text() { printf '%s' "$1"; }
  has_input_box() { :; }; idle_empty() { [[ -z $1 ]]; }; holds_input() { [[ -n $1 ]]; }; busy() { return 1; }
  t() { case $1 in
    paste-buffer) printf '[Pasted text #1]' >"$box" ;;
    display-message) echo %1 ;;
    send-keys) echo Enter >>"$box.keys" ;;
  esac; }
  FLEET_START_WAIT=0 deliver_now %1 "$work/alert-long.txt"
  wc -l <"$box.keys"
)
check "#1233: a late clear after wait_took ends returns sent with one Enter" "$(late_took | paste -sd' ')" "sent 1"
echo "#515: the context budget: checkpoint, then a fresh session"
login a; login b; reading a Personal 10 5000; reading b RIT 10 4000
ctx_file() { # PANE TOKENS STAMP [STATE]: the hook's file for the session live in PANE, one line as the hook writes it
  jq -cn --arg p "$1" --argjson t "$2" --arg at "$3" --arg st "${4:-done}" \
    '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: $st, reason: null, background: [], call_tokens: $t, prompt: {at: $at}, turn_at: $at}' \
    >"$KLEPSYDRA_DIR/fleet/$SID.json"
}
ctx_idle='{"above":["⏺ Done. done 11:50 AM"],"rc":"on"}'
: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane ctx "$ctx_idle"); settle
ctx_file "$p" 300000 t1
check "#515: the fixture reads as the pane's live session" "$(live_session "$p")" "$SID"
printf '%s\tctx\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$((noon - 60))" # an idle pane's first pass turns Remote Control on
mover "$noon"
check "#515: at the budget, at a finished turn, the worker is asked to write its resume state, and nothing moves yet" \
  "$(grep -c '^SUBMIT Your context is past the fleet.s budget: your last request carried 300000 tokens (budget 300000)' "$work/ctx.log") $(wc -c <"$work/moved")" "1 0"
check "#515: logged with its size" "$(jq -r 'select(.message | startswith("context budget: asked")) | [.pane, .name, .tokens, .result] | join(" ")' "$FLEET_LOG")" "$p ctx 300000 sent"
state ctx "$ctx_idle"
mover "$((noon + 60))"
check "#515: the turn it was asked at (the ask not yet taken up) neither relaunches nor asks again" \
  "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/ctx.log")" "0 1"
state ctx '{"above":["⏺ working"],"busy":true,"rc":"on"}'; ctx_file "$p" 305000 t2 working
mover "$((noon + 120))"; mover "$((noon + 180))"
check "#515: passes while the checkpoint turn runs (each its own process) keep the ask on record" \
  "$(cut -d$'\x1f' -f12 <(grep -F "$p" "$FLEET_STATE/resume-state")) $(wc -c <"$work/moved")" "$SID t1/t1 0"
state ctx "$ctx_idle"; ctx_file "$p" 310000 t2
mover "$((noon + 240))"
check "#515: once the checkpoint turn has ended, a fresh session takes the pane on its own account (where its slot is reserved, #693), asked once" \
  "[$(head -1 "$work/moved")] $(sed -n 2p "$work/moved") $(grep -c '^SUBMIT Your context' "$work/ctx.log")" "[$work/cfg-a] ctx 1"
check "#515: its brief says why" "$(grep -c 'passed the context budget (310000 of 300000 tokens a request) and wrote its resume state' "$work/moved-brief")" "1"
check "#515: logged" "$(logged 'context budget: a fresh session took over')" "$p "
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; : >"$work/ctx-fails"; rm -f "$FLEET_STATE/resume-state"
printf '%s\n' '#!/usr/bin/env bash' "echo x >>'$work/ctx-fails'" 'exit 3' >"$work/launch-fail.sh"
chmod +x "$work/launch-fail.sh"
p=$(pane ctxf "$ctx_idle"); settle
ctx_file "$p" 400000 t1
printf '%s\tctxf\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$((noon - 60))" # an idle pane's first pass turns Remote Control on
ctxf() { LAUNCH="$work/launch-fail.sh" FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW
ctxf "$noon"; state ctxf "$ctx_idle"; ctx_file "$p" 410000 t2
for i in 1 2 3 4; do ctxf "$((noon + 60 * i))"; done
check "#515: a relaunch that keeps failing is held like any move, and the worker is not asked again" \
  "$(grep -c '^SUBMIT' "$work/ctxf.log") $(wc -l <"$work/ctx-fails")" "1 2"
ctxf "$((noon + 60 * 5 + 900))"
check "#515: past the hold it is tried again, still without a new ask" "$(grep -c '^SUBMIT' "$work/ctxf.log") $(wc -l <"$work/ctx-fails")" "1 3"
jq '.session_id = "y"' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/ctx.tmp"
SID3=33333333-2222-4333-8444-555555555555
rm -f -- "$KLEPSYDRA_DIR/fleet/$SID.json"; ctx_file "$p" 120000 t9; mv -- "$KLEPSYDRA_DIR/fleet/$SID.json" "$KLEPSYDRA_DIR/fleet/$SID3.json"
mover "$((noon + 60 * 30))"
check "#515: a new session in the pane (a /clear) drops the record" \
  "$(cut -d$'\x1f' -f12 <(grep -F "$p" "$FLEET_STATE/resume-state"))[$(wc -c <"$work/moved")]" "[0]"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SID3.json" "$work/ctx.tmp"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane ctxlow "$ctx_idle"); settle
ctx_file "$p" 299999 t1
printf '%s\tctxlow\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$((noon - 60))" # an idle pane's first pass turns Remote Control on
mover "$noon"; mover "$((noon + 60))"
check "#515: one token under the budget, nothing is asked or moved" "$(grep -c '^SUBMIT' "$work/ctxlow.log") $(wc -c <"$work/moved")" "0 0"
jq -c 'del(.call_tokens)' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/ctx.tmp" && mv -- "$work/ctx.tmp" "$KLEPSYDRA_DIR/fleet/$SID.json"
mover "$((noon + 120))"
check "#515: nor for a session an older hook never measured" "$(grep -c '^SUBMIT' "$work/ctxlow.log") $(wc -c <"$work/moved")" "0 0"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane ctxbusy '{"above":["⏺ working"],"busy":true,"rc":"on"}'); settle
ctx_file "$p" 400000 t1
printf '%s\tctxbusy\t%s\t%s\t/w\t%s\n' "$p" "$work/brief.src" "$SID" "$work/cfg-a" >"$REGISTRY"
mover "$((noon - 60))" # an idle pane's first pass turns Remote Control on
mover "$noon"
check "#515: not into a running turn" "$(grep -cE 'SUBMIT|ESC' "$work/ctxbusy.log") $(wc -c <"$work/moved")" "0 0"
state ctxbusy "$ctx_idle"
t send-keys -t "$p" -l "AJ: one more thing"; settle
mover "$((noon + 60))"
check "#515: nor over a line AJ is typing" "$(grep -c '^SUBMIT' "$work/ctxbusy.log") [$(input_text "$(screen "$p")")]" "0 [AJ: one more thing]"
t kill-window -t "$p" 2>/dev/null; : >"$REGISTRY"

: >"$FLEET_LOG"; : >"$work/moved"; rm -f "$FLEET_STATE/resume-state"
p=$(pane ctxun "$ctx_idle"); settle
ctx_file "$p" 900000 t1
mover "$noon"
check "#515: a session no brief registered (AJ's own) is never asked" "$(grep -c '^SUBMIT' "$work/ctxun.log") $(wc -c <"$work/moved")" "0 0"
t kill-window -t "$p" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "the orchestrator's rotation to his other face (#444)"
login a; login b; reading a Personal 10 5000; reading b RIT 10 4000; printf 'handoff\n' >"$work/HEPH.md"
# His card as the hook writes it: a finished turn, TOKENS a request, a reply REPLY at AT,
# and where Claude Code writes his transcript (last written at AT; outside FLEET_ACCOUNTS).
tpath=$work/tp/$SID.jsonl
orch_card() { # PANE TOKENS REPLY AT
  mkdir -p "$work/tp"; : >"$tpath"; touch -d "@$4" "$tpath"
  jq -cn --arg p "$1" --argjson t "$2" --arg r "$3" --argjson at "$4" --arg tp "$tpath" \
    '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null, background: [],
      call_tokens: $t, reply: {text: $r, at: $at}, prompt: {at: ($at - 10)}, turn_at: ($at - 5), transcript_path: $tp}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
}
cat >"$work/launch-rot.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$FLEET_ACCOUNT" "\$1" >"$work/moved"
printf '%s\n' "\${FLEET_VOICE-unset}" >"$work/moved-voice"
cp "\$2" "$work/moved-brief"
jq -cn '{v: 1, session_id: "x", orchestrator: true, face: "bf_emma"}' >"$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"
echo "pane=%994 session=aaaaaaaa-0000-4000-8000-0000000000ca account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-rot.sh"
rot() { LAUNCH="$work/launch-rot.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$1 bash "$here/resume-at-reset.sh" --once 2>/dev/null; } # NOW
rot_fresh() { # NAME: a fresh orchestrator pane on his preferred account, idle; prints the pane
  : >"$FLEET_LOG"; : >"$work/moved"; : >"$work/moved-brief"; : >"$REGISTRY"
  rm -f -- "$FLEET_STATE/resume-state" "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.face" \
    "$FLEET_STATE/orchestrator.crons" "$FLEET_STATE/orchestrator.crons.refused" "$FLEET_STATE/schedule.json"
  local q
  q=$(pane "$1" '{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on","exit_dialog":true}')
  printf '%s\n' "$q" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "${FLEET_HEPH_ACCOUNTS%% *}" >"$FLEET_STATE/orchestrator.config"
  printf '%s' "$q"
}
rot_idle='{"above":["⏺ Done. done 11:50 AM"],"on_submit":"none","rc":"on","exit_dialog":true}'

h=$(rot_fresh rotlow); settle
orch_card "$h" 299999 "ok" "$((noon - 4000))"
rot "$((noon - 60))"; rot "$noon"
check "#444: one token under his budget, he is neither asked nor moved" "$(grep -c '^SUBMIT' "$work/rotlow.log") $(wc -c <"$work/moved")" "0 0"
t kill-window -t "$h" 2>/dev/null

h=$(rot_fresh rotask); settle
orch_card "$h" 300000 "ok" "$((noon - 4000))"
rot "$((noon - 60))" # the first pass turns Remote Control on
check "#444: the dry run reports the ask it would send and changes nothing" \
  "$(printf '%s\n' "$SID" >"$FLEET_STATE/orchestrator.session"; FLEET_NOW=$noon bash "$here/rotate.sh" --dry-run 2>/dev/null | grep -c '^the next pass would: ask him to hand over\|^Rotation (klepsydra#444): your last request carried 300000 tokens') $(grep -c '^SUBMIT' "$work/rotask.log") $(wc -c <"$work/moved")" "2 0 0"
rm -f -- "$FLEET_STATE/orchestrator.session"
rot "$noon"
check "#444: at his budget, at a finished turn, he is asked once to bring START HERE up to date and answer READY-TO-MOVE" \
  "$(grep -c '^SUBMIT Rotation (klepsydra#444): your last request carried 300000 tokens.*READY-TO-MOVE alone on the first line' "$work/rotask.log") $(wc -c <"$work/moved")" "1 0"
check "#444: the ask is logged with its event" "$(jq -r 'select(.event == "fleet.orchestrator.rotate.asked") | [.pane, .tokens, .result] | join(" ")' "$FLEET_LOG")" "$h 300000 sent"
state rotask "$rot_idle"
rot "$((noon + 60))"; rot "$((noon + 1800))"
check "#444: asked once an hour, not every pass" "$(grep -c '^SUBMIT Rotation' "$work/rotask.log") $(wc -c <"$work/moved")" "1 0"
orch_card "$h" 310000 "READY-TO-MOVE" "$((noon + 1850))"
jq -cn --arg s "$SID" '{session: $s, at: 1, crons: [{id: "Dx1", schedule: "47 6 * * *", recurring: true, prompt: "Duet sync"},
  {id: "q2", schedule: "27 16 3 12 *", recurring: false, prompt: "quiz watch"},
  {id: "L 3", schedule: "0 9 * * 1", recurring: true, prompt: "weekly sweep… [+812 chars]"},
  {id: "h4", schedule: "@hourly", recurring: true, prompt: "mail sweep"}]}' >"$FLEET_STATE/orchestrator.crons"
mkdir -p "$work/rot-hooks"; printf '#!/usr/bin/env bash\necho bf_emma\n' >"$work/rot-hooks/klepsydra-fleet.sh"
echo '{"characters": {"bf_emma": {"name": "Strategist"}}}' >"$work/rot-hooks/klepsydra-cast.json"
FLEET_HOOK_DIR="$work/rot-hooks" rot "$((noon + 1860))"
check "#444: READY-TO-MOVE moves him at once, to the same account, as the orchestrator" "$(tr '\n' ' ' <"$work/moved")" "${FLEET_HEPH_ACCOUNTS%% *} heph "
check "#444: the old pane's /exit dialog is answered Exit and stop tasks" "$(grep -c '^SUBMIT /exit' "$work/rotask.log") $(grep -c '^EXIT AND STOP TASKS' "$work/rotask.log")" "1 1"
check "#444: the records follow him: pane, session and the face his card wears" \
  "$(cat "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.face" | tr '\n' ' ')" "%994 aaaaaaaa-0000-4000-8000-0000000000ca athena "
check "#444: his note says why, and that his schedule needs no recreating" \
  "$(grep -c 'was rotated: his context passed the budget (310000 of 300000 tokens a request)' "$work/moved-brief") $(grep -c '^Your recurring checks and one-shots run from fleet schedule' "$work/moved-brief")" "1 1"
check "#444: logged as a rotation" "$(jq -r 'select(.event == "fleet.orchestrator.rotate.moved") | [.pane, .new_pane, .tokens] | join(" ")' "$FLEET_LOG")" "$h %994 310000"
check "#444 review: the launch pins the voice the note named, so his face is the note's" \
  "$(cat "$work/moved-voice") $(grep -c "^You wear Strategist's face" "$work/moved-brief")" "bf_emma 1"
check "#444 review: a session cron fleet schedule refuses is kept with schedule.py's reason, logged and handed on, never dropped" \
  "$(grep -c '^cron-h4 (@hourly, recurring; refused: a cron expression has 5 fields: minute hour day-of-month month day-of-week): mail sweep$' "$FLEET_STATE/orchestrator.crons.refused") $(jq -r 'select(.event == "fleet.orchestrator.crons.imported") | "\(.added) \(.refused) \(.level)"' "$FLEET_LOG")" "1 3 1 WARN"
check "#444: the note lists the session crons he still held, under the ids they take, a cut prompt flagged" \
  "$(grep -c '^The last face still held these session crons' "$work/moved-brief") $(grep -c $'^cron-dx1\t47 6 \\* \\* \\*\trecurring\tDuet sync$' "$work/moved-brief") $(grep -c $'^cron-l-3\t.*\t(Claude Code cut its prompt at 1000 characters: fleet schedule add cron-l-3 again' "$work/moved-brief")" "1 1 1"
check "#444: and once his pane closed they joined fleet schedule (a one-shot as its next match), the record gone" \
  "$(python3 -I "$here/schedule.py" list --json | jq -c 'map([.id, .cron // "once", .prompt])') $([[ -e $FLEET_STATE/orchestrator.crons ]] && echo kept || echo gone)" \
  '[["cron-dx1","47 6 * * *","Duet sync"],["cron-l-3","0 9 * * 1","weekly sweep… [+812 chars]"],["cron-q2","once","quiz watch"]] gone'
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# A rotation marked due (the PreCompact hook, fleet rotate --now) waits for quiet, never asks.
h=$(rot_fresh rotdue); settle
orch_card "$h" 120000 "ok" "$noon"
rot "$((noon - 60))"
printf '%s\tcompaction (auto) at 900000 tokens\t%s\n' 99999999-2222-4333-8444-555555555555 "$noon" >"$FLEET_STATE/orchestrator.rotate"
rot "$((noon + 400))"
check "#444: a mark for another session moves nothing" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/rotdue.log")" "0 0"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
orch_card "$h" 120000 "ok" "$((noon + 400))"
rot "$((noon + 500))"
check "#444: one for his session waits for 5 min after his last exchange" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/rotdue.log")" "0 0"
rot "$((noon + 700))"
check "#444: then moves him, unasked, and the mark goes" \
  "$(sed -n 2p "$work/moved") $(grep -c '^SUBMIT Rotation' "$work/rotdue.log") $([[ -e $FLEET_STATE/orchestrator.rotate ]] && echo kept || echo gone)" "heph 0 gone"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# A shell of his own holds a due rotation, said once an hour; his READY-TO-MOVE does not wait on it.
h=$(rot_fresh rotbg); settle
orch_card "$h" 300000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
bg_card() { # REPLY AT: his card at a finished turn with a shell of his own still running
  jq -c --arg r "$1" --argjson at "$2" '.state = "working" | .reason = "background" | .background = [{id: "s1", kind: "shell", at: $at}]
    | .reply = {text: $r, at: $at} | .turn_at = ($at - 5)' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv -- "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
}
bg_card "ok" "$((noon - 4000))"
printf '%s\t%s\t%s\thold\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
rot "$noon"; rot "$((noon + 60))"
check "#444: a due rotation waits on a shell of his own, logged once, never silent" \
  "$(wc -c <"$work/moved") $(jq -r 'select(.event == "fleet.orchestrator.rotate.held") | .why' "$FLEET_LOG" | grep -c 'background work other than his pane watcher')" "0 1"
check "#444 hold lifetime: work other than quiet holding the move releases the senders' hold, logged" \
  "$(cut -f3,4 "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|') $(jq -r 'select(.event == "fleet.orchestrator.rotate.released") | .session' "$FLEET_LOG" | grep -c .)" "$noon|- 1"
rm -f -- "$FLEET_STATE/orchestrator.rotate"
rot "$((noon + 120))"
check "#444: past his budget the ask still goes while that shell runs" "$(grep -c '^SUBMIT Rotation' "$work/rotbg.log") $(wc -c <"$work/moved")" "1 0"
state rotbg "$rot_idle"; bg_card "READY-TO-MOVE" "$((noon + 200))"
rot "$((noon + 210))"
check "#444: his READY-TO-MOVE moves him with it still running (closing the pane stops it)" "$(sed -n 2p "$work/moved") $(grep -c '^EXIT AND STOP TASKS' "$work/rotbg.log")" "heph 1"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# A due rotation's quiet reads his last exchange of any kind, his transcript too: a turn AJ
# ended with Esc fires no Stop and leaves the card as it was, but Claude Code writes the interrupt.
h=$(rot_fresh rotesc); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
printf '{"type":"user","message":{"content":"[Request interrupted by user]"}}\n' >"$tpath"; touch -d "@$((noon - 60))" "$tpath"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$((noon - 2000))" >"$FLEET_STATE/orchestrator.rotate"
rot "$noon"
check "#444 review 4: a turn AJ ended with Esc a minute ago (no Stop, his card an hour old) holds the quiet" \
  "$(wc -c <"$work/moved") $(jq -r 'select(.event == "fleet.orchestrator.rotate.failed" or .event == "fleet.orchestrator.rotate.due") | .event' "$FLEET_LOG" | grep -c .)" "0 0"
check "#444 hold lifetime: while the move waits for quiet the senders hold, the mark keeps when the rotation became due (never renewed)" \
  "$(cut -f1,3,4,5 "$FLEET_STATE/orchestrator.rotate" | tr '\t' ' ')" "$SID $((noon - 2000)) hold $noon"
rot "$((noon + 240))"
check "#444 review 4: and moves him once that interrupt is 5 min old" "$(sed -n 2p "$work/moved")" "heph"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"
# With no transcript to read (none where his card says, none in any config folder), an Esc
# would not show: an unasked move holds, said once an hour, and moves nothing.
h=$(rot_fresh rotnotp); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
rm -f -- "$tpath"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
rot "$noon"
check "#444 review 5: with his transcript nowhere to be found, an unasked move holds, logged" \
  "$(wc -c <"$work/moved") $(jq -r 'select(.event == "fleet.orchestrator.rotate.held") | .why' "$FLEET_LOG" | grep -c 'his transcript is not found')" "0 1"
t kill-window -t "$h" 2>/dev/null
# Nor with a card that carries no times at all (last_at 0 must not read as "he answered").
h=$(rot_fresh rotnotimes); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
rm -f -- "$tpath"
jq -c 'del(.reply.at, .turn_at, .prompt.at)' "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv -- "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
rot "$noon"
check "#444 review 6: a card with no times and no transcript holds an unasked move too (only his answer skips the quiet)" \
  "$(wc -c <"$work/moved") $(jq -r 'select(.event == "fleet.orchestrator.rotate.held") | .why' "$FLEET_LOG" | grep -c 'his transcript is not found')" "0 1"
t kill-window -t "$h" 2>/dev/null

# The hold lives only while the move waits for quiet. No quiet in
# ROTATE_HOLD_S from when it became due: the move gives up, says so, and never holds again.
h=$(rot_fresh rotgive); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 3700))"
touch -d "@$((noon - 30))" "$tpath"
printf '%s\t%s\t%s\t-\t-\t0\n' "$SID" "asked for with fleet rotate --now" "$((noon - 4000))" >"$FLEET_STATE/orchestrator.rotate"
rot "$((noon - 3600))"
check "#444 review 7: due long before, the first pass that waits for quiet takes the hold, timed from then (no give-up yet)" \
  "$(cut -f3,4,5 "$FLEET_STATE/orchestrator.rotate" | tr '\t' ' ') $(jq -r 'select(.event == "fleet.orchestrator.rotate.gave_up")' "$FLEET_LOG" | grep -c .)" "$((noon - 4000)) hold $((noon - 3600)) 0"
rot "$noon"
check "#444 hold lifetime: an hour held with no quiet, the move gives up: logged, he is told, the hold ends" \
  "$(cut -f4 "$FLEET_STATE/orchestrator.rotate") $(jq -r 'select(.event == "fleet.orchestrator.rotate.gave_up") | .why' "$FLEET_LOG" | grep -c 'no 300 s of quiet came in the 60 min fleet schedule and keepalive held for it') $(grep -c '^SUBMIT Rotation (klepsydra#444) gave up: no 300 s of quiet' "$work/rotgive.log") $(wc -c <"$work/moved")" "gave-up 1 1 0"
state rotgive "$rot_idle"; touch -d "@$((noon + 30))" "$tpath"
# Its hold time cleared, so only the give-up itself can keep a fresh hold off.
awk -F'\t' -v OFS='\t' '{ $5 = "-"; print }' "$FLEET_STATE/orchestrator.rotate" >"$work/rot.tmp" && mv -- "$work/rot.tmp" "$FLEET_STATE/orchestrator.rotate"
rot "$((noon + 60))"
check "#444 hold lifetime: once given up, a pass still waiting for quiet takes no hold again" "$(cut -f4,5 "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|')" "gave-up|-"
check "#444 hold lifetime: and the senders send (rotation_hold says no)" \
  "$(printf '%s\n' "$SID" >"$FLEET_STATE/orchestrator.session"; FLEET_NOW=$((noon + 60)) bash -c '. "$1/lib.sh"; rotation_hold && echo hold || echo send' _ "$here"; rm -f -- "$FLEET_STATE/orchestrator.session")" "send"
rot "$((noon + 400))"
check "#444 hold lifetime: still due, a quiet moment later moves him, held by nothing" "$(sed -n 2p "$work/moved")" "heph"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# A failing move never renews the hold: each failure gives up (logged, he is told),
# the second in a row also goes on needs-you.md, and a move that lands drops it.
cat >"$work/launch-fail.sh" <<'EOF2'
#!/usr/bin/env bash
echo "no pane"
EOF2
chmod +x "$work/launch-fail.sh"
mkdir -p "$FLEET_BRIEFING"; printf '# Needs you\n\n## Needs you\n\n' >"$FLEET_BRIEFING/needs-you.md"
h=$(rot_fresh rotfail); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
LAUNCH="$work/launch-fail.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#444 hold lifetime: a failed move gives up: the hold never renewed, logged with why, he is told, no needs-you line yet" \
  "$(cut -f4 "$FLEET_STATE/orchestrator.rotate") $(jq -r 'select(.event == "fleet.orchestrator.rotate.gave_up") | "\(.fails) \(.why)"' "$FLEET_LOG") $(grep -c '^SUBMIT Rotation (klepsydra#444) gave up: the move failed' "$work/rotfail.log") $(grep -c 'rotation failed twice' "$FLEET_BRIEFING/needs-you.md")" \
  "gave-up 1 the move failed (code 3: the new session did not start, or the old pane would not exit) 1 0"
state rotfail "$rot_idle"
LAUNCH="$work/launch-fail.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$((noon + 60)) bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "#444 hold lifetime: the retry fails too: still no hold, and the second failure in a row goes on needs-you.md" \
  "$(cut -f4 "$FLEET_STATE/orchestrator.rotate") $(jq -r 'select(.event == "fleet.orchestrator.rotate.gave_up") | .fails' "$FLEET_LOG" | paste -sd, -) $(grep -c 'Orchestrator rotation failed twice' "$FLEET_BRIEFING/needs-you.md")" "gave-up 1,2 1"
state rotfail "$rot_idle"
rot "$((noon + 1000))"
check "#444 hold lifetime: a move that lands later drops the needs-you line and the mark" \
  "$(sed -n 2p "$work/moved") $(grep -c 'Orchestrator rotation failed twice' "$FLEET_BRIEFING/needs-you.md") $([[ -e $FLEET_STATE/orchestrator.rotate ]] && echo kept || echo gone)" "heph 0 gone"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# heph_asks reads the transcript where his card says, as rotate_plan does, not only the config folders.
mkdir -p "$work/elsewhere"
printf '{"type":"user","timestamp":"2099-01-01T00:00:00Z","message":{"content":"AJ: keep the VIP watch"}}\n' >"$work/elsewhere/t.jsonl"
jq -cn --arg tp "$work/elsewhere/t.jsonl" '{v: 1, transcript_path: $tp}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#444 review 6: heph_asks finds his transcript where his card says" \
  "$(FLEET_ACCOUNTS="" FLEET_HEPH_ACCOUNTS="" bash -c '. "$1/lib.sh"; heph_config() { :; }; heph_asks "$2" /nonexistent' _ "$here" "$SID")" "- AJ: keep the VIP watch"
rm -rf -- "${work:?}/elsewhere"; rm -f -- "$KLEPSYDRA_DIR/fleet/$SID.json"

# The give-up and its count, from the service's own helpers.
gup() { # CALLS: rotate_give_up's mark and the needs-you lines after each "failed" call in turn
  bash -c 'declare -A move_tries; NOW=1000 ROTATE_F=$FLEET_STATE/orchestrator.rotate RP_DUE_WHY=w
    eval "$(sed -n "/^rotate_mark() {/,/^}/p;/^rotate_read() {/,/^}/p;/^ROTATE_NY_MARK=/p;/^ROTATE_NY_FLAG=/p;/^rotate_give_up() {/,/^}/p" "$1")"
    needs_you_line() { echo "NY $1" >>"$FLEET_STATE/ny"; }; inbox_deliver() { echo sent; }; flog() { :; }
    for f in $2; do rotate_give_up %7 S "x" "$f"; done
    printf "%s %s" "$(cut -f4,6 "$ROTATE_F" | tr "\t" " ")" "$(cat "$FLEET_STATE/ny" 2>/dev/null | grep -c "NY add")"' _ "$here/resume-at-reset.sh" "$1"
  rm -f -- "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/ny" "$FLEET_STATE/.rotate-needs-you"
}
check "#444 review 7: one failed move (an rc 4 too, which move_tries counts as two) never reads as failed twice" "$(gup 1)" "gave-up 1 0"
check "#444 review 7: the second failure of the rotation goes on needs-you once; a quiet give-up adds no failure" "$(gup '1 0 1 1')" "gave-up 3 1"
printf 'S\tw\t900\tgave-up\t-\t0\n' >"$FLEET_STATE/orchestrator.rotate"
check "#444 review 7: a give-up never takes the hold again: a gave-up mark 100 s old holds nothing" \
  "$(printf 'S\n' >"$FLEET_STATE/orchestrator.session"; FLEET_NOW=1000 bash -c '. "$1/lib.sh"; rotation_hold && echo hold || echo send' _ "$here")" "send"
rm -f -- "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/orchestrator.session"
printf '%s\tw\t900\tgave-up\t-\t1\n' "x" >"$FLEET_STATE/orchestrator.rotate"
check "#444 review 7: a give-up for a session the mark does not name leaves that mark alone" "$(gup 1)" "gave-up 1 0"
# rotate_orch's mark across passes, rotate_plan stood in for: PASS is NOW:WAIT:ACT.
orch_marks() { # PASS...: the mark after each pass, then the give-ups logged
  bash -c 'declare -A move_tries move_failed last asked; flog_change() { :; }; flog_change_end() { :; }; ROTATE_F=$FLEET_STATE/orchestrator.rotate ROTATE_HOLD_S=3600 ROTATE_QUIET_S=300
    eval "$(sed -n "/^rotate_mark() {/,/^}/p;/^rotate_read() {/,/^}/p;/^ROTATE_NY_MARK=/p;/^ROTATE_NY_FLAG=/p;/^rotate_give_up() {/,/^}/p;/^rotate_ny_drop() {/,/^}/p;/^rotate_orch() {/,/^}/p" "$1")"
    flog() { [[ $* == *rotate.gave_up* ]] && echo G >>"$FLEET_STATE/gave"; :; }; inbox_deliver() { echo sent; }; needs_you_line() { :; }; spawn() { :; }
    shift; for pass; do IFS=: read -r NOW w a <<<"$pass"
      eval "rotate_plan() { RP_DUE=1 RP_WAIT=$w RP_ACT=$a RP_SID=sid1 RP_DUE_WHY=x RP_WHY=y; }"
      rotate_orch %5 cfg >/dev/null; printf "%s " "$(cut -f3- "$ROTATE_F" | tr "\t" "|")"; done
    printf "gave=%s" "$(cat "$FLEET_STATE/gave" 2>/dev/null | grep -c G)"' _ "$here/resume-at-reset.sh" "$@"
  rm -f -- "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/gave"
}
printf 'sid1\tnow\t1000\n' >"$FLEET_STATE/orchestrator.rotate"
check "#444 review 8, #770: a release banks its stint, so a hold taken again after an hour starts at once and gives up when the stints add up to an hour" \
  "$(orch_marks 1000:1:none 1300:0:held 5000:1:none 8299:1:none 8300:1:none 8301:1:none)" \
  "1000|hold|1000|0|0 1000|-|-|0|300 1000|hold|5000|0|300 1000|hold|5000|0|300 1000|gave-up|5000|0|3600 1000|gave-up|5000|0|3600 gave=1"
printf 'sid1\tnow\t1000\n' >"$FLEET_STATE/orchestrator.rotate"
# His shells start and stop every 100 s, so the hold flips each pass; each
# stint no longer gets its own hour: 36 stints of 100 s add up to the hour.
flips=(); for ((i = 0; i <= 72; i++)); do (( i % 2 )) && flips+=("$((1000 + i * 100)):0:held") || flips+=("$((1000 + i * 100)):1:none"); done
check "#770: a hold that flips every 100 s gives up once its stints add up to an hour, not never" \
  "$(orch_marks "${flips[@]}" | awk '{ print $(NF - 2), $(NF - 1), $NF }')" "1000|-|-|0|3600 1000|gave-up|-|0|3600 gave=1"

# A fleet schedule send under way when a move starts: the move waits for it, then decides again.
h=$(rot_fresh rotlock); settle
orch_card "$h" 200000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
printf '%s\t%s\t%s\n' "$SID" "asked for with fleet rotate --now" "$noon" >"$FLEET_STATE/orchestrator.rotate"
vip_sent() {
  jq -c '.prompt = {text: "[fleet schedule: vip] check", at: '"$((noon + 1))"'} | .turn_at = '"$((noon + 1))"'' \
    "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st2.json" && mv -- "$work/st2.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
}
changed_at_lock vip_sent "-w 360" "$FLEET_STATE/.schedule-tick.lock" rot "$noon"
check "#444 review 2: a send that lands while the move waits for its lock: nothing launched, no hold" \
  "$(wc -c <"$work/moved") $(jq -r 'select(.message | startswith("orchestrator move: his pane changed while it waited")) | .pane' "$FLEET_LOG" | grep -c .) $(jq -r 'select(.event == "fleet.orchestrator.rotate.failed") | .tries' "$FLEET_LOG")" "0 1 0"
check "#444 review 7: a move that launched nothing (rc 1) is no give-up: the hold stands, nobody told" \
  "$(jq -r 'select(.event == "fleet.orchestrator.rotate.gave_up")' "$FLEET_LOG" | grep -c .) $(cut -f4 "$FLEET_STATE/orchestrator.rotate")" "0 hold"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# Unanswered at twice the budget, he is moved without the answer.
h=$(rot_fresh rotcap); settle
orch_card "$h" 600000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"; rot "$noon"
check "#444 review: at twice his budget, never asked, he is asked first and not moved" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT Rotation' "$work/rotcap.log")" "0 1"
state rotcap "$rot_idle"
jq -c '.prompt = {text: "Rotation (klepsydra#444): your last request carried 600000 tokens", at: '"$noon"'} | .reply.at = '"$((noon + 30))"'' \
  "$KLEPSYDRA_DIR/fleet/$SID.json" >"$work/st.json" && mv -- "$work/st.json" "$KLEPSYDRA_DIR/fleet/$SID.json"
rot "$((noon + 600))"
check "#444 review: the ask unanswered under its 30 min, he stays" "$(wc -c <"$work/moved")" "0"
touch -d "@$((noon + 1700))" "$tpath"
rot "$((noon + 1860))"
check "#444 review 4: due at twice his budget, it is marked for his session while it waits for quiet" \
  "$(wc -c <"$work/moved") $(cut -f1 "$FLEET_STATE/orchestrator.rotate") $(jq -r 'select(.event == "fleet.orchestrator.rotate.marked") | .session' "$FLEET_LOG")" "0 $SID $SID"
FLEET_NOW=$((noon + 1870)) python3 -I "$here/schedule.py" add vip --in 1m --prompt "check the VIP mail" >/dev/null
# His session on record as a real move leaves it (a fake card proves no live claude, so only for the tick).
printf '%s\n' "$SID" >"$FLEET_STATE/orchestrator.session"
FLEET_NOW=$((noon + 1990)) FLEET_SEND_CMD=/bin/false python3 -I "$here/schedule.py" tick
rm -f -- "$FLEET_STATE/orchestrator.session"
check "#444 review 4: and fleet schedule holds its sends on that mark until the move" \
  "$(jq -r '.jobs[] | select(.id == "vip") | .held' "$FLEET_STATE/schedule.json")" "rotating"
rot "$((noon + 2010))"
check "#444: at twice his budget, the ask unanswered 30 min, he is moved unasked once 5 min are quiet" "$(sed -n 2p "$work/moved") $(grep -c '^SUBMIT Rotation' "$work/rotcap.log")" "heph 1"
t kill-window -t "$h" 2>/dev/null; rm -f -- "$KLEPSYDRA_DIR/fleet/aaaaaaaa-0000-4000-8000-0000000000ca.json"

# AJ typing in his box holds every rotation.
h=$(rot_fresh rottyped); settle
orch_card "$h" 700000 "ok" "$((noon - 4000))"
rot "$((noon - 60))"
t send-keys -t "$h" -l "AJ: one more thing"; settle
rot "$noon"
check "#444: nothing over a line AJ is typing" "$(wc -c <"$work/moved") $(grep -c '^SUBMIT' "$work/rottyped.log") [$(input_text "$(screen "$h")")]" "0 0 [AJ: one more thing]"
t kill-window -t "$h" 2>/dev/null
check "#444: fleet rotate --now marks his session due" \
  "$(printf '%s\n' "$SID" >"$FLEET_STATE/orchestrator.session"; FLEET_NOW=$noon bash "$here/rotate.sh" --now "quiet now" >/dev/null 2>&1; cut -f1,2 "$FLEET_STATE/orchestrator.rotate" | tr '\t' ' ')" "$SID quiet now"
rm -f -- "$FLEET_STATE/orchestrator.rotate" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.face" "$KLEPSYDRA_DIR/fleet/$SID.json"
# Back to the one logged-out account the cases after this one start from.
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"; rm -f "$FLEET_STATE/resume-state"
refused() { # RC: move_tries and move_failed set after a move refused with RC, from the service's own helpers
  bash -c 'declare -A move_tries move_failed last asked fresh_failed due seen_on note; NOW=100
    eval "$(sed -n "/^moved() {/,/^}/p;/^forget() {/p;/^move_refused() {/,/^}/p" "$1")"
    move_refused "%7" "$2"; echo "${move_tries[%7]:-0} ${move_failed[%7]:-none}"' _ "$here/resume-at-reset.sh" "$1"
}
check "#515 review: a move AJ refused before it started costs nothing; a launch he undid waits as a second failure; any other failure counts once" \
  "$(refused 1) | $(refused 4) | $(refused 3)" "0 none | 2 100 | 1 100"
# shellcheck disable=SC2016 # literal text to find in the service
check "#444 review 6: the service's launch wait has its own name, so lib.sh's deliver_now keeps its 10 s" \
  "$(grep -c '^FLEET_START_WAIT=' "$here/resume-at-reset.sh")" "0"
# shellcheck disable=SC2016 # literal text to find in the service
check "#515 review: every kind of move (a rotation too, #444) hands its refusals to that one rule" \
  "$(grep -c 'move_refused "$p" "$rc"' "$here/resume-at-reset.sh")" "4"
# One helper reads every numeric setting: decimal digits only, in range, else refused.
nenv() { # VALUE: num_env's first line (its value, or the refusal on stderr) and its exit code
  local out rc
  out=$(X=$1 bash -c '. "$1/lib.sh"; num_env X 1800 60 3540' _ "$here" 2>&1); rc=$?
  printf '%s rc=%s' "$(head -1 <<<"$out")" "$rc"
}
check "#444 review 4: num_env reads 0900 as 900, never octal, and an unset or empty one as its default" \
  "$(nenv 0900) | $(nenv '') | $(nenv 60) | $(nenv 3540)" "900 rc=0 | 1800 rc=0 | 60 rc=0 | 3540 rc=0"
# shellcheck disable=SC2016 # a command substitution num_env must never run
for bad in 5m abc 0+300 '-5' 59 3541 99999999999999999999 'a[$(touch '"$work"'/pwned)]' ' 300' '300 '; do
  check "#444 review 4: num_env refuses '$bad' with the reason" "$(nenv "$bad")" \
    "error: X=$bad refused: it takes a whole number from 60 to 3540 (unset, it is 1800) rc=1"
done
printf '{"session": "x", "crons": [{"id"\n' >"$FLEET_STATE/orchestrator.crons"
check "#444 review 6: a session crons record that does not read is moved aside (the new face's first stop would write over it) and said so" \
  "$(bash -c '. "$1/lib.sh"; inbox_deliver() { cp -- "$2" "$FLEET_STATE/told"; echo sent; }; orch_crons_import x %1' _ "$here" 2>&1 | grep -c 'WARN .*crons record does not read; moved aside'; [[ -e $FLEET_STATE/orchestrator.crons ]] && echo kept || echo moved; cat "$FLEET_STATE"/orchestrator.crons.unread-* | head -c 12; echo; grep -c "did not read.*orchestrator.crons.unread-" "$FLEET_STATE/told")" '1
moved
{"session": 
1'
rm -f -- "$FLEET_STATE/orchestrator.crons" "$FLEET_STATE"/orchestrator.crons.unread-* "$FLEET_STATE/told"
# Ids that clean up to one fleet schedule id each still join, none replacing another.
cp -- "$FLEET_STATE/schedule.json" "$work/sched-770" 2>/dev/null; rm -f -- "$FLEET_STATE/schedule.json"
jq -cn '{session: "x", crons: [{id: "Ab", schedule: "1 * * * *", recurring: true, prompt: "one"}, {id: "ab", schedule: "2 * * * *", recurring: true, prompt: "two"},
  {id: "a b", schedule: "3 * * * *", recurring: true, prompt: "three"}, {id: "a-b", schedule: "4 * * * *", recurring: true, prompt: "four"}]}' >"$FLEET_STATE/orchestrator.crons"
check "#770: session crons whose ids clean up alike each keep their own fleet schedule job" \
  "$(bash -c '. "$1/lib.sh"; inbox_deliver() { echo sent; }; orch_crons_import x %1' _ "$here" 2>/dev/null; python3 -I "$here/schedule.py" list --json | jq -c 'sort_by(.id) | map([.id, .prompt])')" \
  '[["cron-a-b","three"],["cron-a-b-2","four"],["cron-ab","one"],["cron-ab-2","two"]]'
jq -cn '{session: "x", crons: [{id: "ab", prompt: "two"}, {id: "zz", prompt: "z"}, {id: "Ab", prompt: "one"}]}' >"$FLEET_STATE/orchestrator.crons"
f1=$(bash -c '. "$1/lib.sh"; orch_crons_of x' _ "$here" | jq -sc 'map([.prompt, .fid]) | sort')
jq -cn '{session: "x", crons: [{id: "Ab", prompt: "one"}, {id: "ab", prompt: "two"}, {id: "zz", prompt: "z"}]}' >"$FLEET_STATE/orchestrator.crons"
jq -cn '{session: "x", crons: [{id: "A", prompt: "upper"}, {id: "a", prompt: "lower"}, {id: "a-2", prompt: "own"}]}' >"$work/fid-res.json"
check "#770 review 4: a suffix never takes a name another cron cleans up to" \
  "$(bash -c '. "$1/lib.sh"; orch_crons_of x "$2"' _ "$here" "$work/fid-res.json" | jq -sc 'map([.prompt, .fid]) | sort')" \
  '[["lower","cron-a-3"],["own","cron-a-2"],["upper","cron-a"]]'
check "#770 review: each cron's fleet schedule id follows its own id, whatever order the record lists them in" \
  "$f1 $(bash -c '. "$1/lib.sh"; orch_crons_of x' _ "$here" | jq -sc 'map([.prompt, .fid]) | sort')" \
  '[["one","cron-ab"],["two","cron-ab-2"],["z","cron-zz"]] [["one","cron-ab"],["two","cron-ab-2"],["z","cron-zz"]]'
rm -f -- "$FLEET_STATE/schedule.json" "$FLEET_STATE/orchestrator.crons"
[[ -e $work/sched-770 ]] && mv -- "$work/sched-770" "$FLEET_STATE/schedule.json"
# shellcheck disable=SC2016 # the pattern names a variable literally
check "#444 review 5: no numeric setting in the resume service, fleet rotate or keepalive is read outside num_env (0/1 switches aside)" \
  "$(grep -nE '\$\{[A-Z_][A-Z0-9_]*:-[0-9]' "$here/resume-at-reset.sh" "$here/keepalive.sh" "$here/rotate.sh" | grep -v num_env | grep -vE '\$\{FLEET_(BROWSERS|VOICES):-1\} == 0' | sed "s|$here/||")" ""
check "#444 review 4: a refused value is never evaluated" "$([[ -e $work/pwned ]] && echo ran || echo never)" "never"
check "#444 review 4: the resume service stops on a quiet it cannot read, saying why, and moves nothing" \
  "$(out=$(FLEET_ROTATE_QUIET_S=5m bash "$here/resume-at-reset.sh" --once 2>&1 >/dev/null); rc=$?; printf '%s rc=%s' "$(head -1 <<<"$out")" "$rc")" \
  "error: FLEET_ROTATE_QUIET_S=5m refused: it takes a whole number from 60 to 3600 (unset, it is 300) rc=2"
check "#444 review 4: so does fleet rotate, which reads the same settings" \
  "$(FLEET_ROTATE_GRACE_S=0900x bash "$here/rotate.sh" status 2>&1 | head -1)" \
  "error: FLEET_ROTATE_GRACE_S=0900x refused: it takes a whole number from 60 to 3540 (unset, it is 1800)"
check "#515: the wall warns at the same budget the resume service acts on" \
  "$(grep -oE 'CONTEXT_BUDGET = [0-9]+' "$here/../src/fleet/ledger.js" | grep -oE '[0-9]+')" "$(bash -c '. "$1/lib.sh"; echo "$FLEET_CONTEXT_BUDGET"' _ "$here")"

echo "the orchestrator's handoff state and resume (#582)"
: >"$FLEET_LOG"; : >"$REGISTRY"
cat >"$work/bin/sc-handoff" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"$work/sc-handoff.calls"
case "\$*" in
  "--user cat fleet-watch.service") [[ -e $work/sc-unit ]] ;;
  "--user is-active --quiet fleet-watch.service") [[ -e $work/sc-active ]] ;;
  "--user is-active fleet-watch.service") if [[ -e $work/sc-active ]]; then echo active; else echo inactive; exit 3; fi ;;
  "--user enable --now fleet-watch.service") : >"$work/sc-active" ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$work/bin/sc-handoff"
ho() { FLEET_SYSTEMCTL="$work/bin/sc-handoff" FLEET_PS="$work/bin/ps" FLEET_NEEDS_YOU="$work/ho-needs.md" FLEET_CAP_CONF="$FLEET_STATE/cap.conf" FLEET_ACCOUNTS_JSON="$work/ho-accounts.json" FLEET_FINISHED="$work/ho-finished.tsv" FLEET_PAUSED="$work/ho-paused.tsv" bash "$here/handoff.sh" "$@"; } # ARGS
hj() { jq -r "$1" "$FLEET_STATE/handoff.json"; } # JQ
# needs-you.md as it is: bullets under the H1, then dated ## sections; a done line is no ask.
# shellcheck disable=SC2016 # the backticks are a code fence in the fixture's text
printf '<!-- budget: 900 words -->\n# Needs you\n\nSoonest first.\n\n- 🔴 IAAI registration Tue 12-15\n\n## Today, Fri 12-04\n\n- 📋 SMORES Doodle\n\n## Coming up\n\n- ✅ Spring enrollment checked\n- 📋 Wed 12-09: tell Reznik\n\n## Waiting on others\n\n- **Dima:** picks the CEDAR topic\n- 📋 ✅ done too\n* 📋 a star bullet <!-- schole:1:dropbox:2 -->\n  - 📋 an indented one\r\n\n```\n- not an ask: code\n```\n<!-- a comment\n- not an ask: commented out\n-->\n### Later\n\n- 📋 under a third-level heading <!-- see a -> b -->\n- 📋 after an arrow comment\n~~~\n- not an ask: tilde fence\n~~~\n<!-- a fence inside a comment:\n```\n-->\n- 📋 after a fenced comment\n  ```\n- not an ask: indented fence\n  ```\n' >"$work/ho-needs.md"
# fleet accounts --json as it reads: every source's shape.
cat >"$work/ho-accounts.json" <<'JSON'
[{"source":"claude","dir":"/c","label":"Personal","five_hour_room":55,"weekly_room":19,"five_hour_resets_at":1796473200,"weekly_resets_at":1796666400},
 {"source":"reading","account":"agy-primary","label":"Google AI Pro","windows":{"five_hour":100,"seven_day":4},"resets_at":{"five_hour":1796470153,"seven_day":1796718740}},
 {"source":"copilot","user":"ajbarea","month":"2026-12","unit":"AI credits","used":200,"in_plan":200,"room_pct":null},
 {"source":"api","org":"LDQIS","credit":{"unknown":"x"},"spend":{"unknown":"y"}},
 {"source":"api","org":"Lab","answers":{"state":"empty","observed_at":1796400000,"resets_at":1798761600},"credit":{"unknown":"x"},"spend":{"unknown":"y"}},
 {"source":"duet","name":"Duet RIT","text":"$256 of $500 (read 2 h ago)","room":true},
 {"source":"claude","dir":"/r","logged_in":false,"hint":"claude /login"},
 {"source":"reading","account":"x","label":"No windows"},
 {"source":"review","count":1,"cap":10,"refuse":false}]
JSON
: >"$work/ho-finished.tsv"; : >"$work/ho-paused.tsv"
printf 'order kv-larger\norder heph-388b\norder mermaid-ssr\n' >"$FLEET_STATE/cap.conf"
rm -f -- "$FLEET_STATE/handoff.json" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session"
check "#582: with no workers the state is written, valid, and says none" \
  "$(FLEET_NOW=$noon ho >/dev/null 2>&1; echo $?) $(hj '.workers | length') $(ho --check >/dev/null 2>&1; echo $?) $(hj '.checked.workers')" "0 0 0 $noon"
hw_run=$(pane horun '{"above":["⏺ Done. done 11:50 AM"]}')
hw_lim=$(pane holim '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'); settle
printf '%s\tkv-larger\t/b.src\t%s\t/w\t/cfg-a\n%s\tfix-304\t/c.src\t%s\t/w\t/cfg-b\n%%999\tgone-one\t/d.src\n' \
  "$hw_run" 33333333-2222-4333-8444-000000000001 "$hw_lim" 33333333-2222-4333-8444-000000000002 >"$REGISTRY"
FLEET_NOW=$noon ho --note "AJ asleep." >/dev/null 2>&1
check "#582: each worker's state: running, at a limit (its reset), gone" \
  "$(hj '[.workers[] | "\(.name)=\(.state)"] | join(" ")') | $(hj '.workers[1].note')" "kv-larger=running fix-304=limited gone-one=gone | resets 1:10pm"
check "#781: Duet's credit and the API credit's end are in the capacity" \
  "$(hj '[.capacity[] | select(.label | test("^(API credit|Duet)")) | "\(.label): \(.note)"] | join("; ")')" \
  "API credit (LDQIS): unknown: the Console Billing page shows it; API credit (Lab): empty until 2027-01-01; Duet RIT credit: \$256 of \$500 (read 2 h ago)"
check "#582: next slots are cap.conf's order names after the last one running" "$(hj '.next_slots | join(" ")')" "heph-388b mermaid-ssr"
check "#786: every needs-you line not done, with its heading (the real file's shape)" \
  "$(hj '[.asks[] | "\(.section)=\(.text)"] | join("|")')" "Needs you=🔴 IAAI registration Tue 12-15|Today, Fri 12-04=📋 SMORES Doodle|Coming up=📋 Wed 12-09: tell Reznik|Waiting on others=**Dima:** picks the CEDAR topic|Waiting on others=📋 a star bullet|Waiting on others=📋 an indented one|Later=📋 under a third-level heading|Later=📋 after an arrow comment|Later=📋 after a fenced comment"
check "#786: capacity reads each source's own fields; unknown says so; the review cap is no capacity" \
  "$(FLEET_NOW=$noon ho --show | sed -n '/^Capacity/,/^$/p' | grep -c . ) $(FLEET_NOW=$noon ho --show | grep -c 'Google AI Pro: 5-hour room 100%, week room 4%') $(FLEET_NOW=$noon ho --show | grep -c '^- GitHub Copilot use (ajbarea): 200 AI credits used in 2026-12, allowance unknown$') $(FLEET_NOW=$noon ho --show | grep -c '^- /r: signed out: claude /login$') $(FLEET_NOW=$noon ho --show | grep -c 'None%\|review')" "9 1 1 1 0"
cp "$work/ho-accounts.json" "$work/ho-accounts.keep"
jq '(.[] | select(.source == "copilot")) += {room_pct: 0, room_source: "refusal"}' "$work/ho-accounts.keep" >"$work/ho-accounts.json"
check "#849: Copilot's room says which source gave it" \
  "$(export FLEET_HANDOFF=$work/ho-849.json; FLEET_NOW=$noon ho >/dev/null 2>&1; FLEET_NOW=$noon ho --show | grep -c '^- GitHub Copilot use (ajbarea): 200 AI credits used in 2026-12, 0% room (refusal)$')" "1"
mv -f "$work/ho-accounts.keep" "$work/ho-accounts.json"
check "#786: a state written outside any session says so, never \"the orchestrator\"" \
  "$(FLEET_NOW=$noon ho --show | head -n 1 | grep -c 'by a command outside any session\( in pane %[0-9]*\)\?\.$')" "1"
# A queue: done names, the one running, one finished long ago with its brief refreshed, one paused.
printf 'order done-a\norder kv-larger\norder cp42\norder paused-one\norder heph-388b\n' >"$FLEET_STATE/cap.conf"
printf '%%0\tcp42\t/x\tcp\t/w\t/c\t2026-11-27T17:21:47-05:00\n%%1\tdone-a\t/x\tda\t/w\t/c\t2026-12-04T01:34:27-05:00\n' >"$work/ho-finished.tsv"
printf 'paused-one\tPAUSED 12-05 05:06: TIGRIS jobs until 18:10\t-\n' >"$work/ho-paused.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#786: next slots: an old finish behind newer ones is a task still to run; a paused one is listed apart" \
  "$(hj '.next_slots | join(" ")') | $(hj '[.paused[].name] | join(" ")') | $(FLEET_NOW=$noon ho --show | grep -c '^- paused: paused-one (PAUSED 12-05 05:06: TIGRIS jobs until 18:10)')" "cp42 heph-388b | paused-one | 1"
printf 'order urgent-new\norder done-a\norder kv-larger\norder cp42\norder paused-one\norder heph-388b\n' >"$FLEET_STATE/cap.conf"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 1: cap.conf is a priority list: a name added above the running agent shows first" "$(hj '.next_slots | join(" ")')" "urgent-new cp42 heph-388b"
: >"$work/ho-noreg.tsv"
REGISTRY="$work/ho-noreg.tsv" FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 1: with nothing running, the agent finished last marks the point; one not run since shows" "$(hj '.next_slots | join(" ")')" "urgent-new kv-larger cp42 heph-388b"
printf 'kv-larger\tPAUSED 12-05 05:06: TIGRIS\t-\n' >>"$work/ho-paused.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 1: an agent paused and running again is running, not listed paused" "$(hj '[.paused[].name] | join(" ")')" "paused-one"
: >"$work/ho-paused.tsv"
# Parallel agents finish out of priority order: none of those finishes is a task queued again.
printf 'order na\norder nb\norder kv-larger\norder nd\norder ne\n' >"$FLEET_STATE/cap.conf"
printf '%%1\tna\t/x\ta\t/w\t/c\t2026-12-03T10:00:00-05:00\n%%2\tnb\t/x\tb\t/w\t/c\t2026-12-01T10:00:00-05:00\n%%3\tnd\t/x\td\t/w\t/c\t2026-12-02T10:00:00-05:00\n' >"$work/ho-finished.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 2: finishes out of priority order are all done; only the name never run is next" "$(hj '.next_slots | join(" ")')" "ne"
# Two ordered agents run: the cut is the lower one, so a name finished between them is done.
printf 'order na\norder kv-larger\norder nc\norder fix-304\norder ne\norder na\n' >"$FLEET_STATE/cap.conf"
printf '%%1\tna\t/x\ta\t/w\t/c\t2026-12-03T10:00:00-05:00\n%%2\tnc\t/x\tc\t/w\t/c\t2026-11-27T10:00:00-05:00\n' >"$work/ho-finished.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 2: the cut is the last running agent; a name listed twice ranks by its first line" "$(hj '.next_slots | join(" ")')" "ne"
printf 'order heph-388b\n' >"$FLEET_STATE/cap.conf"
cp -- "$work/ho-needs.md" "$work/ho-needs-real.md"
printf -- '- 📋 before any heading\n' >"$work/ho-needs.md"
FLEET_NOW=$noon ho >/dev/null 2>&1
printf 'order na\norder nb\norder na\norder nc\n' >"$FLEET_STATE/cap.conf"; : >"$work/ho-finished.tsv"
REGISTRY="$work/ho-noreg.tsv" FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 3: a name listed twice is listed once, at its first line" "$(hj '.next_slots | join(" ")')" "na nb nc"
# A name read as queued again, or a running agent, lends no finish to the names below it.
printf 'order done-a\norder kv-larger\norder cp42\norder heph-388b\n' >"$FLEET_STATE/cap.conf"
printf '%%0\tcp42\t/x\tcp\t/w\t/c\t2026-11-27T17:21:47-05:00\n%%1\tdone-a\t/x\tda\t/w\t/c\t2026-12-04T01:34:27-05:00\n%%2\theph-388b\t/x\th\t/w\t/c\t2026-11-28T10:00:00-05:00\n%%3\tkv-larger\t/x\tk\t/w\t/c\t2026-11-20T10:00:00-05:00\n' >"$work/ho-finished.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 3: an old finish under a name queued again, or a running agent's, hides no next slot" "$(hj '.next_slots | join(" ")')" "cp42 heph-388b"
# A pause writes a finish: a long-paused agent above lends no floor either.
printf 'order done-a\norder paused-one\norder kv-larger\norder cp42\norder heph-388b\n' >"$FLEET_STATE/cap.conf"
printf '%%9\tpaused-one\t/x\tp\t/w\t/c\t2026-11-25T10:00:00-05:00\n' >>"$work/ho-finished.tsv"
printf 'paused-one\tPAUSED 11-25\t-\n' >"$work/ho-paused.tsv"
FLEET_NOW=$noon ho >/dev/null 2>&1
check "#788 review 4: a paused agent's finish hides no next slot" "$(hj '.next_slots | join(" ")')" "cp42 heph-388b"
: >"$work/ho-paused.tsv"
printf 'order heph-388b\n' >"$FLEET_STATE/cap.conf"; : >"$work/ho-finished.tsv"
check "#788 review 2: a line above every heading is filed under Top" "$(hj '[.asks[] | "\(.section)=\(.text)"] | join("|")')" "Top=📋 before any heading"
cp -- "$work/ho-needs-real.md" "$work/ho-needs.md"
printf 'order kv-larger\norder heph-388b\norder mermaid-ssr\n' >"$FLEET_STATE/cap.conf"
: >"$work/ho-finished.tsv"; : >"$work/ho-paused.tsv"
FLEET_NOW=$noon ho --note "AJ asleep." >/dev/null 2>&1
check "#582: the watcher unit's state is recorded" "$(hj '.watcher.unit')" "missing"
check "#582: notes carried as given" "$(hj '.notes')" "AJ asleep."
check "#582: fresh, every section reads checked" "$(FLEET_NOW=$((noon + 60)) ho --show | grep -c 'unverified since') $(FLEET_NOW=$((noon + 60)) ho --show | grep -c '^Workers (checked ')" "0 1"
check "#582 (#759): past its window a section reads unverified since its check, never as fact" \
  "$(FLEET_NOW=$((noon + 700)) ho --show | grep -c '^Workers (unverified since .*: check it live before repeating it):') $(FLEET_NOW=$((noon + 700)) ho --show | grep -c '^fleet schedule (checked ')" "1 1"
cp -- "$FLEET_STATE/handoff.json" "$work/ho-good.json"
jq 'del(.capacity)' "$work/ho-good.json" >"$work/ho-bad.json"
check "#582: the validator refuses a state missing a field, naming it" \
  "$(ho --check "$work/ho-bad.json" 2>&1 >/dev/null | grep -c 'missing field: capacity'; ho --check "$work/ho-bad.json" >/dev/null 2>&1; echo $?)" "1
1"
hook_ss() { # SESSION [AGENT]: the hook's SessionStart output for SESSION
  jq -cn --arg s "$1" '{session_id: $s, hook_event_name: "SessionStart", source: "startup"}' |
    KLEPSYDRA_AGENT=${2:-} FLEET_HANDOFF_PY="$here/handoff.py" bash "$here/../hooks/klepsydra-orchestrator.sh"
}
OS=aaaaaaaa-0000-4000-8000-0000000005a2
printf '%s\n' "$OS" >"$FLEET_STATE/orchestrator.session"
check "#582: the hook gives the orchestrator on record the state, stale sections marked" \
  "$(FLEET_NOW=$((noon + 700)) hook_ss "$OS" | jq -r '.hookSpecificOutput.additionalContext' | grep -c '^Workers (unverified since')" "1"
check "#582: and a session launched as the orchestrator, not yet on record" \
  "$(hook_ss aaaaaaaa-0000-4000-8000-0000000005a3 heph | jq -r '.hookSpecificOutput.hookEventName')" "SessionStart"
check "#582: a worker's session start gets nothing" "$(hook_ss aaaaaaaa-0000-4000-8000-0000000005a4 kv-larger | wc -c)" "0"
check "#770: nor does a headless job named after a face (launch.sh starts a face's name as heph)" "$(hook_ss aaaaaaaa-0000-4000-8000-0000000005a5 athena | wc -c)" "0"
hook_nested() { # AGENT: the hook run under a fake /proc where a claude -p runs under the orchestrator's claude
  ( fp=$work/fakeproc me=$BASHPID
    for row in "$me bash 9001" "9001 claude 9002" "9002 bash 9003" "9003 claude 1"; do
      read -r pid comm ppid <<<"$row"; mkdir -p "$fp/$pid"
      printf '%s (%s) S %s 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0\n' "$pid" "$comm" "$ppid" >"$fp/$pid/stat"
      printf '%s\n' "$comm" >"$fp/$pid/comm"; printf '%s\0' "$comm" >"$fp/$pid/cmdline"
    done
    jq -cn '{session_id: "aaaaaaaa-0000-4000-8000-0000000005a6", hook_event_name: "SessionStart", source: "startup"}' |
      KLEPSYDRA_PROC=$fp KLEPSYDRA_AGENT=$1 FLEET_HANDOFF_PY="$here/handoff.py" bash "$here/../hooks/klepsydra-orchestrator.sh" )
}
check "#582 (review 1): a claude -p the orchestrator starts (his name inherited) gets nothing" "$(hook_nested heph | wc -c)" "0"
check "#770: only heph as launch.sh writes it is the orchestrator's; HEPH, which launch.sh starts as a worker, gets nothing" \
  "$(hook_ss aaaaaaaa-0000-4000-8000-0000000005a7 HEPH | wc -c)" "0"
jq '.next_slots = [1]' "$work/ho-good.json" >"$work/ho-bad2.json"
check "#582 (review 1): what --check calls valid renders (a slot that is no name is refused)" \
  "$(ho --check "$work/ho-bad2.json" >/dev/null 2>&1; echo $?)" "1"
printf '{' >"$FLEET_STATE/handoff.json"
check "#582: a state that does not read: the hook says so and names fleet handoff --resume" \
  "$(hook_ss "$OS" | jq -r '.hookSpecificOutput.additionalContext' | grep -c 'none valid at .*fleet handoff --resume')" "1"
cp -- "$work/ho-good.json" "$FLEET_STATE/handoff.json"
# --resume, as the new orchestrator's first step.
op_old=$(pane hoold "$rot_idle"); op_new=$(pane honew "$rot_idle"); settle
NS=aaaaaaaa-0000-4000-8000-0000000005b2
jq -cn --arg p "$op_new" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, orchestrator: true, face: "bf_emma"}' >"$KLEPSYDRA_DIR/fleet/$NS.json"
jq -cn --arg p "$hw_run" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/33333333-2222-4333-8444-000000000001.json"
printf '%s\n' "$op_old" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$OS" >"$FLEET_STATE/orchestrator.session"
jq -cn --arg p "$op_old" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, orchestrator: true}' >"$KLEPSYDRA_DIR/fleet/$OS.json"
jq -cn --arg s "$OS" '{session: $s, at: 1, crons: [{id: "Dx1", schedule: "47 6 * * *", recurring: true, prompt: "Duet sync"}]}' >"$FLEET_STATE/orchestrator.crons"
hres() { TMUX="/tmp/tmux-x/$FLEET_SOCK,1,0" TMUX_PANE=$1 FLEET_NOW=$noon ho --resume 2>&1; } # PANE
check "#582: --resume refuses a session whose card is no orchestrator's" "$(hres "$hw_run" | grep -c 'is no orchestrator'; cat "$FLEET_STATE/orchestrator.pane")" "1
$op_old"
: >"$work/sc-unit"; rm -f -- "$work/sc-active" "$work/sc-handoff.calls"
out=$(hres "$op_new")
check "#582: --resume records the new session (pane, session, face)" \
  "$(cat "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.face" | tr '\n' ' ')" "$op_new $NS athena "
check "#582: the last session's crons wait while its pane is open, said plainly" \
  "$(grep -c "^failed: its session crons wait until the pane closes" <<<"$out") $([[ -e $FLEET_STATE/orchestrator.crons.prev-$OS ]] && echo kept)" "1 kept"
check "#582: the watcher unit is started when it is not running" \
  "$(grep -c '^ok: started the pane watcher unit' <<<"$out") $(grep -c 'enable --now fleet-watch.service' "$work/sc-handoff.calls")" "1 1"
check "#582: and the state is written from the live fleet" "$(grep -c "^ok: wrote $FLEET_STATE/handoff.json" <<<"$out") $(hj '.orchestrator.pane')" "1 $op_new"
# The new session's turn ends meanwhile: its Stop, now on record, writes its own (empty) list.
jq -cn --arg s "$NS" '{session_id: $s, hook_event_name: "Stop", session_crons: []}' | bash "$here/../hooks/klepsydra-orchestrator.sh"
check "#582 (review 1): the new session's stop writes orchestrator.crons with its own list" "$(jq -r '.session' "$FLEET_STATE/orchestrator.crons")" "$NS"
t kill-window -t "$op_old"; settle
out=$(hres "$op_new")
check "#582: run again once the old pane is gone: its crons join fleet schedule, the watcher already runs" \
  "$(grep -c "^ok: the last session's crons, as his last stop left them, went to fleet schedule" <<<"$out") $(python3 -I "$here/schedule.py" list --json | jq -r '.[].id' | grep -cx cron-dx1) $(grep -c '^ok: the pane watcher unit runs' <<<"$out")" "1 1 1"
printf '[{"cron": "18 7,10 * * *", "prompt": "VIP mail watch"}, {"cron": "bad", "prompt": "x"}, {"cron": "20 17 %s *", "prompt": "words of a prompt"}]' \
  "$(date -d '2 days ago' '+%-d %-m')" >"$FLEET_STATE/cron-prompts-1205.json"
: >"$FLEET_LOG"
out=$(hres "$op_new"); rc=$?
check "and its log line says which list was refused, with no word of a prompt" \
  "$(grep -c 'words of a prompt' <<<"$out") $(jq -r 'select(.event == "fleet.handoff.step_failed") | .why' "$FLEET_LOG" | grep -c '^cron-prompts-1205.json not all added') $(grep -c 'words of a prompt' "$FLEET_LOG")" "1 1 0"
check "#582: a cron-prompts file is added (each id from its content), a refusal named, the run fails" \
  "$(grep -c '^  added: cron-.* (18 7,10 \* \* \*, recurring)' <<<"$out") $(grep -c '^  refused: ' <<<"$out") rc=$rc" "1 1 rc=1"
printf '[{"cron": "18 7,10 * * *", "prompt": "VIP mail watch"}]' >"$FLEET_STATE/cron-prompts-1205.json"
out=$(hres "$op_new"); rc=$?
out2=$(hres "$op_new")
check "#582: once added it is not added again" "$(grep -c '^ok: cron-prompts-1205.json already added' <<<"$out2") rc=$rc" "1 rc=0"
touch -d '1 hour ago' "$FLEET_STATE/cron-prompts-1205.json"
yday=$(date -d "@$((noon - 86400))" '+%-d %-m')
printf '[{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Athena)"}, {"cron": "20 17 %s *", "prompt": "IAAI reminder"}]' "$yday" >"$FLEET_STATE/cron-prompts-1206.json"
out=$(hres "$op_new"); rc=$?
check "#582 (review 1): the next face's list replaces the jobs the last list added (one job a schedule), a passed one-shot skipped" \
  "$(grep -c '^  replaced: cron-' <<<"$out") $(grep -c '^  skipped: .*its time has passed' <<<"$out") $(python3 -I "$here/schedule.py" list --json | jq '[.[] | select(.cron == "18 7,10 * * *")] | length') $(python3 -I "$here/schedule.py" list --json | jq -r '.[] | select(.cron == "18 7,10 * * *") | .prompt') rc=$rc" \
  "1 1 1 VIP mail watch (Athena) rc=0"
rm -f -- "$FLEET_STATE/cron-prompts-1206.json"
printf '%s\t%s\n' "$hw_run" bbbbbbbb-0000-4000-8000-0000000005c1 >"$FLEET_STATE/orchestrator.previous"
out=$(hres "$op_new")
check "#582 (review 1): a former orchestrator's pane id now naming another agent's pane is left alone, never waited on" \
  "$(grep -c "^ok: pane $hw_run no longer runs the last orchestrator's session bbbbbbbb: left alone" <<<"$out") $(t display -p -t "$hw_run" '#{pane_id}') $([[ -e $FLEET_STATE/orchestrator.previous ]] && echo kept || echo gone)" "1 $hw_run gone"
# His card left stale (killed: no SessionEnd), still naming the pane id a worker now holds.
jq -cn --arg p "$hw_run" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, orchestrator: true}' >"$KLEPSYDRA_DIR/fleet/bbbbbbbb-0000-4000-8000-0000000005c1.json"
printf '%s\t%s\n' "$hw_run" bbbbbbbb-0000-4000-8000-0000000005c1 >"$FLEET_STATE/orchestrator.previous"
out=$(hres "$op_new"); rc=$?
check "#582 (review 2): his stale card naming that pane changes nothing: the live session there is the worker's" \
  "$(grep -c "^ok: pane $hw_run no longer runs the last orchestrator's session bbbbbbbb: left alone" <<<"$out") $([[ -e $FLEET_STATE/orchestrator.previous ]] && echo kept || echo gone)" "1 gone"
rm -f -- "$KLEPSYDRA_DIR/fleet/bbbbbbbb-0000-4000-8000-0000000005c1.json"
# A hand handover from a session whose crons record does not read.
printf '%s\n' "%9998" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' cccccccc-0000-4000-8000-0000000005d1 >"$FLEET_STATE/orchestrator.session"
printf '{"session": "cccccccc-0000-4000-8000-0000000005d1", "crons": [' >"$FLEET_STATE/orchestrator.crons"
out=$(hres "$op_new")
check "#582 (review 3): a crons record that does not read is kept aside on a hand handover, never dropped" \
  "$(grep -c "^ok: the last session's crons, as his last stop left them, went to fleet schedule" <<<"$out") $(compgen -G "$FLEET_STATE/orchestrator.crons.prev-cccccccc-0000-4000-8000-0000000005d1.unread-*" | grep -c .)" "1 1"
rm -f -- "$FLEET_STATE"/orchestrator.crons.prev-cccccccc-0000-4000-8000-0000000005d1.unread-* "$FLEET_STATE/orchestrator.crons"
printf '%s\n' "%9999" >"$FLEET_STATE/orchestrator.pane"
out=$(FLEET_HANDOFF_LOCK_WAIT=1 while_held "$FLEET_STATE/.schedule-tick.lock" hres "$op_new"); rc=$?
check "#582 (review 1): while a move holds the tick lock --resume changes nothing and says so" \
  "$(grep -c "^failed: fleet schedule's tick lock stayed held 1 s (a move of the orchestrator" <<<"$out") $(cat "$FLEET_STATE/orchestrator.pane") rc=$rc" "1 %9999 rc=1"
printf '%s\n' "$op_new" >"$FLEET_STATE/orchestrator.pane"
cp -- "$FLEET_STATE/schedule.json" "$work/ho-sched.json"; printf '{' >"$FLEET_STATE/schedule.json"
check "#582 (review 1): a section that does not read is written as not read; the rest stands" \
  "$(FLEET_NOW=$noon ho >/dev/null 2>&1; echo $?) $(hj '.checked.schedule') $(hj '.checked.workers') $(FLEET_NOW=$noon ho --show | grep -c '^fleet schedule (not read when the state was written: check it live):')" "0 0 $noon 1"
cp -- "$work/ho-sched.json" "$FLEET_STATE/schedule.json"
printf '{not json' >"$FLEET_STATE/orchestrator.crons"
check "#582 (review 2): needs-you.md and the crons record that do not read are not read, never \"none\"" \
  "$(FLEET_NOW=$noon FLEET_NEEDS_YOU=$work/no-such-needs.md bash -c 'FLEET_SYSTEMCTL="$1" FLEET_PS="$2" FLEET_CAP_CONF="$3" FLEET_ACCOUNTS_JSON="$5" bash "$4/handoff.sh"' _ "$work/bin/sc-handoff" "$work/bin/ps" "$FLEET_STATE/cap.conf" "$here" "$work/ho-accounts.json" >/dev/null 2>&1; echo $?) $(hj '.checked.asks') $(hj '.checked.session_crons') $(FLEET_NOW=$noon ho --show | grep -c "^AJ's needs-you lines, 0 (not read")" "0 0 0 1"
rm -f -- "$FLEET_STATE/orchestrator.crons"
rm -f -- "$FLEET_STATE/cron-prompts-1205.json" "$FLEET_STATE/.cron-prompts-added" "$work/sc-unit"
check "#582: with no cron file and no watcher unit, the run names the fix (fleet install)" \
  "$(hres "$op_new" | grep -c '^failed: no fleet-watch.service unit: run fleet install') $(hres "$op_new" | grep -c cron-prompts)" "1 0"
check "#1048: and the fleet log names that step, not only how many failed" \
  "$(jq -r 'select(.event == "fleet.handoff.step_failed") | [.level, .why] | join(" ")' "$FLEET_LOG" | tail -1)" \
  "WARN no fleet-watch.service unit: run fleet install, then fleet handoff --resume again"
t kill-window -t "$op_new"; t kill-window -t "$hw_run"; t kill-window -t "$hw_lim"
rm -f -- "$FLEET_STATE/handoff.json" "$FLEET_STATE/orchestrator."* "$FLEET_STATE/cap.conf" "$FLEET_STATE/schedule.json" "$FLEET_STATE/.cron-prompts-ids" "$FLEET_STATE/task-cp42.src" "$FLEET_STATE/task-done-a.src" "$KLEPSYDRA_DIR/fleet/$NS.json" "$KLEPSYDRA_DIR/fleet/$OS.json" "$KLEPSYDRA_DIR/fleet/33333333-2222-4333-8444-000000000001.json"
: >"$REGISTRY"

echo "the view follows the orchestrator (#773, #775)"
: >"$FLEET_LOG"
vo=$(pane vold "$rot_idle"); vn=$(pane vnew "$rot_idle"); settle
t select-window -t "$vo"
check "#773: with no client attached, the session's own view moves to the new pane, counted as one" \
  "$(t list-clients -F x | grep -c .) $(view_follow "$vo" "$vn" test) $(t display -p -t fleet: '#{pane_id}') $(jq -r 'select(.event == "fleet.view.moved") | .client' "$FLEET_LOG")" "0 1 $vn none"
t select-window -t "$vo"; : >"$FLEET_LOG"
vx=$(t new-session -d -P -F '#{pane_id}' -s v773 'sleep 600')
check "#773: with no client, a successor in another session is no move: the old session still shows the old pane" \
  "$(view_follow "$vo" "$vx" test) $(t display -p -t fleet: '#{pane_id}') $(jq -c 'select(.event == "fleet.view.moved")' "$FLEET_LOG" | grep -c .)" "0 $vo 0"
t kill-session -t v773
: >"$FLEET_LOG"
# A client attached to the fleet's session, as AJ's terminal is (read-only, as he attaches).
# TERM is set because a CI runner sets none: tmux then refuses the client ("open terminal
# failed: terminal does not support clear") and every view check would read an empty pane.
vclog="$work/attach773.log"
TERM=xterm-256color script -qfc "tmux -L $FLEET_SOCK attach -r -t fleet" "$vclog" >/dev/null 2>&1 </dev/null &
vcl=$!
for _ in $(seq 50); do [[ -n $(t list-clients -F '#{client_name}') ]] && break; sleep 0.1; done
vc=$(t list-clients -F '#{client_name}' | head -n 1)
# Every view check below needs that client, so a refused attach stops the run here with
# tmux's own words rather than failing each check on an empty pane id.
if [[ -n $vc ]]; then vattached=attached; else vattached=$(tr -d '\r' <"$vclog" 2>/dev/null | grep -v '^Script ' | tail -n 3); fi
check "#773: the test client attached (else: what tmux said)" "$vattached" attached
[[ -n $vc ]] || exit 1
# The pane that client shows, read from list-clients: display-message -c falls back to
# another client's view when the client is gone, which would pass every check vacuously.
client_pane() { t list-clients -F '#{client_name} #{pane_id}' | awk -v c="$vc" '$1 == c { print $2 }'; }
t select-window -t "$vo"
check "#773: the client shows the old orchestrator before the move" "$(client_pane)" "$vo"
moved=$(view_follow "$vo" "$vn" test)
check "#773: view_follow switches every client showing the old pane to the new one, and logs it (#775)" \
  "$moved $(client_pane) $(jq -r 'select(.event == "fleet.view.moved") | "\(.client)>\(.from)>\(.to)>\(.why)"' "$FLEET_LOG")" "1 $vn $vc>$vo>$vn>test"
t select-window -t "$vo"; : >"$FLEET_LOG"
vw=$(pane vwork "$rot_idle"); settle
t select-window -t "$vw"
check "#773: a client watching another pane is left where it is" "$(view_follow "$vo" "$vn" test) $(client_pane) $(jq -c 'select(.event == "fleet.view.moved")' "$FLEET_LOG" | grep -c .)" "0 $vw 0"
t kill-window -t "$vw"
t select-window -t "$vo"
vx=$(t new-session -d -P -F '#{pane_id}' -s v773 'sleep 600')
check "#773: a successor in another session takes the client there (switch-client)" "$(view_follow "$vo" "$vx" test) $(client_pane)" "1 $vx"
# Back to the fleet session first: a session killed under its client detaches it.
t switch-client -c "$vc" -t "$vo"; t kill-session -t v773
# The resume service's move, with the client on the old orchestrator: it watches the new one after.
cat >"$work/launch-v773.sh" <<EOF
#!/usr/bin/env bash
np=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
echo "pane=\$np session=aaaaaaaa-0000-4000-8000-0000000007f3 account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-v773.sh"
# Heph at a limit on account a, with room on b.
login a; login b; reading a Personal 100 5000; reading b RIT 10 4000; printf 'handoff\n' >"$work/HEPH.md"
: >"$work/moved"; rm -f "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/resume-state"
vh=$(pane vheph "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$vh" >"$FLEET_STATE/orchestrator.pane"
t select-window -t "$vh"
LAUNCH="$work/launch-v773.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
vnh=$(cat "$FLEET_STATE/orchestrator.pane")
check "#773: after the resume service's move the client shows the new orchestrator" "$([[ $vnh != "$vh" ]] && echo moved) $(client_pane)" "moved $vnh"
t kill-window -t "$vnh" 2>/dev/null; t kill-window -t "$vh" 2>/dev/null
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json" "$FLEET_STATE/orchestrator.config" "$FLEET_STATE/resume-state"
# fleet handoff --resume, the new face's first step after a hand launch: the view moves before the close.
vr_old=$(pane vrold "$rot_idle"); vr_new=$(pane vrnew "$rot_idle"); settle
VRS=aaaaaaaa-0000-4000-8000-0000000007f4
jq -cn --arg p "$vr_new" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, orchestrator: true}' >"$KLEPSYDRA_DIR/fleet/$VRS.json"
printf '%s\n' "$vr_old" >"$FLEET_STATE/orchestrator.pane"; rm -f -- "$FLEET_STATE/orchestrator.session"
t select-window -t "$vr_old"
: >"$work/sc-unit"
hres "$vr_new" >/dev/null
check "#773: fleet handoff --resume shows the new orchestrator before it closes the old pane" "$(client_pane)" "$vr_new"
t kill-window -t "$vr_old" 2>/dev/null; t kill-window -t "$vr_new" 2>/dev/null
rm -f -- "$KLEPSYDRA_DIR/fleet/$VRS.json" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.previous" "$FLEET_STATE/orchestrator.face" "$FLEET_STATE/handoff.json" "$work/sc-unit"
# A successor launched by hand (FLEET_SUCCEEDS naming orchestrator.session) takes the view at once;
# the move's own launch (FLEET_VIEW_FOLLOW=0) leaves it to retire_into.
cat >"$work/launcher-v773.sh" <<'EOF'
#!/usr/bin/env bash
tmux -L "$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "$3" "$KLEPSYDRA_CLAUDE"
EOF
printf 'Take over.\n' >"$work/v773.src"
vl_old=$(pane vlold "$rot_idle"); settle
VLS=aaaaaaaa-0000-4000-8000-0000000007f5
printf '%s\n' "$vl_old" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$VLS" >"$FLEET_STATE/orchestrator.session"
vl_launch() { # SUCCEEDS [FOLLOW]: launch.sh succeeding SUCCEEDS, the client on the old pane; prints the new pane
  t select-window -t "$vl_old"
  FLEET_SUCCEEDS=$1 FLEET_VIEW_FOLLOW=${2:-1} LAUNCHER="$work/launcher-v773.sh" BRIEF="$work/v773.src" launch vlnew '{"above":["Claude Code"]}' | grep -o 'pane=%[0-9]*' | cut -d= -f2
}
: >"$FLEET_LOG"
vl_new=$(vl_launch "$VLS")
check "#773: a successor launched by hand takes the client's view at once, logged as moved" \
  "$([[ -n $vl_new ]] && echo launched) $(client_pane) $(jq -r 'select(.event == "fleet.view.moved") | .why' "$FLEET_LOG")" "launched $vl_new launch succeeds the orchestrator"
t kill-window -t "$vl_new" 2>/dev/null
vl_new=$(vl_launch "$VLS" 0)
check "#773: with FLEET_VIEW_FOLLOW=0 (the move's launch) the view stays for retire_into" "$([[ -n $vl_new ]] && echo launched) $(client_pane)" "launched $vl_old"
t kill-window -t "$vl_new" 2>/dev/null
vl_new=$(vl_launch aaaaaaaa-0000-4000-8000-0000000007f6)
check "#773: a launch succeeding a session that is not the orchestrator on record leaves the view" "$([[ -n $vl_new ]] && echo launched) $(client_pane)" "launched $vl_old"
t kill-window -t "$vl_new" 2>/dev/null
t select-window -t "$vl_old"
vl_out=$(FLEET_SUCCEEDS=$VLS LAUNCHER="$work/launcher-v773.sh" BRIEF="$work/v773.src" launch vlnew '{"above":["Claude Code"],"on_submit":"limit"}')
vl_new=$(grep -o 'pane=%[0-9]*' <<<"$vl_out" | cut -d= -f2)
check "#773: a successor whose brief did not start (at a limit) leaves AJ on the live one" "$([[ -n $vl_new ]] && echo launched) ${vl_out##* } $(client_pane)" "launched brief=blocked-by-limit $vl_old"
t kill-window -t "$vl_new" 2>/dev/null; t kill-window -t "$vl_old" 2>/dev/null
: >"$REGISTRY"; rm -f -- "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/orchestrator.pane"
# A dead pane never holds the view: its viewer goes to the orchestrator and it closes.
t set -g remain-on-exit failed
vorch=$(pane vorch "$rot_idle"); settle
printf '%s\n' "$vorch" >"$FLEET_STATE/orchestrator.pane"
vd=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 1; exit 143')
t select-window -t "$vd"
pane_ended "$vd"
: >"$FLEET_LOG"
KLEPSYDRA_FLEET_LIB="$here/lib.sh" KLEPSYDRA_DEAD_DIR="$work/dead773" \
  bash "$here/../hooks/klepsydra-pane-died.sh" "$(t display -p '#{socket_path}')" "$vd" 2>/dev/null
check "#773: a dead pane in view hands its viewer to the orchestrator and closes, its screen saved" \
  "$(client_pane) $(t list-panes -a -F '#{pane_id}' | grep -cx -- "$vd") $(find "$work/dead773" -maxdepth 1 -name "*.txt" | grep -c .)" "$vorch 0 1"
check "#775: its death is logged with the status and who watched it" \
  "$(jq -r 'select(.event == "fleet.pane.died") | "\(.pane) \(.status) \(.viewers)"' "$FLEET_LOG")" "$vd 143 $vc"
# A dead pane no one watches, not a former orchestrator: started again on its saved screen, as before.
t select-window -t "$vorch"
vd2=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 1; exit 3')
pane_ended "$vd2"
KLEPSYDRA_FLEET_LIB="$here/lib.sh" KLEPSYDRA_DEAD_DIR="$work/dead773" \
  bash "$here/../hooks/klepsydra-pane-died.sh" "$(t display -p '#{socket_path}')" "$vd2" 2>/dev/null
check "#773: one no one watched is kept on its saved screen (tmux 3.4), the view untouched" \
  "$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$vd2") $(client_pane)" "1 $vorch"
t kill-window -t "$vd2" 2>/dev/null
# A former orchestrator's dead pane (orchestrator.previous) is closed though no one watched it.
vd3=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 1; exit 143')
printf '%s\t%s\n' "$vd3" aaaaaaaa-0000-4000-8000-0000000007f7 >"$FLEET_STATE/orchestrator.previous"
pane_ended "$vd3"
KLEPSYDRA_FLEET_LIB="$here/lib.sh" KLEPSYDRA_DEAD_DIR="$work/dead773" \
  bash "$here/../hooks/klepsydra-pane-died.sh" "$(t display -p '#{socket_path}')" "$vd3" 2>/dev/null
check "#773: a former orchestrator's dead pane is closed though no one watched it, the view untouched" \
  "$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$vd3") $(client_pane)" "0 $vorch"
t kill-window -t "$vd3" 2>/dev/null
# On another server than the fleet's (the conf goes on every one the launcher starts),
# the records name nothing: a watched dead pane, listed as a former orchestrator too, is kept.
vd4=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 1; exit 143')
printf '%s\t%s\n' "$vd4" aaaaaaaa-0000-4000-8000-0000000007f8 >"$FLEET_STATE/orchestrator.previous"
t select-window -t "$vd4"
pane_ended "$vd4"
FLEET_SOCK=not-the-fleet KLEPSYDRA_FLEET_LIB="$here/lib.sh" KLEPSYDRA_DEAD_DIR="$work/dead773" \
  bash "$here/../hooks/klepsydra-pane-died.sh" "$(t display -p '#{socket_path}')" "$vd4" 2>/dev/null
check "#773 review 3: on a server not the fleet's, a watched dead pane stays with its viewer" \
  "$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$vd4") $(client_pane)" "1 $vd4"
t select-window -t "$vorch"; t kill-window -t "$vd4" 2>/dev/null; rm -f -- "$FLEET_STATE/orchestrator.previous"
t set -gu remain-on-exit
t kill-window -t "$vorch" 2>/dev/null; t kill-window -t "$vo" 2>/dev/null; t kill-window -t "$vn" 2>/dev/null
kill "$vcl" 2>/dev/null; wait "$vcl" 2>/dev/null
rm -f -- "$FLEET_STATE/orchestrator.pane"

echo "the watcher as a service: a wake never ends the watch (#558)"
: >"$FLEET_LOG"; rm -f -- "$FLEET_STATE/watch-reported" "$FLEET_STATE/watch-pending"
until_in() { local i; for i in $(seq "$((${3:-20} * 10))"); do grep -q -- "$2" "$1" 2>/dev/null && return 0; sleep 0.1; done; return 1; } # FILE TEXT [SECS]
wl_o=$(pane wlorch "$rot_idle"); wl_w=$(pane wlwork '{"above":["⏺ working"],"busy":true}'); settle
printf '%s\n' "$wl_o" >"$FLEET_STATE/orchestrator.pane"
printf '%s\tkv-larger\t/b.src\n' "$wl_w" >"$REGISTRY"
mkdir -p "$FLEET_STATE/ci"; : >"$FLEET_STATE/ci/alerts.jsonl"; echo 0 >"$FLEET_STATE/ci/alerts.seen"
# A tmux for the watcher (#1059): a pane named in wl-dies-before goes just before its screen is read,
# one in wl-dies-after just after a screen with no done line was, the two gaps a crash can fall in once
# it was reported. The screen of one in wl-blank reads empty, and no list comes while wl-nolist is there.
# One in wl-dies-told goes right after the look that finds it idle, and one in wl-works-told shows the
# state in wl-next (its mark: next) before that look returns: a look of a watch that logged it is watching
# it, since a new watch looks at each pane once before that. The loop's first own look at one in
# wl-blank-told reads empty, once. Those in wl-dies-two go together, just before watch-panes lists them.
# The one in wl-dies-seen goes once the loop said the agents changed, before it lists them again. Each
# look a file changed leaves a line in wl-met.
mkdir -p "$work/wlbin"
cat >"$work/wlbin/tmux" <<EOF
#!/usr/bin/env bash
real=$(command -v tmux)
pane=\${!#}
by=\$(tr '\\0' ' ' <"/proc/\$PPID/cmdline")
named() { [[ " \$* " == *" capture-pane "* && \$pane == "\$(cat "$work/wl-\$when" 2>/dev/null)" ]]; }
met() { echo "\$1" >>"$work/wl-met"; }
if [[ " \$* " == *" list-panes "* ]]; then
  if [[ -e "$work/wl-nolist" ]]; then [[ \$by == *watch-loop.sh* ]] && met nolist; exit 1; fi
  [[ \$by == *watch-loop.sh* ]] && met look
  if read -r p n 2>/dev/null <"$work/wl-dies-seen" && tail -n "+\$n" "$FLEET_LOG" | grep -q "the agents changed"; then
    "\$real" "\$1" "\$2" kill-pane -t "\$p"; rm -f -- "$work/wl-dies-seen"; met seen
  fi
  if [[ \$by == *watch-panes.sh* ]] && mv -- "$work/wl-dies-two" "$work/wl-two" 2>/dev/null; then
    for p in \$(cat "$work/wl-two"); do "\$real" "\$1" "\$2" kill-pane -t "\$p"; done; met two
  fi
fi
when=blank; if named "\$@"; then met blank; exit 0; fi
if [[ \$by == *watch-loop.sh* ]]; then
  when=blank-told; if named "\$@"; then rm -f -- "$work/wl-blank-told"; met blank-told; exit 0; fi
else
  for when in dies-told works-told; do
    named "\$@" || continue
    out=\$("\$real" "\$@")
    if [[ \$out == *"done 1"* ]] && grep '"watching"' "$FLEET_LOG" | tail -1 | grep -qw -- "\$pane"; then
      if [[ \$when == dies-told ]]; then "\$real" "\$1" "\$2" kill-pane -t "\$pane"; else
        mv -f -- "$work/wl-next" "$work/wlnext.json"
        for _ in {1..200}; do read -r got 2>/dev/null <"$work/wlnext.json.drawn"; [[ \$got == next ]] && break; sleep 0.05; done
      fi
      rm -f -- "$work/wl-\$when"; met "\$when"
    fi
    printf '%s\n' "\$out"; exit 0
  done
fi
when=dies-before; if named "\$@"; then "\$real" "\$1" "\$2" kill-pane -t "\$pane"; fi
when=dies-after
if named "\$@"; then
  out=\$("\$real" "\$@"); rc=\$?
  [[ \$out == *"done 1"* ]] || "\$real" "\$1" "\$2" kill-pane -t "\$pane"
  printf '%s\n' "\$out"
  exit "\$rc"
fi
exec "\$real" "\$@"
EOF
chmod +x "$work/wlbin/tmux"
ASK_OPTS=-n ASK_LOCK="$FLEET_STATE/.schedule-tick.lock" PATH="$work/wlbin:$work/askbin:$PATH" FLEET_WATCH_IDLE_S=0 FLEET_WATCH_TICK_S=1 bash "$here/watch-loop.sh" 2>"$work/wl.err" &
wl=$! wl_fails=$fail
sleep 1
printf '%s\n' '{"wake": true, "kind": "red", "repo": "klepsydra", "branch": "main", "text": "CI Pipeline failed", "run_id": 1}' >>"$FLEET_STATE/ci/alerts.jsonl"
until_in "$work/wlorch.log" "SUBMIT fleet-watch: CI RED klepsydra main" 30
check "#558: a CI alert wakes the orchestrator by fleet send" "$(grep -c '^SUBMIT fleet-watch: CI RED klepsydra main: CI Pipeline failed' "$work/wlorch.log")" "1"
state wlorch "$rot_idle"; sleep 3
check "#558: after that wake the watch is still live" "$(kill -0 "$wl" 2>/dev/null && echo live || echo ended) $(jq -c 'select(.event == "fleet.watch.wake")' "$FLEET_LOG" | grep -c .)" "live 1"
printf '%s\n' '{"wake": true, "kind": "red", "repo": "techne", "branch": "main", "text": "bench red", "run_id": 2}' >>"$FLEET_STATE/ci/alerts.jsonl"
until_in "$work/wlorch.log" "SUBMIT fleet-watch: CI RED techne main" 30
check "#558: and the next alert wakes him too, with no re-arm" "$(grep -c '^SUBMIT fleet-watch: CI RED techne main' "$work/wlorch.log")" "1"
state wlorch "$rot_idle"
state wlwork '{"above":["⏺ Done. done 11:50 AM"]}'
until_in "$work/wlorch.log" "SUBMIT fleet-watch: IDLE $wl_w (kv-larger) done 11:50 AM" 40
state wlorch "$rot_idle"; sleep 5
check "#558: a finished agent wakes him once, named, never again for the same finish" \
  "$(grep -c "^SUBMIT fleet-watch: IDLE $wl_w (kv-larger) done 11:50 AM" "$work/wlorch.log")" "1"
wl_o2=$(pane wlorch2 "$rot_idle"); settle
printf '%s\n' "$wl_o2" >"$FLEET_STATE/orchestrator.pane"
state wlwork '{"above":["⏺ Done. done 11:58 AM"]}'
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_w (kv-larger) done 11:58 AM" 40
check "#558: after a handover the next finish wakes the new orchestrator, nothing re-armed" \
  "$(grep -c "^SUBMIT fleet-watch: IDLE $wl_w (kv-larger) done 11:58 AM" "$work/wlorch2.log") $(grep -c '11:58' "$work/wlorch.log")" "1 0"
state wlorch2 "$rot_idle"
state wlwork '{"above":["⏺ Done. done 11:58 AM","⏺ working again"],"busy":true}'
sleep 4
state wlwork '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: LIMIT $wl_w (kv-larger)" 40
check "#558 (review 1): a reported agent that works again is watched again: a limit in its next turn wakes him" \
  "$(grep -c "^SUBMIT fleet-watch: LIMIT $wl_w (kv-larger)" "$work/wlorch2.log")" "1"
state wlorch2 "$rot_idle"
# Asked for twice: what the watcher made of the first refusal is done.
wl_held() {
  rm -f -- "$work/asked"
  printf '%s\n' '{"wake": true, "kind": "red", "repo": "ariadne", "branch": "main", "text": "moving red", "run_id": 3}' >>"$FLEET_STATE/ci/alerts.jsonl"
  asked 2 || echo "never asked twice"
  grep -c 'SUBMIT fleet-watch: CI RED ariadne main' "$work/wlorch2.log"
}
held_n=$(while_held "$FLEET_STATE/.schedule-tick.lock" wl_held)
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: CI RED ariadne main" 30
check "#558 (review 1): a wake waits while a move holds the tick lock, then goes" \
  "$held_n $(grep -c 'SUBMIT fleet-watch: CI RED ariadne main' "$work/wlorch2.log") $(jq -c 'select(.event == "fleet.watch.held")' "$FLEET_LOG" | grep -c .)" "0 1 1"
state wlorch2 "$rot_idle"
WC1=44444444-2222-4333-8444-000000000001 WC2=44444444-2222-4333-8444-000000000002
wl_c=$(pane wlcrash '{"above":["⏺ working"],"busy":true}'); wl_e=$(pane wlended '{"above":["⏺ working"],"busy":true}'); settle
jq -cn --arg p "$wl_c" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC1.json"
jq -cn --arg p "$wl_e" '{v: 1, ended: "2026-12-05T08:00:00Z", tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC2.json"
printf '%s\tcrash-one\t/c.src\t%s\n%s\tended-one\t/e.src\t%s\n' "$wl_c" "$WC1" "$wl_e" "$WC2" >>"$REGISTRY"
sleep 4
t kill-window -t "$wl_c"; t kill-window -t "$wl_e"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_c (crash-one)" 30; sleep 3
check "#558 (review 1): an agent whose pane goes with its session still open wakes him GONE; one that ended does not" \
  "$(grep -c "^SUBMIT fleet-watch: GONE $wl_c (crash-one)" "$work/wlorch2.log") $(grep -c "GONE $wl_e" "$work/wlorch2.log")" "1 0"
WC3=44444444-2222-4333-8444-000000000003
wl_i=$(pane wlidle '{"above":["⏺ Done. done 11:40 AM"]}'); settle
jq -cn --arg p "$wl_i" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC3.json"
printf '%s\tidle-one\t/i.src\t%s\n' "$wl_i" "$WC3" >>"$REGISTRY"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_i (idle-one)" 40
state wlorch2 "$rot_idle"
t kill-window -t "$wl_i"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_i (idle-one)" 30
check "#558 (review 2): an agent reported idle that then crashes still wakes him GONE" \
  "$(grep -c "^SUBMIT fleet-watch: GONE $wl_i (idle-one)" "$work/wlorch2.log")" "1"
wl_idle() { # NAME DIGIT [FILE]: a registered agent he was told is idle, in wl_i, its card in WC4; its pane in FILE first
  state wlorch2 "$rot_idle"
  wl_i=$(pane "wl$1" '{"above":["⏺ Done. done 11:41 AM"]}'); settle
  WC4=44444444-2222-4333-8444-00000000001$2
  jq -cn --arg p "$wl_i" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC4.json"
  [[ -z ${3:-} ]] || printf '%s\n' "$wl_i" >"$work/$3"
  printf '%s\t%s-one\t/i.src\t%s\n' "$wl_i" "$1" "$WC4" >>"$REGISTRY"
  until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_i ($1-one)" 40
  state wlorch2 "$rot_idle"
}
: >"$work/wl-met"
wl_met() { # WORD TIMES: waits for that many looks; else a failed check, since what follows shows nothing
  local i
  for i in $(seq 300); do (( $(grep -cx -- "$1" "$work/wl-met") >= $2 )) && return 0; sleep 0.1; done
  check "#1059: the stand-in tmux met $1" "not $2 times in 30 s" yes
}
# Ten of the loop's own lists are more than two of its looks.
wl_looks() { local n; n=$(grep -cx look "$work/wl-met"); wl_met look "$((n + 10))"; }
wl_said() { grep -c "^SUBMIT fleet-watch: $1 $2 " "$work/wlorch2.log"; } # KIND PANE: how often he was told
for wl_when in before after; do
  wl_idle "$wl_when" "${#wl_when}"
  printf '%s\n' "$wl_i" >"$work/wl-dies.new"; mv -f -- "$work/wl-dies.new" "$work/wl-dies-$wl_when"
  # Only a screen at work again drops a pane from the reported list while it still lives.
  [[ $wl_when == before ]] || state wlafter '{"above":["⏺ working again"],"busy":true}'
  until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_i ($wl_when-one)" 30; sleep 2
  check "#1059: a reported agent that crashes $wl_when the watcher reads its screen wakes him GONE, once" \
    "$(wl_said GONE "$wl_i")" "1"
  rm -f -- "$work/wl-dies-$wl_when" "$KLEPSYDRA_DIR/fleet/$WC4.json"
done
wl_idle blank 1
printf '%s\n' "$wl_i" >"$work/wl-blank"; wl_met blank 2; rm -f -- "$work/wl-blank"; sleep 3
check "#1059: a reported agent whose screen reads empty for a moment is not told twice" \
  "$(wl_said IDLE "$wl_i") $(wl_said GONE "$wl_i")" "1 0"
# Twenty of the loop's own asks are more than two of its looks.
: >"$work/wl-nolist"; wl_met nolist 20; rm -f -- "$work/wl-nolist"; sleep 3
check "#1059: nor is one while tmux lists no panes, and no one is called GONE" \
  "$(wl_said IDLE "$wl_i") $(grep -c '^SUBMIT fleet-watch: GONE' "$work/wlorch2.log")" "1 4"
state wlorch2 "$rot_idle"
t kill-window -t "$wl_i"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_i (blank-one)" 30
check "#1059: and its crash after both still wakes him" "$(wl_said GONE "$wl_i")" "1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"
state wlorch2 "$rot_idle"
wl_c=$(pane wltwo1 '{"above":["⏺ working"],"busy":true}'); wl_e=$(pane wltwo2 '{"above":["⏺ working"],"busy":true}'); settle
jq -cn --arg p "$wl_c" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC1.json"
jq -cn --arg p "$wl_e" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC2.json"
sed -i '/crash-one\|ended-one/d' "$REGISTRY"
printf '%s\ttwo-a\t/c.src\t%s\n%s\ttwo-b\t/e.src\t%s\n' "$wl_c" "$WC1" "$wl_e" "$WC2" >>"$REGISTRY"
until_in "$FLEET_LOG" "watching.*$wl_c $wl_e" 30
printf '%s %s\n' "$wl_c" "$wl_e" >"$work/wl-dies.new"; mv -f -- "$work/wl-dies.new" "$work/wl-dies-two"; wl_met two 1
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_c (two-a)" 30; state wlorch2 "$rot_idle"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_e (two-b)" 30; sleep 2
check "#1059: two agents that crash at once each wake him GONE, once" "$(wl_said GONE "$wl_c") $(wl_said GONE "$wl_e")" "1 1"
wl_idle told 2 wl-dies-told; wl_met dies-told 1
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_i (told-one)" 30; state wlorch2 "$rot_idle"; sleep 3
check "#1059: an agent that crashes as it is reported idle wakes him GONE, once" \
  "$(wl_said IDLE "$wl_i") $(wl_said GONE "$wl_i")" "1 1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"
wl_idle unread 3 wl-blank-told; wl_met blank-told 1; sleep 3
check "#1059: one whose screen reads empty as it is reported is not told twice" \
  "$(wl_said IDLE "$wl_i") $(wl_said GONE "$wl_i")" "1 0"
state wlunread '{"above":["⏺ Done. done 11:52 AM"]}'
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_i (unread-one) done 11:52 AM" 30
check "#1059: and its next finish still wakes him" "$(wl_said IDLE "$wl_i")" "2"
state wlorch2 "$rot_idle"
state wlunread '{"above":["⏺ Done. done 11:52 AM","  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: LIMIT $wl_i (unread-one) resets 1:10pm" 30; state wlorch2 "$rot_idle"; sleep 3
check "#1059: an idle agent whose next turn stops at a limit between two looks wakes him LIMIT, once" "$(wl_said LIMIT "$wl_i")" "1"
state wlunread '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'; wl_looks
check "#1059: and stays reported while the limit lasts, its done line scrolled away" \
  "$(wl_said LIMIT "$wl_i") $(grep -c "^$wl_i"$'\t.*\tLIMIT$' "$FLEET_STATE/watch-reported")" "1 1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"
printf '%s' '{"mark":"next","above":["⏺ Done. done 11:47 AM"]}' >"$work/wl-next"
wl_idle next 4 wl-works-told; wl_met works-told 1
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_i (next-one) done 11:47 AM" 30
check "#1059: a finish between the look that found it idle and the wake is told too" \
  "$(grep -c "^SUBMIT fleet-watch: IDLE $wl_i (next-one) done 11:4[17] AM" "$work/wlorch2.log")" "2"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"
state wlorch2 "$rot_idle"; sleep 3 # the set is at rest, so the next change of it is the new agent
wl_i=$(pane wlseen '{"above":["⏺ working"],"busy":true}'); settle
jq -cn --arg p "$wl_i" '{v: 1, ended: null, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$WC4.json"
printf '%s %s\n' "$wl_i" "$(( $(wc -l <"$FLEET_LOG") + 1 ))" >"$work/wl-dies.new"; mv -f -- "$work/wl-dies.new" "$work/wl-dies-seen"
printf '%s\tseen-one\t/i.src\t%s\n' "$wl_i" "$WC4" >>"$REGISTRY"
wl_met seen 1; until_in "$work/wlorch2.log" "SUBMIT fleet-watch: GONE $wl_i (seen-one)" 30; state wlorch2 "$rot_idle"; sleep 3
check "#1059: a new agent that goes before its first watch starts wakes him GONE, once" "$(wl_said GONE "$wl_i")" "1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"
wl_idle dead 5
printf '%s\n' "$wl_i" >"$FLEET_STATE/orchestrator.pane"; wl_looks; printf '%s\n' "$wl_o2" >"$FLEET_STATE/orchestrator.pane"; wl_looks; sleep 2
check "#1059: a reported agent that was the orchestrator for a while is not told twice" "$(wl_said IDLE "$wl_i")" "1"
t set -p -t "$wl_i" remain-on-exit failed
kill -9 "$(t display-message -p -t "$wl_i" '#{pane_pid}')"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: DEAD $wl_i (dead-one)" 30; state wlorch2 "$rot_idle"; sleep 3
check "#1059: a reported agent that dies in its open pane wakes him DEAD, once" "$(wl_said DEAD "$wl_i")" "1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC4.json"; t kill-window -t "$wl_i"
wl_i=$(pane wlmid '{"above":["⏺ working"],"busy":true}'); settle
t set -p -t "$wl_i" remain-on-exit failed
printf '%s\tmid-one\t/i.src\t%s\n' "$wl_i" "$WC4" >>"$REGISTRY"; until_in "$FLEET_LOG" "watching.*$wl_i" 30
kill -9 "$(t display-message -p -t "$wl_i" '#{pane_pid}')"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: DEAD $wl_i (mid-one)" 30; state wlorch2 "$rot_idle"; sleep 5
check "#1059: one that dies in its turn, its screen still at work, wakes him DEAD, once" "$(wl_said DEAD "$wl_i")" "1"
printf '%s' '{"above":["⏺ Done. done 11:55 AM"]}' >"$work/wlmid.json"
t respawn-pane -t "$wl_i" "python3 -I $fake $work/wlmid.json $work/wlmid.log"
until_in "$work/wlorch2.log" "SUBMIT fleet-watch: IDLE $wl_i (mid-one) done 11:55 AM" 30; state wlorch2 "$rot_idle"
check "#1059: started again in that pane, its next finish wakes him" "$(wl_said IDLE "$wl_i")" "1"
kill -9 "$(t display-message -p -t "$wl_i" '#{pane_pid}')"
for _ in $(seq 300); do (( $(wl_said DEAD "$wl_i") >= 2 )) && break; sleep 0.1; done; state wlorch2 "$rot_idle"; sleep 3
check "#1059: and its next death, once" "$(wl_said DEAD "$wl_i")" "2"
t respawn-pane -t "$wl_i" "bash --norc -i"; t send-keys -t "$wl_i" "sleep 3; clear; sleep 3" Enter; wl_looks; sleep 8; state wlorch2 "$rot_idle"; sleep 2
check "#1059: commands in a shell opened there are not its return" "$(wl_said DEAD "$wl_i")" "2"
t kill-window -t "$wl_i"
(( fail > wl_fails )) && { echo "  the watcher's own log, for the failures above:"; tail -n 60 -- "$FLEET_LOG" "$work/wl.err" | cut -c1-300; }
rm -f -- "$KLEPSYDRA_DIR/fleet/$WC1.json" "$KLEPSYDRA_DIR/fleet/$WC2.json" "$KLEPSYDRA_DIR/fleet/$WC3.json"
# This suite's own: a live fleet's watch-panes.sh %57 matches %5 too (#937).
wl_watchers() { for p in $(pgrep -f "watch-panes.sh .*$wl_w"); do grep -qzx "FLEET_STATE=$FLEET_STATE" "/proc/$p/environ" 2>/dev/null && echo "$p"; done | grep -c .; }
state wlwork '{"above":["⏺ working"],"busy":true}' # watched again, so there is one to leave behind
for _ in $(seq 300); do [[ $(wl_watchers) == 0 ]] || break; sleep 0.1; done
wl_before=$(wl_watchers)
kill "$wl" 2>/dev/null; wait "$wl" 2>/dev/null
check "#558: a TERM (systemd's stop) leaves no watch-panes behind" "$((wl_before > 0)) $(for _ in $(seq 100); do [[ $(wl_watchers) == 0 ]] && break; sleep 0.1; done; wl_watchers)" "1 0"
wl_s=$(pane wlsince '{"above":["⏺ Done. done 11:50 AM"]}'); settle
printf '%s %s\n' "$wl_s" "$(( $(date +%s) - 100 ))" >"$work/wsince"
check "#558: the idle time carried over a restart of the watch counts (no fresh 30 min wait)" \
  "$(IDLE_S=50 WATCH_TICK=0.1 WATCH_SINCE_FILE=$work/wsince timeout 5 bash "$here/watch-panes.sh" "$wl_s" 2>/dev/null | cut -d' ' -f1)" "IDLE"
check "#558: and without it the same pane waits its full idle time" \
  "$(IDLE_S=50 WATCH_TICK=0.1 timeout 3 bash "$here/watch-panes.sh" "$wl_s" 2>/dev/null | cut -d' ' -f1)" ""
# tmux 3.4 misses an exit only now and then, so a stand-in server misses two for
# certain, as tmux does: its child ends while SIGCHLD is discarded.
cat >"$work/server867.py" <<'EOF'
import os, signal, time
def collect(*_):
    global left
    try:
        if os.waitpid(-1, os.WNOHANG)[0]:
            left = False
    except ChildProcessError:
        pass
for n in (1, 2):
    left = True
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    if (pid := os.fork()) == 0:
        os._exit(3)
    os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
    signal.signal(signal.SIGCHLD, collect)
    print("missed", n, flush=True)
    while left:
        time.sleep(0.05)
    print("collected", n, flush=True)
EOF
mkdir -p "$work/bin867"
cat >"$work/bin867/tmux" <<EOF
#!/usr/bin/env bash
[[ \${!#} == '#{pid}' ]] && exec cat "$work/server867.pid"
exec "$(command -v tmux)" "\$@"
EOF
chmod +x "$work/bin867/tmux"
timeout 60 python3 -I "$work/server867.py" >"$work/server867.out" & sv867=$!
until_in "$work/server867.out" "missed 1" 20
pgrep -P "$sv867" >"$work/server867.pid"
sleep 1
left867=$(grep -c collected "$work/server867.out")
PATH="$work/bin867:$PATH" IDLE_S=600 WATCH_TICK=0.2 timeout 30 bash "$here/watch-panes.sh" "$wl_s" >/dev/null 2>&1 & wj867=$!
until_in "$work/server867.out" "collected 2" 20
check "#867: each pass has the tmux server collect an exit it missed" \
  "$left867 $(paste -sd ' ' "$work/server867.out")" "0 missed 1 collected 1 missed 2 collected 2"
kill "$wj867" "$sv867" 2>/dev/null; wait "$wj867" "$sv867" 2>/dev/null
t kill-window -t "$wl_s"
t kill-window -t "$wl_o"; t kill-window -t "$wl_o2"; t kill-window -t "$wl_w"
rm -f -- "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/watch-reported" "$FLEET_STATE/watch-pending" "$FLEET_STATE/ci/alerts.jsonl" "$FLEET_STATE/ci/alerts.seen"; : >"$REGISTRY"

echo "the watcher holds panes limited when it starts (#246)"
: >"$FLEET_LOG"
lp=$(pane wlim '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'); settle
IDLE_S=0 WATCH_TICK=0.1 timeout 60 bash "$here/watch-panes.sh" "$lp" >"$work/wlim.out" 2>/dev/null &
wjob=$!
sleep 1.5
check "#246: a pane limited at start wakes nobody" "$(kill -0 "$wjob" 2>/dev/null && echo watching || echo "woke: $(cat "$work/wlim.out")")" "watching"
check "#246: logged as limited at start, with the reset" \
  "$(jq -r 'select(.message == "watching") | [.limited_at_start, .resets] | join(" | ")' "$FLEET_LOG")" "$lp | 1:10pm"
state wlim '{"above":["⏺ Done. done 11:50 AM"]}'
wait "$wjob"
check "#246: once its limit clears it is watched again, and wakes on its finish" "$(cut -d' ' -f1,2 "$work/wlim.out")" "IDLE $lp"
state wlim '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","",""]}'
IDLE_S=0 WATCH_TICK=0.1 timeout 60 bash "$here/watch-panes.sh" "$lp" >"$work/wlim.out" 2>/dev/null &
wjob=$!; sleep 1; state wlim '{"above":["⏺ working"],"busy":true}'; sleep 1
state wlim '{"above":["  ⎿  You'"'"'ve hit your session limit · resets 6:10pm (America/New_York)","",""]}'
wait "$wjob"
check "#246: a limit hit after it cleared still wakes" "$(cut -d' ' -f1,2 "$work/wlim.out")" "LIMIT $lp"
t kill-window -t "$lp"

echo "fleet pause and unpause (#246)"
: >"$FLEET_LOG"; rm -f "$FLEET_STATE/paused.tsv"
SG=33333333-2222-4333-8444-555555555555
printf '%%41\tgone1\t%s\t%s\t/w\t%s\n%%42\tother\t/b.src\n' "$work/brief.src" "$SG" "$work/cfg-a" >"$REGISTRY"
row1=$(head -1 "$REGISTRY")
fp() { # what fleet pause says: its result, then any error line (not its log lines)
  local rc
  bash "$here/pause.sh" "$@" 2>"$work/fp.err"; rc=$?
  grep '^error:' "$work/fp.err"
  return "$rc"
}
check "#246: pause sets a gone agent aside, keeping its row" \
  "$(fp pause gone1 no room yet) | $(cut -f2- "$REGISTRY") | $(cut -f1 "$FLEET_STATE/paused.tsv") $(cut -f3- "$FLEET_STATE/paused.tsv")" \
  "paused: gone1 (%41): fleet unpause gone1 brings it back | other	/b.src | gone1 $row1"
check "#246: and the note says why" "$(cut -f2 "$FLEET_STATE/paused.tsv" | grep -c 'PAUSED .*: no room yet$')" "1"
check "#246: pausing it twice is refused" "$(fp pause gone1 again; echo "rc=$?")" $'error: fleet pause: no agent named gone1 in panes.tsv\nrc=1'
check "#246: a pause needs a reason" "$(fp pause other; echo "rc=$?")" $'error: usage: fleet pause NAME WHY...\nrc=2'
check "#246: unpause puts the row back, its past pane id parked, and records the unpause (#261 review 10)" \
  "$(fp unpause gone1) | $(grep -c . "$FLEET_STATE/paused.tsv") | $(grep -c -xF -- "-${row1#%41}" "$REGISTRY") $(grep -c '^%41' "$REGISTRY") | $(cut -f1,2 "$FLEET_STATE/unpaused.tsv")" \
  "unpaused: gone1: fleet recover launches it fresh from its brief once its account has a slot under the worker cap | 0 | 1 0 | gone1	$SG"
rm -f -- "$FLEET_STATE/unpaused.tsv"
printf '%%43\t01\t/b.src\t%s\n%%44\t1\t/c.src\t%s\n' 33333333-2222-4333-8444-000000000043 33333333-2222-4333-8444-000000000044 >>"$REGISTRY"
check "#261 review: a name is matched as text, so 1 is not 01" \
  "$(fp pause 1 numbers; cut -f2 "$REGISTRY" | grep -cx 01; cut -f1 "$FLEET_STATE/paused.tsv")" $'paused: 1 (%44): fleet unpause 1 brings it back\n1\n1'
fp unpause 1 >/dev/null; awk -F'\t' '$2 "" != "01" && $2 "" != "1"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
rm -f -- "$FLEET_STATE/unpaused.tsv"
printf 'byhand\tPAUSED 10-28 by Heph\n' >"$FLEET_STATE/paused.tsv"
check "#246: a row paused by hand, with nothing saved, is refused, not invented" \
  "$(fp unpause byhand | grep -c 'paused by hand, with no saved row'; grep -c . "$FLEET_STATE/paused.tsv")" $'1\n1'
lv=$(pane plive '{"above":["idle"]}'); settle
printf '%s\tlive1\t%s\t%s\t/w\n' "$lv" "$work/brief.src" "$SID" >"$REGISTRY"
# A session alive by the same test as recover's: this boot, the same process.
mkdir -p "$work/pproc/4242"; printf '4242 (claude) S %s 777 1 2 3\n' "$(seq -s ' ' 1 18)" >"$work/pproc/4242/stat"
echo 33333333-3333-4333-8333-333333333333 >"$work/pboot"
jq -c -n --arg p "$lv" '{v: 1, session_id: "x", ended: null, claude: {pid: 4242, start: 777}, host: {boot: "33333333-3333-4333-8333-333333333333"}, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#246: an agent whose session still runs is never paused" \
  "$(FLEET_PROC=$work/pproc FLEET_BOOT_ID=$work/pboot fp pause live1 because | grep -c "live1 still runs in $lv"; grep -c . "$REGISTRY")" $'1\n1'
rm -f -- "$KLEPSYDRA_DIR/fleet/$SID.json"
check "#246: each refusal is logged with its reason" "$(jq -r 'select(.message | startswith("fleet pause refused")) | .reason' "$FLEET_LOG" | grep -c .)" "2"
t kill-window -t "$lv"; rm -f -- "${KLEPSYDRA_DIR:?}/fleet/$SID.json" "$FLEET_STATE/paused.tsv"; : >"$REGISTRY"
check "review 1: the pane watcher is quiet while no alert has ever been written" \
  "$(FLEET_STATE="$work/noalerts" IDLE_S=1 timeout 2 bash "$here/watch-panes.sh" %999 2>&1 | grep -c 'No such file')" "0"

echo "background stale and ahead constants match view.rs (#453)"
rust_view="$here/../src-tauri/fleet/src/view.rs"
rust_stale=$(sed -n 's/.*BACKGROUND_STALE_AFTER.*=[[:space:]]*\([0-9]*\);.*/\1/p' "$rust_view")
rust_ahead=$(sed -n 's/.*BACKGROUND_AHEAD.*=[[:space:]]*\([0-9]*\);.*/\1/p' "$rust_view")
sh_stale=$(sed -n 's/^BACKGROUND_STALE_AFTER=\([0-9]*\).*/\1/p' "$here/lib.sh")
sh_ahead=$(sed -n 's/^BACKGROUND_AHEAD=\([0-9]*\).*/\1/p' "$here/lib.sh")
check "#453: background stale constant matches view.rs" "$sh_stale" "$rust_stale"
check "#453: background ahead constant matches view.rs" "$sh_ahead" "$rust_ahead"

kill_watch() { # JOB [TIMEOUT_S]
  local job=$1 max_s=${2:-2} i=0
  kill "$job" 2>/dev/null || return 0
  while kill -0 "$job" 2>/dev/null && (( i < max_s * 10 )); do
    sleep 0.1
    i=$((i + 1))
  done
  if kill -0 "$job" 2>/dev/null; then
    kill -KILL "$job" 2>/dev/null || true
  fi
  wait "$job" 2>/dev/null || true
}

echo "the watcher does not wake a pane whose background shell still runs (#453)"
: >"$FLEET_LOG"
wp=$(pane w453 '{"above":["⏺ Done. done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wp" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p},
  state: "working", reason: "background",
  background: [{id: "s1", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
IDLE_S=0 WATCH_TICK=0.1 timeout 60 bash "$here/watch-panes.sh" "$wp" >"$work/w453.out" 2>/dev/null &
w453job=$!
sleep 1.5
check "#453: a pane idle at done with a background shell does not wake" \
  "$(kill -0 "$w453job" 2>/dev/null && echo watching || echo "woke: $(cat "$work/w453.out")")" "watching"
# Remove the background shell: now it should wake.
jq -c -n --arg p "$wp" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p},
  state: "done", reason: null, background: []}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
local_i=0
while kill -0 "$w453job" 2>/dev/null && (( local_i < 50 )); do
  sleep 0.1
  local_i=$((local_i + 1))
done
kill_watch "$w453job"
check "#453: once the shell ends it wakes after IDLE_S" "$(cut -d' ' -f1,2 "$work/w453.out")" "IDLE $wp"
check "#453: idle wake logged with reason, pane, and screen" \
  "$(jq -r 'select(.message == "watched pane idle") | [.reason, .pane, (.screen | contains("done 11:50 AM"))] | join(" ")' "$FLEET_LOG" | tail -1)" "idle $wp true"
check "#453: done file logs valid summary, not corrupt" \
  "$(jq -r 'select(.message == "watched pane idle") | .session' "$FLEET_LOG" | tail -1)" "state=done"
t kill-window -t "$wp"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

watch_held() { # PANE [WAIT_S]
  local p=$1 s=${2:-1.5} out=$work/held-$1.out job
  IDLE_S=0 WATCH_TICK=0.1 bash "$here/watch-panes.sh" "$p" >"$out" 2>/dev/null &
  job=$!
  sleep "$s"
  if kill -0 "$job" 2>/dev/null; then
    kill_watch "$job"
    echo "held"
  else
    cut -d' ' -f1 "$out"
  fi
}

watch_wake() { # PANE [WAIT_S]
  local p=$1 s=${2:-5} out=$work/wake-$1.out job
  IDLE_S=0 WATCH_TICK=0.1 bash "$here/watch-panes.sh" "$p" >"$out" 2>/dev/null &
  job=$!
  local i=0
  while kill -0 "$job" 2>/dev/null && (( i < s * 10 )); do
    sleep 0.1
    i=$((i + 1))
  done
  if kill -0 "$job" 2>/dev/null; then
    kill_watch "$job"
    echo "timeout"
  else
    wait "$job" 2>/dev/null || true
    cut -d' ' -f1 "$out"
  fi
}

echo "cell A1: fresh shell entry with shells_live 0, screen says done with no shell"
wa1=$(pane cA1 '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on"]}'); settle
jq -c -n --arg p "$wa1" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "shell", at: $at}], shells_live: 0}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell A1: fresh entry with shells_live 0 wakes" "$(watch_wake "$wa1")" "IDLE"
check "#453: working file logs valid summary, not corrupt" \
  "$(jq -r 'select(.message == "watched pane idle") | .session' "$FLEET_LOG" | tail -1)" "state=working:crew=0:bg=1:live=0"
t kill-window -t "$wa1"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell A2: stale entry (3602s old), screen says done with no shell"
wa2=$(pane cA2 '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on"]}'); settle
jq -c -n --arg p "$wa2" --argjson at "$(( $(date +%s) - 3602 ))" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell A2: stale 3602s entry wakes" "$(watch_wake "$wa2")" "IDLE"
t kill-window -t "$wa2"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell B: two live files name the pane (reused id), screen says shell still running"
wb=$(pane cB '{"above":["✻ Baked for 2s · done 11:50 AM · 1 shell still running"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
for s in $SID 22222222-2222-4333-8444-555555555555; do jq -c -n --arg p "$wb" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$s.json"; done
check "#453 cell B: two live files falls back to the grep" "$(watch_held "$wb")" "held"
t kill-window -t "$wb"; rm -f "$KLEPSYDRA_DIR"/fleet/*.json

echo "cell C: no session JSON, screen says shell still running"
wc_=$(pane cC '{"above":["✻ Baked for 2s · done 11:50 AM · 1 shell still running"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
check "#453 cell C: no file falls back to the grep" "$(watch_held "$wc_")" "held"
t kill-window -t "$wc_"

echo "cell D: JSON with no background key, screen says shell still running"
wd=$(pane cD '{"above":["✻ Baked for 2s · done 11:50 AM · 1 shell still running"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wd" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "done", reason: null}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell D: no .background falls back to the grep" "$(watch_held "$wd")" "held"
t kill-window -t "$wd"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell G: entry without at, screen says done with no shell (view.rs drops it)"
wg=$(pane cG '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wg" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "shell"}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell G: no-at entry wakes" "$(watch_wake "$wg")" "IDLE"
t kill-window -t "$wg"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell X: state error with fresh entry, screen says done with no shell (view.rs counts no crew)"
wx=$(pane cX '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wx" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "error", reason: null, background: [{id: "s1", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell X: state error wakes" "$(watch_wake "$wx")" "IDLE"
t kill-window -t "$wx"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell M: one malformed entry beside a good one"
wm=$(pane cM '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wm" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "bad", kind: "shell", at: "x"}, {id: "a1", kind: "agent", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell M: good entry still holds" "$(watch_held "$wm")" "held"
t kill-window -t "$wm"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell F61: at 61s in future (view.rs drops future beyond ahead)"
wf=$(pane cF '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
now=1000000000
jq -c -n --arg p "$wf" --argjson at "$(( now + 61 ))" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
f61_passes=0
for _ in $(seq 1 25); do
  if ! pane_background "$wf" "$now"; then
    f61_passes=$((f61_passes + 1))
  fi
done
check "#453 cell F61: future entry beyond ahead does not count (25 passes)" "$f61_passes" "25"
t kill-window -t "$wf"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell K_unk: unknown background kind, screen says done with no shell (view.rs counts only agent/shell/task)"
wk=$(pane cK '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wk" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "s1", kind: "alien", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell K_unk: unknown background kind wakes" "$(watch_wake "$wk")" "IDLE"
t kill-window -t "$wk"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "cell ID_empty: empty id, screen says done with no shell (view.rs requires non-empty string id)"
wi=$(pane cI '{"above":["✻ Baked for 2s · done 11:50 AM"],"below":["  ⏵⏵ bypass permissions on · 1 shell"]}'); settle
jq -c -n --arg p "$wi" --argjson at "$(date +%s)" '{v: 1, session_id: "x", ended: null, tmux: {pane: $p}, state: "working", reason: "background", background: [{id: "", kind: "shell", at: $at}]}' >"$KLEPSYDRA_DIR/fleet/$SID.json"
check "#453 cell ID_empty: empty id wakes" "$(watch_wake "$wi")" "IDLE"
t kill-window -t "$wi"; rm -f "$KLEPSYDRA_DIR/fleet/$SID.json"

echo "hostile screen text in wake log"
: >"$FLEET_LOG"
# shellcheck disable=SC2016 # literal $(...) and `id` in screen text
wq=$(pane cQ '{"above":["⏺ say \"hi\" \\ $(touch /tmp/PWNED_453) `id` %s done 11:50 AM","line2 = a=b","x"]}'); settle
check "#453: hostile screen text wakes" "$(watch_wake "$wq")" "IDLE"
# shellcheck disable=SC2016 # matching literal $(...) in log output
check "#453: wake log is valid JSON and screen verbatim" "$(jq -r 'select(.message == "watched pane idle") | .screen' "$FLEET_LOG" | grep -cF '$(touch /tmp/PWNED_453)')" "1"
check "#453: no command ran from hostile screen text" "$([[ -e /tmp/PWNED_453 ]] && echo ran || echo no)" "no"
t kill-window -t "$wq"

echo "two accounts: the second folder follows the first"
src=$work/sync-src dst=$work/sync-dst
mkdir -p "$src/plugins/data" "$src/skills/one" "$src/skills/synced" "$src/projects/p" "$src/agents" "$dst"
printf '{"statusLine":{"command":"x"}}\n' >"$src/settings.json"
printf '{"plugins":{}}\n' >"$src/plugins/installed_plugins.json"
printf '{}\n' >"$src/plugins/known_marketplaces.json"
printf 'rules\n' >"$src/CLAUDE.md"
jq -n '{mcpServers: {m: {command: "x"}}, projects: {"/w": {hasTrustDialogAccepted: true}}, hasCompletedOnboarding: true,
  oauthAccount: {accountUuid: "a", emailAddress: "first@example.com"}, userID: "first"}' >"$src/.claude.json-default"
jq -n '{oauthAccount: {accountUuid: "b"}, userID: "second", numStartups: 3}' >"$dst/.claude.json"
printf 'secret' >"$dst/.credentials.json"; cp "$dst/.credentials.json" "$work/creds-before"
mkdir -p "$dst/agents"; printf 'its own\n' >"$dst/agents/x.md"
acsync() { FLEET_DEFAULT_CONFIG="$src" FLEET_DEFAULT_JSON="$src/.claude.json-default" bash "$here/accounts-sync.sh" "$@" 2>/dev/null; }
check "--check before the first sync finds differences" "$(acsync --check "$dst" >/dev/null; echo $?)" "1"
acsync "$dst" >/dev/null
check "settings.json is a copy, not a link" "$(find "$dst/settings.json" -type l | wc -l) $(jq -c . "$dst/settings.json")" '0 {"statusLine":{"command":"x"}}'
jq '.model = "opus[1m]"' "$dst/settings.json" >"$work/j" && mv "$work/j" "$dst/settings.json"
jq '.model = "opus"' "$src/settings.json" >"$work/j" && mv "$work/j" "$src/settings.json"
check "10-29: the second folder keeps the model Claude Code wrote for its account; no drift" "$(acsync --check "$dst"; echo $?) $(acsync "$dst" >/dev/null; jq -r .model "$dst/settings.json")" "0 opus[1m]"
jq 'del(.model)' "$src/settings.json" >"$work/j" && mv "$work/j" "$src/settings.json"
check "the plugin lists are copies and plugin data is shared" \
  "$(cmp -s "$src/plugins/installed_plugins.json" "$dst/plugins/installed_plugins.json" && echo same) $(readlink "$dst/plugins/data")" "same $src/plugins/data"
check "CLAUDE.md, projects and each skill are links; claude.ai's synced skills are not" \
  "$(readlink "$dst/CLAUDE.md") $(readlink "$dst/projects") $(readlink "$dst/skills/one") $( [[ -e $dst/skills/synced ]] && echo synced || echo none)" \
  "$src/CLAUDE.md $src/projects $src/skills/one none"
check "a folder in the way is moved aside, out of the folders Claude Code reads, never deleted" "$(cat "$dst"/.sync-bak/agents.*/x.md) $(find "$dst" -maxdepth 1 -name 'agents.bak*' | wc -l)" "its own 0"
check ".claude.json gets the shared keys and keeps its own account" \
  "$(jq -c '[.mcpServers.m.command, .projects["/w"].hasTrustDialogAccepted, .hasCompletedOnboarding, .oauthAccount.accountUuid, .userID, .numStartups]' "$dst/.claude.json")" \
  '["x",true,true,"b","second",3]'
check "and stays private" "$(stat -c %a "$dst/.claude.json")" "600"
check "the login is never touched" "$(cmp -s "$dst/.credentials.json" "$work/creds-before" && echo same)" "same"
check "--check after a sync is clean" "$(acsync --check "$dst"; echo $?)" "0"
new=$work/sync-new; mkdir -p "$new"
defcheck() { local out rc; out=$(FLEET_ACCOUNTS="$1" acsync --check); rc=$?; grep -q "differs: $new/" <<<"$out" && printf '%s:named' "$rc" || printf '%s:none' "$rc"; }
check "with no DIR, the targets are every listed folder but the source, listed first, last or with a slash" \
  "$(defcheck "$src $new") $(defcheck "$new $src") $(defcheck "$new/ $src/")" "1:named 1:named 1:named"
check "with only the source listed there is nothing to sync, and nothing is written" \
  "$(FLEET_ACCOUNTS="$src" acsync; echo "rc=$?")" "nothing to sync: FLEET_ACCOUNTS lists no folder but $src
rc=0"
check "another source never makes ~/.claude a default target" \
  "$(FLEET_CLAUDE_SRC="$new" FLEET_ACCOUNTS="$new $src" acsync; echo "rc=$?") $(find "$src/CLAUDE.md" -type f | wc -l)" "nothing to sync: FLEET_ACCOUNTS lists no folder but $new
rc=0 1"
ln -s "$src" "$work/sync-alias"
check "a link to the source in the list is refused, not taken for the source" \
  "$(FLEET_ACCOUNTS="$src $work/sync-alias" acsync >/dev/null; echo $?)" "2"
printf '{"statusLine":{"command":"y"}}\n' >"$src/settings.json"
check "a change to ~/.claude's settings is drift" "$(acsync --check "$dst" | grep -c 'settings.json'; echo "rc=${PIPESTATUS[0]}")" $'1\nrc=1'
check "the first folder is never its own second" "$(acsync "$src" >/dev/null; echo $?)" "2"
jq '.projects["/w"].lastCost = 9 | .projects["/w"].lastSessionId = "s9"' "$src/.claude.json-default" >"$work/j" && mv "$work/j" "$src/.claude.json-default"
printf '{"statusLine":{"command":"x"}}\n' >"$src/settings.json"; acsync "$dst" >/dev/null
jq '.projects["/rit-only"] = {hasTrustDialogAccepted: true}' "$dst/.claude.json" >"$work/j" && mv "$work/j" "$dst/.claude.json"
jq '.projects["/w"].lastCost = 1' "$src/.claude.json-default" >"$work/j" && mv "$work/j" "$src/.claude.json-default"
check "review 7: a session's per-folder figures, and folders only the second trusts, are no drift" "$(acsync --check "$dst"; echo $?)" "0"
jq '.projects["/new"] = {hasTrustDialogAccepted: true}' "$src/.claude.json-default" >"$work/j" && mv "$work/j" "$src/.claude.json-default"
acsync "$dst" >/dev/null
check "review 7: a sync adds the first's trust and keeps the second's own" \
  "$(jq -c '[.projects["/new"].hasTrustDialogAccepted, .projects["/rit-only"].hasTrustDialogAccepted, .projects["/w"].lastCost]' "$dst/.claude.json")" "[true,true,null]"
jq '.remoteDialogSeen = true | .projects["/w"].hasClaudeMdExternalIncludesApproved = true' "$dst/.claude.json" >"$work/j" && mv "$work/j" "$dst/.claude.json"
touch -d '@1000' "$dst/.claude.json"
check "review 2A: keys only the second holds are no drift, and nothing is rewritten" "$(acsync --check "$dst"; echo $?) $(acsync "$dst" >/dev/null; stat -c %Y "$dst/.claude.json")" "0 1000"
check "review 2: a second folder that holds the first is refused" "$(acsync "$(dirname "$src")" >/dev/null; echo $?)" "2"
: >"$dst/.claude.json"
check "review 7: a second .claude.json that does not parse is left alone and the sync fails" "$(acsync "$dst" >/dev/null; echo $?) $(wc -c <"$dst/.claude.json")" "1 0"
jq -n '{oauthAccount: {accountUuid: "b"}}' >"$dst/.claude.json"
mkdir -p "$src/skills/two"; rm -rf -- "${dst:?}/skills"; ln -s "$src/skills" "$dst/skills"
check "review 1: a second folder whose skills link into the first is refused, and the first's skills are untouched" \
  "$(acsync "$dst" >/dev/null; echo $?) $(find "$src/skills" -mindepth 1 -maxdepth 1 | sort | sed "s|$src/skills/||" | tr '\n' ' ')" "1 one synced two "

echo "two accounts: the fleet guard where an organization's settings replace the managed entry (#988)"
gsrc=$work/guard-src gdst=$work/guard-dst glib=$work/guard-lib
mkdir -p "$gsrc" "$gdst" "$glib"; : >"$glib/fleet-guard.sh"
gsync() { FLEET_DEFAULT_CONFIG="$gsrc" FLEET_DEFAULT_JSON="$gsrc/none" FLEET_GUARD_LIB="${GLIB:-$glib}" bash "$here/accounts-sync.sh" "$@" 2>/dev/null; }
gentry=$(jq -c '.hooks.PreToolUse[0]' "$root/fleet/guard/50-fleet-guard.json")
# Each guard hook in the second folder's settings, by the script it runs, then whether the rest is the first's own.
ghooks() { jq -c '[.hooks.PreToolUse[]?.hooks[]? | (.args // [])[]? | select(endswith("fleet-guard.sh"))]' "$gdst/settings.json"; }
grest() { jq -ce --argjson e "$gentry" --slurpfile s "$gsrc/settings.json" '(if .hooks.PreToolUse then .hooks.PreToolUse -= [$e] else . end) == $s[0]' "$gdst/settings.json"; }
printf '%s\n' '{"model":"m","env":{"A":"1"},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"s"}]}],"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"mine"}]}]}}' >"$gsrc/settings.json"
gsync "$gdst" >/dev/null
check "#988: with no server settings the managed entry runs the guard, so the folder gets no second hook" "$(ghooks) $(grest)" "[] true"
for v in '{}' '{"channelsEnabled":null}' '{"managedSourcesBehavior":"first-wins","wslInheritsWindowsSettings":true}' '{"channelsEnabled":true,"managedSourcesBehavior":"merge"}'; do
  printf '%s\n' "$v" >"$gdst/remote-settings.json"; gsync "$gdst" >/dev/null
  check "#988: server settings that leave the managed entry in use add no hook: $v" "$(ghooks) $(grest)" "[] true"
done
for v in '{"channelsEnabled":true}' '{"channelsEnabled":false}' '{"channelsEnabled":true,"managedSourcesBehavior":"first-wins"}' '{"channels' ''; do
  rm -f -- "$gdst/remote-settings.json"; gsync "$gdst" >/dev/null
  printf '%s' "$v" >"$gdst/remote-settings.json"
  check "#988: --check names the missing hook: ${v:-an empty file}" "$(gsync --check "$gdst" | grep -c 'settings.json')" "1"
  gsync "$gdst" >/dev/null
  check "#988: a server policy key, or a file nothing can read, adds the root-owned guard's hook and changes nothing else: ${v:-an empty file}" \
    "$(ghooks) $(grest) $(jq -c --argjson e "$gentry" '.hooks.PreToolUse[-1] == $e' "$gdst/settings.json")" '["/usr/local/lib/fleet-guard/fleet-guard.sh"] true true'
done
printf '{"channelsEnabled":true}\n' >"$gdst/remote-settings.json"; gsync "$gdst" >/dev/null
touch -d '@1000' "$gdst/settings.json"; gsync "$gdst" >/dev/null
check "#988: a second sync adds no second hook and writes nothing" "$(ghooks) $(stat -c %Y "$gdst/settings.json") $(gsync --check "$gdst" >/dev/null; echo $?)" '["/usr/local/lib/fleet-guard/fleet-guard.sh"] 1000 0'
cp "$gsrc/settings.json" "$work/gsrc-before"
jq --argjson e "$gentry" '.hooks.PreToolUse += [$e]' "$work/gsrc-before" >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: a guard hook in the first folder's settings is not copied beside the added one" "$(ghooks)" '["/usr/local/lib/fleet-guard/fleet-guard.sh"]'
cp "$work/gsrc-before" "$gsrc/settings.json"
rm -f -- "$gdst/remote-settings.json"; jq --argjson e "$gentry" '.hooks.PreToolUse += [$e]' "$work/gsrc-before" >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: the guard's own entry in the source goes whole, with no empty group left" "$(jq -Sc .hooks.PreToolUse "$gdst/settings.json")" "$(jq -Sc .hooks.PreToolUse "$work/gsrc-before")"
printf '{"channelsEnabled":true}\n' >"$gdst/remote-settings.json"
jq --argjson e "$gentry" '.hooks.PreToolUse[0].hooks += $e.hooks' "$work/gsrc-before" >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: a hook that shares its group with the guard's is kept" "$(ghooks) $(jq -c '[.hooks.PreToolUse[].hooks[].command]' "$gdst/settings.json")" '["/usr/local/lib/fleet-guard/fleet-guard.sh"] ["mine","/usr/bin/env"]'
jq '.hooks.PreToolUse += [{matcher: "Bash", hooks: [{type: "command", command: "bash /usr/local/lib/fleet-guard/fleet-guard.sh"}]}]' "$work/gsrc-before" >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: a guard hook written as one command line is not run beside the added one" "$(ghooks) $(jq -c '[.hooks.PreToolUse[].hooks[].command]' "$gdst/settings.json")" '["/usr/local/lib/fleet-guard/fleet-guard.sh"] ["mine","/usr/bin/env"]'
jq '.hooks.PreToolUse += [{matcher: "Bash", hooks: [{type: "command", command: "test -f /usr/local/lib/fleet-guard/fleet-guard.sh || notify"}, {type: "command", command: "notify; bash /usr/local/lib/fleet-guard/fleet-guard.sh"}]}]' "$work/gsrc-before" >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: a hook that names the guard's script among other commands is kept" "$(jq -c '[.hooks.PreToolUse[].hooks[].command]' "$gdst/settings.json")" '["mine","test -f /usr/local/lib/fleet-guard/fleet-guard.sh || notify","notify; bash /usr/local/lib/fleet-guard/fleet-guard.sh","/usr/bin/env"]'
cp "$work/gsrc-before" "$gsrc/settings.json"; gsync "$gdst" >/dev/null; cp "$gdst/settings.json" "$work/gdst-before"
for v in '' '{"hooks":[]}' '{"hooks":"x"}' '{"hooks":{"PreToolUse":"x"}}' '{"hooks"'; do
  printf '%s\n' "$v" >"$gsrc/settings.json"
  check "#988: settings the hook cannot be added to leave the folder as it is, and the sync and --check fail: $v" \
    "$(gsync "$gdst" >/dev/null; echo $?) $(gsync --check "$gdst" >/dev/null; echo $?) $(cmp -s "$gdst/settings.json" "$work/gdst-before" && echo same) $(gsync --check "$gdst" | grep -c "^differs: $gdst/settings.json ")" "1 1 same 1"
done
cp "$work/gsrc-before" "$gsrc/settings.json"; gsync "$gdst" >/dev/null; printf '{"numStartups":1}' >"$gsrc/none"; printf '{"x' >"$gdst/.claude.json"
check "#988: --check lists a .claude.json that does not parse, and both leave it" \
  "$(gsync --check "$gdst" | grep '^differs' | sed "s|$gdst/||") $(gsync "$gdst" >/dev/null; echo $?) $(cat "$gdst/.claude.json")" 'differs: .claude.json does not parse 1 {"x'
rm -f -- "$gsrc/none" "$gdst/.claude.json"
printf '{"model":"m","hooks":{"PreToolUse":["x",{"hooks":null},{"hooks":[{"args":"y"},3]}]}}\n' >"$gsrc/settings.json"; rm -f -- "$gdst/remote-settings.json"; gsync "$gdst" >/dev/null
check "#988: odd entries that are not the guard's are copied as they stand" "$(grest)" "true"
printf '{"channelsEnabled":true}\n' >"$gdst/remote-settings.json"
cp "$work/gsrc-before" "$gsrc/settings.json"
printf '{"statusLine":{"command":"x"}}\n' >"$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: settings with no hooks of their own get the guard's" "$(jq -c '[(del(.model) | keys), (.hooks | keys)]' "$gdst/settings.json") $(ghooks)" '[["hooks","statusLine"],["PreToolUse"]] ["/usr/local/lib/fleet-guard/fleet-guard.sh"]'
cp "$work/gsrc-before" "$gsrc/settings.json"; gsync "$gdst" >/dev/null
check "#988: with the guard not installed no hook is added: it would refuse every call" "$(GLIB=$work/no-guard gsync "$gdst" >/dev/null; ghooks) $(grest)" "[] true"
gsync "$gdst" >/dev/null; printf '{}\n' >"$gdst/remote-settings.json"
check "#988: once the server's key is gone the added hook is drift" "$(gsync --check "$gdst" | grep -c 'settings.json') $(ghooks)" '1 ["/usr/local/lib/fleet-guard/fleet-guard.sh"]'
gsync "$gdst" >/dev/null
check "#988: and the next sync removes it" "$(ghooks) $(grest)" "[] true"
# How the guard reaches a folder's sessions, as doctor reports it: what the server sends, what the folder's own settings hold.
greach() { # REMOTE OWN
  rm -rf -- "${work:?}/gr"; mkdir -p "$work/gr"
  [[ $1 == - ]] || printf '%s' "$1" >"$work/gr/remote-settings.json"
  [[ $2 == - ]] || printf '%s\n' "$2" >"$work/gr/settings.json"
  bash -c '. "$1/lib.sh"; guard_reach "$2"' _ "$here" "$work/gr"
}
gown=$(jq -c '{hooks}' "$root/fleet/guard/50-fleet-guard.json") ge='{"channelsEnabled":true}'
check "#988: no server settings: the managed entry" "$(greach - '{}') $(greach '{}' -)" "managed managed"
check "#988: a server key and no hook of the folder's own" "$(greach "$ge" '{}') $(greach "$ge" -) $(greach "$ge" '{"hooks"') $(greach '{"x' '{}')" "none none none none"
check "#988: a server key and the folder's own hook" "$(greach "$ge" "$gown")" "own"
check "#988: the folder's hook running another script, or switched off, is none" \
  "$(greach "$ge" "${gown/usr\/local/tmp}") $(greach "$ge" "$(jq -c '.disableAllHooks = true' <<<"$gown")")" "none none"
for v in '{"allowManagedHooksOnly":true}' '{"allowManagedHooksOnly":"true"}' '{"disableAllHooks":true}' '{"strictPluginOnlyCustomization":true}' \
  '{"strictPluginOnlyCustomization":["skills","hooks"]}' '{"strictPluginOnlyCustomization":"x"}'; do
  check "#988: the organization stops the folder's own hooks: $v" "$(greach "$v" "$gown")" "stopped"
done
check "#988: the organization's stop is named with no hook of the folder's own too: a sync would not help" "$(greach '{"allowManagedHooksOnly":true}' '{}')" "stopped"
check "#988: merged settings that switch every hook off stop the managed entry too; ones that keep managed hooks do not" \
  "$(greach '{"managedSourcesBehavior":"merge","disableAllHooks":true}' "$gown") $(greach '{"managedSourcesBehavior":"merge","allowManagedHooksOnly":true}' '{}')" "stopped managed"
check "#988: an entry added by hand counts beside another hook, or for every tool; for fewer tools it does not" \
  "$(greach "$ge" "$(jq -c '.hooks.PreToolUse[0].hooks |= [{type: "command", command: "mine"}] + .' <<<"$gown")") $(greach "$ge" "$(jq -c '.hooks.PreToolUse[0].matcher = "*"' <<<"$gown")") $(greach "$ge" "$(jq -c 'del(.hooks.PreToolUse[0].matcher)' <<<"$gown")") $(greach "$ge" "$(jq -c '.hooks.PreToolUse[0].matcher = "Write"' <<<"$gown")")" "own own own none"
check "#988: keys that say they do not" "$(greach '{"allowManagedHooksOnly":false,"strictPluginOnlyCustomization":["skills"]}' "$gown")" "own"
check "#988: server settings nothing can read are not called ok" "$(greach '{"x' "$gown") $(greach '' "$gown") $(greach '[]' "$gown")" "unread unread unread"

echo "recover after a hard shutdown (#154)"
: >"$FLEET_LOG"; : >"$REGISTRY"
export FLEET_BOOT_ID="$work/boot_id" FLEET_PROC="$work/proc" FLEET_PROJECTS="$work/projects"
echo 11111111-1111-4111-8111-111111111111 >"$FLEET_BOOT_ID"
mkdir -p "$FLEET_PROC/4242"
printf '4242 (claude code) S %s 777 1 2 3\n' "$(seq -s ' ' 1 18)" >"$FLEET_PROC/4242/stat"
# The fleet tmux server started at tick 500: sessions at 777 started after it.
spid=$(t display -p '#{pid}')
mkdir -p "$FLEET_PROC/$spid"
printf '%s (tmux: server) S %s 500 1 2 3\n' "$spid" "$(seq -s ' ' 1 18)" >"$FLEET_PROC/$spid/stat"
sfile() { # SID PID START BOOT PANE [STARTED_AT]
  jq -c -n --argjson pid "$2" --argjson st "$3" --arg b "$4" --arg p "$5" --argjson at "${6:-1}" \
    '{v: 1, session_id: "x", started_at: $at, ended: null, claude: {pid: $pid, start: $st}, host: {boot: $b}, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$1.json"
}
NOWBOOT=11111111-1111-4111-8111-111111111111 OLDBOOT=22222222-2222-4222-8222-222222222222
SA=aaaaaaaa-0000-4000-8000-000000000001 SB=aaaaaaaa-0000-4000-8000-000000000002 SC=aaaaaaaa-0000-4000-8000-000000000003
sfile "$SA" 4242 777 "$NOWBOOT" %1
check "alive: this boot, and a process with the same start time" "$(session_alive "$SA" && echo yes)" "yes"
sfile "$SB" 4242 777 "$OLDBOOT" %2
check "dead: another boot (a reboot reuses pids)" "$(session_alive "$SB" || echo no)" "no"
sfile "$SB" 4242 778 "$NOWBOOT" %2
check "dead: the pid now runs another process" "$(session_alive "$SB" || echo no)" "no"
sfile "$SB" 4243 777 "$NOWBOOT" %2
check "dead: no such process" "$(session_alive "$SB" || echo no)" "no"
jq -c '.ended = {reason: "other", at: 1}' "$KLEPSYDRA_DIR/fleet/$SA.json" >"$work/e.json"
check "dead: it ended" "$(KLEPSYDRA_DIR="$work/x" session_alive "$SA" || echo no)" "no"
sfile "$SB" 4242 777 "$OLDBOOT" %2; sfile "$SC" 4242 777 "$OLDBOOT" %3
repo=$work/recrepo
git init -q "$repo"; mkdir -p "$repo/.claude/worktrees/wt"
printf 'old\n' >"$repo/IMPL.md"; touch -d '@1000' "$repo/IMPL.md"
printf 'newest\n' >"$repo/.claude/worktrees/wt/IMPL.md"
mkdir -p "$FLEET_PROJECTS/p"
for r in "first reply" "second reply" "third reply"; do
  jq -nc --arg t "$r" --arg c "$repo" '{type: "assistant", cwd: $c, message: {content: [{type: "text", text: $t}, {type: "tool_use", name: "Bash"}]}}'
done >"$FLEET_PROJECTS/p/$SB.jsonl"
printf 'brief A\n' >"$work/ba.src"; printf 'brief B\n' >"$work/bb.src"; printf 'brief C\n' >"$work/bc.src"
printf '%s\ta\t%s\t%s\t/w\n%s\tb\t%s\t%s\t/w\n%s\tc\t%s\t%s\t/w\n' %1 "$work/ba.src" "$SA" %2 "$work/bb.src" "$SB" %3 "$work/bc.src" "$SC" >"$REGISTRY"
cat >"$work/launch-rec.sh" <<EOF
#!/usr/bin/env bash
# wt.exe drains whatever stdin its caller hands it (10-31): this records what recover hands it.
# Checked before any command substitution, whose pipe would take fd 3.
fds=; for f in 3 9; do [[ -e /proc/\$\$/fd/\$f ]] && fds+=" fd\$f=open" || fds+=" fd\$f=closed"; done
echo "\$(readlink /proc/\$\$/fd/0)\$fds" >>"$work/rec.fds"
n=\$(( \$(cat "$work/rec.n" 2>/dev/null || echo 900) + 1 )); echo \$n >"$work/rec.n"
printf '%s %s settings=%s account=%s\n' "\$(date +%s.%N)" "\$1" "\${FLEET_SETTINGS-UNSET}" "\${FLEET_ACCOUNT:-}" >>"$work/rec.log"
cp "\$2" "$work/rec-\$1.txt"
echo "pane=%\$n session=x account=x avail=1MiB brief=started"
EOF
echo "the orchestrator's config folder (#175)"
SHC=aaaaaaaa-0000-4000-8000-0000000000dd
printf '%%77\n' >"$FLEET_STATE/orchestrator.pane"; rm -f "$FLEET_STATE/orchestrator.config"
check "no live Heph and no record: the default folder" "$(heph_config)" "$FLEET_DEFAULT_CONFIG"
printf '%s/\n' "$work/cfg-b" >"$FLEET_STATE/orchestrator.config"
check "no live Heph: orchestrator.config" "$(heph_config)" "$work/cfg-b"
sfile "$SHC" 4242 777 "$NOWBOOT" %77
printf 'HOME=/h\0CLAUDE_CONFIG_DIR=%s/\0' "$work/cfg-c" >"$FLEET_PROC/4242/environ"
check "a live Heph: his process's CLAUDE_CONFIG_DIR, over the record (10-29: Heph ran on the second folder with no record)" "$(heph_config)" "$work/cfg-c"
printf 'HOME=/h\0' >"$FLEET_PROC/4242/environ"
check "a live Heph with none set: the default folder" "$(heph_config)" "$FLEET_DEFAULT_CONFIG"
check "his account order is the workers' last first" "$FLEET_HEPH_ACCOUNTS" "$work/cfg-b $work/cfg-a "
rm -f "$KLEPSYDRA_DIR/fleet/$SHC.json" "$FLEET_PROC/4242/environ" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.config"

rec() { LAUNCH="$work/launch-rec.sh" FLEET_STAGGER_S=${STAG:-0} bash "$here/recover.sh" "$@" 2>/dev/null; }
out=$(rec --dry-run --no-orchestrator)
check "a dry run names what it would recover and launches nothing" "$(grep -c '^would recover' <<<"$out") $(wc -l <"$work/rec.log" 2>/dev/null || echo 0)" "2 0"
check "the doctor names the agents whose sessions are gone" "$(bash "$here/doctor.sh" 2>/dev/null | grep '^FAIL agents')" "FAIL agents: sessions gone: b c: fleet recover"
out=$(printf 'stdin\n' | STAG=1 rec --no-orchestrator) # a pipe, so the launch's own </dev/null is checked
check "a running agent is left alone; the others are launched fresh" "$out" $'running: a (%1)\nrecovered: b -> %901\nrecovered: c -> %902'
check "#242: each launch gets no stdin, nor the registry's fd 3 or the recover lock's fd 9" "$(sort -u "$work/rec.fds")" "/dev/null fd3=closed fd9=closed"
check "the brief: why, its last two replies, its newest IMPL.md, then the brief" \
  "$(grep -c 'was stopped when the machine restarted' "$work/rec-b.txt") $(grep -c '^> first reply' "$work/rec-b.txt") $(grep -c '^> second reply$' "$work/rec-b.txt") $(grep -c '^> third reply$' "$work/rec-b.txt") $(grep -o 'IMPL.md: .*' "$work/rec-b.txt") | $(tail -1 "$work/rec-b.txt")" \
  "1 0 1 1 IMPL.md: $repo/.claude/worktrees/wt/IMPL.md | brief B"
check "with no transcript it says so" "$(grep -c 'no transcript found' "$work/rec-c.txt")" "1"
# The second config folder's projects is a link to the first's, as accounts-sync makes it.
lk=$work/link724; mkdir -p "$lk/a/projects/-w" "$lk/b"; ln -s "$lk/a/projects" "$lk/b/projects"
printf '{"type":"user","message":{"content":"from AJ"},"timestamp":"2099-01-01T00:00:00Z"}\n' >"$lk/a/projects/-w/$SC.jsonl"
check "#724: a session is found through a linked projects folder, alone or after the first's" \
  "$(FLEET_PROJECTS="$lk/b/projects" transcript "$SC") | $(unset FLEET_PROJECTS; FLEET_ACCOUNTS="$lk/b $lk/a" transcript "$SC")" \
  "$lk/b/projects/-w/$SC.jsonl | $lk/b/projects/-w/$SC.jsonl"
check "#724: heph_asks reads AJ's messages through it" "$(FLEET_PROJECTS="$lk/b/projects" heph_asks "$SC" "$work/none")" "- from AJ"
rm -rf -- "${lk:?}"

echo "an agent's own IMPL.md (#233)"
ir=$work/implrepo
git init -q "$ir"; git -C "$ir" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
git -C "$ir" worktree add -q "$ir/.claude/worktrees/mine" -b mine; git -C "$ir" worktree add -q "$ir/.claude/worktrees/sib" -b sib
mkdir -p "$ir/.claude/worktrees/mine/docs" "$work/norepo/x"
printf 'mine\n' >"$ir/.claude/worktrees/mine/IMPL.md"; touch -d '@1000' "$ir/.claude/worktrees/mine/IMPL.md"
printf 'sib\n' >"$ir/.claude/worktrees/sib/IMPL.md"; printf 'x\n' >"$work/norepo/x/IMPL.md"
printf 'top\n' >"$ir/IMPL.md"; touch -d '@1000' "$ir/IMPL.md"
tx() { # CWD [TOOL INPUT JSON]...: a transcript of one call per input ("name" the tool, Bash by default), run from CWD
  local c=$1; shift
  (($#)) || set -- '{}'
  for i in "$@"; do
    jq -nc --arg c "$c" --argjson i "$i" '{type: "assistant", cwd: $c, message: {content: [{type: "tool_use", name: ($i.name // "Bash"), input: ($i | del(.name))}]}}'
  done >"$work/t.jsonl"
  newest_impl "$work/t.jsonl" || echo none
}
check "working inside its worktree: that worktree's, not a newer sibling's" "$(tx "$ir/.claude/worktrees/mine/docs")" "$ir/.claude/worktrees/mine/IMPL.md"
check "inside its worktree, reading a sibling's last does not hand it over" \
  "$(tx "$ir/.claude/worktrees/mine" "{\"command\": \"cat $ir/.claude/worktrees/sib/IMPL.md\"}" "{\"name\": \"Read\", \"file_path\": \"$ir/.claude/worktrees/sib/IMPL.md\"}")" \
  "$ir/.claude/worktrees/mine/IMPL.md"
git -C "$ir" worktree add -q "$ir/.claude/worktrees/bare" -b bare
check "a worktree with no IMPL.md: none, not a sibling's" "$(tx "$ir/.claude/worktrees/bare")" "none"
check "the main checkout and nothing written: the repo's newest" "$(tx "$ir")" "$ir/.claude/worktrees/sib/IMPL.md"
check "from the main checkout, the last one it wrote wins over the newest" \
  "$(tx "$ir" "{\"command\": \"cat >$ir/.claude/worktrees/mine/IMPL.md <<'E'\"}")" "$ir/.claude/worktrees/mine/IMPL.md"
check "a relative write is read against that call's folder or its cd; a later read does not count" \
  "$(tx "$ir" '{"command": "date | tee -a .claude/worktrees/mine/IMPL.md"}' '{"command": "cd .claude/worktrees/sib && printf x >> IMPL.md"}' \
    '{"command": "cat .claude/worktrees/mine/IMPL.md; git show origin/main:IMPL.md"}' "{\"name\": \"Read\", \"file_path\": \"$ir/.claude/worktrees/mine/IMPL.md\"}")" \
  "$ir/.claude/worktrees/sib/IMPL.md"
check "a Write or Edit counts" "$(tx "$ir" "{\"name\": \"Edit\", \"file_path\": \"$ir/.claude/worktrees/mine/IMPL.md\"}")" "$ir/.claude/worktrees/mine/IMPL.md"
check "a cd ending in ; and a quoted path count; a heredoc body's > IMPL.md does not" \
  "$(tx "$ir" "{\"command\": \"printf x > \\\"$ir/.claude/worktrees/sib/IMPL.md\\\"\"}" '{"command": "cd .claude/worktrees/mine; printf x >> IMPL.md"}' \
    "{\"command\": \"git commit -F - <<'E'\\nnotes > IMPL.md\\nE\"}")" "$ir/.claude/worktrees/mine/IMPL.md"
check "a quoted absolute path counts" "$(tx "$ir" "{\"command\": \"printf x > \\\"$ir/.claude/worktrees/mine/IMPL.md\\\"\"}")" "$ir/.claude/worktrees/mine/IMPL.md"
git -C "$ir" worktree add -q "$ir/.claude/worktrees/link" -b link; ln -s "$ir/.claude/worktrees/sib/IMPL.md" "$ir/.claude/worktrees/link/IMPL.md"
check "a worktree whose IMPL.md is a symlink: none" "$(tx "$ir/.claude/worktrees/link")" "none"
sg=$work/sepgit
git init -q --separate-git-dir "$work/sepgit.git" "$sg"; printf 's\n' >"$sg/IMPL.md"
check "a checkout with its git folder elsewhere: its own IMPL.md" "$(tx "$sg")" "$sg/IMPL.md"
check "a write through ~ is read against HOME" \
  "$(HOME=$ir tx "$ir" '{"command": "printf x > ~/.claude/worktrees/mine/IMPL.md"}')" "$ir/.claude/worktrees/mine/IMPL.md"
check "a written file that is gone falls through to the newest" "$(tx "$ir" '{"name": "Write", "file_path": "/nowhere/IMPL.md"}')" "$ir/.claude/worktrees/sib/IMPL.md"
check "a folder outside any repo: none, not a neighbour's" "$(tx "$work/norepo")" "none"
check "a folder outside any repo: the IMPL.md it wrote by full path" \
  "$(tx "$work/norepo" "{\"command\": \"cat >> $ir/.claude/worktrees/mine/IMPL.md\"}")" "$ir/.claude/worktrees/mine/IMPL.md"
check "launches are staggered" "$(awk 'NR == 1 { a = $1 } NR == 2 { print ($1 - a >= 1) ? "apart" : "burst" }' "$work/rec.log")" "apart"
: >"$work/rec.log"
sfile "$SB" 4242 777 "$NOWBOOT" %2; sfile "$SC" 4242 777 "$NOWBOOT" %3
check "once they run, a second run recovers nothing" "$(rec --no-orchestrator | tail -1) $(wc -l <"$work/rec.log")" "nothing to recover 0"

echo "finished agents: one verdict per row, and --prune (#220)"
SF=aaaaaaaa-0000-4000-8000-0000000000f1 SL=aaaaaaaa-0000-4000-8000-0000000000f2 SR=aaaaaaaa-0000-4000-8000-0000000000f3
# The hook's own shape: SessionEnd's reason (prompt_input_exit, a /exit), or "gone".
ended() { jq -c --arg r "${2:-prompt_input_exit}" '.ended = {reason: $r, at: 1792520221}' "$KLEPSYDRA_DIR/fleet/$1.json" >"$work/ended.tmp" && mv -f -- "$work/ended.tmp" "$KLEPSYDRA_DIR/fleet/$1.json"; }
sfile "$SF" 4242 777 "$NOWBOOT" %4; ended "$SF"   # finished cleanly
cp -p -- "$REGISTRY" "$work/reg-before-220"
printf '%s\td\t%s\t%s\t/w\n%s\te\t%s\t%s\t/w\n' %4 "$work/bc.src" "$SF" %5 "$work/bc.src" "$SL" >>"$REGISTRY"
check "row states: running, finished, gone (no end recorded)" "$(row_state %1 "$SA") $(row_state %4 "$SF") $(row_state %5 "$SL")" "running finished gone"
# #261 review: only a final end is a finish. The hook marks a dead session
# "gone" on the next SessionStart (as after a hard shutdown), and /clear and
# /resume end a session that goes on under a new id.
for r in gone clear resume other logout prompt_input_exit; do
  sfile "$SL" 4242 777 "$NOWBOOT" %5; ended "$SL" "$r"
  printf '%s=%s ' "$r" "$(row_state %5 "$SL")"
done >"$work/reasons"
check "#261 review: the end reasons that are a finish" "$(cat "$work/reasons")" \
  "gone=gone clear=gone resume=gone other=gone logout=finished prompt_input_exit=finished "
sfile "$SL" 4242 777 "$NOWBOOT" %5; ended "$SL" gone
check "#261 review: a row the hook marked gone is recovered, not called finished" \
  "$(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): e' | sed 's/ (.*//')" "would recover: e"
rm -f "$KLEPSYDRA_DIR/fleet/$SL.json"
sfile "$SR" 4242 777 "$NOWBOOT" %6; sfile "$SL" 4242 777 "$NOWBOOT" %9; ended "$SL"
check "a /clear: the row's session ended but its pane runs a new one, so it is running" "$(row_state %6 "$SL")" "running"
printf '%s\n' "$SR" >"$FLEET_STATE/orchestrator.session"
check "#261 review: the orchestrator in a row's pane is never its successor" "$(row_state %6 "$SL")" "finished"
rm -f "$FLEET_STATE/orchestrator.session"
sfile "$SL" 4242 777 "$OLDBOOT" %9; ended "$SL" gone
check "#261 review: a row from an earlier server is not running in its reused pane id" "$(row_state %6 "$SL")" "gone"
sfile "$SL" 4242 777 "$NOWBOOT" %9; ended "$SL"
rm -f "$KLEPSYDRA_DIR/fleet/$SL.json" "$KLEPSYDRA_DIR/fleet/$SR.json"
doc=$(bash "$here/doctor.sh" 2>/dev/null)
check "a lost row is one FAIL, a finished one one warn, and neither gets a remote control line" \
  "$(grep '^FAIL agents' <<<"$doc") | $(grep '^warn finished agents' <<<"$doc") | $(grep -c 'remote control %[45] ' <<<"$doc")" \
  "FAIL agents: sessions gone: e: fleet recover | warn finished agents: still in panes.tsv: d: fleet doctor --prune | 0"
doc=$(FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent bash "$here/doctor.sh" 2>/dev/null)
check "doctor: an engine that is not installed says its lanes are off" "$(grep -c '^ok *engine [a-z]*: not installed: its lanes are off' <<<"$doc")" "2"
mkdir -p "$work/enghome/.gemini/antigravity-cli"; echo '{}' >"$work/enghome/.gemini/antigravity-cli/antigravity-oauth-token"
doc=$(HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/bin/true FLEET_HOOK_DIR="$here/../hooks" bash "$here/doctor.sh" 2>/dev/null)
check "doctor: an installed engine with the lock policy shows its lanes, locked, and its login" \
  "$(grep '^ok *engine agy' <<<"$doc" | sed 's/^ok *//') | $(grep '^[a-zA-Z]* *engine copilot' <<<"$doc" | sed 's/^\([a-zA-Z]*\) .*lanes: \(.*\)$/\1 \2/')" \
  "engine agy: signed in; lanes: print interactive, locked | warn print interactive"
doc=$(HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/bin/true FLEET_HOOK_DIR="$work/nohooks" bash "$here/doctor.sh" 2>/dev/null)
check "doctor: without the lock policy the lanes are OFF, never silently on" "$(grep -c '^warn *engine [a-z]*: .*lanes OFF' <<<"$doc")" "2"
# Whether each engine's hook refuses (techne#377): engine_guards.py has its own tests; here, what doctor does with it.
cat >"$work/eguards.py" <<'PY'
import os, sys
print("asked", *sys.argv[1:], sep="|", file=open(os.environ["EG_LOG"], "a"))
print(os.environ["EG_SAYS"].replace("|", "\t"))
PY
export EG_LOG="$work/eguards.log"
egdoc() { # SAYS: doctor's rows on the engines' guards
  HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/nonexistent FLEET_ENGINE_GUARDS="$work/eguards.py" EG_SAYS="$1" bash "$here/doctor.sh" 2>/dev/null | grep 'engine guards'
}
check "doctor: an engine whose hook lets the stand-in through is a FAIL with the way to fix it" \
  "$(egdoc $'claude|ok|-|fine|\nagy|FAIL|unguarded|unguarded: its hook let it through|fleet install --hooks')" \
  $'ok   engine guards claude: fine\nFAIL engine guards agy: unguarded: its hook let it through: fleet install --hooks'
check "it asks the installed engines alone, and names the file an all-clear is kept in" \
  "$(cut -d'|' -f1-2,4,6-8,10- "$EG_LOG")" "asked|--home|--managed|--keep|$FLEET_STATE/engine-guards.txt|--root-update|claude|agy"
egupdate() { : >"$EG_LOG"; FLEET_ROOT_PREFIX="$work/egroot" egdoc 'claude|ok|-|fine|' >/dev/null; cut -d'|' -f9 "$EG_LOG"; } # the way it hands on
check "and it hands on the root update the doctor names in its own lines" "$(egupdate)" "it needs AJ's root paste, printed by: bash fleet/root/paste.sh"
mkdir -p "$work/egroot/usr/local/sbin"; touch "$work/egroot/usr/local/sbin/fleet-guard-update"
check "the one line AJ types, once root's helpers are there" "$(egupdate)" "AJ runs, in PowerShell: $(<"$here/root/update-line.txt")"
check "an engine with no answer is a warning, never an ok, and hides no other" "$(egdoc 'claude|ok|-|fine|')" \
  $'ok   engine guards claude: fine\nwarn engine guards agy: unknown: engine_guards.py gave no answer'
check "and it says what went wrong" "$(egdoc $'claude|ok|-|fine|\nTraceback\nOSError: no room' | tail -1)" \
  "warn engine guards agy: unknown: engine_guards.py gave no answer: OSError: no room"
cat >"$work/eguards-end.py" <<'EOF'
import os, signal
pid, above = os.getppid(), []
while pid > 1:
    if b"/fleet/doctor.sh" in open(f"/proc/{pid}/cmdline", "rb").read():
        above.append(pid)
    pid = int(open(f"/proc/{pid}/stat").read().rpartition(")")[2].split()[1])
os.kill(above[-3], signal.SIGKILL)
EOF
check "#1158 review 1: a job that dies is unknown under each name it answers for" \
  "$(HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/nonexistent FLEET_ENGINE_GUARDS="$work/eguards-end.py" bash "$here/doctor.sh" 2>/dev/null | grep 'engine guards')" \
  $'warn engine guards claude: unknown: its check ended without an answer\nwarn engine guards agy: unknown: its check ended without an answer'
check "no answer at all warns for each" "$(egdoc '' | cut -d: -f1)" $'warn engine guards claude\nwarn engine guards agy'
egtold() { # SAYS: the timer's run, then each subject kept for agy, with the runs since it was last seen
  HOME="$work/enghome" FLEET_STATE="$work/egstate" KLEPSYDRA_DIR="$work/egk" FLEET_AGY=/bin/true FLEET_COPILOT=/nonexistent FLEET_ENGINE_GUARDS="$work/eguards.py" EG_SAYS="$1" \
    bash "$here/doctor.sh" --json "$work/egk/fleet-health.json" >/dev/null 2>&1
  jq -r '[.[] | select(.check == "engine guards agy") | "\(.about) \(.gone)"] | sort | join("|")' "$work/egstate/doctor-told.json"
}
mkdir -p "$work/egstate" "$work/egk"
egtold 'agy|FAIL|unguarded|it let it through|' >/dev/null; egtold '' >/dev/null
egtold $'claude|FAIL|late|no answer|the root update\nagy|FAIL|late|no answer|fleet install --hooks' >/dev/null
check "Claude Code's row is AJ's to mend, another engine's the orchestrator's" \
  "$(jq -r '.[] | select((.check | startswith("engine guards")) and .about == "late") | "\(.check): \(.who): \(.do)"' "$work/egstate/doctor-told.json" | sort)" \
  $'engine guards agy: orchestrator: fleet install --hooks\nengine guards claude: user: the root update'
rm -f -- "$work/egstate/doctor-told.json"; egtold 'agy|FAIL|unguarded|it let it through|' >/dev/null; egtold '' >/dev/null
check "a run that got no answer ends no failure" "$(egtold 'agy|warn|unread|could not be asked|')" "unguarded 0|unread 0"
check "another kind of failure is another subject" "$(egtold 'agy|FAIL|refuses|it refuses every call|')" "refuses 0"
models_dir="$work/models_test"
mkdir -p "$models_dir"
mdoc() { # AGY_MODEL_LIST [VAR=VALUE...]: doctor's "models agy" line
  local list=$1
  shift
  env HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/bin/true FLEET_HOOK_DIR="$here/../hooks" \
    FLEET_MODELS_DIR="$models_dir" FLEET_MODELS_EVERY_S=0 FLEET_AGY_MODELS="$list" "$@" bash "$here/doctor.sh" 2>/dev/null |
    grep -E '^(ok|warn|FAIL) +models agy:' | sed -E 's/[0-9]{2}-[0-9]{2} ([+-])/WHEN \1/g; s/asked [0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}/asked WHEN/'
}
two=$'gemini-3.8-flash-high\nclaude-sonnet-4-6'
check "doctor: #513 the first run records the list" "$(mdoc "$two")" "ok   models agy: 2 models"
check "doctor: #513 the record is sorted, one id a line" "$(cat "$models_dir/models-agy.txt")" $'claude-sonnet-4-6\ngemini-3.8-flash-high'
check "doctor: #513 the same list again is ok" "$(mdoc "$two")" "ok   models agy: 2 models"
check "doctor: #513 a new model is a warning to review routing" "$(mdoc "$two"$'\ngemini-4-neon')" \
  "warn models agy: changed WHEN +gemini-4-neon: review routing in docs/engines.md"
check "doctor: #513 the record takes the new list" "$(cat "$models_dir/models-agy.txt")" $'claude-sonnet-4-6\ngemini-3.8-flash-high\ngemini-4-neon'
check "doctor: #513 the warning holds on the timer's next run, so it is seen" "$(mdoc "$two"$'\ngemini-4-neon')" \
  "warn models agy: changed WHEN +gemini-4-neon: review routing in docs/engines.md"
check "doctor: #513 past FLEET_MODELS_WARN_S it is ok again" "$(mdoc "$two"$'\ngemini-4-neon' FLEET_MODELS_WARN_S=0)" "ok   models agy: 3 models"
check "doctor: #513 a model gone is a warning too, after the change before it (both within the warning's days)" "$(mdoc $'gemini-3.8-flash-high\ngemini-4-neon')" \
  "warn models agy: changed WHEN +gemini-4-neon; WHEN -claude-sonnet-4-6: review routing in docs/engines.md"
check "doctor: #513 within FLEET_MODELS_EVERY_S the list is not asked again" \
  "$(mdoc $'only-one' FLEET_MODELS_EVERY_S=3600 FLEET_MODELS_WARN_S=0; cat "$models_dir/models-agy.txt")" $'ok   models agy: 2 models\ngemini-3.8-flash-high\ngemini-4-neon'
rm -f -- "$models_dir/models-agy.asked"
# A lister that fails: asked once an interval, its list kept whole, and said once it is stale.
printf '%s\n' '#!/usr/bin/env bash' "echo x >>'$work/agy-calls'" 'printf "gemini-3.8-flash-high\tGemini\n"' 'exit 1' >"$work/fail-agy"
chmod +x "$work/fail-agy"
: >"$work/agy-calls"; rm -f -- "$models_dir/models-agy.asked"
check "doctor: #513 a listing that fails partway changes nothing (not read as models gone)" \
  "$(mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600 FLEET_MODELS_WARN_S=0 | sed 's/[0-9-]* [0-9:]* stand/WHEN stand/'; cat "$models_dir/models-agy.txt")" \
  $'warn models agy: unknown: its listing failed or ran out of time; the 2 models read WHEN stand\ngemini-3.8-flash-high\ngemini-4-neon'
check "#1158 review 1: the next run, which does not ask, says how old the list is" \
  "$(mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600 FLEET_MODELS_WARN_S=0 | sed 's/read [0-9-]* [0-9:]*/read WHEN/')" \
  "ok   models agy: 2 models (read WHEN, the last listing failed)"
mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600 FLEET_MODELS_WARN_S=0 >/dev/null
check "doctor: #513 and is asked once within FLEET_MODELS_EVERY_S, failed or not" "$(wc -l <"$work/agy-calls")" "1"
touch -d '-3 hours' -- "$models_dir/models-agy.txt" "$models_dir/models-agy.asked"
check "doctor: #513 a list unread for two intervals says so" \
  "$(mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600 FLEET_MODELS_WARN_S=0 | sed -E 's/since [0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}/since WHEN/')" \
  "warn models agy: not read since WHEN (its listing failed): changes go unseen"
rm -rf -- "${models_dir:?}"; mkdir -p "$models_dir"; : >"$work/agy-calls"
mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600 >/dev/null
check "doctor: #513 with no list yet, a failing lister is not asked on every run" \
  "$(mdoc "" FLEET_AGY="$work/fail-agy" FLEET_MODELS_EVERY_S=3600; wc -l <"$work/agy-calls")" $'warn models agy: its model list could not be read (asked WHEN): changes go unseen\n1'
# #636: the model delegate would use, checked against the recorded list.
mmodel() { mdoc "$@" >/dev/null; env HOME="$work/enghome" FLEET_AGY=/bin/true FLEET_COPILOT=/bin/true FLEET_HOOK_DIR="$here/../hooks" \
  FLEET_MODELS_DIR="$models_dir" FLEET_MODELS_EVERY_S=3600 FLEET_AGY_MODELS="$1" "${@:2}" bash "$here/doctor.sh" 2>/dev/null | grep -E '^(ok|warn|FAIL) +model agy:'; }
hyd=$'gemini-4-hydrogen-high\ngemini-4-hydrogen-xhigh\ngemini-4-hydrogen-low'
check "doctor: #636 the default picked from agy's list is ok" "$(mmodel "$hyd")" "ok   model agy: gemini-4-hydrogen-high"
check "doctor: #636 a FLEET_AGY_MODEL agy no longer lists is a warning" "$(mmodel "$hyd" FLEET_AGY_MODEL=gemini-3.8-flash-high)" \
  "warn model agy: FLEET_AGY_MODEL gemini-3.8-flash-high is not in its model list: agy delegates fail with it"
check "doctor: #636 the measured model gone is a warning that names the unmeasured pick" "$(mmodel $'gemini-5-a-high\ngemini-5-a-low')" \
  "warn model agy: gemini-4-hydrogen-high (fleet/engines.sh) is gone: delegates run on gemini-5-a-high, unmeasured; see docs/engines.md"
check "doctor: #636 a listed FLEET_AGY_MODEL is named beside the pick" "$(mmodel "$hyd" FLEET_AGY_MODEL=gemini-4-hydrogen-low)" \
  "ok   model agy: gemini-4-hydrogen-high (this shell: FLEET_AGY_MODEL gemini-4-hydrogen-low)"
check "doctor: #636 a listed override does not hide that the measured model is gone" "$(mmodel $'gemini-5-a-high\ngemini-5-a-low' FLEET_AGY_MODEL=gemini-5-a-low)" \
  "warn model agy: gemini-4-hydrogen-high (fleet/engines.sh) is gone: delegates run on gemini-5-a-high, unmeasured; see docs/engines.md"
check "doctor: #636 and with no Gemini -high left, delegates fail" "$(mmodel $'gemini-5-a-low\nclaude-sonnet-4-6')" \
  "warn model agy: gemini-4-hydrogen-high (fleet/engines.sh) is gone and no Gemini -high replaces it: agy delegates fail"
# The parsers, on what the engines really print and store (agy `agy models` 11-23; Copilot CLI 1.0 data.db).
# shellcheck disable=SC2016 # the stub's $1 is its own
printf '%s\n' '#!/usr/bin/env bash' '[[ $1 == models ]] || exit 2' "printf 'Fetching available models...\\n'" \
  "printf 'gemini-3.8-flash-high\\tGemini 3.8 Flash (High)\\nclaude-sonnet-4-6\\tClaude Sonnet 4.6 (Thinking)\\ngpt-oss-120b-medium\\tGPT-OSS 120B (Medium)\\n'" \
  >"$work/fake-agy"
chmod +x "$work/fake-agy"
check "doctor: #513 agy's listing gives its ids, without the banner" \
  "$(FLEET_AGY="$work/fake-agy" bash -c '. "$1/lib.sh"; . "$1/engines.sh"; eng_models agy' _ "$here")" $'claude-sonnet-4-6\ngemini-3.8-flash-high\ngpt-oss-120b-medium'
mkdir -p "$work/copilot-home"
python3 -I -c 'import json, sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("CREATE TABLE app_state (key TEXT PRIMARY KEY, value TEXT)")
c.execute("INSERT INTO app_state VALUES (?, ?)", ("copilot-available-models", json.dumps([{"id": "auto"}, {"id": "gpt-5.2", "name": "GPT-5.2"}, {"id": "claude-haiku-4.5"}])))
c.commit()' "$work/copilot-home/data.db"
check "doctor: #513 Copilot's cached list gives its ids, without auto" \
  "$(FLEET_COPILOT=/bin/true COPILOT_HOME="$work/copilot-home" bash -c '. "$1/engines.sh"; eng_models copilot' _ "$here")" $'claude-haiku-4.5\ngpt-5.2'
check "doctor: #513 Copilot with no cache gives nothing and fails" \
  "$(FLEET_COPILOT=/bin/true COPILOT_HOME="$work/none" bash -c '. "$1/engines.sh"; eng_models copilot; echo "rc=$?"' _ "$here")" "rc=1"
check "recover leaves a finished agent alone and relaunches the lost one" \
  "$(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover)' | sed 's/ (.*//')" $'finished: d\nwould recover: e'
# #261 review 4: d's finish is recorded; AJ resumes it in its pane (the same id,
# a new process), then a shutdown and the hook's prune drop its file. The record
# must not outlive the resume, or recover skips a lost agent.
fin_d() { awk -F'\t' -v s="$SF" '$4 == s' "$FLEET_STATE/finished.tsv" 2>/dev/null | wc -l; }
check "#261 review 4: the doctor recorded d's finish" "$(fin_d)" "1"
sfile "$SF" 4242 777 "$NOWBOOT" %4
: >"$FLEET_LOG"
bash "$here/doctor.sh" >/dev/null 2>&1
check "#261 review 4: the doctor drops a recorded finish whose own session runs again, and logs it" \
  "$(fin_d) $(jq -r 'select(.message == "recorded finish dropped: the session runs again") | .name' "$FLEET_LOG")" "0 d"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"
check "#261 review 4: after the shutdown and the prune, d is lost, not finished" \
  "$(row_state %4 "$SF") $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): d' | sed 's/ (.*//')" "gone would recover: d"
# recover's running branch drops it too (a recover run while the resumed session runs).
cp -p -- "$REGISTRY" "$work/reg-before-261r4"
printf '%s\t%s\n' "$(awk -F'\t' -v s="$SF" '$4 == s { print; exit }' "$REGISTRY")" "$(date -Is)" >>"$FLEET_STATE/finished.tsv"
sfile "$SF" 4242 777 "$NOWBOOT" %4
awk -F'\t' '$2 == "d"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
check "#261 review 4: recover, seeing the resumed session run, drops its recorded finish" \
  "$(rec --no-orchestrator | grep -c '^running: d') $(fin_d)" "1 0"
cp -p -- "$work/reg-before-261r4" "$REGISTRY"
# #261 review 5: a resume never seen alive. d's finish is recorded; AJ resumes
# it (the same id), and a shutdown loses it before any doctor tick, so the hook
# marks it gone on a later boot. Its file names no final end: the record goes
# on the next read, before the file does.
sfile "$SF" 4242 777 "$NOWBOOT" %4; ended "$SF"
bash "$here/doctor.sh" >/dev/null 2>&1
check "#261 review 5: d's finish is recorded again" "$(fin_d)" "1"
sfile "$SF" 4242 777 "$OLDBOOT" %4; ended "$SF" gone
: >"$FLEET_LOG"
bash "$here/doctor.sh" >/dev/null 2>&1
check "#261 review 5: a file that names no final end drops the recorded finish, logged" \
  "$(fin_d) $(jq -r 'select(.message == "recorded finish dropped: the session'\''s file names no final end") | .name' "$FLEET_LOG")" "0 d"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"
check "#261 review 5: once its file is gone too, d is lost and recover relaunches it" \
  "$(row_state %4 "$SF") $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): d' | sed 's/ (.*//')" "gone would recover: d"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"; sfile "$SF" 4242 777 "$NOWBOOT" %4; ended "$SF"
# #261 review 5: an unpaused agent AJ resumed by hand rather than by recover:
# the unpause goes once its session is seen running, so a later /exit is a finish.
printf 'e\t%s\t%s\n' "$SL" "$(date -Is)" >>"$FLEET_STATE/unpaused.tsv"
sfile "$SL" 4242 777 "$NOWBOOT" %5
check "#261 review 5: recover sees the unpaused agent run and drops its unpause" \
  "$(rec --no-orchestrator | grep -c '^running: e') $(grep -c -- "$SL" "$FLEET_STATE/unpaused.tsv")" "1 0"
ended "$SL"
check "#261 review 5: its later /exit is a finish, never relaunched" \
  "$(row_state %5 "$SL") $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): e' | sed 's/ (.*//')" "finished finished: e"
printf 'e\t%s\t%s\n' "$SL" "$(date -Is)" >>"$FLEET_STATE/unpaused.tsv"
sfile "$SL" 4242 777 "$NOWBOOT" %5
bash "$here/doctor.sh" >/dev/null 2>&1
check "#261 review 5: the doctor drops it too, seeing the session run" "$(grep -c -- "$SL" "$FLEET_STATE/unpaused.tsv")" "0"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SL.json" "$FLEET_STATE/unpaused.tsv"
# #261 review 5: a row with no session id cannot be followed back, so it is never paused.
printf '%s\tnosid\t%s\t\t/w\n' %7 "$work/bc.src" >>"$REGISTRY"
check "#261 review 5: pause refuses a row that names no session" \
  "$(bash "$here/pause.sh" pause nosid because 2>&1 | grep -c '^error: .*names no session') $(grep -c $'\tnosid\t' "$REGISTRY")" "1 1"
awk -F'\t' '$2 != "nosid"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
awk -F'\t' '$2 != "e"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
# #261 review 6: the registry follows a session at the event (registry-event.sh,
# called by the fleet hook), so neither order of a poll and a delete loses it.
rev() { bash "$here/registry-event.sh" "$@" 2>/dev/null; }
with_registry forget_finished "$SF" >/dev/null; rm -f -- "$FLEET_STATE/unpaused.tsv"; : >"$FLEET_LOG"
rev SessionEnd "$SF" clear
check "#261 review 6: an end that is no finish records nothing" "$(fin_d)" "0"
rev SessionEnd "$SF" prompt_input_exit
check "#261 review 6: a final end records the finish of the row naming it, at once, logged" \
  "$(fin_d) $(jq -r 'select(.message == "finish recorded at the session'\''s end") | .name' "$FLEET_LOG")" "1 d"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"
check "#261 review 6: the wall's Clear before any poll leaves it finished, never relaunched" \
  "$(row_state %4 "$SF") $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): d' | sed 's/ (.*//')" "finished finished: d"
rev SessionStart "$SF" compact
check "#261 review 6: a compact is no new start" "$(fin_d)" "1"
printf 'd\t%s\t%s\n' "$SF" "$(date -Is)" >>"$FLEET_STATE/unpaused.tsv"
rev SessionStart "$SF" resume
check "#261 review 6: a start of the same id drops its finish and its unpause at once" "$(fin_d) $(grep -c -- "$SF" "$FLEET_STATE/unpaused.tsv")" "0 0"
rev SessionEnd "$SF" prompt_input_exit
check "#261 review 6: resumed by hand and /exited between polls: finished, never relaunched" \
  "$(row_state %4 "$SF") $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): d' | sed 's/ (.*//')" "finished finished: d"
# #261 review 8: a recorded finish parks the row's pane; its session starting again takes it back.
check "#261 review 8: a finished row holds no pane" "$(awk -F'\t' '$2 == "d" { print $1 }' "$REGISTRY")" "-"
rev SessionStart "$SF" resume %4 "" "/tmp/tmux-1/$FLEET_SOCK"
check "#261 review 8: a hand resume in its pane gives the row its pane back, logged" \
  "$(awk -F'\t' '$2 == "d" { print $1 }' "$REGISTRY") $(jq -r 'select(.message | contains("takes its pane back")) | .pane' "$FLEET_LOG" | tail -1)" "%4 %4"
SN=aaaaaaaa-0000-4000-8000-0000000000f9
rev SessionStart "$SN" clear %4 "$SF" "/tmp/tmux-1/default"
check "#261 review 9: a /clear in another tmux server's pane of the same id leaves the row alone" "$(awk -F'\t' '$2 == "d" { print $1, $4 }' "$REGISTRY")" "%4 $SF"
rev SessionStart "$SN" clear %5 "$SF" "/tmp/tmux-1/$FLEET_SOCK"
check "#261 review 6: a /clear in another pane leaves the row alone" "$(awk -F'\t' '$2 == "d" { print $1, $4 }' "$REGISTRY")" "%4 $SF"
rev SessionStart "$SN" clear %4 "$SF" "/tmp/tmux-1/$FLEET_SOCK"
check "#261 review 6: a /clear repoints the row that named the cleared session in its pane, logged" \
  "$(awk -F'\t' '$2 == "d" { print $1, $4 }' "$REGISTRY") $(jq -r 'select(.message == "registry follows a /clear") | .name' "$FLEET_LOG")" "%4 $SN d"
with_registry set_session_now %4 "$SN" "$SF"
# The doctor repairs a row to its /clear successor as recover does, so the
# successor's own /exit is a finish, not a loss.
with_registry forget_finished "$SF" >/dev/null
sfile "$SF" 4242 777 "$NOWBOOT" %4; ended "$SF" clear; sfile "$SN" 4242 777 "$NOWBOOT" %4
: >"$FLEET_LOG"
bash "$here/doctor.sh" >/dev/null 2>&1
check "#261 review 6: the doctor repoints a row running as its /clear successor, logged" \
  "$(awk -F'\t' '$2 == "d" { print $4 }' "$REGISTRY") $(jq -r 'select(.message == "registry repaired") | .by' "$FLEET_LOG")" "$SN doctor"
ended "$SN"
check "#261 review 6: then the successor's /exit is a finish" "$(row_state %4 "$SN")" "finished"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SN.json"; with_registry set_session_now %4 "$SN" "$SF"; with_registry forget_finished "$SN" >/dev/null
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"; sfile "$SF" 4242 777 "$NOWBOOT" %4; ended "$SF"
# Pause after a reboot: a lost agent's old pane id now holds another agent
# that recover started there; pause sets the lost one aside, never naming it.
SX=aaaaaaaa-0000-4000-8000-0000000000fa SY=aaaaaaaa-0000-4000-8000-0000000000fb
sfile "$SX" 4242 777 "$OLDBOOT" %8; ended "$SX" gone; sfile "$SY" 4242 777 "$NOWBOOT" %8
printf '%s\tlostx\t%s\t%s\t/w\n%s\tnewy\t%s\t%s\t/w\n' %8 "$work/bc.src" "$SX" %8 "$work/bc.src" "$SY" >>"$REGISTRY"
check "#261 review 6: pause sets aside a lost row whose reused pane id runs another row's agent" \
  "$(FLEET_PAUSED=$work/p6.tsv bash "$here/pause.sh" pause lostx because 2>&1 | grep -c '^paused: lostx') $(cut -f1 "$work/p6.tsv" 2>/dev/null)" "1 lostx"
awk -F'\t' '$2 != "newy"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
rm -f -- "$work/p6.tsv" "$KLEPSYDRA_DIR/fleet/$SX.json" "$KLEPSYDRA_DIR/fleet/$SY.json" "$FLEET_STATE/unpaused.tsv"
# #261 review 7: a pane id alone is no key. Rows from an earlier tmux server
# keep pane ids the running server hands out again; a repoint names the row by
# its pane and its old session, and leaves every other row alone.
cp -p -- "$REGISTRY" "$work/reg-before-261r7"
S1=aaaaaaaa-0000-4000-8000-0000000000c1 S2=aaaaaaaa-0000-4000-8000-0000000000c2 SC2=aaaaaaaa-0000-4000-8000-0000000000c3
printf '%s\tfin1\t%s\t%s\t/w\n%s\tlost1\t%s\t%s\t/w\n%s\twork1\t%s\t%s\t/w\n' %3 "$work/bc.src" "$S1" %3 "$work/bc.src" "" %3 "$work/bc.src" "$S2" >"$REGISTRY"
rev SessionStart "$SC2" clear %3 "$S2" "/tmp/tmux-1/$FLEET_SOCK"
check "#261 review 7: a /clear repoints only the row naming the cleared session, never others on its pane id" \
  "$(cut -f2,4 "$REGISTRY" | tr '\t\n' ': ')" "fin1:$S1 lost1: work1:$SC2 "
check "#261 review 7: a repoint naming a session no row on that pane names changes nothing" \
  "$(set_session %3 "$S2" "$S1"; echo "rc=$?") $(cut -f4 "$REGISTRY" | tr '\n' ' ')" "rc=1 $S1  $SC2 "
check "#261 review 7: a row with no session gets one only by its own empty key" \
  "$(set_session %3 "" "$S2"; cut -f2,4 "$REGISTRY" | tr '\t\n' ': ')" "fin1:$S1 lost1:$S2 work1:$SC2 "
cp -p -- "$work/reg-before-261r7" "$REGISTRY"
# #261 review 8: a pane id the running server hands out again never finds a
# finished row: recorded, it is parked ("-"), so every pane-keyed lookup finds
# the live agent alone, in either row order.
cp -p -- "$REGISTRY" "$work/reg-before-261r8"
for order in fin-first live-first; do
  if [[ $order == fin-first ]]; then
    printf '%s\tfinx\t%s\t%s\t/w\n%s\tlivey\t%s\t%s\t/w\n' %2 "$work/bc.src" "$S1" %2 "$work/bc.src" "$S2" >"$REGISTRY"
  else
    printf '%s\tlivey\t%s\t%s\t/w\n%s\tfinx\t%s\t%s\t/w\n' %2 "$work/bc.src" "$S2" %2 "$work/bc.src" "$S1" >"$REGISTRY"
  fi
  with_registry record_finished "$(awk -F'\t' '$2 == "finx"' "$REGISTRY")"
  check "#261 review 8 ($order): reg_field and registered find only the live agent on the reused pane id" \
    "$(reg_field %2 2) $(reg_field %2 4) $(awk -F'\t' '$1 == "%2"' "$REGISTRY" | wc -l)" "livey $S2 1"
  with_registry set_pane %2 %7 "$S2" "" livey
  check "#261 review 8 ($order): a rollback's set_pane moves only the live row" \
    "$(awk -F'\t' '{ print $2 ":" $1 ":" $4 }' "$REGISTRY" | sort | tr '\n' ' ')" "finx:-:$S1 livey:%7:$S2 "
done
cp -p -- "$work/reg-before-261r8" "$REGISTRY"; with_registry forget_finished "$S1" >/dev/null
# #261 review 9: a pane id names something only on the fleet's own server. A
# parked finished row resumed by hand in another tmux, in a pane with the same
# id as a live agent's, never takes that pane, by either restore path.
fsock="/tmp/tmux-1/$FLEET_SOCK"
for path in hook poll; do
  for sock in fleet foreign none; do
    for order in parked-first live-first; do
      if [[ $order == parked-first ]]; then
        printf '%s\tfinx\t%s\t%s\t/w\n%s\tlivey\t%s\t%s\t/w\n' - "$work/bc.src" "$S1" %2 "$work/bc.src" "$S2" >"$REGISTRY"
      else
        printf '%s\tlivey\t%s\t%s\t/w\n%s\tfinx\t%s\t%s\t/w\n' %2 "$work/bc.src" "$S2" - "$work/bc.src" "$S1" >"$REGISTRY"
      fi
      case $sock in fleet) sp=$fsock ;; foreign) sp=/tmp/tmux-1/default ;; none) sp="" ;; esac
      jq -c -n --arg s "$sp" '{v: 1, session_id: "x", ended: null, claude: {pid: 4242, start: 777}, host: {boot: "'"$NOWBOOT"'"}, tmux: ({pane: "%2"} + (if $s == "" then {} else {socket: $s} end))}' >"$KLEPSYDRA_DIR/fleet/$S1.json"
      if [[ $path == hook ]]; then rev SessionStart "$S1" resume %2 "" "$sp"; else forget_resumed "$S1" finx; fi
      want="-"; [[ $sock == fleet ]] && want="%2"
      check "#261 review 9 ($path, $sock server, $order): the finished row takes the pane only on the fleet's server" \
        "$(awk -F'\t' '$2 == "finx" { print $1 }' "$REGISTRY")" "$want"
      [[ $sock == fleet ]] || check "#261 review 9 ($path, $sock server, $order): the live pane still names the live agent" "$(reg_field %2 2)" "livey"
    done
  done
done
sfile "$S1" 4242 777 "$NOWBOOT" %2; jq -c '.tmux.socket = "/tmp/tmux-1/default"' "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/s1.tmp" && mv -f -- "$work/s1.tmp" "$KLEPSYDRA_DIR/fleet/$S1.json"
check "#261 review 9: pane_runs refuses a session in another tmux server's pane of the same id" "$(pane_runs %2 "$S1" && echo runs || echo refused)" "refused"
jq -c ".tmux.socket = \"$fsock\"" "$KLEPSYDRA_DIR/fleet/$S1.json" >"$work/s1.tmp" && mv -f -- "$work/s1.tmp" "$KLEPSYDRA_DIR/fleet/$S1.json"
check "#261 review 9: and accepts it on the fleet's own server" "$(pane_runs %2 "$S1" && echo runs || echo refused)" "runs"
rm -f -- "$KLEPSYDRA_DIR/fleet/$S1.json"
cp -p -- "$work/reg-before-261r8" "$REGISTRY"; with_registry forget_finished "$S1" >/dev/null
# A `fleet done` record has no row; a hand resume of that session keeps it.
SDN=aaaaaaaa-0000-4000-8000-0000000000c4
printf '%s\tdonex\t%s\t%s\t/w\t%s\n' %9 "$work/bc.src" "$SDN" "$(date -Is)" >>"$FLEET_STATE/finished.tsv"
rev SessionStart "$SDN" resume
check "#261 review 7: a resumed session no row names keeps its fleet done record" "$(grep -c -- "$SDN" "$FLEET_STATE/finished.tsv")" "1"
awk -F'\t' -v s="$SDN" '$4 != s' "$FLEET_STATE/finished.tsv" >"$work/fin.tmp" && mv -f -- "$work/fin.tmp" "$FLEET_STATE/finished.tsv"
# A fleet file that will not read says nothing: the recorded finish stays.
with_registry record_finished "$(awk -F'\t' -v s="$SF" '$4 == s { print; exit }' "$REGISTRY")"
cp -p -- "$KLEPSYDRA_DIR/fleet/$SF.json" "$work/sf.bak"; : >"$KLEPSYDRA_DIR/fleet/$SF.json"
forget_resumed "$SF" d
check "#261 review 6: an empty fleet file never drops a recorded finish" "$(fin_d)" "1"
mv -f -- "$work/sf.bak" "$KLEPSYDRA_DIR/fleet/$SF.json"
# A restarted tmux server hands out %4 again: a running agent's row on the finished row's pane id.
SG=aaaaaaaa-0000-4000-8000-0000000000f4
sfile "$SG" 4242 777 "$NOWBOOT" %4
printf '%s\tg\t%s\t%s\t/w\n' %4 "$work/bc.src" "$SG" >>"$REGISTRY"
check "with only finished rows: a warn, no FAIL" "$(bash "$here/doctor.sh" 2>/dev/null | grep -E '^(FAIL|warn) (finished )?agents')" "warn agents: finished, still in panes.tsv: d: fleet doctor --prune"
out=$(bash "$here/doctor.sh" --prune 2>/dev/null); rc=$?
check "--prune drops only the finished row and keeps a backup" \
  "$rc|$(head -1 <<<"$out")|$(cut -f2 "$REGISTRY" | tr '\n' ' ')|$(find "$FLEET_STATE" -maxdepth 1 -name 'panes.tsv.bak-*' | wc -l)|$(grep -c $'\td\t' "$(find "$FLEET_STATE" -maxdepth 1 -name 'panes.tsv.bak-*' | head -1)")" \
  "0|pruned: d|a b c g |1|1"
check "#261 review 3: --prune records each finish before its row goes" "$(grep -c "$SF" "$FLEET_STATE/finished.tsv" 2>/dev/null)" "1"
check "#261 review: --prune says where the backup is" "$(grep -c '^backup: .*panes.tsv.bak-' <<<"$out") $(grep -c 'command not found' <<<"$out")" "1 0"
check "a second --prune finds nothing" "$(bash "$here/doctor.sh" --prune 2>/dev/null)" "nothing to prune: no finished agent's row in panes.tsv"
# #261 review 11: prune_now reads each row's state again under the lock, so a
# row whose session started again since the first look stays.
SR=aaaaaaaa-0000-4000-8000-0000000000ab
cp -p -- "$REGISTRY" "$work/reg-before-r11"
printf '%%4\trerun\t/b\t%s\t/w\n' "$SR" >>"$REGISTRY"
sfile "$SR" 4242 777 "$NOWBOOT" %4
( eval "$(sed -n '/^prune_now() {/,/^}/p' "$here/doctor.sh")"; with_registry prune_now "%4/$SR" >/dev/null 2>&1 )
check "#261 review 11: a row named for pruning whose session runs again stays" "$(grep -c "$SR" "$REGISTRY")" "1"
cp -p -- "$work/reg-before-r11" "$REGISTRY"; rm -f -- "$KLEPSYDRA_DIR/fleet/$SR.json"
# set_pane puts back only the row of that name, once (a stale row of another
# agent can carry the same pane id from a past server).
printf '%%3\tother\t/b\tOTHERSID\t/w\n%%3\tmine\t/b\tNEWSID\t/w\n' >"$work/reg-r11"
REGISTRY=$work/reg-r11 set_pane %3 %1 OLDSID "" mine
check "#261 review 11: set_pane moves only the named row back, the other agent's row listed first" "$(cut -f1,2,4 "$work/reg-r11" | tr '\t\n' ' |')" "%3 other OTHERSID|%1 mine OLDSID|"
# A rollback whose row cannot be put back (the registry lock stays busy)
# retires nothing: both panes stay, and it says so.
printf '%%7\tw1\t/b\tNEWSID\t/w\n' >"$work/reg-r11"
: >"$FLEET_LOG"
# shellcheck disable=SC2329 # rollback_fresh calls retire
out=$(retire() { echo "retired $1"; }; REGISTRY=$work/reg-r11 FLEET_REGISTRY_WAIT=1 while_held "$FLEET_STATE/.registry.lock" rollback_fresh %7 %1 OLDSID "" w1)
check "#261 review 11: a busy lock: nothing is retired, the row is untouched, and an ERROR says both panes stay" \
  "[$out] $(cut -f1,4 "$work/reg-r11") $(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG" | grep -c 'both panes stay running')" "[] %7	NEWSID 1"
out=$(retire() { echo "retired $1"; }; REGISTRY=$work/reg-r11 rollback_fresh %7 %1 OLDSID "" w1)
check "#261 review 11: a free lock: the row goes back first, then the new pane is retired" "[$out] $(cut -f1,4 "$work/reg-r11")" "[retired %7] %1	OLDSID"
check "--prune never touches a lost or running row" "$(diff <(cut -f1-4 "$work/reg-before-220") <(awk -F'\t' '$2 != "g"' "$REGISTRY" | cut -f1-4) && echo same)" "same"
awk -F'\t' '$2 != "g"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
find "$FLEET_STATE" -maxdepth 1 -name 'panes.tsv.bak-*' -delete; rm -f "$KLEPSYDRA_DIR/fleet/$SF.json" "$KLEPSYDRA_DIR/fleet/$SG.json"
# #261 review 2: a finish is recorded on first sight, so it holds after the
# session's file is gone (klepsydra keeps an ended file a day).
SD=aaaaaaaa-0000-4000-8000-0000000000f5
sfile "$SD" 4242 777 "$NOWBOOT" %7; ended "$SD"
printf '%s\tfin\t%s\t%s\t/w\n' %7 "$work/bc.src" "$SD" >>"$REGISTRY"
bash "$here/doctor.sh" >/dev/null 2>&1
rm -f -- "$KLEPSYDRA_DIR/fleet/$SD.json"
check "#261 review 2: a finished row stays finished once its session's file is gone" \
  "$(row_state %7 "$SD") | $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): fin' | sed 's/ (.*//')" "finished | finished: fin"
# A recorded finish gives way to the session's own file while it exists: one
# resumed under the same id, then stopped by a shutdown, is gone, not finished.
SRS=aaaaaaaa-0000-4000-8000-0000000000e8
sfile "$SRS" 4242 777 "$NOWBOOT" %6; ended "$SRS"
printf '%s\tres\t%s\t%s\t/w\n' %6 "$work/bc.src" "$SRS" >>"$REGISTRY"
bash "$here/doctor.sh" >/dev/null 2>&1
sfile "$SRS" 4242 777 "$NOWBOOT" %6; ended "$SRS" gone
check "#261 review 3: a resumed session that a shutdown stopped is gone, though its finish was recorded" \
  "$(grep -c "$SRS" "$FLEET_STATE/finished.tsv") $(row_state %6 "$SRS") | $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): res' | sed 's/ (.*//')" "1 gone | would recover: res"
awk -F'\t' '$2 != "res"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SRS.json"
# Paused when its session had ended with /exit, then unpaused: recover launches it.
FLEET_PAUSED=$work/p2.tsv bash "$here/pause.sh" pause fin because >/dev/null 2>&1
FLEET_PAUSED=$work/p2.tsv bash "$here/pause.sh" unpause fin >/dev/null 2>&1
check "#261 review 2: a paused, then unpaused, finished agent is relaunched by recover" \
  "$(row_state %7 "$SD") | $(rec --dry-run --no-orchestrator | grep -E '^(finished|would recover): fin' | sed 's/ (.*//')" "gone | would recover: fin"
# The real recover of that unpaused agent, with a stub launch: a launch that
# fails keeps the unpause, one that starts the agent (and repoints its row, as
# launch.sh does) clears it, and its brief says it was paused.
NEWS=aaaaaaaa-0000-4000-8000-0000000000e9
cat >"$work/launch-up.sh" <<EOF
#!/usr/bin/env bash
cp -- "\$2" "$work/up-brief"
[[ -e "$work/up-fail" ]] && exit 1
awk -F'\t' -v OFS='\t' '\$2 == "fin" { \$1 = "%95"; \$4 = "$NEWS" } 1' "$REGISTRY" >"$work/up.tmp" && mv -f -- "$work/up.tmp" "$REGISTRY"
echo "pane=%95 session=$NEWS account=x avail=1MiB brief=started"
EOF
chmod +x "$work/launch-up.sh"
touch "$work/up-fail"
LAUNCH="$work/launch-up.sh" FLEET_STAGGER_S=0 bash "$here/recover.sh" --no-orchestrator >/dev/null 2>&1
check "#261 review 3: a failed relaunch of an unpaused agent keeps its unpause" "$(cut -f1 "$FLEET_STATE/unpaused.tsv")" "fin"
rm -f -- "$work/up-fail"
LAUNCH="$work/launch-up.sh" FLEET_STAGGER_S=0 bash "$here/recover.sh" --no-orchestrator >/dev/null 2>&1
check "#261 review 3: a relaunch that starts it clears the unpause, and its brief says it was paused" \
  "$(grep -c . "$FLEET_STATE/unpaused.tsv") $(grep -c 'set aside with fleet pause' "$work/up-brief") $(awk -F'\t' '$2 == "fin" { print $4 }' "$REGISTRY")" "0 1 $NEWS"
awk -F'\t' '$2 != "fin"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
rm -f -- "$FLEET_STATE/finished.tsv" "$FLEET_STATE/unpaused.tsv" "$work/p2.tsv"
# The successor is read from the fleet's own sessions: one with the same pane
# id on another tmux server neither hides it nor stands in for it.
SX=aaaaaaaa-0000-4000-8000-0000000000f6 SY=aaaaaaaa-0000-4000-8000-0000000000f7 SZ=aaaaaaaa-0000-4000-8000-0000000000f8
sfile "$SX" 4242 777 "$NOWBOOT" %8; ended "$SX" clear
sfile "$SY" 4242 777 "$NOWBOOT" %8
jq -c -n '{v: 1, session_id: "x", ended: null, claude: {pid: 4242, start: 777}, host: {boot: "11111111-1111-4111-8111-111111111111"}, tmux: {pane: "%8", socket: "/tmp/tmux-1/default"}}' >"$KLEPSYDRA_DIR/fleet/$SZ.json"
printf '%s\tcl\t%s\t%s\t/w\n' %8 "$work/bc.src" "$SX" >>"$REGISTRY"
check "#261 review 2: a /clear's successor is found beside a same-id pane on another server" "$(row_state %8 "$SX")" "running"
check "#261 review 2: and the row is never paused while it runs" "$(bash "$here/pause.sh" pause cl x 2>&1 | grep -c '^error:.*still runs')" "1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SY.json"
check "#261 review 2: the other server's session alone is no successor" "$(row_state %8 "$SX")" "gone"
printf '%s\tnosid\t%s\n' %8 "$work/bc.src" >>"$REGISTRY"
sfile "$SY" 4242 777 "$NOWBOOT" %8
check "#261 review 2: a row with no session id has no successor" "$(row_state %8 "")" "gone"
awk -F'\t' '$2 != "cl" && $2 != "nosid"' "$REGISTRY" >"$work/reg.tmp" && mv -f -- "$work/reg.tmp" "$REGISTRY"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SX.json" "$KLEPSYDRA_DIR/fleet/$SY.json" "$KLEPSYDRA_DIR/fleet/$SZ.json"

echo "recover: the orchestrator"
# After a power cut nothing runs: the earlier checks' live sessions go.
rm -f "$KLEPSYDRA_DIR/fleet/$SA.json" "$KLEPSYDRA_DIR/fleet/$SB.json" "$KLEPSYDRA_DIR/fleet/$SC.json"
: >"$work/rec.log"; : >"$REGISTRY"
SH=aaaaaaaa-0000-4000-8000-0000000000aa SN=aaaaaaaa-0000-4000-8000-0000000000bb
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"
sfile "$SN" 4242 777 "$OLDBOOT" %0 5   # an older session that also sat in %0
sfile "$SH" 4242 777 "$OLDBOOT" %0 9
printf 'handoff\n' >"$work/HEPH.md"; touch -d '2026-10-28 17:00 UTC' "$work/HEPH.md"
{ jq -nc '{type: "user", message: {content: "before the handoff"}, timestamp: "2026-10-28T16:00:00.000Z"}'
  jq -nc '{type: "user", message: {content: "AJ: move InteFL to Friday"}, timestamp: "2026-10-28T17:05:00.000Z"}'
  jq -nc '{type: "user", message: {content: "<task-notification>x</task-notification>"}, timestamp: "2026-10-28T17:06:00.000Z"}'
  jq -nc '{type: "user", isMeta: true, message: {content: "meta"}, timestamp: "2026-10-28T17:07:00.000Z"}'
  jq -nc '{type: "user", message: {content: [{type: "tool_result"}]}, timestamp: "2026-10-28T17:08:00.000Z"}'
  jq -nc '{type: "user", message: {content: "AJ: and ping Dima"}, timestamp: "2026-10-28T17:09:00.000Z"}'
} >"$FLEET_PROJECTS/p/$SH.jsonl"
out=$(FLEET_HEPH="$work/HEPH.md" rec)
check "the orchestrator is relaunched without worker settings, on the default account" \
  "$(cut -d' ' -f2- "$work/rec.log")" "heph settings= account=$FLEET_DEFAULT_CONFIG"
check "its note names HEPH.md and holds AJ's messages since it was written, nothing else" \
  "$(grep -c "Read $work/HEPH.md first" "$work/rec-heph.txt") $(grep '^- ' "$work/rec-heph.txt" | tr '\n' '|')" "1 - AJ: move InteFL to Friday|- AJ: and ping Dima|"
check "and orchestrator.pane follows it" "$(cat "$FLEET_STATE/orchestrator.pane")" "$(tail -1 <<<"$out" | grep -o '%[0-9]*')"
check "and orchestrator.session records its session" "$(cat "$FLEET_STATE/orchestrator.session")" "x"
# #625: recover always leaves a Heph. With no orchestrator on record he starts
# fresh, and his note says so instead of naming a session he replaces.
mv -f -- "$FLEET_STATE/orchestrator.pane" "$work/opane.bak"; rm -f "$FLEET_STATE/orchestrator.session"; : >"$work/rec.log"
check "#625: with no orchestrator on record, a dry run says Heph starts fresh" "$(FLEET_HEPH="$work/HEPH.md" rec --dry-run | tr '\n' '|')" "would start: orchestrator (a new session)|"
out=$(FLEET_HEPH="$work/HEPH.md" rec)
check "#625: and the run starts him, saying started" "$(cut -d' ' -f2 "$work/rec.log") $(tail -1 <<<"$out" | sed 's/%[0-9]*/%N/')" "heph started: orchestrator -> %N"
check "#625: his note is a new session's: no session to replace, HEPH.md first" \
  "$(grep -c 'is you, in a new session\. Read' "$work/rec-heph.txt") $(grep -c 'you replace it' "$work/rec-heph.txt") $(grep -c "Read $work/HEPH.md first" "$work/rec-heph.txt")" "1 0 1"
# A recorded Heph whose session ended cleanly left nothing cut off: he starts fresh too.
rm -f -- "$work/opane.bak"; printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
check "#625: a recorded Heph cut off mid-work is recovered" "$(FLEET_HEPH="$work/HEPH.md" rec --dry-run)" "would recover: orchestrator (session $SH, 2 messages since HEPH.md)"
ended "$SH"
check "#625: one whose session ended cleanly starts fresh" "$(FLEET_HEPH="$work/HEPH.md" rec --dry-run)" "would start: orchestrator (a new session)"
# #625 review: a recorded Heph alive outside the fleet's tmux (no pane) runs:
# recover never starts a second orchestrator beside him.
sfile "$SH" 4242 777 "$NOWBOOT" "?" 9; : >"$work/rec.log"
check "#625 review: a recorded Heph alive outside the fleet's tmux is running, not started again" \
  "$(FLEET_HEPH="$work/HEPH.md" rec | tr '\n' '|')$(wc -l <"$work/rec.log")" "running: orchestrator (session $SH, outside the fleet's tmux)|nothing to recover|0"
sfile "$SH" 4242 777 "$OLDBOOT" %0 9   # cut off again, for the checks below
# #836: an expired login on Heph's folder: recover tries him once more on the
# folder his pick names then, which skips the marked one.
rl_had_b=0; [[ -d $work/cfg-b ]] && rl_had_b=1
login a; login b
cat >"$work/launch-login.sh" <<EOF
#!/usr/bin/env bash
printf '%s account=%s\n' "\$1" "\${FLEET_ACCOUNT:-}" >>"$work/rec.log"
if [[ -e \$FLEET_ACCOUNT/expired ]]; then
  . "$here/lib.sh"; mark_login_expired "\$FLEET_ACCOUNT" 2>/dev/null
  echo "pane=none session=x account=\$FLEET_ACCOUNT avail=1MiB brief=login-expired"; exit 1
fi
echo "pane=%960 session=heph-login account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
chmod +x "$work/launch-login.sh"
touch "$work/cfg-b/expired"; : >"$work/rec.log"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
out=$(LAUNCH="$work/launch-login.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#836: an expired login on Heph's folder: recover starts him on the other one, and records it" \
  "$(tr '\n' '|' <"$work/rec.log")$(tail -1 <<<"$out") $(cat "$FLEET_STATE/orchestrator.config")" \
  "heph account=$work/cfg-b|heph account=$work/cfg-a|recovered: orchestrator -> %960 $work/cfg-a"
touch "$work/cfg-a/expired"; : >"$work/rec.log"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
out=$(LAUNCH="$work/launch-login.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#836: with every folder expired: one try, NOT STARTED with the command, his records untouched" \
  "$(tr '\n' '|' <"$work/rec.log")$(tail -1 <<<"$out") $(cat "$FLEET_STATE/orchestrator.pane")" \
  "heph account=$work/cfg-a|recovered: orchestrator -> NOT STARTED (the login on $work/cfg-a expired: claude auth login) %0"
# A worker too: its first pick expired (not yet marked), one more try on the other.
printf '%s\tlw\t%s\t%s\t/w\n' %961 "$work/ba.src" "$SB" >"$REGISTRY"
rm -rf -- "${FLEET_STATE:?}/login-expired" "$work/cfg-b/expired"; : >"$work/rec.log"
out=$(LAUNCH="$work/launch-login.sh" FLEET_STAGGER_S=0 bash "$here/recover.sh" --no-orchestrator 2>/dev/null)
check "#836: a worker whose folder's login expired is started on the other" \
  "$(tr '\n' '|' <"$work/rec.log")$(head -1 <<<"$out")" "lw account=$work/cfg-a|lw account=$work/cfg-b|recovered: lw -> %960"
# #836 review 2: its first pick expires while the other is already marked: the
# pick after it is a marked folder, so no second launch.
rm -rf -- "${FLEET_STATE:?}/login-expired"; mark_login_expired "$work/cfg-b" 2>/dev/null
printf '%s\tlw\t%s\t%s\t/w\n' %961 "$work/ba.src" "$SB" >"$REGISTRY"
touch "$work/cfg-a/expired"; : >"$work/rec.log"
out=$(LAUNCH="$work/launch-login.sh" FLEET_STAGGER_S=0 bash "$here/recover.sh" --no-orchestrator 2>/dev/null)
check "#836 review 2: a worker whose pick expires with the other folder marked is launched once, NOT STARTED" \
  "$(tr '\n' '|' <"$work/rec.log")$(head -1 <<<"$out")" "lw account=$work/cfg-a|recovered: lw -> NOT STARTED (the login on $work/cfg-a expired: claude auth login)"
# #836 review: every folder already marked: each recover (each keepalive pass)
# opens no pane and logs no new ERROR; AJ was told once, when each was marked.
mark_login_expired "$work/cfg-a" 2>/dev/null; mark_login_expired "$work/cfg-b" 2>/dev/null
: >"$work/rec.log"; : >"$FLEET_LOG"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
out=$(LAUNCH="$work/launch-login.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#836 review: every folder marked: no launch, the worker and Heph NOT STARTED with the command, no ERROR" \
  "$(wc -l <"$work/rec.log") $(grep -c "NOT STARTED (the login on $work/cfg-a expired: claude auth login)" <<<"$out") $(jq -r 'select(.level == "ERROR") | .message' "$FLEET_LOG" | wc -l)" "0 2 0"
logout a; logout b; rm -rf -- "${FLEET_STATE:?}/login-expired" "$work/cfg-a/expired" "$work/cfg-b/expired" "${FLEET_DEFAULT_JSON:?}" "$work/cfg-b/.claude.json"
(( rl_had_b )) || rm -rf -- "${work:?}/cfg-b"
: >"$REGISTRY"; : >"$work/rec.log"; printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
# #836: heph_asks leaves out the fleet's own prompts (an earlier recover's note, the continue message, ...).
SQ=aaaaaaaa-0000-4000-8000-0000000000a9
for c in "Fresh start: the orchestrator (Heph) was stopped" "Fresh start: the orchestrator was stopped" \
  "Urgent: Heph's account has under 30% room left." "Urgent: the orchestrator's account has under 30% room left." "The usage limit has reset. Continue from where you stopped" \
  "Rotation (klepsydra#444): your last request carried" "[fleet schedule: vip] VIP mail" \
  "keepalive: 3 items open, room on RIT, nothing running: pick up next" "keepalive (again, 30 min unanswered): 3 items open, room on RIT, nothing running: pick up next" "AJ: keep this one"; do
  jq -nc --arg c "$c" '{type: "user", message: {content: $c}, timestamp: "2026-10-28T17:30:00.000Z"}'
done >"$FLEET_PROJECTS/p/$SQ.jsonl"
check "#836: heph_asks keeps AJ's typed message and drops the fleet's own prompts" "$(heph_asks "$SQ" "$work/HEPH.md")" "- AJ: keep this one"
# #836 review: twenty worker reports and fleet delegate's notes push out no ask of
# AJ's, and a sentence of his that only starts like one is kept.
{
  jq -nc '{type: "user", message: {content: "merge 812 once green"}, timestamp: "2026-10-28T17:30:00.000Z"}'
  for i in $(seq 1 20); do
    jq -nc --arg c "w$i finished: PR #9$i opened, CI green" '{type: "user", message: {content: $c}, timestamp: "2026-10-28T17:31:00.000Z"}'
  done
  for c in "w21 finished (see /x/queue.md)" "[fleet delegate] d1 engine=agy status=ok answer=/x" \
    "The last face's session crons record did not read, so none joined" "the build finished: ship it" "keepalive is too chatty" \
    "Deploy finished: should I merge?" "CI finished: red again, why?" "keepalive: why so noisy"; do
    jq -nc --arg c "$c" '{type: "user", message: {content: $c}, timestamp: "2026-10-28T17:32:00.000Z"}'
  done
} >"$FLEET_PROJECTS/p/$SQ.jsonl"
# The reports' names are the fleet's (done-reports.tsv); "Deploy" and "CI" are no worker.
for i in $(seq 1 21); do printf '1\tw%s\t%%1\tsent\tr\n' "$i"; done >"$work/hq-dr.tsv"
check "#836 review: worker reports and delegate notes are the fleet's; AJ's asks stay, look-alikes too" \
  "$(DONE_REPORTS="$work/hq-dr.tsv" heph_asks "$SQ" "$work/HEPH.md" | tr '\n' '|')" \
  "- merge 812 once green|- the build finished: ship it|- keepalive is too chatty|- Deploy finished: should I merge?|- CI finished: red again, why?|- keepalive: why so noisy|"
# #216, #229 review: with the fleet's session already running, the relaunched
# Heph opens behind and AJ stays where he is.
cat >"$work/launch-recfwd.sh" <<EOF
#!/usr/bin/env bash
np=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t fleet: 'sleep 600')
echo "pane=\$np session=x account=x avail=1MiB brief=started"
EOF
chmod +x "$work/launch-recfwd.sh"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; rm -f "$FLEET_STATE/orchestrator.session"
# AJ on another window than the lost orchestrator's pane (a viewer of that one follows him, #773).
seen=$(t new-window -P -F '#{pane_id}' -t fleet: 'sleep 600')
LAUNCH="$work/launch-recfwd.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" >/dev/null 2>&1
nh=$(cat "$FLEET_STATE/orchestrator.pane")
check "#229 review: a recover into a running session leaves AJ's window in view" "$(t display -p -t fleet: '#{pane_id}')" "$seen"
t kill-window -t "$nh" 2>/dev/null; t kill-window -t "$seen" 2>/dev/null
# #773: AJ watching the lost orchestrator's pane follows the relaunched one.
vdo=$(t new-window -P -F '#{pane_id}' -t fleet: 'sleep 600')
printf '%s\n' "$vdo" >"$FLEET_STATE/orchestrator.pane"
LAUNCH="$work/launch-recfwd.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" >/dev/null 2>&1
nh=$(cat "$FLEET_STATE/orchestrator.pane")
check "#773: a recover while AJ watches the lost orchestrator's pane brings the new one into view" "$([[ $nh != "$vdo" ]] && echo relaunched) $(t display -p -t fleet: '#{pane_id}')" "relaunched $nh"
t kill-window -t "$nh" 2>/dev/null; t kill-window -t "$vdo" 2>/dev/null
# Review 2: a stale record naming a worker's pane (ids reused after a restart) never takes AJ off it.
vbefore=$(t list-panes -s -t fleet -F '#{pane_id}' | sort)
vwk=$(t new-window -P -F '#{pane_id}' -t fleet: 'sleep 600')
printf '%s\tvwk\t%s\t%s\t/w\n' "$vwk" "$work/ba.src" "$SB" >"$REGISTRY"
printf '%s\n' "$vwk" >"$FLEET_STATE/orchestrator.pane"
LAUNCH="$work/launch-recfwd.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" >/dev/null 2>&1
check "#773 review 2: a recover whose stale record names the worker AJ watches leaves him on it" "$(t display -p -t fleet: '#{pane_id}')" "$vwk"
comm -13 <(printf '%s\n' "$vbefore") <(t list-panes -s -t fleet -F '#{pane_id}' | sort) | while read -r vp; do t kill-pane -t "$vp" 2>/dev/null; done
: >"$REGISTRY"; printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"
# From a cold start (no fleet session) Heph comes forward, unless AJ moved meanwhile.
cat >"$work/launch-cold.sh" <<EOF
#!/usr/bin/env bash
if tmux -L "$FLEET_SOCK" has-session -t coldrec 2>/dev/null; then
  [[ -e "$work/cold.move" ]] && tmux -L "$FLEET_SOCK" new-window -t coldrec: 'sleep 600' # AJ opens another
  np=\$(tmux -L "$FLEET_SOCK" new-window -d -P -F '#{pane_id}' -t coldrec: 'sleep 600')
else
  np=\$(tmux -L "$FLEET_SOCK" new-session -d -s coldrec -P -F '#{pane_id}' 'sleep 600')
fi
echo "pane=\$np session=x account=x avail=1MiB brief=started"
EOF
chmod +x "$work/launch-cold.sh"
for moved in 0 1; do
  (( moved )) && touch "$work/cold.move"
  printf '%s\tcw\t%s\t%s\t/w\n' %990 "$work/ba.src" "$SB" >"$REGISTRY"
  printf '%%989\n' >"$FLEET_STATE/orchestrator.pane"; rm -f "$FLEET_STATE/orchestrator.session"
  FLEET_SESSION=coldrec LAUNCH="$work/launch-cold.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" >/dev/null 2>&1
  nh=$(cat "$FLEET_STATE/orchestrator.pane")
  if (( moved )); then
    check "#229 review: from a cold start, a move during recover keeps Heph behind" "$(t display -p -t coldrec: '#{pane_id}' | grep -cx -- "$nh") $(t list-windows -t coldrec | wc -l)" "0 3"
  else
    check "#229 review: from a cold start, nothing moved: the recovered Heph is the window in view" "$(t display -p -t coldrec: '#{pane_id}')" "$nh"
  fi
  t kill-session -t coldrec 2>/dev/null
done
rm -f "$work/cold.move"; : >"$REGISTRY"

echo "recover: a relaunched worker that takes the old orchestrator pane is not Heph"
SW=aaaaaaaa-0000-4000-8000-0000000000c1 SNEW=aaaaaaaa-0000-4000-8000-0000000000c2
: >"$work/rec.log"; rm -f "$FLEET_STATE/orchestrator.session"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"
sfile "$SW" 4242 777 "$OLDBOOT" %7
printf '%s\tw\t%s\t%s\t/w\n' %7 "$work/ba.src" "$SW" >"$REGISTRY"
cat >"$work/launch-steal.sh" <<STEAL
#!/usr/bin/env bash
printf '%s\n' "\$1" >>"$work/rec.log"
if [[ \$1 == w ]]; then
  jq -c -n '{v: 1, session_id: "x", started_at: 99, ended: null, claude: {pid: 4242, start: 777}, host: {boot: "$NOWBOOT"}, tmux: {pane: "%0"}}' >"$KLEPSYDRA_DIR/fleet/$SNEW.json"
  echo "pane=%0 session=$SNEW account=x avail=1MiB brief=started"
else
  echo "pane=%950 session=heph-new account=x avail=1MiB brief=started"
fi
STEAL
out=$(LAUNCH="$work/launch-steal.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "the worker takes %0 and Heph is still relaunched" "$(tr '\n' '|' <<<"$out")" "recovered: w -> %0|recovered: orchestrator -> %950|"
check "Heph's records follow the new Heph" "$(cat "$FLEET_STATE/orchestrator.pane") $(cat "$FLEET_STATE/orchestrator.session")" "%950 heph-new"
rm -f "$KLEPSYDRA_DIR/fleet/$SNEW.json"

echo "recover: only a brief that started a turn is called recovered (#1276)"
SOH=aaaaaaaa-0000-4000-8000-0000000000f8 SOW=aaaaaaaa-0000-4000-8000-0000000000f9 SNU=aaaaaaaa-0000-4000-8000-0000000000fa
# launch.sh as far as recover sees it: what it answers for AGENT is in und.AGENT ("BRIEF alive|gone|bare"; empty: no
# pane). A worker's row moves to the new pane and session. "alive" has a session file, "bare" only a claude in its pane.
cat >"$work/launch-und.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$1" >>"$work/rec.log"
read -r brief how <"$work/und.\$1" || exit 1
pane=%960; [[ \$how == bare ]] && pane=\$(cat "$work/und.pane")
[[ \$1 == w ]] && printf '%s\tw\t%s\t%s\t/w\t%s\n' "\$pane" "$work/ba.src" "$SNU" "$work/cfg-new" >"$REGISTRY"
[[ \$how == alive ]] && jq -c -n --arg p "\$pane" '{v: 1, session_id: "x", started_at: 1, ended: null, claude: {pid: 4242, start: 777}, host: {boot: "$NOWBOOT"}, tmux: {pane: \$p}}' >"$KLEPSYDRA_DIR/fleet/$SNU.json"
echo "pane=\$pane session=$SNU account=x avail=1MiB brief=\$brief"
EOF
und() { # AGENT ANSWER: one recover of AGENT (w or heph); sets OUT, RC, EV (the events logged) and AT (its record after)
  local who=$1 opts=()
  rm -f "$KLEPSYDRA_DIR/fleet/$SNU.json"; : >"$REGISTRY"; : >"$FLEET_LOG"
  if [[ -n $2 ]]; then printf '%s\n' "$2" >"$work/und.$1"; else : >"$work/und.$1"; fi
  printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SOH" >"$FLEET_STATE/orchestrator.session"
  sfile "$SOH" 4242 779 "$OLDBOOT" %0
  if [[ $who == w ]]; then
    opts=(--no-orchestrator); sfile "$SOW" 4242 779 "$OLDBOOT" %7
    printf '%s\tw\t%s\t%s\t/w\t%s\n' %7 "$work/ba.src" "$SOW" "$work/cfg-old" >"$REGISTRY"
  fi
  OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" "${opts[@]}" 2>/dev/null); RC=$?
  EV=$(jq -r 'select(.event | startswith("fleet.recover.")) | select(.event != "fleet.recover.ran")
    | "\(.level) \(.event | ltrimstr("fleet.recover."))" + (if .session_gone then " gone=\(.session_gone)" else "" end)' "$FLEET_LOG" | paste -sd'+')
  if [[ $who == w ]]; then AT=$(cut -f1,4,6 "$REGISTRY" | tr '\t' ' ')
  else AT="$(cat "$FLEET_STATE/orchestrator.pane") $(cat "$FLEET_STATE/orchestrator.session")"; fi
}
und heph "started alive"
check "#1276: the orchestrator's brief started a turn: recovered, exit 0" "$OUT|$RC|$EV|$AT" "recovered: orchestrator -> %960|0|INFO recovered|%960 $SNU"
und heph "NOT-DELIVERED gone"
check "#1276: his brief not delivered, his session gone: NOT STARTED, exit 1, never logged as recovered, his records on the session that worked" \
  "$OUT|$RC|$EV|$AT" "recovered: orchestrator -> NOT STARTED (his brief was not delivered, and his session is gone)|1|ERROR brief_not_delivered gone=yes|%0 $SOH"
und heph "NOT-DELIVERED alive"
check "#1276: his brief not delivered, but he runs: not recovered, exit 1, his records on the pane that runs him" \
  "$OUT|$RC|$EV|$AT" "not recovered: orchestrator (%960 runs, but his brief has started no turn)|1|ERROR brief_not_delivered gone=no|%960 $SNU"
: >"$work/rec.log"
OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null); RC=$?
check "#1276: the next recover finds him running, starts no second one, exit 0" "$(head -1 <<<"$OUT")|$RC|$(wc -l <"$work/rec.log")" "running: orchestrator (%960)|0|0"
unp=$(t new-window -d -P -F '#{pane_id} #{pane_pid}' -t fleet: "exec env KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION=$SNU sleep 600"); printf '%s\n' "${unp% *}" >"$work/und.pane"
undp=$FLEET_PROC/${unp#* }; mkdir -p "$undp"
printf '%s\0' claude --session-id "$SNU" >"$undp/cmdline"
und heph "NOT-DELIVERED bare"
check "#1276: no hook has written his file yet: his pane's command line says he runs" "$OUT|$RC|$EV" \
  "not recovered: orchestrator (${unp% *} runs, but his brief has started no turn)|1|ERROR brief_not_delivered gone=no"
: >"$work/rec.log"
OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null); RC=$?
check "#1276: the next recover sees him by his pane, starts no second one, exit 0" "$(head -1 <<<"$OUT")|$RC|$(wc -l <"$work/rec.log")" \
  "running: orchestrator (${unp% *}, with no session file)|0|0"
printf '%s\n' aaaaaaaa-0000-4000-8000-0000000000fc >"$FLEET_STATE/orchestrator.session"
OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#1276: the same once his /clear gave him a later session: his pane was started for the orchestrator" "$(head -1 <<<"$OUT")|$(wc -l <"$work/rec.log")" \
  "running: orchestrator (${unp% *}, with no session file)|0"
# The watchdog tries again each minute after an exit 1: that must not start one more each time.
und heph ""; echo "NOT-DELIVERED bare" >"$work/und.heph"; : >"$work/rec.log"; printf '4242 1\n' >"$FLEET_STATE/tmux-recover.pending"
undw=""
for _ in 1 2 3; do
  LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" FLEET_JOURNAL=/bin/true FLEET_CRASH_DIR="$work/none" \
    FLEET_INTEROP_PROBE=true WSL_DISTRO_NAME=Test bash "$here/tmux-watch.sh" >/dev/null 2>&1
  undw+="$(wc -l <"$work/rec.log")$([[ -e $FLEET_STATE/tmux-recover.pending ]] && echo pending) "
done
check "#1276: the tmux watchdog's next tries start no second orchestrator, and it is done once he is seen" "$undw" "1pending 1 1 "
rm -f "$FLEET_STATE/tmux-recover.pending" "$FLEET_STATE/tmux-server"*
printf '%s\0' claude --session-id "$SOW" >"$undp/cmdline"
und heph "NOT-DELIVERED bare"
check "#1276: a pane that runs another session is not him" "$RC|$EV" "1|ERROR brief_not_delivered gone=yes"
check "#1276: a pane that runs something else is left open" "$(t display -p -t "${unp% *}" '#{pane_id}' 2>/dev/null)" "${unp% *}"
printf '%s\0' systemd-run --user --scope claude --session-id "$SNU" >"$undp/cmdline"
SNX=aaaaaaaa-0000-4000-8000-0000000000fb; sfile "$SNX" 4242 777 "$NOWBOOT" "${unp% *}"
und w "NOT-DELIVERED bare"
check "#1276: a pane where a session that still runs has its file is left open" "$RC|$EV|$(t list-panes -a -F '#{pane_id}' | grep -cx -- "${unp% *}")" "1|ERROR brief_not_delivered gone=yes|1"
rm -f "$KLEPSYDRA_DIR/fleet/$SNX.json"
und heph "NOT-DELIVERED bare"
check "#1276: a pane still starting its claude is closed, so no second one comes up later, and his records stay on the session that worked" \
  "$OUT|$RC|$EV|$AT|$(t list-panes -a -F '#{pane_id}' | grep -cx -- "${unp% *}")|$(jq -r 'select(.event == "fleet.recover.brief_not_delivered") | .dead' "$FLEET_LOG")" \
  "recovered: orchestrator -> NOT STARTED (his brief was not delivered, and his session is gone)|1|ERROR brief_not_delivered gone=yes|%0 $SOH|0|its pane had not started its claude yet, and was closed"
t kill-pane -t "${unp% *}" 2>/dev/null; rm -rf -- "${undp:?}"
# The fleet's server ended during the launch, and a new one gave the same pane id to something else.
unp=$(t new-window -d -P -F '#{pane_id}' -t fleet: 'exec sleep 600'); printf '%s\n' "$unp" >"$work/und.pane"
und heph "NOT-DELIVERED bare"
check "#1276: a pane this launch did not open is not his, and is left open" \
  "$RC|$EV|$AT|$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$unp")" "1|ERROR brief_not_delivered gone=yes|%0 $SOH|1"
# The same pane as the pane-died hook leaves one: its command shows the saved screen, and its mark says how it ended.
t set -p -t "$unp" @klepsydra_dead "1 its process exited with status 1"; und heph "NOT-DELIVERED bare"
undk=$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$unp")
t set -p -t "$unp" @klepsydra_dead "$(t display -p -t "$unp" '#{pane_pid}') its process exited with status 1"; und heph "NOT-DELIVERED bare"
check "#1276: a crashed pane shown on its saved screen is closed; an old mark on a pane started again is not one" \
  "$undk|$RC|$EV|$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$unp")" "1|1|ERROR brief_not_delivered gone=yes|0"
t kill-pane -t "$unp" 2>/dev/null
# A claude that crashed at its start: tmux keeps its pane on the crash, and no record names it once the old one is back.
undd=$(t new-window -d -P -F '#{pane_id}' -t fleet: "exec env KLEPSYDRA_SESSION=$SNU sleep 600"); t set -p -t "$undd" remain-on-exit on; t send-keys -t "$undd" C-c
for _ in $(seq 50); do [[ $(t display -p -t "$undd" '#{pane_dead}' 2>/dev/null) == 1 ]] && break; sleep 0.1; done
undl=$(t display -p -t "$undd" '#{pane_dead}'); printf '%s\n' "$undd" >"$work/und.pane"
und heph "NOT-DELIVERED bare"
check "#1276: the pane a lost session left on its crash is closed, and the log says how it ended" \
  "$undl|$RC|$EV|$(t list-panes -a -F '#{pane_id}' | grep -cx -- "$undd")|$(jq -r 'select(.event == "fleet.recover.brief_not_delivered") | .dead' "$FLEET_LOG" | cut -c1-11)" \
  "1|1|ERROR brief_not_delivered gone=yes|0|its process"
# A stale record names a worker's pane, and the worker ran /clear: its claude's own id is in no row any more.
und heph "started alive"; rm -f "$KLEPSYDRA_DIR/fleet/$SNU.json"
unp=$(t new-window -d -P -F '#{pane_id} #{pane_pid}' -t fleet: "exec env KLEPSYDRA_AGENT=w KLEPSYDRA_SESSION=$SNX sleep 600")
undp=$FLEET_PROC/${unp#* }; mkdir -p "$undp"; printf '%s\0' claude --session-id "$SNX" >"$undp/cmdline"
sfile "$SOW" 4242 777 "$NOWBOOT" "${unp% *}"; printf '%s\tw\t%s\t%s\t/w\t%s\n' "${unp% *}" "$work/ba.src" "$SOW" "$work/cfg-old" >"$REGISTRY"
printf '%s\n' "${unp% *}" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SOH" >"$FLEET_STATE/orchestrator.session"
OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#1276: a worker's pane is not taken for his after its /clear: he is launched" "$(tr '\n' '|' <<<"$OUT")" "running: w (${unp% *})|recovered: orchestrator -> %960|"
# Launched as a worker, he took over since (fleet handoff --resume): the record names the session that runs there.
rm -f "$KLEPSYDRA_DIR/fleet/$SOW.json" "$KLEPSYDRA_DIR/fleet/$SNU.json"; : >"$REGISTRY"; : >"$work/rec.log"
printf '%s\n' "${unp% *}" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SNX" >"$FLEET_STATE/orchestrator.session"
OUT=$(LAUNCH="$work/launch-und.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#1276: an orchestrator launched under a worker's name is still him by his record: no second one" \
  "$(head -1 <<<"$OUT")|$(wc -l <"$work/rec.log")" "running: orchestrator (${unp% *}, with no session file)|0"
t kill-pane -t "${unp% *}" 2>/dev/null; rm -rf -- "${undp:?}"
und heph "some-new-word gone"
check "#1276: a word launch.sh does not say today is not read as recovered" "$RC|$EV" "1|ERROR brief_not_delivered gone=yes"
und heph ""
check "#1276: no pane at all: NOT STARTED, exit 1, one ERROR" "$OUT|$RC|$EV|$AT" "recovered: orchestrator -> NOT STARTED|1|ERROR launch_failed|%0 $SOH"
und heph "blocked-by-limit alive"
check "#1276: his brief met a usage limit: he has it, so exit 0, and the log says at a limit" "$OUT|$RC|$EV" "recovered: orchestrator -> %960|0|WARN at_limit"
und w "started alive"
check "#1276: a worker's brief started a turn: recovered, exit 0" "$OUT|$RC|$EV|$AT" "recovered: w -> %960|0|INFO recovered|%960 $SNU $work/cfg-new"
und w "NOT-DELIVERED gone"
check "#1276: a worker's brief not delivered, its session gone: NOT STARTED, its row back on the session with the transcript" \
  "$OUT|$RC|$EV|$AT" "recovered: w -> NOT STARTED (its brief was not delivered, and its session is gone)|1|ERROR brief_not_delivered gone=yes|%7 $SOW $work/cfg-old"
und w "NOT-DELIVERED alive"
check "#1276: a worker's brief not delivered, but it runs: not recovered, its row on the pane that runs it" \
  "$OUT|$RC|$EV|$AT" "not recovered: w (%960 runs, but its brief has started no turn)|1|ERROR brief_not_delivered gone=no|%960 $SNU $work/cfg-new"
und w ""
check "#1276: a worker with no pane: NOT STARTED, exit 1, one ERROR" "$OUT|$RC|$EV|$AT" "recovered: w -> NOT STARTED|1|ERROR launch_failed|%7 $SOW $work/cfg-old"
rm -f "$KLEPSYDRA_DIR/fleet/$SNU.json" "$KLEPSYDRA_DIR/fleet/$SOH.json" "$KLEPSYDRA_DIR/fleet/$SOW.json" "$FLEET_STATE/orchestrator.config" "$work/und.w" "$work/und.heph" "$work/und.pane"; : >"$REGISTRY"

echo "recover: the lost orchestrator's session crons join fleet schedule (#444)"
SDH=aaaaaaaa-0000-4000-8000-0000000000c8
sfile "$SDH" 4242 779 "$OLDBOOT" %0
printf '%s\n' "$SDH" >"$FLEET_STATE/orchestrator.session"; printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"
jq -cn --arg s "$SDH" '{session: $s, at: 1, crons: [{id: "vip", schedule: "18 13 * * *", recurring: true, prompt: "VIP mail"},
  {id: "w1", schedule: "*/7 * * * *", recurring: false, prompt: "\u003c\u003cautonomous-loop-dynamic>>"}]}' >"$FLEET_STATE/orchestrator.crons"
: >"$REGISTRY"; : >"$work/rec.log"; rm -f "$FLEET_STATE/schedule.json"
out=$(LAUNCH="$work/launch-steal.sh" FLEET_STAGGER_S=0 FLEET_HEPH="$work/HEPH.md" bash "$here/recover.sh" 2>/dev/null)
check "#444 review: recover adds the session crons the lost one held, a /loop wakeup left out, the record gone" \
  "$(grep -c '^recovered: orchestrator' <<<"$out") $(python3 -I "$here/schedule.py" list --json | jq -c 'map([.id, .cron])') $([[ -e $FLEET_STATE/orchestrator.crons ]] && echo kept || echo gone)" \
  '1 [["cron-vip","18 13 * * *"]] gone'
rm -f "$KLEPSYDRA_DIR/fleet/$SDH.json" "$FLEET_STATE/schedule.json"

echo "recover: a stale orchestrator.session while Heph runs in its pane"
SLIVE=aaaaaaaa-0000-4000-8000-0000000000c3 SDEADH=aaaaaaaa-0000-4000-8000-0000000000c7
sfile "$SDEADH" 4242 778 "$NOWBOOT" %4   # Heph's last session, this server, its process gone
printf '%s\n' "$SDEADH" >"$FLEET_STATE/orchestrator.session"; printf '%%4\n' >"$FLEET_STATE/orchestrator.pane"
sfile "$SLIVE" 4242 777 "$NOWBOOT" %4
: >"$REGISTRY"; : >"$work/rec.log"
out=$(rec)
check "Heph's live session wins over the stale record; nothing launches" "$(tr '\n' '|' <<<"$out")$(wc -l <"$work/rec.log")" "running: orchestrator (%4)|nothing to recover|0"
rm -f "$KLEPSYDRA_DIR/fleet/$SLIVE.json" "$KLEPSYDRA_DIR/fleet/$SDEADH.json"

echo "recover: a pane that still runs a session the row does not name"
SOLD=aaaaaaaa-0000-4000-8000-0000000000c4 SCUR=aaaaaaaa-0000-4000-8000-0000000000c5
sfile "$SOLD" 4242 778 "$NOWBOOT" %8; sfile "$SCUR" 4242 777 "$NOWBOOT" %8   # this server, its process gone (a /clear)
printf '%s\tx\t%s\t%s\t/w\n%s\ty\t%s\t%s\t/w\n' %8 "$work/ba.src" "$SOLD" %9 "$work/gone.src" aaaaaaaa-0000-4000-8000-0000000000c6 >"$REGISTRY"
out=$(rec --no-orchestrator)
check "the row is repaired and no second agent starts; a missing brief is skipped" \
  "$(tr '\n' '|' <<<"$out")$(wc -l <"$work/rec.log") $(cut -f4 "$REGISTRY" | head -1)" \
  "running: x (%8, now session $SCUR)|not recovered: y (brief $work/gone.src is gone)|nothing to recover|0 $SCUR"
sfile "$SOLD" 4242 777 "$OLDBOOT" %8
printf '%s\tx\t%s\t%s\t/w\n' %8 "$work/ba.src" "$SOLD" >"$REGISTRY"; : >"$work/rec.log"
check "a row from an earlier boot is never repaired to a session in its reused pane" "$(rec --no-orchestrator --dry-run | head -1 | cut -d' ' -f1-3)" "would recover: x"
rm -f "$KLEPSYDRA_DIR/fleet/$SOLD.json" "$KLEPSYDRA_DIR/fleet/$SCUR.json"

echo "recover: a live Heph outside orchestrator.pane is never doubled"
SHEPH=aaaaaaaa-0000-4000-8000-0000000000d1
printf '%%3\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
sfile "$SHEPH" 4242 777 "$NOWBOOT" %0
: >"$REGISTRY"; : >"$work/rec.log"
out=$(rec)
check "a live session no record names is not taken for Heph, and no second Heph starts" \
  "$(tr '\n' '|' <<<"$out")$(wc -l <"$work/rec.log") $(cat "$FLEET_STATE/orchestrator.pane")" \
  "not recovered: orchestrator (1 live sessions in the fleet belong to no agent and none is on record as the orchestrator; write its pane to orchestrator.pane)|nothing to recover|0 %3"
printf '%s\n' "$SHEPH" >"$FLEET_STATE/orchestrator.session"
check "the session on record is Heph wherever it runs; the pane record follows him" \
  "$(rec | head -1) $(cat "$FLEET_STATE/orchestrator.pane")" "running: orchestrator (%0) %0"
printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"; printf '%%3\n' >"$FLEET_STATE/orchestrator.pane"
check "the caller is Heph when it is a Claude session in the fleet's tmux" \
  "$(CLAUDECODE=1 TMUX_PANE=%6 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec --dry-run | head -1)" "running: orchestrator (%6)"
SOTHER=aaaaaaaa-0000-4000-8000-0000000000d2
sfile "$SOTHER" 4242 777 "$NOWBOOT" %5
printf '%s\n' "$SHEPH" >"$FLEET_STATE/orchestrator.session"
check "of two, the one on record is Heph" "$(rec --dry-run | head -1)" "running: orchestrator (%0)"
check "a Claude session that is not Heph running recover leaves the records alone" \
  "$(CLAUDECODE=1 TMUX_PANE=%5 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec | head -1) $(cat "$FLEET_STATE/orchestrator.session")" "running: orchestrator (%0) $SHEPH"
printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"; printf '%%3\n' >"$FLEET_STATE/orchestrator.pane"
out=$(rec)
check "two live sessions that are no agent's: Heph is not launched" \
  "$(head -1 <<<"$out") $(wc -l <"$work/rec.log")" \
  "not recovered: orchestrator (2 live sessions in the fleet belong to no agent and none is on record as the orchestrator; write its pane to orchestrator.pane) 0"
# #269 verify: a finished agent's open pane is no stranger: with Heph gone, he is relaunched.
rm -f "$KLEPSYDRA_DIR/fleet/$SHEPH.json"
check "#269 verify: without finished.tsv, the finished agent's live session leaves Heph unsure (the control)" \
  "$(rec --dry-run | grep -c '^not recovered: orchestrator')" "1"
printf '%%7\tdone-agent\t%s\t%s\t/w\t\t2026-11-02T20:00:00-05:00\n' "$work/brief.src" "$SOTHER" >"$FLEET_STATE/finished.tsv"
check "#1206 (r4): a finished agent resumed in another pane does not leave Heph unsure either" \
  "$(rec --dry-run | grep -c '^not recovered: orchestrator') $(rec --dry-run | grep -c 'orchestrator')" "0 1"
: >"$FLEET_STATE/finished.tsv"
check "#269 verify 3: an empty finished.tsv (the probe makes one) changes nothing" \
  "$(rec --dry-run | grep -c '^not recovered: orchestrator')" "1"
printf '%%5\tdone-agent\t%s\t%s\t/w\t\t2026-11-02T20:00:00-05:00\n' "$work/brief.src" "$SOTHER" >"$FLEET_STATE/finished.tsv"
check "#269 verify: listed in finished.tsv, it no longer does, and Heph would be recovered" \
  "$(rec --dry-run | grep -c '^not recovered: orchestrator') $(rec --dry-run | grep -c 'orchestrator')" "0 1"
printf '%%3\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
check "#269 verify 3: the finished agent running fleet recover in its own pane is not taken for Heph" \
  "$(CLAUDECODE=1 TMUX_PANE=%5 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec --dry-run | grep -c 'running: orchestrator (%5)') $(cat "$FLEET_STATE/orchestrator.session")" "0 $SH"
printf '%s\n' "$SOTHER" >"$FLEET_STATE/orchestrator.session"
check "#269 verify 3: nor is a record naming the finished agent's session" \
  "$(rec --dry-run | grep -c "session $SOTHER")" "0"
printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
rm -f "$FLEET_STATE/finished.tsv"
rm -f "$KLEPSYDRA_DIR/fleet/$SOTHER.json"
sfile "$SHEPH" 4242 777 "$NOWBOOT" %0 # live again, as the cases below expect

echo "recover: a row is repaired only to a session alive before any launch"
SA1=aaaaaaaa-0000-4000-8000-0000000000d3 SB1=aaaaaaaa-0000-4000-8000-0000000000d4 SNEWA=aaaaaaaa-0000-4000-8000-0000000000d5
sfile "$SA1" 4242 777 "$OLDBOOT" %1; sfile "$SB1" 4242 777 "$OLDBOOT" %2
printf '%s\ta\t%s\t%s\t/w\n%s\tb\t%s\t%s\t/w\n' %1 "$work/ba.src" "$SA1" %2 "$work/bb.src" "$SB1" >"$REGISTRY"
cat >"$work/launch-takes2.sh" <<TAKES
#!/usr/bin/env bash
printf '%s\n' "\$1" >>"$work/rec.log"
if [[ \$1 == a ]]; then
  jq -c -n '{v: 1, session_id: "x", started_at: 50, ended: null, claude: {pid: 4242, start: 777}, host: {boot: "$NOWBOOT"}, tmux: {pane: "%2"}}' >"$KLEPSYDRA_DIR/fleet/$SNEWA.json"
  echo "pane=%2 session=$SNEWA account=x avail=1MiB brief=started"
else
  echo "pane=%7 session=b-new account=x avail=1MiB brief=started"
fi
TAKES
: >"$work/rec.log"
out=$(LAUNCH="$work/launch-takes2.sh" FLEET_STAGGER_S=0 bash "$here/recover.sh" --no-orchestrator 2>/dev/null)
check "a worker relaunched into a later row's pane does not swallow that row" "$(tr '\n' '|' <<<"$out")" "recovered: a -> %2|recovered: b -> %7|"
rm -f "$KLEPSYDRA_DIR/fleet/$SNEWA.json" "$KLEPSYDRA_DIR/fleet/$SA1.json" "$KLEPSYDRA_DIR/fleet/$SB1.json"
SW0=aaaaaaaa-0000-4000-8000-0000000000d6
sfile "$SW0" 4242 777 "$OLDBOOT" %0
printf '%s\tw\t%s\t%s\t/w\n' %0 "$work/ba.src" "$SW0" >"$REGISTRY"
printf '%s\n' "$SHEPH" >"$FLEET_STATE/orchestrator.session"
: >"$work/rec.log"; rm -f "$work/rec.n"
out=$(rec)
check "Heph in a worker row's old pane is never repaired into that row" "$(tr '\n' '|' <<<"$out")" "recovered: w -> %901|running: orchestrator (%0)|"
rm -f "$KLEPSYDRA_DIR/fleet/$SHEPH.json" "$KLEPSYDRA_DIR/fleet/$SW0.json"; : >"$REGISTRY"

echo "recover: a session on another tmux server is never taken for a row"
SX=aaaaaaaa-0000-4000-8000-0000000000d7 SAJ=aaaaaaaa-0000-4000-8000-0000000000d8
sfile "$SX" 4242 778 "$NOWBOOT" %3
jq -c -n '{v: 1, session_id: "x", started_at: 1, ended: null, claude: {pid: 4242, start: 777}, host: {boot: "'"$NOWBOOT"'"}, tmux: {pane: "%3", socket: "/tmp/tmux-1001/default"}}' >"$KLEPSYDRA_DIR/fleet/$SAJ.json"
printf '%s\tw\t%s\t%s\t/w\n' %3 "$work/ba.src" "$SX" >"$REGISTRY"
check "AJ's own session in pane %3 of his tmux is not worker w's" "$(rec --no-orchestrator --dry-run | head -1 | cut -d' ' -f1-3)" "would recover: w"
rm -f "$KLEPSYDRA_DIR/fleet/$SX.json" "$KLEPSYDRA_DIR/fleet/$SAJ.json"; : >"$REGISTRY"

echo "recover: after a power cut, Heph in a pane an old worker row names"
SW1=aaaaaaaa-0000-4000-8000-0000000000e1 SH2=aaaaaaaa-0000-4000-8000-0000000000e2
sfile "$SW1" 4242 777 "$OLDBOOT" %1; sfile "$SH2" 4242 777 "$NOWBOOT" %1
printf '%s\tw1\t%s\t%s\t/w\n' %1 "$work/ba.src" "$SW1" >"$REGISTRY"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$SH" >"$FLEET_STATE/orchestrator.session"
check "the calling Heph in %1 is recognised and w1 is relaunched" \
  "$(CLAUDECODE=1 TMUX_PANE=%1 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec --dry-run | tr '\n' '|' | cut -d'|' -f1-2)" \
  "would recover: w1 (session $SW1, transcript none, IMPL.md none)|running: orchestrator (%1)"
rm -f "$KLEPSYDRA_DIR/fleet/$SH2.json"   # no live Heph: the gone path reads the record
check "a record that names an agent is no Heph's" \
  "$(printf '%s\n' "$SW1" >"$FLEET_STATE/orchestrator.session"; rec --dry-run | grep -c 'orchestrator (session '"$SW1")" "0"
rm -f "$KLEPSYDRA_DIR/fleet/$SW1.json" "$KLEPSYDRA_DIR/fleet/$SH2.json"; : >"$REGISTRY"

echo "resume: Heph's session is recorded, never a worker's"
SHR=aaaaaaaa-0000-4000-8000-0000000000e3
po=$(pane orchrec '{"above":["idle"]}'); settle
printf '%s\n' "$po" >"$FLEET_STATE/orchestrator.pane"; rm -f "$FLEET_STATE/orchestrator.session"
sfile "$SHR" 4242 777 "$NOWBOOT" "$po"
resume "$noon"; resume "$(( noon + 60 ))"
check "the live session in orchestrator.pane is recorded" "$(cat "$FLEET_STATE/orchestrator.session" 2>/dev/null)" "$SHR"
printf '%s\tw9\t%s\t%s\t/w\n' "$po" "$work/ba.src" "$SHR" >"$REGISTRY"; printf 'old\n' >"$FLEET_STATE/orchestrator.session"
resume "$(( noon + 120 ))"
check "a session a registry row names is never recorded as Heph" "$(cat "$FLEET_STATE/orchestrator.session")" "old"
t kill-window -t "$po"; rm -f "$KLEPSYDRA_DIR/fleet/$SHR.json" "$FLEET_STATE/orchestrator.session"; : >"$REGISTRY"

echo "recover: the fleet's tmux server started again without a reboot"
SWOLD=aaaaaaaa-0000-4000-8000-0000000000f1 SHNEW=aaaaaaaa-0000-4000-8000-0000000000f2
sfile "$SWOLD" 4242 100 "$NOWBOOT" %1   # this boot, a process older than the server
sfile "$SHNEW" 4242 777 "$NOWBOOT" %1 "$(date +%s)"
printf '%s\tw1\t%s\t%s\t/w\n' %1 "$work/ba.src" "$SWOLD" >"$REGISTRY"
printf '%%0\n' >"$FLEET_STATE/orchestrator.pane"; rm -f "$FLEET_STATE/orchestrator.session"
check "Heph in %1 of the new server is recognised and w1 is relaunched, not repaired to him" \
  "$(CLAUDECODE=1 TMUX_PANE=%1 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec --dry-run | tr '\n' '|' | cut -d'|' -f1-2 | cut -c1-26)" \
  "would recover: w1 (session"
check "and he is the orchestrator" "$(CLAUDECODE=1 TMUX_PANE=%1 TMUX="/tmp/tmux-1/$FLEET_SOCK,1,0" rec --dry-run | grep -c 'running: orchestrator (%1)')" "1"
rm -f "$KLEPSYDRA_DIR/fleet/$SWOLD.json" "$KLEPSYDRA_DIR/fleet/$SHNEW.json"; : >"$REGISTRY"

echo "recover: one run at a time"
check "a second run while one holds the lock refuses" \
  "$(while_held "$FLEET_STATE/.recover.lock" bash "$here/recover.sh" --no-orchestrator 2>&1; echo "rc=$?")" $'error: another fleet recover is running\nrc=1'
# At a boot the wait for the runtime folder runs under the lock (#517), so a
# second run is refused at once, not after the wait.
XDG_RUNTIME_DIR="$work/rec-not-yet" FLEET_RUNTIME_WAIT=10 FLEET_RUNTIME_TICK=0.1 LAUNCH=/bin/false \
  bash "$here/recover.sh" --no-orchestrator >/dev/null 2>"$work/rec-wait.err" &
rw=$!
for _ in $(seq 100); do grep -q 'waiting for the runtime folder' "$work/rec-wait.err" && break; sleep 0.1; done
s=$EPOCHREALTIME
out=$(XDG_RUNTIME_DIR="$work/rec-not-yet" FLEET_RUNTIME_WAIT=10 LAUNCH=/bin/false bash "$here/recover.sh" --no-orchestrator 2>&1; echo "rc=$?")
e=$EPOCHREALTIME
check "#517: a second run while one waits for the runtime folder is refused at once" \
  "$out|$(( (${e/./} - ${s/./}) < 2000000 ))" $'error: another fleet recover is running\nrc=1|1'
mkdir -m 700 "$work/rec-not-yet"
wait "$rw"
check "#517: and the first goes on once the folder comes, after one log line" \
  "$(grep -c 'waiting for the runtime folder' "$work/rec-wait.err") $(grep -c 'did not appear' "$work/rec-wait.err")" "1 0"
rm -f "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session"; : >"$REGISTRY"; unset FLEET_BOOT_ID FLEET_PROC FLEET_PROJECTS

echo "the orchestrator's identity across /clear and tmux restarts (#173 review)"
# The recover section's fake /proc: process 4242 started at tick 777, after the server (tick 500).
export FLEET_BOOT_ID="$work/boot_id" FLEET_PROC="$work/proc"
: >"$REGISTRY"; rm -f "$KLEPSYDRA_DIR"/fleet/*.json "$FLEET_STATE/resume-state"
login a; login b; reading a Personal 100 5000; reading b RIT 10 4000
OS=aaaaaaaa-0000-4000-8000-0000000000a1 CUR=aaaaaaaa-0000-4000-8000-0000000000a2
hfile() { # SID PID START PANE [ENDED-AT]: a fleet file, ended when ENDED-AT is given
  jq -c -n --argjson pid "$2" --argjson st "$3" --arg b "$NOWBOOT" --arg p "$4" --arg e "${5:-}" \
    '{v: 1, session_id: "x", started_at: 1, ended: (if $e == "" then null else {at: ($e | tonumber)} end),
      claude: {pid: $pid, start: $st}, host: {boot: $b}, tmux: {pane: $p}}' >"$KLEPSYDRA_DIR/fleet/$1.json"
}
hcase() { # NAME OS-START: Heph's recorded session OS ended (started at OS-START); CUR, alive, in his pane
  : >"$work/moved"; : >"$FLEET_LOG"; rm -f "$KLEPSYDRA_DIR"/fleet/*.json "$FLEET_STATE/resume-state"
  h=$(pane "$1" "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
  printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$OS" >"$FLEET_STATE/orchestrator.session"
  hfile "$OS" 4343 "$2" "$h" 5; hfile "$CUR" 4242 777 "$h"
  hmove "$noon"
}
hcase hclear 600
check "after a /clear (his recorded session ended on this server), the session in his pane is Heph: recorded, then moved" \
  "$(head -2 "$work/moved" | tr '\n' ' ')$(jq -r 'select(.message == "orchestrator session recorded") | .session' "$FLEET_LOG")" "$work/cfg-b heph $CUR"
t kill-window -t "$h" 2>/dev/null
hcase hrestart 100
check "after a tmux restart (his recorded session ended on an earlier server), another session in the reused pane id is not Heph" \
  "$(wc -c <"$work/moved") $(events hrestart) $(cat "$FLEET_STATE/orchestrator.session")" "0  $OS"
check "and it is logged" "$(jq -r 'select(.message | startswith("the orchestrator'"'"'s pane runs another session")) | .session' "$FLEET_LOG")" "$CUR"
t kill-window -t "$h" 2>/dev/null
hcase hstale 100; rm -f "$KLEPSYDRA_DIR/fleet/$CUR.json" "$FLEET_STATE/resume-state"; : >"$work/moved"
hfile "$OS" 4343 100 "$h"   # never ended (killed with its server): the only file naming the reused pane id
hmove "$noon"
check "review 4: a never-ended record from an earlier server does not make its reused pane id Heph" "$(wc -c <"$work/moved") $(events hstale)" "0 "
t kill-window -t "$h" 2>/dev/null

: >"$work/moved"; rm -f "$KLEPSYDRA_DIR"/fleet/*.json "$FLEET_STATE/resume-state" "$FLEET_STATE/orchestrator.config"
h=$(pane hephphone "{\"above\":[\"⏺ ok\",\"$LIMIT\"]}"); settle
printf '%s\n' "$h" >"$FLEET_STATE/orchestrator.pane"; printf '%s\n' "$CUR" >"$FLEET_STATE/orchestrator.session"
hfile "$CUR" 4242 777 "$h"
cat >"$work/launch-heph-phone.sh" <<EOF
#!/usr/bin/env bash
jq -c '.prompt.at = 5' "$KLEPSYDRA_DIR/fleet/$CUR.json" >"$work/st.json" && mv "$work/st.json" "$KLEPSYDRA_DIR/fleet/$CUR.json"
echo "pane=%996 session=x account=\$FLEET_ACCOUNT avail=1MiB brief=started"
EOF
LAUNCH="$work/launch-heph-phone.sh" FLEET_HEPH="$work/HEPH.md" FLEET_NOW=$noon bash "$here/resume-at-reset.sh" --once 2>/dev/null
check "review 2: a prompt Heph took during the launch (a phone message) keeps him and his records" \
  "$(cat "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" | tr '\n' ' ')$(events hephphone)" "$h $CUR "
t kill-window -t "$h" 2>/dev/null
rm -f "$KLEPSYDRA_DIR"/fleet/*.json "$FLEET_STATE/orchestrator."* "$FLEET_STATE/resume-state"
logout a; logout b; reading a Personal 40 1000; rm -f "$KLEPSYDRA_DIR/accounts/b/s.json"
unset FLEET_BOOT_ID FLEET_PROC

echo "launch without worker settings"
cat >"$work/launcher-rec.sh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$KLEPSYDRA_CLAUDE" >"$work/cmd"
env | grep -E '^FLEET_(SETTINGS|ACCOUNT|SUCCEEDS)=' >"$work/launcher-env"
tmux -L "\$KLEPSYDRA_TMUX_SOCKET" new-window -d -t fleet: -c "\$3" "\$KLEPSYDRA_CLAUDE"
EOF
printf '%s' '{"above":["Claude Code"]}' >"$work/nosettings.json"; : >"$work/nosettings.log"
FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$here/launch.sh" nosettings "$work/task.src" >/dev/null 2>&1
check "FLEET_SETTINGS= starts claude with no --settings" "$(grep -c -- '--settings' "$work/cmd") $(grep -c -- '--session-id' "$work/cmd")" "0 1"
check "#273: no session starts with KERYX_ENABLED: keryx's own setting decides, live" \
  "$(jq -r '.env.KERYX_ENABLED // "unset"' "$here/worker-settings.json") $(grep -c 'KERYX_ENABLED=' "$work/cmd")" "unset 0"
check "#172: the session is told its agent's name" "$(grep -c 'KLEPSYDRA_AGENT=nosettings ' "$work/cmd")" "1"
check "#884: and which session that name is, by the id it starts with, so a helper is told apart" \
  "$(grep -oE -- '(KLEPSYDRA_SESSION=|--session-id )[0-9a-f-]{36}' "$work/cmd" | grep -oE '[0-9a-f-]{36}$' | uniq -c | awk '{ print $1 }')" "2"
check "#226: and no successor unless a move names one" "$(grep -c 'KLEPSYDRA_SUCCEEDS' "$work/cmd")" "0"
FLEET_SUCCEEDS=11111111-2222-4333-8444-555555555555 FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$here/launch.sh" nosettings "$work/task.src" >/dev/null 2>&1
check "#226: a move's successor id reaches the session; anything else is dropped" \
  "$(grep -c 'KLEPSYDRA_SUCCEEDS=11111111-2222-4333-8444-555555555555 ' "$work/cmd")" "1"
check "#183 review 2: keryx's switch is never inherited from tmux's environment" "$(grep -c "^bash -c '.*' fleet-oom env -u KERYX_ENABLED " "$work/cmd")" "1"
check "#309: the orchestrator's launch (no worker settings) sets no worker mark, and drops an inherited one" "$(grep -c 'KLEPSYDRA_WORKER=' "$work/cmd") $(grep -c -- '-u KLEPSYDRA_WORKER ' "$work/cmd")" "0 1"
check "#310 review 1: the launcher gets none of the launch's FLEET_* settings, so a server it starts hands them to no later pane" \
  "$(cat "$work/launcher-env")" ""
# A real worker launch: FLEET_SETTINGS unset (worker-settings.json), claude's own
# environment read, an inherited mark dropped on the orchestrator's (#310 review 1).
cat >"$work/envclaude.sh" <<EOF
#!/usr/bin/env bash
{ echo ran; env | grep -E '^KLEPSYDRA_WORKER='; } >"$work/claude-env"
exec python3 -I $fake $work/nosettings.json $work/nosettings.log "\$@"
EOF
chmod +x "$work/envclaude.sh"
: >"$work/claude-env"
( unset FLEET_SETTINGS; FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="$work/envclaude.sh" bash "$here/launch.sh" nosettings "$work/task.src" >/dev/null 2>&1 )
for _ in $(seq 50); do [[ -s $work/claude-env ]] && break; sleep 0.1; done
check "#309: a worker's claude runs with the mark in its environment, so the stale-PR list skips it" \
  "$(tr '\n' ' ' <"$work/claude-env")$(grep -c -- '--settings' "$work/cmd")" "ran KLEPSYDRA_WORKER=1 1"
check "#317: a worker starts with the shared rules appended to its system prompt" \
  "$(grep -cF -- "--append-system-prompt-file $FLEET_STATE/brief-tail.rendered.md" "$work/cmd")" "1"
# #317 review: rendered with FLEET_BRIEFING, left in the state folder for /clear, untouched when unchanged, refused when unwritable.
: >"$work/cmd"
mkdir -p "$work/b317-state"
FLEET_STATE="$work/b317-state" FLEET_BRIEFING="$work/b317-briefing" FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" \
  bash "$here/launch.sh" b317w "$work/task.src" >/dev/null 2>&1
b317_file=$(awk '{ for (i = 1; i < NF; i++) if ($i == "--append-system-prompt-file") print $(i + 1) }' "$work/cmd" | tail -n 1)
check "#317: the file passed to --append-system-prompt-file renders FLEET_BRIEFING and drops /mnt/c/Users/ajbar" \
  "$b317_file $(grep -cF "$work/b317-briefing/queue.md" "$b317_file" 2>/dev/null) $(grep -c '/mnt/c/Users/ajbar' "$b317_file" 2>/dev/null)" \
  "$work/b317-state/brief-tail.rendered.md 1 0"
b317_ino=$(stat -c %i -- "$b317_file" 2>/dev/null)
FLEET_STATE="$work/b317-state" FLEET_BRIEFING="$work/b317-briefing" FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 \
  FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" \
  bash "$here/launch.sh" b317w2 "$work/task.src" >/dev/null 2>&1
check "#317: an unchanged rendered rules file is not rewritten" \
  "$(stat -c %i -- "$b317_file" 2>/dev/null)" "$b317_ino"
mkdir -p "$work/bad-rules-state/brief-tail.rendered.md"; : >"$work/cmd"
check "#317: an unwritable rendered rules file refuses the launch" \
  "$(FLEET_STATE="$work/bad-rules-state" FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" \
    FLEET_DIR="$work" FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" \
    bash "$here/launch.sh" badrules "$work/task.src" >/dev/null 2>&1; echo $?) $(wc -c <"$work/cmd")" "2 0"
rm -rf -- "${work:?}/b317-state" "${work:?}/bad-rules-state"
: >"$work/claude-env"
KLEPSYDRA_WORKER=1 FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="$work/envclaude.sh" bash "$here/launch.sh" nosettings "$work/task.src" >/dev/null 2>&1
for _ in $(seq 50); do [[ -s $work/claude-env ]] && break; sleep 0.1; done
check "#310 review 1: the orchestrator's claude drops a mark inherited from its caller" "$(tr '\n' ' ' <"$work/claude-env")" "ran "
: >"$work/cmd"
FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$here/launch.sh" heph "$work/task.src" >/dev/null 2>&1
check "#317: the orchestrator starts without them (HEPH.md is its brief)" \
  "$(grep -c -- '--append-system-prompt-file' "$work/cmd") $(grep -c -- '--session-id' "$work/cmd")" "0 1"
: >"$work/cmd"
FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$here/launch.sh" athena "$work/task.src" >/dev/null 2>&1
check "#317: a face's name starts the orchestrator without them too" \
  "$(grep -c -- '--append-system-prompt-file' "$work/cmd") $(grep -c -- '--session-id' "$work/cmd")" "0 1"
# Installed via fleet install (links) and via copies: the path holds in both, reading the installed brief-tail.md.
mkdir -p "$work/inst-l/state" "$work/inst-l/units" "$work/inst-l/bin" "$work/inst-l/claude"
FLEET_STATE="$work/inst-l/state" FLEET_UNITS="$work/inst-l/units" FLEET_BIN="$work/inst-l/bin" FLEET_HOOK_DIR="$work/inst-l/claude" \
  bash "$here/install.sh" --force --no-cutover >/dev/null 2>&1
: >"$work/cmd"
FLEET_STATE="$work/inst-l/state" FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$work/inst-l/state/launch.sh" linkw "$work/task.src" >/dev/null 2>&1
check "#317: after fleet install (links), launch renders the installed brief-tail.md to the state folder" \
  "$(grep -cF -- "--append-system-prompt-file $work/inst-l/state/brief-tail.rendered.md" "$work/cmd") $(grep -c '^Resources: ' "$work/inst-l/state/brief-tail.rendered.md" 2>/dev/null)" "1 1"
mkdir -p "$work/inst-c"
cp "$here"/*.sh "$here"/*.py "$here"/*.jq "$work/inst-c/"
sed 's|^Resources: .*|Resources: copied rules for /mnt/c/Users/ajbar/fleet-briefing.|' "$here/brief-tail.md" >"$work/inst-c/brief-tail.md"
: >"$work/cmd"
FLEET_STATE="$work/inst-c" FLEET_BRIEFING="$work/inst-c-briefing" FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
  FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$work/inst-c/launch.sh" copyw "$work/task.src" >/dev/null 2>&1
check "#317: with scripts copied, launch renders the copied brief-tail.md to the state folder" \
  "$(grep -cF -- "--append-system-prompt-file $work/inst-c/brief-tail.rendered.md" "$work/cmd") $(grep -cF 'Resources: copied rules for '"$work/inst-c-briefing" "$work/inst-c/brief-tail.rendered.md" 2>/dev/null)" "1 1"
# Missing file, or one with no Resources: line, refuses the launch.
mkdir -p "$work/norules"; cp "$here"/*.sh "$here"/*.py "$here"/*.jq "$work/norules/"; : >"$work/cmd"
check "#317: with no shared rules file a worker is not launched" \
  "$(FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
    FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$work/norules/launch.sh" norules "$work/task.src" >/dev/null 2>&1; echo $?) $(wc -c <"$work/cmd")" "2 0"
printf 'no resources line\n' >"$work/norules/brief-tail.md"; : >"$work/cmd"
check "#317: with no Resources: line in brief-tail.md a worker is not launched" \
  "$(FLEET_SETTINGS='' FLEET_SCOPE=0 FLEET_MIN_AVAIL_MB=0 FLEET_LAUNCHER="$work/launcher-rec.sh" FLEET_DIR="$work" \
    FLEET_CLAUDE="python3 -I $fake $work/nosettings.json $work/nosettings.log" bash "$work/norules/launch.sh" norules "$work/task.src" >/dev/null 2>&1; echo $?) $(wc -c <"$work/cmd")" "2 0"

echo "fleet voices: keryx follows the saved mode, live (#273)"
# Stub keryx installs laid out as the plugin's (bin/ beside src/keryx), keeping
# their settings where keryx does, answering status as 0.14.0 does (a config it
# cannot read is off, and named) and recording each other call; keryx-old
# predates speak_only (0.11.0), keryx-flaky refuses speak-only once, keryx-idle
# says yes to everything and does nothing, keryx-lingers is off but does not stop
# at the first try, keryx-mute never sets speak_only, keryx-stuck never returns from
# what it sets, keryx-leaves leaves a process behind, as its daemon is, keryx-unsure
# is off but says it may not be.
mkdir -p "$work/xdg/keryx"
stub_keryx() { # DIR [old|flaky|idle|lingers|mute|stuck|leaves|unsure]
  mkdir -p "$1/bin" "$1/src/keryx"
  if [[ ${2:-} == old ]]; then echo 'COMMANDS = ("on", "off")' >"$1/src/keryx/__main__.py"; else echo 'COMMANDS = ("on", "off", "speak-only")' >"$1/src/keryx/__main__.py"; fi
  cat >"$1/bin/keryx" <<EOF
#!/usr/bin/env bash
c=\${XDG_CONFIG_HOME}/keryx/config.json
mode=${2:-}
broken() { # what is wrong with the file; "unreadable" when there is nothing in it to keep
  [[ -e \$c || -L \$c ]] || return
  { [[ -f \$c ]] && jq -es 'length == 1 and (.[0] | type) == "object"' "\$c" >/dev/null 2>&1; } || { echo unreadable; return; }
  jq -r '(if .enabled | type == "boolean" or . == null then empty else "\\"enabled\\" is not true or false" end),
    (if .speed | type == "number" or . == null then empty else "\\"speed\\" is not a number" end)' "\$c"
}
p=\$(broken)
if [[ \$1 == status ]]; then
  held='{}'; [[ -e \$c && \$p != unreadable ]] && held=\$(cat "\$c")
  tr '\\0' ' ' </proc/\$PPID/cmdline >"$1/asked-by"
  runs="not running"; [[ -e $1/daemon ]] && runs="running, but not answering"
  jq --arg p "\$p" --arg env "\${KERYX_ENABLED:-}" --arg only "\${KERYX_SPEAK_ONLY:-}" --arg runs "\$runs" '{enabled: (.enabled != false and \$p == "" and \$env != "false"),
    speak_only: (if \$only != "" then [\$only] elif \$p == "unreadable" then ["(nobody)"] else .speak_only // [] end), daemon: \$runs} + if \$p == "" then {} else {problem: \$p} end' <<<"\$held"
  printf '\\nok uv: here\\nresult: missing audio-dir\\n'
  exit 1
fi
[[ \$mode != stuck ]] || echo "\$\$" >"$1/pid"
printf '%s\\n' "\$*" >>"\${XDG_CONFIG_HOME}/keryx/calls"
[[ \$mode == idle ]] && exit 0
if [[ \$mode == mute && \$1 == speak-only ]]; then echo "could not write it" >&2; exit 1; fi
if [[ \$mode == leaves ]]; then sleep 20 >/dev/null 2>&1 & echo \$! >"$1/left"; fi
if [[ \$1 == speak-only && \$mode == flaky && ! -e $1/failed-once ]]; then : >"$1/failed-once"; exit 1; fi
if [[ \$p == unreadable ]]; then mv "\$c" "\$c.bad.\$RANDOM"; echo '{"enabled": false}' >"\$c"; fi
[[ -e \$c ]] || echo '{}' >"\$c"
case \$1 in
  on) jq '.enabled = true' "\$c" >"\$c.t" && mv "\$c.t" "\$c"
    p=\$(broken); [[ -z \$p ]] || { echo "keryx stays off: \$p" >&2; exit 1; } ;;
  off) jq '.enabled = false' "\$c" >"\$c.t" && mv "\$c.t" "\$c"
    if [[ \$mode == lingers && ! -e $1/daemon ]]; then : >"$1/daemon"; echo "the daemon has not ended" >&2; exit 1; fi
    rm -f "$1/daemon"
    [[ \$mode != unsure ]] || { echo "asked nobody" >&2; exit 1; } ;;
  speak-only) shift; if [[ \$1 == --everyone ]]; then jq '.speak_only = []' "\$c" >"\$c.t"; else jq --args '.speak_only = \$ARGS.positional' "\$@" <"\$c" >"\$c.t"; fi && mv "\$c.t" "\$c" ;;
esac
[[ \$mode != stuck ]] || exec sleep 60
EOF
  chmod +x "$1/bin/keryx"
}
stub_keryx "$work/kx"; stub_keryx "$work/kxold" old; stub_keryx "$work/kxflaky" flaky
stub_keryx "$work/kxidle" idle; stub_keryx "$work/kxlingers" lingers
stub_keryx "$work/kxmute" mute; stub_keryx "$work/kxstuck" stuck; stub_keryx "$work/kxleaves" leaves; stub_keryx "$work/kxunsure" unsure
kc="$work/xdg/keryx/config.json"; kcalls="$work/xdg/keryx/calls"; orch_rec=$(realpath -m "$FLEET_STATE/orchestrator.session")
fvk() { local k=$1; shift; : >"$kcalls"; FLEET_KERYX="$k/bin/keryx" bash "$here/fleet" voices "$@" 2>/dev/null; } # KERYX-DIR [ARGS]
fv() { fvk "$work/kx" "$@"; }
vreset() { rm -rf -- "${kc:?}"; rm -f "$KLEPSYDRA_DIR/prefs.json" "$FLEET_STATE/voices.applied" "$FLEET_STATE/voices.failed"; }
vreset
check "#273: with no saved mode, Heph only: keryx speaks only for the orchestrator's session" \
  "$(fv) | $(jq -c '[.enabled // true, .speak_only]' "$kc") $(cat "$FLEET_STATE/voices.applied")" "voices: orchestrator (changed: speak_only) | [true,[\"$orch_rec\"]] heph"
check "#273: run again, nothing changes and keryx is only asked" "$(fv) $(wc -l <"$kcalls")" "voices: orchestrator (keryx already matches) 0"
check "#451: the mode is typed by the role's name or by the value prefs.json keeps, and kept as that value" \
  "$(fv everyone >/dev/null; fv orchestrator) $(jq -r .voices "$KLEPSYDRA_DIR/prefs.json") $(cat "$FLEET_STATE/voices.applied") | $(fv everyone >/dev/null; fv heph)" \
  "voices: orchestrator (changed: speak_only) heph heph | voices: orchestrator (changed: speak_only)"
check "#273: fleet voices off saves the mode and turns keryx off" \
  "$(fv off) | $(jq -r .voices "$KLEPSYDRA_DIR/prefs.json") $(jq -c .enabled "$kc")" "voices: off (changed: enabled) | off false"
check "#273: Everyone turns it on for every session" \
  "$(fv everyone) | $(jq -c '[.enabled, .speak_only]' "$kc")" "voices: everyone (changed: speak_only enabled) | [true,[]]"
check "#273: each change is logged with the values decided on" \
  "$(jq -r 'select(.message == "voices: keryx set to the saved mode") | "\(.mode) \(.enabled) \(.was_enabled)"' "$FLEET_LOG" | tail -1)" "everyone true false"
# The service's pass: a mode applies once; AJ's own keryx off between changes stays.
"$work/kx/bin/keryx" off
check "#273 review: --if-changed leaves a manual keryx off alone while the mode is unchanged" \
  "$(fv --if-changed; jq -c .enabled "$kc") $(wc -l <"$kcalls")" "false 0"
printf '{"voices":"heph","theme":"kourai"}' >"$KLEPSYDRA_DIR/prefs.json"
check "#273 review: --check names a saved mode not yet applied" "$(fv --check; echo "rc=$?")" $'orchestrator not applied (last applied: everyone): fleet voices applies it\nrc=1'
printf '{"theme":' >"$KLEPSYDRA_DIR/prefs.json"
check "#484: fleet voices MODE leaves a prefs.json that does not read as it is, and fails" \
  "$(fv off; echo "rc=$?") $(cat "$KLEPSYDRA_DIR/prefs.json")" 'rc=1 {"theme":'
printf '{"voices":"heph","theme":"kourai"}' >"$KLEPSYDRA_DIR/prefs.json"
check "#484: fleet voices MODE over a file that reads keeps its other keys" \
  "$(fv off >/dev/null; jq -c '[.voices, .theme]' "$KLEPSYDRA_DIR/prefs.json")" '["off","kourai"]'
printf '{"voices":"heph","theme":"kourai"}' >"$KLEPSYDRA_DIR/prefs.json"
check "#273: a changed mode the tray saved applies at the next pass, other prefs kept" \
  "$(fv --if-changed) | $(jq -c '[.enabled, .speak_only]' "$kc") $(jq -r .theme "$KLEPSYDRA_DIR/prefs.json")" "voices: orchestrator (changed: speak_only enabled) | [true,[\"$orch_rec\"]] kourai"
check "#273: and --check then says so" "$(fv --check; echo "rc=$?")" $'applied orchestrator\nrc=0'
"$work/kx/bin/keryx" off
check "#273 verify: --check names keryx turned off by hand since, still ok" "$(fv --check; echo "rc=$?")" $'applied orchestrator; keryx is off now (turned off by hand?)\nrc=0'
"$work/kx/bin/keryx" on
for odd in 'not json' '{"voices":"loud"}' '{"voices":["off"]}' '{"voices":"off"}{}' 'null'; do
  printf '%s' "$odd" >"$KLEPSYDRA_DIR/prefs.json"
  check "#273: a prefs file reading $odd is Heph only" "$(fv | cut -d' ' -f2)" "orchestrator"
done
check "#273: an unknown mode is refused" "$(fv loud >/dev/null 2>&1; echo $?)" "2"
# #337: the tray reads keryx's own config on each menu open, found through
# keryx-paths.json, which every run but --check keeps current.
kp="$KLEPSYDRA_DIR/keryx-paths.json"
kc_win=$(wslpath -w -- "$kc" 2>/dev/null) || kc_win=$kc
rm -f "$kp"
fv --check >/dev/null
check "#337: --check writes no keryx-paths.json" "$([[ -e $kp ]] && echo written || echo none)" "none"
fv --if-changed >/dev/null
check "#337: a run names keryx's config (as Windows opens it) and the orchestrator's session file" \
  "$(jq -c '[.config == $c, .heph]' --arg c "$kc_win" "$kp")" "[true,\"$orch_rec\"]"
ino=$(stat -c %i "$kp")
fv >/dev/null
check "#337: an unchanged keryx-paths.json is not rewritten" "$(stat -c %i "$kp")" "$ino"
printf '{"config":"stale","heph":""}\n' >"$kp"
fv --if-changed >/dev/null
check "#337: a stale one is put right at the service's next pass" "$(jq -r .heph "$kp")" "$orch_rec"
"$work/kx/bin/keryx" off
kc_read=$(jq -r .config "$kp"); [[ $kc_read == \\* ]] && kc_read=$(wslpath -u -- "$kc_read")
check "#337: the file it names is the one keryx writes: a keryx off outside the tray shows there" \
  "$(jq -c .enabled "$kc_read")" "false"
"$work/kx/bin/keryx" on
check "#337: no stray temp files beside it" "$(find "$KLEPSYDRA_DIR" -maxdepth 1 -name 'keryx-paths.json.*' | wc -l)" "0"
vreset
check "#273: no keryx installed: said, and nothing fails" "$(FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices 2>/dev/null; echo "rc=$?")" $'keryx is not installed\nrc=0'
FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices --if-changed >/dev/null 2>&1; FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices --if-changed >/dev/null 2>&1
check "#273 verify: and the service says it once, and --check names it" \
  "$(jq -r 'select(.message | startswith("voices: keryx is not installed")) | .mode' "$FLEET_LOG" | wc -l) $(FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices --check 2>/dev/null | grep -c 'keryx is not installed')" "1 1"
# Two runs at once never interleave: a slow keryx (uv's start) holds the first.
vreset; echo '{"speak_only":[]}' >"$kc"
cat >"$work/kxslow-wrap" <<EOF
#!/usr/bin/env bash
sleep 1; exec "$work/kx/bin/keryx" "\$@"
EOF
chmod +x "$work/kxslow-wrap"; mkdir -p "$work/kxslow/bin" "$work/kxslow/src/keryx"; cp "$work/kx/src/keryx/__main__.py" "$work/kxslow/src/keryx/"; cp "$work/kxslow-wrap" "$work/kxslow/bin/keryx"
FLEET_KERYX="$work/kxslow/bin/keryx" bash "$here/fleet" voices off >/dev/null 2>&1 &
sleep 0.3
FLEET_KERYX="$work/kxslow/bin/keryx" bash "$here/fleet" voices heph >/dev/null 2>&1
wait
check "#273 verify: Off then Heph clicked together ends as Heph, keryx on, as recorded" \
  "$(jq -r .voices "$KLEPSYDRA_DIR/prefs.json") $(cat "$FLEET_STATE/voices.applied") $(jq -c '[.enabled, (.speak_only | length)]' "$kc")" "heph heph [true,1]"
fv_idle() { # each one's rc, and how often they asked for the lock
  rm -f -- "$work/asked"
  local -x ASK_OPTS='*' ASK_LOCK=$FLEET_STATE/voices.lock PATH=$work/askbin:$PATH
  fv --check >/dev/null 2>&1; echo -n "$? "
  fv --if-changed >/dev/null 2>&1; echo "$? $(cat "$work/asked" 2>/dev/null | wc -l)"
}
check "#273 verify 2: --check and an idle service pass never wait behind a running apply" \
  "$(KERYX_WAIT_S=1 while_held "$FLEET_STATE/voices.lock" fv_idle)" "0 0 0"
# A service pass that waited behind a failing run does not try keryx again.
vreset; echo '{"speak_only":[]}' >"$kc"; : >"$kcalls"; : >"$FLEET_LOG"
mkdir -p "$work/kxfail/bin" "$work/kxfail/src/keryx"; cp "$work/kx/src/keryx/__main__.py" "$work/kxfail/src/keryx/"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >>"%s"\nsleep 1; exit 1\n' "$kcalls" >"$work/kxfail/bin/keryx"; chmod +x "$work/kxfail/bin/keryx"
FLEET_KERYX="$work/kxfail/bin/keryx" bash "$here/fleet" voices >/dev/null 2>&1 &
sleep 0.3
FLEET_KERYX="$work/kxfail/bin/keryx" bash "$here/fleet" voices --if-changed >/dev/null 2>&1
wait
check "#273 verify 3: a pass that waited behind a failing run does not try keryx again, nor log it twice" \
  "$(grep -c speak-only "$kcalls") $(jq -r 'select(.message == "voices: keryx could not be set to the saved mode") | .mode' "$FLEET_LOG" | wc -l)" "1 1"
# A keryx without speak_only (0.11.0): keryx is still turned on, the rest is said once.
vreset; echo '{"enabled": false}' >"$kc"
check "#273 review: a keryx without speak_only still turns keryx on, never runs speak-only, and fails" \
  "$(fvk "$work/kxold" heph >/dev/null; echo $?) $(jq -c .enabled "$kc") $(grep -c speak-only "$kcalls")" "1 true 0"
fvk "$work/kxold" --if-changed >/dev/null; fvk "$work/kxold" --if-changed >/dev/null
check "#273 review: and the service does not retry it, nor log it again, until another keryx is installed" \
  "$(jq -r 'select(.message == "voices: keryx could not be set to the saved mode") | .failed' "$FLEET_LOG" | grep -c 'keryx<0.12.0')" "1"
check "#273 review: --check says to update keryx" "$(fvk "$work/kxold" --check | grep -c 'update the keryx plugin to 0.12.0')" "1"
check "#273 review: a newer keryx is tried at once" "$(fv --if-changed)" "voices: orchestrator (changed: speak_only)"
# A failure that is not a missing feature (a timeout, a failed sync) is retried after 15 min.
vreset
fvk "$work/kxflaky" >/dev/null
check "#273 review: a passing failure is not taken for an old keryx, and is not recorded as applied" \
  "$(head -1 "$FLEET_STATE/voices.failed" | cut -d' ' -f3) [$(cat "$FLEET_STATE/voices.applied" 2>/dev/null)]" "other []"
check "#273 review: the service waits before trying again" "$(fvk "$work/kxflaky" --if-changed; wc -l <"$kcalls")" "0"
sed -i 's/^heph [0-9]* other /heph 1000 other /' "$FLEET_STATE/voices.failed"
check "#273 review: then tries again, and succeeds" "$(fvk "$work/kxflaky" --if-changed)" "voices: orchestrator (changed: speak_only)"
# #1166: a config keryx cannot read is off. Each kind, before each mode: keryx is
# set and holds the mode; a pipe never holds the run up.
broken_config() { # KIND
  vreset
  case $1 in
    folder) mkdir "$kc" ;; pipe) mkfifo "$kc" ;; "dead link") ln -s "$kc.gone" "$kc" ;;
    "not UTF-8") printf '\xff\xfe\x00' >"$kc" ;; *) printf '%s' "$1" >"$kc" ;;
  esac
}
fv8() { FLEET_KERYX="$work/kx/bin/keryx" timeout 20 bash "$here/fleet" voices "$@" 2>&1; }
for kind in '{"enabled": tr' '[1]' '' 'not UTF-8' folder pipe 'dead link' '{"enabled": "no"}' "{\"enabled\": \"no\", \"speak_only\": [\"$orch_rec\"]}"; do
  got=""
  for m in heph everyone off; do
    broken_config "$kind"
    fv8 "$m" >/dev/null; got+="$? $(cat "$FLEET_STATE/voices.applied" 2>/dev/null) $(timeout 5 jq -c '[.enabled, (.speak_only // [] | length)]' "$kc") "
  done
  check "#1166: over a broken config (${kind:-empty}) each mode is really set" \
    "${got/off \[false,1]/off [false,0]}" "0 heph [true,1] 0 everyone [true,0] 0 off [false,0] "
done
# A setting of the wrong type is the owner's to fix: keryx stays off, and that is said.
vreset; echo '{"speed": "fast"}' >"$kc"; : >"$FLEET_LOG"
stays="keryx is still off, so nobody speaks: \"speed\" is not a number"
check "#1166: keryx still off is a failure, said and never recorded as applied" \
  "$(fv8 heph | grep '^error:'; echo "[$(cat "$FLEET_STATE/voices.applied" 2>/dev/null)]")" "error: voices: orchestrator not fully applied: $stays"$'\n[]'
check "#1166: and logged, and given by --check" \
  "$(jq -r 'select(.level == "ERROR") | .why' "$FLEET_LOG") | $(fv8 --check; echo "rc=$?")" "$stays | orchestrator not applied (last applied: none): $stays"$'\nrc=1'
check "#1166: the service still waits before it tries again" "$(fv --if-changed; wc -l <"$kcalls")" "0"
echo '{}' >"$kc"; fv heph >/dev/null
check "#1166: once it is right, the failure is forgotten" "$(cat "$FLEET_STATE/voices.applied") $(ls "$FLEET_STATE/voices.failed" 2>/dev/null)" "heph "
printf '{"enabled": tr' >"$kc"
check "#1166: --check of a mode applied before the config broke says keryx is off" \
  "$(fv8 --check; echo "rc=$?")" "orchestrator was applied, but keryx is off now: unreadable (fleet voices orchestrator turns it on, or says what to fix)"$'\nrc=1'
vreset; echo '{"enabled": false}' >"$kc"
check "#1166: a keryx that says yes and stays off is a failure" \
  "$(fvk "$work/kxidle" heph; echo "rc=$? [$(cat "$FLEET_STATE/voices.applied" 2>/dev/null)] $(sed -n 2p "$FLEET_STATE/voices.failed")")" "rc=1 [] keryx is still off, so nobody speaks"
vreset; echo '{"speak_only": ["/x"]}' >"$kc"
check "#1166: so is one that keeps other speakers" \
  "$(fvk "$work/kxidle" heph; echo "rc=$? $(sed -n 2p "$FLEET_STATE/voices.failed")")" "rc=1 keryx is on, but not for the sessions this mode names"
vreset; echo '{}' >"$kc"
check "#1166: so is one that does not stop" \
  "$(fvk "$work/kxlingers" off; echo "rc=$? $(sed -n 2p "$FLEET_STATE/voices.failed")")" "rc=1 keryx is set to off, but did not stop: the daemon has not ended"
off_failed() { jq -r '.off_failed // "none"' "$KLEPSYDRA_DIR/keryx-paths.json"; }
check "#1176 review 2: Settings is told why, and a service pass that waits leaves it told" \
  "$(off_failed) $(fvk "$work/kxlingers" --if-changed; off_failed)" \
  "keryx is set to off, but did not stop: the daemon has not ended keryx is set to off, but did not stop: the daemon has not ended"
check "#1176 review: and tried again, it is not taken for stopped while its daemon runs" \
  "$(fvk "$work/kxlingers" off) $(cat "$kcalls") $(ls "$work/kxlingers/daemon" 2>/dev/null)" "voices: off (changed: enabled) off "
check "#1176 review 2: and once it has stopped, Settings is told of nothing" "$(off_failed)" "none"
vreset; echo '{}' >"$kc"
check "#1176 review 2: an off that does nothing is a failure" \
  "$(fvk "$work/kxidle" off; echo "rc=$? [$(cat "$FLEET_STATE/voices.applied" 2>/dev/null)] $(off_failed)")" "rc=1 [] keryx is still on"
echo '{"enabled": false}' >"$kc"; : >"$work/kxidle/daemon"
check "#1176 review 2: so is one that leaves the daemon running, though it says yes" \
  "$(fvk "$work/kxidle" off; echo "rc=$? $(off_failed)")" "rc=1 keryx is set to off, but did not stop"
rm -f "$work/kxidle/daemon"; echo '{}' >"$kc"
check "#1176 review 2: and one that says it may not have stopped" \
  "$(fvk "$work/kxunsure" off; echo "rc=$? $(off_failed)")" "rc=1 keryx is set to off, but did not stop: asked nobody"
echo '{"speed": "fast", "enabled": false}' >"$kc"
check "#1176 review 2: another mode that fails says nothing of it" "$(fv heph; echo "rc=$? $(off_failed)")" "rc=1 keryx is set to off, but did not stop: asked nobody"
echo '{}' >"$kc"
printf '{"heph":"stale"}\n' >"$kp"
(flock 9; sleep 1; printf '{"heph":"stale","off_failed":"told meanwhile"}\n' >"$kp") 9>>"$FLEET_STATE/keryx-paths.lock" &
sleep 0.3; fv --if-changed >/dev/null; wait "$!"
check "#1176 review 2: two runs that write at once keep it" "$(jq -r .heph "$kp") $(off_failed)" "$orch_rec told meanwhile"
check "#1176 review 2: one that is set ends it" "$(fv heph; off_failed)" $'voices: orchestrator (changed: speak_only)\nnone'
# --check: what it was not told, or what still runs, is never plain "applied".
check "#1176 review 2: --check says when keryx gives no answer" \
  "$(fvk "$work/kxfail" --check; echo "rc=$?")" $'applied orchestrator; keryx did not say whether it is on now\nrc=0'
check "#1176 review 2: and when no keryx is installed any more, which Settings is told too" \
  "$(FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices --if-changed 2>&1; jq -c .missing "$KLEPSYDRA_DIR/keryx-paths.json"; FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices --check; fv --if-changed; jq -c .missing "$KLEPSYDRA_DIR/keryx-paths.json")" \
  $'true\napplied orchestrator; keryx is not installed now\nnull'
"$work/kx/bin/keryx" off; : >"$work/kx/daemon"
lives="keryx is set to off, but still runs and may speak (keryx off stops it)"
check "#1176 review 2: --check says when keryx, turned off by hand, still runs" "$(fv --check; echo "rc=$?")" "applied orchestrator; $lives"$'\nrc=1'
fv off >/dev/null; : >"$work/kx/daemon"
check "#1176 review 2: and after Off too" "$(fv --check; echo "rc=$?")" "applied off; $lives"$'\nrc=1'
rm -f "$work/kx/daemon"; echo '{"speed": "fast", "enabled": false}' >"$kc"
check "#1176 review 2: Off over a setting keryx cannot read is off all the same" "$(fv --check; echo "rc=$?")" $'applied off\nrc=0'
# A mode applied before says nothing of keryx once a run has begun to change it:
# one that fails, or is killed, is not applied, whichever mode it was for.
vreset; fv heph >/dev/null; printf '{"enabled": tr' >"$kc"
check "#1176 review: a mode set again that fails is no longer applied, and nobody speaks meanwhile" \
  "$(fvk "$work/kxmute" heph; echo "rc=$? [$(cat "$FLEET_STATE/voices.applied" 2>/dev/null)] $("$work/kxmute/bin/keryx" status | jq -nc 'input | .enabled')"; fv --check; echo "rc=$?")" \
  $'rc=1 [] false\norchestrator not applied (last applied: none): keryx is still off, so nobody speaks: unreadable\nrc=1'
sed -i 's/^heph [0-9]* other /heph 1000 other /' "$FLEET_STATE/voices.failed"
check "#1176 review: and the service sets it later" "$(fv --if-changed; fv --check)" $'voices: orchestrator (changed: speak_only enabled)\napplied orchestrator'
killed_run() { # MODE: a run killed, with all it started, inside its first change
  : >"$kcalls"; rm -f "$work/kxstuck/pid" # never the number of an earlier call's
  FLEET_KERYX="$work/kxstuck/bin/keryx" setsid bash "$here/fleet" voices "$1" >/dev/null 2>&1 &
  local pid=$!
  for _ in $(seq 100); do [[ -s $kcalls ]] && break; sleep 0.1; done
  sleep 0.5; kill -9 -- "-$pid"; wait "$pid" 2>/dev/null
  [[ ! -s $work/kxstuck/pid ]] || kill -9 "$(cat "$work/kxstuck/pid")" # timeout gave it a process group of its own
}
vreset; fv heph >/dev/null; printf '{"enabled": tr' >"$kc"; killed_run heph
check "#1176 review: a run killed over a broken config leaves nothing applied, and nobody but the orchestrator speaking" \
  "$(fv --check; echo "rc=$?") $(jq -c '[.enabled, .speak_only]' "$kc")" $'orchestrator not applied (last applied: none): fleet voices applies it\nrc=1 '"[false,[\"$orch_rec\"]]"
check "#1176 review: and the service's next pass sets it" "$(fv --if-changed; fv --check)" $'voices: orchestrator (changed: enabled)\napplied orchestrator'
vreset; echo '{}' >"$kc"; killed_run off
check "#1176 review 2: an Off killed is not shown as off" "$(jq -c .enabled "$kc") $(off_failed)" "false fleet voices has not finished turning it off"
check "#1176 review 2: until the service's next pass finds it is" "$(fv --if-changed; off_failed)" $'voices: off (keryx already matches)\nnone'
fv heph >/dev/null; killed_run everyone; printf '{"voices":"heph"}' >"$KLEPSYDRA_DIR/prefs.json"
check "#1176 review: a run for another mode, killed, and the old mode chosen again: set again, not taken as applied" \
  "$(jq -c .speak_only "$kc") $(fv --if-changed) $(jq -c .speak_only "$kc")" "[] voices: orchestrator (changed: speak_only) [\"$orch_rec\"]"
# keryx changed by hand since: --check says so.
"$work/kx/bin/keryx" speak-only --everyone
check "#1176 review: --check says when others may speak too" "$(fv --check; echo "rc=$?")" \
  $'orchestrator was applied, but keryx now speaks for other sessions than this mode names (fleet voices orchestrator sets it right)\nrc=1'
fv off >/dev/null; "$work/kx/bin/keryx" on
check "#1176 review: --check names keryx turned on by hand since, still ok" "$(fv --check; echo "rc=$?")" $'applied off; keryx is on now (turned on by hand?)\nrc=0'
check "#1176 review: --check waits 10 s for keryx at most, a change longer" \
  "$(cut -d' ' -f1,2 "$work/kx/asked-by") $(fv heph >/dev/null; cut -d' ' -f1,2 "$work/kx/asked-by")" "timeout 10 timeout 120"
vreset
check "#1176 review: what keryx leaves running does not hold the lock" \
  "$(fvk "$work/kxleaves" heph) $(kill -0 "$(cat "$work/kxleaves/left")" && flock -n "$FLEET_STATE/voices.lock" echo free)" "voices: orchestrator (changed: speak_only) free"
kill "$(cat "$work/kxleaves/left")"
vreset; echo '{"speak_only":[]}' >"$kc"
check "#1166: so is one that gives no answer" \
  "$(fvk "$work/kxfail" heph; echo "rc=$? $(sed -n 2p "$FLEET_STATE/voices.failed")")" "rc=1 keryx did not say whether it is on"
vreset
check "#1166: this session's own KERYX_ENABLED=false does not count as keryx off" "$(KERYX_ENABLED=false fv heph)" "voices: orchestrator (changed: speak_only)"
echo '{}' >"$kc"
check "#1176 review: nor its KERYX_SPEAK_ONLY as who may speak" \
  "$(KERYX_SPEAK_ONLY=$orch_rec fv heph) $(jq -c .speak_only "$kc")" "voices: orchestrator (changed: speak_only) [\"$orch_rec\"]"
XDG_CONFIG_HOME=rel HOME="$work/home" FLEET_KERYX="$work/no-keryx" bash "$here/fleet" voices >/dev/null 2>&1
kc_win=$(wslpath -w -- "$work/home/.config/keryx/config.json" 2>/dev/null) || kc_win=$work/home/.config/keryx/config.json
check "#1166: a relative XDG_CONFIG_HOME is ignored, as keryx does" "$(jq -r .config "$kp")" "$kc_win"
rm -f -- "$kc".bad.*
# Which keryx: the newest version across both accounts' plugin caches.
vreset
stub_keryx "$work/home/.claude/plugins/cache/techne/keryx/0.11.0" old
stub_keryx "$work/home/.claude-rit/plugins/cache/techne/keryx/0.12.0"
check "#273 review: the newest keryx across both accounts' caches is used (0.12.0 under .claude-rit, not 0.11.0)" \
  "$(env -u FLEET_KERYX HOME="$work/home" bash "$here/fleet" voices 2>/dev/null)" "voices: orchestrator (changed: speak_only)"
vreset; rm -f "$kcalls"

echo "keryx isolation check (#516)"
kiso_cfg="$work/kiso-config.json" kiso_orig="$work/kiso-orig.json" kiso_log="$work/kiso-daemon.log"
kiso_iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%S.047Z; }
kiso_quit() { printf '{"ts": "%s", "level": "INFO", "logger": "keryx", "message": "quit requested"}\n' "$(kiso_iso "$1")"; }
kiso_run() { # CONFIG_TEXT LOG_TEXT NAME [ORIG_TEXT]: the check's output, as it would print
  printf '%s\n' "${4:-{\"enabled\": true, \"speak_only\": [\"%1\"]\}}" >"$kiso_orig"
  printf '%s\n' "$1" >"$kiso_cfg"
  touch -d @1795400000 -- "$kiso_cfg"
  printf '%s' "$2" >"$kiso_log"
  GITHUB_ACTIONS="" check_keryx_isolation "$kiso_cfg" "$(sha256sum "$kiso_orig" | cut -d' ' -f1)" "$kiso_orig" "$kiso_log" "$3" 2>&1
}
kiso_off='{"enabled": false, "speak_only": ["%1"]}'
kiso_out=$(kiso_run '{"enabled": true, "speak_only": ["%1"]}' "" "kiso same")
check "#516: an unchanged config passes" "$(grep -c '^  ok   kiso same' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "$(kiso_quit 1795400001)" "kiso toggle")
check "#516: only enabled flipped, with keryx's quit a second after the write, is a skip with a note" \
  "$(grep -c '^  skip kiso toggle: AJ turned keryx off mid-run' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run '{"enabled": false, "speak_only": []}' "$(kiso_quit 1795400001)" "kiso leak")
check "#516: another key changed fails even with a quit beside the write (the leak #273 guards)" \
  "$(grep -c '^  FAIL kiso leak' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "$(kiso_quit 1795400060)" "kiso far")
check "#516: a quit a minute away from the write fails" "$(grep -c '^  FAIL kiso far' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "$(kiso_quit 1577836800)" "kiso old")
check "#516: a quit from another day fails" "$(grep -c '^  FAIL kiso old' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "" "kiso nolog")
check "#516: no quit logged fails" "$(grep -c '^  FAIL kiso nolog' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" '{"ts": "'"$(kiso_iso 1795400001)"'", "message": "quit  0 chars -> {}"}' "kiso other")
check "#516: only the daemon's own quit line counts, not another line naming quit" "$(grep -c '^  FAIL kiso other' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "not json" "$(kiso_quit 1795400001)" "kiso broken")
check "#516: a config that no longer parses fails" "$(grep -c '^  FAIL kiso broken' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "not json at all"$'\n'"$(kiso_quit 1795400001)" "kiso garbage")
check "#516: a log line that is not JSON is skipped, not the end of the read" "$(grep -c '^  skip kiso garbage' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run '{"enabled": true, "speak_only": ["%1"]}' "$(kiso_quit 1795400001)" "kiso on" '{"enabled": false, "speak_only": ["%1"]}')
check "#516: turned on (a quit beside it from a daemon swap) is no toggle off, and fails" "$(grep -c '^  FAIL kiso on' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off {}" "$(kiso_quit 1795400001)" "kiso trailing")
check "#516: an object with another value after it (keryx cannot read it) fails" "$(grep -c '^  FAIL kiso trailing' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "$kiso_off" "$(kiso_quit 1795400001)" "kiso same off" "$kiso_off")
check "#516: an unchanged file that was already off passes, quit or not" "$(grep -c '^  ok   kiso same off' <<<"$kiso_out")" "1"
kiso_out=$(kiso_run "still not json" "$(kiso_quit 1795400001)" "kiso both" "not json")
check "#516: a config unreadable before and after, but changed, fails" "$(grep -c '^  FAIL kiso both' <<<"$kiso_out")" "1"
rm -f -- "$kiso_cfg" "$kiso_orig" "$kiso_log"

echo "briefing sync"
git init -q --bare "$work/brief-remote.git"
git clone -q "$work/brief-remote.git" "$work/brief" 2>/dev/null
git -C "$work/brief" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init && git -C "$work/brief" push -q origin HEAD 2>/dev/null
printf '#!/usr/bin/env bash\n[[ -e %s ]] && { echo "leak: token"; exit 1; }\nexit 0\n' "$work/leak" >"$work/bin/gitleaks"; chmod +x "$work/bin/gitleaks"
bsync() { BRIEFING_DIR="$work/brief" FLEET_GITLEAKS="$work/bin/gitleaks" GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t bash "$here/sync-briefing.sh" 2>/dev/null; echo $?; }
check "nothing changed: no commit" "$(bsync) $(git -C "$work/brief" rev-list --count HEAD)" "0 1"
printf 'q\n' >"$work/brief/queue.md"; printf 'n\n' >"$work/brief/needs-you.md"; printf 'x\n' >"$work/brief/notes.txt"
mkdir -p "$work/brief/reports" "$work/brief/rehearsal/t"; printf 'r\n' >"$work/brief/reports/r.md"; printf 'a\n' >"$work/brief/rehearsal/t/talk.mp3"
touch "$work/leak"
check "a gitleaks finding blocks the commit, and is logged" "$(bsync) $(git -C "$work/brief" rev-list --count HEAD) $(jq -r 'select(.message | contains("gitleaks found")) | .level' "$FLEET_LOG")" "1 1 ERROR"
check "and leaves nothing staged" "$(git -C "$work/brief" diff --cached --name-only | wc -l)" "0"
rm -f "$work/leak"
printf '#!/usr/bin/env bash\necho "ERR [git] fatal: bad object" >&2\nexit 0\n' >"$work/bin/gitleaks-err"; chmod +x "$work/bin/gitleaks-err"
check "a scanner that exits 0 with an error is no verdict" \
  "$(BRIEFING_DIR="$work/brief" FLEET_GITLEAKS="$work/bin/gitleaks-err" bash "$here/sync-briefing.sh" 2>/dev/null; echo $?) $(git -C "$work/brief" rev-list --count HEAD)" "1 1"
check "a change is committed and pushed" "$(bsync) $(git -C "$work/brief-remote.git" rev-list --count HEAD)" "0 2"
check "only the briefing's own files go in: needs-you.md, worker reports and rehearsal audio included" "$(git -C "$work/brief" show --name-only --format= HEAD | paste -sd' ')" "needs-you.md queue.md rehearsal/t/talk.mp3 reports/r.md"
git -C "$work/brief" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "a prune commit"
touch "$work/leak"
check "a commit about to be pushed is scanned first" "$(bsync) $(git -C "$work/brief-remote.git" rev-list --count HEAD)" "1 2"
rm -f "$work/leak"; mkdir "$work/brief/.git/rebase-merge"
check "an unfinished rebase is left for a person" "$(bsync) $(git -C "$work/brief-remote.git" rev-list --count HEAD)" "1 2"
rmdir "$work/brief/.git/rebase-merge"
check "a commit made while the tree is clean is still pushed" "$(bsync) $(git -C "$work/brief-remote.git" rev-list --count HEAD)" "0 3"
git clone -q "$work/brief-remote.git" "$work/brief-phone" 2>/dev/null
printf 'ticked\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" add README.md && git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -q -m phone && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'q2\n' >"$work/brief/queue.md"
check "a push the remote rejects rebases once and lands both" "$(bsync) $(git -C "$work/brief-remote.git" rev-list --count HEAD)" "0 5"
printf 'o\n' >"$work/brief/other.md"; git -C "$work/brief" add other.md && git -C "$work/brief" -c user.name=t -c user.email=t@t commit -q -m other && git -C "$work/brief" push -q origin HEAD 2>/dev/null
git -C "$work/brief-phone" pull -q 2>/dev/null; printf 'ticked again\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam phone2 && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'o\nan edit in progress\n' >"$work/brief/other.md"; printf 'q3\n' >"$work/brief/queue.md"
check "a rejected push with edits in the tree waits rather than rebasing over them" \
  "$(bsync) $(tail -1 "$work/brief/other.md") $(git -C "$work/brief" ls-files -u | wc -l)" "1 an edit in progress 0"
git -C "$work/brief" checkout -q -- other.md
check "once the tree is clean it rebases and pushes" "$(bsync) $(git -C "$work/brief" rev-list --count '@{u}..HEAD')" "0 0"
printf 'm\n' >"$work/brief/claude-morning.md"
check "#277: a file under its old name is still committed" "$(bsync) $(git -C "$work/brief" show --name-only --format= HEAD)" "0 claude-morning.md"
mv "$work/brief/claude-morning.md" "$work/brief/morning.md"
check "#277: a plain mv to the new name commits as one rename and leaves neither name behind" \
  "$(bsync) $(git -C "$work/brief" show -M --name-status --format= HEAD | tr '\t' ' ' | paste -sd' ') $(git -C "$work/brief" status --porcelain -- claude-morning.md morning.md | wc -l)" "0 R100 claude-morning.md morning.md 0"
printf 'old digest\n' >"$work/brief/today.md"
check "a retired today.md that is still tracked: its deletion commits" \
  "$(bsync) $(rm -f "$work/brief/today.md"; bsync) $(git -C "$work/brief" show --name-status --format= HEAD | tr '\t' ' ') $(git -C "$work/brief" ls-files today.md | wc -l)" "0 0 D today.md 0"

# #932: briefing sync streak state, orchestrator alert on 3rd failure, doctor check, secret/control-char filtering.
rm -f -- "$FLEET_STATE/sync-briefing.state" "$FLEET_STATE/orchestrator.pane"
# The alert goes only to a pane that runs Claude Code, so this fake runs under that name.
printf '%s' '{"above":["idle"],"on_submit":"none"}' >"$work/bsync932.json"; : >"$work/bsync932.log"
bp932=$(t new-window -d -P -F '#{pane_id}' -t fleet: "exec -a claude $(command -v python3) -I $fake $work/bsync932.json $work/bsync932.log"); settle
printf '%s\n' "$bp932" >"$FLEET_STATE/orchestrator.pane"
cat >"$work/bin/gitleaks-932" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >"$GL_ARGS"
if [[ -e $GL_FAIL ]]; then
  cat "$GL_FAIL"
  exit 1
fi
exit 0
STUB
chmod +x "$work/bin/gitleaks-932"
bsync932() {
  local now=${1:-1700000000}
  shift || true
  FLEET_NOW="$now" FLEET_SYNC_LOCK_WAIT=1 GL_ARGS="$work/gl932.args" GL_FAIL="$work/gl932.out" \
    BRIEFING_DIR="${BS_DIR:-$work/brief}" FLEET_GITLEAKS="${BS_GL:-$work/bin/gitleaks-932}" \
    GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t \
    bash "$here/sync-briefing.sh" "$@" 2>/dev/null
  echo $?
}
bdoc932() {
  FLEET_NOW=${1:-1700000000} FLEET_HEAVY_LOCK="$work/heavy.lock" FLEET_SYSTEMCTL="$work/no-systemctl" \
    FLEET_PS=/bin/true FLEET_CURL="$work/no-curl" FLEET_TAILSCALE="$work/no-ts" FLEET_TASKLIST="$work/no-tl" \
    FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent \
    bash "$here/doctor.sh" 2>/dev/null | grep -E '^(ok|warn|FAIL) +briefing sync:'
}
log_since() { tail -n +"$(( $1 + 1 ))" "$FLEET_LOG"; }
submit_count932() { grep -c '^SUBMIT ' "$work/bsync932.log"; }

check "#932: doctor is ok with no state file" "$(bdoc932 1700000000)" "ok   briefing sync: no failing streak"
printf 'q932\n' >"$work/brief/queue.md"
cat >"$work/gl932.out" <<'OUT'
Finding:     token=FAKE_SECRET_932_VALUE
Secret:      FAKE_SECRET_932_VALUE
Match:       FAKE_SECRET_932_VALUE
RuleID:      generic-api-key
File:        queue.md
OUT
: >"$FLEET_LOG"
rc1=$(bsync932 1700000000)
err1=$(jq -r 'select(.target == "fleet::sync-briefing" and .level == "ERROR") | .level' "$FLEET_LOG" | wc -l)
st1=$(cat "$FLEET_STATE/sync-briefing.state" 2>/dev/null)
d1=$(bdoc932 1700000000)
check "#932: --redact is passed to gitleaks" "$(grep -c -- '--redact' "$work/gl932.args")" "1"
check "#932: 1st failure exits 1, records streak=1, logs ERROR, sends no alert, doctor warns" \
  "$rc1 $(grep -c '^count=1$' <<<"$st1") $(grep -c '^alerted=0$' <<<"$st1") $(submit_count932) $err1 $(grep -c '^warn briefing sync: failed 1 run in a row.*generic-api-key in queue.md$' <<<"$d1")" \
  "1 1 1 0 1 1"

l0=$(wc -l <"$FLEET_LOG")
rc2=$(bsync932 1700000300)
above_info2=$(log_since "$l0" | jq -r 'select(.target == "fleet::sync-briefing" and (.level == "ERROR" or .level == "WARN")) | .level' | wc -l)
d2=$(bdoc932 1700000300)
check "#932: 2nd failure increments to 2, logs nothing above INFO, sends no alert, doctor warns with age" \
  "$rc2 $(grep -c '^count=2$' "$FLEET_STATE/sync-briefing.state") $(submit_count932) $above_info2 $(grep -c '^warn briefing sync: failed 2 runs in a row.*(5 min): gitleaks: generic-api-key in queue.md$' <<<"$d2")" \
  "1 1 0 0 1"

# Lock contention ("Another sync holds the lock") is neither a failure nor a success.
exec 8>"$work/brief/.git/fleet-sync.lock"; flock 8
l0=$(wc -l <"$FLEET_LOG")
rc_lock=$(bsync932 1700000600)
exec 8>&-
check "#932: lock held exits 0 without changing count or removing state file" \
  "$rc_lock $(grep -c '^count=2$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^since=1700000000$' "$FLEET_STATE/sync-briefing.state")" \
  "0 1 1"

l0=$(wc -l <"$FLEET_LOG")
rc3=$(bsync932 1700000900)
err3=$(log_since "$l0" | jq -r 'select(.target == "fleet::sync-briefing" and .level == "ERROR") | .level' | wc -l)
d3=$(bdoc932 1700000900)
msg3=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
check "#932: 3rd failure alerts orchestrator once, logs ERROR, doctor FAILS" \
  "$rc3 $(grep -c '^count=3$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^alerted=1$' "$FLEET_STATE/sync-briefing.state") $(submit_count932) $err3 $(grep -c '^FAIL briefing sync: failed 3 runs in a row.*(15 min): gitleaks: generic-api-key in queue.md$' <<<"$d3")" \
  "1 1 1 1 1 1"
check "#932: alert message names rule and file" \
  "$(has "$msg3" "generic-api-key") $(has "$msg3" "queue.md")" "yes yes"
check "#932: fake secret never reaches message, state file, doctor line, or fleet log" \
  "$(has "$msg3" "FAKE_SECRET_932_VALUE") $(has "$(cat "$FLEET_STATE/sync-briefing.state")" "FAKE_SECRET_932_VALUE") $(has "$d3" "FAKE_SECRET_932_VALUE") $(has "$(cat "$FLEET_LOG")" "FAKE_SECRET_932_VALUE")" \
  "no no no no"

l0=$(wc -l <"$FLEET_LOG")
rc4=$(bsync932 1700001200)
above_info4=$(log_since "$l0" | jq -r 'select(.target == "fleet::sync-briefing" and (.level == "ERROR" or .level == "WARN")) | .level' | wc -l)
check "#932: 4th failure does not alert again and logs nothing above INFO" \
  "$rc4 $(grep -c '^count=4$' "$FLEET_STATE/sync-briefing.state") $(submit_count932) $above_info4" \
  "1 1 1 0"

rm -f -- "$work/gl932.out"
l0=$(wc -l <"$FLEET_LOG")
rc_ok=$(bsync932 1700001500)
rec_log=$(log_since "$l0" | jq -r 'select(.level == "INFO" and (.message | contains("recovered"))) | [.failures, .duration_s] | join(" ")' | tail -1)
check "#932: good run clears state file, logs INFO with duration, doctor ok" \
  "$rc_ok $([[ -e $FLEET_STATE/sync-briefing.state ]] && echo exists || echo gone) $rec_log $(bdoc932 1700001500)" \
  "0 gone 4 1500 ok   briefing sync: no failing streak"

# New streak after clear alerts again.
printf 'q932-b\n' >"$work/brief/queue.md"
printf 'RuleID: rule-2\nFile: needs-you.md\n' >"$work/gl932.out"
bsync932 1700002000 >/dev/null; bsync932 1700002300 >/dev/null; bsync932 1700002600 >/dev/null
check "#932: new streak after clear alerts again" "$(submit_count932)" "2"
rm -f -- "$work/gl932.out"; bsync932 1700002900 >/dev/null

# Failed send does not change sync's exit code and is retried on the next run.
printf 'q932-c\n' >"$work/brief/queue.md"
printf 'RuleID: rule-retry\nFile: queue.md\n' >"$work/gl932.out"
state bsync932 '{"above":["idle"],"input":"AJ typing","on_submit":"none"}'; settle
bsync932 1700003000 >/dev/null; bsync932 1700003300 >/dev/null
rc_fail_send=$(bsync932 1700003600)
check "#932: failed send keeps exit 1, alerted=0, and sends nothing" \
  "$rc_fail_send $(grep -c '^alerted=0$' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "1 1 2"
state bsync932 '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle
rc_retry=$(bsync932 1700003900)
check "#932: next failing run retries the failed send and sets alerted=1" \
  "$rc_retry $(grep -c '^alerted=1$' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "1 1 3"
rm -f -- "$work/gl932.out"; bsync932 1700004200 >/dev/null

# Missing orchestrator.pane also retries on next run when restored.
printf 'q932-d\n' >"$work/brief/queue.md"
printf 'RuleID: rule-nopane\nFile: queue.md\n' >"$work/gl932.out"
rm -f -- "$FLEET_STATE/orchestrator.pane"
bsync932 1700005000 >/dev/null; bsync932 1700005300 >/dev/null; rc_nopane=$(bsync932 1700005600)
check "#932: missing orchestrator.pane keeps exit 1 and alerted=0" \
  "$rc_nopane $(grep -c '^alerted=0$' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "1 1 3"
printf '%s\n' "$bp932" >"$FLEET_STATE/orchestrator.pane"
bsync932 1700005900 >/dev/null
check "#932: restored orchestrator.pane delivers retry on 4th failure" \
  "$(grep -c '^alerted=1$' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "1 4"
rm -f -- "$work/gl932.out"; bsync932 1700006200 >/dev/null

# The alert waits for a move of the orchestrator, goes only to a pane he runs in, and reads as the fleet's.
printf 'q932-lock\n' >"$work/brief/queue.md"
printf 'RuleID: rule-lock\nFile: queue.md\n' >"$work/gl932.out"
printf 'since=1700006000\ncount=2\nalerted=0\nreason=earlier\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
exec 8>>"$FLEET_STATE/.schedule-tick.lock"; flock 8
bsync932 1700006300 >/dev/null
exec 8>&-
check "#932 r5: no alert while a move holds the tick lock" \
  "$(grep '^alerted=' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "alerted=0 4"
notorch932=$(pane notorch932 '{"above":["idle"],"on_submit":"none"}'); settle
printf '%s\n' "$notorch932" >"$FLEET_STATE/orchestrator.pane"
bsync932 1700006400 >/dev/null
check "#932 r5: no alert to a recorded pane that runs no Claude Code" \
  "$(grep '^alerted=' "$FLEET_STATE/sync-briefing.state") $(grep -c '^SUBMIT ' "$work/notorch932.log")" "alerted=0 0"
t kill-window -t "$notorch932"
printf '%s\n' "$bp932" >"$FLEET_STATE/orchestrator.pane"
bsync932 1700006500 >/dev/null
check "#932 r5: the alert goes out once the move is over" \
  "$(grep '^alerted=' "$FLEET_STATE/sync-briefing.state") $(submit_count932)" "alerted=1 5"
msg_own=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
check "#932 r5: a handoff reads the alert as the fleet's words, not AJ's" \
  "$(bash -c '. "$1/lib.sh"; [[ $2 =~ $FLEET_PROMPT_RE ]] && echo fleet || echo aj' _ "$here" "${msg_own#SUBMIT }")" "fleet"
rm -f -- "$work/gl932.out"; bsync932 1700006600 >/dev/null

# Secret without RuleID/File and control characters in RuleID/File.
printf 'q932-e\n' >"$work/brief/queue.md"
printf 'leak: RAW_SECRET_932_SHOULD_NOT_APPEAR\n' >"$work/gl932.out"
bsync932 1700007000 >/dev/null; bsync932 1700007300 >/dev/null; bsync932 1700007600 >/dev/null
msg_raw=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
d_raw=$(bdoc932 1700007600)
check "#932: raw leak output without RuleID/File never leaks secret" \
  "$(has "$msg_raw" "RAW_SECRET_932") $(has "$(cat "$FLEET_STATE/sync-briefing.state")" "RAW_SECRET_932") $(has "$d_raw" "RAW_SECRET_932") $(has "$(cat "$FLEET_LOG")" "RAW_SECRET_932")" \
  "no no no no"
rm -f -- "$work/gl932.out"; bsync932 1700007900 >/dev/null

printf 'q932-f\n' >"$work/brief/queue.md"
printf 'RuleID: \e[31mbad-rule\e[0m\x07\r\nFile: reports/q\tueue\x03.md\nSecret: CTRL_SECRET_932\n' >"$work/gl932.out"
bsync932 1700008000 >/dev/null; bsync932 1700008300 >/dev/null; bsync932 1700008600 >/dev/null
st_ctrl=$(cat "$FLEET_STATE/sync-briefing.state")
msg_ctrl=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
has_ctrl=$(LC_ALL=C grep -c '[[:cntrl:]]' <<<"${msg_ctrl#SUBMIT }")
check "#932: control chars and ANSI escapes are stripped from reason and message, secret excluded" \
  "$has_ctrl $(has "$st_ctrl" "bad-rule in reports/") $(has "$msg_ctrl" "bad-rule in reports/") $(has "$msg_ctrl" "CTRL_SECRET_932")" \
  "0 yes yes no"
rm -f -- "$work/gl932.out"; bsync932 1700008900 >/dev/null

# Broken state files (empty, half-written, non-numeric, symlink) -> "no streak known", no crash.
printf 'q932-g\n' >"$work/brief/queue.md"
printf 'RuleID: r\nFile: queue.md\n' >"$work/gl932.out"
for broken in "" $'since=1700000000\ncount=2\n' $'since=abc\ncount=2\nalerted=0\nreason=x\nend=1\n' $'since=1700000000\ncount=bad\nalerted=0\nreason=x\nend=1\n' $'since=1700000000\ncount=0\nalerted=0\nreason=x\nend=1\n'; do
  printf '%s' "$broken" >"$FLEET_STATE/sync-briefing.state"
  check "#932: broken state file -> doctor ok, next failure starts at count=1" \
    "$(bdoc932 1700009000)|$(bsync932 1700009000) $(grep -c '^count=1$' "$FLEET_STATE/sync-briefing.state")" \
    "ok   briefing sync: no failing streak|1 1"
done
printf 'keep\n' >"$work/symtarget932"
ln -sf "$work/symtarget932" "$FLEET_STATE/sync-briefing.state"
check "#932: symlink state file -> doctor warns non-regular, replaced atomically on failure" \
  "$(bdoc932 1700009000)|$(bsync932 1700009000) $([[ -L $FLEET_STATE/sync-briefing.state ]] && echo link || echo file) $(cat "$work/symtarget932")" \
  "warn briefing sync: state file is not a regular file: $FLEET_STATE/sync-briefing.state|1 file keep"
rm -f -- "$work/symtarget932" "$work/gl932.out"; bsync932 1700009300 >/dev/null

# Finding 1: only top-level entry from fixed paths list is reported; secrets in any filename shape never reach any sink.
mkdir -p "$work/brief/reports"
printf 'dated\n' >"$work/brief/reports/2026-12-21-review.md"
printf 'RuleID: generic-api-key\nFile: reports/2026-12-21-review.md\n' >"$work/gl932.out"
bsync932 1700009400 >/dev/null
check "#932 F1: dated file under reports/ reports top-level reports/" \
  "$(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" "reason=gitleaks: generic-api-key in reports/"
rm -f -- "$work/gl932.out"; bsync932 1700009450 >/dev/null

# All 4 filename shapes from r2 (Heroku UUID, AWS with /, split PAT across dirs, base64url with - and _) + outside path.
s_her_a="12345678-1234"; s_her_b="-1234-1234-1234567890ab"
s_aws_a="wJalrXUtnFEMI"; s_aws_b="/K7MDENG/bPxRfiCYzEXAMPLE9"
s_pat_a="ghp_aB3cD4eF5gH6"; s_pat_b="iJ7kL8mN9oP0qR1sT2uV3wX4"
s_b64_a="Zx9_Qw3eRt-7yU"; s_b64_b="iOp2AsDf_GhJk-8oP1"
for shape_case in \
  "heroku|heroku-api-key|reports/heroku ${s_her_a}${s_her_b}.txt|${s_her_b}|reports/" \
  "aws|aws-access-token|reports/aws_secret_access_key=${s_aws_a}${s_aws_b}.txt|${s_aws_a}|reports/" \
  "splitpat|github-pat|reports/${s_pat_a}/${s_pat_b}.txt|${s_pat_b}|reports/" \
  "base64url|generic-api-key|reports/session ${s_b64_a}${s_b64_b}.txt|${s_b64_b}|reports/" \
  "outside|generic-api-key|other/secret_${s_b64_b}.txt|${s_b64_b}|"; do
  IFS='|' read -r sc_name sc_rule sc_path sc_needle sc_want_dir <<<"$shape_case"
  printf 'k-%s\n' "$sc_name" >"$work/brief/queue.md"
  printf 'RuleID: %s\nFile: %s\n' "$sc_rule" "$sc_path" >"$work/gl932.out"
  l0=$(wc -l <"$FLEET_LOG")
  bsync932 1700009500 >/dev/null; bsync932 1700009520 >/dev/null; bsync932 1700009540 >/dev/null
  sc_msg=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
  sc_st=$(cat "$FLEET_STATE/sync-briefing.state")
  sc_doc=$(bdoc932 1700009540)
  sc_log=$(log_since "$l0")
  want_reason="reason=gitleaks: $sc_rule${sc_want_dir:+ in $sc_want_dir}"
  check "#932 F1 ($sc_name): top-level only and secret absent from all 4 sinks" \
    "$(grep '^reason=' <<<"$sc_st") $(has "$sc_st" "$sc_needle") $(has "$sc_log" "$sc_needle") $(has "$sc_doc" "$sc_needle") $(has "$sc_msg" "$sc_needle")" \
    "$want_reason no no no no"
  rm -f -- "$work/gl932.out"; bsync932 1700009560 >/dev/null
done

if command -v gitleaks >/dev/null 2>&1; then
  rk_a="ghp_"; rk_b="aB3cD4eF5gH6iJ7kL8mN9oP0qR1sT2uV3wX4"
  rk="${rk_a}${rk_b}"
  hu_a="9f8e7d6c-5b4a"; hu_b="-4321-8765-1234567890ef"
  hu="${hu_a}${hu_b}"
  aw_a="wJalrXUtnFEMI"; aw_b="/K7MDENG/bPxRfiCYz9876543"
  aw="${aw_a}${aw_b}"
  for real_case in \
    "heroku|reports/heroku ${hu}.txt|HEROKU_API_KEY=${hu}|${hu_b}" \
    "aws|reports/aws_secret_access_key=${aw}.txt|token=${rk}|${aw_a}" \
    "splitpat|reports/${rk:0:12}/${rk:12}.txt|token=${rk}|${rk_b}" \
    "base64url|reports/session ${s_b64_a}${s_b64_b}.txt|token=${rk}|${s_b64_b}" \
    "dated|reports/2026-12-21-review.md|token=${rk}|${rk_b}"; do
    IFS='|' read -r rc_name rc_path rc_body rc_needle <<<"$real_case"
    mkdir -p "$work/brief/$(dirname "$rc_path")"
    printf '%s\n' "$rc_body" >"$work/brief/$rc_path"
    l0=$(wc -l <"$FLEET_LOG")
    BS_GL=$(command -v gitleaks) bsync932 1700009600 >/dev/null
    BS_GL=$(command -v gitleaks) bsync932 1700009620 >/dev/null
    BS_GL=$(command -v gitleaks) bsync932 1700009640 >/dev/null
    rc_msg=$(grep '^SUBMIT ' "$work/bsync932.log" | tail -1)
    rc_st=$(cat "$FLEET_STATE/sync-briefing.state")
    rc_doc=$(bdoc932 1700009640)
    rc_log=$(log_since "$l0")
    check "#932 F1 real gitleaks ($rc_name): reports/ only and secret absent from all 4 sinks" \
      "$(has "$rc_st" " in reports/") $(has "$rc_st" "$rc_needle") $(has "$rc_log" "$rc_needle") $(has "$rc_doc" "$rc_needle") $(has "$rc_msg" "$rc_needle")" \
      "yes no no no no"
    rm -f -- "$work/brief/$rc_path"
    [[ $(dirname "$rc_path") != reports ]] && rmdir -p --ignore-fail-on-non-empty "$work/brief/$(dirname "$rc_path")" 2>/dev/null || true
    git -C "$work/brief" checkout -q -- reports/2026-12-21-review.md 2>/dev/null || true
    BS_GL=$(command -v gitleaks) bsync932 1700009660 >/dev/null
  done
fi

# Finding 4: gitleaks that cannot run reports exit code instead of "gitleaks blocked commit".
printf 'q932-f4\n' >"$work/brief/queue.md"
rc_nogl=$(BS_GL="$work/no-such-gitleaks" bsync932 1700009800)
check "#932 F4: missing gitleaks binary reports no verdict with exit 127" \
  "$rc_nogl $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" "1 reason=gitleaks gave no verdict (exit 127)"
bsync932 1700009850 >/dev/null

# Finding 2: hanging push and hanging pull time out and count as failures.
printf 'q932-f2a\n' >"$work/brief/queue.md"
printf '#!/usr/bin/env bash\nsleep 5\n' >"$work/brief-remote.git/hooks/pre-receive"
chmod +x "$work/brief-remote.git/hooks/pre-receive"
rc_pt=$(FLEET_PUSH_TIMEOUT=1 bsync932 1700009900)
rm -f -- "$work/brief-remote.git/hooks/pre-receive"
check "#932 F2: hanging push times out and counts as failure" \
  "$rc_pt $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=push timed out after 1s"
bsync932 1700009920 >/dev/null

git -C "$work/brief-phone" pull -q 2>/dev/null
printf 'phone-f2b\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam phonef2b && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'q932-f2b\n' >"$work/brief/queue.md"
mkdir -p "$work/pullhang"
real_git932=$(command -v git)
cat >"$work/pullhang/git" <<EOF
#!/usr/bin/env bash
if [[ \$1 == pull ]]; then sleep 5; fi
exec "$real_git932" "\$@"
EOF
chmod +x "$work/pullhang/git"
rc_plt=$(PATH="$work/pullhang:$PATH" FLEET_PULL_TIMEOUT=1 bsync932 1700009940)
rm -rf -- "$work/pullhang"
check "#932 F2: hanging pull times out and counts as failure" \
  "$rc_plt $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=pull timed out after 1s"
bsync932 1700009960 >/dev/null

# Finding 3: sync_ok runs BEFORE mirror, so a failing/killed mirror never leaves the old streak behind.
printf 'since=1700009900\ncount=2\nalerted=0\nreason=gitleaks: r in queue.md\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
cat >"$work/bin/rclone-932" <<EOF
#!/usr/bin/env bash
[[ \$1 == listremotes ]] && { echo gdrive:; exit 0; }
if [[ \$1 == sync ]]; then
  [[ -e $FLEET_STATE/sync-briefing.state ]] && echo exists >"$work/f3.seen" || echo gone >"$work/f3.seen"
fi
exit 0
EOF
chmod +x "$work/bin/rclone-932"
printf 'q932-f3\n' >"$work/brief/queue.md"
FLEET_BRIEFING_DRIVE=gdrive:fleet-briefing FLEET_RCLONE="$work/bin/rclone-932" bsync932 1700009980 >/dev/null
check "#932 F3: state file is cleared before mirror runs" "$(cat "$work/f3.seen" 2>/dev/null)" "gone"
rm -f -- "$work/f3.seen" "$work/bin/rclone-932" "$work/brief/.git/fleet-drive-mirror.head"

# Finding 5: unwritable state file/folder logs ERROR naming the file, and doctor warns without hiding FAIL.
printf 'q932-f5\n' >"$work/brief/queue.md"
printf 'RuleID: r5\nFile: queue.md\n' >"$work/gl932.out"
chmod 555 "$FLEET_STATE"
if ! touch "$FLEET_STATE/.wcheck932" 2>/dev/null; then
  l0=$(wc -l <"$FLEET_LOG")
  bsync932 1700009990 >/dev/null
  err_w=$(log_since "$l0" | jq -r 'select(.level == "ERROR" and (.message | contains("could not write state file"))) | .file' | tail -1)
  d_ro=$(bdoc932 1700009990)
  chmod 755 "$FLEET_STATE"
  printf 'since=1700009000\ncount=2\nalerted=0\nreason=r5\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
  chmod 555 "$FLEET_STATE"
  s0=$(submit_count932)
  bsync932 1700009991 >/dev/null; bsync932 1700009992 >/dev/null; bsync932 1700009993 >/dev/null
  s_after=$(( $(submit_count932) - s0 ))
  d_ro2=$(bdoc932 1700009990)
  chmod 755 "$FLEET_STATE"
  printf 'since=1700009000\ncount=3\nalerted=1\nreason=r5\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
  chmod 555 "$FLEET_STATE"
  d_ro3=$(bdoc932 1700009990)
  chmod 755 "$FLEET_STATE"
  check "#932 F5: unwritable state folder logs ERROR, sends no repeat alert, doctor warns and preserves FAIL" \
    "$err_w|$s_after|$(grep -c '^warn briefing sync: state folder is not writable:' <<<"$d_ro")|$(grep -c '^warn briefing sync:.*; state folder is not writable:' <<<"$d_ro2")|$(grep -c '^FAIL briefing sync:.*; state folder is not writable:' <<<"$d_ro3")" \
    "$FLEET_STATE/sync-briefing.state|0|1|1|1"
else
  chmod 755 "$FLEET_STATE"; rm -f -- "$FLEET_STATE/.wcheck932"
fi
rm -f -- "$FLEET_STATE/sync-briefing.state" "$work/gl932.out"; bsync932 1700009995 >/dev/null
mkdir "$FLEET_STATE/sync-briefing.state"
check "#932 F5: directory at state path warns in doctor" \
  "$(grep -c '^warn briefing sync: state file is not a regular file:' <<<"$(bdoc932 1700009995)")" "1"
l0=$(wc -l <"$FLEET_LOG")
bsync932 1700009996 >/dev/null
err_rm=$(log_since "$l0" | jq -r 'select(.level == "ERROR" and (.message | contains("could not remove state file"))) | .file' | tail -1)
check "#932 F5: unremovable state path logs ERROR on success" "$err_rm" "$FLEET_STATE/sync-briefing.state"
rmdir "$FLEET_STATE/sync-briefing.state"

# Stderr preserved across lock open, and timeout env caps keep total under 480s.
printf 'q932-stderr\n' >"$work/brief/queue.md"
printf 'RuleID: r-err\nFile: queue.md\n' >"$work/gl932.out"
FLEET_NOW=1700009996 FLEET_SYNC_LOCK_WAIT=1 GL_ARGS="$work/gl932.args" GL_FAIL="$work/gl932.out" \
  BRIEFING_DIR="$work/brief" FLEET_GITLEAKS="$work/bin/gitleaks-932" \
  bash "$here/sync-briefing.sh" 2>"$work/err932" >/dev/null || true
check "#932 r2: failing run after lock open still writes log line to stderr" \
  "$(grep -c 'ERROR briefing sync:' "$work/err932")" "1"
rm -f -- "$work/err932" "$work/gl932.out"; bsync932 1700009996 >/dev/null
check "#932 r2 nit: oversized timeout env vars are refused (exit 2)" \
  "$(FLEET_PUSH_TIMEOUT=91 bash "$here/sync-briefing.sh" 2>/dev/null; echo -n "$? "; FLEET_PULL_TIMEOUT=91 bash "$here/sync-briefing.sh" 2>/dev/null; echo -n "$? "; FLEET_SYNC_LOCK_WAIT=61 bash "$here/sync-briefing.sh" 2>/dev/null; echo -n "$? "; FLEET_FETCH_TIMEOUT=121 bash "$here/sync-briefing.sh" 2>/dev/null; echo $?)" \
  "2 2 2 2"

# Nits: git commit failed, unpushed-commits scan (--log-opts), and unwritable lock file.
printf 'q932-n1\n' >"$work/brief/queue.md"
printf '#!/usr/bin/env bash\nexit 1\n' >"$work/brief/.git/hooks/pre-commit"
chmod +x "$work/brief/.git/hooks/pre-commit"
rc_cm=$(bsync932 1700009997)
rm -f -- "$work/brief/.git/hooks/pre-commit"
check "#932 nit: git commit failed counts in state file" \
  "$rc_cm $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=git commit failed"
bsync932 1700009998 >/dev/null

git -C "$work/brief" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "unpushed-932"
printf 'RuleID: unpushed-rule\nFile: queue.md\n' >"$work/gl932.out"
rc_up=$(bsync932 1700009999)
check "#932 nit: unpushed-commits scan failure counts in state file" \
  "$rc_up $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=gitleaks: unpushed-rule in queue.md"
check "#932 r3: the unpushed-commits scan is redacted too" \
  "$(grep -c -- '--log-opts.*--redact' "$work/gl932.args")" "1"
rm -f -- "$work/gl932.out"; bsync932 1700010000 >/dev/null

rm -f -- "$work/brief/.git/fleet-sync.lock"
mkdir "$work/brief/.git/fleet-sync.lock"
rc_lkbad=$(bsync932 1700010001)
rmdir "$work/brief/.git/fleet-sync.lock"
check "#932 nit: unwritable lock file fails and counts instead of reading as held" \
  "$rc_lkbad $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=cannot open sync lock"
bsync932 1700010002 >/dev/null

# A git add or git status that fails is a failing run: it keeps the streak and never reads as recovered.
printf 'since=1700009000\ncount=2\nalerted=1\nreason=earlier\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
printf 'q932-add\n' >"$work/brief/queue.md"
: >"$work/brief/.git/index.lock"
l0=$(wc -l <"$FLEET_LOG")
rc_add=$(bsync932 1700010003)
rm -f -- "$work/brief/.git/index.lock"
check "#932 r3: a failed git add counts, keeps the streak and names the lock" \
  "$rc_add $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state") $(log_since "$l0" | grep -c recovered)" \
  "1 count=3 reason=git add failed (exit 128); .git/index.lock exists 0"
bsync932 1700010004 >/dev/null
check "#932 r3: once the lock is gone the edit is pushed and the streak clears" \
  "$(git -C "$work/brief-remote.git" show HEAD:queue.md) $([[ -e $FLEET_STATE/sync-briefing.state ]] && echo state || echo clear)" \
  "q932-add clear"
cp "$work/brief/.git/index" "$work/index932"
printf 'junk' >"$work/brief/.git/index"
rc_st=$(bsync932 1700010005)
mv -f -- "$work/index932" "$work/brief/.git/index"
check "#932 r3: a failed git status counts as a failure" \
  "$rc_st $(grep '^count=' "$FLEET_STATE/sync-briefing.state") $(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "1 count=1 reason=git status failed (exit 128)"
bsync932 1700010006 >/dev/null

# The line about a file too big to push names its folder, never the file.
mkdir -p "$work/brief/review"
truncate -s 51M "$work/brief/review/FAKE_SECRET_932_NAME.bin"
l0=$(wc -l <"$FLEET_LOG")
rc_big=$(bsync932 1700010007)
rm -f -- "$work/brief/review/FAKE_SECRET_932_NAME.bin"
check "#932 r3: a file over 50 MB is left out and logged by folder only" \
  "$rc_big $(log_since "$l0" | jq -r 'select(.message | contains("over 50 MB")) | .under') $(log_since "$l0" | grep -c FAKE_SECRET_932_NAME)" \
  "0 review/ 0"

# A big file git ignores is no reason to stop: the other edits still go out.
printf 'review/run932/\n' >>"$work/brief/.git/info/exclude"
mkdir -p "$work/brief/review/run932"
truncate -s 51M "$work/brief/review/run932/big.bin"
printf 'q932-ignored\n' >"$work/brief/queue.md"
rc_ign=$(bsync932 1700010007)
check "#932 r4: an ignored file over 50 MB does not stop the sync" \
  "$rc_ign $(git -C "$work/brief-remote.git" show HEAD:queue.md) $([[ -e $FLEET_STATE/sync-briefing.state ]] && echo state || echo clear)" \
  "0 q932-ignored clear"
rm -rf -- "${work:?}/brief/review/run932"

# With no lock to blame, the reason says where git's own message is.
mkdir -p "$work/addfail"
cat >"$work/addfail/git" <<EOF
#!/usr/bin/env bash
if [[ \$1 == add ]]; then exit 128; fi
exec "$real_git932" "\$@"
EOF
chmod +x "$work/addfail/git"
printf 'q932-why\n' >"$work/brief/queue.md"
PATH="$work/addfail:$PATH" bsync932 1700010007 >/dev/null
rm -rf -- "${work:?}/addfail"
check "#932 r4: a git add that fails with no lock points at the journal" \
  "$(grep '^reason=' "$FLEET_STATE/sync-briefing.state")" \
  "reason=git add failed (exit 128); cause: journalctl --user -u fleet-sync-briefing"
bsync932 1700010007 >/dev/null

# The push after the rebase is bounded too: the remote moved, so the first push is refused before the hook runs.
git -C "$work/brief-phone" pull -q 2>/dev/null
printf 'phone-r3\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam phoner3 && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'q932-r3\n' >"$work/brief/queue.md"
printf '#!/usr/bin/env bash\nsleep 12\n' >"$work/brief-remote.git/hooks/pre-receive"
chmod +x "$work/brief-remote.git/hooks/pre-receive"
l0=$(wc -l <"$FLEET_LOG")
rc_p2=$(FLEET_PUSH_TIMEOUT=5 bsync932 1700010008)
rm -f -- "$work/brief-remote.git/hooks/pre-receive"
check "#932 r3: a push that hangs after the rebase times out and counts" \
  "$rc_p2 $(grep '^reason=' "$FLEET_STATE/sync-briefing.state") $(log_since "$l0" | grep -c 'timed out after rebase')" \
  "1 reason=push timed out after 5s 1"
bsync932 1700010009 >/dev/null

# #1048: the reason is the same, what git said is not.
url932=$(git -C "$work/brief" remote get-url origin)
printf 'q932-1048\n' >"$work/brief/queue.md"
: >"$FLEET_LOG"
for i in 1 2 3 4 5 6; do
  git -C "$work/brief" remote set-url origin "$work/gone-$(( i / 5 )).git"
  bsync932 "$((1700010009 + i))" >/dev/null
done
git -C "$work/brief" remote set-url origin "$url932"
bsync932 1700010016 >/dev/null
check "#1048: the briefing sync logs another cause under the same reason at once, and its count" \
  "$(jq -r 'select(.target == "fleet::sync-briefing") | select(.reason or .repeated) | [.event, .times // .streak // .failures, (.said // "" | capture("(?<g>gone-.)").g // "")] | map(tostring) | join("|")' "$FLEET_LOG" | paste -sd' ')" \
  "fleet.briefing.sync_failed|1|gone-0 fleet.briefing.sync_failed|3|gone-0 fleet.log.repeats_ended|4|gone-0 fleet.briefing.sync_failed|5|gone-1 fleet.briefing.sync_recovered|6|"
# An address that differs at each try is the same cause.
printf 'q932-1048-ssh\n' >"$work/brief/queue.md"
: >"$FLEET_LOG"
git -C "$work/brief" remote set-url origin ssh://nowhere.invalid/x.git
for i in 1 2 3 4; do
  said932="Connection reset by 140.82.11$i.4 port 22"
  (( i < 4 )) || said932="Permission denied (publickey)."
  printf '#!/usr/bin/env bash\necho "%s" >&2\nexit 255\n' "$said932" >"$work/ssh932"
  chmod +x "$work/ssh932"
  GIT_SSH_COMMAND="$work/ssh932" bsync932 "$((1700010020 + i))" >/dev/null
done
git -C "$work/brief" remote set-url origin "$url932"
bsync932 1700010026 >/dev/null
check "#1048: an address that moves is no other cause, and a refused key is" \
  "$(jq -r 'select(.target == "fleet::sync-briefing") | select(.reason or .repeated) | [.event, .times // .streak // .failures, (.said // "" | capture("(?<g>reset by|denied)").g // "")] | map(tostring) | join("|")' "$FLEET_LOG" | paste -sd' ')" \
  "fleet.briefing.sync_failed|1|reset by fleet.briefing.sync_failed|3|reset by fleet.log.repeats_ended|3|reset by fleet.briefing.sync_failed|4|denied fleet.briefing.sync_recovered|4|"
# A recovery the log lost: the count stays, and the next failure closes it.
: >"$FLEET_LOG"
gone932() { printf 'q932-lost-%s\n' "$1" >"$work/brief/queue.md"; git -C "$work/brief" remote set-url origin "$work/gone-0.git"; bsync932 "$1" >/dev/null; }
gone932 1700010030
gone932 1700010031
git -C "$work/brief" remote set-url origin "$url932"
FLEET_LOG=/proc/none/fleet.log bsync932 1700010032 >/dev/null
gone932 1700010033
git -C "$work/brief" remote set-url origin "$url932"
bsync932 1700010034 >/dev/null
check "#1048: a recovery the log lost is closed by the next failure" \
  "$(jq -r 'select(.target == "fleet::sync-briefing") | select(.streak or .times or .failures) | [.event, .times // .streak // .failures] | map(tostring) | join("|")' "$FLEET_LOG" | paste -sd' ')" \
  "fleet.briefing.sync_failed|1 fleet.log.repeats_ended|2 fleet.briefing.sync_failed|1 fleet.briefing.sync_recovered|1"

# A state file cut off before its last line is no streak.
printf 'since=1700010000\ncount=3\nalerted=1\nreason=cut off\n' >"$FLEET_STATE/sync-briefing.state"
check "#932 r3: a state file with no end line is not read as a streak" \
  "$(bdoc932 1700010010)" "ok   briefing sync: no failing streak"
rm -f -- "$FLEET_STATE/sync-briefing.state"

# Clock step-back must not give a negative age in doctor or log.
printf 'since=1700010000\ncount=2\nalerted=0\nreason=gitleaks: r in queue.md\nend=1\n' >"$FLEET_STATE/sync-briefing.state"
d_back=$(bdoc932 1700009000)
l0=$(wc -l <"$FLEET_LOG")
bsync932 1700009000 >/dev/null
dur_back=$(log_since "$l0" | jq -r 'select(.message | contains("recovered")) | .duration_s' | tail -1)
check "#932: clock step-back clamps age and duration to 0, never negative" \
  "$(has "$d_back" "(0 s)") $(has "$d_back" "-") $dur_back" "yes no 0"

# Other exit 1 paths (no repo, unfinished rebase, push rejected dirty tree, push failed behind/diverged) count too.
rc_norepo=$(BS_DIR="$work/no-such-brief-932" bsync932 1700011000)
check "#932: no repo counts as failure in state file" \
  "$rc_norepo $(grep -c '^count=1$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^reason=no repo$' "$FLEET_STATE/sync-briefing.state")" "1 1 1"
mkdir "$work/brief/.git/rebase-merge"
rc_reb=$(bsync932 1700011300)
check "#932: unfinished rebase increments streak" \
  "$rc_reb $(grep -c '^count=2$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^reason=unfinished rebase or merge$' "$FLEET_STATE/sync-briefing.state")" "1 1 1"
rmdir "$work/brief/.git/rebase-merge"
bsync932 1700011600 >/dev/null

git -C "$work/brief-phone" pull -q 2>/dev/null; printf 'phone-932\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam phone932 && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'dirty-other\n' >"$work/brief/other.md"; printf 'q932-dirty\n' >"$work/brief/queue.md"
rc_dirty=$(bsync932 1700012000)
check "#932: push rejected with dirty tree counts as failure" \
  "$rc_dirty $(grep -c '^count=1$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^reason=push rejected; tree has edits$' "$FLEET_STATE/sync-briefing.state")" "1 1 1"
git -C "$work/brief" checkout -q -- other.md
bsync932 1700012300 >/dev/null

# Behind/diverged push failure (rebase conflict) counts as failure.
git -C "$work/brief-phone" pull -q 2>/dev/null
printf 'conflict-phone\n' >"$work/brief-phone/queue.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam conflict-phone && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'conflict-local\n' >"$work/brief/queue.md"
rc_div=$(bsync932 1700013000)
check "#932: push failed behind/diverged counts as failure" \
  "$rc_div $(grep -c '^count=1$' "$FLEET_STATE/sync-briefing.state") $(grep -c '^reason=push failed; behind or diverged$' "$FLEET_STATE/sync-briefing.state")" "1 1 1"
git -C "$work/brief" reset -q --hard '@{u}' && git -C "$work/brief" pull -q --ff-only 2>/dev/null
bsync932 1700013300 >/dev/null

t kill-window -t "$bp932"
rm -f -- "$FLEET_STATE/sync-briefing.state" "$FLEET_STATE/orchestrator.pane" "$work/gl932.args" "$work/gl932.out" "$work/bin/gitleaks-932" "$work/bsync932.log" "$work/bsync932.json"
: >"$FLEET_LOG"

echo "briefing mirror to Drive (#380)"
mlog="$work/rclone.log"; : >"$mlog"; : >"$mlog.files"; : >"$mlog.other"
cat >"$work/bin/rclone-stub" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$MLOG"
[[ $1 == listremotes ]] && { echo gdrive:; exit 0; }
if [[ $1 == sync ]]; then
  (cd "$2" && find . -type f | sed 's#^\./##' | sort) >>"$MLOG.files"
  cat "$2/other.md" >>"$MLOG.other" 2>/dev/null
fi
[[ -e $RFAIL ]] && exit 7
exit 0
STUB
chmod +x "$work/bin/rclone-stub"
mkdir -p "$work/mtmp"
msync() { TMPDIR="$work/mtmp" MLOG="$mlog" RFAIL="$work/rclone-fail" BRIEFING_DIR="${MDIR:-$work/brief}" FLEET_GITLEAKS="$work/bin/gitleaks" FLEET_RCLONE="$work/bin/rclone-stub" GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t bash "$here/sync-briefing.sh" 2>/dev/null; echo $?; }
nsync() { grep -c '^sync' "$mlog"; }
lastlog() { jq -r --arg m "$1" 'select(.message | contains($m)) | .level' "$FLEET_LOG" | tail -1; }
D=gdrive:fleet-briefing
printf 'q4\n' >"$work/brief/queue.md"
check "#380: with no remote set, a sync never runs rclone at all (tests and ad-hoc runs leave AJ's Drive alone)" "$(msync) $(grep -c . "$mlog") $(jq -r 'select(.message | startswith("briefing mirror")) | .level' "$FLEET_LOG" | wc -l)" "0 0 0"
printf 'DIRTY, never committed\n' >"$work/brief/other.md"
check "#380: with a remote set, the commit mirrors one way to it" "$(FLEET_BRIEFING_DRIVE=$D msync) $(grep -c "^sync .* $D --checksum" "$mlog")" "0 1"
check "#380: the committed copy goes, never an unscanned edit in the working tree" "$(cat "$mlog.other")" "o"
check "#380: only committed files go (never an untracked file)" "$(grep -c 'notes.txt' "$mlog.files") $(grep -cx 'queue.md' "$mlog.files")" "0 1"
git -C "$work/brief" checkout -q -- other.md
check "#380: an unchanged commit is not mirrored again" "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync)" "0 1"
printf 'q5\n' >"$work/brief/queue.md"; touch "$work/leak"
check "#380: a gitleaks finding in the staged files blocks the mirror" "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync)" "1 1"
git -C "$work/brief" checkout -q -- queue.md
git -C "$work/brief" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "made by hand"
check "#380: a gitleaks finding in a commit about to be pushed blocks the mirror" "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync)" "1 1"
rm -f "$work/leak"; touch "$work/rclone-fail"
check "#380: a failed upload is logged, keeps the sync green, and retries next pass" \
  "$(FLEET_BRIEFING_DRIVE=$D msync) $(lastlog "briefing mirror failed") $(nsync)" "0 WARN 2"
rm -f "$work/rclone-fail"
check "#380: and the next pass mirrors it" "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync)" "0 3"
git -C "$work/brief-phone" pull -q 2>/dev/null; printf 'ticked a third time\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam phone3 && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
printf 'q7\n' >"$work/brief/queue.md"
check "#380: a push that has to rebase first still mirrors" \
  "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync) $(git -C "$work/brief" rev-list --count '@{u}..HEAD')" "0 4 0"
printf 'q8\n' >"$work/brief/queue.md"
check "#380: a remote that rclone does not know is a warning, not an upload" \
  "$(FLEET_BRIEFING_DRIVE=nodrive:x msync) $(lastlog "no such rclone remote") $(nsync)" "0 WARN 4"
lr=$(grep -c '^listremotes' "$mlog"); r=""; for bad in "gdrive:" "gdrive:/" "gdrive:/fleet-briefing" "gdrive:." "gdrive:fleet-briefing/.." "gdrive:a/../b"; do r+="$(FLEET_BRIEFING_DRIVE=$bad msync)"; done
check "#380: a bare remote, its root, or a . or .. step is refused before rclone runs (the sync would delete the rest of the Drive)" \
  "$r $(nsync) $(( $(grep -c '^listremotes' "$mlog") - lr )) $(jq -r 'select(.message | contains("must be remote:folder")) | .level' "$FLEET_LOG" | grep -c ERROR)" "000000 4 0 6"
git init -q --bare "$work/empty-remote.git"; git clone -q "$work/empty-remote.git" "$work/empty" 2>/dev/null
git -C "$work/empty" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init && git -C "$work/empty" push -q origin HEAD 2>/dev/null
check "#380: a commit with no files is refused, so it cannot empty the Drive folder" \
  "$(MDIR="$work/empty" FLEET_BRIEFING_DRIVE=$D msync) $(nsync) $(lastlog "no files to mirror")" "0 4 ERROR"
check "#380 review 2: a space anywhere in the Drive path is refused" \
  "$(FLEET_BRIEFING_DRIVE='gdrive:fleet briefing' msync) $(nsync)" "0 4"
check "#380 review 2: no copy of the commit is left behind in the temp folder" "$(find "$work/mtmp" -mindepth 1 | wc -l)" "0"
mkdir -p "$work/gitcut"
# shellcheck disable=SC2016 # the wrapper's $1 and $@ are its own, written literally
printf '#!/usr/bin/env bash\nif [[ $1 == archive ]]; then %q "$@" | head -c 2048; exit 1; fi\nexec %q "$@"\n' "$(command -v git)" "$(command -v git)" >"$work/gitcut/git"; chmod +x "$work/gitcut/git"
printf 'q9\n' >"$work/brief/queue.md"
check "#380 review 2: a git archive that fails partway is no copy: nothing is uploaded" \
  "$(PATH="$work/gitcut:$PATH" FLEET_BRIEFING_DRIVE=$D msync) $(nsync) $(lastlog "could not copy the commit")" "0 4 WARN"
check "#380 review 2: a new Drive target mirrors the same commit again" \
  "$(FLEET_BRIEFING_DRIVE=$D msync) $(FLEET_BRIEFING_DRIVE=gdrive:other msync) $(nsync)" "0 0 6"
git -C "$work/brief-phone" pull -q 2>/dev/null; printf 'edited on another host\n' >"$work/brief-phone/README.md"
git -C "$work/brief-phone" -c user.name=t -c user.email=t@t commit -qam other-host && git -C "$work/brief-phone" push -q origin HEAD 2>/dev/null
check "#531 review: a clone behind origin with nothing to push mirrors nothing (it would roll Drive back)" \
  "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync) $(lastlog "not at origin's commit")" "0 6 INFO"
git -C "$work/brief" pull -q --ff-only 2>/dev/null
check "#531 review: once it holds origin's commit, it mirrors" "$(FLEET_BRIEFING_DRIVE=$D msync) $(nsync)" "0 7"
url=$(git -C "$work/brief" remote get-url origin)
printf 'q10\n' >"$work/brief/queue.md"; git -C "$work/brief" -c user.name=t -c user.email=t@t commit -qam local
git -C "$work/brief" push -q origin HEAD 2>/dev/null
git -C "$work/brief" remote set-url origin "$work/no-such-origin.git"
check "#531 review: an origin that does not answer mirrors nothing, warns, and keeps the sync green" \
  "$(FLEET_BRIEFING_DRIVE=gdrive:third msync) $(nsync) $(lastlog "the fetch failed")" "0 7 WARN"
git -C "$work/brief" remote set-url origin "$url"

echo "fleet send: a message is submitted, never left in the box (#320)"
fsend() { bash "$here/send.sh" "$@" 2>/dev/null; }
p=$(pane snd '{"above":["idle"],"enter_ignore":1,"on_submit":"none"}'); settle
msg="Heph: #322 is red on its current head; read the report under ci/ and fix it before #319's follow-ups. This line runs past two hundred characters on purpose, as the 11-04 sends that stayed in the box did."
out=$(fsend "$p" "$msg"); rc=$?
check "#320: a long message whose first Enter is lost is still submitted, once" \
  "$out $rc $(grep -c "^SUBMIT ${msg:0:40}" "$work/snd.log") $(grep -c 'KEY ENTER (lost after a paste)' "$work/snd.log")" "sent 0 1 1"
check "and it is logged with its pane and length" "$(jq -r 'select(.message == "message sent") | [.pane, .chars] | join(" ")' "$FLEET_LOG" | tail -1)" "$p ${#msg}"
state snd '{"above":["working"],"busy":true,"on_submit":"none"}'; settle
check "#320: a running turn is no bar: the message is queued (sent)" "$(fsend "$p" "a note for later")" "sent"
state snd '{"above":["idle"],"input":"AJ is typing","on_submit":"none"}'; settle
: >"$work/snd.log"
check "#320: text already in the box is never touched" \
  "$(fsend "$p" "x"; echo "rc=$?") $(grep -c . "$work/snd.log") $(input_text "$(screen "$p")")" $'not-pasted\nrc=1 0 AJ is typing'
# #1048: a scheduled message is tried each pass; 226 tries of one were 226 lines.
: >"$FLEET_LOG"
for i in 1 2 3 4; do fsend "$p" "try me again" >/dev/null; fsend "$p" "another text" >/dev/null; done
check "#1048: a send that fails over and over is logged once for each text" \
  "$(jq -r 'select(.level == "WARN") | [.message, .event, .result, .text] | join("|")' "$FLEET_LOG")" \
  $'message not sent|fleet.send.not_sent|not-pasted|try me again\nmessage not sent|fleet.send.not_sent|not-pasted|another text'
state snd '{"above":["idle"],"enter_ignore":9,"clear":true,"on_submit":"none"}'; settle
out=$(fsend "$p" "try me again")
check "#1048: a new reason is logged at once, after the count of the last one" \
  "$out $(tail -n +3 "$FLEET_LOG" | jq -r '[.event, .result, .times // 0] | join("|")' | paste -sd' ')" \
  "held fleet.log.repeats_ended|not-pasted|4 fleet.send.not_sent|held|0"
state snd '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle
fsend "$p" "a last one" >/dev/null
check "#1048: the first message that arrives closes what is open, with its count" \
  "$(tail -n +5 "$FLEET_LOG" | jq -r '[.event, .text // "", .times // 0] | join("|")' | paste -sd' ')" \
  "fleet.log.repeats_ended||4 fleet.send.sent||0"
: >"$FLEET_LOG"; state snd '{"above":["idle"],"input":"AJ is typing","on_submit":"none"}'; settle
fsend "$p" "same words" >/dev/null; fsend "$p" "same words" >/dev/null
t respawn-pane -k -t "$p"; state snd '{"above":["idle"],"input":"AJ is typing","on_submit":"none"}'; settle
fsend "$p" "same words" >/dev/null
check "#1048: the same pane id with another process in it is a first failure again" \
  "$(jq -r '[.event, .times // 0] | join("|")' "$FLEET_LOG" | paste -sd' ')" \
  "fleet.send.not_sent|0 fleet.log.repeats_ended|2 fleet.send.not_sent|0"
check "#320: stdin as the message" "$(state snd '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle; printf 'from stdin\n' | fsend "$p" -)" "sent"
# #770 review: fleet schedule's mark is written once a paste begins, never for a send that typed nothing.
state snd '{"above":["idle"],"input":"AJ is typing","on_submit":"none"}'; settle
FLEET_SEND_MARK=$work/snd.mark fsend "$p" "x" >/dev/null
m1=$([[ -e $work/snd.mark ]] && echo marked || echo unmarked)
state snd '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle
FLEET_SEND_MARK=$work/snd.mark fsend "$p" "y" >/dev/null
check "#770 review: FLEET_SEND_MARK is written when a paste begins, not for a send that typed nothing" \
  "$m1 $([[ -e $work/snd.mark ]] && echo marked)" "unmarked marked"
state snd '{"above":["idle"],"clear":true,"on_submit":"none"}'; settle
check "#770 review 4: a mark that cannot be written never stops the send" \
  "$(FLEET_SEND_MARK=$work/no-such-dir/snd.mark fsend "$p" "z")" "sent"
check "#320: a pane the server does not have, or no text, is refused (2)" \
  "$(fsend %99999 "x"; echo -n "$? "; fsend "$p" "   "; echo -n "$? "; fsend "$p"; echo $?)" "2 2 2"
check "#325 review 1: a target that is not a pane id (a window) is refused (2)" "$(fsend fleet:1 "x"; echo $?)" "2"
t kill-window -t "$p"
# #446: Claude Code's queue line reads as delivered; a pane that /exit closes reads as sent.
p=$(pane snq '{"above":["working"],"busy":true,"on_submit":"queue","queue_box":"Press up to edit queued messages"}'); settle
out=$(fsend "$p" "a note while the turn runs"); rc=$?
check "#446: Claude Code's \"Press up to edit queued messages\" line, with the message out of the box, is delivered: queued, exit 0" "$out $rc" "queued 0"
check "#446: it is logged as sent, with the result" "$(jq -r 'select(.message == "message sent") | .result' "$FLEET_LOG" | tail -1)" "queued"
t kill-window -t "$p"
# The quoted note in the transcript, with AJ's typing in the box, is no queue (review: held, as before).
p=$(pane snq3 '{"above":["working","  Press up to edit queued messages"],"busy":true,"on_submit":"queue","queue_box":"AJ typing"}'); settle
check "#446 review: the note quoted in the transcript beside AJ's typing is not a delivery (held)" "$(fsend "$p" "a note while the turn runs")" "held"
t kill-window -t "$p"
p=$(pane snq2 '{"above":["idle"],"on_submit":"queue","queue_box":"1 message queued"}'); settle
printf 'a note' >"$work/q446.txt"
check "#446: the queue line is read only on a send that allows a running turn (the idle-pane paths still say held)" \
  "$(inbox_deliver "$p" "$work/q446.txt") $(input_text "$(screen "$p")")" "held 1 message queued"
t kill-window -t "$p"
p=$(pane snx '{"above":["idle"],"on_submit":"none","exit_on_exit":true,"exit_delay":2}'); settle
check "#446: a pane that closes after /exit is sent, not held" "$(fsend "$p" "/exit"; echo "rc=$?")" $'sent\nrc=0'
check "#446: and the pane is gone" "$(fleet_panes | grep -cx -- "$p")" "0"
# A pane that vanishes after any other message is no delivery: held, not sent.
p=$(pane snv '{"above":["idle"],"on_submit":"none","die_on_submit":true}'); settle
check "#446 review: only an /exit may end its own pane: another message to a pane that goes is held" "$(fsend "$p" "hello")" "held"
p=$(pane snh '{"above":["idle"],"on_submit":"none","enter_ignore":3}'); settle
check "#446: an Enter that never takes, with no queue line and the pane still open, is still held" "$(fsend "$p" "stuck")" "held"
t kill-window -t "$p"
p=$(pane snb '{"above":["working"],"busy":true,"enter_ignore":1,"on_submit":"none"}'); settle
out=$(fsend "$p" "queued while busy, first Enter lost"); rc=$?
check "#325 review 1: a busy pane whose first Enter is lost still gets the message, once" \
  "$out $rc $(grep -c '^SUBMIT queued while busy' "$work/snb.log") $(grep -c 'KEY ENTER (lost after a paste)' "$work/snb.log")" "sent 0 1 1"
t kill-window -t "$p"
# A dialog (here the limit menu) takes the box's place while the first Enter is lost.
p=$(pane snm '{"above":["working"],"busy":true,"enter_ignore":1,"on_submit":"none"}'); settle
fsend "$p" "message while a dialog comes up" >"$work/snm.out" &
n2=$!
sleep 1.5
state snm '{"above":["working"],"busy":true,"on_submit":"none","menu":"limit"}'
wait "$n2"
check "#325 review 1: no Enter lands on a dialog that took the box's place; the send says held" \
  "$(grep -c 'LIMIT MENU STOP' "$work/snm.log") $(cat "$work/snm.out")" "0 held"
t kill-window -t "$p"
# Two senders at once (two workers reporting to Heph): one waits for the other.
p=$(pane snc '{"above":["idle"],"on_submit":"none"}'); settle
fsend "$p" "report A from worker one" >"$work/snc.a" &
a=$!
fsend "$p" "report B from worker two" >"$work/snc.b" &
b=$!
wait "$a" "$b"
check "#325 review 1: two sends at once to one pane both go, one after the other, never glued in the box" \
  "$(cat "$work/snc.a") $(cat "$work/snc.b") $(grep -c '^SUBMIT report [AB] from worker' "$work/snc.log") [$(input_text "$(screen "$p")")]" "sent sent 2 []"
t kill-window -t "$p"
check "#325 review 1: no message file is left under send/" "$(find "$FLEET_STATE/send" -type f -printf '%f ' 2>/dev/null)" ""
# A send still waiting for the pane's lock after FLEET_SEND_WAIT gives up untyped.
p=$(pane snl '{"above":["idle"],"on_submit":"none"}'); settle
exec 8>"$FLEET_STATE/locks/send-${p#%}"
flock 8
: >"$work/snl.log"
check "#325 review 2: a send that waits past FLEET_SEND_WAIT for another's lock says not-pasted and types nothing" \
  "$(FLEET_SEND_WAIT=1 fsend "$p" "behind a held lock"; echo "rc=$?") $(grep -c . "$work/snl.log")" $'not-pasted\nrc=1 0'
exec 8>&-
mkdir -p -- "$FLEET_STATE/locks/send-${p#%}.d" && mv -f -- "$FLEET_STATE/locks/send-${p#%}" "$FLEET_STATE/locks/send-${p#%}.f" && mv -- "$FLEET_STATE/locks/send-${p#%}.d" "$FLEET_STATE/locks/send-${p#%}"
check "#325 review 2: a lock file that cannot be opened (a folder in its place) reads as not-pasted" \
  "$(inbox_deliver "$p" /dev/null 2>/dev/null)" "not-pasted"
rmdir -- "$FLEET_STATE/locks/send-${p#%}" && mv -- "$FLEET_STATE/locks/send-${p#%}.f" "$FLEET_STATE/locks/send-${p#%}"
t kill-window -t "$p"
p=$(pane snt '{"above":["⏺ Done.","You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)"],"on_submit":"none"}'); settle
: >"$work/snt.log"
check "#325 review 2: a pane at a usage limit gets nothing; the send says limited" \
  "$(fsend "$p" "nudge"; echo "rc=$?") $(grep -c . "$work/snt.log")" $'limited\nrc=1 0'
t kill-window -t "$p"
# A limit line still on screen above a running turn (Claude Code continued on its own) is past.
p=$(pane snu '{"above":["You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)","working"],"busy":true,"on_submit":"none"}'); settle
check "#325 review 3: a busy pane with a limit line still on screen is no limited pane: the message is queued" \
  "$(fsend "$p" "report after the reset")" "sent"
t kill-window -t "$p"
# The hook's StopFailure record is a limit too (#311), though the screen shows only a generic error.
p=$(pane snh '{"above":["⏺ Done.","API Error: Request failed"],"on_submit":"none"}'); settle
stop_file aaaaaaaa-0000-4000-8000-000000000325 "$p" "$(date +%s)" "" "$L5"
: >"$work/snh.log"
check "#325 review 4: a pane the hook recorded at a usage limit gets nothing; the send says limited" \
  "$(fsend "$p" "nudge"; echo "rc=$?") $(grep -c . "$work/snh.log")" $'limited\nrc=1 0'
check "#325 review 4: pane_limited gives the record's reset and its message" \
  "$(pane_limited "$p" "$(screen "$p")" | cut -f2)" "$L5"
rm -f -- "${KLEPSYDRA_DIR:?}/fleet/aaaaaaaa-0000-4000-8000-000000000325.json"
check "#325 review 4: without the record the same pane takes the message" "$(fsend "$p" "nudge")" "sent"
t kill-window -t "$p"
# Every typer holds the pane's typing lock: with it held, none types.
p=$(pane sny '{"above":["idle"],"on_submit":"none"}'); settle
echo "a brief" >"$work/sny.txt"
exec 8>"$FLEET_STATE/locks/send-${p#%}"
flock 8
: >"$work/sny.log"
FLEET_SEND_WAIT=1 remote_control "$p"; rc1=$?
got=$(FLEET_SEND_WAIT=1 deliver "$p" "$work/sny.txt")
FLEET_SEND_WAIT=1 retire "$p" 2>/dev/null; rc2=$?
check "#325 review 4: with the pane's lock held, remote_control, deliver and retire type nothing" \
  "$rc1 $got $rc2 $(grep -c . "$work/sny.log") $(fleet_panes | grep -cx -- "$p")" "75 not-delivered 75 0 1"
exec 8>&-
check "#325 review 4: a sequence nested in a held one runs at once" \
  "$(FLEET_SEND_WAIT=1 pane_locked "$p" pane_locked "$p" echo nested; echo $?)" $'nested\n0'
# The pane stops at a limit while a send waits for the lock: it is read again under the lock.
# The sender gets no fd 8: holding the test's lock itself, it would wait out FLEET_SEND_WAIT.
exec 8>"$FLEET_STATE/locks/send-${p#%}"
flock 8
FLEET_SEND_WAIT=20 fsend "$p" "sent into a limit" >"$work/sny.out" 8>&- &
n2=$!
sleep 1
state sny '{"above":["⏺ Done.","You'"'"'ve hit your session limit · resets 1:10pm (America/New_York)"],"on_submit":"none"}'; settle
: >"$work/sny.log"
exec 8>&-
wait "$n2"
check "#325 review 4: a limit reached during the lock wait gets nothing" "$(cat "$work/sny.out") $(grep -c . "$work/sny.log")" "limited 0"
t kill-window -t "$p"

echo "fleet send: a finished worker given new work counts as working again (#1206)"
rt="$work/rt1206"
mkdir -p "$rt/proc/4242" "$rt/proc/4243" "$rt/bin" "$rt/ro-reg" "$rt/ro-fin" "$rt/ro-dr"
printf '4242 (agy) S %s 777 1 2 3\n' "$(seq -s ' ' 1 18)" >"$rt/proc/4242/stat"
printf '4243 (claude) S %s 888 1 2 3\n' "$(seq -s ' ' 1 18)" >"$rt/proc/4243/stat"
RT_BOOT=55555555-5555-4555-8555-555555555555
printf '%s\n' "$RT_BOOT" >"$rt/boot"
printf '#!/usr/bin/env bash\nexit 1\n' >"$rt/bin/false"; chmod +x "$rt/bin/false"
printf '#!/usr/bin/env bash\nexit 0\n' >"$rt/bin/true"; chmod +x "$rt/bin/true"
RT_HSID=12060000-0000-4000-8000-000000000000
RT_SID1=12060000-0000-4000-8000-000000000001
RT_SID2=12060000-0000-4000-8000-000000000002
RT_SID3=12060000-0000-4000-8000-000000000003
RT_NEWSID=12060000-0000-4000-8000-000000000004
RT_RECSID=12060000-0000-4000-8000-000000000005
RT_DUP1=12060000-0000-4000-8000-000000000006
RT_DUP2=12060000-0000-4000-8000-000000000007
RT_DUP3=12060000-0000-4000-8000-000000000008
rt_now=$(date +%s)
rt_sfile() { # SID PANE ENGINE STATE PID START
  jq -c -n --arg s "$1" --arg p "$2" --arg e "$3" --arg st "$4" --argjson pid "$5" --argjson srt "$6" --arg b "$RT_BOOT" --argjson at "$rt_now" \
    '{v: 1, session_id: $s, engine: $e, state: $st, state_at: $at, written_at: $at, ended: null, claude: {pid: $pid, start: $srt}, host: {boot: $b}, tmux: {pane: $p}}' \
    >"$KLEPSYDRA_DIR/fleet/$1.json"
}
export FLEET_PROC="$rt/proc" FLEET_BOOT_ID="$rt/boot" # the files' processes run, by /proc's own answer
rt_doc() {
  FLEET_HEAVY_LOCK="$rt/no-heavy.lock" FLEET_PS="$rt/bin/true" FLEET_SYSTEMCTL="$rt/bin/false" \
    FLEET_CURL="$rt/bin/false" FLEET_TAILSCALE="$rt/bin/false" FLEET_TASKLIST="$rt/bin/false" \
    FLEET_PROC="$rt/proc" KLEPSYDRA_PROC="$rt/proc" FLEET_BOOT_ID="$rt/boot" \
    FLEET_AGY=/nonexistent FLEET_COPILOT=/nonexistent FLEET_LIVE_CONF=0 \
    bash "$here/doctor.sh" 2>/dev/null
}
rt_rec() {
  FLEET_PROC="$rt/proc" FLEET_BOOT_ID="$rt/boot" \
    bash "$here/recover.sh" --dry-run --no-orchestrator 2>/dev/null
}
jq -n --argjson t0 "$rt_now" '[
  {source: "claude", label: "a", five_hour_room: 50, weekly_room: 50, five_hour_resets_at: ($t0 + 7200), weekly_resets_at: ($t0 + 500000)},
  {source: "reading", account: "agy-primary", label: "Google AI Pro", windows: {five_hour: 50, seven_day: 50}, resets_at: {five_hour: ($t0 + 7200), seven_day: ($t0 + 500000)}},
  {source: "review", count: 0, cap: 10}]' >"$rt/acc.json"
printf '# Q\n\n## Running now\n\n## Next\n- 📋 **item 1**\n' >"$rt/queue.md"
printf '# Needs you\n' >"$rt/needs.md"
rt_ka() {
  rm -f -- "$FLEET_STATE/keepalive.state"
  : >"$rt/ka.sent"
  # shellcheck disable=SC2016 # written stub expands its own vars at run time
  printf '#!/usr/bin/env bash\nmsg=$(cat)\nprintf "%%s|%%s\\n" "$1" "$msg" >>%q\necho sent\n' "$rt/ka.sent" >"$rt/ka-send"
  chmod +x "$rt/ka-send"
  FLEET_NOW="$rt_now" FLEET_KEEPALIVE_ACCOUNTS="$rt/acc.json" FLEET_KEEPALIVE_PS=/dev/null \
    FLEET_QUEUE_MD="$rt/queue.md" FLEET_NEEDS_YOU="$rt/needs.md" FLEET_SEND_CMD="$rt/ka-send" \
    FLEET_RECOVER="$here/recover.sh" FLEET_SYSTEMCTL="$rt/bin/false" FLEET_GITHUB_USER=aj \
    FLEET_PROC="$rt/proc" FLEET_BOOT_ID="$rt/boot" \
    bash "$here/keepalive.sh" 2>/dev/null
}

: >"$REGISTRY"; rm -f -- "$FLEET_STATE/finished.tsv" "$DONE_REPORTS" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session"
: >"$FLEET_LOG"
h_rt=$(pane rth '{"above":["idle"],"on_submit":"none"}')
w_rt=$(pane rt1 '{"above":["idle"],"on_submit":"none"}')
w_rt2=$(pane rt2 '{"above":["working"],"busy":true,"on_submit":"queue","queue_box":"Press up to edit queued messages"}')
w_rt3=$(pane rt3 '{"above":["idle"],"on_submit":"none"}')
settle
printf '%s\n' "$h_rt" >"$FLEET_STATE/orchestrator.pane"
printf '%s\n' "$RT_HSID" >"$FLEET_STATE/orchestrator.session"
rt_sfile "$RT_HSID" "$h_rt" claude "done" 4243 888
rt_sfile "$RT_SID1" "$w_rt" agy working 4242 777
rt_sfile "$RT_SID2" "$w_rt2" agy "done" 4242 777
rt_sfile "$RT_SID3" "$w_rt3" agy "done" 4242 777
printf '%s\trt1\t%s\t%s\t/w\t%s\n' "$w_rt" "$work/brief.src" "$RT_SID1" "$work/cfg-a" >"$REGISTRY"
printf '%s\trt2\t%s\t%s\t/w\t%s\n' "$w_rt2" "$work/brief.src" "$RT_SID2" "$work/cfg-a" >>"$REGISTRY"
printf '%s\trt3\t%s\t%s\t/w\t%s\n' "$w_rt3" "$work/brief.src" "$RT_SID3" "$work/cfg-a" >>"$REGISTRY"

# Make orchestrator pane busy typing so rt1's done report is undelivered (not-pasted) and doctor warns.
t send-keys -t "$h_rt" -l "AJ: typing"; settle
env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$w_rt" bash "$here/fleet" "done" "first task done" >/dev/null 2>&1
t send-keys -t "$h_rt" C-u; settle
: >"$work/rt1.log"

# Point 4 (before retask): recover skips rt1, keepalive skips rt1 (nudges Heph), doctor names old report.
rt_ka
check "#1206 point 4 (before): recover skips finished rt1, keepalive nudges, doctor flags old report" \
  "$(grep -c 'rt1' <<<"$(rt_rec)")|$(wc -l <"$rt/ka.sent")|$(rt_doc | grep '^warn *done reports' | grep -c 'rt1 (not-pasted)')" \
  "0|1|1"

# Point 1a (r2 #3, #7): plain fleet send to finished worker sends question, changes nothing, prints exact sent on stdout and 1-line note on stderr using "the worker" (not "him").
out=$(bash "$here/fleet" send "$w_rt" "what did you change?" 2>"$rt/plain.err"); rc=$?
plain_notes=$(grep '^note: ' "$rt/plain.err" || true)
check "#1206 point 1: plain send to finished worker delivers question, prints exact sent on stdout, and leaves tables unchanged" \
  "$rc|$out|$(wc -l <<<"$out")|$(grep -c '^SUBMIT what did you change?$' "$work/rt1.log")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$DONE_REPORTS" | wc -l)" \
  "0|sent|1|1|0|1|1"
check "#1206 point 1 (r2 #3/#7): plain send puts 1-line note on stderr saying marked finished, --task, the worker, and no him" \
  "$(grep -c '^note: ' "$rt/plain.err")|$(grep -c 'marked finished' <<<"$plain_notes")|$(grep -c -- '--task' <<<"$plain_notes")|$(grep -c 'the worker' <<<"$plain_notes")|$(grep -cw 'him' <<<"$plain_notes")" \
  "1|1|1|1|0"

# Point 2a: failed send (--task when box has typing) leaves tables unchanged.
t send-keys -t "$w_rt" -l "AJ: typing"; settle
: >"$work/rt1.log"
out=$(bash "$here/fleet" send --task "$w_rt" "second task" 2>/dev/null); rc=$?
check "#1206 point 2: failed send under --task leaves registry, finished.tsv and done-reports.tsv as they were" \
  "$rc|$(tail -n 1 <<<"$out")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$DONE_REPORTS" | wc -l)" \
  "1|not-pasted|0|1|1"
t send-keys -t "$w_rt" C-u; settle

# Point 2b/2c/2d + r2 #4/#6: unwritable registry / finished.tsv / done-reports.tsv fails non-zero, never loses or duplicates, keeps mode/no backups, and allows retry without re-sending.
cp "$REGISTRY" "$rt/reg.save"
cp "$FLEET_STATE/finished.tsv" "$rt/fin.save"
cp "$DONE_REPORTS" "$rt/dr.save"
cp "$REGISTRY" "$rt/ro-reg/panes.tsv"
chmod 555 "$rt/ro-reg"
out=$(REGISTRY="$rt/ro-reg/panes.tsv" bash "$here/fleet" send --task "$w_rt" "blocked reg" 2>"$rt/err1"); rc=$?
check "#1206 point 2: unwritable panes.tsv dir says so, exits non-zero, and keeps row in finished.tsv" \
  "$rc|$(grep -c 'error: registry could not be updated' "$rt/err1")|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "1|1|1"
chmod 755 "$rt/ro-reg"
: >"$work/rt1.log"
chmod 444 "$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_rt" "chmod reg" 2>"$rt/err2"); rc=$?
err2=$(cat "$rt/err2")
check "#1206 point 2 (r2 #4): read-only panes.tsv says text was delivered and must not be sent again, exits non-zero, keeps row" \
  "$rc|$(grep -c 'error: registry could not be updated' <<<"$err2")|$(grep -c 'delivered' <<<"$err2")|$(grep -c 'not be sent again' <<<"$err2")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "1|1|1|1|0|1"
chmod 644 "$REGISTRY"
out_retry=$(bash "$here/fleet" send --task "$w_rt" 2>"$rt/retry.err"); rc_retry=$?
check "#1206 (r2 #4): fleet send --task PANE with no text puts row back and types nothing (worker has text once)" \
  "$rc_retry|$out_retry|$(grep -cE '^(note|error): ' "$rt/retry.err")|$(grep -c '^SUBMIT chmod reg$' "$work/rt1.log")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$DONE_REPORTS" | wc -l)" \
  "0|retasked|0|1|1|0|0"
cp "$rt/reg.save" "$REGISTRY"; cp "$rt/fin.save" "$FLEET_STATE/finished.tsv"; cp "$rt/dr.save" "$DONE_REPORTS"

cp "$FLEET_STATE/finished.tsv" "$rt/ro-fin/finished.tsv"
chmod 555 "$rt/ro-fin"
out=$(FLEET_FINISHED="$rt/ro-fin/finished.tsv" bash "$here/fleet" send --task "$w_rt" "blocked fin" 2>"$rt/err3"); rc=$?
check "#1206 point 2: unwritable finished.tsv dir exits non-zero and does not leave row in panes.tsv" \
  "$rc|$(grep -c 'error: registry could not be updated' "$rt/err3")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$rt/ro-fin/finished.tsv" | wc -l)" \
  "1|1|0|1"
chmod 755 "$rt/ro-fin"
chmod 444 "$FLEET_STATE/finished.tsv"
out=$(bash "$here/fleet" send --task "$w_rt" "chmod fin" 2>"$rt/err4"); rc=$?
check "#1206 point 2: read-only finished.tsv exits non-zero, never leaves row in both files" \
  "$rc|$(grep -c 'error: registry could not be updated' "$rt/err4")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "1|1|0|1"
chmod 644 "$FLEET_STATE/finished.tsv"
cp "$DONE_REPORTS" "$rt/ro-dr/done-reports.tsv"
chmod 555 "$rt/ro-dr"
out=$(FLEET_DONE_REPORTS="$rt/ro-dr/done-reports.tsv" bash "$here/fleet" send --task "$w_rt" "blocked dr" 2>"$rt/err5"); rc=$?
check "#1206 point 2: unwritable done-reports.tsv rolls back panes.tsv and finished.tsv consistently" \
  "$rc|$(grep -c 'error: registry could not be updated' "$rt/err5")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "1|1|0|1"
chmod 755 "$rt/ro-dr"
cp "$rt/reg.save" "$REGISTRY"; cp "$rt/fin.save" "$FLEET_STATE/finished.tsv"; cp "$rt/dr.save" "$DONE_REPORTS"

# r2 #6a: rollback when forget_finished fails (and no backup files left behind).
chmod 640 "$REGISTRY"; chmod 600 "$FLEET_STATE/finished.tsv"; chmod 640 "$DONE_REPORTS"
# shellcheck disable=SC2329 # retask_finished calls it
( forget_finished() { return 1; }; with_registry retask_finished "$w_rt" "$RT_SID1" ) >/dev/null 2>&1; rc_ff=$?
check "#1206 (r2 #6): forget_finished failure rolls back panes.tsv, keeps modes, leaves no backup files" \
  "$(( rc_ff != 0 ))|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(stat -c %a "$REGISTRY")|$(stat -c %a "$FLEET_STATE/finished.tsv")|$(find "$FLEET_STATE" -maxdepth 1 \( -name 'panes.tsv.*' -o -name 'finished.tsv.*' -o -name 'done-reports.tsv.*' \) | wc -l)" \
  "1|0|1|640|600|0"

# r2 #6b: registry lock is held by retask (held lock blocks retask without touching tables, both with text and without text).
exec 9>>"$FLEET_STATE/.registry.lock"
flock 9
FLEET_REGISTRY_WAIT=1 bash "$here/fleet" send --task "$w_rt" "under lock" >/dev/null 2>"$rt/err_lock"; rc_lock=$?
FLEET_REGISTRY_WAIT=1 bash "$here/fleet" send --task "$w_rt" >/dev/null 2>"$rt/err_lock2"; rc_lock2=$?
exec 9>&-
check "#1206 (r2 #6): held registry lock blocks retask and leaves panes.tsv and finished.tsv unchanged" \
  "$rc_lock|$rc_lock2|$(grep -c 'error: registry could not be updated' "$rt/err_lock")|$(grep -c 'error: registry could not be updated' "$rt/err_lock2")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "1|1|1|1|0|1"

# r2 #6c/d + Point 1b + Point 4 (after retask): fleet send --task restores row, drops finish & report, keeps modes, leaves no backup files.
# Add a second finished row in finished.tsv so finished.tsv stays non-empty and mode 640 can be checked.
printf '%s\tdummyfin\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "%998" "$work/brief.src" "12060000-0000-4000-8000-000000000099" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '1700000000\tdummyrep\t%%998\tsent\tdummy\n' >>"$DONE_REPORTS"
chmod 640 "$REGISTRY"; chmod 640 "$FLEET_STATE/finished.tsv"; chmod 640 "$DONE_REPORTS"
: >"$work/rt1.log"
out=$(bash "$here/fleet" send --task "$w_rt" "second task for rt1" 2>"$rt/task1.err"); rc=$?
check "#1206 point 1 (r2 #6): fleet send --task sends text, restores row, drops finish & report, keeps panes/finished modes and 0600 done-reports, leaves no backups" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/task1.err")|$(grep -c '^SUBMIT second task for rt1$' "$work/rt1.log")|$(awk -F'\t' '$2 == "rt1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt1"' "$DONE_REPORTS" | wc -l)|$(stat -c %a "$REGISTRY")|$(stat -c %a "$FLEET_STATE/finished.tsv")|$(stat -c %a "$DONE_REPORTS")|$(find "$FLEET_STATE" -maxdepth 1 \( -name 'panes.tsv.*' -o -name 'finished.tsv.*' -o -name 'done-reports.tsv.*' \) | wc -l)" \
  "0|sent|0|1|1|0|0|640|640|600|0"
check "#1206 point 1: restored row keeps original pane, name, brief, session, cwd, config" \
  "$(awk -F'\t' '$2 == "rt1" { print NF, $1, $2, $4, $6 }' "$REGISTRY")" \
  "6 $w_rt rt1 $RT_SID1 $work/cfg-a"
chmod 644 "$REGISTRY" "$FLEET_STATE/finished.tsv" "$DONE_REPORTS"
sed -i '/dummyfin/d' "$FLEET_STATE/finished.tsv"
sed -i '/dummyrep/d' "$DONE_REPORTS"

rt_ka
doc_after=$(rt_doc)
check "#1206 point 4 (after): recover lists rt1, keepalive counts rt1, doctor stops naming old report" \
  "$(rt_rec | grep -c "^running: rt1 ($w_rt)$")|$(wc -l <"$rt/ka.sent")|$(grep -c '^ok *done reports' <<<"$doc_after")|$(grep -c '^ok *agents:' <<<"$doc_after")|$(grep 'done reports' <<<"$doc_after" | grep -c 'rt1')" \
  "1|0|1|1|0"

# When his session dies after retask, recover --dry-run says would recover (not finished).
mv "$KLEPSYDRA_DIR/fleet/$RT_SID1.json" "$rt/rt1.json.bak"
check "#1206 point 4: dead retasked worker is listed by recover --dry-run as would recover" \
  "$(rt_rec | grep -c '^would recover: rt1 ')" "1"
mv "$rt/rt1.json.bak" "$KLEPSYDRA_DIR/fleet/$RT_SID1.json"

# When he says fleet done again, it is recorded as the first time (not already finished).
: >"$work/rth.log"
out=$(env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$w_rt" bash "$here/fleet" "done" "second task done" 2>/dev/null); rc=$?
check "#1206 point 4: subsequent fleet done records as first time and delivers new report" \
  "$rc|$(head -n 1 <<<"$out" | grep -c "^finished: $w_rt (1 row)")|$(grep -c 'already finished' <<<"$out")|$(awk -F'\t' '$2 == "rt1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt1" && $5 == "second task done"' "$DONE_REPORTS" | wc -l)|$(grep -c '^SUBMIT rt1 finished: second task done$' "$work/rth.log")" \
  "0|1|0|1|1|1"

# Point 1b with stdin (-) and queued response on busy pane rt2.
env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$w_rt2" bash "$here/fleet" "done" "rt2 done" >/dev/null 2>&1
out=$(printf 'queued stdin task\n' | bash "$here/fleet" send --task "$w_rt2" - 2>/dev/null); rc=$?
check "#1206 point 1: fleet send --task PANE - (stdin, queued) restores row and drops finish and report" \
  "$rc|$out|$(grep -c '^SUBMIT queued stdin task$' "$work/rt2.log")|$(awk -F'\t' '$2 == "rt2"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt2"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt2"' "$DONE_REPORTS" | wc -l)" \
  "0|queued|1|1|0|0"

# Point 3a (r2 #2): --task to a worker who is not finished is a plain send with no stderr line.
: >"$work/rt3.log"
out=$(bash "$here/fleet" send --task "$w_rt3" "just a check-in" 2>"$rt/nonfin.err"); rc=$?
check "#1206 point 3 (r2 #2): --task to non-finished worker is a plain send with no stderr note" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/nonfin.err")|$(grep -c '^SUBMIT just a check-in$' "$work/rt3.log")|$(awk -F'\t' '$2 == "rt3"' "$REGISTRY" | wc -l)" \
  "0|sent|0|1|1"

# Point 3b (r2 #2): a new session in an old finished pane must not bring the old row back; --task says why on stderr.
env "TMUX=/tmp/tmux-1/$FLEET_SOCK,1,0" TMUX_PANE="$w_rt3" bash "$here/fleet" "done" "rt3 finished" >/dev/null 2>&1
rm -f -- "$KLEPSYDRA_DIR/fleet/$RT_SID3.json"
rt_sfile "$RT_NEWSID" "$w_rt3" agy working 4242 777
out_plain=$(bash "$here/fleet" send "$w_rt3" "plain to new session" 2>"$rt/plain_new.err")
out_task=$(bash "$here/fleet" send --task "$w_rt3" "task to new session" 2>"$rt/diff.err"); rc_diff=$?
diff_err=$(grep '^note: ' "$rt/diff.err" || true)
check "#1206 point 3 (r2 #2): new session in finished pane leaves row out; --task explains on stderr" \
  "$out_plain|$(grep -cE '^(note|error): ' "$rt/plain_new.err")|$rc_diff|$out_task|$(grep -c '^note: ' "$rt/diff.err")|$(grep -c 'delivered' <<<"$diff_err")|$(grep -c 'still marked finished' <<<"$diff_err")|$(grep -c "$RT_NEWSID" <<<"$diff_err")|$(awk -F'\t' '$2 == "rt3"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt3"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "sent|0|0|sent|1|1|1|1|0|1"

# r2 #2: session file gone -> delivered, still marked finished, why on stderr.
rm -f -- "$KLEPSYDRA_DIR/fleet/$RT_NEWSID.json"
out_gone=$(bash "$here/fleet" send --task "$w_rt3" "task no sfile" 2>"$rt/gone.err"); rc_gone=$?
gone_err=$(grep '^note: ' "$rt/gone.err" || true)
check "#1206 (r2 #2): gone session file explains on stderr in one line" \
  "$rc_gone|$out_gone|$(grep -c '^note: ' "$rt/gone.err")|$(grep -c 'delivered' <<<"$gone_err")|$(grep -c 'still marked finished' <<<"$gone_err")|$(grep -c 'no live session' <<<"$gone_err")|$(awk -F'\t' '$2 == "rt3"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt3"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "0|sent|1|1|1|1|0|1"

# r2 #2: two live session files name the pane -> delivered, still marked finished, why on stderr.
rt_sfile "$RT_NEWSID" "$w_rt3" agy working 4242 777
rt_sfile "$RT_DUP1" "$w_rt3" agy working 4242 777
out_two=$(bash "$here/fleet" send --task "$w_rt3" "task two sfiles" 2>"$rt/two.err"); rc_two=$?
two_err=$(grep '^note: ' "$rt/two.err" || true)
check "#1206 (r2 #2): two live session files explain on stderr in one line" \
  "$rc_two|$out_two|$(grep -c '^note: ' "$rt/two.err")|$(grep -c 'delivered' <<<"$two_err")|$(grep -c 'still marked finished' <<<"$two_err")|$(grep -c '2 live session' <<<"$two_err")|$(awk -F'\t' '$2 == "rt3"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt3"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "0|sent|1|1|1|1|0|1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$RT_DUP1.json"

# record_finished case + r2 #6d: row still in panes.tsv with "-" in col 1 and also in finished.tsv keeps file mode.
w_rec=$(pane rtrec '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_RECSID" "$w_rec" agy working 4242 777
printf '%s\trtrec\t%s\t%s\t/w\t%s\n' "$w_rec" "$work/brief.src" "$RT_RECSID" "$work/cfg-a" >>"$REGISTRY"
with_registry record_finished "$(awk -F'\t' '$2 == "rtrec"' "$REGISTRY")"
chmod 644 "$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_rec" "retask parked row" 2>/dev/null); rc=$?
check "#1206 (r2 #6): retask restores pane id in place and preserves panes.tsv mode" \
  "$rc|$out|$(awk -F'\t' '$2 == "rtrec" { c++; p = $1 } END { print c + 0, p }' "$REGISTRY")|$(awk -F'\t' '$2 == "rtrec"' "$FLEET_STATE/finished.tsv" | wc -l)|$(stat -c %a "$REGISTRY")" \
  "0|sent|1 $w_rec|0|644"

# r2 #5: session already in panes.tsv under another pane puts the right pane in the row.
printf '%s\trtrec\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_rec" "$work/brief.src" "$RT_RECSID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
with_registry set_pane_of "$w_rec" "$RT_RECSID" "%999"
out=$(bash "$here/fleet" send --task "$w_rec" "retask moved pane" 2>/dev/null); rc=$?
check "#1206 (r2 #5): retask updates row from another pane to the right pane" \
  "$rc|$out|$(awk -F'\t' '$2 == "rtrec" { c++; p = $1 } END { print c + 0, p }' "$REGISTRY")|$(awk -F'\t' '$2 == "rtrec"' "$FLEET_STATE/finished.tsv" | wc -l)" \
  "0|sent|1 $w_rec|0"

# r2 #1: finished w1 still open in %1, new w1 running in %2 with an unread report -> refuse before typing, lock check, drop by name AND pane.
w_dup1=$(pane rtd1 '{"above":["idle"],"on_submit":"none"}')
w_dup2=$(pane rtd2 '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_DUP2" "$w_dup1" agy "done" 4242 777
rt_sfile "$RT_DUP3" "$w_dup2" agy working 4242 777
printf '%s\trtd\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_dup1" "$work/brief.src" "$RT_DUP2" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '%s\trtd\t%s\t%s\t/w\t%s\n' "$w_dup2" "$work/brief.src" "$RT_DUP3" "$work/cfg-a" >>"$REGISTRY"
printf '1700000001\trtd\t%s\tnot-pasted\told report\n' "$w_dup1" >>"$DONE_REPORTS"
printf '1700000002\trtd\t%s\tnot-pasted\tnew unread report\n' "$w_dup2" >>"$DONE_REPORTS"
: >"$work/rtd1.log"
out=$(bash "$here/fleet" send --task "$w_dup1" "more" 2>"$rt/dup_refuse.err"); rc=$?
dup_err=$(cat "$rt/dup_refuse.err")
check "#1206 (r2 #1): --task refuses before typing when another session holds same name, names other pane, keeps new report" \
  "$rc|${#out}|$(wc -l <"$rt/dup_refuse.err")|$(grep -cF "$w_dup2" <<<"$dup_err")|$(grep -c 'more' "$work/rtd1.log")|$(awk -F'\t' '$2 == "rtd"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rtd"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' -v p="$w_dup2" '$2 == "rtd" && $3 == p' "$DONE_REPORTS" | wc -l)" \
  "1|0|1|1|0|1|1|1"
# Check under lock too (retask_finished directly) and dr_drop by name AND pane.
with_registry retask_finished "$w_dup1" "$RT_DUP2" >/dev/null 2>&1; rc_lock_dup=$?
check "#1206 (r2 #1): retask_finished under lock also refuses duplicate name" \
  "$(( rc_lock_dup != 0 ))|$(awk -F'\t' '$2 == "rtd"' "$REGISTRY" | wc -l)|$(awk -F'\t' -v p="$w_dup2" '$2 == "rtd" && $3 == p' "$DONE_REPORTS" | wc -l)" \
  "1|1|1"
# Remove the other session row from panes.tsv (keeping its report in done-reports.tsv) and retask w_dup1: drops only w_dup1's report, keeps w_dup2's.
sed -i "/^$w_dup2\t/d" "$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_dup1" "now unique" 2>/dev/null); rc=$?
check "#1206 (r2 #1): retask drops done-reports by name AND pane, keeping other pane's report" \
  "$rc|$out|$(awk -F'\t' '$2 == "rtd"' "$REGISTRY" | wc -l)|$(awk -F'\t' -v p="$w_dup1" '$2 == "rtd" && $3 == p' "$DONE_REPORTS" | wc -l)|$(awk -F'\t' -v p="$w_dup2" '$2 == "rtd" && $3 == p' "$DONE_REPORTS" | wc -l)" \
  "0|sent|1|0|1"

# r3 #3: --task PANE with no text on a non-finished worker prints not-finished and exits 0.
out=$(bash "$here/fleet" send --task "$w_dup1" 2>"$rt/notfin_bare.err"); rc=$?
check "#1206 (r3 #3): --task PANE alone on non-finished worker prints not-finished and exits 0" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/notfin_bare.err")" \
  "0|not-finished|0"

# r3 #1: active registered worker in pane id that also has an older finished.tsv row -> not treated as finished.
RT_REUSE_OLD=12060000-0000-4000-8000-000000000011
RT_REUSE_NEW=12060000-0000-4000-8000-000000000012
w_reuse=$(pane rtreuse '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_REUSE_NEW" "$w_reuse" agy working 4242 777
printf '%s\trtreuse_old\t%s\t%s\t/w\t%s\t2026-12-28T00:00:00Z\n' "$w_reuse" "$work/brief.src" "$RT_REUSE_OLD" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '%s\trtreuse\t%s\t%s\t/w\t%s\n' "$w_reuse" "$work/brief.src" "$RT_REUSE_NEW" "$work/cfg-a" >>"$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_reuse" "go" 2>"$rt/reuse_go.err"); rc=$?
out_bare=$(bash "$here/fleet" send --task "$w_reuse" 2>"$rt/reuse_bare.err"); rc_bare=$?
check "#1206 (r3 #1): running registered worker in reused pane id is not treated as finished" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/reuse_go.err")|$rc_bare|$out_bare|$(grep -cE '^(note|error): ' "$rt/reuse_bare.err")" \
  "0|sent|0|0|not-finished|0"

# r3 #2: worker finished in %77, session resumed by hand in current pane -> match by live session, conflict first, restore current pane; mode 000 finished.tsv prints 1 stderr line.
RT_MOVSID=12060000-0000-4000-8000-000000000013
RT_MOV_OTHER=12060000-0000-4000-8000-000000000014
w_mov=$(pane rtmov '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_MOVSID" "$w_mov" agy "done" 4242 777
printf '%s\trtmov\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "%77" "$work/brief.src" "$RT_MOVSID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '1700000010\trtmov\t%%77\tnot-pasted\tmov old report\n' >>"$DONE_REPORTS"
printf '%s\trtmov\t%s\t%s\t/w\t%s\n' "$w_dup2" "$work/brief.src" "$RT_MOV_OTHER" "$work/cfg-a" >>"$REGISTRY"
: >"$work/rtmov.log"
out=$(bash "$here/fleet" send --task "$w_mov" "mov conflict" 2>"$rt/mov_conf.err"); rc=$?
check "#1206 (r3 #2): resumed finished session checks name conflict before typing even from another pane" \
  "$rc|${#out}|$(grep -cF "$w_dup2" "$rt/mov_conf.err")|$(grep -c 'mov conflict' "$work/rtmov.log")" \
  "1|0|1|0"
sed -i "/^$w_dup2\t/d" "$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_mov" "mov task" 2>"$rt/mov_ok.err"); rc=$?
check "#1206 (r3 #2): finished session resumed in another pane restores row with current pane and drops finish and old report" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/mov_ok.err")|$(awk -F'\t' '$2 == "rtmov" { c++; p = $1 } END { print c + 0, p }' "$REGISTRY")|$(awk -F'\t' '$2 == "rtmov"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rtmov"' "$DONE_REPORTS" | wc -l)" \
  "0|sent|0|1 $w_mov|0|0"
chmod 000 "$FLEET_STATE/finished.tsv"
out_u0=$(bash "$here/fleet" send --task "$w_mov" 2>"$rt/u0.err"); rc_u0=$?
out_u1=$(bash "$here/fleet" send --task "$w_mov" "blocked" 2>"$rt/u1.err"); rc_u1=$?
out_u2=$(bash "$here/fleet" send "$w_mov" "plain" 2>"$rt/u2.err"); rc_u2=$?
chmod 644 "$FLEET_STATE/finished.tsv"
check "#1206 (r3 #2): unreadable finished.tsv (mode 000) prints 1 line on stderr, never silence" \
  "$rc_u0|${#out_u0}|$(wc -l <"$rt/u0.err")|$(grep -c 'cannot be read' "$rt/u0.err")|$rc_u1|${#out_u1}|$(wc -l <"$rt/u1.err")|$(grep -c 'cannot be read' "$rt/u1.err")|$rc_u2|$out_u2|$(grep -c '^note: ' "$rt/u2.err")|$(grep -c 'cannot be read' "$rt/u2.err")" \
  "1|0|1|1|1|0|1|1|0|sent|1|1"

# r3 #5: backslash in worker name (e.g. w\1) still triggers name-conflict check and restores cleanly.
RT_BS1=12060000-0000-4000-8000-000000000015
RT_BS2=12060000-0000-4000-8000-000000000016
w_bs=$(pane rtbs '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_BS1" "$w_bs" agy "done" 4242 777
printf '%s\trt\\1\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_bs" "$work/brief.src" "$RT_BS1" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '%s\trt\\1\t%s\t%s\t/w\t%s\n' "$w_dup2" "$work/brief.src" "$RT_BS2" "$work/cfg-a" >>"$REGISTRY"
printf '1700000011\trt\\1\t%s\tnot-pasted\tbs report\n' "$w_bs" >>"$DONE_REPORTS"
: >"$work/rtbs.log"
out=$(bash "$here/fleet" send --task "$w_bs" "bs conflict" 2>"$rt/bs_conf.err"); rc=$?
check "#1206 (r3 #5): backslash in worker name does not bypass conflict check" \
  "$rc|${#out}|$(grep -cF "$w_dup2" "$rt/bs_conf.err")|$(grep -c 'bs conflict' "$work/rtbs.log")|$(awk -F'\t' '$2 == "rt\\1"' "$REGISTRY" | wc -l)" \
  "1|0|1|0|1"
sed -i "/^$w_dup2\t/d" "$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_bs" "bs go" 2>/dev/null); rc=$?
check "#1206 (r3 #5): backslash in worker name restores row and drops finish and report" \
  "$rc|$out|$(awk -F'\t' '$2 == "rt\\1"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rt\\1"' "$FLEET_STATE/finished.tsv" | wc -l)|$(awk -F'\t' '$2 == "rt\\1"' "$DONE_REPORTS" | wc -l)" \
  "0|sent|1|0|0"

# r3 #6: fleet done NAME records the pane of the row that moved, not an older finished namesake.
RT_DONECUR=12060000-0000-4000-8000-000000000017
RT_DONEOLD=12060000-0000-4000-8000-000000000018
w_done_cur=$(pane rtdcur '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_DONECUR" "$w_done_cur" agy working 4242 777
printf '%s\trtdone\t%s\t%s\t/w\t%s\t2026-12-28T00:00:00Z\n' "%777" "$work/brief.src" "$RT_DONEOLD" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '%s\trtdone\t%s\t%s\t/w\t%s\n' "$w_done_cur" "$work/brief.src" "$RT_DONECUR" "$work/cfg-a" >>"$REGISTRY"
bash "$here/fleet" "done" rtdone "done with cur pane" >/dev/null 2>&1
check "#1206 (r3 #6): fleet done NAME records moved row's pane in done-reports.tsv, not older namesake" \
  "$(awk -F'\t' '$2 == "rtdone" { print $3 }' "$DONE_REPORTS")" \
  "$w_done_cur"

# r3 #7: kill between report drop and finish drop: report dropped first, retry drops finish and old backups.
RT_KSID=12060000-0000-4000-8000-000000000019
w_k=$(pane rtk '{"above":["idle"],"on_submit":"none"}'); settle
rt_sfile "$RT_KSID" "$w_k" agy "done" 4242 777
printf '%s\trtk\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_k" "$work/brief.src" "$RT_KSID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
printf '1700000012\trtk\t%s\tnot-pasted\tkill report\n' "$w_k" >>"$DONE_REPORTS"
# shellcheck disable=SC2329 # retask_finished calls it
( forget_finished() { kill -KILL "$BASHPID"; }; with_registry retask_finished "$w_k" "$RT_KSID" ) >/dev/null 2>&1 || true
mid_state="$(awk -F'\t' '$2 == "rtk"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$DONE_REPORTS" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$FLEET_STATE/finished.tsv" | wc -l)"
out_k=$(bash "$here/fleet" send --task "$w_k" 2>"$rt/k_retry.err"); rc_k=$?
check "#1206 (r3 #7): kill before finish drop already dropped report, and retry drops finish and old backups" \
  "$mid_state|$rc_k|$out_k|$(awk -F'\t' '$2 == "rtk"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$DONE_REPORTS" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$FLEET_STATE/finished.tsv" | wc -l)|$(find "$FLEET_STATE" -maxdepth 1 \( -name 'panes.tsv.*' -o -name 'finished.tsv.*' -o -name 'done-reports.tsv.*' \) | wc -l)" \
  "1|0|1|0|retasked|1|0|0|0"
# shellcheck disable=SC2329 # retask_finished calls it
( dr_drop() { kill -KILL "$BASHPID"; }; printf '%s\trtk\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_k" "$work/brief.src" "$RT_KSID" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"; printf '1700000013\trtk\t%s\tnot-pasted\tkill report 2\n' "$w_k" >>"$DONE_REPORTS"; with_registry retask_finished "$w_k" "$RT_KSID" ) >/dev/null 2>&1 || true
out_k2=$(bash "$here/fleet" send --task "$w_k" 2>"$rt/k_retry2.err"); rc_k2=$?
check "#1206 (r3 #7): kill before report drop still leaves finish, and retry drops report, finish, and old backups" \
  "$rc_k2|$out_k2|$(awk -F'\t' '$2 == "rtk"' "$REGISTRY" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$DONE_REPORTS" | wc -l)|$(awk -F'\t' '$2 == "rtk"' "$FLEET_STATE/finished.tsv" | wc -l)|$(find "$FLEET_STATE" -maxdepth 1 \( -name 'panes.tsv.*' -o -name 'finished.tsv.*' -o -name 'done-reports.tsv.*' \) | wc -l)" \
  "0|retasked|1|0|0|0"

# r3 #8: name conflict under the lock logs the conflict reason, not "registry could not be updated".
: >"$FLEET_LOG"
printf '%s\trt8\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$w_dup1" "$work/brief.src" "$RT_DUP2" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
rt_sfile "$RT_DUP2" "$w_dup1" agy "done" 4242 777
exec 9>>"$FLEET_STATE/.registry.lock"
flock 9
bash "$here/fleet" send --task "$w_dup1" 9>&- >/dev/null 2>"$rt/r8_conf.err" & r8_pid=$!
for _ in $(seq 50); do
  awk -v p="$r8_pid" '
    { ppid[$1] = $2; comm[$1] = $3 }
    END {
      for (i in comm) if (comm[i] == "flock") {
        c = i; while (c > 1 && c in ppid) { if (c == p) exit 0; c = ppid[c] }
      }
      exit 1
    }' <(ps -eo pid,ppid,comm 2>/dev/null) && break
  sleep 0.05
done
printf '%s\trt8\t%s\t%s\t/w\t%s\n' "$w_dup2" "$work/brief.src" "$RT_DUP3" "$work/cfg-a" >>"$REGISTRY"
exec 9>&-
wait "$r8_pid" 2>/dev/null || true
check "#1206 (r3 #8): name conflict in run_retask logs the real reason" \
  "$(jq -r 'select(.event == "fleet.send.retask_failed") | .message' "$FLEET_LOG" | tail -1 | grep -c 'another session holds')" \
  "1"

# r4: only a session that runs in the fleet's own pane is retasked.
rt_tables() { # NAME: his rows in panes.tsv, finished.tsv and done-reports.tsv
  printf '%s|%s|%s' "$(awk -F'\t' -v n="$1" '$2 == n' "$REGISTRY" | wc -l)" \
    "$(awk -F'\t' -v n="$1" '$2 == n' "$FLEET_STATE/finished.tsv" 2>/dev/null | wc -l)" "$(awk -F'\t' -v n="$1" '$2 == n' "$DONE_REPORTS" 2>/dev/null | wc -l)"
}
RT_R4=12060000-0000-4000-8000-000000000020
RT_R4B=12060000-0000-4000-8000-000000000021
rt_r4card=$KLEPSYDRA_DIR/fleet/$RT_R4.json
w_r4=$(pane rtr4 '{"above":["idle"],"on_submit":"none"}'); settle
rt_r4() { # PANE-ON-THE-FINISH PID: rt9 finished there; his file names w_r4
  : >"$REGISTRY"; : >"$DONE_REPORTS"
  printf '%s\trt9\t%s\t%s\t/w\t%s\t2026-12-29T00:00:00Z\n' "$1" "$work/brief.src" "$RT_R4" "$work/cfg-a" >"$FLEET_STATE/finished.tsv"
  rt_sfile "$RT_R4" "$w_r4" claude "done" "$2" 777
}
rt_r4 %977 4242
jq -c '.tmux.socket = "/tmp/tmux-1000/default"' "$rt_r4card" >"$rt/card"; cp "$rt/card" "$rt_r4card"
printf '%s\trt9b\t%s\t%s\t/w\t%s\n' "$w_r4" "$work/brief.src" "$RT_R4B" "$work/cfg-a" >"$REGISTRY"
out=$(bash "$here/fleet" send --task "$w_r4" "for rt9b" 2>"$rt/r4.err"); rc=$?
check "#1206 (r4): a finished session in AJ's own tmux, under the same pane id, is not retasked" \
  "$rc|$out|$(grep -cE '^(note|error): ' "$rt/r4.err")|$(rt_tables rt9)|$(rt_tables rt9b)" "0|sent|0|0|1|0|1|0|0"
rt_r4 "$w_r4" 4999
out=$(bash "$here/fleet" send --task "$w_r4" "for a dead one" 2>"$rt/r4.err"); rc=$?
out2=$(bash "$here/fleet" send --task "$w_r4" 2>/dev/null); rc2=$?
check "#1206 (r4): a dead session's file brings no row back" \
  "$rc|$out|$(grep -c 'still marked finished (no live session' "$rt/r4.err")|$rc2|$out2|$(rt_tables rt9)" "0|sent|1|1||0|1|0"
( with_registry retask_finished "$w_r4" "$RT_R4" ) >/dev/null 2>&1; rc=$?
check "#1206 (r4): a session that ends before the lock is taken stays finished" "$rc|$(rt_tables rt9)" "3|0|1|0"
rt_r4 %977 4999
out=$(bash "$here/fleet" send --task "$w_r4" 2>"$rt/r4.err"); rc=$?
check "#1206 (r4): a dead session whose finish names another pane is called finished too" \
  "$rc|$out|$(grep -c 'still marked finished (no live session' "$rt/r4.err")|$(rt_tables rt9)" "1||1|0|1|0"
printf '%%976\trt9c\t%s\t\t/w\t%s\t2026-12-29T00:00:00Z\n' "$work/brief.src" "$work/cfg-a" >>"$FLEET_STATE/finished.tsv"
( with_registry retask_finished "$w_r4" "" ) >/dev/null 2>&1; rc=$?
check "#1206 (r4): no session id at all moves no row" "$rc|$(rt_tables rt9)|$(rt_tables rt9c)" "3|0|1|0|0|1|0"
rt_r4 "$w_r4" 4999
finished_here "$w_r4"; rc=$?
finished_here "$w_r4" running; rc2=$?
jq -c '.tmux.socket = "/tmp/tmux-1000/default"' "$rt_r4card" >"$rt/card"; cp "$rt/card" "$rt_r4card"
finished_here "$w_r4"; rc3=$?
check "#1206 (r4): a finished session that was killed is still finished for the resume service and recover, not for --task, and never from AJ's own tmux" \
  "$rc|$rc2|$rc3" "0|1|1"
rt_r4 "$w_r4" 4242
rt_sfile "$RT_R4B" "$w_r4" claude "done" 4242 777
( with_registry retask_finished "$w_r4" "$RT_R4" ) >/dev/null 2>&1; rc=$?
check "#1206 (r4): two sessions running in one pane under the lock leave the finish" "$rc|$(rt_tables rt9)" "3|0|1|0"
rm -f -- "$KLEPSYDRA_DIR/fleet/$RT_R4B.json"
rt_r4 "$w_r4" 4242
rt_sfile "$RT_R4" %975 claude "done" 4242 777
( with_registry retask_finished "$w_r4" "$RT_R4" ) >/dev/null 2>&1; rc=$?
check "#1206 (r4): a session that moves to another pane before the lock is taken stays finished" "$rc|$(rt_tables rt9)" "3|0|1|0"
rt_r4 "$w_r4" 4242
jq -c 'del(.claude.pid, .claude.start)' "$rt_r4card" >"$rt/card"; cp "$rt/card" "$rt_r4card"
check "#1206 (r4): a file that records no process says nothing against its session" \
  "$(bash "$here/fleet" send --task "$w_r4" 2>/dev/null)|$(rt_tables rt9)" "retasked|1|0|0"
rm -f -- "$rt_r4card"
rt_r4 "$w_r4" 4999
printf '%s\trt9b\t%s\t%s\t/w\t%s\n' "$w_r4" "$work/brief.src" "$RT_R4B" "$work/cfg-a" >"$REGISTRY"
check "#1206 (r4): a registered worker whose file is not written yet is not called finished" \
  "$(bash "$here/fleet" send --task "$w_r4" 2>&1)" "not-finished"

# r4: the stale row in his pane, and a report recorded with no pane.
rt_r4 "$w_r4" 4242
printf '%s\trt9b\t%s\t%s\t/w\t%s\n' "$w_r4" "$work/brief.src" "$RT_R4B" "$work/cfg-a" >"$REGISTRY"
printf -- '-\trt9\told brief\t%s\t/w\t%s\n%%974\trt9\told brief\t%s\t/w\t%s\n' "$RT_R4" "$work/cfg-a" "$RT_R4" "$work/cfg-a" >>"$REGISTRY"
printf '1700000020\trt9\t-\tnot-pasted\tthe lost words\n1700000021\trt9\t%%976\tnot-pasted\tanother pane\n' >"$DONE_REPORTS"
: >"$FLEET_LOG"
out=$(bash "$here/fleet" send --task "$w_r4" 2>/dev/null)
check "#1206 (r4): a stale row gives up the pane and his two rows become one; his report with no pane is dropped, and the log keeps its words" \
  "$out|$(awk -F'\t' '{ print $1, $2 }' "$REGISTRY" | tr '\n' ';')|$(cut -f3 "$DONE_REPORTS")|$(jq -r 'select(.event == "fleet.send.report_dropped") | .report' "$FLEET_LOG")" \
  "retasked|- rt9b;$w_r4 rt9;|%976|the lost words"
rt_r4 "$w_r4" 4242
printf '1700000022\trt9\t%s\tnot-pasted\tkept\n' "$w_r4" >"$DONE_REPORTS"
# shellcheck disable=SC2329 # retask_finished calls it
( forget_finished() { return 1; }; with_registry retask_finished "$w_r4" "$RT_R4" ) >/dev/null 2>&1; rc=$?
check "#1206 (r4): a finish that cannot be dropped brings the report back too" "$rc|$(rt_tables rt9)" "1|0|1|1"
: >"$FLEET_STATE/finished.tsv"
rt_baks() { find "$FLEET_STATE" -maxdepth 1 -name '*.retask-bak.*' | wc -l; }
: >"$REGISTRY.retask-bak.AAAAAA"; : >"$DONE_REPORTS.retask-bak.AAAAAA"
bash "$here/fleet" send --task "$w_r4" >/dev/null 2>&1; baks=$(rt_baks)
: >"$REGISTRY.retask-bak.AAAAAA"; : >"$DONE_REPORTS.retask-bak.AAAAAA"
bash "$here/fleet" send --task "$w_r4" "with words" >/dev/null 2>&1
check "#1206 (r4): a killed run's backups go even when nobody is finished, with no text and with text" "$baks|$(rt_baks)" "0|0"
rm -f -- "$rt_r4card"; t kill-window -t "$w_r4" 2>/dev/null
unset FLEET_PROC FLEET_BOOT_ID

t kill-window -t "$h_rt" 2>/dev/null; t kill-window -t "$w_rt" 2>/dev/null
t kill-window -t "$w_rt2" 2>/dev/null; t kill-window -t "$w_rt3" 2>/dev/null; t kill-window -t "$w_rec" 2>/dev/null
t kill-window -t "$w_dup1" 2>/dev/null; t kill-window -t "$w_dup2" 2>/dev/null
t kill-window -t "$w_reuse" 2>/dev/null; t kill-window -t "$w_mov" 2>/dev/null
t kill-window -t "$w_bs" 2>/dev/null; t kill-window -t "$w_done_cur" 2>/dev/null; t kill-window -t "$w_k" 2>/dev/null
: >"$REGISTRY"
rm -f -- "$FLEET_STATE/finished.tsv" "$DONE_REPORTS" "$FLEET_STATE/orchestrator.pane" "$FLEET_STATE/orchestrator.session" "$FLEET_STATE/keepalive.state"
rm -f -- "$KLEPSYDRA_DIR/fleet/$RT_HSID.json" "$KLEPSYDRA_DIR/fleet/$RT_SID1.json" "$KLEPSYDRA_DIR/fleet/$RT_SID2.json" "$KLEPSYDRA_DIR/fleet/$RT_SID3.json" "$KLEPSYDRA_DIR/fleet/$RT_NEWSID.json" "$KLEPSYDRA_DIR/fleet/$RT_RECSID.json" "$KLEPSYDRA_DIR/fleet/$RT_DUP1.json" "$KLEPSYDRA_DIR/fleet/$RT_DUP2.json" "$KLEPSYDRA_DIR/fleet/$RT_DUP3.json" \
  "$KLEPSYDRA_DIR/fleet/$RT_REUSE_OLD.json" "$KLEPSYDRA_DIR/fleet/$RT_REUSE_NEW.json" "$KLEPSYDRA_DIR/fleet/$RT_MOVSID.json" "$KLEPSYDRA_DIR/fleet/$RT_MOV_OTHER.json" "$KLEPSYDRA_DIR/fleet/$RT_BS1.json" "$KLEPSYDRA_DIR/fleet/$RT_BS2.json" "$KLEPSYDRA_DIR/fleet/$RT_DONECUR.json" "$KLEPSYDRA_DIR/fleet/$RT_DONEOLD.json" "$KLEPSYDRA_DIR/fleet/$RT_KSID.json"
rm -rf -- "$rt"

echo "the tmux server watchdog (#290)"
: >"$FLEET_LOG"
tw="$work/tw"; mkdir -p "$tw/proc/7001" "$tw/crashes"
echo 33333333-3333-4333-8333-333333333333 >"$tw/boot"
# Booted at 1793700000; server 7001 started 555 ticks (5 s) after: a dump counts from 1793700005.
printf 'cpu  1 2 3\nbtime 1793700000\n' >"$tw/proc/stat"
printf '#!/usr/bin/env bash\necho recover >>%q\necho "recovered: x -> %%%%9"\n' "$tw/recover.calls" >"$tw/recover"; chmod +x "$tw/recover"
# The journal as journalctl reads it (#292 review 3): fixture lines are "BOOT
# EPOCH TEXT"; -b alone is this boot, -b ID another, --since @N drops older lines.
cat >"$tw/journal" <<EOF
#!/usr/bin/env bash
b=\$(tr -d - <"$tw/boot") since=0
while (( \$# )); do
  case \$1 in
    -b) [[ \${2:-} =~ ^[0-9a-f]{32}\$ ]] && { b=\$2; shift; } ;;
    --since) since=\${2#@}; shift ;;
  esac
  shift
done
awk -v b="\$b" -v s="\$since" '\$1 == b && \$2 >= s { sub(/^[^ ]+ [^ ]+ /, ""); print }' "$tw/kernel" 2>/dev/null
EOF
chmod +x "$tw/journal"
CUR=33333333-3333-4333-8333-333333333333 PREV=22222222-2222-4222-8222-222222222222
CAP="WSL (1291 - CaptureCrash): Capturing crash for pid: 7001, executable: !usr!bin!tmux, signal: 11, port: 50005"
jl() { printf '%s %s Nov 03 06:02:27 host unknown: %s\n' "${1//-/}" "$2" "$3" >>"$tw/kernel"; } # BOOT EPOCH TEXT
stat7001() { printf '7001 (tmux: server) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %s 0 0\n' "$1" >"$tw/proc/7001/stat"; }
# A server of the boot before, last seen just after it started; called after gone_server.
prev_server() { echo "7001 555 $PREV 1793600005" >"$FLEET_STATE/tmux-server"; echo 1793600065 >"$FLEET_STATE/tmux-server.seen"; }
# W: the watchdog against a socket that answers (FLEET_SOCK) or none (WSOCK=gone).
W() { FLEET_SOCK=${WSOCK:-$FLEET_SOCK} FLEET_PROC=${WPROC:-/proc} FLEET_BOOT_ID="$tw/boot" FLEET_CRASH_DIR="$tw/crashes" \
  FLEET_JOURNAL="$tw/journal" FLEET_RECOVER="${WREC:-$tw/recover}" WSL_DISTRO_NAME=Test FLEET_INTEROP_PROBE=${WPROBE:-true} \
  FLEET_INIT_INTEROP="$tw/no-interop" bash "$here/tmux-watch.sh" 2>/dev/null; }
rm -f -- "$FLEET_STATE/tmux-server"
W
check "#290: the answering server is recorded with its pid and this boot" \
  "$(cut -d' ' -f1,3 "$FLEET_STATE/tmux-server")" "$(t display -p '#{pid}') 33333333-3333-4333-8333-333333333333"
check "#292 review 3: and when it started, as an epoch" "$(awk '{ print NF, ($4 ~ /^[0-9]+$/) }' "$FLEET_STATE/tmux-server")" "4 1"
# #292 review 4: the epoch's value decides what the next boot's journal is read
# from. A /proc of fixed btime (WSL's own steps forward now and then) holding
# the answering server's real stat.
sp=$(t display -p '#{pid}'); mkdir -p "$tw/p2/$sp"; cp "/proc/$sp/stat" "$tw/p2/$sp/stat"; printf 'cpu  1 2 3\nbtime 1793700000\n' >"$tw/p2/stat"
stt=$(cat "$tw/p2/$sp/stat"); read -ra stf <<<"${stt##*) }"
rm -f -- "$FLEET_STATE/tmux-server"; WPROC="$tw/p2" W
check "#292 review 4: the epoch is the boot's btime plus the server's start in seconds" \
  "$(cut -d' ' -f4 "$FLEET_STATE/tmux-server")" "$(( 1793700000 + stf[19] / $(getconf CLK_TCK) ))"
rm -f -- "$FLEET_STATE/tmux-server"; W
cut -d' ' -f1-3 "$FLEET_STATE/tmux-server" >"$work/tsold"; cp "$work/tsold" "$FLEET_STATE/tmux-server"; : >"$FLEET_LOG"
W
check "#292 review 3: a record from before the epoch was kept, of the same server: kept again with it, nothing recovered" \
  "$(awk '{ print NF }' "$FLEET_STATE/tmux-server") $(grep -c "watching the fleet's tmux server" "$FLEET_LOG") $(grep -c 'crashed' "$FLEET_LOG")" "4 1 0"
W
check "#290: an unchanged server is logged once" "$(grep -c "watching the fleet's tmux server" "$FLEET_LOG")" "1"
# A recorded server 7001 (start 555) that has since gone, last seen just after it started.
gone_server() { echo "7001 555 $(cat "$tw/boot") 1793700005" >"$FLEET_STATE/tmux-server"; echo 1793700065 >"$FLEET_STATE/tmux-server.seen"; rm -f -- "$tw/proc/7001/stat" "$tw/recover.calls" "$tw/kernel" "$tw"/crashes/*; }
gone_server
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#290: gone with no crash record: logged, never recovered" \
  "$(grep -c 'ended with no crash record' "$FLEET_LOG") $(cat "$tw/recover.calls" 2>/dev/null || echo none) $(test -e "$FLEET_STATE/tmux-server" && echo kept || echo cleared)" "1 none cleared"
gone_server; : >"$tw/crashes/wsl-crash-1793703747-7001-_usr_bin_tmux-11.dmp"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#290: WSL's crash dump for its pid: fleet recover runs once, logged with the signal" \
  "$(cat "$tw/recover.calls") $(jq -r 'select(.message | startswith("the fleet'"'"'s tmux server crashed")) | .signal' "$FLEET_LOG")" "recover 11"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#290: the next minute does not recover again" "$(wc -l <"$tw/recover.calls")" "1"
gone_server; jl "$CUR" 1793703747 "tmux: server[7001]: segfault at 118 ip 00007d65 sp 00007ffd error 4 in libevent_core-2.1.so.7"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review: the kernel's segfault line (another pid namespace's pid) is no crash record" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; jl "$CUR" 1793703747 "$CAP"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review: WSL's CaptureCrash line for its pid alone is a crash record" "$(cat "$tw/recover.calls")" "recover"
gone_server; jl "$CUR" 1793703747 "${CAP/pid: 7001/pid: 7002}"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: a CaptureCrash line for another pid is no crash record" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; jl "$CUR" 1793697000 "$CAP"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: one for its pid dated before the server started is none either" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; jl "$PREV" 1793703747 "$CAP"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: nor one in another boot's journal" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; : >"$tw/crashes/wsl-crash-1793690000-7001-_usr_bin_tmux-11.dmp"; : >"$FLEET_LOG"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review: a dump from before the server started (an earlier boot's, its pid reused) is no crash record" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(grep -c 'ended with no crash record' "$FLEET_LOG")" "none 1"
gone_server; : >"$tw/crashes/wsl-crash-$(date +%s)-7001-_usr_bin_tmux-11.dmp"
W
check "#290: a new server started before the watchdog looked: the old one's crash still recovers, and the new one is recorded" \
  "$(cat "$tw/recover.calls") $(cut -d' ' -f1 "$FLEET_STATE/tmux-server")" "recover $(t display -p '#{pid}')"
gone_server; : >"$tw/crashes/wsl-crash-1-7001-_usr_bin_tmux-11.dmp"; stat7001 555
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#290: the recorded server still runs (it did not answer once): nothing yet" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(cut -d' ' -f1 "$FLEET_STATE/tmux-server")" "none 7001"
gone_server; : >"$tw/crashes/wsl-crash-1-7001-_usr_bin_tmux-11.dmp"; prev_server
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#290: a server from an earlier boot is left to fleet keepalive (#661), not recovered here" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(grep -c 'from an earlier boot' "$FLEET_LOG")" "none 1"
# #292 review 2: on 11-03 WSL shut down 17 s after the crash took the fleet's
# tab, before the watchdog's next minute; the next boot finds the crash in the
# previous boot's journal and recovers.
gone_server; prev_server; jl "$PREV" 1793603747 "$CAP"
: >"$FLEET_LOG"; WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 2: a crash before the last shutdown, in the previous boot's journal: fleet recover runs on this boot" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(grep -c 'crashed before the last shutdown' "$FLEET_LOG")" "recover 1"
gone_server; prev_server; jl "$CUR" 1793603747 "$CAP"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: a record of that pid in this boot's journal, not the previous one's, recovers nothing" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; prev_server; jl "$PREV" 1793597000 "$CAP"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: nor one from that boot dated before the server started (an earlier tmux with its pid)" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
gone_server; prev_server; jl "$PREV" 1793603747 "${CAP/pid: 7001/pid: 7002}"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review 3: nor a crash of another pid in that boot" "$(cat "$tw/recover.calls" 2>/dev/null || echo none)" "none"
# #292 review: a recover that cannot reach Windows, or leaves an agent NOT
# STARTED, is tried again each minute, then given up and said so.
crash() { gone_server; : >"$tw/crashes/wsl-crash-1793703747-7001-_usr_bin_tmux-11.dmp"; rm -f -- "$FLEET_STATE/tmux-recover.pending"; : >"$FLEET_LOG"; }
crash; WPROBE=false WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review: no Windows interop from the unit: nothing launched, left pending, logged why" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(cat "$FLEET_STATE/tmux-recover.pending") $(jq -r 'select(.message | contains("trying again next minute")) | .why' "$FLEET_LOG" | grep -c 'Windows interop did not answer')" "none 7001 1 1"
WSOCK=gone-$$ WPROC="$tw/proc" W
check "#292 review: the next minute, with interop back, it recovers and clears the pending record" \
  "$(cat "$tw/recover.calls") $(test -e "$FLEET_STATE/tmux-recover.pending" && echo pending || echo cleared)" "recover cleared"
printf '#!/usr/bin/env bash\necho recover >>%q\necho "recovered: x -> NOT STARTED"\n' "$tw/recover.calls" >"$tw/recover-ns"; chmod +x "$tw/recover-ns"
crash; for _ in 1 2 3; do FLEET_RECOVER_TRIES=3 WREC="$tw/recover-ns" WSOCK=gone-$$ WPROC="$tw/proc" W; done
check "#292 review: an agent NOT STARTED is tried again each minute, then given up after the tries and said so" \
  "$(wc -l <"$tw/recover.calls") $(test -e "$FLEET_STATE/tmux-recover.pending" && echo pending || echo cleared) $(grep -c 'gave up; run fleet recover by hand' "$FLEET_LOG")" "3 cleared 1"
printf '#!/usr/bin/env bash\necho recover >>%q\necho "error: another fleet recover is running"; exit 1\n' "$tw/recover.calls" >"$tw/recover-busy"; chmod +x "$tw/recover-busy"
crash; for _ in 1 2 3 4; do FLEET_RECOVER_TRIES=3 WREC="$tw/recover-busy" WSOCK=gone-$$ WPROC="$tw/proc" W; done
check "#661: another recover holding the lock (keepalive's) uses no try: still pending after more runs than tries" \
  "$(test -e "$FLEET_STATE/tmux-recover.pending" && echo pending || echo cleared) $(grep -c 'gave up; run fleet recover by hand' "$FLEET_LOG") $(grep -c 'waits: another fleet recover is running' "$FLEET_LOG")" "pending 0 4"
rm -f -- "$FLEET_STATE/tmux-recover.pending" "$tw/recover.calls"
crash; WSOCK=gone-$$ WPROC="$tw/proc" FLEET_STATE=$FLEET_STATE FLEET_SOCK=gone-$$ FLEET_PROC="$tw/proc" FLEET_BOOT_ID="$tw/boot" FLEET_CRASH_DIR="$tw/crashes" \
  FLEET_JOURNAL="$tw/journal" FLEET_RECOVER="$tw/recover" FLEET_INTEROP_PROBE=true env -u WSL_DISTRO_NAME bash "$here/tmux-watch.sh" 2>/dev/null
check "#292 review: a unit with no WSL_DISTRO_NAME says so and launches nothing" \
  "$(cat "$tw/recover.calls" 2>/dev/null || echo none) $(jq -r '.why // empty' "$FLEET_LOG" | grep -c 'no WSL_DISTRO_NAME')" "none 1"
rm -f -- "$FLEET_STATE/tmux-server" "$FLEET_STATE/tmux-recover.pending"
check "#292 review / #533 / #661 / #444: install passes WSL_DISTRO_NAME into the watchdog's, the doctor's, the resume pass's, the keepalive's, the schedule's, the pane watcher's (#558) and the daily report's (#621) units, the two that recover with an hour to run" \
  "$(grep -cF 'WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=' "$here/install.sh") $(grep -c '^TimeoutStartSec=3600$' "$here/install.sh")" "7 2"

echo "the running server reads the installed conf (#292 review)"
cs="kl-conf-$$" cdir="$work/confdir"; mkdir -p "$cdir"
cp "$here/../hooks/klepsydra-tmux.conf" "$here/../hooks/klepsydra-pane-died.sh" "$here/../hooks/klepsydra-pane-opened.sh" "$cdir/"
tmux -L "$cs" -f /dev/null new-session -d -s fleet "sleep 600"
tmux -L "$cs" set -g remain-on-exit failed
dp=$(tmux -L "$cs" new-window -d -P -F '#{pane_id}' -t fleet: "sh -c 'exit 3'")
pane_ended "$dp" "$cs"
check "a doctor run before: the server has no pane-died hook, nor those that note its panes (#1264): two warnings" \
  "$(FLEET_SOCK=$cs FLEET_HOOK_DIR=$cdir bash "$here/doctor.sh" 2>/dev/null | grep -cE '^warn *(pane-died hook|pane-opened hooks): not set')" "2"
FLEET_SOCK=$cs KLEPSYDRA_DEAD_DIR="$work/dead290" bash "$here/tmux-conf.sh" "$cdir" 2>/dev/null; rc=$?
check "tmux-conf.sh: the running server takes the hook, and a pane already dead there is started again" \
  "$rc $(tmux -L "$cs" show-hooks -g pane-died | grep -c 'klepsydra-pane-died.sh') $(tmux -L "$cs" display -p -t "$dp" '#{pane_dead}') $(tmux -L "$cs" show -pqv -t "$dp" @klepsydra_dead | cut -d' ' -f2-)" \
  "0 1 0 its process exited with status 3"
check "and the doctor sees the hooks" "$(FLEET_SOCK=$cs FLEET_HOOK_DIR=$cdir bash "$here/doctor.sh" 2>/dev/null | grep -cE '^ok *(pane-died hook|pane-opened hooks)')" "2"
check "#292 review 2: the hook set but its script missing: a warning" \
  "$(FLEET_SOCK=$cs FLEET_HOOK_DIR=$work/nohooks bash "$here/doctor.sh" 2>/dev/null | grep -cE '^warn *(pane-died hook: set, but .*klepsydra-pane-died.sh is missing|pane-opened hooks: .*script is missing)')" "2"
printf '[wsl2]\nmemory=8GB\n' >"$work/wslconfig"
check "#292 review 2: a .wslconfig that lets WSL shut down when idle: a warning naming the setting" \
  "$(FLEET_SOCK=$cs FLEET_WSLCONFIG=$work/wslconfig bash "$here/doctor.sh" 2>/dev/null | grep -c '^warn *WSL stays up: add instanceIdleTimeout=-1 under \[general\]')" "1"
printf '[wsl2]\nmemory=8GB\n[General]\n instanceIdleTimeout = -1\n' >"$work/wslconfig"
check "#292 review 2: with instanceIdleTimeout=-1 under [general]: ok" \
  "$(FLEET_SOCK=$cs FLEET_WSLCONFIG=$work/wslconfig bash "$here/doctor.sh" 2>/dev/null | grep -c '^ok *WSL stays up')" "1"
printf '[wsl2]\ninstanceIdleTimeout=-1\n' >"$work/wslconfig"
check "#292 review 2: the setting under [wsl2] does nothing, so still a warning" \
  "$(FLEET_SOCK=$cs FLEET_WSLCONFIG=$work/wslconfig bash "$here/doctor.sh" 2>/dev/null | grep -c '^warn *WSL stays up')" "1"
# #292 review 4: the real gate and path: on WSL (WSL_DISTRO_NAME) the doctor reads
# the .wslconfig in the Windows home above klepsydra's AppData folder.
mkdir -p "$work/Users/x/AppData/Local/k"; printf '[general]\r\ninstanceIdleTimeout=-1\r\n' >"$work/Users/x/.wslconfig"
wdoc() { FLEET_SOCK=$cs KLEPSYDRA_DIR="$work/Users/x/AppData/Local/k" bash "$here/doctor.sh" 2>/dev/null | awk '/ WSL stays up:/ { print $1 }'; }
check "#292 review 4: on WSL, with the Windows home's .wslconfig keeping it up (CRLF): ok; off WSL: no check" \
  "$(WSL_DISTRO_NAME=Test wdoc)|$(wdoc)" "ok|"
printf '[wsl2]\r\nmemory=8GB\r\n' >"$work/Users/x/.wslconfig"
check "#292 review 4: and without the setting there: a warning" "$(WSL_DISTRO_NAME=Test wdoc)" "warn"
tmux -L "$cs" kill-server 2>/dev/null
check "tmux-conf.sh with no server running does nothing" "$(FLEET_SOCK=$cs bash "$here/tmux-conf.sh" "$cdir" 2>/dev/null; echo $?)" "0"

# #389: doctor checks that a card's face and its terminal's voice match
mkdir -p "$work/dproc/91001" "$work/dproc/91002" "$KLEPSYDRA_DIR/fleet"
printf 'KERYX_VOICE=am_michael\0' >"$work/dproc/91001/environ"
printf 'KERYX_VOICE=am_puck\0' >"$work/dproc/91002/environ"
S1=aaaaaaaa-0000-4000-8000-000000000481
S2=aaaaaaaa-0000-4000-8000-000000000482
S3=aaaaaaaa-0000-4000-8000-000000000483
cat >"$KLEPSYDRA_DIR/fleet/$S1.json" <<EOF
{"v":1,"session_id":"s1","orchestrator":true,"face":"am_michael","claude":{"pid":91001,"start":1}}
EOF
cat >"$KLEPSYDRA_DIR/fleet/$S2.json" <<EOF
{"v":1,"session_id":"s2","orchestrator":false,"face":"af_bella","claude":{"pid":91002,"start":1}}
EOF
check "#389: doctor warns when a card's face and its terminal's voice differ" \
  "$(KLEPSYDRA_PROC="$work/dproc" bash "$here/doctor.sh" 2>/dev/null | grep '^warn voice 91002:' | tr -s ' ')" \
  "warn voice 91002: card has af_bella but terminal has am_puck"
check "#389: doctor does not warn when they match" \
  "$(KLEPSYDRA_PROC="$work/dproc" bash "$here/doctor.sh" 2>/dev/null | grep -c '^warn voice 91001:')" "0"
# #417 review: a card with no face keeps its fields in place (a merged empty
# field read the start time as the pid and checked another process).
cat >"$KLEPSYDRA_DIR/fleet/$S3.json" <<EOF
{"v":1,"session_id":"s3","orchestrator":false,"claude":{"pid":91003,"start":91002}}
EOF
check "#417 review: a card with no face is not checked, and no other pid is" \
  "$(KLEPSYDRA_PROC="$work/dproc" bash "$here/doctor.sh" 2>/dev/null | grep -c '^warn voice 9100[23]:')" "1"
rm -f "$KLEPSYDRA_DIR/fleet/$S3.json"
# The environment says only what the session started with; keryx's hold is what it speaks (a fallback or a pick).
printf 'KERYX_VOICE=af_bella\0' >"$work/dproc/91002/environ"
printf '{"holders":{"91002:1":{"voice":"am_puck","seen":1}}}' >"$work/dvoices.json"
check "#395 review: doctor reads keryx's hold before the environment" \
  "$(KERYX_VOICES="$work/dvoices.json" KLEPSYDRA_PROC="$work/dproc" bash "$here/doctor.sh" 2>/dev/null | grep '^warn voice 91002:' | tr -s ' ')" \
  "warn voice 91002: card has af_bella but terminal has am_puck"
# #846 review: one /proc root for the whole run. KLEPSYDRA_PROC outranks FLEET_PROC,
# and lib.sh and every child script see that root under both names.
cat >"$work/broot.sh" <<'EOF'
#!/usr/bin/env bash
printf '%s\t-\t-\t-\t-\n' "${KLEPSYDRA_PROC-unset}|${FLEET_PROC-unset}"
EOF
check "#846 review: KLEPSYDRA_PROC outranks FLEET_PROC, and doctor's children see that root under both names" \
  "$(FLEET_BROWSER_SCRIPT="$work/broot.sh" FLEET_PROC="$work/proc" KLEPSYDRA_PROC="$work/dproc/" bash "$here/doctor.sh" 2>/dev/null | grep -o '^warn MCP browsers: pid [^ ]*')" \
  "warn MCP browsers: pid $work/dproc|$work/dproc"
check "#846 review: with FLEET_PROC alone, children see it under both names" \
  "$(env -u KLEPSYDRA_PROC FLEET_BROWSER_SCRIPT="$work/broot.sh" FLEET_PROC="$work/proc" bash "$here/doctor.sh" 2>/dev/null | grep -o '^warn MCP browsers: pid [^ ]*')" \
  "warn MCP browsers: pid $work/proc|$work/proc"
rm -f "$work/broot.sh"
rm -f "$KLEPSYDRA_DIR/fleet/$S1.json" "$KLEPSYDRA_DIR/fleet/$S2.json"
rm -rf "$work/dproc/91001" "$work/dproc/91002"

echo "#515: a brief naming more than one repo's items"
mkdir -p "$work/repos/keryx/.git" "$work/repos/klepsydra/.git"
printf '%s\n' 'Work on keryx#71 and https://github.com/ajbarea/keryx/pull/95.' 'Read the PR, open a PR, review the issue#3 and PR#4 notes.' >"$work/one-repo.md"
check "#515: one repo's items, and words before PR or a #, are no warning" \
  "$(FLEET_REPOS_ROOT="$work/repos" bash "$here/brief.sh" one-repo "$work/one-repo.md" 2>&1 >/dev/null | grep -c 'warning: brief')" "0"
printf '%s\n' 'Review ajbarea/keryx#99, then https://github.com/ajbarea/klepsydra/issues/515.' >"$work/two-repo.md"
check "#515: two repos' items warn, naming both" \
  "$(FLEET_REPOS_ROOT="$work/repos" bash "$here/brief.sh" two-repo "$work/two-repo.md" 2>&1 >/dev/null | grep '^warning: brief')" \
  "warning: brief two-repo names issues or PRs in keryx, klepsydra; one PR-sized item a session keeps its context small (chain briefs instead)"
check "#515: and the brief is still written" "$(test -s "$FLEET_STATE/task-two-repo.src" && echo yes)" "yes"
rm -f -- "$FLEET_STATE/task-one-repo.src" "$FLEET_STATE/task-two-repo.src"

echo "a pane open with its agent dead (#288)"
: >"$FLEET_LOG"
# A crash: tmux keeps the pane (the fleet's remain-on-exit failed) once its process aborts.
dp=$(t new-window -d -P -F '#{pane_id}' -t fleet: "sh -c 'sleep 0.5; kill -ABRT \$\$'")
t set -p -t "$dp" remain-on-exit failed
pane_ended "$dp"
check "#288: a crashed pane is open and dead, with its signal" "$(pane_dead_why "$dp")" "its process ended on signal 6"
IDLE_S=0 WATCH_TICK=0.1 timeout 20 bash "$here/watch-panes.sh" "$dp" >"$work/wdead.out" 2>/dev/null
check "#288: the watcher wakes on it at once (03:07 on 11-03 woke nobody)" "$(cat "$work/wdead.out")" "DEAD $dp (its process ended on signal 6)"
check "#288: logged with its reason" "$(jq -r 'select(.message | startswith("watched pane'"'"'s agent is dead")) | .pane + " " + .reason' "$FLEET_LOG")" "$dp its process ended on signal 6"
# A shell in front where claude ran: dead on the second look in a row.
sp=$(t new-window -d -P -F '#{pane_id}' -t fleet: "bash --norc --noprofile -i"); sleep 0.5
check "#288: a shell in front reads as dead" "$(pane_dead_why "$sp")" "a bash prompt is in front where its claude ran"
IDLE_S=0 WATCH_TICK=0.1 timeout 20 bash "$here/watch-panes.sh" "$sp" >"$work/wdead.out" 2>/dev/null
check "#288: the watcher wakes on a shell in front after a second look" \
  "$(cat "$work/wdead.out") | $(grep -c 'looking again next tick' "$FLEET_LOG")" "DEAD $sp (a bash prompt is in front where its claude ran) | 1"
# A command that shows a shell for a moment as it starts wakes nobody.
rm -f -- "$work/gate288"
gp=$(t new-window -d -P -F '#{pane_id}' -t fleet: "bash --norc --noprofile -c 'until [ -e $work/gate288 ]; do read -rt 0.05 _; done; exec sleep 600'")
: >"$FLEET_LOG"
IDLE_S=600 WATCH_TICK=0.4 timeout 20 bash "$here/watch-panes.sh" "$gp" >"$work/wdead.out" 2>/dev/null &
wjob=$!
for _ in $(seq 50); do grep -q 'looking again next tick' "$FLEET_LOG" 2>/dev/null && break; sleep 0.05; done
touch "$work/gate288"; sleep 1.5
check "#288: a shell seen once, then the agent's command, wakes nobody" \
  "$(grep -c 'looking again next tick' "$FLEET_LOG") $(kill -0 "$wjob" 2>/dev/null && echo watching || echo "woke: $(cat "$work/wdead.out")")" "1 watching"
kill "$wjob" 2>/dev/null; wait "$wjob" 2>/dev/null
check "#288: a live pane and a gone one are not dead" "$(pane_dead_why "$gp" || echo alive) $(pane_dead_why %9999 || echo none)" "alive none"
# #290's pane-died hook starts a dead pane again on its saved screen and marks it
# "<viewer pid> <reason>"; a mark another pid left (the pane started again by hand) is stale.
t set -p -t "$gp" @klepsydra_dead "1 its process ended on signal 6"
check "#314 review: a mark left by another pid does not make a live pane dead" "$(pane_dead_why "$gp" || echo alive)" "alive"
t set -p -t "$gp" @klepsydra_dead "$(t display -p -t "$gp" '#{pane_pid}') its process ended on signal 6"
check "#314 review: the viewer's own mark reads dead, its pid left out" "$(pane_dead_why "$gp")" "its process ended on signal 6"
IDLE_S=600 WATCH_TICK=0.1 timeout 20 bash "$here/watch-panes.sh" "$gp" >"$work/wdead.out" 2>/dev/null
check "#288: a pane the pane-died hook marked is dead at once, with the hook's reason" "$(cat "$work/wdead.out")" "DEAD $gp (its process ended on signal 6)"
t set -p -t "$gp" @klepsydra_dead "1 its process ended on signal 6"
IDLE_S=600 WATCH_TICK=0.2 timeout 1 bash "$here/watch-panes.sh" "$gp" >"$work/wdead.out" 2>/dev/null
check "#314 review: the watcher wakes on no stale mark" "$(cat "$work/wdead.out")" ""
# The doctor: a row whose session file still reads alive, in a dead pane, is
# gone with the pane named; Heph dead in his pane is his remote control FAIL.
# The recover section's fake /proc and boot id: process 4242 started at tick 777.
export FLEET_BOOT_ID="$work/boot_id" FLEET_PROC="$work/proc"
SD=aaaaaaaa-0000-4000-8000-0000000000d1
sfile "$SD" 4242 777 "$NOWBOOT" "$dp"
cp -p -- "$REGISTRY" "$work/reg-before-288"
printf '%s\tdeadone\t%s\t%s\t/w\n' "$dp" "$work/bc.src" "$SD" >>"$REGISTRY"
check "#288: the row's own session reads alive by its file" "$(row_state "$dp" "$SD")" "running"
cp -p -- "$FLEET_STATE/orchestrator.pane" "$work/orch-before-288" 2>/dev/null
printf '%s\n' "$sp" >"$FLEET_STATE/orchestrator.pane"
doc=$(FLEET_DEAD_RECHECK_S=0 bash "$here/doctor.sh" 2>/dev/null)
check "#288: doctor counts the dead pane's agent as gone, naming the pane" \
  "$(grep '^FAIL agents' <<<"$doc" | grep -o "deadone (pane $dp open, its process ended on signal 6)")" "deadone (pane $dp open, its process ended on signal 6)"
check "#288: Heph dead in his pane fails his remote control check; the worker gets no remote control line" \
  "$(grep "^FAIL remote control $sp (orchestrator)" <<<"$doc") | $(grep -c "remote control $dp " <<<"$doc")" \
  "FAIL remote control $sp (orchestrator): the pane is open but its agent is dead: a bash prompt is in front where its claude ran | 0"
# An agent that finished and then exited leaves a dead pane too: still finished, never gone.
SF=aaaaaaaa-0000-4000-8000-0000000000d2
sfile "$SF" 4243 778 "$NOWBOOT" "$dp"
jq '. + {ended: {reason: "prompt_input_exit"}}' "$KLEPSYDRA_DIR/fleet/$SF.json" >"$work/sf.json" && mv -- "$work/sf.json" "$KLEPSYDRA_DIR/fleet/$SF.json"
printf '%s\tdoneone\t%s\t%s\t/w\n' "$dp" "$work/bc.src" "$SF" >>"$REGISTRY"
doc=$(FLEET_DEAD_RECHECK_S=0 bash "$here/doctor.sh" 2>/dev/null)
check "#288: a finished agent in a dead pane is a finished warn, not a gone FAIL" \
  "$(grep '^FAIL agents' <<<"$doc" | grep -c doneone) $(grep -cE '^warn (finished )?agents: .*doneone' <<<"$doc")" "0 1"
rm -f -- "$KLEPSYDRA_DIR/fleet/$SF.json"
rm -f -- "$FLEET_STATE/orchestrator.pane" "$KLEPSYDRA_DIR/fleet/$SD.json"
[[ -e $work/orch-before-288 ]] && cp -p -- "$work/orch-before-288" "$FLEET_STATE/orchestrator.pane"
cp -p -- "$work/reg-before-288" "$REGISTRY"
for w in "$dp" "$sp" "$gp"; do t kill-pane -t "$w" 2>/dev/null; done
unset FLEET_BOOT_ID FLEET_PROC

echo "the fleet log"
check "every line is one JSON object with ts, level, target and message" \
  "$(jq -s 'all(has("ts") and has("level") and has("target") and has("message"))' "$FLEET_LOG")" "true"
FLEET_LOG_MAX=200 FLEET_TARGET=fleet::test bash -c ". '$here/lib.sh'; for i in 1 2 3 4 5 6 7 8; do flog INFO line\$i; done"
check "past its cap the log is renamed, and only the newest four are kept" \
  "$(find "${FLEET_LOG%/*}" -name 'fleet_*.log' | wc -l)" "4"

echo "wait_runtime_dir: recover's wait for the boot's runtime folder (#517)"
# wr VAR=value...: "rc|stderr lines joined by ;|the ticks it slept". No real time at all (a
# loaded machine is slow to source lib.sh, which is no wait): sleep is a shim that records each
# tick, moves a fake uptime (FLEET_UPTIME, unless the case names its own) on by it, and with
# WR_AT=N runs WR_DO during the Nth (the folder, link or socket coming). The ticks read "none",
# or "Nxtick" when all alike.
wr() {
  local rc t uniq
  local -a a
  : >"$work/wr.ticks"
  printf '1000.00 5.00\n' >"$work/wr.uptime"
  # shellcheck disable=SC2016 # the inner shell expands its own variables
  env "$@" WR_TICKS="$work/wr.ticks" WR_UPTIME="$work/wr.uptime" bash -c '. "$1"
    export FLEET_UPTIME=${FLEET_UPTIME:-$WR_UPTIME}
    n=0
    sleep() {
      local t=$1 up cs
      n=$((n + 1)); printf "%s " "$t" >>"$WR_TICKS"
      [[ $t == *.* ]] || t=$t.0
      cs=${t#*.}00
      cs=$(( 10#${t%%.*} * 100 + 10#${cs:0:2} ))
      if { read -r up _ <"$FLEET_UPTIME"; } 2>/dev/null; then
        up=$(( 10#${up%.*} * 100 + 10#${up#*.} + cs ))
        printf "%d.%02d 5.00\n" $((up / 100)) $((up % 100)) >"$FLEET_UPTIME"
      fi
      if [[ $n == "${WR_AT:-0}" ]]; then eval "$WR_DO"; fi
    }
    wait_runtime_dir' _ "$here/lib.sh" 2>"$work/wr.err"; rc=$?
  read -r -a a <"$work/wr.ticks"
  if (( ${#a[@]} == 0 )); then t=none
  else
    uniq=$(printf '%s\n' "${a[@]}" | sort -u)
    if [[ $uniq == *$'\n'* ]]; then t="${a[*]}"; else t="${#a[@]}x$uniq"; fi
  fi
  printf '%s|%s|%s' "$rc" "$(sed -E 's/^[^ ]+ [^ ]+ //' "$work/wr.err" | paste -sd';')" "$t"
}
mkdir -m 700 "$work/wr-own"
check "#517: unset XDG_RUNTIME_DIR: nothing to wait for" "$(wr -u XDG_RUNTIME_DIR)" "0||none"
check "#517: a folder of ours: no wait, no line" "$(wr XDG_RUNTIME_DIR="$work/wr-own/")" "0||none"
out=$(wr XDG_RUNTIME_DIR="$work/wr-late" FLEET_RUNTIME_WAIT=5 FLEET_RUNTIME_TICK=0.1 WR_AT=3 WR_DO="mkdir -m 700 '$work/wr-late'")
check "#517: a folder made while it waits: one line, then on" "${out%|*}" "0|INFO waiting for the runtime folder before launching event=fleet.runtime_dir.waiting dir=$work/wr-late timeout_s=5"
# As soon as it comes: the tick it was made in is the last, and each is the one asked for.
check "#517: as soon as it comes" "${out##*|}" "3x0.1"
check "#517: never made: gives up at its timeout with a warning" \
  "$(wr XDG_RUNTIME_DIR="$work/wr-never" FLEET_RUNTIME_WAIT=1 FLEET_RUNTIME_TICK=0.1)" \
  "1|INFO waiting for the runtime folder before launching event=fleet.runtime_dir.waiting dir=$work/wr-never timeout_s=1;WARN the runtime folder did not appear; launching anyway event=fleet.runtime_dir.not_ready dir=$work/wr-never timeout_s=1|10x0.1"
check "#517: FLEET_RUNTIME_WAIT=0 gives up at once" "$(wr XDG_RUNTIME_DIR="$work/wr-never" FLEET_RUNTIME_WAIT=0)" \
  "1|WARN the runtime folder did not appear; launching anyway event=fleet.runtime_dir.not_ready dir=$work/wr-never timeout_s=0|none"
# Waiting cannot make a folder ours: warned at once, whatever the timeout.
check "#517 N4: a foreign folder is no runtime folder, and no wait" "$(wr XDG_RUNTIME_DIR=/usr FLEET_RUNTIME_WAIT=5)" \
  "1|WARN the runtime folder is not this user's own; launching anyway event=fleet.runtime_dir.not_ready dir=/usr|none"
out=$(wr XDG_RUNTIME_DIR="$work/wr-late-link" FLEET_RUNTIME_WAIT=5 FLEET_RUNTIME_TICK=0.1 WR_AT=3 WR_DO="ln -s '$work/wr-own' '$work/wr-late-link'")
check "#517 N4: one that comes as a symlink ends the wait at once, warned" "${out#*;}" \
  "WARN the runtime folder is not this user's own; launching anyway event=fleet.runtime_dir.not_ready dir=$work/wr-late-link|3x0.1"
ln -s "$work/wr-own" "$work/wr-link"
# Where systemd booted, the user manager's socket ends the wait, not the folder.
mkdir -p "$work/wr-sd" "$work/wr-own/systemd"
out=$(wr XDG_RUNTIME_DIR="$work/wr-own" FLEET_SYSTEMD_BOOTED="$work/wr-sd" FLEET_RUNTIME_WAIT=5 FLEET_RUNTIME_TICK=0.1 WR_AT=3 \
  WR_DO="python3 -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' '$work/wr-own/systemd/private'")
check "#517 review: with systemd, the folder alone is not enough: waits for the user manager" "$out" \
  "0|INFO waiting for the runtime folder before launching event=fleet.runtime_dir.waiting dir=$work/wr-own timeout_s=5 user_manager=$work/wr-own/systemd/private|3x0.1"
rm -f -- "$work/wr-own/systemd/private"
check "#517 review: and a user manager that never starts is warned about at the timeout" \
  "$(wr XDG_RUNTIME_DIR="$work/wr-own" FLEET_SYSTEMD_BOOTED="$work/wr-sd" FLEET_RUNTIME_WAIT=1 FLEET_RUNTIME_TICK=0.1)" \
  "1|INFO waiting for the runtime folder before launching event=fleet.runtime_dir.waiting dir=$work/wr-own timeout_s=1 user_manager=$work/wr-own/systemd/private;WARN the user manager did not start; launching anyway event=fleet.runtime_dir.not_ready dir=$work/wr-own timeout_s=1|10x0.1"
rm -rf -- "${work:?}/wr-own/systemd" "${work:?}/wr-sd"
check "#517 N4: nor a symlink, even to a folder of ours" "$(wr XDG_RUNTIME_DIR="$work/wr-link" FLEET_RUNTIME_WAIT=5)" \
  "1|WARN the runtime folder is not this user's own; launching anyway event=fleet.runtime_dir.not_ready dir=$work/wr-link|none"
for v in abc 1.5 -3 1234567; do
  check "#517 N1: FLEET_RUNTIME_WAIT=$v is warned about and taken as 180" "$(wr XDG_RUNTIME_DIR="$work/wr-own" FLEET_RUNTIME_WAIT="$v")" \
    "0|WARN FLEET_RUNTIME_WAIT is not a whole number of seconds; waiting 180 event=fleet.settings.number_refused value=$v|none"
done
check "#517 N1: a leading zero is still seconds" "$(wr XDG_RUNTIME_DIR="$work/wr-own" FLEET_RUNTIME_WAIT=08)" "0||none"
# #518 N2: the wait runs on the time since boot (/proc/uptime), which a WSL
# clock step does not move: uptime jumping 200 s ends a 5 s wait at once.
printf '1000.00 5.00\n' >"$work/wr-uptime"
out=$(wr XDG_RUNTIME_DIR="$work/wr-never" FLEET_RUNTIME_WAIT=5 FLEET_RUNTIME_TICK=0.1 FLEET_UPTIME="$work/wr-uptime" \
  WR_AT=3 WR_DO="printf '1200.00 5.00\n' >'$work/wr-uptime'")
check "#518 N2: the deadline is uptime's, not the wall clock's" "${out%%|*}|${out##*|}" "1|3x0.1"
check "#518 N2: without /proc/uptime it counts its ticks, still to the timeout" \
  "$(wr XDG_RUNTIME_DIR="$work/wr-never" FLEET_RUNTIME_WAIT=1 FLEET_RUNTIME_TICK=0.1 FLEET_UPTIME="$work/no-uptime" | sed 's/.*|//')" "10x0.1"
rm -rf -- "${work:?}/wr-own" "${work:?}/wr-late" "${work:?}/wr-link" "${work:?}/wr-late-link"

echo "fleet subcommand flags"
# Table-driven test (#554, #567): every mutating subcommand (and launch.sh)
# refuses --help/-h (exit 0, prints usage) and unknown flags (exit 2, names flag)
# with zero side effects under a scratch HOME/XDG.
scratch=$(mktemp -d)
mkdir -p "$scratch/home" "$scratch/xdg-cfg" "$scratch/xdg-state" "$scratch/xdg-data" "$scratch/xdg-run" \
  "$scratch/state" "$scratch/hooks" "$scratch/units" "$scratch/bin" "$scratch/klepsydra" \
  "$scratch/kstate" "$scratch/briefing" "$scratch/gemini" "$scratch/api"
scratch_sock="fleet-flagtest-$$"
snap_scratch() {
  find "$scratch" -mindepth 1 -printf '%P %y %s\n' 2>/dev/null | LC_ALL=C sort
  tmux -L "$scratch_sock" list-sessions 2>/dev/null || true
}
run_scratch() {
  env -i PATH="$work/guard:$PATH" HOME="$scratch/home" \
    TMUX_TMPDIR="$TMUX_TMPDIR" \
    XDG_CONFIG_HOME="$scratch/xdg-cfg" XDG_STATE_HOME="$scratch/xdg-state" \
    XDG_DATA_HOME="$scratch/xdg-data" XDG_RUNTIME_DIR="$scratch/xdg-run" \
    FLEET_STATE="$scratch/state" FLEET_HOOK_DIR="$scratch/hooks" \
    FLEET_UNIT_DIR="$scratch/units" FLEET_BIN="$scratch/bin" \
    KLEPSYDRA_DIR="$scratch/klepsydra" KLEPSYDRA_STATE="$scratch/kstate" \
    FLEET_BRIEFING="$scratch/briefing" FLEET_LOG="$scratch/state/log/fleet.log" \
    FLEET_SOCK="$scratch_sock" FLEET_SYSTEMCTL="$work/guard/systemctl" \
    FLEET_LIVE_CONF=0 FLEET_HEADLESS_CONFIG="$scratch/api" \
    GEMINI_CONFIG_DIR="$scratch/gemini" \
    "$@"
}
# Each entry: "label|cmd..." (cmd relative to $here, or "fleet ...")
FLAG_CASES=(
  "install|$here/fleet install"
  "cutover|$here/fleet cutover"
  "done|$here/fleet done"
  "done-2arg|$here/fleet done wrk"
  "send|$here/fleet send"
  "send-pane|$here/fleet send %1"
  "send-task|$here/fleet send --task"
  "send-task-pane|$here/fleet send --task %1"
  "close|$here/fleet close"
  "delegate|$here/fleet delegate"
  "delegate-msg|$here/fleet delegate msg"
  "delegate-msg-id|$here/fleet delegate msg 0101-010101-abcd"
  "delegate-read|$here/fleet delegate read"
  "delegate-stop|$here/fleet delegate stop"
  "delegate-ls|$here/fleet delegate ls"
  "recover|$here/fleet recover"
  "launch|$here/launch.sh"
  "pause|$here/fleet pause"
  "pause-2arg|$here/fleet pause wrk"
  "unpause|$here/fleet unpause"
  "brief|$here/fleet brief"
  "brief-refresh|$here/fleet brief --refresh"
  "inbox-ack|$here/fleet inbox ack"
  "inbox-deliver|$here/fleet inbox deliver"
  "voices|$here/fleet voices"
  "voices-mode|$here/fleet voices heph"
  "headless|$here/fleet headless"
  "headless-status|$here/fleet headless --status"
  "doctor|$here/fleet doctor"
  "doctor-prune|$here/fleet doctor --prune"
  "accounts|$here/fleet accounts"
  "accounts-json|$here/fleet accounts --json"
  "accounts-sync|$here/fleet accounts sync"
  "accounts-sync-dir|$here/fleet accounts sync $scratch/flagcase-dir"
  "accounts-sync-headless|$here/fleet accounts sync --headless"
  "delegate-opt|$here/fleet delegate --kind research"
  "headless-pos|$here/fleet headless flagjob -"
  "prs|$here/fleet prs"
  "prs-json|$here/fleet prs --json"
  "pr-wait|$here/fleet pr-wait"
  "shots|$here/fleet shots"
  "tidy|$here/fleet tidy"
  "tidy-held|$here/fleet tidy held"
  "tidy-undo|$here/fleet tidy undo"
  "close-why|$here/fleet close --why wrk"
  "log|$here/fleet log"
  "inbox-list|$here/fleet inbox list"
  "keepalive|$here/fleet keepalive"
  "keepalive-on|$here/fleet keepalive on"
  "keepalive-off|$here/fleet keepalive off"
)
before_snap=$(snap_scratch)
guard_before=0
[[ -f $work/guard.calls ]] && guard_before=$(wc -l <"$work/guard.calls")
for entry in "${FLAG_CASES[@]}"; do
  label=${entry%%|*} cmd_str=${entry#*|}
  read -ra cmd_args <<<"$cmd_str"
  out=$(run_scratch bash "${cmd_args[@]}" --help </dev/null 2>"$work/flag.err"); rc=$?
  after_snap=$(snap_scratch)
  check "#554/#567 $label --help exits 0 with usage and no side effects" \
    "$rc|$([[ -n $out ]] && echo has_out || echo no_out)|$([[ $before_snap == "$after_snap" ]] && echo clean || echo dirty)" \
    "0|has_out|clean"
  out=$(run_scratch bash "${cmd_args[@]}" --bogus </dev/null 2>"$work/flag.err"); rc=$?
  err_txt=$(cat "$work/flag.err")
  after_snap=$(snap_scratch)
  check "#554/#567 $label --bogus exits 2, names --bogus, and has no side effects" \
    "$rc|$(grep -qF -- '--bogus' <<<"$err_txt" && echo named || echo unnamed)|$([[ $before_snap == "$after_snap" ]] && echo clean || echo dirty)" \
    "2|named|clean"
done
flag_dirs=0
for flag_dir in ./--help ./--bogus; do if [[ -e $flag_dir ]]; then flag_dirs=$((flag_dirs + 1)); fi; done
check "#554 a flag after accounts sync's DIR is never synced as a folder" "$flag_dirs" "0"
# Leading-dash report/message arguments are refused (except lone - for stdin).
DASH_CASES=(
  "done-dash|$here/fleet done -foo"
  "done-2arg-dash|$here/fleet done wrk -foo"
  "send-dash|$here/fleet send %1 -foo"
  "send-task-dash|$here/fleet send --task %1 -foo"
  "delegate-msg-dash|$here/fleet delegate msg 0101-010101-abcd -foo"
)
for entry in "${DASH_CASES[@]}"; do
  label=${entry%%|*} cmd_str=${entry#*|}
  read -ra cmd_args <<<"$cmd_str"
  run_scratch bash "${cmd_args[@]}" </dev/null >/dev/null 2>"$work/flag.err"; rc=$?
  after_snap=$(snap_scratch)
  check "#567 $label refuses leading-dash arg with exit 2, names it, and has no side effects" \
    "$rc|$(grep -qF -- 'unknown option: -foo' "$work/flag.err" && echo named || echo unnamed)|$([[ $before_snap == "$after_snap" ]] && echo clean || echo dirty)" \
    "2|named|clean"
done
guard_after=0
[[ -f $work/guard.calls ]] && guard_after=$(wc -l <"$work/guard.calls")
check "#554/#567 no systemctl call escaped during flag checks" "$guard_after" "$guard_before"
# Lone - still reads stdin rather than being refused as a flag.
run_scratch bash "$here/fleet" "done" - <<<"ok" >/dev/null 2>"$work/flag.err"; rc=$?
check "#567 done - reads stdin (not refused as unknown option), then wants a fleet pane" \
  "$rc|$(grep -cF 'unknown option' "$work/flag.err")|$(grep -cF 'not in a fleet pane' "$work/flag.err")" "2|0|1"
rm -rf -- "${scratch:?}"

echo "the suite's own isolation"
check "#265 review: no case reached a systemctl it did not stub" "$(cat "$work/guard.calls" 2>/dev/null)" ""
# Every shard ends here, so a group that leaves a mark behind fails in its own
# shard, not only when a later group reads it as an expired login in one run.
check "no case left a login-expired mark behind" \
  "$(find "$FLEET_STATE/login-expired" -type f 2>/dev/null | wc -l)" "0"
check_keryx_isolation

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
