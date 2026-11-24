# ADR 0003 · Extract Google Workspace into an independent connector

**Date** 18 November 2026

**Status** Proposed. The working-tree implementation moves Contacts, Gmail
and Calendar to GoogleConnector. Live Google consent and reads passed on the
isolated loopback stack for all three. The three-service test verified CRM
writes and closure using a synthetic Google provider. Hosted rollout remains
pending.

**Local implementation amendment** · GoogleConnector ADR 0003 moves Google import review and pending evidence into the connector and defines the retirement of CRM’s Submitted records flow. The destination module still authorizes and records each insert. [Connector-owned Google record review](https://github.com/MainSequenceCorp/GoogleConnector/blob/main/docs/adr/0003-connector-owned-google-record-review.md)

## Decision and current deployment

Apply [ADR 0002](0002-provider-connectors-and-intake-ports.md) in one Google
Workspace CodeRepository with its own FastAPI release, private credential storage, migration
provider and migration Job. Group Google Contacts, Gmail and Calendar in this
connector. Keep CRM and Business Directory business workflows in the shared
ERP site. [The accepted Gmail product decision](../../../docs/crm/google_workspace_module/adrs/0002-selected-email-history.md)
continues to govern mail review, sharing and synchronization.

GoogleConnector owns Google OAuth, Contacts and other Google Workspace reads.
CRM calls the fixed approved release in the Environment to redeem review
claims or authorize an exact person-present Gmail read. CRM owns resulting
records, review, publication, enrollment, source identity and audit.
[ADR 0001](0001-user-preferences-and-module-activation.md) and ADR 0002
govern independent Settings access for Contacts, Gmail and Calendar. Each
user onboards and adds approved scopes to one connection for the same Google
account. A disabled or unavailable integration leaves the rest of ERP
usable. The retired CRM Google source routes direct callers to Settings.

| Responsibility | Target owner |
| --- | --- |
| Google Web OAuth client credentials and exact redirect URI | Google connector's private OAuth client MetaTable, scoped to the approved Environment and installation. |
| Google OAuth endpoints, attempt state, actual granted scopes, refresh, revocation and credential storage | GoogleConnector and its private MetaTables namespace. |
| People reads, Gmail correspondent and message retrieval and parsing, Calendar listing and event reads | Google connector, exposed as bounded capability-specific reads and scoped review evidence. |
| Contact matching and create/link, Calendar Interaction review and update, source links and audit | CRM intake, invoking the authoritative Contact-owner command when Base adoption is active. |
| Email publication, shared history, Lead links, follow-ups and selected-thread enrollment and refresh | CRM. The Google connector supplies the authorized Gmail reads. |
| Grant closure | The connector coordinates ADR 0002's lifecycle. The CRM intake and email commands enforce the destination-side generation check in the governed business transaction. |

The original Google implementation was extracted from CRM. GoogleConnector now owns the provider code, credentials, migrations and operator guidance. CRM continues to own the intake and email APIs below. [GoogleConnector](https://github.com/MainSequenceCorp/GoogleConnector)

## Connector-owned OAuth client credentials

GoogleConnector owns its OAuth registration, callback and private consent records. The [Google Workspace setup](https://github.com/MainSequenceCorp/GoogleConnector/blob/main/docs/setup.md) guide records the configuration and cutover evidence. CRM owns the destination grant fence and business-record permissions.

## Google intake and disconnect parity

- Offer Contacts, Gmail correspondents and Calendar as distinct bound
  workflows. Preserve Calendar discovery and partial-scope behavior. The
  connector returns normalized candidates and workflow-scoped claims. CRM
  keeps Contact create/link, Calendar Interaction create/link/update where
  applicable, skip, match results and current record/version checks.
- Replace the old Google grant row check in CRM only after the destination
  fence accepts the exact connector generation in the same governed write as
  the Contact or Interaction, source identity and audit. Apply the same fence
  to captured mail and selected-thread refresh. Keep ADR 0001's module-policy
  guard and Gmail's enrollment/version guard in those transactions.
- Google disconnect closes local source access and pending consent attempts,
  then closes destination fences under ADR 0002. Keep **Disconnect pending**
  visible until CRM has durably closed its fence. Once disconnected, stale
  claims and late OAuth completion cannot write, including after reconnect to
  the same Google subject. Existing Contacts, Interactions, email and Lead links
  remain. Report Google revocation separately and settle attempts that might
  affect the new grant before accepting new consent.

Google revokes an account's OAuth grants across clients in the same Google
Cloud project. Use one connector grant owner for that project and account.
Turn individual workflows on or off in ERP Settings without revoking
the connection. Disconnect closes all admitted workflow fences before the
connector revokes the shared grant. Additive authorization preserves the
existing grant generation only when the same account retains previously
granted capabilities. Use hosted re-consent or a verified governed transfer
to transition old CRM grants after approval.
[Google OAuth token revocation](https://developers.google.com/identity/protocols/oauth2/web-server#tokenrevoke)

## Gmail review and publication

Keep Gmail search and pre-import preview private to the verified mailbox
owner with CRM permissions. Search remains a bounded metadata read. For a
selected message or conversation, show the same bounded plain-text content in
the authorized review surface. Reuse the existing page, byte and message
bounds, pagination, content sanitization and 15-minute review lifetime.
Provider tokens and raw payloads stay private. Review itself creates no CRM
history.

CRM establishes the reviewed destination context using its current record
permissions and version checks. It binds the Contact, optional Lead, Company,
Deal and Interaction as applicable, with the relevant versions and the
`shared_crm_readers` audience. Direct browser preview carries a
CRM-authorized context reference bound to that actor, binding and audience.
The Google connector verifies this reference and seals the review for the
CRM publication workflow using ADR 0002's binding and grant generation.
Include the exact provider thread, the reviewed message IDs and their content
fingerprints, and the CRM context reference. The user sees the exact selection,
CRM context and audience before confirming publication.

Keep the existing one-message command and the selected-conversation command.
The latter takes the exact subset of message IDs the user chose from the
reviewed page. On commit, CRM checks the verified actor, existing permissions,
context, audience and allowed selection. Fetch the selected content
authoritatively and compare message identities, thread and fingerprints
against the review. Changed content or CRM context requires fresh review.
Persist the selected batch, its source identities, optional Lead association
and audit atomically under the current policy and grant fences. Preserve
existing duplicate reconciliation and saved history visibility. Publication
leaves future-reply synchronization off unless the owner previously enrolled
the thread through the separate selection command.

[Existing preview and fingerprints](../../../src/erp/crm/emails/gmail.py) ·
[Existing publication commands](../../../src/erp/crm/emails/service.py)

## Owner-selected thread refresh and MCP

CRM keeps the enrollment toggle, thread ownership, exact saved provider thread
and future-reply cutoff. Only the mailbox owner with the required CRM
permissions can change enrollment or refresh that source. Enabling and
refreshing require a current Google grant. The owner can stop sync when
their Google grant is unavailable.
Use the existing bounded refresh behavior from the visible email reader and
explicit REST and MCP actions. Preserve its progress and remaining backlog
reporting. Scope reads to new, eligible messages for the enrolled thread.
Reconnect preserves the saved thread selection and cutoff. Explicit
re-enrollment after stopping establishes a new cutoff.

CRM checks enrollment and its expected version before eligible body reads and
again with the policy and grant fence in the final governed write. The
connector reads Google only within the authorized account, exact thread,
cutoff and message scope. Stopping prevents further source reads for that
selection and fences pending writes. Shared CRM readers can still read saved
history according to CRM permissions.

Keep the existing [CRM REST routes](../../../api/erp/crm/email_routes.py) and
[MCP facades](../../../api/erp/crm/mcp_tools.py),
including browser-to-MCP review compatibility, both import shapes,
`crm_email_thread_set_sync` and the `crm_email_thread_sync` mutation. A
person-present REST or MCP call that needs a fresh Google read must first
verify the person and the action in CRM. Use a purpose-bound application
authorization under ADR 0002 for these release-to-release calls. The
connector checks CRM's exact workload identity and a short-lived proof signed
by CRM for that connector. Bind the verified person, Environment,
installation, workflow, current account and grant generation, operation and
approved read parameters. For refresh the authorization carries the exact
thread, cutoff and selection version. Require a fresh CRM selection check
before admitting each eligible body retrieval. Keep the provider read and
the CRM write independently authorized.

CRM signs the exact Gmail read with Ed25519 and a 30-second lifetime.
GoogleConnector verifies the configured CRM workload, connector release,
actor, Environment, installation, binding, grant and arguments hash. For
selected-thread refresh it checks the live CRM enrollment immediately before
each eligible body read. The local stack uses separate listeners and a
separate signing key pair for each run.
Unattended mailbox sync and new Agent or MCP surfaces remain separate design
work.

## Provenance and cutover

Keep adapter ID `google-workspace-v1`, the existing actor-and-Google-subject
account key and the CRM source connection UID for an established account.
Preserve existing People, correspondent and Calendar external IDs and Gmail
thread and message IDs. Verify same-account reconnect against old fixtures
and inspect legacy account switches before assuming the source links need no
migration. A different account needs its own source identity. Saved results
must reconcile through existing links across cutover and rollback.

1. **Extract seams locally.** Isolate provider reads and claim validation
   while keeping the current CRM grant and transactional guards. Preserve the
   existing Contacts, Calendar, Gmail and MCP contract tests.
2. **Run the new connector and CRM locally.** Use verified SQLite DataSources
   for both applications, separate application bindings and the loopback
   transport. Exercise Contacts review and intake first. Then verify all
   Google scopes and flows, including cross-process grant closure, Gmail
   selected publication and owner refresh.
3. **Prepare a hosted pilot.** Validate the candidate workflows and
   migration-before-API ordering. Obtain explicit approval using local
   evidence before deploying the pilot. Register the exact public OAuth
   callback on the ready connector release, provision its private OAuth client
   row, and verify issuance, callback admission,
   partial scopes and the required Google app verification. Verify real
   release invocation and current module-access policy before switching any
   live binding.
4. **Transfer each live connection through one authority.** Establish parity
   for all affected capabilities and callers before moving the binding. Plan
   explicit re-consent or a governed credential transfer that proves OAuth
   client and ciphertext compatibility. Quiesce legacy grant mutation and
   coordinate disconnect and rollback before enabling another writer. Preserve
   provenance and keep the legacy callback and data available for the verified
   rollback window. Move live bindings only with explicit approval.
5. **Retire the legacy provider layer.** After parity and rollback
   verification, remove CRM's Google OAuth endpoints, ingress, secret access
   and provider code. Retire CRM-owned OAuth tables with a new CRM revision.
   Preserve applied revision `0008` and its historical ownership. Keep CRM
   review, import and sync commands and user documentation.

## Acceptance

- Run the existing [Google integration tests](../../../tests/erp/crm/integration/test_google_workspace.py)
  and [email parity tests](../../../tests/erp/crm/integration/test_emails.py).
  Verify Contacts, correspondents, Calendar selection and updates, and same
  account versus different account reconnect in the real local persistence path.
- Verify that the connector persists and reloads its encrypted client row,
  rejects a duplicate provisioning attempt and leaves client credentials out
  of browser and Settings responses.
- Run ADR 0002's disconnect race and failure cases against both reviewed
  record intake and Gmail writes. Test stale completion after disconnect,
  stale claims after reconnect, provider revoke failure and reopening under a
  new grant generation.
- Review a conversation, pick a subset, publish the exact selected batch to
  its CRM context, and read it through a second permitted CRM user. Verify
  wrong actor, stale context, changed content, unreviewed IDs, duplicate
  retries and a failed batch write. Confirm the reader cannot see private
  source results or change the owner's sync enrollment.
- Enable sync for one saved thread, verify only eligible future replies arrive
  and prove concurrent stop or disconnect fences an in-flight refresh.
  Exercise the same rules through existing REST, MCP and reader refresh.
- Prove that Settings disables Google use while CRM retains its configured
  target, and that users can independently leave it disconnected. Verify ERP
  availability with the connector absent, disabled and unavailable.
- Run the CRM documentation and pre-push gates when implementing or publishing
  the change. Hosted callback, real-account and deployment checks remain
  separate from local contract evidence.
