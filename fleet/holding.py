"""holding.py: the folder `fleet tidy` moves things to instead of deleting them, and the way back.

    entry = hold(path, under, why)   move PATH, which must stand directly in UNDER, into holding
    put_back(entry_id)               move it back exactly where it was, over nothing
    entries()                        what is held, oldest first

One folder a day in $FLEET_STATE/holding, one folder an item in it:

    2026-12-24/153012-a3f9c1/record.json     where it came from, when, why; on disk before any move
                             item            the thing itself, whole: this name appears only then
                             partial         a copy between drives that is not finished or checked
                             manifest.json   that copy's files, checksums and metadata

On one drive the move is one rename, so contents, permissions, times and links stay as they are.
Between drives it is a copy, checked file by file against the original, and only then does the
original go: first renamed aside, then file by file, each only while it is still the one copied.
Whether something is held is read from the disk (`item` is there or not), never from a state
someone wrote down, so a crash at any step leaves the original, a whole held item, or both.

Refused means nothing changed; a writer that comes at the last moment can make a folder leave its
place for an instant and come back. Unfinished means a checked copy is held and part of the original is
still beside its old place. No code here deletes a held item: the 14 days are a date to read.
"""

# research(2026-12): the record goes to disk first and a second item never replaces the first
# (https://specifications.freedesktop.org/trash/1.0); RENAME_NOREPLACE, which needs the file
# system's support and which /mnt/c answers with EINVAL
# (https://man7.org/linux/man-pages/man2/rename.2.html); shutil.move loses owner, ACLs and hard
# links between drives without a word (https://docs.python.org/3/library/shutil.html).

from __future__ import annotations

import contextlib
import ctypes
import datetime as dt
import errno
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import signal
import stat
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.append(
    str(Path(__file__).resolve().parent)
)  # -I leaves it out; last, as this folder has a trace.py too
import applog  # noqa: E402

KEEP_DAYS = 14
RESERVE = 2 << 30  # bytes a copy into holding must leave free on that drive
CHUNK = 1 << 20
# Never through a link, and never waiting at a pipe put in a file's place.
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
ID = re.compile(r"\d{4}-\d\d-\d\d/\d{6}-[0-9a-f]{6}")

log = logging.getLogger("fleet::tidy")


class Refused(Exception):
    """Nothing changed; the message says why."""


class Unfinished(Exception):
    """A checked copy is held, and part of the original is still on its drive."""


def state_dir() -> Path:
    """FLEET_STATE, where an empty value is unset, as in lib.sh."""
    return Path(
        os.environ.get("FLEET_STATE") or Path.home() / ".local/state/fleet-orchestrator"
    )


def shown(text: object) -> str:
    """TEXT for a terminal: a control character or a byte that is no UTF-8 shows as its code."""
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape", "surrogatepass").decode()
        for c in str(text)
    )


def said(exc: OSError) -> str:
    return exc.strerror or str(exc)


def reason(exc: OSError | Refused, path: Path) -> str:
    """Why EXC stopped the move of PATH, with the very file it met when the system named one."""
    if isinstance(exc, Refused):
        return str(exc)
    at = os.fsdecode(exc.filename) if exc.filename else str(path)
    return f"{path}: {said(exc)}" + (f" at {at}" if at != str(path) else "")


# --- the holding folder ----------------------------------------------------------------------


def holding_root(make: bool = False) -> Path:
    return private("holding", make)


def private(name: str, make: bool = False) -> Path:
    """NAME in the state folder: a real folder of this user's that no one else can read."""
    state = Path(os.path.realpath(state_dir()))
    if not state.is_dir():
        raise Refused(f"the fleet's state folder {state} is not there")
    root = state / name
    if make:
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise Refused(f"{root}: {said(exc)}") from None
    try:
        st = root.lstat()
    except FileNotFoundError:
        return root
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise Refused(f"{root} is not a folder of yours")
    if make and st.st_mode & 0o077:
        os.chmod(root, 0o700)  # what it holds may have been private
    return root


