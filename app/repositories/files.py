import uuid
from datetime import datetime

from sqlalchemy import delete, exists, or_, select

from app.models.catalog import Artist, Product
from app.models.content import Article, Author
from app.models.files import FileAttachment, StoredFile
from app.repositories.base import SqlRepository


class StoredFileRepository(SqlRepository[StoredFile]):
    model = StoredFile

    def by_public_id(self, public_id: uuid.UUID) -> StoredFile | None:
        return self.get_by(public_id=public_id)

    def by_key(self, key: str) -> StoredFile | None:
        return self.get_by(key=key)

    def _referenced(self) -> list[object]:
        """Every place a file can be linked from. A new FK column to stored_files goes here."""
        return [
            exists().where(Article.cover_file_id == StoredFile.id),
            exists().where(Article.audio_file_id == StoredFile.id),
            exists().where(Author.avatar_file_id == StoredFile.id),
            exists().where(Product.cover_file_id == StoredFile.id),
            exists().where(Artist.avatar_file_id == StoredFile.id),
            exists().where(FileAttachment.file_id == StoredFile.id),
        ]

    def is_referenced(self, file_id: int) -> bool:
        query = select(StoredFile.id).where(StoredFile.id == file_id, or_(*self._referenced()))  # type: ignore[arg-type]
        return self.session.scalar(query) is not None

    def orphans(self, created_before: datetime, limit: int = 500) -> list[StoredFile]:
        """Files nothing links to (an upload whose form was never saved, say)."""
        query = (
            select(StoredFile)
            .where(StoredFile.created_at < created_before)
            .where(~or_(*self._referenced()))  # type: ignore[arg-type]
            .order_by(StoredFile.id)
            .limit(limit)
        )
        return list(self.session.scalars(query))


class FileAttachmentRepository(SqlRepository[FileAttachment]):
    model = FileAttachment

    def for_owner(
        self, owner_type: str, owner_id: int, role: str | None = None
    ) -> list[FileAttachment]:
        query = select(FileAttachment).where(
            FileAttachment.owner_type == owner_type, FileAttachment.owner_id == owner_id
        )
        if role is not None:
            query = query.where(FileAttachment.role == role)
        query = query.order_by(FileAttachment.role, FileAttachment.position, FileAttachment.id)
        return list(self.session.scalars(query).unique())

    def delete_for_owner(self, owner_type: str, owner_id: int, role: str | None = None) -> None:
        statement = delete(FileAttachment).where(
            FileAttachment.owner_type == owner_type, FileAttachment.owner_id == owner_id
        )
        if role is not None:
            statement = statement.where(FileAttachment.role == role)
        self.session.execute(statement)
