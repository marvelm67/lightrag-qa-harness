# phase3-4-groundedness-citation-hardening

- adopted: `phase3-4-hardened`
- components: 1 skills, 5 scripts; 4,360 always-on chars (7 file(s))

## Why this was chosen
Eliminated evaluator false positives and silent HTTP 500 report drops while proving LightRAG hybrid over-citation root cause quantitatively.

## Transferable lesson
- **cue**: Evaluating a GraphRAG/LightRAG endpoint over a small (<20 doc) corpus with localized LLM answers and transient HTTP 500 responses
- **lesson**: Use pipe-separated OR-aliases in must_contain_facts (e.g. '2026-10-01|1 Oktober 2026'), retry HTTP 500 and persist HTTPStatusError into the eval JSON report, and add POST /query/data + chunk_top_k diagnostic tests to separate real over-citation CITATION_DRIFT from factual FAHR.
- **evidence**: TC-RAG-20 FAHR rose 0.50->1.00 after alias matching; TC-RAG-19 recovered from HTTP 500 via retry; POST /query/data proved hybrid pulled 56/62 entities and 9/9 chunks while chunk_top_k=2 raised TC-RAG-16 CFP 4.5x (0.11->0.50) at FAHR=1.00.
- **confidence**: high
