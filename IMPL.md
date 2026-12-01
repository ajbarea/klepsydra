# IMPL: #423 heavy pool (branch feat/heavy-pool-423)

Issue: https://github.com/ajbarea/klepsydra/issues/423 (12-01 comment: #546
folded in; techne quality/run.py shares the pool). Detail: docs/heavy.md.

## Slice
fleet/heavy.sh: a memory-aware pool of slots (slot 1 = /tmp/fleet-heavy.lock,
so bare flocks still count), arrival-order line, per-run log with peak memory,
wall history lines (#656); `fleet heavy`; doctor "heavy pool" line; brief tail
sends heavy runs through `fleet heavy`, full suites to CI.

## Done (12-01)
- heavy.sh rewrite + tests (fleet/test_heavy_lock.sh pool section, 60/60 on the
  heavy.sh and pool sections; tmux-suite section not run locally).
- doctor heavy pool line + fleet/test_headless.sh (181/181).
- k656 agreed the history format (fleet send %10); `.full` day skip added.
- Measured (live log ~/.local/state/fleet-orchestrator/heavy-runs.tsv):
  shellcheck peak 2133 MiB after a 944 s wait; tmux suites under 10 MiB.
  Evidence day (water-clock extraction, private): 113 waits, 13 h 23 m queued,
  72 holds, 4 h 27 m held, deepest queue 13.
- techne worktree ~/ajsoftworks/techne/.claude/worktrees/heavy-pool, branch
  feat/heavy-pool: run.py heavy_prefix/heavy_run + 8 tests, make lint clean.

## Next
- Mutation batch (scratchpad mutate.py, 19 guards) and browser peak: running.
- Compare test-launch #290 and test-slice oom-floor failures on bare flock.
- /techne:elenchus with fresh Opus readers until clean; PRs both repos.
- After merge: fleet install --hooks from main; fleet brief --refresh.

## Verify
make test-heavy-lock (takes a slot), bash fleet/test_headless.sh,
techne: uv run pytest tests/test_quality_run.py -k heavy.
