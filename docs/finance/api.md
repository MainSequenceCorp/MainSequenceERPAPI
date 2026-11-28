# Finance HTTP API

Prefix `/api/finance/v1`. Existing verified requester/caller identity is authoritative.
Existing Teams in `FINANCE_READER_TEAM_UIDS`, `FINANCE_WRITER_TEAM_UIDS`,
`FINANCE_POSTER_TEAM_UIDS`, `FINANCE_ADMIN_TEAM_UIDS` grant respectively read,
read/write, read/write/post, or all Finance capabilities. Base reads additionally
require Base access. Sales conversion requires Sales configure/read access.

| Route | Behavior |
| --- | --- |
| GET `ready/` | Exact source/revision, capabilities, Base readiness, optional Sales flag. |
| GET `invoices/`, `payments/` | Normalized paginated search/status collections; discovery at `discovery/`. |
| POST `invoices/`, `payments/` | Strict independent draft creation with client `request_uid`, response 201. |
| GET / PUT `{resource}/{uid}/` | Detail or full draft replacement with `expected_version`. |
| POST `{resource}/{uid}/post/` | Positive `expected_version`; requires finance.post. |
| POST `{resource}/{uid}/void/` | Expected version and nonempty `reason`; requires finance.post. |
| POST `invoices/from-sales/` | Request UUID, order UID/version, invoice reference/dates and simple tax percentage. |
| GET `sales-orders/{uid}/` | Authorized optional Sales source read. |
| GET `references/{resource}/` | Parties, companies, currencies or optional confirmed orders. |
| POST `allocations/` | Request UUID, invoice/payment UUIDs, both expected versions, positive exact amount; response 201. |
| POST `allocations/{uid}/reverse/` | Both expected versions; reverses an active allocation. |
| GET `audit/` | Resource and record UID; latest 100 events, requires finance.configure. |

Draft common fields: name, kind (customer/vendor), party_uid,
operating_company_uid, currency_uid, document_date, notes. Invoice fields:
due_date and lines(description, quantity, unit_price, discount, tax_rate).
Payment fields: amount and external_reference. Decimal quantities/amounts are
strings, not JSON numbers. Unknown fields and caller-supplied state/amount totals
are rejected. OpenAPI is the exact command schema source.

Details include version, snapshots, total/allocated/remaining, payment_status,
allocation events and signed posting entries. Debit is positive; credit negative.
Domain errors use an error code/message envelope; input validation uses FastAPI's
422 detail list. 403 denies access; 404 is missing; 409 denotes stale state,
duplicate request/source/reference or insufficient balance; 422 invalid business
input; 503 unavailable dependency/runtime. No automatic mutation replay is allowed.
Reconcile uncertainty by reading the original creation UUID or latest allocation
state and both document versions before deciding whether to retry.

Allocation history is paginated through `GET /invoices/{uid}/allocations/` and
`GET /payments/{uid}/allocations/` using `page_index` and `page_size` (default 25,
maximum 100). Results use `items` and `pageInfo`, with stable created-time/UID order,
both document references, and retained active/reversed history. Detail embeds the
first page as `allocations` and `allocations_page_info`; older active allocations
remain reachable and reversible. Voided records retain original amounts and show
zero remaining balance with payment status `void`.

Projects billing uses public `Service.plan_from_sales`, which returns the invoice UID
and complete owner-authored guarded statements. It retains Finance validation/audit
and the Sales owner link plan; same-source callers commit the entire plan with their
own guard. Existing `from_sales` executes that plan and returns the saved invoice.
No schema or HTTP behavior changes. A failed caller guard rolls all owners back.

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

Purchasing handoff uses Finance-owned plan_from_purchase (no arbitrary HTTP snapshot route).
Invoice.source_purchase_order_uid is distinct from source_order_uid; draft commercial
source locks also cover vendor bills. The API returns that field on invoice details.

## Banking vendor charges

The Banking connector owns matching, merchant aliases and the pending review
queue. Finance records booked debits and validates the reviewed accounting
decision. A vendor is an active Business Directory Party acting as a supplier.
Banking uses the same BankMovement, vendor Invoice, Payment and Allocation
records as Finance. The existing customer-receipt intake stays available.

