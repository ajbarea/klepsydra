#!/usr/bin/env bash
# Tests for the review-queue cap: review_queue.py, review-cap.sh, `fleet prs`,
# and the paths that ask it (fleet delegate --kind draft, the agy hook), against a
# stub gh that serves a GraphQL reply this file writes. Starts no tmux server.
# Run: make test-review-cap
set -uo pipefail

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
# shellcheck source=fleet/tests/isolate.sh
. "$here/tests/isolate.sh" && isolate "$work" || exit 2 # never this machine's own fleet
trap 'tmux -L "rc-test-$$" kill-server 2>/dev/null; keep_logs; rm -rf -- "${work:?}"' EXIT

pass=0 fail=0
check() { # NAME GOT WANT
  if [[ "$2" == "$3" ]]; then pass=$((pass + 1)); printf '  ok   %s\n' "$1"
  else fail=$((fail + 1)); printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "$2"; fi
}
has() { grep -qF -- "$2" <<<"$1" && echo yes || echo no; } # TEXT NEEDLE
n() { local f c=0; for f in "$@"; do [[ -e $f ]] && c=$((c + 1)); done; echo "$c"; } # PATH...: how many exist

mkdir -p "$work/bin" "$work/state" "$work/home" "$work/repo"
export HOME="$work/home" FLEET_STATE="$work/state" FLEET_LOG="$work/state/log/fleet.log"
export FLEET_TECHNE_TOML="$work/techne.toml" FLEET_GH="$work/bin/gh" FLEET_REVIEW_CAP_TTL=0
export FLEET_SYSTEMD_RUN=none FLEET_MIN_AVAIL_MB=1 FLEET_AGY="$work/bin/no-agy" FLEET_COPILOT="$work/bin/no-copilot"
export FLEET_SEND_CMD=/bin/true FLEET_PRS=0
unset FLEET_REVIEW_CAP
cat >"$FLEET_TECHNE_TOML" <<'EOF'
github_user = "aj"
[[sisters]]
name = "one"
status = "active"
[[sisters]]
name = "two"
status = "active"
[[sisters]]
name = "gone"
status = "active"
[[sisters]]
name = "old"
status = "backburner"
[[sisters]]
name = "lab"
repo = "labs/lab"
status = "active"
kind = "team"
EOF
git -C "$work/repo" init -q && echo x >"$work/repo/f" && git -C "$work/repo" add f && git -C "$work/repo" -c user.name=t -c user.email=t@t commit -qm x

# The stub gh: `api graphql` prints $work/reply.json (or fails as $work/gh-mode says)
# and counts its calls; `label list` and `label create` serve and record labels.
cat >"$FLEET_GH" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$work/gh-calls"
case "\$1 \$2" in
  "api graphql")
    case \$(cat "$work/gh-mode" 2>/dev/null) in
      down) echo "HTTP 502: Bad Gateway" >&2; exit 1 ;;
      garbage) echo "<html>"; exit 0 ;;
    esac
    cat "$work/reply.json"; [[ \$(jq '.errors | length' "$work/reply.json") == 0 ]] ;;
  "label list") cat "$work/labels-\$(sed 's|.*/||' <<<"\$4").json" 2>/dev/null || echo '[]' ;;
  "label create") echo "\$*" >>"$work/labels-made" ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$FLEET_GH"

