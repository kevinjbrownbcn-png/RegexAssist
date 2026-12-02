"""Tests for file_scanner. Run: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import file_scanner as fs  # noqa: E402


def scan(name, content, encoding="utf-8", **kwargs):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, name)
        with open(path, "w", encoding=encoding, newline="") as handle:
            handle.write(content)
        return fs.scan_file(path, **kwargs)


def counts(result):
    return {f.type_name: f.count for f in result.findings}


class ScannerTests(unittest.TestCase):
    def test_each_occurrence_counted_once(self):
        found = counts(scan("a.txt", "Hi ${name} {0} %1$s %s %(n)d <b>x</b><br/> &nbsp; \\n {{v}}"))
        self.assertEqual(set(found.values()), {1})
        self.assertEqual(len(found), 11)

    def test_prose_not_reported(self):
        self.assertEqual(counts(scan("a.txt", "50% of it, 100%complete (really) don't \"quote\"")), {})

    def test_optional_patterns(self):
        found = counts(scan("a.txt", "[a] (b) don't it's 'c'", include_optional=True))
        self.assertEqual(found["Single-quoted content"], 1)
        self.assertIn("Parentheses content", found)

    def test_icu_structure_and_branch_content(self):
        found = counts(scan("a.txt", "{n, plural, =0 {none} one {{user} has 1} other {# items}}"))
        self.assertEqual(found, {fs.ICU_TYPE: 1, "Curly-brace placeholder": 1})

    def test_json_keys_and_utf16(self):
        result = scan("a.json", '{"a": {"b": "x {y}"}}', encoding="utf-16")
        self.assertEqual(result.encoding, "utf-16")
        self.assertEqual(result.findings[0].locations, ["a.b"])

    def test_xliff_source_only(self):
        xml = ('<?xml version="1.0" encoding="UTF-8"?><xliff xmlns="urn:oasis:names:tc:xliff:document:1.2">'
               '<file><body><trans-unit id="7"><source>A <g id="1">{x}</g> <ph id="2">&lt;br/&gt;</ph></source>'
               '<target>%s</target></trans-unit></body></file></xliff>')
        self.assertEqual(counts(scan("a.xlf", xml)), {"Curly-brace placeholder": 1, "Self-closing tag": 1})

    def test_po_source_only(self):
        po = 'msgid ""\nmsgstr "H: {no}"\n\nmsgid "a "\n"%s"\nmsgstr "%d"\n'
        self.assertEqual(counts(scan("a.po", po)), {"Printf token": 1})

    def test_properties_and_csv(self):
        self.assertEqual(counts(scan("a.properties", "# {c}\nk = v \\\n {0}\n")), {"Curly-brace placeholder": 1})
        self.assertEqual(counts(scan("a.csv", "id,source,target\n1,{a},{b}\n")), {"Curly-brace placeholder": 1})

    def test_unknown_custom_and_report(self):
        result = scan("a.txt", "[[x]] __NAME__ ABC-1", custom_rules=[("Ticket", r"ABC-\d"), ("Bad", "[")])
        self.assertEqual(counts(result), {"Double-bracket token": 1, "Double-underscore token": 1, "Ticket": 1})
        report = fs.format_report(result)
        self.assertIn(r"ABC-\d", report)
        self.assertTrue(any("Bad" in w for w in result.warnings))

    def test_bad_input(self):
        for name, content in (("a.docx", "x"), ("a.json", "{")):
            with self.assertRaises(ValueError):
                scan(name, content)


if __name__ == "__main__":
    unittest.main()
