"""A person's taste, from their own presets: new presets that look like theirs without being copies, and how bright they like it.

New presets start from what their presets have in common, or from a mix of two of them, and take one step in some direction:
warmer, more faded and so on. All are rendered on the colour chart. What repeats an existing preset, drifts too far from the
rest, breaks the tones or discolours skin is dropped.
"""
import itertools, re
import xml.etree.ElementTree as ET
from pathlib import Path

import styles as st
import wizard as w

NEAR, APART = 1.4, 1.6  # chart distance under which two presets are the same style, and what new ones must keep between them
CRS, RDF = "{http://ns.adobe.com/camera-raw-settings/1.0/}", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
PARTS = {"tone": ("light.", "curve."), "colour": ("color.", "mixer.", "bw.", "calibration."), "mood": ("grading.",), "finish": ("effects.", "vignette.", "grain.", "detail.")}


# ---------- which presets are theirs ----------

def group_of(f):
    """The preset group Lightroom shows a file in. No group means User Presets."""
    if f.suffix.lower() == ".lrtemplate": return f.parent.name
    if f.suffix.lower() != ".xmp": return ""
    try: d = ET.parse(f).getroot().find(f"{RDF}RDF/{RDF}Description")
    except (ET.ParseError, OSError): return ""
    return "" if d is None else (d.findtext(f"{CRS}Group/{RDF}Alt/{RDF}li") or d.get(CRS + "Group") or "").strip()


def own_files(folder):
    """(the person's own presets, presets of other groups, imported series in the User Presets group).
    Packs often come without a group. They give themselves away as a numbered series written in one go."""
    files = sorted(f for f in Path(folder).rglob("*") if f.is_file() and f.suffix.lower() in st.PRESET_EXT)
    mine = [f for f in files if group_of(f).lower() in ("", "user presets")]; series = {}
    for f in mine:
        m = re.fullmatch(r"(.*?)[\s_#-]*\d+", f.stem)
        if m: series.setdefault(m[1].lower(), []).append(f)
    packs = [f for fs in series.values() if len(fs) >= 4 and max(x.stat().st_mtime for x in fs) - min(x.stat().st_mtime for x in fs) < 120 for f in fs]
    if len(packs) == len(mine): packs = []  # a copied folder has one date for everything: then dates say nothing
    return [f for f in mine if f not in packs], len(files) - len(mine), len(packs)


# ---------- new presets ----------

def push(s, add):
    """Settings with something added: sliders add up, curves are moved, a colour tint is mixed in."""
    import numpy as np
    out = dict(s)
    for k, v in add.items():
        if k in w.CURVES:
            y = np.interp(st.SAMPLES, *zip(*s.get(k, st.IDENTITY))) + np.interp(st.SAMPLES, *zip(*v))
            out[k] = [[x, round(float(q))] for x, q in zip(st.SAMPLES, np.maximum.accumulate(np.clip(y, 0, 255)))]
        elif k.endswith(".hue") and k.startswith("grading."):
            z = k[:-4]; a = s.get(z + ".sat", 0) * np.exp(1j * np.radians(s.get(k, 0))) + add[z + ".sat"] * np.exp(1j * np.radians(v))
            out[k] = round(float(np.degrees(np.angle(a)) % 360)); out[z + ".sat"] = round(float(min(100, abs(a))))
        elif not (k.startswith("grading.") and k.endswith(".sat")):
            lo, hi = w.FIELDS[k][1:]; out[k] = round(float(min(hi, max(lo, s.get(k, 0) + v))), 1)
    return out


tint = lambda zone, hue, sat: {f"grading.{zone}.hue": hue, f"grading.{zone}.sat": sat}
STEPS = {  # each moves the colour chart about as far, enough to be a new preset
    "": {},
    "warmer": tint("highlights", 42, 20) | tint("midtones", 34, 12),
    "cooler": tint("shadows", 222, 22) | tint("midtones", 215, 12) | {"color.vibrance": -8},
    "faded": {"curve.master": [[0, 16], [64, 6], [160, 0], [255, -7]], "color.vibrance": -6},
    "deeper": {"curve.master": [[0, 0], [64, -10], [128, -4], [255, 0]], "light.contrast": 5},
    "muted": {"color.saturation": -13, "color.vibrance": -22},
    "richer": {"color.vibrance": 28, "color.saturation": 9},
    "split": tint("shadows", 198, 24) | tint("highlights", 38, 20),
    "dusk": tint("shadows", 275, 22) | tint("highlights", 28, 18),
}
BW_STEPS = {k: STEPS[k] for k in ("", "faded", "deeper")} | {"warmer": tint("shadows", 35, 8) | tint("midtones", 38, 6), "cooler": tint("shadows", 220, 8) | tint("midtones", 215, 5)}


def mix(a, b, parts):
    """Preset a with some parts taken from b."""
    take = tuple(p for n in parts for p in PARTS[n])
    return {k: v for k, v in a.items() if not k.startswith(take)} | {k: v for k, v in b.items() if k.startswith(take)}


