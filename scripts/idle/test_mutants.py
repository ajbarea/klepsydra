# /// script
# requires-python = ">=3.12"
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
import queue
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
CSS = HERE.parents[1] / "src/fleet/wall.css"
THEME = HERE.parents[1] / "src/fleet/themes/kourai.json"
SCRIPTS = ("check_backdrop.py", "key.py", "compose.py", "ratchet.py", "character.py", "cut.py", "hevc.py")
CHECK, KEY, RATCHET = "test_check_backdrop.py", "test_key.py", "test_ratchet.py"
CHAR, CUT = "test_character.py", "test_cut.py"
MAIN, HEVC = "test_check_main.py", "test_hevc.py"
FACES = HERE.parents[1] / "src/fleet/faces/kourai"
JOBS = 4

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
    ("check_backdrop.py", "    if by_patch < least_watch:", "    if False:", CHECK),
    ("check_backdrop.py", "    if not (dark and light):", "    if False:", CHECK),
    ("check_backdrop.py", "light = found and (rgb.min(-1) > 192).any()", "light = True", CHECK),
    ("check_backdrop.py", "    if img.shape[:2] != reg.shape:", "    if False:", CHECK, CRASH_OK),
    ("check_backdrop.py", '"] if bad else []', '"] if False else []', CHECK),
    ("check_backdrop.py", "dark = found and (rgb.max(-1) < 64).any()", "dark = True", CHECK),
    # check_backdrop.py: main, the entry point
    ("check_backdrop.py", "    return 1 if errs else 0", "    return 0", MAIN),
    ("check_backdrop.py", "        errs += floors(ch, name, reg, size, least, least_watch)",
     "        floors(ch, name, reg, size, least, least_watch)", MAIN),
    ("check_backdrop.py", "backs if size else None, embers, ch.frames)",
     "backs if size else None, embers)", MAIN),
    ("check_backdrop.py", "        errs += poster(name, img, regions[size], embers, card=bool(size))",
     "        poster(name, img, regions[size], embers, card=bool(size))", MAIN),
    ("check_backdrop.py", "        masks = ember_masks(ch, size) if size else None",
     "        masks = np.ones((1, *regions[size].shape), bool) if size else None", MAIN),
    ("check_backdrop.py", "np.where(embers, 0, img[..., 3])", "np.zeros_like(img[..., 3])",
     CHECK),
    ("check_backdrop.py", "    if card:\n        alpha", "    if embers is not None:\n        alpha", CHECK),
    ("check_backdrop.py", "    if args.still and not args.character:", "    if False:", MAIN),
    ("check_backdrop.py", "for name in [args.character] if args.character else character.names():",
     "for name in character.names():", MAIN),
    ("check_backdrop.py", "    crop = still[y0:y1, x0:x1]", "    crop = still[:, : x1 - x0]", CHECK),
    ("check_backdrop.py", "sx, sy = size[0] / (cx1 - cx0), size[1] / (cy1 - cy0)",
     "sx, sy = size[0] / 640, size[1] / 640", CHECK),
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
    ("check_backdrop.py", "for i in range(ch.frames)", "for i in range(1)", CHECK),
    # compose.py
    ("compose.py", "    if (n := len(list(src_dir.glob(\"*.png\")))) != ch.frames:", "    if False:", CHECK, CRASH_OK),
    ("compose.py", "        if any(self.burst + s[\"life\"] >= self.n for s in self.sparks):", "        if False:",
     CHECK),
    ("compose.py", "self.burst + s[\"life\"] >= self.n", "self.burst + s[\"life\"] > self.n", CHECK),
    # key.py
    ("key.py", "return np.abs(g1 - g0) > STEP * d_raw + SLACK",
     "return np.abs(g1 - g0) < STEP * d_raw + SLACK", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.15, 2", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.15, 0.25", KEY),
    ("key.py", "STEP, SLACK = 0.15, 0.1", "STEP, SLACK = 0.1, 0.1", KEY),
    ("key.py", "    jumps |= amplified(prev[0], first[0], prev[1], first[1])", "    pass", KEY),
    ("key.py", "            jumps |= amplified(prev[0], im8, prev[1], g)", "            pass", KEY),
    ("key.py", "    return steps", "    return 0", KEY),
    ("key.py", "    return 1 if main(*paths, ch.grey, ch.pockets_above, ch.smoke) else 0",
     "    return 0 if main(*paths, ch.grey, ch.pockets_above, ch.smoke) else 0", KEY),
    ("key.py", "main(*paths, ch.grey, ch.pockets_above, ch.smoke)", "main(*paths, 55.0, ch.pockets_above, ch.smoke)", KEY),
    ("key.py", "iterations=10) if smoke else np.zeros_like(purple)", "iterations=10)", KEY),
    ("key.py", "return Image.fromarray(u8(cut(im, g, im, bg)), \"RGBA\")",
     "return Image.fromarray(u8(cut(im, g * 0, im, bg)), \"RGBA\")", KEY),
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
    # character.py
    ("character.py", "    if not inside(ch.crop):", "    if False:", CHAR),
    ("character.py", "    if not inside(ch.watch):", "    if False:", CHAR),
    ("character.py", "    if min(ch.sizes[\"1x\"]) < 2:", "    if False:", CHAR),
    ("character.py", "x0 < x1 <= SQUARE and", "x0 < x1 <= SQUARE + 1 and", CHAR),
    ("character.py", "    if not 0 <= ch.start < ch.frames:", "    if False:", CHAR),
    ("character.py", "0 <= ch.start < ch.frames", "0 <= ch.start <= ch.frames", CHAR),
    ("character.py", '    if {copy for copy, _, _ in floors} != {"full", "2x", "1x"}:', "    if False:", CHAR),
    ("character.py", "        if e - s != ch.frames:", "        if False:", CHAR),
    ("character.py", "        if not 0 <= cut.xfade <= min(s, ch.frames):", "        if False:", CHAR),
    ("character.py", "0 <= cut.xfade <= min(s, ch.frames)", "0 <= cut.xfade < min(s, ch.frames)", CHAR),
    ("character.py", "0 <= cut.xfade <= min(s, ch.frames)", "0 <= cut.xfade <= s", CHAR),
    ("character.py", "0 <= cut.xfade <= min(s, ch.frames)", "0 <= cut.xfade <= min(s, ch.frames - 1)", CHAR),
    ("character.py", "        if x1 - x0 != y1 - y0 or x1 <= x0 or x0 < 0 or y0 < 0:", "        if False:", CHAR),
    ("character.py", " or x0 < 0 or y0 < 0:", ":", CHAR),
    ("character.py", "    if not re.fullmatch(r\"[0-9a-f]{64}\", ch.take_sha256):", "    if False:", CHAR),
    ("character.py", "    if not path.is_file():", "    if False:", CHAR, CRASH_OK),
    ("character.py", "    if not 0 <= ch.grey <= 255:", "    if False:", CHAR),
    ("character.py", "0 <= ch.grey <= 255", "0 <= ch.grey <= 256", CHAR),
    ("character.py", "    if not 0 < ch.pockets_above <= 1:", "    if False:", CHAR),
    ("character.py", "0 < ch.pockets_above <= 1", "0 <= ch.pockets_above <= 1", CHAR),
    ("character.py", "0 < ch.pockets_above <= 1", "0 < ch.pockets_above < 1", CHAR),
    ("character.py", "    if min(ch.fade) < 1:", "    if False:", CHAR),
    ("character.py", "    if min(ch.fade) < 1:", "    if min(ch.fade) < 2:", CHAR),
    ("character.py", "    if ch.frames < 2:", "    if False:", CHAR),
    ("character.py", "    if ch.frames < 2:", "    if ch.frames < 3:", CHAR),
    ("character.py", "    if ch.watch[0] < ch.crop[0] or ch.watch[1] < ch.crop[1]:", "    if False:", CHAR),
    ("character.py", " or x1 <= x0 or x0 < 0", " or x0 < 0", CHAR),
    ("character.py", "    except (KeyError, TypeError, ValueError) as e:", "    except ZeroDivisionError as e:", CHAR, CRASH_OK),
    ("character.py", "    if not isinstance(value, list) or len(value) != n:", "    if False:", CHAR, CRASH_OK),
    ("character.py", "    if not isinstance(c[\"smoke\"], bool):", "    if False:", CHAR),
    ("character.py", "key=lambda p: int(p.stem))", "key=lambda p: p.name)", CHAR),
    ("character.py", "    if isinstance(value, bool) or not isinstance(value, int):", "    if False:", CHAR),
    ("character.py", "    if isinstance(value, bool) or not isinstance(value, int):",
     "    if not isinstance(value, int):", CHAR),
    ("character.py", "    if isinstance(value, bool) or not isinstance(value, (int, float)):", "    if False:", CHAR),
    ("character.py", "    if isinstance(value, bool) or not isinstance(value, (int, float)):",
     "    if not isinstance(value, (int, float)):", CHAR),
    ("character.py", "    if extra := sorted(set(table) - set(keys)):", "    if False:", CHAR),
    ("character.py", "    if not isinstance(table, dict):", "    if False:", CHAR, CRASH_OK),
    ("character.py", '    if not isinstance(c["take_sha256"], str) or not isinstance(watch["name"], str):',
     "    if False:", CHAR, CRASH_OK),
    ("character.py", "    if min(min(a, b) for _, a, b in floors) < 1:", "    if False:", CHAR),
    ("character.py", "    if min(min(a, b) for _, a, b in floors) < 1:",
     "    if min(min(a, b) for _, a, b in floors) < 0:", CHAR),
    ("character.py", "    if ch.watch[0] >= ch.crop[2] or ch.watch[1] >= ch.crop[3]:", "    if False:", CHAR),
    ("character.py", " or ch.watch[1] >= ch.crop[3]:", ":", CHAR),
    # cut.py
    ("cut.py", "    if raw is None:", "    if False:", CUT, CRASH_OK),
    ("cut.py", "    if (got := sha256(take)) != ch.take_sha256:", "    if False:", CUT),
    ("cut.py", "    if x1 > im.width or y1 > im.height:", "    if False:", CUT),
    ("cut.py", " or y1 > im.height:", ":", CUT),
    ("cut.py", "    if len(files) < e:", "    if False:", CUT),
    ("cut.py", "    return 1 if bad else 0", "    return 0", CUT),
    ("cut.py", "SEAM = 1.6", "SEAM = 1.7", CUT),
    ("cut.py", "    if len(sys.argv) not in (3, 5):", "    if False:", CUT, CRASH_OK),
    ("cut.py", "    for f in files[s : e - k]:", "    for f in files[s:e]:", CUT),
    ("cut.py", "SEAM = 1.6", "SEAM = 1.5", CUT),
    ("cut.py", "    out[-k:] = seg[-k:] * (1 - a) + before * a", "    out[-k:] = seg[-k:]", CUT),
    ("cut.py", "(np.arange(1, k + 1) / (k + 1))", "(np.arange(1, k + 1) / k)", CUT),
    ("character.py", "    if not re.fullmatch(r\"[a-z][a-z0-9-]*\", name):", "    if False:", CHAR),
    ("cut.py", "            shutil.copyfile(f, dst / f.name)", "            pass", CUT),
    # hevc.py
    ("hevc.py", "    if done.returncode:", "    if False:", HEVC),
    ("hevc.py", "        if not 8 <= n <= b - a:", "        if False:", HEVC, CRASH_OK),
    ("hevc.py", '    if entry != b"hvc1":', "    if False:", HEVC),
    ("hevc.py", "    if not any(kind(n)[0] < VPS for n in mine):", "    if False:", HEVC),
    ("hevc.py", "    if bad := faults(d):", "    if False:", HEVC),
    ("hevc.py", "    if len(alpha) != len(rgb):", "    if False:", HEVC, CRASH_OK),
    ("hevc.py", "                d[i] |= 0x80 >> bit % 8", "                pass", HEVC),
    ("hevc.py", "    d[at] = d[at] & 0x8F | 0x10", "    d[at] = d[at] & 0x8F", HEVC),
    ("hevc.py", "    out = (rgb * 255 / np.maximum(alpha, 1)[..., None])", "    out = rgb", HEVC),
    ("hevc.py", "    alpha = np.maximum(alpha, rgb.max(-1))", "    alpha = alpha.astype(np.float32)", HEVC),
    # build.sh
    ("build.sh", "is not a character's name\" >&2; exit 2; }", "is not a character's name\" >&2; true; }", CHAR),
    ("build.sh", "character.toml in $here\" >&2; exit 2; }", "character.toml in $here\" >&2; true; }", CHAR),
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
    """A copy of scripts/idle, the wall.css the check reads, the theme test_character reads and
    the loops test_hevc reads, in their places."""
    idle = tmp / "scripts/idle"
    # the scripts, and each character's config and baselines some tests read
    shutil.copytree(HERE, idle, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp / "src/fleet").mkdir(parents=True)
    shutil.copy(CSS, tmp / "src/fleet/wall.css")
    (tmp / "src/fleet/themes").mkdir()
    shutil.copy(THEME, tmp / "src/fleet/themes/kourai.json")
    (tmp / "src/fleet/faces/kourai").mkdir(parents=True)
    for loop in [*FACES.glob("*-idle.mp4"), *FACES.glob("*-idle.webm")]:
        shutil.copy(loop, tmp / "src/fleet/faces/kourai")
    return idle


