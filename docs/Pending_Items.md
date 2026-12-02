# CAT Regex Protector — Pending Items

Updated: 2026-12-02

## To verify
- [x] Click through the File Scan tab in a rebuilt exe (scan, opt-in toggle, copy, export, light theme)
- [ ] Tune File Scan patterns against real sample files
- [ ] Launch the debug build and check the console window and logging
- [ ] Build and open the build launcher (`tools/build_gui.py`)
- [ ] Visual check of the Streamlit light theme

## Possible improvements
- [ ] File Scan: DOCX / XLSX support
- [ ] Offer debug build from an in-app "dev tools" option (currently CLI / launcher only)
- [ ] Generic "Generate from Segment" uses only the first built-in ICU rule; consider the loaded custom ICU set
- [ ] Known issue 6: clarify in the README that the shipped cheat sheet replaces the built-in ICU rules
- [ ] Known issue 7: consider renaming "number-only" mode