# reply SPEC...: a GraphQL reply for sisters one, two and gone (gone: NOT_FOUND).
# SPEC is REPO:ENGINE[:AUTHOR[:AGE[:COMMENT|COMMENT...]]], ENGINE "-" for none, "a+b" for
# two labels; AGE is days (default 1) or a date (YYYY-MM-DD) the PR was opened.
reply() {
  python3 -I - "$@" >"$work/reply.json" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone
repos = {"one": [], "two": [], "lab": []}
for n, spec in enumerate(sys.argv[1:], 1):
    f = spec.split(":", 4) + [""] * 4
    repo, eng, author, days, comments = f[0], f[1], f[2] or "aj", f[3] or "1", f[4]
    labels = [] if eng == "-" else [{"name": "engine:" + e} for e in eng.split("+")]
    when = datetime.fromisoformat(days + "T00:00:00+00:00") if "-" in days else datetime.now(timezone.utc) - timedelta(days=float(days))
    created = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    repos[repo].append({"number": n, "title": f"pr {n}", "url": f"https://github.com/aj/{repo}/pull/{n}",
        "createdAt": created, "isDraft": False, "author": {"login": author},
        "labels": {"nodes": labels + [{"name": "bug"}]},
        "comments": {"nodes": [{"body": c.replace("\\n", "\n")} for c in comments.split("|") if c]},
        "reviews": {"nodes": []}})
data = {f"r{i}": {"nameWithOwner": f"aj/{r}", "pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": repos[r]}}
        for i, r in enumerate(["one", "two"])}
data["r2"] = None
data["r3"] = {"nameWithOwner": "labs/lab", "pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": repos["lab"]}}
print(json.dumps({"data": data, "errors": [{"type": "NOT_FOUND", "path": ["r2"], "message": "Could not resolve"}]}))
PY
}
# free N: N free-engine PRs (agy and Copilot, both repos) plus PRs that never count:
# Opus and Sonnet, unlabelled ones, Dependabot's and an outsider's, an unknown engine.
free() {
  local -a s=(one:opus two:sonnet one:-:aj one:-:dependabot two:-:someone one:gemini)
  local i
  for ((i = 0; i < $1; i++)); do s+=("$( ((i % 2)) && echo two:copilot || echo one:agy)"); done
  reply "${s[@]}"
}
q() { python3 -I "$here/review_queue.py" "$@"; }
rc() { "$@" >/dev/null 2>&1; echo $?; }
dl() { bash "$here/delegate.sh" --dir "$work/repo" "$@" "$work/task.md"; }
echo "a task" >"$work/task.md"

