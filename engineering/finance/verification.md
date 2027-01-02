# Finance local verification

## Drive admission v2 pilot

29 December 2026 · [MainSequenceERPAPI#31](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/31),
local `main` based on `0999a924c35e9530e08bbb645bd489c7a32039f5`.
See [ADR 0015](adr/0015-document-admission-v2.md) and
[the API contract](../../docs/finance/api.md#drive-document-admission-v2).

### Verified scope

The shared database required system migrations and was left untouched.
The API checkout used its own ignored `.local/di-finance` configuration, storage
directory and local server. Runtime status showed local mode, active, ready SQLite
with DataSource `b07cb47e-24a5-5568-87b9-7fb461af6e05`. The installed SDK
verified the local identity. Existing Base, Settings, Finance and People migration
providers ran only on this disposable database.

- The six-file selection passed uninterrupted, **32 passed in 181.32 seconds**.
  An additional focused test passed in 4.85 seconds. All 33 cases have passing
  results. Both runs emitted one Starlette warning about AnyIO's deprecated
  BlockingPortal import.
- The eleven v2 cases exercised signed-in loopback admission and recovery,
  reader and connector denial, conflicting requests, stale candidate versions,
  a v1/v2 mixed-actor race, manual and expense collisions, scan linking,
  separate and deferred decisions, a migrated event, PDF and image integrity,
  a tampered private payload, lost-response recovery and journal inspection.
  Three concurrent deliveries produced one draft and three receipts without
  another payment, posting, allocation or expense. The additional test
  confirmed a different operating company could not use the invoice as a link
  target and a stale candidate could not advance the receipt.
- The synthetic numberless PDF in `tests/erp/finance/contracts/drive-admission-v2.json`
  is a static wire sample from the untracked GoogleConnector fixture over
  `4b9accc4f2274fe9e39417421c406b735d2a7b79`. The Finance parser verified its
  digest and page count. The local test substitutes the fixture actor and company
  before admission. This exercises no provider or cross-checkout code.
- Combined application OpenAPI includes five review paths and both v1 and v2
  `contract` discriminator mappings for requests and receipts. Ruff checks
  on the new modules and test, whitespace checks and strict MkDocs builds
  for the root and Finance docs passed.
- A separate local fixture captured authenticated Finance responses for a
  synthetic Drive receipt without a number and a single vendor draft with
  two Gmail deliveries and one Drive delivery. A temporary GET-only loopback
  server exposed just those snapshots and safe readiness fields. The
  [frontend owner](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/17)
  reported that desktop and phone browser read-back, original download
  and three-entry history after reload passed. The snapshot exposed no
  credentials, identity headers or mutation routes.
- Hosted negotiation remains disabled. No hosted artifact, hosted authorization,
  live Drive or extraction service verification is claimed.

### Reproduction

Use a verified local DataSource, matching `FINANCE_LOCAL_SOURCE_UID` and
`ERP_USER_PREFERENCES_TEST_SOURCE_UID`, the four providers above and Base seed
data. Fixture executions used `METATABLES_LOCAL_STORAGE_DIR` under the temporary
API checkout directory and the real signed-in SDK session.

```bash
.venv/bin/python -m pytest -q tests/erp/finance/test_document_admission.py \
  tests/erp/finance/test_deliveries.py tests/erp/finance/test_invoice_files.py \
  tests/erp/finance/test_employee_expenses.py tests/erp/finance/test_employee_expense_import.py \
  tests/erp/finance/test_mail_import.py --tb=short -o faulthandler_timeout=90
.venv/bin/python -m pytest -q \
  tests/erp/finance/test_document_admission.py::test_company_isolation_and_stale_candidate --tb=short
```

The first command now includes the supplemental test, which was added after
the 32-case selection was collected. The second runs that check on its own.

An earlier attempt lacked the People provider. A later combined run stalled
after 22 cases, and a fresh SDK import independently reproduced a desktop
keyring wait. The successful combined rerun used a freshly initialized
isolated SQLite file and a responsive developer session. No credential or
authentication changes were needed.

## General accounting 0013

26 December 2026 · MainSequenceERPAPI `922f588` and Main-Sequence-ERP
`4d10e8b` at start, `6b61753` at final check, with pre-existing edits and local changes. See [ADR 0014](adr/0014-general-accounting.md)
and [the HTTP contract](../../docs/finance/api.md#general-accounting).

Two dedicated local MetaTables services ran with isolated storage roots, local
mode, ready and active SQLite, verified storage paths and matching expected
DataSource IDs. Requests used the signed-in SDK user. The shared development
services and hosted data were outside these checks.

| Check | Observed result |
|---|---|
| In-place upgrade | Installed Finance 0012, created a synthetic invoice, posted and voided it, then applied 0013. Read back six signed lines, twelve company accounts and one linked reversal. |
| Empty source | Installed Base 0006 and Finance 0013 independently. Verified the chart, transactions, reports and optional module paths. |
| Local API suites | 138 distinct cases passed across separate runs. Finance 117, Inventory 7, Purchasing 7 and Manufacturing 7. Collected the same selection to check coverage. Reran the three initially skipped admission cases with their verified test scope. |
| Browser | The companion `accounting.live.mjs` ran Chrome against the ERP shell, shared authenticated ERP API and private SQLite. Account creation, 120 bill, reviewed 105/15 split, source navigation, 37.25 manual journal and reversal persisted after reload. Phone trial balance, ledger, aging and integrity views passed. Service read-back confirmed three headers and three bill lines. |
| Quality | Strict MkDocs builds for the repository configuration and separately for `docs/finance`. Ruff checks on new Python files, targeted syntax and import checks on touched existing files, and whitespace checks passed. |

The eight cases in `tests/erp/finance/test_accounting.py` include stale settings,
repeated accounts and operations, unauthorized writes, an earlier reversal date,
an inclusive lock, a changed draft, tax split, opening totals, comparison,
allocation and undo, control differences, bank scope and cleared mappings.
Product clearing and return variance are checked with either the receipt or bill first.
The approval, mail and Banking fixtures exercise the current versioned authority
checks. They simulate external enrollment, identity or historical observations
where needed. There was no live provider transaction.

### Merged release checks

On 28 December 2026 the owner authorized publication to both main branches and deployment for hosted testing. The candidate builds on API `2a71ef5` and frontend `02e579e`. Both workflow files passed Main Sequence validation for Production.

The shared migration coordinator ran in local mode with the full 14-module workflow selection and User Preferences on an isolated SQLite source. Finance reached 0013 and People reached 0002. The readiness check verified all provisioned module bindings. The CRM bootstrap test now checks SQLite positional binds as well as PostgreSQL named binds. The MCP and REST parity check passed with CRM disabled.

Chrome exercised the merged frontend and shared API on the isolated source. Port 39650 was occupied, so the two test runners used 39658 in temporary copies with the same loopback and source checks. The store confirmed three entries and a posted bill after the browser verified the split, manual entry, reversal and reports. Both strict API documentation builds passed.

The previous Production migration attempt for `a4b065f` reported a temporary authentication failure. Read-only preflight verified the configured hosted source and the serving API. The approved workflow must prepare the candidate image, run the migration Job and promote the API before the matching frontend ships. Verify the serving revision and the Finance accounting contract separately from local results.

### Reproduction

1. Use a disposable source. Verify the exact local storage path, active ready
   SQLite and matching source before applying migrations or creating fixtures.
   Apply each selected module provider. Use the same verified source in the
   module-local source settings. Seed Base and the local module policy.
2. Set `ERP_USER_PREFERENCES_TEST_SOURCE_UID` to that verified test source for
   admission cases. Use an isolated artifact directory. Run the following
   selection in small suites to avoid concurrent fixture changes.

```bash
.venv/bin/python -m pytest -q -rs tests/erp/finance \
  --ignore=tests/erp/finance/test_banking_pilot_live.py \
  --ignore=tests/erp/finance/test_saved_debit_contract_live.py \
  tests/erp/inventory/test_local_inventory.py \
  tests/erp/purchasing/test_local_purchasing.py \
  tests/erp/manufacturing/test_local_manufacturing.py
```

3. Use Node 24, Chrome and the companion site's Playwright installation.
   Serve `api.erp.local:create_app` on loopback port 39650 with the same
   private source and authenticated user. From the API checkout run the
   following with `ERP_FRONTEND` pointing to the verified companion checkout.

```bash
ACCOUNTING_TEST_API=http://127.0.0.1:39650 \
  .venv/bin/python -m tests.erp.finance.run_accounting_browser "${ERP_FRONTEND:?}"
```

The runner checks readiness before creating a disposable company and bill.
It cleans up its own fixtures. Stop the test servers after verification. The
live banking pilot and saved-debit contract scripts, hosted migration, release,
external submissions and load testing were excluded. Reporting scans journal
history in memory for each snapshot. Verify capacity separately before using
large books.

## Original Finance verification

17 November 2026. Source review preceded API ADR and development. Local verification
uses actual MetaTables Local SQLite, ready/active, exact DataSource
`75b7fd29-3b1f-565d-be8d-a3a27d643de2`, existing SDK identity and governed statements.
No client database engine or hosted mutation fallback was introduced.

## Runtime and migration evidence

Finance has six owned tables, its own namespace and Alembic provider/version table,
revision 0001. The official scaffold and revision were reviewed and formatted before
local application. Repeat upgrade preserves other module version bindings; a fresh
process reads saved Finance data. Core Finance imports no CRM, Catalog or Sales
package and requires only Base. Sales integration is lazy and optional.

Local Finance API runs on 38681 and Vite's `/api/finance` proxy reaches it. Readiness
checks the applied revision, source and Base bindings; the local identity wrapper
rejects forged identity and foreign origins. Hosted entrypoint remains `main.py`.
The inactive workflow example is outside platform discovery and is not approved
or platform-validated. It selects only `-finance` tags and its own migration job.

## Executed checks

Initial 25 Finance/Sales tests passed. The browser then found a missing Payment
import in the newly added allocation labels; it was fixed before completion.
The new long-history fixture initially exceeded the SDK statement limit and used
a wrong creator field; fixture batching/field names were corrected. Owned fixture
cleanup runs even after failure. Final full ERP regression: **504 passed**, no skips, 41 existing deprecation
warnings in 111.28 seconds. Log: `/tmp/erp-finance-regression.log`. This includes
all 13 Finance scenarios and the 13 Sales scenarios.

Real browser creation, exact tax totals, concurrent edit conflict and reload,
dirty-navigation protection, immutable posted terms, partial/full allocations,
reversal, voiding and the confirmed Sales order → invoice link passed. Six SDK
viewports in light/dark modes passed. Independent frontend transport was verified
with CRM/Sales/Catalog browser requests blocked; Finance's owner integration still
runs behind its own API. Held/failed readiness and explicit Retry passed.

Frontend nine unit files, TypeScript, combined Vite/Docusaurus build, theme audit,
all 50 guides and strict backend MkDocs build passed. All built guide pages were
checked on desktop/mobile in both themes, with shared General then Modules,
cross-module links, Settings, keyboard Documentation link, new-tab behavior and
dirty-form guards. Existing CRM/Directory/Settings navigation/history passed.

The extended real browser run also passed older-allocation pagination and reversal,
and a real committed payment with its response deliberately dropped. **Check saved
record** recovered the original UUID; the mutation ran exactly once. All owned
fixtures were removed after each run. Ruff and diff whitespace checks pass.

## Reproduction and limitations

Use `docs/finance/delivery.md` for source verification, migration and API launch.
Set both FINANCE_LOCAL_SOURCE_UID and SALES_LOCAL_SOURCE_UID to the exact source
above. Run `python -m pytest tests/erp/finance tests/erp/sales -q` in the API venv.
The full ERP suite additionally needs the existing local PostgreSQL test binaries
and libraries described in Sales verification for older CRM compatibility tests.
New Finance mutations use MetaTables Local SQLite.

Run `python -m tests.erp.finance.run_browser --frontend <paired-frontend-root>`
with Node 24 and Playwright available. The frontend evidence index lists commands
for startup, docs and existing navigation. Browser fixtures are scoped to owned
UUIDs; historical allocation fixtures are clearly seeded local data.

This is a bounded operational subledger, not full OpenERP Accounting parity.
Simple explicit tax, company currency, fixed account roles and one full invoice
per order are deliberate adaptations. General ledger configuration, localization,
statutory reporting, FX, bank execution, credit notes and partial order billing
remain future Finance work in the source mapping. SQLite checks do not establish
production-engine locking or legal/accounting sufficiency. Hosted access, Teams,
workload grants, production engine, exact release binding and deployment remain
unverified and require separate user approval. No push, release tag, hosted
migration, active workflow or platform deployment occurred.

## Gmail employee expense drafts

Finance revision `0008` was applied to the verified isolated MetaTables
SQLite test DataSource. Focused local tests exercised a personally billed
invoice with verified Person evidence and an expense with the Person link
pending. Both retained the original attachment and returned the same expense
and document on replay. The existing original attachment, replacement and
removal tests passed.

A concurrent delivery test linked two source events to one draft and rejected
changed bytes on replay. Finance HTTP tests verified paginated lookup, original
download, versioned Person correction, and lookup of existing employment in
the same company. They also verified access denial and that correcting the
Person leaves the printed buyer and original document intact. The strict
Finance API documentation build passed. The local Finance suite passed 38
tests. The delegated receiver test passed separately with the isolated policy
fixture configured. The optional live Banking pilot was outside this run. The
new list and discovery responses passed the existing Command Center schema
checks.

On 12 December 2026 the authorized GoogleConnector rechecked an existing review
for Anthropic invoice I9G0OPSO-0008 from the real November Gmail mailbox. The
connector initialized the legacy Finance Inbox enrollment with the eligible
ERP shared default. The delegated operation saved the €180 draft under Main
Sequence GmbH and confirmed the selected original. The Finance download
returned the same 33,611-byte PDF and SHA-256 confirmed by the connector. The
first recheck kept the Person link pending. We verified the printed Bill To
email against the active Employee and used the versioned Finance correction
to link that Employee without changing the printed buyer or the attachment.
The expense and its original download were checked in the local ERP on
desktop and phone.

## Vendor bills without a due date (12 December 2026)

Finance revision `0009` applied over `0008` on a disposable MetaTables SQLite
DataSource. A previously dated, posted bill kept its date, original PDF, lines,
posting entries and payment allocation. The PostgreSQL migration SQL compiled
with the customer-invoice due-date constraint.

The focused Finance, Purchasing and Banking suite passed 38 tests. A
company-addressed PDF with an automatic-charge notice created an unpaid draft,
retained its exact SHA-256 and returned the same record on replay. The receiver
test also confirmed that no payment was created. Separate checks covered
unresolved line prices, invalid dates, and settlement of an undated posted
bill through Banking.

Chrome found the imported draft in Finance, displayed a blank due date,
downloaded the exact PDF, and saved a later due date while preserving the
attachment. The full Finance browser regression, desktop and mobile
relationship-map checks, frontend build and strict API documentation build
passed. The migration and issue-specific write tests ran in local SQLite.

## Local issue checks, 13 December 2026

Working tree based on 011dce0, including pre-existing changes for #6,
#10 and #11. The API checkout's own MetaTables server was started in
local mode on port 28541 using the dedicated api-issues-20261213 catalog.
Before writing, the test runner verified ready SQLite, the database path in
that catalog and DataSource ed5bca3e-1cec-5fae-8919-b76a021da410.
Base starter data, synthetic companies, documents and bank movements were
used. No customer data or real provider transactions were involved.

Finance advanced to 0011 on the first upgrade. An immediate repeat returned
0011 with no changes. The other verified revisions included Catalog 0002,
People 0002 and Settings 0009. The Finance posting policy was unset outside
of the individual test overrides.

### Local results

- 95 pytest cases passed across Finance, Purchasing mail, Settings, People
  and Base. They cover document and Workspace roster paths and
  optional due dates. The tests used the repository's virtual environment.
- 61 CRM and MCP tests passed, including affiliation history, caller identity
  checks, deployment workflow and documentation checks.
- All four expense tests passed again with the two-way duplicate guard.
  A vendor invoice using the same original could only post after reversal.
  Once posted, it then blocked the expense from being claimed again.
- Seven additional local Purchasing cases passed. In total 163 distinct
  tests passed across the three runs, with four repeats. The seven
  warnings concerned deprecated Starlette and FastAPI interfaces.
- Targeted Ruff checks, git diff --check and strict MkDocs builds for
  Finance and the main documentation passed. The local 0.1.6 mail wheel
  previously built offline and passed both legacy and printed-amount
  projections in an isolated interpreter. The release was verified separately.

### Issue evidence

- #12 covered mixed and amount-only lines, gross tax, discounts, precision
  review and replay preserving the original PDF.
- #13 covered the manual default, late enablement, missing authority,
  missing posting capability, date or amount limits, tax review and
  eligible opt-in posting. A draft stayed out of bank matching until
  authorized posting. Posting alone left the invoice unpaid.
- #14 covered company and individual funding, permission denial, partial
  reimbursement, stale versions, conflicting retries, reversal, balanced
  journal entries and original download. The intake matches only a single
  active organization with the exact supplier name and matching tax ID if
  supplied. An ambiguous match leaves the supplier unlinked.
- #15 used synthetic Google and Banking peers for toggle, replacement,
  rollback, replay, binding revision checks and the old commit guard.
  Unpinned legacy clients retain v1 behavior for same-release updates.

The dedicated server was stopped. The live Banking pilot was excluded. Production Finance policy and
account mappings still need owner approval. Real Google and Banking
jobs, hosted caller counts, linked UI changes and releases remain outside
the local verification.

## Private package release, 13 December 2026

[erp-mail-contracts 0.1.6](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.6)
is available to authorized consumers of MainSequenceCorp/MainSequenceERPAPI#12.
The dependent producer is tracked in MainSequenceCorp/GoogleConnector#6.
The package tag points at standalone snapshot
`ff5da8c839ac59f8da1544dfde47ebdceafa126b`. This contains the 26 Python
modules from the wheel as ordinary files, including the resolved owner
schemas, and the package build metadata. The main branch stayed at
`011dce0611ece8e3b1829492ea8b74062f3e7d62`. No application was deployed.

The API repository checks passed 26 tests and a strict documentation build.
A fresh private release download matched SHA256SUMS and provenance.json.
The verified SHA-256 of `erp_mail_contracts-0.1.6-py3-none-any.whl` is
`b3e978e314cbac3c3eb5b7aa044c34c85fcbfb59cdc662493d40362d152c5959`.
Isolated imports from that download confirmed version 0.1.6, amount and
basis, buyer email, invoice upload, mailbox-company input and expense
original fields. This package check does not establish a provider run.

## Local receiver startup, 13 December 2026

The active November service uses the previously configured local source,
distinct from the older example and the isolated issue fixture. The runtime
was verified through SDK 9.0.44 and MetaTables 0.1.83 with the current
saved ERP source independently confirmed before either migration. The
SQLite runtime on loopback port 38645 was ready. The owner confirmed a
recovery snapshot. The Finance provider advanced from 0009 through 0010
to 0011. Settings advanced from 0008 to 0009. Both provider bindings
matched the expected source after upgrade. No policy or module was enabled.

The project launcher on loopback port 38640 used the existing service
settings. Health, authenticated bootstrap, Finance readiness and OpenAPI
all returned 200. Base, Finance, People and Purchasing were provisioned,
active and accessible. The Finance source matched Base. Two API schema
models advertised line_amount and amount_basis. This startup check is
separate from Gmail retrieval and bank reconciliation.

One November employee expense had a retained reference but a 404 on
original download. The previous replay handler required the file to exist.
See ADR 0007 for the guarded, create-only recovery on an authorized
duplicate mail event. No separate write endpoint was added.

The live Gmail replay restored the November original through the mail
endpoint. Browser and API verification confirmed the original digest
and unchanged expense version, employee and company. Recovery of this
file did not post the expense or authorize any payment.

## 13 December 2026 · Approvals and recurring debits

Verified ready local SQLite at the configured scope after the private
recovery snapshot. Applied Finance 0012 and Base 0006. Bootstrap and
readiness checks passed on the actual local service. The two
October vendor bills imported in November remained drafts at version 2.
At the first decision readback both showed manual policy version 0 and
required a source proof refresh. The current actor had a nonempty label
distinct from the UID. Read the stored original files and confirmed both
digests. The larger invoice had a single line without a quantity, and
the smaller one had four lines with quantities. All five retained net
amounts, no unit price, zero tax and no discount.

Both proof preflights initially returned `buyer_company`. Each original
showed a contact line followed by the organization name in the billing
block. The exact printed organization name matched the linked Directory
party and uniquely resolved to the stored operating company. After the
connector selected that line, both live preflights accepted the buyer
and invoice terms. Both receipt-guarded commits returned `already_exists`
with `proof_status=confirmed`. Independent posting-decision reads showed
`evidence_status=system_recheck`, `evidence_complete=true` and
`proof_version=1` for each bill. Both remained version 2 drafts under
manual policy version 0, with no postings.

Across two bank accounts the ledger contained 15 unmatched movements.
One debit was booked in December. November alone contained 14 movements.
All 13 debits had a party reference, including two using the same fallback
party. After checking original merchant evidence and creation receipts,
the Finance decision endpoint returned 11 supplier_unverified, two
unassigned_merchant and one not_eligible_debit credit. All were ineligible
and lacked a structured reference. The two placeholder decisions also
returned can_configure=false. The debit with the same amount as one bill
had one draft candidate and a different provisional merchant. Recurring
approval was disabled at version zero. The optional advisory schema is
confined to the read-only eligibility operation.

Both strict documentation builds, runtime lint and formatting for the
new modules passed. In-memory compilation covered 587 runtime Python
files. The 51 imports referencing new approval and identity modules all
resolved. Two older uncommitted tests still assume an environment-based
approval. One imports the removed plan_posting helper. They were not
modified or run under the no-simulation verification instruction.

Only the connector refreshed the two source proofs. No tests with synthetic
data or simulated providers ran. Activation, positive posting, correction,
advisory acceptance, competing settlement, replay of an actual payment and
reversal require separately authorized evidence. No financial or policy
changes were performed for verification. Hosted deployment is unverified.

## 13 December 2026 · Independent source receipts and late posting

MainSequenceCorp/MainSequenceERPAPI#19, #20 and #21. The guarded local
restart retained Base 0006, Finance 0012 and the same verified SQLite scope.
Readiness and bootstrap returned HTTP 200. The served schema advertised
444 paths, including both typed source receipts and the bounded posting
continuation command. An authorized read of the pending admission predicate
found zero drafts. Both real vendor bills remained version 2 under manual
policy version 0 with `system_recheck`, `automatic_at_receipt=false` and
`continuation_reason=explicit_recheck_required`. The unresolved equal debit
reported missing trusted reference, `supplier_unverified` and no eligibility.
The bank-side observation was missing at version 0. No posted bill qualified.
The account policy remained disabled at version 0 with source evidence off.

The API verification used existing records, no synthetic inputs or provider
simulations. No approval, posting, assignment or payment was made during
these checks. No independent authority or positive pair was available.
Successful issuer acquisition, approved posting in both arrival orders,
positive source corroboration, concurrent allocation, revocation and
reversal remain unverified. No hosted rollout occurred.

## Saved debit proposal · 13 December 2026

MainSequenceCorp/MainSequenceERPAPI#22 and #23 on local main `2243e26`
plus working changes. Verified active SDK identity, ready local SQLite,
matching configured Environment and DataSource, Base 0006 and Finance
0012. Served 446 paths on the authorized local API. No new migration.
An operator confirmed a single account alias in the ERP UI. Repeated
readback returned the same verified alias at version one, one equal
draft at version two, `posting_required`, no automatic eligibility,
no proposal digest, no allocation and no payment. The other draft was
not proposed. Both retained their full balances and manual posting policy.

With `ERP_VERIFY_FINANCE_SOURCE_SHA256` set to the expected source digest,
`.venv/bin/python -I -B tests/erp/finance/test_saved_debit_contract_live.py -v`
passed both opt-in GET-only checks against the running service. These
covered 14 retained debits across all dates, including 13 from November,
plus the served schema for the five-field Banking status. The connector
owns actual authenticated peer verification. No operator credentials were
used on its behalf. Both strict MkDocs builds, targeted Ruff and
`git diff --check` passed. In-memory compilation covered 594 Python
modules and 152 imports from approval, identity and review modules.

No simulated inputs, payment, posting, enrollment changes or test writes.
A second real matching observation, both arrival orders, positive posted
proposal, stale or concurrent confirmation, payment recovery and reversal
remain unexecuted. They require authorized records and actions. There was
no publication or hosted rollout.


## 15 December 2026 · Vendor bill collection instructions

Local main `2243e26` plus existing uncommitted changes and
[ADR 0009](adr/0009-bill-collection-method.md). The branch broker
returned 409 during issue preparation. The draft below records the
dependency pending confirmed issue numbers. No issue or release URL is
claimed for the candidate.

The default SQLite catalog passed runtime checks but lacked current Base
and Settings bindings for this checkout. The fixture setup ran its existing
Finance upgrade before that mismatch surfaced. No real invoice was changed.
The focused verification used the API checkout's dedicated issue catalog on
loopback 28541, ready local SQLite DataSource
`ed5bca3e-1cec-5fae-8919-b76a021da410`. The current Base 0006 provider
was applied there and the Finance fixtures verified 0012. The SDK used
the saved identity. The dedicated service was stopped after testing.

* 37 selected local checks passed together, then an extra signed-in legacy
  draft PUT test passed, for 38 different passing cases. They cover
  `test_collection_methods.py`, the Settings mail receiver, invoice files,
  amount-line replay, selected Finance pagination, posting, allocation,
  concurrency and mail review tests, plus Purchasing bill intake.
  Omission retains method, source, citation and original. A generic PUT
  containing `collection_method: null` returns 422. Only a separate
  authorized, versioned correction can clear the method.
* A wider run also selected the pre-existing untracked
  `test_approval_plans.py`. Collection failed because it imports the retired
  `plan_posting` function. That unrelated test was excluded above. No claim
  is made about the complete Finance suite.
* Targeted Ruff, whitespace checks and strict Finance and root MkDocs builds
  passed. The isolated 0.1.7 wheel contains all 27 Python files from this
  checkout, with SHA-256
  `f1e656b23b5613cc9eb3bba3c159b8fb62a15f5265e8da58f148c64931a89056`.
  Separate isolated interpreters validated a wire 1 command serialized by
  the saved 0.1.6 wheel with its previously verified checksum, identical
  legacy serialization, and a cited automatic charge with 0.1.7.
* Read-only requests to the existing signed-in loopback API on 38640
  returned 200 for Finance readiness (local 0012) and OpenAPI. Its schema
  did not expose the new collection method route. It was never restarted.
  The new routes ran inside the local fixture application only. No live mail,
  actual document repair, PostgreSQL locking, hosted rollout, consumer
  integration or package publication was exercised.

### Draft issue · Preserve invoice collection methods separately from payment confirmation

An incoming vendor bill states “The amount will be charged automatically.”
The existing signed-in synthetic Finance receiver test previously retained
only the file and unpaid bill. The 0.1.6 projection has no collection field.
Reproduce with that fixture and compare vendor list and detail. Require the
cited instruction alongside unchanged unpaid status and no payment or posting.
Test omitted and contradictory terms, denial, stale versions, repeated
delivery, manual clear, backfill, partial payment, reversal and void.
Finance owns this contract and the independent decision journal under
ADR 0009. Keep the issue open until the release and acceptance checks.

The following dependency requests await issue publication.

* MainSequenceCorp/GoogleConnector should adopt the private 0.1.7 wheel
  after receiver verification. Emit only explicit vendor instructions at
  `/record/collection_method` with literal citations. Check omission,
  conflicting statements and unchanged settlement on a synthetic round trip.
* MainSequenceCorp/Main-Sequence-ERP should review the map, invoice list,
  detail, form and guide. Show collection and actual payment separately,
  preserve omitted terms and verify unknown, corrected, partial and voided
  states in the browser. Confirm each dependency through its own issue.


### Read-only audit and private release · 15 December 2026

A subsequent check of the default local source confirmed Finance 0012 and
four new table registrations at 08:24:09 UTC during the initial fixture
attempt. These covered invoice document history, employee expenses and
their sources, and the decision journal. The starting revision was not
recorded. All 18 Finance business tables contained zero rows. The
08:23–08:25 UTC interval had no new Base parties, companies, Base audit or
Settings module activation events. Both test setups stopped before creating
fixture records. No reversal or further migration was attempted there.

[Issue #24](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24)
was subsequently opened. The approved
[private 0.1.7 package](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.7)
points to parentless commit `b7c02a3c75319d6617a33d55fb337f53ed66c8ac`.
The source tree contains 27 ordinary Python modules and the build metadata.
Its wheel digest matches the candidate above. Fresh downloads of the
wheel, SHA256SUMS and provenance.json matched the release asset hashes.
An isolated installation verified all 27 module checksums, omission on wire
1, vendor-only scope, all five values and required citations. All 16
standalone field and contract tests passed again. Remote main stayed at
`011dce0611ece8e3b1829492ea8b74062f3e7d62`.

The [issue comment](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24#issuecomment-7731685750)
documents the compatibility check tested against both OpenAPI schemas.
The running loopback service reported wire 1 without the property. The
local candidate returned the nullable enum and correction operation.
The package release changed no application branch or deployment.

## 21 December 2026 · Independent document and statement evidence

Local main `2243e26` plus uncommitted changes, Finance schema 0012 and
erp-mail-contracts 0.1.7 wire 1. See [ADR 0010](adr/0010-document-admission.md)
and [ADR 0011](adr/0011-statement-evidence.md). Tests used this checkout's
virtual environment, the local SDK identity and synthetic records. Before
any mutation, checked a dedicated private MetaTables local runtime, ready
active bootstrap, SQLite dialect, exact SQLite path and matching isolated
DataSource for Base, Finance and Settings. The Google tests registered local
fixture bindings. The Banking tests supplied an approved binding fixture
while exercising HTTP identity, token checks and module guards.

* An initial selected regression run passed 43 tests, with one warning.
  It included the original three document and two statement cases, mail
  imports, bill collection methods, expense and original handling, bank
  registrations, posting and allocation regression, and Settings identity.
* After the picker additions, a focused Drive run passed two cases. A
  subsequent five-case run passed the manual and supplier edge cases plus
  the complete three-case statement suite. The scope and evidence are
  recorded on [API #26](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/26)
  and [API #27](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/27).
* The expanded repeat passed the six document tests, including a changed
  expense segment. The private runtime then became unresponsive during a
  repeated statement operation. Its background search worker reported a
  SQLite lock. The SDK request for runtime context expired. Shutting down
  this isolated server interrupted dependent fixture checks. The final
  repeat reported 25 passed, one failed, 22 errors and one warning. A
  separate restart stalled before readiness and was stopped. Repeat the
  full selection on a fresh isolated local runtime before release.
* The combined ERP OpenAPI schema verified ten new HTTP operations and
  typed success responses. Ruff for affected Python files, git diff
  whitespace checks and both strict MkDocs builds passed.

No Google, Drive or bank provider was exercised. The race ran with manual
posting policy. Concurrent hosted database transactions, a live automatic
posting policy, deployed connector authentication, frontend map, forms and
browser behavior remain unverified here. No push, release, migration of an
existing shared source or platform deployment was performed. Both issues
remain open.

### Fresh isolated rerun before the local main commit

The SDK identity became available later the same day. Recreated a separate
private SQLite runtime and checked bootstrap readiness, its exact file and
the expected DataSource before seeding Base or applying the Finance and
Settings fixtures. The test process loaded a tracked application bundle
from the Git index in this repository. This excludes unstaged feature work.
The index parent was `227c27c`, whose only changes since `2243e26` were
repository instructions and templates.

The 47-case rerun passed with two warnings, including all six document tests, all three
statement tests and the prior replay interruption. It also covered the
legacy mail receiver, bill terms, expense forwarding, original-file access,
booked credit registration, allocation, reversal, precision, permissions
and Settings binding checks. Five additional printed amount checks passed with one warning.
The combined schema verified all ten typed responses. Ruff passed for the
45 staged Python files. Both strict Markdown documentation builds and
the staged whitespace check passed.

The isolated rerun resolves the earlier local regression gap. Existing
connector grants, authenticator credentials and other workspaces were
never imported. The deployment and real-provider checks remain outstanding.

## Reviewed CSV and JSON exports · 26 December 2026

[API #28](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/28)
extends the reviewed statement contract with `finance.export-intake@v1`.
Tested local changes against main f527291. The dedicated API test bundle
was built from 1,010 tracked files and the seven relevant Python changes.
Only the new route and readiness edits from the two mixed API files were
included. Verified the distinct private MetaTables SQLite file, bootstrap
readiness and expected DataSource before installing isolated Base, Settings
and Finance fixtures. Finance remains at revision 0012.

Eleven tests passed together with two warnings. The selection comprised
`tests/erp/finance/test_exports.py`, `test_statements.py` and the two
`test_bank_charges.py` cases for booked credit without payment and
duplicate correction with schedule enrollment. The initial expanded run
compared the entire account across writes. The version guard legitimately
advances intake_version on each movement. The corrected assertion checks
that exact increment and compares every other field unchanged.

Checks covered accepted CSV and nested JSON citations, malformed paths,
redacted errors, missing permissions, wrong company, stale mapping, request
recovery, changed ordinals, simultaneous retries, distinct equal purchases,
both feed orders, candidate visibility, paged statement compatibility,
review choices, card repayments and a reversing entry. A bank account
rejected a repayment. No new payment, allocation, grant or mapping followed
the row admissions. The assembled ERP OpenAPI verified the three new
responses, ten prior responses and the existing page requirement. Ruff,
both strict documentation builds and whitespace checks passed.

A temporary Finance app allowed scoped GETs only. API readback confirmed
two CSV purchases, a held JSON overlap with two candidates, a JSON refund
and a distinct paged repayment. A write, a wrong account and an unlisted
route were denied. The app was stopped after consumer readback. The handoff
and versioned example are in [the issue](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/28#issuecomment-8095322891).
Banking owns original parsing and model consent. No real files, model call,
live payment, remote push or platform deployment was exercised here.

## Card repayment reconciliation · 26 December 2026

[API #29](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/29)
on local main 6029e75 plus task changes. Verified independent, private,
ready MetaTables local SQLite files and the expected DataSource before
fixture setup. The clean candidate combined tracked inputs and the transfer
changes only. It excluded pre-existing edits, including an additional
vendor eligibility HTTP route. The checks exercise the underlying eligibility
function and the existing settlement-decision route on the clean candidate.
The working checkout also rejected that additional supplier eligibility
request on the protected debit. A mismatched-company fixture was corrected
to use a real second synthetic company and restore a typed date.

Six focused cases in `tests/erp/finance/test_card_repayments.py` and four
prior tests passed. The latter cover distinct statement occurrences,
export, statement and feed overlap, enrollment, and an ordinary booked
credit. Checked two same-value provider debits without an upload role, one
card credit, scoped peer status and scheduled enrollment, rejected automatic
settlement without independent approval before matching, protections after
matching, direct-person permissions, malformed requests, wrong scope,
fee and reversal exclusions, conflict races, recovery, undo and relinking.
A provider credit received before the statement retained its original
evidence digest and one canonical movement after classification.

The assembled ERP OpenAPI verified all five new responses and thirteen
prior response types. Required version fields, Ruff, both strict Markdown
builds and whitespace checks passed. The separate
[synthetic browser fixture](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/29#issuecomment-8096794611)
served the ERP consumer. After three confirmations and three undos the
same three movements remained unmatched with versions 1, 7 and 7. There
were six immutable decisions, three source observations, two mappings and
one grant fence. Invoice, expense, payment, allocation and posting counts
remained zero. The fixture and its dedicated runtime were stopped. No real
record or provider was used for these tests. No push or deployment.

## 30 December 2026 · Issues 33, 34 and 36

Local working tree on 6651474. Verified an isolated, ready SQLite runtime
and pinned DataSource before creation, tests and cleanup. The Finance and
User Preferences sweep returned 172 passes, four skips and four initial
failures. Reruns passed after preparing Catalog, the full module readiness
fixture and an explicit Directory policy scope, and separating an overlapping
test that counted every invoice in the database. The live Banking and
saved debit suites require separate environments and were skipped.
The scoped HTTP test uses test-only registration and a loopback target.
The synthetic release mismatch test does not connect to a hosted processor.
The shared API route registry requires plain owner signatures. Route-level
HTTP checks retain direct admission without adding owner dependencies.

Run `tests/erp/finance/test_review.py`, `tests/erp/finance/test_scoped_http.py`
and `tests/erp/user_preferences/test_review_access.py` on the same verified
test DataSource. Use an isolated company, set PEOPLE_LOCAL_SOURCE_UID for
the cross-module test, and keep count-based suites sequential. To exercise
the extended Chrome test, enable People and Finance in the shared local
API and set ACCOUNTING_TEST_PRIVATE=1 on the existing test runner above.
Use the journal's UTC date in fixtures around midnight.

The final extended Chrome run passed against the shared API with both local
working trees. Independent store reads confirmed four journal entries,
the original bill postings, remaining asset cost of 60, two agreement
revisions and the restricted component. The runner cleaned up its fixtures.
The authenticated route tests passed after the shared registration change.
No external processor, hosted migration or release was exercised.

## 2 January 2027 · Drive admission and replay (#39)

The [ADR 0015 amendment](adr/0015-document-admission-v2.md)
was exercised against the shared ERP application using TestClient, local
SDK sign-in and the same verified disposable SQLite DataSource throughout.
Base, Finance and User Preferences were at ns0001. The working tree on
`8c703e4` included separate MetaTables 0.1.103 changes and Main Sequence SDK
9.0.58. These measurements do not establish release performance.

Each sample started after one warm-up grant and checked the same active
test company under a single Drive binding. The baseline called admission
then the full picker. The combined read requested the company and v2
negotiation together. Three consecutive samples per path yielded the
following timings and counts per selection.

| Check | Before | Combined |
| --- | --- | --- |
| Seconds | 3.092, 3.101, 3.065 | 1.319, 1.242, 1.280 |
| ERP requests and independent bearer checks | 2 | 1 |
| Active-person lookups in SDK dependency logs | 3 | 1 |
| Integration permission checks | 2 | 1 |
| Policy version rechecks against the Base source | 1 | 1 |
| Company access | All active pages plus default | One scoped lookup |

The middleware verifies the bearer separately on every request. Its
verification count follows from the shared app's zero-cache configuration.
The active-person counts above exclude that work. No Google or model
calls were involved. The isolated rerun database used a different local
DataSource. Before handoff, authenticated admission and the selected-company
probe succeeded with zero invoices, expenses, payments, allocations,
journal entries, journal lines and Finance decisions.

The focused SQLite tests cover legacy admission, scoped selection, forged
actor, absent peer, archived and missing companies, duplicate headers,
revocation, stale generation and cross-company denial. Two Drive events
with identical original and evidence under one installation yielded
two distinct receipts and one draft bill after replay with both the same
and fresh operation IDs. Without a document number the pair remained
independently reviewable with no target. Neither case added payments,
expenses, allocations or postings. See `test_distinct_drive_events_same_digest_and_replay`
and `test_drive_company_admission` in `tests/erp/finance/test_document_admission.py`.

The first run passed 25 tests across the v2 file, the Drive-only picker
and the existing hosted-identity fixtures. The second passed 16 across
the full v1 delivery suite and hosted-identity fixtures including a new
Finance role and organization case. Together they cover 31 distinct cases.
The hosted tests simulate assertions locally. Both runs reported the
Starlette TestClient deprecation warning. Ruff and both strict MkDocs
builds passed. The loopback server advertised Finance v2 and the new
header in OpenAPI. No hosted provider, live delivery or rollout is
verified by these checks.
