"""Tests of the root helpers (#830, #236): python3 -I fleet/root/test_root.py [-v] [NAME..].

Nothing here runs as root. Each test gives a helper a scratch root folder that this user owns, and
stand-ins for systemctl, the download and /proc; fleet-guard-update talks to a git repository on
disk. ci-root.sh is the run as root, on GitHub's runner alone.
--write puts the hashes of the files bootstrap.sh installs into it. --mutate breaks each guard in
turn, in a copy, and fails when its test stays green.
"""

import concurrent.futures
import contextlib
import gzip
import hashlib
import http.server
import json
import marshal
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ROOT_HELPERS_DIR") or REPO / "fleet/root")  # --mutate's broken copy
GUARD = REPO / "fleet" / "guard"
FIXTURES = REPO / "fleet" / "fixtures"
FETCHED = ("wsl-defrag", "wsl-defrag.service", "wsl-defrag.timer", "fleet-guard-update", "update-line.txt")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
NOBODY = 65534


def sums():
    return "".join(f"{hashlib.sha256((HERE / n).read_bytes()).hexdigest()}  {n}\n" for n in FETCHED)


def write_sums():
    p = HERE / "bootstrap.sh"
    new, n = re.subn(r'SUMS="\\\n[^"]*"', lambda _: f'SUMS="\\\n{sums()}"', p.read_text())
    assert n == 1, "bootstrap.sh has no SUMS"
    p.write_text(new)


def tree(root):
    """Each path under ROOT: its kind and mode, and a file's bytes."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        s = p.lstat()
        out[str(p.relative_to(root))] = (oct(s.st_mode), p.read_bytes() if p.is_file() and not p.is_symlink() else None)
    return out


@contextlib.contextmanager
def answering(status, body=b""):
    """The address of a web server that gives every request this answer."""
    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            with contextlib.suppress(OSError):  # curl may leave first
                self.wfile.write(body)

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


@contextlib.contextmanager
def git_server(repo, served):
    """The address of a git web server for REPO that answers SERVED posts, then gives 503 to each."""
    left = iter(range(served))

    class Git(http.server.BaseHTTPRequestHandler):
        def pack(self, kind, *args, data=b""):
            env = {**ENV, "HOME": str(repo), "GIT_PROTOCOL": self.headers.get("Git-Protocol", "")}
            out = subprocess.run(["git", "upload-pack", "--stateless-rpc", *args, str(repo)], input=data, capture_output=True, env=env).stdout
            self.send_response(200)
            self.send_header("Content-Type", f"application/x-git-upload-pack-{kind}")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            self.pack("advertisement", "--http-backend-info-refs")

        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if next(left, None) is None:
                self.send_error(503)
            else:
                self.pack("result", data=gzip.decompress(data) if self.headers.get("Content-Encoding") == "gzip" else data)

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Git) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/x"
        finally:
            server.shutdown()


# The download's real command, but for plain http and without its waits between tries.
PLAIN_CURL = '/usr/bin/curl() { local a=("${@/#=https/=http}"); a=("${a[@]/#4/0}"); command curl "${a[@]}"; }'


class Scratch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="root-helpers.")
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.root = self.tmp / "root"
        for f in ("run/systemd/system", "usr/local/sbin", "usr/local/lib", "etc/systemd/system"):
            (self.root / f).mkdir(parents=True, mode=0o755)
        for p in (self.root, *self.root.rglob("*")):
            p.chmod(0o755)

    def bash(self, code, *args, **kw):
        return subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", code, "test", *map(str, args)],
                              capture_output=True, text=True, env={**ENV, "TMPDIR": str(self.tmp)}, timeout=60, **kw)


class Defrag(Scratch):
    """wsl-defrag: when it acts, and what it writes."""

    def proc(self, dma32=0, normal=0, reserve=0, up="1000.00"):
        """A stand-in /proc whose zones hold this much free: DMA32 in blocks of 512 KiB, Normal in blocks of 1 MiB."""
        p = self.tmp / "proc"
        (p / "sys/vm").mkdir(parents=True, exist_ok=True)
        (p / "uptime").write_text(f"{up} 5.00\n")
        small = " 9999" * 7
        (p / "buddyinfo").write_text(f"Node 0, zone    DMA32{small} {dma32} 0 0 0 \nNode 0, zone   Normal{small} 0 {normal} 0 0 \n")
        # Zones of this PC's size: the kernel may hold back up to 80 and 124 blocks of them.
        (p / "zoneinfo").write_text("Node 0, zone    DMA32\n  pages free     9\n        managed  989352\nNode 0, zone   Normal\n"
                                    "        managed  1557361\nNode 0, zone  Movable\n        managed  0\n")
        big = " >100000" + " 9" * 6
        (p / "pagetypeinfo").write_text(
            "Page block order: 9\nPages per block:  512\n\n"
            "Free pages count per migrate type at order       0      1      2      3      4      5      6      7      8      9     10 \n"
            f"Node    0, zone    DMA32, type      Movable{big} {dma32 - reserve} 0 0 0 \n"
            f"Node    0, zone    DMA32, type   HighAtomic{' 0' * 7} {reserve} 0 0 0 \n"
            f"Node    0, zone   Normal, type      Movable{big} 0 {normal} 0 0 \n\n"
            "Number of blocks type     Unmovable      Movable  Reclaimable   HighAtomic      Isolate \n"
            "Node 0, zone    DMA32          100         1000           50            7            0 \n")
        for f in ("compact_memory", "drop_caches"):
            (p / "sys/vm" / f).write_text("")
        (self.tmp / "state").mkdir(exist_ok=True)
        return p

    def one_pass(self, after=None, script="", **zones):
        """One pass; AFTER maps compact and drop to the free blocks each leaves."""
        p = self.proc(**zones)
        steps = ""
        for step, n in (after or {}).items():
            steps += (f'\neval "real_$(declare -f {step})"; {step}() {{ real_{step} || return; echo {step} >>"$PROC/did"; '
                      f'sed -i "s/^\\(Node 0, zone *DMA32\\( 9999\\)\\{{7\\}}\\) [0-9]*/\\1 {n}/" "$PROC/buddyinfo"; }}')
        r = self.bash(f'source "$1"; PROC=$2 STATE=$3{steps}\n{script}\nmain', HERE / "wsl-defrag", p, self.tmp / "state")
        did = (p / "did").read_text().split() if (p / "did").exists() else []
        (p / "did").unlink(missing_ok=True)
        return r, did, {f: (p / "sys/vm" / f).read_text().strip() for f in ("compact_memory", "drop_caches")}

    def test_enough_blocks_touches_nothing(self):
        r, did, wrote = self.one_pass(dma32=20, normal=116, after={"compact": 99}, script="reserved() { exit 9; }")
        self.assertEqual((r.returncode, r.stdout, r.stderr, did), (0, "", "", []))
        self.assertEqual(wrote, {"compact_memory": "", "drop_caches": ""})

    def test_few_blocks_compacts_and_keeps_the_cache(self):
        r, did, wrote = self.one_pass(dma32=10, normal=10, after={"compact": 200, "drop": 1})
        self.assertEqual((r.returncode, did), (0, ["compact"]), r.stderr)
        self.assertEqual(wrote, {"compact_memory": "1", "drop_caches": ""})
        self.assertRegex(r.stdout, r"^<5>free 512 KiB blocks: 30 before, 220 after compaction \(\d+0 ms\)\n$")

    def test_a_compaction_that_helps_a_little_keeps_the_cache(self):
        _, did, _ = self.one_pass(dma32=1, after={"compact": 8, "drop": 500})
        self.assertEqual(did, ["compact"])

    def test_the_cache_goes_only_when_compaction_was_not_enough(self):
        r, did, wrote = self.one_pass(dma32=1, after={"compact": 7, "drop": 500})
        self.assertEqual(did, ["compact", "drop", "compact"])
        self.assertEqual(wrote, {"compact_memory": "1", "drop_caches": "3"})
        self.assertIn("1 before, 7 after compaction, ", r.stdout)

    def test_the_reserve_is_not_free(self):
        # 40 listed, 30 of them reserved: 10 usable. Without the reserve read, 40 would look enough.
        # And 251 listed, 204 reserved, the most this machine's zones allow: 47 usable.
        for listed, held, free in ((40, 30, 10), (251, 204, 47)):
            r, did, _ = self.one_pass(dma32=listed, reserve=held, after={"compact": 300})
            self.assertEqual(did, ["compact"], r.stderr)
            self.assertIn(f"{free} before", r.stdout)

    def test_a_pass_stopped_half_way_does_not_drop_again_at_once(self):
        r, did, _ = self.one_pass(dma32=1, after={"compact": 2, "drop": 2}, script='eval "was_$(declare -f drop)"; drop() { was_drop; kill -9 $$; }')
        self.assertEqual((r.returncode, did), (-9, ["compact", "drop"]))
        for up, want, rc in ((1010, [], 1), (1590, [], 1), (1610, ["compact", "drop", "compact"], 0), (1620, ["compact"], 0)):
            r, did, _ = self.one_pass(dma32=1, up=f"{up}.00", after={"compact": 2, "drop": 2})
            self.assertEqual((did, r.returncode), (want, rc), up)

    def test_what_it_cannot_do_is_an_error_each_time(self):
        lost = 'eval "was_$(declare -f compact)"; compact() { was_compact; rm "$PROC/buddyinfo"; }'
        for script in ("STATE=/nonexistent", "compact() { return 1; }", "drop() { return 1; }", lost):
            with self.subTest(script=script):
                shutil.rmtree(self.tmp / "state", ignore_errors=True)
                for up in range(1000, 1700, 50):  # until it works again, every look fails, resting or not
                    r, did, _ = self.one_pass(dma32=1, up=f"{up}.00", after={"compact": 2, "drop": 2}, script=script)
                    self.assertEqual(r.returncode, 1, r.stdout)
                    self.assertNotIn("drop", did)
                    if up in (1000, 1600):
                        self.assertIn("<3>", r.stdout)
                if script[0] != "S":
                    self.assertEqual([self.one_pass(dma32=1, up=f"{up}.00", after={"compact": 200})[0].returncode for up in (2190, 2210, 2211)], [1, 0, 0])

    def test_no_program_of_a_users_is_run(self):
        planted = self.tmp / "bin"
        planted.mkdir()
        for n in ("timeout", "sync", "cat"):
            (planted / n).write_text(f"#!/bin/bash\ntouch {shlex.quote(str(self.tmp / 'planted'))}\n")
            (planted / n).chmod(0o755)
        p = self.proc(dma32=1)
        r = subprocess.run(["/bin/bash", "-c", 'source "$1"; PROC=$2 STATE=$3; main', "test", str(HERE / "wsl-defrag"), str(p), str(self.tmp / "state")],
                           env={"PATH": f"{planted}:/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, (p / "sys/vm/drop_caches").read_text()), (0, "3\n"), r.stdout + r.stderr)
        self.assertFalse((self.tmp / "planted").exists())

    def test_a_larger_block_is_room_for_more(self):
        # 1, 1, 1 and 7 blocks of 512 KiB, 1, 2 and 4 MiB: 1 + 2 + 4 + 56 of them, less a reserved 4 MiB one.
        fill = 'sed -i "s/^\\(Node 0, zone *DMA32.*\\) 0 0 0 0 $/\\1 1 1 1 7 /" "$PROC/buddyinfo"; sed -i "s/HighAtomic.*/HighAtomic 0 0 0 0 0 0 0 0 0 0 1/" "$PROC/pagetypeinfo"; '
        r = self.bash(f'source "$1"; PROC=$2; {fill} listed; reserved; usable; echo "$LISTED $HELD $FREE"', HERE / "wsl-defrag", self.proc())
        self.assertEqual(r.stdout, "63 8 55\n", r.stderr)

    def test_every_failed_channel_would_have_been_acted_on(self):
        rows = [tuple(map(int, ln.split("\t"))) for ln in (FIXTURES / "wsl-failed-channels.tsv").read_text().splitlines() if ln[0] != "#"]
        self.assertEqual(sum(n for n, _, _ in rows), 384)
        for n, listed, held in rows:
            with self.subTest(listed=listed, held=held, failures=n):
                _, did, _ = self.one_pass(dma32=listed, reserve=held, after={"compact": 200})
                self.assertEqual(did, ["compact"])

    REPLAY = """
