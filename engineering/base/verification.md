# ERP Base local verification

## Namespace reset on 2 January 2027

With the 0.1.103 client, Base rebuilt 22 tables and one tracker on the verified
local SQLite DataSource. The second migration run retained their catalog UIDs.
Base setup populated four countries, five languages and four currencies.
Directory adoption passed through local CRM, including the Sales company and
Marketing contact workflows. Hosted grants and execution remain unverified.

## Original Base expansion

Date: 17 November 2026. Expansion step 1 only. Status: locally verified;
platform deployment and hosted frontend integration await explicit user approval.

The existing working trees were committed before Base implementation:
API `0925a31`, frontend `4b2fc26`. These commits include the local-first rule
and the platform approval gate. No push or release tag was created.

## Delivery evidence

| Gate | Evidence | Status |
| --- | --- | --- |
| API ADR | [ADR 0001](adr/0001-base-api-foundation.md), written before implementation; no Agent/MCP extension | Done |
| Independent backend | Thirteen Base models, explicit provider, own namespace/version table, Base-only entrypoint and module registration | Done |
| Local migration | Revision `0001` applied through local MetaTables; 14 active bindings including the version table; repeat application preserved data | Done locally |
| Local seed | Explicit stable-ID starter reference set and shared defaults; repeated seed added zero reference records | Done locally |
| Backend tests | `.venv/bin/pytest tests/erp/base -q`: **18 passed**, one upstream Starlette deprecation warning | Passed |
| Static checks | Ruff on Base service, API, migration, scripts, Job, tests and module registry | Passed |
| First API deployment | Loopback Uvicorn `api.erp.base.local:create_app`, port 38651, actual SDK sign-in and local SQLite | Verified locally |
| Companion frontend | Business Directory in the shared ERP app/guide artifact, actual local API browser flows, six SDK viewports, light/dark presets | Verified locally |
| CRM regression | Existing suite: **365 passed, 58 skipped**; skipped checks remain unverified | Passed with stated skips |
| Platform deployment | No hosted Base migration, resource release, active Base workflow, push or tag | Awaiting approval |
| Hosted frontend integration | Actual Command Center host, workload grants, Teams and production storage engine | Not performed |

## Runtime evidence and test boundary

The verified MetaTables runtime reported `local_mode: true`, `dialect: sqlite`,
active/ready initialization, no source error and local DataSource
`75b7fd29-3b1f-565d-be8d-a3a27d643de2`. Its catalog was initialized through
`0016_table_namespaces`. Base bindings use provider `src.erp.base:erp-base`
and namespace `erp-base`. Routine application access uses the governed
MetaTables SQL API, not a direct SQLite connection.

The previously running local service had stale identity state and returned 503.
It was restarted with the current installed client and existing SDK sign-in;
the existing database was preserved. Pending local catalog initialization was
applied before Base migrations. No remote fallback or fabricated identity was used.

Tests cover migration/seed repetition; ownership and import independence from
CRM; CRUD and fresh-process persistence; strict input schemas; stale updates;
audit atomicity; archive/restore and active-reference guards; country/subdivision
consistency; party kinds; operating-company cycles; private preferences;
permissions; immutable identities and unique codes; decimal rounding; concurrent
different allocation requests; concurrent retries of the same allocation;
loopback identity protection; disabled routes; non-local runtime rejection; and
portable SDK discovery/collection schemas with valid and invalid fixtures.

Service permission tests use explicit fixture actor IDs to test scoping. They
do not claim those fixture actors passed identity middleware. The local HTTP and
browser checks use actual SDK authentication. Python fixtures remove only their
own records; browser fixtures remain archived in the local Base namespace.

The frontend verifies person creation/edit, a stale edit caused by a real
concurrent API update, reload, archive/restore, relationship pickers,
affiliation/company creation, scoped number allocation and currency rounding.
Startup gating and manual retry are checked against a held or failed readiness
response followed by the real API. All actual resource lists return successfully.
The built 12-page guide passes desktop/mobile light/dark checks and Help round-trip.
Its production direct-open view correctly requires Command Center.

