#!/usr/bin/env python3
"""envlint — .env File Linter and Validator.

Zero-dependency CLI that lints .env files for common issues: syntax errors,
duplicate keys, missing values, inconsistent quoting, secret exposure,
comparison with .env.example, and more.

Usage:
    python envlint.py                       # Lint .env in current directory
    python envlint.py .env.production       # Lint specific file
    python envlint.py --compare .env.example  # Compare with example
    python envlint.py --json                # JSON output
    python envlint.py --check               # CI mode (exit 1 on errors)

Copyright 2026 Kris Kimmerle. MIT License.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


VERSION = "0.1.0"


# ── Data structures ──────────────────────────────────────────────────────────

@dataclass
class Finding:
    """A single lint finding."""
    rule: str
    severity: str  # error, warning, info
    message: str
    line: int
    column: int = 0
    detail: str = ""
    fix: str = ""


@dataclass
class EnvEntry:
    """A parsed .env file entry."""
    key: str
    value: str
    raw_line: str
    line_number: int
    quoted: str = ""  # "", "'", '"'
    has_export: bool = False
    is_comment: bool = False
    is_blank: bool = False
    is_multiline: bool = False


@dataclass
class Report:
    """Lint report for one or more .env files."""
    files: dict[str, list[Finding]] = field(default_factory=dict)

    @property
    def total_findings(self) -> int:
        return sum(len(f) for f in self.files.values())

    @property
    def error_count(self) -> int:
        return sum(1 for fl in self.files.values() for f in fl if f.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for fl in self.files.values() for f in fl if f.severity == "warning")

    @property
    def score(self) -> float:
        if not self.files:
            return 100.0
        penalty = 0.0
        for fl in self.files.values():
            for f in fl:
                if f.severity == "error":
                    penalty += 8
                elif f.severity == "warning":
                    penalty += 3
                else:
                    penalty += 1
        return round(max(0.0, 100.0 - penalty), 1)

    @property
    def grade(self) -> str:
        s = self.score
        if s >= 95:
            return "A+"
        elif s >= 90:
            return "A"
        elif s >= 80:
            return "B"
        elif s >= 70:
            return "C"
        elif s >= 60:
            return "D"
        else:
            return "F"


# ── Parser ───────────────────────────────────────────────────────────────────

def parse_env_file(content: str) -> list[EnvEntry]:
    """Parse a .env file into entries."""
    entries = []
    lines = content.splitlines()

    i = 0
    while i < len(lines):
        raw_line = lines[i]
        line_num = i + 1
        stripped = raw_line.strip()

        # Blank line
        if not stripped:
            entries.append(EnvEntry(
                key="", value="", raw_line=raw_line,
                line_number=line_num, is_blank=True,
            ))
            i += 1
            continue

        # Comment
        if stripped.startswith("#"):
            entries.append(EnvEntry(
                key="", value="", raw_line=raw_line,
                line_number=line_num, is_comment=True,
            ))
            i += 1
            continue

        # Parse key=value
        has_export = False
        parse_line = stripped

        # Handle `export KEY=VALUE`
        if parse_line.startswith("export "):
            has_export = True
            parse_line = parse_line[7:].strip()

        # Split on first =
        eq_pos = parse_line.find("=")
        if eq_pos == -1:
            # No = sign — treat as key with no value
            entries.append(EnvEntry(
                key=parse_line, value="", raw_line=raw_line,
                line_number=line_num, has_export=has_export,
            ))
            i += 1
            continue

        key = parse_line[:eq_pos].strip()
        raw_value = parse_line[eq_pos + 1:]

        # Detect quoting
        value = raw_value.strip()
        quoted = ""

        if value.startswith('"') and value.endswith('"') and len(value) >= 2:
            quoted = '"'
            value = value[1:-1]
        elif value.startswith("'") and value.endswith("'") and len(value) >= 2:
            quoted = "'"
            value = value[1:-1]
        elif value.startswith('"') and not value.endswith('"'):
            # Possibly multiline — collect until closing quote
            quoted = '"'
            multi_lines = [value[1:]]
            i += 1
            while i < len(lines):
                next_line = lines[i]
                if next_line.rstrip().endswith('"'):
                    multi_lines.append(next_line.rstrip()[:-1])
                    break
                multi_lines.append(next_line)
                i += 1
            value = "\n".join(multi_lines)
            entries.append(EnvEntry(
                key=key, value=value, raw_line=raw_line,
                line_number=line_num, quoted=quoted,
                has_export=has_export, is_multiline=True,
            ))
            i += 1
            continue
        else:
            # Unquoted — strip inline comments
            comment_pos = _find_inline_comment(value)
            if comment_pos >= 0:
                value = value[:comment_pos].rstrip()

        entries.append(EnvEntry(
            key=key, value=value, raw_line=raw_line,
            line_number=line_num, quoted=quoted,
            has_export=has_export,
        ))
        i += 1

    return entries


def _find_inline_comment(value: str) -> int:
    """Find position of inline comment in unquoted value."""
    # Look for # preceded by whitespace (not inside value)
    in_single = False
    in_double = False
    for i, ch in enumerate(value):
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or value[i - 1] in (" ", "\t"):
                return i
    return -1


# ── Lint rules ───────────────────────────────────────────────────────────────

class EnvLinter:
    """Lints a parsed .env file."""

    def __init__(self, entries: list[EnvEntry], filepath: str = ".env"):
        self.entries = entries
        self.filepath = filepath
        self.findings: list[Finding] = []

    def lint(self) -> list[Finding]:
        """Run all lint rules."""
        self._check_syntax()
        self._check_duplicates()
        self._check_empty_values()
        self._check_key_format()
        self._check_quoting_consistency()
        self._check_spaces_around_equals()
        self._check_trailing_whitespace()
        self._check_ordering()
        self._check_secrets()
        self._check_urls()
        self._check_boolean_casing()
        self._check_long_values()
        self._check_mixed_export()
        return self.findings

    def _add(self, rule: str, severity: str, message: str,
             line: int, column: int = 0, detail: str = "", fix: str = "") -> None:
        self.findings.append(Finding(
            rule=rule, severity=severity, message=message,
            line=line, column=column, detail=detail, fix=fix,
        ))

    def _check_syntax(self) -> None:
        """E01: Basic syntax errors."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment:
                continue

            # No = sign
            if "=" not in entry.raw_line.replace("export ", "", 1):
                self._add(
                    "E01", "error",
                    f"Missing = sign: '{entry.key}'",
                    entry.line_number,
                    detail="Lines must be KEY=VALUE format",
                    fix=f"{entry.key}=",
                )
                continue

            # Unclosed quotes
            raw = entry.raw_line.strip()
            if raw.startswith("export "):
                raw = raw[7:].strip()
            eq = raw.find("=")
            if eq >= 0:
                val_part = raw[eq + 1:].strip()
                if val_part.startswith('"') and not val_part.endswith('"') and not entry.is_multiline:
                    self._add(
                        "E01", "error",
                        f"Unclosed double quote for {entry.key}",
                        entry.line_number,
                        detail="String starts with \" but doesn't end with \"",
                    )
                elif val_part.startswith("'") and not val_part.endswith("'"):
                    self._add(
                        "E01", "error",
                        f"Unclosed single quote for {entry.key}",
                        entry.line_number,
                        detail="String starts with ' but doesn't end with '",
                    )

    def _check_duplicates(self) -> None:
        """E02: Duplicate keys."""
        seen: dict[str, int] = {}
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue
            if entry.key in seen:
                self._add(
                    "E02", "error",
                    f"Duplicate key: {entry.key}",
                    entry.line_number,
                    detail=f"First defined on line {seen[entry.key]}",
                    fix="Remove one of the duplicate definitions",
                )
            else:
                seen[entry.key] = entry.line_number

    def _check_empty_values(self) -> None:
        """W01: Empty values (may be intentional)."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue
            if entry.value == "" and entry.quoted == "":
                self._add(
                    "W01", "warning",
                    f"Empty value: {entry.key}",
                    entry.line_number,
                    detail="Value is empty — is this intentional?",
                    fix=f'{entry.key}=""  # Use empty quotes to be explicit',
                )

    def _check_key_format(self) -> None:
        """E03/W02: Key format issues."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue

            key = entry.key

            # Keys must be valid identifiers (letters, digits, underscores)
            if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', key):
                self._add(
                    "E03", "error",
                    f"Invalid key format: {key}",
                    entry.line_number,
                    detail="Keys must start with a letter or underscore and "
                           "contain only letters, digits, and underscores",
                )
                continue

            # Lowercase keys (convention is UPPER_CASE)
            if key != key.upper() and "_" in key:
                self._add(
                    "W02", "warning",
                    f"Non-uppercase key: {key}",
                    entry.line_number,
                    detail="Convention is UPPER_SNAKE_CASE for env vars",
                    fix=f"{key.upper()}={entry.value}",
                )
            elif key != key.upper() and key != key.lower():
                # Mixed case like apiKey
                self._add(
                    "W02", "info",
                    f"Mixed-case key: {key}",
                    entry.line_number,
                    detail="Convention is UPPER_SNAKE_CASE for env vars",
                    fix=f"{key.upper()}={entry.value}",
                )

    def _check_quoting_consistency(self) -> None:
        """W03: Inconsistent quoting style."""
        quote_styles: dict[str, int] = {"": 0, '"': 0, "'": 0}
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue
            if entry.value:  # Only count non-empty values
                quote_styles[entry.quoted] += 1

        # Check if multiple styles are used
        used_styles = {k: v for k, v in quote_styles.items() if v > 0}
        if len(used_styles) > 1 and sum(used_styles.values()) >= 4:
            majority = max(used_styles, key=used_styles.get)  # type: ignore[arg-type]
            minority_entries = [
                e for e in self.entries
                if not e.is_blank and not e.is_comment and e.key and
                e.value and e.quoted != majority
            ]
            for entry in minority_entries[:3]:  # Report first 3
                self._add(
                    "W03", "info",
                    f"Inconsistent quoting on {entry.key}",
                    entry.line_number,
                    detail=f"Uses {'unquoted' if not entry.quoted else entry.quoted} "
                           f"while majority uses {'unquoted' if not majority else majority}",
                )

    def _check_spaces_around_equals(self) -> None:
        """W04: Spaces around = sign."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue

            raw = entry.raw_line.strip()
            if raw.startswith("export "):
                raw = raw[7:].strip()

            eq = raw.find("=")
            if eq < 0:
                continue

            # Check for spaces around =
            has_space_before = eq > 0 and raw[eq - 1] == " "
            has_space_after = eq < len(raw) - 1 and raw[eq + 1] == " "

            if has_space_before or has_space_after:
                self._add(
                    "W04", "warning",
                    f"Spaces around = in {entry.key}",
                    entry.line_number,
                    detail="Most shells don't support spaces around = in env vars",
                    fix=f"{entry.key}={entry.value}",
                )

    def _check_trailing_whitespace(self) -> None:
        """W05: Trailing whitespace."""
        for entry in self.entries:
            if entry.raw_line != entry.raw_line.rstrip():
                self._add(
                    "W05", "info",
                    "Trailing whitespace",
                    entry.line_number,
                    detail="Line has trailing spaces or tabs",
                )

    def _check_ordering(self) -> None:
        """W06: Keys not in alphabetical order (info only)."""
        keys_with_lines = [
            (e.key, e.line_number)
            for e in self.entries
            if not e.is_blank and not e.is_comment and e.key
        ]
        if len(keys_with_lines) < 3:
            return

        sorted_keys = sorted(keys_with_lines, key=lambda x: x[0])
        if keys_with_lines != sorted_keys:
            first_out = None
            for i, (key, line) in enumerate(keys_with_lines):
                if key != sorted_keys[i][0]:
                    first_out = (key, line)
                    break
            if first_out:
                self._add(
                    "W06", "info",
                    "Keys not in alphabetical order",
                    first_out[1],
                    detail=f"First out-of-order key: {first_out[0]}",
                )

    def _check_secrets(self) -> None:
        """E04: Potential secrets in values."""
        secret_key_patterns = [
            r'(?i)(password|passwd|pwd)',
            r'(?i)(secret|token|key|apikey|api_key)',
            r'(?i)(auth|credential|private)',
            r'(?i)(access_key|secret_key)',
        ]

        # Values that look like real secrets (not placeholders)
        placeholder_patterns = [
            r'^(your[_-]|change[_-]?me|xxx|TODO|CHANGEME|REPLACE)',
            r'^(example|sample|test|dummy|fake|placeholder)',
            r'^(\$\{|<.*>|\{.*\})',  # Interpolation/template syntax
            r'^$',  # Empty
        ]

        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue

            is_secret_key = any(
                re.search(pat, entry.key) for pat in secret_key_patterns
            )
            if not is_secret_key:
                continue

            if not entry.value:
                continue

            # Check if it looks like a real secret (not a placeholder)
            is_placeholder = any(
                re.search(pat, entry.value, re.IGNORECASE)
                for pat in placeholder_patterns
            )
            if is_placeholder:
                continue

            # Check for high-entropy strings (likely real secrets)
            if len(entry.value) >= 16:
                # Rough entropy check — real secrets have high char variety
                unique_ratio = len(set(entry.value)) / len(entry.value)
                if unique_ratio > 0.4:
                    self._add(
                        "E04", "error",
                        f"Potential hardcoded secret: {entry.key}",
                        entry.line_number,
                        detail=f"Value looks like a real secret ({len(entry.value)} chars, "
                               f"high entropy). Use a placeholder or secrets manager.",
                        fix=f'{entry.key}=${{{{ {entry.key} }}}}  # Use environment variable',
                    )

            # Known secret patterns in values
            secret_value_patterns = [
                (r'ghp_[a-zA-Z0-9]{36}', "GitHub PAT"),
                (r'gho_[a-zA-Z0-9]{36}', "GitHub OAuth"),
                (r'github_pat_[a-zA-Z0-9_]{22,}', "GitHub PAT"),
                (r'sk-[a-zA-Z0-9]{48}', "OpenAI API key"),
                (r'sk-proj-[a-zA-Z0-9_-]+', "OpenAI project key"),
                (r'AKIA[0-9A-Z]{16}', "AWS access key"),
                (r'-----BEGIN\s+(RSA\s+)?PRIVATE\s+KEY', "Private key"),
                (r'xox[bpsar]-[0-9a-zA-Z-]+', "Slack token"),
            ]
            for pattern, label in secret_value_patterns:
                if re.search(pattern, entry.value):
                    self._add(
                        "E04", "error",
                        f"Detected {label} in {entry.key}",
                        entry.line_number,
                        detail=f"Real {label} detected in value. Never commit secrets.",
                        fix="Use a secrets manager or .env.local (gitignored)",
                    )
                    break

    def _check_urls(self) -> None:
        """W07: URL values that may have issues."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue

            if not re.match(r'https?://', entry.value):
                continue

            # Unquoted URLs with special chars
            if entry.quoted == "" and any(c in entry.value for c in "&?="):
                self._add(
                    "W07", "warning",
                    f"Unquoted URL with special characters: {entry.key}",
                    entry.line_number,
                    detail="URLs with &, ?, = should be quoted to prevent shell interpretation",
                    fix=f'{entry.key}="{entry.value}"',
                )

            # HTTP (not HTTPS) for non-localhost
            if entry.value.startswith("http://") and "localhost" not in entry.value and "127.0.0.1" not in entry.value:
                self._add(
                    "W07", "info",
                    f"Non-HTTPS URL: {entry.key}",
                    entry.line_number,
                    detail="Consider using HTTPS for security",
                )

    def _check_boolean_casing(self) -> None:
        """W08: Inconsistent boolean representation."""
        bool_entries = []
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue
            if entry.value.lower() in ("true", "false", "yes", "no", "on", "off", "1", "0"):
                bool_entries.append(entry)

        if len(bool_entries) < 2:
            return

        # Check for mixed boolean representations
        representations = set()
        for entry in bool_entries:
            val = entry.value.lower()
            if val in ("true", "false"):
                representations.add("true/false")
            elif val in ("yes", "no"):
                representations.add("yes/no")
            elif val in ("on", "off"):
                representations.add("on/off")
            elif val in ("1", "0"):
                representations.add("1/0")

        if len(representations) > 1:
            self._add(
                "W08", "info",
                "Mixed boolean representations",
                bool_entries[0].line_number,
                detail=f"Found: {', '.join(sorted(representations))}. Pick one style.",
            )

    def _check_long_values(self) -> None:
        """W09: Very long values that may need attention."""
        for entry in self.entries:
            if entry.is_blank or entry.is_comment or not entry.key:
                continue
            if len(entry.value) > 500:
                self._add(
                    "W09", "info",
                    f"Very long value ({len(entry.value)} chars): {entry.key}",
                    entry.line_number,
                    detail="Consider using a file reference or config service",
                )

    def _check_mixed_export(self) -> None:
        """W10: Mixed use of export prefix."""
        export_count = sum(1 for e in self.entries if e.has_export and e.key)
        no_export_count = sum(1 for e in self.entries
                             if not e.has_export and not e.is_blank
                             and not e.is_comment and e.key)

        if export_count > 0 and no_export_count > 0:
            total = export_count + no_export_count
            minority = min(export_count, no_export_count)
            if minority > 0 and total >= 3:
                self._add(
                    "W10", "warning",
                    f"Mixed use of 'export' prefix ({export_count} with, "
                    f"{no_export_count} without)",
                    1,
                    detail="Be consistent — either use 'export' on all entries or none",
                )


