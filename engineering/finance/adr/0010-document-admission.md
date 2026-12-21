# 0010 · Supplier document deliveries and review

21 December 2026. Implemented and fixture-tested locally for [API #26](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/26). This decision covers Finance admission and its Settings transport only.

## Existing boundary and decision

At local main 2243e26 plus existing edits, BillImport.run resolves names and references before insert. Invoice.name is unique, but a racing loser gets a constraint error. An invoice original cannot be replaced implicitly. An empty receipt replay is restricted to its creator. EmployeeExpenseSource already retains expense events. None of those operations is permission-filtered delivery history. Duplicating the rule in connectors would leave two first writers. Finance serializes by subject in the existing append-only FinanceDecision journal at schema 0012 and rechecks after a conflict. The connector keeps its own private file IDs, paths, mailbox details, original selection and checkpoints.

```mermaid
flowchart TD
    before[Before · Inbox] --> old[BillImport lookup and save]
    old -->|race or different original| conflict[Error without separate bill receipt]
    after[After · separately admitted Inbox or Drive] --> guard[Check person, installation, company and cited evidence]
    guard -->|denied| none[No write]
    guard --> compare[Compare vendor bills, expenses and retained bytes]
    compare -->|uncertain| review[Private evidence and review receipt]
    review -->|direct person| decision[Link, distinct draft or defer]
    compare -->|known| receipt[Current target and new receipt]
    compare -->|new| plan[Existing Finance owner plan]
    plan --> save[Guarded draft, original and receipt]
    save -->|competing insert| compare
```

No direct model calls. Drive is independently enabled as `google-workspace.finance.drive-import`, capability `drive.erp-import`. Inbox retains `google-workspace.finance.mail-import`. Both require the installed workload and delegated person, active modules, current generation, `base.read`, `finance.read` and `finance.write` for admission. Connector consent and access to a particular file are checked by the connector immediately before submission. The API has no file browser or grant-changing operation.

## Records and commands

Use FinanceDecision (UUID operation key, verified Environment, kind, subject UUID, positive unique version per stream, actor UUID, digest, UTC time and JSON). No DDL, mutation of earlier entries or historical rewrite. The new `document_delivery` stream has a receipt UUID scoped to Environment, actor, installation, source and opaque event. Its JSON holds source, company UUID, positive segment ordinal, original SHA-256, optional verified artifact descriptor, optional resolved supplier UUID, preserved supplier reference and normalized terms, routing and potential target versions. A missing original is resumable. A missing target or uncertain match gives a review. A supplier reference includes its printed series. Match by active canonical supplier and its merged identities, company and buyer, document kind and reference. Verify date, currency, totals, tax, line details, segment and active original before linking. Conflicting previous records go to review, including historical duplicates and cross-kind candidates. A single original can contain several obligations. A changed scan never overwrites it.

`POST /api/erp/v1/integrations/{key}/document-admission/` carries `finance.document-admission@v1`, source, event_uid, request_uid, actor_uid, installation_uid, binding_generation, default_operating_company_uid, segment, original_sha256, assertion (existing vendor assertion), optional invoice_file and execute. Old ImportCommand and mail-import remain compatible. `POST .../document-receipts/` resolves the actor's request after a lost reply. Authorization precedes replay. A different payload under a used operation is rejected. Recovery of a missing attachment uses the same event, new request and matching digest. Only Inbox can invoke its existing posting policy on a newly created bill. Drive and separate decisions create drafts. No settlement operation is called.

`GET /api/finance/v1/document-deliveries/` lists current receipts by target_kind and target_uid or review=true, with zero-based page_index. A Finance reader gets sanitized summary fields, never another person's private identifiers, file bytes, connector identity, citation text or mailbox. `POST /api/finance/v1/document-deliveries/{receipt_uid}/decision/` requires a direct Finance writer, request_uid, expected_version, action and reason. Link requires a permitted candidate, target_kind, target_uid and expected_target_version. Separate requires a new distinct_reference and sufficient prevalidated business terms. Defer leaves an item open. Decisions append the next version guarded against stale targets. `GET .../document-deliveries/operations/{request_uid}/` recovers the actor's authorized command. All routes have application-specific semantics.

## Adoption, verification and reversal

Race two Inbox deliveries of A-104 for EUR 120, discard a reply and recover it. Check two receipts, one confirmed target, at most one posting and unchanged payment and allocation counts. Try Drive first and last, an altered scan, distinct suppliers and companies, a manual record, an expense, a stale link, a denied read and a following unrelated invoice. Check original bytes. Request history and map review, direct decisions and browser verification in MainSequenceCorp/Main-Sequence-ERP#13. Inbox and Drive owners validate their grants and independent checkpoint recovery in MainSequenceCorp/GoogleConnector#14 and MainSequenceCorp/GoogleConnector#15. Publish the tested additive interface before enabling consumers. To roll back, stop use of these new operations while retaining targets, evidence and receipts. Never disconnect accounts or change current mappings in response to an item conflict.

### 21 December 2026 · Drive company selection

The consumer in MainSequenceCorp/GoogleConnector#15 needs a scoped picker
before sending the first document. Expose the same company option fields
as the existing Inbox route under the distinct authorized Drive binding.
Require that binding's installation and generation. Never fall back to Inbox
if Drive is disabled. Read active Base companies with the enrolled person's
permissions. A missing accessible default yields null. No persistence change.

### Identity and review safeguards

Include the Directory's retained supplier names when matching an active
organization. Keep the existing unique-match and tax checks. If several
active organizations fit, hold the delivery. Compare stored party groups
after a merge so a prior invoice remains the only target. A precise
manual invoice without an original needs a link decision to attach it.
Two historical candidates remain unchanged until the operator chooses.
Amounts that fail Finance precision checks and entries with an altered
document segment require review. Use the same reference reservation for
new admissions and distinct drafts so concurrent writers cannot create
a second obligation by routing to the other kind.

## Local implementation and verification

Main `2243e26` plus working-tree edits. No release, migration, workflow
activation or deployment. The authoritative request and response types are
in `src/erp/finance/delivery_contracts.py`. The two Google routes are served
by `document_person`, `document_command` and `document_companies` in
`api/erp/user_preferences/main.py`. The enrolled identity passes through
`mail_import.dispatch`. `Deliveries` in `src/erp/finance/deliveries.py`
owns the plan. Direct history and decisions are in
`api/erp/finance/delivery_routes.py`. `evidence_history.latest` selects
one current version per subject before filtering or paging.

The existing FinanceDecision columns enforce operation UUID and subject
version uniqueness in an Environment. All new data lives in the existing
JSON decision and invoice snapshot fields at Finance 0012.

| Kind or field | Identity and retained information |
| --- | --- |
| document_claim | One scoped company, canonical supplier and case-folded reference. The UUID receipt is a string in the claim. Competing first writers re-read the winner. |
| document_delivery | A positive version per scoped event. The actor and installation are required. The company label, source and digest are strings. Reference, supplier UUID, target kind, target UUID, target version, draft payload and artifact descriptor can be absent while pending or under review. Confirmed, created or existing deliveries include the descriptor. |
| document_retry | A new operation UUID for an already admitted event recovers its current delivery. It adds no history row to the target. |
| Invoice.snapshot | Keep source as inbox or drive, positive integer document_segment and the printed supplier_reference on draft edits. A legacy missing segment defaults to 1. |
| Expense delivery | Keep a digest of validated line and date terms in the delivery because EmployeeExpense stores the total and buyer. A missing comparison remains in review. |

A delivery can identify zero or one Finance obligation. A target can have
many delivery receipts. Only the direct writer can append a link, separate
draft or deferral. No original, claim or earlier version is overwritten.
The owner callbacks in employee_expense_import and employee_expenses commit
the initial receipt in the expense transaction. Drive is excluded from Inbox
recurring proof. Active file checks compare the stored bytes. Staging is
idempotent under an obligation claim and digest. An aborted database write
can leave an unlinked file in artifact storage.

On isolated SQLite, `tests/erp/finance/test_deliveries.py` covered the
two-actor race, lost reply, one stored A-104 original, a changed Drive scan,
defer and separate, versioned link, reverse arrival, employee expense,
manual bill missing its original, duplicate historical candidates, different
supplier and company, a retained merge name, and a following A-105. The
Drive-only picker excluded an archived company and denied a stale binding
and wrong person. See the [API handoff](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/26#issuecomment-7909719183),
[decision fixture](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/26#issuecomment-7909868328)
and [company picker](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/26#issuecomment-7910051660).
The environment and remaining integration checks are in
[Finance verification](../verification.md).
