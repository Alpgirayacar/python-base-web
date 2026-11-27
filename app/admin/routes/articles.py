"""The dashboard and the article editor.

The editor follows the reference project's form: title, slug, summary, SEO fields, status,
category, tags, ordered authors, an HTML body in a textarea with a small toolbar
(static/js/editor.js), "import from a document" (DOCX/PDF -> {title, html} via DocumentImporter,
put into the editor, nothing stored), a cover image, an audio file and any number of titled
documents. Our stricter rules: the body is always cleaned by HtmlSanitizer (ArticleService),
uploads are content-checked by FileService, and a replaced or removed file is released (its row
and its bytes go). Uploads are stored first (FileService.upload), then the article is saved with
their ids; if the save fails, the new uploads are discarded again.
"""

import math
import uuid
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services, render
from app.admin.forms import Upload, checked, number, read_upload, read_uploads, text, texts, uuids
from app.core.errors import AppError, RuleViolationError, problem_response
from app.core.pagination import PageRequest
from app.service.articles import ARTICLE_STATUSES, DRAFT, ArticleInput, ArticleQuery
from app.service.auth import Caller
from app.service.cloudflare import HistoryRange
from app.service.documents import MAX_BYTES as IMPORT_MAX_BYTES
from app.service.files.service import AUDIO, DOCUMENT, IMAGE, AttachmentInput
from app.service.registry import ServiceRegistry

PER_PAGE = 20
DASHBOARD_DAYS = 30
MAX_BODY = 400_000

router = APIRouter()


@dataclass
class DocumentRow:
    id: str
    title: str
    name: str = ""
    url: str | None = None


@dataclass
class ArticleForm:
    """What the editor shows: from the article, or from a submitted form that failed."""

    title: str = ""
    slug: str = ""
    summary: str = ""
    seo_title: str = ""
    seo_description: str = ""
    status: str = DRAFT
    category: str = ""
    tags: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    body_html: str = ""
    cover_url: str | None = None
    audio_url: str | None = None
    audio_name: str = ""
    documents: list[DocumentRow] = field(default_factory=list)
    cover_remove: bool = False
    audio_remove: bool = False
    removed_documents: list[str] = field(default_factory=list)

    @classmethod
    def from_article(cls, article: Any, registry: ServiceRegistry) -> ArticleForm:
        files = registry.files
        return cls(
            title=article.title,
            slug=article.slug,
            summary=article.summary,
            seo_title=article.seo_title,
            seo_description=article.seo_description,
            status=article.status,
            category=article.category.slug if article.category else "",
            tags=[tag.slug for tag in article.tags],
            authors=[author.slug for author in article.authors],
            body_html=article.body_html,
            cover_url=files.url(article.cover),
            audio_url=files.url(article.audio),
            audio_name=article.audio.original_name if article.audio else "",
            documents=[
                DocumentRow(
                    id=str(link.file.public_id),
                    title=link.title,
                    name=link.file.original_name,
                    url=files.url(link.file),
                )
                for link in registry.articles.documents(article)
            ],
        )

    @classmethod
    def from_form(cls, form: FormData) -> ArticleForm:
        ids, titles = texts(form, "doc_id", 60), texts(form, "doc_title", 150)
        return cls(
            title=text(form, "title", 300),
            slug=text(form, "slug", 200),
            summary=text(form, "summary", 500),
            seo_title=text(form, "seo_title", 70),
            seo_description=text(form, "seo_description", 160),
            status=text(form, "status", 30) or DRAFT,
            category=text(form, "category", 200),
            tags=texts(form, "tags", 200),
            authors=_ordered_authors(form),
            body_html=_raw(form, "body_html", MAX_BODY),
            documents=[DocumentRow(id=i, title=t) for i, t in zip(ids, titles, strict=False)],
            cover_remove=checked(form, "cover_remove"),
            audio_remove=checked(form, "audio_remove"),
            removed_documents=texts(form, "doc_remove", 60),
        )


def _raw(form: FormData, name: str, limit: int) -> str:
    value = form.get(name)
    return value[:limit] if isinstance(value, str) else ""


def _ordered_authors(form: FormData) -> list[str]:
    """Authors are numbered in the form (author_order:<slug> = 1, 2, ...); blank = not credited."""
    ranked: list[tuple[int, str]] = []
    for key in form:
        if key.startswith("author_order:"):
            position = number(form, key, 0)
            if position > 0:
                ranked.append((position, key.removeprefix("author_order:")[:200]))
    return [slug for _, slug in sorted(ranked)]


@dataclass
class NewFiles:
    cover: Upload | None
    audio: Upload | None
    documents: list[tuple[Upload, str]]


# --- dashboard ------------------------------------------------------------------------------