# ── Comparison checker ───────────────────────────────────────────────────────

def compare_with_example(
    entries: list[EnvEntry],
    example_entries: list[EnvEntry],
    example_path: str,
) -> list[Finding]:
    """Compare .env with .env.example."""
    findings: list[Finding] = []

    env_keys = {e.key for e in entries if not e.is_blank and not e.is_comment and e.key}
    example_keys = {e.key for e in example_entries if not e.is_blank and not e.is_comment and e.key}

    # Missing keys (in example but not in .env)
    missing = example_keys - env_keys
    for key in sorted(missing):
        line = next(
            (e.line_number for e in example_entries if e.key == key), 0
        )
        findings.append(Finding(
            rule="C01", severity="error",
            message=f"Missing key: {key}",
            line=line,
            detail=f"Defined in {example_path} but missing from .env",
            fix=f"Add {key}= to your .env file",
        ))

    # Extra keys (in .env but not in example)
    extra = env_keys - example_keys
    for key in sorted(extra):
        line = next(
            (e.line_number for e in entries if e.key == key), 0
        )
        findings.append(Finding(
            rule="C02", severity="info",
            message=f"Extra key not in example: {key}",
            line=line,
            detail=f"Exists in .env but not in {example_path}",
        ))

    return findings


# ── Output formatting ────────────────────────────────────────────────────────

