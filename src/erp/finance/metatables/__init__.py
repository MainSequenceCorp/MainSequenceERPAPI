"""Finance-owned subledger contracts and independent SQLAlchemy metadata."""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from metatables import PlatformManagedMetaTable
from src.erp.base.metatables import OperatingCompany
from src.erp.display_names import display_label


def field(label, description, type_, *args, **kwargs):
    return mapped_column(type_, *args, info={"label": label, "description": description}, **kwargs)


class Base(DeclarativeBase):
    metadata = MetaData()


class Owned:
    __metatable_namespace__ = "erp_finance"
    __metatable_labels__ = ["erp", "finance", "subledger"]
    uid: Mapped[UUID] = field(
        "UID", "Permanent Finance-owned record identifier.", Uuid(), primary_key=True
    )


class Document:
    accounting: Mapped[dict | None] = field("Assignments", "Reviewed line accounts, tax shares and payment funding choices.", JSON(none_as_null=True))
    name: Mapped[str] = field(
        "Reference",
        "Unique operator-entered financial document reference.",
        String(64),
        unique=True,
    )
    kind: Mapped[str] = field(
        "Kind",
        "Customer receivable/inbound receipt or vendor payable/outbound payment.",
        String(16),
    )
    state: Mapped[str] = field(
        "Status", "Draft, posted or void; posted terms are immutable.", String(16), index=True
    )
    party_uid: Mapped[UUID] = field(
        "Party", "Base customer or vendor party identifier.", Uuid(), index=True
    )
    operating_company_uid: Mapped[UUID] = field(
        "Operating company", "Base operating company owning these financial amounts.", Uuid()
    )
    currency_uid: Mapped[UUID] = field(
        "Currency", "Base currency identifier; must equal company currency.", Uuid()
    )
    party_name: Mapped[str] = field(
        "Party name", "Party name captured with financial terms.", String(511)
    )
    company_name: Mapped[str] = field(
        "Company name", "Operating company name captured with terms.", String(200)
    )
    currency_code: Mapped[str] = field(
        "Currency code", "Three-letter code for all amounts.", String(3)
    )
    document_date: Mapped[date] = field(
        "Date", "Financial document date; future documents cannot post.", Date()
    )
    notes: Mapped[str] = field("Notes", "Operator-entered financial context.", String(4000))
    snapshot: Mapped[dict] = field(
        "Reference snapshot", "Base versions and currency precision at draft save.", JSON()
    )
    total: Mapped[str] = field(
        "Total", "Exact currency-rounded total as a decimal string.", String(64)
    )
    allocated: Mapped[str] = field(
        "Allocated amount",
        "Sum of active allocations, updated atomically with allocation records.",
        String(64),
    )
    version: Mapped[int] = field(
        "Version", "Positive concurrency fence for this aggregate.", BigInteger()
    )
    created_at: Mapped[datetime] = field(
        "Created at", "UTC creation time.", DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = field(
        "Updated at", "UTC last change time.", DateTime(timezone=True)
    )
    posted_at: Mapped[datetime | None] = field(
        "Posted at", "UTC posting time, null while draft.", DateTime(timezone=True)
    )
    void_reason: Mapped[str] = field(
        "Void reason", "Reason retained for draft cancellation or posted reversal.", String(1000)
    )
    created_by_uid: Mapped[UUID] = field("Created by", "Verified platform creator.", Uuid())
    updated_by_uid: Mapped[UUID] = field("Updated by", "Verified platform editor.", Uuid())

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.party_name)


def document_checks(prefix):
    return (
        CheckConstraint("state IN ('draft','posted','void')", name=f"ck_{prefix}_state"),
        CheckConstraint("kind IN ('customer','vendor')", name=f"ck_{prefix}_kind"),
        CheckConstraint("version > 0", name=f"ck_{prefix}_version"),
    )


