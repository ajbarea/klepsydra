# IMPL #585: log Needs you Done and Undo

## Done
- Done and Undo outcomes now log INFO on success and WARN on refusal through
  the app logger. Records include the title, file name, 1-based line and, on
  refusal, the same reason returned to the wall.
- Only the title is logged; it is capped at 120 characters. Rust unit tests
  cover both actions, both outcomes and a long private body.

## Next
- Open the PR and hand it to Athena for review.
- Do not check the live app here. After review, Athena will build, install and
  click Done/Undo on a scratch Needs you item. Never use AJ's real file.

## Verify
- Passed: `npm run lint`, `uvx ruff check`, `cargo fmt --all --check`,
  `cargo test -p klepsydra-fleet` and fleet-crate Clippy.
- The Windows build check passed before the final small edits; subsequent
  attempts were blocked by Windows interop timing out. Linux app tests cannot
  compile here because WebKitGTK/GObject development libraries are absent.
- `hooks/test_fleet.sh` (7 failures) and `make test-review-cap` (1 failure)
  also fail on `origin/main`; these changes do not touch either code path.
- `make lint` is not a target in this checkout. `make shellcheck` was queued
  behind another repo's heavy-lock holder and could not run.
