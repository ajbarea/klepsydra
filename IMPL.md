# IMPL: #680 Today on the phone wall (PR #681)

#656 done: #660, #662, #676 merged. #680 done: #681 merged 12-02, app installed and
checked live at 390 and 1920 from :8318 (fleet-briefing shots/2026-12-02).

## Done
- Today's view-only buttons via viewButton() (data-phone); Answer stays el(); Today pill
  alone in the phone header; Agents/Today tabs at phone width.
- Today's controls 44 px under one query `(max-width: 600px), (pointer: coarse)` shared by
  wall.css and clock.js (touchMQ, TOUCH); the app's own wall keeps its layout.
- The phone example serves $KLEPSYDRA_DIR/day.json; the phone suite opens Today on the
  real server.
- Flakes fixed: #676's Unpin focus check (1 in 10), the phone suite's gauge bar measured
  with the backlog line still up (2 in 3).

## Next
- #672 (day log reads every repo a Bash call names), #678 (sessions keep their identity
  after they leave the snapshot), #684 (ERR_NETWORK_CHANGED timeouts in the browser suites).

## Verify
- `node --test src/*.test.js` (651), `npm run -s lint`, `uvx ruff check scripts/`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock` (29)
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
  (98 pass; 5 fail as on main: #490, #266, #578)
