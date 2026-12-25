"""Finding looks that suit one photo. The last class needs LIGHTCRAFT_CLI."""
import os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import numpy as np
from PIL import Image
import tailor as t, wizard as w

LOOKS = [w.load_recipe(f) for f in sorted((ROOT / "looks").glob("*.json"))]


class Judging(unittest.TestCase):
    def setUp(self):
        x = tempfile.TemporaryDirectory(); self.addCleanup(x.cleanup); self.d = Path(x.name)
        self.im = Image.open(ROOT / "docs/looks.jpg").convert("RGB").crop((0, 0, 600, 400)); self.plain = self.see(self.im)

    def see(self, im): im.save(self.d / "v.png"); return t.view(self.d / "v.png", {}, [])

    def test_every_candidate_is_valid_and_has_its_own_name(self):
        c = t.candidates(LOOKS, t.own_colours(*[a * k for a, k in zip(w.oklab(ROOT / "docs/looks.jpg"), (1, 100))])); names = [x["name"] for _, x in c]
        self.assertEqual(len(set(names)), len(names)); self.assertGreater(len(c), 40)
        for _, x in c: w.check_recipe({"name": "x", "kind": "photo", "settings": x["settings"]})

    def test_broken_edits_score_worse(self):
        arr = np.asarray(self.im, float); ok = self.see(Image.fromarray(np.uint8(np.clip(128 + (arr - 128) * 1.06 + (3, 0, -4), 0, 255))))
        good = t.score(ok, self.plain, False)
        for bad in (np.clip((arr - 128) * 2.5 + 128, 0, 255), arr * 0.3 + 110, arr * (1, 0.55, 0.5)): self.assertLess(t.score(self.see(Image.fromarray(np.uint8(bad))), self.plain, False), good - 0.5)

    def test_picks_differ_from_each_other(self):
        v = lambda x: {"small": np.full((16, 24, 3), x)}
        got = t.choose([("a", {"name": "1"}, v(.5), 3), ("a", {"name": "copy of 1"}, v(.501), 2.9), ("b", {"name": "2"}, v(.6), 1), ("a", {"name": "3"}, v(.4), 1.5)], 4)
        self.assertEqual([x["name"] for x in got], ["1", "2", "3"])


@unittest.skipUnless(os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli"), "no lightcraft-cli")
class LightCraft(unittest.TestCase):
    def test_different_photos_get_different_looks_from_one_process(self):
        sheet = Image.open(ROOT / "docs/looks.jpg").convert("RGB"); got = []; started = []; real = w.Session.__init__
        def count(s, p): started.append(p); real(s, p)
        w.close_all(); w.Session.__init__ = count
        try:
            with tempfile.TemporaryDirectory() as d:
                d = Path(d); im = sheet.crop((0, 0, 600, 400)); im.save(d / "a.jpg"); im.point(lambda v: int((v / 255) ** 2.4 * 150)).save(d / "b.jpg")
                for n in "ab":
                    [(d / n / x).mkdir(parents=True) for x in ("presets", "recipes")]; r = w.auto_photo(d / f"{n}.jpg", d / n, 2, 500, ROOT / "looks"); got.append([v["look"] for v in r["variants"]])
                again = w.auto_photo(d / "a.jpg", d / "a", 1, 500, ROOT / "looks", without=got[0][:1])["variants"][0]["look"]
                same = w.auto_photo(d / "b.jpg", d / "b", 1, 500, ROOT / "looks", only=r["variants"][1]["style"])["variants"][0]["look"]
        finally: w.Session.__init__ = real
        self.assertEqual([len(g) for g in got], [2, 2]); self.assertNotEqual(got[0], got[1]); self.assertNotEqual(again, got[0][0]); self.assertEqual(same, got[1][1]); self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
