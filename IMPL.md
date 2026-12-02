# IMPL: #656 water clock, step 3: the view (branch feat/water-clock-656)

Issue: https://github.com/ajbarea/klepsydra/issues/656 (design = SEELE pick C).
Steps: 1 mockups (#660), 2 day log (#662), both merged; 3 this view, PR #676.

## Slice
Streams ported into the wall as **Today** (pill, key T, phone tab): rivers per
agent from the day log and the cards, Dial's Needs-you pool (amber, face, wait,
Answer opens the terminal), Vessel's shipped totals, ?at= replay (and a click
on the hours), 5-minute folding past 6 h zoom, Gone still.

## Done (12-01/02)
- src/fleet/day.js (pure model + tests: sha ships, branch_ships attributed to
  the session on that branch by then), clock.js (renderer), clock.css, wall.html
  section, rooms.js third view, wall.js feed (day_subscribe from the first
  opening; /day.json on the phone; scripts/fixtures/day-demo.json with ?demo).
- Phone cut gains `in_pane`.
- Browser case water_clock 22/22 (loop, held keys, layout E door, dry bed,
  shared voice, pane-less ask, focus sweep, replay label; each mutation-checked).
- JS suite 651/0; rooms suite 104/0; wall suite: the 11 Start-panel failures are
  main's (#669), the rest pass.

## Next (12-02)
- Review: r1-r4 fixed with mutation-checked tests; r5 (the ceiling): span invariant
  fixed (pending), identity after the snapshot deferred to #678; last-fix
  verify pass next.
- Then CI green, merge #676; build-windows.sh (touch src-tauri sources first:
  stale cargo cache, friction 12-02), stop exe, installer /S, start; live 1920
  shot of Today from :8318 (Today pill), frame check in the installed app
  (#water-clock data-frames); shots README line; fleet done.
- Live: #662 installed 12-02 04:28 (app + fleet install --hooks + ci-watch
  restart); the hook logs this session's commits and pushes.

## Verify
- `node --test src/*.test.js`, `npm run lint`,
  `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock`,
  `uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py`,
  `(cd src-tauri && cargo test -p klepsydra-fleet phone)`.