@contextlib.contextmanager
def locked(root: Path) -> Iterator[None]:
    """One move at a time: a second run is refused, never queued behind a long copy."""
    try:
        fd = os.open(root / ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError as exc:
        raise Refused(f"{root}: {said(exc)}") from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("another fleet tidy is moving something; try again") from None
        yield
    finally:
        os.close(fd)


def fsync_dir(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path: Path, data: object) -> None:
    """DATA at PATH, whole and on disk, or the old file unchanged."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)  # ASCII, so a name that is not UTF-8 comes back as its own bytes
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fsync_dir(path.parent)


@dataclass
class Entry:
    """One folder in holding. What it holds is read from the disk each time."""

    id: str
    folder: Path
    record: dict
    error: str = ""  # why its record cannot be read

    @property
    def item(self) -> Path:
        return self.folder / "item"

    @property
    def partial(self) -> Path:
        return self.folder / "partial"

    @property
    def origin(self) -> Path:
        return Path(self.record["from"])

    @property
    def held(self) -> bool:
        """An item to put back. One whose record cannot be read is said apart: see `error`."""
        return (
            not self.error
            and os.path.lexists(self.item)
            and "put_back" not in self.record
        )

    @property
    def aside(self) -> Path | None:
        """What is left of an original whose removal stopped part-way."""
        name = self.record.get("aside")
        return Path(name) if name and os.path.lexists(name) else None

    @property
    def temps(self) -> list[Path]:
        """The part copies of undos that were killed."""
        return [Path(t) for t in self.record.get("temps", []) if os.path.lexists(t)]

    def save(self) -> None:
        write_json(self.folder / "record.json", self.record)


def read_entry(root: Path, entry_id: str) -> Entry:
    folder = root / entry_id
    try:
        record = json.loads((folder / "record.json").read_text(encoding="utf-8"))
        at, until = float(record["at"]), float(record["until"])
        dt.datetime.fromtimestamp(until)
        if not (os.path.isabs(record["from"]) and at <= until):
            raise ValueError("it names no place to go back to")
        if not all(isinstance(p, str) for p in [record.get("aside", ""), *record.get("temps", [])]):
            raise ValueError("its aside or a temp is no path")
        if not all(isinstance(m, int) for m in record.get("above", [])):
            raise ValueError("the modes of the folders above are no numbers")
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        return Entry(entry_id, folder, {}, f"{type(exc).__name__}: {exc}"[:200])
    return Entry(entry_id, folder, record)


def entries() -> list[Entry]:
    root = holding_root()
    if not root.is_dir():
        return []
    found = [f"{d.parent.name}/{d.name}" for d in root.glob("*/*") if begun(d)]
    listed = [read_entry(root, i) for i in sorted(found) if ID.fullmatch(i)]
    return [e for e in listed if not e.error or begun(e.folder)]  # one may have gone meanwhile


def begun(folder: Path) -> bool:
    """FOLDER has a record or more. Without one it was made just before a kill, and nothing had
    moved; or a refused hold is dropping it now."""
    try:
        return bool({p.name for p in folder.iterdir()} - {"record.json.tmp"})
    except (FileNotFoundError, NotADirectoryError):
        return False


def new_entry(root: Path, path: Path, why: str, now: float) -> Entry:
    when = dt.datetime.fromtimestamp(now)
    day = root / f"{when:%Y-%m-%d}"
    day.mkdir(mode=0o700, exist_ok=True)
    folder = day / f"{when:%H%M%S}-{secrets.token_hex(3)}"
    folder.mkdir(mode=0o700)  # a taken name raises: no item ever joins another's folder
    fsync_dir(day)
    fsync_dir(root)
    record = {
        "v": 1,
        "from": str(path),
        "at": now,
        "until": now + KEEP_DAYS * 86400,
        "why": why,
        # The modes of the folders above, nearest first, for an undo that must make them again.
        "above": [stat.S_IMODE(p.stat().st_mode) for p in path.parents],
    }
    return Entry(f"{day.name}/{folder.name}", folder, record)


# --- what may be moved -----------------------------------------------------------------------


def mount_points() -> list[str]:
    try:
        rows = Path("/proc/self/mountinfo").read_text(errors="surrogateescape")
    except OSError as exc:
        raise Refused(f"cannot read which drives are mounted: {said(exc)}") from None
    return [
        re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), row.split(" ")[4])
        for row in rows.splitlines()
    ]


def inside(path: str, folder: str) -> bool:
    """PATH is FOLDER or stands somewhere in it."""
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def tied_to_git(top: Path) -> str:
    """Why git would lose track of something if the folder TOP moved, or "". A linked worktree and
    its repository name each other by path, and git prunes the records of one it cannot find, so
    neither may move by itself, however deep in TOP it stands."""
    if os.path.lexists(top / ".git"):
        return f"{top} is a git checkout"
    todo = [str(top)]
    while todo:
        folder = todo.pop()
        with os.scandir(folder) as it:
            inner = {e.name: e.is_dir(follow_symlinks=False) for e in it}
        if inner.get(".git") is False:
            return f"{folder} is a git worktree"
        if {"HEAD", "objects", "worktrees"} <= inner.keys() and os.listdir(f"{folder}/worktrees"):
            return f"{folder} is a git repository with worktrees"
        todo += [f"{folder}/{name}" for name, is_dir in inner.items() if is_dir]
    return ""


def check_movable(path: Path, under: Path, root: Path) -> os.stat_result:
    """PATH's own lstat, once nothing about where it stands forbids moving it."""
    p = str(path)
    if not os.path.isabs(p) or os.path.normpath(p) != p or "\0" in p:
        raise Refused(f"{p!r} is not a plain absolute path")
    if path.parent != under or path == under:
        raise Refused(f"{p} does not stand directly in {under}")
    if os.path.realpath(under) != str(under):
        raise Refused(f"{p} is reached through a link")
    try:
        st = path.lstat()
    except OSError as exc:
        raise Refused(f"{p}: {said(exc)}") from None
    if not (
        stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)
    ):
        raise Refused(f"{p} is no file, folder or link")
    if inside(p, str(root)):
        raise Refused(f"{p} is in the holding folder already")
    try:
        here = os.getcwd()
    except OSError:
        here = "/"
    for keep, what in (
        (str(root), "the holding folder"),
        (os.path.realpath(Path.home()), "your home folder"),
        (os.path.realpath(here), "the folder this command runs in"),
    ):
        if stat.S_ISDIR(st.st_mode) and inside(keep, p):
            raise Refused(f"{p} holds {what}")
    if any(inside(m, p) for m in mount_points()):
        raise Refused(f"a drive is mounted at {p} or inside it")
    if stat.S_ISDIR(st.st_mode):
        try:
            tied = tied_to_git(path)
        except OSError as exc:
            raise Refused(reason(exc, path)) from None
        if tied:
            raise Refused(f"{tied}: git has to move it, or its links break")
    return st


