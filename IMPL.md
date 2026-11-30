# IMPL: #429 headless ends at once on a spent API credit (branch feat/headless-credit-429)

Issue: https://github.com/ajbarea/klepsydra/issues/429

## Slice
`fleet headless` reads the API's spend-limit 400 as a spent credit, not a
stall: the job ends as `credit-exhausted` with the reset the error names, new
jobs are refused until then, doctor and `--status` say so, and the reaper reads
`/proc/<pid>/environ` quietly.

## Done (11-30)
- lib.sh: `credit_spent` (error result, status 400 when given, text names the
  limit), `credit_reset` (the error's date and time, else the 1st of next
  month 00:00 UTC), `credit_out` (newest credit-exhausted or success line in
  the ledger decides), `credit_label`, `proc_env`.
- headless.sh: run_job breaks on it (no resume), records `credit_reset` and
  `credit_reset_known` in job.json and the ledger; the start refuses (exit 2)
  unless `FLEET_HEADLESS_IGNORE_CREDIT=1`; `--status` opens with `Credit:`.
- doctor.sh: `auth mode:` warns until the reset; /proc reads go through
  `proc_env` or silence errors before opening the input.
- Tests: fleet/test_headless.sh, a credit section on its own state folder,
  from the real 11-17 result (fleet/fixtures/headless-credit-spent-2.1.316.jsonl);
  429, 529 and a quoting report stay on the resume path. Mutants (8) each red.
- Docs: docs/headless.md, docs/fleet.md.

- Review r1 (fresh Opus, on 4c92dcb, no Blocking): a success clears a record
  only when it started at or after the record ended; a record with neither
  reset nor end blocks nothing and says so (status, doctor, log); the
  override is stripped from the job's env and logs a WARN; the credit match
  needs `api_error_status == 400`; tests for known:false in the refusal,
  doctor and --status, stop vs credit, `proc_env` under FLEET_PROC. Each
  fix's mutant red.

## Next
- Round-2 verify pass; merge after it.

## Verify
- `make test-headless`, `make test-fleet`, `bash scripts/shellcheck.sh -x fleet/*.sh`
- Live: the 11-17 records read stalled; the first new spend-limit 400 marks
  the ledger, after which `fleet doctor` warns until the reset.
