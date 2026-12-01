#!/usr/bin/env bash
# brief.sh NAME BODY-FILE: write task-NAME.src in the fleet's state folder as
# BODY-FILE's text followed by the canonical brief tail (brief-tail.md), the
# rules every brief shares. A brief it replaces is kept in archive/briefs/.
# A body that opens a PR (gh pr create) must label it engine:<x>, and a
# free-engine one waits while FLEET_REVIEW_CAP PRs wait for review (#618).
# brief.sh --check [FILE...]: list the briefs (default: every task-*.src) whose
# shared rules differ from what --refresh would write; fails when any does.
# brief.sh --refresh [FILE...]: rewrite those briefs with the current tail.
# Each keeps its body and any line added after its shared rules. A line that
# any version of the tail ever held (word for word, or by its label: its text
# before the first ":") is an old rule and gives way to the current tail, so a
# rule without a colon or with a renamed label never piles up (#262). The old
# brief is kept in archive/briefs/.
set -u
FLEET_TARGET=fleet::brief
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
TAIL=$here/brief-tail.md
# Every mode writes the tail: a missing or empty one (a checkout mid-switch, an
# editor's rewrite) would strip every brief's rules, so nothing runs without it.
if ! grep -q '^Resources: ' "$TAIL" 2>/dev/null; then
  flog ERROR "brief refused: the shared rules file is missing, empty or has no Resources: line" tail="$TAIL"
  err "no shared rules at $TAIL; nothing written"
  exit 2
fi
# Copy brief FILE into archive/briefs/ as NAME; fails when the copy is not made.
archive() { # FILE NAME
  mkdir -p -- "$FLEET_STATE/archive/briefs" && cp -- "$1" "$FLEET_STATE/archive/briefs/$2"
}
# The shared rules with this machine's briefing folder filled in (#531).
render_tail() { briefing_paths <"$TAIL"; }
# A unique archive stamp: two writes in one second never share a name.
stamp() { printf '%s-%s' "$(date +%Y%m%d-%H%M%S.%N)" "$$"; }
# A brief's shared rules: from its "Resources:" line on.
rules() { sed -n '/^Resources: /,$p' "$1"; }
# Every line of the current tail and of each committed version of it (from
# this checkout's history; without one, the current tail alone).
tail_lines() {
  local root
  render_tail | grep .
  root=$(git -C "$here" rev-parse --show-toplevel 2>/dev/null) || return 0
  git -C "$root" log --format='commit %H' --name-only --follow -- fleet/brief-tail.md 2>/dev/null |
    awk '/^commit / { h = $2; next } NF { print h, $0 }' |
    while read -r h path; do git -C "$root" show "$h:$path" 2>/dev/null; done | briefing_paths | grep .
}

# BRIEF as the current tail would have it: its body, the tail, then the lines
# added after its old rules, less any line that is an old rule (tail_lines),
# word for word or by its label.
current() { # BRIEF
  sed '/^Resources: /,$d' "$1"
  render_tail
  # ENVIRON, not -v: awk would read a backslash in a rule as an escape.
  rules "$1" | LABELS=$tail_labels OLD=$tail_old awk 'BEGIN {
      n = split(ENVIRON["LABELS"], l, "\n"); for (i = 1; i <= n; i++) rule[l[i]] = 1
      n = split(ENVIRON["OLD"], o, "\n"); for (i = 1; i <= n; i++) was[o[i]] = 1 }
    { label = $0; sub(/:.*/, "", label) } !($0 in was) && !($0 ~ /:/ && label in rule) && NF { print }'
}
if [[ ${1:-} == --check || ${1:-} == --refresh ]]; then
  tail_old=$(tail_lines | sort -u)
  tail_labels=$(grep ':' <<<"$tail_old" | sed 's/:.*//' | sort -u)
fi
# Whether BRIEF already reads as current() would write it (blank lines aside).
up_to_date() { cmp -s <(grep . "$1") <(current "$1" | grep .); }

