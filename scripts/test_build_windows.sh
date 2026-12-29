#!/usr/bin/env bash
# Tests for the Windows build's stage check. Run: bash scripts/test_build_windows.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
# No case may reach the real stage or real Windows, even one that forgets its
# own settings: every run of the build script defaults to these.
export KLEPSYDRA_STAGE_ROOT="$work/stage_root" PATH="$work/bin:$PATH"
# Nor the host's What's new, which a build brings up to date, nor GitHub for it.
export KLEPSYDRA_DIR="$work/data" FLEET_STATE="$work/state" FLEET_GH=false
# Git here reads no user or system config (a global worktree.useRelativePaths would
# change what a copied .git file names).
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
# Timeout and cleanup tests with a fake powershell.exe.
mkdir -p "$work/bin"
cat <<'EOF' > "$work/bin/powershell.exe"
#!/usr/bin/env bash
if [[ "$*" =~ Stop-Process ]]; then
  echo "$*" >> "${PWSH_LOG:-/dev/null}"
  exit 0
fi
[[ -n "${PWSH_ALL:-}" ]] && echo "$*" >>"$PWSH_ALL"
if [[ -n "${PWSH_EXIT:-}" ]]; then
  exit "$PWSH_EXIT"
fi
if [[ -n "${PWSH_IGNORE_TERM:-}" ]]; then
  trap '' TERM
fi
if [[ -n "${PWSH_SLEEP:-}" ]]; then
  exec sleep "$PWSH_SLEEP"
fi
EOF
chmod +x "$work/bin/powershell.exe"
# The stage's Windows path is derived by wslpath; this one names a fixed user.
# shellcheck disable=SC2016 # the fake's own source: it expands when it runs
printf '%s\n' '#!/usr/bin/env bash' 'printf "C:\\\\Users\\\\testuser\\\\%s\\n" "${2##*/}"' >"$work/bin/wslpath"
chmod +x "$work/bin/wslpath"
finished=0
# An exit before the summary names the command that failed, so CI never ends
# on a bare exit code (the build script it sources runs under set -e).
on_exit() {
  local rc=$?
  rm -rf -- "${work:?}"
  if ((finished == 0)); then
    printf 'FAIL test_build_windows.sh ended before the summary (exit %s) at line %s: %s\n' "$rc" "$err_line" "$err_cmd" >&2
    printf '::error file=scripts/test_build_windows.sh,line=%s::ended before the summary (exit %s): %s\n' "$err_line" "$rc" "$err_cmd"
    ((rc != 0)) || rc=1
  fi
  exit "$rc"
}
err_line='?' err_cmd='?'
trap 'err_line=$LINENO err_cmd=$BASH_COMMAND' ERR
trap on_exit EXIT
# shellcheck source=scripts/build-windows.sh
source "$here/build-windows.sh"
# The build script runs under set -e; the checks below must not inherit it.
set +e -uo pipefail
pass=0 fail=0

check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
    [[ -z ${GITHUB_ACTIONS:-} ]] ||
      printf '::error file=scripts/test_build_windows.sh,line=%s::FAIL %s: want %s, got %s\n' "${BASH_LINENO[0]}" "$name" "$want" "${got//$'\n'/ }"
  fi
}

verdict() { check_stage "$1" "${2:-$work/none}" >/dev/null 2>&1; echo $?; }
entries() { find "$1" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort | tr '\n' ' '; } # DIR
has_git() { if [[ -e $1/.git || -L $1/.git ]]; then echo 1; else echo 0; fi; } # DIR

for bad in . .. Documents "a'b" klepsydra-buildx "" "klepsydra-build-a b" "klepsydra-build-a;b"; do
  check "refuses '$bad'" "$(verdict "$bad")" 2
done
check "refuses a name ending in a dot" "$(verdict klepsydra-build-a.)" 2
for good in klepsydra-build klepsydra-build-launch klepsydra-build-v1.2_x; do
  check "accepts $good" "$(verdict "$good")" 0
done

mkdir -p "$work/other" "$work/stage/src-tauri" "$work/empty"
touch "$work/other/file" "$work/stage/src-tauri/Cargo.toml"
check "refuses a non-empty foreign folder" "$(verdict klepsydra-build "$work/other")" 2
check "accepts an existing stage" "$(verdict klepsydra-build "$work/stage")" 0
check "accepts an empty folder" "$(verdict klepsydra-build "$work/empty")" 0
ln -s "$work/stage" "$work/linked" && ln -s "$work/nowhere" "$work/dangling"
check "refuses a stage that is a symlink to a checkout" "$(verdict klepsydra-build "$work/linked")" 2
check "refuses a stage that is a dangling symlink" "$(verdict klepsydra-build "$work/dangling")" 2
# End to end: a default-named stage linked to another checkout is refused before rsync.
mkdir -p "$work/decoy/src-tauri" "$work/stage_root"
touch "$work/decoy/src-tauri/Cargo.toml" "$work/decoy/keep-me"
ln -s "$work/decoy" "$work/stage_root/klepsydra-build"
rc_link=0
err_link=$(KLEPSYDRA_STAGE=klepsydra-build timeout -k 2s 10s bash "$here/build-windows.sh" --check 2>&1 >/dev/null) || rc_link=$?
check "the build refuses a symlinked stage and leaves its target alone" "$rc_link $(ls "$work/decoy")" "2 keep-me
src-tauri"
check "the symlink refusal names the link" "$(grep -c 'is a symlink; refusing' <<<"$err_link")" 1
rm "$work/stage_root/klepsydra-build"
# A clone at the stage path is refused; a stage holding a worktree's old .git file is not.
mkdir -p "$work/clone/.git" "$work/clone/src-tauri" "$work/gitfile/src-tauri"
touch "$work/clone/src-tauri/Cargo.toml" "$work/gitfile/src-tauri/Cargo.toml"
echo "gitdir: /nowhere" >"$work/gitfile/.git"
check "refuses a git clone at the stage path" "$(verdict klepsydra-build "$work/clone")" 2
check "accepts a stage holding an old .git file" "$(verdict klepsydra-build "$work/gitfile")" 0
nesting() { check_nesting "$1" "$2" >/dev/null 2>&1; echo $?; }
check "refuses a stage inside the repo" "$(nesting "$work/r" "$work/r/klepsydra-build")" 2
check "refuses the repo inside the stage" "$(nesting "$work/s/klepsydra-build/k" "$work/s/klepsydra-build")" 2
check "refuses the repo as the stage" "$(nesting "$work/s/klepsydra-build" "$work/s/klepsydra-build")" 2
mkdir -p "$work/s/klepsydra-build/k" && ln -s "$work/s" "$work/s-alias"
check "refuses the repo inside the stage named another way" "$(nesting "$work/s/klepsydra-build/k" "$work/s-alias/klepsydra-build")" 2
check "accepts sibling repo and stage" "$(nesting "$work/r" "$work/klepsydra-build")" 0
check "accepts a stage whose path only starts with the repo's" "$(nesting "$work/r" "$work/r2/klepsydra-build")" 0
# End to end: the build run from a repo that is its own stage refuses, and its files stay.
nest=$work/nest/klepsydra-build-nest
mkdir -p "$nest/scripts" "$nest/src-tauri"
cp "$here/build-windows.sh" "$nest/scripts/"
touch "$nest/src-tauri/Cargo.toml" "$nest/my-work.txt"
rc_nest=0
KLEPSYDRA_STAGE_ROOT=$work/nest KLEPSYDRA_STAGE=klepsydra-build-nest timeout -k 2s 10s bash "$nest/scripts/build-windows.sh" --check >/dev/null 2>&1 || rc_nest=$?
check "the build refuses a repo that is its own stage and keeps its files" "$rc_nest $(entries "$nest")" "2 my-work.txt scripts src-tauri "
# The copy drops an old .git file a worktree build left, so git in the stage never reaches the worktree.
mkdir -p "$work/stage_root/klepsydra-build-gitfile/src-tauri"
touch "$work/stage_root/klepsydra-build-gitfile/src-tauri/Cargo.toml"
echo "gitdir: /nowhere" >"$work/stage_root/klepsydra-build-gitfile/.git"
KLEPSYDRA_STAGE=klepsydra-build-gitfile timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1
check "the copy leaves no .git in the stage" "$(has_git "$work/stage_root/klepsydra-build-gitfile")" 0
# A live git worktree at the stage path is a checkout: refused, its work and .git kept.
# A copy of its .git file elsewhere (what an older build left in a stage) is a stage.
gw() { env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR git -c user.name=t -c user.email=t@t "$@"; }
gw init -q "$work/gsrc" && gw -C "$work/gsrc" commit -q --allow-empty -m init
gw -C "$work/gsrc" worktree add -q --detach "$work/stage_root/klepsydra-build-wt"
mkdir -p "$work/stage_root/klepsydra-build-wt/src-tauri" "$work/stalecopy/src-tauri"
touch "$work/stage_root/klepsydra-build-wt/src-tauri/Cargo.toml" "$work/stage_root/klepsydra-build-wt/my-notes.txt" \
  "$work/stalecopy/src-tauri/Cargo.toml"
