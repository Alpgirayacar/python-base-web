"""Articles (docs/domain.md).

Rules:
  The body is HTML from the admin editor or an imported document; it is always cleaned with the
  allow-list before it is stored. An empty summary is made from the body.
  Publishing sets the publication time if there is none. Only drafts may be deleted.
  Changing the slug of a published article writes a redirect from the old address, so links and
  search engines follow it (and earlier redirects are pointed at the new address: one hop).
  Cover and audio are one file each; attached documents are an ordered list of files.
  A view counts once per visitor hash per VIEW_WINDOW; the raw IP is never stored.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.core.clock import Clock
from app.core.errors import ConflictError, NotFoundError, RuleViolationError
from app.core.pagination import Page, PageRequest
from app.models.base import STATUS_DRAFT, STATUS_PUBLISHED, STATUSES
from app.models.content import SUMMARY_MAX_LENGTH, Article, ArticleAuthor
from app.models.files import (
    KIND_AUDIO,
    KIND_DOCUMENT,
    KIND_IMAGE,
    OWNER_ARTICLE,
    ROLE_DOCUMENT,
    FileAttachment,
)
from app.models.site import Redirect
from app.repositories.content import ArticleFilter, ArticleSort
from app.repositories.unit_of_work import UnitOfWork
from app.service.files.service import AttachmentInput, FileService
from app.service.text import HtmlSanitizer, SlugGenerator, summarize

VIEW_WINDOW = timedelta(hours=24)
# The statuses under names the HTTP layers may import (they may not import app.models: FD-2).
DRAFT = STATUS_DRAFT
PUBLISHED = STATUS_PUBLISHED
ARTICLE_STATUSES = STATUSES
AUTO_SUMMARY_LENGTH = 300


@dataclass(frozen=True)
class ArticleQuery:
    status: str | None = None
    category: str | None = None
    tag: str | None = None
    author: str | None = None
    search: str | None = None
    sort: ArticleSort = "published"


@dataclass(frozen=True)
class ArticleInput:
    title: str
    body_html: str = ""
    slug: str | None = None
    summary: str = ""
    seo_title: str = ""
    seo_description: str = ""
    status: str = STATUS_DRAFT
    published_at: datetime | None = None
    category: str | None = None
    tags: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    cover_file_id: uuid.UUID | None = None
    audio_file_id: uuid.UUID | None = None
    documents: list[AttachmentInput] = field(default_factory=list)


class ArticleService:
    def __init__(
        self,
        uow: UnitOfWork,
        files: FileService,
        slugs: SlugGenerator,
        sanitizer: HtmlSanitizer,
        clock: Clock,
        article_path_prefix: str,
    ) -> None:
        self._uow = uow
        self._files = files
        self._slugs = slugs
        self._sanitizer = sanitizer
        self._clock = clock
        self._path_prefix = article_path_prefix.rstrip("/")
        self._replaced: list[int] = []

    # --- reading ---------------------------------------------------------------

    def search(self, query: ArticleQuery, page: PageRequest, published_only: bool) -> Page[Article]:
        criteria = ArticleFilter(
            status=query.status,
            published_only=published_only,
            category_id=self._id_of(self._uow.categories, query.category),
            tag_id=self._id_of(self._uow.tags, query.tag),
            author_id=self._id_of(self._uow.authors, query.author),
            search=(query.search or "").strip()[:100] or None,
            sort=query.sort,
        )
        if -1 in (criteria.category_id, criteria.tag_id, criteria.author_id):
            return Page([], 0, page.limit, page.offset)
        return self._uow.articles.search(criteria, page)

    def get(self, slug: str, published_only: bool) -> Article:
        article = self._uow.articles.by_slug(slug)
        if article is None or (published_only and not article.is_published):
            raise NotFoundError("article", slug)
        return article

    def documents(self, article: Article) -> list[FileAttachment]:
        return self._files.attachments(OWNER_ARTICLE, article.id, ROLE_DOCUMENT)

    # --- writing ---------------------------------------------------------------

    def create(self, data: ArticleInput) -> Article:
        article = Article(title=data.title.strip())
        article.slug = self._slug_for(data.slug, article.title, None)
        self._uow.articles.add(article)
        self._apply(article, vars(data))
        return self._save(article)

    def update(self, slug: str, changes: dict[str, Any]) -> Article:
        article = self.get(slug, published_only=False)
        old_slug = article.slug
        if changes.get("title") is not None:
            article.title = str(changes["title"]).strip()
        if changes.get("slug") is not None and changes["slug"] != old_slug:
            article.slug = self._slug_for(changes["slug"], article.title, article.id)
            if article.is_published:
                self._redirect(old_slug, article.slug)
        self._apply(article, changes)
        return self._save(article)

    def delete(self, slug: str) -> None:
        article = self.get(slug, published_only=False)
        if article.is_published:
            raise RuleViolationError("article_published", "unpublish the article first")
        cover, audio = article.cover_file_id, article.audio_file_id
        self._files.remove_owner(OWNER_ARTICLE, article.id)
        self._uow.articles.delete(article)
        self._files.release(cover)
        self._files.release(audio)
        self._uow.commit()
        self._files.flush_deletions()

    def count_view(self, slug: str, visitor_hash: str) -> tuple[bool, int]:
        """(counted, view count). Drafts are not found."""
        article = self.get(slug, published_only=True)
        now = self._clock.now()
        self._uow.article_views.prune(now - VIEW_WINDOW)
        counted = self._uow.article_views.record_if_new(article.id, visitor_hash, now)
        views = self._uow.articles.increment_views(article.id) if counted else article.view_count
        self._uow.commit()
        return counted, views

    # --- helpers -----------------------------------------------------------------

    def _apply(self, article: Article, data: dict[str, Any]) -> None:
        """Copy the given fields onto the article; keys not in `data` stay as they are."""
        for name in ("seo_title", "seo_description"):
            if data.get(name) is not None:
                setattr(article, name, str(data[name]).strip())
        if data.get("body_html") is not None:
            article.body_html = self._sanitizer.clean(data["body_html"])
        if data.get("summary") is not None:
            article.summary = str(data["summary"]).strip()[:SUMMARY_MAX_LENGTH]
        if not article.summary:
            article.summary = summarize(article.body_html, AUTO_SUMMARY_LENGTH)
        if "published_at" in data and data["published_at"] is not None:
            article.published_at = data["published_at"]
        if data.get("status") is not None:
            self._set_status(article, data["status"])
        if "category" in data:
            article.category = (
                self._get_named(self._uow.categories, "category", data["category"])
                if data["category"]
                else None
            )
        if data.get("tags") is not None:
            tags = [self._get_named(self._uow.tags, "tag", s) for s in _unique(data["tags"])]
            # Same order as when the article is loaded later (models: order_by name).
            article.tags = sorted(tags, key=lambda tag: tag.name)
        if data.get("authors") is not None:
            self._set_authors(article, _unique(data["authors"]))
        self._uow.session.flush()
        if "cover_file_id" in data:
            article.cover_file_id = self._swap(
                article.cover_file_id, data["cover_file_id"], KIND_IMAGE
            )
        if "audio_file_id" in data:
            article.audio_file_id = self._swap(
                article.audio_file_id, data["audio_file_id"], KIND_AUDIO
            )
        if data.get("documents") is not None:
            items = [
                d if isinstance(d, AttachmentInput) else AttachmentInput(**d)
                for d in data["documents"]
            ]
            self._files.set_attachments(
                OWNER_ARTICLE, article.id, ROLE_DOCUMENT, KIND_DOCUMENT, items
            )

    def _swap(self, current: int | None, wanted: uuid.UUID | None, kind: str) -> int | None:
        """The new file id for a one-file field; the replaced file is released on save."""
        new = self._files.get_of_kind(wanted, kind)
        new_id = new.id if new else None
        if current is not None and current != new_id:
            self._replaced.append(current)
        return new_id

    def _save(self, article: Article) -> Article:
        if not article.title:
            raise RuleViolationError("title_required")
        # The article no longer points at the replaced files once this flush is done.
        self._uow.session.flush()
        replaced, self._replaced = self._replaced, []
        for file_id in replaced:
            self._files.release(file_id)
        self._uow.commit()
        self._files.flush_deletions()
        return article

    def _set_status(self, article: Article, status: str) -> None:
        if status not in STATUSES:
            raise RuleViolationError("status_invalid")
        article.status = status
        if status == STATUS_PUBLISHED and article.published_at is None:
            article.published_at = self._clock.now()

    def _set_authors(self, article: Article, slugs: Sequence[str]) -> None:
        authors = [self._get_named(self._uow.authors, "author", slug) for slug in slugs]
        article.author_links = [
            ArticleAuthor(author_id=author.id, author=author, position=index)
            for index, author in enumerate(authors)
        ]

    def _slug_for(self, wanted: str | None, title: str, article_id: int | None) -> str:
        repository = self._uow.articles
        if wanted:
            if not self._slugs.is_valid(wanted):
                raise RuleViolationError("slug_invalid")
            if repository.slug_taken(wanted, article_id):
                raise ConflictError("slug_taken", f"slug '{wanted}' is taken")
            return wanted
        return self._slugs.unique(title, lambda s: repository.slug_taken(s, article_id), "article")

    def _redirect(self, old_slug: str, new_slug: str) -> None:
        old_path = f"{self._path_prefix}/{old_slug}"
        new_path = f"{self._path_prefix}/{new_slug}"
        redirects = self._uow.redirects
        stale = redirects.by_source(new_path)
        if stale is not None:  # the article moves back to an address it had before
            redirects.delete(stale)
        redirects.retarget(old_path, new_path)
        existing = redirects.by_source(old_path)
        if existing is None:
            redirects.add(Redirect(source_path=old_path, target_path=new_path))
        else:
            existing.target_path = new_path

    @staticmethod
    def _get_named(repository: Any, entity: str, slug: str) -> Any:
        found = repository.by_slug(slug)
        if found is None:
            raise RuleViolationError(f"{entity}_unknown", f"{entity} '{slug}' does not exist")
        return found

    @staticmethod
    def _id_of(repository: Any, slug: str | None) -> int | None:
        """The id for a list filter; -1 when the slug names nothing (an empty result)."""
        if not slug:
            return None
        found = repository.by_slug(slug)
        return found.id if found is not None else -1


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(v for v in values if v))
