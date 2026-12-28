# Finance concepts

Customer invoices and vendor bills contain a Base party, operating company,
company currency, dates, terms and up to 100 description/quantity/price/discount/
tax-percentage lines. Finance stores independent snapshots. Quantities are positive,
prices nonnegative, percentage values in [0,100]. Decimal strings allow 18 integer
and 12 fractional digits. Net and simple exclusive tax are rounded per line using
currency precision; rounded amounts are summed. Tax percentages are operator input,
not localized rate rules. A supplied due date cannot precede the document date.
Customer invoices require a due date. A vendor bill can retain its original
invoice and remain available for payment allocation with the due date unknown.

A supplier may specify how it expects to collect an invoice. For example,
“The amount will be charged automatically” records an automatic charge
instruction. Until Finance records and allocates an actual payment, the
invoice can still be unpaid. A partial payment, reversal or void retains
that history. A missing method means the source did not establish one.
Finance keeps versioned source and manual decisions independently of
the accounting entries.

Drafts can be edited. Posting requires positive value, active Base references,
unchanged currency precision and a date no later than today UTC. Posted terms and
entries are immutable. Draft cancellation retains history; voiding a posted unpaid
record adds opposite entries. No reopening or destructive business delete exists.

Payments record observed customer receipts or vendor payments and their external
reference. They do not initiate bank transfers. Posting balances bank against
receivable or payable. Invoices debit receivables and credit revenue and tax.
Bills credit payables and debit the selected cost accounts and reviewed tax.
Positive journal amounts are debits. Negative amounts are credits.

## Company books

The initial chart provides twelve generic roles. Each company can create groups
and posting accounts and change its mappings. An unassigned required mapping
blocks posting. A funding account can map to an asset or liability. An omitted
funding choice uses the default bank account. An explicitly cleared bank mapping
blocks that bank. The first accounting write fixes the company currency. The
inclusive lock date protects all entries, including automatic postings and
reversals. Historical entries retain the labels and signed amounts they used.

A vendor bill of 120 including 20 tax with a reviewed separate tax amount of 15
records a cost of 105, a tax debit of 15 and a payable credit of 120. Customer
invoices assign the full supplied tax. The application does not decide which
tax treatment is permitted. Future jurisdiction-specific connectors can propose
amounts and mappings for review. Country rules, national charts, statutory
exports and submissions belong to those connectors.

For a product purchase of 100 received at 92.50, the receipt debits inventory
92.50 and variance 7.50 and credits stock clearing 100. The bill debits clearing
100 and credits payables 100 before tax. Either event can arrive first. A full
return reverses the receipt, including variance. A zero-value movement retains
its two zero rows for stock traceability. Manual journals require nonzero lines.

## Settlement and reporting

Personal outlay credits the employee liability. A reimbursement debits that
liability and credits funding. A company-paid expense records cost against
funding directly. Reversal releases the matched bank evidence and reverses the
original entries. Reconciling an already posted payment or an existing card
repayment adds no duplicate cash entry.

Allocations require posted records with the same kind, party, company and currency.
Both expected versions guard remaining balances atomically with allocation/audit.
Amounts cannot exceed either remaining balance. Reversal retains allocation history
and restores balances; reverse active allocations before voiding either document.
Details show the latest 100 allocation events and all posting/reversal entries.

The trial balance separates opening, debit, credit and closing balances. An
opening entry on the first day contributes to opening. Income uses the selected
interval. The balance sheet uses cumulative balances through the cutoff and
includes cumulative net result once. Aging treats unapplied payments as credits,
retains a no-due-date bucket and applies only allocations active at the cutoff.
Integrity checks compare open items with control account balances and inspect
entries and reversal pairs. Direct control adjustments can therefore surface
a discrepancy even when the journal balances.

Optional Sales conversion copies one full confirmed order and registers a
Sales-owned downstream link in the same governed transaction. A unique source
reference prevents double invoicing even after voiding. The historical Sales link
remains, conservatively preventing order cancellation. Source identities, quantities,
prices and descriptions stay fixed; Finance controls tax/due date/reference/notes.
Sales supplies its own authorized version-fenced statements; Finance imports no
Sales table models. Both stores must resolve the same exact DataSource.

## Inventory valuation extension (locally verified)

Finance owns a service plan for explicit Inventory handoff. Completed external stock
movements join their version fence/marker with two balanced inventory/stock-clearing
postings and Finance audit in one same-source transaction. Finance post capability
and active company currency are required. Duplicate movements cannot post again.
Returns create opposite postings for their own UID atomically with Inventory return.
Internal transfers are excluded. Zero-cost movements retain two zero-value rows.
No foreign model writes or migration ownership moved to Inventory.

Read-only GET /api/finance/v1/inventory-valuations/ returns a paged list of inventory
legs; GET /api/finance/v1/inventory-valuations/{movement_uid}/ returns the balanced
pair. Both require Finance read. The write plan is a public Python owner contract,
not an endpoint accepting arbitrary client amounts. Companion Inventory detail
consumes the owner read through its optional adapter. No statutory GL is implied.

Purchasing can create one full received-order draft vendor bill through an authorized
Finance plan. Commercial source terms stay locked; dates/tax remain editable. Returns
require financial review and never imply automatic credits. Finance revision 0002
owns the nullable unique Purchasing source reference; existing manual/Sales flows remain.

## Multiple deliveries and one obligation

A supplier may send the same A-104 invoice to two people. Finance can confirm
both deliveries against one bill when the supplier, company, buyer, printed
reference, terms, segment and original agree. A new scan with different bytes
can require a reviewer. Linking records that decision while preserving the
bill's original and payment history. An item without a confirmed target remains
in review. Another person's mailbox details stay private.

## Statement-only accounts

An approved upload source can point to an existing company account or a new
bank or credit card account. Several sources can describe one booked movement.
Two equal purchases with separate statement ordinals can also be distinct.
Use the cited page, row and booking identity when deciding an overlap. A card
repayment reduces debt. A statement records evidence of movement. Posting an
invoice and settling it are independent Finance decisions.

## Partial activity in a transaction export

A CSV or JSON transaction list can show booked entries without giving the
period boundaries, opening balance or closing balance. An activity total
describes only the observed rows. For example, two EUR 30 card purchases
and a EUR 10 refund change the signed total by EUR -50. The balance due
remains unknown. A pending overlap should stay outside the posted total.

Check the logical CSV record or the original JSON array entry while reviewing
a source. Two equal purchases can be separate bookings. A second export of
either purchase can point to the existing movement. When no strong booking
identity settles the question, compare the cited entries before linking them
or recording a separate movement. Account access, connection status and
payment approvals stay unchanged.

## Reconciling a card repayment

A bank debit of EUR 50 and a credit-card repayment of EUR 50 can describe
the same transfer between two company accounts. Each account keeps its
own signed booking. An internal transfer adds no expense, payment, posting
or receipt. Both sides remain visible in Bank reconciliation.

Select a saved movement. The other leg must belong to a different approved
account in the same operating company, use the same currency, have the exact
opposite amount and fall within seven calendar days. Only a reviewed card
repayment qualifies. A refund or a fee cannot stand in for it. If two bank
debits have the same terms, compare their original records before choosing
one. Leave the suggestion open if the source is unclear.

Confirm with a reason after checking both accounts. While linked, neither
movement can be allocated to a bill or expense. Open either leg to undo a
mistaken pairing and give a reason. The history preserves both decisions.
The prior booking states return with fresh versions. Compare again before
confirming a different transfer.