@router.get("/admin")
def dashboard(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    drafts = registry.articles.search(ArticleQuery(status=DRAFT), PageRequest(5, 0), False)
    today = registry.cloudflare.today()
    context = {
        "days": DASHBOARD_DAYS,
        "summary": registry.analytics.summary(DASHBOARD_DAYS),
        "drafts": drafts,
        # Spec 0002 CB-4: visits come from Cloudflare (live), the daily table from the kept days.
        "cloudflare": registry.cloudflare.report(DASHBOARD_DAYS),
        "kept": registry.cloudflare.history(
            HistoryRange(today - timedelta(days=DASHBOARD_DAYS), today - timedelta(days=1))
        ),
    }
    return render(request, caller, "admin/dashboard.html", context)


@router.get("/admin/cloudflare")
def cloudflare_history(
    request: Request,
    registry: Services,
    caller: CurrentCaller,
    first: Annotated[str, Query(alias="bas", max_length=20)] = "",
    last: Annotated[str, Query(alias="bit", max_length=20)] = "",
) -> Response:
    """Spec 0002 CB-5: the kept Cloudflare numbers of any date range."""
    wanted = HistoryRange.resolve(first, last, registry.cloudflare.today())
    context = {
        "history": registry.cloudflare.history(wanted),
        "configured": registry.cloudflare.configured,
    }
    return render(request, caller, "admin/cloudflare.html", context)


# --- articles -------------------------------------------------------------------------------


@router.get("/admin/articles")
def article_list(
    request: Request,
    registry: Services,
    caller: CurrentCaller,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    status: Annotated[str, Query(max_length=30)] = "",
    q: Annotated[str, Query(max_length=100)] = "",
) -> Response:
    query = ArticleQuery(
        status=status if status in ARTICLE_STATUSES else None, search=q or None, sort="created"
    )
    result = registry.articles.search(
        query, PageRequest(PER_PAGE, (page - 1) * PER_PAGE), published_only=False
    )
    context = {
        "result": result,
        "page": page,
        "pages": max(1, math.ceil(result.total / PER_PAGE)),
        "status": status,
        "q": q,
        "statuses": ARTICLE_STATUSES,
    }
    return render(request, caller, "admin/articles/list.html", context)


@router.get("/admin/articles/new")
def new_article(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    return _editor(request, registry, caller, ArticleForm(), None)


@router.post("/admin/articles")
async def create_article(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    return await _save(request, registry, caller, None)


@router.post("/admin/articles/import")
async def import_document(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    """DOCX/PDF -> {title, html} for the editor. Nothing is stored."""
    form = await request.form()
    try:
        upload = await read_upload(form.get("file"), IMPORT_MAX_BYTES)
        if upload is None:
            return problem_response(422, "file_empty")
        imported = await run_in_threadpool(registry.documents.convert, upload.data)
    except AppError as exc:
        return problem_response(exc.status, exc.code)
    return JSONResponse({"title": imported.title, "html": imported.html})


@router.get("/admin/articles/{slug}/edit")
def edit_article(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    article = registry.articles.get(slug, published_only=False)
    return _editor(request, registry, caller, ArticleForm.from_article(article, registry), slug)


@router.post("/admin/articles/{slug}")
async def update_article(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    return await _save(request, registry, caller, slug)


@router.post("/admin/articles/{slug}/delete")
def delete_article(
    request: Request, slug: str, registry: Services, caller: CurrentCaller
) -> Response:
    try:
        registry.articles.delete(slug)
    except AppError as exc:
        return RedirectResponse(f"/admin/articles/{slug}/edit?error={exc.code}", status_code=303)
    return RedirectResponse("/admin/articles?notice=deleted", status_code=303)


# --- helpers ----------------------------------------------------------------------------------


def _editor(
    request: Request,
    registry: ServiceRegistry,
    caller: Caller,
    values: ArticleForm,
    slug: str | None,
    error: str = "",
    status_code: int = 200,
) -> Response:
    context: dict[str, Any] = {
        "values": values,
        "slug": slug,
        "statuses": ARTICLE_STATUSES,
        "categories": _category_options(registry),
        "tags": registry.tags.list_all(),
        "authors": registry.authors.list_all(),
        "limits": {
            kind: registry.files.max_bytes(kind) // (1024 * 1024)
            for kind in (IMAGE, AUDIO, DOCUMENT)
        },
    }
    if error:
        context["error"] = error
    return render(request, caller, "admin/articles/form.html", context, status_code=status_code)


def _category_options(registry: ServiceRegistry) -> list[tuple[str, str, int]]:
    """(slug, name, depth) in tree order."""
    rows = registry.categories.list_all()
    children: dict[int | None, list[Any]] = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row)
    ordered: list[tuple[str, str, int]] = []
    seen: set[int] = set()

    def walk(parent: int | None, depth: int) -> None:
        for row in children.get(parent, []):
            if row.id not in seen:
                seen.add(row.id)
                ordered.append((row.slug, row.name, depth))
                walk(row.id, depth + 1)

    walk(None, 0)
    ordered += [(row.slug, row.name, 0) for row in rows if row.id not in seen]
    return ordered


async def _new_files(form: FormData, registry: ServiceRegistry) -> NewFiles:
    files = registry.files
    cover = await read_upload(form.get("cover_file"), files.max_bytes(IMAGE))
    audio = await read_upload(form.get("audio_file"), files.max_bytes(AUDIO))
    uploads = await read_uploads(form.getlist("new_doc_file"), files.max_bytes(DOCUMENT))
    titles = texts(form, "new_doc_title", 150)
    documents = [
        (upload, titles[index] if index < len(titles) else "")
        for index, upload in enumerate(uploads)
        if upload is not None
    ]
    return NewFiles(cover, audio, documents)


async def _save(
    request: Request, registry: ServiceRegistry, caller: Caller, slug: str | None
) -> Response:
    form = await request.form()
    values = ArticleForm.from_form(form)
    try:
        new_files = await _new_files(form, registry)
    except AppError as exc:
        return await run_in_threadpool(_failed, request, registry, caller, values, slug, exc.code)
    result = await run_in_threadpool(_store, registry, caller, values, new_files, slug)
    if isinstance(result, AppError):
        return await run_in_threadpool(
            _failed, request, registry, caller, values, slug, result.code
        )
    return RedirectResponse(f"/admin/articles/{result}/edit?notice=saved", status_code=303)


def _store(
    registry: ServiceRegistry,
    caller: Caller,
    values: ArticleForm,
    new_files: NewFiles,
    slug: str | None,
) -> str | AppError:
    """Upload, then save. Returns the article's slug, or the error after undoing the uploads."""
    if not values.title:
        # Checked before anything is written: a blank title would only fail at the database.
        return RuleViolationError("title_required")
    files = registry.files
    uploaded: list[uuid.UUID] = []
    email = caller.email or ""
    try:
        cover_id = audio_id = None
        if new_files.cover is not None:
            cover = files.upload(IMAGE, new_files.cover.data, new_files.cover.name, email)
            uploaded.append(cover.public_id)
            cover_id = cover.public_id
        if new_files.audio is not None:
            audio = files.upload(AUDIO, new_files.audio.data, new_files.audio.name, email)
            uploaded.append(audio.public_id)
            audio_id = audio.public_id
        removed = set(values.removed_documents)
        documents = [
            AttachmentInput(file_id=file_id, title=row.title)
            for row in values.documents
            if row.id not in removed
            for file_id in uuids([row.id])
        ]
        for upload, title in new_files.documents:
            stored = files.upload(DOCUMENT, upload.data, upload.name, email)
            uploaded.append(stored.public_id)
            documents.append(AttachmentInput(file_id=stored.public_id, title=title))
        changes: dict[str, Any] = {
            "title": values.title,
            "summary": values.summary,
            "seo_title": values.seo_title,
            "seo_description": values.seo_description,
            "status": values.status,
            "category": values.category or None,
            "tags": values.tags,
            "authors": values.authors,
            "body_html": values.body_html,
            "documents": documents,
        }
        if cover_id is not None or values.cover_remove:
            changes["cover_file_id"] = cover_id
        if audio_id is not None or values.audio_remove:
            changes["audio_file_id"] = audio_id
        if slug is None:
            article = registry.articles.create(
                ArticleInput(
                    slug=values.slug or None,
                    cover_file_id=cover_id,
                    audio_file_id=audio_id,
                    **{k: v for k, v in changes.items() if not k.endswith("_file_id")},
                )
            )
        else:
            if values.slug:
                changes["slug"] = values.slug
            article = registry.articles.update(slug, changes)
        return str(article.slug)
    except AppError as exc:
        files.discard(uploaded)
        return exc


def _failed(
    request: Request,
    registry: ServiceRegistry,
    caller: Caller,
    values: ArticleForm,
    slug: str | None,
    code: str,
) -> Response:
    """Show the form again with what was typed; the files shown are the stored ones."""
    if slug is not None:
        stored = ArticleForm.from_article(
            registry.articles.get(slug, published_only=False), registry
        )
        titles = {row.id: row.title for row in values.documents}
        values = replace(
            values,
            cover_url=stored.cover_url,
            audio_url=stored.audio_url,
            audio_name=stored.audio_name,
            documents=[
                replace(row, title=titles.get(row.id, row.title)) for row in stored.documents
            ],
        )
    else:
        values = replace(values, documents=[])
    return _editor(request, registry, caller, values, slug, error=code, status_code=422)
