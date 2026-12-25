"""A Kourai character's idle loop as scripts/idle builds it, from <name>/character.toml beside
this file (klepsydra#831). The folder also holds the character's ratchet baselines (ratchet.py).

Every take is keyed as a 640 px square, the full copy's size: a take that is already the loop
(Hephaestus) is that square, and a Vids take is cut to it ([cut]: the square in the take, the
loop's frames and its crossfade; cut.py). The card copies are the crop of the square: the 1x
copy H1 px tall (idle.js LOOP_1X_HEIGHT), its width the crop's aspect rounded to an even number,
and the 2x copy twice it. A config that cannot make a loop is refused here, by name.

    character.load("athena")
"""

import dataclasses
import pathlib
import re
import tomllib

HERE = pathlib.Path(__file__).resolve().parent
SQUARE = 640
H1 = 292


@dataclasses.dataclass(frozen=True)
class Cut:
    crop: tuple  # x0, y0, x1, y1 of the square in the take's pixels
    window: tuple  # the loop's first frame and the frame after its last, in the take
    xfade: int  # its last frames blend toward the frames before its first


@dataclasses.dataclass(frozen=True)
class Embers:
    seed: int
    origin: tuple
    scale: float
    anvil: tuple
    hammer: tuple
    burst: int


@dataclasses.dataclass(frozen=True)
class Character:
    name: str
    dir: pathlib.Path
    take_sha256: str  # the take build.sh is given must be this file
    grey: float
    smoke: bool  # key.py unmixes purple smoke (Heph's), which lets the grey through
    frames: int
    start: int
    crop: tuple  # x0, y0, x1, y1 in the square
    fade: tuple  # left, right, foot, in square px
    pockets_above: float
    watch_name: str
    watch: tuple  # x0, y0, x1, y1 in the square
    floors: tuple  # (copy, least px, least in the watch patch): copy "full", "2x" or "1x"
    cut: Cut | None = None
    embers: Embers | None = None

    @property
    def sizes(self):
        """The card copies' (width, height): 2x and 1x."""
        x0, y0, x1, y1 = self.crop
        w1 = round(H1 * (x1 - x0) / (y1 - y0) / 2) * 2
        return {"2x": (2 * w1, 2 * H1), "1x": (w1, H1)}

    @property
    def loops(self):
        """Each shipped loop: file -> (card size or None for the full copy, floor, watch floor)."""
        least = dict((copy, (a, b)) for copy, a, b in self.floors)
        files = {
            f"{self.name}-idle-full.webm": "full",
            f"{self.name}-idle-full.mp4": "full",
            f"{self.name}-idle.webm": "2x",
            f"{self.name}-idle-1x.webm": "1x",
            f"{self.name}-idle.mp4": "2x",
        }
        return {
            f: (None if c == "full" else self.sizes[c], *least[c])
            for f, c in files.items()
        }

    @property
    def posters(self):
        """Each loop's first frame: file -> card size or None."""
        return {
            f"{self.name}-idle-full.webp": None,
            f"{self.name}-idle.webp": self.sizes["2x"],
        }


def inside(box):
    """Whether x0, y0, x1, y1 is a box with some area inside the square."""
    x0, y0, x1, y1 = box
    return 0 <= x0 < x1 <= SQUARE and 0 <= y0 < y1 <= SQUARE


def frames(folder):
    """A folder's frames (001.png ...) in frame order: by number, so 1000 follows 999."""
    return sorted(pathlib.Path(folder).glob("*.png"), key=lambda p: int(p.stem))


def names():
    """Every character with a config, sorted."""
    return sorted(p.parent.name for p in HERE.glob("*/character.toml"))


def load(name, root=HERE):
    """The character's config, or SystemExit naming what cannot make a loop."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        raise SystemExit(f"{name!r} is not a character's name: its files are named by it")
    path = pathlib.Path(root) / name / "character.toml"
    if not path.is_file():
        raise SystemExit(f"{path}: no such config, so no character {name!r}")
    try:
        ch = parse(name, path, tomllib.loads(path.read_text()))
    except (KeyError, TypeError, ValueError) as e:
        raise SystemExit(f"{path}: a key is missing, unknown or of the wrong kind: {e!r}") from None
    return check(path, ch)


def whole(value, what="a number"):
    """value when it is a whole number (TypeError otherwise): never a bool, a float or text."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{what} wants a whole number, got {value!r}")
    return value


