"""A card's loop for Safari, which draws no VP9 alpha: HEVC with alpha in an mp4 (klepsydra#1061).

Written to Apple's "HEVC Video with Alpha Interoperability Profile" 0.9: one track, `hvc1`, the
picture in layer 0 and its alpha in layer 1. x265 (4.1 on, built with alpha) writes both layers, but
three things in the profile it leaves to us, and no decoder here would notice them missing:
  - the alpha layer's range flag says full range, as its values 0 to 255 are;
  - the colours are premultiplied, which Apple recommends, and the file says so (soft smoke drawn
    from straight alpha is reported to come out solid in Safari);
  - the file names the profile's brand, `muxa`.

    hevc.py FRAMES OUT.mp4     encode a folder of RGBA frames (000.png ...), 24 fps

decode() holds the file to the profile, so check_backdrop.py, which build.sh runs next, does too.

IDLE_HEVC_FFMPEG names the ffmpeg to encode with, when the one on PATH has no x265 with alpha
(Ubuntu's 6.1 has not; BtbN's n8.1 build has). Reading needs any ffmpeg: each layer is handed to it
as a plain HEVC stream of its own.
"""

import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

VPS, SPS, PPS, SEI = 32, 33, 34, 39
ALPHA_INFO = 165  # the alpha channel information SEI (H.265 F.14.2.8)
CRF = 20  # nearer the frames than the VP9 copy, on a dark card and a light one, in 0.7 to 0.8 of its size
# The colours are the web's sRGB, said in the file so that no player guesses.
TAGS = "setparams=color_primaries=bt709:color_trc=iec61966-2-1:colorspace=bt709:range=tv"
START = b"\0\0\0\1"


def run(cmd, **kw):
    done = subprocess.run(cmd, capture_output=True, **kw)
    if done.returncode:
        raise SystemExit(f"{cmd[0]} failed: {done.stderr.decode(errors='replace').strip()[-400:]}")
    return done


def boxes(d, a, b):
    """Each mp4 box in d[a:b]: its type, and its content's start and end."""
    while a + 8 <= b:
        n, t = struct.unpack(">I4s", d[a : a + 8])
        if not 8 <= n <= b - a:
            raise SystemExit(f"an mp4 box {t!r} of {n} bytes does not fit")
        yield t, a + 8, a + n
        a += n


def find(d, path, a=0, b=None):
    for t, x, y in boxes(d, a, len(d) if b is None else b):
        if t == path[0]:
            return (x, y) if len(path) == 1 else find(d, path[1:], x, y)
    raise SystemExit(f"no {path[0].decode()} box")


def kind(nal):
    """A NAL unit's type and layer."""
    return (nal[0] >> 1) & 63, (nal[0] & 1) << 5 | nal[1] >> 3


