"""How the web and admin routes reach the services without knowing how they are built.

`Dependencies` holds the process-wide objects (settings, clock, file store, verifiers...), built
once by app.container. `ServiceContainer.scope()` opens one unit of work and yields a
`ServiceRegistry`: every service of one request, created on first use, all sharing that unit of
work. A new module adds one property here and its routes; nothing else changes.
"""

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property

from app.core.clock import Clock
from app.core.config import Settings
from app.integrations.captcha import CaptchaVerifier
from app.integrations.cloudflare import CachedCloudflare
from app.integrations.google_oauth import OAuthClient
from app.integrations.identity import IdentityVerifier
from app.integrations.storage import FileStorage
from app.repositories.base import Database
from app.repositories.unit_of_work import UnitOfWork
from app.service.articles import ArticleService
from app.service.auth import AuthService
from app.service.catalog import PRODUCT_PATH_PREFIX, ProductService
from app.service.cloudflare import CloudflareHistorySync, CloudflareStatsService
from app.service.documents import DocumentImporter
from app.service.files.service import FileService
from app.service.files.validators import ValidatorRegistry
from app.service.site import (
    AnalyticsService,
    AuditService,
    ContactService,
    RedirectService,
    SettingsService,
)
from app.service.taxonomy import ArtistService, AuthorService, CategoryService, TagService
from app.service.text import HtmlSanitizer, SlugGenerator
from app.service.users import UserService


@dataclass(frozen=True)
class Dependencies:
    settings: Settings
    database: Database
    clock: Clock
    storage: FileStorage | None
    validators: ValidatorRegistry
    identity: IdentityVerifier
    oauth: OAuthClient
    captcha: CaptchaVerifier
    slugs: SlugGenerator
    sanitizer: HtmlSanitizer
    importer: DocumentImporter
    # Spec 0002: None when the Cloudflare settings are missing (the panel says how to turn it on).
    cloudflare: CachedCloudflare | None = None


class ServiceRegistry:
    def __init__(self, uow: UnitOfWork, deps: Dependencies) -> None:
        self.uow = uow
        self._deps = deps

    @property
    def documents(self) -> DocumentImporter:
        return self._deps.importer

    @cached_property
    def auth(self) -> AuthService:
        d = self._deps
        return AuthService(self.uow, d.oauth, d.identity, d.settings, d.clock)

    @cached_property
    def users(self) -> UserService:
        return UserService(self.uow, self._deps.clock)

    @cached_property
    def files(self) -> FileService:
        d = self._deps
        return FileService(
            self.uow, d.storage, d.validators, d.settings.storage_public_base_url, d.clock
        )

    @cached_property
    def categories(self) -> CategoryService:
        return CategoryService(self.uow, self._deps.slugs)

    @cached_property
    def tags(self) -> TagService:
        return TagService(self.uow, self._deps.slugs)

    @cached_property
    def authors(self) -> AuthorService:
        return AuthorService(self.uow, self._deps.slugs, self.files)

    @cached_property
    def artists(self) -> ArtistService:
        return ArtistService(self.uow, self._deps.slugs, self.files)

    @cached_property
    def articles(self) -> ArticleService:
        d = self._deps
        return ArticleService(
            self.uow, self.files, d.slugs, d.sanitizer, d.clock, d.settings.article_path_prefix
        )

    @cached_property
    def products(self) -> ProductService:
        d = self._deps
        return ProductService(
            self.uow, self.files, d.slugs, d.sanitizer, d.clock, PRODUCT_PATH_PREFIX
        )

    @cached_property
    def contact(self) -> ContactService:
        return ContactService(self.uow, self._deps.captcha, self._deps.clock)

    @cached_property
    def settings(self) -> SettingsService:
        return SettingsService(self.uow)

    @cached_property
    def redirects(self) -> RedirectService:
        return RedirectService(self.uow, self._deps.clock)

    @cached_property
    def analytics(self) -> AnalyticsService:
        return AnalyticsService(self.uow, self._deps.clock)

    @cached_property
    def cloudflare(self) -> CloudflareStatsService:
        return CloudflareStatsService(self._deps.cloudflare, self._deps.clock, self.uow)

    @cached_property
    def cloudflare_history(self) -> CloudflareHistorySync:
        return CloudflareHistorySync(self.uow, self._deps.cloudflare, self._deps.clock)

    @cached_property
    def audit(self) -> AuditService:
        return AuditService(self.uow)

    @property
    def public_base_url(self) -> str:
        return self._deps.settings.public_base_url.rstrip("/")

    def database_ok(self) -> bool:
        return self._deps.database.ping()


class ServiceContainer:
    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    @property
    def settings(self) -> Settings:
        return self.deps.settings

    @contextlib.contextmanager
    def scope(self) -> Iterator[ServiceRegistry]:
        with UnitOfWork(self.deps.database) as uow:
            yield ServiceRegistry(uow, self.deps)

    def close(self) -> None:
        self.deps.database.dispose()
