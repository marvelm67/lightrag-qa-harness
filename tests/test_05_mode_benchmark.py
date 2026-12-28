"""FR-007 mode accuracy matrix (TC-RAG-27) and sequential latency benchmark (TC-RAG-28).

Runs live against HKUDS/LightRAG (:9621) with ENABLE_LLM_CACHE=false and paced
Gemini Free Tier requests. Always flushes artifacts/benchmark.json on teardown.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from rag_eval.client import GoldenRagCase, InfraRateLimitError, LightRagClient
from rag_eval.evaluators import evaluate_fact_anchor_hit_rate, evaluate_retrieval_context

pytestmark = pytest.mark.live_gemini

MATRIX_MODES: tuple[str, ...] = ("naive", "local", "hybrid")
LATENCY_MODES: tuple[str, ...] = ("naive", "local", "global", "hybrid")
MATRIX_CHAIN_IDS: tuple[str, ...] = ("TC-RAG-13", "TC-RAG-14", "TC-RAG-15")
LATENCY_RUNS_PER_MODE = 3

NAIVE_P95_SLO_MS = 10_000.0
HYBRID_P95_SLO_MS = 25_000.0


def _percentile(values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0..100) for a non-empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    weight = rank - low
    return round(ordered[low] + (ordered[high] - ordered[low]) * weight, 2)


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


@pytest.fixture(scope="module")
def benchmark_state(repo_root: Path) -> Iterator[dict[str, Any]]:
    """Collect TC-RAG-27 & TC-RAG-28 telemetry and always flush artifacts/benchmark.json."""
    state: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tc_rag_27": {},
        "tc_rag_28": {},
        "mode_summary": {},
        "tc_results": [],
    }
    yield state

    # Merge mode_summary across accuracy matrix and latency benchmark
    tc27_modes = state.get("tc_rag_27", {}).get("per_mode", {})
    tc28_modes = state.get("tc_rag_28", {}).get("per_mode", {})
    all_modes = sorted(set(tc27_modes.keys()) | set(tc28_modes.keys()))
    mode_summary: dict[str, dict[str, Any]] = {}
    for mode in all_modes:
        entry: dict[str, Any] = {}
        if mode in tc27_modes:
            entry.update(tc27_modes[mode])
        if mode in tc28_modes:
            entry.update(tc28_modes[mode])
        mode_summary[mode] = entry
    state["mode_summary"] = mode_summary
    state["tc_results"] = sorted(state.get("tc_results", []), key=lambda item: str(item.get("tc_id", "")))

    artifacts_dir = repo_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report_path = artifacts_dir / "benchmark.json"
    report_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\n[benchmark] Wrote {report_path}")


def test_tc_rag_27_mode_accuracy_matrix(
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
    benchmark_state: dict[str, Any],
) -> None:
    """TC-RAG-27: Compare naive, local, and hybrid CAR & FAHR on 3 multi-hop chains."""
    rows: list[dict[str, Any]] = []
    per_mode: dict[str, dict[str, Any]] = {}
    http_errors: list[str] = []

    try:
        for mode in MATRIX_MODES:
            cars: list[float] = []
            fahrs: list[float] = []
            ctx_latencies: list[float] = []
            ans_latencies: list[float] = []
            total_latencies: list[float] = []

            for tc_id in MATRIX_CHAIN_IDS:
                case = golden_cases_by_id[tc_id]
                try:
                    ctx_resp = lightrag_client.query(
                        case.query,
                        mode=mode,
                        only_need_context=True,
                        include_references=True,
                    )
                    ans_resp = lightrag_client.query(
                        case.query,
                        mode=mode,
                        only_need_context=False,
                        include_references=True,
                    )
                except httpx.HTTPStatusError as exc:
                    err_msg = f"{mode}/{tc_id}: HTTP {exc.response.status_code}"
                    http_errors.append(err_msg)
                    rows.append(
                        {
                            "mode": mode,
                            "tc_id": tc_id,
                            "car": None,
                            "fahr": None,
                            "ctx_latency_ms": None,
                            "answer_latency_ms": None,
                            "defect_category": "SCHEMA_ERROR",
                            "error": err_msg,
                        }
                    )
                    continue

                car_res = evaluate_retrieval_context(ctx_resp.response, case)
                fahr_res = evaluate_fact_anchor_hit_rate(ans_resp.response, case)
                assert 0.0 <= car_res.car <= 1.0
                assert 0.0 <= fahr_res.fahr <= 1.0

                cars.append(car_res.car)
                fahrs.append(fahr_res.fahr)
                ctx_latencies.append(ctx_resp.latency_ms)
                ans_latencies.append(ans_resp.latency_ms)
                total_latencies.append(ans_resp.latency_ms)

                rows.append(
                    {
                        "mode": mode,
                        "tc_id": tc_id,
                        "car": round(car_res.car, 4),
                        "fahr": round(fahr_res.fahr, 4),
                        "ctx_latency_ms": round(ctx_resp.latency_ms, 2),
                        "answer_latency_ms": round(ans_resp.latency_ms, 2),
                        "missing_anchors": car_res.missing_anchors,
                        "missing_facts": fahr_res.missing_facts,
                        "defect_category": car_res.defect_category or fahr_res.defect_category,
                    }
                )
                print(
                    f"[TC-RAG-27] mode={mode:6s} chain={tc_id} "
                    f"car={car_res.car:.2f} fahr={fahr_res.fahr:.2f} "
                    f"ctx_ms={ctx_resp.latency_ms:.1f} ans_ms={ans_resp.latency_ms:.1f}"
                )

            per_mode[mode] = {
                "mean_car": _mean(cars),
                "mean_fahr": _mean(fahrs),
                "mean_ctx_latency_ms": round(_mean(ctx_latencies), 2),
                "mean_answer_latency_ms": round(_mean(ans_latencies), 2),
                "mean_latency_ms": round(_mean(total_latencies), 2),
                "samples": len(cars),
            }
    except InfraRateLimitError as exc:
        benchmark_state["tc_results"].append(
            {
                "tc_id": "TC-RAG-27",
                "status": "Skipped",
                "defect_category": "INFRA_RATE_LIMIT",
                "metrics": per_mode,
                "latency_ms": 0.0,
                "summary": f"Skipped on rate limit: {exc}",
            }
        )
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")

    defect_category = "SCHEMA_ERROR" if http_errors else None
    status = "Fail" if http_errors else "Pass"
    avg_latency = round(_mean([m["mean_latency_ms"] for m in per_mode.values() if m["samples"] > 0]), 2)
    summary_parts = [
        f"{m}: CAR={stats['mean_car']:.2f}, FAHR={stats['mean_fahr']:.2f}, lat={stats['mean_answer_latency_ms']:.1f}ms"
        for m, stats in per_mode.items()
    ]
    summary = " | ".join(summary_parts)

    benchmark_state["tc_rag_27"] = {
        "chains": list(MATRIX_CHAIN_IDS),
        "modes": list(MATRIX_MODES),
        "per_mode": per_mode,
        "rows": rows,
        "http_errors": http_errors,
    }
    benchmark_state["tc_results"].append(
        {
            "tc_id": "TC-RAG-27",
            "status": status,
            "defect_category": defect_category,
            "metrics": per_mode,
            "latency_ms": avg_latency,
            "summary": summary,
        }
    )

    assert not http_errors, f"TC-RAG-27 encountered HTTP errors: {http_errors}"


def test_tc_rag_28_sequential_latency_benchmark(
    golden_cases_by_id: dict[str, GoldenRagCase],
    lightrag_client: LightRagClient,
    benchmark_state: dict[str, Any],
) -> None:
    """TC-RAG-28: Sequential p50/p95 latency benchmark across naive/local/global/hybrid."""
    probe_case = golden_cases_by_id.get("TC-RAG-13") or golden_cases_by_id["TC-RAG-28"]
    per_mode: dict[str, dict[str, Any]] = {}
    samples_by_mode: dict[str, list[float]] = {}
    http_errors: list[str] = []

    try:
        for mode in LATENCY_MODES:
            latencies: list[float] = []
            for run_idx in range(1, LATENCY_RUNS_PER_MODE + 1):
                try:
                    resp = lightrag_client.query(
                        probe_case.query,
                        mode=mode,
                        only_need_context=False,
                        include_references=True,
                    )
                except httpx.HTTPStatusError as exc:
                    err_msg = f"{mode}/run-{run_idx}: HTTP {exc.response.status_code}"
                    http_errors.append(err_msg)
                    continue

                latencies.append(round(resp.latency_ms, 2))
                print(
                    f"[TC-RAG-28] mode={mode:6s} run={run_idx}/{LATENCY_RUNS_PER_MODE} "
                    f"latency_ms={resp.latency_ms:.1f}"
                )

            samples_by_mode[mode] = latencies
            per_mode[mode] = {
                "runs": len(latencies),
                "min_ms": round(min(latencies), 2) if latencies else 0.0,
                "max_ms": round(max(latencies), 2) if latencies else 0.0,
                "p50_ms": _percentile(latencies, 50.0),
                "p95_ms": _percentile(latencies, 95.0),
            }
            print(
                f"[TC-RAG-28] mode={mode:6s} p50={per_mode[mode]['p50_ms']:.1f}ms "
                f"p95={per_mode[mode]['p95_ms']:.1f}ms "
                f"min={per_mode[mode]['min_ms']:.1f}ms max={per_mode[mode]['max_ms']:.1f}ms"
            )
    except InfraRateLimitError as exc:
        benchmark_state["tc_results"].append(
            {
                "tc_id": "TC-RAG-28",
                "status": "Skipped",
                "defect_category": "INFRA_RATE_LIMIT",
                "metrics": per_mode,
                "latency_ms": 0.0,
                "summary": f"Skipped on rate limit: {exc}",
            }
        )
        pytest.skip(f"INFRA_RATE_LIMIT: {exc}")

    slo_violations: list[str] = []
    if per_mode.get("naive", {}).get("p95_ms", 0.0) > NAIVE_P95_SLO_MS:
        slo_violations.append(f"naive p95={per_mode['naive']['p95_ms']}ms > {NAIVE_P95_SLO_MS}ms")
    if per_mode.get("hybrid", {}).get("p95_ms", 0.0) > HYBRID_P95_SLO_MS:
        slo_violations.append(f"hybrid p95={per_mode['hybrid']['p95_ms']}ms > {HYBRID_P95_SLO_MS}ms")

    if http_errors:
        defect_category: str | None = "SCHEMA_ERROR"
        status = "Fail"
    elif slo_violations:
        defect_category = "LATENCY_SLO"
        status = "Fail"
    else:
        defect_category = None
        status = "Pass"

    overall_p50 = round(_mean([m["p50_ms"] for m in per_mode.values() if m["runs"] > 0]), 2)
    summary = " | ".join(
        f"{m}: p50={stats['p50_ms']:.1f}ms, p95={stats['p95_ms']:.1f}ms"
        for m, stats in per_mode.items()
    )

    benchmark_state["tc_rag_28"] = {
        "probe_tc_id": probe_case.tc_id,
        "runs_per_mode": LATENCY_RUNS_PER_MODE,
        "modes": list(LATENCY_MODES),
        "slo_thresholds_ms": {
            "naive_p95_ms": NAIVE_P95_SLO_MS,
            "hybrid_p95_ms": HYBRID_P95_SLO_MS,
        },
        "slo_violations": slo_violations,
        "http_errors": http_errors,
        "per_mode": per_mode,
        "samples_ms": samples_by_mode,
    }
    benchmark_state["tc_results"].append(
        {
            "tc_id": "TC-RAG-28",
            "status": status,
            "defect_category": defect_category,
            "metrics": per_mode,
            "latency_ms": overall_p50,
            "summary": summary,
        }
    )

    assert not http_errors, f"TC-RAG-28 encountered HTTP errors: {http_errors}"
    assert not slo_violations, f"TC-RAG-28 LATENCY_SLO violated: {slo_violations}"
