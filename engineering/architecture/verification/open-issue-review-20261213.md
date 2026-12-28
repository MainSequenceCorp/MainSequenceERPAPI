# API issue review on 13 December 2026

Working checkout based on 011dce0. No issue or workflow changed.
The private [0.1.6 mail package](https://github.com/MainSequenceCorp/MainSequenceERPAPI/releases/tag/erp-mail-contracts-v0.1.6)
was subsequently released for #12 and MainSequenceCorp/GoogleConnector#6.
It is independent of the ERP application deployment.
The broker's eight registered issues were supplemented by GitHub's #1 and #3.

- #1 already has versioned affiliations, history and transfer checks. The
  API guide now distinguishes relationship dates from observation times.
- #3 replaces a preliminary retrieve and conditional filter with one
  exact human lookup per direct call. Local signed-identity tests passed.
  Hosted request counts remain unverified. Shared catalogue discovery still
  enforces participant visibility independently of business admission.
- #5 requested separate expansion deployments. Implemented ADR 0005 and the
  migration workflow tests now require one shared ERP release. Keep this
  decision until explicitly superseded. No selective deployment was activated.
- #6 and #10 through #15 have local evidence in engineering/finance/verification.md.
  For #15 see ADR 0009 and MainSequenceCorp/ERPConnectorBase#1.

## Draft dependency request for MainSequenceCorp/Main-Sequence-ERP

Review the map, Finance forms and People display against the API changes in
MainSequenceCorp/MainSequenceERPAPI#10, #11, #12, #13, #14 and #15 before
deployment. No matching frontend issue was visible and publication was not
authorized. The API provider owns the proposed contracts.

An amount-only line can carry net 10.00 with quantity three and no printed
rate. Preserve null price, quantity and due date on edit and display the
printed basis separately from computed tax. Verify mixed lines, exact
original download, manual posting reasons, authority denial and stale edits.
Confirm a Directory Person and same-company Employee remain separate from
the printed buyer and payer. Display expense funding and remaining balance,
partial reimbursements and the movement link. Test correction after reversal
and hide unsupported actions. Confirm the installation's API revision and
retired generation do not imply a new installation or a second company.

GoogleConnector#1 and #6 cover original upload and the printed-amount wheel.
ERPConnectorBase#1 covers shared lifecycle publication. Live Google roster,
Gmail, Banking and hosted direct-caller evidence are outside this fixture.

## Later local approval work

The current frontend dependency issues supersede the earlier draft for
these relationships. MainSequenceCorp/Main-Sequence-ERP#5 covers
MainSequenceCorp/MainSequenceERPAPI#13, versioned source approval,
proof origin, exceptions and the separate posted balance. Frontend #6
covers API #16, preserving observed merchants and invoice suppliers while
showing a reversible scoped Directory decision. Frontend #7 covers
API #17, distinct evidence, suggestion, exclusion and payment links.
GoogleConnector#9 and BankingConnectors#1 and #4 consume the receipt and
decision contracts. Refer to the current Base and Finance verification
notes for actual local readbacks and the boundaries of verification.
