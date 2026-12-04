# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## In flight: feat/fleet-guard-709 (#709 fleet guard, #705 needs-you gate; PR #726)
Slice: a root-installed PreToolUse guard (`fleet/guard/`), doctor line "fleet guard", same needs-you
matcher in `ci_watch.py needs-you add`. Athena 12-04: GO on the decided scope (commands agents write
to do a job); disguise -> #749 (OS layer: sandbox, agent user, WSL interop); small gaps -> #753.
- Done since the go: round 18 (needs-you ReDoS, ci_watch route, drop rule) and verify rounds 19-24:
  linear needs-you lead; drop = branch/PR/worktree/stash/commit word or #N; hook imports the check
  so a checked-hash cache is used (full check 33 vs 64 ms; fast path 4.4 ms); root install hardened
  (WSLENV cleared, wsl.exe by path, env -i bash --noprofile --norc, cd /, umask 022, cp -P staging,
  python3 -I compileall -f); doctor checks the cache folder and the cache's code object; check_wsl
  refuses wsl -u/--user/--system/--set-default-user from raw text (Windows paths, Start-Process).
- Now (8ed3ddc): verify round 25 on the raw-text check_wsl; mutants for it; doctor mutants
  (mutdoc3.sh in the session scratchpad). Then PR body (draft: scratchpad pr-body.md; fill cases,
  mutants, latency 4.4/33.1 ms), push, CI green, merge.
- Next after merge: Last landed line on main, `git pull --ff-only origin main` in the main checkout,
  `fleet install`, live check (doctor line warns "not installed"), finish #709's body with the
  PowerShell line from docs/fleet-guard.md, report to Heph (root line for needs-you; CLAUDE.md
  smoke recipe should say `tmux -L <name>`, bare tmux send-keys is refused).
- Verify: `python3 -I fleet/guard/test_guard.py` (cases + sweeps, 2 min), `GUARD_MUTANT_ONLY=...
  fleet heavy python3 -I fleet/guard/test_guard.py --mutate`, `GUARD_MUTANT_TEXTS_ONLY=1` anchor
  check, doctor shard (`bash scripts/split-fleet-suite.sh; fleet heavy bash fleet/tests/shards/doctor.sh`).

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
