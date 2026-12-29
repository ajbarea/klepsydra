<!-- budget: 1500 words -->
# Reading only the files that changed (#501)

Measured on 2026-12-29. Before is origin/main ed186cee; after is this branch at 0d812048. The
tables are printed by `tables.py` from `ab.txt` and `appab.txt`. The first round (11-19, before
the merge with today's main) is in this folder's git history.

## The whole app

`appab.ps1` starts each release build in turn on a fresh copy of the live data folder (39 session
files, 24 heartbeats, 93 readings in 4 account folders, 31 reply clips). The copy's phone server
is off, so it never competes with the installed app's port, and its two lists are made-up ones.
Each run has its own `KLEPSYDRA_DIR` and WebView2 folder, and leaves the login entry and the
installed app alone. After 30 s of warm-up the script reads that process's Windows I/O counters
(`Win32_Process`) over 60 s, in three alternating rounds. Nothing writes to the copy during a run,
so these are idle steady-state figures.

| Whole app, 60 s idle (median, range) | Before | After |
|---|---:|---:|
| read operations | 8,394 (8,394 to 8,396) | 44 (44 to 46) |
| other operations | 15,978 | 2,430 |
| bytes read | 2,915,916 (2,915,916 to 2,916,140) | 4,928 (4,928 to 5,152) |
| CPU, ms | 797 (562 to 922) | 359 (266 to 391) |

## Per call

`src-tauri/fleet/examples/readcost.rs` calls each reader once, then reads `GetProcessIoCounters`
around 100 calls, natively on Windows on the same data copy (`ab.sh`, three alternating runs; the
before checkout has `before.patch`, the same example on main's calls). Counts were the same in
every run; times are the median of the run medians, with their range.

| Reader, per call | Before | After |
|---|---|---|
| scan: reads / other ops / bytes | 126 / 385 / 213,282 | 0 / 4 / 0 |
| scan: time | 6.59 ms (6.44 to 6.68) | 0.46 ms (0.46 to 0.54) |
| usage: reads / other ops / bytes | 558 / 775 / 29,064 | 0 / 24 / 0 |
| usage: time | 13.75 ms (11.99 to 14.02) | 0.77 ms (0.73 to 0.95) |
| list paths: reads / other ops / bytes | 12 / 24 / 255 | 0 / 18 / 0 |
| list paths: time | 0.34 ms (0.31 to 0.42) | 0.14 ms (0.12 to 0.15) |
| reports: reads / other ops / bytes | 0 / 20 / 0 | 0 / 30 / 0 |
| reports: time | 0.18 ms (0.17 to 0.21) | 0.25 ms (0.20 to 0.26) |
| reader step: reads / other ops / bytes | 126 / 419 / 213,282 | 0 / 33 / 0 |
| reader step: time | 6.44 ms (6.33 to 7.27) | 0.83 ms (0.80 to 0.86) |
| reader step in a wrap-up: reads / other ops / bytes | 151 / 457 / 216,631 | 0 / 33 / 0 |
| reader step in a wrap-up: time | 7.43 ms (6.98 to 7.71) | 0.92 ms (0.87 to 1.01) |

"List paths" is `queue.json` and `needs.json` as the two list threads ask for them. "Reports" is
the CI view, the jobs' view of it, the fleet's health and what's new. Main already skipped the
reports' reads by write time alone. The full stamp costs them 10 more queries, about 0.07 ms every
5 s, and catches a file replaced under the same write time.

## Every reader, and whether it goes through the memo

| Reader | How often | Through the memo |
|---|---|---|
| Session files and heartbeats (`scan`) | each change, and every 5 s | yes |
| Usage readings: gauge, wall, phone, launcher | every 5 s | yes, one shared reader |
| Wrap-up request and answers | each fleet step | yes, new this round (the request was read twice a step) |
| Reply clips' times | each fleet step | one listing of the folder in place of two queries per session |
| `ci.json` (CI view, jobs) and `fleet-health.json` | every 5 s | yes, new this round (was the write time alone) |
| `whatsnew.json`, `installed.json` | every 5 s | yes, new this round (was the write time alone) |
| Queue and Needs you lists | on the watch's word, and every 5 s | yes, new this round (was time and length) |
| `queue.json`, `needs.json`, the queue path in `prefs.json` | every 5 s, per list | yes, new this round (were read each time) |
| Day logs (`history/`) | every 5 s | no: appended in place, and only the added tail is read |
| Who each session is (`who.rs`) | each fleet step | no: the app's own log, read once at the start |
| `speaking.json` | each fleet step | no: it exists only while a line plays, and is new for each line |
| Transcripts, messages, clips, phone routes | when opened or asked for | no: on demand, and transcripts are appended in place |
| Voices, preferences, launch and wrap-up checks | on a click or at the start | no: a click must act on what the file says now |
| Telemetry ledger, `queue-seen.json` | at the start | no: read once |

## Who writes what is read

Every writer of the files above writes a temp file and renames it: the fleet and wrap-up
hooks, the statusline, `fleet/lib.sh` (`put_session`), `resume-at-reset.sh` (heartbeats),
`accounts.sh`, `doctor.sh`, `ci_watch.py`, `whatsnew.py`, keryx's clips and the app. The
exceptions are the hook's `touch -c` of a session file, which moves only the time, and the two
lists, which editors and agents write in place. A list is therefore asked for its own stamp,
never a listing's, and the folder's watch forces a read. NTFS tests cover a list written in
halves through a handle left open, one appended to while open, and one locked by another
program.

## A rewrite from WSL, read by the Windows build

`wslrewrite.sh` runs the real fleet hook and the real statusline in WSL on a scratch folder under
`/mnt/c`, while `examples/rewritten.rs` runs natively on Windows and looks when told to. Each
second text has the first one's length and is given its write time:

```
ok   nothing changed, files opened since the last look: read none
ok   session, first text: read aaaa
ok   session, length and write time as before: read 733 bytes, written 2026-12-01 12:00:00.000000000 -0500
ok   session, second text at the next look: read bbbb
ok   gauge, first text: read 41
ok   gauge, length and write time as before: read 254 bytes, written 2026-12-01 12:00:00.000000000 -0500
ok   gauge, second text at the next look: read 42
ok   list, first text: read aaaa
ok   list, length and write time as before: read 5 bytes, written 2026-12-01 12:00:00.000000000 -0500
ok   list, second text at the next look: read bbbb
ok   gauge, two writes of one length in one second: read yes
ok   gauge, the first of them, then the second: read 43 44
     list, written in place and still held open: read cccc
ok   list, once its writer closed: read cccc
```

## Not measured here

The installed app on the live fleet, where files are written while it runs: `scripts/perf/io.ps1`
measures it once a build with this change is installed.

## Leads checked and left as they are

`src-tauri/fleet/examples/phonecost.rs` replays the phone feed (release, WSL, 300 calls, median).
These are the 11-19 round's figures, not measured again.

| Lead (first-pass audit) | Measured | How often | Kept as is because |
|---|---:|---|---|
| P6: the feed clones and serialises the 24,330-byte snapshot on each usage poll | 0.22 ms | every 5 s | about 0.004% of one core |
| P7: an audio range request parses the whole snapshot | 0.22 ms | 3 to 5 per clip played | about 1 ms per clip |
| A2: gauge and phone each poll usage | 0.65 ms (the shared reader's pass above) | every 5 s | one reader now serves both; a single poller would save 0.65 ms per 5 s |

## Mutations

`mutate.py` (Linux) changes the shared logic and each reader's use of it, on copies of the
checkout: 28 of 29 killed. The other drops the Unix inode from the stamp, which tells two files
apart only when one replaces the other within a single tick of the clock, so a run may kill it or
not. `winmutate.sh` (native NTFS) changes the Windows listing and stamps: 8 of 8 killed.
