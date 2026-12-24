#!/usr/bin/env python3
"""Preset Wizard window: pick photos, look at the automatic edits, keep the ones you like.

  app.py [PHOTO|FOLDER...]      photos handed over, e.g. by LightCraft's Photo > Edit In > Open Original in Other Editor
  app.py --make-exe             Windows: write "Preset Wizard.exe" next to this file
  app.py --no-window [--port N] serve only, print the address

A local page on 127.0.0.1, usable only with the token in its address. With LightCraft started as
`lightcraft --control 7980` it reads the selection and adds results as virtual copies; originals and their edits stay as they are.
"""
import concurrent.futures as cf, hmac, json, os, secrets, shutil, socket, subprocess, sys, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wizard as w

LINK_PORT = int(os.environ.get("LIGHTCRAFT_CONTROL_PORT", 7980))
SAVE_DIR = Path(os.environ.get("PRESET_WIZARD_OUT") or Path.home() / "Pictures" / "Preset Wizard")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Sorry(Exception):
    """A problem to show the person, in their words."""


# ---------- LightCraft ----------

class Link:
    """The open LightCraft window, through its control port."""

    def __init__(self, timeout=60):
        try: self.sock = socket.create_connection(("127.0.0.1", LINK_PORT), 0.4)
        except OSError: raise Sorry("LightCraft isn't linked.") from None
        self.sock.settimeout(timeout); self.f = self.sock.makefile("rwb"); self.n = 0

    def __enter__(self): return self
    def __exit__(self, *_): self.f.close(); self.sock.close()

    def run(self, command, **params):
        self.n += 1
        try:
            self.f.write(json.dumps({"id": self.n, "method": "engine.execute", "params": {"command": command, "params": params}}).encode() + b"\n"); self.f.flush()
            reply = json.loads(self.f.readline() or b"{}")
        except (OSError, ValueError): raise Sorry("LightCraft stopped answering. Check that its window is open and not minimised.") from None
        if not reply.get("ok"): raise Sorry(f"LightCraft said: {reply.get('error') or 'no answer'}")
        return reply.get("result")


def selection():
    """[{path, id}] of the photos selected in LightCraft."""
    with Link(5) as lc:
        ids = lc.run("library.state")["selection"]["ids"]
        found, seen = [], set()
        for i in ids:
            path = (lc.run("photo.inspect", id=i).get("source") or {}).get("path")  # none for LightCraft's demo photos
            if path and path not in seen: seen.add(path); found.append({"path": path, "id": i})
        return found


def same(a, b): return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def library_id(lc, item):
    """The photo's id in the open library, adding the file (where it is) when it isn't there."""
    def find():
        rows = lc.run("catalog.query", filter={"text": Path(item["path"]).stem}, limit=500)["photos"]
        return next((r["id"] for r in rows if r["path"] and same(r["path"], item["path"]) and not r["copyOf"] and not r["deleted"]), None)
    found = item.get("id") or find()
    if found is None:
        lc.run("library.import", paths=[item["path"]], mode="add"); found = find()
    if found is None: raise Sorry(f"Couldn't find {Path(item['path']).name} in the LightCraft library.")
    return found


def add_copy(lc, item, variant):
    """One virtual copy with the preset on it. The preset itself is only borrowed: it fits this one photo."""
    src = library_id(lc, item)
    crop = lc.run("develop.get", id=src).get("crop")
    copy = lc.run("photo.virtualCopy", ids=[src], name=variant["look"])["ids"][0]
    lc.run("library.select", ids=[copy], active=copy)
    if lc.run("photo.inspect", id=copy).get("edited"):  # the previews start from the unedited photo; only the crop is kept
        lc.run("develop.reset", ids=[copy])
        if crop: lc.run("develop.merge", settings={"crop": crop}, label="Keep crop")
    rep = lc.run("preset.import", paths=[variant["preset"]])
    pid = rep["imported"][0]["id"] if rep.get("imported") else "user.xmp." + w.to_xmp(json.loads(Path(variant["recipe"]).read_text(encoding="utf-8")), variant["aspect"])[1].lower()
    lc.run("preset.apply", id=pid, ids=[copy])
    if rep.get("imported"): lc.run("preset.delete", id=pid)  # not when it was the person's own already
    return copy


