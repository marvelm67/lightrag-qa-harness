#!/usr/bin/env python3
"""Deterministic linter for Lark Base Parent-Child User Stories and QC Backlog.

Python 3 stdlib-only gate matching the User-Story-Lark / PRD V1.2 contract.

Usage:
  python3 scripts/audit_user_story.py --target story docs/lark-pms/stories.md
  python3 scripts/audit_user_story.py --target story docs/lark-pms/backlog_records.json
  python3 scripts/audit_user_story.py --target qc docs/lark-pms/qc_records.json
  python3 scripts/audit_user_story.py --target qc docs/lark-pms/qc_backlog_import.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Canonical QC contracts (verbatim User-Story-Lark parity)
QC_REQUIRED_FIELDS: tuple[str, ...] = (
    "Backlog Record ID",
    "AC Reference",
    "Pre-condition",
    "Steps",
    "Expected Result",
)

QC_ALLOWED_TEST_TYPES: frozenset[str] = frozenset(
    {"positive", "negative", "edge", "regression", "smoke", "uat"}
)

QC_TRIAGE_REQUIRED_STATUSES: frozenset[str] = frozenset({"fail", "failed", "flaky"})

CANONICAL_DEFECT_CATEGORIES: frozenset[str] = frozenset(
    {
        "RETRIEVAL_MISS",
        "HALLUCINATION",
        "CITATION_DRIFT",
        "GUARDRAIL_BYPASS",
        "SCHEMA_ERROR",
        "LATENCY_SLO",
        "FLAKY_VARIANCE",
    }
)

# Negative / boundary AC keywords (English & Indonesian)
NEGATIVE_BOUNDARY_KEYWORDS: tuple[str, ...] = (
    "reject",
    "tolak",
    "error",
    "invalid",
    "tidak valid",
    "fail",
    "gagal",
    "duplicate",
    "duplikat",
    "timeout",
    "limit",
    "batas",
    "kosong",
    "abaikan",
    "cegah",
    "refuse",
    "empty",
    "block",
    "blokir",
    "dilarang",
    "tanpa",
    "batal",
    "bypass",
    "injection",
    "injeksi",
    "bocor",
    "leak",
    "melebihi",
    "exceed",
    "di luar",
    "out-of-corpus",
    "out-of-range",
)

# Imperative action verbs allowed to open Child Story titles (EN + ID)
ACTION_VERBS: frozenset[str] = frozenset(
    {
        # English
        "accept",
        "add",
        "alert",
        "allow",
        "analyze",
        "apply",
        "archive",
        "assert",
        "assign",
        "audit",
        "authenticate",
        "authorize",
        "benchmark",
        "block",
        "build",
        "calculate",
        "capture",
        "check",
        "cite",
        "classify",
        "clean",
        "compare",
        "compute",
        "configure",
        "confirm",
        "convert",
        "create",
        "decline",
        "deduplicate",
        "delete",
        "deliver",
        "deny",
        "detect",
        "disable",
        "display",
        "edit",
        "emit",
        "enable",
        "enforce",
        "ensure",
        "evaluate",
        "exclude",
        "execute",
        "export",
        "expose",
        "extract",
        "filter",
        "flag",
        "forbid",
        "format",
        "generate",
        "guard",
        "handle",
        "hide",
        "identify",
        "ignore",
        "import",
        "index",
        "ingest",
        "inspect",
        "isolate",
        "keep",
        "limit",
        "link",
        "list",
        "load",
        "lock",
        "log",
        "maintain",
        "manage",
        "map",
        "measure",
        "merge",
        "mitigate",
        "monitor",
        "neutralize",
        "normalize",
        "notify",
        "override",
        "parse",
        "persist",
        "preserve",
        "prevent",
        "prioritize",
        "process",
        "protect",
        "provide",
        "publish",
        "purge",
        "query",
        "rate-limit",
        "read",
        "record",
        "recover",
        "redirect",
        "refuse",
        "register",
        "reject",
        "remove",
        "render",
        "report",
        "request",
        "require",
        "reset",
        "resolve",
        "respond",
        "restore",
        "restrict",
        "retain",
        "retrieve",
        "retry",
        "return",
        "review",
        "route",
        "run",
        "sanitize",
        "save",
        "score",
        "search",
        "secure",
        "seed",
        "select",
        "send",
        "separate",
        "serve",
        "set",
        "show",
        "sign",
        "skip",
        "sort",
        "stop",
        "store",
        "submit",
        "summarize",
        "support",
        "suppress",
        "sync",
        "synchronize",
        "tag",
        "throttle",
        "track",
        "transform",
        "triage",
        "trigger",
        "update",
        "upload",
        "validate",
        "verify",
        "view",
        "warn",
        "write",
        # Indonesian
        "abaikan",
        "ambil",
        "arsipkan",
        "atur",
        "bandingkan",
        "batasi",
        "blokir",
        "buat",
        "catat",
        "cegah",
        "deteksi",
        "ekspor",
        "evaluasi",
        "filter",
        "gabungkan",
        "hapus",
        "hitung",
        "identifikasi",
        "impor",
        "indeks",
        "isolasi",
        "jaga",
        "jalankan",
        "kelola",
        "kirim",
        "klasifikasikan",
        "laporkan",
        "lindungi",
        "netralkan",
        "normalisasi",
        "pantau",
        "pastikan",
        "perbarui",
        "periksa",
        "pertahankan",
        "pilih",
        "pisahkan",
        "prioritaskan",
        "proses",
        "pulihkan",
        "saring",
        "sertakan",
        "simpan",
        "sinkronkan",
        "tampilkan",
        "tambahkan",
        "tangani",
        "tolak",
        "ubah",
        "uji",
        "ukur",
        "unggah",
        "urutkan",
        "validasi",
        "verifikasi",
    }
)

# Patterns indicating implementation leakage inside story text
IMPL_LEAKAGE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SQL statement", re.compile(r"\b(?:SELECT\s+|INSERT\s+INTO\b|UPDATE\s+\w+\s+SET\b|DELETE\s+FROM\b|CREATE\s+TABLE\b|ALTER\s+TABLE\b)", re.IGNORECASE)),
    ("HTTP route path", re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/[A-Za-z0-9_\-/{}.]+")),
    ("UI click microstep", re.compile(r"\b(?:click\s+(?:the\s+)?button|klik\s+tombol|double[\s-]click|css\s+selector|xpath)\b", re.IGNORECASE)),
    ("Internal storage/library", re.compile(r"\b(?:NanoVectorDB|NetworkXStorage|JsonKVStorage|pydantic|httpx|pytest|fastapi|uvicorn)\b", re.IGNORECASE)),
    ("Python/code filename or symbol", re.compile(r"(?:\b[A-Za-z0-9_\-]+\.py\b|\bdef\s+[a-zA-Z_]\w*\(|\bclass\s+[A-Z]\w*\()")),
    ("Docker CLI flag", re.compile(r"\bdocker\s+compose\b", re.IGNORECASE)),
)

EMPTY_SENTINELS: frozenset[str] = frozenset({"", "-", "--", "n/a", "na", "none", "tbd", "todo"})


@dataclass
class Finding:
    severity: str  # "FAIL" or "WARN"
    code: str
    record_id: str
    message: str


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _parse_ac_list(raw_ac: Any) -> list[str]:
    if isinstance(raw_ac, list):
        return [str(x).strip() for x in raw_ac if str(x).strip()]
    text = _clean(raw_ac)
    if not text:
        return []

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    items: list[str] = []
    ac_item_re = re.compile(r"^(?:[-*+]\s*)?(?:\*\*)?(?:AC[-\s]?\d+|\d+[.)])(?:\*\*)?[:.\-\s]+(.+)$", re.IGNORECASE)

    for line in lines:
        m = ac_item_re.match(line)
        if m:
            items.append(line)
        elif line.startswith(("-", "*", "+")):
            items.append(line.lstrip("-*+ ").strip())
        elif items:
            # Continuation line for previous AC item
            items[-1] = f"{items[-1]} {line}"
        else:
            items.append(line)

    # Handle inline semicolon-separated ACs if single line
    if len(items) == 1 and ";" in items[0]:
        parts = [p.strip() for p in items[0].split(";") if p.strip()]
        if len(parts) >= 2:
            return parts
    return items


def _first_title_token(title: str) -> str:
    cleaned = re.sub(r"^[`*_\"'(\[]+", "", title.strip())
    if not cleaned:
        return ""
    token = cleaned.split()[0]
    return re.sub(r"[^A-Za-z\-]", "", token).lower()


def _has_negative_or_boundary_keyword(acs: list[str]) -> bool:
    joined = " ".join(acs).lower()
    for kw in NEGATIVE_BOUNDARY_KEYWORDS:
        if " " in kw or "-" in kw:
            if kw in joined:
                return True
        else:
            if re.search(rf"\b{re.escape(kw)}\w*", joined):
                return True
    return False


def _detect_impl_leakage(text: str) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    if not text:
        return hits
    for label, pattern in IMPL_LEAKAGE_PATTERNS:
        m = pattern.search(text)
        if m:
            hits.append((label, m.group(0).strip()))
    return hits


def _load_json_records(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("records", "items", "data", "backlog", "qc_records"):
            if isinstance(data.get(key), list):
                return [row for row in data[key] if isinstance(row, dict)]
    raise ValueError(f"Unsupported JSON top-level structure in {path}; expected a JSON array of objects.")


def _load_csv_records(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(row) for row in csv.DictReader(fh)]


def _parse_stories_markdown(path: Path) -> list[dict[str, Any]]:
    """Parse Parent Epics (E1..E6) and Child Stories (US-RAG-01..13) from Markdown."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    heading_re = re.compile(
        r"^(#{2,4})\s+(?:(?:Epic|Parent|Story|Child)\s+)?((?:E\d+|US-[A-Z0-9-]+))\s*(?:[:·—–\-]\s*(.*))?$",
        re.IGNORECASE,
    )
    meta_re = re.compile(
        r"^(?:[-*+]\s*)?\*\*([A-Za-z /_-]+?)\*\*\s*:\s*(.*)$"
    )
    meta_colon_inside_re = re.compile(
        r"^(?:[-*+]\s*)?\*\*([A-Za-z /_-]+?):\*\*\s*(.*)$"
    )
    subhead_re = re.compile(r"^#{3,6}\s+([A-Za-z /_-]+?)\s*$")

    field_aliases = {
        "record id": "Record ID",
        "hierarchy level": "Hierarchy Level",
        "parent record id": "Parent Record ID",
        "parent": "Parent Record ID",
        "story type": "Story Type",
        "type": "Story Type",
        "title": "Title",
        "user story": "User Story",
        "story": "User Story",
        "acceptance criteria": "Acceptance Criteria",
        "out of scope": "Out of Scope",
        "status": "Status",
    }

    records: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    active_section: str | None = None
    current_epic_id: str = ""

    def flush_current() -> None:
        nonlocal current
        if current is None:
            return
        for k in ("User Story", "Acceptance Criteria", "Out of Scope"):
            if isinstance(current.get(k), list):
                current[k] = "\n".join(current[k]).strip()
        records.append(current)
        current = None

    for raw_line in lines:
        line = raw_line.rstrip()
        stripped = line.strip()

        hm = heading_re.match(stripped)
        if hm:
            flush_current()
            rec_id = hm.group(2).strip().upper()
            title_part = (hm.group(3) or "").strip()
            is_parent = bool(re.match(r"^E\d+$", rec_id))
            if is_parent:
                current_epic_id = rec_id
            current = {
                "Record ID": rec_id,
                "Hierarchy Level": "Parent" if is_parent else "Child",
                "Parent Record ID": "" if is_parent else current_epic_id,
                "Story Type": "Epic" if is_parent else "User Story",
                "Title": title_part,
                "User Story": [],
                "Acceptance Criteria": [],
                "Out of Scope": [],
                "Status": "Ready",
            }
            active_section = None
            continue

        if current is None:
            continue

        # Check subheading inside a story (e.g., #### Acceptance Criteria)
        sm = subhead_re.match(stripped)
        if sm:
            alias = field_aliases.get(sm.group(1).strip().lower())
            if alias in ("User Story", "Acceptance Criteria", "Out of Scope"):
                active_section = alias
                continue

        # Check bold metadata line: **Field**: value or **Field:** value
        mm = meta_re.match(stripped) or meta_colon_inside_re.match(stripped)
        if mm:
            raw_key = mm.group(1).strip().lower()
            val = mm.group(2).strip()
            canonical = field_aliases.get(raw_key)
            if canonical:
                if canonical in ("User Story", "Acceptance Criteria", "Out of Scope"):
                    active_section = canonical
                    if val:
                        current[canonical].append(val)
                else:
                    active_section = None
                    if val or canonical == "Parent Record ID":
                        current[canonical] = val
                continue

        if not stripped or stripped == "---":
            continue

        if active_section in ("User Story", "Acceptance Criteria", "Out of Scope"):
            current[active_section].append(stripped)
        elif stripped.startswith(">"):
            # Blockquote often holds the User Story narrative
            quote_text = stripped.lstrip("> ").strip()
            if quote_text:
                current["User Story"].append(quote_text)

    flush_current()
    return records


