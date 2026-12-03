# IMPL: fix/transcript-symlink-724

## Slice
#724: `transcript()` never found a Personal session, because `~/.claude-rit/projects` is a
link to `~/.claude/projects` and `find` walks no linked start point without `-H`. Every
Personal launch logged "brief not delivered" and the resume service retried moves.

## Done
- `fleet/lib.sh transcript()`: `find -H` (POSIX: follow only command-line links; inner links
  stay unfollowed). Fixes all callers: launch.sh `found()` (brief + Remote Control checks,
  used by every launch and resume move), recover.sh, `heph_asks`/`heph_note`.
- `src-tauri/fleet reconcile.rs read_transcripts`: same layout read twice by ledger-verify
  (`~/.claude*/projects`), doubling its file and malformed counts; roots now deduped by
  canonical path.
- Tests: test_fleet.sh `#724` (transcript + heph_asks through a link; a launch on cfg-b whose
  projects links to cfg-a's); reconcile `a_root_linked_to_another_is_read_once`.
- Mutation: Rust dedupe disabled -> (10, 2) vs (5, 1), red. Shell `-H` dropped -> all three
  #724 checks red (launch + recover shards).
- Green: `make test-fleet` 1360/0 (52 min locally), `make shellcheck`, cargo fmt + clippy,
  `cargo test --lib reconcile` 19/0.

## Next
- Open PR (label bug, assignee ajbarea, Closes #724), CI, elenchus review rounds (fresh Opus
  reader each round, stop at first clean, then one verify pass), merge. Before merge restore
  main's IMPL.md with a "Last landed" line for #724.
- After merge: ff main checkout, live check (`FLEET_PROJECTS=~/.claude-rit/projects` lookup;
  next Personal launch logs "brief delivered: a turn started"), comment on #724, `fleet done`.

## Deferred
- docs/mockups/.../extract.py globs `~/.claude*/projects` too (mockup data script, not shipped).

## Verify
- `make test-fleet` (or `FLEET_PICK=launch` / `recover` shards), `make shellcheck` (no `make lint` here)
- `cd src-tauri/fleet && cargo test --lib reconcile`
