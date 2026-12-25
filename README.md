# Preset Wizard

A Claude Code skill that edits photos and makes reusable presets for [LightCraft](https://github.com/storytold/lightcraft). Presets are standard `.xmp` files, the format Lightroom uses.

Claude looks at your photo, writes an edit, **renders it with LightCraft's own engine, looks at the result and corrects it**. It delivers a preset only after seeing what it does.

![Six looks on four photos](docs/looks.jpg)

## Set it up on a PC

You need [LightCraft](https://github.com/storytold/lightcraft/releases) and [Python](https://www.python.org/downloads/) 3.10 to 3.14. The library that finds subject and sky doesn't support newer versions yet.

1. Download this repo: **Code > Download ZIP** on GitHub, then unpack it where it can stay. Or use `git clone`.
2. **Windows:** double-click `Install.cmd`. **macOS or Linux:** run `python3 install.py` in the folder.
3. **Windows:** double-click **Preset Wizard** on your desktop. **macOS or Linux:** run the command the installer prints.

Run the installer again after you update or move the folder. If it can't find LightCraft, it says so and what to do.

**Bring your taste and styles along:** on the old PC, click **Save my taste and styles to a file**. On the new one, click **Pick presets** and choose that file. They aren't in this repo because it's public.

## The window

Choose photos, get four finished edits of each, tick the ones you like. Save them as JPEGs or presets, or add them straight to LightCraft as virtual copies. Originals stay as they are.

Each edit starts with an automatic correction for that photo:

- **Basics:** exposure, contrast, highlights, shadows, whites, blacks and vibrance. Haze is cleared first.
- **Light:** separate masks for sky, subject, background and faces, each added only when the photo needs it. The card names the ones it used.

- **Look:** about 40 variations of the starting looks are tried on the photo itself: warmer, more faded, graded with the photo's own colours and so on. The ones that suit it are kept: the subject stands out, there's depth, and no tones or skin break. So different photos get different looks. The starting looks are yours once you've [taught it your taste](#edits-in-your-own-taste), and six shipped ones until then.

In LightCraft the sky, subject and background masks show up as "Describe" masks, and you can adjust them like any other.

### Edits in your own taste

Click **Learn my taste from my presets**. The wizard studies the presets you made, makes new ones that look like yours without copying them, and offers **Edit my way**: automatic edits that use them. Only presets in Lightroom's User Presets group count, since other groups are usually downloads.

Do this on each computer that has presets of yours, and again when you've made more. [The full guide](docs/learn-your-taste.md) covers where presets are kept, what gets left out, and the commands without the window.

### One style for a whole set

Under **Style**, choose what the set should follow:

- **Match the photo I edited:** edit one photo in LightCraft, select the set and leave that photo active. The others get the same edit.
- **Use a preset file:** any `.xmp`, `.lrtemplate` or `.lcpreset`.
- **Your own styles:** they appear after **Learn my taste from my presets**, or after **Pick presets** for single files. Presets that look alike become one style, up to eight, named after them. This runs on your computer.

Every photo then gets its own exposure, highlights, shadows, whites, blacks and vibrance, so the set matches the reference photo. Without a photo you edited, the most typical photo of the set is corrected first and used as the reference. The light on sky, subject and background is set per photo, unless you edited the reference yourself: then its look is all that carries over. Masks aren't copied, and white balance is copied only from a photo you edited.

**Copy a request for Claude** puts a text on your clipboard that asks Claude to name and refine the styles. The wizard itself sends nothing.

### The Auto edit button

LightCraft has no plug-ins, so this is a small window that stays on top of it. It comes with the **LightCraft with Preset Wizard** icon.

1. Select one or more photos in LightCraft.
2. Click **Auto edit**. Each photo gets an edited virtual copy, stacked with the original. The new copies are selected when it's done.
3. Not the right look? Click again. The same photos get another copy with the next look.

With several photos selected, the look is chosen on the first one and used for all, so a set stays together. The basics and masks are still set per photo.

It uses [your learned taste](#edits-in-your-own-taste) when there is one, otherwise the shipped looks. **Choose from four looks** opens the full window with the selected photos. Drag the button anywhere and it opens there next time. If you close it, double-click the icon again to get it back.

On macOS or Linux, start LightCraft with `lightcraft --control 7980` and run `button.py` next to `app.py`. It needs a Python with tkinter.

### Icons and LightCraft

On Windows the installer puts two icons on your desktop:

- **Preset Wizard** opens the window.
- **LightCraft with Preset Wizard** starts LightCraft together with the [Auto edit button](#the-auto-edit-button). LightCraft runs with its control port open (`--control 7980`), so the wizard can use the photos you select there and add edits to your library. That port has no password: while LightCraft runs this way, any program on your computer can control it. It isn't reachable from the network.

To start it from LightCraft's right-click menu, set **Settings > External Editing > Other editor** to the `Preset Wizard.exe` next to `app.py`. Then use **Edit In > Open Original in Other Editor (RAW, no copy)**. Don't use **Edit in Other Editor** above it: LightCraft then first writes a full-size TIFF next to your photo, over 100 MB, and its window freezes meanwhile.

If a raw opens in your image viewer instead, that setting is still empty: LightCraft then uses whatever Windows opens the file with. Enter the full path without quotes.

## Automatic presets from the command line

The commands below use the Python that the installer set up: `.venv/bin/python`, or `.venv\Scripts\python` on Windows.

```sh
.venv/bin/python .claude/skills/preset-wizard/scripts/wizard.py auto ~/Photos/trip -o auto/trip
```

For every photo you get four presets in different styles, corrected for that photo, plus a contact sheet to choose from. It renders with LightCraft, measures, and corrects itself. Small models on your computer find faces, subject and sky. Nothing is sent anywhere. The first photo takes longest, because LightCraft's engine has to start.

A preset is an `.xmp` file. When it holds a subject, sky or background mask it's an `.lcpreset`, which only LightCraft reads: `.xmp` can't store a finished selection. That mask was drawn for its own photo, so don't use such a preset on another one.

`--variants 1` to `6` sets how many styles each photo gets. Add a recipe to `looks/` to change a style everywhere.

Add `--taste my-taste.json` to use [a taste learned from your presets](docs/learn-your-taste.md).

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

## If the installer can't find LightCraft

The wizard uses `lightcraft-cli`, LightCraft's command-line tool. LightCraft's packaging puts it in the Windows installer, the Linux package and a separate macOS zip. Nightly Windows builds leave it out. If it's in an unusual place, set `LIGHTCRAFT_CLI` to its full path.

You can also build it with Rust 1.95+ (about 20 minutes on 4 cores, once):

```sh
git clone https://github.com/storytold/lightcraft
cd lightcraft
cargo build --release -p lightcraft-cli
```

## Continue the project on another PC

Clone the repo, run the installer and open the folder in Claude Code. `CLAUDE.md` points it to the project's memory:

| File | What |
|---|---|
| `_architecture/ARCHITECTURE.md` | Goals, rules, and why it's built this way |
| `_architecture/TODO.md`, `items.json` | Where things stand, and the work list |
| `_architecture/plans/` | The current plan, and decisions with their reasons |

## How it fits together

| Path | What |
|---|---|
| `.claude/skills/preset-wizard/SKILL.md` | The workflow Claude follows |
| `.claude/skills/preset-wizard/references/` | Grading guidance and the recipe format |
| `.claude/skills/preset-wizard/scripts/wizard.py` | Recipe to `.xmp`, renders, contact sheets, measurements |
| `.claude/skills/preset-wizard/scripts/app.py`, `app.html` | The window |
| `.claude/skills/preset-wizard/scripts/button.py` | The Auto edit button over LightCraft |
| `.claude/skills/preset-wizard/scripts/styles.py` | Learns styles from presets, matches a set |
| `.claude/skills/preset-wizard/scripts/taste.py` | Finds your own presets, makes new ones in your taste |
| `.claude/skills/preset-wizard/scripts/tailor.py` | Tries many looks on a photo and keeps the ones that suit it |
| `.claude/skills/preset-wizard/scripts/balance.py`, `masks.py` | Corrects the basics; finds and lights subject and sky |
| `looks/` | Source recipes of the shipped looks |
| `install.py`, `Install.cmd` | Setup |
| `presets/` | Built `.xmp` files. Rebuild with `wizard.py build looks/*.json` |

Tests: `.venv/bin/python -m unittest discover tests`. With LightCraft available they also check that it reads back every control the wizard can write.

## Limits

- Tested with LightCraft 0.23 and 0.24, which are alpha. Versions render slightly differently: on JPEGs, 0.24 applies warmth more strongly. Automatic edits are measured with the version you have installed.
- The presets haven't been tested in Adobe Lightroom. Expect the same direction, not the same pixels.
- The subject and sky finders are small and sometimes miss. They leave the mask out when unsure. A silhouette or a white studio wall is kept as it is.

Sample photos: pagoda and dahlia from scikit-learn's sample images (CC BY 2.0, [danielbuechele](https://www.flickr.com/photos/danielbuechele/6061409035/) and [vultilion](https://www.flickr.com/photos/vultilion/6056698931/)); coffee and rocket from scikit-image's sample data. All shown with edits.
