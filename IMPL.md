# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## In flight: feat/fleet-guard-709 (#709 fleet guard, #705 needs-you gate; PR #726)
Slice: a root-installed PreToolUse guard (`fleet/guard/`: fleet-guard.sh fast path, fleet_guard.py,
50-fleet-guard.json managed drop-in) refusing raw claude/tray launches, tmux sends and kills on the
fleet's server, writes to the main checkout and installed copies, and needs-you choices; the same
matcher gates `ci_watch.py needs-you add`. Doctor line "fleet guard".
- Done: rounds 1-16 fixed, round 17's code-review fixed (| (sh), > >(sh), sed e, ed, make -f -,
  rbash on the fast path, real command names in messages, ci_watch reload key, doctor grading)
  and three of round 17's reader findings (kill arguments in any position incl. perl =>,
  versioned interpreter names, one stem list for the human-step exemption). 1103 cases, 430
  mutants. Frozen corpus vs 1145ab9: 88 fewer refused, 40 more.
- PAUSED after round 17 (12-04): 17 rounds, every one with new Blocking shapes in recurring
  classes (stdin-fed programs, process starts per language, kill pid spellings, env hops). Open
  from round 17's reader: compound redirects feeding a shell ({ bash; } <<<), Tcl/awk/perl-qx
  process starts, per-interpreter option tables (python3 -E, perl -n), multi-hop kill pids
  (A=-1; B=$A), "Reply: drop branch x?". Decision for AJ (via Heph, needs-you): scope the guard
  to the commands agents write to do a job (decided-scope list in the PR) and merge, with OS-level
  enforcement (agent user / root-owned fleet files) as the follow-up for disguise; or keep going.
- Next (on a go): PR body (results, latency, corpus, #287 reuse, decided scope); merge; on main
  turn this section into a Last landed line, then `git pull --ff-only origin main`, `fleet
  install`, live check, root command to Heph (and: a bare pull is refused; the explicit form).
- Verify: `make test-guard` (fleet/guard/test_all.sh: cases, 5 differential seeds, mutants,
  superset; about 30 min), `python3 -I fleet/test_ci_watch.py`, the doctor and brief shards
  (`bash scripts/split-fleet-suite.sh; fleet heavy bash fleet/tests/shards/doctor.sh`).
  At ba48cb9 locally: 1103 cases 0 failed, differential and superset 0 let through, 430/430
  mutants, doctor shard 205 passed. CI on ba48cb9 not yet read. Read the anchor check's whole
  output (GUARD_MUTANT_TEXTS_ONLY=1 ... --mutate), never tail -1: it hides SURVIVED lines.
- Review tooling (session scratchpad, gone after it): reader brief = elenchus dispatched-reader
  prompt + safety rules (snapshot clone in /tmp, probes only in throwaway homes, no glob rm,
  kill by pid) + decided scope + the round's fixes; corpus = every Bash command in the week's
  transcripts frozen to one file, both guard versions run on it one after the other.
- For Heph's report too: AJ's CLAUDE.md smoke recipe uses bare `tmux send-keys`, which the guard
  refuses (a bare tmux is the fleet's server); it should say `tmux -L <name>`.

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