echo "cap: under, at and over"
free 9
check "9 free-engine PRs: under the cap of 10, counting only agy and Copilot labels" "$(q cap | jq -c '[.count, .cap, .refuse, .skipped]'; echo "rc ${PIPESTATUS[0]}")" '[9,10,false,["aj/gone"]]
rc 0'
check "fleet prs --cap says so" "$(bash "$here/prs.sh" --cap 2>&1; echo "rc $?")" "ok: 9 free-engine PRs wait for review, under the cap of 10
rc 0"
check "under the cap a draft starts (it gets past the gate)" "$(has "$(dl --kind draft 2>&1)" 'refused:')" no
free 10
lanes=$(n "$FLEET_STATE"/delegate/*)
check "10: at the cap, refused" "$(q cap | jq -c '[.count, .refuse]'; echo "rc ${PIPESTATUS[0]}")" '[10,true]
rc 3'
out=$(dl --kind draft 2>&1); r=$?
check "at the cap a draft is refused with exit 3" "$r" 3
check "the refusal names the count, the cap and the PRs" "$(has "$out" "refused: 10 free-engine PRs wait for review, at or over the cap of 10 (FLEET_REVIEW_CAP): one#")" yes
check "naming the oldest five and how many more" "$(grep -c -- ' and 5 more\.$' <<<"$out")" 1
check "and says how to proceed" "$(has "$out" "Review and merge or close some (fleet prs lists them per engine), or give this job to Opus")" yes
check "the log line is structured: count, cap, PRs, job" "$(tail -n1 "$FLEET_LOG" | jq -c '[.level, .target, .message, .count, .cap, .job, (.prs | test("^(one|two)#[0-9]+ \\((agy|copilot), [0-9.]+d\\), .* and 5 more$"))]')" \
  '["WARN","fleet::delegate","review cap: free-engine job refused","10","10","delegate draft",true]'
check "nothing reached an engine" "$(n "$FLEET_STATE"/delegate/*)" "$lanes"
free 11
check "11: over the cap, refused" "$(rc dl --kind draft)" 3
check "FLEET_REVIEW_CAP=12 admits it" "$(FLEET_REVIEW_CAP=12 q cap | jq .refuse)" false
check "a cap that is not a number fails closed" "$(FLEET_REVIEW_CAP=ten rc q cap)" 4
check "fleet prs --cap over the cap: exit 3" "$(rc bash "$here/prs.sh" --cap)" 3
reply one:agy two:copilot:copilot-swe-agent one:agy+opus two:opus one:-:aj
check "a cloud Copilot agent's PR and a free-engine PR Opus took over both count" "$(q cap | jq -c '[.count, ([.prs[].number] | sort)]')" '[3,[1,2,3]]'

echo "read-only jobs are never refused"
echo down >"$work/gh-mode"
: >"$work/gh-calls"
for k in research review ci; do
  check "delegate --kind $k with GitHub down: not refused" "$(has "$(dl --kind "$k" 2>&1)" 'refused:')" no
done
check "and they never ask GitHub" "$(wc -l <"$work/gh-calls")" 0

echo "GitHub unreadable: writing jobs fail closed"
out=$(dl --kind draft 2>&1); r=$?
check "a draft is refused with exit 4" "$r" 4
check "saying why" "$(has "$out" "refused: the review queue cannot be counted (GitHub cannot be read: gh exit 1: HTTP 502: Bad Gateway)")" yes
check "logged as an error with the reason" "$(tail -n1 "$FLEET_LOG" | jq -c '[.level, .reason]')" '["ERROR","GitHub cannot be read: gh exit 1: HTTP 502: Bad Gateway"]'
echo garbage >"$work/gh-mode"
check "an answer that is not JSON: exit 4" "$(rc q cap)" 4
rm -f "$work/gh-mode"
free 1
jq '.errors += [{"type": "RATE_LIMITED", "message": "API rate limit exceeded"}]' "$work/reply.json" >"$work/r" && mv "$work/r" "$work/reply.json"
check "a rate limit beside the data: exit 4" "$(q cap | jq -r .error; echo "rc ${PIPESTATUS[0]}")" "GitHub cannot be read: API rate limit exceeded
rc 4"
free 1
jq '.data.r0.pullRequests.pageInfo.hasNextPage = true' "$work/reply.json" >"$work/r" && mv "$work/r" "$work/reply.json"
check "over 100 open PRs in a sister cannot be counted: exit 4" "$(rc q cap)" 4
free 1
jq '.data.r1 = null | .errors = []' "$work/reply.json" >"$work/r" && mv "$work/r" "$work/reply.json"
check "a sister with no answer and no error: exit 4" "$(rc q cap)" 4
check "no sister list: exit 4" "$(FLEET_TECHNE_TOML=$work/none rc q cap)" 4
jq -c '.data |= map_values(null) | .errors = [range(4) | {type: "NOT_FOUND", path: ["r\(.)"], message: "Could not resolve"}]' "$work/reply.json" >"$work/r" && mv "$work/r" "$work/reply.json"
check "every sister NOT_FOUND (a token that sees none): exit 4, not an empty queue" "$(q cap | jq -r .error | cut -c1-48; echo "rc ${PIPESTATUS[0]}")" "GitHub cannot be read: no active sister answered
rc 4"
check "a TTL that is not a number fails closed" "$(FLEET_REVIEW_CAP_TTL=soon rc q cap)" 4
reply one:AGY two:Engine:Copilot
jq '.data.r1.pullRequests.nodes[0].labels.nodes = [{"name": "Engine:Copilot"}] | .data.r0.pullRequests.nodes[0].labels.nodes = [{"name": "engine:AGY"}]' "$work/reply.json" >"$work/r" && mv "$work/r" "$work/reply.json"
check "engine labels match in any case" "$(q cap | jq -c '[.count, [.prs[].engine]]')" '[2,["agy","copilot"]]'
free 3
: >"$work/gh-calls"
bash "$here/prs.sh" --cap >/dev/null 2>&1
check "fleet prs --cap reads GitHub once" "$(grep -c '^api graphql' "$work/gh-calls")" 1

echo "the cache"
free 2
rm -f "$FLEET_STATE"/review-queue-*.json
: >"$work/gh-calls"
FLEET_REVIEW_CAP_TTL=60 q cap >/dev/null
check "a fresh cache answers the second ask" "$(FLEET_REVIEW_CAP_TTL=60 q cap | jq -r .source; wc -l <"$work/gh-calls")" "cache
1"
echo down >"$work/gh-mode"
rm -f "$FLEET_STATE"/review-queue-*.json
FLEET_REVIEW_CAP_TTL=60 q cap >/dev/null
check "a failed read is never cached" "$(n "$FLEET_STATE"/review-queue-*.json)" 0
rm -f "$work/gh-mode"

echo "the agy and Copilot hook: a PR opened over the cap is denied (#618)"
# The fleet hook stub records the call and prints what the engine must never read.
cat >"$work/fleet-hook.sh" <<EOF
#!/usr/bin/env bash
cat >>"$work/hook-calls"; echo; echo CARD-OUTPUT
EOF
hk() { # ENGINE COMMAND: the hook's stdout for a PreToolUse running COMMAND
  local payload
  if [[ $1 == agy ]]; then payload=$(jq -cn --arg c "$2" '{conversationId: "s1", toolCall: {name: "run_command", args: {CommandLine: $c}}}')
  else payload=$(jq -cn --arg c "$2" '{sessionId: "s1", toolName: "bash", toolArgs: ({command: $c} | tojson)}'); fi
  KLEPSYDRA_FLEET_HOOK="$work/fleet-hook.sh" KLEPSYDRA_FLEET_CMD="${KLEPSYDRA_FLEET_CMD:-$here/fleet}" \
    bash "$here/../hooks/klepsydra-engine.sh" "$1" "$([[ $1 == agy ]] && echo PreToolUse || echo preToolUse)" <<<"$payload"
}
deny() { jq -r '.reason // .permissionDecisionReason // empty' 2>/dev/null <<<"$1" | head -n 1; } # OUT: the deny reason
free 3
check "under the cap an agy PR with its label opens (the card's hook runs as before)" "$(hk agy 'gh pr create --fill --label engine:agy' | tail -n 1)" CARD-OUTPUT
free 10
: >"$work/hook-calls"
# The push in it turns the push guard on where the hook runs: a scratch repo, never the caller's checkout.
git -C "$work/repo" worktree add -q "$work/pushwt" 2>/dev/null
# This checkout's own hooks path before the push: a worktree made from a checkout carrying
# the guard inherits it (git copies config.worktree), so the check is that it did not change.
here_hooks=$(git -C "$here" config --get core.hooksPath)
out=$(cd "$work/pushwt" && hk agy 'git push -u origin b && gh pr create --fill --label "bug,engine:agy" --assignee aj')
check "at the cap it is denied: one JSON decision, the count and what to do" "$(jq -c '[.decision, (.reason | startswith("refused: 10 free-engine PRs wait for review")), (.reason | test("Stop here: push the branch, leave the PR unopened"))]' <<<"$out")" '["deny",true,true]'
check "  its push guard went to the scratch repo, not this checkout" "$(git -C "$work/pushwt" config --get core.hooksPath | grep -c fleet-hooks) $([[ $(git -C "$here" config --get core.hooksPath) == "$here_hooks" ]] && echo 0 || echo 1) $(git -C "$work/repo" config --worktree --get core.hooksPath | grep -c fleet-hooks)" "1 0 0"
# The card's update runs after the decision, in the background: up to 5 s for it.
for (( i = 0; i < 50; i++ )); do [[ -s $work/hook-calls ]] && break; sleep 0.1; done
check "and the card still sees the call" "$(jq -r '.tool_input.command' "$work/hook-calls" 2>/dev/null | grep -c 'gh pr create')" 1
check "gh -R REPO pr new counts as opening one" "$(deny "$(hk agy 'gh -R aj/one pr new --label engine:agy')" | cut -c1-8)" refused:
check "a PR with no engine label is denied, even under the cap" "$(free 3; deny "$(hk agy 'gh pr create --fill')")" "label the PR with the engine that wrote it: add --label engine:agy to gh pr create (klepsydra#618)"
check "agy cannot label its PR as another engine's" "$(free 3; deny "$(hk agy 'gh pr create --label engine:opus')" | cut -c1-14)" "label the PR w"
check "gh api writing to /pulls is denied: it cannot label the PR" "$(free 3; deny "$(hk agy 'gh api repos/aj/one/pulls -f title=x -f head=b -f base=main')" | cut -c1-28)" "open the PR with gh pr creat"
for c in 'gh pr view 3' 'gh pr list --state open' 'gh api repos/aj/one/pulls' 'gh pr checks 3' 'gh api repos/aj/one/pulls/3/comments -f body=x'; do
  check "at the cap, '$c' runs" "$(free 10; hk agy "$c" | tail -n 1)" CARD-OUTPUT
done
echo down >"$work/gh-mode"
check "GitHub unreadable: denied (fail closed)" "$(deny "$(hk agy 'gh pr create --label engine:agy')" | cut -c1-48)" "refused: the review queue cannot be counted (Git"
rm -f "$work/gh-mode"
free 10
check "Copilot's shape gets Copilot's decision" "$(hk copilot 'gh pr create --label engine:copilot' | jq -c '[.permissionDecision, (.permissionDecisionReason | startswith("refused: 10"))]')" '["deny",true]'
check "fleet missing: denied, never waved through" "$(deny "$(KLEPSYDRA_FLEET_CMD=$work/no-fleet hk agy 'gh pr create --label engine:agy')" | cut -c1-48)" "refused: the review queue could not be checked ("

echo "the gate reads a command as a shell splits it"
# shellcheck source=hooks/klepsydra-pr-gate.sh
. "$here/../hooks/klepsydra-pr-gate.sh"
# shellcheck source=scripts/cpu-ms.sh
. "$here/../scripts/cpu-ms.sh"
while IFS='|' read -r want c; do
  check "$want: $c" "$(pr_classify agy "$c")" "$want"
done <<'EOF'
create-labelled|gh pr create --fill --label engine:agy
create-labelled|gh pr create --label "bug, engine:agy" --title t
create-labelled|gh pr create -lengine:agy
create-labelled|gh pr create --label=Engine:AGY
create-labelled|gh -R aj/one pr new -l engine:agy
create-labelled|gh pr -R aj/one create --label engine:agy
create-labelled|GH_REPO=aj/one command /usr/bin/gh pr create --label engine:agy
create-labelled|timeout 30 gh pr create --label engine:agy
create-unlabelled|gh pr create --fill
create-unlabelled|gh pr create --title "engine:agy" --body "engine:agy"
create-unlabelled|gh pr create --fill # --label engine:agy
create-unlabelled|gh pr create --label engine:opus
create-unlabelled|bash -c 'cd x && gh pr create --fill'
create-unlabelled|bash -lc "gh pr create"
create-unlabelled|eval gh pr create --fill
create-unlabelled|"gh" pr create
create-unlabelled|gh pr create --label engine:agy; gh pr create --fill
api-write|gh api repos/aj/one/pulls -f title=x -f head=b -f base=main
api-write|gh api -X POST repos/aj/one/pulls --input body.json
api-write|gh api repos/aj/one/pulls -ftitle=x
api-write|gh api graphql -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'
none|gh pr view 3
none|gh pr list --state open
none|gh pr create --help
none|gh api repos/aj/one/pulls
none|gh api repos/aj/one/pulls/3/comments -f body=x
none|git commit -m "never run gh pr create here"
none|echo gh pr create
none|grep -rn "gh pr create" docs
none|gh issue create --label engine:agy
EOF
# Differential (fixtures/pr-gate-corpus.txt): each command runs in real bash,
# with the stubs first on PATH and no gh login, and the gate must call it a PR create
# exactly when bash ran gh pr create; "!! " rows may be held though bash ran none.
mkdir -p "$work/diffbin" "$work/diffrun/repo" "$work/ghcfg"
echo '[]' >"$work/diffrun/f.json"
# shellcheck disable=SC2016 # the stub's own $1, $2 and $a expand when it runs
printf '#!/bin/sh\nfor a; do [ "$a" = --help ] && exit 0; done\n[ "$1" = pr ] && { [ "$2" = create ] || [ "$2" = new ]; } && echo PRCREATE >>"%s"\nexit 0\n' "$work/diff.log" >"$work/diffbin/gh"
printf '#!/bin/sh\nexit 0\n' | tee "$work/diffbin/git" "$work/diffbin/make" >/dev/null
chmod +x "$work/diffbin/"*
total=0 differ=""
while IFS= read -r line; do
  [[ -z $line || $line == "#"* ]] && continue
  held=no
  [[ $line == "!! "* ]] && held=yes line=${line#!! }
  c=$(printf '%b' "$line")
  : >"$work/diff.log"
  (cd "$work/diffrun" && env -i PATH="$work/diffbin:/usr/bin:/bin" HOME="$work" TMPDIR="$work" GH_TOKEN=invalid GH_CONFIG_DIR="$work/ghcfg" \
    timeout 5 bash -c "$c" </dev/null >/dev/null 2>&1)
  ran=$([[ -s $work/diff.log ]] && echo yes || echo no)
  v=$(pr_classify agy "$c")
  said=$([[ $v == create-* || $v == unreadable ]] && echo yes || echo no)
  total=$((total + 1))
  [[ $ran == "$said" || ( $held == yes && $said == yes ) ]] || differ+=" [$line: bash $ran, gate $v]"
done <"$here/fixtures/pr-gate-corpus.txt"
check "the gate agrees with bash on every corpus command ($total)" "${differ:-agrees}" agrees
check "a here-document with an apostrophe inside \$(...) hides no later command" "$(pr_classify agy $'git commit -m "$(cat <<\'EOF\'\nfix: don\'t crash\nEOF\n)" && gh pr create --fill')" create-unlabelled
check "and keeps a label after it" "$(pr_classify agy $'gh pr create --body "$(cat <<\'EOF\'\nAJ\'s (fix\nEOF\n)" --label engine:agy')" create-labelled
check "inside \$(...) a here-document may end at EOF) on one line, as bash allows" "$(pr_classify agy $'gh pr create --body "$(cat <<\'EOF\'\nit\'s (done\nEOF)" --label engine:agy')" create-labelled
check "a 300 KB word scans in well under a second of processor time" "$(cpu_least 1 pr_classify agy "echo \"$(head -c 300000 /dev/zero | tr '\0' x)\"" >/dev/null; echo $((REPLY < 1000)))" 1
check "a script a shell reads from a here-document is read as one" "$(pr_classify agy $'bash <<\'EOF\'\ngh pr create --fill --label engine:agy\nEOF')" create-labelled
check "(( a << b )) is arithmetic, not a here-document" "$(pr_classify agy $'(( x = 1 << 2 )); gh pr create --label engine:agy')" create-labelled
check "a command over 128 KiB is read (on fd 3, not argv)" "$(pr_classify agy "cat >notes.py <<'EOF'
$(head -c 200000 /dev/zero | tr '\0' 'x')
EOF")" none
check "a label before a redirect is still a label" "$(pr_classify agy 'gh pr create --label engine:agy>out.txt')" create-labelled
check "a mid-word # is no comment" "$(pr_classify agy 'gh pr create --title fix#1 --label engine:agy')" create-labelled
mkdir -p "$work/nopy" && printf '#!/bin/sh\nexit 1\n' >"$work/nopy/python3" && chmod +x "$work/nopy/python3"
check "an edit whose text names gh pr create is no shell call (python3 never asked)" "$(PATH="$work/nopy:$PATH" pr_gate_payload agy '{"toolInput":{"Path":"notes.md","CodeContent":"run gh pr create later"}}' | wc -c)" 0
check "a line continuation is one command" "$(pr_classify agy $'git push && gh \\\n  pr create --fill')" create-unlabelled
mkdir -p "$work/nopy" && printf '#!/bin/sh\nexit 1\n' >"$work/nopy/python3" && chmod +x "$work/nopy/python3"
check "a command the gate cannot read (python3 fails) is held, not waved through" "$(PATH="$work/nopy:$PATH" pr_gate agy 'gh pr create --label engine:agy' | cut -c1-50)" "this command could not be read for the review cap "
check "an unclosed quote that names a PR is held (unreadable), not read word by word" "$(pr_classify agy 'gh pr create --title "oops')" unreadable
check "an unclosed quote that names none runs" "$(pr_classify agy 'echo "oops')" none
out=$(free 10; jq -cn '{sessionId: "s1", toolName: "bash", toolArgs: ({command: "gh pr create --label engine:copilot"} | tojson)}' |
  KLEPSYDRA_FLEET_CMD="$here/fleet" bash "$here/../hooks/klepsydra-pr-gate.sh" copilot)
check "Copilot's own hook (the gate by itself) denies in Copilot's shape" "$(jq -c '[.permissionDecision, (.permissionDecisionReason | startswith("refused: 10"))]' <<<"$out")" '["deny",true]'
check "and says nothing on any other call" "$(jq -cn '{toolName: "bash", toolArgs: ({command: "gh pr view 3"} | tojson)}' | bash "$here/../hooks/klepsydra-pr-gate.sh" copilot | wc -c)" 0
mkdir -p "$work/lonehook"; cp "$here/../hooks/klepsydra-engine.sh" "$work/lonehook/"
check "the gate file missing beside the agy hook: a PR call is denied, not waved through" "$(jq -cn '{conversationId: "s1", toolCall: {name: "run_command", args: {CommandLine: "gh pr create --label engine:agy"}}}' |
  KLEPSYDRA_FLEET_HOOK="$work/fleet-hook.sh" bash "$work/lonehook/klepsydra-engine.sh" agy PreToolUse | jq -r .decision)" deny
check "the live agy payload's shape (captured 12-01) is read" "$(pr_payload_command '{"toolInput":{"CommandLine":"gh pr create --fill","WaitMsBeforeAsync":5000,"toolSummary":"Run gh pr create"}}')" "gh pr create --fill"

echo "fleet install registers the gate for both engines"
mkdir -p "$work/inst/copilot" "$work/inst/gemini/config"
FLEET_HOOK_DIR="$work/inst/claude" COPILOT_HOME="$work/inst/copilot" GEMINI_CONFIG_DIR="$work/inst/gemini/config" FLEET_LIVE_CONF=0 \
  bash "$here/install.sh" --hooks --force --no-cutover >/dev/null 2>&1
check "the gate is copied beside the agy hook" "$(cmp -s "$here/../hooks/klepsydra-pr-gate.sh" "$work/inst/claude/klepsydra-pr-gate.sh" && echo same)" same
check "Copilot's preToolUse runs the gate first" "$(jq -r '.version, .hooks.preToolUse[0].bash' "$work/inst/copilot/hooks/klepsydra-review-cap.json")" "1
test -f ~/.claude/klepsydra-pr-gate.sh || exit 0; bash ~/.claude/klepsydra-pr-gate.sh copilot"
check "agy's PreToolUse waits long enough for the gate (15 s)" "$(jq '.klepsydra.PreToolUse[0].hooks[0].timeout' "$work/inst/gemini/config/hooks.json")" 15
check "no Copilot folder: none is made" "$(rm -rf -- "${work:?}/inst/copilot"; FLEET_HOOK_DIR="$work/inst/claude" COPILOT_HOME="$work/inst/copilot" GEMINI_CONFIG_DIR="$work/inst/gemini/config" FLEET_LIVE_CONF=0 bash "$here/install.sh" --hooks --force --no-cutover >/dev/null 2>&1; [[ -e $work/inst/copilot ]] && echo made || echo none)" none

echo "fleet prs: review cost per engine"
reply "one:agy:aj:2:Round 1 at abc: 2 Blocking|**Not clean**: 1 Should-fix|First-pass review by agy (read-only)|Independent review by copilot: 2 leads|Merged main in" \
  "two:agy:aj:4:Independent review, three rounds. Round 1 found 2, round 2 found 1, Round 3 clean." \
  "one:opus:aj:1" "two:-:aj:9:Clean at 123abc" "one:agy+copilot:aj:1"
rep=$(q report)
check "agy: 2 PRs, median age 3 days, 5 rounds (2 verdicts; one comment naming Round 3)" "$(jq -c '.engines[] | select(.engine == "agy") | [.open, .median_age_days, .rounds_total, .rounds_mean]' <<<"$rep")" "[2,3.0,5,2.5]"
check "every engine row, unlabelled and mixed last" "$(jq -c '[.engines[] | [.engine, .open, .rounds_total]]' <<<"$rep")" '[["agy",2,5],["opus",1,0],["unlabelled",1,1],["mixed",1,0]]'
check "the text report has a row per engine" "$(bash "$here/prs.sh" | awk 'NR > 1 && !/^skipped/ { print $1, $2 }' | paste -sd,)" "agy 2,opus 1,unlabelled 1,mixed 1"
check "and names the sister with no GitHub repo" "$(bash "$here/prs.sh" | tail -n1)" "skipped (no GitHub repo): aj/gone"
reply one:agy:aj:0.2 two:-:aj:0.2 one:-:aj:2026-11-20 two:-:dependabot:0.2 one:agy+opus:aj:0.2 one:-:aj:0.1 lab:-:aj:0.1
check "fleet prs --unlabelled: aj's PRs with no engine label, opened since the rule began, never a team repo's" "$(bash "$here/prs.sh" --unlabelled | cut -f1 | paste -sd' ')" "one#6 two#2"
check "an unknown flag: usage, exit 2" "$(rc bash "$here/prs.sh" --bogus)" 2

echo "fleet doctor: open PRs with no engine label"
doc() { FLEET_PRS=1 FLEET_DOCTOR_PRS_TTL=0 FLEET_SOCK="rc-test-$$" FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false timeout 120 bash "$here/doctor.sh" 2>/dev/null | grep 'engine labels'; }
check "doctor warns and lists them" "$(doc)" "warn engine labels: 2 open PRs carry no engine:<x> label: one#6 two#2 (label each: gh pr edit N -R OWNER/REPO --add-label engine:<x>)"
reply one:agy two:copilot
check "every PR labelled: ok" "$(doc)" "ok   engine labels: every open fleet PR names its engine"
echo down >"$work/gh-mode"
check "GitHub down: a warning that says why" "$(doc)" "warn engine labels: unknown: the open PRs could not be read: GitHub cannot be read: gh exit 1: HTTP 502: Bad Gateway"
rm -f "$work/gh-mode"
check "FLEET_PRS=0 skips the check" "$(FLEET_SOCK="rc-test-$$" FLEET_SYSTEMCTL=false FLEET_CURL=false FLEET_TAILSCALE=false timeout 120 bash "$here/doctor.sh" 2>/dev/null | grep -c 'engine labels')" 0

echo "fleet prs --labels: idempotent"
echo '[{"name":"engine:agy"},{"name":"engine:copilot"},{"name":"engine:opus"},{"name":"engine:sonnet"}]' >"$work/labels-one.json"
echo '[{"name":"engine:agy"}]' >"$work/labels-two.json"
: >"$work/labels-made"
bash "$here/prs.sh" --labels >/dev/null 2>&1
check "only the missing labels are made: none in one, three in two, four in gone, none in the team repo" "$(grep -c '' "$work/labels-made") $(grep -c -- '-R aj/two' "$work/labels-made") $(cat "$work/labels-made" "$work/gh-calls" | grep -c -- '-R labs/lab')" "7 3 0"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
(( fail == 0 ))
