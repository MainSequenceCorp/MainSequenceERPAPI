# Finance HTTP API

Prefix `/api/finance/v1`. Existing verified requester/caller identity is authoritative.
Existing Teams in `FINANCE_READER_TEAM_UIDS`, `FINANCE_WRITER_TEAM_UIDS`,
`FINANCE_POSTER_TEAM_UIDS`, `FINANCE_ADMIN_TEAM_UIDS` grant respectively read,
read/write, read/write/post, or all Finance capabilities. Base reads additionally
require Base access. Sales conversion requires Sales configure/read access.

## General accounting

The ready response advertises `finance.accounting@v1` in `contracts` and an
opaque `accounting_session` for isolating browser recovery state. Use the same
ERP session for every request. Never pass an actor in the command. Read access
requires `finance.read`. Preview and commands additionally require an admitted
direct approver and the permission indicated below.

Append these paths to `/api/finance/v1/accounting/`. Company, record, entry,
operation and token identifiers are UUIDs.

| Method and path | Request and result |
|---|---|
| GET `companies/` | Active authorized operating companies, labels, currency and server dates. |
| GET `{company}/configuration/` | Chart including archived accounts, settings version, role mappings, funding options and inclusive lock date. Version zero denotes an unsaved starter chart. |
| GET `{company}/sources/{kind}/{uid}/` | `invoice`, `payment`, `expense` or `movement`. Draft rows, readiness, blockers and links to committed journals. |
| GET `{company}/journals/` | Newest first. Pass the returned `next` offset as `cursor` for subsequent 25-entry pages. |
| GET `{company}/journals/{entry}/` | Historical lines and labels, operation, source, full reversal and original links when available. |
| POST `{company}/preview/` | A source, opening, manual or reversal intent. Requires `finance.post`. Returns ordered lines, token and expiry. Stores a review proof for 15 minutes of validity. |
| POST `{company}/commands/` | One operation UUID and a typed command. Returns a receipt and the entry link for a post. |
| GET `{company}/receipts/{operation}/` | Committed result for that actor and company or `pending` when no result is confirmed. |
| POST `{company}/reports/` | Read-only period query. Returns rows, whole-report totals, labels, warnings, snapshot, generation time and next cursor. |

Use calendar dates and decimal strings at company precision. For example, preview
an already saved invoice with its current version.

```json
{"kind":"source","source":{"kind":"invoice","uid":"82570f79-e756-4359-935d-e949602824cd"},"version":3}
```

Confirm by sending a new operation UUID and the actual token from the preview.

```json
{"operation":"b94f5eff-195f-4792-91c8-20aea87b9bd7","command":{"kind":"post","token":"71c49889-c6fd-4622-95a5-bdac6f68bc71"}}
```

- `finance.configure` permits `account` with values and optional previous UID/version,
  `archive` or `restore` with UID/version, and `settings` with the current version,
  complete `defaults` and `funding` maps and nullable `lockedThrough`. Group parents
  must be active in the same company and category. Type and posting use are fixed.
- `finance.write` permits `assign` with source and version, nullable funding UID and
  ordered rows containing line UID, account UID and optional tax account and
  assigned amount. Saving changes the draft version. Changing material terms
  invalidates the dependent choices.
- `finance.post` permits `post` with the reviewed token. For a manual or opening
  preview send `kind`, `description`, `date` and 2–100 lines containing account
  UUID, description and signed amount. A `reverse` preview needs the original
  entry UUID, date and reason. A source transaction is reversed by its owner.

Preview and commit check scope, versions, balance, date and account eligibility.
The same committed operation and payload returns the same receipt. Reusing the
identity with different content or submitting an expired or stale preview fails.
Resolve 403 through access control, 409 by reloading and 422 by correcting the
inputs. After a lost reply check the receipt. Pending conveys uncertainty.
Avoid issuing another operation until the outcome has been established.

Report kinds are `ledger`, `trial`, `balance`, `income`, `receivables`, `payables`
and `exceptions`. Supply `through` and optionally `from`. A ledger accepts an
`account` UUID. Statements accept a `comparison` period. Repeat the query with
the returned `snapshot` and `cursor` taken from `next` for the next 50 rows.
Restart the report after a snapshot conflict. The implementation scans the
company's journal on each request. Large-book throughput is unmeasured.

## Document operations

| Route | Behavior |
| --- | --- |
| GET `ready/` | Exact source/revision, capabilities, Base readiness, optional Sales flag. |
| GET `invoices/`, `payments/` | Normalized paginated search/status collections; discovery at `discovery/`. |
| GET `employee-expenses/` | Paginated employee expense drafts. See `discovery/` for the list contract. |
| GET `employee-expenses/{uid}/` | Expense detail with attributed company, optional Person and Employee, and original invoice metadata. |
| GET `employee-expenses/{uid}/documents/{document_uid}/` | Authorized download of the original expense invoice. |
| PUT `employee-expenses/{uid}/person/` | Versioned correction of the expense's Person link. |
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

## Vendor bills without a due date

Finance stores a missing vendor bill due date as `null`. Gmail Inbox can create
the draft and retain the original invoice when the buyer, supplier, currency,
reference, invoice date and line terms are resolved. It reports remaining
issues, such as missing line prices, for review. A supplied due date must be on
or after the document date. Customer invoice creation continues to require a
due date.

A versioned draft update can set a vendor bill due date or clear it with
`due_date: null`. Leaving the field out of the update preserves the saved date.
Replaying the original import preserves the saved date and file. An
automatic-charge notice creates no payment. A posted vendor bill can be settled
through Banking using a verified transaction even when the due date is blank.

## Vendor bill collection instructions

