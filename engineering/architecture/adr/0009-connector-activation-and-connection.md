# ADR 0009 · Connector activation and connection lifecycle

**Date** 23 November 2026

**Status** The installation switch and Configure interaction are implemented. Banking uses its registered API and installation state for Finance admission. The 13 December amendment adds local revision and generation checks. Hosted job enforcement and the reserved `POST /connect` route remain proposed. [Implemented contract](../../../docs/crm/api/connector-contract.md)

This decision replaces the operator-facing workflow activation in
[ADR 0002](0002-provider-connectors-and-intake-ports.md#optional-routing-and-access)
and per-surface approval in
[ADR 0008](0008-connector-self-registration.md#deployment-and-approval-flow).
It builds on connector-owned registration in amended ADR 0008 and transaction
admission in
[ADR 0001](0001-user-preferences-and-module-activation.md#enforcement-and-transaction-safety).

## Problem

ERP Settings currently exposes approval for connector surfaces and activation
for individual workflows. A connector can therefore appear available even
when Configure opens a workflow that ERP has disabled. The catalog also lacks
a single connector-wide rule for jobs that produce effects in ERP and a standard
entrypoint for the connector to connect a person or an organization.

## Decision

**Settings → Connectors** has one switch per installation. A person with
permission to manage connectors in the Environment can turn it on or off.
An authorized person can open **Configure** when the installation is on and
its configuration site is available. A new installation begins off. Turning it
on grants eligibility under current access policy once the connector's required
ERP modules and their prerequisites are active. Account setup stays with
the person using Configure.

The connector's registration supplies the site's, API's and any optional resources'
identities and declares the ERP modules required for activation. Registration
populates the catalog without a separate operator
approval. A deployment of an existing connector keeps its switch value,
including on a rollback. If a required resource becomes unavailable, ERP
reports that availability and stops opening Configure until the resource is
ready.

| Owner | Responsibility |
| --- | --- |
| ERP Settings | Store the installation switch and return the caller's permitted actions. Mount or close the connector's configuration site. |
| Connector | Own configuration, provider consent, connected accounts, operating-company selection, jobs and domain workflows. Banking owns bank reconciliation and its operator interface. |
| ERP business APIs | Enforce current connector admission and the destination's ordinary permissions when reading or changing ERP records. Finance remains the owner of its accounting records and posting rules. |
| Main Sequence | Attest deployment and caller identities, resolve release endpoints and enforce declared runtime access. |

ERP Settings exposes Configure rather than a connector's domain commands. A
connector-owned operation such as Bank reconciliation has no separate switch
or approval in ERP. ERP keeps any internal compatibility binding identities
required to authorize calls during migration. Turning a connector on leaves
provider settings and business records as the operator configured them.

## Installation, deployment and connection records

| Record | Lifecycle fields |
| --- | --- |
| `ConnectorInstallation` in ERP | Stable `uid`, `environment_uid`, `connector_key`, verified publishing branch, `enabled`, `version`, and `activation_generation`. The version guards settings writes. The activation generation fences work admitted under an earlier state. |
| `ConnectorDeployment` in ERP | Existing site identity and active revision plus `api_release_uid`, `api_revision_uid` and the platform-resolved `api_endpoint`. Optional MCP and Agent identities retain their own release metadata. An enabled connector that creates connections or performs business operations requires an API. A site-only installation may omit the API reference. |
| `ConnectorConnection` in the connector | Stable UID scoped to ERP installation and principal, where principal is a verified person or organization in that installation's Environment. Stores connection status and the connector's own consent or connection generation. Bank accounts and provider credentials stay in their connector-owned records. |
| Connector job or session | Installation UID, admitted activation generation, and the workload or delegated principal's authorized scope. Integration-specific attempts, grants and claim tokens retain their additional generation checks. |

The registered API is a Main Sequence FastAPI release. The publication job
reports its release and active revision UIDs from the successful workflow. The connector resolves the canonical endpoint in its Environment and reports it through its authenticated registration.
`api_endpoint` is derived routing metadata. Runtime calls target the release
identity through the authenticated SDK flow. The site retains its existing
origin and target-scoped delegation checks.

A replacement API identity invalidates admission pinned to the previous API
generation. ERP advances the generation under the same admission lock before
serving the replacement. The installation keeps its switch value and resolves
current access against the newly verified API. Connections are rechecked by the
connector before work resumes.

## Settings and reserved `/connect`

`GET /api/erp/v1/connector-catalog/` projects each visible installation's
`enabled`, `version`, `can_manage`, `can_configure` and available surface
metadata, scoped to the current Environment and caller.

`PUT /api/erp/v1/connector-catalog/{key}/activation/` changes only the
installation switch. Example request

```json
{
  "enabled": false,
  "expected_version": 5,
  "request_uid": "63c1315d-4e62-481d-b7d0-4a99bae5b1da"
}
```

ERP verifies management access and rejects enabling when the deployment's
module declaration is missing or a required module is inactive. Settings
shows the blocker with the switch. A later module change can block an
enabled installation. An administrator can still turn it off.

ERP records the new switch value, version,
activation generation and audit event in one guarded transaction. It returns the
committed state and restores the same response on an identical retry with the
same request UID. Conflicting versions require a fresh read. A repeated request
for the current value preserves the generation.

The proposed connector route is `POST /connect`. A person-present request supplies a request UID and the requested scope (person or organization). The result is the connection UID and state. An identical authorized retry resumes the same operation. The proposed response while off is 409 `connector_disabled`; an unauthorized caller receives 403. This is a connector-side route. Its principal, consent, retry and runtime implementation belong to the [Base lifecycle proposal](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/proposed-connection-lifecycle.md).

## What OFF guarantees

OFF takes effect at the successful ERP transaction. A switch request and an
ERP write from the connector acquire the same ordered Environment admission
lock described in ADR 0001. The write checks the installation's enabled state
and exact activation generation alongside the destination's operation
permissions. Keep the fence check and governed business write in the same
transaction. A destination on another DataSource needs a verified equivalent
fence before it exposes connector writes.

| Work at the time of OFF | Required behavior |
| --- | --- |
| Open Configure dialog, MCP connection or Agent session | ERP closes the configuration attachment when it observes OFF and stops admitting new launches. Connector endpoints and tools check current access even when an issued session still exists. |
| New request, scheduled trigger or background job | Refuse new work. Dispatchers and workers check activation before enqueue, claim and execution. Cancel or pause queued jobs using the connector's runtime controls. |
| Running job, pending callback or previously issued claim | Check activation again at each external-effect checkpoint and before ERP writes. Pause or cancel at a safe boundary when the generation is invalid. Record any external action that already succeeded and reconcile its outcome before a retry. |
| ERP write already in progress | A write may commit before OFF wins the lock. Once OFF commits, the earlier generation cannot commit a new ERP effect. |
| Existing settings, provider grants and ERP records | Keep them available for audit and permitted cleanup. Permit owner-only disconnect and revoke operations independently of intake. OFF preserves existing provider consent until explicitly revoked or expired. |
| Later ON | Advance the generation again. Resume only work deliberately re-admitted under the new generation after rechecking access, connection state and idempotency. Stale jobs and claims remain fenced. |

The connector owns cleanup and recovery. ERP owns the write fence that rejects superseded work. The [Base lifecycle proposal](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/proposed-connection-lifecycle.md) covers connector workers and callbacks.

## Rollout and verification

1. Deliver the Settings switch and Configure interaction first. Remove separate
   workflow and surface approval controls from the connector operator flow.
   Persist the switch and apply it to existing ERP admission in a single
   transaction. The compatibility write keeps older record APIs usable while
   the connectors move to installation-scoped admission. Initialize existing
   switch values from actual legacy activation. When legacy workflows had mixed
   activation, carry ON and preserve the prior admitted keys until an
   administrator next turns the connector on. For a site-only connector with
   no workflow, carry forward the existing site exposure.
2. Add the activation generation and the verified API reference to
   deployment publication. Carry installation keys, bindings and account
   associations forward. Read-only compatibility bindings can remain until
   the old callers are migrated.
3. Implement `/connect` in connector APIs and move scheduler and callback
   admission to the installation generation. Switch each ERP record boundary
   to the guarded installation check. Retire operator approval APIs after all
   supported clients use the installation contract.
4. Verify OFF prevents Configure, new connection setup, new job claims and
   old-generation ERP writes. Exercise the commit race in both orders, cleanup
   failure and restart, direct blocked API calls, and a fresh ON after OFF.
   Verify personal and organization setup, a connector with zero configured
   accounts, and independent publication of a replacement API. Use the verified
   local MetaTables SQLite runtime before requesting a hosted rollout.

## 13 December 2026 amendment for MainSequenceCorp/MainSequenceERPAPI#15

Local implementation decision for ERP admission v2. Hosted adoption depends on
MainSequenceCorp/ERPConnectorBase#1 and provider integration evidence.

    Previously  ON → OFF → ON could reuse a workflow generation
    Now         ON → OFF retires generation → ON requires fresh admission
    Replacement verified API release, workload or active revision → new generation

Keep the installation UID, administrator choice and business history. On OFF,
advance generations only for that installation. For Google workflows append a
new immutable registry snapshot. For the registered Banking API increment
api_generation. For replacement or rollback, verify the release, workload and
branch, and verify any supplied api_revision_uid against the active release
(local tests use a configured loopback target). Once pinned, a client cannot
silently drop the revision. Invalidate previous workflow generations and
require a manager to republish bindings if the release or workload changes.
An unchanged deployment, switch request replay or site-only publication leaves
authority intact. Use the same admission lock and expected policy version for
changes and business commit. A stale operation fails before writes. Reacquire
admission and recover existing receipts by operation ID instead of resubmitting
old work. Cleanup keeps its existing narrower historical registration checks.

Apply Settings 0009 before API rollout. Legacy clients without a pinned API
retain v1 behavior for same-release updates. Never infer a revision from site
identity. A job must pin the original Environment, installation, workflow,
generation, actor and grant through enqueue and execution. ERP cannot prove a
job's original admission if a producer silently substitutes fresh credentials.
Keep hosted enforcement proposed until the producer attests that behavior.
A deployment gains one optional API revision reference. Existing installation
and deployment cardinality is unchanged. Request frontend map review before
release. Never downgrade by discarding a pinned revision.

## 30 December 2026 amendment for scoped processing

See Finance ADR 0016 and People ADR 0002 for the additive, independently
advertised review, proposal, asset and payroll interfaces. Existing connector
admission alone confers no company or payroll scope. Require explicit direct
authorization, verified delegation and a live registered revision on each
request. Pin the activation policy version so even an intervening OFF and ON
requires a new grant. Retain the immutable history across disconnection.
These decisions apply to local work on 6651474 pending release verification.
