# CAT Regex Protector — Code Documentation

Internals reference for future-Kevin. This is not a setup guide (see `README.md`)
and not an end-user behavior guide (see `docs/User_Manual.md`) — both of those
are thorough and current, so this document assumes you've skimmed them and
focuses purely on *how the code is built and why*.

---

## 1. Architecture overview

Three files matter at the "entry point" level, plus one shared logic module:

```
regex_core.py        <-- all regex-generation logic, data models, JSON I/O, theme constants
                          (NO gui/tkinter/streamlit imports — must import cleanly headless)
        ^                        ^
        |                        |
RegexAssist.py           streamlit_app.py
(Tkinter + ttkbootstrap)  (Streamlit)
        ^
        |
launcher.py  <-- PyInstaller entry point, wraps RegexAssist.main() in a try/except
                 so a --windowed build doesn't fail silently
        ^
        |
build_exe.py  <-- invokes PyInstaller against launcher.py, one-file mode only
```

`generate_icon.py` is a standalone, run-once utility (not part of the app's
runtime dependency graph) that also imports from `regex_core.py` — see §2.6,
it is currently broken.

**Dependency direction is strictly one-way**: both UI layers import from
`regex_core.py`; `regex_core.py` imports nothing from either UI module. This
is the load-bearing structural fact of the whole codebase — it's what lets
`streamlit_app.py` run on Streamlit Cloud (no `tkinter`/`ttkbootstrap`
available there) while `RegexAssist.py` runs as a normal desktop Tk app, both
generating byte-identical regex output because they call the exact same
functions. The module's own docstring states this explicitly:

```python
"""Regex-building logic shared by the Tkinter desktop app (RegexAssist.py) and
the Streamlit web app (streamlit_app.py). No GUI toolkit imports here — this
module must stay importable in minimal/headless environments (e.g. Streamlit
Cloud, which does not have Tk installed).
"""
```

**Data flow** for the common case (CAT Tools tab, "generate" click):

1. UI reads the raw text field + selected mode.
2. UI calls into `regex_core`: either `build_mode_rules(text, mode)`, or (for
   the ICU-plural special case) `build_icu_plural_rules()` / a previously
   loaded custom ICU rule list, or `rules_for_module(...)` for "custom regex"
   mode.
3. `regex_core` returns a plain list of `RegexRule` (or `SavedRegex`) dataclass
   instances — no UI state involved.
4. The UI renders the list (Tkinter `Listbox` vs Streamlit `st.radio`), lets
   the user pick one, and displays `.pattern` / `.purpose`.
5. "Save as custom" wraps the chosen `RegexRule` into a new `SavedRegex` and
   appends it to `self.saved_custom_rules` (or `st.session_state.saved_custom_rules`),
   then calls `save_custom_rules(...)` to flush the whole list back to
   `custom_regex_rules.json`.

Both UIs re-implement the same interaction/state logic independently (there's
no shared "controller" layer above `regex_core.py`) — see §3 for why that
duplication exists and where it has already caused drift.

Persistence is filesystem-based JSON, resolved relative to the app's own
directory (see §4.1) — there is no database, no network calls, and no
external services anywhere in this codebase.

---

## 2. Module-by-module breakdown

### 2.1 `regex_core.py` — shared logic (the core of the app)

This is the only module with real algorithmic complexity. Everything else is
UI plumbing around it.

**Data models**

- `RegexRule` (name, pattern, purpose) — the ephemeral output of a generator
  call. Never persisted directly.
- `SavedRegex` (name, pattern, purpose, module, status, note,
  flagged_samples) — a *library* entry. The docstring explains the split
  plainly: "Distinct from `RegexRule` ... because it carries library-management
  state that generated rules never need." `module` is `"cat"` or `"generic"`
  (see `MODULE_CAT`/`MODULE_GENERIC`); `status` is `"working"` or `"flagged"`.
  `is_flagged_for(sample)` does an **exact string match** against
  `flagged_samples` — flagging is per-exact-input-text, not "this pattern is
  broken in general." That's a deliberate scope: a rule can work for most
  inputs and be excluded only for the one sample it failed on.

