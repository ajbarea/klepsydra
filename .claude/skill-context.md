# skill-context: klepsydra

Repo-specific facts the techne skills read. Logic lives in the skills; only facts
belong here.

## repo

- name: klepsydra
- kind: desktop application (always-on-top usage gauge). Public.
- default_branch: main
- description: a thin always-on-top bar showing how much of the Claude Code
  rate-limit windows has been used, fed by the `statusLine` hook rather than by
  any API call, plus the fleet wall: a card per Claude Code session (fed by the
  fleet hook), the token ledger (a local OTLP receiver), the Needs you and
  Agents rooms, wrap-up, split mode and a read-only phone wall
- language: JavaScript (frontend, `src/`), Rust (shell, `src-tauri/`), Bash
  (the two hooks and the build scripts)
- toolchain: Tauri 2 + Cargo for the shell, Node's built-in test runner for the
  gauge logic, shellcheck for the scripts. No bundler, no framework, no
  `package.json` dependency beyond `@tauri-apps/cli`.
- package_root: `src/` (frontend), `src-tauri/src/` (the Tauri shell),
  `src-tauri/fleet/` (the fleet reader, a workspace crate free of Tauri),
  `hooks/` (the fleet hook)
- platform: Windows and Linux (X11). The win32 calls behind the drag handle
  and the topmost re-assert compile only for Windows; the X11 button query
  (`x11rb`) only for Linux. Windows development happens in WSL; `scripts/build-windows.sh` stages to native NTFS
  because Cargo on a `\\wsl$` UNC path is slow and prone to link failures.
  Jump to terminal (UI Automation) also compiles only for Windows, and the
  app crate builds in WSL only with the WebKitGTK headers installed; its
  Windows code is checked with `bash scripts/build-windows.sh --check`. The
  fleet crate tests anywhere.
- runner: a small Makefile: `make test-fleet`, `make test-launch`,
  `make test-delegate`, `make test-cap`, `make test-handover`, `make test-guard`, `make test-heavy-lock`, `make test-slice`, `make shellcheck` and `make pre-push` take a slot of the fleet's
  heavy pool themselves (run them bare; any other heavy command: `fleet heavy <command>`),
  `make install-fleet`. No
  `logs/dev-<ts>-*.log` archive convention, so the audit's log-reconciliation phase is N/A.