cp "$work/stage_root/klepsydra-build-wt/.git" "$work/stalecopy/.git"
check "refuses a live git worktree at the stage path" "$(verdict klepsydra-build-wt "$work/stage_root/klepsydra-build-wt")" 2
check "accepts a stage holding a copy of a live worktree's .git file" "$(verdict klepsydra-build "$work/stalecopy")" 0
rc_wt=0
KLEPSYDRA_STAGE=klepsydra-build-wt timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_wt=$?
check "the build refuses a live worktree and keeps its work and its .git" \
  "$rc_wt $(entries "$work/stage_root/klepsydra-build-wt")$(gw -C "$work/gsrc" worktree list --porcelain | grep -c prunable)" \
  "2 .git my-notes.txt src-tauri 0"
# Every checkout shape refuses, whatever git's listing size (a pipe once lost the
# answer past 4 KB): the target worktree listed first among 150.
gw init -q "$work/gmany" && gw -C "$work/gmany" commit -q --allow-empty -m init
gw -C "$work/gmany" worktree add -q --detach "$work/many-target"
for n in $(seq 150); do gw -C "$work/gmany" worktree add -q --detach "$work/many/w$n" 2>/dev/null; done
stagey() { for d; do mkdir -p "$d/src-tauri" && touch "$d/src-tauri/Cargo.toml"; done; } # each passes the marker check
stagey "$work/many-target"
check "refuses a live worktree listed first among many" "$(verdict klepsydra-build "$work/many-target")" 2
gw init -q --separate-git-dir "$work/sep.git" "$work/sepclone"
stagey "$work/sepclone"
check "refuses a clone whose .git file names its own repository" "$(verdict klepsydra-build "$work/sepclone")" 2
gw clone -q --bare "$work/gsrc" "$work/bare.git" && gw -C "$work/bare.git" worktree add -q --detach "$work/barewt"
stagey "$work/barewt"
check "refuses a worktree of a bare repository" "$(verdict klepsydra-build "$work/barewt")" 2
shape() { # NAME .GIT-LINE: a stage-shaped folder whose .git file holds LINE
  mkdir -p "$work/shape-$1/src-tauri"; touch "$work/shape-$1/src-tauri/Cargo.toml"
  printf '%s\n' "$2" >"$work/shape-$1/.git"
}
shape win 'gitdir: C:/Users/x/repo/.git/worktrees/y'
shape rel 'gitdir: ../nowhere/.git/worktrees/y'
shape gone "gitdir: $work/nowhere/.git/worktrees/y"
check "refuses a .git file git cannot read (a Windows gitdir)" "$(verdict klepsydra-build "$work/shape-win")" 2
check "refuses a .git file git cannot read (a relative gitdir)" "$(verdict klepsydra-build "$work/shape-rel")" 2
check "accepts a stale .git file naming an absolute gitdir that is gone" "$(verdict klepsydra-build "$work/shape-gone")" 0
mkdir -p "$work/linkstage/src-tauri" "$work/danglestage/src-tauri"
touch "$work/linkstage/src-tauri/Cargo.toml" "$work/danglestage/src-tauri/Cargo.toml" "$work/gitlink-target"
ln -s "$work/gitlink-target" "$work/linkstage/.git" && ln -s "$work/nowhere-git" "$work/danglestage/.git"
check "refuses a .git link" "$(verdict klepsydra-build "$work/linkstage") $(verdict klepsydra-build "$work/danglestage")" "2 2"
gw -C "$work/gmany" worktree add -q --detach "$work/noback"
rm -f "$(gw -C "$work/noback" rev-parse --path-format=absolute --git-dir)/gitdir"
mkdir -p "$work/realparent" && ln -s "$work/realparent" "$work/linkparent"
gw -C "$work/gmany" worktree add -q --detach "$work/realparent/wtx" && stagey "$work/realparent/wtx"
check "refuses a live worktree reached through a symlinked parent" "$(verdict klepsydra-build "$work/linkparent/wtx")" 2
stagey "$work/noback"
check "refuses a worktree whose repository lost its pointer back" "$(verdict klepsydra-build "$work/noback")" 2
# Every shape of a live worktree's back-pointer (<gitdir>/gitdir) refuses: absolute,
# relative to the repository's folder (git 2.48's worktree.useRelativePaths), empty,
# or missing; and a live worktree git cannot read (its commondir gone) refuses too.
backptr() { # NAME CONTENT|@REL@|-: a live worktree whose back-pointer holds CONTENT, the relative path, or none
  local wt=$work/bp-$1 admin
  gw -C "$work/gmany" worktree add -q --detach "$wt" && stagey "$wt"
  admin=$(gw -C "$wt" rev-parse --path-format=absolute --git-dir)
  case $2 in
    -) rm -f -- "$admin/gitdir" ;;
    @REL@) realpath --relative-to="$admin" "$wt/.git" >"$admin/gitdir" ;;
    *) printf '%s\n' "$2" >"$admin/gitdir" ;;
  esac
  ( cd / && verdict klepsydra-build "$wt" )
}
check "refuses a live worktree whose back-pointer is absolute" "$(backptr abs "$work/bp-abs/.git")" 2
check "refuses a live worktree whose back-pointer is relative" "$(backptr rel @REL@)" 2
check "refuses a live worktree whose back-pointer is empty" "$(backptr empty "")" 2
check "refuses a live worktree whose back-pointer is missing" "$(backptr none -)" 2
check "refuses a live worktree whose back-pointer ends in a space" "$(backptr space "$work/bp-space/.git ")" 2
check "refuses a live worktree whose back-pointer names its folder" "$(backptr folder "$work/bp-folder")" 2
check "refuses a live worktree whose back-pointer names another repository's worktree" \
  "$(backptr elsewhere "$work/stage_root/klepsydra-build-wt/.git")" 2
