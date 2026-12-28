# MeterFlow Service Level Agreement (SLA) & Incident Credits

- **Document ID:** `MF-DOC-08`
- **Version:** `1.0`
- **Effective Date:** `2026-01-15`
- **Owner:** Reliability Engineering (`sre-sla@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Contractual Uptime Commitment (`TIER-PLATINUM-SLA`)

MeterFlow Cloud commits to a monthly uptime target of **`99.95%`** for the core ingestion API and query services provisioned for accounts assigned to `TIER-PLATINUM-SLA`. Monthly uptime percentage is calculated as total minutes in the UTC calendar month minus qualifying unplanned downtime minutes, divided by total minutes in the month.

## SLA Credit Matrix (`SLA-CREDIT-MATRIX`)

If verified monthly uptime for a `TIER-PLATINUM-SLA` account drops below `99.95%`, the customer is eligible for a service credit calculated as a percentage of the monthly base subscription fee according to `SLA-CREDIT-MATRIX`:

| Verified Monthly Uptime | Eligible Service Credit | Reference Matrix |
| --- | --- | --- |
| `>= 99.95%` | `0%` (Target met) | `SLA-CREDIT-MATRIX` |
| `99.00% – 99.94%` | **`10%`** credit | `SLA-CREDIT-MATRIX` |
| `< 99.00%` | **`25%`** credit | `SLA-CREDIT-MATRIX` |

### Claim Procedure & Deadline

- **Claim Window:** Eligible customers must submit a formal SLA credit claim within **`15 business days`** (`15 hari kerja`) after the end of the affected calendar month.
- **Required Evidence:** Claims must cite the incident ticket reference, affected UTC timestamps, and observed error rates sent to `sla-claims@example.test` (or uploaded via `https://status.example.test`).
- **Late Claims:** Requests submitted after `15 business days` expire automatically and cannot be applied retroactively.

## Exclusions from Downtime Calculations

The following events are excluded when determining `SLA-CREDIT-MATRIX` eligibility:

1. Scheduled maintenance announced at least 72 hours in advance via `https://status.example.test`.
2. Client-side throttling rejections (`HTTP 429`) caused by exceeding configured rate limits.
3. Unavailability resulting from customer network failures, expired TLS certificates, or malformed ingestion payloads.

Approved SLA credits are applied exclusively against future subscription invoices and are not redeemable as cash refunds.
