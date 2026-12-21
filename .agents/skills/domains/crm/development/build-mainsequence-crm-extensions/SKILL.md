---
name: build-mainsequence-crm-extensions
description: Implement or change optional CRM extension APIs. Use for extension routes, feature switches, API contracts, and connector dependencies.
---

# CRM extension API routes

## Repository scope

Verify the Git root and origin under the [root instructions](../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository).
Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository.
Coordinate external work through GitHub issues under the [development protocol](../../../erp/development/develop-erp-api/references/development-protocol.md#repository-scope).

Read `AGENTS.md`, the relevant module's documentation under `docs/crm/`, and the project CRM API skill before editing routes. Use the installed Main Sequence FastAPI and CodeRepository workflow skills for release policy; do not edit SDK-managed skills as application guidance.

## Route boundary

- Put **every optional extension API endpoint** under the literal root `/extensions/<extension-slug>/`. Define a router with that prefix and mount it only when its exact backend feature switch is enabled. Do not place extension API endpoints under `/api/crm/v1/`, which is for core CRM endpoints.
- Existing slugs include `google` for Gmail business workflows and `solution-selling`. Core Interactions and destination intake stay under `/api/crm/v1/`. Frontend page URLs are navigation URLs.
- Request delegated FastAPI transport, `/extensions/` path guard and Vite proxy coverage through a Main-Sequence-ERP issue. Require that no Google OAuth credentials reach the frontend.
- Protect CRM extension routes with verified platform identity and application policy. ERP Settings controls Google capability access. CRM owns record review, publication, enrollment and transaction fences.

## Provider ingress and ownership

GoogleConnector owns the OAuth callback, credential exchange, and Google API
reads. Its release owns the exact Google callback ingress. CRM consumes scoped
review claims and authorized connector reads, and protects connector lifecycle
requests with the configured workload identity.

Request exact callback URI registration and ingress verification during an
approved rollout through a GoogleConnector issue. CRM's Google business routes
require request identity and application authorization.

## Completion checks

Update the local module ADR/setup page, MkDocs API and delivery pages for any changed route or release policy. Test optional Settings admission and protected CRM routes here. Request frontend instructions and build verification through the linked GitHub issue. Run `mkdocs build --strict` and report local validation separately from active release or Google consent verification.
