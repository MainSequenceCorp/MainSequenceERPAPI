"""Finance's provider-independent intake wire contracts."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from .schemas import DecimalText, Input, Version

DIGEST = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
TOKEN = Annotated[str, Field(min_length=32, max_length=4096)]
KEY = Annotated[str, Field(min_length=1, max_length=128)]


class Transaction(Input):
    booking_status: Literal["booked", "pending"]
    booking_date: date | None
    value_date: date | None = None
    signed_amount: Annotated[
        str, Field(pattern=r"^-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,12})?$", strict=True)
    ]
    currency_code: Annotated[str, Field(pattern="^[A-Z]{3}$")]
    structured_reference: str | None = Field(default=None, max_length=140)
    end_to_end_reference: str | None = Field(default=None, max_length=140)
    remittance_text: str | None = Field(default=None, max_length=1024)
    counterparty_name: str | None = Field(default=None, max_length=250)
    counterparty_fingerprint: DIGEST | None = None
    correction: Literal["reversal", "correction"] | None = None

    @model_validator(mode="after")
    def validate_amount(self):
        if not Decimal(self.signed_amount) or (
            self.booking_status == "booked" and self.booking_date is None
        ):
            raise ValueError("Invalid booked bank movement")
        return self


class ProviderTransactionIdentity(Input):
    kind: Literal["provider_transaction"]
    digest: DIGEST


class Evidence(Input):
    connection_uid: UUID
    installation_uid: UUID
    statement_uid: UUID | None = None
    generation: Version
    binding_generation: Version
    actor_uid: UUID
    source_account_uid: UUID
    operating_company_uid: UUID
    adapter_key: KEY
    statement_sha256: DIGEST | None = None
    row_locator: int | None = Field(default=None, ge=1, strict=True)
    source_identity: ProviderTransactionIdentity | None = None
    evidence_sha256: DIGEST
    transaction: Transaction

    @model_validator(mode="after")
    def complete_source_identity(self):
        file_identity = (self.statement_uid, self.statement_sha256, self.row_locator)
        if self.source_identity is None and all(value is not None for value in file_identity):
            return self
        if self.source_identity is not None and all(value is None for value in file_identity):
            return self
        raise ValueError("Require one complete bank movement identity")

    @property
    def identity(self) -> tuple[str, str]:
        if self.source_identity is not None:
            return self.source_identity.kind, self.source_identity.digest
        return "statement_row", f"{self.statement_sha256}:{self.row_locator}"


class SourceAccount(Input):
    uid: UUID
    company_uid: UUID
    adapter_key: KEY
    masked_label: str = Field(max_length=128)
    currency_code: Annotated[str, Field(pattern="^[A-Z]{3}$")]
    account_fingerprint: DIGEST
    requires_existing_account: bool = False


class SourceMapping(Input):
    binding: KEY
    source_account_uid: UUID
    bank_account_uid: UUID | None = None


class BankingConnectorAccountRequest(Input):
    actor_uid: UUID
    installation_uid: UUID
    binding_generation: Version


class BankingConnectorAccountOptions(BankingConnectorAccountRequest):
    operating_company_uid: UUID
    source_account_uid: UUID | None = None


class BankingConnectorAccountLink(BankingConnectorAccountRequest):
    source: SourceAccount
    bank_account_uid: UUID | None


class FenceChange(Input):
    binding: KEY
    action: Literal["open", "close"]
    actor_uid: UUID
    connection_uid: UUID
    installation_uid: UUID
    source_account_uid: UUID
    generation: Version
    binding_generation: Version
    operation_uid: UUID


class ResolveBankRows(Input):
    binding: KEY
    claim_tokens: list[TOKEN] = Field(min_length=1, max_length=50)
    party_uid: UUID | None = None


class ReviewedAllocation(Input):
    invoice_uid: UUID
    expected_version: Version
    amount: DecimalText


class Decision(Input):
    request_uid: UUID
    review_uid: UUID
    action: Literal[
        "record_evidence", "link_duplicate", "link_existing_payment", "post_customer_receipt"
    ]
    party_uid: UUID | None = None
    target_movement_uid: UUID | None = None
    target_payment_uid: UUID | None = None
    separate_movement_reason: str | None = Field(default=None, min_length=1, max_length=500)
    allocations: list[ReviewedAllocation] = Field(default_factory=list, max_length=25)
    reverses_movement_uid: UUID | None = None

    @model_validator(mode="after")
    def confirm_decision(self):
        if len({item.invoice_uid for item in self.allocations}) != len(self.allocations):
            raise ValueError("Each invoice can be allocated once per receipt")
        if self.action != "post_customer_receipt" and self.allocations:
            raise ValueError("Only a new receipt can create allocations")
        if (self.action == "link_duplicate") != bool(self.target_movement_uid):
            raise ValueError("Choose the reviewed duplicate movement")
        if (self.action == "link_existing_payment") != bool(self.target_payment_uid):
            raise ValueError("Choose the reviewed recorded payment")
        if self.action == "post_customer_receipt" and not self.party_uid:
            raise ValueError("Select a customer before posting a receipt")
        return self


class CommitBankRow(Decision):
    binding: KEY
    commit_claim: TOKEN
    expected_mapping_version: Version


class CommitSavedMovement(Decision):
    expected_movement_version: Version


class SaveCounterpartyAlias(Input):
    party_uid: UUID
    expected_movement_version: Version
    request_uid: UUID


class BankChargeScope(Input):
    binding: Literal["banking.finance.bank-reconciliation"]
    installation_uid: UUID
    connection_uid: UUID
    source_account_uid: UUID
    binding_generation: Version
    grant_generation: Version

    @property
    def generation(self):
        return self.grant_generation


class LinkExistingMovement(Input):
    mode: Literal["link_existing"]
    movement_uid: UUID
    expected_movement_version: Version


class RegisterDistinctMovement(Input):
    mode: Literal["register_distinct"]
    reason: str = Field(min_length=1, max_length=500)


class RegisterBankCharge(Input):
    request_uid: UUID
    binding: Literal["banking.finance.bank-reconciliation"]
    expected_mapping_version: Version
    evidence: Evidence
    duplicate_resolution: (
        Annotated[LinkExistingMovement | RegisterDistinctMovement, Field(discriminator="mode")]
        | None
    ) = None

    @property
    def scope(self):
        evidence = self.evidence
        return BankChargeScope(
            binding=self.binding,
            installation_uid=evidence.installation_uid,
            connection_uid=evidence.connection_uid,
            source_account_uid=evidence.source_account_uid,
            binding_generation=evidence.binding_generation,
            grant_generation=evidence.generation,
        )


class SavedVendorCandidates(Input):
    expected_movement_version: Version
    party_uid: UUID | None = None
    merchant_query: str | None = Field(default=None, min_length=1, max_length=250)
    cursor: str | None = Field(default=None, min_length=1, max_length=500)
    limit: int = Field(default=25, ge=1, le=50, strict=True)


class BankChargeCandidates(SavedVendorCandidates):
    scope: BankChargeScope


class CreateVendorPayment(Input):
    mode: Literal["create"]


class UseVendorPayment(Input):
    mode: Literal["use_existing"]
    payment_uid: UUID
    expected_payment_version: Version


class SettleSavedVendorMovement(Input):
    alias_uid: UUID | None = None
    expected_alias_version: Version | None = None
    request_uid: UUID
    expected_movement_version: Version
    party_uid: UUID
    payment_choice: Annotated[CreateVendorPayment | UseVendorPayment, Field(discriminator="mode")]
    allocations: list[ReviewedAllocation] = Field(max_length=25)

    @model_validator(mode="after")
    def validate_allocations(self):
        if bool(self.alias_uid) != bool(self.expected_alias_version):
            raise ValueError("Confirm the alias and its version together")
        if not self.allocations and self.payment_choice.mode == "create":
            raise ValueError("Select at least one bill for a new vendor payment")
        if len({item.invoice_uid for item in self.allocations}) != len(self.allocations):
            raise ValueError("Each bill can be allocated once per operation")
        if any(Decimal(item.amount) <= 0 for item in self.allocations):
            raise ValueError("Each allocation requires a positive amount")
        return self


class SettleBankCharge(SettleSavedVendorMovement):
    scope: BankChargeScope
    automatic: bool = Field(default=False, strict=True)


class BankChargeVendorDirectory(Input):
    scope: BankChargeScope
    expected_movement_version: Version
    action: Literal["get", "search", "create"]
    party_uid: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=511)
    page_index: int = Field(default=0, ge=0, le=100_000, strict=True)
    page_size: int = Field(default=25, ge=1, le=50, strict=True)
    request_uid: UUID | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "search" and len(self.name or "") > 250:
            raise ValueError("Vendor search is limited to 250 characters")
        if (
            self.action == "get"
            and self.party_uid
            and self.name is None
            and self.request_uid is None
        ):
            return self
        if (
            self.action in {"search", "create"}
            and self.party_uid is None
            and str(self.name or "").strip()
        ):
            if bool(self.request_uid) == (self.action == "create"):
                return self
        raise ValueError("Supply the required fields for this vendor directory action")


class BankChargeVendorAssignment(Input):
    scope: BankChargeScope
    expected_movement_version: Version
    party_uid: UUID | None = None


class BankChargeEnrollment(Input):
    scope: BankChargeScope
    mode: Literal["disabled", "register", "automatic"]
