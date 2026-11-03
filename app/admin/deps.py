"""The gate in front of every /admin route, and request-scoped helpers.

`guard` runs for every route of the admin router (router-level dependency) and:
1. finds the route's minimum role in permissions.RULES (missing: 403 for everyone);
2. reads the session cookie and asks AuthService who it is (one unit of work per request: the
   route's `services` dependency is the same, cached instance);
3. refuses a non-person (redirect to the login page) or a too-low role (403);
4. checks the CSRF token of every POST: the session-bound token when signed in, the signed
   double-submit token on the sign-in forms.
"""

from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from app.admin.permissions import rule_for
from app.core.cookies import FORM_COOKIE, SESSION_COOKIE
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.http import submitted_field, toolkit
from app.service.auth import ADMIN, ANONYMOUS, NOBODY, SUPERADMIN, Caller
from app.service.registry import ServiceContainer, ServiceRegistry


def services(request: Request) -> Iterator[ServiceRegistry]:
    container: ServiceContainer = request.app.state.container
    with container.scope() as registry:
        yield registry


Services = Annotated[ServiceRegistry, Depends(services)]


async def guard(request: Request, registry: Services) -> Caller:
    route = request.scope.get("route")
    rule = rule_for(request.method, str(getattr(route, "path", "")))
    if rule is None:
        raise PermissionDeniedError("route_not_declared")
    kit = toolkit(request)
    token = kit.cookies.read(request, SESSION_COOKIE)
    caller = await run_in_threadpool(registry.auth.authenticate, token) if token else NOBODY
    request.state.caller = caller  # read by the audit middleware
    if rule == ANONYMOUS:
        if request.method == "POST" and not kit.csrf.check_form(
            kit.cookies.read(request, FORM_COOKIE),
            await submitted_field(request, kit.csrf.FIELD),
        ):
            raise PermissionDeniedError("csrf_failed")
        return caller
    if not caller.is_person:
        raise AuthenticationError("login_required")
    if not caller.at_least(rule):
        raise PermissionDeniedError("forbidden")
    if request.method == "POST" and not kit.csrf.check_session(
        caller.session_key, await submitted_field(request, kit.csrf.FIELD)
    ):
        raise PermissionDeniedError("csrf_failed")
    return caller


CurrentCaller = Annotated[Caller, Depends(guard)]


def render(
    request: Request,
    caller: Caller,
    name: str,
    context: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    """An admin page: adds the user, the session's CSRF token and what the menu may show."""
    kit = toolkit(request)
    page: dict[str, Any] = {
        "caller": caller,
        "csrf_token": kit.csrf.session_token(caller.session_key or ""),
        "can_admin": caller.at_least(ADMIN),
        "can_superadmin": caller.at_least(SUPERADMIN),
        "error": request.query_params.get("error", "")[:60],
        "notice": request.query_params.get("notice", "")[:60],
    }
    page.update(context or {})
    return kit.renderer.render(request, name, page, status_code=status_code)
