# IMPL: klepsydra main

## Branch fix/guard-false-positives-808 (#808, sed rows of #765): the guard reads sed as GNU sed
- Done: sed_program (compile.c grammar), sed_argv (getopt_long, both readings), SedRead
  (cached: sed_read), check_sed (plain, xargs, find -exec, wrappers, parallel). A sed with no e
  is no-exec. Any expansion in a script or -f value is unreadable; a built word before sed's
  `--` is refused; xargs needs `--`. needs-you: w files, -i backups, stdin text, find/xargs.
  shellpath: var/split/arith/tilde_words, herestrings; $[..] plain only; an extglob pattern is
  read as the glob * (unreadable ones refused); negates() for a lone !(; time -p -- skipped.
- Rounds 1-22 done (code-review medium + fresh Opus each). Round 22 (rerun after the reboot):
  one command_position() for !(..) and f@() (past function NAME, coproc NAME {), a pattern
  program that may name claude or tmux refused (cl?ude, {claude,x}, @(claude)), //proc in
  needs-you r, xargs -n read as strtol reads it. Pre-existing, left: under extglob a
  command-position !(x) is a pattern program (main misses it too).
- Round 23 (code-review medium + Opus): pattern programs read as bash reads them (brackets,
  braces, nocaseglob) wherever a program may stand (wrappers, find -exec, xargs, parallel, -c,
  eval); lead() reads for NAME do / select NAME { / case past leading keywords for every check
  (closes a hole on main: `for x do CMD` hid CMD), loop_vars() and case_word_done() share it
  (fixes 12-09 friction: `do case "$f" in` arms read as programs). Left: watch (#812).
- Round 24 (code-review medium + Opus): a keyword after an assignment or redirect is a command
  name (X=1 case a in; .. | cmd: the pipe stays a pipe); glob arguments behind wrappers and
  eval are no program; caps keep the pattern check linear; find's {} in an -i suffix judged;
  HOME/IFS matched as words; -f /dev/null is no stdin. Routes left on #812 (stored commands,
  editors, sed from a variable).
- Round 25 (code-review medium + Opus): shell_code() (-lc, -c --, under find -exec), eval's
  words joined, literal here-strings to a shell, flock -w, parallel's option table; case opens
  patterns only when bash reads it as the keyword (no quoted word, redirect or heredoc before
  it, no time after a pipe or a second -p), esac) closes a $(..); exec -a NAME read exactly
  (the bare-option guess refused uv run --frozen pytest tests/*); read -raHOME.
- Kept on purpose: a glob or "$f" before sed's -- is refused (a file named --expression=1e..
  would be an option, CWE-88); the message names the fix (-- before it).
- Round 26 (code-review medium + Opus): eval read both joined and word by word; shell_code
  takes + options and options after -c (bash -c -e CODE); flock -c, script -c, su -c, env -S
  command strings; parallel's inputs judged as words to a known command; a here-string is
  code only for a shell reading stdin; -p takes a value only for uv; the fallback reader
  keeps built words, substitutions and redirects. Pre-existing left: #812 (strace, ltrace,
  unshare, busybox), #815 (sed y), eval of a value from a command's output (documented).
- Round 27 (code-review medium; its Opus reader died in the 12-09 shutdown): here-strings to any
  runner (crontab past its schedule); sudo's own valued options (WRAPPER_OWN_VALUED); command
  strings in a cluster (-iS..) or a getopt abbreviation (--comm=, env --s); flock/env scans stop
  at their program; runuser/setpriv/nsenter are wrappers; eval reads joined plus each built word.
  parallel/xargs inputs checked against real GNU parallel 20261122: data only when the command
  is one simple command whose program runs no word it is given (RUNS_ARGS) and no -I/-i/--replace/
  --rpl/uq/{} first (parallel_inputs_data); a pipe into any other parallel or xargs runner refused.
- Round 28 (code-review medium + Opus; reader ran probes via scratchpad r28/bx_safe.py, temp HOME):
  fast path catches sed before a redirect and stops at ; | & when the raw command has no quote
  (sed .. && echo: 86 ms -> 3 ms); env -S's \_ splits; launched() reads find -exec xargs sed and
  xargs find -exec sed; xvfb-run's valued options; bare | xargs is data; flock/env options read as
  getopt (option_width: bundles, abbreviations, flock --); xargs -I{} into a command string is
  code; parallel bundles letter by letter; {= =}/--rpl/--parens refused. Kept on purpose: a
  $((..)) in a sed script stays unreadable (a digit after s is the delimiter). Pre-existing routes
  from the code review commented on #812.
- Round 29 code-review half: the narrow fast path only when no >& <& &> >| (redirects spelled with
  & or |); flock's lock path never read as an option; {= =} checked before ::: only; one
  long_prefix() for getopt's prefix rule, one launch_starts() for xargs/find. Kept: xargs -a FILE
  and < FILE are data by policy (a file of commands is the sanctioned route). Opus half pending.
- Round 29 Opus half: B1 = the code-review's fast-path bug (fuzz 2809: 179 holes -> 0). One getopt
  reader per wrapper (shellpath WRAPPER_GETOPT: valued letters, long names, operands; long_prefix
  and option_width moved there) for effective_index and shell_code; env -S split as GNU splitbuf
  (env_split); an xargs program from an expansion is code; --plus and PARALLEL= refused; a shell,
  xargs or parallel under find -exec gets the stdin/pipe/parallel rules. Nit left: nested
  find -exec chains of 2500 run 3-6 s (main 0.5-1.6 s), under the 15 s timeout.
- Round 30 (code-review medium + Opus): env -S read on past its string as an env command
  (env_s_texts, cmd_string); uv/uvx rows from their --help and PARTIAL_WRAPPERS (any sed behind
  uv judged); sudo -R; poetry/pdm/hatch/rye/uv tool run; uv -q run; a built find start point
  drops `sure`; one launched_segs() gives every program find, xargs or env -S launches the stdin,
  pipe and parallel rules (here-string carried, at most 16, else refused; perf back near main);
  shellish() for {sh,} and /bin/s?; PARALLEL set any way; a find -exec shell reads its
  here-string and heredoc as code. Kept: find * (a glob start point) stays allowed.
- Round 31 code-review half: env -S launches carry the here-string (and leave it out of env's
  later words); PARALLEL counts only when set (assignment, export/read/printf -v); -J/--profile and
  PARALLEL_HOME refused; one launcher budget (32) per command; analyze's `found` comes from
  launched_segs; shell_code reads env -S through env_s_texts. Not bugs: herestring is a property;
  find * decided; uv's any-sed rule documented and tested. Opus half pending.
- Round 31 Opus half: uv/uvx take long options by full name (EXACT_LONG: clap; --upgrade was read
  as --upgrade-package's prefix); env under find -exec or xargs is launched; an xargs child reads
  /dev/null (pipe and here-string dropped) unless -a; a built here-string into xargs/parallel is
  unread input, and no argument of xargs's; a pattern shell ({sh,}) reads its here-string as code;
  find_built_option() keeps sure off only for an expansion-led start point with a list after it
  ("$PWD", ./"$d", one "$d" stay allowed); only the first env -S is read (the rest stand in its
  later words: 16 behind xargs 17.6 s -> 0.05 s). Fuzz 2767: 0 holes.
- Round 32 code-review half (all 6 fixed): launches_runner() looks down every level (find -exec
  env -S 'bash -s' <<< ..); any here-string or heredoc into an xargs/parallel that runs its input
  is unread (xargs unquotes by its own rules); only bare $PWD/${PWD}/$HOME/${HOME} exempt a find
  start point; ${PARALLEL=..}, ${PARALLEL:=..}, for PARALLEL in; -J/--profile only among
  parallel's own options (parallel tar -cJf passes); the launcher budget resets per command.
  Live case from Heph 12-09 (s/// replacement with ; and needs-you words) pinned as allowed.
- 12-09 ~15:00 Personal at 92%: Heph moved further rounds to a RIT worker. Round 32's Opus
  reader was stopped unfinished. PR #823 opened with the open findings listed.
- Next (RIT worker): round 32 again (a fresh Opus reader with scratchpad r28/bx_safe.py-style
  sandbox, temp HOME; /code-review medium), fix, repeat until clean; then merge on green and
  refresh the needs-you root-install line (docs/fleet-guard.md: #787 + every #808 change).
- Verify: `python3 -I fleet/guard/test_guard.py` (1903 cases), `python3 -I fleet/guard/test_sed.py
  2500 SEED`; mutants: .scratch808/genmut.py (local, untracked; run from fleet/guard with
  `python3 -I ../../.scratch808/genmut.py ../../.scratch808/mutants.txt`) writes the #808 block,
  399 names run via GUARD_MUTANT_ONLY under `fleet heavy` (12-09 full run 789 mutants, survivors fixed;
  differential seed 709 and superset clean).
  Round reports and the PR draft: .scratch808/review-r*-opus.md, pr-body.md.
- Next: rounds until one comes back clean (code-review medium + fresh Opus); then the PR
  (engine:opus, assignee ajbarea, links #808 and #765, draft in .scratch808/pr-body.md);
  merge on green; needs-you line for AJ's root install (docs/fleet-guard.md, one paste:
  #787's and every #808 change need it); friction.md cleanup; queue.md line; `fleet done`.
## Landed 12-09: #817 the band's light from behind every figure (PR #818)
- One `--rays-x` on `.card header` places the rays, the glow and the fade mask: 82 px seated,
  `--stand-w / 2 - --stand-out` on a full stand card (cast 100, Heph's hero 165); the fade
  reaches --under-text 21 px before the text at any width. Test: fleet-style #817.
- Installed 12-09 11:03 from 38c34eb; live wall at 1920 measured rays = figure middle.
- Left by design: the arrival burst sits 5 px right of the figure's middle (animation unchanged).

## Branch feat/fleet-trace (#702, fixes #627): `fleet trace`, resumed 12-07
- fleet/trace.py (stdlib, read-only) merges every fleet log into one timeline for a session,
  name, PR, run id, unit or commit; `--failures` folds repeats into one incident per cause.
  Writers carry the joins: TRACEPARENT per unit of work (lib.sh), flog stamps trace/span/
  parent span and caller_session; launch.sh drops TRACEPARENT/FLEET_RUN_ID before the
  launcher (#627); delegate refusals log their test and inputs; headless job trace ids.
- 12-07: rebased on main 422bdfd; narrowed secret keys; local shorthand times; word-cut names.
- 12-08 round 1 (Opus reader: 2 Blocking, 5 Should-fix) all fixed: delegate usage errors log
  nothing (misc shard); one scrub hides secrets by key and shape everywhere; t() and install
  close #627 on every server start; fleet_start_unit gives a delegate its own trace (msg/stop
  rejoin it), the headless runner its job's; PR/run/commit grow by own ids; one CI red = one
  incident; launch + lib.sh trace tests; guard case kills "the walk's refusals dropped".
  Local: test_trace 39 OK, misc 147/0, launch 69/0, delegate 190/0, headless 187/0, shellcheck.
- 12-08 round 2 (3 Should-fix) fixed: a unit links by its own trace, never a parent's; each
  command a worker runs is its own run (#627); headless/delegate wiring tested (4 mutants killed).
- 12-08 round 3 (join-wider-than-unit x3) structural fix: Subject.how() classifies each line
  (own / caller / mention); only own lines contribute ids, a caller line only a unit it started;
  sweep test over every subject kind. Green heads join a PR (tested). test_trace 43 OK.
- 12-08 round 4 (2 Should-fix) fixed: units matched whole, never by prefix (headless:review-1
  vs review-12, run 4683); an unread GitHub attempt is said and the run stops there; the job's
  own session joins by its unit record (tested); more credential keys. test_trace 46 OK.
- 12-08 round 5 (ceiling; 4 Should-fix) fixed structurally: a line with no caller adds no
  session (sweep); one gh() helper for all five calls prints gh's reason; an unread attempt is
  its own incident at the run's start; one KEY=value rule for text and fields (differential
  test). test_trace 49 OK; --failures over 168 h ~5.0 s.
- 12-08 redaction loop (rounds 6-13, a fresh adversarial Opus verify each): scrub() rebuilt as
  span collection on the original text (token shapes, dotted-run JWTs, KEY=value pairs from
  every separator, flags) merged once; keys judged normalized; linear on any 200 KB input;
  0 regressions vs the round-4 head on 338k generated + 60k JWT cases; v9 verify clean.
  Open (round 4 leaked them too) are on #702. test_trace 57 OK.
- 12-08: squash auto-merge set on #804 (merges when the required checks pass). GitGuardian's
  non-required check is red on the PR's earlier commits (synthetic test passwords; the final
  file builds them at run time); triage asked in needs-you.
- Next (after the merge): `fleet install` from main, then launch one worker and check a phylax
  denial's trace_id equals its launch line's worker_trace (techne#539's live check).

## Landed 12-08: #770 rotation follow-ups (PR #805)
- fleet schedule: a send runs in its own session; on timeout the group is killed. Past
  deliver_now's `FLEET_SEND_MARK` (written once tmux has the text) it is `timeout`, not resent;
  before it `timeout-unpasted`, held and resent.
- `orch_crons_of`: fids reserve every clean base first, then `-2`, `-3`... by raw-id order.
- `heph_move` and `fresh` read their stamp before any lock wait; heph_move re-checks with `killable`.
- Hooks take exactly `heph`; `fleet headless` refuses `orch_name` names; a face's name sets the voice.
- Rotation mark field 7 HELD: stints add up to `ROTATE_HOLD_S` in all (service and `rotation_hold`);
  a compaction keeps a standing mark for the session. Follow-up: #803 (keepalive send timeout).
- Verify: `python3 -I fleet/test_schedule.py`; shards resume, brief, accounts, launch; hooks suites.

## Landed 12-07: #783 Heph's backdrop keyed once (PR #800)
- key.py keys the grey backdrop once from all 62 frames (continuous matte; exits 1 when a
  frame step moves a key past 0.15 x the take's change + 0.1). Rebuild: `scripts/idle/build.sh
  TAKE.mp4` (take = fleet-briefing review/heph-idle-vids/loops/heph-idle-take1-square.mp4,
  sha 05875c7c): one bit-exact decode, key, compose, ratchet.py (backdrop-take.sha256,
  backdrop-still.png, backdrop-keyed.png must match; IDLE_RATCHET=take|reset), encode, check.
- CI job `idle-loops` (in the gate): test_key, test_check_backdrop, test_ratchet,
  test_check_main, test_mutants (60 mutants; every guard in the scripts' syntax tree needs
  one), then check_backdrop.py on the shipped loops and posters.
- Live AFTER check at 1920: fleet-briefing shots/2026-12-07/klepsydra-783-heph-backdrop/
  (scratch live.py flips prefs.json phone_wall for the 8318 server, then restores it).

## Last landed (12-05)
- #388 fourth slice + cast (#790, 65031ec): every Kourai character stands whole over its card
  (theme key `stand` [aspect, hx, hy]; `<face>-stand.webp` 440 w / `-stand-1x.webp` 220 w from
  cut-portraits.py), over the card's top and left edges, text beside it (`--stand-w`). Heph's
  loop at AJ's 350 framing (since #783 built by scripts/idle/build.sh); his card spans two columns at 350 px unless that
  leaves a hole (wall.js `leavesHole`). Crew marks moved to the epithet's end; a needs-you tool
  name wraps whole after `_ - .` beside a figure. A/B at 1920: CPU within noise, GPU ~+1.5 pts,
  0 dropped. Harness: C:\Users\ajbar\klepsydra-perf\idle388-overflow (all.sh, ab.sh, live.ps1).
- #776 (#787): the fleet guard resolves every path where bash would (`fleet/guard/shellpath.py`:
  lexer, per-scope cwd/OLDPWD/env, && chains, loop and function bodies, links); writes under an
  unknown folder refused however spelled; refusals logged as `fleet.guard.refused`; install copies
  shellpath.py. Tests: `python3 -I fleet/guard/test_paths.py` (table + generated), ~70 mutants.
  Deferred (main misses too): `HOME=X; ... ~/path`, `HOME=$PWD`. AJ's root install pending.
- #773 + #775 view part (#789): `view_follow OLD NEW WHY` (fleet/lib.sh) moves every tmux client
  to the new orchestrator on retire, launch, handoff resume, recover and pane death; logs
  `fleet.view.moved` / `fleet.view.stuck`. Live 12-05 16:20: moved %106 -> %108 on rotation.
  CI fixture needs TERM=xterm-256color on the test attach (runners set none). #775 stays open
  (guard refusal log landed in #787; `fleet log --around` left).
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
  `"idle": [x, y]` in the theme; made by `scripts/idle/build.sh` (key.py + compose.py).
- #716 (142fdea): `build-windows.sh` refuses a stage that `rsync --delete` would destroy.

## Next
- #388 next: slim done/dim cards still show the half figure (stand only on full cards);
  shared `onRest` helper with a sweep test; other characters' loops; working and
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
