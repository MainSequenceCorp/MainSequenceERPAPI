"""Resolve Directory parties referenced by an ERP email import."""

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from uuid import UUID, uuid5

from erp_mail_contracts import Choice, Issue, ObjectDecision
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.metatables import Party
from src.erp.base.party_references import MERGES, alternate_names
from src.erp.base.schemas import PartyInput


@dataclass
class Plan:
    decision: ObjectDecision
    row: dict | None = None
    steps: list = dataclass_field(default_factory=list)
    issues: list[Issue] = dataclass_field(default_factory=list)


def plan_party(directory, scope, key, path, candidate, answers):
    directory.require("base.read")
    values = dict(candidate)
    for field in ("name", "kind"):
        values[field] = answers.get(f"{key}.{field}", values.get(field))
    name, kind = values["name"], values["kind"]
    if kind and kind not in ("person", "organization"):
        return Plan(
            ObjectDecision(label=name or key.title(), candidate_path=path),
            issues=[
                Issue(path=f"{key}.kind", question=f"Is the {key} a person or an organization?")
            ],
        )
    tax = (values.get("identity") or {}).get("tax_identifier")
    decision = ObjectDecision(label=name or tax or key.title(), candidate_path=path)
    if not name and not tax:
        return Plan(
            decision,
            issues=[
                Issue(path=f"{key}.name", question=f"What is the registered name of the {key}?")
            ],
        )
    table = Party.__table__
    normalized_column = func.lower(Party.name)
    normalized_alternate = func.lower(MERGES.c.previous_name)
    normalized_name = (name or "").lower()
    for separator in (" ", ".", "-", ",", "'"):
        normalized_column = func.replace(normalized_column, separator, "")
        normalized_alternate = func.replace(normalized_alternate, separator, "")
        normalized_name = normalized_name.replace(separator, "")
    aliases = alternate_names(table)
    predicate = (
        or_(
            normalized_column == normalized_name,
            aliases.where(normalized_alternate == normalized_name).exists(),
        )
        if name
        else False
    )
    if tax:
        predicate = or_(
            predicate, func.lower(Party.identity["tax_identifier"].as_string()) == tax.lower()
        )
    predicate = (
        predicate & ~select(MERGES.c.source_uid).where(MERGES.c.source_uid == Party.uid).exists()
    )
    rows = directory.store.read(
        select(*directory.party_projection(table)).where(predicate).limit(100), max_rows=100
    )
    if not rows:
        missing = [
            Issue(path=f"{key}.{field}", question=f"What is the {field} of the new {key}?")
            for field in ("name", "kind")
            if not values[field]
        ]
        if missing:
            return Plan(decision, issues=missing)
        try:
            party = PartyInput.model_validate(values)
        except ValidationError as exc:
            questions = {}
            for error in exc.errors(include_input=False):
                field = next(iter(error["loc"]), None)
                path = f"{key}.{field}" if field in ("name", "kind") else "source"
                questions.setdefault(path, error["msg"])
            return Plan(
                decision,
                issues=[
                    Issue(path=path, question=question) for path, question in questions.items()
                ],
            )
        directory.require("base.write")
        uid = uuid5(scope, f"mail-party/{kind}/{(tax or name).strip().casefold()}")
        steps, _ = directory.plan_save(
            "parties",
            party.model_dump(),
            create_uid=uid,
        )
        steps.insert(
            0,
            GuardedStatement(
                select(Party.uid).where(predicate).limit(1).with_for_update(),
                expect_rows=0,
                label="mail_party_appeared",
            ),
        )
        decision.action = "create"
        return Plan(decision, {"uid": uid, "name": name, "kind": kind, "version": 1}, steps)
    compatible = [
        directory.party_read(r)
        for r in rows
        if not r["archived_at"]
        and (not kind or r["kind"] == kind)
        and (
            not tax
            or (r["identity"].get("tax_identifier") or "").casefold() in {"", tax.casefold()}
        )
    ]
    selected = answers.get(f"{key}.match")
    if selected:
        row = next((r for r in compatible if str(r["uid"]) == selected), None)
    elif (
        len(rows) == len(compatible) == 1
        and (
            not name
            or name.casefold()
            in [
                candidate_name.casefold()
                for candidate_name in [compatible[0]["name"], *compatible[0]["alternate_names"]]
            ]
        )
        and (
            not tax
            or (compatible[0]["identity"].get("tax_identifier") or "").casefold() == tax.casefold()
        )
    ):
        row = compatible[0]
    else:
        row = None
    if row:
        decision.label = row["name"]
        decision.action, decision.uid = "match", UUID(str(row["uid"]))
        guard = GuardedStatement(
            select(Party.uid)
            .where(
                Party.uid == decision.uid,
                Party.version == row["version"],
                Party.archived_at.is_(None),
            )
            .with_for_update(),
            expect_rows=1,
            label="mail_party_changed",
        )
        return Plan(decision, row, [guard])
    if compatible:
        issue = Issue(
            path=f"{key}.match",
            question=f"Which Directory record identifies the {key}?",
            choices=[Choice(value=r["uid"], label=r.get("name", "")) for r in compatible],
        )
    else:
        issue = Issue(
            path=f"{key}.name",
            question=f"The {key} conflicts with a Directory identity. Verify its registered name.",
        )
    return Plan(decision, issues=[issue])
