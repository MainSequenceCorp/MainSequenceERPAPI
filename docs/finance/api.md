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
| PUT / GET `invoices/{uid}/invoice-file/` | Attach a missing original to a vendor bill or download it through the bill. |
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

## Original vendor invoice file

Invoice rows return `invoice_file: null` while no original is attached. Once
attached, `invoice_file` contains `artifact_uid`, `filename`, `media_type` and
`sha256`. The descriptor holds no storage URL. The original supplier file is
separate from source-email provenance.

`PUT /api/finance/v1/invoices/{uid}/invoice-file/?expected_version={version}`
requires `finance.write` and the current version of a saved vendor bill.
Send an `application/json` body with the same file input below. A successful
attach returns HTTP 200 with the updated bill detail and increments its version.
Replaying the same bytes returns the current bill even if the original
`expected_version` is now stale. Different bytes return HTTP 409 with
`invoice_file_conflict` and preserve the original.

`GET /api/finance/v1/invoices/{uid}/invoice-file/` checks current bill access
(`finance.read`) and returns the original bytes as an attachment with their
validated media type. It returns 403 for denied bill access and 404 for a missing
bill or original. The ERP workload resolves Artifacts in the bill's Environment
and checks the recorded SHA-256 before returning data. The bill endpoint authorizes
the download, so Finance users use their existing bill access.

Hosted ERP uses the Environment's `erp-finance-invoice-files` Bucket. The ERP
workload needs contributor access to upload and visibility of its Artifacts to
retrieve them. Local ERP uses a directory partitioned by local scope, configurable
with `FINANCE_LOCAL_ARTIFACT_DIR`; it defaults to `.local/finance-invoice-files`.
Retries reuse staged bytes with the same bill identity and digest. If a transaction
fails before linking the Artifact, the staged file stays private and is eligible
for reuse on the identical retry.

### GoogleConnector #1 vendor-bill import contract

Use the existing authorized
`POST /api/erp/v1/integrations/google-workspace.finance.mail-import/mail-import/`
path with the enrolled actor, installation, active binding generation, and stable
`event_uid`. The version-1 command accepts optional `invoice_file` at the top
level for `stream: "inbox"` with `assertion.classification: "finance.vendor_bill"`.
It is defined by `erp_mail_contracts.commands.InvoiceFileUpload` in package
`erp-mail-contracts` 0.1.4. Omit the field if the import has no original to retain.
Do not put it in the extraction assertion or reviewer answers.

| Field | Value |
| --- | --- |
| `filename` | Original basename, 1–255 characters, without path separators or control characters. |
| `media_type` | `application/pdf`, `image/png`, or `image/jpeg`. |
| `content_base64` | Standard padded Base64 of the unchanged original bytes, up to 2,000,000 decoded bytes. |

Send the same selected file and stable event UID in preflight and execute, including
when resuming after review. Preflight (`execute: false`) validates the file and
returns `ready` for a new or matched bill that can receive it, without uploading
or linking anything. A terminal preflight result for an already-linked bill means
no execute call is needed. Finance calculates the SHA-256 and assigns the Artifact
UID. Apply the normal Gmail admission rules before reading the selected attachment,
and keep the original bytes out of model inputs and ordinary logs.

