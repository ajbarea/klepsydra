# IMPL: #588 one command for every allowance (branch headless-588-usage)

Issue: https://github.com/ajbarea/klepsydra/issues/588 (11-30 scope comment)

## Slice
`fleet accounts [--json]` shows every allowance the fleet routes on: the
Claude folders and agy as before, Copilot's AI credits this month, and the
ldqis API credit (balance, and spend per workspace cap).

## Done (11-30)
- fleet/accounts.sh takes the subcommand over from fleet/fleet. Records first,
  then text or `--json`. agy's windows lose main's trailing comma.
- Copilot: GitHub's `ai_credit/usage` (premium requests replaced 06-01);
  `premium_request/usage` only when the credits are empty and it has rows.
  Allowance not in any API: `FLEET_COPILOT_ALLOWANCE` gives room, else unknown.
- API: no Admin API for the credit balance or expiry (claude-code#111609), so
  unknown. Spend per workspace from cost_report, names from workspaces, caps
  from spend_limits (beta), only when `ant auth status` shows `org:admin`;
  else `unknown: needs ant auth login --admin --profile ldqis`.
- Bounds: one 10 s deadline for both network readers, inner timeouts with
  slack, the reader's process tree killed at the deadline. Token on curl's
  stdin only.
- Tests: fleet/test_accounts.sh (`make test-accounts`, CI step), stubs serve
  fleet/fixtures (GitHub and the 403 live; Admin API 200s docs-shaped).
  12 guard mutants each red.
- Review r1 (fresh Opus): 5 Should-fix, all fixed (fallback unit, fallback
  error, argv size via --slurpfile, usage line, curl's reason on no answer,
  timeout slack).

## Next
- Verify r2 (fresh Opus): fixes hold; only a flaky timing bound, loosened. PR open; CI runs every fleet shard.

## Verify
- `make test-accounts`, `bash scripts/shellcheck.sh -x fleet/accounts.sh fleet/test_accounts.sh fleet/fleet`
- Live: `fleet accounts` and `fleet accounts --json`.
