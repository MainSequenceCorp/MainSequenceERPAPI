from uuid import uuid4

import pytest
from sqlalchemy import select

from src.erp.catalog.metatables import Item
from src.erp.purchasing.mail_import import PurchaseImport
from src.erp.purchasing.metatables import Order
from tests.erp.mail_fixtures import command as fixture_command


@pytest.mark.parametrize("category_on_second_line", (True, False))
def test_quotation_resolves_the_shared_item_before_writing_either_line(
    purchase, category_on_second_line
):
    f = purchase
    svc, cat, base = f["purchasing"], f["catalog"], f["base"]
    args = f["purchase_payload"]
    company = base.get("operating-companies", args["operating_company_uid"])
    party = base.get("parties", args["supplier_uid"])
    unit = cat.get("units", f["service_item"]["unit_uid"])
    category = cat.get("categories", f["service_item"]["category_uid"])
    ref = "QT-" + uuid4().hex[:12].upper()
    code = "P-" + uuid4().hex[:12].upper()
    event = uuid4()
    command = fixture_command(
        actor_uid=svc.actor_uid,
        installation_uid=uuid4(),
        binding_generation=1,
        event_uid=event,
        execute=True,
        assertion={
            "classification": "purchasing.supplier_quotation",
            "record": {
                "name": ref,
                "lines": [
                    {"description": "Service", "quantity": "2", "unit_price": "70"},
                    {"description": "Service", "quantity": "3", "unit_price": "65"},
                ],
            },
            "source_facts": {
                "supplier": {"name": party["name"], "kind": party["kind"]},
                "buyer_name": company["name"],
                "currency_code": base.get("currencies", args["currency_uid"])["code"],
                "line_items": [
                    {
                        "code": code,
                        "kind": "service",
                        "name": "New service",
                        "unit": {"code": unit["code"]},
                    },
                    {
                        "code": code,
                        "kind": "service",
                        "name": "New service",
                        "unit": {"code": unit["code"]},
                        **(
                            {"category": {"code": category["code"]}}
                            if category_on_second_line
                            else {}
                        ),
                    },
                ],
            },
            "evidence": [],
        },
    )
    importer = PurchaseImport(svc, uuid4(), lambda: [])
    pending = importer.run(command)
    if category_on_second_line:
        result = pending
        assert result.status == "automatically_classified"
    else:
        assert [i.path for i in pending.issues] == ["source_facts.line_items.0.category.code"]
        assert not cat.store.read(select(Item.uid).where(Item.code == code))
        assert not svc.store.read(select(Order.uid).where(Order.uid == event))
        result = importer.run(
            command.model_copy(
                update={"answers": {pending.issues[0].path: category["code"]}, "reviewed": True}
            )
        )
        assert result.status == "created_after_review"
    f["purchase_orders"].append(result.record_uid)
    order = svc.get(event)
    assert order["state"] == "draft"
    assert len({l["item_uid"] for l in order["lines"]}) == 1
    f["extra_items"].append(order["lines"][0]["item_uid"])
    assert order["net_total"] == "335.00"
