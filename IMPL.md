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

## Deferred findings (ledger)
- Speaking waves draw over the opaque video, crossing Heph's face (class: none, design). The figure
  hid them behind a cut-out; a loop card has no behind. AJ judges at 1920; a speaking state belongs to #388's later slices.
- Phone wall shows the poster only: phone.rs serves no webm/mp4 and has no Range on assets, which
  Safari needs for media. Later slice of #388.

## Round 1 (fixed in 935cf31)
- Light scheme: scrim faded to the light card beside the dark band (unmirrored-parallel-guard) -> band-height layer to --plate-bg; pixel check in `idle_loop`.
- Slim ended card name cut further -> column 104 px on slim cards.
- play() failure was silent -> logged once (not AbortError).

## Next
- Windows builds: base (main) and this branch; CPU per process type at 1920, wall shown/hidden.
- Live check in the installed app at 1920 (screenshot + recording to fleet-briefing/shots/2026-12-03/).
- Review loop (elenchus), PR, merge, deploy.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop portrait_dialog`