source "$1"; STATE=$2
usable() { FREE=$HAVE; }
now() { NOW=$((T * 100)); }
compact() { echo "$T $HAVE" >&3; }
drop() { :; }
exec 3>&1 >/dev/null
while IFS=$'\\t' read -r T dma normal; do
  HAVE=$((dma + normal)) # nothing the pass does changes what the day recorded: the worst case
  main
done
"""

    def test_replay_of_10_31(self):
        # The readings are blocks, not room: the least there was. The day's fault: the last large blocks went at about 12:45 and WSL was restarted at 13:51.
        read = [tuple(map(int, ln.split("\t"))) for ln in (FIXTURES / "wsl-blocks-2026-10-31.tsv").read_text().splitlines() if ln[0] != "#"]
        rows, at = [], 0  # the timer's passes, each seeing the last reading before it
        for t in range(read[0][0], read[-1][0], 10):
            while at + 1 < len(read) and read[at + 1][0] <= t:
                at += 1
            rows.append((t, *read[at][1:]))
        r = self.bash(self.REPLAY, HERE / "wsl-defrag", self.tmp, input="".join("%d\t%d\t%d\n" % row for row in rows))
        self.assertEqual(r.returncode, 0, r.stderr)
        acted = [tuple(map(int, ln.split())) for ln in r.stdout.splitlines()]
        times = {t for t, _ in acted}
        fault = [t for t, d, n in rows if 13 * 3600 + 60 <= t < 13 * 3600 + 51 * 60]
        self.assertEqual(len(fault), 300)
        self.assertEqual([t for t in fault if t not in times], [], "a low reading in the fault went without a pass")
        self.assertEqual([t for t, d, n in rows if d + n >= 48 and t in times], [], "it acted with enough free")

    def test_a_drop_is_not_repeated_at_once(self):
        # A drop that helped: not again for 120 s. One that did not: not for 600 s.
        for left, soon, later in ((500, 1100, 1150), (2, 1590, 1650)):
            with self.subTest(left=left):
                shutil.rmtree(self.tmp / "state", ignore_errors=True)
                quick = "DUTY=0"
                _, did, _ = self.one_pass(dma32=1, after={"compact": 2, "drop": left}, script=quick + "\ncompact() { :; }")
                self.assertEqual(did, ["drop"])
                for up, want in ((soon, []), (later, ["drop"])):
                    _, did, _ = self.one_pass(dma32=1, up=f"{up}.00", after={"compact": 2, "drop": left}, script=quick + "\ncompact() { :; }")
                    self.assertEqual(did, want, f"at {up} s")

    def test_it_rests_after_a_long_pass(self):
        # A pass that took 5 s rests 45: never more than a tenth of a core.
        slow = 'compact() { echo "1005.00 1" >"$PROC/uptime"; echo compact >>"$PROC/did"; }'
        _, did, _ = self.one_pass(dma32=20, script=slow)
        self.assertEqual(did, ["compact"])
        for up, want in (("1049.00", []), ("1051.00", ["compact"])):
            _, did, _ = self.one_pass(dma32=20, up=up, after={"compact": 200})
            self.assertEqual(did, want, up)

    def test_a_damaged_state_file_does_not_stop_it(self):
        for text in ("", "x y\n", "99999999999\n", "99999999999 0\n", "99999999999 0 7\n", "$(touch /nope) 1\n"):
            with self.subTest(text=text):
                self.proc()
                (self.tmp / "state/last").write_text(text)
                r, did, _ = self.one_pass(dma32=1, after={"compact": 200})
                self.assertEqual((r.returncode, did), (0, ["compact"]), r.stderr)

    def test_what_it_cannot_read_is_an_error_not_zero(self):
        for gone in ("buddyinfo", "pagetypeinfo", "zoneinfo"):
            for how in ("rm", "empty"):
                if (gone, how) == ("pagetypeinfo", "empty"):
                    continue  # a kernel with no reserve lists none
                with self.subTest(gone=gone, how=how):
                    cut = f'rm "$PROC/{gone}"' if how == "rm" else f': >"$PROC/{gone}"'
                    r, did, wrote = self.one_pass(dma32=60 if gone == "zoneinfo" else 1, script=cut)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn("<3>", r.stdout)
                    self.assertEqual(wrote["compact_memory"], "")

    def test_no_argument_or_variable_reaches_it(self):
        text = (HERE / "wsl-defrag").read_text()
        code = "\n".join(ln.split(" # ")[0] for ln in text.splitlines() if not ln.startswith("#"))
        self.assertNotRegex(code, r"\$[{]?[0-9@*]\b(?<!\$0)|\$\{[A-Z_]+:?-", "a root script takes no option")
        self.assertIn("\nPROC=/proc\n", text)


class Units(unittest.TestCase):
    def test_root_runs_only_what_root_owns(self):
        execs = re.findall(r"^Exec\w+=(.*)$", (HERE / "wsl-defrag.service").read_text(), re.M)
        self.assertEqual(execs, ["/usr/local/sbin/wsl-defrag"])
        for name in FETCHED:
            text = (HERE / name).read_text()
            code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
            for path in ("/home", "/mnt/", "ajsoftworks", "~/", "$HOME", "/tmp"):
                self.assertNotIn(path, code, f"{name}: root code names a place a session can write")

    def test_systemd_reads_them(self):
        if not shutil.which("systemd-analyze"):
            self.skipTest("no systemd-analyze")
        with tempfile.TemporaryDirectory() as d:
            for n in ("wsl-defrag.service", "wsl-defrag.timer"):
                Path(d, n).write_text((HERE / n).read_text().replace("/usr/local/sbin/wsl-defrag", "/bin/true"))
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", f"{d}/wsl-defrag.timer", f"{d}/wsl-defrag.service"],
                               capture_output=True, text=True, timeout=60)
        self.assertEqual([ln for ln in r.stderr.splitlines() if "wsl-defrag" in ln], [])


class Bootstrap(Scratch):
    """bootstrap.sh: whole or not at all, and the same end however often it runs."""

    COMMIT = "a" * 40

    def setUp(self):
        super().setUp()
        self.src = self.tmp / "src"
        self.src.mkdir()
        for n in FETCHED:
            shutil.copy(HERE / n, self.src / n)
        # The real updater wants root: a stand-in that says it ran.
        (self.src / "fleet-guard-update").write_text(f"#!/bin/bash\necho update >>{shlex.quote(str(self.tmp / 'did'))}\n")

    def run_it(self, *args, extra="", keep_sums=False):
        (self.tmp / "did").unlink(missing_ok=True)
        fresh = "" if keep_sums else 'SUMS=$(cd "$src" && sha256sum *)'
        r = self.bash(f"""
