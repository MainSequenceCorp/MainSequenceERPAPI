# People API contract

All business routes start `/api/people/v1`. Verified SDK identity is installed once;
there are no caller-supplied user IDs. The local wrapper rejects external origins,
non-loopback clients and forged identity headers. Public `/healthz` reports process
status only. `/ready/` validates People/Base bindings and caller access; it returns
module, revision, source, capabilities, actor UID and optional integration flags.

`employees`, `departments` and `absences` provide GET collection, GET `discovery/`,
GET `{uid}/`, POST collection and PUT `{uid}/`. Collections use the pinned Command
Center `resource_collection@v1` shape (`items`, `pageInfo`) and strict discovery
shape. Queries: `page_index` 0–100000, `page_size` 1–100 (25 default), `search`
(max 200), `state`; employees/departments accept `operating_company_uid`, absences
accept `employee_uid`. Filters apply before count and page. Unknown resources 404.

All create requests require `request_uid` UUID. Updates require positive integer
`expected_version`; booleans and unknown fields are rejected. Department fields:
`name`, `description` (optional), `operating_company_uid`. Employee fields:
`person_uid`, `operating_company_uid`, nullable `department_uid`, `job_title`,
`start_date`, nullable `end_date`. Absence fields: `name`, `employee_uid`,
`start_date`, required `end_date`, plus `expected_employee_version` for both create
and update. Employee identity, department company and request employee are immutable.
Server returns full authoritative records; absence detail includes current employee
version/state and inclusive `calendar_days`; department detail includes active members.

The delegated Workspace Users command can register an Employee after Base confirms
the roster member's Person. It checks `people.write` and `people.read`, active
Base references and a shared DataSource. The command pins the approved operating
company or the company in Shared defaults. The Employee transaction rechecks the
enrollment, source link and module permissions. A new Employee and its creation
audit commit together, with the Workspace operation UID in the audit context.
The result includes `employee_uid` and `employee_outcome` (`created` or `reused`).
Retries and concurrent registrations reuse the unique Person and company pair
without changing fields or adding duplicate audits.

Employee list and detail responses can contain `start_date: null` for imported
staff whose employment start is unknown. Standard Employee POST and PUT still
require a date. Absence entry, submission, approval and project staffing return
`409 employment_start_required` until People verifies the start through an edit.

POST `{employees|departments}/{uid}/actions/{archive|restore}/` accepts
`expected_version`. POST `absences/{uid}/actions/{submit|approve|reject|cancel}/`
accepts `expected_version`, `expected_employee_version`, `note` (max 1000).
Reject/cancel require a nonblank note. Decision actor/time cannot be supplied.
Approval/rejection by the creator is 403. Decisions retain their note when later
cancelled; cancellation stores its separate reason.

GET `references/{people|companies|departments|employees|tasks}/` returns paginated
choices through owner reads. People choices are Base persons, not organizations.
Departments/employees return active choices and support company filtering. Tasks
require enabled Projects/read access. GET `project-tasks/{uid}/` returns a task
with current parent version for staffing review.

POST `employees/{uid}/staff/` accepts `expected_version`, `task_uid`,
`expected_task_version`, `expected_project_version`. It returns `{employee,task}`
after one governed transaction. Requires People manage, Projects write/read and
Base read; foreign source, company mismatch, frozen task/project or inactive/out-of-date
employment are rejected. Projects alone authors its assignment commands. Audit records
link staffing to the target task. No foreign domain model is imported by People.

GET `{resource}/{uid}/audit/` uses the same pagination bounds and returns immutable
actor/action/version/time/field names and optional public operation lineage context.
It never exposes an unaudited mutation as success. 422 covers strict validation and
invalid references; 403 permissions; 404 missing records; 409 stale versions, duplicate
request or identity and state/business conflicts; 503 unavailable dependencies.
Do not auto-retry mutations. Read the original request UUID after uncertainty, or
reload an existing record and its affected task before considering another command.

## Restricted schedules and payroll

Readiness advertises `people.agreements@v1`, `people.compensation@v1` and
`people.payroll@v1`. All paths below use
`/api/people/v1/employees/{uid}/terms/` and require the employing company
UUID as the `company` query parameter. No private fields, revision counts,
audit values or draft terms appear on Employee records. Migration 0003
adds an empty restricted history and does not infer dates or pay.

The person needs People read access plus explicit company permissions.
Hosted configuration `PEOPLE_PRIVATE_TEAMS` maps each company UUID to
permission names and lists of team UUIDs. Use agreement.read and
agreement.write, compensation.read and compensation.write, payroll.read
and payroll.write. There is no implicit hosted admin or Finance grant.
The verified local operator can exercise every role with synthetic data.
Direct GET `rights/` lists permissions for the session. Private writes
require the corresponding read and write permissions and agreement.read.

### Direct operations

GET the root with `kind=agreement` or `kind=compensation` and an optional
timezone-aware recorded `cutoff`. Pick the latest revision per subject at
that instant and then the interval containing the effective day. POST the
root with kind, immutable subject_uid, request_uid, expected_version
(0 for new), name, reason and a complete list of segments. All identities
are UUIDs. Each segment has inclusive start, nullable inclusive end and a
restricted evidence reference. Keep intervals ordered, without overlaps.
Working time has decimal string hours and unit. Pay requires a fixed
agreement_uid, decimal string amount, three-letter currency, basis,
recurrence (recurring or once) and optional condition. A single occurrence
starts and ends on the same day. Cover every pay interval with the linked
agreement. Parallel agreements and components keep different identities.

To change 40 to 35 hours or 3000 to 3100 in February, submit a new version
with the unchanged January and March segments. Prior cutoffs still return
the earlier values. End the last interval to terminate. An unknown
employment start requires explicit agreement dates. Close affected pay
and agreements before shortening employment. Rehire under a new agreement
and use a different employment for a different company. Archive preserves
readable history and prevents further schedule writes. Conflicting edits
return 409. Invalid intervals return 422. Retry the same request UUID and
body or check authorized history for that request. Each accepted revision
is its own restricted audit entry.

### Delegated payroll

Direct payroll.write controls GET and POST `grants/` for this employment.
Use the [Finance grant envelope](../finance/api.md#financereviewv1) with
the separate `people.payroll-read` binding and required start and through
dates. An authorized target must retain payroll.read, agreement.read and
compensation.read. The company, employee, person, period, expiry, binding,
workload, active revision and policy generation are rechecked every time.
Use enabled false to revoke the current version. No scheduled actor.
Disconnection and reactivation require fresh grants.

A registered processor uses GET `grants/current/?binding=...` in the
specified employment to resolve only its own valid grant. POST `payroll/`
with grant_uid, purpose payroll, start, through and optional recorded cutoff.
Return clipped segments with subject and immutable revision references.
No evidence, employee names, approval notes or actors are included.
Reuse cutoff and snapshot when following next as cursor. Pages contain
up to 50 segments. Restart on 409. Denial returns 403 without values or
counts. Successful accesses record a restricted grant reference and actor.
Rejected reads record a payload-free denial in the service log.
See `tests/erp/people/test_terms.py` and
`tests/erp/finance/test_scoped_http.py` for runnable local examples.
