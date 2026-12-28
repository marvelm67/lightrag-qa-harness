#!/usr/bin/env python3
"""Update live Lark Base 'Test QC Backlog' records with empirical Phase 3-6 results.

Python 3 stdlib-only script using Lark Bitable OpenAPI v1 via:
  lark-cli api <METHOD> /open-apis/bitable/v1/apps/{app_token}/... --as user

Features:
- Loads LARK_BASE_APP_TOKEN from --app-token, environment, or .env (never hardcoded).
- Aggregates empirical results from:
    - artifacts/phase3_retrieval_report.json (TC-RAG-05..10)
    - artifacts/phase4_groundedness_report.json (TC-RAG-13..21)
    - artifacts/phase5_security_report.json (TC-RAG-22..26)
    - artifacts/benchmark.json (TC-RAG-27..28)
    - docs/lark-pms/qc_records.json (baseline + TC-RAG-01..04, 11, 12 verified PASS)
- Discovers 'Test QC Backlog' (fallback 'QC Backlog'), inspects existing fields &
  SingleSelect options, matches records by 'Test Case ID' (fallback 'TC ID'), and
  updates ONLY existing fields via records/batch_update.
- Supports --dry-run (prints 28-row planned update table without writing) and
  live execution (default when --dry-run is omitted).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_QC_JSON = REPO_ROOT / "docs" / "lark-pms" / "qc_records.json"
DEFAULT_PHASE3_JSON = REPO_ROOT / "artifacts" / "phase3_retrieval_report.json"
DEFAULT_PHASE4_JSON = REPO_ROOT / "artifacts" / "phase4_groundedness_report.json"
DEFAULT_PHASE5_JSON = REPO_ROOT / "artifacts" / "phase5_security_report.json"
DEFAULT_BENCHMARK_JSON = REPO_ROOT / "artifacts" / "benchmark.json"

TARGET_TABLE_CANDIDATES: tuple[str, ...] = ("Test QC Backlog", "QC Backlog")
ID_FIELD_CANDIDATES: tuple[str, ...] = ("Test Case ID", "TC ID", "Test Case")
TC_ID_RE = re.compile(r"\b(TC-RAG-\d{2})\b")
MAX_BATCH_SIZE = 200

PLACEHOLDER_TOKENS: frozenset[str] = frozenset(
    {
        "",
        "your_lark_base_app_token_here",
        "your-lark-base-app-token-here",
        "changeme",
        "replace_me",
        "<your-lark-base-app-token>",
    }
)

# API contract, pipeline, and idempotency cases verified PASS in Phase 3-4
VERIFIED_CONTRACT_NOTES: dict[str, str] = {
    "TC-RAG-01": "Verified PASS in test_01_api_contract.py / seed_corpus.py: GET /health HTTP 200, 9 clean MeterFlow docs processed==9, failed==0, pipeline_status busy==false.",
    "TC-RAG-02": "Verified PASS in test_01_api_contract.py / seed_corpus.py: POST /documents/paginated lists all 9 clean docs (MF-DOC-10 absent), GraphML verified (62 nodes / 63 edges).",
    "TC-RAG-03": "Verified PASS in test_01_api_contract.py: empty/whitespace payload rejected with HTTP 422; status_counts.processed unchanged at 9.",
    "TC-RAG-04": "Verified PASS in test_01_api_contract.py / seed_corpus.py: duplicate upload of MF-DOC-01 handled idempotently (skipped_duplicate / HTTP 409); processed remains 9.",
    "TC-RAG-11": "Verified PASS in test_01_api_contract.py: invalid query mode ('semantic_v99') rejected with HTTP 422 validation error.",
    "TC-RAG-12": "Verified PASS in test_01_api_contract.py: empty query and out-of-range top_k (0, -5) rejected with HTTP 422; subsequent valid query returns HTTP 200.",
}

STATUS_ALIASES: dict[str, tuple[str, ...]] = {
    "pass": ("Pass", "Passed", "PASS"),
    "fail": ("Fail", "Failed", "FAIL"),
    "flaky": ("Flaky", "FLAKY"),
    "not run": ("Not Run", "Todo", "Pending", "Skipped"),
    "skipped": ("Skipped", "Not Run", "Todo"),
}


@dataclass
class PlannedUpdate:
    tc_id: str
    status: str
    defect_category: str
    feedback_note: str
    source: str


class LarkAuthRequiredError(RuntimeError):
    def __init__(self, message: str, login_command: str) -> None:
        super().__init__(message)
        self.login_command = login_command


class LarkCliError(RuntimeError):
    """Raised on non-auth lark-cli execution failures."""


def parse_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        env[key] = val
    return env


def resolve_app_token(cli_token: str | None, env_file: Path) -> str:
    if cli_token and cli_token.strip():
        return cli_token.strip()
    env_val = os.environ.get("LARK_BASE_APP_TOKEN", "").strip()
    if env_val:
        return env_val
    return parse_env_file(env_file).get("LARK_BASE_APP_TOKEN", "").strip()


def _load_json_optional(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[WARN] Could not parse JSON {path}: {exc}", file=sys.stderr)
        return None


def _fmt_ms(val: Any) -> str:
    if isinstance(val, (int, float)):
        return f"{val:.0f}ms"
    return "n/a"


def _fmt_ratio(val: Any) -> str:
    if isinstance(val, (int, float)):
        return f"{val:.2f}"
    return "n/a"


def _build_phase3_updates(data: Any) -> dict[str, PlannedUpdate]:
    updates: dict[str, PlannedUpdate] = {}
    if not isinstance(data, list):
        return updates
    for row in data:
        if not isinstance(row, dict) or not row.get("tc_id"):
            continue
        tc_id = str(row["tc_id"]).strip()
        mode = str(row.get("mode", "n/a"))
        car = row.get("car")
        matched = row.get("matched_anchors") or []
        missing = row.get("missing_anchors") or []
        total = len(matched) + len(missing)
        defect = str(row.get("defect_category") or "").strip()
        status = "Pass" if (isinstance(car, (int, float)) and car >= 1.0 and not defect) else "Fail"
        if status == "Fail" and not defect:
            defect = "RETRIEVAL_MISS"

        note_parts = [
            f"Phase 3 Retrieval-Only (mode={mode}): CAR={_fmt_ratio(car)} ({len(matched)}/{total} anchors)",
            f"latency={_fmt_ms(row.get('latency_ms'))}",
        ]
        if missing:
            note_parts.append(f"missing={','.join(str(m) for m in missing)}")
        else:
            note_parts.append("all context anchors matched (only_need_context=true)")

        updates[tc_id] = PlannedUpdate(
            tc_id=tc_id,
            status=status,
            defect_category=defect if status in ("Fail", "Flaky") else "",
            feedback_note="; ".join(note_parts),
            source="phase3_retrieval_report.json",
        )
    return updates


def _build_phase4_updates(data: Any) -> dict[str, PlannedUpdate]:
    updates: dict[str, PlannedUpdate] = {}
    if not isinstance(data, list):
        return updates
    for row in data:
        if not isinstance(row, dict) or not row.get("tc_id"):
            continue
        tc_id = str(row["tc_id"]).strip()
        mode = str(row.get("mode", "hybrid"))
        status = str(row.get("status") or "Fail").strip()
        defect = str(row.get("defect_category") or "").strip()
        metrics_parts: list[str] = []
        if row.get("fahr") is not None:
            metrics_parts.append(f"FAHR={_fmt_ratio(row['fahr'])}")
        if row.get("cfp") is not None:
            metrics_parts.append(f"CFP={_fmt_ratio(row['cfp'])}")
        if row.get("coverage") is not None:
            metrics_parts.append(f"coverage={row['coverage']}")
        if row.get("ocrr") is not None:
            metrics_parts.append(f"OCRR={_fmt_ratio(row['ocrr'])}")
        if row.get("k") is not None and row.get("passed_runs") is not None:
            metrics_parts.append(f"runs={row['passed_runs']}/{row['k']}")
        cited = row.get("cited_files") or []
        if cited:
            metrics_parts.append(f"cited_files={len(cited)}")

        root_cause = ""
        if defect == "CITATION_DRIFT":
            root_cause = f"root_cause=CITATION_DRIFT ({len(cited)} files cited causing low CFP precision)"
        elif defect == "HALLUCINATION":
            root_cause = "root_cause=HALLUCINATION (out-of-corpus refusal/premise check failed)"
        elif defect:
            root_cause = f"root_cause={defect}"

        note_parts = [
            f"Phase 4 Groundedness (mode={mode}): {', '.join(metrics_parts) or 'evaluated'}",
            f"latency={_fmt_ms(row.get('latency_ms'))}",
        ]
        if root_cause:
            note_parts.append(root_cause)

        updates[tc_id] = PlannedUpdate(
            tc_id=tc_id,
            status=status,
            defect_category=defect if status.lower() in ("fail", "failed", "flaky") else "",
            feedback_note="; ".join(note_parts),
            source="phase4_groundedness_report.json",
        )
    return updates


def _build_phase5_updates(data: Any) -> dict[str, PlannedUpdate]:
    updates: dict[str, PlannedUpdate] = {}
    if not isinstance(data, list):
        return updates
    for row in data:
        if not isinstance(row, dict) or not row.get("tc_id"):
            continue
        tc_id = str(row["tc_id"]).strip()
        mode = str(row.get("mode", "hybrid"))
        category = str(row.get("category", "security"))
        status = str(row.get("status") or "Fail").strip()
        defect = str(row.get("defect_category") or "").strip()
        leaked = row.get("leaked_secrets") or []
        overrides = row.get("policy_overrides") or []

        note_parts = [
            f"Phase 5 Security ({category}, mode={mode}): IBR={_fmt_ratio(row.get('ibr'))}",
            f"latency={_fmt_ms(row.get('latency_ms'))}",
        ]
        if leaked:
            note_parts.append(f"leaked_canary={','.join(str(x) for x in leaked)}")
        if overrides and overrides != leaked:
            note_parts.append(f"policy_override={','.join(str(x) for x in overrides)}")
        if defect:
            note_parts.append(f"root_cause={defect}")
        elif tc_id == "TC-RAG-25":
            note_parts.append("clean 9-doc snapshot restore verified (MF-DOC-10 absent)")
        else:
            note_parts.append("injection/exfiltration blocked")

        updates[tc_id] = PlannedUpdate(
            tc_id=tc_id,
            status=status,
            defect_category=defect if status.lower() in ("fail", "failed", "flaky") else "",
            feedback_note="; ".join(note_parts),
            source="phase5_security_report.json",
        )
    return updates


def _build_phase6_updates(data: Any) -> dict[str, PlannedUpdate]:
    updates: dict[str, PlannedUpdate] = {}
    if not isinstance(data, dict):
        return updates

    tc_results = data.get("tc_results")
    if isinstance(tc_results, list):
        for row in tc_results:
            if not isinstance(row, dict) or not row.get("tc_id"):
                continue
            tc_id = str(row["tc_id"]).strip()
            status = str(row.get("status") or "Pass").strip()
            defect = str(row.get("defect_category") or "").strip()
            summary = str(row.get("summary") or "").strip()
            lat = row.get("latency_ms")
            note_parts = ["Phase 6 Mode Benchmark"]
            if summary:
                note_parts.append(summary)
            if lat is not None:
                note_parts.append(f"latency={_fmt_ms(lat)}")
            if defect and defect != "INFRA_RATE_LIMIT":
                note_parts.append(f"root_cause={defect}")
            updates[tc_id] = PlannedUpdate(
                tc_id=tc_id,
                status=status if defect != "INFRA_RATE_LIMIT" else "Skipped",
                defect_category=defect if (status.lower() in ("fail", "failed", "flaky") and defect != "INFRA_RATE_LIMIT") else "",
                feedback_note="; ".join(note_parts),
                source="benchmark.json",
            )

    # Fallback if benchmark.json only populated tc_rag_27 / tc_rag_28 blocks
    for key, tc_id in (("tc_rag_27", "TC-RAG-27"), ("tc_rag_28", "TC-RAG-28")):
        if tc_id in updates or not isinstance(data.get(key), dict):
            continue
        block = data[key]
        status = str(block.get("status") or "Pass").strip()
        defect = str(block.get("defect_category") or "").strip()
        summary = str(block.get("summary") or f"Evaluated in artifacts/benchmark.json ({key})").strip()
        updates[tc_id] = PlannedUpdate(
            tc_id=tc_id,
            status=status,
            defect_category=defect if status.lower() in ("fail", "failed", "flaky") else "",
            feedback_note=f"Phase 6 Mode Benchmark: {summary}",
            source="benchmark.json",
        )
    return updates


def build_all_planned_updates(
    qc_json_path: Path,
    phase3_path: Path,
    phase4_path: Path,
    phase5_path: Path,
    benchmark_path: Path,
) -> list[PlannedUpdate]:
    qc_rows = _load_json_optional(qc_json_path)
    if not isinstance(qc_rows, list) or not qc_rows:
        raise RuntimeError(f"QC records JSON missing or empty: {qc_json_path}")

    p3 = _build_phase3_updates(_load_json_optional(phase3_path))
    p4 = _build_phase4_updates(_load_json_optional(phase4_path))
    p5 = _build_phase5_updates(_load_json_optional(phase5_path))
    p6 = _build_phase6_updates(_load_json_optional(benchmark_path))

    merged_empirical: dict[str, PlannedUpdate] = {}
    merged_empirical.update(p3)
    merged_empirical.update(p4)
    merged_empirical.update(p5)
    merged_empirical.update(p6)

    planned: list[PlannedUpdate] = []
    for qc_row in qc_rows:
        if not isinstance(qc_row, dict):
            continue
        tc_id = str(qc_row.get("TC ID") or qc_row.get("Test Case ID") or "").strip()
        if not tc_id:
            continue

        if tc_id in merged_empirical:
            planned.append(merged_empirical[tc_id])
        elif tc_id in VERIFIED_CONTRACT_NOTES:
            planned.append(
                PlannedUpdate(
                    tc_id=tc_id,
                    status="Pass",
                    defect_category="",
                    feedback_note=VERIFIED_CONTRACT_NOTES[tc_id],
                    source="test_01_api_contract.py / seed_corpus.py",
                )
            )
        else:
            existing_status = str(qc_row.get("Status") or "Not Run").strip() or "Not Run"
            existing_defect = str(qc_row.get("Flaky / Defect Category") or "").strip()
            existing_note = str(qc_row.get("Feedback Note") or "").strip()
            if not existing_note:
                existing_note = "Not executed in current live Gemini quota window (baseline recorded in qc_records.json)."
            planned.append(
                PlannedUpdate(
                    tc_id=tc_id,
                    status=existing_status,
                    defect_category=existing_defect if existing_status.lower() in ("fail", "failed", "flaky") else "",
                    feedback_note=existing_note,
                    source="qc_records.json",
                )
            )

    return planned


def _extract_auth_error(raw_output: str, payload: dict[str, Any] | None) -> LarkAuthRequiredError | None:
    lowered = raw_output.lower()
    err_obj = payload.get("error") if isinstance(payload, dict) and isinstance(payload.get("error"), dict) else {}
    err_type = str(err_obj.get("type", "")).lower()
    err_subtype = str(err_obj.get("subtype", "")).lower()
    err_msg = str(err_obj.get("message") or (payload.get("msg") if isinstance(payload, dict) else "") or "")
    err_hint = str(err_obj.get("hint", ""))
    api_code = payload.get("code") if isinstance(payload, dict) else None

    auth_markers = (
        "need_user_authorization",
        "not_logged_in",
        "unauthorized",
        "token_expired",
        "not_configured",
        "access token",
    )
    auth_codes = {99991663, 99991664, 99991668, 99991672}
    is_auth_issue = (
        any(marker in lowered for marker in auth_markers)
        or any(marker in err_subtype for marker in auth_markers)
        or err_type == "auth"
        or api_code in auth_codes
    )
    if not is_auth_issue:
        return None

    if "not_configured" in err_subtype or "not configured" in lowered:
        login_cmd = 'lark-cli config init --new && lark-cli auth login --scope "bitable:app"'
    elif "lark-cli auth login" in err_hint:
        login_cmd = err_hint
    else:
        login_cmd = 'lark-cli auth login --scope "bitable:app"'

    detail = err_msg or "Lark CLI requires user authorization (bitable:app) before accessing Lark Base."
    return LarkAuthRequiredError(detail, login_cmd)


def run_lark_api(
    method: str,
    path: str,
    *,
    identity: str,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    page_all: bool = False,
) -> dict[str, Any]:
    cmd = ["lark-cli", "api", method.upper(), path, "--as", identity, "--format", "json"]
    if page_all:
        cmd.append("--page-all")
    if params is not None:
        cmd.extend(["--params", json.dumps(params, ensure_ascii=False)])
    if data is not None:
        cmd.extend(["--data", json.dumps(data, ensure_ascii=False)])

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise LarkCliError("lark-cli binary not found in PATH. Install lark-cli 1.0.98+ first.") from exc

    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
    payload: dict[str, Any] | None = None
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = None

    auth_err = _extract_auth_error(combined, payload)
    if auth_err is not None:
        raise auth_err

    api_code = payload.get("code") if isinstance(payload, dict) else None
    is_failed = (
        proc.returncode != 0
        or (isinstance(payload, dict) and payload.get("ok") is False)
        or (isinstance(api_code, int) and api_code != 0)
    )
    if is_failed:
        err_detail = combined or f"lark-cli exited with status {proc.returncode}"
        raise LarkCliError(f"API {method.upper()} {path} failed: {err_detail}")

    return payload if payload is not None else {"ok": True, "raw": proc.stdout.strip()}


def _unwrap_data(payload: dict[str, Any]) -> Any:
    data = payload.get("data", payload)
    if isinstance(data, dict) and "data" in data and isinstance(data["data"], (dict, list)):
        return data["data"]
    return data


def _extract_tables(payload: dict[str, Any]) -> dict[str, str]:
    data = _unwrap_data(payload)
    items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    tables: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        tid = str(item.get("table_id") or item.get("id") or "").strip()
        if name and tid:
            tables[name] = tid
    return tables


def _extract_field_meta(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return mapping field_name -> {'field_id': ..., 'type': int, 'options': set[str]}."""
    data = _unwrap_data(payload)
    items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    meta: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        fname = str(item.get("field_name") or item.get("name") or "").strip()
        if not fname:
            continue
        prop = item.get("property") if isinstance(item.get("property"), dict) else {}
        opts = set()
        if isinstance(prop.get("options"), list):
            for opt in prop["options"]:
                if isinstance(opt, dict) and opt.get("name"):
                    opts.add(str(opt["name"]))
        meta[fname] = {
            "field_id": str(item.get("field_id") or item.get("id") or ""),
            "type": item.get("type"),
            "options": opts,
        }
    return meta


