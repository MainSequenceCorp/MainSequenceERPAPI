# 0002 · Employment terms and restricted remuneration

30 December 2026. Local decision on 6651474 for #35, #37 and #38.
Main-Sequence-ERP #18 owns the People views and relationship map.
The following interfaces are proposed pending local verification.

```mermaid
flowchart LR
  E[Existing Employee] --> A[Agreement revisions]
  A --> P[Component revisions]
  A --> H[Authorized direct history]
  P --> H
  H --> G{Current payroll grant}
  G -->|permitted| R[Period facts at cutoff]
  G -->|denied| S[Stop]
```

Keep Employee identity and ordinary reads unchanged. Add one People-owned
restricted event table at 0003 outside RESOURCES. Required columns are
request UUID primary key, Environment, company, employee, subject and
actor UUIDs, kind string, positive version, UTC timestamp, request digest
and private JSON payload. Unique Environment, kind, subject and version.
The event itself is the audit and recovery record. No public audit payload,
inferred contracts, payments, roster writes or Finance dependency.

GET and POST /api/people/v1/employees/{uid}/terms/ use a stable agreement
UUID and independently versioned component UUIDs. Revisions replace a
complete ordered schedule of inclusive dates, optional open end and evidence
reference. An agreement segment contains contractual hours and unit. A pay
segment contains exact amount, currency, rate basis, recurrence and optional
condition. Each component references one agreement. Reject overlap within a
schedule and out-of-employment dates. Separate agreements may run concurrently.
End by bounding the last segment, rehire with a new agreement, transfer via
the new company Employee. Prevent incompatible Employee edits. Preserve old
observations for reads at a recorded cutoff. Lock the Employee and fence
agreement changes against pay changes.

Require explicit company roles for terms, compensation and payroll, even
for an ordinary People manager. A direct authorized administrator can
grant and revoke a single employee, company, period and processor binding.
Pin the installation and API generation from Settings ADR 0009. Reauthorize
each delegated read. Return clipped effective segments and immutable revision
references with no evidence body. Audit decisions without copying values.
No scheduled processing. Advertise people.agreements@v1, people.compensation@v1
and people.payroll@v1 independently.

Test January terms, a March change and an April correction affecting only
February. The original cutoff still returns the earlier February value.
Verify a concurrent bonus, denied roles, stale edits, retry, disconnect
and archive. Upgrade from 0002 without changing Employee rows. Restore
compatible readers before rollback and retain history. Never drop populated
private records.

## Local implementation and verification

Implemented on 6651474 in `src/erp/people/terms.py`,
`api/erp/people/term_routes.py` and the People 0003 migration.
`PrivateRevision` has the required non-null columns specified above and
a restrictive Employee foreign key. Its JSON holds one complete schedule,
authorization decision, access audit or empty employee sequence fence.
The sequence fence is advanced atomically with the authored revision.
It prevents concurrent changes to the same employment from invalidating
the other schedule. Employee date changes in `Service.save_employee`
validate current agreements and fence concurrent writes. No change to
the regular Employee projection or generic audit. Direct schedules
include their authors and evidence. Private responses disable caching.

`Terms.payroll` checks separate live team permissions and the scoped
grant. It clips each interval to the approved period, returns up to
50 segments per page, and records only a grant reference and outcome
in the access decision. The recorded cutoff and revision fingerprint
remain fixed across pages. See [the People contract](../../../docs/people/api.md)
for exact permissions, settings and recovery.

Verified local upgrade from 0002, restart, February corrections, stale
and concurrent writes, same-company rehire and cross-company denial.
Two parallel daily schedules exercised the second-page cutoff, mismatch
and revocation paths. The local registration test verified OFF and ON.
Hosted team membership, processor integration and deployment remain open.
