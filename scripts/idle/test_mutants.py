# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Every guard in the idle-loop scripts can fail (klepsydra#783). Each mutant below breaks one
thing in a copy of the scripts, and the test that covers it must then report a failed case (a
crash counts only for a guard whose job is to turn one into a named refusal). Every guard,
found in the scripts' syntax tree (an if that leads to an error, a returned list or an exit,
or a returned ternary that gives a list of failures), must be named by a mutant here, so a guard added without one fails
this file.

    uv run scripts/idle/test_mutants.py
"""

import ast
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
CSS = HERE.parents[1] / "src/fleet/wall.css"
SCRIPTS = ("check_backdrop.py", "key.py", "compose.py", "ratchet.py")
CHECK, KEY, RATCHET = "test_check_backdrop.py", "test_key.py", "test_ratchet.py"
MAIN = "test_check_main.py"

# A guard that turns a crash into a named refusal fails, when broken, by the crash itself.
CRASH_OK = True
# (file, original text, mutant text, the test that must report a failed case[, CRASH_OK])
MUTANTS = [
    # check_backdrop.py: the measure
    ("check_backdrop.py", "over = flash > FLASH", "over = flash > FLASH * 3", CHECK),
    ("check_backdrop.py", "    if over.any():", "    if False:", CHECK),
    ("check_backdrop.py", "    if (off > lim).any():", "    if False:", CHECK),
    ("check_backdrop.py", "ALPHA_MAX = 12.0", "ALPHA_MAX = 999.0", CHECK),
    ("check_backdrop.py", "PLATE_OFF = 22.0", "PLATE_OFF = 999.0", CHECK),
    ("check_backdrop.py", "med = median0(shown)", "med = np.nanmin(shown, axis=0)", CHECK),
    ("check_backdrop.py", "median0(np.where(ember, np.nan, alpha))",
     "np.nanmin(np.where(ember, np.nan, alpha), axis=0)", CHECK),
    ("check_backdrop.py", "return np.where(k > 0, (lo + hi) / 2, np.nan)",
     "return np.where(k > 0, hi, np.nan)", CHECK),
    ("check_backdrop.py", "np.abs(shown - med).max(-1)", "np.abs(shown - med).mean(-1)", CHECK),
    ("check_backdrop.py", "valid[:, reg] = ~ember", "valid[:, reg] = True", CHECK),
    ("check_backdrop.py", "for back in backs if card else", "for back in backs[:1] if card else",
     CHECK),
    ("check_backdrop.py", "flash = np.where(valid > 0, box / np.maximum(share, 1e-9), 0)",
     "flash = np.where(valid > 0, box, 0)", CHECK),
    ("check_backdrop.py", 'box = ndimage.uniform_filter(grid, size=(1, PATCH, PATCH), mode="constant")',
     "box = grid", CHECK),
    # check_backdrop.py: its guards
    ("check_backdrop.py", "    if n is not None and len(frames) != n:", "    if False:", CHECK),
    ("check_backdrop.py", "    if frames.shape[1:3] != reg.shape:", "    if False:", CHECK, CRASH_OK),
    ("check_backdrop.py", "    if not reg.any():", "    if False:", CHECK, CRASH_OK),
    ("check_backdrop.py", "    if total < least:", "    if False:", CHECK),
    ("check_backdrop.py", "    if by_arm < least_forearm:", "    if False:", CHECK),
    ("check_backdrop.py", "    if not (dark and light):", "    if False:", CHECK),
    ("check_backdrop.py", "light = found and (rgb.min(-1) > 192).any()", "light = True", CHECK),
    ("check_backdrop.py", "    if img.shape[:2] != reg.shape:", "    if False:", CHECK, CRASH_OK),
    ("check_backdrop.py", '"] if bad else []', '"] if False else []', CHECK),
    ("check_backdrop.py", "dark = found and (rgb.max(-1) < 64).any()", "dark = True", CHECK),
    # check_backdrop.py: main, the entry point
    ("check_backdrop.py", "    return 1 if errs else 0", "    return 0", MAIN),
    ("check_backdrop.py", "        errs += floors(name, reg, size, least, least_forearm)",
     "        floors(name, reg, size, least, least_forearm)", MAIN),
    ("check_backdrop.py", "backs if size else None, embers, compose.N)",
     "backs if size else None, embers)", MAIN),
    ("check_backdrop.py", "        errs += poster(name, img, region(still, size), embers)",
     "        poster(name, img, region(still, size), embers)", MAIN),
    ("check_backdrop.py", "embers = ember_masks(size, compose.N)[0] if size else None",
     "embers = np.ones(region(still, size).shape, bool) if size else None", MAIN),
    ("check_backdrop.py", "np.where(embers, 0, img[..., 3])", "np.zeros_like(img[..., 3])",
     CHECK),
    # check_backdrop.py: the regions and embers
    ("check_backdrop.py", "reach = math.ceil(LANCZOS_A * max(w / size[0], h / size[1]))",
     "reach = 1", CHECK),
    ("check_backdrop.py", "np.ones((3, 3)), iterations=reach", "None, iterations=reach", CHECK),
    ("check_backdrop.py", "return to_card(crop, size) >= 1 - 1e-6",
     "return to_card(crop, size) > 0", CHECK),
    ("check_backdrop.py", "ember = embers[:, reg] & (alpha >= SHOWS)", "ember = embers[:, reg]",
     CHECK),
    ("check_backdrop.py", "ember = embers[:, reg] & (alpha >= SHOWS)",
     "ember = np.ones_like(embers[:, reg])", CHECK),
    ("check_backdrop.py", "EMBER_BLEED = 2", "EMBER_BLEED = 40", CHECK),
    ("check_backdrop.py", "grow = np.ones((1, 3, 3), bool)", "grow = np.ones((1, 15, 15), bool)",
     CHECK),
    ("check_backdrop.py", "for i in range(n)", "for i in range(1)", CHECK),
    # compose.py
    ("compose.py", "    if (n := len(list(src_dir.glob(\"*.png\")))) != N:", "    if False:", CHECK, CRASH_OK),
    # key.py
    ("key.py", "return np.abs(g1 - g0) > STEP * d_raw + SLACK",
     "return np.abs(g1 - g0) < STEP * d_raw + SLACK", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.15, 2", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.15, 0.25", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.1, 0.1", KEY),
    ("key.py", "    jumps |= amplified(prev[0], first[0], prev[1], first[1])", "    pass", KEY),
    ("key.py", "            jumps |= amplified(prev[0], im8, prev[1], g)", "            pass", KEY),
    ("key.py", "    return steps", "    return 0", KEY),
    ("key.py", "return 1 if main(*(pathlib.Path(a) for a in argv[:5])) else 0",
     "return 0 if main(*(pathlib.Path(a) for a in argv[:5])) else 0", KEY),
    ("key.py", "    if not files:", "    if False:", KEY, CRASH_OK),
    ("key.py", "return ramp((R + B) / 2 - G, 20, 30) * ramp(B - G, 10, 20)",
     "return ((R + B) / 2 - G > 25) * ramp(B - G, 10, 20)", KEY),
    ("key.py", "gz = near * ramp(30 - sat, 0, 20)", "gz = near * (sat < 20)", KEY),
    ("key.py", "mix = ramp(90 - sat, 0, 90) * ramp(70 - diff, 0, 60) * purp",
     "mix = ramp(90 - sat, 0, 90) * (diff < 40) * purp", KEY),
    ("key.py", "(rimw * (1 - g))[..., None]", "rimw[..., None]", KEY),
    # ratchet.py
    ("ratchet.py", "    if mode == \"reset\":", "    if mode == \"never\":", RATCHET),
    ("ratchet.py", "    if mode != \"take\":", "    if False:", RATCHET),
    ("ratchet.py", "        if not old_take.exists():", "        if False:", RATCHET, CRASH_OK),
    ("ratchet.py", "        elif old_take.read_text().split() != [digest]:", "        elif False:",
     RATCHET),
    ("ratchet.py", "        if not path.exists():", "        if False:", RATCHET, CRASH_OK),
    ("ratchet.py", "        if old.shape != new.shape:", "        if False:", RATCHET, CRASH_OK),
    ("ratchet.py", "        elif (new != old).any():", "        elif (new < old).any():", RATCHET),
    ("ratchet.py", "        h.update(a.tobytes())", "        pass", RATCHET),
    ("ratchet.py", "    return 1 if errs else 0", "    return 0", RATCHET),
]  # fmt: skip
CRASH = re.compile(r"\b\w+(Error|Exception|Exit)\(")
OWN = re.compile(r"FAIL (t: |\d+ frames; )")


def sinks(body):
    """Whether a branch reports a failure: an error appended, a list returned, a raise, an exit."""
    for node in body:
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Return) and isinstance(
            node.value, (ast.List, ast.ListComp)
        ):
            return True
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                if (
                    call.func.attr == "append"
                    and getattr(call.func.value, "id", "") == "errs"
                ):
                    return True
    return False


def guards(path):
    """Each guard's condition, as written."""
    src = path.read_text()
    found = []
    for node in ast.walk(ast.parse(src)):
        test = None
        if isinstance(node, ast.If) and sinks(node.body):
            test = node.test
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.IfExp):
            # a list of failures, or an exit code
            if isinstance(node.value.body, (ast.List, ast.ListComp, ast.Constant)):
                test = node.value.test
        if test is not None and "__name__" not in ast.unparse(test):
            cond = ast.get_source_segment(src, test)
            found.append(
                f"if {cond}:" if isinstance(node, ast.If) else f" if {cond} else"
            )
    return found


