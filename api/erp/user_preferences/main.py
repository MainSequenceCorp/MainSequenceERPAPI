"""Authenticated User Preferences and Environment activation routes."""

import asyncio
import logging
from hmac import compare_digest
from importlib import import_module
from typing import Annotated
from uuid import UUID

from erp_mail_contracts import FINANCE_MAIL, ImportCommand, ImportResult
from erp_mail_contracts.commands import (
    WORKFLOW_CLASSES,
    FinanceMailboxCompanies,
    FinanceMailboxCompanyQuery,
)
from fastapi import Body, FastAPI, Header, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field, TypeAdapter
from starlette.concurrency import run_in_threadpool

from api.erp.base.identity import capabilities_for_person as base_capabilities
from api.erp.user_preferences.directory_contacts import DirectoryContact, add_person
from api.erp.user_preferences.workspace_users import WorkspaceImportResult, sync_workspace_user
from mainsequence.client import OrganizationEnvironment, User
from mainsequence.server.fastapi import install_request_identity
from src.agents.assistant_contracts import AssistantMetadata
from src.agents.crm.discovery import resolve_assistant
from src.erp.base.service import BaseError
from src.erp.base.service import Service as BaseService
from src.erp.base.store import Store as BaseStore
from src.erp.base.workspace_directory import (
    WorkspaceCompanies,
    WorkspaceCompanyQuery,
    WorkspaceDirectory,
    WorkspaceEnrollmentCommand,
    WorkspaceEnrollmentResult,
    WorkspaceImportCommand,
)
from src.erp.catalog_bindings import load_active_catalog
from src.erp.crm.intake.google_records import GoogleRecordCommand
from src.erp.finance.banking_contracts import (
    BankingConnectorAccountLink,
    BankingConnectorAccountOptions,
)
from src.erp.finance.delivery_contracts import DeliveryReceipt, DocumentAdmission, ReceiptQuery
from src.erp.finance.document_contracts import CONTRACT as DOCUMENT_V2
from src.erp.finance.document_contracts import (
    ConnectorReceiptV2,
    DocumentAdmissionV2,
    ReceiptQueryV2,
)
from src.erp.finance.errors import FinanceError
from src.erp.finance.source_evidence import InvoiceObservation, InvoiceReceipt
from src.erp.modules import REQUIRED_MODULES, module_closure
from src.erp.user_preferences import connector_catalog
from src.erp.user_preferences.admission import (
    guard_active,
    require_integration,
    runtime_integrations,
)
from src.erp.user_preferences.connector_registry import (
    local_target,
    publish_bindings,
    read_bindings,
)
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.evidence import Delivery, accept, pending
from src.erp.user_preferences.identity import (
    active_hosted_person,
    banking_requester,
    require_workflow_admin,
)
from src.erp.user_preferences.identity import (
    request_person as _person,
)
from src.erp.user_preferences.integrations import (
    BANKING_ADMISSION_KEY,
    FINANCE_DRIVE,
    LOCAL_TOKEN_HEADER,
    WORKSPACE_USERS_BINDING,
    WORKSPACE_USERS_WORKFLOW,
    document_workflow,
    integration_overview,
)
from src.erp.user_preferences.schemas import (
    ActivationInput,
    ActivationProposal,
    BankingCompanyInput,
    ConnectorActivationInput,
    ConnectorApprovalInput,
    ConnectorBindingInput,
    ConnectorDeploymentInput,
    IntegrationActivationInput,
    IntegrationAdmissionInput,
    PreferenceInput,
)
from src.erp.user_preferences.scope import (
    provisioned_module_keys,
    scope_for_request,
)
from src.erp.user_preferences.service import Service
from src.erp.user_preferences.store import configured_store

DocumentResponse = Annotated[DeliveryReceipt | ConnectorReceiptV2, Field(discriminator="contract")]
PREFIX = "/api/erp/v1"
logger = logging.getLogger(__name__)
assistant_metadata = TypeAdapter(AssistantMetadata)


def _reader(actor, *, local):
    def can_read(key):
        if key == "crm":
            if local:
                return True
            from src.erp.crm.platform.hosted_runtime import PlatformPolicy

            caps = PlatformPolicy.from_environment().capabilities(actor)
        else:
            identity = import_module(f"api.erp.{key}.identity")
            module_actor, caps = identity.actor_and_capabilities(local=local)
            if module_actor != actor:
                return False
        return f"{key}.read" in caps

    return can_read


