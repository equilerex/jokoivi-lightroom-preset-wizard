#!/usr/bin/env python3
"""A small "Auto edit" button that floats over LightCraft. Select photos there, click it, and each gets an edit as a virtual copy.

  button.py          show the button, and open LightCraft with its control port when it isn't open

The edits use the taste learned in the Preset Wizard window, or the shipped looks without one. Clicking again gives the
same photos their next look. The button closes when LightCraft does.
"""
import concurrent.futures as cf, json, os, queue, socket, subprocess, sys, threading, time, traceback
from pathlib import Path

import app as a
import wizard as w

PLACE = a.HERE / "auto" / "button.json"  # where the person left it
LOCK_PORT = a.LINK_PORT + 1              # held while a button is open, so a second start does nothing
READY, WAIT, CLOSED = "ready", "wait", "closed"


class Editor:
    """Edits the selected photos. No window in here."""

    def __init__(self): self.used, self.stop = {}, False

    def edit(self, items, say):
        """Edit every photo, then add all the copies at once. Returns the sentence to show."""
        self.stop = False; looks = a.App().taste, next((d for d in w.LOOKS if d.is_dir()), None)
        out = a.HERE / "auto" / time.strftime("button-%Y%m%d-%H%M%S"); made, failed, done = {}, [], 0
        say("Trying looks on your photo…" if len(items) == 1 else f"Trying looks on the first of {len(items)} photos…"); look, first = None, 0
        while look is None and first < len(items) and not self.stop:  # one look for the whole selection, found on its first photo
            try: v = self.one(first, items[first], out, *looks); made[first] = (items[first], v); look = v["style"]
            except (Exception, SystemExit): traceback.print_exc(); failed.append(Path(items[first]["path"]).name)
            first += 1; done += 1
        with cf.ThreadPoolExecutor(a.workers()) as ex:
            jobs = {ex.submit(self.one, n, i, out, *looks, look): (n, i) for n, i in enumerate(items) if n >= first}
            for j in cf.as_completed(jobs):
                n, item = jobs[j]; done += 1
                try: v = j.result()
                except (Exception, SystemExit): traceback.print_exc(); failed.append(Path(item["path"]).name); continue
                if v: made[n] = (item, v)
                if not self.stop: say(f"Edited {done} of {len(items)}…")
        if made: self.add([made[n] for n in sorted(made)], say)
        names = {v["look"] for _, v in made.values()}
        text = f"Added {a.count(len(made), 'edit', 'edits')}" + (f": {names.pop()}." if len(names) == 1 else ".") + " Click again for another look." if made else "" if failed else "Stopped. Nothing was added."
        return (text + (f" Couldn't edit {failed[0]}" + (f" and {len(failed) - 1} more." if len(failed) > 1 else ".") if failed else "")).strip()

    def one(self, n, item, out, taste, looks, only=None):
        if self.stop: return None
        d = out / str(n); [(d / x).mkdir(parents=True, exist_ok=True) for x in ("presets", "recipes")]
        seen = self.used.setdefault(os.path.normcase(item["path"]), [])
        r = w.auto_photo(item["path"], d, 1, 1000, looks, taste, without=seen, only=only)
        if not r["variants"]: seen.clear(); r = w.auto_photo(item["path"], d, 1, 1000, looks, taste)  # it has had them all
        v = r["variants"][0]; return v | {"aspect": w.aspect_of(r["original"]), "recipe": str(d / "recipes" / (Path(v["preset"]).stem + ".json"))}

    def add(self, made, say):
        say("Adding to LightCraft…")
        with a.Link() as lc:
            ids = []
            for item, v in made:
                ids.append(a.add_copy(lc, {"path": item["path"]}, v)); self.used[os.path.normcase(item["path"])].append(v["look"])
            lc.run("library.select", ids=ids, active=ids[0])


def lightcraft_open():
    """Whether LightCraft runs at all, linked or not. Only known on Windows."""
    if os.name != "nt": return False
    return "lightcraft.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq lightcraft.exe"], capture_output=True, text=True, creationflags=a.NO_WINDOW).stdout.lower()