check "refuses a live worktree whose back-pointer names a .git git cannot read" "$(backptr unread "$work/shape-win/.git")" 2
# A worktree moved by hand (git worktree repair's case) still reads as this folder to
# git though its repository points at the old path: refused, its work kept.
gw -C "$work/gmany" worktree add -q --detach "$work/moved-from"
mv "$work/moved-from" "$work/stage_root/klepsydra-build-moved"
stagey "$work/stage_root/klepsydra-build-moved"
touch "$work/stage_root/klepsydra-build-moved/my-work.txt"
rc_mv=0
KLEPSYDRA_STAGE=klepsydra-build-moved timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_mv=$?
check "the build refuses a worktree moved by hand and keeps its work" \
  "$rc_mv $(entries "$work/stage_root/klepsydra-build-moved")" "2 .git my-work.txt src-tauri "
gw -C "$work/gmany" worktree add -q --detach "$work/unreadable" && stagey "$work/unreadable"
mv "$work/gmany/.git/worktrees/unreadable/commondir" "$work/unreadable-commondir"
check "refuses a live worktree git cannot read" "$(verdict klepsydra-build "$work/unreadable")" 2
# Each .git shape git cannot read as this folder's own refuses, in a plain folder and
# inside a linked worktree, where git would otherwise climb to the enclosing checkout.
gw -C "$work/gmany" worktree add -q --detach "$work/enclosing"
gw -C "$work/gmany" worktree add -q --detach "$work/crlf-live" && stagey "$work/crlf-live"
crlf_admin=$(gw -C "$work/crlf-live" rev-parse --path-format=absolute --git-dir)
mv "$crlf_admin/commondir" "$work/crlf-commondir"
printf 'gitdir: %s\r\n' "$crlf_admin" >"$work/crlf-live/.git"
check "refuses a live worktree git cannot read whose .git line ends in CR" "$(verdict klepsydra-build "$work/crlf-live")" 2
printf 'gitdir: %s\r\r\n' "$crlf_admin" >"$work/crlf-live/.git"
check "refuses a live worktree git cannot read whose .git line ends in two CRs" "$(verdict klepsydra-build "$work/crlf-live")" 2
printf 'gitdir: %s\nmore\n' "$work/nowhere/x" >"$work/shape-gone/.git"
check "refuses a stale-looking .git file with a second line" "$(verdict klepsydra-build "$work/shape-gone")" 2
printf 'gitdir: %s\n' "$work/nowhere/.git/worktrees/y" >"$work/shape-gone/.git"
for parent in "$work/plainparent" "$work/enclosing"; do
  for shape in emptydir dangling garbage; do
    d=$parent/klepsydra-build-$shape
    stagey "$d"
    case $shape in
      emptydir) mkdir -p "$d/.git" ;;
      dangling) ln -s "$work/nowhere-$RANDOM" "$d/.git" ;;
      garbage) echo "not a gitdir line" >"$d/.git" ;;
    esac
    check "refuses a .git that is $shape under ${parent##*/}" "$(verdict "klepsydra-build-$shape" "$d")" 2
  done
done
# A .git that is a pipe refuses at once instead of blocking the build on a read.
stagey "$work/fifostage" && mkfifo "$work/fifostage/.git"
# shellcheck disable=SC2016 # the inner bash expands its own $1 and $2
check "refuses a .git that is a pipe without reading it" \
  "$(timeout -k 1 10 bash -c 'source "$1" && set +e && check_stage klepsydra-build "$2" >/dev/null 2>&1; echo $?' _ "$here/build-windows.sh" "$work/fifostage")" 2
# Git's own verdict is the oracle: a live worktree (listed, not prunable) at the stage
# path refuses however its .git line was edited or overwritten.
gw -C "$work/gmany" worktree add -q --detach "$work/other-live"
edited() { # NAME LINE-PRINTF-FORMAT [ARG]: a live worktree whose .git holds that line
  local wt=$work/ed-$1 admin
  gw -C "$work/gmany" worktree add -q --detach "$wt" && stagey "$wt"
  admin=$(gw -C "$wt" rev-parse --path-format=absolute --git-dir)
  # shellcheck disable=SC2059 # the format is the case under test
  printf "$2" "${3:-$admin}" >"$wt/.git"
  printf '%s %s' "$(gw -C "$work/gmany" worktree list --porcelain | grep -A3 -xF "worktree $wt" | grep -c prunable)" \
    "$(verdict klepsydra-build "$wt")"
}
check "refuses a live worktree whose .git line ends in a space" "$(edited space 'gitdir: %s \n')" "0 2"
check "refuses a live worktree whose .git line ends in a tab" "$(edited tab 'gitdir: %s\t\n')" "0 2"
check "refuses a live worktree whose .git line ends in CR" "$(edited cr 'gitdir: %s\r\n')" "0 2"
check "refuses a live worktree whose .git names a path under its admin folder" "$(edited extra 'gitdir: %s/x\n\n')" "0 2"
check "refuses a live worktree whose .git holds another worktree's line" \
  "$(edited overwritten 'gitdir: %s\n' "$(gw -C "$work/other-live" rev-parse --path-format=absolute --git-dir)")" "0 2"
