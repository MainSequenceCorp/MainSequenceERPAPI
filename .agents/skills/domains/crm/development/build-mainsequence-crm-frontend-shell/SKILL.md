---
name: build-mainsequence-crm-frontend-shell
description: "Prepare a Main-Sequence-ERP GitHub issue for CRM embedded startup, routing and reconnection from API evidence. Frontend development and verification belong to the frontend agent."
---

# CRM embedded frontend shell

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Use `docs/crm/api/service.md`, `docs/crm/delivery/local-development.md` and the local readiness contract here.
From here, verify the Main-Sequence-ERP issue target. Search and reuse a match
or file only when authorized. Link `owner/repo#number` or draft and report
the blocker if unavailable. Keep dependent work blocked until the required
contract is available and verified locally.

## Acceptance criteria for the frontend issue

Include only relevant criteria. The frontend agent owns implementation and verification.

- The embedded root shows initial status and waits for verified host context, theme, delegated transport and CRM readiness before mounting routes or navigation.
- ApplicationNavigationPanelShell provides stable native links and depth-one destinations without a second top bar, app switcher or disabled destinations.
- The SDK iframe client and fetchFastApi use a trusted release UID and exact parent origin. No manually injected headers or persisted tokens. Requests can be cancelled and listeners disposed.
- Context replacement or transport loss aborts stale work, clears identity and CRM caches and restarts the gate. No previous actor data or application workspace UID appears.
- Readiness polling respects transport retries and terminal permission, origin and route errors. Unsafe requests never replay without verified idempotency.
- Browser verification covers startup, ready states, delays, retry, reconnect and phone navigation using an explicit test harness without a production bypass.
