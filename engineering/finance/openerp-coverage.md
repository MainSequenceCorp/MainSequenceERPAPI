# Finance functionality review

Reviewed on 17 November 2026, before the API ADR: `mart-e/openerp`, commit
`b8c8006f649f9f33f271a9dfc1434bb8ffae8798`, Odoo 14.0.

Sources:
- [Invoice/journal entries](https://github.com/mart-e/openerp/blob/b8c8006f649f9f33f271a9dfc1434bb8ffae8798/addons/account/models/account_move.py): move types, customer/vendor/company/currency, invoice lines, due amounts/payment states, `_check_balanced`, `_post`, `_reverse_moves`, partial reconciliation entry points.
- [Payments](https://github.com/mart-e/openerp/blob/b8c8006f649f9f33f271a9dfc1434bb8ffae8798/addons/account/models/account_payment.py): inbound/outbound customer/vendor classification, payment-to-journal relationship, liquidity/counterpart entries, posting/cancellation.
- [Sales invoice preparation](https://github.com/mart-e/openerp/blob/b8c8006f649f9f33f271a9dfc1434bb8ffae8798/addons/sale/models/sale.py): `_prepare_invoice`, `_create_invoices`, company/customer/currency inheritance and invoice lines.

| Reviewed behavior | Local Finance through 0013 |
| --- | --- |
| Customer invoice / vendor bill | Independently entered draft documents with Base party/company/currency and lines. Customer invoices require a due date. Vendor bills accept a blank due date. |
| Amounts, discounts, tax | Decimal strings; rounded net and simple operator-entered tax percentage per line; sum gross total. No localization/rate advice, fiscal positions or compound/included taxes. |
| Posting and balance | Finance 0013 links operational records to the company chart and one journal. Integrity checks compare control balances with open invoices and payments. See [ADR 0014](adr/0014-general-accounting.md). |
| Payments and reconciliation | Record observed inbound customer receipts/outbound vendor payments, post balanced entries, allocate partially to matching posted invoices/bills, and reverse allocations with version fences. This records payment; it does not transfer money. |
| Reversal | Reverse allocations before voiding documents. Preserve the original and a linked opposite journal. The inclusive company lock applies. Full credit-note and refund workflows are deferred. |
| Order to invoice | Optional Sales integration creates one full invoice from confirmed terms, snapshots source identifiers, and atomically registers the Sales-owned downstream link through its owner command plan. Independent Finance requires only Base. |
| Numbering | Unique manually entered business references; no legal/gapless numbering claim. |
| Currency | Company currency only; reject cross-currency postings until FX accounting is designed. |
| Journals, chart and reporting | Manual and opening entries, company accounts, ledger, trial balance, balance sheet, income, aging and integrity reports. Statutory treatment and filing belong to future specific connectors. |
| Partial/delivery invoicing, deposits, grouped invoices, refund order quantities | Later Finance/Sales integrations; first release issues at most one full source invoice per order. |

All selected behaviors in this bounded release are implemented and locally verified;
see [executed evidence](verification.md). Deferred rows remain outside this release.
Source inspection is not an executed Odoo parity test; the ADR explains adaptations.

Existing-table discovery in the verified local runtime found Sales/CRM records
and portfolio-market ledgers, but no customer invoice/payment-allocation owner.
Those portfolio tables have a different domain and are not reused as Finance.
