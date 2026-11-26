"""Build a standalone CAT Regex Protector.exe with PyInstaller.

Usage:
    python build_exe.py [regular|onefile|onedir|debug] [--skip-checks] [--open]

Modes:
    regular  windowed one-file exe (default; same as onefile)
    onefile  windowed single exe       -> dist/CAT Regex Protector.exe
    onedir   windowed folder build     -> dist/CAT Regex Protector/ (faster startup)
    debug    one-dir build WITH a console window and verbose PyInstaller/
             runtime logging, for diagnosing crashes -> dist/CAT Regex Protector (debug)/

Flags:
    --skip-checks  don't check for / auto-install PyInstaller
    --open         open the output folder in Explorer when done

custom_regex_rules.json (saved
custom rules) is written next to the exe at runtime; README.md and
Plural_form_regex.txt are bundled read-only inside the exe.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "CAT Regex Protector"
PROJECT_DIR = Path(__file__).resolve().parent
ENTRY_POINT = PROJECT_DIR / "launcher.py"
ICON_PATH = PROJECT_DIR / "icon.ico"

DATA_FILES = ["README.md", "Plural_form_regex.txt"]


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Installing it now...")
        subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)


def build(mode: str = "regular", skip_checks: bool = False, open_output: bool = False) -> None:
    if not skip_checks:
        ensure_pyinstaller()

    debug = mode == "debug"
    onedir = mode in ("onedir", "debug")
    name = f"{APP_NAME} (debug)" if debug else APP_NAME

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(ENTRY_POINT),
        "--name",
        name,
        "--onedir" if onedir else "--onefile",
        "--console" if debug else "--windowed",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(PROJECT_DIR / "dist"),
        "--workpath",
        str(PROJECT_DIR / "build"),
        "--specpath",
        str(PROJECT_DIR),
    ]

    for data_file in DATA_FILES:
        source = PROJECT_DIR / data_file
        if source.exists():
            args += ["--add-data", f"{source};."]
        else:
            print(f"Warning: {data_file} not found next to build_exe.py, skipping.")

    if ICON_PATH.exists():
        args += ["--icon", str(ICON_PATH)]

    if debug:
        args += ["--debug", "all", "--log-level", "DEBUG"]

    subprocess.run(args, check=True, cwd=PROJECT_DIR)

    spec_file = PROJECT_DIR / f"{name}.spec"
    if spec_file.exists():
        spec_file.unlink()

    out = PROJECT_DIR / "dist" / (name if onedir else f"{name}.exe")
    print(f"\nBuild complete: {out}")
    if open_output:
        os.startfile(PROJECT_DIR / "dist")  # type: ignore[attr-defined]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build CAT Regex Protector with PyInstaller.")
    parser.add_argument("mode", nargs="?", default="regular", choices=["regular", "onefile", "onedir", "debug"])
    parser.add_argument("--skip-checks", action="store_true")
    parser.add_argument("--open", action="store_true", dest="open_output")
    cli = parser.parse_args()
    build(cli.mode, cli.skip_checks, cli.open_output)
