# ERP Base maintenance

Expansion step 1 implements the shared business foundation. Its API decision is
[ADR 0001](adr/0001-base-api-foundation.md); evidence and remaining release gates
are in [verification](verification.md). The user has now authorized CRM extraction as step 2 locally, under its separate API ADR.

## Ownership

| Concern | Base-owned location |
| --- | --- |
| Thirteen storage models and independent metadata | `src/erp/base/metatables/` |
| Migration provider and frozen revisions | `src/erp/base/migrations/` |
| Typed inputs, commands, seeding and governed persistence | `src/erp/base/` |
| HTTP routes and existing platform identity integration | `api/erp/base/` |
| Explicit local setup and future migration Job entrypoint | `scripts/erp/base/`, `jobs/erp/base/` |
| Inactive API workflow with its own release tag | [Base workflow candidate](deployment/base-api.yaml.example) |
| Local integration tests and pinned SDK contract fixtures | `tests/erp/base/` |
| Technical module registration only | `src/erp/modules.py` |

Base owns eleven editable resources plus immutable number allocations and audit
events. Its provider is `src.erp.base.migrations:migration`, namespace `erp-base`,
table prefix `erp_base__`, and version table `erp_base__alembic_version`.
Do not import CRM, add Base tables to another module's metadata, modify an applied
revision, or create tables at startup. Subsequent schema changes require a new
Base revision and an updated readiness expectation.

Business Directory is the user-facing module in the companion repository under
`src/erp/base/`, `docs/base/` and `documentation/base/`. It shares one ERP static
site, root build and main left navigation with CRM and future modules. Its
editor consumes API input schemas and capabilities;
its types and forms do not own storage. No Agent or MCP surface is introduced.

## Local setup and first run

Use the existing SDK sign-in. From this repository, in separate terminals where
the command remains running:

```bash
.venv/bin/metatables serve --local --no-open-browser
.venv/bin/metatables --local runtime status
```

If the runtime explicitly reports pending local initialization, run
`.venv/bin/metatables --local runtime initialize`, then inspect status again.
Require `local_mode: true`, SQLite, ready bootstrap and the expected local
DataSource before any writes. The setup command repeats those checks and fails
closed; it never switches to hosted discovery.

```bash
.venv/bin/python -m scripts.erp.base.setup_local
.venv/bin/python -m uvicorn api.erp.base.local:create_app --factory --host 127.0.0.1 --port 38651
```

Setup applies only Base's provider and explicitly seeds shared defaults and a
small starter set: four countries, five languages and four currencies. It
preserves existing operator edits. It does not migrate or seed CRM. The local
launcher verifies the existing SDK identity and rejects external origins,
non-loopback callers and supplied identity headers. Never expose it publicly.

From the companion frontend repository with Node 24, run `npm run dev`.
The application listens on `http://127.0.0.1:5175/` and proxies Base requests to
port 38651. CRM uses its separate local API on port 38641. The one root
`npm run build` artifact contains both modules and their user guides; Business
Directory help is at `/docs/directory/`. Follow the companion engineering guide.

## API use and integrity

The prefix is `/api/base/v1/`; interactive OpenAPI is available at `/docs` on
the local API port. `ready/` verifies catalog ownership and initialized defaults;
`catalog/` publishes editable schemas and permission-derived capabilities.

| Resource | Responsibility |
| --- | --- |
| `parties` | People and organizations, contact details, preferred language |
| `affiliations` | Dated person-to-organization relationships and roles |
| `addresses` | Party addresses with country/subdivision consistency |
| `operating-companies` | Organization-backed operating entities and acyclic hierarchy |
| `countries`, `subdivisions`, `languages`, `currencies` | Managed reference definitions; currency precision and rounding |
| `settings` | One shared defaults record |
| `preferences` | One private preferences record for the verified requester |
| `number-sequences` | Configured number allocation, optionally scoped to an operating company |

Every resource has list, discovery, detail, create and full update routes.
The model's read-only `display_name` property supplies the label in record
responses. It defaults to `name`. To compose a label from more fields, override
the property on the owning model and use mapped fields already present in the authorized
row. For example, a currency model could return `f"{self.name} ({self.code})"`.
Updates require `expected_version`; archive/restore use separate POST commands.
Defaults and preferences cannot be archived. Codes, party kind, a company's
party and a sequence's company are immutable. Parent hierarchies are bounded to
16 levels. Archived or incompatible references cannot be attached. Archival of
a referenced record fails atomically while active dependents require it.

`POST number-sequences/{uid}/allocate/` accepts `request_uid` and
`expected_version`. Persist/reuse the same request UUID after an uncertain
response; concurrent retries return the original allocation once committed.
A different actor or sequence cannot reuse that request. Only allocation can
advance the counter. Numbering does not issue documents or promise gapless legal
numbering. `POST currencies/{uid}/round/` takes a decimal string `amount`.
No FX conversion or Finance behavior belongs here.

Readers manage only their own preferences; writers also manage parties,
affiliations and addresses and allocate numbers. Administrators manage reference
data, companies, defaults and sequence configuration and read `audit/` by record
UUID. Future hosted grants use existing platform Teams through
`BASE_READER_TEAM_UIDS`, `BASE_WRITER_TEAM_UIDS` and `BASE_ADMIN_TEAM_UIDS`.
Application permissions and workload storage grants must both be verified before
a platform release. The local developer receives Base capabilities only after
SDK identity verification.

