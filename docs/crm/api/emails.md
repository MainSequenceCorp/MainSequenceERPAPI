# Email history API

**Status** Email history is deployed. The GoogleConnector provider cutover is
implemented locally and awaiting hosted verification.
The manual Google workflow publishes one reviewed message at a time. Historical batches and explicit Lead associations have a separate design. [Selected email history ADR](../google_workspace_module/adrs/0002-selected-email-history.md)

All core routes use the verified effective caller. `GET` requires `crm.read`.
Manual creation additionally requires `crm.create`. Gmail source operations
require the Gmail integration in shared ERP Settings, `crm.transfer.import`,
and read. Import additionally needs create, and enabling and refreshing sync
also need edit. The mailbox owner can stop a saved selection with read and
edit access while the provider connection is unavailable.

`crm.read` admits shared saved history, including bodies, across the authorised
CRM instance; the importing actor is provenance and source-sync authority, not a
read-visibility restriction. All list/detail/search/MCP reads use this same policy.
Only the connected owner can search/preview/import from their Gmail account.
Import must explicitly describe the shared audience; Gmail source access is
never granted to other users by an email record or its original URL.

For a manual message import, GoogleConnector verifies the grant and keeps the
preview private. The mailbox owner chooses a versioned Contact and any Company
or Deal, then explicitly publishes the message to shared CRM readers. CRM
validates the fingerprint, grant and destination versions before saving.
A published message starts with thread sync disabled. Reconnecting the same
mailbox preserves its existing source associations. [Connector calls and receipt cutover](google-workspace.md)

| Method | Path | Behavior |
| --- | --- | --- |
| GET | `/api/crm/v1/email-messages/` | Metadata collection with authoritative `items`/`pageInfo`; bodies are excluded. |
| GET | `/api/crm/v1/email-messages/discovery/` | Canonical resource discovery, no bulk actions. Rejects page/sort presentation parameters. |
| POST | `/api/crm/v1/email-messages/` | Manually record email; source provenance is server assigned. |
| GET | `/api/crm/v1/email-messages/{uid}/` | Body, addresses, provenance, CRM links, thread selection/version and open follow-up. |
| POST | `/api/crm/v1/email-messages/{uid}/follow-up/` | Create/reuse open Task, optionally update its Contact's Lead next action atomically. |
| POST | `/api/connector/v1/mailbox/search/` | Search bounded Gmail metadata in GoogleConnector. |
| GET | `/api/connector/v1/mailbox/messages/{message_id}/` | Preview the selected message privately and return its fingerprint. |
| POST | `/api/connector/v1/record-import/selections/` | Open a private message review. |
| POST | `/api/connector/v1/record-import/message/{uid}/resolve/` | Publish after the user confirms its destination and audience, or dismiss the review. |
| POST | `/api/crm/v1/email-messages/intake/imports/` | Completes an explicitly confirmed publication using an unexpired pre-cutover receipt. |

Collection parameters: `page_index`, `page_size` (1–100), `search` (subject,
addresses and normalized body), `ordering` (`sent_at`, `subject`, optionally
prefixed by `-`), and JSON `filters` with Contact, Company, Deal, Interaction or
thread or explicit `lead_uid` UUID. Discovery accepts only semantic search/filters. Unknown fields fail.

Manual creation requires `contact_uid`, `sender: {email, name?}`, `subject`, and
`body_text` (up to 100,000 characters). Optional fields are `to` and `cc` address
arrays (up to 100 each), `sent_at` with timezone, HTTPS `original_url`,
`company_uid`, `deal_uid`, `interaction_uid`, and `lead_uid` with its
`expected_lead_version`. Selecting a Deal requires its
Company. An existing Interaction must be active, kind email, include this Contact
and match that context. Provider IDs and actor/provenance cannot be supplied.

Gmail search accepts `query`, timezone-aware `time_min` and `time_max` no more than 90 days apart, and an optional page token. Fetch a message by its ID to preview it privately. Start a selection with the message ID and fingerprint. Publish with the review version, a versioned Contact, optional versioned Company and Deal, and the explicit shared audience. A changed message requires a fresh selection. The provider message ID identifies the email within its source account. An RFC Message-ID can occur in several accounts.

Follow-up accepts `text`, `due_at`, `owner_uid`, optional `existing_task_uid`
with `expected_task_version`, and optional `lead_uid` with `expected_lead_version`.
Task and Lead must concern the email's Contact. An existing Task must be open;
reusing preserves its business fields and only adds the source reference. A
previously linked open Task is reused by default. Creates require create and edit;
reuse needs edit. Task, optional Lead linkage and audit commit together.

The CRM MCP exposes `crm_email_messages_list`, `crm_email_messages_get`,
`crm_email_messages_create` and `crm_email_messages_follow_up` under the same
permissions. The detail includes the audience, creator, source owner and
possible duplicates across accounts. `crm_email_import_submission` publishes
one reviewed message from a valid connector commit reference. It requires the
Gmail integration, `crm.read`, `crm.transfer.import`, `crm.create`, and the
explicit `shared_crm_readers` audience. Source search and private review use the
Google Workspace connector.
