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

<<<<<<< HEAD
## Done
- All four coded; JS 661/661, phone suite = main's 5 known failures (+ its day.json race fixed),
  wall `idle_loop`/`idle_loop_beside` green, Windows clippy + tests green.
- main's build installed 15:12 and checked live (Heph loop playing, 0 dropped of 197).
=======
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
>>>>>>> origin/main

## Next
- Live occlusion check of the branch build (C:\Users\ajbar\klepsydra-perf\idle388\occlusion.ps1),
  CPU covered vs shown; PR; review rounds; merge; install; installed before/after shots.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside`
- `uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`
- `KLEPSYDRA_STAGE=klepsydra-build-idle388 bash scripts/build-windows.sh --check`
