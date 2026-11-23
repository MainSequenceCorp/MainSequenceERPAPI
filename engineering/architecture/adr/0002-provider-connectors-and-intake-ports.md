# ADR 0002 · Provider connector extensions and module intake ports

> [ADR 0008](0008-connector-self-registration.md) supersedes this ADR's connector catalog registration and publication rules. This ADR records the provider and ERP business intake boundaries.
> [ADR 0009](0009-connector-activation-and-connection.md) defines the connector switch and proposes the connection and job lifecycle.

**Decision updated 22 November 2026.** ERP is the system of record for ERP business data. Every connector is upstream, owns its configuration and provider operations, and ships a Static Site paired with its own FastAPI. Users operate that site only while it is embedded inside the ERP Static Site.

## Connector ontology and ownership

| Concept | Owner and meaning |
| --- | --- |
| ERP business record | The owning ERP module controls the authoritative record, its permissions and changes. Examples include a CRM contact, a Finance bank account, and a posted payment. |
| Provider and adapter | A provider is an external source such as Google or a bank. The connector owns the adapter that speaks its protocol or reads its file format. |
| Connector | An independently released upstream application. It owns provider access, operational state, credentials, account selection, consent, and disconnect. |
| Connector configuration | The connector's own settings and workflows for its provider. Its Static Site renders them inside ERP and calls its own FastAPI to read or change them. |
| Release pair | The connector's independently versioned Static Site and FastAPI releases for an Environment. The site build binds its API release. ERP resolves the site's verified deployment for its configuration modal. |
| ERP registration and installation | The Environment catalog records the verified publisher and deployment. The installation UID identifies the connector and its switch state across deployments. The connector operator owns its deployments. |
| Capability, workflow, and binding | A connector offers a capability and owns its provider workflow. A binding identifies the ERP operation the connector can call. The ERP module owns that operation and enforces its record policy and the connector switch. |
| Provider connection and grant | The connector owns the connection to an external account and the scopes granted during setup. Turning the connector on makes it eligible for use. Provider access still requires consent. |

## Direction of calls and effects

| Action | Responsible application |
| --- | --- |
| Read or change an ERP business record, registry entry, or permission | ERP frontend → ERP API. The owning module enforces its permissions and business rules. |
| Open **Configure** | ERP opens its own modal and attaches a child iframe for an enabled installation. Command Center authorizes the private launch and supplies the child session. |
| Read or change provider configuration | Embedded connector frontend → its own connector API. The connector backend owns communication with the external provider. |
| Use an ERP business operation from a connector | The connector can call the published ERP API where the workflow requires it. ERP authorizes the operation and owns the resulting record. |

ERP never initiates operational calls to BankingConnectors, GoogleConnector, any other connector, or their providers. This applies to ERP frontend code, backend services, Jobs, and agents. A connector's frame makes its own API requests. Command Center delivers the scoped credential directly to the connector site. The connector's accounts, grants, and settings live with the connector.

The ERP catalog uses its own registry and access policy. Connector Static Sites are available only through the authorized configuration launch from ERP and have no Command Center navigation links. See the [connector authoring guide](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/build-a-connector.md) for the connector implementation.

This decision defines ownership, embedding, and call direction. Each ERP module owns its published business API. The historical v1/v2 behavior below records the existing implementation and identifies where migration is needed.

## Optional routing and access

Earlier registry revisions associated ERP workflow keys and optional placement with an installation. Existing binding keys, release references and generations still authorize supported clients. The deployment report updates the Environment catalog. The installation switch controls Configure. ERP checks the admitted binding, actor and operation before accepting evidence. Each destination applies its own record permission and grant fence in the transaction.

For implemented paths, fields, callers and compatibility behavior, see the [ERP connector contract](https://github.com/MainSequenceCorp/MainSequenceERPAPI/blob/main/docs/crm/api/connector-contract.md). The connector development skill and release example live with the [connector authoring guide](https://github.com/MainSequenceCorp/ERPConnectorBase/blob/main/docs/build-a-connector.md).
