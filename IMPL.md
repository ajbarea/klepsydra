# IMPL: feat/ci-gate-739 (klepsydra#739, PR1 of 3)

## Slice
No push leaves the machine unless `make pre-push` passed on the exact tree pushed.
- `fleet/ci_gate.py`: `run` (= `make pre-push`), `hook` (git pre-push), `parity`, `status`,
  `install`/`ensure`/`doctor`, `stats` (= `fleet ci-stats DAYS`).
- `ci-gate.toml`: every ci.yml step mapped to a local check (paths, run, class) or a skip with a why.
- Stamp: `<git-common-dir>/ci-gate/trees/<tree>.json`, the tree being the worktree as
  `git add -A` would commit it, taken before and after the run (equal, or no stamp).
- Hook: in `<git-common-dir>/hooks/pre-push` (all worktrees; fleet-hooks chains to it).
  Refuses an unstamped tree; refuses while the remote head's CI run is in progress unless a
  run on it is red. gh unreachable: refuse only inside FLEET_CI_GATE_WINDOW_MIN (30) of our
  own last push of that head, else allow with a logged warning.
- Wiring: `fleet ci-gate`, `fleet ci-stats`, launch.sh + install.sh run `ensure`, doctor flags.

## Done
- (in progress)

## Next
- PR2 (techne): phylax blocks --no-verify / -c core.hooksPath for Claude (verified 12-04: it
  does not today; only the free-engine pr-gate does), checks the stamp before push; template
  `make pre-push` + ci-gate.toml for sisters; techne's mutation (diff-scoped) + CodSpeed smoke.
- PR3: ci_watch classes each red run, files/bumps one `ci-repeat` issue per class at 2 reds/7 d;
  parity fails while a skip's class has an open ci-repeat issue.
- PR4 (issue comment): Stop hook reads the same stamp.

## Verify
- `python3 -I fleet/test_ci_gate.py` and `--mutate`; `python3 -I fleet/ci_gate.py parity`
- `uvx ruff@0.17.3 check fleet/`; `bash scripts/shellcheck.sh` on changed shell files
