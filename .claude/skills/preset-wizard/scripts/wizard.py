#!/usr/bin/env python3
"""Preset Wizard: turn edit recipes (JSON) into XMP presets and see them rendered by LightCraft.

  wizard.py doctor                                   find lightcraft-cli and check it runs
  wizard.py analyze PHOTO... [-o DIR]                render unedited, print measurements
  wizard.py build RECIPE... [-o DIR] [--photo P]     recipe JSON -> .xmp preset
  wizard.py try -p PHOTO... -r RECIPE... -o DIR      render every recipe on every photo,
        [--auto] [--size N]                          contact sheet + measurements + warnings
  wizard.py auto PHOTO|FOLDER... -o DIR              no hands: corrected, checked presets for every photo
  wizard.py final PHOTO RECIPE -o DIR [--auto]       .xmp preset + full-size JPEG

--auto runs LightCraft's Auto before the preset, as pressing Shift+A in the app would.

Needs Python 3.10+, Pillow, numpy, OpenCV (faces), onnxruntime (subject and sky) and lightcraft-cli (PATH or $LIGHTCRAFT_CLI).
Renders always go through the generated .xmp, so what you see is what the file does.
"""
import argparse, atexit, base64, concurrent.futures as cf, contextlib, functools, io, json, os, re, shutil, subprocess, sys, tempfile, threading, uuid
if __name__ == "__main__": sys.modules["wizard"] = sys.modules["__main__"]  # balance, styles and taste import this file: one copy, one set of errors and open photos
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

import masks

