#!/usr/bin/env bash
# push-guard.sh (`fleet push-guard`): once a pull request is handed to review,
# the worker that wrote it stops pushing to its branch, so the reviewer is its
# only writer.
#   fleet push-guard install [DIR]   in the worktree holding DIR (default: here),
#                                    every git push first runs this guard
#   fleet push-guard handoff PR [-R OWNER/REPO]
#                                    the reviewer, on taking PR up: label it
#                                    in-review (made if the repo lacks it)
#   fleet push-guard hook REMOTE URL the pre-push hook itself (git runs it)
# The hook reads the refs git is about to update from stdin (git's pre-push
# format, `<local ref> <local sha> <remote ref> <remote sha>` a line), so every
# spelling of a push (`HEAD`, `src:dst`, `-u`, `-o X`, several refspecs, a
# deletion) reaches it as the real remote branch. For each branch it asks GitHub
# for an open PR whose head it is, and refuses the whole push when one carries
# the in-review label. When it cannot ask (gh missing, failing or past
# FLEET_PUSH_GUARD_TIMEOUT seconds) it refuses too. A remote that is not on
# GitHub has no PRs and is let through.
# install sets core.hooksPath for that worktree only (extensions.worktreeConfig,
# `git config --worktree`): the reviewer's worktrees keep their hooks; the
# engine hook installs in the linked worktree a push runs in and in any main
# checkout the call reaches (a net), and denies a push from a main checkout. Its
# hooks folder sits in the worktree's own git folder, wraps the hooks the repo
# used before, and its pre-push runs the repo's own pre-push after the guard. A
# free engine's pre-tool hook (hooks/klepsydra-pr-gate.sh) runs install before
# any git push it makes. A client-side hook stops a worker following its brief,
# not one set on getting round it (--no-verify).
set -uo pipefail
FLEET_TARGET=fleet::push-guard
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"

