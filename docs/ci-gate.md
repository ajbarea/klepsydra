# The push gate (#739)

Red CI runs used to repeat: the same lint, test or shellcheck failure pushed, fixed and pushed
again, by Claude, agy and Copilot alike. The gate stops that at the git layer, where every
engine passes: no branch push leaves the machine unless `make pre-push` passed on the exact
tree being pushed. That run is the fast tier, a few minutes plus any wait for a heavy slot; CI's required checks run everything,
and nobody merges past them, admins included (#906).

| Piece | What it does |
|---|---|
| `make pre-push` | Runs the fast tier of the CI checks the change reaches (`ci-gate.toml`), four at once inside one heavy slot (a second gate waits while the processors are busy), then stamps the worktree's tree hash and names what it left to CI |
| `make pre-push FULL=1` | Runs every check the change reaches as CI does, but for what may run only there (`full = false`), one at a time (about two hours when it reaches the fleet) |
| main's branch protection | Merges only on green required checks, for admins too |
| pre-push hook | Refuses a push whose tree has no passing stamp, and a push that would cancel a CI run still in progress |
| `ci_gate.py parity` | Fails when a CI step has no counterpart in `ci-gate.toml` (a CI step and the gate's first act) |
| `fleet ci-gate doctor` | Lists worktrees whose pushes would skip the gate |
| `fleet ci-stats DAYS` | Red runs per merged PR and the cancelled share, per repo |

## Using it

Run `make pre-push`, commit what it measured, push. A refusal names the failing check and the
command to rerun it. A check passed on the same files is not run again (most read the whole
tree, so most edits rerun them; a new version of a tool the check names in `requires`, or of
bash, git or python3, reruns it), and a run stopped by
a time limit resumes where it stopped (fleet shards included). To test what you changed before CI
does, run its own suite (`make test-fleet FLEET_SHARD=close`), not the full tier. `fleet heavy python3 -I fleet/ci_gate.py run --no-cache` reruns the whole fast tier, and
`python3 -I fleet/ci_gate.py run --full --no-cache` every check but those with `full = false` (its heavy ones take their own slots). There is no bypass for agents: the engine hook refuses
`--no-verify` and `core.hooksPath` overrides for agy and Copilot today, and phylax's
`block_hook_bypass` (#739 PR2, techne) does the same for Claude sessions.

## The two tiers

| In `ci-gate.toml` | `make pre-push` | `FULL=1` and CI |
|---|---|---|
| no `fast` | the check's `run` | the same |
| `fast = "command"` | that cheaper command (shellcheck on the changed files and the scripts that source them; the guard's case table; clippy only when a file under `src-tauri` changed) | `run` |
| `fast = false` | nothing: named as left to CI | `run` |
| `fast = false` and `full = false` | nothing: named as left to CI | `run` in CI only (the planted machine of `fleet tidy`, which may not start beside real repos) |

A check that takes a heavy slot, or whose suite runs over two minutes, is never in the fast tier
as it is: in 40 runs from 12-10 to 12-21 the gate took a median of about two hours, most of it the
fleet shards (47 min) and the guard's mutants (45 min), which CI runs in parallel at the same time.
`fleet/test_ci_gate.py` holds the first rule, keeps the suites the second one left out
(`forks`, `headless`, `keepalive`) out, and holds that each check's CI job is a required check or one the
required gate job waits on. The other half is GitHub's setting, which no test here can see:

```bash
gh api repos/ajbarea/klepsydra/branches/main/protection \
  --jq '{required: .required_status_checks.contexts, admins_too: .enforce_admins.enabled}'
```

It must name `Gauge logic + statusLine hook` and both Rust legs, with `admins_too` true. In CI the
guard's suite is split into parallel parts (`scripts/ci-gate-guard.sh --plan`).

## A skipped check, and the logs of a failed one

In CI a step fails when one of its checks skips itself (`fleet/tests/ci_step.py`, which each suite job's shell
`fleet/tests/box.sh` starts): a green job then means that every check ran. It reads the step's output for the
lines our suites, unittest, node and cargo print for a skip. A check that cannot run on GitHub's runner goes in
`fleet/tests/ci-skips.txt` with the text it prints and the reason. A suite says so in a line that starts with
`skip` and names the check; a skip it prints in other words, or not at all, is not seen. A step also
fails when a process it left still holds its output 2 s after its end.

A job that failed or ran out of time uploads the logs of the failed step's suites, with secrets hidden (what the
guard's log hides, records inside texts and private keys too), and GitHub keeps them for 14 days: `gh run download RUN_ID -n logs-JOB`. A shell suite calls
`keep_logs` (`isolate.sh`) before it removes its folder. A Python suite that enters the box itself keeps the logs
of each failed case, and all there is when it is interrupted, but not of a folder the case removed before it ended
(`with TemporaryDirectory()`), of a failed `setUpClass`, or when it is ended by TERM. A long file is cut to its end when each
line stands alone (`.log`, `.jsonl`) and left out otherwise, since a cut can part a secret from the name that shows it is one.

The fast tier runs four suites at once, beside other sessions' work, so a tight limit on what
a piece of code costs counts processor time (`scripts/cpu-ms.sh`, Python's `time.process_time`),
not the clock: a 60 ms limit by the clock failed a good tree at a load of 16 on six cores.
A test that says "at once" or "cut off" proves it without the clock: it holds the slow side still and
checks the order, has the stand-in say when it was waited out, runs a slower case beside it, or notes
what `timeout` was given (`fleet/test_accounts.sh`, the hung tmux in `hooks/test_fleet.sh`).

Every check starts with SIGPIPE ignored, as GitHub's runner starts its steps: a writer whose reader
left early then fails with `write error: Broken pipe` here too, where a terminal would end it unseen.
To see a suite as CI does without the gate: `(trap '' PIPE; bash hooks/test_signin.sh)`.

## Choices

- **Only the fast checks before a push.** Google's presubmit runs
  ["only fast, reliable ones"](https://abseil.io/resources/swe-book/html/ch23.html) and accepts
  "some loss of coverage" there. Here nothing is lost before a merge: CI runs every check on the
  pull request. That holds only while nobody can merge past CI, hence
  ["Do not allow bypassing"](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches):
  without it protection does "not apply to people with admin permissions".
- **The gate waits for one slot, its checks for none.** Gates that took no slot ran four at once on
  12-23, up to sixteen suites on six cores, and a good tree failed under the load. One slot for the
  whole run means one wait; a slot per check would mean one for each, the hours-long hold #906 removed.
- **A stamp is no evidence for CI.** It lets a push leave, and nothing in CI reads it. A cached pass
  answers only for the command it ran, so a fast pass never stands in for CI's command. The fast
  tier decides a push and CI a merge: the next run on a tree `FULL=1` found red replaces that record,
  with a warning if it passes. Holding the tree instead was tried and dropped: a suite killed or timed out under
  make looks like a red one, so good trees could not be pushed, while forgetting a red costs one CI run.

- **Stamp on the tree, not the commit.** The key is the tree `git add -A` would commit, taken
  with a scratch index, so an amend with the same content keeps its stamp and any edit loses it;
  only passes are cached, under the git common dir. This is the pattern of
  [greentree](https://github.com/Reachpad/greentree) and git-test.
- **One plain hook, no runner.** lefthook's generated hook exits 0 when lefthook is not on PATH,
  and skips jobs when HEAD matches `@{push}`
  ([evilmartians/lefthook#1612](https://github.com/evilmartians/lefthook/issues/1612)), which
  would fail open. The gate's hook is bash that decides in-process whether a push is gated.
- **The same commands as CI.** Each check's `run` is CI's own command or script (`scripts/ci-gate-*.sh`,
  `ci_gate.py changed` for the changed-file list), so local and CI cannot drift apart unseen.
- **GitHub unreachable** (gh missing, failing, rate limited, past 15 s): the push waits only
  while our own last push of that head is under 30 minutes old (a CI run's length), then goes
  with a logged warning. Never a silent pass, never a block that outlives the outage.

The hook is installed by `fleet install` and every `fleet launch` (`ci_gate.py ensure`), in each
repo under `FLEET_DIR`; a repo with its own pre-push keeps it, with the gate's block added at its top (install prints
the block).
