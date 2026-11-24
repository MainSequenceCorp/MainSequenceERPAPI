"""Resolve an order, its supplier and every line's Catalog dependencies before the first write."""

from copy import copy
from decimal import Decimal
from uuid import UUID, uuid5

from erp_mail_contracts import ImportResult, Issue, ObjectDecision
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from metatables.compiled_sql.v1 import GuardedStatement
from src.erp.base.mail_import import Plan, plan_party
from src.erp.base.metatables import Currency, OperatingCompany
from src.erp.catalog.metatables import RESOURCES, Unit
from src.erp.catalog.service import Service as CatalogService
from src.erp.purchasing.metatables import Order


def guard_row(model, row):
    return GuardedStatement(
        select(model.uid)
        .where(
            model.uid == UUID(str(row["uid"])),
            model.version == row["version"],
            model.archived_at.is_(None),
        )
        .with_for_update(),
        expect_rows=1,
        label="mail_reference_changed",
    )


class PlanningCatalog(CatalogService):
    """Only owner-validated planned rows can satisfy a later reference in this transaction."""

    def __init__(self, catalog, scope, answers):
        super().__init__(catalog.store, catalog.actor_uid, catalog.capabilities)
        self.scope, self.answers = scope, answers
        self.rows, self.codes, self.plans = {}, {}, {}

    def get(self, resource, uid):
        return self.rows.get((resource, str(uid))) or super().get(resource, uid)

    def resolve(self, resource, observed, path, *, expected=None, depth=0):
        self.require("catalog.read")
        if depth >= 16:
            raise ValueError("Catalog hierarchy exceeds its maximum depth")
        values = observed.model_dump(exclude_none=True) if observed else {}
        prefix = path.replace("/", ".").strip(".")
        for full_path, value in self.answers.items():
            field = full_path.removeprefix(prefix + ".")
            if full_path.startswith(prefix + ".") and "." not in field:
                values[field] = value
        code = values.get("code")
        decision = ObjectDecision(label=values.get("name") or code or resource, candidate_path=path)
        plan = self.plans[prefix] = Plan(decision)

        def issue(field, question):
            plan.issues.append(Issue(path=f"{prefix}.{field}", question=question))

        if not code:
            issue("code", f"What is the Catalog code for {decision.label}?")
            return plan
        model = RESOURCES[resource]
        rows = self.store.read(select(model.__table__).where(model.code == code).limit(2))
        saved = self.codes.get((resource, code))
        row = rows[0] if len(rows) == 1 else saved
        if row and (row.get("archived_at") or (expected and str(row["uid"]) != str(expected))):
            issue("code", f"Verify the active {resource} code for {decision.label}.")
            return plan
        fields = {key: val for key, val in values.items() if not isinstance(val, dict)}
        if "is_reference" in fields and isinstance(fields["is_reference"], str):
            value = fields["is_reference"].lower()
            if value not in {"true", "false"}:
                issue("is_reference", "Is this the group's reference unit? Enter true or false.")
            fields["is_reference"] = value == "true"
        if row:
            conflicting = [
                key
                for key, val in fields.items()
                if str(row.get(key, "")).casefold() != str(val).casefold()
                and not (
                    key in {"factor", "rounding_increment"} and Decimal(row[key]) == Decimal(val)
                )
            ]
            if conflicting:
                issue(
                    "code",
                    f"The supplied {', '.join(conflicting)} conflicts with Catalog. Verify the code for {decision.label}.",
                )
                return plan
            if resource == "items" and not row["purchasable"]:
                issue("code", "Which active purchasable item is on this line?")
                return plan
        elif expected:
            issue("code", "This code conflicts with the referenced Catalog record.")
            return plan
        else:
            for required in ("name", "kind") if resource == "items" else ("name",):
                if not fields.get(required):
                    issue(required, f"What is the {required} of the new {resource} record {code}?")
        children = {
            "items": [
                ("unit", "units", "unit_uid", True),
                ("category", "categories", "category_uid", True),
                ("purchase_unit", "units", "purchase_unit_uid", False),
            ],
            "units": [("group", "unit-groups", "group_uid", True)],
            "categories": [("parent", "categories", "parent_uid", False)],
        }.get(resource, [])
        for key, target, uid_field, required in children:
            child = getattr(observed, key, None) if observed else None
            child_path = path + "/" + key
            has_answers = any(k.startswith(prefix + "." + key + ".") for k in self.answers)
            if child is None and not has_answers and (row or not required):
                continue
            result = self.resolve(
                target, child, child_path, expected=row[uid_field] if row else None, depth=depth + 1
            )
            decision.depends_on.append(child_path.replace("/", ".").strip("."))
            if result.row:
                fields[uid_field] = result.row["uid"]
            else:
                continue
        if plan.issues or any(not self.plans[k].row for k in decision.depends_on):
            return plan
        if row:
            decision.action = "create" if saved else "match"
            decision.uid = None if saved else UUID(str(row["uid"]))
            plan.row = row
            if not saved:
                plan.steps = [guard_row(model, row)]
            return plan
        if resource == "units" and not fields.get("is_reference"):
            group = UUID(str(fields["group_uid"]))
            existing = self.store.read(
                select(Unit.uid)
                .where(
                    Unit.group_uid == group, Unit.is_reference.is_(True), Unit.archived_at.is_(None)
                )
                .limit(1)
            )
            planned = any(
                unit.get("is_reference") and str(unit.get("group_uid")) == str(group)
                for (typ, _), unit in self.rows.items()
                if typ == "units"
            )
            if not existing and not planned:
                issue(
                    "is_reference",
                    "This unit group needs a reference unit. Is this its reference unit?",
                )
                return plan
        uid = uuid5(self.scope, f"mail-catalog/{resource}/{code}")
        try:
            _, steps, created = self.plan_save(resource, fields, create_uid=uid)
        except ValidationError as exc:
            for error in exc.errors(include_input=False):
                issue(str(error["loc"][0]) if error["loc"] else "code", error["msg"])
            return plan
        created = {k: str(v) if isinstance(v, UUID) else v for k, v in created.items()}
        self.rows[(resource, str(uid))] = self.codes[(resource, code)] = created
        decision.action = "create"
        plan.row, plan.steps = created, steps
        return plan

    def statements(self):
        visited = set()

        def emit(key):
            if key in visited:
                return
            visited.add(key)
            plan = self.plans[key]
            for child in plan.decision.depends_on:
                yield from emit(child)
            yield from plan.steps

        for key in self.plans:
            yield from emit(key)


