"""Deterministic Base operations with atomic version, reference and audit fences."""

from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import and_, func, insert, or_, select, update

from mainsequence.client.exceptions import BadRequestError
from metatables import MetaTableTransactionGuardError
from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.identity_contracts import IdentityDetails, email_key, email_keys
from src.erp.base.metatables import RESOURCES, Allocation, AuditEvent
from src.erp.base.party_references import (
    MERGES,
    alternate_names,
    canonical_party_uid,
    matches_party,
)
from src.erp.base.person_emails import (
    CLAIMS,
    EMAIL_CONFLICT,
    EMAIL_CONFLICT_MESSAGE,
    claim_emails,
    matches_email,
    release_emails,
    without_emails,
)
from src.erp.base.schemas import INPUTS
from src.erp.collections import decode_json_rows, json_rows, read_page
from src.erp.display_names import reference_page, reference_record

# Stored and API value for a Business entity.
BUSINESS_ENTITY_KIND = "organization"


class BaseError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


class Service:
    def __init__(self, store, actor_uid, capabilities, *, consumers=None):
        self.consumers = consumers or {}
        self.store, self.actor_uid, self.capabilities = (
            store,
            UUID(str(actor_uid)),
            set(capabilities),
        )

    def require(self, capability):
        if capability not in self.capabilities:
            raise BaseError(403, "forbidden", "Base access does not permit this operation")

    def table(self, resource):
        if resource not in RESOURCES:
            raise BaseError(404, "not_found", "Unknown Base resource")
        return RESOURCES[resource].__table__

    def scope(self, resource):
        table = self.table(resource)
        return table.c.actor_uid == self.actor_uid if resource == "preferences" else True

    def permission(self, resource):
        return (
            "base.read"
            if resource == "preferences"
            else "base.write"
            if resource in {"parties", "affiliations", "addresses"}
            else "base.configure"
        )

    def get(self, resource, uid):
        if resource == "parties":
            self.require("base.read")
            table, uid = self.table(resource), UUID(str(uid))
            rows = self.store.read(
                select(*self.party_projection(table))
                .where(table.c.uid == canonical_party_uid(uid))
                .limit(1)
            )
            if not rows:
                raise BaseError(404, "not_found", "Base record not found")
            row = self.party_read(rows[0])
            if str(row["uid"]) != str(uid):
                row["resolved_from_uid"] = str(uid)
            return reference_record(row, model=RESOURCES[resource])
        row = self._get(resource, uid)
        return reference_record(row, model=RESOURCES[resource])

    @staticmethod
    def party_projection(table):
        names = alternate_names(table).distinct().order_by(MERGES.c.previous_name)
        return [*table.c, json_rows(names).label("alternate_names")]

    @staticmethod
    def party_read(row):
        seen = {row["name"].casefold()}
        names = []
        for item in decode_json_rows(row["alternate_names"], MERGES):
            name = item["previous_name"]
            if name.casefold() not in seen:
                names.append(name)
                seen.add(name.casefold())
        return {**row, "alternate_names": names}

    def _get(self, resource, uid):
        self.require("base.read")
        table = self.table(resource)
        rows = self.store.read(
            select(table).where(table.c.uid == UUID(str(uid)), self.scope(resource)).limit(1)
        )
        if not rows:
            raise BaseError(404, "not_found", "Base record not found")
        return rows[0]

    def party_uid_group(self, uid):
        self.require("base.read")
        requested = UUID(str(uid))
        table = self.table("parties")
        query = (
            select(table.c.uid)
            .where(matches_party(table.c.uid, canonical_party_uid(requested)))
            .order_by(table.c.uid)
            .limit(100)
        )
        uids = set()
        after = None
        while True:
            rows = self.store.read(query if after is None else query.where(table.c.uid > after))
            uids.update(UUID(row["uid"]) for row in rows)
            if len(rows) < 100:
                if not uids:
                    raise BaseError(404, "not_found", "Base record not found")
                return uids
            after = UUID(rows[-1]["uid"])

    def collection(
        self, resource, *, page_index=0, page_size=25, search="", archived=False, kind=None
    ):
        self.require("base.read")
        table = self.table(resource)
        predicates = [
            self.scope(resource),
            table.c.archived_at.is_not(None) if archived else table.c.archived_at.is_(None),
        ]
        if resource == "parties" and archived:
            predicates.append(
                ~select(MERGES.c.source_uid).where(MERGES.c.source_uid == table.c.uid).exists()
            )
        if kind is not None:
            if resource != "parties" or kind not in {"person", BUSINESS_ENTITY_KIND}:
                raise BaseError(
                    422,
                    "invalid_filter",
                    "Kind is available only in People and business entities. Choose Person or Business entity.",
                )
            predicates.append(table.c.kind == kind)
        if search:
            columns = [table.c.name]
            if "code" in table.c:
                columns.append(table.c.code)
            if resource == "parties":
                columns.append(table.c.identity["city"].as_string())
            matches = [
                func.lower(column).contains(search.lower(), autoescape=True) for column in columns
            ]
            if resource == "parties":
                matches.append(
                    alternate_names(table)
                    .where(
                        func.lower(MERGES.c.previous_name).contains(search.lower(), autoescape=True)
                    )
                    .exists()
                )
                if "@" in search:
                    matches.append(matches_email(table.c.uid, {email_key(search)}))
            predicates.append(or_(*matches))
        page = read_page(
            self.store,
            table,
            predicates,
            (table.c.name, table.c.uid),
            page_index=page_index,
            page_size=page_size,
            projection=self.party_projection(table) if resource == "parties" else None,
        )
        if resource == "parties":
            page["items"] = [self.party_read(row) for row in page["items"]]
        return reference_page(page, model=RESOURCES[resource])

    def person_by_email(self, address):
        self.require("base.read")
        table = self.table("parties")
        rows = self.store.read(
            select(*self.party_projection(table)).where(
                table.c.kind == "person",
                table.c.archived_at.is_(None),
                matches_email(table.c.uid, {email_key(address)}),
            )
        )
        if not rows:
            raise BaseError(404, "not_found", "No active person has this email address")
        return reference_record(self.party_read(rows[0]), model=RESOURCES["parties"])

    def audit(self, resource, uid, action, version, fields):
        return insert(AuditEvent.__table__).values(
            uid=uuid4(),
            resource=resource,
            record_uid=uid,
            action=action,
            version=version,
            actor_uid=self.actor_uid,
            occurred_at=datetime.now(timezone.utc),
            fields=sorted(fields),
        )

    def transact(self, steps):
        try:
            return self.store.write(steps)
        except MetaTableTransactionGuardError as exc:
            if exc.label == EMAIL_CONFLICT:
                raise BaseError(409, EMAIL_CONFLICT, EMAIL_CONFLICT_MESSAGE) from exc
            if exc.label == "merge_operating_company_conflict":
                raise BaseError(
                    409,
                    "operating_company_conflict",
                    "These business entities represent separate operating companies",
                ) from exc
            if exc.label == "one_operating_company_per_party":
                raise BaseError(
                    409,
                    "operating_company_conflict",
                    "This business entity already represents an operating company",
                ) from exc
            raise BaseError(
                409,
                "conflict",
                "Record version, active reference or dependent records changed; reload and review",
            ) from exc
        except BadRequestError as exc:
            # Only a reported database constraint failure is a user conflict.
            payload = getattr(exc, "payload", {}) or {}
            detail = payload.get("detail", {})
            code = detail.get("code") if isinstance(detail, dict) else payload.get("code")
            if code == "compiled_sql_database_error":
                raise BaseError(
                    409,
                    "constraint_conflict",
                    "A unique code or record relationship conflicts with existing data",
                ) from exc
            raise

    def reference_guards(self, resource, data, uid):
        table = self.table(resource)
        guards = []
        for column in table.columns:
            value = data.get(column.name)
            if value is None:
                continue
            for fk in column.foreign_keys:
                target = fk.column.table
                reference_uid = (
                    canonical_party_uid(value) if target is self.table("parties") else value
                )
                predicate = and_(target.c.uid == reference_uid, target.c.archived_at.is_(None))
                if resource == "affiliations":
                    predicate = and_(
                        predicate,
                        target.c.kind
                        == ("person" if column.name == "person_uid" else BUSINESS_ENTITY_KIND),
                    )
                elif resource == "operating-companies" and column.name == "party_uid":
                    predicate = and_(predicate, target.c.kind == BUSINESS_ENTITY_KIND)
                if resource == "addresses" and column.name == "subdivision_uid":
                    predicate = and_(predicate, target.c.country_uid == data["country_uid"])
                if resource == "subdivisions" and column.name == "country_uid":
                    predicate = and_(predicate, target.c.code == data["code"].split("-")[0])
                guards.append(
                    GuardedStatement(
                        select(target.c.uid).where(predicate).with_for_update(),
                        expect_rows=1,
                        label="active_reference",
                    )
                )
                if resource == "operating-companies" and column.name == "party_uid":
                    guards.append(
                        GuardedStatement(
                            select(table.c.uid)
                            .where(table.c.uid != uid, matches_party(column, reference_uid))
                            .limit(1),
                            expect_rows=0,
                            label="one_operating_company_per_party",
                        )
                    )
        if resource == "operating-companies" and data.get("parent_uid"):
            parent = UUID(str(data["parent_uid"]))
            seen = {uid}
            while parent:
                if parent in seen or len(seen) > 16:
                    raise BaseError(
                        422,
                        "invalid_parent",
                        "Operating-company hierarchy must be acyclic and at most 16 levels",
                    )
                seen.add(parent)
                ancestor = self._get(resource, parent)
                guards.append(
                    GuardedStatement(
                        select(table.c.uid)
                        .where(table.c.uid == parent, table.c.version == ancestor["version"])
                        .with_for_update(),
                        expect_rows=1,
                        label="parent_version",
                    )
                )
                parent = UUID(ancestor["parent_uid"]) if ancestor["parent_uid"] else None
        return guards

    def save(self, resource, payload, *, uid=None, expected_version=None):
        steps, uid = self.plan_save(resource, payload, uid=uid, expected_version=expected_version)
        return self.record_result(resource, uid, steps)

    def record_result(self, resource, uid, steps):
        table = self.table(resource)
        statement = (
            select(*self.party_projection(table)) if resource == "parties" else select(table)
        )
        row = self.transact([*steps, statement.where(table.c.uid == uid)])[0]
        return self.party_read(row) if resource == "parties" else row

    def plan_save(
        self,
        resource,
        payload,
        *,
        uid=None,
        expected_version=None,
        create_uid=None,
        skip_consumer=None,
        claims=None,
        provenance=None,
        initial_archived_at=None,
        email_transfer_from=None,
    ):
        """Public command plan for one atomic transaction with a consuming module.

        The caller must execute every returned statement in order, exactly once.
        Claims and provenance are trusted extraction inputs. A trusted merge may
        transfer claims after removing the same addresses from its source record
        in this transaction. HTTP payloads cannot set these parameters.
        """
        self.require(self.permission(resource))
        if resource in {"parties", "affiliations"} and uid is not None:
            previous = self._get(resource, uid)
            if resource == "affiliations":
                payload = dict(payload)
                for exact, period in (("starts_on", "started_period"), ("ends_on", "ended_period")):
                    if period in payload and exact not in payload:
                        value = payload[period]
                        payload[exact] = value if value and len(value) == 10 else None
                    elif exact in payload and period not in payload:
                        payload[period] = str(payload[exact]) if payload[exact] else None
            # Older clients do not know the additive identity/period fields.
            payload = {
                **{k: previous[k] for k in INPUTS[resource].model_fields if k in previous},
                **payload,
            }
        data = INPUTS[resource].model_validate(payload).model_dump(mode="python")
        if resource == "parties":
            data["emails"] = [str(email) for email in data["emails"]]
            data["identity"] = IdentityDetails.model_validate(data["identity"]).model_dump(
                mode="json"
            )
            data["identity"]["socials"] = {
                k: v for k, v in data["identity"]["socials"].items() if v is not None
            }
        table = self.table(resource)
        creating = uid is None
        if creating:
            uid = (
                uuid5(NAMESPACE_URL, "erp-base:settings")
                if resource == "settings"
                else uuid5(NAMESPACE_URL, f"erp-base:preferences:{self.actor_uid}")
                if resource == "preferences"
                else UUID(str(create_uid))
                if create_uid
                else uuid4()
            )
        else:
            uid = UUID(str(uid))
        now = datetime.now(timezone.utc)
        if resource == "settings":
            data["key"] = "default"
        if resource == "preferences":
            data["actor_uid"] = self.actor_uid
        old = None
        if not creating:
            old = self._get(resource, uid)
            if old["archived_at"]:
                if resource == "parties" and self.merged_party(uid):
                    if claims is not None and skip_consumer in old["consumers"]:
                        # The module still owns its profile. Keep the retired Directory
                        # identity as evidence and maintain only that module's usage claim.
                        return self.plan_retired_claim(
                            uid, old, expected_version, skip_consumer, claims
                        )
                    raise BaseError(
                        409, "merged_party", "This business entity was merged into another record"
                    )
                raise BaseError(409, "archived", "Restore this record before editing")
            for field in (
                "code",
                "kind",
                "party_uid" if resource == "operating-companies" else "code",
                "operating_company_uid" if resource == "number-sequences" else "code",
            ):
                if field in data and str(data[field]) != str(old[field]):
                    raise BaseError(422, "immutable_field", f"{field} cannot change after creation")
            if expected_version != old["version"]:
                raise BaseError(409, "stale_version", "The record changed; reload before saving")
        version = 1 if creating else expected_version + 1
        values = {**data, "updated_at": now, "updated_by_uid": self.actor_uid, "version": version}
        if resource in {"parties", "affiliations"}:
            values["consumers"] = claims if claims is not None else (old or {}).get("consumers", {})
            values["provenance"] = (
                provenance if provenance is not None else (old or {}).get("provenance", {})
            )
        guards = self.reference_guards(resource, data, uid)
        if creating:
            values.update(
                uid=uid,
                created_at=now,
                created_by_uid=self.actor_uid,
                archived_at=(
                    datetime.fromisoformat(initial_archived_at)
                    if isinstance(initial_archived_at, str)
                    else initial_archived_at
                ),
            )
            if resource == "number-sequences":
                values["next_number"] = 1
            write = insert(table).values(**values)
        else:
            write = GuardedStatement(
                update(table)
                .where(
                    table.c.uid == uid,
                    table.c.version == expected_version,
                    table.c.archived_at.is_(None),
                    self.scope(resource),
                )
                .values(**values),
                expect_rows=1,
                label="record_version",
            )
        projections = self.consumer_steps(
            resource, old, {**(old or {}), **values, "uid": str(uid)}, skip_consumer
        )
        email_steps = []
        if resource == "parties" and data["kind"] == "person":
            previous_emails = email_keys(old["emails"]) if old else set()
            next_emails = email_keys(data["emails"])
            if removed := previous_emails - next_emails:
                email_steps.append(release_emails(uid, removed))
            if added := next_emails - previous_emails:
                email_steps.append(claim_emails(uid, added, transfer_from=email_transfer_from))
        return [
            *guards,
            write,
            *email_steps,
            self.audit(resource, uid, "create" if creating else "update", version, data),
            *projections,
        ], uid

    def consumer_steps(self, resource, old, new, skip_consumer=None):
        steps = []
        for key, claim in new.get("consumers", {}).items():
            if key == skip_consumer:
                continue
            consumer = self.consumers.get(key)
            if consumer is None:
                raise BaseError(
                    503, "consumer_unavailable", f"The {key} identity consumer is not configured"
                )
            steps.extend(consumer(resource, old, new, self.actor_uid, claim))
        return steps

    def plan_person_email_edit(self, row, expected_version, fields, action):
        """Plan an email edit together with its audit and linked profiles."""
        table = self.table("parties")
        uid = UUID(row["uid"])
        version = expected_version + 1
        values = {
            **fields,
            "version": version,
            "updated_at": datetime.now(timezone.utc),
            "updated_by_uid": self.actor_uid,
        }
        return [
            GuardedStatement(
                update(table)
                .where(table.c.uid == uid, table.c.version == expected_version)
                .values(**values),
                expect_rows=1,
                label="person_email_version",
            ),
            self.audit("parties", uid, action, version, fields),
            *self.consumer_steps("parties", row, {**row, **values}),
        ]

    def reassign_archived_email(self, source_uid, command):
        self.require("base.configure")
        source_uid = UUID(str(source_uid))
        if source_uid == command.target_uid:
            raise BaseError(422, "invalid_person", "Choose a different person")
        source = self._get("parties", source_uid)
        target = self._get("parties", command.target_uid)
        if source["kind"] != "person" or target["kind"] != "person":
            raise BaseError(422, "invalid_person", "Choose two Directory People")
        if not source["archived_at"] or target["archived_at"]:
            raise BaseError(409, "archive_state", "Choose an archived source and an active recipient")
        if (
            command.expected_version != source["version"]
            or command.expected_target_version != target["version"]
        ):
            raise BaseError(409, "stale_version", "A person changed. Reload both records.")
        key = email_key(command.email)
        address = next((email for email in source["emails"] if email_key(email) == key), None)
        if address is None:
            raise BaseError(404, "not_found", "The archived person has no matching email address")
        if len(target["emails"]) >= 20:
            raise BaseError(422, "too_many_emails", "The recipient already has 20 email addresses")
        identity = target["identity"]
        label = source["identity"].get("email_labels", {}).get(address)
        if label:
            identity = {
                **identity,
                "email_labels": {**identity.get("email_labels", {}), address: label},
            }
        source_steps = self.plan_person_email_edit(
            source, command.expected_version, without_emails(source, {key}), "email-reassign"
        )
        target_steps = self.plan_person_email_edit(
            target,
            command.expected_target_version,
            {"emails": [*target["emails"], address], "identity": identity},
            "email-reassign",
        )
        transfer = GuardedStatement(
            update(CLAIMS)
            .where(CLAIMS.c.email_key == key, CLAIMS.c.party_uid == source_uid)
            .values(party_uid=command.target_uid),
            expect_rows=1,
            label=EMAIL_CONFLICT,
        )
        return self.record_result(
            "parties", command.target_uid, [*source_steps, *target_steps, transfer]
        )

    def merged_party(self, uid):
        return bool(self.store.read(select(MERGES.c.source_uid).where(MERGES.c.source_uid == uid)))

    def plan_retired_claim(self, uid, old, expected_version, consumer, claims):
        if old["version"] != expected_version:
            raise BaseError(409, "stale_version", "The record changed; reload before saving")
        party = self.table("parties")
        predicate = (party.c.uid == uid, party.c.version == expected_version)
        updated = {**old["consumers"], consumer: claims[consumer]}
        if updated == old["consumers"]:
            return [
                GuardedStatement(
                    select(party.c.uid).where(*predicate).with_for_update(),
                    expect_rows=1,
                    label="retired_identity_version",
                )
            ], uid
        canonical = canonical_party_uid(uid)
        survivor = party.c.uid == canonical
        if claims[consumer].get("active", True):
            survivor = and_(survivor, party.c.archived_at.is_(None))
        return [
            # Serialize claim changes with a survivor archive or a subsequent merge.
            GuardedStatement(
                update(party).where(survivor).values(version=party.c.version + 1),
                expect_rows=1,
                label="surviving_identity_version",
            ),
            GuardedStatement(
                update(party)
                .where(*predicate)
                .values(
                    consumers=updated,
                    version=expected_version + 1,
                    updated_at=datetime.now(timezone.utc),
                    updated_by_uid=self.actor_uid,
                ),
                expect_rows=1,
                label="retired_identity_version",
            ),
            self.audit("parties", uid, "update", expected_version + 1, ["consumers"]),
        ], uid

    def active_merged_claim(self, uid):
        party = self.table("parties")
        query = (
            select(party.c.uid, party.c.consumers)
            .join(MERGES, MERGES.c.source_uid == party.c.uid)
            .where(MERGES.c.canonical_uid == uid)
            .order_by(party.c.uid)
            .limit(100)
        )
        after = None
        while True:
            rows = self.store.read(query if after is None else query.where(party.c.uid > after))
            if any(
                claim.get("active", True) for row in rows for claim in row["consumers"].values()
            ):
                return True
            if len(rows) < 100:
                return False
            after = UUID(rows[-1]["uid"])

    def merge_party(self, source_uid, command):
        self.require("base.read")
        self.require("base.write")
        target_uid = command.target_uid
        if source_uid == target_uid:
            raise BaseError(422, "same_party", "Choose a different business entity to keep")
        table = self.table("parties")
        source = self._get("parties", source_uid)
        target = self._get("parties", target_uid)
        versions = {
            source_uid: command.expected_version,
            target_uid: command.expected_target_version,
        }
        for uid, record in ((source_uid, source), (target_uid, target)):
            if record["kind"] != BUSINESS_ENTITY_KIND:
                raise BaseError(422, "invalid_party_kind", "Only business entities can be merged")
            if record["archived_at"]:
                raise BaseError(409, "inactive_party", "Choose two active business entities")
            if record["version"] != versions[uid]:
                raise BaseError(
                    409, "stale_version", "A business entity changed; reload and review"
                )

        steps = []
        for uid in sorted(versions):
            steps.append(
                GuardedStatement(
                    select(table.c.uid)
                    .where(
                        table.c.uid == uid,
                        table.c.version == versions[uid],
                        table.c.archived_at.is_(None),
                    )
                    .with_for_update(),
                    expect_rows=1,
                    label="merge_party_version",
                )
            )

        now = datetime.now(timezone.utc)
        company = self.table("operating-companies")
        company_count = (
            select(func.count())
            .select_from(company)
            .where(
                or_(
                    matches_party(company.c.party_uid, source_uid),
                    matches_party(company.c.party_uid, target_uid),
                )
            )
            .scalar_subquery()
        )
        row = self.record_result(
            "parties",
            target_uid,
            [
                *steps,
                GuardedStatement(
                    select(table.c.uid).where(table.c.uid == source_uid, company_count <= 1),
                    expect_rows=1,
                    label="merge_operating_company_conflict",
                ),
                update(table)
                .where(table.c.uid == source_uid)
                .values(
                    archived_at=now,
                    updated_at=now,
                    updated_by_uid=self.actor_uid,
                    version=versions[source_uid] + 1,
                ),
                update(table)
                .where(table.c.uid == target_uid)
                .values(
                    updated_at=now,
                    updated_by_uid=self.actor_uid,
                    version=versions[target_uid] + 1,
                ),
                update(MERGES)
                .where(MERGES.c.canonical_uid == source_uid)
                .values(canonical_uid=target_uid),
                insert(MERGES).values(
                    source_uid=source_uid,
                    target_uid=target_uid,
                    canonical_uid=target_uid,
                    previous_name=source["name"],
                ),
                self.audit(
                    "parties",
                    source_uid,
                    "merge",
                    versions[source_uid] + 1,
                    ["archived_at", "canonical_uid"],
                ),
                self.audit(
                    "parties", target_uid, "merge", versions[target_uid] + 1, ["alternate_names"]
                ),
            ],
        )
        return reference_record(row, model=RESOURCES["parties"])

    def archive(self, resource, uid, expected_version, *, restore=False):
        self.require(self.permission(resource))
        if resource in {"settings", "preferences"}:
            raise BaseError(
                422, "unsupported", "Defaults and personal preferences cannot be archived"
            )
        table, uid = self.table(resource), UUID(str(uid))
        record = self._get(resource, uid)
        if resource == "parties" and self.merged_party(uid):
            raise BaseError(
                409, "merged_party", "This business entity was merged into another record"
            )
        if (
            resource == "parties"
            and not restore
            and (
                any(claim.get("active", True) for claim in record["consumers"].values())
                or self.active_merged_claim(uid)
            )
        ):
            raise BaseError(
                409, "active_consumer", "Archive the module profiles using this record first"
            )
        if bool(record["archived_at"]) != restore:
            raise BaseError(409, "archive_state", "The record is already in the requested state")
        now = datetime.now(timezone.utc)
        changes = dict(
            archived_at=None if restore else now,
            version=expected_version + 1,
            updated_at=now,
            updated_by_uid=self.actor_uid,
        )
        if resource == "affiliations":
            changes["consumers"] = {
                key: {**claim, "active": restore}
                for key, claim in record.get("consumers", {}).items()
            }
        steps = [
            GuardedStatement(
                update(table)
                .where(table.c.uid == uid, table.c.version == expected_version)
                .values(**changes),
                expect_rows=1,
                label="archive_version",
            )
        ]
        if restore:
            data = (
                INPUTS[resource]
                .model_validate({k: record[k] for k in INPUTS[resource].model_fields})
                .model_dump(mode="python")
            )
            steps.extend(self.reference_guards(resource, data, uid))
            if resource == "parties" and record["kind"] == "person" and record["emails"]:
                keys = email_keys(record["emails"])
                steps.append(
                    GuardedStatement(
                        select(CLAIMS.c.email_key).where(
                            CLAIMS.c.party_uid == uid, CLAIMS.c.email_key.in_(sorted(keys))
                        ),
                        expect_rows=len(keys),
                        label=EMAIL_CONFLICT,
                    )
                )
        else:
            for model in RESOURCES.values():
                dependent = model.__table__
                for column in dependent.columns:
                    for fk in column.foreign_keys:
                        if fk.column.table is table:
                            steps.append(
                                GuardedStatement(
                                    select(dependent.c.uid)
                                    .where(
                                        matches_party(column, uid)
                                        if resource == "parties"
                                        else column == uid,
                                        dependent.c.archived_at.is_(None),
                                    )
                                    .limit(1),
                                    expect_rows=0,
                                    label="active_dependents",
                                )
                            )
        if resource == "affiliations":
            steps.extend(self.consumer_steps(resource, record, {**record, **changes}))
        steps.append(
            self.audit(
                resource,
                uid,
                "restore" if restore else "archive",
                expected_version + 1,
                ["archived_at"],
            )
        )
        return self.record_result(resource, uid, steps)

    def allocation_retry(self, sequence_uid, request_uid):
        allocations = Allocation.__table__
        existing = self.store.read(select(allocations).where(allocations.c.uid == request_uid))
        if existing:
            if existing[0]["sequence_uid"] != str(sequence_uid) or existing[0]["actor_uid"] != str(
                self.actor_uid
            ):
                raise BaseError(
                    409,
                    "request_reused",
                    "This allocation request belongs to another sequence or actor",
                )
            return existing[0]
        return None

    def allocate(self, sequence_uid, request_uid, expected_version):
        self.require("base.write")
        sequence_uid, request_uid = UUID(str(sequence_uid)), UUID(str(request_uid))
        allocations = Allocation.__table__
        previous = self.allocation_retry(sequence_uid, request_uid)
        if previous:
            return previous
        sequence = self.get("number-sequences", sequence_uid)
        if sequence["archived_at"] or sequence["version"] != expected_version:
            previous = self.allocation_retry(sequence_uid, request_uid)
            if previous:
                return previous
            raise BaseError(409, "stale_version", "The sequence changed; reload before allocating")
        counter = int(sequence["next_number"])
        table = self.table("number-sequences")
        values = {
            "uid": request_uid,
            "sequence_uid": sequence_uid,
            "number": counter,
            "value": f"{sequence['prefix']}{counter:0{sequence['padding']}d}",
            "actor_uid": self.actor_uid,
            "created_at": datetime.now(timezone.utc),
        }
        try:
            return self.transact(
                [
                    GuardedStatement(
                        update(table)
                        .where(
                            table.c.uid == sequence_uid,
                            table.c.version == expected_version,
                            table.c.archived_at.is_(None),
                        )
                        .values(
                            next_number=counter + 1,
                            version=expected_version + 1,
                            updated_at=values["created_at"],
                            updated_by_uid=self.actor_uid,
                        ),
                        expect_rows=1,
                        label="sequence_version",
                    ),
                    insert(allocations).values(**values),
                    self.audit(
                        "number-sequences",
                        sequence_uid,
                        "allocate",
                        expected_version + 1,
                        ["next_number"],
                    ),
                    select(allocations).where(allocations.c.uid == request_uid),
                ]
            )[0]
        except BaseError as error:
            if error.status == 409:
                previous = self.allocation_retry(sequence_uid, request_uid)
                if previous:
                    return previous
            raise

    def round_amount(self, uid, amount):
        currency = self.get("currencies", uid)
        if currency["archived_at"]:
            raise BaseError(409, "archived", "Currency is archived")
        with localcontext() as ctx:
            ctx.prec = 40
            value = Decimal(amount).quantize(
                Decimal(1).scaleb(-currency["minor_units"]),
                rounding=ROUND_HALF_EVEN if currency["rounding"] == "half_even" else ROUND_HALF_UP,
            )
        return {
            "currency_uid": currency["uid"],
            "code": currency["code"],
            "currency_version": currency["version"],
            "amount": format(value, "f"),
        }
