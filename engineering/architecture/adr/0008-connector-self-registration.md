# ADR 0008 · Connector self-registration with ERP on deployment

**Date** 22 November 2026

**Status** Accepted. Implementation and cutover pending.

This ADR supersedes the connector catalog registration and publication rules in
[ERP API ADR 0002](0002-provider-connectors-and-intake-ports.md) and the
[ERP connector configuration ADR](https://github.com/MainSequenceCorp/Main-Sequence-ERP/blob/main/engineering/architecture/connector-subapplications-adr.md).
It also supersedes the manual publication step in the
[connector monorepo refactor plan](https://github.com/MainSequenceCorp/Main-Sequence-ERP/blob/main/engineering/architecture/connector-monorepo-refactor-plan.md#6-create-the-releases-and-cut-over-after-approval).

## Problem

GoogleConnector and BankingConnectors release independently, but ERP owns a
central `config/erp/connectors.yaml` that lists them. The hosted ERP migration
job reconciles the file as a complete catalog. Adding or replacing a connector
requires coordination with ERP, and a later ERP migration can remove a catalog
entry that the file omits.

## Decision

Each connector updates its own ERP catalog entry when it deploys. The hook
publishes the connector's active Static Site, which ERP uses for **Settings →
Connectors → Configure**, and can advertise an MCP server, a Main Sequence Agent,
or both. ERP authorizes the publisher, approves each surface independently, and
checks each user's access. The embedded site owns its configuration UI, backend
selection, provider operations, and consent.

| Owner | Responsibility |
| --- | --- |
| Connector deployment workflow | Run the registration hook after a successful deployment. Report the ready Static Site and any optional MCP or Agent references. |
| Main Sequence | Supply authoritative release and Agent identities, ownership, connection details, and resource access decisions. |
| ERP Settings API | Verify the publisher and deployment, persist one entry for the installation, and resolve approved surfaces for the current user. |
| ERP administrator | Enroll the publisher, approve or revoke the site and any optional surfaces independently, and manage applicable ERP workflow policy. |
| Embedded connector site | Use its own build configuration and site-scoped runtime delegation to operate its backend. |

## Deployment and approval flow

```mermaid
sequenceDiagram
    participant D as Connector deployment workflow
    participant M as Main Sequence
    participant E as ERP Settings API
    participant A as ERP administrator
    participant U as ERP user
    D->>M: Activate the connector release
    D->>E: Register the site and any optional MCP or Agent
    E->>M: Verify publisher and deployed resources
    M-->>E: Verified site and resource identities
    E->>E: Upsert ConnectorDeployment
    opt New or replacement site, MCP server or Agent
        A->>E: Review and approve the exact resource
    end
    U->>E: Open Configure
    E->>E: Check approved site and user access
    E-->>U: Return the approved site release for the ERP configuration modal
```

1. The hook runs as an authenticated connector deployment workload. It submits
   the connector key, site release UID, and active site revision UID, plus any
   optional resource references. A deployment that has yet to activate its first
   site defers registration until the site is ready. Deployments can update an
   optional reference while the same site revision is active.
2. ERP derives the Environment and publisher from verified platform identity.
   It matches the enrolled publisher, repository branch, and declared site
   resource for the connector. ERP resolves the currently selected Static Site
   release and ready active revision for that resource and derives the canonical
   origin from Main Sequence. The submitted values must match those facts.
3. ERP updates that installation's `ConnectorDeployment` with a guarded write and
   records the change in the registration audit. An identical registration is a
   no-op. On a concurrent update, re-read the current deployment before retrying.
   Verify the current resource selection for optional reference changes as well
   as the site revision, so a delayed deployment cannot restore a superseded
   reference. A rollback can register an earlier revision once Main Sequence
   makes it active again.
4. A first registration or a new site release UID appears as pending approval.
   ERP may continue serving the previous approved release while it is available
   and authorized. ERP resolves the origin for the approved release, including
   when the newest deployment row describes a different site. A compatible
   revision under the same approved UID takes effect under that approval. The
   connector checks embed compatibility before promoting under a stable UID
   because the site URL can serve the new revision as soon as it activates.
5. The workflow surfaces a failed registration to operators and provides a retry
   against the current platform state. The last committed catalog entry survives
   a failed write. ERP checks approval and availability when serving the
   catalog. ERP closes the modal and releases its frame when catalog approval or the ERP session changes. Command Center enforces session validity on credential requests.

### What this looks like in Settings

| Event | Catalog and user-visible behavior |
| --- | --- |
| Banking activates its first configuration site | The hook creates the deployment row. An administrator sees Banking awaiting approval. |
| Banking ships a revision under the approved site UID | The hook updates the recorded revision. The approved site serves the new configuration screen without an ERP release. |
| Google publishes a replacement site release UID | ERP shows the replacement for review. Eligible users can continue to open the prior approved site while it is available. |
| A connector adds an MCP server or Agent | ERP records the optional reference for review. Once approved, eligible users can discover that surface independently of **Configure**. |
| An administrator revokes the approved site | ERP stops opening that site and closes existing configuration sessions as access is refreshed. A later deployment report cannot restore approval. |

## ERP persistence model

`ConnectorDeployment` is a Settings-owned managed MetaTable in the shared ERP
DataSource. Its physical table name follows the existing User Preferences
convention, `erp_user_preferences__connectordeployment`. It contains one row
per installation with a verified ready site. Fields are required unless marked
nullable.

| Column | Type and constraint | Meaning |
| --- | --- | --- |
| `installation_uid` | UUID, primary key and foreign key to `ConnectorInstallation.uid` | Stable ERP installation receiving the deployment. |
| `environment_uid` | UUID | Verified Environment of the installation, used to scope governed catalog reads. |
| `site_release_uid` | UUID | Static Site release identity, stable across revisions of the release. |
| `site_revision_uid` | UUID | The verified active revision of the site release. |
| `site_origin` | String | Platform-verified origin of the reported site. |
| `mcp_resource_release_uid` | UUID, nullable | The Main Sequence resource release that exposes the connector's optional MCP server. |
| `agent_uid` | UUID, nullable | The Main Sequence Agent identity offered by the connector. |
| `registered_by_workload_uid` | UUID | Verified connector deployment workload responsible for the latest registration change. |
| `registered_at` | Timezone-aware timestamp | UTC time ERP committed the registration change. |
| `version` | Big integer, greater than zero | Version for guarded updates to the row. |

`ConnectorInstallation` is the ERP-owned record for the stable installation
UID. It identifies the Organization Environment and connector key, unique among
current installations, and records the authorized publisher and its site
resource. ERP owns the approval state and audit for the exact site release,
MCP release, and Agent associated with the installation. A reserved installation
can exist before deployment. This lets Google keep its installation UID when
initializing its OAuth configuration. ERP-owned workflow bindings govern workflow
access independently of the catalog.

The deployment row tracks the current reported site and optional resources. ERP
audits registration and approval changes. Main Sequence retains deployment run
and revision history.
The connector's site configuration owns its API target. The embed must retain
verified site-scoped credential delegation for operations the site initiates,
and ERP continues to enforce its business admission rules.

### Optional MCP server and Agent

- **MCP.** Main Sequence identifies a project MCP server by its resource release
  UID. Validate that the connector's authorized release advertises MCP on its
  ready active revision. Resolve the current `mcp_connection.url` through Main
  Sequence for the authorized user when offering a connection. The MCP client
  handles sign-in and consent, and the server authorizes each tool call.
- **Agent.** Store the Agent UID and verify its association with the connector's
  authorized repository branch and Environment. When offering an approved Agent,
  use the canonical Agent access and session flow for the current person.
- **Approval.** ERP verifies both references against the connector's enrolled
  resource ownership and Environment. Approve each exact reference separately.
  A replacement UID needs review. A redeployment under the same UID preserves
  approval. Discovery and launch apply current platform access and availability.
  The registration hook publishes metadata. Credentials, sessions, and resource
  grants belong to their respective platform and client flows.
- **Updates and withdrawal.** New registrations default both references to null.
  Omitting a reference from a later report preserves its value. An explicit null
  withdraws that surface from discovery and clears its ERP approval. Apply those
  changes together. Report an invalid or unavailable optional reference separately
  so a valid site can still register and users can still open **Configure**.

## Deprecation and cutover

**The central ERP connector YAML is deprecated and will be deleted at cutover.**

1. Migrate the active ERP registry into installation, site deployment, and
   approval records. Preserve existing installation UIDs, valid site approvals,
   workflow binding identities and generations, enablement, and audit history.
   For legacy installations with no verified site, migrate the installation
   and wait for its first site registration and approval.
2. Switch each connector deployment workflow to scoped self-registration and
   switch the ERP catalog read path to the new records. Carry ERP-owned workflow
   management forward independently of deployment registration. Fence legacy
   publication during the final import and read-path switch so approval changes
   are preserved. Replace local `connectors.local.yaml` publication with the
   same scoped upsert and move process-launch inputs into development fixtures.
3. **Delete `config/erp/connectors.yaml` from the ERP API repository and its
   packaged build.** Remove the YAML reader, the `ERP_CONNECTOR_REGISTRY_PATH`
   override, the migration job's connector reconciliation, and the
   administrator's whole-catalog publication route
   `POST /api/erp/v1/connector-registry/revisions/`. Keep old registry revisions
   readable for audit and migration evidence. The catalog uses the deployment
   hook after cutover.
4. Keep each connector repository's workflow YAML as the deployment declaration
   that builds and promotes its own resources and runs its registration hook.

## Acceptance

- Deploy Banking and Google independently and confirm each hook creates or
  updates only its own installation entry. Confirm a deployment with the same
  active site and optional references replays cleanly.
- Verify that publisher, Environment, and declared site checks reject an
  unauthorized registration. Exercise concurrent upserts, stale reports,
  failed registration and retry, and rollback to a platform-active revision.
- Verify first approval, same-release revision updates, replacement approval,
  revocation, and direct-route access. Confirm the iframe keeps using the
  approved origin, cannot obtain runtime delegation outside its authorized
  site scope, and runs provider operations inside the connector.
- Verify registration with neither optional resource, each one independently,
  and both together. Exercise adding a reference without a site revision change,
  independent approval, unauthorized discovery, replacement, and withdrawal.
  Confirm that an unavailable MCP server or Agent leaves **Configure** usable.
- Run ERP migrations after cutover. Confirm they preserve registered connectors
  and that the packaged central YAML, its override, and its publication route
  are removed.
- Verify mutations against ready local MetaTables SQLite and the expected
  DataSource. Obtain separate approval for platform deployment after local
  verification.
