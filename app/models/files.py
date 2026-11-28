"""The file store's catalogue: one row per stored file, and the links from entities to files.

A file is stored under a random key (never the uploader's name); the database keeps the key, not
the URL, so moving the store or the CDN never touches the data. An entity links files in two ways:

- one file in one role: a foreign key column on the entity (`articles.cover_file_id`);
- any number of files in a role: rows in `file_attachments` (owner type + owner id + role +
  position), e.g. the documents attached to an article.

`OWNER_TYPES` lists who may own attachments; adding an owner is one constant and one migration.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    NAME_MAX_LENGTH,
    STORAGE_KEY_MAX_LENGTH,
    Entity,
    one_of,
)

KIND_IMAGE = "image"
KIND_AUDIO = "audio"
KIND_DOCUMENT = "document"
FILE_KINDS = (KIND_IMAGE, KIND_AUDIO, KIND_DOCUMENT)

OWNER_ARTICLE = "article"
OWNER_PRODUCT = "product"
OWNER_TYPES = (OWNER_ARTICLE, OWNER_PRODUCT)

ROLE_DOCUMENT = "document"
ROLE_GALLERY = "gallery"
ATTACHMENT_ROLES = (ROLE_DOCUMENT, ROLE_GALLERY)

CONTENT_TYPE_MAX_LENGTH = 100


class StoredFile(Entity):
    __tablename__ = "stored_files"
    __table_args__ = (
        CheckConstraint(one_of("kind", FILE_KINDS), name="kind_valid"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
    )

    # The public identifier (API, URLs); the numeric id stays internal.
    public_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(STORAGE_KEY_MAX_LENGTH), unique=True)
    kind: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    content_type: Mapped[str] = mapped_column(String(CONTENT_TYPE_MAX_LENGTH))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    # A cleaned version of the uploader's file name: shown and offered on download, never a path.
    original_name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    uploaded_by: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FileAttachment(Entity):
    __tablename__ = "file_attachments"
    __table_args__ = (
        CheckConstraint(one_of("owner_type", OWNER_TYPES), name="owner_type_valid"),
        CheckConstraint(one_of("role", ATTACHMENT_ROLES), name="role_valid"),
        CheckConstraint("position >= 0", name="position_not_negative"),
        UniqueConstraint(
            "owner_type", "owner_id", "file_id", name="uq_file_attachments_owner_file"
        ),
    )

    owner_type: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    owner_id: Mapped[int] = mapped_column(BigInteger, index=True)
    file_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("stored_files.id", ondelete="RESTRICT"), index=True
    )
    role: Mapped[str] = mapped_column(String(CODE_MAX_LENGTH))
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), default="")

    file: Mapped[StoredFile] = relationship(lazy="joined")
