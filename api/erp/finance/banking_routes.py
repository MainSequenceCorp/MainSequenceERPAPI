"""Finance HTTP surface for source mapping, review, reconciliation and close-only recovery."""

from hmac import compare_digest
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from api.erp.approval_identity import direct_approver
from mainsequence.client import User
from src.erp.base.merchant_aliases import AliasChange
from src.erp.finance.bank_charges import CONTRACT, BankCharges, grant_required
from src.erp.finance.banking import FENCE_PATH, WORKFLOW, Banking, change_fence, fence_uid
from src.erp.finance.banking_contracts import (
    BankChargeCandidates,
    BankChargeEnrollment,
    BankChargeVendorDirectory,
    CommitBankRow,
    CommitSavedMovement,
    FenceChange,
    RegisterBankCharge,
    ResolveBankRows,
    SaveCounterpartyAlias,
    SavedVendorCandidates,
    SourceMapping,
)
from src.erp.finance.errors import FinanceError
from src.erp.finance.export_contracts import ExportPage, ExportReceipt, ExportRow
from src.erp.finance.exports import Exports
from src.erp.finance.manual_proposals import ManualSettlement, PeerEligibility, SettlementDecision
from src.erp.finance.merchant_aliases import (
    MerchantAlias,
    MerchantAliases,
    change_alias,
    party_aliases,
)
from src.erp.finance.merchant_aliases import view as merchant_alias
from src.erp.finance.merchant_resolution import (
    AcceptedAssignment,
    MerchantAssignment,
    SupplierQuery,
    assign,
    supplier_read,
)
from src.erp.finance.metatables import BankGrantFence
from src.erp.finance.recurring import (
    AutomaticSettlement,
    EligibilityQuery,
    EvidenceApproval,
    LateEvidence,
    RecurringRule,
    approve,
    changes,
    evaluate,
    recurring_policy,
    reviewed_eligibility,
)
from src.erp.finance.source_evidence import BankObservation, BankReceipt, bank_observation
from src.erp.finance.statement_contracts import (
    StatementAccount,
    StatementDecision,
    StatementMapping,
    StatementPage,
    StatementReceipt,
    StatementRow,
)
from src.erp.finance.statements import Statements
from src.erp.user_preferences.admission import guard_active, lock_admission, require_integration
from src.erp.user_preferences.connector_registry import (
    banking_registration,
    cleanup_registrations,
    local_target,
)
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.identity import (
    banking_requester,
    connector_request_person,
    require_workflow_admin,
)
from src.erp.user_preferences.integrations import (
    BANKING_ADMISSION_KEY,
    BANKING_CONNECTOR,
    LOCAL_TOKEN_HEADER,
)
from src.erp.user_preferences.scope import scope_for_request
from src.erp.user_preferences.store import configured_store

ROOT = "/api/finance/v1"


def authorize_peer(request, binding, actor, *, local):
    caller = UUID(str(User.get_logged_user().uid))
    if not local:
        return binding.workload_uid == caller
    if caller != actor:
        return False
    try:
        token = local_target(binding.release_uid).token
    except UserPreferencesError:
        return False
    return bool(
        token
        and compare_digest(request.headers.get(LOCAL_TOKEN_HEADER, "").encode(), token.encode())
    )


def enrolled_finance(store, environment, charge_scope):
    """Resolve the owner of an existing grant for an authenticated Banking workload."""
    from api.erp.base.identity import capabilities_for_person
    from api.erp.finance.identity import finance_capabilities, finance_role_groups
    from src.erp.base.service import Service as Directory
    from src.erp.base.store import Store as DirectoryStore
    from src.erp.finance.dependencies import Dependencies
    from src.erp.finance.service import Service as Finance

    key = fence_uid(
        environment,
        charge_scope.binding,
        charge_scope.installation_uid,
        charge_scope.binding_generation,
        charge_scope.connection_uid,
    )
    rows = store.read(
        select(BankGrantFence.actor_uid)
        .where(
            BankGrantFence.uid == key,
            BankGrantFence.source_account_uid == charge_scope.source_account_uid,
            BankGrantFence.generation == charge_scope.grant_generation,
            BankGrantFence.state == "open",
        )
        .limit(1),
        max_rows=1,
    )
    if not rows:
        raise grant_required()
    actor = UUID(str(rows[0]["actor_uid"]))
    person = connector_request_person(actor, environment, local=False)
    if not person:
        raise grant_required()
    memberships = {str(getattr(team, "uid", team)) for team in person.organization_teams}
    capabilities = finance_capabilities(
        memberships, person.is_organization_admin is True, finance_role_groups()
    )
    directory = Directory(DirectoryStore(), actor, capabilities_for_person(person))
    return Finance(store, actor, capabilities, Dependencies(directory)), person