BANDS = ["Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta"]
RAW_EXT = {".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".raf", ".rw2", ".orf", ".pef", ".srw", ".x3f", ".rwl"}


class RecipeError(Exception):
    pass


def field_table():
    """recipe control id -> (crs field, min, max). Names and ranges follow LightCraft's own control list."""
    t = {}
    def add(cid, crs, lo=-100, hi=100):
        t[cid] = (crs, lo, hi)
    add("light.exposure", "Exposure2012", -5, 5)
    for n in ("contrast", "highlights", "shadows", "whites", "blacks"):
        add(f"light.{n}", n.capitalize() + "2012")
    add("effects.texture", "Texture"); add("effects.clarity", "Clarity2012"); add("effects.dehaze", "Dehaze")
    add("color.vibrance", "Vibrance"); add("color.saturation", "Saturation")
    for b in BANDS:
        add(f"mixer.{b.lower()}.hue", f"HueAdjustment{b}")
        add(f"mixer.{b.lower()}.sat", f"SaturationAdjustment{b}")
        add(f"mixer.{b.lower()}.lum", f"LuminanceAdjustment{b}")
        add(f"bw.{b.lower()}", f"GrayMixer{b}")
    for n in ("Shadows", "Darks", "Lights", "Highlights"):
        add(f"curve.{n.lower()}", f"Parametric{n}")
    for zone, hue, sat, lum in (
        ("shadows", "SplitToningShadowHue", "SplitToningShadowSaturation", "ColorGradeShadowLum"),
        ("midtones", "ColorGradeMidtoneHue", "ColorGradeMidtoneSat", "ColorGradeMidtoneLum"),
        ("highlights", "SplitToningHighlightHue", "SplitToningHighlightSaturation", "ColorGradeHighlightLum"),
        ("global", "ColorGradeGlobalHue", "ColorGradeGlobalSat", "ColorGradeGlobalLum"),
    ):
        add(f"grading.{zone}.hue", hue, 0, 360); add(f"grading.{zone}.sat", sat, 0, 100); add(f"grading.{zone}.lum", lum)
    add("grading.blending", "ColorGradeBlending", 0, 100); add("grading.balance", "SplitToningBalance")
    add("vignette.amount", "PostCropVignetteAmount"); add("vignette.midpoint", "PostCropVignetteMidpoint", 0, 100)
    add("vignette.roundness", "PostCropVignetteRoundness"); add("vignette.feather", "PostCropVignetteFeather", 0, 100)
    add("vignette.highlights", "PostCropVignetteHighlightContrast", 0, 100)
    add("grain.amount", "GrainAmount", 0, 100); add("grain.size", "GrainSize", 0, 100); add("grain.roughness", "GrainFrequency", 0, 100)
    add("detail.sharpenAmount", "Sharpness", 0, 150); add("detail.sharpenRadius", "SharpenRadius", 0.5, 3)
    add("detail.sharpenDetail", "SharpenDetail", 0, 100); add("detail.sharpenMasking", "SharpenEdgeMasking", 0, 100)
    add("detail.nrLuminance", "LuminanceSmoothing", 0, 100); add("detail.nrColor", "ColorNoiseReduction", 0, 100)
    add("calibration.shadowsTint", "ShadowTint")
    for c in ("Red", "Green", "Blue"):
        add(f"calibration.{c.lower()}Hue", f"{c}Hue"); add(f"calibration.{c.lower()}Sat", f"{c}Saturation")
    return t


FIELDS = field_table()
CURVES = {"curve.master": "ToneCurvePV2012", "curve.red": "ToneCurvePV2012Red",
          "curve.green": "ToneCurvePV2012Green", "curve.blue": "ToneCurvePV2012Blue"}
LOCAL = {"exposure": ("LocalExposure2012", 4), "contrast": ("LocalContrast2012", 100), "highlights": ("LocalHighlights2012", 100),
         "shadows": ("LocalShadows2012", 100), "whites": ("LocalWhites2012", 100), "blacks": ("LocalBlacks2012", 100),
         "clarity": ("LocalClarity2012", 100), "texture": ("LocalTexture", 100), "dehaze": ("LocalDehaze", 100),
         "temp": ("LocalTemperature", 100), "tint": ("LocalTint", 100), "saturation": ("LocalSaturation", 100),
         "sharpness": ("LocalSharpness", 100), "noise": ("LocalLuminanceNoise", 100)}
# Exposure correction and white balance belong to one photo. A look that sets them only fits the photo it was made on.
NOT_IN_LOOKS = {"light.exposure", "light.contrast", "light.highlights", "light.shadows", "light.whites", "light.blacks",
                "color.vibrance", "color.saturation"}


def number(v, what, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise RecipeError(f"{what}: expected a number, got {v!r}")
    if not lo <= v <= hi:
        raise RecipeError(f"{what}: {v} is outside {lo}..{hi}")
    return v


def load_recipe(path):
    r = json.loads(Path(path).read_text(encoding="utf-8"))
    if "base" in r:  # a photo recipe on top of a look: the photo's own values win
        if r.get("kind") != "photo":
            raise RecipeError(f"{path}: only a photo recipe can have a \"base\" look")
        base = load_recipe(Path(path).parent / r.pop("base"))
        if base.get("bw") and "bw" not in r: r["bw"] = True
        r["settings"] = base.get("settings", {}) | r.get("settings", {})
        r["masks"] = base.get("masks", []) + r.get("masks", [])
    check_recipe(r, Path(path).name)
    return r


def check_recipe(r, where="recipe"):
    if not isinstance(r.get("name"), str) or not r["name"].strip():
        raise RecipeError(f"{where}: needs a \"name\"")
    if r.get("kind") not in ("photo", "look"):
        raise RecipeError(f"{where}: \"kind\" must be \"photo\" (one photo) or \"look\" (reusable)")
    extra = set(r) - {"name", "group", "kind", "intent", "bw", "wb", "settings", "masks"}
    if extra:
        raise RecipeError(f"{where}: unknown keys {sorted(extra)}")
    s = r.get("settings", {})
    for k, v in s.items():
        if k in CURVES:
            if len(v) < 2 or any(len(p) != 2 for p in v):
                raise RecipeError(f"{where}: {k} needs at least two [x, y] points")
            for p in v:
                number(p[0], f"{where}: {k}", 0, 255); number(p[1], f"{where}: {k}", 0, 255)
            xs = [p[0] for p in v]
            if xs != sorted(set(xs)):
                raise RecipeError(f"{where}: {k} x values must increase")
        elif k in FIELDS:
            number(v, f"{where}: {k}", FIELDS[k][1], FIELDS[k][2])
        else:
            raise RecipeError(f"{where}: unknown control {k!r}")
    if r["kind"] == "look":
        bad = sorted(NOT_IN_LOOKS & set(s)) + (["wb"] if "wb" in r else [])
        if bad:
            raise RecipeError(f"{where}: a look can't set {', '.join(bad)}: those correct one photo and would overwrite its own values. "
                              "Use curves, grading, mixer, calibration or effects")
        if any(sh.get("type") in ("linear", "radial") for m in r.get("masks", []) for sh in m.get("shapes", [])):
            raise RecipeError(f"{where}: a look can't use linear or radial masks: their position only fits one photo")
    if "wb" in r and not ({"kelvin"} <= set(r["wb"]) <= {"kelvin", "tint"} or {"warmth"} <= set(r["wb"]) <= {"warmth", "tint"}):
        raise RecipeError(f"{where}: wb is {{kelvin, tint?}} for raws or {{warmth, tint?}} for JPEGs")
    for m in r.get("masks", []):
        if not m.get("shapes") or not m.get("adjust"):
            raise RecipeError(f"{where}: every mask needs \"shapes\" and \"adjust\"")
        for sh in m["shapes"]:
            if sh.get("type") not in ("subject", "background", "sky", "linear", "radial", "luminance"): raise RecipeError(f"{where}: unknown mask shape {sh.get('type')!r}")
        for k, v in m["adjust"].items():
            if k not in LOCAL:
                raise RecipeError(f"{where}: unknown mask adjustment {k!r} (known: {', '.join(LOCAL)})")
            number(v, f"{where}: mask {k}", -LOCAL[k][1], LOCAL[k][1])


def fmt(v):
    return f"{v:+.6g}" if v else "0"


def shape_xml(sh, aspect):
    op = {"add": 0, "subtract": 1, "intersect": 2}[sh.get("op", "add")]
    inv = bool(sh.get("invert"))
    a = {"MaskActive": "true", "MaskBlendMode": op, "MaskInverted": str(inv).lower(), "MaskValue": 1}
    kind = sh.get("type")
    if kind in ("subject", "sky"):
        a |= {"What": "Mask/Image", "MaskSubType": 1 if kind == "subject" else 2}
    elif kind == "linear":  # full strength at `from`, fades to nothing at `to`
        (fx, fy), (zx, zy) = sh["from"], sh["to"]
        a |= {"What": "Mask/Gradient", "FullX": fx, "FullY": fy, "ZeroX": zx, "ZeroY": zy}
    elif kind == "radial":  # center/radius as fractions of the photo's width and height
        (cx, cy), (rx, ry) = sh["center"], sh["radius"]
        # LightCraft reads a preset's ellipse as if the photo were 3:2. Undo that for this photo's shape.
        long_ = max(aspect, 1.0)
        ex, ey = rx * aspect / long_, ry / long_ * 1.5
        a |= {"What": "Mask/CircularGradient", "Version": 2, "Flipped": str(not inv).lower(), "Angle": sh.get("angle", 0),
              "Feather": sh.get("feather", 50), "Left": round(cx - ex, 6), "Right": round(cx + ex, 6),
              "Top": round(cy - ey, 6), "Bottom": round(cy + ey, 6)}
    elif kind == "luminance":  # [fade-in start, full from, full to, fade-out end], 0..1
        lo = " ".join(f"{x:.6f}" for x in sh["range"])
        attrs = " ".join(f"crs:{k}={quoteattr(str(v))}" for k, v in (a | {"What": "Mask/RangeMask"}).items())
        return (f"<rdf:li><rdf:Description {attrs}><crs:CorrectionRangeMask crs:Version=\"3\" crs:Type=\"2\" "
                f"crs:Invert=\"false\" crs:LumRange=\"{lo}\"/></rdf:Description></rdf:li>")
    else:
        raise RecipeError(f"a {kind!r} mask can't be stored in an .xmp preset")
    return "<rdf:li " + " ".join(f"crs:{k}={quoteattr(str(v))}" for k, v in a.items()) + "/>"


def to_xmp(r, aspect=1.5):
    """Recipe -> (xmp text, preset uuid). The uuid follows the content: LightCraft and Lightroom key presets by it."""
    uid = uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(r, sort_keys=True) + f"|{aspect:.3f}").hex.upper()
    s = dict(r.get("settings", {}))
    a = {"PresetType": "Normal", "Cluster": "", "UUID": uid, "SupportsAmount": "True", "SupportsColor": "True",
         "SupportsMonochrome": "True", "SupportsHighDynamicRange": "True", "SupportsNormalDynamicRange": "True",
         "SupportsSceneReferred": "True", "SupportsOutputReferred": "True", "Version": "15.0", "ProcessVersion": "11.0",
         "HasSettings": "True"}
    if "wb" in r:
        w = r["wb"]
        a["WhiteBalance"] = "Custom"
        if "kelvin" in w:
            a |= {"Temperature": int(w["kelvin"]), "Tint": fmt(w.get("tint", 0))}
        else:
            a |= {"IncrementalTemperature": fmt(w["warmth"]), "IncrementalTint": fmt(w.get("tint", 0))}
    if r.get("bw"):
        a["ConvertToGrayscale"] = "True"
    for k, v in s.items():
        if k in FIELDS:
            a[FIELDS[k][0]] = fmt(v)
    body = [f'<crs:Name><rdf:Alt><rdf:li xml:lang="x-default">{escape(r["name"])}</rdf:li></rdf:Alt></crs:Name>',
            f'<crs:Group><rdf:Alt><rdf:li xml:lang="x-default">{escape(r.get("group", "Preset Wizard"))}</rdf:li></rdf:Alt></crs:Group>']
    if any(c in s for c in CURVES):
        a["ToneCurveName2012"] = "Custom"
        for c, crs in CURVES.items():  # always all four: a partial set is ignored
            pts = s.get(c, [[0, 0], [255, 255]])
            body.append(f"<crs:{crs}><rdf:Seq>" + "".join(f"<rdf:li>{round(x)}, {round(y)}</rdf:li>" for x, y in pts) + f"</rdf:Seq></crs:{crs}>")
    if r.get("masks") and not masks.found(r):  # finished selections only fit in LightCraft's own format
        out = []
        for i, m in enumerate(r["masks"]):
            adj = {"What": "Correction", "CorrectionAmount": 1, "CorrectionActive": "true", "CorrectionName": m.get("name", f"Mask {i + 1}")}
            adj |= {LOCAL[k][0]: round(v / LOCAL[k][1], 6) for k, v in m["adjust"].items()}
            attrs = " ".join(f"crs:{k}={quoteattr(str(v))}" for k, v in adj.items())
            out.append(f"<rdf:li><rdf:Description {attrs}><crs:CorrectionMasks><rdf:Seq>"
                       + "".join(shape_xml(sh, aspect) for sh in m["shapes"]) + "</rdf:Seq></crs:CorrectionMasks></rdf:Description></rdf:li>")
        body.append("<crs:MaskGroupBasedCorrections><rdf:Seq>" + "".join(out) + "</rdf:Seq></crs:MaskGroupBasedCorrections>")
    attrs = "\n   ".join(f"crs:{k}={quoteattr(str(v))}" for k, v in a.items())
    return ('<x:xmpmeta xmlns:x="adobe:ns:meta/">\n <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
            '  <rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"\n   '
            + attrs + ">\n   " + "\n   ".join(body) + "\n  </rdf:Description>\n </rdf:RDF>\n</x:xmpmeta>\n"), uid


# ---------- LightCraft ----------

def installed(exe):
    """A program of the LightCraft Windows install, wherever its installer puts it."""
    for root in ("ProgramFiles", "LOCALAPPDATA", "ProgramFiles(x86)"):
        base = os.environ.get(root)
        if base:
            p = Path(base) / ("Programs" if root == "LOCALAPPDATA" else "") / "ArtCraft/LightCraft" / exe
            if p.exists(): return str(p)


def cli():
    p = os.environ.get("LIGHTCRAFT_CLI") or shutil.which("lightcraft-cli") or installed("lightcraft-cli.exe")
    if not p or not Path(p).exists():
        sys.exit("lightcraft-cli not found. Build it (see README) and put it on PATH or set LIGHTCRAFT_CLI.")
    return p


class Session:
    """One LightCraft process that keeps photos open. Starting it can take 15 seconds, because its graphics side is prepared each time,
    and decoding a raw takes one more. So it's started once and used for one photo after another."""
    def __init__(self, photo):
        self.n = 0; self.seen = {}; self.photo = Path(photo).resolve()
        self.p = subprocess.Popen([cli(), "mcp", "--headless", str(self.photo)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            self.ask("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "preset-wizard", "version": "1"}})
            self.load(self.photo, True)
        except BaseException: self.close(); raise

    def load(self, photo, first=False):
        """Make this the open photo."""
        self.photo = Path(photo).resolve(); key = (self.photo, self.photo.stat().st_mtime_ns)
        if key not in self.seen:
            if first: i = None
            else:
                r = self.command("library.import", {"paths": [str(self.photo)], "mode": "add"})
                if not r.get("imported"): raise RuntimeError(f"{photo}: LightCraft couldn't open it")
                i = r["imported"][0]; self.command("library.select", {"ids": [i], "active": i})
            start = self.command("develop.get", {}); self.command("develop.reset", {}); self.seen[key] = (i, start, self.command("develop.get", {}) == start)
            if first: self.seen[key] = (self.command("library.state", {})["selection"]["active"],) + self.seen[key][1:]
        i, self.start, self.plain = self.seen[key]; self.command("library.select", {"ids": [i], "active": i})

    def preview(self, path, size):
        """The same picture as an export of this size, about ten times as fast: an export works through the full-size photo first."""
        r = self.ask("tools/call", {"name": "render_preview", "arguments": {"max_side": size, "format": "png"}}).get("result", {})
        data = next((c["data"] for c in r.get("content", []) if c.get("type") == "image"), None)
        if not data or r.get("isError"): return False
        from PIL import Image
        with Image.open(io.BytesIO(base64.b64decode(data))) as im:
            if max(im.size) != size: return False
            im.convert("RGB").save(path, **({} if str(path).lower().endswith(".png") else {"quality": 95, "subsampling": 0}))
        return True

    def ask(self, method, params):
        self.n += 1; self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n"); self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line: raise OSError("LightCraft closed")
            r = json.loads(line)
            if r.get("id") == self.n: return r

    def command(self, name, params):
        if name == "app.export" and 0 < params.get("longEdge", 0) <= 2048 and "path" in params and self.preview(params["path"], params["longEdge"]): return {}
        r = self.ask("tools/call", {"name": "command_run", "arguments": {"id": name, "params": params}}); res = r.get("result", {}); text = "".join(c.get("text", "") for c in res.get("content", []))
        if "error" in r or res.get("isError"): raise RuntimeError(f"{self.photo}: {name}: {text or r.get('error')}")
        if "structuredContent" in res: return res["structuredContent"]
        try: return json.loads(text)
        except ValueError: return None

    def rows(self, cmds):
        self.command("develop.reset", {})
        if not self.plain: self.command("develop.merge", {"settings": self.start})
        return [(name, self.command(name, params)) for name, params in cmds]

    def close(self):
        with contextlib.suppress(OSError): self.p.stdin.close()
        try: self.p.wait(10)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        self.p.stdout.close()


_open = threading.local()
_idle, _idle_lock = [], threading.Lock()  # LightCraft processes waiting for their next photo


def session(photo):
    """A running LightCraft with this photo open, started only when none is waiting."""
    with _idle_lock: s = _idle.pop() if _idle else None
    if s and len(s.seen) < 60:  # photos stay in its memory
        try: s.load(photo); return s
        except (OSError, ValueError, KeyError): pass  # it stopped
        except RuntimeError: rest(s); raise
    if s: s.close()
    return Session(photo)


def rest(s):
    with _idle_lock:
        if s.p.poll() is None and len(_idle) < 4: _idle.append(s); return
    s.close()


@atexit.register
def close_all():
    with _idle_lock: waiting = _idle[:]; _idle.clear()
    for s in waiting: s.close()


def warm_up():
    """Start LightCraft ahead of the first photo, so nobody waits for it later."""
    try:
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "warm.png"; Image.new("RGB", (64, 48), (120, 110, 100)).save(p); s = Session(p); s.preview(Path(t) / "out.png", 64); s.seen.clear()
        rest(s)
    except (Exception, SystemExit): pass  # the first photo will say what's wrong


@contextlib.contextmanager
def opened(photo):
    """Keep a photo open in LightCraft for this thread, for as long as the block runs."""
    before = getattr(_open, "s", None)
    if before and before.photo == Path(photo).resolve(): yield; return
    try: s = session(photo)
    except (OSError, ValueError, RuntimeError): s = None  # then every call starts LightCraft on its own
    _open.s = s
    try: yield
    finally:
        _open.s = before
        if s: rest(s)


def held(f):
    """The function's first argument is a photo to keep open while it runs."""
    @functools.wraps(f)
    def g(photo, *a, **k):
        with opened(photo): return f(photo, *a, **k)
    return g


def lc_run(photo, *cmds):
    """Run LightCraft commands on one photo as it was imported; returns each command's result, the last one's when a command repeats."""
    return dict(lc_rows(photo, *cmds))


def lc_rows(photo, *cmds):
    """The same, as a list of (command, result)."""
    s = getattr(_open, "s", None)
    if s and s.photo == Path(photo).resolve():
        try: return s.rows(cmds)
        except (OSError, ValueError): _open.s = None; s.close()  # it stopped: start over below
    args = [cli(), "run", "--import", str(Path(photo).resolve())]
    for name, params in cmds:
        args += [name, json.dumps(params)]
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    rows = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
    bad = [f"{r['command']}: {r.get('error')}" for r in rows if not r.get("ok")]
    if bad or p.returncode or len(rows) < len(cmds):
        raise RuntimeError(f"{photo}: " + ("; ".join(bad) or p.stderr.strip()[-800:] or "LightCraft gave no result"))
    return [(r["command"], r["result"]) for r in rows]


def preset_cmds(r, folder, aspect):
    """The LightCraft commands that put a recipe on the active photo."""
    cmds = []
    if r.get("settings") or r.get("bw") or "wb" in r or (r.get("masks") and not masks.found(r)):  # LightCraft refuses an empty preset
        xmp, uid = write_xmp(r, folder, aspect)
        cmds = [("preset.import", {"paths": [str(xmp.resolve())]}), ("preset.apply", {"id": f"user.xmp.{uid.lower()}"})]
    if masks.found(r): cmds.append(("develop.merge", {"settings": {"masks": masks.for_lightcraft(r, aspect)}}))
    return cmds


def render_recipe(photo, out, r, folder, aspect, size=None, auto=False):
    """Render a recipe whose subject and sky masks have been filled in."""
    check_recipe(r, r["name"])
    render(photo, out, auto=auto, size=size, cmds=preset_cmds(r, folder, aspect))


GROUPS = ["treatment", "whiteBalance", "light", "toneCurve", "color", "colorMixer", "colorGrading", "effects", "vignette", "grain", "detail", "calibration", "masks"]


def save_preset(photo, r, folder, aspect):
    """The preset to keep: .xmp, or LightCraft's own .lcpreset when it holds selections made for this photo."""
    if not masks.found(r): return write_xmp(r, folder, aspect)[0]
    p = (Path(folder) / f"{slug(r['name'])}.lcpreset").resolve(); p.unlink(missing_ok=True)
    lc_run(photo, *preset_cmds(r, folder, aspect), ("preset.create", {"name": r["name"], "group": r.get("group", "Preset Wizard"), "groups": GROUPS}), ("preset.export", {"path": str(p)}))
    f = json.loads(p.read_text(encoding="utf-8")); f["presets"] = [x for x in f["presets"] if x["name"] == r["name"] and x["group"] == r.get("group", "Preset Wizard")][-1:]
    f["presets"][0]["id"] = "user.wizard." + to_xmp(r, aspect)[1].lower()
    p.write_text(json.dumps(f), encoding="utf-8"); (Path(folder) / f"{slug(r['name'])}.xmp").unlink(missing_ok=True)
    return p


def render(photo, out, xmp=None, uid=None, auto=False, size=None, cmds=()):
    """Render through LightCraft. Raises if any part of the preset was not understood."""
    out = Path(out).resolve()
    cmds = ([("develop.auto", {})] if auto else []) + list(cmds)
    if xmp:
        cmds += [("preset.import", {"paths": [str(Path(xmp).resolve())]}), ("preset.apply", {"id": f"user.xmp.{uid.lower()}"})]
    out.unlink(missing_ok=True)  # an export never overwrites; it would pick another name
    cmds.append(("app.export", {"path": str(out), "quality": 92} | ({"longEdge": size} if size else {})))
    res = lc_run(photo, *cmds)
    if "preset.import" in res:
        rep = res["preset.import"]
        lost = [u for row in rep.get("imported", []) for u in row.get("unmapped", [])]
        if lost or rep.get("failed"):
            raise RuntimeError(f"{xmp or photo}: LightCraft did not take {lost or rep['failed']}")
    if not out.exists():
        raise RuntimeError(f"{photo}: LightCraft wrote no {out}")
    return res


# ---------- measurements ----------

def oklab(path):
    """(rgb 0..1, Oklab) of a picture, at most 640 pixels wide or high. Don't change the arrays: the last few are kept."""
    f = Path(path).stat(); return _oklab(str(path), f.st_mtime_ns, f.st_size)


@functools.lru_cache(maxsize=6)
def _oklab(path, *_):
    import numpy as np
    from PIL import Image
    with Image.open(path) as f: im = f.convert("RGB")
    im.thumbnail((640, 640)); px = np.asarray(im); x = np.arange(256, dtype=np.float32) / 255
    rgb = x[px]; lin = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)[px]
    lms = np.cbrt(lin @ np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]], np.float32).T)
    lab = lms @ np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099], [.0259040371, .7827717662, -.8086757660]], np.float32).T
    rgb.flags.writeable = lab.flags.writeable = False
    return rgb, lab