Storage commands use parameterized SQLAlchemy compiled through MetaTables.
Writes, version/reference guards and audit are atomic. Audit stores changed
field names, actor, time and version, not a second copy of personal values.

`POST /api/base/v1/parties/{uid}/merge/` requires Base write access and accepts
`target_uid`, `expected_version` (source) and `expected_target_version`. Both
records must be active business entities. The response is the survivor.
The merge keeps the survivor’s contact details, records an audit event on each
record and retains the former identity and name in Base. A stale record or a
pair representing separate operating companies returns 409. Merged records
cannot be restored independently.

Party detail and collection results expose read-only `alternate_names`.
Search matches current and alternate names before pagination. A detail
request using a merged UID returns the current survivor and adds
`resolved_from_uid` with the requested UID. References can keep their stored
UUID. The merge leaves historical document snapshots and source evidence intact.

## Person email ownership

Base revision `0004` reserves each full address for one Person in the ERP
Environment, including across operating companies. It trims surrounding
whitespace and uses Unicode case folding. A Person can keep several different
addresses. Business entity inboxes do not participate. Conflicting create, edit
and import commands return HTTP 409 with `person_email_conflict` on Base and
Directory connector routes. Aborted claims leave the Person and audit unchanged.

`GET /api/base/v1/people/by-email/?email=<address>` requires `base.read` and
returns the active Person's standard Directory record or HTTP 404. Pass the
complete address as a URL-encoded query parameter. Archive reserves the
address, and restore keeps every address still owned by that Person.

A Directory administrator with `base.configure` can transfer an address
using `POST /api/base/v1/parties/{archived_uid}/email-reassignment/` with
`email`, `target_uid`, `expected_version` (source) and
`expected_target_version`. The source must be archived and the target active.
The response is the updated target. Both versions and audit histories advance
in the same transaction, and both Person IDs and their references are preserved.

### Prepare an existing Environment

While Base revision `0003` is active, pause Directory writes including
connector and adopted CRM writes. Run the preflight as a Directory administrator
with governed access to the selected DataSource. Use `--local` for verified
local SQLite or replace it with `--environment-uid "$ERP_ENVIRONMENT_UID"` for
the approved hosted Environment.

```bash
.venv/bin/python -m scripts.erp.base.person_emails \
  --local --source-uid "$ERP_DATA_SOURCE_UID" report
```

The report contains personal data. Each collision lists its normalized address,
the affected Person IDs, their current versions and archive states. For each
collision, verify the intended owner and use the explicit cleanup command.

```bash
.venv/bin/python -m scripts.erp.base.person_emails \
  --local --source-uid "$ERP_DATA_SOURCE_UID" remove-duplicate \
  --email "$ADDRESS" --keep-uid "$KEEP_PERSON_UID" --keep-version "$KEEP_VERSION" \
  --remove-uid "$REMOVE_PERSON_UID" --remove-version "$REMOVE_VERSION"
```

The cleanup removes only the reviewed address and its label from the selected
Person, checks that the keeper still has it, and records the change in Base
audit history. If a reviewed record has changed, obtain a fresh report. When
CRM has been adopted, run the command with `CRM_BASE_ADOPTION=1` so linked
contact projections are updated in the same transaction. Resume writes after
the report is empty, the normal migration has completed and the new ERP API
is ready. The migration stops on unreviewed collisions and preserves all Person
records.

## Verification and release discipline

```bash
.venv/bin/pytest tests/erp/base -q
.venv/bin/ruff check src/erp/base api/erp/base scripts/erp/base jobs/erp/base tests/erp/base src/erp/modules.py
```

Tests use the real, initialized local MetaTables API and verify its runtime
before migrations and writes. Python fixtures delete only their own explicit
test IDs through governed commands. Browser fixtures remain archived locally.
Do not replace this evidence with mocked authentication or remote fixtures.

No Base declaration is installed under `.mainsequence/workflows/`. A future
Base-only workflow must pair its API with its own migration Job and select only
Base release tags. The companion repository retains one shared ERP artifact and
workflow, released with an ERP UI tag only when its code/configuration changes.
Prepare and validate that exact release and production-engine behavior before
requesting user approval. No triggering push, tag, hosted migration or platform
deployment is permitted until explicitly approved. Local verification does not
close the hosted integration gate. The subsequent user instruction authorizes step 2 locally only.


After CRM adoption is activated, launch Base with `CRM_BASE_ADOPTION=1` and
use the CRM `scripts.erp.crm.serve_local_with_base` launcher with the reviewed
source UUID. The [step-2 local procedure](../../docs/crm/delivery/base-adoption.md)
supersedes the independent step-1 launch commands for that activated source.

## Projects integration: person selection

Public Base collection/HTTP reads now accept optional `kind=person|organization`
for parties. Filtering occurs before count and pagination; other resources reject
kind with 422. Projects assignee lookup consumes this owner read contract without
foreign table access. Existing calls, identity scope and migrations are unchanged.
The later user instruction authorizes the remaining local sequence; hosted gates
remain open. Tests/evidence for this extension are recorded in Projects verification.
