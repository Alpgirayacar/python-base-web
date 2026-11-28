"""Categories, tags, authors and artists (spec 0004): one list page (with a create form), one
edit page, delete.

The four share their routes (`/admin/<kind>...`); each kind names its fields. A failed change
goes back to the page it came from with ?error=<code> (post/redirect/get).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services, render
from app.admin.forms import Upload, checked, number, read_upload, text
from app.admin.permissions import TAXONOMIES
from app.core.errors import AppError, RuleViolationError
from app.service.auth import Caller
from app.service.files.service import IMAGE
from app.service.registry import ServiceRegistry

router = APIRouter()


@dataclass(frozen=True)
class Kind:
    name: str
    fields: Callable[[FormData], dict[str, Any]]
    service: Callable[[ServiceRegistry], Any]
    has_avatar: bool = False


def _category_fields(form: FormData) -> dict[str, Any]:
    return {
        "name": text(form, "name", 200),
        "slug": text(form, "slug", 200),
        "description": text(form, "description", 2000),
        "parent_slug": text(form, "parent", 200),
        "position": number(form, "position", 0),
    }


def _tag_fields(form: FormData) -> dict[str, Any]:
    return {"name": text(form, "name", 200), "slug": text(form, "slug", 200)}


def _author_fields(form: FormData) -> dict[str, Any]:
    return {
        "name": text(form, "name", 200),
        "slug": text(form, "slug", 200),
        "title": text(form, "title", 200),
        "bio": text(form, "bio", 5000),
    }


KINDS = {
    "categories": Kind("categories", _category_fields, lambda r: r.categories),
    "tags": Kind("tags", _tag_fields, lambda r: r.tags),
    "authors": Kind("authors", _author_fields, lambda r: r.authors, has_avatar=True),
    # Spec 0004: artists have the same fields as authors.
    "artists": Kind("artists", _author_fields, lambda r: r.artists, has_avatar=True),
}
assert tuple(KINDS) == TAXONOMIES  # noqa: S101 (the permission table names the same kinds)


def _back(path: str, *, error: str = "", notice: str = "") -> RedirectResponse:
    query = f"?error={error}" if error else f"?notice={notice}" if notice else ""
    return RedirectResponse(path + query, status_code=303)


def _write(
    registry: ServiceRegistry,
    caller: Caller,
    kind: Kind,
    fields: dict[str, Any],
    avatar: Upload | None,
    remove_avatar: bool,
    slug: str | None,
) -> str | AppError:
    """Create (slug None) or update; returns the row's slug or the error (uploads undone)."""
    if not fields["name"]:
        return RuleViolationError("name_required")
    if slug is not None and not fields.get("slug"):
        fields.pop("slug", None)  # a blank slug on the edit form keeps the current one
    uploaded: list[uuid.UUID] = []
    try:
        if avatar is not None:
            stored = registry.files.upload(IMAGE, avatar.data, avatar.name, caller.email or "")
            uploaded.append(stored.public_id)
            fields["avatar_file_id"] = stored.public_id
        elif remove_avatar:
            fields["avatar_file_id"] = None
        service = kind.service(registry)
        row = service.create(fields) if slug is None else service.update(slug, fields)
        return str(row.slug)
    except AppError as exc:
        registry.files.discard(uploaded)
        return exc


def _register(kind: Kind) -> None:
    base = f"/admin/{kind.name}"

    @router.get(base, name=f"{kind.name}_list")
    def list_page(request: Request, registry: Services, caller: CurrentCaller) -> Response:
        context = {
            "kind": kind.name,
            "rows": kind.service(registry).list_all(),
            "categories": registry.categories.list_all() if kind.name == "categories" else [],
            "file_url": registry.files.url,
        }
        return render(request, caller, "admin/taxonomy/list.html", context)

    @router.post(base, name=f"{kind.name}_create")
    async def create(request: Request, registry: Services, caller: CurrentCaller) -> Response:
        form = await request.form()
        try:
            avatar = await read_upload(form.get("avatar_file"), registry.files.max_bytes(IMAGE))
        except AppError as exc:
            return _back(base, error=exc.code)
        result = await run_in_threadpool(
            _write, registry, caller, kind, kind.fields(form), avatar, False, None
        )
        if isinstance(result, AppError):
            return _back(base, error=result.code)
        return _back(base, notice="saved")

    @router.get(base + "/{slug}/edit", name=f"{kind.name}_edit")
    def edit_page(
        request: Request, slug: str, registry: Services, caller: CurrentCaller
    ) -> Response:
        context = {
            "kind": kind.name,
            "row": kind.service(registry).get(slug),
            "categories": registry.categories.list_all() if kind.name == "categories" else [],
            "file_url": registry.files.url,
        }
        return render(request, caller, "admin/taxonomy/edit.html", context)

    @router.post(base + "/{slug}", name=f"{kind.name}_update")
    async def update(
        request: Request, slug: str, registry: Services, caller: CurrentCaller
    ) -> Response:
        form = await request.form()
        edit = f"{base}/{slug}/edit"
        try:
            avatar = await read_upload(form.get("avatar_file"), registry.files.max_bytes(IMAGE))
        except AppError as exc:
            return _back(edit, error=exc.code)
        remove = kind.has_avatar and checked(form, "avatar_remove")
        result = await run_in_threadpool(
            _write, registry, caller, kind, kind.fields(form), avatar, remove, slug
        )
        if isinstance(result, AppError):
            return _back(edit, error=result.code)
        return _back(f"{base}/{result}/edit", notice="saved")

    @router.post(base + "/{slug}/delete", name=f"{kind.name}_delete")
    def delete(request: Request, slug: str, registry: Services, caller: CurrentCaller) -> Response:
        try:
            kind.service(registry).delete(slug)
        except AppError as exc:
            return _back(f"{base}/{slug}/edit", error=exc.code)
        return _back(base, notice="deleted")


for _kind in KINDS.values():
    _register(_kind)
