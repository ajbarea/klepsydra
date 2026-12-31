#!/usr/bin/env bash
# Tests for `fleet push-guard`: a worker's worktree refuses every push to
# a branch whose open PR is labelled in-review, however the push is spelled, and
# refuses when it cannot ask GitHub. Real git against a bare repo that an
# insteadOf rule presents as github.com/o/r; a stub gh answers from files.
# Starts no tmux server and touches no network, so it runs without the heavy lock.
# Run: bash fleet/test_push_guard.sh   (PUSH_GUARD=FILE runs it against another
# copy of push-guard.sh, as the mutation check does)
set -uo pipefail
exec </dev/null
unset KERYX_VOICE FLEET_PUSH_GUARD_TIMEOUT GIT_DIR GIT_WORK_TREE XDG_CONFIG_HOME GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS

here=$(cd "$(dirname "$0")" && pwd)
PG=${PUSH_GUARD:-$here/push-guard.sh}
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" PUSH_GUARD || exit 2 # never this machine's own fleet
cleanup() { keep_logs; rm -rf -- "${work:?}"; }
trap cleanup EXIT
cd "$work" || exit 1 # a hook that falls back to $PWD never reaches the caller's checkout
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"
    [[ -z ${GITHUB_ACTIONS:-} ]] || printf '::error file=fleet/test_push_guard.sh::FAIL %s\n' "$1"; fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE

mkdir -p "$work/bin" "$work/home" "$work/state" "$work/rec"
export HOME="$work/home" FLEET_STATE="$work/state" FLEET_LOG="$work/state/log/fleet.log" REC="$work/rec" FLEET_GH="$work/bin/gh"
export GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git config --global init.defaultBranch main
git config --global url."$work/up.git".insteadOf https://github.com/o/r.git
git config --global --add url."$work/up.git".insteadOf git@github.com:o/r.git

# gh: `pr list -R o/r --head B` answers PR #7 labelled in-review when
# $REC/review-B exists, PR #8 with another label when $REC/open-B exists, else
# no PR; $REC/gh-mode makes it fail, print garbage or hang.
cat >"$work/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$REC/gh-calls"
case $(cat "$REC/gh-mode" 2>/dev/null) in
  fail) echo 'HTTP 401: Bad credentials' >&2; exit 1 ;;
  garbage) echo 'Welcome to GitHub CLI'; exit 0 ;;
  oddshape) echo '[1]'; exit 0 ;;
  warn) echo 'A new release of gh is available: 2.0 -> 3.0' >&2 ;;
  hang) exec sleep 30 ;;
esac
case $1 in
  label) [[ -f $REC/label-exists && " $* " != *" --force "* ]] && { echo 'HTTP 422: Label already exists' >&2; exit 1; }; exit 0 ;;
  pr) [[ $2 == edit ]] && exit 0 ;;