class Invoice(Document, Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "invoice"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.invoice"
    __metatable_description__ = "One row per customer invoice or supplier bill recorded by Finance. The amounts include taxes and the share already covered by payments."
    __metatable_concept_name__ = "Invoice"
    __metatable_labels__ = ["accounting", "billing"]
    __table_args__ = (
        *document_checks("finance_invoice"),
        UniqueConstraint("source_purchase_order_uid", name="uq_finance_invoice_purchase_order"),
        CheckConstraint(
            "kind = 'vendor' OR due_date IS NOT NULL", name="ck_finance_invoice_customer_due_date"
        ),
    )
    due_date: Mapped[date | None] = field(
        "Due date",
        "Agreed payment due date, no earlier than the document date. Null means a vendor bill has no recorded due date.",
        Date(),
    )
    net_total: Mapped[str] = field(
        "Net amount", "Sum of currency-rounded line net amounts.", String(64)
    )
    tax_total: Mapped[str] = field(
        "Tax amount", "Sum of manually specified simple percentage tax amounts.", String(64)
    )
    source_order_uid: Mapped[UUID | None] = field(
        "Sales order",
        "Optional unique confirmed Sales order for one full-source invoice.",
        Uuid(),
        unique=True,
    )
    source_order_name: Mapped[str | None] = field(
        "Sales reference", "Confirmed source order reference captured on creation.", String(64)
    )

    source_purchase_order_uid: Mapped[UUID | None] = field(
        "Purchase order",
        "Optional unique confirmed Purchasing source for one full received-order vendor bill.",
        Uuid(),
    )
    invoice_file: Mapped[dict | None] = field(
        "Original invoice file",
        "Optional original supplier document linked by Artifact UID, filename, media type and SHA-256.",
        JSON(none_as_null=True),
    )


class EmployeeExpense(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "employee_expense"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.employee_expense"
    __metatable_description__ = "One row per expense claimed for an employee with a supporting supplier invoice. Finance records the printed buyer and any verified employee match."
    __metatable_concept_name__ = "Employee Expense"
    __metatable_labels__ = ["expenses", "workforce"]
    accounting: Mapped[dict | None] = field("Assignments", "Reviewed expense account choices for settlement.", JSON(none_as_null=True))
    __table_args__ = (
        CheckConstraint("state IN ('draft','reimbursable','partial','settled')", name="ck_finance_expense_state"),
        CheckConstraint("version > 0", name="ck_finance_expense_version"),
        CheckConstraint(
            "employee_uid IS NULL OR person_uid IS NOT NULL", name="ck_finance_expense_employee"
        ),
        UniqueConstraint(
            "operating_company_uid", "document_key", name="uq_finance_expense_document"
        ),
    )
    operating_company_uid: Mapped[UUID] = field(
        "Operating company", "Base operating company authorized for the import.", Uuid()
    )
    company_name: Mapped[str] = field("Company", "Captured company name.", String(200))
    supplier_name: Mapped[str | None] = field(
        "Supplier", "Supplier name printed on the invoice when available.", String(511)
    )
    supplier_uid: Mapped[UUID | None] = field(
        "Supplier UID", "Optional corroborated Base organization identity.", Uuid()
    )
    supplier_reference: Mapped[str | None] = field(
        "Invoice reference", "Supplier's printed invoice reference.", String(255)
    )
    printed_buyer: Mapped[str | None] = field(
        "Printed buyer", "Buyer as printed on the original invoice.", String(511)
    )
    person_uid: Mapped[UUID | None] = field(
        "Person", "Corroborated Base Person or null while the link is pending.", Uuid()
    )
    employee_uid: Mapped[UUID | None] = field(
        "Employee", "Corroborated People employment in the expense company.", Uuid()
    )
    person_name: Mapped[str | None] = field(
        "Person name", "Captured display name of the linked Person.", String(511)
    )
    document_date: Mapped[date | None] = field(
        "Invoice date", "Original invoice date when available.", Date()
    )
    currency_code: Mapped[str | None] = field(
        "Currency", "Original invoice currency when available.", String(3)
    )
    total: Mapped[str | None] = field(
        "Total", "Exact printed gross amount when available.", String(64)
    )
    state: Mapped[str] = field("Status", "Capture, reimbursement or settlement status.", String(16))
    settlement: Mapped[dict | None] = field(
        "Settlement", "Payer decision, open amount and immutable action receipts.", JSON(none_as_null=True)
    )
    version: Mapped[int] = field("Version", "Positive Finance record version.", BigInteger())
    original_document: Mapped[dict] = field(
        "Original invoice", "Private Artifact binding and descriptor for the original.", JSON()
    )
    document_key: Mapped[str] = field(
        "Document key", "Digest of original bytes and normalized supplier evidence.", String(64)
    )
    created_by_uid: Mapped[UUID] = field("Created by", "Authorized import actor.", Uuid())
    created_at: Mapped[datetime] = field(
        "Created at", "UTC time the draft was confirmed.", DateTime(timezone=True)
    )


class EmployeeExpenseSource(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "employee_expense_source"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.employee_expense_source"
    __metatable_description__ = "One row per email import event accepted for expense processing. Finance records which draft expense resulted, including repeated deliveries."
    __metatable_concept_name__ = "Expense Import Receipt"
    __metatable_labels__ = ["expenses", "imports"]
    expense_uid: Mapped[UUID] = field(
        "Employee expense",
        "Finance record produced by the import.",
        Uuid(),
        ForeignKey("erp_finance.employee_expense.uid", ondelete="RESTRICT"),
        index=True,
    )
    actor_uid: Mapped[UUID] = field("Actor", "Verified importing mailbox owner.", Uuid())
    source_key: Mapped[str] = field(
        "Source key", "Digest binding the event to normalized invoice evidence.", String(64)
    )


class InvoiceDocumentChange(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "invoice_document_change"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.invoice_document_change"
    __metatable_description__ = "One row per addition, replacement or removal of supporting evidence for an invoice or supplier bill. Finance retains the history of the affected document."
    __metatable_concept_name__ = "Invoice Document Change"
    __metatable_labels__ = ["billing", "documents", "audit"]
    __table_args__ = (
        CheckConstraint(
            "action IN ('add', 'replace', 'remove')", name="ck_finance_invoice_document_action"
        ),
        UniqueConstraint(
            "invoice_uid", "invoice_version", name="uq_finance_invoice_document_version"
        ),
        Index(
            "ix_finance_invoice_document_history", "invoice_uid", "document_uid", "invoice_version"
        ),
    )
    invoice_uid: Mapped[UUID] = field(
        "Invoice",
        "Invoice or supplier bill that owns this supporting document.",
        Uuid(),
        ForeignKey("erp_finance.invoice.uid", ondelete="RESTRICT"),
    )
    document_uid: Mapped[UUID] = field(
        "Document", "Stable supporting-document identity across all revisions.", Uuid()
    )
    invoice_version: Mapped[int] = field(
        "Invoice version", "Invoice version after this document action committed.", BigInteger()
    )
    action: Mapped[str] = field(
        "Action", "Addition, replacement or removal from the active document list.", String(7)
    )
    descriptor: Mapped[dict | None] = field(
        "Artifact reference",
        "Filename, type, checksum and retained Artifact identity for this revision.",
        JSON(none_as_null=True),
    )
    actor_uid: Mapped[UUID] = field("Actor", "Verified Finance user who made the change.", Uuid())
    occurred_at: Mapped[datetime] = field(
        "Changed at", "UTC instant when the change was recorded.", DateTime(timezone=True)
    )


class InvoiceLine(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "invoice_line"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.invoice_line"
    __metatable_description__ = "One row per charge on a customer invoice or supplier bill. Finance records the agreed or observed amount, discounts and tax for that line."
    __metatable_concept_name__ = "Invoice Line"
    __metatable_labels__ = ["billing", "transactions"]
    __table_args__ = (
        UniqueConstraint("invoice_uid", "position", name="uq_finance_invoice_line_position"),
        CheckConstraint("position >= 1", name="ck_finance_invoice_line_position"),
        CheckConstraint(
            "(line_amount IS NULL AND amount_basis IS NULL AND quantity IS NOT NULL AND unit_price IS NOT NULL) OR (line_amount IS NOT NULL AND amount_basis IS NOT NULL AND amount_basis IN ('net', 'gross') AND unit_price IS NULL)",
            name="ck_finance_invoice_line_basis",
        ),
    )
    invoice_uid: Mapped[UUID] = field(
        "Invoice",
        "Owning Finance invoice/bill.",
        Uuid(),
        ForeignKey("erp_finance.invoice.uid", ondelete="RESTRICT"),
        index=True,
    )
    position: Mapped[int] = field("Position", "One-based stable display order.", Integer())
    description: Mapped[str] = field(
        "Description", "Financial description of goods or services.", String(4000)
    )
    quantity: Mapped[str | None] = field("Quantity", "Observed positive quantity if known.", String(32))
    line_amount: Mapped[str | None] = field(
        "Printed amount", "Observed amount after any discount, in invoice currency.", String(32)
    )
    amount_basis: Mapped[str | None] = field(
        "Amount basis", "Net before tax or gross including tax.", String(5)
    )
    unit_price: Mapped[str | None] = field(
        "Unit price", "Nonnegative explicit price before discount and tax.", String(32)
    )
    discount: Mapped[str] = field(
        "Discount", "Percentage discount from zero through one hundred.", String(32)
    )
    tax_rate: Mapped[str] = field(
        "Tax percentage",
        "Operator-entered simple tax percentage; no rate selection or localization.",
        String(32),
    )
    net_total: Mapped[str] = field(
        "Net amount", "Line value excluding tax after any discount.", String(64)
    )
    tax_total: Mapped[str] = field(
        "Tax amount", "Tax added to net or included in a printed gross amount.", String(64)
    )
    total: Mapped[str] = field("Gross amount", "Exact sum of rounded net and tax.", String(64))
    source: Mapped[dict] = field(
        "Source snapshot", "Optional source order/line/item/unit identifiers and names.", JSON()
    )


class Payment(Document, Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "payment"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.payment"
    __metatable_description__ = "One row per customer receipt or supplier payment recorded manually by Finance. The unallocated amount shows how much remains available to apply to invoices or bills."
    __metatable_concept_name__ = "Payment"
    __metatable_labels__ = ["accounting", "payments"]
    __table_args__ = document_checks("finance_payment")
    external_reference: Mapped[str] = field(
        "External reference",
        "Bank or external evidence reference supplied by the operator.",
        String(200),
    )


class Allocation(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "allocation"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.allocation"
    __metatable_description__ = "One row per amount applied from a payment to a posted invoice or bill. Finance retains the original assignment after reversal."
    __metatable_concept_name__ = "Payment Allocation"
    __metatable_labels__ = ["billing", "payments"]
    __table_args__ = (
        CheckConstraint("state IN ('active','reversed')", name="ck_finance_allocation_state"),
    )
    invoice_uid: Mapped[UUID] = field(
        "Invoice",
        "Target Finance invoice or bill.",
        Uuid(),
        ForeignKey("erp_finance.invoice.uid", ondelete="RESTRICT"),
        index=True,
    )
    payment_uid: Mapped[UUID] = field(
        "Payment",
        "Source Finance receipt or payment.",
        Uuid(),
        ForeignKey("erp_finance.payment.uid", ondelete="RESTRICT"),
        index=True,
    )
    amount: Mapped[str] = field(
        "Amount", "Positive exact amount in the shared currency.", String(64)
    )
    state: Mapped[str] = field(
        "Status", "Active or reversed allocation; history is retained.", String(16)
    )
    created_at: Mapped[datetime] = field(
        "Created at", "UTC allocation time.", DateTime(timezone=True)
    )
    created_by_uid: Mapped[UUID] = field("Created by", "Verified allocating user.", Uuid())
    reversed_at: Mapped[datetime | None] = field(
        "Reversed at", "UTC reversal time, null while active.", DateTime(timezone=True)
    )


class Account(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "ledger_account"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.account"
    __metatable_description__ = "One row per posting account or grouping in a company's chart of accounts. Finance retains archived entries for historical reporting."
    __metatable_concept_name__ = "Ledger Account"
    __metatable_labels__ = ["accounting", "general-ledger"]
    __table_args__ = (
        UniqueConstraint("company_uid", "code", name="uq_finance_account_code"),
        CheckConstraint("category IN ('Asset','Liability','Equity','Revenue','Expense')", name="ck_finance_category"),
        CheckConstraint("version > 0", name="ck_finance_account_version"),
    )
    company_uid: Mapped[UUID] = field("Company", "Operating company owning this account.", Uuid())
    code: Mapped[str] = field("Code", "Company code including leading zeroes.", String(40))
    name: Mapped[str] = field("Name", "Human account name.", String(160))
    description: Mapped[str] = field("Description", "Guidance on choosing this account.", String(1000))
    category: Mapped[str] = field("Category", "Financial statement classification.", String(16))
    parent_uid: Mapped[UUID | None] = field("Group", "Optional active parent in this company.", Uuid(), ForeignKey("erp_finance.ledger_account.uid"))
    posting: Mapped[bool] = field("Posting", "Whether this account accepts lines.", Boolean())
    archived_at: Mapped[datetime | None] = field("Archived", "Time the account was retired.", DateTime(timezone=True))
    version: Mapped[int] = field("Version", "Optimistic concurrency fence.", BigInteger())


class AccountingSettings(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "accounting_settings"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.accounting_settings"
    __metatable_description__ = "One row per operating company's accounting policy. Finance defines its reporting currency, default accounts and the last locked accounting date."
    __metatable_concept_name__ = "Company Accounting Policy"
    __metatable_labels__ = ["accounting", "settings"]
    currency_uid: Mapped[UUID] = field("Currency", "Book currency fixed at first use.", Uuid())
    version: Mapped[int] = field("Version", "Chart and mappings revision.", BigInteger())
    defaults: Mapped[dict] = field("Defaults", "Company posting roles mapped to account identifiers.", JSON())
    funding: Mapped[dict] = field("Funding", "Bank account identifiers mapped to chart accounts.", JSON())
    locked_through: Mapped[date | None] = field("Locked through", "Last protected accounting date inclusive.", Date())


class JournalEntry(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "journal_entry"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.journal_entry"
    __metatable_description__ = "One row per accounting entry recorded for a company. Finance preserves the accounting date and the event or reversal that produced it."
    __metatable_concept_name__ = "Journal Entry"
    __metatable_labels__ = ["accounting", "general-ledger"]
    __table_args__ = (
        UniqueConstraint("resource", "record_uid", "phase", name="uq_finance_journal_origin"),
        UniqueConstraint("original_uid", name="uq_finance_journal_original"),
        Index("ix_finance_journal_period", "company_uid", "accounting_date"),
    )
    company_uid: Mapped[UUID] = field("Company", "Company whose books contain this entry.", Uuid())
    currency_uid: Mapped[UUID] = field("Currency", "Currency of every line in this entry.", Uuid())
    accounting_date: Mapped[date] = field("Accounting date", "Effective date in an open period.", Date())
    reference: Mapped[str] = field("Reference", "Human reference for the source or manual entry.", String(300))
    description: Mapped[str] = field("Description", "Purpose or reversal reason.", String(2000))
    resource: Mapped[str] = field("Resource", "Owner of the source event.", String(16))
    record_uid: Mapped[UUID] = field("Event", "Unique record or settlement event.", Uuid())
    source_uid: Mapped[UUID] = field("Source", "Underlying document, expense, movement or manual entry.", Uuid())
    source_version: Mapped[int] = field("Source version", "Originating revision or zero for historical data.", BigInteger())
    phase: Mapped[str] = field("Phase", "Original or complete reversal.", String(8))
    original_uid: Mapped[UUID | None] = field("Original", "Entry reversed in full.", Uuid(), ForeignKey("erp_finance.journal_entry.uid"))
    actor_uid: Mapped[UUID | None] = field("Actor", "Verified author, unknown for older postings.", Uuid())
    operation_uid: Mapped[UUID] = field("Operation", "Correlation with the owning business operation.", Uuid())
    occurred_at: Mapped[datetime] = field("Recorded", "UTC time of posting.", DateTime(timezone=True))


class JournalEntryLine(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "journal_entry_line"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.posting"
    __metatable_description__ = "One row per debit or credit posted to an account within a journal entry. Finance preserves its position and attribution for reconciliation."
    __metatable_concept_name__ = "Journal Entry Line"
    __metatable_labels__ = ["accounting", "general-ledger"]
    __table_args__ = (
        UniqueConstraint("entry_uid", "ordinal", name="uq_finance_entry_ordinal"),
        CheckConstraint("phase IN ('post','void')", name="ck_finance_posting_phase"),
    )
    entry_uid: Mapped[UUID] = field("Entry", "Owning journal entry.", Uuid(), ForeignKey("erp_finance.journal_entry.uid"))
    ordinal: Mapped[int] = field("Position", "One-based position within this journal.", Integer())
    account_uid: Mapped[UUID] = field("Account", "Posting account in this company.", Uuid(), ForeignKey("erp_finance.ledger_account.uid"))
    account_label: Mapped[str] = field("Account label", "Code and name at posting time.", String(220))
    description: Mapped[str] = field("Description", "Saved line explanation.", String(4000))
    party_uid: Mapped[UUID | None] = field("Party", "Optional party attribution.", Uuid())
    source_line_uid: Mapped[UUID | None] = field("Source line", "Optional immutable source line reference.", Uuid())
    resource: Mapped[str] = field("Document type", "Source of the accounting event.", String(16))
    record_uid: Mapped[UUID] = field(
        "Document", "Finance document or source stock movement identifier.", Uuid(), index=True
    )
    operating_company_uid: Mapped[UUID] = field(
        "Company", "Base company identifier copied from the document.", Uuid()
    )
    currency_uid: Mapped[UUID] = field("Currency", "Document/company currency identifier.", Uuid())
    phase: Mapped[str] = field("Phase", "Original post or reversing void entry.", String(8))
    account_role: Mapped[str] = field(
        "Account role", "Compatibility label for source-specific reads.", String(32)
    )
    amount: Mapped[str] = field(
        "Signed amount", "Exact debit-positive or credit-negative amount.", String(64)
    )
    occurred_at: Mapped[datetime] = field(
        "Posted at", "UTC entry creation time.", DateTime(timezone=True)
    )


class AuditEvent(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "audit_event"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.audit_event"
    __metatable_description__ = "One row per recorded change to a financial record. Finance retains the action, record version and affected fields."
    __metatable_concept_name__ = "Finance Record Change"
    __metatable_labels__ = ["accounting", "audit"]
    resource: Mapped[str] = field("Resource", "Owning Finance document collection.", String(16))
    record_uid: Mapped[UUID] = field("Record", "Finance document identifier.", Uuid(), index=True)
    action: Mapped[str] = field("Action", "Business operation performed.", String(32))
    version: Mapped[int] = field("Version", "Resulting aggregate version.", BigInteger())
    actor_uid: Mapped[UUID] = field("Actor", "Verified platform user.", Uuid())
    occurred_at: Mapped[datetime] = field(
        "Occurred at", "UTC change time.", DateTime(timezone=True)
    )
    fields: Mapped[list] = field(
        "Changed fields", "Field names affected without duplicating private payloads.", JSON()
    )


def bank_field(label, type_, *args, **kwargs):
    return field(label, label + " for the Finance banking reconciliation workflow.", type_, *args, **kwargs)


class BankAccount(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_account"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_account"
    __metatable_description__ = "One row per company account recognized by Finance for bank reconciliation. Several data providers can supply activity for the same account."
    __metatable_concept_name__ = "Bank Account"
    __metatable_labels__ = ["banking", "reconciliation"]
    __table_args__ = (UniqueConstraint("environment_uid", "company_uid", "fingerprint", "currency_uid"),)
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid())
    company_uid: Mapped[UUID] = bank_field(
        "Owning operating company",
        Uuid(),
        ForeignKey(OperatingCompany.__table__.c.uid, name="fk_finance_bank_account_company", ondelete="RESTRICT"),
    )
    currency_uid: Mapped[UUID] = bank_field("Base company currency", Uuid())
    fingerprint: Mapped[str] = bank_field("Keyed bank account identity", String(64))
    masked_label: Mapped[str] = bank_field("Masked bank account label", String(128))
    intake_version: Mapped[int] = bank_field("Movement and source mapping fence", BigInteger())


class BankSourceAccountMap(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_source_account_map"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_source_account_map"
    __metatable_description__ = "One row per approved match between an account reported by a connector and a company bank account. Finance maintains these matches for reconciliation."
    __metatable_concept_name__ = "Bank Account Mapping"
    __metatable_labels__ = ["banking", "identity-resolution"]
    __table_args__ = (UniqueConstraint("environment_uid", "installation_uid", "source_account_uid"),)
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid())
    installation_uid: Mapped[UUID] = bank_field("ERP-assigned installation", Uuid())
    source_account_uid: Mapped[UUID] = bank_field("Connector source account", Uuid())
    bank_account_uid: Mapped[UUID] = bank_field("Canonical bank account", Uuid(), ForeignKey(BankAccount.uid), index=True)
    version: Mapped[int] = bank_field("Reviewed mapping version", BigInteger())
    actor_uid: Mapped[UUID] = bank_field("Authorizing person", Uuid())
    created_at: Mapped[datetime] = bank_field("Mapping approval time", DateTime(timezone=True))


class BankCounterpartyAlias(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_counterparty_alias"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_counterparty_alias"
    __metatable_description__ = "One row per confirmed match between a counterparty account and a directory party. Finance applies the match within one operating company."
    __metatable_concept_name__ = "Bank Counterparty Match"
    __metatable_labels__ = ["banking", "identity-resolution"]
    __table_args__ = (UniqueConstraint("environment_uid", "company_uid", "fingerprint"),)
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid())
    company_uid: Mapped[UUID] = bank_field("Base operating company", Uuid())
    fingerprint: Mapped[str] = bank_field("Keyed counterparty account fingerprint", String(64))
    party_uid: Mapped[UUID] = bank_field("Confirmed Base party", Uuid())
    actor_uid: Mapped[UUID] = bank_field("Approving person", Uuid())
    created_at: Mapped[datetime] = bank_field("Alias approval time", DateTime(timezone=True))


class BankMovement(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_movement"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_movement"
    __metatable_description__ = "One row per booked bank transaction reviewed by Finance. Several source reports can support one movement, which may be matched to a recorded payment."
    __metatable_concept_name__ = "Bank Movement"
    __metatable_labels__ = ["banking", "reconciliation"]
    __table_args__ = (UniqueConstraint("payment_uid"),)
    bank_account_uid: Mapped[UUID] = bank_field("Canonical bank account", Uuid(), ForeignKey(BankAccount.uid), index=True)
    booking_date: Mapped[date] = bank_field("Calendar date of the bank booking", Date())
    signed_amount: Mapped[str] = bank_field("Exact signed bank amount", String(40))
    currency_code: Mapped[str] = bank_field("ISO currency of the bank booking", String(3))
    evidence: Mapped[dict] = bank_field("Accepted normalized banking evidence", JSON())
    evidence_sha256: Mapped[str] = bank_field("Accepted evidence digest", String(64))
    party_uid: Mapped[UUID | None] = bank_field("Explicitly selected Base party", Uuid())
    payment_uid: Mapped[UUID | None] = bank_field("Finance payment link", Uuid(), ForeignKey(Payment.uid))
    reverses_movement_uid: Mapped[UUID | None] = bank_field("Reviewed original bank movement", Uuid(), ForeignKey("erp_finance.bank_movement.uid"))
    state: Mapped[str] = bank_field("Needs review, unmatched, reconciled or reversal review", String(24))
    version: Mapped[int] = bank_field("Movement version", BigInteger())
    actor_uid: Mapped[UUID] = bank_field("Accepting person", Uuid())
    created_at: Mapped[datetime] = bank_field("Evidence acceptance time", DateTime(timezone=True))


class BankMovementSource(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_movement_source"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_movement_source"
    __metatable_description__ = "One row per source observation supporting a booked transaction. Finance keeps the origin of each observation when several refer to the same movement."
    __metatable_concept_name__ = "Bank Movement Observation"
    __metatable_labels__ = ["banking", "reconciliation"]
    __table_args__ = (UniqueConstraint("environment_uid", "installation_uid", "source_account_uid", "statement_sha256", "row_locator"), UniqueConstraint("environment_uid", "installation_uid", "source_account_uid", "identity_kind", "identity_key", name="uq_finance_bank_movement_identity"),)
    movement_uid: Mapped[UUID] = bank_field("Canonical movement", Uuid(), ForeignKey(BankMovement.uid), index=True)
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid())
    installation_uid: Mapped[UUID] = bank_field("ERP-assigned installation", Uuid())
    source_account_uid: Mapped[UUID] = bank_field("Connector source account", Uuid())
    adapter_key: Mapped[str] = bank_field("Source adapter provenance", String(64))
    identity_kind: Mapped[str] = bank_field("Bank movement source identity kind", String(24))
    identity_key: Mapped[str] = bank_field("Scoped bank movement identity key", String(100))
    statement_uid: Mapped[UUID | None] = bank_field("Connector statement identity", Uuid())
    statement_sha256: Mapped[str | None] = bank_field("Original statement bytes digest", String(64))
    row_locator: Mapped[int | None] = bank_field("Original one-based booking ordinal", Integer())
    evidence_sha256: Mapped[str] = bank_field("Normalized evidence digest", String(64))


class BankReview(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_review"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_review"
    __metatable_description__ = "One row per review of banking evidence prepared for a single decision. Finance records what the reviewer saw and when the review expires."
    __metatable_concept_name__ = "Bank Evidence Review"
    __metatable_labels__ = ["banking", "workflow"]
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid(), index=True)
    actor_uid: Mapped[UUID] = bank_field("Review owner", Uuid())
    context: Mapped[dict] = bank_field("Evidence and workflow scope", JSON())
    snapshot: Mapped[dict] = bank_field("Displayed Finance version fences", JSON())
    expires_at: Mapped[datetime] = bank_field("Review expiry", DateTime(timezone=True))
    used_at: Mapped[datetime | None] = bank_field("Finalized review time", DateTime(timezone=True))


class BankIntakeOperation(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_intake_operation"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_intake_operation"
    __metatable_description__ = "One row per reviewed banking action accepted by Finance. The original accounting outcome remains available if the request is repeated."
    __metatable_concept_name__ = "Bank Intake Decision"
    __metatable_labels__ = ["banking", "processing"]
    __table_args__ = (UniqueConstraint("environment_uid", "actor_uid", "request_uid"),)
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid())
    actor_uid: Mapped[UUID] = bank_field("Verified commanding person", Uuid())
    request_uid: Mapped[UUID] = bank_field("Caller request UID", Uuid())
    request_sha256: Mapped[str] = bank_field("Canonical command digest", String(64))
    result: Mapped[dict] = bank_field("Committed reconciliation result", JSON())
    created_at: Mapped[datetime] = bank_field("Command completion time", DateTime(timezone=True))


class BankGrantFence(Owned, PlatformManagedMetaTable, Base):
    __tablename__ = "bank_grant_fence"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.bank_grant_fence"
    __metatable_description__ = "One row per source authorization tracked by Finance. The current state determines whether banking evidence from that source can be accepted."
    __metatable_concept_name__ = "Banking Source Authorization State"
    __metatable_labels__ = ["banking", "access"]
    environment_uid: Mapped[UUID] = bank_field("Verified ERP Environment", Uuid(), index=True)
    installation_uid: Mapped[UUID] = bank_field("ERP-assigned installation", Uuid())
    binding_key: Mapped[str] = bank_field("Registered banking workflow key", String(128))
    binding_generation: Mapped[int] = bank_field("Registered workflow generation", BigInteger())
    connection_uid: Mapped[UUID] = bank_field("Connector file connection", Uuid())
    source_account_uid: Mapped[UUID] = bank_field("Connector source account", Uuid())
    actor_uid: Mapped[UUID] = bank_field("Grant owner", Uuid())
    generation: Mapped[int] = bank_field("File connection generation", BigInteger())
    state: Mapped[str] = bank_field("Open or closed grant", String(8))


BANK_MODELS = (
    BankAccount, BankSourceAccountMap, BankCounterpartyAlias, BankMovement,
    BankMovementSource, BankReview, BankIntakeOperation, BankGrantFence,
)


class FinanceDecision(PlatformManagedMetaTable, Base):
    __tablename__ = "decision"
    __metatable_namespace__ = "erp_finance"
    __metatable_identifier__ = "erp_finance.decision"
    __metatable_description__ = "One row per decision recorded by Finance for a specific business action. The decision history preserves the authorized scope, evidence and result."
    __metatable_concept_name__ = "Finance Decision"
    __metatable_labels__ = ["accounting", "audit"]
    __table_args__ = (
        UniqueConstraint("environment_uid", "kind", "subject_uid", "version", name="uq_finance_decision_version"),
        CheckConstraint("version > 0", name="ck_finance_decision_version"),
    )
    uid: Mapped[UUID] = field("Immutable operation UID", "Immutable operation UID for this decision.", Uuid(), primary_key=True)
    environment_uid: Mapped[UUID] = field("Verified environment", "Verified environment for this decision.", Uuid())
    subject_uid: Mapped[UUID] = field("Identity of the versioned subject", "Identity of the versioned subject for this decision.", Uuid())
    kind: Mapped[str] = field("Kind of event", "Kind of event for this decision.", String(32))
    version: Mapped[int] = field("Monotonic version per subject", "Monotonic version per subject for this decision.", BigInteger())
    actor_uid: Mapped[UUID] = field("Authenticated actor", "Authenticated actor for this decision.", Uuid())
    request_digest: Mapped[str] = field("Digest of the authorized operation", "Digest of the authorized operation for this decision.", String(64))
    decision: Mapped[dict] = field("Decision and evidence references", "Decision and evidence references for this decision.", JSON())
    occurred_at: Mapped[datetime] = field("UTC approval time", "UTC approval time for this decision.", DateTime(timezone=True))


Posting = JournalEntryLine
RESOURCES = {"invoices": Invoice, "payments": Payment}
MODELS = (
    Account,
    AccountingSettings,
    JournalEntry,
    FinanceDecision,
    Invoice,
    InvoiceLine,
    EmployeeExpense,
    EmployeeExpenseSource,
    Payment,
    Allocation,
    Posting,
    AuditEvent,
    InvoiceDocumentChange,
    *BANK_MODELS,
)


def metatable_provider_models():
    return MODELS
