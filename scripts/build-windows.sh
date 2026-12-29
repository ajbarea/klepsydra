#!/usr/bin/env bash
# Builds the Windows binary. Source of truth stays in the WSL repo; Cargo runs
# against a native NTFS staging copy, because building on a \\wsl$ UNC path is
# slow and prone to link failures. The staging target/ dir persists, so repeat
# builds are incremental. KLEPSYDRA_STAGE names the staging folder (default
# klepsydra-build), so a branch can build in a folder of its own. With --check
# it runs clippy and the tests there instead, for the code that compiles only
# on Windows.
set -euo pipefail

# A stage name; it never ends in a dot, which Windows strips from a folder name.
STAGE_NAME_RE='^klepsydra-build(-[A-Za-z0-9._]*[A-Za-z0-9_])?$'

# Refuses a stage name or folder that rsync --delete must never touch.
check_stage() { # NAME DIR [REPO]
  local name=$1 dir=$2
  if [[ ! $name =~ $STAGE_NAME_RE ]]; then
    echo "KLEPSYDRA_STAGE must be klepsydra-build or klepsydra-build-<name>: $name" >&2
    return 2
  fi
  # rsync writes through a symlinked stage into its target, which may be another checkout.
  if [[ -L $dir ]]; then
    echo "$dir is a symlink; refusing to mirror into it." >&2
    return 2
  fi
  if [[ -d $dir && -n $(ls -A "$dir") && ! -f $dir/src-tauri/Cargo.toml ]]; then
    echo "$dir is not empty and is not a klepsydra stage; refusing to mirror into it." >&2
    return 2
  fi
  # A checkout is never a stage (is_checkout). A stage an older copy made from a
  # worktree carries that worktree's .git file, which is shown to belong elsewhere.
  if is_checkout "$dir" "${3:-}"; then
    echo "$dir is a git checkout, or git cannot say it is not; refusing to mirror into it." >&2
    echo "If it is an old stage, delete its .git file and run the build again." >&2
    return 2
  fi
}

# Whether DIR is itself a git checkout, or git cannot show it is not. Git calls a
# worktree live when its repository's worktrees/<id>/gitdir points back at it, so
# that is asked first, of every repository the .git names, whatever its line
# says. Only a regular .git file can then pass, as a stale copy: one git reads as
# another worktree's (whose repository points back at that one), or one exact
# line naming a gitdir that is gone. A clone, a live, moved or hand-edited
# worktree, a submodule, a .git link or anything unclear refuses.
is_checkout() { # DIR [REPO]
  [[ -e $1/.git || -L $1/.git ]] || return 1
  git_is_live "$@"
}

