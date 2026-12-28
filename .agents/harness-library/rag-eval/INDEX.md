# Experience Library — rag-eval

Each entry is an earlier task in this domain whose adapted harness was adopted, stored with its FULL editable harness tree and evidence-supported lesson. Browse this index first, then inspect relevant entries before editing.

## `harnesses/phase3-4-groundedness-citation-hardening/`
- harness: `harnesses/phase3-4-groundedness-citation-hardening/harness/` — 1 skills, 5 scripts; 4,360 always-on chars
- details: `harnesses/phase3-4-groundedness-citation-hardening/EXPERIENCE.md`
- cue:     Evaluating a GraphRAG/LightRAG endpoint over a small (<20 doc) corpus with localized LLM answers and transient HTTP 500 responses
- lesson:  Use pipe-separated OR-aliases in must_contain_facts (e.g. '2026-10-01|1 Oktober 2026'), retry HTTP 500 and persist HTTPStatusError into the eval JSON report, and add POST /query/data + chunk_top_k diagnostic tests to separate real over-citation CITATION_DRIFT from factual FAHR.
