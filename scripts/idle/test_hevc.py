# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0"]
# ///
"""hevc.py on the shipped Safari loops: each holds to Apple's profile and shows what the VP9 copy
shows, and each thing x265 leaves out is missed when it is taken back out (klepsydra#1061).

    uv run scripts/idle/test_hevc.py
"""

import pathlib
import subprocess
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import character  # noqa: E402
import hevc  # noqa: E402

FACES = pathlib.Path(__file__).resolve().parents[2] / "src/fleet/faces/kourai"
# Levels of 255, the mean over every pixel and frame. Both copies are lossy: the builds measured 1.8 between them.
GAP = 2.2


def shipped(name):
    return bytearray((FACES / f"{name}-idle.mp4").read_bytes())


def vp9(path, shape):
    cmd = ["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(path), "-sws_flags",
           "+accurate_rnd+bitexact+full_chroma_int", "-f", "rawvideo", "-pix_fmt", "rgba", "-"]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(shape)


def over(px, back):
    a = px[..., 3:].astype(np.float32) / 255
    return px[..., :3] * a + back * (1 - a)


def gap(name):
    """How far Safari's copy is from Chrome's, over a dark and a light card."""
    mine = hevc.decode(FACES / f"{name}-idle.mp4")
    theirs = vp9(FACES / f"{name}-idle.webm", mine.shape)
    return max(
        float(np.mean([np.abs(over(a, b) - over(c, b)).mean() for a, c in zip(mine, theirs)]))
        for b in (24.0, 250.0)
    )


def without(change):
    """The faults in Hephaestus's file once `change` has been made to its bytes."""
    d = shipped("hephaestus")
    change(d)
    return hevc.faults(d)


def straight(d):
    d[hevc.alpha_info(d)] &= 0x8F


def video_range(d):
    bit, full = hevc.fields(hevc.layer(d, 1))["video_full_range_flag"]
    a, b = next((a, b) for a, b in hevc.headers(d) if hevc.kind(d[a:b]) == (hevc.SPS, 1))
    assert full and d[a:b].count(b"\0\0\3", 0, bit // 8) <= 8
    for i in range(a, b):  # the byte whose change is the flag's
        was = d[i]
        d[i] = was & ~(0x80 >> bit % 8)
        if d[i] != was:
            try:
                got = hevc.fields(hevc.layer(d, 1)).get("video_full_range_flag", (0, 1))
            except SystemExit:
                got = (0, 1)
            if got == (bit, 0):
                return
        d[i] = was
    raise AssertionError("no byte holds the flag")


def unnamed(d):
    i = d.index(b"muxa")
    d[i : i + 4] = b"iso2"


def marked_again(d):
    for change in (straight, video_range, unnamed):
        change(d)
    hevc.mark(d)
    return d == shipped("hephaestus")


def refused(d, what):
    try:
        hevc.layer(d, what)
    except SystemExit as e:
        return str(e)
    return ""


CASES = [
    *((f"{n}: Apple's profile", lambda n=n: hevc.faults(shipped(n)), lambda e: e == []) for n in character.names()),
    *((f"{n}: what Chrome's copy shows", lambda n=n: gap(n), lambda g: 0 < g <= GAP) for n in character.names()),
    ("straight alpha is a fault", lambda: without(straight), lambda e: e == ["premultiplied alpha, 0 to 255"]),
    ("video range alpha is a fault", lambda: without(video_range), lambda e: e == ["full range alpha"]),
    ("no muxa brand is a fault", lambda: without(unnamed), lambda e: e == ["the brand muxa"]),
    ("mark() puts all three back, and nothing else", lambda: marked_again(shipped("hephaestus")), bool),
    ("a file with no alpha layer is refused", lambda: refused(shipped("hephaestus"), 2), lambda e: "no pictures in layer 2" in e),
]  # fmt: skip

bad = 0
for name, go, want in CASES:
    try:
        got = go()
        ok = want(got)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - a crash is a failed case
        got, ok = repr(e), False
    bad += not ok
    print("ok  " if ok else "FAIL", name, got if isinstance(got, float) or not ok else "")
sys.exit(1 if bad else 0)