# The same, for a DIR in which a .git was seen (fleet/stages.py looks for itself).
git_is_live() { # DIR [REPO]
  local dir=$1 text named p gd common back other asked=()
  [[ -f $dir/.git && ! -L $dir/.git ]] || return 0
  command -v git >/dev/null || return 0
  # The repository being built: a worktree of it at DIR is live whatever its .git says.
  if [[ -n ${2:-} ]] && common=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR \
    git -C "$2" rev-parse --path-format=absolute --git-common-dir 2>/dev/null); then
    points_back_once "$common" "$dir/.git" && return 0
  fi
  text=$(cat -- "$dir/.git" 2>/dev/null) || return 0
  named=${text#gitdir: }
  [[ $named == /* ]] || named=$dir/$named
  # Every repository on the line's path (a folder holding worktrees/, or its .git).
  p=$named
  while [[ $p == /?* ]]; do
    p=${p%/*}
    [[ -d $p/worktrees ]] && points_back_once "$p" "$dir/.git" && return 0
    [[ -d $p/.git/worktrees ]] && points_back_once "$p/.git" "$dir/.git" && return 0
  done
  if gd=$(git_dir_of "$dir/.git"); then
    common=$(env -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR GIT_DIR="$dir/.git" \
      git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 0
    points_back_once "$common" "$dir/.git" && return 0
    IFS= read -r back <"$gd/gitdir" 2>/dev/null || return 0
    [[ $back == /* ]] || back=$gd/$back
    [[ -f $back && ! $back -ef $dir/.git ]] || return 0
    other=$(git_dir_of "$back") || return 0
    [[ $other -ef $gd ]] && return 1
    return 0
  fi
  [[ $text == "gitdir: /"* && $named != *[$'\r\n\t ']* && ! -e $named ]] && return 1
  return 0
}

# Whether a worktree of the repository at COMMON points back at DOTGIT.
points_back() { # COMMON DOTGIT
  local admin back
  for admin in "$1"/worktrees/*/; do
    admin=${admin%/}
    [[ -f $admin/gitdir ]] || continue
    back=""
    { IFS= read -r back || [[ -n $back ]]; } <"$admin/gitdir" || continue
    back=${back%$'\r'}
    [[ $back == /* ]] || back=$admin/$back
    [[ $back -ef $2 ]] && return 0
  done
  return 1
}

# points_back, once per repository within one is_checkout (its asked list).
points_back_once() { # COMMON DOTGIT
  local seen
  for seen in "${asked[@]}"; do [[ $seen -ef $1 ]] && return 1; done
  asked+=("$1")
  points_back "$1" "$2"
}

# The repository a .git file or folder names, as git reads that very one: GIT_DIR
# set to it, so git never searches (an empty .git folder or a dangling link would
# otherwise send it up to an enclosing checkout).
git_dir_of() { # DOTGIT
  env -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR GIT_DIR="$1" \
    git rev-parse --path-format=absolute --git-dir 2>/dev/null
}

# Refuses a repo and stage nested either way: rsync --delete would wipe the repo
# from under itself, or copy the stage into itself. Both paths come resolved;
# folders are compared as folders (-ef), since /mnt/c ignores case.
check_nesting() { # REPO STAGE
  local repo=$1 stage=$2
  if within "$stage" "$repo" || within "$repo" "$stage"; then
    echo "build-windows: the stage $stage and the repo $repo are nested; refusing." >&2
    return 2
  fi
}

# Whether PATH is FOLDER or lies under it: by name, or by identity for each of
# PATH's folders that exists.
within() { # PATH FOLDER
  local p=$1
  [[ $p/ == "$2"/* ]] && return 0
  while [[ -n $p ]]; do
    [[ -e $p && $p -ef $2 ]] && return 0
    p=${p%/*}
  done
  return 1
}

# Returns the anchored PowerShell filter matching this stage folder on command lines.
stage_filter() {
  local stage_target=$1
  cat <<END
\$_.CommandLine -match ('(?i)' + [regex]::Escape('$stage_target') + '(?=[\\\\/"'']|$)')
END
}

# Accepts only a Windows stage path the stop and a cd can use safely, matched
# whole by one anchored pattern: absolute (a drive, or \\wsl.localhost\ or
# \\wsl$\), every part plain ASCII letters, digits, space, dot, dash or
# underscore and not ending in a dot or space (so no quote, newline, . or ..),
# the last part the stage name. Anything else is refused, never stopped.
STAGE_WIN_RE='^([A-Za-z]:|\\\\wsl(\.localhost|\$))(\\[A-Za-z0-9 ._-]*[A-Za-z0-9_-])+$'
check_stage_win() { # NAME WINPATH
  local LC_ALL=C name=$1 win=$2
  [[ $name =~ $STAGE_NAME_RE && $win =~ $STAGE_WIN_RE && ${win##*\\} == "$name" ]] && return 0
  echo "build-windows: refusing Windows stage path '$2' for stage $name" >&2
  return 2
}

# Stops any Windows process whose command line targets this stage folder.
stop_windows_stage_processes() {
  local name=$1 stage_target=$2
  check_stage_win "$name" "$stage_target" || return 2
  timeout -k 5s 15s powershell.exe -NoProfile -Command \
    "$(stop_script 'Get-CimInstance Win32_Process' "$stage_target")" 2>/dev/null || true
}

# Prints the PowerShell that stops each process from source $1 whose command
# line targets stage $2. Stop by -Id: piped whole, a Win32_Process binds its
# Name ("cargo.exe") to -Name, which matches no process, so nothing stops.
stop_script() {
  # shellcheck disable=SC2016 # PowerShell source: $ variables reach pwsh unexpanded.
  printf '%s | Where-Object { $_.ProcessId -ne $PID -and %s } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n' \
    "$1" "$(stage_filter "$2")"
}

# Runs powershell under a time limit, stopping stage processes on timeout:
# FLEET_WINBUILD_TIMEOUT_S (1800) for --check, FLEET_WINBUILD_BUILD_TIMEOUT_S
# (3600) for the release build, whose first run in a new stage starts cold.
# The run waits in the background, so a TERM or Ctrl-C reaches the trap at once.
run_powershell() {
  local timeout_s default=1800
  if [[ ${check_mode:-0} == 1 ]]; then
    timeout_s=${FLEET_WINBUILD_TIMEOUT_S:-1800}
  else
    timeout_s=${FLEET_WINBUILD_BUILD_TIMEOUT_S:-3600} default=3600
  fi
  if [[ ! $timeout_s =~ ^[0-9]+$ ]] || (( timeout_s <= 0 )); then
    timeout_s=$default
  fi
  local min=$(( (timeout_s + 59) / 60 ))
  local stage=${stage_name:-${KLEPSYDRA_STAGE:-klepsydra-build}}
  local win=${stage_win:-C:\\Users\\$USER\\$stage}

  local rc=0
  timeout --foreground -k 10s "${timeout_s}s" powershell.exe "$@" &
  run_pid=$!
  wait "$run_pid" || rc=$?
  run_pid=""

  if (( rc == 124 || rc == 137 )); then
    cleaned_up=1
    stop_windows_stage_processes "$stage" "$win"
    if [[ ${check_mode:-0} == 1 ]]; then
      echo "build-windows: hung after $min min; skip the local Windows check, CI windows-latest covers it" >&2
    else
      echo "build-windows: hung after $min min" >&2
    fi
    return 1
  fi

  return "$rc"
}

# Sourced by scripts/test_build_windows.sh for the check alone.
[[ ${BASH_SOURCE[0]} != "$0" ]] && return 0

repo=$(cd "$(dirname "$0")/.." && pwd -P)
stage_name=${KLEPSYDRA_STAGE:-klepsydra-build}
stage_root=$(realpath -m -- "${KLEPSYDRA_STAGE_ROOT:-/mnt/c/Users/$USER}")
stage="${stage_root%/}/$stage_name"
check_stage "$stage_name" "$stage" "$repo" || exit 2
check_nesting "$repo" "$stage" || exit 2

# The Windows path of the stage, derived from the stage itself, never given.
if [[ -n ${KLEPSYDRA_STAGE_ROOT:-} ]]; then
  stage_win=$(wslpath -w "$stage" 2>/dev/null) || {
    echo "build-windows: wslpath cannot map $stage to a Windows path" >&2
    exit 2
  }
else
  stage_win="C:\\Users\\$USER\\$stage_name"
fi
check_stage_win "$stage_name" "$stage_win" || exit 2

cleaned_up=0
build_log=""
run_pid=""

on_signal() {
  local sig=$1
  # The run, and any job a signal caught before its pid was recorded.
  local job
  for job in $run_pid $(jobs -p); do
    kill -TERM "$job" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  if (( cleaned_up == 0 )); then
    cleaned_up=1
    stop_windows_stage_processes "$stage_name" "$stage_win"
  fi
  [[ -n ${build_log:-} && -f $build_log ]] && rm -f "$build_log"
  exit "$sig"
}
trap 'on_signal 130' INT
trap 'on_signal 143' TERM
trap '[[ -n ${build_log:-} && -f $build_log ]] && rm -f "$build_log"' EXIT

# The commit of main this app will hold, for its What's new (#950): read before the copy, since
# the stage has no .git and a pull during a build must not be claimed. It asks GitHub, so it
# runs before the checks below, never between them and rsync, and waits as run_powershell does.
# Under timeout, which passes a stop on to everything it started.
built=""
if [[ ${1:-} != --check ]]; then
  build_log=$(mktemp)
  timeout -k 5s 180s bash "$repo/scripts/built-stamp.sh" "$repo" >"$build_log" &
  run_pid=$!
  wait "$run_pid" || true
  run_pid=""
  built=$(<"$build_log")
  rm -f "$build_log"
fi

mkdir -p "$stage"
# Every check again where rsync uses the stage: nothing may have changed it since.
check_stage "$stage_name" "$stage" "$repo" || exit 2
check_nesting "$repo" "$stage" || exit 2
# A .git file an older copy brought from a worktree points git at that worktree;
# check_stage has shown it is not a checkout.
if [[ -f $stage/.git ]]; then rm -f -- "$stage/.git"; fi
# Everything except build output and VCS (a .git folder, or a worktree's .git
# file); target/ and node_modules/ stay put.
rsync -a --delete \
  --exclude 'src-tauri/target/' --exclude 'node_modules/' --exclude '.git' \
  --exclude 'src/dev-fixture.json' --exclude 'src/dev-fleet.json' --exclude '.claude/' \
  "$repo"/ "$stage"/
# The branch it was copied from, for `fleet tidy report`; empty for a bare commit.
env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR \
  git -C "$repo" symbolic-ref -q --short HEAD >"$stage/.klepsydra-stage" 2>/dev/null || true

# WSL builds its Windows PATH at startup, so tools installed since then are
# missing from any powershell.exe we spawn. Put them back explicitly.
# shellcheck disable=SC2016  # PowerShell source: $env: must reach pwsh unexpanded.
tools='$env:Path = "C:\\Program Files\\nodejs;$env:USERPROFILE\\.cargo\\bin;" + $env:Path'

if [[ ${1:-} == --check ]]; then
  check_mode=1
  echo "==> cargo clippy and cargo test, on Windows"
  run_powershell -NoProfile -Command "$tools; cd '$stage_win\\src-tauri'; cargo clippy --workspace --all-targets -- -D warnings; if (\$LASTEXITCODE) { exit \$LASTEXITCODE }; cargo test --workspace; exit \$LASTEXITCODE"
  exit $?
fi

check_mode=0
echo "==> installing frontend tooling"
build_log=$(mktemp)
run_powershell -NoProfile -Command "$tools; cd '$stage_win'; npm install --no-fund --no-audit" >"$build_log" 2>&1 || {
  rc=$?
  tail -5 "$build_log"
  rm -f "$build_log"
  exit "$rc"
}
tail -5 "$build_log"
rm -f "$build_log"

echo "==> cargo tauri build"
build_log=$(mktemp)
run_powershell -NoProfile -Command "$tools; \$env:KLEPSYDRA_BUILT = '$built'; cd '$stage_win'; npx --yes tauri build" >"$build_log" 2>&1 || {
  rc=$?
  tail -60 "$build_log"
  rm -f "$build_log"
  exit "$rc"
}
tail -60 "$build_log"
rm -f "$build_log"

exe="$stage/src-tauri/target/release/klepsydra.exe"
if [[ -f "$exe" ]]; then
  echo
  printf 'built: %s\\src-tauri\\target\\release\\klepsydra.exe\n' "$stage_win"
  ls -la "$exe"
else
  echo "build did not produce klepsydra.exe" >&2
  exit 1
fi
