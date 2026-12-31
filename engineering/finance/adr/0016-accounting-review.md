# 0016 · Scoped review, source adjustments and asset events

30 December 2026. Decision for local implementation on 6651474. Covers
MainSequenceERPAPI #33, #34 and #36. Frontend handoff Main-Sequence-ERP #18.
The contracts below are proposed until verified. No hosted rollout.

```mermaid
flowchart LR
  A[Existing manual intent] --> J[Finance journal]
  C[Active delegated reader] --> G{Company grant and revision}
  G -->|denied| X[Stop]
  G -->|read| R[Bounded snapshot]
  G -->|separate submission right| P[Pending adjustment]
  D[Direct writer] --> P
  P --> H{Direct Finance decision}
  H -->|reject| X
  H -->|preview and confirm| J
  S[Acquisition evidence] --> E[Asset events]
```

Keep FinanceDecision as the immutable event store. No table migration.
Each event has a UUID request key, verified Environment and actor UUIDs,
kind, subject UUID, positive sequential version unique within its stream,
request digest, JSON decision and UTC timestamp. The decision carries the
company UUID. All new operations are below /api/finance/v1/accounting/{company}/.
Reuse Settings ADR 0009 for the verified installation and API generation.

* **finance.review@v1**. Direct configure grants and revokes a specific
  workflow for a requester and company through grants/. A new grant revision
  retires the previous grant UUID. Each connector request proves the current
  workload, binding, requester and scope. Authorize every page and compare
  snapshot digests covering chart, source versions, journal and allocations.
  Restart on drift. Omit originals, bank mappings, employee pay and personal
  labels. No scheduled actor. Ordinary ERP reads remain independent.
* **finance.adjustments@v1**. POST adjustments/ records an immutable pending
  proposal from a direct writer or separately admitted producer. Business
  identity is company, invoice, immutable line and normalized obligation key.
  Required data include current invoice version, original posting revision,
  date, company currency, reason, evidence reference and 2–100 signed
  decimal lines with posting account UUIDs. Optional producer grant and rule
  identify the interpretation. Changing a pending proposal supersedes it at
  the expected version. Reject or re-review explicitly. GET adjustments/
  returns history and journal references. Direct finance.post uses preview/
  and commands/ with the existing actor-bound token and operation receipt.
  Confirm the source and current grant again inside the guarded transaction.
  Reverse with saved attribution even after disconnection. Never change the
  original tax split or supplier balance. Block source void while effects
  remain. Same key and different producer cannot post twice.
* **finance.assets@v1**. GET and POST assets/ record asset UUID, name, event
  identity, acquisition/opening, improvement, service or disposal, effective
  date, exact company currency cost, evidence and optional useful life.
  Optional origin lists identify invoice, line, version and allocated amount.
  A correction references an earlier event UUID and replaces its projection
  only. Replay history to validate service order, remaining basis and aggregate
  line allocations. Serialize the register by company. Preserve historical
  costs after disposal. Authorize reads, maintenance and corrections
  independently. No postings, schedule or Inventory changes.

For example, split one 100 line into 60 and 40, reject a competing 1,
add 10 evidence and partially retire 5. A separate +20/−20 assessment can
be rejected or confirmed once. If a reply is lost, recover by request or
receipt. Recheck changed source, lock, grants and counterparty control
accounts. Direct posting remains usable without any connector. Publish
each capability independently. Revert consumers before disabling new
commands and retain the additive histories. Map the source, adjustment,
journal, asset and event links in #18.

## Local implementation and verification

The 6651474 working tree now implements this decision. The direct endpoints
are in `api/erp/finance/review_routes.py`. The immutable event envelope
uses the existing FinanceDecision schema. Read projections are in
`src/erp/finance/review.py`. Settings resolves the requester and deployment
in `user_preferences/review_access.py`. A grant version pins the entire
module policy revision, so changing an unrelated Settings activation can
also require reauthorization. Retrieve the latest grant by known binding
and scope. Direct approval rechecks the submitting person's permissions
against the live installation. The public field list and error handling
are in [the API guide](../../../docs/finance/api.md).

`adjustments.decide` reserves the normalized obligation in a versioned
stream. A direct writer can replace a rejected proposal with a reviewed
correction. `Accounting.plan` joins `adjustments.confirm` or reversal
with ledger steps. The event, journal, posting lines and receipt share
one transaction. `Service.plan_transition` checks for live adjustments
and allocations before committing a source void. The old v1 manual entry
path remains available. A posted obligation key stays reserved even
after reversal. Later distinct obligations require their own reference.

`assets.record` serializes changes on the company register version.
Each allocated cost is a positive exact amount against a posted vendor
line, capped at its net amount. The asset event UUID is its request UUID.
`assets.projection` substitutes corrections at their original sequence
position before sorting by effective date. `assets.balances` computes
the remaining basis. An acquisition for 60 and an improvement for 90
less a disposal for 5 leave 145. A second disposal for 145 retires it.
The asset register has no journal side effect.

Verified on isolated local SQLite with tests/erp/finance/test_review.py
and test_scoped_http.py. Simultaneous approvals and competing reservations
produced one effect. The synthetic hosted test covers identity predicates
only. Live workload rotation, hosted transaction behavior and release
publication remain open.