gw -C "$work/gmany" worktree add -q --detach "$work/ed-linked" && stagey "$work/ed-linked"
ln -s "$(gw -C "$work/ed-linked" rev-parse --path-format=absolute --git-dir)" "$work/admin-alias"
printf 'gitdir: %s\n' "$work/admin-alias" >"$work/ed-linked/.git"
check "refuses a live worktree whose .git names its admin folder through a link" "$(verdict klepsydra-build "$work/ed-linked")" 2
ln -s "$(gw -C "$work/other-live" rev-parse --path-format=absolute --git-dir)" "$work/other-admin-alias"
check "refuses a live worktree whose .git names another worktree's admin folder through a link" \
  "$(edited overlinked 'gitdir: %s\n' "$work/other-admin-alias")" "0 2"
gw -C "$work/gmany" worktree add -q --detach "$work/ed-rel" && stagey "$work/ed-rel"
rel_live_admin=$(gw -C "$work/ed-rel" rev-parse --path-format=absolute --git-dir)
realpath --relative-to="$rel_live_admin" "$work/ed-rel/.git" >"$rel_live_admin/gitdir"
printf 'gitdir: %s/x\n' "$rel_live_admin" >"$work/ed-rel/.git"
check "refuses an edited live worktree whose repository points back with a relative path" "$(verdict klepsydra-build "$work/ed-rel")" 2
mkdir -p "$work/adminlink" && stagey "$work/adminlink"
ln -s "$(gw -C "$work/other-live" rev-parse --path-format=absolute --git-dir)" "$work/adminlink/.git"
check "refuses a .git link to a worktree's admin folder" "$(verdict klepsydra-build "$work/adminlink")" 2
check "refuses a live worktree whose .git names a path deep under its admin folder" \
  "$(edited deep 'gitdir: %s/a/b/c/d/e/f/g/h/i/j\n')" "0 2"
check "refuses a live worktree whose .git names a file of its repository" \
  "$(edited repofile 'gitdir: %s\n' "$work/gmany/.git/HEAD")" "0 2"
check "refuses a live worktree whose .git names a file in its repository's work tree" \
  "$(edited rootfile 'gitdir: %s\n' "$work/gmany/README")" "0 2"
gw -C "$work/bare.git" worktree add -q --detach "$work/ed-bare" && stagey "$work/ed-bare"
printf 'gitdir: %s\n' "$work/bare.git/HEAD/x" >"$work/ed-bare/.git"
check "refuses a bare repository's live worktree whose .git names a path in it" \
  "$(gw -C "$work/bare.git" worktree list --porcelain | grep -A3 -xF "worktree $work/ed-bare" | grep -c prunable) $(verdict klepsydra-build "$work/ed-bare")" "0 2"
mkdir -p "$work/unreadable-folder"
shape existing "gitdir: $work/unreadable-folder"
check "refuses a .git naming an existing folder git cannot read" "$(verdict klepsydra-build "$work/shape-existing")" 2
shape bare "$work/nowhere/.git/worktrees/z"
check "refuses a stale-looking .git line without its gitdir: prefix" "$(verdict klepsydra-build "$work/shape-bare")" 2
# A worktree of the repository being built is live whatever its .git now names.
gw -C "$work/gmany" worktree add -q --detach "$work/ed-foreign" && stagey "$work/ed-foreign"
printf 'gitdir: %s\n' "$(gw -C "$work/stage_root/klepsydra-build-wt" rev-parse --path-format=absolute --git-dir)" >"$work/ed-foreign/.git"
check "accepts, without the repo, a worktree whose .git names another repository's worktree" \
  "$(verdict klepsydra-build "$work/ed-foreign")" 0
check "refuses it once the repository being built is known" \
  "$(check_stage klepsydra-build "$work/ed-foreign" "$work/gmany" >/dev/null 2>&1; echo $?)" 2
# A live worktree whose .git names its admin folder through a link, its repository's
# commondir edited to another repository: the pointer back still names this .git.
gw -C "$work/gmany" worktree add -q --detach "$work/ed-cd" && stagey "$work/ed-cd"
cd_admin=$(gw -C "$work/ed-cd" rev-parse --path-format=absolute --git-dir)
ln -s "$cd_admin" "$work/cd-alias"
printf 'gitdir: %s\n' "$work/cd-alias" >"$work/ed-cd/.git"
printf '%s\n' "$work/gsrc/.git" >"$cd_admin/commondir"
check "refuses a live worktree whose repository points back at it whatever its commondir says" \
  "$(verdict klepsydra-build "$work/ed-cd")" 2
# A back-pointer written without its newline is still read.
gw -C "$work/gmany" worktree add -q --detach "$work/ed-nonl" && stagey "$work/ed-nonl"
nonl_admin=$(gw -C "$work/ed-nonl" rev-parse --path-format=absolute --git-dir)
printf '%s' "$work/ed-nonl/.git" >"$nonl_admin/gitdir"
printf 'gitdir: %s/x\n' "$nonl_admin" >"$work/ed-nonl/.git"
check "refuses a live worktree whose back-pointer has no newline" "$(verdict klepsydra-build "$work/ed-nonl")" 2
# End to end, the build asks its own repository: a live worktree of it at the stage
# path whose .git names another repository's worktree is refused, its files kept.
mkdir -p "$work/brepo/scripts" "$work/brepo/src-tauri"
cp "$here/build-windows.sh" "$work/brepo/scripts/" && touch "$work/brepo/src-tauri/Cargo.toml"
gw init -q "$work/brepo" && gw -C "$work/brepo" add -A && gw -C "$work/brepo" commit -q -m init
gw -C "$work/brepo" worktree add -q --detach "$work/stage_root/klepsydra-build-own"
touch "$work/stage_root/klepsydra-build-own/precious"
# The stage says which branch it was copied from (`fleet tidy report` reads it); a bare commit has none.
record=$work/stage_root/klepsydra-build-record
gw -C "$work/brepo" switch -q -c feat/one-1
GIT_DIR=$work/gsrc/.git KLEPSYDRA_STAGE=klepsydra-build-record timeout -k 2s 10s bash "$work/brepo/scripts/build-windows.sh" --check >/dev/null 2>&1
check "the stage names the branch it was copied from" "$(cat "$record/.klepsydra-stage")" "feat/one-1"
gw -C "$work/brepo" switch -q --detach
KLEPSYDRA_STAGE=klepsydra-build-record timeout -k 2s 10s bash "$work/brepo/scripts/build-windows.sh" --check >/dev/null 2>&1
check "a stage of a bare commit names no branch, nor the one before" "$(cat "$record/.klepsydra-stage" && echo read)" "read"
printf 'gitdir: %s\n' "$(gw -C "$work/stage_root/klepsydra-build-wt" rev-parse --path-format=absolute --git-dir)" \
  >"$work/stage_root/klepsydra-build-own/.git"