SEVERITY_COLORS = {
    "error": "\033[91m",
    "warning": "\033[93m",
    "info": "\033[90m",
}
SEVERITY_ICONS = {
    "error": "🔴",
    "warning": "🟡",
    "info": "⚪",
}
GRADE_COLORS = {
    "A+": "\033[92m", "A": "\033[92m",
    "B": "\033[93m", "C": "\033[93m",
    "D": "\033[91m", "F": "\033[91m",
}
RESET = "\033[0m"

RULE_DESCRIPTIONS = {
    "E01": "Syntax error",
    "E02": "Duplicate key",
    "E03": "Invalid key format",
    "E04": "Potential secret exposure",
    "W01": "Empty value",
    "W02": "Non-uppercase key",
    "W03": "Inconsistent quoting",
    "W04": "Spaces around =",
    "W05": "Trailing whitespace",
    "W06": "Keys not alphabetical",
    "W07": "URL issue",
    "W08": "Mixed boolean format",
    "W09": "Very long value",
    "W10": "Mixed export prefix",
    "C01": "Missing key (vs example)",
    "C02": "Extra key (vs example)",
}


def format_text(report: Report, verbose: bool = False) -> str:
    """Format report as terminal text."""
    lines = []
    lines.append("")
    lines.append(f"  envlint — .env File Linter")
    lines.append(f"  {'─' * 40}")

    color = GRADE_COLORS.get(report.grade, "")
    lines.append(f"  Score: {color}{report.score}/100 ({report.grade}){RESET}")
    lines.append(f"  Findings: {report.total_findings} "
                 f"({report.error_count} errors, {report.warning_count} warnings)")
    lines.append("")

    if report.total_findings == 0:
        lines.append(f"  ✅ All .env files look good!")
        lines.append("")
        return "\n".join(lines)

    for filepath, findings in report.files.items():
        if not findings and not verbose:
            continue

        lines.append(f"  📄 {filepath}")

        if not findings:
            lines.append(f"    ✅ Clean")
            lines.append("")
            continue

        for f in sorted(findings, key=lambda x: (x.line, x.column)):
            icon = SEVERITY_ICONS.get(f.severity, "⚪")
            sev_color = SEVERITY_COLORS.get(f.severity, "")
            lines.append(
                f"    {icon} {sev_color}L{f.line:>3} [{f.rule}] {f.message}{RESET}"
            )
            if verbose:
                if f.detail:
                    lines.append(f"         {f.detail}")
                if f.fix:
                    lines.append(f"         💡 Fix: {f.fix}")
        lines.append("")

    # Rule summary
    rule_counts: dict[str, int] = {}
    for fl in report.files.values():
        for f in fl:
            rule_counts[f.rule] = rule_counts.get(f.rule, 0) + 1

    if rule_counts:
        lines.append(f"  Rules:")
        lines.append(f"  {'─' * 40}")
        for rule, count in sorted(rule_counts.items()):
            desc = RULE_DESCRIPTIONS.get(rule, "Unknown")
            lines.append(f"    {rule}: {count}× — {desc}")
        lines.append("")

    return "\n".join(lines)


