# Finance local verification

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
