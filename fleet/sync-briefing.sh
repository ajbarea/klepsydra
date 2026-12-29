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
LOCK_WAIT=$(num_env FLEET_SYNC_LOCK_WAIT 60 0 60) || exit 2
PUSH_TIMEOUT=$(num_env FLEET_PUSH_TIMEOUT 60 1 90) || exit 2
PULL_TIMEOUT=$(num_env FLEET_PULL_TIMEOUT 60 1 90) || exit 2
FETCH_TIMEOUT=$(num_env FLEET_FETCH_TIMEOUT 60 1 120) || exit 2
now=${FLEET_NOW:-$(date +%s)}
[[ $now =~ ^[0-9]{1,15}$ ]] || now=$(date +%s)
now=$((10#$now))

BRIEFING_FILES=(morning.md queue.md claude-morning.md claude-queue.md needs-you.md today.md README.md)
BRIEFING_DIRS=(shots review reports rehearsal)

briefing_top_path() { # RAW_FILE: returns only the top-level entry from the fixed paths list
  local f=${1#./} top p
  top=${f%%/*}
  for p in "${BRIEFING_DIRS[@]}"; do
    [[ $top == "$p" ]] && { printf '%s/' "$p"; return 0; }
  done
  for p in "${BRIEFING_FILES[@]}"; do
    [[ $top == "$p" ]] && { printf '%s' "$p"; return 0; }
  done
  return 1
}

# Extract only RuleID/Rule and the top-level entry from the sync's fixed paths list
# (never Secret, Finding, Match, full path, or raw lines), stripping ANSI/control chars.
gitleaks_reason() { # RAW_OUT RC
  local clean rule raw_file file="" rc=$2
  clean=$(printf '%s' "$1" | LC_ALL=C plain)
  rule=$(printf '%s\n' "$clean" | awk '/^[[:space:]]*Rule(ID)?:[[:space:]]*/ { sub(/^[[:space:]]*Rule(ID)?:[[:space:]]*/, ""); print; exit }')
  raw_file=$(printf '%s\n' "$clean" | awk '/^[[:space:]]*File:[[:space:]]*/ { sub(/^[[:space:]]*File:[[:space:]]*/, ""); print; exit }')
  rule=$(briefing_clean "$rule" 60)
  raw_file=$(briefing_clean "$raw_file" 512)
  [[ -n $raw_file ]] && file=$(briefing_top_path "$raw_file") || true
  if [[ -n $rule && -n $file ]]; then
    printf 'gitleaks: %s in %s' "$rule" "$file"
  elif [[ -n $rule ]]; then
    printf 'gitleaks: %s' "$rule"
  elif [[ -n $file ]]; then
    printf 'gitleaks in %s' "$file"
  else
    printf 'gitleaks gave no verdict (exit %d)' "$rc"
  fi
}

# Record a failing run: ERROR on start (count 1) and alert (count 3, unalerted),
# INFO on a run between that fails for another reason or with another word from git; alert orchestrator.pane once from the 3rd failure (only
# if the state write succeeded), retrying on subsequent failing runs if send fails.
sync_fail() { # REASON LOG_MSG [KEY=VALUE...]
  local reason log_msg since count alerted got level=INFO kv said="" orch="" alert_msg wrote=0 tl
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

  if briefing_state_write "$since" "$count" "$alerted" "$reason" "$STATE_F"; then
    wrote=1
  else
    flog ERROR "briefing sync: could not write state file" event=fleet.briefing.state_not_written file="$STATE_F"
  fi

  # The first of a streak is always logged; the same one again is only counted: sync_ok says how many.
  (( count > 1 )) || { level=ERROR; flog_change_end briefing-sync; }
  for kv in "$@"; do [[ $kv != said=* ]] || said=${kv#said=}; done
  flog_change briefing-sync "$reason $log_msg $(same_cause <<<"$said")" "$level" "$log_msg" event=fleet.briefing.sync_failed "$@" streak="$count" since="$since" reason="$reason"
  if (( count == 3 && alerted == 0 )); then
    flog ERROR "briefing sync: failing $count times in a row since $(briefing_fmt_since "$since" "$now"): $reason" event=fleet.briefing.sync_failed "$@" streak="$count" since="$since" reason="$reason"
  fi

  if (( wrote && count >= 3 && alerted == 0 )); then
    # "fleet-watch: " marks it as the fleet's own words (FLEET_PROMPT_RE), never AJ's in a handoff.
    alert_msg=$(briefing_clean "fleet-watch: briefing sync failing: $count runs in a row since $(briefing_fmt_since "$since" "$now"): $reason (see fleet doctor)" 240)
    # As fleet schedule sends: under its tick lock, which a move of the orchestrator holds
    # throughout, and only to a pane he still runs in. Else the next failing run tries again.
    if ! { exec {tl}>>"$FLEET_STATE/.schedule-tick.lock"; } 2>/dev/null; then
      got=no-tick-lock
    else
      if ! flock -w 10 "$tl"; then
        got=moving
      elif ! orch_runs; then
        got=no-orchestrator-pane
      else
        orch=$(orchestrator)
        got=$(bash "$SEND" "$orch" - <<<"$alert_msg" 2>/dev/null {tl}>&- 9>&-) || true
        got=${got##*$'\n'}
      fi
      exec {tl}>&-
    fi
    if [[ $got == sent || $got == queued ]]; then
      alerted=1
      flog_change_end briefing-alert
      if ! briefing_state_write "$since" "$count" "$alerted" "$reason" "$STATE_F"; then
        flog ERROR "briefing sync: could not write state file" event=fleet.briefing.state_not_written file="$STATE_F"
      fi
      flog INFO "briefing sync: alerted orchestrator" event=fleet.briefing.alerted pane="$orch" result="$got" streak="$count"
    else
      flog_change briefing-alert "${got:-none}" INFO "briefing sync: alert not delivered; will retry next run" event=fleet.briefing.alert_not_delivered pane="${orch:-none}" result="${got:-none}" streak="$count"
    fi
  fi
}

# What git said without what differs from one try to the next: an address, an id, a time or a size.
same_cause() {
  sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}|[0-9A-Fa-f]*(:[0-9A-Fa-f]*){3,}|\b[0-9a-f]{7,64}\b|\b[0-9]+ ?(ms|s|(milli)?seconds|bytes)\b/_/g'
}

# What git gave as the cause: its last lines, as a hook may print more before them, without the
# advice it ends each failure with.
git_said() { # OUTPUT
  grep -vE '^(hint:|Please make sure you have|and the repository exists|[[:space:]]*$)' <<<"$1" | tail -n 4
}

sync_ok() {
  local dur MET_F
  flog_change_end briefing-alert
  if briefing_state_read "$STATE_F"; then
    dur=$(( now - BSYNC_SINCE ))
    (( dur < 0 )) && dur=0
    flog INFO "briefing sync: recovered after $BSYNC_COUNT $( (( BSYNC_COUNT == 1 )) && echo failure || echo failures ) ($(briefing_fmt_dur "$dur"))" event=fleet.briefing.sync_recovered \
      failures="$BSYNC_COUNT" duration_s="$dur" reason="$BSYNC_REASON"
    flog_met_file briefing-sync
    [[ -z $FLOG_LINE ]] || flog_met_drop # that line closes it, with the streak's count
  fi
  if [[ -e $STATE_F || -L $STATE_F ]] && ! rm -f -- "$STATE_F" 2>/dev/null; then
    flog ERROR "briefing sync: could not remove state file" event=fleet.briefing.state_not_removed file="$STATE_F"
  fi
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
    flog ERROR "briefing mirror: FLEET_BRIEFING_DRIVE must be remote:folder (no root, no . or .., no spaces); not mirrored" event=fleet.briefing.mirror_refused remote="$DRIVE"
    return 0
  fi
  local head last out rc n
  head=$(git rev-parse -q --verify HEAD) || return 0
  last=$(cat "$gd/fleet-drive-mirror.head" 2>/dev/null)
  [[ "$head $DRIVE" == "$last" ]] && return 0
  command -v "$RCLONE" >/dev/null 2>&1 || { flog WARN "briefing mirror: rclone not installed" event=fleet.briefing.mirror_unavailable remote="$DRIVE"; return 0; }
  grep -qxF "${DRIVE%%:*}:" < <("$RCLONE" listremotes 2>/dev/null) || { flog WARN "briefing mirror: no such rclone remote; run rclone config create" event=fleet.briefing.mirror_unavailable remote="$DRIVE"; return 0; }
  # A clone behind origin (another host pushed, or an edit on GitHub) would roll the folder
  # back to its older commit: only the commit origin holds goes.
  local up
  up=$(git rev-parse -q --verify '@{u}' 2>/dev/null) || { flog WARN "briefing mirror: the branch tracks no upstream; not mirrored" event=fleet.briefing.mirror_skipped commit="${head:0:7}"; return 0; }
  # The branch's own remote, bounded (124 is the bound): the only network call on a pass with nothing to push.
  out=$(timeout -k 10 "$FETCH_TIMEOUT" git fetch -q 2>&1); rc=$?
  if (( rc != 0 )); then
    flog WARN "briefing mirror: the fetch failed; retried next pass" event=fleet.briefing.mirror_failed remote="$DRIVE" rc="$rc" said="$(git_said "$out")"
    return 0
  fi
  up=$(git rev-parse -q --verify '@{u}' 2>/dev/null)
  if [[ $up != "$head" ]]; then
    flog INFO "briefing mirror: this clone is not at origin's commit; mirrored once it is" event=fleet.briefing.mirror_skipped commit="${head:0:7}"
    return 0
  fi
  snap=$(mktemp -d) || { flog WARN "briefing mirror: no temp folder; retried next pass" event=fleet.briefing.mirror_failed; return 0; }
  if ! (set -o pipefail; git archive --format=tar "$head" | tar -x -C "$snap"); then
    flog WARN "briefing mirror: could not copy the commit; retried next pass" event=fleet.briefing.mirror_failed commit="${head:0:7}"
    rm -rf -- "$snap"; snap=""; return 0
  fi
  n=$(find "$snap" -type f | wc -l)
  if (( n == 0 )); then
    flog ERROR "briefing mirror: the commit has no files to mirror; refused, so the Drive folder is not emptied" event=fleet.briefing.mirror_refused commit="${head:0:7}"
    rm -rf -- "$snap"; snap=""; return 0
  fi
  # --checksum: the copy's files are new on disk each time, so compare content, not times.
  out=$(timeout -k 10 300 "$RCLONE" sync "$snap" "$DRIVE" --checksum --transfers 4 --max-duration 240s -q 2>&1); rc=$?
  rm -rf -- "$snap"; snap=""
  out=$(grep -v 'shared Google Drive client_id' <<<"$out")
  if (( rc == 0 )); then
    printf '%s\n' "$head $DRIVE" >"$gd/fleet-drive-mirror.head"
    flog INFO "briefing mirrored to Drive" event=fleet.briefing.mirrored remote="$DRIVE" commit="${head:0:7}" files="$n"
  else
    flog WARN "briefing mirror failed; retried next pass" event=fleet.briefing.mirror_failed remote="$DRIVE" rc="$rc" said="$(tail -2 <<<"$out")"
  fi
}
export GIT_TERMINAL_PROMPT=0
cd "$R" 2>/dev/null || { sync_fail "no repo" "briefing sync: no repo" dir="$R"; exit 1; }
gd=$(git rev-parse --git-dir 2>/dev/null) || { sync_fail "not a git repo" "briefing sync: not a git repo" dir="$R"; exit 1; }
if ! { exec 9>"$gd/fleet-sync.lock"; } 2>/dev/null; then
  sync_fail "cannot open sync lock" "briefing sync: cannot open lock file" lock="$gd/fleet-sync.lock"
  exit 1
fi
flock -w "$LOCK_WAIT" -E 75 9
lock_rc=$?
if (( lock_rc == 75 )); then
  flog WARN "briefing sync: another sync or prune holds the lock" event=fleet.briefing.sync_locked
  exit 0
elif (( lock_rc != 0 )); then
  sync_fail "sync lock failed (exit $lock_rc)" "briefing sync: flock failed" lock="$gd/fleet-sync.lock" rc="$lock_rc"
  exit 1
fi
if [[ -d $gd/rebase-merge || -d $gd/rebase-apply || -f $gd/MERGE_HEAD || -n $(git ls-files -u) ]]; then
  sync_fail "unfinished rebase or merge" "briefing sync: a rebase or merge is unfinished; left for a person" dir="$R"
  exit 1
fi

# Only paths that exist or are tracked: git add stops at the first pathspec that matches nothing.
paths=()
# The old names stay until #276 so a rename commits both sides; today.md
# stays so its removal commits.
for f in "${BRIEFING_FILES[@]}" "${BRIEFING_DIRS[@]}"; do
  if [[ -e $f ]] || git ls-files --error-unmatch -- "$f" >/dev/null 2>&1; then paths+=("$f"); fi
done
# A git that fails here stages nothing, which would otherwise read as nothing to do: a good run.
changed=$(git status --porcelain -- "${paths[@]}")
git_rc=$?
if (( git_rc != 0 )); then
  sync_fail "git status failed (exit $git_rc)" "briefing sync: git status failed" dir="$R" rc="$git_rc"
  exit 1
fi
if [[ -n $changed ]]; then
  # A file over 50 MB would fail every push (GitHub's limit is 100 MB): left out, and logged.
  skip=()
  while IFS= read -r big; do
    [[ -n $big ]] || continue
    # git leaves an ignored file out by itself, and git add exits 1 when a pathspec names one.
    git check-ignore -q -- "$big" && continue
    skip+=(":(exclude,literal)$big")
    flog WARN "briefing sync: a file over 50 MB left out" event=fleet.briefing.file_left_out under="$(briefing_top_path "$big")"
  done < <(find "${paths[@]}" -type f -size +50M 2>/dev/null)
  git add -A -- "${paths[@]}" "${skip[@]}"
  git_rc=$?
  if (( git_rc != 0 )); then
    # git's own message names files, so it stays in the journal and the reason says where to look.
    why="cause: journalctl --user -u fleet-sync-briefing"
    [[ -e $gd/index.lock ]] && why=".git/index.lock exists"
    sync_fail "git add failed (exit $git_rc); $why" "briefing sync: git add failed" dir="$R" rc="$git_rc"
    exit 1
  fi
  if ! git diff --cached --quiet; then
    out=$("$GITLEAKS" git --staged --no-banner --redact --no-color --exit-code 1 -v --log-level error . 2>&1)
    gl_rc=$?
    if (( gl_rc != 0 )) || [[ -n $out ]]; then
      git reset -q -- "${paths[@]}"
      sync_fail "$(gitleaks_reason "$out" "$gl_rc")" "briefing sync: gitleaks found something or gave no verdict; unstaged, not committed" dir="$R"
      exit 1
    fi
    git commit -q -m "Update $(date '+%F %H:%M')" >/dev/null || { sync_fail "git commit failed" "briefing sync: commit failed"; exit 1; }
  fi
fi

ahead=$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo 1)
(( ahead > 0 )) || { sync_ok; mirror; exit 0; }
# Every commit about to leave is scanned, the prune's and any made by hand included.
range='@{u}..HEAD'
git rev-parse -q --verify '@{u}' >/dev/null || range='HEAD --not --remotes'
out=$("$GITLEAKS" git --log-opts="$range --" --no-banner --redact --no-color --exit-code 1 -v --log-level error . 2>&1)
gl_rc=$?
if (( gl_rc != 0 )) || [[ -n $out ]]; then
  sync_fail "$(gitleaks_reason "$out" "$gl_rc")" "briefing sync: gitleaks found something in a commit to push, or gave no verdict; not pushed" dir="$R"
  exit 1
fi
out=$(timeout -k 10 "$PUSH_TIMEOUT" git push -q origin HEAD 2>&1)
push_rc=$?
if (( push_rc == 0 )); then
  flog INFO "briefing synced" event=fleet.briefing.synced commit="$(git rev-parse --short HEAD)" pushed="$ahead"
  sync_ok
  mirror
  exit 0
fi
if (( push_rc == 124 || push_rc == 137 )); then
  sync_fail "push timed out after ${PUSH_TIMEOUT}s" "briefing sync: push timed out" timeout_s="$PUSH_TIMEOUT" ahead="$ahead"
  exit 1
fi
# Rejected (the remote moved, e.g. AJ ticked a box on the phone): rebase once and retry,
# only on a clean tree (an autostash that conflicts reports success and leaves markers).
if ! git diff --quiet || ! git diff --cached --quiet; then
  sync_fail "push rejected; tree has edits" "briefing sync: push rejected and the tree has edits; rebasing next pass" said="$(git_said "$out")"
  exit 1
fi
pulled=$(timeout -k 10 "$PULL_TIMEOUT" git pull -q --rebase origin "$(git rev-parse --abbrev-ref HEAD)" 2>&1)
pull_rc=$?
(( pull_rc == 0 )) || out=$pulled # the rebase is what failed, not the push before it
push2_rc=0
if (( pull_rc == 0 )) && [[ -z $(git ls-files -u) ]]; then
  out=$(timeout -k 10 "$PUSH_TIMEOUT" git push -q origin HEAD 2>&1)
  push2_rc=$?
  if (( push2_rc == 0 )); then
    flog INFO "briefing synced after a rebase" event=fleet.briefing.synced commit="$(git rev-parse --short HEAD)"
    sync_ok
    mirror
    exit 0
  fi
fi
git rebase --abort >/dev/null 2>&1
if (( pull_rc == 124 || pull_rc == 137 )); then
  sync_fail "pull timed out after ${PULL_TIMEOUT}s" "briefing sync: pull timed out" timeout_s="$PULL_TIMEOUT" ahead="$ahead"
elif (( push2_rc == 124 || push2_rc == 137 )); then
  sync_fail "push timed out after ${PUSH_TIMEOUT}s" "briefing sync: push timed out after rebase" timeout_s="$PUSH_TIMEOUT" ahead="$ahead"
else
  sync_fail "push failed; behind or diverged" "briefing sync: push failed; still behind or diverged" said="$(git_said "$out")" ahead="$ahead"
fi
exit 1