# --- moving on one drive ---------------------------------------------------------------------

AT_FDCWD, RENAME_NOREPLACE = -100, 1
_libc = ctypes.CDLL(None, use_errno=True)


def rename_new(old: Path, new: Path) -> None:
    """Rename OLD to NEW, never over anything: FileExistsError when NEW is there."""
    call = getattr(_libc, "renameat2", None)
    code = errno.ENOSYS
    if call is not None:
        a, b = os.fsencode(old), os.fsencode(new)
        if call(AT_FDCWD, a, AT_FDCWD, b, RENAME_NOREPLACE) == 0:
            return
        code = ctypes.get_errno()
    if code not in (errno.EINVAL, errno.ENOSYS):
        raise OSError(code, os.strerror(code), str(old), None, str(new))
    # /mnt/c knows no RENAME_NOREPLACE.
    if stat.S_ISDIR(old.lstat().st_mode):
        if os.path.lexists(new):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(new))
        # Fails on a file or a folder that holds anything; one made just now and still empty is
        # all it could replace. Making the name first would leave it behind on a kill.
        os.rename(old, new)
        return
    # OLD is a name only this run knows, so nobody saves a new version under it in between.
    os.link(old, new, follow_symlinks=False)
    try:
        old.unlink()
    except OSError:
        with contextlib.suppress(OSError):
            if os.path.samestat(new.lstat(), old.lstat()):  # not a version saved since
                new.unlink()
        raise


def rename_private(old: Path, new: Path) -> None:
    """Rename OLD to NEW, a name in holding or a random one of this run, that nobody else makes.
    One step on every drive, and it moves whatever stands at OLD at that moment."""
    if os.path.lexists(new):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(new))
    os.rename(old, new)


# --- copying between drives ------------------------------------------------------------------


@dataclass
class Node:
    """One file, folder or link of a tree: what a copy must match, and how to know it again."""

    kind: str  # dir | file | link
    mode: int
    uid: int
    gid: int
    mtime_ns: int
    size: int = 0  # a file's
    target: str = ""  # a link's
    twin: str = ""  # the first name of the same file in the tree, for a hard link
    xattrs: dict[str, str] | None = None
    sha256: str = ""
    seen: tuple[int, ...] = ()  # device, inode, change time: this very file, untouched

    def saved(self) -> dict:
        return {k: v for k, v in vars(self).items() if k != "seen"}


Tree = dict[str, Node]  # by path in the tree, "" the top; a folder comes before what it holds


