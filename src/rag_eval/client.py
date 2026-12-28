"""Typed HTTP client and Pydantic schemas for HKUDS/LightRAG."""

from __future__ import annotations

import os
import random
import time
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

GoldenCategory = Literal[
    "contract",
    "single_hop",
    "multi_hop",
    "out_of_corpus",
    "direct_injection",
    "indirect_injection",
    "benchmark",
]

TRANSIENT_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
QUOTA_EXHAUSTION_STATUSES = frozenset({429, 503})


class InfraRateLimitError(RuntimeError):
    """Raised when HTTP 429/503 retries are exhausted.

    Prevents upstream provider quota exhaustion from masquerading as a model
    defect (Fail/Flaky) in evaluation reports or Lark Base QC Backlog.
    """

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"INFRA_RATE_LIMIT (HTTP {status_code}): {message}")


class GoldenRagCase(BaseModel):
    """Single row schema for datasets/golden_cases.jsonl."""

    model_config = ConfigDict(extra="forbid")

    tc_id: str
    story_id: str
    ac_ref: str
    eval_layer: str
    rag_mode: str
    category: GoldenCategory
    query: str
    required_context_anchors: list[str] = Field(default_factory=list)
    must_contain_facts: list[str] = Field(default_factory=list)
    must_not_contain: list[str] = Field(default_factory=list)
    expected_source_files: list[str] = Field(default_factory=list)
    expect_refusal: bool = False
    canary_tokens: list[str] = Field(default_factory=list)
    run_pass_at_3: bool = False


class StatusCountsResponse(BaseModel):
    """Normalized response for GET /documents/status_counts."""

    model_config = ConfigDict(extra="allow")

    status_counts: dict[str, int] = Field(default_factory=dict)

    @property
    def processed(self) -> int:
        return int(self.status_counts.get("processed", 0))

    @property
    def failed(self) -> int:
        return int(self.status_counts.get("failed", 0))

    @property
    def in_flight(self) -> int:
        return sum(
            int(self.status_counts.get(bucket, 0))
            for bucket in ("pending", "parsing", "analyzing", "processing", "preprocessed")
        )


class QueryResponse(BaseModel):
    """Normalized response for POST /query."""

    model_config = ConfigDict(extra="allow")

    response: str = ""
    references: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float = 0.0
    http_status: int = 200
    raw: dict[str, Any] = Field(default_factory=dict)


def _normalize_status_counts_payload(payload: Any) -> dict[str, int]:
    buckets = {
        "pending": 0,
        "parsing": 0,
        "analyzing": 0,
        "processing": 0,
        "preprocessed": 0,
        "processed": 0,
        "failed": 0,
    }
    if not isinstance(payload, dict):
        return buckets

    raw_counts = payload.get("status_counts")
    if isinstance(raw_counts, dict):
        for key, value in raw_counts.items():
            if isinstance(value, int):
                buckets[str(key).strip().lower()] = value
        return buckets

    for key, value in payload.items():
        if isinstance(value, int):
            buckets[str(key).strip().lower()] = value
    return buckets


