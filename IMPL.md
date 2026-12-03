# IMPL: feat/fleet-guard-709 (#709 fleet guard, #705 needs-you gate)

## Slice
A root-installed PreToolUse guard (managed settings drop-in) refusing raw `claude`
launches, `klepsydra-launch.sh new`, tmux sends on the fleet's server, writes to the
main checkout's fleet/ and hooks/ (and installed copies), and needs-you choices; the
same choice matcher in `ci_watch.py needs-you add`.

## Done
- `fleet/guard/fleet-guard.sh` (bash fast path), `fleet_guard.py` (the check),
  `50-fleet-guard.json` (managed entry: exec form, env -i, onFailure block).
- Tests: `test_guard.py` (case table through module + bash entry, --mutate, --latency),
  `test_differential.py` (generated commands run in sandboxed bash). `make test-guard`, CI step.
- doctor line "fleet guard" (missing/stale warn, loose FAIL); cases in test_fleet.sh.
- `ci_watch.add_line` refuses choice lines (gate=False for CI's own red lines).
- docs/fleet-guard.md with AJ's PowerShell install (quoting checked on PS 5.1).
- Harvested from #287 (feat/orch-guard-264): run-shape exemption `bash FILE` /
  `python3 [-I] FILE` only, dash-led word is never the file; tmux table resolution by
  name/alias/unique prefix; over-approximate, never model bash; differential vs bash.

## Next
- Real-corpus FP pass (scratchpad corpus.py over a week of transcripts); fix FPs.
- Review loop (fresh Opus reader per round until clean, then verify), PR, merge.
- After merge: `fleet install`; live check of user-level parts; root command to Heph.

## Verify
- `make test-guard`, `python3 -I fleet/test_ci_watch.py`, `make test-fleet` (doctor),
  `uvx ruff@0.17.3 check`, `bash scripts/shellcheck.sh -x fleet/guard/fleet-guard.sh fleet/doctor.sh`