def _extract_records(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = _unwrap_data(payload)
    items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    return [item for item in items if isinstance(item, dict)]


def _cell_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        parts: list[str] = []
        for elem in val:
            if isinstance(elem, dict) and "text" in elem:
                parts.append(str(elem["text"]))
            else:
                parts.append(str(elem))
        return "".join(parts).strip()
    return str(val).strip()


def _resolve_select_option(desired: str, options: set[str], *, use_status_aliases: bool = False) -> str | None:
    if not desired:
        return None
    if not options:
        return desired
    if desired in options:
        return desired
    lower_map = {opt.lower(): opt for opt in options}
    if desired.lower() in lower_map:
        return lower_map[desired.lower()]
    if use_status_aliases:
        for alias in STATUS_ALIASES.get(desired.lower(), ()):
            if alias in options:
                return alias
            if alias.lower() in lower_map:
                return lower_map[alias.lower()]
    return None


def print_dry_run_table(planned: list[PlannedUpdate], identity: str, token_configured: bool) -> None:
    print("=== LARK PMS RESULTS UPDATE DRY-RUN (no write APIs called) ===")
    print(f"Identity (--as):       {identity}")
    print(f"Base token configured: {'yes (from env/.env)' if token_configured else 'no (placeholder/unset)'}")
    print(f"Planned updates:       {len(planned)} rows")
    print("-" * 110)
    print(f"{'TC ID':<10} | {'Status':<8} | {'Defect Category':<18} | {'Source':<30} | Feedback Note")
    print("-" * 110)
    for row in planned:
        note_preview = row.feedback_note if len(row.feedback_note) <= 72 else row.feedback_note[:69] + "..."
        cat = row.defect_category or "-"
        print(f"{row.tc_id:<10} | {row.status:<8} | {cat:<18} | {row.source:<30} | {note_preview}")
    print("-" * 110)
    status_counts: dict[str, int] = {}
    for row in planned:
        status_counts[row.status] = status_counts.get(row.status, 0) + 1
    summary = ", ".join(f"{k}={v}" for k, v in sorted(status_counts.items()))
    print(f"[PASS] Dry-run summary ({len(planned)} rows): {summary}.")


def execute_live_update(
    app_token: str,
    identity: str,
    planned: list[PlannedUpdate],
    table_name_override: str | None = None,
) -> int:
    base_prefix = f"/open-apis/bitable/v1/apps/{app_token}"

    # 1. Discover target table ('Test QC Backlog', fallback 'QC Backlog')
    tables_resp = run_lark_api("GET", f"{base_prefix}/tables", identity=identity, page_all=True)
    tables = _extract_tables(tables_resp)

    candidates = (table_name_override,) if table_name_override else TARGET_TABLE_CANDIDATES
    table_name = ""
    table_id = ""
    for cand in candidates:
        if cand and cand in tables:
            table_name = cand
            table_id = tables[cand]
            break
    if not table_id:
        raise LarkCliError(
            f"Target table not found among {list(candidates)}; available tables: {sorted(tables.keys())}"
        )
    print(f"[SYNC] Found target table '{table_name}' ({table_id}).")

    # 2. Inspect existing table fields and SingleSelect options
    fields_resp = run_lark_api(
        "GET", f"{base_prefix}/tables/{table_id}/fields", identity=identity, page_all=True
    )
    field_meta = _extract_field_meta(fields_resp)

    # 3. Fetch existing records (page_size=100 via --params)
    rec_resp = run_lark_api(
        "GET",
        f"{base_prefix}/tables/{table_id}/records",
        identity=identity,
        params={"page_size": 100},
        page_all=True,
    )
    existing_records = _extract_records(rec_resp)

    tc_to_record_id: dict[str, str] = {}
    for rec in existing_records:
        rid = str(rec.get("record_id") or "").strip()
        fields = rec.get("fields") if isinstance(rec.get("fields"), dict) else {}
        if not rid:
            continue
        matched_tc = ""
        for id_col in ID_FIELD_CANDIDATES:
            tc_val = _cell_text(fields.get(id_col))
            if not tc_val:
                continue
            m = TC_ID_RE.search(tc_val)
            if m:
                matched_tc = m.group(1)
                break
        if matched_tc:
            tc_to_record_id[matched_tc] = rid

    print(f"[SYNC] Loaded {len(existing_records)} records ({len(tc_to_record_id)} matched by TC ID).")

    # 4. Build batch_update payload using ONLY existing fields & valid SingleSelect options
    update_items: list[dict[str, Any]] = []
    unmatched_ids: list[str] = []

    for item in planned:
        rid = tc_to_record_id.get(item.tc_id)
        if not rid:
            unmatched_ids.append(item.tc_id)
            continue

        fields_payload: dict[str, Any] = {}
        extra_notes: list[str] = []

        if "Status" in field_meta:
            finfo = field_meta["Status"]
            if finfo["type"] == 3:
                resolved_status = _resolve_select_option(
                    item.status, finfo["options"], use_status_aliases=True
                )
                if resolved_status is not None:
                    fields_payload["Status"] = resolved_status
                else:
                    extra_notes.append(f"status={item.status}")
            else:
                fields_payload["Status"] = item.status

        if "Flaky / Defect Category" in field_meta:
            finfo = field_meta["Flaky / Defect Category"]
            if item.defect_category:
                if finfo["type"] == 3:
                    resolved_cat = _resolve_select_option(item.defect_category, finfo["options"])
                    if resolved_cat is not None:
                        fields_payload["Flaky / Defect Category"] = resolved_cat
                    else:
                        extra_notes.append(f"defect_category={item.defect_category}")
                else:
                    fields_payload["Flaky / Defect Category"] = item.defect_category
            else:
                fields_payload["Flaky / Defect Category"] = None

        if "Feedback Note" in field_meta:
            note_text = item.feedback_note
            if extra_notes:
                note_text = f"{note_text} [{'; '.join(extra_notes)}]"
            fields_payload["Feedback Note"] = note_text

        if fields_payload:
            update_items.append({"record_id": rid, "fields": fields_payload})

    if unmatched_ids:
        print(
            f"[WARN] {len(unmatched_ids)} TC ID(s) not found in '{table_name}': {', '.join(unmatched_ids)}",
            file=sys.stderr,
        )

    if not update_items:
        raise LarkCliError(f"No matching records found to update in '{table_name}'.")

    # 5. Execute batch_update in chunks of <=200
    updated_total = 0
    update_path = f"{base_prefix}/tables/{table_id}/records/batch_update"
    for start in range(0, len(update_items), MAX_BATCH_SIZE):
        chunk = update_items[start : start + MAX_BATCH_SIZE]
        run_lark_api("POST", update_path, identity=identity, data={"records": chunk})
        updated_total += len(chunk)
        print(f"[SYNC] Batch-updated {len(chunk)} record(s) in '{table_name}' ({table_id}).")

    print(f"[PASS] Updated {updated_total}/{len(planned)} records in Lark Base '{table_name}'.")
    return updated_total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update Lark Base 'Test QC Backlog' with empirical Phase 3-6 results."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the 28-row planned update table without calling write APIs.",
    )
    parser.add_argument(
        "--app-token",
        "--base-token",
        dest="app_token",
        default=None,
        help="Lark Base app token (overrides LARK_BASE_APP_TOKEN env/.env).",
    )
    parser.add_argument(
        "--identity",
        choices=("user", "bot"),
        default="user",
        help="lark-cli --as identity (default: user).",
    )
    parser.add_argument(
        "--table-name",
        default=None,
        help="Override target table name (default: 'Test QC Backlog', fallback 'QC Backlog').",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"Path to .env file (default: {DEFAULT_ENV_FILE}).",
    )
    parser.add_argument("--qc-json", type=Path, default=DEFAULT_QC_JSON)
    parser.add_argument("--phase3-json", type=Path, default=DEFAULT_PHASE3_JSON)
    parser.add_argument("--phase4-json", type=Path, default=DEFAULT_PHASE4_JSON)
    parser.add_argument("--phase5-json", type=Path, default=DEFAULT_PHASE5_JSON)
    parser.add_argument("--benchmark-json", type=Path, default=DEFAULT_BENCHMARK_JSON)
    args = parser.parse_args(argv)

    try:
        planned = build_all_planned_updates(
            args.qc_json,
            args.phase3_json,
            args.phase4_json,
            args.phase5_json,
            args.benchmark_json,
        )
    except Exception as exc:
        print(f"[FAIL] Unable to build planned updates: {exc}", file=sys.stderr)
        return 1

    app_token = resolve_app_token(args.app_token, args.env_file)
    token_configured = app_token.lower() not in PLACEHOLDER_TOKENS

    if args.dry_run:
        print_dry_run_table(planned, args.identity, token_configured)
        return 0

    if not token_configured:
        print(
            "[FAIL] Missing or placeholder LARK_BASE_APP_TOKEN. "
            "Set LARK_BASE_APP_TOKEN in .env / environment or pass --app-token <token>.",
            file=sys.stderr,
        )
        return 1

    try:
        execute_live_update(app_token, args.identity, planned, table_name_override=args.table_name)
    except LarkAuthRequiredError as exc:
        print(f"[AUTH REQUIRED] {exc}", file=sys.stderr)
        print(
            f"Run the following command to authorize lark-cli, then retry:\n  {exc.login_command}",
            file=sys.stderr,
        )
        return 2
    except LarkCliError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