def candidates(members, bw, most=120):
    """[(name of the step, settings)], starting with the ones closest to what the presets share."""
    middle = st.average(members); starts = [middle]
    pairs = sorted(itertools.permutations(range(len(members)), 2), key=lambda p: (p[0] + p[1]) % 7)[:6]
    for n, (i, j) in enumerate(pairs): starts.append(mix(members[i], members[j], (("mood",), ("colour",), ("tone",), ("mood", "finish"))[n % 4]))
    steps = [(name, stronger(add, k)) for k in (1, 1.5) for name, add in (BW_STEPS if bw else STEPS).items() if add or k == 1]
    return [(name, push(s, add)) for s in starts for name, add in steps][:most]


def stronger(add, k): return {c: [[x, y * k] for x, y in v] if c in w.CURVES else v if c.endswith(".hue") else v * k for c, v in add.items()}


def sound(p, plain, bw):
    """Greys still get brighter in order, and skin still looks like skin."""
    import numpy as np
    if (np.diff(p[:12, 0]) < -0.3).any() or p[11, 0] - p[0, 0] < 45: return False
    if bw: return True
    a, b = p[12:18, 1] + 1j * p[12:18, 2], plain[12:18, 1] + 1j * plain[12:18, 2]
    return bool((abs(np.degrees(np.angle(a / b))) < 28).all() and (abs(a) > 0.35 * abs(b)).all() and (abs(a) < 1.7 * abs(b)).all())


def choose(prints, own, middle, count, steps):
    """Indexes of the new presets to keep: none a copy, none far from the person's own, all different from each other."""
    import numpy as np
    spread = float(np.mean([st.distance(o, middle) for o in own])); far = max(4.5, 2 * spread); ok = {}
    for i, p in enumerate(prints):
        t = st.distance(p, middle)
        if t <= far and min(st.distance(p, o) for o in own) >= NEAR: ok[i] = t
    kept = []
    while ok and len(kept) < count:
        gap = {i: min((st.distance(prints[i], prints[k]) for k in kept), default=0) for i in ok}
        if kept: ok = {i: t for i, t in ok.items() if gap[i] >= APART}
        if not ok: break
        i = min(ok, key=lambda i: ok[i] - 1.2 * min(gap[i], 4) + 3 * [steps[k] for k in kept].count(steps[i])); kept.append(i); ok.pop(i)
    return kept


def study(presets, plain, chart, folder, count=6):
    """The taste behind some presets, as read by styles.read_presets. None when they hold no style."""
    import numpy as np
    if not presets: return None
    new = []; colour = [p for p in presets if not p["bw"]]; bws = [p for p in presets if p["bw"]]
    main = colour if len(colour) >= len(bws) else bws
    with w.opened(chart):
        def shoot(name, s, bw):
            out = Path(folder) / name; r = {"name": name, "kind": "photo", "settings": s} | ({"bw": True} if bw else {}); w.render_recipe(chart, out.with_suffix(".png"), r, folder, 1.5)
            return st.fingerprint(out.with_suffix(".png")), st.swatches(out.with_suffix(".png"))
        for ps, bw, n in ((colour, False, count - (1 if bws and colour else 0) if colour else 0), (bws, True, 1 if colour else count)):
            if not ps or not n: continue
            members = [{k: v for k, v in p["settings"].items() if k != "light.exposure"} for p in ps]; own = [p["print"] for p in ps]; middle = np.mean(own, axis=0)
            tried = [(step, s, *shoot(f"new{int(bw)}-{i}", s, bw)) for i, (step, s) in enumerate(candidates(members, bw))]
            tried = [t for t in tried if sound(t[2], plain, bw)]
            for i in choose([t[2] for t in tried], own, middle, n, [t[0] for t in tried]):
                step, s, q, sw = tried[i]; name = "My black and white" if bw and colour else f"Mine, {step or 'a new mix'}"; names = [x["name"] for x in new]
                if name in names: name = next(f"{name} {k}" for k in range(2, 99) if f"{name} {k}" not in names)
                new.append({"name": name, "text": st.describe(q, plain, bw), "bw": bw, "settings": s, "swatches": sw})
    middle = np.mean([p["print"] for p in main], axis=0)
    return {"from": [p["name"] for p in presets], "text": st.describe(middle, plain, main is bws), "bright": round(float((middle[4:9, 0] - plain[4:9, 0]).mean()), 1), "new": new}


def check(t):
    """A taste from a file someone saved."""
    try:
        new = st.check([x | {"from": []} for x in t["new"]]); names = [str(n) for n in t["from"]]
        return {"from": names, "text": str(t["text"]), "bright": max(-20.0, min(20.0, float(t["bright"]))), "new": [{k: v for k, v in x.items() if k != "from"} for x in new]}
    except (TypeError, KeyError, ValueError): raise w.RecipeError("not a styles file") from None
