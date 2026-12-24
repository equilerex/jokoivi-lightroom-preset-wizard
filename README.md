# Preset Wizard

A Claude Code skill that edits photos and makes reusable presets for [LightCraft](https://github.com/storytold/lightcraft). Presets are standard `.xmp` files, the format Lightroom uses.

Claude looks at your photo, writes an edit, **renders it with LightCraft's own engine, looks at the result and corrects it**. It delivers a preset only after seeing what it does.

![Six looks on four photos](docs/looks.jpg)

## The window

```sh
python .claude/skills/preset-wizard/scripts/app.py
```

Choose photos, get four finished edits of each, tick the ones you like. Save them as JPEGs or presets, or add them straight to LightCraft as virtual copies. Originals stay as they are.

### One style for a whole set

Under **Style**, choose what the set should follow:

- **Match the photo I edited:** edit one photo in LightCraft, select the set and leave that photo active. The others get the same edit.
- **Use a preset file:** any `.xmp`, `.lrtemplate` or `.lcpreset`.
- **Your own styles:** click **Learn my style from my presets** and choose the folder. Presets that look alike become one style, up to eight. This runs on your computer.

Every photo then gets its own exposure, highlights, shadows, whites, blacks and vibrance, so the set matches the reference photo. Without a photo you edited, the most typical photo of the set is corrected first and used as the reference. Masks aren't copied, and white balance is copied only from a photo you edited.

**Copy a request for Claude** puts a text on your clipboard that asks Claude to name and refine the styles. The wizard itself sends nothing.

### Icons and LightCraft

On Windows, **Put shortcuts on my desktop** makes two icons, so you need the command only once:

- **Preset Wizard** opens the window.
- **LightCraft with Preset Wizard** starts LightCraft with its control port open (`--control 7980`). The wizard then uses the photos you select there and adds edits to your library. That port has no password: while LightCraft runs this way, any program on your computer can control it. It isn't reachable from the network.

To start it from LightCraft's right-click menu, set **Settings > External Editing > Other editor** to the `Preset Wizard.exe` next to `app.py`. Then use **Edit In > Open Original in Other Editor**.

## Automatic presets from the command line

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
| `.claude/skills/preset-wizard/scripts/app.py`, `app.html` | The window |
| `.claude/skills/preset-wizard/scripts/styles.py` | Learns styles from presets, matches a set |
| `looks/` | Source recipes of the shipped looks |
| `presets/` | Built `.xmp` files. Rebuild with `wizard.py build looks/*.json` |

Tests: `python -m unittest discover tests`. With LightCraft available they also check that it reads back every control the wizard can write.

## Limits

- Tested with LightCraft 0.23 and 0.24, which are alpha. Versions render slightly differently: on JPEGs, 0.24 applies warmth more strongly. Automatic edits are measured with the version you have installed.
- The presets haven't been tested in Adobe Lightroom. Expect the same direction, not the same pixels.
- LightCraft's sky and subject masks are heuristics and sometimes miss.

Sample photos: pagoda and dahlia from scikit-learn's sample images (CC BY 2.0, [danielbuechele](https://www.flickr.com/photos/danielbuechele/6061409035/) and [vultilion](https://www.flickr.com/photos/vultilion/6056698931/)); coffee and rocket from scikit-image's sample data. All shown with edits.
