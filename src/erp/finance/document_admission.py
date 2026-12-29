"""Finance v2 delivery streams. Only authorized projections open a private payload."""

from sqlalchemy import String, cast, func, select

from src.erp.base.metatables import OperatingCompany

from .decisions import Journal, fingerprint, policy_key, require, uid
from .deliveries import KIND as LEGACY
from .deliveries import OPEN, Deliveries
from .document_contracts import (
    ConnectorReceiptV2,
    DeliveryPageV2,
    DocumentEvidence,
    DocumentSummary,
    ReceiptV2,
)
from .document_matching import KIND, RETRY, compare, new_draft, serialize_company
from .document_media import MEDIA, store_private, verified_original
from .employee_expense_import import active_reference
from .errors import FinanceError
from .evidence_history import latest
from .invoice_files import storage_unavailable
from .metatables import FinanceDecision as Event


def hidden():
    return FinanceError(404, "receipt_unavailable", "This receipt is unavailable")


class Documents(Deliveries):
    def authorize(self, *, write=False):
        self.finance.require("finance.read")
        self.base.require("base.read")
        if write:
            self.finance.require("finance.write")
        require(self.store.data_source_uid == self.base.store.data_source_uid, "source_mismatch")

    def current(self, receipt):
        for kind in (KIND, LEGACY):
            stream = Journal(self.finance, self.scope, kind, receipt)
            if stream.rows:
                return stream.rows[0]
        raise hidden()

    def company(self, data):
        company = self.finance.dependencies.get(
            "operating-companies", data["operating_company_uid"]
        )
        if data.get("target_uid"):
            target = self.target(data["target_kind"], data["target_uid"])
            if target["operating_company_uid"] != company["uid"]:
                raise hidden()
        return company

    def evidence(self, data):
        return DocumentEvidence.model_validate_json(self.files.read_bytes(data["evidence_ref"])[1])

    def project(self, row, *, connector=False, evidence=None):
        data = row["decision"]
        company = self.company(data)
        legacy = row["kind"] == LEGACY
        if legacy:
            data = self.legacy_data(data)
            fields = {}
            channel, name = (
                ("email", "Gmail")
                if data["source"] == "inbox"
                else ("cloud_storage", "Google Drive")
            )
            reference = data.get("reference")
            kind = None
        else:
            evidence = evidence or self.evidence(data)
            fields = evidence.values_by_name()
            channel, name = data["source_channel"], data["source_display_name"]
            reference = fields.get("document_number")
            kind = evidence.classification

        downloadable = False
        if data["original_confirmed"]:
            descriptor = data.get("descriptor")
            if not descriptor or descriptor["sha256"] != data["original_sha256"]:
                raise storage_unavailable()
            if connector or "finance.write" in self.finance.capabilities:
                self.files.read_bytes(descriptor)
                downloadable = not connector and data.get("segment") == 1

        actions, candidates = [], []
        differences = data.get("differences", [])
        if legacy and downloadable and data["status"] in OPEN:
            actions = ["defer"]
            if "link" in data["actions"]:
                for candidate in data.get("candidates", []):
                    target = self.target(candidate["target_kind"], candidate["target_uid"])
                    if (
                        target["operating_company_uid"] == company["uid"]
                        and target["version"] == candidate["version"]
                        and target["state"] != "void"
                    ):
                        original = self.descriptor(candidate["target_kind"], target)
                        if original:
                            self.files.read_bytes(original)
                        elif target["state"] != "draft" or target.get("invoice_file"):
                            continue
                        candidates.append(candidate)
            if candidates:
                actions.append("link")
        elif downloadable and data["status"] in OPEN:
            plan = compare(
                self, uid(row["subject_uid"]), company, data["original_sha256"], evidence
            )
            differences = sorted(plan.differences)
            actions.append("defer")
            candidates = plan.candidates
            if candidates:
                actions.append("link")
            if plan.can_separate:
                actions.append("separate")

        dto = ConnectorReceiptV2 if connector else ReceiptV2
        return dto(
            receipt_uid=row["subject_uid"],
            version=row["version"],
            occurred_at=row["occurred_at"],
            operating_company_uid=company["uid"],
            operating_company_display_name=company["display_name"],
            source_channel=channel,
            source_display_name=name,
            segment=data.get("segment", 1),
            document_kind=kind,
            reference=reference,
            status=data["status"],
            summary=DocumentSummary(
                supplier_display_name=fields.get("supplier_name"),
                issue_date=fields.get("issue_date"),
                currency=fields.get("currency"),
                gross_total=fields.get("total"),
            ),
            original_confirmed=data["original_confirmed"],
            can_download_original=downloadable,
            target_kind=data.get("target_kind"),
            target_uid=data.get("target_uid"),
            target_version=data.get("target_version"),
            differences=differences,
            actions=actions,
            candidates=candidates,
            **({"original_sha256": data["original_sha256"]} if connector else {}),
        )

    def detail(self, receipt):
        self.authorize()
        return self.project(self.current(receipt))

    def download(self, receipt, version):
        self.authorize(write=True)
        row = self.current(receipt)
        if row["decision"].get("segment") != 1 or not row["decision"]["original_confirmed"]:
            raise hidden()
        require(row["version"] == version, "stale_version")
        self.company(row["decision"])
        descriptor = row["decision"]["descriptor"]
        require(descriptor["sha256"] == row["decision"]["original_sha256"], "original_mismatch")
        _, content = self.files.read_bytes(descriptor)
        return {**descriptor, "filename": "document." + MEDIA[descriptor["media_type"]]}, content

    def history(
        self, *, review=False, target_kind=None, target_uid=None, company=None, page_index=0
    ):
        self.authorize()
        doc = Event.decision
        if review and not (target_kind or target_uid):
            filters = [doc["status"].as_string().in_(OPEN)]
        elif not review and target_kind and target_uid:
            target = self.target(target_kind, target_uid)
            if company and str(company) != target["operating_company_uid"]:
                raise hidden()
            filters = [
                doc["target_kind"].as_string() == target_kind,
                doc["target_uid"].as_string() == str(target_uid),
            ]
        else:
            raise FinanceError(422, "invalid_query", "Select one target or the review queue")
        if company:
            self.finance.dependencies.get("operating-companies", company)
            filters.append(doc["operating_company_uid"].as_string() == str(company))
        # Do not let an archived company displace a visible receipt on a page.
        filters.append(
            select(OperatingCompany.uid)
            .where(
                OperatingCompany.archived_at.is_(None),
                func.replace(cast(OperatingCompany.uid, String), "-", "")
                == func.replace(doc["operating_company_uid"].as_string(), "-", ""),
            )
            .exists()
        )
        rows = latest(self.store, self.scope, (KIND, LEGACY), *filters, page_index=page_index)
        return DeliveryPageV2(
            items=[self.project(row) for row in rows[:25]],
            page_index=page_index,
            has_next=len(rows) > 25,
        )

    def request(self, request_uid):
        rows = self.store.read(select(Event.__table__).where(Event.uid == uid(request_uid)))
        return rows[0] if rows else None

    def operation(self, request_uid, *, binding=None, installation=None):
        self.authorize(write=bool(binding))
        row = self.request(request_uid)
        if (
            not row
            or row["kind"] not in (KIND, RETRY, LEGACY)
            or (
                uid(row["environment_uid"]) != self.scope
                or uid(row["actor_uid"]) != self.finance.actor_uid
            )
        ):
            raise hidden()
        data = row["decision"]
        if binding:
            if data.get("operation") != "admit":
                raise hidden()
            migrated_binding = data.get("legacy_binding")
            row = self.current(row["subject_uid"])
            data = row["decision"]
            if (
                data.get("binding", migrated_binding),
                data["installation_uid"],
                data["owner_uid"],
            ) != (
                binding,
                str(installation),
                str(self.finance.actor_uid),
            ):
                raise hidden()
        elif data.get("operation") != "decision":
            raise hidden()
        return self.project(row, connector=bool(binding))

    def admit(self, command, *, binding, label, legacy_source=None):
        self.authorize(write=True)
        if self.finance.actor_uid != command.actor_uid:
            raise FinanceError(403, "actor_mismatch", "Verify the submitting person")
        company = self.finance.dependencies.get(
            "operating-companies", command.default_operating_company_uid
        )
        receipt = policy_key(
            self.scope,
            KIND,
            binding,
            command.installation_uid,
            command.actor_uid,
            command.event_uid,
            command.segment,
        )
        digest = fingerprint(["admit", receipt, command.model_dump(mode="json")])
        identity = fingerprint(
            command.model_dump(
                mode="json", exclude={"request_uid", "execute", "binding_generation", "original"}
            )
        )
        original = verified_original(command)
        self.guards()
        for attempt in range(3):
            try:
                return self.admit_once(
                    command,
                    original,
                    receipt,
                    digest,
                    identity,
                    company,
                    binding,
                    label,
                    legacy_source,
                )
            except FinanceError as exc:
                if attempt == 2 or exc.code not in {
                    "constraint_conflict",
                    "conflict",
                    "document_claim_changed",
                }:
                    raise

    def admit_once(
        self, command, original, receipt, digest, identity, company, binding, label, legacy_source
    ):
        def recover():
            return self.operation(
                command.request_uid, binding=binding, installation=command.installation_uid
            )

        stream = Journal(self.finance, self.scope, KIND, receipt)
        if prior := self.request(command.request_uid):
            require(prior["request_digest"] == digest, "request_conflict")
            return recover()
        if not stream.version and legacy_source:
            legacy_uid = policy_key(
                self.scope,
                LEGACY,
                command.actor_uid,
                command.installation_uid,
                legacy_source,
                command.event_uid,
            )
            previous = Journal(self.finance, self.scope, LEGACY, legacy_uid)
            if previous.version:
                return self.adopt_legacy(
                    previous, command, binding, company, original, identity, digest
                )
        if previous := stream.current:
            require(previous["identity"] == identity, "delivery_conflict")
            if previous["status"] != "pending_original" or not original:
                if command.execute:
                    retry = Journal(self.finance, self.scope, RETRY, receipt)
                    self.finance.transact(
                        [
                            *self.guards(),
                            stream.guard(),
                            retry.guard(),
                            retry.append(
                                command.request_uid,
                                digest,
                                {"operation": "admit", "version": stream.version},
                            ),
                        ]
                    )
                    return recover()
                return self.project(stream.rows[0], connector=True).model_copy(
                    update={
                        "status": "ready" if original else "pending_original",
                        "original_confirmed": False,
                        "occurred_at": None,
                        "target_kind": None,
                        "target_uid": None,
                        "target_version": None,
                    }
                )

        data = dict(
            operation="admit",
            identity=identity,
            binding=binding,
            installation_uid=str(command.installation_uid),
            owner_uid=str(command.actor_uid),
            source_channel=command.source_channel,
            source_display_name=label,
            operating_company_uid=company["uid"],
            segment=command.segment,
            original_sha256=command.original_sha256,
            original_confirmed=False,
            status="pending_original",
        )
        steps = [*self.guards(), stream.guard()]
        if not original:
            steps.append(active_reference(OperatingCompany, company, "document_company"))
        if original:
            steps.extend(serialize_company(self, uid(company["uid"]), command.request_uid, digest))
            plan = compare(self, receipt, company, command.original_sha256, command.evidence)
            data.update(differences=sorted(plan.differences), status="ready")
            steps.extend(plan.guards)
        if not command.execute:
            return self.project(
                dict(
                    kind=KIND,
                    subject_uid=receipt,
                    version=stream.version,
                    occurred_at=None,
                    decision=data,
                ),
                connector=True,
                evidence=command.evidence,
            )

        data["evidence_ref"] = store_private(
            self.files, receipt, command.evidence.model_dump_json().encode()
        )
        if original:
            if plan.target:
                descriptor = self.descriptor("invoice", plan.target)
                data.update(
                    status="existing",
                    target_kind="invoice",
                    target_uid=plan.target["uid"],
                    target_version=plan.target["version"],
                )
            else:
                descriptor = self.files.stage(receipt, original)
            if self.files.read_bytes(descriptor)[1] != original.content:
                raise storage_unavailable()
            data.update(original_confirmed=True, descriptor=descriptor)
            if plan.differences:
                data["status"] = "review"
            elif not plan.target:
                new_draft(self, receipt, data, command.evidence, plan, steps)
                data["status"] = "created"
        steps.append(stream.append(command.request_uid, digest, data))
        self.finance.transact(steps)
        return recover()

    def adopt_legacy(self, stream, command, binding, company, original, identity, digest):
        """One source event keeps its existing receipt when a binding moves to v2."""
        prior = stream.current
        require(
            original
            and prior.get("segment") == command.segment
            and prior["operating_company_uid"] == company["uid"]
            and prior.get("original_confirmed")
            and prior["original_sha256"] == original.digest
            and prior.get("target_kind") == "invoice",
            "legacy_delivery_conflict",
        )
        plan = compare(self, stream.subject, company, original.digest, command.evidence)
        require(
            plan.target and plan.target["uid"] == prior.get("target_uid"),
            "legacy_delivery_conflict",
        )
        retry = Journal(self.finance, self.scope, RETRY, stream.subject)
        if retry.version:
            require(
                retry.current["identity"] == identity
                and retry.current["legacy_binding"] == binding,
                "delivery_conflict",
            )
        if not command.execute:
            return self.project(stream.rows[0], connector=True).model_copy(
                update={
                    "status": "ready",
                    "original_confirmed": False,
                    "occurred_at": None,
                    "target_kind": None,
                    "target_uid": None,
                    "target_version": None,
                }
            )
        self.finance.transact(
            [
                *self.guards(),
                *plan.guards,
                stream.guard(),
                retry.guard(),
                retry.append(
                    command.request_uid,
                    digest,
                    dict(
                        operation="admit",
                        legacy_binding=binding,
                        identity=identity,
                        version=stream.version,
                    ),
                ),
            ]
        )
        return self.operation(
            command.request_uid, binding=binding, installation=command.installation_uid
        )

    def decide(self, receipt, command):
        self.authorize(write=True)
        stream = Journal(self.finance, self.scope, KIND, receipt)
        if not stream.rows:
            stream = Journal(self.finance, self.scope, LEGACY, receipt)
            if not stream.rows:
                raise hidden()
        digest = fingerprint(["decision", receipt, command.model_dump(mode="json")])
        if stream.replay(command.request_uid, digest):
            return self.operation(command.request_uid)
        data = stream.current.copy()
        require(
            stream.version == command.expected_version and data["status"] in OPEN, "stale_version"
        )
        company = self.company(data)
        self.download(receipt, command.expected_version)
        if stream.kind == LEGACY:
            projection = self.project(stream.rows[0])
            require(command.action in projection.actions, "decision_unavailable")
            if command.action == "link":
                require(
                    any(
                        c.target_uid == command.target_uid
                        and c.target_kind == command.target_kind
                        and c.version == command.expected_target_version
                        for c in projection.candidates
                    ),
                    "stale_version",
                )
            Deliveries(self.finance, self.scope).decide(receipt, command, via_v2=True)
            return self.operation(command.request_uid)
        steps = [
            stream.guard(),
            *serialize_company(self, uid(company["uid"]), command.request_uid, digest),
        ]
        evidence = self.evidence(data)
        plan = compare(self, receipt, company, data["original_sha256"], evidence)
        steps.extend(plan.guards)
        if command.action == "defer":
            data.update(status="deferred")
        elif command.action == "link":
            require(
                any(
                    c["target_kind"] == command.target_kind
                    and c["target_uid"] == str(command.target_uid)
                    and c["version"] == command.expected_target_version
                    for c in plan.candidates
                ),
                "stale_version",
            )
            target = self.target(command.target_kind, command.target_uid)
            require(
                target["version"] == command.expected_target_version
                and target["operating_company_uid"] == company["uid"],
                "stale_version",
            )
            version = target["version"]
            if not target["invoice_file"]:
                require(target["state"] == "draft", "decision_unavailable")
                steps.extend(self.files.link_steps(target, data["descriptor"]))
                version += 1
            data.update(
                status="linked",
                target_kind=command.target_kind,
                target_uid=target["uid"],
                target_version=version,
            )
        else:
            require(plan.can_separate, "decision_unavailable")
            new_draft(self, receipt, data, evidence, plan, steps)
            data.update(status="separate")
        data.update(
            operation="decision",
            reason_ref=store_private(self.files, command.request_uid, command.reason.encode()),
        )
        steps.append(stream.append(command.request_uid, digest, data))
        try:
            self.finance.transact(steps)
        except FinanceError as exc:
            if exc.status != 409 or not stream.replay(command.request_uid, digest):
                raise
        return self.operation(command.request_uid)
