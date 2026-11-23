"""Verify a direct connector Job against the platform workflow that dispatched it."""

from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel

from mainsequence.client import CodeRepositoryBranch, DeploymentRun, JobRun, User
from mainsequence.client.exceptions import ApiError, NotFoundError, PermissionDeniedError
from mainsequence.server.fastapi import reads_as_caller

from .errors import UserPreferencesError

WORKFLOW_PATH = ".mainsequence/workflows/connector.yaml"


class _DirectoryUser(User):
    code_repository_branch_uid: UUID | None = None


class _WorkflowStep(BaseModel):
    operation: str
    resource_key: str
    state: str
    job_run_uid: UUID | None = None
    deployment_run_uid: UUID | None = None


class _WorkflowRun(BaseModel):
    workflow_path: str
    steps: list[_WorkflowStep]


class _PublisherBranch(CodeRepositoryBranch):
    CLASS_NAME: ClassVar[str] = "CodeRepositoryBranch"
    workflow_runs: list[_WorkflowRun]


class _DeploymentRevision(BaseModel):
    uid: UUID | None = None


class _SiteDeploymentTarget(BaseModel):
    uid: UUID
    kind: str
    revision: _DeploymentRevision | None = None


class _SiteDeploymentRun(DeploymentRun):
    CLASS_NAME: ClassVar[str] = "DeploymentRun"
    target: _SiteDeploymentTarget


def publisher_required():
    return UserPreferencesError(
        403, "connector_publisher_required", "Connector publication requires its verified deployment Job"
    )


def _deployment_step(workflow, key):
    return next((
        step for step in workflow.steps
        if step.resource_key == key and step.operation == "deploy" and step.state == "succeeded"
    ), None)


def verify_publisher(scope, key, actor, job_run_uid, *, site_release_uid=None, site_revision_uid=None):
    if job_run_uid is None:
        raise publisher_required()
    try:
        with reads_as_caller():
            user = _DirectoryUser.get_by_uid(str(actor))
        branch_uid = user.code_repository_branch_uid
        if str(user.uid) != str(actor) or user.identity_type != "workload" or not user.is_active or not user.job_uid:
            raise ValueError("Caller is not an active Job workload")
        run = JobRun.get(pk=str(job_run_uid))
        if (
            branch_uid is None or str(run.uid) != str(job_run_uid)
            or str(run.job_uid) != str(user.job_uid)
            or str(run.code_repository_branch_uid) != str(branch_uid)
            or str(run.organization_environment_uid) != str(scope)
        ):
            raise ValueError("JobRun does not belong to the caller and Environment")
        branch = _PublisherBranch.get(pk=str(branch_uid), include="workflow_runs")
        if str(branch.uid) != str(branch_uid) or str(branch.organization_environment_uid) != str(scope):
            raise ValueError("The caller's branch is outside this Environment")
        workflow = next((
            workflow for workflow in branch.workflow_runs
            if workflow.workflow_path == WORKFLOW_PATH and any(
                step.job_run_uid == job_run_uid and step.operation == "run_job"
                and step.resource_key == f"register-{key}" and step.state == "running"
                for step in workflow.steps
            )
        ), None)
        if workflow is None or _deployment_step(workflow, key) is None:
            raise ValueError("The connector API did not deploy in the registration workflow")
        site = _deployment_step(workflow, f"{key}-site")
        if site is None or site.deployment_run_uid is None:
            raise ValueError("The connector site did not deploy in the registration workflow")
        if site_release_uid is not None:
            deployed = _SiteDeploymentRun.get(pk=str(site.deployment_run_uid))
            if (
                str(deployed.uid) != str(site.deployment_run_uid) or deployed.state != "succeeded"
                or str(deployed.code_repository_branch_uid) != str(branch_uid)
                or deployed.target.kind != "static_site"
                or str(deployed.target.uid) != str(site_release_uid)
                or deployed.target.revision is None
                or str(deployed.target.revision.uid) != str(site_revision_uid)
            ):
                raise ValueError("The reported site does not belong to this deployment")
    except (AttributeError, NotFoundError, PermissionDeniedError, TypeError, ValueError) as exc:
        raise publisher_required() from exc
    except ApiError as exc:
        raise UserPreferencesError(
            503, "connector_publisher_unavailable", "Connector deployment identity is temporarily unavailable"
        ) from exc
    return branch_uid