def audit_stories(records: list[dict[str, Any]]) -> list[Finding]:
    findings: list[Finding] = []
    if not records:
        findings.append(Finding("FAIL", "STORY_EMPTY_INPUT", "-", "No story/backlog records found."))
        return findings

    seen_ids: set[str] = set()
    parent_ids: set[str] = set()

    for idx, rec in enumerate(records, start=1):
        rec_id = _clean(rec.get("Record ID")) or f"row#{idx}"
        level = _clean(rec.get("Hierarchy Level")).lower()
        if not _clean(rec.get("Record ID")):
            findings.append(Finding("FAIL", "STORY_MISSING_ID", rec_id, "Missing 'Record ID'."))
        elif rec_id in seen_ids:
            findings.append(Finding("FAIL", "STORY_DUPLICATE_ID", rec_id, f"Duplicate Record ID {rec_id!r}."))
        else:
            seen_ids.add(rec_id)

        if level == "parent":
            parent_ids.add(rec_id)
        elif level != "child":
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_INVALID_HIERARCHY",
                    rec_id,
                    f"Hierarchy Level must be 'Parent' or 'Child', got {rec.get('Hierarchy Level')!r}.",
                )
            )

    for idx, rec in enumerate(records, start=1):
        rec_id = _clean(rec.get("Record ID")) or f"row#{idx}"
        level = _clean(rec.get("Hierarchy Level")).lower()
        parent_ref = _clean(rec.get("Parent Record ID"))
        title = _clean(rec.get("Title"))
        user_story = _clean(rec.get("User Story"))
        out_of_scope = _clean(rec.get("Out of Scope"))
        ac_list = _parse_ac_list(rec.get("Acceptance Criteria"))

        # Check implementation leakage across both Parent and Child story fields
        for field_name, field_val in (
            ("Title", title),
            ("User Story", user_story),
            ("Acceptance Criteria", "\n".join(ac_list)),
            ("Out of Scope", out_of_scope),
        ):
            for leak_label, matched in _detect_impl_leakage(field_val):
                findings.append(
                    Finding(
                        "FAIL",
                        "STORY_IMPL_LEAKAGE",
                        rec_id,
                        f"Implementation leakage ({leak_label}: {matched!r}) detected in '{field_name}'.",
                    )
                )

        if level == "parent":
            if parent_ref:
                findings.append(
                    Finding(
                        "FAIL",
                        "STORY_PARENT_HAS_PARENT",
                        rec_id,
                        f"Parent record must not set Parent Record ID (got {parent_ref!r}).",
                    )
                )
            continue

        if level != "child":
            continue

        # 1. Parent <-> Child integrity
        if not parent_ref or parent_ref not in parent_ids:
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_PARENT_INTEGRITY",
                    rec_id,
                    f"Child 'Parent Record ID' ({parent_ref!r}) must reference an existing Parent Record ID {sorted(parent_ids)}.",
                )
            )

        # 2. Child action-verb Title
        first_word = _first_title_token(title)
        if not first_word or first_word not in ACTION_VERBS:
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_ACTION_TITLE",
                    rec_id,
                    f"Child Title must start with an imperative action verb (got {title!r}, first token {first_word!r}).",
                )
            )

        # 3. Acceptance Criteria count (3-6) and >=1 negative/boundary keyword
        if not (3 <= len(ac_list) <= 6):
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_AC_RANGE",
                    rec_id,
                    f"Child must have 3-6 Acceptance Criteria (found {len(ac_list)}).",
                )
            )
        if not _has_negative_or_boundary_keyword(ac_list):
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_AC_NEGATIVE",
                    rec_id,
                    "Child Acceptance Criteria must include >=1 negative/boundary keyword (e.g. reject/tolak/error/invalid/fail/duplicate/timeout/limit/kosong/cegah).",
                )
            )

        # 4. Non-empty Out of Scope
        if out_of_scope.lower() in EMPTY_SENTINELS:
            findings.append(
                Finding(
                    "FAIL",
                    "STORY_OUT_OF_SCOPE",
                    rec_id,
                    "Child 'Out of Scope' must be non-empty.",
                )
            )

    return findings


