"""Interaction people and governed write regression checks."""

import json
import uuid

import pytest
from pydantic import ValidationError

from src.erp.crm.models.interactions import InteractionCreate
from src.erp.crm.repositories.records import VersionedRecordStore


class CaptureRecords(VersionedRecordStore):
    def __init__(self):
        self.calls = []

    def _operation(self, **kwargs):
        self.calls.append(kwargs)
        return {"rows": [{"entity_uid": str(uuid.uuid4())}]}

    def detail(self, resource, uid):
        return {"uid": str(uid)}


def interaction(**changes):
    return {"subject": "Planning call", "kind": "meeting", "status": "planned",
            "participants": [{"email": "alex@example.com", "role": "organizer"}], **changes}


def test_people_are_required_but_company_is_optional():
    created = InteractionCreate.model_validate(interaction())
    assert created.company_uid is None
    assert created.participants[0].email == "alex@example.com"
    with pytest.raises(ValidationError, match="at least one person"):
        InteractionCreate.model_validate(interaction(participants=[]))
    with pytest.raises(ValidationError, match="Company"):
        InteractionCreate.model_validate(interaction(deal_uid=str(uuid.uuid4())))
    with pytest.raises(ValidationError, match="unique"):
        InteractionCreate.model_validate(interaction(participants=[{"email": "Alex@example.com"}, {"email": "alex@example.com"}]))
    with pytest.raises(ValidationError, match="unique"):
        InteractionCreate.model_validate(interaction(participants=[
            {"contact_uid": str(uuid.uuid4()), "email": "alex@example.com"},
            {"email": "ALEX@example.com"},
        ]))


def test_core_create_governs_linked_participant_contacts():
    store = CaptureRecords()
    contact_uid = uuid.uuid4()
    store.create("interactions", uuid.uuid4(), InteractionCreate.model_validate(
        interaction(participants=[{"contact_uid": str(contact_uid), "role": "attendee"}])
    ))
    operation = store.calls[0]
    assert "jsonb_array_elements(%(participants)s::jsonb)" in operation["sql"]
    assert json.loads(operation["parameters"]["participants"])[0]["contact_uid"] == str(contact_uid)
