# CONTEXT — preset-wizard/scripts
updated: 25-12-2026 00:01

## What this is

The engine (`wizard.py`), the basics (`balance.py`), looks that suit a photo (`tailor.py`), subject and sky (`masks.py`), style learning and set matching (`styles.py`), new presets in the person's taste (`taste.py`), the window (`app.py`, `app.html`), and the button that floats over LightCraft (`button.py`).

## Why it's built this way

- Results are read back with `develop.controls` after importing a preset instead of parsing `.xmp` here: LightCraft already reads every format, and its reading is the one that counts.
- In a set, every slider's effect is measured once on the reference photo and reused, so a photo needs at most four renders.
- One solver serves two jobs with different weights: in a set only the key brightness must match, while a photo on its own is pulled toward healthy ranges for every tone.
- Goals are ranges, not targets. A photo already inside them is left alone.
- Subject and sky selections travel as a "Describe" mask that is already filled in. `.xmp` can't hold one, so those presets are `.lcpreset`.
- LightCraft processes are kept and reused for photo after photo (`opened`, `session`, through `lightcraft-cli mcp --headless`). On a laptop with an RTX 3060 the first render of a process took 5 to 18 seconds, because its graphics kernels are prepared each time. After that a raw opens in under a second. `warm_up` starts one before anyone needs it.
- Test renders use `render_preview`, not `app.export`: an export works through the full-size photo, 0.7 seconds against 0.06. Both measure the same.
- New presets are made by trying many candidates on the colour chart and dropping most, because a render of the chart takes a tenth of a second and slider values alone don't tell whether two presets look alike.
- A learned preset's own basics go on top of the photo's correction instead of replacing it.
- Adding to LightCraft imports a preset, applies it to a virtual copy and deletes it again. It is deleted only if the wizard imported it, since the person may own an identical one.

## Gotchas

- LightCraft reads a preset's radial mask as if the photo were 3:2. `shape_xml` undoes that, so a radial needs the photo's shape.
- A partial set of tone curves is ignored. All four are always written.
- `library.select` changes what the person sees selected, so the button adds all copies at the end instead of one by one.
- LightCraft's window runs under Xvfb (`xvfb-run lightcraft --control 7980 FOLDER`), so the button and adding copies can be tested without a desktop.
- LightCraft's "Edit in Other Editor" renders a TIFF on its window's own thread, so it freezes. "Open Original in Other Editor" doesn't. With the "Other editor" setting empty, both use the system's default app for the file type.
- LightCraft builds previews of every photo in view by itself ("Preparing photos in the background"). If it loses the graphics card, it does that on the processor until it's restarted; `lightcraft.log` says so. Don't run speed tests while the user has it open.
- `oklab` keeps its last pictures by file time. Its arrays are read-only.
- LightCraft refuses an empty preset, and an export never overwrites a file: it picks another name.
- `photo.inspect` returns the bare photo (`source.path`), not wrapped in an object.
- Find OpenCV with a plain `import cv2`. `find_spec` fails while another thread is loading it.
- LightCraft 0.24 applies warmth to JPEGs more strongly than 0.23.
- Windows shortcuts and LightCraft's "Other editor" need a real `.exe` without arguments, which is why `make_exe` exists. Its builder can't handle a name with a space, so the file is renamed after.
- The steps in `taste.py` must move the chart about equally far. When the colour steps were weaker than the tone steps, only faded and deeper presets survived.
- File dates say nothing in a copied folder, so `own_files` ignores them when they would rule out everything.
- LightCraft reads a preset's brightness range on another scale than it stores (`stops` in `masks.py`).
- Raising Highlights does nothing near white, so the solver would push it to the limit. It is capped for that reason.
- Judge auto edit changes on photos spoiled on purpose (too dark, bright, flat, hazy) next to the good version. On good photos every version looks fine.

## Don't

- Use LightCraft's Auto as a first step. It pushed the same strong contrast and shadows onto every photo tried and turned good JPEGs grey.
- Rely on LightCraft's subject or sky mask without checking that its model is installed.
