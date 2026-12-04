# IMPL: feat/heph-hero-388 (#388, third slice, PR #730)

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

## Done (14bbdd7)
- Hero size by room: `showDensity` decides hero and density from one memoized `fits(extra, hero)`:
  tall (304, Split 256) when the comfortable wall fits so (with Auto's spare card when coming back
  from compact), else short (a figure's 172, the card its usual height), else compact.
- The nameplate stands beside him (padding = his art + 4 px), so #729's smoke-behind-the-name is
  replaced by smoke beside it; `text_reads` checks the loop right beside the nameplate.
- The portrait video is watched by the card loops' `idleLoops` (IntersectionObserver sees the
  dialog open/close): errors said once, reduced motion and rest handled there.
- Round 1 (code-review medium + Opus reader) fixed: dead align rule, Auto hysteresis (Blocking),
  probe cost, portrait error handling, broken-loop re-seek, Split lane label, comment drift.
- JS 666/666, phone suite at main's 5, targeted wall cases green; phone + wall full runs pending.

## Done (70ecb2b, round 2 fixes)
- showDensity is idempotent: density on the short hero alone, then tall only when not compact,
  the wall >= 500 px and `fits(0, "tall")`. Browser case `hero_comes_back_from_compact` records
  every data-density/data-hero change: 1920x400 -> 1200 and Compact -> Comfortable are one step
  each to comfortable/tall (main's code fails both: it stayed short).
- The card loop file by drawn size: `sizeLoops()` (after showDensity) measures each loop's height
  x dpr; `setLoop(v, loop, sources, px)` plays `-idle.webm` past `LOOP_1X_HEIGHT` (304, checked
  against wall.css's tall --fig in the slot test), else `-idle-1x.webm`; a hidden loop keeps its
  copy. Case `hero_loop_by_size` (1x: both 1x; 1.5x: tall 2x, short 1x).

## Done (26e7cc5, round 3)
- /code-review medium + fresh Opus reader. Fixed: a copy swap paused the loop (pointLoop: setLoop
  then watch, the one path for paint and size); any hero waking re-runs Auto (key = awake loop
  card ids); size from offsetHeight (no arrival scale); portraitMoves -> refillPortrait's guard
  (a gone card threw); 500 px on the content box; a display-scale change re-sizes loops; dead
  import and probe memo gone; off-screen check waits. Each new browser case mutation-checked.
- Full suites on 70ecb2b: wall 547/13, phone 101/5; all 18 also fail on main (run 12-04).
- CI green on 26e7cc5.

## Done (round 4)
- Perf A/B in the PR body (installed main vs 26e7cc5, 1920, scale 1, 2 runs each, loop playing).
- Round 4 reader: a 125% display played the 2x copy (main kept the 1x to 1.25x): restored as
  LOOP_1X_STRETCH (2x only past 380 device px), unit rows 380/381, browser case at 1.25x; the
  new browser cases wait for play (hero_arrives_scaled failed 5 of 7 on its 350 ms read).

## Done (round 5, aafdd6c)
- Round 5 reader: the tall gate read the live wall's width (0 while Needs you or Today hides it),
  so a return to Agents painted short then tall. Now `probeWidth()` (shared with comfortableFits)
  less padding; case `hero_survives_rooms` (Needs case fails on the old code). setLoop's unused
  return dropped; PR body corrected (380 px, 551/13 on 6e92ddb).

## Done (verify passes, b42648d)
- Round 6 verify: hidden by a room, the probe lacked the queue file and set tall; back on Agents
  tall then short. Now showDensity decides only on the drawn wall (`!wall.hidden &&
  !wall.offsetWidth` returns for Auto; a chosen density still shows), onView decides before the
  first frame back; the empty state still decides (bar_follows_empty_state). Cases
  hero_survives_rooms (demo + queue, layout B), resized_away (rAF frames from the click),
  density_picked_in_room; each mutation-checked.

## Next
1. Narrow verify on b42648d (fresh reader) + full wall run on 5d33c13; CI green; merge.
2. Build + install main, live shot + recording at 1920 into fleet-briefing/shots/2026-12-04,
   README line, report to the orchestrator.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown portrait_moves band_clear`
- full: `scripts/test_wall_browser.py` (13 known on main), `scripts/test_phone_browser.py` (5)
- harness: C:\Users\ajbar\klepsydra-perf\idle388 (live.ps1, occlusion.ps1; run-4 fixture via
  scripts/perf/fixture.py 4 + Heph `orchestrator: true`, keep fresh with written_at updates)
