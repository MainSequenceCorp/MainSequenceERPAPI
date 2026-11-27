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


def directory_workload(uid):
    try:
        with reads_as_caller():
            workload = _DirectoryUser.get_by_uid(str(uid))
    except (NotFoundError, PermissionDeniedError) as exc:
        raise publisher_required() from exc
    except ApiError as exc:
        raise UserPreferencesError(
            503, "connector_publisher_unavailable", "Connector workload identity is temporarily unavailable"
        ) from exc
    if (
        str(workload.uid) != str(uid) or workload.identity_type != "workload"
        or workload.is_active is not True or not workload.code_repository_branch_uid
        or not (workload.job_uid or workload.resource_release_uid)
    ):
        raise publisher_required()
    return workload


def publisher_branch(actor):
    return directory_workload(actor).code_repository_branch_uid
