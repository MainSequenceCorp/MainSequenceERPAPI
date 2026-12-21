---
name: verify-mainsequence-crm-frontend
description: "Prepare a Main-Sequence-ERP GitHub issue for CRM frontend verification from API evidence. Frontend development and verification belong to the frontend agent."
---

# CRM frontend verification

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Use `docs/crm/delivery/verification.md` and the affected API contract tests here.
From here, verify the Main-Sequence-ERP issue target. Search and reuse a match
or file only when authorized. Link `owner/repo#number` or draft and report
the blocker if unavailable. Keep dependent work blocked until the required
contract is available and verified locally.

## Acceptance criteria for the frontend issue

Include only relevant criteria. The frontend agent owns implementation and verification.

- Type and normalizer checks include canonical valid and invalid fixtures, cross-field constraints and actual HTTP serialization.
- The SDK theme audit enforces approved typography and tokens. Shell and page-layout checks cover startup, readiness and coarse and fine pointers.
- Light and dark modes cover loading, errors, empty and dense states and long labels. Keyboard navigation, focus recovery, reduced motion and phone layouts work without hover-only controls, zoom or overflow.
- Browser tests prove startup and reconnect gating, exact-origin policy, bounded transport and isolation from stale actors and duplicate top bars.
- The same built artifact contains the app and end-user guide with consistent navigation and working nested links. Engineering docs stay private.
- The issue records revision, commands, exit codes, browser states and remaining failures. Local checks, mocked behavior and deployed evidence remain distinct.
