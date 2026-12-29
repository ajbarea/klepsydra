<!-- budget: 800 words -->
# The heavy pool

Heavy commands (test suites, builds, browser runs, measurements, shellcheck
over the tree) run through `fleet heavy <command>`, or a klepsydra `make`
target that calls `fleet/heavy.sh` itself. The pool lets two or more of them
run at once when memory allows, and makes the rest wait, the agents in turns.

## Slots

Slot 1 is `/tmp/fleet-heavy.lock`, the file a bare `flock -o` takes, so older
scripts and other repos' Makefiles still count as a run. Slots 2 to N are
`/tmp/fleet-heavy.lock.2` and up. N is the tightest memory cap over the caller
(MemTotal and every enclosing cgroup's `memory.max`) divided by
`FLEET_HEAVY_SLOT_MIB` (a cap up to a twentieth of a slot short of one more still
gets it), at most half the CPUs it may use and at most `FLEET_HEAVY_SLOTS`, at
least 1. A caller with a smaller N still counts a slot
past it as busy when another caller holds it. `fleet doctor` shows the size, and warns
when a worker and the orchestrator count different numbers.

## Admission

A run alone in the pool always starts. Beside other runs it starts only when
the room left covers its estimate. The room is the least of MemAvailable and,
for each capped cgroup, the cap less its kept memory (anon, shmem and kernel;
page cache is reclaimed first), each less `FLEET_HEAVY_MARGIN_PCT` of its total.
From that comes what the runs already in the pool may still take: their
estimate past their current use, or `FLEET_HEAVY_DEFAULT_MIB` for a bare flock,
whose size nobody knows. Slot 1 counts at least `FLEET_HEAVY_DEFAULT_MIB`
whatever holds it, since a bare flock may take it next. Memory or CPU pressure (PSI `some avg10`) past its
threshold also waits.

A target's estimate is the highest peak of its last five clean runs in the
log (exit 0, at least two memory samples), or `FLEET_HEAVY_DEFAULT_MIB` for a
target with none. A failed, stopped or unsampled run among the target's last
five may raise the estimate, never lower it. Sampling every 2 s misses a spike
shorter than that. A bare flock checks no
memory, so a run that leaves less room than one more `FLEET_HEAVY_DEFAULT_MIB`
also keeps slot 1 until it ends, and a run that does not fit even alone still
starts but keeps every slot it took.

A caller's `FLEET_HEAVY_MIN_MIB` raises the estimate to at least its need,
never lowers it, so an unlearned target is not admitted under it.
`FLEET_HEAVY_TRY=1` makes one try: a run that cannot start now exits 75 unrun
and appends why to `FLEET_HEAVY_TRY_FILE` if set, so 75 is a refusal only when
that file has content. A malformed value of either exits 2; heavy.sh unsets all
three before COMMAND. `make shellcheck`'s runner takes a slot per file class
this way: the full check as a try at its need, else the check without dataflow
at its floor.

## The line

Waiters hold tickets in `/tmp/fleet-heavy.lock.d`, and agents (Claude Code
sessions) take turns. First goes the agent with the fewest runs in the pool,
then the one that has waited longest: since its ticket came, or since its agent
last had a slot when that is later. So an agent alone gets every slot, and one
with ten tickets holds up no other. One that keeps a slot while it waits for
room keeps its turn. Give each job its own `fleet heavy`: a script of ten keeps
its slot for all ten. "In line behind N" is an estimate of the turns before this
one, as if no one else came and the runs ended in the order they started: exact
with one slot, now and then one off with more. Each waiter
rewrites its ticket's expiry every poll (five of its own polls, at least 30 s
ahead), so a waiter killed outright loses its place at
once when its pid is gone, and at its expiry when the pid was reused. Only the
first in line takes slots. It waits for slot 1 outside the door
(`/tmp/fleet-heavy.lock.door`) and holds the door only for one admission try,
which never blocks. A first in line stopped (Ctrl-Z) between tries blocks no
one's admission and keeps only the slots it took; one stopped during a try
(milliseconds) still holds the door. `fleet doctor` warns on a stopped holder
of any pool file. A waiter whose ticket folder was removed makes it again;
when it cannot, it goes on with no line, trying each poll and keeping no
slot between tries. A first in line waiting for memory keeps each slot that
frees, so no later heavy.sh run overtakes it; on slot 1 it waits in the
kernel's queue beside bare flocks. It says what it waits for (a slot, memory,
pressure, or its place in line) and says again when the reason changes. A wait
for memory is also said again every `FLEET_HEAVY_SAY_S`, or after a tenth of that
once the room moved 256 MiB.

## The log

