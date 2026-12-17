# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""key.py's guards against #783: the matte is continuous in a pixel's colour (it moves less
per level than the step guard allows), and the step guard catches a hard per-frame decision,
inside the loop and across its wrap. The grey is each character's own (character.toml), and a
still portrait on that grey is cut out the way its loop is.

    uv run scripts/idle/test_key.py
"""

import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import character  # noqa: E402
import key  # noqa: E402

BG = character.load("hephaestus").grey  # the tests' grey: Heph's 55
rng = np.random.default_rng(783)


def continuity():
    """Random colours near the grey, in the smoke and in its dim fringe (where the grey seen
    through it is unmixed), each nudged one level: the most the key moves, in the band, the
    smoke zone, both or neither."""
    n = 30000
    centres = np.array([[BG] * 3, [150, 90, 200], [85, 55, 105]], np.float32)
    spread = np.array([25, 25, 12], np.float32)
    pick = rng.integers(0, 3, n)
    base = np.clip(
        centres[pick] + rng.normal(0, 1, (n, 3)) * spread[pick, None], 0, 255
    )
    nudged = np.clip(base + rng.integers(-1, 2, (n, 3)), 0, 255)
    worst = 0.0
    for band in (False, True):
        for zone in (False, True):
            b, z = np.full((n, 1), band), np.full((n, 1), zone)
            g0 = key.greyness(base[:, None].astype(np.float32), b, z, BG)
            g1 = key.greyness(nudged[:, None].astype(np.float32), b, z, BG)
            step = np.abs(nudged - base).max(-1, keepdims=True)
            worst = max(worst, float((np.abs(g1 - g0) / np.maximum(step, 1)).max()))
    return worst


def fringe_reached():
    """The dim fringe samples do reach the unmixing term (it is not zero there)."""
    im = np.array([[[85, 55, 105]]], np.float32)
    off = key.greyness(im, np.zeros((1, 1), bool), np.zeros((1, 1), bool), BG)
    on = key.greyness(im, np.zeros((1, 1), bool), np.ones((1, 1), bool), BG)
    return [float(off[0, 0]) == 0.0, float(on[0, 0]) > 0.1]


def amplified_cases():
    a = np.full((4, 4, 3), 55, np.uint8)
    b = a.copy()
    b[0, 0] = (57, 55, 55)  # the take moves 2 levels there
    g0 = np.zeros((4, 4), np.float32)
    g_ok, g_jump, g_far = g0.copy(), g0.copy(), g0.copy()
    g_ok[0, 0] = 0.25  # within 0.15 x 2 + 0.5
    g_jump[0, 0] = 1.0  # a hard flip
    g_far[1, 1] = 0.2  # a fifth of a flip where the take did not move at all
    return [
        not key.amplified(a, b, g0, g_ok).any(),
        bool(key.amplified(a, b, g0, g_jump)[0, 0]),
        int(key.amplified(a, b, g0, g_jump).sum()) == 1,
        bool(key.amplified(a, b, g0, g_far)[1, 1]),
    ]


def rim_on_figure_only():
    """light() gives the cool rim to the figure, none to a pixel the key shows as backdrop."""
    im = np.full((1, 2, 3), BG, np.float32)
    g = np.array([[1.0, 0.0]], np.float32)
    plate = np.full((1, 2, 3), 100, np.float32)
    rimw = np.ones((1, 2), np.float32)
    out = key.light(im, g, plate, rimw, BG)
    return [np.allclose(out[0, 0], plate[0, 0]), not np.allclose(out[0, 1], im[0, 1])]


def loop(tmp, strips, hard, entry=None, grey=BG, name="hephaestus"):
    """key.py on a made-up loop: the grey backdrop, a figure, and a strip beside it whose
    distance from the grey follows `strips`; hard=True swaps the matte for a hard threshold.
    The cli keys it by the character `name`'s config."""
    raw = tmp / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for t, d in enumerate(strips):
        f = np.full((48, 48, 3), grey, np.float32)
        f[16:32, 16:32] = (150, 100, 70)  # the figure
        f[10:14, 10:38] = grey + d
        Image.fromarray(f.astype(np.uint8)).save(raw / f"{t + 1:03d}.png")
    ramp = key.ramp
    if hard:
        key.ramp = lambda x, lo, hi: (x >= (lo + hi) / 2).astype(np.float32)
    try:
        out = tmp / "out"
        args = [raw, out / "lit", out / "keyed", out / "still.png", out / "count.png"]
        if entry == "cli":
            return key.cli([name] + [str(a) for a in args])
        return key.main(*args, BG, 0.7, True)
    finally:
        key.ramp = ramp


