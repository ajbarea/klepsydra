# IMPL: feat/ci-gate-739 (klepsydra#739, PR1 of 3)

## Slice
No push leaves the machine unless `make pre-push` passed on the exact tree pushed.
- `fleet/ci_gate.py`: `run` (= `make pre-push`), `hook` (git pre-push), `parity`, `status`,
  `install`/`ensure`/`doctor`, `stats` (= `fleet ci-stats DAYS`).
- `ci-gate.toml`: every ci.yml step named once, in a check (paths, run, class) or a skip with a why.
- Stamp: `<git-common-dir>/ci-gate/trees/<tree>.json`, the worktree's tree (`git add -A`,
  scratch index) taken before and after the run; untracked files stop the run; cached check
  passes are written only once the tree proved unmoved.
- Hook: `<git-common-dir>/hooks/pre-push` (every worktree; fleet-hooks chains to it) and a copy
  at `<git-common-dir>/ci-gate/pre-push`, which a repo's own hook runs through the canonical
  block install prints (doctor accepts only that block, whole). Bash decides a push
  is gated (a pushed branch commit carries ci-gate.toml) before python starts. Refuses an
  unstamped tree, and a push that would cancel a queued or running run on the remote head
  (its workflow's concurrency, read from the pushed commit) unless a run on it is red. gh
  unreachable: refuse only inside FLEET_CI_GATE_WINDOW_MIN (30) of our own push of that head.
- Wiring: `fleet ci-gate`, `fleet ci-stats`; launch.sh + install.sh run `ensure`; doctor warns.

## Done
- PR1 code, 69 tests (a bash/python ref-parser differential, the repo block byte for byte under
  dash and bash), `--mutate` over the guards (baseline + self-removing canary first);
  /code-review medium (9 fixed), reader r1 (10), r2 (6), r3 (6), r4 (4: doctor judges what git
  runs: executable, block first; canary; empty stdin; slice runs `env -u BASH_ENV` as CI does),
  r5 (parity sweep: pwsh required, BASH_ENV/ENV stripped for every check; doctor judges gate
  files whole), r6 (shell lint runs CI's `make shellcheck` once any shell file changes; keryx
  from a temp shallow clone of main; a mangled gate line is reported), r7 (light checks run on any
  change, heavy ones scoped to the fleet's folders, include_str! sweep test, cache = false for
  keryx; selector precision #747), r8 (a test holds "no heavy slot => paths **" (biome, ruff,
  cargo-fmt joined); the #517 tests count shimmed sleep ticks, no wall clock; stats asks in
  3-day slices under GitHub's 1,000-run cap and says when one is cut; suites keep doctor off
  the real repos). Baseline 7 d (12-04): klepsydra 38% cancelled,
  0.72 red per merged PR; techne 28%, 1.00.
- Live: hook installed in ~/ajsoftworks/klepsydra (points at this worktree's gate until merge;
  then `fleet ci-gate ensure` from main); unstamped push refused.

## Next
- Reader r9 (fresh) until clean, verify pass, `make pre-push` stamped push, PR, merge, ensure.
- PR2 (techne): phylax blocks --no-verify / -c core.hooksPath for Claude (12-04: it does not);
  template `pre-push: fleet ci-gate run` + ci-gate.toml for sisters; techne's own manifest
  (mutation changed-lines, CodSpeed smoke).
- PR3: ci_watch classes each red run, files/bumps one `ci-repeat` issue per class at 2 reds/7 d;
  parity fails while a skip's class has an open ci-repeat issue.

## Deferred
- Windows-only clippy leg: no local counterpart on WSL (2 reds/14 d).
- Rust toolchain unpinned (#745; local stable updated to CI's 1.100.1 on 12-04).
- Generated (AST) mutants instead of a hand list (#746).
- A Markdown-only change selects every fleet shard, in CI too (#747).
- Local shellcheck skips dataflow analysis when memory is short (#503 policy).
- gh_slug in push-guard.sh and ci_gate.py; stamps are forgeable client-side files.
- Parity matches CI step names, not commands: a check's run must rebuild CI's environment by
  hand (slice: `env -u BASH_ENV`, found by a live run).
- HUSKY=0 skips husky's hooks like --no-verify: for PR2's phylax list.

## Verify
- `python3 -I fleet/test_ci_gate.py` and `--mutate`; `python3 -I fleet/ci_gate.py parity`
- `uvx ruff@0.17.3 check fleet/`; `bash scripts/shellcheck.sh` on changed shell files
