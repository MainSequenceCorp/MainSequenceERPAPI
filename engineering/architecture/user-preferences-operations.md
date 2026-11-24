# User Preferences operations

User Preferences owns ERP module activation and private sidebar choices. Base
supplies Business Directory and its Settings destinations in every ERP session.
The [ADR](adr/0001-user-preferences-and-module-activation.md) defines the
dependency model, ownership and access rules.

## Local setup

Start `metatables serve --local` with the installed client and existing SDK
sign-in. Check `metatables --local runtime status` for ready SQLite and the
reviewed local DataSource. Set `erp_source` to that exact UID. Set
`erp_provisioned` to the comma-separated keys with compatible schemas,
including `base`. For a new scope, set `erp_initial_optional` to the reviewed
initial selection. An empty selection keeps only Base active.

```bash
export ERP_USER_PREFERENCES_DATA_SOURCE_UID="$erp_source"
export ERP_USER_PREFERENCES_PROVISIONED_MODULES="$erp_provisioned"
.venv/bin/python -c 'from jobs.erp.crm.migrate import main; main(local=True)'
.venv/bin/python -m scripts.erp.base.setup_local
.venv/bin/python -m scripts.erp.user_preferences.setup_local \
  --source-uid "$erp_source" --provisioned "$erp_provisioned" \
  --active "$erp_initial_optional"
.venv/bin/uvicorn api.erp.local:create_app --factory --host 127.0.0.1 --port 38641
```

The coordinator applies the reviewed module providers and User Preferences.
Prepare any module reference data before activating that module. Policy setup
initializes a new scope once and preserves an existing selection.
For CRM adoption, complete reconciliation and set `CRM_BASE_ADOPTION=1` in the
ERP API process. Set `ERP_USER_PREFERENCES_LOCAL_SCOPE_UID` before setup and
launch only to use a separate local policy scope. The default scope is the
verified local DataSource UID.

Start the frontend with `npm run dev`. Internal ERP API paths proxy to port
38641 by default. Set `ERP_LOCAL_API_ORIGIN` when using a different loopback
port. The Google connector and Tau use their own listeners.

## Publish connectors at runtime

