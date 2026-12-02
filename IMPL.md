# IMPL: #680 Today on the phone wall (branch fix/today-served-680, PR #681)

#656 done: #660, #662, #676 merged. #680: PR #681 reviewed clean, NOT YET MERGED.

## Done
- Today's view-only buttons via viewButton() (data-phone); Answer stays el(); Today pill
  alone in the phone header; Agents/Today tabs at phone width.
- Today's controls 44 px under one query `(max-width: 600px), (pointer: coarse)` shared by
  wall.css and clock.js (touchMQ, TOUCH); the app's own wall keeps its layout.
- The phone example serves $KLEPSYDRA_DIR/day.json; the phone suite opens Today on the
  real server.
- Flakes fixed: #676's Unpin focus check (1 in 10), the phone suite's gauge bar measured
  with the backlog line still up (2 in 3). Filed #684 (ERR_NETWORK_CHANGED timeouts).
- Review: r5 code-review medium + Opus reader, then 2 fresh verify readers: mergeable, no
  open Blocking/Should-fix; every new guard mutation-checked. CI green on 0b157a2.
- App built from 0b157a2 (tree = merged tree; main still 1ab4612), installed 12:21,
  live-checked at 390 and 1920 from :8318; shots + README pushed to fleet-briefing (829876e).
- #681 touches neither #672 nor #678.

## Next
- CI on this head: the push of 694657f fired no run (GitHub lost the event); the PR was
  closed and reopened 17:55Z to retrigger. If still no run, push an empty commit.
- On green: re-read #681 comments, `gh pr merge 681 --squash` (no attribution lines),
  delete the branch; remove worktree .claude/worktrees/r5-681 (detached, no local edits).
- Report to the orchestrator pane (`fleet send "$(cat ~/.local/state/fleet-orchestrator/orchestrator.pane)"`,
  only when its prompt is empty), then `fleet done`. Follow-ups: #672, #678, #684.

## Verify
- `node --test src/*.test.js` (651), `npm run -s lint`, `uvx ruff check scripts/`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock` (29)
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
  (98 pass; 5 fail as on main: #490, #266, #578)