rc_own=0
KLEPSYDRA_STAGE=klepsydra-build-own timeout -k 2s 10s bash "$work/brepo/scripts/build-windows.sh" --check >/dev/null 2>&1 || rc_own=$?
check "the build refuses a live worktree of its own repository and keeps its files" \
  "$rc_own $(entries "$work/stage_root/klepsydra-build-own")" "2 .git precious scripts src-tauri "
# A back-pointer ending in CR (git strips it) still names this worktree.
gw -C "$work/brepo" worktree add -q --detach "$work/ed-crback" && stagey "$work/ed-crback"
crback_admin=$(gw -C "$work/ed-crback" rev-parse --path-format=absolute --git-dir)
printf '%s\r\n' "$work/ed-crback/.git" >"$crback_admin/gitdir"
printf 'gitdir: %s\n' "$(gw -C "$work/stage_root/klepsydra-build-wt" rev-parse --path-format=absolute --git-dir)" >"$work/ed-crback/.git"
check "refuses a live worktree of the built repository whose back-pointer ends in CR" \
  "$(gw -C "$work/brepo" worktree list --porcelain | grep -A3 -xF "worktree $work/ed-crback" | grep -c prunable) $(check_stage klepsydra-build "$work/ed-crback" "$work/brepo" >/dev/null 2>&1; echo $?)" "0 2"
# A stale copy whose repository points back with a relative path is still a stage.
gw -C "$work/gmany" worktree add -q --detach "$work/relsrc"
rel_admin=$(gw -C "$work/relsrc" rev-parse --path-format=absolute --git-dir)
realpath --relative-to="$rel_admin" "$work/relsrc/.git" >"$rel_admin/gitdir"
mkdir -p "$work/relcopy" && stagey "$work/relcopy" && cp "$work/relsrc/.git" "$work/relcopy/.git"
check "accepts a stale copy whose repository points back with a relative path" "$(verdict klepsydra-build "$work/relcopy")" 0
# With no git to ask whether a .git file is a live worktree, the stage is refused.
mkdir -p "$work/nogit"
for tool in ls realpath; do ln -s "$(command -v "$tool")" "$work/nogit/$tool"; done
check "refuses a stage with a .git file when git cannot be asked" "$(PATH=$work/nogit verdict klepsydra-build "$work/stalecopy")" 2
# A link made after the check, where the build creates the stage, is still refused before rsync.
mkdir -p "$work/mkbin"
cat >"$work/mkbin/mkdir" <<EOF
#!/usr/bin/env bash
[[ \${*: -1} == */klepsydra-build-race ]] && exec ln -s "$work/decoy" "\${*: -1}"
exec /bin/mkdir "\$@"
EOF
chmod +x "$work/mkbin/mkdir"
rc_race=0
KLEPSYDRA_STAGE=klepsydra-build-race PATH="$work/mkbin:$PATH" timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_race=$?
check "a stage turned into a link after the check is refused before rsync" "$rc_race $(ls "$work/decoy")" "2 keep-me
src-tauri"

# The stage copy must skip agent worktrees: copying them (hundreds of MB) fails the build.
# shellcheck disable=SC2016 # $repo is the literal text in build-windows.sh, not a variable here
excludes=$(sed -n '/^rsync -a --delete/,/"\$repo"/p' "$(dirname "$0")/build-windows.sh")
for path in .claude/ .git node_modules/ src-tauri/target/; do
  check "stage copy excludes $path" "$(grep -cF -- "--exclude '$path'" <<<"$excludes")" 1
done

# Filter expression test: anchored case-insensitive match on Windows stage path.
expected_filter=$(cat <<'END'
$_.CommandLine -match ('(?i)' + [regex]::Escape('C:\Users\x\klepsydra-build') + '(?=[\\/"'']|$)')
END
)
check "stage_filter produces expected expression" "$(stage_filter 'C:\Users\x\klepsydra-build')" "$expected_filter"

# Runs stage_filter's own output in PowerShell over a table of command lines
# (one "want<TAB>command line" per stdin line); prints each mismatch, or
# "pass". The filter reaches pwsh in a file, never through shell quoting.
# shellcheck disable=SC2016 # PowerShell source: $ expressions reach pwsh unexpanded
filter_table() {
  local stage=$1 want cmd
  {
    echo '$cases = @('
    while IFS=$'\t' read -r want cmd; do
      printf "  [pscustomobject]@{ CommandLine = '%s'; want = \$%s }\n" "${cmd//\'/\'\'}" "$want"
    done
    echo ')'
    printf '$bad = $cases | Where-Object { (%s) -ne $_.want }\n' "$(stage_filter "$stage")"
    echo 'if ($bad) { $bad | ForEach-Object { "mismatch: " + $_.CommandLine } } else { "pass" }'
  } >"$work/filter.ps1"
  pwsh -NoProfile -NonInteractive -File "$work/filter.ps1" 2>&1
}

if command -v pwsh >/dev/null 2>&1; then
  check "stage_filter in pwsh matches its own stage only" "$(filter_table 'C:\Users\x\klepsydra-build' <<'END'
true	cargo.exe run in C:\Users\x\klepsydra-build\src-tauri
true	c:\users\X\klepsydra-build\target\release.exe
true	Code.exe C:\Users\x\klepsydra-build
true	node.exe "C:\Users\x\klepsydra-build" x
true	node.exe 'C:\Users\x\klepsydra-build' x
true	cargo.exe C:\Users\x\klepsydra-build/src-tauri
false	cargo.exe in C:\Users\x\klepsydra-build-foo\a
false	powershell.exe C:\Users\x\klepsydra-build.bak
false	cargo.exe D:\Users\x\klepsydra-build\src
false	cargo.exe C:\Users\y\klepsydra-build\src
false	"C:\Users\x\klepsydra-build - Copy\src-tauri\klepsydra.exe"
false	code.exe C:\Users\x\klepsydra-build old\x
END
)" pass
  check "a branch stage's filter skips a longer branch name" "$(filter_table 'C:\Users\x\klepsydra-build-agy_5' <<'END'
