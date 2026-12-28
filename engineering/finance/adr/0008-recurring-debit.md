# ADR 0008 · Recurring debit approval

13 December 2026. MainSequenceCorp/MainSequenceERPAPI#17. Local decision.
No permission to settle is granted by installing this change.

    Uncorrected booked debit → unique structured reference → strict path
                           ↘ no reference → optional policy and independent proof
                            ↘ conflicting reference or weak evidence → review
    Eligible → recheck inside guarded transaction → one payment and allocation

Retain the strict matching operation. The alternative requires an explicit
Finance approval scoped to account and observed merchant, a current
Directory mapping, one verified open bill, a bounded date window and
identical independently verified mandate or billing account references.
A human with configuration and posting rights records corroboration
against the exact invoice, movement, policy and mapping versions. Keep
only a digest of those references and a durable evidence citation. Reject
conflicts, split charges, reversals, other payments and competing candidates.
No AI output grants payment authority. Require a live connector grant,
posting rights, automatic enrollment and owner-side revalidation. Approval
for one movement cannot authorize a different one.

Record decisions and corrections in the append-only Finance 0012 journal.
Recompute when invoices, postings, identity or evidence change. The Banking
connector can read changes and re-evaluate outstanding bookings through
its authorized API. No background worker runs in ERP. To opt out, revoke
the policy or explicitly exclude a movement. Recover a lost result through
the existing operation UID. Reverse allocations before voiding payments.
Preserve the journal and prior postings on rollback. Display distinct
observation, evidence, suggestion, exclusion and payment relationships
through MainSequenceCorp/Main-Sequence-ERP#7 and BankingConnectors#1.

## Advisory review boundary

BankingConnectors#4 may submit an invoice suggestion to the read-only
eligibility operation. Validate the active grant, booking and candidate
scope, current versions, decision fingerprint and a bounded list of
available field names. The proposal carries no values or raw documents.
A valid suggestion confirms only that the cited fields exist on a
candidate returned by Finance. Keep the eligibility result independent
of that suggestion. Neither the approval journal nor a settlement command
accepts it. No model or connector can use it to record evidence.

### Legacy placeholder accounts

Finance must evaluate source evidence before treating a party UID as an
assignment. An unassigned merchant cannot receive blanket correction,
approval or automatic settlement. Return unassigned_merchant and
can_configure=false to Directory and Finance. Preserve the movement.

## Independent evidence amendment · API #19 and #20

Use sidecar commands in the existing authenticated Finance mail and
Banking workflows. Preserve wire 1 and mail 0.1.6. A mail source submits
only the invoice observation tied to its actor, installation, generation,
company, event, file and invoice. An active bank grant submits only the
booking observation tied to its account, accepted source and evidence digest.
Retain keyed comparison digests and provenance rather than reference values
or citation text. Require explicit permission for source-based use in an
account rule. A raw observation, a model suggestion or an approved rule
alone never establishes a payment. A human exclusion or conflicting proof
wins. Require current validity, independent source identity and one exact
posted balance. Pin both journal versions at settlement. Revoke a source
observation with a higher version. Revisit outstanding charges through the
existing cursor scan after authorized evidence changes. No provider pull
or autonomous payment worker is introduced.

An unresolved booking retains its own stable movement identity. A descriptor
must come from that booking and remains display-only. Directory decisions
control canonical reuse. A verified person may explicitly attribute one
otherwise anonymous booking. This does not turn a shared placeholder into
a supplier alias. Preserve historic party IDs and versions.

```mermaid
flowchart TD
    Bill[Verified invoice source] --> Proof{Independent references agree?}
    Debit[Authenticated booked source] --> Proof
    Proof -->|No| Hold[Wait for evidence]
    Proof -->|Yes| Validate{Current policy, identity and balances?}
    Validate -->|Yes| Guard[Revalidate and settle once]
    Validate -->|No| Hold
    style Hold stroke:#b42318,stroke-width:2px
```

Revoke rules and retain journal records on rollback. Frontend #7 shows
observations, independent approval and final outcome separately.
