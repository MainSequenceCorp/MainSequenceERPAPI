# ERP connector contract

ERP Settings owns the Environment catalog and admission policy. A connector owns its configuration site, API, provider credentials, consent, and accounts. CRM and Finance authorize their own business operations and persist their records. Both connector applications can ship independently of the ERP site.

## Catalog records

| Record | ERP responsibility |
| --- | --- |
| `ConnectorInstallation` | Stable installation UID and unique Environment/key pair, publishing branch, enabled switch and version. Existing installations retain their identity and settings across deployment and rollback. |
| `ConnectorDeployment` | Latest connector-reported configuration site and required ERP modules for one installation. Records the publishing workload, registration time and version. MCP release and Agent references are optional. |
| `ConnectorCatalogChange` | Audit of registration and administrative changes. Existing approval and workflow-binding records support compatibility with earlier callers. |

The request identity supplies the Environment and publisher. The connector reads its own site metadata and writes the release, revision and origin to its ERP catalog row. Registration creates a new installation switched off. Re-registering an existing connector preserves its switch. The catalog returns the current person's permitted actions. Configure launches the eligible site through the host. The embedded site calls its own API with scoped delegation.

## ERP endpoints

All paths below are relative to `/api/erp/v1/`. The running ERP API's OpenAPI describes the request models.

| Caller | Method and path | Contract |
| --- | --- | --- |
| ERP user | `GET connector-catalog/` | List visible installations with their enabled state, version, current surfaces, `required_module_keys` and any `activation_blocker`. |
| ERP manager | `PUT connector-catalog/{key}/activation/` | Send `enabled`, `expected_version`, and a unique `request_uid`. Turning on requires a module declaration and active required modules. Use the committed response on retry. Re-read after a version conflict. |
| Registration workload | `GET connector-catalog/{key}/deployment/` | Read the current version for an existing installation. The direct workload must belong to the installation's publishing branch. |
| Registration workload | `PUT connector-catalog/{key}/deployment/` | Publish `site_release_uid`, `site_revision_uid`, the HTTPS `site_origin`, and `required_module_keys`. Older callers that omit the origin use a lookup of the reported site release. The verified branch can create its own installation. Identical deployment reports replay without advancing the version. |
| Connector API | `POST integrations/{key}/admission/` | For an existing workflow binding, verify the actor and operation. Returns the admitted Environment, installation, binding, binding generation and policy version. Here `key` is the binding key. |
| GoogleConnector API | `POST integrations/{key}/record-import/` | Search, inspect, reconcile or insert a reviewed Google record with the admitted person and grant. [Google imports](google-workspace.md) |
| Connector API providing evidence | `POST integrations/{key}/evidence/` | Submit scoped evidence for an admitted legacy binding. Manual Google imports use the record-import operation. The destination module governs review, permissions and subsequent business writes. |

Omitting `mcp_resource_release_uid` or `agent_uid` preserves that reference. Explicit null withdraws it. On an existing installation a report changing optional fields must include `expected_version`. Check `optional_errors` even after HTTP 200. A valid site can register while an optional reference fails verification. A 409 requires a fresh read of the relevant state. Hosted publication requires a direct verified workload. The local fixture path requires an authorized manager in verified local mode.

`required_module_keys` accepts unique ERP module keys. Use an empty list for a connector with no required modules. An older publisher that omits the field preserves the current declaration. A catalog value of null means the connector has yet to declare its requirements. Turning on returns 409 with `connector_module_requirements_missing` for that state or `connector_required_modules_inactive` when any required module or its prerequisites is unavailable. Turning off remains available in either state.

Compatibility clients can still use `GET connector-registry/`, `PUT connector-bindings/{key}/`, and `PUT connector-catalog/{key}/approval/`. Settings presents one installation switch. Provider consent is a separate action.

## Connector endpoints

Both existing connector APIs implement `GET /api/connector/v1/manifest/` for their configured applications. The common fields are `connector_key`, `contract_version` (currently `erp.connector@v1`), and `capabilities`, keyed by capability with its supported operations. Additional fields and schemas describe the provider. A client may use a capability only when its workflow supports it. A manifest is distinct from a deployment report.

Both applications also expose configuration and connection views for their own sites. Their provider setup, preview, claims, and disconnect payloads are owned by the corresponding capability. Consult the owning module for the ERP end of a business operation. [CRM intake](google-workspace.md)

## Proposed lifecycle

ADR 0009 reserves `POST /connect` for personal or organization setup. Neither current connector mounts this route. Installation-wide activation generations, publication of the verified API release/revision, and job admission against that generation belong to the proposed lifecycle. The implemented admission response above carries a **binding** generation. Introducing the new protocol requires a compatible ERP and connector change. [Lifecycle decision](https://github.com/MainSequenceCorp/MainSequenceERPAPI/blob/main/engineering/architecture/adr/0009-connector-activation-and-connection.md)

Connector authors use the independent Base project's guide and shared packages. [ERPConnectorBase](https://github.com/MainSequenceCorp/ERPConnectorBase)
