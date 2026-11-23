# ERP MCP phase 5 release preflight

**Date** 19 November 2026

**Updated** 21 November 2026

The user approved the phase 5 Production deployment. The expired Main
Sequence session blocked the 19 November preflight. On 20 November, the
user reauthorized the official CLI and the backend verified the session.
Production is Environment `18595d12-f92a-4960-84cd-0c6798a1ad25`.

## Published Git baselines

| Artifact | Remote main | Registered source to preserve |
| --- | --- | --- |
| API, migration Job and assistant | `76341c08e112aa1fd4c1072678fa7ece78b3f17a` | `crm` at `api/crm/main.py` and `migrate-crm` at `jobs/migrate_crm.py`. The published workflow points `crm-assistant` at `api/agents/crm/main.py`, while the serving Agent revision was indexed from `api/tau/main.py`. The Agent binds `mcp_applications: [{resource: crm}]`. |
| ERP site | `3f4576b6d3c4fdf120f70fe0c449d7a9826b4b5f` | `crm-site`, with the Environment-resolved binding to API resource key `crm`. |

These are Git commits observed before publishing the rollout. The baseline
active revisions were API `3b3e5a21-1857-45da-ab64-fc039a9028ef`, Agent
`5b525035-65d3-4925-822f-504300b12555`, and site
`9adbfc2d-92ff-4538-a8ee-361c4131d315`. The baseline API is suitable
only before the additive Settings migrations. After those migrations use
the compatibility revision as the API rollback target.

The separate release drafts at `/tmp/erp-mcp-api-phase5.bhjEyQ` and `/tmp/erp-mcp-front-phase5.EewAgu`
are based on the observed remote commits. The API draft carries forward
the published batch catalogue checks. The site draft preserves the
published timeout for module policy and catalogue operations and its strict
committed-navigation build check. The isolated release checkouts preserved
unrelated changes in both working trees.

The assembled API passed 106 focused tests and a strict documentation build.
Three loopback tests passed against a verified, disposable MetaTables SQLite
DataSource after real SDK sign-in. Those tests covered all 16 pilot tools
with CRM disabled and the expanded tool workflows in a separate scope.
The site passed ten frontend tests and the application and documentation builds.

The API draft and local source now accept the 21 cached Campaign tool names and
the seven old CRM skill URLs. Tests read all ten legacy files and check their
manifest digests. The previous Campaign HTTP endpoints now share the Outreach
Sequence handlers and the old bootstrap flag mirrors the current flag.

## Production rollout

1. Publish an API compatibility revision before the additive User Preferences
   and Finance schema changes. The old API required the previous exact binding
   revisions. Compatibility commit `1d187030e41ad902f9a5b06ec60e6e3d12bdf60f`
   accepts both generations. The backend dispatched workflow
   `3f7ddb27-8610-49f7-8c32-452578ab1a17` and migration JobRun
   `b0ca0901-8b61-4bb8-8fbf-bbf34dc53f8c`. Both succeeded. API
   compatibility revision `427f96d3-180f-435b-be7c-d49066e61ba3`
   served ERP bootstrap with HTTP 200 and the existing Google connection.
2. Promote the ERP MCP API and verify the live requester-filtered catalogue,
   Directory and Settings reads, and legacy CRM skill and Campaign aliases.
   Production has one accessible Google connection. Preserve the existing
   Google REST routes, OAuth ingress and connection. The separate connector
   cutover needs its own release verification. The ERP MCP commit is
   `ae0b08c641bfa233cb1a038cd4f0a845996f19e9`, workflow run
   `9dea82b1-a7f8-4364-bff4-08f5d401660d`, API deployment run
   `744316b3-465f-4bb8-84ff-b6c0475eb40b`, and migration JobRun
   `3ab84f4f-8d67-44dc-9419-7610b4695ae0`. The workflow and migration
   succeeded. API revision `1c8406a3-2691-4346-a2e3-78266eaa412c`
   returned ERP bootstrap with the existing Agent, one accessible Google
   connection, 140 tools for this requester, and 25 grouped skills.
   `erp_modules_list`, `erp_tools_describe`, `base_parties_list`,
   `settings_preferences_get`, and the cached `crm_campaigns_list`
   alias returned `ok`. The old CRM core skill URI and a linked resource
   both resolved. The published skill manifest has no connector skill.
3. Promote the existing Harness Agent after the ERP MCP is ready and verify
   the actual tool results in a fresh hosted session. Production has Base
   and CRM active. Use Directory and personal Settings for the hosted
   non-CRM checks. Catalog and Sales are inactive in this Environment and
   have local loopback coverage.
   Restoring the indexed `api/tau/main.py` also unblocked the existing
   automatic Agent deploy at the API commit. Agent run
   `04099201-9a3b-4024-b077-297901dedb85` activated revision
   `c15e451f-f606-46c9-b134-77ad47d1d56f` while the API migration
   was running. The final declaration puts the Agent behind the API
   in the same release workflow. Commit
   `de7aa1a9ea4e388b4d76ba83c4d5ea53339d88aa` passed validation and
   `v0.1.17-erp-api` triggered workflow
   `a41ed4ff-f87c-4e6c-99a0-fdf520619e61` with the shared API dependency.
   Migration JobRun `3016d72b-30a1-4cdb-b53d-d2687625a8dd` succeeded.
   The API activated at 14:05:53 UTC and the assistant activated at
   14:06:35 UTC. The platform reports both ready and the assistant retains
   requester delegation.
