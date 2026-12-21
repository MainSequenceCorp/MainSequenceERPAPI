# 0011 · Reviewed statement evidence without a live grant

21 December 2026. Implemented and fixture-tested locally for [API #27](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/27).

## Scope

At main 2243e26 plus existing edits, Banking.resolve and commit redeem claims with a live grant fence. Those claims and BankCharges.register stay protected. An uploaded statement carries different authority. Requiring a fake grant risks making an upload eligible for automatic settlement. Reusing the canonical account, source mapping, account version and movement tables allows a genuine feed to arrive later. Finance owns the immutable statement approvals and overlap decisions. Banking owns the restricted original, extraction, page coverage, exact balance verification and user confirmation. No model calls occur here.

```mermaid
flowchart TD
    old[Existing live source] --> grant[Check current connector grant]
    grant --> compare[Compare on canonical account]
    upload[New confirmed upload] --> actor[Check installation, person, mapping and signs]
    actor -->|denied or stale| stop[No movement]
    actor --> compare
    compare -->|exact occurrence| receipt[Link source and record operation]
    compare -->|ambiguous| review[Hold one row for link or separate]
    review -->|versioned decision| receipt
    compare -->|distinct| movement[Save one movement with account guard]
    movement --> receipt
```

## Decision and records

Under `/api/finance/v1/intake/statements/` accept application-owned version `finance.statement-intake@v1` from the Banking installation only. A verified human requester with finance.configure registers a bank or credit_card source via POST accounts/. Supply a stable source UUID, company, approved masked label, currency and keyed fingerprint, and optionally choose an existing Finance account. Never repurpose a live source mapping. POST to the collection with one reviewed row and one operation UUID requires finance.read/write, current installation, mapping and active company. No connection UID, bank login, provider grant generation or payment command is accepted. GET the existing actor-scoped intake/operations/{request_uid}/ to recover an uncertain operation.

BankAccount retains the company, currency, masked label, unique scoped fingerprint and intake counter. BankSourceAccountMap binds one approved source to that account. FinanceDecision at revision 0012 stores append-only statement account kind and row reviews, each with a scoped subject UUID, operation UUID, actor, digest, timestamp and unique monotone version. A row is identified by account, file digest and row ordinal. Store the batch UUID, opaque evidence UUID, exact booking date, signed decimal amount and currency, page and row citations, classification, optional strong bank booking digest, origin user_upload, optional candidate and outcome identifiers. Keep evidence references private to the submitting actor. MovementSource records physical occurrence identity separately from an optional booking identifier. Multiple observations can identify one movement. A changed row cannot replace it. Join only an unambiguous strong identity on the same account with consistent booking facts. Other overlaps require a reviewer. Same-statement equal purchases with different ordinals are distinct. A reversal remains a separate movement. Record an explicit reason and expected review and candidate versions on direct link or separate decisions. Guard the account and mapping when committing, retry races against current evidence, and read back actor-bound requests. No schema change or cross-module write is needed.

Amounts are from the company's perspective. A purchase reduces the account, refunds and card repayments increase it. EUR 100 owing starts at -100. Two -30 purchases, +10 refund and +40 repayment close at -110. A repayment cannot be classified as another purchase. Evidence admission creates no expense, payment, posting, allocation or automatic proof. Existing allocations and live sources survive overlap and reversal.

## Delivery and reversal

Test the example locally with synthetic evidence, dropped replies, partial re-upload, same-value purchases, new source overlap, later live feed, denial, wrong company/currency, stale versions and unmodified posting and payment counts. Request provenance, graph and browser checks through MainSequenceCorp/Main-Sequence-ERP#14 and restricted-original and batch retry checks through MainSequenceCorp/BankingConnectors#9. Roll back by stopping the additive upload and review calls while retaining account identity and recorded movements. Never alter live access, mappings, grants, schedules or connections on duplicate delivery.

### Account discovery and conflicting identities

Use the current Banking account options route with its configure permission.
The original source UUID is connector-owned. An authorized mapped query
must include the approved account even when it falls beyond the first
100 eligible labels. Reject a concurrent incompatible mapping before
returning an account receipt. An identical strong identity on another
ordinal of the same original contradicts distinct row identity. Return a
row-specific correction error and keep both existing evidence and unrelated
rows intact. A live batch must continue after a conflicting item.

## Local implementation and verification

Main `2243e26` plus working-tree edits. No migration, release, grant
activation or deployment. Request and response models live in
`src/erp/finance/statement_contracts.py`. `Statements` in
`src/erp/finance/statements.py` authorizes mappings, compares evidence and
plans movements. `api/erp/finance/banking_routes.py` separates verified
connector submissions from direct-person review. `Banking.save_source_mapping`
accepts an atomic completion hook. `Banking.resolve`, live commit and
`BankCharges.register` recognize a matched occurrence. The recurring and
charge paths exclude uploaded evidence from automatic proof.

| Existing storage | Additive data, scope and lifecycle |
| --- | --- |
| FinanceDecision.statement_account | Subject is the account UUID in this Environment. A required string bank or credit_card remains fixed for the approved account. |
| FinanceDecision.statement_mapping | Subject is the immutable mapping UUID. Hold the source object and approved account kind. Registration commits the mapping, account kind and operation together. An existing grant mapping cannot be converted to an upload mapping. |
| FinanceDecision.statement_row | Subject is derived from Environment, Finance account UUID, file digest and positive ordinal. Each version retains the reviewed command, comparison digest and outcome. Movement UUID and version can be absent during review. A decision appends a reason. The owner evidence UUID is withheld from other readers. |
| FinanceDecision.statement_booking | A scoped account and strong booking digest map to one movement UUID. Absence of the digest leaves similarity for review. |
| BankMovement.evidence | New statement movements store user_upload origin, required classification, positive statement_page and statement_row with the booked transaction. A reversal starts in reversal_review. An existing movement keeps its prior terms and state. |
| BankMovementSource and BankIntakeOperation | Add the occurrence, source UID, batch UUID, file digest and row citation to a movement. Recover an operation by Environment, actor and request UUID. The original response remains stable after later decisions. |

An approved account can have many independent source mappings. One movement
can have many sources. An open overlap has no movement until a decision.
A linked source does not establish a settlement or alter prior allocations.
Finance 0012 has the needed identity and version constraints. No backfill.

On isolated SQLite, `tests/erp/finance/test_statements.py` covered the
four signed rows and -110 balance, rejected inputs, actor-specific recovery,
private evidence, repeated uploads, two genuine equal purchases, an
inconsistent booking digest followed by a valid row, versioned overlap
decisions, reversal and both arrival orders of strong feed overlap. The
existing approved mapping and grant were unchanged. The account picker
returned the approved masked card and denied a mismatched company.
See the [API handoff](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/27#issuecomment-7909815795),
[response fixtures](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/27#issuecomment-7909870747)
and [picker verification](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/27#issuecomment-7910015579).
The environment and remaining integration checks are in
[Finance verification](../verification.md).
