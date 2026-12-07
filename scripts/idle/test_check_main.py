# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""check_backdrop.main(), the entry point build.sh and CI run: it measures every loop and
poster, keeps every failure, and exits 1 on any (klepsydra#783). The loops are made up at full
size and handed in through decode; the posters are written as files.

    uv run scripts/idle/test_check_main.py
"""

import io
import pathlib
import sys
import tempfile
from contextlib import redirect_stdout

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_backdrop as cb  # noqa: E402
import compose  # noqa: E402
from key import BG, backdrop  # noqa: E402

# The wiring, not the measure, is under test here: an 8-frame loop keeps each run quick.
compose.N = 8
PLATE = backdrop(640, 640)
STILL = np.asarray(Image.open(cb.STILL).convert("L")) == 255


def spot(size):
    """The corner (y, x) of a 12 px square wholly inside a copy's region by the forearm."""
    from scipy import ndimage

    inside = ndimage.binary_erosion(
        cb.region(STILL, size), np.ones((12, 12)), origin=-6
    )
    x0, y0, x1, y1 = cb.forearm(size)
    ys, xs = np.nonzero(inside[y0:y1, x0:x1])
    return y0 + ys[0], x0 + xs[0]


FY, FX = spot(None)


def loops(short=None, flash=None):
    """name -> frames: the portrait on the glow, the cards clear; one copy a frame short, or
    one with a grey patch in one frame."""
    out = {}
    for name, (size, _, _) in cb.LOOPS.items():
        if size:
            f = np.zeros((compose.N, size[1], size[0], 4), np.uint8)
        else:
            f = np.empty((compose.N, 640, 640, 4), np.uint8)
            f[..., :3] = PLATE.round().astype(np.uint8)
            f[..., 3] = 255
        if name == flash:
            f[5, FY : FY + 12, FX : FX + 12] = (BG, BG, BG, 255)
        out[name] = f[:-1] if name == short else f
    return out


def posters(faces, bad=None):
    """Both posters as files: the portrait's on the glow, the card's clear; one with a grey
    patch by the forearm."""
    for name, size in cb.POSTERS.items():
        if size:
            img = np.zeros((size[1], size[0], 4), np.uint8)
            y, x = spot(size)
            patch = (slice(y, y + 12), slice(x, x + 12))
        else:
            img = np.dstack(
                [PLATE.round().astype(np.uint8), np.full((640, 640), 255, np.uint8)]
            )
            patch = (slice(FY, FY + 12), slice(FX, FX + 12))
        if name == bad:
            img[patch] = (BG, BG, BG, 255)
        Image.fromarray(img, "RGBA").save(faces / name, lossless=True)


def run(tmp, loop_frames, still=None, **poster_kw):
    faces = tmp / "faces"
    faces.mkdir(exist_ok=True)
    posters(faces, **poster_kw)
    decode = cb.decode
    cb.decode = lambda path: loop_frames[path.name]
    argv = ["--faces", str(faces)] + (["--still", str(still)] if still else [])
    printed = io.StringIO()
    try:
        with redirect_stdout(printed):
            code = cb.main(argv)
    finally:
        cb.decode = decode
    return code, printed.getvalue()


def no_forearm(tmp):
    """The still mask with the forearm patch taken out."""
    m = np.asarray(Image.open(cb.STILL).convert("L")).copy()
    x0, y0, x1, y1 = cb.FOREARM
    m[y0:y1, x0:x1] = 0
    path = tmp / "still.png"
    Image.fromarray(m).save(path)
    return path


def wants(code, *words):
    return lambda r: r[0] == code and all(w in r[1] for w in words)


with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    cases = [
        ("clean loops and posters exit 0", lambda: run(tmp, loops()), wants(0)),
        ("a grey patch in one portrait frame exits 1",
         lambda: run(tmp, loops(flash="hephaestus-idle-full.webm")),
         wants(1, "hephaestus-idle-full.webm: ", "stray")),
        ("a portrait copy a frame short exits 1", lambda: run(tmp, loops(short="hephaestus-idle-full.mp4")),
         wants(1, "hephaestus-idle-full.mp4: 7 frames")),
        ("a region missing the forearm exits 1", lambda: run(tmp, loops(), no_forearm(tmp)),
         wants(1, "by the forearm, want")),
        ("a grey patch on the portrait's poster exits 1",
         lambda: run(tmp, loops(), bad="hephaestus-idle-full.webp"),
         wants(1, "hephaestus-idle-full.webp: ", "off the slate")),
        ("a grey patch on the card's poster exits 1",
         lambda: run(tmp, loops(), bad="hephaestus-idle.webp"),
         wants(1, "hephaestus-idle.webp: ", "not clear")),
    ]  # fmt: skip
    bad = 0
    for name, go, want in cases:
        try:
            got = go()
            ok = want(got)
        except Exception as e:  # noqa: BLE001 - a crash is a failed case
            got, ok = repr(e), False
        bad += not ok
        print("ok  " if ok else "FAIL", name, "" if ok else str(got)[-300:])
sys.exit(1 if bad else 0)
