"""Identify the direct workload publishing a connector's own catalog entry."""

from uuid import UUID

from mainsequence.client import User
from mainsequence.client.exceptions import ApiError, NotFoundError, PermissionDeniedError
from mainsequence.server.fastapi import reads_as_caller

from .errors import UserPreferencesError


class _DirectoryUser(User):
    code_repository_branch_uid: UUID | None = None


def publisher_required():
    return UserPreferencesError(
        403, "connector_publisher_required", "Connector registration requires its own workload"
    )


def publisher_branch(actor):
    try:
        with reads_as_caller():
            caller = _DirectoryUser.get_by_uid(str(actor))
    except (NotFoundError, PermissionDeniedError) as exc:
        raise publisher_required() from exc
    except ApiError as exc:
        raise UserPreferencesError(
            503, "connector_publisher_unavailable", "Connector workload identity is temporarily unavailable"
        ) from exc
    if (
        str(caller.uid) != str(actor) or caller.identity_type != "workload"
        or caller.is_active is not True or not caller.code_repository_branch_uid
        or not (caller.job_uid or caller.resource_release_uid)
    ):
        raise publisher_required()
    return caller.code_repository_branch_uid
