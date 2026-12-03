# IMPL: feat/idle-loop-388 (klepsydra#388, first slice), PR #718

## Slice
Hephaestus's card plays his idle loop: a cut-out (VP9 with alpha) in his figure's place on full
comfortable cards, over the card's top edge, the art leaning 12 px past the border into the gap,
smoke and baked embers over the band's empty top. Slim cards, Compact and walls under 500 px keep
the still figure. A loop is three files (`-idle.webm` 480x344, `-idle-1x.webm` 240x172,
`-idle.webp`) plus `"idle": [x, y]` in the theme, made by `scripts/idle/key.py` + `compose.py`
from kourai eacd338 `loops/heph-idle-take1-square.mp4` (the scripts reproduce the frames).

## Done
- `idle.js` (play rule, controller, failure detection, 1x/2x by devicePixelRatio), `wall.js
  paintLoop`, `wall.css` (all loop rules in `@container wall (min-width: 500px)`), `fleet.rs
  page_seen/page_shown` (WebView2 page hidden with its window).
- Review: rounds 1-5 plus two verify passes; every Blocking/Should-fix fixed with a test.
- Measured (built app, 1920, % of one core): shown 19.9/22.4 main vs 26.8/31.8; minimized and
  hidden at parity (1.0-1.8). 24 fps, 0 dropped.

## Deferred findings (ledger)
- A visible hammer strike needs a new generated clip (a later #388 slice).
- The phone wall shows the still: phone.rs serves no webm and has no Range on assets.
- A wall covered by other windows (not minimized) keeps playing: WebView2 tracks no occlusion.

## Next
- Merge, deploy (installer /S, `make install-fleet` for the cast copy), live check, shots to
  fleet-briefing/shots/2026-12-03/.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside narrow_window_keeps_cards_inside`
