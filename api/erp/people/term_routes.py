"""Private People operations. Never include request values in validation errors."""

import json
import logging
import os
from typing import Literal
from uuid import UUID

from fastapi import Depends, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime

from api.erp.approval_identity import direct_approver
from api.erp.team_memberships import verified_memberships
from mainsequence.client import User
from src.erp.people.errors import PeopleError
from src.erp.people.metatables import PrivateRevision
from src.erp.people.terms import RIGHTS, Change, Payroll, Terms, require
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.review_access import Grant, Grants, options
from src.erp.user_preferences.scope import scope_for_request

from .identity import capabilities_for_person


def permissions(person, company, local):
    if local:
        return RIGHTS
    groups = json.loads(os.environ.get("PEOPLE_PRIVATE_TEAMS", "{}")).get(str(company), {})
    teams = {key: {str(UUID(t)) for t in groups.get(key, [])} for key in RIGHTS}
    memberships = verified_memberships(person, set().union(*teams.values()))
    return {key for key, values in teams.items() if memberships & values}


def mount(app, prefix, service, local):
    path = prefix + "/employees/{uid}/terms/"

    def restricted_response(response: Response):
        response.headers["Cache-Control"] = "private, no-store"

    private = Depends(restricted_response)
    app.router.dependencies.append(private)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        if "/terms/" in request.url.path:
            return JSONResponse(
                {
                    "error": {
                        "code": "invalid_terms",
                        "message": "Check the private request fields.",
                    }
                },
                status_code=422,
            )
        return await request_validation_exception_handler(request, error)

    def context(request, company, uid, direct=True):
        if direct:
            direct_approver(request, local=local, error=PeopleError)
        svc = service()
        svc.require("people.read")
        person = User.get_requester() or User.get_logged_user()
        return Terms(
            svc,
            scope_for_request(request, local=local),
            company,
            uid,
            permissions(person, company, local),
        )

    def grants(terms):
        def authorized(person, workflow):
            return "people.read" in capabilities_for_person(person, local=local) and {
                "agreement.read",
                "compensation.read",
                "payroll.read",
            } <= permissions(person, terms.company, local)

        return Grants(
            terms.service,
            terms.scope,
            terms.company,
            PrivateRevision,
            PeopleError,
            authorized,
            terms.employee,
        )

    @app.get(path + "rights/")
    def terms_rights(request: Request, company: UUID, uid: UUID):
        return sorted(context(request, company, uid).rights)

    @app.get(path)
    def term_history(
        request: Request,
        company: UUID,
        uid: UUID,
        kind: Literal["agreement", "compensation"],
        cutoff: AwareDatetime | None = None,
    ):
        return context(request, company, uid).history(kind, cutoff)

    @app.post(path)
    def revise_terms(request: Request, company: UUID, uid: UUID, payload: Change):
        return context(request, company, uid).save(payload)

    @app.get(path + "grants/current/")
    def current_payroll_grant(request: Request, company: UUID, uid: UUID, binding: str):
        return grants(context(request, company, uid, False)).current(binding, request)

    @app.get(path + "grants/")
    def payroll_settings(request: Request, company: UUID, uid: UUID):
        terms = context(request, company, uid)
        require("payroll.write" in terms.rights)
        terms.employee_guard(active=False)
        return dict(bindings=options(terms.scope, local, "people"), history=grants(terms).history())

    @app.post(path + "grants/")
    def payroll_grant(request: Request, company: UUID, uid: UUID, payload: Grant):
        terms = context(request, company, uid)
        require("payroll.write" in terms.rights)
        _, guard = terms.employee_guard(active=payload.enabled)
        return grants(terms).save(payload, [guard])

    @app.post(path + "payroll/")
    def payroll_facts(request: Request, company: UUID, uid: UUID, payload: Payroll):
        try:
            terms = context(request, company, uid, False)
            return terms.payroll(payload, grants(terms), request)
        except (PeopleError, UserPreferencesError) as exc:
            logging.getLogger(__name__).info(
                "Restricted payroll request declined", extra={"status": exc.status}
            )
            if exc.status in (403, 404):
                raise PeopleError(403, "restricted", "Payroll access denied.") from None
            raise

    app.router.dependencies.remove(private)