def lit_pixels(path):
    """The subject side of a photo: everything but the near-black around it."""
    L = oklab(path)[1][..., 0] * 100
    return L > 15 if (L > 15).mean() > 0.03 else L > -1


def measure(path, lit=None):
    """`lit`: the original's lit_pixels, so a look that lifts the blacks isn't mistaken for a brighter subject."""
    import numpy as np
    rgb, lab = oklab(path)
    L, a, b = lab[..., 0] * 100, lab[..., 1] * 100, lab[..., 2] * 100
    C = np.hypot(a, b); h = np.degrees(np.arctan2(b, a)) % 360
    p = {f"p{q}": round(float(np.percentile(L, q)), 1) for q in (1, 10, 50, 90, 99)}
    near = C < 4  # near-neutral pixels show the cast
    def zone(m):
        return [round(float(a[m].mean()), 1), round(float(b[m].mean()), 1)] if m.sum() > 50 else None
    bands = {}
    for name, lo, hi in (("red", 5, 35), ("orange", 35, 80), ("yellow", 80, 115), ("green", 115, 165), ("aqua", 165, 230), ("blue", 230, 285), ("purple", 285, 325), ("magenta", 325, 365)):
        m = (C > 4) & (((h >= lo) & (h < hi)) | ((h + 360 >= lo) & (h + 360 < hi)))
        if m.mean() > 0.01:
            bands[name] = {"area%": round(float(m.mean() * 100), 1), "chroma": round(float(C[m].mean()), 1), "L": round(float(L[m].mean()), 1)}
    if lit is None or lit.shape != L.shape: lit = lit_pixels(path)
    return {"L": p, "lit": round(float(np.median(L[lit])), 1), "dark%": round(float((~lit).mean() * 100), 1),
            "warmth": round(float(b.mean()), 1), "black_clip%": round(float((rgb.max(-1) <= 1 / 255).mean() * 100), 2),
            "white_clip%": round(float((rgb.min(-1) >= 254 / 255).mean() * 100), 2),
            "channel_clip%": round(float((rgb.max(-1) >= 254 / 255).mean() * 100), 2),
            "chroma_mean": round(float(C.mean()), 1), "chroma_p99": round(float(np.percentile(C, 99)), 1),
            "neutrals_ab": {"all": zone(near), "shadows": zone(near & (L < 40)), "highlights": zone(near & (L > 75))}, "colors": bands}