The approved Banking installation uses the
`banking.finance.bank-reconciliation` binding. For the new commands, `scope`
contains `binding`, `installation_uid`, `connection_uid`, `source_account_uid`,
`binding_generation` and `grant_generation`. Send UUIDs for IDs, positive integer
versions, ISO dates and decimal strings for amounts. Use the current installation
and grant. The existing account-link response supplies the mapping `version`.

| Route | Request and result |
| --- | --- |
| GET `intake/?binding=banking.finance.bank-reconciliation&source_account_uid={uid}` | For a verified requester and an admitted mapped source, returns `bank_charge_contract: "erp.finance.bank-charges@v1"`, `bank_account_uid` and `mapping_version`. Unscoped discovery retains its legacy projection. |
| POST `bank-movements/register/` | Accepts `request_uid`, `binding`, `expected_mapping_version`, normalized `evidence` and optional `duplicate_resolution`. Returns `outcome`, `movement_uid`, `movement_version` and `bank_account_uid`. Registration writes the booked debit and its source together. |
| POST `bank-movements/{uid}/reconciliation/candidates/` | Accepts `scope`, `expected_movement_version`, optional `party_uid`, `merchant_query`, `cursor` and `limit`. Returns the movement and linked payment IDs and version, candidate parties, posted vendor bills with balances, compatible vendor payments with allocations, and `next_cursor`. |
| POST `bank-movements/{uid}/reconciliation/vendor-payment/` | Accepts `request_uid`, `scope`, `expected_movement_version`, `party_uid`, `payment_choice` and `allocations`. Returns movement and payment UIDs and versions, new `allocation_uids` and `unallocated_amount`. |
| GET `intake/operations/{request_uid}/?binding=banking.finance.bank-reconciliation` | Recovers the previous operation for the verified requester in the same Environment and installation. Unscoped requests continue to recover legacy operations. |
| PUT `intake/reconciliation-enrollment/` | The verified owner sends `{scope, mode}`. Modes are `disabled`, `register` and `automatic`. The owner must be able to write Finance, with posting access for automatic settlement. |

Registration uses the existing Evidence shape. The digest is the SHA-256 of
the canonical, normalized Transaction JSON. Supply one stable provider booking
identity or the existing statement hash and row locator. Distinct evidence for an
already registered identity returns `409 correction_review` with the current
movement UID and version. A probable duplicate returns `409 duplicate_candidate`
with candidate UIDs and versions. A verified reviewer may choose
`{mode: "link_existing", movement_uid, expected_movement_version}` or
`{mode: "register_distinct", reason}`. Identical evidence returns the canonical
movement. Registration creates no payment or allocation.

Use a merchant query to find active Base parties, then request bills and payments
for the chosen party. Finance derives company and currency from the movement.
Bills include `reference`, `supplier_reference`, dates, versions and remaining
amounts. The original supplier reference is used where recorded. Otherwise the
vendor bill's reference is returned. The movement's linked payment and active
allocations remain visible after full allocation. The opaque cursor is bound to
the caller, source, movement version and filters. Its default limit is 25 and
its maximum is 50.

For settlement, send `payment_choice: {mode: "create"}` or
`{mode: "use_existing", payment_uid, expected_payment_version}`. Each allocation
specifies `invoice_uid`, `expected_version` and positive `amount`. An empty
allocation list can link an already allocated payment. Finance derives the total
from the booked debit, validates current versions and remaining balances, and
commits posting or reuse, allocations and movement linkage together.

Discovery and candidates require Finance read. Registration requires Finance
read and write. Settlement requires Finance post. A background worker must be the
approved Banking workload and resolve the owner of an explicitly enrolled active
source grant. Bank-read scheduling alone permits no charge write. Automatic
settlement is limited to a new payment against one eligible bill with an exact
trusted bank reference and matching full balances. Duplicate decisions and all
other settlement choices require a verified person. Grant rotation or close
invalidates scheduled authority. A worker can replay its identical command
while enrolled. Requester-bound recovery uses the operation endpoint.

Retry a lost response with the same request UID and canonical payload. A changed
payload returns `409 request_conflict`. A stale movement or balance returns
`409 stale_review` and includes the current movement UID and version when
authorized. Refresh candidates and use a new operation UID for a revised decision.
