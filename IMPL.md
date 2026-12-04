# IMPL: fix/717-jump-helper (#717)

Open terminal hung 15 s ("WSL did not answer") on 11% of clicks (96 of 872): each Jump started a new
wsl.exe session, which stalls under load (microsoft/WSL#40795, #42006).

## Slice
A kept-alive launcher helper per distro: the first Jump starts `wsl.exe ... klepsydra-launch.sh
serve`; later Jumps go down its stdin (`ID TAB jump SOCKET PANE PID START`). The helper says
`ID TAB ack` at once, then `ID TAB CODE TAB OUT TAB ERR`. No helper, or no ack in 2 s
(`HELPER_TAKE_WAIT`): the Jump starts its own wsl.exe in what is left of the 15 s. When a taken
Jump runs again: see `Helpers::jump_or`. `serve` ends before taking a request once its file changed.
`keep_helpers` (each snapshot) ends helpers whose distro lists no session with a pane; only a Jump
starts one, and only the start a slot names (`Slot::Starting(generation)`) may fill it.
`helper.rs` = protocol over handed pipes (no process code: guards.test.js); `launch.rs` starts it
via the shared `wsl_command`; `said.rs` = the card-line rule both paths share.

## Done
- Review rounds 1-3 (code-review medium + Opus readers): guard kept (spec row reversed with
  evidence), ack, lazy start + retain, stdout/stderr apart, waiter race, reinstall restart, shared
  wsl_command / launcher_call, non-blocking teardown, generation-tagged starts, stderr drained,
  start-up warnings let through (5 lines).
- Tests: 24 helper + 1 said + 3 launch.rs serve tests vs the real launcher (+ helper_distros).
  25 guard mutants killed across rounds. guards.test.js 51/51. CI windows-latest clippy + tests green on 505280f.
- Measured (C:\Users\ajbar\klepsydra-perf\j717, measure.ps1, 100 pairs each, pane %999999):
  load4-head (HEAD protocol, CPU pressure 69%): helper p50 41 / p95 59 ms, ack p95 11 ms;
  wsl.exe p50 174 / p95 200 ms. load2 (round-1 protocol, Windows cargo build): helper p95 119 ms,
  wsl.exe p95 1505 ms, 17/100 >1 s. 0 timeouts on either path in every run. sparse3 (round-1
  protocol, 30-90 s gaps) still running.
- Live baseline klepsydra.log 10-29..12-04: 872 jumps, 96 timeouts (11.0%), p95 15.05 s.

## Next
1. Round 4 (fresh Opus reader): no code bugs; minors fixed (5 start-up lines exactly, with a
   boundary test; a Jump's children get no copy of the answer pipe, with a test that fails on
   the old launcher in 20 s). Hold: a successful Jump through the helper, live, before merge.
2. Build the branch (KLEPSYDRA_STAGE=klepsydra-build-k717), install exe + hooks, Open terminal
   on cards with and without a tab; klepsydra.log must show the helper answered. Then merge,
   comment on #717. sparse3 (idle 30-90 s gaps): wsl.exe 6/100 timeouts, helper 0.

## Verify
- scratch crate (scratchpad ht/crate): lib.rs `#[path]` said.rs + helper.rs, `gen.py` copies the
  launch.rs serve tests; `cargo test`, `cargo clippy --all-targets -- -D warnings`
- `node --test src/*.test.js`, `make shellcheck`, `make test-launch` (two one-off load flakes seen:
  #290 viewer killed, linux Iconic raise), `cd src-tauri && cargo fmt --all --check`
