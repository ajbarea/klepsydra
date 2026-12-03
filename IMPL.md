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
- `fleet/test_cap.sh` 121 checks; `--mutate` 64 of 64 killed; `make test-cap`, CI step.
- Review round 1 (code-review medium + Opus reader) fixed: unregistered launches counted,
  same-name race, doctor count, one account decision per start, wake only when due, back
  move only into a slot (carry on otherwise), priority across a spill, prune under lock.
- Round 2 fixed: auto-continue always cancelled on registered panes; nested claude -p
  not counted; fresh-now wakes only for the in-place path; recover TAKEN line.
- Round 3 fixed: fail closed on an unreadable session folder; a worker with its file gone
  but its pane running counts; parked + background counts once due; typer sweep test;
  docs/fleet.md; pane_claude moved to lib.sh (keepalive's mutants point there).
- Round 4 fixed: background-work parked workers queue by priority (no replacement
  exemption; self-wake shows in doctor, #706); /clear successor counted once; both
  mutation harnesses run a baseline first; mutant texts checked in the normal run.
- Round 5: no Blocking/Should-fix. Minors fixed: wider typer sweep, fail closed with no rows
  or an unreadable session file, /clear successor not parked by the old mark, carry-on text.

## Next
- Full suites green (test-fleet, headless, keepalive, launch), make lint, push, PR.
- Review rounds until clean, then verify pass; merge; `fleet install`, restart
  fleet-resume-at-reset; live proof (third launch refused with names; doctor lines).
- Write `~/.local/state/fleet-orchestrator/cap.conf` (RIT 3 per Heph 12-03).
- Issues filed: #706 broker, #707 pacing, #708 keepalive free engines, #709 managed guard.
- #287: scope decision, fresh PR or close with link.

## Verify
- `make test-cap`, `bash fleet/test_cap.sh --mutate`, `make test-fleet`, `make shellcheck`
