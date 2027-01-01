#!/usr/bin/env bash
# install.sh [--dry-run] [--hooks] [--force] [--no-cutover]: install the fleet from this checkout
# (with --hooks, only the copies in ~/.claude, which the gauge alone needs; --force
# installs from a git worktree). Each script is
# linked into the state folder (so a pull updates the fleet), the `fleet`
# command into ~/.local/bin, the hooks, status line, launcher and cast copied
# into ~/.claude (FLEET_HOOK_DIR), the headless folder given ~/.claude's rules
# (accounts-sync.sh --headless), and the fleet's services into
# ~/.config/systemd/user as enabled user units, which come back after a
# restart. A copy a link replaces is kept in archive/fleet-scripts-<date>/.
# The orchestrator's state file, HEPH.md until #451, moves to ORCHESTRATOR.md here
# and nowhere else (orch_file_move); HEPH.md stays as a link to it.
# When the resume service is running, ends with `fleet cutover`, so the
# services run the new scripts (--no-cutover leaves that to you).
set -u
FLEET_TARGET=fleet::install
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
usage="usage: fleet install [--dry-run] [--hooks] [--force] [--no-cutover]"
dry=0 force=0 hooks_only=0 cut=1
for a in "$@"; do
  case $a in
    --dry-run) dry=1 ;;
    --force) force=1 ;;
    --hooks) hooks_only=1 ;;
    --no-cutover) cut=0 ;;
    -h | --help) echo "$usage"; exit 0 ;;
    *) fleet_unknown_opt "$a" "$usage" ;;
  esac
done
if (( !force )) && [[ $(git -C "$here" rev-parse --path-format=absolute --git-dir 2>/dev/null) != "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" ]]; then
  err "this checkout is a git worktree; links into it break when it is removed. Install from the main checkout, or pass --force."
  exit 2
fi
do_() { if (( dry )); then printf 'would: %s\n' "$*"; else "$@"; fi; }
# A dry run writes nothing, its log included: its events go to stderr only.
ilog() { if (( dry )); then printf '%s %s %s\n' "$(date '+%F %T')" "$1" "${*:2}" >&2; else flog "$@"; fi; }
SCRIPTS=(launch.sh delegate.sh headless.sh engines.sh fresh-now.sh resume-at-reset.sh watch-panes.sh tmux-watch.sh keepalive.sh memfrag-log.sh relaunch-fresh.sh done.sh close.sh send.sh inbox.sh voices.sh brief.sh doctor.sh cutover.sh accounts-sync.sh recover.sh stop.sh stopped.sh stopped.py pause.sh registry-event.sh sync-briefing.sh push-guard.sh ci_gate.py ci_watch.py prune_shots.py whatsnew.py schedule.py rotate.sh handoff.sh handoff.py orch_guard.py route.sh watch-loop.sh tidy.py worker-settings.json brief-tail.md)
# Scripts the checkout no longer has: their links in the state folder go.
RETIRED=(agora.py digest.py)
UNITS=$FLEET_UNIT_DIR
BIN=${FLEET_BIN:-$HOME/.local/bin}
archive=$FLEET_STATE/archive/fleet-scripts-$(date +%Y%m%d)

