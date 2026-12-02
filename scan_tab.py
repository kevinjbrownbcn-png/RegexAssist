"""Desktop-only 'File Scan' tab: UI around file_scanner (open, list, copy, save, export)."""
import os
import tkinter as tk
from tkinter import ttk, filedialog

from file_scanner import SUPPORTED_EXTENSIONS, format_finding, format_report, scan_file
from regex_core import MODULE_CAT, STATUS_FLAGGED, SavedRegex


class ScanTab:
    def __init__(self, tab: ttk.Frame, app, rules_path: str, save_rules) -> None:
        """app supplies root, _set_status, saved_custom_rules and custom_icu_rules."""
        self.app = app
        self.rules_path = rules_path
        self.save_rules = save_rules
        self.path = ""
        self.result = None

        ttk.Label(
            tab,
            text="Scan a file for placeholders (source text only) and export the types with their regex patterns.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 10))

        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 8))
        ttk.Button(top, text="Open File and Scan", bootstyle="primary", command=self.open_file).pack(side="left")
        self.optional_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            top, text="Include brackets, parentheses and quotes", variable=self.optional_var, command=self.rescan
        ).pack(side="left", padx=(12, 0))
        self.cheat_sheet_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            top, text="Include cheat-sheet hits", variable=self.cheat_sheet_var, command=self.rescan
        ).pack(side="left", padx=(12, 0))
        ttk.Button(top, text="Export TXT", bootstyle="warning", command=self.export_txt).pack(side="right")

        self.file_var = tk.StringVar(value="No file scanned yet.")
        ttk.Label(tab, textvariable=self.file_var, style="Muted.TLabel", wraplength=900).pack(
            anchor="w", pady=(0, 8)
        )

        table = ttk.Frame(tab)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("type", "count", "pattern"), show="headings", height=9)
        for column, heading, width in (("type", "Placeholder type", 230), ("count", "Count", 60), ("pattern", "Regex pattern", 430)):
            self.tree.heading(column, text=heading, anchor="w")
            self.tree.column(column, width=width, anchor="w", stretch=column == "pattern")
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.show_selected)

        self.details = tk.Text(
            tab, height=9, wrap="word", font=("Consolas", 10), highlightthickness=1, relief="flat", borderwidth=0
        )
        self.details.pack(fill="x", pady=(8, 8))

        bottom = ttk.Frame(tab)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Copy Pattern", bootstyle="secondary", command=self.copy_pattern).pack(side="left")
        ttk.Button(bottom, text="Save to CAT Library", bootstyle="info", command=self.save_to_library).pack(
            side="left", padx=(8, 0)
        )

    def apply_theme(self, colors: dict) -> None:
        self.details.configure(
            bg=colors["bg_panel"], fg=colors["text_main"], insertbackground=colors["text_main"],
            highlightbackground=colors["border"], highlightcolor=colors["accent_teal"],
        )

    def _custom_rules(self):
        """Saved CAT rules that are not flagged, plus the loaded cheat sheet if ticked."""
        cheat_sheet = self.app.custom_icu_rules if self.cheat_sheet_var.get() else []
        rules = [(r.name, r.pattern) for r in cheat_sheet]
        rules += [
            (r.name, r.pattern) for r in self.app.saved_custom_rules
            if r.module == MODULE_CAT and r.status != STATUS_FLAGGED
        ]
        flagged = {r.pattern for r in self.app.saved_custom_rules if r.status == STATUS_FLAGGED}
        return [(name, pattern) for name, pattern in rules if pattern not in flagged]

    def open_file(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
        path = filedialog.askopenfilename(
            title="Select file to scan", filetypes=[("Supported files", patterns), ("All files", "*.*")]
        )
        if path:
            self.scan(path)

    def rescan(self) -> None:
        if self.path:
            self.scan(self.path)

    def scan(self, path: str) -> None:
        self.tree.delete(*self.tree.get_children())
        self.details.delete("1.0", "end")
        try:
            self.result = scan_file(path, self.optional_var.get(), self._custom_rules())
        except ValueError as exc:
            self.result, self.path = None, ""
            self.file_var.set("No file scanned.")
            self.details.insert("end", str(exc))
            self.app._set_status("Scan failed.", "error")
            return
        self.path = path
        self.file_var.set(
            f"{os.path.basename(path)}  |  {self.result.string_count} strings  |  {self.result.encoding}"
        )
        for index, finding in enumerate(self.result.findings):
            label = finding.type_name
            if finding.category != "Placeholders":
                label = f"{label} ({'unrecognised' if 'unrecognised' in finding.category else 'custom'})"
            # Several patterns are unreadable on one row; the details panel numbers them.
            count = len(finding.patterns)
            pattern = finding.patterns[0] if count == 1 else f"{count} patterns, in order"
            self.tree.insert("", "end", iid=str(index), values=(label, finding.count, pattern))
        if self.result.findings:
            self.tree.selection_set("0")
        if self.result.warnings:
            self.details.insert("end", "\n".join(f"Warning: {w}" for w in self.result.warnings) + "\n\n")
        self.app._set_status(
            f"Scan complete: {len(self.result.findings)} pattern types.",
            "warning" if self.result.warnings else "success",
        )

    def _selected(self):
        selection = self.tree.selection()
        if not self.result or not selection:
            self.app._set_status("Select a scan result first.", "warning")
            return None
        return self.result.findings[int(selection[0])]

    def show_selected(self, event=None) -> None:
        if not self.result or not self.tree.selection():
            return
        finding = self.result.findings[int(self.tree.selection()[0])]
        warnings = "".join(f"Warning: {w}\n" for w in self.result.warnings)
        self.details.delete("1.0", "end")
        self.details.insert("end", format_finding(finding) + ("\n\n" + warnings if warnings else ""))

    def copy_pattern(self) -> None:
        finding = self._selected()
        if finding:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append("\n".join(finding.patterns))
            self.app._set_status(f"Copied pattern: {finding.type_name}", "success")

    def save_to_library(self) -> None:
        finding = self._selected()
        if not finding:
            return
        saved = self.app.saved_custom_rules
        existing = {r.pattern for r in saved if r.module == MODULE_CAT}
        new = [
            SavedRegex(
                name=finding.type_name if len(finding.patterns) == 1 else f"{finding.type_name} {n}",
                pattern=pattern, purpose="Saved from file scan.", module=MODULE_CAT,
            )
            for n, pattern in enumerate(finding.patterns, 1) if pattern not in existing
        ]
        if not new:
            self.app._set_status("Custom regex already saved.", "warning")
            return
        saved.extend(new)
        if not self.save_rules(saved, self.rules_path):
            del saved[-len(new):]
            self.app._set_status("Failed to save custom regex.", "error")
            return
        self.app._set_status(f"Saved {len(new)} pattern(s) to the CAT library.", "success")

    def export_txt(self) -> None:
        if not self.result:
            self.app._set_status("Scan a file before exporting.", "warning")
            return
        stem = os.path.splitext(os.path.basename(self.result.path))[0]
        target = filedialog.asksaveasfilename(
            title="Export placeholder patterns", defaultextension=".txt",
            initialfile=f"{stem}_placeholders.txt", filetypes=[("Text files", "*.txt")],
        )
        if not target:
            return
        if os.path.abspath(target) == os.path.abspath(self.result.path):
            self.app._set_status("Choose a different name; that is the scanned file.", "error")
            return
        try:
            with open(target, "w", encoding="utf-8-sig") as file_handle:
                file_handle.write(format_report(self.result))
        except OSError:
            self.app._set_status("Could not write the export file.", "error")
            return
        self.app._set_status(f"Exported: {os.path.basename(target)}", "success")
