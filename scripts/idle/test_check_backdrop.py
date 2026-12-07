# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""check_backdrop.measure on made-up loops: each of its guards fires, and the embers pass.

uv run scripts/idle/test_check_backdrop.py
"""

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_backdrop as cb  # noqa: E402
from key import BG, backdrop  # noqa: E402

N, H, W = 24, 40, 48
REG = np.zeros((H, W), bool)
REG[4:36, 4:44] = True
PATCH = (slice(10, 20), slice(10, 20))  # inside REG
HALF = slice(0, N // 2)  # the patch misbehaves in these frames


def portrait():
    """An opaque loop on the slate glow, with a little encoder-like noise."""
    rng = np.random.default_rng(783)
    f = np.repeat(backdrop(H, W)[None], N, 0) + rng.normal(0, 1.5, (N, H, W, 3))
    return np.concatenate([f, np.full((N, H, W, 1), 255.0)], -1)


def card():
    """A cut-out loop: clear everywhere, its colour whatever the encoder left there."""
    rng = np.random.default_rng(800)
    f = rng.uniform(0, 255, (N, H, W, 4))
    f[..., 3] = 0
    return f


def grey(f, frames=HALF):
    f[frames, PATCH[0], PATCH[1], :3] = BG
    f[frames, PATCH[0], PATCH[1], 3] = 255
    return f


def ember(f, frames=slice(None)):
    f[frames, PATCH[0], PATCH[1]] = (180, 95, 25, 60)
    return f


def fails(frames, is_card, *words):
    errs = cb.measure("t", frames, REG, card=is_card)
    for w in words:
        assert any(w in e for e in errs), (words, errs)
    return errs


cases = {
    "clean portrait passes": lambda: not fails(portrait(), False),
    "clean card passes": lambda: not fails(card(), True),
    "portrait: grey in half the frames wanders": lambda: fails(
        grey(portrait()), False, "wander"
    ),
    "portrait: grey in every frame is off the slate": lambda: fails(
        grey(portrait(), slice(None)), False, "off the slate"
    ),
    "card: grey in half the frames wanders": lambda: fails(
        grey(card()), True, "wander"
    ),
    "card: grey in every frame is not clear": lambda: fails(
        grey(card(), slice(None)), True, "not clear"
    ),
    "card: an ember resting on the backdrop passes": lambda: (
        not fails(ember(card()), True)
    ),
    "card: an ember in half the frames passes": lambda: (
        not fails(ember(card(), HALF), True)
    ),
    "card: a dim ember passes": lambda: (
        not fails(ember(card()) * np.array([0.2, 0.2, 0.2, 1]), True)
    ),
    "a copy of the wrong size fails": lambda: fails(portrait()[:, :-1], False, "want"),
}
bad = 0
for name, case in cases.items():
    try:
        ok = case()
    except Exception as e:  # noqa: BLE001 - a crash is a failed case
        ok, name = False, f"{name}: {e}"
    if ok is False or (isinstance(ok, list) and not ok):
        bad += 1
        print("FAIL", name)
    else:
        print("ok  ", name)
sys.exit(1 if bad else 0)
