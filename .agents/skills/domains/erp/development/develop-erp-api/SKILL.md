---
name: develop-erp-api
description: Plan, implement or review changes to the shared ERP API, module-owned records, permissions, migrations, intake contracts and cross-module workflows. Use for issue triage, evidence, ADRs, ontology boundaries and verification in MainSequenceERPAPI.
---

# Develop the ERP API

## Repository scope

First follow the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Check the working directory, Git root and origin for `MainSequenceCorp/MainSequenceERPAPI`.
Stop on mismatch. Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository. Use published contracts, released packages and authorized APIs for integration.

Coordinate dependencies only through GitHub issues under the
[development protocol](references/development-protocol.md#repository-scope).
Verify the owner from here, search and reuse an issue or file one if authorized.
Include sanitized evidence, expected and actual behavior, the required contract
and acceptance tests. Link `owner/repo#number` or draft and report the blocker
if unavailable. Block only dependent work and continue independent tasks while
the owner handles its ADR, implementation, tests, release and closure. Verify
the available contract locally before resolving your own issue when authorized.

## Locate the authoritative operation

Start with `src/erp/modules.py`, `api/erp/main.py` and the applicable domain instructions. See the [provider boundary](../../../../../../engineering/architecture/adr/0002-provider-connectors-and-intake-ports.md), [activation decision](../../../../../../engineering/architecture/adr/0009-connector-activation-and-connection.md) and [implemented contract](../../../../../../docs/crm/api/connector-contract.md). A proposal needs confirmation against the mounted router and actual OpenAPI.

- Base owns Party identities, normalized Person emails, organization merges, operating companies, shared defaults and directory source links. An operating company is linked to an organization. Supplier and customer are Party roles. People owns Employee records for a Person and company. An inactive source account alone cannot establish a departure.
- Settings owns module and connector admission. Enforce current Environment, verified caller or delegated actor, workflow, permission and grant in addition to business validation. Connectors own provider access. Keep the shared authenticated API and independent module metadata, audit, guards and migrations.
- Finance owns vendor and customer invoices, documents, employee expenses, bank movements, payments, allocations and postings. Separate evidence capture, posting and settlement. A vendor bill can omit its due date. A charge notice is insufficient payment evidence. A printed buyer without one eligible company match routes to a draft expense under the enrolled company. Missing Person evidence permits a pending link. Purchasing retains order and receipt checks.
- ERP owns `erp_mail_contracts/` and version compatibility. Check the field projection, citations, record planner, receiver, persisted model and returned evidence together. A subject class alone does not grant a write. Identify the wheel version here. Request typed consumer changes through a GoogleConnector dependency issue.

## Decide and deliver

Record module decisions in `engineering/<module>/adr/` and cross-module contracts in `engineering/architecture/adr/`. Include existing versus proposed API routes, source and canonical identifiers, validation order, transaction boundaries, compatibility and reversal. Update `docs/<module>/` and the module verification record. Never edit applied revisions. Add a new owning migration and update readiness checks when required.

For each ERP model or ontology change, document the changed concepts, roles and relationships here. Request map review, matching graph and form changes and browser checks in a linked Main-Sequence-ERP issue. Runtime CRM usage skills and deployed assistant resources have separate ownership.

## Prove the result

Run only checks that stay in this checkout. Select the relevant isolated tests under `tests/erp/<module>/` and any affected `tests/erp/user_preferences/` receiver or policy tests. Include preflight without writes, denial, stale versions, repeated requests, lost responses and post-commit read-back. Verify original file integrity when handling evidence. Run the strict documentation build with `mkdocs build --strict`. Record the actual runtime revision and distinguish fixture results from an authorized integration.

**Routing example.** A verified PDF contains only line totals. The shared input schema and Finance validation belong here. The connector must cite the printed value. A calculated unit rate must never be represented as printed evidence.
