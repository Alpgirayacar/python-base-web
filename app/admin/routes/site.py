"""Contact messages, site settings (key + JSON value) and redirects: admin and above."""

import json
import math
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services, render
from app.admin.forms import number, text
from app.core.errors import AppError
from app.core.pagination import PageRequest
from app.service.site import MESSAGE_STATES

PER_PAGE = 30
router = APIRouter()
PageNumber = Annotated[int, Query(ge=1, le=10_000)]


def _back(path: str, *, error: str = "", notice: str = "") -> RedirectResponse:
    query = f"?error={error}" if error else f"?notice={notice}" if notice else ""
    return RedirectResponse(path + query, status_code=303)


# --- messages ------------------------------------------------------------------------------


@router.get("/admin/messages")
def message_list(
    request: Request,
    registry: Services,
    caller: CurrentCaller,
    page: PageNumber = 1,
    status: Annotated[str, Query(max_length=30)] = "",
    product: Annotated[str, Query(max_length=200)] = "",
) -> Response:
    chosen = status if status in MESSAGE_STATES else None
    result = registry.contact.search(
        chosen, PageRequest(PER_PAGE, (page - 1) * PER_PAGE), product or None
    )
    context = {
        "result": result,
        "page": page,
        "pages": max(1, math.ceil(result.total / PER_PAGE)),
        "status": status,
        "product": product,
        "statuses": MESSAGE_STATES,
    }
    return render(request, caller, "admin/messages/list.html", context)


@router.get("/admin/messages/{message_id}")
def message_detail(
    request: Request, message_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    message = registry.contact.get(message_id)
    if message.status == "new":
        message = registry.contact.set_status(message_id, "read")
    # Not "message": admin/base.html imports a macro of that name, which would shadow it.
    context = {"item": message, "statuses": MESSAGE_STATES}
    return render(request, caller, "admin/messages/detail.html", context)


@router.post("/admin/messages/{message_id}/status")
async def message_status(
    request: Request, message_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    status = text(await request.form(), "status", 30)
    try:
        registry.contact.set_status(message_id, status)
    except AppError as exc:
        return _back(f"/admin/messages/{message_id}", error=exc.code)
    return _back(f"/admin/messages/{message_id}", notice="saved")


@router.post("/admin/messages/{message_id}/delete")
def message_delete(
    request: Request, message_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    registry.contact.delete(message_id)
    return _back("/admin/messages", notice="deleted")


# --- settings --------------------------------------------------------------------------------


@router.get("/admin/settings")
def settings_page(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    values = {
        key: json.dumps(value, ensure_ascii=False, indent=2)
        for key, value in sorted(registry.settings.all().items())
    }
    return render(request, caller, "admin/settings.html", {"values": values})


@router.post("/admin/settings")
async def settings_put(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    form = await request.form()
    try:
        value = json.loads(text(form, "value", 40_000) or "null")
    except ValueError:
        return _back("/admin/settings", error="json_invalid")
    try:
        registry.settings.put(text(form, "key", 100), value)
    except AppError as exc:
        return _back("/admin/settings", error=exc.code)
    return _back("/admin/settings", notice="saved")


@router.post("/admin/settings/delete")
async def settings_delete(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    try:
        registry.settings.delete(text(await request.form(), "key", 100))
    except AppError as exc:
        return _back("/admin/settings", error=exc.code)
    return _back("/admin/settings", notice="deleted")


# --- redirects -------------------------------------------------------------------------------


@router.get("/admin/redirects")
def redirect_list(
    request: Request, registry: Services, caller: CurrentCaller, page: PageNumber = 1
) -> Response:
    result = registry.redirects.list_page(PageRequest(PER_PAGE, (page - 1) * PER_PAGE))
    context = {"result": result, "page": page, "pages": max(1, math.ceil(result.total / PER_PAGE))}
    return render(request, caller, "admin/redirects.html", context)


@router.post("/admin/redirects")
async def redirect_create(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    form = await request.form()
    code = number(form, "status_code", 301)
    try:
        registry.redirects.create(
            text(form, "source_path", 500),
            text(form, "target_path", 500),
            code if code in (301, 302) else 301,
        )
    except AppError as exc:
        return _back("/admin/redirects", error=exc.code)
    return _back("/admin/redirects", notice="saved")


@router.post("/admin/redirects/{redirect_id}/delete")
def redirect_delete(
    request: Request, redirect_id: int, registry: Services, caller: CurrentCaller
) -> Response:
    try:
        registry.redirects.delete(redirect_id)
    except AppError as exc:
        return _back("/admin/redirects", error=exc.code)
    return _back("/admin/redirects", notice="deleted")