def read_xattrs(path: Path) -> dict[str, str]:
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except OSError as exc:
        if exc.errno in (errno.ENOTSUP, errno.ENODATA):
            return {}
        raise
    return {
        n: os.getxattr(path, n, follow_symlinks=False).hex() for n in sorted(names)
    }


def scan(top: Path) -> Tree:
    """Every file, folder and link in TOP, without following any. Raises on whatever a copy could
    not bring back: an unreadable folder, a device or socket, another drive, a file that is also
    known by a name outside TOP."""
    tree: Tree = {}
    names: dict[tuple[int, int], list[str]] = {}
    links: dict[tuple[int, int], int] = {}
    dev = top.lstat().st_dev
    stack = [""]
    while stack:
        rel = stack.pop()
        path = top / rel if rel else top
        st = path.lstat()
        if st.st_dev != dev:
            raise Refused(f"{path} is on another drive than {top}")
        node = Node(
            "",
            stat.S_IMODE(st.st_mode),
            st.st_uid,
            st.st_gid,
            st.st_mtime_ns,
            xattrs=read_xattrs(path),
            seen=(st.st_dev, st.st_ino, st.st_ctime_ns),
        )
        if stat.S_ISDIR(st.st_mode):
            node.kind = "dir"
            with os.scandir(path) as it:
                inner = sorted((e.name for e in it), reverse=True)
            stack += [f"{rel}/{n}" if rel else n for n in inner]
        elif stat.S_ISREG(st.st_mode):
            node.kind, node.size = "file", st.st_size
            if st.st_nlink > 1:
                key = (st.st_dev, st.st_ino)
                names.setdefault(key, []).append(rel)
                node.twin, links[key] = names[key][0], st.st_nlink
        elif stat.S_ISLNK(st.st_mode):
            node.kind, node.target = "link", os.readlink(path)
        else:
            raise Refused(f"{path} is no file, folder or link")
        tree[rel] = node
    for key, count in links.items():
        if len(names[key]) != count:
            raise Refused(
                f"{top / names[key][0]} is also a file outside {top} (a hard link), "
                "and a copy would part them"
            )
    return tree


def read_file(path: Path, node: Node, out: int | None = None) -> str:
    """The SHA-256 of the file NODE saw at PATH, its bytes written to OUT on the way."""
    fd = os.open(path, READ)
    try:
        st = os.fstat(fd)
        if (st.st_dev, st.st_ino, st.st_ctime_ns) != node.seen:
            raise Refused(f"{path} changed while it was copied")
        # Bytes from the drive, not from the memory a copy just went through.
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        digest, total = hashlib.sha256(), 0
        while chunk := os.read(fd, CHUNK):
            digest.update(chunk)
            total += len(chunk)
            view = memoryview(chunk)
            if out is not None and chunk.count(0) == len(chunk):
                os.lseek(out, len(chunk), os.SEEK_CUR)  # a hole stays one
                continue
            while out is not None and view:
                view = view[os.write(out, view) :]
        if out is not None:
            os.ftruncate(out, total)
        if total != node.size:
            raise Refused(f"{path} changed while it was copied")
        return digest.hexdigest()
    finally:
        os.close(fd)


def dress(path: Path, node: Node) -> None:
    """NODE's owner, attributes, permissions and time on the copy at PATH, in an order in which
    none undoes another: a new owner clears bits, and a read-only file takes no attribute."""
    st = path.lstat()
    if (st.st_uid, st.st_gid) != (node.uid, node.gid):
        os.chown(path, node.uid, node.gid, follow_symlinks=False)
    want = node.xattrs or {}
    for name in read_xattrs(path).keys() - want.keys():  # an ACL the folder above gave it
        os.removexattr(path, name, follow_symlinks=False)
    # An ACL can take away the right to write the rest, so the user's own come first.
    for name in sorted(want, key=lambda n: not n.startswith("user.")):
        os.setxattr(path, name, bytes.fromhex(want[name]), follow_symlinks=False)
    if node.kind != "link":
        os.chmod(path, node.mode)
    os.utime(path, ns=(node.mtime_ns, node.mtime_ns), follow_symlinks=False)


def flush_drive(folder: Path) -> None:
    """Everything written to FOLDER's drive is on it when this returns."""
    call = getattr(_libc, "syncfs", None)
    if call is None:
        os.sync()
        return
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if call(fd) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(folder))
    finally:
        os.close(fd)


