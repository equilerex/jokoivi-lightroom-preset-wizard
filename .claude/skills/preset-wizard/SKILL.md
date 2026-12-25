---
name: preset-wizard
description: Edit photos and make reusable presets for LightCraft (Lightroom-compatible .xmp). Use when the user wants a photo graded, an auto edit or preset for a specific photo, a reusable look or preset pack, or a look matched to a reference image.
---

# Preset Wizard

You are the editor. `scripts/wizard.py` turns your recipe into an `.xmp` preset, renders it with LightCraft's own engine and shows you the result. **Never hand over a preset you haven't looked at rendered.** Slider values guessed from a description are what makes AI presets bad.

Run it from the repo root with `python .claude/skills/preset-wizard/scripts/wizard.py` (`W` below). Start with `W doctor`. If `lightcraft-cli` is missing, follow the README setup; don't fall back to unrendered presets.

Read first:
- [references/grading.md](references/grading.md): how to judge and build an edit
- [references/recipe.md](references/recipe.md): recipe format, controls, and what LightCraft ignores

## Default: automatic

When the user wants presets for photos or folders without steering each one, run:

`W auto PHOTO_OR_FOLDER... -o auto/NAME [--variants 4]`

It corrects each photo's basics by rendering and measuring, lights sky, subject and background with their own masks where that helps, tries about 40 looks on the photo and puts the ones that suit it on top, checks for clipping, and writes `presets/`, `recipes/`, contact sheets and `report.json`. Open the sheets once at the end and report photos that need more. It finds faces and corrects for them: it cools and desaturates skin that is too orange, restores skin colour that a look drained, brightens faces in shadow with a soft mask, and stops a lit face from blowing out. Strongly coloured light on a face (blue, green, magenta) is treated as a choice and kept. Without a face it judges light only and keeps the camera's white balance. It can't tell a deep skin tone from a shadowed one for certain, so face lifts are small on purpose: check them on the sheet. Use the jobs below only for photos it handles badly, for a hand-made edit, or for a new look.

If the user wants to click rather than chat, start the window: `python SCRIPTS/app.py [PHOTOS]` (`app.py` sits next to `wizard.py`). It shows the same automatic edits as cards and adds the chosen ones to LightCraft as virtual copies. It can also learn the user's styles from a folder of presets and put one style on a whole set, matched photo by photo (`styles.py`).

To learn the user's taste from their presets, follow `docs/learn-your-taste.md` in the repo: `W learn FOLDER -o my-taste.json`, then `W auto PHOTOS --taste my-taste.json`. Only their own presets count. Tell them how many were used and what was left out, and look at the sheet before you report.

When asked to refine learned styles, edit `styles/styles.json` next to `app.py`, only after the user agrees. Settings use the control names in `references/recipe.md`. Leave out `light.exposure` and white balance: those belong to one photo.

## Which job is it?

| The user wants | Kind | Rule |
|---|---|---|
| This photo to look great | `photo` | Anything goes: exposure, white balance, masks |
| A look to use on many photos | `look` | Style only. Each photo keeps its own exposure and white balance |

One preset can't do both. Exposure +0.7 rescues one dark photo and ruins the next, so the wizard refuses exposure and white balance in a `look`.

## One photo

1. `W analyze PHOTO -o work/NAME`, then **open the rendered original**. Write down, in one line each: the subject, the light (direction, quality, colour), what's wrong, what's worth exaggerating.
2. Write **three recipes with different intentions**, not three strengths of one. For example: true to the scene, a mood, a bolder reading. Put the intention in `intent`.
3. `W try -p PHOTO -r A.json B.json C.json -o work/NAME` and open `sheet.jpg`. Then open the most promising render on its own.
   To put a shipped look on this photo, set `"base": "../looks/soft-film.json"` (path relative to the recipe) and add only the corrections this photo needs.
4. Critique against the checklist in grading.md. Name the worst problem, change the one to three controls that cause it, and `try` again. Expect two to four rounds. Drop a direction that isn't working.
5. Compare the finalist with the original once more. If the original is better anywhere, fix that.
6. `W final PHOTO RECIPE -o out`. Give the user the `.xmp`, the JPEG, and two sentences on what you did and why. Offer the runner-up if it's close.

## A reusable look

1. Get 4 to 8 photos that **differ**: daylight, shade, dusk or night, skin, foliage, and a bright one. Ask for the user's own photos; a look tuned on one photo is a photo edit with a misleading name.
2. Write the look as a `look` recipe.
3. `W try -p PHOTOS... -r LOOK.json -o work/LOOK`. Use photos with sound exposure: a look styles, it doesn't rescue.
4. Judge it on the **worst** photo in the sheet. It must be recognisably the same look on all of them and ugly on none. Fix with softer or narrower controls, not with exposure.
5. Save the recipe in `looks/`, then `W build looks/LOOK.json -o presets`. Tell the user to fix exposure first, then apply the look, and that the Amount slider sets its strength.

Don't recommend LightCraft's Auto (Shift+A) as the first step. In 0.24 it set contrast +68, highlights -66, shadows +52 and vibrance +30 on every photo we tried, varying only exposure, and turned well-exposed JPEGs grey.

## Match a reference image

Open the reference and measure the difference in black level, highlight roll-off, shadow and highlight tint, which colours are muted or shifted. Build that as a look. Copy the treatment, not the reference's exposure or subject colours.

## Reading the measurements

`try` prints lightness (L, 0 to 100) and warnings next to each render. A warning means "look here again": a night photo may be dark, a silhouette may have crushed blacks. Your eyes decide; the numbers stop you from missing clipping in a small render.