esac
b="" r=""; while (( $# )); do case $1 in --head) b=$2; shift ;; -R) r=$2; shift ;; esac; shift; done
[[ $r == o/r ]] || { echo "no repo $r" >&2; exit 1; }
if [[ -f $REC/review-$b ]]; then echo '[{"number":7,"labels":[{"name":"bug"},{"name":"In-Review"}]}]'
elif [[ -f $REC/open-$b ]]; then echo '[{"number":8,"labels":[{"name":"review"}]}]'
else echo '[]'; fi
EOF
chmod +x "$work/bin/gh"

git init -q --bare "$work/up.git"
git -C "$work/up.git" config receive.advertisePushOptions true
git init -q "$work/repo"
r=$work/repo
git -C "$r" commit -q --allow-empty -m base
git -C "$r" remote add origin https://github.com/o/r.git
git -C "$r" push -q origin main main:feat main:other 2>/dev/null
# The worker's worktree, on feat, with the guard; the main checkout is the reviewer's.
git -C "$r" worktree add -q -b feat-local "$work/wt" main
wt=$work/wt
git -C "$wt" branch -q -f feat main
git -C "$wt" switch -q feat
git -C "$wt" branch -q -u origin/feat 2>/dev/null || git -C "$wt" branch -q --set-upstream-to=origin/feat
git -C "$wt" commit -q --allow-empty -m work
git -C "$wt" branch -q -f feat-local feat
up() { git -C "$work/up.git" rev-parse "refs/heads/$1" 2>/dev/null || echo none; }
base=$(git -C "$r" rev-parse main)

echo "fleet push-guard install (#596)"
out=$(bash "$PG" install "$wt" 2>&1); rc=$?
check "install succeeds and says where" "$rc $(has "$out" "push guard on in $wt")" "0 yes"
check "the hooks path is the worktree's own" "$(git -C "$wt" config core.hooksPath)" "$(git -C "$wt" rev-parse --absolute-git-dir)/fleet-hooks"
check "the main checkout keeps its hooks (the reviewer's side)" "$(git -C "$r" config core.hooksPath || echo unset)" "unset"

touch "$REC/review-feat"
# push NAME ARGS...: run `git push ARGS` in the guarded worktree; prints its rc.
# push NAME ARGS...: its output goes to $work/out (o reads it), since each check
# runs it in a subshell.
push() { shift; git -C "$wt" push "$@" >"$work/out" 2>&1; printf '%s' "$?"; }
o() { cat "$work/out"; }

echo "each spelling of a push to a branch in review is refused (#596 review finding 2)"
check "git push origin feat" "$(push a origin feat) $(up feat)" "1 $base"
check "  the refusal names the label and the PR" "$(has "$(o)" 'PR #7 on o/r has label "in-review"')" "yes"
check "bare git push (upstream)" "$(push b) $(up feat)" "1 $base"
check "git push origin HEAD" "$(push c origin HEAD) $(up feat)" "1 $base"
check "git push -u origin HEAD" "$(push d -u origin HEAD) $(up feat)" "1 $base"
check "git push origin HEAD:feat" "$(push e origin HEAD:feat) $(up feat)" "1 $base"
check "git push origin local:feat (another local name)" "$(push f origin feat-local:feat) $(up feat)" "1 $base"
check "git push origin local:refs/heads/feat" "$(push f2 origin feat-local:refs/heads/feat) $(up feat)" "1 $base"
check "git push -o ci.skip origin feat" "$(push g -o ci.skip origin feat) $(up feat)" "1 $base"
check "git push --force origin +feat" "$(push h --force origin +feat) $(up feat)" "1 $base"
check "feat as the second refspec refuses the whole push" "$(push i origin main:other feat) $(up feat) $(up other)" "1 $base $base"
check "git push origin :feat (a deletion)" "$(push j origin :feat) $(up feat)" "1 $base"
check "git push to the URL, not the remote's name" "$(push k https://github.com/o/r.git feat) $(up feat)" "1 $base"
check "git push --repo=origin" "$(push l --repo=origin) $(up feat)" "1 $base"
git -C "$wt" remote add scp git@github.com:o/r.git
check "an scp-style GitHub remote" "$(push m scp feat) $(up feat)" "1 $base"

echo "when GitHub cannot be asked, the push is refused (#596 review finding 4)"
rm -f "$REC/review-feat"
check "FLEET_GH=/bin/false" "$(FLEET_GH=/bin/false push n origin feat) $(up feat) $(has "$(o)" 'cannot check whether it is in review')" "1 $base yes"
check "no gh on PATH" "$(FLEET_GH="$work/no-gh" push o origin feat) $(up feat) $(has "$(o)" 'no ')" "1 $base yes"
echo fail >"$REC/gh-mode"
check "gh fails (HTTP 401)" "$(push p origin feat) $(up feat) $(has "$(o)" 'Bad credentials')" "1 $base yes"
echo garbage >"$REC/gh-mode"
check "gh prints no JSON" "$(push q origin feat) $(up feat)" "1 $base"
echo oddshape >"$REC/gh-mode"
check "gh prints JSON of another shape" "$(push q2 origin feat) $(up feat)" "1 $base"
echo warn >"$REC/gh-mode"
check "a warning on gh's stderr does not hide its answer: in review, refused" "$(touch "$REC/review-feat"; push q3 origin feat) $(up feat) $(has "$(o)" 'has label')" "1 $base yes"
check "  and not in review, through" "$(rm -f "$REC/review-feat"; push q4 origin HEAD:warned) $(up warned)" "0 $(git -C "$wt" rev-parse HEAD)"
echo hang >"$REC/gh-mode"
check "gh gives no answer in time" "$(FLEET_PUSH_GUARD_TIMEOUT=1 push r origin feat) $(up feat)" "1 $base"
rm -f "$REC/gh-mode"

echo "other pushes go through"
check "a PR whose only label is review (not in-review)" "$(touch "$REC/open-feat"; push s origin feat) $(up feat)" "0 $(git -C "$wt" rev-parse feat)"
rm -f "$REC/open-feat"
touch "$REC/review-feat"
git -C "$wt" commit -q --allow-empty -m more
check "a branch with no PR, while feat is in review" "$(push t origin HEAD:fresh) $(up fresh)" "0 $(git -C "$wt" rev-parse HEAD)"
: >"$REC/gh-calls"
check "a tag asks GitHub nothing" "$(git -C "$wt" tag v1; push u origin v1) $(wc -l <"$REC/gh-calls")" "0 0"
git init -q --bare "$work/plain.git"
check "a remote off GitHub asks GitHub nothing" "$(push v "$work/plain.git" feat) $(wc -l <"$REC/gh-calls")" "0 0"
check "the reviewer's checkout pushes to feat" "$(git -C "$r" push -q origin feat-local:feat --force 2>&1; echo $?) $(up feat)" "0 $(git -C "$r" rev-parse feat-local)"
rm -f "$REC/review-feat"

echo "the repo's own hooks still run (#596)"
mkdir -p "$r/.githooks"
# shellcheck disable=SC2016 # the hook's own $1 and $(...), expanded when it runs
printf '#!/bin/sh\necho repo-pre-push "$1"; cat >"%s/pp-stdin"; exit "$(cat "%s/pp-rc" 2>/dev/null || echo 0)"\n' "$REC" "$REC" >"$r/.githooks/pre-push"
printf '#!/bin/sh\necho repo-pre-commit\n' >"$r/.githooks/pre-commit"
chmod +x "$r/.githooks/pre-push" "$r/.githooks/pre-commit"
git -C "$r" config core.hooksPath .githooks
cp -R "$r/.githooks" "$wt/.githooks"
bash "$PG" install "$wt" >/dev/null 2>&1
check "a relative core.hooksPath is followed" "$(head -n 1 "$(git -C "$wt" rev-parse --absolute-git-dir)/fleet-hooks/.prev")" "$wt/.githooks"
check "its pre-commit is linked in" "$(git -C "$wt" commit --allow-empty -m c 2>&1 | grep -c repo-pre-commit)" "1"
check "its pre-push runs after the guard, with git's refs" "$(push w origin feat) $(has "$(o)" 'repo-pre-push origin') $(grep -c ' refs/heads/feat ' "$REC/pp-stdin")" "0 yes 1"
git -C "$wt" commit -q --allow-empty -m next >/dev/null
echo 1 >"$REC/pp-rc"
check "and its refusal still stops the push" "$(push x origin feat)" "1"
rm -f "$REC/pp-rc" "$REC/pp-stdin"
git -C "$wt" commit -q --allow-empty -m next >/dev/null
touch "$REC/review-feat"
check "the repo's pre-push never runs for a refused push" "$(push y origin feat) $([[ -e $REC/pp-stdin ]] && echo ran || echo not-run)" "1 not-run"
rm -f "$REC/review-feat"
bash "$PG" install "$wt" >/dev/null 2>&1
check "installing again keeps the repo's hooks folder" "$(head -n 1 "$(git -C "$wt" rev-parse --absolute-git-dir)/fleet-hooks/.prev")" "$wt/.githooks"
git -C "$r" config --unset core.hooksPath
git -C "$r" worktree add -q -b w-scoped "$work/wtsc" main
git -C "$work/wtsc" config extensions.worktreeConfig true
git -C "$work/wtsc" config --worktree core.hooksPath .wt-hooks
bash "$PG" install "$work/wtsc" >/dev/null 2>&1; bash "$PG" install "$work/wtsc" >/dev/null 2>&1
check "a worktree-scoped hooks folder outlives installing twice" "$(head -n 1 "$(git -C "$work/wtsc" rev-parse --absolute-git-dir)/fleet-hooks/.prev")" "$work/wtsc/.wt-hooks"
# shellcheck disable=SC2088 # git expands the ~, not the shell
git -C "$r" config core.hooksPath '~/.tilde-hooks'
bash "$PG" install "$wt" >/dev/null 2>&1
check "a ~ hooks folder is the home one" "$(head -n 1 "$(git -C "$wt" rev-parse --absolute-git-dir)/fleet-hooks/.prev")" "$HOME/.tilde-hooks"
git -C "$r" config core.hooksPath .githooks
bash "$PG" install "$wt" >/dev/null 2>&1

echo "hooks that find their files through \$0, as husky's do (#596 review r2)"
mkdir -p "$wt/.husky/_" "$wt/.husky"
# shellcheck disable=SC2016 # the hook's own $0
printf '#!/bin/sh\n. "$(dirname "$0")/h"\n' >"$wt/.husky/_/pre-commit"
printf 'echo husky-ran\n' >"$wt/.husky/_/h"
chmod +x "$wt/.husky/_/pre-commit"
git -C "$wt" config core.hooksPath .husky/_
bash "$PG" install "$wt" >/dev/null 2>&1
check "a husky-style pre-commit still runs" "$(git -C "$wt" commit --allow-empty -m h 2>&1 | grep -c husky-ran)" "1"
rm -f "$wt/.husky/_/pre-commit"
check "a hook the repo drops later is skipped, not an error" "$(git -C "$wt" commit -q --allow-empty -m h2 >/dev/null 2>&1; echo $?)" "0"
git -C "$wt" config --unset core.hooksPath
bash "$PG" install "$wt" >/dev/null 2>&1

echo "a hook or hooks path the repo adds after install is followed (#596 review 9)"
git init -q "$work/late"; git -C "$work/late" commit -q --allow-empty -m b; git -C "$work/late" worktree add -q "$work/latew"
bash "$PG" install "$work/latew" >/dev/null 2>&1
printf '#!/bin/sh\necho late-hook-ran\n' >"$work/late/.git/hooks/pre-commit"; chmod +x "$work/late/.git/hooks/pre-commit"
check "  a pre-commit added to .git/hooks after install runs" "$(git -C "$work/latew" commit --allow-empty -m x 2>&1 | grep -c late-hook-ran)" "1"
mkdir -p "$work/latew/.githooks"; printf '#!/bin/sh\necho later-path-ran\n' >"$work/latew/.githooks/pre-commit"; chmod +x "$work/latew/.githooks/pre-commit"
git -C "$work/late" config core.hooksPath .githooks
check "  a core.hooksPath set after install is followed" "$(git -C "$work/latew" commit --allow-empty -m y 2>&1 | grep -c later-path-ran)" "1"

# Once a config file changes, the wrappers find the folder as install does: a
# worktree-scoped one it replaced, a ~ path.
git init -q "$work/slow"; git -C "$work/slow" commit -q --allow-empty -m b; git -C "$work/slow" worktree add -q "$work/sloww"
git -C "$work/sloww" config extensions.worktreeConfig true
git -C "$work/sloww" config --worktree core.hooksPath .wt-hooks
mkdir -p "$work/sloww/.wt-hooks"; printf '#!/bin/sh\necho wt-scoped-ran\n' >"$work/sloww/.wt-hooks/pre-commit"; chmod +x "$work/sloww/.wt-hooks/pre-commit"
bash "$PG" install "$work/sloww" >/dev/null 2>&1
touch -d '+5 seconds' "$work/slow/.git/config"
check "  a worktree-scoped hooks folder the guard replaced still runs after a config change" "$(git -C "$work/sloww" commit --allow-empty -m s 2>&1 | grep -c wt-scoped-ran)" "1"
git -C "$work/slow" worktree add -q "$work/sloww2"; bash "$PG" install "$work/sloww2" >/dev/null 2>&1
mkdir -p "$HOME/.th"; printf '#!/bin/sh\necho tilde-ran\n' >"$HOME/.th/pre-commit"; chmod +x "$HOME/.th/pre-commit"
# shellcheck disable=SC2088 # git expands the ~, not the shell
git -C "$work/slow" config core.hooksPath '~/.th'
check "  a ~ hooks path set after install runs from the home folder" "$(git -C "$work/sloww2" commit --allow-empty -m t 2>&1 | grep -c tilde-ran)" "1"

# The fast path: taken right after install, and back after one slow hook.
git -C "$work/slow" worktree add -q "$work/fast"; bash "$PG" install "$work/fast" >/dev/null 2>&1
fh=$(git -C "$work/fast" rev-parse --absolute-git-dir)/fleet-hooks
check "  install leaves .prev no older than the config it wrote (the fast path is on)" \
  "$([[ $(git -C "$work/fast" rev-parse --absolute-git-dir)/config.worktree -nt $fh/.prev || $work/slow/.git/config -nt $fh/.prev ]] && echo stale || echo fresh)" "fresh"
# The slow path renames a new .prev into place; the fast path never touches it.
ino=$(stat -c '%i %z' "$fh/.prev"); git -C "$work/fast" commit -q --allow-empty -m f0 >/dev/null 2>&1
check "  a commit right after install takes the fast path (.prev left as it was)" "$(stat -c '%i %z' "$fh/.prev")" "$ino"
sleep 1; git -C "$work/fast" config branch.fast.merge refs/heads/x  # as git push -u writes an upstream
git -C "$work/fast" commit -q --allow-empty -m f1 >/dev/null 2>&1
check "  one slow hook after a config write puts the fast path back" "$([[ $work/slow/.git/config -nt $fh/.prev ]] && echo stale || echo fresh)" "fresh"
ino=$(stat -c '%i %z' "$fh/.prev"); git -C "$work/fast" commit -q --allow-empty -m f1b >/dev/null 2>&1
check "  and the next commit takes it" "$(stat -c '%i %z' "$fh/.prev")" "$ino"
mkdir -p "$HOME/.gh-late"; printf '#!/bin/sh\necho global-late-ran\n' >"$HOME/.gh-late/pre-commit"; chmod +x "$HOME/.gh-late/pre-commit"
git -C "$work/slow" config --unset core.hooksPath
git -C "$work/fast" commit -q --allow-empty -m heal1 >/dev/null 2>&1  # .prev fresh again: only the global file changes next
sleep 1; git config --global core.hooksPath "$HOME/.gh-late"
check "  a global hooks path set after install is followed" "$(git -C "$work/fast" commit --allow-empty -m f2 2>&1 | grep -c global-late-ran)" "1"
git config --global --unset core.hooksPath
git -C "$work/fast" commit -q --allow-empty -m heal2 >/dev/null 2>&1
mkdir -p "$HOME/.config/git"; sleep 1; printf '[core]\n\thooksPath = %s\n' "$HOME/.gh-late" >"$HOME/.config/git/config"
check "  an XDG hooks path set after install is followed" "$(git -C "$work/fast" commit --allow-empty -m f3 2>&1 | grep -c global-late-ran)" "1"
rm -f -- "$HOME/.config/git/config"
ln -s "$fh" "$work/loop-hooks"; sleep 1; git -C "$work/slow" config core.hooksPath "$work/loop-hooks"
check "  a hooks path that links back to a fleet-hooks folder is not followed (no loop)" "$(timeout 10 git -C "$work/fast" commit -q --allow-empty -m f4 >/dev/null 2>&1; echo $?)" "0"
git -C "$work/slow" config --unset core.hooksPath
# One command under a GIT_CONFIG_* override never sets the answer for the next.
sleep 1; git config --global core.hooksPath "$HOME/.gh-late"
git -C "$work/fast" commit -q --allow-empty -m f4b >/dev/null 2>&1  # .prev fresh, holding the global path
check "  a commit under GIT_CONFIG_GLOBAL=/dev/null runs no global hook (no fast path under an override)" \
  "$(GIT_CONFIG_GLOBAL=/dev/null git -C "$work/fast" commit --allow-empty -m f5 2>&1 | grep -c global-late-ran)" "0"
check "  a commit under GIT_CONFIG_GLOBAL leaves the next commit its global hooks path" "$(git -C "$work/fast" commit --allow-empty -m f6 2>&1 | grep -c global-late-ran)" "1"
# Another HOME (its config older than .prev) is not served the cached answer.
mkdir -p "$work/homeB" "$work/hb"; printf '#!/bin/sh\necho HB-ran\n' >"$work/hb/pre-commit"; chmod +x "$work/hb/pre-commit"
printf '[core]\n\thooksPath = %s\n' "$work/hb" >"$work/homeB/.gitconfig"; touch -d '-1 hour' "$work/homeB/.gitconfig"
git -C "$work/fast" commit -q --allow-empty -m f7 >/dev/null 2>&1  # .prev fresh under this HOME
check "  a commit under another HOME runs that home's hooks" "$(HOME=$work/homeB git -C "$work/fast" commit --allow-empty -m f8 2>&1 | grep -c HB-ran)" "1"
check "  and the next one back home runs this home's" "$(git -C "$work/fast" commit --allow-empty -m f9 2>&1 | grep -c global-late-ran)" "1"
git -C "$work/slow" worktree add -q "$work/ovr"; GIT_CONFIG_GLOBAL=/dev/null bash "$PG" install "$work/ovr" >/dev/null 2>&1
check "  an install under GIT_CONFIG_GLOBAL caches nothing: the next commit runs the global hooks path" \
  "$(git -C "$work/ovr" commit --allow-empty -m ov 2>&1 | grep -c global-late-ran)" "1"
git config --global --unset core.hooksPath
# Another XDG_CONFIG_HOME (its config older than .prev) is not served the cached answer either.
git -C "$work/fast" commit -q --allow-empty -m fx0 >/dev/null 2>&1  # .prev fresh, XDG unset
mkdir -p "$work/x2/git" "$work/hx2"; printf '#!/bin/sh\necho HX2-ran\n' >"$work/hx2/pre-commit"; chmod +x "$work/hx2/pre-commit"
printf '[core]\n\thooksPath = %s\n' "$work/hx2" >"$work/x2/git/config"; touch -d '-1 hour' "$work/x2/git/config"
check "  a commit under another XDG_CONFIG_HOME runs its hooks" "$(XDG_CONFIG_HOME=$work/x2 git -C "$work/fast" commit --allow-empty -m fx1 2>&1 | grep -c HX2-ran)" "1"
check "  and the next one without it does not" "$(git -C "$work/fast" commit --allow-empty -m fx2 2>&1 | grep -c HX2-ran)" "0"
# A worktree made from a guarded one never writes that one's .prev.
git -C "$work/slow" worktree add -q "$work/own"; bash "$PG" install "$work/own" >/dev/null 2>&1
git -C "$work/own" worktree add -q "$work/copy2" 2>/dev/null
for w in own copy2; do mkdir -p "$work/$w/.hk"; printf '#!/bin/sh\necho RAN-FROM-%s\n' "$w" >"$work/$w/.hk/pre-commit"; chmod +x "$work/$w/.hk/pre-commit"; done
sleep 1; git -C "$work/slow" config core.hooksPath .hk
git -C "$work/own" commit -q --allow-empty -m o0 >/dev/null 2>&1  # own's .prev fresh: its next commit takes the fast path
check "  a worktree made from a guarded one runs its own hooks, not the guarded one's" \
  "$(git -C "$work/copy2" commit --allow-empty -m c1 2>&1 | grep -o 'RAN-FROM-[a-z0-9]*')" "RAN-FROM-copy2"
check "  a commit in a worktree made from a guarded one leaves the guarded one's hooks its own" \
  "$(git -C "$work/own" commit --allow-empty -m o1 2>&1 | grep -o 'RAN-FROM-[a-z0-9]*')" "RAN-FROM-own"
git -C "$work/slow" config --unset core.hooksPath

echo "GitHub remote URLs in every form are checked (#596 review r2)"
for u in https://github.com/o/r https://github.com/o/r.git https://github.com/o/r/ https://github.com/o/r.git/ \
  ssh://git@github.com/o/r.git ssh://git@github.com:22/o/r.git git@github.com:o/r.git git@github.com:123/r.git https://tok@github.com/o/r https://GitHub.com/o/r.git/; do
  check "  $u is asked about (gh failing refuses)" \
    "$(cd "$wt" && printf 'refs/heads/f 1 refs/heads/f 0\n' | FLEET_GH=/bin/false bash "$PG" hook nosuch "$u" >/dev/null 2>&1; echo $?)" "1"
done
check "  a path off GitHub is let through" \
  "$(cd "$wt" && FLEET_GH=/bin/false bash "$PG" hook nosuch /srv/git/r.git <<<'refs/heads/f 1 refs/heads/f 0' >/dev/null 2>&1; echo $?)" "0" # it leaves its input unread

echo "a bare repo with worktrees is left alone (#596 review r2)"
git init -q --bare "$work/b.git"
git -C "$work/b.git" worktree add -q --orphan -b b1 "$work/b1" 2>/dev/null || git -C "$work/b.git" worktree add -q -b b1 "$work/b1"
git -C "$work/b.git" worktree add -q --orphan -b b2 "$work/b2" 2>/dev/null || git -C "$work/b.git" worktree add -q -b b2 "$work/b2"
out=$(bash "$PG" install "$work/b1" 2>&1); rc=$?
check "install refuses and says why" "$rc $(has "$out" 'core.bare=true or core.worktree')" "2 yes"
check "  and the other worktree still works" "$(git -C "$work/b2" status >/dev/null 2>&1; echo $?) $(git -C "$work/b.git" config --get extensions.worktreeConfig || echo unset)" "0 unset"
git -C "$work/b.git" config core.bare yes
check "core.bare=yes (any git boolean) is a bare repo too" "$(bash "$PG" install "$work/b1" >/dev/null 2>&1; echo $?) $(git -C "$work/b.git" config --get extensions.worktreeConfig || echo unset)" "2 unset"

echo "a worktree made from a guarded one is not guarded (#596 review 3, Blocking 1)"
# git worktree add copies config.worktree, the guard's hooks path with it.
git -C "$wt" worktree add -q -b rv-7 "$work/rv7" feat 2>/dev/null
check "  the copy carries the guard's hooks path" "$(git -C "$work/rv7" config --get core.hooksPath)" "$(git -C "$wt" rev-parse --absolute-git-dir)/fleet-hooks"
touch "$REC/review-feat"
git -C "$work/rv7" commit -q --allow-empty -m reviewer
check "  yet the reviewer there pushes to the branch in review" "$(git -C "$work/rv7" push -q origin HEAD:feat --force >/dev/null 2>&1; echo $?) $(up feat)" "0 $(git -C "$work/rv7" rev-parse HEAD)"
check "  while the worker's own worktree is still refused" "$(git -C "$wt" commit -q --allow-empty -m w2; push rv origin feat --force)" "1"
bash "$PG" install "$work/rv7" >/dev/null 2>&1
check "  installing there takes the repo's hooks, not the other guard" "$(grep -c fleet-hooks "$(git -C "$work/rv7" rev-parse --absolute-git-dir)/fleet-hooks/.prev"; [[ -e $(git -C "$work/rv7" rev-parse --absolute-git-dir)/fleet-hooks/.prev-wt ]] && echo prev-wt)" "0"
rm -f "$REC/review-feat"

echo "a guard that is gone refuses (#596)"
mkdir -p "$work/copy"
cp "$PG" "$here/lib.sh" "$here/flog.jq" "$work/copy/"
bash "$work/copy/push-guard.sh" install "$wt" >/dev/null 2>&1
rm -f "$work/copy/push-guard.sh"
check "the hook refuses and says to install again" "$(push z origin feat) $(has "$(o)" 'run fleet push-guard install again')" "1 yes"
bash "$PG" install "$wt" >/dev/null 2>&1

echo "fleet push-guard handoff (#596 review finding 3)"
git init -q "$work/fresh"
: >"$REC/gh-calls"
out=$(cd "$work/fresh" && bash "$PG" handoff 12 -R o/r 2>&1); rc=$?
check "handoff makes the label, labels the PR and says so" "$rc $(has "$out" 'PR #12 labelled in-review')" "0 yes"
check "  gh: label create in-review --force, then pr edit --add-label in-review" \
  "$(grep -o '^label create in-review -R o/r --force\|^pr edit 12 -R o/r --add-label in-review' "$REC/gh-calls" | tr '\n' '|')" \
  "label create in-review -R o/r --force|pr edit 12 -R o/r --add-label in-review|"
check "  and leaves the reviewer's own pushes alone (no guard where it runs)" "$(git -C "$work/fresh" config core.hooksPath || echo unset)" "unset"
touch "$REC/label-exists"
check "a label that exists already is fine" "$(cd "$work/fresh" && bash "$PG" handoff 12 -R o/r >/dev/null 2>&1; echo $?)" "0"
echo fail >"$REC/gh-mode"
check "a failed label is an error" "$(cd "$work/fresh" && bash "$PG" handoff 12 -R o/r 2>&1 >/dev/null | grep -c 'could not make label in-review'; echo "${PIPESTATUS[0]}")" "1
1"
rm -f "$REC/gh-mode" "$REC/label-exists"
check "a PR that is not a number is refused" "$(bash "$PG" handoff x 2>/dev/null; echo $?)" "2"

echo "a free engine's pre-tool hook turns the guard on before its push (#596 review: enforced, not a rule)"
# fleet stub: `fleet push-guard ...` runs the push-guard under test.
# shellcheck disable=SC2016 # the stub's own $1 and $@
printf '#!/usr/bin/env bash\n[[ $1 == push-guard ]] || exit 9\nshift; exec bash %q "$@"\n' "$PG" >"$work/bin/fleet"
chmod +x "$work/bin/fleet"
git -C "$r" worktree add -q -b w2 "$work/wt2" feat
git -C "$r" worktree add -q -b w3 "$work/wt3" feat
gate() { # PAYLOAD [FLEET CMD]: pr_gate_payload's answer for agy
  # shellcheck source=hooks/klepsydra-pr-gate.sh
  ( . "$here/../hooks/klepsydra-pr-gate.sh"; KLEPSYDRA_FLEET_CMD=${2:-$work/bin/fleet} pr_gate_payload agy "$1" )
}
hp() { git -C "$1" config --worktree --get core.hooksPath || echo unset; }
pl() { jq -cn --arg c "$1" --arg d "$2" '{toolInput: {CommandLine: $c}, cwd: $d}'; } # COMMAND CWD
check "a git push call: no deny, and the guard is on in its worktree" "[$(gate "$(pl 'git push origin HEAD:feat' "$work/wt2")")] $(hp "$work/wt2")" "[] $(git -C "$work/wt2" rev-parse --absolute-git-dir)/fleet-hooks"
check "  so that push, to a branch in review, is refused" "$(touch "$REC/review-feat"; git -C "$work/wt2" push origin HEAD:feat >/dev/null 2>&1; echo $?)" "1"
check "an edit whose text says git push installs nothing" \
  "[$(gate "$(jq -cn --arg d "$work/wt3" '{toolInput: {file_path: "x.md", content: "git push origin feat"}, cwd: $d}')")] $(hp "$work/wt3")" "[] unset"
check "a command without push installs nothing" "[$(gate "$(pl 'git status' "$work/wt3")")] $(hp "$work/wt3")" "[] unset"
check "a push from a folder that is no repo is denied: no guard can be on there" "$(has "$(gate "$(pl 'git push' "$work/home")")" "runs in $work/home, which is not a linked git worktree")" "yes"
out=$(gate "$(pl 'git push' "$work/wt3")" /bin/false)
check "when the guard cannot be turned on, the push is denied and says why" "$(has "$out" "push guard could not be turned on in $work/wt3") $(hp "$work/wt3")" "yes unset"
git -C "$r" worktree add -q -b w4 "$work/wt4" feat
check "agy's own Cwd (JSON-quoted, as agy sends it) is where the guard goes" \
  "[$(cd "$work/home" && gate "$(jq -cn --arg d "\"$work/wt4\"" '{toolCall: {args: {CommandLine: "git -C . push origin HEAD:feat", Cwd: $d}}, cwd: ""}')")] $(hp "$work/wt4")" \
  "[] $(git -C "$work/wt4" rev-parse --absolute-git-dir)/fleet-hooks"
for c in 'git stash push -m wip' 'git commit -m "fix push guard"' 'echo pushing; git status' 'docker push img'; do
  check "not a git push, so never denied even when the guard cannot install: $c" "[$(gate "$(pl "$c" "$work/wt3")" /bin/false)]" "[]"
done
mkdir -p "$work/wt3/sub"
for c in 'git push' 'git -C sub push origin x' 'git --no-pager push' 'make && git push -u origin HEAD' '(git push)'; do
  check "a git push however spelled is denied when the guard cannot install: $c" "$(has "$(gate "$(pl "$c" "$work/wt3")" /bin/false)" 'push guard could not be turned on')" "yes"
done

echo "agy's real shape: cd WORKTREE && git push from a folder that is no repo (#596 review 2, Blocking 1)"
agy_pl() { jq -cn --arg c "$1" --arg d "\"$work/home\"" '{toolCall: {args: {CommandLine: $c, Cwd: $d}}}'; } # COMMAND: agy's payload, run from its home folder
for spec in "w5|cd $work/wt5 && git push -u origin HEAD:feat" "w6|git -C $work/wt6 push origin HEAD:feat" \
  "w7|bash -c 'cd $work/wt7 && git push'" "w8|cd $work/wt8; \`git push\`" "w9|cd $work/wt9 && /usr/bin/git push" \
  "w10|cd $work && git -C \"wt 10\" push" "w11|pushd $work/wt11 >/dev/null && timeout 60 git push origin x"; do
  b=${spec%%|*} c=${spec#*|} d=$work/wt${b#w}
  [[ $b == w10 ]] && d="$work/wt 10"
  git -C "$r" worktree add -q -b "$b" "$d" feat
  check "the guard goes where the push runs, not agy's Cwd: $c" "[$(gate "$(agy_pl "$c")")] $(hp "$d")" "[] $(git -C "$d" rev-parse --absolute-git-dir)/fleet-hooks"
done
check "  and agy's home folder, no repo, gets nothing" "$(git -C "$work/home" rev-parse --git-dir 2>/dev/null || echo none)" "none"
# shellcheck disable=SC2016 # the payload's own $WT, never expanded here
check "a folder only a variable names is denied: it cannot be told before the push" "$(has "$(gate "$(agy_pl 'cd "$WT" && git push')")" 'cannot be told before it runs')" "yes"
check "a worktree the same command makes is denied: no guard can be on it yet" "$(has "$(gate "$(agy_pl "git -C $r worktree add $work/later && cd $work/later && git push")")" "runs in $work/later, which is not a linked git worktree")" "yes"
for c in 'git push --no-verify' 'git push --no-veri origin x' 'git -c core.hooksPath=/dev/null push' 'git -c core.hookspath= push' 'GIT_DIR=x git push' 'git --git-dir=x push' 'git --work-tree x push' "echo 'git push' | bash" 'git push "x'; do
  check "a push that would get round the guard is denied: $c" "$(has "$(gate "$(pl "$c" "$work/wt2")")" 'does not run')" "yes"
done
git -C "$r" worktree add -q -b w12 "$work/wt12" feat
git -C "$r" worktree add -q -b w13 "$work/wt13" feat
check "Copilot's workingDirectory is where the guard goes" \
  "[$(gate "$(jq -cn --arg d "$work/wt12" '{toolArgs: ({command: "git push"} | tojson), workingDirectory: $d}')")] $(hp "$work/wt12")" "[] $(git -C "$work/wt12" rev-parse --absolute-git-dir)/fleet-hooks"
check "a payload that names no folder: the hook's own" \
  "[$(cd "$work/wt13" && gate '{"toolInput": {"CommandLine": "git push"}}')] $(hp "$work/wt13")" "[] $(git -C "$work/wt13" rev-parse --absolute-git-dir)/fleet-hooks"
git -C "$r" worktree add -q -b w14 "$work/wt14" feat
git -C "$r" worktree add -q -b w15 "$work/wt15" feat
check "a call that reaches another worktree is denied, and that worktree is left unguarded (a reviewer's)" \
  "$(has "$(gate "$(pl "(cd $work/wt15 && git status) && git push" "$work/wt14")")" "reaches the worktree $work/wt15") $(hp "$work/wt15")" "yes unset"
check "  so a cd there into a folder that is no repo denies nothing" "[$(gate "$(pl "(cd $work/home && true) && git status && git push" "$work/wt14")")]" "[]"
git -C "$r" worktree add -q -b w17 "$work/wt17" feat
check "  and a cd in a pipe ends there too" "[$(gate "$(pl "cd $work/home | true; git push" "$work/wt17")")] $(hp "$work/wt17")" "[] $(git -C "$work/wt17" rev-parse --absolute-git-dir)/fleet-hooks"
check "  and popd comes back from pushd" "[$(gate "$(pl "pushd $work/home; popd; git push" "$work/wt12")")]" "[]"
git -C "$r" worktree add -q -b w16 "$work/wt16" feat
check "find -exec git push is a push where find runs" "[$(gate "$(pl 'find . -maxdepth 0 -exec git push \;' "$work/wt16")")] $(hp "$work/wt16")" "[] $(git -C "$work/wt16" rev-parse --absolute-git-dir)/fleet-hooks"
# shellcheck disable=SC2016 # the payloads' own variables, never expanded here
for c in '$GIT push' '${GIT:-git} push origin x' 'git $OPTS push'; do
  check "a git that only a variable names is denied: $c" "$(has "$(gate "$(pl "$c" "$work/wt2")")" 'does not run')" "yes"
done
echo "a call that reaches a worktree it does not push from is denied (#596 reviews 4, 5)"
reach() { # NAME COMMAND: run from @X@, reaching another worktree @O@: denied, @O@ never guarded
  local o=$work/r-$1-o x=$work/r-$1-x
  git -C "$r" worktree add -q -b "r-$1-o" "$o" feat; git -C "$r" worktree add -q -b "r-$1-x" "$x" feat
  local c=${2//@O@/$o}; c=${c//@X@/$x} # placeholders no temp folder name can hold
  check "  $2: denied, the other worktree unguarded" "$(has "$(gate "$(pl "$c" "$x")")" 'does not run') $(hp "$o")" "yes unset"
}
reach g1 '{ cd @O@; } | cat; git push'
reach g2 'cd @O@ || cd @X@; git push'
reach g3 '(case a in a) true;; esac; cd @O@); git push'
reach g4 'if false; then cd @O@; fi; git push'
git init -q "$work/m1"; git -C "$work/m1" commit -q --allow-empty -m base
check "a push from a repo's main checkout is denied, and nothing is installed there" \
  "$(has "$(gate "$(pl 'git push' "$work/m1")")" 'not a linked git worktree') $(git -C "$work/m1" config --get core.hooksPath || echo unset)" "yes unset"
check "  a main checkout the call reaches gets the guard too (a net for a misplaced push), with no deny" \
  "[$(gate "$(pl "cd $r && git fetch -q 2>/dev/null; cd $work/wt2 && git push" "$work/home")")] $(git -C "$r" config --worktree --get core.hooksPath || echo unset)" "[] $r/.git/fleet-hooks"
# The walk places the push in a worktree, bash runs it in the main checkout (agy's Cwd).
git init -q "$work/m2"; git -C "$work/m2" commit -q --allow-empty -m base
git -C "$work/m2" remote add origin https://github.com/o/r.git
git -C "$work/m2" worktree add -q -b m2w "$work/m2w"
check "  a cd later in a piped group: the main checkout it really runs in is guarded" \
  "[$(gate "$(pl "{ echo hi; cd $work/m2w; } | cat; git push origin HEAD:feat" "$work/m2")")] $(git -C "$work/m2" config --worktree --get core.hooksPath || echo unset)" "[] $work/m2/.git/fleet-hooks"
touch "$REC/review-feat"
check "  so that push, to a branch in review, is refused" "$(git -C "$work/m2" push -q origin HEAD:feat >/dev/null 2>&1; echo $?)" "1"
rm -f "$REC/review-feat"
git -C "$r" worktree add -q -b w18 "$work/wt18" feat
check "flock -c TEXT is read like bash -c: the guard goes where its push runs" \
  "[$(gate "$(pl "flock -o $work/l -c 'cd $work/wt18 && git push'" "$work/home")")] $(hp "$work/wt18")" "[] $(git -C "$work/wt18" rev-parse --absolute-git-dir)/fleet-hooks"
git -C "$r" worktree add -q -b w19 "$work/wt19" feat
check "flock FILE git -c KEY=VALUE push: git's -c is git's, and the guard goes on" \
  "[$(gate "$(pl "flock -o $work/l git -c http.postBuffer=524288000 push origin HEAD:w19" "$work/wt19")")] $(hp "$work/wt19")" "[] $(git -C "$work/wt19" rev-parse --absolute-git-dir)/fleet-hooks"
check "  and flock FILE git -c core.hooksPath=... push is denied" "$(has "$(gate "$(pl "flock -o $work/l git -c core.hooksPath=/dev/null push" "$work/wt19")")" 'does not run')" "yes"
for c in "cd $work/wt2 & git push" "timeout 5 cd $work/wt2; git push" "coproc cd $work/wt2; git push" "f() { cd $work/wt2; }; git push" "CDPATH=$work cd wt2 && git push"; do
  check "a cd the walk cannot place is denied beside a push: $c" "$(has "$(gate "$(pl "$c" "$r")")" 'cannot be told')" "yes"
done
check "  a push sent to the background with no cd is not" "[$(gate "$(pl 'git push &' "$work/wt2")")]" "[]"
for c in "{ cd $work/wt2; } | cat; git push" "echo | while read l; do cd $work/wt2; done; git push" "if cd $work/wt2; then :; fi | cat; git push"; do
  check "a cd inside a compound command is denied beside a push: $c" "$(has "$(gate "$(pl "$c" "$r")")" 'cannot be told')" "yes"
done
for c in "cd $work/wt2 && git push origin HEAD:x &>/dev/null" "cd $work/wt2 && git commit -q --allow-empty -m 'fix parse() (#3)' && git push" "cd $work/wt2 && git commit -q --allow-empty -m 'drop the old function guard (unused)' && git push"; do
  check "an ordinary worker push is not denied: $c" "[$(gate "$(pl "$c" "$r")")]" "[]"
done
git -C "$r" worktree add -q -b w20 "$work/wt20" feat
check "a wrapper named by its path is still a wrapper: /usr/bin/flock -c" \
  "[$(gate "$(pl "/usr/bin/flock -o $work/l -c 'cd $work/wt20 && git push'" "$r")")] $(hp "$work/wt20")" "[] $(git -C "$work/wt20" rev-parse --absolute-git-dir)/fleet-hooks"
check "  a push from the main checkout gets the main-checkout reason" "$(has "$(gate "$(pl 'git push' "$r")")" 'not a linked git worktree')" "yes"
check "  a reached folder that is no worktree is passed over" "[$(gate "$(pl "(cd $work/home && true) && git push" "$work/wt2")")]" "[]"
for c in 'eval cd /tmp; git push' 'env -C /tmp git push' 'sudo -D /tmp git push'; do
  check "a push whose folder a wrapper or eval moves is denied: $c" "$(has "$(gate "$(pl "$c" "$work/wt2")")" 'does not run')" "yes"
done
# shellcheck disable=SC2016 # the payload's own $PY, never expanded here
check "a variable command that is not git is let be: \$PY tool.py push" "[$(gate "$(pl '$PY tool.py push' "$work/wt2")")]" "[]"

# shellcheck source=hooks/klepsydra-pr-gate.sh
check "a push the scanner cannot read (no python3) is denied" \
  "$(has "$( . "$here/../hooks/klepsydra-pr-gate.sh"; pr_scan() { return 1; }; pr_gate_payload agy "$(pl 'git push' "$work/wt2")")" 'could not be read for the push guard')" "yes"
check "a guard already on is not installed again" "$(touch "$(git -C "$work/wt2" rev-parse --absolute-git-dir)/fleet-hooks/marker"; gate "$(pl 'git push' "$work/wt2")" /bin/false; ls "$(git -C "$work/wt2" rev-parse --absolute-git-dir)/fleet-hooks/marker")" "$(git -C "$work/wt2" rev-parse --absolute-git-dir)/fleet-hooks/marker"

echo "refuse checkout -B / switch -C on a branch another worktree has checked out (#679)"
git -C "$r" worktree add -q -b bm-own "$work/bm-own" feat
git -C "$r" worktree add -q --detach "$work/bm-rev" feat
for c in \
  'git checkout -B bm-own origin/bm-own' \
  'git checkout -Bbm-own origin/bm-own' \
  'git switch -C bm-own origin/bm-own' \
  'git switch --force-create=bm-own origin/bm-own' \
  'git switch --force-c bm-own origin/bm-own' \
  'git switch --force-cr=bm-own origin/bm-own'; do
  out=$(gate "$(pl "$c" "$work/bm-rev")")
  check "  refused in another worktree: $c" \
    "$(has "$out" "checked out in another worktree ($work/bm-own)") $(has "$out" "Work detached") $(has "$out" "git push --force-with-lease origin HEAD:bm-own")" \
    "yes yes yes"
done
check "  refused via git -C from outside" \
  "$(has "$(gate "$(pl "git -C $work/bm-rev checkout -B bm-own" "$work/home")")" "checked out in another worktree")" "yes"
check "  refused via cd from outside" \
  "$(has "$(gate "$(pl "cd $work/bm-rev && git switch -C bm-own" "$work/home")")" "checked out in another worktree")" "yes"
# shellcheck disable=SC2016 # the payloads' own placeholders, never expanded here
for c in 'printf bm-own | xargs -I% git checkout -B % origin/bm-own' 'printf bm-own | xargs -I BR git switch -C BR' \
  "printf bm-own | xargs -I% sh -c 'git checkout -B % origin/bm-own'" "printf bm-own | xargs -I% bash -c 'git switch -C %'" \
  "printf bm-own | xargs -I% flock l -c 'git checkout -B % main'" "printf bm-own | xargs -I% find . -maxdepth 0 -exec git checkout -B % feat \\;" \
  "printf bm-own | \"xargs\" -I% git checkout -B % main" "printf bm-own | x\\args -I% git switch -C %" "printf bm-own | xa''rgs -I% git checkout -B % main"; do
  check "  refused when xargs fills in the name: $c" "$(has "$(gate "$(pl "$c" "$work/bm-rev")")" "xargs' to fill in")" "yes"
done
for c in "git worktree add -q --detach $work/bm-new feat && cd $work/bm-new && git checkout -B bm-own" \
  "git -C $work/bm-new switch -C bm-own" "find $work -name bm-x -exec git -C {} checkout -B bm-own \\;"; do
  check "  refused in a folder that is no worktree yet: $c" "$(has "$(gate "$(pl "$c" "$work/bm-rev")")" "is not a git worktree yet")" "yes"
done
git -C "$r" worktree add -q -b bm-reb "$work/bm-reb" feat
reb_gd=$(git -C "$work/bm-reb" rev-parse --absolute-git-dir)
mkdir -p "${reb_gd:?}/rebase-merge"
printf 'refs/heads/bm-reb\n' >"$reb_gd/rebase-merge/head-name"
git -C "$work/bm-reb" checkout -q --detach
check "  refused while the holder is stopped mid-rebase (listed detached)" \
  "$(has "$(gate "$(pl 'git checkout -B bm-reb origin/feat' "$work/bm-rev")")" "checked out in another worktree ($work/bm-reb)")" "yes"
printf 'refs/heads/bm-other\n' >"$reb_gd/rebase-merge/head-name"
check "  allowed when the stopped rebase holds another branch" "[$(gate "$(pl 'git checkout -B bm-reb origin/feat' "$work/bm-rev")")]" "[]"
rm -rf -- "${reb_gd:?}/rebase-merge"
printf 'bm-reb\n' >"$reb_gd/BISECT_START"
check "  and mid-bisect" \
  "$(has "$(gate "$(pl 'git checkout -B bm-reb origin/feat' "$work/bm-rev")")" "checked out in another worktree ($work/bm-reb)")" "yes"
rm -f -- "${reb_gd:?}/BISECT_START"
check "  allowed once the holder is plainly detached" "[$(gate "$(pl 'git checkout -B bm-reb origin/feat' "$work/bm-rev")")]" "[]"
check "  allowed on the worktree's own branch" "[$(gate "$(pl 'git checkout -B bm-own' "$work/bm-own")")]" "[]"
git -C "$r" branch -q bm-free feat
# shellcheck disable=SC2016 # the payloads' own $BR and $GIT, never expanded here
for c in 'git checkout -B bm-free' 'git checkout -b bm-own' 'git switch -c bm-own' 'git branch -D bm-own' 'echo "git checkout -B bm-own"' \
  'git checkout -- -Bbm-own' 'git switch --forc bm-own' 'git branch -f bm-own origin/bm-own' \
  'git log --grep xargs && git checkout -B bm-free' 'git commit -qm "xargs fix" && git switch -C bm-free' \
  'git checkout "$BR"' '$GIT checkout main' 'git log --format=%s main..bm-own'; do
  check "  allowed when safe or not a force-move: $c" "[$(gate "$(pl "$c" "$work/bm-rev")")]" "[]"
done
# shellcheck disable=SC2016 # the payloads' own $B and $(...), never expanded here
for c in 'B=bm-own; git checkout -B "$B" origin/bm-own' 'git checkout -B $(echo bm-own) origin/bm-own' \
  'git checkout -B bm-own origin/bm-own "unclosed' '$GIT checkout -B bm-own origin/bm-own' \
  'echo "git checkout -B bm-own" | bash' 'git $OPTS checkout -B bm-own' 'git ${V:+-v} switch -C bm-own' \
  'echo bm-own | xargs git checkout -B' 'echo bm-own | xargs -I{} git switch -C {}' \
  "cd \"\$WT\" && git checkout -B bm-own" 'git -C "$WT" switch -C bm-own'; do
  check "  refused when it cannot be read: $c" "$(has "$(gate "$(pl "$c" "$work/bm-rev")")" "so it does not run (klepsydra#679)")" "yes"
done
# shellcheck source=hooks/klepsydra-pr-gate.sh
check "  a force-move the scanner cannot read (no python3) is refused" \
  "$(has "$( . "$here/../hooks/klepsydra-pr-gate.sh"; pr_scan() { return 1; }; branch_move_guard "$(pl 'git checkout -B bm-own' "$work/bm-rev")")" 'could not be read for the branch-move guard')" "yes"
# shellcheck source=hooks/klepsydra-pr-gate.sh
check "  a plain checkout the scanner cannot read is let be" \
  "[$( . "$here/../hooks/klepsydra-pr-gate.sh"; pr_scan() { return 1; }; branch_move_guard "$(pl 'git checkout main' "$work/bm-rev")")]" "[]"
main_br=$(git -C "$r" branch --show-current)
out=$(gate "$(pl "git checkout -B $main_br origin/$main_br" "$work/bm-rev")")
check "  the main checkout's branch is refused with no push advice" \
  "$(has "$out" "checked out in another worktree") $(has "$out" "push with") $(has "$out" "changes only by pull request")" "yes no yes"
git -C "$r" checkout -q -b bm-trunk
out=$(gate "$(pl "git checkout -B bm-trunk origin/bm-trunk" "$work/bm-rev")")
check "  so is any branch the main checkout holds" "$(has "$out" "push with") $(has "$out" "changes only by pull request")" "no yes"
git -C "$r" checkout -q "$main_br" && git -C "$r" branch -q -D bm-trunk
git -C "$r" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/bm-own
out=$(gate "$(pl "git checkout -B bm-own origin/bm-own" "$work/bm-rev")")
check "  and the default branch (origin/HEAD)" "$(has "$out" "push with") $(has "$out" "changes only by pull request")" "no yes"
git -C "$r" symbolic-ref -d refs/remotes/origin/HEAD
# shellcheck source=hooks/klepsydra-pr-gate.sh disable=SC2329 # command() shadows the builtin for the guard
check "  a force-move with no jq to read it is refused" \
  "$(has "$( . "$here/../hooks/klepsydra-pr-gate.sh"; command() { [[ $2 == jq ]] && return 1; builtin command "$@"; }; branch_move_guard "$(pl 'git checkout -B bm-own' "$work/bm-rev")")" 'jq is not installed')" "yes"
echo "the branch-move guard agrees with git itself on each spelling (#679)"
git -C "$r" worktree add -q -b dm-own "$work/dm-own" feat
git -C "$r" worktree add -q --detach "$work/dm-rev" feat
dm_base=$(git -C "$r" rev-parse dm-own)
dm_to=$(git -C "$r" commit-tree "dm-own^{tree}" -p dm-own -m moved)
for c in \
  "git checkout -B dm-own $dm_to" "git checkout -qB dm-own $dm_to" "git checkout -fB dm-own $dm_to" \
  "git checkout -Bdm-own $dm_to" "git checkout -qBdm-own $dm_to" "git checkout --force -B dm-own $dm_to" \
  "git checkout -q -B dm-own $dm_to" "git checkout -b dm-x1 $dm_to" "git checkout -bB dm-own $dm_to" \
  "git checkout -q dm-own" "git checkout --detach $dm_to" \
  "git switch -C dm-own $dm_to" "git switch -qC dm-own $dm_to" "git switch -fC dm-own $dm_to" \
  "git switch --force-create dm-own $dm_to" "git switch --force-create=dm-own $dm_to" \
  "git switch --force-c dm-own $dm_to" "git switch --force-cr=dm-own $dm_to" "git switch --forc dm-own $dm_to" \
  "git switch -c dm-x2 $dm_to" "git switch -qc dm-x3 $dm_to" "git switch -q --detach $dm_to" \
  "git checkout --ignore-other-worktrees -B dm-own $dm_to" "git switch --ignore-other-worktrees -C dm-own $dm_to"; do
  guard=$(gate "$(pl "$c" "$work/dm-rev")")
  # Git 2.44 and later refuse -B/-C on a branch another worktree holds unless
  # --ignore-other-worktrees; the guard covers older git, so git runs without that check.
  g=${c/ checkout / checkout --ignore-other-worktrees }
  (cd "$work/dm-rev" && eval "${g/ switch / switch --ignore-other-worktrees }" >/dev/null 2>&1) || true
  moved=no; [[ $(git -C "$r" rev-parse dm-own) == "$dm_base" ]] || moved=yes
  refused=no; [[ $guard == *"checked out in another worktree"* ]] && refused=yes
  check "  git moves the branch iff the guard refuses: $c" "$refused" "$moved"
  git -C "$r" update-ref refs/heads/dm-own "$dm_base"
  git -C "$work/dm-rev" checkout -q --detach "$dm_base" 2>/dev/null
  git -C "$work/dm-own" reset -q --hard
done

check "brief-tail names the detached review workflow (#679)" \
  "$(grep -c 'klepsydra#679.*git push --force-with-lease origin HEAD:<branch>' "$here/brief-tail.md")" "1"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
