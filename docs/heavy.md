<!-- budget: 650 words -->
# The heavy pool

Heavy commands (test suites, builds, browser runs, measurements, shellcheck
over the tree) run through `fleet heavy <command>`, or a klepsydra `make`
target that calls `fleet/heavy.sh` itself. The pool lets two or more of them
run at once when memory allows, and makes the rest wait in arrival order.

## Slots

Slot 1 is `/tmp/fleet-heavy.lock`, the file a bare `flock -o` takes, so older
scripts and other repos' Makefiles still count as a run. Slots 2 to N are
`/tmp/fleet-heavy.lock.2` and up. N is the tightest memory cap over the caller
(MemTotal and every enclosing cgroup's `memory.max`) divided by
`FLEET_HEAVY_SLOT_MIB`, at most half the CPUs it may use and at most
`FLEET_HEAVY_SLOTS`, at least 1. A caller with a smaller N still counts a slot
past it as busy when another caller holds it. `fleet doctor` shows the size.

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

A target's estimate is the highest peak of its last five runs in the log, or
`FLEET_HEAVY_DEFAULT_MIB` for a target never seen. A bare flock checks no
memory, so a run that leaves less room than one more `FLEET_HEAVY_DEFAULT_MIB`
also keeps slot 1 until it ends, and a run that does not fit even alone still
starts but keeps every slot it took.

## The line

Waiters hold tickets in `/tmp/fleet-heavy.lock.d` and start in the order they
came. A ticket is live while its heartbeat, rewritten every poll, is fresh, so
a waiter killed outright loses its place within 30 seconds, even if its pid is
reused. Only the
first in line takes slots. While it waits for memory it keeps each slot that
frees, so no later heavy.sh run overtakes it; on slot 1 it waits in the
kernel's queue beside bare flocks. It says what it waits for (a slot, memory,
pressure, or its place in line) and says again when the reason changes.

## The log

Each run appends one tab-separated line to
`~/.local/state/fleet-orchestrator/heavy-runs.tsv` (`FLEET_HEAVY_LOG`): end
time, slot, seconds waited, seconds run, peak MiB, exit code, what it waited
for, and the target (`repo: command`); the peak is `-` when no sample was
taken, and such a run teaches the estimate nothing. Peak memory is the PSS (anon plus shmem)
summed over the run's process group and every process descended from it,
sampled every `FLEET_HEAVY_SAMPLE_S` seconds; a daemon that detaches (a tmux
server) escapes the measure. Past 2000 lines the log moves to `heavy-runs.tsv.1`
(the older `.1` is dropped), decided under a lock on the log; the estimate reads both. The wall reads the same runs from JSON lines in
`$KLEPSYDRA_DIR/history/YYYY-MM-DD.jsonl` (#656): `queued` when a run must wait,
`ran` when it ends, `left` when a waiter is stopped in line.

## What it keeps from the single lock

- It refuses at once to wait on a slot one of its callers holds.
- The slot stays with heavy.sh, never with the command, so nothing the command
  leaves running keeps it.
- At `FLEET_HEAVY_TIMEOUT` (3600 s) every process in the run's group gets TERM,
  then KILL after `FLEET_HEAVY_KILL_S`. Ctrl-C or a stopped tool call reaches
  the group as TERM, and if heavy.sh itself is killed, the parent-death signal
  stops the run.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `FLEET_HEAVY_SLOTS` | 4 | most slots |
| `FLEET_HEAVY_SLOT_MIB` | 2048 | memory cap per slot, for sizing |
| `FLEET_HEAVY_DEFAULT_MIB` | 1536 | estimate of an unknown target or a bare flock |
| `FLEET_HEAVY_MARGIN_PCT` | 10 | memory left free under each cap |
| `FLEET_HEAVY_MEM_PSI`, `FLEET_HEAVY_CPU_PSI` | 10, 80 | pressure thresholds, 0 to switch off |
| `FLEET_HEAVY_TIMEOUT`, `FLEET_HEAVY_KILL_S` | 3600, 30 | seconds a run may take, then seconds from TERM to KILL |
| `FLEET_HEAVY_POLL_S`, `FLEET_HEAVY_SAMPLE_S` | 2, 2 | seconds between admission tries, and between memory samples |
| `FLEET_HEAVY_CPUS` | | the CPUs to size from, in place of the affinity mask |
| `FLEET_HEAVY_PROBE=1` | | print the sizing and exit |
