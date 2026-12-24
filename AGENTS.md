# klepsydra

klepsydra is an always-on-top desktop gauge (Tauri 2 shell, plain JavaScript frontend, Bash hooks) that shows how much of the Claude Code usage limit is used, fed by the `statusLine` hook. Humans start with [README.md](README.md).

## Commands

`.claude/skill-context.md` (`## audit`) lists every suite, and every change runs all of them. Before a PR:

- `node --test src/*.test.js`
- `bash statusline/test_statusline.sh`, `bash hooks/test_fleet.sh`, `bash hooks/test_signin.sh`, `bash scripts/test_measure_memory.sh`, `bash scripts/test_build_windows.sh`
- `make test-headless` (`fleet headless` and the subscription-only launch rule; no tmux, no lock)
- `make test-engine` (`hooks/test_engine.sh`: the agy and Copilot hook adapters; no tmux, no lock)
- `python3 -I fleet/root/test_root.py` (the root helpers, never as root; `--write` after changing a file in `fleet/root/`). Never run `fleet/root/ci-root.sh`: it is GitHub's runner's
- `make test-fleet` (one shard with `FLEET_SHARD=<area>`; CI runs them all), `make test-launch`, `make test-delegate`, `make test-cap`, `make test-heavy-lock` (all start tmux servers), `make test-guard`, `make test-slice`, `make shellcheck` (CI's files, `-x`) and `make pre-push` (the gate before a push): each takes a slot of the fleet's heavy pool itself, so run them bare; any other heavy command runs as `fleet heavy <command>`
- `npm run lint` (Biome's `noConsole`: pages log through `src/log.js`) and `uvx ruff check` (the Python scripts, with ruff's `G` and `LOG` logging rules)
- `(cd src-tauri && cargo fmt --all --check && cargo clippy --workspace --all-targets -- -D warnings)`
- `(cd src-tauri && cargo test -p klepsydra-fleet)`
- the pages in a real browser: `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py CASE...`, only the cases your change touches (an unknown name fails). CI runs the whole wall, phone (`scripts/test_phone_browser.py`) and rooms (`scripts/test_rooms_browser.py`) suites on every pull request that reaches them (`.github/workflows/browser.yml`), so never run a whole one here; a red job keeps its log, and pictures of the pages at its first failed checks, for 14 days. On any branch, without a pull request: `gh workflow run browser.yml --ref BRANCH`

Under WSL the app crate cannot compile (no WebKitGTK headers): use `-p klepsydra-fleet` for clippy and `bash scripts/build-windows.sh --check` for the rest. From a worktree, set `KLEPSYDRA_STAGE=klepsydra-build-<name>` so it mirrors into a stage of its own; `<name>` takes only letters, digits, `.` and `_` (`scripts/build-windows.sh` refuses `-`), so write `agents-md` as `agents_md`.

## Rules

- Work in a git worktree and open a pull request; `main` is protected.
- Never commit `COMMITS.md` (a local scratchpad).
- Diagnostics go through the `log` crate in Rust and `src/log.js` in the pages, never `println!`, `eprintln!` or `console.log` (clippy and Biome fail on them); every Rust log call names its event (`event = "klepsydra.AREA.WHAT"`, a test checks); README's Logs section says where the file is and what a line holds.
- The gauge never shows a confident wrong number: a stale reading says its age, an ended window says when it reset (ROADMAP, Design constraint).
- Claude and agy usage readings come only from the `statusLine` hook; Copilot's from `fleet accounts` (below). The app adds no API calls, credentials or second background process for them. The one process the app keeps running is the Jump helper (#717, `src-tauri/src/helper.rs`): a `wsl.exe` it starts on a Jump and talks to over its own pipes. The fleet scripts in `fleet/` are separate WSL services; `fleet/ci_watch.py` reads GitHub's API with the `gh` login and writes `ci.json`, which the app only reads; `fleet accounts` writes Copilot's reading the same way (`accounts/copilot-primary/fleet-accounts.json`, docs/engines.md); `fleet/whatsnew.py` reads merged pull requests at an install or a build and writes `installed.json` and `whatsnew.json` (docs/whats-new.md).
- Readings belong in the app data dir and harness output in temp. Never write an install-directory path (`AppData\Local\Klepsydra`, or `LOCALAPPDATA` / `local_data_dir` joined to klepsydra) in shell, JS or Rust sources; CI greps for it.
- The OTLP receiver listens only on `127.0.0.1:4318` and refuses requests carrying an `Origin` header. The ledger never stores the account email or organization ID the exports carry, and the fixtures in `src-tauri/fleet/tests/fixtures/otel/` hold placeholder identities: re-record them from a live session rather than hand-editing.
- Signing in from Settings (#972) only starts each tool's own login (`hooks/klepsydra-signin.sh`): no code may read a credentials file, ask a tool for its token, or open a page `signin.rs` `page_ok` does not name. Say "Sign in to Claude Code", never "Sign in with Claude" (Anthropic's terms). An address, a one-time code and a person's name live in memory while they are shown; no log line, file or phone route may have one.
- The phone wall (`src-tauri/fleet/src/phone.rs`) listens only on `127.0.0.1:8318`, only while Settings' "Phone wall" is on, answers only GET and HEAD, and admits only a loopback or `*.ts.net` Host, a same-origin `Origin` and no Funnel. No route may write or reach a session action; a session reaches the phone cut to the fields the wall reads (`phone.rs` `SESSION_FIELDS`), its account under the ordinal its readings have (`x1` when it has none). A session reaches it with `in_pane`, whether it runs in a terminal pane, never the pane. The fleet's day reaches it only as `history.rs` cuts it, at `/day.json`: session ids, state names, tool words from the hook's fixed list, commit ids, repo names, the branches of red runs and of PRs opened or merged, PR numbers, and each session's identity as `who.rs` writes it (its name, a cast face key, engine, repo, branch, and two flags: whether it ran in a pane and whether it was the orchestrator); never a command, a pane id or a heavy-lock target. Account data reaches it only as `usage.rs` cuts it: per session reading, its label, `observed_at`, `written_at` and the `five_hour`, `seven_day` and `spend_limit` windows' percent and reset time, under an ordinal account (`a1`), and `hidden: true` when the meter leaves that account out; never an account or session id, an email, a file name or another window. The CI watch reaches it only as `ci.rs` cuts it: red runs' repo, workflow, branch, PR number, failing step and triaged cause, each capped, and a link only to a GitHub Actions run. What's new reaches it only as `whatsnew.rs` cuts it, at `/whatsnew.json`: the repo's name, each part's commit time, how many changes are new or wait for a part, and per merged PR its number, time, capped line and a cast face key; the phone keeps its own look and sends none back. A session's latest message reaches it whole only as `reply.rs` `message` reads it, at `/message/<id>`: the text (8,000 characters at most) whose first 300 the card already shows, for a card the phone shows, never cached. The saved density reaches it as one of three words (`density`), for Today's streams.
- Adding an input shape to the statusLine hook means adding a fixture in `statusline/fixtures/`.
- Do not run `scripts/measure-memory.sh run` (8 hours), `scripts/build-windows.sh` without `--check`, `scripts/build-linux.sh`, `scripts/visual-check.sh`, `scripts/cut-portraits.py`, `scripts/render-themes.sh` or `npm run tauri dev`; they are long, interactive or platform-bound.

## State

`IMPL.md` holds the current slice and next step; `ROADMAP.md` the long view.
`.claude/skill-context.md` holds the facts the techne skills read for this repo.
