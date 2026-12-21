#!/usr/bin/env bash
# sync-briefing.sh: commit and push the private fleet-briefing repo when anything
# in it changed or a commit waits to be pushed. The staged content is scanned by
# gitleaks before it is committed, so what is scanned is what is committed; a
# finding unstages it and blocks the commit. A rejected push rebases once onto the
# remote and retries; nothing is ever forced. Holds .git/fleet-sync.lock, which
# prune_shots.py takes too. Run every 5 minutes by the fleet-sync-briefing timer.
set -u
FLEET_TARGET=fleet::sync-briefing
here=$(dirname "$(readlink -f "$0")")
# shellcheck source=fleet/lib.sh
. "$here/lib.sh"
R=${BRIEFING_DIR:-$FLEET_BRIEFING}
GITLEAKS=${FLEET_GITLEAKS:-gitleaks}
SEND=${FLEET_SEND_CMD:-$here/send.sh}
STATE_F=${FLEET_STATE%/}/sync-briefing.state
LOCK_WAIT=$(num_env FLEET_SYNC_LOCK_WAIT 60 0 600) || exit 2
now=${FLEET_NOW:-$(date +%s)}
[[ $now =~ ^[0-9]{1,15}$ ]] || now=$(date +%s)
now=$((10#$now))

# Extract only RuleID/Rule and File from gitleaks output (never Secret, Finding,
# Match, or raw unmatched lines) and strip ANSI/control characters.
gitleaks_reason() { # RAW_OUT RC CONTEXT(commit|push)
  local clean rule file rc=$2 ctx=$3
  clean=$(printf '%s' "$1" | LC_ALL=C plain)
  rule=$(printf '%s\n' "$clean" | awk '/^[[:space:]]*Rule(ID)?:[[:space:]]*/ { sub(/^[[:space:]]*Rule(ID)?:[[:space:]]*/, ""); print; exit }')
  file=$(printf '%s\n' "$clean" | awk '/^[[:space:]]*File:[[:space:]]*/ { sub(/^[[:space:]]*File:[[:space:]]*/, ""); print; exit }')
  rule=$(briefing_clean "$rule" 60)
  file=$(briefing_clean "$file" 80)
  if [[ -n $rule && -n $file ]]; then
    printf 'gitleaks: %s in %s' "$rule" "$file"
  elif [[ -n $rule ]]; then
    printf 'gitleaks: %s' "$rule"
  elif [[ -n $file ]]; then
    printf 'gitleaks in %s' "$file"
  elif (( rc == 0 )); then
    printf 'gitleaks gave no verdict'
  elif [[ $ctx == push ]]; then
    printf 'gitleaks blocked push'
  else
    printf 'gitleaks blocked commit'
  fi
}

# Record a failing run: ERROR on start (count 1) and alert (count 3, unalerted),
# INFO on runs between; alert orchestrator.pane once from the 3rd failure,
# retrying on subsequent failing runs if send fails. Never changes exit code.
sync_fail() { # REASON LOG_MSG [KEY=VALUE...]
  local reason log_msg since count alerted got orch alert_msg
  reason=$(briefing_clean "$1")
  [[ -n $reason ]] || reason="sync failed"
  log_msg=$2
  shift 2

  if briefing_state_read "$STATE_F"; then
    since=$BSYNC_SINCE
    count=$((BSYNC_COUNT + 1))
    alerted=$BSYNC_ALERTED
  else
    since=$now
    count=1
    alerted=0
  fi

  briefing_state_write "$since" "$count" "$alerted" "$reason" "$STATE_F" || true

  if (( count == 1 )); then
    flog ERROR "$log_msg" "$@" streak="$count" reason="$reason"
  elif (( count == 3 && alerted == 0 )); then
    flog ERROR "briefing sync: failing $count times in a row since $(briefing_fmt_since "$since" "$now"): $reason" "$@" streak="$count" since="$since" reason="$reason"
  else
    flog INFO "$log_msg" "$@" streak="$count" since="$since" reason="$reason"
  fi

  if (( count >= 3 && alerted == 0 )); then
    orch=$(orchestrator)
    alert_msg=$(briefing_clean "briefing sync failing: $count runs in a row since $(briefing_fmt_since "$since" "$now"): $reason (see fleet doctor)" 240)
    if [[ $orch =~ ^%[0-9]+$ ]]; then
      got=$(bash "$SEND" "$orch" - <<<"$alert_msg" 2>/dev/null) || true
      got=${got##*$'\n'}
    else
      got=no-orchestrator-pane
    fi
    if [[ $got == sent || $got == queued ]]; then
      alerted=1
      briefing_state_write "$since" "$count" "$alerted" "$reason" "$STATE_F" || true
      flog INFO "briefing sync: alerted orchestrator" pane="$orch" result="$got" streak="$count"
    else
      flog INFO "briefing sync: alert not delivered; will retry next run" pane="${orch:-none}" result="${got:-none}" streak="$count"
    fi
  fi
}

sync_ok() {
  local dur
  if briefing_state_read "$STATE_F"; then
    dur=$(( now - BSYNC_SINCE ))
    (( dur < 0 )) && dur=0
    flog INFO "briefing sync: recovered after $BSYNC_COUNT $( (( BSYNC_COUNT == 1 )) && echo failure || echo failures ) ($(briefing_fmt_dur "$dur"))" \
      failures="$BSYNC_COUNT" duration_s="$dur" reason="$BSYNC_REASON"
  fi
  rm -f -- "$STATE_F"
}
# Google Drive mirror, for what the GitHub app cannot show on the phone. Off unless
# FLEET_BRIEFING_DRIVE names an rclone remote and a folder in it; only the timer's
# unit sets it, and the tests unset it. One way, local to Drive, from a copy of the
# commit at HEAD: only committed files, never an edit still in the working tree
# (git archive drops a path marked export-ignore, so keep none). The sync deletes
# what the folder holds beyond that copy, so a bare remote, its root, a . or .. step,
# any space, or a commit with no files is refused.
DRIVE=${FLEET_BRIEFING_DRIVE:-}
RCLONE=${FLEET_RCLONE:-rclone}
snap=""
# The copy goes however the run ends, a stop from systemd included.
trap 'if [[ -n $snap ]]; then rm -rf -- "$snap"; fi' EXIT
trap 'exit 143' TERM; trap 'exit 130' INT; trap 'exit 129' HUP
mirror() {
  [[ -n $DRIVE ]] || return 0
  if [[ ! $DRIVE =~ ^[A-Za-z0-9_-][A-Za-z0-9_.-]*:[^/] || $DRIVE =~ [[:space:]] || $DRIVE =~ (^|[:/])\.\.?(/|$) ]]; then
    flog ERROR "briefing mirror: FLEET_BRIEFING_DRIVE must be remote:folder (no root, no . or .., no spaces); not mirrored" remote="$DRIVE"
    return 0
  fi
  local head last out rc n
  head=$(git rev-parse -q --verify HEAD) || return 0
  last=$(cat "$gd/fleet-drive-mirror.head" 2>/dev/null)
  [[ "$head $DRIVE" == "$last" ]] && return 0
  command -v "$RCLONE" >/dev/null 2>&1 || { flog WARN "briefing mirror: rclone not installed" remote="$DRIVE"; return 0; }
  "$RCLONE" listremotes 2>/dev/null | grep -qxF "${DRIVE%%:*}:" || { flog WARN "briefing mirror: no such rclone remote; run rclone config create" remote="$DRIVE"; return 0; }
  # A clone behind origin (another host pushed, or an edit on GitHub) would roll the folder
  # back to its older commit: only the commit origin holds goes.
  local up
  up=$(git rev-parse -q --verify '@{u}' 2>/dev/null) || { flog WARN "briefing mirror: the branch tracks no upstream; not mirrored" commit="${head:0:7}"; return 0; }
  # The branch's own remote, bounded (124 is the bound): the only network call on a pass with nothing to push.
  out=$(timeout "${FLEET_FETCH_TIMEOUT:-60}" git fetch -q 2>&1); rc=$?
  if (( rc != 0 )); then
    flog WARN "briefing mirror: the fetch failed; retried next pass" remote="$DRIVE" rc="$rc" said="$(tail -2 <<<"$out")"
    return 0
  fi
  up=$(git rev-parse -q --verify '@{u}' 2>/dev/null)
  if [[ $up != "$head" ]]; then
    flog INFO "briefing mirror: this clone is not at origin's commit; mirrored once it is" commit="${head:0:7}"
    return 0
  fi
  snap=$(mktemp -d) || { flog WARN "briefing mirror: no temp folder; retried next pass"; return 0; }
  if ! (set -o pipefail; git archive --format=tar "$head" | tar -x -C "$snap"); then
    flog WARN "briefing mirror: could not copy the commit; retried next pass" commit="${head:0:7}"
    rm -rf -- "$snap"; snap=""; return 0
  fi
  n=$(find "$snap" -type f | wc -l)
  if (( n == 0 )); then
    flog ERROR "briefing mirror: the commit has no files to mirror; refused, so the Drive folder is not emptied" commit="${head:0:7}"
    rm -rf -- "$snap"; snap=""; return 0
  fi
  # --checksum: the copy's files are new on disk each time, so compare content, not times.
  out=$(timeout 300 "$RCLONE" sync "$snap" "$DRIVE" --checksum --transfers 4 --max-duration 240s -q 2>&1); rc=$?
  rm -rf -- "$snap"; snap=""
  out=$(grep -v 'shared Google Drive client_id' <<<"$out")
  if (( rc == 0 )); then
    printf '%s\n' "$head $DRIVE" >"$gd/fleet-drive-mirror.head"
    flog INFO "briefing mirrored to Drive" remote="$DRIVE" commit="${head:0:7}" files="$n"
  else
    flog WARN "briefing mirror failed; retried next pass" remote="$DRIVE" rc="$rc" said="$(tail -2 <<<"$out")"
  fi
}
export GIT_TERMINAL_PROMPT=0
cd "$R" 2>/dev/null || { sync_fail "no repo" "briefing sync: no repo" dir="$R"; exit 1; }
gd=$(git rev-parse --git-dir 2>/dev/null) || { sync_fail "not a git repo" "briefing sync: not a git repo" dir="$R"; exit 1; }
exec 9>"$gd/fleet-sync.lock"
flock -w "$LOCK_WAIT" 9 || { flog WARN "briefing sync: another sync or prune holds the lock"; exit 0; }
if [[ -d $gd/rebase-merge || -d $gd/rebase-apply || -f $gd/MERGE_HEAD || -n $(git ls-files -u) ]]; then
  sync_fail "unfinished rebase or merge" "briefing sync: a rebase or merge is unfinished; left for a person" dir="$R"
  exit 1
fi

# Only paths that exist or are tracked: git add stops at the first pathspec that matches nothing.
paths=()
# The old names stay until #276 so a rename commits both sides; today.md
# stays so its removal commits.
for f in morning.md queue.md claude-morning.md claude-queue.md needs-you.md today.md README.md shots review reports rehearsal; do
  if [[ -e $f ]] || git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then paths+=("$f"); fi
done
if [[ -n $(git status --porcelain -- "${paths[@]}") ]]; then
  # A file over 50 MB would fail every push (GitHub's limit is 100 MB): left out, and logged.
  skip=()
  while IFS= read -r big; do
    [[ -n $big ]] || continue
    skip+=(":(exclude,literal)$big")
    flog WARN "briefing sync: a file over 50 MB left out" file="$big"
  done < <(find "${paths[@]}" -type f -size +50M 2>/dev/null)
  git add -A -- "${paths[@]}" "${skip[@]}"
  if ! git diff --cached --quiet; then
    out=$("$GITLEAKS" git --staged --no-banner --redact --no-color --exit-code 1 -v --log-level error . 2>&1)
    gl_rc=$?
    if (( gl_rc != 0 )) || [[ -n $out ]]; then
      git reset -q -- "${paths[@]}"
      sync_fail "$(gitleaks_reason "$out" "$gl_rc" commit)" "briefing sync: gitleaks found something or gave no verdict; unstaged, not committed" dir="$R"
      exit 1
    fi
    git commit -q -m "Update $(date '+%F %H:%M')" >/dev/null || { sync_fail "git commit failed" "briefing sync: commit failed"; exit 1; }
  fi
fi

ahead=$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo 1)
(( ahead > 0 )) || { mirror; sync_ok; exit 0; }
# Every commit about to leave is scanned, the prune's and any made by hand included.
range='@{u}..HEAD'
git rev-parse -q --verify '@{u}' >/dev/null || range='HEAD --not --remotes'
out=$("$GITLEAKS" git --log-opts="$range --" --no-banner --redact --no-color --exit-code 1 -v --log-level error . 2>&1)
gl_rc=$?
if (( gl_rc != 0 )) || [[ -n $out ]]; then
  sync_fail "$(gitleaks_reason "$out" "$gl_rc" push)" "briefing sync: gitleaks found something in a commit to push, or gave no verdict; not pushed" dir="$R"
  exit 1
fi
if out=$(git push -q origin HEAD 2>&1); then
  flog INFO "briefing synced" commit="$(git rev-parse --short HEAD)" pushed="$ahead"
  mirror
  sync_ok
  exit 0
fi
# Rejected (the remote moved, e.g. AJ ticked a box on the phone): rebase once and retry,
# only on a clean tree (an autostash that conflicts reports success and leaves markers).
if ! git diff --quiet || ! git diff --cached --quiet; then
  sync_fail "push rejected; tree has edits" "briefing sync: push rejected and the tree has edits; rebasing next pass" said="$(tail -3 <<<"$out")"
  exit 1
fi
if git pull -q --rebase origin "$(git rev-parse --abbrev-ref HEAD)" >/dev/null 2>&1 && [[ -z $(git ls-files -u) ]] && out=$(git push -q origin HEAD 2>&1); then
  flog INFO "briefing synced after a rebase" commit="$(git rev-parse --short HEAD)"
  mirror
  sync_ok
  exit 0
fi
git rebase --abort >/dev/null 2>&1
sync_fail "push failed; behind or diverged" "briefing sync: push failed; still behind or diverged" said="$(tail -3 <<<"$out")" ahead="$ahead"
exit 1
