# ARCHITECTURE
<!-- What Preset Wizard is for and why it is shaped this way. Static: changed only when goals, structure or key decisions change. Maintained with the paper trail. -->

## Goal

An editing assistant for LightCraft (Lightroom-compatible) that makes artistic presets and balanced edits for a photographer who doesn't want to know how it works. Copying or applying existing presets is not the point: LightCraft does that itself. Every feature has to serve one of these four parts.

| Part | What it does | Done when |
|---|---|---|
| 1. Create | Makes a new artistic preset, or changes an existing one, from what the person asks for in their own words ("quiet, cold, a bit faded") | They type a request in the window, see it on their own photo, ask for changes, and save it |
| 2. Auto edit | Sets the basics for each photo: exposure, contrast, highlights, shadows, whites, blacks, vibrance, plus the light on subject, face and sky | A mixed folder comes out balanced without anyone touching a slider |
| 3. Learn | Studies the person's existing presets to find their taste, then uses it to create **new** presets and to steer the auto edit when they give no direction | A new preset looks like theirs without being a copy of one, and auto edits lean their way |
| 4. Window | One simple window ties 1 to 3 together | No terminal, no settings to understand, no jargon |

### Rules that follow from it

- Results are presets and automatic edits, not hand edits made one by one.
- A preset is only handed over after it has been rendered and looked at or measured. Guessed slider values are what made the first version of this project bad.
- A reusable preset carries style only. Exposure and white balance belong to one photo.
- Most edits should treat subject, face and sky separately. If the preset or photo already has such a mask, keep that one and don't add a second.
- The usual way of working is: edit one photo of a set for style, carry the style to the rest, adjust the basics per photo. The set mode exists for this and is a use of part 2, not a goal of its own.
- Originals are never changed. Edits go into LightCraft as virtual copies.
- Photos, learned styles and presets stay on the person's computer and out of this public repo. Anything sent to an AI service happens only when they ask for it.
- It has to install and run on a new PC from the README alone.

## Shape

`wizard.py` is the engine: recipe (JSON) to `.xmp`, render, measure, correct. `styles.py` reads presets and matches sets. `taste.py` makes new presets from the person's own. `tailor.py` finds the looks that suit one photo. `app.py` with `app.html` is the window. `button.py` is one click for the photos selected in LightCraft. `SKILL.md` lets Claude Code drive the same engine, which today is the only way to do part 1.

- **LightCraft renders everything.** Presets are judged with the engine that will show them, through `lightcraft-cli`. No second renderer to keep in step.
- **Looks are chosen by trying them on the photo.** Fixed looks chosen by a rule gave every dark photo the same four. The measurements only rule out what is broken and rank the rest. Taste stays with the person.
- **Correction is a loop, not a formula.** Render, measure, adjust, up to a few rounds. That also absorbs differences between LightCraft versions.
- **The window is a local web page in its own program**, because LightCraft has no plug-in system. It talks to a running LightCraft through the control port (`--control 7980`). LightCraft's agent link was the alternative, but it is off by default and its settings page is unfinished. The Auto edit button (`button.py`) floats over LightCraft for the same reason. A modified LightCraft with a real button would have to be rebuilt for every release.
- **Styles are compared by what they do to a colour chart**, not by slider values: different sliders can give the same look.
- **Only the person's own presets teach the taste.** That means the User Presets group, minus numbered series imported in one go. Downloads are mostly things they tried and dropped.
- **`install.py` owns setup** on every system, prefers Python versions the libraries support over the newest one, and GitHub runs it once per pull request, on Windows. macOS and Linux aren't checked automatically.

Mask detection: [decision 001](plans/decisions/001-where-subject-face-and-sky-masks-come-from.md).
