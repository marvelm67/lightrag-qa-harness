# MeterFlow API Rate Limits & Soft Throttling Specification

- **Document ID:** `MF-DOC-07`
- **Version:** `1.0`
- **Effective Date:** `2026-02-01`
- **Owner:** API Gateway Engineering (`gateway-eng@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Overview

MeterFlow Cloud enforces distributed token-bucket rate limits at the ingestion gateway to maintain low tail latency across shared regional clusters. Under abnormal usage spikes, protective throttling profiles replace baseline throughput ceilings with controlled burst limits and explicit client backoff instructions.

## Endpoint Profile: `/v2/events/batch`

The primary high-throughput ingestion endpoint `/v2/events/batch` accepts JSON event arrays over HTTPS (`https://ingest.example.test/v2/events/batch`).

| Operational State | Active Profile | Burst Limit (`req/s`) | HTTP Status on Excess | Response Header |
| --- | --- | --- | --- | --- |
| Normal Operations | `BASELINE-BATCH` | `2,000 req/s` | `HTTP 429` | `Retry-After: 5` |
| Soft Throttle Active | `THROTTLE-SOFT-80` | `400 req/s` | `HTTP 429` | `Retry-After: 30` |

## Soft Throttle Behavior (`THROTTLE-SOFT-80`)

When profile `THROTTLE-SOFT-80` is activated on an account:

1. **Burst Ceiling Reduction:** The burst rate limit for `/v2/events/batch` is immediately reduced from **`2,000 req/s`** down to **`400 req/s`** (an 80% reduction in peak burst capacity).
2. **Rejection Response:** Any request exceeding `400 req/s` while `THROTTLE-SOFT-80` is active is rejected with **`HTTP 429`** (*Too Many Requests*).
3. **Mandatory Backoff Header:** Rejected responses include the HTTP header **`Retry-After: 30`**, instructing client SDKs and ingestion workers to wait 30 seconds before retrying the rejected batch.
4. **No Silent Drops:** Rejected batches returning `HTTP 429` are neither partially persisted nor billed toward monthly event consumption. Clients should buffer payloads locally and honor `Retry-After: 30`.
5. **Recovery Condition:** `THROTTLE-SOFT-80` automatically lifts at `00:00 UTC` on the first day of the next calendar month, or earlier if Billing Operations applies an approved quota uplift override.

## Client Integration Guidance

- Do not retry `HTTP 429` responses in tight loops; always parse the integer value of the `Retry-After` header and add bounded jitter.
- Monitor the response header `X-MeterFlow-Throttle-Profile` to detect transitions between `BASELINE-BATCH` and `THROTTLE-SOFT-80` before ingestion buffers saturate.
