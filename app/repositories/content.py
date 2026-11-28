from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Select, delete, exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.pagination import Page, PageRequest
from app.models.base import STATUS_PUBLISHED
from app.models.catalog import Artist, Product
from app.models.content import (
    Article,
    ArticleAuthor,
    ArticleView,
    Author,
    Category,
    Tag,
    article_tags,
)
from app.repositories.base import SqlRepository, like_pattern

ArticleSort = Literal["published", "created", "views", "title"]
_ARTICLE_ORDER: dict[str, tuple[Any, ...]] = {
    "published": (Article.published_at.desc().nulls_last(),),
    "created": (Article.created_at.desc(),),
    "views": (Article.view_count.desc(),),
    "title": (Article.title.asc(),),
}


@dataclass(frozen=True)
class ArticleFilter:
    status: str | None = None
    published_only: bool = False
    category_id: int | None = None
    tag_id: int | None = None
    author_id: int | None = None
    search: str | None = None
    sort: ArticleSort = "published"


class SluggedRepository[T: (Category, Tag, Author, Article, Artist)](SqlRepository[T]):
    def by_slug(self, slug: str) -> T | None:
        return self.get_by(slug=slug)

    def slug_taken(self, slug: str, except_id: int | None = None) -> bool:
        query = select(self.model.id).where(self.model.slug == slug)
        if except_id is not None:
            query = query.where(self.model.id != except_id)
        return self.session.scalar(query) is not None


class CategoryRepository(SluggedRepository[Category]):
    model = Category

    def list_all(self) -> list[Category]:
        return list(
            self.session.scalars(select(Category).order_by(Category.position, Category.name))
        )

    def has_children(self, category_id: int) -> bool:
        return self.exists(parent_id=category_id)

    def is_used(self, category_id: int) -> bool:
        """Used by an article or (spec 0003) a product."""
        query = select(
            exists().where(Article.category_id == category_id)
            | exists().where(Product.category_id == category_id)
        )
        return bool(self.session.scalar(query))

    def subtree_ids(self, category_id: int) -> list[int]:
        """The category and every category below it (stops on a loop)."""
        rows = self.session.execute(select(Category.id, Category.parent_id)).all()
        children: dict[int, list[int]] = {}
        for row_id, parent_id in rows:
            if parent_id is not None:
                children.setdefault(parent_id, []).append(row_id)
        found: list[int] = []
        pending = [category_id]
        while pending:
            current = pending.pop()
            if current in found:
                continue
            found.append(current)
            pending.extend(children.get(current, []))
        return found

    def ancestors_of(self, category_id: int) -> list[int]:
        """Ids from the parent up to the root (stops on a loop)."""
        chain: list[int] = []
        current = self.get(category_id)
        while (
            current is not None and current.parent_id is not None and current.parent_id not in chain
        ):
            chain.append(current.parent_id)
            current = self.get(current.parent_id)
        return chain


class TagRepository(SluggedRepository[Tag]):
    model = Tag

    def list_all(self) -> list[Tag]:
        return list(self.session.scalars(select(Tag).order_by(Tag.name)))

    def is_used(self, tag_id: int) -> bool:
        query = select(exists().where(article_tags.c.tag_id == tag_id))
        return bool(self.session.scalar(query))


class AuthorRepository(SluggedRepository[Author]):
    model = Author

    def list_all(self) -> list[Author]:
        return list(self.session.scalars(select(Author).order_by(Author.name)).unique())

    def is_used(self, author_id: int) -> bool:
        query = select(exists().where(ArticleAuthor.author_id == author_id))
        return bool(self.session.scalar(query))


class ArticleRepository(SluggedRepository[Article]):
    model = Article

    def search(self, criteria: ArticleFilter, page: PageRequest) -> Page[Article]:
        return self.paginate(self._query(criteria), page)

    def _query(self, criteria: ArticleFilter) -> Select[Any]:
        query = select(Article)
        if criteria.published_only:
            query = query.where(Article.status == STATUS_PUBLISHED)
        elif criteria.status is not None:
            query = query.where(Article.status == criteria.status)
        if criteria.category_id is not None:
            query = query.where(Article.category_id == criteria.category_id)
        if criteria.tag_id is not None:
            query = query.where(
                exists().where(
                    article_tags.c.article_id == Article.id,
                    article_tags.c.tag_id == criteria.tag_id,
                )
            )
        if criteria.author_id is not None:
            query = query.where(
                exists().where(
                    ArticleAuthor.article_id == Article.id,
                    ArticleAuthor.author_id == criteria.author_id,
                )
            )
        if criteria.search:
            query = query.where(Article.title.ilike(like_pattern(criteria.search), escape="\\"))
        return query.order_by(*_ARTICLE_ORDER[criteria.sort], Article.id.desc())

    def increment_views(self, article_id: int) -> int:
        statement = (
            update(Article)
            .where(Article.id == article_id)
            .values(view_count=Article.view_count + 1)
            .returning(Article.view_count)
            .execution_options(synchronize_session=False)
        )
        return int(self.session.execute(statement).scalar_one())


class ArticleViewRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record_if_new(self, article_id: int, visitor_hash: str, now: datetime) -> bool:
        """True when this visitor had no counted view of the article in the window."""
        statement = (
            insert(ArticleView)
            .values(article_id=article_id, visitor_hash=visitor_hash, seen_at=now)
            .on_conflict_do_nothing()
            .returning(ArticleView.article_id)
        )
        return self.session.execute(statement).first() is not None

    def prune(self, older_than: datetime) -> None:
        self.session.execute(delete(ArticleView).where(ArticleView.seen_at < older_than))