The [private 0.1.7 wheel](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.7)
is available. The Finance receiver is a local candidate. Wire version stays
`"1"`. Use the 0.1.6 request until the running receiver passes the
[capability check](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24#issuecomment-7731685750).
Omission and null mean unknown. Older bills remain readable.

A signed-in Finance reader can use `GET /api/finance/v1/invoices/` and
`GET /api/finance/v1/invoices/{uid}/`. Both return `collection_method`,
`collection_method_source` (mail, original, manual or null) and the separate
`collection_method_version` (zero before any decision). Detail includes
`collection_method_evidence` with the available hash of the source file,
citation digest and import event UID. No raw quote is exposed. Verify
`payment_status`, `remaining`, allocations and postings independently.
A voided record retains the historical term.

For example, the following properties appear on a paged list item and
on detail for a cited automatic charge.

```json
{
  "collection_method": "automatic_charge",
  "collection_method_source": "mail",
  "collection_method_version": 1
}
```

Detail adds `collection_method_evidence`, either null or an object whose
`original_sha256`, `citation_digest` and `event_uid` are each nullable.
A legacy draft replacement can omit every collection field without clearing
the term. The ordinary invoice editor rejects attempts to write that field,
including explicit null. When a bill changes company, supplier or kind,
Finance hides the old term. A replaced or removed original also invalidates
the displayed term tied to it. Finance retains the decision for audit.

### New mail deliveries

For an incoming `finance.vendor_bill` assertion only, add the method to
`record` and a citation to `evidence` alongside the existing fields.

```json
{
  "record": {"collection_method": "automatic_charge"},
  "evidence": [{
    "part": "pdf-1-page-1",
    "path": "/record/collection_method",
    "quote": "The amount will be charged automatically."
  }]
}
```

The example shows the added fields only. Other observations still need
their own citations. The receiver permits `automatic_charge`, `direct_debit`,
`bank_transfer`, `card` or `cash`. Require an explicit instruction. Omit
ambiguous, optional, negated or missing terms. A due date, card logo, IBAN
or paid receipt alone cannot establish one. Unknown values, missing citations
and mismatched quotes fail validation. When an original is supplied, Finance
checks the citation against its PDF text and leaves the method unknown for
unreadable or conflicting evidence. Scans without text require manual review.
The first accepted method shares the import transaction. Replays never set,
clear or overwrite it.

### Correcting or reviewing an existing bill

A directly signed-in person with Finance read and write may
`PUT /api/finance/v1/invoices/{uid}/collection-method/`. Read the bill
first. Set `expected_invoice_version` from its `version` and
`expected_version` from `collection_method_version`.

```json
{
  "action": "backfill",
  "operating_company_uid": "00000000-0000-4000-8000-000000000001",
  "request_uid": "00000000-0000-4000-8000-000000000002",
  "expected_invoice_version": 2,
  "expected_version": 0,
  "execute": false
}
```

Use the selected bill's actual operating company and a fresh operation UUID.
Backfill inspects only the unchanged, digest-verified original of one
imported vendor bill. It accepts no caller-supplied method. The response
returns `ready` and `proposed_method` for one unambiguous supported term,
`unknown` if no supported term is visible, or `preserved` when a decision
already exists. A manual correction uses `action` of `correct` and requires
`collection_method` with the enum value or explicit null to clear it.

After review, send the same command with `execute` true. A successful
write returns `recorded`. Retry that exact command after an uncertain
response and re-read the detail. A replay returns current metadata and
preserves later corrections. Denial returns 403. A void, version or scope
mismatch, different original or reused request with changed content returns
409. Refresh before making a new decision. An invalid command returns 422.
No accounting version, receipt, posting, payment or allocation changes.

## Employee expense intake

The Gmail Finance Inbox workflow sends an original invoice and its authorized
default operating company. Finance uses the regular vendor-bill workflow when
the printed buyer uniquely matches an active operating company. Otherwise it
can create a draft employee expense under the enrollment company. The draft
preserves the printed buyer, the supplier's name and reference, and any
available invoice date, currency and total. An unresolved identity leaves the
Person link pending. Posting and reimbursement are separate Finance actions.

The intake operation confirms the retained original with an expense UID and a
document UID, filename, media type and SHA-256. A repeated event reuses the saved
draft and original. A forwarded copy can reuse the same draft when the
operating company, original bytes, supplier name and reference agree. Finance
compares the stored original bytes when confirming and validates the digest on
every download.

Collection, detail and original download require `finance.read`. A detail
includes `person_link_status` (`linked` or `pending`) and an `original_document`
descriptor with `uid`, `filename`, `media_type`, `sha256` and `original`.
Use `GET references/people/` to look up active People with Base read access.
Use `PUT employee-expenses/{uid}/person/` with `person_uid` and
`expected_version` to link a verified Person. Correction requires
`finance.write` and `base.read`. When permitted by People policy, Finance
also links existing active employment in the expense company. The correction
records a Finance audit and preserves the printed buyer and original document.

## Invoice supporting documents

The invoice-scoped supporting-document API requires `finance.read` for listing
and downloads. Add, replace and remove also require `finance.write`.

- `GET /api/finance/v1/invoices/{uid}/documents/` returns `items` and
  `invoice_version`. Each active item has `uid`, `filename`, `media_type`,
  `sha256` and an `original` flag. An original already attached through the
  vendor-bill import appears in this list.
- `POST /api/finance/v1/invoices/{uid}/documents/` adds one file.
- `GET /api/finance/v1/invoices/{uid}/documents/{document_uid}/` downloads one
  active file using the invoice's access checks.
- `PUT /api/finance/v1/invoices/{uid}/documents/{document_uid}/` replaces
  one active file while keeping its document UID.
- `DELETE /api/finance/v1/invoices/{uid}/documents/{document_uid}/` removes
  the file from the active list.

Each write requires `expected_version` (the invoice version) and a caller
generated `request_uid` in the query string. Add and replace accept the JSON
file input described below. An identical request replay by the same actor
returns the current invoice. Changes advance its version and keep the financial
terms intact. Finance records the affected document, action, actor and time.
Replaced and removed files remain in history under the existing Artifact
retention rules. The active download returns 404 for a removed document.

### Original vendor invoice compatibility

The existing `invoice_file` field retains the original attachment received at
intake. Its descriptor contains `artifact_uid`, `filename`, `media_type` and
`sha256`. Use the supporting-document API to read the current files.

`PUT /api/finance/v1/invoices/{uid}/invoice-file/?expected_version={version}`
requires `finance.write` and the current version of a saved vendor bill.
Send an `application/json` body with the same file input below. A successful
attach returns HTTP 200 with the updated bill detail and increments its version.
Replaying the same bytes returns the current bill even if the original
`expected_version` is now stale. Different bytes return HTTP 409 with
`invoice_file_conflict` and preserve the original.

`GET /api/finance/v1/invoices/{uid}/invoice-file/` checks current bill access
(`finance.read`) and returns the active revision of the original as an attachment with its
validated media type. It returns 403 for denied bill access and 404 for a missing
bill or original. The ERP workload resolves Artifacts in the bill's Environment
and checks the recorded SHA-256 before returning data. The bill endpoint authorizes
the download, so Finance users use their existing bill access.

GoogleConnector import retries reuse the original intake descriptor for
idempotency. A retry leaves Finance replacements and removals in place.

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

## Banking transaction registration and reconciliation

The Banking connector registers booked credits and debits. Registration stores
the signed movement and its source without assigning a party or creating a
payment. Banking supplies merchant observations and owns scheduled
processing. Directory owns exact merchant aliases. Finance owns saved debit
proposals, payments and allocations. Finance users
review saved credits for customer receipts and saved debits for vendor bills
under Saved movements.

The approved Banking installation uses the
`banking.finance.bank-reconciliation` binding. For the new commands, `scope`
contains `binding`, `installation_uid`, `connection_uid`, `source_account_uid`,
`binding_generation` and `grant_generation`. Send UUIDs for IDs, positive integer
versions, ISO dates and decimal strings for amounts. Use the current installation
and grant. The existing account-link response supplies the mapping `version`.

| Route | Request and result |
| --- | --- |
| GET `intake/?binding=banking.finance.bank-reconciliation&source_account_uid={uid}` | For a verified requester and an admitted mapped source, returns `bank_charge_contract: "erp.finance.bank-charges@v1"`, `bank_account_uid` and `mapping_version`. Unscoped discovery retains its legacy projection. |
| POST `bank-movements/register/` | Accepts `request_uid`, `binding`, `expected_mapping_version`, normalized `evidence` and optional `duplicate_resolution`. Returns `outcome`, `movement_uid`, `movement_version` and `bank_account_uid`. Registration writes the booked credit or debit and its source together. |
| POST `bank-movements/{uid}/reconciliation/candidates/` | Accepts `scope`, `expected_movement_version`, optional `party_uid`, `merchant_query`, `cursor` and `limit`. Returns the movement and linked payment IDs and version, candidate parties, posted vendor bills with balances, compatible vendor payments with allocations, and `next_cursor`. |
| POST `bank-movements/{uid}/reconciliation/vendor-payment/` | Accepts `request_uid`, `scope`, `expected_movement_version`, `party_uid`, `payment_choice`, `allocations` and optional `automatic`. Returns movement and payment UIDs and versions, new `allocation_uids` and `unallocated_amount`. |
| POST `bank-movements/{uid}/reconciliation/vendor-directory/` | Accepts `scope`, `expected_movement_version` and `action`. Use `get` with `party_uid`, `search` with `name` and optional `page_index` and `page_size`, or `create` with `name` and `request_uid`. Search returns active organizations. Creation requires Finance write and Business Directory write. Reusing the request UID and name recovers the original Party. |
| POST `bank-movements/{uid}/reconciliation/vendor-assignment/` | Accepts `scope`, `expected_movement_version` and optional `party_uid`. Returns `movement_uid`, `movement_version`, `party_uid` and `payment_uid`. Finance write permits assigning a missing party. An existing assignment is returned as recorded. |
| GET `intake/operations/{request_uid}/?binding=banking.finance.bank-reconciliation` | Recovers the previous operation for the verified requester in the same Environment and installation. Unscoped requests recover operations submitted directly to Finance. |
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

Finance can review a saved credit with
`POST bank-movements/{uid}/reconciliation/reviews/?party_uid={party_uid}`.
To post the reviewed customer receipt, send
`POST bank-movements/{uid}/reconciliation/` with `action: "post_customer_receipt"`,
`request_uid`, `review_uid`, `expected_movement_version`, `party_uid`, and the
selected `allocations`. Vendor candidates and vendor settlement require an
uncorrected booked debit.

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

Finance users can open a saved debit under Saved movements. The API uses the
verified ERP requester's identity and permissions.

| Route | Request and result |
| --- | --- |
| POST `bank-movements/{uid}/reconciliation/vendor-candidates/` | Requires Finance read. Accepts `expected_movement_version`, optional `party_uid`, `merchant_query`, `cursor` and `limit`. Returns movement and payment IDs, versions, vendor and bill candidates, and `next_cursor`. |
| POST `bank-movements/{uid}/reconciliation/vendor-settlement/` | Requires Finance read and post. Accepts `request_uid`, `expected_movement_version`, `party_uid`, `payment_choice` and `allocations`. Returns movement and payment UIDs and versions, new `allocation_uids` and `unallocated_amount`. A reviewer can correct the assigned vendor before a payment is linked. |
| GET `intake/operations/{request_uid}/` | Recovers the verified ERP requester's settlement result. The same settlement payload with the same request UID also recovers the result. |

Discovery and candidates require Finance read. Registration requires Finance
read and write. Settlement requires Finance post. A background worker must be the
approved Banking workload and resolve the owner of an explicitly enrolled active
source grant. Scheduled vendor lookup, creation, assignment and posting require
active automatic enrollment. Scheduled settlement and any connector settlement
with `automatic: true` use the trusted reference rule by default. Only an
explicitly approved recurring exception can proceed without that reference.
Both paths require one eligible bill, the full balance and a new payment. A verified reviewer can resolve duplicates
and apply other settlement choices. Grant rotation or close invalidates
scheduled authority. An enrolled worker can replay its identical command.
Requester-bound recovery uses the operation endpoint.

Retry a lost response with the same request UID and canonical payload. A changed
payload returns `409 request_conflict`. A stale movement or balance returns
`409 stale_review` and includes the current movement UID and version when
authorized. Refresh candidates and use a new operation UID for a revised decision.

## Recovering a missing local expense original

Replay the original Finance inbox mail event with its original actor and
operating company, current authorized installation and generation, and
the exact original file. Include the confirmed attachment UID in
`answers["expense.original_uid"]` to require an existing receipt. A changed
or unknown source cannot create a new expense in this mode. If extraction
was discarded, use the incoming bill classification with its actual
source citation and empty record and source facts. Do not invent fields.

Preflight has no side effects. An intact attachment returns
`already_exists`. For a missing local file, verify that `ready` identifies
the expected expense in `objects.expense` as a match. Only then repeat
with `execute=true`. The current policy, source, filename, media type,
SHA-256 and scoped document and file IDs must all agree. A successful
recovery returns `already_exists` after readback. It cannot replace an
existing file, restore removed bill documents or change expense metadata
or accounting entries.

## Printed vendor bill amounts

Finance revision 0010 accepts an amount after discounts instead of a unit
price. For example, a printed line may contain
`{"description":"Service","quantity":"3","line_amount":"10.00","amount_basis":"net","tax_rate":"0"}`.
Omit quantity when unknown. A gross amount already contains tax. Never apply
the discount again. A draft can mix priced and amount lines. Imported amounts
need citations, tax basis, an explicit tax rate and a matching printed total.
Purchase orders continue to require priced terms. The existing due date,
original download, manual posting and payment rules apply. Send the additional
fields from erp-mail-contracts 0.1.6 only after receiver deployment.

## Imported bill approval and review

```mermaid
flowchart TD
    Mail[Imported bill with original] --> Draft[Finance draft]
    Draft --> Enabled{Approved company and source?}
    Enabled -->|No| Manual[Keep draft with reason]
    Enabled -->|Yes| Check{Evidence, identity and terms valid?}
    Check -->|No| Manual
    Manual -->|Authorized explicit recheck| Enabled
    Check -->|Yes| Post[One balanced posting]
    Post --> Open[Open unpaid balance]
    Open --> Review[Independent Banking review]
```

Finance 0012 and Directory 0006 introduce versioned decisions. Installation
leaves all policies disabled. The former proposed process setting has no
authority. Each change needs a verified person acting directly. Use
`finance.configure` and `finance.post` for policy and evidence changes,
`finance.post` for a bill recheck, and `finance.read` for decision views.
All changes require a unique `request_uid` and the current `expected_version`.
On uncertainty repeat the same request, then read the current decision.
A changed command under the same ID conflicts. Refresh after a version conflict.

1. Read `GET import-posting-policy/` with `operating_company_uid` and
   `source=google-workspace.finance.mail-import`. Check `source_active`,
   `current_actor_uid`, `current_actor_display_name`, `can_configure`,
   `currency_code`, `version`, `reason` and `history`. Version zero means manual.
2. To authorize, PUT the same scope with request and version, `enabled=true`,
   an approval `reason`, `actor_uid` equal to the current approver,
   `supplier_uid`, company `currency_uid`, inclusive ISO dates
   `period_start` and `period_end`, positive decimal text `maximum`, and
   `tax_rates` as decimal strings. The approved period must cover the bill date
   and posting date. Replacing the approval creates another version. To revoke,
   send the scope, request and version, `enabled=false` and a reason.
3. Inspect `GET invoices/{uid}/posting-decision/`. A newly verified import may
   post once under the current rule. A policy change alone never posts earlier
   drafts. For an existing draft, POST `invoices/{uid}/posting-recheck/`
   with request ID, draft `expected_version`, `expected_policy_version` and
   `execute=false` for a preview. Explicit execution with `execute=true`
   records the reason and posts only an approved draft. GET and POST return
   the current `state`, `version`, `policy_version`, `reason`, `eligible`,
   `posting_uid`, `supplier`, `history`, `remaining`, `can_recheck`,
   `evidence_status`, `proof_version` and `evidence_complete`.
   Confirm the actual posting entries and unpaid balance on invoice detail.

Typical reasons are `manual`, `revoked`, `authority_required`, `source_inactive`,
`draft_changed`, `source_proof_required`, `human_correction`,
`incomplete_evidence`, `supplier_unverified`, `supplier_conflict`,
`outside_policy`, `closed_period`, `amount_limit`, `tax_review`,
`original_changed`, `purchasing_review`, `duplicate` and `approved`.
A blank optional due date is permitted. Preserve the draft for any exception.
Posting records the liability. It leaves settlement independent.

### Existing source receipts

On the authorized mail intake with erp-mail-contracts 0.1.6, a minimal
vendor assertion with the same event, verified actor, company, exact original
upload and no answers can recover the bill and party IDs as `already_exists`.
For a legacy draft missing source proof, use header
`X-ERP-Mail-Review-Origin: system_recheck` and supply only
`answers["bill.invoice_uid"]` identifying the original event, plus complete
cited source facts, itemized terms and original bytes. Require `execute=false`
to return `ready` and `objects.bill.action=match` with that UID before
repeating with `execute=true`. The match path can append only the proof
receipt. It cannot create a bill, change terms, replace a file or post.
Any accounting answer remains a human correction. A corrected draft,
different supplier, company, terms, actor, event or original cannot use
this path. Retain the source digest, citation digest, classification origin
and approval versions. The proof journal does not store mail or copied PDFs.

On a proof mismatch, inspect `error.code` and the optional `error.reason`.
For `receipt_conflict` or `supplier_conflict`, the reason may identify
`receipt_scope`, `invoice_uid`, `actor`, `company`, `original_sha256`,
`media_type`, `filename`, `active_original`, `incomplete_proof`, `event_uid`,
`draft_state`, `draft_version`, `purchase_order`, `invoice_number`,
`currency_code`, `supplier_name`, `buyer_company`, `printed_total`,
`document_date`, `due_date`, `line_count`, `description`, `amount_basis`,
`quantity`, `unit_price`, `discount`, `tax_rate`, `line_amount` or
`tax_identifier`. Values and private documents are never included in
these reasons. Stop for review on a conflict.

## Recurring debits and late evidence

```mermaid
flowchart TD
    Booking[Booked debit] --> Ref{Trusted unique reference?}
    Ref -->|Yes| Strict[Exact posted bill and full balance]
    Ref -->|Missing| Optional{Verified mapping and approved policy?}
    Ref -->|Conflict| Wait[Keep unresolved and report why]
    Optional -->|No| Wait
    Optional -->|Yes| Proof{One posted bill and independent proof?}
    Proof -->|No| Wait
    Proof -->|Yes| Guard[Recheck grant, versions and competing evidence]
    Strict --> Guard
    Guard -->|Pass| Once[One payment and allocation]
    Guard -->|Changed| Wait
```

Read `GET bank-movements/{uid}/settlement-decision/` for the observed merchant,
masked account, `identity`, `candidate_bills`, `mode`, `reference_status`,
`eligible`, `reason`, `policy_version`, `evidence_version`, `payment_uid`,
`history` and `movement_history`. Identity preserves `observed_party_uid`.
A verified correction sets the decision's `party_uid` to the canonical party.
Use it for candidate filtering and automatic settlement. The original
movement keeps the observed party. A draft or an amount-only match may be
visible despite ineligibility.

1. Read `GET recurring-settlement-policy/` with `bank_account_uid` and
   `observed_party_uid`. The company is resolved from the account.
   PUT this scope, request and version, `enabled=true`, `reason`,
   `canonical_party_uid`, `max_days` from 1 to 90, `proof_kind`
   (`mandate` or `billing_account`) and an `evidence_reference`.
   A current approved Directory mapping is mandatory. Revoke using
   `enabled=false` and a reason. No legacy alias is automatically approved.
2. Where Finance has actually verified independent evidence on both records,
   PUT `bank-movements/{uid}/settlement-evidence/` with request and evidence
   version, `expected_movement_version`, `expected_policy_version`,
   `invoice_uid`, `expected_invoice_version`, `proof_kind`, matching
   `bank_reference` and `bill_reference`, and `evidence_reference`.
   Send a durable citation without credentials or raw account details.
   Finance retains the digest and citation. To exclude the movement instead,
   send the request and versions, citation and `excluded=true`. An exclusion
   can be superseded only by a new authorized review.
3. An admitted Banking workload uses POST
   `intake/reconciliation-changes/` with `scope`, optional `cursor` and
   `limit` (1–100). Follow `next_cursor` until null. Each pass revisits all
   unresolved debits, including records predating an optional `after`
   timestamp. This catches late postings, identity corrections and newly
   available proof. No ERP background process initiates payments.
4. POST `bank-movements/{uid}/reconciliation/eligibility/` with the authorized
   `scope` and `expected_movement_version` for a fresh read-only decision.
   Only `reference_match` or `recurring_match` with `eligible=true` permits
   an attempt. A placeholder party can have a UID but still return
   `unassigned_merchant=true` and `can_configure=false`. Respect
   `unassigned`, `unassigned_merchant`, `supplier_unverified`, `supplier_conflict`,
   `reference_conflict`, `reference_mismatch`, `recurring_disabled`,
   `ambiguous_bills`, `competing_payment`, `manual_exclusion`, `stale_mapping`,
   `outside_window`, `stale_evidence`, `split_charge`, `reversal` and all
   other denials. Always fail closed on unknown codes.
5. The existing automatic settlement command accepts `decision_fingerprint`
   and `expected_policy_version`. Both are required for recurring matches.
   Submit one full allocation with current versions and a new payment choice.
   The server rechecks the grant, enrollment, policy, evidence, account,
   identity, competing records and balances. Recover through the same
   operation ID. Read the resulting payment, allocations and residual bill
   balance. Reverse allocations before voiding any incorrect posting.
   Revoke policies before rollback and retain journals, receipts and originals.

### Advisory proposals

Only an enrolled connector facing `mode=recurring`, verified identity and
`reason=corroboration_required` may include an optional `advisory` in the
read-only eligibility request. Send `invoice_uid`, `expected_invoice_version`,
`decision_fingerprint` and 1–8 distinct `evidence_fields` selected from the
candidate's `available_evidence_fields`. Supported names are `amount`,
`currency`, `supplier`, `document_date`, `booking_date`, `structured_reference`,
`end_to_end_reference` and `remittance_text`. Unknown fields fail validation.
Stale decisions, foreign candidates and unavailable evidence fail with
`409 stale_advisory`. The response echoes a validated suggestion with
`validated=true` and `grants_authority=false`. Validation confirms only that
the fields exist on a current candidate. It never writes evidence, changes
eligibility or authorizes a payment.

## Employee expense settlement

Finance 0011 adds a local `POST employee-expenses/{uid}/settlement/` command.
Mail capture may link one active supplier organization with an exact name
and corroborating tax identifier when printed. Ambiguity leaves the link
blank and blocks company-paid settlement until verified.
A Finance poster supplies `request_uid`, `expected_version`, an
`evidence_reference` and action. Use `personal_outlay` for verified personal
payment, `company_paid` for the whole corporate debit, or `reimburse` for
a debit to the linked Person. Debit commands also require `movement_uid`,
`expected_movement_version` and `payee_uid`. The current Employee must match
the Person and company. Corrections require `reverse` with the reason in
the evidence reference. Reversal releases the movement and offsets each
posting before reopening the draft. No command sends money. For atomic
reversal within the transaction size limit, the eleventh reimbursement must
clear the remaining balance. An unknown payer permits capture only.

These contracts are for local review. Finance has yet to approve hosted
automatic posting, recognition rules and employee-payable account mapping.

## Unresolved merchant acquisition

Register the authentic booking first through the existing charge operation.
Its movement UID is the observation identity. A short name, a remittance
descriptor, a model suggestion or an equal amount cannot create a supplier.
The legacy connector directory creation action can recover a prior receipt.
A new name-only creation returns `409 supplier_unverified`.

POST `bank-movements/{uid}/reconciliation/supplier-resolution/` with the
approved Banking `scope`, `expected_movement_version` and optional
`descriptor` of 1–250 characters. The descriptor must be in the original
counterparty name or, if absent, in the remittance. Read the resulting
`descriptor_source`, `observed_name`, `observed_party_uid`,
`canonical_party_uid`, `version`, `decision`, `basis`, `reason`,
`can_assign` and `unassigned_merchant`. `can_create` is false. A null
party preserves the booking. Revisit it through the bounded changes feed.
A unique previously approved counterparty fingerprint within the same
account may resolve later. For a scoped assignment submit the canonical
party UID and `expected_resolution_version` to the vendor-assignment route.
Finance checks the current account, grant, movement and mapping again.

A direct operator with both `base.configure` and `finance.configure` can
attribute a single otherwise anonymous debit through PUT
`bank-movements/{uid}/supplier-assignment/`. Provide `request_uid`,
`expected_version` from `assignment_version`, `expected_movement_version`,
an independent `evidence_reference`, `canonical_party_uid` and
`expected_issuer_version` from the verified invoice-side Directory
resolution. Omit the canonical party to revoke the existing attribution.
This preserves the original movement and never creates a blanket alias.
Changing an existing identified merchant uses the separate Directory
correction operation. Do not silently convert legacy names into suppliers.

## Source evidence contract

Mail 0.1.6 and wire v1 remain compatible. The optional observations use
two separately authenticated endpoints. The server determines the side,
record role, original and tenant from the admitted request.

| Sender | POST operation | Required discovery fields |
| --- | --- | --- |
| Authorized Finance Inbox | `/api/erp/v1/integrations/google-workspace.finance.mail-import/recurring-evidence/` | `actor_uid`, `installation_uid`, `binding_generation`, `event_uid`, `operating_company_uid`, `invoice_uid`, `request_uid` |
| Authorized Banking | `/api/finance/v1/bank-movements/{uid}/reconciliation/recurring-evidence/` | `scope`, `expected_movement_version`, `request_uid` |

For discovery set `execute=false` and omit the observation. The invoice
must be the original confirmed event and belong to that actor and company.
A later duplicate delivery never substitutes its event ID. The bank source
must be the approved installation, source account, generation and accepted
evidence digest for that movement. One side may arrive before the other.

The typed `InvoiceReceipt` or `BankReceipt` returns the subject UID and
current `invoice_version` or `movement_version`, the side stream `version`,
`side`, `status`, `reason`, `proof_kind`, `scheme`, nullable `valid_from`
and `expires_at`, and `grants_authority=false`. Missing observations return
`missing`. Other stored outcomes include `recorded`, `expired`, `revoked`
and `conflict`. Do not advance on an unknown response.

Preflight with `observation` and the current versions. Supply the following
fields only when actually provided by that source.

| Field | Requirement |
| --- | --- |
| `proof_kind` | `mandate` or `billing_account` |
| `source_field` | `mandate_id` or `billing_account_id` matching the kind |
| `scheme` | Case-sensitive scheme name, 1–64 ASCII letters, digits, dot, underscore or hyphen, starting with a letter or digit |
| `reference` | Exact source identifier, 1–255 characters. Do not derive it from a descriptor |
| `original_sha256` | Lowercase SHA-256 of the registered original invoice or the bank evidence digest |
| `citation` | Invoice only. Exact original passage, up to 500 characters, naming the mandate or billing account and complete identifier |
| `valid_from`, `expires_at` | Optional ISO dates. Leave absent when the source specifies no validity period |

Invoice matching checks the immutable original and complete cited receipt,
then verifies the referenced field against the stored PDF using
`pdftotext` locally. An unavailable parser or unsupported document returns
`unsupported_document`. Missing or contradictory text returns
`missing_citation` or `citation_conflict`. Banking must use an authenticated
structured provider field. Never copy a bill identifier into a bank receipt.

Only `status=ready` and `reason=recorded` authorize proceeding with a source
observation. Repeat with `execute=true`, the same request UID,
`expected_version` and `expected_invoice_version` or the expected movement
version. Confirm `recorded` and read the resulting version. A retry can
recover the current receipt. Conflicting evidence blocks automatic matching.
To revoke an observation, omit the observation, set `revoke=true` and
supply current versions, using the same workflow and an independent
request ID. Confirm the preflight reason `revoked` before execution.

An optional independently signed `attestation` can additionally bind the
source. Use a separately pinned Ed25519 authority with purpose
`recurring-invoice` or `recurring-bank` and matching audience
`erp.recurring-invoice.v1` or `erp.recurring-bank.v1`. The signed payload
includes the Environment, company, exact `subject_uid` and
`observation_digest` of sorted compact JSON including nullable fields,
besides the standard issuer, activation, issuance, expiry and event claims.
Absent keys never permit a self-signed assertion. Store comparison digests,
source versions, provenance and validity. Do not store or return the raw
identifier, source citation or signed token in the observation journal.

### Independent corroboration and opt-out

The account policy exposes `accept_source_evidence`, default false, and
`scheme`. Enabling source-based use requires an active verified mapping,
an enabled rule with `proof_kind`, `max_days`, a scheme and active mail
installation. Preserve the existing direct approval and version checks.
The rule pins the current supplier, mapping and mail generation. The
read-only decision exposes `source_evidence.bank`, `source_evidence.invoice`
when a unique posted candidate exists, `source_evidence.verified` and
`source_evidence.reason`. Only `independent_match` confirms dual-source
corroboration. `evidence_version` refers only to the separate manual
evidence stream. Explicit exclusion wins over both sources. A human
reviewer may supersede it with complete approved evidence. A source
observation cannot clear it.

Final payment still requires a verified legal issuer, current merchant
mapping and enrollment, one full open balance, bounded dates, current
original, no conflicts, and fresh server eligibility. The exact trusted
reference path remains independent. Use the existing automatic operation
with its request UID, fingerprint, policy and movement versions. Re-read
the authoritative payment and residual balance. Revoke source authority
or disable the account rule to stop further automatic matching.

## Late posting and interrupted handoffs

The original draft records whether the importing actor, policy, source
generation and verified original qualified at receipt. The posting decision
publishes `automatic_at_receipt`, `receipt_policy_version` and
`continuation_reason`. Historical manual imports return
`explicit_recheck_required` even after source refresh. Enabling a rule
does not authorize those drafts. An edited, previously reviewed or
superseded import requires review.

A new relevant Directory decision or original proof triggers reconsideration
of eligible imports only. Current authority must still match the original
actor and policy. Unavailable authority leaves the work pending. Recovery
uses POST `import-posting-continuations/` by the authorized posting operator
with `operating_company_uid`, `expected_policy_version`, optional
`cursor` and `limit` (1–50). This command can post qualifying drafts.
Follow `next_cursor` until null. The response includes current invoice
states, posting references and continuation reasons. Reading a page,
retrying an ordinary receipt or refreshing a policy never posts a bill.

The transition rechecks the approved period, terms, duplicate fences,
authority, source, legal supplier and invoice version. The posting,
balanced ledger lines and decision journal commit together. Banking detects
the posted open balance at the next authorized changes scan. Posting
creates no payment. Revoke the rule to disable continuation. Use ordinary
allocation reversal and void operations for corrections. No new migration
is required beyond Base 0006 and Finance 0012.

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

## Reviewing a single saved debit

Read `GET /api/finance/v1/bank-movements/{movement_uid}/settlement-decision/`
after either a merchant approval or a separate posting. It requires Finance
and Directory read access. The automatic fields `eligible`, `reason`,
`invoice_uid` and `decision_fingerprint` remain independent. Use
`manual_proposal` for the one-bill review. The broader `candidate_bills`
list is for exceptions and may include other amounts.

| Status | Meaning and permitted action |
| --- | --- |
| `draft` | `posting_required`. Display the one corresponding draft. Use the existing, separately authorized posting workflow if appropriate. |
| `proposed` | `payment_proof_missing`. Display the booking, supplier, one posted invoice, payment choice and full allocation for a person to review. Only `can_confirm=true` permits confirmation. |
| `automatic` | Finance found a qualified automatic decision. Its separate command and authority still apply. |
| `blocked` | Inspect the reason and saved evidence. Never preselect a payment. |
| `confirmed` | A posted payment is linked to a reconciled booking. Read `payment_uid` and `payment_allocations` on the decision for current details. |

A draft or proposal carries `movement_uid`, `movement_version`, `booking_label`,
`booking_date`, `party_uid`, `party_display_name`, `invoice_uid`, `invoice_version`,
`invoice_reference`, `document_date`, `amount`, `currency_code` and, for an
exact alias, `alias_uid` and `alias_version`. The amount is a positive decimal
string. A confirmed account alias may match the identical supplier on a
manually posted bill. It conveys no approval for importing or automatically
posting another invoice. A draft can never supply a payment choice.

Finance considers invoice pages across the company and currency. It requires
an unmatched booked debit and one complete unallocated balance for the
approved supplier, dated no later than booking. A recurring rule is optional.
Competing debits or bills, payment history, reversals, manual exclusions,
conflicting references, disputed ownership or a stale approval require
separate review. One untouched, unlinked vendor payment with the full amount
on the booking date and no conflicting reference can be offered for reuse.
Otherwise Finance proposes creation only if there is no competing payment.

### Read-only status for Banking

POST `bank-movements/{movement_uid}/reconciliation/eligibility/` with the
existing verified Banking scope and expected movement version. An admitted
workload also needs its active registration enrollment. Its
`manual_proposal` contains only `status`, `reason`, `invoice_uid`,
`invoice_version` and `can_confirm=false`. A `proposed` status directs
the person to ERP for a fresh read. It never authorizes payment or changes
automatic eligibility. The peer does not receive a manual proposal digest,
allocation or payment choice.

### Explicit confirmation

The existing direct-person POST
`bank-movements/{movement_uid}/reconciliation/vendor-settlement/` accepts
an optional `proposal_fingerprint`. Send this value **only after the person
confirms the proposed payment**. Use a new `request_uid`, the proposal's
`movement_version` as `expected_movement_version`, its `party_uid`,
`payment_choice` and `allocations` unchanged. Include the matching
`alias_uid` and `expected_alias_version` pair when present. Never use an
automatic decision fingerprint for this purpose. The connector command
does not accept this field. The independent manual picker remains available
for explicit exceptions.

Direct confirmation requires `finance.post` and a fresh review under the
same actor and scope. The server verifies all terms and versions, guards
the competing candidate ranges and commits payment, booking link, posting,
allocation and operation receipt together. A 409 including `stale_proposal`
requires a fresh decision. Cancel locally without sending any command.
For uncertain delivery first recover via GET `intake/operations/{request_uid}/`
as the same actor without a binding. Only repeat the identical payload and
request ID. Check the returned payment, one active allocation and zero bill
balance after reload. A correction requires ordinary allocation reversal
before payment voiding. A new review never rewrites payment history.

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

## Drive document admission v2

The local Finance API advertises `finance.document-admission@v2` in the
`contracts` array of `GET /api/finance/v1/ready/`. Hosted negotiation stays off.
The existing v1 contract remains available. These are ERP application routes.
DocumentIntelligence never receives an ERP accounting command. GoogleConnector
checks the selected source version, user access and extraction result before
submitting evidence. Finance receives no account token, raw result, path or URL.

### Connector submission

Use the registered `google-workspace.finance.drive-import` binding under
`/api/erp/v1/integrations/{key}/`. Require the verified installation, release,
workflow, actor, current generation, active Base and Finance, `base.read`,
`finance.read`, `finance.write` and an active company.

1. POST `admission/` with `actor_uid`, `operation=read` and
   `X-ERP-Document-Contracts: 1`. Require v2 in `document_contracts` and check
   `document_media_types`. Without the header the legacy response is unchanged.
   Use `operating-companies/` to select an eligible company.
   For each subsequent Drive read, include the selected UUID once in
   `X-ERP-Operating-Company-Uid`. Verify the returned `operating_company_uid`
   and the grant's Environment, binding, installation and generation against
   the enrollment. An older API can omit the company field. Only in that case,
   after a successful grant check, verify the company with a fresh
   `operating-companies/` request using that actor, installation and generation.
   Stop on errors, mismatches or an inactive company. Never cache approval
   between reads. Omit the selection header during configuration and on
   other workflows. The probe does not authorize later document writes.
2. POST `document-admission/` with `contract`, `actor_uid`, `installation_uid`,
   `binding_generation`, `request_uid`, `event_uid`, `default_operating_company_uid`,
   `source_channel=cloud_storage`, `segment=1`, `original_sha256`, `evidence` and
   `original`. Use the OpenAPI `DocumentAdmissionV2` schema. The original contains
   `media_type` and strict `content_base64`. Submit the complete unmodified file.
   The limit is 2,000,000 decoded bytes. PDF permits 1–100 pages up to 14,400
   points per side. JPEG and PNG permit one image up to 25,000,000 pixels.
   No encrypted PDF, animation, staged upload or split file is accepted.
3. Include a classification of `supplier_invoice` or `purchase_receipt`, page
   count, ordered one-based pages, citations, nullable confidence, header
   fields and up to 100 line items. The segment ID is the lowercase SHA-256
   digest of ASCII `segment-v1/{original_sha256}/1/{page_count}`. Each observed
   value requires a citation within the segment using paired text offsets
   or normalized left, top, right, bottom coordinates. Omit unobserved values.
4. Preflight with `execute=false` validates without storing a file or reserving a
   target. For a new file expect `ready`, version 0 and `original_confirmed=false`.
   Execute explicitly with the identical evidence and `execute=true`.
   A verified delivery becomes `created`, `existing` or `review`. Omitting the
   original results in `pending_original`. Complete it with the same event,
   facts and digest, a fresh request UUID and the original.
5. On an uncertain reply POST `document-receipts/` with only the contract,
   actor, installation, current binding generation and request UUID. The
   response returns the current receipt after validating access and integrity.
   An unavailable receipt does not prove a failed write. Reauthorize and replay
   the same request before starting another operation. Changed content needs
   a different event. Never silently retry a v2 failure as v1.

### Direct Finance review

An authenticated person with `base.read` and `finance.read` may read the
queue and history. Only direct Finance writers may download an original or
decide. Check current `actions`, `candidates` and `can_download_original`.
All paths below are under `/api/finance/v2/document-deliveries/`.

| Operation | Purpose |
| --- | --- |
| GET `?review=true` | Open or deferred items. Optional company filter `operating_company_uid`. |
| GET `?target_kind=invoice&target_uid={uuid}` | Current delivery history for an invoice or, with `target_kind=expense`, an expense. Both lists use zero-based `page_index` and 25 entries per page. |
| GET `{receipt_uid}/` | Authorized receipt and current review options. |
| GET `{receipt_uid}/original/?expected_version=N` | Verified private attachment with a neutral filename. |
| POST `{receipt_uid}/decision/` | Submit a UUID `request_uid`, positive `expected_version`, an available `action` and a private reason of 1–500 trimmed characters. |
| GET `operations/{request_uid}/` | Recover the submitting reviewer's committed decision. Reload the current receipt separately. |

Use `link` with `target_kind`, `target_uid` and `expected_target_version` from a
permitted candidate. An eligible draft missing an original gains one file
and one version. A separate scan stays with its delivery without replacing
an earlier file. `defer` leaves the receipt open. `separate` requires fully
reconciled, unclaimed supplier invoice terms and takes no replacement
reference. New v2 links target vendor invoices. A legacy v1 review can
preserve an existing authorized invoice or expense candidate.

Numberless receipts stay in review with a null reference. Neither a receipt
nor a personal buyer name creates an employee debt. Finance v2 cannot post,
pay, allocate, reconcile or change a connector account. Unaccepted facts,
citations and private reasons live in private files. Journal entries hold
coordination metadata and opaque references. A validated vendor draft
contains accepted business fields.

A 403 denies authority, 404 hides unavailable records, 409 signals conflicting
reuse or stale state, 413 rejects excess bytes, 422 rejects invalid evidence
and 503 indicates unavailable storage. On conflict reload the receipt and
candidate versions. Retain the user’s request UUID during recovery.

## Scoped review and direct decisions

These additive local contracts are advertised independently by readiness.
Paths below extend `/api/finance/v1/accounting/{company}/`. All identity and
Environment values come from the verified SDK session. The delegated
operations require a currently enabled registered connector with an API
release, workload, active revision and binding generation. The local
launcher checks the configured loopback target and connector token. Hosted
requests require the registered workload with a verified current person.
No unattended authority. Ordinary document and accounting endpoints require
a person acting directly. Finance needs Base read access to the operating
company and currency. No separate Base connector read is required.

### finance.review@v1

Direct `finance.configure` can GET `grants/` for active bindings and the
immutable grant history. POST there with a new UUID `request_uid`,
`expected_version` (0 initially), binding key, `enabled`, future UTC
`expires` and optional target `requester_uid` (defaults to the actor).
Grant the smallest scope. The three workflows are separate.
`finance.accounting-review` and `finance.asset-review` require live
`finance.read`. `finance.adjustment-submit` requires `finance.write`.
The grant identity includes company, binding and requester. A new
revision retires every earlier grant in that stream. Revoke with enabled
false even after disconnect. Change company by revoking and granting in
the other company. A policy version change, including OFF then ON,
requires new authorization. The history includes the actor, recording
time, requester, purpose, revision and expiry.

A delegated caller can GET `grants/current/?binding=...` for its own
current grant in this company. POST `review/` with that `grant_uid` and
one `kind` from this table. Never send an actor identity.

| Kind | Returned facts |
| --- | --- |
| chart | Posting flags, account keys, codes, names, categories, parents, archive and chart versions, defaults and lock date. |
| sources | Company invoice, payment and expense identifiers, state and current version. Document amounts, allocated amounts and date for invoices and payments. Invoice lines have stable UIDs, position, net, tax, gross and an attribution flag. Missing original versions are null. |
| journals | Entry and source UIDs, original version (zero if unavailable), date, resource, phase and reversal link. |
| detail | Pass the entry UUID in `entry`. Adds signed lines with their UID, ordinal, account and nullable source line. |
| report | Pass a v1 query in `report`. The outer request controls paging. The result omits personal labels and free-text memos. |

Every read rechecks the grant and the revision spanning company currency,
chart, documents, allocations and journals. Echo the outer `snapshot` on
all dependent reads. Supply the returned `next` as `cursor` on the same
query for another page of up to 50. On 409 discard the whole result and
restart. A fresh request never restores a revoked grant. No originals,
bank credentials, funding mappings or employee remuneration are returned.

### finance.adjustments@v1

Direct GET `posted-lines/` returns labeled posted supplier lines with a
complete `origin` and the original journal link. Direct GET `adjustments/`
returns immutable decisions in reverse order. POST `adjustments/` as
a writer with the following fields. A delegated producer also supplies
a separate submission grant. A synthetic example is in
`tests/erp/finance/test_review.py`.

* `kind=propose`, request UUID, expected version and `origin` containing
  invoice_uid, line_uid, current version and original source_version.
* `obligation` is a stable ASCII reference, case insensitive within that
  company and invoice line. Producers must agree on the reference. Review
  possible duplicate interpretations before confirming distinct keys.
* Include date, company currency code, reason, rule version, evidence
  reference and optional translations keyed by locale. Lines carry an
  account UUID, signed exact decimal string and description. For a bill
  with zero supplier tax an independent assessment can debit 20 and credit
  20. Both entries retain the source line. Keep control accounts out.
* A replacement at the current pending version records a predecessor and
  invalidates old previews. A connector can only replace its own pending
  work. Direct `finance.post` can send `kind=reject`, uid, reason, request
  UUID and expected version. After rejection a direct writer can use the
  next revision. Posted and reversed keys remain reserved.

Preview with `{"kind":"adjustment","uid":"<decision UUID>","version":1}`.
Confirmation under `commands/` is the approval. It rechecks admission,
source, chart, lock, role and expiry and commits one balanced journal,
decision and receipt together. Retry the original operation or check
`receipts/{operation}/`. Use a direct reversal for a posted obligation
before voiding its source. Pending proposals on a voided source cannot
post. History, rejection and reversal remain accessible after disconnect.

### finance.assets@v1

GET `assets/` for a company register, latest sequence and event history.
Optional inclusive `through` selects effective balances. Direct history
retains the original and corrected versions. The separately granted
asset reader supplies its `grant_uid` and receives no actor, asset name,
evidence or free-text useful life. Direct Finance readers can inspect
supporting references. Writers POST an event. Corrections require
`finance.configure`. Use a stable asset UUID, name, request UUID, register
expected version, effective date, currency, cost string, evidence reference
and optional useful_life. Choose purchase, opening, service (zero cost),
improvement or disposal (positive cost removed). For purchase and
improvement supply zero or more allocations, each an origin plus an amount.
Together they must equal the event cost when present. The net invoice
line less all reserved amounts is available for further purchases.
Opening and unsupported-by-invoice purchases use explicit evidence.

Partial disposal leaves residual cost. Zero retires the asset. A correction
supplies `corrects` equal to the current event request UUID and replaces
that event in the effective projection. Resolve allocations by correction
before voiding an invoice. No action changes stock, computes depreciation
or posts a journal. Retry identical request IDs after a lost response.
Conflicts return 409, invalid facts 422 and denied access 403. The register
uses the existing Finance decision store without a migration.
