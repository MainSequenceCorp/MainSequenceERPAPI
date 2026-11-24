from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from api.erp.user_preferences import main as settings
from src.erp.finance.banking import WORKFLOW, Banking
from src.erp.finance.errors import FinanceError
from src.erp.finance.store import Store
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER

BINDING = f"banking.{WORKFLOW}"
PREFIX = "/api/erp/v1/integrations"


@pytest.fixture
def admitted_peer(monkeypatch):
    actor, scope, installation, release = (uuid4() for _ in range(4))
    binding = SimpleNamespace(
        workflow_key=WORKFLOW, admin_only=True, release_uid=release, installation_uid=installation, generation=2,
    )
    monkeypatch.setattr(settings, "scope_for_request", lambda request, local: scope)
    monkeypatch.setattr(settings, "require_integration", lambda scope, key, local: {
        "version": 3, "connector_binding": binding,
    })
    monkeypatch.setattr(settings, "_person", lambda local: SimpleNamespace(uid=actor, is_organization_admin=True))
    monkeypatch.setattr(settings, "local_target", lambda release_uid: SimpleNamespace(token="fixture-peer-token"))
    body = {"actor_uid": str(actor), "installation_uid": str(installation), "binding_generation": binding.generation}
    headers = {LOCAL_TOKEN_HEADER: "fixture-peer-token"}
    with TestClient(settings.create_app(local=True, install_identity=False)) as client:
        yield client, body, headers, scope


def test_banking_options_require_the_current_workflow_and_verified_actor(admitted_peer, monkeypatch):
    client, peer, headers, _ = admitted_peer
    company, source, finance_account = (uuid4() for _ in range(3))
    path = f"{PREFIX}/{BINDING}/bank-account-options/"
    body = {**peer, "operating_company_uid": str(company), "source_account_uid": str(source)}
    result = {
        "items": [{"uid": str(finance_account), "display_name": "Operating account"}],
        "currency_code": "EUR",
        "linked_account_uid": str(finance_account),
    }
    choices = Mock(return_value=result)
    monkeypatch.setattr(Banking, "account_link_options", choices)

    assert client.post(path, json=body).status_code == 403
    assert client.post(path, json={**body, "actor_uid": str(uuid4())}, headers=headers).status_code == 403
    assert client.post(path, json={**body, "binding_generation": 1}, headers=headers).status_code == 409
    other = f"{PREFIX}/other.{WORKFLOW}/bank-account-options/"
    assert client.post(other, json=body, headers=headers).status_code == 404
    choices.assert_not_called()
    response = client.post(path, json=body, headers=headers)
    assert response.status_code == 200
    assert response.json() == result
    choices.assert_called_once_with(company, UUID(peer["installation_uid"]), source)


def test_banking_link_requires_explicit_choice_and_pins_policy(admitted_peer, monkeypatch):
    client, peer, headers, scope = admitted_peer
    source, company, data_source, mapping, finance_account = (uuid4() for _ in range(5))
    path = f"{PREFIX}/{BINDING}/bank-account-link/"
    controls = [object()]
    guard = Mock(return_value=controls)
    monkeypatch.setattr(settings, "guard_active", guard)
    monkeypatch.setattr(Store, "data_source_uid", data_source)
    result = {"mapping_uid": str(mapping), "bank_account_uid": str(finance_account), "version": 1}
    save = Mock(return_value=result)
    monkeypatch.setattr(Banking, "save_source_mapping", save)
    body = {**peer, "source": {
        "uid": str(source), "company_uid": str(company), "adapter_key": "provider_fixture",
        "masked_label": "Bank account •••• 1234", "currency_code": "EUR", "account_fingerprint": "a" * 64,
    }}

    assert client.post(path, json=body, headers=headers).status_code == 422
    assert client.post(path, json={**body, "bank_account_uid": None}, headers={}).status_code == 403
    assert client.post(path, json={**body, "installation_uid": str(uuid4()), "bank_account_uid": None}, headers=headers).status_code == 409
    save.assert_not_called()
    response = client.post(path, json={**body, "bank_account_uid": None}, headers=headers)
    assert response.status_code == 200
    assert response.json() == result
    guard.assert_called_once_with(scope, ("finance",), data_source, local=True, policy_version=3)
    source_account, installation, target = save.call_args.args
    assert (source_account.uid, source_account.company_uid, installation, target) == (
        source, company, UUID(peer["installation_uid"]), None,
    )
    assert save.call_args.kwargs == {"guards": controls}


def test_banking_choices_filter_current_company_currency_and_reject_foreign_links(monkeypatch):
    scope, company, currency, installation, source, account = (uuid4() for _ in range(6))
    finance = Mock(actor_uid=uuid4())
    finance.dependencies.get.side_effect = lambda resource, uid: (
        {"currency_uid": currency} if resource == "operating-companies" else {"code": "EUR"}
    )
    finance.store.read.return_value = [{"uid": account, "masked_label": "Operating account"}]
    bank = Banking(finance, scope, local=True)
    assert bank.account_link_options(company, installation) == {
        "items": [{"uid": account, "display_name": "Operating account"}],
        "currency_code": "EUR",
        "linked_account_uid": None,
    }
    rules = finance.store.read.call_args.args[0].compile().params
    assert tuple(rules[name] for name in ("environment_uid_1", "company_uid_1", "currency_uid_1")) == (
        scope, company, currency,
    )
    monkeypatch.setattr(bank, "source_mapping", Mock(return_value={"bank_account_uid": account}))
    monkeypatch.setattr(bank, "account", Mock(return_value={"uid": account, "company_uid": uuid4(), "currency_uid": currency}))
    with pytest.raises(FinanceError) as error:
        bank.account_link_options(company, installation, source)
    assert error.value.code == "company_scope"
