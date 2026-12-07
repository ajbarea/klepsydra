# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""check_backdrop on made-up loops: each guard fires on either side of its limit, short
flashes fail, and every ember and spark colour compose.py draws passes.

    uv run scripts/idle/test_check_backdrop.py
"""

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_backdrop as cb  # noqa: E402
import compose  # noqa: E402
from key import BG, backdrop  # noqa: E402

N, H, W = 24, 40, 48
REG = np.zeros((H, W), bool)
REG[4:36, 4:44] = True
PATCH = (slice(10, 20), slice(10, 20))  # inside REG
HALF = slice(0, N // 2)
ALL = slice(None)


def portrait(noise=1.5):
    """An opaque loop on the slate glow, with a little encoder-like noise."""
    rng = np.random.default_rng(783)
    f = np.repeat(backdrop(H, W)[None], N, 0) + rng.normal(0, noise, (N, H, W, 3))
    return np.concatenate([f, np.full((N, H, W, 1), 255.0)], -1)


def card():
    """A cut-out loop: clear everywhere, its colour whatever the encoder left there."""
    rng = np.random.default_rng(800)
    f = rng.uniform(0, 255, (N, H, W, 4))
    f[..., 3] = 0
    return f


def paint(f, rgba, frames=HALF):
    f[frames, PATCH[0], PATCH[1]] = rgba
    return f


def shift(f, by, frames):
    f[frames, PATCH[0], PATCH[1], :3] += by
    return f


GREY = (BG, BG, BG, 255)
# compose.py's ember core (255, 150 + 90 hot, 40 + 120 hot^2) at hot 0 and 1, its glow, one
# dimmed by low alpha, and spark cores after VP9's chroma loss (measured in the 2x card)
EMBERS = [(255, 150, 40, 200), (255, 240, 160, 230), (255, 130, 30, 60), (34, 15, 3, 11),
          (244, 230, 201, 94), (228, 232, 134, 216), (180, 95, 25, 60)]  # fmt: skip


def salt(f):
    """Encoder outliers: single pixels 40 off in single frames, never two side by side."""
    for t, (y, x) in enumerate(
        [(8, 8), (12, 30), (20, 15), (30, 40), (25, 6), (16, 22)]
    ):
        f[t, y, x, :3] += 40
    return f


def corner(f):
    """A 3 px grey flash in the region's corner, where the 5 px square is mostly outside it."""
    f[3, 4:7, 4:7] = GREY
    return f


def outside(f):
    """Grey, flashing and steady, everywhere the region leaves out."""
    f[:, ~REG, :3] = BG
    f[::2, ~REG, :3] = 0
    return f


def errs(frames, card):
    return cb.measure("t", frames, REG, card=card)


def fails_with(word):
    return lambda e: any(word in (x or "") for x in e)


def passes(e):
    return not e


