# IMPL: klepsydra#511, fleet cleanup enforced in code (PR #514)

Branch feat/fleet-cleanup-511 (local worktree .claude/worktrees/pr-514, branch tidy-514).
Refs #349. Needs techne#394 (`_shared/cleanup.py`). Rule (AJ 11-20): finished work lives only
in git + GitHub; nothing else keeps a done list. #621 builds on this after merge.

## Slice
- `fleet/tidy.py` (`fleet tidy [--apply] [PART...]`, dry run by default; --apply drops only
  what the saved tidy-preview.md shows): heph, briefs, archive, queue, done, expired.
  `--report FILE` for the fleet-cleanup timer (every 6 h); doctor's `cleanup` line reads it.
- Shared in `prune_shots.py`, imported by tidy: `briefing_dir()` (BRIEFING_DIR, else
  FLEET_BRIEFING, else lib.sh's rule; empty = unset), `state_dir()` (empty = unset),
  `run_git()` (strips every GIT_* but the author/committer identity), `wait_seconds`,
  `FileLock`, `sync_lock()` (FLEET_SYNC_WAIT, 60 s, used by tidy and `fleet shots`).
- `not_the_briefing()`: queue/done/expired refuse unless absolute, queue.md + needs-you.md,
  own git toplevel; report() then skips the prune and writes `briefing_said`.
- Busy sync lock: tidy part skipped, exit 75 (a real failure, 1, outranks it); prune exits 1.
- heph: an undated section whose list items mostly open with a stamp (`is_log`, HEPH.md's
  `## Log (append below)`) is cut by position like a dated one, never an undated START
  HERE; the margin guard covers every later START HERE; the unit is an entry (`entries`:
  a `- ` item + its indented lines) for the cut and the standing keep; no MM-DD compared.
  `FLEET_HEPH` names the file (empty = unset, relative refused). Doctor warns past
  FLEET_HEPH_WARN_KB (256) when no tidy is due.

## Done
- ✅ r1-r5 + 14 verify passes; agy/Heph review at 46fbd19 (B1, B2, S3 + 2 leads) in c4c32dd.
- ✅ Opus r1 on c4c32dd: heph log never shrank (real copy +3,000 lines: 3,169 -> 620 now),
  inherited GIT_* aimed git at a decoy repo, restore-after-failed-commit untested, empty
  FLEET_STATE = cwd, prune_shots' unbounded lock wait. All fixed with tests; each mutant red.
- ✅ Opus r2 on 4466862 (r1 fixes held): undated handover cut as a log, per-line cut and
  standing keep, silent dead trim, FLEET_HEPH ignored. Fixed with tests; each mutant red.
- ✅ PR body refreshed (counts, today's HEPH.md numbers, `## Crons` by-design note).

## Verify
- `TECHNE_CLEANUP=<cleanup.py at ci.yml's pin> python3 -I fleet/test_tidy.py` (115 OK)
- `python3 -I fleet/test_prune_shots.py` (13), `bash fleet/test_sync_mirror.sh` (8)
- `make test-fleet FLEET_PICK=doctor`, `make shellcheck`, `uvx ruff@0.17.3 check`

## Next
1. 📋 Fresh-reviewer round 3 on the round-2 fix commit (diff + this list).
2. 📋 After techne#394 merges: repin ci.yml's techne ref to its merge SHA (another task).
3. 📋 Open: the saved dry-run list has no age limit (deferred in the PR body).
- Never `--apply heph` on the live file yourself; the orchestrator runs it after the dry run.
