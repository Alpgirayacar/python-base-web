"""Admin users and the audit log: super admins only.

A role change or a deactivation ends the user's open sessions (UserService); nobody changes
their own role or account, and the last active super admin stays.
"""

import re

from fastapi import APIRouter
from fastapi.responses import RedirectResponse
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services, render
from app.admin.forms import checked, text
from app.core.errors import AppError
from app.service.auth import ROLES
from app.service.users import UserChange, UserInput

AUDIT_ROWS = 200
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")
router = APIRouter()


def _back(*, error: str = "", notice: str = "") -> RedirectResponse:
    query = f"?error={error}" if error else f"?notice={notice}" if notice else ""
    return RedirectResponse("/admin/users" + query, status_code=303)


@router.get("/admin/users")
def user_list(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    context = {"users": registry.users.list_all(), "roles": ROLES}
    return render(request, caller, "admin/users.html", context)


@router.post("/admin/users")
async def user_create(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    form = await request.form()
    email = text(form, "email", 320).lower()
    if not _EMAIL.fullmatch(email):
        return _back(error="email_invalid")
    try:
        registry.users.create(
            UserInput(email=email, name=text(form, "name", 200), role=text(form, "role", 30))
        )
    except AppError as exc:
        return _back(error=exc.code)
    return _back(notice="saved")


@router.post("/admin/users/{user_id}")
async def user_update(
    request: Request, user_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    form = await request.form()
    change = UserChange(
        name=text(form, "name", 200),
        role=text(form, "role", 30) or None,
        is_active=checked(form, "is_active"),
    )
    try:
        registry.users.update(caller, user_id, change)
    except AppError as exc:
        return _back(error=exc.code)
    return _back(notice="saved")


@router.post("/admin/users/{user_id}/delete")
def user_delete(
    request: Request, user_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    try:
        registry.users.delete(caller, user_id)
    except AppError as exc:
        return _back(error=exc.code)
    return _back(notice="deleted")


@router.get("/admin/audit")
def audit_log(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    return render(request, caller, "admin/audit.html", {"rows": registry.audit.recent(AUDIT_ROWS)})