Each run appends one tab-separated line to
`~/.local/state/fleet-orchestrator/heavy-runs.tsv` (`FLEET_HEAVY_LOG`): end
time, slot, seconds waited, seconds run, peak MiB, samples taken, exit code,
what it waited for, and the target (`repo: command`, arguments quoted); the
peak is `-` when no sample was taken, and such a run teaches the estimate
nothing. Peak memory is the resident memory (anon plus shmem, from `/proc/PID/status`)
summed over the run's process group and every process descended from it,
sampled every `FLEET_HEAVY_SAMPLE_S` seconds. Memory that processes share counts once
for each of them, so a browser run reads about a quarter high, and a job whose processes
were all forked from one large parent several times too high; the exact reading (PSS, from
`smaps_rollup`) holds a process's memory while it is read, and a job killed at the memory
cap in that moment could take an agent with it (#471). A daemon that detaches (a tmux
server) escapes the measure. Past 2000 lines the log moves to `heavy-runs.tsv.1`
(the older `.1` is dropped), decided under a lock on the log; the estimate reads both. The wall reads the same runs from JSON lines in
`$KLEPSYDRA_DIR/history/YYYY-MM-DD.jsonl` (#656): `queued` when a run must wait,
`took` when it has its slot (`line`: when it waited its turn, behind how many
as counted then and why, the first six times), `ran` when it ends, `left` when a waiter is stopped
in line. `took` names the slots it keeps, the pool's size as it saw it and
`until`, when its time limit ends it, so the wall counts a run in progress and
lets go of one that was killed without a `ran` (#974), at that time or when the
next run takes its slot. A limit that is no whole number of seconds, or 0, gives
no `until`: such a run counts until its `ran` or the slot's next taker. A
`queued` line with `"next":"took"` and a `ran` with `slots` come from a script
that writes `took`; while the last 24 hours hold one without, the wall does not
claim to know every run. A bare flock writes nothing, so with no run in
the log the wall says "No run logged", never that the lock is free.

## What it prints

On stderr: `heavy.sh: running this usually takes 14 min, at longest 47 min (runs
on record: 13), after any wait for a slot` before anything else, when its longest
run was a minute or more (the last 20 on record; one the pool's own limit ended
is left out, as its length is not known); `heavy.sh: waiting for LOCK: REASON`
when it must wait, then
`heavy.sh: still waiting: REASON` when the reason or its numbers change; `heavy.sh: running
in slot K of N after W s` after any wait in line; `heavy.sh: running alone in
slot K of N after W s: ...` whenever it runs exclusive, waited or not;
`heavy.sh: not run (FLEET_HEAVY_TRY=1): REASON` when a try is refused (exit 75).
Other `heavy.sh:` lines are refusals or errors (exit 2). techne's `quality/run.py` reads these lines.

## A timeout around it

`timeout N fleet heavy COMMAND` counts the wait for a slot too, so it can end a
run just before it finishes. The [fleet guard](fleet-guard.md) refuses one
shorter than the command's longest run plus its usual wait, and names
`FLEET_HEAVY_TIMEOUT=SECONDS fleet heavy COMMAND`, which counts only the run
(#953). It also refuses a whole test suite run outside the pool (#940).

## What it keeps from the single lock

- It refuses at once to wait on a slot one of its callers holds.
- bash parses the whole script before it runs, so a run in progress is not
  changed by an edit to `fleet/heavy.sh`.
- The slot stays with heavy.sh, never with the command, so nothing the command
  leaves running keeps it.
- At `FLEET_HEAVY_TIMEOUT` (3600 s) every process in the run's group gets TERM,
  then KILL after `FLEET_HEAVY_KILL_S`. Ctrl-C or a stopped tool call reaches
  the group as TERM, and if heavy.sh itself is killed, the parent-death signal
  stops the run.
- The command has no terminal of its own, so changing the terminal's modes cannot
  freeze the run. An input that is a terminal is empty for it, `PAGER` and
  `GIT_PAGER` are `cat` when its output is one, and a prompt at `/dev/tty` is an error.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `FLEET_HEAVY_SLOTS` | 4 | most slots |
| `FLEET_HEAVY_SLOT_MIB` | 2048 | memory cap per slot, for sizing |
| `FLEET_HEAVY_DEFAULT_MIB` | 1024 | estimate of an unknown target or a bare flock (95% of 1,837 logged runs peaked under 964 MiB) |
| `FLEET_HEAVY_MARGIN_PCT` | 10 | memory left free under each cap |
| `FLEET_HEAVY_MEM_PSI`, `FLEET_HEAVY_CPU_PSI` | 10, 80 | pressure thresholds, 0 to switch off |
| `FLEET_HEAVY_TIMEOUT`, `FLEET_HEAVY_KILL_S` | 3600, 30 | seconds a run may take, then seconds from TERM to KILL |
| `FLEET_HEAVY_POLL_S`, `FLEET_HEAVY_SAMPLE_S` | 2, 2 | seconds between admission tries, and between memory samples |
| `FLEET_HEAVY_SAY_S` | 300 | seconds until a wait for memory is said again |
| `FLEET_HEAVY_CPUS` | | the CPUs to size from, in place of the affinity mask |
| `FLEET_HEAVY_PROBE=1` | | print the sizing and exit |
| `FLEET_HEAVY_MIN_MIB` | | floor of the estimate, never lowering it |
| `FLEET_HEAVY_TRY`, `FLEET_HEAVY_TRY_FILE` | 0, | 1: start now or exit 75 unrun; where a refusal appends why |
