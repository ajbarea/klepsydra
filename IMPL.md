# IMPL: #444 orchestrator rotation by code (branch feat/orchestrator-rotate-444, PR #703)

Issue: https://github.com/ajbarea/klepsydra/issues/444 (design comment 7412266585, Heph's
go 7412296184, close gap 7424688612). Also folds in #577; closes #738 (moot, see below).

## Slice (12-04 redesign: the simpler quiet)
1. Hold: while orchestrator.rotate names the session in orchestrator.session (under an
   hour old), fleet schedule and keepalive send nothing, each deciding under
   .schedule-tick.lock, which heph_move holds for the whole move (lib.sh `rotation_due`,
   one copy; schedule.py calls it). rotate_orch writes the mark on every due path
   (READY, 2x, a mark). orchestrator.moving is gone; a move that cannot get the lock in
   250 s does not move (rc 1, a later pass).
2. Quiet: rotate_plan reads the last exchange of any kind: card prompt/turn/reply, or the
   transcript's mtime (an Esc writes there, no hook fires; a queued message too: #738).
   human_at/human_turn dropped from hooks/klepsydra-fleet.sh and its tests.
3. Knobs: lib.sh `num_env VAR DEFAULT MIN MAX` (decimal, in range, else refused: stderr +
   flog ERROR, the script exits 2). Every numeric knob of resume-at-reset.sh (rotate.sh
   sources it) and keepalive.sh.
4. `fleet close %N` closes a former orchestrator's pane (Heph's 12-04 gap): its session
   file says orchestrator, neither orchestrator.pane nor .session names it, the one they
   name runs; background allowed, the stop-tasks dialog answered.

## Done
- 12-02 to 12-04: rounds 1-4 of the first design (see #444 comment 7412266585).
- 12-04 (fresh worker): slices 1-4 written with tests; rebased on main as one commit.
  Failing-first on 9aa1ab4: Esc quiet, keepalive lock/move/due, knobs all red.
  Mutants killed: keepalive lock/due/move/session/age, schedule hold, transcript read,
  due mark write, num_env digits (0+300) and range (59/3541, fleet suite).
- Round 5 (first of the redesign; /code-review medium + Opus reader): fixed keepalive's
  recover outside the tick lock, mark renewal (not while held), crons record kept when
  unreadable, passed one-shot refused, unreadable schedule jobs kept, mixed ask recorded,
  close %N only past his pane watcher, card transcript_path + hold when none found, the
  remaining knobs through num_env (+ sweep), keepalive doctor names a refused knob,
  future-dated mark holds nothing, tick log once, move waits 360 s. Deferred: #763.

## Next
- Targeted tests green (below), make lint, then the failing-first proof on 9aa1ab4,
  mutation checks (keepalive --mutate entries + by hand for num_env, schedule hold).
- Round 6: fresh reviewers on the round-5 fixes; stop if its findings come from those
  fixes (report instead). Then verify pass, CI green, merge.
- After merge: fleet install (+ --hooks), a real rotation on a scratch orchestrator pane
  (never %97), show the move and the hold in the log.

## Verify
- `python3 -I fleet/test_schedule.py`, `bash fleet/test_keepalive.sh` (and `--mutate`),
  `bash hooks/test_fleet.sh`, `make test-fleet FLEET_SHARD=brief`, `FLEET_SHARD=close`.