## Remaining gates and known limits

SQLite evidence does not establish production-engine concurrency or hosted
authorization. Before proposing platform delivery, validate the exact Base-only
workflow and migration Job, release identity/ownership, Teams, storage grants,
host origin and delegated API binding, and run appropriate production-engine
checks. Obtain explicit user approval before any action that can deploy.
No active Base workflow has been installed; the future migration Job entrypoint
exists but has not been run against the platform.

The starter reference data is intentionally small. The frontend currently uses
English labels and SDK fallback messages; language records do not provide
translations. This release has no hard delete, party merge, CRM extraction,
financial accounting, FX conversion, legal document issuance, new Agents or MCP.
Number-allocation retry is durable in the API; the frontend retains its request
UUID only while that editor remains mounted.

The other session's CRM migration/facade cleanup is separate work. Its edits
are neither rolled back nor included in the Base implementation commits.
Do not start step 2 while Base's hosted completion gates remain open.

## Projects companion contract extension (17 November 2026)

The authorized local expansion adds a public `kind=person|organization` filter
to Base party collections. Filtering occurs before count and pagination; invalid
resource/kind combinations return 422. The actual Projects assignment picker uses
this read contract. Tests include ordered mixed-kind data, HTTP validation, and
Base/Projects integration. The final ERP regression passed 512 tests, including
these checks. Base was restarted locally with CRM adoption enabled. No Base DDL
or revision changed; hosted release gates remain open. The user's subsequent
authorization of all local stages supersedes the historical step-2 sequencing
restriction above; it does not authorize platform deployment.

## Business entity merges (1 December 2026)

Applied Base revision `0003` over `0002` in a separate, verified local MetaTables
SQLite database. The shared developer database was preserved.

- Fifty-three Base and Finance integration tests passed. They cover both version
  checks, permission denial, competing merges, retained alternate names and
  references, one operating company per identity, unchanged invoice snapshots,
  allocation and Banking settlement across old and surviving UIDs, and a repeated
  mail import after the supplier merge.
- The desktop and touch browser checks passed against the shared ERP API with
  SDK sign-in. They exercised survivor selection and confirmation, stale
  recovery, search by both names, an old bookmark, and editing a saved address
  linked to the former UID.
- The frontend build, guide checks, relationship-map browser tests and strict
  API documentation build passed.

Production storage and hosted permissions still require deployment verification.

## Person email ownership (5 December 2026)

Verified Base migration `0004` in a disposable local MetaTables SQLite
DataSource. A synthetic collision between an active and an archived Person
blocked migration. The administrator's versioned cleanup removed only the
selected email and its label. The upgrade then preserved both Person IDs, a
linked affiliation, and the previous audit entries. The exact address lookup
returned the reviewed owner, including a Unicode case variant.

- The focused Base, Directory import, CRM adoption and documentation suite
  passed 41 tests. One optional CRM connector fence test requiring its own pilot
  fixture was skipped. Concurrent writes produced one successful owner and one
  email conflict. Tests also covered rollback, restore and authorized reassignment.
- Chrome verified full-email search, duplicate feedback, and saving the corrected
  draft without reloading. The built relationship map and People guide link
  passed on mobile and desktop. The frontend build and both documentation
  checks passed.
- The guarded claim and transfer statements compiled for PostgreSQL and SQLite.
  Transaction execution was verified on SQLite. Hosted migration and
  authorization remain unverified.

## Google Workspace directory intake (5 December 2026)

Base revision `0005` activated all 19 Base catalog bindings on disposable local
MetaTables SQLite DataSource `81cad4f2-e131-53e0-aea3-e7c9ebcdbd95`. The three
Workspace tables appeared in the first two results for two search phrases each.

- Four focused tests covered existing and archived Person reuse, email changes,
  a concurrent email claim, immutable operation replay, stale observations,
  enrollment scope, and company selection.