# ---------- the work ----------

class App:
    def __init__(self, given=()):
        self.token, self.lock = secrets.token_urlsafe(24), threading.RLock()
        self.given = [{"path": str(p)} for p in w.find_photos(given) if Path(p).is_file()] if given else []
        self.job, self.link, self.seen, self.busy = None, {"on": False, "selected": 0}, time.time(), 0
        self.looks = next((d for d in w.LOOKS if d.is_dir()), None)

    def watch_link(self):
        while True:
            try:
                with Link(5) as lc: self.link = {"on": True, "selected": len(lc.run("library.state")["selection"]["ids"])}
            except Sorry: self.link = {"on": False, "selected": 0}
            except Exception: traceback.print_exc()
            time.sleep(1.5)

    def state(self):
        self.seen = time.time(); j = self.job
        return {"link": self.link, "given": len(self.given), "canLaunch": bool(w.installed("lightcraft.exe")), "windows": os.name == "nt", "saveDir": str(SAVE_DIR),
                "job": j and {"id": j["id"], "total": j["total"], "done": j["done"], "running": j["running"], "results": [self.public(r) for r in j["results"]], "failed": j["failed"]}}

    @staticmethod
    def public(r):
        return {"n": r["n"], "name": Path(r["path"]).name, "faces": r["faces"], "variants": [{"look": v["look"], "warnings": v["warnings"]} for v in r["variants"]]}

    def start(self, items):
        with self.lock:
            if self.job and self.job["running"]: raise Sorry("It's still working on the last photos.")
            if not items: raise Sorry("No photos found there.")
            out = HERE / "auto" / time.strftime("window-%Y%m%d-%H%M%S")
            self.job = job = {"id": out.name, "out": out, "total": len(items), "done": 0, "running": True, "stop": False, "results": [], "failed": []}
        threading.Thread(target=self.work, args=(job, items), daemon=True).start()

    def work(self, job, items):
        def one(n, item):
            if job["stop"]: return
            try:
                d = job["out"] / str(n); [(d / x).mkdir(parents=True, exist_ok=True) for x in ("presets", "recipes")]
                r = w.auto_photo(item["path"], d, 4, 1000, self.looks); aspect = w.aspect_of(r["original"])
                for v in r["variants"]: v |= {"aspect": aspect, "recipe": str(d / "recipes" / (Path(v["preset"]).stem + ".json"))}
                with self.lock: job["results"].append(item | {"n": n, "faces": r.get("faces", 0), "original": r["original"], "variants": r["variants"]}); job["results"].sort(key=lambda r: r["n"])
            except (Exception, SystemExit) as e:
                traceback.print_exc()
                why = "LightCraft isn't installed where I looked." if isinstance(e, SystemExit) else "This file couldn't be opened."
                with self.lock: job["failed"].append({"name": Path(item["path"]).name, "why": why})
            finally:
                with self.lock: job["done"] += 1
        try:
            with cf.ThreadPoolExecutor(min(4, max(1, (os.cpu_count() or 2) // 3))) as ex: list(ex.map(one, range(len(items)), items))
        finally: job["running"] = False

    def picked(self, keys):
        by = {r["n"]: r for r in (self.job or {"results": []})["results"]}
        try: return [(by[int(n)], by[int(n)]["variants"][int(k)]) for n, k in keys]
        except (KeyError, IndexError, ValueError, TypeError): raise Sorry("Those photos are no longer loaded. Start again.") from None

    # actions: each returns the sentence to show
    def do_start(self, a):
        src = a.get("source")
        if src == "selection": return self.start(selection())
        if src == "given": return self.start(self.given)
        if src in ("folder", "files"):
            paths = ask(src)
            if paths: return self.start([{"path": str(p)} for p in w.find_photos(paths)])

    def do_stop(self, a):
        if self.job: self.job["stop"] = True

    def do_add(self, a):
        picks = self.picked(a["keys"])
        with Link() as lc:
            made = [add_copy(lc, item, v) for item, v in picks]
            lc.run("library.select", ids=made, active=made[0])
        return f"Added {count(len(picks), 'virtual copy', 'virtual copies')}, stacked with the original photo. Your originals are unchanged."

    def do_jpegs(self, a):
        SAVE_DIR.mkdir(parents=True, exist_ok=True); picks = self.picked(a["keys"])
        def one(p):
            item, v = p; r = json.loads(Path(v["recipe"]).read_text(encoding="utf-8")); xmp, uid = w.write_xmp(r, Path(v["render"]).parent, v["aspect"])
            w.render(item["path"], free(SAVE_DIR / f"{Path(item['path']).stem} - {v['look']}.jpg"), xmp, uid)
        for p in picks: one(p)
        return f"Saved {count(len(picks), 'full-size JPEG', 'full-size JPEGs')} in {SAVE_DIR}"

    def do_presets(self, a):
        picks = self.picked(a["keys"]); d = free(SAVE_DIR / time.strftime("Presets %Y-%m-%d")); d.mkdir(parents=True)
        for _, v in picks: shutil.copy2(v["preset"], free(d / Path(v["preset"]).name))
        return f"Saved {count(len(picks), 'preset', 'presets')} in {d}. In LightCraft, import that folder in the Presets panel."

    def do_looks(self, a):
        with Link() as lc: rep = lc.run("preset.import", paths=[self.six_looks()])
        return f"Added {count(len(rep.get('imported', [])), 'look', 'looks')} to LightCraft's Presets panel." if rep.get("imported") else "The looks are already in LightCraft's Presets panel."

    def six_looks(self):
        d = HERE / "auto" / "Preset Wizard looks"; d.mkdir(parents=True, exist_ok=True)
        for f in self.looks.glob("*.json"): w.write_xmp(w.load_recipe(f), d)
        return str(d)

    def do_open(self, a):
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
        if os.name == "nt": os.startfile(SAVE_DIR)
        else: subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(SAVE_DIR)])

    def do_launch(self, a):
        exe = w.installed("lightcraft.exe")
        if not exe: raise Sorry("I couldn't find LightCraft on this computer.")
        if "lightcraft.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq lightcraft.exe"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout.lower():
            raise Sorry("LightCraft is already open without the link. Close it, then press this button again.")
        subprocess.Popen([exe, "--control", str(LINK_PORT)], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return "Opening LightCraft…"

    def do_shortcuts(self, a):
        exe = make_exe(); lc = w.installed("lightcraft.exe")
        links = [("Preset Wizard", exe, "")] + ([("LightCraft with Preset Wizard", lc, f"--control {LINK_PORT}")] if lc else [])
        q = lambda s: "'" + str(s).replace("'", "''") + "'"
        ps = "$s = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop');" + "".join(
            f"$l = $s.CreateShortcut((Join-Path $d {q(n + '.lnk')})); $l.TargetPath = {q(t)}; $l.Arguments = {q(args)}; $l.Save();" for n, t, args in links)
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, creationflags=NO_WINDOW)
        return "Shortcuts are on your desktop."


def count(n, one, many): return f"{n} {one if n == 1 else many}"


def free(p):
    """p, or p with a number when something is already there: nothing is ever overwritten."""
    q, n = p, 2
    while q.exists(): q = p.with_name(f"{p.stem} ({n}){p.suffix}"); n += 1
    return q


def ask(kind):
    """The system's own file dialog, in its own process: tkinter wants a main thread."""
    code = ("import tkinter as t, tkinter.filedialog as f, json; r = t.Tk(); r.withdraw(); r.attributes('-topmost', True);"
            + ("p = f.askdirectory(title='Choose a folder of photos'); print(json.dumps([p] if p else []))" if kind == "folder"
               else "print(json.dumps(list(f.askopenfilenames(title='Choose photos'))))"))
    exe = Path(sys.executable); con = exe.with_name("python.exe")  # pythonw has no output to read
    out = subprocess.run([str(con if con.exists() else exe), "-c", code], capture_output=True, text=True, encoding="utf-8", env=os.environ | {"PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW)
    if out.returncode: raise Sorry("The file dialog couldn't be opened.")
    return json.loads(out.stdout or "[]")


# ---------- the page ----------

def handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *_): pass

        def send(self, code, body, kind="application/json"):
            if not isinstance(body, bytes): body = json.dumps(body).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store" if kind != "image/jpeg" else "private, max-age=3600",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'"}.items(): self.send_header(k, v)
            self.end_headers(); self.wfile.write(body)

        def allowed(self):
            q = parse_qs(urlparse(self.path).query); given = self.headers.get("X-Token") or (q.get("t") or [""])[0]
            ok = self.headers.get("Host", "") == f"127.0.0.1:{self.server.server_port}" and hmac.compare_digest(given.encode(), app.token.encode())
            if not ok: self.send(403, {"error": "Open Preset Wizard from its shortcut."})
            return ok

        def do_GET(self):
            if not self.allowed(): return
            u = urlparse(self.path); q = parse_qs(u.query)
            if u.path == "/": self.send(200, (HERE / "app.html").read_bytes(), "text/html; charset=utf-8")
            elif u.path == "/api/state": self.send(200, app.state())
            elif u.path == "/img":
                try:
                    r = next(r for r in app.job["results"] if r["n"] == int(q["n"][0])); v = q["v"][0]
                    self.send(200, Path(r["original"] if v == "o" else r["variants"][int(v)]["render"]).read_bytes(), "image/jpeg")
                except (StopIteration, KeyError, IndexError, ValueError, TypeError, OSError): self.send(404, {"error": "gone"})
            else: self.send(404, {"error": "not here"})

        def do_POST(self):
            if not self.allowed(): return
            fn = getattr(app, "do_" + urlparse(self.path).path.removeprefix("/api/"), None)
            if not fn: return self.send(404, {"error": "not here"})
            app.busy += 1
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1 << 20)) or b"{}")
                self.send(200, {"message": fn(body)})
            except Sorry as e: self.send(409, {"error": str(e)})
            except (Exception, SystemExit) as e: traceback.print_exc(); self.send(500, {"error": f"That didn't work: {str(e)[:200]}"})
            finally: app.busy -= 1; app.seen = time.time()
    return H


