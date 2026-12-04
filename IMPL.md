# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## In flight: feat/fleet-guard-709 (#709 fleet guard, #705 needs-you gate; PR #726)
Slice: a root-installed PreToolUse guard (`fleet/guard/`: fleet-guard.sh fast path, fleet_guard.py,
50-fleet-guard.json managed drop-in) refusing raw claude/tray launches, tmux sends and kills on the
fleet's server, writes to the main checkout and installed copies, and needs-you choices; the same
matcher gates `ci_watch.py needs-you add`. Doctor line "fleet guard".
- Done: review rounds 1-17 fixed (1103 cases, 430 mutants). Athena 12-04: GO on the decided scope
  (commands agents write to do a job); deliberate disguise goes to the OS-level follow-up issue.
- Now: main merged in; follow-up issue; PR body (scope, reasoning, GitGuardian false positives);
  round 18 = one fresh reader judged on the decided scope; fix in-scope Blocking; verify; merge.
- Next after merge: on main turn this into a Last landed line, `git pull --ff-only origin main`,
  `fleet install`, live check, root paste command in #709, report to Heph (incl.: bare
  `tmux send-keys` is refused; the CLAUDE.md smoke recipe should say `tmux -L <name>`).
- Verify: `make test-guard` (about 30 min), `python3 -I fleet/test_ci_watch.py`, doctor shard
  (`bash scripts/split-fleet-suite.sh; fleet heavy bash fleet/tests/shards/doctor.sh`). Read the
  anchor check's whole output, never tail -1: it hides SURVIVED lines.

## Last landed (12-04)
- #388 third slice (#730): Heph is his card's hero, head to hips (tall 304 px, Split 256, else a
  figure's 172), the nameplate beside him; his portrait opens as the whole figure moving (VP9 +
  H.264, sources only when it may play). `showDensity` decides density on the short hero, then
  tall when it fits, only on the drawn Agents wall (a room keeps the last decision; `onView`
  decides before the first frame back). `sizeLoops` + `pointLoop`: the 2x copy only past 380
  device px (`LOOP_1X_STRETCH`). Perf at 1920: CPU 24.0% vs 23.9%, GPU 17.5% vs 16.3%.

## Earlier (12-03)
- #388 second slice (#729): Heph's smoke rises on behind his nameplate (compose.py no longer
  clears the clip there; the loop card's band drops its wash; name, epithet and task sit above
  the loop with a 1 px plate ring). `occlusion.rs` (Chromium's Windows rules, a table of real
  Windows 11 window styles) tells the wall when it is covered (`CoveredFeed`); `rest.js` rests the
  idle loops, clock, backdrop and speaking waves while covered or hidden, and the page keeps
  painting. Final build at 1920: covered 2.3% of a core vs 30.4% shown (main: 17.7% covered).
  Phone wall: phone.rs serves `.webm` in ranges; Chrome plays the loop, Safari keeps the still.
  The loop slot test goes through `identity()`.
- #724 (#727): `transcript()` uses `find -H`, so a session is found through `~/.claude-rit/projects`.
- #388 first slice (#718, d52971c): Heph's card plays a cut-out idle loop (VP9 alpha) rising out
  of the card. A loop = `<face>-idle.webm` (480x344), `-idle-1x.webm` (240x172), `-idle.webp` +
  `"idle": [x, y]` in the theme; made by `scripts/idle/key.py` + `compose.py`.
- #716 (142fdea): `build-windows.sh` refuses a stage that `rsync --delete` would destroy.

## Next
- #388 next: shared `onRest` helper with a sweep test; other characters' loops; working and
  needs-you state loops (new clips: hammer strike, turn to you, Athena and the cast); AJ 12-03:
  cards in motion by state like the Ledger streams. Deferred from #730: one `--hero` width
  variable for the lane-head paddings; portrait sources kept after reduced motion turns on.
- Perf/occlusion harness lives only in C:\Users\ajbar\klepsydra-perf\idle388 (measure.ps1,
  occlusion.ps1, cover.ps1, probe.mjs, live.ps1): worth harvesting into scripts/perf for #700.
  Never run it, or `build-windows.sh --check` (Split tests focus windows), during AJ's calls.
- Cap follow-ups: #709, #706, #707, #708, #711. #657 Dial glance mode; #672, #678, #684.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown`
- `make test-cap`, `make test-fleet`, `make shellcheck`
- Full wall suite: 13 known failures on main (empty-state launch notes, stale focus); phone suite 5 (#490, #266, #578)
