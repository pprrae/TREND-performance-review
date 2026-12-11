"""Build "TREND Performance Review.exe" with PyInstaller.

Run from the project root (or just double-click build.bat):

    .venv\\Scripts\\python.exe build_exe.py

Produces a one-folder (--onedir) build at dist\\TREND Performance Review\\,
then packs it into dist\\installer\\TREND Performance Review Setup.exe with
Inno Setup (installer.iss) when Inno Setup is installed. Onedir is used
instead of onefile because Streamlit's frontend assets are large and a
onefile build would re-extract them into a temp folder on every launch.
"""

import datetime as dt
import os
import shutil
import subprocess

import PyInstaller.__main__

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(PROJECT_DIR, "dist")
BUILD_DIR = os.path.join(PROJECT_DIR, "build")
APP_NAME = "TREND Performance Review"


def main():
    # PyInstaller's build\ cache doesn't reliably notice when an asset
    # referenced only by path (--icon, --add-data) changes on disk, so always
    # do a clean build.
    spec_file = os.path.join(PROJECT_DIR, f"{APP_NAME}.spec")
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    if os.path.exists(spec_file):
        os.remove(spec_file)

    PyInstaller.__main__.run([
        os.path.join(PROJECT_DIR, "launcher.py"),
        "--name", APP_NAME,
        "--onedir",
        "--windowed",  # no console window behind the desktop window
        "--noconfirm",
        "--distpath", DIST_DIR,
        "--workpath", BUILD_DIR,
        "--specpath", PROJECT_DIR,
        "--paths", PROJECT_DIR,
        # Streamlit needs its own package data (frontend assets) plus its
        # importlib metadata (it checks its own version at startup).
        "--collect-all", "streamlit",
        "--copy-metadata", "streamlit",
        # app.py is exec'd by Streamlit at runtime, so PyInstaller never sees
        # its imports, and it must exist as a real file in the bundle.
        "--collect-submodules", "trend_review",
        "--hidden-import", "pandas",
        "--hidden-import", "openpyxl",
        "--hidden-import", "xlrd",
        "--add-data", f"{os.path.join(PROJECT_DIR, 'app.py')}{os.pathsep}.",
        "--icon", os.path.join(PROJECT_DIR, "assets", "icon.ico"),
    ])

    print(f"\nBuilt: {os.path.join(DIST_DIR, APP_NAME)}")
    _build_installer()


def _find_iscc():
    candidates = [
        os.path.join(os.environ.get(var, ""), "Inno Setup 6", "ISCC.exe")
        for var in ("ProgramFiles(x86)", "ProgramFiles")
    ]
    candidates.append(os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"
    ))
    return next((path for path in candidates if os.path.exists(path)), None)


def _build_installer():
    iscc = _find_iscc()
    if iscc is None:
        print("Inno Setup not found - skipped the installer. Install it with: "
              "winget install --id JRSoftware.InnoSetup -e")
        return
    version = dt.date.today().strftime("%Y.%m.%d")
    subprocess.run(
        [iscc, f"/DAppVersion={version}", os.path.join(PROJECT_DIR, "installer.iss")],
        check=True,
    )
    print(f"\nInstaller: {os.path.join(DIST_DIR, 'installer', APP_NAME + ' Setup.exe')}")
    print("Upload that one file - don't zip the app folder (see README).")


if __name__ == "__main__":
    main()
