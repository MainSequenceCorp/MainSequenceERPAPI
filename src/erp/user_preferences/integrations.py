"""ERP-owned connector workflow definitions and Settings projections."""

from dataclasses import dataclass
from importlib.resources import files
from uuid import UUID

import yaml

from src.erp.modules import REQUIRED_MODULES, module_closure

from .errors import UserPreferencesError
from .schemas import WorkflowSettings

LEGACY = yaml.safe_load(files("config.erp").joinpath("connector-compatibility.yaml").read_text(encoding="utf-8"))
CRM_IMPORT_PERMISSIONS = frozenset({"crm.read", "crm.transfer.import"})
LOCAL_TOKEN_HEADER = "X-ERP-Connector-Local-Token"
FINANCE_DRIVE = "google-workspace.finance.drive-import"
BANKING_CONNECTOR = "banking"
BANKING_WORKFLOW = "finance.bank-reconciliation"
SCOPED_WORKFLOWS = {
    "finance.accounting-review": ("finance", "Accounting review", "finance.read"),
    "finance.adjustment-submit": ("finance", "Submit adjustments", "finance.write"),
    "finance.asset-review": ("finance", "Asset history", "finance.read"),
    "people.payroll-read": ("people", "Restricted payroll processing", "people.read"),
}
BANKING_ADMISSION_KEY = f"{BANKING_CONNECTOR}.{BANKING_WORKFLOW}"
WORKSPACE_USERS_WORKFLOW = "base.workspace-users"
WORKSPACE_USERS_BINDING = f"google-workspace.{WORKSPACE_USERS_WORKFLOW}"


@dataclass(frozen=True)
class Workflow:
    key: str
    module: str
    title: str
    capability: str
    manifest_capabilities: tuple[str, ...]
    permissions: frozenset[str]
    contract: str = "erp.connector@v1"

    def binding_key(self, connector_key):
        aliases = LEGACY.get(connector_key, {}).get("workflows", {})
        return aliases.get(self.key, f"{connector_key}.{self.key}")


WORKFLOWS = {
    workflow.key: workflow for workflow in (
        *(Workflow(key, module, title, key, (key,), frozenset({permission}))
          for key, (module, title, permission) in SCOPED_WORKFLOWS.items()),
        Workflow(
            "purchasing.mail-import", "purchasing", "Import emailed purchase documents", "gmail.purchasing-import",
            ("gmail.purchasing-import",), frozenset({"purchasing.read","purchasing.write"}),
        ),
        Workflow(
            "finance.mail-import", "finance", "Import emailed bills", "gmail.erp-import",
            ("gmail.erp-import",), frozenset({"finance.read", "finance.write"}),
        ),
        Workflow(
            "finance.drive-import", "finance", "Import Drive invoices", "drive.erp-import",
            ("drive.erp-import",), frozenset({"finance.read", "finance.write"}),
        ),
        Workflow(
            BANKING_WORKFLOW, "finance", "Bank reconciliation", "banking.transactions",
            ("banking.transactions",), frozenset({"finance.read"}),
        ),
        Workflow(
            "base.people-import", "base", "Add contacts to People", "people.contacts",
            ("people.contacts",), frozenset({"base.read"}),
        ),
        Workflow(
            WORKSPACE_USERS_WORKFLOW, "base", "Import Workspace users", "workspace.directory.users",
            ("workspace.directory.users",), frozenset({"base.read", "base.write"}),
        ),
        Workflow(
            "crm.contacts-import", "crm", "Contacts import", "people.contacts",
            ("people.contacts",), CRM_IMPORT_PERMISSIONS,
        ),
        Workflow(
            "crm.calendar-import", "crm", "Calendar import", "calendar.events",
            ("calendar.events",), CRM_IMPORT_PERMISSIONS,
        ),
        Workflow(
            "crm.gmail-review-and-sync", "crm", "Email intake", "gmail.mail",
            ("gmail.correspondents", "gmail.messages"), CRM_IMPORT_PERMISSIONS,
        ),
    )
}

@dataclass(frozen=True)
class DocumentWorkflow:
    channel: str
    label: str
    legacy_source: str
    v2: bool = False


DOCUMENT_WORKFLOWS = {
    "finance.drive-import": DocumentWorkflow("cloud_storage", "Cloud storage", "drive", True),
    "finance.mail-import": DocumentWorkflow("email", "Email", "inbox"),
}


def document_workflow(binding):
    workflow = DOCUMENT_WORKFLOWS.get(binding.workflow_key)
    if not workflow or binding.workflow.binding_key(binding.connector_key) != binding.key:
        raise UserPreferencesError(404, "integration_not_found", "Unknown document source")
    return workflow


def document_label(binding):
    workflow = document_workflow(binding)
    # Product labels are approved by ERP, never supplied by an intake command.
    return {FINANCE_DRIVE: "Google Drive"}.get(binding.key, workflow.label)


def provenance_adapter(connector_key):
    return LEGACY.get(connector_key, {}).get("adapter", connector_key)


class Binding(WorkflowSettings):
    frontend_release_uid: UUID | None = None
    frontend_origin: str | None = None
    key: str
    connector_key: str
    workflow_key: str
    release_uid: UUID
    workload_uid: UUID | None
    installation_uid: UUID
    generation: int

    @property
    def workflow(self):
        return WORKFLOWS[self.workflow_key]

    @property
    def title(self):
        return self.workflow.title


def known_binding(bindings, key):
    binding = bindings.get(key)
    if binding is None:
        raise UserPreferencesError(404, "integration_not_found", "Unknown ERP integration")
    return binding


def integration_provisioned(binding, provisioned):
    return module_closure((binding.workflow.module,)) <= provisioned


def integration_overview(policy, bindings, provisioned, *, may_use, can_manage):
    active_modules = frozenset(policy["active_module_keys"]) | REQUIRED_MODULES
    active_integrations = frozenset(policy["active_integration_keys"])
    return {
        "policy_version": policy["version"],
        "registry_revision": policy["connector_registry_revision"],
        "can_manage": can_manage,
        "integrations": [
            {
                "key": binding.key,
                "title": binding.title,
                "connector_key": binding.connector_key,
                "workflow_key": binding.workflow_key,
                "module_key": binding.workflow.module,
                "capability": binding.workflow.capability,
                "provisioned": integration_provisioned(binding, provisioned),
                "active": binding.key in active_integrations,
                "admin_only": binding.admin_only,
                "placement": binding.placement,
                "binding_generation": binding.generation,
                "can_access": (
                    (not binding.admin_only or can_manage)
                    and binding.key in active_integrations
                    and module_closure((binding.workflow.module,)) <= active_modules & provisioned
                    and may_use(binding.workflow)
                ),
                "frontend": (
                    {"release_uid": binding.frontend_release_uid, "origin": binding.frontend_origin}
                    if binding.frontend_release_uid and (
                        can_manage or (
                            not binding.admin_only
                            and module_closure((binding.workflow.module,)) <= active_modules & provisioned
                            and may_use(binding.workflow)
                        )
                    ) else None
                ),
                "connector_release_uid": binding.release_uid,
            }
            for binding in bindings.values()
        ],
    }
