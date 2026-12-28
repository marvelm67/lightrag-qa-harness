"""Shared pytest configuration and fixtures for lightrag-qa-harness."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from rag_eval.client import GoldenRagCase, LightRagClient  # noqa: E402
from rag_eval.evaluators import load_golden_cases  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    """Register canonical markers defensively alongside pyproject.toml."""
    config.addinivalue_line(
        "markers",
        "offline: Zero-API-key contract, linter, dataset, and recorded-fixture evaluator tests.",
    )
    config.addinivalue_line(
        "markers",
        "live_gemini: Live tests against Dockerized HKUDS/LightRAG backed by Gemini Free Tier (paced RPM).",
    )
    config.addinivalue_line(
        "markers",
        "adversarial_stateful: Stateful tests ingesting corpus/adversarial/* with clean rag_storage restore.",
    )


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path to the lightrag-qa-harness repository root."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def golden_cases(repo_root: Path) -> list[GoldenRagCase]:
    """Load and validate all rows from datasets/golden_cases.jsonl."""
    return load_golden_cases(repo_root / "datasets" / "golden_cases.jsonl")


@pytest.fixture(scope="session")
def golden_cases_by_id(golden_cases: list[GoldenRagCase]) -> dict[str, GoldenRagCase]:
    """Index GoldenRagCase rows by tc_id for direct test lookup."""
    return {case.tc_id: case for case in golden_cases}


@pytest.fixture(scope="session")
def lightrag_client() -> Iterator[LightRagClient]:
    """Session-scoped typed client for the running HKUDS/LightRAG server."""
    base_url = os.getenv("LIGHTRAG_BASE_URL", "http://localhost:9621")
    min_interval_env = os.getenv("RAG_CLIENT_MIN_INTERVAL_SEC")
    min_interval_sec = float(min_interval_env) if min_interval_env is not None else None
    client = LightRagClient(base_url=base_url, min_interval_sec=min_interval_sec)
    try:
        yield client
    finally:
        client.close()