- The signed-in shared ERP API denied the company command without the configured
  peer token. With the verified peer it saved and replayed an enrollment, created
  and retrieved one Person, replayed the same import result, and inactivated the
  source link. The test cleaned up its scoped fixture.
- The Base and User Preferences regression passed all 74 tests across two runs.
  The all-module catalog readiness case passed after applying the remaining
  module migrations in dependency order on the same disposable source.
- The documentation build and guide validation passed. Chrome checked the full
  relationship map, both directions of the new Person link, the enrollment's
  company relationship, and the People guide on desktop and mobile.

Hosted migration, hosted workload admission, and PostgreSQL concurrency require
separate release verification.

## Workspace Employee registration (11 December 2026)

The Base and connector integration suites passed 51 tests on isolated local
SQLite, including the selected and default company paths, invalid company pins,
inactive identity recovery, stale observations, a disabled People module and a
lost Employee response after commit. A retry reused the original Employee with
one audit. The [People checks](../people/verification.md#workspace-employee-registration-11-december-2026)
cover the migration, workforce commands and employee screen. The strict API
documentation build and the desktop and mobile relationship map checks passed.

The live Google Directory import on the local ERP checked six accounts. The
five active Person links were unchanged. The inactive link previously had no
Person and now points to a visible, unarchived Person. The roster used the
ERP default and Shared defaults had no company. ERP reported five blocked
registrations and zero pending retries, with no Directory errors. The Employees
page and API both showed zero records.

After the administrator approved the shared company, we saved it in Shared
defaults and left the Workspace company selection blank. The next live sync
checked six accounts and registered five Employees under the shared company.
A second sync reported five already registered and zero created. Both runs
retained the same inactive Person and reported zero blockers and pending
retries. We opened that Person in Business Directory and verified that the
record remained unarchived with no Employee. The company-filtered People API
and Employees page both showed five active records. On the verified local
DataSource, the five Employee IDs and versions were unchanged after replay
and there were exactly five Employee creation audits.

## 13 December 2026 · Supplier decisions

With the saved local DataSource verified against ready SQLite, applied
Base 0006 after the authorized recovery snapshot. The shared local API
reported Base 0006 and Finance 0012. Read-only checks on the two original
October supplier bills received in November and the equal bank debit
returned separate legal and observed parties. Both observations were
provisional. The account-level projection showed one amount suggestion
and no verified mapping. No alias, party, policy, document or payment
was changed in these checks. Two of the 13 November debits held the
same fallback party with no counterparty name, fingerprint, legal ID or
verified Banking creation receipt. Confirmed the live Directory read
returned unassigned_merchant=true and can_configure=false for this party
and its Banking observation. A third unnamed debit did have a verified
creation receipt and remained provisional. Positive corrections, competing claims and
rollback were not executed on the live source. Hosted behavior remains
unverified.

## 13 December 2026 · Independent legal verification and registration

MainSequenceCorp/MainSequenceERPAPI#18 and #19. Verified the expected local
SQLite scope and active SDK identity. No issuer authority keys were configured.
The published validator endpoint returned `authority_unavailable` and an empty
supported list. Both October invoices received in November continued to show
a provisional issuer with `independent_evidence_missing`. Their source evidence
was complete. The equal booked debit kept its separate merchant. No identifiers
were sent to external services. No identity was created or approved. Real
positive issuer validation and revocation, contested claims and concurrent
first arrivals remain unverified without an approved authority and records.

## Merchant alias verification · 13 December 2026

API #22 on local main based on `011dce0` with the existing supplier-resolution
and Finance working tree. Verified the configured ERP DataSource on ready,
active local SQLite. The merchant-alias suite plus the booked-credit regression
passed 11 checks. The HTTP fixture used a synthetic debit with a provisional
party, a second observation without a party, and an unpaid draft. It covered
scope changes, a shared placeholder, partial text, direct-person enforcement,
a competing write, replay, revocation and rejection of a stale payment
suggestion. The booking and draft remained unchanged. The strict guide built.

A read-only check on the reported debit returned the same exact merchant and
scope through Directory and Finance. No live confirmation, provider replay
or deployment. The separate approval-plan suite failed collection because its
existing `plan_posting` import is missing.

## Live scoped alias readback · 13 December 2026

MainSequenceCorp/MainSequenceERPAPI#22, local main `2243e26` plus working
changes. The earlier real process lacked the two alias resources. A guarded
refresh on the same pinned SQLite source exposed both under Finance with
Directory journal 0006. Before the UI action, the saved debit returned
one unconfirmed card merchant at version zero. After operator confirmation
through the authorized ERP UI, the movement, Directory party list and
settlement decision agreed on one verified alias at version one and the
same legal supplier. Neither bill was posted. No new party or payment was
requested by the API verification. Supplier approval and identity attestation
versions remain distinct. The checks did not submit a second debit, revoke
the live alias, run fixtures or change any other records.

## Direct original coordination · 30 December 2026

[MainSequenceCorp/MainSequenceERPAPI#32](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/32)
on local main based on `baeb408`. The [decision](adr/0003-direct-document-intake.md)
and [operator guide](../../docs/base/index.md) cover the implementation.
The broker's published client contract links [ERP #19](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/19).

The signed-in local SDK verified active, ready SQLite and DataSource
`998b7669-0507-53ae-8cb6-9b6924da5706` in a disposable directory before
mutations. Applied the existing Base, Settings, People and Finance providers,
then Base 0007. Read back the catalog on that exact source and repeated
migration and seed checks. Fixtures used only synthetic data and private
temporary files. The following bounded runs passed with one Starlette test
client deprecation warning each.

* 60 passed in 160.26s across `tests/erp/base/test_local_base.py`,
  `test_party_merge.py`, `test_person_emails.py`, `test_workspace_directory.py`
  and `tests/erp/finance/test_document_admission.py`, `test_deliveries.py`,
  `test_invoice_files.py`.
* 10 passed in 59.28s for `tests/erp/base/test_documents.py` and
  `tests/erp/finance/test_document_admission.py::test_direct_intake_never_reprocesses_drive`.
  This repeats one Finance case after final duplicate handling. The two
  runs cover 69 unique cases. Commands used `.venv/bin/python -m pytest -q`
  with the selections above and `--tb=short -o faulthandler_timeout=90`.
  Checks include an eight-day receipt loss, old worker lease, switched run,
  revision 7 completing after 8, denied object and stale digest, automatic
  drain, conflicting retry, storage corruption, metadata privacy and a
  confirmed Drive arrival between registration and sync.

Seven synthetic request and response types validated against the independent
[HTTP v1 schema at di-v0.1.4](https://github.com/MainSequenceCorp/DocumentIntelligence-backend/blob/7c6c713/docs/contracts/openapi-v1.json).
These were Document, Head, Capabilities, AcceptedVersion, PageOf_History_,
RunStatus and Result. Inspection of the newer clean service checkout at
`c2fa302` is separate from the release. No external service code executed.

A temporary guarded loopback adapter restricted the Google test peer to its
synthetic aliases and one known PDF. Real Settings and Finance routes returned
ready at version zero, review at version one, the same receipt on replay and
both recovery reads, one review and unchanged Finance counts. A separate
signed-in readback verified original bytes. The ERP owner confirmed desktop
and phone readback of that synthetic receipt and original. A second adapter
allowed only the synthetic company and small PNG requests through the actual
Base routes. On both viewports the ERP owner reproduced a lost response,
recovered one document, synced and replaced with identical bytes. Two total
synthetic dispatches, one per viewport. Both temporary adapters shut down.

Changed-file Ruff, strict root and Base MkDocs builds and Git whitespace checks
passed. The Base build used `docs/base` as its docs directory. DocumentIntelligence
HTTP, Artifact descriptions and signed downloads used local test peers.
The evidence covers no live extraction, provider, hosted grants, PostgreSQL
concurrency, production cleanup, scheduler, push or deployment.
