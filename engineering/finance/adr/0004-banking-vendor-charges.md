# ADR 0004 · Finance accounting for Banking vendor charges

Banking owns the charge queue, merchant aliases, matching, proposals,
confirmation and scheduling. Finance owns the booked account movement,
vendor payment, allocation, posting and audit. The vendor is a role of
the existing Business Directory Party, and the bill is an Invoice of
kind vendor. Registration records the booking and provider provenance
before a vendor or bill has been identified. It does not post money.

The existing Finance account mapping, connection fence, movement source
and operation records provide the authorization and replay boundary.
The Banking peer authorizes a signed person or uses a current,
explicitly enrolled grant for a scheduled operation. Purpose-specific
fences preserve the existing distinction between permission to read the
bank and authority to register or post evidence. Bank-read schedules
remain independent and carry no Finance write authority.

A settlement runs within one Finance transaction. It verifies the
current bank account and source relationship, uses the existing bill
and payment rules, records any new postings and allocations, and saves
the operation result in the same transaction. Legacy customer-receipt
review remains available during Banking's rollout. No table, agent,
MCP tool or alternative ledger is added.

The interface is defined in the Finance HTTP API guide. Booking identity
and accounting linkage remain distinct so a retried or duplicate source
cannot create a second payment.

## Saved debit review amendment · 13 December 2026 · API #22 and #23

For the ERP saved movement, Directory owns the reusable scoped alias in
Base ADR 0002. Banking can suggest a merchant, refresh a booking and
schedule permitted automatic checks. Finance alone proposes a full manual
allocation. Previously an operator had to search posted bills even after
the exact merchant was approved. Retain the picker for exceptions.

```mermaid
flowchart TD
    Open[Booked open debit] --> Supplier{Approved supplier in scope?}
    Supplier -->|No or disputed| Hold[Manual review]
    Supplier -->|Yes| Bill{One compatible full bill?}
    Bill -->|Draft| Draft[Separate posting decision]
    Draft -->|Posted| Open
    Bill -->|None or ambiguous| Hold
    Bill -->|Posted| Proof{Trusted payment proof?}
    Proof -->|Yes| Auto[Independent automatic checks]
    Proof -->|Missing| Proposal[Review one payment and allocation]
    Proposal -->|Cancel| Open
    Proposal -->|Person confirms| Fence{Current and unique?}
    Fence -->|Stale| Hold
    Fence -->|Yes| Paid[One confirmed payment and full allocation]
    Paid -->|Reverse allocation first| Review[Review existing payment separately]
```

A proposal is a derived, invalidatable relationship from one debit to one
vendor bill and a payment choice. It creates no row or reservation. Recompute
on GET settlement-decision and again inside the guarded vendor-settlement
operation. A manually posted bill carrying the exact approved supplier may
qualify despite a provisional import identity. Never promote that observation
to verified issuer status. Reject contradictory or revoked identity, a split
balance, reversal, exclusion, conflicting reference, competing debit or
payment and any bill dated after booking. No invented due date or recurring
opt-in. A matching draft remains informational until separately posted.

Bind the digest to actor, Environment, account, movement, supplier assignment,
invoice, approval versions, payment choice and full allocation. Recheck
permissions, same-source admission and current versions before committing.
A direct person with Finance posting rights must submit the digest for this
action. Exclude it from provider contracts. The existing manual picker keeps
its own explicit choices and remains available without the new field.
Allocation, payment, posting, booking and operation receipt share one
transaction. Recover an uncertain result by actor and request ID. Reverse
the allocation through ordinary accounting controls before voiding the
payment. Reverting the projection requires no migration or historical edits.
The linked Main-Sequence-ERP review issue owns display and map verification.

### Read-only Banking status · BankingConnectors#7

The verified grant-scoped eligibility POST may return the same manual
review status for a saved debit under the existing source, enrollment
and movement version checks. Return only status, reason, bill ID and
version plus a constant false confirmation flag. Never issue an operator
digest, allocation or payment choice to this caller. The automatic
decision and its fingerprint remain separate. The workflow adds one
read edge from Banking to the manual review state in the diagram above.
