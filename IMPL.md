# IMPL: klepsydra, branch fix/resume-retire-old-pane-715 (#715)

**Slice:** a resume fresh start whose old pane will not take /exit no longer leaves it running
beside its successor, holding a worker-cap slot. `fresh()` calls `keep_or_kill_old`: the old
pane is killed (its work is in the fresh session), unless its box holds typed text (AJ's).
`retire()` now logs what the screen showed when /exit cannot go in (box, input, last 8 lines).

**Done:** code; fake pane `deaf` option; tests in test_fleet.sh after "logged with the new
pane": e2e deaf old pane killed and logged, the refusal's screen fields, kept with typed
text, a pane already gone untouched. Root cause not reproduced: a live Haiku pane with a
background agent (running and finished) took /exit and parsed fine.

**Next (done: shard 171/171, shellcheck, 4 mutants killed; PR #721 open):** review (reader + code-review medium running); mutation-check
`keep_or_kill_old` (the holds_input branch, the kill); restore main's IMPL.md before the PR
(squash would replace main's); PR `Closes #715`; Opus reader (guard code: until clean).

**Verify:** `make test-fleet FLEET_SHARD=resume`; `bash scripts/test_shellcheck.sh`.

**Backlog tally (12-03):** closed 11 with evidence; merged techne#490 (#208, fa6cc4a) and
techne#489 (#118, 2f934a5). klepsydra#716 (#576): rounds 1-7 each found a new path to the
rsync/rm (r7: two-CR .git line); structural fix 4533f9b (GIT_DIR, exact stale line, nest
by identity); r8 reader running. #721 (#715): reader + code-review fixes applied
(uncommitted until the mutant batch ends): refusal-only kill, killable, leave_modes.
Verify shellcheck with `bash scripts/shellcheck.sh -x FILES`, not test_shellcheck.sh.