def audit_qc(records: list[dict[str, Any]], *, valid_child_ids: set[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    if not records:
        findings.append(Finding("FAIL", "QC_EMPTY_INPUT", "-", "No QC records found."))
        return findings

    seen_tc_ids: set[str] = set()

    for idx, rec in enumerate(records, start=1):
        tc_id = _clean(rec.get("TC ID")) or f"row#{idx}"
        if _clean(rec.get("TC ID")):
            if tc_id in seen_tc_ids:
                findings.append(Finding("FAIL", "QC_DUPLICATE_TC_ID", tc_id, f"Duplicate TC ID {tc_id!r}."))
            seen_tc_ids.add(tc_id)

        # 1. Required fields
        for field_name in QC_REQUIRED_FIELDS:
            val = _clean(rec.get(field_name))
            if not val:
                findings.append(
                    Finding(
                        "FAIL",
                        "QC_REQUIRED_FIELD",
                        tc_id,
                        f"Missing required field '{field_name}'.",
                    )
                )

        # Optional cross-file Backlog Record ID validation
        backlog_ref = _clean(rec.get("Backlog Record ID"))
        if valid_child_ids is not None and backlog_ref and backlog_ref not in valid_child_ids:
            findings.append(
                Finding(
                    "FAIL",
                    "QC_ORPHAN_BACKLOG_REF",
                    tc_id,
                    f"Backlog Record ID {backlog_ref!r} does not match any Child record in Backlog.",
                )
            )

        # 2. Test Type allowlist
        test_type_raw = _clean(rec.get("Test Type"))
        if test_type_raw.lower() not in QC_ALLOWED_TEST_TYPES:
            findings.append(
                Finding(
                    "FAIL",
                    "QC_INVALID_TEST_TYPE",
                    tc_id,
                    f"Invalid Test Type {test_type_raw!r}; allowed values: {sorted(QC_ALLOWED_TEST_TYPES)}.",
                )
            )

        # 3. Triage requirements for Fail / Failed / Flaky
        status_raw = _clean(rec.get("Status"))
        status_norm = status_raw.lower()
        defect_cat = _clean(rec.get("Flaky / Defect Category"))
        feedback_note = _clean(rec.get("Feedback Note"))

        if status_norm in QC_TRIAGE_REQUIRED_STATUSES:
            if not defect_cat:
                findings.append(
                    Finding(
                        "FAIL",
                        "QC_MISSING_DEFECT_CATEGORY",
                        tc_id,
                        f"Status={status_raw!r} requires non-empty 'Flaky / Defect Category'.",
                    )
                )
            elif defect_cat not in CANONICAL_DEFECT_CATEGORIES:
                findings.append(
                    Finding(
                        "FAIL",
                        "QC_INVALID_DEFECT_CATEGORY",
                        tc_id,
                        f"Invalid 'Flaky / Defect Category' {defect_cat!r}; expected one of {sorted(CANONICAL_DEFECT_CATEGORIES)}.",
                    )
                )

            if not feedback_note:
                findings.append(
                    Finding(
                        "FAIL",
                        "QC_MISSING_FEEDBACK_NOTE",
                        tc_id,
                        f"Status={status_raw!r} requires non-empty 'Feedback Note'.",
                    )
                )
        elif defect_cat and defect_cat not in CANONICAL_DEFECT_CATEGORIES:
            findings.append(
                Finding(
                    "FAIL",
                    "QC_INVALID_DEFECT_CATEGORY",
                    tc_id,
                    f"Invalid 'Flaky / Defect Category' {defect_cat!r}; expected one of {sorted(CANONICAL_DEFECT_CATEGORIES)}.",
                )
            )

    return findings


def load_story_records(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _load_json_records(path)
    if suffix == ".csv":
        return _load_csv_records(path)
    if suffix in (".md", ".markdown"):
        return _parse_stories_markdown(path)
    raise ValueError(f"Unsupported story file extension {suffix!r}; expected .md, .json, or .csv.")


def load_qc_records(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _load_json_records(path)
    if suffix == ".csv":
        return _load_csv_records(path)
    raise ValueError(f"Unsupported QC file extension {suffix!r}; expected .json or .csv.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit Lark Base User Stories (Parent-Child) and QC Backlog files."
    )
    parser.add_argument(
        "--target",
        required=True,
        choices=("story", "qc"),
        help="Audit target: 'story' (.md/.json/.csv) or 'qc' (.json/.csv).",
    )
    parser.add_argument(
        "path",
        type=Path,
        help="Path to the story or QC file to audit.",
    )
    parser.add_argument(
        "--backlog",
        type=Path,
        default=None,
        help="Optional backlog_records.json/.md path to cross-check QC Backlog Record IDs.",
    )
    args = parser.parse_args(argv)

    if not args.path.is_file():
        print(f"[FAIL] File not found: {args.path}", file=sys.stderr)
        return 1

    try:
        if args.target == "story":
            records = load_story_records(args.path)
            findings = audit_stories(records)
            parents = sum(1 for r in records if _clean(r.get("Hierarchy Level")).lower() == "parent")
            children = sum(1 for r in records if _clean(r.get("Hierarchy Level")).lower() == "child")
            summary_detail = f"{len(records)} records ({parents} Parents, {children} Children)"
        else:
            records = load_qc_records(args.path)
            valid_child_ids: set[str] | None = None
            if args.backlog is not None:
                if not args.backlog.is_file():
                    print(f"[FAIL] Backlog file not found: {args.backlog}", file=sys.stderr)
                    return 1
                backlog_records = load_story_records(args.backlog)
                valid_child_ids = {
                    _clean(r.get("Record ID"))
                    for r in backlog_records
                    if _clean(r.get("Hierarchy Level")).lower() == "child" and _clean(r.get("Record ID"))
                }
            findings = audit_qc(records, valid_child_ids=valid_child_ids)
            triage_rows = sum(
                1 for r in records if _clean(r.get("Status")).lower() in QC_TRIAGE_REQUIRED_STATUSES
            )
            summary_detail = f"{len(records)} QC records ({triage_rows} Fail/Flaky triage rows)"
    except Exception as exc:
        print(f"[FAIL] Unable to parse {args.path}: {exc}", file=sys.stderr)
        return 1

    fail_findings = [f for f in findings if f.severity == "FAIL"]
    warn_findings = [f for f in findings if f.severity == "WARN"]

    for w in warn_findings:
        print(f"[WARN] [{w.code}] ({w.record_id}) {w.message}")
    for f in fail_findings:
        print(f"[FAIL] [{f.code}] ({f.record_id}) {f.message}", file=sys.stderr)

    if fail_findings:
        print(
            f"[FAIL] audit_user_story ({args.target}) failed on {args.path} "
            f"({summary_detail}, {len(fail_findings)} error(s)).",
            file=sys.stderr,
        )
        return 1

    print(f"[PASS] audit_user_story ({args.target}) passed on {args.path} ({summary_detail}, 0 errors).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
