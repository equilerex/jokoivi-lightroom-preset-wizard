import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import numpy as np
import balance, styles as s
import wizard as w


class Numbers(unittest.TestCase):
    def test_hues_average_around_the_circle(self):
        a = s.average([{"grading.shadows.hue": 350, "grading.shadows.sat": 10}, {"grading.shadows.hue": 10, "grading.shadows.sat": 10}])
        self.assertIn(a["grading.shadows.hue"], (0, 360)); self.assertEqual(a["grading.shadows.sat"], 10)

    def test_averages_make_valid_recipes(self):
        a = s.average([{"light.contrast": 20, "curve.master": [[0, 20], [255, 235]]}, {"light.contrast": 10}])
        self.assertEqual(a["light.contrast"], 15); self.assertEqual(a["curve.master"][0], [0, 10])
        w.check_recipe({"name": "x", "kind": "photo", "settings": a})

    def test_groups_keep_black_and_white_apart(self):
        p = np.zeros((54, 3)); g = s.groups([p, p + .1, p, p + 9], [False, False, True, False])
        self.assertEqual(sorted(map(sorted, g)), [[0, 1], [2], [3]])

    def test_a_dark_photo_is_lifted_mostly_by_exposure(self):
        J = np.zeros((6, 7)); J[:, 0] = [12, 6, 9, 11, 8, 0]; J[1, 4] = J[2, 2] = J[3, 1] = J[4, 3] = J[5, 5] = .2
        m = balance.solve(J, np.array([12., 6, 9, 11, 8, 0]), np.zeros(7))
        self.assertAlmostEqual(m[0], 1, 1); self.assertLess(abs(m[1:]).max(), 5)

    def test_names_come_from_the_presets(self):
        self.assertEqual(s.own_name(["07 Harbour Fog 1", "07 harbour fog lighter"]), "07 Harbour Fog")
        self.assertEqual(s.own_name(["Harbour"]), "Harbour")
        self.assertIsNone(s.own_name(["11 a", "11 b"]))

    def test_merging_keeps_names_and_loses_nothing(self):
        x = lambda name, frm, v=1: {"name": name, "text": "t", "bw": False, "settings": {"light.contrast": v}, "from": frm, "swatches": ["#000000"]}
        got = s.merge([x("Golden", ["a", "b"])], [x("Warm", ["b", "a"], 5), x("Golden", ["c"])])
        self.assertEqual([(g["name"], g["settings"]["light.contrast"]) for g in got], [("Golden", 5), ("Golden 2", 1)])
        self.assertEqual(s.check(got), got)
        for bad in ({}, [1], [x("n", ["a"]) | {"settings": {"light.contrast": 999}}], [x("n", ["a"]) | {"swatches": ["red;x"]}]):
            with self.assertRaises(w.RecipeError): s.check(bad)

    def test_basics_stay_in_range_and_bw_gets_no_vibrance(self):
        r = s.with_basics({"light.highlights": -90}, [0.5, -40, 0, 0, 0, 10], True)
        self.assertEqual(r, {"light.highlights": -100, "light.exposure": 0.5})


@unittest.skipUnless(os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli"), "no lightcraft-cli")
class WithLightCraft(unittest.TestCase):
    def test_learns_families_and_ignores_exposure(self):
        with tempfile.TemporaryDirectory() as t:
            for look in ("soft-film", "silver-print"):
                r = json.loads((ROOT / "looks" / f"{look}.json").read_text(encoding="utf-8"))
                for n in range(3):
                    w.write_xmp({"name": f"{look} {n}", "group": "User Presets", "kind": "photo", "settings": r["settings"] | {"light.exposure": n - 1, "light.contrast": 8 + n}} | ({"bw": True} if r.get("bw") else {}), t)
            w.write_xmp({"name": "brighter", "group": "User Presets", "kind": "photo", "settings": {"light.exposure": 1}}, t); (Path(t) / "junk.xmp").write_text("<a/>")
            got = s.learn([t])
        self.assertEqual((got["presets"], got["plain"], got["other"]), (7, 1, 1))
        self.assertEqual(sorted(sorted({f[:-2] for f in x["from"]}) for x in got["styles"]), [["silver-print"], ["soft-film"]])
        for x in got["styles"]: self.assertNotIn("light.exposure", x["settings"]); self.assertEqual(x["settings"]["light.contrast"], 9)

    def test_different_looks_stay_apart(self):
        got = s.learn(sorted((ROOT / "presets").glob("*.xmp")))
        self.assertEqual([len(x["from"]) for x in got["styles"]], [1] * 6)

    def test_a_set_follows_the_edited_photo(self):
        from PIL import Image
        im = Image.open(ROOT / "docs/looks.jpg").convert("RGB").crop((0, 0, 600, 400)); out = {}
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); im.save(t / "a.jpg"); im.point(lambda v: v * .6).save(t / "dark.jpg"); (t / "broken.jpg").write_text("x")
            style = {"name": "Mine", "settings": {"light.contrast": 10, "grading.shadows.hue": 220, "grading.shadows.sat": 12}, "bw": False}
            s.match_set([{"path": t / "dark.jpg"}, {"path": t / "broken.jpg"}], style, t / "o", t / "a.jpg", lambda i, r, e: out.__setitem__(i, (r, e)), size=500)
            ref = w.measure(t / "o/renders/2/reference.jpg"); r = out[0][0]; before, after = w.measure(r["original"]), w.measure(r["variants"][0]["render"])
        self.assertIsNotNone(out[1][1])
        self.assertLess(abs(after["L"]["p50"] - ref["L"]["p50"]), 0.4 * abs(before["L"]["p50"] - ref["L"]["p50"]))
        self.assertGreater(r["variants"][0]["basics"]["light.exposure"], 0.2)


if __name__ == "__main__":
    unittest.main()