def _workflow_access(actor, workflow, *, local):
    if workflow.module != "crm":
        identity = import_module(f"api.erp.{workflow.module}.identity")
        person, capabilities = identity.actor_and_capabilities(local=local)
        return actor == person and workflow.permissions <= capabilities
    if local:
        # All CRM business permissions except export apply to the locally verified person.
        return True
    from src.erp.crm.platform.hosted_runtime import PlatformPolicy

    return workflow.permissions <= PlatformPolicy.from_environment().capabilities(actor)


def _connector_actor(request, actor, scope, binding, *, local, operation):
    """Admit the actor named by the exact configured provider workload."""
    from src.erp.user_preferences.integrations import SCOPED_WORKFLOWS
    if getattr(binding, "workflow_key", None) in SCOPED_WORKFLOWS:
        raise UserPreferencesError(403, "scope_required", "Use the dedicated scoped operation.")
    workspace_users = getattr(binding, "key", None) == WORKSPACE_USERS_BINDING
    if workspace_users:
        binding = binding.model_copy(update={"admin_only": True})
    if local:
        expected = local_target(binding.release_uid).token
        supplied = request.headers.get(LOCAL_TOKEN_HEADER, "")
        if not expected or not compare_digest(expected.encode(), supplied.encode()):
            raise UserPreferencesError(403, "forbidden", "Connector authorization is required")
        person = _person(local=True)
        if str(person.uid) != str(actor):
            raise UserPreferencesError(403, "forbidden", "Connector actor is not the local person")
        require_workflow_admin(binding, lambda: person)
        return person

    caller = User.get_logged_user()
    if binding.workload_uid != UUID(str(caller.uid)):
        raise UserPreferencesError(403, "forbidden", "Connector authorization is required")
    if binding.key == BANKING_ADMISSION_KEY:
        requester = banking_requester(actor, operation=operation)
        require_workflow_admin(binding, lambda: requester)
        return requester
    from src.erp.crm.platform.hosted_runtime import PlatformPolicy

    # Directory facts are read under the settings caller's authority. The
    # connector authenticated the human and checked the requested operation.
    person = active_hosted_person(actor)
    if person is None:
        raise UserPreferencesError(403, "forbidden", "CRM import permission is required")
    organization = OrganizationEnvironment.get_by_uid(str(scope)).organization_owner_uid
    actor_org = getattr(person.organization, "uid", None)
    teams = {str(getattr(team, "uid", team)) for team in person.organization_teams}
    if binding.workflow.module == "base" and binding.workflow_key in ("base.people-import", WORKSPACE_USERS_WORKFLOW):
        required = "base.write" if workspace_users or operation == "configure" else "base.read"
        if str(actor_org) != str(organization) or required not in base_capabilities(person):
            raise UserPreferencesError(403, "forbidden", "Business Directory access is required")
        require_workflow_admin(binding, lambda: person)
        return person
    if binding.key in WORKFLOW_CLASSES and binding.key != FINANCE_MAIL:
        owner_policy = import_module(f"api.erp.{binding.workflow.module}.identity")
        if str(actor_org) != str(
            organization
        ) or not binding.workflow.permissions <= owner_policy.capabilities_for_person(person):
            raise UserPreferencesError(
                403, "forbidden", "The destination module requires write permission"
            )
        require_workflow_admin(binding, lambda: person)
        return
    if binding.workflow.module == "finance":
        from api.erp.finance.identity import finance_capabilities, finance_role_groups

        required = (
            "finance.configure"
            if operation == "configure"
            else "finance.write"
            if binding.key in (FINANCE_MAIL, FINANCE_DRIVE)
            else "finance.read"
        )
        if str(actor_org) != str(organization) or required not in finance_capabilities(
            teams, person.is_organization_admin is True, finance_role_groups()
        ):
            raise UserPreferencesError(403, "forbidden", "Finance permission is required")
        require_workflow_admin(binding, lambda: person)
        return person
    if actor_org != organization or (
        person.is_organization_admin is not True
        and not teams & PlatformPolicy.from_environment().writer_team_uids
    ):
        raise UserPreferencesError(403, "forbidden", "CRM import permission is required")
    require_workflow_admin(binding, lambda: person)
    return person


