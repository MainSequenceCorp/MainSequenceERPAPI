from __future__ import annotations

"""Resolve a stream and a classification to the same typed assertion on both peers."""
from dataclasses import dataclass
from datetime import date
from functools import cache
from importlib import import_module
from types import UnionType
from typing import Annotated, Literal, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel, Field, create_model

from . import BillAssertion, Citation, PartyExtract, SentInvoice, Strict
from .catalogue import GROUPS


class Notice(Strict):
    document_reference: str | None = None
    reported_state: str | None = None
    requested_action: str | None = None
    reason: str | None = None
    effective_on: date | None = None


class Mention(Strict):
    role: str
    name: str | None = None
    reference: str | None = None
    source_line: int | None = Field(default=None, ge=0)
    unit: str | None = None
    quantity: str | None = None
    currency: str | None = None
    amount: str | None = None
    effective_on: date | None = None


class NamedCode(Strict):
    name: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9._-]{0,63}$")


class CategoryFacts(NamedCode):
    parent: CategoryFacts | None = None


class UnitFacts(NamedCode):
    group: NamedCode | None = None
    factor: str | None = None
    rounding_increment: str | None = None
    is_reference: bool | None = None


class ItemFacts(NamedCode):
    kind: Literal["product", "service"] | None = None
    unit: UnitFacts | None = None
    purchase_unit: UnitFacts | None = None
    category: CategoryFacts | None = None


class PurchaseFacts(Strict):
    supplier: PartyExtract | None = None
    buyer_name: str | None = None
    currency_code: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    line_items: list[ItemFacts | None] = Field(default_factory=list, max_length=100)


class Observations(Strict):
    mentions: list[Mention] = Field(default_factory=list, max_length=250)


def project_type(annotation, children):
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Annotated:
        return Annotated[project_type(args[0], children), *args[1:]]
    if origin in (UnionType, Union):
        return Union[tuple(project_type(a, children) for a in args)]
    if origin is list:
        return list[project_type(args[0], children)]
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return projection(annotation, children or tuple(annotation.model_fields))
    if annotation is UUID:
        raise TypeError("ERP identifiers must be resolved outside extraction")
    return annotation


@cache
def projection(owner, paths):
    tree = {}
    for path in paths:
        key, _, remainder = path.replace("[]", "").partition(".")
        tree.setdefault(key, [])
        if remainder:
            tree[key].append(remainder)
    fields = {}
    for key, children in tree.items():
        if key.endswith("_uid") or key in {"uid", "expected_version"}:
            raise TypeError(f"ERP-owned extraction field {key}")
        field = owner.model_fields[key]
        fields[key] = (project_type(field.rebuild_annotation(), tuple(children)) | None, None)
    return create_model(owner.__name__ + "Extract", __base__=Strict, **fields)


@dataclass(frozen=True)
class Binding:
    key: str
    streams: tuple[str, ...]
    kind: str
    module: str
    owner: str
    fields: tuple[str, ...]

    @cache
    def assertion_type(self):
        if self.key == "finance.vendor_bill":
            return BillAssertion
        if self.key == "finance.customer_invoice":
            return SentInvoice
        if self.kind == "Notice":
            record = Notice
        else:
            owner = getattr(
                import_module(self.module.replace("src.erp.", "erp_mail_contracts.owners.", 1)),
                self.owner,
            )
            record = projection(owner, self.fields)
        return create_model(
            self.key.replace(".", "_") + "Assertion",
            __base__=Strict,
            classification=(Literal[self.key], ...),
            record=(record, ...),
            source_facts=(
                PurchaseFacts
                if self.key in ("purchasing.supplier_quotation", "purchasing.purchase_order")
                else Observations,
                ...,
            ),
            evidence=(list[Citation], ...),
        )


CATALOGUE = {
    key: Binding(key, streams, kind, module, owner, fields)
    for keys, streams, kind, module, owner, fields in GROUPS
    for key in keys
}


def binding_for(stream, key):
    binding = CATALOGUE.get(key)
    if binding is None or stream not in binding.streams:
        raise ValueError("Classification outside the stream catalogue")
    return binding


# Private review storage can round-trip every registered class. Transport commands
# independently restrict which of these an installed ERP workflow may execute.
CatalogueEvent = Annotated[
    Union[tuple(binding.assertion_type() for binding in CATALOGUE.values())],
    Field(discriminator="classification"),
]
