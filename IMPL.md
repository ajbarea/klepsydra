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

## Next (round 2 reader, 1af3ec1; the code-review r2 fixes are committed after it)
1. Should-fix, make the hero/density decision idempotent (wall.js showDensity): density on the
   short hero alone (from compact: `fits(RETURN_SPARE_CARDS, "short")`; else `fits(0, "short")`),
   then, only when not compact, `hero = tallMayShow && fits(0, "tall") ? "tall" : "short"`. Drop the
   `spare` hysteresis on the hero. Test: record every data-hero/density change across 1920x400 ->
   1920x1200 and across Compact -> Comfortable; require exactly one change. Skip the tall probe
   when the wall is under 500 px (the hero CSS doesn't apply there).
2. Should-fix, the loop file by drawn size (idle.js setLoop, via wall.js paintLoop): pick by the
   hero's drawn height x devicePixelRatio (> 304 -> `-idle.webm`, else `-idle-1x.webm`), re-set when
   data-hero changes. Run the perf A/B first (idle388 harness, measure.ps1 with the branch build vs
   installed main, wall shown, 4 cards; then 8 cards for the short hero), and add a short-size copy
   (122x172 / 244x344) only if the numbers show the cost. Only after AJ's calls.
3. Minor: idleLoops could attach a portrait's sources the first time play is allowed (one path).
   `portraitMoves` now re-fills on restchange / reduced-motion change, but verify a theme switch
   that brings a loop in while the portrait is open (round 2 reader says it stays still).
4. Deferred (PR body): lane-head padding literals 112/206/172 -> one `--hero` variable on
   `.wall[data-hero]` feeding header and lane padding; 112 and 206 untested.
5. Then: clean full wall run (13 known on main; the last two runs mixed code), round 3 (fresh
   reader + /code-review medium), merge, build + install, installed before/after at 1920 (card,
   opened portrait) into fleet-briefing/shots/2026-12-03 + README line, report to the orchestrator.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown portrait_moves band_clear`
- full: `scripts/test_wall_browser.py` (13 known on main), `scripts/test_phone_browser.py` (5)
- harness: C:\Users\ajbar\klepsydra-perf\idle388 (live.ps1, occlusion.ps1; run-4 fixture via
  scripts/perf/fixture.py 4 + Heph `orchestrator: true`, keep fresh with written_at updates)