def tree(tmp):
    """A copy of scripts/idle and the wall.css the check reads, in their places."""
    idle = tmp / "scripts/idle"
    idle.mkdir(parents=True)
    for f in HERE.iterdir():  # the scripts and the baselines some tests read
        if f.is_file():
            shutil.copy(f, idle / f.name)
    (tmp / "src/fleet").mkdir(parents=True)
    shutil.copy(CSS, tmp / "src/fleet/wall.css")
    return idle


def failed_cases(idle, test, crashes=False):
    """The test's failed cases, crashes left out unless counted; the scripts' own report lines
    (the check's 'FAIL t: ...', key.py's 'FAIL 8 frames; ...') are not cases."""
    out = subprocess.run([sys.executable, "-I", str(idle / test)], capture_output=True,
                         text=True, timeout=300)  # fmt: skip
    lines = [
        x for x in out.stdout.splitlines() if x.startswith("FAIL ") and not OWN.match(x)
    ]
    return out.returncode, [x for x in lines if crashes or not CRASH.search(x)]


bad = 0
for script in SCRIPTS:
    named = [m[1] for m in MUTANTS if m[0] == script]
    for cond in guards(HERE / script):
        if not any(cond in old for old in named):
            bad += 1
            print(f"FAIL {script}: no mutant for the guard `{cond}`")
with tempfile.TemporaryDirectory() as d:
    idle = tree(pathlib.Path(d))
    for test in (CHECK, KEY, RATCHET, MAIN):
        code, failed = failed_cases(idle, test)
        if code or failed:
            bad += 1
            print("FAIL unmutated:", test, "is red", failed[:3])
    for path, old, new, test, *crash_ok in MUTANTS:
        src = (idle / path).read_text()
        if src.count(old) != 1:
            bad += 1
            print(f"FAIL {path}: the mutant's text is not there exactly once: {old}")
            continue
        (idle / path).write_text(src.replace(old, new))
        try:
            code, failed = failed_cases(idle, test, crashes=bool(crash_ok))
        finally:
            (idle / path).write_text(src)
        killed = code != 0 and bool(failed)
        bad += not killed
        print(
            "ok  " if killed else "FAIL survived:",
            f"{path}: {old.strip()} -> {new.strip()}",
        )
print(f"{len(MUTANTS)} mutants")
sys.exit(1 if bad else 0)
