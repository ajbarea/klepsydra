# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## In flight: feat/fleet-guard-709 (#709 fleet guard, #705 needs-you gate; PR #726)
Slice: a root-installed PreToolUse guard (`fleet/guard/`: fleet-guard.sh fast path, fleet_guard.py,
50-fleet-guard.json managed drop-in) refusing raw claude/tray launches, tmux sends and kills on the
fleet's server, writes to the main checkout and installed copies, and needs-you choices; the same
matcher gates `ci_watch.py needs-you add`. Doctor line "fleet guard".
- Done: rounds 1-14 fixed. Round 14: interpreter code read at any word position (langs); the
  needs-you check at every real level and on code writing needs-you.md; code refused by default
  when it names a protected path and calls anything off READ_CALLS (strict: outright paths only);
  tar's mode in any order; bash options and stdin before an install; fetch --set-upstream and
  --unshallow; kill 0 and $PPID; claude's optional-valued options; more asks (can I, OK to, or
  not, needs your OK, a fleet step ending in ?); grep -f and pidof by name; kills in code; perl
  backticks; doctor reads ACL entries; test-guard in the heavy pool. Corpus (28,347 commands of
  the week): 50 fewer refused, 29 more (mostly guard-dev probes). 1003 cases, 376 mutants.
  GitGuardian's 2 hits are `pwd` in a program-name list (false positive on 9ef9ee1).
- Next: round 15 (reader + /code-review medium) until clean, then one verify pass; PR body
  (results, latency, corpus, #287 reuse, decided scope); merge; on main turn this section into a
  Last landed line, then `git pull --ff-only origin main`, `fleet install`, live check, root
  command to Heph (Heph must also learn the explicit pull form: a bare pull is refused).
- Verify: `make test-guard`, `python3 -I fleet/test_ci_watch.py`, `FLEET_PICK=doctor make test-fleet`.

## Last landed (12-03)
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
- #388 next slice (AJ 12-03 evening): Heph bigger, head to hips, the card's hero, text beside or
  over his lower part; clicking him opens the full idle animation playing (reduced motion: the
  still). Then: shared `onRest` helper with a sweep test; other characters' loops; working and
  needs-you state loops (new clips: hammer strike, turn to you, Athena and the cast).
- Perf/occlusion harness lives only in C:\Users\ajbar\klepsydra-perf\idle388 (measure.ps1,
  occlusion.ps1, cover.ps1, probe.mjs, live.ps1): worth harvesting into scripts/perf for #700.
  Never run it, or `build-windows.sh --check` (Split tests focus windows), during AJ's calls.
- Cap follow-ups: #709, #706, #707, #708, #711. #657 Dial glance mode; #672, #678, #684.

## Verify
- `node --test src/*.test.js`, `npm run -s lint`, `uvx ruff check scripts/`
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py idle_loop idle_loop_beside waves_move_again_once_shown`
- `make test-cap`, `make test-fleet`, `make shellcheck`
- Full wall suite: 13 known failures on main (empty-state launch notes, stale focus); phone suite 5 (#490, #266, #578)