source "$1"; src=$2 root=$3 log=$4; shift 4
PREFIX=$root OWNER=$EUID
{fresh}
fetch() {{ [[ $1 == "$RAW/{self.COMMIT}/fleet/root/"* ]] || exit 7; cp -- "$src/${{1##*/}}" "$2"; }}
service() {{ echo "$*" >>"$log"; }}
{extra}
main "$@"
""", HERE / "bootstrap.sh", self.src, self.root, self.tmp / "did", *(args or (self.COMMIT,)))
        self.did = (self.tmp / "did").read_text().splitlines() if (self.tmp / "did").exists() else []
        return r

    def test_the_hashes_are_the_files(self):
        text = (HERE / "bootstrap.sh").read_text()
        self.assertIn(f'SUMS="\\\n{sums()}"', text, "run python3 -I fleet/root/test_root.py --write")

    def test_installs_and_starts(self):
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.did, ["daemon-reload", "enable --quiet wsl-defrag.timer", "restart wsl-defrag.timer",
                                    "start wsl-defrag.service", "is-active --quiet wsl-defrag.timer", "update"])
        lines = r.stdout.splitlines()
        self.assertEqual(lines[-1], "ALL DONE")
        self.assertIn((HERE / "update-line.txt").read_text().strip(), lines)
        for name, dest, mode in (("wsl-defrag", "usr/local/sbin", 0o755), ("fleet-guard-update", "usr/local/sbin", 0o755),
                                 ("wsl-defrag.service", "etc/systemd/system", 0o644), ("wsl-defrag.timer", "etc/systemd/system", 0o644)):
            p = self.root / dest / name
            self.assertEqual((p.read_bytes(), p.stat().st_mode & 0o7777), ((self.src / name).read_bytes(), mode), name)

    def test_memory_only_leaves_the_guard_alone(self):
        r = self.run_it(self.COMMIT, "--memory-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("update", self.did)
        self.assertFalse((self.root / "usr/local/sbin/fleet-guard-update").exists())
        self.assertIn("OK: the memory timer is running", r.stdout)

    def test_stopped_anywhere_then_run_again_ends_the_same(self):
        self.assertEqual(self.run_it().returncode, 0)
        want = tree(self.root)
        count = 'n=0; tick() { n=$((n + 1)); ((n != STOP)) || kill -9 $$; }; trap tick DEBUG; set -T'
        stops = 0
        for at in range(1, 2000, 7):  # the shell killed before its Nth command
            for p in ("usr/local/sbin", "etc/systemd/system"):
                shutil.rmtree(self.root / p)
                (self.root / p).mkdir()
                (self.root / p).chmod(0o755)
            r = self.run_it(extra=f"STOP={at}; {count}")
            if r.returncode == 0:
                break
            stops += 1
            for p in (self.root / "usr/local/sbin").glob("*"):  # whole files under their own names
                if p.suffix != ".new":
                    self.assertEqual(p.read_bytes(), (self.src / p.name).read_bytes(), f"stopped at {at}")
            r = self.run_it()
            self.assertEqual((r.returncode, tree(self.root) == want), (0, True), f"stopped at {at}: {r.stderr}")
        self.assertGreater(stops, 10)
        for cmd in ("install", "sync", "mv"):  # and before each step that writes a file
            for nth in range(1, 5):
                for p in ("usr/local/sbin", "etc/systemd/system"):
                    for f in (self.root / p).iterdir():
                        f.unlink()
                r = self.run_it(extra=f'n=0; {cmd}() {{ n=$((n + 1)); ((n != {nth})) || kill -9 $$; command {cmd} "$@"; }}')
                self.assertEqual(r.returncode, -9, r.stderr)
                for p in self.root.rglob("*"):
                    if p.name in FETCHED:
                        self.assertEqual(p.read_bytes(), (self.src / p.name).read_bytes(), f"stopped at {cmd} {nth}")
                self.assertEqual((self.run_it().returncode, tree(self.root) == want), (0, True))

    def test_a_changed_download_is_refused_whole(self):
        before = tree(self.root)
        for name in FETCHED:
            with self.subTest(name=name):
                r = self.run_it(extra=f'printf "#\\n" >>"$src/{name}"')
                self.assertEqual((r.returncode, self.did, tree(self.root)), (1, [], before), r.stderr)
                self.assertIn(f"{name} is not the file this paste names. Nothing was changed.", r.stderr)
                (self.src / name).write_bytes((self.src / name).read_bytes()[:-2])

    def test_the_real_hashes_are_checked(self):
        r = self.run_it(keep_sums=True)  # the stand-in updater is not the file bootstrap.sh names
        self.assertEqual(r.returncode, 1)
        self.assertIn("fleet-guard-update is not the file this paste names", r.stderr)

    def test_no_download_changes_nothing(self):
        before = tree(self.root)
        r = self.run_it(extra="fetch() { return 6; }")
        self.assertEqual((r.returncode, self.did, tree(self.root)), (1, [], before))
        self.assertIn("could not download wsl-defrag. Nothing was changed. The same paste can be run again.", r.stderr)

    def test_a_failed_download_names_its_url_and_status(self):
        with answering(503) as at:
            url = f"{at}/x"
            r = self.bash(f"""