def empty(tmp):
    (tmp / "raw").mkdir(parents=True)
    try:
        key.main(tmp / "raw", tmp / "lit", tmp / "keyed", tmp / "s.png", tmp / "c.png", BG, 0.7, True)
        return ""
    except SystemExit as e:
        return str(e)


def still_area(tmp, grey, name):
    """The share of the frame the cli writes as still backdrop, keying a loop on `grey` by the
    character `name`'s config."""
    loop(tmp, [60] * 4, False, "cli", grey, name)
    return float((np.asarray(Image.open(tmp / "out" / "still.png")) == 255).mean())


def cutout(grey):
    """key.still on a portrait painted on `grey`: (backdrop alpha, figure alpha, the edge's
    RGBA) where a column a fifth figure, four fifths grey sits on the figure's edge."""
    f = np.full((48, 48, 3), grey, np.float32)
    f[12:40, 12:36] = (150, 100, 70)
    f[12:40, 36] = 0.2 * np.array((150, 100, 70)) + 0.8 * grey  # a faint anti-aliased edge
    out = np.asarray(key.still(Image.fromarray(f.round().astype(np.uint8)), grey, 0.7, False)).astype(int)
    return out[2, 2, 3], out[20, 20, 3], out[20, 36]


def smoke_zone():
    """A purple ribbon makes a smoke zone around it only for a character with smoke."""
    f = np.full((1, 48, 48, 3), BG, np.uint8)
    f[0, 20:24, 8:40] = (150, 90, 200)
    on = key.regions(f, BG, 0.7, True)[2]
    off = key.regions(f, BG, 0.7, False)[2]
    return [bool(on[22, 20]) and bool(on[12, 20]), not off.any()]


DRIFT = [
    24,
    26,
] * 4  # the strip drifts 2 levels across the hard threshold, frame by frame
# the strip crosses the hard threshold by 2 levels only between the last frame and the first;
# inside the loop it moves by 34 to 36 levels, which the take explains
WRAP = [26, 60, 60, 60, 60, 60, 60, 24]
# the mirror: the small crossing is inside the loop (frames 1 to 2), the wrap moves 36 levels
INSIDE = [60, 24, 26, 60, 60, 60, 60, 60]


def run_all(tmp):
    return [
        ("a one-level nudge moves the key less than the guard's STEP", continuity,
         lambda w: w <= key.STEP),
        ("the fringe samples reach the smoke's unmixing", fringe_reached, all),
        ("amplified() passes what the take explains, flags what it does not",
         amplified_cases, all),
        ("the rim lights the figure, not the backdrop", rim_on_figure_only, all),
        ("purple smoke makes a zone only where the character has smoke", smoke_zone, all),
        ("cli exits 0 on a smooth matte", lambda: loop(tmp / "f", DRIFT, False, "cli"),
         lambda code: code == 0),
        ("cli exits 1 when a key jumps", lambda: loop(tmp / "g", DRIFT, True, "cli"),
         lambda code: code == 1),
        ("an empty frame folder is refused by name", lambda: empty(tmp / "h"),
         lambda e: "no frames" in e),
        ("the cli keys Athena's grey (44) by her config", lambda: still_area(tmp / "i", 44, "athena"),
         lambda share: share > 0.3),
        ("Heph's config (55) leaves that grey unkeyed", lambda: still_area(tmp / "j", 44, "hephaestus"),
         lambda share: share == 0),
        ("a still on its grey: backdrop clear, figure whole, edge un-mixed", lambda: cutout(44),
         lambda r: r[0] == 0 and r[1] == 255 and 0 < r[2][3] < 255 and abs(r[2][0] - 150) < 150 - 65),
        ("smooth matte, drifting strip: no jump",
         lambda: loop(tmp / "a", DRIFT, False), lambda n: n == 0),
        ("hard matte, drifting strip: jumps", lambda: loop(tmp / "b", DRIFT, True),
         lambda n: n > 0),
        ("hard matte, strip that crosses only inside the loop: jumps",
         lambda: loop(tmp / "e", INSIDE, True), lambda n: n > 0),
        ("smooth matte, strip that crosses at the wrap: no jump",
         lambda: loop(tmp / "c", WRAP, False), lambda n: n == 0),
        ("hard matte, strip that crosses only at the wrap: jumps",
         lambda: loop(tmp / "d", WRAP, True), lambda n: n > 0),
    ]  # fmt: skip


bad = 0
with tempfile.TemporaryDirectory() as d:
    for name, run, want in run_all(pathlib.Path(d)):
        try:
            got = run()
            ok = want(got)
        except Exception as e:  # noqa: BLE001 - a crash is a failed case
            got, ok = repr(e), False
        bad += not ok
        print("ok  " if ok else "FAIL", name, got)
sys.exit(1 if bad else 0)
