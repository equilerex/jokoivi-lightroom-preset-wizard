# Preset Wizard

A Claude Code skill that edits photos and makes reusable presets for [LightCraft](https://github.com/storytold/lightcraft). Presets are standard `.xmp` files, the format Lightroom uses.

Claude looks at your photo, writes an edit, **renders it with LightCraft's own engine, looks at the result and corrects it**. It delivers a preset only after seeing what it does.

![Six looks on four photos](docs/looks.jpg)

## Automatic presets

```sh
python .claude/skills/preset-wizard/scripts/wizard.py auto ~/Photos/trip -o auto/trip
```

For every photo you get four `.xmp` presets in different styles, corrected for that photo, plus a contact sheet to choose from. It renders with LightCraft, measures, and corrects itself. It also finds faces (OpenCV, on your computer) to keep skin natural in orange light and to lift faces out of shadow. It needs no AI and no input. On 4 cores, nine photos took about a minute.

`--variants 1` to `6` sets how many styles each photo gets. Add a recipe to `looks/` to change a style everywhere.

## Edit with Claude

Open this repo in Claude Code and ask:

- *"Edit ~/Photos/harbour.dng, something quiet and cold"*
- *"Make a reusable look from this reference image, test it on ~/Photos/samples"*
- *"Put Soft Film on this photo and fix the exposure"*

You get an `.xmp` preset and a full-size JPEG.

## Use only the presets

In LightCraft: **File > Import Profiles & Presets**, then pick the files in `presets/`. Fix exposure first, then apply. The Amount slider sets the strength.

| Look | For |
|---|---|
| Clean Depth | Polish without a visible style |
| Soft Film | Calm colour-negative feel: lifted blacks, olive greens |
| Last Light | Warm highlights, plum shadows |
| Northern Quiet | Cool, muted, overcast |
| Night Cinema | Dense blue shadows against warm lights |
| Silver Print | Black and white with real blacks |

## Setup

Needs Python 3.10+ and LightCraft's command-line tool, `lightcraft-cli`. LightCraft's packaging puts it in the Windows installer, the Linux package and a separate macOS zip; nightly Windows builds leave it out. Otherwise build it with Rust 1.95+ (about 20 minutes on 4 cores, once):

```sh
pip install -r requirements.txt
git clone https://github.com/storytold/lightcraft
cd lightcraft
cargo build --release -p lightcraft-cli
```

Put `target/release/lightcraft-cli` on your PATH or point `LIGHTCRAFT_CLI` at it, then check:

```sh
python .claude/skills/preset-wizard/scripts/wizard.py doctor
```

## How it fits together

| Path | What |
|---|---|
| `.claude/skills/preset-wizard/SKILL.md` | The workflow Claude follows |
| `.claude/skills/preset-wizard/references/` | Grading guidance and the recipe format |
| `.claude/skills/preset-wizard/scripts/wizard.py` | Recipe to `.xmp`, renders, contact sheets, measurements |
| `looks/` | Source recipes of the shipped looks |
| `presets/` | Built `.xmp` files. Rebuild with `wizard.py build looks/*.json` |

Tests: `python -m unittest discover tests`. With LightCraft available they also check that it reads back every control the wizard can write.

## Limits

- Tested with LightCraft 0.24, which is alpha. Newer versions may render differently.
- The presets haven't been tested in Adobe Lightroom. Expect the same direction, not the same pixels.
- LightCraft's sky and subject masks are heuristics and sometimes miss.

Sample photos: pagoda and dahlia from scikit-learn's sample images (CC BY 2.0, [danielbuechele](https://www.flickr.com/photos/danielbuechele/6061409035/) and [vultilion](https://www.flickr.com/photos/vultilion/6056698931/)); coffee and rocket from scikit-image's sample data. All shown with edits.