source "$1"
{PLAIN_CURL}
fetch "$2" "$3"
""", HERE / "bootstrap.sh", url, self.tmp / "got")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(f"curl: HTTP 503 from {url}\n", r.stderr)

    def test_links_owners_and_open_modes_are_refused(self):
        places = ("usr/local", "usr/local/sbin", "etc/systemd/system", "usr/local/sbin/wsl-defrag",
                  "usr/local/sbin/fleet-guard-update", "etc/systemd/system/wsl-defrag.service", "etc/systemd/system/wsl-defrag.timer")
        self.assertEqual(self.run_it().returncode, 0)
        for place in places:
            p = self.root / place
            mode = p.stat().st_mode & 0o7777
            for how in ("link", "dangling", "group", "others", "owner", "acl"):
                with self.subTest(place=place, how=how):
                    extra = ""
                    if how in ("link", "dangling"):
                        p.rename(self.tmp / "kept")
                        p.symlink_to(self.tmp / ("kept" if how == "link" else "nowhere"))
                    elif how == "owner":  # as stat would say it: this user cannot give a file away
                        extra = f'stat() {{ if [[ ${{*: -1}} == "$PREFIX/{place}" ]]; then echo "{NOBODY} 755"; else command stat "$@"; fi; }}'
                    elif how == "acl":  # as ls would say it
                        extra = f'ls() {{ if [[ ${{*: -1}} == "$PREFIX/{place}" ]]; then echo "-rwxr-xr-x+ 1 x"; else command ls "$@"; fi; }}'
                    else:
                        p.chmod(mode | (0o020 if how == "group" else 0o002))
                    before = tree(self.root)
                    r = self.run_it(extra=extra)
                    self.assertEqual((r.returncode, self.did, tree(self.root)), (1, [], before), r.stderr)
                    self.assertIn(f"{p}", r.stderr)
                    self.assertIn("Nothing was changed.", r.stderr)
                    if how == "acl":
                        self.assertIn("an ACL", r.stderr)
                    if how in ("link", "dangling"):
                        self.assertIn(f"{p} is a link", r.stderr)
                        p.unlink()
                        (self.tmp / "kept").rename(p)
                    p.chmod(mode)

    def test_wrong_words_and_no_systemd(self):
        for args in (("main",), (self.COMMIT, "--all"), (self.COMMIT, "--memory-only", "x"), ("",)):
            r = self.run_it(*args)
            self.assertEqual((r.returncode, self.did), (1, []), args)
        shutil.rmtree(self.root / "run/systemd")
        r = self.run_it()
        self.assertIn("systemd=true", r.stderr)
        self.assertEqual((r.returncode, self.did), (1, []))

    def test_a_pass_stopped_before_does_not_hold_up_the_paste(self):
        last = self.root / "run/wsl-defrag/last"
        last.parent.mkdir()
        last.write_text("99999999999 0 1\n")
        look = 'service() { echo "$*" >>"$log"; [[ $1 != start || ! -e $PREFIX/run/wsl-defrag/last ]]; }'
        r = self.run_it(extra=look)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1:]), (0, ["ALL DONE"]), r.stderr)

    def test_a_timer_that_does_not_run_is_not_ok(self):
        for verb in ("start wsl-defrag.service", "is-active --quiet wsl-defrag.timer", "enable --quiet wsl-defrag.timer"):
            r = self.run_it(extra=f'service() {{ echo "$*" >>"$log"; [[ "$*" != "{verb}" ]]; }}')
            self.assertNotEqual(r.returncode, 0, verb)
            self.assertNotIn("ALL DONE", r.stdout)

    def test_a_step_that_fails_by_itself_says_so(self):
        for step in ("install() { return 1; }", "mv() { return 1; }", 'service() { [[ $1 != daemon-reload ]]; }'):
            r = self.run_it(extra=step)
            self.assertNotEqual(r.returncode, 0, step)
            self.assertRegex(r.stderr, r"FAILED: a step did not finish \(exit \d+\)\. Each file in place is whole\. The same paste can be run again\.\n$")

    def test_a_failed_guard_update_is_not_ok(self):
        (self.src / "fleet-guard-update").write_text("#!/bin/bash\nexit 1\n")
        r = self.run_it()
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("ALL DONE", r.stdout)

    def test_it_reads_nothing_from_where_it_stands(self):
        poison = self.tmp / "poison"
        poison.mkdir()
        for n in (*FETCHED, "bash", "stat", "install", "BASH_ENV"):
            (poison / n).write_text(f"#!/bin/bash\ntouch {shlex.quote(str(self.tmp / 'poisoned'))}\n")
            (poison / n).chmod(0o755)
        r = self.run_it(extra=f"cd {shlex.quote(str(poison))}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.tmp / "poisoned").exists())


class Paste(unittest.TestCase):
    PREFIX = ("$env:WSLENV=''; C:\\Windows\\System32\\wsl.exe -u root -e /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin "
              "/bin/bash --noprofile --norc -euc 'cd /; umask 022; ")

    def paste(self, *args):
        """The line, from a copy of the two scripts committed in a repository of their own."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d, "repo/fleet/root")
            root.mkdir(parents=True)
            for n in ("paste.sh", "bootstrap.sh", "fleet-guard-update"):
                shutil.copy(HERE / n, root / n)
            for cmd in (("init", "-q", "-b", "main"), ("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")):
                subprocess.run(["git", "-C", f"{d}/repo", *cmd], check=True, capture_output=True)
            sha = subprocess.run(["git", "-C", f"{d}/repo", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            for n in ("bootstrap.sh", "fleet-guard-update"):
                (root / n).write_text("changed after the commit\n")
            r = subprocess.run(["bash", str(root / "paste.sh"), *args], capture_output=True, text=True, env={**ENV, "PASTE_REF": "main"})
        return r, sha

    def test_the_line(self):
        r, sha = self.paste()
        self.assertEqual((r.returncode, r.stdout.count("\n")), (0, 1), r.stderr)
        self.assertIn(f"{sha} must be the newest commit on https://github.com/ajbarea/klepsydra/commits/main", r.stderr)
        line = r.stdout.rstrip("\n")
        self.assertTrue(line.startswith(self.PREFIX), line)
        body = line[len(self.PREFIX):-1]
        self.assertNotRegex(body, "[\"']", "a quote would end the word in PowerShell")
        steps = [s.strip() for s in body.split(";")]
        self.assertEqual(steps[0], "t=$(mktemp -d)")
        self.assertTrue(steps[1].startswith("curl -q -fsSL --proto =https ") and "--max-time" in steps[1] and "--max-filesize" in steps[1], steps[1])
        self.assertTrue(steps[1].endswith(f"-o $t/b https://raw.githubusercontent.com/ajbarea/klepsydra/{sha}/fleet/root/bootstrap.sh"))
        want = hashlib.sha256((HERE / "bootstrap.sh").read_bytes()).hexdigest()
        self.assertEqual(steps[2], f"echo {want} $t/b | sha256sum -c --quiet", "the hash is checked before the file runs")
        self.assertEqual(steps[3], f"/bin/bash --noprofile --norc $t/b {sha}")
        self.assertIn(line.replace(sha, "COMMIT").replace(want, "HASH"), (REPO / "docs/fleet-guard.md").read_text().splitlines())

    def test_the_line_runs_the_file_only_when_its_hash_is_right(self):
        r, sha = self.paste("--memory-only")
        body = r.stdout.rstrip("\n").split("-euc '", 1)[1][:-1]
        good = (HERE / "bootstrap.sh").read_bytes()
        for data, ran in ((good, True), (good + b"#", False)):
            with tempfile.TemporaryDirectory() as d:
                Path(d, "src").write_bytes(data)
                stub = (f'curl() {{ while [[ $1 != -o ]]; do shift; done; cp {d}/src "$2"; }}; '
                        f'ran() {{ shift 3; echo "$@" >{d}/ran; }}; ')
                code = stub + body.replace("/bin/bash --noprofile", "ran x --noprofile")
                p = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-euc", code], env={**ENV, "TMPDIR": d}, capture_output=True, text=True)
                self.assertEqual((p.returncode == 0, Path(d, "ran").exists()), (ran, ran), p.stderr)
                if ran:
                    self.assertTrue(Path(d, "ran").read_text().endswith(f"/b {sha} --memory-only\n"))

    def test_the_short_line_is_the_same_everywhere(self):
        line = (HERE / "update-line.txt").read_text().strip()
        self.assertEqual(line, "$env:WSLENV=''; C:\\Windows\\System32\\wsl.exe -u root -e /usr/local/sbin/fleet-guard-update")
        self.assertIn(line, (REPO / "docs/fleet-guard.md").read_text().splitlines())
        self.assertIn("root/update-line.txt", (REPO / "fleet/doctor.sh").read_text())


class CiOnly(unittest.TestCase):
    def test_it_refuses_a_persons_machine(self):
        with tempfile.TemporaryDirectory() as d:
            for tool in ("sudo", "git", "systemctl"):
                Path(d, tool).write_text(f"#!/bin/bash\necho {tool} >>{d}/ran\n")
                Path(d, tool).chmod(0o755)
            # As on a machine that is not WSL, so that each variable has to hold by itself.
            Path(d, "grep").write_text('#!/bin/bash\n[[ "$*" != *microsoft* ]] && exec /usr/bin/grep "$@"\nexit 1\n')
            Path(d, "grep").chmod(0o755)
            hosted = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}
            cases = [{}, {"GITHUB_ACTIONS": "true"}, {"RUNNER_ENVIRONMENT": "github-hosted"},
                     {**hosted, "RUNNER_ENVIRONMENT": "self-hosted"}, {**hosted, "GITHUB_ACTIONS": "1"}, "both, on WSL"]
            for case in cases:
                with self.subTest(case=case):
                    if isinstance(case, str):  # both set by hand, and the kernel's own word against them
                        Path(d, "grep").write_text('#!/bin/bash\n[[ "$*" == "-qi microsoft /proc/version" ]]\n')
                        case = hosted
                    r = subprocess.run(["bash", str(HERE / "ci-root.sh")], env={"PATH": f"{d}:/usr/bin:/bin", "RUNNER_TEMP": d, **case},
                                       capture_output=True, text=True, timeout=30)
                    self.assertEqual((r.returncode, r.stdout, Path(d, "ran").exists()), (3, "", False), r.stderr)

    def test_the_refusal_comes_first(self):
        code = [ln for ln in (HERE / "ci-root.sh").read_text().splitlines() if ln and not ln.startswith("#")]
        self.assertTrue(code[0].startswith("if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ]] || "), code[0])

    def test_make_pre_push_never_runs_it(self):
        import tomllib  # 3.11, as the gate itself
        m = tomllib.loads((REPO / "ci-gate.toml").read_text())
        self.assertIn("ci.yml/root-helpers/The paste, as root", [s for e in m["skip"] for s in e["ci"]])
        for c in m["check"]:
            self.assertNotIn("ci-root", json.dumps(c), "a check runs on a person's machine")


class CiFiles(Scratch):
    """ci-served.sh: what ci-root.sh's checkout cases get in place of a download."""

    def test_only_the_tested_commit_is_there(self):
        sha, raw = "a" * 40, "https://raw.githubusercontent.com/ajbarea/klepsydra"
        there = self.tmp / f"files/{sha}/fleet/root"
        there.mkdir(parents=True)
        (there / "f").write_text("the commit's\n")
        env = {**ENV, "SERVED": str(self.tmp), "BASH_ENV": str(HERE / "ci-served.sh")}
        fetch = f'source {shlex.quote(str(HERE / "bootstrap.sh"))}; fetch "$1" "$2"'
        paste = 'curl -q -fsSL --proto =https -o "$2" "$1"'
        for url, ok in ((f"{raw}/{sha}/fleet/root/f", True), (f"{raw}/{sha}/fleet/root/g", False), (f"{raw}/{'b' * 40}/fleet/root/f", False),
                        (f"{raw}x/{sha}/fleet/root/f", False), (f"http{raw[5:]}/{sha}/fleet/root/f", False)):
            for code in (fetch, paste):
                with self.subTest(url=url, code=code):
                    got = self.tmp / "got"
                    got.unlink(missing_ok=True)
                    r = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", code, "test", url, str(got)], env=env, capture_output=True, text=True)
                    self.assertEqual((r.returncode == 0, got.exists()), (ok, ok), r.stderr)


class CiWords(Scratch):
    """ci-lib.sh: what ci-root.sh says of a failed install, from what the real commands print."""

    URL = "https://raw.example/bootstrap.sh"

    def lost(self, text):
        """(file, address, status) that GitHub did not serve; None when it failed for another reason."""
        (self.tmp / "out").write_text(text)
        r = self.bash('set -euo pipefail; source "$1"; lost "$2" "$3" || exit 9; echo "$FILE|$FROM|$STATUS"', HERE / "ci-lib.sh", self.tmp / "out", self.URL)
        self.assertIn(r.returncode, (0, 9), r.stderr)
        return tuple(r.stdout.strip().split("|")) if r.returncode == 0 else None

    def said(self, text):
        (self.tmp / "out").write_text(text)
        r = self.bash('set -euo pipefail; source "$1"; said "$2"', HERE / "ci-lib.sh", self.tmp / "out")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def bootstrap(self, at):
        """What bootstrap.sh prints when its files come from AT."""
        r = self.bash(f'source "$1"; PREFIX=$2 OWNER=$EUID RAW=$3; {PLAIN_CURL}; main {"a" * 40}', HERE / "bootstrap.sh", self.root, at)
        self.assertEqual(r.returncode, 1, r.stderr)
        return r.stdout + r.stderr

    def test_the_installers_own_download(self):
        for status in (503, 404):
            with self.subTest(status=status), answering(status) as at:
                out, url = self.bootstrap(at), f"{at}/{'a' * 40}/fleet/root/wsl-defrag"
                self.assertEqual(self.lost(out), ("wsl-defrag", url, str(status)))
                said = self.said(out)
                self.assertIn(f"curl: HTTP {status} from {url}", said)
                self.assertIn("FAILED: could not download wsl-defrag. Nothing was changed.", said)
                self.assertEqual(said.count("\n"), 1)
        self.assertEqual(self.lost(self.bootstrap(at))[2], "000")  # nothing listens there any more

    def test_a_file_that_came_is_no_outage(self):
        with answering(200, b"x" * 1_000_001) as at:
            out = self.bootstrap(at)
        self.assertIn("could not download wsl-defrag", self.said(out))
        self.assertIsNone(self.lost(out))
        with answering(200, b"x") as at:
            out = self.bootstrap(at)
        self.assertIsNone(self.lost(out))
        self.assertEqual(self.said(out), "FAILED: wsl-defrag is not the file this paste names. Nothing was changed. The same paste can be run again.\n")

    def test_the_pastes_own_download(self):
        with answering(503) as at:
            r = self.bash('curl -q -fsSL -o "$1" "$2"', self.tmp / "b", at)
        self.assertEqual(self.lost(r.stderr), ("bootstrap.sh", self.URL, "503"))
        r = self.bash('curl -q -fsSL -o "$1" "$2"', self.tmp / "b", at)
        self.assertEqual(self.lost(r.stderr), ("bootstrap.sh", self.URL, "000"))
        with answering(200, b"xx") as at:
            r = self.bash('curl -q -fsSL --max-filesize 1 -o "$1" "$2"', self.tmp / "b", at)
        self.assertIn("curl: (63)", r.stderr)
        self.assertIsNone(self.lost(r.stderr))
        # It came in the end, and then its hash was wrong.
        self.assertIsNone(self.lost("curl: (22) The requested URL returned error: 503\n/tmp/t/b: FAILED\nsha256sum: WARNING: 1 computed checksum did NOT match\n"))

    def test_the_guards_download(self):
        github = "https://github.com/ajbarea/klepsydra"
        up = Update("test_words")
        up.setUp()
        self.addCleanup(up.doCleanups)
        with answering(503) as at:
            r = up.run_it(REPO=f"{at}/x", ALLOW="http")
            self.assertEqual(self.lost(r.stdout + r.stderr + "FAILED: the memory timer is in, the guard update is not. Each file in place is whole.\n"),
                             ("main's commits", github, "503"), r.stderr)
            r = subprocess.run(["git", "-C", str(up.up), "fetch", "-q", f"{at}/x", "main"], env={**ENV, "HOME": str(self.tmp)}, capture_output=True, text=True)
            self.assertEqual(self.lost(r.stderr), ("main's commits", github, "503"), r.stderr)
        r = up.run_it(REPO="ext::sleep 30", ALLOW="ext", TIMEOUT=1)
        self.assertEqual(self.lost(r.stderr), ("main's commits", github, "000"), r.stderr)
        (up.up / "fleet/guard/fleet_guard.py").write_text("")
        up.commit("empty")
        r = up.run_it()
        self.assertIsNone(self.lost(r.stderr), r.stderr)
        self.assertIn("FAILED: fleet/guard/fleet_guard.py is missing or empty on main", self.said(r.stderr))

    def test_git_gets_one_answer_and_not_the_next(self):
        """GitHub answers git at first and gives 503 to a later request: tried again, with no status known."""
        up = Update("test_words")
        up.setUp()
        self.addCleanup(up.doCleanups)
        for served, words in ((0, "expected flush after ref listing"), (1, "expected 'packfile'")):
            with self.subTest(words=words):
                with git_server(up.up, served) as at:
                    r = up.run_it(REPO=at, ALLOW="http")
                self.assertIn(f"FAILED: git fetch failed: fatal: {words}", r.stderr)
                self.assertEqual(self.lost(r.stderr), ("main's commits", "https://github.com/ajbarea/klepsydra", "000"))
                with git_server(up.up, served) as at:
                    r = self.bash('export HOME=$1; git init -q "$1/empty"; git -C "$1/empty" fetch -q --depth 1 "$2" main', self.tmp, at)
                self.assertIn(f"\nfatal: {words}", r.stderr)
                self.assertEqual(self.lost(r.stderr), ("main's commits", "https://github.com/ajbarea/klepsydra", "000"))

    def test_the_tries(self):
        def curl(status):
            return f"curl: (22) The requested URL returned error: {status}"

        flush, other = "fatal: expected flush after ref listing", "FAILED: others may write /etc"
        for said, code, waits, words in (
            (["ok"], 0, [], ""),
            ([curl(503), "ok"], 0, [60], ""),
            ([curl(404), curl(404), "ok"], 0, [60, 120], ""),
            ([curl(503), curl(502), curl(503)], 3, [60, 120],
             "GitHub did not serve bootstrap.sh: HTTP 503 from https://raw.example/bootstrap.sh, at the last of 3 tries (HTTP 503 502 503). Run this job again"),
            ([curl(404)] * 3, 1, [60, 120], "at the last of 3 tries (HTTP 404 404 404). It said: curl: (22)"),
            ([curl(503), curl(404), curl(503)], 1, [60, 120], "(HTTP 503 404 503). It said: curl: (22)"),
            ([flush] * 3, 1, [60, 120], "GitHub did not serve main's commits: HTTP 000 (no answer)"),
            ([other], 1, [], f"the paste of {self.URL} failed (exit 7): {other}"),
            ([curl(503), other], 1, [60], f"the paste of {self.URL} failed (exit 7): {other}"),
        ):
            with self.subTest(said=said):
                r = self.bash("""
set -euo pipefail
source "$1"; log=$2 url=$3; shift 3
sleep() { echo "slept $1"; }
try() { echo "${says[n]}" >"$log"; n=$((n + 1)); [[ ${says[n - 1]} == ok ]] || return 7; }
says=("$@") n=0 rc=0 WHAT=""
tries "$url" try || rc=$?
echo "made $n"
echo "$WHAT" >&2
exit "$rc"
""", HERE / "ci-lib.sh", self.tmp / "log", self.URL, *said)
                self.assertEqual((r.returncode, [int(x[6:]) for x in r.stdout.splitlines() if x.startswith("slept ")]), (code, waits), r.stderr)
                self.assertIn(f"made {len(said)}\n", r.stdout)
                self.assertIn(words, r.stderr)

    def test_only_githubs_own_fault_is_let_through(self):
        for statuses, down in (("503 502 500", True), ("503", True), ("", False), ("503 000 503", False), ("404", False), ("503 503 404", False),
                               ("429 503", False), ("000", False)):
            with self.subTest(statuses=statuses):
                self.assertEqual(self.bash('source "$1"; shift; github_down "$@"', HERE / "ci-lib.sh", *statuses.split()).returncode == 0, down)


# Runs the real updater in a process of its own, with the constants the tests change.
DRIVER = """
import importlib.machinery, importlib.util, json, os, sys
loader = importlib.machinery.SourceFileLoader("up", sys.argv[1])
sys.dont_write_bytecode = True
up = importlib.util.module_from_spec(importlib.util.spec_from_loader("up", loader)); loader.exec_module(up)
for k, v in json.loads(sys.argv[2]).items(): setattr(up, k, v)
exec(sys.argv[3])
sys.exit(up.main(sys.argv[4:]))
"""


class Update(Scratch):
    """fleet-guard-update against a repository on disk."""

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.up), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              capture_output=True, text=True, check=True, env={**ENV, "HOME": str(self.tmp)}).stdout.strip()

    def setUp(self):
        super().setUp()
        (self.root / "run").chmod(0o755)
        self.up = self.tmp / "github"
        (self.up / "fleet/guard").mkdir(parents=True)
        (self.up / "fleet/root").mkdir()
        for n in ("fleet-guard.sh", "fleet_guard.py", "shellpath.py", "50-fleet-guard.json"):
            shutil.copy(GUARD / n, self.up / "fleet/guard" / n)
        for n, dest in (("fleet-guard-update", "usr/local/sbin"), ("wsl-defrag", "usr/local/sbin"),
                        ("wsl-defrag.service", "etc/systemd/system"), ("wsl-defrag.timer", "etc/systemd/system")):
            shutil.copy(HERE / n, self.up / "fleet/root" / n)
            shutil.copy(HERE / n, self.root / dest / n)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.up)], check=True, env={**ENV, "HOME": str(self.tmp)})
        self.git("config", "uploadpack.allowFilter", "true")
        shutil.copy(HERE / "bootstrap.sh", self.up / "fleet/root/bootstrap.sh")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        self.first = self.commit("first")

    def commit(self, text):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", text)
        return self.git("rev-parse", "HEAD")

    def run_it(self, *args, extra="", env=None, cwd=None, **const):
        const = {"PREFIX": str(self.root), "OWNER": os.getuid(), "REPO": f"file://{self.up}", "ALLOW": "file", "TIMEOUT": 20, **const}
        return subprocess.run(["/usr/bin/python3", "-I", "-c", DRIVER, str(HERE / "fleet-guard-update"), json.dumps(const), extra, *args],
                              capture_output=True, text=True, env={**ENV, **(env or {})}, cwd=cwd, timeout=60)

    def lib(self):
        return self.root / "usr/local/lib/fleet-guard"

    def whole(self, sha):
        """The installed guard is exactly the one SHA holds, and nothing is left beside it."""
        for n in ("fleet-guard.sh", "fleet_guard.py", "shellpath.py"):
            got, want = (self.lib() / n).read_text(), self.git("show", f"{sha}:fleet/guard/{n}")
            self.assertEqual(got.rstrip("\n"), want, n)
            self.assertEqual((self.lib() / n).stat().st_mode & 0o7777, 0o644)
        self.assertEqual((self.lib() / "COMMIT").read_text(), sha + "\n")
        for n in ("fleet_guard", "shellpath"):
            (pyc,) = (self.lib() / "__pycache__").glob(f"{n}.*.pyc")
            d = pyc.read_bytes()
            self.assertEqual(int.from_bytes(d[4:8], "little"), 3, "not checked-hash")
            code = marshal.loads(d[16:])
            self.assertEqual(code.co_filename, f"/usr/local/lib/fleet-guard/{n}.py")
            self.assertEqual(code, compile((self.lib() / f"{n}.py").read_bytes(), "x", "exec", dont_inherit=True))

    def clean(self):
        self.assertEqual([p.name for p in self.lib().parent.iterdir()], ["fleet-guard"])
        entries = self.root / "etc/claude-code/managed-settings.d"
        self.assertEqual([p.name for p in entries.iterdir()], ["50-fleet-guard.json"])
        self.assertEqual(sorted(p.name for p in (self.root / "run").iterdir()), ["fleet-guard-update.lock", "systemd"])

    def ok(self, r, sha):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.whole(sha)
        self.clean()
        self.assertRegex(r.stdout.splitlines()[-1], rf"^OK: the installed fleet guard is main's, {sha[:12]} \(\d{{4}}-\d\d-\d\d\)$")

    def refused(self, r, *words):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("OK:", r.stdout)
        for w in words:
            self.assertIn(w, r.stderr)

    def test_first_install_and_the_hook_runs(self):
        r = self.run_it()
        self.ok(r, self.first)
        self.assertIn(self.first, r.stdout)
        self.assertNotIn("NOTE", r.stdout)
        call = json.dumps({"tool_name": "Bash", "cwd": "/", "tool_input": {"command": "claude"}})
        hook = subprocess.run(["/bin/bash", str(self.lib() / "fleet-guard.sh"), "--home", str(self.tmp)], input=call, env=ENV, capture_output=True, text=True)
        self.assertIn('"permissionDecision": "deny"', hook.stdout)

    def test_update_then_again(self):
        self.ok(self.run_it(), self.first)
        with open(self.up / "fleet/guard/fleet_guard.py", "a") as f:
            f.write("NEW = 1\n")
        second = self.commit("second")
        r = self.run_it()
        self.ok(r, second)
        self.assertIn(f"was {self.first}", r.stdout)
        want = tree(self.root)
        self.ok(self.run_it(), second)
        self.assertEqual(tree(self.root), want)

    def test_stopped_at_any_step_leaves_a_whole_guard(self):
        self.ok(self.run_it(), self.first)
        with open(self.up / "fleet/guard/shellpath.py", "a") as f:
            f.write("NEW = 1\n")
        second = self.commit("second")
        # Killed at the Nth file step (open, make, rename, delete), old guard in place each time.
        stop = """
n = 0
def hook(event, args):
    global n
    ours = any(w in str(args) for w in (".fleet-guard.new", "lib/fleet-guard", "50-fleet"))
    if event == "ctypes.dlsym" or ours and (event in ("os.mkdir", "os.rename", "os.remove", "os.rmdir", "shutil.rmtree") or event == "open" and args[2] & os.O_ACCMODE):
        n += 1
        if n == STOP: os.kill(os.getpid(), 9)
sys.addaudithook(hook)
"""
        saved = self.tmp / "saved"
        shutil.copytree(self.root, saved, symlinks=True)

        def stopped(at):
            """Stop a run at step AT in a root of its own: the commit it left, None when it ran through."""
            mine = Update()
            mine.up, mine.tmp, mine.root = self.up, self.tmp, self.tmp / f"root-{at}"
            shutil.copytree(saved, mine.root, symlinks=True)
            r = mine.run_it(extra=f"STOP = {at}{stop}")
            if r.returncode == 0:
                return None
            self.assertEqual(r.returncode, -9, r.stderr)
            sha = (mine.lib() / "COMMIT").read_text().strip()
            mine.whole(sha)
            mine.ok(mine.run_it(), second)
            return sha

        steps = 0
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            left = []
            while None not in left:
                left += pool.map(stopped, range(steps + 1, steps + 13))
                steps += 12
        ran = left[: left.index(None)]
        self.assertTrue(ran.count(self.first) > 5 and ran.count(second) > 2, ran)
        self.assertEqual(ran, sorted(ran, key=[self.first, second].index), "old, then new, and never back")

    def test_no_network_changes_nothing(self):
        self.ok(self.run_it(), self.first)
        before = tree(self.root)
        self.refused(self.run_it(REPO=f"file://{self.tmp}/nowhere"), "Nothing changed.")
        self.assertEqual(tree(self.root), before)

    def test_a_silent_server_is_given_up_on(self):
        slow = self.tmp / "slow"
        slow.write_text("#!/bin/bash\nsleep 30\n")
        slow.chmod(0o755)
        start = time.monotonic()
        r = self.run_it(REPO=f"ext::{slow}", ALLOW="ext", TIMEOUT=1)
        self.assertLess(time.monotonic() - start, 10)
        self.refused(r, "no answer within 1 s", "Nothing changed.")

    def test_only_https(self):
        self.refused(self.run_it(ALLOW="https"), "Nothing changed.")
        text = (HERE / "fleet-guard-update").read_text()
        self.assertIn('\nREPO = "https://github.com/ajbarea/klepsydra"\n', text)
        self.assertIn('\nALLOW = "https"', text)

    def test_a_file_past_the_limit(self):
        self.refused(self.run_it(MAX_FILE=1000), "past the limit of 1000", "Nothing changed.")
        with open(self.up / "big", "wb") as f:
            f.write(os.urandom(300_000))
        self.commit("big")
        self.refused(self.run_it(MAX_FETCH=2000), "Nothing changed.")
        self.assertFalse(self.lib().exists())

    def test_what_does_not_read_as_it_should(self):
        self.ok(self.run_it(), self.first)
        before = tree(self.root)
        for name, data in (("fleet_guard.py", "def ("), ("fleet_guard.py", ""), ("shellpath.py", None), ("50-fleet-guard.json", "{"),
                           ("50-fleet-guard.json", "{}"), ("50-fleet-guard.json", "[]"), ("fleet-guard.sh", "<html>"), ("shellpath.py", "link")):
            with self.subTest(name=name, data=data):
                p = self.up / "fleet/guard" / name
                good = p.read_bytes()
                p.unlink()
                if data == "link":
                    p.symlink_to("x")  # as text, a Python file that reads well
                elif data is not None:
                    p.write_text(data)
                self.commit("bad")
                self.refused(self.run_it(), name, "Nothing changed.")
                self.assertEqual(tree(self.root), before)
                p.unlink(missing_ok=True)
                p.write_bytes(good)

    def test_older_than_the_installed_one(self):
        second = self.commit("second")
        self.ok(self.run_it(), second)
        before = tree(self.root)
        self.git("reset", "-q", "--hard", self.first)
        for text in (second, "f" * 40):  # one main left, one it never had
            (self.lib() / "COMMIT").write_text(text + "\n")
            self.refused(self.run_it(), "--allow-rollback", "Nothing changed.")
            self.assertEqual((self.lib() / "fleet_guard.py").read_bytes(), before["usr/local/lib/fleet-guard/fleet_guard.py"][1])
        self.ok(self.run_it("--allow-rollback"), self.first)

    def test_a_record_that_names_no_commit(self):
        self.ok(self.run_it(), self.first)
        (self.lib() / "COMMIT").write_text("main\n")
        self.refused(self.run_it(), "COMMIT names no commit", "Nothing changed.")

    def test_an_install_from_before_this_tool(self):
        self.ok(self.run_it(), self.first)
        (self.lib() / "COMMIT").unlink()
        r = self.run_it()
        self.ok(r, self.first)
        self.assertIn("was not recorded", r.stdout)

    def test_links_owners_and_open_modes_are_refused(self):
        self.ok(self.run_it(), self.first)
        lib, entry = "usr/local/lib/fleet-guard", "etc/claude-code/managed-settings.d/50-fleet-guard.json"
        for place in ("usr/local/lib", lib, f"{lib}/fleet_guard.py", f"{lib}/fleet-guard.sh", f"{lib}/COMMIT", "etc/claude-code",
                      "etc/claude-code/managed-settings.d", entry, "run"):
            p = self.root / place
            mode = p.stat().st_mode & 0o7777
            for how in ("link", "dangling", "group", "others", "owner", "acl"):
                with self.subTest(place=place, how=how):
                    extra = ""
                    if how in ("link", "dangling"):
                        p.rename(self.tmp / "kept")
                        p.symlink_to(self.tmp / ("kept" if how == "link" else "nowhere"))
                    elif how == "acl":
                        extra = f"real = os.listxattr\nos.listxattr = lambda p, **k: ['system.posix_acl_access'] if str(p) == {str(p)!r} else real(p, **k)"
                    elif how == "owner":
                        extra = f"""
real = os.lstat
def lstat(p, **k):
    s = real(p, **k)
    return os.stat_result((*s[:4], {NOBODY}, *s[5:])) if str(p) == {str(p)!r} else s
os.lstat = lstat
"""
                    else:
                        p.chmod(mode | (0o020 if how == "group" else 0o002))
                    before = tree(self.root)
                    r = self.run_it(extra=extra)
                    self.refused(r, str(p), "Nothing changed.")
                    self.assertEqual(tree(self.root), before)
                    if how == "acl":
                        self.assertIn("an ACL", r.stderr)
                    if how in ("link", "dangling"):
                        self.assertIn(f"{p} is a link", r.stderr)
                        p.unlink()
                        (self.tmp / "kept").rename(p)
                    p.chmod(mode)

    def test_root_code_behind_main_is_named_not_installed(self):
        self.ok(self.run_it(), self.first)
        for name in ("fleet-guard-update", "wsl-defrag", "wsl-defrag.service", "wsl-defrag.timer"):
            with self.subTest(name=name):
                p = self.up / "fleet/root" / name
                good = p.read_bytes()
                p.write_bytes(good + b"# newer\n")
                sha = self.commit(name)
                before = {k: v for k, v in tree(self.root).items() if "fleet-guard/" not in k}
                r = self.run_it()
                self.ok(r, sha)
                self.assertIn(f"NOTE: the code root runs is not main's ({name}): it needs a new paste", r.stdout)
                digest = hashlib.sha256((HERE / "bootstrap.sh").read_bytes()).hexdigest()
                self.assertRegex(r.stdout, rf"(?m)^\$env:WSLENV=''; .*/{sha}/fleet/root/bootstrap.sh; echo {digest} .* \$t/b {sha}; rm -r \$t'$")
                self.assertEqual({k: v for k, v in tree(self.root).items() if "fleet-guard/" not in k}, before)
                p.write_bytes(good)

    def test_a_guard_of_other_files_needs_a_new_paste(self):
        self.ok(self.run_it(), self.first)
        before = tree(self.root)
        p = self.up / "fleet/root/fleet-guard-update"
        good = p.read_text()
        line = re.search(r"^CODE = .*$", good, re.M)[0]
        for new in ('CODE = ("fleet-guard.sh", "fleet_guard.py", "shellpath.py", "more.py")', "CODE = tuple(x)", "", "CODE = (", f'{line}\nCODE = "y"'):
            with self.subTest(new=new):
                p.write_text(good.replace(line, new))
                self.commit("more files")
                self.refused(self.run_it(), "fleet-guard-update" if "x" in new or new.endswith("(") else "it needs a new paste", "Nothing changed.")
                self.assertEqual(tree(self.root), before)
        # And a guard with a file fewer, which main no longer has.
        p.write_text(good.replace(line, 'CODE = ("fleet-guard.sh", "fleet_guard.py")'))
        (self.up / "fleet/guard/shellpath.py").unlink()
        self.commit("fewer files")
        self.refused(self.run_it(), "it needs a new paste. This line, in PowerShell:\n$env:WSLENV=''; ", "Nothing changed.")
        self.assertEqual(tree(self.root), before)
        shutil.copy(GUARD / "shellpath.py", self.up / "fleet/guard/shellpath.py")
        # And one whose managed entry has another name.
        p.write_text(good.replace("/50-fleet-guard.json", "/40-fleet-guard.json"))
        (self.up / "fleet/guard/50-fleet-guard.json").rename(self.up / "fleet/guard/40-fleet-guard.json")
        self.commit("another entry")
        self.refused(self.run_it(), "it needs a new paste. This line, in PowerShell:\n$env:WSLENV=''; ", "Nothing changed.")
        self.assertEqual(tree(self.root), before)
        (self.up / "fleet/guard/40-fleet-guard.json").rename(self.up / "fleet/guard/50-fleet-guard.json")
        p.unlink()
        sha = self.commit("from before this command")
        self.ok(self.run_it(), sha)

    def test_nothing_fetched_or_near_is_run(self):
        # A session's checkout, its folder, its variables and the fetched files all hold a trap.
        mark = self.tmp / "poisoned"
        trap = f"import os; open({str(mark)!r}, 'w')\n"
        here = self.tmp / "checkout"
        (here / "fleet/guard").mkdir(parents=True)
        for n in ("json.py", "shutil.py", "sitecustomize.py", "usercustomize.py", "fleet/guard/fleet_guard.py", "fleet/guard/shellpath.py"):
            (here / n).write_text(trap)
        (here / "sh").write_text(f"touch {mark}\n")
        (self.up / "fleet/guard/shellpath.py").write_text(trap)
        (self.up / ".gitattributes").write_text("* filter=x\n")
        sha = self.commit("trap")
        before = f"up.CWD = {str(here)!r}"
        env = {"PYTHONPATH": str(here), "PYTHONSTARTUP": str(here / "json.py"), "BASH_ENV": str(here / "sh"), "GIT_SSL_NO_VERIFY": "1",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": f"sh {here}/sh", "GIT_EXEC_PATH": str(here),
               "HTTPS_PROXY": "http://127.0.0.1:1", "HOME": str(here)}
        self.ok(self.run_it(env=env, cwd=here, extra=before), sha)
        self.assertFalse(mark.exists())
        # The installed form starts with no variable at all, and does nothing for a user who is not root.
        r = subprocess.run([str(HERE / "fleet-guard-update")], env={**ENV, **env}, cwd=here, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, mark.exists()), (2, "", False), r.stderr)
        self.assertIn("run it as root", r.stderr)

    def test_a_damaged_commit_file_names_the_way_out(self):
        self.ok(self.run_it(), self.first)
        (self.lib() / "COMMIT").write_text("x\n")
        self.refused(self.run_it(), "COMMIT names no commit", "--allow-rollback installs main anyway", "Nothing changed.")
        self.ok(self.run_it("--allow-rollback"), self.first)

    def test_no_variable_is_left(self):
        seen = "real = up.git\ndef git(*a):\n    print('ENV', dict(os.environ))\n    return real(*a)\nup.git = git"
        out = self.run_it(extra=seen, env={"SSL_CERT_FILE": "/x", "LD_LIBRARY_PATH": "/x"}).stdout
        self.assertEqual({ln for ln in out.splitlines() if ln.startswith("ENV")}, {"ENV {}"})

    def test_two_at_once(self):
        lock = "import fcntl; held = os.open(up.PREFIX + up.LOCK, os.O_RDWR | os.O_CREAT, 0o600); fcntl.flock(held, fcntl.LOCK_EX)"
        self.refused(self.run_it(extra=lock), "another update is running", "Nothing changed.")

    def test_words(self):
        for args in (("--help",), ("--allow-rollback", "x"), ("main",)):
            self.assertEqual(self.run_it(*args).returncode, 2)
        self.assertFalse(self.lib().exists())


