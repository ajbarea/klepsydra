# IMPL: feat/idle-loop-388 (klepsydra#388, first slice)

## Slice
Hephaestus's wall card plays his idle loop: a cut-out (VP9 with alpha) standing where his figure
does, rising over the card's top edge and past its left border, smoke and embers drifting over
the band and the wall (AJ 12-03: the first, opaque column version read as caged). Every other
character keeps its still. A loop is theme data (`"idle": [x, y]`, the head in the loop's frame)
plus two files beside the face files, made by `scripts/idle/key.py` + `compose.py`.

## Done
- Assets from kourai eacd338 `loops/heph-idle-take1-square.mp4` (un-lit, grey 55 backdrop): keyed,
  start moved to frame 32 (eyes open), cropped hair to band foot, embers + one burst baked in
  (periodic, seamless), 538x344. Scripts reproduce the shipped frames byte for byte.
- `idle.js` (play rule, controller, no-source detection), `wall.js paintLoop` (video in `.look`,
  sources only on Chromium), `wall.css` has-loop block, `fleet.rs page_shown` (WebView2 page
  hidden with its window: close, minimize, restore).
- Measured (column version): hidden wall 14-16% -> 2.1% of a core after page_shown.

## Deferred findings (ledger)
- Phone wall shows the poster only: phone.rs serves no webm and has no Range on assets.
- A visible hammer strike needs a new generated clip (Vids/Veo with AJ's account); this pass
  adds baked embers and a spark burst instead.

## Next
- Rebuild, re-measure (shown, minimized, hidden), install, live shots 1920 both schemes + phone 390.
- Fresh review round on the redesign, PR, merge, deploy (`make install-fleet` for the cast copy).

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop portrait_dialog comfortable_fits band_clear`
