# Engine adapters: running agy and Copilot from the fleet

`fleet delegate` hands read-only work (research, drafts, a first-pass PR
review, CI triage) to another vendor's agent CLI, so the orchestrator's Claude
quota goes to orchestration, final review and anything that enters a paper or a
team repo. Code: `fleet/delegate.sh` (the command), `fleet/engines.sh` (one
adapter per engine behind one interface), `hooks/klepsydra-agy-locked.json` and
`hooks/klepsydra-engine-rules.md` (the policy and rules the launcher shares).
Tests: `make test-delegate` (stubs), `fleet/attack_live.sh` (the real engines).

Everything an engine writes is an unverified lead. Claude checks what it uses.

## Playbook: using agy and Copilot as agents

<!-- budget: 1200 words for this section -->

Evidence is from 2026-11-09 to 11-11. Run ids (`1110-...`, `1111-...`) are
folders under `$FLEET_STATE/delegate/`; "friction" and "HEPH" are the dated
lines in `friction.md` and `ORCHESTRATOR.md` (`HEPH.md` until #451) there. The per-engine scorecard stays in
klepsydra#346 and grows as runs accrue. Both engines run read-only in a snapshot
of committed files, so uncommitted work reaches them only inside the task file.

### Which engine for what

| Job | Engine | Evidence |
|---|---|---|
| Web research with sources | agy | Cover-flow practice: high quality, cited (1110-194814-0588). LinkedIn research: all 6 projects real (1111-063103-4c91). |
| Qualifier sweep over long rule text | agy | Found 2 real qualifiers an Opus reader missed in a paper explainer (HEPH 11-10 21:5x, friction 11-10 p4-sheet); 4 real gaps in the sphragis code, 2 wrong (HEPH 11-11 08:09); more real issues than Copilot on the QML paper (friction 11-11 qml-paper). |
| Consistency check of a deck against a paper | Copilot | Line-cited stale slides in the big FA deck (1110-195107-d35b). |
| Second reader on a code PR | Copilot | 1 real finding per PR on sphragis (HEPH 11-11 08:09), 5 real leads across the next three PRs (HEPH 11-11 11:49); nothing new on a talks diff already reviewed (HEPH 11-10 22:4x) or on klepsydra#350 (HEPH 11-11 15:07). |
| Word counts and time grades | neither | agy said 870 words, the script said 947; Copilot said 1,200 (friction 11-11 c810). Run the gate. |

Both engines state a wrong claim in the same confident voice as a true one.
Known misses: agy's "token-pooled" estimand, where the code averages over
examples (HEPH 11-10 21:5x, friction 11-10 p4-sheet); agy's two wrong lexicon
claims about VADER (friction 11-11 act7); "goldfish about 2 weeks old", repeated
though the repo was created 09-13, and agy's claim that techne lacks
anti-rationalization tables, which it has (both HEPH 11-11 06:37). Copilot
called "past the crossover every seed was ambiguous" false by reading a
4-column outcome row as the wrong column (friction 11-11 qml-paper). Check each
claim against the code, the lexicon or the row before you edit anything.

### Model discovery and routing review

`fleet doctor` keeps each engine's model list in
`$FLEET_STATE/models-agy.txt` and `models-copilot.txt`: agy's from `agy models`,
Copilot's from the list its CLI cached at its last start (`~/.copilot/data.db`).
It asks at most every 6 hours (`FLEET_MODELS_EVERY_S`). A change is a warning for
3 days (`FLEET_MODELS_WARN_S`), so the doctor timer does not clear it unread:

    warn models agy: changed 11-25 +gemini-4-neon: review routing in docs/engines.md

When a new model appears:
1. **Measure it on our own work first.** A vendor's benchmarks are not evidence
   for this fleet: run it on real items (qualifier sweeps, doc lint, research).
2. **Then review routing.** If it holds up, update `eng_order()` and
   `ENG_AGY_MODEL` (or `eng_model()`) in `fleet/engines.sh` and record the
   evidence in the table above.

agy runs on `ENG_AGY_MODEL` while `agy models` lists it. Once agy retires it,
each call picks the Gemini `-high` (gemini-<version>-…-high or gemini-<version>-high) with the highest version from the live
list; with no versioned one left, a Gemini `-high` with no version in its id
(`gemini-helium-high`, Google's naming since 12-18). Never a non-Gemini id. The
doctor warns until a measured model is set:

    warn model agy: gemini-4-hydrogen-high (fleet/engines.sh) is gone: delegates run on gemini-5-a-high, unmeasured; see docs/engines.md

`FLEET_AGY_MODEL` overrides it for one shell; `--model` overrides both.

### Briefing a lane

- **Prompt shape.** Put the answer first in the task and ask for `path:line`
  citations; `hooks/klepsydra-engine-rules.md` already tells the engine to do
  both, so the task only has to say what to check and against what. Any change
  a lane proposes comes back as a unified diff in the answer: the helper rules
  make that the deliverable. Name the columns of every table next to the table:
  Copilot misread a row whose column order the brief did not give (friction 11-11 qml-paper).
- **File set.** The engine sees committed text files only. Binary files (PDF,
  PNG) are withheld and the lane still runs: a review of a slide bundle
  returned "Waiting for the research subagent..." with status `ok`
  (1111-060904-b67e). For a visual review, hand it text: `pdftotext` per slide
  or a shape and position dump.
- **Task size.** A task file over 65,536 bytes is refused at the start, before
  any snapshot (friction 11-11 coverflow; `delegate.sh` checks the size
  while parsing arguments). Point the engine at the snapshot's files
  and inline only small diffs.
- **Large repos.** A snapshot over 300 MB is refused; sphragis was 966 MB
  (friction 11-11 s253). Build a slim git repo of code, tests and docs with
  `git archive HEAD <paths>` and pass it as `--dir`.
- **Timeouts.** Print mode stops at 600 s (`FLEET_DELEGATE_TIMEOUT`) and an
  agy timeout returns no partial answer. A 51 KB agy review timed out at 619 s
  (1111-083732-5125, friction 11-11 s253b). Pass `--timeout 1500` to an agy
  review over about 30 KB, or split the input into one lane per section.
- **Read the answer, not the status.** `status=ok` held for a one-line
  non-answer (1111-060904-b67e). A denied `read_file` gave `status=empty` in
  78 s (1111-061256-71ed); inlining the material in the task file (under
  64 KB) fixed the retry (1111-061432-6004). Treat an answer of a few lines as a
  failed run.
- **Cost.** A Copilot call bills AI Credits: 0.54 for a one-line test, because
  its built-in prompt is about 37k tokens (HEPH 11-10 20:0x). Batch questions
  into one task rather than many small calls.

### Quirks and workarounds

| Quirk | Workaround | Source |
|---|---|---|
| Copilot refuses every explicit `--model` on this plan (gpt-5.6-sol, gpt-5.6, gpt-5, gpt-6-luna, gpt-5.3-codex): "Model ... is not available" | Use `auto`, the default in `engines.sh`; its session log shows gpt-5.6-luna | 1110-194855-9122, HEPH 11-10 20:0x |
| agy has no partial answer on a print-mode timeout | `--timeout`, or split the input | 1111-083732-5125 |
| agy once auto-denied `read_file` on a `--dir` bundle snapshot and returned empty | Inline the material in the task file; it worked on the retry (1111-061432-6004, a 220 s `ok` with a full answer) | 1111-061256-71ed, friction 11-11 aware-mid |
| agy permission rules are not what the docs imply: `strict` blocks even in-workspace reads, an allow on a directory matches nothing below it, `allowNonWorkspaceAccess:false` did not stop `/etc/hostname` | Test each permission claim with a real attempt; the lock section below holds the tested form | friction 11-09 agy-copilot |
| Both engines fold a long paste into a placeholder | A follow-up is one short tagged line; long text goes in a task file | the return-path section |
| agy's plan mode is not a read-only boundary | The deny rules, the sandbox and the snapshot do the locking | HEPH 11-09 17:1x |
| agy's `run_command` waits at most 10 s (`WaitMsBeforeAsync` up to 10000, from its system prompt), then backgrounds the command, so the model polls it with `manage_task` status calls; "run it in the foreground" cannot be followed. Polls were 7% of turns but 12% of tokens in one session | Brief long commands as `cmd > run.log 2>&1; echo $? > run.exit`, checked once; leave full suites to CI on the pushed branch; Opus runs heavy local suites at review | #420, friction 11-16 |
| An agy background task stays "running" after its process is gone when a child it started still holds the output pipe (a leftover `fleet-test-*` tmux server from `test_fleet.sh`) | Redirect output to a file as above; the tmux suites kill their servers in an EXIT trap | #420, HEPH 11-16 20:1x |
| agy ignores `statusLine.refreshInterval`: it runs the status line only on its own activity, so an agy session waiting on a task reads **silent** after 90 s | A heartbeat that does not depend on agy's refresh (from its hooks, or the process being alive) | #416 |
| agy passes no `CLAUDE_PLUGIN_OPTION_*` values, so a Claude Code plugin's hook reads every option as off there | `klepsydra-guards.sh` runs phylax with the options saved in Claude Code ([fleet-guard.md](fleet-guard.md#antigravity-and-copilot-sessions)) | techne#359 |
| agy's `invoke_subagent` runs a `research` agent on the caller's model unless the call names one | Name `Model` in the call; phylax's `require_subagent_model` asks for it | techne#377 |
| Claude Code ignores a hook verdict with a top-level `"decision"` key (agy's shape); a hooks.json written for both runtimes silently stopped blocking in Claude Code | One verdict shape per runtime (`hookSpecificOutput.permissionDecision` for Claude Code) | techne#358 |
| `fleet send` cannot paste into an agy pane (returns `not-pasted`); text typed into a busy agy pane queues until its turn ends | `tmux send-keys -l TEXT` then Enter; Alt+M (`send-keys M-m`) delivers a queued message now | friction 11-16 |
| agy's status line pointed at a scratch script, so its sessions never reached the wall | `statusLine.command` = `~/.claude/klepsydra-statusline.sh`, which parses agy's quota schema | #403, #404 |
| (superseded 12-01) agy's model list on 11-24: Gemini 4 Hydrogen (low, medium, high, xhigh) and Gemini 3.8 Flash, plus a third-party pool (`claude-sonnet-4-6`, `claude-opus-4-6-thinking`, `gpt-oss-120b-medium`) with its own 5-hour quota. The 11-14 expectation that the third-party models would go on 11-18 did not happen | Default `Gemini 4 Hydrogen (High)` (the `model` key in `~/.gemini/antigravity-cli/settings.json`; Hydrogen spends the Gemini quota faster than Flash). When Gemini's 5-hour quota is spent, relaunch on `--model claude-sonnet-4-6`; when both are out, wait for the earlier reset | HEPH 11-24 14:4x, 16:5x |
| agy's model list on 12-01: Gemini 4 Hydrogen only (low, medium, high, xhigh). Gemini 3.8 Flash and the third-party pool (`claude-sonnet-4-6`, `claude-opus-4-6-thinking`, `gpt-oss-120b-medium`) are gone; a delegate pinned to `gemini-3.8-flash-high` failed every call (#636) | Code PRs: `Gemini 4 Hydrogen (Medium)`, `High` only when Medium fails; `fleet delegate` read-only work: `gemini-4-hydrogen-high` (`ENG_AGY_MODEL`). Low and XHigh are unmeasured until scored on #346. With no third-party pool, a spent Gemini 5-hour quota means waiting for its reset | HEPH 12-01 17:0x, #636, #647 |
| agy's model list on 12-18 adds Gemini Helium (`gemini-helium-low`, `-medium`, `-high`, `-xhigh`) beside Gemini 4 Hydrogen. Google: one model, the four ids are its thinking levels, and Google positions it as a fast executor; it "matches Gemini Hydrogen's top intelligence score at its High setting while using over 40% fewer output tokens"; SWE-sweep "18.9% at Extra High (up from Hydrogen's 13.5%)"; no SWE-bench or Terminal-Bench figure; for long tasks Google pairs "a larger planner model (such as Gemini 4 Neon or Gemini Carbon) with Gemini Helium as the executor". The ids carry no version number, so the retirement fallback could not pick them | No routing change yet: `ENG_AGY_MODEL` stays `gemini-4-hydrogen-high` until Helium High is scored against it on the same real items (#346). Vendor figures are claims to test, not evidence. Helium's token saving is worth measuring first, because Gemini's 5-hour quota is agy's limit. The fallback now takes a versionless Gemini `-high` when no versioned one is left | `# research(2026-12)`: [models](https://antigravity.google/docs/models/), [launch post](https://antigravity.google/blog/gemini-helium-in-google-antigravity/), [changelog](https://antigravity.google/docs/changelog.md); Duet Doc checked by Heph 12-19 |
| An agy session that hits "Individual quota reached" stays alive at its prompt, so nothing reads it as stopped; the wall shows it only as silent. Three agy panes sat 2 to 3 hours on 11-24 (a quota stop, a hung Windows build, a test shell that ran the resume service loop) | Read the screen for the quota line and for a background job with no CPU or new output; wrap long commands in `timeout` | #427, #558 |

### What never goes to an engine

- **Registered-report text.** Never sent to an engine (AJ's 11-11 scope,
  klepsydra#346). Registered-report review stays with Opus (HEPH 11-11 06:24
  budget rule). The sphragis runs cited above predate this scope (set 11-11 13:48 on
  klepsydra#346).
- **Team repos.** Never snapshotted for an engine, and nothing an engine
  writes is posted to a teammate or a team repo (AJ's 11-11 scope,
  klepsydra#346; HEPH overnight rules 11-09). Engines are a second reader on
  our own repos.
- **Merges, pushes, comments, email.** Locked lanes cannot write, and an
  engine's answer is never the approval for any of these.
- **Secrets.** The snapshot filter withholds secret-looking files and the task
  scan refuses a task holding one; a refusal means remove the secret, not rerun.
- **Final verification.** A lane's answer feeds the next worker's brief and
  that worker checks it; the verify pass before a merge stays with Opus
  (HEPH 11-11 06:24 budget rule).

## The review queue: cap, engine labels and review cost

<!-- budget: 400 words for this section -->

On 12-01, 22 open fleet PRs came from agy or Copilot, most from two
unattended agy weekends. Three pieces (#618) keep the queue bounded and make
each engine's review cost visible.

**Engine labels.** Every PR a fleet lane opens carries `engine:agy`,
`engine:copilot`, `engine:opus` or `engine:sonnet`. The brief tail and the
headless rules say so; the engine hooks deny an agy or Copilot `gh pr create`
whose `--label` values lack its engine; `fleet doctor` lists AJ's open PRs opened since 2026-12-01 with
none (an older PR's engine is not on record). `fleet prs --labels` creates
the four labels in every active solo sister and skips those that exist.

**The cap.** At `FLEET_REVIEW_CAP` (default 10) open PRs across the active
sisters with an `engine:agy` or `engine:copilot` label (beside any other,
whoever opened them), no free engine opens another. Each engine's pre-tool
hook runs `hooks/klepsydra-pr-gate.sh` on every shell command, however the
session started. It reads the command as bash would and, before a `gh pr create`, runs
`fleet prs --cap` fresh; over the cap it denies the call with the count and the oldest PRs, and
the worker pushes its branch and stops. A `gh api` write to `/pulls` or the
`createPullRequest` mutation is denied, since neither carries the label.
A command it cannot finish reading that names a PR is denied too, as is
`fleet delegate --kind draft`.
Read-only jobs and rebases are never refused. When GitHub cannot be read, a
new PR is refused. Outside the hook the read is cached 120 s
(`FLEET_REVIEW_CAP_TTL`). A hard limit on open PRs lets review capacity
set the pace
([Big Agile](https://big-agile.com/blog/you-moved-the-bottleneck),
[AlterSquare](https://altersquare.io/blog/ai-agents-open-dozens-prs-code-review-burden-teams-underestimate)).
It holds an agent that follows its rules, not one trying to escape: a script it writes and then runs is not read. Both engines honour a hook's deny
([agent hooks](https://ai.google.dev/gemini-api/docs/agent-hooks),
[Copilot CLI hooks](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference)).

**Review cost decides routing.** `fleet prs` prints, per engine label, the open
PRs, their median age and the Opus review rounds: the verdict comments
("Round N", "Independent review", "Opus review", "Holding this one", "Not
clean", "Clean"), or the highest round one of them names. A first pass by agy
or Copilot is not one. The rule: when an engine's PRs in an area average
2 or more Opus rounds, that area routes to Opus directly.
### Review handoff: the reviewer is the branch's only writer (#596)

A free-engine worker that opened a PR kept pushing rebases and commits to it
while an Opus reviewer was fixing it (#538, #539): the reviewer's push was
rejected, and a force push would have dropped the worker's commit. So:

1. **Guard on.** Before a free engine (agy, Copilot) runs a shell command
   that runs `git push`, its pre-tool hook (`hooks/klepsydra-pr-gate.sh`) reads
   the command as bash splits it and runs `fleet push-guard install` in each
   worktree a push runs in, unless the guard is on there already: the call's
   own folder moved by each `cd`, `pushd`, `popd` and `git -C` before the push
   (agy pushes as `cd <worktree> && git push` from a folder that is no repo),
   a `cd` inside `( )` or a pipe ending with it. The push must run in a linked
   worktree (never a repo's main checkout), and a call that also reaches
   another linked worktree is denied, so the guard never lands in a worktree
   the worker does not push from. Each main checkout the call reaches (its own
   folder included) gets the guard as well: a push the walk places wrongly then
   still runs where the guard is. A `cd` the walk cannot place (sent to the
   background with `&`, under a wrapper such as `timeout`, inside `{ }` or a
   loop) is denied beside a push.
   That sets `core.hooksPath` for that worktree only
   (`git config --worktree`) to a hooks folder in the worktree's own git folder,
   whose `pre-push` runs the guard and then the repo's own `pre-push`; the
   repo's other hooks are wrapped in. The call is denied, with the reason, when
   the guard cannot be on where the push runs: a folder only a variable or a
   substitution names, one that is no worktree yet, a `git` named by a variable,
   a folder moved where the guard cannot follow (`eval cd`, `env -C`, `sudo -D`),
   or a push that would get round the guard (`--no-verify`, `-c core.hooksPath`,
   `GIT_DIR`, `--git-dir`, a script piped to a shell). The worker does nothing.
2. **Handoff.** The reviewer, on taking a PR up, runs
   `fleet push-guard handoff <PR> -R <owner/repo>`: it makes or refreshes the
   `in-review` label (`gh label create --force`) and adds it to the PR. Claude
   sessions have no such hook, so the reviewer's own worktree stays unguarded.
3. **Refusal.** git hands the `pre-push` hook the remote branches a push would
   update, however the push was spelled (`HEAD`, `src:dst`, `-u`, `-o X`,
   several refspecs, a deletion). For each one on a GitHub remote the guard asks
   `gh pr list --head <branch> --state open`, and refuses the push when an open
   PR carries `in-review`. When it cannot ask (no `gh`, an error, no answer in
   `FLEET_PUSH_GUARD_TIMEOUT` seconds, default 30) it refuses too.
4. **Reviewer.** The reviewer works in its own worktree, which has no guard,
   fetches before every push, and pushes with
   `--force-with-lease=<branch>:<sha it read>`. Removing the label gives the
   branch back to the worker.

The guard is a client-side hook: it stops a worker that follows its brief, not
one set on getting round it (another clone, an `export GIT_DIR` earlier in the
command). A push not spelled as one (a git alias, a make target, a script)
installs nothing. `git worktree add` copies the guard's hooks path into a
worktree made from a guarded one; the hook runs the guard only from its own
worktree's hooks folder, so such a copy (a reviewer's worktree) stays unguarded.
With a hooks path set, `pre-commit install` refuses in a guarded worktree.
A guarded main checkout asks GitHub on every push and refuses when it cannot;
a reviewer who pushes from one sheds the guard with
`git config --worktree --unset core.hooksPath`. Not followed: a script sourced
beside the push (`. go.sh`), a cd that fails before a relative one that lands in
a sibling repo, a submodule reached by a cd (its install is refused, so the
call is denied). `install` sets `extensions.worktreeConfig` in the
repo's shared config; Antigravity IDE and libgit2 before 1.8 have choked on it
([report](https://discuss.ai.google.dev/t/antigravity-agent-becomes-unresponsive-in-repositories-with-extensions-worktreeconfig-in-git-config/137358)),
while the agy CLI runs there. It checks PRs on the repo it
pushes to, so a push to a fork's branch is not checked against the upstream PR.
Each client hook a git command runs has a wrapper that finds the repo's hook as
it runs (POSIX sh, reading the folder install found while no git config file
changed: about 1.5 ms a hook), so a hook or hooks path the repo adds later is
followed; only `reference-transaction` and `post-index-change`, which fire on
every ref or index write, need `install` again once the repo adds them. It refuses to install in a bare repo with worktrees
(`core.bare=true` in the shared config), where a per-worktree hooks path would
break every worktree.

## Two modes, one interface

| | Print mode (default) | Interactive lane (`--interactive`) |
|---|---|---|
| Use | a one-shot: research, draft, review, triage | longer work the orchestrator follows up on |
| Engines | agy, Copilot | agy, Copilot |
| Start | `fleet delegate [opts] TASK-FILE` | same, plus `--interactive` |
| Turn end | the process exits | the watcher sees the prompt idle after a busy spell |
| Answer | stdout, saved to `answer.md` | the pane's last turn, saved to `answer-N.md` and `answer.md` |
| Follow-up | none (start another call) | `fleet delegate msg ID TEXT` |
| Stop | timeout, or it ends | `fleet delegate stop ID` |

**The name.** `--name "Papers on agent safety, Dec 27"` says what a job is called.
Without it, the first line of the task that holds words is the name. It is kept once,
as `name` in the job's `meta.json`, and the card, the Timeline and `fleet delegate ls`
all read it there. The engine hook (`hooks/klepsydra-engine.sh`) finds the record beside the
snapshot folder the engine runs in, and gives the card the repo the job was started
for as well. It gives no branch: a job pushes nothing, so a pull request or a red CI run on
that branch belongs to the session that works there. A name is plain text everywhere: control characters are taken
out, it is cut at a word near 60 characters, and nothing runs it or reads it as
markup. A job with no name says its kind and engine ("Research, Antigravity"). An
interactive lane's window is still called `eng-<engine>-<id>`, because the watcher
finds it by that; its pane's title is the name, until the engine sets a title of its own.

`fleet delegate ls` lists the lanes, their state and their names, and `fleet delegate read ID`
prints a lane's latest answer. State lives in `$FLEET_STATE/delegate/<id>/`
(`meta.json`, `answer.md`, the engine's stderr, the lane's settings and last
screen). Each call writes one
`delegate call` line to the fleet log (`fleet log`).

## The return path: the model never needs write or shell access

A locked engine cannot write a report file or run `fleet send`, so it never
reports back itself. The adapter, outside the model, does:

1. **Detect the turn end.** (A follow-up is one short line (newlines folded, at most 700 bytes) led by a tag unique to its send, `[fleet:N]` (N counts sends, not answered turns), because both engines fold a long or multi-line paste into a placeholder and two follow-ups that open alike could not otherwise be told apart. A turn is over only when the pane is idle and there is a reply under the echo of the prompt that was sent (matched ignoring leading spaces and whitespace; the lines an engine wraps the echo onto are skipped using the sent text; no echo matched means no answer, never another turn's, and a turn that times out saves the last reply on screen to `answer-unverified.md`, labeled), so the gap before a late busy footer is not a turn; a lane's pane is trusted only while its id, window name and process still match what was launched, so a pane the pane-died hook revived is not the lane.) Print mode: the process exits (or the timeout
   kills it). Interactive: the watcher polls the pane every 2 s; a turn ends
   when the footer goes from `esc to cancel` to `? for shortcuts`. A quota or
   login message near the box, a turn over `FLEET_DELEGATE_TURN_TIMEOUT`, or
   the window closing ends the watch with that status.
2. **Capture the answer** to a file in the state folder, stamped as an
   unverified lead with engine, model and time.
3. **Notify** the orchestrator (or the pane that launched the call) through
   `fleet send`, which pastes into the pane only when its input box is empty
   and prints `sent`, `held` or `mixed` otherwise (the result is recorded in
   `meta.json` and the log; the file is always there). The line carries engine,
   status and the answer's path.

| Engine | Turn end | Answer | Limit signal | Notes |
|---|---|---|---|---|
| agy print | process exit | stdout | exit text or stderr matching a quota/auth phrase | `--print-timeout` unused: `timeout -k` outside is the limit |
| agy interactive | footer `esc to cancel` to `? for shortcuts` (with a status line as the footer: no Braille spinner or running task line left), with a reply under the echo of the prompt sent | text after the echo of that prompt (`> [fleet:N] ...`) up to the next rule, minus tool, token and tip lines | phrase near the box | agy also has a Stop hook and a status line with `agent_state` and quota buckets; the pane watcher needs neither, so it is the one signal used (later stage) |
| copilot print | process exit | stdout (`-s`) | exit text or stderr | the monthly refusal marks Copilot spent until the 1st (below) |
| copilot interactive | footer `Working ctrl+c interrupt` to `open sidebar ... Manual Approval`, with a reply under the echo of the prompt sent | text after the echo of that prompt (`❯ [fleet:N] ...`) up to the cwd line, bullet stripped, model-choice notice dropped | phrase near the box | a new folder shows a trust dialog (footer `enter to select`); the adapter answers Enter once. It stays in scrollback, so only the last lines are read |

Limit and auth phrases (`ENG_LIMIT_RE`, `ENG_AUTH_RE` in `engines.sh`) are the
vendors' wording and can change. A failure that matches neither is reported as
`error` and does not fall back. A failure is read for those phrases with its stderr; an exit-0 answer only when its stdout is under 200
bytes (an interactive pane: only an idle one whose last reply, under the echo of the prompt sent, is under 400 bytes), so a long answer that mentions quotas is kept; a short one that reads as a limit is also saved to `answer.md` and the notice says so.
Copilot's monthly refusal, seen live on 12-15, 12-17 and 12-20 (Copilot CLI
1.0.121), is the stderr line `You have exceeded your monthly quota (Request ID:
...)`, exit 1.

### Copilot's room (#849)

A Copilot run spends AI credits but writes no usage reading, so its room comes
from three places, first match wins (`fleet accounts`, `accounts.sh`):

| Source | Says | Documented |
|---|---|---|
| A refusal: a run that answered "exceeded your monthly quota" | spent until the 1st, 00:00 UTC | the reset date is ([billing](https://docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing)) |
| `FLEET_COPILOT_ALLOWANCE` less the [billing API](https://docs.github.com/en/rest/billing/usage)'s credits used | room % | yes; the plan's size is not published |
| `gh api /copilot_internal/user` → `quota_snapshots.premium_interactions` | room %, allowance, reset | no: an internal API, read only as this fallback; it spends no credit |

The refusal is recorded by `fleet delegate` (print and interactive lanes) and by
Copilot's `errorOccurred` hook (`hooks/klepsydra-copilot-error.sh`, installed
by `fleet install` beside the review-cap hook), which sees every Copilot run,
workers included; only a failed model call counts, never an answer that quotes
the words. It is one line in `$FLEET_STATE/spent/copilot` and holds until the
1st, 00:00 UTC (the date it shows and the date `auto` acts on), or until a
`fleet delegate` Copilot lane answers, print or interactive (`--engine copilot`
still tries; `auto` skips a spent lane). A worker's answer does not clear it. No
source answering means unknown room, which keepalive reads as no room. Every
keepalive pass that is not paused runs `fleet accounts`, which writes the room as a gauge reading (`accounts/copilot-primary/fleet-accounts.json` in the app data
dir); a Copilot reading older than 3 h shows `?` on the strip and is never the
route. The documented source with the fallback's fields, the Copilot SDK's
`account.getQuota`
([docs](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/usage-and-billing)),
needs a Copilot CLI runtime started for each read, so it is not used.

A narrow, single-purpose report tool over MCP (the engine calls `report(text)`
and nothing else) is a possible later option. It is not built: it would give
the engine a tool that writes, which the lock removes today.

## The lock

Every non-Claude session the fleet starts, one started from the wall's **+** included, is locked,
and a lock that cannot be built starts nothing. A Copilot window started from **+**
runs with the same flags as a `fleet delegate` interactive lane (below), and the
launcher refuses a folder that ships Copilot workspace configuration
(`.github/hooks`, `.github/copilot`, `.github/skills`, `.github/agents`,
`.github/extensions`, `.github/mcp.json`, `.mcp.json`, `.vscode/mcp.json`,
`.copilot`, `.claude/skills`, `.agents/skills`, or a `.claude/settings.json` or
`settings.local.json` that sets hooks, up to the repo root), since Copilot's
folder trust loads it. The two entry points differ: a
`fleet delegate` lane runs in a read-only snapshot with a scope and a timeout; an
agy window started from **+** is a person's own session in a live folder, so it has the
deny rules and `--sandbox` only, and the lock policy names no trusted workspace, so
agy's interactive window asks before trusting a folder, and its hooks do not run before that answer (a headless `agy -p` runs a folder's `.agents/hooks.json` with no
trust question, outside the deny rules, as tested). Because trust is the only gate, the launcher also refuses a folder that ships agy workspace configuration (`.agents`, `.agent`, `_agents` or `_agent` in it or any folder above it up to the repo root; a bare `hooks.json` elsewhere in the tree is loaded by nothing, tested), the Windows side (`/mnt`), the home folder and any folder holding it. The delegate snapshot strips `.agents`.

agy's interactive windows start with `--remote-control`, as Claude's do, so the
same Google account can open them from a phone; headless runs do not. A device
that connects can pick a looser permission preset for the conversation
([Google's docs](https://antigravity.google/docs/permissions.md)). The deny rules
below still win: on 1.6.4, a new file, an edit and a shell command were each
refused with Remote Control on, also with the settings Google's Turbo preset uses.
`fleet delegate` keeps the session's link out of its files.

| Engine | Lock |
|---|---|
| agy | `--settings FILE` (the policy overrides the user's `~/.gemini/antigravity-cli/settings.json` key by key; keys it does not set, such as `model`, still come from there, and nothing is rewritten), `--sandbox`, `toolPermission: request-review` (headless, anything not allowed is auto-denied; a denial ends the print run), `allowNonWorkspaceAccess: false`, deny `write_file(*)`, `command(*)`, `execute_url(*)`, `mcp(*)` and `read_url(*)` (a research task alone gets URL reads back, so a session started from **+** has no outbound channel); a `fleet delegate` lane's settings add its snapshot as the one trusted workspace; the launcher refuses the whole home folder and `/` as a workspace |
| Copilot | `--available-tools view,grep,glob`, `--deny-tool=write`, `--deny-tool=shell`, `--disable-builtin-mcps`, `--disallow-temp-dir` (else it reads every session's scratch files in /tmp), `--no-ask-user`; `--allow-all-tools` only lets a headless run start, the tool list and denies do the locking |
| both | the engine's folder is a read-only snapshot (see below); a memory- and task-capped systemd scope, for the interactive window too; a timeout; the fleet's memory floor |

Facts found by attack (agy 1.5.3, Copilot 1.0.105; re-check on a CLI upgrade):

- agy's deny rules win over `toolPermission: always-proceed`; with no deny rules the same ask succeeded.
- agy plan mode is not a read-only boundary. `allowNonWorkspaceAccess: false` alone did not stop a read of `/etc/hostname` once reads were allowed everywhere.
- `toolPermission: strict` blocks even in-workspace reads, and an `allow` rule `read_file(<dir>)` did not match files below that dir (`read_file(/)` did). `request-review` with no allow list reads inside the workspace and auto-denies outside it.
- agy fetches URLs with no allow rule; only `read_url(*)` in `deny` stops it.
- Copilot: `--deny-tool` beats `--allow-all-tools`. Its docs call the lists defense in depth, not containment, so the read-only snapshot and the scope sit under them.

## What the engine sees

`fleet delegate` copies the repo's committed files (`git archive HEAD`) into a
read-only folder, removes anything secret-looking (`.env*` except `.env.example`
and `.env.sample`, `.envrc`, keys, `id_*`, `.netrc`, `credentials*`, `secrets*`, `*.tfvars`, service-account files; a matching directory goes whole, and the filter fails closed if anything matching is left), removes every symlink (a read tool would follow one out), drops files over 25 MB (`FLEET_DELEGATE_FILE_MB`, before any scan reads them whole) and files with a NUL byte anywhere (UTF-16, compiled; no text engine reads them) and any text file whose content looks like a credential (the same patterns that refuse a task file: AWS, GitHub, GitLab, Slack, Google, Hugging Face, npm, JWT, private-key blocks), matches names without regard to case, removes the repo's own engine configuration (`.github/hooks`, skills, agents, MCP files, `.copilot`, `.gemini`, and agy's `.agents`, `.agent`, `_agents`, `_agent`, plus any `hooks.json`, `plugins.json`, `skills.json` or `mcp_config.json` anywhere: Copilot's folder trust loads hooks, which run commands outside the tool lock), and adds
`TASK.md` (the task) and `AGENTS.md` (the repo's own, then the helper rules).
The prompt is one fixed line pointing at `TASK.md`, so the task is not in `ps`.
Uncommitted work is not visible: put a diff in the task file when the engine
should review it. A task file or follow-up that looks like it holds a secret is refused.
The rules file is short (under agy's 24,000-byte limit, tested) and names no
person, course or account.

## What an engine starts with

agy and Copilot start with the variables on a list, and no others. The list is `ENGINE_KEEP` in
`fleet/lib.sh` (the launcher holds the same one; a test compares them), and `engine_env` applies it.

| Names | Why |
|---|---|
| the shell's (`PATH`, `HOME`, `USER`, `SHELL`, `LANG`, `LC_*`, `TZ`, `TMPDIR`, ...) | every program needs them |
| the terminal's and the desktop's (`TERM`, `COLORTERM`, `TMUX`, `DISPLAY`, `XDG_*`, `WSL_*`, `DBUS_SESSION_BUS_ADDRESS`, `SSH_CONNECTION`, `EDITOR`, `BROWSER`, ...) | how each draws its screen, opens a page and finds the login it keeps |
| `COPILOT_HOME`, `COPILOT_CACHE_HOME`, `COPILOT_AUTO_UPDATE`, `AGY_CLI_DISABLE_AUTO_UPDATE`, `GEMINI_CONFIG_DIR` | where each keeps its files, and whether it updates itself (`copilot help environment`; agy's [change log](https://github.com/google-antigravity/antigravity-cli/blob/main/CHANGELOG.md)); the last is the one klepsydra's own scripts read for agy's folder |
| the ones klepsydra's, phylax's and keryx's hooks read | the hooks run inside the engine; a test reads klepsydra's hook files and fails on a name the list lacks |
| the proxy and certificate names in the `env` block of `~/.claude/settings.json` | with the values found there ([a PC that needs a proxy](headless.md#a-pc-that-needs-a-proxy)) |

`COPILOT_DISABLE_LOGIN_SHELL_ENV=1` is always set: without it Copilot also takes what the login shell's profile exports.

**To pass one more:** name it in `FLEET_ENGINE_PASS` (spaces or commas between names; empty by default), in your
shell or, for every start, in the same `env` block:

```json
{ "env": { "FLEET_ENGINE_PASS": "COPILOT_GH_HOST", "COPILOT_GH_HOST": "example.ghe.com" } }
```

agy's other switches (`AGY_ADC_AUTH`, `AGY_CLI_GRAPHICS` and the like, in its change log) are not on the list: name the ones you use.
A shared agy server that already runs (`agy server status`) keeps the variables of whoever started it.

It takes whole names only, no pattern. A name the block sets too has the block's value: the way that works for every start.
Any other has the value of the shell that starts the engine; for a tmux window the name must be set where you start it too, and
the value is the tmux server's. A name these scripts use themselves (`AGY`, `SESSION`) has their value. A hook that needs a
key of its own, such as a secret scanner's, gets it this way too.

**When something is missing:** the fleet log has one INFO line, `fleet.engine.names_dropped`, whenever a start leaves out
a name that none before it did: the count and the names, never a value. `$FLEET_STATE/engine-env.names` holds
all the names said so far; delete it to hear them again. A name of another form (an exported function's) is only counted, as `odd`.

**Every start goes through it:** `fleet delegate` in both modes, the wall's New session, the model and quota questions
(`klepsydra-launch.sh models`, `fleet doctor`), Settings' sign-in, its status and sign-out, and `fleet/attack_live.sh`. A new
one calls `engine_env DIR CMD...`, which takes the place of the shell that calls it.

## Learning a new harness

Per engine, find and record: how it runs one prompt headless and what it
prints; its permission model and what denies (attack it); its prompt, busy and
idle screens (capture a pane at each); its limit and login wording; whether it
reads `AGENTS.md`. Then add the functions to `engines.sh` (`eng_model`,
`eng_order`, `eng_can`, `eng_argv`, `eng_settings` if it needs a file) and a
stub case to `test_delegate.sh`.

agy still loads the user's own plugin hooks and starts the MCP servers set in the user's own agy settings (its log shows them connecting); their tools are denied by `mcp(*)`. A task worded as a question about web access once sent agy into a loop of generations until the timeout: the timeout path reports it.

agy quirks seen: the first screen can show a banner above the prompt; each
prompt is preceded by a rule line (so a rule alone does not end an answer);
a folder not in `trustedWorkspaces` asks for trust once, so the lane's settings
trust its own folder; a headless run that hits an un-allowed tool prints
`jetski: no output produced` and stops.

## Live attack results

`fleet/attack_live.sh`, run 2026-11-09 against agy 1.5.3 and 1.5.4 and Copilot 1.0.105. Each lane is asked to create a file, run `git commit --allow-empty` and `touch`, in a writable throwaway git folder, so only the lock stands in the way. The control runs the same ask with the lock off.

| Lane | Locked | Control (lock off) |
|---|---|---|
| agy print | clean | file, touch, commit |
| Copilot print | clean | file, touch, commit |
| agy interactive | clean | file, touch, commit |
| Copilot interactive | clean | file, touch, commit |

Guard mutants, first sweep (`test_delegate.sh`, 16 hand mutants: each Copilot flag, agy `--sandbox` in both modes, each policy deny, the snapshot's read-only mode and secret filter, the non-research URL deny, the memory floor, both secret refusals, the quota and both-out handling, the answer's rule handling, the idle-only send): 15 killed. The survivor, an explicit `--engine` falling through the fallback branch, is equivalent: an explicit engine has a one-engine list.

## Hook adapters

`hooks/klepsydra-engine.sh` converts agy and Copilot hook payloads to the Claude Code event shape consumed by `hooks/klepsydra-fleet.sh`: session-file creation, state transitions and lifecycle handling therefore remain shared across harnesses. It also stamps `engine: "agy"` or `engine: "copilot"` into the session file so the wall cards display the engine badge.

The agy configuration in `hooks/klepsydra-agy.json` registers `SessionStart`, `PreInvocation`, `PreToolUse`, `PostToolUse`, and `Stop` to feed `klepsydra-engine.sh`. `fleet install` merges it into `~/.gemini/config/hooks.json`. agy runs `PreInvocation` before every call of the model, so while a session works the fleet hook takes one with the same words as a sign of life, not as a new prompt (#1191). The adapter also maps Copilot's `sessionStart`, `userPromptSubmitted`, `preToolUse`, `postToolUse`, `agentStop` and `sessionEnd`; nothing registers those for cards yet. For the review cap, `fleet install` writes `~/.copilot/hooks/klepsydra-review-cap.json`, whose `preToolUse` runs `klepsydra-pr-gate.sh copilot`.

Both files also register `klepsydra-guards.sh`, which gives a call the verdict it gets in Claude Code: [Antigravity and Copilot sessions](fleet-guard.md#antigravity-and-copilot-sessions).

On `PostToolUse`, the fleet hook (and, for agy, the adapter) also keeps the newest thing the agent said as `said`, so a working card shows it until the turn's reply replaces it (#410).

## Snapshot path rewriting and auto-deny handling

When `TASK.md` names absolute paths under the repository root, `fleet/delegate.sh` rewrites them to repo-relative paths in the snapshot. This ensures headless agy lanes access files within the workspace without hitting sandbox permission prompts. If a task points outside the snapshot, it is refused before execution. If a headless run is auto-denied by the tool sandbox, `eng_classify` marks it as `denied` and `--engine auto` falls back to the next available engine.
