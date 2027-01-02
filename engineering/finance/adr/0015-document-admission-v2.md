# 0015 · Provider-neutral document admission and Finance review

**29 December 2026 · Implemented locally, hosted activation pending.** Finance owns this extension
for [MainSequenceCorp/MainSequenceERPAPI#31](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/31) and [MainSequenceCorp/DocumentIntelligence-backend#1](https://github.com/MainSequenceCorp/DocumentIntelligence-backend/issues/1). This extends [ADR 0010](0010-document-admission.md). The first release candidate concerns inline
Google Drive evidence, deterministic Finance review and recovery. No hosted activation,
publication or deployment is approved. The larger-file staging and historical index
sections below remain proposals.

## Implementation boundary

The current service handoff follows
[DocumentIntelligence-backend HTTP v1](https://github.com/MainSequenceCorp/DocumentIntelligence-backend/blob/8d7c72488af9a5d31897bbaf86ea38b8e241882e/docs/contracts/README.md)
and [ADRs 0001–0003](https://github.com/MainSequenceCorp/DocumentIntelligence-backend/tree/8d7c72488af9a5d31897bbaf86ea38b8e241882e/docs/adr).
Read-only review of `8d7c72488af9a5d31897bbaf86ea38b8e241882e` confirms
that the independently versioned service replaces the earlier library proposal.
Google owns file access and checks the service result against the
same document version and digest. Only verified selections and the original enter
Finance. A future direct ERP upload can use a Base-owned service client at this
boundary. This change adds no such client or direct upload.

```mermaid
flowchart LR
  G[Authorized Drive revision] --> I[Independent DocumentIntelligence API]
  I --> P[Recorded extraction]
  P --> V[Google verifies revision and selects evidenced facts]
  V --> F[Finance verifies scope, original and accounting rules]
  F --> R[Private evidence + receipt metadata]
  F --> D[One compatible existing target or validated draft]
  F --> Q[Restricted human review]
  style P fill:#f9a825
```

**Storage decision, overriding older proposals below.** Each delivery version records
only coordination metadata in the existing FinanceDecision stream. Its nullable
`descriptor` and required `evidence_ref` identify separate private objects by opaque
UUID and digest. The original additionally has a neutral media type and server filename.
The matched target triple is nullable. Review reason is a separate nullable private
reference. Store no extracted fields, lines, citations, candidate labels, reason text,
review summaries or unapproved document terms in MetaTables, including encrypted
values. Only approved accounting facts enter an accepted business record. Keep
the original and evidence through ordinary Finance retention. A failed commit may
leave an unreferenced private file. The delivery projection reauthorizes before
reading and verifies the object digest. The connector sees only its own receipt. A
direct reviewer cannot fetch objects via raw identifiers. Existing v1 records remain
readable without copying them into v2.

For this slice use `src/erp/finance/document_contracts.py` for the wire contract and
`document_admission.py` for Finance decisions. Negotiate against registered workflow
policy in Settings, initially Drive. Only the local runtime may advertise or accept v2
while hosted delegation, shared writer coverage, legacy indexing, artifact permissions
and browser integration await verification. Baseline originals are PDF, PNG and JPEG.
A numberless receipt stays in review without a guessed supplier reference or employee.
A verified rescan can link to an existing bill without replacing its original. Permit
separation only for independently reconciled supplier terms that remain unclaimed.
Legacy v1 review actions continue on the v1 API during the pilot. Reviewers cannot use
a v2 action on a v1 record unless it preserves the original decision stream.

## Why extend admission

Source inspection of MainSequenceCorp/MainSequenceERPAPI, committed baseline at
`0999a924c35e9530e08bbb645bd489c7a32039f5`, found these constraints.

- `api/erp/user_preferences/main.py` selects two binding keys in `document_person`. The recovery
  branch of `mail_import.dispatch` infers the source from the key.
  `src/erp/finance/delivery_contracts.py` requires a mail `BillAssertion` and `inbox` or `drive`.
  The declared version of `erp_mail_contracts` is 0.1.7.
- `Deliveries.admit_once` in `src/erp/finance/deliveries.py` searches by supplier and reference,
  considers a nonmatching printed buyer for expense routing and can invoke Inbox posting in
  `draft`. `EmployeeExpenses.register` includes the event in its document key when a reference is
  missing. A second sender can therefore present a numberless receipt under a different key.
- `InvoiceFileUpload`, `OriginalInvoice.from_upload` and both artifact readers in
  `invoice_files.py` constrain originals to 2,000,000 bytes. Increasing only the upload limit
  could leave unreadable evidence.

Adding provider literals to v1 would couple Finance to each installation. Deduplicating per
connector would miss concurrent manual and email deliveries. Keep v1 for existing callers and
introduce `finance.document-admission@v2` with common Finance arbitration. The connector owns the extraction handoff to the independent service. Finance makes deterministic checks and
neither installs an inference package nor calls a provider.

```mermaid
flowchart LR
  old[Today · Inbox or Drive] --> assertion[Mail assertion] --> existing[v1 admission]
  new[Proposed · authorized workflow] --> evidence[Typed evidence and original]
  evidence --> gate{Scope and integrity valid?}
  gate -->|No| reject[Reject without business writes]
  gate -->|Yes| check[Common Finance comparison]
  existing -. shared after adoption .-> check
  check -->|Unique exact match| receipt[Receipt on existing target]
  check -->|New eligible invoice| draft[Draft and receipt]
  check -->|Ambiguous| review[Private evidence and review]
  review --> person[Direct person · link, separate or defer]
```

## Settings and negotiated transport

Under `/api/erp/v1/integrations/{key}/` keep the existing POST operations. Extend
`src/erp/user_preferences/integrations.py` with an ERP-controlled document policy per admitted
workflow. Require a channel enum (`email` or `cloud_storage`), supported contract strings,
allowed operations and module permissions. Resolve the service label from approved catalog
metadata for that installation and workflow. Accept short plain product names such as Google
Drive or Gmail. Fall back to Cloud storage or Email if absent or unsafe. Never derive labels from
account names or user-supplied strings.

1. `admission/` with `actor_uid`, `operation=read` and opt-in header
   `X-ERP-Document-Contracts: 1` returns the existing binding response plus `document_contracts`
   (string array) and, when staging is supported, `document_media_types` (MIME array). Missing
   advertisement means unsupported. Preserve the old response for callers without the header.
   Keep `operating-companies/` with actor, installation and generation returning permitted active
   `{uid, display_name}` items and a nullable default company UUID. Route by registered workflow
   before the generic Banking handler.
2. In `require_integration`, `_connector_actor` and `document_person` verify the injected
   Environment, enabled installation, current workload and release, exact binding, workflow
   capability, channel, generation, live delegation to the enrolled actor, active Base and
   Finance and any administrator restriction. Require `base.read`, `finance.read`,
   `finance.write` and an authorized active company for intake. A default is a selection, never
   proof of buyer identity. A connector retains responsibility for consent and current file
   access. Deny missing authority, including unverifiable background delegation. Recheck before
   replay and fence policy, grant, generation and record versions in each transaction.
3. `document-admission/` and `document-receipts/` use strict request and response unions
   discriminated by `contract`. Send v2 only after negotiation. Never retry a failed v2 as v1.
   Keep v1 fields, workflow aliases, company picker, original limits and existing Inbox-only
   policy. Dispatch by registered operation and typed command. No provider string tests in v2.

The first producer is MainSequenceCorp/GoogleConnector. Publish and validate the
wire schema independently. Finance imports neither a model adapter nor an extraction
library. A raw `document-result@v1` is never an admission command.

## Version 2 evidence

Both commands require `contract=finance.document-admission@v2`, UUIDs `actor_uid`,
`installation_uid`, `request_uid` and positive integer `binding_generation`. Receipt lookup takes
only these fields. Admission adds the following.

| Field | Type and constraint |
| --- | --- |
| `event_uid` | Opaque UUID stable for the source revision and segment across retries and overlapping folder selections. Changes to the original require a new event. |
| `default_operating_company_uid`, `source_channel` | Required UUID and enum matching the admitted scope. |
| `segment`, `original_sha256` | Positive one-based ordinal and lowercase 64-hex digest of the complete original bytes. |
| `evidence` | Required object below. Reject extra fields, record commands and provider identifiers. |
| `original`, `original_uid` | Optional inline object or optional staged UUID, mutually exclusive. If both are absent, only `pending_original` is allowed. |
| `execute` | Strict boolean, default false. Preflight authorizes and validates without staging, reserving, journaling or writing a record. |

`evidence` contains `classification` (`supplier_invoice` or `purchase_receipt`), positive integer
`page_count`, ordered one-based integer `pages`, `segment_id`, classification `confidence` and
`citations`, a `fields` map and ordered `line_items` (0–100 field maps). The segment ID is
lowercase SHA-256 hex of ASCII `segment-v1/{original_sha256}/{first_page}/{last_page}`. Initially
require segment 1 covering pages 1 through the verified page count exactly once. Hold mixed
files, uncertain boundaries, unresolved extraction warnings, purchase-order exceptions and credit
notes privately at the connector. Never split the original or infer a credit from a negative
amount.

- Allow `supplier_name`, `supplier_tax_id`, `buyer_name`, `buyer_tax_id`, `document_number`,
  `issue_date`, `currency`, `subtotal`, `tax`, `total`. Lines allow `description`, `quantity`,
  `unit_price`, `tax`, `total`, `tax_rate` and `amount_basis`. Omit unobserved values. Keep the
  printed series, punctuation and leading zeros. Use strings for names and identifiers, ISO
  dates, uppercase three-letter currencies, Finance `DecimalText` for amounts and quantities,
  percent strings such as `20` and basis `net` or `gross`. Never manufacture a reference, zero
  tax, unit price, due date or buyer.
- Each value is `{value, confidence, citations}`. Confidence is a finite number in [0,1] or null.
  Each citation list is nonempty. Require an in-segment integer `page` and at least one valid
  anchor, either paired zero-based integer text offsets `start` inclusive and `end` exclusive or
  `bbox` with ordered normalized left, top, right, bottom coordinates on the upright page. Unused
  anchors are null. Check bounds and structure. An OCR offset cannot independently prove a
  printed fact. Confidence never authorizes a write. Omit raw OCR, model traces, paths,
  filenames, account data and credentials.

### Original integrity and optional staging

Baseline `original` requires `media_type` (application/pdf, image/png or image/jpeg) and strict
`content_base64`. Accept 1–2,000,000 decoded bytes. Parse the media and check type, page count,
digest and resource limits before use. Reject malformed, encrypted, oversized or mismatched
content. Use a neutral server filename and private Environment artifact. Read back and compare
the bytes before committing a confirmed original. Keep any preview separate. Never substitute
rendered pages or compressed images.

Propose a separately advertised `finance.document-originals@v1` for larger phone scans and
additional image formats. Until supported, keep such files private and retryable at the
connector.

- POST `document-originals/` as multipart with a binary `file` and JSON `metadata` containing the
  staging contract, the same actor, installation, generation, event, channel, company, segment
  and digest fields, a unique staging `request_uid`, `media_type` and integer `size_bytes`.
  Stream at most 20,000,000 bytes. Require exact length, type and digest. Advertise PDF, PNG,
  JPEG, HEIC, HEIF, TIFF or WebP individually only after bounded decoding, orientation, page
  count, storage, both artifact readers and authorized download work end to end. Reject
  animation, ambiguous sequences and unsupported codecs. Allow multipage TIFF only for a single
  verified document.
- Return `{original_uid, original_sha256, size_bytes, media_type, expires_at}` with opaque UUID
  and UTC expiry after 24 hours. An exact authorized replay recovers that reservation.
  Conflicting reuse returns 409. Bind the staged UID to the entire scope and event. A fresh
  admission request consumes it once atomically with the receipt. Replay a committed admission
  before checking stage expiry. Expired unused stages require a new staging request. No public
  object URL.
- Use an append-only `document_stage` FinanceDecision stream per original UUID with required
  metadata, verified descriptor, expiry and state `staged`, `consumed` or `expired`. Guard
  cleanup against concurrent consumption. Sweep expired unreferenced objects and interrupted
  uploads after a grace period, verifying no receipt, invoice or expense uses them. Retain
  committed evidence under Finance retention controls.

## Persistence, retries and matching

Use the existing `FinanceDecision` table in `src/erp/finance/metatables/__init__.py` at Finance
schema 0013. Each immutable operation has a unique UUID, Environment UUID, actor UUID, kind,
subject UUID, positive stream version, SHA-256 request digest, UTC timestamp and JSON decision.
Preserve uniqueness per Environment, kind, subject and version. Extend `Journal` and `Deliveries`
without changing applied migrations.

1. **Delivery.** Derive a v2 receipt UUID from Environment, stable workflow binding,
   installation, actor, event and segment. Store the immutable scope, channel, safe label,
   company, ordinal, digest and opaque private evidence reference in versioned JSON.
   Reconstruct presentation and validated terms only after authorization. Supplier UUID and
   verified artifact descriptor are nullable until resolved. A receipt can identify at most one obligation. One target can have many
   deliveries. Keep the v1 subject formula. For a migrating binding, resolve its prior event
   before creating a stream. Reuse an equivalent receipt or review disagreement. Persist v2
   deliveries under `document_delivery_v2` and preserve `document_delivery` for v1. A direct
   decision on a v1 receipt must retain its v1 schema and advance its original stream.
2. **Operation.** Fingerprint the canonical complete request including route and subject. Same
   actor, scope, request and digest recover the committed result. Other reuse conflicts. A new
   request for an unchanged event records a `document_retry` pointer to the receipt and version
   without another delivery. Compare stable evidence excluding generation, upload envelope,
   execute and request ID. Reject changed evidence or bytes under an existing event. Complete
   `pending_original` with a new request, same event, evidence and digest. Connector recovery
   returns the current authorized receipt after integrity checks. After an uncertain response
   query first. A 404 is inconclusive. Recheck authority before replaying the identical request.
   A changed generation requires fresh authorization and a new request if resubmission is needed.
3. **Claims.** Keep `document_claim` keyed by Environment, company, canonical supplier and
   case-folded printed reference across both target kinds. Add `document_content_claim` keyed by
   Environment, company, full digest and verified page interval, independent of provider, actor,
   filename and classification. Each claim records the winning receipt UUID or manual target pair
   and its version. Derive unique operation UUIDs for auxiliary stream appends from request,
   kind, subject and target. Resolve retained supplier aliases and merged identities, including
   old claim keys. Search current and legacy invoices, expenses, prior deliveries, manual
   originals and historical duplicates before reserving. Never treat a legacy internal name as
   proof of a printed number. Unknown page coverage, overlapping segments, inconsistent targets
   or multiple matches require review.
4. **Concurrency.** Every writer, including v1, legacy `BillImport.run`, manual vendor saves,
   attachments, `EmployeeExpenses.register` and direct decisions must participate before enabling
   v2. Serialize on a common guarded company revision in a `document_company` journal (subject
   company UUID, JSON operation UUID). Read the revision before comparison and advance it with
   every match-affecting mutation. Recheck the revision and active parties, company, currency,
   target and receipt versions in the same governed transaction as claims, draft, file link,
   audit and receipt. Guard stage consumption there too. No duplicate claim when linking an
   existing target. Retry a losing insert from current state up to three times, then return
   retryable 409. Review-only receipts retain evidence without claiming an obligation. Recheck
   open reviews before creating a competing draft. External artifact staging can leave an orphan
   after rollback.

The company revision trades write throughput for a shared guard across competing paths. Keep
extraction, artifact I/O and match planning outside the short guarded commit. Bound concurrent
writes per company, back off on conflicts and allow independent companies to progress. For
archive imports, resolve canonical supplier groups and fetch indexed reference and content claims
in batches. Never rescan a company's history for each incoming file.

Build an indexed lookup of legacy records and open reviews in bounded batches before activation.
Use additional `document_lookup` FinanceDecision streams keyed by Environment, company and either
normalized supplier/reference, digest or supplier/date/currency/total. Append JSON entries with
required subject kind (invoice, expense or delivery), subject UUID, positive record version and
active boolean, plus nullable verified page bounds. Select the latest entry per subject in each
bucket through the existing compound journal index. Preserve historical collisions. Read all
matching pages, beyond the default 100 journal entries if needed. Refresh the lookup in each
guarded write and recheck live versions. Record bootstrap completion in the guarded company
stream with boolean `lookup_ready`, default false. Defer creation if coverage is incomplete.

### Business decision

Compare exact original bytes, segment, supplier group, buyer, printed reference, date, currency,
total and available lines and tax. Identical compatible evidence for one live target yields
`existing`. Changed scans, missing originals, weak matches on merchant/date/amount, incompatible
kinds, void records and historical ambiguity require review. Never auto-merge on amount or a
filename.

A new supplier invoice can create a vendor draft only for one verified supplier, the one matching
authorized buyer company, printed reference, valid date, currency, positive gross and complete
reconciled lines. Validate with `LineInput`, `InvoiceCreate` and Finance precision and rounding.
Map printed line totals with explicit basis and tax rate or use printed quantity and unit price
with explicit tax. Preserve cited amounts separately from calculations. A purchase order requires
Purchasing checks. Store the printed reference and segment in the existing invoice snapshot,
keeping the generated internal name separate.

A receipt can document a company purchase without creating a payable or employee debt. Keep
numberless references null. Initially route new receipts and personally addressed purchases to
review. A verified company receipt may link to a compatible existing vendor bill after
comparison. Otherwise defer for ordinary Finance reconciliation. Offer a separate expense draft
only with corroborated personal purchase evidence, a unique verified purchaser and active
employment in the company, authorized `people.read`, complete supplier, date, currency, amount
and original, and no competing obligation. A name alone is insufficient. Preserve nullable
`EmployeeExpense.supplier_reference` and arbitrate by content even where the existing expense key
includes the event. Unknown merchant, buyer or funding cannot by itself justify an expense. When
evidence cannot support either destination, defer and retain the original. Re-evaluate after a
permitted manual correction or target creation.

## Direct Finance review

Advertise v2 in `GET /api/finance/v1/ready/` only once compatible. Add an explicit Finance
dispatch prefix in `api/erp/main.py` for `/api/finance/v2/document-deliveries`, reusing the
authenticated Finance app and module guards. Deduplicate surfaces in OpenAPI generation. Extend
`api/erp/finance/delivery_routes.py` with these application-specific operations relative to
`/api/finance/v2/document-deliveries/`.

| Operation | Result |
| --- | --- |
| GET collection | Supply `review=true` for review and deferred items or both `target_kind` and `target_uid` for history. Optional `operating_company_uid` and zero-based `page_index`. Return `{contract, items, page_index, has_next}`. Select latest per receipt across versions, filter by permission and query, order by time descending then operation UUID and page by 25. |
| GET `{receipt_uid}/` | Current receipt with permitted candidates and actions recomputed. |
| GET `{receipt_uid}/original/?expected_version=N` | Authorized direct reviewer only. Require current version and confirmed evidence. Return verified original bytes as private, no-store attachment via authenticated application transport. Compare with the candidate's existing authorized invoice-file or employee-expense document download. Never return raw storage links. |
| POST `{receipt_uid}/decision/` | Append a guarded decision and return its receipt. |
| GET `operations/{request_uid}/` | Recover only the direct actor's authorized committed decision result. Refresh current receipt separately. |

Require an authenticated direct person with `finance.read` and company and target access. For
originals and decisions also require `finance.write` and `direct_approver`. Recheck `base.read`
for Directory comparisons. Readers and connectors get no actions. Redact invisible candidates and
sensitive differences before paging. Never disclose workflow or connector IDs, grant, uploader,
account, folder, artifact key, citations, original digest or private reason in direct JSON.

Every receipt returns the v2 `contract` string, `receipt_uid` UUID, integer `version` (zero allowed
only for preflight), `source_channel`, `source_display_name`, `operating_company_uid` UUID and
`operating_company_display_name`, `document_kind` (classification or null for unknown legacy
evidence), positive `segment`, nullable printed `reference`, and `summary` with nullable strings
`supplier_display_name`, `issue_date`, `currency`, `gross_total`. Include `status`, boolean
`original_confirmed`, UTC `occurred_at` (null before commit), `differences` as safe reason codes,
`candidates` as permitted `{target_kind, target_uid, version, display_name}` entries and
`actions` as an array.

The target triple `target_kind` (invoice or expense), `target_uid` UUID and positive
`target_version` is all present or all null. Include a required boolean `can_download_original`.
Recompute it for every projection, including old and closed receipts with empty actions. Require
direct reviewer authority, company and relevant target visibility, a confirmed accessible
descriptor and verified safe document scope. Return false for connectors, readers, missing
evidence and uncertain legacy coverage. Suppress link and separate when a reviewer cannot
inspect the source. Enforce the same rules again on download. Only the
submitting connector gets its `original_sha256` for verification.

When bytes are supplied, return `ready` on a valid preflight even if `differences` anticipates
human review. Only execution can persist a review. Revalidate on execution and return `created`
or `existing` for confirmed targets or `review` for unresolved evidence with verified bytes.
Missing bytes produce `pending_original`, persisted only on execution. Preflight never confirms
an original.

A decision requires a fresh UUID `request_uid`, positive `expected_version`, permitted `action`
and a private reason of 1–500 trimmed characters.

- `link` adds `target_kind`, `target_uid`, `expected_target_version` from an eligible candidate.
  Recheck compatibility, the submitted original and any existing original. Attach only to an
  eligible draft missing its file. Keep any earlier original intact and preserve a rescan on its
  own receipt. Return `linked`.
- `separate` uses only server-validated distinct terms and the same claims. Require an unused
  printed reference for a vendor bill. The verified expense case above allows null. No
  replacement reference input. Return `separate`.
- `defer` writes only the reason and next receipt version, returning `deferred` in the open
  queue.

Reject extra action fields. Return 403 for denied authority, 404 for unavailable or hidden
identities, 409 for stale state or conflicting reuse, 413 for excess bytes, 422 for invalid
evidence and 503 for unavailable storage. On a lost decision response recover by request UUID. If
unavailable, refresh permissions and replay the identical operation with that UUID. On conflict
reload before a new decision. Never disconnect accounts, stop unrelated sync, post, settle,
allocate, pay or create recurring rules through v2.

## Adoption, reversal and acceptance

Keep v1 JSON readable. Project `inbox` as email and `drive` as cloud storage in v2. Retain
original v1 recovery and decision behavior for legacy records, with only safe common actions
offered in v2. Isolate v2-origin streams from strict v1 projections. No DDL or history rewrite is
proposed. Deploy compatible readers and all guarded writers before advertising v2. Disable
negotiation first on rollback. Retain compatibility readers, claim guards, private artifacts and
history. Never revert to unguarded writers over live v2 claims.

The frontend handoff is MainSequenceCorp/Main-Sequence-ERP, proposed
`engineering/finance/cloud-document-review-adr.md`. Request relationship-map and form review for
many deliveries to one optional invoice or expense, pending evidence, sanitized labels and
restricted review. Link owner issues before implementation. Published contracts and integration
checks remain outstanding.

- Submit equivalent v2 evidence from a Google adapter and an independently
  implemented authorized adapter with the extraction library absent from Finance.
  Require the same business outcome and distinct delivery receipts. Reject raw
  engine results and unregistered bindings before any write.
- Race Drive v2 and Inbox v1 for the same A-104, EUR 120, one supplier and buyer, with complete
  reconciled terms and v1 automatic posting disabled. In either order expect two authorized
  receipts, one draft, one active original verified byte for byte and unchanged posting and
  payment counts. Drop the reply and recover it. Replay an overlap and expect no extra receipt. A
  different scan goes to review. Link it without replacing the first file. A subsequent A-105
  proceeds.
- Repeat against manual, merged-supplier, legacy duplicate, expense, cross-company and
  overlapping-page cases. Race two numberless originals and two separate decisions. Verify no
  invented reference, no inferred employee and no second obligation. Check deferred company
  purchases and later permitted links.
- Exercise stale binding and candidate, disabled workflow, forged channel, missing grant, hidden
  company, malformed citation, credit note, altered digest, oversized upload, unsupported codec,
  interrupted staging, expiry versus consumption and denied original download. Check zero
  unauthorized mutations and no private metadata exposure.
- Before adoption verify generated OpenAPI and readiness, isolated MetaTables SQLite races and
  recovery with the expected DataSource, artifact integrity and rollback, strict documentation
  and consuming browser behavior. These are future checks. This decision records source
  inspection only.

## Local implementation and dependency record

The change based on `0999a924c35e9530e08bbb645bd489c7a32039f5` implements
the [local wire contract](../../../docs/finance/api.md#drive-document-admission-v2).
This is an application-specific Finance history and review interface.
[MainSequenceCorp/GoogleConnector#16](https://github.com/MainSequenceCorp/GoogleConnector/issues/16)
owns the first producer. [MainSequenceCorp/Main-Sequence-ERP#17](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/17)
owns the relationship map, review page and browser coverage. The map should
show many deliveries per optional target, private original and evidence
references, and review without any invoice or expense. Shared connector
support is tracked by [MainSequenceCorp/ERPConnectorBase#3](https://github.com/MainSequenceCorp/ERPConnectorBase/issues/3).

- `document_contracts.py`, `document_media.py` and `document_parser.py` validate
  a single complete PDF or one PNG/JPEG against the supplied SHA-256 digest.
  The parser runs in a separate process with CPU, memory and elapsed-time
  limits. Verified objects stay under Finance retention. A metadata reference
  includes `artifact_uid` (UUID) and `sha256` (hex string). Private read-back
  precedes journal commit. No service endpoint, OAuth credential or storage URL
  appears in the business request.
- `Documents.admit` and `Documents.decide` in `document_admission.py` append
  `document_delivery_v2` operations through the existing FinanceDecision
  journal. The stable identity includes Environment, binding, installation,
  person, event and segment. Each version stores the immutable identity
  fingerprint, operation, scoped UUIDs, safe channel and label, segment,
  original digest and confirmation, evidence reference, status, safe difference
  codes and nullable original descriptor, target triple, accepted claim key
  and private reason reference. `document_retry_v2` points to a delivery
  subject and version. An equivalent previously accepted v1 Drive event
  recovers its original stream. Other historical disagreements return a
  conflict for inspection. Local unresolved v1 submissions retain their own
  schema on the wire and use `legacy_private_ref` for private terms in new
  journal versions. No migration rewrites historical rows.
- `document_matching.compare` uses current Finance records, original and
  supporting files, prior receipt metadata, supplier aliases, printed reference
  claims and content. `serialize_company` fences v1/v2 admissions and v2
  decisions. `delivery_guards` checks adjudicated v2 originals and references
  at manual bill, attachment, mail and expense writes. Contested admissions
  retry up to three times. Numberless and personally addressed submissions
  stay open for human review. New v2 submissions cannot create employee
  expenses. Link and defer on eligible v1 receipts advance the v1 stream.
- `document_workflow` in Settings controls negotiation. The shared authenticated
  dispatcher in `api/erp/main.py` routes the five direct endpoints to the same
  Finance module and exposes each route once in OpenAPI. The portal and
  connector are independent consumers. Rollback disables local negotiation and
  keeps readers and collision guards for existing references.

The pilot uses bounded comparisons against existing tables. The proposed
comprehensive historical index, coverage bootstrap, high-throughput archive
processing, hosted delegation/grant fences, larger-file staging, personal
purchase approval and production orphan reclamation remain outstanding.
Hosted v2 advertisement and intake remain disabled. [Finance verification](../verification.md)
records the successful 32-case SQLite run, the additional stale-candidate
and company-isolation case and the read-only browser handoff. The local
revision and verification status can be tracked on [#31](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/31).

## 2 January 2027 · Check the selected Drive company at admission

Local amendment for [ERP API #39](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/39)
and [GoogleConnector #19](https://github.com/MainSequenceCorp/GoogleConnector/issues/19).
The authenticated local Drive workflow made two ERP calls per selected-company
check. Admission resolved one person, then the picker resolved the same person
twice and read every active company and the default. The shared SDK authenticates
each request independently. Caching a grant across reads would miss revocation.

For a read on the Google Drive binding, add an optional single UUID header
`X-ERP-Operating-Company-Uid` to the existing `POST admission/`. In
`api/erp/user_preferences/main.py`, `connector_admission` checks the current
Environment, modules, installation, workflow, peer, actor, admin gate and
Finance permissions as before. Use the person returned by `_connector_actor`
both here and in `document_person`. The latter still checks the installation,
generation and channel before dispatch, including on replay. The combined
probe checks Base read access, the shared source and policy version, and
one scoped company by UUID. Return `operating_company_uid` only if active,
alongside the normal grant and optional v2 negotiation. Reject duplicate
or invalid headers and use on another operation or workflow. Missing or
archived companies fail closed. No grant survives this request.

For example, after selecting A from the existing picker, the connector sends
A on each protected read and checks the grant for that actor, including binding,
Environment, installation, generation and company before using the result.
An otherwise valid legacy peer omitting the field still requires the separate
picker check. A denial, timeout or mismatched echo stops the read. Retry from
fresh admission. Revoking the grant or archiving A must deny the next read.
The budget per successful local probe is one ERP request, one SDK bearer
verification, one active-person profile check, one binding admission and
one keyed Base read. The separate policy version check remains intentional.

No schema, migration, business relationship, posting rule or v2 payload
changes. Two source events with one complete identical bill must retain
two receipts and one draft after replay. Incomplete evidence must stay
independently reviewable with no booking. Test denial and recovery on
isolated SQLite and compare the old and combined operations on the same
authenticated setup. Roll back by omitting the optional header and checking
the picker for every protected read. Hosted v2 remains disabled.

Local verification on `8c703e4` plus the scoped changes and concurrent
MetaTables work passed. Median elapsed time across three authenticated
samples fell from 3.09 to 1.28 seconds. See [Finance verification](../verification.md)
for test counts, denial cases, rerun baseline and limits. Real Drive
and hosted verification remain separate. No release or deployment.
