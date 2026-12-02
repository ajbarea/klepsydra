# IMPL: workflow tracing, `fleet trace` (branch feat/fleet-trace)

AJ 12-02: "improve our logging so that we know when our workflow messes up and can
trace exactly what happened". Sister PRs: techne (logging standard, phylax trace
fields) and the private prefs repo (poll-loop hook refusals logged).

## Slice
`fleet trace` (fleet/trace.py, stdlib, read-only) merges every fleet log into one
timeline for a session, agent or job name, PR, run id, unit or commit, and
`--failures` lists what went wrong, one incident per cause, repeats folded. Writers
now carry the joins: W3C TRACEPARENT per unit of work (lib.sh; a worker, headless
job and delegate each start a trace), flog stamps trace_id/span_id/parent_span_id
and the calling Claude session (caller_session).

## Done (12-02)
- trace.py readers: fleet.log + rotations, ci.log, alerts, day logs, headless,
  delegates, phylax, the prefs hook log, am-auth, keryx, done/finished, HEPH.md
  (approximate), transcripts (API errors, hook refusals, what started each turn),
  GitHub runs and attempts with --gh. keryx clip cuts are derived with their cause.
- launch.sh: each worker its own trace; the launcher drops TRACEPARENT/FLEET_RUN_ID
  so the tmux server no longer hands one run id to every pane (it had since 11-29).
- delegate.sh: every refusal logged at warn with its test and inputs (task size,
  outside path, folder, secret); caller_session + trace in meta.json; an answer
  that opens "Blocked" gets outcome=blocked and a warn line (12-01 agy lane).
- headless.sh: job trace, parent_trace, caller_session, session_id in job.json.
- lib.sh: the unreadable-card warning logs once per change (was ~70% of fleet.log).
- Replay of 12-01/02: all four incidents reconstruct (PR body has the output).

## Next
PR, elenchus with an independent reader, merge; `fleet install` so the live fleet
runs the new lib.sh; update the installed phylax (11-16 build lacks denial logging).

## Verify
`python3 -I fleet/test_trace.py`; `make test-headless`; `make test-delegate`;
`make shellcheck`; live: `fleet trace --failures --hours 12`,
`fleet trace --commit c02dbdc --repo klepsydra --gh`.
