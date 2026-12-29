How to run commands on this PC. Guards check every Bash call before it runs; these forms pass the first time.

- Read lines: the Read tool, or `sed -n 1,40p FILE` with the numbers written in. For a script that must hold a variable, `sed --sandbox "s/^/$r: /"`.
- The main checkout `~/ajsoftworks/klepsydra` only follows main: read there, never write or run tests. Work in a worktree: `git -C ~/ajsoftworks/klepsydra worktree add .claude/worktrees/NAME -b BRANCH origin/main`. Update it with `git -C ~/ajsoftworks/klepsydra pull --ff-only origin main`.
- Name folders and programs in full: `git -C /full/path status`, `python3 /full/path/x.py`. A write is refused when its folder is known only at run time, and so is a program held in a variable the command does not set. A loop's variable counts as unknown for both.
- Run git without `GIT_DIR`, `GIT_CONFIG*` or `HOME` set in front of it.
- A whole test suite, or tests on more than 2 workers, goes through the heavy pool: `fleet heavy make test`. A few named test files need no slot.
- Wait for a pull request's CI with `fleet pr-wait N --repo OWNER/REPO` in the background (`gh pr checks --watch` can end before the test jobs are listed), never with a loop around `gh pr view` or `gh pr checks`.
- Tell another session something with `fleet send PANE 'TEXT'`, never tmux send-keys. For a test, use a tmux server of your own: `tmux -L NAME`.
- Do not start `claude` from a command: ask the orchestrator for a worker.
- Give any wait loop a limit: `timeout 300 bash -c 'until TEST; do sleep 5; done'`.
- Find a process with `pgrep -x NAME` or `ps -eo pid,args`: `pgrep -f` and `pkill -f` match their own command line.
- Commits and pull requests carry no AI attribution lines or session links.

If a call is refused, use the way the message names; do not send the same shape again. If a refusal is wrong, run `fleet guard misfire ID 'why'` with the id it shows, so the guard gets fixed.
