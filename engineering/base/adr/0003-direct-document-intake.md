# ADR 0003 · Direct ERP originals and extraction coordination

30 December 2026. Decision for local implementation on API main `baeb408`.
[API #32 and HTTP contract](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/32#issuecomment-8235581374)
coordinates the [site and relationship map](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/19).
The service contract is [DocumentIntelligence HTTP v1](https://github.com/MainSequenceCorp/DocumentIntelligence-backend/blob/7c6c713/docs/contracts/README.md)
at di-v0.1.4, with verification notes at 0658337. The newer c2fa302 checkout
commit has separate changes. This caller does not depend on them.

## Responsibility

Previously a Drive original reached Finance through Settings and an existing
invoice could own a file. Neither operation registers a general ERP original.
Keep both paths intact. Reusing an invoice ID would require a purchase before
classification. Giving the site service credentials would bypass ERP scope.
Instead Base registers a person's directly held original before extraction.
The person may replace a document explicitly. No Finance draft, link, claim,
payment or posting results from this operation.

```mermaid
flowchart LR
  Drive --> Settings --> Finance
  Company --> Document --> Revision --> Outbox
  Revision --> PrivateOriginal
  Outbox --> Check{Scoped duplicate or stale head?}
  Check -->|yes| Stop
  Check -->|no| DI[DocumentIntelligence v1]
  DI --> Verify{Check version, run, pages and policy}
  Verify -->|matches| Reference[Private result reference]
  Verify -->|mismatch| Hold
```

DI owns inference and private results. ERP has no direct model invocation.
Finance contributes only a scoped original-existence check. The site should
display a company-local document number and revision, distinguish history
from the head and keep direct statuses separate from Finance review decisions.

## Storage and invariants

Base revision 0007 adds three platform-managed tables outside the editable
catalog. All identifiers below are UUIDs unless indicated, times are UTC, and
all fields are required unless described as optional.

* Document has a generated uid, environment_uid, operating_company_uid linked
  to an active Base company, authenticated actor_uid, positive integer number
  unique in the Environment and company, and positive integer head_revision.
  The company serializes number allocation. Owner, company and number never move.
* DocumentRevision has a generated uid, document_uid FK and positive integer
  revision unique within the document, opaque request_uid and SHA-256 request
  fingerprint, source (upload or artifact), immutable private original_uid,
  SHA-256 digest, media type, positive byte_length and page_count and created_at.
  A scoped operation ID binds retries to the actor, Environment and request.
  Immutable snapshot content is authorized and verified before admission.
* DocumentOutbox has one revision_uid FK as primary key. Its monotonic integer
  version fences workers. Status and optional retry time govern eligibility.
  Application-pinned installation and extraction settings identify the caller
  and request. Nullable service document, version, batch and implicit run UUIDs
  support recovery. A validated run identifies the private result. No response,
  file name, extracted value, quote, line item, citation, model output, signed
  URL, provider token or arbitrary exception belongs in these records.

Use MetaTables guarded transactions for registration and for every outbox
transition. Store the verified immutable original first. A failed transaction
can leave an unreferenced private file. Never delete on an uncertain commit.
No data migration or import of existing invoice files. Rollback disables the
capability and preserves all rows and private originals. No destructive downgrade.

## Contract, authorization and recovery

Use the linked `base.document-intake@v1` contract under
`/api/base/v1/documents/`. The Finance readiness hint only advertises discovery.
Capabilities recheck the authenticated actor and explicit company grants.
Reject unconfigured callers, mismatched Environments and actors, archived
companies, stale heads and non-canonical or invalid media. The authenticated
Artifact alternative pins a permitted object UID and sha256 snapshot. Never
resolve arbitrary UIDs, paths, URLs or mutable aliases. The upload variant
accepts a canonical bounded Base64 representation of a PDF, PNG or JPEG.
Show no untrusted private values in validation errors. The service binding
and private storage are server configuration. Hosted use stays off until its
own deployment, identity, grant, retention and storage verification.

For example, after revision 7 a writer submits revision 8 with expected head
7. Verify bytes, scope and permissions. Atomically advance the head, insert
the immutable revision and queue its work. A lost response with the same
request returns revision 8. A different request with head 7 conflicts.
A duplicate of a confirmed connector original, or of a prior direct upload,
has a history row with status duplicate and no dispatch. Recheck before the
external mutation. Only a current leased revision can begin work.
Register an opaque service document, pin a historical version without
advancing the service head, and recover the exact implicit run using the
source revision. Preserve invocation keys across lost responses and look up
the version before replay. Never request an explicit rerun. Pin purpose,
profile, policy and requested fields. Verify version and result identity,
digest and complete page coverage. Warnings require review. A late reply for
7 cannot advance the head, select a different run or change revision 8.
A stale lease cannot overwrite another worker. Polling respects retry delays.
Explicit sync offers foreground recovery without granting a worker a person's
identity. A scheduled consumer must use the same scoped coordinator and grants.

Verify locally with ready SQLite and a known DataSource. Cover exact replay,
stale edits, scope and grant denial, Artifact snapshot drift, orphaned leases,
lost receipts, late runs, status and result mismatch, Drive deduplication,
metadata privacy, browser projections and unchanged Finance counts.
No hosted extraction, provider call or authorization is implied by a fixture.

## Local implementation and verification

Implemented on the local API checkout based on `baeb408`. The current
[operator and client guide](../../../docs/base/index.md) covers the exact
routes, operator grant, file limits and recovery command.

* `src/erp/base/metatables/__init__.py` registers Document, DocumentRevision
  and DocumentOutbox. Their physical names are `erp_base__document`,
  `erp_base__document_revision` and `erp_base__document_outbox`. The frozen
  migration is `0007_direct_documents.py`. The revision UID is UUIDv5 of
  Environment, actor and request key. It is the outbox primary key.
  The optional result_uid points to the verified run's private result route.
  The grant's installation_uid and binding_digest pin the identity and
  extraction configuration. A retry_at UTC timestamp doubles as lease expiry.
* `api/erp/base/documents.py` enforces explicit direct-person access, module
  policy, Base read, Finance read, matching DataSource and company. Writes
  also require the writable grant and Base write. `api/erp/finance/main.py`
  provides a discovery hint only. The API exposes neither raw DI output nor
  direct private storage access. `src/erp/document_parser.py` is the same
  isolated parser used by Finance and Base.
* In `src/erp/base/documents/`, `Intake.register` reads back an immutable
  private copy before committing metadata. `Vault` partitions by Environment,
  actor and company. The private file key derives from revision UID and
  digest. For Artifact originals, original_uid is the authorized source
  object. For uploads, it is the private file key.
* `src/erp/finance/direct_originals.py` checks confirmed v1 and v2 deliveries
  only in the same Environment and company. Direct matches include active
  heads, completed or held extractions and already registered pending runs.
  Identical replacement of the same pending head returns 409 and leaves
  the operation eligible. A failed check or abandoned unsent revision does
  not block later submission. A duplicate row alone cannot reserve bytes.
* `Intake.sync` acquires a 120-second lease in one guarded transaction.
  `Intelligence.advance` checks capabilities and remote head 0, registers
  without advancing the DI head, recovers by exact source revision and
  verifies private result identity, policy and all pages. The completion
  transaction fences the same outbox version. A superseded operation can
  finish its own history only. `scripts/erp/base/drain_documents.py` runs
  bounded passes through the same HTTP contract. No schedule is installed.

See [the verification record](../verification.md) for the SQLite, wire
and browser evidence and remaining release gates.
