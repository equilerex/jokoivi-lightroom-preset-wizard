#!/usr/bin/env python3
"""Preset Wizard window: pick photos, look at the automatic edits, keep the ones you like.

  app.py [PHOTO|FOLDER...]      photos handed over, e.g. by LightCraft's Photo > Edit In > Open Original in Other Editor
  app.py --make-exe             Windows: write "Preset Wizard.exe" next to this file
  app.py --shortcuts            Windows: the same, and put both icons on the desktop
  app.py --no-window [--port N] serve only, print the address

A local page on 127.0.0.1, usable only with the token in its address. With LightCraft started as
`lightcraft --control 7980` it reads the selection and adds results as virtual copies; originals and their edits stay as they are.
"""
import concurrent.futures as cf, hmac, json, os, re, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import styles as st
import taste
import wizard as w

LINK_PORT = int(os.environ.get("LIGHTCRAFT_CONTROL_PORT", 7980))
SAVE_DIR = Path(os.environ.get("PRESET_WIZARD_OUT") or Path.home() / "Pictures" / "Preset Wizard")
STYLES = Path(os.environ.get("PRESET_WIZARD_STYLES") or HERE / "styles" / "styles.json")  # yours, never in the repo
TASTE = STYLES.with_name("taste.json")
COPIED = "LightCraft made a full-size TIFF copy of this photo first, which is slow. The Auto edit button doesn't need one. Nor does Open Original in Other Editor, once Settings > External Editing > Other editor is set to Preset Wizard.exe."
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


def active():
    """The active photo in LightCraft: {name, edited}, or None."""
    with Link(5) as lc:
        i = lc.run("library.state")["selection"].get("active")
        p = lc.run("photo.inspect", id=i) if i is not None else {}
        return {"name": p.get("file_name", ""), "edited": bool(p.get("edited"))} if (p.get("source") or {}).get("path") else None


def edited_photo():
    """(path, style) of the active photo in LightCraft, with the edit it has there."""
    with Link(10) as lc:
        i = lc.run("library.state")["selection"].get("active"); p = lc.run("photo.inspect", id=i) if i is not None else {}
        path = (p.get("source") or {}).get("path")
        if not path: raise Sorry("Click the photo you edited in LightCraft first.")
        d = lc.run("develop.get", id=i); s, bw, lost = st.settings_of(lc.run("develop.controls"), d)
    if not s and not bw: raise Sorry(f"{Path(path).name} has no edits yet. Edit it in LightCraft first, or pick another style.")
    style = {"name": f"Like {Path(path).stem}", "settings": s, "bw": bw}
    if d["wb"]["mode"] != "asShot": style["wb"] = {"kelvin": round(d["wb"]["temp"]), "tint": round(d["wb"]["tint"])}
    return path, style, lost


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
    r = json.loads(Path(variant["recipe"]).read_text(encoding="utf-8")); own = False
    with tempfile.TemporaryDirectory() as t:
        for command, params in w.preset_cmds(r, t, variant["aspect"]):
            if command == "preset.apply": params = params | {"ids": [copy]}
            rep = lc.run(command, **params)
            if command == "preset.import": own = not rep.get("imported")  # it was the person's own already
            if command == "preset.apply" and not own: lc.run("preset.delete", id=params["id"])
    return copy


# ---------- the work ----------

