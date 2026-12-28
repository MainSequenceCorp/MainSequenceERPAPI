# Local Finance delivery

Verify local mode, a ready MetaTables SQLite runtime, the expected database
path and exact DataSource. Set `FINANCE_LOCAL_SOURCE_UID` to that verified
source, check that Base is ready and apply the Finance provider explicitly.

```bash
.venv/bin/python -m scripts.erp.finance.setup_local --source-uid "${FINANCE_LOCAL_SOURCE_UID:?}"
.venv/bin/python -m uvicorn api.erp.finance.local:create_app --factory --host 127.0.0.1 --port 38681
```

Revision 0001 creates only Finance's six tables and separate version table.
It was reviewed and formatted before application. No application startup migration
is allowed. The local wrapper verifies runtime/source, loopback origin and SDK
sign-in; hosted deployment must use `api/erp/finance/main.py`, never `local.py`.
Readiness must report local true, revision 0013, matching Finance/Base sources
and `finance.accounting@v1`. Revision 0013 converts signed postings in place.
Verify a restorable backup before upgrading a retained source. Compare counts,
source and reversal links, amounts and trial balance before accepting the change.
Do not roll back by deleting the journal.
`FINANCE_SALES_ENABLED=false` disables the optional link without removing standalone
Finance. Source conversion also needs already applied Sales/Catalog foundations.

Focused verification requires FINANCE_LOCAL_SOURCE_UID and, for the optional
fixture, SALES_LOCAL_SOURCE_UID, both set to the exact source above:

```bash
.venv/bin/python -m pytest tests/erp/finance tests/erp/sales -q \
  --ignore=tests/erp/finance/test_banking_pilot_live.py \
  --ignore=tests/erp/finance/test_saved_debit_contract_live.py
```

The 0013 checks covered Finance, Inventory, Purchasing and Manufacturing in
dedicated local stores. See `engineering/finance/verification.md` for the
exact test selection, private fixture settings, upgrade and browser evidence.
Hosted availability requires separate verification.

After an uncertain migration, inspect provider revision/bindings before retrying.
Keep applied history immutable. Preserve the database and use reviewed backup or
forward migration for recovery. Business-write uncertainty requires a fresh GET,
not replay. Disablement preserves tables. Platform deployment requires explicit
user approval after local verification; no push, release tag, active workflow,
hosted migration or reconciliation is currently authorized.

Purchasing integration adds Finance-owned revision 0002: nullable unique purchase
order source on Invoice. Existing revision 0001 is unchanged. Restart local Finance
and its consumers after this additive migration; the verified Purchasing cycle uses
the same Local SQLite source. Hosted application remains separately approval-gated.


## Collection method rollout

Finance 0012 already contains the scoped decision journal. No new schema
migration, batch update, posting job or module activation is needed. The
[private 0.1.7 release](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.7)
is available. The new receiver remains local. Keep emission off until the
running receiver passes the [wire 1 capability check](https://github.com/MainSequenceCorp/MainSequenceERPAPI/issues/24#issuecomment-7731685750).

1. Verify the signed-in SQLite tests and strict documentation builds.
   Build the wheel with
   `uv build --python .venv/bin/python --offline --wheel --out-dir dist erp_mail_contracts`.
   Inspect its packaged owner schemas and validate old and extended wire 1
   commands in isolation.
2. Use the approved private package snapshot at GitHub release tag
   `erp-mail-contracts-v0.1.7`. The published assets are
   `erp_mail_contracts-0.1.7-py3-none-any.whl`, `SHA256SUMS` and
   `provenance.json`. Verify a fresh download. Never include secret settings,
   real files or unrelated working changes in the package snapshot.
3. Separately approve and deploy the receiver. Confirm the new enum in
   the live mail command schema and Finance invoice fields before enabling
   a producer through its linked issue. Roll back by stopping emission
   first, then reverting the receiver. Keep prior decisions intact.
4. Existing invoices remain unchanged. Review originals one bill at a
   time using the Finance API preview. Execution requires explicit intent
   and current versions. There is no automatic repair on read or replay.
