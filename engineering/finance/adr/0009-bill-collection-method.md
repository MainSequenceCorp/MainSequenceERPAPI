# ADR 0009 · Vendor bill collection instructions

15 December 2026. Local decision for the issue draft “Preserve invoice collection
methods separately from payment confirmation”. No release or data repair authorized.

## Context and boundary

Finance's verified synthetic mail fixture includes “The amount will be charged
automatically.” Wire 1 currently has no field for this instruction. Invoice
posting, recurring debit approvals and bank settlement have separate evidence,
permissions and versions. Deriving paid status, a mandate, a due date or a
future instruction from one of those other facts would misstate the bill.

    Before   cited vendor bill → invoice and original → accounting lifecycle
    After    cited vendor bill → same invoice and original → same lifecycle
                             ↘ cited collection instruction → versioned correction
    Legacy   verified saved original → explicit backfill → same instruction journal
    Unknown  absent, unclear or conflicting evidence → no inferred method

One Finance vendor invoice may have one current optional collection method and
many historical decisions per verified Environment and invoice UID. The
supplier and operating company scope the evidence. The method is a term,
never a Payment, allocation, settlement permission, posting trigger or Bank
Movement. No entity or relationship is added to the accounting ledger.
Request Main-Sequence-ERP map and form review, list/detail display of the
instruction alongside the independent status, and browser checks through its
dependency issue. GoogleConnector owns source selection and extraction.

## Decision and interfaces

Use the existing append-only Finance 0012 decision journal. A separate version
avoids invalidating accounting approvals on an informational change. Adding
a mutable invoice column would instead couple corrections to those approvals.
Keep actor, operation, provenance, source digest and version without copying
mail, quotations, payment identifiers or document contents into the journal.
Retain existing original document history. Scope every decision by Environment,
invoice and company. Corrections can expressly clear a method.

* Extend erp-mail-contracts 0.1.7, wire 1, for incoming vendor bills alone.
  Accept optional `record.collection_method` as `automatic_charge`,
  `direct_debit`, `bank_transfer`, `card` or `cash`. Require an explicit
  citation and reject unsupported assertions. Absence stays unknown.
  Keep Settings admission and delegated actor checks on the existing mail
  import. Append the initial decision in the invoice transaction. Preflight,
  duplicate mail and receipt recovery never overwrite a later correction.
* Extend Finance v1 GET invoice list and detail with a nullable method,
  provenance and method version, retaining the current accounting fields.
  Project only the latest scoped decision under Finance read authority.
* Add a direct person PUT to `invoices/{uid}/collection-method/` requiring
  Finance read and write, invoice and method version fences, a request UID
  and explicit execution. Preview is read-only. For backfill require a
  previously imported vendor bill and a verified unchanged original with one
  unambiguous instruction. Never override an existing decision. For correction
  allow an authorized person to set or clear the term. Deny voids. Guard the
  invoice and journal in one transaction. Retry the identical request after
  uncertainty and re-read the current invoice. Changes to accounting still
  use the existing post, allocate, reverse and void operations.

## Rollout and checks

No schema migration or startup repair. Roll out the receiver before a producer
can send the new field. Publish the compatible wheel separately after approval
and verify the consumer through a linked issue. Roll back by disabling emission
before returning to the earlier receiver. Preserve decisions on rollback.
Exercise old commands, exact citations, ambiguous originals, denial, conflict,
preflight, replay after correction, version fences, original integrity, posting,
partial allocation, reversal and void with synthetic local SQLite fixtures.
Hosted runtime and real document repair are outside this decision.


## Package release amendment · 15 December 2026

[Issue #24](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24)
now tracks this change. The owner approved the private
[0.1.7 package release](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.7).
The receiver rollout, consumer adoption and any data repair remain separate.
The [migration guidance](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24#issuecomment-7731685750)
includes the schema check and fallback for mixed receivers.
