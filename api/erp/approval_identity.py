"""Approval actions require a verified person acting directly."""

from mainsequence.client import User
from src.erp.user_preferences.errors import UserPreferencesError
from src.erp.user_preferences.identity import active_hosted_person, is_local_person
from src.erp.user_preferences.integrations import LOCAL_TOKEN_HEADER


def direct_approver(request, *, local, error):
    caller = User.get_logged_user()
    requester = User.get_requester()
    detail = "Open ERP as a verified person to make this decision"
    if LOCAL_TOKEN_HEADER in request.headers or (
        requester is not None and str(requester.uid) != str(caller.uid)
    ):
        raise error(403, "person_required", detail)
    try:
        if local:
            person = User.get_authenticated_user_details()
            if not is_local_person(person):
                raise error(403, "person_required", detail)
        else:
            person = active_hosted_person(caller.uid)
    except UserPreferencesError as exc:
        raise error(403, "person_required", detail) from exc
    if person is None or str(person.uid) != str(caller.uid):
        raise error(403, "person_required", detail)


def direct_routes(*, local, error):
    """Protect direct HTTP routes while preserving the endpoint signatures used by ERP MCP."""
    from fastapi.routing import APIRoute
    from starlette.concurrency import run_in_threadpool

    class DirectRoute(APIRoute):
        def get_route_handler(self):
            handle = super().get_route_handler()

            async def verified(request):
                await run_in_threadpool(direct_approver, request, local=local, error=error)
                return await handle(request)

            return verified

    return DirectRoute
