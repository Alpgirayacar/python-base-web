"""Database access building blocks: the engine owner, a generic repository, the unit of work.

Repositories only read and write rows; they never decide business rules (that is app.service) and
never commit: the unit of work commits once, at the end of a use case.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, create_engine, func, literal, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.pagination import Page, PageRequest
from app.models.base import Base

# Fail fast instead of hanging when the database host is unreachable.
CONNECT_TIMEOUT_SECONDS = 3


class Database:
    """Owns the engine and hands out sessions. One instance per process (app.container)."""

    def __init__(self, url: str) -> None:
        self._engine = create_engine(
            url, pool_pre_ping=True, connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS}
        )
        self._sessions = sessionmaker(bind=self._engine, expire_on_commit=False)

    def session(self) -> Session:
        return self._sessions()

    def ping(self) -> bool:
        try:
            with self._engine.connect() as connection:
                connection.execute(select(literal(1)))
        except SQLAlchemyError:
            return False
        return True

    def dispose(self) -> None:
        self._engine.dispose()


class SqlRepository[T: Base]:
    """CRUD every table needs. Subclasses set `model` and add their own queries."""

    model: type[T]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, row_id: int) -> T | None:
        return self.session.get(self.model, row_id)

    def get_by(self, **filters: Any) -> T | None:
        return self.session.scalars(select(self.model).filter_by(**filters).limit(1)).first()

    def get_many(self, row_ids: Sequence[int]) -> list[T]:
        if not row_ids:
            return []
        primary = self.model.__mapper__.primary_key[0]
        return list(self.session.scalars(select(self.model).where(primary.in_(row_ids))))

    def exists(self, **filters: Any) -> bool:
        return self.get_by(**filters) is not None

    def add(self, row: T) -> T:
        self.session.add(row)
        self.session.flush()
        return row

    def delete(self, row: T) -> None:
        self.session.delete(row)
        self.session.flush()

    def count(self, query: Select[Any] | None = None) -> int:
        query = query if query is not None else select(self.model)
        return self.session.scalar(select(func.count()).select_from(query.subquery())) or 0

    def paginate(self, query: Select[Any], page: PageRequest) -> Page[T]:
        total = self.count(query)
        items: list[T] = list(
            self.session.scalars(query.offset(page.offset).limit(page.limit)).unique()
        )
        return Page(items, total, page.limit, page.offset)


def like_pattern(text: str) -> str:
    """A LIKE pattern that matches `text` literally anywhere (escape character: backslash)."""
    literal_text = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{literal_text}%"