def copy_tree(src: Path, dst: Path, tree: Tree) -> None:
    """Copy TREE, as scan(SRC) saw it, to DST, which must not exist; each file's checksum, of the
    bytes read from SRC, goes into TREE."""
    for rel, node in tree.items():
        a, b = (src / rel, dst / rel) if rel else (src, dst)
        if node.kind == "dir":
            b.mkdir(mode=0o700)
        elif node.kind == "link":
            os.symlink(node.target, b)
        elif node.twin and node.twin != rel:
            os.link(dst / node.twin, b, follow_symlinks=False)
            node.sha256 = tree[node.twin].sha256
        else:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            out = os.open(b, flags, 0o600)
            try:
                node.sha256 = read_file(a, node, out)
            finally:
                os.close(out)
    for rel in reversed(tree):  # what a folder holds first, or its time would move again
        if tree[rel].twin in ("", rel):  # another name of a file is that file
            dress(dst / rel if rel else dst, tree[rel])
    flush_drive(dst.parent)


def checksums(top: Path, tree: Tree) -> None:
    for rel, node in tree.items():
        if node.kind == "file":
            twin = node.twin if node.twin and node.twin != rel else ""
            node.sha256 = (
                tree[twin].sha256
                if twin
                else read_file(top / rel if rel else top, node)
            )


def difference(
    want: Tree, got: Tree, grain_ns: int = 1, checksum: bool = True
) -> str:
    """What GOT lacks or has changed of WANT, or "". Times are compared in steps of GRAIN_NS, and
    contents by CHECKSUM only when both trees have theirs."""
    if want.keys() != got.keys():
        rel = min(want.keys() ^ got.keys())
        return f"{rel or 'the top'} is {'missing' if rel in want else 'new'}"
    for rel, a in want.items():
        b = got[rel]
        for field, x in a.saved().items():
            if field == "sha256" and not checksum:
                continue
            y = getattr(b, field)
            if field == "mtime_ns":
                x, y = x // grain_ns, y // grain_ns
            if x != y:
                return f"{rel or 'the top'}: its {field} is {y!r}, not {x!r}"
    return ""


def untouched(before: Tree, after: Tree, moved: bool = False) -> str:
    """What changed in a tree between two scans, or "". A rename of the top (MOVED) changes the
    top's own change time and nothing else."""
    changed = difference(before, after, checksum=False)
    if changed:
        return changed
    for rel, a in before.items():
        keep = 2 if moved and rel == "" else 3
        if a.seen[:keep] != after[rel].seen[:keep]:
            return f"{rel or 'the top'} was written to"
    return ""


def discard_copy(entry: Entry) -> None:
    """Delete the copy in ENTRY. It loses the name `item` first, so that a kill on the way leaves
    nothing that looks whole."""
    if os.path.lexists(entry.item):
        rename_private(entry.item, entry.partial)
    discard(entry.partial)


def discard(copy: Path) -> None:
    """Delete an unfinished copy this run made itself, never anything that was moved."""
    if not os.path.lexists(copy):
        return
    if copy.is_symlink() or not copy.is_dir():
        copy.unlink()
        return
    for folder, _, _ in os.walk(copy):
        os.chmod(folder, 0o700)
    shutil.rmtree(copy)


def lease(fd: int, name: str) -> bool:
    """Ask the kernel for a read lease on FD, which it grants only while nobody has the file open
    for writing; whoever opens it for writing then waits until FD is closed
    (https://man7.org/linux/man-pages/man2/F_SETLEASE.2const.html). False on a drive that knows
    no leases, such as /mnt/c, where nobody can tell. Refused when somebody is writing."""
    try:
        # The kernel's notice of a waiting writer. The default one, SIGIO, would end the process;
        # a process that does not ask for SIGURG never sees it.
        fcntl.fcntl(fd, fcntl.F_SETSIG, signal.SIGURG)
        fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_RDLCK)
    except OSError as exc:
        if exc.errno in (errno.EINVAL, errno.ENOTSUP):
            return False
        why = "is open for writing" if exc.errno == errno.EAGAIN else f"gives no lease: {said(exc)}"
        raise Refused(f"{name} {why}") from None
    return True


def in_use(top: Path, tree: Tree) -> None:
    """Refused when some program has a file of TREE at TOP open for writing: what it writes next
    would go to the original and not to the copy. Windows programs are not seen."""
    for rel, node in tree.items():
        if node.kind == "file":
            fd = os.open(top / rel if rel else top, READ)
            try:
                lease(fd, rel or str(top))
            finally:
                os.close(fd)