def headers(d):
    """The parameter sets and SEI in the hvcC box: (start, end) of each NAL unit."""
    x, y = find(d, [b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd"])
    entry, start, end = next(boxes(d, x + 8, y))
    if entry != b"hvc1":
        raise SystemExit(f"the track is {entry.decode()}, not hvc1")
    k, _ = find(d, [b"hvcC"], start + 78, end)  # past the visual sample entry's own fields
    arrays, k, out = d[k + 22], k + 23, []
    for _ in range(arrays):
        (count,), k = struct.unpack(">H", d[k + 1 : k + 3]), k + 3
        for _ in range(count):
            (n,) = struct.unpack(">H", d[k : k + 2])
            out.append((k + 2, k + 2 + n))
            k += 2 + n
    return out


def layer(d, which):
    """Layer `which` as a plain HEVC stream: its NAL units, named layer 0, after the shared VPS."""
    nals = [bytes(d[a:b]) for a, b in headers(d)]
    a, b = find(d, [b"mdat"])
    while a + 4 < b:
        (n,) = struct.unpack(">I", d[a : a + 4])
        nals.append(bytes(d[a + 4 : a + 4 + n]))
        a += 4 + n
    out = [n for n in nals if kind(n)[0] == VPS]
    mine = [n for n in nals if kind(n)[1] == which and kind(n)[0] not in (VPS, SEI)]
    if not any(kind(n)[0] < VPS for n in mine):
        raise SystemExit(f"no pictures in layer {which}: was this x265 built with alpha?")
    out += [bytes([n[0] & 0xFE, n[1] & 7]) + n[2:] for n in mine]
    return b"".join(START + n for n in out)


def fields(stream, of="Sequence"):
    """The fields of a plain stream's first Sequence (or Video) Parameter Set as ffmpeg reads
    them: name -> (bit in its NAL unit, value)."""
    cmd = ["ffmpeg", "-hide_banner", "-f", "hevc", "-i", "-", "-frames:v", "1", "-c", "copy",
           "-bsf:v", "trace_headers", "-f", "null", "-"]  # fmt: skip
    said = run(cmd, input=stream).stderr.decode(errors="replace")
    part = re.split(r"(?:Video|Sequence|Picture) Parameter Set", said.split(f"{of} Parameter Set", 1)[1])[0]
    return {m[2]: (int(m[1]), int(m[3])) for m in re.finditer(r"(\d+)\s+(\w+)\s+[01]+ = (\d+)", part)}


def alpha_info(d):
    """Where the alpha channel information's payload starts."""
    for a, b in headers(d):
        if kind(d[a:b]) == (SEI, 0) and d[a + 2] == ALPHA_INFO:
            return a + 4
    raise SystemExit("no alpha channel information")


def mark(d):
    """Set, in the file's bytes, what x265 leaves out: full range alpha, premultiplied, `muxa`."""
    bit, full = fields(layer(d, 1))["video_full_range_flag"]
    a, b = next((a, b) for a, b in headers(d) if kind(d[a:b]) == (SPS, 1))
    if not full:
        seen = 0  # ffmpeg's bit counts leave out the emulation prevention bytes, 0 0 [3]
        for i in range(a, b):
            if d[i] == 3 and i - a >= 2 and d[i - 2 : i] == b"\0\0":
                continue
            if seen == bit // 8:
                d[i] |= 0x80 >> bit % 8
                break
            seen += 1
    at = alpha_info(d)
    d[at] = d[at] & 0x8F | 0x10  # alpha_channel_use_idc = 1
    x, y = find(d, [b"ftyp"])
    brands = [bytes(d[i : i + 4]) for i in range(x + 8, y, 4)]
    if b"muxa" not in brands:
        i = x + 8 + 4 * brands.index(b"iso2")
        d[i : i + 4] = b"muxa"


def faults(d):
    """What in the file breaks Apple's profile, as far as x265 and mark() decide it."""
    x, y = find(d, [b"ftyp"])
    sets = sorted(kind(d[a:b]) for a, b in headers(d) if kind(d[a:b])[0] != SEI)
    base, alpha = fields(layer(d, 0)), fields(layer(d, 1))
    info = int.from_bytes(d[alpha_info(d) : alpha_info(d) + 4], "big")
    want = {
        "the brand muxa": b"muxa" in d[x + 8 : y],
        "one VPS, an SPS and a PPS for each layer": sets
        == [(VPS, 0), (SPS, 0), (SPS, 1), (PPS, 0), (PPS, 1)],
        "a VPS that says there is more than one layer": fields(layer(d, 0), "Video").get("vps_extension_flag", (0, 0))[1] == 1,
        "video range colours": base["video_full_range_flag"][1] == 0,
        "sRGB colours": [base.get(f, (0, 0))[1] for f in ("colour_primaries", "transfer_characteristics", "matrix_coefficients")]
        == [1, 13, 1],
        "full range alpha": alpha["video_full_range_flag"][1] == 1,
        "4:2:0 in both layers": base["chroma_format_idc"][1] == alpha["chroma_format_idc"][1] == 1,
        # cancel 0, use 001, depth 000, transparent 0, opaque 255 (9 bits each), incr 0, clip 0
        "premultiplied alpha, 0 to 255": info >> 5 == 0b0001000 << 20 | 255 << 2,
    }
    return [what for what, ok in want.items() if not ok]


def decode(path):
    """All frames as straight RGBA bytes (N, H, W, 4), each layer read on its own; a file that
    breaks Apple's profile is refused."""
    d = pathlib.Path(path).read_bytes()
    if bad := faults(d):
        raise SystemExit(f"{path}: not to Apple's profile: {', '.join(bad)}")
    size = fields(layer(d, 0))
    w, h = (size[f"pic_{s}_in_luma_samples"][1] for s in ("width", "height"))
    w -= 2 * size.get("conf_win_right_offset", (0, 0))[1]
    h -= 2 * size.get("conf_win_bottom_offset", (0, 0))[1]
    cmd = ["ffmpeg", "-v", "error", "-f", "hevc", "-i", "-"]
    sws = ["-sws_flags", "+accurate_rnd+bitexact+full_chroma_int"]
    rgb = run([*cmd, *sws, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], input=layer(d, 0)).stdout
    rgb = np.frombuffer(rgb, np.uint8).reshape(-1, h, w, 3).astype(np.float32)
    # The alpha is the luma as it was written, so no conversion may touch it; and taken alone, since
    # FFmpeg 6 calls this layer yuv420p and 8 yuva420p.
    luma = run([*cmd, "-vf", "extractplanes=y", "-f", "rawvideo", "-"], input=layer(d, 1)).stdout
    alpha = np.frombuffer(luma, np.uint8).reshape(-1, h, w)
    if len(alpha) != len(rgb):
        raise SystemExit(f"{path}: {len(rgb)} pictures but {len(alpha)} alphas")
    return straight(rgb, alpha)


def straight(rgb, alpha):
    """Premultiplied colours over their alpha, as straight RGBA. A player adds a colour even where the
    alpha says nothing is there, so a pixel counts as at least as solid as it is bright."""
    alpha = np.maximum(alpha, rgb.max(-1))
    out = (rgb * 255 / np.maximum(alpha, 1)[..., None]).round().clip(0, 255)
    return np.concatenate([out, alpha[..., None]], -1).astype(np.uint8)


def encode(folder, out):
    """Encode a folder's RGBA frames to `out`, premultiplied, and set what x265 leaves out."""
    with tempfile.TemporaryDirectory() as tmp:
        files = sorted(pathlib.Path(folder).glob("*.png"))
        for i, f in enumerate(files):
            px = np.asarray(Image.open(f).convert("RGBA")).astype(np.uint16)
            px[..., :3] = (px[..., :3] * px[..., 3:] + 127) // 255
            Image.fromarray(px.astype(np.uint8), "RGBA").save(f"{tmp}/{i:03d}.png", compress_level=1)
        x265 = f"log-level=error:info=0:frame-threads=1:open-gop=0:keyint={len(files)}"
        run([os.environ.get("IDLE_HEVC_FFMPEG", "ffmpeg"), "-v", "error", "-y", "-framerate", "24",
             "-i", f"{tmp}/%03d.png", "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format=yuva420p,{TAGS}",
             "-c:v", "libx265", "-preset", "slow", "-crf", str(CRF), "-x265-params", x265,
             "-tag:v", "hvc1", "-movflags", "+faststart", "-an", str(out)])  # fmt: skip
    d = bytearray(pathlib.Path(out).read_bytes())
    mark(d)
    pathlib.Path(out).write_bytes(d)


if __name__ == "__main__":
    encode(*sys.argv[1:])
