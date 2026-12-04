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
  doctor warns, `fleet ci-stats DAYS`. Baseline 12-04 (7 d): klepsydra 38% cancelled, 0.72 red
  per merged PR; techne 28%, 0.96. Re-measure 12-11: red/merged halved, cancelled under 10%.
- #709/#705 (#726): the fleet guard, a PreToolUse hook in root-owned managed settings
  (`fleet/guard/`; AJ's one root install: docs/fleet-guard.md). `make test-guard`; gaps #753.
  The push gate runs its suite where CI does (`fleet/guard/full-suite-paths.re`).

## Earlier (12-03, 12-04)
- #717 (#736): Open terminal through a kept-alive launcher helper; watch klepsydra.log for
  "wsl jump: failed in 15". Perf harness: C:\Users\ajbar\klepsydra-perf\j717.
- #388 slices (#718, #729, #730): Heph's card plays a cut-out idle loop (`<face>-idle.webm`,
  `-idle-1x.webm`, `-idle.webp` + `"idle"` in the theme; `scripts/idle/`); `occlusion.rs` +
  `rest.js` rest the wall while covered (2.3% of a core covered vs 30.4% shown); Heph is his
  card's hero (`showDensity`, `sizeLoops`). #724 (#727) `transcript()` uses `find -H`.

## Next
- #739 PR2 (techne, fresh session): phylax option `block_hook_bypass` (12-04: phylax blocks no
  --no-verify today; only the free-engine pr-gate does) in command_shapes.py: any git
  `--no-verify` (unambiguous prefixes from `--no-veri`), `git commit -n` (short clusters up to
  a value letter m F c C t), `git -c core.hooksPath=`, `git config core.hooksPath` writes,
  `HUSKY=0` and `GIT_CONFIG_*` naming core.hooksPath; plumbing as block_pkill_full (plugin.json,
  hooks.json, SHAPE_WORDS + no_python3.sh, doctor, docs) with bash differential tests; template
  `pre-push: fleet ci-gate run` + ci-gate.toml example; techne's own manifest (mutation, bench).
- #739 PR3 (klepsydra, fresh session): ci_watch classes each red run (tests, mutation,
  shellcheck, bench, lint, infra, windows), files or bumps one `ci-repeat` issue per class at 2
  reds in 7 d; parity fails while a skip's class has an open ci-repeat issue. Follow-ups: #745
  Rust toolchain pin, #746 AST mutants, #747 shard selector.
- #388 next: shared `onRest` helper with a sweep test; other characters' loops; working and
  needs-you state loops (new clips: hammer strike, turn to you, Athena and the cast); AJ 12-03:
  cards in motion by state like the Ledger streams. Deferred from #730: one `--hero` width
  variable for the lane-head paddings; portrait sources kept after reduced motion turns on.
- Harvest C:\Users\ajbar\klepsydra-perf\idle388 into scripts/perf (#700); never during AJ's calls.
- Cap follow-ups: #709, #706, #707, #708, #711. #657 Dial glance mode; #672, #678, #684.

## Verify
- `make pre-push` (the CI checks a change reaches); `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown`
- Full wall suite: 13 known failures on main (empty-state launch notes, stale focus); phone suite 5 (#490, #266, #578)