Execute with `execute: true` and the existing review fields. The existing
`automatically_classified`, `created_after_review`, or `already_exists` outcome
returns the same `invoice_uid` on a successful replay. Use the Finance bill detail
for the descriptor and Finance download access. On a timeout or HTTP 503, replay
the same authorized command and file. HTTP 409 with `invoice_file_conflict`
means the bill already holds different bytes. Surface it for review, preserving
the original. Distinguish a stale binding (also 409) by its error code. Invalid
file input returns 422 or 413. Leave document selection, Gmail retrieval, and sending
the bytes to [GoogleConnector #1](https://github.com/MainSequenceCorp/GoogleConnector/issues/1).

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

## Exact merchant aliases

Under `/api/finance/v1`, read `GET bank-movements/{movement_uid}/merchant-alias/`
or `identity.merchant_alias` on the settlement decision. A null result has no
reusable merchant. `GET merchant-aliases/?party_uid=…` shows relevant saved
observations and assignments. All three require Finance and Directory reads.

A direct person with `finance.configure` and `base.configure` can PUT the
movement alias with `alias_uid`, `expected_version`, `expected_movement_version`,
`expected_account_version`, `canonical_party_uid`, `expected_party_version`,
`request_uid` and `evidence_reference`. Use null for both party fields to
revoke. After a conflict or uncertain delivery, read the current projection
before retrying. Reuse an operation ID only with the identical request.

The original booking determines the complete merchant token or supported
E-COMM merchant field. An exact case-insensitive lookup requires the same
Environment, company, bank account, adapter, installation and source account.
The peer supplier-resolution operation returns the decision and version.
The reconciliation feed recomputes the fingerprint for open debits. Identity
alone cannot authorize settlement or verify the invoice issuer.

## Supplier document delivery receipts

The Finance readiness response advertises `finance.document-admission@v1` in
`contracts`. Existing mail-import wire 1 remains available. The new receipt
operations use the vendor assertion and upload from erp-mail-contracts 0.1.7.
They are specific to Finance. A receipt records one admitted delivery. Its
target is an invoice or employee expense. A review can have no target yet.

### Connector operations

POST to `/api/erp/v1/integrations/{key}/document-admission/` as the registered
connector for the enrolled person. Use `google-workspace.finance.mail-import`
for source `inbox`. Drive needs a distinct `google-workspace.finance.drive-import`
binding with capability `drive.erp-import` and source `drive`. Check access
to the original before each delivery.

For both bindings, POST actor_uid, installation_uid and binding_generation to
`/api/erp/v1/integrations/{key}/operating-companies/` before selecting a company.
Use `FinanceMailboxCompanyQuery` and `FinanceMailboxCompanies` from the same
package for either source. Each item in `items` has `uid` and `display_name`.
Use default_operating_company_uid only if present among those choices. Drive
requires its own enabled binding, current installation, generation, authorized
person with base.read and finance.write, and active Base and Finance modules.
Recheck choices before provider reads. Stop that request on denied, stale or
empty choices. There is no fallback to Inbox.

Include `contract`, actor_uid, installation_uid, binding_generation, request_uid,
source, event_uid, default_operating_company_uid, segment, original_sha256 and
assertion. The event UUID identifies one opaque source delivery including the
segment. Use a positive segment ordinal and the lowercase SHA-256 digest of the
unchanged file. Include invoice_file as filename, media_type and content_base64.
Use execute=false for preflight, then execute=true to save. Omission of the file
with execute=true records pending_original. Supply it with the same event and
digest and a fresh request to complete the delivery.

After a lost response POST the original contract, actor_uid, installation_uid,
binding_generation and request_uid to the sibling `document-receipts/` route.
It returns the current authorized receipt. A changed operation body under a used
request UUID conflicts. Keep a pending request on a timeout. Record item-level
denials privately at source. Neither a duplicate nor a denial changes connector
state. Use independent requests for subsequent items.

### Finance review

| Method and relative path | Result |
| --- | --- |
| GET `document-deliveries/?target_kind=invoice&target_uid={uuid}` | Current receipts for the bill. Use expense for an employee expense. |
| GET `document-deliveries/?review=true` | Open or deferred items. Optional operating_company_uid narrows the current Environment. |
| POST `document-deliveries/{receipt_uid}/decision/` | Versioned decision by a direct Finance writer. |
| GET `document-deliveries/operations/{request_uid}/` | The caller's recorded decision result. |

Lists contain contract, items, page_index and has_next. Start at page_index 0
with 25 items per page. Each receipt contains contract, receipt_uid, version,
source, status, operating_company_uid, operating_company_display_name, reference,
target_kind, target_uid, target_version, original_confirmed, original_sha256,
differences, candidates, actions and occurred_at. Unknown values and unassigned
target fields are null. Finance views omit the private digest by returning null.
A source confirmation describes the retained bytes. Check target_uid separately.
Typical outcomes are ready in preflight, pending_original, created, existing,
review, deferred, linked or separate. Version 1 is the first persisted result.

Send request_uid, expected_version, action and reason (1–500 characters).
For link send target_kind, target_uid and expected_target_version from the
chosen candidate. Each candidate has a display_name. For separate supply a
distinct_reference (1–160 characters) from the reviewed evidence. Defer leaves
the review open. Only use advertised actions. Compare terms and original
differences with the actual record. Linking a rescan leaves the existing
original intact. Linking a missing original can attach it with its invoice
version guard. Drive deliveries create drafts and cannot inherit an Inbox
posting policy. No admission or decision records a payment.

## Reviewed bank and card statements

Look for `finance.statement-intake@v1` in Finance readiness `contracts`.
Use the registered `banking.finance.bank-reconciliation` connector with a
verified requester. The source operates without a live grant. The existing
live resolve and commit operations still require one.

An authorized Banking configurator with finance.configure can POST to
`/api/erp/v1/integrations/banking.finance.bank-reconciliation/bank-account-options/`.
Send actor_uid, installation_uid, binding_generation, operating_company_uid
and a nullable source_account_uid. The response includes currency_code,
linked_account_uid and items with uid and a masked display_name. The list
includes the first 100 labels for the selected company and currency. Preserve
the original upload source.uid. Pass it as source_account_uid to include its
linked account even beyond that limit. Check the expected company, currency,
linked account, person and private file authorization before access. A null
link does not establish a mapping. A source from another company is denied.

| Method and relative path | Purpose |
| --- | --- |
| POST `intake/statements/accounts/` | A Finance configurator approves one masked bank or credit_card upload source. |
| POST `intake/statements/` | A Finance writer submits one confirmed booked row. |
| GET `intake/statements/?bank_account_uid={uuid}` | Read permitted provenance, optionally filtered by movement_uid or review=true. Same page envelope as delivery history. |
| POST `intake/statements/{receipt_uid}/decision/` | A direct writer chooses link or separate after reviewing an overlap. |
| GET `intake/operations/{request_uid}/` | Read back a personal decision. Connectors add binding=banking.finance.bank-reconciliation for their own submissions. |

Both connector requests carry contract, actor_uid, installation_uid,
binding_generation and request_uid. Register account_kind and source with
uid, company_uid, adapter_key=user_upload, masked_label (up to four digits),
currency_code and a keyed account_fingerprint. Optionally select the existing
bank_account_uid. Use an independent upload source UUID. The mapping result
contains contract, account_kind, mapping_uid, bank_account_uid and version.

For a confirmed row include origin=user_upload, source_account_uid,
bank_account_uid, operating_company_uid, expected_mapping_version, batch_uid,
evidence_uid, statement_sha256, page, row_locator, entry_kind, transaction and
confirmed=true. Row numbers are one-based across the complete file. Keep the
restricted original with Banking. Include a booking_digest only for a strong
bank identifier comparable to the registered provider transaction digest.
The transaction carries booking_status=booked, booking_date, signed_amount as
a decimal string and currency_code. A purchase or debit is negative. Refund,
repayment and credit are positive. Reversals carry correction=reversal.
Verify all pages and balances in Banking before submission. For a card,
-100 opening plus -30, -30, +10 and +40 closes at -110 (EUR 110 owing).

Results include contract, origin, receipt_uid, version, bank_account_uid,
account_kind, outcome, movement_uid, movement_version, entry_kind, booking_date,
signed_amount, currency_code, page, row_locator, evidence_uid, reason, actions
and candidates. Only the original submitting actor can see evidence_uid.
Outcome recorded or linked identifies the movement. A review has null movement
fields. A reviewer supplies request_uid, expected_version, action and reason.
Link requires movement_uid and expected_movement_version from a candidate.
Each candidate has movement_uid, version, display_name, origin, booking_date,
signed_amount, currency_code and nullable page and row_locator. A strong
booking digest repeated on two ordinals of the same original contradicts
row identity and yields HTTP 409 `correction_review` on that row.
Separate creates a distinct movement. The result has outcome linked or
separate and the new receipt version. The original operation stays replayable.

HTTP 404 with `operation_not_found` means the request was not found for this
actor and scope. Check the original binding before resending an unchanged
request. Never infer a successful write after a timeout. An HTTP 409 requires
review of the conflict. Continue unrelated rows. Neither uploading nor linking
a movement authorizes an automatic payment or replaces an allocation.

## Partial CSV and JSON exports

Check GET `/api/finance/v1/ready/` for both
`finance.statement-intake@v1` and `finance.export-intake@v1`. Reuse the
approved upload source and account from statement intake. Account approval
keeps the original statement contract. The Banking connector can send one
reviewed, confirmed booking per POST to `/api/finance/v1/intake/exports/`.
Use the reviewed statement fields above with the following changes.

| Field | CSV | JSON |
| --- | --- | --- |
| contract | `finance.export-intake@v1` | `finance.export-intake@v1` |
| source_format | `csv` | `json` |
| coverage | `partial` | `partial` |
| row_locator | Original one-based entry ordinal | Original one-based entry ordinal |
| csv_record | Positive logical record including any header | Omit or null |
| json_pointer | Omit or null | Absolute RFC 6901 path to the array entry |

Keep the original file digest in statement_sha256. Preserve row_locator
before filtering, sorting or exclusions. Record numbers count quoted
multiline CSV entries once. JSON examples include `/0`, `/transactions/3`
and `/accounts/0/bank~1card/2`. Escape tilde as `~0` and slash as `~1`.
The last token must be zero or a positive decimal index without a leading
zero. Paths are limited to 512 characters. Omit page and account balances.
The API refuses a missing or contradictory citation with HTTP 422
`invalid_evidence`. Reinterpreting a previously recorded source position
under a different ordinal results in HTTP 409 `correction_review`.

GET the export collection with bank_account_uid and optional movement_uid,
review=true or page_index. Each page contains contract, items, page_index
and has_next. A maximum of 25 receipts is returned. Each receipt uses the
export contract, source_format, coverage, nullable csv_record and nullable
json_pointer in place of page. Only the submitter receives the private
evidence_uid and the original JSON Pointer. Candidates may have a null page.
Use display_name for the source cue and only offer returned actions.

Resolve a review with POST `/api/finance/v1/intake/exports/{receipt_uid}/decision/`
using the same direct reviewer payload and versions as a statement decision.
A successful decision returns the updated export receipt. Reload history
afterwards. The shared operation lookup returns the exact original
response for its requester, including a review that may since have been
resolved. A connector supplies the approved binding on that lookup.
A timeout or a missing operation is never evidence of a movement or payment.

## Internal card repayments

Discover `finance.card-repayment@v1` in Finance readiness. The routes below
use `/api/finance/v1/`. An active Finance reader acting personally can open
a saved movement or recover a decision. A direct writer with the same read
access can confirm or undo. No vendor, customer, payment or invoice is
required.

| Method and route | Input | Result |
| --- | --- | --- |
| GET `bank-movements/{movement_uid}/card-repayment/` | Optional zero-based page_index | Movement, up to 25 candidates and active transfer |
| POST `card-repayments/` | request_uid, debit_uid, repayment_uid, expected_debit_version, expected_repayment_version, reason | Confirmed transfer |
| POST `card-repayments/{transfer_uid}/undo/` | request_uid, expected_version, expected_debit_version, expected_repayment_version, reason | Undone transfer |
| GET `card-repayments/operations/{request_uid}/` | Original request UUID | Exact operation result for this person |
| POST `bank-movements/{movement_uid}/reconciliation/transfer-status/` | Banking scope object under scope | Read-only exclusion for that source only |

A movement projection has movement_uid, version, bank_account_uid,
display_name, account_kind, entry_kind, booking_date, signed_amount,
currency_code, state and source_label. Role fields can be null on unrelated
records. Display the approved masked account and safe booking sequence.
The view contains contract, movement, candidates, page_index, has_next,
actions, reason and transfer. An absent transfer is null. An ineligible leg
or missing counterpart returns ineligible or no_candidates. Use only the
actions returned. A suggestion never selects an account on the user's behalf.

A confirmation requires both selected versions, a fresh request UUID and
a reason of 1–500 characters. The result contains contract, transfer_uid,
version, status, debit, repayment and reason. Confirmed is version 1 with
status `confirmed`. Undo is version 2 with status `undone`. Each action
advances both movement versions. A timeout requires an operation lookup
or a byte-for-byte equivalent retry. Missing operations return HTTP 404
`operation_not_found`. Stale or competing decisions return 409. Invalid
terms return 422 and denied access returns 403. Reload both movements after
an action or conflict. Recovery can show a confirmation since undone.

The authenticated Banking peer supplies its existing BankChargeScope
including the current installation, mapping source and grant generation.
An enrolled registration worker may read this projection. The response
contains contract, movement_uid, movement_version, state, excluded and
reason. Reasons are `internal_transfer`, `repayment` or null. No information
about another account is included. Protected supplier and payment attempts
return HTTP 409 `transfer_excluded`. Consult status again after recovery
of an earlier registration. Never advance an old review version silently.
The existing bound operation recovery endpoint requires a signed-in
requester. A scheduled worker cannot use it to inspect a lost response.
