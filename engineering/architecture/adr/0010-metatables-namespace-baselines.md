# ADR 0010 · ERP baselines for schema-based MetaTables

2 January 2027 · Implemented and tested locally on API revision 8c703e45.
Hosted rollout remains gated on the matching MetaTables service.

## Decision and scope

Keep the existing shared TimescaleDB DataSource. The owner authorized retiring
only the ERP provider tables and their revision trackers. Do not initialize a
database or migrate other owners' data. The old 61 revisions remain unchanged
under each module's `migrations/versions` for historical inspection. Each of the
15 providers instead reads `migrations/baselines/<namespace>`. Revision `ns0001`
starts at base. A pre-existing head must fail, never be stamped or downgraded.
Keep the provider objects, registration order, API routes and frontend identities.
The CRM package key remains `src.crm`.

MetaTables [ADR 0042](https://github.com/MainSequenceCorp/MetaTables/blob/28185f9617e6a9429fb8f0a9cb9c8337dbaf064a/docs/adr/api/0042-a-namespace-is-a-database-schema.md)
requires one physical namespace per model. Keep the 15 module schemas and
separate `erp_module_policy` and `erp_module_admission`. User Preferences owns
the last two as well as its private schema. Business workloads require policy
read and admission write access without access to personal preferences.
Verify the roles of the actual branch before hosting. The existing module
authorization and verified caller still govern mutations.

## Storage contract

All 142 current models keep their catalog identifiers, business primary keys,
column contracts, uniqueness, lifecycle, scope and relationships. Model
declarations and the baseline in each module are the exact field and constraint
specifications. Each has an explicit local name, one namespace, a row
description, a concept and labels. Revision tables remain framework-owned.
There is no new business entity, column or caller privilege. Newly registered
tables receive new catalog UIDs. Do not reuse stale cached bindings or grant
them access by prefix. Keep Auto Ontology settings intact. Verify integration availability and
actual imports separately after provider finalization.

For example `erp_sales.order` locates `erp_sales.sales_order`. Readiness
matches the active logical relation, migration owner and revision on the
verified DataSource, rejecting duplicates and partial bindings. A governed
Sales command reads `erp_module_policy.environment_module_activation` and
coordinates with `erp_module_admission.module_admission_lock` under existing
permissions. A disabled module rejects the write. A successful command commits
the order, its lines and audit atomically. Reconcile a lost response by reading
the order before retrying. The frontend keeps the same sales concept and guide.

Preserve Base before Finance and the bank account's owning company. Create
CRM's campaign entry-step key after the step table on PostgreSQL. Preserve the
SQLite exception, OAuth checks, prompt byte limit and conditional index
semantics. A blank installation initializes CRM settings, the default Sales
pipeline and its six stages once. Reference seeds and authorized module
selection are independent operations. A second upgrade must retain data and
catalog UIDs. No old rows are restored by this migration.

## Rollout and recovery

Prove both dialects offline and exercise the real local SQLite runner in an
existing verified scratch runtime. Test denial for the wrong source, schema,
head and workload. Verify all 142 declared concepts after finalization. Use
only the approved hosted deployment job after the service accepts the new
contract. On failure keep affected modules unavailable, reconcile committed
objects and fix forward. An older image cannot recover retired data. Verify
non-ERP bindings independently. Check the frontend graph in both directions,
saved CRM discovery, role boundaries and actual ontology imports before release.


## Implementation and evidence on 2 January 2027

The local lock and export select MetaTables 0.1.103 and Main Sequence 9.0.58.
The project and runtime require Python 3.13 or later. Each module's
`migrations/__init__.py` registers its own `baselines/<namespace>` directory
and schema-local `alembic_version`. The historical CRM tests explicitly
select the isolated old chain. No applied revision file changed.

In `src/erp/catalog_bindings.py`, `active_catalog_rows` checks exact pairs
after filtering by namespace and table. `load_active_catalog` groups queries
by schema within the 80-table limit, preserving the caller's context. Every
store validates its expected identifiers, source, migration owner and head.
`api/erp/user_preferences/main.py::ready_modules` resolves the candidates on
the configured policy source. CRM SQL uses PostgreSQL names rendered by
the declared models. The governed SQLite paths use the MetaTables dialect.

The shared Production source was cleared of 142 ERP tables and 15 trackers.
The before and after inventories matched on 295 other catalog entries and
310 physical tables, including 15 unregistered tables. There was no business
data backup in this operation. Existing namespaces and Auto Ontology settings
were preserved. At the preflight the hosted MetaTables service still served 0.1.102.
The subsequent 0.1.104 release at `37305923` includes the same system
migration and reports concept names through the Analyst. Before promoting
ERP, verify that `0024_namespace_schemas` completed and the shared source
still has the same 310 public relations. Verify the 295 existing catalog
entries by UID, namespace and physical relation. The ERP image uses the
tested 0.1.103 client.

### Checks and limits

- The real local job in `jobs/erp/crm/migrate.py` rebuilt all 15 providers
  in dependency order after a complete local reversal in the existing test
  file. The next run retained all 157 catalog UIDs and eight CRM defaults.
  The populated runtime also reconciled in place with zero foreign key violations.
- `tests/erp/test_namespace_baselines.py` checks the single active chain per
  provider, 17 namespaces, 142 model declarations, exact catalog matching and
  PostgreSQL compilation. The SQL has 142 table creations, 130 foreign keys,
  228 checks and 164 explicit indexes. No PostgreSQL execution was performed.
  To repeat the in-place check, set `ERP_BASELINE_LOCAL_SOURCE_UID` to the
  verified, already initialized local SQLite source. The check requires a
  ready local runtime and all modules. It calls the local job without downgrading.
- The selected suites had 502 passing tests across runs. This includes
  299 CRM and baseline checks, 147 business and policy checks, two CRM
  adoption workflows, nine shared API and MCP checks, and 45 preferences
  and identity checks. The directory contact check passed with a temporary
  local policy. Shared API bootstrap and two MCP `erp_modules_list` reads
  agreed for all 14 business modules with real SDK identity over loopback.
- Sixty optional cases were skipped, including local PostgreSQL, the
  separate connector fixture and a full pilot with CRM disabled. The live
  Google connector and Docker email suites were excluded. The latter still
  uses a retired Gmail adapter for its legacy connector fixture. Its provider
  migration test now collects independently. Ruff, strict MkDocs, the lock,
  runtime package consistency and the requirements export passed.
- The ERP frontend at `dca9ce78` passed 110 tests, documentation validation,
  its build and the desktop and mobile relationship map checks. Business
  roles and relationship directions are unchanged. The hosted connector,
  branch grants, PostgreSQL execution and ontology search remain release gates.
