# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""character.py reads each character's config and refuses one that cannot make a loop, by name
(klepsydra#831); build.sh refuses a character with no config before it decodes anything.

    uv run scripts/idle/test_character.py
"""

import json
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import character  # noqa: E402


def with_config(tmp, edit, name="athena"):
    """Load `name`'s config after `edit` (old, new) replaced its text; the SystemExit's text,
    or "" when it loads."""
    text = (HERE / name / "character.toml").read_text()
    for old, new in edit:
        if not re.search(old, text, re.M):
            raise AssertionError(f"{old!r} not in {name}'s config")
        text = re.sub(old, new, text, count=1, flags=re.M)
    (tmp / name).mkdir(parents=True, exist_ok=True)
    (tmp / name / "character.toml").write_text(text)
    try:
        character.load(name, tmp)
        return ""
    except SystemExit as e:
        return str(e)


def real():
    """Both shipped configs load, at the sizes the wall expects (idle.js LOOP_1X_HEIGHT 292)."""
    h, a = character.load("hephaestus"), character.load("athena")
    return [
        character.names() == ["athena", "hephaestus"],
        h.sizes == {"2x": (564, 584), "1x": (282, 292)},
        a.sizes == {"2x": (564, 584), "1x": (282, 292)},
        h.cut is None and a.cut is not None,
        h.embers is not None and a.embers is None,
        list(a.loops) == ["athena-idle-full.webm", "athena-idle-full.mp4", "athena-idle.webm", "athena-idle-1x.webm", "athena-idle.mp4"],
        a.loops["athena-idle-1x.webm"] == ((282, 292), 24700, 1790),
        a.posters == {"athena-idle-full.webp": None, "athena-idle.webp": (564, 584)},
    ]  # fmt: skip


def theme_agrees():
    """The characters the wall moves (kourai.json's "idle") are the ones with a config: a loop
    the wall never plays, or a card whose stand files cut-portraits.py drops with no loop to
    play, fails here."""
    theme = json.loads((HERE.parents[1] / "src/fleet/themes/kourai.json").read_text())
    moving = sorted(c["face"] for c in theme["characters"].values() if "idle" in c)
    return moving == character.names()


def refused_name(name):
    try:
        character.load(name)
        return ""
    except SystemExit as e:
        return str(e)


def frame_order(d):
    d.mkdir(parents=True)
    for n in (2, 999, 1000, 10):
        (d / f"{n:03d}.png").write_bytes(b"")
    return [[p.stem for p in character.frames(d)] == ["002", "010", "999", "1000"]]


def build_refuses(name):
    """build.sh's exit code and message for a character with no config: refused before ffmpeg."""
    out = subprocess.run(["bash", str(HERE / "build.sh"), name, "/nonexistent.mp4"],
                         capture_output=True, text=True, timeout=60)  # fmt: skip
    return out.returncode, out.stderr


def run_all(tmp):
    t = iter(range(100))

    def cfg(*edit, name="athena"):
        return lambda: with_config(tmp / str(next(t)), edit, name)

    return [
        ("both configs load at the wall's sizes", real, all),
        ("an unchanged config loads", cfg(), lambda e: e == ""),
        ("a crop past the square is refused", cfg((r"^crop = .*", "crop = [12, 0, 641, 640]")),
         lambda e: "crop" in e and "not a box" in e),
        ("a crop at the square's edge loads", cfg((r"^crop = .*", "crop = [0, 0, 640, 640]")),
         lambda e: e == ""),
        ("a crop too narrow for a card copy is refused", cfg((r"^crop = \[12, 0, 630, 640\]", "crop = [0, 0, 1, 640]"),
                                                            (r"box = \[60, 60, 300, 330\]", "box = [0, 60, 300, 330]")),
         lambda e: "makes a card copy of (0, 292)" in e),
        ("an empty crop is refused", cfg((r"^crop = .*", "crop = [12, 0, 12, 640]")),
         lambda e: "crop" in e),
        ("a watch patch past the square is refused",
         cfg((r"box = \[60, 60, 300, 330\]", "box = [60, 60, 300, 641]")),
         lambda e: "watch" in e),
        ("a start past the loop is refused", cfg((r"^start = 0", "start = 76")),
         lambda e: "start 76" in e),
        ("the loop's last frame as start loads", cfg((r"^start = 0", "start = 75")),
         lambda e: e == ""),
        ("a negative start is refused", cfg((r"^start = 0", "start = -1")), lambda e: "start" in e),
        ("floors missing a copy are refused", cfg((r", 1x = \[24700, 1790\]", "")),
         lambda e: "floors" in e),
        ("a window that is not the loop's length is refused",
         cfg((r"^window = .*", "window = [11, 88]")), lambda e: "77 frames" in e),
        ("a crossfade with no frames before the window is refused",
         cfg((r"^xfade = 6", "xfade = 12")), lambda e: "crossfade of 12" in e),
        ("a crossfade of every frame before the window loads", cfg((r"^xfade = 6", "xfade = 11")),
         lambda e: e == ""),
        ("a cut that is not a square is refused",
         cfg((r"^crop = \[420, 0, 1500, 1080\]", "crop = [420, 0, 1500, 1000]")),
         lambda e: "not a square" in e),
        ("a cut off the take's top-left is refused",
         cfg((r"^crop = \[420, 0, 1500, 1080\]", "crop = [-1, 0, 1079, 1080]")),
         lambda e: "not a square" in e),
        ("Heph's config, with no cut, loads", cfg(name="hephaestus"), lambda e: e == ""),
        ("a take_sha256 that is no sha256 is refused", cfg((r'^take_sha256 = "[0-9a-f]{64}"', 'take_sha256 = "abc"')),
         lambda e: "not a sha256" in e),
        ("a grey past 255 is refused", cfg((r"^grey = 44", "grey = 256")), lambda e: "grey 256" in e),
        ("a grey of 255 loads", cfg((r"^grey = 44", "grey = 255")), lambda e: e == ""),
        ("pockets_above 0 is refused", cfg((r"^pockets_above = 0.7", "pockets_above = 0")),
         lambda e: "pockets_above" in e),
        ("pockets_above past 1 is refused", cfg((r"^pockets_above = 0.7", "pockets_above = 1.5")),
         lambda e: "pockets_above" in e),
        ("pockets_above 1 loads", cfg((r"^pockets_above = 0.7", "pockets_above = 1")), lambda e: e == ""),
        ("a fade of 0 px is refused", cfg((r"left = 2,", "left = 0,")), lambda e: "fade" in e),
        ("a fade of 1 px loads", cfg((r"left = 2,", "left = 1,")), lambda e: e == ""),
        ("a watch patch starting left of the crop is refused",
         cfg((r"box = \[60, 60, 300, 330\]", "box = [8, 60, 300, 330]")), lambda e: "starts outside the crop" in e),
        ("a watch patch at the crop's corner loads",
         cfg((r"box = \[60, 60, 300, 330\]", "box = [12, 0, 300, 330]")), lambda e: e == ""),
        ("an inverted cut is refused",
         cfg((r"^crop = \[420, 0, 1500, 1080\]", "crop = [500, 80, 420, 0]")), lambda e: "not a square" in e),
        ("a config with no [check] is refused by name", cfg((r"^\[check\][\s\S]*", "")),
         lambda e: "missing, unknown or of the wrong kind" in e and "'check'" in e),
        ("a fade with no foot is refused by name", cfg((r", foot = 72", "")),
         lambda e: "'foot'" in e),
        ("a crop of three numbers is refused by name", cfg((r"^crop = \[12, 0, 630, 640\]", "crop = [12, 0, 630]")),
         lambda e: "want 4 numbers" in e),
        ("smoke that is not true or false is refused", cfg((r"^smoke = false", 'smoke = "no"')),
         lambda e: "smoke is true or false" in e),
        ("a float for a whole number is refused", cfg((r"^frames = 76", "frames = 75.9")),
         lambda e: "frames wants a whole number" in e),
        ("true for a whole number is refused", cfg((r"^xfade = 6", "xfade = true")),
         lambda e: "xfade wants a whole number" in e),
        ("true for a number is refused", cfg((r"^grey = 44", "grey = true")),
         lambda e: "grey wants a number" in e),
        ("a crossfade longer than the loop is refused",
         cfg((r"^frames = 76", "frames = 4"), (r"^window = .*", "window = [80, 84]"), (r"^xfade = 6", "xfade = 5")),
         lambda e: "no more than the loop's 4" in e),
        ("a crossfade of the whole loop loads",
         cfg((r"^frames = 76", "frames = 4"), (r"^window = .*", "window = [80, 84]"), (r"^xfade = 6", "xfade = 4")),
         lambda e: e == ""),
        ("a value where a table goes is refused by name", cfg((r"^fade = .*", "fade = 3")),
         lambda e: "fade wants a table" in e),
        ("a number for the take's sha256 is refused by name",
         cfg((r'^take_sha256 = "[0-9a-f]{64}"', "take_sha256 = 5")), lambda e: "are text" in e),
        ("text for a number is refused", cfg((r"^grey = 44", 'grey = "44"')),
         lambda e: "grey wants a number" in e),
        ("a fractional crop is refused", cfg((r"^crop = \[12, 0, 630, 640\]", "crop = [12.7, 0, 630, 640]")),
         lambda e: "wants a whole number" in e),
        ("a float grey loads", cfg((r"^grey = 44", "grey = 43.5")), lambda e: e == ""),
        ("a misspelt section is refused by name", cfg((r"^\[embers\]", "[ember]"), name="hephaestus"),
         lambda e: "unknown key(s) ['ember']" in e),
        ("an unknown key in a section is refused by name", cfg((r"left = 2,", "left = 2, top = 3,")),
         lambda e: "unknown key(s) ['top'] in fade" in e),
        ("a floor of 0 is refused", cfg((r"1x = \[24700, 1790\]", "1x = [24700, 0]")),
         lambda e: "at least 1 px" in e),
        ("a negative floor is refused", cfg((r"full = \[158700, 16100\]", "full = [-1, 16100]")),
         lambda e: "at least 1 px" in e),
        ("floors of 1 px load", cfg((r"1x = \[24700, 1790\]", "1x = [1, 1]")), lambda e: e == ""),
        ("a watch patch past the crop's right is refused",
         cfg((r"box = \[60, 60, 300, 330\]", "box = [630, 60, 640, 330]")), lambda e: "lies past the crop" in e),
        ("a watch patch past the crop's foot is refused",
         cfg((r"^crop = \[12, 0, 630, 640\]", "crop = [12, 0, 630, 600]"),
             (r"box = \[60, 60, 300, 330\]", "box = [60, 600, 300, 640]")), lambda e: "lies past the crop" in e),
        ("a watch patch ending past the crop, starting in it, loads (Heph's ends at 640)",
         cfg((r"box = \[60, 60, 300, 330\]", "box = [629, 60, 640, 330]")), lambda e: e == ""),
        ("the characters the wall moves are the ones with a config", theme_agrees, bool),
        ("frames sort by number: 1000 after 999", lambda: frame_order(tmp / "order"), all),
        ("a loop of one frame is refused", cfg((r"^frames = 62", "frames = 1"), name="hephaestus"),
         lambda e: "no step to wrap" in e),
        ("a loop of two frames loads", cfg((r"^frames = 62", "frames = 2"), (r"^start = 32", "start = 1"),
                                           name="hephaestus"), lambda e: e == ""),
        ("build.sh refuses a character with no config, by name", lambda: build_refuses("nobody"),
         lambda r: r[0] == 2 and "no nobody/character.toml" in r[1]),
        # the copies are written under the name: a path would write them elsewhere
        ("build.sh refuses a path for a name", lambda: build_refuses("hephaestus/../athena"),
         lambda r: r[0] == 2 and "not a character's name" in r[1]),
        ("a path for a name is refused", lambda: refused_name("hephaestus/../athena"),
         lambda e: "not a character's name" in e),
        ("a name with no config is refused by name", lambda: refused_name("nobody"),
         lambda e: "no character 'nobody'" in e),
        ("an upper-case name is refused", lambda: refused_name("Athena"),
         lambda e: "not a character's name" in e),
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
        print("ok  " if ok else "FAIL", name, "" if ok else got)
sys.exit(1 if bad else 0)
