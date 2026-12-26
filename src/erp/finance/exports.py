"""Export receipts share canonical movements and review fences with paged statements."""

from uuid import uuid5

from .decisions import Journal, policy_key
from .errors import FinanceError
from .export_contracts import EXPORT_CONTRACT, ExportPage, ExportReceipt, ExportRow
from .statements import Statements


class Exports(Statements):
    contract = EXPORT_CONTRACT
    row_type = ExportRow
    receipt_type = ExportReceipt
    page_type = ExportPage
    private_fields = ("evidence_uid", "json_pointer")

    def citation(self, row):
        fields = row.citation()
        # BankMovement is visible to other Finance readers. Keys in the pointer
        # can identify the private account, so keep them in the receipt journal.
        public = {key: value for key, value in fields.items() if key != "json_pointer"}
        return fields, fields, public

    def reserve_locator(self, row, receipt_uid, identity):
        # The same entry cannot become another purchase after filtering or
        # reordering a previously reviewed export. Reserve it also during review.
        subject = policy_key(
            self.scope,
            "export_locator",
            row.bank_account_uid,
            row.statement_sha256,
            row.source_format,
            row.csv_record if row.source_format == "csv" else row.json_pointer,
        )
        locator = Journal(self.finance, self.scope, "export_locator", subject)
        if locator.current:
            # Another writer may already have committed this same occurrence
            # between the row and locator reads. Retry with a fresh journal.
            same_occurrence = locator.current["receipt_uid"] == str(receipt_uid)
            raise FinanceError(
                409,
                "conflict" if same_occurrence else "correction_review",
                "This original entry has already been reviewed. Refresh its receipt.",
            )
        return [
            locator.guard(),
            locator.append(
                uuid5(receipt_uid, "export_locator"),
                identity,
                {"receipt_uid": str(receipt_uid), "row_locator": row.row_locator},
            ),
        ]
