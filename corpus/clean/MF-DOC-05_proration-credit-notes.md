# MeterFlow Mid-Cycle Proration & Credit Note Policy

- **Document ID:** `MF-DOC-05`
- **Version:** `1.0`
- **Effective Date:** `2026-02-15`
- **Owner:** Finance Systems (`finance-sys@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Objective

This document specifies how MeterFlow Cloud calculates prorated charges during mid-cycle plan upgrades and defines authorization limits for automated credit note issuance.

## Mid-Cycle Upgrade Proration (`PRORATION-UTC-MIN`)

When an active account upgrades its subscription tier or committed monthly quota midway through a calendar month, billing adjustments are calculated using the `PRORATION-UTC-MIN` engine:

1. **Granularity:** Proration is computed to the exact **UTC minute** (`PRORATION-UTC-MIN`) from the timestamp the upgraded entitlement becomes active through `23:59 UTC` on the final day of that calendar month.
2. **Unused Time Credit:** The remaining unused minutes on the prior plan are credited proportionally against the old base fee and netted directly on the same adjustment cycle.
3. **Downgrade Timing:** Plan downgrades are excluded from mid-cycle proration and take effect strictly at `00:00 UTC` on the first day of the next calendar month.
4. **Rounding Rule:** Intermediate minute-level ratios retain 8 decimal places; final line-item monetary totals are rounded half-even to 2 decimal places.

## Automated Credit Note Threshold (`CN-AUTO-CAP`)

MeterFlow Cloud supports automated generation of billing credit notes to resolve verified metering discrepancies, duplicate charges, or approved promotional adjustments.

| Governance Rule | Threshold / Requirement | Approver |
| --- | --- | --- |
| Automated Credit Note Limit (`CN-AUTO-CAP`) | Up to `$2,500` per invoice adjustment | Automated billing workflow |
| Above-Cap Credit Notes | Strictly above `$2,500` | Manual Finance approval required |
| Audit Record Retention | 7 years (immutable ledger entry) | Finance Compliance (`finance-audit@example.test`) |

### Operational Controls

- Splitting a single discrepancy above `$2,500` into multiple smaller credit notes to bypass `CN-AUTO-CAP` is strictly prohibited and flagged by automated reconciliation checks.
- Any credit note issued under `CN-AUTO-CAP` references the original locked invoice identifier and includes a machine-readable reason code.
- Manual refunds or unconditional return guarantees are not granted by `CN-AUTO-CAP`; disputed adjustments over `$2,500` must include supporting telemetry logs before Finance review.
