# MeterFlow Customer Roster & Billing Account Mapping

- **Document ID:** `MF-DOC-01`
- **Version:** `1.0`
- **Effective Date:** `2026-01-15`
- **Owner:** Revenue Operations (`revops@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Purpose

This registry maps MeterFlow Cloud enterprise and growth customers to their assigned subscription plan identifier, primary deployment region, and regional payment processor binding. Downstream billing engines, metering pipelines, and customer operations teams rely on this roster as the single source of truth when resolving account-level configuration.

## Active Account Assignments

| Customer Name | Account Code | Assigned Plan | Primary Region | Payment Gateway | Billing Cycle |
| --- | --- | --- | --- | --- | --- |
| `AcmeGrid Corp` | `ACCT-MF-1042` | `PLAN-ENT-SCALE-2026` | `ap-southeast-1` | `GW-STRIPE-SEA` | Calendar month (UTC) |
| `VoltStream Labs` | `ACCT-MF-1088` | `PLAN-GROWTH-STD-2026` | `eu-central-1` | `GW-ADYEN-EU` | Calendar month (UTC) |

## Account Profiles

### AcmeGrid Corp (`ACCT-MF-1042`)

`AcmeGrid Corp` operates high-throughput industrial telemetry workloads across Southeast Asia. The account is provisioned in region `ap-southeast-1` and subscribed to the enterprise plan `PLAN-ENT-SCALE-2026` under an annual master service agreement. Recurring invoices are settled automatically through the regional payment gateway `GW-STRIPE-SEA` on the first business day following period close.

- **Primary Technical Contact:** `ops-acmegrid@example.test`
- **Billing Portal Alias:** `https://billing-acmegrid.example.test`
- **Invoice Currency:** USD (taxed according to the account's primary region schedule)
- **Auto-Collection Mode:** Enabled via `GW-STRIPE-SEA`

### VoltStream Labs (`ACCT-MF-1088`)

`VoltStream Labs` operates developer analytics workloads headquartered in Central Europe. The account is deployed in region `eu-central-1` on plan `PLAN-GROWTH-STD-2026`. Monthly billing statements are collected through `GW-ADYEN-EU` with manual SEPA transfer fallback permitted by Finance.

- **Primary Technical Contact:** `infra-voltstream@example.test`
- **Billing Portal Alias:** `https://billing-voltstream.example.test`
- **Invoice Currency:** EUR
- **Auto-Collection Mode:** Enabled via `GW-ADYEN-EU`

## Roster Maintenance Rules

1. Plan migrations between `PLAN-GROWTH-STD-2026` and `PLAN-ENT-SCALE-2026` take effect only after a signed order form is recorded by Revenue Operations.
2. Changes to a customer's primary region or payment gateway binding (for example, moving from `GW-ADYEN-EU` to `GW-STRIPE-SEA`) require a 30-day advance notice window and a verified billing dry run before the next invoice close.
3. Quota limits, service-level classes, tax treatments, and operational throttling thresholds are not stored in this roster; they are defined in the corresponding plan, policy, and regional compliance documents linked by plan code, region code, and gateway identifier.
