"""The auto edit's masks and goals. The last class needs LIGHTCRAFT_CLI."""
import base64, json, os, shutil, sys, tempfile, unittest, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import numpy as np
import balance, masks, wizard as w


def half(): a = np.zeros((320, 320), np.float32); a[:, 100:220] = 1; return a
def recipe(*shapes): return {"name": "T", "kind": "photo", "settings": {"light.contrast": 5}, "masks": [{"name": "M", "shapes": list(shapes), "adjust": {"exposure": -1}}]}


class Masks(unittest.TestCase):
    def test_models_are_there(self):
        for n in ("subject", "scene"): self.assertIsNotNone(masks.model(n), n)

    def test_a_selection_survives_packing(self):
        d = masks.packed(half()); v = np.frombuffer(zlib.decompress(base64.b64decode(d["data"]), -15), np.int8).reshape(320, 320)
        self.assertTrue(((v > 0) == (half() > .5)).all())

    def test_what_is_not_in_the_photo_gets_no_mask(self):
        self.assertNotIn("masks", masks.fill(recipe({"type": "sky"}), {"subject": half()}))
        r = masks.fill(recipe({"type": "background"}), {"subject": half()}); self.assertTrue(masks.found(r))
        self.assertNotIn("masks", masks.fill(recipe({"type": "linear", "from": [0, 0], "to": [0, 1]}, {"type": "sky", "op": "intersect"}), {}))

    def test_light_only_where_it_helps(self):
        names = lambda s, b, **k: [m["name"] for m in masks.light(np.where(half() > .5, float(s), float(b)), np.full((320, 320), 5.), {"subject": half()}, **k)]
        self.assertEqual(names(35, 60), ["Subject", "Background"])
        self.assertEqual(names(70, 40), [])                  # already stands out
        self.assertEqual(names(12, 80), ["Background"][:0])  # a silhouette is a choice
        self.assertEqual(names(50, 87, white=True), [])      # so is a white wall
        self.assertNotIn("Subject", names(35, 60, face=60.))  # faces have their own correction


class Goals(unittest.TestCase):
    m = {"dark%": 5, "L": {"p90": 80}}

    def test_a_balanced_photo_is_left_alone(self):
        t = np.array([60., 8, 30, 82, 96, 5]); self.assertLess(abs(balance.healthy(t, self.m, 60) - t).max(), 1.5)

    def test_grey_haze_is_cleared_but_not_night(self):
        t = np.array([60., 40, 50, 80, 92, 3]); self.assertGreater(balance.haze(t, self.m), 20); self.assertEqual(balance.haze(t, self.m | {"dark%": 60}), 0)

    def test_a_photo_without_bright_tones_is_brightened(self):
        self.assertGreater(balance.healthy(np.array([45., 8, 20, 55, 62, 4]), self.m, 45)[0], 52)


@unittest.skipUnless(os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli"), "no lightcraft-cli")
class LightCraft(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = Path(t.name); self.photo = self.d / "p.jpg"
        Image.new("RGB", (600, 400), (140, 140, 140)).save(self.photo, quality=95)

    def test_a_saved_preset_brings_its_selection_along(self):
        from PIL import Image
        r = masks.fill(recipe({"type": "subject"}), {"subject": half()}); p = w.save_preset(self.photo, r, self.d, 1.5); self.assertEqual(p.suffix, ".lcpreset")
        pid = json.loads(p.read_text(encoding="utf-8"))["presets"][0]["id"]; out = self.d / "o.jpg"
        w.lc_run(self.photo, ("preset.import", {"paths": [str(p)]}), ("preset.apply", {"id": pid}), ("app.export", {"path": str(out)}))
        a = np.asarray(Image.open(out).convert("L"), float); self.assertLess(a[:, 260:340].mean(), a[:, :100].mean() - 20)

    def test_a_photo_kept_open_renders_the_same(self):
        r = recipe({"type": "linear", "from": [0, 0], "to": [1, 0]}); img = [self.d / f"{n}.jpg" for n in "abc"]
        w.render_recipe(self.photo, img[0], r, self.d, 1.5)
        with w.opened(self.photo):
            self.assertIsNotNone(w._open.s)
            w.render_recipe(self.photo, img[1], recipe({"type": "radial", "center": [.5, .5], "radius": [.3, .3]}) | {"settings": {"light.exposure": 2}}, self.d, 1.5)
            w.render_recipe(self.photo, img[2], r, self.d, 1.5)
            with self.assertRaises(RuntimeError): w.lc_run(self.photo, ("no.such", {}))
            w._open.s.p.kill(); w._open.s.p.wait(); self.assertIn("develop.get", w.lc_run(self.photo, ("develop.get", {})))  # it carries on by itself
        self.assertNotEqual(img[0].read_bytes(), img[1].read_bytes()); self.assertEqual(img[0].read_bytes(), img[2].read_bytes())

    def test_a_brightness_range_means_the_same_both_ways(self):
        for rng in ([.2, .3, .8, .95], [.5, .7, 1, 1]):
            r = recipe({"type": "luminance", "range": rng})
            got = w.lc_run(self.photo, *w.preset_cmds(r, self.d, 1.5), ("develop.get", {}))["develop.get"]["masks"][0]["components"][0]["shape"]
            ours = masks.for_lightcraft(r, 1.5)[0]["components"][0]["shape"]
            for k in ("lo", "hi", "lo_feather", "hi_feather"): self.assertAlmostEqual(got[k], ours[k], 3, k)


if __name__ == "__main__":
    unittest.main()
