"""Build the desktop app with PyInstaller, for the system it runs on.

PyInstaller can't build for another system: run this on Windows for the
Windows installer and on a Mac for the Mac one. GitHub builds both
(.github/workflows/build.yml).

Windows - run from the project root (or just double-click build.bat):

    .venv\\Scripts\\python.exe build_exe.py

Produces a one-folder (--onedir) build at dist\\TREND Performance Review\\,
then packs it into dist\\installer\\TREND Performance Review Setup.exe with
Inno Setup (installer.iss) when Inno Setup is installed.

Mac - same command (``.venv/bin/python build_exe.py``). Produces
dist/TREND Performance Review.app, then
dist/installer/TREND Performance Review.dmg: the app next to a shortcut to
Applications, for colleagues to drag it across.

Onedir is used instead of onefile because Streamlit's frontend assets are
large and a onefile build would re-extract them into a temp folder on every
launch.
"""

import datetime as dt
import os
import shutil
import subprocess
import sys
import time

import PyInstaller.__main__

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(PROJECT_DIR, "dist")
BUILD_DIR = os.path.join(PROJECT_DIR, "build")
APP_NAME = "TREND Performance Review"
IS_MAC = sys.platform == "darwin"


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
        # On a Mac PyInstaller turns the .ico into the .icns a Mac app needs
        # (with Pillow, which Streamlit already installs).
        "--icon", os.path.join(PROJECT_DIR, "assets", "icon.ico"),
        *(["--osx-bundle-identifier", "local.trend.performance-review"] if IS_MAC else []),
    ])

    if IS_MAC:
        app = os.path.join(DIST_DIR, f"{APP_NAME}.app")
        print(f"\nBuilt: {app}")
        _sign_app(app)
        _build_dmg(app)
    else:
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


def _sign_app(app):
    """Sign the whole app "ad hoc" (no Apple Developer ID). Macs with Apple
    chips refuse to run anything unsigned, and a bundle signed only in parts
    is reported as "damaged" instead of offering Open Anyway."""
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)


def _build_dmg(app):
    out_dir = os.path.join(DIST_DIR, "installer")
    os.makedirs(out_dir, exist_ok=True)
    dmg = os.path.join(out_dir, f"{APP_NAME}.dmg")
    staging = os.path.join(BUILD_DIR, "dmg")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    # ditto, not shutil: it keeps the bundle's symlinks and signature intact.
    subprocess.run(["ditto", app, os.path.join(staging, os.path.basename(app))], check=True)
    os.symlink("/Applications", os.path.join(staging, "Applications"))
    command = ["hdiutil", "create", "-volname", APP_NAME, "-srcfolder", staging,
               "-format", "UDZO", "-ov", dmg]
    # hdiutil now and then fails with "Resource busy" on a fresh machine.
    for attempt in range(3):
        if subprocess.run(command).returncode == 0:
            break
        if attempt == 2:
            raise SystemExit("hdiutil could not make the .dmg")
        time.sleep(5)
    print(f"\nInstaller: {dmg}")


if __name__ == "__main__":
    main()
