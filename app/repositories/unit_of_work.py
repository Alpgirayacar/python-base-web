"""One database transaction and every repository working inside it.

A use case gets one `UnitOfWork`, uses its repositories, and calls `commit()` once. Leaving the
`with` block without a commit rolls everything back, so a failed use case never half-writes.
"""

from types import TracebackType
from typing import Self

from app.repositories.base import Database
from app.repositories.catalog import ArtistRepository, ProductRepository
from app.repositories.content import (
    ArticleRepository,
    ArticleViewRepository,
    AuthorRepository,
    CategoryRepository,
    TagRepository,
)
from app.repositories.files import FileAttachmentRepository, StoredFileRepository
from app.repositories.site import (
    CloudflareStatRepository,
    ContactMessageRepository,
    RedirectRepository,
    SiteEventRepository,
    SiteSettingRepository,
)
from app.repositories.users import (
    AdminUserRepository,
    AuditLogRepository,
    AuthSessionRepository,
)


class UnitOfWork:
    def __init__(self, database: Database) -> None:
        self.session = database.session()
        self.users = AdminUserRepository(self.session)
        self.auth_sessions = AuthSessionRepository(self.session)
        self.audit_log = AuditLogRepository(self.session)
        self.files = StoredFileRepository(self.session)
        self.attachments = FileAttachmentRepository(self.session)
        self.categories = CategoryRepository(self.session)
        self.tags = TagRepository(self.session)
        self.authors = AuthorRepository(self.session)
        self.articles = ArticleRepository(self.session)
        self.article_views = ArticleViewRepository(self.session)
        self.products = ProductRepository(self.session)
        self.artists = ArtistRepository(self.session)
        self.contact_messages = ContactMessageRepository(self.session)
        self.settings = SiteSettingRepository(self.session)
        self.redirects = RedirectRepository(self.session)
        self.site_events = SiteEventRepository(self.session)
        self.cloudflare_stats = CloudflareStatRepository(self.session)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            self.rollback()
        self.close()
