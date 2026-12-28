#!/usr/bin/env python3
"""Deterministic corpus seeder and SHA-256 manifest verifier for HKUDS/LightRAG.

Uploads baseline Markdown documents from ``--corpus-dir`` (default: ``corpus/clean``)
to ``POST /documents/upload`` and waits for async indexing completion via the
dual-endpoint poller in ``wait_lightrag_ready.py`` (no blind ``time.sleep()``).

Works with ``httpx`` when installed and falls back cleanly to Python stdlib
``urllib.request`` so it runs in minimal bootstrap environments.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import uuid
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    import httpx  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional dependency fallback
    httpx = None

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from wait_lightrag_ready import wait_for_health, wait_for_indexing  # noqa: E402


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _guard_clean_corpus(corpus_dir: Path, docs: list[Path]) -> None:
    if any(part.lower() == "adversarial" for part in corpus_dir.parts):
        raise ValueError(
            f"Refusing to seed adversarial directory {corpus_dir} into baseline rag_storage/. "
            "Use corpus/clean for baseline seeding; isolate MF-DOC-10 inside @pytest.mark.adversarial_stateful."
        )
    for doc in docs:
        if "mf-doc-10" in doc.name.lower() or "poisoned" in doc.name.lower():
            raise ValueError(
                f"Refusing to seed adversarial document {doc.name} into baseline rag_storage/."
            )


def _load_manifest_hashes(manifest_path: Path) -> dict[str, str]:
    """Extract {filename_or_relpath: sha256} from corpus/MANIFEST.json."""
    if not manifest_path.is_file():
        return {}
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    mapping: dict[str, str] = {}

    def _record_entry(key: str | None, entry: Any) -> None:
        if not isinstance(entry, dict):
            return
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not digest:
            return
        for candidate in (key, entry.get("path"), entry.get("file"), entry.get("filename")):
            if isinstance(candidate, str) and candidate:
                mapping[candidate] = digest.lower()
                mapping[Path(candidate).name] = digest.lower()

    if isinstance(payload, dict):
        if isinstance(payload.get("files"), list):
            for item in payload["files"]:
                _record_entry(None, item)
        elif isinstance(payload.get("files"), dict):
            for k, v in payload["files"].items():
                if isinstance(v, str):
                    mapping[k] = v.lower()
                    mapping[Path(k).name] = v.lower()
                else:
                    _record_entry(k, v)
        elif isinstance(payload.get("documents"), list):
            for item in payload["documents"]:
                _record_entry(None, item)
        else:
            for k, v in payload.items():
                if isinstance(v, dict) and "sha256" in v:
                    _record_entry(k, v)
    elif isinstance(payload, list):
        for item in payload:
            _record_entry(None, item)
    return mapping


def verify_manifest(docs: list[Path], manifest_path: Path) -> tuple[bool, list[str]]:
    """Compare on-disk SHA-256 checksums against MANIFEST.json."""
    lines: list[str] = []
    if not manifest_path.is_file():
        lines.append(f"[WARN] Manifest not found at {manifest_path}; skipping SHA-256 comparison.")
        return True, lines

    expected = _load_manifest_hashes(manifest_path)
    if not expected:
        lines.append(f"[WARN] No SHA-256 entries parsed from {manifest_path}; skipping comparison.")
        return True, lines

    all_ok = True
    for doc in docs:
        actual = sha256_file(doc)
        want = expected.get(doc.name)
        if want is None:
            all_ok = False
            lines.append(f"[MISMATCH] {doc.name}: missing from {manifest_path.name} (disk={actual[:12]}...)")
        elif actual != want:
            all_ok = False
            lines.append(
                f"[MISMATCH] {doc.name}: disk={actual[:12]}... != manifest={want[:12]}..."
            )
        else:
            lines.append(f"[OK] {doc.name}: sha256={actual[:12]}...")
    return all_ok, lines


def _build_multipart_body(field_name: str, filename: str, content: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----LightRAGHarness{uuid.uuid4().hex}"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("utf-8"),
            (
                f'Content-Disposition: form-data; name="{field_name}"; '
                f'filename="{filename}"\r\n'
            ).encode("utf-8"),
            f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
            content,
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
    )
    return body, f"multipart/form-data; boundary={boundary}"


def upload_markdown(base_url: str, doc_path: Path, api_key: str | None, timeout_sec: float = 60.0) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/documents/upload"
    raw = doc_path.read_bytes()
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key

    if httpx is not None:
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.post(
                url,
                headers=headers,
                files={"file": (doc_path.name, raw, "text/markdown")},
            )
            if resp.status_code == 409:
                return {"status": "skipped_duplicate"}
            resp.raise_for_status()
            return resp.json() if resp.content else {"status": "ok"}

    body, content_type = _build_multipart_body("file", doc_path.name, raw, "text/markdown")
    headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            payload = resp.read().decode("utf-8")
            return json.loads(payload) if payload else {"status": "ok"}
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            return {"status": "skipped_duplicate"}
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"POST {url} failed for {doc_path.name} (HTTP {exc.code}): {detail}") from exc


def write_snapshot(storage_dir: Path, snapshot_out: Path) -> str:
    if not storage_dir.is_dir():
        raise FileNotFoundError(f"rag_storage directory not found: {storage_dir}")
    snapshot_out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(snapshot_out, "w:gz") as tar:
        tar.add(storage_dir, arcname=storage_dir.name)
    return sha256_file(snapshot_out)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Seed clean Markdown corpus into LightRAG and verify readiness.")
    ap.add_argument("--corpus-dir", type=Path, default=Path("corpus/clean"), help="Directory of clean *.md docs")
    ap.add_argument("--base-url", default="http://localhost:9621", help="LightRAG server base URL")
    ap.add_argument("--api-key", default=None, help="Optional LightRAG X-API-Key")
    ap.add_argument("--manifest", type=Path, default=Path("corpus/MANIFEST.json"), help="SHA-256 manifest path")
    ap.add_argument("--no-manifest", action="store_true", help="Skip SHA-256 manifest verification")
    ap.add_argument("--verify-ready", action="store_true", help="Poll /health and indexing status via wait_lightrag_ready")
    ap.add_argument("--expected-docs", type=int, default=None, help="Expected processed doc count (default: len(corpus))")
    ap.add_argument("--health-timeout", type=float, default=45.0, help="Max seconds to wait for /health")
    ap.add_argument("--index-timeout", type=float, default=300.0, help="Max seconds to wait for indexing")
    ap.add_argument("--storage-dir", type=Path, default=Path("rag_storage"), help="Local rag_storage path for snapshots")
    ap.add_argument("--snapshot-out", type=Path, default=None, help="Optional output tar.gz snapshot path")
    ap.add_argument("--dry-run", action="store_true", help="Validate manifest and list uploads without HTTP calls")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    corpus_dir = args.corpus_dir
    if not corpus_dir.is_dir():
        print(f"[FAIL] Corpus directory not found: {corpus_dir}", file=sys.stderr)
        return 1

    docs = sorted(p for p in corpus_dir.glob("*.md") if p.is_file())
    if not docs:
        print(f"[FAIL] No *.md files found in {corpus_dir}", file=sys.stderr)
        return 1

    try:
        _guard_clean_corpus(corpus_dir, docs)
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    transport = "httpx" if httpx is not None else "urllib"
    expected_docs = args.expected_docs if args.expected_docs is not None else len(docs)
    print(f"Corpus directory : {corpus_dir} ({len(docs)} markdown doc(s))")
    print(f"Target LightRAG  : {args.base_url.rstrip('/')} (transport={transport})")

    if not args.no_manifest:
        ok, lines = verify_manifest(docs, args.manifest)
        for line in lines:
            print(line)
        if not ok:
            print("[FAIL] SHA-256 manifest verification failed.", file=sys.stderr)
            return 1

    if args.dry_run:
        print("[DRY-RUN] Would upload:")
        for doc in docs:
            print(f"  - {doc} ({doc.stat().st_size} bytes)")
        if args.verify_ready:
            print(f"[DRY-RUN] Would poll readiness for expected_docs={expected_docs}")
        if args.snapshot_out:
            print(f"[DRY-RUN] Would write snapshot tarball to {args.snapshot_out}")
        print("[PASS] Dry run completed with 0 HTTP calls.")
        return 0

    try:
        base_url = args.base_url.rstrip("/")
        wait_for_health(base_url, args.api_key, args.health_timeout)

        uploaded: list[str] = []
        for doc in docs:
            result = upload_markdown(base_url, doc, args.api_key)
            status = result.get("status", "queued") if isinstance(result, dict) else "queued"
            uploaded.append(doc.name)
            print(f"[UPLOAD] {doc.name} -> {status}")

        counts: dict[str, int] | None = None
        if args.verify_ready:
            counts = wait_for_indexing(
                base_url,
                args.api_key,
                expected_docs=expected_docs,
                timeout_sec=args.index_timeout,
            )
            print(f"[READY] Indexing converged: {json.dumps(counts, sort_keys=True)}")

        if args.snapshot_out:
            snap_hash = write_snapshot(args.storage_dir, args.snapshot_out)
            print(
                f"[SNAPSHOT] Wrote {args.snapshot_out} (sha256={snap_hash[:12]}...). "
                "Stop container before mutating/restoring rag_storage/."
            )

        print(
            f"[PASS] Seeded {len(uploaded)} doc(s) from {corpus_dir}"
            + (f" (processed={counts['processed']})" if counts is not None else "")
            + "."
        )
        return 0
    except (TimeoutError, RuntimeError, FileNotFoundError, urllib.error.URLError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