def format_json(report: Report) -> str:
    """Format report as JSON."""
    data = {
        "score": report.score,
        "grade": report.grade,
        "total_findings": report.total_findings,
        "error_count": report.error_count,
        "warning_count": report.warning_count,
        "files": {},
    }
    for filepath, findings in report.files.items():
        data["files"][filepath] = [
            {
                "rule": f.rule,
                "severity": f.severity,
                "message": f.message,
                "line": f.line,
                "detail": f.detail,
                "fix": f.fix,
            }
            for f in findings
        ]
    return json.dumps(data, indent=2)


# ── CLI ──────────────────────────────────────────────────────────────────────

def find_env_files(path: str) -> list[Path]:
    """Find .env files to lint."""
    p = Path(path)
    if p.is_file():
        return [p]
    elif p.is_dir():
        files = []
        for f in sorted(p.iterdir()):
            if f.is_file() and (f.name == ".env" or f.name.startswith(".env.")):
                # Skip .env.example (it's a template, not a real env file)
                if f.name in (".env.example", ".env.sample", ".env.template"):
                    continue
                files.append(f)
        # Also check for .env in current dir if none found
        if not files:
            env_file = p / ".env"
            if env_file.exists():
                files.append(env_file)
        return files
    return []


def main():
    parser = argparse.ArgumentParser(
        prog="envlint",
        description=".env file linter — catch issues before runtime",
    )
    parser.add_argument("path", nargs="?", default=".",
                        help=".env file or directory to scan (default: .)")
    parser.add_argument("--compare", "-C", metavar="EXAMPLE",
                        help="Compare with .env.example file")
    parser.add_argument("--severity", "-s",
                        choices=["error", "warning", "info"],
                        help="Minimum severity to report")
    parser.add_argument("--json", "-j", action="store_true",
                        help="JSON output")
    parser.add_argument("--check", "-c", action="store_true",
                        help="Exit 1 if any errors found (CI mode)")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Show details and fix suggestions")
    parser.add_argument("--version", "-V", action="version",
                        version=f"envlint {VERSION}")

    args = parser.parse_args()

    env_files = find_env_files(args.path)
    if not env_files:
        p = Path(args.path)
        if p.is_file():
            env_files = [p]
        else:
            print(f"  No .env files found in {args.path}", file=sys.stderr)
            sys.exit(1)

    report = Report()

    # Parse example file if comparing
    example_entries = None
    example_path = args.compare
    if example_path:
        try:
            content = Path(example_path).read_text(encoding="utf-8", errors="replace")
            example_entries = parse_env_file(content)
        except OSError as e:
            print(f"  Error reading {example_path}: {e}", file=sys.stderr)
            sys.exit(1)

    # Lint each file
    for env_file in env_files:
        try:
            content = env_file.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"  Error reading {env_file}: {e}", file=sys.stderr)
            continue

        entries = parse_env_file(content)
        linter = EnvLinter(entries, str(env_file))
        findings = linter.lint()

        # Add comparison findings
        if example_entries is not None:
            findings.extend(compare_with_example(entries, example_entries, example_path))

        # Filter by severity
        if args.severity:
            sev_order = {"error": 0, "warning": 1, "info": 2}
            min_level = sev_order.get(args.severity, 2)
            findings = [f for f in findings if sev_order.get(f.severity, 2) <= min_level]

        report.files[str(env_file)] = findings

    if args.json:
        print(format_json(report))
    else:
        print(format_text(report, verbose=args.verbose))

    if args.check and report.error_count > 0:
        print(f"  ❌ {report.error_count} error(s) found", file=sys.stderr)
        sys.exit(1)

    sys.exit(0)


if __name__ == "__main__":
    main()
