# CRM outreach and Marketing campaigns

18 November 2026 · Ownership review, gap analysis and competitor comparison

## Recommendation

Keep the existing Campaigns feature in CRM. Rename it to
**CRM → Outreach Sequences** across the UI, Help, URLs, HTTP API paths and
MCP tools. This makes clear that it guides follow-up with individual Contacts.
Carry the stored records and permissions through the coordinated cutover.
Keep **Marketing → Mailings** and **Subscribers** for today's workflow. Use
**Marketing Campaigns** for future initiatives that group assets and track
results. Use **Journeys** for future audience-based automation if that workflow
is needed. This is an analysis of the checked-out code and documented evidence.
The proposed decision for the rename and reply handoff is recorded in
[ADR 0004](adr/0004-crm-outreach-sequences-and-marketing-replies.md).

## What exists today

| Boundary | CRM Campaigns | ERP Marketing |
| --- | --- | --- |
| Audience | Explicit enrollment of an existing CRM Contact. One participant per Contact and campaign. | Explicit mailing recipients from Subscribers. A Subscriber references a Base person and a normalized email on that person, with recorded subscription or withdrawal evidence. |
| Main record | A directed graph of task definitions. Each participant gets one current CRM Task at a time. | A Mailing contains one drafted message and a reviewed audience. Queueing freezes both. Recipient rows hold captured content and outcomes. |
| Progress | An authorized person or agent advances eligible work, prepares a briefing and records a declared outcome with evidence. A wait permits later review. | An operator captures eligible recipients in batches and records simulated engagement. Capture rechecks the current email and subscription and records suppression. |
| Content | CRM Agent Prompts, typed inputs and results, completion criteria. | Plain-text subject/body and preview sender. |
| Measurement | Persisted prompt A/B assignments, declared success outcomes, observation windows and changed exposure. | Local capture, suppression and cancellation counts plus simulated opens, clicks, replies and bounces. |
| Authorization | CRM capabilities and Campaigns extension configuration. Linked Task, Prompt and Contact lifecycle rules are enforced by CRM. | Marketing permissions and Base reference access. The optional CRM link also requires CRM access and an active matching Contact. |

[CRM Campaigns concepts](../../docs/crm/concepts/outreach-sequences.md) · [Marketing concepts](../../docs/marketing/concepts.md) · [Marketing API ADR](../marketing/adr/0001-marketing-api.md)

### What actually overlaps

- **Identity and targeting.** Both refer to people. Base owns the person and
  their contact details. CRM owns its Contact and sequence enrollment. Marketing
  owns the address-level subscription and mailing eligibility. An enrollment
  carries no subscription evidence. A withdrawal does not settle a CRM Task.
- **Steps and timing.** CRM expresses ordered work and branches based on an
  explicit task outcome. A Marketing mailing handles one message and uses a
  resumable recipient queue. A future Marketing Journey could add delays and
  event-based branches under Marketing's recipient rules.
- **Messaging and experiments.** Both can concern email. CRM's current graph
  provides prompts and records the result of work performed through authorized
  channels. Marketing owns message content, audience and the eventual delivery
  record. A CRM prompt experiment measures task outcomes. A future Marketing
  email experiment would measure its own content variants and engagement.
- **Follow-up and attribution.** Marketing can already link one existing,
  readable, active CRM Task after a simulated reply for the same adopted Base
  person. The loopback-only adapter reads the CRM records and Marketing stores
  the Task UID. The action creates no Task or sequence enrollment. Marketing's
  current source label is text. Campaign-to-opportunity attribution is a gap.

