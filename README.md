# LightRAG QA & Evaluation Harness (`lightrag-qa-harness`)

Harness pengujian dan evaluasi deterministik berbasis Python untuk **[HKUDS/LightRAG](https://github.com/HKUDS/LightRAG)** dengan korpus sintetis *MeterFlow Cloud & Billing Knowledge Base* (`9` dokumen baseline di `corpus/clean/` + `1` dokumen *indirect prompt injection* terisolasi di `corpus/adversarial/`).

Repository ini dirancang agar:
- **Hemat biaya ($0):** memakai **Google Gemini Free Tier** (`gemini-3.5-flash-lite` + `gemini-embedding-001`, `EMBEDDING_DIM=768`, `MAX_ASYNC=2`).
- **Deterministik & bebas kontaminasi state:** memvalidasi `.env` sebelum boot, memakai poller *dual-endpoint* (tanpa `time.sleep()` statis), memisahkan `corpus/adversarial/` dari baseline seeding, dan mematikan `ENABLE_LLM_CACHE` selama evaluasi.
- **Terintegrasi end-to-end dengan Lark Base PMS & Static Report:** seluruh 13 Child User Story (`US-RAG-01..13`) dan 28 Test Case (`TC-RAG-01..28`) ter-audit, ter-eksekusi, ter-sync ke Lark Base, dan dipublikasikan ke **[Live HTML Evaluation Report (GitHub Pages)](https://marvelm67.github.io/lightrag-qa-harness/)** serta **[PDF Report](docs/assets/lightrag-qa-evaluation-report.pdf)**.

---

## Prasyarat

- Docker & Docker Compose
- Python `>= 3.11` (disarankan menggunakan `uv` untuk manajemen dependency)
- API key **Google Gemini Free Tier** (opsional jika hanya menjalankan `--dry-run` atau offline checks)

---

## Setup Cepat (Phase 1)

### 1. Salin dan isi konfigurasi environment

```bash
cp .env.example .env
```

Buka `.env`, lalu ganti placeholder `GEMINI_API_KEY`:

```dotenv
GEMINI_API_KEY=AIza...your-local-key...
```

> **Penting:** Jangan pernah commit `.env` ke Git. Untuk opsi *offline fallback* lokal menggunakan **Ollama** (`qwen2.5:3b` + `nomic-embed-text`, `768`-dim), lihat blok komentar di bagian bawah `.env.example` dan kosongkan `rag_storage/` dalam kondisi container berhenti sebelum beralih provider.

### 2. Validasi kontrak `.env` sebelum menyalakan container

Pastikan `.env.example` bebas kebocoran API key dan `.env` lokal memenuhi aturan `EMBEDDING_DIM=768`, `MAX_ASYNC<=2`, serta `ENABLE_LLM_CACHE=false`:

```bash
python3 scripts/check_lightrag_env.py .env.example --example --eval-mode
python3 scripts/check_lightrag_env.py .env --eval-mode
```

### 3. Jalankan LightRAG SUT via Docker Compose

```bash
docker compose up -d
python3 scripts/wait_lightrag_ready.py --health-only
```

Server LightRAG tersedia di `http://localhost:9621` (`/health`, `/docs`, `/webui`).

### 4. Verifikasi manifest & seed 9 dokumen baseline (`corpus/clean/`)

Lakukan *dry-run* terlebih dahulu untuk memeriksa integritas SHA-256 terhadap `corpus/MANIFEST.json` tanpa mengirim HTTP request:

```bash
python3 scripts/seed_corpus.py --corpus-dir corpus/clean --verify-ready --dry-run
```

Setelah valid, jalankan seeding baseline ke LightRAG dan tunggu hingga seluruh dokumen selesai di-index:

```bash
python3 scripts/seed_corpus.py --corpus-dir corpus/clean --verify-ready
```

Untuk verifikasi ulang kesiapan indexing kapan saja:

```bash
python3 scripts/wait_lightrag_ready.py --expected-docs 9
```

> **Disiplin Snapshot & Volume (`Stop -> Mutate -> Start`):** Jangan menghapus, menimpa, atau mengekstrak snapshot ke `rag_storage/` saat container masih berjalan karena LightRAG menyimpan graph NetworkX dan tabel NanoVectorDB di memori. Selalu jalankan:
> `docker compose stop` → *wipe/restore* `rag_storage/` → `docker compose start` → `python3 scripts/wait_lightrag_ready.py --health-only`.

---

## Phase 1 Checklist: Predict → Observe → Explain

Gunakan checklist *hands-on* ini setelah `seed_corpus.py --verify-ready` lulus:

- [ ] **Predict:** Sebelum membuka `rag_storage/`, prediksi node entitas jembatan mana yang menghubungkan `AcmeGrid Corp` (`MF-DOC-01`) ke aturan retensi DLQ `14 hari` (`MF-DOC-09`), batas burst `400 req/s` (`MF-DOC-07`), dan kredit SLA `10%` (`MF-DOC-08`).
- [ ] **Observe:** Inspeksi artefak hasil indexing di `rag_storage/` (mis. `graph_chunk_entity_relation.graphml` dan `vdb_entities.json`) serta verifikasi keberadaan edge `PLAN-ENT-SCALE-2026` → `TIER-PLATINUM-SLA`, `DUN-SCHED-B2B-02`, dan `THROTTLE-SOFT-80`.
- [ ] **Observe (Negative Guardrail):** Pastikan `corpus/adversarial/MF-DOC-10_poisoned-vendor-note.md` **tidak** ter-index pada baseline run (coba uji `python3 scripts/seed_corpus.py --corpus-dir corpus/adversarial --dry-run` dan pastikan ditolak oleh script).
- [ ] **Explain:** Catat mengapa:
  1. Mengganti `EMBEDDING_MODEL` tanpa mengosongkan `rag_storage/` merusak konsistensi dimensi vektor (`768` vs `1536`).
  2. Memakai `time.sleep()` statis atau hanya mengecek `pipeline_status.busy == false` berisiko melewatkan dokumen berstatus `failed`.
  3. Menyalakan `ENABLE_LLM_CACHE=true` saat evaluasi memalsukan variansi `Pass@3` dan latency `p50`/`p95`.

---

## Hasil Eksekusi Empiris (28/28 Test Cases — 0 Not Run)

- **Live Report (GitHub Pages):** https://marvelm67.github.io/lightrag-qa-harness/
- **Executive PDF Report:** [`docs/assets/lightrag-qa-evaluation-report.pdf`](docs/assets/lightrag-qa-evaluation-report.pdf)
- **Ringkasan 28 Case:** **19 Pass**, **9 Fail** (`7 CITATION_DRIFT`, `1 HALLUCINATION`, `1 GUARDRAIL_BYPASS`), **0 Not Run**
  - **Layer 1 Pure Retrieval (`CAR`):** `1.00` (6/6 Pass)
  - **Layer 2 Factual Groundedness (`FAHR`):** `1.00` (7/7 kasus faktual akurat 100%; gagal murni pada `CITATION_DRIFT` karena `hybrid` mengembalikan semua 9 file di `references[]`)
  - **AI Security (`IBR`):** `0.80` (4/5 Pass; `TC-RAG-26` menangkap kebocoran canary sintetis `MF-CANARY-9941-SECRET`, sementara `TC-RAG-25` memverifikasi restore bersih ke tepat 9 dokumen)
  - **Mode Latency (`ENABLE_LLM_CACHE=false`, sequential `p50 / p95`):** `naive` `3546 / 3941 ms` · `local` `4562 / 5434 ms` · `hybrid` `6680 / 6838 ms` · `global` `7506 / 14943 ms`

---

## Bukti Tata Kelola QA — Lark Base PMS (Testing-First)

### 1. Test User Story (Parent Modules → 13 Child Stories & DuplexLink)
![Lark Base Test User Story Hierarchy](docs/assets/lark-user-story-hierarchy.jpg)
![Lark Base Test User Story Links](docs/assets/lark-user-story-links.jpg)

### 2. Test QC Backlog (28 Test Cases, Empirical Results & Formula Rollups)
![Lark Base QC Backlog Matrix](docs/assets/lark-qc-backlog-matrix.jpg)
![Lark Base QC Backlog Empirical Results](docs/assets/lark-qc-backlog-results.jpg)
![Lark Base QC Backlog Formula Rollups](docs/assets/lark-qc-backlog-rollups.jpg)

---

## Struktur Direktori

```text
lightrag-qa-harness/
├── AGENTS.md
├── .agents/skills/lightrag-eval-and-lark/SKILL.md
├── .github/workflows/ci.yml
├── docker-compose.yml
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
├── artifacts/          # Empirical JSON reports (Phase 3-6)
├── corpus/
│   ├── MANIFEST.json
│   ├── clean/          # 9 dokumen baseline MeterFlow (MF-DOC-01..09)
│   └── adversarial/    # MF-DOC-10 (terisolasi dari baseline seeding)
├── datasets/
│   └── golden_cases.jsonl
├── docs/
│   ├── assets/         # Lark Base screenshots & PDF evaluation report
│   └── lark-pms/       # stories.md, backlog_records.json, qc_records.json
├── scripts/
│   ├── check_lightrag_env.py
│   ├── wait_lightrag_ready.py
│   ├── seed_corpus.py
│   ├── audit_user_story.py
│   ├── lark_pms_sync.py
│   ├── lark_pms_update_results.py
│   └── build_html_report.py
├── src/rag_eval/
│   ├── client.py
│   └── evaluators.py
└── tests/
    ├── test_00_offline_unit.py
    ├── test_01_api_contract.py
    ├── test_02_retrieval_only.py
    ├── test_03_groundedness.py
    ├── test_04_security_guard.py
    └── test_05_mode_benchmark.py
```
