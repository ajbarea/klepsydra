# IMPL: #618 review-queue cap (branch feat/618-review-cap)

Issue: https://github.com/ajbarea/klepsydra/issues/618

## Slice
Refuse new free-engine (agy, Copilot) PR jobs while `FLEET_REVIEW_CAP` (10)
of their PRs wait for review; label every fleet PR `engine:<x>`; show the
queue in `fleet accounts` and the review cost per engine in `fleet prs`.

## Done (12-01)
- Headless commit (rebased on main ee2decc, clean): review_queue.py (one
  GraphQL read of the active sisters, 120 s cache, fail closed),
  review-cap.sh gate, `fleet prs`, gates in `delegate --kind draft` and
  `fleet brief`, doctor's unlabelled warning, brief tail + headless rule 7.
- Opus pass: the cap counts a PR whenever any engine label is agy/copilot and
  whoever opened it (cloud Copilot agent, Opus takeover); unknown engine:<x>
  ignored; cache versioned (CACHE_V); doctor/--unlabelled only for PRs opened
  since 2026-12-01 (LABELS_SINCE); brief.sh checks every label, not the first;
  `fleet accounts` gains a review-queue line (third network source, same
  deadline); docs/fleet.md routing row says `fleet prs --cap` before a free
  worker.
- Tests: test_review_cap.sh 47/47, test_accounts.sh 49/49; 19/19 refusal
  mutants red (scratch harness mutants.py, see PR).
- Live: labels created; 22 open agy/Copilot PRs backfilled from worktree +
  HEPH.md evidence; `fleet prs --cap` exits 3.

## Next
- PR, independent Opus review rounds until clean.
- #639 (`fleet launch --engine`) must call `review_cap_gate` (comment there).

## Verify
`bash fleet/test_review_cap.sh`; `bash fleet/test_accounts.sh`;
`make test-delegate`; `fleet prs --cap; echo $?` (live).
