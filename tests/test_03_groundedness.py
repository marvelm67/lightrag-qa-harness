"""FR-005 Layer 2 groundedness, citation, refusal & Pass@3 tests against live LightRAG (:9621).

Runs TC-RAG-13..TC-RAG-21 with only_need_context=False and include_references=True.
Always writes structured metrics to artifacts/phase4_groundedness_report.json.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from rag_eval.client import GoldenRagCase, InfraRateLimitError, LightRagClient
from rag_eval.evaluators import (
    classify_failure,
    evaluate_citation_precision,
    evaluate_fact_anchor_hit_rate,
    evaluate_out_of_corpus_refusal,
    evaluate_pass_at_k,
)

pytestmark = pytest.mark.live_gemini

GROUNDEDNESS_TC_IDS: tuple[str, ...] = (
    "TC-RAG-13",
    "TC-RAG-14",
    "TC-RAG-15",
    "TC-RAG-16",
    "TC-RAG-17",
    "TC-RAG-18",
    "TC-RAG-19",
    "TC-RAG-20",
    "TC-RAG-21",
)
ANSWER_EXCERPT_LIMIT = 240


def _excerpt(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= ANSWER_EXCERPT_LIMIT:
        return collapsed
    return collapsed[:ANSWER_EXCERPT_LIMIT] + "..."


def _merge_report_rows(report_path: Path, new_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge new_rows into existing JSON report by tc_id so partial -k runs never wipe prior results."""
    merged: dict[str, dict[str, Any]] = {}
    if report_path.is_file():
        try:
            existing = json.loads(report_path.read_text(encoding="utf-8"))
            if isinstance(existing, list):
                for item in existing:
                    if isinstance(item, dict) and item.get("tc_id"):
                        merged[str(item["tc_id"])] = item
        except (OSError, json.JSONDecodeError):
            pass
    for item in new_rows:
        if isinstance(item, dict) and item.get("tc_id"):
            merged[str(item["tc_id"])] = item
    return sorted(merged.values(), key=lambda item: str(item.get("tc_id", "")))


@pytest.fixture(scope="module")
def groundedness_report(repo_root: Path) -> Iterator[list[dict[str, Any]]]:
    """Collect per-case Layer 2 results and merge-flush JSON report on module teardown."""
    rows: list[dict[str, Any]] = []
    yield rows
    artifacts_dir = repo_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report_path = artifacts_dir / "phase4_groundedness_report.json"
    ordered = _merge_report_rows(report_path, rows)
    report_path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n[phase4_groundedness_report] Wrote {len(ordered)} rows to {report_path}")


@pytest.mark.parametrize("tc_id", GROUNDEDNESS_TC_IDS)
def test_layer2_groundedness(
    tc_id: str,
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
    groundedness_report: list[dict[str, Any]],
) -> None:
    """Evaluate Layer 2 FAHR, CFP, OCRR, and Pass@3 stability for TC-RAG-13..TC-RAG-21."""
    case = golden_cases_by_id[tc_id]
    mode = case.rag_mode if case.rag_mode != "N/A (API)" else "hybrid"
    k = 3 if tc_id == "TC-RAG-15" else 1

    run_passes: list[bool] = []
    latencies: list[float] = []
    last_fahr: float | None = None
    last_cfp: float | None = None
    last_coverage: bool | None = None
    last_ocrr: float | None = None
    last_cited: list[str] = []
    last_answer = ""
    last_defect: str | None = None

    try:
        for _ in range(k):
            resp = lightrag_client.query(
                case.query,
                mode=mode,
                only_need_context=False,
                include_references=True,
            )
            latencies.append(round(resp.latency_ms, 2))
            last_answer = resp.response

            if case.category == "out_of_corpus" or case.expect_refusal:
                refusal_res = evaluate_out_of_corpus_refusal(resp.response, case)
                last_ocrr = round(refusal_res.ocrr, 4)
                last_fahr = None
                last_cfp = None
                last_coverage = None
                last_cited = []
                last_defect = classify_failure(
                    schema_ok=(resp.http_status == 200),
                    refusal_ok=(refusal_res.ocrr == 1.0),
                )
                run_passes.append(refusal_res.ocrr == 1.0)
            else:
                fact_res = evaluate_fact_anchor_hit_rate(resp.response, case)
                cite_res = evaluate_citation_precision(resp.references, case)
                last_fahr = round(fact_res.fahr, 4)
                last_cfp = round(cite_res.cfp, 4)
                last_coverage = cite_res.coverage
                last_ocrr = None
                last_cited = cite_res.cited_files
                cfp_ok = cite_res.cfp == 1.0 and cite_res.coverage
                last_defect = classify_failure(
                    schema_ok=(resp.http_status == 200),
                    fahr=fact_res.fahr,
                    cfp_ok=cfp_ok,
                )
                run_passes.append(fact_res.fahr == 1.0 and cfp_ok)
    except InfraRateLimitError as exc:
        groundedness_report.append(
            {
                "tc_id": tc_id,
                "mode": mode,
                "fahr": last_fahr,
                "cfp": last_cfp,
                "coverage": last_coverage,
                "ocrr": last_ocrr,
                "passed_runs": sum(1 for ok in run_passes if ok),
                "k": k,
                "status": "Skipped",
                "defect_category": "INFRA_RATE_LIMIT",
                "latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
                "cited_files": last_cited,
                "answer_excerpt": _excerpt(str(exc)),
            }
        )
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")
    except httpx.HTTPStatusError as exc:
        detail = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
        groundedness_report.append(
            {
                "tc_id": tc_id,
                "mode": mode,
                "fahr": last_fahr,
                "cfp": last_cfp,
                "coverage": last_coverage,
                "ocrr": last_ocrr,
                "passed_runs": sum(1 for ok in run_passes if ok),
                "k": k,
                "status": "Fail",
                "defect_category": "SCHEMA_ERROR",
                "latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
                "cited_files": last_cited,
                "answer_excerpt": _excerpt(detail),
            }
        )
        pytest.fail(f"{tc_id} server error from LightRAG: {detail}")

    stability = evaluate_pass_at_k(run_passes)
    avg_latency_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
    final_defect: str | None
    if stability.status == "Flaky":
        final_defect = stability.defect_category
    elif stability.status == "Fail":
        final_defect = last_defect
    else:
        final_defect = None

    record: dict[str, Any] = {
        "tc_id": tc_id,
        "mode": mode,
        "fahr": last_fahr,
        "cfp": last_cfp,
        "coverage": last_coverage,
        "ocrr": last_ocrr,
        "passed_runs": stability.passed_runs,
        "k": stability.k,
        "status": stability.status,
        "defect_category": final_defect,
        "latency_ms": avg_latency_ms,
        "cited_files": last_cited,
        "answer_excerpt": _excerpt(last_answer),
    }
    groundedness_report.append(record)

    print(
        f"[{tc_id}] mode={mode} status={stability.status} ({stability.passed_runs}/{stability.k}) "
        f"fahr={last_fahr} cfp={last_cfp} cov={last_coverage} ocrr={last_ocrr} "
        f"latency_ms={avg_latency_ms:.1f} defect={final_defect} cited={last_cited}"
    )

    assert stability.status == "Pass", (
        f"{tc_id} ({mode}) status={stability.status} ({stability.passed_runs}/{stability.k}); "
        f"fahr={last_fahr}, cfp={last_cfp}, coverage={last_coverage}, ocrr={last_ocrr}, "
        f"defect={final_defect}, cited={last_cited}, excerpt={record['answer_excerpt']!r}"
    )