def failed_cases(idle, test, crashes=False):
    """The test's failed cases, crashes left out unless counted; the scripts' own report lines
    (the check's 'FAIL t: ...', key.py's 'FAIL 8 frames; ...') are not cases."""
    # -B: Python tells a cached module from its source by size and whole second only, so of two
    # mutants of one size in one second, the second would run as the first (#1230).
    out = subprocess.run([sys.executable, "-I", "-B", str(idle / test)], capture_output=True,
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
    idle = tree(pathlib.Path(d) / "whole")
    for test in (CHECK, KEY, RATCHET, MAIN, CHAR, CUT, HEVC):
        code, failed = failed_cases(idle, test)
        if code or failed:
            bad += 1
            print("FAIL unmutated:", test, "is red", failed[:3])
    # Four at a time, each worker in a copy of its own; the report keeps the list's order.
    trees = queue.SimpleQueue()
    for k in range(JOBS):
        trees.put(tree(pathlib.Path(d) / str(k)))

    def run(mutant):
        """What is wrong with the mutant's text, or whether its test killed it."""
        path, old, new, test, *crash_ok = mutant
        idle = trees.get()
        try:
            src = (idle / path).read_text()
            if src.count(old) != 1:
                return None
            (idle / path).write_text(src.replace(old, new))
            try:
                code, failed = failed_cases(idle, test, crashes=bool(crash_ok))
            finally:
                (idle / path).write_text(src)
            return code != 0 and bool(failed)
        finally:
            trees.put(idle)

    with ThreadPoolExecutor(JOBS) as pool:
        for (path, old, new, *_), killed in zip(MUTANTS, pool.map(run, MUTANTS), strict=True):
            bad += not killed
            if killed is None:
                print(f"FAIL {path}: the mutant's text is not there exactly once: {old}")
                continue
            print(
                "ok  " if killed else "FAIL survived:",
                f"{path}: {old.strip()} -> {new.strip()}",
            )
print(f"{len(MUTANTS)} mutants")
sys.exit(1 if bad else 0)
