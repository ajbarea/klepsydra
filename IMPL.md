# IMPL: klepsydra#511, fleet cleanup enforced in code (PR #514)

Branch feat/fleet-cleanup-511 (local worktree .claude/worktrees/pr-514, branch tidy-514).
Refs #349. Needs techne#394 (`_shared/cleanup.py`). Rule (AJ 11-20): finished work lives only
in git + GitHub; nothing else keeps a done list. #621 builds on this after merge.

## Slice
- `fleet/tidy.py` (`fleet tidy [--apply] [PART...]`, dry run by default; --apply drops only
  what the saved tidy-preview.md shows): heph, briefs, archive, queue, done, expired.
  `--report FILE` for the fleet-cleanup timer (every 6 h); doctor's `cleanup` line reads it.
- Briefing path: `prune_shots.briefing_dir()` is the one Python resolver (BRIEFING_DIR, else
  FLEET_BRIEFING, else lib.sh's rule: FLEET_WSL_BRIEFING or the WSL clone, else
  ~/fleet-briefing). Empty = unset. tidy imports it.
- `not_the_briefing()`: queue/done/expired refuse unless the folder is absolute, holds
  queue.md + needs-you.md and is its own git toplevel; checked in main before any part runs.
  report() skips the shots prune and the scan then, and writes `briefing_said`.
- Sync lock: `briefing_lock()` = FileLock(.git/fleet-sync.lock, FLEET_SYNC_WAIT, 60 s like
  sync-briefing.sh's `flock -w 60`); busy -> part skipped, nothing written, exit 75
  (EX_TEMPFAIL). A real failure (1) outranks 75.
- report(): a report it cannot write exits 1 with a message and leaves no temp file.

## Done
- ✅ r1-r5 + 14 verify passes (see git log).
- ✅ agy/Heph review at 46fbd19: B1 (FLEET_BRIEFING ignored), B2 (empty BRIEFING_DIR = cwd),
  S3 (unbounded sync-lock wait) fixed with tests; leads fixed: non-git / nested briefing
  refused, report() mkstemp guarded. Each fix mutation-checked (12 mutants, all red).

## Verify
- `TECHNE_CLEANUP=<cleanup.py at ci.yml's pin> python3 -I fleet/test_tidy.py` (98 OK)
- `python3 -I fleet/test_prune_shots.py` (11), `bash fleet/test_sync_mirror.sh` (8)
- `make test-fleet FLEET_PICK=doctor` (193), `make shellcheck`, `uvx ruff@0.17.3 check`

## Next
1. 📋 Independent review of the B1/B2/S3 fix commit (fresh reviewer, diff + open findings).
2. 📋 After techne#394 merges: repin ci.yml's techne ref to its merge SHA (another task).
3. 📋 Open leads, not fixed here: prune_shots' own fleet-sync.lock wait is unbounded
   (the timer path is capped by report's 540 s timeout); git calls inherit GIT_* env;
   the saved dry-run list has no age limit.
- Never `--apply heph` on the live file yourself; the orchestrator runs it after the dry run.
