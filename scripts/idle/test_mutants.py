# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Every guard in check_backdrop.py and key.py can fail: each mutant below breaks one guard in a
copy of the scripts, and the test that covers it must then go red (klepsydra#783). A guard added
without a mutant here, or a mutant its test lets through, fails this file.

    uv run scripts/idle/test_mutants.py
"""

import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
CSS = HERE.parents[1] / "src/fleet/wall.css"
CHECK, KEY = "test_check_backdrop.py", "test_key.py"

# (file, original text, mutant text, the test that must go red)
MUTANTS = [
    ("check_backdrop.py", "over = flash > FLASH", "over = flash > FLASH * 3", CHECK),
    ("check_backdrop.py", "    if over.any():", "    if False:", CHECK),
    ("check_backdrop.py", "    if (off > lim).any():", "    if False:", CHECK),
    ("check_backdrop.py", '"not clear (alpha", ALPHA_MAX', '"not clear (alpha", 999', CHECK),
    ("check_backdrop.py", '"off the slate (by", PLATE_OFF', '"off the slate (by", 999', CHECK),
    ("check_backdrop.py", "med = np.nanmedian(shown, axis=0)", "med = np.nanmin(shown, axis=0)",
     CHECK),
    ("check_backdrop.py", "np.nanmedian(np.where(ember, np.nan, alpha), axis=0)",
     "np.nanmin(np.where(ember, np.nan, alpha), axis=0)", CHECK),
    ("check_backdrop.py", "np.abs(shown - med).max(-1)", "np.abs(shown - med).mean(-1)", CHECK),
    ("check_backdrop.py", "ember = embers[:, reg] & (alpha >= SHOWS)", "ember = embers[:, reg]",
     CHECK),
    ("check_backdrop.py", "ember = embers[:, reg] & (alpha >= SHOWS)",
     "ember = np.ones_like(embers[:, reg])", CHECK),
    ("check_backdrop.py", "valid[:, reg] = ~ember", "valid[:, reg] = True", CHECK),
    ("check_backdrop.py", "for back in backs if card else", "for back in backs[:1] if card else",
     CHECK),
    ("check_backdrop.py", "    if frames.shape[1:3] != reg.shape:", "    if False:", CHECK),
    ("check_backdrop.py", "    if not reg.any():", "    if False:", CHECK),
    ("check_backdrop.py", "    if total < least:", "    if False:", CHECK),
    ("check_backdrop.py", "    if by_arm < least_forearm:", "    if False:", CHECK),
    ("check_backdrop.py", "    if len(found) < 2:", "    if False:", CHECK),
    ("check_backdrop.py", "reach = math.ceil(LANCZOS_A * max(w / size[0], h / size[1]))",
     "reach = 1", CHECK),
    ("check_backdrop.py", "np.ones((3, 3)), iterations=reach", "None, iterations=reach", CHECK),
    ("check_backdrop.py", "return to_card(crop, size) >= 1 - 1e-6",
     "return to_card(crop, size) > 0", CHECK),
    ("check_backdrop.py", "flash = np.where(valid > 0, box / np.maximum(share, 1e-9), 0)",
     "flash = np.where(valid > 0, box, 0)", CHECK),
    ("check_backdrop.py", 'box = ndimage.uniform_filter(grid, size=(1, PATCH, PATCH), mode="constant")',
     "box = grid * share", CHECK),
    ("check_backdrop.py", "for i in range(n)", "for i in range(1)", CHECK),
    ("key.py", "return np.abs(g1 - g0) > STEP * d_raw + SLACK",
     "return np.abs(g1 - g0) < STEP * d_raw + SLACK", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.5", "STEP, SLACK = 0.15, 2", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.5", "STEP, SLACK = 0.1, 0.5", KEY),
    ("key.py", "    jumps |= amplified(prev[0], first[0], prev[1], first[1])", "    pass", KEY),
    ("key.py", "            jumps |= amplified(prev[0], im8, prev[1], g)", "            pass", KEY),
    ("key.py", "    return steps", "    return 0", KEY),
    ("key.py", "return ramp((R + B) / 2 - G, 20, 30) * ramp(B - G, 10, 20)",
     "return ((R + B) / 2 - G > 25) * ramp(B - G, 10, 20)", KEY),
    ("key.py", "gz = near * ramp(30 - sat, 0, 20)", "gz = near * (sat < 20)", KEY),
    ("key.py", "mix = ramp(90 - sat, 0, 90) * ramp(70 - diff, 0, 60) * purp",
     "mix = ramp(90 - sat, 0, 90) * (diff < 40) * purp", KEY),
]  # fmt: skip


def tree(tmp):
    """A copy of scripts/idle and the wall.css the check reads, in their places."""
    idle = tmp / "scripts/idle"
    idle.mkdir(parents=True)
    for f in HERE.glob("*.py"):
        shutil.copy(f, idle / f.name)
    (tmp / "src/fleet").mkdir(parents=True)
    shutil.copy(CSS, tmp / "src/fleet/wall.css")
    return idle


def red(idle, test):
    run = [sys.executable, "-I", str(idle / test)]
    return (
        subprocess.run(run, capture_output=True, text=True, timeout=300).returncode != 0
    )


bad = 0
with tempfile.TemporaryDirectory() as d:
    idle = tree(pathlib.Path(d))
    for test in (CHECK, KEY):
        if red(idle, test):
            bad += 1
            print("FAIL unmutated:", test, "is red")
    for path, old, new, test in MUTANTS:
        src = (idle / path).read_text()
        if src.count(old) != 1:
            bad += 1
            print(f"FAIL {path}: the mutant's text is not there exactly once: {old}")
            continue
        (idle / path).write_text(src.replace(old, new))
        try:
            killed = red(idle, test)
        finally:
            (idle / path).write_text(src)
        bad += not killed
        print(
            "ok  " if killed else "FAIL survived:",
            f"{path}: {old.strip()} -> {new.strip()}",
        )
print(f"{len(MUTANTS)} mutants")
sys.exit(1 if bad else 0)