class App:
    def __init__(self, given=()):
        self.token, self.lock = secrets.token_urlsafe(24), threading.RLock()
        self.given = [{"path": str(p)} for p in w.find_photos(given) if Path(p).is_file()] if given else []
        self.job, self.link, self.seen, self.busy = None, {"on": False, "selected": 0}, time.time(), 0
        self.learning, self.hero, self.note = None, None, ""
        try: self.styles = json.loads(STYLES.read_text(encoding="utf-8"))
        except (OSError, ValueError): self.styles = []
        try: self.taste = taste.check(json.loads(TASTE.read_text(encoding="utf-8")))
        except (OSError, ValueError, w.RecipeError): self.taste = None
        self.looks = next((d for d in w.LOOKS if d.is_dir()), None)

    def watch_link(self):
        while True:
            try:
                with Link(5) as lc: n = len(lc.run("library.state")["selection"]["ids"])
                self.hero = active(); self.link = {"on": True, "selected": n}
            except Sorry: self.link, self.hero = {"on": False, "selected": 0}, None
            except Exception: traceback.print_exc()
            time.sleep(1.5)

    def state(self):
        self.seen = time.time(); j = self.job
        return {"link": self.link, "given": len(self.given), "canLaunch": bool(w.installed("lightcraft.exe")), "windows": os.name == "nt", "saveDir": str(SAVE_DIR),
                "styles": [{"name": s["name"], "text": s["text"], "count": len(s["from"]), "from": s["from"][:12], "swatches": s["swatches"]} for s in self.styles], "taste": self.taste and {"text": self.taste["text"], "count": len(self.taste["from"]), "new": [x["name"] for x in self.taste["new"]], "swatches": self.taste["new"][0]["swatches"] if self.taste["new"] else []}, "learning": self.learning, "hero": self.hero,
                "job": j and {"id": j["id"], "total": j["total"], "done": j["done"], "running": j["running"], "set": j["set"], "note": j["note"], "results": [self.public(r) for r in j["results"]], "failed": j["failed"]}}

    @staticmethod
    def public(r):
        return {"n": r["n"], "name": Path(r["path"]).name, "faces": r["faces"], "variants": [{"look": v["look"], "warnings": v["warnings"], "basics": v.get("basics"), "light": v.get("light", []), "reference": v.get("reference", False)} for v in r["variants"]]}

    def start(self, items, style=None, hero=None, note="", mine=False):
        with self.lock:
            if self.job and self.job["running"]: raise Sorry("It's still working on the last photos.")
            if not items: raise Sorry("No photos found there.")
            out = HERE / "auto" / time.strftime("window-%Y%m%d-%H%M%S")
            self.job = job = {"id": out.name, "out": out, "total": len(items), "done": 0, "running": True, "stop": False, "set": style["name"] if style else None, "note": note, "results": [], "failed": [], "taste": self.taste if mine else None}
        threading.Thread(target=self.work_set if style else self.work, args=(job, items) + ((style, hero) if style else ()), daemon=True).start()

    def work_set(self, job, items, style, hero):
        def done(i, r, error):
            with self.lock:
                if r: job["results"].append(items[i] | {"n": i, "faces": r["faces"], "original": r["original"], "variants": r["variants"]}); job["results"].sort(key=lambda r: r["n"])
                else: print(f"{items[i]['path']}: {error!r}", file=sys.stderr); job["failed"].append({"name": Path(items[i]["path"]).name, "why": "This file couldn't be opened."})
                job["done"] += 1
        try: st.match_set(items, style, job["out"], hero, done, lambda: job["stop"], jobs=workers())
        except (Exception, SystemExit): traceback.print_exc(); job["failed"].append({"name": Path(hero).name if hero else "The set", "why": "The reference photo couldn't be worked on, so the set wasn't edited." if hero else "Something went wrong. Try again."})
        finally: job["running"] = False

    def style(self, key):
        """What the person chose -> (style, reference photo, a note to show). None is four looks to choose from."""
        if key in (None, "looks", "mine"): return None, None, ""
        if key == "photo":
            path, style, lost = edited_photo()
            return style, path, "The masks on your reference photo weren't copied: they only fit that photo." if lost else ""
        if key == "file":
            f = ask("preset")
            if not f: return False, None, ""
            with tempfile.TemporaryDirectory() as t: ps, _ = st.read_presets(f[:1], t)
            if not ps: raise Sorry("LightCraft couldn't read an edit from that preset.")
            p = ps[0]; return {"name": p["name"], "settings": {k: v for k, v in p["settings"].items() if k != "light.exposure"}, "bw": p["bw"]}, None, "The preset's masks weren't copied." if "masks" in p["lost"] else ""
        try: s = self.styles[int(key)]
        except (ValueError, IndexError): raise Sorry("That style is no longer there.") from None
        return {k: s[k] for k in ("name", "settings", "bw")}, None, ""

    def work(self, job, items):
        def one(n, item):
            if job["stop"]: return
            try:
                d = job["out"] / str(n); [(d / x).mkdir(parents=True, exist_ok=True) for x in ("presets", "recipes")]
                r = w.auto_photo(item["path"], d, 4, 1000, self.looks, job["taste"]); aspect = w.aspect_of(r["original"])
                for v in r["variants"]: v |= {"aspect": aspect, "recipe": str(d / "recipes" / (Path(v["preset"]).stem + ".json"))}
                with self.lock: job["results"].append(item | {"n": n, "faces": r.get("faces", 0), "original": r["original"], "variants": r["variants"]}); job["results"].sort(key=lambda r: r["n"])
            except (Exception, SystemExit) as e:
                traceback.print_exc()
                why = "LightCraft isn't installed where I looked." if isinstance(e, SystemExit) else "This file couldn't be opened."
                with self.lock: job["failed"].append({"name": Path(item["path"]).name, "why": why})
            finally:
                with self.lock: job["done"] += 1
        try:
            with cf.ThreadPoolExecutor(workers()) as ex: list(ex.map(one, range(len(items)), items))
        finally: job["running"] = False

    def picked(self, keys):
        by = {r["n"]: r for r in (self.job or {"results": []})["results"]}
        try: return [(by[int(n)], by[int(n)]["variants"][int(k)]) for n, k in keys]
        except (KeyError, IndexError, ValueError, TypeError): raise Sorry("Those photos are no longer loaded. Start again.") from None

    # actions: each returns the sentence to show
    def do_start(self, a):
        src = a.get("source"); style, hero, note = self.style(a.get("style"))
        if style is False: return  # the dialog was cancelled
        if src == "selection": items = selection()
        elif src == "given": items = self.given
        else:
            paths = ask(src) if src in ("folder", "files") else None
            if not paths: return
            items = [{"path": str(p)} for p in w.find_photos(paths)]
        if hero:
            items = [i for i in items if not same(i["path"], hero)]
            if not items: raise Sorry("Select the rest of the set too: the active photo is the reference.")
        return self.start(items, style, hero, note, a.get("style") == "mine")

    def do_learn(self, a):
        if self.learning: raise Sorry("It's still reading your presets.")
        paths = ask("some" if a.get("files") else "presets")
        if not paths: return
        if paths[0].lower().endswith(".json"):
            try:
                f = json.loads(Path(paths[0]).read_text(encoding="utf-8")); new = st.check(f["styles"] if isinstance(f, dict) else f)
                theirs = taste.check(f["taste"]) if isinstance(f, dict) and f.get("taste") else None
            except (OSError, ValueError, KeyError, w.RecipeError): raise Sorry("That isn't a styles file saved by Preset Wizard.") from None
            self.styles = st.merge(self.styles, new); self.taste = theirs or self.taste; self.save_styles()
            return f"Loaded {count(len(new), 'style', 'styles')}" + (f" and the taste learned from {count(len(theirs['from']), 'preset', 'presets')}." if theirs else ".")
        self.learning = {"done": 0, "total": 0}
        try:
            r = st.learn(paths, lambda done, total: setattr(self, "learning", {"done": done, "total": total}))
        except w.RecipeError as e: raise Sorry(str(e)) from None
        finally: self.learning = None
        if not r["styles"]: raise Sorry("I found no presets with a style there. They end in .xmp, .lrtemplate or .lcpreset.")
        self.styles = st.merge(self.styles, r["styles"]); self.taste = r["taste"]; self.save_styles(); n = len(r["taste"]["from"])
        left = " and ".join([f"{r['skipped']} in other groups"] * bool(r["skipped"]) + [f"{r['packs']} from an imported series"] * bool(r["packs"]))
        return (f"Learned your taste from {count(n, 'preset', 'presets')} and made {count(len(r['taste']['new']), 'new look', 'new looks')} from it." + (f" Left out: {left}." if left else "")
                + (" With so few presets it's a first guess." if n < 10 else "")
                + (f" Masks in {r['lost']['masks']} were left out." if r["lost"]["masks"] else "")
                + (f" {r['lost']['profile']} use an Adobe or camera profile that may look different in LightCraft." if r["lost"]["profile"] else ""))

    def save_styles(self):
        STYLES.parent.mkdir(parents=True, exist_ok=True); tmp = STYLES.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.styles, indent=1, ensure_ascii=False), encoding="utf-8"); tmp.replace(STYLES)
        if self.taste: TASTE.write_text(json.dumps(self.taste, indent=1, ensure_ascii=False), encoding="utf-8")

    def do_rename(self, a):
        name = str(a.get("name", "")).strip()[:40]
        if name and 0 <= int(a["style"]) < len(self.styles): self.styles[int(a["style"])]["name"] = name; self.save_styles()

    def do_forget(self, a):
        if 0 <= int(a["style"]) < len(self.styles): self.styles.pop(int(a["style"])); self.save_styles()

    def do_keep(self, a):
        """The styles as one file, for another computer or a backup."""
        if not self.styles: raise Sorry("There are no styles to save yet.")
        SAVE_DIR.mkdir(parents=True, exist_ok=True); p = free(SAVE_DIR / "My styles.json")
        p.write_text(json.dumps({"styles": self.styles, "taste": self.taste}, indent=1, ensure_ascii=False), encoding="utf-8")
        return f"Saved your styles and taste as {p}. On another computer, open that file with Pick presets."

    def do_claude(self, a):
        """A request to paste into Claude. Nothing is sent from here."""
        if not self.styles: raise Sorry("Let it learn your presets first.")
        text = (f"Help me refine my photo editing styles for the Preset Wizard.\n\nThe styles are in {STYLES}. Each has a name, a short text, the presets it was learned from and LightCraft/Lightroom settings.\n"
                + (f"My latest edited set is in {self.job['out']}: renders/N holds the original and the edits of each photo, recipes holds their settings. Look at the pictures.\n" if self.job and self.job["set"] else "")
                + f"\n1. Give each style a short name that fits how it looks.\n2. Tell me what my editing habits are and where a style is muddled or overdone.\n3. Suggest small changes, and make them in that file only after I agree. Keep the file's structure and leave out light.exposure and white balance. The allowed settings and ranges are in FIELDS in {HERE / 'wizard.py'}.\n4. Check a changed style on a few of my photos with `wizard.py try`.\n")
        return {"copy": text, "message": "Copied. Paste it into Claude Code on this computer. It will ask before opening your files."}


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
            item, v = p; r = json.loads(Path(v["recipe"]).read_text(encoding="utf-8"))
            w.render_recipe(item["path"], free(SAVE_DIR / f"{Path(item['path']).stem} - {v['look']}.jpg"), r, Path(v["render"]).parent, v["aspect"])
        for p in picks: one(p)
        return f"Saved {count(len(picks), 'full-size JPEG', 'full-size JPEGs')} in {SAVE_DIR}"

    def do_presets(self, a):
        picks = self.picked(a["keys"]); d = free(SAVE_DIR / time.strftime("Presets %Y-%m-%d")); d.mkdir(parents=True)
        for _, v in picks: shutil.copy2(v["preset"], free(d / Path(v["preset"]).name))
        return f"Saved {count(len(picks), 'preset', 'presets')} in {d}. In LightCraft, import that folder in the Presets panel."

    def do_looks(self, a):
        with Link() as lc: rep = lc.run("preset.import", paths=[self.six_looks()])
        return f"Added {count(len(rep.get('imported', [])), 'preset', 'presets')} to LightCraft's Presets panel." if rep.get("imported") else "They're already in LightCraft's Presets panel."

    def six_looks(self):
        d = HERE / "auto" / "Preset Wizard looks"; d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("*.xmp"): f.unlink()  # made here, from older styles
        for f in self.looks.glob("*.json"): w.write_xmp(w.load_recipe(f), d)
        for n, s in enumerate(self.styles, 1):
            made, _ = w.write_xmp({"name": s["name"], "kind": "photo", "group": "My styles", "settings": s["settings"]} | ({"bw": True} if s["bw"] else {}), d); made.replace(d / f"mine-{n}.xmp")
        for n, s in enumerate((self.taste or {"new": []})["new"], 1):
            made, _ = w.write_xmp({"name": s["name"], "kind": "photo", "group": "My taste", "settings": s["settings"]} | ({"bw": True} if s["bw"] else {}), d); made.replace(d / f"taste-{n}.xmp")
        return str(d)

    def do_open(self, a):
        SAVE_DIR.mkdir(parents=True, exist_ok=True)
        if os.name == "nt": os.startfile(SAVE_DIR)
        else: subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(SAVE_DIR)])

    def do_launch(self, a):
        import button
        if not w.installed("lightcraft.exe"): raise Sorry("I couldn't find LightCraft on this computer.")
        if not self.link["on"] and button.lightcraft_open(): raise Sorry("LightCraft is already open without the link. Close it, then press this button again.")
        subprocess.Popen(button_command(), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))  # opens LightCraft too
        return "Opening LightCraft, with an Auto edit button that floats over it…"

    def do_shortcuts(self, a):
        exe = make_exe(); lc = w.installed("lightcraft.exe")
        links = [("Preset Wizard", exe, "", exe)] + ([("LightCraft with Preset Wizard", button_command()[0], f'"{button_command()[1]}"', lc)] if lc else [])
        q = lambda s: "'" + str(s).replace("'", "''") + "'"
        ps = "$s = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop');" + "".join(
            f"$l = $s.CreateShortcut((Join-Path $d {q(n + '.lnk')})); $l.TargetPath = {q(t)}; $l.Arguments = {q(args)}; $l.IconLocation = {q(f'{icon},0')}; $l.Save();" for n, t, args, icon in links)
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, creationflags=NO_WINDOW)
        return "Shortcuts are on your desktop."