def banking_routes(service, store, *, local):
    router = APIRouter()

    def bank(request):
        return Banking(service(), scope_for_request(request, local=local), local=local)

    def saved_vendor(request):
        return BankCharges(service(), scope_for_request(request, local=local), local=local)

    def charge_peer(request, binding_key, charge_scope=None, *, requester_required=False):
        if binding_key != BANKING_ADMISSION_KEY:
            raise FinanceError(404, "not_found", "Unknown Banking charge workflow")
        environment = scope_for_request(request, local=local)
        policy = require_integration(environment, binding_key, local=local)
        binding = policy["connector_binding"]
        if binding.workflow_key != WORKFLOW:
            raise grant_required()
        if charge_scope and (binding.installation_uid, binding.generation) != (
            charge_scope.installation_uid,
            charge_scope.binding_generation,
        ):
            raise grant_required()
        requester = User.get_requester()
        scheduled = not local and requester is None
        if scheduled:
            if (
                requester_required
                or not charge_scope
                or not authorize_peer(request, binding, None, local=False)
            ):
                raise FinanceError(
                    403, "forbidden", "This operation requires a verified Banking requester"
                )
            finance, owner = enrolled_finance(store, environment, charge_scope)
        else:
            finance = service()
            if not authorize_peer(request, binding, finance.actor_uid, local=local):
                raise FinanceError(
                    403, "forbidden", "Only the approved Banking connector may use this operation"
                )
            owner = (
                connector_request_person(finance.actor_uid, environment, local=True)
                if local
                else banking_requester(finance.actor_uid, operation="read")
            )
        if not owner:
            raise grant_required()
        require_workflow_admin(binding, lambda: owner)
        return BankCharges(finance, environment, policy, local=local, scheduled=scheduled)

    from .transfer_routes import mount as mount_transfers

    mount_transfers(router, ROOT, saved_vendor, charge_peer, local=local)

    def statement_peer(request):
        return Statements(charge_peer(request, BANKING_ADMISSION_KEY, requester_required=True))

    @router.post(ROOT + "/intake/statements/accounts/", response_model=StatementMapping)
    def statement_account(request: Request, payload: StatementAccount):
        return statement_peer(request).register(payload)

    @router.post(ROOT + "/intake/statements/", response_model=StatementReceipt)
    def statement_row(request: Request, payload: StatementRow):
        return statement_peer(request).admit(payload)

    @router.get(ROOT + "/intake/statements/", response_model=StatementPage)
    def statement_history(
        request: Request,
        bank_account_uid: UUID,
        movement_uid: UUID | None = None,
        review: bool = False,
        page_index: int = Query(default=0, ge=0, le=100_000),
    ):
        return Statements(saved_vendor(request)).history(
            bank_account_uid, movement_uid=movement_uid, review=review, page_index=page_index
        )

    def reviewed_upload(request, owner):
        direct_approver(request, local=local, error=FinanceError)
        current = saved_vendor(request)
        policy = require_integration(current.scope, BANKING_ADMISSION_KEY, local=local)
        require_workflow_admin(
            policy["connector_binding"],
            lambda: connector_request_person(current.actor, current.scope, local=local),
        )
        return owner(current, policy)

    @router.post(ROOT + "/intake/statements/{receipt_uid}/decision/", response_model=StatementReceipt)
    def statement_decision(request: Request, receipt_uid: UUID, payload: StatementDecision):
        return reviewed_upload(request, Statements).decide(receipt_uid, payload)

    @router.post(ROOT + "/intake/exports/", response_model=ExportReceipt)
    def export_row(request: Request, payload: ExportRow):
        bank = charge_peer(request, BANKING_ADMISSION_KEY, requester_required=True)
        return Exports(bank).admit(payload)

    @router.get(ROOT + "/intake/exports/", response_model=ExportPage)
    def export_history(
        request: Request,
        bank_account_uid: UUID,
        movement_uid: UUID | None = None,
        review: bool = False,
        page_index: int = Query(default=0, ge=0, le=100_000),
    ):
        return Exports(saved_vendor(request)).history(
            bank_account_uid, movement_uid=movement_uid, review=review, page_index=page_index
        )

    @router.post(ROOT + "/intake/exports/{receipt_uid}/decision/", response_model=ExportReceipt)
    def export_decision(request: Request, receipt_uid: UUID, payload: StatementDecision):
        return reviewed_upload(request, Exports).decide(receipt_uid, payload)

    @router.get(ROOT + "/intake/")
    def discovery(
        request: Request,
        operating_company_uid: UUID | None = None,
        binding: str | None = None,
        source_account_uid: UUID | None = None,
    ):
        current = bank(request)
        current.finance.require("finance.read")
        company_details = {}
        if binding is not None or source_account_uid is not None:
            if binding is None or source_account_uid is None:
                raise FinanceError(
                    422, "source_scope", "Select the Banking binding and source account"
                )
            charges = charge_peer(request, binding, requester_required=True)
            charges.finance.require("finance.read")
            source_grants = charges.store.read(
                select(BankGrantFence.__table__)
                .where(
                    BankGrantFence.environment_uid == charges.scope,
                    BankGrantFence.installation_uid == charges.binding.installation_uid,
                    BankGrantFence.binding_key == binding,
                    BankGrantFence.binding_generation == charges.binding.generation,
                    BankGrantFence.source_account_uid == source_account_uid,
                    BankGrantFence.actor_uid == charges.actor,
                    BankGrantFence.state == "open",
                )
                .limit(100)
            )
            if not any(
                str(
                    fence_uid(
                        charges.scope,
                        binding,
                        charges.binding.installation_uid,
                        charges.binding.generation,
                        row["connection_uid"],
                    )
                )
                == row["uid"]
                for row in source_grants
            ):
                raise grant_required()
            mapping, account = charges.mapping(charges.binding.installation_uid, source_account_uid)
            if operating_company_uid is not None:
                charges.require_account_company(account, operating_company_uid)
            company_details.update(
                bank_charge_contract=CONTRACT,
                bank_account_uid=mapping["bank_account_uid"],
                mapping_version=mapping["version"],
            )
        if operating_company_uid is not None:
            company = current.finance.dependencies.get("operating-companies", operating_company_uid)
            currency = current.finance.dependencies.get("currencies", company["currency_uid"])
            company_details.update(
                currency_code=currency["code"], operating_company_uid=operating_company_uid
            )
        return {
            "contract_version": "erp.intake@v1",
            "workflow": WORKFLOW,
            **company_details,
            "actions": [
                "record_evidence",
                "link_duplicate",
                "link_existing_payment",
                "post_customer_receipt",
            ],
        }

    @router.get(ROOT + "/recurring-settlement-policy/")
    def recurring_read(request: Request, bank_account_uid: UUID, observed_party_uid: UUID):
        return recurring_policy(saved_vendor(request),bank_account_uid,observed_party_uid)

    @router.put(ROOT + "/recurring-settlement-policy/")
    def recurring_save(request: Request,payload: RecurringRule):
        direct_approver(request, local=local, error=FinanceError)
        return recurring_policy(saved_vendor(request),payload.bank_account_uid,payload.observed_party_uid,payload)

    @router.get(
        ROOT + "/bank-movements/{movement_uid}/settlement-decision/",
        response_model=SettlementDecision,
    )
    def settlement_decision(request: Request, movement_uid: UUID):
        return evaluate(saved_vendor(request), movement_uid, manual=True)

    @router.put(ROOT + "/bank-movements/{movement_uid}/settlement-evidence/")
    def settlement_evidence(request: Request,movement_uid: UUID,payload: EvidenceApproval):
        direct_approver(request, local=local, error=FinanceError)
        return approve(saved_vendor(request),movement_uid,payload)

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/recurring-evidence/",response_model=BankReceipt)
    def record_bank_source(request:Request,movement_uid:UUID,payload:BankObservation):
        return bank_observation(charge_peer(request,payload.scope.binding,payload.scope),movement_uid,payload)

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/supplier-resolution/")
    def read_supplier(request:Request,movement_uid:UUID,payload:SupplierQuery):
        return supplier_read(charge_peer(request,payload.scope.binding,payload.scope),movement_uid,payload)

    @router.put(ROOT + "/bank-movements/{movement_uid}/supplier-assignment/")
    def assign_supplier(request:Request,movement_uid:UUID,payload:MerchantAssignment):
        direct_approver(request,local=local,error=FinanceError)
        return assign(saved_vendor(request),movement_uid,payload)

    @router.post(ROOT + "/intake/reconciliation-changes/")
    def reconciliation_changes(request: Request,payload: LateEvidence):
        return changes(charge_peer(request,payload.scope.binding,payload.scope),payload)

    @router.post(
        ROOT + "/bank-movements/{movement_uid}/reconciliation/eligibility/",
        response_model=PeerEligibility,
    )
    def settlement_eligibility(request: Request,movement_uid: UUID,payload: EligibilityQuery):
        return reviewed_eligibility(charge_peer(request,payload.scope.binding,payload.scope),movement_uid,payload)

    @router.get(ROOT + "/merchant-aliases/", response_model=MerchantAliases)
    def directory_aliases(request: Request, party_uid: UUID):
        return party_aliases(saved_vendor(request), party_uid)

    @router.get(ROOT + "/bank-movements/{movement_uid}/merchant-alias/", response_model=MerchantAlias | None)
    def read_alias(request: Request, movement_uid: UUID):
        return merchant_alias(saved_vendor(request), movement_uid)

    @router.put(ROOT + "/bank-movements/{movement_uid}/merchant-alias/", response_model=MerchantAlias | None)
    def confirm_alias(request: Request, movement_uid: UUID, payload: AliasChange):
        direct_approver(request, local=local, error=FinanceError)
        return change_alias(saved_vendor(request), movement_uid, payload)

    @router.get(ROOT + "/bank-accounts/")
    def accounts(request: Request):
        return {"items": bank(request).accounts()}

    @router.post(ROOT + "/bank-accounts/source-mappings/", status_code=201)
    def save_mapping(request: Request, payload: SourceMapping):
        return bank(request).save_mapping(payload)

    @router.post(ROOT + "/intake/resolve/")
    def resolve(request: Request, payload: ResolveBankRows):
        return bank(request).resolve(payload)

    @router.post(ROOT + "/intake/commit/")
    def commit(request: Request, payload: CommitBankRow):
        return bank(request).commit(payload)

    @router.get(ROOT + "/intake/operations/{request_uid}/")
    def operation(request: Request, request_uid: UUID, binding: str | None = None):
        if binding is None:
            return bank(request).operation_result(request_uid)
        return charge_peer(request, binding, requester_required=True).recover(request_uid)

    @router.put(ROOT + "/intake/reconciliation-enrollment/")
    def reconciliation_enrollment(request: Request, payload: BankChargeEnrollment):
        return charge_peer(
            request,
            payload.scope.binding,
            payload.scope,
            requester_required=True,
        ).set_enrollment(payload)

    @router.post(ROOT + "/bank-movements/register/")
    def register_charge(request: Request, payload: RegisterBankCharge):
        return charge_peer(request, payload.binding, payload.scope).register(payload)

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/candidates/")
    def charge_candidates(request: Request, movement_uid: UUID, payload: BankChargeCandidates):
        return charge_peer(request, payload.scope.binding, payload.scope).candidates(
            movement_uid, payload
        )

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/vendor-payment/")
    def settle_charge(request: Request, movement_uid: UUID, payload: AutomaticSettlement):
        return charge_peer(request, payload.scope.binding, payload.scope).settle(
            movement_uid, payload
        )

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/vendor-directory/")
    def charge_vendor_directory(
        request: Request, movement_uid: UUID, payload: BankChargeVendorDirectory
    ):
        return charge_peer(request, payload.scope.binding, payload.scope).vendor_directory(
            movement_uid, payload
        )

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/vendor-assignment/")
    def charge_vendor_assignment(
        request: Request, movement_uid: UUID, payload: AcceptedAssignment
    ):
        return charge_peer(request, payload.scope.binding, payload.scope).vendor_assignment(
            movement_uid, payload
        )

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/vendor-candidates/")
    def saved_vendor_candidates(
        request: Request, movement_uid: UUID, payload: SavedVendorCandidates
    ):
        return saved_vendor(request).candidates(movement_uid, payload)

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/vendor-settlement/")
    def settle_saved_vendor(
        request: Request, movement_uid: UUID, payload: ManualSettlement
    ):
        direct_approver(request, local=local, error=FinanceError)
        return saved_vendor(request).settle(movement_uid, payload)

    @router.get(ROOT + "/bank-movements/")
    def movements(
        request: Request, bank_account_uid: UUID, page_index: int = Query(0, ge=0, le=100000)
    ):
        return {"items": bank(request).movements(bank_account_uid, page_index)}

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/reviews/")
    def review_saved(request: Request, movement_uid: UUID, party_uid: UUID | None = None):
        return bank(request).review_movement(movement_uid, party_uid)

    @router.post(ROOT + "/bank-movements/{movement_uid}/reconciliation/")
    def commit_saved(request: Request, movement_uid: UUID, payload: CommitSavedMovement):
        return bank(request).commit_movement(movement_uid, payload)

    @router.post(ROOT + "/bank-movements/{movement_uid}/counterparty-alias/")
    def alias(request: Request, movement_uid: UUID, payload: SaveCounterpartyAlias):
        return bank(request).alias(movement_uid, payload)

    @router.post(FENCE_PATH)
    def grant_fence(request: Request, payload: FenceChange):
        scope = scope_for_request(request, local=local)
        connector, separator, workflow = payload.binding.partition(".")
        if not connector or not separator or workflow != WORKFLOW:
            raise FinanceError(403, "wrong_workflow", "Unsupported banking grant workflow")
        if payload.action == "open":
            policy = require_integration(scope, payload.binding, local=local)
            binding = policy["connector_binding"]
            allowed = (
                binding.workflow_key == WORKFLOW
                and binding.installation_uid == payload.installation_uid
                and binding.generation == payload.binding_generation
                and authorize_peer(request, binding, payload.actor_uid, local=local)
            )
            if not allowed:
                raise FinanceError(
                    403, "forbidden", "Only the approved Banking connector may open this grant"
                )
            if not local and binding.key == BANKING_ADMISSION_KEY:
                try:
                    requester = banking_requester(payload.actor_uid, operation="configure")
                    require_workflow_admin(binding, lambda: requester)
                except UserPreferencesError as exc:
                    raise FinanceError(exc.status, exc.code, exc.message) from exc
            else:
                require_workflow_admin(
                    binding, lambda: connector_request_person(payload.actor_uid, scope, local=local)
                )
            Banking(service(), scope, local=local).mapping(
                payload.installation_uid, payload.source_account_uid
            )
            guards = guard_active(
                scope,
                ("finance",),
                store.data_source_uid,
                local=local,
                policy_version=policy["version"],
            )
        else:
            caller = UUID(str(User.get_logged_user().uid))
            preferences = configured_store(local=local)
            registration = (
                banking_registration(preferences, scope) if connector == BANKING_CONNECTOR else None
            )
            allowed = False
            if registration:
                binding, _, _ = registration
                allowed = binding.installation_uid == payload.installation_uid and authorize_peer(
                    request,
                    binding,
                    payload.actor_uid,
                    local=local,
                )
            if not allowed:
                previous = cleanup_registrations(
                    preferences,
                    scope,
                    connector,
                    payload.installation_uid,
                    workload_uid=None if local else caller,
                )
                allowed = any(
                    authorize_peer(request, binding, payload.actor_uid, local=local)
                    for binding in previous
                )
            if not allowed:
                raise FinanceError(
                    403, "forbidden", "No approved Banking connector can close this grant"
                )
            guards = [lock_admission(scope)]
        return change_fence(store, scope, payload, guards=guards, local=local)

    return router
