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
  (periodic, seamless), 480x344 and a 240x172 copy for 1x displays. Scripts reproduce the shipped frames byte for byte.
- `idle.js` (play rule, controller, no-source detection), `wall.js paintLoop` (video in `.look`,
  sources only on Chromium), `wall.css` has-loop block, `fleet.rs page_shown` (WebView2 page
  hidden with its window: close, minimize, restore).
- Measured (column version): hidden wall 14-16% -> 2.1% of a core after page_shown.

## Round 3 (fixed)
- Edges: one fade on every edge but the foot (structural); browser check reads decoded frames' alpha.
- Text: slim cards keep the still figure; decoded alpha under name, epithet, task, pill and the
  lane's count is checked per frame; lean -34 px keeps his hair off the lane's count.
- Rust: `page_seen` pure + tested, change-only calls, page shown before the window on reopen.
- A decode error mid-play is said (the video's own error event).

## Round 4 (fixed)
- The 34 px lean put the figure button 18 px into a left neighbour (a press on its menu opened
  Heph's portrait): the button keeps the still figure's box; only the art leans, 14 px, inside the
  gap; `idle_loop_beside` presses the neighbour and reads the art's alpha over it.
- The lane's head steps its text aside (232 px) when its first card is a loop card.
- PAGE_SHOWN: a resize sends only changes; close and open always send.

## Round 5 (clean of Blocking/Should-fix; Minors fixed)
- Under 500 px of wall (one column) the pill came over the art: a narrow card keeps the still figure.
- README/IMPL/PR sizes and file count; a unit test pins the 1x/2x cut at 1.25.

## Verify pass (fixed)
- The narrow reset of the lane's padding lost on specificity (unmirrored-parallel-guard, recurring):
  every loop rule now sits in `@container wall (min-width: 500px)`, so nothing is undone; the style
  test holds no loop rule outside it, idle_loop checks 440 (still, waves, lane padding 0) and 600.

## Deferred findings (ledger)
- A wall covered by other windows (not minimized) keeps playing: WebView2 tracks no occlusion.
- Phone wall shows the poster only: phone.rs serves no webm and has no Range on assets.
- A visible hammer strike needs a new generated clip (Vids/Veo with AJ's account); this pass
  adds baked embers and a spark burst instead.

## Next
- Rebuild, re-measure (shown, minimized, hidden), install, live shots 1920 both schemes + phone 390.
- Fresh review round on the redesign, PR, merge, deploy (`make install-fleet` for the cast copy).

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop portrait_dialog comfortable_fits band_clear`
