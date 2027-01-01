#!/usr/bin/env bash
# Claude Code hook for the klepsydra fleet strip. Keeps one JSON file per
# session in <KLEPSYDRA_DIR>/fleet: its state, where it works, and what it was
# last asked and last said. Registered with "async": true on the events listed
# in README.md, so Claude Code never waits for it. As a hook it prints nothing
# and always exits 0; run as `klepsydra-fleet.sh queue ...` or `needs ...` it
# is a command (queue_cmd below).

set -uo pipefail

# --- klepsydra dir: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-browser.sh and statusline/klepsydra-statusline.sh ---
# The overlay's app-local-data dir, named for the bundle identifier in
# src-tauri/tauri.conf.json. Not the install dir: the uninstaller's "delete app
# data" reaches only this one, and a per-machine install cannot be written to.
# Under WSL the overlay is a Windows app, so the hook writes across to it. On
# Linux, Tauri honours XDG_DATA_HOME only when it is absolute, and so must we,
# or the readings land under whatever directory Claude Code is running in.
if [[ -z "${KLEPSYDRA_DIR:-}" ]]; then
  osrelease=""
  { read -r osrelease </proc/sys/kernel/osrelease; } 2>/dev/null  # builtin: no process per run
  if [[ "$osrelease" == *[Mm]icrosoft* ]]; then
    if [[ -n "${USER:-}" ]]; then
      KLEPSYDRA_DIR="/mnt/c/Users/$USER/AppData/Local/dev.ajsoftworks.klepsydra"
    fi
  else
    data_home="${HOME:-}/.local/share"
    [[ "${XDG_DATA_HOME:-}" == /* ]] && data_home="$XDG_DATA_HOME"
    [[ "$data_home" == /* ]] && KLEPSYDRA_DIR="$data_home/dev.ajsoftworks.klepsydra"
  fi
fi
# --- end klepsydra dir ---

UUID_RE='^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
PROC_ROOT=${KLEPSYDRA_PROC:-/proc} # tests point this at a fake /proc
# The theme worn, whose characters are the faces and whose accents colour the
# tmux windows: the overlay writes it to its data dir on every switch;
# ~/.claude's copy serves until it has.
CAST=${KLEPSYDRA_CAST:-}
if [[ -z $CAST && -n ${KLEPSYDRA_DIR:-} && -f $KLEPSYDRA_DIR/cast.json ]]; then CAST=$KLEPSYDRA_DIR/cast.json
elif [[ -z $CAST && -n ${HOME:-} ]]; then CAST=$HOME/.claude/klepsydra-cast.json; fi

# --- prune helpers: identical in hooks/klepsydra-fleet.sh and statusline/klepsydra-statusline.sh ---
# Whether `dir` is the overlay's own data dir, the only place a prune deletes
# from: absolute, without "..", named for the bundle identifier, and not a
# symlink. Trailing slashes do not count.
own_data_dir() { # dir
  local dir=$1
  while [[ $dir == */ ]]; do dir=${dir%/}; done
  [[ -n $dir && $dir == /* ]] || return 1
  [[ $dir == */../* || $dir == */.. ]] && return 1
  [[ ${dir##*/} == dev.ajsoftworks.klepsydra ]] || return 1
  [[ ! -L $dir ]]
}

# A prune runs at most once an hour, refused or not; `stamp` holds the time of
# the last run, and a clock that went back runs it again.
PRUNE_EVERY=3600
prune_due() { # stamp now
  local last=""
  { IFS= read -r last <"$1"; } 2>/dev/null
  [[ $2 =~ ^[0-9]+$ ]] || return 1
  ! [[ $last =~ ^[0-9]+$ ]] || (( 10#$2 - 10#$last >= PRUNE_EVERY || 10#$2 < 10#$last ))
}
prune_hourly() { # stamp prune dir now
  prune_due "$1" "$4" || return 0
  "$2" "$3" "$4"
  { printf '%s\n' "$4" >"$1"; } 2>/dev/null
  return 0
}
# --- end prune helpers ---

# --- lock dir: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-launch.sh, hooks/klepsydra-browser.sh, statusline/klepsydra-statusline.sh and fleet/lib.sh ---
# The folder for the locks and stamps every caller must share: one per host and
# boot in ~/.local/state/klepsydra (KLEPSYDRA_STATE), made with mode 0700 and
# used only while it and the folder above it are ours, not symlinks and the
# folder above it is writable by no one else. Sets LOCK_DIR, or empties it,
# says why in LOCK_WHY and fails; never waits, never prints. Not
# XDG_RUNTIME_DIR: a WSL boot sets it before logind makes it, and the overlay's
# shells may lack it, so callers would split between two locks (#517). Making
# this boot's folder removes this host's folders last changed before this boot
# began (btime), which only ended boots can be. Another host's are untouched
# while hostnames differ (same-name hosts on one shared HOME still prune each
# other). An unusable hostname never prunes, so run-_-* accumulates one small
# folder per boot. The host is the kernel's hostname, so renaming a host
# mid-boot moves its lock.
lock_why() { # PATH [w]: fails with LOCK_WHY set when PATH is no folder of ours (w: or not writable)
  local mode
  if [[ -L $1 ]]; then LOCK_WHY="$1 is a symlink"
  elif [[ ! -e $1 ]]; then LOCK_WHY="$1 is missing"
  elif [[ ! -d $1 ]]; then LOCK_WHY="$1 is not a folder"
  elif [[ ! -O $1 ]]; then LOCK_WHY="$1 belongs to another user"
  elif [[ -n ${2:-} && ! -w $1 ]]; then
    mode=$(stat -c %A -- "$1" 2>/dev/null)
    if [[ ${mode:2:1} == w ]]; then LOCK_WHY="$1 cannot be written (a read-only file system, or locked)"
    else LOCK_WHY="$1 is not writable (mode ${mode:-unknown})"; fi
  else return 0; fi
  return 1
}
# shellcheck disable=SC2034 # LOCK_WHY is for the caller
lock_dir() {
  local base=${KLEPSYDRA_STATE:-} given boot="" host="" run old name mode key val btime="" m err prune=1
  LOCK_DIR="" LOCK_WHY=""
  if [[ -z $base ]]; then
    if [[ -n ${HOME:-} ]]; then base=$HOME
    else local HOME; unset HOME; base=~; fi # bash reads the password file's home
    base=$base/.local/state/klepsydra
  fi
  given=$base
  while [[ $base == */ ]]; do base=${base%/}; done
  if [[ $base != /* ]]; then
    if [[ $given == /* ]]; then LOCK_WHY="the state folder cannot be /"
    else LOCK_WHY="the state folder '$given' is not an absolute path"; fi
    return 1
  fi
  # builtin reads: no process
  { read -r boot <"${KLEPSYDRA_BOOT_ID:-/proc/sys/kernel/random/boot_id}"; } 2>/dev/null
  [[ $boot =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || boot=unknown prune=0
  { read -r host <"${KLEPSYDRA_HOSTNAME:-/proc/sys/kernel/hostname}"; } 2>/dev/null
  [[ ${#host} -le 253 && $host =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || host=_ prune=0 # no hostname has a _, so no host's prune reaches it
  run=$base/run-$host-$boot
  if [[ ! -e $run && ! -L $run ]]; then
    if [[ ! -e $base && ! -L $base ]]; then
      if ! err=$({ mkdir -p -- "${base%/*}" && mkdir -m 700 -- "$base"; } 2>&1); then
        if [[ ! -e $base && ! -L $base ]]; then # not another caller's mkdir winning
          LOCK_WHY="cannot make $base${err:+: ${err##*: }}"; return 1
        fi
      fi
    fi
    lock_why "$base" || return 1
    mode=$(stat -c %a -- "$base" 2>/dev/null) # once a boot: others could plant links
    if [[ ! $mode =~ ^[0-7]{3,4}$ ]] || (( (8#$mode & 8#022) != 0 )); then
      LOCK_WHY="$base is writable by its group or others (mode ${mode:-unknown})"; return 1
    fi
    if err=$(mkdir -m 700 -- "$run" 2>&1); then
      if (( prune )); then
        while read -r key val; do [[ $key == btime ]] && { btime=$val; break; }; done 2>/dev/null </proc/stat
        for old in "$base/run-$host-"*; do
          name=${old##*/}; name=${name#"run-$host-"}
          [[ $btime =~ ^[0-9]+$ && $name =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ &&
            $old != "$run" && -d $old && ! -L $old ]] || continue
          m=$(stat -c %Y -- "$old" 2>/dev/null) && [[ $m =~ ^[0-9]+$ ]] && (( m < btime )) && rm -rf -- "${old:?}" 2>/dev/null
        done
      fi
    elif [[ ! -e $run && ! -L $run ]]; then # not another caller's mkdir winning
      LOCK_WHY="cannot make $run${err:+: ${err##*: }}"; return 1
    fi
  fi
  lock_why "$base" && lock_why "$run" w || return 1
  LOCK_DIR=$run
}
# --- end lock dir ---
# Every session's hooks run as separate processes, so writes take one lock.
# Without its folder (lock_dir) the hook writes nothing, but leaves one line,
# "<epoch> <why>", in <KLEPSYDRA_DIR>/lock-refused at most every LOCK_TRACE_S
# seconds, which fleet doctor shows. Builtins only, only when
# own_data_dir (dev.ajsoftworks.klepsydra) holds, and only to a regular file.
LOCK_TRACE_S=600
lock_trace() { # WHY
  local file=${KLEPSYDRA_DIR:-}/lock-refused now t=""
  [[ -n ${KLEPSYDRA_DIR:-} ]] && own_data_dir "$KLEPSYDRA_DIR" || return 0
  [[ -d $KLEPSYDRA_DIR && ! -L $file && ( ! -e $file || -f $file ) ]] || return 0
  now=${KLEPSYDRA_NOW:-}
  [[ $now =~ ^[0-9]+$ ]] || printf -v now '%(%s)T' -1
  { read -r t _ <"$file"; } 2>/dev/null || t=""
  [[ $t =~ ^[0-9]{1,12}$ ]] && (( t <= now && now - t < LOCK_TRACE_S )) && return 0
  { printf '%s %s\n' "$now" "$1"; } 2>/dev/null >"$file"
  return 0
}
lock_dir || lock_trace "$LOCK_WHY"
LOCK=${LOCK_DIR:+$LOCK_DIR/klepsydra-fleet-$UID.lock}
# How long an event waits for the fleet lock; one that waits is kept first (keep_event).
LOCK_WAIT_S=${KLEPSYDRA_LOCK_WAIT_S:-5}
[[ $LOCK_WAIT_S =~ ^[1-9][0-9]?$ ]] || LOCK_WAIT_S=5
PROMPT_CHARS=600
# A message longer than that is also kept nearly whole, for the wall's session view: a snapshot never carries it.
MESSAGE_CHARS=8000
# The events README.md registers this hook on; any other is ignored.
EVENTS="SessionStart UserPromptSubmit PermissionRequest PreToolUse Notification PostToolUse PostToolUseFailure SubagentStart SubagentStop Stop StopFailure SessionEnd"
# Remote Control: the hook reads this much of the transcript's end for the
# lines that turn it on or off, keeps the last REMOTE_LINES of them, and skips
# any longer than REMOTE_LINE_MAX bytes (the real ones are under 1 KB), so
# what it hands jq stays far below Linux's 128 KiB limit on one argument.
REMOTE_TAIL=1048576
REMOTE_LINES=4
REMOTE_LINE_MAX=8192
# At most this many background entries are kept; past it the oldest go.
BACKGROUND_MAX=64
# At most this many places its subagents worked in are kept; past it the oldest go.
HELPER_PLACES_MAX=12
# Async hooks can land out of order: a subagent's stop seen before its start is
# remembered this long, so the late start adds no phantom.
STOPPED_TTL=60
# The day log the wall's water clock reads: one JSON line per state
# change, tool call of TOOL_WAIT_MS or longer, and change shipped (commit,
# push, PR opened or merged), in <KLEPSYDRA_DIR>/history/hook-<UTC date>.jsonl,
# written under the fleet lock. The hourly prune keeps HISTORY_DAYS days before
# today, and marks a file past HISTORY_MAX_BYTES full, which ends its appends.
TOOL_WAIT_MS=120000
HISTORY_DAYS=90 # under 1 MB a day in December 2026 (#780)
HISTORY_MAX_BYTES=$((16 * 1024 * 1024))

# Sets where_repo, where_worktree and where_branch for `path` (empty when
# none), and where_bare=1 when no repo holds it, reading .git directly as keryx's source_name does, so no git process
# runs. A worktree is named by its main checkout, a submodule by its own folder,
# and a path outside any repo by its own name.
# Sets git_root to the folder at or above PATH (absolute) that holds a .git,
# git_link to that .git when it is a folder, else to the git dir its gitdir:
# line names (a worktree's), and git_kind to dir, file or "" (none found, or a
# .git file that names no git dir). No process.
git_root_of() { # path
  local folder=${1%/} link gitdir
  git_root="" git_link="" git_kind=""
  [[ -n $folder ]] || folder=/
  [[ $folder == /* ]] || return 0
  while :; do
    if [[ -d $folder/.git ]]; then
      git_root=$folder git_link=$folder/.git git_kind=dir
      return 0
    elif [[ -f $folder/.git ]]; then
      git_root=$folder link=""
      { IFS= read -r link <"$folder/.git"; } 2>/dev/null
      [[ $link == gitdir:* ]] || return 0
      gitdir=${link#gitdir:}
      gitdir=${gitdir#"${gitdir%%[![:space:]]*}"}
      gitdir=${gitdir%"${gitdir##*[![:space:]]}"} # a CRLF file, as keryx strips it
      [[ $gitdir == /* ]] || gitdir=$folder/$gitdir
      git_link=$gitdir git_kind=file
      return 0
    fi
    [[ $folder == / ]] && return 0
    folder=${folder%/*}
    [[ -n $folder ]] || folder=/
  done
}

git_where() { # path
  local here=${1%/} gitdir common main git_root git_link git_kind
  where_repo="" where_worktree="" where_branch="" where_git="" where_bare=0 where_dir="" where_remote=""
  [[ -n $here ]] || here=/
  if [[ $here != /* ]]; then where_repo=${here##*/} where_bare=1; return; fi
  git_root_of "$here"
  if [[ -z $git_root ]]; then where_repo=${here##*/} where_bare=1; return; fi
  where_repo=${git_root##*/}
  if [[ $git_kind == dir ]]; then
    where_git=$git_link where_dir=$git_root
    branch_of "$git_link"
    remote_of "$git_link/config"
    return
  fi
  [[ $git_kind == file ]] || return
  gitdir=$git_link common=""
  if [[ -f $gitdir/commondir ]]; then
    { IFS= read -r common <"$gitdir/commondir"; } 2>/dev/null
    common=${common#"${common%%[![:space:]]*}"}
    common=${common%"${common##*[![:space:]]}"}
    [[ $common == /* ]] || common=$gitdir/$common
    if main=$(cd "$common" 2>/dev/null && pwd -P); then
      main=${main%/*}
      where_repo=${main##*/}
      where_worktree=${git_root##*/}
    fi
  fi
  where_git=$gitdir where_dir=$git_root
  branch_of "$gitdir"
  remote_of "${common:-$gitdir}/config"
}

# Sets where_remote to the GitHub page of the repo whose git config is
# `config` (its origin, by https or ssh), or nothing for another host or none.
remote_of() { # config
  local line url="" in=0
  # Braced, so a missing config's error goes too: on the loop the redirect opens before 2> applies.
  { while IFS= read -r line; do
    line=${line#"${line%%[![:space:]]*}"}
    case $line in
      '[remote "origin"]'*) in=1 ;;
      '['*) in=0 ;;
      url*=*) (( in )) && { url=${line#*=}; url=${url#"${url%%[![:space:]]*}"}; url=${url%"${url##*[![:space:]]}"}; break; } ;;
    esac
  done <"$1"; } 2>/dev/null
  url=${url%.git}
  case $url in
    https://github.com/* | http://github.com/*) url=${url#*github.com/} ;;
    git@github.com:* | ssh://git@github.com/*) url=${url#*github.com[:/]} ;;
    *) return ;;
  esac
  [[ $url =~ ^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$ ]] && where_remote=https://github.com/$url
}

# Sets where_branch from a git dir's HEAD: the branch, else a detached commit's
# first 7 characters.
branch_of() { # gitdir
  local head=""
  { IFS= read -r head <"$1/HEAD"; } 2>/dev/null
  case $head in
    "ref: refs/heads/"*) where_branch=${head#ref: refs/heads/} ;;
    "ref: "*) where_branch=${head#ref: } ;;
    *) where_branch=${head:0:7} ;;
  esac
}

# --- proc stat: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-launch.sh, hooks/klepsydra-browser.sh and fleet/lib.sh ---
# Fields of $PROC_ROOT/<pid>/stat after the command name, into the caller's
# `stat`: [0] is the state, [1] the parent pid, [19] the start time (field 22).
# The name sits in parentheses and may itself contain spaces or ")".
proc_stat() { # pid
  local raw=""
  { IFS= read -r raw <"$PROC_ROOT/$1/stat"; } 2>/dev/null
  [[ $raw == *") "* ]] || return 1
  read -r -a stat <<<"${raw##*") "}"
  (( ${#stat[@]} > 19 ))
}

# Whether `pid` runs with start time `start`: a zombie has exited, and a pid
# with another start time is a later process.
proc_is() { # pid start
  local -a stat=()
  [[ $1 =~ ^[0-9]+$ && $2 =~ ^[0-9]+$ ]] || return 1
  proc_stat "$1" && [[ ${stat[0]} != Z && ${stat[19]} == "$2" ]]
}

# The kernel's release string ("...microsoft-standard-WSL2" under WSL), into the
# caller's `osrelease`; fails when it cannot be read.
proc_osrelease() {
  osrelease=""
  { IFS= read -r osrelease <"$PROC_ROOT/sys/kernel/osrelease"; } 2>/dev/null
  [[ -n $osrelease ]]
}
# --- end proc stat ---

# --- engine process ---
# Whether `pid` is an engine's own process (Claude Code, agy or Copilot): by
# name, or by a path part of its first two arguments, as an npm install's
# `node .../@anthropic-ai/claude-code/cli.js` and Copilot's native binary
# `.../@github/copilot-linux-x64/copilot` (its comm is MainThread) run.
engine_name() { [[ $1 == claude || $1 == claude-code || $1 == agy || $1 == antigravity || $1 == antigravity-cli || $1 == copilot ]]; }
is_claude() { # pid
  local comm="" arg part
  local -a argv=() parts=()
  { IFS= read -r comm <"$PROC_ROOT/$1/comm"; } 2>/dev/null
  engine_name "$comm" && return 0
  { mapfile -d '' -t -n 2 argv <"$PROC_ROOT/$1/cmdline"; } 2>/dev/null || return 1
  for arg in "${argv[@]}"; do
    IFS=/ read -r -a parts <<<"$arg"
    for part in "${parts[@]}"; do
      engine_name "$part" && return 0
    done
  done
  return 1
}
# --- end engine process ---

# Sets found_pid and found_start to the nearest Claude Code process at or
# above `pid`: keryx's key for a terminal (pid:starttime in voices.json).
claude_ancestor() { # pid
  local pid=$1 i
  local -a stat=()
  found_pid="" found_start=""
  for ((i = 0; i < 32; i++)); do
    proc_stat "$pid" || return 1
    if is_claude "$pid"; then
      found_pid=$pid found_start=${stat[19]}
      return 0
    fi
    pid=${stat[1]}
    (( pid >= 1 )) || return 1
  done
  return 1
}

# Whether Claude Code process `pid` runs under another one: a `claude -p` that
# a session starts from its Bash tool. It inherits that session's environment
# (TMUX_PANE, KLEPSYDRA_AGENT) but has no pane of its own.
nested_claude() { # pid
  local -a stat=()
  proc_stat "$1" || return 1
  (claude_ancestor "${stat[1]}")
}

# --- claude argv: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# Sets ARGV_SESSION to the id Claude Code's command line (the caller's array
# claude_argv) names in an exact `FLAG ID` or `FLAG=ID` pair, for any FLAG
# given, or to nothing. A prompt or a grep naming an id is no such pair.
argv_session() { # FLAG...
  local a f prev=""
  ARGV_SESSION=""
  for a in "${claude_argv[@]:1}"; do
    for f; do
      if [[ $prev == "$f" && $a =~ $UUID_RE ]]; then ARGV_SESSION=$a; return 0; fi
      if [[ $a == "$f="* && ${a#*=} =~ $UUID_RE ]]; then ARGV_SESSION=${a#*=}; return 0; fi
    done
    prev=$a
  done
  return 0
}
# --- end claude argv ---

# Whether Claude Code at `pid` was started as session `id`: `--session-id id`,
# which launch.sh puts first. Never `--resume`: a helper may resume his session
# with --fork-session. Only the first items are read, never the brief.
started_with() { # pid id
  local -a claude_argv=()
  { mapfile -d '' -t -n 8 claude_argv <"$PROC_ROOT/$1/cmdline"; } 2>/dev/null
  argv_session --session-id
  [[ -n $ARGV_SESSION && $ARGV_SESSION == "$2" ]]
}

# --- live shells: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# How many tool calls the engine process `pid` runs now: its child shells, one
# per call however many subshells or pipes the call starts, less the one
# running this hook (`me` and its parents). Claude Code's footer counts them
# so; the hook events cannot, since none fires when a background shell ends
# mid-turn. agy runs each call as `bash -c CMD` too, and starts its MCP servers
# as npm, uv or node, never a shell (agy 1.5.17, 11-25), so the same rule
# counts its tasks and never its servers. A zombie has ended; sh and dash are
# hook wrappers (dash keeps its process for `sh -c CMD`), never a tool call:
# the engines run those in bash or zsh, or the CLAUDE_CODE_SHELL it names.
# Where /bin/sh is bash, a hook wrapper can briefly count; the card's min with
# its set bounds that. Prints nothing when no children list is readable, 0 for
# an empty one, and nothing under CLAUDE_CODE_SHELL_PREFIX, whose wrapper
# hides the shell.
live_shells() { # pid me
  local pid=$1 p=$2 f child comm n=0 listed=0 i own=${CLAUDE_CODE_SHELL:-}
  local -a stat=() callers=()
  [[ -n ${CLAUDE_CODE_SHELL_PREFIX:-} ]] && return 0
  own=${own##*/}
  [[ $own == sh || $own == dash ]] && own=""
  for ((i = 0; i < 32; i++)); do
    [[ $p == "$pid" ]] && break
    callers+=("$p")
    proc_stat "$p" || break
    p=${stat[1]}
    (( p >= 1 )) || break
  done
  for f in "$PROC_ROOT/$pid"/task/*/children; do
    [[ -r $f ]] || continue
    listed=1
    for child in $(<"$f"); do
      [[ $child =~ ^[0-9]+$ ]] || continue
      [[ " ${callers[*]} " == *" $child "* ]] && continue
      proc_stat "$child" && [[ ${stat[0]} == Z ]] && continue
      comm=""
      { IFS= read -r comm <"$PROC_ROOT/$child/comm"; } 2>/dev/null
      # bwrap: a call in Claude Code's sandbox.
      [[ $comm == bash || $comm == zsh || $comm == bwrap || (-n $own && $comm == "${own:0:15}") ]] && n=$((n + 1))
    done
  done
  (( listed )) && printf '%s' "$n"
}
# --- end live shells ---

# Whether the Claude Code process recorded as `pid start` still runs. A zombie
# has exited, and a pid with another start time or another program is someone
# else's.
claude_alive() { # pid start
  proc_is "$1" "$2" && is_claude "$1"
}

# --- host facts: identical in hooks/klepsydra-fleet.sh and hooks/klepsydra-browser.sh ---
# Sets host_boot (this kernel boot) and host_distro (this WSL distro), each
# empty when unknown or malformed.
BOOT_ID=${KLEPSYDRA_BOOT_ID:-/proc/sys/kernel/random/boot_id}
host_facts() {
  host_boot="" host_distro=${WSL_DISTRO_NAME:-}
  { IFS= read -r host_boot <"$BOOT_ID"; } 2>/dev/null
  [[ $host_boot =~ ^[0-9a-f-]{36}$ ]] || host_boot=""
  [[ $host_distro =~ ^[A-Za-z0-9._-]{1,64}$ ]] || host_distro=""
}
# Whether a session file's BOOT and DISTRO ("?" for none) are this boot and
# distro (host_facts first): only there are its pids visible in this /proc.
on_this_host() { # boot distro
  local distro=$2
  [[ $distro == "?" ]] && distro=""
  [[ -n $host_boot && $1 == "$host_boot" && $distro == "$host_distro" ]]
}
# --- end host facts ---

# Sets tmux_socket and tmux_pane from the session's tmux, both empty outside
# tmux or when either is malformed.
tmux_facts() {
  tmux_socket=${TMUX:-}
  tmux_socket=${tmux_socket%%,*}
  tmux_pane=${TMUX_PANE:-}
  if ! [[ ${TMUX:-} == *,* && $tmux_socket =~ ^/[A-Za-z0-9._/-]{1,255}$ && $tmux_pane =~ ^%[0-9]{1,9}$ ]]; then
    tmux_socket="" tmux_pane=""
  fi
}

# --- session rows: identical in hooks/klepsydra-fleet.sh, hooks/klepsydra-browser.sh and fleet/lib.sh ---
# One tab-separated row per named session file whose first line is a v1
# object: its name, then what the jq array `fields` picks from the object
# (`last_active` is its newest time field, `or_q` a string or "?"). One jq
# reads every file; a file without a final newline cannot run into the next,
# and a line that does not parse yields nothing. Callers pass only names they
# checked, from inside the fleet folder.
session_rows() { # fields file...
  local fields=$1 f line
  shift
  (( $# )) || return 0
  for f in "$@"; do
    line=""
    { IFS= read -r line <"$f"; } 2>/dev/null
    printf '%s\t%s\n' "$f" "$line"
  done | jq -Rr '
    def last_active: [.started_at, .state_at, .where.at, .prompt.at, .reply.at, .ended.at, .written_at]
      | map(numbers) | max // 0 | floor;
    def or_q: if type == "string" and length > 0 then . else "?" end;
    (index("\t")) as $i | .[:$i] as $f
    | (try (.[$i + 1:] | fromjson) catch empty) | select(type == "object" and .v == 1)
    | try ([$f] + ('"$fields"')) catch empty
    | @tsv' 2>/dev/null
}

# session_rows FIELDS over every session file in FOLDER (<uuid>.json, a file,
# never a link), read from inside it, where every name is short.
fleet_rows() { # folder fields
  ( cd -- "$1" 2>/dev/null || exit 0
    local f names=()
    for f in *.json; do
      [[ ${f%.json} =~ $UUID_RE && -f $f && ! -L $f ]] && names+=("$f")
    done
    session_rows "$2" "${names[@]}" )
}
# --- end session rows ---

# Delete the files of sessions whose Claude Code process is gone and whose
# last activity is more than a day old, heartbeats a day old with no session
# file, and write litter a day old. Only <uuid>.json, <uuid>.beat and
# <uuid>.{json,beat}.<digits>.tmp directly inside <dir>/fleet, never a
# symlink, and only when `dir` is the overlay's own absolute data dir. Runs
# under the fleet lock in a few processes however many files there are.
PRUNE_AFTER=86400
PRUNE_STAMP=${LOCK:+${LOCK%.lock}.pruned}
prune_fleet() { # dir now
  local dir=$1 now=$2
  own_data_dir "$dir" || return 1
  while [[ $dir == */ ]]; do dir=${dir%/}; done
  [[ $now =~ ^[0-9]+$ ]] || return 1
  prune_history "$dir" "$now"
  [[ -L $dir/fleet ]] && return 1
  [[ -d $dir/fleet ]] || return 0
  # From inside the folder every name is short, which matters on /mnt/c.
  ( cd -- "$dir/fleet" 2>/dev/null && prune_here "$now" )
}

# The day logs' prune: any writer's file dated before HISTORY_DAYS days
# ago goes, with its full mark; a file past HISTORY_MAX_BYTES gets one. Names
# are [<writer>-]<YYYY-MM-DD>.jsonl (fleet/heavy.sh writes the unprefixed one);
# only a name this function globbed is deleted.
prune_history() { # dir now
  local dir=$1/history now=$2 cut name day size
  [[ -d $dir && ! -L $dir ]] || return 0
  TZ=UTC printf -v cut '%(%F)T' "$(( now - HISTORY_DAYS * 86400 ))"
  (
    cd -- "$dir" 2>/dev/null || exit 0
    for name in *????-??-??.jsonl *????-??-??.jsonl.full; do
      [[ $name =~ ^([a-z]+-)?([0-9]{4}-[0-9]{2}-[0-9]{2})\.jsonl(\.full)?$ ]] || continue
      day=${BASH_REMATCH[2]}
      [[ $day < $cut ]] && rm -f -- "$name"
    done
    while IFS='|' read -r -d '' size name; do
      [[ $name =~ ^([a-z]+-)?[0-9]{4}-[0-9]{2}-[0-9]{2}\.jsonl$ && $size =~ ^[0-9]+$ ]] || continue
      (( size > HISTORY_MAX_BYTES )) && [[ ! -e $name.full && ! -L $name.full ]] && : >"$name.full"
    done < <(LC_ALL=C stat --printf '%s|%n\0' -- *????-??-??.jsonl 2>/dev/null)
  ) 2>/dev/null
  return 0
}

# --- day log: identical in hooks/klepsydra-fleet.sh and fleet/lib.sh ---
# Append TEXT, whole lines, to today's hook day log (#656) in DIR (the app's
# data dir), the file the wall's water clock reads. Every caller holds the
# fleet lock, which orders the appends. A link, or a file the prune marked
# full, takes nothing.
history_append() { # dir now text
  local dir f day
  [[ -n $1 && -n $3 ]] || return 0
  dir=$1/history
  TZ=UTC printf -v day '%(%F)T' "$2"
  f=$dir/hook-$day.jsonl
  # The data dir may be a 9p mount (WSL's /mnt/c), where each test costs a
  # round trip: three tests and the append, and the folder made only when an
  # append fails.
  [[ -L $dir || -L $f || -e $f.full ]] && return 0
  { printf '%s' "$3" >>"$f"; } 2>/dev/null && return 0
  [[ -d $dir ]] || mkdir -p -- "$dir" 2>/dev/null || return 0
  [[ -L $dir ]] || { printf '%s' "$3" >>"$f"; } 2>/dev/null
  return 0
}
# The day log's line when a session file's state moved from OLD's to NEW's
# (the files' own text, compact or spaced); nothing when it did not.
history_state() { # dir now sid old new
  local line=""
  state_line "$2" "$3" "$4" "$5"
  history_append "$1" "$2" "$line"
}

# Sets `line` to the day log's state line when NEW's state differs from OLD's,
# else to "".
state_line() { # now sid old new
  local was="" is="" re='"state"[[:space:]]*:[[:space:]]*"([a-z_]+)"'
  line=""
  [[ $3 =~ $re ]] && was=${BASH_REMATCH[1]}
  [[ $4 =~ $re ]] && is=${BASH_REMATCH[1]}
  [[ -n $is && $is != "$was" ]] || return 0
  printf -v line '{"v":1,"t":%s,"sid":"%s","k":"state","s":"%s"}\n' "$1" "$2" "$is"
}
# --- end day log ---

# prune_fleet's work, in the fleet folder. Types and mtimes of every candidate
# come from one stat (which does not follow links); the session files are read
# by session_rows.
prune_here() { # now
  local now=$1 f name id pid start last line
  local -A type=() mt=() listed=()
  local -a sessions=()
  while IFS= read -r -d '' line; do
    [[ $line =~ ^([^|]+)\|([0-9]+)\|(.+)$ ]] || continue
    type[${BASH_REMATCH[3]}]=${BASH_REMATCH[1]}
    mt[${BASH_REMATCH[3]}]=${BASH_REMATCH[2]}
  done < <(LC_ALL=C stat --printf '%F|%Y|%n\0' -- *.json *.beat *.cleared *.tmp 2>/dev/null)
  plain() { [[ ${type[$1]:-} == "regular file" || ${type[$1]:-} == "regular empty file" ]]; } # name
  old() { plain "$1" && (( now - mt[$1] > PRUNE_AFTER )); } # name

  for name in *.json; do
    [[ ${name%.json} =~ $UUID_RE ]] && plain "$name" && { sessions+=("$name"); listed[$name]=1; }
  done
  if (( ${#sessions[@]} )); then
    # A file without a final newline cannot run into the next one this way; a
    # line that does not parse as a v1 object yields nothing.
    while IFS=$'\t' read -r f pid start last; do
      # Only a name this function globbed is ever deleted, whatever jq printed.
      [[ -n ${listed[$f]:-} && $f =~ ^[^/]+\.json$ ]] || continue
      id=${f%.json}
      [[ $pid =~ ^[0-9]+$ && $start =~ ^[0-9]+$ && $last =~ ^[1-9][0-9]*$ ]] || continue
      (( now - last > PRUNE_AFTER )) || continue
      if [[ -n ${type[$id.beat]:-} ]]; then
        old "$id.beat" || continue
      fi
      claude_alive "$pid" "$start" && continue
      rm -f -- "$f"
      [[ ${type[$id.beat]:-} == "symbolic link" ]] || rm -f -- "$id.beat"
    done < <(session_rows '[((.claude.pid | numbers) // 0 | floor), ((.claude.start | numbers) // 0 | floor), last_active]' \
      "${sessions[@]}")
  fi

  for name in *.beat; do
    id=${name%.beat}
    [[ $id =~ $UUID_RE && -z ${type[$id.json]:-} ]] || continue
    old "$name" && rm -f -- "$name"
  done
  # The wall's Clear mark on a card (clear.rs) goes with its record.
  for name in *.cleared; do
    id=${name%.cleared}
    [[ $id =~ $UUID_RE && ! -e $id.json ]] && plain "$name" && rm -f -- "$name"
  done
  for name in *.tmp; do
    [[ $name =~ ^(.{36})\.(json|beat)\.[0-9]+\.tmp$ ]] || continue
    [[ ${BASH_REMATCH[1]} =~ $UUID_RE ]] || continue
    old "$name" && rm -f -- "$name"
  done
  return 0
}

# Mark ended, reason "gone", every session in <dir>/fleet that has not ended
# and whose Claude Code process cannot be running: it started on another boot,
# or on this boot and distro under a pid that is no longer it. Sessions from
# another distro on this boot are left alone (their pids are not visible here);
# with no distro on either side, the pid decides. A session idle past
# PRUNE_AFTER is left to the prune, which would otherwise see a fresh clock.
# A field jq finds empty is printed as "?", which no boot or distro can be, so
# read does not collapse the tabs around it. A session with no known pid is
# gone only from an earlier boot, and `self`'s own file is never touched. One
# jq lists every file (session_rows); only a session it marks costs another.
mark_gone() { # dir now self
  local dir=$1 now=$2 self=$3 f state boot distro pid start last new
  [[ -n $host_boot ]] && own_data_dir "$dir" || return 0
  [[ -d $dir/fleet && ! -L $dir/fleet ]] || return 0
  while IFS=$'\t' read -r f state boot distro pid start last; do
    [[ ${f%.json} =~ $UUID_RE && $state != ended && $boot != "?" && $f != "$self.json" ]] || continue
    if [[ $boot == "$host_boot" ]]; then
      on_this_host "$boot" "$distro" || continue
      [[ $pid =~ ^[1-9][0-9]*$ ]] || continue
      claude_alive "$pid" "$start" && continue
    fi
    [[ $last =~ ^[0-9]+$ ]] || continue
    (( now - last > PRUNE_AFTER )) && continue
    kept_for "${f%.json}" && continue # its own end may be waiting, and says more
    new=$(jq -c --argjson now "$now" \
      '.state = "ended" | .reason = "gone" | .needs = null | .ended = {reason: "gone", at: $now} | .state_at = $now | .written_at = $now | del(.browser)' \
      "$dir/fleet/$f" 2>/dev/null) || continue
    [[ -n $new ]] || continue
    write_atomic "$dir/fleet/$f" "$new"
    history_state "$dir" "$now" "${f%.json}" "\"state\":\"$state\"" "$new"
  done < <(fleet_rows "$dir/fleet" '[(.state | or_q), (.host.boot | or_q), (.host.distro | or_q),
      ((.claude.pid | numbers) // 0 | floor), ((.claude.start | numbers) // 0 | floor), last_active]')
}


# The transcript's last few lines that turn Remote Control on or off, one per
# line: `/remote-control` connecting (system bridge_status, with the session
# URL), Claude Code's remote_session_change attachment, and its "Remote
# Control disconnected" system notice (the phrase in a prompt or reply, its
# quotes escaped there, takes no slot). Then the last bridge-session record,
# which Claude Code re-appends every few lines with the bridge's id: it has no
# timestamp, so it is given the one of the line before it. A tail and one awk,
# never a full read; nothing for a path that is not an absolute, readable .jsonl file.
# The tail also harvests the newest assistant narration in the current turn,
# separated from the Remote Control lines by a record separator (\x1e).
# The context the last request carried: input, cache reads and cache
# writes of the main thread's last assistant usage, from the transcript's tail
# (a subagent's lines carry their own, smaller context).
context_tokens() { # transcript
  [[ $1 == /*.jsonl && -f $1 && -r $1 ]] || return 0
  tail -c "$REMOTE_TAIL" -- "$1" 2>/dev/null |
    LC_ALL=C awk 'index($0, "\"type\":\"assistant\"") && index($0, "\"usage\"") && !index($0, "\"isSidechain\":true") { l = $0 } END { if (l != "") print l }' |
    jq -r '.message.usage | (.input_tokens // 0) + (.cache_read_input_tokens // 0) + (.cache_creation_input_tokens // 0) | floor | select(. > 0)' 2>/dev/null
}

remote_lines() { # transcript
  [[ $1 == /*.jsonl && -f $1 && -r $1 ]] || return 0
  tail -c "$REMOTE_TAIL" -- "$1" 2>/dev/null | LC_ALL=C awk -v keep="$REMOTE_LINES" -v max="$REMOTE_LINE_MAX" '
    ((index($0, "\"type\":\"user\"") && !index($0, "\"tool_result\"") && !index($0, "\"isMeta\":true") && !index($0, "\"isMeta\": true")) || index($0, "\"type\":\"USER_INPUT\"")) { said = "" }
    (index($0, "\"type\":\"assistant\"") && index($0, "\"type\":\"text\"")) \
      || (index($0, "\"type\":\"PLANNER_RESPONSE\"") && (index($0, "\"type\":\"text\"") || (index($0, "\"content\":\"") && !index($0, "\"content\":\"\"") && !index($0, "\"content\":null") && !index($0, "\"content\": null")))) {
      if (length($0) <= 32768) said = $0
    }
    length($0) > max { next }
    index($0, "\"subtype\":\"bridge_status\"") || index($0, "\"type\":\"remote_session_change\"") \
      || (index($0, "\"type\":\"system\"") && index($0, "\"content\":\"Remote Control disconnected")) { seen[n++ % keep] = $0 }
    index($0, "{\"type\":\"bridge-session\"") == 1 { bridge = $0; bridge_at = at; next }
    match($0, /"timestamp":"[0-9T:.Z-]+"/) { at = substr($0, RSTART + 13, RLENGTH - 14) }
    END {
      for (i = (n > keep ? n - keep : 0); i < n; i++) print seen[i % keep]
      if (bridge != "" && bridge_at != "") { sub(/}[[:space:]]*$/, ",\"timestamp\":\"" bridge_at "\"}", bridge); print bridge }
      if (said != "") printf "\x1e%s\n", said
    }'
  return 0
}

# The Remote Control link a /clear leaves: /clear ends the session and starts
# another id in the same Claude process, whose Remote Control stays up, and the
# new transcript never names the link. It is the link, or none, of the latest
# active other session of Claude process `pid` started at `start` on this boot
# and distro; empty for none. Then, after a \x1f, that session's face
# ("?" for none, empty when no session was found), which the orchestrator keeps
# across a /clear, then after another \x1f its session id, which the fleet
# registry follows, then after a last \x1f whether it was the orchestrator
# (true or false). Reads as mark_gone does, from inside the folder.
cleared_link() { # fleet pid start self
  local f pid start boot distro last began url face orch best=-1 best_began=-1 link="" kept="" id="" was=""
  [[ $2 =~ ^[1-9][0-9]*$ && $3 =~ ^[0-9]+$ && -n $host_boot ]] || return 0
  while IFS=$'\t' read -r f pid start boot distro last began url face orch; do
    [[ $f != "$4.json" && $pid == "$2" && $start == "$3" && $boot == "$host_boot" \
      && $distro == "${host_distro:-?}" && $last =~ ^[0-9]+$ && $began =~ ^[0-9]+$ ]] || continue
    # The later started breaks a tie within one second.
    (( last > best || (last == best && began > best_began) )) && best=$last best_began=$began link=$url kept=$face id=${f%.json} was=$orch
  done < <(fleet_rows "$1" '[((.claude.pid | numbers) // 0 | floor), ((.claude.start | numbers) // 0 | floor),
      (.host.boot | or_q), (.host.distro | or_q), last_active, ((.started_at | numbers) // 0 | floor),
      (.remote_url | or_q), (.face | or_q), (.orchestrator == true)]')
  [[ $link == "?" ]] && link=""
  printf '%s\x1f%s\x1f%s\x1f%s' "$link" "$kept" "$id" "$was"
  return 0
}

# The jq programs below are read with -N, in blocks: with -d '' bash reads a
# here-document one byte at a time, 30,000 reads (10 ms) on every event.
# State rules the hook and the ask watcher share.
read -r -N 200000 STATE_DEFS <<'JQ' || true  # read returns 1 at the end of input
# The session's turn is over: Stop ran (or the prompt sat idle) with work still out.
def turn_over: .reason == "background" or (.needs.turn_over // false) == true;
# AJ answered the ask: working, or after the turn ended working in background, or done.
def answered: if turn_over | not then {state: "working", reason: null}
  elif (.background // []) != [] then {state: "working", reason: "background"} else {state: "done", reason: null} end;
JQ

# Hephaestus's and Athena's faces, which only the orchestrator is given.
HEPH_FACE=am_michael ATHENA_FACE=bf_emma
reserved_face() { [[ $1 == "$HEPH_FACE" || $1 == "$ATHENA_FACE" ]]; } # face

# The one place a face is decided (docs/faces.md): prints the face of session
# SELF, starting at NOW, from the records in FLEET. The caller holds the fleet
# lock and writes it once; nothing changes it later.
#
# A worker takes the theme's face the fewest counted records show, among those
# one no running session wears, then a place in the list from its id. The theme's
# keeper stands on the empty wall, so no worker is given that face. A record
# counts while it was active within a day or its process runs. Prints nothing
# when no theme file reads.
#
# The orchestrator (ORCH true) takes the reserved face no running session wears,
# then the one seen longest ago, then HINT. Before that: KEPT (the face of the
# session a /clear ended), the face of the newest record of this boot wearing a
# reserved one in CLEAR_PANE (a /clear whose session was not found), and, while
# both faces run, that of SUCCEEDS, the session a move replaces.
allocate_face() { # fleet self now orch [hint] [kept] [clear_pane] [succeeds]
  local hint=${5:-$HEPH_FACE} f face open boot pid start pane last runs in_pane="" pane_last=-1 replaced="" c other least="" key
  local -A shows=() worn=() seen_at=()
  local -a pool=() ties=()
  if [[ $4 == true ]] && reserved_face "${6:-}"; then printf '%s' "$6"; return 0; fi
  while IFS=$'\t' read -r f face open boot pid start pane last; do
    [[ $f != "$2.json" && $face != "?" ]] || continue
    [[ $last =~ ^[0-9]+$ ]] || last=0
    runs=0
    if [[ $open == open && $boot == "$host_boot" && $pid =~ ^[1-9][0-9]*$ ]] && claude_alive "$pid" "$start"; then
      runs=1 worn[$face]=1
      [[ -n ${8:-} && $f == "$8.json" ]] && replaced=$face
    fi
    (( runs || $3 - last <= PRUNE_AFTER )) && shows[$face]=$(( ${shows[$face]:-0} + 1 ))
    (( last > ${seen_at[$face]:--1} )) && seen_at[$face]=$last
    if [[ -n ${7:-} && $pane == "$7" && $boot == "$host_boot" ]] && reserved_face "$face" && (( last > pane_last )); then
      pane_last=$last in_pane=$face
    fi
  done < <(fleet_rows "$1" '[(.face | or_q), (if .ended == null then "open" else "ended" end), (.host.boot | or_q),
      ((.claude.pid | numbers) // 0 | floor), ((.claude.start | numbers) // 0 | floor), (.tmux.pane | or_q), last_active]')
  if [[ $4 == true ]]; then
    other=$ATHENA_FACE
    [[ $hint == "$ATHENA_FACE" ]] && other=$HEPH_FACE
    c=$hint
    if [[ -n $in_pane ]]; then c=$in_pane
    elif [[ -n ${worn[$hint]:-} && -n ${worn[$other]:-} ]] && reserved_face "$replaced"; then c=$replaced
    elif (( ${worn[$other]:-0} < ${worn[$hint]:-0} )); then c=$other
    elif (( ${worn[$other]:-0} == ${worn[$hint]:-0} && ${seen_at[$other]:--1} < ${seen_at[$hint]:--1} )); then c=$other
    fi
    printf '%s' "$c"
    return 0
  fi
  [[ -n $CAST && -r $CAST ]] && mapfile -t pool < <(jq -r '.keeper as $keeper | .characters | objects | keys[] | select(test("^[a-z0-9_]{1,64}\\z") and . != $keeper)' "$CAST" 2>/dev/null)
  for c in "${pool[@]}"; do
    reserved_face "$c" && continue
    key=$(( ${shows[$c]:-0} * 2 + ${worn[$c]:-0} ))
    if [[ -z $least ]] || (( key < least )); then least=$key ties=(); fi
    (( key == least )) && ties+=("$c")
  done
  (( ${#ties[@]} )) && printf '%s' "${ties[16#${2: -8} % ${#ties[@]}]}"
  return 0
}

# The face orchestrator.face names (athena or hephaestus, any case), else
# Hephaestus's.
face_hint() {
  local name=""
  { read -r name <"${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator}/orchestrator.face"; } 2>/dev/null
  name=${name//[$'\r\t ']/}
  if [[ ${name,,} == athena ]]; then printf '%s' "$ATHENA_FACE"; else printf '%s' "$HEPH_FACE"; fi
}

# `klepsydra-fleet.sh face SID [SUCCEEDS]`: the face a new orchestrator session
# SID would be given now, so launch.sh can tell him who he is before he starts.
# It passes the face back as KERYX_VOICE, and his first event holds to it.
face_now() { # sid [succeeds]
  local succeeds="" now=${KLEPSYDRA_NOW:-}
  [[ $1 =~ $UUID_RE ]] || return 0
  [[ ${2:-} =~ $UUID_RE ]] && succeeds=$2
  [[ $now =~ ^[0-9]+$ ]] || printf -v now '%(%s)T' -1
  host_facts
  allocate_face "$KLEPSYDRA_DIR/fleet" "$1" "$now" true "$(face_hint)" "" "" "$succeeds"
}

# The session file after one event, as compact JSON, or nothing when no field
# changed. `$old` is the current file's text (empty for none).
# What reads an event's fields: shared by APPLY and what is kept of an event (KEPT_EVENT).
read -r -N 200000 EVENT_DEFS <<'JQ' || true
def is_extend($c): $c == 8419 or ($c >= 768 and $c <= 879) or ($c >= 65024 and $c <= 65039) or ($c >= 127995 and $c <= 128039);
def is_regional($c): $c >= 127462 and $c <= 127487;
def clip:
  if type == "string" and length > 0 then
    explode as $all
    | $all[0:$chars] as $prefix
    | def finish($a; $b):
        if ($b | length) == 0 then $a
        else ($b[0]) as $n
        | if $n == 8205 then finish($a + [$n] + [$b[1]]; $b[2:])
          elif is_extend($n) then finish($a + [$n]; $b[1:])
          elif is_regional($n) and (($a | length) > 0) and is_regional($a[-1])
          then finish($a + [$n]; $b[1:])
          else $a end
        end;
      finish($prefix; $all[$chars:]) | implode
  else null end;
def text: if type == "string" and length > 0 then . else null end;
# A message as the card shows it, and beside it the whole of one that fills the card's cut, so the view knows where it ends: each
# field keeps its own, so the two never disagree.
def told($full): {text: ($full | clip), at: $now} + (if (($full | length) > $chars) then {whole: $full[:$whole]} else {} end);
def need_reason($tool): if $tool == "AskUserQuestion" then "question"
  elif $tool == "ExitPlanMode" then "approve plan" else "approve \($tool // "a tool")" end;
def ended_as: {clear: "cleared", resume: "resumed elsewhere", logout: "logged out",
               prompt_input_exit: "exited", other: "stopped"}[.] // gsub("_"; " ");
# A place one of its subagents worked in, kept once by repo and branch, the newest first.
def helper_in($r; $b): [.helper_places[]? | objects] as $all
  | if any($all[]; .repo == $r and .branch == $b) then . else .helper_places = ([{repo: $r, branch: $b, at: $now}] + $all)[0:$places_max] end;
# The background set, by id: add keeps an entry's first time, drop takes ids (non-strings ignored).
def bg_add($id; $kind): if ($id | text) == null then . elif any(.[]; .id == $id) then .
  else . + [{id: $id, kind: $kind, at: $now}] end;
# A Stop list's task as an entry: subagents are agents, shells shells, any other type a task.
def bg_kind: {subagent: "agent", shell: "shell"}[.type | strings] // "task";
# A shell command that is the fleet's pane watcher alone: IDLE_S= or FLEET_*= prefixes,
# bash, a path ending in watch-panes.sh, then pane ids (%N) and nothing else,
# so no second command can ride along (newline, ; & | $( ` < >). A new
# orchestrator starts it again, so it never holds a move back (#215).
def watcher: type == "string"
  and test("\\A[ \\t]*((IDLE_S|FLEET_[A-Z0-9_]+)=[A-Za-z0-9_./%:-]*[ \\t]+)*(bash[ \\t]+)?([A-Za-z0-9_./~-]*/)?watch-panes\\.sh([ \\t]+%[0-9]+)*[ \\t]*\\z");
# The panes a watcher command watches, in order.
def watched: [sub("\\A.*watch-panes\\.sh"; "") | scan("%[0-9]+")];
# A status that means the task is over; any other, or none, still runs.
def finished: IN("completed", "finished", "failed", "killed", "stopped", "cancelled", "canceled");
# Needs you, asked by a subagent still out: nothing but its answer ends that.
# Who asks AJ and for what; a request made once the turn is over remembers that.
def asked($by; $tool): {by: $by, tool: $tool} + (if turn_over then {turn_over: true} else {} end);
def crew_asks: .state == "needs_you" and (.needs.by // "") != "" and (.needs.by as $by | any(.background[]; .id == $by));
def bg_drop($ids): ($ids | map(text | select(. != null))) as $gone | map(select(.id | IN($gone[]) | not));
# Remote Control. A link is only ever a claude.ai Claude Code session.
def rc_ok: if type == "string" and test("^https://claude\\.ai/code/[A-Za-z0-9_-]{1,128}$") then . else null end;
def rc_time: .timestamp | strings | sub("\\.[0-9]+Z$"; "Z") | try fromdateiso8601 catch null;
# What one transcript line says of Remote Control: {url} for on (null when its
# link is not one to follow) or off, {on} for "the bridge is up" with no link,
# nothing when it says neither; a bridge-session record is {url, weak}: its
# bridge's link, which counts while nothing since the process started has said
# off, or when it follows an {on}. The
# attachment's url is set only when Claude Code attributes the session (null
# when attribution is off), so its sendUserFileHint, true
# while a Remote Control bridge is up, is what says off.
def rc_word:
  if .type == "system" and .subtype == "bridge_status" then {url: (.url | rc_ok)}
  elif .type == "attachment" and (.attachment | objects | .type) == "remote_session_change" then
    (.attachment.url | rc_ok) as $u
    | if $u != null then {url: $u} elif .attachment.sendUserFileHint == false then {url: null}
      elif .attachment.sendUserFileHint == true then {on: true} else empty end
  elif .type == "system" and (.content | strings | startswith("Remote Control disconnected")) then {url: null}
  elif .type == "bridge-session" then
    {url: (.bridgeSessionId | strings | select(test("^cse_[A-Za-z0-9]{1,100}$")) | "https://claude.ai/code/session_" + ltrimstr("cse_") | rc_ok), weak: true}
  else empty end;
# The task and tool-use ids of every <task-notification> block in a prompt.
def notified: if type == "string" then [scan("<task-notification>[\\s\\S]*?</task-notification>")
  | scan("<(?:task-id|tool-use-id)>\\s*([^<\\s]+)\\s*</(?:task-id|tool-use-id)>") | .[0]] else [] end;
# The latest text an assistant or planner line says.
def assistant_text($line):
  try (
    if ($line | type) != "string" or ($line | length) == 0 then null
    else
      ($line | try fromjson catch null) as $j
      | if $j != null then
          if $j.type == "assistant" then
            ($j.message.content // $j.content) as $c
            | if ($c | type) == "string" then $c
              elif ($c | type) == "array" then
                ([$c[] | select((objects | .type) == "text" and (.text | type) == "string") | .text] | last)
              else null end
          elif $j.type == "PLANNER_RESPONSE" then
            if ($j.content | type) == "string" then $j.content
            elif ($j.content | type) == "array" then
              ([$j.content[] | select((objects | .type) == "text" and (.text | type) == "string") | .text] | last)
            else null end
          else null end
        else null end
    end
  ) catch null;

JQ
read -r -N 200000 APPLY <<'JQ' || true
# An event that finds a newer one has set the state: that stays, and the event adds only what the newer one could
# not know. Input: the file as this event alone would leave it.
def late($was; $event; $us; $agent; $tool): . as $r
  | def keep($keys): reduce $keys[] as $k (.; if $was | has($k) then .[$k] = $was[$k] else del(.[$k]) end);
  # An end, or a start, from before the process the card is about.
  if $event == "SessionEnd" or ($event == "SessionStart" and ($was.begun_us // 0) > $us) then $was
  else keep(["state", "reason", "needs", "state_at", "state_us", "state_by", "error", "ended", "background_listed", "shells_live"])
    | .name = ($was.name // .name)
    | if ($r.prompt.at // 0) > ($was.prompt.at // 0) then . else keep(["prompt", "task"]) end
    | if ($r.reply.at // 0) > ($was.reply.at // 0) then . else keep(["reply", "call_tokens"]) end
    | if ($was.turn_at // 0) > (.turn_at // 0) then keep(["turn_at", "turn_us"]) else . end
    | if ([$was.said.at, $was.turn_at] | map(numbers) | max // 0) >= $now then keep(["said"]) else . end
    | if ($was.where.at // 0) > $now then keep(["where", "touched"]) else . end
    | if $event == "SessionStart" then keep(["browser"]) else . end
    | if $event == "SubagentStop" or ($was.background_listed != true
          and ($event | IN("SubagentStart", "PostToolUse", "PostToolUseFailure", "UserPromptSubmit")))
      then . else keep(["background", "background_stopped"]) end
    # With no prompt or start since, two things it says still hold.
    | if ($was.turn_us // (($was.turn_at // 0) * 1000000)) > $us or ($was.begun_us // 0) > $us then .
      else (($was.state_by | objects) // {}) as $by
        # An ask is open until its own agent goes on or ends: another's answer closes none, nor does the turn's end a
        # helper's.
        | if ($was.state | IN("working", "done")) and $r.state == "needs_you"
            and ($by.agent != $agent or (($by.event | IN("PostToolUse", "PostToolUseFailure", "answered")) and $by.tool != $tool))
            and (any($was.background_stopped[]?; .id == $agent and .at >= $now) | not) then
            .state = $r.state | .reason = $r.reason | .state_at = $r.state_at | .state_by = $r.state_by
            | .needs = $r.needs + (if $was.state == "done" then {turn_over: true} else {} end)
          # A turn has begun, whatever a helper asked or was answered since: what the last turn's end left goes.
          elif $event == "UserPromptSubmit" and ($was.reply.at // 0) <= $now then
            .background_listed = null
            | if .state == "needs_you" then .needs |= del(.turn_over)
              elif ($by.agent // "") != "" and (.state == "done" or (.state == "working" and .reason == "background")) then
                .state = "working" | .reason = null
              else . end
          # The turn is over, whatever a helper asked or was answered since: its list of tasks, with what is newer.
          elif $event == "Stop" then
            ([$was.background_stopped[]? | select(.at >= $now) | .id]) as $over
            | ([$r.background[] | select(.id | IN($over[]) | not)]) as $listed
            | .background = $listed + [$was.background[]? | select(.at > $now and (.id | IN($listed[].id, $over[]) | not))]
            | .background_listed = $r.background_listed
            | if .state == "needs_you" and (.needs.by // "") != "" then .needs.turn_over = true
              elif .state == "working" and .reason == null and (($by.agent // "") != "" or $by.event == "answered") then
                if .background != [] then .reason = "background" else .state = "done" end
              else . end
          else . end
      end
  end;

# A field read as text that holds something else is no text: it would end the whole program (#116).
(.prompt, .error, .reason) |= (strings // null)
| . as $ev
| $ev.hook_event_name as $event
| ($ev.agent_id // "") as $agent
# Claude Code names the subagent an event came from; the session's own events carry no agent_id.
| ($agent | text != null) as $helper
| ($old | try fromjson catch null
   | if type == "object" and .v == 1 and .session_id == $ev.session_id then . else null end) as $was
| if $was == null and $event == "SessionEnd" then empty
  elif $was.state == "ended" and $event != "SessionStart" then empty
  else
  # Whether a newer event has set the state. `state_us` is the time of the event that set it, in microseconds; a
  # writer that counts in seconds (mark_gone, fleet/close.sh) moves `state_at` alone, which is then the newer.
  # `begun_us` is the newest start's: only that, or a prompt after it, makes an end an older process's. A start
  # proves its process, so an end that was only inferred ("gone", "exited") says nothing against it, whatever its time. A time
  # still to come was written before the clock was set back, and says nothing.
  ((if $event == "SessionEnd" then [$was.begun_us, ($was.turn_at | numbers * 1000000)]
    elif $event == "SessionStart" then [$was.state_us, $was.begun_us, (if $was.state == "ended" and $was.ended.reason != "closed" then null else $was.state_at | numbers * 1000000 end)]
    # A prompt proves its process as well: one stamped just before its own start is that start's.
    elif $event == "UserPromptSubmit" and $was.state_us == $was.begun_us and $was.begun_us != null and ($was.begun_us // 0) - $us < 1000000 then []
    else [$was.state_us, ($was.state_at | numbers * 1000000), $was.begun_us] end)
   | any(.[] | numbers; . > $us and . <= $clock)) as $late
  | ($was // {v: 1, session_id: $ev.session_id, name: null, started_at: $now,
            launch_dir: null, claude: null, tmux: null, host: null,
            face: [$old | scan("\"face\":\"([a-z0-9_]{1,64})\"")[0]][0],
            state: (if $event | IN("PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStart", "SubagentStop") then "working" else "new" end),
            reason: null, needs: null, state_at: $now, state_us: $us,
            where: null, touched: [], prompt: null, reply: null, said: null, error: null,
            ended: null, turns: 0, written_at: $now}) as $s
  | $s
  | .engine = (($ev.engine | strings | select(test("^[A-Za-z0-9._-]{1,32}$"))) // .engine // "claude")
  # agy says PreInvocation before every call of the model, not once a prompt (antigravity.google/docs/hooks), and
  # the engine hook passes each on as a prompt. While it works, on the same words, it is a sign of life: the turn,
  # its prompt and what was said keep their times (#1191).
  | (if $event == "UserPromptSubmit" and .engine == "agy" and $was.state == "working" and $was.turn_at != null and (($ev.prompt | clip) as $p | $p == null or $p == $was.prompt.text)
     then "ModelCall" else $event end) as $event
  # A delegated job reads a copy of its repo and pushes nothing: with no branch, it takes no PR or red run of
  # the session that works there (fleetDay in src/fleet/day.js), and no name from it (#1185).
  | (if $ev.delegated == true then "" else $branch end) as $branch
  # The folder, project and branch of a subagent's event are the subagent's, never the session's (#1178).
  | if $helper then . else .launch_dir = (.launch_dir // ($ev.cwd | text)) end
  # A place without `own` was written before #1178 and may be a subagent's: the session's next event sets it anew,
  # and a name of one word goes with it, as it may be that place's branch. A title comes again with the next prompt.
  | (($helper | not) and $repo != "" and .where != null and .where.own != true) as $unsure
  | (if $unsure and (.name | text // "" | test("\\s") | not) then .name = null else . end)
  | (if (($helper | not) and $worktree != "" and $branch != "" and ($branch | IN("main", "master") | not)) then $branch
     elif ($brief_title != "") then $brief_title
     else null end) as $fallback_name
  | .name = (($ev.session_title | text) // .name // $fallback_name)
  | .fleet_name = (($fleet_agent | text) // .fleet_name)
  | .orchestrator = $orchestrator
  # The shared Playwright browser (#533): "used" once one of its tools
  # succeeds (klepsydra-browser.sh confirms it "open", or drops it); gone at
  # browser_close, at the end and at any start but a compaction, which
  # the next resume pass restores while the browser is still open.
  | if $event == "PostToolUse" and ((($ev.tool_name | strings) // "") | test("^mcp__.*playwright.*__browser_")) then
      (if $ev.tool_name | endswith("__browser_close") then del(.browser)
       elif .browser == "open" then . else .browser = "used" end)
    elif $event == "SessionEnd" or ($event == "SessionStart" and $ev.source != "compact") then del(.browser)
    else . end
  # Its face for life: written once, never changed (docs/faces.md). A record from
  # before `face` keeps an orchestrator's; the fields that used to decide one go.
  | .face = ((.face | text) // (.orchestrator_face | strings | select(IN("am_michael", "bf_emma"))) // ($face | text))
  | del(.orchestrator_face, .voice, .voice_from, .voice_repo)
  | (if $pid != "" then {pid: ($pid | tonumber), start: ($start | tonumber)} else null end) as $me
  # A new process (any start but a compaction) replaces what the file knew of
  # the old one: its pid, pane and host, unknowns included.
  | ($event == "SessionStart" and $ev.source != "compact") as $fresh
  | (if $tmux_pane != "" then {socket: $tmux_socket, pane: $tmux_pane} else null end) as $pane
  | (if $boot != "" then {boot: $boot, distro: ($distro | text)} else null end) as $host
  | .claude = (if $fresh then $me else (.claude // $me) end)
  | .tmux = (if $fresh then $pane else ($pane // .tmux) end)
  | .host = (if $fresh then $host else ($host // .host) end)
  # Remote Control: the newest word on it since this process started wins; a
  # tail with none keeps what the file knew. A new process starts with none,
  # and its transcript's older lines (a resumed session's) are the last one's.
  | ($remote | split("\u001e")) as $r_parts
  | ($r_parts[0] // "") as $rc_remote
  | ($r_parts[1] // "") as $said_line
  | (if $fresh then $now - 30 else (.remote_since | numbers) // 0 end) as $rc_since
  | (if $fresh then .remote_since = $rc_since | .begun_us = $us else . end)
  | [$rc_remote | split("\n")[] | try fromjson catch empty | objects
      | select((rc_time // 0) >= $rc_since) | (rc_time // 0) as $at | rc_word + {at: $at}] as $words
  # Remote Control on from startup and /remote-control answered at its menu
  # write no link of their own; the bridge record then names it, until this
  # process says otherwise (remote_heard). Claude Code re-appends the record
  # after Remote Control goes off too, so it never undoes an off; an
  # attachment saying the bridge is up ({on}) takes a record dated after it.
  | ([$words[] | select(.weak | not)] | last) as $said
  | ([$words[] | select((.weak | not) and .on != true)] | last) as $before
  | ([$words[] | select(.weak)] | last) as $bridge
  | (if $fresh then del(.remote_heard) else . end)
  | (if $said != null then .remote_heard = ($said.on != true) else . end)
  | (if $said.on == true then
       (if $bridge != null and $bridge.at >= $said.at then $bridge
        elif $before.url != null then $before else null end)
     elif $said != null then $said
     elif .remote_url == null and .remote_heard != true then $bridge
     else null end) as $rc
  # /clear keeps the process and its Remote Control: the cleared session's
  # file keeps the link, and the next session takes it ($cleared).
  | .remote_url = (if $event == "SessionEnd" and $ev.reason != "clear" then null
      elif $rc != null then $rc.url
      elif $fresh then $cleared | rc_ok
      else .remote_url | rc_ok end)
  | if .remote_url == null then del(.remote_url) else . end
  | (if $account != null then .account = $account else . end)
  # Where: the session's own last edit's repo, or its cwd's until it edits, or
  # once the edited checkout is gone (a removed worktree, its branch with it).
  # `git` is the checkout's git dir, kept only to tell that it is gone.
  | (if $repo != "" and ($by == "edit" or .where == null or .where.by == "cwd" or $unsure or $where_gone)
     then {repo: $repo, worktree: ($worktree | text), branch: ($branch | text)}
     else null end) as $w
  | if $helper then
      # What a subagent edited, or committed or pushed from its own folder: for "helpers in" on the card, and for
      # a red run or a PR on that branch (agent_on in fleet/ci_watch.py, fleetDay in src/fleet/day.js).
      (if $repo != "" and ($by == "edit" or $shipped) then helper_in($repo; $branch | text) else . end)
      # A branch checked out in the session's own checkout is the session's too.
      | if .where.git == $git and .where.branch != ($branch | text)
        then .where.branch = ($branch | text) | .where.at = $now else . end
    elif $w == null then .
    elif .where != null and (.where | {repo, worktree, branch}) == $w
    then .where.by = (if $by == "edit" or $unsure then $by else .where.by end) | .where.own = true | .where.git = ($git | text)
      | .where.dir = ($dir | text) | .where.github = ($gh | text)
    else
      (if .where != null and .where.repo != $w.repo
       then .touched = ([{repo: .where.repo, at: $now}]
                        + (.touched | map(select(.repo != $s.where.repo and .repo != $w.repo))))[0:6]
       else . end)
      # A place given up unsure may be the session's own branch: it still finds the session.
      | (if $unsure then helper_in(.where.repo; .where.branch) else . end)
      | .where = $w + {by: $by, own: true, at: $now, git: ($git | text), dir: ($dir | text), github: ($gh | text)}
    end
  | if .where.git == null then del(.where.git) else . end
  | if .where != null and .where.dir == null then del(.where.dir) else . end
  | if .where != null and .where.github == null then del(.where.github) else . end

  # Background work: one entry per subagent or background shell still running,
  # so a turn that ends with work out stays working. An absent field is none.
  # Text in place of an object has no field to read, and would end the whole program (#116).
  | (($ev.tool_input | objects) // {}) as $in
  | (($ev.tool_response | objects) // {}) as $out
  | (.background | if type == "array" then map(select(type == "object" and (.id | text) != null
       and (.kind | IN("agent", "shell", "task")) and (.at | type) == "number")) else [] end) as $bg
  # Stopped agents, one entry each, until STOPPED_TTL passes: their late launch
  # or tool event adds no phantom. Only a stop seen before any start (early)
  # blocks a start, so a resumed agent counts at once.
  | ((.background_stopped | if type == "array" then . else [] end)
     | map(select(type == "object" and (.id | text) != null and (.at | type) == "number" and $now - .at < $stopped_ttl))) as $tomb
  | ([$tomb[].id]) as $dead
  # Stops seen before any start: only these block a start, so a resumed agent counts at once.
  | ([$tomb[] | select(.early == true) | .id]) as $unstarted
  | .background_stopped = (if $fresh then []
      elif $event == "SubagentStop" and ($agent | text) != null
      then ([$tomb[] | select(.id != $agent)] + [{id: $agent, at: $now} + (if any($bg[]; .id == $agent) then {} else {early: true} end)])[-$bg_max:]
      else $tomb end)
  # The turn is over: Stop ran, or the prompt went idle with work still out.
  | (.state == "done" or turn_over) as $over
  | .background = (
      if $event == "SessionEnd" or $fresh then []
      elif $event == "SubagentStart" and ($agent | IN($unstarted[]) | not) then $bg | bg_add($agent; "agent")
      elif $event == "SubagentStop" then $bg | bg_drop([$agent])
      # A shell asked to run in the background, or one moved there at its timeout
      # or by hand, which only its task id tells.
      elif $event == "PostToolUse" and $ev.tool_name == "Bash"
           and ($in.run_in_background == true
                or (if ($out | type) == "object" then $out.backgroundTaskId | text else null end) != null) then
        (($out | objects | .backgroundTaskId | text) // ($ev.tool_use_id | text)) as $sid
        | $bg | bg_add($sid; "shell")
        | map(if .id == $sid and ($in.command | watcher) then .watcher = true | .watch = ($in.command | watched) else . end)
      # Only an async launch says an agent outlives the turn; SubagentStart cannot tell.
      elif $event == "PostToolUse" and $ev.tool_name == "Agent" and ($out | objects | .isAsync) == true
           and ($out.agentId | IN($dead[]) | not) then
        $bg | bg_add($out.agentId; "agent") | map(if .id == $out.agentId then .async = true else . end)
      # An idle prompt with no Stop is an interrupted turn: a subagent never seen to
      # launch async was in the foreground and died with it (Esc runs neither Stop
      # nor SubagentStop). A launched agent or a shell runs on.
      # An agent still asking after the turn's Stop, under a background agent
      # (nesting), is waiting, not dead; Esc runs no Stop, so its request ends here.
      elif $event == "Notification" and $ev.notification_type == "idle_prompt" then
        (if .state == "needs_you" and (.needs.turn_over // false) == true then .needs.by // "" else "" end) as $asker
        | (any($bg[]; .kind == "agent" and .async == true and .id != $asker)) as $parent
        | $bg | map(select(.kind != "agent" or .async == true or (.id == $asker and $parent)))
      elif $event == "PostToolUse" and ($ev.tool_name | IN("TaskStop", "KillShell")) then
        $bg | bg_drop([$in.task_id, $in.shell_id, ($out | objects | .task_id)])
      elif $event == "UserPromptSubmit" then $bg | bg_drop($ev.prompt | notified)
      # Stop lists what still runs; it is the truth when a dropped event left the set wrong.
      elif $event == "Stop" and ($ev.background_tasks | type) == "array" then
        [$ev.background_tasks[] | objects | select((.id | text) != null and (.status | finished | not))
         | .id as $id | {id: $id, kind: bg_kind, at: ([$bg[] | select(.id == $id) | .at][0] // $now)}
           + (if .type == "shell" and (.command | watcher) then {watcher: true, watch: (.command | watched)} else {} end)
         | if .kind == "agent" then .async = true else . end]
      # With no list, an agent adopted in the turn and never seen async ended with it;
      # a real background one is adopted again, async, at its next event.
      elif $event == "Stop" then $bg | map(select(.adopted != true or .async == true))
      else $bg end
      # A subagent's own events show it still runs.
      | map(if .id == $agent and $now - .at >= 60 then .at = $now else . end)
      | .[-$bg_max:])
  # A Stop's task list is the truth until the next turn starts.
  | .background_listed = (if $fresh or $event == "UserPromptSubmit" then null
      elif $event == "Stop" then (if ($ev.background_tasks | type) == "array" then true else null end)
      else .background_listed end)
  # An agent the set never saw start (a lost SubagentStart, a hook installed
  # mid-session, one the idle prompt dropped) is adopted from its own events,
  # unless the turn is over and its Stop listed what still runs. Adopted after
  # the turn, it outlives the turn: async.
  | (($agent | text) as $aid
     | $aid != null and ($event | IN("SubagentStart", "SubagentStop", "SessionEnd", "Stop") | not) and ($fresh | not)
       and ($aid | IN($dead[]) | not) and (any(.background[]; .id == $aid) | not)
       and (($over and .background_listed == true) | not)) as $adopt
  | if $adopt then .background |= (bg_add($agent; "agent") | .[-$bg_max:]
      | map(if .id == $agent then .adopted = true | (if $over then .async = true else . end) else . end))
    else . end
  # No event says a background shell ended mid-turn, so the set keeps it until
  # Stop (#167). The shells Claude Code still runs (live_shells) are kept as
  # shells_live, which caps the card's count; a count cannot say which entry
  # ended, so entries go only once no shell runs at all.
  | if ($live | test("^[0-9]+$")) then
      ($live | tonumber) as $n
      # A Stop's own task list is the truth (a job that exec'd into a
      # non-shell program counts as no shell, but the list still names it).
      | if $event == "Stop" and ($ev.background_tasks | type) == "array" then del(.shells_live)
        else .shells_live = $n
          | if $n == 0 then (.engine == "agy") as $agy | .background |= map(select(.kind != "shell" and (.kind != "task" or ($agy | not)))) else . end end
    else del(.shells_live) end

  # State, with what it needs from AJ and who asked.
  | (if $event == "SessionStart" then
       if $was == null then {state: "new", reason: null}
       elif $ev.source == "compact" then {state: .state, reason: .reason}
       else {state: (if .prompt then "done" else "new" end), reason: null} end
     elif $event | IN("UserPromptSubmit", "ModelCall") then {state: "working", reason: null}
     elif $event == "PermissionRequest" then
       {state: "needs_you", reason: need_reason($ev.tool_name), needs: asked($agent; $ev.tool_name)}
     elif $event == "PreToolUse" and ($ev.tool_name | IN("AskUserQuestion", "ExitPlanMode")) then
       {state: "needs_you", reason: need_reason($ev.tool_name), needs: asked($agent; $ev.tool_name)}
     elif $event == "Notification" and ($ev.notification_type | IN("elicitation_dialog", "elicitation_url_dialog")) then
       {state: "needs_you", reason: "question", needs: asked($agent; null)}
     elif ($event | IN("PostToolUse", "PostToolUseFailure")) and .state == "needs_you" and (.needs.by // "") == $agent
          and (.needs.tool == null or .needs.tool == $ev.tool_name) then answered
     # A subagent that stops has no ask left, answered or denied (#217).
     elif $event == "SubagentStop" and ($agent | text) != null and .state == "needs_you" and .needs.by == $agent then answered
     # A subagent still waiting on AJ outranks the turn's end, by Stop or by the idle prompt.
     elif ($event == "Stop" or ($event == "Notification" and $ev.notification_type == "idle_prompt")) and crew_asks then
       {state: .state, reason: .reason, needs: (.needs + {turn_over: true})}
     elif $event == "Notification" and $ev.notification_type == "idle_prompt"
          and (.state == "working" or .state == "needs_you") and $now - .state_at >= 30 then
       # The prompt is free; work still out keeps the session working.
       if .background != [] or (.engine == "agy" and (.shells_live // 0) > 0) then {state: "working", reason: "background"} else {state: "done", reason: null} end
     elif $event == "Stop" then
       if .background != [] or (.engine == "agy" and (.shells_live // 0) > 0) then {state: "working", reason: "background"} else {state: "done", reason: null} end
     elif $event == "StopFailure" then {state: "error", reason: (($ev.error // "unknown") | gsub("_"; " "))}
     elif $event == "SessionEnd" then {state: "ended", reason: (($ev.reason // "other") | ended_as)}
     elif $adopt and .state == "done" then {state: "working", reason: "background"}
     else {state: .state, reason: .reason} end) as $t
  # An agy that works is one spell of work, its own calls or none: the reason that comes and goes moves no time (#1191).
  # A Stop does, whatever the reason was: its turn is over, though a command of it runs on.
  | (if $t.state != .state or ($t.reason != .reason and [.engine, .state] != ["agy", "working"]) or $event == "UserPromptSubmit"
       or ($event == "Stop" and [.engine, .state] == ["agy", "working"])
     then .state_at = $now | .state_us = $us | .state_by = {event: $event, agent: $agent, tool: (($ev.tool_name | strings) // null)} else . end)
  | .needs = (if $t.state != "needs_you" then null else ($t.needs // .needs) end)
  | .state = $t.state
  | .reason = $t.reason

  # Always present, so the reader can tell this hook from one that never counted.
  | .turns = (if (.turns | type) == "number" then .turns else 0 end)

  # What AJ asked and what came back. A background subagent's report arrives
  # as a prompt starting <task-notification>; it is not AJ's.
  | if $event == "UserPromptSubmit" then
      # Every prompt starts a turn, a background task's notification too.
      .error = null | .turn_at = $now | .turn_us = $us | del(.said)
      | if ($ev.prompt // "" | test("^\\s*<task-notification>")) then .
        else .prompt = (($ev.prompt | clip) as $p | if $p then {text: $p, at: $now} else .prompt end)
          # A brief gives the task until the next one: the heading of the file the prompt points to, or the one it
          # opens with. A pasted script opens with a "# comment" too, but its next line follows at once.
          | ([$ev.prompt // "" | capture("\\A\\s*(?<hash>#{1,3} +)?(?<task>Task: *)?(?<title>[^\\r\\n]*)(?<gap>\\r?\\n[ \\t]*(\\r?\\n|\\z)|\\z)?")][0]) as $head
          | (if $brief_here != "" then $brief_title elif $head.task or ($head.hash and $head.gap) then ($head.title[:1000] | sub("\\s+\\z"; "")) else null end) as $title
          | .task = (($title | clip) // .task) end
    elif ($event | IN("PostToolUse", "PostToolUseFailure")) and $agent == "" then
      (assistant_text($said_line) // $ev.last_assistant_message) as $full
      | ($full | clip) as $narration
      | if $narration then
          if .said.text == $narration and (($full | length) <= $chars or .said.whole == $full[:$whole]) then .
          else .said = told($full) end
        else . end
    elif $event == "Stop" then
      (if $ev.last_assistant_message | clip then .reply = told($ev.last_assistant_message) else . end)
      # Turns ended so far; Stop is the only event that ends one.
      | .turns += 1
    elif $event == "StopFailure" then
      .error = ([$ev.last_assistant_message, $ev.error_details, $ev.error] | map(clip | select(. != null)) | .[0])
    elif $event == "SessionEnd" then .ended = {reason: ($ev.reason // "other"), at: $now}
    elif $event == "SessionStart" and $ev.source != "compact" then .ended = null | .error = null
    else . end

  # Where Claude Code writes the session's transcript, as it says on every event:
  # the rotation's quiet (#444) reads its last write, which an Esc makes too.
  | if ($ev.transcript_path | type) == "string" and $ev.transcript_path != "" then .transcript_path = $ev.transcript_path else . end

  | if ($call_tokens | test("^[0-9]+$")) then .call_tokens = ($call_tokens | tonumber)
    elif $event == "SessionStart" then del(.call_tokens)
    elif ($was | type) == "object" and $was.call_tokens != null then .call_tokens = $was.call_tokens
    else . end

  | if $late then late($was; $event; $us; $agent; $ev.tool_name) else . end

  | if .background == [] then del(.background) else . end
  | if .background_stopped == [] then del(.background_stopped) else . end
  | if .background_listed == null then del(.background_listed) else . end

  # An event that changes nothing still refreshes written_at, once a minute. A model call does at once: an agy job
  # with no pane has no other sign of life, and view.rs calls it silent after 90 s without one.
  # written_at is the write's own time, never a late event's: the reader takes what lies between it and the file's
  # time, past 2 s, for the drift of two clocks (skew in session.rs), and moves every time on the card by it.
  # turns_at stamps the count with the write, so a reader can tell a count an
  # older hook carried along unchanged from one this hook kept.
  | ($clock / 1000000 | floor | if . - $now <= 1 then $now else . end) as $wall
  | if $was != null and $event != "ModelCall" and (del(.written_at, .turns_at) == ($was | del(.written_at, .turns_at)))
       and $wall - $was.written_at < 60 then empty
    else .written_at = ([$wall, ($was.written_at | numbers | select(. * 1000000 <= $clock))] | max) | .turns_at = .written_at
      # A kept event's file goes only after this write: its name tells a hook that finds it again (#1275).
      | if $kept_as != "" then .kept_last = ([.kept_last[]? | strings] + [$kept_as])[-4:] else . end end
  end
JQ
APPLY=$STATE_DEFS$'\n'$EVENT_DEFS$'\n'$APPLY

# The fields main reads from the event, joined by \x1f. For the day log:
# a tool call's seconds when it ran TOOL_WAIT_MS or longer and what it
# ran (a word from a fixed list, never the command's text; heredoc bodies and
# quoted text are cut first), and the seconds of a Bash call that exited 0 in
# the foreground, the window reflog_ships reads git's own record in.
# jq's gsub takes 3 s for a prompt of 160 KB: its time grows with the square.
read -r -N 200000 FIELD_DEFS <<'JQ' || true
def s: if type == "string" then split("\u001f") | join(" ") | split("\n") | join(" ") else "" end;
def raw: if type == "string" then . else "" end;
def simple_cmds:
  .[0:65536]
  | gsub("\\\\\n"; " ")
  | gsub("<<-[ \t]*['\"\\\\]?(?<d>[A-Za-z_][A-Za-z0-9_]*)['\"]?[^\n]*\n(?:[^\n]*\n)*?\t*\\k<d>(?:\n|$)"; "\n")
  | gsub("(?<!<)<<(?![-<])[ \t]*['\"\\\\]?(?<d>[A-Za-z_][A-Za-z0-9_]*)['\"]?[^\n]*\n(?:[^\n]*\n)*?\\k<d>(?:\n|$)"; "\n")
  | gsub("'[^']*'|\"(?:\\\\.|[^\"\\\\])*\""; "''")
  | [splits("[;&|\n()`{}]+|\\$\\(") | gsub("^\\s+|\\s+$"; "") | select(length > 0)];
def words: [splits("\\s+")] | until(length == 0 or (.[0] | test("^[A-Za-z_][A-Za-z0-9_]*=|^(sudo|env|nice|nohup|command|exec|time)$") | not); .[1:]);
def program: words | (.[0] // "") | sub(".*/"; "");
def note_word: if IN("git", "gh", "make", "bash", "sh", "python", "python3", "uv", "uvx", "npm", "npx", "node",
    "cargo", "pytest", "curl", "flock", "docker", "tmux", "claude", "playwright", "latexmk", "ssh", "rsync",
    "fleet", "timeout", "heavy.sh", "sleep", "until", "while", "for", "wait", "agy", "copilot", "sbatch", "srun")
  then . else "command" end;
def tool_note:
  if .tool_name == "Bash" then
    ((.tool_input.command | raw | simple_cmds | map(program) | map(select(IN("cd", "export", "mkdir", "source", ".", "set", "") | not)) | .[0]) // "" | note_word)
  elif (.tool_name | s | startswith("mcp__")) then "MCP tool"
  elif (.tool_name | IN("Agent", "Task", "WebFetch", "WebSearch", "Skill", "Workflow", "Monitor", "TaskOutput", "BashOutput")) then .tool_name
  else "tool" end;
JQ
read -r -N 200000 FIELD_ROW <<'JQ' || true
(if (.tool_input | type) == "object" then . else .tool_input = {} end) # text has no field to read (#116)
| .hook_event_name as $e
| (($e | IN("PostToolUse", "PostToolUseFailure")) and ((.duration_ms | numbers) // 0) >= $tool_ms) as $long
| [ (.session_id | s), ($e | s), (.cwd | s),
    (if $e == "PostToolUse" and (.tool_name | IN("Edit", "Write", "NotebookEdit"))
     then ((.tool_input.file_path // .tool_input.notebook_path) | s) else "" end),
    (.transcript_path | s), (.source | s), (.engine | s),
    (.prompt | s),
    (if $long then (.duration_ms / 1000 | floor | tostring) else "" end),
    (if $long then tool_note else "" end),
    (if $e == "PostToolUse" and .tool_name == "Bash" and .tool_input.run_in_background != true
        and (.tool_response | type) == "object" and .tool_response.interrupted != true and .tool_response.backgroundTaskId == null
     then ((.duration_ms | numbers) // 0) / 1000 | ceil | tostring else "" end)
  ] | join("\u001f")
JQ
FIELDS=$FIELD_DEFS$'\n'$FIELD_ROW
# The same row for an event that can log no tool call or change shipped (most
# events): stubs in place of the command readers, which jq would otherwise
# compile on every run.
FIELDS_LITE='def s: if type == "string" then split("\u001f") | join(" ") | split("\n") | join(" ") else "" end; def raw: ""; def simple_cmds: []; def tool_note: "";'$'\n'$FIELD_ROW

# Replace the file with `text` through a temp file in the same directory, so a
# reader never sees half of it. Its owner's alone: a session's file holds what was said.
write_atomic() { # file text
  local tmp="$1.$$.tmp"
  if (umask 077 && printf '%s\n' "$2" >"$tmp") 2>/dev/null; then
    mv -f "$tmp" "$1" 2>/dev/null || rm -f "$tmp" 2>/dev/null
  else
    rm -f "$tmp" 2>/dev/null
  fi
}

# `klepsydra-fleet.sh queue|needs set PATH [--by NAME] | clear | show`: name
# the file of the panel's Queue list (queue.json) or Needs you list
# (needs.json) in <KLEPSYDRA_DIR>, and who keeps it, so a session can own a
# list AJ reads. Under WSL the overlay is a Windows app, so the path goes
# across as a Windows one. Unlike the hook it says what it did and exits
# non-zero on a mistake.
queue_cmd() { # queue|needs args...
  local list=$1 keeper path by="" osrelease="" name default noun usage
  shift
  usage="usage: klepsydra-fleet.sh $list set PATH [--by NAME] | clear | show"
  if [[ $list == needs ]]; then
    name="Needs you panel" default="needs-you.md beside the queue file" noun="Needs you file"
  else
    name="Queue panel" default="its default file" noun="queue file"
  fi
  [[ -n ${KLEPSYDRA_DIR:-} ]] || { echo "klepsydra: no data folder (set KLEPSYDRA_DIR)" >&2; return 1; }
  keeper=$KLEPSYDRA_DIR/$list.json
  case ${1:-} in
    set)
      [[ -n ${2:-} ]] || { echo "$usage" >&2; return 2; }
      path=$2
      if [[ ${3:-} == --by ]]; then
        [[ -n ${4:-} && $# -eq 4 ]] || { echo "$usage" >&2; return 2; }
        # The panel's rule (queue.rs `kept`): 1 to 80 characters once trimmed, none a control.
        by=$(jq -rn --arg b "$4" '$b | gsub("^\\s+|\\s+$"; "") | select(length >= 1 and length <= 80 and (test("[\u0000-\u001f\u007f-\u009f]") | not))') || by=""
        [[ -n $by ]] || { echo "klepsydra: --by takes a name of 1 to 80 characters with no control characters" >&2; return 2; }
      elif [[ $# -ne 2 ]]; then
        echo "$usage" >&2; return 2
      fi
      [[ $path != -* ]] || { echo "$usage" >&2; return 2; }
      [[ $path == /* ]] || path=$PWD/$path
      [[ ! -d $path ]] || { echo "klepsydra: $2 is a folder; name the $noun" >&2; return 2; }
      proc_osrelease
      if [[ $osrelease == *[Mm]icrosoft* ]] && command -v wslpath >/dev/null; then
        path=$(wslpath -w -- "$path" 2>/dev/null) || { echo "klepsydra: $2 has no Windows path" >&2; return 1; }
      fi
      local tmp=$keeper.$$.tmp voice=""
      # A keeper typed with --by is kept as typed. Without one, the session
      # running this names itself: its face, and that character's name in the
      # theme worn, which the panel then follows.
      if [[ -z $by ]] && claude_ancestor "${KLEPSYDRA_PID:-$$}"; then
        voice=$(fleet_rows "$KLEPSYDRA_DIR/fleet" '[((.claude.pid | numbers) // 0 | floor), ((.claude.start | numbers) // 0 | floor),
          (if .ended == null then (.face | or_q) else "?" end)]' |
          awk -F'\t' -v p="$found_pid" -v s="$found_start" '$2 == p && $3 == s && $4 != "?" { print $4; exit }')
        if [[ -n $voice ]]; then
          by=$(jq -r --arg v "$voice" '.characters[$v].name // empty | strings' "$CAST" 2>/dev/null) || by=""
          [[ -n $by ]] || by=$voice
        fi
      fi
      # -T: a folder at the name is a failure, not a place to move the file into.
      if ! { mkdir -p -- "$KLEPSYDRA_DIR" 2>/dev/null &&
             jq -nc --arg path "$path" --arg by "$by" --arg voice "$voice" \
               '{path: $path, by: (if $by == "" then null else $by end), voice: (if $voice == "" then null else $voice end)}' 2>/dev/null >"$tmp" &&
             mv -fT -- "$tmp" "$keeper" 2>/dev/null; }; then
        rm -f -- "$tmp" 2>/dev/null
        echo "klepsydra: could not write $keeper" >&2
        return 1
      fi
      echo "The $name now reads $path${by:+, kept by $by}."
      ;;
    clear)
      rm -f -- "$keeper" || return 1
      echo "The $name reads $default again."
      ;;
    show)
      if [[ -f $keeper ]]; then cat -- "$keeper"; else echo "No $list.json: the $name reads $default."; fi
      ;;
    *) echo "$usage" >&2; return 2 ;;
  esac
}

# The face a session file records, or nothing: a text scan, no process.
file_face() { # text
  [[ $1 =~ \"face\":\"([^\"]*)\" ]] && printf '%s' "${BASH_REMATCH[1]}"
  return 0
}

# Marks the session's tmux window with its character's colour, on the
# launcher's own socket only, and clears it for a face with no character.
# The accent and its ink come from the cast: the theme worn, which the
# overlay writes to $KLEPSYDRA_DIR/cast.json, else ~/.claude/klepsydra-cast.json
# (see CAST above); the ink is black or white, whichever has more WCAG
# contrast, as contrast.js picks.
WINDOW_STYLES=(window-status-style window-status-current-style)
colour_window() { # face
  local accent="" ink="" row="" opt
  [[ ${tmux_socket##*/} == klepsydra && -n $tmux_pane && -n $1 && -r $CAST ]] || return 0
  # "unset" for a face with no character; "accent ink" for one with a valid
  # accent; nothing (no tmux call) for a character whose accent is malformed.
  row=$(jq -r --arg v "$1" '
    def lin: ./255 | if . <= 0.04045 then . / 12.92 else pow((. + 0.055) / 1.055; 2.4) end;
    (.characters | objects | .[$v]) as $ch
    | if ($ch | type) != "object" then "unset"
      else ($ch.accent | strings | select(test("^#[0-9A-Fa-f]{6}\\z"))) as $h
        | ([1, 3, 5] | map(($h | ascii_downcase)[.:.+2] | explode | map(if . > 96 then . - 87 else . - 48 end) | .[0] * 16 + .[1] | lin)) as $c
        | (0.2126 * $c[0] + 0.7152 * $c[1] + 0.0722 * $c[2]) as $l
        | "\($h) \(if ($l + 0.05) / 0.05 >= 1.05 / ($l + 0.05) then "#000000" else "#ffffff" end)"
      end' "$CAST" 2>/dev/null) || return 0
  if [[ $row == unset ]]; then
    for opt in "${WINDOW_STYLES[@]}"; do
      timeout 2 tmux -S "$tmux_socket" set-option -w -u -t "$tmux_pane" "$opt" 2>/dev/null
    done
    return 0
  fi
  read -r accent ink <<<"$row"
  if [[ $accent =~ ^#[0-9A-Fa-f]{6}$ && $ink =~ ^#(000000|ffffff)$ ]]; then
    timeout 2 tmux -S "$tmux_socket" set-option -w -t "$tmux_pane" window-status-style "fg=$accent" 2>/dev/null
    timeout 2 tmux -S "$tmux_socket" set-option -w -t "$tmux_pane" window-status-current-style "bg=$accent,fg=$ink,bold" 2>/dev/null
  fi
  return 0
}

# Claude Code's permission dialog (2.1.302, hooks/fixtures/pane-permission-*):
# its question, and its first option. Both, so a reply quoting one is not it.
ASK_QUESTION=$'(^|\n)[[:space:]]*Do you want to [^\n]*\?'
ASK_OPTION=$'\n[[:space:]]*(❯[[:space:]]*)?1\. Yes'
ASK_TICK=${KLEPSYDRA_ASK_TICK:-2}
# A watcher gives up after this long, whatever the ask.
ASK_MAX=${KLEPSYDRA_ASK_MAX:-43200}

# `klepsydra-fleet.sh watch-ask SID`: no hook fires when AJ answers a
# permission prompt, so this watches the session's tmux pane while its
# file says it waits on AJ for a tool. A dialog it saw, then missed on two looks
# in a row, was answered: the file gets the change a PostToolUse would make. A
# dialog it never saw (another wording) is never cleared. One watcher per
# session, following each new ask; it ends when no ask is left or the pane goes.
watch_ask() { # sid
  local sid=$1 file lock text row at socket pane screen asked="" seen=0 misses=0 began now
  [[ $sid =~ $UUID_RE && -n ${KLEPSYDRA_DIR:-} ]] || return 0
  file=$KLEPSYDRA_DIR/fleet/$sid.json
  [[ -n $LOCK_DIR ]] || return 0
  { exec {lock}>>"$LOCK_DIR/klepsydra-ask-$UID-$sid.lock"; } 2>/dev/null ||
    { lock_trace "cannot open $LOCK_DIR/klepsydra-ask-$UID-$sid.lock"; return 0; }
  # A watcher on its way out still holds the lock; one still watching keeps it.
  flock -w 10 "$lock" || return 0
  began=$SECONDS
  while (( SECONDS - began < ASK_MAX )); do
    text=""
    { text=$(<"$file"); } 2>/dev/null
    row=$(jq -r 'select(.state == "needs_you" and (.needs.tool | type) == "string"
        and (.needs.tool | IN("AskUserQuestion", "ExitPlanMode") | not))
      | [.state_at, .tmux.socket, .tmux.pane] | map(tostring) | join("\t")' <<<"$text" 2>/dev/null) || row=""
    IFS=$'\t' read -r at socket pane <<<"$row"
    [[ $at =~ ^[0-9]+$ && $socket =~ ^/[A-Za-z0-9._/-]{1,255}$ && $pane =~ ^%[0-9]{1,9}$ ]] || break
    [[ $at == "$asked" ]] || { asked=$at seen=0 misses=0; }
    screen=$(timeout 2 tmux -S "$socket" capture-pane -p -J -t "$pane" 2>/dev/null) || break
    if [[ $screen =~ $ASK_QUESTION && $screen =~ $ASK_OPTION ]]; then
      seen=1 misses=0
    elif (( seen )) && (( ++misses >= 2 )); then
      now=${KLEPSYDRA_NOW:-}
      [[ $now =~ ^[0-9]+$ ]] || printf -v now '%(%s)T' -1
      ask_answered "$file" "$asked" "$now" && seen=0 misses=0
    fi
    sleep "$ASK_TICK"
  done
  return 0
}

# The ask made at ASKED_AT, if the file still waits on it, is answered. Fails
# when the fleet lock stays busy, so the watcher tries again on its next look.
ask_answered() { # file asked_at now
  local lock new
  [[ -n $LOCK ]] || return 0
  { exec {lock}>>"$LOCK"; } 2>/dev/null || { lock_trace "cannot open $LOCK"; return 0; }
  flock -w "$LOCK_WAIT_S" "$lock" || { exec {lock}>&-; return 1; }
  new=$(jq -c --argjson asked "$2" --argjson now "$3" "$STATE_DEFS"'
    select(.state == "needs_you" and .state_at == $asked) | answered as $t
    | .state_by = {event: "answered", agent: (.needs.by // ""), tool: .needs.tool}
    | .state = $t.state | .reason = $t.reason | .needs = null | .state_at = $now | .written_at = $now | .turns_at = $now' "$1" 2>/dev/null) || new=""
  if [[ -n $new ]]; then
    write_atomic "$1" "$new"
    local sid=${1##*/}
    sid=${sid%.json}
    [[ $sid =~ $UUID_RE ]] && history_state "${1%/fleet/*}" "$3" "$sid" '"state":"needs_you"' "$new"
  fi
  { exec {lock}>&-; } 2>/dev/null
  return 0
}

# Commits and pushes a Bash call made, from git's own record of them:
# a "commit" entry in this worktree's HEAD reflog, and an "update by push"
# entry in the reflog of <remote>/<this branch> whose new commit is this
# worktree's HEAD, each timed inside the call (REFLOG_SLACK before it: the
# hook runs after it). Each line names its commit, so the reader drops
# one a later call finds again. Appends to `ships`. One tail
# reads every log's end: a glob names only this branch's remote-tracking logs,
# so a repo with thousands of remote refs costs no more. Runs before the fleet
# lock is taken, into `ships`. Nothing for a repo it cannot read, a detached
# HEAD's push, or a push under another branch name.
REFLOG_SLACK=15
reflog_ships() { # gitdir now seconds
  local g=$1 to=$2 from=$(( $2 - $3 - REFLOG_SLACK )) common=$1 entry t new msg head="" ref="" line name packed f
  local rx=$'^[0-9a-f]{40,64} ([0-9a-f]{40,64}) .* ([0-9]+) [-+][0-9]{4}\t(.*)$'
  local -a logs=()
  [[ -n $g && -d $g && ! -L $g ]] || return 0
  if [[ -f $g/commondir ]]; then
    { IFS= read -r common <"$g/commondir"; } 2>/dev/null
    [[ $common == /* ]] || common=$g/$common
  fi
  [[ -f $g/logs/HEAD && ! -L $g/logs/HEAD ]] && logs+=("$g/logs/HEAD")
  # This worktree's branch and its commit, by a loose ref file, else packed-refs.
  { IFS= read -r head <"$g/HEAD"; } 2>/dev/null
  if [[ $head == "ref: refs/heads/"* ]]; then
    ref=${head#ref: } head=""
    if [[ $ref =~ ^refs/heads/[A-Za-z0-9._/-]+$ && $ref != *..* ]]; then
      if [[ -f $common/$ref ]]; then { IFS= read -r head <"$common/$ref"; } 2>/dev/null
      elif [[ -f $common/packed-refs ]]; then
        while IFS=' ' read -r packed name; do [[ $name == "$ref" ]] && { head=$packed; break; }; done <"$common/packed-refs"
      fi
    fi
  else
    head=""
  fi
  if [[ $head =~ ^[0-9a-f]{40,64}$ && -d $common/logs/refs/remotes && ! -L $common/logs/refs/remotes ]]; then
    for f in "$common/logs/refs/remotes/"*/"${ref#refs/heads/}"; do
      [[ -f $f && ! -L $f ]] && logs+=("$f")
    done
  fi
  (( ${#logs[@]} )) || return 0
  while IFS= read -r entry; do
    # A glob first: bash compiles a regex on every match, a glob costs nothing.
    [[ $entry == *$'\t'commit* || $entry == *$'\t'"update by push" ]] || continue
    [[ $entry =~ $rx ]] || continue
    new=${BASH_REMATCH[1]} t=${BASH_REMATCH[2]} msg=${BASH_REMATCH[3]}
    (( t >= from && t <= to )) || continue
    if [[ $msg =~ ^commit(\ \((amend|merge|initial)\))?: ]]; then
      printf -v line '{"v":1,"t":%s,"sid":"%s","k":"ship","e":"commit","sha":"%s"%s}\n' "$t" "$session" "${new:0:12}" "${repo:+,\"repo\":\"$repo\"}"
    elif [[ $msg == "update by push" && $new == "$head" ]]; then
      printf -v line '{"v":1,"t":%s,"sid":"%s","k":"ship","e":"push","sha":"%s"%s}\n' "$t" "$session" "${new:0:12}" "${repo:+,\"repo\":\"$repo\"}"
    else
      continue
    fi
    ships+=$line
  done < <(tail -q -c 16384 -- "${logs[@]}" 2>/dev/null)
  return 0
}

# The day log's lines for this event, from main's locals, under the
# fleet lock: the session's new state when it changed, a long tool call, and
# each change shipped. Built with printf alone: no process. For an event that
# is on its card already (`again`), what the log lacks of them.
history_lines() {
  local hist="" line="" lines=""
  if (( again )); then
    (( written )) && return 0 # its hook had come past this
    [[ $old == *"\"state_us\":$((10#$stamp)),"* && $old == *"\"state_at\":$now,"* ]] && { state_line "$now" "$session" "" "$old"; hist+=$line; }
  elif [[ -n $new ]]; then state_line "$now" "$session" "$old" "$new"; hist+=$line; fi
  if [[ $tool_s =~ ^[0-9]{1,7}$ && $tool_note =~ ^[A-Za-z0-9.\ _-]{1,24}$ ]]; then
    printf -v line '{"v":1,"t":%s,"sid":"%s","k":"tool","from":%s,"note":"%s"}\n' "$now" "$session" "$(( now - 10#$tool_s ))" "$tool_note"
    hist+=$line
  fi
  hist+=$ships
  if (( again )); then
    lines=$hist hist=""
    while IFS= read -r line; do
      [[ -z $line ]] || grep -qsxF -- "$line" "${KLEPSYDRA_DIR:-}"/history/hook-* || hist+=$line$'\n'
    done <<<"$lines"
  fi
  history_append "${KLEPSYDRA_DIR:-}" "$now" "$hist"
}

# The fleet registry follows a session at the event, through the
# installed fleet's registry-event.sh, under the registry lock: a final end
# records the finish of the agent whose row names it, a start (not a compact)
# drops that session's recorded finish and unpause, and a /clear repoints the
# row that named the cleared session in this pane. With no fleet installed or
# no agent registered, nothing; it never fails the hook.
fleet_registry_event() { # state event session source input cleared_sid
  local why=$4
  [[ $2 == SessionEnd || ($2 == SessionStart && $4 != compact) ]] || return 0
  [[ -f $1/registry-event.sh && -s $1/panes.tsv ]] || return 0
  [[ $2 == SessionEnd ]] && why=$(printf '%s' "$5" | jq -r '.reason // "other" | strings' 2>/dev/null)
  FLEET_STATE=$1 bash "$1/registry-event.sh" "$2" "$3" "${why:-other}" "${tmux_pane:-}" "$6" "${tmux_socket:-}" </dev/null >/dev/null 2>&1
  return 0
}

# Sets `program` to the fields program the event INPUT needs: the command
# readers (FIELDS) only for a finished tool call that ran long or may have
# shipped (a Bash call whose input names git or gh as a word); jq still decides
# both. Every other event gets FIELDS_LITE, which jq compiles faster.
pick_fields() { # reads main's `input`, never copied: it may be MiBs
  # The event and tool name lead the input, duration_ms ends it: a slice of each,
  # so a large tool response costs no scan of its own. Sets `program` (FIELDS
  # for a call that ran long, else FIELDS_LITE) and `git_call` (a Bash call
  # whose input names git as a word, which reflog_ships then reads).
  # Bytes, not characters: C locale slicing costs no UTF-8 scan.
  local LC_ALL=C
  local head=${input:0:4096} tail=${input: -512} asked word='(^|[^[:alnum:]_.-]|\\[nt])git[[:space:]]'
  program=$FIELDS_LITE git_call=0
  [[ $head =~ \"hook_event_name\"[[:space:]]*:[[:space:]]*\"PostToolUse ]] || return 0
  if [[ $tail =~ \"duration_ms\"[[:space:]]*:[[:space:]]*[0-9]{6,} || $head =~ \"duration_ms\"[[:space:]]*:[[:space:]]*[0-9]{6,} ]]; then
    program=$FIELDS
  fi
  if [[ $head =~ \"tool_name\"[[:space:]]*:[[:space:]]*\"Bash\" ]]; then
    asked=${input:0:65536}
    asked=${asked#*\"tool_input\"}
    asked=${asked%%\"tool_response\"*}
    [[ $asked =~ $word ]] && git_call=1
  fi
  return 0
}

# Sets REPLY to the time in microseconds, 16 digits.
clock_us() {
  REPLY=${EPOCHREALTIME:-}
  REPLY=${REPLY/[.,]/}
  [[ $REPLY =~ ^[0-9]{16}$ ]] || printf -v REPLY '%(%s)T000000' -1
}
# Sets `now` (seconds) and `stamp` (microseconds, 16 digits) to when this hook
# started, `began` to the same by the real clock, whatever KLEPSYDRA_NOW says,
# and `skew` to the difference.
hook_clock() {
  clock_us
  began=$REPLY stamp=$REPLY now=${REPLY%??????}
  if [[ ${KLEPSYDRA_NOW:-} =~ ^[0-9]{1,10}$ ]]; then
    now=$KLEPSYDRA_NOW
    printf -v stamp '%010d000000' "$((10#$now))"
  fi
  skew=$(( 10#$stamp - 10#$began ))
  # The resume service gives its pass's start: the pass has run for a while, and no event since is one to come.
  (( skew < 0 && skew > -600000000 )) && skew=0
  return 0
}

# One line in the fleet log. With no fleet installed only an ERROR is noted,
# where lock_trace leaves a refused lock (doctor reads it as an event lost).
# Never under the fleet lock, and in the background where an engine may wait
# for this hook: it reads all of lib.sh.
flog() { # LEVEL MESSAGE event=NAME [KEY=VALUE...]
  local lib=${KLEPSYDRA_FLEET_LIB:-}
  [[ -n $lib ]] || lib=$(dirname -- "$(readlink -f -- "${FLEET_BIN:-${HOME:-}/.local/bin}/fleet" 2>/dev/null || echo /nonexistent/fleet)")/lib.sh
  if [[ -r $lib ]]; then
    # shellcheck source=/dev/null
    # shellcheck disable=SC2034 # lib.sh reads FLEET_TARGET
    ( . "$lib" && FLEET_TARGET=fleet::hook && flog "$@" && [[ -n $FLOG_LINE ]] ) </dev/null >/dev/null 2>&1 && return 0
  fi
  [[ $1 != ERROR ]] || lock_trace "$2 (${*:3})"
}

# --- kept events ---
# An event that finds the fleet lock busy is written to a file of its own
# before it waits, so neither a wait that runs out nor a hook that is killed
# loses it (#1275). Whoever next holds the lock puts every kept event older
# than its own on its card first, in the order they happened; the resume pass
# (mark-gone) does it when no event comes. A file is <stamp>-<session>-<pid> in
# $LOCK_DIR/kept, a folder of ours for this boot. It holds what main had
# gathered (KEPT_VARS), each ended by a NUL, then KEPT_END. It is renamed into
# place whole, without the lock, and read with it. Once its card is written the
# file goes, or, when the event has work for after the lock (the registry), it
# is after.<pid of its hook>.<name> until that is done: a hook that finds one
# whose hook has ended does that work.
KEPT=${LOCK_DIR:+$LOCK_DIR/kept}
KEPT_MAX=500
KEPT_END=klepsydra-kept-1
KEPT_RE='^([0-9]{16})-([0-9a-fA-F-]{36})-[0-9]+$'
# How long a hook goes on with its own session's events, and with others', from
# its own start: its engine may wait for it, and other hooks wait for the lock.
KEPT_OWN_US=4000000
KEPT_OTHERS_US=2000000
KEPT_VARS=(KLEPSYDRA_DIR CAST session event source now stamp by remote account prompt call_tokens tool_s tool_note ships
  where_repo where_worktree where_branch where_git where_dir where_remote live found_pid found_start host_boot host_distro
  tmux_socket tmux_pane launched_as helper agent orchestrator orch_state orch_sid orch_pane reg told_face takes_over ask_watch input)
# The event and the transcript's lines ($remote) cut to what APPLY reads of them, joined by \x1d. What a tool was
# given or gave back is never kept, nor more of a prompt or a reply than the card can hold.
read -r -N 200000 KEPT_EVENT <<'JQ' || true
def watch: if watcher then . else null end;
def upto($n): if type == "string" then .[:$n] else null end;
# A prompt's first $chars letters, its first line as far as a task is read from it with what follows that line, and
# the ids of the tasks it says are over. A "." past the letters a card shows stands for the text that was cut, so no
# end is read where there is none.
def asked_part:
  . as $p
  | [notified[] | "<task-id>\(.)</task-id>"] as $ids
  | "<task-notification>\($ids | add // "")</task-notification>" as $over
  | if test("^\\s*<task-notification>") then $over
    elif length <= $chars then .
    else ([match("\\A\\s*(?:#{1,3} +)?(?:Task: *)?([^\\r\\n]*)(\\r?\\n[ \\t]*(?:\\r?\\n|[^\\r\\n \\t]|\\z))?")][0]) as $m
      | $m.captures[0] as $line
      | ($m.captures[1].string // ($p[$line.offset + $line.length:][:1] | if . == "" then . else . + "." end)) as $after
      | ((if $line.length > $chars then $p[:$line.offset + $chars] + (if $line.string[$chars:1000] | test("\\S") then "." else "" end)
          else $p[:$line.offset + $line.length] end) + $after) as $head
      | (if ($head | length) > $chars then $head else $p[:$chars] + "." end)
        + (if $ids != [] then "\n\n" + $over else "" end)
    end;
. as $ev
| ($ev.hook_event_name | IN("PostToolUse", "PostToolUseFailure") and ($ev.agent_id // "") == "") as $narrates
| (with_entries(select(.key | IN("session_id", "hook_event_name", "cwd", "source", "reason", "agent_id", "engine", "prompt",
    "session_title", "delegated", "tool_name", "tool_use_id", "tool_input", "tool_response", "background_tasks",
    "notification_type", "error", "error_details", "last_assistant_message", "transcript_path")))
  | (if (.prompt | type) == "string" then .prompt |= asked_part else del(.prompt) end)
  | (if .hook_event_name == "StopFailure" then .error_details |= upto($chars) else del(.error, .error_details) end)
  | (if .hook_event_name == "Stop" or $narrates then .last_assistant_message |= upto($whole)
     elif .hook_event_name == "StopFailure" then .last_assistant_message |= upto($chars) else del(.last_assistant_message) end)
  | (if has("tool_input") then .tool_input |= ((objects | {run_in_background, task_id, shell_id, command: (.command | watch)}) // null) else . end)
  | (if has("tool_response") then .tool_response |= ((objects | {backgroundTaskId, isAsync, agentId, task_id}) // null) else . end)
  | (if (.background_tasks | type) == "array" then .background_tasks |= map(objects | {id, type, status, command: (.command | watch)}) else . end)
  | tojson)
  + "\u001d"
  + ($remote | split("\u001e") | . as $parts
     | ([($parts[0] // "") | split("\n")[] | try fromjson catch empty | objects | select([rc_word] != [])
         | {type, subtype, timestamp, url, bridgeSessionId, attachment: ([.attachment | objects | {type, url, sendUserFileHint}][0]),
            content: (if .content | type == "string" and startswith("Remote Control disconnected") then "Remote Control disconnected" else null end)}
         | tojson] | join("\n"))
       + "\u001e"
       + (if $narrates then assistant_text($parts[1]) else null end | upto($whole) | if . == null then "" else {type: "PLANNER_RESPONSE", content: .} | tojson end))
JQ
KEPT_EVENT=$STATE_DEFS$'\n'$EVENT_DEFS$'\n'$KEPT_EVENT

# Keeps main's event, and sets kept_file to its file. Fails when it cannot.
keep_event() {
  local cut input_was=$input prompt_was=$prompt name file
  local input prompt="" remote_was=$remote remote
  local -a have=()
  cut=$(printf '%s' "$input_was" | jq -j --argjson now "$now" --argjson chars "$PROMPT_CHARS" --argjson whole "$MESSAGE_CHARS" \
    --argjson bg_max "$BACKGROUND_MAX" --argjson places_max "$HELPER_PLACES_MAX" --rawfile remote /dev/fd/4 "$KEPT_EVENT" 4<<<"$remote_was" 2>/dev/null) || return 1
  [[ $cut == '{'*$'\x1d'* ]] || return 1
  input=${cut%%$'\x1d'*} remote=${cut#*$'\x1d'}
  # Of the prompt's text the card's name takes the brief it points to.
  if [[ $prompt_was =~ ^[[:space:]]*(Read\ your\ brief\ at\ [^[:space:]]+) ]]; then prompt=${BASH_REMATCH[1]}
  elif [[ $prompt_was =~ Read\ your\ brief\ at\ [^[:space:]]+ ]]; then prompt="- ${BASH_REMATCH[0]}"; fi
  [[ -d $KEPT ]] || mkdir -m 700 -- "$KEPT" 2>/dev/null
  [[ -d $KEPT && ! -L $KEPT ]] || return 1
  have=("$KEPT"/*)
  (( ${#have[@]} < KEPT_MAX )) || return 1
  name=$stamp-$session-$$
  file=$KEPT/.$name
  if (
    umask 077
    for v in "${KEPT_VARS[@]}"; do printf '%s\0' "${!v}" || exit 1; done >"$file" &&
      printf '%s\0' "$KEPT_END" >>"$file" && mv -f -- "$file" "$KEPT/$name"
  ) 2>/dev/null; then
    kept_file=$KEPT/$name kept_as=$name
    return 0
  fi
  rm -f -- "${file:?}" 2>/dev/null
  return 1
}

# Whether an event of SESSION is kept.
kept_for() { # session
  local -a have=("${KEPT:-/nonexistent}"/*-"$1"-*)
  [[ -e ${have[0]} ]]
}

# Puts the kept event in FILE on its card and removes the file. Its variables
# are main's own names, here as the event left them.
apply_kept() { # file
  local "${KEPT_VARS[@]}" i name=${1##*/} kept_as written=0 told=${#AFTER[@]}
  [[ $name == after.* ]] && name=${name#after.*.} written=1
  kept_as=$name
  local -a vals=()
  { mapfile -d '' -t vals <"$1"; } 2>/dev/null
  if (( ${#vals[@]} != ${#KEPT_VARS[@]} + 1 )) || [[ ${vals[-1]} != "$KEPT_END" ]]; then return 1; fi
  for i in "${!KEPT_VARS[@]}"; do printf -v "${KEPT_VARS[i]}" '%s' "${vals[i]}"; done
  [[ $name == "$stamp-$session-"* && $now =~ ^[0-9]+$ && -n $KLEPSYDRA_DIR ]] || return 1
  apply_event || return 1
  settle "$1" "$told"
}

# FILE's event is on its card: the file goes, or waits for what apply_event has
# added to the TOLD fields there were in AFTER.
settle() { # file told
  local to name=${1##*/}
  if (( ${#AFTER[@]} > $2 )); then
    to=$KEPT/after.$$.${name#after.*.}
    mv -f -- "$1" "$to" 2>/dev/null && { AFTER[-1]=$to; return 0; }
  fi
  rm -f -- "${1:?}"
}

# Applies the kept events from before stamp UPTO (all when empty), oldest
# first: session OWN's until the real time OWN_UNTIL, others' until
# OTHERS_UNTIL. Says in own_left whether it left one of OWN's. One whose hook
# can no longer be waiting is counted in LATE, by its age. One that cannot be
# applied goes at that age too (BAD).
drain_kept() { # upto own own_until others_until
  local f name at sid age pid
  own_left=0
  for f in "${KEPT:-/nonexistent}"/*; do
    name=${f##*/} pid=""
    [[ $name =~ ^after\.([0-9]+)\. ]] && pid=${BASH_REMATCH[1]} name=${name#after.*.}
    [[ $name =~ $KEPT_RE && -f $f && ! -L $f && $f != "$kept_file" ]] || continue
    at=${BASH_REMATCH[1]} sid=${BASH_REMATCH[2]}
    [[ -z $1 || $at < $1 ]] || continue
    clock_us
    age=$(( 10#$REPLY + skew - 10#$at ))
    # Its hook is at it, unless that number is another process's by now.
    [[ -n $pid ]] && (( age < 600000000 )) && kill -0 "$pid" 2>/dev/null && continue
    if [[ $sid == "$2" ]]; then
      (( REPLY < $3 )) || { own_left=1; continue; }
    else
      (( REPLY < $4 )) || continue
    fi
    if apply_kept "$f"; then
      [[ -z $pid ]] && (( age > LOCK_WAIT_S * 1000000 )) && LATE+=("$(( age / 1000000 ))")
    elif (( age > LOCK_WAIT_S * 1000000 )); then
      rm -f -- "${f:?}"
      BAD+=("$name")
    fi
  done
  return 0
}
# --- end kept events ---

# One event on its session's card, under the fleet lock, from main's variables
# (or a kept event's). What must wait until the lock is let go goes to AFTER.
# Fails when the card is there and cannot be read.
apply_event() {
  local fleet=$KLEPSYDRA_DIR/fleet file old="" new="" face="" cleared="" cleared_face="" cleared_orch="" cleared_sid="" old_git="" where_gone=false
  file=$fleet/$session.json
  if [[ -f $file ]]; then
    # A record that cannot be opened is left alone: starting it over would lose
    # its face. A damaged one is started over with the face its text still names.
    { old=$(<"$file"); } 2>/dev/null || return 1
  fi
  # Written already, by a hook that ended before it removed the file: only what came after the write is still to do.
  local again=$written
  [[ -n $kept_as && $old == *"\"$kept_as\""* ]] && again=1
  # The session this one follows in its process: a /clear takes its Remote
  # Control link, the orchestrator its face, and one started by hand, who has no
  # name to go by, the role, while that session is on record. Looked up at any
  # start but a process's first, and at events that land before the start.
  local follows=0 cast=0
  # Only a session with no face yet asks (a test over 9P costs ms, every event).
  [[ $old != *'"face":"'* && -n $CAST && -r $CAST ]] && cast=1
  if [[ $event == SessionStart && $source == clear ]]; then follows=1
  elif [[ $event != SessionEnd && $source != startup && $old != *'"face":"'* && $helper == 0 && ( $cast == 1 || $agent == heph ) ]]; then
    [[ -z $agent || ( $agent == heph && $launched_as != "$session" ) ]] && follows=1
  fi
  if (( follows )); then
    IFS=$'\x1f' read -r cleared cleared_face cleared_sid cleared_orch < <(cleared_link "$fleet" "$found_pid" "$found_start" "$session")
    [[ $cleared_face == "?" ]] && cleared_face=""
    [[ -z $agent && $helper == 0 && $cleared_orch == true && -n $orch_sid && $cleared_sid == "$orch_sid" ]] && orchestrator=true
    [[ $event == SessionStart && $source == clear ]] || cleared="" cleared_sid=""
  fi
  # One started by hand stays it on later events, in his pane before
  # orchestrator.session names the new session.
  if [[ -z $agent && $orchestrator == false && $helper == 0 && -n $orch_sid && -n $tmux_pane && $orch_pane == "$tmux_pane" && $old == *'"orchestrator":true'* ]]; then
    orchestrator=true
  fi
  # The session's face, under the lock, so two starting together never take one.
  # Hooks land out of order: an event that creates the record without being its
  # start leaves the face to the next event, so a /clear is known by then.
  if [[ $old != *'"face":"'* && $event != SessionEnd && ( $event == SessionStart || -n $old ) && ( $cast == 1 || $orchestrator == true ) ]]; then
    local clear_pane="" succeeds=""
    (( follows )) && [[ -z $cleared_face ]] && clear_pane=$tmux_pane
    [[ $agent == heph && $takes_over =~ ^[0-9a-f-]{36}$ ]] && succeeds=$takes_over
    if [[ $orchestrator == true && $agent == heph && $launched_as == "$session" && -z $cleared_face ]] && reserved_face "$told_face"; then
      face=$told_face # the face the launch told him (face_now)
    else
      face=$(allocate_face "$fleet" "$session" "$now" "$orchestrator" "$(face_hint)" "$cleared_face" "$clear_pane" "$succeeds")
    fi
  fi
  # The git dir the file last named (an escaped path is not read): gone means the checkout was removed.
  [[ $old =~ \"git\":\"(/[^\"\\]*)\" ]] && old_git=${BASH_REMATCH[1]}
  [[ -n $old_git && ! -e $old_git ]] && where_gone=true
  # A session with no name yet is named after its brief's first line (or,
  # in jq below, its worktree's branch), never a number.
  local brief_title="" brief_file="" brief_here="" reg_p
  if [[ $prompt =~ ^[[:space:]]*Read\ your\ brief\ at\ ([^[:space:]]+) ]]; then
    brief_file=${BASH_REMATCH[1]} brief_here=1
  elif [[ $old == *'"name":"'* ]]; then :
  elif [[ $prompt =~ Read\ your\ brief\ at\ ([^[:space:]]+) ]]; then
    brief_file=${BASH_REMATCH[1]}
  elif [[ -n $tmux_pane && -r $reg ]]; then
    while IFS=$'\t' read -r reg_p _ brief_file _; do
      [[ $reg_p == "$tmux_pane" ]] && break
      brief_file=""
    done <"$reg" 2>/dev/null
  fi
  ((${#brief_file} > 4096)) && brief_file="" # no path (PATH_MAX), and the trims below are slow on a long word
  brief_file=${brief_file#[\`\"\']}
  [[ $brief_file == ~* ]] && brief_file="${HOME:-}${brief_file#\~}"
  # A path at a sentence's end or in quotes: a few characters at most, as the fleet's lock is held.
  local _trim
  for _trim in 1 2 3 4; do
    [[ $brief_file == *[.,\;:\`\"\'\)] && ! -e $brief_file ]] || break
    brief_file=${brief_file%?}
  done
  if [[ -n $brief_file && -f $brief_file ]]; then
    # Its first line, never more: a title is short, and the fleet's lock is held.
    { IFS= read -r -n 1000 brief_title <"$brief_file"; } 2>/dev/null
    [[ $brief_title =~ ^---[[:space:]]*$ ]] && brief_title="" # front matter
    brief_title=${brief_title#"${brief_title%%[!#]*}"}
    brief_title=${brief_title# }
    brief_title=${brief_title#Task: }
    brief_title=${brief_title#"${brief_title%%[![:space:]]*}"}
    brief_title=${brief_title%"${brief_title##*[![:space:]]}"}
  fi
  # The old file and the transcript's lines hold what was said: they go in through file descriptors, since any user
  # may read a command line.
  local failed=0
  clock_us
  (( again )) || new=$(printf '%s' "$input" | jq -c --rawfile old /dev/fd/3 --argjson now "$now" --argjson us "$((10#$stamp))" --argjson clock "$(( 10#$REPLY + skew ))" --arg kept_as "$kept_as" --argjson chars "$PROMPT_CHARS" --argjson whole "$MESSAGE_CHARS" --argjson bg_max "$BACKGROUND_MAX" --argjson stopped_ttl "$STOPPED_TTL" --argjson places_max "$HELPER_PLACES_MAX" --argjson shipped "$([[ -n $ships ]] && echo true || echo false)" \
    --arg repo "$where_repo" --arg worktree "$where_worktree" --arg branch "$where_branch" --arg brief_title "$brief_title" --arg brief_here "$brief_here" \
    --arg git "$where_git" --argjson where_gone "$where_gone" --arg by "$by" --arg dir "$where_dir" --arg gh "$where_remote" \
    --arg tmux_socket "$tmux_socket" --arg tmux_pane "$tmux_pane" --arg boot "$host_boot" --arg distro "$host_distro" \
    --arg face "$face" --arg pid "$found_pid" --arg start "$found_start" --rawfile remote /dev/fd/4 --arg cleared "$cleared" --argjson account "$account" --arg live "$live" \
    --arg fleet_agent "$agent" --argjson orchestrator "$orchestrator" \
    --arg call_tokens "$call_tokens" \
    "$APPLY" 3<<<"$old" 4<<<"$remote" 2>/dev/null) || new="" failed=1
  # A cast newer than this session's file: the theme changed under it. The
  # file's time is moved past the cast's, so one switch recolours it once.
  local recolour=0
  if [[ ${tmux_socket##*/} == klepsydra && -n $tmux_pane && -f $file && -n $CAST && $CAST -nt $file ]]; then recolour=1; fi
  if [[ -n $new ]]; then
    write_atomic "$file" "$new"
    # The wall's Clear hid this card until its session was heard from (clear.rs);
    # its end is no sign of life.
    [[ $event != SessionEnd && -e $fleet/$session.cleared ]] && rm -f -- "$fleet/${session:?}.cleared"
  fi
  (( recolour )) && touch -c -- "$file" 2>/dev/null
  history_lines
  # Only a start, a face just given or a new theme touches the window.
  local worn_face="" watch=0
  if [[ $event == SessionStart || -n $face ]]; then recolour=1; fi
  (( recolour )) && worn_face=$(file_face "${new:-$old}")
  [[ $event == PermissionRequest && -n $tmux_pane && $ask_watch == 1 && ${new:-$old} == *'"state":"needs_you"'* ]] && watch=1
  # A start or end that a newer one has overtaken is not the registry's to hear: a late end would
  # record a running agent as finished, and a late start would drop a finish.
  local heard=""
  if [[ $event == SessionEnd || ( $event == SessionStart && $source != compact ) ]]; then
    heard=$event
    if (( ! failed )); then
      case $event:${new:-$old} in
        SessionStart:*'"state":"ended"'*) heard="" ;;
        SessionEnd:*'"state":"ended"'*) ;;
        SessionEnd:?*) heard="" ;;
      esac
    fi
  fi
  if [[ -n $heard || -n $worn_face ]] || (( watch )); then
    AFTER+=("$orch_state" "$heard" "$session" "$source" "$input" "$cleared_sid" "$tmux_socket" "$tmux_pane" "$watch" "$worn_face" "")
  fi
  return 0
}

# What apply_event left for after the lock: tmux can hang for its timeout, and
# no other hook may wait on it.
after_events() {
  local tmux_socket tmux_pane
  set -- "${AFTER[@]}"
  while (( $# >= 11 )); do
    tmux_socket=$7 tmux_pane=$8
    fleet_registry_event "$1" "$2" "$3" "$4" "$5" "$6"
    # A permission prompt in a tmux pane gets a watcher for its answer,
    # started after the lock is let go: a child holding its fd would keep it.
    (( $9 )) && setsid -f bash "${BASH_SOURCE[0]}" watch-ask "$3" </dev/null >/dev/null 2>&1
    [[ -n ${10} ]] && colour_window "${10}"
    [[ -z ${11} ]] || rm -f -- "${11:?}"
    shift 11
  done
  AFTER=()
}

# What became of the kept events, for the log. After the lock too.
kept_lines() {
  if (( ${#LATE[@]} )); then
    flog INFO "events kept while the fleet lock was busy are on their cards now" event=fleet.hook.applied_late count:="${#LATE[@]}" oldest_s:="${LATE[0]}" &
  fi
  if (( ${#BAD[@]} )); then
    flog WARN "a kept event could not be put on its card; removed" event=fleet.hook.kept_unusable count:="${#BAD[@]}" name="${BAD[0]}" &
  fi
  return 0
}

main() {
  local input fields session event cwd edited transcript source tool_s tool_note call_s git_call=0 now stamp began lock by=cwd remote="" account=null engine="" call_tokens="" prompt="" kept_file="" kept_as="" written=0 skew=0 own_left=0
  local -a AFTER=() LATE=() BAD=()
  hook_clock
  input=$(cat)
  local program
  pick_fields
  fields=$(printf '%s' "$input" | jq -r --argjson tool_ms "$TOOL_WAIT_MS" "$program" 2>/dev/null) || return 0
  IFS=$'\x1f' read -r session event cwd edited transcript source engine prompt tool_s tool_note call_s <<<"$fields"
  [[ $session =~ $UUID_RE && " $EVENTS " == *" $event "* ]] || return 0

  git_where "$cwd"
  if [[ -n $edited ]]; then
    by=edit
    git_where "${edited%/*}"
    # A memory or plan file outside every repo says nothing about where work is.
    (( where_bare )) && where_repo=""
  fi
  local live=""
  if claude_ancestor "${KLEPSYDRA_PID:-$$}"; then
    live=$(live_shells "$found_pid" "${KLEPSYDRA_PID:-$$}")
  fi

  host_facts
  tmux_facts
  # A helper is a session some agent's shell started: under the agent's process,
  # or detached from it. It inherits the agent's name, voice and pane, and is
  # neither in that pane (live_session, the registry, the window's colour) nor
  # the orchestrator. Only the process launch.sh started has its session id
  # (KLEPSYDRA_SESSION) on its command line, through every /clear, /resume and
  # /branch. With no process found the name decides, as it did before.
  local launched_as=${KLEPSYDRA_SESSION:-} helper=0
  [[ $launched_as =~ $UUID_RE ]] || launched_as=$session
  if [[ -n $found_pid ]] && nested_claude "$found_pid"; then helper=1
  elif [[ -n $found_pid && $launched_as != "$session" ]]; then
    started_with "$found_pid" "$launched_as" || helper=1
  fi
  (( helper )) && tmux_socket="" tmux_pane=""
  # Who the session is in the fleet: the agent name launch.sh starts it
  # with, and whether it is the orchestrator. Started as "heph" (a move, a
  # recovery; launch.sh starts a face's name as heph) it is. So is the session on
  # record in orchestrator.session whatever its name; started as any other agent
  # (a headless job named athena too) it is not. Otherwise a /clear in the
  # orchestrator's pane; a tmux restart reuses pane ids, so the pane alone says
  # so only while no session is on record.
  local agent=${KLEPSYDRA_AGENT:-} orchestrator=false orch_pane="" orch_sid=""
  local orch_state=${FLEET_STATE:-${HOME:-}/.local/state/fleet-orchestrator}
  local reg=${REGISTRY:-$orch_state/panes.tsv} told_face=${KERYX_VOICE:-} takes_over=${KLEPSYDRA_SUCCEEDS:-} ask_watch=${KLEPSYDRA_ASK_WATCH:-1}
  [[ $agent =~ ^[A-Za-z0-9._-]{1,64}$ ]] || agent=""
  { read -r orch_sid <"$orch_state/orchestrator.session"; } 2>/dev/null
  { read -r orch_pane <"$orch_state/orchestrator.pane"; } 2>/dev/null
  if (( helper )); then
    orchestrator=false
  elif [[ $agent == heph ]]; then
    orchestrator=true
  elif [[ -n $orch_sid && $orch_sid == "$session" ]]; then
    # On record as the orchestrator: that wins over a worker's launch name.
    orchestrator=true
  elif [[ -n $agent ]]; then
    orchestrator=false
  elif [[ ${tmux_socket##*/} == "${KLEPSYDRA_TMUX_SOCKET:-klepsydra}" && -n $tmux_pane ]]; then
    if [[ -n $orch_sid ]]; then
      [[ $event == SessionStart && $source == clear && $orch_pane == "$tmux_pane" ]] && orchestrator=true
    else
      [[ $orch_pane == "$tmux_pane" ]] && orchestrator=true
    fi
  fi
  [[ -n ${KLEPSYDRA_DIR:-} ]] || return 0
  mkdir -p "$KLEPSYDRA_DIR/fleet" 2>/dev/null || return 0
  # Read before the lock: no other session waits on this one's transcript.
  [[ $event == SessionEnd ]] || remote=$(remote_lines "$transcript")
  [[ $event == Stop ]] && call_tokens=$(context_tokens "$transcript")
  # The account the session runs on, named as the statusLine names it, from
  # the global config CLAUDE_CONFIG_DIR picks: at its start and each prompt.
  if [[ $event == SessionStart || $event == UserPromptSubmit ]]; then
    if [[ $engine == "agy" ]]; then
      account='{"id":"agy-primary","label":"Google AI Pro"}'
    elif [[ $engine == "copilot" ]]; then
      account='{"id":"copilot-primary","label":"GitHub Copilot"}'
    else
      account=$(jq -cn 'first(inputs) | (.oauthAccount | objects) // {}
        | select(.accountUuid | strings | test("^[0-9A-Za-z-]{1,64}$"))
        | {id: .accountUuid, label: (if .organizationType == "claude_team"
            then ((.organizationName | strings | gsub("[\u0001-\u001f\u007f-\u009f]"; "") | select(length > 0) | .[0:80]) // "Team") else "Personal" end)}' \
        "${CLAUDE_CONFIG_DIR:-${HOME:-}}/.claude.json" 2>/dev/null) || account=""
      [[ -n $account ]] || account=null
    fi
  fi
  [[ -n $LOCK ]] || return 0
  # The commits and pushes a git call made, read before the lock: the reflogs
  # need no lock, and other sessions' hooks wait on it.
  # Only the session folder's repo: a git -C DIR or cd DIR call elsewhere is
  # not read.
  local ships="" repo=""
  if (( git_call )) && [[ $call_s =~ ^[0-9]{1,7}$ ]]; then
    [[ $where_repo =~ ^[A-Za-z0-9._-]{1,100}$ ]] && repo=$where_repo
    reflog_ships "$where_git" "$now" "$call_s"
  fi
  { exec {lock}>>"$LOCK"; } 2>/dev/null || { lock_trace "cannot open $LOCK"; return 0; }
  if ! flock -n "$lock"; then
    local ms
    clock_us
    ms=$REPLY
    keep_event
    # Keeping it is part of the wait, so no hook takes longer for it.
    clock_us
    ms=$(( LOCK_WAIT_S * 1000 - (REPLY - ms) / 1000 ))
    (( ms >= 1 && ms <= LOCK_WAIT_S * 1000 )) || ms=1 # too late, or a clock set meanwhile
    printf -v ms '%d.%03d' "$(( ms / 1000 ))" "$(( ms % 1000 ))"
    if ! LC_ALL=C flock -w "$ms" "$lock"; then
      { exec {lock}>&-; } 2>/dev/null
      if [[ -n $kept_file ]]; then
        flog WARN "the fleet lock stayed busy; the event is kept for the next hook or resume pass" event=fleet.hook.kept hook="$event" session_id="$session" waited_s:="$LOCK_WAIT_S" &
      else
        flog ERROR "the fleet lock stayed busy and the event could not be kept; it is lost" event=fleet.hook.lost hook="$event" session_id="$session" waited_s:="$LOCK_WAIT_S" &
      fi
      return 0
    fi
  fi
  # agy and Copilot wait for their hook: other sessions' events are left to the next.
  local others=$(( began + KEPT_OTHERS_US ))
  [[ -z $engine || $engine == claude ]] || others=0
  drain_kept "$stamp" "$session" "$(( began + KEPT_OWN_US ))" "$others"
  if (( own_left )) && { [[ -n $kept_file ]] || keep_event; }; then
    : # no time for all its older ones: it waits behind them
  elif [[ -z $kept_file || -e $kept_file ]]; then # one whose file is gone was applied by a hook that held the lock
    local told=${#AFTER[@]}
    apply_event
    [[ -z $kept_file ]] || settle "$kept_file" "$told"
  fi
  if [[ $event == SessionStart ]]; then
    mark_gone "$KLEPSYDRA_DIR" "$now" "$session"
    prune_hourly "$PRUNE_STAMP" prune_fleet "$KLEPSYDRA_DIR" "$now"
  fi
  { exec {lock}>&-; } 2>/dev/null
  after_events
  kept_lines
  return 0
}

# `klepsydra-fleet.sh mark-gone`: put the kept events on their cards, then mark
# any non-ended session whose engine process is no longer alive (a closed or
# respawned pane for an engine with no SessionEnd hook). Runs under the fleet
# lock on every resume pass.
mark_gone_cmd() {
  local now stamp began lock kept_file="" skew=0 own_left=0 f name
  local -a AFTER=() LATE=() BAD=()
  [[ -n ${KLEPSYDRA_DIR:-} && -n $LOCK ]] || return 0
  hook_clock
  host_facts
  { exec {lock}>>"$LOCK"; } 2>/dev/null || { lock_trace "cannot open $LOCK"; return 0; }
  if ! flock -w "$LOCK_WAIT_S" "$lock"; then
    { exec {lock}>&-; } 2>/dev/null
    flog WARN "the fleet lock stayed busy; the next pass looks for ended sessions" event=fleet.hook.mark_gone_skipped waited_s:="$LOCK_WAIT_S"
    return 0
  fi
  clock_us
  drain_kept "" "" 0 "$(( REPLY + KEPT_OWN_US ))"
  # What a hook that ended while it wrote left: no event, and nobody's any more.
  for f in "${KEPT:-/nonexistent}"/.[0-9]*; do
    name=${f##*/.}
    [[ $name =~ $KEPT_RE && -f $f && ! -L $f ]] && (( 10#$stamp - 10#${BASH_REMATCH[1]} > 60000000 )) && rm -f -- "${f:?}"
  done
  mark_gone "$KLEPSYDRA_DIR" "$now" ""
  { exec {lock}>&-; } 2>/dev/null
  after_events
  kept_lines
  return 0
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  if [[ ${1:-} == queue || ${1:-} == needs ]]; then
    queue_cmd "$@"
    exit
  fi
  if [[ ${1:-} == face ]]; then
    face_now "${2:-}" "${3:-}"
    exit 0
  fi
  if [[ ${1:-} == watch-ask ]]; then
    (watch_ask "${2:-}") >/dev/null 2>&1
    exit 0
  fi
  if [[ ${1:-} == mark-gone ]]; then
    (mark_gone_cmd) >/dev/null 2>&1
    exit 0
  fi
  (main) >/dev/null 2>&1 # a subshell, so no failure inside can end this shell non-zero
  exit 0
fi
