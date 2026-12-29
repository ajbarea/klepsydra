# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""check_backdrop on made-up loops: each guard fires on either side of its limit, short
flashes and faint ghosts fail, and an ember passes only where compose.py drew one. The regions
and embers are Heph's (hephaestus/character.toml); Athena's card, with no embers, is a card all
the same.

    uv run scripts/idle/test_check_backdrop.py
"""

import pathlib
import sys
import tempfile
import warnings

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import character  # noqa: E402
import check_backdrop as cb  # noqa: E402
import compose  # noqa: E402
from key import backdrop  # noqa: E402

HEPH, ATHENA = character.load("hephaestus"), character.load("athena")
BG = HEPH.grey
FX = compose.field(HEPH)

N, H, W = 24, 40, 48
REG = np.zeros((H, W), bool)
REG[4:36, 4:44] = True
PATCH = (slice(10, 20), slice(10, 20))  # inside REG
HALF = slice(0, N // 2)
ALL = slice(None)
ONE = slice(3, 4)
BACKS = cb.card_backgrounds()
GREY = (BG, BG, BG, 255)
GHOST = (
    BG,
    BG,
    BG,
    70,
)  # faint grey: barely there on the dark card, plain on the light one
SKIN = (200, 150, 120, 40)  # a faint warm ghost, the colour of his arm
# compose.py's ember core (255, 150 + 90 hot, 40 + 120 hot^2) at hot 0 and 1, its glow, one
# dimmed by low alpha, spark cores after VP9's chroma loss and a spark's halo it crushed to
# deep red (all measured in the 2x card)
EMBERS = [(255, 150, 40, 200), (255, 240, 160, 230), (255, 130, 30, 60), (34, 15, 3, 11),
          (244, 230, 201, 94), (228, 232, 134, 216), (180, 95, 25, 60), (12, 0, 0, 25),
          (22, 0, 0, 22)]  # fmt: skip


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


def drawn(frames=ALL, where=PATCH):
    """Where compose drew an ember: (N, H, W)."""
    m = np.zeros((N, H, W), bool)
    m[frames, where[0], where[1]] = True
    return m


def paint(f, rgba, frames=HALF, where=PATCH):
    f[frames, where[0], where[1]] = rgba
    return f


def shift(f, by, frames, channels=slice(0, 3)):
    f[frames, PATCH[0], PATCH[1], channels] += by
    return f


def salt(f):
    """Encoder outliers: single pixels 40 off in single frames, never two side by side."""
    for t, (y, x) in enumerate(
        [(8, 8), (12, 30), (20, 15), (30, 40), (25, 6), (16, 22)]
    ):
        f[t, y, x, :3] += 40
    return f


def outside(f):
    """Grey, flashing and steady, everywhere the region leaves out."""
    f[:, ~REG, :3] = BG
    f[::2, ~REG, :3] = 0
    return f


def median_agrees():
    rng = np.random.default_rng(7)
    out = []
    for n in (1, 2, 5, 24):  # odd and even counts
        x = rng.uniform(0, 255, (n, 300, 3)).astype(np.float32)
        x[rng.random(x.shape) < 0.3] = np.nan
        x[:, :5] = np.nan  # pixels with no frame left
        with warnings.catch_warnings():  # numpy warns on the all-NaN pixels
            warnings.simplefilter("ignore")
            want = np.nanmedian(x, axis=0)
        out.append(np.allclose(cb.median0(x), want, equal_nan=True))
    return out


def errs(frames, is_card, embers=None):
    return cb.measure("t", frames, REG, BACKS if is_card else None, embers)


def fails_with(word):
    return lambda e: any(word in (x or "") for x in e)


def passes(e):
    return not e


def refused_css(text):
    """card_backgrounds refuses this wall.css."""
    with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
        f.write(text)
    try:
        cb.card_backgrounds(pathlib.Path(f.name))
        return False
    except SystemExit:
        return True
    finally:
        pathlib.Path(f.name).unlink()


LEFT, LINE, RIGHT = (slice(10, 20), slice(10, 15)), (slice(10, 20), slice(15, 16)), (
    slice(10, 20), slice(16, 21))  # fmt: skip
EMBER = (255, 150, 40, 200)

cases = [
    ("clean portrait", lambda: errs(portrait(), False), passes),
    ("clean card", lambda: errs(card(), True), passes),
    ("isolated noisy pixels", lambda: errs(salt(portrait()), False), passes),
    ("portrait: grey in half the frames", lambda: errs(paint(portrait(), GREY), False),
     fails_with("stray")),
    ("portrait: grey in one frame", lambda: errs(paint(portrait(), GREY, ONE), False),
     fails_with("stray")),
    ("portrait: blue alone shifts 25 in one frame", lambda: errs(
        shift(portrait(0), 25, ONE, slice(2, 3)), False), fails_with("stray")),
    ("card: grey in one frame", lambda: errs(paint(card(), GREY, ONE), True),
     fails_with("stray")),
    ("card: grey in 5 of 24 frames", lambda: errs(paint(card(), GREY, slice(0, 5)), True),
     fails_with("stray")),
    ("card: a faint ghost in one frame", lambda: errs(paint(card(), GHOST, ONE), True),
     fails_with("stray")),
    ("card: a faint ghost in 11 of 24 frames", lambda: errs(
        paint(card(), GHOST, slice(0, 11)), True), fails_with("stray")),
    ("card: a warm ghost where compose drew no ember", lambda: errs(
        paint(card(), SKIN, ONE), True, drawn(slice(10, 12))), fails_with("stray")),
    ("card: a dark warm-grey flash", lambda: errs(paint(card(), (24, 20, 16, 255), ONE), True),
     fails_with("stray")),
    ("portrait: grey in every frame", lambda: errs(paint(portrait(), GREY, ALL), False),
     fails_with("off the slate")),
    ("card: grey in every frame", lambda: errs(paint(card(), GREY, ALL), True),
     fails_with("not clear")),
    ("flash just under the limit", lambda: errs(
        shift(portrait(0), cb.FLASH - 1, ONE), False), passes),
    ("flash just over the limit", lambda: errs(
        shift(portrait(0), cb.FLASH + 1, ONE), False), fails_with("stray")),
    # the patch sits off the glow, one frame 15 nearer it (under the flash limit): judged by
    # the median, not the nearest frame
    ("portrait just inside the glow", lambda: errs(shift(
        shift(portrait(0), cb.PLATE_OFF - 1, ALL), -15, ONE), False), passes),
    ("portrait just off the glow", lambda: errs(shift(
        shift(portrait(0), cb.PLATE_OFF + 1, ALL), -15, ONE), False),
     fails_with("off the slate")),
    ("card just inside clear", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX - 1), ALL), True), passes),
    ("card just past clear", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1), ALL), True), fails_with("not clear")),
    ("card past clear in all frames but one", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1), slice(1, None)), True),
     fails_with("not clear")),
    ("card faint in half the frames: the median reads clear", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1)), True), passes),
    # faint in one half; clear under an ember's glow in the other, which still counts
    ("clear frames under an ember's glow still count", lambda: errs(
        paint(card(), (BG, BG, BG, cb.ALPHA_MAX + 1), slice(N // 2, None)), True,
        drawn(HALF)), passes),
    ("grey in one frame in a corner of the region", lambda: errs(
        paint(portrait(), GREY, ONE, (slice(4, 7), slice(4, 7))), False),
     fails_with("stray")),
    ("an ember over half a grey flash leaves the other half measured", lambda: errs(
        paint(paint(card(), GREY, ONE), EMBER, ONE, LEFT), True, drawn(ONE, LEFT)),
     fails_with("stray")),
    ("a 1 px ghost line between embers", lambda: errs(
        paint(paint(paint(card(), EMBER, ONE, LEFT), GHOST, ONE, LINE), EMBER, ONE, RIGHT),
        True, drawn(ONE, LEFT) | drawn(ONE, RIGHT)), fails_with("stray")),
    ("grey outside the region", lambda: errs(outside(portrait()), False), passes),
    ("a copy of the wrong size", lambda: errs(portrait()[:, :-1], False), fails_with("want")),
    ("median0 agrees with numpy's nanmedian, NaN and all", median_agrees, all),
    ("an empty region", lambda: cb.measure("t", portrait(), np.zeros((H, W), bool)),
     fails_with("no backdrop")),
    ("wall.css gives dark and light card backgrounds",
     lambda: [BACKS.min() < 40, BACKS.max() > 230, len(BACKS) >= 2], all),
    ("a wall.css with one card background is refused",
     lambda: refused_css(":root { --card-bg: #1c1a18; }"), bool),
    ("a wall.css with only light card backgrounds is refused", lambda: refused_css(
        ":root { --card-bg: #f9f6f3; --wall-bg: #eae7e4; --card-quiet: #f1eeeb; }"), bool),
    ("a wall.css with only dark card backgrounds is refused", lambda: refused_css(
        ":root { --card-bg: #1c1a18; --wall-bg: #12100e; --card-quiet: #161412; }"), bool),
    ("a loop with a frame too few", lambda: cb.measure("t", portrait(), REG, n=N + 1),
     fails_with("frames")),
]  # fmt: skip
for rgba in EMBERS:
    for frames, when in ((HALF, "half"), (ALL, "every"), (ONE, "one")):
        cases.append((f"card: ember {rgba} where compose drew it, in {when} frame(s)",
                      lambda rgba=rgba, frames=frames: errs(
                          paint(card(), rgba, frames), True, drawn(frames)),
                      passes))  # fmt: skip


def floor_case(total, by_arm):
    """Floors one pixel over a region of `total` px, `by_arm` of them by the forearm."""
    reg = np.zeros((640, 640), bool)
    x0, y0, x1, y1 = HEPH.watch
    reg[600:, :] = True
    reg[y0:y1, x0:x1].flat[:by_arm] = True
    reg.flat[np.flatnonzero(reg)[total:]] = False
    return cb.floors(HEPH, "t", reg, None, int(reg.sum()) + 1, by_arm + 1)


def at_floors():
    reg = np.ones((640, 640), bool)
    x0, y0, x1, y1 = HEPH.watch
    return cb.floors(HEPH, "t", reg, None, reg.size, (x1 - x0) * (y1 - y0))


def watch_moves_with_crop():
    """The watch patch in a card's pixels follows the character's own crop: Athena's threads
    patch, x 60 to 300 of her square, starts 48 crop px in (her crop starts at 12)."""
    size = ATHENA.sizes["1x"]
    x0, y0, x1, y1 = cb.watch(ATHENA, size)
    sx = size[0] / (ATHENA.crop[2] - ATHENA.crop[0])
    return [x0 == round(48 * sx), x1 == round(288 * sx), cb.watch(ATHENA, None) == ATHENA.watch]


def lanczos_reach():
    """A card pixel reading within the filter's reach of a moving source pixel is left out,
    across and along, and corner-wise (the filter's footprint is a square)."""
    still = np.ones((640, 640), bool)
    still[320, 320] = False
    size = HEPH.sizes["1x"]
    reg = cb.region(HEPH, still, size)
    X0, Y0, X1, Y1 = HEPH.crop
    sx, sy = size[0] / (X1 - X0), size[1] / (Y1 - Y0)
    cx, cy = int((320 - X0) * sx), int((320 - Y0) * sy)
    near = int((320 + 6 - X0) * sx)  # 6 source px off: inside 3 output px of reach
    far = int((320 + 40 - X0) * sx)
    diag_y = int((320 + 5 - Y0) * sy)  # 5 px off on both axes
    diag_x = int((320 + 5 - X0) * sx)
    return [
        not reg[cy, near],
        bool(reg[cy, far]),
        not reg[diag_y, diag_x],
        not reg[cy, cx],
    ]


def wholly_still():
    """A card pixel whose box straddles the eroded edge of a moving area is left out."""
    still = np.ones((640, 640), bool)
    still[:, :330] = False
    size = HEPH.sizes["1x"]
    reg = cb.region(HEPH, still, size)
    X0, _, X1, _ = HEPH.crop
    sx = size[0] / (X1 - X0)
    reach = int(np.ceil(cb.LANCZOS_A / sx))
    cols = np.nonzero(reg[100])[0]
    return [X0 + cols.min() / sx >= 330 + reach - 1e-6]


def region_follows_crop():
    """A card's region is cut from the character's own crop: a still column at x 12 to 19 of
    the square is Athena's first card columns (her crop starts at 12) and none of Heph's (his
    starts at 20, where the square moves)."""
    still = np.zeros((640, 640), bool)
    still[:, 12:20] = True
    still[:, 200:400] = True  # room for the erosion's reach
    a = cb.region(ATHENA, still, ATHENA.sizes["2x"])
    h = cb.region(HEPH, still, HEPH.sizes["2x"])
    return [bool(a[:, 0].all()), a.shape == (584, 564), not h[:, :4].any()]


def compose_embers():
    """ember_masks follows compose's own layer: something drawn in the burst's frames, the mask
    grows by the bleed, and frames line up with the card's."""
    size = HEPH.sizes["1x"]
    m = cb.ember_masks(HEPH, size)
    burst = m[FX.burst + 2].sum()
    return [
        m.shape == (HEPH.frames, size[1], size[0]),
        burst > 0,
        m.any(axis=(1, 2)).all(),
        cb.ember_masks(ATHENA, ATHENA.sizes["1x"]) is None,  # she has none
    ]


def compose_short_take():
    """compose.py refuses a take that is not its loop's length."""
    from PIL import Image

    with tempfile.TemporaryDirectory() as d:
        src = pathlib.Path(d) / "keyed"
        src.mkdir()
        for i in range(3):
            Image.new("RGBA", (640, 640)).save(src / f"{i + 1:03d}.png")
        try:
            compose.main(HEPH, src, pathlib.Path(d) / "card")
            return False
        except SystemExit:
            return True


def spark_fits(spare):
    """compose's embers for Heph with a loop `spare` frames longer than his last spark needs:
    True when they build, False when refused."""
    import dataclasses

    need = FX.burst + max(s["life"] for s in FX.sparks) + 1
    try:
        compose.Field(dataclasses.replace(HEPH, frames=need + spare))
        return True
    except SystemExit:
        return False


REAL = {}  # compose's real ember masks on the 1x card, made once
BLEED = 2  # px: VP9's chroma smear past a drawn ember, measured on the 2x and 1x cards


def real_embers(paint_ring):
    """compose's own layer through ember_masks, on the 1x card in the burst's frame: its embers
    painted where it drew them pass; a faint ghost ring just past the encoder's bleed fails.
    Measured around the burst only, which keeps the case quick."""
    from scipy import ndimage

    size, t = HEPH.sizes["1x"], FX.burst + 2
    if not REAL:
        REAL["masks"] = cb.ember_masks(HEPH, size)
    drawn_t = cb.to_card(np.asarray(FX.layer(t).getchannel("A")) > 0, size) > 0
    away = ndimage.distance_transform_cdt(~drawn_t, metric="chessboard")
    f = np.zeros((HEPH.frames, size[1], size[0], 4), np.float32)
    f[t][drawn_t] = EMBER
    if (
        paint_ring
    ):  # 1 px past BLEED, not cb.EMBER_BLEED: one px more excusal fails this
        f[t][away == BLEED + 1] = GHOST
    reg = away <= BLEED + 12
    return cb.measure("t", f, reg, BACKS, REAL["masks"], HEPH.frames)


def poster_case(card, patch, embers=True):
    """A poster with `patch` painted in its backdrop; a card's with compose's ember mask, or
    with none (embers=False: a character without embers)."""
    reg = np.zeros((H, W), bool)
    reg[4:36, 4:44] = True
    if card:
        img = np.zeros((H, W, 4), np.float32)
    else:
        img = np.concatenate([backdrop(H, W), np.full((H, W, 1), 255.0)], -1)
    if patch:
        img[PATCH] = patch
    mask = np.zeros((H, W), bool)
    if card and patch == EMBER:
        mask[PATCH] = True
    return cb.poster("t", img, reg, mask if card and embers else None, card)


cases += [
    ("compose refuses a take of the wrong length", compose_short_take, bool),
    ("compose's embers build in a loop just long enough for the last spark", lambda: spark_fits(0),
     bool),
    ("compose refuses a loop one frame too short for a spark", lambda: spark_fits(-1),
     lambda ok: ok is False),
    ("compose's own embers, painted where it drew them, pass", lambda: real_embers(False),
     passes),
    ("a faint ghost just past the embers' bleed fails", lambda: real_embers(True),
     fails_with("stray")),
    ("a clean portrait poster", lambda: poster_case(False, None), passes),
    ("a portrait poster with a grey patch", lambda: poster_case(False, GREY),
     fails_with("off the slate")),
    ("a clean card poster", lambda: poster_case(True, None), passes),
    ("a card poster with a faint grey patch", lambda: poster_case(True, GHOST),
     fails_with("not clear")),
    ("a card poster's ember where compose drew one", lambda: poster_case(True, EMBER), passes),
    ("a card poster with no embers: a clean one passes", lambda: poster_case(True, None, False),
     passes),
    ("a card poster with no embers is judged clear, not on the glow",
     lambda: poster_case(True, GHOST, False), fails_with("not clear")),
    ("a poster of the wrong size", lambda: cb.poster("t", np.zeros((H, W + 1, 4)), REG),
     fails_with("want")),
    ("a region one under its floor", lambda: floor_case(5000, 100), fails_with("backdrop px")),
    ("a region one under its forearm floor", lambda: floor_case(5000, 100),
     fails_with("forearm")),
    ("a region at its floors", at_floors, passes),
    ("the watch patch follows the character's crop", watch_moves_with_crop, all),
    ("a card's region follows the character's crop", region_follows_crop, all),
    ("card region keeps clear of the resize's reach", lanczos_reach, all),
    ("card region keeps only wholly still boxes", wholly_still, all),
    ("ember masks come from compose's own layer", compose_embers, all),
]  # fmt: skip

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
