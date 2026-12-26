# Finance concepts

Customer invoices and vendor bills contain a Base party, operating company,
company currency, dates, terms and up to 100 description/quantity/price/discount/
tax-percentage lines. Finance stores independent snapshots. Quantities are positive,
prices nonnegative, percentage values in [0,100]. Decimal strings allow 18 integer
and 12 fractional digits. Net and simple exclusive tax are rounded per line using
currency precision; rounded amounts are summed. Tax percentages are operator input,
not localized rate rules. Due date cannot precede document date.

Drafts can be edited. Posting requires positive value, active Base references,
unchanged currency precision and a date no later than today UTC. Posted terms and
entries are immutable. Draft cancellation retains history; voiding a posted unpaid
record adds opposite entries. No reopening or destructive business delete exists.

Payments record observed customer receipts or vendor payments and their external
reference. They do not initiate bank transfers. Posting balances bank against
receivable/payable. Invoices balance receivable against income/tax payable; bills
balance expense/tax recoverable against payable. Fixed account roles establish a
bounded subledger, not a configurable general ledger or financial statements.

Allocations require posted records with the same kind, party, company and currency.
Both expected versions guard remaining balances atomically with allocation/audit.
Amounts cannot exceed either remaining balance. Reversal retains allocation history
and restores balances; reverse active allocations before voiding either document.
Details show the latest 100 allocation events and all posting/reversal entries.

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
