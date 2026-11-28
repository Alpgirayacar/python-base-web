"""SQLAlchemy models. Importing this package registers every table on `Base.metadata`."""

from app.models.base import STATUS_DRAFT, STATUS_PUBLISHED, STATUSES, Base, Entity
from app.models.catalog import Artist, Product
from app.models.content import Article, ArticleAuthor, ArticleView, Author, Category, Tag
from app.models.files import FileAttachment, StoredFile
from app.models.site import (
    CloudflareDailyStat,
    ContactMessage,
    Redirect,
    SiteEventDaily,
    SiteSetting,
)
from app.models.users import AdminUser, AuditLog, AuthSession

__all__ = [
    "STATUSES",
    "STATUS_DRAFT",
    "STATUS_PUBLISHED",
    "AdminUser",
    "Article",
    "ArticleAuthor",
    "ArticleView",
    "Artist",
    "AuditLog",
    "AuthSession",
    "Author",
    "Base",
    "Category",
    "CloudflareDailyStat",
    "ContactMessage",
    "Entity",
    "FileAttachment",
    "Product",
    "Redirect",
    "SiteEventDaily",
    "SiteSetting",
    "StoredFile",
    "Tag",
]
