# IMPL: klepsydra main

## In flight: feat/388-card-overflow (#388 fourth slice + cast; PR #790)
Slice: every Kourai character stands whole on a full comfortable card (theme key `stand`
[aspect, hx, hy]; <face>-stand.webp 440 w / -stand-1x.webp 220 w from cut-portraits.py), over the
card's top (52 px) and left (10 px past the padding edge) edges, text past it (--stand-w 220; one column
min(220px, 100cqi - 200px)). Heph's loop at AJ's 350 framing (key.py LIT arg, compose.py; copies
564x584 / 282x292). Tall = his card spans two columns at 350 px, refused where it leaves a hole
(wall.js leavesHole). Crew marks moved to the epithet's end; needs-you line wraps the tool name.
Done: code, JS 703, browser cases green; review rounds 1-5 (cap) each found something, all fixed:
r1 tall hole, r2 two-hero hole + body drift, r3 needs-you fit + D-only sweep, r4/r5 needs-you fit at
the narrowest card -> structural: a tool name wraps whole after its _ - . beside a figure (wbr,
display:none elsewhere so compact keeps one line). Next: one fresh verify pass on the r5 fixes.
Done too: A/B in the PR body, shots in fleet-briefing/shots/2026-12-04. Next: review to clean, merge, install, final live shot from the installed exe. Harness: (C:\Users\ajbar\klepsydra-perf\idle388-overflow: all.sh,
ab.sh, live.ps1, beat.py; the test copy's wall must be topmost or AJ's wall covers it and the loop
rests), shots into fleet-briefing/shots/2026-12-05 + README lines, PR body perf table, review to
clean, merge, install (KLEPSYDRA_STAGE=klepsydra-build-idle388 bash scripts/build-windows.sh,
then run the NSIS setup), fleet done.
Verify: node --test src/*.test.js; fleet heavy uv run -q --no-project --with playwright python -I
scripts/test_wall_browser.py <cases>.

## In flight: fix/guard-paths-776 (#776; PR #787; links #765 case 1, #775 guard part)
Slice: the guard resolves every path where bash would. NOT merged: review rounds 1-4 each found
misses (r2-r4 partly from the previous round's fix); r4's are fixed in 16716e3. Verify round 1
(headless, 12-05) found r4 regressions: ~ followed a HOME= the command set, so unset/local/
readonly/read/printf -v let writes through (main refused), and bodies were judged only from their
own shell's folders (r3 had every folder). Narrowed, not patched: ~ is always the real home again
(as main), cd alone keeps the real home as a candidate, bodies/traps use own + every folder reached;
9 rows red on 5a2af11, 4 mutants. Deferred (main misses too): HOME=X; ... ~/path follows the real
home only; HOME=$PWD. Verify round 2: safety clean; one over-refusal from r4 (a body/trap
after the checkout was left still refused): bodies now judged from their definition on (trail)
plus where shells end; loop defs from the start. Verify round 3 on ed05725: CLEAN.
CI fix (no guard logic): shellcheck SC1087/SC2088/SC2016 in delegate.sh and test_delegate.sh (braces;
literal ~/$HOME spellings get targeted disables); two mutants that only random cases killed got rows
(a cd after && may not run; inline code's .. from a run-time folder).
Parallel mutants share one home (a per-mutant home, tried in 7a20fcd and reverted, let 5 mutants
survive: their cases lean on state the base run leaves); the 4 KB log check finds its own line by a
random marker instead of reading fleet.log's last line (another worker's refusal; it survived at random).
Done: shellpath.py (lexer, keep(), walk with per-scope OLDPWD/stack/env, && chain memory, loop and
function bodies, links, HOME/OLDPWD the command sets, oldpwd/maybe/anywhere exports, locate());
main's outright refusal of a return before any cd restored; guard: inline code from its shell's
folder, options no paths, redirects in the shell's folder, writes under an unknown folder refused
however spelled, refusal cwd/path + fleet.guard.refused log; fast path widened; delegate root
spellings incl. the caller's --dir; install copies shellpath.py (docs, doctor). Tests:
test_paths.py (table 4481 + generated, entry superset), ~70 new mutants.
Next: green CI, merge; needs-you install line (the
fleet-briefing recipe must copy shellpath.py: review/fleet-guard-root-install.md); delete
friction.md's 12-05 athena HEPH line.
Verify: python3 -I fleet/guard/test_paths.py 99999 SEED (GUARD_PATHS_GENERATED=3000);
test_guard.py; make test-guard (over 8 min: run test_all.sh's lines one per call; --mutate
needs GUARD_MUTANT_ONLY or CI).

## In flight: #773 + #775 view events (branch feat/view-773, PR #789 open, NOT merged)
- Slice: `view_follow OLD NEW WHY` (fleet/lib.sh) moves every client off OLD onto NEW; select-window
  only in OLD's session; logs fleet.view.moved / fleet.view.stuck (#775). Callers: retire_into
  (move; `kill CARRIED STAMP` from heph_move_body), launch.sh (FLEET_SUCCEEDS = orchestrator.session
  and brief started; FLEET_VIEW_FOLLOW=0 from the move, stripped from the launcher env), handoff.sh
  resume_previous (before close.sh), recover.sh (not cold, $orch no registry row and no live
  session), pane-died hook (fleet.pane.died; on the fleet socket only via fleet_socket; viewers to
  orchestrator.pane; a pane in view or in orchestrator.previous closed after its screen is saved).
- Done: brief 267/267 (run with no TERM and no tty, as CI), recover 227/227, accounts-move 63/63,
  test-launch 342/342, test-cap 121/121. Local shellcheck on test_fleet.sh is OOM-killed (137);
  CI's lint caught SC2015 on the first precondition form (A && B || C), now an if/else. Mutants killed: no
  switch-client, no select-window, no recover registry guard, no `fleet_socket "$sock"` in the hook
  (review-3 check fails), attach under TERM=dumb (the precondition fails with tmux's own message).
- CI red (runs 47527374037, 47530400103, 47535962988) was the fixture: runners set no TERM, so tmux
  refused the test client ("open terminal failed: terminal does not support clear") and every view
  check read ''. Fixed: TERM=xterm-256color on the attach (as hooks/test_launch.sh does), its output
  logged, and a precondition check that stops the shard with tmux's words.
- Review: r1 2 Should-fix (recover; launch brief) fixed; r2 1 Should-fix (recover stale id) fixed;
  r3 1 Should-fix (socket guard untested) fixed in 05addcb; r4 (verify, fresh Opus) CLEAN.
- Next: CI green on the pushed head, then squash-merge. The orchestrator installs it after the merge.
- Deferred nits: stale orchestrator.previous after a server restart could close a crashed worker's
  reused pane (screen saved); retire_into's revert moves every client on NEW back; recover's
  live-session condition has no killing test (registry check covers it); r4: the hook's close path
  kills the pane without re-checking it is still dead (the fallback path does re-check); a refused
  test attach ends the brief shard before its summary line.
- Not in this slice (#775 stays open): guard refusal logging, `fleet log --around`.

## Last landed (12-05)
- #786: `fleet handoff` reads the live fleet as it is. Next slots are a guess from cap.conf's
  priority order and finish times (an old finish below the running cut, older than every finish
  above it, reads as queued again; paused.tsv's listed apart; a brief's time tells nothing); every open needs-you line with its heading; capacity per source (`reading` windows,
  Copilot use, API credit unknown; the review cap left out; unknown never "None%"); the writer
  named as it is; the session-crons line says where crons come from and which cron-prompts file
  was added. watch-loop.sh no longer logs a missing watch-reported each tick.
- #582 + #558 (#772): `fleet handoff` writes `handoff.json` (fleet/handoff.py validates; each
  section stamped, stale reads "unverified since", an unread source "not read"); the
  orchestrator hook's SessionStart (startup|clear|compact, not a nested `claude -p`) injects it.
  `fleet handoff --resume` waits for the tick lock, snapshots the last session's crons record,
  lists former orchestrators in orchestrator.previous, closes each pane while his session is
  live in it, imports his crons and the newest cron-prompts file (one-to-one replace of an
  earlier list's job, ids in .cron-prompts-ids), starts fleet-watch.service, writes the state.
  `fleet/watch-loop.sh` (fleet-watch.service, Restart=always): wakes by `fleet send`, GONE for
  a crash, a reported pane re-watched once busy, wakes held while the tick lock is. Deferred:
  the move's handoff write inside its window; ONCE_RE reads a yearly cron as a one-shot.

## Earlier (12-04)
- #444 (#703): the resume service rotates the orchestrator to his other face (ask at 300k tokens,
  READY-TO-MOVE moves him; a compaction, `fleet rotate --now` or 600k unasked after 5 quiet min).
  fleet schedule (`fleet/schedule.py`, fleet-schedule.timer) keeps his crons; CronCreate refused in
  his session; session crons imported on the move. The senders' hold lives only while the move waits
  for quiet (orchestrator.rotate: SID WHY AT HOLD HOLD_AT FAILS, "-" for empty; `rotation_hold`); a
  give-up (failed move, or an hour held) tells him, never re-holds, second failure -> needs-you.
  `fleet close %N` closes a former orchestrator's pane; `num_env` checks every numeric knob.
  Follow-ups: #770 (pre-existing items), #763 (small-window compaction threshold).
- #740 (#764): one Orchestrator row on Today, pinned under the heavy lock. `src/fleet/orch.js`
  `orchestratorDay()` (node matrix in src/fleet-orch.test.js): at each moment the role is the live
  session's that most recently started or resumed; water = holder's states plus every member's
  ask; holders by face, handovers where the face changes, one `current` session that face,
  account, repo, branch and Gone still read. Per-column holder accent via the mix texture;
  handover marks with the incoming face; `calmStub()` evens a river under 28 px. Phone
  SESSION_FIELDS: orchestrator, engine. Live: 6 Heph/Athena handovers in the window, 119.9 fps.
- #678 (#761): every session keeps who it was all day. The watcher writes
  `history/wall-<UTC date>.jsonl` (src-tauri/fleet/src/who.rs): name, face, engine, repo,
  branch, pane, orch. One rule (`Who::identity`): live, the card's identity; ended or off the
  wall, the last logged one, unchanged; never logged, its card's or file's; an orchestrator its
  chosen face. Every session with a card or a file gets a line in today's file; the log is read
  on the first step after a start, so a restart never writes over it. history.rs reads the
  newest per session; day.js uses it for a session gone from the snapshot or ended on the wall.
- #699 part 2 (#760): Today fits one screen on the desktop: one 56 px strip (pool, figures that
  wrap whole, ranges, Legend toggle remembered in localStorage); rows share the window's height
  (grow to 1.45x, water-filled down to a readable minimum); past it only the river band scrolls
  (`#wc-scroll` native scroller for labels, canvases draw band rows at `row.y - S.scroll` under a
  scissor/clip, `vy()`/`rowAt()` for hit tests). Hatch wedge clipped; lane labels name each run
  and how it ended ("· done" reads the day's idle-before-ended). Live: page 0 at 1920 and 958,
  119.6 fps. Headless job names: #762.
- #699 part 1 (#756): Today's wheel is cooperative. A plain wheel over the clock scrolls the
  page; Ctrl+wheel and a touchpad pinch zoom (`src/fleet/gesture.js`: `wheelIntent`,
  `zoomFactor`, monotonic, a pinch 1:1 from Chromium's 100*ln(scale) deltas); "Ctrl + scroll to
  zoom" once a session. Live check harness: C:\Users\ajbar\klepsydra-perf\w699 (live.ps1: a
  second copy on a copy of the real data, SendInput wheels, probe.mjs over CDP). Part 2 (fit
  one screen) is feat/699-fit-one-screen.
- #752 (#757): a clipped CI cause ends at the last word before the cap with "…" (`clip()` in
  src-tauri/fleet/src/ci.rs for the wall and phone; `one_line()` in fleet/ci_watch.py for the
  queue file), so "2 of 14" never reads "2 of 1".
- #709/#705 (#726): the fleet guard, a PreToolUse hook in root-owned managed settings
  (`fleet/guard/`: fleet-guard.sh fast path, fleet_guard.py imported so its checked-hash cache is
  used, 50-fleet-guard.json). Refuses interactive claude launches, tmux sends/kills on the fleet's
  server, main-checkout and installed-copy writes, needs-you choices (same matcher in `ci_watch.py
  needs-you add`), and plain WSL routes to root (best-effort; #749 owns WSL interop). Doctor line
  "fleet guard" checks install, ownership, staleness and the cache's code. AJ's one root install:
  docs/fleet-guard.md. Tests: `make test-guard` (cases, sweeps, differential, mutants). Gaps: #753.
- #717 (#736): Open terminal goes through a kept-alive launcher helper per distro (`serve` verb;
  `helper.rs` protocol, `said.rs` card line); no helper or no ack in 2 s falls back to a new
  wsl.exe within the same 15 s. Measured: idle gaps 6/100 wsl.exe timeouts vs 0 helper; live
  clicks 0.04-0.06 s vs 0.21 s. Perf harness: C:\Users\ajbar\klepsydra-perf\j717 (measure.ps1,
  live.ps1, tab.ps1). Watch klepsydra.log for "wsl jump: failed in 15" over the next days.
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
