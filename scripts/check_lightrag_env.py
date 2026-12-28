#!/usr/bin/env python3
"""Deterministic pre-flight validator for LightRAG + Gemini Free Tier .env contracts.

Catches common operational traps before booting LightRAG or burning Gemini quota:
  1. EMBEDDING_DIM mismatch (e.g. LightRAG's 1536 default vs text-embedding-004's 768).
  2. Unthrottled MAX_ASYNC (>2) on Gemini Free Tier causing 429 RPM bursts during indexing.
  3. ENABLE_LLM_CACHE=true skewing Pass@3 flaky variance and p50/p95 latency benchmarks.
  4. Leaked non-placeholder API keys inside .env.example.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

EXPECTED_DIMS: dict[str, int] = {
    "text-embedding-004": 768,
    "models/text-embedding-004": 768,
    "gemini-embedding-001": 768,
    "nomic-embed-text": 768,
    "nomic-embed-text:latest": 768,
}

PLACEHOLDER_KEY_PATTERNS = (
    "",
    "your_gemini_api_key_here",
    "your-api-key-here",
    "changeme",
    "<your-gemini-api-key>",
    "replace_me",
)

REAL_GEMINI_KEY_RE = re.compile(r"^AIza[0-9A-Za-z_\-]{30,}$")


def parse_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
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


def _is_placeholder_or_ref(val: str, env: dict[str, str]) -> bool:
    cleaned = val.strip()
    if cleaned.startswith("${") and cleaned.endswith("}"):
        ref_key = cleaned[2:-1].strip()
        cleaned = env.get(ref_key, "").strip()
    return cleaned.lower() in PLACEHOLDER_KEY_PATTERNS


def validate_env(env: dict[str, str], *, is_example: bool, eval_mode: bool) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    llm_binding = env.get("LLM_BINDING", "").lower()
    emb_binding = env.get("EMBEDDING_BINDING", "").lower()
    emb_model = env.get("EMBEDDING_MODEL", "")
    emb_dim_raw = env.get("EMBEDDING_DIM", "")

    if not llm_binding:
        errors.append("Missing LLM_BINDING (expected 'gemini' or 'ollama').")
    if not emb_binding:
        errors.append("Missing EMBEDDING_BINDING (expected 'gemini' or 'ollama').")

    if not emb_dim_raw.isdigit():
        errors.append(
            f"Missing or non-integer EMBEDDING_DIM={emb_dim_raw!r}; never rely on LightRAG's 1536 default."
        )
    else:
        dim = int(emb_dim_raw)
        expected_dim = EXPECTED_DIMS.get(emb_model)
        if expected_dim is not None and dim != expected_dim:
            errors.append(
                f"EMBEDDING_DIM={dim} mismatches EMBEDDING_MODEL={emb_model!r} (expected {expected_dim})."
            )

    if llm_binding == "gemini":
        llm_model = env.get("LLM_MODEL", "")
        if not llm_model:
            errors.append("LLM_BINDING=gemini requires explicit LLM_MODEL (e.g. 'gemini-2.5-flash').")

        max_async_raw = env.get("MAX_ASYNC", "")
        if not max_async_raw.isdigit():
            errors.append("LLM_BINDING=gemini requires explicit integer MAX_ASYNC<=2 to prevent Free Tier 429 bursts.")
        elif int(max_async_raw) > 2:
            errors.append(
                f"MAX_ASYNC={max_async_raw} exceeds Gemini Free Tier safe cap (2) for multi-hop graph extraction."
            )

    for key_name in ("GEMINI_API_KEY", "LLM_BINDING_API_KEY", "EMBEDDING_BINDING_API_KEY"):
        val = env.get(key_name, "")
        if is_example and REAL_GEMINI_KEY_RE.match(val):
            errors.append(f"{key_name} in example env file looks like a real Google API key (AIza...).")

    if not is_example and llm_binding == "gemini":
        has_active_key = any(
            not _is_placeholder_or_ref(env.get(k, ""), env)
            for k in ("GEMINI_API_KEY", "LLM_BINDING_API_KEY")
        )
        if not has_active_key:
            warnings.append("No active non-placeholder GEMINI_API_KEY / LLM_BINDING_API_KEY set for live_gemini runs.")

    if eval_mode:
        llm_cache = env.get("ENABLE_LLM_CACHE", "true").lower()
        if llm_cache not in ("false", "0", "no"):
            errors.append(
                "ENABLE_LLM_CACHE must be 'false' during live query eval/benchmark runs so Pass@3 variance "
                "and p50/p95 latency are not faked by kv_store_llm_response_cache.json."
            )

    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate LightRAG .env operational invariants.")
    ap.add_argument("env_file", type=Path, help="Path to .env or .env.example")
    ap.add_argument(
        "--example",
        action="store_true",
        help="Treat file as .env.example (enforces zero real API keys)",
    )
    ap.add_argument(
        "--eval-mode",
        action="store_true",
        help="Enforce live evaluation invariants (ENABLE_LLM_CACHE=false)",
    )
    args = ap.parse_args()

    if not args.env_file.is_file():
        print(f"[FAIL] Env file not found: {args.env_file}", file=sys.stderr)
        return 1

    is_example = args.example or args.env_file.name.endswith(".example")
    env = parse_env(args.env_file)
    errors, warnings = validate_env(env, is_example=is_example, eval_mode=args.eval_mode)

    for w in warnings:
        print(f"[WARN] {w}")
    for e in errors:
        print(f"[ERROR] {e}", file=sys.stderr)

    if errors:
        print(f"[FAIL] {args.env_file} failed LightRAG env contract ({len(errors)} error(s)).", file=sys.stderr)
        return 1

    print(f"[PASS] {args.env_file} satisfies LightRAG operational invariants.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
