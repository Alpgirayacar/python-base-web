"""Categories (a tree), tags, authors and (spec 0004) artists: named, slugged records that
articles and products point to.

They share one life cycle (`NamedEntityService`): the slug comes from the name unless one is
given, stays unique, and a record still used by an article cannot be deleted.
"""

from abc import ABC, abstractmethod
from typing import Any

from app.core.errors import ConflictError, NotFoundError, RuleViolationError
from app.models.catalog import Artist
from app.models.content import Author, Category, Tag
from app.models.files import KIND_IMAGE
from app.repositories.catalog import ArtistRepository
from app.repositories.content import (
    AuthorRepository,
    CategoryRepository,
    SluggedRepository,
    TagRepository,
)
from app.repositories.unit_of_work import UnitOfWork
from app.service.files.service import FileService
from app.service.text import SlugGenerator


class NamedEntityService[T: (Category, Tag, Author, Artist)](ABC):
    entity_name: str

    def __init__(self, uow: UnitOfWork, slugs: SlugGenerator) -> None:
        self._uow = uow
        self._slugs = slugs

    @property
    @abstractmethod
    def repository(self) -> SluggedRepository[T]: ...

    @abstractmethod
    def _new(self, fields: dict[str, Any]) -> T: ...

    def list_all(self) -> list[T]:
        return self.repository.list_all()  # type: ignore[attr-defined, no-any-return]

    def get(self, slug: str) -> T:
        found = self.repository.by_slug(slug)
        if found is None:
            raise NotFoundError(self.entity_name, slug)
        return found

    def create(self, fields: dict[str, Any]) -> T:
        fields = dict(fields)
        fields["slug"] = self._slug_for(fields.pop("slug", None), fields["name"], None)
        row = self.repository.add(self._new(fields))
        self._after_write(row, fields)
        self._uow.commit()
        return row

    def update(self, slug: str, fields: dict[str, Any]) -> T:
        row = self.get(slug)
        fields = dict(fields)
        if "slug" in fields and fields["slug"] is not None:
            row.slug = self._slug_for(fields.pop("slug"), row.name, row.id)
        fields.pop("slug", None)
        for name, value in fields.items():
            if hasattr(row, name) and not name.endswith("_file_id"):
                setattr(row, name, value)
        self._after_write(row, fields)
        self._uow.commit()
        return row

    def delete(self, slug: str) -> None:
        row = self.get(slug)
        if self.repository.is_used(row.id):  # type: ignore[attr-defined]
            raise ConflictError(f"{self.entity_name}_in_use", "still used by content")
        self._before_delete(row)
        self.repository.delete(row)
        self._uow.commit()

    def _slug_for(self, wanted: str | None, name: str, row_id: int | None) -> str:
        if wanted:
            if not self._slugs.is_valid(wanted):
                raise RuleViolationError("slug_invalid")
            if self.repository.slug_taken(wanted, row_id):
                raise ConflictError("slug_taken", f"slug '{wanted}' is taken")
            return wanted
        return self._slugs.unique(name, lambda s: self.repository.slug_taken(s, row_id))

    def _after_write(self, row: T, fields: dict[str, Any]) -> None:  # noqa: B027 (optional hook)
        """Hook for subclasses (file links, tree rules)."""

    def _before_delete(self, row: T) -> None:  # noqa: B027 (optional hook)
        """Hook for subclasses."""


class CategoryService(NamedEntityService[Category]):
    entity_name = "category"

    @property
    def repository(self) -> CategoryRepository:
        return self._uow.categories

    def _new(self, fields: dict[str, Any]) -> Category:
        return Category(**{k: v for k, v in fields.items() if k != "parent_slug"})

    def create(self, fields: dict[str, Any]) -> Category:
        fields = dict(fields)
        fields["parent_id"] = self._parent_id(fields.pop("parent_slug", None))
        return super().create(fields)

    def update(self, slug: str, fields: dict[str, Any]) -> Category:
        fields = dict(fields)
        if "parent_slug" in fields:
            row = self.get(slug)
            parent_id = self._parent_id(fields.pop("parent_slug"))
            if parent_id is not None and (
                parent_id == row.id or row.id in self._uow.categories.ancestors_of(parent_id)
            ):
                raise RuleViolationError("category_loop", "a category cannot be under itself")
            fields["parent_id"] = parent_id
        return super().update(slug, fields)

    def delete(self, slug: str) -> None:
        row = self.get(slug)
        if self._uow.categories.has_children(row.id):
            raise ConflictError("category_has_children", "move or delete its subcategories first")
        super().delete(slug)

    def _parent_id(self, parent_slug: str | None) -> int | None:
        return self.get(parent_slug).id if parent_slug else None


class TagService(NamedEntityService[Tag]):
    entity_name = "tag"

    @property
    def repository(self) -> TagRepository:
        return self._uow.tags

    def _new(self, fields: dict[str, Any]) -> Tag:
        return Tag(**fields)


class PortraitService[T: (Author, Artist)](NamedEntityService[T]):
    """A person with a photo (authors, artists): a replaced or removed photo is released."""

    def __init__(self, uow: UnitOfWork, slugs: SlugGenerator, files: FileService) -> None:
        super().__init__(uow, slugs)
        self._files = files

    def _after_write(self, row: T, fields: dict[str, Any]) -> None:
        if "avatar_file_id" not in fields:
            return
        avatar = self._files.get_of_kind(fields["avatar_file_id"], KIND_IMAGE)
        previous = row.avatar_file_id
        row.avatar_file_id = avatar.id if avatar else None
        row.avatar = avatar
        if previous != row.avatar_file_id:
            self._files.release(previous)

    def _before_delete(self, row: T) -> None:
        previous = row.avatar_file_id
        row.avatar_file_id = None
        self._files.release(previous)

    def create(self, fields: dict[str, Any]) -> T:
        row = NamedEntityService.create(self, fields)
        self._files.flush_deletions()
        return row

    def update(self, slug: str, fields: dict[str, Any]) -> T:
        row = NamedEntityService.update(self, slug, fields)
        self._files.flush_deletions()
        return row

    def delete(self, slug: str) -> None:
        super().delete(slug)
        self._files.flush_deletions()


class AuthorService(PortraitService[Author]):
    entity_name = "author"

    @property
    def repository(self) -> AuthorRepository:
        return self._uow.authors

    def _new(self, fields: dict[str, Any]) -> Author:
        return Author(**{k: v for k, v in fields.items() if k != "avatar_file_id"})


class ArtistService(PortraitService[Artist]):
    """Spec 0004: the makers of the works; one with works cannot be deleted."""

    entity_name = "artist"

    @property
    def repository(self) -> ArtistRepository:
        return self._uow.artists

    def _new(self, fields: dict[str, Any]) -> Artist:
        return Artist(**{k: v for k, v in fields.items() if k != "avatar_file_id"})

    def with_published_works(self) -> list[Artist]:
        return self._uow.artists.with_published_works()