def _banking_account_peer(request, key, payload, *, local):
    from src.erp.base.service import Service as BaseService
    from src.erp.base.store import Store as BaseStore
    from src.erp.finance.banking import WORKFLOW, Banking
    from src.erp.finance.dependencies import Dependencies
    from src.erp.finance.service import Service as FinanceService
    from src.erp.finance.store import Store as FinanceStore

    if key != BANKING_ADMISSION_KEY:
        raise UserPreferencesError(404, "not_found", "Unknown Banking workflow")
    if request.query_params:
        raise UserPreferencesError(422, "invalid_query", "Bank account linking accepts no query fields")
    scope = scope_for_request(request, local=local)
    policy = require_integration(scope, key, local=local)
    binding = policy["connector_binding"]
    if binding.workflow_key != WORKFLOW:
        raise UserPreferencesError(404, "not_found", "Unknown Banking workflow")
    _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="configure")
    if (binding.installation_uid, binding.generation) != (payload.installation_uid, payload.binding_generation):
        raise UserPreferencesError(409, "binding_changed", "The Banking connection settings changed")
    base = BaseService(BaseStore(local_only=local), payload.actor_uid, {"base.read"})
    finance = FinanceService(
        FinanceStore(local_only=local), payload.actor_uid, {"finance.configure"}, Dependencies(base)
    )
    return Banking(finance, scope, local=local), policy


def ready_modules(store, *, local, candidates=None):
    """Check approved module schema/provider bindings against the policy source."""
    provisioned = provisioned_module_keys()
    keys = provisioned if candidates is None else provisioned & candidates
    expected = {}
    for key in sorted(keys):
        models = import_module(f"src.erp.{key}.metatables").MODELS
        expected[key] = models.values() if isinstance(models, dict) else models
    policy_source = str(store.data_source_uid)
    catalog = load_active_catalog(
        (model for models in expected.values() for model in models), source_uid=policy_source
    )
    ready = set()
    for key in expected:
        try:
            if key == "crm":
                from src.erp.crm.platform.catalog import CatalogRegistry

                registry = CatalogRegistry(catalog=catalog)
                registry.validate()
                registry.validate_settings()
                source = registry.data_source_uid
            else:
                module = import_module(f"src.erp.{key}.store")
                source = module.Store(local_only=local, catalog=catalog).data_source_uid
            if str(source) == policy_source:
                ready.add(key)
        except Exception as error:
            logger.info("ERP module %s is unready (%s)", key, type(error).__name__)
    return frozenset(ready)


def service_for(request, *, local, person=None):
    person = _person(local=local) if person is None else person
    return Service(
        configured_store(local=local),
        scope_for_request(request, local=local),
        UUID(str(person.uid)),
        can_manage=person.is_organization_admin is True,
    )


def module_overview(current, *, local, policy=None):
    can_read = _reader(current.actor, local=local)

    def readable(key):
        try:
            return can_read(key)
        except Exception as error:
            logger.info("ERP module %s permission is unavailable (%s)", key, type(error).__name__)
            return False

    return current.overview(
        current.policy() if policy is None else policy,
        ready_modules(current.store, local=local),
        readable,
    )


def _bootstrap_for(request, *, local):
    person = _person(local=local)
    current = service_for(request, local=local, person=person)
    name = " ".join(filter(None, (
        getattr(person, "first_name", None), getattr(person, "last_name", None),
    ))) or getattr(person, "username", None)
    return {
        **module_overview(current, local=local),
        "organization_environment_uid": current.scope,
        "preferences": current.preferences(),
        "can_manage": current.can_manage,
        "current_user": {"uid": current.actor, "display_name": name},
    }