def warnings(before, after, bw=False):
    """What usually makes an edit look broken. Prompts to look again, not verdicts."""
    w, b, a = [], before, after
    if a["white_clip%"] > b["white_clip%"] + 1: w.append(f"blown whites {b['white_clip%']}% -> {a['white_clip%']}%")
    if a["channel_clip%"] > b["channel_clip%"] + 3: w.append(f"clipped colour channel {b['channel_clip%']}% -> {a['channel_clip%']}%")
    if a["black_clip%"] > b["black_clip%"] + 2: w.append(f"crushed blacks {b['black_clip%']}% -> {a['black_clip%']}%")
    if abs(a["L"]["p50"] - b["L"]["p50"]) > 15: w.append(f"midtones moved {b['L']['p50']} -> {a['L']['p50']}")
    if a["L"]["p99"] - a["L"]["p1"] < 45: w.append("flat: little range between darkest and lightest")
    if b["L"]["p99"] > 85 and a["L"]["p99"] < b["L"]["p99"] - 12: w.append(f"whites went grey {b['L']['p99']} -> {a['L']['p99']}")
    elif a["L"]["p99"] < 75: w.append("dull: no bright highlights")
    if not bw and a["chroma_p99"] > max(b["chroma_p99"] * 1.35, 22): w.append(f"strong colours pushed {b['chroma_p99']} -> {a['chroma_p99']}")
    if not bw and a["chroma_mean"] < b["chroma_mean"] * 0.5: w.append("lost over half its colour")
    return w


