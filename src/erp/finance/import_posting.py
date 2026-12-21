"""Versioned opt-in posting, independent of payment and invoice intake."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from erp_mail_contracts import FINANCE_MAIL
from pydantic import Field, model_validator
from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Currency
from src.erp.base.supplier_resolutions import active, record_key, resolution
from src.erp.user_preferences.admission import require_integration
from src.erp.user_preferences.errors import UserPreferencesError

from .decisions import Journal, fingerprint, policy_key, require, uid
from .errors import FinanceError
from .invoice_files import InvoiceFiles
from .mail_receipts import capture
from .metatables import EmployeeExpense, Invoice
from .schemas import DecimalText, Input, Version
from .service import exact, now

Source = Literal["google-workspace.finance.mail-import"]


class Approval(Input):
    request_uid: UUID
    expected_version: int = Field(strict=True, ge=0)
    enabled: bool = Field(strict=True)
    reason: str = Field(min_length=1, max_length=255)


class PostingRule(Approval):
    operating_company_uid: UUID
    source: Source = FINANCE_MAIL
    actor_uid: UUID | None = None
    supplier_uid: UUID | None = None
    currency_uid: UUID | None = None
    period_start: date | None = None
    period_end: date | None = None
    maximum: DecimalText | None = None
    tax_rates: list[DecimalText] | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def valid(self):
        if self.enabled and (
            not all(
                (
                    self.actor_uid,
                    self.supplier_uid,
                    self.currency_uid,
                    self.period_start,
                    self.period_end,
                    self.maximum,
                    self.tax_rates,
                )
            )
            or self.period_end < self.period_start
            or Decimal(self.maximum) <= 0
            or any(Decimal(rate) > 100 for rate in self.tax_rates)
        ):
            raise ValueError("Confirm actor, supplier, currency, dates, positive maximum and taxes")
        return self


class Recheck(Input):
    request_uid: UUID
    expected_version: Version
    expected_policy_version: int = Field(strict=True, ge=0)
    execute: bool = Field(default=False, strict=True)


def policy(finance, scope, company):
    return Journal(finance, scope, "posting_policy", policy_key(scope, company, FINANCE_MAIL))


def enrollment(finance, scope):
    try:
        binding = require_integration(scope, FINANCE_MAIL, local=finance.store.local_only)[
            "connector_binding"
        ]
        return {
            "installation_uid": str(binding.installation_uid),
            "binding_generation": binding.generation,
        }
    except UserPreferencesError as exc:
        if exc.status not in (403, 404, 409):
            raise
        return None


def policy_view(finance, scope, company_uid, command=None):
    finance.require("finance.read")
    company = finance.dependencies.get("operating-companies", company_uid)
    ledger = policy(finance, scope, company_uid)
    enrolled = enrollment(finance, scope)
    if command:
        finance.require("finance.configure")
        finance.require("finance.post")
        if ledger.replay(command.request_uid, fingerprint(command.model_dump(mode="json"))) is None:
            data = command.model_dump(mode="json", exclude={"expected_version", "request_uid"})
            guards = []
            if command.enabled:
                require(enrolled, "source_inactive")
                require(
                    str(command.currency_uid) == str(company["currency_uid"]), "currency_mismatch"
                )
                require(command.actor_uid == uid(finance.actor_uid), "authority_required")
                supplier = finance.dependencies.get("parties", command.supplier_uid)
                require(
                    supplier["kind"] == "organization"
                    and supplier["uid"] == str(command.supplier_uid),
                    "supplier_conflict",
                )
                currency = finance.dependencies.get("currencies", command.currency_uid)
                finance.quantize(command.maximum, currency, strict=True)
                from src.erp.base.metatables import OperatingCompany, Party

                guards = [
                    active(OperatingCompany, company),
                    active(Party, supplier),
                    active(Currency, currency),
                ]
                data.update(
                    **enrolled,
                    supplier_display_name=supplier["display_name"],
                    currency_code=currency["code"],
                )
            ledger.save(command, data, guards)
            ledger = policy(finance, scope, company_uid)
    data = ledger.current
    reason = (
        "manual"
        if not ledger.version
        else "revoked"
        if not data.get("enabled")
        else (
            "source_inactive"
            if not enrolled or any(data.get(k) != v for k, v in enrolled.items())
            else "closed_period"
            if not data["period_start"] <= now().date().isoformat() <= data["period_end"]
            else "enabled"
        )
    )
    return {
        **data,
        "operating_company_uid": str(company_uid),
        "source": FINANCE_MAIL,
        "operating_company_display_name": company["display_name"],
        "enabled": bool(data.get("enabled")),
        "version": ledger.version,
        "history": ledger.history(),
        "reason": reason,
        "change_reason": data.get("reason"),
        "current_actor_uid": str(finance.actor_uid),
        "can_configure": {"finance.configure", "finance.post"} <= finance.capabilities,
        "source_active": bool(enrolled),
        "currency_uid": company["currency_uid"],
        "currency_code": finance.dependencies.get("currencies", company["currency_uid"])["code"],
    }


def reason_for(finance, scope, row, proof, rule, identity, guards):
    policy_data = rule.current
    if row["state"] != "draft":
        return row["state"]
    if not rule.version:
        return "manual"
    if not policy_data.get("enabled"):
        return "revoked"
    if "finance.post" not in finance.capabilities or policy_data["actor_uid"] != str(
        finance.actor_uid
    ):
        return "authority_required"
    if row.get("source_purchase_order_uid") or row.get("source_order_uid"):
        return "purchasing_review"
    if row.get("version") != 2:
        return "draft_changed"
    if not proof:
        return "source_proof_required"
    if proof["origin"] == "human_correction":
        return "human_correction"
    if not proof["complete"]:
        return "incomplete_evidence"
    enrolled = enrollment(finance, scope)
    if not enrolled or any(
        proof.get(k) != v or policy_data.get(k) != v for k, v in enrolled.items()
    ):
        return "source_inactive"
    if (
        proof["actor_uid"] != policy_data["actor_uid"]
        or proof["actor_uid"] != str(row["created_by_uid"])
        or proof["event_uid"] != str(row["uid"])
    ):
        return "source_conflict"
    if identity and identity["decision"] == "conflict":
        return "supplier_conflict"
    if not identity or identity["decision"] != "verified":
        return "supplier_unverified"
    if identity["canonical_party_uid"] != str(row["party_uid"]):
        return "supplier_conflict"
    if policy_data["supplier_uid"] != str(row["party_uid"]) or policy_data["currency_uid"] != str(
        row["currency_uid"]
    ):
        return "outside_policy"
    if (
        not policy_data["period_start"]
        <= str(row["document_date"])[:10]
        <= now().date().isoformat()
        <= policy_data["period_end"]
    ):
        return "closed_period"
    if (
        not 0
        < Decimal(row["total"])
        == Decimal(proof["printed_total"])
        <= Decimal(policy_data["maximum"])
    ):
        return "amount_limit"
    rates = {Decimal(v) for v in policy_data["tax_rates"]}
    if not row["lines"] or any(
        line["tax_rate"] is None or Decimal(line["tax_rate"]) not in rates for line in row["lines"]
    ):
        return "tax_review"
    if not row.get("invoice_file") or row["invoice_file"]["sha256"] != proof["original_sha256"]:
        return "original_changed"
    if not row["snapshot"].get("supplier_reference"):
        return "reference_required"
    currency = finance.dependencies.get("currencies", row["currency_uid"])
    guards.append(active(Currency, currency))
    checks = [
        select(EmployeeExpense.uid).where(
            EmployeeExpense.operating_company_uid == uid(row["operating_company_uid"]),
            EmployeeExpense.original_document["sha256"].as_string() == proof["original_sha256"],
        ),
        select(Invoice.uid).where(
            Invoice.operating_company_uid == uid(row["operating_company_uid"]),
            Invoice.kind == "vendor",
            Invoice.state != "void",
            Invoice.uid != uid(row["uid"]),
            (Invoice.invoice_file["sha256"].as_string() == proof["original_sha256"])
            | (
                (Invoice.party_uid == uid(row["party_uid"]))
                & (
                    Invoice.snapshot["supplier_reference"].as_string()
                    == row["snapshot"]["supplier_reference"]
                )
            ),
        ),
    ]
    for check in checks:
        if finance.store.read(check.limit(1)):
            return "duplicate"
        guards.append(
            GuardedStatement(check.with_for_update(), expect_rows=0, label="posting_duplicate")
        )
    return "approved"


def plan_import(owner, command, values, original, descriptor, validated, *, known_supplier):
    finance = owner.finance
    scope = owner.scope
    proof = capture(command, original, owner.review_origin)
    rule = policy(finance, scope, values["operating_company_uid"])
    guards = [rule.guard()]
    row = {
        **values,
        "uid": str(command.event_uid),
        "lines": [item.model_dump() for item in validated.lines],
        "invoice_file": descriptor,
        "version": 2,
    }
    identity = None
    if known_supplier and rule.current.get("enabled"):
        identity = resolution(
            finance.dependencies.base,
            scope,
            record_key(values["operating_company_uid"], "finance.mail-import", values["party_uid"]),
            history=False,
            guards=guards,
        )
    reason = reason_for(finance, scope, row, proof, rule, identity, guards)
    from .continuation import admission

    intake = admission(finance, scope, row, proof, rule, identity, reason)
    values["snapshot"]["import_admission"] = intake
    values["snapshot"]["mail_proof"] = proof
    values["snapshot"]["import_posting"] = {"reason": reason, "policy_version": rule.version}
    if reason != "approved":
        return guards if intake["pending"] else []
    finance.require("finance.post")
    return [
        *guards,
        finance.guard(
            "invoices",
            row,
            2,
            {"state": "posted", "posted_at": now(), "snapshot": values["snapshot"]},
        ),
        *finance.posting_steps("invoices", row, "post"),
        finance.audit("invoices", command.event_uid, "auto-post", 3, ["state", "snapshot"]),
    ]


@exact
def posting_decision(finance, scope, invoice_uid, command=None, *, automatic=False):
    finance.require("finance.read")
    row = finance.get("invoices", invoice_uid)
    require(row["kind"] == "vendor", "vendor_required")
    company = row["operating_company_uid"]
    rule = policy(finance, scope, company)
    journal = Journal(finance, scope, "posting_recheck", invoice_uid)
    proof_log = Journal(finance, scope, "proof", invoice_uid)
    proof = proof_log.current or row["snapshot"].get("mail_proof", {})
    guards = [rule.guard(), proof_log.guard()]
    identity = resolution(
        finance.dependencies.base,
        scope,
        record_key(company, "finance.mail-import", row["party_uid"]),
        guards=guards,
    )
    reason = reason_for(finance, scope, row, proof, rule, identity, guards)
    if reason == "approved":
        files = InvoiceFiles(finance, scope=scope)
        try:
            if files.active_document(row, files.original_uid(invoice_uid)) != row["invoice_file"]:
                reason = "original_changed"
            else:
                files.read_bytes(row["invoice_file"])
                values, lines = finance.prepare(
                    "invoices", finance.draft_payload("invoices", row), invoice_uid
                )
                if (
                    any(
                        Decimal(values[k]) != Decimal(row[k])
                        for k in ("net_total", "tax_total", "total")
                    )
                    or any(
                        values["snapshot"][k] != row["snapshot"][k]
                        for k in (
                            "party_version",
                            "currency_version",
                            "company_version",
                            "minor_units",
                            "rounding",
                        )
                    )
                    or any(
                        Decimal(a[k]) != Decimal(b[k])
                        for a, b in zip(lines, row["lines"], strict=True)
                        for k in ("net_total", "tax_total", "total")
                    )
                ):
                    reason = "terms_changed"
        except FinanceError as exc:
            reason = exc.code
    from .continuation import continuation

    handoff = continuation(row, finance, rule, identity, proof_log, proof, journal)
    if handoff == "ready" and reason != "approved":
        handoff = reason
    if automatic:
        require(command and command.execute and handoff == "ready", "continuation_blocked")
    if command:
        finance.require("finance.post")
        digest = fingerprint(command.model_dump(mode="json"))
        if journal.replay(command.request_uid, digest) is None:
            require(
                row["version"] == command.expected_version
                and rule.version == command.expected_policy_version,
                "stale_version",
            )
            if command.execute:
                require(row["state"] == "draft", "draft_required")
                event = {
                    "reason": reason,
                    "policy_version": rule.version,
                    "invoice_version": row["version"],
                    "trigger": "late_evidence" if automatic else "explicit_recheck",
                    "issuer_version": identity.get("issuer_version", 0),
                    "supplier_version": identity["version"],
                    "proof_version": proof_log.version,
                    "evidence_status": proof.get("origin", "source_proof_required"),
                }
                steps = [
                    *guards,
                    journal.guard(),
                    journal.append(command.request_uid, digest, event),
                ]
                if reason == "approved":
                    from src.erp.user_preferences.admission import guard_active

                    policy_now = require_integration(
                        scope, FINANCE_MAIL, local=finance.store.local_only
                    )
                    binding = policy_now["connector_binding"]
                    require(
                        str(binding.installation_uid) == proof["installation_uid"]
                        and binding.generation == proof["binding_generation"],
                        "source_inactive",
                    )
                    steps[:0] = guard_active(
                        scope,
                        ("base", "finance"),
                        finance.store.data_source_uid,
                        local=finance.store.local_only,
                        policy_version=policy_now["version"],
                    )
                    snapshot = {
                        **row["snapshot"],
                        "import_posting": {"reason": reason, "policy_version": rule.version},
                    }
                    steps.extend(
                        [
                            finance.guard(
                                "invoices",
                                row,
                                row["version"],
                                {"state": "posted", "posted_at": now(), "snapshot": snapshot},
                            ),
                            *finance.posting_steps("invoices", row, "post"),
                            finance.audit(
                                "invoices",
                                invoice_uid,
                                "late-evidence-post" if automatic else "recheck-post",
                                row["version"] + 1,
                                ["state", "snapshot"],
                            ),
                        ]
                    )
                else:
                    steps.append(
                        GuardedStatement(
                            select(Invoice.uid)
                            .where(Invoice.uid == invoice_uid, Invoice.version == row["version"])
                            .with_for_update(),
                            expect_rows=1,
                            label="recheck_version",
                        )
                    )
                try:
                    finance.transact(steps)
                except FinanceError as exc:
                    if exc.status != 409 or journal.replay(command.request_uid, digest) is None:
                        raise
                return posting_decision(finance, scope, invoice_uid)
    return {
        "automatic_at_receipt": bool(
            (row["snapshot"].get("import_admission") or {}).get("automatic_at_receipt")
        ),
        "receipt_policy_version": (row["snapshot"].get("import_admission") or {}).get(
            "policy_version"
        ),
        "continuation_reason": handoff,
        "invoice_uid": str(invoice_uid),
        "state": row["state"],
        "version": row["version"],
        "policy_version": rule.version,
        "source": FINANCE_MAIL,
        "reason": reason,
        "eligible": reason == "approved",
        "posting_uid": next((p["uid"] for p in row["postings"] if p["phase"] == "post"), None),
        "history": journal.history(),
        "supplier": identity,
        "can_recheck": row["state"] == "draft" and "finance.post" in finance.capabilities,
        "evidence_status": proof.get("origin", "source_proof_required"),
        "proof_version": proof_log.version,
        "evidence_complete": bool(proof.get("complete")),
        "operating_company_uid": company,
        "supplier_uid": row["party_uid"],
        "supplier_display_name": row["party_name"],
        "currency_uid": row["currency_uid"],
        "currency_code": row["currency_code"],
        "remaining": row["remaining"],
    }
