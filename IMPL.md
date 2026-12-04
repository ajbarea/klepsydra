# IMPL: fix/717-jump-helper (#717)

Open terminal hung 15 s ("WSL did not answer") on ~12% of clicks: each Jump started a new
wsl.exe session, which stalls under load (microsoft/WSL#40795, #42006).

## Slice
A kept-alive launcher helper per distro: the first Jump starts `wsl.exe ... klepsydra-launch.sh
serve`; later Jumps go down its stdin (`ID TAB jump SOCKET PANE PID START`). The helper says
`ID TAB ack` at once, then `ID TAB CODE TAB OUT TAB ERR`. No ack in 2 s (`HELPER_TAKE_WAIT`), or no
helper, or it ended: the Jump starts its own wsl.exe in what is left of the 15 s. Once acked it is
waited for, never run twice. `serve` ends before taking a request once its file changed (install).
`keep_helpers` (each snapshot) ends helpers whose distro has no session with a pane; a snapshot never
starts one. `helper.rs` = protocol over handed pipes (no process code: guards.test.js); `launch.rs`
starts it via the shared `wsl_command`; `said.rs` = the card-line rule both paths share.

## Done
- Round 1 review (code-review medium + Opus reader): fixed guard B1 (spec row reversed with
  evidence, spawning kept in launch.rs), ack (S1), lazy start + retain (S2), stdout/stderr apart,
  waiter race, reinstall restart, shared wsl_command / launcher_call.
- Tests: 19 helper + 1 said (scratch crate), 3 launch.rs serve tests vs the real launcher (scratch
  copy via gen.py; CI Linux). 19/19 guard mutants killed. guards.test.js green.
- Measured (C:\Users\ajbar\klepsydra-perf\j717, measure.ps1): load1 (browser suite) helper p50
  17 ms p95 21; wsl.exe p50 147 p95 172; load2 (Windows cargo build) helper p95 119 ms, wsl.exe
  p95 1505 ms, 17/100 >1 s; 0 timeouts either. sparse3 (100 pairs, 30-90 s gaps) running.
- Live baseline klepsydra.log 10-29..12-04: 872 jumps, 96 timeouts (11.0%), p95 15.05 s.

## Next
1. Round 2 review (fresh reader), CI green, Windows check (`KLEPSYDRA_STAGE=klepsydra-build-k717`).
2. Merge, build + install, live check at 1920 (Open terminal on several cards), #717 comment.

## Verify
- scratch crate (scratchpad ht/crate): lib.rs `#[path]` said.rs + helper.rs, `gen.py` copies the
  launch.rs serve tests; `cargo test`, `cargo clippy --all-targets -- -D warnings`
- `node --test src/*.test.js`, `make shellcheck`, `make test-launch` (two one-off load flakes seen:
  #290 viewer killed, linux Iconic raise), `cd src-tauri && cargo fmt --all --check`
