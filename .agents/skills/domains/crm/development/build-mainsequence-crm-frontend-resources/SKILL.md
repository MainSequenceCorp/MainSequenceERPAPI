---
name: build-mainsequence-crm-frontend-resources
description: "Prepare a Main-Sequence-ERP GitHub issue for CRM record lists, forms and pickers from API evidence. Frontend development and verification belong to the frontend agent."
---

# CRM resource screens

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Use `docs/crm/api/route-index.md`, the affected concept pages and `src/erp/crm/models/` here.
From here, verify the Main-Sequence-ERP issue target. Search and reuse a match
or file only when authorized. Link `owner/repo#number` or draft and report
the blocker if unavailable. Keep dependent work blocked until the required
contract is available and verified locally.

## Acceptance criteria for the frontend issue

Include only relevant criteria. The frontend agent owns implementation and verification.

- Resource and discovery contracts use UUID actions and trusted local renderers. No API-supplied code executes.
- The delegated adapter translates filters, sorting and pagination, forwards cancellation, preserves totals and keeps discovery independent.
- ResourceListPage owns collection and embedded list controls. ResourceDetailShell and ResourcePicker handle details and authorized references without duplicating frames or mixing routing, cache and policy with reusable definitions.
- Typed forms honor server authors, existing owners, decimal strings, omission and null. Stale updates preserve input and show conflicts.
- Only permitted actions are discoverable. SDK preflight distinguishes page and all-matching selections. Merge uses separate preview.
- Browser tests cover loading, failures, empty results, cancellation, page boundaries, stable discovery, safe columns, activation, refresh, themes and phone layout.
