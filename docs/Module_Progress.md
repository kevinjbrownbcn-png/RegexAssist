# CAT Regex Protector — Module Progress

Updated: 2026-12-02

| Module | Responsibility | Status |
|---|---|---|
| `regex_core.py` | Regex generation, presets, saved-rule library, themes (no GUI imports) | Working |
| `RegexAssist.py` | Tkinter/ttkbootstrap desktop app: CAT Tools and Generic Regex tabs, theme switcher, footer | Working |
| `streamlit_app.py` | Web version with the same two tabs, theme switcher and footer | Working |
| `file_scanner.py` | File extraction, placeholder detection and TXT report (no GUI imports) | Added; covered by `tests/test_file_scanner.py` |
| `scan_tab.py` | Desktop-only File Scan tab | Added; checked in a rebuilt exe (Save to CAT Library tested headlessly only) |
| `launcher.py` | Exe entry point with a fatal-error dialog | Working |
| `build_exe.py` | PyInstaller build: regular / onefile / onedir / debug | Working; debug build not yet launched |
| `build_manifest.json`, `tools/build_gui.py` | Generic build launcher and its configuration | Added; only `--dry-run` tested |
| `generate_icon.py` | Generates `icon.ico` and `favicon.png` | Import fixed |

## Latest round

- Added the desktop File Scan tab with TXT export.
- Fixed known issues 1-5 (see `Known_Issues.md`).
- Added build modes, the build manifest and the build launcher copy.