- data flow: Claude Code pipes a JSON blob to the `statusLine` command on every
  render; `statusline/klepsydra-statusline.sh` prints the compact readout and
  publishes the figures to a small JSON file that the overlay polls. There is no
  second background process for the readings and no credential anywhere in the
  repository; the one process the overlay keeps running is the Jump helper (#717).

## design

- **Character art overwhelms its card.** A portrait on a wall card overflows the card past its top and side edges at every size, including two-column widths. The orchestrator's figure is whole. Never crop a figure at the top or sides to fit inside the frame: AJ, 12-04, would rather Heph overwhelm the card than look trapped or pinned in it like a prisoner.
- **No empty band under a figure.** A comfortable card is as tall as its own content, never stretched to a taller row-mate (AJ, 12-10, #821). A cast card's text keeps one column past its figure from the card's top to its base, so every card's text shares a left edge for vertical scanning (12-16, #877; #821's wrap under the figure's feet is gone). Each row leaves above it only what its own figures rise past its top and 8 px clear (rowlift.js), so slim done cards sit close under a stand row. Exception marks (the blocked chip, partial) ride the footer left of Open terminal and cost no row. Fill space with the card's own rows, never by scaling one card's art.
- **The state is the loudest thing on a card (#968, 12-24).** Comfortable ("relief") is character first: the whole base of the card is the state's colour, with the state at its left and Open terminal at its right, and it cuts the figure. Compact ("signal") is text first: the card itself is amber or red, and the task is its largest line. The name is never larger than the task (the orchestrator's aside). `src/fleet/cards.css` holds both looks; the phone's page has its own compact card and wears the relief at the PC's shares of a card (#1155: he takes 91% of its width upright, a worker 46%; his words lie over his art; `src/fleet/phonelook.css`).
- **Every worker stands at one scale (AJ, 12-23, #824).** One size, taken from the wall's width alone (`--stand-w`), is shared by every worker's card. The figure hangs from the top of its card and the card's foot cuts it; it is never enlarged to cover a tall card. The art is therefore painted past the foot of the tallest usual card, with no fade: `workers_at_one_scale` in `scripts/test_wall_browser.py` checks 420 to 2560 px.
- **The orchestrator always moves.** Whichever face and voice the orchestrator wears, its card is animated, so the user always knows who is orchestrating. Other cards are animated only when measured cost leaves the fleet's workflows unaffected (#734): performance comes before motion.

## audit

### Phase 1: Setup

- `npm install` (only `@tauri-apps/cli`; the app itself has no JS dependencies)

### Phase 2: Fix (one-way door)

- `cargo fmt` in `src-tauri/`

### Phase 3: Lint

- `make shellcheck` (CI's files and `-x`; it takes the heavy lock)
- `make lint` runs the next four.
- `npm run lint`: Biome with only `noConsole` on (warn and error allowed);
  the pages log through `src/log.js`. `src/vendor/` is not linted.
- `uvx ruff check`: the Python scripts, with ruff's `G` and `LOG` families
  (`pyproject.toml`).
- `python3 -I scripts/check_log_events.py`: every `flog` and Python log call names its event
  (`fleet.AREA.WHAT`, fixed text). The Rust calls have a test of their own in `logfmt.rs`.
- `bash scripts/logcheck.sh`: techne's logging standard, by its own `logcheck.py` at a pinned
  commit; an ignore comment there gives its reason. `python3 -I scripts/test_log_lints.py`
  plants one finding of each.
- `cd src-tauri && cargo fmt --all --check`
- `cd src-tauri && cargo clippy --workspace --all-targets -- -D warnings`
  (in WSL: `-p klepsydra-fleet`, and `bash scripts/build-windows.sh --check`)

### Phase 4: Test

Every change runs the whole Phase 3 and Phase 4 list, not only the suites its
files belong to: the JS guards scan hooks and scripts too.


- `node --test src/*.test.js`: ramp, countdown, reading age, reconciliation
  (newest reading wins), multi-account rows, the rows' words and ring that
  the gauge and the phone wall share
- `bash statusline/test_statusline.sh`: the hook is the only path that publishes
  usage, so the cases cover what would otherwise fail silently: account
  identity, two accounts not overwriting each other, two sessions of one account
  keeping separate files (a shared file let an idle terminal overwrite an active
  one with a stale reading), a re-render publishing nothing (it would file
  the last reading under whichever login is current), gateway spend limit,
  malformed stdin, and an unwritable destination. `statusline/fixtures/*.json` supply the input blobs;
  the multi-account and unwritable cases are built in the script itself.
- `bash hooks/test_fleet.sh`: the fleet hook's states, where, identity,
  pruning (every refusal first) and the README settings block.
- `python3 -I hooks/test_kept.py`: an event that finds the fleet lock busy is kept and applied later, against the real hook; `--mutate` breaks each part in turn (CI runs it).
- `bash scripts/test_measure_memory.sh`: the release memory rule.
- `make test-fleet FLEET_SHARD=<area>` (it takes the heavy lock and runs one shard, as CI does on a pull request; a `FLEET_SHARD` exported in the shell is ignored. With no shard, `make test-fleet` stops outside CI, since CI runs them all; `FLEET_ALL=1` runs the whole suite here, about an hour): the fleet engine against fake Claude Code panes
  on a private tmux socket (limits, reset parsing, typed lines, launch
  delivery, doctor, install). The shards a change reaches:
  `git diff --name-only main... | bash scripts/split-fleet-suite.sh --select`.
- `python3 -I scripts/test_split_fleet_suite.py`: the suite's split into shards
  (deterministic, every check in one shard, drift stops the split, path selection).
- `python3 -I fleet/test_ci_watch.py`: the CI watch against a fake GitHub.
- `python3 -I fleet/test_flog.py`: the fleet log's writer against the shared schema and samples.
- `python3 -I fleet/test_trace.py`: the trace reader.
- `python3 -I fleet/test_plain_text.py`: what a pane is given for a sent message, a brief, an inbox file and a lane's follow-up, byte for byte, and that no script pastes or types past the shared cleaning. `python3 -I fleet/test_worker_env.py`: which variables each start drops. Each starts a private tmux server; `--mutate` takes out each condition in turn (CI runs both).
- `python3 -I fleet/test_prune_shots.py`: the briefing's screenshot prune against a fake gh.
- `python3 -I fleet/test_pr_wait.py`: `fleet pr-wait` against a fake GitHub, gh and clock; `--mutate` breaks each decision in turn.
- `python3 -I fleet/test_briefing.py`: what `fleet tidy report` says of the briefing folder, against a fake gh; `--mutate` breaks each rule in turn.
- `python3 -I fleet/test_stages.py`: which Windows build folders the report says can go, against a small repo and a fake gh; `--mutate` breaks each rule in turn.
- `python3 -I fleet/test_week.py`: the reports `fleet tidy report --save` keeps, what a later one takes back, and doctor's line; `--mutate` breaks each rule in turn.
- `python3 -I fleet/test_holding.py`: the holding folder and `fleet tidy held | undo` on two real drives (`/tmp`, `/dev/shm`),
  killed at every step; `--mutate` breaks each guard in turn (about a minute, four at a time: through `fleet heavy`).
- `bash scripts/ci-gate-finished.sh`: `fleet tidy report` on a fake machine with every kind of unfinished work (`fleet/test_finished.py`),
  against techne at the commit the script names; `--mutate` breaks each guard of both repos in a copy (about a minute).
  CI only (`full = false` in ci-gate.toml): it refuses to start on a machine that has a `~/.claude/techne.toml`, since techne's script can remove worktrees.
- `python3 -I fleet/test_whatsnew.py`: What's new's record and list, against a fake gh and repo.
- `bash fleet/test_sync_mirror.sh`: the briefing sync's Drive mirror refusals (no tmux, no lock).
- `python3 -I scripts/test_faces.py`: the face rules (docs/faces.md) against the real hook through random days;
  `--mutate` breaks each rule in turn (run it after changing `allocate_face`; not in CI).
- `python3 -I scripts/perf/test_fixture.py`: the perf harness's demo fleet
  writes only files it owns and no future times.
- `make test-engine` (no tmux, no lock): the agy and Copilot hook adapters in `hooks/klepsydra-engine.sh`; CI does not run it.
- `bash hooks/test_signin.sh`: the launcher's sign-in verbs (#972) against fake `claude`, `agy`, `gh` and `copilot`:
  every state, a login cancelled, timed out or ending in another account, sign-out, and no name or token in what is said.
- `bash hooks/test_browser.sh`: the SessionEnd hook that closes the Playwright MCP browsers a session left open (#379).
- `bash hooks/test_wrapup.sh`: the wrap-up Stop hook (silent unless a live
  request is unasked, never blocks a stop, fails open) and its reporter.
- `make test-launch` (takes the heavy lock itself: run it bare): the tmux launcher against a private tmux server
  and a stub `wt.exe` (one tab per fleet, a failed launch starts nothing).
- `make test-delegate` (takes the heavy lock itself: run it bare): `fleet delegate` and the engine adapters against stub agy and Copilot and a private tmux server; `fleet/attack_live.sh` is the live attack test against the real engines (run by hand when a lock changes)
- `make test-headless` (no tmux server, no lock): `fleet headless` against stub claude, ant and systemd-run (budget and login refusals, the record, the scope, the resume loop and stall, the reaper, doctor's heavy-lock holder) and the subscription-only rule for interactive launches (#260)
- `make test-cap` (takes the heavy lock itself): the worker cap (#693) on every start path against fake panes and a private tmux server; `bash fleet/test_cap.sh --mutate` checks each guard.
- `make test-handover` (takes the heavy lock itself): a message and a move of its session (#1303), its parts side by side, each with a private tmux server; `bash fleet/test_handover.sh PART` runs one, `--mutate` breaks each guard. `file`, `face` and `old` are the orchestrator's state file under its new name, the face in his note, and the scripts from before #451 meeting today's (#451; `old` needs the full history).
- `python3 -I fleet/test_orch_names.py`: no text in `fleet/` or `hooks/` names the orchestrator by a theme's character; `ALLOWED` in it holds the kept values.
- `python3 -I fleet/root/test_root.py`: the root helpers (`fleet-guard-update`, `wsl-defrag`, the bootstrap) in a scratch root folder with stand-ins, never as root; `fleet/root/ci-root.sh` runs them as root on GitHub's runner only.
- `make test-guard` (takes the heavy lock itself): the fleet guard's case table, five differential seeds, every mutant and the superset sweep (about half an hour).
- `make test-heavy-lock` (takes the heavy lock itself): a stopped suite keeps no lock, and fleet/heavy.sh's waits, refusals and limits.
- `make test-slice` (takes the heavy lock itself): the memory slices' sizes and OOM ranks, then a live OOM in a private capped slice (skips with no systemd user manager).
- `bash scripts/test_build_windows.sh`: the Windows build's stage-name check.
- `cd src-tauri && cargo test -p klepsydra-fleet`: the fleet reader, the OTLP
  receiver and the phone wall server (each spawned on a free loopback port)
  with the usage readings it serves,
  the ledger, and `ledger-verify` on its recorded transcript fixture.
- `uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`:
  the phone wall served by the real server (the fleet crate's `phone` example)
  at 390x844. Needs cargo and Playwright's Chromium. CI runs it.
- `uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py`:
  the wall in a real browser at 1920 and 945 wide: its fit, ending and wrapping
  up sessions, the panels, Settings, and each character theme worn, switched
  live and still fitting. Name the cases your change touches; CI runs all of
  them, in parts (`.github/workflows/browser.yml`, #659). Needs Playwright's
  Chromium, or a Chrome at `$KLEPSYDRA_CHROME`. The docstrings of both
  suites, and of most of the wall suite's cases, say what they check.
- `uv run -q --no-project --with playwright python -I scripts/test_games_browser.py [case ...]`:
  the still pool's box (#1000) on the real phone server and in the app's wall: Pour by taps and by keys, fast taps, a lost
  board, an agent that asks, every window size, motion off; the same of Escape (`escape_*`), and the way between the two. CI runs it in
  parts, in jobs of its own (#1341).
- `uv run -q --no-project --with playwright python -I scripts/test_whatsnew_browser.py`:
  What's new (#950) in the app's wall and on the real phone server: the mark only for what is new and
  at no cost to the bar's height, the sheet's lines, links, keys and focus, the Settings row, motion,
  contrast in both schemes, and a phone that writes nothing. Local only.
- `uv run -q --no-project --with playwright python -I scripts/test_accounts_browser.py`:
  which accounts the meter shows (#555): every set of hidden accounts in Compact and Full, the word left
  when all are, accounts that are out resting at the end until their reset (#1274), portraits, the right-click, the Settings rows with Reset and Undo, the link from the meter,
  and the phone's usage block from the real server. Local only.
- `uv run -q --no-project --with playwright python -I scripts/test_signin_browser.py`:
  signing in from Settings' Accounts rows (#972), each state as the app sends it: words, buttons and what each asks for,
  GitHub's code, a name only on a click, the question before a sign-out, Needs you, search. Local only.
- `uv run -q --no-project --with playwright python -I scripts/test_meter_sliders_browser.py`:
  Settings' sliders for the meter's size and place (#1030) against a made-up app that holds one: a drag, a flood of changes,
  keys, the app's word while a slider is held, a hidden meter, Reset and Undo, 1920 and 390 wide in both schemes, and
  the meter's own page wearing a size. Local only.
- `uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py`:
  Needs you and Agents (#386) in layouts B, D and E at 1920 and 390, fed as
  the app feeds them: one count everywhere, the blocked rows first, Answer's
  jump, E / U writing and restoring the file's exact lines, the keys that must
  do nothing (Ctrl+C, a held E, Enter after E, behind a dialog), the block
  toast and Amber Door's auto-open, and the file's text staying text.
  `--shots DIR` saves a screenshot per layout and width; `--needs FILE` shows
  that file's shape with every word swapped. CI runs it.

### do_not_run (interactive / long-running / platform-bound)

- `scripts/cut-portraits.py`: recuts the committed kourai portraits that
  `scripts/cut_workers.py` does not (the workers' are its); needs
  kourai-khryseai and Pillow through `uv`.
- `scripts/render-themes.sh`: re-renders the committed Professions and
  DiceBear faces from the npm packages that
  `scripts/render-themes/package-lock.json` pins (network), through
  Playwright's Chromium and Pillow; run it when a theme's cast changes, not
  as a test.
- `scripts/measure-memory.sh run`: takes 8 hours.
- `scripts/readme-shots.py`: rewrites the README's screenshots in `assets/`;
  run it when what a screenshot shows changes, not as a test.
- `scripts/build-windows.sh`: rsyncs to `C:\Users\<user>\klepsydra-build` and
  drives `powershell.exe`; produces an NSIS installer and takes minutes.
  `KLEPSYDRA_STAGE=klepsydra-build-<name>` stages a branch in its own folder.
- `scripts/build-linux.sh`: full release build plus a `.deb`; takes minutes.
- `scripts/visual-check.sh`: spawns headless `chrome.exe` against a local
  server and writes screenshots to the Windows temp directory.
- `npm run tauri dev`: opens the overlay window and does not return.

## ci_audit

- workflows: `.github/workflows/ci.yml` (the jobs below),
  `.github/workflows/workflow-lint.yml` (zizmor and actionlint over the
  workflow files; not a required check) and
  `.github/workflows/dependabot-auto-merge.yml`.
- The suites outside the fleet engine run as six parallel jobs that aim to end
  within ten minutes, on `ubuntu-latest` with Node 24 (#910, #547): `Hooks, lints and the
  other suites` (unit tests, the hooks' tests but sign-in, the CI gate's tests and parity,
  the root helpers, Biome and ruff, the logging lints, as annotations); `Fleet helper tests`;
  `Fork budgets and keepalive`; `Shell lint`; `Launcher and lane
  tests`; and `Allowance, cap and heavy lock tests`. A step
  that moves between them moves its `ci.yml/<job>/<step>` key in
  `ci-gate.toml`. A pull request that changes only documents
  (`scripts/ci-gate-docs.sh`) skips the last five, which take the documents out
  of their checkout: a test there that opens one fails, and one that only
  searches (`git grep`, a glob) finds fewer files without a word, so a test of the
  documents belongs in the first job. On a pull request, `Pick fleet shards` asks
  `scripts/split-fleet-suite.sh --select` which shards of `fleet/test_fleet.sh`
  the change reaches (every shard; only `brief` and `doctor`, which read the
  documents, when only documents change; none for app code that no fleet script
  names), and `Fleet shard (<area>)` runs each as its own job
  (one that is not needed passes at once, so none sits pending); on main,
  nightly and by hand every shard runs, and `Fleet engine tests` runs the
  whole suite in one job as well. The `ci:full` label runs every shard
  (re-run the jobs after adding it). The same pick names the parts of the fleet
  guard's suite (`scripts/ci-gate-guard.sh --plan`), each a `Fleet guard tests
  (<part>)` job: the checks and the shares of the mutants when the guard or
  what it gates changed, on main, nightly and by hand, else its case table.
  `Gauge logic + statusLine hook` needs
  all of them and passes only when each did; it is the name branch
  protection requires.
- `Rust (fmt + clippy, <os>)` is a matrix over `windows-latest` and
  `ubuntu-latest`, for the reason in `## repo`; the Linux leg installs the
  WebKitGTK and tray headers first. Clippy is `-D warnings`, so a warning is a
  failure.
- required checks on `main`: `Gauge logic + statusLine hook` and both matrix
  legs of the Rust job, for admins too (`docs/ci-gate.md`). `make pre-push`
  runs only the fast tier, so these alone decide on the heavy suites.
- The install-directory guard greps the shell, JS and Rust sources for a path
  under `AppData\Local\Klepsydra` and fails if one appears; prose may name it. Readings belong in the app
  data dir and harness output in temp; the install directory is writable only by
  accident of the installer's mode, and a per-machine build would put it under
  Program Files where the write fails at runtime rather than in CI.
- `FORCE_JAVASCRIPT_ACTIONS_TO_NODE24` is set repo-wide in `env:`.

## slop_ground_truth

- The comments in `.github/workflows/ci.yml` beside the Windows runner choice
  and the install-directory guard record *why* each constraint exists, not what
  the step does. They are the reason the constraint survives a refactor.
- The header comment in `scripts/build-windows.sh` explains the NTFS staging
  copy and the explicit PATH rebuild. Both encode a failure that already
  happened; neither is restating the code.
- `statusline/fixtures/*.json` are regression fixtures, each standing for a
  real input shape the hook must survive. Adding a shape means adding a fixture.
- `src-tauri/fleet/tests/fixtures/transcripts/` holds transcript lines cut down to ids, times,
  model and usage (session and message ids replaced by placeholders; two lines of
  session 3 retimed to straddle New York's midnight) with matching ledger days.
- `src-tauri/fleet/tests/fixtures/otel/{delta,cumulative}/*.json` are OTLP/HTTP
  JSON exports recorded from live `claude -p` sessions (Claude Code 2.1.301),
  with `user.email`, `user.account_uuid`, `user.account_id`, `user.id` and
  `organization.id` replaced by fixed placeholders. Re-record rather than
  hand-edit when Claude Code's export shape changes.

## scan_scope

- include: `src/`, `src-tauri/src/`, `src-tauri/fleet/src/`, `hooks/`,
  `statusline/`, `scripts/`
- exclude: `node_modules/`, `src-tauri/target/`, `src-tauri/icons/`, `assets/`,
  `src/fleet/faces/` (kourai portraits cut by `scripts/cut_workers.py` and
  `scripts/cut-portraits.py`)
- `src/dev-fixture.json` and `src/dev-fleet.json` are harness input for
  `visual-check.sh`, excluded from both builds on purpose. `src/dev-fleet.json`
  is generated by that script and gitignored. The wall's `?demo` sample,
  `scripts/fixtures/fleet-demo.json`, sits outside `src/` so no build bundles
  it; serve the repo root and open `/src/wall.html?demo`.

## docs_site

- none. Documentation is `README.md`, `ROADMAP.md` and `IMPL.md` at the root,
  plus `docs/`. There is no Zensical site, no
  `zensical.toml` and no Pages deploy, so the docs-site dimension of any audit is N/A here.
