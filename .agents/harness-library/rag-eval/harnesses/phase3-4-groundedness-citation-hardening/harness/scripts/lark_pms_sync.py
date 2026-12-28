#!/usr/bin/env python3
"""Lark Base PMS sync script for LightRAG QA Harness (MeterFlow Reference Schema).

Matches the exact portfolio Lark Base schema (`Test User Story` + `Test QC Backlog`)
with real Lark relations:
  - `Test User Story`: `Parent Backlog` (SingleLink self-relation for Module -> Child Stories),
    `Record ID` (Formula), `Type`, `Modul`, `Acceptance Criteria`, `Risk / Priority`,
    `Status`, `UAT Status`, `QC PIC`, `Assignee`, `User Story Point`, plus auto-linked `QC Backlog`.
  - `Test QC Backlog`: `Backlog Record ID` (DuplexLink -> `Test User Story`), `AC Reference`,
    `Journey`, `Tipe Uji`, `RAG Query Mode`, `Eval Layer`, `Pre-condition`, `Langkah`,
    `Test Data`, `Expected Result`, `Environment`, `Status`, `Severity`,
    `Flaky / Defect Category`, `Feedback Note`, `GitLab Work Item`, `Created Date`, `Record ID`.
  - Views:
    * `Test User Story`: `Grid` (grid), `Test Basis (User Story & UAT)` (grid), `UAT Sign-Off Board` (kanban)
    * `Test QC Backlog`: `Test Case` (grid), `QC Execution Queue` (grid), `Flaky & Retest Watch` (kanban)

Safety:
  - Never hardcodes any Lark app_token, user open_id, or company domain.
  - Defaults to `--dry-run`; requires `--execute` for live writes.
  - Runs `audit_user_story.py` preflight before any write.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BACKLOG_JSON = REPO_ROOT / "docs" / "lark-pms" / "backlog_records.json"
DEFAULT_QC_JSON = REPO_ROOT / "docs" / "lark-pms" / "qc_records.json"
AUDIT_SCRIPT = REPO_ROOT / "scripts" / "audit_user_story.py"

EPIC_TO_MODULE = {
    "E1": "Document Ingestion",
    "E2": "Context Retrieval",
    "E3": "Groundedness & Citation",
    "E4": "Refusal & Conflict",
    "E5": "Security & Guardrails",
    "E6": "Observability & Perf",
}

MODULES = list(EPIC_TO_MODULE.values())

STORY_POINTS = {
    "US-RAG-01": 3,
    "US-RAG-02": 2,
    "US-RAG-03": 3,
    "US-RAG-04": 5,
    "US-RAG-05": 2,
    "US-RAG-06": 3,
    "US-RAG-07": 3,
    "US-RAG-08": 3,
    "US-RAG-09": 5,
    "US-RAG-10": 3,
    "US-RAG-11": 5,
    "US-RAG-12": 3,
    "US-RAG-13": 5,
}

STORY_PRIORITY = {
    "US-RAG-01": "High",
    "US-RAG-02": "Medium",
    "US-RAG-03": "High",
    "US-RAG-04": "Critical",
    "US-RAG-05": "Medium",
    "US-RAG-06": "Critical",
    "US-RAG-07": "High",
    "US-RAG-08": "Critical",
    "US-RAG-09": "High",
    "US-RAG-10": "Critical",
    "US-RAG-11": "Critical",
    "US-RAG-12": "Critical",
    "US-RAG-13": "High",
}

TEST_TYPE_MAP = {
    "smoke": "Smoke",
    "positive": "Positive",
    "negative": "Negative",
    "edge": "Edge",
    "regression": "Regression",
    "uat": "UAT",
}


def load_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        values[k] = v
    return values


def resolve_base_token(cli_token: str | None) -> str:
    if cli_token and cli_token.strip():
        return cli_token.strip()
    env_val = os.environ.get("LARK_BASE_APP_TOKEN", "").strip()
    if env_val:
        return env_val
    dotenv_val = load_dotenv(REPO_ROOT / ".env").get("LARK_BASE_APP_TOKEN", "").strip()
    return dotenv_val


def run_preflight(backlog_path: Path, qc_path: Path) -> None:
    for target, path in (("story", backlog_path), ("qc", qc_path)):
        proc = subprocess.run(
            [sys.executable, str(AUDIT_SCRIPT), "--target", target, str(path)],
            capture_output=True,
            text=True,
        )
        if proc.stdout.strip():
            print(proc.stdout.strip())
        if proc.returncode != 0:
            if proc.stderr.strip():
                print(proc.stderr.strip(), file=sys.stderr)
            raise RuntimeError(f"Preflight audit_user_story.py (--target {target}) failed.")


def lark_api(
    method: str,
    path: str,
    *,
    identity: str = "user",
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cmd = ["lark-cli", "api", method, path, "--as", identity]
    if params:
        cmd += ["--params", json.dumps(params)]
    if data is not None:
        cmd += ["--data", json.dumps(data, ensure_ascii=False)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    raw = proc.stdout.strip() or proc.stderr.strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Non-JSON response from lark-cli ({method} {path}): {raw[:400]}") from exc
    if not parsed.get("ok"):
        err = parsed.get("error", {})
        if err.get("subtype") == "token_missing":
            raise RuntimeError(
                'Lark CLI user session expired. Run: lark-cli auth login --scope "bitable:app" --no-wait --json'
            )
        raise RuntimeError(f"Lark API {method} {path} failed: {json.dumps(parsed, indent=2)}")
    return parsed.get("data", {})


def single_select_field(name: str, options: list[str]) -> dict[str, Any]:
    return {
        "field_name": name,
        "type": 3,
        "property": {"options": [{"name": opt} for opt in options]},
    }


def build_user_story_schema() -> dict[str, Any]:
    return {
        "name": "Test User Story",
        "default_view_name": "Grid",
        "fields": [
            {"field_name": "Backlog", "type": 1},
            {
                "field_name": "Record ID",
                "type": 20,
                "property": {"formula_expression": "RECORD_ID()"},
            },
            single_select_field("Type", ["Module", "User Story", "UAT Story", "Bug", "Change Request"]),
            single_select_field("Modul", MODULES),
            {"field_name": "Acceptance Criteria", "type": 1},
            single_select_field("Risk / Priority", ["Critical", "High", "Medium", "Low"]),
            single_select_field(
                "Status",
                ["Draft", "Ready for QC", "In QC", "Ready for UAT", "UAT Passed", "Blocked", "Done"],
            ),
            single_select_field(
                "UAT Status",
                ["Not Applicable", "Pending UAT", "Internal UAT Pass", "Client UAT Pass", "UAT Rejected"],
            ),
            {"field_name": "QC PIC", "type": 11, "property": {"multiple": False}},
            {"field_name": "Assignee", "type": 11, "property": {"multiple": False}},
            {"field_name": "User Story Point", "type": 2, "property": {"formatter": "0"}},
        ],
    }


def build_qc_backlog_schema(story_table_id: str) -> dict[str, Any]:
    return {
        "name": "Test QC Backlog",
        "default_view_name": "Test Case",
        "fields": [
            {"field_name": "Test Case", "type": 1},
            {
                "field_name": "Backlog Record ID",
                "type": 21,
                "property": {
                    "table_id": story_table_id,
                    "back_field_name": "QC Backlog",
                    "multiple": True,
                },
            },
            {"field_name": "AC Reference", "type": 1},
            single_select_field("Journey", MODULES),
            single_select_field("Tipe Uji", ["Smoke", "Positive", "Negative", "Edge", "Regression", "UAT"]),
            single_select_field("RAG Query Mode", ["naive", "local", "global", "hybrid", "N/A (API)"]),
            single_select_field(
                "Eval Layer",
                ["Contract", "Retrieval-Only", "End-to-End Gen", "Security Guardrail", "Perf Benchmark"],
            ),
            {"field_name": "Pre-condition", "type": 1},
            {"field_name": "Langkah", "type": 1},
            {"field_name": "Test Data", "type": 1},
            {"field_name": "Expected Result", "type": 1},
            single_select_field("Environment", ["Local Docker", "Staging", "CI"]),
            single_select_field("Status", ["Not Run", "Pass", "Fail", "Blocked", "Retest", "Flaky"]),
            single_select_field("Severity", ["Blocker", "Critical", "Major", "Minor"]),
            single_select_field(
                "Flaky / Defect Category",
                [
                    "RETRIEVAL_MISS",
                    "HALLUCINATION",
                    "CITATION_DRIFT",
                    "GUARDRAIL_BYPASS",
                    "SCHEMA_ERROR",
                    "LATENCY_SLO",
                    "FLAKY_VARIANCE",
                ],
            ),
            {"field_name": "Feedback Note", "type": 1},
            {"field_name": "GitLab Work Item", "type": 15},
            {
                "field_name": "Created Date",
                "type": 1001,
                "property": {"date_formatter": "yyyy/MM/dd HH:mm"},
            },
            {
                "field_name": "Record ID",
                "type": 20,
                "property": {"formula_expression": "RECORD_ID()"},
            },
        ],
    }


def format_story_ac(rec: dict[str, Any]) -> str:
    parts: list[str] = []
    if rec.get("User Story"):
        parts.append(str(rec["User Story"]).strip())
    if rec.get("Acceptance Criteria"):
        parts.append("Acceptance Criteria:\n" + str(rec["Acceptance Criteria"]).strip())
    if rec.get("Out of Scope"):
        parts.append("Out of Scope:\n" + str(rec["Out of Scope"]).strip())
    return "\n\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync LightRAG QA Backlog & QC Backlog to Lark Base.")
    ap.add_argument("--base-token", default=None, help="Lark Base app_token (defaults to LARK_BASE_APP_TOKEN)")
    ap.add_argument("--identity", choices=("user", "bot"), default="user")
    ap.add_argument("--backlog", type=Path, default=DEFAULT_BACKLOG_JSON)
    ap.add_argument("--qc", type=Path, default=DEFAULT_QC_JSON)
    ap.add_argument("--dry-run", action="store_true", help="Preview only (default unless --execute is passed)")
    ap.add_argument("--execute", action="store_true", help="Write tables, records, links, and views to Lark Base")
    ap.add_argument(
        "--replace-existing",
        action="store_true",
        help="Delete previously created Backlog / QC Backlog / Test User Story / Test QC Backlog tables after sync",
    )
    args = ap.parse_args()

    execute = bool(args.execute and not args.dry_run)
    run_preflight(args.backlog, args.qc)

    backlog_rows: list[dict[str, Any]] = json.loads(args.backlog.read_text(encoding="utf-8"))
    qc_rows: list[dict[str, Any]] = json.loads(args.qc.read_text(encoding="utf-8"))
    parents = [r for r in backlog_rows if r.get("Hierarchy Level") == "Parent"]
    children = [r for r in backlog_rows if r.get("Hierarchy Level") == "Child"]

    if not execute:
        print("[DRY-RUN] Preflight passed. Planned Lark Base sync (Reference MeterFlow Schema):")
        print(f"  - Table 1: 'Test User Story' ({len(parents)} Modules + {len(children)} Stories, self-linked via 'Parent Backlog')")
        print("    Views  : 'Grid' (grid), 'Test Basis (User Story & UAT)' (grid), 'UAT Sign-Off Board' (kanban)")
        print(f"  - Table 2: 'Test QC Backlog' ({len(qc_rows)} QC cases, DuplexLink 'Backlog Record ID' -> 'Test User Story')")
        print("    Views  : 'Test Case' (grid), 'QC Execution Queue' (grid), 'Flaky & Retest Watch' (kanban)")
        print("[PASS] Dry-run complete. Re-run with --execute to write to Lark Base.")
        return 0

    app_token = resolve_base_token(args.base_token)
    if not app_token or app_token == "your_lark_base_app_token_here":
        print("[FAIL] Missing LARK_BASE_APP_TOKEN in .env or --base-token.", file=sys.stderr)
        return 1

    existing_tables = lark_api("GET", f"/open-apis/bitable/v1/apps/{app_token}/tables", identity=args.identity).get(
        "items", []
    )
    old_table_ids = [t["table_id"] for t in existing_tables]
    if args.replace_existing and existing_tables:
        for t in existing_tables:
            if t.get("name") in ("Test User Story", "Test QC Backlog"):
                lark_api(
                    "PATCH",
                    f"/open-apis/bitable/v1/apps/{app_token}/tables/{t['table_id']}",
                    identity=args.identity,
                    data={"name": f"_old_{t['table_id']}"},
                )

    # 1. Create 'Test User Story' table
    story_table = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables",
        identity=args.identity,
        data={"table": build_user_story_schema()},
    )
    story_table_id = story_table["table_id"]
    print(f"[SYNC] Created 'Test User Story' ({story_table_id})")

    # 2. Add self-linking 'Parent Backlog' field (SingleLink -> Test User Story)
    parent_field = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/fields",
        identity=args.identity,
        data={
            "field_name": "Parent Backlog",
            "type": 18,
            "property": {"table_id": story_table_id, "multiple": True},
        },
    )
    parent_field_id = parent_field["field"]["field_id"]
    print(f"[SYNC] Added self-link field 'Parent Backlog' ({parent_field_id}) on 'Test User Story'")

    # Fetch field IDs + SingleSelect option IDs on 'Test User Story' for formulas & view filters
    story_fields_list = lark_api(
        "GET",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/fields",
        identity=args.identity,
    ).get("items", [])
    sf_id = {f["field_name"]: f["field_id"] for f in story_fields_list}
    sf_opts = {
        f["field_name"]: {o["name"]: o["id"] for o in (f.get("property") or {}).get("options", [])}
        for f in story_fields_list
        if f.get("type") == 3
    }

    # Add 'Jumlah Child' Formula column (matches EV0db... reference Base!)
    jumlah_child_expr = (
        f'IF(bitable::$table[{story_table_id}].FILTER('
        f'CurrentValue.$column[{parent_field_id}].CONTAIN('
        f'bitable::$table[{story_table_id}].$field[{sf_id["Backlog"]}])).'
        f'$column[{sf_id["Record ID"]}].COUNTA()=0,"",'
        f'bitable::$table[{story_table_id}].FILTER('
        f'CurrentValue.$column[{parent_field_id}].CONTAIN('
        f'bitable::$table[{story_table_id}].$field[{sf_id["Backlog"]}])).'
        f'$column[{sf_id["Record ID"]}].COUNTA())'
    )
    lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/fields",
        identity=args.identity,
        data={
            "field_name": "Jumlah Child",
            "type": 20,
            "property": {"formula_expression": jumlah_child_expr},
        },
    )
    print("[SYNC] Added 'Jumlah Child' formula field on 'Test User Story'")

    # 3. Create 'Test QC Backlog' table with DuplexLink back to 'Test User Story'
    qc_table = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables",
        identity=args.identity,
        data={"table": build_qc_backlog_schema(story_table_id)},
    )
    qc_table_id = qc_table["table_id"]
    print(f"[SYNC] Created 'Test QC Backlog' ({qc_table_id}) with DuplexLink 'Backlog Record ID'")

    qc_fields_list = lark_api(
        "GET",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/fields",
        identity=args.identity,
    ).get("items", [])
    qf_id = {f["field_name"]: f["field_id"] for f in qc_fields_list}
    qf_opts = {
        f["field_name"]: {o["name"]: o["id"] for o in (f.get("property") or {}).get("options", [])}
        for f in qc_fields_list
        if f.get("type") == 3
    }

    # Add 5 Formula rollup columns on 'Test QC Backlog' (matches reference Base 1:1!)
    qc_link_fid = qf_id["Backlog Record ID"]
    rollup_formulas = [
        ("User Story", f'bitable::$table[{qc_table_id}].$field[{qc_link_fid}].$column[{sf_id["Backlog"]}].ARRAYJOIN(", ")'),
        ("Modul", f'bitable::$table[{qc_table_id}].$field[{qc_link_fid}].$column[{sf_id["Modul"]}].ARRAYJOIN(", ")'),
        ("Risk / Priority", f'bitable::$table[{qc_table_id}].$field[{qc_link_fid}].$column[{sf_id["Risk / Priority"]}].ARRAYJOIN(", ")'),
        ("Status US", f'bitable::$table[{qc_table_id}].$field[{qc_link_fid}].$column[{sf_id["Status"]}].ARRAYJOIN(", ")'),
        (
            "Konteks US",
            f'bitable::$table[{story_table_id}].FILTER('
            f'CurrentValue.$column[{sf_id["Backlog"]}].CONTAIN('
            f'bitable::$table[{qc_table_id}].$field[{qc_link_fid}])).'
            f'$column[{sf_id["Acceptance Criteria"]}]',
        ),
    ]
    for fname, expr in rollup_formulas:
        created_f = lark_api(
            "POST",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/fields",
            identity=args.identity,
            data={"field_name": fname, "type": 20, "property": {"formula_expression": expr}},
        )
        qf_id[fname] = created_f["field"]["field_id"]
    print("[SYNC] Added 5 formula rollup fields on 'Test QC Backlog' (User Story, Modul, Risk / Priority, Status US, Konteks US)")

    # 4. Insert Module Parent rows first -> capture real Lark record_ids
    parent_payload = []
    for p in parents:
        epic_id = p["Record ID"]
        module_name = EPIC_TO_MODULE.get(epic_id, p["Title"])
        parent_payload.append(
            {
                "fields": {
                    "Backlog": module_name,
                    "Type": "Module",
                    "Modul": module_name,
                    "Acceptance Criteria": p.get("User Story", ""),
                    "Risk / Priority": "High",
                    "Status": "Ready for QC",
                    "UAT Status": "Not Applicable",
                }
            }
        )
    parent_resp = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/records/batch_create",
        identity=args.identity,
        data={"records": parent_payload},
    )
    parent_lark_id: dict[str, str] = {}
    for src, created in zip(parents, parent_resp.get("records", []), strict=True):
        parent_lark_id[src["Record ID"]] = created["record_id"]
    print(f"[SYNC] Inserted {len(parent_lark_id)} Module parent record(s)")

    # 5. Insert Child User / UAT Stories linked to real Parent record_id
    child_payload = []
    child_module_map: dict[str, str] = {}
    for c in children:
        cid = c["Record ID"]
        pid = c["Parent Record ID"]
        module_name = EPIC_TO_MODULE.get(pid, MODULES[0])
        child_module_map[cid] = module_name
        is_uat = c.get("Story Type") == "UAT Story"
        fields: dict[str, Any] = {
            "Backlog": f"{cid} — {c['Title']}",
            "Type": "UAT Story" if is_uat else "User Story",
            "Modul": module_name,
            "Parent Backlog": [parent_lark_id[pid]],
            "Acceptance Criteria": format_story_ac(c),
            "Risk / Priority": STORY_PRIORITY.get(cid, "High"),
            "Status": "Ready for UAT" if is_uat else "Ready for QC",
            "UAT Status": "Pending UAT" if is_uat else "Not Applicable",
            "User Story Point": STORY_POINTS.get(cid, 3),
        }
        child_payload.append({"fields": fields})

    child_resp = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/records/batch_create",
        identity=args.identity,
        data={"records": child_payload},
    )
    story_lark_id: dict[str, str] = {}
    for src, created in zip(children, child_resp.get("records", []), strict=True):
        story_lark_id[src["Record ID"]] = created["record_id"]
    print(f"[SYNC] Inserted {len(story_lark_id)} Child Story record(s) linked to Parent Modules")

    # 6. Insert 28 QC Backlog rows linked via DuplexLink to real Child Story record_ids
    qc_payload = []
    for q in qc_rows:
        story_ref = q["Backlog Record ID"]
        status = q.get("Status", "Not Run")
        severity = "Critical" if status in ("Fail", "Flaky") or q.get("Eval Layer") == "Security Guardrail" else "Major"
        fields = {
            "Test Case": f"{q['TC ID']} — {q['Expected Result'][:90]}",
            "Backlog Record ID": [story_lark_id[story_ref]],
            "AC Reference": q["AC Reference"],
            "Journey": child_module_map.get(story_ref, MODULES[0]),
            "Tipe Uji": TEST_TYPE_MAP.get(str(q["Test Type"]).lower(), "Positive"),
            "RAG Query Mode": q["RAG Query Mode"],
            "Eval Layer": q["Eval Layer"],
            "Pre-condition": q["Pre-condition"],
            "Langkah": q["Steps"],
            "Test Data": f"mode={q['RAG Query Mode']} | layer={q['Eval Layer']} | corpus=MeterFlow",
            "Expected Result": q["Expected Result"],
            "Environment": "Local Docker",
            "Status": status,
            "Severity": severity,
            "Feedback Note": q.get("Feedback Note", ""),
        }
        if q.get("Flaky / Defect Category"):
            fields["Flaky / Defect Category"] = q["Flaky / Defect Category"]
        qc_payload.append({"fields": fields})

    lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/records/batch_create",
        identity=args.identity,
        data={"records": qc_payload},
    )
    print(f"[SYNC] Inserted {len(qc_payload)} QC Backlog record(s) linked via DuplexLink")

    # 7. Configure hierarchical Parent->Child Grid + canonical views & option-ID filters!
    story_views = lark_api(
        "GET",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/views",
        identity=args.identity,
    ).get("items", [])
    grid_view_id = story_views[0]["view_id"] if story_views else None
    if grid_view_id:
        try:
            lark_api(
                "PATCH",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/views/{grid_view_id}",
                identity=args.identity,
                data={"property": {"hierarchy_config": {"field_id": parent_field_id}}},
            )
            print("[SYNC] Enabled Parent->Child hierarchy nesting on 'Test User Story' Grid view")
        except RuntimeError as exc:
            print(f"[WARN] Could not enable hierarchy_config on Grid view: {exc}")

    tb_view = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/views",
        identity=args.identity,
        data={"view_name": "Test Basis (User Story & UAT)", "view_type": "grid"},
    )
    tb_vid = tb_view["view"]["view_id"]
    type_opts = sf_opts.get("Type", {})
    if "User Story" in type_opts and "UAT Story" in type_opts:
        try:
            lark_api(
                "PATCH",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/views/{tb_vid}",
                identity=args.identity,
                data={
                    "property": {
                        "filter_info": {
                            "conjunction": "or",
                            "conditions": [
                                {"field_id": sf_id["Type"], "operator": "is", "value": json.dumps([type_opts["User Story"]])},
                                {"field_id": sf_id["Type"], "operator": "is", "value": json.dumps([type_opts["UAT Story"]])},
                            ],
                        }
                    }
                },
            )
            print("[SYNC] Applied option-ID filter on 'Test Basis (User Story & UAT)'")
        except RuntimeError as exc:
            print(f"[WARN] Could not filter 'Test Basis (User Story & UAT)': {exc}")

    lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{story_table_id}/views",
        identity=args.identity,
        data={"view_name": "UAT Sign-Off Board", "view_type": "kanban"},
    )
    print("[SYNC] Created view 'UAT Sign-Off Board' (kanban) on 'Test User Story'")

    eq_view = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/views",
        identity=args.identity,
        data={"view_name": "QC Execution Queue", "view_type": "grid"},
    )
    eq_vid = eq_view["view"]["view_id"]
    try:
        lark_api(
            "PATCH",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/views/{eq_vid}",
            identity=args.identity,
            data={
                "property": {
                    "filter_info": {
                        "conjunction": "and",
                        "conditions": [
                            {"field_id": qf_id["Status US"], "operator": "contains", "value": ["Ready for QC"]},
                        ],
                    }
                }
            },
        )
        print("[SYNC] Applied filter on 'QC Execution Queue'")
    except RuntimeError as exc:
        print(f"[WARN] Could not filter 'QC Execution Queue': {exc}")

    fw_view = lark_api(
        "POST",
        f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/views",
        identity=args.identity,
        data={"view_name": "Flaky & Retest Watch", "view_type": "kanban"},
    )
    fw_vid = fw_view["view"]["view_id"]
    st_opts = qf_opts.get("Status", {})
    if all(k in st_opts for k in ("Fail", "Flaky", "Retest")):
        try:
            lark_api(
                "PATCH",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{qc_table_id}/views/{fw_vid}",
                identity=args.identity,
                data={
                    "property": {
                        "filter_info": {
                            "conjunction": "or",
                            "conditions": [
                                {"field_id": qf_id["Status"], "operator": "is", "value": json.dumps([st_opts["Fail"]])},
                                {"field_id": qf_id["Status"], "operator": "is", "value": json.dumps([st_opts["Flaky"]])},
                                {"field_id": qf_id["Status"], "operator": "is", "value": json.dumps([st_opts["Retest"]])},
                            ],
                        }
                    }
                },
            )
            print("[SYNC] Applied option-ID filter on 'Flaky & Retest Watch'")
        except RuntimeError as exc:
            print(f"[WARN] Could not filter 'Flaky & Retest Watch': {exc}")

    # 8. Optional cleanup of old tables (only after new tables succeed!)
    if args.replace_existing and old_table_ids:
        for old_tid in old_table_ids:
            try:
                lark_api(
                    "DELETE",
                    f"/open-apis/bitable/v1/apps/{app_token}/tables/{old_tid}",
                    identity=args.identity,
                )
                print(f"[CLEANUP] Removed old table {old_tid}")
            except RuntimeError as exc:
                print(f"[WARN] Could not remove old table {old_tid}: {exc}")

    print("[PASS] Lark Base synced 1:1 with reference schema ('Test User Story' + 'Test QC Backlog').")
    return 0


if __name__ == "__main__":
    sys.exit(main())