# The hooks, status line, launcher and cast are copies, not links: each is
# swapped in by a rename in its own folder, only once written whole, so a
# session never reads one half written. A copy that differs is archived
# first, under the time and this run's pid, so a later install keeps the first.
root=${here%/fleet} failed=0 stamp=$(date +%H%M%S).$$
for c in "${HOOK_COPIES[@]}"; do
  src=$root/${c%% *} name=${c#* }
  dest=$FLEET_HOOK_DIR/$name tmp=$FLEET_HOOK_DIR/$name.new.$$
  if [[ ! -f $src ]]; then
    ilog ERROR "a copy's source is missing from this checkout; not installed" event=fleet.install.copy_failed file="$dest" from="$src"; failed=1; continue
  fi
  if [[ -e $dest && ! -f $dest ]]; then
    ilog ERROR "a copy's place is not a file; left alone" event=fleet.install.copy_failed file="$dest"; failed=1; continue
  fi
  cmp -s -- "$src" "$dest" && continue
  mode=644; [[ $src == *.sh ]] && mode=755
  if (( dry )); then
    printf 'would: install %s to %s\n' "$src" "$dest"; continue
  fi
  if mkdir -p -- "${dest%/*}" &&
     { [[ ! -e $dest ]] || { mkdir -p -- "$archive/claude" && cp -p -- "$dest" "$archive/claude/${name//\//_}.$stamp"; }; } &&
     install -m "$mode" -- "$src" "$tmp" && mv -f -- "$tmp" "$dest"; then
    ilog INFO "installed a copy" event=fleet.install.copied file="$dest" from="$src"
  else
    rm -f -- "${FLEET_HOOK_DIR:?}/${name:?}.new.$$"
    ilog ERROR "a copy was not installed; the old one stays" event=fleet.install.copy_failed file="$dest" from="$src"
    failed=1
  fi
done

# Antigravity (AGY) discovers lifecycle hooks in ~/.gemini/config/hooks.json.
gemini_config=${GEMINI_CONFIG_DIR:-${HOME:-}/.gemini/config}
if [[ -d ${gemini_config%/*} || -d $gemini_config ]]; then
  agy_src=$root/hooks/klepsydra-agy.json
  agy_dest=$gemini_config/hooks.json
  if [[ -f $agy_src ]]; then
    if (( dry )); then
      printf 'would: configure agy hooks in %s\n' "$agy_dest"
    else
      if mkdir -p "$gemini_config"; then
        if [[ -f $agy_dest ]]; then
          merged=$(jq -s '.[0] + .[1]' "$agy_dest" "$agy_src" 2>/dev/null) &&
            printf '%s\n' "$merged" >"$agy_dest.tmp.$$" &&
            mv -f "$agy_dest.tmp.$$" "$agy_dest" &&
            ilog INFO "updated agy hooks" event=fleet.install.hooks_installed file="$agy_dest" || failed=1
        else
          cp -p "$agy_src" "$agy_dest" && ilog INFO "installed agy hooks" event=fleet.install.hooks_installed file="$agy_dest" || failed=1
        fi
      else
        failed=1
      fi
    fi
  fi
fi

# Copilot CLI reads personal hooks from ~/.copilot/hooks/*.json ($COPILOT_HOME;
# FLEET_COPILOT_HOOKS names that folder): its preToolUse runs the review cap's
# gate and the guards. No Copilot folder, no hook.
cop_hooks=${FLEET_COPILOT_HOOKS:-${COPILOT_HOME:-${HOME:-}/.copilot}/hooks}
if [[ -d ${cop_hooks%/*} ]]; then
  cop_src=$root/hooks/klepsydra-copilot.json cop_dest=$cop_hooks/klepsydra-review-cap.json
  if (( dry )); then
    printf 'would: configure Copilot hooks in %s\n' "$cop_dest"
  elif ! cmp -s -- "$cop_src" "$cop_dest"; then
    if mkdir -p -- "${cop_dest%/*}" && cp -- "$cop_src" "$cop_dest.tmp.$$" && mv -f -- "$cop_dest.tmp.$$" "$cop_dest"; then
      ilog INFO "installed Copilot hooks" event=fleet.install.hooks_installed file="$cop_dest"
    else
      failed=1
    fi
  fi
fi

# The headless folder keeps ~/.claude's rules (#1255). One it cannot mend holds up nothing here:
# fleet doctor names it until it is mended.
if (( dry )); then
  bash "$here/accounts-sync.sh" --headless --check | sed -n '/ cannot be compared: /s/^differs: /cannot mend: /p; s/^differs: /would mend: /p'
elif ! bash "$here/accounts-sync.sh" --headless; then
  ilog WARN "the headless config folder is not in step with ~/.claude" event=fleet.install.headless_not_synced folder="$FLEET_HEADLESS_CONFIG"
fi

# A running fleet server read its conf when it started, so it never sees a new
# hook: tmux-conf.sh has it read the installed conf now. Off in the
# suite, which tests the script itself (FLEET_LIVE_CONF=0).
if (( !dry )) && [[ ${FLEET_LIVE_CONF:-1} == 1 ]]; then
  bash "$here/tmux-conf.sh" "$FLEET_HOOK_DIR" || failed=1
fi
if (( hooks_only )); then
  (( failed )) && exit 1
  (( dry )) || echo "hooks installed from $root into $FLEET_HOOK_DIR"
  exit 0
fi

# A hook entry in ~/.claude's settings, once this checkout's copy of its script
# is the one installed: the first older entry for that script in EVENT's list
# is replaced by ENTRY where it stands (any other is dropped), so a second
# install finds nothing to change; with none, ENTRY goes last. The file is
# rewritten whole (a temp file renamed) at the
# path it resolves to, with its own mode, so a symlink stays a link and 0600
# stays 0600; `fleet accounts sync` carries it to the second folder.
register_hook() { # NAME SCRIPT EVENT ENTRY WHICH settings.json (WHICH: a jq regex on the entry's command)
  local name=$1 script=$2 event=$3 entry=$4 which=$5 cfg=$6 real want tmp
  [[ -f $cfg ]] || { ilog INFO "no Claude Code settings; the $name hook is not registered" event=fleet.install.hook_skipped file="$cfg"; return 0; }
  # A dry run installed no copy: it says what a real run would register.
  if (( !dry )) && ! cmp -s -- "$root/hooks/$script" "$FLEET_HOOK_DIR/$script"; then
    ilog ERROR "the $name script's copy is not this checkout's; its hook is not registered" event=fleet.install.hook_not_registered file="$FLEET_HOOK_DIR/$script"
    return 1
  fi
  want=$(jq --arg ev "$event" --argjson e "$entry" --arg re "$which" '
    def ours: (.command // "") | strings | test($re);
    def has_ours: any(.hooks[]?; ours);
    (.hooks[$ev] // []) as $l
    | ([$l | to_entries[] | select(.value | has_ours) | .key] | first) as $at
    | .hooks[$ev] = if $at == null then $l + [$e] else [$l | to_entries[]
        | if (.value | has_ours) | not then .value
          else (if .key == $at then $e else empty end),
               (.value | .hooks |= map(select(ours | not)) | select(.hooks | length > 0)) end] end' "$cfg") ||
    { ilog ERROR "settings did not parse; the $name hook is not registered" event=fleet.install.hook_not_registered file="$cfg"; return 1; }
  [[ -n $want ]] || { ilog ERROR "settings are empty; the $name hook is not registered" event=fleet.install.hook_not_registered file="$cfg"; return 1; }
  [[ $want == "$(jq . "$cfg")" ]] && return 0
  if (( dry )); then printf 'would: register the %s hook in %s\n' "$name" "$cfg"; return 0; fi
  if ! real=$(readlink -f -- "$cfg") || ! tmp=$(mktemp -- "$real.XXXXXX"); then
    ilog ERROR "the $name hook was not registered" event=fleet.install.hook_not_registered file="$cfg"; return 1
  fi
  if chmod --reference="$real" -- "$tmp" && printf '%s\n' "$want" >"$tmp" && mv -f -- "$tmp" "$real"; then
    ilog INFO "registered the $name hook" event=fleet.install.hook_registered file="$real"
  else
    rm -f -- "${tmp:?}"
    ilog ERROR "the $name hook was not registered; the settings stay as they were" event=fleet.install.hook_not_registered file="$real"
    return 1
  fi
}
# The orchestrator's hook: CronCreate refused in his session, his subagents
# kept to reviews and lookups (#781), a compaction there turned into a rotation,
# and his session crons recorded at each stop for his successor. It acts on his
# session alone. Its Bash entry has a word of its own (--git), so each entry finds
# its older self, and an `if`, so a call that runs no git starts no process.
ORCH_RE='klepsydra-orchestrator\.sh'
ORCH_TOOL_HOOK='{"matcher": "CronCreate|Agent|Edit|Write|MultiEdit|NotebookEdit", "hooks": [{"type": "command", "command": "~/.claude/klepsydra-orchestrator.sh", "timeout": 10}]}'
ORCH_HOOK='{"hooks": [{"type": "command", "command": "~/.claude/klepsydra-orchestrator.sh", "timeout": 10}]}'
register_hook orchestrator klepsydra-orchestrator.sh PreToolUse "$ORCH_TOOL_HOOK" "$ORCH_RE\$" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
ORCH_GIT_HOOK='{"matcher": "Bash", "hooks": [{"type": "command", "if": "Bash(git *)", "command": "~/.claude/klepsydra-orchestrator.sh --git", "timeout": 10}]}'
register_hook orchestrator klepsydra-orchestrator.sh PreToolUse "$ORCH_GIT_HOOK" "$ORCH_RE --git\$" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
register_hook orchestrator klepsydra-orchestrator.sh SubagentStart "$ORCH_HOOK" "$ORCH_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
register_hook orchestrator klepsydra-orchestrator.sh PreCompact "$ORCH_HOOK" "$ORCH_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
register_hook orchestrator klepsydra-orchestrator.sh Stop "$ORCH_HOOK" "$ORCH_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
# The handoff state given to each new orchestrator session: a new one, after /clear, after a compaction.
ORCH_START_HOOK='{"matcher": "startup|clear|compact", "hooks": [{"type": "command", "command": "~/.claude/klepsydra-orchestrator.sh", "timeout": 10}]}'
register_hook orchestrator klepsydra-orchestrator.sh SessionStart "$ORCH_START_HOOK" "$ORCH_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
# The agent card (#1011): the command forms the guard passes, given to each new session and helper.
CARD_RE='agent-card\.sh'  # (a card's hook set up by hand before this one is replaced too)
CARD_CMD='{"type": "command", "command": "~/.claude/klepsydra-agent-card.sh", "timeout": 10}'
register_hook agent-card klepsydra-agent-card.sh SessionStart "{\"matcher\": \"startup|clear|compact\", \"hooks\": [$CARD_CMD]}" "$CARD_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
register_hook agent-card klepsydra-agent-card.sh SubagentStart "{\"hooks\": [$CARD_CMD]}" "$CARD_RE" "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
# The browser hook: README's entry, whose `|| true`
# keeps every browser call going whatever the script does.
BROWSER_HOOK='{"matcher": "mcp__.*playwright.*__browser_.*", "hooks": [{"type": "command", "command": "~/.claude/klepsydra-browser.sh --pre-tool || true", "timeout": 10}]}'
register_hook browser klepsydra-browser.sh PreToolUse "$BROWSER_HOOK" 'klepsydra-browser\.sh --pre-tool' "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1
# And at the end of a turn: a session that leaves its window open is sent back once (#1273).
BROWSER_STOP_HOOK='{"hooks": [{"type": "command", "command": "~/.claude/klepsydra-browser.sh --stop || true", "timeout": 10}]}'
register_hook browser klepsydra-browser.sh Stop "$BROWSER_STOP_HOOK" 'klepsydra-browser\.sh --stop' "$FLEET_DEFAULT_CONFIG/settings.json" || failed=1

do_ mkdir -p -- "$FLEET_STATE" "$UNITS" "$BIN"
for f in "${SCRIPTS[@]}"; do
  [[ -e $here/$f ]] || continue
  dest=$FLEET_STATE/$f
  if [[ -e $dest && ! -L $dest ]]; then
    do_ mkdir -p -- "$archive"
    do_ mv -- "$dest" "$archive/$f"
  fi
  do_ ln -sfn -- "$here/$f" "$dest"
done
# Only a link: a file there is someone's own, and stays.
for f in "${RETIRED[@]}"; do
  [[ -L $FLEET_STATE/$f ]] || continue
  do_ rm -f -- "${FLEET_STATE:?}/${f:?}"
  ilog INFO "a retired script's link removed" event=fleet.install.retired_link_removed link="$FLEET_STATE/$f"
done
do_ ln -sfn -- "$here/fleet" "$BIN/fleet"


# The PATH the services run with: this shell's, without what belongs to one session.
service_path=$(services_path "$PATH")
# A unit already as written is left alone, and one that changed is rewritten in
# place (never a temp file and mv), so its birth says when it was first written:
# doctor dates the slices by it, and a test holds it.
unit() { # NAME BODY
  if (( dry )); then printf 'would write %s/%s\n' "$UNITS" "$1"
  elif [[ ! -f $UNITS/$1 || "$(<"$UNITS/$1")" != "$2" ]]; then printf '%s\n' "$2" >"$UNITS/$1"; fi
}
unit fleet-resume-at-reset.service "[Unit]
Description=klepsydra fleet: resume panes stopped on a usage limit

[Service]
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_HEADLESS_CONFIG=$FLEET_HEADLESS_CONFIG\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/bash $FLEET_STATE/resume-at-reset.sh
Restart=always
RestartSec=30

[Install]
WantedBy=default.target"
unit fleet-memfrag-log.service "[Unit]
Description=klepsydra fleet: log WSL memory fragmentation

[Service]
Type=oneshot
ExecStart=/usr/bin/bash $FLEET_STATE/memfrag-log.sh"
unit fleet-memfrag-log.timer "[Unit]
Description=klepsydra fleet: log WSL memory fragmentation every 30 min

[Timer]
OnCalendar=*:0/30
Persistent=true

[Install]
WantedBy=timers.target"
# The second config folder follows ~/.claude: on every change to its settings
# or plugin lists (systemd.path PathChanged), and hourly for .claude.json's
# shared keys, which change too often to watch. The headless folder's rules follow in the same
# run (#1255). One command, as systemd skips a second ExecStart when the first fails.
unit fleet-accounts-sync.service "[Unit]
Description=klepsydra fleet: keep the second and the headless Claude Code config folder like ~/.claude

[Service]
Type=oneshot
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_HEADLESS_CONFIG=$FLEET_HEADLESS_CONFIG\"
ExecStart=/usr/bin/bash -c 'if bash $FLEET_STATE/accounts-sync.sh; then bash $FLEET_STATE/accounts-sync.sh --headless; else bash $FLEET_STATE/accounts-sync.sh --headless; exit 1; fi'"
# Each second folder's remote-settings.json too: what its login's organization sends
# decides whether the folder needs the guard's own hook (#988).
sync_watch=""
for d in $FLEET_ACCOUNTS; do [[ $d == "$FLEET_DEFAULT_CONFIG" ]] || sync_watch+="PathChanged=$d/remote-settings.json"$'\n'; done
unit fleet-accounts-sync.path "[Unit]
Description=klepsydra fleet: sync the second config folder when ~/.claude's settings change

[Path]
PathChanged=$HOME/.claude/settings.json
PathChanged=$HOME/.claude/plugins/installed_plugins.json
PathChanged=$HOME/.claude/plugins/known_marketplaces.json
${sync_watch}Unit=fleet-accounts-sync.service

[Install]
WantedBy=default.target"
unit fleet-accounts-sync.timer "[Unit]
Description=klepsydra fleet: sync the second config folder hourly

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target"
# AJ's briefing repo, committed and pushed when it changed.
unit fleet-sync-briefing.service "[Unit]
Description=klepsydra fleet: commit and push the fleet-briefing repo

[Service]
Type=oneshot
TimeoutStartSec=480
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_BRIEFING_DRIVE=gdrive:fleet-briefing\"
ExecStart=/usr/bin/bash $FLEET_STATE/sync-briefing.sh"
unit fleet-sync-briefing.timer "[Unit]
Description=klepsydra fleet: sync the fleet-briefing repo every 5 min

[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target"
engine_folders="" # where this install put the engines' hooks, for the timed doctor
for v in GEMINI_CONFIG_DIR COPILOT_HOME FLEET_COPILOT_HOOKS; do
  [[ -z ${!v:-} ]] || engine_folders+=" \"$v=${!v}\""
done
# Fleet health on the wall: doctor every 5 min into the data folder. Exit 1 is
# a failing check, which the wall shows, not a failed run.
unit fleet-doctor.service "[Unit]
Description=klepsydra fleet: fleet doctor for the wall's Fleet health

[Service]
Type=oneshot
TimeoutStartSec=120
SuccessExitStatus=1
# What it prints is in the report; the journal would keep a Remote Control link each run.
StandardOutput=null
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_HEADLESS_CONFIG=$FLEET_HEADLESS_CONFIG\"$engine_folders${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/bash $FLEET_STATE/doctor.sh --json \"$KLEPSYDRA_DIR/fleet-health.json\""
unit fleet-doctor.timer "[Unit]
Description=klepsydra fleet: fleet doctor every 5 min

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target"
# The tmux server watchdog: fleet recover once a crash ends the server.
unit fleet-tmux-watch.service "[Unit]
Description=klepsydra fleet: fleet recover when the fleet's tmux server crashes

[Service]
Type=oneshot
# A recover staggers its launches a minute apart, so a fleet takes a while.
TimeoutStartSec=3600
Environment=\"PATH=$service_path\" \"HOME=$HOME\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/bash $FLEET_STATE/tmux-watch.sh"
unit fleet-tmux-watch.timer "[Unit]
Description=klepsydra fleet: check the fleet's tmux server every minute

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=1s

[Install]
WantedBy=timers.target"
# The keepalive: every 10 min, off the minutes the other timers take, a
# model-free check that nudges the orchestrator while room and work sit idle.
unit fleet-keepalive.service "[Unit]
Description=klepsydra fleet: keep the fleet working while any engine has room

[Service]
Type=oneshot
# A recover staggers its launches a minute apart, so a fleet takes a while.
TimeoutStartSec=3600
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_BRIEFING=$FLEET_BRIEFING\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/bash $FLEET_STATE/keepalive.sh"
unit fleet-keepalive.timer "[Unit]
Description=klepsydra fleet: fleet keepalive every 10 min

[Timer]
OnCalendar=*:02/10
Persistent=true

[Install]
WantedBy=timers.target"
# The orchestrator's schedule: each minute, the jobs due go to whichever
# pane orchestrator.pane names, so no job lives in (and dies with) a session.
unit fleet-schedule.service "[Unit]
Description=klepsydra fleet: send the orchestrator's scheduled jobs

[Service]
Type=oneshot
TimeoutStartSec=600
Environment=\"PATH=$service_path\" \"HOME=$HOME\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/python3 -I $FLEET_STATE/schedule.py tick"
unit fleet-schedule.timer "[Unit]
Description=klepsydra fleet: fleet schedule every minute

[Timer]
OnCalendar=*:*:05
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target"
# The cleanup's report, once a day and never a removal; doctor reads what it saved.
# Exit 1 is a part it could not look at, which doctor says, not a failed run.
unit fleet-tidy.service "[Unit]
Description=klepsydra fleet: save what fleet tidy would clean up, and move nothing

[Service]
Type=oneshot
TimeoutStartSec=1800
SuccessExitStatus=1
# It quotes the private briefing; the saved copy is in $FLEET_STATE/tidy.
StandardOutput=null
Nice=10
IOSchedulingClass=idle
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"FLEET_STATE=$FLEET_STATE\" \"FLEET_BRIEFING=$FLEET_BRIEFING\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/python3 -I $FLEET_STATE/tidy.py report --save"
unit fleet-tidy.timer "[Unit]
Description=klepsydra fleet: fleet tidy report --save every day

[Timer]
OnCalendar=*-*-* 05:45
Persistent=true

[Install]
WantedBy=timers.target"
# The pane watcher: it wakes whoever orchestrator.pane names by fleet send
# and keeps watching, so neither a wake nor a handover ends it.
unit fleet-watch.service "[Unit]
Description=klepsydra fleet: watch the agents' panes and wake the orchestrator

[Service]
Environment=\"PATH=$service_path\" \"HOME=$HOME\"${WSL_DISTRO_NAME:+ \"WSL_DISTRO_NAME=$WSL_DISTRO_NAME\"}
ExecStart=/usr/bin/bash $FLEET_STATE/watch-loop.sh
Restart=always
RestartSec=10

[Install]
WantedBy=default.target"
# The CI watch, with the ci-audit report script from techne's main checkout.
unit fleet-ci-watch.service "[Unit]
Description=klepsydra fleet: watch the sisters' CI for red runs

[Service]
Environment=\"PATH=$service_path\" \"HOME=$HOME\" \"TECHNE_CI_REPORT=${TECHNE_CI_REPORT:-$HOME/ajsoftworks/techne/plugins/techne/skills/ci-audit/scripts/report.sh}\" \"CI_SWEEP_HOUR=${CI_SWEEP_HOUR:-99}\" \"FLEET_BRIEFING=$FLEET_BRIEFING\"
ExecStart=/usr/bin/python3 -I $FLEET_STATE/ci_watch.py
Restart=always
RestartSec=60

[Install]
WantedBy=default.target"
mem_watch=$HOME/.local/state/wsl-mem-watch/watch.sh
if [[ -r $mem_watch ]]; then
  unit wsl-mem-watch.service "[Unit]
Description=WSL memory watch

[Service]
Environment=\"PATH=$service_path\" \"HOME=$HOME\"
ExecStart=/usr/bin/bash $mem_watch
Restart=always
RestartSec=30

[Install]
WantedBy=default.target"
fi
# The fleet's memory slices, sized from this machine now; the reload below
# hands new caps to a slice already running. A scope finds its slice by name, so
# neither is enabled.
if caps=$(fleet_slice_caps); then
  read -r all workers margin <<<"$caps"
  unit "$FLEET_SLICE" "$(fleet_slice_unit "klepsydra fleet: every fleet scope's memory together, the orchestrator's included" "$all")"
  unit "$FLEET_WORKER_SLICE" "$(fleet_slice_unit "klepsydra fleet: the workers' memory, leaving the orchestrator its peak" "$workers")"
  ilog INFO "memory slices sized" event=fleet.install.slices_sized fleet_mb="$all" workers_mb="$workers" orchestrator_mb="$((all - workers))" margin_mb="$margin"
else
  ilog ERROR "memory slices not sized: no MemTotal in /proc/meminfo, no orchestrator reading and no MEM_MAX size, or the orchestrator's peak leaves the workers nothing or all" event=fleet.install.slices_not_sized mem_max="${MEM_MAX:-5G}"
  failed=1
fi
# Enabling and starting is the cut-over's: a transient unit of the same name
# (systemd-run) makes enable fail until it is stopped (fleet cutover).
if (( ! dry )) && command -v "${FLEET_SYSTEMCTL:-systemctl}" >/dev/null; then
  "${FLEET_SYSTEMCTL:-systemctl}" --user daemon-reload
fi
# A server started before t() dropped them holds what it hands every new pane: one
# trace and run id, and the names of the agent whose shell started it (docs/faces.md).
if (( ! dry )) && t has-session 2>/dev/null; then
  for name in TRACEPARENT FLEET_RUN_ID CLAUDECODE KLEPSYDRA_AGENT KLEPSYDRA_SESSION KLEPSYDRA_SUCCEEDS KLEPSYDRA_HEADLESS KERYX_VOICE; do
    t set-environment -gu "$name" 2>/dev/null
  done
fi
# The push gate in every repo under FLEET_DIR, pointing at this install.
if (( ! dry )) && ! python3 -I "$here/ci_gate.py" ensure "${FLEET_DIR:-$HOME/ajsoftworks}"; then
  ilog WARN "the CI gate's pre-push hook is not on in every repo; fleet ci-gate doctor lists where" event=fleet.install.ci_gate_incomplete
fi
# The orchestrator's state file under its new name, before the cut-over: the services still
# running read it through the link. Two files are its owner's to settle, so they stop nothing here.
orch_was=$(orch_file_state)
if (( dry )); then
  case $orch_was in
    unmoved) printf 'would: move %s to %s and leave a link to it\n' "$ORCH_FILE_OLD" "$ORCH_FILE" ;;
    unlinked) printf 'would: link %s to %s\n' "$ORCH_FILE_OLD" "$ORCH_FILE" ;;
    both | odd | gone) printf 'would leave as it is: %s\n' "$(orch_file_said "$orch_was")" ;;
  esac
elif orch_why=$(orch_file_move 2>&1); then
  [[ $orch_was != @(unmoved|unlinked) ]] || flog INFO "the orchestrator's state file has its new name, and the old one is a link to it" event=fleet.install.state_file_moved file="$ORCH_FILE" link="$ORCH_FILE_OLD" was="$orch_was"
else
  orch_now=$(orch_file_state)
  flog ERROR "the orchestrator's state file is not one file with a link to it; left as it is" event=fleet.install.state_file_left state="$orch_now" file="$ORCH_FILE" old="$ORCH_FILE_OLD" why="$orch_why"
  err "$(orch_file_said "$orch_now")${orch_why:+ ($orch_why)}"
fi
(( dry )) || flog INFO "fleet installed" event=fleet.install.installed from="$here" state="$FLEET_STATE" archive="$archive"
# The commit now in place, for the wall's What's new (#950). A failed install records nothing.
if (( ! dry && ! failed )) && ! python3 -I "$here/whatsnew.py" installed; then
  ilog WARN "the install is not recorded, so What's new on the wall stays as it was; its log is log/whatsnew.log" event=fleet.install.not_recorded
fi
(( failed )) && exit 1
(( dry )) && exit 0
# A running service keeps the code it read at its start: an install
# onto a live fleet cuts over at once, so the new scripts are the ones running.
sc=${FLEET_SYSTEMCTL:-systemctl}
if (( cut )) && command -v "$sc" >/dev/null && "$sc" --user is-active --quiet fleet-resume-at-reset.service 2>/dev/null; then
  flog INFO "install cuts the running fleet over to the new scripts" event=fleet.install.cutover_started from="$here"
  if bash "$here/cutover.sh"; then
    echo "installed from $here and cut over: the services run the new scripts"
  else
    flog ERROR "install: the cut-over failed; the services may still run the old scripts" event=fleet.install.cutover_failed from="$here"
    err "installed, but the cut-over failed: run fleet cutover and read its log"
    exit 1
  fi
else
  echo "installed from $here; run fleet cutover to start the services on it"
fi
exit 0
