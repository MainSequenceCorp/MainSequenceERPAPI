---
name: build-mainsequence-crm-frontend-transfers
description: "Prepare a Main-Sequence-ERP GitHub issue for CRM transfer mapping, execution and reporting from API evidence. Frontend development and verification belong to the frontend agent."
---

# CRM migration frontend

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Use `docs/crm/concepts/transfers.md`, `docs/crm/api/transfers.md` and the local transfer models and services here.
From here, verify the Main-Sequence-ERP issue target. Search and reuse a match
or file only when authorized. Link `owner/repo#number` or draft and report
the blocker if unavailable. Keep dependent work blocked until the required
contract is available and verified locally.

## Acceptance criteria for the frontend issue

Include only relevant criteria. The frontend agent owns implementation and verification.

- Upload, mapping, review, execution and report screens describe actual profile coverage and limits. Authorized samples preserve opaque IDs and decimal money.
- Owners, references, stages, dates, timezones, currency and conflicts require explicit resolution. Ambiguous values stay blocked.
- Sealed review exposes creates, updates, skips, conflicts, dependent blockers and warnings. Changes invalidate review. Strict and valid-rows-only modes remain distinct.
- HTTP 202 starts job observation by UID. A refresh resumes observation only. Server counts and status govern progress, completion and cooperative cancellation.
- Partial results, eligible same-plan retries, report permissions, missing binaries and unknown-field retention are explicit. Downloads handle CSV and JSON safely.
- Tests cover permission changes, closed tabs, reconnect, terminal polling, stale plans, worker failure, retries, export fences, SDK loading states and accessible mobile forms.
