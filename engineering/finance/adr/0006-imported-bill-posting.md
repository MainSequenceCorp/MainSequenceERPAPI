# ADR 0006 · Imported vendor bill posting

13 December 2026. MainSequenceCorp/MainSequenceERPAPI#13. Proposed opt-in,
local validation only. No organization policy has been approved or enabled.

    Before   verified mail → Finance draft → manual posting → Banking eligibility
    Opt-in   verified mail → Finance draft → policy checks → Finance posting
    Failure  missing authority, closed period, mismatch or ambiguity → retain draft

Finance remains the owner. A deployment administrator may install a Finance
owner-approved rule in ERP_FINANCE_IMPORT_POSTING_POLICY with an approval UID,
operating company UID, supplier UID, currency UID, eligible actor UID, period
bounds, amount ceiling and permitted tax rates. Removing it disables automatic
posting on restart. A separate rollout approval is needed for hosted use.
Never accept this rule in a connector command. The delegated actor must also
hold finance.post. A receipt proves capture only. Only an unmodified new bill
with an original, known supplier, printed reference, date and total, known tax,
and no Purchasing dependency, review override or previous bill may proceed.
Require an open period covering invoice and posting dates. Guard the company,
supplier, currency, policy generation and invoice version at commit. Use the
existing balanced subledger, audit, duplicate handling and manual reversal.
A replay recovers the committed record. A charge notice supplies no payment.

Do not expose a new payment or posting permission. Show the decision reason
and approval reference on the invoice. Existing relationships remain valid.
Policy configuration is a proposed server-side authorization boundary, with
no public setter. Test disabled, denied, incomplete, duplicate, approved,
stale and subsequent matching before any hosted rollout.

### 13 December 2026 · Company and source policy amendment

MainSequenceCorp/MainSequenceERPAPI#13. The versioned policy supersedes
the proposed process setting. Scope each rule to an Environment, operating
company and admitted source. An actor with both finance.configure and
finance.post may enable, replace or disable a rule. Record the signed-in
authorizer, eligible importing actor, active source generation, supplier,
currency, date interval, tax rates, positive maximum and reason in the
Finance 0012 decision journal. No row means manual. Never enable on upgrade.

    Verified draft → enabled policy → recheck source, identity and terms
          ↓ manual or exception                         ↓ eligible
    Visible unposted reason ← explicit retry → one balanced posting
                                                         ↓
                                  open balance → independent Banking review

Recheck the active source and unchanged expense, invoice and approval
versions on commit. Distinguish machine recitation without human answers
from any operator accounting correction. Keep old drafts without reliable
source provenance for review until a verified identical source replay.
An optional due date is independent of the invoice posting period. Keep
original files and receipt IDs immutable. A toggle never posts older drafts.
A versioned explicit recheck is separate. Read the resulting posting and
decision by invoice UID after uncertainty. Use standard allocation reversal
and void controls on errors. Retain the journal on rollback. Display the
company/source policy, draft exception and history separately from payment
in MainSequenceCorp/Main-Sequence-ERP#5. Coordinate source receipts with
GoogleConnector#9 and posted balance discovery with BankingConnectors#1.

### Proof diagnostics

Preserve the receipt error code on mismatch. The only extra diagnostic
is a server-selected reason code identifying the failing field or scope.
Do not include values, document contents or supplied assertions.

## Late verification amendment · API #21

At first receipt persist the actor, active source and policy version,
immutable terms and version, and whether a qualifying import was awaiting
issuer or source proof. No historical draft acquires this permission.
A committed relevant evidence change may invoke the existing posting
engine under current authority and the original actor, never under an
elevated system identity. Require unchanged authority, source, party,
document and draft. Use an idempotent change identity, optimistic guards
and the existing posting transaction. Manual drafts and corrections retain
explicit preview and confirmation. A read or duplicate mail delivery never
triggers posting. A separately authorized bounded continuation can recover
an interrupted handoff. Posted open balances change the existing Banking
reconsideration fingerprint. Neither posting nor reconsideration grants
payment authority. Disabling the policy prevents new continuation. Reverse
errors using ordinary reversal and void commands. Preserve receipts.

```mermaid
flowchart TD
    Bill[Import] --> Rule{Authorized at receipt?}
    Rule -->|No| Manual[Manual review]
    Rule -->|Yes| Verify{Issuer and document ready?}
    Verify -->|Missing| Pending[Await relevant change]
    Pending -->|New evidence| Recheck[Recheck original and current authority]
    Verify -->|Yes| Recheck
    Recheck -->|No| Manual
    Recheck -->|Yes| Posted[One posting and open balance]
    Posted --> Banking[Independent Banking review]
    style Manual stroke:#b42318,stroke-width:2px
    style Pending stroke:#b42318,stroke-width:2px
```

Expose the admission decision and reason for frontend #5 and relation map
review. Finance retains full responsibility for the posting transaction.
