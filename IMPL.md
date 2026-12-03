# IMPL: feat/idle-loop-388-slice2 (#388, second slice)

## Slice
1. AJ 12-03: Heph's smoke was cut where the nameplate starts. Cause: `compose.py` zeroed the
   clip's alpha over the nameplate. Now the smoke drifts on behind it (embers still stay off
   the text); the loop card's band drops its colour wash; name, epithet and task sit above the
   loop, ringed by 1 px of the plate plus a soft halo. Test: `text_reads` (contrast against
   what touches the glyphs, every frame).
2. Covered wall: `src-tauri/src/occlusion.rs` (Chromium's Windows occlusion rules) hides the
   page when other windows cover all of it; `fleet.rs refresh` is the one decision.
3. Phone wall: phone.rs serves `.webm` with Range (shared `ranged` with reply clips); the
   served wall plays the loop where Chromium draws VP9 alpha; sw.js passes ranges through.
   iPhone (WebKit) keeps the still: no VP9 alpha in Safari, and HEVC-alpha needs Apple's encoder.
4. Loop slot guard: every theme `idle` key has its 3 files at 480x344 / 240x172, and every
   loop file has a key (`fleet-idle.test.js`).

## Done
- All four coded; JS 661/661, phone suite = main's 5 known failures (+ its day.json race fixed),
  wall `idle_loop`/`idle_loop_beside` green, Windows clippy + tests green.
- main's build installed 15:12 and checked live (Heph loop playing, 0 dropped of 197).

## Next
- Live occlusion check of the branch build (C:\Users\ajbar\klepsydra-perf\idle388\occlusion.ps1),
  CPU covered vs shown; PR; review rounds; merge; install; installed before/after shots.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside`
- `uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
- `KLEPSYDRA_STAGE=klepsydra-build-idle388 bash scripts/build-windows.sh --check`
