# IMPL: feat/heph-hero-388 (#388, third slice; no PR yet)

## Slice (AJ 12-03 evening, via Athena)
1. Heph is the card's hero: the tall take (head to hips, hand on the hammer), 216x304 css px
   (`--fig: 304px; --fig-w: calc(var(--fig) * 432 / 608)` in the hero header rule), rising 52 px
   over the card as a figure does; the loop card's `--band-h` is 252 px; the nameplate stands
   beside his hips. `compose.py` reframed for the tall take (kourai eacd338
   heph-idle-take1-tall.mp4, sha256 549a836f...); embers from the anvil, a spark burst off the
   hammer, both kept off the nameplate.
2. Clicking him opens the whole figure moving: the lit square take copied unchanged
   (`-idle-full.webm` VP9 + `-idle-full.mp4` H.264, kourai sha256 ff237ff4... / cf0203cb...),
   muted and looping while the portrait is open and motion allowed; reduced motion shows
   `-idle-full.webp` (frame 0) and fetches no video: `setFullLoop(v, full, play)` attaches
   sources only when it may play (Chromium loads a video whatever `preload` says).
   `playOrRest` in idle.js is the one place a loop plays (the sound guard counts one `.play(`).
3. A loop slot is six files; the slot test (fleet-idle.test.js) reads the hero size from
   wall.css. phone.rs serves `.mp4` as `video/mp4` (ranges, like webm). LICENSES.json entries added.

## Done (5cef634 and after)
- JS 666/666, lint, ruff, fleet clippy clean. Browser: idle_loop, idle_loop_beside,
  waves_move_again_once_shown, portrait_moves (new), narrow_window_keeps_cards_inside green.
- Mutation-checked: slot size vs CSS, missing full poster, the close rest in wall.js.

## Open: full suites here 22 wall / 9 phone failures vs main 13 / 5. New from this slice:
- `band_clear` x2: `.look` (202 px wide) overlaps the nameplate (padding-left 196). Fix: hero
  header `padding-left: 206px` (4 px past the button); keep lane-head 206; update compose.py's
  TEXT_X comment (the nameplate now starts past the video's right edge).
- `4 asking cards fit comfortable at 945x1000`, `comfortable_fits` TypeError: a taller hero card;
  read both tests, then decide (the fit measure may need the hero's band, or the case's numbers).
- `a click inside the dialog keeps it open`; `each cast card opens its full picture` x2;
  `portrait ... show only kourai`: tests read `#portrait .full` (now two: img and video) or the
  img's src; point them at the visible one or `img.full` + the loop's poster for Heph.
- `the link clears each ended session...` x2: the invoke list now starts with `covered_subscribe`;
  add it to the expected list or filter it.
- Phone: `kourai: the open portrait shows the theme's Hephaestus` x2 (same img-vs-video cause);
  `at 700 px the cards are full` x2 (700 px wall goes compact: taller hero card).
- Re-run each failing case on main first (13 wall / 5 phone known there) before fixing.

## Next
- Fix the above; full suites back to main's counts; PR (label enhancement, assignee ajbarea,
  short top, links #388, do not close it); review rounds (fresh Opus reader + /code-review medium
  each round, until clean, cap 5); merge; build + install; installed before/after at 1920 (card,
  opened portrait) into fleet-briefing/shots/2026-12-03 + README line; report to the orchestrator.
- Never run occlusion.ps1 or `build-windows.sh --check` while AJ is in a call (Split tests and
  the harness focus windows); check for ConfMultiTabContentWndClass read-only first.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown portrait_moves band_clear`
- full: `scripts/test_wall_browser.py` (13 known on main), `scripts/test_phone_browser.py` (5)
- harness: C:\Users\ajbar\klepsydra-perf\idle388 (live.ps1, occlusion.ps1; run-4 fixture via
  scripts/perf/fixture.py 4 + Heph `orchestrator: true`, keep fresh with written_at updates)
