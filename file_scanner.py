"""Scan a localisation file for placeholders and report their types and regex patterns.

Three stages, all GUI-free so any front end can reuse them:
  extract  - pull translatable (source) strings out of a file, per format
  detect   - match a priority-ordered pattern catalogue, counting each occurrence once
  report   - format the findings as a plain-text export
"""
import csv
import datetime
import io
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from regex_core import build_icu_plural_rules

SUPPORTED_EXTENSIONS = (".txt", ".json", ".xlf", ".xliff", ".po", ".pot", ".properties", ".csv")

CATEGORY_PLACEHOLDER = "Placeholders"
CATEGORY_UNKNOWN = "Possible unrecognised tokens"
CATEGORY_CUSTOM = "Custom / saved pattern hits"

MAX_EXAMPLES = 5
MAX_LOCATIONS = 10

# Priority order matters: the first pattern to claim a stretch of text wins, so
# specific tokens (${x}, %1$s) must come before the general ones ({x}, %s).
# Each entry: (type name, regex, category)
CATALOGUE = [
    ("Double-bracket token", r"\[\[[^\[\]\n]+\]\]", CATEGORY_UNKNOWN),
    ("Double-angle token", r"<<[^<>\n]+>>", CATEGORY_UNKNOWN),
    ("Double-underscore token", r"__[A-Z][A-Z0-9_]*?__", CATEGORY_UNKNOWN),
    ("Percent-wrapped token", r"%[A-Z][A-Z0-9_]+%", CATEGORY_UNKNOWN),
    ("Double-at token", r"@@\w+?@@", CATEGORY_UNKNOWN),
    ("Self-closing tag", r"<[A-Za-z][\w:.-]*(?:\s[^<>]*?)?/>", CATEGORY_PLACEHOLDER),
    ("Closing tag", r"</[A-Za-z][\w:.-]*\s*>", CATEGORY_PLACEHOLDER),
    ("Opening tag", r"<[A-Za-z][\w:.-]*(?:\s[^<>]*?)?>", CATEGORY_PLACEHOLDER),
    ("HTML/XML entity", r"&(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z]\w*);", CATEGORY_PLACEHOLDER),
    ("Dollar curly token", r"\$\{[^{}\n]*\}", CATEGORY_PLACEHOLDER),
    ("Dollar square token", r"\$\[[^\[\]\n]*\]", CATEGORY_PLACEHOLDER),
    ("Double-curly placeholder", r"\{\{[^{}\n]*\}\}", CATEGORY_PLACEHOLDER),
    ("Named printf token", r"%\([^()\n]+\)[-+#0]*\d*(?:\.\d+)?[sdifr]", CATEGORY_PLACEHOLDER),
    ("Indexed printf token", r"%\d+\$[-+#0]*\d*(?:\.\d+)?(?:ll|l|h)?[A-Za-z@]", CATEGORY_PLACEHOLDER),
    # No space flag and no trailing letter, so "50% of" and "100%complete" are not reported.
    ("Printf token", r"%[-+#0]*\d*(?:\.\d+)?(?:ll|l|h)?[sdifuxXoeEgGc@](?![A-Za-z])", CATEGORY_PLACEHOLDER),
    ("Curly-brace placeholder", r"\{\s*\w[\w.\-]*(?:\s*[,:][^{}\n]*)?\}|\{\}", CATEGORY_PLACEHOLDER),
    ("Escape sequence", r"\\[ntr]", CATEGORY_PLACEHOLDER),
]

OPTIONAL_CATALOGUE = [
    ("Square-bracket content", r"\[[^\[\]\n]*\]", CATEGORY_PLACEHOLDER),
    ("Parentheses content", r"\([^()\n]*\)", CATEGORY_PLACEHOLDER),
    ("Double-quoted content", r'"[^"\n]*"', CATEGORY_PLACEHOLDER),
    # Lookarounds stop apostrophes (don't ... it's) pairing up across words.
    ("Single-quoted content", r"(?<!\w)'[^'\n]*'(?!\w)", CATEGORY_PLACEHOLDER),
]

ICU_TYPE = "ICU plural/select message"
ICU_HEADER = re.compile(r"\{\s*\w+\s*,\s*(?:plural|selectordinal|select)\s*,(?:\s*offset:\d+)?")
ICU_BRANCH = re.compile(r"\s*(?:=\d+|\w+)\s*\{")


@dataclass
class Finding:
    type_name: str
    category: str
    patterns: list[str]
    count: int = 0
    examples: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    note: str = ""

    def add(self, example: str, location: str) -> None:
        self.count += 1
        if example not in self.examples and len(self.examples) < MAX_EXAMPLES:
            self.examples.append(example)
        if location not in self.locations and len(self.locations) < MAX_LOCATIONS:
            self.locations.append(location)


@dataclass
class ScanResult:
    path: str
    encoding: str
    string_count: int
    findings: list[Finding]
    warnings: list[str]


