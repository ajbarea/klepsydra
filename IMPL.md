# IMPL: #423 heavy pool (branch feat/heavy-pool-423)

Issue: https://github.com/ajbarea/klepsydra/issues/423 (12-01 comment: #546
folded in; techne quality/run.py shares the pool). Detail: docs/heavy.md.

## Slice
fleet/heavy.sh: a memory-aware pool of slots (slot 1 = /tmp/fleet-heavy.lock,
so bare flocks still count), an arrival-order line (tickets with expiry and
pid namespace), a door held for one non-blocking admission try, a per-run log
(peak memory, samples), wall history lines (#656); `fleet heavy`; doctor's
"heavy pool" line (stopped holders warn); brief tail sends heavy runs through
`fleet heavy` and full suites to CI. techne branch feat/heavy-pool: run.py
runs through heavy.sh.

## Done (12-01)
- Review rounds 0 (/code-review medium) to 6 fixed; round 7 clean (b17e221),
  its minors fixed after. techne: r4 clean, r5 verify clean.
- r3: clean runs (rc 0, two samples) teach the estimate; others only raise.
- r4: never block holding the door (slot 1 waited for between tries).
- r5: a removed ticket folder is made again; brace group guards in-place edits.
- r6: no busy loop with no line; fallback when the folder cannot be made.
- Tests: heavy cut 91/91 (tmux section not run locally), test_headless 186.
- Mutants on ee2583c: 35 of 37 killed (2 equivalent or badly built); full
  batch of 48 on 1fe89a1 running (scratchpad mutate-final.py).
- Measured (live pool, real log): shellcheck peak 2133 MiB; wall browser suite
  582 MiB (843 s, 356 samples); test_headless 95; tmux suites under 10;
  heavy cut 91. Evidence day (private extraction): 113 waits, 13 h 23 m
  queued, 72 holds, 4 h 27 m held, deepest queue 13.

## Next
1. Verify read of the r7 minors; final mutation results into the PR body.
2. PRs: klepsydra (Closes #423) then techne feat/heavy-pool, linked both ways;
   merge klepsydra first; `fleet install --hooks` from main; fleet done.

## Deferred
- test-slice OOM-floor check fails in agent shells on main too (#472).
- A daemon that detaches (tmux server) escapes the peak measure.
- Headless jobs still use a bare flock -w 420: needs a bounded wait (#664).
- On slot 1 the first in line competes with bare flocks in the kernel's queue
  (fair, not ordered); no deterministic test.
- A stopped first in line keeps the slots it took (doctor names it).
- Doctor's stopped-holder scan duplicates heavy.sh's lockers().
- Other long fleet scripts are not parsed whole (friction.md 12-01).

## Verify
make test-heavy-lock (takes a slot), bash fleet/test_headless.sh via
fleet heavy, techne: uv run pytest tests/test_quality_run.py.