# FILE, what it says, what it is broken to, and the test that must then fail.
MUTANTS = (
    ("wsl-defrag.service", "=/usr/local/sbin/wsl-defrag", "=/home/me/klepsydra/fleet/root/wsl-defrag", "Units.test_root_runs_only_what_root_owns"),
    ("wsl-defrag", "PROC=/proc\n", "PROC=/proc\nsource /mnt/c/x.sh\n", "Units.test_root_runs_only_what_root_owns"),
    ("wsl-defrag", "PROC=/proc\n", "PROC=${PROC:-/proc}\n", "Defrag.test_no_argument_or_variable_reaches_it"),
    ("wsl-defrag", "PATH=/usr/sbin:/usr/bin:/sbin:/bin #", "#", "Defrag.test_no_program_of_a_users_is_run"),
    ("wsl-defrag", "FREE=$((LISTED - HELD))", "FREE=$LISTED", "Defrag.test_the_reserve_is_not_free"),
    ("wsl-defrag", "COMPACT_BELOW + HOLD", "COMPACT_BELOW", "Defrag.test_the_reserve_is_not_free"),
    ("wsl-defrag", "(hundredth + 511) / 512", "hundredth / 512", "Defrag.test_the_reserve_is_not_free"),
    ("wsl-defrag", "unfinished=1\n  save || return 1\n", "unfinished=1\n", "Defrag.test_a_pass_stopped_half_way_does_not_drop_again_at_once"),
    ("wsl-defrag", "so nothing more is done\"; return 1;", "so\"; return 0;", "Defrag.test_what_it_cannot_do_is_an_error_each_time"),
    ("wsl-defrag", '|| return "$unfinished"', "|| return 0", "Defrag.test_what_it_cannot_do_is_an_error_each_time"),
    ("wsl-defrag", " + 8 * w[14]", " + w[14]", "Defrag.test_a_larger_block_is_room_for_more"),
    ("wsl-defrag", " + 8 * w[16]", " + w[16]", "Defrag.test_a_larger_block_is_room_for_more"),
    ("wsl-defrag", "COMPACT_BELOW=48 ", "COMPACT_BELOW=8 ", "Defrag.test_every_failed_channel_would_have_been_acted_on"),
    ("wsl-defrag", "COMPACT_BELOW=48 ", "COMPACT_BELOW=3 ", "Defrag.test_replay_of_10_31"),
    ("wsl-defrag", "FREE < DROP_BELOW && ", "", "Defrag.test_a_compaction_that_helps_a_little_keeps_the_cache"),
    ("wsl-defrag", "! drop || ! compact;", "! drop;", "Defrag.test_the_cache_goes_only_when_compaction_was_not_enough"),
    ("wsl-defrag", " && t0 >= drop_after", "", "Defrag.test_a_drop_is_not_repeated_at_once"),
    ("wsl-defrag", "drop_after=$((NOW + DROP_RETRY * 100))", "drop_after=$((NOW + DROP_EVERY * 100))", "Defrag.test_a_drop_is_not_repeated_at_once"),
    ("wsl-defrag", '((t0 >= rest_until)) || return "$unfinished"', "", "Defrag.test_it_rests_after_a_long_pass"),
    ("wsl-defrag", "((zones > 0)) # nothing", "true # nothing", "Defrag.test_what_it_cannot_read_is_an_error_not_zero"),
    ("wsl-defrag", "|| rest_until=0 drop_after=0 unfinished=0", "|| true", "Defrag.test_a_damaged_state_file_does_not_stop_it"),
    ("bootstrap.sh", "| sha256sum -c --quiet --strict -) ||", "| cat >/dev/null) ||", "Bootstrap.test_a_changed_download_is_refused_whole"),
    ("bootstrap.sh", '[[ -L $1 ]] && stop "$1 is a link"', "", "Bootstrap.test_links_owners_and_open_modes_are_refused"),
    ("bootstrap.sh", '[[ $o == "$OWNER" ]] ||', "true ||", "Bootstrap.test_links_owners_and_open_modes_are_refused"),
    ("bootstrap.sh", "[[ ${m: -2:1} != [2367] && ", "[[ ", "Bootstrap.test_links_owners_and_open_modes_are_refused"),
    ("bootstrap.sh", '!= ??????????+* ]] ||', "!= x ]] ||", "Bootstrap.test_links_owners_and_open_modes_are_refused"),
    ("fleet-guard-update", ' or "system.posix_acl_access" in os.listxattr(path, follow_symlinks=False)', "", "Update.test_links_owners_and_open_modes_are_refused"),
    ("bootstrap.sh", " && ${m: -1} != [2367] ]]", " ]]", "Bootstrap.test_links_owners_and_open_modes_are_refused"),
    ("bootstrap.sh", 'install -m "$3" -T -- "$1" "$new"', 'head -c 9 "$1" >"$PREFIX$2"; install -m "$3" -T -- "$1" "$new"', "Bootstrap.test_stopped_anywhere_then_run_again_ends_the_same"),
    ("bootstrap.sh", 'rm -f -- "$PREFIX/run/wsl-defrag/last"', ":", "Bootstrap.test_a_pass_stopped_before_does_not_hold_up_the_paste"),
    ("bootstrap.sh", ' || stop "the memory timer is not running"', " || true", "Bootstrap.test_a_timer_that_does_not_run_is_not_ok"),
    ("bootstrap.sh", ' || stop "the memory timer is in, the guard update is not"', " || true", "Bootstrap.test_a_failed_guard_update_is_not_ok"),
    ("fleet-guard-update", "| sha256sum -c --quiet;", "| cat;", "Paste.test_the_line_runs_the_file_only_when_its_hash_is_right"),
    ("paste.sh", 'show("bootstrap.sh")', 'open(f"{repo}/fleet/root/bootstrap.sh", "rb").read()', "Paste.test_the_line"),
    ("fleet-guard-update", "$env:WSLENV=''; ", "", "Paste.test_the_line"),
    ("ci-root.sh", "${GITHUB_ACTIONS:-} != true || ", "", "CiOnly.test_it_refuses_a_persons_machine"),
    ("ci-root.sh", " || ${RUNNER_ENVIRONMENT:-} != github-hosted", "", "CiOnly.test_it_refuses_a_persons_machine"),
    ("ci-root.sh", " || grep -qi microsoft /proc/version", "", "CiOnly.test_it_refuses_a_persons_machine"),
    ("ci-served.sh", "${url#https://raw.githubusercontent.com/ajbarea/klepsydra/}", "${url#*/ajbarea/klepsydra/}", "CiFiles.test_only_the_tested_commit_is_there"),
    ("ci-lib.sh", "5[0-9][0-9] ]]", "[45][0-9][0-9] ]]", "CiWords.test_only_githubs_own_fault_is_let_through"),
    ("ci-lib.sh", "  (($#)) || return 1\n", "", "CiWords.test_only_githubs_own_fault_is_let_through"),
    ("ci-lib.sh", "  [[ $STATUS == 000 || $STATUS == [45]* ]]\n", "", "CiWords.test_a_file_that_came_is_no_outage"),
    ("ci-lib.sh", "lines='^(FAILED|curl): '", ":", "CiWords.test_the_installers_own_download"),
    ("ci-lib.sh", "|expected (flush after ref listing|'packfile')", "", "CiWords.test_git_gets_one_answer_and_not_the_next"),
    ("ci-lib.sh", '  github_down "${statuses[@]}" || {', "  true || {", "CiWords.test_the_tries"),
    ("ci-lib.sh", "for wait in 60 120 0; do", "for wait in 60 0; do", "CiWords.test_the_tries"),
    ("ci-lib.sh", '    lost "$log" "$url" || {', '    lost "$log" "$url" || true || {', "CiWords.test_the_tries"),
    # The checkout, not main: what a session wrote there would be installed.
    ("fleet-guard-update", "        check_guard(files)\n", "        files = {n: open(f'{os.environ_cwd}/fleet/guard/{n}', 'rb').read() for n in files}\n        check_guard(files)\n", "Update.test_nothing_fetched_or_near_is_run"),
    ("fleet-guard-update", 'compile(data, name, "exec", dont_inherit=True)', 'exec(compile(data, name, "exec", dont_inherit=True), {"__name__": "x"})', "Update.test_nothing_fetched_or_near_is_run"),
    ("fleet-guard-update", "    os.environ.clear()\n", "", "Update.test_no_variable_is_left"),
    ("fleet-guard-update", "    if stat.S_ISLNK(s.st_mode):", "    if False:", "Update.test_links_owners_and_open_modes_are_refused"),
    ("fleet-guard-update", "if s.st_uid != OWNER:", "if False:", "Update.test_links_owners_and_open_modes_are_refused"),
    ("fleet-guard-update", "s.st_mode & 0o022 or", "s.st_mode & 0o002 or", "Update.test_links_owners_and_open_modes_are_refused"),
    ("fleet-guard-update", "s.st_mode & 0o022 or", "s.st_mode & 0o020 or", "Update.test_links_owners_and_open_modes_are_refused"),
    ("fleet-guard-update", 'mode not in ("100644", "100755")', "False", "Update.test_what_does_not_read_as_it_should"),
    ("fleet-guard-update", "        check_guard(files)\n", "", "Update.test_what_does_not_read_as_it_should"),
    ("fleet-guard-update", '        check_list(got["fleet/root/fleet-guard-update"], paste)', "", "Update.test_a_guard_of_other_files_needs_a_new_paste"),
    ("fleet-guard-update", 'dict(found) != {"CODE": CODE, "ENTRY": ENTRY}', 'dict(found)["CODE"] != CODE',
     "Update.test_a_guard_of_other_files_needs_a_new_paste"),
    ("fleet-guard-update", 'and old not in git(repo, "rev-list", sha).decode().split()', "and False", "Update.test_older_than_the_installed_one"),
    ("fleet-guard-update", "int(size) > MAX_FILE", "False", "Update.test_a_file_past_the_limit"),
    ("fleet-guard-update", "resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FETCH, MAX_FETCH))", "None", "Update.test_a_file_past_the_limit"),
    ("fleet-guard-update", "timeout=TIMEOUT", "timeout=15", "Update.test_a_silent_server_is_given_up_on"),
    ("fleet-guard-update", "PycInvalidationMode.CHECKED_HASH", "PycInvalidationMode.TIMESTAMP", "Update.test_first_install_and_the_hook_runs"),
    ("fleet-guard-update", "        swap(new, lib)\n", "        shutil.rmtree(lib); os.rename(new, lib)\n", "Update.test_stopped_at_any_step_leaves_a_whole_guard"),
    ("fleet-guard-update", "fcntl.LOCK_EX | fcntl.LOCK_NB", "fcntl.LOCK_UN", "Update.test_two_at_once"),
    ("fleet-guard-update", "        if not same:\n", "        if False:\n", "Update.test_root_code_behind_main_is_named_not_installed"),
)


