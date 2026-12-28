# MeterFlow Subscription Plan Quotas & Service Tiers

- **Document ID:** `MF-DOC-02`
- **Version:** `1.0`
- **Effective Date:** `2026-01-15`
- **Owner:** Product Billing (`billing-product@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Overview

MeterFlow Cloud prices event ingestion using committed monthly base quotas paired with metered overage rates. Each subscription plan also binds enrolled accounts to a service-level class that governs operational recovery, support responsiveness, and contractual uptime guarantees.

## Plan Entitlement Matrix

| Plan Code | Included Monthly Quota | Overage Rate | Bound Service Tier | Support Window |
| --- | --- | --- | --- | --- |
| `PLAN-ENT-SCALE-2026` | `5,000,000` events/month | `$0.40 / 1,000 events` | `TIER-PLATINUM-SLA` | 24x7 priority desk |
| `PLAN-GROWTH-STD-2026` | `1,000,000` events/month | `$0.65 / 1,000 events` | `TIER-GOLD-SLA` | Business hours (UTC) |

## Plan Specifications

### Enterprise Scale (`PLAN-ENT-SCALE-2026`)

`PLAN-ENT-SCALE-2026` is designed for high-volume production telemetry pipelines that require predictable unit economics and guaranteed service-level protections.

- **Base Monthly Quota:** `5,000,000` metered ingestion events per calendar month (UTC). Unused events do not roll over to subsequent billing cycles.
- **Metered Overage Rate:** `$0.40 / 1,000 events` (`$0.0004` per event) calculated strictly on usage above the `5,000,000` base allowance.
- **Service Tier Binding:** Every account enrolled in `PLAN-ENT-SCALE-2026` is automatically bound to `TIER-PLATINUM-SLA`. This tier determines eligibility for enterprise uptime credits, elevated retention policies, and priority dunning protection rules.
- **Burst & Usage Monitoring:** Consumption is evaluated continuously in rolling 5-minute windows against the monthly base quota to inform billing alerts and protective traffic policies.

### Growth Standard (`PLAN-GROWTH-STD-2026`)

`PLAN-GROWTH-STD-2026` supports mid-sized engineering teams running moderate event ingestion volumes without dedicated enterprise SLA commitments.

- **Base Monthly Quota:** `1,000,000` metered ingestion events per calendar month (UTC).
- **Metered Overage Rate:** `$0.65 / 1,000 events` above the base allowance.
- **Service Tier Binding:** Bound to `TIER-GOLD-SLA`, which uses standard retention and standard recovery workflows without Platinum extensions.

## Usage Accounting Notes

1. Only accepted ingestion payloads returning `HTTP 202` or `HTTP 200` count toward monthly event totals; rejected requests are excluded from metered usage.
2. Overage charges are aggregated at the end of each UTC calendar month and itemized as a separate line item beneath the base plan fee.
3. For exact throttling actions, dunning schedules, webhook behavior, or uptime credit percentages, consult the policy documents keyed by `TIER-PLATINUM-SLA` and the relevant operational profile identifier.
