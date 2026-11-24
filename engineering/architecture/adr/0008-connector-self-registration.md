# ADR 0008 · Connector self-registration with ERP on deployment

**Date** 22 November 2026

**Status** Accepted. The catalog is deployed. The coordinated registration rollout is pending.

The operator controls now follow [ADR 0009](0009-connector-activation-and-connection.md).
The 24 November amendment assigns registration and deployment sequencing to each connector. Its approval
rules describe the controls that preceded the connector switch.

This ADR supersedes the connector catalog registration and publication rules in
[ERP API ADR 0002](0002-provider-connectors-and-intake-ports.md) and the
[ERP connector configuration ADR](https://github.com/MainSequenceCorp/Main-Sequence-ERP/blob/main/engineering/architecture/connector-subapplications-adr.md).
It also supersedes the manual publication step in the
[connector monorepo refactor plan](https://github.com/MainSequenceCorp/Main-Sequence-ERP/blob/main/engineering/architecture/connector-monorepo-refactor-plan.md).

## Problem

GoogleConnector and BankingConnectors release independently, but ERP owns a
central `config/erp/connectors.yaml` that lists them. The hosted ERP migration
job reconciles the file as a complete catalog. Adding or replacing a connector
requires coordination with ERP, and a later ERP migration can remove a catalog
entry that the file omits.

## Decision

Each connector updates its own ERP catalog entry after its deployment succeeds. The hook
publishes the connector's active Static Site, which ERP uses for **Settings →
Connectors → Configure**, and can advertise an MCP server, a Main Sequence Agent,
or both. ERP authenticates the publisher, stores its report, and enforces the installation switch and user access. The embedded site owns its configuration UI, backend
selection, provider operations, and consent.

| Owner | Responsibility |
| --- | --- |
| Connector deployment workflow | Declare access to ERP and run one final registration Job after the API, Static Site, and any Agent deployment steps have succeeded. Report the ready Static Site and optional MCP or Agent references. |
| Main Sequence | Apply workflow-declared access, authenticate callers and authorize the user when a site is launched. |
| ERP Settings API | Accept the authenticated connector's report and upsert its own catalog entry in the request Environment. |
| ERP administrator | Manage the installation switch and applicable ERP workflow policy under ADR 0009. |
| Embedded connector site | Use its own build configuration and site-scoped runtime delegation to operate its backend. |

## Deployment and approval flow

Each connector owns registration. Its deployment workflow schedules the final registration step after its releases succeed. The connector reports its site release UID, revision UID and origin to the ERP catalog. ERP authenticates the workload, scopes the write to its Environment and installation, and stores the report. ERP's connector access is limited to the registered configuration site and the API endpoint specified by the integration. Deployment history, Jobs and repository contents belong to the connector. The registration request carries no proof of CI execution. Repeating the same report is idempotent. The first registration starts switched off. Later registrations preserve the installation UID and switch. Command Center checks the user's access and the site origin when opening Configure.

The [ERP connector contract](https://github.com/MainSequenceCorp/MainSequenceERPAPI/blob/main/docs/crm/api/connector-contract.md) defines registration and optional reference updates. The publisher's discovery, workflow and retry procedure live in the [connector authoring guide](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/build-a-connector.md).

## ERP persistence model

`ConnectorDeployment` is a Settings-owned managed MetaTable in the shared ERP
DataSource. Its physical table name follows the existing User Preferences
convention, `erp_user_preferences__connectordeployment`. It contains one row
per installation with a reported site. Fields are required unless marked
nullable.

| Column | Type and constraint | Meaning |
| --- | --- | --- |
| `installation_uid` | UUID, primary key and foreign key to `ConnectorInstallation.uid` | Stable ERP installation receiving the deployment. |
| `environment_uid` | UUID | Verified Environment of the installation, used to scope governed catalog reads. |
| `site_release_uid` | UUID | Static Site release identity, stable across revisions of the release. |
| `site_revision_uid` | UUID | Active revision reported by the connector. |
| `site_origin` | String | Site origin reported by the connector from its own release metadata. |
| `mcp_resource_release_uid` | UUID, nullable | The Main Sequence resource release that exposes the connector's optional MCP server. |
| `agent_uid` | UUID, nullable | The Main Sequence Agent identity offered by the connector. |
| `registered_by_workload_uid` | UUID | Verified connector deployment workload responsible for the latest registration change. |
| `registered_at` | Timezone-aware timestamp | UTC time ERP committed the registration change. |
| `version` | Big integer, greater than zero | Version for guarded updates to the row. |

`ConnectorInstallation` is the ERP-owned record for the stable installation
UID. It identifies the Organization Environment and connector key, unique among
current installations, and records the publishing repository branch and site
resource. ERP owns the approval state and audit for the exact site release,
MCP release, and Agent associated with the installation. The first deployment
report creates the installation when needed. Existing installations keep their
UIDs and ERP-owned workflow bindings.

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
- **Approval.** ERP verifies both references against the connector's publishing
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
- Recreate the registration Job on the same branch and verify that its next
  successful deployment updates the installation with its new workload identity.
- Fail the API, site, or declared Agent deployment in turn. Verify that the
  workflow blocks registration.
- Verify that an unauthenticated caller, another Environment, or another branch cannot overwrite a connector's row. Register with no access from ERP to connector deployment history. Exercise concurrent upserts, stale reports,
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