def mutate():
    def one(m):
        name, old, new, test = m
        with tempfile.TemporaryDirectory(prefix="root-mutant.") as d:
            shutil.copytree(REPO / "fleet/root", Path(d, "root"))
            p = Path(d, "root", name)
            text = p.read_text()
            if text.count(old) != 1:
                return f"STALE    {name}: {old!r} is there {text.count(old)} times"
            p.write_text(text.replace(old, new.replace("os.environ_cwd", "CWD")))
            r = subprocess.run([sys.executable, "-I", "-B", __file__, test], env={**os.environ, "ROOT_HELPERS_DIR": f"{d}/root"},
                               capture_output=True, text=True)
            if r.returncode and not re.search(r"^FAIL:", r.stderr, re.M):  # it crashed, which proves nothing
                return f"BROKEN   {name}: {old!r}: {r.stderr[-300:]}"
            return f"SURVIVED {name}: {old!r} -> {new!r} under {test}" if r.returncode == 0 else None

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        bad = [x for x in pool.map(one, MUTANTS) if x]
    print("\n".join([*bad, f"{len(MUTANTS) - len(bad)} of {len(MUTANTS)} broken copies caught"]))
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write_sums()
    elif sys.argv[1:] == ["--mutate"]:
        sys.exit(mutate())
    else:
        unittest.main()
