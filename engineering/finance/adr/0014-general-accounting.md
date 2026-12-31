# 0014 · One general journal per operating company

26 December 2026 · Implemented and verified locally on MainSequenceERPAPI main 922f588 with existing edits. Frontend partner Main-Sequence-ERP main 4d10e8b with existing edits. Supersedes the fixed role restriction of 0001.

28 December 2026 · The owner authorized deployment from both main branches after local verification. See the [merged release checks](../verification.md#merged-release-checks) for the deployment sequence and the local evidence.

## Scope and cutover

One Finance-owned double-entry journal records all effects. Retain the immutable posting row and its identifiers as the physical journal line, remove role uniqueness, and add an entry header and ordered attribution. Existing readers of inventory and document postings continue to read the same facts. A second writable ledger would make settlement and void retries unsafe. No connector, national chart, jurisdiction data, legal rule engine or parallel book is introduced.

```mermaid
flowchart LR
  A[Previous document] --> B[Fixed posting by role]
  C[Saved source and reviewed assignment] --> F[Finance planner]
  I[Stock or expense owner] --> F
  M[Manual draft or opening] --> F
  F --> G{Permissions, date, revision and balance}
  G -->|Reject| R[Reload or resolve]
  G -->|Accept| T[One guarded transaction]
  T --> H[Journal entry]
  H --> L[Posting rows as lines]
  L --> S[Ledger and statements]
  H --> V[Linked full reversal]
```

## Model contract and migration 0013

UUIDs are stable identifiers. Dates are calendar dates with the current UTC day as the latest permitted posting date. Timestamps are UTC. Amounts are signed decimal strings. Stored account and settings versions are positive integers. Zero indicates the unsaved starter chart or an entry without a versioned source. Unless marked optional, fields are required. The existing module admission and selected DataSource remain the isolation boundary.

- **Account** owns a UUID, operating company UUID, unique company code string, name and description strings, category string, optional parent UUID, posting boolean, optional archive timestamp and version. Only active leaf accounts may be assigned. A parent is an active group of the same type within the company. Changing category or use must preserve history. Archived accounts retain labels and cannot accept new classifications.
- **AccountingSettings** uses the company UUID as identity. Currency UUID, version, defaults and funding JSON maps, optional locked-through date. Initial neutral roles provide compatibility for existing document workflows. Missing or explicitly cleared required mappings stop posting. Funding keys are company bank accounts, each mapped independently. Lock changes and chart edits guard the same configuration version as postings.
- **JournalEntry** owns a UUID, company and currency UUIDs, reference and description strings, source resource and record UUID, source document UUID, source version, phase, accounting date, recorded timestamp, optional actor for migrated entries, optional original entry UUID and operation UUID. Unique per source operation and phase. A correction creates another entry referencing the complete original. A source transaction is reversed by its owner.
- **JournalEntryLine** evolves the existing Posting model and table. Preserve its UUID, resource, source operation, company, currency, phase, role, amount and recorded time. Add the entry UUID, ordinal, account UUID, saved label and description, optional party and source line UUIDs. Unique entry and ordinal. The same account can occur more than once.
- Document and expense drafts carry optional JSON assignments containing row identities, reviewed tax shares, account IDs and funding selection. Replacing terms invalidates the dependent decision. Existing FinanceDecision rows hold actor-bound receipts under the verified environment. No separate set of balances is maintained.

```mermaid
erDiagram
  COMPANY ||--o{ ACCOUNT : owns
  COMPANY ||--o| SETTINGS : configures
  ACCOUNT o|--o{ ACCOUNT : groups
  JOURNAL ||--|{ POSTING : records
  ACCOUNT ||--o{ POSTING : classifies
  JOURNAL o|--o| JOURNAL : reverses
  SOURCE_LINE o|--o{ POSTING : explains
```

Upgrade existing signed postings by company, source and phase in deterministic order. Retain all amounts, scope, source IDs and timestamps. Do not infer jurisdiction or book nonexistent payments. Reject inconsistent groups. Retire the old writer in the same revision. Recovery requires forward repair or restoration of a verified pre-upgrade backup. Do not downgrade by deleting journal history.

## Contracts, access and failure

Finance advertises [finance.accounting@v1](../../../docs/finance/api.md#general-accounting) when its provider is ready. Configuration commands require finance.configure, assignments require finance.write, preview and posting require finance.post. Every action requires read access. Source review reads only. Preview stores an actor-bound proof valid for 15 minutes. A post re-plans against current accounts, the saved source and the protected date before matching the digest. The source change, financial effect and command receipt commit in one transaction. Duplicate operation UUIDs return the committed result for the same actor, company and payload. The preview token also fences competing operations. A lost response is recovered from the same receipt. An unknown receipt stays pending. Conflicts require a fresh read.

Example: save a bill for 100.00 plus 20.00 tax. Assign 15.00 to a reviewed tax account. The cost account takes 105.00 and supplier payable takes -120.00. A 40.00 payment against that supplier reduces the open item to 80.00 when allocated. Undoing just the allocation reopens it without another cash entry. A complete reversal uses the saved accounts. Validate one-time posting, failed write rollback, unavailable references, repeated accounts, protected dates, aging before and after settlement, and source-to-report navigation. Check local SQLite first, including existing history and fresh installation.

## Implementation trace

1. `src/erp/finance/metatables/__init__.py` registers the new models. `store.py` requires revision 0013. The [migration](../../../src/erp/finance/migrations/versions/erp_finance/0013_general_accounting.py) freezes role mappings, groups legacy rows by resource, operation and phase, creates company defaults and backfills lines before changing uniqueness. Legacy posts use the saved document date where available. Other entries use the recorded date. Original line attribution is nullable when no evidence exists.
2. `accounting_contracts.py` defines typed requests. `api/erp/finance/accounting_routes.py` mounts them from `main.py`. `Accounting.change_chart` guards the shared settings version. `Accounting.assign` verifies the ordered source rows and active company references. `ledger.preserve_assignments` matches unchanged terms during draft saves. Matched duplicates keep their order. Changes clear the dependent assignment.
3. `ledger.Book` verifies currency precision, mappings, eligibility, date and balance. `Book.steps` returns the configuration guard, header and line inserts. `Service.plan_transition` joins the document fence and audit. Mail and delivery admission pass the actual planned lines to `import_posting.plan_import`. Bank and expense settlement pass the funding account. Matching evidence and allocating an existing payment add no cash entry.
4. `Service.plan_from_purchase` identifies product lines. Inventory supplies the agreed purchase net at receipt. `Service.plan_inventory_batch` records valuation, clearing and variance and batches manufacturing movements under one settings guard. A return negates the original accounts and amounts. Zero-valued stock is the sole zero-line exception.
5. `accounting_reports.Reports.run` reads ordered journal lines and allocation history with exact decimals. It rechecks chart revision, entry identities and allocation state before returning totals. Paging requires the same snapshot. Integrity checks compare full reversal effects including repeated accounts and compare control accounts to aging. Direct adjustments can create a visible difference. Query cost grows with company history.

The paired frontend retains the saved `posting` map ID and adds accounts, settings, journal, source and reversal relationships. Future connectors own jurisdiction rules, statutory submissions and their release cycles. The direct-person accounting commands grant no connector authority. See Main-Sequence-ERP `engineering/finance/future-accounting-localization.md`.

The [verification record](../verification.md#general-accounting-0013) covers the upgrade, clean installation, example, error paths, companion browser and remaining limits.

## 30 December 2026 amendment for scoped processing

See Finance ADR 0016 and People ADR 0002 for the additive, independently
advertised review, proposal, asset and payroll interfaces. Existing connector
admission alone confers no company or payroll scope. Require explicit direct
authorization, verified delegation and a live registered revision on each
request. Pin the activation policy version so even an intervening OFF and ON
requires a new grant. Retain the immutable history across disconnection.
These decisions apply to local work on 6651474 pending release verification.
