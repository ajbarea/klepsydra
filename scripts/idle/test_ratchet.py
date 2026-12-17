# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""ratchet.py: a rebuild that reproduces the last one passes; any other is refused, by name.

uv run scripts/idle/test_ratchet.py
"""

import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ratchet  # noqa: E402

STILL = np.zeros((8, 8), np.uint8)
STILL[:4] = 255
COUNT = np.arange(64, dtype=np.uint8).reshape(8, 8) % 63
DIGEST = "a" * 64


def baselines(d, still=STILL, count=COUNT, digest=DIGEST, drop=None):
    d.mkdir(parents=True, exist_ok=True)
    files = {"backdrop-still.png": still, "backdrop-keyed.png": count}
    for name, a in files.items():
        if name != drop:
            Image.fromarray(a).save(d / name)
    if drop != "backdrop-take.sha256":
        (d / "backdrop-take.sha256").write_text(digest + "\n")
    return d


def run(tmp, mode="", digest=DIGEST, still=STILL, count=COUNT, **base):
    d = baselines(tmp / f"b{len(list(tmp.iterdir()))}", **base)
    return ratchet.compare(digest, (still.astype(int), count.astype(int)), d, mode)


def fails_with(word):
    return lambda e: (
        bool(e) and any(word in x for x in e) and all("reset" in x for x in e)
    )


def hashes(tmp):
    raw = tmp / "raw"
    raw.mkdir()
    for i in range(3):
        Image.fromarray(np.full((4, 4, 3), i * 10, np.uint8)).save(
            raw / f"{i + 1:03d}.png"
        )
    first = ratchet.take_hash(raw)
    again = ratchet.take_hash(raw)
    a = np.full((4, 4, 3), 10, np.uint8)
    a[0, 0, 0] = 11
    Image.fromarray(a).save(raw / "002.png")
    return [first == again, ratchet.take_hash(raw) != first, len(first) == 64]


def entry(tmp, match):
    """ratchet.main, build.sh's entry: it writes the take's hash and exits 0 or 1."""
    raw = tmp / f"raw-{match}"
    raw.mkdir()
    Image.fromarray(np.zeros((4, 4, 3), np.uint8)).save(raw / "001.png")
    work = tmp / f"work-{match}"
    work.mkdir()
    Image.fromarray(STILL).save(work / "still.png")
    Image.fromarray(COUNT if match else COUNT[::-1]).save(work / "count.png")
    base = baselines(tmp / f"base-{match}", digest=ratchet.take_hash(raw))
    code = ratchet.main(
        raw, work / "still.png", work / "count.png", base, work / "t.sha256"
    )
    return [code, (work / "t.sha256").read_text().strip() == ratchet.take_hash(raw)]


def cases(tmp):
    fell, rose = COUNT.copy(), COUNT.copy()
    fell[5, 5] -= 1
    rose[2, 2] += 1
    lost = STILL.copy()
    lost[0, 0] = 0
    return [
        ("the same rebuild passes", lambda: run(tmp), lambda e: e == []),
        ("other frames (another take, decoder or cut) are refused", lambda: run(tmp, digest="b" * 64),
         fails_with("frames key.py reads differ")),
        ("IDLE_RATCHET=take accepts a new take with the same maps",
         lambda: run(tmp, "take", digest="b" * 64), lambda e: e == []),
        ("IDLE_RATCHET=take still checks the maps",
         lambda: run(tmp, "take", digest="b" * 64, count=fell), fails_with("1 px fell")),
        ("a count that fell is refused", lambda: run(tmp, count=fell), fails_with("1 px fell")),
        ("a count that rose is refused", lambda: run(tmp, count=rose), fails_with("1 rose")),
        ("a still pixel lost is refused", lambda: run(tmp, still=lost),
         fails_with("backdrop-still.png")),
        ("a map of another size is refused", lambda: run(tmp, count=COUNT[:4]),
         fails_with("last build")),
        ("a missing take hash is refused", lambda: run(tmp, drop="backdrop-take.sha256"),
         fails_with("no backdrop-take.sha256")),
        ("a missing keyed map is refused", lambda: run(tmp, drop="backdrop-keyed.png"),
         fails_with("no backdrop-keyed.png")),
        ("IDLE_RATCHET=reset accepts anything",
         lambda: run(tmp, "reset", digest="b" * 64, count=rose, drop="backdrop-keyed.png"),
         lambda e: e == []),
        ("the take hash follows every pixel", lambda: hashes(tmp), all),
        ("main exits 0 on a matching rebuild and writes the hash", lambda: entry(tmp, True),
         lambda r: r == [0, True]),
        ("main exits 1 on a rebuild that moved", lambda: entry(tmp, False),
         lambda r: r == [1, True]),
    ]  # fmt: skip


bad = 0
with tempfile.TemporaryDirectory() as d:
    for name, go, want in cases(pathlib.Path(d)):
        try:
            got = go()
            ok = want(got)
        except Exception as e:  # noqa: BLE001 - a crash is a failed case
            got, ok = repr(e), False
        bad += not ok
        print("ok  " if ok else "FAIL", name, "" if ok else got)
sys.exit(1 if bad else 0)
