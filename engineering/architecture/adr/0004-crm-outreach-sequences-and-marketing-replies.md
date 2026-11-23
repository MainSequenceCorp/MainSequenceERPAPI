# ADR 0004 · CRM Outreach Sequences and Marketing replies

**Date** 18 November 2026

**Status** Public rename implemented locally. The Marketing reply handoff remains proposed.

## Context

CRM Campaigns enroll individual Contacts in a graph of prompted Tasks. CRM
owns the Task lifecycle, enrollment, outcomes and progression. Marketing owns
mailings and recipient results. Its current local workflow records simulated
engagement and can link an existing CRM Task for the same person after a
simulated reply. A production reply handoff and sequence enrollment from that
handoff are proposed behavior. [Ownership and gap analysis](../crm-marketing-campaign-gap-analysis.md) · [Current Marketing behavior](../../../docs/marketing/concepts.md) · [CRM Campaigns design](../../../docs/crm/outreach-sequences/adrs/0001-campaign-task-graph.md)

## Decision

Rename the existing CRM Campaigns feature to **Outreach Sequences** across
navigation, page titles, Help, browser URLs, HTTP API paths and MCP tool names.
Keep the feature in CRM and carry its permissions, stored records and record
UIDs through the cutover.
Reserve **Marketing Campaigns** for future marketing initiatives and
measurement.

A verified, actionable Marketing reply goes to review. The usual outcome is
one CRM follow-up Task. Enrollment in an Outreach Sequence is a separate,
explicit CRM decision for work with a repeatable multi-step objective.

## Public rename and cutover

| Surface | Previous | Renamed |
| --- | --- | --- |
| App routes | `/campaigns` and its child routes | `/outreach-sequences` and the corresponding child routes |
| User guide | `/docs/campaigns/` and its child pages | `/docs/outreach-sequences/` and the corresponding child pages |
| HTTP API | `/extensions/campaigns/`, including the `campaigns/` collection | `/extensions/outreach-sequences/`, with the `sequences/` collection and corresponding graph, prompt, participant and task routes |
| MCP | `crm_campaigns_*`, `crm_campaign_prompts_*`, `crm_campaign_participants_*` and `crm_campaign_tasks_*` | One `crm_outreach_sequences_*` family, including `crm_outreach_sequences_list`, `crm_outreach_sequences_graph_update`, `crm_outreach_sequences_prompts_list`, `crm_outreach_sequences_participants_create` and `crm_outreach_sequences_tasks_advance` |

Treat this as a breaking public contract change. Migrate the frontend, API
clients, Agent tool references, published skills, route discovery and Help links
as part of the same cutover. The rename covers paths, discovery and tool names.
Existing request and response field names such as `campaign_uid` remain part
of the payload contract, and the operator switch stays `extensions.campaigns.active`.
Verify that existing records open at their new URLs and that MCP
discovery advertises the new names. Retire the old public routes and tools
after consumers migrate so the renamed feature has one public vocabulary.
[Current routes and tools](../../../docs/crm/api/outreach-sequences.md)

## Ownership

| Module | Responsibility |
| --- | --- |
| **Marketing** | Record the reply and its evidence, correlate it to the mailing and recipient, and apply relevant subscription or suppression changes. Flag actionable replies for review and retain the resulting CRM Task reference when one exists. |
| **Base** | Supply the shared person identity. Use the person's active CRM Contact link to resolve the handoff in the same Organization Environment. Route missing or ambiguous matches to review. |
| **CRM** | Decide how to follow up, assign the owner and due date, create or reuse a Task, and control enrollment, progression and resolution. |

The handoff is optional. Both modules must be active and the actor must have
the permissions required by each owner. If CRM is inactive, unavailable or
inaccessible, Marketing retains the reply for review. CRM can continue its
own outreach when Marketing is unavailable. [ERP module activation](0001-user-preferences-and-module-activation.md) · [Existing CRM Contact resolution](../../../src/erp/marketing/dependencies.py#L76)

## When a reply becomes a Task

| Reply or situation | Proposed handling |
| --- | --- |
| A person asks for a demo, quote or substantive follow-up | Review the reply and its matched Contact. Create one CRM Task or attach the reply to an open Task covering the same conversation and intent. |
| The intent or person is unclear | Keep the reply pending review until someone resolves the ambiguity. |
| Out-of-office reply, automated notice or bounce | Record the appropriate mailing result. These events do not normally create a CRM follow-up. |
| Unsubscribe or request to stop contact | Record the applicable suppression or communication restriction. Keep the reply out of enrollment and honor the restriction in future outreach. |
| Simulated reply | Keep it as test evidence. It does not initiate production follow-up or sequence enrollment. |

Use the stable Marketing reply ID and Organization Environment to reconcile
retries so one reply cannot create duplicate CRM Tasks. Pass the source
reference and the minimum context needed for follow-up. Keep the reply evidence
with Marketing and apply CRM's own authorization to the resulting Task.

## When a Contact enters an Outreach Sequence

An authorized CRM owner chooses enrollment after review when these conditions
are met:

1. The Contact has been resolved and there is a clear objective that needs
   several planned steps. A single pricing question usually needs one Task.
   A qualified prospect entering a defined discovery process may need a sequence.
2. The chosen sequence is active, runnable and appropriate for the Contact's
   objective. Check communication restrictions before any outreach step.
3. Existing related work has been reviewed. If the Contact is already enrolled
   in the relevant sequence, bring the reply to the current owner and Task.
   The reply alone does not complete the step, advance the graph or create
   another enrollment.

When review leads directly to enrollment, CRM creates the first sequence Task
through its normal advancement command. If a standalone Task already exists,
the CRM owner links or resolves it through the normal Task lifecycle. Each
sequence step continues to use CRM's existing outcome and evidence rules.
[CRM enrollment and advancement](../../../docs/crm/concepts/outreach-sequences.md#progression)

## Consequences

This split gives Marketing a visible record of the reply and its disposition.
CRM can handle a single request promptly and use a sequence when sustained
follow-up serves the Contact. Each module keeps its own business records and
permission checks. The production handoff remains proposed.
