# 0012 · Cited bank and card export rows

26 December 2026. Implemented locally for [API #28](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/28).
Extends [0011](0011-statement-evidence.md). Base revision f527291 on local main.

## Boundary and decision

Statement intake requires a page and a one-based row. CSV and JSON exports
can lack a printed page, a statement period and both account balances.
Inventing a page or a zero balance loses evidence. A second movement store
would also miss overlaps. Use a separate, additive export HTTP contract with
the same reviewed-row engine, canonical account and movement journal.
The existing statement representation and account approvals stay unchanged.

[Banking #10](https://github.com/MainSequenceCorp/BankingConnectors/issues/10)
owns consent, format interpretation, original retention, deterministic
record selection, preview, corrections, exclusion counts, sign convention
and explicit confirmation. No direct model call is made by this API. A
preview has no Finance write or new grant. Report activity for the rows
present and leave account balances unknown. The ERP displays permitted
receipts and review choices, including the updated relationship map,
through [ERP #15](https://github.com/MainSequenceCorp/Main-Sequence-ERP/issues/15).

```mermaid
flowchart TD
    Old[Before · page required] --> Statement[Statement intake]
    Export[After · cited CSV or JSON entry] --> Verify[Check requester, mapping, amount, citation]
    Verify -->|invalid| Denied[No mutation]
    Verify -->|confirmed| Claim[Reserve original locator and row]
    Claim -->|repeat| Prior[Return the existing receipt]
    Claim --> Compare[Compare same-account occurrences]
    Statement --> Compare
    Compare -->|strong match| Link[Add an observation]
    Compare -->|ambiguous| Review[Require versioned link or separation]
    Compare -->|new| Save[One new unmatched movement]
    Review --> Link
    Review --> Save
```

## Contracts and state

Advertise `finance.export-intake@v1` through Finance ready. The Banking
connector uses its approved statement mapping, current installation and
generation. A verified requester with finance.read and finance.write sends
one confirmed booked row to POST `/api/finance/v1/intake/exports/`.
The connector may reuse the #27 mapping and operation lookup. Recheck
Base and Finance activation, environment, approval, mapping version, company,
currency and signs before any writes. Refuse balances or pages on exports.
There is no operation to initiate a payment or change an account here.

Finance readers GET that same collection with bank_account_uid, optional
movement_uid or review=true, and zero-based page_index. A direct writer POSTs
`{receipt_uid}/decision/` with the #27 expected receipt version, request UID,
reason and action. Link requires the candidate movement and version. Separate
rechecks the candidate set. The same binding and admin restrictions apply.
Neither endpoint may decide an item of a different intake contract.
Keep the original operation response stable on a lost reply. Query current
review state separately. The connector uses the binding on GET
`intake/operations/{request_uid}/`. The direct person omits it.

### Storage and invariants

No DDL or backfill is required at Finance 0012. The following additions are
within the existing JSON fields and append-only journal.

* A confirmed export row carries required string source_format (csv or json),
  required coverage (partial), positive integer row_locator, and the original
  file SHA-256. A CSV source requires positive integer csv_record including
  any header. A JSON source requires a bounded nonempty RFC 6901 absolute
  json_pointer ending in a canonical zero-based array index. The unused
  locator is nullable. No page field exists. The account UID, source UUID,
  actor UUID, retained evidence UUID, batch UUID, transaction, request UID,
  mapping version and entered classification retain #27 types and scope.
* FinanceDecision kind statement_row keeps one subject per environment,
  Finance account UUID, file digest and row ordinal. Version 1 preserves
  the reviewed command, comparison digest and typed receipt. Each later
  decision increments the version. Filter by receipt contract before paging
  so existing statement readers keep their response. An export locator is
  bound to one original ordinal per scoped account and file. Changing the
  citation under an active row or renumbering a cited entry is a conflict.
* A stored export receipt has the #27 occurrence, candidate and action
  fields plus source_format, coverage, csv_record and json_pointer. Pages
  are absent. Return evidence_uid and json_pointer only to the actual
  submitter. Candidate labels never expose a JSON key, provider reference
  or private original. A movement stores only format, partial coverage,
  ordinal and any CSV record alongside its normalized booked evidence.
* The same movement can have many observations in BankMovementSource.
  An open overlap has none until resolved. A strong booking digest may link
  only with compatible terms in the same canonical account. Reuse the
  versioned account guard, operation receipt and statement_booking journal.
  Two ordinals in one file do not collapse into one same-value booking.
  Keep repayments, refunds and reversals distinct. No upload is sufficient
  for automatic settlement, even if a later feed overlaps it.

## Acceptance and rollback

Submit CSV logical record 2 with EUR -30 and the next identical purchase
from record 3. Their source ordinals differ. A JSON export at
`/transactions/0` with the same terms is held for review unless a verified
strong booking identity matches. Link one candidate with a reason, recover
the exact successful operation after a dropped response and reload history.
Also test the reverse order, a legacy paged statement, a feed, denials,
malformed or switched locators, retries and a stale mapping. Check counts,
unchanged approvals, settlement isolation and another reader's projection.
Verify the router and typed OpenAPI in the isolated local API. Remove only
the new capability and routes to suspend adoption. Preserve historical
receipts, upload-origin restrictions, existing accounts and mappings.

## Implementation and compatibility

The HTTP implementation in `api/erp/finance/banking_routes.py` adds
`export_row`, `export_history` and `export_decision`.
`api/erp/finance/main.py` exposes the capability and uses the existing
safe validation error for this path. An invalid pointer, conflicting format
or unconfirmed row receives HTTP 422 without echoing private input.
`src/erp/finance/statement_contracts.py` separates the common booked fields
from the page requirement. `export_contracts.py` defines ExportRow,
ExportReceipt and ExportPage. `statements.py` retains the statement
fingerprint, distinguishes histories and checks the contract again at
decision time. `exports.py` specializes citation storage and visibility.

An additional immutable FinanceDecision version 1 uses kind
`export_locator` and a subject UUID derived from the verified Environment,
canonical account UUID, original SHA-256, format and CSV record or exact
JSON Pointer. Its decision JSON contains required receipt_uid (UUID string)
and row_locator (positive integer). A second request for the same ordinal
can replay the original receipt. The same source entry with another ordinal
returns HTTP 409 correction_review. A racing writer retries the original
occurrence after the winning transaction commits. The locator survives
review and resolution. A failed transaction leaves no partial reservation.

The admission transaction advances the existing account intake_version
for serialization. It preserves business fields, grant and source mapping.
An accepted occurrence has one BankMovementSource observation. Linked
receipts reuse the current movement and preserve any existing allocation.
The immutable operation response remains actor scoped. A later history
read uses the newest receipt version and applies current reader redaction.
No period, opening balance, closing balance or extrapolated total is stored.

## Local verification

On 26 December 2026 the isolated task changes over f527291 passed eleven
SQLite cases and the assembled ERP OpenAPI checks. The account intake
counter test verifies four increments and otherwise unchanged account
data. The [verification record](../verification.md) covers the exact
scope, consumer fixture and limitations. The [contract handoff](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/28#issuecomment-8095322891)
requests the matching ERP relationship review. Neither real-file ingestion
nor a deployed connector was verified by this API owner. No release or
remote deployment was made.
