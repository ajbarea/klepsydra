# IMPL: #423 heavy pool (branch feat/heavy-pool-423)

Issue: https://github.com/ajbarea/klepsydra/issues/423 (12-01 comment: #546
folded in; techne quality/run.py shares the pool). Detail: docs/heavy.md.

## Slice
fleet/heavy.sh: a memory-aware pool of slots (slot 1 = /tmp/fleet-heavy.lock,
so bare flocks still count), arrival-order line (heartbeat tickets), per-run
log with peak memory, wall history lines (#656: queued, ran, left);
`fleet heavy`; doctor "heavy pool" line; brief tail sends heavy runs through
`fleet heavy` and full suites to CI.

## Done (12-01)
- heavy.sh + tests: fleet/test_heavy_lock.sh heavy.sh and pool sections 69/69
  (the tmux-suite section is not run locally); fleet/test_headless.sh 181/181.
- Review: /code-review medium (10 findings) and reader r1 (2 Blocking) fixed
  in 90ccf23 and f11fe2b. Reader r2 running.
- k656 agreed the history format (fleet send %10), `.full` day skip, `left`.
- Measured: shellcheck peak 2133 MiB after a 944 s wait; tmux suites under
  10 MiB; Chromium run queued. Evidence day (private extraction): 113 waits,
  13 h 23 m queued, 72 holds, 4 h 27 m held, deepest queue 13.
- techne worktree ~/ajsoftworks/techne/.claude/worktrees/heavy-pool, branch
  feat/heavy-pool: run.py heavy_run/heavy_prefix/heavy_lock_path, reader r1
  and r2 fixed (825f2c0); reader r3 running.
- techne#476 (skill fix: a mutation check runs the base first), for Heph.

## Next
- Mutation batch (scratchpad mutate.py, base check) on the final source.
- Readers clean, then PRs in klepsydra and techne, linked both ways.
- After merge: fleet install --hooks from main; fleet brief --refresh.

## Deferred
- test-slice OOM-floor check fails in agent shells on main too (#472).
- A daemon that detaches (tmux server) escapes the peak measure.
- On slot 1 the first in line competes with bare flocks in the kernel's queue
  (fair, not ordered); no deterministic test.

## Verify
make test-heavy-lock (takes a slot), bash fleet/test_headless.sh,
techne: uv run pytest tests/test_quality_run.py.
