"""Retain digests and classification provenance without retaining mail or quotes."""

from decimal import Decimal
from uuid import uuid5

from erp_mail_contracts import ImportResult, ObjectDecision
from sqlalchemy import select

from metatables.compiled_sql.v1 import GuardedStatement

from .decisions import Journal, fingerprint, require, uid
from .errors import FinanceError
from .metatables import Invoice


def capture(command, original, origin):
    facts = command.assertion.source_facts
    record = command.assertion.record
    answers = set(command.answers) - {"bill.invoice_uid"}
    human = bool(
        answers
        or (command.reviewed and origin != "system_recheck")
        or origin not in (None, "automatic", "system_recheck")
    )
    complete = bool(
        facts.invoice_number
        and facts.buyer_name
        and facts.currency_code
        and facts.supplier
        and facts.supplier.name
        and facts.printed_total
        and record.document_date
        and record.lines
        and not facts.purchase_order
        and all(
            line.tax_rate is not None
            and line.description
            and (
                (line.unit_price is not None and line.quantity is not None)
                or (line.line_amount is not None and line.amount_basis is not None)
            )
            for line in record.lines
        )
        and command.assertion.evidence
    )
    return dict(
        event_uid=str(command.event_uid),
        actor_uid=str(command.actor_uid),
        installation_uid=str(command.installation_uid),
        binding_generation=command.binding_generation,
        original_sha256=original.digest,
        printed_total=facts.printed_total,
        origin="human_correction"
        if human
        else "system_recheck"
        if origin == "system_recheck"
        else "automatic",
        complete=complete,
        citation_digest=fingerprint(command.assertion.model_dump(mode="json")),
    )


def proof_check(condition, reason, code="receipt_conflict"):
    if not condition:
        raise FinanceError(
            409,
            code,
            "Verify the original receipt and cited terms.",
            details={"proof_reason": reason},
        )


def verify_terms(row, record, facts, owner):
    proof_check(facts.invoice_number == row["snapshot"].get("supplier_reference"), "invoice_number")
    proof_check(facts.currency_code == row["currency_code"], "currency_code")
    proof_check(facts.supplier.name.casefold() == row["party_name"].casefold(), "supplier_name")
    proof_check(
        [r["uid"] for r in owner.buyer_companies(facts.buyer_name)]
        == [row["operating_company_uid"]],
        "buyer_company",
    )
    proof_check(Decimal(facts.printed_total) == Decimal(row["total"]), "printed_total")
    proof_check(str(record.document_date) == str(row["document_date"]), "document_date")
    proof_check((str(record.due_date) if record.due_date else None) == row["due_date"], "due_date")
    proof_check(len(record.lines) == len(row["lines"]), "line_count")
    for line, saved in zip(record.lines, row["lines"], strict=True):
        proof_check(line.description == saved["description"], "description")
        proof_check(line.amount_basis == saved["amount_basis"], "amount_basis")
        for field in ("quantity", "unit_price", "tax_rate", "line_amount"):
            submitted = getattr(line, field)
            expected = saved[field]
            proof_check((submitted is None) == (expected is None), field)
            if submitted is not None:
                proof_check(Decimal(submitted) == Decimal(expected), field)
        proof_check(Decimal(line.discount or "0") == Decimal(saved["discount"]), "discount")


def receipt(owner, command, files, original):
    if "expense.original_uid" in command.answers:
        proof_check("bill.invoice_uid" not in command.answers, "receipt_scope")
        return
    supplied = command.answers.get("bill.invoice_uid")
    refresh = owner.review_origin == "system_recheck" and supplied is not None
    if supplied is not None:
        proof_check(
            command.default_operating_company_uid
            and original
            and set(command.answers) == {"bill.invoice_uid"},
            "receipt_scope",
        )
    if original is None or command.default_operating_company_uid is None:
        return
    try:
        target = uid(supplied) if supplied is not None else command.event_uid
    except ValueError:
        raise FinanceError(
            409, "receipt_conflict", "Invalid bill receipt", details={"proof_reason": "invoice_uid"}
        ) from None
    empty = not command.assertion.record.model_dump(
        exclude_none=True
    ) and not command.assertion.source_facts.model_dump(exclude_none=True)
    if supplied is None and not empty:
        return
    finance = owner.finance
    rows = finance.store.read(select(Invoice.uid).where(Invoice.uid == target).limit(1))
    if not rows and supplied is None:
        return
    require(rows, "receipt_not_found", "No bill matches this event")
    row = finance.get("invoices", target)
    descriptor = row["invoice_file"] or {}
    proof_check(
        row["kind"] == "vendor" and row["state"] != "void" and row["name"].startswith("MAIL-"),
        "receipt_scope",
    )
    proof_check(row["created_by_uid"] == str(finance.actor_uid), "actor")
    proof_check(
        row["operating_company_uid"] == str(command.default_operating_company_uid), "company"
    )
    proof_check(descriptor.get("sha256") == original.digest, "original_sha256")
    proof_check(descriptor.get("media_type") == original.media_type, "media_type")
    proof_check(descriptor.get("filename") == original.filename, "filename")
    active = files.active_document(row, files.original_uid(target))
    proof_check(
        active == descriptor and files.read_bytes(active)[1] == original.content, "active_original"
    )
    if refresh:
        proof_check(row["snapshot"].get("document_source", "inbox") == "inbox", "receipt_scope")
        proof = capture(command, original, owner.review_origin)
        facts = command.assertion.source_facts
        proof_check(target == command.event_uid, "event_uid")
        proof_check(row["state"] == "draft", "draft_state")
        proof_check(row["version"] == 2, "draft_version")
        proof_check(
            not row["source_purchase_order_uid"] and not facts.purchase_order, "purchase_order"
        )
        proof_check(proof["complete"], "incomplete_proof")
        verify_terms(row, command.assertion.record, facts, owner)
        party = finance.dependencies.get("parties", row["party_uid"])
        proof_check(
            not facts.supplier.tax_identifier
            or facts.supplier.tax_identifier.casefold()
            == ((party.get("identity") or {}).get("tax_identifier") or "").casefold(),
            "tax_identifier",
            "supplier_conflict",
        )
        journal = Journal(finance, owner.scope, "proof", target)
        prior = journal.current or row["snapshot"].get("mail_proof", {})
        require(prior.get("origin") != "human_correction", "human_correction")
        if not command.execute:
            return ImportResult(
                status="ready",
                objects={
                    k: ObjectDecision(label=label, candidate_path=path, action="match", uid=key)
                    for k, label, path, key in (
                        ("supplier", row["party_name"], "/source_facts/supplier", row["party_uid"]),
                        ("bill", row["name"], "/record", target),
                    )
                },
            )
        digest = fingerprint(proof)
        request = uuid5(target, "proof/" + digest)
        if journal.replay(request, digest) is None:
            guard = GuardedStatement(
                select(Invoice.uid)
                .where(
                    Invoice.uid == target,
                    Invoice.state == "draft",
                    Invoice.version == row["version"],
                )
                .with_for_update(),
                expect_rows=1,
                label="proof_invoice",
            )
            try:
                finance.transact(
                    [
                        *owner.policy_guards(),
                        guard,
                        journal.guard(),
                        journal.append(request, digest, proof),
                    ]
                )
            except FinanceError as exc:
                if exc.status != 409 or journal.replay(request, digest) is None:
                    raise
            else:
                from .continuation import notify

                notify(finance, owner.scope, row["operating_company_uid"], invoice=target)
    return ImportResult(status="already_exists", invoice_uid=target, party_uid=row["party_uid"])
