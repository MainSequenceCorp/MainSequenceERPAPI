"""Validated company accounting commands. Wire amounts are always decimal strings."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, TypeAdapter

CONTRACT = "finance.accounting@v1"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Amount = Annotated[str, Field(pattern=r"^-?(?:0|[1-9][0-9]{0,40})(?:\.[0-9]{1,12})?$")]
Version = Annotated[int, Field(strict=True, ge=0)]
SourceKind = Literal["invoice", "payment", "expense", "movement"]
ReportKind = Literal[
    "ledger", "trial", "balance", "income", "receivables", "payables", "exceptions"
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Revision(Input):
    uid: UUID
    version: Version


class Values(Input):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    description: str = Field(max_length=1000)
    type: Literal["Asset", "Liability", "Equity", "Revenue", "Expense"]
    parent: UUID | None
    posting: StrictBool


class Change(Input):
    kind: Literal["account"]
    previous: Revision | None = None
    values: Values


class Archive(Revision):
    kind: Literal["archive", "restore"]


class Settings(Input):
    kind: Literal["settings"]
    version: Version
    lockedThrough: date | None
    defaults: dict[str, UUID | None]
    funding: dict[UUID, UUID | None]


class Source(Input):
    kind: SourceKind
    uid: UUID


class Tax(Input):
    account: UUID | None
    assigned: Amount


class Row(Input):
    uid: UUID
    account: UUID | None
    tax: Tax | None = None


class Assignment(Input):
    kind: Literal["assign"]
    source: Source
    version: Version
    funding: UUID | None
    rows: list[Row] = Field(max_length=100)


class ManualLine(Input):
    account: UUID
    amount: Amount
    description: str = Field(max_length=1000)


class Manual(Input):
    kind: Literal["manual", "opening"]
    date: date
    description: Text
    lines: list[ManualLine] = Field(min_length=2, max_length=100)


class Reverse(Input):
    kind: Literal["reverse"]
    date: date
    reason: Text
    original: UUID


class Document(Input):
    kind: Literal["source"]
    source: Source
    version: Version


class Adjustment(Revision):
    kind: Literal["adjustment"]


Intent = Annotated[Manual | Reverse | Document | Adjustment, Field(discriminator="kind")]
parse_intent = TypeAdapter(Intent)


class Post(Input):
    kind: Literal["post"]
    token: UUID


Command = Annotated[Change | Archive | Settings | Assignment | Post, Field(discriminator="kind")]


class Submission(Input):
    operation: UUID
    command: Command


class Period(Input):
    start: date | None = Field(None, alias="from")
    through: date


class ReportQuery(Period):
    kind: ReportKind
    account: UUID | None = None
    comparison: Period | None = None
    snapshot: str | None = Field(None, max_length=64)
    cursor: str | None = Field(None, pattern=r"^[0-9]{1,9}$")