4. Site commit `b2cf8550073e49d08e15cac70fef9973b2cdbb29` activated
   revision `cbb0ff75-1e97-4cdf-8899-a6dcf3a172e5` in deployment run
   `86d12109-73bd-4ce2-a1e4-d65a84a87ce7`. The authenticated browser
   displayed the new `/docs/assistant/` guide. The application route
   requires the signed-in Command Center host.

| Production resource | Active revision at the 20 November rollout | Deployment run | Rollback revision |
| --- | --- | --- | --- |
| ERP API and MCP | `219bcd7b-6402-49b2-a39e-8fd846fd559a` | `a758d829-8222-4387-9a91-84633e66aa37` | `1c8406a3-2691-4346-a2e3-78266eaa412c` |
| ERP assistant | `32b28d88-3bf7-4626-b515-328a7c5a10b4` | `73ae7974-76c0-44f8-b644-95e1b431250b` | `c15e451f-f606-46c9-b134-77ad47d1d56f` |
| Shared ERP site | `cbb0ff75-1e97-4cdf-8899-a6dcf3a172e5` | `86d12109-73bd-4ce2-a1e4-d65a84a87ce7` | `9adbfc2d-92ff-4538-a8ee-361c4131d315` |

On the final tagged API revision, ERP bootstrap returned the existing Agent
and direct MCP checks passed for module discovery, schema discovery, Directory,
personal Settings, the Campaign alias, 25 skill entries, and the legacy
CRM skill and resource. The existing Google connection remained accessible
and both OAuth callback paths appeared in Production's effective ingress.

## Hosted assistant verification

The Main Sequence message delivery reached the Agent in fresh session
`9bfde9b8-31c2-4690-8910-8f677e688538`. Its runtime bootstrap returned
HTTP 409 before persisting a turn or executing tools. The signed-in
requester's configured OpenAI Codex connection was active and the Agent's
declared model appeared in the Production provider catalog. The delivery
receipt was uncertain and the message was never resubmitted.
The signed-in Command Center opened the deployed ERP site and assistant.
An interactive read-only check asked the assistant to discover
`base_affiliations_list`, run it with a synthetic search, and read
`settings_locale_preferences_get`. The runtime reported that the platform
model relay was missing before any MCP tool could run. The Production
session was `29ebc62f-e5f6-47ed-8dfa-7c580a7d0eb4`. Its runtime log
records HTTP 409 at 14:38:44 UTC with request ID
`1e6a2c55ac7531f7b58e295d6aa76b49`. The verification turn did not
appear in the persisted session history.

The backend used on 20 November returned
`model_provider_credential_unavailable` when its relay setting was empty.
The tagged ERP rollout completed.

### 21 November 2026 retest

Main Sequence backend commit `f78ccce17fed94d831ba569523ab36825cbab336`
defaults to the backend's own `/model-relay` route when
`MODEL_RELAY_BASE_URL` is unset. The running backend reported an unset
override. The signed-in Command Center turn in session
`29ebc62f-e5f6-47ed-8dfa-7c580a7d0eb4` returned HTTP 200 for both Tau
bootstrap and its Codex model request. The platform relay recorded a
response body for that request. The published `ms-tau-sdk` 3.0.3 release
documents the fallback. The active Agent build pins SDK 3.0.2.
[Backend fallback change](https://github.com/Main-Sequence-Server-Side/tdag-django/commit/f78ccce17fed94d831ba569523ab36825cbab336)
· [SDK 3.0.3 release](https://github.com/mainsequence-sdk/ms-tau-sdk/releases/tag/v3.0.3)

The retest used Production API revision `ed5b2e21-0f5d-473e-972f-80f6debfd41a`
and Agent revision `76974971-9a30-42bf-af4c-76e99f9971e5` from API
commit `0b5e1d58cfe3dc151e25a7a017a4cd0566bd7289`. The site revision was
`293c906c-00ba-41c1-a568-825c6befbedf` from commit
`9cecc95f67bde5fb0b8b185e7982e63e2ea2709d`.

The configured GPT-5.6 Luna also completed a clean-session model call
with HTTP 200 in `f6825088-095e-4146-86ef-b534b9f38fcb`. GPT-5.6 Sol
returned HTTP 200 in separate session
`1c1b7ee7-aa7f-4670-b162-cc53e0014acf`. Both relayed responses had
nonzero byte counts. Neither session recorded an assistant reply or tool
calls after its verification prompt. Codex rejected GPT-5.5 with HTTP
400 for this account in test session
`47b3d2a2-1039-42e5-9359-2437984411b6`. The deployed model configuration
was preserved. The relay fallback is verified. Hosted ERP MCP execution
is still unverified.

Direct requests to the same active Production MCP returned `ok` for
`erp_tools_describe`, `base_parties_list`, and
`settings_preferences_get`.
