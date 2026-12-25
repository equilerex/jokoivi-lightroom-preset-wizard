# Recipe format

```json
{
  "name": "Harbour, last sun",
  "kind": "photo",
  "group": "Preset Wizard",
  "intent": "Let the wall glow, keep the water cold.",
  "wb": {"kelvin": 5600, "tint": 8},
  "settings": {
    "light.exposure": 0.35,
    "light.highlights": -45,
    "curve.master": [[0, 8], [64, 58], [192, 200], [255, 250]],
    "mixer.green.sat": -20,
    "grading.shadows.hue": 215,
    "grading.shadows.sat": 10
  },
  "masks": [
    {"name": "Sky", "shapes": [{"type": "sky"}], "adjust": {"exposure": -0.4, "temp": -8}}
  ]
}
```

`kind` is `photo` or `look`. Add `"bw": true` for black and white and use `bw.*` instead of `mixer.*`. Name only the controls you change: a preset leaves everything else alone.

## Controls

| Control | Range |
|---|---|
| `light.exposure` | -5 to 5 EV |
| `light.` contrast, highlights, shadows, whites, blacks | ±100 |
| `effects.` texture, clarity, dehaze | ±100 |
| `color.` vibrance, saturation | ±100 |
| `mixer.<band>.` hue, sat, lum | ±100 |
| `bw.<band>` | ±100 |
| `curve.` master, red, green, blue | points `[in, out]`, 0 to 255 |
| `curve.` shadows, darks, lights, highlights | ±100 |
| `grading.` shadows, midtones, highlights, global + `.hue` / `.sat` / `.lum` | 0-360 / 0-100 / ±100 |
| `grading.` blending / balance | 0-100 / ±100 |
| `calibration.` shadowsTint, redHue, redSat, greenHue, greenSat, blueHue, blueSat | ±100 |
| `vignette.` amount, roundness / midpoint, feather, highlights | ±100 / 0-100 |
| `grain.` amount, size, roughness | 0-100 |
| `detail.` sharpenAmount / sharpenRadius / sharpenDetail, sharpenMasking, nrLuminance, nrColor | 0-150 / 0.5-3 / 0-100 |

Bands: red, orange, yellow, green, aqua, blue, purple, magenta.

**A look can't set** `light.*` sliders, `color.*`, `wb`, or linear and radial masks. A preset replaces the values it names, so the look would undo the photo's own corrections.

**A photo recipe can start from a look:** `"base": "../looks/last-light.json"`. Its own settings win over the look's, and its masks are added.

## White balance

- **Raw:** `{"kelvin", "tint"}`. Start from `as_shot_wb` in the `analyze` output.
- **JPEG and other rendered files:** `{"warmth", "tint"}`, relative to the file. ±5 is visible, ±15 is a lot.

## Masks

Each mask has `shapes`, combined in order, and `adjust`: exposure (±4 EV), contrast, highlights, shadows, whites, blacks, clarity, texture, dehaze, temp, tint, saturation, sharpness, noise (±100).

| Shape | Fields |
|---|---|
| `sky`, `subject`, `background` | none |
| `linear` | `from` (full strength) and `to` (nothing), as `[x, y]` |
| `radial` | `center` `[x, y]`, `radius` `[rx, ry]`, `feather` 0-100, `angle` |
| `luminance` | `range` `[fade in, full, full, fade out]`, 0 to 1 |

Positions are fractions of the photo: `[0, 0]` is top left. Every shape takes `op` (`add`, `subtract`, `intersect`) and `invert`.

`try`, `final` and `auto` find `sky`, `subject` and `background` in the photo themselves and leave the mask out when it isn't there. Check the render. When one misses, intersect it with a `linear` or use a `radial`. The saved preset is then an `.lcpreset` for that photo only. `build` has no photo, so there LightCraft's own rough guess is used: avoid these shapes in a look.

## LightCraft facts the wizard handles

From LightCraft 0.24 source (`crates/engine/src/crs.rs`, `crs_masks.rs`):

- Red, green and blue curves are ignored unless the master and all three are present. The wizard always writes all four.
- A radial mask in a preset is read as if the photo were 3:2. The wizard compensates, so **a radial mask's shape is off in Lightroom** for photos that aren't 3:2.
- Presets are identified by UUID. The wizard derives it from the content, so a changed preset imports as a new one. Delete the old one in the app.
- Adobe camera profiles aren't available, so recipes don't name one.
