#!/usr/bin/env bash
# shellcheck disable=SC2016 # jq programs: their $vars are jq's
# Tests for the orchestrator's hook (CronCreate refused, compaction turned into a rotation,
# subagents that review and look up but write no code).
# Run: bash hooks/test_orchestrator.sh
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
hook="$here/klepsydra-orchestrator.sh"
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/../fleet/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'keep_logs; rm -rf "$work"' EXIT

pass=0 fail=0
check() {
  local name=$1 got=$2 want=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf '  ok   %s\n' "$name"
  else
    fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$name" "$want" "$got"
  fi
}

export FLEET_STATE="$work/state"
mkdir -p "$FLEET_STATE"
ORCH=04582382-5791-441d-9d0c-0b2a90690941
OTHER=9a0cfa99-bff4-40f2-86d2-103ede2fa40b
printf '%s\n' "$ORCH" >"$FLEET_STATE/orchestrator.session"
transcript() { # TOKENS: a transcript whose last main-thread call carried TOKENS
  local f=$work/t-$1.jsonl
  {
    printf '{"type":"assistant","message":{"usage":{"input_tokens":1,"cache_read_input_tokens":5,"cache_creation_input_tokens":0}}}\n'
    printf '{"type":"assistant","message":{"usage":{"input_tokens":2,"cache_read_input_tokens":%s,"cache_creation_input_tokens":0}}}\n' "$(( $1 - 2 ))"
    printf '{"type":"assistant","isSidechain":true,"message":{"usage":{"input_tokens":9,"cache_read_input_tokens":9,"cache_creation_input_tokens":9}}}\n'
  } >"$f"
  printf '%s' "$f"
}
run() { jq -cn "$@" | bash "$hook"; }

echo "CronCreate"
out=$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate", tool_input: {cron: "* * * * *"}}')
check "the orchestrator's CronCreate is denied" "$(jq -r '.hookSpecificOutput.permissionDecision' <<<"$out")" "deny"
check "the reason names fleet schedule" "$(jq -r '.hookSpecificOutput.permissionDecisionReason | test("fleet schedule add")' <<<"$out")" "true"
check "another session's CronCreate goes on" "$(run --arg s "$OTHER" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}')" ""
check "the orchestrator's other tools go on" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "Bash"}')" ""
rm -f "$FLEET_STATE/orchestrator.session"
check "with no orchestrator on record, nothing is refused" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}')" ""
printf '%s\r\n' "$ORCH" >"$FLEET_STATE/orchestrator.session"
check "a record with a CR still names him" "$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreToolUse", tool_name: "CronCreate"}' | jq -r '.hookSpecificOutput.permissionDecision')" "deny"

echo "PreCompact"
t=$(transcript 300000)
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "an automatic compaction is blocked" "$(jq -r .decision <<<"$out")" "block"
IFS=$'\t' read -r msid mwhy mat <"$FLEET_STATE/orchestrator.rotate"
check "and a rotation is marked due for him, with the context it came at" "$msid|$mwhy|${mat//[0-9]/}" "$ORCH|compaction (auto) at 300000 tokens|"
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "a second one in his session goes on (once only: a window under 1M would overflow)" "$out" ""
# A mark the resume service carried on (a hold, the hour used, a give-up) stays as it is.
printf '%s\tcompaction (auto) at 300000 tokens\t1000\tgave-up\t-\t1\t3000\n' "$ORCH" >"$FLEET_STATE/orchestrator.rotate"
run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}' >/dev/null
check "#770: a compaction leaves his rotation's standing mark as it is, its give-up and its hour" \
  "$(cut -f3- "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|')" "1000|gave-up|-|1|3000"
