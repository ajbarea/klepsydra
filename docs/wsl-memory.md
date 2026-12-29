# WSL memory: keep Windows programs starting

<!-- budget: 900 words -->

On a busy WSL 2 machine, Windows programs can stop starting from Linux, and new WSL sessions can
time out, while gigabytes of memory are free. A small root timer, `wsl-defrag`, prevents that. It
needs nothing else from klepsydra.

## What goes wrong

| You see | The cause |
|---|---|
| `UtilAcceptVsock: accept4 failed 110` for every `.exe` | Each link between Windows and WSL needs one free 512 KiB block of memory in one piece |
| `Wsl/Service/WSAETIMEDOUT` when a new WSL session opens | Free memory is there, but only in smaller pieces |

`sudo dmesg | grep 'order:7'` shows the kernel's own report: a page allocation failure in
`vmbus_alloc_ring`.

## Install

In a clone of this repository, print the line, compare it with
[the one on GitHub](https://github.com/ajbarea/klepsydra/blob/main/docs/fleet-guard.md#install) (yours
also has `--memory-only` after the last `COMMIT`), and paste it into Windows PowerShell:

```bash
bash fleet/root/paste.sh --memory-only
```

It ends with `OK: the memory timer is running`. If it stops half way, or WSL times out, paste the
same line again: it ends the same way. Without `--memory-only` it also installs the
[fleet guard](fleet-guard.md#install) and ends with `ALL DONE`. It needs systemd (`systemd=true`
under `[boot]` in `/etc/wsl.conf`).

## What the timer does

Every 10 seconds it counts how many blocks of 512 KiB the free memory has room for. Reading them takes about 4 to 15 ms.

| Free blocks | What it does |
|---|---|
| 48 or more | Nothing |
| Fewer than 48 | Asks the kernel to compact memory: small free pieces are joined |
| Fewer than 8 even then | Also drops the clean file cache and the file names cached with it, which gives compaction room, and compacts again |

A cache drop loses no data, but files are read from disk again. So it waits 2 minutes before the
next one, or 10 when the last did not help. After any pass it rests nine times as long as the pass
took. A pass that is stopped or refused is an error, and the next one waits 10 minutes.

Each pass that acted leaves one line with the counts before and after:

```bash
journalctl -u wsl-defrag
```

To remove it, as root: `systemctl disable --now wsl-defrag.timer`, then delete
`/usr/local/sbin/wsl-defrag` and `/etc/systemd/system/wsl-defrag.*`.

## Where the numbers come from

Measured on one 10 GB WSL machine that runs several coding agents, 2026-12-14 to 12-24.

| Measured | Result | So |
|---|---|---|
| Blocks free at 384 failed links, beside the kernel's own reserve | None in 378, at most 14 in the rest | The count to watch; the reserve is subtracted, since these requests may not use it |
| Links one Windows program opens | About 5 | 48 blocks are nine program starts; 8 are fewer than two |
| How fast blocks run out, read each second for 75 minutes | 42 times, 34 or more of them already under 48 ten seconds before | A look every 10 seconds, not every few minutes |
| Cache drop and compaction by hand, 28 times | Usually from 0 to hundreds within 30 seconds; back to 0 after one minute to half an hour | It has to repeat by itself |

The test suite replays 2026-10-31, when WSL had to be restarted, and all 384 failures. The other
readings are not kept in the repository.

<details><summary>Beside WSL's own setting, and what was left out</summary>

**`autoMemoryReclaim`** ([.wslconfig](https://learn.microsoft.com/en-us/windows/wsl/wsl-config),
default `dropCache`) gives cached memory back to Windows. Its thread logs as `MemoryReclaim`: on an
idle day here it dropped the cache every few minutes, and in the ten busy days above not once. So it does not help
when links fail. Keep both.

**Compaction first, cache second.** The kernel's page says of `drop_caches` that it "can cause
performance problems", and of `compact_memory` that all zones are compacted "such that free memory
is available in contiguous blocks where possible"
([vm sysctls](https://docs.kernel.org/admin-guide/sysctl/vm.html)).

**`vm.min_free_kbytes` stays as it is.** Raising it may help, but no measurement here shows it, and
the same page warns that setting it too high "will OOM your machine instantly".
`vm.compaction_proactiveness` was already 50 (default 20) through every failure above.

**The count has a cheap first step.** `/proc/buddyinfo` is read on each look. The reserve is only in
`/proc/pagetypeinfo`, which walks the kernel's free lists, so that is read only when it could change
the answer: the kernel stops it at a hundredth of each memory zone
([source](https://github.com/torvalds/linux/blob/v6.18/mm/page_alloc.c#L3361)), 204 blocks on this
machine. The largest seen was 28.

**Root runs only root's files.** The script and its units are root-owned and take no option or
variable. A change to them reaches a machine only through a new paste
([why](fleet-guard.md#install)).

</details>
