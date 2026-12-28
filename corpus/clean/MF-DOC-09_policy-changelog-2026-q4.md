# MeterFlow Policy Changelog — Q4 2026 Effective Overrides

- **Document ID:** `MF-DOC-09`
- **Version:** `2.0`
- **Effective Date:** `2026-10-01`
- **Supersedes:** `MF-DOC-04` (v1.0) — *DLQ retention duration rule exclusively for `TIER-PLATINUM-SLA`*
- **Owner:** Platform Governance (`governance@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Summary of Policy Override

Effective **`2026-10-01`**, MeterFlow Cloud enacted an enterprise reliability enhancement extending dead-letter queue retention under `DLQ-RETENTION-7D` for accounts covered by **`TIER-PLATINUM-SLA`**. This v2.0 changelog **explicitly overrides** the prior v1.0 baseline duration stated in `MF-DOC-04` for Platinum-tier accounts only.

## Updated Rule: Dead-Letter Queue Retention

| Policy Dimension | Prior Rule (v1.0, before `2026-10-01`) | New Rule (v2.0, effective `2026-10-01`) | Applies To |
| --- | --- | --- | --- |
| Profile Identifier | `DLQ-RETENTION-7D` | `DLQ-RETENTION-7D` (identifier retained for backward compatibility) | All tiers |
| Retention for `TIER-PLATINUM-SLA` | `7 days` (`7 hari`) | **`14 days` (`14 hari`)** | `TIER-PLATINUM-SLA` accounts only |
| Retention for `TIER-GOLD-SLA` | `7 days` (`7 hari`) | `7 days` (`7 hari`, unchanged) | `TIER-GOLD-SLA` accounts |

## Why the Baseline Identifier Remains `DLQ-RETENTION-7D`

To avoid breaking downstream Terraform configurations, alerting dashboards, and webhook consumer contracts, the queue configuration key remains named `DLQ-RETENTION-7D`. However, the runtime retention controller checks the owning account's service-level tier (`TIER-PLATINUM-SLA` vs `TIER-GOLD-SLA`) at enqueue time:

- For **`TIER-PLATINUM-SLA`** accounts, failed `invoice.payment_failed` payloads entering `DLQ-RETENTION-7D` are preserved for **`14 days` (`14 hari`)** before expiration.
- For all other tiers (including `TIER-GOLD-SLA`), the original **`7 days` (`7 hari`)** retention window remains unchanged.

## Authoritative Precedence Rule

When evaluating questions about Q4 2026 or later (any date on or after `2026-10-01`), answers **must cite `14 days` (`14 hari`)** as the effective DLQ retention duration for `TIER-PLATINUM-SLA` accounts and **must not** report the superseded `7 days` duration as current policy for that tier.

For questions regarding retry counts and exponential backoff timing, the `MF-DOC-04` specifications remain unchanged and fully active.
