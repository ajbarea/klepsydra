<!-- budget: 180 words -->
# IMPL: #642 backlog counts on the wall

## Slice
Show active sister-repo issue and PR totals, queue and AJ-to-do counts, and
24-hour changes on the wall. The popover lists per-repo issue and PR counts.
The hourly history lives in the app data folder and keeps 90 days.

## Done
- Read `open_issues_count` and the existing open-PR response for each repo;
  paginate beyond 100 PRs; unread repos stay skipped and logged, with fleet
  totals and trends withheld until the next complete poll.
- Count top-level hyphenated and numbered `📋` items in `queue.md` and
  `needs-you.md` under the configured briefing folder.
- Add hourly totals to `backlog.jsonl`, trim old entries, and derive changes
  from a complete sample near 24 hours old; expose the actual sample interval
  so the wall does not overstate the trend window. Repo or briefing read
  failures, including invalid UTF-8, withhold trends; malformed history is
  logged and rebuilt without a trend. Stale readings label their age and
  withhold trends.
- Pass only bounded backlog totals and repo rows through Rust to the wall and
  phone. Show the change line and the per-repo table without new colors.
- Watcher, JavaScript wall/phone, and Rust fleet tests pass; mutation checks
  trip on the pagination, incomplete-state, trend-window, and item-format
  guards.

## Next
Commit and push the branch, then open the assigned PR with the verified live
counts and clear separation between live checks and tests. Wait for CI green,
write the orchestrator report and send it; do not merge.

## Verify
`uv run --no-project --with pytest pytest fleet/test_ci_watch.py -q`;
`uvx ruff check`; `node --test src/*.test.js`;
`cargo test -p klepsydra-fleet`; isolated live poll: 15/15 repos, 388 issues,
45 PRs, 16 queue items and 19 to-dos. Wall browser suite did not complete;
phone suite failures were reproduced on `origin/main`.
