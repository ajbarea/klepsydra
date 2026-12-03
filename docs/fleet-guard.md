# The fleet guard

<!-- budget: 900 words -->

The fleet's own rules (the worker cap, `fleet send`, PR-only changes to the
fleet) hold only while sessions use the fleet's scripts. The fleet guard
refuses the ways around them, in every session, workers and Heph alike
(#709, #705). Code: `fleet/guard/`; tests: `make test-guard`.

It is a `PreToolUse` hook on Bash, Monitor, Write, Edit, MultiEdit and NotebookEdit,
registered in a root-owned managed settings file. No user, project or plugin
setting can remove a managed hook, and its deny holds in every permission mode,
`--dangerously-skip-permissions` included
([hooks](https://code.claude.com/docs/en/hooks)). Sessions run as `ajbar`, so
they cannot change the root-owned files.

## What it refuses

| Kind | Refused | The way that works |
|---|---|---|
| launch | an interactive `claude` from a tool call | `bash ~/.local/state/fleet-orchestrator/launch.sh NAME BRIEF` (holds the worker cap); `claude -p`, `--version`, `mcp`, `plugin` and the other subcommands pass |
| tray | `klepsydra-launch.sh new` | the same launcher |
| send | `tmux send-keys`, `paste-buffer`, `run-shell`, `respawn-pane` and kin on the fleet's tmux server (socket `klepsydra`), by name, alias or prefix | `fleet send PANE TEXT`; a smoke test uses its own server, `tmux -L NAME` |
| protected | a write to the main checkout's `fleet/` or `hooks/` or an installed copy (the state folder's links, `~/.local/bin/fleet`, `~/.claude/klepsydra-*`); a destructive command on a folder holding them; a git command that changes the main checkout's files | a worktree and a PR; `git pull` in the main checkout, then `fleet install` |
| needs-you | a line added to `needs-you.md` that offers AJ a choice the fleet can settle | settle it: search, decide, do the reversible step, record it in queue.md |
| malformed | a hook input it cannot read | retry once; a repeat means the guard is broken: tell Heph |

A needs-you line passes when it names a step only AJ can take: sign, pay, log
in, submit graded work, send to a person. The same check runs in the fleet's
writer (`ci_watch.py needs-you add`), so both routes refuse the same lines.

Each refusal names the way that works and ends "Do not rephrase the command to
get past this check", so an agent does not spend turns retrying.

## How it reads a command

It does not model bash. It splits the command wherever bash could start a
command, and reads every quoted string, heredoc body and comment as code
unless bash certainly treats it as text: an argument of a program that runs
nothing, such as `grep`, `git commit -m` or `gh pr create --body`. A command it
cannot split (an open quote, a `case` inside `$(...)`) is read as code
throughout. Relative paths follow each `cd` in order and the variables the
command sets. Code for another language (`python3 - <<EOF`) is searched as
text for a `claude` string, a tmux send and a protected path.

`fleet/guard/test_differential.py` runs generated commands in a sandboxed bash
whose `claude`, `tmux` and launcher record their calls, and fails when bash ran
something the guard let through. `test_guard.py --mutate` flips each guard
condition in turn and requires a red case.

A text check cannot reach a word spliced together at run time (a `$(...)`,
`` `...` `` or `$@` inside it), a variable filled outside the command, an
encoding, a script file written first, or a link or copy made to give a folder
or a program another name. The guard holds the commands agents write to do a
job, and refuses a program named by a variable the command does not set. A
session working to disguise a refused command is a different threat; running
workers as another user would meet it.

## Speed

A call that names none of the guard's trigger words (`claude`, `tmux`, `send`,
`paste`, `respawn`, `klepsydra`, `fleet`, `ajsoftworks`, `needs-you`, `.local`),
no glob, brace, `$`, backtick or backslash, no `~`, `/` or `/home` alone, and
does not stand in a folder holding the fleet's files leaves in bash alone. Every other call and every file edit runs the Python check.
`python3 -I fleet/guard/test_guard.py --latency` measures both paths.

## Install (AJ, once, as root)

The guard's files are root-owned, so a change to them reaches the machine only
through this install. From Windows PowerShell:

```powershell
wsl -u root -e bash -euc 'src=/home/ajbar/ajsoftworks/klepsydra/fleet/guard; install -d -m 0755 -o root -g root /usr/local/lib/fleet-guard /etc/claude-code /etc/claude-code/managed-settings.d; install -m 0644 -o root -g root $src/fleet-guard.sh $src/fleet_guard.py /usr/local/lib/fleet-guard/; install -m 0644 -o root -g root $src/50-fleet-guard.json /etc/claude-code/managed-settings.d/; ls -l /usr/local/lib/fleet-guard /etc/claude-code/managed-settings.d'
```

It only copies three files from the main checkout. It uses the drop-in folder,
so a later managed file merges beside it (Claude Code reads
`managed-settings.json`, then `managed-settings.d/*.json` in order). Sessions
pick the hook up at their next start. `fleet doctor` then reads "fleet guard:
installed, root-owned, the same as ..."; after a merge that changes
`fleet/guard/`, it warns until the install runs again.

The managed entry runs the guard as `env -i PATH=/usr/bin:/bin /bin/bash
/usr/local/lib/fleet-guard/fleet-guard.sh` in exec form, so no variable a
session sets (`BASH_ENV`, `PATH`) reaches it, with `onFailure: "block"`: a
guard that crashes or times out refuses the call.

To remove it: `wsl -u root -e rm -r /usr/local/lib/fleet-guard /etc/claude-code/managed-settings.d/50-fleet-guard.json`.

## Why allowManagedHooksOnly stays off

`allowManagedHooksOnly: true` would stop every user, project and plugin hook.
The fleet's own hooks live in `~/.claude/settings.json` and phylax is a plugin,
so the flag would switch the fleet's sight off. It adds nothing here: user
settings cannot remove a managed hook, and a user's `disableAllHooks` does not
disable one.