printf 'aaaaaaaa-0000-4000-8000-0000000000ee\told\t900\tgave-up\t-\t1\t3000\n' >"$FLEET_STATE/orchestrator.rotate"
run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}' >/dev/null
check "#770: a mark for an earlier session is replaced by his" "$(cut -f1,2 "$FLEET_STATE/orchestrator.rotate" | tr '\t' '|')" "$ORCH|compaction (manual) at 300000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "manual", transcript_path: $t}')
check "a manual /compact goes on" "$out" ""
check "and marks a rotation due too" "$(cut -f2 "$FLEET_STATE/orchestrator.rotate")" "compaction (manual) at 300000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" --arg t "$(transcript 900000)" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "near the window's end the compaction goes on (the request would fail)" "$out" ""
check "a rotation is still due" "$(cut -f2 "$FLEET_STATE/orchestrator.rotate")" "compaction (auto) at 900000 tokens"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$ORCH" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto"}')
check "with no transcript (no count) an automatic compaction goes on, the rotation still marked" "$out|$(cut -f1 "$FLEET_STATE/orchestrator.rotate")" "|$ORCH"
rm -f "$FLEET_STATE/orchestrator.rotate"
out=$(run --arg s "$OTHER" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", transcript_path: $t}')
check "a worker compacts as ever" "$out" ""
check "and marks nothing" "$([[ -e $FLEET_STATE/orchestrator.rotate ]] && echo marked || echo none)" "none"
check "a field with a tab in it never shifts the rest" \
  "$(run --arg s "$ORCH" --arg t "$t" '{session_id: $s, hook_event_name: "PreCompact", trigger: "auto", tool_name: "a\tb", transcript_path: $t}' | jq -r .decision)" "block"
echo "Stop"
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop", session_crons: [
  {id: "c1", schedule: "47 6 * * *", recurring: true, prompt: "Duet sync"},
  {id: "c2", schedule: "27 16 3 12 *", recurring: false, prompt: "quiz watch"},
  {id: "c3", schedule: "", recurring: true, prompt: "no schedule"}, "junk"]}' >/dev/null
check "his session crons are recorded at each stop, for his successor" \
  "$(jq -c '[.session, (.crons | map([.id, .schedule, .recurring, .prompt]))]' "$FLEET_STATE/orchestrator.crons")" \
  "[\"$ORCH\",[[\"c1\",\"47 6 * * *\",true,\"Duet sync\"],[\"c2\",\"27 16 3 12 *\",false,\"quiz watch\"]]]"
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop"}' >/dev/null
check "a stop without the list (registry out of reach) keeps the last record" "$(jq -c '.crons | map(.id)' "$FLEET_STATE/orchestrator.crons")" '["c1","c2"]'
run --arg s "$ORCH" '{session_id: $s, hook_event_name: "Stop", session_crons: []}' >/dev/null
check "a stop with none left clears the list" "$(jq -c .crons "$FLEET_STATE/orchestrator.crons")" "[]"
rm -f "$FLEET_STATE/orchestrator.crons"
check "a worker's stop records nothing" \
  "$(run --arg s "$OTHER" '{session_id: $s, hook_event_name: "Stop", session_crons: [{id: "w", schedule: "* * * * *", prompt: "x"}]}'; [[ -e $FLEET_STATE/orchestrator.crons ]] && echo recorded || echo none)" "none"
check "nor one whose text only quotes his id" \
  "$(run --arg s "$OTHER" --arg o "$ORCH" '{session_id: $s, hook_event_name: "Stop", last_assistant_message: $o, session_crons: [{id: "w", schedule: "* * * * *", prompt: "x"}]}'; [[ -e $FLEET_STATE/orchestrator.crons ]] && echo recorded || echo none)" "none"
check "malformed input: nothing, exit 0" "$(printf 'not json' | bash "$hook"; echo "rc=$?")" "rc=0"

