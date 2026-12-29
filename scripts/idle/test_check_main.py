# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""check_backdrop.main(), the entry point build.sh and CI run: it measures every character's
loops and posters, keeps every failure, and exits 1 on any (klepsydra#783, #831). The loops are
made up at full size and handed in through decode; the posters are written as files.

    uv run scripts/idle/test_check_main.py
"""

import dataclasses
import io
import pathlib
import sys
import tempfile
from contextlib import redirect_stdout

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import character  # noqa: E402
import check_backdrop as cb  # noqa: E402
from key import backdrop  # noqa: E402

# The wiring, not the measure, is under test here: 8-frame loops keep each run quick. Each
# character keeps its own crop, still mask and floors; its embers are compose's own, cut short.
REAL = {n: character.load(n) for n in character.names()}
SHORT = {n: dataclasses.replace(c, frames=8) for n, c in REAL.items()}
character.load = lambda name, root=None: SHORT[name]
real_masks = cb.ember_masks
cb.ember_masks = lambda ch, size: (
    None if (m := real_masks(REAL[ch.name], size)) is None else m[:8]
)
PLATE = backdrop(640, 640)
STILL = {
    n: np.asarray(Image.open(c.dir / "backdrop-still.png").convert("L")) == 255
    for n, c in SHORT.items()
}


def spot(ch, size):
    """The corner (y, x) of a 12 px square wholly inside a copy's region by its watch patch."""
    inside = ndimage.binary_erosion(
        cb.region(ch, STILL[ch.name], size), np.ones((12, 12)), origin=-6
    )
    x0, y0, x1, y1 = cb.watch(ch, size)
    ys, xs = np.nonzero(inside[y0:y1, x0:x1])
    return y0 + ys[0], x0 + xs[0]


def grey(ch):
    return (ch.grey, ch.grey, ch.grey, 255)


def loops(short=None, flash=None):
    """file -> frames, every character's: the portrait on the glow, the cards clear; one copy a
    frame short, or one with a grey patch in one frame."""
    out = {}
    for ch in SHORT.values():
        for name, (size, _, _) in ch.loops.items():
            if size:
                f = np.zeros((ch.frames, size[1], size[0], 4), np.uint8)
            else:
                f = np.empty((ch.frames, 640, 640, 4), np.uint8)
                f[..., :3] = PLATE.round().astype(np.uint8)
                f[..., 3] = 255
            if name == flash:
                y, x = spot(ch, size)
                f[5, y : y + 12, x : x + 12] = grey(ch)
            out[name] = f[:-1] if name == short else f
    return out


def posters(faces, bad=None):
    """Every poster as a file: the portrait's on the glow, the card's clear; one with a grey
    patch by its watch patch."""
    for ch in SHORT.values():
        for name, size in ch.posters.items():
            if size:
                img = np.zeros((size[1], size[0], 4), np.uint8)
            else:
                img = np.dstack(
                    [PLATE.round().astype(np.uint8), np.full((640, 640), 255, np.uint8)]
                )
            if name == bad:
                y, x = spot(ch, size)
                img[y : y + 12, x : x + 12] = grey(ch)
            Image.fromarray(img, "RGBA").save(faces / name, lossless=True)


def run(tmp, loop_frames, *argv, **poster_kw):
    faces = tmp / "faces"
    faces.mkdir(exist_ok=True)
    posters(faces, **poster_kw)
    decode = cb.decode
    read = []
    cb.decode = lambda path: read.append(path.name) or loop_frames[path.name]
    printed = io.StringIO()
    try:
        with redirect_stdout(printed):
            code = cb.main(["--faces", str(faces), *argv])
    finally:
        cb.decode = decode
    return code, printed.getvalue(), read


def no_watch(tmp, name):
    """The character's still mask with its watch patch taken out."""
    ch = SHORT[name]
    m = (STILL[name] * 255).astype(np.uint8)
    x0, y0, x1, y1 = ch.watch
    m[y0:y1, x0:x1] = 0
    path = tmp / f"still-{name}.png"
    Image.fromarray(m).save(path)
    return str(path)


def refused(argv):
    """main() refuses these arguments (argparse exits 2)."""
    try:
        with redirect_stdout(io.StringIO()), open("/dev/null", "w") as err:
            stderr, sys.stderr = sys.stderr, err
            try:
                cb.main(argv)
            finally:
                sys.stderr = stderr
    except SystemExit as e:
        return e.code == 2
    return False


def wants(code, *words):
    return lambda r: r[0] == code and all(w in r[1] for w in words)


with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    cases = [
        ("clean loops and posters exit 0", lambda: run(tmp, loops()), wants(0)),
        ("every character is measured", lambda: run(tmp, loops())[2],
         lambda read: {f.split("-idle")[0] for f in read} == set(SHORT) and len(read) == 5 * len(SHORT)),
        ("--character measures only that one", lambda: run(tmp, loops(), "--character", "athena")[2],
         lambda read: read and all(f.startswith("athena-") for f in read)),
        ("a grey patch in one of Heph's portrait frames exits 1",
         lambda: run(tmp, loops(flash="hephaestus-idle-full.webm")),
         wants(1, "hephaestus-idle-full.webm: ", "stray")),
        ("a grey patch in one of Athena's card frames exits 1",
         lambda: run(tmp, loops(flash="athena-idle.webm")),
         wants(1, "athena-idle.webm: ", "stray")),
        ("a portrait copy a frame short exits 1", lambda: run(tmp, loops(short="hephaestus-idle-full.mp4")),
         wants(1, "hephaestus-idle-full.mp4: 7 frames")),
        ("a region missing the forearm exits 1",
         lambda: run(tmp, loops(), "--character", "hephaestus", "--still", no_watch(tmp, "hephaestus")),
         wants(1, "by the forearm, want")),
        ("a region missing Athena's threads exits 1",
         lambda: run(tmp, loops(), "--character", "athena", "--still", no_watch(tmp, "athena")),
         wants(1, "by the threads, want")),
        ("a grey patch on the portrait's poster exits 1",
         lambda: run(tmp, loops(), bad="hephaestus-idle-full.webp"),
         wants(1, "hephaestus-idle-full.webp: ", "off the slate")),
        ("a grey patch on the card's poster exits 1",
         lambda: run(tmp, loops(), bad="hephaestus-idle.webp"),
         wants(1, "hephaestus-idle.webp: ", "not clear")),
        ("a grey patch on Athena's card poster (no embers) exits 1",
         lambda: run(tmp, loops(), bad="athena-idle.webp"),
         wants(1, "athena-idle.webp: ", "not clear")),
        # a real still, so without the refusal main() would measure every character over it
        ("--still without --character is refused",
         lambda: refused(["--faces", str(tmp / "faces"), "--still", str(SHORT["athena"].dir / "backdrop-still.png")]),
         bool),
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