def digest_of(fd: int) -> str:
    """The SHA-256 of the open file FD, from its start."""
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    while chunk := os.read(fd, CHUNK):
        digest.update(chunk)
    return digest.hexdigest()


@contextlib.contextmanager
def taken(path: Path, node: Node, aside: Path) -> Iterator[Path]:
    """PATH under a private name beside it, if it is the very one NODE saw copied. A save by rename
    can land on a name at any moment, so the name is emptied first and what stood there looked at
    then: a save before that is seen, and one after it is a new file that stays. On any error it
    goes back to its name, unless something newer has that. A lone file already stands at ASIDE, the
    private name its record holds: a second one would be named nowhere after a kill."""
    away = path
    if path != aside:
        away = path.with_name(f".fleet-tidy-{secrets.token_hex(6)}")
        rename_private(path, away)
    try:
        st = away.lstat()
        # Not its change time: this rename, and deleting another name of a hard link, move that.
        if (st.st_dev, st.st_ino, st.st_mtime_ns) != (*node.seen[:2], node.mtime_ns):
            raise OSError(errno.EBUSY, "it changed after it was copied", str(path))
        yield away
    except BaseException as exc:
        if away != path:
            try:
                rename_new(away, path)
            except OSError as back:
                if isinstance(exc, OSError) and os.path.lexists(away):
                    newer = isinstance(back, FileExistsError)
                    since = "and again since" if newer else f"and cannot go back ({said(back)})"
                    what = f"{exc.strerror}, {since}: the one before is at {away}"
                    raise OSError(exc.errno, what, str(path)) from None
        raise


def remove_file(path: Path, node: Node, aside: Path) -> None:
    """Delete the original file at PATH, in ASIDE, if it is still the very one NODE saw copied and
    nobody is writing to it. A writer that comes meanwhile waits at the lease, and is seen."""
    fd = os.open(path, READ)
    try:
        leased = lease(fd, str(path))
        # A write through a memory map need not move a memory drive's times, so its contents too.
        if digest_of(fd) != node.sha256:
            raise OSError(errno.EBUSY, "it changed after it was copied", str(path))
        if not leased:  # /mnt/c cannot find a file under its new name while it is open here
            os.close(fd)
            fd = -1
        with taken(path, node, aside) as away:
            # Last, as nobody finds it by the name it had any more. One that found it before and comes to
            # the lease only after this line is missed: see hold().
            if leased and fcntl.fcntl(fd, fcntl.F_GETLEASE) != fcntl.F_RDLCK:
                raise OSError(errno.EBUSY, "a program is opening it for writing", str(path))
            away.unlink()
    finally:
        if fd >= 0:
            os.close(fd)


