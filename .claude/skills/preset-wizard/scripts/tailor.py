"""Finds the looks that suit one photo by trying many on it.

Starting looks (the person's own taste, or the shipped ones) are varied: warmer, more faded, or graded with the photo's own
colours. Each is rendered on the corrected photo, small, and judged by what can be measured: does the subject stand out, is
there depth without broken tones, do colours and skin survive, and is it a look at all. The best ones that differ from each
other are kept. Taste can't be measured, so the person still chooses.
"""
import colorsys
from pathlib import Path

import taste as ta
import wizard as w

SMALL = 420  # pixels: enough to judge tone and colour


def own_colours(rgb, lab):
    """A grading made of the photo's own colours: its light in the highlights, the opposite in the shadows. None for a colourless photo."""
    import numpy as np
    L, C = lab[..., 0], np.hypot(lab[..., 1], lab[..., 2]); m = (L > np.percentile(L, 60)) & (C > 3)
    if m.mean() < 0.02: return None
    r, g, b = np.average(rgb[m], axis=0, weights=C[m]); h = round(colorsys.rgb_to_hsv(r, g, b)[0] * 360) % 360
    if 70 < h < 175: h = 48  # nobody wants green highlights
    return ta.tint("highlights", h, 14) | ta.tint("shadows", (h + 180) % 360, 16)


def candidates(looks, own):
    """[(family, look)]: every starting look as it is, and varied."""
    out = []
    for look in looks:
        steps = dict(ta.BW_STEPS if look.get("bw") else ta.STEPS) | ({"its own colours": own} if own and not look.get("bw") else {})
        for name, add in steps.items():
            full = look["name"] + (f", {name}" if name and name not in look["name"] else " +" if name else "")
            out.append((look["name"], look | {"name": full, "settings": ta.push(look["settings"], ta.stronger(add, 0.7))}))
    return out


def view(path, cut, boxes):
    """What judging needs from one picture."""
    import numpy as np
    from PIL import Image
    rgb, lab = w.oklab(path); lab = lab * 100; sub = cut.get("subject"); apart = None
    if sub is not None:
        a = np.asarray(Image.fromarray(np.float32(sub)).resize(lab.shape[1::-1], Image.BILINEAR))
        if (a > 0.7).sum() > 100 and (a < 0.2).sum() > 100:
            d = lab[a > 0.7].mean(0) - lab[a < 0.2].mean(0); apart = float(np.hypot(d[0] * 0.6, 1.6 * np.hypot(d[1], d[2])))
    p = np.percentile(lab[..., 0], [1, 10, 50, 90, 99]); C = np.hypot(lab[..., 1], lab[..., 2]); hues = np.zeros(12)
    if C.sum() > 0: hues = np.histogram(np.arctan2(lab[..., 2], lab[..., 1]), 12, (-np.pi, np.pi), weights=np.where(C > 2, C, 0))[0]; hues = hues / max(hues.sum(), 1e-6)
    small = np.asarray(Image.fromarray(np.uint8(np.clip(rgb * 255, 0, 255))).resize((24, 16), Image.BOX), float) / 255
    return {"p": p, "C": float(C.mean()), "clip": float(((rgb.max(-1) >= 254 / 255) | (rgb.max(-1) <= 1 / 255)).mean() * 100), "apart": apart, "variety": float(-(hues * np.log(hues + 1e-9)).sum()),
            "skin": w.skin(path, boxes[:1])[0] if boxes else None, "small": small, "lab": np.asarray([Image.fromarray(np.float32(lab[..., i])).resize((72, 48), Image.BOX) for i in range(3)]).transpose(1, 2, 0)}


def score(v, plain, bw):
    """How well a look suits the photo, against the photo with only its basics corrected. Higher is better, 0 is no better than plain."""
    import numpy as np
    a, b = v["p"], plain["p"]; s = 0.0
    depth, had = a[3] - a[1], b[3] - b[1]; best = min(66, max(had + 4, 48)) if b[3] > 55 else had + 2
    s -= 0.10 * max(0, abs(depth - best) - 4)                       # range between darks and lights
    s -= 0.30 * max(0, v["clip"] - plain["clip"] - 1)               # detail lost at either end
    s -= 0.12 * max(0, b[4] - a[4] - 9) + 0.12 * max(0, a[0] - max(14, b[0] + 9))  # grey whites, washed-out blacks
    s -= 0.08 * max(0, abs(a[2] - b[2]) - 6)                        # brightness is the correction's job
    if v["apart"] is not None and plain["apart"]: s += 2.2 * float(np.clip(v["apart"] / plain["apart"] - 1, -0.4, 0.4))
    if not bw:
        low, high = max(2.5, 0.6 * plain["C"]), max(7, 1.25 * plain["C"])
        s -= 0.35 * max(0, low - v["C"]) + 0.45 * max(0, v["C"] - high)
        s += 0.8 * float(np.clip(v["variety"] - plain["variety"], -0.5, 0.5))  # one tint over everything loses colours that were there
        if v["skin"]:
            f, g = v["skin"], plain["skin"]; turn = abs((f["h"] - g["h"] + 180) % 360 - 180) if g["C"] > 3 else 0
            s -= 0.10 * max(0, turn - 8) + 0.25 * max(0, abs(f["C"] - g["C"]) - 2.5)
    else: s -= 0.15 * max(0, 7 - plain["C"] / 2)                    # a colourful photo has more to lose
    change = float(np.sqrt(((v["lab"] - plain["lab"]) ** 2).sum(-1)).mean()) if not bw else 5.0
    return s - 0.35 * max(0, 3 - change) - 0.15 * max(0, change - 9)  # visible, but still this photo


def far(a, b):
    """How different two pictures look."""
    import numpy as np
    return float(np.abs(a["small"] - b["small"]).mean() * 100)


def choose(tried, count):
    """The best looks, each clearly different from the ones before it. tried: [(family, look, view, score)]."""
    left, kept = sorted(tried, key=lambda t: -t[3]), []
    while left and len(kept) < count:
        def worth(t):
            near = min((far(t[2], k[2]) for k in kept), default=9)
            return t[3] + 0.35 * min(near, 4) - 1.2 * sum(k[0] == t[0] for k in kept) - 1.0 * sum(bool(k[1].get("bw")) and bool(t[1].get("bw")) for k in kept)
        ok = [t for t in left if all(far(t[2], k[2]) >= 1.2 for k in kept)]
        if not ok: break
        t = max(ok, key=worth); kept.append(t); left = [x for x in ok if x is not t]
    return [t[1] for t in kept]


def fit_looks(photo, looks, plain, draw, cut, boxes, count):
    """The looks for this photo, best first. plain: its corrected picture. draw(settings of a look, file name) -> picture."""
    from PIL import Image
    small = Path(plain).with_name("try-plain.png"); im = Image.open(plain).convert("RGB"); k = SMALL / max(im.size); im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS).save(small)
    rgb, lab = w.oklab(small); base = view(small, cut, boxes); tried = []
    def test(family, look):
        v = view(draw(look, f"try{len(tried)}.jpg"), cut, boxes); tried.append((family, look, v, score(v, base, bool(look.get("bw")))))
    for look in looks: test(look["name"], look)
    best = [t[1] for t in sorted(tried, key=lambda t: -t[3])[:4]]  # only what suits the photo is worth varying
    for family, look in candidates(best, own_colours(rgb, lab * 100)):
        if look["name"] != family: test(family, look)
    return choose(tried, count)
