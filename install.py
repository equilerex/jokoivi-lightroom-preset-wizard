#!/usr/bin/env python3
"""Set up Preset Wizard on this computer. Safe to run again: after moving the folder, or to update.

  python install.py [--no-shortcuts]

Everything goes into this folder (.venv). On Windows it also puts two icons on the desktop.
"""
import os, subprocess, sys, venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT / ".claude" / "skills" / "preset-wizard" / "scripts"
WIN = os.name == "nt"
PY = ROOT / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")


def main():
    if sys.version_info < (3, 10): sys.exit(f"Preset Wizard needs Python 3.10 or newer. This is {sys.version.split()[0]}.")
    print("1/3 Python environment", flush=True)
    if subprocess.run([str(PY), "-c", f"import pip, sys; sys.exit(sys.version_info[:2] != {sys.version_info[:2]})"], capture_output=True).returncode if PY.exists() else True:
        venv.create(ROOT / ".venv", with_pip=True, clear=True)  # missing, from another Python version, or left behind by a Python that is gone
    print("2/3 Image libraries (about 100 MB the first time)", flush=True)
    pip = [str(PY), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    subprocess.run(pip + ["-r", str(ROOT / "requirements.txt")], check=True)
    if subprocess.run(pip + ["-r", str(ROOT / "requirements-masks.txt")]).returncode:
        print(f"\nSubject and sky masks are off: the library that finds them (onnxruntime) couldn't be installed for Python {sys.version.split()[0]}.\n"
              "Everything else works. If that Python is very new, install Python 3.14 as well and run this again with it.\n", flush=True)
    print("3/3 LightCraft", flush=True)
    found = subprocess.run([str(PY), str(SCRIPTS / "wizard.py"), "doctor"], capture_output=True, text=True)
    if found.returncode:
        print("\nLightCraft wasn't found. Install it from https://github.com/storytold/lightcraft/releases, then run this again.\n"
              "If it's installed somewhere unusual, set LIGHTCRAFT_CLI to the full path of lightcraft-cli.")
    else: print("    found " + found.stdout.splitlines()[1])
    if WIN and "--no-shortcuts" not in sys.argv: subprocess.run([str(PY), str(SCRIPTS / "app.py"), "--shortcuts"], check=True)
    if found.returncode: sys.exit(1)
    print("\nReady." + (" Double-click Preset Wizard on your desktop." if WIN else f' Start it with:\n  "{PY}" "{SCRIPTS / "app.py"}"'))


if __name__ == "__main__":
    try: main()
    except subprocess.CalledProcessError as e: sys.exit(f"\nThat step failed (exit code {e.returncode}). The message above says why. Fix it and run this again.")
