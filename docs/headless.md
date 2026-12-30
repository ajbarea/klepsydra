# Headless jobs: fleet work on the API credit

<!-- budget: 1200 words -->

`fleet headless` runs one fleet job as a one-shot `claude -p` on an API
credential, so queue items can spend free API credit before the Claude
subscription's weekly limit (#260). Interactive sessions stay on the
subscription. Code: `fleet/headless.sh`; tests: `make test-headless`.

## The rule

| Session | Runs on |
|---|---|
| Heph, workers, anything in a tmux pane (`fleet/launch.sh`) | the claude.ai subscription only |
| `fleet headless` jobs | the API credit, through an `apiKeyHelper` |

Promotional API credit does not cover interactive Claude Code: on 11-01 an
interactive session on a lab key failed with "Credit balance too low", while
`claude -p` on the same key worked (#241). A session started with a key also
loses the claude.ai login, its connectors and Remote Control. So `launch.sh`
and the wall's launcher drop every such variable from each session they start
([the list](#a-pc-that-needs-a-proxy)). `launch.sh` also refuses to
start when a settings file the session would read (user, project, local,
managed, the worker settings or `--settings`) sets an `apiKeyHelper` or a key,
and `fleet doctor` fails on it. Claude Code ranks each of those above the
subscription login ([Authentication
precedence](https://code.claude.com/docs/en/authentication#authentication-precedence)).

## A PC that needs a proxy

A tmux server keeps the environment of whoever started it and hands it to every
later pane. A variable set for one command would so reach sessions started days
later. Each start (`fleet launch` and what goes through it: recover, resume,
fresh starts; the wall's own launch of Claude, agy or Copilot; `fleet delegate`;
`fleet headless`)
therefore drops, by purpose:

| What it does | Examples (all of them: `API_ENV` and `NET_ENV` in `fleet/lib.sh`) |
|---|---|
| signs a request | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, client certificates |
| says where it goes | `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK` and the other clouds' |
| leads it there | `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `NODE_EXTRA_CA_CERTS` |

agy and Copilot also start without what they would use in place of their own login:
`GH_TOKEN`, `GITHUB_TOKEN`, `COPILOT_PROVIDER_*` and the rest of `ENGINE_ENV`. A Claude
session keeps those, since its git and `gh` may need them.

To keep a proxy or a certificate, put it in the `env` block of
`~/.claude/settings.json`:

```json
{ "env": { "HTTPS_PROXY": "http://proxy.example.com:8080", "NODE_EXTRA_CA_CERTS": "/etc/ssl/company.pem" } }
```

Claude Code applies that block itself, to its own requests and to the commands it
runs, and [recommends it](https://code.claude.com/docs/en/network-config) for sessions
that do not start in your shell. `fleet accounts sync` copies it to the other
accounts' folders. agy and Copilot get the proxy and certificate variables found
there, from `fleet delegate` and from the wall. `fleet headless` has a folder of its own:
put the block in `~/.claude-api/settings.json` too. A gateway's `ANTHROPIC_BASE_URL`
goes in the same block.

## Setup, once

1. Log in to the credit's workspace with the `ant` CLI:
   `ant --profile ldqis auth login`. The token lasts about 8 hours and the CLI
   renews it.
2. Make the config folder the jobs use, `~/.claude-api`, with a
   `settings.json` that prints that token:

   ```json
   {
     "apiKeyHelper": "ant --profile ldqis auth print-credentials --access-token",
     "env": { "CLAUDE_CODE_API_KEY_HELPER_TTL_MS": "900000" }
   }
   ```

   A helper renews the token during a long job, which a fixed
   `ANTHROPIC_AUTH_TOKEN` would not.
3. Run `fleet accounts sync --headless`. The folder then has the rules of
   `~/.claude`: its `CLAUDE.md` is a link to the main one, and the main
   `permissions.deny` rules it lacks go at the end of its own list. A rule that
   opens a path (`Read(!sample.env)`) is left out and said: put last, it would
   [open what the rules before it refuse](https://code.claude.com/docs/en/permissions).
   For the same reason a main rule is added again after a `!` rule of the folder's own.
   One about the main folder's own files (`Read(/x)`) goes by its whole path. (One
   settings file that both folders link to cannot do that: write such a rule as `Read(~/.claude/x)`.) A
   `CLAUDE.md` that stood there is kept beside the link, under a name the
   command prints. Nothing else in the folder changes.
4. `fleet doctor` then reports `auth mode: subscription + headless credit`.

Step 3 needs no repeat: each `fleet install` runs it, and so does the
`fleet-accounts-sync` service, when the main settings change and every hour.
`fleet doctor` fails while the folder is out of step, with that command. A second headless folder is
not known to the fleet: name it, `fleet accounts sync --headless DIR`.

`FLEET_HEADLESS_CONFIG` and `FLEET_HEADLESS_PROFILE` change the folder and the
profile.

## Running a job

```bash
fleet headless fix-123 brief.md --repo ~/ajsoftworks/klepsydra --budget 5
fleet headless --status
```

- **NAME** is used once. The job gets the worktree
  `<repo>/.claude/worktrees/headless-NAME` on a new branch `headless-NAME`,
  made from the repo's default branch. The orchestrator's names (`heph`,
  `athena`, `hephaestus`, any case) are refused: the hooks take a session
  named heph for him, and a face's name starts him.
- **BRIEF** is a file, or `-` for stdin. Its text is appended to
  `fleet/headless-rules.md` as the prompt, so include any task-specific
  instructions in it.
- **`--budget`** is the hard cap in dollars: default 10, at most 50
  (`FLEET_HEADLESS_MAX_USD`). Claude Code stops the run when it is reached.
- **`--model`** defaults to `claude-opus-5-5`.
- **`--wait`** runs in the foreground and exits with the job's status.
  Without it the command returns once the job has started.

The job runs with `--permission-mode bypassPermissions` and
`--permission-prompts none`, since nobody can answer a prompt. It runs in the
workers' memory- and task-capped scope, and it stops after 6 hours
(`FLEET_HEADLESS_TIMEOUT`). It refuses to start without an `ant` login and
prints the command that fixes it.

## Seeing a job to its end

A `claude -p` job ends when its turn ends, and nothing wakes it when
something finishes later. On 11-13 three jobs stopped half done this way: one
started its browser suite in the background and wrote "I'll continue once it
finishes", and two lost a call that Claude Code moved to the background when it
reached the 10-minute tool limit while waiting on the heavy lock. One of them
had wrapped the lock around a `sleep`, which outlived it and held the lock for
30 minutes. The runner guards each of these:

| Guard | Does |
|---|---|
| Rules (`fleet/headless-rules.md`) | put before every brief: foreground only, no background jobs, watchers or monitors, each command under 8 minutes and each lock wait under 7, the heavy lock per command (`flock -o -E 75 -w 420 /tmp/fleet-heavy.lock timeout 480 <command>`, issued again on exit 75), `browser_close` after the last browser action (#379), a final message that starts with `FINAL REPORT:`, and a friction line in the fleet friction log for anything that failed or misled, listed under `Friction:` in that report |
| Environment and tools | `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, so a command at its tool timeout stops instead of moving to the background, and `CLAUDE_CODE_DISABLE_AGENT_VIEW=1`; `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS` at 16 minutes, so a 7-minute lock wait and an 8-minute run fit in one call; `--disallowedTools Monitor,ScheduleWakeup,CronCreate`, since Monitor still runs in the background |
| Resume loop | a run whose last message does not start with `FINAL REPORT:` (bold, a heading or any case counts) is resumed (`claude -p --resume <session>`) with a fixed "continue to the end, foreground only" message, up to 4 times (`FLEET_HEADLESS_RESUMES`); a report whose last lines say "I'll continue" or "I'm waiting" is resumed once |
| Spent credit (#429) | a run that ends on the API's spend-limit 400 ("You have reached your specified workspace API usage limits. You will regain access on 2026-12-01 at 00:00 UTC.") ends the job at once as `credit-exhausted`, with no resume, recording the reset the error names as `credit_reset` (UTC); an error with no date and time it can read is taken to reset on the 1st of the next month, 00:00 UTC (`credit_reset_known: false`). A 429 rate limit or a 529 overload is resumed as before. Until that reset, `fleet headless` refuses new jobs and names the reset in UTC and local time, `--status` opens with a `Credit:` line, and `fleet doctor`'s `auth mode:` warns that the credit is out; once the limit is raised in the Console, `FLEET_HEADLESS_IGNORE_CREDIT=1` starts a job (logged as a warning, and kept out of the job's environment), and a job that started after the record ended and succeeds clears it. A record with neither reset nor end time to read blocks nothing, and `--status` and `fleet doctor` say so |
| Stall | past the resumes, with under a cent of budget left, with no cost or session in the result, or on a claude older than 2.1.277, the job reads `stalled` in `--status`, the ledger and the fleet log, and `--wait` exits 1 |
| Reaper | after every run, and when the runner is stopped, it stops what the job started since it began: every other process in the job's scope, every process carrying the job's `KLEPSYDRA_AGENT` (Claude Code runs each Bash command in a session of its own), and claude's session; TERM, then KILL; the record counts them as `reaped`. A process whose environment it cannot read is skipped quietly |
| `fleet doctor` | `heavy lock:` names each holder (pid, command, age, scope, job) and the runs queued; it warns when a holder is a bare `sleep` or its headless job has ended, with the pid to stop |

A resumed run reports the session's whole spend (from Claude Code 2.1.277), so
the record's cost is the largest `total_cost_usd` seen (a crash may report 0),
and each resume gets the budget less that spend as its `--max-budget-usd`, which
counts only its own run
([cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)). A
resume that ends with no result leaves the cost a floor: `--status` shows it as
`$1.2+`. The reaper acts on a cgroup only when it is the unit `fleet headless`
made for the job, never its caller's. A runner killed outright (KILL, OOM) cannot reap; `fleet
doctor` then names what it left holding the lock.

## Where the spend shows

| Place | What |
|---|---|
| `fleet headless --status` | running jobs, then each finished job's cost, budget, time, exit, result, resumes and stopped leftovers, and the total |
| `$FLEET_STATE/headless/ledger.jsonl` | one line per finished job |
| `fleet log` | `headless job ended` with name, model, `cost_usd`, seconds and exit |
| `$FLEET_STATE/headless/NAME/` | `job.json`, `brief.md`, `stream.jsonl` (the run), `stderr.log` |
| klepsydra's Ledger | the job's tokens, when the default config folder sets the telemetry `env` block, which the job copies |
| the wall's water clock | the Headless runs row: each job by name, live from its start, then how it ended and what it cost (below) |

The API config folders run no hooks, so a job never reaches the wall's day log
the way a session does (#784). `fleet headless` writes the job's own lines
there instead (`history/YYYY-MM-DD.jsonl` in the app data dir, kind
`headless`): a `start` (name, session, repo, branch, model, budget, time limit),
a `spend` after each run that did not end the job, and an `end` (result, exit,
cost). Each job gets its session id up front (`claude -p --session-id`, per the
[CLI reference](https://code.claude.com/docs/en/cli-reference)), so while it
runs the app raises its spend to what the telemetry ledger holds for that
session, which the job's export reaches every minute
([monitoring](https://code.claude.com/docs/en/monitoring-usage)). The ledger
keeps one file per local day, so a job that crossed midnight keeps the most the
running app showed before, never less (an app started after midnight shows the
job's last logged spend until its end line). The same holds after an end whose
cost is unknown or only a floor (`$1.20+`). The row's right edge names a lone running job and
its spend so far. A job past its time limit with no `end` line (a runner killed
outright) shows its end as unknown (#920). A wall whose day log says nothing about API jobs (no day yet, or an
older app) counts them as unknown, never as none.

The cost is the `total_cost_usd` of the run's final `result` message: Claude
Code's estimate from token counts, not the bill
([headless docs](https://code.claude.com/docs/en/headless)). The Console's usage
page is the billing record. A job stopped at its cap reads
`error_max_budget_usd`; one with no result message reads `no result`, a
timed-out one `timeout`, one that never wrote its report `stalled`, one the
spend limit ended `credit-exhausted`, and one whose runner was stopped `stopped`.
