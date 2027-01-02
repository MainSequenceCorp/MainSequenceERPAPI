"""Initialize finance in its MetaTables namespace."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "ns0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "accounting_settings",
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("defaults", sa.JSON(), nullable=False),
        sa.Column("funding", sa.JSON(), nullable=False),
        sa.Column("locked_through", sa.Date(), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    op.create_table(
        "audit_event",
        sa.Column("resource", sa.String(length=16), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("audit_event", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "bank_account",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("masked_label", sa.String(length=128), nullable=False),
        sa.Column("intake_version", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_uid"],
            ["erp_base.operating_company.uid"],
            name="fk_finance_bank_account_company",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("environment_uid", "company_uid", "fingerprint", "currency_uid"),
        schema="erp_finance",
    )
    op.create_table(
        "bank_counterparty_alias",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("environment_uid", "company_uid", "fingerprint"),
        schema="erp_finance",
    )
    op.create_table(
        "bank_grant_fence",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("binding_key", sa.String(length=128), nullable=False),
        sa.Column("binding_generation", sa.BigInteger(), nullable=False),
        sa.Column("connection_uid", sa.Uuid(), nullable=False),
        sa.Column("source_account_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("bank_grant_fence", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_bank_grant_fence_environment_uid"),
            ["environment_uid"],
            unique=False,
        )

    op.create_table(
        "bank_intake_operation",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("request_uid", sa.Uuid(), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("environment_uid", "actor_uid", "request_uid"),
        schema="erp_finance",
    )
    op.create_table(
        "bank_review",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("bank_review", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_bank_review_environment_uid"),
            ["environment_uid"],
            unique=False,
        )

    op.create_table(
        "decision",
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("subject_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_finance_decision_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_finance_decision_version"
        ),
        schema="erp_finance",
    )
    op.create_table(
        "employee_expense",
        sa.Column("accounting", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("supplier_name", sa.String(length=511), nullable=True),
        sa.Column("supplier_uid", sa.Uuid(), nullable=True),
        sa.Column("supplier_reference", sa.String(length=255), nullable=True),
        sa.Column("printed_buyer", sa.String(length=511), nullable=True),
        sa.Column("person_uid", sa.Uuid(), nullable=True),
        sa.Column("employee_uid", sa.Uuid(), nullable=True),
        sa.Column("person_name", sa.String(length=511), nullable=True),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("currency_code", sa.String(length=3), nullable=True),
        sa.Column("total", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("settlement", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("original_document", sa.JSON(), nullable=False),
        sa.Column("document_key", sa.String(length=64), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','reimbursable','partial','settled')", name="ck_finance_expense_state"
        ),
        sa.CheckConstraint(
            "employee_uid IS NULL OR person_uid IS NOT NULL", name="ck_finance_expense_employee"
        ),
        sa.CheckConstraint("version > 0", name="ck_finance_expense_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "operating_company_uid", "document_key", name="uq_finance_expense_document"
        ),
        schema="erp_finance",
    )
    op.create_table(
        "invoice",
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("net_total", sa.String(length=64), nullable=False),
        sa.Column("tax_total", sa.String(length=64), nullable=False),
        sa.Column("source_order_uid", sa.Uuid(), nullable=True),
        sa.Column("source_order_name", sa.String(length=64), nullable=True),
        sa.Column("source_purchase_order_uid", sa.Uuid(), nullable=True),
        sa.Column("invoice_file", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("accounting", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("party_name", sa.String(length=511), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=False),
        sa.Column("notes", sa.String(length=4000), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("total", sa.String(length=64), nullable=False),
        sa.Column("allocated", sa.String(length=64), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(length=1000), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "kind = 'vendor' OR due_date IS NOT NULL", name="ck_finance_invoice_customer_due_date"
        ),
        sa.CheckConstraint("kind IN ('customer','vendor')", name="ck_finance_invoice_kind"),
        sa.CheckConstraint("state IN ('draft','posted','void')", name="ck_finance_invoice_state"),
        sa.CheckConstraint("version > 0", name="ck_finance_invoice_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("source_order_uid"),
        sa.UniqueConstraint("source_purchase_order_uid", name="uq_finance_invoice_purchase_order"),
        schema="erp_finance",
    )
    with op.batch_alter_table("invoice", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_invoice_party_uid"), ["party_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_finance_invoice_state"), ["state"], unique=False)

    op.create_table(
        "journal_entry",
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("accounting_date", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(length=300), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("resource", sa.String(length=16), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("source_uid", sa.Uuid(), nullable=False),
        sa.Column("source_version", sa.BigInteger(), nullable=False),
        sa.Column("phase", sa.String(length=8), nullable=False),
        sa.Column("original_uid", sa.Uuid(), nullable=True),
        sa.Column("actor_uid", sa.Uuid(), nullable=True),
        sa.Column("operation_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["original_uid"],
            ["erp_finance.journal_entry.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("original_uid", name="uq_finance_journal_original"),
        sa.UniqueConstraint("resource", "record_uid", "phase", name="uq_finance_journal_origin"),
        schema="erp_finance",
    )
    with op.batch_alter_table("journal_entry", schema="erp_finance") as batch_op:
        batch_op.create_index(
            "ix_finance_journal_period", ["company_uid", "accounting_date"], unique=False
        )

    op.create_table(
        "ledger_account",
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("parent_uid", sa.Uuid(), nullable=True),
        sa.Column("posting", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "category IN ('Asset','Liability','Equity','Revenue','Expense')",
            name="ck_finance_category",
        ),
        sa.CheckConstraint("version > 0", name="ck_finance_account_version"),
        sa.ForeignKeyConstraint(
            ["parent_uid"],
            ["erp_finance.ledger_account.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("company_uid", "code", name="uq_finance_account_code"),
        schema="erp_finance",
    )
    op.create_table(
        "payment",
        sa.Column("external_reference", sa.String(length=200), nullable=False),
        sa.Column("accounting", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("party_name", sa.String(length=511), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=False),
        sa.Column("notes", sa.String(length=4000), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("total", sa.String(length=64), nullable=False),
        sa.Column("allocated", sa.String(length=64), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(length=1000), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("kind IN ('customer','vendor')", name="ck_finance_payment_kind"),
        sa.CheckConstraint("state IN ('draft','posted','void')", name="ck_finance_payment_state"),
        sa.CheckConstraint("version > 0", name="ck_finance_payment_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("name"),
        schema="erp_finance",
    )
    with op.batch_alter_table("payment", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_payment_party_uid"), ["party_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_finance_payment_state"), ["state"], unique=False)

    op.create_table(
        "allocation",
        sa.Column("invoice_uid", sa.Uuid(), nullable=False),
        sa.Column("payment_uid", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('active','reversed')", name="ck_finance_allocation_state"),
        sa.ForeignKeyConstraint(["invoice_uid"], ["erp_finance.invoice.uid"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["payment_uid"], ["erp_finance.payment.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("allocation", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_allocation_invoice_uid"), ["invoice_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_finance_allocation_payment_uid"), ["payment_uid"], unique=False
        )

    op.create_table(
        "bank_movement",
        sa.Column("bank_account_uid", sa.Uuid(), nullable=False),
        sa.Column("booking_date", sa.Date(), nullable=False),
        sa.Column("signed_amount", sa.String(length=40), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("evidence_sha256", sa.String(length=64), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=True),
        sa.Column("payment_uid", sa.Uuid(), nullable=True),
        sa.Column("reverses_movement_uid", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["bank_account_uid"],
            ["erp_finance.bank_account.uid"],
        ),
        sa.ForeignKeyConstraint(
            ["payment_uid"],
            ["erp_finance.payment.uid"],
        ),
        sa.ForeignKeyConstraint(
            ["reverses_movement_uid"],
            ["erp_finance.bank_movement.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("payment_uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("bank_movement", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_bank_movement_bank_account_uid"),
            ["bank_account_uid"],
            unique=False,
        )

    op.create_table(
        "bank_source_account_map",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("source_account_uid", sa.Uuid(), nullable=False),
        sa.Column("bank_account_uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["bank_account_uid"],
            ["erp_finance.bank_account.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("environment_uid", "installation_uid", "source_account_uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("bank_source_account_map", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_bank_source_account_map_bank_account_uid"),
            ["bank_account_uid"],
            unique=False,
        )

    op.create_table(
        "employee_expense_source",
        sa.Column("expense_uid", sa.Uuid(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["expense_uid"], ["erp_finance.employee_expense.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_finance",
    )
    with op.batch_alter_table("employee_expense_source", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_employee_expense_source_expense_uid"),
            ["expense_uid"],
            unique=False,
        )

    op.create_table(
        "invoice_document_change",
        sa.Column("invoice_uid", sa.Uuid(), nullable=False),
        sa.Column("document_uid", sa.Uuid(), nullable=False),
        sa.Column("invoice_version", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(length=7), nullable=False),
        sa.Column("descriptor", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "action IN ('add', 'replace', 'remove')", name="ck_finance_invoice_document_action"
        ),
        sa.ForeignKeyConstraint(["invoice_uid"], ["erp_finance.invoice.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "invoice_uid", "invoice_version", name="uq_finance_invoice_document_version"
        ),
        schema="erp_finance",
    )
    with op.batch_alter_table("invoice_document_change", schema="erp_finance") as batch_op:
        batch_op.create_index(
            "ix_finance_invoice_document_history",
            ["invoice_uid", "document_uid", "invoice_version"],
            unique=False,
        )

    op.create_table(
        "invoice_line",
        sa.Column("invoice_uid", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("quantity", sa.String(length=32), nullable=True),
        sa.Column("line_amount", sa.String(length=32), nullable=True),
        sa.Column("amount_basis", sa.String(length=5), nullable=True),
        sa.Column("unit_price", sa.String(length=32), nullable=True),
        sa.Column("discount", sa.String(length=32), nullable=False),
        sa.Column("tax_rate", sa.String(length=32), nullable=False),
        sa.Column("net_total", sa.String(length=64), nullable=False),
        sa.Column("tax_total", sa.String(length=64), nullable=False),
        sa.Column("total", sa.String(length=64), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(line_amount IS NULL AND amount_basis IS NULL AND quantity IS NOT NULL AND unit_price IS NOT NULL) OR (line_amount IS NOT NULL AND amount_basis IS NOT NULL AND amount_basis IN ('net', 'gross') AND unit_price IS NULL)",
            name="ck_finance_invoice_line_basis",
        ),
        sa.CheckConstraint("position >= 1", name="ck_finance_invoice_line_position"),
        sa.ForeignKeyConstraint(["invoice_uid"], ["erp_finance.invoice.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("invoice_uid", "position", name="uq_finance_invoice_line_position"),
        schema="erp_finance",
    )
    with op.batch_alter_table("invoice_line", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_invoice_line_invoice_uid"), ["invoice_uid"], unique=False
        )

    op.create_table(
        "journal_entry_line",
        sa.Column("entry_uid", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("account_uid", sa.Uuid(), nullable=False),
        sa.Column("account_label", sa.String(length=220), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column("party_uid", sa.Uuid(), nullable=True),
        sa.Column("source_line_uid", sa.Uuid(), nullable=True),
        sa.Column("resource", sa.String(length=16), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("currency_uid", sa.Uuid(), nullable=False),
        sa.Column("phase", sa.String(length=8), nullable=False),
        sa.Column("account_role", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("phase IN ('post','void')", name="ck_finance_posting_phase"),
        sa.ForeignKeyConstraint(
            ["account_uid"],
            ["erp_finance.ledger_account.uid"],
        ),
        sa.ForeignKeyConstraint(
            ["entry_uid"],
            ["erp_finance.journal_entry.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("entry_uid", "ordinal", name="uq_finance_entry_ordinal"),
        schema="erp_finance",
    )
    with op.batch_alter_table("journal_entry_line", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_journal_entry_line_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "bank_movement_source",
        sa.Column("movement_uid", sa.Uuid(), nullable=False),
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("installation_uid", sa.Uuid(), nullable=False),
        sa.Column("source_account_uid", sa.Uuid(), nullable=False),
        sa.Column("adapter_key", sa.String(length=64), nullable=False),
        sa.Column("identity_kind", sa.String(length=24), nullable=False),
        sa.Column("identity_key", sa.String(length=100), nullable=False),
        sa.Column("statement_uid", sa.Uuid(), nullable=True),
        sa.Column("statement_sha256", sa.String(length=64), nullable=True),
        sa.Column("row_locator", sa.Integer(), nullable=True),
        sa.Column("evidence_sha256", sa.String(length=64), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["movement_uid"],
            ["erp_finance.bank_movement.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid",
            "installation_uid",
            "source_account_uid",
            "identity_kind",
            "identity_key",
            name="uq_finance_bank_movement_identity",
        ),
        sa.UniqueConstraint(
            "environment_uid",
            "installation_uid",
            "source_account_uid",
            "statement_sha256",
            "row_locator",
        ),
        schema="erp_finance",
    )
    with op.batch_alter_table("bank_movement_source", schema="erp_finance") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_finance_bank_movement_source_movement_uid"),
            ["movement_uid"],
            unique=False,
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("bank_movement_source", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_bank_movement_source_movement_uid"))

    op.drop_table("bank_movement_source", schema="erp_finance")
    with op.batch_alter_table("journal_entry_line", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_journal_entry_line_record_uid"))

    op.drop_table("journal_entry_line", schema="erp_finance")
    with op.batch_alter_table("invoice_line", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_invoice_line_invoice_uid"))

    op.drop_table("invoice_line", schema="erp_finance")
    with op.batch_alter_table("invoice_document_change", schema="erp_finance") as batch_op:
        batch_op.drop_index("ix_finance_invoice_document_history")

    op.drop_table("invoice_document_change", schema="erp_finance")
    with op.batch_alter_table("employee_expense_source", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_employee_expense_source_expense_uid"))

    op.drop_table("employee_expense_source", schema="erp_finance")
    with op.batch_alter_table("bank_source_account_map", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_bank_source_account_map_bank_account_uid"))

    op.drop_table("bank_source_account_map", schema="erp_finance")
    with op.batch_alter_table("bank_movement", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_bank_movement_bank_account_uid"))

    op.drop_table("bank_movement", schema="erp_finance")
    with op.batch_alter_table("allocation", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_allocation_payment_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_finance_allocation_invoice_uid"))

    op.drop_table("allocation", schema="erp_finance")
    with op.batch_alter_table("payment", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_payment_state"))
        batch_op.drop_index(batch_op.f("ix_erp_finance_payment_party_uid"))

    op.drop_table("payment", schema="erp_finance")
    op.drop_table("ledger_account", schema="erp_finance")
    with op.batch_alter_table("journal_entry", schema="erp_finance") as batch_op:
        batch_op.drop_index("ix_finance_journal_period")

    op.drop_table("journal_entry", schema="erp_finance")
    with op.batch_alter_table("invoice", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_invoice_state"))
        batch_op.drop_index(batch_op.f("ix_erp_finance_invoice_party_uid"))

    op.drop_table("invoice", schema="erp_finance")
    op.drop_table("employee_expense", schema="erp_finance")
    op.drop_table("decision", schema="erp_finance")
    with op.batch_alter_table("bank_review", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_bank_review_environment_uid"))

    op.drop_table("bank_review", schema="erp_finance")
    op.drop_table("bank_intake_operation", schema="erp_finance")
    with op.batch_alter_table("bank_grant_fence", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_bank_grant_fence_environment_uid"))

    op.drop_table("bank_grant_fence", schema="erp_finance")
    op.drop_table("bank_counterparty_alias", schema="erp_finance")
    op.drop_table("bank_account", schema="erp_finance")
    with op.batch_alter_table("audit_event", schema="erp_finance") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_finance_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_finance")
    op.drop_table("accounting_settings", schema="erp_finance")