User Preferences owns the Environment catalog, activation and audit. The ERP API workload needs read access to verify the publishing branch, JobRun and active release in the same Environment. An administrator uses the installation switch in **Settings → Connectors**. Configure opens the eligible site. See the [ERP connector contract](https://github.com/MainSequenceCorp/MainSequenceERPAPI/blob/main/docs/crm/api/connector-contract.md) for the implemented routes and the [connector authoring guide](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/build-a-connector.md) for the deployment job.

## Manage ERP workflow bindings

The catalog's site, MCP, and Agent approvals govern their exposure in ERP.
Business workflow bindings have their own administrator write path. Read the
active binding revision through `GET /api/erp/v1/connector-registry/` and use
`PUT /api/erp/v1/connector-bindings/{key}/` to set the release and supported
workflows for one registered connector. Supply `expected_revision`, `release_uid`,
and `workflows`, plus `workflow_settings` for any per-workflow `admin_only` or
`placement` settings. For a new revision, a stale expected revision requires a
fresh read. An empty workflow list retires that connector's bindings.

For local testing, supply a trusted loopback target per release through
`ERP_CONNECTOR_LOCAL_TARGETS`. The JSON map is keyed by release UID and
each entry contains `origin` and the optional server-only `token`. Supply
the same release-to-origin mapping to the ERP frontend dev server.
The existing Google local origin and peer token settings remain usable
for the matching release. Hosted invocation uses the validated
Main Sequence ResourceRelease and its workload identity.

Bind a workflow before enabling it. Settings toggles the derived binding through
`PUT /api/erp/v1/integrations/{key}/`, with `active`,
`expected_version` and `request_uid`. This uses the same policy version
and admission lock as CRM writes. The connector verifies eligibility and
binding generation through `POST /api/erp/v1/integrations/{key}/admission/`.
Retired targets retain close-only authorization for existing grant fences.

## BankingConnectors local registration

The ERP local launcher's checkout fixture names the Banking project. The local publisher registers its site in the selected Environment. Finance owns the canonical accounts, matching, allocations and accounting writes. The provider setup and fixtures live in [Banking account setup](https://github.com/MainSequenceCorp/BankingConnectors/blob/main/docs/setup.md).

For the cross-repository Finance test, set `ERP_BANKING_CONNECTOR_PROJECT` to the Banking checkout and run `python -m pytest tests/erp/finance/test_banking_pilot_live.py`. The test uses isolated SQLite and synthetic transactions from a loopback Distyra fixture.

## Local verification

The previous whole-catalog registry path was verified on ready local SQLite.
The shared ERP API and GoogleConnector ran as separate local processes
with real Main Sequence identity and a Google protocol fixture. The suite
covered runtime publication, workflow retirement and reactivation, Contacts
import, Calendar review, Gmail publication and selected-thread sync, and
disconnect during a concurrent write. A separate loopback connector was
registered through the same catalog. Desktop and mobile browser fixtures
verified Settings, per-workflow activation and release-target routing.

Revision `0001` was applied and catalog metadata synchronized on ready SQLite,
DataSource `75b7fd29-3b1f-565d-be8d-a3a27d643de2`. Repeat setup preserved
the saved policy. The signed-in loopback API reported 14 ready module bindings.

- The full ERP backend regression passed 518 tests with 58 skipped.
- Focused settings tests exercised private persistence, initial activation,
  dependency checks, stale versions, replay, and rollback of a write whose
  policy version became stale. They used an isolated scope on real local SQLite.
- The signed-in browser verified Base-only navigation, the existing Base Settings
  entries, both new screens, and Manufacturing's dependency preview. Another
  run verified saved hiding, authorized hidden links, a second tab after
  deactivation, and denial at both the Sales API and Finance's Sales handoff.
  The temporary changes were restored.
- The CRM and Business Directory browser test verified adopted identity creation,
  bidirectional edits and conflict handling. Its owned fixture was archived.
- Frontend unit checks, app and guide build, theme audit, and all 84 built guide
  pages passed. The controlled Settings browser matrix used both themes and
  desktop and mobile layouts.

## Hosted release preparation

The shared ERP release runs the `migrate-crm` coordinator before the FastAPI
resource. Configure the approved DataSource and provisioned module list for both
workloads in the exact Environment. The site binds the existing `crm` release
through `VITE_ERP_FASTAPI_RELEASE_UID`. Use the existing release and Team
permissions for business access. The [shared API ADR](adr/0005-single-erp-api-deployment.md)
covers privilege review and rollout approval. Before opening the site, a
verified administrator provisions and checks Base defaults and the required
reference data. The migration Job applies the schema, and Base readiness
requires its singleton settings record.

During the connector catalog cutover, suspend writes to the legacy registry
publisher before User Preferences revision `0005` imports the active
installations. Check that the old active revision stayed fixed through the
read-path switch, then compare the imported installation UIDs and site
approvals before releasing the connector workflows. If a legacy revision
changed during the cutover, reconcile the affected approval before exposing
the new catalog.

After migration, an authorized administrator uses the authenticated
`/api/erp/v1/modules/` management route to read version `0`, preflights the
reviewed optional set, then saves that set with `expected_version: 0` and a
request UID. This creates version `1` without restarting business modules.
The site bootstrap becomes ready after initialization and can then open
**Settings → Modules** for subsequent changes.

User Preferences owns the private `erp-user-preferences` namespace. Business
admission needs `data_viewer` on `erp-module-policy` and `data_writer` on the
separate `erp-module-admission` lock namespace. Review the shared workload's
grants separately from verified caller capabilities, including how private
preferences and policy writes are isolated. Prove concurrent writes and
activation ordering on the production engine before exposing activation.
Recover using compatible guarded releases and retain the Base adoption projector.