LABEL=in-review
LABEL_COLOR=d93f0b
LABEL_DESC="Handed to review: the reviewer is the branch's only writer (klepsydra#596)"
GH=${FLEET_GH:-gh}
ASK=${FLEET_PUSH_GUARD_TIMEOUT:-30}
usage() { sed -n '5,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

# OWNER/REPO for a GitHub remote URL (https, ssh with or without a port, scp
# form, trailing slashes, any case: GitHub's are case-blind), else nothing.
gh_slug() {
  local u=${1,,}
  while [[ $u == */ ]]; do u=${u%/}; done
  [[ $u =~ github\.com(:[0-9]+)?[:/]+([^/]+)/([^/]+)$ ]] || return 1
  printf '%s/%s' "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]%.git}"
}

refuse() { # BRANCH WHY
  flog WARN "push refused" event=fleet.push_guard.refused branch="$1" why="$2"
  printf 'refused: push to "%s": %s\n' "$1" "$2" >&2
  exit 1
}

hook() { # REMOTE URL, the refs on stdin
  local remote=${1:-} url=${2:-} raw slug="" rref branch out n errf
  # The remote's own URL before any insteadOf (git hands the hook the rewritten
  # one), then what git hands over.
  raw=$(git config --get "remote.$remote.pushurl" 2>/dev/null || git config --get "remote.$remote.url" 2>/dev/null) || raw=$remote
  slug=$(gh_slug "$raw") || slug=$(gh_slug "$url") || return 0
  local -A seen=()
  while read -r _ _ rref _; do
    [[ $rref == refs/heads/* ]] || continue
    branch=${rref#refs/heads/}
    [[ -z ${seen[$branch]:-} ]] || continue
    seen[$branch]=1
    command -v "$GH" >/dev/null 2>&1 || refuse "$branch" "cannot check whether it is in review: no $GH on PATH; the push waits until GitHub can be asked"
    # gh's stderr (an update notice, a warning) is kept apart from its JSON and
    # shown only when it fails.
    errf=$(mktemp) || refuse "$branch" "cannot check whether it is in review: no temp file; the push waits"
    if ! out=$(timeout "$ASK" "$GH" pr list -R "$slug" --head "$branch" --state open --json number,labels 2>"$errf" </dev/null) ||
       ! n=$(jq -er --arg l "$LABEL" 'if type == "array" then [.[] | select(any(.labels[]?; (.name | ascii_downcase) == $l)) | "#\(.number)"] | join(", ") else error end' 2>/dev/null <<<"$out"); then
      out=$(head -c 200 "$errf" | tr '\n' ' ')${out:0:200}
      rm -f -- "${errf:?}"
      refuse "$branch" "cannot check whether it is in review ($GH pr list -R $slug failed: $out); the push waits until GitHub can be asked"
    fi
    rm -f -- "${errf:?}"
    [[ -z $n ]] || refuse "$branch" "PR $n on $slug has label \"$LABEL\": it is in review, and only the reviewer pushes to it (the guard is fleet push-guard's; a reviewer's checkout sheds it with git config --worktree --unset core.hooksPath)"
  done
  return 0
}

# The repo's own hooks folder, found by a wrapper as its hook runs. Fast path,
# bash builtins only: the folder install found (.prev), while no git config
# file has changed since. Otherwise, as install finds it: the worktree-scoped
# one the guard replaced (.prev-wt), else the last core.hooksPath that is no
# fleet-hooks, else the shared hooks; relative to the worktree's top, where git
# runs hooks; then written back to .prev, so a config write (git push -u sets an
# upstream) costs one slow hook, not every one after. A GIT_CONFIG_* override
# takes the slow path and writes nothing back; .prev holds the folder, then the
# HOME and XDG_CONFIG_HOME it was found under, so another home takes the slow
# path. Not seen by the fast path: a change inside an include.path file or the
# system config, includeIf onbranch, a config restored with an older mtime, a
# config write between a slow lookup and its write-back. POSIX sh, so a commit's
# wrappers start as dash, not bash; the wrappers carry it as text.
# shellcheck disable=SC2016 # the wrappers' own variables
RESOLVE='d=${0%/*} prev="" g=${GIT_DIR:-$PWD/.git} c="" e1="" e2=""
x=${GIT_CONFIG_GLOBAL+1}${GIT_CONFIG_SYSTEM+1}${GIT_CONFIG_COUNT+1}${GIT_CONFIG_PARAMETERS+1}${GIT_CONFIG+1}
if [ -z "$x" ] && [ "$d" = "$g/fleet-hooks" ] && [ -f "$d/.prev" ]; then
  { IFS= read -r c <"$g/commondir"; } 2>/dev/null
  case $c in ""|/*) ;; *) c=$g/$c ;; esac
  c=${c:-$g}
  if ! [ "$c/config" -nt "$d/.prev" ] && ! [ "$g/config.worktree" -nt "$d/.prev" ] &&
     ! [ "${HOME:-/nonexistent}/.gitconfig" -nt "$d/.prev" ] &&
     ! [ "${XDG_CONFIG_HOME:-${HOME:-/nonexistent}/.config}/git/config" -nt "$d/.prev" ]; then
    { IFS= read -r prev; IFS= read -r e1; IFS= read -r e2; } <"$d/.prev" 2>/dev/null
    [ "$e1" = "h:${HOME:-}" ] && [ "$e2" = "x:${XDG_CONFIG_HOME:-}" ] || prev=""
  fi
fi
if [ -z "$prev" ]; then
  { IFS= read -r prev <"$d/.prev-wt"; } 2>/dev/null
  [ -n "$prev" ] || prev=$(git config --path --get-all core.hooksPath 2>/dev/null | grep -vE "/fleet-hooks$" | tail -n 1)
  [ -n "$prev" ] || prev=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)/hooks
  case $prev in /*) ;; *) prev=$PWD/$prev ;; esac
  # Kept for the next hook, which then takes the fast path again: only from
  # the folder of this worktree (never one inherited by git worktree add), and
  # only when no GIT_CONFIG_* override of this one command shaped the answer.
  # One file, renamed into place: a racing hook never pairs one environment
  # with the folder another found.
  if [ -z "$x" ] && [ "$d" = "$g/fleet-hooks" ]; then
    { printf "%s\nh:%s\nx:%s\n" "$prev" "${HOME:-}" "${XDG_CONFIG_HOME:-}" >"$d/.prev.$$" &&
      mv -f -- "$d/.prev.$$" "$d/.prev"; } 2>/dev/null
  fi
fi'

install() { # [DIR]
  local dir=${1:-.} top gitdir common prev hooks f
  top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || { err "push-guard: $dir is not in a git worktree"; exit 2; }
  gitdir=$(git -C "$top" rev-parse --absolute-git-dir) || exit 2
  common=$(git -C "$top" rev-parse --path-format=absolute --git-common-dir) || exit 2
  hooks=$gitdir/fleet-hooks
  # git-worktree(1): with extensions.worktreeConfig on, a core.bare=true or
  # core.worktree in the shared config applies to every worktree, which then
  # stop working (a bare repo with worktrees). Refuse rather than move them.
  if [[ $(git -C "$top" config --type=bool --get extensions.worktreeConfig 2>/dev/null) != true ]] &&
     { [[ $(git config --type=bool --file "$common/config" --get core.bare 2>/dev/null) == true ]] ||
       git config --file "$common/config" --get core.worktree >/dev/null; }; then
    err "push-guard: $common/config sets core.bare=true or core.worktree, so a per-worktree hooks path would break every worktree of this repo; not installed"
    exit 2
  fi
  # The hooks folder the repo uses besides this one: the last core.hooksPath in
  # any scope other than ours (relative to the worktree's top, ~ expanded), else
  # the shared .git/hooks. Read afresh on each install, so installing again
  # follows a change. A worktree-scoped one, which ours replaces, is kept in
  # .prev-wt: it outranks the others in git too, and git no longer shows it.
  mkdir -p -- "$hooks" || exit 2
  if [[ $(git -C "$top" config --type=bool --get extensions.worktreeConfig 2>/dev/null) == true ]]; then
    prev=$(git -C "$top" config --worktree --path --get core.hooksPath 2>/dev/null)
    # Another worktree's guard, copied by git worktree add, is no hooks folder of the repo's.
    [[ -z $prev || $prev == "$hooks" || $prev == */fleet-hooks ]] || printf '%s\n' "$prev" >"$hooks/.prev-wt"
  fi
  prev=$(cat -- "$hooks/.prev-wt" 2>/dev/null) ||
    prev=$(git -C "$top" config --path --get-all core.hooksPath | grep -vE -- '/fleet-hooks$' | tail -n 1)
  [[ -n $prev ]] || prev=$common/hooks
  [[ $prev == /* ]] || prev=$top/$prev
  # The repo's other hooks, each a wrapper that finds the repo's hook as it
  # runs and execs it (not a link: a hook that finds its files through $0, as
  # husky's do, needs its real path), so a hook or hooks path the repo adds
  # after install is followed. Every client hook git runs per command gets one;
  # the frequent ones (reference-transaction, post-index-change) only when the
  # repo has them at install, so a commit spawns nothing for them.
  find "$hooks" -maxdepth 1 ! -type d ! -name pre-push ! -name .prev ! -name .prev-wt -delete
  local -a names=(applypatch-msg pre-applypatch post-applypatch pre-commit pre-merge-commit prepare-commit-msg
    commit-msg post-commit pre-rebase post-checkout post-merge post-rewrite pre-auto-gc sendemail-validate)
  for f in "$prev"/*; do
    [[ -f $f && -x $f && ${f##*/} != pre-push && ${f##*/} != *.sample ]] && names+=("${f##*/}")
  done
  for f in $(printf '%s\n' "${names[@]}" | sort -u); do
    # shellcheck disable=SC2016 # the wrapper's own $prev, $h and $@
    printf '#!/bin/sh\n%s\nh=$prev/%s\n[ -x "$h" ] || exit 0\ncase $h in */fleet-hooks/*) exit 0 ;; esac\ncase $(cd -P -- "${h%%/*}" 2>/dev/null && pwd) in */fleet-hooks) exit 0 ;; esac\nexec "$h" "$@"\n' "$RESOLVE" "$f" >"$hooks/$f" &&
      chmod +x "$hooks/$f"
  done
  # The guard first; a guard that is gone refuses, never lets the push through.
  cat >"$hooks/pre-push.new" <<EOF
#!/usr/bin/env bash
# fleet push-guard (klepsydra#596): written by $here/push-guard.sh install
refs=\$(cat; echo .); refs=\${refs%.}
guard=$(printf %q "$here/push-guard.sh")
# git worktree add copies a worktree's config to the new one, this hooks path
# with it: the guard runs only in the worktree it was installed in.
# Only a copy that is plainly another worktree's skips it; any doubt runs it.
own=\$(git rev-parse --absolute-git-dir 2>/dev/null) && [[ -n \$own ]] && own=\$(cd -- "\$own" 2>/dev/null && pwd -P) && own=\$own/fleet-hooks || own=""
mine=\$(cd -- "\${0%/*}" 2>/dev/null && pwd -P)
if [[ -z \$own || -z \$mine || \$own == "\$mine" ]]; then
  [[ -r \$guard ]] || { echo "refused: the push guard \$guard is gone; run fleet push-guard install again" >&2; exit 1; }
  printf '%s' "\$refs" | bash "\$guard" hook "\$@" || exit 1
fi
$RESOLVE
h=\$prev/pre-push
if [[ -x \$h && \$h != */fleet-hooks/* && \$(cd -P -- "\${h%/*}" 2>/dev/null && pwd) != */fleet-hooks ]]; then printf '%s' "\$refs" | "\$h" "\$@"; fi
EOF
  chmod +x "$hooks/pre-push.new" && mv -f -- "$hooks/pre-push.new" "$hooks/pre-push" || exit 2
  if ! git -C "$top" config extensions.worktreeConfig true ||
     ! git -C "$top" config --worktree core.hooksPath "$hooks"; then
    err "push-guard: could not set core.hooksPath for $top"; exit 2
  fi
  # The wrappers' fast path trusts .prev while no config file is newer than it,
  # for the home and XDG folders it was found under (its next lines). Found
  # under a GIT_CONFIG_* override, it is kept for no environment, so the first
  # hook looks again.
  if [[ -n ${GIT_CONFIG_GLOBAL+1}${GIT_CONFIG_SYSTEM+1}${GIT_CONFIG_COUNT+1}${GIT_CONFIG_PARAMETERS+1}${GIT_CONFIG+1} ]]; then
    printf '%s\n-\n-\n' "$prev" >"$hooks/.prev"
  else
    printf '%s\nh:%s\nx:%s\n' "$prev" "${HOME:-}" "${XDG_CONFIG_HOME:-}" >"$hooks/.prev"
  fi
  flog INFO "push guard installed" event=fleet.push_guard.installed worktree="$top"
  printf 'push guard on in %s\n' "$top"
}

handoff() { # PR [-R OWNER/REPO]
  local pr=${1:-}
  local -a repo=()
  [[ $pr =~ ^[0-9]+$ ]] || usage
  shift
  case ${1:-} in
    -R | --repo) [[ -n ${2:-} ]] || usage; repo=(-R "$2") ;;
    '') ;;
    *) usage ;;
  esac
  # The label, made or refreshed (--force: no parsing of an "already exists").
  local out
  out=$("$GH" label create "$LABEL" "${repo[@]}" --force --color "$LABEL_COLOR" --description "$LABEL_DESC" 2>&1) ||
    { err "push-guard: could not make label $LABEL: $out"; exit 1; }
  "$GH" pr edit "$pr" "${repo[@]}" --add-label "$LABEL" >/dev/null || { err "push-guard: could not label PR #$pr $LABEL"; exit 1; }
  flog INFO "PR handed to review" event=fleet.push_guard.handed_to_review pr="$pr" label="$LABEL"
  printf 'PR #%s labelled %s: from now on only its reviewer pushes to it (remove the label to hand it back)\n' "$pr" "$LABEL"
}

case ${1:-} in
  install) shift; (( $# <= 1 )) || usage; install "$@" ;;
  handoff) shift; handoff "$@" ;;
  hook) shift; hook "$@" ;;
  *) usage ;;
esac