def sheet(rows, labels, out, captions=None):
    from PIL import Image, ImageDraw, ImageFont
    n = len(labels); cell = max(360, min(760, 2300 // n)); font = ImageFont.load_default(20); pad, head = 8, 32
    ims = []
    for row in rows:
        r = [Image.open(p).convert("RGB") for p in row]
        for im in r: im.thumbnail((cell, cell), Image.LANCZOS)
        ims.append(r)
    W = n * (cell + pad) + pad; H = head + sum(max(i.height for i in r) + pad for r in ims) + pad
    S = Image.new("RGB", (W, H), (119, 119, 119)); d = ImageDraw.Draw(S)  # mid grey, so it doesn't bias the eye
    for i, l in enumerate(labels): d.text((pad + i * (cell + pad), 5), l, fill="white", font=font)
    y = head
    for n_row, r in enumerate(ims):
        for i, im in enumerate(r):
            x = pad + i * (cell + pad) + (cell - im.width) // 2
            S.paste(im, (x, y))
            if captions and captions[n_row][i]:
                d.text((x + 6, y + 4), captions[n_row][i], fill="white", font=font, stroke_width=2, stroke_fill="black")
        y += max(i.height for i in r) + pad
    S.save(out, quality=93)


# ---------- automatic presets ----------

LOOKS = [d / "looks" for d in Path(__file__).resolve().parents]  # next to this file, or at the top of the repo


def pick_looks(m, count):
    """Shipped looks that suit this light, best first."""
    if m["dark%"] > 35 or m["lit"] < 36: order = ["night-cinema", "soft-film", "silver-print", "clean-depth", "last-light", "northern-quiet"]
    elif m["warmth"] > 3: order = ["clean-depth", "last-light", "soft-film", "silver-print", "night-cinema", "northern-quiet"]
    else: order = ["clean-depth", "northern-quiet", "soft-film", "silver-print", "last-light", "night-cinema"]
    return order[:count]


def target_lit(m):
    """How bright the lit part should be. Dark scenes stay dark: only part of the way to normal."""
    lit = m["lit"]
    if lit < 48: return lit + (48 - lit) * (0.35 if m["dark%"] > 35 or m["L"]["p90"] < 55 else 0.6)
    if lit > 74: return 74 + (lit - 74) * 0.5
    return lit


MODEL = Path(__file__).resolve().parent / "face_yunet.onnx"  # YuNet, MIT licence, from OpenCV's model zoo


def find_faces(img):
    """Main faces as [x, y, w, h] fractions of the photo, largest first. [] when there are none; None when OpenCV is missing."""
    if find_faces_missing(): return None
    import cv2
    import numpy as np
    from PIL import Image
    im = Image.open(img).convert("RGB"); im.thumbnail((800, 800)); W, H = im.size
    bgr = np.ascontiguousarray(np.asarray(im)[..., ::-1])
    det = cv2.FaceDetectorYN.create(str(MODEL), "", (W, H), 0.7, 0.3, 50)
    for gamma in (1, 0.5):  # faces in the dark show up once brightened
        _, found = det.detect((255 * (bgr / 255.0) ** gamma).astype("uint8"))
        if found is not None: break
    else: return []
    faces = sorted(([float(v) for v in (f[0] / W, f[1] / H, f[2] / W, f[3] / H)] for f in found), key=lambda f: -f[2] * f[3])
    return [f for f in faces if f[2] * f[3] > max(0.0015, 0.25 * faces[0][2] * faces[0][3])][:4]


def skin(img, faces):
    """Lightness, chroma and hue of each face, without hair, eyes and shine."""
    import numpy as np
    lab = oklab(img)[1] * 100; H, W = lab.shape[:2]; Y, X = np.mgrid[:H, :W]; out = []
    for x, y, w, h in faces:
        px = lab[((X / W - x - w / 2) / (w * .36)) ** 2 + ((Y / H - y - h * .52) / (h * .36)) ** 2 < 1]
        lo, hi = np.percentile(px[:, 0], [30, 90]); mid = px[(px[:, 0] >= lo) & (px[:, 0] <= hi)]
        L, a, b = (float(v) for v in np.median(mid, axis=0))
        out.append({"L": L, "p90": float(hi), "C": float(np.hypot(a, b)), "h": float(np.degrees(np.arctan2(b, a)) % 360)})
    return out


SKIN_SAT = 0.165  # chroma / lightness. Naturally lit skin, pale to deep, measures 0.06 to 0.17 at hue 36 to 66; orange rooms 0.2 and up
FACE_MAX = 74     # lifting a dark room must not push a lit face past this


def face_goal(f, light):
    """How bright a face should get, given the change `light` the whole photo gets.
    Well-lit deep skin measures as dark as underlit pale skin, so this stays small, and smaller still for a face with shape to its light."""
    L = f["L"] + light
    if L >= 46: return None
    return L + min(8, (46 - L) * 0.5) * (0.5 if f["p90"] > f["L"] * 1.25 else 1)


def people_goals(faces, before, target):
    """What to correct for the people in a photo, or None."""
    if not faces: return None
    lifts = [face_goal(f, target - before["lit"]) for f in faces]
    up = [i for i, g in enumerate(lifts) if g is not None and g - faces[i]["L"] > 1.5]
    f = faces[0]; warm = 5 < f["h"] < 95; sat = f["C"] / f["L"]
    return {"up": up, "L": sum(lifts[i] for i in up) / len(up) if up else None,
            "sat": SKIN_SAT + max(0, sat - SKIN_SAT) * 0.35 if warm else None,  # keep some of the evening's warmth
            "cooling": min(1, max(0, (f["h"] - 20) / 20)),  # cooling helps orange skin but turns pink skin magenta
            "sat_min": min(sat, SKIN_SAT) * 0.8, "max": max(FACE_MAX, f["L"]) + 4, "coloured_light": not warm and f["C"] > 4}


def people_step(s, m, goals, bw=False):
    """Move the skin and face corrections in s towards the goals. Returns (new values, how far off)."""
    new, off, faces = {}, 0, m["faces"]
    if goals["sat"] and not bw:
        sat, cool, mix = faces[0]["C"] / faces[0]["L"], s.get("skin.cool", 0), s.get("skin.sat", 0)
        over = 100 * (sat - goals["sat"] if sat > goals["sat"] else min(0, sat - goals["sat_min"]))
        if over > 1: new = {"skin.cool": round(min(goals["cooling"], cool + over * 0.07 * goals["cooling"]), 2), "skin.sat": round(max(-30, mix - over * 2))}
        elif over < -1: new = {"skin.cool": round(max(0, cool + over * 0.07), 2), "skin.sat": round(min(30, mix - over * 6))}  # a look drained the skin
        if any(new[k] != s.get(k, 0) for k in new): off += abs(over)
    if goals["up"]:
        short = goals["L"] - sum(faces[i]["L"] for i in goals["up"]) / len(goals["up"])
        ev = round(min(0.7, max(0, s.get("face.exposure", 0) + short / 12)), 2)
        if abs(short) > 1.5 and ev != s.get("face.exposure", 0): new["face.exposure"] = ev; off += abs(short)
    return new, off


def apply_people(r, s, faces, goals, wb, inside=False):
    """Turn the skin.* and face.* values in s into recipe settings, white balance and a face mask."""
    r = r | {"settings": r["settings"] | {k: v for k, v in s.items() if v and not k.startswith(("skin.", "face."))}}
    if s.get("skin.sat") and not r.get("bw"):
        for band, part in (("orange", 1), ("red", 0.7)):
            k = f"mixer.{band}.sat"; r["settings"][k] = max(-60, round(r["settings"].get(k, 0) + s["skin.sat"] * part))
    if s.get("skin.cool"):
        r["wb"] = {"kelvin": round(wb["temp"] * (1 - 0.2 * s["skin.cool"])), "tint": wb["tint"]} if wb else {"warmth": round(-15 * s["skin.cool"], 1)}
    if s.get("face.exposure"):
        shapes = [{"type": "radial", "center": [round(x + w / 2, 4), round(y + h * .48, 4)], "radius": [round(w * .9, 4), round(h * .8, 4)], "feather": 80}
                  for x, y, w, h in (faces[i] for i in goals["up"])]
        if inside: shapes.append({"type": "subject", "op": "intersect"})  # no glow on the wall behind
        r["masks"] = r.get("masks", []) + [{"name": "Faces", "shapes": shapes, "adjust": {"exposure": s["face.exposure"]}}]
    return r


def fit(shoot, before, start, target, rounds=4, goals=None, bw=False):
    """Adjust exposure, highlights and the people in the photo until the render hits its goals without breaking. shoot(settings) -> measurements."""
    s, best = dict(start), None
    most = 1.0 if before["L"]["p99"] > 70 else 2.0  # bright parts already: a dark subject (black dog, night), not an underexposed photo
    for _ in range(rounds):
        m = shoot(s)
        miss = target - m["lit"]
        hot = bool(goals) and m["faces"][0]["L"] > goals["max"]
        blown = m["channel_clip%"] > before["channel_clip%"] + 2 or m["white_clip%"] > before["white_clip%"] + 0.5 or hot
        grey = before["L"]["p99"] > 85 and m["L"]["p99"] < before["L"]["p99"] - 8
        people, off = people_step(s, m, goals, bw) if goals else ({}, 0)
        score = abs(miss) + off + (15 if blown else 0) + (15 if grey else 0)
        if best is None or score < best[0]: best = (score, dict(s), m)
        if abs(miss) < 1.5 and not off and not blown and not grey: break
        ev, hl = s.get("light.exposure", 0), s.get("light.highlights", 0)
        if grey: hl = min(0, hl + 10)
        elif blown and not (hot and miss < 0): hl = max(min(-40, start.get("light.highlights", 0)), hl - 12)  # a hot face in a too bright photo only needs less exposure
        if not (blown and miss > 0 and (hl <= -40 or hot)):
            if abs(miss) >= 1.5: ev += max(-0.8, min(0.8, miss / 12))  # about 12 L per stop
        else: ev -= 0.2
        s |= {"light.exposure": round(max(-1.5, min(most, ev)), 2), "light.highlights": round(hl)} | people
    return best[1], best[2]


def covers(a, box):
    """Whether a selection holds most of a face."""
    n = a.shape[0]; x, y, w_, h = box; p = a[int(max(0, y + h * .2) * n):int(min(1, y + h * .8) * n) + 1, int(max(0, x + w_ * .2) * n):int(min(1, x + w_ * .8) * n) + 1]
    return p.size > 0 and float((p > 0.5).mean()) > 0.7


@held
def auto_photo(photo, out, count, size, looks_dir, taste=None, without=(), only=None):
    """The looks are found by trying many on this photo (tailor.py). without: names of looks to pass over. only: use this look, as returned under "style".
    taste: what taste.study made of the person's presets. Its new presets are then the starting looks, and it sets how bright."""
    import balance, tailor
    stem = Path(photo).stem; work = out / "renders" / slug(Path(photo).name); work.mkdir(parents=True, exist_ok=True)
    base = baseline(photo, work, size); before, aspect = measure(base), aspect_of(base); lit = lit_pixels(base)
    target = target_lit(before); cut = masks.find(base)
    boxes = find_faces(base) or []; faces = skin(base, boxes)
    if faces and target > before["lit"]: target = min(target, before["lit"] + max(0, FACE_MAX - faces[0]["L"]))
    white = masks.studio(oklab(base)[1][..., 0] * 100, cut)
    if white and target < before["lit"] and not (faces and faces[0]["L"] > 90): target = before["lit"]  # a white wall is meant to be white
    if taste and not white: target += max(-4, min(4, 0.5 * taste["bright"])) if not faces or taste["bright"] < 0 else max(0, min(4, 0.5 * taste["bright"], FACE_MAX - faces[0]["L"] - max(0, target - before["lit"])))
    wb = lc_run(photo, ("develop.wb", {"mode": "asShot"}))["develop.wb"] if boxes and Path(photo).suffix.lower() in RAW_EXT else None

    def shooter(recipe, img, extra=()):
        def shoot(s):
            r = masks.fill(apply_people(recipe | ({"masks": list(extra)} if extra else {}), s, boxes, goals, wb, inside), cut)
            render_recipe(photo, img, r, work, aspect, size); shoot.recipe = r
            return measure(img, lit) | {"faces": skin(img, boxes)}
        return shoot

    # 1. the basics, 2. the people, 3. light on subject and sky, 4. the looks
    now = balance.tones(base, lit); clear = balance.haze(now, before)
    plain = {"name": f"{stem} Correction", "kind": "photo", "settings": {"effects.dehaze": clear} if clear else {}}
    aim = balance.healthy(now, before, target, white)
    if faces: aim[0] = min(aim[0], max(target, before["lit"] + FACE_MAX - faces[0]["L"]))
    if clear: render_recipe(photo, work / "clear.jpg", plain, work, aspect, size); now = balance.tones(work / "clear.jpg", lit)
    eff = balance.effects(photo, plain, work, aspect, size, lit, {False: now})[False]
    def basics(moved, n):
        r = plain | {"settings": balance.with_basics(plain["settings"], moved)}; img = work / f"basics{n}.jpg"
        render_recipe(photo, img, r, work, aspect, size); return img, r
    img, corr = balance.approach(basics, aim, eff, lit, (), before["channel_clip%"], 1.0 if before["L"]["p99"] > 85 else 2.0, how=balance.ALONE)[1:3]
    corr = {k: v for k, v in corr["settings"].items() if k != "effects.dehaze"}
    target = measure(img, lit)["lit"]  # what the basics reached is what the rest has to keep
    goals = people_goals(faces, before, target); inside = "subject" in cut and bool(goals) and all(covers(cut["subject"], boxes[i]) for i in goals["up"])
    if goals:
        img = work / "correction.jpg"; shoot = shooter(plain, img); corr, _ = fit(shoot, before, corr, target, 4, goals); shoot(corr)
    lab = oklab(img)[1] * 100; near = skin(img, boxes)[0]["L"] if boxes and "subject" in cut and covers(cut["subject"], boxes[0]) else None
    extra = masks.light(lab[..., 0], (lab[..., 1] ** 2 + lab[..., 2] ** 2) ** 0.5, cut, near, white)
    done = []; corrected = img
    def dressed(look):
        """A look on top of this photo's correction -> (recipe, sliders to start from)."""
        rec = {"name": f"{stem} {look['name']}", "kind": "photo", "group": f"Auto {look['name']}", "intent": look["intent"], "settings": dict(look["settings"])}
        if clear: rec["settings"]["effects.dehaze"] = min(60, rec["settings"].get("effects.dehaze", 0) + clear)
        if look.get("bw"): rec["bw"] = True
        own = {k: rec["settings"].pop(k) for k in balance.BASICS if k in rec["settings"]}  # a look's own basics go on top of the correction
        return rec, corr | {k: round(max(FIELDS[k][1], min(FIELDS[k][2], corr.get(k, 0) + v)), 2 if k == "light.exposure" else None) for k, v in own.items()}
    def draw(look, name):
        rec, start = dressed(look); f = work / name
        render_recipe(photo, f, masks.fill(apply_people(rec | ({"masks": list(extra)} if extra else {}), start, boxes, goals, wb, inside), cut), work, aspect, tailor.SMALL); return f
    if only: order = [only]
    else:
        looks = [x | {"intent": x["text"]} for x in (taste or {"new": []})["new"]] or [load_recipe(looks_dir / f"{i}.json") for i in pick_looks(before, 6)]
        order = [x for x in tailor.fit_looks(photo, looks, corrected, draw, cut, boxes, len(without) + count + 2) if x["name"] not in without]
    for f in work.glob("try*"): f.unlink()
    for n, look in enumerate(order):
        if len(done) == count: break
        img = work / f"{slug(look['name'])}.jpg"; rec, start = dressed(look)
        shoot = shooter(rec, img, extra)
        s, _ = fit(shoot, before, start, target, 4 if goals else 3, goals, bool(rec.get("bw")))
        m = shoot(s); w = [x for x in warnings(before, m, rec.get("bw")) if not x.startswith(("midtones", "dull", "flat"))]
        if w and len(done) + len(order) - n > count:  # others left to take its place
            print(f"  {stem}: skipped {look['name']} ({'; '.join(w)})"); continue
        r = shoot.recipe; preset = save_preset(photo, r, out / "presets", aspect)
        (out / "recipes" / f"{slug(rec['name'])}.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
        done.append({"look": look["name"], "style": {k: look[k] for k in ("name", "intent", "settings", "bw") if k in look}, "preset": str(preset), "render": str(img), "exposure": s.get("light.exposure", 0), "lit": m["lit"], "warnings": w, "light": [x["name"] for x in r.get("masks", [])],
                     "basics": {k: s[k] for k in balance.BASICS if s.get(k)}}
                    | ({"face": {k: round(v, 1) for k, v in m["faces"][0].items()}, "people": {k: v for k, v in s.items() if v and k.startswith(("skin.", "face."))}} if faces else {}))
    return {"photo": str(photo), "lit_before": before["lit"], "target": round(target, 1), "original": str(base), "corrected": str(corrected), "found": sorted(cut), "variants": done} | (
        {"faces": len(faces), "face_before": {k: round(v, 1) for k, v in faces[0].items()}, "coloured_light": goals["coloured_light"]} if faces else {})


def find_faces_missing():
    try: import cv2  # a plain import waits for another thread that is loading it; find_spec fails halfway through
    except ImportError: return True
    return False


def find_photos(paths):
    found = []
    for p in map(Path, paths):
        if p.is_dir(): found += sorted(f for f in p.iterdir() if f.suffix.lower() in RAW_EXT | {".jpg", ".jpeg", ".tif", ".tiff", ".heic"})
        else: found.append(p)
    raws = {(f.parent, f.stem.lower()) for f in found if f.suffix.lower() in RAW_EXT}  # raw + JPEG pairs: the raw
    return [f for f in found if f.suffix.lower() in RAW_EXT or (f.parent, f.stem.lower()) not in raws]


def cmd_auto(a):
    looks_dir = next((d for d in LOOKS if d.is_dir()), None)
    if not looks_dir: raise RecipeError("looks folder not found next to wizard.py")
    photos = find_photos(a.photos)
    if not photos: raise RecipeError("no photos found")
    if a.taste: import taste; mine = taste.check(json.loads(Path(a.taste).read_text(encoding="utf-8")).get("taste"))
    else: mine = None
    if find_faces_missing(): print("OpenCV not installed: faces and skin won't be corrected (pip install opencv-python-headless)")
    out = Path(a.out); [(out / d).mkdir(parents=True, exist_ok=True) for d in ("presets", "recipes")]
    results, failed = [], []
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        jobs = {ex.submit(auto_photo, p, out, a.variants, a.size, looks_dir, mine): p for p in photos}
        for j in cf.as_completed(jobs):
            try: results.append(j.result()); print(f"done {jobs[j].name}", flush=True)
            except Exception as e:  # whatever goes wrong with one photo, the others carry on
                failed.append({"photo": str(jobs[j]), "error": f"{type(e).__name__}: {e}"[:400]}); print(f"FAILED {jobs[j].name}: {type(e).__name__}: {str(e)[:200]}")
    results.sort(key=lambda r: r["photo"])
    (out / "report.json").write_text(json.dumps({"results": results, "failed": failed}, indent=1), encoding="utf-8")
    for i in range(0, len(results), 12):
        rows = results[i:i + 12]; n = max(len(r["variants"]) for r in rows)
        sheet([[r["original"]] + [v["render"] for v in r["variants"]] for r in rows], ["original"] + [f"variant {k + 1}" for k in range(n)], out / f"sheet-{i // 12 + 1}.jpg",
              [["" ] + [v["look"] for v in r["variants"]] for r in rows])
    for r in results:
        face = lambda f: f"face L {f['L']} chroma {f['C']} hue {f['h']}"
        print(f"{Path(r['photo']).name}: lit {r['lit_before']} -> target {r['target']}" + (f"  {r['faces']} face(s), {face(r['face_before'])}" if "faces" in r else "")
              + ("  coloured light on the face, colour left alone" if r.get("coloured_light") else ""))
        for v in r["variants"]: print(f"  {v['look']:<15} exposure {v['exposure']:+.2f}  lit {v['lit']}  {face(v['face']) + ' ' + str(v['people']) + '  ' if 'face' in v else ''}{'; '.join(v['warnings']) or 'ok'}")
    print(f"{sum(len(r['variants']) for r in results)} presets in {out / 'presets'}, sheets in {out}")
    if failed: sys.exit(f"{len(failed)} photo(s) failed, see report.json")


def cmd_learn(a):
    import styles
    r = styles.learn(a.presets); t = r["taste"]
    if not t: raise RecipeError("no presets with a style there")
    Path(a.out).write_text(json.dumps({"styles": r["styles"], "taste": t}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"from {len(t['from'])} presets ({r['skipped']} in other groups and {r['packs']} from imported series left out): {t['text']}, brightness {t['bright']:+}")
    for x in t["new"]: print(f"  {x['name']:<22} {x['text']}")


# ---------- commands ----------

def slug(s):
    return re.sub(r"[^\w-]+", "-", s.lower()).strip("-") or "preset"


def aspect_of(img):
    from PIL import Image
    with Image.open(img) as im: return im.width / im.height


def write_xmp(r, folder, aspect=1.5):
    xmp, uid = to_xmp(r, aspect)
    p = Path(folder) / f"{slug(r['name'])}.xmp"
    p.write_text(xmp, encoding="utf-8")
    return p, uid


def baseline(photo, folder, size=1400):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{slug(Path(photo).name)}--original.jpg"
    render(photo, out, size=size)
    return out


def cmd_doctor(_):
    p = cli(); print(p); print(subprocess.run([p, "--version"], capture_output=True, text=True).stdout.strip())
    import numpy, PIL; print(f"Pillow {PIL.__version__}, numpy {numpy.__version__}")


def cmd_analyze(a):
    for ph in a.photos:
        out = baseline(ph, a.out)
        info = {"photo": ph, "raw": Path(ph).suffix.lower() in RAW_EXT, "render": str(out), "aspect": round(aspect_of(out), 3)}
        if info["raw"]:
            info["as_shot_wb"] = lc_run(ph, ("develop.wb", {"mode": "asShot"}))["develop.wb"]
        info["lightcraft_auto"] = lc_run(ph, ("develop.auto", {}))["develop.auto"]
        print(json.dumps(info | measure(out), indent=1))


def cmd_build(a):
    aspect = 1.5
    if a.photo:
        with tempfile.TemporaryDirectory() as t: aspect = aspect_of(baseline(a.photo, t, 400))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for f in a.recipes:
        r = load_recipe(f)
        if not a.photo and any(sh.get("type") == "radial" for m in r.get("masks", []) for sh in m["shapes"]):
            raise RecipeError(f"{f}: has a radial mask, so pass --photo (its position depends on the photo's shape)")
        print(write_xmp(r, a.out, aspect)[0])


def cmd_try(a):
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    recipes = [load_recipe(f) for f in a.recipes]
    names = [slug(r["name"]) for r in recipes]
    if len(set(names)) < len(names): raise RecipeError("two recipes share a name")
    with cf.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        bases = list(ex.map(lambda p: baseline(p, out, a.size), a.photos))
        cuts = {b: masks.find(b) for b in bases} if any(sh["type"] in masks.FOUND for r in recipes for m in r.get("masks", []) for sh in m["shapes"]) else dict.fromkeys(bases, {})
        def one(job):
            ph, base, r = job
            stem = slug(Path(ph).name); d = out / stem; d.mkdir(exist_ok=True)
            img = out / f"{stem}--{slug(r['name']) if r else 'auto'}.jpg"
            if r is None: render(ph, img, auto=True, size=a.size)
            else:
                render_recipe(ph, img, masks.fill(r, cuts[base]), d, aspect_of(base), a.size, a.auto)
            return img
        cols = ([None] if a.auto else []) + recipes
        imgs = list(ex.map(one, [(p, b, r) for p, b in zip(a.photos, bases) for r in cols]))
    rows = [[b] + imgs[i * len(cols):(i + 1) * len(cols)] for i, b in enumerate(bases)]
    sh = out / "sheet.jpg"
    sheet(rows, ["original"] + ["auto" if r is None else ("auto + " if a.auto else "") + r["name"] for r in cols], sh)
    print(f"sheet: {sh}")
    for ph, row in zip(a.photos, rows):
        ref = measure(row[1] if a.auto else row[0]); print(f"\n{Path(ph).name}")
        for r, img in zip([{"name": "original"}] + [r or {"name": "auto"} for r in cols], row):
            m = measure(img); w = warnings(ref, m, r.get("bw")) if "kind" in r else []
            print(f"  {r['name']:<22} L p1/50/99 {m['L']['p1']:>5}/{m['L']['p50']:>5}/{m['L']['p99']:>5}  chroma {m['chroma_mean']:>5}  {'; '.join(w) or 'ok' if 'kind' in r else ''}")


def cmd_final(a):
    r = load_recipe(a.recipe); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t: base = baseline(a.photo, t, 1000); aspect = aspect_of(base); r = masks.fill(r, masks.find(base) if r.get("masks") else {})
    img = out / f"{slug(Path(a.photo).stem)}--{slug(r['name'])}.jpg"
    render_recipe(a.photo, img, r, out, aspect, auto=a.auto); print(save_preset(a.photo, r, out, aspect)); print(img)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("doctor"); p.set_defaults(f=cmd_doctor)
    p = sub.add_parser("learn"); p.add_argument("presets", nargs="+"); p.add_argument("-o", "--out", default="my-taste.json"); p.set_defaults(f=cmd_learn)
    p = sub.add_parser("analyze"); p.add_argument("photos", nargs="+"); p.add_argument("-o", "--out", default="work"); p.set_defaults(f=cmd_analyze)
    p = sub.add_parser("build"); p.add_argument("recipes", nargs="+"); p.add_argument("-o", "--out", default="presets"); p.add_argument("--photo"); p.set_defaults(f=cmd_build)
    p = sub.add_parser("try"); p.add_argument("-p", "--photos", nargs="+", required=True); p.add_argument("-r", "--recipes", nargs="+", required=True)
    p.add_argument("-o", "--out", default="work"); p.add_argument("--auto", action="store_true"); p.add_argument("--size", type=int, default=1400)
    p.add_argument("--jobs", type=int, default=3); p.set_defaults(f=cmd_try)
    p = sub.add_parser("auto"); p.add_argument("photos", nargs="+"); p.add_argument("-o", "--out", default="auto"); p.add_argument("--taste", help="file made by learn"); p.add_argument("--variants", type=int, default=4, choices=range(1, 7))
    p.add_argument("--size", type=int, default=1000); p.add_argument("--jobs", type=int, default=3); p.set_defaults(f=cmd_auto)
    p = sub.add_parser("final"); p.add_argument("photo"); p.add_argument("recipe"); p.add_argument("-o", "--out", default="out"); p.add_argument("--auto", action="store_true"); p.set_defaults(f=cmd_final)
    a = ap.parse_args()
    try: a.f(a)
    except (RecipeError, RuntimeError, OSError, json.JSONDecodeError) as e: sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
