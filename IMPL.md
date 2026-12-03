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

## Next (paused 12-02 for the IAAI-27 deck; issue #702, fixes #627)
- Rebased on main 51dc026 (IMPL.md conflict only). trace tests 29 OK; make shellcheck OK;
  make test-headless 186/1 FAIL (not yet read); make test-delegate 175/2 FAIL:
  1. "refusal is logged with the path it read": fixed in the pause commit (grep now takes the
     whole path token, OUTSIDE_PATH_RE + `[^space quote]*`), NOT re-run yet.
  2. "a follow-up too long to echo whole is refused with the way out" counts 'task file' twice
     on stderr (want 1): delegate.sh:458 `die` for msg size; find what else now prints
     'task file' (likely flog echoing to stderr, or the die line duplicated). Check on main too.
- Display bugs seen in the 12-02 13:38 replay: keryx cause time printed UTC under an EST
  header; derived event names cut mid-word (ci.queue_line_not_written_no_needs_you_hea);
  resume.session_file_parse_mismatch x853 is noise worth folding or fixing at the writer.
- Add `# research(2026-12)` tags in lib.sh (W3C env carrier, Stable:
  https://opentelemetry.io/docs/specs/otel/context/env-carriers/) and trace.py.
- Then: rerun the replay (`fleet trace --failures --since '12-01 19:00' --until '12-02 07:00'`)
  for the PR body (four incidents: c02dbdc #674, #611 reds, agy lane URLs, keryx#115);
  PR (enhancement, engine:opus, assignee ajbarea, Closes #702 #627); elenchus HIGH tier
  (launch/delegate guards): `/code-review medium` + fresh Opus reader, until clean; merge;
  `fleet install`; `fleet done`.
## Verify
`python3 -I fleet/test_trace.py`; `make test-headless`; `make test-delegate`;
`make shellcheck`; live: `fleet trace --failures --hours 12`,
`fleet trace --commit c02dbdc --repo klepsydra --gh`.
