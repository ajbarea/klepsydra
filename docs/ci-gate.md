# The push gate (#739)

Red CI runs used to repeat: the same lint, test or shellcheck failure pushed, fixed and pushed
again, by Claude, agy and Copilot alike. The gate stops that at the git layer, where every
engine passes: no branch push leaves the machine unless `make pre-push` passed on the exact
tree being pushed.

| Piece | What it does |
|---|---|
| `make pre-push` | Runs the CI checks the change reaches (`ci-gate.toml`), then stamps the worktree's tree hash |
| pre-push hook | Refuses a push whose tree has no passing stamp, and a push that would cancel a CI run still in progress |
| `ci_gate.py parity` | Fails when a CI step has no counterpart in `ci-gate.toml` (a CI step and the gate's first act) |
| `fleet ci-gate doctor` | Lists worktrees whose pushes would skip the gate |
| `fleet ci-stats DAYS` | Red runs per merged PR and the cancelled share, per repo |

## Using it

Run `make pre-push`, commit what it measured, push. A refusal names the failing check and the
command to rerun it. Passes are cached by what each check reads, so a second run after a small
edit reruns only what that edit reaches, and a run stopped by a time limit resumes where it
stopped (fleet shards included). `make pre-push` with `--no-cache` (`python3 -I fleet/ci_gate.py
run --no-cache`) reruns everything. There is no bypass for agents: the engine hook refuses
`--no-verify` and `core.hooksPath` overrides for agy and Copilot today, and phylax's
`block_hook_bypass` (#739 PR2, techne) does the same for Claude sessions.

## Choices

- **Stamp on the tree, not the commit.** The key is the tree `git add -A` would commit, taken
  with a scratch index, so an amend with the same content keeps its stamp and any edit loses it;
  only passes are cached, under the git common dir. This is the pattern of
  [greentree](https://github.com/Reachpad/greentree) and git-test.
- **One plain hook, no runner.** lefthook's generated hook exits 0 when lefthook is not on PATH,
  and skips jobs when HEAD matches `@{push}`
  ([evilmartians/lefthook#1612](https://github.com/evilmartians/lefthook/issues/1612)), which
  would fail open. The gate's hook is bash that decides in-process whether a push is gated.
- **The same commands as CI.** Each check runs CI's own command or script (`scripts/ci-gate-*.sh`,
  `ci_gate.py changed` for the changed-file list), so local and CI cannot drift apart unseen.
- **GitHub unreachable** (gh missing, failing, rate limited, past 15 s): the push waits only
  while our own last push of that head is under 30 minutes old (a CI run's length), then goes
  with a logged warning. Never a silent pass, never a block that outlives the outage.

The hook is installed by `fleet install` and every `fleet launch` (`ci_gate.py ensure`), in each
repo under `FLEET_DIR`; a repo with its own pre-push keeps it, opened by the block install names.
