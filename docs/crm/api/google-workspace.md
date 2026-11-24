# Google Workspace API

GoogleConnector owns private source selection and review. CRM authorizes the final Contact, source association, Interaction or shared email insert and returns its ID. Open **Settings → Connectors → Google Workspace → Configure** to use the workflow.

## Connector calls

The connector calls `POST /api/erp/v1/integrations/{key}/record-import/` using the registered Google workload, verified person, installation, binding generation and current grant. The accepted CRM bindings are `crm.google-contacts`, `crm.google-calendar` and `crm.google-gmail`.

| Phase | Result |
| --- | --- |
| `inspect` | Checks the source association and returns existing records, possible matches or a conflict. |
| `options` | Searches active CRM records for the connector’s destination picker. |
| `insert` | Creates or links the reviewed record. An email requires the selected Contact, its version and the explicit shared audience. |
| `reconcile` | Checks the existing association or message using the original operation and source identities after an interrupted insert. |

GoogleConnector exposes `POST /api/connector/v1/record-import/selections/` for a selected source. Its per-kind collection lists pending selections. The connector's versioned resolve operation handles confirmation, dismissal and retry. The destination returns `confirmed`, `already_exists` or `conflict` for a completed or conflicting source. A changed Calendar event cannot update a saved Interaction through this workflow. A message body is supplied only with the publication command.

## Compatibility and cutover

The Google evidence receiver and both old connector selection endpoints return HTTP 410 for new submissions. Existing actor-scoped ERP receipts can still be resolved by the previous ERP site until their original ten-minute expiry. Outstanding insert and link decisions can finish during that window. Edits to a saved Interaction go through the CRM editor. Roll out the receiver and connector before the ERP navigation cleanup. Allow ten minutes from the last accepted receipt before replacing the old site. Users with expired selections reselect in Configure. Finance continues to use its own evidence flow.

Installation admission, disconnect fences and published email history remain governed by their normal permissions. [ERP connector contract](connector-contract.md) · [Connector ADR](https://github.com/MainSequenceCorp/GoogleConnector/blob/main/docs/adr/0003-connector-owned-google-record-review.md)
