# ERP Base local verification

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
