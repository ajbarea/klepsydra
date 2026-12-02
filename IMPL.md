# IMPL: #533 show when an agent holds the shared browser (PR #556, branch feat/browser-in-use-533)

Issue #533. Opus redesign to the smaller design in
https://github.com/ajbarea/klepsydra/pull/556#issuecomment-7182947522;
rebased as one commit on main 12-02, reviewed by a fresh Opus reader.

## Slice
Card shows a **browser** chip while the session's file mark is "used" or
"open". Fleet hook (PostToolUse, `mcp__*playwright*__browser_*`) marks
"used"; `klepsydra-browser.sh` confirms "open" once it sees that claude's own
mcp-chrome Chrome, marks "closed" when it goes. `--pre-tool` never blocks:
when a confirmed window closed under the caller it adds a note once, exit 0.

## Done
- Fleet hook marks; `reconcile` decides every mark under the fleet lock;
  `--sync` from each resume pass; `--pre-tool` builtins-only until a mark.
- `fleet install` registers `--pre-tool || true` once the copy matches; keeps
  symlink and mode; refuses empty or unparseable settings.
- Resume unit carries WSL_DISTRO_NAME (12-02 review Blocking: without it
  `--sync` skipped every session, since the files carry the hook's distro).
- doctor: holder name, per-account "browser hook" line. Rust `browser: bool`.
- 12-02 checks: doctor shard 193/0, hooks/test_fleet.sh 691/0,
  hooks/test_browser.sh 92/0, cargo test -p klepsydra-fleet 473/0,
  test_wall_browser browser_chip chip_name 5/0, node fleet-model 81/0.
  Pre-tool cost: 1 exec, 4 ms unmarked; 6-7 execs, under 30 ms marked.

## Next
1. CI green on the pushed head; verify pass on the 12-02 fixes.
2. Merge; `fleet install` (unit + hook); live: chip on a real card during a
   Playwright call, `fleet doctor` "browser hook" ok on both accounts.

## Verify
`make test-fleet FLEET_SHARD=doctor`, `bash hooks/test_browser.sh`,
`bash hooks/test_fleet.sh` (heavy lock), `cargo test -p klepsydra-fleet`.
