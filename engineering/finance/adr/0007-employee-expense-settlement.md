# ADR 0007 · Expense funding and settlement

13 December 2026. MainSequenceCorp/MainSequenceERPAPI#14. Local proposal.
Production recognition policy and account mapping require Finance approval.

    Capture   printed buyer → optional Person → same-company Employee → draft
    Company   verified outgoing debit → expense / bank → settled
    Personal  evidenced outlay → expense / employee payable → reimbursable
    Clear     booked payment to employee → employee payable / bank → settled
    Reverse   undo all entries and release claimed movements → editable draft

Keep printed buyer and original immutable. Only a Finance poster with an active
Directory Person and People employment verified for this operating company can
approve. Require the exact payer evidence reference and a current version.
Neither an invoice nor an employee link proves who paid. A company debit
must cover the invoice and be linked to the supplier. Reimbursements can be
partial and must identify the employee's Person. Never execute a transfer.
Reserve each existing booked debit once with its movement version. Reject
pending, cancelled, cross-company, overpaid, foreign-currency and already
reconciled movements. An original used by another nonvoid bill or expense
cannot be accounted twice. Serialize claims against the operating company.

Finance owns the new action history and posting receipts. Each operation UID
binds actor, expense and command. Replay must return the current expense
without another entry. An explicit reversal requires a reason, preserves the
original and reversing entries, and unlocks correction. Paid movements remain
booked in the bank. Add the expense-to-movement and employee-payable links to
a frontend review request. Roll out only after migration, tests, ledger policy
review and coordinated screens. Retain all history when disabling the feature.

### 13 December 2026 verification amendment

A company debit needs a corroborated supplier. The original mail path
retained a printed seller name without linking it, so company settlement
would be unreachable for those drafts. During capture, attach an existing
active Directory organization only on one exact supplier name match, with
a matching printed tax identifier if supplied. Guard its version in the
same transaction. Do not create suppliers, infer one from a bank movement
or relax the required payee check. An ambiguous identity keeps the draft
and leaves the link empty. This populates the existing optional supplier
relationship. Existing unlinked drafts still need independent confirmation.

### 13 December 2026 amendment for missing local originals

A local expense can retain the attachment identity after a local file
store is lost. Preserve the existing Finance mail workflow and its source
receipt. A replay may restore a missing immutable employee expense original
only when the authenticated actor, event, company, attachment name, media
type, content digest and deterministic document and scope-specific artifact
identities agree. Keep the operation limited to a source already recorded
on that expense. A forwarded email is a different event. When only
the original receipt remains, the existing answers map may supply
`expense.original_uid` to require an exact receipt match. A missing
or different source then fails before any create path.

    Missing local bytes → verified preflight → ready, no writes
    Authorized execute → recheck grant and source → create missing bytes only
    Existing bytes → verify exact match → return existing receipt

Recheck the active company, source and current expense metadata with the
module policy guard. Store with exclusive creation and read back for
verification. Never replace existing content, change expense or ledger
rows, recreate a removed invoice document or recover hosted artifacts.
The receipt and document IDs remain unchanged. No new authorization,
relationship or schema is introduced. To roll back, stop replaying
missing attachments and keep the verified file in the existing store.