**Theme constants** — `THEMES` is a dict of two palettes (`dark`/`light`),
each a flat dict of named hex colors. `FONT_FAMILY` (CSS stack, for
Streamlit) and `FONT_FAMILY_TK` (`"Segoe UI"`, a single concrete family) are
kept as two separate constants because — per the inline comment — "Tkinter
needs a single concrete family, not a CSS stack." `status_colors(theme)`
just remaps the palette into `{default, success, warning, error}` for
status-bar coloring; trivial but shared so both UIs' status message color
logic stays in sync.

**Custom ICU rule file parsing** (`parse_custom_rule_line`,
`load_custom_rules_from_path`, `parse_custom_rules_from_text`)

`parse_custom_rule_line(line, index)` supports three line formats, checked in
this order:
1. Pipe-delimited: `name|pattern|purpose` (purpose optional) — split on `|`,
   used if there are ≥2 parts.
2. Dash-separated: `pattern - purpose` — split on the *first* `" - "`.
3. Bare pattern — the whole line is the regex, given an auto-generated name
   `"Custom ICU rule {index}"`.

Blank lines and lines starting with `#` are skipped. `index` isn't the raw
line number — it's `len(parsed_rules) + 1`, i.e. a 1-based counter of *rules
actually kept so far*, so skipped/comment lines don't create gaps in the
auto-generated names.

`load_custom_rules_from_path` reads a file, `parse_custom_rules_from_text`
parses an in-memory string (used by the Streamlit uploader, which never gets
a filesystem path for the uploaded file).

**Saved-rule library I/O** (`load_saved_custom_rules`, `save_custom_rules`)

`load_saved_custom_rules` is defensive: catches `OSError`/`JSONDecodeError`
and returns `[]` rather than raising (first run / missing file / corrupted
file all degrade to "empty library" instead of crashing either app).
Per-field validation happens on every item: `module` falls back to
`MODULE_CAT` if missing or not a recognized value, with the comment
explaining exactly why: rules saved before the Generic Regex tab existed
have no `module` key at all, and they were always CAT saves, so that's the
correct default, not just an arbitrary one. `status` falls back to
`STATUS_WORKING` under the same "unknown/missing → safe default" pattern.

`save_custom_rules` writes the *entire* list back out every time (no partial
updates) and returns a bool rather than raising, so callers can roll back an
in-memory change on write failure (both UIs do this — see §2.2/§2.3, e.g.
`self.saved_custom_rules.pop()` on failure).

`rules_for_module(rules, module, exclude_sample)` is the one-line function
behind "don't propose this again for the same text": filters to the given
module and drops anything `is_flagged_for(exclude_sample)`. This is reused
identically by CAT Tools' "custom regex" mode and Generic Regex's library
picker.

**Input classification and CAT-tab "generic match" generation**

This is the most intricate part of the file. Walkthrough:

`classify_input(text)` buckets the trimmed input into one of five categories,
checked **in this priority order** (first match wins):
1. `icu_plural` — via `is_icu_plural_message`: `^\s*\{\s*[A-Za-z_]\w*\s*,\s*plural\s*,` (case-insensitive).
2. `markup` — any `<...>` substring anywhere (`re.search`, not anchored).
3. `brace_placeholders` — any `{...}` substring (no nested braces allowed inside).
4. `printf` — a `%s`/`%d`/`%1$s`-style token anywhere.
5. `generic_text` — none of the above matched.

`build_contextual_rules(text)` dispatches on that classification:

