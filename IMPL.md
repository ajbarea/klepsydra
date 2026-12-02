# IMPL: #661 fleet keepalive (branch feat/keepalive-661)

Issue: https://github.com/ajbarea/klepsydra/issues/661

## Slice
A model-free `fleet keepalive` pass on a systemd user timer every 10 min
(`OnCalendar=*:02/10`, `Persistent=true`): recover a gone orchestrator, nudge
an idle one while room and work sit idle (twice, 20 min apart), then one line
under Needs you; quiet until the earliest reset when every engine is spent;
idle spans over 15 min logged with their reason; a `fleet doctor` line.

## Done (12-01)
- fleet/keepalive.sh (+ `fleet keepalive [on|off|status]`, `--doctor`); the
  orchestrator is read from `fleet recover --dry-run` (one judge for both).
- lib.sh: `TURN_DONE_JQ` (turn_done and keepalive), `fleet_interop` (moved from
  tmux-watch), `room_resets[_vars]` (one read for room and resets; headroom
  stays fork-free). accounts.sh --json: each window's reset beside its room.
- tmux-watch: another recover's lock costs no try; #154 case left to keepalive.
- install.sh units, cutover.sh UNITS, doctor.sh line, dispatcher, docs.
- ci_watch.py: needs-you lines failed since the file's title became
  `# Needs you` (9,101 log lines); `ci_watch.py needs-you add|drop` is now the
  one writer for CI's lines and keepalive's.
- Tests: test_keepalive.sh 229 checks (~70 s, stub tmux), `--mutate` over every guard
  in keepalive.sh and lib.sh's shared predicates;
  test_ci_watch.py +1; test_fleet.sh: cutover list, install counts, tmux-watch.
- Review: /code-review medium r1 (10 findings, fixed); Opus reader r2 (1
  Blocking, 4 Should-fix, 3 Minor; fixed); r3 (2 Blocking: a delivered nudge
  is the hook's prompt, so answers come from outcomes now; background shells are
  no running turn; 1 Should-fix, 4 Minor; fixed); r4 (2 Blocking: a seen turn
  answers, a failed gh lookup is unknown work; dead engines per AJ's #661
  comment, routing part #668; fixed); r5 (async subagent is work: one
  ORCH_AT_WORK_JQ; doctor's own dead words; unknown health changes nothing);
  r6 (0 Blocking; stale workers bounded by one FRESH_JQ for both roles);
  r7 (a live orchestrator whose session file is gone is never recovered;
  recover.sh's own case is #670); /code-review medium on head (10, fixed: one
  needs-you writer in ci_watch.py, flock -o, oneshot activating, unread
  inputs unknown); r8 (pane-process check, not a ps-wide id match); r9 (tmux's
  own start time, not btime+ticks, which drifts on WSL; any claude in his pane;
  answers only by outcome, his prompts and turns postpone); r10 (a prompt
  postpones once per nudge); r11 (a worker with its file gone only holds off a
  recover, by one pane_runs_own check that also covers a /clear; the doctor
  warns while the orchestrator stays gone); r12 (one identity predicate with
  phylax's shell-parent shape; orchestrator trouble reaches needs-you after 40
  min; each branch saves its own result); r13 (only a pass that sees him ends
  the trouble, so one dying after every recover still reaches AJ); r14 (he must
  stay up an hour after a recover; the doctor warns from the last pass's result);
  r15 (one orch_escalate on every path that keeps the trouble open, swept over
  up-times 0-70 min; the doctor reads a state flag, not result text); r16 (a
  recover is a repeat only within the hour of the last; `on` restarts the clock);
  r17 (one continuity flag, orch_watch: the trouble clock runs only across
  passes that watched it; replaces the per-branch resets); r18 (redesign after
  two fix-introduced rounds: a trouble span of adjacent watched passes, AJ told
  after 40 min down or at keepalive's second recover in one span; table-tested);
  r19 (merged main; a new boot ends a span; `on` keeps an open span; #617 flags);
  r20 checkpoint: 0 Blocking, 0 Should-fix; 2 Minors fixed (a reboot forgets the
  last recover; an idle span the PC slept through ends at the last pass). Live pass: 0.67 s / 5 MB working,
  1.44 s / 45 MB full path (accounts.sh's network reads).

## Next
- PR #666. r20 fixes verified (one more Minor fixed: a paused first pass after a
  sleep); CI, merge, install (watcher 73, doctor 177, accounts 105,
  resume 164 passed locally). CI resume flake: #667.
- PR (engine:opus, assignee ajbarea, Closes #661), CI, merge, `fleet install`
  from main, `systemctl --user list-timers | grep keepalive`, real log line.

## Verify
- `make test-keepalive`, `bash fleet/test_keepalive.sh --mutate` (heavy lock)
- `python3 -I fleet/test_ci_watch.py`
- shards: `make test-fleet FLEET_PICK=doctor` / `accounts` / `resume` / `watcher`

## Deferred
- A nudge sent just before the PC sleeps keeps its count across the sleep (pre-dates
  the r20 fixes; the first pass after waking may send nudge 2 at once).
- r13 #3: a stale registry row (file pruned) whose pane id now holds an id-less
  claude holds off a recover; fails safe, and the 40-min needs-you line covers it.
- #658 lease (two machines nudging) and a direct phone push channel: #658.
- `fleet next` (#652) names the next item in the nudge once it exists.
