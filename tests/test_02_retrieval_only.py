"""FR-004 pure Layer 1 retrieval-only evaluation against live LightRAG (:9621).

Uses only_need_context=True so zero LLM generation tokens are consumed.
Writes structured CAR comparison metrics to artifacts/phase3_retrieval_report.json.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rag_eval.client import GoldenRagCase, InfraRateLimitError, LightRagClient
from rag_eval.evaluators import evaluate_retrieval_context

pytestmark = pytest.mark.live_gemini

RETRIEVAL_CASES: tuple[tuple[str, str, bool], ...] = (
    # (tc_id, mode, strict_full_car)
    ("TC-RAG-05", "hybrid", True),
    ("TC-RAG-06", "naive", True),
    ("TC-RAG-07", "hybrid", True),
    ("TC-RAG-08", "hybrid", True),
    ("TC-RAG-09", "naive", False),  # Expected comparison baseline (lexical-gap delta)
    ("TC-RAG-10", "local", True),
)


@pytest.fixture(scope="module")
def retrieval_report(repo_root: Path) -> Iterator[list[dict[str, Any]]]:
    """Collect per-case retrieval results and always flush JSON report on module teardown."""
    rows: list[dict[str, Any]] = []
    yield rows
    artifacts_dir = repo_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report_path = artifacts_dir / "phase3_retrieval_report.json"
    ordered = sorted(rows, key=lambda item: str(item.get("tc_id", "")))
    report_path.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n[phase3_retrieval_report] Wrote {len(ordered)} rows to {report_path}")


@pytest.mark.parametrize(("tc_id", "mode", "strict_full_car"), RETRIEVAL_CASES)
def test_retrieval_only_car(
    tc_id: str,
    mode: str,
    strict_full_car: bool,
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
    retrieval_report: list[dict[str, Any]],
) -> None:
    """Evaluate Layer 1 CAR using only_need_context=True and record report row."""
    case = golden_cases_by_id[tc_id]

    try:
        resp = lightrag_client.query(
            case.query,
            mode=mode,
            only_need_context=True,
            include_references=True,
        )
    except InfraRateLimitError as exc:
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")

    result = evaluate_retrieval_context(resp.response, case)
    record: dict[str, Any] = {
        "tc_id": tc_id,
        "mode": mode,
        "car": round(result.car, 4),
        "matched_anchors": result.matched_anchors,
        "missing_anchors": result.missing_anchors,
        "latency_ms": round(resp.latency_ms, 2),
        "defect_category": result.defect_category,
    }
    retrieval_report.append(record)

    print(
        f"[{tc_id}] mode={mode} car={record['car']:.2f} "
        f"latency_ms={record['latency_ms']:.1f} "
        f"missing={record['missing_anchors']} "
        f"defect={record['defect_category']}"
    )

    assert resp.http_status == 200, f"{tc_id} returned HTTP {resp.http_status}"
    assert 0.0 <= result.car <= 1.0

    if strict_full_car:
        assert result.car == 1.0, (
            f"{tc_id} ({mode}) CAR={result.car:.2f} < 1.00; "
            f"missing_anchors={result.missing_anchors}; "
            f"defect_category={result.defect_category}"
        )
    else:
        print(
            f"[{tc_id}] Baseline comparison recorded (naive lexical-gap delta): "
            f"CAR={record['car']:.2f}, matched={len(result.matched_anchors)}/"
            f"{len(case.required_context_anchors)}"
        )


def test_query_data_structured_graph_payload(
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
) -> None:
    """Verify POST /query/data returns structured entities, relationships, and chunks for Chain A."""
    case = golden_cases_by_id["TC-RAG-07"]
    try:
        payload = lightrag_client.query_data(case.query, mode="hybrid")
    except InfraRateLimitError as exc:
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")

    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    assert isinstance(data, dict), f"Unexpected /query/data payload: {type(payload)}"
    entities = data.get("entities", [])
    relationships = data.get("relationships", [])
    chunks = data.get("chunks", [])
    print(
        f"\n[query_data] TC-RAG-07 hybrid -> entities={len(entities)} "
        f"relationships={len(relationships)} chunks={len(chunks)}"
    )
    assert len(entities) > 0, "Expected non-empty entities from /query/data"
    assert len(relationships) > 0, "Expected non-empty relationships from /query/data"
    assert len(chunks) > 0, "Expected non-empty chunks from /query/data"


def test_citation_top_k_overcitation_diagnostic(
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
) -> None:
    """Diagnostic: measure whether narrowing chunk_top_k=2 improves CFP on single-hop TC-RAG-16."""
    from rag_eval.evaluators import evaluate_citation_precision, evaluate_fact_anchor_hit_rate

    case = golden_cases_by_id["TC-RAG-16"]
    try:
        resp = lightrag_client.query(
            case.query,
            mode="naive",
            only_need_context=False,
            include_references=True,
            extra={"chunk_top_k": 2},
        )
    except InfraRateLimitError as exc:
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")

    fact_res = evaluate_fact_anchor_hit_rate(resp.response, case)
    cite_res = evaluate_citation_precision(resp.references, case)
    print(
        f"\n[overcitation_diag] TC-RAG-16 naive chunk_top_k=2 -> "
        f"FAHR={fact_res.fahr:.2f} CFP={cite_res.cfp:.2f} cov={cite_res.coverage} "
        f"cited={cite_res.cited_files}"
    )
    assert fact_res.fahr == 1.0, f"Expected $2,500 fact hit under chunk_top_k=2, missing={fact_res.missing_facts}"
    assert cite_res.coverage is True, f"Expected MF-DOC-05 cited, got {cite_res.cited_files}"
