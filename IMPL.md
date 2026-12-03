# IMPL: feat/idle-loop-388-slice2 (#388, second slice, PR #729)

## Slice
1. AJ 12-03: Heph's smoke was cut where the nameplate starts. Cause: `compose.py` zeroed the
   clip's alpha over the nameplate. Now the smoke drifts on behind it (embers still stay off
   the text); the loop card's band drops its colour wash; name, epithet and task sit above the
   loop, ringed by 1 px of the plate plus a soft halo. Test: `text_reads` (contrast against
   what touches the glyphs, every frame).
2. Covered wall: `src-tauri/src/occlusion.rs` (Chromium's Windows occlusion rules) publishes
   `{covered}` on `CoveredFeed`; the page (`rest.js`) rests the idle loops, the clock's frame
   loop and the backdrop, and keeps painting. Close and minimize still hide the page
   (`page_shown`). Round 1 moved here from hiding the page: a wrong guess, a thumbnail or
   Alt+Tab would have shown a blank window.
3. Phone wall: phone.rs serves `.webm` with Range (shared `ranged` with reply clips); the
   served wall plays the loop where Chromium draws VP9 alpha; sw.js passes ranges through.
   iPhone (WebKit) keeps the still: no VP9 alpha in Safari, and HEVC-alpha needs Apple's encoder.
4. Loop slot guard: through `identity()`, every theme `idle` slot gets a loop whose 3 files
   exist at 480x344 / 240x172, and every loop file has a key (`fleet-idle.test.js`).

## Done
- Review round 1 (code-review medium + elenchus reader) fixed: Linux build, per-process location
  hooks while covered, own windows skipped, rectangular window regions, lost move end, destroy
  of a covering window, raise grace, slot test via identity, design switch above.
- main's build installed 15:12 and checked live (Heph loop playing, 0 dropped of 197).
- Live occlusion check of the branch build done (occlusion.ps1 in C:\Users\ajbar\klepsydra-perf\idle388):
  covered 1.1% of a core vs main 17.7%; half covered, minimize and close play again; no blank frame.
- Round 2 fixed: window rules from real Windows 11 shapes (Chromium popups cover, Windows' own
  full-screen overlays do not, a foreground full-screen game does); one writer for the covered state.

- Rounds 3 and 4: the speaking waves rest too (one `rest` rule for hidden and covered), second-monitor
  taskbars, tracker-only writes, hooks re-armed on a raise, made-up table rows labelled.

## Next
- Final live occlusion check of the last build (occlusion.ps1, now with open-while-covered and an
  Edge cover) once AJ is out of his call; merge; install; installed before/after shots at 1920.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside`
- `uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py` (5 known failures on main)
- `KLEPSYDRA_STAGE=klepsydra-build-idle388 bash scripts/build-windows.sh --check`
