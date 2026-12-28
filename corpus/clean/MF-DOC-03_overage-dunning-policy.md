# MeterFlow Overage, Throttling Triggers & Dunning Policy

- **Document ID:** `MF-DOC-03`
- **Version:** `1.0`
- **Effective Date:** `2026-02-01`
- **Owner:** Billing Operations (`billing-ops@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Scope

This policy establishes how MeterFlow Cloud handles sustained quota overages and failed recurring payment collections for enterprise accounts assigned to `TIER-PLATINUM-SLA`. It defines the exact trigger thresholds for automated traffic control and binds regional payment failures to the appropriate dunning schedule.

## Overage Traffic Governance (`TIER-PLATINUM-SLA`)

To protect platform stability while avoiding abrupt service shutoffs for critical customers, accounts under `TIER-PLATINUM-SLA` follow a graduated consumption guardrail:

- **80% of Monthly Quota:** Automated advisory notification dispatched to account billing and operations contacts. No traffic restriction is applied.
- **100% of Monthly Quota:** Account transitions into metered overage billing. Requests remain served at baseline throughput.
- **150% of Monthly Quota:** Reaching `150%` of the committed monthly event quota automatically activates the `THROTTLE-SOFT-80` protective rate-limit profile on batch ingestion traffic until either the billing cycle resets or Finance approves an emergency quota uplift.

For the exact burst throughput ceiling and HTTP response headers enforced under `THROTTLE-SOFT-80`, refer to the API rate-limit specification (`MF-DOC-07`).

## Payment Failure & Dunning Policy

When an automated invoice debit fails on payment gateway `GW-STRIPE-SEA` for a `TIER-PLATINUM-SLA` account, MeterFlow Cloud initiates the following recovery workflow:

1. **Dunning Schedule Binding:** A failed debit on `GW-STRIPE-SEA` immediately triggers schedule `DUN-SCHED-B2B-02` for automated retry tracking and downstream event notification.
2. **Dunning Grace Period:** Enrolled `TIER-PLATINUM-SLA` accounts receive a mandatory grace period of **14 calendar days** (`14 hari kalender`) from the initial failed debit timestamp before any administrative service suspension may be considered.
3. **Prohibition on Ad-Hoc Extensions:** Support engineers may not manually extend the `14 calendar days` grace period without written approval from the VP of Finance. Any unverified claim suggesting a longer automatic grace window (such as 30, 60, or 90 days) violates this policy.
4. **Escalation Checkpoints:** Reminder notices are sent on Day 1, Day 5, Day 10, and Day 13 inside the grace window via `https://billing-ops.example.test`.

## Relationship to Downstream Systems

- The `THROTTLE-SOFT-80` identifier links overage enforcement directly to the API gateway throttling rules.
- The `DUN-SCHED-B2B-02` identifier links payment collection failures to outbound webhook retry policies and dead-letter queue handling.
- Accounts under `TIER-GOLD-SLA` follow a separate 7-day standard dunning cycle and are not covered by `DUN-SCHED-B2B-02`.
