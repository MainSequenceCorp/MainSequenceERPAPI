# From evidence to a verified change

Use the repository's [engineering issue template](../../../../../../../.github/ISSUE_TEMPLATE/engineering-change.md) for both GitHub and broker-authored issues. The broker expects the filled Markdown body without template frontmatter or prompts. Respect the requested scope. Analysis, drafting, creating an issue, implementing, publishing and closing are separate actions.

## Repository scope

1. Before work, verify the physical working directory, Git root and origin against the [repository instructions](../../../../../../../AGENTS.md#read-across-repositories-change-only-the-assigned-repository). Stop and report an unverified checkout. This agent is assigned to `MainSequenceCorp/MainSequenceERPAPI`.
2. Read-only inspection of other repositories is allowed. Keep changes and execution in the assigned repository. Use published contracts, released packages and authorized APIs for integration. Keep test runners, editable installs and launchers independent of other checkouts.
3. Coordinate dependencies exclusively through GitHub issues. From this checkout verify the owner and target, search open and closed issues and reuse a match. If none exists, file an issue in the owning repository only when authorized. Include sanitized evidence, actual and expected behavior, required contract and version, and acceptance tests. Link `owner/repo#number` in the local record and mark the affected work blocked. If identity, access or authorization is unavailable, retain a draft and report the gap. Do not bypass the missing dependency by changing another repository.
4. Continue independent local work. The other repository's agent owns its decision record, implementation, tests, release and issue closure. Resume dependent work when the required published contract, package or authorized API is available and verified. Confirm compatibility locally, record evidence and resolve or close only local issues with authorization.

## Route by the decision that must change

Trace one event using local evidence, published interfaces and authorized API observations. Request missing producer or consumer evidence through the dependency issue. Find the first place the expected behavior diverges. Check available runtime versions and label any unknowns. A visible symptom may belong to a different owner.

| Decision or evidence | Repository in MainSequenceCorp |
| --- | --- |
| ERP record definitions, shared mail schema, access policy, admission, validation, writes, transaction boundaries and migrations | MainSequenceERPAPI |
| ERP navigation, screens, host configuration modal, local launcher, user guides and relationship map | Main-Sequence-ERP |
| Reusable manifest, registration client, browser transport, embedding helpers, migration guards and authoring distribution | ERPConnectorBase |
| Google grants, provider reads, roster paging, model calls, extraction, original selection and private review progress | GoogleConnector |
| Bank grants and reads, booking identity, merchant interpretation, reconciliation scheduling and match proposals | BankingConnectors |

Keep one issue per independently verifiable outcome. When a producer and consumer both change, give each its own acceptance test and link the dependency with its full repository name. Keep a single authoritative decision with the owner. Never copy an ERP rule into a provider to work around an API constraint.

## Establish evidence and file the issue

1. Confirm the repository remote, current branch and local revision. Distinguish committed source, uncommitted changes, the running build and the target Environment. Include the relevant version pair for integration defects. Never imply local edits exist at a linked commit. A path and symbol explicitly identified as local are preferable to an incorrect permalink.
2. Search open and closed issues by outcome, errors and owner, including referenced dependencies. Check registered issues with the exact branch and follow pagination. That list omits externally created issues. Supplement with GitHub issue search when available and disclose limits. Reuse an existing match and propose adding material evidence if needed.
3. Capture the smallest safe reproduction, expected and actual behavior, effect on users, observable source and receiving state. For proposed work, cite the design or capability gap and label the scenario unexecuted. Separate evidence from diagnosis. Replace identifying details with synthetic values. Exclude credentials, mailbox content, originals, personal data, bank details, prompts and private logs. Inspect links and screenshots for leaks.
4. Use the installed Main Sequence GitHub Issues skill where available. For local issues, resolve this checkout with `mainsequence code-repository current --debug --json` and verify its branch, GitHub binding and exact `code_repository_branch_uid`. For another owner, verify that target's GitHub owner, repository and branch binding through authorized issue metadata from here. Never infer a foreign UID or use the API checkout's UID for another project. If binding, access or authorization is missing, preserve the draft and report the limitation. Never bypass the broker.
5. For the broker, use the verified target branch UID for `github_issue.list` and, only when authorized, `github_issue.create` with the prepared title, body and a stable idempotency key for that exact creation. The broker adds branch provenance. Keep the issue UID distinct from the GitHub number. Never substitute a repository UID or request credentials.
6. Reconcile uncertain submissions against the target issue list before retrying. With the broker use the returned operation UID through `github_issue_operation.get` and verify `github_issue.get` against repository URL, title, body, state, branch, observed head and visible branch context. Return the URL. If access or binding is missing, preserve the draft and report the exact limitation.

## Decide whether an ADR is required

Write a new architecture decision record or a dated amendment **before implementing an architectural change**. This includes new or changed primitives, identity resolution, ownership, cardinality, state transitions, permissions, trust or AI boundaries, persisted evidence, transaction or retry semantics, shared contracts and deployment topology. A correction that restores an accepted contract, a copy edit or an internal refactor with unchanged behavior can cite the existing decision and explain why it still applies.

For API decisions use the local ADR location in the skill. Request decisions outside this repository in the dependency issue. Inspect the next available identifier and prior decisions. Amend a still-valid decision when refining it. For a replacement, link both directions and retain the superseded rationale. Record status honestly. A proposal is not approval, implementation or rollout.

### Decision record outline

- **Context and scope** — Link the issue, observable evidence, decision owner, intended outcome, excluded work, viable alternatives and consequences.
- **Ontology** — For each changed concept give its definition, canonical owner, stable identity, scope, cardinality, optional links and lifecycle. Distinguish source evidence, inferred facts, ERP records and accounting effects. Include a before/after relationship or workflow diagram for changed handoffs. Label direct model calls in orange and show deterministic checks and exception paths separately.
- **Contracts** — Identify caller, actor, method, path, schema, version and result. Mark each operation existing, proposed or verified against a named runtime. Document permissions, tenant and company scope, confirmation, idempotency, duplicate handling, failures and recovery where relevant.
- **Delivery** — Record migrations, compatibility, adoption order, rollback, acceptance tests, documentation and remaining unknowns. For every ERP model or ontology change, describe relationship and display impacts in the API record. Request review, matching graph and form updates and browser tests through a Main-Sequence-ERP issue. For storage-only changes, explain why relationships remain accurate.

## Verify and report

Run focused tests here against compatible published contracts or authorized APIs. Request consumer test evidence through the linked GitHub issue. Before local data mutation, confirm a ready MetaTables SQLite runtime and the expected local DataSource. Use isolated data for mutation tests. With permission for a real run, use the authorized API or local job and read back the receiving record. Keep fixtures and real-provider evidence separate. Never change data just to produce a passing demonstration.

Record the revision, checks run, exact result, untested paths and rollout status. Update affected local ADRs, guides, contracts and examples. Link the implementing commit and verification when authorized to update or close the issue. Respect the issue's completion criteria and target branch. A local commit alone does not establish a deployed fix. Obtain explicit approval after local verification before a deployment-triggering push, tag or workflow.
