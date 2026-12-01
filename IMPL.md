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
- Review: /code-review medium (10), r1 (2 Blocking), r2 (1 Blocking, 2 Should-fix)
  fixed in 90ccf23, f11fe2b, 5b5592c. Cut suite 72/72, headless 181/181.
- k656 agreed the history format (fleet send %10), `.full` day skip, `left`.
- Measured: shellcheck peak 2133 MiB after a 944 s wait; tmux suites under
  10 MiB; the Chromium measurement waited 4234 s, then failed in 1 s (rerun it). Evidence day (private extraction): 113 waits,
  13 h 23 m queued, 72 holds, 4 h 27 m held, deepest queue 13.
- techne worktree ~/ajsoftworks/techne/.claude/worktrees/heavy-pool, branch
  feat/heavy-pool: run.py heavy_run/heavy_prefix/heavy_lock_path, reader r1
  and r2 fixed (825f2c0); reader r3 running.
- techne#476 (skill fix: a mutation check runs the base first), for Heph.

## Next (review round 3 open: 2 Should-fix, from the r3 reader 12-01)
1. Estimate learning (boundary-input, third time: structural): only rc-0 runs with
   at least two samples fill the five-run window; any other run may raise the
   estimate, never lower it. Test over rc (0,1,124,143) x short/long x sampled.
   Note in docs/heavy.md that 2 s sampling misses short spikes.
2. A stopped (SIGSTOP/Ctrl-Z) first-in-line holds the door and stalls the pool:
   hold the door only per admission attempt, a "door" say class naming its holder
   and state, doctor warns on a pool-file holder in state T.
3. Minors: skip an empty ticket rather than delete it; a dead pid's ticket is
   stale at once; stale threshold independent of the reader's poll; key quoting
   (printf %q); list heavy.sh's progress lines in docs/heavy.md (techne parses them).
4. Then a fresh round-4 reader; final mutation batch on the final source
   (scratchpad mutate.py; batch on the r1 source: every mutant killed so far).
5. PRs: klepsydra (Closes #423) then techne feat/heavy-pool (r4 clean, Minors
   fixed in a09ec9a; verify reader stopped unrun), linked both ways; merge
   klepsydra first; then fleet install --hooks; fleet brief --refresh.

## Deferred
- test-slice OOM-floor check fails in agent shells on main too (#472).
- A daemon that detaches (tmux server) escapes the peak measure.
- Headless jobs still use a bare flock -w 420: needs a bounded wait (#664).
- On slot 1 the first in line competes with bare flocks in the kernel's queue
  (fair, not ordered); no deterministic test.

## Verify
make test-heavy-lock (takes a slot), bash fleet/test_headless.sh,
techne: uv run pytest tests/test_quality_run.py.
