# IMPL: feat/heph-hero-388 (#388, third slice)

## Slice (AJ 12-03 evening)
1. Heph is the card's hero: the tall take (head to hips, hand on the hammer), 216x304 css px,
   rising 52 px over the card as a figure does; the loop card's band is 252 px and the nameplate
   stands beside his hips (padding-left 196). `compose.py` reframed for the tall take; embers
   rise from the anvil, a spark burst off the hammer, both off the nameplate.
2. Clicking him opens the whole figure moving: the lit square take (VP9 + H.264), muted and
   looping while the portrait is open and motion is allowed; reduced motion shows its first
   frame and fetches no video (sources attach only when it may play). `playOrRest` in idle.js
   is the one place a loop plays.
3. A loop slot is six files (`-idle`, `-idle-1x`, `-idle.webp`, `-idle-full.webm/.mp4/.webp`);
   the slot test reads the hero size from wall.css. phone.rs serves `.mp4` as video.

## Done
- Coded; JS 666/666; wall loop cases + `portrait_moves` green; mutation checks on the slot
  test, the close rest and the CSS rise.

## Open (full suites on this branch: wall 22 failed vs 13 on main, phone 9 vs 5)
- New from this slice, to fix first: `band clear` (.look now covers name/epithet/task: shrink the
  button or lift it under the text), 945x1000 comfortable fit (taller hero card), `comfortable_fits`
  error, "a click inside the dialog keeps it open" and "each cast card opens its full picture" /
  "portrait shows only kourai" (the dialog's img vs video), phone: "open portrait shows the theme's
  Hephaestus" and 700 px going compact. The covered_subscribe invoke shows in two empty-state
  invoke lists: add it to those expected lists. Compare each against main before fixing.
- Logs: scratchpad wall-hero.log / phone-hero.log (session 8ab94cb2).

## Next
- Fix the above; PR; review rounds; merge; install; installed before/after at
  1920 (card and opened portrait) into fleet-briefing/shots/2026-12-03 with a README line.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown portrait_moves`
- `uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py` (5 known failures on main)
