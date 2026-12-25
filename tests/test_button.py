"""What the floating button does with the selected photos, against a stand-in for LightCraft. No screen needed."""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".claude/skills/preset-wizard/scripts"), str(ROOT / "tests")]
import app as a, button as b
from test_app import FakeLightCraft


class Clicks(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.asked = []
        self.lc = FakeLightCraft({}); self.addCleanup(self.lc.server_close); self.addCleanup(self.lc.shutdown)
        def auto(photo, out, count, size, looks, taste=None, without=(), only=None):
            self.asked.append((Path(photo).name, tuple(without)))
            if "broken" in photo: raise SystemExit("no")
            names = [only["name"]] if only else [n for n in ("One", "Two") if n not in without]
            return {"original": "o.jpg", "variants": [{"look": names[0], "style": {"name": names[0]}, "preset": str(out / "presets/x.xmp")}] if names else []}
        self.copies = []
        def copy(lc, item, v): self.copies.append((Path(item["path"]).name, v["look"])); return len(self.copies)
        for x in (mock.patch.object(a, "HERE", Path(t.name)), mock.patch.object(a, "LINK_PORT", self.lc.server_address[1]), mock.patch.object(b.w, "auto_photo", auto),
                  mock.patch.object(b.w, "aspect_of", lambda p: 1.5), mock.patch.object(a, "add_copy", copy), mock.patch("traceback.print_exc")): x.start(); self.addCleanup(x.stop)
        self.e = b.Editor()

    def edit(self, *names): return self.e.edit([{"path": n, "id": 9} for n in names], lambda t: None)

    def test_each_click_gives_the_next_look_and_then_starts_over(self):
        for _ in range(3): said = self.edit("a.jpg", "b.jpg")
        self.assertEqual(self.copies, [("a.jpg", "One"), ("b.jpg", "One"), ("a.jpg", "Two"), ("b.jpg", "Two"), ("a.jpg", "One"), ("b.jpg", "One")])
        self.assertTrue(said.startswith("Added 2 edits: One."))
        self.assertEqual([p["ids"] for c, p in self.lc.calls if c == "library.select"], [[1, 2], [3, 4], [5, 6]])

    def test_a_broken_photo_doesnt_stop_the_others(self):
        self.assertIn("Couldn't edit broken.jpg.", self.edit("broken.jpg", "a.jpg")); self.assertEqual(self.copies, [("a.jpg", "One")])

    def test_stop_leaves_the_rest_alone(self):
        def say(t): self.e.stop = True
        self.assertEqual(self.e.edit([{"path": "a.jpg"}], say), "Stopped. Nothing was added."); self.assertEqual((self.copies, self.asked), ([], []))


if __name__ == "__main__":
    unittest.main()
