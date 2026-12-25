"""The basics of one photo: exposure, highlights, shadows, whites, blacks, vibrance and contrast.

Every slider's effect is measured on a photo by rendering it, then the smallest set of changes that reaches the goals is
solved for, rendered and corrected again. Single photos aim for healthy tones, a set aims for its reference photo.
"""
import wizard as w

BASICS = ["light.exposure", "light.highlights", "light.shadows", "light.whites", "light.blacks", "color.vibrance", "light.contrast"]
SCALE = [0.5, 18, 18, 14, 14, 12, 12]              # what counts as a normal per-photo change
LIMIT = [2.0, 45, 45, 35, 35, 20, 25]
STEP = [0.4, -20, 20, 15, 15, 20, 20]
# (how reluctantly each slider moves, how much each tone matters: key, darkest, shadows, lights, brightest, colour)
IN_A_SET = ([0.2, 3.0, 2.0, 3.0, 2.0, 4.0, 3.0], [1.0, 0.35, 0.5, 0.45, 0.35, 0.35])  # subjects differ, so only the key must match
ALONE = ([0.1, 0.8, 0.8, 0.5, 0.5, 0.5, 0.6], [1.0, 0.6, 0.6, 0.6, 0.6, 3.0])         # the goals are this photo's own. Colour is counted in small numbers


def tones(img, lit, boxes=()):
    import numpy as np
    lab = w.oklab(img)[1] * 100; L = lab[..., 0]
    key = float(np.median(L[lit])) if lit.shape == L.shape else float(np.median(L))
    if boxes: key = 0.4 * key + 0.6 * w.skin(img, boxes[:1])[0]["L"]
    return np.array([key, *np.percentile(L, [2, 15, 90, 99]), np.hypot(lab[..., 1], lab[..., 2]).mean()])


def healthy(t, m, key, white=False):
    """Goals for one photo from its own tones: only what is outside the normal range moves, and only part of the way.
    A night or a misty morning should still look like one. m: its measurements, key: how bright the lit part should be.
    white: a white background on purpose, so bright tones stay."""
    import numpy as np
    dark = m["dark%"] > 35 or m["L"]["p90"] < 55
    if not dark: key = max(key, min(64, key + 0.6 * max(0, 90 - t[4])))  # nothing bright anywhere: underexposed
    d = key - t[0]
    g = np.array([key, t[1] + 0.3 * d, t[2] + 0.7 * d, t[3] + 0.8 * d, t[4] if white else min(97, t[4] + 0.5 * d), t[5]])
    def pull(i, lo, hi, part): g[i] += part * (max(0, lo - g[i]) - max(0, g[i] - hi))
    pull(1, 3, 12, 0.8); pull(2, 0 if dark else 14, 100 if white else 38, 0.6 if t[1] > 15 else 0.2); pull(3, 0 if dark else 74, 100 if white else 90, 0.6); pull(4, 0 if dark else 94, 98, 0.8)
    if t[5] > 1.2: pull(5, 5, 13, 0.6)  # less than that is a black and white photo
    return g


def haze(t, m):
    """How much Dehaze a photo needs before anything else: its darkest parts are grey, and it isn't a dark scene."""
    return 0 if t[1] < 26 or m["dark%"] > 35 else round(min(40, (t[1] - 16) * 1.5))


def solve(J, miss, moved, how=IN_A_SET):
    """The smallest set of changes that closes most of the gap. moved: what has been changed so far."""
    import numpy as np
    sc = np.array(SCALE); lam, wt = map(np.array, how); A = wt[:, None] * J * sc; b = wt * miss
    d = np.linalg.solve(A.T @ A + np.diag(lam), A.T @ b - lam * moved / sc) * sc
    low, high = -np.array(LIMIT), np.array(LIMIT)
    if how is ALONE: low[2], high[1] = -25, 15  # deeper shadows belong to the look, and brighter highlights only cost detail
    return np.clip(moved + d, low, high)


def with_basics(settings, moved, bw=False):
    s = dict(settings)
    for k, v in zip(BASICS, moved):
        if bw and k == "color.vibrance": continue
        lo, hi = w.FIELDS[k][1:]; v = round(min(hi, max(lo, s.get(k, 0) + float(v))), 2 if k == "light.exposure" else 0)
        if v or k in s: s[k] = v
    return s


def effects(photo, r, folder, aspect, size, lit, start, boxes=()):
    """What one step of each slider does to the tones, on top of recipe r. Returns {with faces?: matrix}. start: {with faces?: tones now}."""
    import numpy as np
    cmds, files, steps = w.preset_cmds(r, folder, aspect), [], []
    for k, (c, st) in enumerate(zip(BASICS, STEP)):
        v0 = r["settings"].get(c, 0); lo, hi = w.FIELDS[c][1:]; st = st if lo <= v0 + st <= hi else -st; steps.append(st); f = (folder / f"step{k}.jpg").resolve(); f.unlink(missing_ok=True); files.append(f)
        cmds += [("develop.set", {"values": {c: v0 + st}}), ("app.export", {"path": str(f), "quality": 92, "longEdge": size}), ("develop.set", {"values": {c: v0}})]
    w.lc_rows(photo, *cmds)
    return {b: np.array([(tones(f, lit, boxes if b else ()) - t) / st for f, st in zip(files, steps)]).T for b, t in start.items()}


def approach(shoot, goal, J, lit, boxes, ref_clip, top, rounds=4, how=IN_A_SET):
    """Render, compare, correct. shoot(moved) -> (picture, recipe). Returns the best (moved, picture, recipe, measurements, brightness still missing)."""
    import numpy as np
    moved = np.zeros(len(BASICS)); best = None; hold = 0.0
    for n in range(rounds):
        img, r = shoot(moved, n); t = tones(img, lit, boxes); m = w.measure(img, lit); miss = goal - t
        blown = m["channel_clip%"] > ref_clip + 2; score = float(np.abs(np.array(how[1]) * miss).sum()) + (15 if blown else 0)
        if best is None or score < best[0]: best = (score, moved.copy(), img, r, m, float(miss[0]))
        if n > (0 if how is IN_A_SET else 1) and abs(miss[0]) < 1.2 and not blown: break
        if blown: hold += 0.2
        moved = solve(J, miss, moved, how); moved[0] = min(top, moved[0]) - hold
        if hold: moved[1] = max(-LIMIT[1], moved[1] - 40 * hold)
    return best[1:]