- **`markup` or `icu_plural`** → builds a generic opening-tag rule
  (`<[^/]*?>`) and closing-tag rule (`</[^>]+>`), then tries
  `build_specific_tag_rule` (only fires if the *entire* trimmed input is a
  single tag like `<b>` via `re.fullmatch` — inserted at index 1 if present),
  then appends any delimiter rules (brackets/braces/quotes) and special
  token rules (see below) that aren't already covered, then dedupes.

  **Note on `icu_plural` here**: this branch treats ICU-plural text exactly
  like markup — it does **not** call `build_icu_plural_rules()` or do
  anything ICU-specific. The actual ICU-specific 4-rule handling lives
  entirely in the *caller* (see §2.2/§2.3's `generate()`), which
  special-cases `is_icu_plural_message(text)` *before* ever calling
  `build_mode_rules`/`build_contextual_rules`, for `"generic match"` mode on
  the CAT Tools tab only. That means this `icu_plural` branch inside
  `build_contextual_rules` is only actually reached via a path that skips the
  ICU special-casing — concretely, the Generic Regex tab's "Generate from
  Segment" button calls `build_mode_rules(segment, mode)` directly with no
  ICU pre-check. So pasting an ICU plural string into the Generic Regex
  segment box with mode `generic match` produces generic HTML-tag-shaped
  rules (plus a curly-brace delimiter rule), not the ICU plural algorithm —
  which is a real behavioral quirk worth knowing if you ever wire "Generate
  from Segment" more tightly to the CAT tab's logic.

- **`brace_placeholders`** → a placeholder rule (`\{[^{}]+\}`) plus a looser
  "ICU-like token start" rule (`\{\s*[A-Za-z_]\w*\s*,\s*[a-zA-Z]+\s*,` — note
  this only matches the *header*, not a full ICU block; it exists to flag
  ICU-shaped content that didn't hit the stricter `is_icu_plural_message`
  check), plus delimiters and special tokens.

- **`printf`** → the printf placeholder rule plus delimiters/special tokens.

- **`generic_text`** → falls back to delimiter rules if any exist, else
  special-token rules if any exist, else a single catch-all `\S+` rule so the
  function never returns an empty list.

`build_delimiter_generic_rules` and `build_special_token_rules` are both pure
"does this substring appear anywhere → append a canned rule" scanners
(brackets/parens/braces/angle-brackets/quotes for the former; `$[...]`,
`${...}`, indexed printf `%1$d`, self-closing tags, literal `\n` for the
latter). Nothing algorithmic here, just an ordered checklist.

`dedupe_rules` dedupes by `pattern` string only (first occurrence wins,
order preserved) — two rules with different names/purposes but the same
regex collapse into one.

**`build_mode_rules(text, mode)`** — the single entry point both UIs actually
call for CAT-tab generation (aside from the ICU/custom-regex special cases
handled by the caller):

- `"exact match"` → `re.escape(text)`, one rule.
- `"word-only"` → tokenizes with `re.findall(r"[A-Za-z\s]+|.", text)`. Each
  token that's *entirely* letters/whitespace becomes the fixed fragment
  `([A-Za-z]+\s*)+` (repeatable word+space group); every other token
  (digits, punctuation) is `re.escape`d and kept literal. This means digits
  are **not** generalized in this mode — matches the README's description
  ("preserves punctuation exactly, generalizes alphabetic chunks").
- `"number-only"` → same tokenization shape but over `[A-Za-z0-9]+|.`, and
  *any* alphanumeric run (letters, digits, or a mix) becomes `\d+`.
  **This is worth flagging explicitly**: despite the mode's name, a
  pure-letter run like `"abc"` is also collapsed to `\d+` here, not left
  alone — because the tokenizer's "is this an alnum run" check
  (`re.fullmatch(r"[A-Za-z0-9]+", token)`) is trivially true for anything
  the same `[A-Za-z0-9]+` regex already grouped into a token. This matches
  what the README documents ("generalizes alphanumeric chunks to `\d+`"),
  so it's intentional, not a bug — but the name "number-only" is misleading
  if you don't already know this.
- anything else (i.e. `"generic match"`, and any mode string that isn't one
  of the three above) → `build_contextual_rules(text)`.

**ICU plural handling** — `is_icu_plural_message` is the header-detection
regex used both by `classify_input` and directly by both UI `generate()`
handlers to short-circuit into ICU-specific behavior.
`build_icu_plural_rules()` returns exactly four hardcoded, order-dependent
`RegexRule`s (opening string / internal separator / stray `}` / stray `{`),
matching the first four lines of `Plural_form_regex.txt` verbatim. **Default
behavior nuance**: because `Plural_form_regex.txt` ships in the project root
and is auto-loaded into `custom_icu_rules` at startup by both apps (see
§2.2/§2.3), `build_icu_plural_rules()` is effectively dead in a normal
install — the caller's logic is `list(custom_icu_rules) if custom_icu_rules
else build_icu_plural_rules()`, and `custom_icu_rules` is non-empty from
first launch onward. The hardcoded function only actually executes if that
file is deleted, unreadable, or produces zero parsed rules. This is
documented (if tersely) in the README's ICU section ("...or the default
cheat-sheet path...replaces these four built-in rules"), but it's easy to
miss that this is the *default* state, not an opt-in.

**Generic (non-CAT) regex** — `GENERIC_PRESETS` is a static list of 14 canned
`RegexRule`s for whole-text matching (email, URL, IPv4, dates, time, phone,
hex color, whole line, paragraph, quoted string/block, HTML tag+content,
trailing whitespace). `find_matches(pattern, text)` compiles with
`re.MULTILINE` only (not `DOTALL`) and returns all `finditer` matches,
raising `re.error` straight through so callers can surface Python's own
message to the user. Because `DOTALL` isn't set, presets that need to span
multiple lines (the two "Quoted...multi-line" presets, "Paragraph") use
`[\s\S]` in the pattern itself instead of relying on a dot-matches-all flag —
a deliberate choice so that `.` still means "not newline" for every other
preset/generated rule sharing the same compile call, while a specific
preset can still opt into multi-line matching per-pattern.

### 2.2 `RegexAssist.py` — Tkinter desktop app

Single `RegexApp` class built entirely in `__init__` (~250 lines of widget
setup) plus one method per user action. No MVC-style separation — widget
construction, event binding, and business logic (calls into `regex_core`)
are interleaved directly in the same class, which is fine at this size but
means any new feature needs its own instance vars stashed onto `self`
(pattern used throughout, e.g. `self.rules`, `self.custom_icu_rules`,
`self.saved_custom_rules`, `self.generic_loaded_saved_rule`).

**Path resolution** — `_app_dir()` vs `_resource_dir()` is the key thing to
understand before touching any file I/O here:
- `_app_dir()` → directory next to the running `.exe` (or the script, when
  not frozen). Used for anything that must be **written** and survive
  between runs: `custom_regex_rules.json`, `theme_prefs.json`.
- `_resource_dir()` → PyInstaller's `sys._MEIPASS` temp-extraction dir when
  frozen, else the script directory. Used for **read-only bundled**
  resources: `Plural_form_regex.txt`, `README.md`.

This split exists because a PyInstaller `--onefile` build unpacks bundled
data files to a throwaway temp directory at startup — writing there would
silently vanish on the next launch, and reading from the exe's own directory
for a *bundled* file wouldn't work at all (the exe is a single opaque
binary, not a folder containing `Plural_form_regex.txt`).

**Theme handling** — `load_theme_pref()`/`save_theme_pref()` do simple
JSON read/write against `THEME_PREFS_PATH` (in `_app_dir()`), defaulting to
`DEFAULT_THEME` on any failure. `_configure_style()` registers two
`ttkbootstrap` `ThemeDefinition`s (one per palette in `THEMES`) mapping the
shared hex colors onto `ttkbootstrap`'s color-role vocabulary
(`primary`/`secondary`/`success`/`info`/`warning`/`danger`/etc.). Note
`ttkbootstrap`'s `info` role is mapped to `accent_purple` here — an
arbitrary but consistent choice since ttkbootstrap doesn't have a
built-in "purple" role. `_apply_theme()` then does two things: switches the
registered ttk theme, and manually reconfigures a handful of raw `tk` widgets
(`self.rule_list`, `self.details`, `self.generic_sample_text`, the two
separator `Frame`s) that ttkbootstrap's styling doesn't reach because they're
plain Tk widgets, not `ttk` ones (Tkinter `Listbox`/`Text`/`Frame` predate
the modern themed-widget set and don't take a `style=`).

**Window sizing** — the comment at the end of `__init__` explains itself
well: `root.geometry()` is set from `winfo_reqwidth()`/`reqheight()` *after*
`update_idletasks()`, rather than a hardcoded constant, because "the action
button row silently overflows a too-small fixed window since Tk doesn't wrap
it." Worth remembering if you add more buttons to `action_frame` — the
window will just grow to fit; you don't need to hand-tune a size.

**`generate()`** is the central dispatch for the CAT Tools tab: handles the
three special cases (`"custom regex"` mode via `rules_for_module`, ICU-plural
input under `"generic match"`, everything else via `build_mode_rules`) before
populating `self.rule_list`.

**Custom rule save/delete/flag** (`save_selected_as_custom`,
`delete_selected_custom`, `toggle_flag_selected_custom`) all follow the same
pattern: mutate `self.saved_custom_rules` in memory first, call
`save_custom_rules(...)`, and roll back the in-memory mutation if the write
fails. One thing to note: `save_selected_as_custom`'s duplicate check —
`if any(rule.pattern == selected_rule.pattern for rule in
self.saved_custom_rules)` — checks against **all** saved rules regardless of
`module`, whereas the Generic tab's equivalent (`save_generic_to_library`)
scopes the same check to `r.module == MODULE_GENERIC`. In practice this means
saving a CAT-tab rule can be silently blocked ("Custom regex already saved")
by a same-pattern rule that actually lives in the *Generic* library, which
the CAT tab never shows you — a real inconsistency between the two save
paths, not an intentional cross-module dedupe (there's no comment or
evidence suggesting it's deliberate; it reads like the CAT-side check was
written first and never updated when the Generic tab/its module-scoped
check were added).

`delete_selected_custom` has a comment worth keeping in mind if you ever
refactor rule storage: `self.rules` (the currently-displayed list) is a
*filtered* view of `self.saved_custom_rules` in `"custom regex"` mode
(filtered by module + not-flagged-for-current-input via `rules_for_module`),
so the code deliberately maps the listbox selection back to the actual
object (`self.saved_custom_rules.index(target)`) rather than indexing the
master list by the same position.

**Generic Regex tab** (`_build_generic_tab` and its handlers) mirrors the
same save/load/flag/delete pattern against `MODULE_GENERIC` instead, plus
preset loading and "generate from segment" (which calls `build_mode_rules`
directly — see the `icu_plural` caveat in §2.1).

### 2.3 `streamlit_app.py` — Streamlit web app

Functionally a parallel reimplementation of `RegexAssist.py`'s logic against
Streamlit's rerun-based model rather than a thin wrapper — there's no shared
"app controller"; each UI owns its own copy of the interaction logic and
both call into the same `regex_core` functions. Concretely this means:

- All mutable state lives in `st.session_state` (`theme`, `rules`,
  `custom_icu_rules`, `saved_custom_rules`, plus the Generic tab's
  `generic_pattern`/`generic_purpose`/`generic_loaded_saved_name`),
  initialized once with the `if "x" not in st.session_state` guard pattern
  Streamlit apps need to avoid resetting state on every rerun.
- Every button handler that changes state ends with `st.rerun()` to force
  Streamlit to redraw with the new session state immediately (otherwise the
  UI would lag one interaction behind, which is a standard Streamlit
  gotcha, not specific to this app).
- The CAT tab's "custom regex library" `st.expander` renders **all** saved
  CAT rules unconditionally with per-row widgets keyed by list index
  (`key=f"cat_note_{idx}"` etc.) — this only works correctly because
  Streamlit's key-based widget identity ties each note/button back to a
  stable position; if rules were ever reordered or filtered differently
  between reruns, these keys would silently point at the wrong row.

**Theme CSS injection** (`_inject_theme_css`) hand-writes a `<style>` block
overriding Streamlit's default component chrome (inputs, buttons, popovers,
file uploader, code blocks) to match `THEMES[theme]`, plus a
`.catregex-footer` class used only by the hand-built footer at the bottom of
the file. This is necessary because Streamlit's built-in `[theme]` section
in `.streamlit/config.toml` only sets the *initial* theme (see §4.3) — it
has no supported runtime API for switching themes from within a running
app, so the in-app light/dark toggle has to fight the rendered DOM with CSS
overrides instead of a native theme switch.

**Highlighting matches** (`_render_highlighted_html`) manually walks
`re.Match` objects and HTML-escapes each non-matched slice plus wraps each
matched slice in a `<mark>`, then renders via `st.markdown(...,
unsafe_allow_html=True)`. This exists because Streamlit has no built-in
"highlight substrings in a text block" widget — it's a small hand-rolled
diff-and-wrap loop, not calling into `regex_core` for this part (the
desktop app instead uses `tk.Text` tag ranges for the same effect — the two
UIs solve the same problem with completely different rendering mechanisms
because their widget toolkits offer nothing comparable).

**README tab** reads the local `README.md` (via `README_PATH`) and renders
it inline with `st.markdown` inside an `st.expander`; the footer's actual
README *link*, however, points to `GITHUB_README_URL` (a GitHub blob URL),
not the local expander — reasonable, since the footer's job is an external
shareable link, while the expander is for convenience when running locally.

**No `_app_dir()`/`_resource_dir()` split here** (unlike the desktop app) —
`streamlit_app.py` is never bundled by PyInstaller, so `os.path.dirname(__file__)`
is correct for both reading bundled-style resources and writing the shared
JSON files.

### 2.4 `launcher.py` — PyInstaller entry point

Tiny wrapper: calls `RegexAssist.main()` inside a `try/except Exception`,
and on any exception, spins up a throwaway hidden root window
(`root.withdraw()`) just so `messagebox.showerror` has a parent to attach
to, then `sys.exit(1)`. The docstring states the reason directly: a
`--windowed` PyInstaller build has no console, so an unhandled exception
during startup would otherwise fail with zero visible feedback — the user
would just see the exe flash and vanish. This is the *only* reason
`launcher.py` exists as a separate file from `RegexAssist.py`; `build_exe.py`
points PyInstaller at `launcher.py`, not `RegexAssist.py`, specifically to
get this safety net.

### 2.5 `build_exe.py` — PyInstaller build script

Straightforward `subprocess.run([...pyinstaller args...])` wrapper. Notable
specifics:
- `ensure_pyinstaller()` lazily `pip install`s PyInstaller if missing, so the
  script is runnable without a manual pre-install step.
- `--add-data f"{source};."` bundles `README.md` and `Plural_form_regex.txt`
  into the exe root (Windows path separator `;` is hardcoded — this script
  is Windows-only as written; the equivalent on macOS/Linux would need `:`).
- Only ever builds `--onefile --windowed`; there's no flag/mode switch for
  one-dir or a debug (console-enabled) variant. `docs/User_Manual.md`
  already flags this gap explicitly ("as of this manual, `build_exe.py`
  only produces the one-file build — no separate one-dir or debug variants
  yet") — worth knowing if you're the one who eventually adds them, since
  as of now this file has none of that branching to build on top of.
- Cleans up the generated `.spec` file after a successful build so repeat
  builds don't accumulate stale spec files in the project root.

### 2.6 `generate_icon.py` — icon/favicon generator (standalone, run-once)

Draws a rounded-rectangle "shield" shape with a checkmark using Pillow, and
saves both `icon.ico` (multi-resolution, for `build_exe.py`'s `--icon` flag)
and `favicon.png` (for Streamlit's `page_icon`). The checkmark comment is a
genuine piece of design rationale: "Bold checkmark — stays legible even
downsized to a 16px favicon, unlike fine text glyphs" — i.e. it avoids
letterforms specifically because they'd blur into mush at favicon size.

**This script is currently broken.** It does:

```python
from regex_core import ACCENT_TEAL, BG_APP
```

but `regex_core.py` has no such module-level names — colors now live inside
the `THEMES["dark"]["accent_teal"]` / `THEMES["dark"]["bg_app"]` dict
structure (see §2.1). Running `python generate_icon.py` today raises
`ImportError` immediately. This is almost certainly leftover from a time
when `regex_core.py` exposed flat color constants directly, before it was
refactored into the `THEMES` dict (the shape of the still-correct
`_hex_to_rgba` helper and the rest of the drawing logic is unaffected — only
the two import names are stale). Since `icon.ico`/`favicon.png` are already
checked into the repo and rarely need regenerating, this breakage has
presumably gone unnoticed. Fix, if/when needed, is a one-line import change
to `from regex_core import THEMES` and `THEMES["dark"]["accent_teal"]` /
`THEMES["dark"]["bg_app"]`.

### 2.7 `Plural_form_regex.txt` — default ICU cheat sheet

Plain-text, one rule per line, parsed by `parse_custom_rule_line` (§2.1).
The first four lines are the exact same three patterns/order as
`build_icu_plural_rules()`'s hardcoded fallback (opening string, internal
separator, stray `}`, stray `{`), each annotated with a `"MUST BE ADDED
{FIRST,SECOND,THIRD}"`-style ordering note in the purpose text — i.e. this
file's top section is a superset that's meant to *match* the hardcoded
default before extending it. The remaining ~30 lines are a broader grab-bag
of CAT-tool-era ICU/HTML/printf patterns (self-closing tags, HTML entities,
`.NET`-style `%1` placeholders, `%(name)s` Python-style placeholders, etc.)
collected as a practical reference/starting point, not all mutually
exclusive or meant to be used together verbatim — several lines are near
duplicates of each other with slightly different brace-nesting assumptions
(e.g. lines 10–13 vs. 24–27), consistent with this being a hand-accumulated
cheat sheet rather than a generated or de-duplicated rule set.

---

## 3. Design rationale

Evidence-backed rationale (from comments/docstrings) has been folded into
§2 next to the relevant code, rather than repeated here. This section covers
the few remaining choices worth calling out at a higher level, and is
explicit about what's evidenced vs. guessed.

**Why one `regex_core.py` instead of a package per concern (models,
parsing, generation, persistence all in one file)?** No comment addresses
this directly. Given the project's overall size (a handful of files, no
`src/` layout, no test suite), a plausible guess is that splitting further
would add import-path overhead without a corresponding benefit at this
scale — the file is ~590 lines and each concern (models / rule generation /
custom-rule I/O / theme constants) is already clearly delimited by section
comments (`# --- Generic (non-CAT-tool) regex ---`) inside the single file.
Labeled as a guess, not a documented reason.