def real(value, what="a number"):
    """value as a float when it is a number (TypeError otherwise): never a bool or text."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{what} wants a number, got {value!r}")
    return float(value)


def nums(value, n, kind=whole):
    """A list of n numbers as a tuple, each read by kind (whole or real); ValueError otherwise."""
    if not isinstance(value, list) or len(value) != n:
        raise ValueError(f"want {n} numbers, got {value!r}")
    return tuple(kind(v) for v in value)


def known(table, keys, where):
    """table when it names only keys (ValueError naming the rest): a misspelt section or key
    would otherwise load as absent."""
    if not isinstance(table, dict):
        raise TypeError(f"{where} wants a table, got {table!r}")
    if extra := sorted(set(table) - set(keys)):
        raise ValueError(f"unknown key(s) {extra} in {where}")
    return table


TOP = ("take", "take_sha256", "grey", "smoke", "frames", "start", "crop", "fade",
       "pockets_above", "cut", "embers", "check")  # fmt: skip


def parse(name, path, c):
    """The Character a parsed config describes (KeyError, TypeError or ValueError on a gap)."""
    known(c, TOP, "the config")
    fade = known(c["fade"], ("left", "right", "foot"), "fade")
    chk = known(c["check"], ("watch", "floors"), "[check]")
    watch = known(chk["watch"], ("name", "box"), "watch")
    floors = tuple(
        (copy, *nums(pair, 2))
        for copy, pair in sorted(known(chk["floors"], ("full", "2x", "1x"), "floors").items())
    )
    cut = None
    if "cut" in c:
        k = known(c["cut"], ("crop", "window", "xfade"), "[cut]")
        cut = Cut(nums(k["crop"], 4), nums(k["window"], 2), whole(k["xfade"], "xfade"))
    embers = None
    if "embers" in c:
        e = known(c["embers"], ("seed", "origin", "scale", "anvil", "hammer", "burst"), "[embers]")
        embers = Embers(whole(e["seed"], "seed"), nums(e["origin"], 2, real), real(e["scale"], "scale"),
                        nums(e["anvil"], 4, real), nums(e["hammer"], 3, real), whole(e["burst"], "burst"))  # fmt: skip
    if not isinstance(c["smoke"], bool):
        raise TypeError("smoke is true or false")
    if not isinstance(c["take_sha256"], str) or not isinstance(watch["name"], str):
        raise TypeError("take_sha256 and the watch's name are text")
    return Character(
        name=name,
        dir=path.parent,
        take_sha256=c["take_sha256"],
        grey=real(c["grey"], "grey"),
        smoke=c["smoke"],
        frames=whole(c["frames"], "frames"),
        start=whole(c["start"], "start"),
        crop=nums(c["crop"], 4),
        fade=tuple(whole(fade[k], f"fade {k}") for k in ("left", "right", "foot")),
        pockets_above=real(c["pockets_above"], "pockets_above"),
        watch_name=watch["name"],
        watch=nums(watch["box"], 4),
        floors=floors,
        cut=cut,
        embers=embers,
    )


def check(path, ch):
    """ch, or SystemExit naming what in it cannot make a loop."""
    floors = ch.floors
    if not inside(ch.crop):
        raise SystemExit(f"{path}: crop {list(ch.crop)} is not a box in the {SQUARE} px square")
    if min(ch.sizes["1x"]) < 2:
        raise SystemExit(f"{path}: crop {list(ch.crop)} makes a card copy of {ch.sizes['1x']} px")
    if not inside(ch.watch):
        raise SystemExit(f"{path}: watch {list(ch.watch)} is not a box in the {SQUARE} px square")
    if ch.watch[0] < ch.crop[0] or ch.watch[1] < ch.crop[1]:
        raise SystemExit(f"{path}: watch {list(ch.watch)} starts outside the crop {list(ch.crop)}")
    if ch.watch[0] >= ch.crop[2] or ch.watch[1] >= ch.crop[3]:
        raise SystemExit(f"{path}: watch {list(ch.watch)} lies past the crop {list(ch.crop)}: the card copies would watch nothing")
    if not re.fullmatch(r"[0-9a-f]{64}", ch.take_sha256):
        raise SystemExit(f"{path}: take_sha256 is not a sha256: {ch.take_sha256!r}")
    if not 0 <= ch.grey <= 255:
        raise SystemExit(f"{path}: grey {ch.grey:g} is not a level of 0 to 255")
    if not 0 < ch.pockets_above <= 1:
        raise SystemExit(f"{path}: pockets_above {ch.pockets_above:g} is not a share of the height")
    if min(ch.fade) < 1:
        raise SystemExit(f"{path}: fade {list(ch.fade)} wants each edge at least 1 px")
    if ch.frames < 2:
        raise SystemExit(f"{path}: a loop of {ch.frames} frame(s) has no step to wrap")
    if not 0 <= ch.start < ch.frames:
        raise SystemExit(f"{path}: start {ch.start} is not one of the loop's {ch.frames} frames")
    if {copy for copy, _, _ in floors} != {"full", "2x", "1x"}:
        raise SystemExit(f"{path}: floors want full, 2x and 1x, got {[f[0] for f in floors]}")
    if min(min(a, b) for _, a, b in floors) < 1:
        raise SystemExit(f"{path}: floors {[list(f) for f in floors]} want at least 1 px each, or a copy passes measuring nothing")
    if cut := ch.cut:
        s, e = cut.window
        if e - s != ch.frames:
            raise SystemExit(f"{path}: window {s}-{e} is {e - s} frames, the loop is {ch.frames}")
        if not 0 <= cut.xfade <= min(s, ch.frames):
            raise SystemExit(f"{path}: a crossfade of {cut.xfade} wants that many frames before {s}, and no more than the loop's {ch.frames}")
        x0, y0, x1, y1 = cut.crop
        if x1 - x0 != y1 - y0 or x1 <= x0 or x0 < 0 or y0 < 0:
            raise SystemExit(f"{path}: the cut {list(cut.crop)} is not a square in the take")
    return ch
