# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## Last landed (12-04)
- #739 PR1: the push gate. `make pre-push` (`fleet/ci_gate.py run`) runs the CI checks a change
  reaches (`ci-gate.toml`: every ci.yml step named once, a check or a skip with a why; a check
  with no heavy slot runs on any change) and stamps the worktree's tree in
  `<common-dir>/ci-gate/trees/`. The pre-push hook in `<common-dir>/hooks/` (bash decides a push
  is gated before python) refuses an unstamped tree and a push that would cancel a running CI
  run (concurrency read from the pushed commit) unless a run on that head is red; gh down: waits
  only inside 30 min of our own push of that head. `fleet ci-gate ensure` (launch, install),
  doctor warns, `fleet ci-stats DAYS`. Baseline 12-04 (7 d): klepsydra 38% of PR runs cancelled,
  0.72 red per merged PR; techne 28%, 0.96. Re-measure 12-11 (target: red/merged halved,
  cancelled under 10%).

## Earlier (12-04)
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
- #739 PR2 (techne, fresh session): phylax option `block_hook_bypass` (12-04: phylax blocks no
  --no-verify today; only the free-engine pr-gate does) in command_shapes.py: any git
  `--no-verify` (unambiguous prefixes from `--no-veri`), `git commit -n` (short clusters up to
  a value letter m F c C t), `git -c core.hooksPath=`, `git config core.hooksPath` writes,
  `HUSKY=0` and `GIT_CONFIG_*` naming core.hooksPath; plumbing as block_pkill_full (plugin.json,
  hooks.json both matchers, SHAPE_WORDS + no_python3.sh mirror, doctor.py, setup SKILL, AGENTS,
  docs) with the bash differential tests. Template: `templates/Makefile.example` `pre-push:
  fleet ci-gate run` + a ci-gate.toml example; techne's own ci-gate.toml (validate, mutation
  changed-lines, CodSpeed/bench smoke). Then `fleet ci-gate ensure` covers every sister.
- #739 PR3 (klepsydra, fresh session): ci_watch classes each red run (tests, mutation,
  shellcheck, bench, lint, infra, windows), files or bumps one `ci-repeat` issue per class at 2
  reds in 7 d; parity fails while a skip's class has an open ci-repeat issue.
- #739 follow-ups: #745 Rust toolchain pin, #746 AST mutants, #747 shard selector precision.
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
