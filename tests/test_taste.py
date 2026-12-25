"""Whose presets count, and what new ones may look like. The last class needs LIGHTCRAFT_CLI."""
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import numpy as np
import styles as s, taste as t, wizard as w


def put(d, name, group="User Presets", when=None, **settings):
    f, _ = w.write_xmp({"name": name, "group": group, "kind": "photo", "settings": settings.pop("settings", {"light.contrast": 10})}, d)
    if when: os.utime(f, (when, when))
    return f


class Whose(unittest.TestCase):
    def setUp(self): x = tempfile.TemporaryDirectory(); self.addCleanup(x.cleanup); self.d = Path(x.name)

    def test_other_groups_and_imported_series_are_left_out(self):
        for i in range(3): put(self.d, f"harbour {i}", when=1e9 + i * 3600)
        for i in range(6): put(self.d, f"Pack {i:02}", when=1.1e9 + i)
        put(self.d, "bought", "Film Pack")
        mine, others, packs = t.own_files(self.d)
        self.assertEqual(([f.stem for f in mine], others, packs), (["harbour-0", "harbour-1", "harbour-2"], 1, 6))

    def test_a_copied_folder_where_all_dates_are_equal_still_counts(self):
        for i in range(5): put(self.d, f"mine {i}", when=1e9)
        self.assertEqual(len(t.own_files(self.d)[0]), 5)


class New(unittest.TestCase):
    def test_every_candidate_is_a_valid_recipe(self):
        c = t.candidates([{"light.contrast": 95, "curve.master": [[0, 20], [255, 235]], "grading.shadows.hue": 200, "grading.shadows.sat": 95}, {"color.vibrance": 90}], False)
        self.assertGreater(len(c), 30)
        for _, x in c: w.check_recipe({"name": "x", "kind": "photo", "settings": x})

    def test_copies_and_strangers_are_dropped(self):
        own = [np.zeros((54, 3)), np.full((54, 3), .3)]; at = lambda v: np.full((54, 3), v)
        self.assertEqual(sorted(t.choose([at(.1), at(1.6), at(-1.5), at(9.)], own, at(.15), 4, list("abcd"))), [1, 2])

    def test_a_saved_taste_is_checked(self):
        good = {"from": ["a"], "text": "warm", "bright": 99, "new": [{"name": "n", "text": "t", "bw": False, "settings": {}, "swatches": ["#000000"]}]}
        self.assertEqual(t.check(good)["bright"], 20)
        for bad in (None, {}, good | {"new": [{"name": "n"}]}):
            with self.assertRaises(w.RecipeError): t.check(bad)


@unittest.skipUnless(os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli"), "no lightcraft-cli")
class LightCraft(unittest.TestCase):
    def test_new_presets_are_neither_copies_nor_repeats(self):
        base = json.loads((ROOT / "looks/soft-film.json").read_text(encoding="utf-8"))["settings"]
        with tempfile.TemporaryDirectory() as d:
            for i, more in enumerate(({"light.contrast": 10}, {"color.vibrance": 12}, {"light.shadows": 20})): put(d, f"mine {'abc'[i]}", settings=base | more)
            new = s.learn([d])["taste"]["new"]; self.assertGreaterEqual(len(new), 4); self.assertEqual(len({x["name"] for x in new}), len(new))
            files = [put(d, x["name"], settings=x["settings"]) for x in new]; ps, _ = s.read_presets([d], d)
        n = [p["print"] for p in ps if p["name"].startswith("Mine,")]; o = [p["print"] for p in ps if p["name"].startswith("mine ")]
        self.assertEqual((len(n), len(o)), (len(files), 3)); self.assertGreater(min(s.distance(a, b) for a in n for b in o), 1.3)


if __name__ == "__main__":
    unittest.main()
