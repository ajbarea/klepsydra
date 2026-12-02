# IMPL: #680 Today on the phone wall (branch fix/today-served-680, PR #681)

#656 done: #660, #662, #676 merged; app installed 12-02 (1ab4612). Follow-ups #672, #678.

## Done
- Today's view-only buttons via viewButton() (data-phone); Answer stays el(); Today
  pill alone in the phone header; Agents/Today tabs at phone width; 44 px on touch;
  Show runs moves only on touch. Review r1-r4 fixed, each mutation-checked.
- #676 flake fixed (9a81577): Unpin's focus check pinned by clicking the first river,
  which back at now could be the pinned one (1 in 10 runs failed before).
- r5 code-review fixes: one media query `(max-width: 600px), (pointer: coarse)` for
  Today's 44 px in wall.css and clock.js (touchMQ, TOUCH), tied by fleet-phone.test.js;
  the phone example serves $KLEPSYDRA_DIR/day.json; the phone suite opens Today on the
  real server (8 checks); Needs you wording (blocked sessions lead the Agents wall).

## Next
- r5 reader (9a81577): mergeable; its should-fix (touchSized served half untested) and
  minors fixed and mutation-checked. Next: fresh verify reader on the final head.
- Loop water_clock 20x on the final head; CI green; merge #681.
- build-windows.sh (touch src-tauri/*/src/*.rs first), stop exe, installer /S, start;
  live check at 390 and 1920 from :8318; shots in fleet-briefing/shots/2026-12-02/ + README.

## Verify
- `node --test src/*.test.js` (651), `npm run -s lint`, `uvx ruff check scripts/`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock`
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
  (97 pass; 5 fail as on main: #490, #266, #578)