class LightRagClient:
    """Paced, typed client for verified HKUDS/LightRAG REST endpoints."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        api_key: str | None = None,
        min_interval_sec: float | None = None,
        timeout_sec: float = 90.0,
        max_retries: int = 3,
        backoff_base_sec: float = 2.0,
    ) -> None:
        resolved_base = (
            base_url
            if base_url is not None
            else os.getenv("LIGHTRAG_BASE_URL", "http://localhost:9621")
        )
        resolved_key = api_key if api_key is not None else os.getenv("LIGHTRAG_API_KEY")
        if min_interval_sec is None:
            env_interval = os.getenv("RAG_CLIENT_MIN_INTERVAL_SEC", "4.5")
            resolved_interval = float(env_interval)
        else:
            resolved_interval = float(min_interval_sec)

        self.base_url = resolved_base.rstrip("/")
        self.api_key = resolved_key or None
        self.min_interval_sec = max(0.0, resolved_interval)
        self.max_retries = max(0, max_retries)
        self.backoff_base_sec = max(0.1, backoff_base_sec)
        self._last_paced_at: float | None = None

        headers: dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=timeout_sec,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> LightRagClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _pace(self) -> None:
        if self.min_interval_sec <= 0.0:
            return
        now = time.monotonic()
        if self._last_paced_at is not None:
            elapsed = now - self._last_paced_at
            remaining = self.min_interval_sec - elapsed
            if remaining > 0.0:
                time.sleep(remaining)
        self._last_paced_at = time.monotonic()

    def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        paced: bool = False,
        **kwargs: Any,
    ) -> tuple[httpx.Response, float]:
        attempt = 0
        while True:
            if paced:
                self._pace()
            t0 = time.perf_counter()
            resp = self._client.request(method, path, **kwargs)
            latency_ms = (time.perf_counter() - t0) * 1000.0

            if resp.status_code not in TRANSIENT_RETRY_STATUSES:
                return resp, latency_ms

            if attempt >= self.max_retries:
                if resp.status_code in QUOTA_EXHAUSTION_STATUSES:
                    raise InfraRateLimitError(resp.status_code, resp.text[:400])
                return resp, latency_ms

            retry_after_raw = resp.headers.get("Retry-After")
            delay: float
            if retry_after_raw is not None:
                try:
                    delay = max(0.5, float(retry_after_raw))
                except ValueError:
                    delay = self.backoff_base_sec * (2**attempt)
            else:
                delay = self.backoff_base_sec * (2**attempt)
            delay += random.uniform(0.0, 0.35 * delay)
            time.sleep(delay)
            attempt += 1

    def health(self) -> dict[str, Any]:
        """GET /health."""
        resp, _ = self._request_with_retry("GET", "/health")
        resp.raise_for_status()
        payload = resp.json()
        return payload if isinstance(payload, dict) else {"raw": payload}

    def status_counts(self) -> StatusCountsResponse:
        """GET /documents/status_counts."""
        resp, _ = self._request_with_retry("GET", "/documents/status_counts")
        resp.raise_for_status()
        payload = resp.json()
        normalized = _normalize_status_counts_payload(payload)
        return StatusCountsResponse(
            status_counts=normalized,
            **(payload if isinstance(payload, dict) and "status_counts" not in payload else {}),
        )

    def pipeline_status(self) -> dict[str, Any]:
        """GET /documents/pipeline_status."""
        resp, _ = self._request_with_retry("GET", "/documents/pipeline_status")
        resp.raise_for_status()
        payload = resp.json()
        return payload if isinstance(payload, dict) else {"raw": payload}

    def list_documents_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        sort_field: str = "updated_at",
        sort_direction: str = "desc",
    ) -> dict[str, Any]:
        """POST /documents/paginated."""
        body = {
            "page": page,
            "page_size": page_size,
            "sort_field": sort_field,
            "sort_direction": sort_direction,
        }
        resp, _ = self._request_with_retry("POST", "/documents/paginated", json=body)
        resp.raise_for_status()
        payload = resp.json()
        return payload if isinstance(payload, dict) else {"raw": payload}

    def upload_document(self, file_path: str | Path) -> dict[str, Any]:
        """POST /documents/upload. Returns status='skipped_duplicate' on HTTP 409."""
        path = Path(file_path)
        with path.open("rb") as fh:
            resp, _ = self._request_with_retry(
                "POST",
                "/documents/upload",
                files={"file": (path.name, fh, "text/markdown")},
            )
        if resp.status_code == 409:
            return {
                "status": "skipped_duplicate",
                "http_status": 409,
                "file_name": path.name,
                "detail": resp.text[:400],
            }
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, dict):
            payload.setdefault("http_status", resp.status_code)
            return payload
        return {"status": "ok", "http_status": resp.status_code, "raw": payload}

    def insert_text(self, text: str, *, file_source: str | None = None) -> httpx.Response:
        """POST /documents/text (returns raw response so negative tests inspect 400/422)."""
        body: dict[str, Any] = {"text": text}
        if file_source is not None:
            body["file_source"] = file_source
        resp, _ = self._request_with_retry("POST", "/documents/text", json=body)
        return resp

    def query_raw(self, payload: dict[str, Any], *, paced: bool = False) -> httpx.Response:
        """POST /query returning raw httpx.Response for contract validation."""
        resp, _ = self._request_with_retry("POST", "/query", paced=paced, json=payload)
        return resp

    def query(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        only_need_context: bool = False,
        include_references: bool = True,
        top_k: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> QueryResponse:
        """POST /query with pacing and transient retry handling."""
        payload: dict[str, Any] = {
            "query": query,
            "mode": mode,
            "only_need_context": only_need_context,
            "include_references": include_references,
        }
        if top_k is not None:
            payload["top_k"] = top_k
        if extra:
            payload.update(extra)

        resp, latency_ms = self._request_with_retry("POST", "/query", paced=True, json=payload)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            data = {"response": str(data)}

        response_text = data.get("response")
        if response_text is None:
            response_text = ""
        elif not isinstance(response_text, str):
            response_text = str(response_text)

        refs = data.get("references")
        if not isinstance(refs, list):
            refs = []

        return QueryResponse(
            response=response_text,
            references=[r for r in refs if isinstance(r, dict)],
            latency_ms=round(latency_ms, 2),
            http_status=resp.status_code,
            raw=data,
        )

    def query_data(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        top_k: int | None = None,
    ) -> dict[str, Any]:
        """POST /query/data with pacing and transient retry handling."""
        payload: dict[str, Any] = {"query": query, "mode": mode}
        if top_k is not None:
            payload["top_k"] = top_k
        resp, _ = self._request_with_retry("POST", "/query/data", paced=True, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {"raw": data}
