# IMPL: #656 water clock, step 2: the day log (branch feat/day-history-656)

Issue: https://github.com/ajbarea/klepsydra/issues/656 (design = SEELE pick C).
Steps, one PR each, merged in order: 1 mockups (#660), 2 this day log, 3 the view
(branch feat/water-clock-656, worktree clock-656, stacked on this one).

## Slice
The fleet's day as JSON lines in the app data dir's `history/`, and the app
serving the last 24 h to the wall (`day_subscribe`) and the phone (`/day.json`).

## Done (12-01)
- Hook: a line per state change and per tool call of 2 min or more (a word from
  a fixed list), one append per event. Commits and pushes from git's reflog
  (reflog_ships, before the fleet lock, one tail: HEAD's log and
  <remote>/<branch>'s), for a Bash call naming git, in the session folder's
  repo only (git -C / cd elsewhere: #672). 28-case corpus against real git,
  1500-remote-ref timing case.
- Same-format writers: the resume service's agy state (block identical in the
  hook and fleet/lib.sh), ci_watch.py (red runs; PRs opened and merged from the
  shared open-PR list, forks skipped, set saved before lines), heavy.sh (#423).
- Prune: hourly, today and two days before; a file past 16 MiB gets `.full`.
- history.rs: new bytes only, partial lines held, shrunk files reread; dedupes
  ships on (sid, kind, sha) and PR moves on (kind, repo, pr); serves
  branch_ships; never a lock target.
- Review r5: the r4 stamp gate dropped (unsound with parallel calls and shared
  session ids); history_append 3 tests + the append (9p data dir). r6 verify:
  the r5 git -C reading regressed mixed commands; backed out, limit pinned by a
  test, follow-up #672.

## Next
- Last-fix verify pass (fresh Opus), CI, merge; then step 3 (clock-656 IMPL.md).

## Verify
- `bash hooks/test_fleet.sh` (730 checks), `python3 -I fleet/test_ci_watch.py`,
  `(cd src-tauri && cargo test -p klepsydra-fleet history phone)`,
  `node --test src/*.test.js`, `make shellcheck`, `make test-fleet` (CI).
