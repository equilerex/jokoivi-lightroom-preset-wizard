# CONTEXT — preset-wizard/scripts
updated: 25-12-2026 00:01

## What this is

The engine (`wizard.py`), style learning and set matching (`styles.py`), and the window (`app.py`, `app.html`).

## Why it's built this way

- Results are read back with `develop.controls` after importing a preset instead of parsing `.xmp` here: LightCraft already reads every format, and its reading is the one that counts.
- In a set, every slider's effect is measured once on the reference photo and reused, so a photo needs at most four renders.
- Adding to LightCraft imports a preset, applies it to a virtual copy and deletes it again. It is deleted only if the wizard imported it, since the person may own an identical one.

## Gotchas

- LightCraft reads a preset's radial mask as if the photo were 3:2. `shape_xml` undoes that, so a radial needs the photo's shape.
- A partial set of tone curves is ignored. All four are always written.
- LightCraft refuses an empty preset, and an export never overwrites a file: it picks another name.
- `photo.inspect` returns the bare photo (`source.path`), not wrapped in an object.
- Find OpenCV with a plain `import cv2`. `find_spec` fails while another thread is loading it.
- LightCraft 0.24 applies warmth to JPEGs more strongly than 0.23.
- Windows shortcuts and LightCraft's "Other editor" need a real `.exe` without arguments, which is why `make_exe` exists. Its builder can't handle a name with a space, so the file is renamed after.

## Don't

- Use LightCraft's Auto as a first step. It pushed the same strong contrast and shadows onto every photo tried and turned good JPEGs grey.
- Rely on LightCraft's subject or sky mask without checking that its model is installed.
