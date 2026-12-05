# IMPL: klepsydra main

No slice is in flight on main. Each branch keeps its own IMPL.md (slice, done, next, verify);
start from that file in the branch's worktree.

## In flight: #582 + #558 (feat/handoff-582, worktree .claude/worktrees/handoff-582)
- Slice: `fleet handoff` writes `$FLEET_STATE/handoff.json` (fleet/handoff.py validates; stale
  sections render "unverified since"); the orchestrator hook's SessionStart (startup|clear|compact)
  injects it; `fleet handoff --resume` closes the old pane, imports crons, starts
  fleet-watch.service (fleet/watch-loop.sh, Restart=always), rewrites the state.
- Done: PR #772; review 1 (2 Blocking, 5 Should-fix) fixed: crons snapshot before the records
  move (orchestrator.crons.prev-SID, orchestrator.previous a list), pane_runs before close,
  cron-prompts replace by schedule (.cron-prompts-ids) and skip a passed one-shot, sections fall
  back alone (checked 0 = not read), nested claude -p gets no state, --resume and the watcher's
  wakes wait on the tick lock, GONE for a crash, a reported pane re-watched once busy.
  Tests: brief 234, watcher 84, test_handoff.py 20 + 15/15 mutants, hook 23, ruff, shellcheck.
- Review 2 (1 Blocking, 2 Should-fix) fixed: cron lists replace one-to-one only (two jobs on a
  schedule stay two), the former pane counts as his only while live_session is his, gatherers
  fail on a source that does not read; --resume writes orchestrator.config; GONE after an IDLE
  report. Tests: brief 236, watcher 85, test_handoff.py 21 + 16/16 mutants.
- Review 3 (2 Should-fix) fixed: one-shots replaced one-to-one by their time, an unreadable
  crons record snapshotted on a hand handover (moved aside, new face told), the hook's empty
  cmdline, a failed rm retried; next_slots guard; .voice face fallback. Tests: brief 237,
  test_handoff.py 22 + 17/17 mutants.
- Review 4 (1 Should-fix: the retry path untested) fixed: tests with a faulty schedule.py
  (rm fails then rerun, a bad entry rerun, a failed add, a job removed by hand, a job already
  there), 23/23 mutants; a failed add holds its key, an unreadable ids file stops the import,
  a failed second list still prints its adds. test_handoff.py 28 OK, brief 237.
- Review 5 (the ceiling; 1 Should-fix, test-only) fixed: tests pin the one-shot hold, a
  duplicate entry, the kept: line, a failed second list (its adds printed and saved to the ids,
  the M1 fix); test_handoff.py 32 OK, 28/28 mutants, brief 237.
- Next: one verify pass on that last fix, merge when clean; then in the main checkout pull, `fleet
  install --hooks`, `fleet cutover`, `fleet handoff`, doctor; tell Heph to use it, stop his own
  watch-panes.sh and drop HEPH.md's "One watcher" step.
- Deferred (minor): the move's handoff write (0.8 s, 60 s cap) sits inside the move's window;
  ONCE_RE reads a yearly cron with no `recurring` as a one-shot.
- Before merge: turn this section into a Last-landed line.

## Last landed (12-04)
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
