# MeterFlow Webhook Retry & Dead-Letter Queue (DLQ) Specification

- **Document ID:** `MF-DOC-04`
- **Version:** `1.0` (DLQ retention rule partially superseded by `MF-DOC-09` v2.0 effective `2026-10-01`)
- **Effective Date:** `2026-02-01`
- **Owner:** Platform Messaging (`messaging-eng@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Purpose

This specification defines outbound webhook delivery guarantees, exponential backoff scheduling, and dead-letter queue (DLQ) retention behavior for billing lifecycle notifications generated under dunning schedule `DUN-SCHED-B2B-02`.

## Triggered Event: `invoice.payment_failed`

Whenever dunning schedule `DUN-SCHED-B2B-02` is initiated after a failed recurring invoice debit, MeterFlow emits the signed webhook event `invoice.payment_failed` to the customer's registered HTTPS callback endpoint (for example, `https://hooks.example.test/billing`).

## Exponential Retry Policy (`WH-RETRY-EXP-5`)

All `invoice.payment_failed` deliveries executed under `DUN-SCHED-B2B-02` are governed by retry profile `WH-RETRY-EXP-5`:

| Parameter | Configured Value | Notes |
| --- | --- | --- |
| Retry Profile ID | `WH-RETRY-EXP-5` | Bound to `DUN-SCHED-B2B-02` |
| Total Delivery Attempts | `5` retries | After initial delivery attempt fails |
| Backoff Schedule | `1m, 5m, 30m, 2h, 12h` | Exponential interval spacing |
| Per-Attempt HTTP Timeout | `10s` | Socket + response header deadline |
| Retryable Status Codes | `408`, `429`, `500`, `502`, `503`, `504` | Plus TCP/TLS connection errors |
| Non-Retryable Status Codes | `400`, `401`, `403`, `404`, `410` | Moved immediately to DLQ |

Each delivery attempt carries an HMAC-SHA256 signature header computed with the tenant webhook secret so downstream receivers can reject forged events.

## Dead-Letter Queue Baseline (`DLQ-RETENTION-7D`)

If all `5` exponential retries under `WH-RETRY-EXP-5` fail (or if a non-retryable HTTP response is returned), the undelivered `invoice.payment_failed` payload is persisted into dead-letter queue profile `DLQ-RETENTION-7D`.

- **Baseline Retention Period:** Under v1.0 baseline rules, events placed in `DLQ-RETENTION-7D` are retained for **7 days** (`7 hari` standard retention) before automatic expiration and deletion.
- **Replay Capability:** Operations teams can trigger manual replay of any intact payload inside the active retention window via the internal messaging API.
- **Version Notice:** Baseline `7 days` retention remains the default for non-overridden profiles. Always consult subsequent policy changelog documents (specifically `MF-DOC-09`) for effective overrides introduced after `2026-10-01`.
