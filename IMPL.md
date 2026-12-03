# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## Last landed (12-03)
- #693 worker cap (#710, 27b2472): `fleet/cap.sh` decides every Claude worker start, N per
  config folder (`cap.conf`). Installed and cut over 12-03 07:08; live refusal and doctor lines
  on #710. `cap.conf` written: `max * 2`, `max ~/.claude 3` (Heph 12-03; RIT login there).
- 12-02: #656 water clock (#660, #662, #676, #681); #661 keepalive timer #666; #423 heavy pool #671.

## Next
- Cap follow-ups: #709 managed-settings guard (raw claude / send-keys; AJ's one root install),
  #706 broker (resume service as sole launcher), #707 pacing to <=5% weekly room, #708 keepalive
  free engines, #711 limit-menu auto-continue (needs a live reset).
- #657 Dial glance mode, next in the #656 line. Follow-ups: #672, #678, #684.

## Verify
- `make test-cap` (`bash fleet/test_cap.sh --mutate` checks each guard), `make test-fleet`, `make shellcheck`
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
  (5 known failures as on main: #490, #266, #578)