def _json_error(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(*, local=False, install_identity=True):
    app = FastAPI(title="ERP User Preferences", version="0.1.0")

    def service(request):
        # These are singleton endpoints. In particular, a user cannot supply a
        # person/Environment selector as a query parameter.
        if request.query_params:
            raise UserPreferencesError(
                422, "invalid_query", "These settings accept no query fields"
            )
        return service_for(request, local=local)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        if request.url.path.endswith(("/recurring-evidence/", "/document-admission/", "/document-receipts/")):
            return JSONResponse({"error":{"code":"invalid_evidence","message":"Verify evidence fields and versions"}},status_code=422)
        if request.url.path.endswith(("/mail-import/", "/workspace-directory-users/")):
            # A model-level error can embed the entire submitted source in its input.
            details = [
                {key: item[key] for key in ("type", "loc", "msg")}
                for item in error.errors()
            ]
            return JSONResponse({"detail": details}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(UserPreferencesError)
    async def domain_error(_request, error):
        if error.proof_reason and error.status == 409 and error.code in {"receipt_conflict", "supplier_conflict"}:
            return JSONResponse({"error": {
                "code": error.code, "message": error.message, "reason": error.proof_reason,
            }}, status_code=error.status)
        return _json_error(error.status, error.code, error.message)

    @app.exception_handler(Exception)
    async def unexpected(_request, error):
        logger.exception("User Preferences could not evaluate settings", exc_info=error)
        return _json_error(503, "module_policy_unavailable", "ERP module settings are unavailable")

    @app.get("/healthz")
    def health():
        return {"status": "running", "service": "user_preferences"}

    @app.get(PREFIX + "/bootstrap/")
    async def bootstrap(request: Request):
        if request.query_params:
            raise UserPreferencesError(
                422, "invalid_query", "These settings accept no query fields"
            )
        document = await run_in_threadpool(_bootstrap_for, request, local=local)
        try:
            assistant = await asyncio.wait_for(
                resolve_assistant(
                    getattr(app.state, "crm_local_tau_origin", None), allow_platform=not local
                ),
                timeout=2.0,
            )
        except (TimeoutError, RuntimeError):
            assistant = {"enabled": False, "runtime": None, "agent_uid": None, "environment_uid": None}
        assistant["display_name"] = "ERP assistant"
        document["assistant"] = assistant_metadata.validate_python(assistant).model_dump(mode="json")
        return document

    @app.get(PREFIX + "/user-preferences/")
    def preferences(request: Request):
        return service(request).preferences()

    @app.put(PREFIX + "/user-preferences/")
    def save_preferences(request: Request, payload: PreferenceInput):
        return service(request).save_preferences(payload)

    @app.get(PREFIX + "/modules/")
    def modules(request: Request):
        current = service(request)
        current.require_manager()
        return current.administrator_overview(
            current.administrator_policy(),
            ready_modules(current.store, local=local),
            _reader(current.actor, local=local),
        )

    @app.post(PREFIX + "/modules/preflight/")
    def preflight(request: Request, payload: ActivationProposal):
        current = service(request)
        current.require_manager()
        return current.preflight(payload, ready_modules(current.store, local=local))

    @app.put(PREFIX + "/modules/")
    def save_modules(request: Request, payload: ActivationInput):
        current = service(request)
        current.require_manager()
        ready = ready_modules(current.store, local=local)
        return current.administrator_overview(
            current.save_activation(payload, ready), ready, _reader(current.actor, local=local)
        )

    def overview(current, policy, bindings):
        return integration_overview(
            policy,
            bindings,
            provisioned_module_keys(),
            may_use=lambda workflow: _workflow_access(current.actor, workflow, local=local),
            can_manage=current.can_manage,
        )

    @app.get(PREFIX + "/integrations/")
    def integrations(request: Request):
        current = service(request)
        return overview(current, *runtime_integrations(current.store, current.scope, current.integration_policy()))

    @app.get(PREFIX + "/intake/{module}/")
    def pending_evidence(request: Request, module: str):
        current = service(request)
        policy, bindings = runtime_integrations(current.store, current.scope, current.integration_policy())
        permitted = {item["key"] for item in overview(current, policy, bindings)["integrations"] if item["can_access"]}
        items = []
        for key, binding in bindings.items():
            if key in permitted and binding.workflow.module == module:
                items.extend({**row, "binding": key, "workflow": binding.workflow_key}
                             for row in pending(current.scope, binding, current.actor, local=local))
        return {"items": items}

    @app.get(PREFIX + "/connector-registry/")
    def registry(request: Request):
        current = service(request)
        current.require_manager()
        policy = current.integration_policy()
        revision = policy["connector_registry_revision"]
        bindings = read_bindings(current.store, current.scope, revision)
        return {"revision": revision, "bindings": list(bindings.values())}

    @app.put(PREFIX + "/connector-bindings/{key}/")
    def save_connector_bindings(request: Request, key: str, payload: ConnectorBindingInput):
        current = service(request)
        current.require_manager()
        installation = connector_catalog.require_installation(current.store, current.scope, key)
        revision = publish_bindings(current, key, installation, payload, local=local)
        return {"revision": revision}

    @app.get(PREFIX + "/connector-catalog/")
    def connector_catalog_overview(request: Request):
        current = service(request)
        policy = current.integration_policy()
        if current.can_manage:
            return connector_catalog.catalog(current, policy, may_access=lambda _key: True, local=local)
        active_modules = (frozenset(policy["active_module_keys"]) | REQUIRED_MODULES) & provisioned_module_keys()
        _, bindings = runtime_integrations(current.store, current.scope, policy)
        bound = {binding.connector_key for binding in bindings.values()}
        permitted = {
            binding.connector_key for binding in bindings.values()
            if not binding.admin_only and module_closure((binding.workflow.module,)) <= active_modules
            and _workflow_access(current.actor, binding.workflow, local=local)
        }
        # Catalog-only connectors use Environment-wide access at the ERP layer.
        return connector_catalog.catalog(
            current, policy, may_access=lambda key: key not in bound or key in permitted, local=local,
        )

    @app.put(PREFIX + "/connector-catalog/{key}/approval/")
    def approve_connector(request: Request, key: str, payload: ConnectorApprovalInput):
        return connector_catalog.approve(service(request), key, payload, local=local)

    @app.put(PREFIX + "/connector-catalog/{key}/activation/")
    def activate_connector(request: Request, key: str, payload: ConnectorActivationInput):
        return connector_catalog.activate(service(request), key, payload, local=local)

    def catalog_publisher(request, *, allow_job_run=False):
        accepted = {"job_run_uid"} if allow_job_run else set()
        if request.query_params.keys() - accepted or len(request.query_params.getlist("job_run_uid")) > 1:
            raise UserPreferencesError(422, "invalid_query", "Connector publications accept no query fields")
        if local:
            current = service(request)
            current.require_manager()
            return current.store, current.scope, current.actor
        if User.get_requester() is not None:
            raise UserPreferencesError(403, "connector_publisher_required", "Connector publication requires a direct workload caller")
        scope = scope_for_request(request, local=False)
        actor = UUID(str(User.get_logged_user().uid))
        return configured_store(), scope, actor

    @app.get(PREFIX + "/connector-catalog/{key}/deployment/")
    def connector_deployment_version(request: Request, key: str, job_run_uid: UUID | None = None):
        store, scope, actor = catalog_publisher(request, allow_job_run=not local)
        installation = connector_catalog.authorize_publisher(
            store, scope, key, actor, local=local,
        )
        return {"version": installation["version"]}

    @app.put(PREFIX + "/connector-catalog/{key}/deployment/")
    def publish_connector_deployment(request: Request, key: str, payload: ConnectorDeploymentInput):
        store, scope, actor = catalog_publisher(request)
        return connector_catalog.register(store, scope, key, actor, payload, local=local)

    @app.put(PREFIX + "/integrations/{key}/")
    def save_integration(request: Request, key: str, payload: IntegrationActivationInput):
        current = service(request)
        policy = current.save_integration(key, payload, provisioned_module_keys())
        return overview(current, *runtime_integrations(current.store, current.scope, policy))

    @app.post(PREFIX + "/integrations/{key}/admission/")
    def connector_admission(
        request: Request, key: str, payload: IntegrationAdmissionInput,
        x_erp_document_contracts: str | None = Header(default=None),
        x_erp_operating_company_uid: UUID | None = Header(default=None),
    ):
        if request.query_params:
            raise UserPreferencesError(422, "invalid_query", "Admission accepts no query fields")
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        binding = policy["connector_binding"]
        person = _connector_actor(
            request, payload.actor_uid, scope, binding, local=local, operation=payload.operation
        )
        extra = {}
        if x_erp_operating_company_uid is not None:
            from api.erp.user_preferences.mail_import import active_company

            if (
                key != FINANCE_DRIVE
                or payload.operation != "read"
                or len(request.headers.getlist("x-erp-operating-company-uid")) != 1
            ):
                raise UserPreferencesError(
                    422, "invalid_company_probe", "Use one selected company for Drive reads"
                )
            document_workflow(binding)
            extra["operating_company_uid"] = active_company(
                payload.actor_uid, person, scope, policy["version"],
                x_erp_operating_company_uid, local=local,
            )
        if x_erp_document_contracts == "1" and payload.operation == "read":
            from src.erp.finance.delivery_contracts import CONTRACT as V1
            from src.erp.finance.document_media import MEDIA
            from src.erp.user_preferences.integrations import DOCUMENT_WORKFLOWS

            if binding.workflow_key in DOCUMENT_WORKFLOWS:
                workflow = document_workflow(binding)
                extra["document_contracts"] = [V1]
                if local and workflow.v2:
                    extra["document_contracts"].append(DOCUMENT_V2)
                    extra["document_media_types"] = list(MEDIA)
        return {
            **extra,
            "policy_version": policy["version"],
            "binding": key,
            "binding_generation": binding.generation,
            "environment_uid": scope,
            "installation_uid": binding.installation_uid,
        }


    @app.post(PREFIX + "/integrations/{key}/directory-person/")
    def google_directory_person(request: Request, key: str, payload: DirectoryContact):
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        binding = policy["connector_binding"]
        if binding.workflow_key != "base.people-import":
            raise UserPreferencesError(404, "unknown_workflow", "People import is unavailable")
        person = _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="configure")
        return add_person(payload, binding, person, scope, policy["version"], local=local)

    workspace_directory_prefix = PREFIX + f"/integrations/{WORKSPACE_USERS_BINDING}"

    def workspace_directory(request, payload):
        if request.query_params:
            raise UserPreferencesError(422, "invalid_query", "Workspace Users commands accept no query fields")
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, WORKSPACE_USERS_BINDING, local=local)
        binding = policy["connector_binding"]
        if binding.workflow_key != WORKSPACE_USERS_WORKFLOW:
            raise UserPreferencesError(404, "unknown_workflow", "Workspace Users is unavailable")
        person = _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="configure")
        if (payload.installation_uid, payload.binding_generation) != (binding.installation_uid, binding.generation):
            raise UserPreferencesError(409, "binding_changed", "Reload the Workspace Users configuration")
        directory = BaseService(BaseStore(local_only=local), payload.actor_uid, base_capabilities(person, local=local))

        def guards():
            return guard_active(
                scope, ("base",), directory.store.data_source_uid,
                local=local, policy_version=policy["version"],
            )

        return WorkspaceDirectory(directory, scope, guards), person, policy["version"]

    def workspace_result(request, payload, operation):
        try:
            workspace, _, _ = workspace_directory(request, payload)
            return operation(workspace, payload)
        except BaseError as exc:
            raise UserPreferencesError(exc.status, exc.code, exc.message) from exc

    @app.post(workspace_directory_prefix + "/workspace-directory-companies/", response_model=WorkspaceCompanies)
    def workspace_companies(request: Request, payload: WorkspaceCompanyQuery):
        return workspace_result(request, payload, WorkspaceDirectory.companies)

    @app.post(workspace_directory_prefix + "/workspace-directory-enrollment/", response_model=WorkspaceEnrollmentResult)
    def workspace_enrollment(request: Request, payload: WorkspaceEnrollmentCommand):
        return workspace_result(request, payload, WorkspaceDirectory.configure)

    @app.post(workspace_directory_prefix + "/workspace-directory-users/", response_model=WorkspaceImportResult)
    def workspace_user(request: Request, payload: WorkspaceImportCommand):
        workspace, person, version = workspace_directory(request, payload)
        try:
            return sync_workspace_user(workspace, payload, person, version, local=local)
        except BaseError as exc:
            raise UserPreferencesError(exc.status, exc.code, exc.message) from exc

    @app.post(PREFIX + "/integrations/{key}/record-import/")
    def google_record_import(request: Request, key: str, payload: GoogleRecordCommand):
        from api.erp.crm.service_adapter import invoke
        from src.erp.crm.intake.google_records import BINDINGS, run
        from src.erp.crm.platform.hosted_runtime import PlatformDirectory, PlatformPolicy
        from src.erp.crm.platform.local_runtime import LocalSdkUserDirectory, LocalSdkUserPolicy
        from src.erp.crm.services.operations import CRMContext
        from src.erp.module_access import admission, admission_for

        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        binding = policy["connector_binding"]
        if (key != BINDINGS[payload.kind] or binding.connector_key != "google-workspace"
                or binding.workflow.module != "crm"):
            raise UserPreferencesError(404, "unknown_binding", "Unknown Google CRM import")
        person = _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="read")
        if (payload.grant.installation_uid, payload.binding_generation) != (binding.installation_uid, binding.generation):
            raise UserPreferencesError(409, "binding_changed", "The connector installation changed")
        if local:
            permissions, directory = LocalSdkUserPolicy(payload.actor_uid), LocalSdkUserDirectory(person)
        else:
            permissions = PlatformPolicy.from_environment().for_verified_person(person)
            directory = PlatformDirectory()
        current = admission_for(scope, local=local, policy=policy, provisioned=provisioned_module_keys())
        token = admission.set(current)
        try:
            ctx = CRMContext(actor_uid=payload.actor_uid, policy=permissions, directory=directory)
            return invoke(lambda: run(payload, binding, scope, ctx, local=local))
        finally:
            admission.reset(token)

    @app.post(PREFIX + f"/integrations/{FINANCE_MAIL}/recurring-evidence/",response_model=InvoiceReceipt)
    def source_receipt(request: Request, payload:InvoiceObservation):
        from api.erp.user_preferences.mail_import import dispatch
        scope=scope_for_request(request,local=local)
        policy=require_integration(scope,FINANCE_MAIL,local=local)
        binding=policy["connector_binding"]
        _connector_actor(request,payload.actor_uid,scope,binding,local=local,operation="read")
        if (binding.workflow_key,binding.installation_uid,binding.generation)!=("finance.mail-import",payload.installation_uid,payload.binding_generation):
            raise UserPreferencesError(409,"stale_binding","The mail binding changed")
        person=_person(local=True) if local else active_hosted_person(payload.actor_uid)
        if not person or str(person.uid)!=str(payload.actor_uid):
            raise UserPreferencesError(403,"forbidden","Verified actor required")
        return dispatch(FINANCE_MAIL,payload,person,scope,policy["version"],local=local)

    def document_person(request, key, payload):
        if request.query_params:
            raise UserPreferencesError(422, "invalid_query", "Document intake accepts no query fields")
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        binding = policy["connector_binding"]
        workflow = document_workflow(binding)
        person = _connector_actor(
            request, payload.actor_uid, scope, binding, local=local, operation="read"
        )
        if isinstance(payload, ReceiptQueryV2):
            # Hosted delegation and production legacy indexing are separate rollout gates.
            if not local or not workflow.v2 or getattr(payload, "source_channel", workflow.channel) != workflow.channel:
                raise UserPreferencesError(403, "document_denied", "This document workflow is unavailable")
        elif getattr(payload, "source", workflow.legacy_source) != workflow.legacy_source:
            raise UserPreferencesError(404, "integration_not_found", "Unknown document source")
        if (binding.key, binding.installation_uid, binding.generation) != (
            key, payload.installation_uid, payload.binding_generation
        ):
            raise UserPreferencesError(409, "stale_binding", "The document source changed")
        if not person or str(person.uid) != str(payload.actor_uid):
            raise UserPreferencesError(403, "forbidden", "Document intake requires an enrolled person")
        return person, scope, policy["version"], binding

    def document_command(request, key, payload):
        from api.erp.user_preferences.mail_import import dispatch

        person, scope, version, binding = document_person(request, key, payload)
        return dispatch(key, payload, person, scope, version, local=local, document_binding=binding)

    @app.post(PREFIX + "/integrations/{key}/document-admission/", response_model=DocumentResponse)
    def document_admission(request: Request, key: str, payload: DocumentAdmission | DocumentAdmissionV2 = Body(discriminator="contract")):
        return document_command(request, key, payload)

    @app.post(PREFIX + "/integrations/{key}/document-receipts/", response_model=DocumentResponse)
    def document_receipt(request: Request, key: str, payload: ReceiptQuery | ReceiptQueryV2 = Body(discriminator="contract")):
        return document_command(request, key, payload)

    @app.post(PREFIX + "/integrations/{key}/mail-import/", response_model=ImportResult, response_model_exclude_none=True)
    def import_mail_event(
        request: Request,
        key: str,
        payload: ImportCommand,
        review_origin: str | None = Header(
            default=None,
            alias="X-ERP-Mail-Review-Origin",
            max_length=64,
            description="system_recheck identifies a cited machine retry without accounting answers",
        ),
    ):
        from api.erp.user_preferences.mail_import import dispatch

        if key not in WORKFLOW_CLASSES or payload.assertion.classification not in WORKFLOW_CLASSES[key][payload.stream]:
            raise UserPreferencesError(404, "integration_not_found", "Unknown email import binding")
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        binding = policy["connector_binding"]
        _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="read")
        if (binding.workflow_key, binding.installation_uid, binding.generation) != (
            key.removeprefix("google-workspace."),
            payload.installation_uid,
            payload.binding_generation,
        ):
            raise UserPreferencesError(409, "stale_binding", "The email import binding changed")
        person = _person(local=True) if local else active_hosted_person(payload.actor_uid)
        if not person or str(person.uid) != str(payload.actor_uid):
            raise UserPreferencesError(
                403, "forbidden", "Email import requires the enrolled person"
            )
        return dispatch(
            key, payload, person, scope, policy["version"], local=local, review_origin=review_origin,
        )

    @app.post(PREFIX + f"/integrations/{FINANCE_MAIL}/operating-companies/", response_model=FinanceMailboxCompanies)
    def finance_mailbox_companies(request: Request, payload: FinanceMailboxCompanyQuery):
        return document_companies(request, FINANCE_MAIL, payload)

    @app.post(PREFIX + f"/integrations/{FINANCE_DRIVE}/operating-companies/", response_model=FinanceMailboxCompanies)
    def finance_drive_companies(request: Request, payload: FinanceMailboxCompanyQuery):
        return document_companies(request, FINANCE_DRIVE, payload)

    def document_companies(request, key, payload):
        from api.erp.user_preferences.mail_import import companies

        person, scope, version, _ = document_person(request, key, payload)
        return companies(payload.actor_uid, person, scope, version, local=local)

    @app.post(PREFIX + "/integrations/{key}/operating-companies/")
    def connector_operating_companies(request: Request, key: str, payload: BankingCompanyInput):
        from src.erp.base.service import Service as BaseService
        from src.erp.base.store import Store as BaseStore
        from src.erp.finance.banking import WORKFLOW

        scope = scope_for_request(request, local=local)
        binding = require_integration(scope, key, local=local)["connector_binding"]
        if binding.workflow_key != WORKFLOW:
            raise UserPreferencesError(404, "not_found", "Unknown Banking workflow")
        _connector_actor(request, payload.actor_uid, scope, binding, local=local, operation="configure")
        base = BaseService(BaseStore(local_only=local), payload.actor_uid, {"base.read"})
        if payload.operating_company_uid is not None:
            try:
                company = base.get("operating-companies", payload.operating_company_uid)
            except BaseError as exc:
                raise UserPreferencesError(exc.status, exc.code, exc.message) from exc
            if company["archived_at"] is not None:
                raise UserPreferencesError(422, "inactive_company", "Choose an active operating company")
            return {"uid": company["uid"], "name": company["name"]}
        page = base.collection("operating-companies", page_index=payload.page_index, page_size=100)
        return {
            "items": [{"uid": company["uid"], "name": company["name"]} for company in page["items"]],
            "pageInfo": page["pageInfo"],
        }

    @app.post(PREFIX + "/integrations/{key}/bank-account-options/")
    def connector_bank_account_options(request: Request, key: str, payload: BankingConnectorAccountOptions):
        bank, _ = _banking_account_peer(request, key, payload, local=local)
        try:
            return bank.account_link_options(
                payload.operating_company_uid, payload.installation_uid, payload.source_account_uid
            )
        except (BaseError, FinanceError) as exc:
            raise UserPreferencesError(exc.status, exc.code, exc.message) from exc

    @app.post(PREFIX + "/integrations/{key}/bank-account-link/")
    def connector_bank_account_link(request: Request, key: str, payload: BankingConnectorAccountLink):
        bank, policy = _banking_account_peer(request, key, payload, local=local)
        guards = guard_active(
            bank.scope, ("finance",), bank.store.data_source_uid, local=local, policy_version=policy["version"]
        )
        try:
            return bank.save_source_mapping(
                payload.source, payload.installation_uid, payload.bank_account_uid, guards=guards
            )
        except (BaseError, FinanceError) as exc:
            raise UserPreferencesError(exc.status, exc.code, exc.message) from exc

    @app.post(PREFIX + "/integrations/{key}/evidence/")
    def receive_evidence(request: Request, key: str, payload: Delivery):
        scope = scope_for_request(request, local=local)
        policy = require_integration(scope, key, local=local)
        operation = "configure" if any(item.purpose == "source" for item in payload.items) else "read"
        _connector_actor(request, payload.actor_uid, scope, policy["connector_binding"], local=local, operation=operation)
        if policy["connector_binding"].connector_key == "google-workspace" and policy["connector_binding"].workflow.module == "crm":
            raise UserPreferencesError(410, "review_moved", "Review this record in Google Workspace.")
        return accept(scope, policy, payload, local=local)

    if install_identity:
        install_request_identity(app)
    return app


app = create_app()
