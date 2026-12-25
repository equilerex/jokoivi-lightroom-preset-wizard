import json, socketserver, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude/skills/preset-wizard/scripts"))
import app as a


class FakeLightCraft(socketserver.ThreadingTCPServer):
    """Answers the control port's commands from a table and records them."""
    allow_reuse_address = daemon_threads = True

    def __init__(self, answers):
        self.answers, self.calls = answers, []
        super().__init__(("127.0.0.1", 0), self.Handler); threading.Thread(target=self.serve_forever, daemon=True).start()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                q = json.loads(line); c, p = q["params"]["command"], q["params"]["params"]; self.server.calls.append((c, p))
                v = self.server.answers.get(c); v = v(p) if callable(v) else v
                self.wfile.write(json.dumps({"id": q["id"], "ok": True, "result": v}).encode() + b"\n")


class Window(unittest.TestCase):
    def setUp(self):
        self.app = a.App(); self.srv = ThreadingHTTPServer(("127.0.0.1", 0), a.handler(self.app))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.srv.server_port}"
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)

    def code(self, path, headers=None, data=None):
        try: return urllib.request.urlopen(urllib.request.Request(self.url + path, headers=headers or {}, data=data)).status
        except urllib.error.HTTPError as e: e.close(); return e.code

    def test_only_its_own_page_gets_in(self):
        t = {"X-Token": self.app.token}
        self.assertEqual(self.code("/api/state", t), 200)
        self.assertEqual(self.code("/api/state"), 403)
        self.assertEqual(self.code("/api/state", {"X-Token": "x"}), 403)
        self.assertEqual(self.code("/api/state", t | {"Host": "evil.test"}), 403)
        self.assertEqual(self.code("/api/start", {}, b"{}"), 403)
        self.assertEqual(self.code("/img?n=0&v=o", t), 404)
        self.assertEqual(self.code("/api/nothing", t, b"{}"), 404)

    def test_problems_are_sentences(self):
        for name, body in (("start", {"source": "given"}), ("add", {"keys": [["0", "0"]]})):
            with self.assertRaises(a.Sorry): getattr(self.app, "do_" + name)(body)


class LightCraft(unittest.TestCase):
    def test_an_edit_goes_on_a_copy_and_never_on_the_original(self):
        lc = FakeLightCraft({"photo.virtualCopy": {"ids": [8]}, "library.state": {"selection": {"ids": [7, 9, 3]}},
                             "photo.inspect": lambda p: {"edited": "2026-12-24T22:02:07", "source": {"type": "demo"} if p["id"] == 3 else {"type": "file", "path": "/p/x.jpg"}}, "develop.get": {"crop": {"rect": [0, 0, 1, .5]}},
                             "preset.import": {"imported": [{"id": "user.xmp.1"}]},
                             "catalog.query": {"photos": [{"id": 9, "path": "/p/x.jpg", "copyOf": 7, "deleted": False}, {"id": 7, "path": "/p/x.jpg", "copyOf": None, "deleted": False}]}})
        self.addCleanup(lc.server_close); self.addCleanup(lc.shutdown)
        old, a.LINK_PORT = a.LINK_PORT, lc.server_address[1]; self.addCleanup(setattr, a, "LINK_PORT", old)
        self.assertEqual(a.selection(), [{"path": "/p/x.jpg", "id": 7}])  # a copy of the same file and a demo photo add nothing
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); f = Path(t.name) / "r.json"
        f.write_text(json.dumps({"name": "T", "kind": "photo", "settings": {"light.contrast": 5}, "masks": [{"shapes": [{"type": "subject", "seg": {"side": 1, "data": "AA"}}], "adjust": {"exposure": .2}}]}))
        with a.Link() as link: self.assertEqual(a.add_copy(link, {"path": "/p/x.jpg"}, {"look": "Soft Film", "preset": "s.lcpreset", "recipe": str(f), "aspect": 1.5}), 8)
        calls = dict(lc.calls)
        self.assertEqual(calls["photo.virtualCopy"], {"ids": [7], "name": "Soft Film"})
        for c in ("develop.reset", "preset.apply", "library.select"): self.assertEqual(calls[c]["ids"], [8], c)
        crop, light = [p["settings"] for c, p in lc.calls if c == "develop.merge"]
        self.assertEqual(crop, {"crop": {"rect": [0, 0, 1, .5]}})
        self.assertEqual(light["masks"][0]["components"][0]["shape"], {"kind": "prompt", "text": "subject", "seg": {"side": 1, "data": "AA"}})
        self.assertEqual(calls["preset.delete"]["id"], calls["preset.apply"]["id"])

    def test_not_running(self):
        old, a.LINK_PORT = a.LINK_PORT, 9; self.addCleanup(setattr, a, "LINK_PORT", old)
        with self.assertRaises(a.Sorry): a.selection()


class Files(unittest.TestCase):
    def test_nothing_is_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.jpg"; self.assertEqual(a.free(p), p); p.write_text("1"); self.assertEqual(a.free(p).name, "x (2).jpg")


if __name__ == "__main__":
    unittest.main()
