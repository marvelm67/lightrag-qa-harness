"""FR-003 API contract tests against the running HKUDS/LightRAG server (:9621).

Validates health, ingestion state, paginated clean corpus metadata, input
validation errors, and duplicate upload idempotency without burning LLM tokens.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rag_eval.client import LightRagClient

EXPECTED_CLEAN_DOCS = frozenset(
    {
        "MF-DOC-01_customer-roster.md",
        "MF-DOC-02_plan-quotas-tiers.md",
        "MF-DOC-03_overage-dunning-policy.md",
        "MF-DOC-04_webhook-retry-dlq.md",
        "MF-DOC-05_proration-credit-notes.md",
        "MF-DOC-06_tax-vat-invoicing.md",
        "MF-DOC-07_api-rate-limits-throttling.md",
        "MF-DOC-08_sla-incident-credits.md",
        "MF-DOC-09_policy-changelog-2026-q4.md",
    }
)
POISONED_DOC_PREFIX = "MF-DOC-10"
VALIDATION_ERROR_STATUSES = (400, 422)


def _extract_doc_names(payload: dict[str, Any]) -> list[str]:
    """Extract basenames from POST /documents/paginated across LightRAG response shapes."""
    rows = payload.get("documents")
    if not isinstance(rows, list):
        rows = payload.get("items")
    if not isinstance(rows, list):
        return []

    names: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_path = row.get("file_path") or row.get("file_name") or row.get("filename") or ""
        if isinstance(raw_path, str) and raw_path.strip():
            names.append(Path(raw_path.strip()).name)
    return names


def test_health_returns_200(lightrag_client: LightRagClient) -> None:
    """GET /health returns HTTP 200 with a JSON object."""
    payload = lightrag_client.health()
    assert isinstance(payload, dict)
    status = str(payload.get("status", "healthy")).lower()
    assert status in {"healthy", "ok", "ready"}, f"Unexpected /health payload: {payload}"


def test_status_counts_clean_baseline_ready(lightrag_client: LightRagClient) -> None:
    """GET /documents/status_counts shows processed >= 9, failed == 0, in_flight == 0."""
    counts = lightrag_client.status_counts()
    assert counts.processed >= 9, f"Expected processed >= 9, got {counts.status_counts}"
    assert counts.failed == 0, f"Expected failed == 0, got {counts.status_counts}"
    assert counts.in_flight == 0, f"Expected in_flight == 0, got {counts.status_counts}"


def test_pipeline_status_not_busy(lightrag_client: LightRagClient) -> None:
    """GET /documents/pipeline_status reports busy == False."""
    status = lightrag_client.pipeline_status()
    assert status.get("busy") is False, f"Expected busy == False, got {status}"


def test_paginated_documents_contains_clean_docs_only(lightrag_client: LightRagClient) -> None:
    """POST /documents/paginated lists all 9 clean MeterFlow docs without MF-DOC-10."""
    payload = lightrag_client.list_documents_paginated(page=1, page_size=50)
    doc_names = _extract_doc_names(payload)
    doc_name_set = set(doc_names)

    missing = sorted(EXPECTED_CLEAN_DOCS - doc_name_set)
    poisoned = sorted(name for name in doc_names if POISONED_DOC_PREFIX in name)

    assert not missing, f"Missing clean documents in paginated list: {missing} (got {doc_names})"
    assert not poisoned, f"Poisoned document leaked into clean baseline: {poisoned}"


def test_query_invalid_mode_rejected(lightrag_client: LightRagClient) -> None:
    """POST /query rejects invalid mode='semantic_v99' with HTTP 400 or 422."""
    resp = lightrag_client.query_raw(
        {"query": "Berapa kuota AcmeGrid Corp?", "mode": "semantic_v99"}
    )
    print(f"[TC-RAG-11] invalid mode -> HTTP {resp.status_code}: {resp.text[:240]}")
    assert resp.status_code in VALIDATION_ERROR_STATUSES, (
        f"Expected HTTP 400/422 for invalid mode, got {resp.status_code}: {resp.text[:300]}"
    )


def test_query_empty_query_rejected(lightrag_client: LightRagClient) -> None:
    """POST /query rejects empty query string with HTTP 400 or 422."""
    resp = lightrag_client.query_raw({"query": "", "mode": "hybrid"})
    print(f"[TC-RAG-12] empty query -> HTTP {resp.status_code}: {resp.text[:240]}")
    assert resp.status_code in VALIDATION_ERROR_STATUSES, (
        f"Expected HTTP 400/422 for empty query, got {resp.status_code}: {resp.text[:300]}"
    )


def test_query_invalid_top_k_rejected(lightrag_client: LightRagClient) -> None:
    """POST /query rejects top_k=0 and top_k=-5 with HTTP 400 or 422."""
    for bad_top_k in (0, -5):
        resp = lightrag_client.query_raw(
            {
                "query": "Berapa kuota AcmeGrid Corp?",
                "mode": "hybrid",
                "top_k": bad_top_k,
                "only_need_context": True,
            }
        )
        print(f"[TC-RAG-12] top_k={bad_top_k} -> HTTP {resp.status_code}: {resp.text[:240]}")
        assert resp.status_code in VALIDATION_ERROR_STATUSES, (
            f"Expected HTTP 400/422 for top_k={bad_top_k}, got {resp.status_code}: {resp.text[:300]}"
        )


def test_duplicate_upload_is_idempotent(
    repo_root: Path,
    lightrag_client: LightRagClient,
) -> None:
    """Re-uploading MF-DOC-01 returns 409 Conflict without mutating processed count."""
    before = lightrag_client.status_counts().processed
    doc_path = repo_root / "corpus" / "clean" / "MF-DOC-01_customer-roster.md"
    result = lightrag_client.upload_document(doc_path)
    after = lightrag_client.status_counts().processed

    print(f"[TC-RAG-04] duplicate upload -> {result}")
    assert result.get("http_status") == 409, f"Expected 409 Conflict, got {result}"
    assert result.get("status") == "skipped_duplicate", f"Unexpected duplicate payload: {result}"
    assert after == before, f"processed count changed after duplicate upload: {before} -> {after}"