cases = [
    ("clean portrait", lambda: errs(portrait(), False), passes),
    ("clean card", lambda: errs(card(), True), passes),
    ("isolated noisy pixels", lambda: errs(salt(portrait()), False), passes),
    ("portrait: grey in half the frames", lambda: errs(paint(portrait(), GREY), False),
     fails_with("stray")),
    ("portrait: grey in one frame", lambda: errs(paint(portrait(), GREY, slice(3, 4)), False),
     fails_with("stray")),
    ("card: grey in one frame", lambda: errs(paint(card(), GREY, slice(3, 4)), True),
     fails_with("stray")),
    ("card: grey in 5 of 24 frames", lambda: errs(paint(card(), GREY, slice(0, 5)), True),
     fails_with("stray")),
    ("portrait: grey in every frame", lambda: errs(paint(portrait(), GREY, ALL), False),
     fails_with("off the slate")),
    ("card: grey in every frame", lambda: errs(paint(card(), GREY, ALL), True),
     fails_with("not clear")),
    ("flash just under the limit", lambda: errs(
        shift(portrait(0), cb.FLASH - 1, slice(3, 4)), False), passes),
    ("flash just over the limit", lambda: errs(
        shift(portrait(0), cb.FLASH + 1, slice(3, 4)), False), fails_with("stray")),
    # the patch sits off the glow in all frames but one: the median, not the darkest frame
    ("portrait just inside the glow", lambda: errs(
        shift(portrait(0), cb.PLATE_OFF - 1, slice(1, None)), False), passes),
    ("portrait just off the glow", lambda: errs(
        shift(portrait(0), cb.PLATE_OFF + 1, slice(1, None)), False),
     fails_with("off the slate")),
    ("card just inside clear", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX - 1), ALL), True), passes),
    ("card just past clear", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1), ALL), True), fails_with("not clear")),
    ("card past clear in all frames but one", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1), slice(1, None)), True),
     fails_with("not clear")),
    ("grey in one frame in a corner of the region", lambda: errs(
        corner(portrait()), False), fails_with("stray")),
    # half clear, half faint: the median reads clear, and no clear frame is ever excused
    ("card faint in half the frames", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1)), True), passes),
    ("grey outside the region", lambda: errs(outside(portrait()), False), passes),
    ("card: a purple flash is not an ember", lambda: errs(
        paint(card(), (150, 60, 120, 255)), True), fails_with("stray")),
    ("card: a green flash is not an ember", lambda: errs(
        paint(card(), (100, 150, 60, 255)), True), fails_with("stray")),
    ("a copy of the wrong size", lambda: errs(portrait()[:, :-1], False), fails_with("want")),
    ("a still region that misses the forearm",
     lambda: [cb.holds_forearm(np.zeros((640, 640), bool))], fails_with("forearm")),
    ("a still region that holds the forearm",
     lambda: [cb.holds_forearm(np.ones((640, 640), bool))], lambda e: e == [None]),
]  # fmt: skip
for rgba in EMBERS:
    for frames, when in ((HALF, "half"), (ALL, "every"), (slice(3, 4), "one")):
        cases.append((f"card: ember {rgba} in {when} frame(s) passes",
                      lambda rgba=rgba, frames=frames: errs(paint(card(), rgba, frames), True),
                      passes))  # fmt: skip


def lanczos_reach():
    """A card pixel reading within the filter's reach of a moving source pixel is left out."""
    still = np.ones((640, 640), bool)
    still[320, 320] = False
    size = compose.SIZES["1x"]
    reg = cb.region(still, size)
    sx = size[0] / (compose.X1 - compose.X0)
    near = int(
        (320 + 6 - compose.X0) * sx
    )  # 6 source px off: inside 3 output px of reach
    far = int((320 + 40 - compose.X0) * sx)
    cy = int((320 - compose.Y0) * size[1] / (compose.Y1 - compose.Y0))
    return [not reg[cy, near], bool(reg[cy, far])]


def wholly_still():
    """A card pixel whose box straddles the eroded edge of a moving area is left out."""
    still = np.ones((640, 640), bool)
    still[:, :330] = False
    size = compose.SIZES["1x"]
    reg = cb.region(still, size)
    sx = size[0] / (compose.X1 - compose.X0)
    reach = int(np.ceil(cb.LANCZOS_A / sx))
    cols = np.nonzero(reg[100])[0]
    return [compose.X0 + cols.min() / sx >= 330 + reach - 1e-6]


cases.append(
    ("card region keeps only wholly still boxes", wholly_still, lambda e: e == [True])
)
cases.append(("card region keeps clear of the resize's reach", lanczos_reach,
              lambda e: e == [True, True]))  # fmt: skip

bad = 0
for name, run, want in cases:
    try:
        got = run()
        ok = want(got)
    except Exception as e:  # noqa: BLE001 - a crash is a failed case
        got, ok = repr(e), False
    bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else got)
sys.exit(1 if bad else 0)
