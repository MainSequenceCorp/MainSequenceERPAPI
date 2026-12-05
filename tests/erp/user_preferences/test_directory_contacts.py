from types import SimpleNamespace
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import delete

from api.erp.user_preferences.directory_contacts import DirectoryContact, add_person
from metatables import configure_local_client
from src.erp.base.metatables import AuditEvent, Party
from src.erp.base.person_emails import EMAIL_CONFLICT
from src.erp.base.service import Service
from src.erp.base.store import Store
from src.erp.user_preferences.admission import require_active
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.scope import configured_scope, configured_source


def test_add_match_and_repeat_in_verified_directory():
    configure_local_client()
    source, scope = configured_source(local=True), configured_scope(local=True)
    actor, installation = uuid4(), uuid4()
    directory = Service(Store(local_only=True), actor, {"base.read", "base.write"})
    assert str(source) == str(directory.store.data_source_uid)
    binding = SimpleNamespace(installation_uid=installation, generation=5)
    policy = require_active(scope, ("base",), local=True)
    account = "a" * 64
    name = "Directory fixture " + uuid4().hex
    token = uuid4().hex
    email = f"Straße-{token}@example.org"
    details = dict(name=name, kind="person", emails=[email], phones=[])
    command = DirectoryContact(
        actor_uid=actor,
        installation_uid=installation,
        binding_generation=5,
        account_key=account,
        external_id="people/test-one",
        person=details,
    )

    def add(**changes):
        return add_person(
            command.model_copy(update=changes),
            binding,
            SimpleNamespace(uid=actor),
            scope,
            policy["version"],
            local=True,
        )

    owned = [
        uuid5(installation, f"directory-person/{account}/people/test-one"),
        uuid5(installation, f"directory-person/{account}/people/test-two"),
    ]
    try:
        result = add()
        assert result == {"created": True, "uid": str(owned[0])}
        assert add() == {"created": False, "uid": str(owned[0])}
        first = directory.get("parties", owned[0])
        assert first["kind"] == "person" and first["consumers"] == {} and first["version"] == 1
        second = "people/test-two"
        changed_details = command.person.model_copy(update={
            "name": name + " changed", "emails": [f" STRASSE-{token.upper()}@EXAMPLE.ORG "]
        })
        matches = add(external_id=second, person=changed_details)
        assert [p["uid"] for p in matches["matches"]] == [str(owned[0])]
        assert add(
            external_id=second,
            person=changed_details,
            selected_uid=owned[0],
            matches_revision=matches["matches_revision"],
        ) == {"created": False, "uid": str(owned[0])}
        assert directory.get("parties", owned[0])["version"] == 1
        with pytest.raises(UserPreferencesError):
            add(
                external_id=second,
                selected_uid=uuid4(),
                matches_revision=matches["matches_revision"],
            )
        with pytest.raises(UserPreferencesError) as conflict:
            add(external_id=second, person=changed_details, matches_revision=matches["matches_revision"])
        assert conflict.value.status == 409 and conflict.value.code == EMAIL_CONFLICT
        assert directory.person_by_email(changed_details.emails[0])["uid"] == str(owned[0])
        assert directory.get("parties", owned[0])["version"] == 1
        separate = command.person.model_copy(update={"name": name + " different", "emails": ["different-" + email]})
        assert add(external_id=second, person=separate) == {"created": True, "uid": str(owned[1])}
        assert add(external_id="people/test-three", saved_person_uid=owned[0])["created"] is False
    finally:
        directory.store.write(
            [
                delete(AuditEvent.__table__).where(AuditEvent.record_uid.in_(owned)),
                delete(Party.__table__).where(Party.uid.in_(owned)),
            ]
        )