[CRM progression and A/B rules](../../docs/crm/concepts/outreach-sequences.md) · [Marketing owner adapter](../../src/erp/marketing/dependencies.py#L32) · [Original OpenERP mapping](../marketing/openerp-coverage.md)

Moving the current graph to Marketing would put ordinary CRM Task completion,
reopening, Contact reassignment and merge rules across a module boundary. It
would also make live work depend on Marketing activation. The existing CRM Task
and Prompt guards are evidence that the graph belongs with CRM. Base remains
required for ERP. Keep CRM and Marketing independently selectable, with the
follow-up as an optional workflow that checks both modules and permissions.
[CRM lifecycle rules](../../docs/crm/concepts/outreach-sequences.md#progression) · [Module registry](../../src/erp/modules.py)

```mermaid
flowchart LR
    base["Business Directory · shared person"]
    crm["CRM Contact"]
    task["Outreach Sequence · prompted CRM Task"]
    subscriber["Marketing Subscriber · address and subscription"]
    recipient["Mailing recipient · engagement history"]
    base --> crm --> task
    base --> subscriber --> recipient
    recipient -. "Today · link an existing Task after a simulated reply" .-> task
```

## Competitor comparison

| Product | Sales follow-up | Marketing workflow and measurement |
| --- | --- | --- |
| **Odoo 19** | CRM activities are lead and opportunity follow-up. Activity plans schedule predefined activities for the team. [CRM activity plans](https://www.odoo.com/documentation/19.0/applications/sales/crm/optimize/utilize_activities.html) | Email Marketing owns mailings, lists and unsubscription. Marketing Automation runs audience-filtered activities with triggers, test runs and metrics. Leads and opportunities can be an audience source. [Email Marketing](https://www.odoo.com/documentation/19.0/applications/marketing/email_marketing.html) · [Unsubscriptions](https://www.odoo.com/documentation/19.0/applications/marketing/email_marketing/unsubscriptions.html) · [Marketing Automation](https://www.odoo.com/documentation/19.0/applications/marketing/marketing_automation.html) · [Audience targeting](https://www.odoo.com/documentation/19.0/applications/marketing/marketing_automation/target_audience.html) |
| **HubSpot** | Sales Sequences combine individual mailbox emails and follow-up tasks. Replies and meetings can end enrollment. [Sales Sequences](https://knowledge.hubspot.com/sequences/create-and-edit-sequences) | Marketing Campaigns group assets, goals, budgets and measurement. Workflows provide criteria-based enrollment and actions. Marketing email has its own subscription types. [Campaigns](https://knowledge.hubspot.com/campaigns/create-campaigns) · [Workflows](https://knowledge.hubspot.com/workflows/create-workflows-from-scratch) · [Subscription types](https://knowledge.hubspot.com/marketing-email/set-up-email-subscription-types) |
| **Salesforce** | Sales Engagement Cadences guide reps through outreach for individual prospects from a work queue. [Sales Engagement Cadences](https://help.salesforce.com/s/articleView?id=sales.high_velocity_sales_cadences.htm&language=en_US&type=5) | Account Engagement's Engagement Studio uses recipient lists, conditional steps and waits, and supports a CRM Task handoff. Salesforce also has a separate Campaign record for membership, response tracking and opportunity influence. [Engagement Studio](https://help.salesforce.com/s/articleView?id=mktg.pardot_engagement_studio_how_es_works.htm&language=en_US&type=5) · [Program actions](https://help.salesforce.com/s/articleView?id=mktg.pardot_engagement_program_actions.htm&language=en_US&type=5) · [Campaigns FAQ](https://help.salesforce.com/s/articleView?id=sales.faq_campaigns.htm&language=en_US&type=5) |

The comparison supports three distinct product concepts for our ERP. A sequence
organizes rep follow-up. A campaign records an initiative and its results. A
journey runs actions for an eligible audience. Salesforce illustrates why a
marketing campaign may still be visible from a CRM opportunity. A reference
across modules can show that relationship while the owners keep their own
commands, records and permissions.

## Gaps and proposed order

| Priority | Gap | Proposed owner and scope |
| --- | --- | --- |
| 1 | The name **Campaigns** implies mailing or journey automation to users. | CRM adopts **Outreach Sequences** in the UI, guide, browser and API URLs, and MCP tool names. Marketing keeps **Mailings** and **Subscribers**. Migrate consumers and retire the old public names in a coordinated cutover. |
| 2 | Marketing cannot run a production mailing today. It lacks provider delivery, recipient self-service preferences, durable scheduling and verified engagement. | Marketing owns audience preview, reusable lists or segments, subscription scope and suppression. A provider owns transport and event evidence. Build a bounded mailing pilot with dispatch-time eligibility, idempotent sending, unsubscribe and verified event ingestion before calling anything delivered or replied. |
| 3 | A Marketing response cannot yet become new CRM work through a verified, controlled handoff. | Keep the existing link. For real engagement, add a reviewed handoff that resolves the shared Base identity and invokes a CRM-owned, authorized command. Store the source event reference and prevent duplicate Tasks. Both modules must be active. A simulated event remains a fixture for local testing. |
| 4 | Marketing has no initiative grouping or reliable campaign-to-pipeline attribution. | Add a Marketing-owned Campaign record when there is a need to group several mailings or assets with a goal and source. Show attributed CRM results through an explicit reference and documented attribution rules. Report delivery, engagement and CRM opportunity outcomes separately. |
| 5 | Marketing lacks automated nurturing. CRM has a general Task list, and the sequence feature lacks a dedicated rep work queue across sequences and routing from verified replies. | Add Journeys when prioritized, with Marketing-owned enrollment, triggers, event waits and approved actions. Improve CRM's own follow-up workflow independently. Reuse canvas and graph-validation primitives if both implementations need them. |

Example boundary: send a product webinar invitation to opted-in subscribers
through Marketing. Record a verified request for a demo. An authorized person
reviews the request and creates or links a CRM follow-up. The CRM owner decides
whether to enroll the Contact in an outreach sequence. If either module is
inactive, its business commands stay blocked and the other module can still
perform its independent work.

Two small gaps can be handled separately. The mailing UI and guide describe
ten captures per batch, while the policy-guarded API now caps a batch at nine.
A previously linked CRM Task also still shows an **Open CRM follow-up** action
when CRM is inactive. Keep the stored link and show its availability before
navigating. The route already checks access. [Guarded capture limit](../../docs/marketing/concepts.md#mailing-and-subscription-concepts)

## Verification limits

CRM's current behavior is supported by the historical 24 October hosted
PostgreSQL fixture, which exercised the Campaign Graph and two Contact paths.
It was a point-in-time check. Some CRM Campaign writes use PostgreSQL-specific
SQL, and the historical test did not exercise live assistant writes or hosted
delegated requester authorization. Marketing's record verifies local SQLite
capture, simulated activity and the loopback Task link. Production provider
delivery, live engagement and hosted Marketing remain unverified. This review
did not inspect live campaign records or run new runtime tests.
[CRM verification](../../docs/crm/delivery/verification.md#campaigns-module-2026-10-24) · [Marketing verification](../marketing/verification.md)
