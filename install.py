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
    if subprocess.run([str(PY), "-c", "import pip"], capture_output=True).returncode if PY.exists() else True:
        venv.create(ROOT / ".venv", with_pip=True, clear=True)  # missing, or left behind by a Python that is gone
    print("2/3 Image libraries (about 100 MB the first time)", flush=True)
    subprocess.run([str(PY), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(ROOT / "requirements.txt")], check=True)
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
