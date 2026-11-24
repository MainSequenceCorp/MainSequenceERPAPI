"""Purchasing policy uses verified platform identities and Teams, never CRM permissions."""

import os
from uuid import UUID

from api.erp.team_memberships import verified_memberships
from mainsequence.client import User

ALL_CAPABILITIES = frozenset(
    {"purchasing.read", "purchasing.write", "purchasing.manage", "purchasing.configure"}
)


def actor_and_capabilities(*, local=False):
    identity = User.get_requester() or User.get_logged_user()
    return UUID(str(identity.uid)), capabilities_for_person(identity, local=local)


def capabilities_for_person(identity, *, local=False):
    if local or identity.is_organization_admin:
        return ALL_CAPABILITIES
    groups = {}
    for role in ("reader", "writer", "manager", "admin"):
        groups[role] = {
            str(UUID(value.strip()))
            for value in os.environ.get(f"PURCHASING_{role.upper()}_TEAM_UIDS", "").split(",")
            if value.strip()
        }
    memberships = verified_memberships(identity, set().union(*groups.values()))
    if memberships & groups["admin"]:
        return ALL_CAPABILITIES
    if memberships & groups["manager"]:
        return {"purchasing.read", "purchasing.write", "purchasing.manage"}
    if memberships & groups["writer"]:
        return {"purchasing.read", "purchasing.write"}
    if memberships & groups["reader"]:
        return {"purchasing.read"}
    return set()


def actor_name():
    identity = User.get_requester() or User.get_logged_user()
    return (identity.username or "Team member")[:511]
