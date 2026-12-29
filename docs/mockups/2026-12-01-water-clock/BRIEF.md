<!-- budget: 900 words -->
# Water clock: brief for the mockups

klepsydra is AJ's agent-fleet wall: a Tauri app whose wall shows one card per Claude Code / agy / Copilot session, with kourai portraits of Greek characters (Athena, Argos, Chronos...). A clepsydra is a Greek water clock. This view makes the app's name the interface: **time runs through it like water**, so the fleet's day can be read at a glance.

## What it must answer (in this order)

1. **Who needs me right now?** An agent waiting on AJ must be impossible to miss, from across the room.
2. **What happened while I was away?** The last 24 hours per agent: when it worked, waited, finished, shipped (commits, PRs, merges).
3. **Where is time being lost?** Waits on the heavy test lock (one machine-wide slot, so agents queue for it), long tool waits (CI, test suites), and turns that sat waiting for AJ. The lock should read as a shared sluice gate that agents queue at.
4. **Is anything stale?** A card saying "done 8h" with an old line is a lie of omission; the view should show the 8 hours.

Cards stay; this is a second view of the same fleet, reached from the wall.

## Data

`data/fleet-day.local.json` is real fleet data from today (schema in `data/README.md`). Load it with `fetch('data/fleet-day.local.json')`. It is private: never commit it, never paste its text into the HTML. Portraits are at the absolute paths in the file; copy the ones you use into `<variant>/img/` (they are public repo assets). Show what the data cannot measure honestly (a hatched or faded span, labelled), never invent it.

## The bar

- **State of the art, not a dashboard template.** The research: products (Claude Code Agent View, Antigravity manager view, Nimbalyst) are all cards/lists; research is ahead: *Calm Agent* (center vs periphery of attention), *OrchVis* (goal decomposition, conflicts flagged in place), *Atlas* / *AgentGUI* (trajectories over time). Perfetto-grade interaction for time: zoom and pan (wheel, drag, WASD), a now line, hover for detail, click to pin an agent.
- **Water is the motif because the work is about a water clock.** Make it real water, not a CSS stand-in: a canvas or WebGL surface with flow (flow-mapped noise, ripples at events, a level that rises in a waiting pool), purpose-built. Motion carries meaning (flow speed = activity, still water = waiting, a dam = blocked), never decoration. `prefers-reduced-motion` gets a still, equally readable render.
- **Klepsydra's own identity.** Read `src/fleet/wall.css` for its tokens: neutral warm gray surfaces, gold only as accent, character accent colours, Cinzel-style display titles. Never default blue, never cream-and-navy, never rows of rounded cards. Inspiration is Greek myth and the feel of Hades' UI; never copy any game's art, characters or UI.
- **Copy describes the thing.** No "generated from", no pipeline narration. Short labels a first-time viewer understands; a small legend that teaches the metaphor in one glance.
- **Accessible.** Text contrast 4.5:1, state never by colour alone (shape or texture too), keyboard reachable, every control 24 px or larger.
- **Performance.** 60 fps at 1920x1080 with today's data; no frame over 16 ms while idle; one rAF loop, paused when the tab is hidden.

## Deliverable per variant

A folder `<variant>/` with `index.html` (self-contained apart from fonts and the data file), plus:
- screenshots `shot-1920.png` (1920x1080) and `shot-phone.png` (390x844), taken with headless Playwright (`uv run -q --no-project --with playwright python -I <script>`), served over `python3 -m http.server` from this folder's parent so the relative data path works;
- `NOTES.md` (under 250 words): the idea in two sentences, how each of the four questions is answered, one way it beats the current card wall and one way it is worse, and what you would build next.

Read every rendered pixel of both screenshots before you finish (text overlaps, clipped labels, empty states). Do not commit or push; do not touch anything outside your variant folder.