def open_window(url):
    for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for exe in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            p = Path(os.environ.get(root, "")) / exe
            if os.environ.get(root) and p.exists(): return subprocess.Popen([str(p), f"--app={url}", "--window-size=1320,900"])
    webbrowser.open(url)


def make_exe():
    """A real program LightCraft can start: its Other Editor setting takes no arguments."""
    from pip._vendor.distlib.scripts import ScriptMaker
    m = ScriptMaker(None, str(HERE)); m.clobber = True; m.variants = {""}; m.executable = str(Path(sys.executable).with_name("python.exe"))
    here = repr(str(HERE)).replace("%", "%%")  # the template goes through % formatting
    m.script_template = f"import sys\nsys.path.insert(0, {here})\nimport app\nif __name__ == '__main__': app.main()\n"
    made = Path(m.make("PresetWizard = app:main", {"gui": True})[0])  # distlib's names can't have spaces
    return str(made.replace(made.with_name("Preset Wizard.exe")))


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--make-exe"]: return print(make_exe())
    port = int(args.pop(args.index("--port") + 1)) if "--port" in args else 0
    window = "--no-window" not in args; paths = [a for a in args if not a.startswith("--")]
    if sys.stdout is None or sys.stderr is None:  # started without a console
        (HERE / "auto").mkdir(exist_ok=True); sys.stdout = sys.stderr = open(HERE / "auto" / "window.log", "a", encoding="utf-8", buffering=1)
    app = App(paths); srv = ThreadingHTTPServer(("127.0.0.1", port), handler(app)); url = f"http://127.0.0.1:{srv.server_port}/?t={app.token}"
    threading.Thread(target=app.watch_link, daemon=True).start(); threading.Thread(target=srv.serve_forever, daemon=True).start()
    if app.given: app.start(app.given)
    if window: open_window(url)
    else: print(url, flush=True)
    while time.time() - app.seen < 180 or app.busy or (app.job and app.job["running"]): time.sleep(2)  # the window was closed: hidden windows still ask once a minute


if __name__ == "__main__":
    main()
