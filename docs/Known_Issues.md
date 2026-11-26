# CAT Regex Protector — Known Issues

Consolidated from documentation work on this project (the `docs/User_Manual.md` and `docs/Code_Documentation.md` passes). Items 1, 2, 3, 4 and 5 are now fixed (marked below); the rest remain — a record to work from, ranked roughly by real-world impact. Items 1–3 and 5–7 were re-checked against the current code (line refs: `RegexAssist.py:829`, `streamlit_app.py:257`, `generate_icon.py:10`). 

---

## Bugs

### 1. Duplicate-check inconsistency between CAT and Generic save paths — ✅ FIXED
**Where:** `RegexAssist.py` — `save_selected_as_custom` vs `save_generic_to_library`; identically in `streamlit_app.py`.

The CAT Tools tab's duplicate check —
```python
if any(rule.pattern == selected_rule.pattern for rule in self.saved_custom_rules)
```
compares against **all** saved rules regardless of `module`. The Generic Regex tab's equivalent check scopes to `r.module == MODULE_GENERIC` only. In practice: saving a CAT-tab rule can be silently blocked ("Custom regex already saved") by a same-pattern rule that actually lives in the *Generic* library — one the CAT tab never even shows you.

No comment or evidence suggests this is deliberate cross-module dedupe; it reads like the CAT-side check was written first and never updated when the Generic tab's module-scoped check was added later. Exists identically in both the desktop and web apps, since each reimplements the same logic independently.

**Suggested fix:** scope the CAT-side check to `r.module == MODULE_CAT`, matching the Generic side.

---

### 2. ICU-plural input mishandled in Generic Regex's "Generate from Segment" — ✅ FIXED
**Where:** `regex_core.py` — `build_contextual_rules`'s `icu_plural` branch; triggered via `RegexAssist.py`/`streamlit_app.py`'s `generate_from_segment`/"Generate from Segment" handlers.

The real ICU-plural algorithm (`build_icu_plural_rules()` / a loaded custom ICU set) only runs because both apps' CAT-tab `generate()` handlers special-case `is_icu_plural_message(text)` **before** calling into `regex_core`. The Generic Regex tab's "Generate from Segment" button skips that pre-check and calls `build_mode_rules(segment, mode)` directly — so pasting ICU-plural-shaped text into the Generic tab's segment box (with mode `generic match`) falls into `build_contextual_rules`'s `icu_plural` branch, which is actually just the markup/tag-shaped logic (opening/closing tag rules), not the ICU algorithm.

**Impact:** a user testing an ICU plural string from the Generic Regex tab gets HTML-tag-shaped rules instead of ICU rules, with no indication anything unusual happened.

**Suggested fix:** either add the same `is_icu_plural_message` pre-check to `generate_from_segment`, or rename/scope the `icu_plural` classification bucket so it's not implicitly promising ICU-specific handling it doesn't provide.

---

### 3. `generate_icon.py` is broken (stale import) — ✅ FIXED
**Where:** `generate_icon.py`, top-level import.

```python
from regex_core import ACCENT_TEAL, BG_APP
```

`regex_core.py` no longer exports flat color constants — colors live in `THEMES["dark"]["accent_teal"]` / `THEMES["dark"]["bg_app"]`. Running `python generate_icon.py` today raises `ImportError` immediately.

Almost certainly leftover from before `regex_core.py` was refactored into the `THEMES` dict. Low real-world impact since `icon.ico`/`favicon.png` are already checked into the repo and rarely need regenerating — but broken all the same.

**Suggested fix:** one-line change to `from regex_core import THEMES`, then reference `THEMES["dark"]["accent_teal"]` / `THEMES["dark"]["bg_app"]`.

---

## Gaps against Kevin's global build conventions

### 4. `build_exe.py` only produces a one-file build — ✅ FIXED
**Where:** `build_exe.py`.

Only ever invokes PyInstaller with `--onefile --windowed` — no branching for a one-dir build or a debug/console-enabled variant, which Kevin's global `CLAUDE.md` convention calls for. No comment explains this as a deliberate choice; reads as simply not built yet. There's no structural blocker — a `--onedir`/debug variant could be added as another `subprocess.run` branch keyed off a CLI arg, following the same pattern already used for icon bundling.

**Resolution:** `build_exe.py` now takes `regular|onefile|onedir|debug` plus `--skip-checks` and `--open` (debug = one-dir build with a console and verbose logging). A `build_manifest.json` and `tools/build_gui.py` (the generic build launcher) were added per the global convention. Debug is a CLI mode, not triggered from an in-app dev-tools option.

### 5. Light theme has contrast/visibility bugs (web app, found during a live UI walkthrough) — ✅ FIXED
**Where:** `streamlit_app.py`'s theme CSS injection (`_inject_theme_css`) combined with `.streamlit/config.toml`.

Switching to Light theme made several labels unreadable or invisible: the inactive tab pill ("CAT Tools" when on the Generic Regex tab) and the "Pattern"/"Sample text" field labels. Observed live in the browser. Doesn't block using the app — fields still function — but the labels disappearing is a real usability bug.

**Likely root cause (traced by code inspection, not yet confirmed in devtools):** `config.toml` fixes the base theme to dark with `textColor = "#f8fafc"` (off-white). `_inject_theme_css` overrides `--text-color` and `.stApp { color }`, but contains **no rules for widget labels or tab text**, and Streamlit's native label/tab styles use the config-time text colour rather than the CSS variable. In light mode those elements stay off-white on an off-white background.

**Suggested fix:** add explicit light/dark colour rules for the affected elements to `_inject_theme_css` (e.g. `[data-testid="stWidgetLabel"] p`, `button[role="tab"]`, `[data-testid="stMarkdownContainer"] p`) using `c['text_main']` / `c['text_muted']`, then confirm in devtools.

---

## Worth knowing but not bugs (naming/behavior easy to misread)

### 6. `build_icu_plural_rules()` is effectively dead code in normal installs
**Where:** `regex_core.py`.

The hardcoded 4-rule ICU fallback only executes if `Plural_form_regex.txt` is missing, unreadable, or parses to zero rules. Since that file ships in the project root and auto-loads at startup, the fallback never actually runs in a normal install. Not a bug — just easy to misread the README's ICU section as describing default behavior when the shipped cheat-sheet is what's actually running.

### 7. "number-only" mode also collapses letters, not just digits
**Where:** `regex_core.py` — `build_mode_rules`, `"number-only"` branch.

Any alphanumeric run (letters, digits, or a mix) becomes `\d+` — not just digit runs, despite the mode's name. This matches the README's documented behavior ("generalizes alphanumeric chunks to `\d+`"), so it's intentional — just a misleading name if you don't already know this going in.
