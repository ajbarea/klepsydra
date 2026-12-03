# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## Last landed (12-02)
- #656 water clock: mockups #660, day log #662, Today view #676, phone-wall fix #681
  (51dc026). App built and installed from that tree, live-checked at 390 and 1920.
- #661 keepalive timer #666; #423 heavy pool #671.

## Next
- #657 Dial glance mode, next in the #656 line.
- Follow-ups: #672, #678 (water clock), #684 (phone suite ERR_NETWORK_CHANGED timeouts).

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
  (5 known failures as on main: #490, #266, #578)
