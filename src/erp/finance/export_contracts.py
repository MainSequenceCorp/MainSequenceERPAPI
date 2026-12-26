"""Citations and receipts for partial, non-paginated bank exports."""

import re
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .schemas import Input
from .statement_contracts import ReviewedRow, UploadReceipt

EXPORT_CONTRACT = "finance.export-intake@v1"
ExportFormat = Literal["csv", "json"]
Coverage = Literal["partial"]
Ordinal = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
# An RFC 6901 absolute reference ending at an array element. Never trim a key.
JsonPointer = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=False, max_length=512),
]
_POINTER = re.compile(r"/(?:(?:[^/~\x00-\x1f\x7f]|~[01])*/)*(?:0|[1-9][0-9]*)")


class ExportRow(ReviewedRow):
    contract: Literal["finance.export-intake@v1"]
    source_format: ExportFormat
    coverage: Coverage
    row_locator: Ordinal
    csv_record: Ordinal | None = None
    json_pointer: JsonPointer | None = None

    @model_validator(mode="after")
    def source_citation(self):
        if self.source_format == "csv":
            if self.csv_record is None or self.json_pointer is not None:
                raise ValueError("A CSV export requires one logical CSV record")
        elif self.csv_record is not None or not _POINTER.fullmatch(self.json_pointer or ""):
            raise ValueError("Use an absolute JSON Pointer to the original array entry")
        return self

    def citation(self):
        return {
            "source_format": self.source_format,
            "coverage": self.coverage,
            "csv_record": self.csv_record,
            "json_pointer": self.json_pointer,
        }


class ExportReceipt(UploadReceipt):
    contract: Literal["finance.export-intake@v1"] = EXPORT_CONTRACT
    source_format: ExportFormat
    coverage: Coverage
    csv_record: Ordinal | None = None
    # A pointer can contain private object keys. Only the submitter can read it.
    json_pointer: JsonPointer | None = None


class ExportPage(Input):
    contract: Literal["finance.export-intake@v1"] = EXPORT_CONTRACT
    items: list[ExportReceipt]
    page_index: int
    has_next: bool
