# MeterFlow Regional Tax, VAT & Invoice Locking Policy

- **Document ID:** `MF-DOC-06`
- **Version:** `1.0`
- **Effective Date:** `2026-01-01`
- **Owner:** Tax & Statutory Compliance (`tax-compliance@example.test`)
- **Classification:** Internal Synthetic Knowledge Base — MeterFlow Cloud

## Purpose

This policy defines regional indirect tax calculations (GST/VAT) applied to MeterFlow Cloud invoices based on each customer's primary deployment region, and establishes the immutable invoice-locking timeline following billing period close.

## Regional Indirect Tax Schedule

| Primary Region Code | Tax Profile ID | Tax Jurisdiction | Applicable Tax Rate |
| --- | --- | --- | --- |
| `ap-southeast-1` | `TAX-SG-GST-9` | Singapore Goods and Services Tax (SG GST) | `9%` |
| `eu-central-1` | `TAX-EU-VAT-19` | Germany Value Added Tax (VAT, domestic) | `19%` |

### Singapore GST (`TAX-SG-GST-9`)

All taxable subscription charges, metered overage fees, and non-exempt add-ons billed to accounts anchored in region `ap-southeast-1` are subject to **SG GST at `9%`** under tax profile `TAX-SG-GST-9`.

- The `9%` tax line is calculated on the net subtotal after eligible mid-cycle proration credits or service credits have been deducted.
- Tax invoices display the tax profile code `TAX-SG-GST-9`, the invoice currency, and the exact GST amount itemized separately from service charges.
- Reverse-charge exemptions apply only if a valid statutory exemption certificate is verified and archived prior to period close.

## Invoice Finalization & Locking (`T+24h`)

To preserve accounting integrity across statutory filings and automated payment gateways:

1. **Draft Reconciliation Window:** Immediately after `00:00 UTC` on the first day following month-end close, MeterFlow enters a 24-hour draft verification period for automated metering checks.
2. **Permanent Lock Deadline:** Every billing invoice is finalized and **permanently locked at `T+24h`** after billing period close.
3. **Post-Lock Corrections:** Once locked at `T+24h`, an invoice cannot be edited, deleted, or overwritten in place. Any verified billing correction discovered after lock must be issued as a separate credit note or supplemental debit memo referencing the locked invoice ID.
4. **Notification Endpoint:** Finalized PDF and JSON invoice artifacts are published via `https://invoices.example.test` with SHA-256 integrity digests.