# --- Extraction -----------------------------------------------------------

def read_text(path: str) -> tuple[str, str]:
    """Return (text, encoding). Handles BOMs, BOM-less UTF-16 and a cp1252 fallback."""
    with open(path, "rb") as file_handle:
        raw = file_handle.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    sample = raw[:2000]
    if sample.count(b"\x00") > len(sample) // 4:
        encoding = "utf-16-le" if sample[1:2] == b"\x00" else "utf-16-be"
        return raw.decode(encoding), encoding
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "cp1252"


def _extract_txt(text: str, warnings: list[str]):
    return [(f"line {n}", line) for n, line in enumerate(text.splitlines(), 1) if line.strip()]


def _extract_json(text: str, warnings: list[str]):
    strings = []

    def walk(node, key_path):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{key_path}.{key}" if key_path else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{key_path}[{index}]")
        elif isinstance(node, str):
            strings.append((key_path or "(root)", node))

    walk(json.loads(text), "")
    return strings


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _extract_xliff(text: str, warnings: list[str]):
    """Source elements only (XLIFF 1.2 trans-unit and 2.0 segment). The file's own
    inline elements are dropped; native codes stored inside them are kept."""
    root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text))
    strings = []

    def walk(node, unit_id):
        name = _local_name(node.tag)
        if name in ("trans-unit", "unit"):
            unit_id = node.get("id", "?")
        if name == "alt-trans":
            return
        if name == "source":
            strings.append((f"unit {unit_id}", "".join(node.itertext())))
            return
        for child in node:
            walk(child, unit_id)

    walk(root, "?")
    return strings


def _extract_po(text: str, warnings: list[str]):
    """msgid / msgid_plural only, including continuation lines."""
    strings = []
    current: list[str] | None = None
    start = 0

    def flush():
        if current is not None:
            value = "".join(current)
            if value:  # the empty msgid is the file header
                strings.append((f"line {start}", value))

    for number, line in enumerate(text.splitlines() + [""], 1):
        stripped = line.strip()
        match = re.match(r'(msgid(?:_plural)?)\s+"(.*)"$', stripped)
        if match:
            flush()
            current, start = [match.group(2).replace('\\"', '"')], number
        elif current is not None and len(stripped) > 1 and stripped[0] == '"' == stripped[-1]:
            current.append(stripped[1:-1].replace('\\"', '"'))
        else:
            flush()
            current = None
    return strings


def _extract_properties(text: str, warnings: list[str]):
    strings = []
    pending = ""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.lstrip()
        if not pending and (not line or line[0] in "#!"):
            continue
        trailing = len(line) - len(line.rstrip("\\"))
        if trailing % 2:  # odd number of trailing backslashes = continuation
            pending += line[:-1]
            continue
        line, pending = pending + line, ""
        match = re.match(r"((?:\\.|[^=:\s\\])+)(?:\s*[=:]\s*|\s+)(.*)$", line)
        if match:
            strings.append((f"{match.group(1)} (line {number})", match.group(2)))
    return strings


def _extract_csv(text: str, warnings: list[str]):
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text, newline=""), dialect))
    if not rows:
        return []
    header = [cell.strip().lower() for cell in rows[0]]
    source_column = next((i for i, name in enumerate(header) if name == "source" or name.startswith("source ")), None)
    if source_column is None:
        warnings.append("No 'source' column header found in CSV; every cell was scanned.")
        return [
            (f"row {r}, column {c}", cell)
            for r, row in enumerate(rows, 1) for c, cell in enumerate(row, 1) if cell
        ]
    return [
        (f"row {r}", row[source_column])
        for r, row in enumerate(rows[1:], 2) if len(row) > source_column and row[source_column]
    ]


EXTRACTORS = {
    ".txt": _extract_txt,
    ".json": _extract_json,
    ".xlf": _extract_xliff,
    ".xliff": _extract_xliff,
    ".po": _extract_po,
    ".pot": _extract_po,
    ".properties": _extract_properties,
    ".csv": _extract_csv,
}


# --- Detection ------------------------------------------------------------

def _closing_brace(text: str, opening: int) -> int:
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def icu_structure(text: str):
    """Find ICU messages. Returns (spans, headers): spans are the non-translatable
    structural pieces (header, branch openings and closings); branch content stays
    free for the normal catalogue. Messages with unbalanced braces are ignored."""
    spans: list[tuple[int, int]] = []
    headers: list[str] = []
    for header in ICU_HEADER.finditer(text):
        end = _closing_brace(text, header.start())
        if end < 0:
            continue
        pieces = []
        position = header.end()
        while True:
            branch = ICU_BRANCH.match(text, position, end)
            if not branch:
                break
            close = _closing_brace(text, branch.end() - 1)
            if close < 0 or close > end:
                break
            pieces += [(position, branch.end()), (close, close + 1)]
            position = close + 1
        if pieces:
            spans += [(header.start(), header.end()), *pieces, (end, end + 1)]
            headers.append(header.group())
    return spans, headers


