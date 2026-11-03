"""Editorial content: articles and their taxonomy (categories, tags, authors).

An article belongs to at most one category (categories form a tree), has any number of tags and
an ordered list of authors. Its body is HTML that the service layer has already cleaned with an
allow-list. Cover, audio and attached documents are stored files (app.models.files).
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    NAME_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    Base,
    Entity,
    PublishableMixin,
    SlugMixin,
    TimestampMixin,
    not_blank,
    publishable_checks,
    slug_format,
)
from app.models.files import StoredFile

SUMMARY_MAX_LENGTH = 500
SEO_TITLE_MAX_LENGTH = 70
SEO_DESCRIPTION_MAX_LENGTH = 160
VISITOR_HASH_LENGTH = 64


class Category(SlugMixin, TimestampMixin, Entity):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    description: Mapped[str] = mapped_column(Text, default="")
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)


class Tag(SlugMixin, TimestampMixin, Entity):
    __tablename__ = "tags"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))


class Author(SlugMixin, TimestampMixin, Entity):
    __tablename__ = "authors"
    __table_args__ = (
        CheckConstraint(not_blank("name"), name="name_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    title: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")
    bio: Mapped[str] = mapped_column(Text, default="")
    avatar_file_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="SET NULL")
    )

    avatar: Mapped[StoredFile | None] = relationship(lazy="joined")


article_tags = Table(
    "article_tags",
    Base.metadata,
    Column(
        "article_id",
        BigInteger,
        ForeignKey("articles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("tag_id", BigInteger, ForeignKey("tags.id", ondelete="RESTRICT"), primary_key=True),
)


class ArticleAuthor(Base):
    """An author of an article, in the order they are credited."""

    __tablename__ = "article_authors"
    __table_args__ = (CheckConstraint("position >= 0", name="position_not_negative"),)

    article_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True
    )
    author_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("authors.id", ondelete="RESTRICT"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)

    author: Mapped[Author] = relationship(lazy="joined")


class Article(SlugMixin, PublishableMixin, TimestampMixin, Entity):
    __tablename__ = "articles"
    __table_args__ = (
        CheckConstraint(not_blank("title"), name="title_not_blank"),
        CheckConstraint(slug_format(), name="slug_format"),
        CheckConstraint(publishable_checks()[0], name="status_valid"),
        CheckConstraint(publishable_checks()[1], name="published_has_date"),
        CheckConstraint("view_count >= 0", name="view_count_not_negative"),
        Index("ix_articles_status_published_at", "status", "published_at"),
    )

    title: Mapped[str] = mapped_column(String(TITLE_MAX_LENGTH))
    summary: Mapped[str] = mapped_column(String(SUMMARY_MAX_LENGTH), default="")
    body_html: Mapped[str] = mapped_column(Text, default="")
    seo_title: Mapped[str] = mapped_column(String(SEO_TITLE_MAX_LENGTH), default="")
    seo_description: Mapped[str] = mapped_column(String(SEO_DESCRIPTION_MAX_LENGTH), default="")
    category_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    cover_file_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    audio_file_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    view_count: Mapped[int] = mapped_column(BigInteger, default=0)

    category: Mapped[Category | None] = relationship(lazy="joined")
    cover: Mapped[StoredFile | None] = relationship(foreign_keys=[cover_file_id], lazy="joined")
    audio: Mapped[StoredFile | None] = relationship(foreign_keys=[audio_file_id], lazy="joined")
    tags: Mapped[list[Tag]] = relationship(
        secondary=article_tags, lazy="selectin", order_by=Tag.name
    )
    author_links: Mapped[list[ArticleAuthor]] = relationship(
        lazy="selectin",
        order_by=ArticleAuthor.position,
        cascade="all, delete-orphan",
    )

    @property
    def authors(self) -> list[Author]:
        return [link.author for link in self.author_links]


class ArticleView(Base):
    """De-duplication of the view counter: one count per visitor hash per window."""

    __tablename__ = "article_views"

    article_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True
    )
    visitor_hash: Mapped[str] = mapped_column(String(VISITOR_HASH_LENGTH), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
