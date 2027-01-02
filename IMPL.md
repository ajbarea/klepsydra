# IMPL: klepsydra main

## Branch headless-stop-all: one command stops every agent and keeps them stopped
- **Slice**: `fleet stop --all [WHY] [--dry-run]` and `fleet start` (`fleet/stop.sh`); the stop file `$FLEET_STATE/stopped`; one reader a language (`fleet/stopped.sh`, which `fleet install` also copies beside the launcher, and `fleet/stopped.py`); a check in every program that starts or wakes an agent; one doctor line.
- **Rule**: the file counts by being there. A record goes before the check in a starter, and the file goes before the look in stop, so one sees the other. `launch.sh` asks again under `.launch.lock`, which stop takes once, and again whenever it had to write the file anew. No reader, or a folder that cannot be looked into, means stopped.
- **An agent** is what the fleet has a record of, compared with what runs now: a pane whose start command names it (`KLEPSYDRA_AGENT=… KLEPSYDRA_SESSION=…`) and whose processes have those variables (`runs_agent`), or a row whose session runs there; a headless runner or its scope; a delegate's runner (`runner`, `runner_start`, `unit` in its meta.json, new here), or its lane by the process on record. An environment that does not read: the window stays, exit 1. Only scopes of that agent's own name are stopped.
- **Who**: the caller is read from the processes above it, not from its environment; names that the tmux server itself carries say nothing (`agent_names`), and no starter of a server passes them on. The orchestrator's call goes on in a scope of its own (`on_its_own`), since it ends him.
- **Kept**: `stopped.last`, for the reason in `fleet recover`'s briefs. klepsydra#907 (`fleet hold`, services) is untouched: no service is stopped or held here.
- **Verify**: `python3 -I fleet/tests/test_stop.py [--mutate]` (sandbox), `bash fleet/test_keepalive.sh`, `make test-headless`, `make test-launch`, `make test-delegate`. Never run `fleet stop` on the live fleet. Proven by hand on real systemd scopes with a scratch state and server.
- **Review**: round 1 (fresh Opus, a3a039a6, the whole): no Blocking, 4 Should-fix (a running CI triage stayed; a scope that is stopping counted as gone; an unread record hid its job; a detached worker counted as a terminal), 2 Nits. Round 2 (another): 2 Should-fix (a worker named `stop-…` had the stop's own scope name; a triage past its time left its claude), 2 Nits. A third read of those fixes: 1 Should-fix (a scope told to stop was not asked about again once its pane had gone). All fixed but one Nit, each with a test and a mutant.
- **Left**: a headless job whose `job.json` does not read and whose runner was killed outright is not seen, should its scope still hold a process. A print-mode delegate started by the version before this one has no runner on record until it ends (15 min at most).
- **Round 4** (fresh Opus, f933bf1c): 4 Should-fix (a server started from a Claude shell made every window an agent's; a window that only names an agent was ended; `ci_watch` raised when `ci/` takes no file; finished delegates cost a question each), 3 Nits (the stop file gone in the middle; a stop that meets `fleet start`; no test for the pid check and HUP). All fixed, each with a test and a mutant. The sweep added two: a lane is the process on record, and a launch that never lets go of its lock is a doubt (exit 1).
- **Round 5** (fresh Opus, 8a773fc8): 1 Should-fix (the file gone in the middle, and a slow launch that asked meanwhile: the stop said stopped before its window opened), 1 Nit (no test for the session id in `runs_agent`). Both fixed, each with a test and a mutant.
- **Round 6** (fresh Opus, d0572319, the whole): 1 Should-fix (an agent that outlived its tmux server, or a recorded session elsewhere, was neither ended nor named: `look_loose`), 2 Nits (a scope that holds the tmux server was stopped with every window in it: `spare_server`; the launcher was installed before its reader). All fixed, each with a test; the first two with mutants.
- **Round 7** (fresh Opus, 03f03e93): 2 Should-fix (round 6's search compared the launch's session id with a record that follows `/clear`; a tmux server that hangs hung the stop before its file), 4 Nits. Now `launched` reads the process itself (`--session-id` and `KLEPSYDRA_SESSION` agree, docs/faces.md), whatever the records say, and `t` has a limit and a reader with one. Left: a delegate whose scope holds the tmux server gets KILL with no TERM.
- **Round 8** (fresh Opus, 23bee756): 1 Blocking (round 7's scan of /proc took the agents of every fleet: a stop in a whole test environment ended the live ones), 1 Should-fix (who calls was asked of tmux before the stop file, so a hung server held the file up for 17 s and cut his own call short), 3 Nits. Redesigned, not patched: an agent is of the fleet whose tmux server it was started in (`server_in`: `TMUX` in its own environment, the whole path, and the same mount namespace, since a sandbox has a /tmp of its own), and `agent_names` reads that too, so a terminal's call and his ask tmux nothing before the file. An agent outside its pane whose environment does not read is a doubt now. Found beside it: `fleet start` used the limit for tmux before it was set. Left: one who took over by hand is still known through tmux, so with a hung server his call is refused; a hung server's own scope is not spared (its windows are dead anyway).
- **Round 9** (fresh Opus, b793199d): `stop.sh` clean. 1 Should-fix (a second mount namespace, which one test makes, is not permitted inside bwrap on GitHub's Ubuntu: the job's setup step now tries just that, and lifts the limit there), 2 Nits (one process named twice: fixed; a test's unreadable stand-in, seen from the host for seconds, may be named by a real stop: left).
- **Round 10** (fresh Opus, 0d89af71, the whole): no Blocking. 1 Should-fix (a CI triage that the stop ended was "failed" for good; it is "waiting" now, and tried again after `fleet start`), 2 Nits (an interactive lane that outlives its tmux server is not seen: klepsydra#1348, left; the pull request's numbers).
- **The red doctor shard** was this branch's: `HOOK_COPIES` has its first file from `fleet/`, and the `#244 nit` dry-run case counted each one as missing from a copy of `fleet/` alone.
- **Locks**: `.stop.lock` is held by a stop, and by `fleet start` for a moment; `.start.lock` tells the two apart.
- **Next** (#1344): a fresh Opus reader reads the round's changes until clean, then one read of the whole; then the orchestrator's install. Never merge from here.

## Branch feat/big-finish-1314 (#1314): medals with a clear price, a live count, and a finish worth a perfect solve
- **Slice**: `medals.js` has the one list of marks (Olympian, Gold, Silver, Bronze); the bar, Goals, the words and both pictures ask it. `finish.js` has what the two shows share: when the medal lands, how much more each medal gets, the beats. The frame (`box.js`) owns the count, Goals, the row at the end, Try again and Show me; a game gives it `count`, `demo()`, `settle()` and, if the medal lands over its board, `medalAt`.
- **Decided**: the first three boards have no medals, they teach. Goals stands in the strip under the board, so it covers nothing and can stay open; it is open on the first board with medals, once. Restart and Try again begin with no hints, undo brings them back with the board; a hint is never taken back with its move. An Olympian gets no Try again.
- **Hints**: `hints.js`. What a hint showed is kept beside the count, so the same one costs once, whatever came between. A hint alone can be restarted. No medal is promised that the hints have put out of reach.
- **Where the keys go**: `home()` in `box.js`, one rule: the way on at the end of a board, else the board's button, else the box itself, from which what comes next takes them.
- **Finishes**: Pour, the quiet mock: its medal lands beside the word. The other laid it over the jars and hid what had to stay. Escape, the sea: it fills the basin, higher for a better medal, and an Olympian's dolphins leap out of it. Rings are kept under a tenth of white's light, so one that passes is no flash.
- **Sounds**: krotala, drum and organ in `samples.js`, made while the page is idle. The organ is for an Olympian alone; #1313 may use it for a month and a year, whose shows must be larger than these.
- **Daily boards**: `pour.rs` holds the shortest answer of each day of 2026 to 2030 against a search that tries every pour.
- **Verify**: `node --test src/games-*.test.js src/guards.test.js src/ui-parts.test.js`; `cargo test -p klepsydra-fleet --lib pour::`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_games_browser.py --part K/4`. In the suite the board's picture is `.box-play > canvas`: a medal is a canvas too.
- **r1** (`/code-review medium` and a fresh Opus reader, 952249bb): 0 Blocking, 4 Should-fix (S in the last move's flight, a medal promised after a hint, a hint alone without a restart, G on a cleared board), 7 Minor; fixed. The author's own check then found a splash after a skipped show.
- **r2** (fresh Opus, 710ef5d3, the fixes): 2 Should-fix, both where the keys went after the fixes of r1, now one rule; 4 Minor; fixed.
- **r3** (fresh Opus, 21b5aa3f, the fixes): 2 Should-fix, again the keys: after the last stream is sent once the end is shown, and R under Goals on a cleared board; 2 Minor; fixed in `relabel`, `standing` and `uncover`, which now ask `home()`.
- **r4** (fresh Opus, 1c80958d, the fixes): 1 Should-fix (U or R lit a stream for a player with the mouse: `parked` now tells keys that wait for a button from a press beside one), 2 Minor (a held Enter after the pause, three fixes without a check); fixed.
- **Play-tests** (three fresh agents, 1c80958d): thirteen points, nine fixed, four answered in the pull request. A turn of the phone goes on with Show me, Undo there only ends it, and Pour says what a hint cost.
- **r5** (fresh Opus, 63d8ff69, the fixes and then the whole): clean; 2 Minor fixed: `parked` ends when the keys leave (`focusin`), and the smallest screens are tested with the widest words. Those words then broke 667 and 740 px wide, and a sweep of every width 908 to 944: one row on every low screen, and no hint count up to 780.
- **Next**: the orchestrator's review of the pull request. Never merge from here.

## Branch feat/daily-calendar-1313 (#1313, part 1): a calendar of Pour's daily boards, and every solve kept
- **Slice**: `days.js` keeps the solves and knows the dates, `calendar.js` shows a month and the year's shelf, `vessels.js` has the twelve vessels. The frame (`box.js`) opens the calendar for Today in Pour and keeps a solve the moment the last pour is made (`keepDay`). Escape's Today is as it was.
- **Where a solve is kept**: IndexedDB `klepsydra.box`, store `days`, one record per [game, day]: `moves, fewest, hints, way, on`. Strict durability, and each write joins what is there in one transaction (`joined`: the better solve, whatever the order). localStorage `klepsydra.day.<game>.<day>` is written first and goes once all it says is in the database (`both`); what both refuse is tried again every 20 s. Measured: Chromium writes localStorage 5 s after a change at the earliest and 60 times an hour at most, so a solve there was lost to a stop 20 s later.
- **Half-played boards**: store `half` and `klepsydra.half.<game>.<day>`, the same way. Of two, the further stays, unless one goes on from the other (`stays`, `at`, `from`). One whose pours only go the way of the kept solve (`retraces`) takes no other's place: that is read from its pours, since flags for it failed in three review rounds. A window that writes over another's entry keeps that one's day first (`spare`).
- **Shape**: a game's name is in each key, and joining is the same in any order, so Escape's year and a second device need no other form.
- **Look**: the vessel beside a clay tablet with a hole for each day (a parapegma). Not chosen: the days on the vessel itself (not to be read on the narrow ones), and the year first (no room for medals on a phone; it became the shelf).
- **The brim**: a month stands at 0.85 of its vessel until the last day, which goes to the brim (`heightOf`). Full, it simply stands full: the finish is part 2.
- **Verify**: `node --test src/games-*.test.js src/ui-parts.test.js`; `cargo test -p klepsydra-fleet --lib pour::daily`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_games_browser.py calendar_days calendar_kept calendar_before calendar_clock calendar_sizes`.
- **Done**: part 1 is built. Review rounds 1 to 5 and a last look (clean on fcd4a954; its three Minor points are fixed in a5f7f35e, and after that only a test was added), play-tests 1 (lose a solve), 2 (a half-full year) and 3 (a newcomer on a phone), with their points fixed. Box suite 1522/0, phone suite 985/0, wall cases 108/0; each of 63 breakages turns a check red. #1347 is merged in.
- **Next**: the pull request of part 1, #1355 ("Part of #1313"), waits for its CI and for the orchestrator's review and merge. Then part 2, when the orchestrator says so, on a new branch: the month's and the year's finish with `finish.js` and the organ, the prize amphora and the note. Never merge from here.
- **Drafts outside the repo** (`/tmp/claude-1001/s/783627649554/scratchpad/`): `brief/pr.md`, `brief/lessons.md`, `brief/review.md`, the breakage runner `live/mutants.py`, the recorder `live/clip.py`, the opening time `live/open.py`, the play-testers' kit `play/pt.py`.

## Branch ci/games-parts-1341 (#1341): the games' browser suite in parts, in CI jobs of its own
- **Slice**: the phone job ran the phone suite and then the games, and was cut at its 30 minutes. `phone` is now the phone suite alone; the games go through `job` in `scripts/ci-gate-browser.sh` as four jobs, `games 1/4` to `4/4`. No case changed.
- **Shared loop**: `browser_suite.run_cases` runs the cases of the wall, rooms and games (time, a raise, a case that checks nothing, pages closed), in place of two copies and none for the games, where one raise had ended the run.
- **Order**: `someone_asks` leaves three sessions asking, and `every_size` came next and cleared them. In a part another case comes next, so `Table.calm` serves the calm fleet before each case.
- **Decided**, from 14 jobs on GitHub's runner ([run](https://github.com/ajbarea/klepsydra/actions/runs/53134526997), the 26 cases at 72bd41a9, the same four parts alone, in pairs, all at once): one part a job. Alone: 8 of 8 green, processors 51 to 73 % busy. In pairs: the median case 1.5 times as long, 1 of 4 jobs red. All four: 2 of 2 red. The times on file are from the eight jobs with one part.
- **Cache**: all jobs of `browser.yml` share one Rust cache key (it names the job id, not the matrix); the phone job alone saves it, on main.
- **Verify**: `python3 -I scripts/test_browser_suite.py`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_games_browser.py no_motion menus`. 17 mutants of the script, the workflow, the loop and the list of cases are all caught.
- **r1** (fresh Opus, f121e53b): 0 Blocking, 1 Should-fix (a games part that hangs no longer named its case: `run_cases` now prints a case's name as it begins, for the wall and rooms too), 1 Minor (1.4 was the sum, not the case); both fixed.
- **Next**: CI on the pull request, then the orchestrator's review. Never merge from here.

## Branch fix/card-cut-1307-b (#1307, #1309): a cut message on a card ends in "…", and Answer stays readable
- **Slice**: takes the place of #1330 (Copilot's two rounds). Its Answer commit is kept; the cut is done again from main.
- **Rule**: the hook keeps 601 characters (`PROMPT_CHARS`), one more than a card shows (`KEPT_CHARS` in `src/fleet/model.js`). That one there means: it goes on. `preview` takes the last sign off, goes back to the end of a word (40 characters at most, so an address stays), and ends in "…". Only the drawing cuts; the stored text stays an exact start of the whole.
- **Known again**: `shows` in `chat.js` gets the stored text and whether it was cut (`message`/`messageCut`, `asked`/`askedCut`, `raw`/`rawCut` of a carried one), never a guessed length.
- **Records of the hook before**: 300 characters with the whole beside them. `session.rs` sets `cut` on them, or 31 of 32 live cards would have lost their way to the whole text at the install. A prompt had no whole beside it: one of just 300 counts as cut, and today's hook puts `whole` beside a whole one of that length. `TEXT_CHARS` in `reply.rs` (keryx's mark) follows the hook, and a test reads the hook.
- **Measured**: the largest card shows 398 characters at 1920 px and 516 at 2560. A snapshot of 16 agents: 25.8 to 35.4 KB with long prompts and replies, 30.8 to 45.3 KB at the most. The hook: 57 to 64 ms of processor time before and after, no difference past the spread. 16 cards drawn up: 0.7 to 1.0 ms.
- **Verify**: `node --test src/*.test.js`; `cargo test -p klepsydra-fleet`; `bash hooks/test_fleet.sh`; `python3 -I hooks/test_kept.py --part=K/3 --mutate`; the browser cases `session_view chat_keeps_its_place chat_markdown_350 chat_markdown_1920 tooltip_cut card_preview_capacity needs_reflows_at_every_size`; the phone suite.
- **Review**: round 1 read 58e08ce3 whole (one Should-fix, the earlier hook's prompts; fixed), round 2 its fixes at baaae41d (clean; three nits fixed in 3717f8a0, each with a test that goes red without it).
- **Left**: a card that runs out of lines is cut by the browser, maybe inside a word (#1337). 600 characters and then only white space get a "…" too many.
- **Next**: CI on the pull request, then the orchestrator's review and install. Never merge from here.

## Branch feat/meter-resting-1274 (#1274): accounts that are out rest at the end until their reset
- **Slice**: an account whose every lane is spent leaves the row for a small group at its end: its mark and when it is back, the first back first. The one rule is `backOf` and `restingLast` in `src/gauge.js`; the docked bar and the stacked form (`shownChips` in `chips.js`, `syncChips` in `chipview.js`) and the phone's rings (`restRows` in `phonebar.js`, `syncEntries` in `gaugeview.js`) all ask it. `src/fleet/groups.js` is the new shared part: rows that move between lists, the same element, a glide.
- **Decided**: no timer. A window past its reset is not spent (`evaluate`), so the redraw each 15 s brings the account back. Resets are compared by the minute and ties keep their order, so a reading never moves an account. `toChips` keeps its order: Settings' rows and a portrait whose agent names no account (`dockKey` on `allChips`) stay where they were. Dimmed by ink, not by opacity. An account that is out by an old reading still rests until its reset; its age is in the hover. The phone has no hover, so its group keeps every ring.
- **On every draw** nothing is measured or written unless a row changes lists: DOM writes in 30 s at rest are 1121 on main and here.
- **Verify**: `node --test src/gauge.test.js src/fleet-groups.test.js src/fleet-chips.test.js src/fleet-chipview.test.js src/fleet-phonebar.test.js src/fleet-palette.test.js`; `scripts/test_accounts_browser.py out_rests_at_the_end out_comes_back_at_its_reset out_glides no_account_portrait_stays out_reads_in_every_palette`; `scripts/test_wall_browser.py strip_words_keep_their_ink`; `scripts/test_phone_browser.py`.
- **r1** (fresh Opus, 13e2f1d0): 0 Blocking, 2 Should-fix (a bystander's portrait lost the focus; the full-strength check could not fail), 4 smaller. All fixed, with the group's line that swept in from the right, which the clip showed.
- **r2** (another, 985a7cc4): clean; 2 Minor, both fixed (the group's key could be an account's id; no test saw the phone's list go).
- **Left**: a browser with no `moveBefore` (Safari, before Chrome 133) still loses the focus when a row passes it; the phone's rows take none. The window takes its new width at once, so a row that glides in from beyond it is cut off for part of 280 ms.
- **Next**: the pull request's CI, then the orchestrator's review and install. Never merge from here.

## Branch feat/game-sounds-1316 (#1331, #1325, part 1 of #1316): the first three boards first, real water and clay, no free help
- **Slice**: one commit each. The lock: a game's other boards open once its first three are solved, in Pour and in Escape, with no way past. The sounds: water, clay and a climb of chimes. Escape: only Small shows where a stream would go.
- **Lock** (`box.js` `locked`, `refuse`, `locks`): one test, `own.lessons < LESSONS`, on tabs, keys, Menu, `deal`, `turnTo` and the board a reload opens. What was kept of the other sizes stays. On a phone Close stands 12 px from any other button.
- **Sounds** (`samples.js` makes them, `sound.js` plays them): bubbles at Minnaert's pitch and the air of the jar as a pipe; struck clay as modes that die away. One take of each of 13 is made while the page is idle, begun by the first sound heard; one that is not ready is made after the move. Each take is heard once. A board with n jars takes the last n of `CLIMB`. The finish plays the same notes, but never fewer than four (`FINISH`), so the first three boards end on the whole chord.
- **Escape** (`escape.js` `look`, `met`): on Middle, Large and Today only the stream lights up; after a bounce what stopped it stays marked until the next move, wherever the pointer goes (`mark` in the scene). `spent` takes "Clear the board" away with its place kept.
- **Verify**: `node --test src/games-samples.test.js src/games-sound.test.js src/guards.test.js`; `scripts/test_games_browser.py first_three close_alone asked_sounds loudness escape_no_peek escape_board day_board`.
- **Seen**: three fresh players solved a Middle and a Large board by looking alone; none sent a stream at random (#1325).
- **Review**: round 1 (fresh Opus, def3fbd0): no Blocking, 5 Should-fix, 5 Nits. Round 2 (another, 35741558): 2 Should-fix (a refusal broke the strip of a phone on its side; the wait for the frame had no test), 2 Nits. All fixed. Round 3 (another, 547668d6): clean, 3 Nits. After it the whole box suite found six tight spots (who waits stood 2 px from Close on a phone on its side; "Clear the board" is wider than the words it replaced), fixed in 87a29d80. A verify pass of that one (another Opus) found two more: the row at the end had a say in the card for who waits, and from 781 to 830 px on its side the bar ran off the edge; both fixed, each with a check that fails without it. The orchestrator read f0d52143: clean but for the finish of the first boards, fixed in 9ec5fda4 (four notes at least; `make pre-push` passed on it).
- **Next** ([#1338](https://github.com/ajbarea/klepsydra/pull/1338)): (1) push this branch once the CI run on f0d52143 has ended; the hook refuses before that. (2) In the PR's text, under Loudness: the finish never plays fewer than four notes, so the first three boards, with one to three jars to fill, end on the whole chord too (-19.2 LUFS, as on a small board); under Checked: all three play four notes in the browser with the app's own sounds, and all three checks fail with the floor taken out. (3) `fleet done` with the new head. The orchestrator waits for CI and merges. Never merge from here.
- **Left**: in Pour the row at the end moves 12 px when the score and a refusal have another number of lines (windows of 435 to 592 px); on a solved Escape board a refusal stays until something else unfolds there.
- Left to others: the lyre, the speaker button and Settings (#1316), medals and the finish (#1314), the calendar (#1313).

## Branch feat/pour-rows-1315 (#1315, #1318, #1319): two rows of jars, buttons that look like buttons, sound that plays
- **Slice**: the owner played Pour full screen. Never more than five jars in a row (2 by 3, 2 by 4, 2 by 5), the guests beside them on a wide screen, one look for the box's buttons, a lost board that offers the way back and Restart, a pool in Agents too, and sound that follows the speaker. One commit each for #1318 and #1319.
- **Rows** (`scene.js` `grid`, `ACROSS`): a phone on its side keeps the largest jars. Wide (1000 px or more, 3:2 or wider, `games.css`): the guests stand in two columns; `pour.js` gives them the place of the jars (`--jars-*`), the shelves end beside them, and at the end the water falls over the shelf's end.
- **Menu**: `menu.js` places a menu in window coordinates, and the box's style pinned the same menu inside the header, so it was stretched from its left to the window's right and stood too low by the title bar. `menu.js` alone places it now; `end` puts right edge to right edge.
- **Pool** (`stillpool.js` `places`). PC: the Timeline's corner, and in Agents first in the bar, so no count moves it. It stands there only where the bar is the same without it (`barfit.js` `withPool`); else it is last on the page, and Auto leaves it its room (`wall.js` `standing`). Once out it stays out till the window's width changes (`poolOut`): bar and pool took turns for ever at 1020 to 1027 px. Phone: one for both pages, between Timeline and the gear (the owner saw it in the column of faces as an agent with no name); wider than 640 px first in the header, 44 px. Shut in another window than it was opened in, the box gives the focus to the one in sight.
- **Sound** (`sound.js`), reproduced in Chromium on Linux with a private PulseAudio: a context made with no output says `running` and stays silent after an output comes; no `devicechange` came. While one that lost its output lives, later ones are silent too. So once an output was seen there is no context without one, and the list of outputs is looked at every 2 s while the box is open, sound is on and there is none. Only Chromium's list is asked (`userAgentData`): WebKitGTK names no output at all. A list that cannot say counts as an output. Not reproduced on Windows, where the app runs.
- **Verify**: `node --test src/games-sound.test.js src/games-pour.test.js src/guards.test.js src/fleet-barfit.test.js`; `scripts/test_games_browser.py two_rows both_pools menus lost_board in_the_app`; `scripts/test_wall_browser.py work_icon_costs_no_row one_bar`.
- **Review**: round 1 read b2da7051 whole, round 2 its fixes (d8549f90). Round 2 found that the bar was measured with the pool at the foot, whose scrollbar narrowed it, and that one slow answer about the speakers could leave the game silent: the bar is measured with no pool (`data-pool="none"`), and `sound.js` has one question at a time (`ask`) and one place for its answer. Left: a plain window of 444 or 452 px whose cards already fill it gets a scrollbar from the pool, and the bar one line more. Round 3 read those fixes and the phone's pool (bfda1b5e): one Should-fix, a pool put out at a width was out there for good; fixed. Left too: on a phone's side at 667 px with someone blocked, the pool takes the room of "2 idle or ended" in the header. State: [#1334](https://github.com/ajbarea/klepsydra/pull/1334) is open, main merged in. Next: CI, then the orchestrator's review and install. Never merge from here.
- **The menu's wide case** needs a resize: opened at half width and again at full screen, main's menu kept its old left edge and was stretched to about 1,130 px. In a fresh window it is 210 px.
- `water()` keeps its sound: the new one is #1316.
- Left to others: loudness and music #1316, the finish and hover of Escape #1325, medal and pour count #1314, calendar #1313.

## Branch fix/say-orchestrator-451 (#451, part 2): the fleet names the role, not a character
- **Slice**: texts of `fleet/` and `hooks/` say "the orchestrator"; his note has the face's name from the theme worn; the state file is `ORCHESTRATOR.md`, and `HEPH.md` a link to it. Part 1 (the app's texts) is #1327; part 3 (kept values) is listed in a comment on #451.
- **The file** (`lib.sh`, from `ORCH_FILE`): `orch_file_state` names what stands at the two names, `orch_files` gives the readers one path or both, `orch_file_move` is the one move, run by `fleet install` before the cut-over. `orch_file.py` is the readers' rule for Python.
- **Decided**: a pull puts new scripts live before the install, so each reader takes the old name too. A service keeps old code until the cut-over, so the link has the file's own time: the old reader takes the link's (`stat` without `-L`). Two files: the older time counts for his messages, so one may come twice and none is left out. The install then says so and still cuts over.
- **Seen**: Claude Code 2.1.357's Edit and Write refuse to write through a link and name the target. `sed -i`, `mv` and `os.replace` put a file where the link was ([rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html)).
- **Kept values that reached a text**: `CI HEPH ...` in a wake, `Notes from athena`, `voices: heph`. They are turned into the role where they are shown; the files keep them. `fleet voices` takes `orchestrator` and `heph`.
- **Verify**: `bash fleet/test_handover.sh file|face|old`, `python3 -I fleet/test_orch_names.py`; `HANDOVER_MUTANTS='^(state file|asks|doctor: (two|a file not|a link)|install|python|note|record|wake|state|rotate):?' bash fleet/test_handover.sh --mutate`. `old` runs the scripts of 466f3afd against today's.
- **State**: round 1 (fresh Opus, 168a1091): 2 Blocking (`fleet voices orchestrator` saved a mode no reader knows; four old expectations), 2 Should-fix (three texts built at run time still said heph; `test_handoff.py` ran nowhere, #1328), 4 Nits. Round 2 (another, 31badcf8): 1 Blocking (two `ci-gate.toml` entries without `paths = ["**"]`), 1 Should-fix (the handoff mutants could not run), 3 Nits; and `test_ci_step.py`'s copy of `trace.py` lacked its new import. Round 3 (another, 4c4df987, the whole change): 1 Blocking (the new suite did not isolate itself), 2 Nits. All fixed; round 4 reads those last fixes.
- **Next**: CI on the pull request, then the orchestrator's review and install. Never merge from here.

## Branch fix/quiet-doctor-1262 (#1262, #1317): the doctor is quiet in a long command, and a successor hears of a refused report
- **Cause, #1262**: a reading is as old as its account's last API answer, and the doctor compared the newest reading of any account with the clock. A busy pane in a ten-minute command has no new answer, so nothing is missing.
- **Slice**: `usage_check` in `fleet/doctor.sh` asks, for each busy pane, its own account's newest reading (`fleet.json` holds both under one ordinal) and, when that is over 120 s old, `answer_by` in `fleet/lib.sh`: when the last answer in its transcript ended. Newer than the reading: a warning that names the pane and the account. No transcript, or one that does not read: unknown, a warning.
- **Decided**: an answer counts once 60 s old (`ANSWER_SETTLE_S`): the status line runs on events and each 30 s ([docs](https://code.claude.com/docs/en/statusline#when-the-status-line-updates)), and it brought the last answer of 52 real sessions in at most 36 s. An answer is several records of one id and counts from its last. Another engine's session has no such transcript: said, not compared.
- **After a `/login`** the card names the old account until the next prompt, so `answer_moved` also looks for the answer where the session's own file says it went. Only the wall counts as arrived: one that stopped reading the files is a fault, however new they are.
- **Slice, #1317**: `unread_reports` in `fleet/handoff.sh`: `--resume` prints each pending row of `fleet inbox` whole, its lines set in, and how to mark it read. It sends nothing.
- **Verify**: `make test-fleet FLEET_SHARD=doctor`; `bash fleet/test_handover.sh unread`; `HANDOVER_MUTANTS='^handoff: a r' bash fleet/test_handover.sh --mutate`.
- **r1** (fresh Opus, d6c6cebe): 0 Blocking, 1 Should-fix (an answer whose time does not read counted as none), 5 Nits. **r2** (another, 3f8ca921): 0 Blocking, 1 Should-fix (r1's `/login` fix let a wall that stopped reading pass), 2 Nits. Fixed, but for an answer still being written, which counts from its last part so far (7 of 29,139 real answers could be met so, for 21 s at most).
- **r3** (another, 22159190, the whole branch): clean; 1 Nit, left: after a `/login`, a damaged file of the session under the old account hides its good one, and the doctor warns until the next prompt.
- **State**: two commits, rebased on edc4a7bb (#1320; only this file met). Round 3 read 22159190; since then only tests (a `shellcheck disable=SC2016`, the session cards put back) and this file changed.
- **Passed**: the whole doctor shard (431, 0 failed); `make test-handover` (93, 0 failed); the 24 `#1262` checks; 27 mutants of the doctor part and 4 of the handover part, all killed. 19 of the 24 fail with main's `doctor.sh`, the other 5 each on a mutant. The check's time on live data, median of 11: 109 ms on main, 93 ms here, 176 ms when it had to compare every busy pane.
- **Replayed**: the three real warnings of #1262, from their transcripts: no busy session had a settled answer newer than the newest reading. Each account's own reading at the time is not kept.
- **Next**: CI on the pull request, then the orchestrator's review. Only tested, not seen live: a real missing answer, a `/login` in a turn, the resume listing. Never merge from here.

## Branch feat/escape-1000 (#1000, game 2): Escape
- **Slice**: a second game in the box. Streams lie on a square board, each a line of squares with a head; a tap sends one off the way its head points if nothing is in its way. The marked one, Arethusa, has to get out.
- **Engine** (`src-tauri/fleet/src/escape.rs`): the same number gives the same board. A stream is laid only if it does not close a ring of "in the way of", so every board can be solved and no search is needed: what has to go first is what is in the way, and in the way of that. Of 12 tries the most tangled is kept. The marked one has the longest chain among those that leave a third of the others alone; when nearly all had to go, there was nothing to find.
- **Page**: `escape-rules.js` (rules, hint, undo, `beside` for the arrows, `after` for where the keys go on), `escape-scene.js` (picture), `escape.js` (the game the frame asks). The name at the top left is a menu of the games; `keep.js` keeps each game's boards apart, Pour's where they were.
- **Decided**: one pointer target for the whole stream, a button on each head for keys and screen readers. A press shows the way out, the release sends it, a touch held half a second only looks. No tap that works is a mistake; the fewest streams earn gold dolphins, after the coins of Syracuse.
- **Players, round 1** (three, by pictures alone; newcomer, keys only, breaker on a phone): all solved every board they tried. Mended: the buttons at the end moved under the finger; "fewest" was learned from Score only, so the word says it; the third lesson leaves two streams behind; a hint's ring looked like the focus; undo left the focus elsewhere; the words of the end were one long line.
- **Players, round 2** (a newcomer, keys only): the word taught the newcomer that there is a best way, and they planned back from the gold one. Mended: on the day's board Close stood where "Next board" does (in Pour too); the buttons moved with the length of the word; a hint cost the gold unsaid, so the word says "Free with a hint"; arrows go to the stream beside, not to the nearest head; one sent off hands the focus to one it held back.
- **r1** (fresh Opus): 0 Blocking, 5 Should-fix (a hint after the end took the gold; arrows did nothing once she was free; a press held as the pause card came acted behind it; three checks that could not fail), 5 Nits (two streams that touch shared a water on a third of the boards); all fixed. It ran 66,000 numbers a size against a solver of its own, and 420,000 steps against plain rules: no difference.
- **r2** (another, on r1's fixes): 0 Blocking, 6 Should-fix, 3 Nits. Two came from r1's own fixes (with the last stream sent by key the focus stayed on the dialog; a finger that came down beside the streams left a way out drawn), and a press held as the box was shut still sent. Three were checks that could not fail or were missing. All fixed. The arrows reach a stream's neighbors, not every stream, so the list of keys names Tab. Left: on the day's board Close is where "Let all go" is on others.
- **r3** (another): 0 Blocking, 3 Should-fix, 3 Nits. The first wrong tap on a board lost its mark at once (the press took the focus, and the head's blur cleared what the pointer showed): `keyed` now says what the keys showed, and only that goes with the focus. A press held as the list of keys came still sent: the frame tells a game to `release` its presses at the list, at the pause and at the end. On small phones held sideways the end row left the screen; so did Close in the bar, in Pour on main too. All fixed, each seen to fail its check without the fix. Two things have no check of their own: a pen that leaves the board, and the guests brought up to date in `place` (one frame at most).
- **r4** (another): 0 Blocking, 2 Should-fix, 3 Nits. Half of a mark stayed on the board: the thin ring of the stream that shows was drawn on the kept layer too. And a press held as Close or "needs you" shut the box still sent: a browser tells of a dialog's end a moment after it, so the release of a press asks whether the box is open. Both fixed, and a mouse that passes over another stream leaves the way out of the one the keys are on. Left: below 600 px wide, on its side, the last line of the unfolded words is cut.
- **r5** (another, the last of five): 0 Blocking, 1 Should-fix, 3 Nits. The Symbols switch was kept but not drawn on Escape's board until something else drew it again (the second newcomer had said so). Fixed, and two ways a way out could stay shown: after a press let go under the list of keys, and after Enter on a blocked stream with the mouse resting on another. Each seen to fail its check without the fix. A last reader of these fixes found that the second took the mark of a finger's first tap when the keys were on that stream: what a key marks is now noted where the key is heard, in the head's own press. Then 80 random walks by mouse, finger and keys on two Middle boards: each tap left its own mark and every mark went; the same walk fails with the earlier fix put back.
- **Checks that a busy machine failed**: a tap is judged by the frames until the picture changes, and a still board by whether it comes to rest, not by milliseconds.
- **A tap lost now and then** in `escape_sizes` was the page: `lay` gave the board its place before the row of guests took room, so for one step it lay 37 px off (3 px in Pour). Guests are seated first now, and a check reads the board the moment it is there.
- **Measured**: a Large board takes 0.4 ms at the median (`cargo run --release --example escapecost`).
- **Verify**: `cd src-tauri && cargo test -p klepsydra-fleet --lib escape::`; `node --test src/games-escape.test.js`; `scripts/test_games_browser.py escape_board escape_keys escape_touch escape_first escape_sizes`.
- **Next**: the gate, the clip, the pull request. Never merge.

## Branch headless-engine-env: engines start with an allow list of variables
- **Slice**: `ENGINE_KEEP`, `engine_names`, `engine_env DIR CMD...` and `engine_env_said` in the block that `fleet/lib.sh` and `hooks/klepsydra-launch.sh` share; every start of agy or Copilot goes through it (docs/engines.md, "What an engine starts with").
- **Decided**: it execs the command instead of changing the shell. Bash cannot unset a name that is no identifier, and the caller keeps its own variables. `env -u NAME` puts names on a command line, never a value. Sign-in goes through the launcher's `__engine`, so there is no third copy.
- **Decided**: hooks' names are listed one by one, not as `KLEPSYDRA_*`; `test_the_hooks_names_are_on_the_list` reads the hook files. phylax's and keryx's are written out (other repos).
- **Log**: the set that counts is every name ever left out, so two kinds of start do not take turns logging.
- **Verify**: `python3 -I fleet/test_worker_env.py`, then `--mutate [TEXT...]`; `make test-delegate`, `make test-launch`, `bash hooks/test_signin.sh`.
- **r1** (fresh Opus, 99f17cc8): 0 Blocking, 2 Should-fix (sign-in run by a relative path did not find the launcher; a hook's own key is now in the docs, by the escape), 6 Nits; fixed but one: with no `lib.sh` to log through, a name counts as said.
- **r2** (fresh Opus, c26d26e1): 0 Blocking, 2 Should-fix, both from r1's fix (jq was still given the typed words; a name set only in the settings was lost for windows), 1 Nit. Fixed: jq now reads the settings' pairs out and bash picks, in `engine_settings`.
- **r3** (fresh Opus, 03c86512): clean, 3 Nits, left: a proxy named in `FLEET_ENGINE_PASS` and set in no settings has the shell's value; a NUL in a settings value prints bash's warning; a line break between names in the settings drops them.
- **CI, first run** (#1322): uutils' `env` (the runner's) takes no `-u` before a name that starts with a dash, so it is `--unset=NAME`; one doctor case loaded `engines.sh` without `lib.sh`. GitGuardian took two quoted shell names side by side in a list of `test_worker_env.py` (the working folder and the shell level) for a password; the list is one string now (`BASH_OWN`), and the branch is squashed so no commit holds the old lines.
- **Last read** (fresh Opus, 52a35ef4, the whole commit): clean, 4 Nits; three fixed (`KERYX_LOG_LEVEL` listed; the source of `GEMINI_CONFIG_DIR`; agy's own switches named in the docs). Left: an engine whose path holds `=` starts only behind `timeout` or `systemd-run`.
- **Seen live** (12-31, by the orchestrator): a print run and a window of each real tool, the model list, Settings' sign-in rows: 27 names in each process, no key among them. `agy server status` stayed inactive.

## Branch refactor/box-frame-1000 (#1000): the box's frame, apart from Pour
- **Slice**: `src/fleet/games/box.js` is the frame (bar, sizes, menu, strip, pause, what is kept) and `pour.js` what is Pour's, so that Escape (`feat/escape-1000`, next) uses the same frame. A player sees no change but three small faults mended.
- **Decided**: a game is an object the frame asks (`deal`, `begin`, `place`, `frame`, `standing`, `score` and so on); the frame hands it its parts and `moved`, `won`, `stepped`. The size to open next is written when its board is laid out, so nothing has to put it back; with no board on screen, when it is chosen. So a reload while another size loads now opens the one on screen, where Pour opened the one asked for.
- **Mended** (the last comment of #1000): "Keep this one" on one of the first three boards no longer forgets the size played before; a board a hint gave up on, or that "Back to where it can" passed over, says so again when undo comes back to it. And "Next board" can be read with the pointer on it: the wall's own `button:hover` had won over its ground.
- **r1** (fresh Opus): 0 Blocking, 1 Should-fix (a size chosen before any board came was forgotten when the box was shut), 3 Nits; all fixed.
- **Verify**: `node --test src/games-pour.test.js`, `scripts/test_games_browser.py` (its old cases unchanged; new checks in `lost_board`, `late_boards` and `in_the_app`).
- **r2** (another, on r1's fixes and the hover fix): clean at b85035de; 3 Nits, all of words, fixed. It found the same hover fault on main in Needs you's Answer: an issue of its own.

## Branch fix/handover-1303 (#1303): no message can cancel a handover, and none is lost
- **Cause**: a move ends the old session only if its pane stayed as it was while the successor launched (about a minute). `fleet send` took no lock the mover holds, so a worker's report changed the pane and the mover threw the successor away. And a pane's old number found nobody after a move.
- **Slice**: `pane_hold` (mover, alone) and `pane_locked` (every typer, shared) on `locks/move-N`; `pane_take` waits a move out and looks again whom the target means; `moved.tsv` leads an old number to its successor; `outbox/` holds what outwaits a move (`kept_flush`). All in `fleet/lib.sh`, used by `send.sh`, `resume-at-reset.sh`, `fresh`, `relaunch-fresh.sh` and `fresh-now.sh`.
- **Decided**: a lock of each pane, not the tick lock (a tick sends while it holds that one, and a worker's move takes none). The kernel's `flock` ([flock(2)](https://man7.org/linux/man-pages/man2/flock.2.html)): it goes with its holder, so a dead mover blocks nobody. 90 s of waiting: the moves in the log took 56 to 63 s, and an agent's tool call ends at 120 s. The user's words take no lock, so he still stops a move. A message whose paste had begun when its sender died is set aside, never sent twice.
- **Verify**: `make test-handover`; `bash fleet/test_handover.sh --mutate`; shards `accounts-move accounts brief resume close watcher`; `make test-cap`.
- **Orchestrator**: Athena since 12-31 16:45; read the pane from `orchestrator.pane`. Rebased on main 15eed907 (#1310).
- **Found by the storm part** (a real move, four senders writing all through it): `flock` promises no turn, so senders one after another kept the mover out for good. `locks/gate-N`, taken first by the mover and passed by each typer, gives it its turn.
- **r1** (fresh Opus, f786e6c1, before the rebase): 1 Blocking (the storm part tried one pass only and mostly failed; it now passes until he moves, and the gate has a case of its own without luck), 5 Should-fix, 5 Nits. Fixed: a record of the orchestrator older than the tmux server names nobody, and every caller sends to him by name; a message kept from an earlier server waits until the agent's session runs again; a paste that shows late is set aside in `outbox/unsure`, never sent twice; a `fleet done` stopped while it waits has its row marked `kept`; parts `callers` and `restart` cover who takes `kept` and who records a move. Nits fixed too, but for the extra processes a send (two of them gone).
- **r2** (fresh Opus, 3aa7365d): 0 Blocking, 3 Should-fix (two opened by r1's fixes), 4 Nits. Fixed: a record of the orchestrator older than the server counts while his own session runs in that pane (`orch_rec_here`, now `orch_runs`' test too); kept messages are held back by pane and server, not by pane alone; the inbox takes `kept` off a row whose message ended otherwise, and the doctor names what was set aside until it is deleted; a launch stopped before it named its pane takes its mark away. Left, for an issue (main has it): `dr_set` with two reports of one name in one second.
- **r3** (fresh Opus, 4ab8f7de, the change since r2 and then the whole): clean, 5 Nits. Four fixed (a case that could not fail, a session record with no end of line, empty fields in a kept message's line, a number in the docs); the fifth is main's (a pass takes any session in the old pane for him when `orchestrator.session` is empty): #1311, with `dr_set`'s.
- **Verify pass** (fresh Opus, on r3's fixes, 5cd6d51c before the rebase): clean, 2 Nits (two untested halves of the "-" in a kept message's line, a long comment); fixed, tests and a comment only.
- **Found by `make pre-push`**, all in the tests: the part `tick` put the rotation mark back before a slow tick had asked for it (now the stand-in for the pane lookup does it, between the question and the send, and a mutant takes the two locks in the order that deadlocks); the list of failed parts shared its file with the part named `failed`, so the whole suite always ended red.
- **First CI run** (#1312, 4f13a4a1): red on one mutant of `test_plain_text.py` whose text this change had put on two lines. Repointed; the 13 Python mutant tables that name a changed file all catch every mutant. That suite and `test_worker_env.py` now check their mutants' texts in the quick run, so `make pre-push` says it first.
- **State**: 14 parts (85 checks), the storm 13 of 13, 67 of 67 mutants; on main's code 13 of the 14 parts fail (`tick` passes: main has no such lock). Shards `misc accounts-move resume brief close accounts accounts-review doctor watcher`, `make test-cap`, `make test-delegate`, `make test-keepalive` pass. A send costs 145 ms, 138 on main (median of 15). Next: the pull request's CI, the orchestrator's merge, then the first real handover after the install, which he watches. Never merge from here.

## Branch fix/audit-truth-1276 (#1276): the fleet's log and AJ's line say what happened to the orchestrator
- **Slice**: `fleet/recover.sh`, `fleet/keepalive.sh`, their tests, two rows of `docs/fleet.md`.
- **What was wrong** (12-30 log): recover logged "recovered" for `brief=NOT-DELIVERED`; keepalive wrote "stays down" from its count of recovers, in the same second the second one had brought him back, and kept the line for an hour.
- **recover**: "recovered" only when `launch.sh` says `brief=started`; `blocked-by-limit` is a delivered brief at a limit (WARN `at_limit`). Any other word is a failure (ERROR `brief_not_delivered`): session gone too = `NOT STARTED`, records kept on (or put back to) the session with the transcript; session still there = `not recovered: NAME (%N runs, ...)`, records follow the pane, so no second copy is started. Exit 1 for either, for no pane and for an expired login.
- **keepalive**: looks at him again after each recover and words the line from that. `orch_told` holds what the line says (`down`, `back`; `1` is an older "down"). Down goes at the first pass that sees him alive; the trouble span and the count of recovers still run for the hour, so a crash loop reaches AJ.
- **Code review, medium** (2c440b5a): 3 findings, all fixed. One pass that cannot tell (unclear) no longer turns "now back" into "down": that wait runs from `orch_seen`, when he was last seen alive. "Now back" goes when he is gone with no engine free, also in a quiet. The pane a lost session leaves on its crash is closed when nothing runs in it.
- **Decided**: clear at once, as [Prometheus](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) does by default ("will deactivate on the first evaluation where the condition is not met"); the "went down twice, now back" line is what tells of flapping.
- **#1264** is not settled by this: its third item (a faster second try) is still open; the 30 minutes between keepalive's recovers are unchanged.
- **Verify**: `make test-keepalive`, `make test-fleet FLEET_SHARD=misc`, `KEEPALIVE_MUTATE_ONLY='#1276|trouble|recover: never|clock: up' bash fleet/test_keepalive.sh --mutate`.
- **r1** (fresh Opus, 68c52283): 1 Should-fix (he runs with no turn yet: a "down" line stayed one pass more) and 3 Minor (a move seen only by the recover branch; the header left out the usage limit; a pane still starting its claude was taken for gone), all fixed. Two older faults it found on main go to an issue.
- **r2, code review, medium** (48aef021..a1cdcf99): 3 Should-fix, all fixed. A pane still starting its claude was followed, which could lose the old transcript, and any live pane with the same id was taken for his: such a pane is now closed, and only when its start command names the session (`opened_for`; a new tmux server hands ids out again).
- **r2, reader** (fresh Opus, whole change at 77cc3a8c): 1 Should-fix (exit 1 made tmux-watch recover again each minute, and an orchestrator who runs with no session file got a second copy each time: recover now asks `orch_runs`, the orchestrator's half of #670) and 1 Minor about moves.
- **r3** (4b863a5d): the fresh Opus reader found it clean, with 4 Minor; `/code-review medium` found 3 Should-fix. Fixed: `orch_runs` no longer takes a worker's pane for his after its `/clear` (the start command names the agent); the look under the tick lock asks his pane too; a quiet pass that cannot tell keeps the trouble span.
- **Decided, moves**: no code of their own. `heph_move_body` starts the successor before it closes the old pane, so a pass in between reads "unclear", which changes no line. The lock checks added in r1 and r2 guarded a state no move makes, and are gone.
- **r4** (4f843aec): clean, on a read of the whole (fresh Opus); it traced every way his pane is replaced and found none that reads "gone" while he is up. `/code-review medium` and the reader both found one line to fix in `orch_runs` (the session on record wins over the name the pane was launched with), fixed with two cases.
- **Older faults**: #1305.
- **r5** (3db8845b): clean, a check of that line; its one Minor is the limit the comment of `orch_runs` states. After it only that comment and this file changed.
- **Rebased** on 45b910fb after r5, code unchanged: the commit ids above are from before it (4f843aec is now c082edbf, 3db8845b is a77d2268).
- **Next**: CI on the pull request, then the orchestrator's review. Only tested, never seen live. Never merge.

## Branch feat/pour-1000 (#1000, game 1, PR 2 of 2): the hidden box and Pour
- **Slice**: a still pool in the corner of the Timeline opens a full-window dialog with Pour. The engine is #1302, merged; the mockups and why A was picked are in `docs/mockups/2026-12-31-pour/README.md`.
- **Decided**: `src/fleet/stillpool.js` is all the wall loads (a still button, no motion); `src/fleet/games/` is loaded by `import()` on the first open. The page has the rules, for an answer at once; boards and hints come from Rust (`pour_board`, `pour_answer`; on the phone wall `GET /pour/...`, which change nothing on the PC). Page state in localStorage, as other views keep theirs.
  One guest of the cast waits for each liquid and lights up as its jar is full. Solved: the jars empty into a channel under their own row, which runs off to the sea; no stream crosses a jar. "Solved" and every message have a strip of their own under the board. Hint shows a pour (the jar lifts, the other gets a ring) and does not make it; on a lost board it offers the way back to the last good one, which undo reverses. A board with next to nothing left to try says so by itself. A new ask of an agent pauses the game and keeps the board.
- **From the orchestrator (12-31)**: the symbol of a leaving liquid sinks with the surface or goes with the stream; a tilted jar never keeps a tap from the jar it covers, whose symbols can be read at once again; use the height at 1920.
- **Verify**: `node --test src/games-pour.test.js`, `scripts/test_games_browser.py`.
- **Played**: five agents in three rounds, by pictures alone. What they stumbled on and what changed is in the PR. Their order of the boards is that of the shortest answer's length, so the engine keeps that measure only. Left out on purpose: a count of pours while playing, and the score beside "Solved" without a tap.
- **r1** (fresh Opus): 5 Blocking (a half-played board lost unasked, keys under the pause card, a solved board that said nothing when opened again, a second thumb's tap dropped, the service worker keeping every board), 7 Should-fix, 5 Nits; all fixed, each with a case in the browser suite or a unit test.
- **r2** (another): 2 Blocking (the pause card outlived the box; a second new board still lost a half-played one), 4 Should-fix, 3 Nits; all fixed, and each of 11 fixes was shown to turn its case red when broken.
- **r3** (a third): 0 Blocking, 3 Should-fix (a third Escape in a row shut the box, as Chromium lets a page refuse only two; the way back vanished with a hint or a failed board; a screen reader heard nothing of a new board), 3 Nits; all fixed. `standing()` alone now says what the strip holds.
- **r4** (a fourth, on r3's fixes): 0 Blocking, 3 Should-fix (a board was given up before the new one was there; a way back that failed left no buttons; "Solved" came over a board still loading), 3 Nits; all fixed (case `late_boards`).
- **r5** (a fifth, on r4's fixes, the last by the cap): 0 Blocking, 1 Should-fix ("From here it cannot be solved" went when the box was opened again), 3 Nits; all fixed. A sixth reader of that commit (9ef6d140): no regression, 1 Should-fix (the check of the tab to open next passed without its fix) and 3 Nits; the check now reads what is kept after the box was shut, a failed tab is no longer the one a reload opens, and two Nits are on #1000.
- **On the phone** the pool stands last on the page, 56 by 44 px, after the first visit's line and Details (CI, wall 1/8: between the empty day's words and that line it made a gap of 44 px): in the corner the hours' row is 24 px between the Day button and the gate's, so a finger's target there would take taps from one of them (CI, wall 4/8 and phone).
- **Next**: merge; then Escape (`feat/escape-1000`, its engine is drafted in `src-tauri/fleet/src/escape.rs`).

## Branch fix/asks-drawn-wait (#1096): a check reads the streams once they are drawn
- **Slice**: `pick_range` in `scripts/test_wall_browser.py`: a click on Recent or Day, then three frames and the rows at rest. In the rooms suite `in_frame` reads the hours and the lock's gold bands inside a frame about to be painted. The light palette's screenshots of the rivers wait for a frame too (no failing case behind that one).
- **Cause, reproduced**: the page is right and its frame comes late. With each frame 900 ms late, the old wait (350 ms) read no word in 5 of 8 tries and the new one read it in 3 of 3. A slowed processor alone (up to 25 times) does not show it: a busy page answers the test only after it has drawn.
- **Decided**: wait for the frame, not for the words. The click asks for its frame first, and callbacks run in the order they were asked for ([HTML](https://html.spec.whatwg.org/multipage/imagebitmap-and-animations.html#run-the-animation-frame-callbacks)), so a missing word fails at once and a word too many is seen. Broken pages prove it: no tag gives `[]`, the open ask tagged too gives both.
- **r1** (fresh Opus): 1 Should-fix (two more reads in the rooms suite's `streams_words` ran on a fixed wait; with late frames main fails there too) and 1 Minor (`live_rows` did by hand what `pick_range` does), both fixed. Swept: every canvas read in the rooms suite (three), and every click on Recent or Day.
- **Verify**: wall cases `compact_ends compact_lines live_rows water_clock_orchestrator_handovers palette_light`, rooms `--only words`.
- **Done**: r1's fixes are in 29f4bd7f. Run on it: rooms `--only words` 86 passed at normal speed and with every frame 900 ms late, wall `live_rows compact_ends` 52 passed.
- **Being checked**: r2, a fresh Opus reader over 48c08504..29f4bd7f (do the frame reads work, are they as strict, does `live_rows` still measure the same).
- **Next**: fix what r2 finds; once a round is clean, `make pre-push`, push, open the pull request (part of #1096, do not close it; labels `tests` and `engine:opus`, assignee ajbarea), a comment on #1096 (cause reproduced; `day_drawn` left, not seen to fail), and report with the head the clean round read. Never merge.

## Branch feat/pour-engine-1000 (#1000, game 1, PR 1 of 2): Pour's boards and solver
- **Slice**: `src-tauri/fleet/src/pour.rs`, no window code. `lesson(n)` (three tiny first boards), `board(size, number)`, `answer(jars, limit)` (the hint, or that no way is left), and the length of a shortest answer.
- **Decided**: dealt at random, then solved; one with no answer is dealt again. Never poured backwards: many pours cannot be reversed ([Ito et al.](https://arxiv.org/abs/2202.09495)). The search is A* where the least still needed is the runs beyond one a liquid; a pour ends one run at most, so two stacks do for a queue and the answer is a shortest one. SplitMix64 is written out, since [rand's own book](https://rust-random.github.io/book/crate-reprod.html) says `StdRng` may change its numbers, and a number has to open the same board in every version. A fresh board has two equal tops, so a first step can be found.
- **Difficulty**: length, wrong-way pours, and the most pours in a row that finish no jar (how well it splits, a rough measure: it is of the one answer found), after [Jarusek and Pelanek](https://www.fi.muni.cz/~xpelanek/publications/stairs2010-final.pdf). The players' order picks one in PR 2.
- **Cost** (`cargo run --release --example pourcost`, 1,000 boards a size, this PC): a Large board takes 3.5 ms at the median and 39 ms at most; a hint 30 ms at most here (36 ms in the reviewer's longer run); knowing that a board is lost under 1 ms. The test counts boards looked at, not time.
- **Verify**: `cd src-tauri && cargo test -p klepsydra-fleet --lib pour::`.
- **r1** (fresh Opus): 0 Blocking; 2 Should-fix (the third measure is of one answer, now said; `LIMIT` is part of a number's meaning, now said and pinned by Large 175 and 3532) and 5 Nits, all fixed. The search matched a plain one on 7,200 boards.
- **r2** (another fresh Opus): 1 Should-fix (the pin caught a higher `LIMIT` only; Large 2875 now holds it from below) and 5 Nits, all fixed; each new assertion was shown to go red. **r3** (a third): clean.
- **Next**: PR 2, the hidden box and the page (`feat/pour-1000`).

## Branch fix/clip-fits-card-1283 (#1283, closes #1084): a card plays only the reply it shows
- **Slice**: `reply.rs` tells which clip fits the reply in a session's record (`Clip::fits`), the wall offers it only beside that reply's words. keryx's half is ajbarea/keryx#180 (`docs/reply-clips.md` there is the contract); a keryx that writes no mark goes by times: a clip older than the reply is not its clip.
- **Decided**: the mark is made once, where a session's file is parsed, from `whole` (or a short `text`); a reply that may have lost its end has none and goes by times. A clip being made shows as `reply_coming` for a minute at most, by the mark file's own time (this PC's clock, not keryx's). The replies folder is watched, so the button is ready at once and not at the next 5 s read. A press names the clip's time, so a newer clip that landed meanwhile is refused, not played. A clip that plays goes on to its end when the card's words change: the page keeps Stop, and the phone server keeps the last clip it sent, since Safari asks for it in ranges. The words of `said` (mid-turn) are never spoken, so no button beside them.
- **Verify**: `cargo test -p klepsydra-fleet reply`, `node --test src/fleet-replay.test.js`, wall cases `reply_buttons reply_on_its_way`.
- **r1** (fresh Opus, e59c21aa): 2 Blocking, both in tests (a Unix-only helper did not compile on Windows; the phone suite's clip had another time than its card), 1 Should-fix (a button that hides lost the keyboard's focus), 4 Nits; all fixed.
- **Next**: review until a round is clean; then #1284 (a play button beside each reply in the chat), which needs ajbarea/keryx#174.

## Branch fix/lost-event-1275 (#1275, #116): an event that finds the fleet lock busy is kept, not lost
- **Slice**: `hooks/klepsydra-fleet.sh`. `main` is split in three: what is read before the lock, `apply_event` under it, `after_events` once it is let go. An event that finds the lock busy writes main's variables to `$LOCK_DIR/kept/<stamp>-<session>-<pid>` before it waits; who next holds the lock applies older kept events first, through the same `apply_event`. The resume pass (`mark-gone`) applies all.
- **Registry**: a start or end that a newer one has overtaken is not told to `registry-event.sh` (a late end would record a running agent as finished).
- **Decided**: kept before the wait, not after it, so a hook that is killed while it waits loses nothing either (with `-p`, Claude Code kills async hooks at the end). All events, not only Stop and SessionEnd: order is what makes a late one right. A newer event is told by `state_us` on the card (microseconds; two events can share a second); a late event then changes nothing but what the newer one could not know (`late` in the card's program). An end is overtaken only by a newer start (`begun_us`) or a prompt after it. A start stands against an end that was only inferred ("gone", "exited"), whatever its time.
  An event with work for after the lock (the registry) keeps its file as `after.<pid>.<name>` until that is done, so it is told at least once; `registry-event.sh` records a finish once.
  What a tool was given or gave back is cut before it is written. agy and Copilot wait for their hook, so theirs apply only their own session's kept events. No helper process waits for the lock: the next event or the pass (each minute) is soon enough.
- **#116**: text where an object belongs ended the field reader and the card's program; both read it as an empty object now.
- **Speed**: bash read the embedded jq programs one byte at a time (30,000 reads an event). Read in blocks (`-N`), the hook takes about 10 ms less an event.
- **Left as it is**: the other writers under this lock (`agy_state`, the browser mark, `ask_answered`, `mark_session_ended`) try again or are put right by the next pass.
- **Verify**: `python3 -I hooks/test_kept.py --mutate`; `bash hooks/test_fleet.sh` from a copy.
- **r1** (fresh Opus, 98bbc676): 2 Blocking, 5 Should-fix, 6 Minor; all fixed but M1. An event slow before a free lock was never judged late (a long prompt took seconds: jq's `gsub` is quadratic, so the field reader splits and joins now); a transcript line, a command that names the watcher and text past the card's cut were kept in the file; a card from before the clock was set back held events up; a hook killed between the card's write and the file's removal applied an event twice (`kept_last`); one killed while it drained lost the registry's calls (r2 changed how); no limit on a session's own events (4 s, others' 2 s); an end was dropped for any newer state.
  Left (M1): an ask whose file is written after its answer's hook has the lock shows "needs you" until the next event. The answer changed no state, so the card cannot know.
- **r2** (fresh Opus, 8eb6d50f): 1 Blocking, 2 Should-fix, 4 Minor, all fixed; its 349 random sequences in order gave main's card. A resumed session could stay "ended": another start's look for dead processes, a second later, beat its own start. A late ask was dropped though nothing had closed it, and a late Stop lost its list of tasks to a helper's ask (`state_by` says who set the state that stands, `turn_us` when the turn began). A hook killed after the lock lost the registry's calls. The pass's clock was its start; the card named one kept event only (now four); the cut of a prompt (`asked_part`) differed in odd shapes: 180,000 random prompts agree now; half-written files stayed.
- **r3** (fresh Opus, 1ee01d19, the whole change): 0 Blocking, 1 Should-fix, 4 Minor, all fixed. `written_at` was the late event's time, and the reader takes the gap to the file's time for clock drift (`skew` in `session.rs`), so the wall showed wrong ages: it is the write's own time now. A late prompt left the last turn's marks on a helper's ask; a Stop lost to the ask watcher's whole second; a hook killed before the day log's line lost it; a prompt stamped milliseconds before its own start was an old one.
- **Verify pass** (fresh Opus, round 3's fixes): 0 Blocking; its Should-fix is on main too and went to #1290 with the rare rest. Fixed as it said: a card of the older hook, with no `begun_us`, took any late prompt; a replay logged another writer's state.
- **CI**: the tests with their mutants take 7.5 min there, so they have a job of their own (`kept`), in three parts (`--part=K/3`); in the helper tests' job they ran it past its 15 minutes.
- **State** (12-31): PR #1292 is open; code and reviews are done, nothing open; #1272 and #1273 are merged. Timing on the hook, 60 rounds turn about, median: a prompt 66.8 to 57.2 ms, a tool 60.7 to 51.3, a Stop 63.7 to 56.0. Rare leftovers are in #1290.
- **Next**: PR #1292 green, then report to the orchestrator. Never merge. After the merge it needs `fleet install`.

## Branch ci/skips-1282 (#1282): a green CI job means that every check ran
- **Slice**: `fleet/tests/ci_step.py`, which `box.sh` runs each CI step through, fails a step in which a check skipped itself, unless `fleet/tests/ci-skips.txt` has its text and a reason (one line, #471). `isolate.sh` and `isolate.py` copy a suite's logs before its folder goes, and a failed step's logs, secrets hidden by `trace.py`'s scrub, are uploaded for 14 days by the last step of each suite job.
- **The four checks run now**: #1223's guard history (`fetch-depth: 0` in the fleet job and the doctor shard), the read-only and full disk of #518 (a user namespace in the `test` job), the scope's reaper of `test_headless.sh` (the suite kept no way to the user's systemd: only that case gets it, and only in CI or with `HEADLESS_SCOPE=1`; second item of #1267). One uv version, 0.14.0.
- **Decided**: skips are read from the output, since shell, unittest, node and cargo suites share nothing else; the 48 job logs of 12-31 gave the real skips and no false one. The upload step is written out in eleven jobs: Dependabot does not update an action used inside a local composite action (docs.github.com, Dependabot supported ecosystems). Raw copies stay in `suite-logs-as-written` and are removed; only `publish` writes to the uploaded folder. The browser and Rust jobs do not run through `box.sh`: their logs show no skip.
- **Done**: 45 tests and 75 mutants (0 survive); the launcher suite run as a CI step; the headless suite with its scope case on; parity, ruff, zizmor and actionlint clean.
- **r1** (fresh Opus, 355b1c36): 1 Blocking, 5 Should-fix, 6 Minor, all fixed. An `rm` function that copied the logs broke the launcher suite, in CI only (now each suite calls `keep_logs`, and test_isolate.py holds it); a process left with the output hung the step or passed as green (2 s, then the step fails); hidden folders were not uploaded; Python suites kept nothing; secrets in private keys, in cut files and in records inside a line; "not judged on this kernel" in test_slice.sh is a skip now, the list's one line.
- **r2** (fresh Opus, 97a6f8d9): 0 Blocking, 2 Should-fix, 6 Minor, all fixed. A secret in a record that is itself a text of a record, or in one cut short, was published; half an emoji in one log lost the logs after it; a slow reader could fail a clean step; what is left is named again; an interrupted Python suite keeps its logs.
- **r3** (fresh Opus, d22d10d7): 0 Blocking, 1 Should-fix, 5 Minor. r2's change published the body of a private key cut inside a record, so keys go by whole lines now, not by one pattern: each line that names one, and the lines of one beside it. A value that opens a record, a list or an object hides the rest of its line and the deeper lines below; a very deep record loses no log. Left as it is: a key with lines under 16 characters is not known as one.
- **r4** (fresh Opus, 9ef1d7ed): 0 Blocking, 1 Should-fix, 4 Minor. r3's change showed a secret on the line below its name when that line stood no deeper (`fleet/test_trace.py` has two such texts): fixed, with lists at the name's own indent and two keys joined on one line. Left: `token: |` with its value no deeper, and a line that ends in 16 letters right after a key's name is taken for the key's. The logs of 3,182 real files came out the same before and after.
- **r5** (fresh Opus, c4ca30f2, the last): 0 Blocking, 1 Should-fix, 3 Minor, all fixed. GitHub's runner sets XDG_RUNTIME_DIR and, as far as known, no bus address; the headless suite passed that on as an empty one, which fails, so the scope's reaper would have skipped itself and turned CI red.
- **First CI runs** (PR #1293; one job red twice): the runner's Python 3.14 reads a text of open brackets far deeper than 3.12, over 20 s, so `clean()` stops after `VAIN` characters read for nothing; the broken version without the pipe guard hangs and is killed, and its demo suite left a folder, so each broken version has a temp folder of its own. GitGuardian took the made-up secrets for real ones: they are built at run time.
- **CI green** at 7547e661 (run 52957579091): the whole fleet job 2,100 passed, 0 failed; the #518, #1223 and #1267 checks ran in it. Then main moved (#1298), so the branch was rebased; only this file conflicted.
- **Next**: CI green on the rebased commit, report to the orchestrator (`orchestrator.pane`), `fleet done`. Never merge. Nothing to install.

## Branch feat/browser-stop-1273 (#1273, part 1): an agent that leaves its browser window open is sent back once
- **Slice**: `hooks/klepsydra-browser.sh --stop`, a Stop hook that is not async, and `--waiting SESSION`, the mark for a window the user must act in. `fleet install` registers the hook; `fleet doctor` checks it and the Playwright server's idle limit (`PLAYWRIGHT_MCP_IDLE_TIMEOUT`), which is part 2 and needs no code.
- **Decided**: `stop_hook_active` makes it once a turn. A cheap gate first: only a session whose card says it used the browser costs more than reading its own file. Then its own window must be open (`holds_browser`), no task that could drive it may be out (all but a shell, and a monitor of no server), and no mark may stand. The mark is a file in the boot's lock folder holding its time and the windows open then; the card's `prompt.at` ends it, and a window opened later is not in it, so nothing has to remove it. Only the session's own agent can set it. Every doubt lets the turn end.
- **Found**: the second Playwright server's profile (`ms-playwright/mcp-rit-profile`) was matched by nothing: not the SessionEnd closer, not the doctor. The match is now any `mcp-*` folder in Playwright's own two cache folders.
- **Left as it is**: agy and Copilot, whose Stop goes through `klepsydra-engine.sh`.
- **Verify**: `bash hooks/test_browser.sh`; `make test-fleet FLEET_SHARD=doctor`.
- **Live** (twice, again after r1): a real window of the RIT server, this session's real card: sent back (54 ms), silent when already asked (5 ms), when marked and after `browser_close`. The real Chrome carries `--remote-debugging-pipe`. The installed script listed no window at all.
- **r1** (fresh Opus, a88b4ac6): 1 Blocking, 5 Should-fix, 6 Minor, all fixed or decided. A Chrome the user opens by hand on an MCP profile (hestia's `am-auth signin`) was taken for the session's, and the reaper could close it, on main too: a match now needs the argument Playwright drives Chrome by (`--remote-debugging-pipe`, playwright-core's `defaultArgs`), and a session's window an MCP server above it. The mark is each window's now, so closing one of two leaves the other's. A hook under another claude than the card's, and a headless run, are not asked. Doctor holds the Stop entry to the same checks.
  Decided: a scheduled prompt or another session's ends the mark too, as a hook cannot tell it from the user's; the texts say "next prompt". After one of two windows closes, the card's mark is back at the next pass (a minute), so that one turn may end unasked.
- **r2** (fresh Opus, 38e4feaa): 0 Blocking, 2 Should-fix, 3 Minor, all fixed. Any debugging port passed for Playwright's, so a hand-opened Chrome on port 9222 could be reaped: only port 0 does now (what playwright-core gives). A server in a folder with a space, and `playwright mcp`, were no servers. Joined short flags (`-cp`) are headless too; doctor refuses a limit past Node's longest timer. `fleet/test_fleet.sh` sets its own umask, so the doctor shard passes in a session whose mask is 0002.
- **r3** (fresh Opus, d87a7d2e, the whole change): 0 Blocking, 1 Should-fix, 2 Minor, all fixed. r2's rule for a server's name let prose in again (a brief that names it), so SessionEnd could close a nested claude's window, as on main: the name counts now only as the program or the script it runs. `-pc` is headless too; doctor says that an entry can block, whether or not the other is there. The hook writes down the turn it asked in, as the reference does not say that `stop_hook_active` stays true after a tool call.
- **r4** (fresh Opus, 24dc733c, the whole change): 0 Blocking, 0 Should-fix, 1 Minor, fixed: a nested claude whose prompt ends in the server's name is no server. Followed up from its list of what it had not checked: `ready_to_move` reads the last reply's first line, so the hook asks for that line unchanged. A fifth reader of that last diff found that an ended, unreaped child of claude's (an empty command line) ended the script under `set -u`; fixed as it had tested.
- **State**: reviews done, nothing open; seen live on a real window with the final script. Rebased on 6b50fc13 as one commit (the reviewed shas above are gone from the branch).
- **Next**: `make test-fleet FLEET_SHARD=doctor`, `make pre-push`, push, PR (`engine:opus`, assignee ajbarea, closes #1273), tell the orchestrator when CI is green. Never merge.

## Branch perf/doctor-1281 (#1281, #1158): `fleet doctor` in 6 seconds, not 30, and a CI job warns before its limit
- **Slice**: each check's time is measured, kept in the report (`ms`) and logged per run (`fleet.doctor.ran`). The slow cause was one line: `heavy_pool_check` listed all of /tmp anew for each open file of each process (20 to 24 s of 26 to 31); one `find -samefile` does it. `brief.sh` reads old versions with one `git cat-file --batch`; a path's owner is looked up once a run.
- **#1158**: what waits on the network, on Windows or on a sweep runs in the background with its own limit (`ask`, `take_answers`), prints when it is ready, and says `unknown` when it runs out of time. One process, the keeper, has the run's folder, its limit (100 s with `--json`) and its signals, and the checks run in a second one below it: stopped, out of time or dead, the run still shows and writes what it found (`cut: true`).
- **CI**: "Engine guards tests" moved from `tools` to `pool`; `misc`, `recover` and `launch` are one shard; the gate job warns when a job passed 80% of its limit (`scripts/ci_job_times.py`). `FLEET_RETIRE_WAIT` lets a test wait 4 s where the fleet waits 30.
- **Decided**: a check in the background writes its `report` calls to a file, and the main shell replays them, since only it holds the counts, the log's state and what the orchestrator was told. No check was dropped; one that timed out used to say what it thought and is now `unknown`.
- **Measured** (12-31, main against the branch, same minute, 59 lines each): load 5 to 6: 31.1 and 27.6 s against 5.7 and 5.9 s; idle: 26 s against 4.9. The timer before: median 32.8 s of 546 runs in 48 h, 17,523 s of CPU.
- **r1** (fresh Opus, b9e17e47): 3 Blocking, 5 Should-fix, 7 Minor, all fixed. A dangling link made the owner lookup fail; a full disk hid checks; keepalive called a dead engine well from a cut report; the stop ran inside whatever function it met, and bash could lose the signal (hence the keeper); a wall nobody could ask counted as a strike; a dead job was reported under the wrong names; a failed model listing said ok.
- **r2** (fresh Opus, e1865279): 0 Blocking, 2 Should-fix, 6 Minor, all fixed. On a nearly full disk a lost line was still not called unknown; `fleet doctor | head` left its folder. The checks now have a session of their own, so a stop ends every program of the run, not only those whose parents still live; the keeper has its traps before its folder and knows what is put off.
- **r3** (fresh Opus, 94f6d001): 0 Blocking, 1 Should-fix, 3 Minor, all fixed but one. The full lint, which a local run shortens for memory, found 16 lines main does not have; a killed keeper left the folder; under `bash -m` the run ended at once. Left: Ctrl-Z stops the keeper alone, so the checks print on.
- **r4** (fresh Opus, 088a2be9): 0 Blocking, 0 Should-fix, 4 Minor, all fixed. Under the timer's unit a killed keeper still left its folder, since systemd ends the checks with it (now an exit trap); the job-control test could not fail without a terminal (now it has one).
- **r5** (fresh Opus, e6bbea72): 1 Blocking, 0 Should-fix, 2 Minor, all fixed. r4's exit trap read the parent's number with the IFS of whatever read the stop met, so it took the keeper for gone and removed the lines before they were reported; systemd's TERM ended its `rm` half the time; r4's test had a race.
- **A last narrow check** (fresh Opus, b6eb4e01): clean. Left: a stop between a line's print and its record; a keeper killed in the run's first milliseconds.
- **CI times** (runs 52954344218 and 52960231687, against five runs of main on 12-31): the whole fleet job 2,023 and 2,399 s (3,508 to 3,917), so its limit is 60 min (100 was a stopgap); `pool` 594 s with the engine guards tests (352 to 397), `tools` 419 (577 to 708).
- **A reader that leaves** (PR #1296, runs 52954344218 and 52960231687, one check red in both). My first explanation, a race with the pipe, was wrong. GitHub, the box and the timer (`IgnoreSIGPIPE=yes`) start a run with SIGPIPE ignored, so it goes on to its end and its report is whole; the test wanted a cut one. At a terminal the signal ends the run in its first print, and there the doctor did lose what it was about to say: a report with `failed: 0` and a FAIL found. Now a line is recorded before it is printed, and a `--json` run outlives its reader. The tests name both settings; both fail on 4e79dcf9.
- **r7** (fresh Opus, fb6704fe): clean, 2 Minor. A test's wait is 30 s now, not 5; a stopped run whose output is a full pipe nobody reads still waits (#1300).
- **Next**: CI green on the rebased commit, report to the orchestrator (`orchestrator.pane`), `fleet done`. #1293 merges first. Never merge. Nothing to install: the timer runs the checkout's `doctor.sh`.

## Branch fix/keeper-face-1272 (#1272): the empty wall's keeper is given to no session
- **Slice**: `allocate_face` (`hooks/klepsydra-fleet.sh`) leaves the theme's `keeper` out of the workers' faces, in the `jq` that already reads the theme, so it costs no process. The installed `cast.json` carries the field.
- **Decided**: read from the theme, never typed in the hook; a theme with no keeper gives out all its faces. The orchestrator's branch takes only his two faces, so it needs no change. Who wears her already keeps her (rule 2).
- **Left as it is**: the demo wall (`?demo`) shows all sixteen faces, hers too: it is a picture of the cast. The portraits' count (fourteen workers' pictures) stays true.
- **Verify**: `python3 -I scripts/test_faces.py --mutate` (23 mutants, 2 of them new); `bash hooks/test_fleet.sh`.
- **r1** (fresh Opus, 1898a408): clean, 1 Minor, fixed: a theme whose keeper is one of the orchestrator's two faces would give it to him; a test now refuses such a theme.
- **Next**: `make pre-push`, PR, CI. Never merge.

## Branch fix/tmux-died-1264 (#1264 items 1 and 2, #1268): what the fleet says and leaves when its tmux server ends
- **Slice**: `session_stop` (`fleet/lib.sh`) gives a recovered agent's brief the reason: a restart (boot id), the server's end (process start against the running server's), only this session, or no record. `server_ended` keeps the facts of an end once, in `tmux-ended`, before a recover changes the rows: when, who ran, the last panes, kills for want of memory. `tmux-watch.sh` logs them.
  `hooks/klepsydra-pane-opened.sh` (three tmux hooks in `klepsydra-tmux.conf`) notes each pane opened in `tmux-panes`. `klepsydra-launch.sh tab` is what a Windows tab runs.
- **Decided**: the tab ends with 0 once it had attached, so Terminal closes it (`closeOnExit` "automatic" acts as "graceful", Microsoft's docs; `new-tab` has no option for it). tmux 3.4 exits 1 both for a lost server and a failed attach, but says the second on stderr (`client.c`). A tab that waits for the new server was not taken: the launcher would have to know of it, and a lost race opens the second tab again.
  Commands come from a hook: systemd's journal names the pane's process and time, not its command, and a look each minute misses the pane that matters. Item 3 of #1264 (a faster second recovery) stays out.
- **Safety**: real servers are ended only in `fleet/tests/test_tmux_died.py`, in the sandbox `test_box.py` had (now `fleet/tests/sandbox.py`, one copy for both). A fresh Opus reader cleared it before the first run: safe, 1 Should-fix (a real SEGV in the sandbox still reaches WSL's crash folder; now `exit 139`), 4 Minor.
- **Found by the first runs**: a session with no end on its card moved the fields read after it, so its end read as 1970; tmux gives 0 for a failed attach when the socket's folder is missing; tmux's `q:` leaves a line end in a folder's name, which the conf's `s///` filter stops.
- **r1** (fresh Opus, c6df6386): 1 Blocking, 4 Should-fix, 7 Minor, all fixed. The watchdog compared the server's EPOCH, which moves with each step of the clock, so it stopped noting when it last saw the server; an end before a restart was told as the restart; recover said "no crash" without looking (`server_crash` is now shared); a session outside the fleet's tmux, one found gone and one that went on after `/clear` got a wrong cause or time; words of a pane's command, passwords too, reached the log and briefs (now: the program and the files it names, no other word); no limit on the journal; no doctor check.
- **r2** (fresh Opus, 4cd39ceb): 1 Blocking, 2 Should-fix, 6 Minor, all fixed. The limit r1 put on the journal made the watchdog miss a crash for good: it has none now, and the journal is read only from an hour before the server last answered. An agent of the next server was told the last one's end; the doctor suite's server lacked the new hooks; `A=$(...)` let a word through as the program; a slow recover could write over the watchdog's "crashed".
- **r3** (fresh Opus, 8a40eda6): 0 Blocking, 2 Should-fix, 3 Minor, all fixed. No limit at all let one hung journal hold back every later look and keepalive's recover (now 15 minutes); the next server's start is kept in `tmux-ended`, so its agents get the right reason after a restart too; a last look dated in the future is ignored; the lock has tests that compete for it.
- **r4** (fresh Opus, fb7f7954, the whole change): 0 Blocking, 1 Should-fix, 1 Minor, both fixed. The first agent a recover starts marks the others of the older boot "gone", so only it was told of the restart. A newer earlyoom logs a killed process's command line: left out. The watcher shard then failed on its fixture (a crash dated long before the last look): the fixture has a last look of its own now.
- **r5** (fresh Opus, 9993694d, r4's fixes): 0 Blocking, 1 Should-fix, 3 Minor. The fixture's earlier-boot cases needed a last look too; an unreadable `/proc/stat` is no boot time. Left as they are, both very rare and still true sentences: a server's end with no record at all gives agents found gone during the recover its own time; a clock step longer than the uptime can change "restarted" to "found gone, and restarted".
- **Done**: 35 tests and 66 mutants (0 survive). tmux 3.5a and 3.6 end a client as 3.4 does (`client.c`). Live, on a private server and Terminal window: `main` leaves 2 dead tabs after 2 ends, this branch none; a tab that cannot attach stays and shows tmux's words.
- **Verify read** (fresh Opus, e8cd8c09): clean, 2 Minor, both fixed: two crash lines "dated before the server started" were also older than the last look allows, so they did not test the start date.
- **First push gate** (525c69ef): 49 of 51 checks. shellcheck: a `set -o pipefail`, also in a subshell, makes SC2337 count in every script that sources `lib.sh`; the journal's exit code is read from `PIPESTATUS` now. The accounts suite missed a 4 s limit under load; alone it passes.
- **Next**: `make pre-push`, PR, CI, `fleet done`. Never merge. Remove the worktree `tmux-died-frozen` (a frozen copy for the suites).

## Branch fix/test-leftovers-1182 (#1182, first part of #1242): a test run removes what it made
- **Slice**: `fleet/tests/box.py` runs a command in a box: a new folder as `TMPDIR`, removed at its end (passed, failed or stopped; only KILL of its two inner processes at once leaves it, and no later run looks for it), after the processes it left are ended. `isolate.sh` and `isolate.py` start every suite in one; the push gate (`--check`) and CI's suite jobs (`--alone`) fail a run that leaves something. A tmux server named exactly `fleet-test-PID` whose suite is gone is ended at the start of the next box.
- **What went wrong, 12-30**: `test_box.py` ended the live fleet server twice (14:24:33, 14:34:56). A case ran the real tmux with no `-L` while `TMUX` was set; `TMUX` beats `TMUX_TMPDIR`, so the session opened on the live server, `#{pid}` gave that server's pid and the cleanup sent it SIGKILL. Now, in this order:
  the file runs only in a bwrap sandbox it starts itself (own `/tmp`, process numbers and `/run/user`), in CI too; `Case.setUp` drops `TMUX`; `server()` proves by start time, socket folder and name that a server is its own before a cleanup is registered, and ends it through a pidfd; `LiveServer` tests this with a stand-in server; `box.py` takes `TMUX` from what it runs and gives it a tmux folder of its own; `box.pinned` looks twice, so a number used again is let go.
  **After a change to `Case`, `Tmux` or `contain`, run `LiveServer` alone first.**
- **Safety reader** (fresh Opus, before the first run): safe to run; 4 Should-fix, 2 Minor, all fixed (the user's systemd was reachable from the sandbox; `GITHUB_ACTIONS` set by hand switched it off; one assertion was wrong; `--mutate` took a run that could not start for a caught mutant).
- **Swept for the same fault**: the 22 shell suites that call tmux all start from `isolate`, whose stand-in refuses a socket outside the suite's folder; the 3 that do not (`scripts/test_*.sh`) call none. `test_fleet.sh:6465` and `:6723` and `test_worker_env.py:99` look the real tmux up after `isolate`, so they get the stand-in. Kills by a printed number (`test_fleet.sh:246`, `test_launch.sh:23,91,112,1235,1283`, `test_cap.sh:323`) read it through the stand-in too.
- **Measured on `main`** (82751aa8, worktree `test-leftovers-base`; each check in a private `/tmp` and process namespace; rig `/tmp/claude-1001/s/493025933266/scratchpad/m`: `par.sh JOBS OUT LIST MODE...` with `TREE=`; an OUT folder needs `h/inner.sh` copied into it; columns: id, mode, exit, seconds, top entries, all entries, processes, kinds):
  51 light checks (`before.dedup.tsv`): passed 626 top entries, 2336 in all, 0 processes; failed (jq and git broken) 462, 1467, 0; stopped with TERM 429, 12853, 17.
  22 heavy checks (`before2/results.tsv`): passed 74, 94, 4 processes; stopped 27, 882, 3. So a full passed run leaves 700 top entries. Red in the rig on `main` too: `slice`, `shard-doctor`, `holding`, `holding-mutate`; why was not looked into.
  **After**, light checks (6096fe93): passed 0 top entries, failed 0, stopped 0; 0 processes. Heavy checks: not measured yet.
- **Leaks fixed at their source**, found by `--check`: `agy_models_json` in `hooks/klepsydra-launch.sh` left its temporary file when agy did not answer (now a pipe, no file); `test_root.py`, `test_orch_cost.py` and `test_doctor_tell.py` left folders. uv's own `uv-<16 hex>.lock` is let through by exact name.
- **r1** (fresh Opus, 79ba4e4b): 3 Blocking, 3 Should-fix, 7 Minor. It found no input that removes a folder the box did not make, and none that ends a process of the live fleet. All fixed but these, which are said instead: both box processes killed at once; what a run puts straight into `$TEST_BOX`. Fixed: the gate's own tests copied the gate without the box; npm's compile cache failed the JS lint; mutants leaked into CI's step (each run has a sandbox there too now); a race in the lock test; `wslrewrite.sh` did its Windows half twice; `--check` inside a box was skipped in silence.
- **Browser suites** (`scripts/test_*_browser.py`) enter a box themselves (`browser_suite.boxed`). Pictures of the phone suite stay only at a path that is named.
- **Mutants**: 36 of the box run 12-30, one lived (a lost server's panes); it has a test now. All 43 must be run again.
- **r2** (fresh Opus, 3db32024): no Blocking, 3 Should-fix, 1 Minor, all fixed in 193413e4: actionlint gave shellcheck no step whose shell was `python3` (now `bash fleet/tests/box.sh {0}`); a suite read from a pipe or stdin ran on the machine's own folders after its second start (now refused); heavy.sh lost what it knew of a check in each new worktree (now a relative path); a change to `box.py` ran no browser suite.
- **r3** (fresh Opus, d43eede6, the whole change): no Blocking, 1 Should-fix, 2 Minor, all fixed: the keepalive suite's mutation copy lacked `box.py`; `test_box.py` could not run from a checkout under `/tmp`; its CI step moved from the `test` job to `forks`, which has more room. **r4** (fresh Opus, d43eede6..e023c1e4): clean, 2 Minor: a wider match in that test (done); the timing comment above `test:` in ci.yml, to check on the first CI run.
- **First CI run** (6096fe93, PR #1266): the sandbox works on GitHub's runner; 15 jobs red, 8 causes, all mended: the box's folder `t` was a word of the guard's fast path (its `t` is the tmux wrapper), so guard cases skipped that path and a mutant lived (now `tmp`, with a test); a title cut at 60 characters; the Makefile line pinned in `test_fleet.sh`; leftovers of `test_paths.py` (54 files in `/tmp`), `test_review_cap.sh`, `test_holding.py --mutate` and `test_keepalive.sh` (a child); and Java's `hsperfdata_*`: `test_fleet.sh` started the machine's own `ant`, on the runner Apache Ant (now `isolate.py` gives every suite a `FLEET_ANT` that is not there). **r5** (fresh Opus, 6096fe93..2d28030a): clean, 3 Minor, fixed.
- **r6** (fresh Opus, a8f24d0f, the whole change) and the **second CI run** (52864882658; 2 jobs red): no way to remove or signal what is not the run's. Mended: two mutants of #1265's `test_engine_guards.py` left a hook's children running (each mutant has a box of its own now); two box mutants lived in CI, as the step is in a box itself (npm's variable was inherited) and Ubuntu's Rust `env` opens a closed stderr on `/dev/null`; a box whose cleaner is killed after its marker went was left without a word. The timing comment above `test:` in ci.yml holds (`forks` took 484 s). **r7** (fresh Opus, a8f24d0f..66ad5801): clean, 2 Minor, both mended (a run that removes its own box and kills the cleaner left its processes). **r8** (fresh Opus, that mend): 1 Blocking, mended: a shell that starts a job and then becomes `box.py` leaves it that job, and the outer process, cleaning for a killed inner one, ended it (first mended by going only by the box's name in the environment when such jobs were there). **r9** (fresh Opus, b90d1618): that look before the fork was a race, and it missed processes; so the shape changed: a third process, the keeper, forked with no child, cleans for a killed inner one, and the outer one only passes signals on. The reviewer's race script: 0 of 66, was up to 6 of 6. **r10** (fresh Opus, 6a088b88..45063094): clean, 6 Minor; four are mended (a fork that fails leaves no folder; tests for four rules of the keeper; two lines of text). Left as they are, both older: an INT the caller ignores that lands in the instant before the keeper's `setsid` stops the run; a piped `core_pattern` gets a core of the box's processes too. **r11** (fresh Opus): 1 Should-fix, 1 Minor, mended (`killed_run` could end an earlier call's number). One mutation run failed on the unbroken copy: it was started with a script's `&`, which ignores INT and QUIT, and no shell can trap those then. `test_box.py` resets them at its start now. The heavy measurement found one more leak on `main`: `test_fleet.sh`'s `killed_run` left three `sleep 60` (mended; CI's shard is slower and hid it).
- **Third CI run** (52876563974, 24b649c3): one mutant lived, "a killed cleaner's orphans": the test looked before `env -i` had shed the box's name (a slow `env` shows it here too); it waits for that now. The step takes 238 s, was 334 (this PC).
- **After, heavy checks** (a8f24d0f): 0 entries and 0 processes, passed and stopped, all 22.
- **Next**: CI green after the merge of main (#1270), the heavy checks' "after" numbers into PR #1266, remove the worktrees `test-leftovers-base`, `-after` and `-fix`, the two 11-01 `fleet-test-<pid>` lines out of friction.md once merged, then `fleet done`. Never merge.
- **More leaks fixed**: `test_ci_watch.py`, `test_trace.py`, `test_prune_shots.py` (found by the gate), and one of `test_root.py` in `/tmp` itself (found by the rig: only `--alone` sees such a one, and only CI uses it).
- **After, light checks** (`after/results.tsv`, 47 of 51 at the time of writing): 0 left, 0 processes, once the last of `test_root.py` was mended. Red in the rig on `main` too, for its `/tmp` has no ACLs: `holding`, `holding-mutate`.
- **pharos** (one run): 3 entries: one `pharos-log-*` folder (`tests/conftest.py:37`; 307 in `/tmp` on 12-30), pytest's own folder (it keeps three runs) and uv's lock. `ariadne-ratify-*` (551) comes from ariadne, `src/ariadne/learning/ratify.py:243`.

## Branch fix/guard-reading-mask (after #1277): the guard's splitter follows bash past a close, and one list of secrets
- **Step 1, done**: two readings of a command (`shellpath.Lexer`). The plain one is main's, unchanged. The close one (`as_bash`) starts a new part behind the `]]` or the empty `case x in esac` that ends a command, takes a `<<` in `(( ))` and in an array's `[ ]` as a shift, and does not read on past arithmetic with something still open in it. Where they part (`close_reading` sets `differs`), `decide_detail` reads the command again the close way, if the plain one refused nothing. So the second reading adds refusals and takes none away. Also: a `${ cmd; }` between `[[` and `]]` is no plain operand; `sh -c -o` no longer crashes the reader; a folder is listed once a call (many `[[` in `/tmp` took 15 to 40 s).
- **Time limit**: a hook that runs past its 15 s refuses the call everywhere: Claude Code by `onFailure: "block"` ([hooks](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails)), agy and Copilot because phylax's adapter stops the guard at the entry's own limit and refuses, before the engines' 90 s.
- **Step 2, done**: the guard holds the log filter's token forms letter for letter (`LOG_TOKENS`) and every name `fleet/flog.jq` masks (`SECRET_WORDS`); `fleet/test_flog.py` fails when they differ. The guard is installed alone as root, so it cannot read `flog.jq` itself. `told` masks the reason the session is shown, and the log's `cwd` and `path`: also a value that stands there without its name, unless it is a plain word of the guard's own text (`own_word`), which its advice needs.
- **Step 3, done**: of nine reported refusals one passed already; `wslpath` passes as the whole call. The others stay refused: what becomes of the word is not certain from the text (a program's file in a variable beside a `( )`, a list of files in a variable, a list of git arguments in Python, a program named by a loop, a Python script's joined names).
- **Step 4, done**: `check_log_events.py` sees a call behind `X=$(..)` and `2>&1`; one test of `test_flog.py` says what it tests.
- **Checked**: the case table, random compound commands against bash (`parts`), fuzzes of old against new verdicts and of old against new masking, the changed mutants, and a replay of 6,720 calls (1 verdict differs: the crash above; none newly refused).
- **Review**: r1 (fresh Opus, c988f942, the whole change): 4 Blocking, 2 Should-fix. r2 (fresh Opus, c988f942..1f995f5d): 5 Blocking, 2 Should-fix, each a text the new splitter read worse than the old one. Mending them one by one did not end, so the splitter now reads both ways (above). r3 (fresh Opus, 3b2f593d, the whole): the plain reading is main's on 270,000 texts; 1 Blocking, 2 Should-fix (a masked name hid the next name's value; two scans that grew with the square of the text), 5 Nits; fixed, each with a row and a mutant, but for a lint's time on a 20 kB line and a list's words, which main reads as commands too. r4 (fresh Opus, 3b2f593d..da209123): 3 Blocking, 2 Should-fix: `xargs` is read as before and `wslpath` passes only as the whole call; the masking and `begun` fixed, each with a row and a mutant. r5 (fresh Opus, da209123..ad9c239d and the whole): no Blocking, 1 Should-fix in the masking, 1 Nit. The masking now works like the splitter: main's list of patterns is unchanged (`SECRETS`), the branch's own stand in a second list (`MORE_SECRETS`), each reads the text by itself, and what either finds is masked. r6 (fresh Opus, ad9c239d..8f751051): clean; it named one older Should-fix (a backquoted value took a word of the advice with it), fixed after it with a row and a mutant.
- **Next, in order**: `make pre-push`, push to klepsydra#1367 (Closes #1358); one verify pass of the fix after r6, then `fleet done`. Never merge.
- **Tools, the PR's text and the reader's brief**: `~/.local/state/fleet-orchestrator/guard-mask-kit/` on this PC.
- **Verify**: `python3 -I fleet/guard/test_readings.py 300 SEED` (its part `parts` runs random compound commands in bash and asks the splitter for every command that ran); `fleet heavy bash fleet/guard/test_all.sh checks`.

## Branch fix/guard-quiet-1277 (#1277): fewer wrong refusals, and each one says what it matched
- **Slice, commit 1** (no verdict changes): a refusal and its log line name the piece and its place (`matched`, `at`), secrets masked; `check_sed` offers `sed --sandbox` first; `fleet doctor`'s self-test logs `fleet.guard.tested` at INFO.
- **Slice, commit 2 on**: seven causes pass, each only as far as the program settles it (docs/fleet-guard.md, "What passes beside a protected name"): a path only looked at, Python's keywords, programs that print, `[[ ]]`, `git config KEY`, `push --delete`, awk's `>`.
- **Measured** on the 1,101 calls refused since 12-18 (marked and not): 48 verdicts changed, all from refused to passes, none the other way. Of the 209 marked wrong, 178 are still refused.
- **Reviewed**: r1 (fresh Opus, the whole change): 4 Blocking, 3 Should-fix. Three rules are gone, since what becomes of a word later cannot be read from the command: an array's words, `set -- $x`, a path a script compares with. The rules for a path only looked at and for bwrap are narrower, and each name is judged once. **r2** (fresh Opus, the fixes): 3 Blocking, 3 Should-fix, mended by structure: a path counts as looked at only at the top of the command and between parts joined in listed ways, bwrap's options must end at a program typed out, and a word awk may read as several is no option. **r3** (fresh Opus, those fixes): 1 Blocking, 4 Should-fix. "One word here may be several in bash" came back a third time, so the rules shrank: bwrap has none of its own, awk's words are text only where its output stays on the terminal, `sort` at a pipe's end is typed out, and the docs state the limit. **r4** (fresh Opus, the smaller rules): 1 Blocking, one rule that asked only half the question. **r5** (fresh Opus, that fix): 1 Blocking, the same rule again. The two rules that leave a program's words out of what counts (a path only looked at, a setting's name in a pattern) ask one helper, `only_text`: neither the program, nor whatever gets its output, nor bash itself runs them. awk's own words ask its first half, `printed_stays`. **r6** (fresh Opus, that fix): 1 Blocking, 1 Should-fix. `git config KEY` and `push --delete` are judged harmless only where the call types the whole command (`main_git_ok`, `whole`), a git argv in Python is read past a folder a name holds only when every later word is typed out, and a long text is read once (`test_readings.py`, `time`). **r7** (fresh Opus, the whole change): 2 Blocking, 1 Should-fix. A `[[ ]]` with a word behind its `]]` has no operands to leave out, and the rules for a path only looked at, a setting in a pattern and awk's words ask `whole_stays` first (operands of `[[ ]]` are judged by their place alone). **r8** (fresh Opus): 4 Blocking, 2 Should-fix, most of them `prints_stay` listing what runs text. It now lists what only looks (`LOOKS`) and takes no group, array or function; a name the command sets and never uses keeps its refusal. **r9** (fresh Opus, the whole change): clean, two Minors fixed. **r10** (fresh Opus, the whole after merging main): 1 Should-fix, a claim in the docs, and two Minors, all fixed. **r11** (fresh Opus, those fixes): the code is clean; this note and a commit message reworded.
- **Stays refused**: text beside a program that runs code (#1140), a word known only at run time given to a program that may write, names a script joins. #1039 and #820 are not fixed here.
- **Rule for more of these**: a new rule only takes refusals away, and what it cannot settle stays refused. Each has a neighbour in `test_guard.py` ("Harmless calls that were refused") and a mutant that widens it.
- **Verify**: `fleet heavy bash fleet/guard/test_all.sh checks`; `python3 -I fleet/guard/test_readings.py 300 SEED`; `GUARD_MUTANT_ONLY="name,name" python3 -I fleet/guard/test_guard.py --mutate`; `python3 -I fleet/test_guard_log.py`.
- **Next**: the review is done and the pull request is open; the orchestrator merges once CI is green. The installed guard changes only with root's update (docs/fleet-guard.md, Install).

## Branch feat/guard-typed-377 (techne#377, after #1265): text sent to a running shell meets the guards too
- **Slice**: the guards' entry in `klepsydra-agy.json` takes `manage_task`, the one in `klepsydra-copilot.json` takes `write_bash` and `write_powershell`. phylax's adapter (techne#752, installed) hands such text on as a Bash call in no known folder, marked `typed`. For such a call the fleet guard's log line holds no command, folder, path or reason, in `fleet_guard.py` and in the entry's own line (`fleet-guard.sh`).
  `fleet/engine_guards.py` asks for a guard on each of these tools too, so `fleet doctor` names a hook file from before them.
- **Decided**: the whole reason still goes to the session; only the log leaves it out. Rule, check and ids stay, so `fleet guard log` and `misfire` work on such a line.
  No verdict of the fleet guard changes. A line it cannot place in a folder is refused as before, whatever program reads it, with a reason that names the way: `cd DIR &&` first, `git -C DIR` for git, or a call of its own (`typed_unknown`, `TYPED_WHERE`).
- **Verify**: `python3 -I fleet/test_engine_guards.py --mutate`; `fleet heavy python3 -I fleet/guard/test_guard.py` (`typed_text`, `typed_crash`); `python3 -I fleet/test_guard_log.py`.
- **Next**: a clean review round and green CI, then the orchestrator merges. Then `fleet install --hooks` for the matchers and root's update of the fleet guard for the log (docs/fleet-guard.md); the update first, so no line is written the old way.
- **Last**: one live session of each engine, agy's `manage_task` and Copilot (its quota is back 2026-12-31 19:00): a refused text and a harmless one.

## Branch headless-rules (part of #1255, its first item): headless jobs on today's rules
- **Slice**: `fleet accounts sync --headless` (`fleet/accounts-sync.sh`) links the headless folder's `CLAUDE.md` to the main one and adds the main `permissions.deny` rules it lacks. `fleet/install.sh` runs it, also with `--hooks`, and so does the `fleet-accounts-sync` service (a change of the main settings, and hourly); `fleet/doctor.sh` has a line `headless folder DIR` that names each difference and that command.
- **Decided**: the whole deny list goes, not only what looks like a credential rule: no pattern tells them apart, and a rule too many only refuses. But a path rule with `!` opens what the rules before it refuse (Claude Code's permissions page), so it is left out and said; one anchored to the main folder (`Read(/x)`) goes by its whole path. Missing rules go last, in the main list's order; the folder's own are never removed or moved. A main rule counts as there only after the folder's own last `!` rule, so all that the main folder refuses stays refused.
  An old `CLAUDE.md` is kept in the same folder as `CLAUDE.md.<time>.<pid>`, and said. A link that ends at the main file by another road is in step.
  Settings that cannot be read are left alone and said, with no value shown. An install goes on after a folder it cannot mend (a warning); the doctor fails.
  The failed units check (#963) leaves out a unit whose file is the system's and that a D-Bus service file starts on demand (`unit_on_demand`); `Type=dbus` alone does not say so.
  The code knows one headless folder, `FLEET_HEADLESS_CONFIG`. A second is synced by name only.
- **Not in it**: the guards and skills rows of #1255.
- **Verify**: `make test-headless`; `make test-fleet FLEET_SHARD=doctor`, `accounts` and `misc`; `make test-accounts`. Throwaway folders only, never the real `~/.claude-api`.
- **Reviewed**: `/code-review medium` on 430b2ec2: 2 important (the service that follows the main settings left the headless folder out; settings that link into `~/.claude` were written there), both fixed.
  r1 (fresh Opus, 81a8e754): 2 Should-fix (a copied `!` rule loosened the folder's own; the service and the timed doctor ignored `FLEET_HEADLESS_CONFIG`), 7 Minor, all fixed but one: two syncs at the same moment can make one of them fail and say so; the folder ends up right.
  r2 (fresh Opus, 06f8e615): 1 Should-fix (the folder's own `!` rule after a shared one opened it, unsaid), 5 Minor; all fixed.
  r3 (fresh Opus, 74fb5ff6): clean; 4 Minor. Two fixed (a test for the folder's last `!` rule; the limit of one shared settings file, in the docs). Left: a path rule with a space inside (`Read( /x)`) is copied as it is, since the docs do not say that Claude Code reads it so; a main folder with `[` or `*` in its name would read as a pattern.
- **Next**: green CI on PR #1259, then the orchestrator merges and installs.

## Branch wall-held-key (#1253, part of #745): a check that never fails for no reason
- **Slice**: in `scripts/test_wall_browser.py`, `on_hold(command)` and `HOLD` keep an app's answer back until the test runs `LET_GO`; nine places that raced a fixed delay use them. `KLEPSYDRA_LAG=100` (and `-f lag=100` on `browser.yml` by hand) holds every step of a test back, a read of the page too (`browser_suite.late`; Playwright's `slow_mo` delays clicks and keys alone), which shows such a race.
  One limit for every wait of that suite, `browser_suite.WAIT_MS`, set by `browser_suite.patient(page)` on each page it opens; a condition that never holds says what each side of it read and how many frames the page draws. Once a wait ran out, the rest of that case waits 5 s, so a case that never sees its tooltips goes red in minutes. `test_browser_suite.py` `Waits` refuses a limit typed in the suite; a constant `JUDGED_...` with its reason on its line is the way out, and four times are judged so: a palette's save by its wait, and the zoom hint, a Copy label and a session's end by the page's own clock, at least and at most (`time_from`, `timed`).
  `live_rows` waited for a row count that stands only until the day's file adds the orchestrator's row (about 115 ms): now for at least that many.
  A run of the whole suite with every step late (52661394448) found three more: `deliberate_end_sends_once` and the double Copy judged the app's 5 s and 2 s by the test's steps, now by that clock; `account_in_sight` failed when the minute turned between two paints, as new ages are new words, and now holds the clock (the frame itself is #1261). The other suites' typed limits are #1260.
  `scripts/ci-gate-clippy.sh` is the fast tier's clippy: CI's command when a file under `src-tauri` changed or one the Rust compiles in is gone, no cargo otherwise.
- **Decided**: a wait that runs out at 60 s is a stall or a state that has passed: find out which, never raise the limit. `browser_suite.py`'s own short limits stay: they ask a page that may be dead, after a failure.
  The toolchain stays unpinned here; that is the rest of #745.
- **Not explained**: `water_clock_wheel` once missed its 3 s for the way back to scroll 0 in CI, with no picture in 5 s. A page slowed 25 times and a browser held to a quarter of a core are back in under 1 s. If the shared limit runs out there, read the frames in the message first.
- **Not in it**: the phone, rooms and accounts suites still type their limits (`wait_until(..., 5)`).
- **Verify**: `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py live_rows water_clock_wheel settings_rows_show_answers settings_late_read settings_reset_refused settings_text_and_reset separate_notes chat_keeps_its_place`, again with `KLEPSYDRA_LAG=100`; `python3 -I fleet/test_ci_gate.py Harness`; `python3 -I scripts/test_browser_suite.py`.
- **Reviewed**: r1 (fresh Opus, 07245738): 1 Should-fix (`KLEPSYDRA_LAG` delayed clicks and keys alone), 3 Minor (the gate's cached pass outlived its script; a deleted file the Rust compiles in; a wait in `separate_notes` that waited for nothing); all fixed.
  r2 (fresh Opus, da767148): 2 Should-fix (the long limit no longer judged how soon the zoom hint goes; loops that swallow a timeout would outlast the part), 2 Minor (a second browser without the limit; the PR's text); all fixed.
  r3 (fresh Opus, 9179750c): 2 Should-fix (the double Copy no longer judged how long its label stays, so one helper now measures all three times; a page loaded again after a network change had the short limit), 1 Minor; all fixed.
  r4 (fresh Opus, acd27f50): clean; 4 Minor: the PR's text, fixed, and three about slow steps and a message, in #1260.
- **Next**: nothing on this branch but green CI; the orchestrator merges PR #1258. The whole suite with lag=100 passed at 9179750c (run 52666625014). Then `headless-rules` (#1255, first item), PR #1259.

## Branch fix/split-stays-1249 (#1249): Split stays on until the user turns it off
- **Slice**: `src-tauri/fleet/src/splitkeep.rs` holds the rules, free of Tauri and Windows: `Keeper` (off, on, trying, waiting), `Act` (the only things that save `wall_split`), `Host` (the windows, prefs.json, the page). `split.rs` `Desktop` is the real host; its watchers tell `Event::Left { by_user }`, `Snapped` and `Back`. The page follows `split_subscribe` alone (`split.js`).
- **Decided**: a click that cannot split keeps the choice and tries on, as a failure never writes it; so a click while it tries is off, and one while it waits tries again.
  Minimizing or maximizing a window is the user's, closing or hiding one is not. A move with the screens changed since the split is Windows', unless the window is in a drag.
  In use: the window in front is one of the two and had input in the last 2 s, or one is being dragged (`GetLastInputInfo`, `GetGUIThreadInfo`). No keyboard hook.
  A try leaves a window minimized or maximized that it has seen at its normal size since the choice (`KNOWN`): the user did that. As a screen change settles, the windows put away since it began are known no more, for that was Windows. One that was so all along is placed.
  A screen change counts as the cause of a move for 8 s (`Steady`, one for all watchers), also when the screen is back by then. A hidden window hears of it (`hear_screens`), so nothing polls. Nothing is tried in that time but a click.
  Restoring the window that was minimized or maximized out of the split makes it again, as on main: an act of the user (`Act::Snapped`).
  A click selects the fleet tab; a try leaves the tab as it is.
  A terminal that opens later gives another minute, however late. A split taken apart within 10 s of landing goes on with the same minute, so a program that moves windows is not fought for longer.
- **Not in it**: the meter's saved place has a like fault (#1254).
- **Verify**: `(cd src-tauri && cargo test -p klepsydra-fleet --lib splitkeep)`; `node --test src/fleet-split.test.js`; `KLEPSYDRA_STAGE=klepsydra-build-split_stays fleet heavy bash scripts/build-windows.sh --check` (its windows are the tests' own); clippy on Linux too, for what only Windows uses: `(cd src-tauri && fleet heavy cargo clippy --workspace --all-targets -- -D warnings)`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py split_toggle`.
- **Reviewed**: r1 (fresh Opus, 3db0ae6d): 5 Should-fix (a minimize long after a screen change was undone; a try restored a window just minimized; the wall reopened in its half saved on; a click with the wall maximized never recovered; a terminal closing as the split landed went untold), 7 nits; all fixed.
  r2 (fresh Opus, 2031d529): 2 Should-fix (the second window Windows moves for a screen change counted as the user's, r1's own fix; restoring a minimized window turns Split on, now said and tested), 5 nits, fixed but one: a terminal that opens by itself in the right half beside the wall counts as snapped.
  r3 (fresh Opus, 75b719da): 1 Should-fix (a screen that blinks within 8 s still counted as the user's act), 5 nits (one a race between two tests, which did fail once); all fixed.
  r4 (fresh Opus, 05125011): 1 Should-fix (a screen change made it forget which windows the user had put away, r3's own fix), 6 nits, fixed but two: a minute that passes while the PC sleeps ends in Waiting with no try, and with no split standing the 8 s are about 7.
  r5 (fresh Opus, dbec11f8): 1 Should-fix (the other order: a window put away after a screen change was restored by a try), 1 nit; both fixed, by a rule in place of the patches of r3 and r4.
  Verify pass (fresh Opus, 2f271ae2, its own model over 6 million random orders): clean; 4 nits, a test's margin fixed, the rest in #1256.
- **Next**: the PR's CI; the orchestrator builds, installs and looks (the list is in the PR), then merges.

## Branch feat/doctor-tells (#1223, #1247, #963): the orchestrator hears of a new warning by itself
- **Slice**: `report()` in `fleet/doctor.sh` takes `who=`, `do=` and `about=`; `fleet/doctor_tell.py` holds what is new, what was told and what is put off; `orch_tell` in `fleet/lib.sh` is the one way to his pane, shared with the briefing sync; `fleet/guard_behind.py` tells whether the installed guard lacks a commit that can change a verdict; `failed_units_check` names failed user units.
- **Decided**: only the run that writes the wall's own report tells. Two runs in a row to tell, two to end (Prometheus' `for` and `keep_firing_for`).
  The memory cap warns when the peak was past the room on two days of the window and the last is today or yesterday: "on two days" alone would have warned on 12-29 for 12-23 (4342 MiB) and 12-26 (5108), with nothing to do.
  A put-off covers what the check found when it was set, never a failure.
- **Not changed**: any `fleet install` sizes the slices to the week's highest peak (`fleet_slice_caps`), so one before 01-02 takes about a fifth from the workers.
- **Verify**: `python3 -I fleet/test_doctor_tell.py --mutate`; `make test-fleet FLEET_SHARD=doctor`, and `misc` for the sync's alert; `make test-slice`; `bash fleet/test_review_cap.sh`.
- **Reviewed**: r1 (fresh Opus, on the first commits): 7 Should-fix (a guard commit whose logging code stops the guard, moves a line or turns to CRLF read as harmless; a put-off engine read as well by the keepalive; a check that could not look ended what it had found; a second failure of one subject untold; a unit that runs again counted as recovered; secrets in a unit's last line; three subjects that moved), 7 nits; fixed but for two: `schedule` names its first overdue job alone, and further commits behind on the guard are not told again.
  r2 (fresh Opus, 942bda26): 1 Should-fix (a unit that failed anew while another of its check still failed was untold, with its old age: r1's own fix), 6 nits; all fixed, the limits of the two name lists (`HALTS`, `SECRET_RE`) stated where they stand.
  r3 (fresh Opus, 7d8813c7, against a model of #1247): 1 Should-fix (a check that failed for two subjects ended a run early, and twice), 5 nits. The end is now one rule for a whole check, and a test holds it over random sequences. Left: with a prefs.json that does not read, a told failure of the phone wall over Tailscale ends.
  r4 (fresh Opus, 0c3df3d8, its own model over 20,000 sequences): clean; 7 nits. The put-off sentence in the docs is corrected; left: `done reports` shows unread ones only once none is undelivered, so one may be told again (so with `agents` and `finished agents`); past five failed units only names are shown; a failure back before its end could be sent keeps its old age; #1251 tracks these.
- **Next**: PR #1252, reviewed clean; CI's first run was red for two tests that leaned on the machine and on the source's words, both fixed. The orchestrator merges and installs.

## Branch feat/effort-1053 (#1053, #1075): a + with a one-click list, Model and Effort in Settings
- **How it goes**: `newsession.js` is the logic, free of the page: `buildEntries` (the engines), `linesOf` (the list), `setupOf`, `choiceArgs` and `valueWords` (an engine's row in Settings), `launchArgs`.
  `createMenuButton` in `menu.js` opens the list and More. `wall.js` fills the lines from what it holds (`ns`), so an opening asks the app nothing. `settings.js` `syncMade` makes the rows for accounts and engines alike.
  `launch.rs` `set_new_session_choice` keeps a choice; it and `klepsydra-launch.sh` check model and effort against the lists a guard test holds together.
- **Decided**: only Settings writes a choice, a launch no longer does: a spent model's stand-in would have replaced the user's own. agy gets the id it lists, never `--effort`. Copilot has nothing to set, since Auto ignores an effort (its changelog, 1.0.122).
  A line that is out or not set up stays, reachable by keyboard; an open list never moves its lines.
  The + waits for prefs.json alone, never for an engine: a default still being asked about stands first and starts nothing. Accounts that share a name get the gauge's own number (`numbersOf`).
- **What the slimmer bar moved** (CI's whole suites, 12-29): Streams' bar differs from Agents' in padding alone, so `--bar-foot` is watched by the border box. From about 945 to 1000 px the bar keeps one row, with Split, Ledger and the sizes under More (`barfit.js`'s own rule).
  Two faults of main at other window heights, fixed here: the orchestrator's enlarged words shrink, three steps at most, before his branch goes (`keepLabels`, not when a message came and the cards stand as they stood); a chip clips its words 4 px out, so the first letter keeps its ring.
- **Verify**: `node --test src/*.test.js`; `make test-launch`; `KLEPSYDRA_STAGE=klepsydra-build-newsession fleet heavy bash scripts/build-windows.sh --check`;
  `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py new_session_list new_session_fixes new_session_retries new_session_fits engine_rows`; `scripts/test_signin_browser.py the_list_leads_to_a_sign_in`.
  Before a push, the whole wall and rooms suites: `fleet heavy bash scripts/ci-gate-browser.sh "wall K/8"` and `"rooms K/2"`.
- **Next**: PR #1069 is open and reviewed clean; the orchestrator merges and installs. Never merged from here.
## Branch free-pools-rooms (#781, second of two): every free pool shows its room
- **Slice**: `fleet/route.sh` picks from Duet's credit, agy, Copilot, the LDQIS API credit and the Claude accounts, with ages, what runs on each engine, `--jobs N` and `how` (the way to hand a pool work, which the guard prints); `fleet/duet_credit.py` reads `duet-credit.tsv`; `credit_probe` in `fleet/accounts.sh` asks the API credit with one token, at most hourly, into `api-credit.json`; `handoff.sh` shows both.
- **Decided**: only agy's cost of a job is measured, so only its room is in jobs. agy's `claude_gpt` group is not shown: its model list has had no third-party model since 12-01 (docs/engines.md). `keepalive` still ignores the API credit and Duet, as nothing starts work there by itself.
- **Found live** (12-29): the API credit is at its workspace spend limit until Jan 1; `ant` prints the reason on stdout. Both Duet rows are three days old, so unknown.
- **Verify**: `make test-accounts`, `bash hooks/test_orchestrator.sh`, `make test-fleet FLEET_SHARD=brief`.
- **Reviewed**: r1 (fresh Opus, 49e47db0): 5 Should-fix (a future reading counted as fresh, the probe's reason was unfiltered and asked again on every failure, an unreadable Claude reading was full room, a missing Duet file was silent), 5 nits; all fixed. r2 (fresh Opus, 51b4eb3b): 5 Should-fix (agy and Claude readings from the future, a stale daily reset, a limit past its stated end and an unwritable state folder asked on every run, a held lock hid the spend), 6 nits; fixed but for two that hide nothing today: the handoff shows 8 rooms and there are 7; with `ant auth status` hung the text names only that.
  r3 (fresh Opus, e5be8fa6): 1 Should-fix (agy's reading drops its five hours once the week is spent, so an idle agy stayed unknown after the reset), 4 nits; fixed but for one: a window whose reset is null or past reads as full (`room_resets_vars` in `lib.sh`, shared with the launcher; none of 98 real readings has that shape).
  r4 (fresh Opus, ebf5f375): clean, 3 nits, left and listed in the PR.
- **Next**: green CI, then the orchestrator merges and installs.

## Branch free-pools-guard (#781, first of two): the orchestrator's subagents write no code, and free engines go first
- **Slice**: `fleet/orch_guard.py` (the rules), called by `hooks/klepsydra-orchestrator.sh`; `fleet/route.sh` (`fleet route KIND`, local readings only); two PreToolUse entries and a SubagentStart one in `fleet/install.sh`.
- **Decided**: judged when the call happens, by `agent_id` ([hooks reference](https://code.claude.com/docs/en/hooks): a subagent's tool events carry it), not by the prompt. Real events in the fleet log carry the orchestrator's `session_id` with it.
  Commit and push are the gate, since the code-writing helpers of 12-28 wrote through Bash and never called Edit. The Bash entry has `if: "Bash(git *)"`, so other commands start no process.
  Only his Agent call's kind is read from its description; a wrong guess costs one reworded call.
- **Replayed**: 19,069 real git calls of subagents and 1,055 real Agent calls, no error.
- **Reviewed**: r1 (fresh Opus, ea5088c1): 1 Blocking (a plugin's own agent could not write its answer), 7 Should-fix, 5 nits. Fixed but for two: an old reading of agy still counts as room (its readings come only from a running agy, so an idle pool would never be picked again), and a branch checked out in the same command is not seen (documented). r2 (fresh Opus, 18e5f072): no Blocking, 3 Should-fix (a throwaway repo made in the same command refused, reports into the briefing folder refused, the start message said more than the rule), 7 nits; fixed but for one: a review titled with a verb first ("Patch review") is refused, as the same rule catches "Address review comments". r3 (fresh Opus, 0b7fbcc8): clean, 5 nits; a stopped `git am` in a detached worktree and the docs' list of what is not seen fixed.
- **Verify**: `bash hooks/test_orchestrator.sh`, `make test-accounts`, `make test-fleet FLEET_SHARD=doctor`.
- **Next**: PR #1240: green CI, the orchestrator merges and installs, then one live look at a refused subagent commit (the `if` filter runs only in Claude Code itself). Then the second PR: every free pool in `fleet accounts` and `fleet route` (Duet credit, agy's second group, the API credit probe), and room for a day's work told apart from room for a lookup.

## Branch feat/streams-compact (#1187): Compact in Streams is one line a stream
- **Slice**: `SIZES.compact`, `lineSeat`, `emptyParts`, `endWord` and `busyTimes` in `calm.js` (pure, `fleet-calm.test.js`); `seatLines`, `speak`, `saysOf` and `addUnsaid` in `clock.js`; `.says` and `.is-lines` in `clock.css`. The picture AJ approved is the spec; its prototype and script are gone.
- **Decided**: 56, 40 and 24 px, never stretched, the free room at the foot of the stage, where a card may stand. The names' column is 152 px. Words take the first empty part of the row that holds them, else the widest. A strip of 16 px over the water holds them, with no change of the row's height, on a live stream with less than 240 px empty and on any other row where the task or the words would go. On a touch page rows stay 44 px and the words stay in the strip.
- **How it ended**, from the day log of the session the row names, never one before it: API error, Ended on a question, the latest of PR merged, PR opened and CI red with that event's own time, Done if it ever worked, Ended.
- **Not on the row any more**: "asked you, 8 m" and a tool's name where there is no strip. The card lists each ask, long tool call and handover, by pointer, keyboard and tap; so does a pinned stream's panel, whose card is shut, from the very switch to Compact.
- **The switch**: one glide. The plot starts from the width it is drawn at, also halfway through another switch, and is as tall as both sizes need until the rows are in.
- **Done**: code; `compact_lines`, `compact_card`, `compact_ends`, `compact_glide` (their date stands still: a minute that passed mid-case failed CI once); the older calm, water clock and phone cases on the new Compact; frame cost against main; a look at the real day (no data of it kept).
- **Reviewed**: r1 (fresh Opus, 483a7d46): 8 Should-fix, 5 nits, all fixed. r2 (fresh Opus, ad9e810c): 3 Should-fix (an empty day's words at the foot of the window, a pinned panel left as the old size wrote it, a merge's diamond in the next row), 3 nits; all fixed, each behaviour with a check that fails without its fix. r3 (fresh Opus, b31f2bf9): 1 Should-fix from r2's own fix (on an empty day the cards were cut off); the stage keeps its free room there at both sizes and the words stand in it. r4 (fresh Opus, 964285fa): 2 Should-fix (under 486 px a card from the faces lay on the faces below; an empty day scrolled a short window), 3 nits on the empty day; all fixed. r5 (fresh Opus, 5a50efcb): clean, 2 nits (an open card crept in the narrowest window; the PR text), fixed.
- **Next**: PR #1227: green CI; the orchestrator merges and installs.
- **Verify**: `node --test src/*.test.js`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py compact_lines compact_card compact_ends compact_glide calm_streams calm_moves`; `scripts/test_phone_browser.py`.

## Branch fix/chat-agy-tags (#1208): an Antigravity session's own tags and notes are not the person's words
- **Slice**: `typed_agy` in `src-tauri/fleet/src/chat.rs`. The view shows what stands in `<USER_REQUEST>`; the notes after it are left out, as Claude Code's are.
- **Found** (counts only, one PC, 12-28): 1,213 typed messages in 491 sessions, all in the tags. `<ADDITIONAL_METADATA>` follows in all (the time; what a mention, command or folder stands for; an upload), `<USER_SETTINGS_CHANGE>` in 497. One was a picture with no words.
  Antigravity's docs and release notes name none of the tags. All 47 session files name `transcript_full.jsonl`; `transcript.jsonl` beside it cuts long texts in the middle, and one message there lost its closing tag.
- **Decided**: the words end at the last closing tag, so a person may type or paste the tags. A note of an unknown kind stays in sight, and so does a text in another shape. A picture alone says "(attached media)", as Antigravity's own list does (its 1.6.1 release notes).
- **Verify**: `(cd src-tauri && cargo test -p klepsydra-fleet --lib chat::)`.
- **Next**: review, green CI, merge by the orchestrator, then an app build.

## Branch fix/ci-503 (#1138): one case of the root helpers' CI run downloads, the others read the checkout
- **Slice**: `ci-root.sh checkout|GitHub`, two machines of one matrix job. The checkout half runs the same paste text; `ci-served.sh`, read through `BASH_ENV`, defines bash functions named `/usr/bin/curl` and
  `/usr/local/sbin/fleet-guard-update` that serve the tested commit from disk, and the runner's `/etc/hosts` sends GitHub nowhere, so a new download in those cases fails on every run. `ci-lib.sh` reads the installer's output for the `::error::` line.
- **Decided**: the GitHub half tries three times (waits of 60 and 120 s: GitHub's advice is a minute at least, then longer). GitHub's own 5xx at every try: a warning that names file, address and status, and the job passes.
  No answer, a 4xx or anything else: it fails. `bootstrap.sh` and `fleet-guard-update` are unchanged, so no new paste.
- **Found by the proof runs**: a function named `paste` hid the program that the error text used, so a failure ran the installer again without end; with a fast updater the timer case saw only the first run after a start, never a repeat.
- **Left**: an outage in the middle of git's fetch (`could not fetch`, `expected 'packfile'`, `expected flush after ref listing`) reaches us with no status: tried three times, then the job fails.
- **Verify**: `python3 -I fleet/root/test_root.py`, the same with `--mutate`; CI's "Root helpers, installed for real (from ...)". Each case broken on purpose: a throwaway workflow on `proof/ci-503`.
- **Reviewed**: r1 (fresh Opus, efe0e5d7): 2 Should-fix (a 503 to a later request of git was not tried again; no test held the retry loop), 2 nits; all fixed, the loop is now `tries` in `ci-lib.sh`.
- **Next**: PR #1195: one verify pass, green CI, merge by the orchestrator.

## Branch feat/chat-1172 (#1172): the session view scrolls back through the conversation
- **Slice**: a read-only chat in the session view: what the person typed and what the agent answered, older messages in pieces as you scroll up. Beside the terminal in the wall (#221, #150), not instead of it.
- **Found** (40 newest transcripts on one PC, kinds and sizes only):
  - A file is 12 MB at the median and 354 MB at most; one line can be 4.7 MB. So it is read from its end, in pieces of a fixed size (`bounded::read_from`), and a line longer than a piece is stepped over.
  - The person's words are `type: user`, text, `origin.kind: human`, and a `queued_command` attachment for what was typed while a turn ran. `task-notification`, `peer`, `isMeta` and `isCompactSummary` lines are a machine's.
  - The agent's answers are `type: assistant` with `text`. `tool_use` lines are counted into one quiet line; `thinking` is not shown.
  - Each live session's file names `transcript_path` and its `host.distro`. From Windows that is `\\wsl.localhost\DISTRO` and the path ([Microsoft: file systems](https://learn.microsoft.com/en-us/windows/wsl/filesystems)): one file opened, no process started, no folder searched. A read has a budget all the same: Microsoft calls the share slow, and a cold distro is.
  - Antigravity's `transcript_full.jsonl` holds `USER_INPUT` (source `USER_EXPLICIT`) and `PLANNER_RESPONSE` (`content` is the answer, `tool_calls` the runs). Copilot's session file names no transcript, so its view stays as it is.
- **Decided**:
  - `chat.rs` reads back from an offset to a line's start and gives messages with the offset to go on from. A line longer than the window doubles the window up to a limit, then is stepped over. A line with no end yet is left for the next read. Newer messages are read the same way from the last offset.
  - One quiet line for the tool runs between two answers. No thinking, as in the Normal view of [Claude's desktop app](https://code.claude.com/docs/en/desktop#switch-view-modes).
  - The view sets its own scroll place when older messages come in at the top: the browser's [scroll anchoring](https://drafts.csswg.org/css-scroll-anchoring/) does nothing at offset 0.
  - Not `role="log"`: that is a live region whose news comes at the end ([MDN](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/log_role)), so older messages would be read aloud.
  - PC window only: a Tauri command, no route in `phone.rs`, and a test that says so.
  - Measured on real files, a build with no optimization: the newest piece of a 354 MB transcript in 0.19 s, no piece over 0.27 s. From Windows over the share: 256 KB in 13 ms (0.3 s for the first read of all), 16 MB, the most one call reads, in 0.17 s.
  - 189 of 466 messages a person typed were in the `queued_command` form. A paste is wrapped in two lines the person never typed: left out.
- **The view**: the caption and the task are a pinned head; the older messages stand between it and the current message, so the view opens as before and scrolling up reads back. A new message sends the shown one into the history above without moving it on the screen, and a button counts what is new. No file to read, or the phone: the view as it was.
- **Done**: `chat.rs` (reader, place, limits, tests), the `session_chat` command, `chat.js` (order, seams, what is not said twice), `chatview.js` (the view: pieces on scroll, the place held, Jump to newest, copy), `chat_in_the_view` in the wall's browser cases at three widths, a guard that only the app's command reads a chat.
- **The place** (`chatview.js`): one record, the first line in sight under the head and where it stands, taken on every scroll and put back after any change: a piece, a message, a prompt, another width, the words hidden and back. Measured in the page's own pixels, since the view opens scaled.
- **Learned**: an entry's key is its place in the file as read, so that nothing hidden, shown, older or newer renames the rest. A read that failed is not asked for again but by a scroll or the wheel. A read belongs to its opening, not to its session. A message the file does not hold yet is carried until it does.
- **Reviewed**: r1 (fresh Opus, a5123c25): 2 Blocking (the opening motion put the view in the wrong place; with the character alone and a question waiting the whole file was read), 7 Should-fix (another width, a new prompt, a read left from the last opening, a card ahead of its file, marks in a prompt, the head over text and focus, guards with no test), 5 nits; all fixed, each with a test in `chat_keeps_its_place`, `fleet-chat.test.js` or `chat.rs`.
- r2 (fresh Opus, ed209ea2): 1 Blocking (while a tool runs the file is ahead of the card: the message stood twice, and the reader's place was lost), 5 Should-fix (a question that comes hidden under the head, a long message shifted by its Copy button, a cut copy, a link cut in the card, tests that checked nothing), 4 nits; all fixed. **The rule now**: the chat follows the card (`reached` in `chat.js`): the current message is found by its words and time, and what the file holds beyond it waits. On 60 real transcripts all 855 long answers are known by their card's words (17 were not).
- r3 (fresh Opus, the merge of 4801a274): 2 Blocking (a prompt sent while a turn runs takes the last words off the card, and the view went back with it; an answered question gave its place to the next message), 3 Should-fix (reads while the words are hidden, the same short answer never counted, two messages in one second), 2 nits; all fixed. **Also the rule**: the open view never goes back to an older message (`follow` in `chatview.js`), and the message that goes up is what holds the place.
- r4 (fresh Opus, 89b8e33f): 1 Should-fix (a message that comes while the words are hidden was given a place measured on hidden words), 4 nits: two fixed (a message drawn nowhere, reads after a failed first one), a question that goes with no new message lets the text close up (meant so), and a PC clock set back holds the message until the clock has caught up or the view is opened again (left: rare, and it mends itself). Now `note` keeps the current message's own spot while it is in sight, and nothing hidden is measured.
- r5 (fresh Opus, 043bdd6e and 79da2597): 1 Should-fix (the character alone and back put the first line 24 px lower), 2 nits (words hidden while the first piece loads came back on the oldest message; a message went up 8 px, since the gap over the current one was wider than between two entries); all fixed. `keep` picks the first line only when the words are in sight, and the place is taken from the opening on.
- **Mutation check**: 35 ways to break the view, each caught by `chat_keeps_its_place`, `chat_in_the_view` or `fleet-chat.test.js`; the browser cases steady over six runs, three at once.
- **CI**: PR #1207. The first run failed on Windows alone: a test gave the reader a `C:` path, which it refuses as it should, since the hook names a path of Linux on every PC. The test names one now.
- **Next**: CI green, the merge, an app build.
- **Verify**: `node --test src/fleet-chat.test.js src/guards.test.js`; `cargo test -p klepsydra-fleet chat`; `scripts/test_wall_browser.py chat_in_the_view chat_keeps_its_place session_view`.

## Branch fix/figures-1186 (#1186, #1188, #1199): the orchestrator at the workers' scale, a working figure to the waist, a glow behind it
- **Slice**: in the app his picture is as high as a worker's whole one wherever his card is no wider than theirs, cut by the bar as theirs is; what stands beside him in it passes behind his words. A worker's card in the scrolling layout has a least height, so that its figure shows to the waist with nothing said yet.
- **Decided**:
  - Heads are about the same share of the picture in all the art, so equal pictures give equal faces: one number for figure and face.
  - His column (`fig`) and his picture (`art`) are two sizes now (`leadCell` in `cardfit.js`; `--art-w` for the scrolling layout in `wall.css`). Only his head must stay in the column.
  - A card of more columns than theirs, or alone, keeps its form, column, picture and words as they were (the issue's "Keep"): `wide` in `leadCell`, and in `wall.css` the widths at which his row is his own.
  - Of two layouts (`stood`, under his words; `sat`, beside them) he takes the one where he is larger, unless his words would there be clearly smaller than theirs. The two are compared by `smoothScale`, not by the sizes in steps: those traded places over and over while a window was dragged.
  - Exception: under his words in a narrow card (most often two cards in half a window) his words are smaller than theirs, by a third at most. His figure is as large as theirs there and his name takes more room; beside his words he would be smaller. On a window wider than 1920 his words can be half of theirs (1 against 2.1): theirs grow there, his never go under 1.
  - The glow (#1199) is `grow.css`'s alone, for a figure under the words; beside them the wash stays. No rays for workers: Heph's word, from the research in the issue.
  - Each card has its own `zoom`: compare widths by `getBoundingClientRect`, never `offsetWidth`.
  - The least height is the app's alone; the phone's pages keep theirs.
  - The ring round the letters and the ground behind them (`--veil`) are one rule in `wall.css` for the phone (#1155) and the app. The ground is behind the words only, so the anvil stays as it is drawn.
  - `cards_read` takes the letters' rings away before it measures, so it leaves his words to `ringed`, which reads them with the ring, the arrival's banner too.
  - His crew's plaque ends before his words. The ground behind his words stops short of the frame's inner line.
  - Drawn taller than 365 px he plays the 2x loop, by the rule that was there (`setLoop`).
  - The least height comes from the figure: `--waist` of the art, less what rises over the card, plus the bar. A finished card stays small.
- **Verify**: `node --test src/fleet-placing.test.js src/fleet-style.test.js`; `scripts/test_wall_browser.py orchestrator_as_large_as_they his_card_keeps_its_parts glow_behind_the_figure few_words_show_the_figure figure_stands_on_its_card frame_passes_behind_him hero_takes_the_room`; `scripts/test_phone_browser.py`.
- **Also**: two checks in `fleet-meterhand.test.js` raced a 40 ms limit on a busy machine; they have a long one now.
- **Reviewed**: r1 (fresh Opus, 08a32d36): 1 Blocking (his arrival's banner at his card's foot), 5 Should-fix (a tight question kept his message; his words shrank under a larger picture; a line across his art; two wide cards that changed), 2 nits; all fixed.
- r2 (fresh Opus, 6ce95135): 0 Blocking, 3 Should-fix (the layout flipped back and forth in a drag; three fixes no test held; the exception above unsaid), 3 nits; fixed, each new test seen to fail without its fix.
- r3 (fresh Opus, 7faa3c81): 1 Blocking (three cards on a window of 2560 or wider: his picture left his words no room, so the whole wall took the smallest cards), 4 nits; all fixed, tested up to 3840 wide.
- r4 (fresh Opus, 58d4398a, the last fix only): 1 Should-fix (three cards on a window of about 3200 or wider: rounding picked his layout, so it flipped at each pixel of a side drag), 4 nits; fixed, each new test seen to fail without its fix.
- r5 (fresh Opus, e4e0dc17, that fix only): clean, 2 nits, fixed.
- CI at 58d4398a found what five reviews and the picked cases did not: `clip-path` hides his picture's foot, but the page still scrolled for it (a worker's has `contain: layout` for that; his copy of the rule had not), and the ring round his face reached his name. **For the next change to his picture: run every `never_scrolls` case, `band_clear`, `cards_beside_a_drawer` and `wall_fits_while_dragged` too.**
- r6 (fresh Opus, e282b291 only): the smaller ring that had cleared his name hid behind his head: 97 px of it seen, 673 on main. It now grows with his picture (80 px in 220, as before) and a `clip-path` cuts out the corner his words stand in. `his_ring_is_seen` reads both from the pixels, at four widths and above status lanes.
- r7 (fresh Opus, 9f17c3d0 only): 0 Blocking, 2 Should-fix (his loudest waves were cut flat at the picture's top: the ring is capped so that they fit; an exception in `band_clear` that let his ring off its top check too: now off its words alone, whose cut no box knows), 1 nit (a ring in front of him passed: an upper bound). All fixed.
- r8 (fresh Opus, 2977792f only): that commit clean; 1 Should-fix from earlier in this PR: on a wall that fills the window his picture had grown and the ring had not (17 % of it seen, 60 % on main). One rule now sizes and cuts it in both layouts, and each says where his words begin (`--says-x`, `--says-y`); `his_ring_is_seen` runs every form he stands in.
- r9 (fresh Opus, 7479deac only): clean on 404 walls; 1 nit, fixed: the low wall's rule had no test (Athena's crest on the frame's edge), now two walls of hers.
- **Next**: green CI, merge, build.

## Branch feat/delegate-name-1185 (#1185): a delegated job has a name
- **Slice**: `fleet/delegate.sh` keeps one `name` in `meta.json` (`--name`, else the task's first line with words; `plain_name`). `ls` and an interactive lane's pane title read it there. `hooks/klepsydra-engine.sh` finds the record beside the snapshot folder and hands the card's hook the name and the repo. The Timeline names each run with its engine and result, in its card and in the panel a click on the row opens.
- **Decided**:
  - The engine hook, not `klepsydra-fleet.sh`: only agy and Copilot sessions pay for the read, and the card, the day log and the phone follow by themselves.
  - A name says there is a terminal only for a Claude session (`titlesTab`): only Claude Code titles its tab with it (`tabs.rs`). Else a named job would become a river with an Open terminal button that finds nothing.
  - A job's card has the repo it was sent to and no branch: it reads a copy and pushes nothing, so it can take no PR or red CI from the session that works there. Rounds 1 to 5 each found one more case in rules that chose between the two (`day.js`); with no branch there is nothing to choose, and `day.js` picks as main does.
  - tmux expands a pane title as a format, and `#(...)` in one is a shell command: every `#` is doubled.
- **Left**: a job that ended before this has no name in the day log, and still has its branch there, until it leaves the 24 hours. A job alive during the install whose record is older than #1178 can keep its branch as a helper's place.
- **With it, #1191**: agy says `PreInvocation` before every call of the model, and the card took each for a new prompt, so two jobs traded places and said "working <1m". While it works, on the same words, `klepsydra-fleet.sh` now takes it as a sign of life (`ModelCall`), written at once: a job with no pane has no other, and `view.rs` calls it silent after 90 s. An agy's `state_at` moves with its state alone, in the service's pass too (`agy_state`). The test drives two jobs through ten made-up minutes.
- **Also decided**: an agy or Copilot run whose turn is over says "done", as its card does (`turnOver`), though its process is marked gone a minute later; one whose process went while it worked says "ended", since the log cannot say why.
- **Reviewed**: r1 (fresh Opus, 15e732b6): 0 Blocking, 2 Should-fix (a run's PR moved to an agent that came later; "it runs in no terminal" said of an agy started by hand), 7 nits; all fixed in the commit after it. r2 (fresh Opus, f36c3247): 0 Blocking, 2 Should-fix (the card went silent sooner; an agy in a fleet pane that runs a command still lost its time), 8 nits; all fixed but one (`#[` in a pane title shows as `##[`).
- r3 (fresh Opus, bf439986): 0 Blocking, 2 Should-fix (a merge after the worker had gone fell to its job; no test on `agy_state`'s time), 4 nits; all fixed.
- r4 (fresh Opus, d2a94922): 0 Blocking, 2 Should-fix (the pane-title test's name was cut in the default temp folder; a job sent to look at a branch took its PR from the session whose subagent works there), 3 nits; all fixed.
- r5 (fresh Opus, a543e7bb): 0 Blocking, 3 Should-fix (an interactive job and two mixes still took a PR; a job done before the window said "ended" once its process went), 3 nits. The branch is gone from a job's card instead; one helper says whether a run ever worked.
- r6 (fresh Opus, 22b0f819, that change alone): clean; 3 nits, noted under Left.
- **Next**: merged (#1198); `fleet install` and an app build.
- **Verify**: `make test-delegate test-engine`; `node --test src/fleet-day.test.js src/fleet-model.test.js`; `scripts/test_wall_browser.py delegated_runs_named`.

## Branch feat/ends-1189 (#1189): the session view's line goes all the way, to the words or the character alone
- **Slice**: `src/fleet/viewsplit.js` has a third state beside the split: `alone`, "words" or "figure" (`data-only` on the view, styled in `wall.css`). The handle, `grip.js`, only says now whether a key repeats.
- **Decided**:
  - The point of no return is halfway from a limit to the view's edge, taken on release; the drag shows the limit, dims the side that would go and says what letting go does.
  - Words only is kept in its own key (`klepsydra.session.words`), so the split stays kept beside it. Character only is never written.
  - Alone, a picture is whole (`object-fit: contain`). A cut-out stands on the theme's backdrop; an orchestrator's scene has its own blurred copy round it, and a face or an emblem the color of its own edge (`--scene`, `data-scene`, set by `fillPortrait`): no bands, no seam.
  - Words alone run to 60rem, in the middle, not the view's 1240 px: about 110 characters a line.
  - Where there is no handle (stacked, no picture, no room to slide) neither side stands alone; what was kept waits.
- **Verify**: `node --test src/fleet-viewsplit.test.js`; `scripts/test_wall_browser.py session_split_ends session_split session_view`.
- **Left**: a pointer alone still gets to an end only by a drag (WCAG 2.5.7), as #1171 left it; the way back is a button. A moving figure hidden by words alone begins again at its first frame when it is back, never loaded again. Words only shows more of a long message at once, so one read to its end comes back further up. With the character alone and a question waiting, a session that leaves the wall says so only in its dimmed button.
- **Reviewed**: r1 (fresh Opus, 84952728): 2 Should-fix (with a question waiting, each repaint took the focus off it; after a view that closed on the character alone the next opened with the focus on the handle), 6 nits; all fixed but the two under Left.
- r2 (fresh Opus, 1be571e4): clean; 2 nits: a test for a close told of late, added; the other under Left. The PR's clip then showed a fault no test had: a pointer between two pixels (a scaled screen) counted as past the right limit, so the hint stood there during any drag. Fixed, with a test.

## Branch feat/view-names-1175 (#1175): the view Today is the Timeline
- **Slice**: the view's name everywhere a person reads it (button, phone tab, shortcut list, screen reader, README and its phone picture); one pattern for a view's button: its name, then its key. "Today" stays where it means the date.
- **Decided**: code names (`day`, `clock`, `assets/today.png`) and the key T stay. The README's heading is now `#timeline-the-water-clock`.
- **Also**: on the scrolling Comfortable wall the orchestrator's bar has room for its buttons' focus ring over the cut (`grow.css`, a nit of #1173's review).
- **Verify**: `node --test src/fleet-keys.test.js`; `scripts/test_wall_browser.py bar_clears_the_ring frame_passes_behind_him`; `scripts/test_rooms_browser.py`.
- **Reviewed**: r1 (fresh Opus): 5 Should-fix (the old name in the screen reader's label, the Settings row, two docs, and the README's picture and clip), 1 nit; all fixed. r2 (fresh Opus, 65a01dc0): clean; nits fixed.
- **Next**: merged (#1196); build.

## Branch fix/view-flash-1190 (#1190): cards that change places stay behind an open view
- **Slice**: `render` in `src/fleet/wall.js` starts no view transition while anything in `OVERLAYS` (dom.js) is open, and `endUnderViews` skips a running one in the frame that a view opens in. A transition's pictures are painted over the whole page, the top layer included (MDN, `::view-transition`).
- **Decided**:
  - The frames of the slide itself look for an open view, not an event per kind of view: a menu and the settings open by `hidden`, a popover and a dialog by their own events. `OVERLAYS` stays the one list.
  - A drawer docked beside the wall is no overlay: the cards still slide, and none reaches it (tested at 1920). One that docks during a slide does end it: the slide was drawn on the whole width (tested at 1300, all four).
  - `turnTo`, the palette's fade, needed nothing: the settings hide the cards, so the fade is one picture of the page (tested).
- **Verify**: `scripts/test_wall_browser.py views_stay_on_top` (on main, up to 98% of a view's pixels change); `node --test src/fleet-speaking.test.js src/guards.test.js`.
- **Left**: at the start of a slide the cards also cross a toast in a short window, the phone's tabs and a tooltip, as on main; none is a view.
- **Reviewed**: r1 (fresh Opus, ff8951b6): 2 Should-fix (a drawer that docks during a slide; an unhandled rejection when a slide ends before it begins), 1 nit; all fixed. r2 (fresh Opus, 6b11c8d3): clean; 2 nits fixed (a docked drawer held out over the page; a comment).
- **Next**: merged (#1194); build.

## Branch feat/agy-remote-448 (#448): agy windows start with Remote Control
- **Slice**: `--remote-control` in both places that open an agy window: `hooks/klepsydra-launch.sh` (`+ New session`) and `eng_argv agy:interactive` (`fleet/engines.sh`). Headless runs never get it.
- **Verify**: `make test-launch`; `make test-delegate`; live, agy 1.6.4: a locked session connected at start.
- **Left in #448**: `fleet doctor` reports the state per pane; a card before the first prompt; the card's link.
- **Next**: live check that the lock refuses a write and a shell command with Remote Control on, asked at the terminal and from a phone; fresh review; merge; `fleet install --hooks`.

## Branch fix/helper-place (#1178): a card shows where its session works, never where a subagent does
- **Slice**: `hooks/klepsydra-fleet.sh` takes place, start folder and branch name only from the session's own events (no `agent_id`). What a subagent edits, commits or pushes goes to `helper_places` (repo, branch; 12 at most): the card says "helpers in REPO", and a red run or PR on such a branch is still its session's, in `agent_on` (`fleet/ci_watch.py`) and in Streams (`fleetDay`).
- **Decided**:
  - With only subagents' edits, the card shows the folder the session is in: that is where its own commands run, and one of several subagents' places would be chosen at random.
  - `where.own` marks a place the session itself gave. One without it is set anew at the session's next event, and a name of one word goes with it. The old branch stays in `helper_places`, as it may be the session's own.
  - A subagent that changes the branch of the session's own checkout changes the card's branch: it is the same folder.
- **Left**: "also in" of a session that already runs may still list a subagent's project: older records do not say whose it was. A subagent that writes only through Bash and commits with `git -C` or `cd` leaves no place. Once a session has left the wall, Streams knows its own last branch alone (the day log's `who`).
- **Verify**: `bash hooks/test_fleet.sh`; `python3 -I fleet/test_ci_watch.py`; `node --test src/fleet-model.test.js src/fleet-sessionview.test.js`; `cargo test -p klepsydra-fleet`.
- **Reviewed**: r1 (2ff20a75): 2 Should-fix (an older record's own branch lost its CI routing; Streams matched the session's own branch alone), 3 nits; all fixed.
- **Next**: green CI, merge, install the hook, build the app.

## Branch feat/split-1171 (#1171): the session view's line between the figure and the words slides
- **Slice**: `src/fleet/grip.js` + `grip.css` are the one handle, taken out of the side drawer, which uses it now; it knows a drag, a key and a double click, and nothing of sizes. `src/fleet/viewsplit.js` has the session view's limits and what is kept.
- **Decided**:
  - Limits, the same rule for every window: the words keep 400 px (a line of about 45 characters, the foot's buttons on one row); the picture is never wider than it is high, or a square scene would lose its foot; never narrower than 0.3 of its height for a whole figure (a theme's `stand`), 0.5 for a face or an emblem that fills its picture (DiceBear, Professions). Read off sheets of every picture of the three themes.
  - A picture covers its column at every width, so no band can show. A worker's tall cut-out has no more scene to give: he grows to a half figure. The square scenes show more.
  - Kept as the picture's share of the view (`klepsydra.session.split`), not of the app's window: the view is 1240 px at most, so a share of a wide window would be too narrow in half a screen. A window or a picture that allows less shows less and forgets nothing.
  - The first split is the style sheet's own, but where it cut a face that fills its picture (half a screen: 378 px, now 430).
  - Only the pointer that took the handle moves it (`pointerId`): `isPrimary` is false for a finger that comes down after a palm, and the drag stuck (r1).
  - The phone's page has no handle, however wide it is.
  - The drawers' handle says nothing in a tooltip: their Full screen button shows at that place.
  - The second click of a double click on a card can land on the handle that the first brought there: the page stops that `dblclick`, as it does the click.
- **Left**: WCAG 2.5.7 wants a way without a drag for a pointer alone; a drawer has its Full screen button, this handle has only its double click. A face that fills its picture has no handle in a window under 926 px (at full height), where neither side can give 48 px. The "?" sheet has no part for the session view, so its handle's keys are in the README alone.
- **Verify**: `node --test src/fleet-grip.test.js src/fleet-viewsplit.test.js src/fleet-sidepanel.test.js src/fleet-drawers.test.js`; `scripts/test_wall_browser.py session_split session_view every_drawer ledger_snaps_by_drag ledger_separator_snaps_by_keyboard`.
- **Reviewed**: r1 (fresh Opus, 2a3c720e): 1 Should-fix (a finger down after a palm left the drag stuck), 7 nits (rules without a test, no line in high contrast at rest, docs); all fixed. r2 (94006d49): clean; 3 nits, two fixed (a key or a drag against a limit overwrote the kept share; no test held a second pointer off), one left (above).
- **Merged** Dec 27, 2026 (#1180, `df75baab`); #1171 is closed.

## Branch feat/forge-data (#1174, part 1): what the board needs to know, and no view yet
- **Slice**: the queue file's lines as jobs. `jobfile.rs` reads them, `jobs.rs` adds ages and what GitHub says, `jobs_subscribe` sends one view, `src/fleet/jobs.js` says who is on a job. `ci_watch.py` gives `ci.json` two lists, `pulls` and `merged`. The format is docs/fleet.md, "The queue file".
- **Decided**:
  - Fields sit in one pair of braces after the bold name: today's lines have none there, so old lines read as before. A field that cannot be read is left out and noted; the job stays.
  - One reader, in Rust: its notes reach the view, so a second one for a check was taken out in review. `queue.jsonl` holds its cases, one a line.
  - The mark on a line counts over its section, with a note, since it says what the job is doing now.
  - A link has no state from the file: a mark near it belongs to it or to its neighbor, and only GitHub knows. `x#7` and `lab/x#7` are one link when the line names one owner.
  - A block of code is text; one that never closes is a line with a note, so it hides no job. The same for a comment: one is unclosed when another starts before its end.
  - `craft:` with a word that is no craft reads as "none", with a note.
  - No new poll: a PR's CI comes from the runs already read at its head, Done from the issue list already read for the day's figures. Only a repo's first pass, or one after the watch was off, reads that list back over three days.
  - A line that was there before the record began has a null age, never "just now".
  - The age record is of one queue file, by a hash of its path; another file begins its own. A line is forgotten a week after a read first missed it, so time with the app off does not count.
  - A line's age is kept by a hash of its name in `queue-seen.json`, so no private word is copied. `moved_at` is when it came to its section: "running for" and "moved since you looked" can use it.
  - The queue file is read when its watch, its time or its length says it changed, not on each 5 s pass. One under 2 s old is read again, since two writes can share a tick.
  - The view never goes near `phone.rs`. The phone keeps its count of 📋 lines.
  - Who is on a job: "nobody" only when the file says so. A name no live session has, or two have, is "unknown".
- # research(2026-12): a code fence is three or more of one sign, indented three spaces at most, and closes with as many or more (spec.commonmark.org/0.31.2/#fenced-code-blocks). The issue list has pull requests with `merged_at`, title and body (docs.github.com/en/rest/issues/issues).
- **The view must know**: one agent's helpers share its session, so a job done by a helper has no state, last line or question of its own. Who made a merged pull request is not known. CI is GitHub Actions only. A character's name matches in the theme worn alone. Ages start when the app first runs this version.
- **Verify**: `cargo test -p klepsydra-fleet --lib -- jobfile jobs:: queue ci::`; `node --test src/fleet-jobs.test.js`; `python3 -I fleet/test_ci_watch.py Board`.
- **Reviewed**: r1 (1a0bfcd9): 1 Blocking (a link's guessed state), 4 Should-fix, 4 nits; all fixed, and the Python check, its hook and its tests taken out.
- **Reviewed**: r2 (459ed75d): 2 Should-fix (a job written wrong under another was swallowed; `## Next (3)` read as no work by `keepalive.sh`), 4 nits; all fixed, `queue_note` in `lib.sh` too, which had the same pattern.
- **Next**: review r3, green CI, merge, `fleet install` and an app build. Then the orchestrator writes the fields into the real file, and part 2 builds the view.

## Branch fix/heph-line (#1153, first part): the frame's inner line passes behind the orchestrator
- **Slice**: `grow.css` puts the frame's inner line under his figure (it crossed his forehead where his head stands over the card's edge); the bar and the crew's plaque end inside it. Taken out of fix/queue-room (#1164), whose scrolling work is still in review, so that it ships first.
- **Verify**: `scripts/test_wall_browser.py frame_passes_behind_him`.
- **Merged** Dec 26, 2026 (#1173, `a2af7daa`). #1164 was closed unmerged.

## Branch feat/tips-cut-1127 (#1127, second half): text that is cut off is said whole
- **Slice (PR 2)**: `tips.js` finds cut text by itself: what the page's style shortens (an ellipsis, a line clamp) and is short of room now says all of its words in the same tooltip, wider (`is-text`). No call per place, so task lines, names and Streams' labels have it too, which never had one. The last 20 browser `title`s of the wall page are gone; `ui-raw-counts.json` allows none.
- **Decided**:
  - Only while it is cut (Nord, Workday do the same): text that can be read says nothing again.
  - Text takes no focus and gets no Tab stop (Primer, Workday: not for static text). The keyboard's way is a card's figure, whose session view has every text uncut (#968). A button whose own label is cut says it on Tab. A link in the queue says its address on its Copy link button.
  - `data-tip-whole` marks one line made of parts (a card's ask, which loses its middle). The tip stands at the part under the pointer: beside a standing figure the whole has no box of its own.
  - The style is asked as the pointer moves, the room only when the wait is over. A memory of the last element saved nothing that could be measured (4 to 9 us a move with and without) and could go stale, so there is none.
  - A long note on the smallest Compact card ran out under the next card with no ellipsis (on main too): its strip is as wide as the card now.
  - A menu that opens takes the tip away, as a panel and a dialog do (PR 1's r4, a nit).
  - The portrait's `Voice:` title went: the figure button has lain over it since #968 (but for the "+N" chip of a card with more than five background tasks), and the session view says it.
- **Left**: the meter (#481). A text less than one pixel too long: `scrollWidth` rounds (csswg-drafts), so it says nothing. In Streams, Tab to a lane whose name is cut (58 letters at 500 px) shows its card and the tooltip side by side: a pinned lane has no card, so the tooltip stays. A text that becomes cut under a pointer that rests on it says so once the pointer has left and come back.
- **Verify**: `node --test src/fleet-tips.test.js src/ui-parts.test.js`; `scripts/test_wall_browser.py tooltip_cut tooltips_wide tooltips_narrow`.
- **Reviewed**: r1 (fresh Opus, 699c7dcf): 1 Blocking (a cut ask on a full card said nothing), 1 Should-fix (the ring's tip threw: a drawing cannot be a popover's source), nits (a row that J leaves; the wide box and words for a screen reader alone had no test); all fixed but Streams' (Left). r2 (fresh Opus, 8d15dd5d): clean, one nit (Left). CI on 5d1b36ee: four browser cases still read `title` (`ci_watch`, `partial_mark`, `drawer_tables`, `ask_keeps_the_tool_name`); they read the app's tooltip now, and `ci_watch` hovers it.
- **Merged** Dec 27, 2026 (#1169); #1127 is closed. The app needs a build.

## Branch fix/voices-1166 (#1166): Voices follows keryx 0.14.0
- **Slice**: a `config.json` keryx cannot read is off. `voices.rs` reads the file by keryx's rules and shows Off with the reason; `voices.sh` asks `keryx status` before and after a change and records a mode only when keryx holds it.
- **Decided**:
  - `voices.sh` never parses keryx's config: `keryx status` takes about 0.5 s and starts no daemon. Its exit code is no answer (1 when any setup check fails), its JSON is.
  - Settings does read the file: asking would start processes on each open. `src-tauri/fleet/tests/voices_rules.rs` runs keryx's `Config.load` on the same files; CI's Linux Rust job checks out keryx main for it, so a new keryx setting turns it red.
  - What only Python's parser may read (NaN, half a surrogate pair, deep nesting) and a file over 64 KB show "unknown", never a guess.
  - `voices.applied` goes before the first change, so a run that fails or is killed leaves no mode applied; who may speak is set before keryx is turned on.
  - A click shows "Saved; keryx is being set."; `voices_settled` answers when the run ends and the row is read again.
  - Off over a broken file still runs `keryx off`: keryx 0.13.0 in an open session takes that file as on.
- **Verify**: `fleet heavy cargo test -p klepsydra-fleet voices` in `src-tauri`; `make test-fleet FLEET_SHARD=misc`.
  - keryx's config says off before its daemon has ended, so `voices.sh` writes `off_failed` into `keryx-paths.json` before `keryx off` and takes it out once a mode is set; `missing` there says that no keryx is installed.
- **Left**: a `keryx off` by hand that does not stop shows as Off in Settings (only `--check` asks keryx). A `fleet voices` that never starts (no WSL, no fleet commands) shows keryx's state beside the saved mode, its reason only in the app's log.
- **Reviewed**: r1 (6b25f3b3): 2 Should-fix (a failed re-apply kept the mode applied; a click showed a mode keryx did not hold), 3 nits. r2 (50b593c0): 2 Should-fix (a failed Off shown as Off; an untested check), 2 nits. All fixed.
- **Next**: PR #1176: a fresh review, green CI, merge. The app needs a build, the fleet scripts an install.

## Branch fix/plain-text: a message arrives as text, and a worker starts with no address or proxy of another's
- **Slice**: `plain_text` and `pane_paste` in `fleet/lib.sh` (rules in `fleet/plain_text.py`) are the one way text gets into a pane: `fleet send`, briefs, inbox files, `delegate msg`, and `type_exactly`. The same `plain_text` cleans what goes in without a paste: `launch.sh`'s brief (its copy in `briefs/given-SESSION.txt`), a headless brief, a delegate's `TASK.md`, and `handoff.py`'s render. `API_ENV` and `NET_ENV` (the same block in `fleet/lib.sh` and `hooks/klepsydra-launch.sh`) are what launch, the wall's own starts, delegate and headless drop; `engine_env`, in the same block, is what agy and Copilot get, from the wall and from delegate.
- **Decided**:
  - Written out, not dropped: the reader sees what was in a log. One character at a time, no sequence is parsed. A carriage return is a line break, as tmux sends every line break of a paste as one.
  - Invisible characters stay only where a script or an emoji needs them. Soft hyphens and a leading byte order mark go.
  - tmux 3.7 escapes a paste itself, 3.4 (here) to 3.6 do not; no `-S`, which older versions refuse.
  - A proxy is kept in `~/.claude/settings.json`'s `env`, where Claude Code's docs put it. agy and Copilot get its proxy and certificate variables from the same block, read inside the pane (`__engine` in `delegate.sh` and in the launcher), never on a command line.
  - A write that fails stops the send or the start (`test_a_file_that_is_handed_on_was_written_whole` reads every script for one that does not).
- **Verify**: `python3 -I fleet/test_plain_text.py`, `python3 -I fleet/test_worker_env.py`, each with `--mutate`; `make test-cap`, `make test-delegate`, `make test-launch`, `make test-headless`.
- **Reviewed**: r1 (fresh Opus): 7 findings, all fixed. r2 (fresh Opus, 452fb895): 0 Blocking, 2 Should-fix, 2 nits, all fixed in the commit after it.
- **Next**: one verify pass, green CI, merge, `make install-fleet` (the launcher is a copy). The app needs no build.

## Branch feat/tips-1127 (#1127, part of #1125): one tooltip for the whole app
- **Slice (PR 1)**: `src/fleet/tips.js` + `tips.css` are the one tooltip: one box, one set of listeners on the page. A button says its words with `setTip`, its key with `wearKeys`. Every button and icon link on the wall page has moved over, and a card's whole place row (repo, engine, GitHub, account, browser), as one line cannot have two kinds.
- **Decided**:
  - `popover="manual"`: the top layer, over any drawer, and Escape stays ours (`hint` and `auto` shut themselves on it). The browser places it: `position-area`, `position-try-fallbacks`, `position-visibility` (Chromium 125 and later; WebView2 is evergreen, 155 here).
  - The box takes no press: it lies over other buttons, so a press goes to what is under it and hides it, as with the browser's own. Whether the pointer is on it (or on the way there) is told by place, never by the event's target.
  - A page key that opens a dialog over a tip takes the tip away. So does scrolling its button out of sight.
  - The element is marked with `data-tip-on`, not a class: classes are the page's to read and to write.
  - Escape is spent on a tip that shows, unless the tip names Esc as its button's key (#1129).
  - A hover needs the pointer to move: a button that a new layout slides under a still pointer names nothing (Escape after a click in Streams was spent on such a tip). Focus that Tab brings shows its own tip over a hover's.
  - The box is hidden from a screen reader: the element's own name has the words, and `aria-description` what they add.
  - While a tip shows, one MutationObserver follows the page; none does otherwise. It must write nothing that is already so: the same `hidden` again was an endless loop.
- **The count** (Dec 26, 2026; `title` by hand is counted per file in `scripts/ui-raw-counts.json` and may only go down):
  - Moved in PR 1, in HTML: Rush, Other engines, Ignite the forge, the two edge tabs, a card's ledger chip, Clear, the browser chip. In code: New session, Settings, a card's GitHub mark, Open terminal, Session actions, Play, its ask, place row, engine and account, the session view's Open terminal, CI, Fleet, Needs you's link, Copy link, Done and Answer, Settings' search, back and clear, a drawer's full screen and close, sign-in's hold button, Streams' Pin, Unpin and Open terminal, the phone's What's new. New: a card's figure, the window's three caption buttons, a toast's Dismiss.
  - Left for PR 2, text that is cut off or explained: `wall.js` 11 (voice, delegate, `+N more` twice, error, prompt and reply, wrap-up, why, receipt, partial, a CI run's address), `queue.js` 2, `queuepanel.js` 2, `clock.js` 1 (time spent), `dom.js` 1 (a note), `drawer.js` 1 (a row's name), `settings.js` 1 (a path), `workdrawer.js` 1; and the ring's svg `<title>`.
  - Not moved: the meter (`index.html` 2, `strip.js`, `chipview.js`): its window is as small as its row, so a box in the page would be cut. #481 has it. Streams keeps its card.
- **Verify**: `node --test src/fleet-tips.test.js src/ui-parts.test.js`; `scripts/test_wall_browser.py tooltip_rules tooltips_wide tooltips_narrow`; `scripts/test_rooms_browser.py` (the view switch) and `--only keys-b`, `keys-e`, `keys-e2`, `keys-e3`.
- **Reviewed**: r1 (fresh Opus, 22ba05f8): 1 Blocking (the tip swallowed clicks meant for the button under it), 3 Should-fix (gone after a card slide with motion on; Escape spent on a tip scrolled out of sight; an empty tip when the words went during the wait), 3 nits; all fixed.
  r2 (fresh Opus, d1306c2c): r1's fixes hold; 3 Should-fix (a redraw that gave a button its focus back took a hover's tip away; the CI panel lay over a tip that then took the first Escape; a flaky wait in a browser case) and 3 nits (two rules no test held, spellings of `title`), all fixed. Two spellings stay unseen and are listed in `src/AGENTS.md`.
  r3 (fresh Opus, 40ab43d3): 2 Should-fix from one line: `beforetoggle` hears dialogs too, so a drawer that opened by itself beside the page took a tip away, and it hid whether the dialog rule works. It minds popovers alone now; both cases are tests.
- **Merged** Dec 27, 2026 (#1165), r4 clean. The app needs a build.

## Branch feat/keys-1129 (#1129, part of #1125): every shown shortcut is true, and ? lists them all
- **Slice**: `src/fleet/keys.js` is the one list. The handlers in `rooms.js`, `clock.js`, `wall.js` and `settings.js` look keys up in it; `wearKeys` puts them on a button (cap, title, `aria-keyshortcuts`); `keysheet.js` + `keysheet.css` draw the "?" sheet.
- **Decided**: in Streams the Agents button names Esc, and T while a pinned stream, a card, a message or a drawer has Esc first. A drawer's x names Esc only while Esc shuts it. The sheet is a dialog of its own: a side drawer is one at a time and shut under Settings, and there is no shared dialog yet (said on #1125).
- **Left out**: arrow keys inside a menu, a radio group or a slider (each control's standard keys). WCAG 2.1.4 (single letters need an off switch or a remap) is an issue of its own.
- **Verify**: `node --test src/fleet-keys.test.js`; `scripts/test_rooms_browser.py --only sheet`, and `keys-b`, `keys-e`, `keys-e2`, `keys-e3` side by side. Three planted breaks (A back on the Agents button in Streams, a pinned stream forgotten, a key set by hand) each turn them red.
- **Reviewed**: r1 (fresh Opus): no Blocking, 6 Should-fix (states where a label was still untrue, and ? dead over a full or narrow Needs you) and 5 nits; all fixed but one: a menu open over the wall rests every page key, and the sheet's foot says so.
  r2 (fresh Opus): r1's fixes hold; 1 Should-fix (the search named "/" while it had the focus) and 3 nits, all fixed.
  r3 (fresh Opus): r2's fixes hold; 1 Should-fix (the sheet on Esc over Amber Door's open row) and 4 nits, all fixed.
  r4 (fresh Opus): clean; 5 nits left as they are and listed in the PR.
- **Next**: PR, green CI, merge. The app needs a build.

## Branch fix/quiet-messages (#1177): a message shows only when it says something new
- **Slice**: 18 messages that said what the person had just done and could see are gone, at their source (`split.rs`, `jump.rs`, `launch.rs`, the launcher, `wall.js`, `rooms.js`). The rule is `src/AGENTS.md`, Messages; `src/commands.test.js` `SAYS` holds it for the app's commands. The pull request lists every message with its verdict.
- **Why one button stacked three**: a toast's `key` replaced only a message that was still waiting (`pending`), never one that had been said. Now one source has one message, its newest; a toast with no key shares one place with the others that have none.
- **Decided**: what goes on out of sight keeps its words (Interrupt: the card changes only once the session reports; Ignite; a launch whose terminal tab is not open yet). An Undo has a key apart, so no other message takes it away. U puts the focus on the row that came back. The meter's return is told to a screen reader alone: no button on the wall has its state. "X finished." stays for a card that is folded, scrolled away or covered.
- **Left**: on Linux, Open terminal always says "Selected the session's tmux window.": the app cannot tell there whether the terminal came forward. No one has pressed the buttons in a built app yet.
- **Verify**: `node --test src/commands.test.js src/fleet-wall.test.js src/fleet-split.test.js`; the wall suite's `split_toggle one_toast_no_header_shift undo_sends_nothing settings_keys_and_place`; the rooms suite's `--only cards`, `--only sight` and `--only layouts`; `bash hooks/test_signin.sh`; `make test-launch`; `scripts/build-windows.sh --check` (its tests move real windows).
- **Reviewed**: r1 (33bdac20): 1 Blocking (in sight was asked before the cards were drawn again, so one that folded as it finished was never told of), 3 Should-fix (only the first of two finishes was looked at; a Copilot session has no card to say it started; three finishes dropped a waiting Undo), 3 nits. All seen to fail first (rooms suite `--only sight`), all fixed. A Show card message has a button too, so a full stack drops the oldest that is no offer to undo, not the oldest without a button. The rooms now hear of a snapshot after the clock is redrawn, and the clock took the focus back from a new block's row: it takes it back only when it was lost. r2 (9025d819): no Blocking, 1 Should-fix, fixed: a full stack dropped a failure before a finish.
- **Next**: green CI, merge. The app needs a build, the launcher a `fleet install`.

## Branch fix/logs-repeats (#1048, after #1167): a repeated state is logged when it changes
- **Slice**: `flog_change`, `flog_change_end` and `flog_change_sweep` in `fleet/lib.sh`, with a count per key in `repeats/` under the state folder. Used by `send.sh` (per pane and text), `doctor.sh` (per check, by hand and by timer), the resume service's held rotation and retries, and the briefing sync.
- **Decided**: the count is in a file, as each send and each doctor run is a process of its own. A lock (`.repeats.lock`, one `flock` a call): without it 1,200 tries at once gave some 145 first lines and a count of 14 to 27; with it 1 and 1,200. What goes on is said again once a day (`FLOG_AGAIN_S`), as the log is rotated away. After an hour without a try the same failure is a first one again. Only what the log has got is counted (`FLOG_LINE`), and the file holds that line, masked. WHY holds the pane's process and session (`pane_who`), as tmux uses pane ids again. doctor's WHY leaves out ages, sizes, times and run counts and keeps every other number; a trouble its run no longer finds is closed (`check_cleared`). The briefing sync compares what git said, not only its reason.
- **Reviewed**: round 1 (a fresh reader) found four ways to lose a line, all fixed with a test each. Round 2 (another) found none that blocks: a folder nothing can be removed from ended a `set -e` caller, and a held move was closed only by the hourly sweep; both fixed. A verify round found two gaps in the masking of a WHY, fixed. CI showed that a failed push never named git's cause; a last verify round found that a moving address then counted as a new cause, fixed (`same_cause`). Every mutant of the helper is caught.
- **Left**: `could not move` lines of the resume service, which its 15 min hold spaces already; `brief refreshed`, one line for each file of an install.
- **Verify**: `python3 -I fleet/test_flog.py Repeats`; shards `doctor`, `brief`, `accounts-move` of `make test-fleet`.
- **Next**: a fresh review, green CI, merge.

## Branch fix/logs-standard (#1048): every log line names its event, and lint and CI hold it
- **Slice**: each `flog` call carries a fixed `event=fleet.AREA.WHAT` (398 added); `ci_gate.py` logs through `applog.py`; the guard's lines carry `service` and `version`; logcheck's 22 findings are settled; `make lint` and CI run `scripts/check_log_events.py` and `scripts/logcheck.sh`.
- **Decided**: messages stay word for word, as tests and `cutover.sh` read them. `ci_gate.py` never rotates `fleet.log`: flog does, under another lock and other names. It logs a hook only when it wrote one. The guard's `version` is a hash of its files, since the installed copy stands beside no checkout. `logcheck.sh` fetches techne at a pinned commit, like `ci-gate-finished.sh`.
- **Left out**: the wall page's own log lines (no event names); repeated states are the next branch, `fix/logs-repeats`.
- **Verify**: `make lint`; `python3 -I scripts/test_log_lints.py`; `python3 -I fleet/test_ci_gate.py`; `python3 -I fleet/guard/test_guard.py`.
- **Reviewed**: an independent review of dac89324 found nothing that blocks. Fixed: the lints and their suite obeyed another repo's `GIT_DIR`; the handoff logged the start of session crons' prompts; `launch.sh` printed inline `FLEET_SETTINGS` with its key; and call forms the lint missed.
- **Next**: green CI. The guard's change reaches the PC only by its own update line.

## Branch feat/hall-color (#1156): the orchestrator's card takes its color from the theme
- **Slice**: `--hall` is his ground itself, no longer a violet mixed into the card. `palette.js` `hallOf` gives it: the seed's own hue at L 0.32 C 0.06 (light: 0.86, 0.05), and copper (48) where that hue is near amber or red (`nearCall`). `wall.css` holds the two copper ones for Warm gray and Paper; Warm brown is near amber too.
- **Decided**: near Material 3's `primaryContainer`, tone 30 dark and 90 light. The opposite hue gave the warm themes blue again, and a neighbor hue gave them a red that reads as an error. An error's words are 30% red, not 34%, and what is done 34% green (it wore the plain green, 2.8 to 3.8:1). The test lays a ray over the ground in sRGB, as the browser does. Hues 18 to 107 are copper: 18 to 40 lie near an error's red fill (29).
- **Verify**: `node --test src/fleet-palette.test.js`; the wall suite's `grows`, `orchestrator_pinned`, `palette_light`, `palette_everywhere`, `palette_studio`.
- **Reviewed**: r1 (fresh Opus, d207fcf7): 1 Blocking ("Ready" was too faint), 2 Should-fix (`--hall` could stop reaching the page with tests green; reds below 28 kept their own ground), 3 nits, all fixed.
- **Next**: r2, green CI, merge, build and install with #1153 and #1155.

## Branch test/limit-order-836 (#1149): two fleet tests set their order by an event, not by a time
- **Slice**: tests only. `lqs4` holds the fake pane's limit (`limit_when`, `fleet/tests/fake_pane.py`) until `await_answer` is called, so it always lands after `await_turn` took its screen; `lqs2` waits up to 30 s, as its record and the default wait were both 1.5 s.
- **Left**: `rl3`, `agent2b` and `agent2c` read a limit in either order; the other `login_delay` cases read the login in either order and leave the record 0.5 s or more inside the wait.
- **Verify**: `make test-fleet FLEET_SHARD=launch`. With `await_turn` reading its screen after `sent_login`, `lqs4` turns red.
- **Next**: green CI, merge; it closes #1149. Nothing to install.

## Branch docs/design-rules-1125 (#1125, step 3): the shared parts are written down, and a test holds them
- **Slice**: `src/AGENTS.md` (150 lines at most) lists the shared parts, what is not one part yet, and what may not be made by hand; the top `AGENTS.md` sends its reader there. `scripts/ui-parts.mjs` reads both lists from `@part`, `@draws` and `@once` comments in the code, counts hand-made buttons and colors per file (`scripts/ui-raw-counts.json`), and writes both with `--write`; `src/ui-parts.test.js` holds it. The app itself changes in comments only.
- **Decided**: a Node test and not a Biome rule: Biome 2.6.3 lints only this repo's scripts, misses `createElement("button")` (tried), and has no count per file. A count that is too high fails too, as ESLint's unused suppressions do, so a removed button makes no room for a new one. `role="menuitem"` and `role="radio"` buttons belong to their parts. An exception is a `raw-ok: why` comment.
  The parts' own files are counted too. A count is kept with a mark of its lines, so two branches that lower the same one conflict in git; without it both write the same number, git merges it, and main goes red. The tests hold none of today's numbers, so lowering a count never breaks them.
- **Reviewed**: r1 (fresh Opus): 1 Blocking (the test held today's numbers, so the guide's own steps turned it red), 5 Should-fix (two branches at once, a file split in two, ways past the check that the guide did not name, a shared thing beside a listed part, a renamed token file) and 5 nits, all fixed; `Button off` and `Note` joined the list.
  r2 (fresh Opus): no Blocking, 2 Should-fix (an `@part` that wraps was cut short in silence; a tag or role chosen by `? :` was missed, and `wall.js` has one) and 11 nits, all fixed but the rare false alarms on a three-digit issue number and an id outside a selector, which a `raw-ok` covers.
  r3 (fresh Opus): no Blocking, 1 Should-fix (a part that one call wires for the whole page, as #1127's tooltip will be, could not be listed: `@once why` says so now) and 7 nits, all fixed; a row left under "Not one part yet" after its part has moved now fails.
  r4 (fresh Opus): clean; it did a first version of #1126 by the guide alone and nothing misled it. Four of its five nits are fixed.
- **Measured** (Claude Code 2.1.357, a probe file in `src/settings/`): `cat` on a file there did not load the folder's `AGENTS.md`; the Read tool did. Its docs say the same of `AGENTS.md`.
- **Verify**: `node --test src/ui-parts.test.js src/fleet-drawers.test.js`; `node scripts/ui-parts.mjs`.
- **Next**: `make pre-push`, green CI, merge; then #1126 to #1129, one worker each.

## Branch fix/guard-1140 (#1140): two harmless calls stay refused, and tests hold why
- **Slice**: tests and one paragraph in `docs/fleet-guard.md`; the guard's code is main's. 115 refused rows and 6 allowed ones in `test_guard.py`, from `GREP =` on.
- **Decided**: no rule for either call. Rules that let them pass helped 6 of 1,046 logged refusals and review broke both (d5d1d4cb); advice that led their refusals reached 9, and its first form led to the write itself (72ec37fc, 2b0f963f).
- **Verify**: `fleet heavy bash fleet/guard/test_all.sh checks`. With text beside a shell read as text, or a script's relative names not judged, the rows turn red.
- **Next**: green CI, merge; it closes #1140. Nothing to install.

## Branch feat/one-drawer-rules-1072 (#1072, slice 3): two tests hold the one drawer
- **Slice**: `src/fleet-drawers.test.js` reads the sources: no drawer brings a close, a width or a header of its own, and nothing it can recognise opens as a panel on the right edge; 77 planted breaches of 20 kinds are each found, and 20 lines that must stay allowed are. The wall suite's `every_drawer`
  runs every row of #1072's table on all four drawers at 1920, 1280, 960 and 450. A new drawer is named in both.
- **From #1143's second review** (clean, five nits) and an older bug it found, all fixed here: Settings gave back a drawer scrolled to its foot 63 px higher (`placeDoor()` now runs before `edge.release()`); two days' dependency rows shared one key;
  `onLayout(anew)` says the dialog was shown again, so What's new never plays in twice; what waits for a build is said as it changes; `onOpen` has no argument.
- **Verify**: `node --test src/fleet-drawers.test.js`; the wall suite's `every_drawer`.
- **Reviewed**: r1 (fresh Opus): no app bug, 4 Should-fix, all gaps in the two tests: a fixed `<aside>` at the edge, a close button of a drawer's own, no restart check for What's new and Open work, none for the expand button on focus. All closed:
  the source check knows more spellings and has a list of what must stay allowed; `every_drawer` also reads what stands at the edge (`EDGE_NOW`), the shell's parts and look (`SHELL_NOW`), a restart, and the expand button. Nine breaks of the app each fail it; a tenth, without the second `edge.start()`, changes only the moment What's new reopens.
- **Held against the research table** (`review/duet-1222/side-panel-behavior-research.md`, 22 rows, run on all four): one change, the edge is 24 px wide (WCAG 2.5.8), half in the page's gap and half in the drawer's padding. `every_drawer` now also holds the edge's size, value and arrow keys, Escape in the page, a window that narrows and widens, and 320 px.
  Kept, with a reason: Escape shuts a docked drawer the focus is in (no standard forbids it, #1072's table asks for it); Needs you also from the page, as it is a view with page keys, which the rooms suite holds; the title takes the focus only when a narrowing window leaves it behind the drawer; a native `<dialog>` and not a region (ARIA in HTML allows it no such role).
  r2 (fresh Opus): no Blocking, 1 Should-fix (Today's streams had no gap, so the wider edge took their last 12 px: a click there resized the drawer) and 4 nits, all fixed but one: Today ends where the edge begins; over the page the edge stands inside the drawer;
  it keeps the distance it was taken hold of at, and a press that does not move changes nothing; on touch the words keep clear of the button. r3 (fresh Opus): no Blocking, 1 Should-fix (the phone wall's own padding beat Today's gap in a wide window) and 2 nits, all fixed. r4 (fresh Opus): clean, 717 states swept; it found two things on the phone wall beside a docked What's new, both fixed: the × of a stream's sheet lay under the drawer (since #1143) and the usage row's end under its edge; the phone suite's `check_beside_a_drawer` holds them. Left: in full screen 12 px of the edge are on screen, and the 28 px button there does the same.
- **Next**: PR #1144 is open; a look at r4's two fixes, green CI, merge; it closes #1072.

## Branch feat/one-drawer-news-1072 (#1072, slice 2): What's new on the shared drawer
- **Slice**: `whatsnew.js` brings its list, river and character to `createSidePanel` (`art`); its own sheet code is gone. `#whatsnew-open` is a constant icon in the bar with a dot for what is new (count and makers in its tip and name); `#whatsnew-mark` is the phone's
  pill in its status sheet. A list that lands while the drawer is open joins it; a drawer that opens with the page is no look until it is shut.
- **Bar**: `barfit.js` tucks `none, tools, all, news`; under 1360 px it also tries one row with Split and Ledger under More, and of equal rows it takes the lowest. So the icon makes the bar no taller at any width `work_icon_costs_no_row` measures.
- **Verify**: `node --test src/*.test.js`; `scripts/test_whatsnew_browser.py`; the wall suite's `work_icon_costs_no_row`, `bar_overflow`, `more_presses_what_it_holds`, `calm_moves`, `calm_bar`, `one_bar`.
- **From #1142's fifth review** (clean, two nits, fixed here): the strip beside the edge ends where the content starts; a drawer opened over the Needs you page stays open as the window widens.
- **Reviewed**: r1 (fresh Opus): no Blocking, 3 Should-fix (the list emptied and replayed at each change of mode; an open drawer kept the old character set; a list that landed folded the days being read and moved the focus) and 7 nits, all fixed but one:
  with CI red and Fleet failing the bar's two rows are 11 px taller from about 1150 to 1175 px, still two rows, left as it is.
- **More** (asked after the install): Ledger and Split work from it by mouse, Enter, Space and `click()` with no focus; `more_presses_what_it_holds` keeps the first three.
- **A drag of the edge** (CI went red once in `ledger_snaps_by_drag`): the test took hold of the edge while the drawer was still sliding in, so the press landed on the words 48 px beside it (the failure's picture shows them selected). `browser_suite.grip` waits for the slide.
  Looking for a real loss found one: a session that starts to need you opened Needs you over a drag in hand, and the release threw it out again. An edge in hand now counts as busy, like typing (a message says who), and a drawer replaced mid-drag lets go of its edge; `a_drag_outlasts_the_updates` holds both.
  That fix's review (fresh Opus): clean, two wording nits, fixed.
- **Next**: merged as #1143; slice 3 is on `feat/one-drawer-rules-1072`, stacked on this.

## Branch feat/one-drawer-1072 (#1072, part of #1125): one side drawer for every panel on the right
- **Slices**: 1 (this branch) Needs you, the Ledger and Open work on `sidepanel.js` + `sidepanel.css`; 2 What's new moves onto it, keeping its character and river, and its own sheet code goes; 3 the guard test (no drawer has its own close, width or
  header code) and one browser test of every rule on all four at 1920, 1280, 960 and 450.
- **Slice 1**: `createEdge` holds what drawers share (one width, one text size, one open at a time, Settings' hold, the toasts over a modal one), `createSidePanel` builds the shell (edge, expand button, title, line, ×). Docked at 1200 px and wider,
  a modal dialog narrower, full on demand. The bar keeps its full width, so no icon moves. `carried()` and `drawer_width_of` (fleet.rs) take the largest of the old saved values until the shared key is saved; the old keys stay.
- **Decided**: Needs you stays a page at 640 px and under, and in Two rooms and Inbox and Floor; What's new and Open work get no edge tab; text size is the Settings row `drawer_text` and the Ctrl keys, no buttons in the header.
- **Verify**: `node --test src/*.test.js`; `scripts/test_rooms_browser.py`; the wall suite's `ledger_*`, `drawer_*`, `work_*`, `open_work`, `theme_list_is_dark`, `amber_door_sidepanel`, `panels_reduced_motion`, `one_bar`; `KLEPSYDRA_STAGE=klepsydra-build-drawer1072 bash scripts/build-windows.sh --check`.
- **Reviewed**: r1 (fresh Opus): no Blocking, 6 Should-fix (messages under a covering drawer, the expand button on touch, the focus at 640 px, Ctrl+wheel over the header, a drawer closed as a page, 320 px at 200%), all fixed. r2: no Blocking,
  2 Should-fix (the wheel over the header moved the page; the focus from the header's buttons at 640 px) and 5 nits, all fixed. r3: no Blocking, 4 Should-fix (keys and touch on the header moved the page, so the header now scrolls with its list; the focus from the edge at 640 px, and its test, which could not fail;
  Needs you after a start on Settings) and 4 nits, all fixed. r4: no Blocking, 1 Should-fix (a drawer shut while scrolled opened with its row under the header, whose height was measured a moment late) and 5 nits, all fixed.
- **Next**: merged as #1142. Slices 2 and 3 follow; hold the behaviour table against `review/duet-1222/side-panel-behavior-research.md` (Sat 12-26) before the last review.

## Branch feat/open-work-flow-777 (#777, part 2): one timeout hides nothing, and the day shows its work
- **Slice**: `ci_watch.py` `poll` tries a repo once more at the end of the pass (`worth_a_retry`: never after a rate limit, nor with more than `RETRY_MOST` unread), and `open_work` keeps each repo's last good counts in `ci/open-work.json`.
  `repo_flow` counts opened, closed and merged in 24 h from GitHub's issue list by update, not the search API. `ci.rs` passes `flow_24h`, `behind_minutes`, `flow_behind_minutes` and `late` to the wall (the phone gets neither of the `flow_` ones);
  `ci.js` `workView` turns them into the mark's tooltip, the table's small figures and the notes; `workdrawer.js` changes in its rows, header cells and total only.
- **Decided**: the mark warns after 4 missed passes (`MISSED_WARN`): the log since 10-29 has no run of misses of 4 or 5 passes, only of 1 to 3 or of 6 and more. A repo's CI does not wait on its 24-hour figures.
  A repo's age and its warning are about its counts alone; its 24-hour figures have an age of their own, in the line below the table, and are dropped after an hour. A rate limit, on a first or a second try, ends the second tries.
  An older count is never kept as an hourly sample. The phone keeps its net change, and gains the age of an older count.
- **Verify**: `python3 -I fleet/test_ci_watch.py`; `node --test src/fleet-ci.test.js src/fleet-phonebar.test.js`; `cargo test -p klepsydra-fleet ci::`; the wall suite's `open_work`, `work_icon_costs_no_row`.
- **Reviewed**: r1 (fresh reader): no Blocking, 5 Should-fix (a second try's rate limit did not stop the rest; late figures made the row and the phone look late; the late note's wording; the signs were explained on hover only; a private name in the docs), 4 nits, all fixed, each held by a test but the wording of docs.
- **Reviewed**: r2 (fresh reader): r1 settled, no Blocking, 2 Should-fix (long names were cut in the mark's tooltip and widened the page; after a long outage empty columns read as "none"), 4 nits, all fixed. One repo late for over an hour makes the day's total `?`, on purpose.
- **Next**: verify pass on r2's fixes, merge; then the watcher restarts and the app is installed (an app from before shows a missed repo twice, once as not read).

## Branch feat/pr-wait (#1133): one wait for CI that never says ready early
- **Slice**: `fleet/pr_wait.py` (`fleet pr-wait N --repo OWNER/REPO`) asks the base branch's protection and rulesets which checks it requires and waits for them, listed yet or not. It reads GitHub through `ci_watch.GitHub`
  (ETags, so an unchanged round costs no rate limit). The agent card, the guard's `wait-checks` advice and the docs name it; `gh pr checks --watch` still passes the guard.
- **Decided**: exit 0 means nothing failed and nothing still runs, required or not; only a failed required check ends the wait at once. One rule sets results aside (`newest`): a newer result of the same check, workflow,
  event and branch that really ran. `judge` reads one snapshot and GitHub's own clock, nothing else. No ready within a minute of a change to the pull request (`updated_at`), 3 minutes where nothing is required or no run is listed.
  Three 401, 404 or 403 (no rate limit) answers in a row end the wait with exit 3, so a wrong number does not wait an hour.
- **Verify**: `python3 -I fleet/test_pr_wait.py`, then `--mutate` (each decision broken in a copy).
- **Reviewed**: r1: 2 Blocking (a run still going was ignored; so was an older run still going), 5 Should-fix, 3 nits, all fixed, each with a test that fails on a1a805f0.
- **Reviewed**: r2: 1 Blocking (a label's run that skipped `test` hid its failure), 4 Should-fix, 2 nits, all fixed, with tests that fail on 28d15ff7. The special cases for re-runs, older runs and whole skipped runs are gone.
- **Reviewed**: r3: 0 Blocking, 2 Should-fix, both a wrong exit 3 on a healthy PR (a repo whose workflows only cover certain files; ldqis: checks skipped by a job's `if` after a draft), the second fixed by reading the workflow file at GitHub's trial merge. A failed line now names every failed check.
- **Reviewed**: r4: 1 Blocking (r3's exit 0 without a run also hid a dropped one). Decided: no run is always exit 3, and the code that read path filters is gone.
- **Next**: verify pass on r4, merge. techne's phylax still names the old command (a change of its own there).

## Branch feat/open-work-777 (#777, part 1): Open work is one icon and the shared side panel
- **Slice**: `ci.js` `workView` says what the bar's GitHub mark and the drawer show; `workdrawer.js` draws both on `sidepanel.js`, which no longer needs an edge tab. The long Open line and its popover are gone; `#backlog` stays for the
  phone's status sheet alone. `ci_watch.py` writes each repo's `full_name`; `ci.rs` passes it and the unread repos' names to the wall, never to the phone; `open_work_list` opens a list only for a repo in the last reading.
- **Bar**: "session" leaves New session under 1400 px (was 1360), and the bar's gaps close up under 1440 (wall.css) and on Streams under 1400 and 480 (clock.css), so the icon makes it no taller: measured against main at 48 widths, 1560 to 420, on
  both views, under Windows' own buttons. Without them (the Linux window) Agents is 11 px taller from 1000 to 1140, the same two rows, as its tools stand in the bar there now. In exchange More holds Split, Ledger or the sizes at more widths than before: around 1460 to 1560 with the account's badge and What's new in the bar, or with CI red.
- **Verify**: `node --test src/fleet-ci.test.js src/fleet-sidepanel.test.js`; the wall suite's `open_work`, `work_icon_costs_no_row`, `work_reflows_at_every_size`, `bar_overflow`, `calm_bar`, `one_bar`; `cargo test -p klepsydra-fleet ci::`; `python3 -I fleet/test_ci_watch.py`.
- **Reviewed**: r1 (fresh Opus): no Blocking, 4 Should-fix (a settings reset kept the panel's width; the bar grew at a few widths; the gear lay over New session's caret near 420; large text broke the names) and 6 nits, all fixed, each held by a test but the wording of comments.
- **Reviewed**: r2 (fresh Opus): no Blocking, 1 Should-fix (the gap rules reached only the bar with Windows' own title bar), 5 nits, all fixed but one: at 320 px and 200% text the table runs 7 px into the panel's padding, nothing cut.
- **Next**: merged as #1134; part 2 is the section above.

## Branch fix/windows-home-1118 (#1118): the two fixed Windows paths can be moved by a test
- **Slice**: `lib.sh`, `ci_watch.py`, `trace.py` and `prune_shots.py` build the app's data folder and the briefing folder under `FLEET_WINDOWS_HOME` when it is set. Only `fleet/tests/isolate.py` sets it, so the running fleet keeps today's paths.
  `BRIEFING_WSL_DEFAULT` stays fixed: `briefing_paths` looks for that text in `brief-tail.md`.
- **Verify**: `python3 -I fleet/tests/test_isolate.py` (the two #1118 tests), the `#1118` line of `fleet/test_fleet.sh`.
- **Next**: review until clean, tell the orchestrator before merging (live agents run `lib.sh`), merge.

## Branch fix/due-tags-1077 (#1077): a tag is a deadline, never history
- **Slice** (`src/fleet/needs.js`): `itemDue` reads the bold title's date, else a date to come after "due", "deadline", "by", "before" or "no later than" or before "due" or "deadline" in its clause, else a past one right after them or in the clause of "due", "deadline" or "before", or one up to three words before "deadline" (none of them "with", "our" or the like); a line that opens with no bold may open with its date. Links and code lose
  their digits first (`datedText`), a date in a file's name or a path is none, "Feb 1:" is a date. The wall and the phone page share this one module. `scripts/needs_scrub.py` keeps those words, so its pictures keep the chips.
- **Verify**: the four `#1077` tests in `src/fleet-rooms.test.js`; each clause of the rule taken out alone fails one of them (single words of its lists are not all tested). A grid of 80 wordings by 12 date forms: no deadline lost, no history tagged, but "(12-24)" in brackets before "deadline".
- **Reviewed**: r1 (fresh Opus): 2 Blocking (marks before the bold; "deadline is", "no later than", "end of"), both fixed; 5 Should-fix, 3 fixed. Left as they are: a link's date never counts (the issue's rule), and a passed
  date in the title stays over a later deadline in the text, since hiding a missed one is worse.
- **Reviewed**: r2 (fresh Opus): 2 Blocking ("**Form due:** 01-08"; "due back", "deadline for the form is"), fixed by reading "due" and "deadline" over their whole clause; 4 Should-fix, 3 fixed. Left: "was due 12-20, now due 01-08" says passed.
- **Reviewed**: r3 (fresh Opus): 2 Blocking ("**Deadline for the form:** 01-08", "overdue since 12-20"), 1 Should-fix, 2 nits, all fixed: a date to come after "due" is never history, so only a past one needs its clause read.
- **Reviewed**: r4 (fresh Opus): 3 Blocking ("due to the landlord 12-24"; "by" lacked the rule for dates to come; "asked for a deadline extension on 12-22"), 1 Should-fix, 1 nit, all fixed.
- **Reviewed**: r5 (fresh Opus): 2 Blocking (talk about a deadline hid a later one; r4's "by" and "before" lines lost their tag once missed), 2 Should-fix, 1 nit, all fixed. Each fix after it had a verify pass by a fresh Opus reader.
- **Reviewed**: last pass on the whole change (fresh Opus): clean. Its nits, left: "interview 01-12 (form due 01-05)" shows 01-12, as on main; "by about 12-24" gets no tag.
- **Left**: the rule reads English, so a rare wording can still miss. Where the words could mean either, it tags: "finished before the call of 12-22" and "the 12-22 deadline was extended to 01-08" say passed.
- **Next**: PR, merge; then the orchestrator installs and looks at the live app.

## Branch fix/needs-date-1111 (#1111): nothing in Needs you takes the title's room
- **Slice** (rooms.css): the first column of a row in Two rooms and Inbox and Floor holds the longest date, "Tomorrow, Wed 12-30"; what Answer says (`.ny-said`) wraps under the buttons, where it took the title's
  whole width in Amber Door and most of it elsewhere.
- **Verify**: `flow_dates` in `scripts/test_rooms_browser.py` (two layouts, four widths; each check fails with the old rule).
- **Reviewed**: r1 (fresh Opus): clean on the dates; the Answer message was its find, fixed after it and measured in all three layouts at 600 to 1920 px.
- **Next**: PR, merge.

## Branch fix/account-always-1107 (#1107, reopened): no full card loses its account
- **Seen live** at 974 px: a card on RIT-CS-DQL, worktree shots-968, branch docs/readme-shots-968, showed no account. Its repo's line was a pixel or two short of the icon, and the icon was never tried beside the branch.
- **Slice**: `accountfit.js` tries two more forms after the icon beside the repo's marks: the icon beside the branch, then the icon in the engine mark's place (`data-swap`), as wide, so nothing is cut or grows.
  The engine is still said to a screen reader and in the row's hover text. In `wall.css` the repo's widest width counts only the marks a card has.
- **Verify**: the wall suite's `account_at_every_branch` (both accounts, 432 cards a size, branches of 3 to 44 letters, two lines and one), `account_in_sight`, `labels_never_a_sliver`, `tight_cards_give_and_take`.
- **Reviewed**: r1 (fresh Opus): no Blocking, 3 Should-fix (the engine's mark stayed hidden once the second account was gone; a repo's name already cut lost 24 px more where the icon had room elsewhere; three rules no
  test held), all fixed, each fault put back and caught. Open: a card with no engine mark, on two full lines, still leaves its account out (no engine we run lacks one).
- **Reviewed**: r2 (fresh Opus): no Blocking, 1 Should-fix (half a pixel of allowance still cost a name that just fits two letters), fixed as the reviewer had tried it in a copy, and 2 nits: one test added;
  left as on main, a line with the icon beside the marks is 3 to 4 px taller than one without an account.
- **Merged** (#1113). **Next**: the live look at 974 px after the install; #1107 stays open until then.

## Branch feat/account-in-sight-1107 (#1107): the account stays in sight on a narrow Comfortable card
- **Slice**: `src/fleet/accountfit.js` gives each full card's account the largest form its row has room for: whole, whole beside the repo's marks (before the branch), its first word, that word beside the
  marks, its icon there; left out only when the icon would cut the repo or push out the branch. The first word is used only when no other account starts with it. `wall.js` `seeAccounts()` runs it on every paint
  and fit; the wall's copy is measured with whole labels, or a short form would hide that a row is short of room.
- **Verify**: `src/fleet-accountfit.test.js`; the wall suite's `account_in_sight` (five widths, three branch lengths, every form met) and `labels_never_a_sliver`.
- **Cost**: a card whose row is as it was is not tried again (`fitted`), so a quiet repaint of 24 cards costs what it did before (27 to 32 ms here, against 33 to 34 without the feature and 60 to 71 without the skip).
- **Reviewed**: r1 (fresh Opus): no Blocking, 3 Should-fix (a focused branch scrolled the row and hid the account; two rules no test held; the cost) and 4 nits, all fixed, each fault put back and caught.
- **Reviewed**: r2 (fresh Opus): no Blocking, 2 Should-fix (the skip read a row's width in whole pixels, and cards three across are thirds of one wide; no test held the scroll put back) and 2 nits
  (a card made tight lost its account for one paint), fixed, each fault put back and caught. Open: no test tells the labels mode in the skip's key, and no fault was found there.
- **Reviewed**: r3 (fresh Opus): 1 Should-fix (the account's form was part of tight.js's own key, so the two undid each other on a card near its figure's height: 30 px between paints; the key now has the
  account's whole name) and 3 nits, fixed and held by paints repeated at twelve figure sizes. Open: no test for the fit after a note opens (`noteSizes`) or after a classic scrollbar goes (`dropBar`).
- **Reviewed**: r4 (fresh Opus): 1 Should-fix, the same flip on a card with no branch, whose row went from 24 to 20 px without its account. Only step 2 changes the row's room, and at step 2 the row is now 24 px
  whatever is on it, so no form can ask for the steps again. After its words change, a card may take two paints to settle.
- **Merged** (#1109, `20095c2c`), installed 12-25; live at 974 px one card still had no account, hence the branch above. Its Needs you find, a passed date over the title in two layouts, is #1111.

## Branch feat/safari-loop-1061 (#1061, on feat/phone-comfy-1061): the orchestrator moves in Safari
- **Slice**: Safari draws no VP9 alpha, so each loop has a second copy, `-idle.mp4`, HEVC with alpha. `scripts/idle/hevc.py` makes it from the card's own frames, inside `build.sh`;
  `idle.js` `loopKind()` picks the copy: VP9 in Chromium, HEVC in WebKit on Apple's systems, none elsewhere (the still stays).
- **x265 leaves three things of Apple's profile undone**, and FFmpeg shows none of them: the alpha's full range flag, premultiplied colours and their mark, the `muxa` brand. hevc.py sets and checks them.
- **CRF 20**: nearer the source frames than the VP9 copy on a dark card and a light one (1.26 and 1.41 levels against 1.41 and 1.53 for his), 682 KB against 870; hers 752 against 1,054.
- **Encoder**: BtbN's FFmpeg n8.1 through `IDLE_HEVC_FFMPEG` (Ubuntu's 6.1 has x265 without alpha). Reading needs any FFmpeg, 6 on this PC and 8 on CI's runner: hevc.py splits the two layers itself.
- **With it**: the four nits of #1108's last review (where an arrival is said on an icon card; a check that could pass on nothing; the sheet painted after the palette).
- **Verify**: `uv run scripts/idle/test_hevc.py`, `uv run scripts/idle/check_backdrop.py`, `src/fleet-idle.test.js`, the phone suite's `check_look_edges`.
- **Seen in Safari 27.2 on macOS 26.7** (a GitHub runner, 12-25): both HEVC copies stand see-through over the page and play; the VP9 copy stands on a black box. In Playwright's WebKit there, read back
  through a canvas: edges 0.3 levels off the still, colours at most 0.7 off, and VP9's alpha drawn too (WebKit's fix of November), so a later Safari may not need this copy. Not yet seen on an iPhone.
- **Reviewed**: r1 (fresh Opus): 1 Blocking (FFmpeg 8 names the alpha layer's format otherwise, so CI's idle job would have crashed), 2 Should-fix (a loop refused in Low Power Mode never tried again; a README line)
  and 4 nits, all fixed and tested.
- **Reviewed**: r2 (fresh Opus): no Blocking, 1 Should-fix (WebKit settles Low Power Mode's refusal per element, so a refused loop needs a new one, made as the page is shown again) and 4 nits, all fixed.
- **Verified** (fresh Opus): no Blocking; 1 Should-fix, a figure below the fold, never asked, kept the refusal: every card loop that has not played is renewed with it (not "has not loaded": WebKit loads the first data unasked). On the real iPhone, try
  Low Power Mode off by Control Center too: that may not hide the page, and then nothing renews the loop.
- **Merged** (#1110, `6213ca98`). **Next**: once installed, a look on a real iPhone; #1061 stays open until then.

## Branch feat/size-switch-1090 (#1090): the cards' size is one click in the bar, and More goes
- **Slice**: `#size-switch` right of the view switch (Auto, Comfortable, Compact), a radio group (`src/fleet/radios.js`, taken out of settings.js) over the one saved `wall_density`; Split and Ledger are icons
  with a tip; Wrap up's button and its confirm are gone from the wall (the rest is #1092's). `src/fleet/barfit.js` picks the bar's layout: one row from 1360 px, else one or two; what does not fit goes
  under More, Split and Ledger first, then the sizes. `fitBar` (wall.js) lays each try out and reads it, and `data-rows` / `data-tuck` on `.bar` carry the pick to the CSS.
- **With it**: a full Needs you dragged to where it docks previews at docked width (rooms.css, found by #1103's last review).
- **With it** (Athena, 12-24, seen live at 974 px): a full card's repo, branch and account take two lines where the wall has the room, else one (`data-labels`, asked of the wall's copy after the cards' size
  and the orchestrator's are picked, so labels never cost either); what needs one more is left out whole (`labels_never_a_sliver`).
- **Verify**: `node --test src/*.test.js`; the wall suite's `size_switch bar_overflow one_bar one_line_toolbar gear_costs_no_height split_toggle`; the rooms suite's `show_card`.
- **Reviewed**: r1 (fresh Opus), no Blocking, 5 Should-fix, all fixed and each held by a test that fails without it: More's keys counted the sizes it hides; Auto's name on Today was old until pointed at;
  a chip that takes the bar to two rows left the cards scrolling (the bar's observer now has them look again). 4 nits, three fixed; left: a theme that fails to load writes its note in the bar, which grows, as on main.
- **Reviewed**: r2 (fresh Opus): 1 Blocking (the second line made Auto pick smaller cards) and 3 Should-fix (a chip's border cut by a quarter pixel; an edge of a third line with no repo; cards left small after a chip came and went),
  all fixed, each fault put back fails. Found on the way: a chip that left its half of the bar as large kept Split and Ledger under More. Left: with CI red, Fleet failing and a very long backlog label at once, the switch goes under More near 1800 px.
- **Icons**: a fresh model that had not seen them named all three rightly at first guess, and one switch apart from the views. No person has been asked yet.
- **Reviewed**: r3 (fresh Opus): no Blocking, 2 Should-fix (one card's note moved every card's labels and back; a branch left out, once tabbed to, stayed in the repo's place) and 2 nits, all fixed, both held by tests.
- **Verified** (fresh Opus): 2 Should-fix on r3's fixes (the one line held on a wall that scrolls; another window hid the branch that kept the focus), both fixed and tested.
- **Next**: a last look at those two lines, green CI on the PR, merge; then #1061.

## Planned: cards that grow into the window (#968 steps 0 to 7, its own branch on this one; mockup first, no code before it is seen)
- **Rule** (step 0, Windows 11's snap shapes): the cleanest shape wins (equal workers, straight edges, no holes), then the orchestrator is obvious in it. He is top left and takes every
  spare cell as one block, across the top row or down the left column. The left column only where the wall is at least 1.4 times as wide as high: by his figure's size alone a
  half-width window would take it too, against the sketch. Never under two columns where two cards fit. Two sessions in a wide window: 3 to 2, and he stands at the card's full height beside his words, 0.7 of its width (Athena, 12-24). Else the largest worker figure picks the columns.
- **Check**: every wall as a small thumbnail, in colour and in grey: he is picked out at once, with four and six equal cards too.
- **His marks, none by colour or movement alone**: first place, a crest with the word "Orchestrator", a neutral double frame (never amber), a violet backdrop. They replace the
  larger moving figure as his sign in Compact too (#734 may move every figure, or none).
- **The placing is one pure function** in `src/fleet/cardfit.js`, no DOM: the shape is an input beside the count, the room and the gaps; it returns the cells
  (place, size, span, which is his), and `wall.js` only draws them. It knows one shape, `auto`; #1089 (picking a shape by hand) is set aside.

## Branch feat/session-view-968 (#968, on top of feat/wall-fit-968): a click on a card opens its session, uncut
- **Slice**: `src/fleet/sessionview.js` (pure text and the grow) fills the `#portrait` dialog: the figure, then everything the card holds, whole and repainted by each
  snapshot. The hook keeps a message longer than the card's 300 characters (8,000 at most) in the session's file; `session_message` (app) and `/message/<id>` (phone
  server, only for a card the phone shows) read it when a view opens, so no snapshot carries it. On the phone a tap opens the view, with Open in Claude in it.
- **Verify**: `node --test src/*.test.js`; `cargo test -p klepsydra-fleet`; `bash hooks/test_fleet.sh`; the wall suite's `session_view portrait_dialog portrait_moves dialog_backdrop_only`; the phone suite.
- **Reviewed**: r2 (fresh Opus), no Blocking, 3 Should-fix (a cut message could look whole; a press let go off its button had no test; the session's file was readable by other
  users of a native Linux) and 4 nits, all fixed. The route has no pairing of its own: loopback or a `*.ts.net` Host, and Tailscale's rules.
- **Reviewed**: r3 (fresh Opus, on the fixes alone), 1 Should-fix (the resume service and `fleet close` rewrote the session's file readable by all: both now go through
  `put_session` in `fleet/lib.sh`) and 4 nits, all fixed.
- **Reviewed**: r4 (fresh Opus, on r3's fixes), 1 Blocking (`put_session` sat inside the day-log block two files must share) and 3 Should-fix (the browser hook wrote the
  session's file readable by all; a double click over a card's control, or a slow one, still pressed what the view uncovered): fixed. A double click is now one click by the view's state at its first, no clock.
- **Reviewed**: r5 (fresh Opus, on r4's fixes), no Blocking, 2 Should-fix: the second click of a double click on a dialog's Cancel opened the session beneath (only a first click opens one now, `firstClick`);
  `scripts-parse.test.js` read classic scripts as modules and skipped `.mjs`. Nits fixed: the README names the whole message, the hook hands the old file to jq by descriptor, never on its command line.
- **Reviewed**: r6 (fresh Opus, on r5's fixes), no Blocking, 2 Should-fix, both the same fault beside the one fixed: a figure under Cancel still opened (the rule sits in `showPortrait` now), and the transcript's
  newest words went to jq as an argument (by descriptor now, the other engines' reply too). A held modifier key no longer makes a second click a first.
- **Reviewed**: r7 (fresh Opus, on r6's fixes): clean.
- **Known limits**: a phone that counts each tap as a first click may act on a double tap's second one; `wrapup/<id>.json` keeps the default umask, as before.
- **Checked** on the no-scroll wall's code: the wall suite's view, dialog, fold and group cases (40), the phone suite (296), the hook suite (812).
- **Next**: #1097 (the no-scroll wall) merges first; then move this branch onto main, the push checks, the PR (its clip is on `pr-assets` in `968/`). Then the picked cards, on feat/cards-pick-968.

## Branch feat/wall-fit-968 (#968, closes #967): in Auto the wall never scrolls
- **Slice**: `src/fleet/cardfit.js` (pure: the sizes, the columns each allows, `pickFit`) and `wall.js`'s `wallProbe`, one unseen copy laid out for each try.
  `wearFit` writes the pick on the wall as `data-density`, `data-fit`, `data-fold`, `data-cols`; `wall.css` draws it. Spare height goes to the messages through
  `shareRoom` (`--more` lines on each card), laid out once more before it shows, since the orchestrator's card is never shorter than a worker's.
- **Packing**: before a size gives way to a smaller one the lanes' names go (`packed`, the wall without `data-lanes`) and the cards run on: with names, eight cards take six rows and fell to the smallest size in a
  half-empty 1920x1000 window. The wall suite wears layout E, which has no lanes; `groups_pack_before_cards_shrink` and the rooms suite wear them.
- **Folding**: 1 the finished cards become the `#done-strip` line, 2 the resting ones keep name and state, 3 a working one's message waits for its click, 4 the resting ones join the line.
- **Also here**: #967 (the served orchestrator card's empty column), Antigravity's old reading says when it last ran.
- **Verify**: `node --test src/*.test.js`; the wall suite's `wall_never_scrolls_700` to `_2560`, `wall_fits_while_dragged`, `served_lead_card_spans`,
  `never_scrolls_comfortable`, `comfortable_fits`; the phone and rooms suites.
- **Reviewed**: r1 (fresh Opus): a card could fold away with its menu, sign-in or focus in it, a working wall grew a scrollbar it could not lose, and a look cost too much: fixed. Its nit,
  that the smallest cards may leave half the window empty, is what the growing cards answer (planned on feat/cards-pick-968).
- **Cost** of a status change that moves a card, main-thread time at 1920x1000 (Chromium, this PC, trees measured in turn, median of 24): 8 cards 100 ms (main 40), 12 cards 144 (55),
  16 cards 185 (68), 24 cards 245 (79). Each size tried restyles every card. Tried and dropped, each inside the noise: starting from the size shown (246 to 220), a copy with empty icons (246 to 230).
  `farOver` rules a hopeless size out in one layout. It must stay a lower bound on the true height, or the pick hangs on what showed before: `picks_alike_1280` and `_1920` hold it to that.
- **Reviewed**: r2 (fresh Opus), no Blocking, 1 Should-fix: `farOver` measured rows at their widest spacing, so a wall whose groups have names could be passed over though it fitted; the 50 walls
  compared before were in layout E, which has no names. Fixed, with five of its six nits. Left: a finished cards' line opened on a very full wall takes room from the messages of others; the growing cards redo that sum.
- **Reviewed**: the verify pass of r2's fixes (fresh Opus): clean; 600,000 random walls through `rowlift.js` never put `farOver` above the true height, the nearest 22 px under.
- **Known limit**, older than this branch: with the keyboard on the repo line of a full card, a wall that only just fits can be about 30 px taller than measured, and scrolls until the focus leaves.
- **Reviewed**: the least height laid out once for both full sizes (fresh Opus): clean, 20,000 random cases the same.
- **Tests that wait**: a test that resizes the wall must wait for its look (`resized`), never a time near its own 100 ms: `picks_alike_1280` once read the size of the window before.
- **Next**: merge once CI is green. Then the session view, on feat/session-view-968.

## Branch feat/needs-streams (#1067): Needs you opens beside Streams
- **Slice**: `rooms.js` keeps the view in the wall's place (`base`) and whether Needs you is open as two states (`go`, `viewOf`). `body[data-view]` is the view in the
  wall's place; `#needs[open]` is Amber Door's drawer beside it. In Two rooms, Inbox and Floor and at phone width Needs you still covers the view, and shutting it goes back there.
  `clock.js` refits in the frame a panel moves (`ruler`, a line of no height it watches), and leaves the drawer its own keys and Escape (`keyTaken`).
- **Also** (AJ, 12-24): midnight on the hours says "00:00 Thu 24 Dec" in the text ink, the date alone where that does not fit (`calm.js` `axisLabels`); the lock's card says what its gold bands are.
- **Kept**: `poolShows()`: over live Streams a new ask raises the pool and no drawer; in a replay the drawer opens beside them.
- **Drawer over the view** (`over()`, full screen or 641 to 1199 px): the pool does not count as showing, so a new block takes the focus to its row. Picking a view docks a
  full drawer (`dock`), except Show card, which shuts it. Full screen rests the streams' loop (`clock.cover`).
- **Reviewed**: r1 (fresh reviewer, on 8e862365): no Blocking, 2 Should-fix, 2 nits; both and one nit fixed, the last (unit tests for what the browser suite covers) skipped.
- **Verify**: `node --test src/*.test.js`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py` (`--only streams` for this part,
  `--streams-shots DIR` for pictures); `scripts/test_wall_browser.py` `water_clock`, `calm_*`, `amber_door_sidepanel`.
- **Next**: CI, an independent review, merge.

## Branch fix/install-path-1021 (#1021): the services' PATH holds nothing of one session
- **Slice**: `services_path` (lib.sh) cleans a PATH: no plugin, guard, temp, worktree or virtual environment folder, no repeat, and nvm's newest Node of the same major
  that has the same `claude` and `copilot`. `fleet install` writes it into every unit. `fleet doctor` has a "service paths" row: a unit whose PATH it would change.
- A list of kept folders was the issue's idea; a filter keeps the Windows folders, which differ per PC, and any tool folder of one's own.
- Also: doctor's "preferred accounts" no longer warns of a worker whose own account already runs all the workers it may (the mover leaves it there too).
- Also: `fleet send` left its own message unsent ("mixed") when it had one line break: Claude Code shows "+1 line", and `msg_in_box` knew only "lines".
- Also (#780, first step): the day logs stay 90 days, not 2, so longer Streams spans have something to show. The app reads files by day, so Today costs the same.
- **Next**: CI, merge, a full `fleet install` at a quiet moment (it also resizes the memory slices, doctor's other warning).
- **Verify**: `make test-fleet FLEET_SHARD=doctor` (install and doctor checks), the shard with "back to the preferred account", and `python3 -I fleet/test_trace.py`.

## Branch feat/card-art-824 (#824): the fourteen workers redrawn on one canvas
- **Slice**: `assets/portraits/workers/` holds the pictures AJ's cast round kept, their prompts and `marks.json` (where each face sits, and the picture's SHA-256);
  `scripts/cut_workers.py` puts each on the shared 9:16 canvas, cuts six sizes, writes the theme's `head` and `stand` and the licences, and refuses a face
  off the shared lines or a body that stops short of, or fades at, the bottom edge. CI runs `scripts/test_cut_workers.py`.
- **Back out one picture**: take its line out of `marks.json` and its source out of the folder, run `scripts/cut-portraits.py` (it then cuts that name again) and put the theme's old line back by git.
- **Reviewed**: r1 (fresh Opus), no Blocking, 2 Should-fix (a refused cut wrote its faces; Argos's cloak squared the card's corner) and 4 nits, fixed. The verify pass: clean, two gaps in the tests and the script's crashes on a broken line, closed.
- **Next**: merge PR #1085, then the stack on it: feat/wall-fit-968, feat/session-view-968, feat/cards-pick-968; and feat/titlebar-1051.
- **Verify**: `uv run scripts/test_cut_workers.py`; `node --test src/*.test.js`; the wall suite's `workers_at_one_scale portrait_dialog figure_stands_on_its_card`.

## Branch feat/fair-1065 (#1065): agents take turns in the heavy pool's line
- **Slice**: `heavy.sh`: a ticket names its agent (the Claude Code session, "-" outside one). `first_in_line` picks the agent with the fewest runs in the pool,
  then the one that has waited longest: since its ticket came, or since that agent last had a slot when that is later. `LOCK.d/turns` keeps each start and end.
- A waiter reads the line again once it holds the door: a run may have started since. One that keeps a slot while it waits for room says so in its ticket and keeps its turn.
- **Upgrade**: waiters of the version before go by arrival alone. While one of their tickets (no agent in it) waits, all do, or two could each wait for the other.
- **Left as it was**: a script of many jobs under one `fleet heavy` keeps its slot for all of them; `docs/heavy.md` says to give each its own.
- **Reviewed**: r1 at c68f3e1e: 0 Blocking, 2 Should-fix (a big run passed by every new agent; waiters in two pid namespaces that counted
  each other's runs differently), 4 nits; all fixed but one: no test covers the second reading under the door (its window is microseconds).
- **Reviewed**: r2 at d99035f1: 2 Should-fix, both fixed: agents never seen before passed one that had waited longer, without end; a run
  killed with SIGKILL counted as running in another pid namespace, so two waiters waited for each other. 4 nits, fixed (tests, a folder in place of `turns`).
- Kept on purpose: a big run that has its turn keeps it until it fits, so a small older one waits, as behind any first in line.
- **Reviewed**: r3 at the merge of main: turns and admission held in 13 stress runs; 1 Should-fix (the count in "in line behind N" took the pool as frozen), 1 nit
  (every poll read up to 120 ended runs; now one per agent), both fixed.
- **Reviewed**: r4 at edbffb88: clean; whose turn it is never differed from before in 6,000 random lines. 3 nits left: the count can be one off with two slots or more
  (the docs say so), and a clock set back can lose when an agent last had a slot until its next one.
- **Next**: `make pre-push`, PR ("Closes #1065."), merge.
- **Verify**: `make test-heavy-lock`.

## Branch fix/watch-gone-1059 (#1059): the pane watcher never forgets a pane it let go
- **Cause**: a pane was answered for by a running `watch-panes.sh` or by a row of `watch-reported`, and between the two by nothing. One that died there, or beside
  another (`watch-panes.sh` names one pane and ends), was never GONE. A screen or a pane list that failed to read dropped a reported pane the same way.
- **Fix**: `watch-loop.sh` keeps such panes in `OWED` until a watch on them starts or they are GONE (`settle_owed`). `queue_gone` says nothing while tmux does not answer.
  A pane is in `OWED` or has a row, never both (`unowe`). A row holds the finish he was told of, not the one on the screen by then, so a later one is told too; and
  its kind, so an idle agent found at a limit is told LIMIT and one found dead DEAD, each once, whatever its last screen shows.
- **Tests** (`test_fleet.sh`, watcher shard): a stand-in `tmux` ends a pane just before or after its screen is read, blanks a screen, or lists nothing; two panes end at
  once; one ends, finishes again or reads empty as it is reported; one ends before its first watch. A failure prints the watcher's own log.
- Also: `test_heavy_lock.sh` writes its memory reading in one step and holds each level longer than a tenth of its time limit. That failure was seen once in CI (run
  51566312819) and not reproduced.
- **A dead pane** stays told until `pane_claude` finds Claude Code in it again, or its screen shows work or another finish: a command typed in
  the shell it left is not its return.
- **No TERM trap in the loop**: bash 5.2 can lose a trapped TERM that arrives while it reads a `$(...)` (1 of 90 here). TERM ends the loop by default, and `setpriv --pdeathsig` ends watch-panes with it.
- **Known limits**, as before this branch: `OWED` is in memory, so a restart of the service between two watches forgets a pane; one registered and lost, or dead,
  started again and finished, within one tick is not told; a limit hit between two watches is held as one there from the start.
- **Known limits**, new: in the shell a dead agent left, a fresh `claude` beside a background job (or in a nested shell) counts as back only once a look sees it
  work or finish; a `claude` subcommand running there at a look counts as its return, so DEAD is told again after it. A pane told DEAD before the upgrade is told once more.
- **Reviewed**: 8 fresh rounds, the last at bfb9dd26: 0 Blocking, 2 Should-fix, 1 nit, all three kept as the new known limits.
- **Next**: CI, merge, restart `fleet-watch`.
- **Verify**: `make test-fleet FLEET_SHARD=watcher`, `make test-heavy-lock`.

## Branch fix/news-tables-1062 (#1062): a table in a session's news shows its words
- **Slice**: `plainText` in `src/fleet/model.js`, the one cleaner behind a card's prompt, reply and narration on the desktop wall and the phone. A table's rows read "name: cell, cell; ...", its marks go; a pipe in prose
  or code stays. A message at the hook's length (`KEPT_CHARS` = `PROMPT_CHARS`) may have lost its end, so there alone headings with no rule yet, or half a rule, count as a table, and an opening `**` left alone goes.
- **Checked**: about 24,700 of this PC's own messages, cut at 300, leave no `|---|` outside a code block (the reviewer's run). keryx cleans the spoken text itself and already drops tables.
- **Reviewed**: r1 (fresh Opus, on 5f8b0fde): 2 Should-fix (whole messages were treated as cut; a cut after an alignment colon showed the rule), 4 nits; fixed but a quoted table (`> | a |`), which shows as on main. r2 (on 0b4bba6b): clean, 5 nits, fixed but one (a quote right under a table reads as a row).
- **Verify**: `node --test src/fleet-model.test.js`. **Next**: CI, merge.

## Branch feat/root-helpers-830 (#830, #236): the root helpers, PR 1 of 2
- **Slice**: `fleet/root/`: `wsl-defrag` with its service and timer (counts free 512 KiB blocks every 10 s, compacts under 48, drops the clean cache under 8),
  `fleet-guard-update` (installs the guard from GitHub's main at one commit, whole or not at all), `bootstrap.sh` (the one paste, printed by `paste.sh`), `update-line.txt`
  (the short line's one place), `ci-root.sh` (the real root run, GitHub's runner only). `fleet doctor` has a "root helpers" row. Docs: `docs/wsl-memory.md`, `docs/fleet-guard.md` Install.
- **Decided** (Athena, 12-24): the updater never changes code root runs; it and doctor say when a new paste is needed. The updater reads main through git, not the checkout.
- **After changing a file in `fleet/root/`**: `python3 -I fleet/root/test_root.py --write` (the hashes in `bootstrap.sh`).
- **Verify**: `python3 -I fleet/root/test_root.py`, the same with `--mutate`, `make test-fleet FLEET_SHARD=doctor`, `python3 -I fleet/guard/test_guard.py`; CI's "Root helpers, installed for real".
- **Never** run anything here as root on this PC. The first real run is AJ's paste: report it to the orchestrator with `fleet send`, after the merge (it pins main's commit).
- **Reviewed**: r1 (`/code-review medium` and a fresh Opus, on d7a69103): 1 Blocking (doctor tests), 9 Should-fix, 7 nits, all fixed. The main ones: the first paste is printed from files a session can
  write, so its commit is compared with GitHub's page and later pastes are printed by the root-owned updater; a guard made of other files than the updater knows is refused; the reserve's bound comes from the kernel's rule.
  r2 (fresh Opus, on e9add4cd): 1 Blocking (the updater still stopped at a missing file before it saw the list had changed, so CI could not pass such a PR), 2 Should-fix (doctor read well between failing
  passes; a 4 MiB block counted as one of 512 KiB), 4 nits, fixed but one: a repeat paste stopped before `daemon-reload` reads as current (it did not end in ALL DONE, and the same paste mends it).
  r3 (fresh Opus, on fabddf9c): no Blocking, 3 Should-fix (the managed entry's name was not in the compared list; after a stopped pass the paste failed for 10 minutes; doctor's hint could not be followed in an
  unfetched checkout), 2 nits, fixed. r4 (fresh Opus, on a3dbfd7b): no Blocking, 1 Should-fix (the timer's script took systemd's PATH, which begins in /usr/local), 3 nits, fixed.
  r5 (fresh Opus, on fada7260): clean, 2 nits, fixed.
- **Next**: PR 1: CI (its "Root helpers, installed for real" job is the first run as root), merge, report. Then PR 2: can Windows Hello make a signature root can check? Answer on #830 before building.

## Branch feat/meter-edge (#1050): the meter may go a little past the screen's edge
- **Slice**: `geometry.rs` holds the one allowance (`PAST`, `most_off`): Settings' place sliders run from -10% to 110%, and past an edge they count the
  meter's own size, a quarter of it at the ends, each way on its own. `keep_past` carries it through a resize, a pinned zoom, a restart and a home saved there;
  an axis that did not hang stays wholly on. `Stand` is where the meter is, where it was put and the bounds of the screen it was put on (`Stood` in main.rs, `on` in pref
  `last`): past an edge counts only if it was put past the same edge there, so a larger scale or a screen that shrank or went away pushes nothing out. A move at the
  same size counts as put there only on the same screen among the same monitors (`Stood` keeps the list); else it may be the system's doing (`now_at`). The screen comes from the rect asked for, since X11 moves later (`sent`). An older `last` has no bounds: a quarter off or
  less hung there, more was a larger screen (`Stand::guess`). `meterhand.js` `pixels` is the page's copy of the sum for the drawing and the words;
  `src-tauri/src/meter_shares.txt` holds both to one answer.
- **Found on the way**: the window-state plugin restores a corner only when it lies on some monitor, so a meter past the left or top edge reopened at its default
  place (`reopens_at`). A move to another monitor now first stands wholly on it (`way_in`, `enter`), so one past an edge there takes its scale, not the next one's.
- **Verify**: `node --test src/*.test.js`; `fleet heavy bash scripts/build-windows.sh --check`; `fleet heavy uv run -q --no-project --with playwright
  python -I scripts/test_meter_sliders_browser.py`.
- **Checked live** at fcaf85c3: all four ends, a resize in a corner, home from the tray, Reset, restarts past two corners. **Not live**: a screen that shrinks or
  goes away, another scale, a second monitor beside the edge, Linux.
- **Reviewed**: r1 at fcaf85c3: 1 Should-fix (the old place was judged against the new screen), 1 nit (Reset's words); r2 at 4e2e89cc: 2 Should-fix (a larger scale
  alone, X11's late move), 1 nit (home set outside a shrunken screen); r3 at 77c9c193: 1 Should-fix (the system moves the meter as the monitors change), 1 nit (a smaller
  scale lost the place), fixed; r4 at eafa515f: 2 Should-fix (a monitor that sleeps and wakes; the nit's fix made home and Reset jump, so it is taken out again), 2 nits. All
  settled. Known limits, in the PR: a meter straddling two screens of different scale; a window manager's own drag past another monitor's edge; a smaller scale draws a place in.
- **Next**: CI, merge.

## Branch feat/log-token-formats-654 (techne#654): the Rust and shell log writers mask published tokens
- **Done**: `mask.rs` (`tokens`, `cut_token`), `logfmt.rs` and `flog.jq` mask Anthropic, GitHub, AWS and Slack tokens in any text of a line, on the
  finished line and on stderr. A token that a cut goes through is masked before it, and a stack trace before it is measured and cut.
- The rules are the shared schema's `x-tokens`; tests in both languages hold their patterns to it, and build each kind at its real length from pieces
  (a scanner refuses a commit that holds one). `fleet/applog.py`, the schema and the samples are techne's files (`sync_logger.py --check`).
- A text over 30,000 characters reaches `jq` in a file (Linux takes no longer argument), each value ending in two dots and a NUL, so its line is no longer lost or shown raw on stderr.
- **Reviewed** (PR #1044): r1 1 Blocking, 3 Should-fix; all fixed but `ci_gate.py`'s own unmasked lines, which are #1048. r2 3 Blocking, all in the shell writer or the PR text: half a character at the end of a long text took the next
  field's name, and a long message of tokens or control characters took up to 40 s; both fixed. A token wrapped over two screen lines is #1055.
- **Next**: CI, merge.
- **Open in the logs**: page lines have no event yet but the clock's; lines of other crates have `event: null`; no run id reaches the launcher's scripts;
  most `flog` calls give no `event=`; `ci_gate.py` and the guard keep their own lines.
- **Verify**: `cargo test --lib -- mask:: logfmt::` in `src-tauri/fleet` (heavy pool), `python3 -I fleet/test_flog.py`, `bash fleet/test_forks_flog.sh`.

## Branch feat/phone-927 (#927): the phone wall's one-row header
- **Slice**: `src/fleet/phonebar.js` (pure: counts, the status button's words, the account in use, Open work's rows, a card's task), `phonetop.js` and `phonetop.css`
  (the button and two bottom sheets, made only on the served page; the app's CI, Fleet and Open popovers move into the first), the phone part of `wall.css`.
  `ci_watch.py` samples each repo's counts for its own change; the hook keeps `task`, the heading of the last brief, for a card's title.
- **Measured** (demo data, 390x844 with a notch): header 18 to 33% of the screen, now 12% in every state (7% without the notch); first card from 40 to 56% down, now 20%.
  On its side (844x390): 33% now 16%, first card from 71% down to 33%.
- **Desktop unchanged**: every box in the bar, main and cards is the same as origin/main's at 420, 480, 640, 700, 954, 1200, 1280 and 1920 px.
- **Done already by #1016**: Today's cut "Headless runs", keyboard help, ended agents twice, long legend.
- **Verify**: `node --test src/*.test.js`; `python3 -m unittest fleet.test_ci_watch`; `bash hooks/test_fleet.sh`; `cargo test -p klepsydra-fleet`;
  `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`.
- **Reviewed**: r1 (fresh Opus, on 2d5f5dee): 1 Blocking (CI not read showed as well), 5 Should-fix, 7 nits, all fixed. r2 (on d3de73ff): 1 Blocking (crashed sessions read as still water), 2 Should-fix, 5 nits, fixed.
  r3 (on 60d50161): 2 Blocking (the sheet's heading said well under a `?` button; a path with many dots held the hook), 2 Should-fix, 4 nits, fixed.
  r4 (on 1bb0e59b): 1 Blocking (any word of 1 MB for a path held the lock), fixed by a cap; 2 nits, one fixed (left: a first line with 1,000 blanks before its title gives no name).
  Found on the way: the server gives the phone an ordinal for an account, so `phone.rs` `name_accounts` names a session's account the same.
  r5 (on b7926a4a, the hook): clean, one optional nit, taken.
- **Checked** on the final page: page tests 882, phone suite 295 on the real server, 41 of 41 broken copies caught (12 of them on the final page), rooms 458. WebKit not run here: the sheet's pull and focus want a real iPhone.
- **Next**: PR #1043 is open. Athena watches CI, merges and installs (app, hook and ci_watch together); then check the live phone wall with Athena and `fleet done`.

## Branch feat/python-logger-654 (techne#654 step 3): the fleet's Python scripts log through techne's shared logger
- **Slice**: `fleet/applog.py` (techne's file, a copy) replaces three formatters in `ci_watch.py`, `prune_shots.py` and `whatsnew.py`. `fleet_version.py` gives their lines
  `flog`'s version. Every line names its event. In `ci.log`, `ci_run` is GitHub's run and `run_id` the watcher's process; `trace.py` reads both that and older lines.
- **Not here**: `ci_gate.py` and the guard keep their own lines. Page lines have no event yet but the clock's; lines of other crates have
  `event: null`; no run id reaches the launcher's scripts; most `flog` calls give no `event=`.
- **Reviewed**: r1 0 Blocking; r2 (the last) 1 Blocking: a test read the PC's real briefing folder, so it failed in CI only. All findings of both are fixed: `fleet trace`
  also reads `shots.log` and `whatsnew.log`, and two kinds of error in one second stay two incidents.
- **Next**: gate, push, CI, merge (PR #1041).
- **Verify**: `python3 -I fleet/test_flog.py PythonScripts`, `python3 -I fleet/test_ci_watch.py`, `python3 -I fleet/test_trace.py`, `bash fleet/test_keepalive.sh`,
  `bash scripts/test_build_windows.sh`.

## Branch feat/agent-card-1011 (#1011): agents are told the forms that pass before their first command
- **Slice**: `fleet/guard/agent_card.py` holds the card as a table: what each line says (with the guard's own `way()` commands), examples that must pass, some that must be refused.
  `--write` builds `hooks/klepsydra-agent-card.md`; `hooks/klepsydra-agent-card.sh` prints it at SessionStart and SubagentStart; `fleet install` copies both and registers the hook
  (it replaces the hand-made stopgap's entry, `agent-card.sh`). `fleet guard stats` counts refusals by any guard per helper and per session, from their transcripts.
- **Rows**: the kinds that were still 2% or more of a week's 646 refusals with #1018 and #1009 in.
- **Baseline**, two days to 12-23: 222 of 446 helpers refused, 1.19 each, 83 repeats; 44 of 47 sessions, 7.43 each, 154 repeats.
- **Checked**: `test_agent_card.py` (six broken copies caught), `test_guard_log.py`, the fleet suite's doctor shard (269 passed, the install row among them).
- **Reviewed**: r1 (7b72b508): 0 Blocking, 5 Should-fix, 4 nits. r2 (84a7dc54): 0 Blocking, 1 Should-fix (a loop's variable), 3 nits. All fixed but the weekly report and one nit
  (a refusal copied by a resumed session may go to the copy's file, 1 of 1,310 in a week).
  The pass on 54331e01 was clean, 4 nits, three fixed.
- **Next**: gate (its first run found three lists that must name the new files, fixed); after #1029 (#1009) is merged, merge main, gate in the pool (`FLEET_CI_GATE_JOBS=2 fleet heavy make pre-push`), PR ("Part of #1011": the weekly
  report stays open). After the install, remove the hand-made `agent-card.sh` and `.md` from the state folder. Then #1010.
- **Found on the way**: a quoted heredoc for `cat`, then `python3 FILE; bash -n OTHER` in one call, is still refused as malformed (misfire bbd2f7ae3fb3).

## Branch feat/meter-sliders-1030 (#1030): size and move the meter from Settings
- **How it goes**: `src/fleet/meterhand.js` (the sliders' hand: one call at a time each for size and place, one a frame, newest wins; a held slider
  beats the app's word) asks `spot.rs`. A place goes to the window (`move_meter`, shares of the free travel, `geometry::at_shares`); a size goes to the
  gauge's own page (`set_meter_level`, `meter_level_subscribe` in `main.js`), which sizes the window as the wheel does and saves the level. `spot::tell`
  is the one source of truth: after every sizing, move, home change and drag tick, numbered so a late reply never undoes a newer word.
- **Changed for it**: a resize grows from where the meter sat before its last resizes (`geometry::resize_base`), so sweeping up and back ends where it
  began; the pointer watcher leaves the mouse alone while a button pressed elsewhere is down, since the meter may pass under a held slider; `after` in
  `registry.js` orders a reset (shown, layout, size, place) and brings the rows the others move into it; `undoAfter` orders its Undo (size, layout,
  place, shown).
- Review r1 (independent, on PR #1035): 0 Blocking, 2 bugs, both fixed: Reset all left out the size and place the other rows were about to change; a
  move onto a monitor of another scale kept the old size as the meter's for half a second, so `place` now reads the rect back.
- Review r2 (independent, on 74c1d77b): those fixes hold; 2 leftovers, both fixed: Undo lost a place that was home before the reset; the question
  promised Size a change when only Compact's own size differed. It now asks for the size Full keeps (`lands` in `registry.js`).
- **Verify**: `node --test src/*.test.js`; `fleet heavy bash scripts/build-windows.sh --check`; `fleet heavy uv run -q --no-project --with playwright
  python -I scripts/test_meter_sliders_browser.py`; `scripts/test_wall_browser.py` with the `settings_*` cases and `gauge_opacity_slider`.
- **Not checked here**: the built Windows app: focus while the meter moves, smoothness, two monitors of different scale, place and size after a restart.

## Branch feat/calm-streams-1016 (#1016): Today is the streams
- **Slice**: `src/fleet/calm.js` (pure: row sizes, shares, Auto, what the now edge says), `clock.js` and `clock.css` (one calm layout: the app at every width, the served
  wall and the phone), `menu.js` (menu keys, shared with a card's menu), the bar's Details and More in `wall.js`. The wall's one density (`wall_density`) sizes the
  streams too, and reaches the phone in its snapshot (`phone.rs` `set_density`). On the phone: 44 px rows, the page's own scroll, a tap opens a sheet
  (`fillDetail`). The water is capped at 30 frames a second (#700). `day.js`: a card newer than the day log speaks in the stream as in the pool.
- **Left to #927**: the phone's pinned header, gauges and agent cards.
- **Verify**: `node --test src/*.test.js`; `cargo test -p klepsydra-fleet phone`; `fleet heavy uv run -q --no-project --with playwright python -I
  scripts/test_wall_browser.py` with the case names `calm_*`, `water_clock*`, `settings_over_today`, `palette_streams`, `palette_light`; `scripts/test_phone_browser.py`.
- **Reviewed** (a fresh Opus each round): r1 to r3 fixed (r3: a card's new time with its state unchanged cut the stream); r4 found no fault in the
  product's rules, one test that could not fail and four nits, all fixed; r5 is clean, its test nits fixed. Left: at 360 px **Fold runs** covers a few
  letters of "API jobs not read".
- **Fails on main too** (#935, and `never_scrolls_comfortable`, `grows`, `idle_loop` in `scripts/test_wall_browser.py`): not this branch's.
- **Not checked here**: the built Windows app, and its CPU on a real GPU. Then #700's own numbers.

## Branch fix/lock-holds-1046 (#1046, part of #1019): nine lock holds and five time limits
- `fleet/test_trace.py`: the five wall-clock limits are one check, `check_linear`: scrub's CPU time from an eighth of an input to the whole, as a power of
  its size. 1 is linear, and the bound is halfway to what a rescan gives (2; 1.5 for the staircases).
- `fleet/test_fleet.sh`: nine holds of a lock for 3 to 5 s. `changed_at_lock` holds it until the command has asked for it (`askbin/flock` writes that down),
  makes the change, then lets go. `while_held` holds it until the command is done. The watcher is asked twice, so its first refusal is over.
- **Not in it** (out of scope): the other `sleep`s of the fleet suite, #517's 2 s for a refused recover, `held()` and the `sleep 0.3` waits in `fleet/test_headless.sh`.
- **Reviewed**: r1 (fresh Opus): 0 Blocking, 2 Should-fix (the voices check missed a pass that waits and then exits 0; a service that waits with no limit
  hung the suite instead of failing), 3 nits. All fixed but one: #667's stand-in `flock` (`lockbin`) is a second one beside `askbin`'s.
  The verify pass on those fixes (fresh Opus): 0 Blocking, 0 Should-fix, 2 nits, both fixed.
- **Verify**: `python3 -I fleet/test_trace.py`; `make test-fleet FLEET_SHARD=` resume, accounts, brief, watcher, recover, misc.

## Branch feat/accounts-signin-972 (#972): sign in and see who is signed in, on the same rows
- `hooks/klepsydra-signin.sh`, a script of its own that the launcher starts (it sources nothing, #517): `signins` (one JSON line, a row a login), `signin KEY` (lines `open`, `url`, `code`,
  `done`; closing its input cancels it), `signin-name`, `signin-tab`, `signout KEY WHO`. It starts each tool's own login and reads no credentials file.
- Rules and state: `src-tauri/fleet/src/signin.rs` (`page_ok` is the only list of pages that open; `Book` is what the rows draw).
  `src-tauri/src/signin.rs` runs them; its processes start in `launch.rs`, whose log never quotes a tool on this path.
- Page: `src/fleet/signin.js` (words per state, `withSignins` joins a login to its account by id), drawn by settings.js; `loginsDue` feeds Needs you.
- Vendor rules that shaped it: Anthropic bars offering "Claude.ai login" in an app and handling its tokens, but a user may sign in to the
  unmodified Claude Code; so the button says "Sign in to Claude Code". agy exits 1 both signed out and offline, so its words decide.
  A killed `gh` refresh can lose the login, so status uses `--no-refresh`. Copilot has no status command: GitHub's SDK call `auth.getStatus`.
- The browser suite's first full runs found three faults, all fixed: Escape in the sign-out question left Settings, a row whose folder changed
  account kept the shown address, "Copied" outlived its sign-in. The phone suite's five failures are #935's.
- Checked live, status only (12-23): five logins in 1.3 s, each Claude row on its own meter account.
- **Not checked live (no real login was started or ended)**: `claude auth login` with no terminal; agy's and Copilot's too
  (with no keychain Copilot asks before it keeps its token, which nobody can answer there); the browser opening from the Windows app.
- Review r1 (fresh Opus, on 8f9a927a): 2 Blocking, 7 Should-fix, 4 nits. The two: a slow `gh` status fell back to one that renews and was
  cut short, which can lose the login (now only for a gh whose help has no `--no-refresh`); a sign-out took whichever account was there
  by then (now the page sends the account it asked about, and the script refuses another). Also fixed: an old launcher's end stopped the
  row's next sign-in, a check asked for during another was dropped, a second GitHub account made a sign-out look failed, a login with no
  plan read "Could not check", the terminal never said another account came back, a first check that failed said nothing, a login past its
  end. Each has a test and a break. Left (nit): a status tool that exits and leaves a child holding its output delays the rows.
- Review r2 (fresh Opus, on bc55e8b8): 1 Blocking, 4 Should-fix, 3 nits, all fixed. The Blocking: two sign-out questions shared one dialog,
  so one yes could sign out two accounts; now a second is refused while one is open. Also: a login that landed before its cancel still says
  who came back (`ended` tells the app nothing is left to cancel), a GitHub name does not stay for the account that follows, the launcher
  suite's usage line (the gate leaves that suite to CI: run it by hand), four guards no test noticed, a login ended while it starts, the
  folder of an ended check, and a `gh` too old to say who is signed in.
- Review r3 (fresh Opus, on dc57bae8): 0 Blocking, 1 Should-fix, 5 nits, all fixed: GitHub's sign-out names Copilot's sessions when Copilot
  could not be checked, "Check this account" only while it is signed in, a name asked for during a check is shown, no page opens after a
  cancel, the sign-in script's own names never come from the caller, an older launcher says "Run: fleet install".
- Review r4 (fresh Opus, on b6835cbf): 0 Blocking, 1 Should-fix, 4 nits, all fixed: a login that finished but could not be checked ends
  `unchecked`, and another account is said in every case; a sign-out nobody could confirm says so; `gh`'s code is read from stderr in the
  tests as in life; Copilot's `--device-code` and the log's silence on a sign-in have guards.
- Review r5 (fresh Opus, on f1bab416): 0 Blocking, 1 Should-fix, 4 nits, all fixed: after a sign-in or a sign-out the row says "Checking the
  sign-in" until a check made since has answered, never its old state (`Going::how`, `Book::left`); a key found after a login is no sign-in; a
  folder's first account that lands before a cancel is "in"; a page the app will not open is logged, without its address.
- Review r6 (fresh Opus, on 980e3016): 0 Blocking, 1 Should-fix, 4 nits, all fixed. The Should-fix, confirmed on Claude Code 2.1.354 in a
  throwaway home with no network: a logout also takes the account out of the folder's config, so a second account's row vanished with no way
  back in. The script keeps each folder's last account id (`~/.local/state/klepsydra/accounts`, the id alone); not "any folder with a
  config", which would list API folders. Also: every ending waits for its check, a first account counts though its tool then failed, a
  sign-out that did not answer is asked about again after a minute, and both checks have a guard.
- Trap: a mutation run must have its own `CARGO_TARGET_DIR`; sharing the worktree's leaves a broken build that the next `cargo test` runs.
- Review r7 (fresh Opus, on 8224c43b): 0 Blocking, 1 Should-fix, 4 nits, all fixed. The Should-fix: a check of the rows during a sign-in put
  the new account in the kept file, so "another account" was lost; the last account is now read before the login. Also: "in" needs the tool's
  own word, never the account id alone; a login whose config names nobody keeps its row; going back to the first account is no other account
  (`Book::first`); a Copilot that is over at once says nothing on stderr. The suite's PATH has the stand-ins first, so no test can start a real tool.
- Accepted: "Sign in again" fills in the current account's address, also when going back to the first (its address is kept nowhere).
- Review r8 (fresh Opus, on 95eeda3d): 0 Blocking, 1 Should-fix, 1 nit, fixed: a second try that brought the wrong account again read
  "Signed in"; now `Book::compare` holds each row against its first account until that is back or the new one is kept, whatever the script's
  word. Three guards of r7 got a test.
- Review r9 (fresh Opus, on 3ac5603c): 0 Blocking, 1 Should-fix, 4 nits, all fixed: "signed in twice" also outlives a try that came to nothing
  (`Book::twins`), and moving on from it is no other account; a line that never ends keeps 4 KB; a caller's `CLAUDE` changes nothing.
- To see in the live check: with the network off, Copilot must read "Could not check", never "Not signed in" (its own answer offline is unknown).
- Review r10 (fresh Opus, on 7a0ee387): 0 Blocking, 1 Should-fix, 3 nits, all in r8/r9's account tracking: with three folders a second
  shared account read "Signed in". `Book::first` and `twins` are gone: `Book::weigh` works out what a row says anew at each check, from the
  account it had first and the accounts every folder has now.
- Review r11 (fresh Opus, on c1469593): 0 Blocking, 1 Should-fix, 2 nits. Going back to the first account said nothing where another
  folder had taken it: the script now asks for a twin before "another account", and `weigh` looks after either word. A sign-out drops
  how the last sign-in ended.
- Review r12 (fresh Opus, on aa02b23e): 0 Blocking, 1 Should-fix, 2 nits. About one sign-in in 450 opened an address cut short, when the
  read's time limit fell inside its line: a page is now opened only from a whole line.
- Review r13 (fresh Opus, on 70e322aa): clean, 2 nits, both fixed: a folder that names no account is not said to have lost one, and the
  read after the tool has ended keeps no half line.
**Next**: PR, CI green, merge; then the sign-ins themselves on Windows. **Verify**: `bash hooks/test_signin.sh`; `node --test src/fleet-signin.test.js`;
`cargo test --workspace` in src-tauri; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_signin_browser.py`.

## Branch fix/guard-misparse (#881 #843 #929 #765 #812 #847 #859): the guard reads a command as the shell does
- **Done**: nested cases, `(( ))` as arithmetic, a cd whose failure stops its `&&` chain, a cd in the background, a pipeline over at its line's end;
  xargs into a short list of readers; `bash -n` beside programs that only read; read-only PowerShell and docker formats; `t` of the command's own;
  strings joined in Python only where the folder exists; `fleet heavy` seen through; a process start's text up to the later of its two ends.
- **Refused now, let through before**: `cd X && a & b`, braces in a copy's sources, rsync's log, temp and backup options, a line that goes on after its `||`,
  `(pat)` in a case, `read X` and `printf -v X` before `cd $X`.
- **Reviewed**: r1 (11 Blocking), r2 (10) and r3 (11) are fixed, each with a failing row first, then a mutant. Every one was a reading loosened too far. So each
  rule was measured on the week's 1,271 refused calls (one turned off at a time), and those that freed almost nothing are gone: text for `ssh tigris` (0 calls),
  prose typed into one's own tmux (2), Python with an `=` (7), `bash -n` beside programs that write or run (1). The pipeline end (50) and the hoped cd (41) stay.
  r4: 3 Blocking (a worktree the command makes counts as klepsydra's, an empty `case`, a path that ends in a newline) and 3 Should-fix, all fixed.
  r5: 2 Blocking (a worktree added behind a wrapper or moved, and a copy of one, share the main checkout's config) and 2 Should-fix, all fixed.
  r6: 2 Blocking (tar, `ln -s`, copytree and more make such a folder too; a slow `cp` of many files) and 1 Should-fix.
  r7: 2 Blocking (a worktree added into an empty folder that is there; `git init` over a copy the guard cannot see), 3 Should-fix. r4 to r7 had one cause: the
  looser `cd` rules were used for git's shared config too. So git's shared config, refs, `-c` and environment are now judged by main's own `cd` rules
  (`walk(..., careful=True)`, `Seg.careful`), and `own_repos`, `holds_git`, `ctx.names` and `ctx.near` are gone. On 2,148 real git calls none is newly refused.
  r8: 1 Blocking (`cd GONE && D=$(mktemp -d)`, then `cd "$D"` on the next line: D may be empty, and `cd ""` stays), fixed (`_Scope.gone`, `skipped`). No Should-fix.
  A last pass on the r8 fix was clean; it left #1014 (a plain value set after a failed cd), which main has too.
  CI on 02e2837d+433a9fec (PR #1015) let 6 of 1,335 mutants through. In five the guard was right and only a row was missing: a backtick no quote, a variable read fills,
  rsync's log after a space, `(( done ))` closes the loop (`(( done == "$n" ))` still needs that check), code's chdir. Each has a row now. The sixth, `(a) in a case`, tests a
  clause in `subshells` that only a pattern starting with esac reaches, `(esac-x)`: it has a row too. The guard's code is as reviewed at 433a9fec.
- **Next**: PR #1015: the review posted as a comment, CI green, comments re-read, squash-merge; then
  `git merge -s ours` of the squash into feat/guard-sed-surface (check the trees match first), and that branch's PR from `guard-dx/pr859.md`.
- **Open on purpose**: the four above; `X="tmux save-buffer .." python3 test.py`; one Python script that edits needs-you.md and other files; a cd after any `if`,
  `for` or `case` counts as unsure; a Python string of several lines naming the checkout's files; `false && cd /tmp || rm -rf fleet` (main lets it through too);
  `cp -a . X && git -C X remote remove origin` from a worktree, and the same from a folder outside klepsydra (main lets both through too).
- **Then the sed step**: branch feat/guard-sed-surface, worktree guard-sed, stacked on this one.
- **Tools** in `guard-dx/`: `mut881.py`, `changed.py` (real calls whose verdict differs, to read), `paired_ms.py` (two guards timed in turn).

## Branch feat/doctor-needs-you (#1005): fleet doctor reads AJ's needs-you list, the guard's suite does not
- **Slice**: `needs_you_check` in `fleet/doctor.sh` reads every line but the fleet's own alerts with the guard's `choice_ask` and warns with the line's number and the words that make it a
  choice. `fleet/guard/test_guard.py` tests fixed, invented lines (`AJ_STEPS`, `FLEET_CHOICES`), so no pre-push depends on a file other sessions edit.
- **Checked**: the real `fleet doctor` prints `ok needs-you list`; seven cases in `fleet/test_fleet.sh`.
- **Landed** 12-23 (PR #1007, 9b352c3a).
- **Verify**: `python3 -I fleet/guard/test_guard.py`; the doctor shard of `make test-fleet` (CI runs it).

## Branch feat/guard-heavy-940 (#940, #953): a whole test suite runs in the heavy pool
- **Slice**: `check_heavy` in `fleet/guard/fleet_guard.py` refuses a whole suite, or a run with 3 or more workers, outside `fleet heavy`, and names the pool
  command to run; it reads a make target's recipe (`Makefile`, on a budget of steps). `short_timeout` refuses `timeout N fleet heavy CMD` when N is below the
  longest logged run plus the usual wait. `fleet/heavy.sh` prints the usual and longest time.
- **Checked** on 0ac53bfb: 2,480 cases, the differential tests, the pool's own suite, a week of real calls (70 newly refused, all whole suites or 3+ workers).
- **Reviewed**: 3 rounds, each a fresh Opus; r3 is clean. Its four nits (quoting in the suggested command) are fixed on fix/guard-misparse.
- **Landed** 12-23 (PR #1006, 4aea6dde).
- **Known limit**: a suite run through a script of one's own (`sb.sh python -m pytest -n 8`) is not seen: scripts are not read.

## Branch feat/meter-accounts-555 (#555): choose which accounts the meter shows
- Kept: `prefs.json` `meter_hidden`, a list of account ids (`fleet/src/hidden.rs`), changed under one lock (`change_pref` in main.rs).
- App: `src/accounts.rs` pushes the list to both windows (`hidden_accounts_subscribe`), saves a switch, and draws the right-click menu.
- Pages: the route is worked out on every account, then `shownChips` (chips.js) drops the hidden ones and names two Claude chips.
  A portrait leaves with its account (`hides` in strip.js). All hidden: `#stub`, which opens `#settings/accounts`.
- Settings: rows made from the readings (`accountRow`, `syncAccounts`), so the change dot, Reset, Undo and search need nothing of their own.
- Phone: the server marks a hidden account's readings (`hidden: true`), and wall.js leaves them out after the route.
- Shown only in a browser with made-up accounts. **Not seen in the Windows app**: the right-click menu over the unfocused,
  always-on-top gauge (it stops raising itself while the menu is open) needs a real build, which goes through the orchestrator.
- `new_session_menu` fails two checks on main too, beside the cases #935 lists.
- Review r1 (fresh Opus, on d3ec617f): 1 Blocking (the tray's reset kept the hidden list, and its test could not see it), 5 Should-fix, 6 nits.
  All fixed but two nits, left as they are: focus after the native menu, and the switch that races a right-click on the same account.
- Fixing the preview showed two more faults: marks on top of their bars, and the little wall painted over the meter at 390 px though every
  box was right. `preview_painted_over` compares pixels for the second. Waits in the tests follow the end of the motion, not a time.
- Review r2 (fresh Opus, on 39c4236e): 1 Should-fix (two long names cut to the same letters), 6 nits. Fixed: the cut names are told apart
  (`cutApart`), a number stays with its account and never makes another's name, two untested parts have tests, the preview fits at 320 px.
  Left: a section's Reset does not reach a hidden account with no reading, since a reset never reaches past what is on screen; it comes
  back hidden, with its change dot. Alerts and the new-session dialog still use the bare label, as before the branch.
- Review r3 (fresh Opus, on 7996d1ea): clean, 4 nits. Fixed with the merge of main: no name changes as another account is hidden, a number
  another name has is passed over, and the other chips' marks have a test. Left: an account with no name beside an organisation called "Claude 1".
**Next**: independent review until clean, then the merge; then #972 (sign-in and status on the same rows) on its own branch.
**Verify**: `node --test src/*.test.js`; `cargo test --workspace` in src-tauri (it builds in WSL now that webkit2gtk-4.1 is installed);
`fleet heavy uv run -q --no-project --with playwright python -I scripts/test_accounts_browser.py`.

## Branch feat/guard-ways-989 (#989): every way out a refusal names is real, allowed and for the same job
- **Slice**: a refusal's ways out are data (`way()`, `tmux_ways`, `pr_ways`, `remove_ways`; `ctx.deny(kind, reason, *ways, path=None)`). `ways_out` in
  `fleet/guard/test_guard.py` runs each over every refused case, from its folder and from the main checkout; `WAY_JOBS` names the jobs by hand and
  `WAY_FILLS` what a blank is filled with. No verdict changes.
- **Checked** on d1dcab69: 2,309 cases; 72 new mutants killed; 24,941 real calls judged as main judges them (`replay.py`), every refusal naming a way the
  guard allows (`ways_real.py`); the mean reason 381 -> 421 characters; the same time per call (`paired_ms.py`).
- **Reviewed**: 15 rounds, each a fresh Opus. No round found a changed verdict; each Should-fix got a failing row, then a fix and a mutant. r15 is clean.
- **Next**: PR open; merge once CI is green, then `git pull --ff-only origin main` in the main checkout, `fleet install`, the guard-dx line in queue.md.
- **Left for the misreads branch** (r15's nits): a bare worktree name after a cd that may fail is filled in; `TMUX= tmux ..` and `env -u TMUX tmux ..` are read
  as the fleet's server; `cd "$R/k" && git remote remove ..` is not told to name the repository. **Left on purpose**: a loop that polls two PRs names the
  first; `sed -n X f 2>err.log` is told to edit; a malformed payload names no way.
- **The other branches of this job, stacked in this order**: `feat/guard-heavy-940` (#940, #953; worktree guard-940; in review r2; drop its `fleet heavy --help`
  part when PR #1003 merges), `fix/guard-misparse` (#881 #843 #929 #765 #812 #847 #859; worktree guard-misparse; not reviewed yet), then the sed step.
- The installed root guard is the old one, so its log lines hold no call id. The job ends with one needs-you line for the root reinstall.
- **Rate before the job**: 593 refusals of 26,102 guarded calls in 7 days, 2.3 per 100 (`fleet guard stats`).
- **Tools** in `~/.local/state/fleet-orchestrator/guard-dx/`: `ways.py` (#989's test alone, 2 s), `mutways.py`, `one_mutant.py WORD`, `anchors.py`, `replay.py`,
  `ways_real.py`, `changed.py`, `paired_ms.py`; `week/` holds the week's calls and main's verdicts.
**Verify**: `python3 -I fleet/guard/test_guard.py` (all cases), `make test-guard` (its mutants too).
**Misreads met on 12-22, cases for the misparse and sed steps**: a python heredoc whose strings `utf-8`, a newline and `w` were joined into
`klepsydra/utf-8/\n/w/utf-8` (12-23T04:37Z, cwd the main checkout; twin of the `content/\n/text` case); a quoted heredoc written with `cat` to a
scratch file whose text holds `here=$root/fleet` (read as a write to the main checkout); `umask 077` in the main checkout ("may change files");
`cd MAIN && grep ...` refused at 12-23T04:36Z (fleet guard log 68bfe36aeda3, not looked into); `sed "s|$HOME|~|"` to stdout; `sed -n 226,229p $D/docs/x.md`;
`sed -n "$(grep -n ... | cut -d: -f1),+45p" FILE`; `bash -n fleet/install.sh` (read as an install); `sed -n 1,9p $C`. Slow: a 16.5 KB heredoc took 52.6 s to
judge, a 3 MB command 54 s, and 200 KB of `://` or `a=` takes 1.5 s; the hook's limit is 15 s.

## Branch feat/guard-misfire-941 (#941): every fleet guard refusal on record, and a way to mark a wrong one
- The refusal's fleet.log line (`log_refusal`, and `record` in fleet-guard.sh) now has the id the refusal shows, the check's name,
  the `agent_id` and the `tool_use_id`. The transcript holds the call whole, so the guard writes no copy of its own.
- `fleet guard misfire [ID] [--suggestion | --right] 'WHY'`, `misfires` (judged again by the checkout's guard), `log`, `stats`:
  `fleet/guard_log.py`. A mark keeps the call, secrets redacted, in `guard-misfires.jsonl`.
- `shown()` cuts a text before it redacts it, since the patterns' time grows with the square of the length.
- Marking never changes a verdict. No refusal is made or lifted by this branch.
- Checks: `refusal_ids` in fleet/guard/test_guard.py with 24 mutants, `fleet/test_guard_log.py` (CI step "Guard log tests").
- Before (7 days to 12-23, `fleet guard stats`): 593 refusals of 26,102 guarded calls, 2.3 per 100.
- Review r1 (fresh Opus): 6 Should-fix (redaction slow and leaky, flag order, mistyped ids, a rate with no log, a log failure that
  changed the refusal), 7 nits; fixed, most by dropping the second copy of the call.
- Review r2 (fresh Opus, on 4a1867c5): 1 Should-fix (a mark kept secrets the log hides), 4 nits; all fixed. A mark is now redacted by the
  guard's patterns, then trace.py's; both places are tested on one list of shapes (`secret_shapes()` in test_guard.py).
- Review r3 (fresh Opus, on 33cb29e4): clean, 4 nits; three pattern nits fixed after it. The verify pass (on c3b87202) found
  that fix leaked escaped single quotes and nested escaped ones: fixed, and compared with the older patterns on 37,000 generated quotings
  (`diff_redact.py` in the tools folder). A last verify pass (on 6aabbd57) was clean. Known gaps it named, left as they are: a value in escaped
  quotes on the line after its name (`(?=\\*["'])` would hide it), and a quote inside a secret at three quoting levels.
**Next**: the PR is open; merge it once CI is green and its comments are read, then `fleet install` from main. Then the `friction-harvest` prompt in `~/.local/state/fleet-orchestrator/schedule.json` reads
`fleet guard stats` and `fleet guard misfires`.
**Then, in order (the brief has the details)**: #989 (each refusal's way out as data, and a test that it passes the guard and fits the job; about
65 `ctx.deny` sites, a handful of repeated ways); #940 with #953; the misparse issues #881 #843 #929 #765 #812 #847 #859; the sed surface.
**Misreads met on 12-22, cases for the misparse and sed steps**: a quoted heredoc written with `cat` to a scratch file whose text holds
`here=$root/fleet` (read as a write to the main checkout); `umask 077` in the main checkout ("may change files"); `sed "s|$HOME|~|"` to stdout;
`sed -n 226,229p $D/docs/x.md`; `bash -n fleet/install.sh` (read as an install); `sed -n 1,9p $C`. Slow: a 16.5 KB heredoc took 52.6 s to judge, and
200 KB of `://` or `a=` takes 1.5 s.
**Tools**: `~/.local/state/fleet-orchestrator/guard-dx/` holds `replay.py`, `extract.py`, `summ.py` (a week of real calls judged by a given guard;
main's on 12-22: 1,200 of 24,941 refused, 561 live) and `mut941.py` (only this branch's mutants, 40 s).
**At the job's end**: one line in needs-you.md for the root reinstall (command in docs/fleet-guard.md): until then the installed guard is the old one, so
its log lines have no check or call id.
**Verify**: `python3 -I fleet/test_guard_log.py`; `make test-guard` (last full run, before the redesign: 1077 of 1077 mutants killed).

## Branch feat/whatsnew-950 (#950): "What's new" in the wall
- Record: `fleet/whatsnew.py installed` (end of `fleet install`, never for a dry run or a failed one) writes `installed.json`; the app
  carries its own commit, compiled in as `KLEPSYDRA_BUILT` by `scripts/built-stamp.sh`. A PR is in once every part it touches is at
  or past it, so either part can be updated alone (docs/whats-new.md).
- List: `whatsnew.json`, 30 days of merges, each PR's What line and maker's face, asked of GitHub once.
- App: `fleet/src/whatsnew.rs` (the view, the follower), `src/whatsnew.rs` (commands; prefs `whatsnew_mark`, `whatsnew_seen`).
- Wall: `src/fleet/whatsnew.{js,css}`: the mark (on narrow bars it ends the counts' line, so the bar keeps its height), the sheet (a
  popover), the river. Settings: row `whatsnew_mark` with **Past updates**. Phone: `/whatsnew.json`, its look kept in the browser.
- Water runs once and rests: guards.test.js allows no endless animation.
- Shown only in the browser with demo data (`src/wall.html?demo&whatsnew`); the Windows app was compiled and tested with `--check`,
  never built or installed.
- Review r1 (fresh Opus, on 03303ff2): 4 Should-fix (the switch said a saved choice was refused; the list's folder on Debian; one number
  that is no PR lost its batch of 40; an odd list broke the writer and cost the app its stamp), 8 Minor; fixed but one, below.
- Review r2 (fresh Opus, on d6cc42d0): 1 Should-fix (the stamp stood between the stage's checks and `rsync --delete`), 4 Minor; fixed.
- Review r3 (fresh Opus, on ba7cabad): clean, 2 Minor and 3 nits, all fixed after it.
- Known: one part rolled back while the other moves on, with a look at each state, can leave a change to both unmarked.
- The wall and phone suites fail the cases #935 lists, the same on main.
**Next**: CI green, then the merge. That, `fleet install` and the app build are the orchestrator's; the
first look after them lists the last 30 days.
**Verify**: `python3 -I fleet/test_whatsnew.py`; `node --test src/*.test.js`; `cargo test -p klepsydra-fleet --lib whatsnew` in src-tauri;
`make test-fleet FLEET_SHARD=doctor`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_whatsnew_browser.py`.

## Branch fix/river-truth-973 (#973, #974): the river's line, ask, lock and chip tell the truth
- Line (#973): `hover()` set the line to `labelW + x`, but it sits inside `#wc-plot`, which starts after the names: off by 236 px (68 on
  a phone). Now `x`. Browser case `water_clock_line_under_mouse` (1920, 1280, 954, 390).
- Ask: `lockWaits` painted a background run's queue over the ask and cut it; the label read the first piece. `paint()` (day.js) now
  leaves an ask whole, so its label, the count of asks and the time waited on AJ agree. An ask older than the window reads "over".
- Lock: heavy.sh wrote `ran` only at a run's end, so a run that started at once was unseen and one that had queued still read as queued.
  It now writes `took` (slots, pool size, `until`) once the run has its slot; history.rs gives `lock.held`, `size`, `live`; `lockAt` and
  `lockWords` (day.js) word it. While an older heavy.sh wrote in the last 24 h (68 worktrees still carry one), it reads "N or more in
  use" or "Unknown", never "Free".
- Chip and drawer: "refused", not "blocked", the header's word for a session waiting on AJ.
- Recorded data: `src-tauri/fleet/tests/fixtures/history/` (12-21 ask, 12-22 lock; ids renumbered, commands left out).
- After merge: `fleet install` (heavy.sh) and an app build, both the orchestrator's. Until the first run after it, the lock reads "Unknown".
- Review r1 (fresh Opus, on 6ea38bd5): 3 Should-fix (one new `took` hid older writers; a run's other slots were lost at its end; an
  approved prompt read as one long ask), 5 Minor, all fixed.
- Review r2 (fresh Opus, on 3fd012d9): 1 Should-fix (a prompt approved within the second, or before the window, read as one long ask),
  3 Minor (a `ran` now frees a killed run's slot; a gone pid is not signalled; "No run logged", not "0 of 2 in use"); fixed.
- Phone suite: 5 failures, the same 5 on main (#935).
- Review r3 (fresh Opus, on e5480dc3): clean.
**Next**: CI green, merge, then `fleet install` and the app build (all the orchestrator's).
**Verify**: `node --test src/*.test.js`; `cargo test -p klepsydra-fleet --lib history` in src-tauri; `make test-heavy-lock`;
`fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py water_clock_line_under_mouse water_clock_labels`.

## Branch fix/menu-focus-983 (#983): keys and clicks in a card's menu do what the menu shows
- Cause 1: the browser tells of a dialog's close a task later. The End question's handler then put the focus back on the card's menu
  button, though the menu had been opened again by then; Down landed on Interrupt, one short of End session, and Enter sent it.
  `focusLost()` (dom.js): the End and Wrap up questions, the portrait and a modal side panel move the focus only when nothing in
  sight has it (or, for a question, its opener has). The question and the portrait ignore a close told of after they opened again.
- Cause 2: a card that started working under its open menu put Interrupt where End session was. `syncMenu` now only turns Interrupt
  off in place; what the menu holds is settled as it opens.
- Cause 3: a held Enter clicks at every repeat, so one hold on End session went through the question and the menu to Interrupt.
  In the menu and on its button only the first press counts. Down on the button of an open menu goes into it, never opens it afresh.
- Checks: `menu_keeps_its_focus` holds the close events back, so it needs no lucky timing; `menu_keeps_its_items` changes the card
  under the open menu; keys, mouse and touch. Each part of the fix taken out fails a cell there, in
  `end_all_ready` or in `wrapup_dialogs_close_on_change`.
- Left: End confirmed on A and B's question opened before A's close is told of loses A's end (nothing is ended; ask again).
- Review r1 (fresh Opus, on 38c8fb74): 1 Blocking (cause 2), 2 Should-fix, 3 Minor; fixed but the one left above.
- Review r2 (fresh Opus, on ef709ef8): 1 Blocking (cause 3), 1 Should-fix (the button's Down), 2 Minor; fixed.
**Next**: review r3, pre-push, PR, merge by the orchestrator.
**Verify**: `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py menu_keeps_its_focus menu_keeps_its_items`.

## Branch feat/orch-pin-951 (#951): the orchestrator's card first, a full row in split view
- Holder = `roleHolder` (model.js): the newest started of the live sessions flagged `orchestrator`, as Today's
  row picks it. wall.js marks its card `.orchestrator` (never `.slim` or dim); `lanes`/`pinFirst` (rooms.js)
  put it first, above every status lane. `.slim` replaces every `:is(.tone-done, .dim)` in the CSS.
- wall.css: at two columns (856 to 1291.98 px, Compact 852 to 1283.98) the card takes the full row, its figure
  always 350 px; rowlift.js sets `--worker-h`, so it is never shorter than a worker's, and `data-lead-row` keeps
  compact worker rows their own height. From 1292 px the tall hero spans two columns; above lanes, the row.
- Handover: one constant view-transition name (`card-orchestrator`), no arrival herald, none under reduced motion.
- Footer: `keeperName` names the holder for an orchestrator voice or a name ending "(orchestrator)";
  `lastHolder` covers the gap with none running.
- Cost: split view holds 3 comfortable or 7 compact cards unscrolled (was 4 and 8).
- Verify: `node --test src/*.test.js`; `fleet heavy uv run -q --no-project --with playwright python -I
  scripts/test_wall_browser.py orchestrator_pinned orchestrator_handover`, then the whole suite (main's own failures: #935).
- Review r1 (fresh Opus, on b6453be7): 4 Should-fix, 6 nits, all fixed (figure size fixed, lanes, compact widths, docs). r2 (fresh Opus, on df5a88ec): clean, 3 nits fixed.
- Suites after main's #959 came in (78b69c40): 745 unit tests; wall 853 pass, 15 fail, of which 14 fail on main too (#935)
  and one (held Voices key) passed on a rerun; rooms 245/0 before the merge. Merge read by a fresh Opus: no lost hunk. Shots and clip: shots/2026-12-22/klepsydra-951-*.
- Next: CI green, merge, `fleet install`, app build, live check of the card and the footer.

## Branch feat/light-streams-975 (#975): light Streams, and a light twin of every palette
On main since #976 merged (d9ddafec). The app build and install for both are the orchestrator's, after this merges.
- `fleet/palette.js`: ids `ocean:light`, `hue:210:light`; `paper` is gray's twin; `twin(id, light)`; `LIGHT_LADDER` holds the
  fixed lightnesses; `deepened()` lowers OKLCH lightness only, so a river keeps its hue. `palette.rs` accepts the same ids.
- `fleet/clock.js` + `clock.css`: every fixed colour is a token with a light value; the shader's `uLight` draws light water
  (pale middle, pigment at the banks, the banks hold 3:1). Dark token values are unchanged.
- Words use `--text-needs` / `--text-done`; the marks' `--tone-*` hold only 3:1 on a light page (a unit test keeps them apart).
- Picker: a Dark | Light switch over seven cards; the switch and the dial keep hue and scheme apart. The phone wears light too.
- Name bands are light on a light page (AJ's pick, 12-22: "easy agree!"), dark on a dark one.
- Review r1 (fresh Opus, on 76416820): 1 Blocking (the phone's gauges kept the dark ramp), 4 Should-fix, 5 Minor, all fixed. r2 (fresh Opus, on 4c90faf9): 1 Should-fix (the Route badge), 2 Minor, all fixed.
**Next**: independent review until clean, `make pre-push`, PR with CI green; the orchestrator merges, after #976.
**Verify**: `node --test src/*.test.js`; `cargo test -p klepsydra-fleet --lib palette` in src-tauri; browser cases `palette_streams
palette_light palette_everywhere palette_studio gauge_palette`; `scripts/test_phone_browser.py`.

## Branch feat/settings-reset-969 (#824, #969, #970, #971): the Settings page's next slices, part of #384
**Slices of #384** (AJ's decisions: the 12-22 comments there):
- ✅ the page and the short tray (PR #959), the tray's Troubleshooting (PR #964, 54e23448), the palette studio (PR #966,
  6311e029), each checked live in the Windows app.
- 🔄 this branch, one PR: the characters' switch (#824, that half only; the size half goes with #968), resets (#969),
  search by everyday words (#970), headings (#971).
- ✅ the What's new switch: on feat/whatsnew-950.

**Code**
- #824: `stillness()` in `fleet/idle.js` is the one signal (setting off, not known yet, or reduced motion);
  `get/set_character_motion` in `src-tauri/src/fleet.rs`. Not the phone wall: a phone follows its own system setting.
- #969: `settings/reset.js` (parts, `told`, `undoReset`, a time limit per row), `bulkReset` in `fleet/settings.js`. A binding's
  `flush()` resolves false when its last save was refused, so a choice worn before it is saved is still counted.
  A speaker list set in keryx itself is left alone: no Undo could bring it back.
- #970: `words` and ranks in `settings/registry.js`. #971: `--heading` in `fleet/palette.js`; `markReading()` marks one tab.

**Done**: four review rounds and two verify passes, the last one clean; the settings browser cases pass.
**Next**, in order:
1. The PR is a draft until the live check; its shots and clip come from that check.
2. Live check in a Windows copy on demo data, when the orchestrator allows a build; scripts and terms in
   `~/.local/state/fleet-orchestrator/settings-384-kit/RESUME.md` (last entry). Then merge, install.
3. #975, light Streams, on a branch of its own.

**Decided or deferred**
- No hue can fall under 4.5:1, so nothing is refused at run time. Forest's accent (hue 155) near done's green (165) stays.
- Loading in Paper, the wall shows dark for about 30 ms (measured live 12-22); the gauge shows none.
- A card's Undo hides under Settings during an End countdown, as before.

**Verify**
- `node --test src/*.test.js` (781), `cargo test --bin klepsydra` in src-tauri through `fleet heavy` (builds under WSL since
  webkit2gtk 2.52 is installed; AGENTS.md still says it cannot).
- Browser, not in CI: `fleet heavy uv run --no-project --with playwright python -I scripts/test_wall_browser.py settings_view
  settings_bulk_reset settings_reset_refused settings_headings_and_search character_motion`.

## Landed 12-22: #884, #882 one face allocator, one `face` field (PR #942, a56435f2)
- Design: docs/faces.md. The fleet hook's `allocate_face` gives each session one face at its start, in
  its record; crate, pages, Ledger, strip, phone, doctor, handoff and keryx only read it. Gone: own-voice
  precedence, `ceded`, `picks.json`, `castPicks`, `characterOf`, the Ledger's voices / home_voices / picks / labels.
- Clear writes `<id>.cleared` and keeps the record (clear.rs, scan.rs); the hook takes the mark away.
- The orchestrator is the session launch.sh started in his own process: its command line has `--session-id
  $KLEPSYDRA_SESSION` (`started_with`, via `argv_session`, shared with lib.sh's pane_claude). A helper with
  his name has not, and is not in his pane. By hand: `follows` + on record. delegate's windows and a tmux server
  the launcher starts drop the agent names.
- Verify: `python3 -I scripts/test_faces.py` (and `--mutate`: all killed), `bash hooks/test_fleet.sh`,
  `make test-fleet FLEET_PICK=launch|doctor|brief|resume`, `make test-launch test-delegate test-cap`, `cargo test -p klepsydra-fleet --lib`, `node --test src/*.test.js`,
  the three browser suites (wall and phone also fail on main: #935).
- Review: r1 (/code-review + reader: 5 Should-fix, fixed in 2794f8a8), r2 (3 Should-fix:
  role read from records and event order, now from the process; mutants run on failing seeds, now checked first), r3 (/code-review 5: helper with no process found,
  Clear mark lost at SessionEnd, no-theme rescans, legacy faceless orchestrators; reader 1 Should-fix: an id
  anywhere in argv passed, now the exact pair; launcher leak). Latency against main measured:
  78 vs 94 ms per tool call, 333 vs 239 ms per async session start (r3). keryx half: ajbarea/keryx#140 (safe first: with no `face` it chooses as before).
- r4 verify: 1 Should-fix (theme test on every event), fixed; keryx#140 merged (d7726d5c). Also fixed #937.
- Verify of that fix after merge (fresh Opus reader, 12-22): no bug; hook before/after identical over 756 cells,
  hook 775, delegate 210, launcher 344. Minor: only the `-r` test stopped; the `-f`/`-nt` stats stay, for
  recolouring. Should-fix, fixed in this PR: `fleet install` now also takes the four agent names out of a
  running server's environment, as it did the trace (doctor shard check, mutant killed). The live server held none.
- Deployed 12-22 00:25: `fleet install --hooks`, then fill_faces.py (~/.local/state/faces-884) wrote today's
  records' faces from the wall log; picks.json deleted; app built and installed. Live wall at 960/1920:
  four running sessions, four distinct faces, Today one row per face (shots/2026-12-22/klepsydra-884-*).
- Follow-ups: #779 (numbering a repeat), #935 (stale wall/phone browser checks), #936 (receiver test race),
  keryx#141.

## Landed 12-21: #919 the fleet guard refuses loops that poll a PR
- fleet_guard.py `check_pr_polls` (kind `poll`), called at the end of the top `analyze`. `Code` reads
  every command, those of functions, shells, substitutions, ssh, tmux and watch too, with one table of
  functions; `Code.place` puts each in its loops; `Loop.settle` finds the variables that differ per
  round. while/until/watch on the same PR: refused; for/select/while read only with a sleep.
- Passes: a PR of each round, a read right before break, exit or return, rounds that wait for `gh event
  listen` (unless the loop's condition reads the PR), `gh pr checks --watch` itself. Limits
  (docs/fleet-guard.md): script files, other languages, gh api / list.
- shellpath.py: only `Seg.ariths` (each $(( ))'s text) is new; `subshells` counts the ( )s for the poll
  check alone, so every older rule reads the shell as main does. `run_code`
  moved out of `analyze`, shared (13 mutant rows moved with it). Entry trigger: `polls`.
- Checked: case table; test_polls.py (new: loops against bash, random words for crashes); own mutants
  (132) all killed; main's verdicts on 2,881 real commands unchanged but for polls; 155 of 4,846 real
  `gh pr view/checks` commands refused, all real waits.
- Review: r1 (/code-review 11 findings, reader 5 Should-fix) and r2 (1 Blocking: a lexer change let older rules
  miss commands, taken out; 1 doc claim) and r3 (1 doc claim, no code bug) all fixed. main's own case hole: #929. Deferred, Minor: `while [[ .. ]] do`
  with no `;` (the shared reader takes the body as [['s words, for every rule).
- Landed 12-21: PR #930 squash-merged as d733500a, every CI job green, `fleet install` run. The merged
  entry refuses the loop (Bash and Monitor) and passes one read and `gh event listen`.
- Next: the root install (docs/fleet-guard.md), then one live check of a refused loop and
  an allowed read. Follow-up: #929.

## Landed 12-20: #784 every API job on the Headless runs row (PR #924, 04eb85f4)
- API config folders run no hooks, so headless jobs never reached the day log. headless.sh now
  gives each job `--session-id` and writes `headless` start / spend / end lines (`day_line`, one
  block in lib.sh and heavy.sh); history.rs builds `headless`; `end_cost` decides exact vs floor
  (`$x+`); fleet.rs raises any non-exact job from the telemetry ledger (`ledger_spend`, never drops);
  day.js / clock.js draw each job as a run with its end and spend, "API jobs unknown" if unread.
- Review r1-r5 (Opus readers, r5 clean). Installed 12-20 8:37 PM; live job live-784b on the
  installed wall: running "$0.00 so far" at the right edge, then done (shots/2026-12-20/klepsydra-784-*).
- Follow-ups: #920 (dead runner reads running until its limit), #921 (four spend edges, incl. sub-cent).
- Verify: `bash fleet/test_headless.sh`, `cd src-tauri/fleet && cargo test --lib history`,
  `node --test src/fleet-day.test.js`, `scripts/test_wall_browser.py water_clock_fits`.

## Branch fix/copilot-quota-849 (#849): a spent or unread Copilot quota is no room
- lib.sh spent_mark/spent_until/copilot_refused: "RESET MARKED_AT SOURCE" in $FLEET_STATE/spent/copilot,
  reset the 1st; written by delegate (a failed run's own line, print + interactive) and
  hooks/klepsydra-copilot-error.sh (errorOccurred, model_call only, live payload in hooks/fixtures).
  auto skips a spent lane; a delegate Copilot answer clears it and the refusal's gauge reading.
- accounts.sh: room = refusal > FLEET_COPILOT_ALLOWANCE > gh api /copilot_internal/user (undocumented
  fallback, each field optional, 0..100); writes accounts/copilot-primary/fleet-accounts.json.
- keepalive: reads accounts every unpaused pass; unknown Copilot room is no room. newest_reading:
  Claude readings only. handoff names room_source. gauge.js: a Copilot reading > 3 h shows "?".
- Review: /code-review + Opus r1 (5 Should-fix fixed), r2 clean (3 Minor fixed), verify pass mergeable.
  Mutants 27 of 28 killed (equivalent survivor: the gauge write's room filter).
- Next: push, PR (bug, engine:opus), squash auto-merge; after merge fleet install (copies the hook),
  build-windows + install, look at the strip, fleet done.

## Landed 12-20: #879 the wall header's view switch (PR #915, 133e6a9)
- Agents and Today are one `role=group` "View" of two aria-pressed icon buttons; Needs you its own
  toggle in every layout; no working count. Tooltips: rooms.js `wireTips` (hover after 400 ms,
  Tab-brought focus; Escape through `pageKey`, the rooms' key gate). Review r1-r5 + verify clean.
- Installed 12-20 7:53 AM; live served wall at 960/1920 swaps views. AJ judges (needs-you line).
  Follow-up #914 (README images). Verify: `src/fleet-viewtips.test.js`, rooms `view_switch`.

## Branch ci/split-test-job-910 (#910): the 28-minute suites job as three parallel jobs
- ci.yml: `test` (hooks, lints, keepalive, the small suites; 534 s on main's run 50499464138,
  timeout 18), `lanes` (launcher, delegate, cap, heavy lock, slice, headless, stub suites; 560 s,
  timeout 19), `forks` (fork budgets, shell lint; 590 s, timeout 20). Every step byte-identical,
  each in one job, order kept; the gate needs and reads all three. ci-gate.toml keys moved.
- Checked: parity clean; step-preservation script; the gate's own script under every result of
  every need, three mutants caught; actionlint and zizmor clean.
- Next: make pre-push, push, PR (labels ci, performance), CI timings. Do not merge.

## Branch fix/rc-footer-900 (#900, PR #905): Claude Code 2.1.352's Remote Control menu
- rc_menu (lib.sh) is the one reader of the menu, for rc_settled and remote_control_now: the
  footer a whole line (RC_FOOT_RE, both footers) among the last 4 non-blank lines, no input box;
  RC_CONTINUE from a `❯ Continue` line among the same 4. limit_menu and exit_dialog accept
  lower-case key hints (2.1.341 changelog); their 2.1.352 text is not captured.
- fake_pane `version: "2.1.352"` and `rc_pick: "disconnect"`; test_fleet "reading the screen"
  input matrix and remote_control checks; test_forks_screen oracle old_rc_menu.
- Review r1 (FIX, 3 Should-fix) fixed. Next: make pre-push, push, PR body, CI. Do not merge.
- Verify: `make test-fleet FLEET_SHARD=resume`, `bash fleet/test_forks_screen.sh`.

## Branch athena-idle-831 (#831): Athena's idle loop on the wall, at parity with Heph
- scripts/idle builds any character: `build.sh NAME TAKE` reads NAME/character.toml (take_sha256,
  grey, smoke, frames, start, crop, fade, pockets, [cut] window + crossfade, [embers], [check]
  watch + floors; character.py refuses bad values by name) and keeps NAME's ratchet baselines.
  cut.py checks the take's hash, then cuts (seam guard 1.6x) or copies a take with no [cut].
  Heph's frames are byte-identical to main's; both ratchets pass unset.
- Athena: take 2 frames 11-86 (76, 3.17 s), xfade 6, crop 12-630, no embers, no smoke. Faces from
  v2 (`cutout-portraits.py --flat`, no model). kourai-khryseai#305 merged (d0591fe), credited.
- Review: r1 (code-review 9, reader 1 Should-fix) and r2 (code-review 10, reader 1 Blocking: a
  stale test message) fixed. r3 (12-16): reader mergeable (Heph byte-identical to main, both
  builds reproduce the committed files, Athena 1.00x seam); its Minors and code-review's fixed in
  aa0534a (strict config types, unknown keys, floors >= 1, watch past crop, cut.py streams);
  verify pass mergeable, its Minors fixed next (xfade <= loop, bool for a number, Python >=3.12).
  128 mutants killed.
- Delivered score (score_athena.py on athena-idle-full.webm vs the v2 portrait lit by key.py):
  one 125 ms blink, seam 1.38 MAD, frame 0 SSIM 0.79, torso drift 0.78% of width.
- PR #885 (squash auto-merge), rebased on #876; main merged in 12-17 (IMPL.md only conflict). Next: build-windows + install, AFTER shots,
  shots/2026-12-10/klepsydra-831-*, Desktop copy, fleet done.
- Verify: `uv run scripts/idle/test_*.py`, `fleet heavy uv run scripts/idle/test_mutants.py`,
  `uv run scripts/idle/check_backdrop.py`, `node --test src/fleet-idle.test.js src/fleet-model.test.js`.

## In flight 12-17: #877 the blocked chip in the footer; one column; rows spaced by their figures (branch fix/blocked-chip-footer-877)
- The ledger line (blocked chip, partial mark) rides `footer.actions`, left of Open terminal
  (wall.html); compact keeps its foot slot (display: contents). Comfortable footer: gap 6, buttons
  padding 8, chip padding 6, an empty note's gap collapsed: "163 blocked" + Open terminal fit a cast
  card's 198 px column at 944 (about 2 px slack); marks stack, a 5-digit chip cuts its word.
- The footer's left holds one thing: an off Open terminal's reason (one line, cut) gives way to the
  marks; a note or Undo takes the slot from the marks while it speaks (as compact). A marked Open
  terminal keeps an unmarked one's width (10/6 padding): label 6 px past a 4 px mark, 4 past 6 px.
- #821's wrap under a cast figure removed: text keeps its column to the card's foot. align-self kept.
- Per-row gap: rowlift.js sets --row-lift (row's tallest rise + 8 - gap). Lane names: `laneSpacing`
  sets --lane-above and the first row's lift (name --space-6 over a standing figure's card, else
  clear of that card's art; above it --space-5 past the gap or what the row's figures need). No
  negative margin on a lane head (it stretched the h2 in its grid row; main has that too).
  liftRows runs in showDensity, else in render.
- Tests: browser figure_stands_on_its_card, chip_costs_no_row (+ Aletheia twin, note, off reason),
  row_gap_by_its_figures (+ lanes, lanes_fixture), rows_follow_a_change_of_kind (no tick, reduced
  motion, same-task measure, resizes); node fleet-rowlift, fleet-style. Mutants: scratch
  mutate877.py, 20 browser + 1 node, all killed. Full wall suite: main's 13 known failures only.
  Browser runs: pin `--with playwright==1.66.0` (cache has 1259).
- Review: r1, r2 fixed; r3 clean; two verify passes on the later delta, last clean (nits taken).
- Next: make pre-push, push, PR, auto-merge; after merge build + install, live check 960/1920,
  shots README + needs-you line.

## Branch fix/close-flake-852 (#852): a stalled wait looks once more before it gives up
- Cause: type_exactly typed `/exit ` and polled `while (( SECONDS < end ))`, reading the clock
  after the last look; a ~5 s stall past an early look ended the wait with no final look, so
  close backspaced and refused (check=typing). A 6 s SIGSTOP in the test reproduces it; the
  natural stall is inferred.
- Fix: poll_until (lib.sh) reads the clock before each try and fails only after a try begun past
  the deadline; wait_for, wait_took and close.sh's exit_wait (exit_step) all poll through it.
  The #444 close case prints close's words, log and pane keys on a miss.
- Same kind of wait in hooks/test_launch.sh (#134): '#290: its viewer killed' polls up to 10 s
  for the pane to go instead of a fixed 1 s sleep.
- Review: two fresh Opus rounds; round 2 clean (close shard 152/152, test-cap 121/121).
- Next: `make pre-push`, push, PR (Fixes #852), CI, merge, `fleet install`.
- Verify: `make test-fleet FLEET_SHARD=close`, `make test-cap`.

## Landed 12-16: #836 an expired login is no usage limit (PR #854, 03a93f7a)
- Installed 12-16 05:46; `fleet doctor` 0 failed; `fleet accounts` marks no folder expired.
- Gate fixes on the way: SC2329 directives, shellcheck pinned to 0.11.0 (#856), guard rows for
  'proc-subst shell allowed' (#857).

## Landed 12-10: #739 PR1 the CI push gate (PR #827, fda5fc5)
- make pre-push runs the CI checks a change reaches (ci-gate.toml) and stamps the tree; the
  pre-push hook refuses an unstamped branch push. Review r1 (4 Should-fix) fixed, r2 clean, two
  verify passes clean, 65 mutants killed. CI green. `fleet install` + `fleet doctor` (0 failed);
  the live hook runs fleet/ci_gate.py in the main checkout and refused an unstamped push live.
- Pushed with --no-verify once: the recover shard hangs locally on main too (#828); CI ran it
  green. doctor and accounts-review shards run past 8 min locally (friction line 12-10).
- Next: PR2 (techne feat/phylax-hook-bypass-739) and PR3 (ci_watch repeat loop), fresh sessions;
  #828 so a change reaching recover can be stamped. Re-measure 12-16 with `fleet ci-stats 7`
  (baseline 12-09: klepsydra 47% cancelled, 0.96 red/merged PR; techne 30%, 0.94).

## Landed 12-09: #808 the guard reads sed and wrappers as the tools read them (PR #823)
- sed_program (compile.c grammar) and sed_argv (getopt_long) read sed as GNU sed 4.9 does; each
  wrapper's options from its own getopt table (shellpath.WRAPPER_GETOPT); launched_segs gives every
  program find, xargs or env -S launches the stdin, pipe and parallel rules; env -S split as GNU env.
- 33 review rounds (code-review medium + fresh Opus); round 33 clean. Rounds 1-32 detail: IMPL.md
  at 7611eb1 in PR #823's commits.
- Filed from the last rounds: #825 (time -o, xvfb-run -e writes), #826 (relative symlink in a
  subfolder); earlier: #812-#816, #820. #765 keeps its non-sed rows (function t, ssh text, deadline).
- Left after merge: `fleet install`; AJ's root install (docs/fleet-guard.md, needs-you line);
  then `fleet doctor` reads the guard installed and three of the PR's false positives replay live.
- Verify: `python3 -I fleet/guard/test_guard.py`, `python3 -I fleet/guard/test_sed.py 2500 SEED`,
  `GUARD_MUTANT_ONLY=name python3 -I fleet/guard/test_guard.py --mutate`; `make test-guard` in CI.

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

## Mutant sweep after round 33 (CI run 48408126831: 921 of 933 killed)

- Done: all 12 fixed. Stale anchors re-pointed (rbash in the shell tuple, option_width's valued
  short letter, flock's one operand). A sed under a launcher under another is now also judged by
  the outer launcher's rule (`find 1e -exec xargs sed -- {}` ran the found path 1e as a script);
  cases kill the nested-launcher mutants. bash -c -- CODE, an option before any wrapper, coproc
  time { got cases. Dead code removed with its mutant: program_positions' loose fallback (tables
  now read command -p exactly) and names_function's function arm (lead() reads the name either
  way). esac) after ( inside a $(..) closes the case as bash 5.2 reads it. test_all mutate output:
  a stale anchor points at its own MUTANTS row, past 9 survivors the tenth annotation names the rest.
- Verify: local test-guard in parts: cases 2091/0, differential 5 seeds 0 let through, paths 0,
  sed 3 seeds 0, mutants 931 of 931 killed, superset 0 let through.
- Next: an independent Opus review round of the diff since b0213dc, CI green, then squash-merge.

## Branch browser-ci-659 (#659, #669, #1058): the wall, phone and rooms browser suites in CI
- **Slice**: `.github/workflows/browser.yml` runs what `scripts/ci-gate-browser.sh --plan` lists: the wall in parts, phone, rooms. `scripts/browser_suite.py`
  picks a part's cases at run time by `scripts/wall-case-seconds.json` (no case is moved or renamed: cards-968 has open branches on that file), and leaves
  a picture of each open page when a check fails. An unknown case name, or a case that checks nothing, now fails.
- **Done**: 14 red wall cases mended, each with its cause (#669's Start panel, a list a later name replaced, a light check on a dark wall, the runner's
  missing Inter, #1058's race and the same one in `pick_density`: rows still gliding when a slow frame outlasted a fixed wait); `ci.yml` calls `browser.yml`,
  which the required gate does not wait on yet.
- **Broken on purpose** (a scratch branch, gone): a phone button of 30 px turned the phone job red; a first wall break, the size observer, passed every wall job, since the
  next data update mends it (#1086); a row 6 px too tall turned `settings_over_today` red, one check, 60 px against 54 (run 51646986041).
- **Five clean runs** on b660548b, 2,102 checks each, longest job 574 s.
- **Next**: merge. Later, after stable runs on main: a `[[check]]` in ci-gate.toml and the gate job's `needs`.
- **Reviewed** (PR #1081): r1 (fresh Opus, on 31a1dd5c): 0 Blocking, 3 Should-fix (the jobs' wiring was untested; two comments named a check that is not there; the
  pull request path had not run yet), 5 nits; all fixed. r2 (fresh Opus, on a40269ec): 0 Blocking, 1 Should-fix (two lines of browser.yml
  that could turn the gate green were held by no test), 5 nits; all fixed. r3 (fresh Opus, on e46654e7): clean, 3 nits, fixed. r4 (fresh Opus, on a777f617): 2 Should-fix (the new diagnostic named causes it had not measured; no test held that it speaks), 2 nits; rewritten. r5 (fresh Opus, on b660548b): 1 Should-fix (it blamed the page for frames the case plays itself), 3 nits, fixed. Verify pass on 324db584: clean, 1 nit, fixed. 67 mutants of the script, the workflow and the suites' ends are all caught.
- **First pull request run** (51629062551): one flip, `settings_text_and_reset`: `calm_flow` left up to half a minute of drawing queued in the one GPU process, so the next
  page got no frame (measured here: 27.2 s once in 3; 0.5 to 0.7 s with a pixel read back each played second). One job's Ubuntu packages took 18 minutes: each try now has 120 s.
- **Second flip** (51654679831, one of five runs on a27043e6): `water_clock_fits` read the overlay between a new layout, which wipes it, and the page's next frame, which draws it
  again before anything is painted. It is read in a frame now. The same runs met a Rust test that looked for "ada" in a line with a random hex id; it looks for "ada@" now.
- **Verify**: `python3 -I scripts/test_browser_suite.py`; `gh run list --workflow browser.yml`.
## Branch fleet-tidy-621 (#621, #1064): one cleanup that cannot lose unfinished work
- **Slices**, one pull request each: 1 the holding folder and undo; 2 the planted cases; 3 briefing files, then worktrees and branches, then Windows build folders, report
  only; 4 a timer that only writes its list for a week. Turning removal on is the orchestrator's decision after that week.
- **PR #514 judged** (3,600 lines, 175 commits behind): this branch starts from main instead, and #514 closes with a link.
  - *Kept, for slice 3*: how HEPH.md is cut (by position, never by a clock), the brief and queue rules, the folder checks (`not_the_briefing`, `is_state_folder`), the wait on the
    briefing sync's lock with its timeout, finding techne's `cleanup.py`, and the test cases for all of these.
  - *Rewritten*: every removal. #514 deletes for good (`rmtree`, `unlink`, `git rm`) after 7 days in `archive/`; here a thing moves to holding and one command brings it back.
    Its own logger setup too: main has `applog.py` since.
  - *Dropped*: `--apply`, the saved dry-run list and the timer that prunes, until a week of reports is over.
- **Slice 1, done**: `fleet/holding.py` (hold, put back, list), `fleet/tidy.py` (`fleet tidy held | undo`), `fleet/test_holding.py`. No part calls `hold` yet, and nothing deletes a held item.
- **Decided**: on one drive one rename (`RENAME_NOREPLACE`); between drives copy, compare every file, then remove only what was compared. What is held is read from the disk, not from
  a written state, so a kill at any step loses nothing (tested at each step).
- **Measured on C:** (planted data in the Windows temp folder): it has no `RENAME_NOREPLACE` (a link takes the name first instead), keeps of a mode only whether it can be written, and cuts
  a time set from WSL to the second. A read-only file came back read-only. 306 files took 14 s into holding and 12 s back; a rename on C: keeps everything and is instant.
- **First review** (Opus, hostile): 2 blocking and 5 should-fix, all fixed with a test each. A save on C: could vanish in the two steps of a single file's rename: it is one step now. A program on Linux
  that still writes to a file stops a copy (`F_SETLEASE`; C: cannot tell). Left as is: a path over about 4,060 bytes can be held but not undone by the command.
- **Second review**: 1 blocking and 6 should-fix, fixed with a test each. A program that opened a file while the original was being removed lost its text: each file is now removed under a kernel lease,
  which makes such a program wait and shows it. Undo names what is left of an original, a refused copy never looks held, and private folders above come back private.
- **Third review**: nothing blocking, 3 should-fix, fixed with a test each. On a memory drive a write through a memory map moves no time, so each file's contents are compared once more under the lease before it goes.
  Every part copy of a killed undo is named, not only the last. Two checks that worked had no test. A program that is writing is now seen before the folder steps aside.
- **Fourth review**: 1 blocking, from the third's fix: a save by rename while the contents were read was deleted. Now each file is first moved to a private name, looked at there, and only then deleted, so a later save is a new
  file that stays. Real saves tried in 670 rounds: 189 landed, none lost. C: again: 306 files in 21.5 s, 12.9 s back.
- **Fifth review**: nothing blocking, 3 should-fix, fixed: a lone file goes from the name its record holds; the way back over a newer save has a test; the limit is stated again (a program that opens a file in the very
  instant of its removal is missed: 12 of 275,000 tries aimed at that instant, 1,104 of 47,687 before).
- **Sixth review**: clean, 5 nits; the first four are fixed on the slice 2 branch (undo refuses while the drive it came from is not mounted; three messages).
- **CI's red rooms job** was the clock: at 04:10 UTC midnight has no room for its time beside "now" on a narrow axis, and the page rightly says the date alone. The check now opens the page in a zone where it is midday.
- **techne first** (the orchestrator, 12-24): done. techne#683 is merged and the installed 64dca236 keeps all 41 planted worktrees with work in them (the old one deleted 39). `clean_finished_work` stays off until the
  sessions that began before 23:13 are gone; Heph switches it. Next there: the read-only survey (`hygiene.py --no-fetch`, branch `feat/hygiene-no-fetch`), then slice 2.
- **For slice 3**: the report's list goes out of date at once, so ask techne and `held_by` again right before each move, and compare the commit (`Found` drops techne's `sha`: carry it). A git worktree is refused by `hold` (its links would break): use `git worktree move`. Windows build folders: weigh a holding folder on C: itself, for the reasons
  above. techne's `hygiene.py --json` runs `git fetch --prune`, which drops remote-tracking refs: a report uses `--no-fetch`. Its `--auto` SessionStart hook still removes
  merged worktrees for good, and is one of the paths to replace.
- **Slice 2** (branch `feat/fleet-tidy-planted-621`, on slice 1): `fleet tidy report` (`fleet/finished.py`) asks techne's `hygiene.py --no-fetch`, takes only what its own merged pull request finished, and adds
  one hold: a file written in the last two hours. `fleet/test_finished.py` plants every kind of unfinished work on a fake machine and `--mutate` breaks each guard of both repos.
  It starts only in CI or a sandbox without home: on 12-24 and 12-25 a broken copy of `hygiene.py` ran the real cleanup from techne's own tests and removed three merged worktrees (techne#684).
  techne#684 is merged (538db60b) and pinned in `scripts/ci-gate-finished.sh`: every case kept, 43 of 43 guards caught in the box. First review: the CI script could check techne out into
  the caller's repo when git had set `GIT_DIR` (`rebase --exec`, an alias); `full = false` in ci-gate.toml keeps this check out of `make pre-push FULL=1` too.
  Second review: no Blocking, one Should-fix (a closed worktree in use is counted, not listed: said so now) and eight nits, fixed.
  Third review: no Blocking, two Should-fix (the CI job's time limit; what is only counted once a branch changed on GitHub), fixed.
  Fourth review: one Should-fix, the words for that count, and two nits. Its fix was checked sentence by sentence against the code, and corrected once more. In #1115.
- **After slice 2** (the orchestrator, 12-25): techne#545 and techne#685, box only. Nobody runs clean mode, `--auto` or `--apply` until both are closed.
- **Slice 3, in parts** (branch `feat/fleet-tidy-reports-621` first): a) the pin on techne 436ea16c (techne#692 and techne#694: no path loses a commit) and the words of a lock; b) briefing files; c) Windows build
  folders (#1064). Report only, each its own pull request. Then slice 4. The bans on `--auto`, `--apply`, clean mode and `clean_finished_work` stay until the orchestrator says so.
  a) is done: `git worktree lock --reason` keeps a finished worktree on purpose and `fleet tidy report` shows the reason; 49 of 49 guards caught. Some mutants break two guards, as techne looks twice; a lock set while the survey ran is seen here.
  On the real machine: 13 finished, 74 kept, none unread. Left for the moves: `Found` still drops techne's `sha`; a move needs it, a report does not.
  b) (branch `feat/fleet-tidy-briefing-621`) `fleet/briefing.py`: the report ends with the briefing folder. queue.md lines whose links GitHub has all closed, needs-you.md lines done or past their date (only named: the list is
  AJ's), lists over their word budget, and files with no owner and end date as techne's `cleanup.py` judges them, one line a folder. 56 rules, each broken once. A line stays out when a later part of it is marked open, or it names work on GitHub that no link of it goes to (a bare #123, a milestone); a date counts with its weekday or year.
  Reviewed: r1 (fresh Opus): 1 Blocking (the mutants of test_holding.py copied a list of files without briefing.py; it copies all now), 3 Should-fix, 4 Minor, all fixed. r2 (fresh Opus, 9cd452ef): 1 Blocking (a mutant's text was in tidy.py twice, CI red; an ordinary test now checks that each is there once), 1 Should-fix (a line with a part still marked open was named), 4 Minor, all fixed. r3 (fresh Opus, 744e43bc): clean, 4 Minor; the three in code are fixed on part c's branch. Known limit: "techne #1", with a space, reads as a bare #1. Real folder: queue.md 2,185 of 1,400 words, 18 places with no end date.
  Also there, from the review of a): no answer from git about locks keeps a worktree, and a lock set during the survey has words of its own. Left out: the 14 days after a queue line is gone (nothing records when it went); the doctor line comes with slice 4.
  c) (branch `feat/fleet-tidy-stages-1064`, #1064) `fleet/stages.py`: each `klepsydra-build-<name>` folder on C: with its size. It can go when every source file in it is in main's history or a merged pull request (by blob id, not by
  name or age), its branch has no open one, and nothing in it changed for two hours. `build-windows.sh` records the branch in `.klepsydra-stage`. Merged heads this clone lacks count as unknown, so their folder stays. 56 rules, each broken once.
  Reviewed: r1 (fresh Opus, 1c644e4f): no Blocking, 3 Should-fix (a live worktree of another clone, or a moved one, could be called "can go"; a build by hand was not seen; no test held this part's place in the report), 5 Minor, all fixed. r2 (fresh Opus, f0bf2254): clean, 6 Minor, fixed on slice 4's branch (a failed look at C: or at the build script's rule must keep a folder, before anything moves one). Known limit: a drive that hangs holds the report.
  Real machine: 56 folders, 36.7 GB, 35.5 GB of it compiled output in four of them; 14 can go. It takes about two minutes beside techne's survey.
  Left for slice 4 and the moves: the `fleet doctor` line (it reads the timer's report); whether a Windows program runs from the folder; `src-tauri/target` could go first, also from a folder that stays.
- **Slice 4** (branch `feat/fleet-tidy-week-621`, on part c): `fleet tidy report --save` (`fleet/week.py`) keeps each report in `$FLEET_STATE/tidy` as text and as a record, the last 30, and the `fleet-tidy` timer runs it daily at 05:45. Each
  report compares all of them and names what one called finished and a later one keeps, by folder or by branch: cleanup would have taken it. `fleet doctor` has the line #1064 asks for. 74 rules, each broken once. Real machine, 12-25: 2 min 43 s, 15 finished, 82 kept, 15 of 56 build folders can go.
  Reviewed: r1 (fresh Opus, 0240a35f): 1 Blocking (work that went on under another kind or in another folder was not named; `GoesOn` in test_finished.py has each way on real repos), 3 Should-fix (no answer read as "0 taken back"; C: not mounted was saved as an empty list; a record dated in the future kept doctor green), 6 Minor, all fixed. r2 (fresh Opus, 3daed47d): clean, 9 Minor, all fixed. A verify pass on those: clean, 5 Minor, fixed; /code-review medium: 2 false alarms (a folder that could not be read; new work under the name of something gone), fixed. A last pass on `compare` (06aa9d9d): clean, 4 Minor, fixed but one for techne (an empty ref file hides a branch). Known limit: a finished branch that is renamed, or a moved folder with a new branch in it, is not known again, so not named.
  **Next**: c is merged (#1136); this one; the orchestrator installs (`fleet install` adds the timer) and runs `fleet tidy report --save` once, as a timer that never ran does not catch up.
  **After seven whole days** (doctor says how many): read in the last report the lines "called finished by one report and kept by a later one" and "not compared", check the finished ones by hand, and give the orchestrator both. Only he turns removal on.
- **Real machine, read only, 12-25**: 0 finished, 53 kept, one minute. Build output techne does not know yet, which holds merged worktrees: `src-tauri/gen/`, `_site/`, `site/search.json`.
- **Verify**: `python3 -I fleet/test_holding.py`; `fleet heavy python3 -I fleet/test_holding.py --mutate`; `fleet/test_finished.py [--mutate]` in CI or in the box of `~/.local/state/fleet-orchestrator/sandbox-destructive-tests.md`.

## Branch fix/phone-heph (#1155): the phone's figures take the PC's shares of their cards
- **Slice**: `src/fleet/phonelook.css` only, plus tests. In Comfortable on a phone the orchestrator stands on his bar at 91% of his card's width upright (84% in a sideways column, 39% to 46% on a card as wide as the page, near the PC's when he is alone), his words over his art; workers take 46% (42% sideways).
- **Decided**: his words lie over him and not beside him: at 58% of a phone's card, the PC's full-screen share, he would be only 40 px wider than before. A ring round each letter and small icon and a light veil of the card's color keep 4.5:1 (icons 3:1). His name's size follows the card's width, so it never breaks beside his head.
- **Measured on main**: PC at 1920, 59% and 46% of the card's width; at 960, 91% and 57%; he alone, 32% to 49%.
- **Verify**: the phone suite's `check_lead`, `check_look`, `check_look_edges`. With main's `phonelook.css`, 183 of `check_lead`'s 519 turn red.
- **Next**: green CI, a fresh review, merge; it closes #1155. Not seen in Safari or on a real iPhone.

## Branch feat/cards-grow-968 (#968, step 4): the cards grow into the window
- **Slice**: `cardfit.js` `placeWall` reckons the grid from the count and the room alone (AJ's table, `src/fleet-placing.test.js`); `wall.js` `growWall` wears it on the wall itself and `grow.css` draws it (`data-placed="grown"`). The smaller sizes fill the same grid (`"filled"`): even rows, the first card over the spare cells (`leadBlock`). The orchestrator's crest, double frame and violet hall show at every size. The phone server's page (`served`) keeps its own fit.
- **Decided**: a message never picks the shape: a card gives up its steps (`tight.js`), then the words of its kind shrink, then the measured smaller sizes. Words, chips and bar scale with CSS `zoom` (standard since Chrome 128); the message's lines are `round(down, 100cqh / 1lh)` (Chrome 140). With no orchestrator the first card takes the spare cells and keeps the shared figure and words. Lane names show only on a Comfortable wall that must scroll.
  The orchestrator's crest stands on the frame's top edge on a low or compact card, so his card is no taller than a worker's and 16 cards at 1920 keep the compact size. One line of labels on a full card could no longer happen and is gone.
- **Measured** (headless Chromium, 1920x1000): blank share 0.76 to 0.11 with one card, 0.46 to 0.21 with eight. A pass after a real resize: 90 to 4 ms with 8 cards, level with 14, 201 to 170 with 24. A quiet wall's CPU is level (all processes); his sharp loop, drawn past 365 px, decodes for about 6 points of a core more, and drawing takes less.
- **Verify**: `node --test src/fleet-placing.test.js src/fleet-cardfit.test.js`; the wall suite's `cards_take_the_table`, `cards_fill_with_nobody_leading`, `cards_beside_a_drawer`, `cards_hold_still`, `cards_fill_odd_windows`, `one_card_shrinks_no_wall`, `wall_never_scrolls_*`, `wall_fits_while_dragged`, `workers_at_one_scale`. 29 deliberate breaks each turned one of them red.
- **Reviewed**: r1 (fresh Opus): 4 Blocking (a docked panel left filled cards cut, one error made the wall Compact, his name cut in half on a broad card, the round-portrait themes scrolled), 6 Should-fix and 2 nits, all fixed with a check each. The last fold (`fold: 5`, `data-own-rows`) lets rows differ before the page scrolls; the unseen copy's bar is as wide as the window beside a docked panel.
  r2 (fresh Opus): no Blocking, 3 Should-fix, all fixed: an account takes a larger form only while the card's bar stays inside (`accountfit.js`), the smaller cards follow a dragged foot (`followEdge`), an error in a small size asks for one line. Six cards return to their shape after a seventh leaves. Left: the bar's wrap shows one late look.
  r3 (fresh Opus): no Blocking, 2 Should-fix and a nit, fixed: an error with no message takes its second line (`--kept`), and a look that only tries the bar's other size (`dressBar`) shuts no menu and moves no focus (`fitBar` does, once).
  r4 (fresh Opus): no Blocking, 2 Should-fix and a nit, fixed: the small sizes are measured under their own bar, not the one the full cards were tried with, and a state gives up its reason, not its word, while an End may be undone. `cards_read_compact` failed now and then because the app clears a note after 8 s, between its pictures and its measuring; the test clears it first.
- **Next**: PR #1151: review round 5 until clean (5 at most), green CI, merge; then #968, #824 and #388.

## Branch feat/aletheia-green (#1225): Aletheia looks like herself again
- **Slice**: her portrait (aletheia-5, from her picture before #1085, in the cast's present style), every size cut from it, and her accent: spring green `#8CE56B` for blue `#0072B2`, which is the usage strip's "working" badge and was under 3:1 on the button. With no dim accent left, the 6 px marker is gone and the test asks 3:1 of all.
- **Decided**: the green stands clear of every other accent and of the wall's "done" and "working" as both schemes draw them: 0.077 or more in OKLab, 0.018 or more to a colour-blind eye (her blue: 0.048 and 0.017). A first pick, `#70C292`, turned into Puck's green on Paper (0.019). Hesychia stays.
- **Verify**: `uv run scripts/cut_workers.py --check`; `node --test src/fleet-cast.test.js src/fleet-theme.test.js src/fleet-model.test.js`; the wall suite's `chip_costs_no_row`, `figure_stands_on_its_card`.
- **Next**: a fresh look at the diff, green CI, merge; she shows after the next app build.

## Branch feat/streams-sizes (#1246, #1244): Comfortable's rows fit their water, Compact's bar is one 32 px row
- **Rows (#1246)**: `calm.js` `liveRow`, `crestOf`, `holdCrest`, `liveScale`, `shareRoom`; `clock.js` `measureCrests` and `waterOf`. A live row is its name, its water at its crest and the same air above and below, all rows by one scale (`SIZES.comfortable.water`, 84 px to 340 for a full stream).
  The crest is what the water reaches for a tenth of the time it worked, asks and queues aside: a lone spike sized a row first, and left the name 33 px over the water. What stands higher (a spike, an ask, a queue) rises softly into the air (`swell`) and moves no row.
  A row's least is its water by the lowest scale (39 px), never over the least in `SIZES`, by which Auto judges: with that one a quiet stream's gap was twice a busy one's in a low window.
  A row keeps its crest until the water has moved .07 from it, or the range, the window or the streams change. A zoom by hand moves no row.
- **Bar (#1244)**: `body.streams-slim` (`clock.css`), set by the clock through `bar.slim()` as it lays out Compact, so bar and rows change in one step; `barfit.js` `slimTries` says what gives first: the counts' words, then the gaps ("snug"), then what goes under More. `barglide.js` moves the bar's controls with the rows' own steps.
  Auto judges the room under Comfortable's bar (`barSpared`), or the slim one would undo its own choice: below about 480 px it saves more than the 68 px of Auto's own give. The window's buttons get as low as the bar, and `caption.js` tells the app (it watches their box too).
  The counts are no place to hold the window by while their words are in a tooltip (`app-region`), but for the narrowest bar. That the tooltip shows in the installed app is not checked yet: headless Chromium has no title bar.
- **Words**: a finished stream's in Compact show while its card is open (pointer or keyboard) or it is pinned (`tellShy`); Escape hides them.
- **Verify**: `node --test src/*.test.js`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py live_rows still_words slim_bar slim_bar_auto slim_bar_late slim_glide`, then the `compact_*`, `calm_*`, `one_bar`, `size_*` and `bar_overflow` cases and `scripts/test_phone_browser.py`.
- **Reviewed**: r1 (fresh Opus): no Blocking, 3 Should-fix (the bar was not fitted anew when Rush came, a quiet stream's gap in a low window, the counts' tooltip under the window's handle), 4 nits; fixed but for one: a count that changes during the switch ends the bar's part of the move early.
  r2 (fresh Opus): 1 Should-fix (a long tool call's name lay on the water of a low row), 5 nits; fixed. r3 (fresh Opus): 2 Should-fix, both in the fixes after r2 (that name was lost where the water still ran down from before the call; the low window's card moved aside for words it would not have touched), 5 nits; fixed.
  Found by looking at the clip, on main too: the band's top stood at its last place while the orchestrator's row still grew towards it, so streams were cut in the middle of the switch. It goes with the pinned rows now (`bandAt`).
  r4 (fresh Opus): 2 Should-fix, both in the glide (scrolled streams jumped where the new size fits, as the scroll was read before the old labels went; an orchestrator who came mid-day was covered for the move), 3 nits; fixed.
  r5 (fresh Opus, the last): nothing wrong in the code; 1 Should-fix in a check that passed without its fix, 3 nits; fixed but for two: the scrolled scene looks at the first step and the end, not at those between, and a drawer opened to full size in the middle of the switch stops the bar halfway, which nobody sees (the bar is hidden under it, and the move ends as it shuts).
- **Next**: the PR and green CI; the orchestrator merges and installs.

## Branch feat/chat-plays-1284 (#1284): a play button beside each spoken reply in the conversation
- **Slice**: after #1298 (a card plays only the reply it shows). `reply.rs` reads what keryx kept (`kept`, `read_kept`: `replies/<session id>/index.json` and `<mark>.opus`, ajbarea/keryx#181), `chat.rs` gives each answer its mark, `chatview.js` puts the card's play button beside those kept, and the one player (`replay.js`) plays them.
- **Decided**: the page joins the two by mark, so the reader of transcripts knows nothing of sound. The marks are asked for as the view opens, for each new message and each new clip, and once more 5 s after (keryx encodes the kept copy after the clip); no timer goes on. What plays is told by mark and time, since an agent says "Done." more than once. Shutting the view stops a kept reply: its Stop goes with it. The current message keeps **Play reply** in the view's foot. No route on the phone: it has no conversation view.
- **Verify**: `cargo test -p klepsydra-fleet kept`, `node --test src/fleet-replay.test.js src/fleet-chatview.test.js`, wall cases `kept_replies_in_the_chat chat_in_the_view`. On real records (2026-12-31), the mark of the last reply was in the conversation for 27 of 27 sessions.
- **Also here**: the nits of #1298's round 2 (focus when a view's card leaves or a brief card's clip ends, a test row, three lists of times).
- **r1** (fresh Opus, b396a083): 1 Blocking (CI is red until ajbarea/keryx#181 is on main: `voices_rules.rs` compares the settings; nothing to fix here), 4 Should-fix (a kept reply played on when another view opened at once; a reply that moved up before its copy was kept had no button; the line beside it showed next to the pinned head; checks that could not fail), 6 Nits; fixed but for one (`read_kept` could use `bounded::hold`, as could `read` on main).
- **r2** (fresh Opus, 0c1a964d): the four fixes are right; 1 Should-fix (the browser check for a clip that lands late passed without the fix, and nothing tested `clipAt` in `model.js`), 6 Nits. Fixed but for three: with the view slid to the character alone no Stop is on screen while a kept reply plays; a transcript read anew from its start drops the entry of the one that plays; a 3 px bit of the line shows over the focus ring.
- **r3** (fresh Opus, 8a08fc91, the tests of r2 alone): clean, 3 Nits, all in #1301 (the check of the cover does not see a see-through one; two checks wait a fixed 400 ms; a copy that failed is logged as a read that failed).
- **State** (2026-12-31): last of four; #1298, ajbarea/keryx#180 and ajbarea/keryx#181 are merged. Rebased once on 84eaccca. CI's Rust job, run here against keryx's main: fmt, clippy and all tests pass.
- **Next**, in this order:
  1. `make pre-push`, one push, the PR body's status brought up to date.
  2. CI green in full, then the head and the run to the orchestrator, who merges. Never merge it here.
  3. Clean up: worktree `chat-1284` here once merged; in keryx `clip-173`, `clip-base`, `keep-174`.
  4. Final report: links and heads; seen live: marks of 27 of 27 real sessions, #1298 with keryx 0.15.0's own daemon, keryx#181 with real Kokoro speech and on a real Windows folder; not heard at all (no sound device), Safari on a phone not tried, the installed app not tried with kept replies. Needs one keryx release (#180, #181), then an app build with this.
- **Check with real speakers**, for the report: with the released keryx and `keryx on`, (1) let a session give a reply of five sentences or more: it starts as promptly as before, with no longer pause and no click between sentences; (2) while it speaks, let a second session reply: that card shows three dots, then play, before its turn to speak; (3) press play on both cards: the words heard are the words shown; (4) open a session, scroll up, play an older reply, then a second one: the first stops; (5) `keryx off` during speech goes quiet at once. The numbers to compare with are in keryx's `docs/design.md`.

## Branch feat/pour-liquid (#1368, #1369): Pour's liquid sloshes, and has depth and shine
- **Slice**: `surface.js` has how a jar's liquid is seen (a thin oval, from a little above) and how it moves (two springs a layer: a lean and a dip), free of the DOM; `scene.js` draws it; `liquids.js` has how quick and how glossy each liquid is.
- **Decided**: one unit still shows its whole symbol, so the oval stays thin. Symbols stand above every effect. A lower layer follows the one above it, later and less. The next tap never waits for a surface. With reduced motion nothing sloshes.
- **At rest**: when nothing moves more than a thousandth of the jar's height, every surface is set level and one last picture is drawn; then no frame is asked for.
- **Faster**: what does not change between two frames is kept as a picture (about 71 MB on a wide screen) and drawn again. `box.js` calls `game.release?.()` when the box shuts, and Pour then lets go of them; they are made again when they are next drawn.
- **Verify**: `node --test src/games-*.test.js`; `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_games_browser.py --part K/4`.
- **r1** (fresh Opus, 7e84c94f): the last picture was not always the one at rest, and a tilted jar's liquid stopped short of its wall; fixed. **r2** (fresh Opus, dadbcc1b, the fixes): clean; 3 Nits fixed, each test with a mutant it catches.
- **Play-test** (a fresh newcomer, 51fe9649, phone and wide): no broken play. The round top of a color that ran out changed to the next color in one frame; now it lets that one show through as it thins (`THIN`).
- **Next**: CI, then the orchestrator merges and installs it with the calendar's finish.

## Branch feat/calendar-finish-1313 (#1313, part 2): the finish of a month and of a year
- **Slice**: after #1355 (the calendar). `festival.js` draws both shows, `scroll.js` has what is in the amphora, `days.js` remembers what was seen, `calendar.js` begins a show and has the shelf with the prize, `samples.js` and `sound.js` have the song, `guests.js` the faces that Pour and the shows share.
- **Decided**
  - A finish is kept beside the days, under the month's or the year's own number. Its step only goes up: 0 earned, 1 on the screen once and cut before its name was there, 2 seen, skipped, or shown for the second time. That number is no day, so an older klepsydra passes it over, and the database keeps its version. The step is written in the transaction of the solve that made the month full, so no month that was full before is owed one.
  - Which window has it on is a [Web Lock](https://developer.mozilla.org/en-US/docs/Web/API/Web_Locks_API) (`hold`, `release` in `days.js`), not something that is stored: the browser ends it with the page, whether that is closed, reloaded or crashes, and tells those who wait. So a begin that never came to the screen has nothing to take back; only what was `shown` counts. (A step that said both lost a finish in two reviews; a stored claim with a time made a reloaded page wait 15 s.) Locks need a secure page: the PC's wall is on localhost and the phone's comes over https; without them no other window is asked. A page that the player cannot see asks for none. The shelf always has every finish.
  - Look A (fountains round the vessel) over look B (the liquid floods the screen and the vessel floats): the flood covers its own word, hides the vessel in its own color, and is larger than the year.
  - The scroll is in the page only while it is open.
  - Each month is known by its own vessel (AJ, 01-01): its pattern is drawn again over all that runs down it, the streams of a year go behind the twelve, and only a jug turns round on its way.
  - From three play-tests: on a phone on its side the words stand beside the picture; the amphora is empty until the twelve have poured; the board that fills a month says so; the calendar looks again after a crash.
- **Verify**: `node --test src/*.test.js`, the calendar's tests with `TZ=UTC` too; `fleet heavy uv run -q --no-project --with playwright==1.66.1 python -I scripts/test_games_browser.py calendar_finish calendar_year finish_sizes finish_light finish_cut finish_lent finish_two true_liquids loudness`, then the whole games suite, the phone suite, and the wall's `water_clock`, `calm_*` and empty-day cases.
- **Done**: three play-tests, their finds fixed. Five review rounds, each by a fresh Opus reader, and one read of the last fixes, which was clean at 0c7a45d9; `src` is the same since. Round 5's finds: a new color scheme after Pour had let go of its kept pictures took the jars away; a finish began under the list of keys; a swipe in the first 300 ms turned the page under it. The whole box suite (1,838 checks, `TZ=UTC`), the phone suite, and the wall's cases are green; each new check was broken once.
- **Left**: two small points about the list of keys over a finish (#1373); one collection for the PC and the phone (#1359). Not tried: a real screen reader, the installed Windows app, Safari on an iPhone. Next on the same saved state is #1353.