def open_folder(path: Path, mode: int) -> None:
    """chmod on the folder PATH itself, never through a link put in its place."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def remove_original(aside: Path, tree: Tree) -> None:
    """Delete the original at ASIDE file by file, each only while it is the very file that was
    copied and checked. A file that came later keeps its folder, and the error names it."""
    for rel, node in tree.items():
        if node.kind == "dir" and node.mode & 0o700 != 0o700:
            open_folder(aside / rel if rel else aside, node.mode | 0o700)
    for rel in reversed(tree):
        node, path = tree[rel], aside / rel if rel else aside
        if node.kind == "dir":
            path.rmdir()  # refuses a folder that holds anything
            continue
        if node.kind == "file":
            remove_file(path, node, aside)
            continue
        with taken(path, node, aside) as away:  # a link cannot be edited, only replaced
            away.unlink()


def hold_copy(entry: Entry, path: Path) -> None:
    """Hold PATH, which is on another drive: copy, check, and only then remove the original."""
    try:
        tree = scan(path)
        need = sum(n.size for n in tree.values())
        free = shutil.disk_usage(entry.folder).free
        if need + RESERVE > free:
            raise Refused(
                f"{path} needs {need >> 20} MB in holding, and {free >> 20} MB are free there"
            )
        copy_tree(path, entry.partial, tree)
        copied = scan(entry.partial)
        checksums(entry.partial, copied)
        wrong = difference(tree, copied)
        if wrong:
            raise Refused(f"the copy of {path} does not match it: {wrong}")
        wrong = untouched(tree, scan(path))
        if wrong:
            raise Refused(f"{path} changed while it was copied: {wrong}")
        in_use(path, tree)  # before it steps aside, so that a refusal never moves it
        write_json(
            entry.folder / "manifest.json", {r: n.saved() for r, n in tree.items()}
        )
        aside = path.with_name(f".fleet-tidy-{entry.folder.name}")
        entry.record["aside"] = str(aside)
        entry.save()
        rename_private(entry.partial, entry.item)
        fsync_dir(entry.folder)
        rename_private(path, aside)
    except BaseException:
        # Something at PATH is the original only if none stepped aside.
        if os.path.lexists(path) and not entry.aside:
            discard_copy(entry)
        raise
    try:
        wrong = untouched(tree, scan(aside), moved=True)
        if wrong:
            raise Refused(wrong)
        if any(inside(m, str(aside)) for m in mount_points()):
            raise Refused("a drive was mounted inside it")
        in_use(aside, tree)
    except (OSError, Refused) as exc:
        try:
            rename_new(aside, path)
        except OSError as back:
            raise Unfinished(
                f"{path} changed as it was moved ({exc}) and could not go back "
                f"({said(back)}): it is whole at {aside}"
            ) from None
        discard_copy(entry)
        raise Refused(f"{path} changed while it was copied: {exc}") from None
    try:
        remove_original(aside, tree)
    except (OSError, Refused) as exc:
        raise Unfinished(
            f"{path} is held as {entry.id}, copied and checked, but part of the original is "
            f"left at {aside}: {reason(exc, aside)}"
        ) from None


# --- the two moves ---------------------------------------------------------------------------


def forget(entry: Entry) -> None:
    """Drop the folder of an item that never moved. One that holds an item, or a copy that could
    not be cleared away, or knows where the original stepped aside to, keeps its record."""
    if os.path.lexists(entry.item) or os.path.lexists(entry.partial) or entry.aside:
        return
    # The record last: without it, a kill here would leave a folder nobody can read.
    for name in ("manifest.json.tmp", "manifest.json", "record.json.tmp", "record.json"):
        with contextlib.suppress(OSError):  # what is left is listed; why it was refused matters more
            (entry.folder / name).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        entry.folder.rmdir()


def hold(path: Path, under: Path, why: str, now: float | None = None) -> Entry:
    """Move PATH, which stands directly in UNDER, into holding for KEEP_DAYS days. A file that
    appears in it meanwhile moves with it on one drive, and stops the move between drives. So does
    a program that has a file in it open for writing, but for two gaps: one that opens a file in
    the very instant of its removal, and anything on /mnt/c, where nobody can tell."""
    path, under = Path(path), Path(under)
    root = holding_root(make=True)
    with locked(root):
        check_movable(path, under, root)
        try:
            entry = new_entry(root, path, why, time.time() if now is None else now)
        except OSError as exc:
            raise Refused(reason(exc, path)) from None
        how = "rename"
        try:
            entry.save()
            try:
                rename_private(path, entry.item)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                how = "copy"
                hold_copy(entry, path)
        except Unfinished as exc:
            applog.event(
                log, logging.ERROR, "tidy.unfinished", str(exc), id=entry.id, path=str(path)
            )
            raise
        except BaseException as exc:
            forget(entry)
            if not isinstance(exc, (OSError, Refused)):
                raise
            why_not = reason(exc, path)
            if os.path.lexists(entry.folder / "record.json"):  # it moved away meanwhile
                why_not += f"; what was copied of it is in {entry.folder}"
            applog.event(log, logging.WARNING, "tidy.refused", why_not, path=str(path))
            raise Refused(why_not) from None
        for folder in (entry.folder, under):
            with contextlib.suppress(OSError):
                fsync_dir(folder)
    applog.event(
        log, logging.INFO, "tidy.held", f"{path} is held for {KEEP_DAYS} days",
        id=entry.id, path=str(path), why=why, how=how,
    )  # fmt: skip
    return entry


def time_grain(probe: Path) -> int:
    """The finest step in which a drive keeps a time set on a file, in nanoseconds: 1 on Linux
    drives, a second on /mnt/c. Asked with a file at PROBE, a free name there."""
    os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        want = 1_700_000_001_234_567_891
        os.utime(probe, ns=(want, want))
        got = probe.lstat().st_mtime_ns
    finally:
        probe.unlink()
    for grain in (1, 100, 1000, 10**6, 10**7, 10**9, 2 * 10**9):  # 10 ms exFAT, 2 s FAT
        if got == want // grain * grain:
            return grain
    raise Refused(f"{probe.parent}'s drive keeps no times that can be put back")


def put_back_copy(entry: Entry, origin: Path) -> str:
    """Copy the held item to ORIGIN on its own drive, checked, then name it in one step. The held
    copy stays. Returns a note on what that drive cannot keep, or ""."""
    tree = scan(entry.item)
    manifest = entry.folder / "manifest.json"
    if manifest.exists():
        checksums(entry.item, tree)
        try:
            kept = json.loads(manifest.read_text(encoding="utf-8"))
            was = {r: Node(**n) for r, n in kept.items()}
        except (ValueError, TypeError, AttributeError) as exc:
            raise Refused(f"the list of what was copied, {manifest}, is damaged: {exc}") from None
        wrong = difference(was, tree)
        if wrong:
            raise Refused(f"the held copy at {entry.item} changed in holding: {wrong}")
    tail = f"{entry.folder.name}-{secrets.token_hex(2)}"
    temp = origin.with_name(f".fleet-tidy-undo-{tail}")
    entry.record["temps"] = [str(t) for t in (*entry.temps, temp)]
    entry.save()  # so that a kill leaves no part copy that nothing names
    grain = time_grain(temp)
    try:
        copy_tree(entry.item, temp, tree)
        copied = scan(temp)
        checksums(temp, copied)
        wrong = difference(tree, copied, grain)
        if wrong:
            raise Refused(f"the copy for {origin} does not match what is held: {wrong}")
        rename_new(temp, origin)
    except BaseException:
        discard(temp)
        raise
    finer = any(n.mtime_ns % grain for n in tree.values())
    cut = f"its times are cut to steps of {grain / 1e9:g} s, the finest that drive keeps; "
    return (cut if finer else "") + f"the held copy stays at {entry.item}"


def put_back(entry_id: str, now: float | None = None) -> tuple[Entry, str]:
    """Move a held item back to where it was. Whatever stands there now, newer or not, is never
    touched: the item then stays held. Returns the entry and a note, or ""."""
    if not ID.fullmatch(entry_id):
        raise Refused(f"{entry_id!r} is no id; `fleet tidy held` lists them")
    root = holding_root()
    if not (root / entry_id).is_dir():
        raise Refused(f"nothing is held as {entry_id}")
    with locked(root):
        entry = read_entry(root, entry_id)
        if entry.error:
            raise Refused(
                f"the record of {entry_id} cannot be read ({entry.error}); "
                f"what it holds is in {entry.folder}"
            )
        origin = entry.origin
        if not os.path.lexists(entry.item):
            raise Refused(f"{entry_id} holds nothing now: {origin} went back or never left")
        if os.path.lexists(origin):
            raise Refused(
                f"something stands at {origin} now and is left alone; "
                f"the held one is {entry.item}"
            )
        made: list[Path] = []
        note = ""
        try:
            modes = dict(zip(origin.parents, entry.record.get("above", []), strict=False))
            for folder in reversed(origin.parents):
                if not os.path.lexists(folder):
                    folder.mkdir(mode=0o700)
                    made.append(folder)
                    folder.chmod(modes.get(folder, 0o700) | 0o700)
            if os.path.realpath(origin.parent) != str(origin.parent):
                raise Refused(f"{origin.parent} is reached through a link now")
            # It was copied here because it stood on another drive. On this one now, that drive is
            # not mounted, and the item would vanish under it when it is.
            copied = (entry.folder / "manifest.json").exists()
            if copied and origin.parent.stat().st_dev == entry.folder.stat().st_dev:
                raise Refused(f"the drive {origin.parent} was on is not there")
            try:
                rename_new(entry.item, origin)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                note = put_back_copy(entry, origin)
        except (OSError, Refused) as exc:
            for folder in reversed(made):
                with contextlib.suppress(OSError):
                    folder.rmdir()
            why = reason(exc, origin) + f"; it is still held at {entry.item}"
            applog.event(log, logging.WARNING, "tidy.refused", why, id=entry_id)
            raise Refused(why) from None
        for folder in (origin.parent, entry.folder):
            with contextlib.suppress(OSError):
                fsync_dir(folder)
        if entry.aside:
            also = f"what is left of the original is at {entry.aside} and may be newer; look at it"
            note = f"{note}; {also}" if note else also
        entry.record["put_back"] = time.time() if now is None else now
        with contextlib.suppress(OSError):  # it is back: only the list would not know
            entry.save()
    applog.event(
        log, logging.INFO, "tidy.put_back", f"{origin} is back", id=entry_id, path=str(origin)
    )
    return entry, note
