# ADR 0002 · Scoped supplier identity

13 December 2026. MainSequenceCorp/MainSequenceERPAPI#16. Local decision.

A merchant and a supplier can represent separate organizations. Preserve both
observations, previous payments, invoice references and original files. The
Directory owns an append-only, versioned resolution per Environment, company,
source, observed party and optional bank account. An existing bank alias
does not by itself establish the legal party. Neither a shared brand nor a
matching amount authorizes an identity change.

    Bank observation ──┐
                        ├─ evidence → resolved, provisional or conflict
    Invoice supplier ──┘                     ↓
                            corrected scope → recheck open records

Require base.configure and active Directory references to approve, correct
or revoke a scoped mapping. Banking additionally requires a verified account
from Finance. Record an independent evidence reference. Reject conflicting
identifiers and stale versions. Give the scoped decision precedence only
while supporting facts remain valid. A validated jurisdictional identifier
or a verified legal alias may support approval. Unverified names stay
provisional. A correction invalidates prior candidate decisions and never
edits the observations. Retain the separate, existing merge operation.

Base 0006 adds a supplier resolution journal without backfilling legacy
aliases. Roll back by revoking mappings and disabling the feature while
preserving history. Display both entities and the scoped edge, including
the decision and correction history, under MainSequenceCorp/Main-Sequence-ERP#6.
BankingConnectors#1 and GoogleConnector#6 consume the canonical decision.

### Legacy placeholder accounts

A bank debit may point at a shared fallback organization without either a
counterparty name or a fingerprint. Without a trusted creation receipt or
legal identifier, that reference is unassigned. Do not infer identity from
a label. Suppress blanket corrections and retain the original party on
each booking. Require independent assignment to an identified merchant.

## Independent issuer and intake amendment · API #18 and #19

A matching printed seller number identifies a candidate only. Before
creating an organization, resolve a current scoped decision or an exact
active legal organization. Preserve earlier authorized mappings and legal
aliases. A new printed name or merchant descriptor cannot create a vendor.
Keep the booking, its source identity and original evidence. Resolve it
later by account and current assignment. One movement may have only one
current operator-approved association. Never rewrite a historical booking.

A Directory administrator may submit the signed response of an independently
approved legal authority. Trust only pinned Ed25519 public keys with a
configured jurisdiction and identifier type, exact issuer and audience,
signed scope, entity name, identifier, issue date, expiry and event ID.
Trust no key supplied in a request. Missing authority is a denial. No
network disclosure of identifiers occurs. Reusable validation is scoped to
company and Environment, uses the Directory journal and exact current party
version, and never authorizes payment. An active claim may create the
uniquely identified organization with base.write. Serialize first claims
by normalized identity. Any ambiguity, stale identity, revocation or expiry
blocks reuse. Retain the receipt digest and minimum validation metadata.
Revoke before rollback and keep the audit trail. Legacy name-only records
stay provisional. A correction invalidates subsequent decisions and
initiates Finance reconsideration for originally authorized imports.

```mermaid
flowchart TD
    Source[Merchant or invoice] --> Known{Verified legal identity?}
    Known -->|Yes| Reuse[Reuse active organization]
    Known -->|No| Trust{Independent authority available?}
    Trust -->|Verified| Register[Resolve or register once]
    Trust -->|Missing or conflict| Hold[Retain observation]
    Hold -->|New evidence| Known
    style Hold stroke:#b42318,stroke-width:2px
```

Business Directory shows the observation, verified seller, proof validity
and reasons independently. Finance consumes current versioned assignments.
Request frontend map review via MainSequenceCorp/Main-Sequence-ERP#6.

## Exact bank merchant aliases · 13 December 2026 · API #22

Previously a bank assignment required the observed party or a fingerprint.
An operator may now confirm an exact merchant from a saved debit, even when
the next booking has a different ID and no party. Base owns a separate
`merchant_alias` stream in the existing 0006 journal. Its key combines the
Environment, company, account, installation, adapter, source account and
normalized merchant. Finance supplies the saved observation and provenance.
Accept a whole merchant token or the bounded merchant field in a recognized
E-COMM card record. Never search arbitrary text or infer identity from price.
Require a unique source and reject placeholders and competing evidence.

```mermaid
flowchart TD
    A[Saved or later debit] --> B{One exact merchant in scope?}
    B -->|No| C[Keep for individual review]
    B -->|Yes| D{Current approved alias?}
    D -->|Missing| E[Operator checks supplier, scope and evidence]
    E -->|Confirm once| F[Append Directory decision and reload]
    F --> D
    D -->|Conflict or withdrawn| C
    D -->|Yes| G[Show supplier and original merchant]
    G --> H[Check posting and payment separately]
```

A direct person with both configure permissions submits a versioned PUT
to the movement's merchant-alias resource. Guard the account, movement,
source, Directory references and stream version in one transaction. Bind the
request ID to actor and payload. Corrections and revocations append events.
A movement-specific override takes priority. A stale or contradictory
assignment stops reuse. No party creation, merge, issuer approval, posting,
payment or rule change follows. The existing open-item feed reads the new
decision fingerprint on the next check. Disable writes and revoke aliases
before rollback. Retain the journal. No backfill or new schema is required.
MainSequenceCorp/Main-Sequence-ERP#9 owns the form and map.
MainSequenceCorp/BankingConnectors#7 owns downstream scheduling.

For a later manual settlement using a suggested supplier, Finance accepts
the optional alias ID and version as a pair. It rechecks the supplier and
locks the decision with the payment transaction. A changed alias invalidates
the suggestion. A replay of an already committed settlement still returns
its original receipt. Keep the explicit payment review and permissions.
