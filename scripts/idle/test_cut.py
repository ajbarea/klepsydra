# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""cut.py on a made-up take (klepsydra#831): it cuts the window's square at the loop's size,
its crossfade turns a wrap the eye catches into a normal step, and it refuses a seam past SEAM
times the mean step, a take shorter than the window and a cut outside the frame.

    uv run scripts/idle/test_cut.py
"""

import dataclasses
import pathlib
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import character  # noqa: E402
import cut  # noqa: E402

ATHENA = character.load("athena")
W, H, N = 96, 64, 40  # the made-up take: 96 x 64, 40 frames; its square is x 16 to 80


def take(tmp, period=18.0):
    """Frames whose brightness swings on a sine of `period` frames, a little texture on top."""
    raw = tmp / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    yy, xx = np.mgrid[0:H, 0:W]
    for t in range(N):
        f = 100 + 40 * np.sin(2 * np.pi * t / period) + 10 * np.sin(xx / 5.0 + yy / 7.0)
        Image.fromarray(np.repeat(f[..., None], 3, -1).round().astype(np.uint8)).save(
            raw / f"{t + 1:03d}.png"
        )
    return raw


def take_file(tmp, data=b"a take"):
    """The file build.sh hands cut.py, and its sha256."""
    tmp.mkdir(parents=True, exist_ok=True)
    f = tmp / "take.mp4"
    f.write_bytes(data)
    return f, cut.sha256(f)


def run(tmp, window=(9, 31), xfade=0, crop=(16, 0, 80, 64), period=18.0, wrong=False):
    """cut.main by a config with this cut: (exit code, frames written, their size). wrong: the
    config names another take than the one handed in."""
    f, sha = take_file(tmp)
    ch = dataclasses.replace(
        ATHENA, frames=window[1] - window[0], cut=character.Cut(crop, window, xfade),
        take_sha256="0" * 64 if wrong else sha,
    )  # fmt: skip
    load = character.load
    character.load = lambda name, root=None: ch
    try:
        code = cut.main("athena", f, take(tmp, period), tmp / "loop")
    finally:
        character.load = load
    files = sorted((tmp / "loop").glob("*.png"))
    return code, [f.name for f in files], Image.open(files[0]).size if files else None


def passthrough(tmp):
    """A character with no [cut] gets the take's frames byte for byte."""
    f, sha = take_file(tmp)
    load = character.load
    character.load = lambda name, root=None: dataclasses.replace(ATHENA, cut=None, take_sha256=sha)
    try:
        raw = take(tmp)
        code = cut.main("hephaestus", f, raw, tmp / "loop")
    finally:
        character.load = load
    pairs = [(f, tmp / "loop" / f.name) for f in sorted(raw.glob("*.png"))]
    return [code == 0, len(list((tmp / "loop").glob("*.png"))) == N,
            all(b.is_file() and a.read_bytes() == b.read_bytes() for a, b in pairs)]  # fmt: skip


def check_only(tmp):
    f, sha = take_file(tmp)
    load = character.load
    character.load = lambda name, root=None: dataclasses.replace(ATHENA, take_sha256=sha)
    try:
        return cut.main("athena", f)
    finally:
        character.load = load


def refusal(tmp, **kw):
    try:
        run(tmp, **kw)
        return ""
    except SystemExit as e:
        return str(e)


def blend_weights():
    """The last of k blended frames is k/(k+1) the frame just before the window."""
    seg = np.zeros((5, 1, 1, 3), np.float32)
    before = np.full((3, 1, 1, 3), 100, np.float32)
    out = cut.blend(seg, before)
    return [
        np.allclose(out[-1], 75), np.allclose(out[-3], 25), np.allclose(out[:2], 0),
        cut.blend(seg, []) is seg,
    ]  # fmt: skip


def seam_measure():
    """seam(): the wrap from the last frame to the first, and the mean of the steps between."""
    loop = np.array([0, 2, 4, 10], np.uint8).reshape(4, 1, 1, 1)
    wrap, step = cut.seam(loop)
    return [wrap == 10, step == 10 / 3]


def usage():
    out = subprocess.run([sys.executable, str(pathlib.Path(cut.__file__)), "athena", "take.mp4", "raw"],
                         capture_output=True, text=True, timeout=60)  # fmt: skip
    return out.returncode, out.stderr


def run_all(tmp):
    t = iter(range(100))

    def d():
        return tmp / str(next(t))

    return [
        ("blend weights 1/(k+1) .. k/(k+1)", blend_weights, all),
        ("no [cut]: the take's frames go on as they are", lambda: passthrough(d()), all),
        ("seam is the wrap against the mean step", seam_measure, all),
        # 22 frames of an 18-frame swing: the wrap jumps a third of the swing
        ("a wrap the eye catches exits 1", lambda: run(d())[0], lambda c: c == 1),
        ("its crossfade brings the wrap to a normal step", lambda: run(d(), xfade=6)[0],
         lambda c: c == 0),
        ("one swing from its slow trough wraps clean", lambda: run(d(), (14, 32))[0],
         lambda c: c == 0),
        # from its steepest point the wrap is the steepest step: 1.62 times the mean, then 1.52
        ("a wrap just over SEAM times the mean step exits 1", lambda: run(d(), (9, 27))[0],
         lambda c: c == 1),
        ("a wrap just under it exits 0", lambda: run(d(), (9, 29))[0], lambda c: c == 0),
        ("it writes the loop's frames, 001 on, at the 640 px square",
         lambda: run(d(), xfade=6), lambda r: r[1][0] == "001.png" and len(r[1]) == 22
         and r[1][-1] == "022.png" and r[2] == (640, 640)),
        ("given only the take, it checks it and stops", lambda: check_only(d()), lambda c: c == 0),
        ("a take that is not the config's is refused, before any frame is read",
         lambda: refusal(d(), wrong=True), lambda e: "'s take is 000000000000" in e),
        ("a still take with a still wrap passes, with no division by zero",
         lambda: run(d(), period=float("inf"))[0], lambda c: c == 0),
        ("a take shorter than the window is refused", lambda: refusal(d(), window=(20, 41)),
         lambda e: "the window ends at 41" in e),
        ("a window ending at the take's last frame is cut", lambda: run(d(), (19, 40), 6)[1],
         lambda f: len(f) == 21),
        ("a cut past the frame's right edge is refused", lambda: refusal(d(), crop=(40, 0, 104, 64)),
         lambda e: "the cut wants" in e),
        ("a cut past the frame's foot is refused", lambda: refusal(d(), crop=(16, 8, 80, 72)),
         lambda e: "the cut wants" in e),
        ("run with RAW/ and no LOOP/, it says how to run it", usage,
         lambda r: r[0] == 1 and "usage: cut.py NAME TAKE [RAW/ LOOP/]" in r[1]),
        ("a cut to the frame's edge is cut", lambda: run(d(), xfade=6, crop=(32, 0, 96, 64))[0],
         lambda c: c == 0),
    ]  # fmt: skip


bad = 0
with tempfile.TemporaryDirectory() as tdir:
    for name, go, want in run_all(pathlib.Path(tdir)):
        try:
            got = go()
            ok = want(got)
        except Exception as e:  # noqa: BLE001 - a crash is a failed case
            got, ok = repr(e), False
        bad += not ok
        print("ok  " if ok else "FAIL", name, "" if ok else got)
sys.exit(1 if bad else 0)
