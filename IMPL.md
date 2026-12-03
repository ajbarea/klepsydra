# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## Last landed (12-03)
- #724 (#727): `transcript()` uses `find -H`, so a session is found through `~/.claude-rit/projects`
  (a link to `~/.claude/projects`); Personal launches and resume moves stop logging "brief not
  delivered". ledger-verify reads a linked projects folder once.
- #388 first slice (#718, d52971c), deployed 12:34 (installer /S, `make install-hooks`):
  Heph's card plays a cut-out idle loop (VP9 alpha) rising out of the card; other characters keep
  stills. A loop = `<face>-idle.webm` (480x344), `-idle-1x.webm` (240x172, dpr <= 1.25),
  `-idle.webp` + `"idle": [x, y]` in the theme; made by `scripts/idle/key.py` + `compose.py`.
  `fleet.rs page_shown`: the wall's WebView2 page now hides with its window (hidden wall was
  decoding at 14-16% of a core). Measured at 1920: shown +7-9 pts of a core; hidden/minimized at
  parity. Shots: fleet-briefing/shots/2026-12-03/klepsydra-388-*.
- #716 (142fdea): `build-windows.sh` refuses a stage that `rsync --delete` would destroy.
- #693 worker cap (#710): `fleet/cap.sh` decides every Claude worker start (`cap.conf`).

## Next
- #388 later slices: other characters' loops (one file drop + theme key each); working and
  needs-you state loops; a visible hammer strike needs a new generated clip (AJ's Vids/Veo).
- #388 deferred: phone wall shows the still (phone.rs serves no webm, no Range on assets); a wall
  covered by other windows keeps playing (WebView2 tracks no occlusion).
- A/B perf harness used for #718 (per-process CPU + GPU engine counters, wall maximized via CDP)
  lives only in C:\Users\ajbar\klepsydra-perf\idle388 (measure.ps1, probe.mjs, live.ps1): worth
  harvesting into scripts/perf for #700.
- Cap follow-ups: #709, #706, #707, #708, #711. #657 Dial glance mode; #672, #678, #684.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside narrow_window_keeps_cards_inside`
- `make test-cap`, `make test-fleet`, `make shellcheck`
- Full wall suite: 13 known failures on main (empty-state launch notes, stale focus); phone suite 5 (#490, #266, #578)
