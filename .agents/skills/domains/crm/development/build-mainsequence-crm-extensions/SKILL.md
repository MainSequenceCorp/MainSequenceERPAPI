---
name: build-mainsequence-crm-extensions
description: Implement or change optional CRM extension APIs. Use for extension routes, feature switches, frontend API calls, and connector boundaries.
---

# CRM extension API routes

Read `AGENTS.md`, the relevant module's documentation under `docs/crm/`, and the project CRM API skill before editing routes. Use the installed Main Sequence FastAPI and CodeRepository workflow skills for release policy; do not edit SDK-managed skills as application guidance.

## Route boundary

- Put **every optional extension API endpoint** under the literal root `/extensions/<extension-slug>/`. Define a router with that prefix and mount it only when its exact backend feature switch is enabled. Do not place extension API endpoints under `/api/crm/v1/`, which is for core CRM endpoints.
- Existing slugs include `google` for Gmail business workflows and `solution-selling`. Core Interactions and destination intake stay under `/api/crm/v1/`. Frontend page URLs are navigation URLs.
- Route extension calls through the same Command Center delegated FastAPI transport as core CRM calls. Allow `/extensions/` in the frontend API path guard and local Vite proxy. Never put Google OAuth credentials in the frontend.
- Protect CRM extension routes with verified platform identity and application policy. ERP Settings controls Google capability access. CRM owns record review, publication, enrollment and transaction fences.

## Provider ingress and ownership

GoogleConnector owns the OAuth callback, credential exchange, and Google API
reads. Its release owns the exact Google callback ingress. CRM consumes scoped
review claims and authorized connector reads, and protects connector lifecycle
requests with the configured workload identity.

Use the connector's issued public URL to register the exact callback URI. Validate
ingress on that release during an approved rollout. CRM's Google business routes
require request identity and application authorization.

## Completion checks

Update the module ADR/setup page, MkDocs API and delivery pages, and frontend instructions for any changed route or release policy. Test optional Settings admission, protected CRM routes, and the frontend build. Run `mkdocs build --strict` and report local validation separately from active release or Google consent verification.
