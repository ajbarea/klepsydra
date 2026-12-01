<!-- budget: 900 words -->
# Water-clock data

`fleet-day.local.json` holds what every fleet agent on this machine did over the last 24 hours. The three water-clock mockups are drawn from it. The file is gitignored because it is built from private session records. `extract.py` rebuilds it:

```
python3 -I extract.py --out fleet-day.local.json   # --end EPOCH --hours 24 --no-gh are optional
```

Without the private file, the mockups load `fleet-day.demo.json`: a made-up day in the same schema, written by `demo.py` (seeded, so every run gives the same file). Its sessions, times and counts are invented, and it names only public repos.

```
python3 -I demo.py --out fleet-day.demo.json
```

The script reads only from its arguments or default paths, and it prints its run counts to stderr. It never copies prompt, reply or tool text. Notes and labels come from fixed word lists, public repo names (klepsydra, techne, talks, claude-prefs), PR numbers and an allowlist of command words. Every other repo is shown as `private repo`.

## Fields

All times are epoch seconds. The window is the 24 hours before the run, in America/New_York.

| Field | What it holds | Source |
|---|---|---|
| `agents[].id` | Session id. Delegate runs with no session use `delegate:<run id>`, and Copilot workers use `copilot-pid:<pid>` | transcript file name, fleet record, delegate log, Copilot log name |
| `character`, `portrait`, `accent` | The card's character, chosen the way the wall chooses it: the orchestrator's face, else the wall's pick, the ledger's pick, then the session's own voice. `portrait` is `assets/portraits/<face>.jpg` when one exists, else `src/fleet/faces/<theme>/<face>-full.webp` | live wall, day ledger `picks`/`voices`, fleet record, `klepsydra-cast.json` |
| `title` | The card title, headless job name or delegate kind. Jobs in private repos get a generic title | wall, ledger `labels`, record, headless ledger |
| `engine`, `account`, `role` | `claude`/`agy`/`copilot`, account label, and orchestrator or worker | fleet record. Headless jobs run on `~/.claude-api` and are labelled `API` |
| `repo`, `branch` | The repo the agent worked in. The branch is shown only for public repos | record `where`, transcript `cwd`/`gitBranch` |
| `segments` | Contiguous states with no overlap, from the agent's first sign of life to the window end. After the session exits, the state is `ended` | see "States" |
| `events` | `prompt`, `reply`, `commit`, `push`, `pr_open`, `pr_merge`, `ci_red`, `review`, `lock_wait`, `done`, `error`, `compaction` | see "Events" |
| `activity` | `[bucket_start, tool_calls, output_tokens]` per 5-minute bucket. Empty buckets are left out. Subagent work counts toward its parent | `tool_use` blocks, `usage.output_tokens` per message id |
| `lock.holds`, `lock.waits` | Use of the heavy test lock (`/tmp/fleet-heavy.lock`). Waits by subagents use their parent's id | see "Lock" |
| `reviews` | `[t, open PRs]` at the window start and at each change after it | `gh search prs --owner ajbarea`, open plus closed since the window start, drafts left out |
| `gaps` | What could not be measured in this run | the script |

## States

- `working`: from a turn's prompt (typed, queued, a brief, a background result, a scheduled fire, or a headless resume) to the turn's last line.
- `tool_wait`: one tool call that ran 2 minutes or longer. The note is the command's first word (setup words such as `cd` and `mkdir` are skipped), `flock` for a locked command, or the tool's name.
- `lock_wait`: blocked on the heavy lock (see "Lock").
- `waiting_you`: the turn ended on a question, meaning it used AskUserQuestion or its last paragraph has a question mark. A live `needs` flag also counts. Headless jobs never get this state.
- `idle`: the turn ended with nothing asked.
- `error`: an API retry run, or a turn that ended on an API error, until the next prompt.
- `done`: the fleet record says the agent reported done, before it was closed.
- `ended`: from exit to the window end.

Segments marked `coarse` come from agy and Copilot. Delegate runs are one block. Interactive agy sessions are one block from start to their last turn, and Copilot workers count as working wherever their process log shows activity within 5 minutes.

## Events

Git and PR events come only from commands that actually ran. Heredoc bodies and quoted strings are ignored, and failed calls are skipped. A push or a created or merged PR also comes from Claude Code's `gitOperation` note. `ci_red` comes from the CI watcher's routed red runs. `review` comes from review subagents, review skills and `gh pr review`.

## Lock

A hold is a tool call that ran `heavy.sh`, a klepsydra `make` target that uses it, or `flock ... /tmp/fleet-heavy.lock`. A wait is any of three things: the `waiting for /tmp/fleet-heavy.lock` message, a `flock -w` timeout (exit 75, or a silent one shown by its length), or a gap found by allowing one holder at a time, where a hold that began while another agent held the lock is taken to wait until that hold ended.

## Known gaps

The run's own list is in `gaps`. The main ones:

- Holds are measured as whole tool-call spans, so they are upper bounds. 8 holds still overlap another agent's hold.
- 19 heavy commands ran in the background and were dropped. agy and Copilot holds are not visible at all.
- `waiting_you` comes from a rule of thumb, not a recorded state.
- `reviews` counts open PRs. It does not show whether a review was requested.

## Dropped or unclassified (2026-12-01 14:25 run)

- 3 refused delegate calls were dropped because they never ran.
- 8 Copilot processes under 5 minutes matched no delegate call and were dropped.
- 19 heavy commands ran in the background, and 1 exit-75 match was too short to be a lock timeout. Both were dropped.
- 1 tool result had no matching tool call.
- 2 explicit lock waits had no recorded holder. Each is shown as a wait for the whole call, with no hold.
- 1 fleet record from before the window was skipped.

## Checks

- **Spot checks** compared 3 segments for each of two agents with the raw transcript lines. All 6 held to within a second.
  - fix-k636 (headless, klepsydra). `working` 03:36:09–03:37:30 runs from the brief to the first locked Bash call. `lock_wait` 03:37:30–03:46:41 ends where the previous holder's hold ended, and the call's own result follows 3 s later. `error` 04:55:35–04:55:44 runs from a billing-error message to the next resume prompt.
  - Klepsydra#618 (interactive). `working` 12:09:21–12:18:27 runs from the brief to a Bash call. `tool_wait` 12:18:27–12:23:17 is one locked call of 4 min 50 s. `idle` 12:27:48–12:35:35 runs from `turn_duration` to the next background-result prompt.
- **Day ledger, 2026-12-01.** Output tokens matched exactly for 16 of 24 sessions. The other 8 came out 1–25% under the ledger, since the ledger also counts model calls with no transcript line. Commits matched exactly for 19 of 24 sessions. Every ledger session in the window has a transcript.
