# IMPL: #586 Amber Door row disclosure (branch fix/amber-expand-586)

## Done
- E item titles are disclosure buttons. Clicking toggles one row's details, nested lines,
  links and Copy in place; Enter/Space toggle and Escape collapses while preserving focus.
- J/K move and expand the active row; O and E remain functional. D keeps its original
  focused-row disclosure mechanism.
- Removed the separate focus card so the E row is the only place showing the item's detail.
- Added browser coverage for toggle, keyboard actions, one-open-row behavior, D regression,
  polite status announcements, reduced motion and stable row position.
- Captured before/expanded E screenshots from the demo fixture at 1920 and 390, dark and
  light, under `/mnt/c/Users/ajbar/fleet-briefing/shots/2026-12-02/`.

## Next
- PR #701 is open with `bug`, `engine:copilot`, and assignee `ajbarea`. CI was pending on
  the one check; no review comments had arrived.
- Opus reviews, rebuilds the installed app and checks it live. Do not merge this PR.
- Report is at `~/.local/state/fleet-orchestrator/briefs-free/klepsydra-586-report.md`.

## Verify
- `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py`: 117 passed.
- `node --test src/*.test.js`: 651 passed.
- `npm run lint` and `uvx ruff check`: passed.
- Inverting the row-toggle condition made the browser suite fail as expected.
- `make lint` is not a defined Make target; the repository's available JS and Python lint commands passed.
- Installed app not rebuilt.
