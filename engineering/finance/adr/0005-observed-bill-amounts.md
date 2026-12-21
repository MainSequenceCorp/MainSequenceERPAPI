# ADR 0005 · Printed vendor bill amounts

13 December 2026. Local implementation decision for MainSequenceCorp/MainSequenceERPAPI#12.
The private [0.1.6 package](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.6)
is published. MainSequenceCorp/GoogleConnector#6 owns producer adoption.

Previously a vendor line required quantity and price. Dividing a printed 10.00 by
three invents an inexact source rate. Retain the same invoice and ordered line
identities and document authorization. In erp-mail-contracts 0.1.6, wire v1,
the vendor record may cite line_amount and amount_basis (net or gross), both
after discounts. A rate and a printed amount together require review rather
than choosing one. Keep an observed positive quantity if available. Require a
printed invoice total and explicit tax rate, including zero, for this intake.
Currency precision is strict for the printed amount. Net attracts tax once.
Gross includes tax, so round net at company currency precision and use the
remainder for tax. Retain any discount as evidence without applying it again.

    Earlier    PDF → cited quantity + rate → rounded net → tax → draft
    New        PDF → cited amount + basis → net and tax → total check → draft
    Exception  conflict, missing basis or purchase order → review without write

The same delegated authorization, company checks, duplicate identity, original
digest, guards and atomic save apply. Customer and order invoices retain their
price model. Posting still requires separate Finance authorization. A charge
notice confers no settlement rights. No directory relationship changes arise.
The invoice editor must preserve nullable price and quantity and display the
basis before enabling edits. Request a frontend map and form review before release.

Apply Finance 0010 before deploying the receiver. Existing rows need no backfill.
The separately published wheel can be installed before receiver rollout.
Wait for a compatible receiver before sending new fields. Older senders retain
their unit-price path. Stop amount submissions before rollback and retain the
new schema while amount-based lines exist. Test fractional rates, mixed lines,
tax basis, mismatches, order rejection, retry and byte-for-byte retrieval.
