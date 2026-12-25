"""Finds the subject and the sky of a photo, and decides how to light them. Runs on this computer.

LightCraft finds them well only with an optional model it doesn't ship, so the selection made here is stored with the edit as
a "Describe" mask that is already filled in. LightCraft shows it anywhere, and can recalculate it where it has its model.
"""
import base64, math, threading, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent / "models"
SIDE = 320
_open, _lock = {}, threading.Lock()


def model(name):
    """The loaded model, or None without onnxruntime: edits then have no subject or sky mask."""
    with _lock:
        if name not in _open:
            try:
                import onnxruntime as ort
                o = ort.SessionOptions(); o.intra_op_num_threads = 2; o.log_severity_level = 3
                _open[name] = ort.InferenceSession(str(HERE / f"{name}.onnx"), o, providers=["CPUExecutionProvider"])
            except Exception as e: print(f"No {name} detection: {type(e).__name__}: {str(e)[:120]}"); _open[name] = None
        return _open[name]


def find(path):
    """{"subject": map, "sky": map}: strength 0..1 on a SIDE x SIDE grid stretched over the photo. Only what was found with confidence."""
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("RGB"); out = {}
    net = model("subject")
    if net:
        x = np.asarray(im.resize((SIDE, SIDE), Image.BILINEAR), np.float32); x = (x / max(1, x.max()) - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
        a = net.run(None, {net.get_inputs()[0].name: np.float32(x.transpose(2, 0, 1)[None])})[0][0, 0]
        if sure(a, 0.03, 0.8): out["subject"] = np.clip(a, 0, 1)
    net = model("scene")
    if net:
        k = 513 / max(im.size); r = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BILINEAR)
        x = np.full((513, 513, 3), 127.5, np.float32); x[:r.height, :r.width] = np.asarray(r, np.float32)
        o = net.run(None, {net.get_inputs()[0].name: x[None] / 127.5 - 1})[0][0]; o = np.exp(o - o.max(-1, keepdims=True)); a = o[..., 3] / o.sum(-1)  # class 3: sky
        a = Image.fromarray(np.float32(a)).resize((513, 513), Image.BILINEAR).crop((0, 0, r.width, r.height)); a = np.asarray(a.resize((SIDE, SIDE), Image.BILINEAR))
        if "subject" in out: a = np.minimum(a, 1 - out["subject"])
        if sure(a, 0.04, 0.95) and a[:SIDE // 10].max() > 0.6: out["sky"] = np.clip(a, 0, 1)
    return out


def sure(a, least, most):
    """A real selection has a sensible size, is firm inside and has a clear edge."""
    on = a > 0.5; size = on.mean()
    return least < size < most and a[on].mean() > 0.85 and ((a > 0.2) & (a < 0.8)).mean() < 0.35 * size


def packed(a):
    """A map as LightCraft stores its own selections: logits in eighths, deflated."""
    import numpy as np
    a = np.clip(a, 0.002, 0.998); c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return {"side": a.shape[0], "data": base64.b64encode(c.compress(np.clip(np.round(np.log(a / (1 - a)) * 8), -127, 127).astype(np.int8).tobytes()) + c.flush()).decode()}


FOUND = ("subject", "background", "sky")


def fill(recipe, cut):
    """Put this photo's selections into a recipe's subject, background and sky shapes. A mask whose target isn't in the photo is left out."""
    if not any(sh.get("type") in FOUND for m in recipe.get("masks", []) for sh in m["shapes"]): return recipe
    out = []
    for m in recipe["masks"]:
        shapes = []
        for sh in m["shapes"]:
            if sh["type"] in FOUND and "seg" not in sh:
                a = cut.get(sh["type"]) if sh["type"] != "background" else 1 - cut["subject"] if "subject" in cut else None
                if a is None:
                    if sh.get("op", "add") == "add": continue
                    if sh["op"] == "intersect": shapes = []; break
                    continue
                if sh.get("except") in cut: a = a.clip(max=1 - cut[sh["except"]])
                sh = sh | {"seg": packed(a)}
            shapes.append(sh)
        if any(s.get("op", "add") == "add" for s in shapes): out.append(m | {"shapes": shapes})
    r = {k: v for k, v in recipe.items() if k != "masks"}
    return r | {"masks": out} if out else r


def found(recipe): return any("seg" in sh for m in recipe.get("masks", []) for sh in m["shapes"])


def stops(v):
    """Brightness as presets store it, on LightCraft's own scale: -8 to +4 stops."""
    return min(1.0, max(0.0, (math.log2(max(v, 1e-4) ** 2.2) + 8) / 12))


def for_lightcraft(recipe, aspect):
    """The recipe's masks in LightCraft's own form: a preset file can't hold a finished selection."""
    long_ = max(aspect, 1.0); out = []
    for i, m in enumerate(recipe.get("masks", []), 1):
        parts = []
        for sh in m["shapes"]:
            k = sh["type"]
            if "seg" in sh: s = {"kind": "prompt", "text": k, "seg": sh["seg"]}
            elif k == "radial": s = {"kind": "radial", "center": dict(zip("xy", sh["center"])), "rx": sh["radius"][0] * aspect / long_, "ry": sh["radius"][1] / long_, "angle": sh.get("angle", 0), "feather": sh.get("feather", 50), "invert": False}
            elif k == "linear": s = {"kind": "linear", "start": dict(zip("xy", sh["from"])), "end": dict(zip("xy", sh["to"]))}
            elif k == "luminance":
                a, b, c, d = map(stops, sh["range"]); top = sh["range"][2] >= 1
                s = {"kind": "luminanceRange", "lo": b, "hi": 1.0 if top else c, "lo_feather": b - a, "hi_feather": 0.0 if top else d - c}
            else: raise ValueError(f"{k} mask without a selection")
            parts.append({"op": sh.get("op", "add"), "invert": bool(sh.get("invert")), "shape": s})
        out.append({"id": i, "name": m.get("name", f"Mask {i}"), "on_photo": True, "components": parts, "adjust": m["adjust"]})
    return out


# ---------- lighting ----------

def studio(L, cut):
    """Whether the subject stands in front of a white background."""
    import numpy as np
    from PIL import Image
    if "subject" not in cut: return False
    rest = np.asarray(Image.fromarray(np.float32(cut["subject"])).resize(L.shape[::-1], Image.BILINEAR)) < 0.3
    return rest.sum() > 200 and float(np.median(L[rest])) > 86


def light(L, C, cut, face=None, white=False):
    """Masks that solve something visible in this photo, given its lightness and colourfulness (0..100) after the basic corrections.
    face: lightness of the main face. Faces in shadow have their own correction, so a person isn't lifted here."""
    import numpy as np
    from PIL import Image
    big = {k: np.asarray(Image.fromarray(np.float32(a)).resize(L.shape[::-1], Image.BILINEAR)) for k, a in cut.items()}
    out, sky = [], big.get("sky"); clamp = lambda v, lo, hi: round(float(min(hi, max(lo, v))), 2)
    if sky is not None and (sky > 0.6).sum() > 200:
        px = L[sky > 0.6]; mid = float(np.median(px)); empty = float(np.percentile(px, 15)) > 96  # blown out: darkening only makes it grey
        if mid > 78 and not empty:
            grey = float(np.median(C[sky > 0.6])) < 2
            out.append({"name": "Sky", "shapes": [{"type": "sky"}], "adjust": {"exposure": -clamp((mid - 72) / 30, 0.15, 0.6) * (0.5 if grey else 1), "highlights": -20, "dehaze": 6}})
    sub = big.get("subject")
    if sub is not None and (sub > 0.7).sum() > 200:
        rest = sub < 0.3 if not out else (sub < 0.3) & (sky < 0.4)
        s = float(np.median(L[sub > 0.7])) if face is None else face; b = float(np.median(L[rest])) if rest.sum() > 200 else None
        if b is not None:
            silhouette = face is None and s < 22 and b > 55
            if face is None and not silhouette and s < 45 and b - s > 8:
                out.append({"name": "Subject", "shapes": [{"type": "subject"}], "adjust": {"exposure": clamp((b - s) / 45, 0.15, 0.6), "shadows": 10}})
            if 25 < b < 88 and b > s - 12 and not silhouette and not white:  # as bright as the subject or brighter: it competes. A white studio wall stays white
                out.append({"name": "Background", "shapes": [{"type": "background"} | ({"except": "sky"} if any(m["name"] == "Sky" for m in out) else {})], "adjust": {"exposure": -clamp((b - s + 12) / 70, 0.1, 0.4), "saturation": -6}})
    return out
