# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0"]
# ///
"""cut_workers.py (klepsydra#824): the committed portraits are in the shared range and cut from
their sources, and a made-up picture outside it is refused, each for its own reason.

    uv run scripts/test_cut_workers.py
"""

import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cut_workers as cut

W, H = cut.SIZE
MARK = {"eyes": 18.3, "chin": 27.9, "middle": 48.0}


def person(low: float = 1.0, wide: tuple[float, float] = (0.2, 0.8), top: float = 0.05, opaque: int = 255) -> Image.Image:
    """A made-up figure: a block from `top` to `low` of the height, `wide` across, its foot `opaque`."""
    image = Image.new("RGBA", (W, H))
    pen = ImageDraw.Draw(image)
    pen.rectangle((wide[0] * W, top * H, wide[1] * W, low * H), fill=(150, 100, 60, 255))
    if opaque < 255:
        pen.rectangle((wide[0] * W, 0.95 * H, wide[1] * W, low * H), fill=(150, 100, 60, opaque))
    return image


def said(image: Image.Image, mark: dict | None = None) -> str:
    return " | ".join(cut.faults(*cut.fit(image, mark or MARK)))


class Range(unittest.TestCase):
    def test_a_picture_on_the_lines_is_kept_as_it_is(self):
        canvas, at = cut.fit(person(), MARK)
        self.assertEqual(cut.faults(canvas, at), [])
        self.assertAlmostEqual(at["face"], cut.FACE, places=3)
        self.assertAlmostEqual(at["middle"], cut.MIDDLE, places=3)

    def test_eyes_land_on_one_line_whatever_the_source(self):
        for eyes, chin in ((14.2, 23.2), (18.3, 27.9), (21.4, 29.9)):
            source = person()
            ImageDraw.Draw(source).rectangle((0.4 * W, eyes / 100 * H - 3, 0.56 * W, eyes / 100 * H + 3), fill=(0, 0, 255, 255))
            canvas, _ = cut.fit(source, {**MARK, "eyes": eyes, "chin": chin})
            blue = [y for y in range(H) if (p := canvas.getpixel((W // 2, y)))[2] > 200 and p[0] < 60]
            self.assertAlmostEqual(sum(blue) / len(blue) / H, cut.EYES, delta=0.003, msg=f"eyes read at {eyes}%")

    def test_each_fault_is_named(self):
        for image, mark, word in (
            (person(low=0.6), None, "the face is"),  # stretched to reach the foot, the head grows out of range
            (person(opaque=120), None, "fades at the bottom edge"),
            (person(), {**MARK, "chin": 24.0}, "the face is"),  # a head too small to scale up between the sides
            (person(wide=(0.02, 0.98)), {**MARK, "middle": 30.0}, "the head is"),
        ):
            self.assertIn(word, said(image, mark))
        self.assertIn("stops short", " | ".join(cut.faults(person(low=0.9), {"face": cut.FACE, "middle": 0.48})))
        self.assertIn("cut at the top", " | ".join(cut.faults(person(top=0.0), {"face": cut.FACE, "middle": 0.48})))
        self.assertIn("of the left side", " | ".join(cut.faults(person(wide=(0.0, 0.8)), {"face": cut.FACE, "middle": 0.48})))

    def test_a_picture_or_line_that_cannot_be_fitted_says_why(self):
        for image, mark, word in (
            (Image.new("RGBA", (640, 640)), MARK, "got 640 x 640"),
            (Image.new("RGBA", cut.SIZE), MARK, "nothing is painted"),
            (person(), {**MARK, "chin": MARK["eyes"]}, "not under its eyes"),
            (person(), {"eyes": 18.3, "middle": 48.0}, "has no chin"),
            (person(), {**MARK, "eyes": "18.3", "middle": None}, "no number for eyes, middle"),
            (person(), {**MARK, "eyes": 5.0}, "are not on what is painted"),
            (person(low=0.5), {**MARK, "eyes": 50.0, "chin": 60.0}, "are not on what is painted"),
        ):
            with self.assertRaisesRegex(ValueError, word):
                cut.fit(image, mark)


class Committed(unittest.TestCase):
    def test_a_refused_cut_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            sources, faces, theme = Path(folder) / "workers", Path(folder) / "faces", Path(folder) / "kourai.json"
            sources.mkdir()
            (faces / "kourai").mkdir(parents=True)
            shipped = cut.THEME.read_text()  # read before cut.THEME is the copy
            theme.write_text(shipped)
            (faces / "LICENSES.json").write_text("{}")
            # The first by name is good and the last is not, so a cut that wrote as it went would leave the first.
            marks = {}
            for name in ("aidos", "techne"):
                person().save(sources / f"{name}.webp", "WEBP", quality=50, method=0)
                marks[name] = {**MARK, "sha256": hashlib.sha256((sources / f"{name}.webp").read_bytes()).hexdigest()}
            marks["techne"]["chin"] = 24.0
            (sources / "marks.json").write_text(json.dumps(marks))
            err = StringIO()
            with mock.patch.multiple(cut, SOURCES=sources, FACES=faces, THEME=theme), redirect_stderr(err), redirect_stdout(StringIO()):
                self.assertEqual(cut.main([]), 1)
                self.assertIn("techne: the face is", err.getvalue())
                self.assertEqual([p.name for p in (faces / "kourai").iterdir()], [])
                self.assertEqual((theme.read_text(), (faces / "LICENSES.json").read_text()), (shipped, "{}"))
                # Lines nothing can be cut by: each is told of, and nothing is written.
                (sources / "marks.json").write_text(json.dumps({"aidos": {**marks["aidos"], "eyes": "high"}, "techne": None, "nobody": marks["aidos"]}))
                sheet = Path(folder) / "sheet.png"
                self.assertEqual((cut.main([]), cut.main(["--sheet", str(sheet)]), sheet.exists()), (1, 1, False))
                for told in ("aidos: its line in marks.json has no number for eyes", "techne: the picture is not the one", "nobody: no character in kourai.json"):
                    self.assertIn(told, err.getvalue())
                self.assertEqual((theme.read_text(), [*(faces / "kourai").iterdir()]), (shipped, []))
                # A picture whose line is gone is told of, and so is a line whose picture is.
                (sources / "marks.json").write_text(json.dumps({"aidos": marks["aidos"], "metis": marks["aidos"]}))
                self.assertEqual(cut.main([]), 1)
                self.assertIn("techne: its picture has no line", err.getvalue())
                self.assertIn("metis: marks.json has a line", err.getvalue())
                # In range, all of it is written, and the check then finds nothing.
                (sources / "techne.webp").unlink()
                (sources / "marks.json").write_text(json.dumps({"aidos": marks["aidos"]}))
                self.assertEqual((cut.main([]), len(list((faces / "kourai").iterdir()))), (0, 6))
                self.assertEqual(cut.main(["--check"]), 0)
                (faces / "LICENSES.json").write_text("{}")
                self.assertEqual(cut.main(["--check"]), 1)
                self.assertIn("aidos-stand.webp: LICENSES.json does not say", err.getvalue())

    def test_every_portrait_is_in_range_and_cut_from_its_source(self):
        err = StringIO()
        with redirect_stderr(err):
            code = cut.main(["--check"])
        self.assertEqual((code, err.getvalue()), (0, ""))

    def test_a_new_picture_under_old_marks_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            marks = json.loads((cut.SOURCES / "marks.json").read_text())
            image = person()
            image.save(Path(folder) / "metis.webp", "WEBP", quality=50, method=0)
            (Path(folder) / "marks.json").write_text(json.dumps({"metis": marks["metis"]}))
            err = StringIO()
            with mock.patch.object(cut, "SOURCES", Path(folder)), redirect_stderr(err):
                self.assertEqual(cut.main(["--check"]), 1)
            self.assertIn("not the one its marks were read from", err.getvalue())
            # Read again, the picture is in range, and the files cut from the old one are stale.
            digest = hashlib.sha256((Path(folder) / "metis.webp").read_bytes()).hexdigest()
            (Path(folder) / "marks.json").write_text(json.dumps({"metis": {**MARK, "sha256": digest}}))
            err = StringIO()
            with mock.patch.object(cut, "SOURCES", Path(folder)), redirect_stderr(err):
                self.assertEqual(cut.main(["--check"]), 1)
            self.assertIn("kourai/metis-stand.webp: not cut from this picture", err.getvalue())


if __name__ == "__main__":
    unittest.main()