class PurchaseImport:
    def __init__(self, purchasing, scope, policy_guards):
        self.owner, self.scope, self.policy_guards = purchasing, scope, policy_guards

    def run(self, command):
        owner = self.owner
        owner.require("purchasing.write")
        directory = owner.dependencies.base
        facts = command.assertion.source_facts
        fields = command.assertion.record.model_dump(exclude_none=True)
        answers = command.answers

        def field(key, original):
            value = answers.get(key, original)
            if value is None or value == "":
                issues.append(
                    Issue(
                        path=key,
                        question=f"What is the {key.rsplit('.', 1)[-1].replace('_', ' ')}?",
                    )
                )
                return None
            return value

        issues = []
        supplier = facts.supplier.model_dump(exclude_none=True) if facts.supplier else {}
        tax = supplier.pop("tax_identifier", None)
        if tax:
            supplier["identity"] = {"tax_identifier": tax}
        party = plan_party(
            directory, self.scope, "supplier", "/source_facts/supplier", supplier, answers
        )
        issues.extend(party.issues)
        company_name = field("order.buyer", facts.buyer_name)
        currency_code = field("order.currency", facts.currency_code)
        directory.require("base.read")

        def reference(model, predicate, path, question):
            rows = directory.store.read(
                select(model.__table__).where(model.archived_at.is_(None), predicate).limit(2)
            )
            if len(rows) == 1:
                return rows[0]
            issues.append(Issue(path=path, question=question))

        company = (
            reference(
                OperatingCompany,
                func.lower(OperatingCompany.name) == company_name.casefold(),
                "order.buyer",
                "What is the exact billed operating company name?",
            )
            if company_name
            else None
        )
        currency = (
            reference(
                Currency,
                Currency.code == currency_code.upper(),
                "order.currency",
                "What is the registered currency code?",
            )
            if currency_code
            else None
        )
        name = field("order.reference", fields.get("name") or fields.get("supplier_reference"))
        catalog = PlanningCatalog(owner.dependencies.catalog, self.scope, answers)
        for service in (directory, catalog):
            if str(service.store.data_source_uid) != str(owner.store.data_source_uid):
                raise RuntimeError("Purchase dependencies must share a governed data source")
        from erp_mail_contracts.registry import ItemFacts

        lines = fields.get("lines") or []
        if not lines:
            issues.append(
                Issue(
                    path="source",
                    question="Supply the quotation or order text with its itemized lines.",
                )
            )
        if len(facts.line_items) > len(lines):
            issues.append(
                Issue(
                    path="source",
                    question="Identify which order line each Catalog item belongs to.",
                )
            )
        item_data = {}
        producers = {}
        item_keys = []

        def coalesce(current, extra, path):
            for key, val in extra.items():
                if key not in current:
                    current[key] = val
                elif isinstance(val, dict) and isinstance(current[key], dict):
                    coalesce(current[key], val, path + "." + key)
                elif current[key] != val:
                    issues.append(
                        Issue(
                            path="source",
                            question=f"Reconcile conflicting {path}.{key} evidence for the same item.",
                        )
                    )

        for index in range(len(lines)):
            mention = facts.line_items[index] if index < len(facts.line_items) else None
            observed = mention.model_dump(exclude_none=True) if mention else {}
            code = answers.get(f"source_facts.line_items.{index}.code", observed.get("code"))
            group = code if code else index
            item_keys.append(group)
            coalesce(item_data.setdefault(group, {}), observed, f"line {index + 1}")
        for index, line in enumerate(lines):
            group = item_keys[index]
            path = f"/source_facts/line_items/{index}"
            if group in producers:
                first, item = producers[group]
                alias = ObjectDecision(
                    label=item.decision.label,
                    candidate_path=path,
                    action=item.decision.action,
                    uid=item.decision.uid,
                    depends_on=[first],
                )
                catalog.plans[path.replace("/", ".").strip(".")] = Plan(alias, item.row)
            else:
                item = catalog.resolve("items", ItemFacts.model_validate(item_data[group]), path)
                producers[group] = (path.replace("/", ".").strip("."), item)
            if item.row:
                line["item_uid"] = item.row["uid"]
            for key in ("quantity", "unit_price"):
                line[key] = field(f"order.lines.{index}.{key}", line.get(key))
        issues.extend(issue for p in catalog.plans.values() for issue in p.issues)
        objects = {
            "supplier": party.decision,
            **{k: p.decision for k, p in catalog.plans.items()},
            "order": ObjectDecision(
                label=name or "Purchase order",
                candidate_path="/record",
                depends_on=[
                    "supplier",
                    *[f"source_facts.line_items.{i}" for i in range(len(lines))],
                ],
            ),
        }
        if issues:
            return ImportResult(status="needs_review", issues=issues, objects=objects)
        payload = {
            **fields,
            "name": name,
            "supplier_uid": party.row["uid"],
            "operating_company_uid": company["uid"],
            "currency_uid": currency["uid"],
        }
        from src.erp.purchasing.schemas import OrderInput

        try:
            draft = OrderInput.model_validate(payload)
        except ValidationError as exc:
            return ImportResult(
                status="needs_review",
                issues=[
                    Issue(
                        path="source",
                        question="Verify the order terms: "
                        + exc.errors(include_input=False)[0]["msg"],
                    )
                ],
                objects=objects,
            )
        rows = owner.store.read(
            select(Order.uid)
            .where(or_(Order.uid == command.event_uid, Order.name == draft.name))
            .limit(2)
        )
        if rows:
            row = owner.get(rows[0]["uid"])
            identical = (
                len(rows) == 1
                and row["state"] != "cancelled"
                and all(
                    str(row[k]) == str(getattr(draft, k))
                    for k in ("supplier_uid", "operating_company_uid", "currency_uid")
                )
                and len(row["lines"]) == len(draft.lines)
                and all(
                    str(a["item_uid"]) == str(b.item_uid)
                    and (not b.description or a["description"] == b.description)
                    and all(
                        Decimal(a[k]) == Decimal(getattr(b, k))
                        for k in ("quantity", "unit_price", "discount")
                    )
                    for a, b in zip(row["lines"], draft.lines)
                )
            )
            if not identical:
                return ImportResult(
                    status="needs_review",
                    issues=[
                        Issue(
                            path="order.reference",
                            question="The existing order has different terms. Verify the order reference.",
                        )
                    ],
                    objects=objects,
                )
            own = UUID(str(row["uid"])) == command.event_uid
            return ImportResult(
                status=("created_after_review" if command.reviewed else "automatically_classified")
                if own
                else "already_exists",
                record_uid=row["uid"],
            )
        # Let Purchasing validate snapshots and exact prices using the same owner method as its API.
        planning = copy(owner)
        planning.dependencies = copy(owner.dependencies)
        planning.dependencies.catalog = catalog

        class DirectoryView:
            def get(self, resource, uid):
                if resource == "parties" and str(uid) == str(party.row["uid"]):
                    return party.row
                return directory.get(resource, uid)

        planning.dependencies.base = DirectoryView()
        uid, steps = planning.plan_save(draft.model_dump(), request_uid=command.event_uid)
        objects["order"].action = "create"
        if not command.execute:
            return ImportResult(status="ready", objects=objects)
        owner.transact(
            [
                *self.policy_guards(),
                *party.steps,
                guard_row(OperatingCompany, company),
                guard_row(Currency, currency),
                *catalog.statements(),
                *steps,
            ]
        )
        return ImportResult(
            status="created_after_review" if command.reviewed else "automatically_classified",
            record_uid=owner.get(uid)["uid"],
            objects=objects,
        )