def button_command():
    """Starts the floating button without a console window."""
    exe = Path(sys.executable); quiet = exe.with_name("pythonw.exe"); return [str(quiet if quiet.exists() else exe), str(HERE / "button.py")]


def count(n, one, many): return f"{n} {one if n == 1 else many}"


def free(p):
    """p, or p with a number when something is already there: nothing is ever overwritten."""
    q, n = p, 2
    while q.exists(): q = p.with_name(f"{p.stem} ({n}){p.suffix}"); n += 1
    return q


def workers(): return min(2, max(1, (os.cpu_count() or 2) // 3))  # each is a LightCraft of its own, and they share one graphics card


def ask(kind):
    """The system's own file dialog, in its own process: tkinter wants a main thread."""
    code = ("import tkinter as t, tkinter.filedialog as f, json; r = t.Tk(); r.withdraw(); r.attributes('-topmost', True);"
            + {"folder": "p = f.askdirectory(title='Choose a folder of photos'); print(json.dumps([p] if p else []))",
               "files": "print(json.dumps(list(f.askopenfilenames(title='Choose photos'))))",
               "presets": f"p = f.askdirectory(title='Choose the folder with your presets', initialdir={preset_folder()!r}); print(json.dumps([p] if p else []))",
               "some": f"print(json.dumps(list(f.askopenfilenames(title='Pick your presets, or a saved styles file', initialdir={preset_folder()!r}, filetypes=[('Presets and saved styles', '*.xmp *.lrtemplate *.lcpreset *.json')]))))",
               "preset": f"p = f.askopenfilename(title='Choose a preset', initialdir={preset_folder()!r}, filetypes=[('Presets', '*.xmp *.lrtemplate *.lcpreset')]); print(json.dumps([p] if p else []))"}[kind])
    exe = Path(sys.executable); con = exe.with_name("python.exe")  # pythonw has no output to read
    out = subprocess.run([str(con if con.exists() else exe), "-c", code], capture_output=True, text=True, encoding="utf-8", env=os.environ | {"PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW)
    if out.returncode: raise Sorry("The file dialog couldn't be opened.")
    return json.loads(out.stdout or "[]")


def preset_folder():
    """Where Lightroom keeps presets, when it has been installed here."""
    base = Path(os.environ.get("APPDATA") or Path.home() / "Library/Application Support") / "Adobe"
    return next((str(p) for p in (base / "CameraRaw/Settings", base / "Lightroom/Develop Presets") if p.is_dir()), None)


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
                r = fn(body); self.send(200, r if isinstance(r, dict) else {"message": r})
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
    if args == ["--shortcuts"]: return print(App().do_shortcuts({}))
    port = int(args.pop(args.index("--port") + 1)) if "--port" in args else 0
    window = "--no-window" not in args; paths = [a for a in args if not a.startswith("--")]
    if sys.stdout is None or sys.stderr is None:  # started without a console
        (HERE / "auto").mkdir(exist_ok=True); sys.stdout = sys.stderr = open(HERE / "auto" / "window.log", "a", encoding="utf-8", buffering=1)
    app = App(paths); srv = ThreadingHTTPServer(("127.0.0.1", port), handler(app)); url = f"http://127.0.0.1:{srv.server_port}/?t={app.token}"
    threading.Thread(target=app.watch_link, daemon=True).start(); threading.Thread(target=srv.serve_forever, daemon=True).start()
    if app.given: app.start(app.given, note=COPIED if any(re.search(r"-Edit(-\d+)?\.(tif|psd)$", p["path"], re.I) for p in app.given) else "", mine=bool(app.taste and app.taste["new"]))
    else: threading.Thread(target=w.warm_up, daemon=True).start()
    if window: open_window(url)
    else: print(url, flush=True)
    while time.time() - app.seen < 180 or app.busy or (app.job and app.job["running"]): time.sleep(2)  # the window was closed: hidden windows still ask once a minute


if __name__ == "__main__":
    main()
