# IMPL: feat/worker-cap-693

## Slice
#693 worker cap: at most N Claude workers per account (config folder), decided in one
place, `fleet/cap.sh`, which every start path calls. Then #287 (orchestrator guard).

## Done
- `fleet/cap.sh`: cap.conf (`max FOLDER N`, `max * N`, `order NAME`), the count (rows
  whose session runs, minus orchestrator, other engines, parked), reservations (pid +
  start, so a dead launch frees its slot), the waiting-ahead rule (due, higher priority),
  one flock for decisions, `cap_doctor`.
- Callers: launch.sh (refuse with names, `--force REASON` logged, name already running
  refused, spill to an account with a slot), fresh() rc 6, resume service (park at limit,
  `cap_take` before continue, `cap_spawn` before idle-fresh and every worker move),
  recover (priority order, `waiting:` lines), send, fresh-now, relaunch-fresh, unpause note,
  doctor lines (the wall shows them through fleet-health.json).
- `fleet/test_cap.sh` 90 checks; `--mutate` every guard; `make test-cap`, CI step.
- Review round 1 (code-review medium + Opus reader) fixed: unregistered launches counted,
  same-name race, doctor count, one account decision per start, wake only when due, back
  move only into a slot (carry on otherwise), priority across a spill, prune under lock.

## Next
- Full suites green (test-fleet, headless, keepalive, launch), make lint, push, PR.
- Review rounds until clean, then verify pass; merge; `fleet install`, restart
  fleet-resume-at-reset; live proof (third launch refused with names; doctor lines).
- Write `~/.local/state/fleet-orchestrator/cap.conf` (RIT 3 per Heph 12-03).
- Issues: pacing to <=5% at weekly reset; keepalive counts free engines (#639);
  fleet broker (daemon sole launcher); managed-settings guard.
- #287: scope decision, fresh PR or close with link.

## Verify
- `make test-cap`, `bash fleet/test_cap.sh --mutate`, `make test-fleet`, `make shellcheck`
