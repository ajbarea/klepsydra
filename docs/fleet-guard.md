# The fleet guard

<!-- budget: 1100 words -->

The fleet's own rules (the worker cap, `fleet send`, PR-only changes to the
fleet) hold only while sessions use the fleet's scripts. The fleet guard
refuses the ways around them, in every session
(#709, #705). Code: `fleet/guard/`; tests: `make test-guard`.

It is a `PreToolUse` hook on Bash, Monitor, Write, Edit, MultiEdit and NotebookEdit,
registered in a root-owned managed settings file. No user, project or plugin
setting can remove a managed hook, and its deny holds in every permission mode,
`--dangerously-skip-permissions` included
([hooks](https://code.claude.com/docs/en/hooks)). Sessions run as `ajbar`, so
they cannot change the root-owned files, except as root through WSL
(`wsl.exe -u root`): the guard refuses that, and #749 closes it below the text check.

## What it refuses

| Kind | Refused | The way that works |
|---|---|---|
| launch | an interactive `claude` from a tool call | `bash ~/.local/state/fleet-orchestrator/launch.sh NAME BRIEF` (holds the worker cap); `claude -p`, `--version`, `mcp`, `plugin` and the other subcommands pass |
| tray | `klepsydra-launch.sh new`, and its `end`, `wrapup` and `interrupt` buttons | the same launcher; `fleet close NAME`, `fleet send PANE TEXT` |
| send | on the fleet's tmux server (`tmux -L klepsydra`, its socket, or a bare `tmux`, which reaches it from an agent's pane), any command but a read or a window of one's own; `send-keys`, `paste-buffer`, `run-shell`, `#()`, `respawn-*`, `kill-*` and window-killing `-k` on any server not one's own; killing Claude Code or the tmux server (pkill, kill, killall, or a pid list nothing narrows; a `ps` or `grep` beside kills whose numbers are all typed out does not count, unless its own words name a kill) | `fleet send PANE TEXT`, `fleet close NAME`; a smoke test uses its own server, `tmux -L NAME` |
| protected | a write to the main checkout (anything outside `.claude/worktrees/`: it only follows main) or to an installed copy (the state folder's links, `~/.local/bin/fleet`, `~/.claude/klepsydra-*`), or a destructive command on a folder holding them; a fleet install from anywhere but the main checkout; in the main checkout, any git or gh command beyond reading, fetching, branches, worktrees and `git pull --ff-only origin main` (or without the names, while `main` there follows `origin/main` and the command pushes nothing); `curl` there unless it only prints; git's own config files, and git changes to what every worktree shares | a worktree and a PR; `git pull --ff-only origin main` in the main checkout, then `fleet install` |
| needs-you | a line added to `needs-you.md` (by any writer, link or option such as `of=`) that offers AJ a choice the fleet can settle; an Edit is judged by the whole lines it leaves; `needs-you add` with `--alert` or a mark the guard cannot read | settle it: search, decide, do the reversible step, record it in queue.md |
| poll | a loop, in Bash or a Monitor script, that waits on a pull request by running `gh pr view` or `gh pr checks` again and again: one empty or failed read can end it as if the PR had merged (#919) | `gh event listen --resource PR_URL --event com.github.pull_request.state.changed.v1 --timeout 30m`, or `fleet pr-wait N --repo OWNER/REPO` for its CI ([fleet.md](fleet.md)) |
| heavy | a whole test suite outside the [heavy pool](heavy.md): `pytest`, `cargo test` or `playwright test` that names no test, a make target that runs one, or `pytest` with 3 or more workers (#940); and `timeout N fleet heavy COMMAND` shorter than that command's longest run and usual wait (#953). A command it cannot be sure of passes | `fleet heavy COMMAND`, or the one test file you need; `FLEET_HEAVY_TIMEOUT=SECONDS fleet heavy COMMAND`, which counts only the run |
| malformed | a hook input it cannot read; a shell or interpreter reading commands from a pipe or `<(..)` (`printf .. \| sh`); sed's `e` command or `s///e` flag, a sed script from stdin, built from an expansion or one sed would refuse, and a word bash builds that may be a sed option | retry once, then tell Heph. A shell's commands go in a file in a worktree: `bash FILE`; a sed that only prints runs as `sed --sandbox ..`; an edit goes through the Edit tool, or its built words after `--` |

A needs-you line passes when its step (its first verb) is one only AJ can take:
sign, pay, log in, submit graded work, send to a person. "Reply:", "Send:" or
"Email:" alone before a colon is a label, and the step follows it. A fleet step
named anywhere in the line ("then drop the old branches?") ends the pass. The
fleet's writer (`ci_watch.py needs-you add`) runs the same check on the same
LINE, so both routes refuse the same lines. Neither sees a line
that a script file or another machine wrote: `fleet doctor` reads the whole list with
the same check, except the fleet's own alert lines, and warns (#1005).

Each refusal says what is wrong, then the ways out, the likeliest first, and ends "Do not
rephrase the command to get past this check". A way is a command, a harness tool or a
step. Words in capitals are blanks; the guard fills those it knows, such as the pane or the
pull request. The ways are data in `fleet_guard.py` (`way()`), passed to `ctx.deny` after
the reason. `ways_out` in `test_guard.py` takes every refused case and fails when one names
no way, when the guard refuses a way or when its command does not exist. Whether a way
fits the job is checked for the commands listed by hand in `WAY_JOBS`, and what a blank is
filled with for those in `WAY_FILLS`: a new refusal needs a way, and a row there.

## How it reads a command

It reads the command as text and runs nothing. It splits it wherever bash could
start a command, and reads every quoted string, heredoc body and comment as code
unless bash certainly treats it as text: an argument of a program that runs
nothing, such as `grep`, `git commit -m` or `gh pr create --body`. A command it
cannot split is read as code throughout. A path resolves where bash stands at
that point (`shellpath.py`): after each earlier `cd`, inside a `( )` or `$(...)`
only until it closes, and for inline interpreter code, from its shell's folder.
`2>&1`, `>&-` and `<&3` name no file. sed is read as GNU sed reads it: its
options as getopt takes them (`-iSUFFIX`, `--expr=`, `-l N`), and its script as
sed compiles it, so a `;` or an `e` in an `s` replacement or an `a` text is text,
and an `e` command or `s///e` flag is found wherever sed finds one. The guard
reads sed run directly, behind the wrappers it knows, under `xargs`, `find -exec`
and `parallel`, in a shell's `-c` code (`bash -lc`, `sh -c` under `find`), in
`eval`, in a here-string fed to a shell, and in `flock -c`, `script -c`, `su -c`
and `env -S`. Other routes (`watch`, `strace`, a program held in a variable)
are klepsydra#812. A script built from an expansion (`"s/x/$v/"`, `$(...)`)
is one the guard cannot read, and is refused, with two exceptions. One is a script
that holds only addresses, `p`, `d`, `q` and their like around values that are
numbers wherever the command sets them (`"$((n-3)),$((n+9))p"`, `n=12; sed -n "${n}p"`,
`"$(grep -n x f | cut -d: -f1),+20p"`). The other is `sed --sandbox`
before the script (`-n`, `-E` and `-s` may come first): GNU sed (4.3 on) then refuses `e`, `r` and `w` itself
before it reads a line, so the script needs no reading. `--sandbox` does not hold back
`-i`, whose files are judged as before, nor what the script adds to needs-you.md. Otherwise write the value into the script. A
`$` inside quotes is text (`'$p'`, `':a;N;$!ba'`), as sed reads it. A word bash
builds at run time (`"$f"`, `*.md`, `$(git ls-files)`) is a file name when each
value in it comes from a place that cannot give an option: text written in the command, a name
the command never sets, or a program that prints names, dates or counts (`ls`, `find`,
`git ls-files`, `grep -l`, `dirname`, `mktemp`). A value from `read`, an array, `cat`, a script, `${X#..}`
or a text like `-i` is none of these. An edit in place asks more: each file must be one the
guard can name. Any other word, and xargs's input always, goes after a `--`:
`sed -i 's/a/b/' -- "$f"`, `git ls-files | xargs sed -i 's/a/b/' --`. Where the guard cannot tell which program `xargs`
or `find -exec` runs (a `"$X"` among its words), each `sed` word there is judged
as one it runs. An input `parallel` or a piped `xargs` hands over is data only
when the program it goes to runs no word it is given (`parallel echo ::: ..`,
`xargs rm`); handed to `eval`, a wrapper, `find -exec` or a shell, or left
unquoted by `{}` first or `-I`, it is code. parallel's Perl replacement strings
(`{= =}`, `--rpl`, `--plus`, or options set in `PARALLEL`) are refused. Each wrapper's
options are read as its own getopt reads them (`env -iu X`, `flock -nw 5 LOCK`);
behind `uv`, whose options grow with each release, any word `sed` is judged. A program another launches (`find -exec sh`,
`xargs parallel`, `env -S 'bash -s'`) or a pattern that may name one (`{sh,}`)
is read the same way. An extglob pattern (`@(a|b)`, `!(x)`, `+(x)`) is read as the
glob it may stand for (`klep!(x)` as `klep*`); one holding a quote or a
substitution, and a `$[...]` holding more than plain arithmetic, are refused:
name the files, or use `$((...))`.
A write in a folder known only at run time
is refused with the absolute path to use. Each refusal names the piece of the command it is about and where that stands (`matched at line 3, character 12`), the cwd it assumed
and the path it resolved, and is logged as `fleet.guard.refused` in `fleet.log`. The line's `version` is
`0+` and the first 12 digits of the SHA-256 of the guard's three files, so it says which copy refused.
`matched` and `at` hold the piece, secrets masked as in the command, and its line and character; a piece
that quotes or an expansion changed is placed by its longest word, or where the part that holds it starts.
The line holds the id the refusal shows, the check that refused and the call's
`tool_use_id`, under which the session's transcript has the call whole (#941).
`fleet guard misfire ID 'why'` marks a refusal wrong (`--suggestion`: right, but the
way it named fails; `--right` takes a mark back) and keeps the call, secrets redacted,
as a case for the guard's tests. `fleet guard misfires` judges the marked ones again with
this checkout's guard, `log` lists the last refusals, and `stats` gives refusals per 100
guarded calls. Marking changes no verdict: the call stays refused.
For text that Antigravity or Copilot sends to a running shell, the line holds the rule, the check and the ids: the
text may be a password for a prompt, so its command, folder, path, piece and reason stay out. The session still reads the whole reason.
The list of secrets is the fleet log's own (`fleet/flog.jq`) and more; `test_flog.py` fails when the guard
lacks one. The reason the session is shown is masked the same way, but for a value that is a plain word of the guard's own advice.

What passes beside a protected name (#1277), each only as far as the program itself settles it:

- **awk**: a `>` compares unless a `print` or `printf` is in the program, where it may name a file. The program is typed out, only
  `-v` and `-F`, each with its value, stand before it, and it holds no `|`, `system`, `getline` or `@`. The words in it count as text when what the
  command prints stays on the terminal, as in the next point.
- **The close of a compound command**: as in bash, a new command starts right behind `]]`, `))`, `)`, `}`, `fi`, `done` and `esac`, and
  a `<<` between `((` and `))`, or in an array's `[ ]`, is a shift. Where this differs from the plain reading, the guard reads the command
  both ways and refuses what either shows it: the second reading only adds refusals. `test_readings.py` runs random ones in bash and compares.
- **`[[ ]]`**: what stands behind its `&&` and `||` is an operand. bash alone has `[[`, and only where a command could start.
- **A path only looked at**: `B=$(readlink -f ~/.local/bin/claude); ls -la "$B" | cut -c1-80`. Each place the name stands must be an
  argument of a program that reads or prints, and what the whole command prints may reach only the terminal, `/dev/null` and programs
  that print. Every other program in the command is on one list too (`LOOKS`), and nothing stands in a `( )`, an array or a function:
  a word goes no further than these. The name is one letter or lower case, since programs read names such as `EDITOR` themselves.
- **Python**: a keyword before a bracket (`x in (1, 2)`) calls nothing.
- **Programs that only print**: `paste`, `join`, `expand`, `unexpand`, `rev`, `tsort`, `factor`, `pdfinfo`, `crontab -l` and
  `wsl.exe -l` change nothing, and `timeout N grep PATTERN` is a grep.
- **A setting's name in a pattern** (`grep 'HOME=' f`) sets nothing for the git beside it, as long as what the command prints stays
  on the terminal. `TMUX_TMPDIR=DIR` in front of tmux is read as tmux's folder, and the rest of the call is judged as before.
- **git**: `git config KEY` prints, and `git push origin --delete BRANCH` changes no file here; neither `main` nor `master` passes.
  Both only where the call itself types the whole command: in a variable, an array, `sh -c` or other code, more words may follow.
  `git merge-base A B | xargs -I{} git log --oneline {}..origin/main` reads too: one range with a branch of origin's at one end.
- **`wslpath`**: it prints a path. It passes alone or with `>/dev/null`; where something takes the path, that may write there.

An array's words (`J=(--plan "$p")`), the words `set -- $x` fills, and a path a script only compares with stay refused: what becomes
of them later is not in the words the guard reads. The same holds for a sandbox: `bwrap`'s folders count as written, also
behind `--ro-bind`. The limit of all these rules: where one word of the text may be several in bash, or may go to a program
the guard does not list, the call stays refused. That is the safe error.

Two harmless shapes stay refused (#1140). Beside a shell, any quoted text counts as code (`bash t.sh | grep -o 'a.*b'`),
because a variable, a file or a descriptor can carry it to that shell. In a script, a relative name counts as a file in the
folder the call stands in, even when the script joins it to another folder. Instead, give the shell a call of its own, but only
when the text is not what it runs, and write a script's file as one absolute path in one string. Rules that let both shapes pass
were tried and broken in review (#1145); `test_guard.py` keeps every way that broke them.

In another language's code (`python3 -c`, `node -e`, a heredoc an interpreter
reads), the commands a process start runs are read as commands, and
code that does more than read is checked against the protected paths its
strings name. The needs-you check runs at every level a shell runs.

A poll is judged by its loop, not by its words. A `while`, `until` or `watch` that reads
the same PR each round is refused; a `for`, `select` or `while read` only when it also
sleeps. The read counts in a function, a subshell, `bash -c`, `eval`, `ssh` or `tmux`,
or behind `timeout` or `xargs`. These pass: a PR that comes from the loop's list, a
count or a line it reads; a read right before `break`; rounds that wait for `gh event
listen`, unless the loop's condition reads the PR; `fleet pr-wait` and `gh pr checks
--watch`, which wait by themselves; and
quoted text. Some harmless loops are refused, since they look the same, such as a retry
of a failed read, or a PR set in an `if` or `case` arm or picked by a command. Not
covered: script files, other languages, a function that calls itself, a program named by
a variable, and polls through `gh api`, `gh pr list`, `gh pr status` or `gh run view`.

`make test-guard` runs generated commands in a sandboxed bash and fails when bash
ran something the guard let through, checks each write's path against the file
bash wrote (`test_paths.py`), checks its reading of sed against the sed installed
(`test_sed.py`: the scripts sed accepts, the `e` and the files written), checks which
loops read one PR again (`test_polls.py`, with a stand-in `gh`), runs the awk, bash and Python it
reads as harmless to see that none of it writes a file or starts a program (`test_readings.py`), and flips
each guard condition in turn to require a red case.

The guard holds the commands agents write to do a job. A command dressed up to
get past it (a word spliced from a file's text or an encoding, a script written
first, a link that renames a program, a shell fed through a redirect chain) is a
different threat, and a text check cannot hold it: #749 moves that boundary to
the operating system. It also leaves config the fleet's scripts do not run from alone:
`~/.claude/settings.json`, the systemd units and the agy and Copilot hook files.

## The agent card (#1011)

A new agent used to learn these rules by being refused. Now each session and each helper gets a
short card before its first command: the forms that pass, for the kinds of refusal that made up at
least 2% of a week's.

| Part | Where |
|---|---|
| The lines, each with commands that must pass and one that must be refused | `fleet/guard/agent_card.py` |
| The card as text, built from it with `--write` | `hooks/klepsydra-agent-card.md` |
| The hook that gives it, at `SessionStart` and `SubagentStart` | `hooks/klepsydra-agent-card.sh`, registered by `fleet install` |

The commands on it are the guard's own ways out, and `test_agent_card.py` judges every example with
the guard. So a rule cannot change while the card still says the old thing. The rules of the phylax
plugin are quoted, not tested here.

`fleet guard stats` says whether it helps, for helpers and for sessions: refusals each, the share
refused, and how often one meets a kind again. A kind many helpers meet once belongs on the card. A kind one helper
meets again and again has an unclear message or a wrong rule.

## Speed

A call that names none of the guard's trigger words (`claude`, `tmux`,
`needs-you`, `install`, a code interpreter, git, a program that deletes, moves,
copies, links or kills, a loop beside `gh` and `pr`, a `$`, glob, backtick or path) and does not stand in the
main checkout leaves in bash alone; any other runs the Python check
(`test_guard.py --latency` measures both).

## Install

The guard's files are root-owned, so a change to them reaches the machine only when a person runs
one line in Windows PowerShell. That run is the yes:

```powershell
$env:WSLENV=''; C:\Windows\System32\wsl.exe -u root -e /usr/local/sbin/fleet-guard-update
```

It ends with `OK: the installed fleet guard is main's, COMMIT (DATE)`. If it fails, the guard in
place is whole and the line can be run again. Sessions pick a change up at their next start.

The first time, a longer line installs that command and the [memory timer](wsl-memory.md).
`bash fleet/root/paste.sh` prints it; it ends with `ALL DONE`. A stop half way, or a WSL timeout, is
answered by pasting it again. Any session can change what prints that first line, so before pasting,
compare it with this one, read on GitHub's own page: only `COMMIT` and `HASH` may differ, and both
`COMMIT`s are [the newest one there](https://github.com/ajbarea/klepsydra/commits/main).

```powershell
$env:WSLENV=''; C:\Windows\System32\wsl.exe -u root -e /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/bash --noprofile --norc -euc 'cd /; umask 022; t=$(mktemp -d); curl -q -fsSL --proto =https --retry 4 --max-time 60 --max-filesize 1000000 -o $t/b https://raw.githubusercontent.com/ajbarea/klepsydra/COMMIT/fleet/root/bootstrap.sh; echo HASH $t/b | sha256sum -c --quiet; /bin/bash --noprofile --norc $t/b COMMIT; rm -r $t'
```

| `fleet-guard-update` | Why |
|---|---|
| takes the four files from GitHub's `main`, at one commit | any session can write the checkout; `main` changes only by a pull request |
| refuses a commit that does not follow the installed one | an older guard cannot come back unseen (`--allow-rollback` says it is meant) |
| refuses links, and files or folders root does not own alone | today's checks, kept |
| builds the new folder beside the old one and swaps them in one step | a run stopped anywhere leaves a whole guard |
| runs nothing it fetched, and never updates the code root runs | otherwise whoever can merge to `main` could become root |

When its own code on `main` has changed, it says so, and so does `fleet doctor`: that needs the
longer line again, which the installed command then prints itself, out of any session's reach. When `main`'s guard is made of other files than it knows, it installs nothing
until then. The line pins `bootstrap.sh` by commit and hash, and that file pins the others.
Clearing `WSLENV` and naming `wsl.exe` by its path keep what a session set on the Windows side out
of the root process.

The check needs git, and Python 3.11 or newer at `/usr/bin/python3`; its bytecode cache halves each
call. `fleet doctor` reads "fleet guard: installed, root-owned, the same as ..." and warns when what is
installed is behind the checkout by a commit that can change a verdict, or ahead of it. `fleet/guard_behind.py`
decides that: it compares the parsed code before and after each commit, without comments, docstrings, the
words of a refusal and the log line. Anything else counts as a change of verdict, and so does a commit it cannot read. The code that
only writes the log counts when it gains a known way to stop the guard, print or set what is not its own (a list of names, so not every way). Behind
by other commits only, the line passes and says how many.

The managed entry runs the guard as `env -i PATH=/usr/bin:/bin /bin/bash
/usr/local/lib/fleet-guard/fleet-guard.sh` in exec form, so no variable a
session sets (`BASH_ENV`, `PATH`) reaches it, with `onFailure: "block"`: a
guard that crashes or times out refuses the call.

### A login whose organization sends settings (#988)

Claude Code uses the first managed source that sets a policy key, and settings an
organization sends come before the local file
([precedence](https://code.claude.com/docs/en/managed-settings.md#precedence-within-the-managed-tier)).
One key from the server is enough to skip this entry. `fleet accounts sync` (hourly, and
when those settings change) then puts the same hook in a second folder's own
`settings.json`, and takes it out when the key goes. It never writes `~/.claude`: there,
add the entry by hand. `fleet doctor` fails while such a folder does not run it.

This is weaker: a session can edit its own settings. Only the organization's admin can close
that, with `managedSourcesBehavior: "merge"` in the settings it sends; in the local file that
key is not read.

To remove it, first take out an entry you added to `~/.claude` by hand (a hook whose script is
gone refuses every call), then: `$env:WSLENV=''; C:\Windows\System32\wsl.exe -u root -e /usr/bin/rm -r /usr/local/lib/fleet-guard /etc/claude-code/managed-settings.d/50-fleet-guard.json`, then `fleet accounts sync`.

## Antigravity and Copilot sessions

The same guard judges the commands a session of the other engines gives to its command tool, the text it sends to
a shell that already runs, and its file writes and edits. No call names that shell's folder, or the program that
reads the text, so a line that may change files is refused until it names its folder by an absolute path: with
`cd DIR &&` at its start, or `git -C DIR` for git. `hooks/klepsydra-guards.sh`, their `PreToolUse` hook, hands each call to
[phylax's adapter](https://ajbarea.github.io/techne/configuration/#other-engines), which puts it in Claude
Code's form, runs phylax's guards with the options saved in Claude Code, and then this guard, by the entry in
the managed settings folder above. Nothing is copied: the policy stays in root's files, and phylax is the one
Claude Code has installed. The registration is in each engine's own user settings, which `fleet install` writes
and `fleet doctor` checks. A refusal reads the same in every engine. When either guard is installed and the
adapter cannot run, the call is refused.

`fleet doctor` has a line `engine guards NAME` for Claude Code and each installed engine. It starts the hook
that engine's own settings name, with a harmless stand-in that must be refused and an `ls` that must pass. No
command in either call is run. A failure says that the engine is unguarded, or that its hook refuses
everything or does not answer, and how to mend it: for Claude Code that is the root update above, for the others
`fleet install --hooks` or what the line names. An all-clear is kept for the day, until a file the hooks are
made of changes (`fleet/engine_guards.py`; its refusals are in the fleet's log as `fleet.guard.tested`, at INFO, so no count of refusals holds them).
The check reads the user's own settings, with their off switches (`enabled` in agy's file, `disableAllHooks` in
Copilot's).

agy was seen refusing a command live (1.6.6, December 2026); text for a running shell is tested on made-up calls
only. Copilot's side is built from
[its reference](https://docs.github.com/en/copilot/reference/hooks-reference) and tested on made-up calls.

## Why allowManagedHooksOnly stays off

`allowManagedHooksOnly: true` would stop every user, project and plugin hook.
The fleet's own hooks live in `~/.claude/settings.json` and phylax is a plugin,
so the flag would switch the fleet's sight off. It adds nothing here: user
settings cannot remove a managed hook, and a user's `disableAllHooks` does not
disable one.
