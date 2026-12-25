"""Run: python -m unittest discover tests   (the render test needs LIGHTCRAFT_CLI)"""
import os, shutil, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import wizard as w

CRS = "{http://ns.adobe.com/camera-raw-settings/1.0/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


def desc(xmp):
    return ET.fromstring(xmp).find(f"{RDF}RDF/{RDF}Description")


def photo(**k):
    return {"name": "T", "kind": "photo"} | k


class Recipes(unittest.TestCase):
    def test_shipped_looks_are_valid_and_presets_current(self):
        looks = sorted((ROOT / "looks").glob("*.json"))
        self.assertTrue(looks)
        for f in looks:
            r = w.load_recipe(f)
            self.assertEqual(r["kind"], "look")
            self.assertEqual((ROOT / "presets" / f"{w.slug(r['name'])}.xmp").read_text(encoding="utf-8"), w.to_xmp(r)[0], f"rebuild {f.name}")

    def test_bad_recipes_are_refused(self):
        for r in (photo(settings={"light.exposre": 1}), photo(settings={"light.exposure": 9}), photo(settings={"light.exposure": "1"}),
                  photo(settings={"curve.master": [[0, 0], [0, 9]]}), photo(oops=1), photo(wb={"kelvin": 5000, "warmth": 3}),
                  photo(masks=[{"shapes": [{"type": "sky"}], "adjust": {"glow": 1}}]), {"name": "T"},
                  {"name": "T", "kind": "look", "settings": {"light.exposure": 0.3}},
                  {"name": "T", "kind": "look", "masks": [{"shapes": [{"type": "radial", "center": [.5, .5], "radius": [.2, .2]}], "adjust": {"exposure": 1}}]}):
            with self.subTest(r), self.assertRaises(w.RecipeError):
                w.check_recipe(r)

    def test_one_channel_curve_writes_all_four(self):
        d = desc(w.to_xmp(photo(settings={"curve.blue": [[0, 10], [255, 240]]}))[0])
        for c in w.CURVES.values():
            self.assertIsNotNone(d.find(CRS + c), c)

    def test_photo_recipe_on_a_look(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "l.json").write_text('{"name":"L","kind":"look","bw":true,"settings":{"grain.amount":10,"effects.clarity":5}}')
            (Path(t) / "p.json").write_text('{"name":"P","kind":"photo","base":"l.json","settings":{"light.exposure":1,"effects.clarity":0}}')
            r = w.load_recipe(Path(t) / "p.json")
        self.assertEqual((r["name"], r["bw"], r["settings"]), ("P", True, {"grain.amount": 10, "effects.clarity": 0, "light.exposure": 1}))

    def test_fit_converges_and_backs_off(self):
        base = {"L": {"p99": 80}, "channel_clip%": 0, "white_clip%": 0}
        def camera(clip_at):
            def shoot(s):
                lit = 30 + 11 * s.get("light.exposure", 0)
                return {"lit": lit, "L": {"p99": 80}, "white_clip%": 0, "channel_clip%": 9 if lit > clip_at else 0}
            return shoot
        s, m = w.fit(camera(99), base, {}, 42)
        self.assertLess(abs(m["lit"] - 42), 1.5)
        s, m = w.fit(camera(38), base, {}, 42)  # can't reach 42 without clipping: settle below
        self.assertEqual(m["channel_clip%"], 0)
        s, _ = w.fit(camera(99), base, {}, 60)  # bright parts already there: a dark subject, one stop at most
        self.assertEqual(s["light.exposure"], 1.0)

    def test_dark_scenes_stay_dark(self):
        self.assertLess(w.target_lit({"lit": 30, "dark%": 60, "L": {"p90": 70}}), w.target_lit({"lit": 30, "dark%": 5, "L": {"p90": 70}}))
        self.assertEqual(w.target_lit({"lit": 60, "dark%": 0, "L": {"p90": 80}}), 60)

    def test_faces_are_corrected_gently(self):
        before = {"lit": 60}
        def goals(**f): return w.people_goals([{"L": 60, "p90": 66, "C": 8, "h": 50} | f], before, 60)
        self.assertEqual(goals()["up"], [])
        self.assertLess(goals(L=35, p90=47, C=5)["L"] - 35, 3)  # well-lit deep skin keeps its tone
        self.assertGreater(goals(L=35, p90=38, C=5)["L"] - 35, 4)  # flat and dark: in shadow
        self.assertIsNone(goals(h=250, C=12)["sat"])  # blue stage light is a choice
        orange, drained = [{"L": 50, "p90": 60, "C": c, "h": 50} for c in (12, 3)]
        step = lambda f, bw=False: w.people_step({}, {"faces": [f]}, goals(), bw)[0]
        self.assertGreater(step(orange)["skin.cool"], 0); self.assertLess(step(orange)["skin.sat"], 0)
        pink = {"L": 50, "p90": 60, "C": 12, "h": 11}
        self.assertEqual(w.people_step({}, {"faces": [pink]}, goals(**pink), False)[0]["skin.cool"], 0)
        self.assertGreater(step(drained)["skin.sat"], 0); self.assertEqual(step(orange, True), {})

    def test_people_values_become_a_valid_recipe(self):
        s = {"light.exposure": 0.5, "skin.cool": 0.5, "skin.sat": -10, "face.exposure": 0.4}
        for wb, want in (({"temp": 5000, "tint": 3}, {"kelvin": 4500, "tint": 3}), (None, {"warmth": -7.5})):
            r = w.apply_people(photo(settings={"mixer.orange.sat": -5}), s, [[.4, .2, .1, .2]], {"up": [0]}, wb)
            w.check_recipe(r)
            self.assertEqual((r["wb"], r["settings"]["mixer.orange.sat"], len(r["masks"][0]["shapes"])), (want, -15, 1))

    @unittest.skipIf(w.find_faces_missing(), "no OpenCV")
    def test_no_faces_in_a_plain_picture(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            Image.linear_gradient("L").convert("RGB").save(Path(t) / "g.png")
            self.assertEqual(w.find_faces(Path(t) / "g.png"), [])

    def test_names_are_escaped_and_uuid_follows_content(self):
        a, ua = w.to_xmp(photo(name='A & "B" <c>', settings={"light.exposure": 0.5}))
        self.assertEqual(desc(a).find(f"{CRS}Name/{RDF}Alt/{RDF}li").text, 'A & "B" <c>')
        self.assertNotEqual(ua, w.to_xmp(photo(name='A & "B" <c>', settings={"light.exposure": 0.6}))[1])


@unittest.skipUnless(os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli"), "no lightcraft-cli")
class LightCraft(unittest.TestCase):
    """LightCraft itself reads back every control the wizard can write."""

    def test_every_control_arrives(self):
        from PIL import Image
        want = {}
        for cid, (_, lo, hi) in w.FIELDS.items():
            want[cid] = 2.0 if cid == "detail.sharpenRadius" else 1.5 if cid == "light.exposure" else 23
        r = photo(settings=want | {"curve.red": [[0, 20], [255, 255]]}, wb={"warmth": 10, "tint": 5}, masks=[
            {"shapes": [{"type": "sky"}, {"type": "linear", "from": [.5, 0], "to": [.5, .5], "op": "intersect"}], "adjust": {"exposure": -1, "temp": -20}},
            {"shapes": [{"type": "radial", "center": [.4, .6], "radius": [.2, .3], "feather": 60}], "adjust": {"exposure": .5}},
            {"shapes": [{"type": "luminance", "range": [.5, .7, 1, 1]}], "adjust": {"highlights": -30}}])
        with tempfile.TemporaryDirectory() as t:
            ph = Path(t) / "p.jpg"
            Image.linear_gradient("L").convert("RGB").resize((400, 500)).save(ph)
            xmp, uid = w.write_xmp(r, t, 0.8)
            res = w.lc_run(ph, ("preset.import", {"paths": [str(xmp)]}), ("preset.apply", {"id": f"user.xmp.{uid.lower()}"}), ("develop.controls", {}), ("develop.get", {}))
        self.assertEqual(res["preset.import"]["imported"][0]["unmapped"], [])
        got = {c["id"]: c["value"] for c in res["develop.controls"]}
        self.assertEqual({k: got.get(k) for k in want}, {k: float(v) for k, v in want.items()})
        s = res["develop.get"]
        self.assertAlmostEqual(s["curve"]["red"][0]["y"], 20 / 255)
        self.assertEqual((s["wb"]["mode"], s["wb"]["tint"]), ("custom", 5.0))
        self.assertGreater(s["wb"]["temp"], 6600)  # warmth 10 is 6857 K in LightCraft 0.23 and 7500 K in 0.24
        sky, radial, lum = s["masks"]
        self.assertEqual([c["shape"]["kind"] for m in s["masks"] for c in m["components"]], ["sky", "linear", "radial", "luminanceRange"])
        self.assertEqual((sky["components"][1]["op"], sky["adjust"]["exposure"], sky["adjust"]["temp"]), ("intersect", -1.0, -20.0))
        # radii are in long-edge units: this photo is 0.8 wide, 1 high
        sh = radial["components"][0]["shape"]
        self.assertAlmostEqual(sh["rx"], .2 * .8, 4); self.assertAlmostEqual(sh["ry"], .3, 4)
        self.assertEqual((sh["feather"], sh["invert"], lum["adjust"]["highlights"]), (60.0, False, -30.0))


if __name__ == "__main__":
    unittest.main()
