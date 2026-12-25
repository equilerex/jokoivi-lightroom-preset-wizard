"""Your own styles: learn them from a folder of presets, and put one on a whole set of photos.

Learning runs on this computer. LightCraft reads every preset and renders it on a colour chart; presets that do nearly the
same thing to the chart are one style. A style keeps the usual contrast, shadows and so on, but no exposure or white balance.

A set gets one style, then small per-photo changes to exposure, highlights, shadows, whites, blacks and vibrance, so the
photos match a reference: the photo already edited by hand, or else the most typical photo of the set.
"""
import concurrent.futures as cf, json, re, tempfile
from pathlib import Path

import masks
import wizard as w
from balance import BASICS, approach, effects, tones, with_basics

PRESET_EXT = {".xmp", ".lrtemplate", ".lcpreset", ".zip"}
SAMPLES = [0, 8, 16, 32, 48, 64, 96, 128, 160, 192, 224, 240, 255]
IDENTITY = [[0, 0], [255, 255]]


# ---------- reading ----------

def settings_of(controls, develop):
    """LightCraft's own values -> (recipe settings, bw, what a recipe can't carry)."""
    s = {}
    for c in controls:
        if c["id"] in w.FIELDS and abs(c["value"] - c["default"]) > 1e-3: s[c["id"]] = round(c["value"], 3)
    for z in ("shadows", "midtones", "highlights", "global"):  # a hue without saturation does nothing
        if not s.get(f"grading.{z}.sat"): s.pop(f"grading.{z}.hue", None)
        else: s.setdefault(f"grading.{z}.hue", 0)
    for name, _ in w.CURVES.items():
        pts = sorted({round(p["x"] * 255): round(p["y"] * 255) for p in develop["curve"].get(name.split(".")[1]) or []}.items())
        if len(pts) > 1 and pts != [(0, 0), (255, 255)]: s[name] = [list(p) for p in pts]
    bw = str(develop.get("treatment", "color")).lower() not in ("color", "colour")
    s = {k: v for k, v in s.items() if not k.startswith("mixer." if bw else "bw.")}
    return s, bw, ["masks"] if develop.get("masks") else []