if [[ ${1:-} == --check ]]; then
  shift
  stale=0
  (( $# )) || set -- "$FLEET_STATE"/task-*.src
  for f in "$@"; do
    [[ -e $f ]] || continue
    # A tail rule it lacks, an old rule it still carries, or one twice.
    if ! up_to_date "$f"; then
      echo "stale: ${f##*/}"
      stale=1
    fi
  done
  exit "$stale"
fi
if [[ ${1:-} == --refresh ]]; then
  shift
  (( $# )) || set -- "$FLEET_STATE"/task-*.src
  failed=0
  for f in "$@"; do
    [[ -e $f ]] || continue
    # An unreadable brief would rebuild as the tail alone: its body is lost.
    if [[ ! -r $f ]]; then
      flog ERROR "brief not refreshed: it cannot be read; the old one stays" path="$f"
      err "cannot read ${f##*/}; left as it was"
      failed=1
      continue
    fi
    up_to_date "$f" && continue
    # No temp file beside it, or no archive copy: no rewrite.
    if ! tmp=$(mktemp "$f.XXXXXX"); then
      flog ERROR "brief not refreshed: no temp file could be made beside it; the old one stays" path="$f"
      err "cannot write beside ${f##*/}; left as it was"
      failed=1
      continue
    fi
    if ! archive "$f" "${f##*/}.$(stamp)"; then
      rm -f -- "${tmp:?}"
      flog ERROR "brief not refreshed: its archive copy could not be written; the old one stays" path="$f"
      err "could not archive ${f##*/}; left as it was"
      failed=1
      continue
    fi
    if ! current "$f" >"$tmp" || ! grep -q '^Resources: ' "$tmp"; then
      rm -f -- "${tmp:?}"
      flog ERROR "brief not refreshed: building it failed; the old one stays" path="$f"
      err "could not refresh ${f##*/}; left as it was"
      failed=1
      continue
    fi
    mv -f -- "$tmp" "$f"
    flog INFO "brief refreshed with the current shared rules" path="$f" lines="$(wc -l <"$f")"
    echo "refreshed: ${f##*/}"
  done
  exit "$failed"
fi
(( $# == 2 )) || { err "usage: brief.sh NAME BODY-FILE | brief.sh --check | brief.sh --refresh"; exit 2; }
name=$1 body=$2
[[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || { err "a brief name is lowercase letters, digits and dashes: $name"; exit 2; }
[[ -r $body ]] || { err "no body at $body"; exit 2; }
if grep -q '^Resources: ' "$body"; then err "$body already has the shared rules; give the body only"; exit 2; fi

# One PR-sized item a session (#515): a body that names issues or PRs in more
# than one repo (REPO#N, REPO #N, OWNER/REPO#N or a github.com link) is a warning. A
# name counts only when it is a repo under FLEET_REPOS_ROOT, so "the PR" is no repo.
repos_named() { # BODY
  local root=${FLEET_REPOS_ROOT:-$HOME/ajsoftworks} r
  grep -oE '(github\.com/[A-Za-z0-9_.-]+/)[A-Za-z0-9_.-]+/(pull|issues)/[0-9]+|([A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+ ?#[0-9]+' -- "$1" 2>/dev/null |
    sed -E 's|^github\.com/[^/]+/([^/]+)/.*|\1|; s| ?#.*||; s|.*/||' | LC_ALL=C sort -u |
    while IFS= read -r r; do [[ -e $root/$r/.git ]] && printf '%s\n' "$r"; done
}
repos=$(repos_named "$body")
if (( $(grep -c . <<<"$repos") > 1 )); then
  flog WARN "brief names more than one repo's issues or PRs; one PR-sized item a session" name="$name" repos="$(paste -sd' ' - <<<"$repos")"
  printf "warning: brief %s names issues or PRs in %s; one PR-sized item a session keeps its context small (chain briefs instead)\n" "$name" "$(paste -sd' ' - <<<"$repos" | sed 's/ /, /g')" >&2
fi

# Every PR a fleet lane opens names its engine (#618): a body that opens one
# (gh pr create) must pass --label engine:<agy|copilot|opus|sonnet>. A free-engine
# one (that label is agy or copilot, or the name starts agy- or copilot-) is
# refused while the review queue is at its cap (review-cap.sh).
if grep -qiE 'gh pr create' -- "$body"; then
  # Every engine the body's labels name: one free engine among them makes it a
  # free-engine brief, whichever comes first.
  engine=$(grep -oE -- "(--label|-l)[ =][\"']?([A-Za-z0-9:._-]+,)*engine:(agy|copilot|opus|sonnet)" "$body" | sed 's/.*engine://' | sort -u)
  if [[ -z $engine ]]; then
    flog ERROR "brief refused: it opens a PR with no engine label" name="$name"
    err "brief $name opens a PR (gh pr create) without --label engine:<agy|copilot|opus|sonnet>; add the lane's engine label to that command; nothing written"
    exit 2
  fi
  if grep -qxE 'agy|copilot' <<<"$engine" || [[ $name == agy-* || $name == copilot-* ]]; then
    # shellcheck source=fleet/review-cap.sh
    . "$here/review-cap.sh"
    review_cap_gate "brief $name" || exit "$?"
  fi
fi

out=$FLEET_STATE/task-$name.src
# As the refresh: a temp file first, then the archive copy, then a checked write.
if ! tmp=$(mktemp "$out.XXXXXX"); then
  flog ERROR "brief not written: no temp file could be made beside it" name="$name" path="$out"
  err "cannot write beside ${out##*/}; nothing written"
  exit 1
fi
if [[ -e $out ]] && ! archive "$out" "task-$name.$(stamp).src"; then
  rm -f -- "${tmp:?}"
  flog ERROR "brief not written: the one it replaces could not be archived" name="$name" path="$out"
  err "could not archive ${out##*/}; nothing written"
  exit 1
fi
if ! {
  cat -- "$body"
  [[ -n $(tail -c1 -- "$body") ]] && printf '\n'
  printf '\n'
  render_tail
} >"$tmp" || ! grep -q '^Resources: ' "$tmp"; then
  rm -f -- "${tmp:?}"
  flog ERROR "brief not written: building it failed" name="$name" path="$out"
  err "could not write ${out##*/}; nothing written"
  exit 1
fi
mv -f -- "$tmp" "$out"
flog INFO "brief written" name="$name" path="$out" lines="$(wc -l <"$out")"
echo "$out"
