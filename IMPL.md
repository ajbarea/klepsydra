# IMPL: #618 review-queue cap (branch feat/618-review-cap, PR #653)

Issue: https://github.com/ajbarea/klepsydra/issues/618

## Slice
No free engine (agy, Copilot) opens a PR while `FLEET_REVIEW_CAP` (10) of
their PRs wait for review; every fleet PR carries `engine:<x>`; the queue
shows in `fleet accounts`, the review cost per engine in `fleet prs`.

## Done (12-01)
- review_queue.py: one GraphQL read of the active sisters, 120 s cache
  (versioned), fail closed (GitHub down, rate limit, no sister answering,
  >100 PRs, bad cap/TTL/timeout). Counts a PR when any engine label (any case)
  is agy/copilot, whoever opened it. `unlabelled`: AJ's solo-repo PRs since
  2026-12-01. `labels`: solo sisters only.
- Gates: hooks/klepsydra-pr-gate.sh (its own bash word scanner; gh pr create|new
  needs `--label engine:<own>` and `fleet prs --cap` read fresh; gh api
  /pulls writes and createPullRequest denied). agy: the adapter sources it
  (PreToolUse timeout 15 s, decision before the card update). Copilot:
  ~/.copilot/hooks/klepsydra-review-cap.json from `fleet install`.
  Also `fleet delegate --kind draft` and `fleet prs --cap`.
- `fleet accounts` review-queue line; doctor's unlabelled warning; brief tail
  and headless rule 7 ask for the label; docs/fleet.md + engines.md.
- Backfill: 21 open agy PRs labelled `engine:agy` from worktree + HEPH.md
  evidence.
- Tests: test_review_cap.sh 99, test_accounts.sh 49, test_engine; mutants
  r1 19/19, r2 28/28. test_fleet keeps install off real ~/.gemini, ~/.copilot.
- Live: real agy and Copilot sessions ran gh pr create; the gate denied it
  with the real queue (22 vs 10). agy payload: plain `CommandLine`.
- Review: r1 (1 Blocking, 5 Should-fix), r2 (4 Should-fix), r3 (1 Blocking:
  shlex read newlines as blanks) fixed. The gate now scans as bash does
  (newlines, comments, heredocs, $(...), reserved words, redirects); a
  differential test runs 32 commands in real bash with a stub gh and the gate
  agrees on all. CI red on guards-reach (copilot.json unlisted): listed.
- r4 (1 Blocking: heredoc in $(...) with an apostrophe hid later commands):
  substitutions scanned recursively, heredoc-aware; an unclosed scan that
  names a PR denies (fail closed); command on fd 3; 152-row corpus in
  fleet/fixtures/pr-gate-corpus.txt agrees with bash.
- r5 (1 Should-fix: EOF) inside $( held a labelled PR): fixed, plus -o
  values, flock/xargs -I, list-built words (300 KB in 35 ms).

## Next
- r6: CLEAN (Nits only, filed as #655). CI green on f208b7e. Not merged:
  waiting on the orchestrator's merge.
- After merge: `fleet install --hooks` puts both hooks live.
- ldqis/ldqis holds four engine labels from the headless run (needs-you).

## Verify
`bash fleet/test_review_cap.sh`; `bash fleet/test_accounts.sh`;
`bash hooks/test_engine.sh`; `make test-fleet FLEET_SHARD=doctor`;
`fleet prs --cap; echo $?`.