def in_front():
    """Whether LightCraft or this button is the window being used. None when the system can't say."""
    if os.name != "nt": return None
    import ctypes; from ctypes import wintypes as t
    u, k = ctypes.windll.user32, ctypes.windll.kernel32; pid = t.DWORD()
    u.GetForegroundWindow.restype = t.HWND; u.GetWindowThreadProcessId.argtypes = [t.HWND, ctypes.POINTER(t.DWORD)]
    k.OpenProcess.restype = t.HANDLE; k.CloseHandle.argtypes = [t.HANDLE]; k.QueryFullProcessImageNameW.argtypes = [t.HANDLE, t.DWORD, t.LPWSTR, ctypes.POINTER(t.DWORD)]
    u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
    if pid.value == os.getpid(): return True
    h = k.OpenProcess(0x1000, False, pid.value)  # may only ask for the name
    if not h: return False
    name = ctypes.create_unicode_buffer(1024); size = t.DWORD(1024); ok = k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size)); k.CloseHandle(h)
    return bool(ok) and Path(name.value).name.lower() == "lightcraft.exe"


class Button:
    BACK, FACE, TEXT, SOFT, ACCENT = "#1f1f1f", "#3a3a3a", "#f2f2f2", "#b8b8b8", "#f2b84b"

    def __init__(self, tk, opened=0.0, said=""):
        """opened: when LightCraft was started from here, 0 if it wasn't."""
        self.opened = opened; self.tk, self.editor, self.mail = tk, Editor(), queue.Queue()
        self.state, self.count, self.busy, self.linked, self.alive = WAIT, 0, False, False, True
        if os.name == "nt":
            import ctypes
            try: ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled screens
            except OSError: pass
        r = self.root = tk.Tk(); r.title("Preset Wizard"); r.configure(bg=self.BACK, padx=10, pady=10); r.resizable(False, False); r.attributes("-topmost", True)
        if os.name == "nt": r.attributes("-toolwindow", True)
        font = "Segoe UI" if os.name == "nt" else "TkDefaultFont"
        self.main = tk.Button(r, command=self.click, font=(font, 12, "bold"), width=20, pady=6, relief="flat", bd=0, bg=self.ACCENT, fg="#1a1a1a", activebackground="#ffd07a", disabledforeground="#8a8a8a", highlightthickness=2, highlightbackground=self.BACK, highlightcolor=self.TEXT)
        self.main.pack(fill="x")
        self.line = tk.Label(r, font=(font, 9), fg=self.SOFT, bg=self.BACK, wraplength=self.root.winfo_fpixels("158p"), justify="left", anchor="w"); self.line.pack(fill="x", pady=(8, 0))
        self.more = tk.Button(r, text="Choose from four looks", command=self.window, font=(font, 9, "underline"), relief="flat", bd=0, fg=self.TEXT, bg=self.BACK, activebackground=self.BACK, activeforeground=self.ACCENT, disabledforeground="#8a8a8a", cursor="hand2", anchor="w", padx=0, highlightthickness=1, highlightbackground=self.BACK, highlightcolor=self.TEXT)
        self.more.pack(anchor="w", pady=(4, 0))
        r.protocol("WM_DELETE_WINDOW", self.close); r.update_idletasks(); self.place()
        threading.Thread(target=w.warm_up, daemon=True).start()
        self.said = said; self.draw(); threading.Thread(target=self.watch, daemon=True).start(); r.after(100, self.tick)

    def place(self):
        r = self.root; W, H = r.winfo_screenwidth(), r.winfo_screenheight(); wide, high = r.winfo_reqwidth(), r.winfo_reqheight(); x, y = W - wide - 60, H - high - 120
        try: x, y = (int(v) for v in json.loads(PLACE.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError): pass
        if os.name != "nt": x, y = max(0, min(W - 100, x)), max(0, min(H - 100, y))
        else:  # a second screen may be gone since
            import ctypes; m = ctypes.windll.user32.GetSystemMetrics; left, top = m(76), m(77)
            x, y = max(left, min(left + m(78) - wide, x)), max(top, min(top + m(79) - high - 40, y))
        r.geometry(f"+{x}+{y}")

    def watch(self):
        """Follows the selection from its own thread: LightCraft can take a moment to answer."""
        was = False; gone = 0
        while self.alive:
            try:
                with a.Link(5) as lc: n = len(lc.run("library.state")["selection"]["ids"])
                was, gone = True, 0; self.mail.put((READY, n))
            except a.Sorry as e:
                gone += 1
                if "isn't linked" not in str(e): self.mail.put((WAIT, 0))        # busy or minimised
                elif was and gone > 2 and not self.busy: return self.mail.put((None, 0))  # LightCraft was closed
                elif time.time() - self.opened > 25: self.mail.put((CLOSED, 0))
                else: self.mail.put((WAIT, 0))
            except Exception: traceback.print_exc()
            time.sleep(1)

    def tick(self):
        while not self.mail.empty():
            kind, v = self.mail.get()
            if kind is None: return self.close()
            if kind == "say": self.said = v
            elif kind == "done": self.busy, self.said = False, v
            else:
                if kind == READY and v != self.count and not self.busy and self.state == READY and self.fresh < time.time(): self.said = ""
                self.state, self.count = kind, v
        self.draw(); front = in_front()
        if front is not None and front != bool(self.root.attributes("-topmost")): self.root.attributes("-topmost", front)
        self.root.after(250, self.tick)

    fresh = 0  # a result stays on screen at least until then

    def draw(self):
        n = self.count; on = True
        if self.busy: text, line = "Stop", self.said
        elif self.state == CLOSED: text, line = "Open LightCraft", self.said or "LightCraft isn't open with the link to this button."
        elif self.state == WAIT: text, line, on = "Auto edit", "Waiting for LightCraft…", False
        elif not n: text, line, on = "Auto edit", self.said or "Select photos in LightCraft.", False
        else: text, line = f"Auto edit {a.count(n, 'photo', 'photos')}", self.said or "Adds an edited virtual copy. The original stays as it is."
        if self.busy and self.editor.stop: text, on = "Stopping…", False
        look = (text, "normal" if on else "disabled", self.FACE if self.busy or not on else self.ACCENT, line, "normal" if self.state == READY and n and not self.busy else "disabled")
        if look != getattr(self, "drawn", None):
            self.drawn = look; self.main.configure(text=text, state=look[1], bg=look[2], fg=self.TEXT if self.busy else "#1a1a1a"); self.line.configure(text=line); self.more.configure(state=look[4])

    def click(self):
        if self.busy: self.editor.stop = True
        elif self.state == CLOSED:
            try: open_lightcraft(); self.opened, self.said, self.state = time.time(), "", WAIT
            except a.Sorry as e: self.said = str(e)
        else: self.busy = True; self.said = "Reading the selection…"; threading.Thread(target=self.work, daemon=True).start()
        self.draw()

    def work(self):
        say = lambda t: self.mail.put(("say", t)); text = "Something went wrong. Nothing was changed on your originals."
        try:
            items = a.selection()
            text = self.editor.edit(items, say) if items else "Those aren't photos on your disk. Select others."
        except a.Sorry as e: text = str(e)
        except (Exception, SystemExit): traceback.print_exc()
        finally: self.fresh = time.time() + 6; self.mail.put(("done", text))

    def window(self):
        """The Preset Wizard window with the selected photos, to choose among four edits."""
        try: paths = [i["path"] for i in a.selection()]
        except a.Sorry as e: self.said = str(e); return
        if paths: subprocess.Popen([sys.executable, str(a.HERE / "app.py"), *paths[:200]], creationflags=a.NO_WINDOW)

    def close(self):
        self.alive = False; self.editor.stop = True
        try: PLACE.parent.mkdir(exist_ok=True); PLACE.write_text(json.dumps([self.root.winfo_x(), self.root.winfo_y()]), encoding="utf-8")
        except OSError: pass
        self.root.destroy()


def open_lightcraft():
    if os.name != "nt": raise a.Sorry(f"Start LightCraft with: lightcraft --control {a.LINK_PORT}")
    exe = w.installed("lightcraft.exe")
    if not exe: raise a.Sorry("I couldn't find LightCraft on this computer.")
    if lightcraft_open(): raise a.Sorry("LightCraft is open without the link. Close it, then click again.")
    subprocess.Popen([exe, "--control", str(a.LINK_PORT)], creationflags=subprocess.DETACHED_PROCESS)


def main():
    if sys.stdout is None or sys.stderr is None:  # started without a console
        (a.HERE / "auto").mkdir(exist_ok=True); sys.stdout = sys.stderr = open(a.HERE / "auto" / "button.log", "a", encoding="utf-8", buffering=1)
    lock = socket.socket()
    try: lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError: lock = None
    try:
        with a.Link(5): linked = True
    except a.Sorry: linked = False
    opened, said = 0.0, ""
    if not linked:
        try: open_lightcraft(); opened = time.time()
        except a.Sorry as e: said = str(e)
    if not lock: return  # there is a button already
    try: import tkinter as tk
    except ImportError: sys.exit("This Python has no tkinter, which draws the button. Use the Preset Wizard window (app.py) instead.")
    b = Button(tk, opened, said); b.root.mainloop(); lock.close()


if __name__ == "__main__":
    main()
