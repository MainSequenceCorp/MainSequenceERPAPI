# Direct document intake

Base can retain an authenticated original before there is an invoice.
It passes a selected revision to DocumentIntelligence and reports its
extraction status. It never creates a purchase, expense, payment or posting.
Drive submissions still use Finance delivery admission. Their original
file identities and review actions stay there.

## Availability and access

This version is opt-in for single-user local development. Use the existing
signed-in SDK session and a verified local MetaTables SQLite DataSource.
Base revision 0007, Settings, active Finance and Finance 0013 must share the
same source. Configure the normal local Settings scope and provisioned
modules. Launch the local Base API on loopback port 38651. The target for
service calls is the documented single-user DocumentIntelligence HTTP v1
API on loopback port 8001. That service independently authenticates the
local SDK user. Enable its exact owner and installation grant for submit
and read only. Keep both services private. Sync may incur provider usage
if pointed at a configured service.

The operator supplies `ERP_BASE_DOCUMENT_INTAKE` as JSON to the local API
processes. This example uses synthetic identifiers.

```json
{
  "environment_uid": "00000000-0000-4000-8000-000000000001",
  "actor_uid": "00000000-0000-4000-8000-000000000002",
  "installation_uid": "00000000-0000-4000-8000-000000000003",
  "companies": ["00000000-0000-4000-8000-000000000004"],
  "writable": true,
  "purpose": "purchase-review",
  "profile": "purchase-documents@v1",
  "policy": "office-purchases-visual@1"
}
```

The operator pins the verified person and Environment. Browser requests
supply neither. The current person needs Base read and Finance read. The
write flag and Base write permission govern both submission and sync.
Connector tokens and delegated identities cannot perform these actions.
The company must be active and in the explicit list. Disable by removing
the setting. Hosted discovery and writes remain disabled. The private
local vault defaults to `.local/base-originals` and can use a separate
owner-only directory through `ERP_BASE_ORIGINALS_DIR`. Preserve the directory
across restarts and restrict filesystem access. Store no live records there.

## HTTP v1

The Finance readiness contract list can include
`base.document-intake@v1` as a discovery hint. All paths here are relative
to `/api/base/v1/documents/`. Use the authenticated ERP transport. The
list and responses carry this same contract identifier.

| Method and suffix | Input | Result |
| --- | --- | --- |
| GET `capabilities/` | None | `enabled`, allowed `companies` with UID and display name, `media_types`, `max_bytes`, `can_upload` |
| GET collection | `operating_company_uid`, optional `document_uid`, zero-based `page_index` and `page_size` from 1 to 100 | `items`, `total`, `page_index`, `page_size`. Current heads by default. A document filter selects that document's revisions newest first. |
| POST collection | Upload JSON | Current state of the submitted revision |
| POST `artifacts/` | Authorized snapshot JSON | Current state of the submitted revision |
| POST `{document_uid}/revisions/{revision}/sync/` | `operating_company_uid`, `expected_version` | Current state after one bounded submission or poll |

For a new original, send a fresh UUID as `request_uid`, an allowed
`operating_company_uid`, `expected_head_revision` equal to zero, `media_type`
and a canonical Base64 string in `content_base64`. The original can be a
PDF of 1–100 pages or a single PNG or JPEG up to 25 million pixels. The
byte limit is 2,000,000. The service policy can impose stricter limits.
For a replacement also include `document_uid` and set
`expected_head_revision` to the current revision. Preserve a lost request
exactly, including its UUID. Reuse with changed content returns 409.
After a stale head or version conflict, reload and select the intended
revision again.

For programmatic Artifact submission, use the same fields but replace
`content_base64` with `artifact_uid` and `artifact_revision` equal to
`sha256:` plus the 64 lowercase digest characters. The operator must add
`artifacts` to the binding as a map from company UUID to a map of approved
Artifact UUIDs and exact digests. Pin the exact HTTPS download hosts in
`artifact_hosts`. The SDK must authorize the object in the same Environment,
and the DI grant must also authorize the immutable snapshot. The API checks
the digest on download and on replay. A stale snapshot needs a new request.
Signed links never cross the API boundary.

Each revision exposes its company and document UIDs, stable `display_name`,
`revision`, operation `version`, `is_head`, `source`, `media_type`, `byte_length`,
UTC `created_at`, `status`, `can_replace`, `can_sync` and optional delay
`retry_after` in seconds. Only the current head permits actions. A
`duplicate` is a history record with no dispatch. Replacing the same
pending head with identical bytes returns 409 and preserves its eligible
operation. Confirmed Drive or Gmail originals suppress a second extraction
in that company. Failed checks and abandoned, never-sent revisions do not
permanently reserve the bytes. A successful extraction gives `succeeded`.
Warnings or a service review hold give `review`. Neither creates a Finance
decision. Terminal integrity failures give `failed`. No original, printed
fact, signed link, provider payload or private run identifier is returned.

## Automatic recovery

An application may use these JSON routes without a browser. Save the
request UUID before sending an original. Reuse the same payload after an
uncertain upload. Poll only `queued`, `processing` or `retry` heads with
`can_sync` true. Respect `retry_after` and reload after a lost response.
The durable operation checks the original and the implicit service run
before retrying a submission. A lost worker lease can be reclaimed after
120 seconds. Do not start a new extraction to recover a missing receipt.

An authorized local operator can run a single bounded pass against
the local API using its configured binding and verified local DataSource.

```bash
.venv/bin/python -m scripts.erp.base.drain_documents --source "$SOURCE_UID" --company "$COMPANY_UID"
```

The command reports counts only. It visits one page of 25 heads by default.
Use `--first-page` and `--pages` for additional ranges, up to 10 pages per
invocation. Repeat after an unconfirmed response. No schedule is installed.
Hosted use requires separately verified workload delegation, Artifact and
storage grants, private retention and cleanup, migration and deployment.