true	cargo.exe C:\Users\x\klepsydra-build-agy_5\src-tauri
false	cargo.exe C:\Users\x\klepsydra-build-agy_533\src-tauri
false	cargo.exe C:\Users\x\klepsydra-build\src-tauri
END
)" pass
  # stop_script's own text, fed process objects shaped like Win32_Process
  # (Name carries ".exe"), stops the stage's process and only that one.
  gone() { # true once pid $1 has exited (zombie or reaped), within 5 s
    local i state
    for ((i = 0; i < 50; i++)); do
      state=$(awk '{print $3}' "/proc/$1/stat" 2>/dev/null)
      [[ -z $state || $state == Z ]] && return 0
      sleep 0.1
    done
    return 1
  }
  sleep 300 & victim=$!
  sleep 300 & bystander=$!
  stop_script "@(
    [pscustomobject]@{ ProcessId = $victim; Name = 'cargo.exe'; CommandLine = 'cargo.exe C:\Users\x\klepsydra-build\src-tauri' },
    [pscustomobject]@{ ProcessId = $bystander; Name = 'cargo.exe'; CommandLine = 'cargo.exe C:\Users\x\klepsydra-build-foo\src-tauri' })" \
    'C:\Users\x\klepsydra-build' >"$work/stop.ps1"
  pwsh -NoProfile -NonInteractive -File "$work/stop.ps1" >/dev/null 2>&1
  check "stop_script stops the stage's process" "$(gone "$victim" && echo stopped || echo running)" stopped
  check "stop_script leaves another stage's process" "$(gone "$bystander" && echo stopped || echo running)" running
  kill "$victim" "$bystander" 2>/dev/null
  { wait "$victim" "$bystander"; } 2>/dev/null
else
  echo "  skip stage_filter and stop_script in pwsh (no pwsh on PATH)"
fi


# A hung powershell is stopped at the time limit and reports the skip line.
pwsh_hung_log="$work/pwsh_hung.log"
rc_hung=0
out_hung=$(
  PATH="$work/bin:$PATH" \
  FLEET_WINBUILD_TIMEOUT_S=1 \
  PWSH_SLEEP=9999 \
  PWSH_LOG="$pwsh_hung_log" \
  KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
  KLEPSYDRA_STAGE="klepsydra-build-test_hung" \
  timeout -k 2s 10s bash "$here/build-windows.sh" --check 2>&1
) || rc_hung=$?

check "hung run exits non-zero" "$rc_hung" 1
check "hung run prints skip line" "$(grep -cF 'build-windows: hung after 1 min; skip the local Windows check, CI windows-latest covers it' <<<"$out_hung")" 1
hung_filter=$(stage_filter 'C:\Users\testuser\klepsydra-build-test_hung')
check "hung run stops Windows processes with anchored filter" "$(grep -cF -- "$hung_filter" "$pwsh_hung_log" 2>/dev/null || echo 0)" 1

# A normal powershell run finishes cleanly and does not print the hung error.
pwsh_normal_log="$work/pwsh_normal.log"
rc_normal=0
out_normal=$(
  PATH="$work/bin:$PATH" \
  PWSH_SLEEP="" \
  PWSH_LOG="$pwsh_normal_log" \
  KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
  KLEPSYDRA_STAGE="klepsydra-build-test_normal" \
  timeout -k 2s 10s bash "$here/build-windows.sh" --check 2>&1
) || rc_normal=$?

check "normal run exits zero" "$rc_normal" 0
check "normal run prints no hung warning" "$(grep -cF 'build-windows: hung' <<<"$out_normal")" 0
check "normal run does not stop processes" "$(grep -cF 'Stop-Process' "$pwsh_normal_log" 2>/dev/null || echo 0)" 0

# An ordinary clippy failure (exit 101) does not run process cleanup.
pwsh_clippy_log="$work/pwsh_clippy.log"
rc_clippy=0
PATH="$work/bin:$PATH" \
PWSH_EXIT=101 \
PWSH_LOG="$pwsh_clippy_log" \
KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
KLEPSYDRA_STAGE="klepsydra-build-test_clippy" \
timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_clippy=$?

check "clippy error exits with powershell exit code" "$rc_clippy" 101
check "clippy error does not run cleanup" "$(grep -cF 'Stop-Process' "$pwsh_clippy_log" 2>/dev/null || echo 0)" 0

# Signal handling: a TERM to the script's whole process group, as Ctrl-C sends,
# cleans up and exits 143. The script leads its own group (setsid), so its exit
# code is read directly, never through timeout's; a watchdog bounds the wait.
pwsh_sig_log="$work/pwsh_sig.log"
PWSH_SLEEP=9999 PWSH_LOG="$pwsh_sig_log" KLEPSYDRA_STAGE="klepsydra-build-test_sig" \
  setsid bash "$here/build-windows.sh" --check >/dev/null 2>&1 &
build_pid=$!
sleep 0.5
kill -TERM -- "-$build_pid" 2>/dev/null || kill -TERM "$build_pid" 2>/dev/null
for ((i = 0; i < 100; i++)); do kill -0 "$build_pid" 2>/dev/null || break; sleep 0.1; done
kill -0 "$build_pid" 2>/dev/null && kill -KILL -- "-$build_pid" 2>/dev/null
rc_sig=0
wait "$build_pid" 2>/dev/null || rc_sig=$?

check "SIGTERM exits 143" "$rc_sig" 143
check "SIGTERM stops Windows processes" "$(grep -cF 'Stop-Process' "$pwsh_sig_log" 2>/dev/null || echo 0)" 1

# Release build timeout prints general hung message without check-specific advice.
pwsh_build_log="$work/pwsh_build.log"
rc_build=0
out_build=$(
  PATH="$work/bin:$PATH" \
  FLEET_WINBUILD_BUILD_TIMEOUT_S=1 \
  PWSH_SLEEP=9999 \
  PWSH_LOG="$pwsh_build_log" \
  KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
  KLEPSYDRA_STAGE="klepsydra-build-test_bld" \
  timeout -k 2s 10s bash "$here/build-windows.sh" 2>&1
) || rc_build=$?

check "build timeout exits non-zero" "$rc_build" 1
check "build timeout prints build hung notice" "$(grep -cF 'build-windows: hung after 1 min' <<<"$out_build")" 1
check "build timeout does not print check-only advice" "$(grep -cF 'skip the local Windows check' <<<"$out_build")" 0
check "build timeout stops Windows processes" "$(grep -cF 'Stop-Process' "$pwsh_build_log" 2>/dev/null || echo 0)" 1

# Negative timeout value is sanitized to default and does not abort normal run.
pwsh_neg_log="$work/pwsh_neg.log"
rc_neg=0
PATH="$work/bin:$PATH" \
FLEET_WINBUILD_TIMEOUT_S=-5 \
PWSH_SLEEP="" \
PWSH_LOG="$pwsh_neg_log" \
KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
KLEPSYDRA_STAGE="klepsydra-build-test_neg" \
timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_neg=$?

check "negative timeout sanitized, normal run exits zero" "$rc_neg" 0

