"""Hosted admission checks with synthetic directory and release responses only."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.erp.module_access import Admission, admission
from src.erp.user_preferences import review_access as access
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.integrations import Binding


def test_pinned_workload_and_named_person(monkeypatch):
    scope, actor, caller, branch, revision, api = [uuid4() for _ in range(6)]
    binding = Binding(
        key="test.finance.accounting-review",
        workflow_key="finance.accounting-review",
        connector_key="test",
        release_uid=api,
        workload_uid=caller,
        installation_uid=uuid4(),
        generation=2,
    )
    release = SimpleNamespace(
        uid=api,
        active_revision=revision,
        workload_user_uid=caller,
        release_kind="fastapi",
        code_repository_branch_uid=branch,
    )
    identity = SimpleNamespace(caller=caller, requester=actor)
    row = dict(
        api_generation=2,
        api_revision_uid=str(revision),
        required_module_keys=[],
        repository_branch_uid=str(branch),
    )
    monkeypatch.setattr(access, "configured_store", lambda **_: SimpleNamespace(one=lambda q: row))
    monkeypatch.setattr(access, "ResourceRelease", SimpleNamespace(get=lambda **_: release))
    monkeypatch.setattr(
        access, "require_integration", lambda k: dict(connector_binding=binding, version=5)
    )
    monkeypatch.setattr(
        access,
        "User",
        SimpleNamespace(
            get_logged_user=lambda: SimpleNamespace(uid=identity.caller),
            get_requester=lambda: SimpleNamespace(uid=identity.requester),
        ),
    )
    monkeypatch.setattr(
        access,
        "connector_request_person",
        lambda *a, **k: SimpleNamespace(uid=actor, is_organization_admin=True),
    )
    token = admission.set(Admission(scope, False, 5, frozenset({"base", "finance"})))
    try:

        def read():
            return access.live(scope, binding.key, actor, "finance", object())

        assert read()[0]["generation"] == 2
        for target, attr, replacement in [
            (identity, "caller", uuid4()),
            (identity, "requester", None),
            (identity, "requester", uuid4()),
            (release, "active_revision", uuid4()),
            (release, "workload_user_uid", uuid4()),
            (release, "code_repository_branch_uid", uuid4()),
        ]:
            with monkeypatch.context() as patch:
                patch.setattr(target, attr, replacement)
                with pytest.raises(UserPreferencesError):
                    read()
        with pytest.raises(UserPreferencesError):
            access.live(scope, binding.key, actor, "people", object())
        assert access.live(scope, binding.key, actor, "finance")[0]["revision"] == str(revision)
    finally:
        admission.reset(token)