**Why is business logic duplicated between `RegexAssist.py` and
`streamlit_app.py` instead of factoring the save/load/flag/delete workflow
into `regex_core.py` too?** Structural evidence points to a specific reason:
`regex_core.py`'s pure functions (`rules_for_module`, `save_custom_rules`,
etc.) operate on plain lists/dataclasses with no notion of *which UI's
state model is calling them* — Tkinter state lives on `self` attributes of a
long-lived object, Streamlit state lives in `st.session_state` and is
re-read every rerun. A shared "controller" would need to abstract over both,
and the two UI files instead just call the same low-level functions and
manage their own state/rerender loop independently. This is a reasonable
trade at this scale, but it's also *why* the duplicate-check inconsistency
in §2.2 (CAT save checks all modules, Generic save checks its own module
only) was able to happen and go unnoticed — the same bug would need fixing
in two places, and only one of the two logic copies has been touched since
they diverged.

**Why does the desktop app persist theme to disk but the web app only to
session state?** This is explained directly in the README/User Manual (not
a gap you need to infer): a Tkinter desktop process has a stable
"next to the exe" location to write to across runs; a Streamlit server
process serves many independent browser sessions and has no single
per-user disk location to persist to without adding real user accounts/a
database — session state is the correct-for-the-medium equivalent, and the
docs already set that expectation for end users.

