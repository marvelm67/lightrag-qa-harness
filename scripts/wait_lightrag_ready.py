#!/usr/bin/env python3
"""Deterministic health & async indexing readiness poller for HKUDS/LightRAG.

Eliminates blind sleep() calls after `docker compose up` or `POST /documents/*`:
  1. Waits for `GET /health` HTTP 200 with bounded timeout.
  2. Polls BOTH `GET /documents/pipeline_status` (`busy == False`) AND `GET /documents/status_counts`
     status buckets (`pending == 0`, `parsing == 0`, `analyzing == 0`, `processing == 0`,
     `preprocessed == 0`, `failed == 0`, `processed >= --expected-docs`) using exponential
     backoff + jitter.
  3. Fails fast immediately if any document enters `failed` status.
"""

from __future__ import annotations

import argparse
import http.client
import json
import random
import sys
import time
import urllib.error
import urllib.request
from typing import Any


def _get_json(url: str, api_key: str | None, timeout_sec: float = 10.0) -> Any:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        if resp.status != 200:
            raise RuntimeError(f"GET {url} returned HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def wait_for_health(base_url: str, api_key: str | None, timeout_sec: float) -> None:
    deadline = time.monotonic() + timeout_sec
    delay = 0.5
    last_err = "unknown"
    while time.monotonic() < deadline:
        try:
            _get_json(f"{base_url}/health", api_key)
            return
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
            TimeoutError,
            RuntimeError,
            json.JSONDecodeError,
        ) as exc:
            last_err = str(exc)
            sleep_for = min(delay, max(0.1, deadline - time.monotonic()))
            time.sleep(sleep_for)
            delay = min(delay * 1.8, 5.0)
    raise TimeoutError(f"LightRAG /health not ready within {timeout_sec}s (last error: {last_err})")


def _extract_status_counts(docs_payload: Any) -> tuple[dict[str, int], list[str]]:
    counts = {
        "pending": 0,
        "parsing": 0,
        "analyzing": 0,
        "processing": 0,
        "preprocessed": 0,
        "processed": 0,
        "failed": 0,
    }
    failed_details: list[str] = []

    if isinstance(docs_payload, dict) and isinstance(docs_payload.get("status_counts"), dict):
        raw_counts = docs_payload["status_counts"]
        for bucket in counts:
            val = raw_counts.get(bucket, 0)
            if isinstance(val, int):
                counts[bucket] = val
        return counts, failed_details

    statuses = docs_payload.get("statuses", docs_payload) if isinstance(docs_payload, dict) else {}
    if not isinstance(statuses, dict):
        return counts, failed_details

    for raw_key, items in statuses.items():
        key = str(raw_key).strip().lower()
        for bucket in counts:
            if bucket in key:
                if isinstance(items, list):
                    counts[bucket] += len(items)
                    if bucket == "failed":
                        for item in items:
                            if isinstance(item, dict):
                                doc_id = item.get("id") or item.get("file_path") or "<unknown>"
                                err = item.get("error_msg") or item.get("error") or "indexing failed"
                                failed_details.append(f"{doc_id}: {err}")
                            else:
                                failed_details.append(str(item))
                elif isinstance(items, int):
                    counts[bucket] += items
    return counts, failed_details


def wait_for_indexing(
    base_url: str,
    api_key: str | None,
    *,
    expected_docs: int,
    timeout_sec: float,
) -> dict[str, int]:
    deadline = time.monotonic() + timeout_sec
    attempt = 0

    while time.monotonic() < deadline:
        pipeline = _get_json(f"{base_url}/documents/pipeline_status", api_key)
        busy = bool(pipeline.get("busy", False)) if isinstance(pipeline, dict) else False

        docs_payload = _get_json(f"{base_url}/documents/status_counts", api_key)
        counts, failed_details = _extract_status_counts(docs_payload)

        if counts["failed"] > 0:
            latest_msg = (
                str(pipeline.get("latest_message", "")).strip()
                if isinstance(pipeline, dict)
                else ""
            )
            detail_str = "; ".join(failed_details) or latest_msg or f"{counts['failed']} failed document(s)"
            raise RuntimeError(f"LightRAG indexing entered FAILED state ({counts['failed']} failed): {detail_str}")

        in_flight = (
            counts["pending"]
            + counts["parsing"]
            + counts["analyzing"]
            + counts["processing"]
            + counts["preprocessed"]
        )
        if not busy and in_flight == 0 and counts["processed"] >= expected_docs:
            return counts

        base_backoff = min(1.0 * (2**attempt), 10.0)
        jitter = random.uniform(0.0, 0.35 * base_backoff)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(base_backoff + jitter, remaining))
        attempt += 1

    raise TimeoutError(
        f"LightRAG indexing did not converge within {timeout_sec}s "
        f"(expected_docs={expected_docs})."
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Poll LightRAG health and async indexing readiness.")
    ap.add_argument("--base-url", default="http://localhost:9621", help="LightRAG server base URL")
    ap.add_argument("--api-key", default=None, help="Optional LightRAG X-API-Key")
    ap.add_argument("--expected-docs", type=int, default=9, help="Minimum processed document count required")
    ap.add_argument("--health-timeout", type=float, default=45.0, help="Max seconds to wait for /health")
    ap.add_argument("--index-timeout", type=float, default=300.0, help="Max seconds to wait for indexing")
    ap.add_argument("--health-only", action="store_true", help="Only verify /health readiness")
    args = ap.parse_args()

    base_url = args.base_url.rstrip("/")
    try:
        wait_for_health(base_url, args.api_key, args.health_timeout)
        if args.health_only:
            print(f"[PASS] LightRAG healthy at {base_url}/health")
            return 0
        counts = wait_for_indexing(
            base_url,
            args.api_key,
            expected_docs=args.expected_docs,
            timeout_sec=args.index_timeout,
        )
        print(f"[PASS] LightRAG indexing ready: {json.dumps(counts, sort_keys=True)}")
        return 0
    except (TimeoutError, RuntimeError, urllib.error.URLError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
