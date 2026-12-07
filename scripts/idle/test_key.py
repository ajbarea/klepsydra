# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""key.py's guards against #783: the matte is continuous in a pixel's colour, so it makes no
hard per-frame decision, and amplified() flags a step that changes LIT far past the take.

    uv run scripts/idle/test_key.py
"""

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import key  # noqa: E402

rng = np.random.default_rng(783)
# The steepest ramp in greyness() moves 1/10 per level, and saturation moves up to twice a
# channel's step, so a one-level nudge moves the key by at most about 0.2; a hard threshold
# moves it by 1.
STEP_MAX = 0.25


def continuity():
    """Random colours near the grey and the smoke, each nudged one level: the key barely moves,
    whether the pixel is in the band, the smoke zone, both or neither."""
    n = 20000
    centre = np.where(rng.random((n, 1)) < 0.5, key.BG, [[150, 90, 200]])
    base = np.clip(centre + rng.normal(0, 25, (n, 3)), 0, 255).astype(np.float32)
    nudged = np.clip(base + rng.integers(-1, 2, (n, 3)), 0, 255).astype(np.float32)
    worst = 0.0
    for band in (False, True):
        for zone in (False, True):
            b, z = np.full((n, 1), band), np.full((n, 1), zone)
            g0 = key.greyness(base[:, None], b, z)
            g1 = key.greyness(nudged[:, None], b, z)
            worst = max(worst, float(np.abs(g1 - g0).max()))
    return worst


def amplified_cases():
    a = np.full((4, 4, 3), 55, np.uint8)
    b = a.copy()
    b[0, 0] = (57, 55, 55)  # the take moves 2 levels
    lit_a = np.full((4, 4, 3), 100, np.uint8)
    lit_ok, lit_jump = lit_a.copy(), lit_a.copy()
    lit_ok[0, 0] = (110, 100, 100)  # LIT moves 10: within 4 x 2 + 20
    lit_jump[0, 0] = (55, 55, 55)  # LIT drops the key: 45
    return [
        not key.amplified(a, b, lit_a, lit_ok).any(),
        bool(key.amplified(a, b, lit_a, lit_jump)[0, 0]),
        int(key.amplified(a, b, lit_a, lit_jump).sum()) == 1,
    ]


def end_to_end(tmp, hard):
    """key.py on a tiny made-up loop: the backdrop grey with a figure whose edge drifts across
    the threshold; a hard-threshold matte (hard=True) must make it exit 1."""
    from PIL import Image

    raw = tmp / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for t in range(8):
        f = np.full((48, 48, 3), key.BG, np.float32)
        f[16:32, 16:32] = (150, 100, 70)  # the figure
        f[10:14, 10:38] = key.BG + 24 + 2 * (t % 2)  # a strip that drifts 2 levels
        Image.fromarray(f.astype(np.uint8)).save(raw / f"{t + 1:03d}.png")
    ramp = key.ramp
    if hard:
        key.ramp = lambda x, lo, hi: (x >= (lo + hi) / 2).astype(np.float32)
    try:
        out = tmp / ("hard" if hard else "soft")
        return key.main(
            raw, out / "lit", out / "keyed", out / "still.png", out / "count.png"
        )
    finally:
        key.ramp = ramp


def run_all():
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        return [
            ("a one-level nudge moves the key by at most STEP_MAX", continuity,
             lambda w: w <= STEP_MAX),
            ("amplified() passes a step the take explains, flags one it does not",
             amplified_cases, all),
            ("key.py on a smooth matte finds no jump", lambda: end_to_end(tmp, False),
             lambda steps: steps == 0),
            ("key.py on a hard-threshold matte exits on the jump", lambda: end_to_end(tmp, True),
             lambda steps: steps > 0),
        ]  # fmt: skip


bad = 0
for name, run, want in run_all():
    try:
        got = run()
        ok = want(got)
    except Exception as e:  # noqa: BLE001 - a crash is a failed case
        got, ok = repr(e), False
    bad += not ok
    print("ok  " if ok else "FAIL", name, got)
sys.exit(1 if bad else 0)