# The --check limit does not cut the release build short.
pwsh_split_log="$work/pwsh_split.log"
rc_split=0
out_split=$(
  PATH="$work/bin:$PATH" \
  FLEET_WINBUILD_TIMEOUT_S=1 \
  PWSH_SLEEP=2 \
  PWSH_LOG="$pwsh_split_log" \
  KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
  KLEPSYDRA_STAGE="klepsydra-build-test_split" \
  timeout -k 2s 20s bash "$here/build-windows.sh" 2>&1
) || rc_split=$?
# Its fake build makes no klepsydra.exe, so it ends at that check, not at a limit.
check "the --check limit leaves the release build alone" \
  "$rc_split $(grep -c 'hung after' <<<"$out_split") $(grep -c 'did not produce klepsydra.exe' <<<"$out_split")" "1 0 1"

# The build carries the commit of main it holds (#950); --check compiles nothing that ships.
built_in() { grep -o "KLEPSYDRA_BUILT = '[^']*'" "$1"; }
stamp_repo=$work/stamp_repo
mkdir -p "$stamp_repo"/{scripts,fleet,src-tauri}
cp "$here"/{build-windows,built-stamp}.sh "$stamp_repo/scripts/"
cp "$here"/../fleet/{whatsnew,fleet_version,applog}.py "$stamp_repo/fleet/"
: >"$stamp_repo/src-tauri/Cargo.toml"
stamped() { # LOG [ARG]
  PWSH_ALL=$1 KLEPSYDRA_STAGE=klepsydra-build-test_stamp timeout -k 2s 20s bash "$stamp_repo/scripts/build-windows.sh" "${@:2}" 2>&1
}
out_nogit=$(GIT_CEILING_DIRECTORIES=$work stamped "$work/nogit.log")
check "a build that cannot say what it holds carries no stamp and says so" \
  "$(built_in "$work/nogit.log") $(grep -c 'cannot say which commit' <<<"$out_nogit")" "KLEPSYDRA_BUILT = '' 1"
gitc() { git -C "$stamp_repo" -c user.name=t -c user.email=t@example.invalid "$@"; }
gitc init -q -b main && gitc add -A && gitc commit -qm "feat: one (#1)" && gitc update-ref refs/remotes/origin/main HEAD
held=$(gitc log -1 --format='%H %ct')
gitc commit -q --allow-empty -m "work in progress"
stamped "$work/git.log" >/dev/null
check "a branch's build carries the commit it left main at" "$(built_in "$work/git.log")" "KLEPSYDRA_BUILT = '$held'"
check "and the list is brought up to date" "$(jq -c '[.changes[].pr]' "$KLEPSYDRA_DIR/whatsnew.json")" "[1]"
# What GitHub takes its time over leaves no gap between the stage's checks and rsync, and a TERM still stops at once.
mkdir -p "$work/decoy2/src-tauri" && : >"$work/decoy2/keep-me"
printf '#!/usr/bin/env bash\nrmdir "%s" 2>/dev/null\nln -s "%s" "%s"\nexit 1\n' \
  "$work/stage_root/klepsydra-build-test_swap" "$work/decoy2" "$work/stage_root/klepsydra-build-test_swap" >"$work/gh_swap"
printf '#!/usr/bin/env bash\necho "$$" >"%s"\n: >"%s"\nexec sleep 20\n' "$work/gh_slow.pid" "$work/gh_slow.ran" >"$work/gh_slow"
chmod +x "$work/gh_swap" "$work/gh_slow"
gitc remote add origin https://github.com/o/r
gitc commit -q --allow-empty -m "feat: two (#2)" && gitc update-ref refs/remotes/origin/main HEAD
rc_swap=0
FLEET_GH=$work/gh_swap KLEPSYDRA_STAGE=klepsydra-build-test_swap timeout -k 2s 20s \
  bash "$stamp_repo/scripts/build-windows.sh" >/dev/null 2>&1 || rc_swap=$?
check "a stage turned into a link while the stamp is read is refused before rsync" \
  "$rc_swap $(readlink "$work/stage_root/klepsydra-build-test_swap") $(entries "$work/decoy2")" "2 $work/decoy2 keep-me src-tauri "
rc_slow=0
FLEET_GH=$work/gh_slow KLEPSYDRA_STAGE=klepsydra-build-test_slow \
  bash "$stamp_repo/scripts/build-windows.sh" >/dev/null 2>&1 &
slow_pid=$!
for ((i = 0; i < 100; i++)); do [[ -e $work/gh_slow.ran ]] && break; sleep 0.1; done
slow_from=$SECONDS
kill -TERM "$slow_pid"
wait "$slow_pid" || rc_slow=$?
check "a TERM while the stamp is read exits 143 at once" "$rc_slow $(( SECONDS - slow_from < 5 ))" "143 1"
for ((i = 0; i < 30; i++)); do kill -0 "$(cat "$work/gh_slow.pid")" 2>/dev/null || break; sleep 0.1; done
check "and leaves nothing it started running" "$(kill -0 "$(cat "$work/gh_slow.pid")" 2>/dev/null && echo left)" ""
stamped "$work/chk.log" --check >/dev/null
check "a check carries none" "$(grep -c KLEPSYDRA_BUILT "$work/chk.log")" 0

# A TERM to the script alone (not its process group) stops it at once.
pwsh_term_log="$work/pwsh_term.log"
PATH="$work/bin:$PATH" PWSH_SLEEP=30 PWSH_LOG="$pwsh_term_log" \
  KLEPSYDRA_STAGE_ROOT="$work/stage_root" KLEPSYDRA_STAGE="klepsydra-build-test_term" \
  bash "$here/build-windows.sh" --check >/dev/null 2>&1 &
term_pid=$!
sleep 1
term_start=$SECONDS
kill -TERM "$term_pid" 2>/dev/null
for ((i = 0; i < 50; i++)); do kill -0 "$term_pid" 2>/dev/null || break; sleep 0.1; done
kill -0 "$term_pid" 2>/dev/null && kill -KILL "$term_pid" 2>/dev/null
rc_term=0
wait "$term_pid" 2>/dev/null || rc_term=$?
check "a TERM to the script alone exits 143 within 5 s and stops its stage" \
  "$rc_term $(grep -cF 'Stop-Process' "$pwsh_term_log" 2>/dev/null || echo 0) $(( SECONDS - term_start < 5 ))" "143 1 1"

