---
name: build-mainsequence-crm-frontend-pipeline
description: "Prepare a Main-Sequence-ERP GitHub issue for CRM board moves and contact merges from API evidence. Frontend development and verification belong to the frontend agent."
---

# CRM pipeline and merge UI

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Use `docs/crm/api/deals-pipelines.md`, `docs/crm/api/contacts-companies.md` and the local versioned commands here.
From here, verify the Main-Sequence-ERP issue target. Search and reuse a match
or file only when authorized. Link `owner/repo#number` or draft and report
the blocker if unavailable. Keep dependent work blocked until the required
contract is available and verified locally.

## Acceptance criteria for the frontend issue

Include only relevant criteria. The frontend agent owns implementation and verification.

- The SDK page supports paged stages, counts, board versions, loaded totals, explicit load-more and amounts by currency.
- One governed move carries deal and board versions and a real before-card UID or explicit global end. Partial pages never imply unseen positions.
- Conflicts restore or refetch state and explain the result. A keyboard and touch dialog offers the same move as drag.
- Merge preview identifies the survivor, differences, association counts, source warnings and both versions. Field choices precede confirmation. Stale plans require a fresh preview.
- No optimistic deletion or blind retry occurs. Uncertain outcomes trigger read-back, success invalidates affected records and false values and historic timestamps survive.
- Tests cover 250+ cards, filtered same-stage and cross-stage moves, mobile controls, 2,000+ related merge records, failures and rollback.