def chart(path):
    """Greys, skin tones and hues at two strengths. Flat patches, so sharpening and grain don't count."""
    from PIL import Image, ImageDraw
    import colorsys
    cols = [(v, v, v) for v in (6, 18, 34, 54, 78, 104, 130, 156, 182, 206, 230, 249)]
    cols += [(92, 58, 44), (141, 92, 70), (188, 132, 104), (222, 172, 146), (240, 205, 184), (120, 74, 40)]
    cols += [tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h / 12, sat, val)) for sat, val in ((.75, .7), (.35, .8), (.6, .35)) for h in range(12)]
    im = Image.new("RGB", (9 * 60, 6 * 60)); d = ImageDraw.Draw(im)
    for i, c in enumerate(cols): d.rectangle([i % 9 * 60, i // 9 * 60, i % 9 * 60 + 59, i // 9 * 60 + 59], fill=c)
    im.save(path, quality=98, subsampling=0); return path


def fingerprint(img):
    """Oklab (x100) of every chart patch."""
    import numpy as np
    lab = w.oklab(img)[1] * 100
    return np.array([np.median(lab[y * 60 + 15:y * 60 + 45, x * 60 + 15:x * 60 + 45].reshape(-1, 3), axis=0) for y in range(6) for x in range(9)])


def distance(a, b):
    """How different two presets look: greys and skin count double."""
    import numpy as np
    wt = np.array([2.0] * 18 + [1.0] * 36)
    return float((np.linalg.norm(a - b, axis=1) * wt).sum() / wt.sum())


STYLE_ONLY = [("develop.set", {"values": {"light.exposure": 0}}), ("develop.wb", {"mode": "asShot"}), ("develop.merge", {"settings": {"masks": []}})]


def read_presets(paths, tmp, progress=lambda done, total: None):
    """[{name, settings, bw, lost, print}] of every develop preset found, and how many files held none."""
    files = []
    for p in map(Path, paths): files += sorted(f for f in p.rglob("*") if f.suffix.lower() in PRESET_EXT and f.is_file()) if p.is_dir() else [p]
    if not files: raise w.RecipeError("No presets found there.")
    ch = Path(tmp) / "chart.jpg"; done = 0; ch.exists() or chart(ch); out = []; other = 0
    def batch(k):
        fs = [str(f.resolve()) for f in files[k:k + 12]]
        rep = w.lc_run(ch, ("preset.import", {"paths": fs, "dryRun": True}))["preset.import"]
        if not rep["imported"]: return [], len(rep.get("failed", []))
        cmds = [("preset.import", {"paths": fs})]
        for i, p in enumerate(rep["imported"]):
            cmds += [("develop.reset", {}), ("preset.apply", {"id": p["id"]}), ("develop.controls", {}), ("develop.get", {}), *STYLE_ONLY,
                     ("app.export", {"path": str(Path(tmp) / f"{k}-{i}.png"), "longEdge": 0})]
        rows = [r for r in w.lc_rows(ch, *cmds) if r[0] in ("develop.controls", "develop.get")]
        got = []
        for i, p in enumerate(rep["imported"]):
            s, bw, lost = settings_of(rows[2 * i][1], rows[2 * i + 1][1])
            if p.get("profile"): lost = lost + ["profile"]
            got.append({"name": p["name"], "file": p["file"], "settings": s, "bw": bw, "lost": lost, "print": fingerprint(Path(tmp) / f"{k}-{i}.png")})
        return got, len(rep.get("failed", []))
    with w.opened(ch):  # starting LightCraft takes seconds, a render of the chart a tenth of one
        for got, bad in map(batch, range(0, len(files), 12)):
            out += got; other += bad; done = min(len(files), done + 12); progress(done, len(files))
    return out, other


# ---------- learning ----------

def average(members):
    """One settings dict from several: sliders by mean, hues around the circle, curves point by point."""
    import numpy as np
    n = len(members); keys = sorted({k for m in members for k in m}); out = {}
    neutral = {"grading.blending": 50, "vignette.midpoint": 50, "vignette.feather": 50, "grain.size": 25, "grain.roughness": 50, "detail.sharpenRadius": 1, "detail.sharpenDetail": 25}
    for k in keys:
        if k in w.CURVES:
            ys = np.mean([np.interp(SAMPLES, *zip(*m.get(k, IDENTITY))) for m in members], axis=0)
            out[k] = [[x, round(float(y))] for x, y in zip(SAMPLES, ys)]
        elif k.startswith("grading.") and k.endswith((".hue", ".sat")):
            z = k.rsplit(".", 1)[0]
            v = sum(m.get(z + ".sat", 0) * np.exp(1j * np.radians(m.get(z + ".hue", 0))) for m in members) / n
            if abs(v) >= 0.5: out[z + ".sat"] = round(float(abs(v))); out[z + ".hue"] = round(float(np.degrees(np.angle(v)) % 360))
        else:
            v = sum(m.get(k, neutral.get(k, 0)) for m in members) / n
            if abs(v - neutral.get(k, 0)) >= (0.05 if k == "detail.sharpenRadius" else 0.5): out[k] = round(v, 1)
    return out


def groups(prints, bws, limit=8):
    """Indexes of presets that look alike, biggest group first. Average linkage; colour and black and white never mix."""
    import numpy as np
    n = len(prints); d = np.array([[distance(a, b) if x == y else 1e9 for b, y in zip(prints, bws)] for a, x in zip(prints, bws)])
    g = [[i] for i in range(n)]
    for cut in (1.4, 2.0):  # small variations of one style measure 0.6 to 1.8 apart, the shipped looks 1.5 to 8
        while len(g) > 1:
            best = min(((d[np.ix_(a, b)].mean(), i, j) for i, a in enumerate(g) for j, b in enumerate(g) if i < j))
            if best[0] > cut: break
            g[best[1]] += g.pop(best[2])
        if len(g) <= limit: break
    return sorted(g, key=len, reverse=True)[:limit]


def describe(p, plain, bw):
    """A few plain words for what a style does, from its chart."""
    import numpy as np
    grey, g0 = p[:12], plain[:12]; words = []
    ch = lambda q: float(np.hypot(q[18:, 1], q[18:, 2]).mean())
    warm = float((grey[3:10, 2] - g0[3:10, 2]).mean()); steep = float((grey[8, 0] - grey[3, 0]) / (g0[8, 0] - g0[3, 0]))
    if bw: words.append("black and white")
    elif warm > 1: words.append("warm")
    elif warm < -1: words.append("cool")
    if grey[0, 0] - g0[0, 0] > 6: words.append("faded")
    if steep > 1.08: words.append("contrasty")
    elif steep < 0.93: words.append("soft")
    if not bw:
        c = ch(p) / ch(plain)
        if c > 1.1: words.append("rich colour")
        elif c < 0.85: words.append("muted")
    return ", ".join(words) or "clean, close to natural"


def own_name(names):
    """The person's own name for a group: the preset's name, or what the names have in common. None when they share nothing useful."""
    if len(names) == 1: return names[0].strip() or None
    words = [n.split() for n in names]; same = []
    for ws in zip(*words):
        if len({x.lower() for x in ws}) > 1: break
        same.append(ws[0])
    text = " ".join(same).strip(" -_.,")
    return text if len(re.sub(r"[^a-z]", "", text.lower())) >= 4 else None


def check(styles):
    """Styles from a file someone saved: every value is one the wizard could have written itself."""
    if not isinstance(styles, list): raise w.RecipeError("not a styles file")
    out = []
    for x in styles:
        try: s = {k: x[k] for k in ("name", "text", "bw", "settings", "from", "swatches")}
        except (TypeError, KeyError): raise w.RecipeError("not a styles file") from None
        w.check_recipe({"name": s["name"], "kind": "photo", "settings": s["settings"]}, "style")
        if not all(isinstance(n, str) for n in s["from"] + [s["text"]]) or not all(isinstance(c, str) and re.fullmatch("#[0-9a-f]{6}", c) for c in s["swatches"]): raise w.RecipeError("not a styles file")
        out.append(s | {"bw": bool(s["bw"])})
    return out


def merge(old, new):
    """Add new styles to the ones there. Learned again from the same presets: new settings, but the name the person gave it stays."""
    out = [dict(s) for s in old]
    for s in new:
        i = next((i for i, o in enumerate(out) if sorted(o["from"]) == sorted(s["from"])), None)
        if i is None:
            names, base, n = {o["name"] for o in out}, s["name"], 2
            while s["name"] in names: s = s | {"name": f"{base} {n}"}; n += 1
            out.append(s)
        else: out[i] = s | {"name": out[i]["name"]}
    return out


def swatches(img):
    from PIL import Image
    im = Image.open(img).convert("RGB")
    return ["#%02x%02x%02x" % im.getpixel((i % 9 * 60 + 30, i // 9 * 60 + 30)) for i in (0, 3, 6, 10, 13, 15, 19, 22, 25)]


def learn(paths, progress=lambda done, total: None):
    """Presets -> {styles, taste, presets, other, lost}. Every style says which presets it comes from. Of a folder, only the person's own presets count."""
    import taste
    paths = [Path(p) for p in paths]; own = [taste.own_files(p) if p.is_dir() else ([p], 0, 0) for p in paths]
    skipped, packs = sum(o[1] for o in own), sum(o[2] for o in own); paths = [f for o in own for f in o[0]]
    if not paths and skipped: raise w.RecipeError("None of those are in the User Presets group. To learn from other presets, use Pick presets.")
    with tempfile.TemporaryDirectory() as tmp, w.opened(chart(Path(tmp) / "chart.jpg")):
        ps, other = read_presets(paths, tmp, progress)
        ch = Path(tmp) / "chart.jpg"
        def shoot(name, s, bw):
            out = Path(tmp) / name; out.mkdir()
            r = {"name": name, "kind": "photo", "settings": {k: v for k, v in s.items() if k != "light.exposure"}} | ({"bw": True} if bw else {})
            if r["settings"] or bw: xmp, uid = w.write_xmp(r, out)
            else: xmp = uid = None
            w.render(ch, out / "c.png", xmp, uid); return fingerprint(out / "c.png"), swatches(out / "c.png")
        plain, _ = shoot("plain", {}, False)
        used = [p for p in ps if distance(p["print"], plain) > 0.4 or p["bw"]]  # export, lens or exposure-only presets have no style
        styles = []
        for gi, g in enumerate(groups([p["print"] for p in used], [p["bw"] for p in used]) if used else []):
            m = [used[i] for i in g]; bw = m[0]["bw"]; off = lambda q: sum(distance(q, x["print"]) for x in m) / len(m)
            mid = min(m, key=lambda x: off(x["print"])); s = {k: v for k, v in mid["settings"].items() if k != "light.exposure"}; q, sw = shoot(f"mid{gi}", s, bw)
            if len(m) > 2:  # the average, if it is at least as close to all of them as the most typical one
                avg = average([{k: v for k, v in x["settings"].items() if k != "light.exposure"} for x in m]); q2, sw2 = shoot(f"avg{gi}", avg, bw)
                if off(q2) <= off(q): s, q, sw = avg, q2, sw2
            text = describe(q, plain, bw)
            styles.append({"name": own_name([x["name"] for x in m]) or text[0].upper() + text[1:], "text": text, "bw": bw, "settings": s, "from": [x["name"] for x in m], "swatches": sw})
        return {"styles": merge([], styles), "taste": taste.study(used, plain, ch, Path(tmp)), "skipped": skipped, "packs": packs, "presets": len(ps), "plain": len(ps) - len(used), "other": other,
                "lost": {k: sum(k in p["lost"] for p in ps) for k in ("masks", "profile")}}


# ---------- one style on a set ----------

def is_raw(p): return Path(p).suffix.lower() in w.RAW_EXT


def match_set(items, style, out, hero=None, done=lambda i, result, error: None, stop=lambda: False, size=1000, jobs=3):
    """style: {name, settings, bw, wb?}. hero: a photo already edited with exactly these settings; the others follow it.
    done(i, result) per photo, with result shaped like wizard.auto_photo's."""
    import numpy as np
    paths = [str(i["path"]) for i in items]; allp = paths + ([str(hero)] if hero else []); info = {}; bw = bool(style.get("bw")); lead = str(hero or "")
    [(out / d).mkdir(parents=True, exist_ok=True) for d in ("presets", "recipes")]
    def recipe(p, s):
        r = {"name": f"{Path(p).stem} {style['name']}", "kind": "photo", "group": style["name"], "settings": s}
        if bw: r["bw"] = True
        if style.get("wb") and is_raw(p) == is_raw(lead): r["wb"] = style["wb"]  # same light, same kind of file
        return r
    @w.held
    def look(p):
        d = out / "renders" / f"{allp.index(p)}"; base = w.baseline(p, d, size); lit = w.lit_pixels(base); boxes = w.find_faces(base) or []
        return {"dir": d, "base": base, "lit": lit, "boxes": boxes, "before": w.measure(base), "aspect": w.aspect_of(base)}
    def shoot(p, s, name="edit"):
        i = info[p]; img = i["dir"] / f"{name}.jpg"; r = recipe(p, s)
        w.render_recipe(p, img, r, i["dir"], i["aspect"], size); return img, r
    def fail(p, e):
        if p in paths: done(paths.index(p), None, e)
    with cf.ThreadPoolExecutor(jobs) as ex:
        for p, f in [(p, ex.submit(look, p)) for p in dict.fromkeys(allp)]:
            try: info[p] = f.result()
            except Exception as e:
                if p == lead: raise
                fail(p, e)
        ok = [p for p in dict.fromkeys(paths) if p in info]
        if not ok or stop(): return
        base = dict(style["settings"]); first = not lead
        if first:  # the most typical photo leads, corrected on its own first
            f = np.array([[info[p]["before"]["lit"], info[p]["before"]["L"]["p10"], info[p]["before"]["L"]["p90"]] for p in ok]); mid = np.median(f, axis=0)
            lead = ok[int(np.abs(f - mid).sum(1).argmin())]
        i = info[lead]
        with w.opened(lead):
            if first:
                target = w.target_lit(i["before"])
                def sh(s): img, _ = shoot(lead, base | s); return w.measure(img, i["lit"])
                s, _ = w.fit(sh, i["before"], {"light.exposure": base.get("light.exposure", 0), "light.highlights": base.get("light.highlights", 0)}, target, 4, None, bw)
                base |= s
            img, _ = shoot(lead, base, "reference"); goal = tones(img, i["lit"], i["boxes"]); goal0 = tones(img, i["lit"], []); clip = w.measure(img)["channel_clip%"]
            # how strongly each slider acts, measured once on the reference
            jac = effects(lead, recipe(lead, base), i["dir"], i["aspect"], size, i["lit"], {True: goal, False: goal0}, i["boxes"])
        @w.held
        def one(p):
            if stop(): return None
            i = info[p]; faces = bool(i["boxes"] and info[lead]["boxes"]); boxes = i["boxes"] if faces else []; g = (goal if faces else goal0).copy()
            g[0] += 0.25 * (w.target_lit(i["before"]) - w.target_lit(info[lead]["before"]))  # a darker scene stays a little darker
            ref_clip = max(i["before"]["channel_clip%"], clip); top = 1.4 if i["before"]["L"]["p99"] > 70 else 2.0
            moved, img, r, m, left = approach(lambda mv, n: shoot(p, with_basics(base, mv, bw), f"try{n}"), g, jac[faces], i["lit"], boxes, ref_clip, top, 1 if p == lead else 4)
            if not hero:  # the person's own edit is the whole edit; a style leaves the light on subject and sky to us
                cut = masks.find(i["base"]); lab = w.oklab(img)[1] * 100
                near = w.skin(img, i["boxes"])[0]["L"] if i["boxes"] and "subject" in cut and w.covers(cut["subject"], i["boxes"][0]) else None
                extra = masks.light(lab[..., 0], np.hypot(lab[..., 1], lab[..., 2]), cut, near, masks.studio(w.oklab(i["base"])[1][..., 0] * 100, cut))
                if extra: r = masks.fill(r | {"masks": extra}, cut); img = i["dir"] / "lit.jpg"; w.render_recipe(p, img, r, i["dir"], i["aspect"], size); m = w.measure(img, i["lit"])
            r = r | {"name": f"{allp.index(p) + 1} {r['name']}"}; xmp = w.save_preset(p, r, out / "presets", i["aspect"]); rec = out / "recipes" / (xmp.stem + ".json")
            rec.write_text(json.dumps(r, indent=1), encoding="utf-8")
            warn = [x for x in w.warnings(i["before"], m, bw) if x.startswith(("blown", "clipped"))] if m["channel_clip%"] > ref_clip + 3 else []  # not what the reference does too
            if abs(left) > 6: warn.append("brightness doesn't fully match the set")
            return {"photo": p, "original": str(i["base"]), "faces": len(i["boxes"]), "variants": [{"look": style["name"], "preset": str(xmp), "recipe": str(rec), "aspect": i["aspect"], "render": str(img), "warnings": warn,
                    "reference": p == lead, "light": [x["name"] for x in r.get("masks", [])], "basics": {k: float(round(v, 2 if k == "light.exposure" else 0)) for k, v in zip(BASICS, moved) if abs(v) >= (0.04 if k == "light.exposure" else 1) and not (bw and k == "color.vibrance")}}]}
        futs = {ex.submit(one, p): p for p in ok}
        for f in cf.as_completed(futs):
            p = futs[f]
            try:
                res = f.result()
                if res: done(paths.index(p), res, None)
            except Exception as e: fail(p, e)