def _overlaps(claimed: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(start < other_end and end > other_start for other_start, other_end in claimed)


def scan_strings(strings, include_optional: bool = False, custom_rules=(), warnings=None) -> list[Finding]:
    """strings: [(location, text)]; custom_rules: [(name, pattern)], counted
    independently of the catalogue because cheat-sheet patterns overlap by design."""
    warnings = [] if warnings is None else warnings
    catalogue = CATALOGUE + (OPTIONAL_CATALOGUE if include_optional else [])
    compiled = [(name, re.compile(pattern), category) for name, pattern, category in catalogue]

    custom = []
    seen = set()
    for name, pattern in custom_rules:
        if pattern in seen:
            continue
        seen.add(pattern)
        try:
            custom.append((name, re.compile(pattern)))
        except re.error as exc:
            warnings.append(f"Skipped invalid custom pattern '{name}': {exc}")

    findings: dict[tuple[str, str], Finding] = {}

    def record(name, category, patterns, example, location, note=""):
        key = (category, name + "\0" + "\0".join(patterns))
        if key not in findings:
            findings[key] = Finding(name, category, patterns, note=note)
        findings[key].add(example, location)

    for location, text in strings:
        claimed, headers = icu_structure(text)
        for header in headers:
            record(
                ICU_TYPE, CATEGORY_PLACEHOLDER, [rule.pattern for rule in build_icu_plural_rules()],
                header, location,
                "Add the patterns to the CAT tool in the order listed. Detection only, not ICU validation.",
            )
        for name, regex, category in compiled:
            for match in regex.finditer(text):
                if match.end() > match.start() and not _overlaps(claimed, *match.span()):
                    claimed.append(match.span())
                    record(name, category, [regex.pattern], match.group(), location)
        for name, regex in custom:
            for match in regex.finditer(text):
                if match.end() > match.start():
                    record(name, CATEGORY_CUSTOM, [regex.pattern], match.group(), location)

    order = [CATEGORY_PLACEHOLDER, CATEGORY_UNKNOWN, CATEGORY_CUSTOM]
    return sorted(findings.values(), key=lambda f: order.index(f.category))


def scan_file(path: str, include_optional: bool = False, custom_rules=()) -> ScanResult:
    """Scan one file. Raises ValueError with a readable message if it cannot be read."""
    extension = os.path.splitext(path)[1].lower()
    if extension not in EXTRACTORS:
        raise ValueError(f"Unsupported file type '{extension}'. Supported: {', '.join(SUPPORTED_EXTENSIONS)}")
    warnings: list[str] = []
    try:
        text, encoding = read_text(path)
        strings = EXTRACTORS[extension](text, warnings)
    except (OSError, UnicodeError, json.JSONDecodeError, ET.ParseError, csv.Error) as exc:
        raise ValueError(f"Could not read {os.path.basename(path)}: {exc}") from exc
    if encoding == "cp1252":
        warnings.append("File is not valid UTF-8; read as Windows-1252. Check accented characters.")
    if not strings:
        warnings.append("No translatable strings found in this file.")
    findings = scan_strings(strings, include_optional, custom_rules, warnings)
    return ScanResult(path, encoding, len(strings), findings, warnings)


# --- Report ---------------------------------------------------------------

def format_finding(finding: Finding) -> str:
    lines = [f"Placeholder type : {finding.type_name}", f"Occurrences      : {finding.count}"]
    if len(finding.patterns) == 1:
        lines.append(f"Regex pattern    : {finding.patterns[0]}")
    else:
        lines.append("Regex patterns (in this order):")
        lines += [f"  {n}. {pattern}" for n, pattern in enumerate(finding.patterns, 1)]
    lines.append("Examples         : " + "   ".join(finding.examples))
    lines.append("First locations  : " + ", ".join(finding.locations))
    if finding.note:
        lines.append(f"Note             : {finding.note}")
    return "\n".join(lines)


def format_report(result: ScanResult) -> str:
    out = [
        "CAT Regex Protector - Placeholder Scan",
        f"File     : {os.path.basename(result.path)}",
        f"Scanned  : {datetime.datetime.now():%Y-%m-%d %H:%M}",
        f"Encoding : {result.encoding}",
        f"Strings  : {result.string_count}",
        f"Types    : {len(result.findings)}",
        "Patterns were tested with Python regex; verify them in your CAT tool.",
    ]
    out += [f"Warning  : {warning}" for warning in result.warnings]
    category = None
    for finding in result.findings:
        if finding.category != category:
            category = finding.category
            out += ["", "=" * 70, category.upper(), "=" * 70]
        out += ["", format_finding(finding)]
    if not result.findings:
        out += ["", "No placeholders found."]
    return "\n".join(out) + "\n"