# The orchestrator's subagents (#781): they review and look up; a worker or a free engine writes.
# Everything here lies under mktemp, so what counts as scratch is named, and the repo stands outside it.
echo "Subagents"
scratch=$work/scratch repo=$work/home/repo
mkdir -p "$scratch" "$work/home/notes"
ln -s "$here/../fleet/handoff.py" "$FLEET_STATE/handoff.py" # as fleet install links it: the hook finds lib.sh by it
export FLEET_ORCH_GUARD="$here/../fleet/orch_guard.py" FLEET_ORCH_SCRATCH="$scratch" FLEET_ROUTE="$work/route" FLEET_LOG="$work/fleet.log"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git init -q -b main "$repo" && git -C "$repo" commit -q --allow-empty -m base
git -C "$repo" worktree add -q -b fix "$repo/.claude/worktrees/fix"
git -C "$repo" worktree add -q --detach "$repo/.claude/worktrees/rev"
git -C "$repo" worktree add -q -b other "$scratch/onbranch"
git init -q -b main "$scratch/toy" && git -C "$scratch/toy" commit -q --allow-empty -m base
git init -q -b main "$scratch/clone" && git -C "$scratch/clone" remote add origin https://github.com/o/r.git
git init -q --bare "$scratch/bare.git"
git init -q -b main "$scratch/local" && git -C "$scratch/local" remote add origin "$repo"
fix=$repo/.claude/worktrees/fix rev=$repo/.claude/worktrees/rev
route() { # JSON: what the stand-in for fleet route answers
  printf '%s\n' "$1" >"$work/route.json"
  printf '#!/usr/bin/env bash\necho "$*" >>"%s/route.calls"\ncat "%s/route.json"\n' "$work" "$work" >"$work/route"
  chmod +x "$work/route"
}
FREE='{"pick":"agy","free":true,"how":"fleet delegate --engine agy --kind research TASK-FILE","rooms":"agy 5h 47%, week 17%; Personal 5h 88%, week 83%"}'
SPENT='{"pick":"Personal","free":false,"rooms":"agy 5h 0%, week 17%; Personal 5h 88%, week 83%"}'
route "$FREE"
# ev TOOL INPUT-JSON [AGENT-ID] [SESSION] [CWD]: sets GOT (deny, pass, or other words) and REASON
ev() {
  local out
  out=$(jq -cn --arg t "$1" --argjson i "$2" --arg a "${3-ag1}" --arg s "${4:-$ORCH}" --arg c "${5:-$work/home}" --arg ty "${TYPE:-general-purpose}" \
    '{session_id: $s, cwd: $c, hook_event_name: "PreToolUse", tool_name: $t, tool_input: $i, tool_use_id: "toolu_1"}
     + (if $a == "" then {} else {agent_id: $a, agent_type: $ty} end)' | bash "$hook")
  REASON=$(jq -r '.hookSpecificOutput.permissionDecisionReason // empty' <<<"$out" 2>/dev/null)
  if [[ -z $out ]]; then GOT=pass; else GOT=$(jq -r '.hookSpecificOutput.permissionDecision' <<<"$out" 2>&1); fi
}
file() { jq -cn --arg p "$1" '{file_path: $p}'; }
sh() { jq -cn --arg c "$1" '{command: $c}'; }
says() { # WORDS...: yes when REASON holds each
  local w
  for w in "$@"; do [[ $REASON == *"$w"* ]] || { echo "no '$w' in: $REASON"; return; }; done
  echo yes
}

for t in Edit Write MultiEdit; do
  ev "$t" "$(file "$fix/a.py")"; check "a subagent's $t in a worktree on a branch is refused" "$GOT" deny
done
check "and says what to do instead, with the rooms" "$(says 'worktree add --detach' 'fleet brief NAME FILE' 'launch.sh NAME' 'agy 5h 47%')" yes
ev NotebookEdit "$(jq -cn --arg p "$fix/a.ipynb" '{notebook_path: $p}')"; check "a NotebookEdit too" "$GOT" deny
ev Edit "$(file "$repo/a.py")"; check "in the main checkout too" "$GOT" deny
ev Edit "$(file "$fix/new/dir/a.py")"; check "in a folder not made yet too" "$GOT" deny
ev Write "$(file "$work/home/notes/a.md")"; check "a report in no repo is no code" "$GOT" pass
ln -s "$repo/a.py" "$work/home/notes/link.py"
ev Write "$(file "$work/home/notes/link.py")"; check "but a link there to a repo's file is that file" "$GOT" deny
git init -q "$work/briefing"
FLEET_BRIEFING=$work/briefing ev Write "$(file "$work/briefing/review/a.md")"; check "a report in the briefing folder is no code" "$GOT" pass
FLEET_BRIEFING=$work/briefing ev Bash "$(sh "git -C $work/briefing commit -m x")"; check "a commit there is refused" "$GOT" deny
TYPE=techne:seele-seat ev Write "$(file "$repo/runs/vote.md")"; check "a skill's own agent writes where its skill says" "$GOT" pass
TYPE=heuresis:judge ev Bash "$(sh "git -C $fix commit -m x")"; check "but does not commit" "$GOT" deny
mkdir -p "$repo/.git/modules/sub" "$fix/sub"; echo "gitdir: $repo/.git/modules/sub" >"$fix/sub/.git"; echo 0000 >"$repo/.git/modules/sub/HEAD"
ev Edit "$(file "$fix/sub/a.py")"; check "a submodule is no review worktree" "$GOT" deny
rm -rf -- "${fix:?}/sub"
for d in /tmp /var/tmp /dev/shm; do
  FLEET_ORCH_SCRATCH="" ev Bash "$(sh "git commit -m x")" ag1 "$ORCH" "$repo"; a=$GOT
  [[ $repo == "$d"/* ]] && check "with no scratch named, $d is scratch" "$a" pass
done
ev Edit "$(file a.py)" ag1 "$ORCH" "$fix"; check "a relative path is read from the call's folder" "$GOT" deny
ev Edit "$(file a.py)" ag1 "$ORCH" "$rev"; check "a review worktree's too" "$GOT" pass
ln -s "$fix" "$scratch/link"
ev Edit "$(file "$scratch/link/a.py")"; check "a link in scratch to a worktree is that worktree" "$GOT" deny
ev Write "$(file "$scratch/r1/mut.py")"; check "its scratch folder is its own" "$GOT" pass
ev Write "$(file "$scratch/../home/repo/a.py")"; check "a path that climbs out of scratch is not in it" "$GOT" deny
git init -q "$scratch-2"
ev Write "$(file "$scratch-2/a.py")"; check "nor is a folder whose name only starts the same" "$GOT" deny
ev Edit "$(file "$rev/a.py")"; check "a reviewer breaks code in a detached review worktree" "$GOT" pass
git -C "$repo" checkout -q --detach
ev Edit "$(file "$repo/a.py")"; check "a detached main checkout is no review worktree" "$GOT" deny
git -C "$repo" checkout -q main
mkdir "$repo/.git/worktrees/rev/rebase-merge"; echo "detached HEAD" >"$repo/.git/worktrees/rev/rebase-merge/head-name"
ev Bash "$(sh "git rebase --continue")" ag1 "$ORCH" "$rev"; check "a reviewer may rebase a detached one" "$GOT" pass
rm "$repo/.git/worktrees/rev/rebase-merge/head-name"
ev Edit "$(file "$rev/a.py")"; check "a stopped git am, which names no branch, holds none" "$GOT" pass
mkdir "$repo/.git/worktrees/fix/rebase-apply"
ev Edit "$(file "$fix/a.py")"; check "one on a branch is still on it" "$GOT" deny
rmdir "$repo/.git/worktrees/fix/rebase-apply"
echo refs/heads/fix >"$repo/.git/worktrees/rev/rebase-merge/head-name"
ev Edit "$(file "$rev/a.py")"; check "nor is a worktree in the middle of a branch's rebase" "$GOT" deny
rm -rf -- "${repo:?}/.git/worktrees/rev/rebase-merge"

ev Edit "$(file "$fix/a.py")" ""; check "the orchestrator's own edit goes on" "$GOT" pass
ev Edit "$(file "$fix/a.py")" ag1 "$OTHER"; check "a worker's subagent's edit goes on" "$GOT" pass
ev Bash "$(sh "git -C $fix push")" ag1 "$OTHER"; check "and its push" "$GOT" pass
ev Bash "$(sh "git -C $fix push")" ""; check "and the orchestrator's own push" "$GOT" pass
ev Read "$(file "$fix/a.py")"; check "a subagent's read goes on" "$GOT" pass

deny_sh() { ev Bash "$(sh "$1")" ag1 "$ORCH" "${2:-$work/home}"; check "refused: ${1//"$work"/}" "$GOT" deny; }
pass_sh() { ev Bash "$(sh "$1")" ag1 "$ORCH" "${2:-$work/home}"; check "goes on: ${1//"$work"/}" "$GOT" pass; }
deny_sh "cd $fix && git add -A && git commit -F /tmp/m"
deny_sh "git -C $fix commit -qa --amend --no-edit"
deny_sh "P=$fix; cd \$P && make; git -C \$P commit -qam 'ci: x'"
deny_sh "cd $fix || exit 1; git commit -m x"
deny_sh "git commit -m x" "$fix"
deny_sh "test -d $fix && cd $fix; git commit -m x" "$rev"
deny_sh "git -c user.name=x -C $scratch/onbranch commit -m x"
deny_sh "timeout 60 git push -q origin fix" "$fix"
deny_sh "bash -c 'cd $fix && git push'"
deny_sh "git push --force-with-lease origin HEAD:fix" "$rev"
deny_sh "git push https://github.com/o/r.git HEAD:x" "$scratch/toy"
deny_sh "git push origin main" "$scratch/clone"
deny_sh "git push" "$scratch/clone"
deny_sh "git push -q origin HEAD:refs/heads/fix" "$scratch/local"
deny_sh "git push $repo HEAD:fix" "$scratch/toy"
deny_sh "git push file://$repo HEAD:fix" "$scratch/toy"
deny_sh "git push -o ci.skip origin main" "$scratch/clone"
pass_sh "git push ../up.git main" "$scratch/clone"
for c in "merge --no-edit origin/main" "rebase origin/main" "cherry-pick abc" "revert HEAD" "am /tmp/p" "pull --no-rebase"; do
  deny_sh "git $c" "$fix"
done
pass_sh "git merge --no-edit origin/main" "$rev"
pass_sh "git merge --abort" "$fix"
pass_sh "git push -n origin fix" "$fix"
pass_sh "T=\$(mktemp -d); mkdir \$T/r; cd \$T/r; git init -q a; cd a; git commit -qm x" "$fix"
deny_sh "git push github.com:o/r.git HEAD:x" "$scratch/toy"
deny_sh "git -C $scratch/bare.git push --mirror $repo"
pass_sh "git pull --ff-only" "$fix"
pass_sh "git merge-base origin/main HEAD" "$fix"
pass_sh "git commit --dry-run" "$fix"
deny_sh "git commit -n -m x" "$fix"
pass_sh "git commit -qam 'mutant'" "$rev"
pass_sh "git commit -qm x && git push ../up.git main" "$scratch/toy"
pass_sh "D=\$(mktemp -d); cd \"\$D\" && git init -q && git commit -qm x"
pass_sh "cd $scratch/toy || exit 1; git commit -m x" "$fix"
pass_sh "git -C \"\$1\" commit -m x" "$fix"
pass_sh "git push --dry-run origin fix" "$fix"
pass_sh "git log --grep 'git commit' && echo git push" "$fix"
pass_sh "$(printf 'cat >%s/x <<%s\ngit push\nE\ngit status' "$scratch" "'E'")" "$fix"
pass_sh "git diff \"unclosed" "$fix"

agent() { # DESCRIPTION [PROMPT] [TYPE] [ISOLATION]
  jq -cn --arg d "$1" --arg p "${2:-Do it.}" --arg t "${3:-general-purpose}" --arg i "${4:-}" \
    '{description: $d, prompt: $p, subagent_type: $t, model: "opus"} + (if $i == "" then {} else {isolation: $i} end)'
}
ag() { ev Agent "$(agent "${@:3}")" ""; check "$2: $3${5:+ ($5)}" "$GOT" "$1"; } # WANT NAME DESCRIPTION [PROMPT] [TYPE] [ISOLATION]
ag deny "with room on a free engine, research is refused" "Research ocean data portal QC practice"
check "and names the lane and the rooms" "$(says 'fleet delegate' '--engine agy' 'Not free:' 'agy 5h 47%')" yes
ag deny "a lookup too" "Find where the port is set" "Do it." Explore
ag deny "a draft too" "Draft the outreach letters"
for d in "Fresh review round 2" "Verify the last small commit" "Elenchus reader r3 for techne #555" "Security round 2, PR 1193" \
  "Last check of the refused-loop fix" "Independent read of techne PR 648" "Fact-check the Forge docs changes" "Third pass on sed fixes" \
  "Check the last small sed delta" "Last narrow check of the watcher" "Patch review of #12, read only" "Re-read Raman's ICML draft" "Check ariadne#116's last commit"; do ag pass "a review goes on" "$d"; done
ag pass "a tool's own agent goes on" "Read Astral uv docs" "Do it." web-fetch
ag pass "a skill's own agent goes on" "SEELE chair ruling" "Do it." techne:seele-seat
ag pass "a stated reason goes on" "Scheduled Duet sync" "$(printf 'Sync both.\nNot free: it needs the signed-in browser, which agy has not.')"
check "and is on record" "$(jq -r 'select(.event == "fleet.orch_guard.not_free") | .reason' "$FLEET_LOG")" "it needs the signed-in browser, which agy has not."
ag pass "a short reason is one" "Scheduled Duet sync" "Not free: private"
ag deny "an empty reason is none" "Scheduled Duet sync" "$(printf 'Not free:\nSync both accounts now.')"
route '{"pick":"Duet Personal","free":true,"how":"a request in the Google Doc \"Duet requests (Personal)\"","rooms":"Duet Personal $399 of $500"}'
ag deny "Duet's credit is a free pool" "Research ocean data portal QC practice"
check "with its own way in" "$(says 'while Duet Personal has room' 'Google Doc "Duet requests (Personal)"')" yes
route "$SPENT"
ag pass "with every free engine spent, a lookup goes on" "Find where the port is set"
ag deny "but never one that writes code" "Fix the open Dependabot alerts"
for d in "Fix techne#716 round 6 findings" "Address review comments on PR 12" "Resolve the review findings on techne 704" \
  "Harden fleet send and launch" "Speed up klepsydra's PR checks" "Finish pharos 138's last two fixes"; do ag deny "nor" "$d"; done
ag deny "nor one whose prompt opens as an author's" "Guard: fewer wrong refusals" "Fix two wrong refusals of the guard."
ag deny "nor one told it is the author" "klepsydra 1187" "Read #1187. You are the author: work up to an open pull request."
ag deny "nor one whose prompt says it writes code" "Bring klepsydra's logs to standard" "You write code in https://github.com/ajbarea/klepsydra."
route "$FREE"
ag pass "a review goes on by how its prompt opens" "Read the pharos sweep PR" "Independent, read-only review of pharos#123."
ag deny "a word on a review further down makes it none" "Compare the cluster setups" "$(printf 'Goal: find out which job setup is faster, from the logs of the last month and the notes beside them.\nAn independent review follows.')"
route "$SPENT"
ag pass "a review whose prompt says so goes on" "Fresh review r2" "You are not the author. Fix nothing."
ag deny "nor one with a reason why it is not free" "Fix the alerts" "Not free: agy has no login there"
check "which goes to a worker" "$(says 'fleet brief NAME FILE' "$(readlink -f "$here/../fleet")/launch.sh NAME" 'task-NAME.src' 'agy 5h 0%')" yes
ag deny "nor one given a worktree to write in" "Sweep techne" "Do it." general-purpose worktree
ag pass "a reviewer given one goes on" "Review techne 555" "Do it." general-purpose worktree
ev Agent "$(agent "Research x")" "" "$OTHER"; check "a worker's Agent call is its own" "$GOT" pass
: >"$work/route.calls"
ev Agent "$(agent "Review x")" ""; check "a review reads no rooms" "$(wc -l <"$work/route.calls")" 0
check "each refusal is on record, with who and what" \
  "$(jq -c 'select(.event == "fleet.orch_guard.refused") | [.tool, .agent_id, .rule]' "$FLEET_LOG" | sort -u | tr '\n' ' ')" \
  '["Agent",null,"code"] ["Agent",null,"free-engine"] ["Bash","ag1","am"] ["Bash","ag1","cherry-pick"] ["Bash","ag1","commit"] ["Bash","ag1","merge"] ["Bash","ag1","pull"] ["Bash","ag1","push"] ["Bash","ag1","rebase"] ["Bash","ag1","revert"] ["Edit","ag1","write"] ["MultiEdit","ag1","write"] ["NotebookEdit","ag1","write"] ["Write","ag1","write"] '

# It must never stop the orchestrator: what fails lets the call through and says so.
rm -f "$work/route"
ev Agent "$(agent "Research x")" ""; check "no rooms to read: the lookup goes on" "$GOT" pass
ev Edit "$(file "$fix/a.py")"; check "but a refusal needs no rooms" "$GOT" deny
printf 'raise SystemExit(3)\n' >"$work/broken.py"
printf 'import time\ntime.sleep(9)\n' >"$work/slow.py"
: >"$FLEET_LOG"
FLEET_ORCH_GUARD=$work/broken.py ev Edit "$(file "$fix/a.py")"; check "a check that breaks lets the call through" "$GOT" pass
FLEET_ORCH_GUARD=$work/none.py ev Edit "$(file "$fix/a.py")"; check "and so does one that is not there" "$GOT" pass
FLEET_ORCH_GUARD_S=1 FLEET_ORCH_GUARD=$work/slow.py ev Edit "$(file "$fix/a.py")"; check "and one that hangs" "$GOT" pass
check "each on record" "$(jq -r 'select(.event == "fleet.orch_guard.skipped") | .code' "$FLEET_LOG" | tr '\n' ' ')" "3 2 124 "
ev Edit '{"file_path": 7}'; check "an input it cannot read goes on" "$GOT" pass
check "on record too" "$(jq -r 'select(.event == "fleet.orch_guard.unread") | .tool' "$FLEET_LOG")" Edit
ev Edit "$(file "$fix/a.py")" ag1 "$ORCH" /nowhere; check "a call's folder that is gone changes nothing for a full path" "$GOT" deny

start() { # SESSION: what a subagent of SESSION is told at its start
  jq -cn --arg s "$1" '{session_id: $s, hook_event_name: "SubagentStart", agent_id: "ag1", agent_type: $ty}' --arg ty "${2:-general-purpose}" |
    bash "$hook" | jq -r '.hookSpecificOutput.additionalContext // empty'
}
check "his subagent is told at its start" "$([[ $(start "$ORCH") == *"worktree add --detach"* ]] && echo told)" told
check "with where a report may go" "$([[ $(start "$ORCH") == *"a report"* ]] && echo told)" told
check "a plugin's own agent is told nothing: its skill says where it writes" "$(start "$ORCH" techne:seele-seat)" ""
check "a worker's is not" "$(start "$OTHER")" ""

echo
echo "$pass passed, $fail failed"
(( fail == 0 ))
