# Learn a taste from your presets

Preset Wizard can study the presets you made yourself, make new ones that look like yours, and use them for automatic edits. Run it once per computer, and again whenever you've made more presets. It runs on your computer and sends nothing.

## Run it

1. Set up Preset Wizard as the [README](../README.md#set-it-up-on-a-pc) describes and open the window.
2. Click **Learn my taste from my presets**. The folder dialog opens where Lightroom keeps presets, if there is one. Otherwise go to:

   | System | Folder |
   |---|---|
   | Windows | `%APPDATA%\Adobe\CameraRaw\Settings` |
   | macOS | `~/Library/Application Support/Adobe/CameraRaw/Settings` |
   | Presets kept elsewhere | Any folder. Subfolders are read too |

3. Read the message at the bottom. It says how many presets it learned from and what it left out. **If that number looks wrong, see below.**
4. **Edit my way** is now the first choice under Style. Choose photos and compare the results with **Show me four looks**.

To add the new presets to LightCraft's own Presets panel, start LightCraft with the link and click **Add the styles to LightCraft**. They're in the group "My taste".

## Which presets count

Only your own should, so a folder is filtered:

- **Kept:** presets in Lightroom's **User Presets** group, and files without a group.
- **Left out:** every other group. Those are usually downloads.
- **Left out:** four or more numbered presets with the same name ("Pack 01", "Pack 02"...) whose files were written within two minutes. Packs without a group end up in User Presets, and this is how they show. If that would leave nothing, for example because the whole folder was copied, they are kept.

| Problem | Do this |
|---|---|
| Your presets are in groups of their own | Click **Pick presets** and select them. Nothing you pick yourself is filtered |
| Downloads were counted as yours | Use **Pick presets** and select only yours |
| "None of those are in the User Presets group" | The same |

Each run replaces the learned taste. With fewer than ten presets the window calls it a first guess: variations of one style only teach that one style.

## Take it to another computer

Click **Save my taste and styles to a file**. On the other computer click **Pick presets** and choose that file. If the other computer has more of your presets, learn there instead.

The result is in `styles/taste.json` and `styles/styles.json` next to `app.py`. Git ignores that folder. It contains the names of your presets, so keep it out of public places.

## Without the window

Run these in the repo folder. On Windows, write `.venv\Scripts\python` instead of `.venv/bin/python`.

Learn, and see which new presets came out:

```sh
.venv/bin/python .claude/skills/preset-wizard/scripts/wizard.py learn "PRESET FOLDER" -o my-taste.json
```

Use it on photos:

```sh
.venv/bin/python .claude/skills/preset-wizard/scripts/wizard.py auto "PHOTO FOLDER" --taste my-taste.json -o auto/my-taste
```

`auto/my-taste` then has a contact sheet to look at and the presets.

## What it does

1. LightCraft puts every preset on a colour chart, so presets are compared by what they do and not by their sliders. Exposure, white balance and masks are ignored: they belong to one photo.
2. New presets start from what yours have in common, or from a mix of two, and take one step: warmer, cooler, faded, deeper, muted, richer, split or dusk.
3. Dropped: anything too close to a preset you have or to another new one, too far from your range, or that discolours skin or breaks the greys.
4. On a photo, the automatic correction comes first and the new preset goes on top. How bright your presets are shifts the target a little.
