# IMPL: feat/ci-gate-739 (klepsydra#739, PR1 of 3)

## Slice
No push leaves the machine unless `make pre-push` passed on the exact tree pushed.
- `fleet/ci_gate.py`: `run` (= `make pre-push`), `hook`, `parity`, `status`, `install`/`ensure`/
  `doctor`, `stats` (= `fleet ci-stats DAYS`, in 3-day slices under GitHub's 1,000-run cap).
- `ci-gate.toml`: every CI step named once, in a check or a skip with a why. A check that takes
  no heavy slot runs on any change (a test holds it); heavy ones are scoped to the fleet's folders.
- Stamp: `<common-dir>/ci-gate/trees/<tree>.json`, the worktree's tree before and after the run;
  untracked files stop it; cached passes are written only once the tree proved unmoved.
- Hook: `<common-dir>/hooks/pre-push` plus a wrapper copy that a repo's own hook runs through
  the canonical block (doctor judges what git runs, whole). Bash decides a push is gated before
  python starts; refuses an unstamped tree and a push that would cancel a running run (its
  workflow's concurrency) unless a run on that head is red; gh down: waits only inside 30 min of
  our own push of that head.
- Wiring: `fleet ci-gate`, `fleet ci-stats`; launch.sh + install.sh run `ensure`; doctor warns.

## Done
- 70 tests (bash/python ref-parser differential; the repo block byte for byte under dash and
  bash), `--mutate` with baseline + self-removing canary. /code-review medium + readers r1-r9.
- Live `make pre-push` found local-only failures, fixed: test_review_cap's inherited hooks path,
  slice needs `env -u BASH_ENV` (as CI), the #517 tests now count shimmed ticks on a fake uptime.
- Baseline 7 d (12-04): klepsydra 282 PR runs, 38% cancelled, 0.72 red per merged PR; techne
  180, 28%, 0.96. Re-measure 12-11.
- Live: hook in ~/ajsoftworks/klepsydra (this worktree's gate until merge); unstamped push refused.

## Next
- Reader r10 until clean, then a stamped push, PR, merge, `fleet ci-gate ensure` from main.
- PR2 (techne): phylax blocks --no-verify / -c core.hooksPath / HUSKY=0 for Claude; template
  `pre-push: fleet ci-gate run` + ci-gate.toml for sisters; techne's own manifest.
- PR3: ci_watch classes each red run; a `ci-repeat` issue per class at 2 reds/7 d; parity fails
  while a skip's class has an open ci-repeat issue.

## Deferred
- Windows clippy leg (WSL); Rust toolchain pin #745; AST mutants #746; shard selector #747.
- Local shellcheck may skip dataflow (#503); parity matches step names, not commands.
- gh_slug in push-guard.sh and ci_gate.py; stamps are forgeable client-side files.

## Verify
- `python3 -I fleet/test_ci_gate.py` and `--mutate`; `python3 -I fleet/ci_gate.py parity`
- `uvx ruff@0.17.3 check fleet/`; `make pre-push` (bare)