**Why `--onefile` only in `build_exe.py`, with no one-dir/debug modes?**
No comment explains this either, and it's already flagged as an open gap in
`docs/User_Manual.md`. Likely just not built yet rather than a deliberate
rejection — there's no structural reason a `--onedir` or console-enabled
debug variant couldn't be added as another `subprocess.run` branch keyed off
a CLI arg, following the same pattern already used for icon bundling.

---

## 4. Cross-cutting concerns

### 4.1 Shared JSON-file persistence

Two runtime-created JSON files, both resolved as siblings of the *running
app* (exe or script), read/written by both UIs identically:

- **`custom_regex_rules.json`** — a JSON array of `SavedRegex.as_dict()`
  objects: `{name, pattern, purpose, module, status, note, flagged_samples}`.
  Written wholesale on every mutation (`save_custom_rules` has no diffing/
  partial-write path — every save/delete/flag rewrites the entire file).
  Loaded once at process/session start via `load_saved_custom_rules`, which
  tolerates a missing or corrupt file (returns `[]`) and back-fills
  missing/invalid `module`/`status` fields for backward compatibility with
  files saved before the Generic Regex tab or the flagging feature existed.
  This is the file that makes the desktop and web apps share state "for
  free" when run from the same folder — there's no explicit sync mechanism,
  it's just the same path read by both.