# The stop refuses a path that is not this stage's folder, or carries a quote,
# and never reaches powershell for it.
refuse_log="$work/pwsh_refuse.log"
refused() { # NAME WINPATH: rc, then how many stops reached powershell
  local rc=0
  : >"$refuse_log"
  PATH="$work/bin:$PATH" PWSH_LOG="$refuse_log" stop_windows_stage_processes "$1" "$2" 2>/dev/null || rc=$?
  echo "$rc $(grep -cF 'Stop-Process' "$refuse_log")"
}
check "the stop refuses a drive root" "$(refused klepsydra-build "C:\\")" "2 0"
check "the stop refuses a home folder" "$(refused klepsydra-build 'C:\Users\x')" "2 0"
check "the stop refuses another stage's folder" "$(refused klepsydra-build 'C:\Users\x\klepsydra-build-foo')" "2 0"
check "the stop refuses a quote" "$(refused klepsydra-build "C:\\Users\\x'\\klepsydra-build")" "2 0"
check "the stop refuses a stage name the stage check refuses" "$(refused Documents 'C:\Users\x\Documents')" "2 0"
check "the stop refuses a trailing backslash" "$(refused klepsydra-build "C:\\Users\\x\\klepsydra-build\\")" "2 0"
check "the stop accepts its own stage" "$(refused klepsydra-build "C:\\Users\\x\\klepsydra-build")" "0 1"
# A stage whose derived Windows path carries a quote never reaches powershell.
mkdir -p "$work/qbin"
printf '%s\n' '#!/usr/bin/env bash' "printf 'C:\\\\Users\\\\it'\"'\"'s\\\\%s\\n' \"\${2##*/}\"" >"$work/qbin/wslpath"
chmod +x "$work/qbin/wslpath"
q_log="$work/pwsh_q.log"
rc_q=0
PATH="$work/qbin:$work/bin:$PATH" PWSH_LOG="$q_log" KLEPSYDRA_STAGE_ROOT="$work/stage_root" \
  KLEPSYDRA_STAGE=klepsydra-build-test_q timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_q=$?
check "a derived stage path with a quote is refused" "$rc_q $("$work/qbin/wslpath" -w /x/klepsydra-build-test_q)" "2 C:\\Users\\it's\\klepsydra-build-test_q"
# shellcheck disable=SC2016 # PowerShell source text, matched literally
check "the stop never matches its own process" \
  "$(stop_script X 'C:\Users\x\klepsydra-build' | grep -cF '$_.ProcessId -ne $PID')" 1

# Only an absolute path of plain parts ending in the stage name reaches the stop.
# Windows PowerShell ends a '...' string at a curly quote too (U+2018, U+2019).
rsq=$(printf '\342\200\231') lsq=$(printf '\342\200\230')
# shellcheck disable=SC2016 # a literal $ in a path under test
for bad in 'klepsydra-build' 'builds\klepsydra-build' '.\klepsydra-build' \
  'C:\Users\x\..\klepsydra-build' "C:\\Users\\O${rsq}Brien\\klepsydra-build" "C:\\Users\\O${lsq}Brien\\klepsydra-build" \
  'C:\Users\x"y\klepsydra-build' 'C:\Users\x$y\klepsydra-build' 'C:klepsydra-build' '\\server\share\klepsydra-build'; do
  check "the stop refuses '$bad'" "$(refused klepsydra-build "$bad")" "2 0"
done
for good in 'D:\b\klepsydra-build' '\\wsl.localhost\Ubuntu-24.04\tmp\klepsydra-build' '\\wsl$\Ubuntu\tmp\klepsydra-build' 'C:\Users\a b\klepsydra-build'; do
  check "the stop accepts '$good'" "$(refused klepsydra-build "$good")" "0 1"
done
# A relative stage root is made absolute before wslpath sees it.
mkdir -p "$work/relbin"
# shellcheck disable=SC2016 # the fake's own source: it expands when it runs
printf '%s\n' '#!/usr/bin/env bash' 'printf "%s\n" "$2" >>"$WSLPATH_LOG"; printf "%s\n" "${2##*/}"' >"$work/relbin/wslpath"
chmod +x "$work/relbin/wslpath"
rc_rel=0
(cd "$work" && PATH="$work/relbin:$PATH" WSLPATH_LOG="$work/wslpath.log" KLEPSYDRA_STAGE_ROOT=. \
  KLEPSYDRA_STAGE=klepsydra-build-test_rel timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1) || rc_rel=$?
check "a relative stage root reaches wslpath absolute, and a relative Windows path is refused" \
  "$rc_rel $(head -1 "$work/wslpath.log")" "2 $work/klepsydra-build-test_rel"
# A run that ignores TERM is killed 10 s later and still reported as hung.
rc_kill=0
out_kill=$(
  PWSH_IGNORE_TERM=1 PWSH_SLEEP=9999 FLEET_WINBUILD_TIMEOUT_S=1 PWSH_LOG="$work/pwsh_kill.log" \
  KLEPSYDRA_STAGE=klepsydra-build-test_kill timeout -k 2s 30s bash "$here/build-windows.sh" --check 2>&1
) || rc_kill=$?
check "a run that ignores TERM is killed and reported hung" \
  "$rc_kill $(grep -c 'hung after 1 min' <<<"$out_kill") $(grep -cF 'Stop-Process' "$work/pwsh_kill.log" 2>/dev/null || echo 0)" "1 1 1"

# The whole path is matched, so nothing after a newline or CR slips past.
check "the stop refuses a newline" "$(refused klepsydra-build $'C:\\x\\klepsydra-build\n\'; Get-Date; \'\\klepsydra-build')" "2 0"
check "the stop refuses text ahead of the drive" "$(refused klepsydra-build 'zC:\x\klepsydra-build')" "2 0"
check "the stop refuses a CR" "$(refused klepsydra-build $'C:\\x\r\\klepsydra-build')" "2 0"
check "the stop refuses a part ending in a dot" "$(refused klepsydra-build 'C:\x.\klepsydra-build')" "2 0"
check "the stop refuses a part ending in a space" "$(refused klepsydra-build 'C:\x \klepsydra-build')" "2 0"
# A custom root wslpath cannot map is refused, never mapped to the default stage.
mkdir -p "$work/failbin"
printf '%s\n' '#!/usr/bin/env bash' 'exit 1' >"$work/failbin/wslpath"
chmod +x "$work/failbin/wslpath"
rc_wf=0
PATH="$work/failbin:$PATH" PWSH_LOG="$work/pwsh_wf.log" KLEPSYDRA_STAGE=klepsydra-build-test_wf \
  timeout -k 2s 10s bash "$here/build-windows.sh" --check >/dev/null 2>&1 || rc_wf=$?
check "a root wslpath cannot map is refused before any powershell" \
  "$rc_wf $( [[ -e $work/pwsh_wf.log ]] && echo ran || echo none)" "2 none"

printf '%d passed, %d failed\n' "$pass" "$fail"
finished=1
((fail == 0))
