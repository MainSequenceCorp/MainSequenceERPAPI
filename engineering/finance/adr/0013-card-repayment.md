# 0013 · Match a bank debit to a credit-card repayment

26 December 2026. Implemented locally against main 6029e75 for
[API #29](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/29).

## Decision and scope

The same-account duplicate check in `statements.py` cannot represent a debit
that funds a repayment on a different account. Both bookings must remain.
Finance will add one reversible relationship between two existing booked
movements. A duplicate link would discard a leg. A Finance payment would
overstate the financial effect. Keep distinct movements, provenance and
amounts, and reserve both with the existing version guards.

[ERP #16](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/16)
owns the direct review, relationship map, account navigation and guide.
[Banking #11](https://github.com/MainSequenceCorp/BankingConnectors/issues/11)
owns reviewed credit classification and checking source eligibility before
vendor work. No model or provider can make a transfer decision.

```mermaid
flowchart TD
  Before[Two independent booked movements] --> Check[Verify scope and both account roles]
  Check -->|missing or contradictory| Stop[Keep existing bookings]
  Check -->|eligible| Suggest[Zero or more candidate legs]
  Suggest -->|no explicit choice| Stop
  Suggest -->|person selects two versions with reason| Claim[Guard both movements atomically]
  Claim -->|conflict| Refresh[Refresh or recover the original operation]
  Claim -->|success| Link[One active relationship and two reserved movements]
  Link -->|versioned direct undo| Restore[Restore each previous state and retain audit]
```

## Model and lifecycle

* `BankMovement` keeps its existing UUID, account, signed decimal string,
  booking date, currency, payer evidence, actor, optional party, optional
  payment, correction and source relationships. Its required state gains
  `internal_transfer`. Each confirmed or undone decision increments both
  positive integer versions. No account balance, posting, allocation, expense
  or movement is inserted by either action.
* Use existing immutable `FinanceDecision` rows under a verified Environment
  with kind `card_repayment`. A subject UUID identifies one pair for its
  lifetime. Required version 1 records confirmed. Optional version 2
  records undone and is terminal. A relink requires a new transfer UUID.
  Required decision JSON keeps each original state and the typed receipt,
  including the debit and repayment movement UUIDs, account UUIDs, signed
  amounts, currency codes, booking dates, classifications, approved masked
  display names, safe source labels and resulting versions. The actor,
  timestamp, request digest and operation UUID remain on the journal entry.
  One active relationship per movement is enforced by guarded updates and
  checked on both legs. No table or column change is required at Finance 0012.
* The operation identity is bound to the Environment, signer and request
  UUID. A changed payload under the same request conflicts. An exact retry
  or lookup returns the immutable response even if the transfer was later
  undone. For present state reload the movement. An unknown operation for
  the current person returns 404. Operations and decisions cannot cross
  Environment boundaries. Each transition appends an audit for both legs.
* One bank leg requires an approved bank account and a negative booked
  debit. The other requires a different approved credit-card account with
  a positive explicitly classified repayment. Compare approved company,
  company currency, exact signed amounts and booking dates within seven
  calendar days. Reject corrections, linked reversals, fees, refunds,
  purchases, settled expenses, payments and conflicts. The date window and
  exact amount only determine suggestions. Terms alone never reserve a
  movement, prove a duplicate or authorize a payment.

## HTTP and authorization

`finance.card-repayment@v1` is an additive readiness capability.
[The issue](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/29)
defines exact bodies and responses. Under `/api/finance/v1/` a verified
person with finance.read opens
`GET bank-movements/{movement_uid}/card-repayment/` on either leg. A
finance.write holder with the same read access confirms with
`POST card-repayments/` or reverses with
`POST card-repayments/{transfer_uid}/undo/`. Both actions require both
expected movement versions, request UUID and nonblank reason. Undo also
requires the transfer version. `GET card-repayments/operations/{request_uid}/`
recovers a lost response. Input errors are redacted. A stale version is
HTTP 409. No connector credential may inspect or change the full pair.

The existing signed-in Banking peer or an enrolled registration worker can
use the scoped read-only POST to
`bank-movements/{movement_uid}/reconciliation/transfer-status/`.
Validate its binding, actor, open grant, source mapping, enrollment when
scheduled and a matching observation before projecting the current version,
state, exclusion and reason. No opposite-leg information is returned.
Reject fresh attempts to treat a known repayment or either reserved movement
as a supplier charge. Preserve immutable operation recovery. Existing
payment and expense claims must win or lose through the same movement
version checks. An identical strong source identity may add provenance
without another booking. Ambiguous new occurrences still require review.

## Acceptance and rollout

Start with two EUR -50 bank debits, a EUR 50 repayment and unrelated charges.
Verify both choices, sign, masked labels and source references. Confirm one,
recover after a dropped response, inspect from both accounts and prove no
new monetary records. Race a competing match, exercise old payment and
vendor reviews, re-import the same observation, undo, recover and relink.
Test unauthorized and mismatched cases, an existing expense, reversal and
legacy ordinary settlement. Test with isolated SQLite and a separate
disposable HTTP fixture. Never change existing personal data. Stop new
confirmations first on rollback. Retain protected-state checks, lookup and
undo until all active relationships have been resolved.

## Implementation and verification

`api/erp/finance/transfer_routes.py` mounts the direct endpoints and the
scoped Banking read through `banking_routes.py`. `main.py` advertises
readiness and redacts validation failures. The typed wire models live in
`src/erp/finance/transfer_contracts.py`. In `transfers.py`,
`CardRepayments` uses the approved statement role. A bank with no upload
role must have a provider transaction on this movement whose installation,
Environment and source account match an approved BankSourceAccountMap.
Recheck this proof inside the write. A card always needs an explicit role
and an identified repayment. A matching reviewed export can classify a
previous provider credit in `statements.py` while retaining the original
transaction evidence and digest. A new card approval cannot reassociate an
active funding account.

`card_repayment_leg` is a second kind of immutable FinanceDecision, scoped
by Environment and movement UUID. Successive versions carry required JSON
key transfer_uid, a string UUID while claimed and null on undo. The pointer,
both movements, two account intake counters, decision receipt and audits
share a guarded transaction. Each leg retains its source observations.
Display labels use the approved mask and a daily booking number ordered by
creation within the account. No portion of a UUID is a visible identifier.

`transfer_protection.py` is invoked at the existing scoped movement and
vendor validation boundaries in `bank_charges.py`, at reconciliation,
counterparty and duplicate choices in `banking.py`, and at direct eligibility
in `recurring.py`. Strong re-imports retain the booking. A weak duplicate
still requires review and cannot claim a protected leg by matching amount.
The local employee expense reservation also calls this movement validator.
The reporting module has no separate BankMovement or cross-account pairing
writer. No journal amount is posted by the new commands. Existing booked
activity remains in each account's history.

The [verification record](../verification.md) separates the tested candidate
from other local changes. Matching remains a human decision. An ordinary
provider debit with no confirmed pair is still subject to the existing
independent vendor authority checks. A possible date and amount match cannot
authorize settlement, reserve funds or block unrelated payments. A winning
payment or expense claim invalidates the previously displayed versions.