- **`theme_prefs.json`** — `{"theme": "dark"|"light"}`, desktop-only (see
  §3). Read once at `RegexApp.__init__`, written on every theme switch.

Both are explicitly gitignored (`custom_regex_rules.json`,
`theme_prefs.json` in `.gitignore`) as user-local runtime data, not source.

### 4.2 CAT/Generic module tagging

Every `SavedRegex` carries a `module` field (`"cat"` or `"generic"`) that
partitions one physical file into two logical libraries. There is no
separate storage per tab — `rules_for_module()` is the only thing enforcing
the separation, applied identically by both tabs' "which saved rules do I
show" logic. The backward-compatibility default (`module` missing → assume
`"cat"`, because the Generic tab didn't exist when older files were written)
is the one place this tagging scheme's history is explicitly documented in
a comment — see §2.1.

### 4.3 Theme handling

Palette values live in exactly one place — `regex_core.THEMES` — and every
other theme-aware piece of code (ttkbootstrap `ThemeDefinition`s in
`RegexAssist.py`, injected CSS in `streamlit_app.py`, `.streamlit/config.toml`'s
static `[theme]` block, `generate_icon.py`'s color pull) is meant to derive
from it, though `.streamlit/config.toml` and `generate_icon.py` currently
hardcode the dark palette's hex values directly rather than importing them
— `config.toml` necessarily so (Streamlit reads it before any Python runs,
so it can't import from `regex_core.py`), `generate_icon.py`'s import is
just broken (§2.6). If the palette ever changes, `config.toml`'s hardcoded
values need updating by hand alongside `regex_core.THEMES` — there's no
single source of truth enforced at build time.

### 4.4 Error handling patterns

Consistent conventions across the codebase:
- File I/O in `regex_core.py` never raises past its own boundary for
  *expected* failure modes (missing file, corrupt JSON) — functions return
  empty lists / `False` instead, and callers branch on that return value.
  `re.error` from an actually-invalid regex is the one exception that's
  allowed to propagate out of `find_matches`, specifically so the two UIs
  can show Python's own error text to the user rather than a generic
  "something went wrong."
- Both UIs follow a "mutate in memory, attempt to persist, roll back the
  in-memory mutation on persist failure" pattern for every save/delete/flag
  operation (e.g. `self.saved_custom_rules.pop()` after a failed
  `save_custom_rules` call) — this keeps in-memory state and on-disk state
  from silently diverging if a write fails (e.g. disk full, permissions).
- The desktop app's top-level safety net is `launcher.py`'s try/except
  around `RegexAssist.main()` (§2.4); there is no equivalent top-level catch
  inside `RegexAssist.py`/`streamlit_app.py` themselves — individual
  handlers catch what they specifically expect (`OSError`, `re.error`,
  `json.JSONDecodeError`) and let anything unexpected propagate up to
  Tkinter's default handler or Streamlit's own error display.
