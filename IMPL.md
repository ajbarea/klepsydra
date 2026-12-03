# IMPL: klepsydra, branch fix/build-windows-symlink-stage-576 (#576)

**Slice:** `scripts/build-windows.sh` refuses a stage that is a symlink (rsync --delete would
mirror into its target), and refuses a Windows stage path with a trailing backslash instead of
stripping it (the stop filter would then match nothing).

**Done:** both guards, a dangling and a live symlink case, an end-to-end run against a decoy
checkout (its files survive), the trailing-backslash stop case. Hand mutants of both killed.

**Next:** review, CI, merge; then #715 (resume leaves old panes holding cap slots).

**Backlog tally (12-03):** closed with evidence 11 (klepsydra #490 #578 #30 #162 #227; techne
#277 #316 #449 #373 #434 #470). Fixed via PR: open techne#489 (#118), techne#490 (#208), this.

**Verify:** `bash scripts/test_build_windows.sh`; `bash scripts/test_shellcheck.sh`.
