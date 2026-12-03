# IMPL: feat/idle-loop-388 (klepsydra#388, first slice)

## Slice
Hephaestus's wall card plays his idle loop (Google Vids take 1, lit; kourai-khryseai#303) in a
column down the card's left edge; every other character keeps its still. A loop is theme data
(`"idle": [x, y]`, the head in the loop's frame) plus three files beside the face files.

## Done
- Assets: `src/fleet/faces/kourai/hephaestus-idle.{webm,mp4,webp}` from kourai eacd338
  `loops/heph-idle-take1-lit-tall.mp4` (sha256 eb4ff534...), start moved to frame 32 (eyes open),
  384x640. Licences in `faces/LICENSES.json`.
- `model.js idleLoop`, `idle.js` (play rule + controller), `wall.js paintLoop`, `wall.css` has-loop block.
- Tests: fleet-idle (rule, controller, no audio track), model, theme, style, guards (muted play
  exception), phone allow-list, browser `idle_loop` + `portrait_dialog`.

## Next
- Windows builds: base (main) and this branch; CPU per process type at 1920, wall shown/hidden.
- Live check in the installed app at 1920 (screenshot + recording to fleet-briefing/shots/2026-12-03/).
- Review loop (elenchus), PR, merge, deploy.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop portrait_dialog`
