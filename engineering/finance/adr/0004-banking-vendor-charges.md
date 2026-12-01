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
