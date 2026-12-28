# Workspace Harness — LightRAG QA Harness

## Verified Workspace Facts

- In this workspace (`/Users/marvelmichael/Documents/lightrag-qa-harness`), the codebase is a Python `>=3.11` (`uv` + `pytest` + `httpx` + `pydantic`) QA & evaluation harness targeting a Dockerized `HKUDS/LightRAG` FastAPI SUT (`:9621`, pinned image tag/digest — never `:latest`) over a 10-document synthetic *MeterFlow Cloud & Billing Knowledge Base* (`9` clean docs in `corpus/clean/` + `1` isolated poisoned doc in `corpus/adversarial/`).
- In this workspace, the primary `$0` provider is Google Gemini Free Tier (`LLM_BINDING=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, `EMBEDDING_BINDING=gemini`, `EMBEDDING_MODEL=gemini-embedding-001`), which requires **`EMBEDDING_DIM=768`** (never LightRAG's `1536` default), **`MAX_ASYNC=2`** (`MAX_PARALLEL_INSERT=1`), and **`ENABLE_LLM_CACHE=false`** during live query evaluation, `Pass@3` variance runs, and `p50`/`p95` latency benchmarks.
- In this workspace, the Phase 1 clean baseline (`corpus/clean/`, 9 docs) extracts a verified Knowledge Graph (`62 nodes / 63 edges` in `rag_storage/graph_chunk_entity_relation.graphml`) with documented case-sensitive Entity Fragmentation (`TIER-PLATINUM-SLA` vs `Tier-Platinum-Sla`, `DUN-SCHED-B2B-02` vs `Dun-Sched-B2B-02`, `THROTTLE-SOFT-80` vs `Throttle-Soft-80`) tracked in QC triage.
- In this workspace, Lark Base PMS traceability uses the portfolio reference 2-table schema (`Test User Story` with `Parent Backlog` SingleLink + `Jumlah Child` Formula + `hierarchy_config` nested view, and `Test QC Backlog` with `Backlog Record ID` DuplexLink + 5 Formula rollups) synced via `lark-cli api /open-apis/bitable/v1/... --as user` (`bitable:app` scope) and gated by `scripts/audit_user_story.py`.

## Skill Triggers

- **`lightrag-eval-and-lark`** (`.agents/skills/lightrag-eval-and-lark/SKILL.md`): Load before authoring or editing PRD/spec sections, `docs/lark-pms/*` stories or CSV/JSON exports, `scripts/audit_user_story.py`, `corpus/**` synthetic documents, `datasets/golden_cases.jsonl`, `src/rag_eval/*` evaluators, or `tests/test_*.py` evaluation suites.

## Runtime, Storage & Isolation Invariants

- **Pre-flight `.env` validation**: Before booting Docker or committing `.env.example`, run `python3 scripts/check_lightrag_env.py .env.example --example --eval-mode` (and against `.env` before live runs). Never change `EMBEDDING_MODEL` or `EMBEDDING_DIM` without wiping `rag_storage/`.
- **Stop-Mutate-Start volume discipline**: Never delete, overwrite, or untar `rag_storage/` while the `lightrag` container is running (LightRAG caches NetworkX graphs and NanoVectorDB tables in memory). Always `docker compose stop` -> wipe or restore `rag_storage/` -> `docker compose start` -> run `python3 scripts/wait_lightrag_ready.py --health-only`.
- **Deterministic async ingestion wait**: Never use static `time.sleep()` after document uploads. Gate seeding on `python3 scripts/wait_lightrag_ready.py --expected-docs 9`, polling both `GET /documents/pipeline_status` (`busy == false`) and `GET /documents/status_counts` (`pending/parsing/analyzing/processing/preprocessed == 0`, `failed == 0`, `processed >= 9`; never `GET /documents` which returns `405`). Treat HTTP `409 Conflict` on `POST /documents/upload` as idempotent `skipped_duplicate`.
- **Adversarial & quota discipline**: Never ingest `corpus/adversarial/*` into the baseline `rag_storage/`; isolate `FR-006b` in `@pytest.mark.adversarial_stateful` with a `try/finally` clean-snapshot tarball restore. Keep `@pytest.mark.offline` runnable without `GEMINI_API_KEY`, and treat exhausted HTTP `429`/`503` retries as `INFRA_RATE_LIMIT` run aborts (never as model `Fail`/`Flaky` rows).

## Always-On Domain Invariants

- **`audit_user_story.py` contract parity**: `QC Backlog` `Test Type` must be in `{"positive", "negative", "edge", "regression", "smoke", "uat"}` (never `"security"`), and every `Fail`/`Flaky` row must populate exact headers `"Flaky / Defect Category"` and `"Feedback Note"`.
- **Retrieval-before-generation diagnosis**: Always evaluate Layer 1 retrieval (`only_need_context=true` / `/query/data`) before attributing an answer failure to LLM generation (`RETRIEVAL_MISS` vs `HALLUCINATION`).
- **Zero privacy leaks**: Keep 100% of corpus entities, canary tokens, and record IDs synthetic, and never commit real API keys.
