# IMPL: fix/717-jump-helper (#717)

Open terminal hung 15 s ("WSL did not answer") on ~12% of clicks: each Jump started a new
wsl.exe session, which stalls under load (microsoft/WSL#40795, #42006).

## Slice
A kept-alive launcher helper per distro: the app starts `wsl.exe ... klepsydra-launch.sh serve`
once (on a snapshot with tmux sessions) and sends each Jump down its stdin
(`ID TAB jump SOCKET PANE PID START`, answer `ID TAB CODE TAB LINE`). The pipe is the app's own
child: no port, no token. Helper waits 5 s (`HELPER_WAIT`); if it is not running, ended, or silent,
the Jump goes the old way (new wsl.exe) in what is left of the 15 s. 3 misses in a row end the
helper; a failed start retries after 30 s.

## Done
- helper.rs (Helpers, spawn, call, jump_or, answer) + launcher `serve`/`serve_one`, wired in
  launch.rs (`jump_through_helper`) and fleet.rs (`warm_helpers`).
- Tests: 17 in helper.rs (Linux; scratch crate including helper.rs via #[path] runs them on WSL,
  the Tauri crate does not build here). 13 hand mutants of the guards, all killed.
- make shellcheck clean, make test-launch 342/342.

## Next
1. PR, CI green; build-windows.sh --check (Windows clippy + tests).
2. Measure under `fleet heavy` load: helper call vs `wsl.exe -e true`, 100 each; p50/p95, timeouts.
3. elenchus review to clean, merge, build + install, live check at 1920, comment on #717.

## Verify
- scratch crate: `[lib] #[path = ".../src-tauri/src/helper.rs"] mod helper;` + `hooks` symlink
  beside the crate dir; `cargo test`, `cargo clippy --all-targets -- -D warnings`
- `make shellcheck`, `make test-launch`, `cd src-tauri && cargo fmt --all --check`
