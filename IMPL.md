# IMPL: #444 rotation (PR #703, branch feat/orchestrator-rotate-444), then #582

Issue: https://github.com/ajbarea/klepsydra/issues/444 (hold decision: Athena comment 7428072427;
round-6 list: 7428037184). #582 (handoff state file + SessionStart inject + `fleet handoff
--resume` + #558 always-on watcher) builds on this once merged.

## Done (12-04 night, handoff-582 worker, new author after the cap)
- Hold lifetime (Athena): orchestrator.rotate gains a 4th field HOLD (hold | gave-up | "").
  lib.sh `rotation_hold` (renamed from rotation_due; schedule.py, keepalive, rotate.sh) holds
  only on HOLD=hold. rotate_orch sets hold only while the move waits for quiet (RP_WAIT) or
  runs; releases it when other work holds the move; never renews `at` (when it became due);
  gives up at ROTATE_HOLD_S (rotate_give_up: mark gave-up, log, tell him; never holds again;
  `fleet rotate --now` starts over). A failed move (rc 2-5, not 1/6) gives up too; 2nd failure
  in a row adds a needs-you line (lib.sh needs_you_line, keepalive's needs_you now wraps it),
  dropped when a move lands. move_rc_why names each code.
- Round 6: orch_crons_import passes schedule.py's reason; unread crons record moved to
  orchestrator.crons.unread and the new face told; recover_run closes TICK_FD on every call;
  week-reserve knob without temp assignment; service's START_WAIT_S (lib.sh's FLEET_START_WAIT
  untouched); explicit `answered` flag (a card with no times + no transcript now holds);
  heph_asks + rotate_plan share lib.sh orch_transcript (card path first). SC2016 CI red fixed.
- Local: brief shard 197/197 (11 new cases), keepalive 241/241, schedule 21/21,
  test_orchestrator 23/23, orch_cost OK. Keepalive --mutate (new mutant: hold field) was
  running at stop: re-run `fleet heavy bash fleet/test_keepalive.sh --mutate`.

## Next
- Re-run keepalive --mutate; mutants in the service by hand (gave-up -> hold; drop the
  `(( rc == 1 || rc == 6 ))` gate) against `make test-fleet FLEET_SHARD=brief`.
- Fresh Opus reviewer (not resumed), first clean round, ceiling 3; CI green; merge; reply
  on #444. Pre-existing round-6 items not fixed: see #444 comment 7428037184 (file an issue).
- Then #582 per the worker brief: `fleet handoff` JSON state + validator, SessionStart hook
  (startup/clear/compact, additionalContext under 10k chars, factual statements: Claude Code
  hooks docs), `fleet handoff --resume` (fleet schedule import of cron-prompts-*.json +
  orchestrator.crons, watcher re-arm), #558 watcher unit, `fleet close` of the old pane.
  Real handoff today: HEPH.md START HERE "Resume steps" (1)-(4).

## Verify
- `python3 -I fleet/test_schedule.py`, `bash fleet/test_keepalive.sh`,
  `bash hooks/test_orchestrator.sh`, `make test-fleet FLEET_SHARD=brief`.
