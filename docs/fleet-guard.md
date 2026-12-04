# The fleet guard

<!-- budget: 1100 words -->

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
| tray | `klepsydra-launch.sh new`, and its `end`, `wrapup` and `interrupt` buttons | the same launcher; `fleet close NAME`, `fleet send PANE TEXT` |
| send | on the fleet's tmux server (`tmux -L klepsydra`, `-S`, `t`, and a bare `tmux`, which in an agent's pane reaches it through `$TMUX`), any tmux command but a read (`capture-pane`, `list-*`, `display-message`, `show-*`, `has-session`) or a new window or session of its own; `-f` there; `send-keys`, `paste-buffer`, `run-shell`, a `#()` format, `respawn-pane`, `kill-*` and a `-k` that kills a window on any server not your own, by name, alias or prefix; killing Claude Code processes or the tmux server (pkill, kill, killall, a pgrep or grep pattern that matches them, a `ps` list narrowed by no pgrep or grep pattern) | `fleet send PANE TEXT`, `fleet close NAME`; a smoke test uses its own server, `tmux -L NAME` |
| protected | a write to the main checkout (any file outside `.claude/worktrees/`: it only follows main) or to an installed copy (the state folder's links, `~/.local/bin/fleet`, `~/.claude/klepsydra-*`); a destructive command on a folder holding them; a fleet install from anywhere but the main checkout (a worktree's `install.sh`, `make install-*`); in the main checkout, a program that may change files, and any git or gh command beyond reading, fetching, branches, worktrees and `git pull --ff-only origin main`; git's own config files (`~/.gitconfig`, `~/.config/git/`), and, from any worktree of the repo (/tmp too), git changes to what every worktree shares or to git's environment (GIT_DIR, GIT_CONFIG*, HOME) | a worktree and a PR; `git pull --ff-only origin main` in the main checkout, then `fleet install` |
| needs-you | a line added to `needs-you.md` (by name, through a link, or by an option such as `of=` or `-o`) that offers AJ a choice the fleet can settle, each argument and each `\n` read as a line, and an Edit judged by the whole lines it leaves; `needs-you add` with `--alert` or a mark the guard cannot read | settle it: search, decide, do the reversible step, record it in queue.md |
| malformed | a hook input it cannot read; a shell or interpreter reading commands from a pipe, a here-string built at run time, /dev/stdin or `<(..)` (`printf .. \| sh`, `cat <<EOF \| python3`) | retry once; a repeat means the guard is broken: tell Heph. A shell's commands go in a file in a worktree: `bash FILE` |

A needs-you line passes when its step (its first verb) is one only AJ can take:
sign, pay, log in, submit graded work, send to a person. The same check runs in the fleet's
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
command sets; a folder named at run time (`cd "$d"`, `$(...)`, xargs's `{}`) may
be the main checkout. In another language's code (`python3 - <<EOF`), the
commands a process start runs are read as commands (each call's strings in
order as one argv too; every string form: python's triple quotes, JS
templates, perl `q{}`/`qx{}`, ruby `%q{}`/`%x{}`, perl and ruby backticks; a
process start under any name the code binds to subprocess), and code that
does anything but read (any call off a short read-only list, a write mode)
is checked against the protected paths its strings name. Code an interpreter
runs is read wherever the interpreter stands (behind xargs, find -exec,
watch, any wrapper), and the needs-you check runs at every level a shell
runs (bash -c, a heredoc bash reads) and on code that writes a needs-you.md. Each language's ways of setting a variable (`os.environ`, perl
`$ENV{}`, ruby `ENV[]`, node `process.env`, `putenv`) count as setting it.

`fleet/guard/test_differential.py` runs generated commands in a sandboxed bash
whose `claude`, `tmux` and launcher record their calls, and fails when bash ran
something the guard let through, through the check and the bash entry. `test_guard.py
--mutate` flips each guard condition in turn and requires a red case; `--superset`
checks the bash entry refuses whatever the check refuses.

A text check cannot reach a word spliced together at run time from output the
command does not hold (a file's text, a command's output, a `$@`; what `echo`,
`printf` and `:` print is folded in), a variable filled outside the command, an
encoding, a script file written first, or a link or copy made to give a folder
or a program another name. The guard holds the commands agents write to do a
job, and refuses a program named by a variable the command does not set. A
session working to disguise a refused command is a different threat; running
workers as another user would meet it. It also leaves config the fleet's
scripts do not run from alone: `~/.claude/settings.json`, the systemd units and
the agy and Copilot hook files `fleet install` writes.

## Speed

A call that names none of the guard's trigger words (`claude`, `tmux`, `send`,
`paste`, `respawn`, `klepsydra`, `needs-you`, `.local`, `install`, every code interpreter the check reads (`python`, `node`, `perl`, `ruby`, `deno`, `bun`, `php`, `lua`, `awk` and kin), and `gitconfig` or `.config/git`),
no program that deletes, moves, copies, links or kills, no git, `cd -` or `popd`, no
glob, brace, `$`, backtick or backslash, no `~`, `.`, `..`, `/` or `/home` path,
no word that is or passes through a link, and does not stand in the main
checkout outside its worktrees, ~/.local or ~/.config/git leaves in bash alone:
a session in a worktree pays the Python check only when its command needs it.
Every other call and every file edit runs the Python check.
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
