"""Stored files: upload, look-up, links to entities, clean-up.

Order of operations keeps the store and the catalogue consistent:
- upload: the bytes go to the store first, then the row is written; if the row fails, the bytes
  are removed again.
- release: a file no longer linked from anywhere loses its row in the same transaction as the
  change that unlinked it; its bytes are removed only after that transaction committed
  (`flush_deletions`), so a rolled-back change never loses a file.
"""

import hashlib
import logging
import re
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from app.core.clock import Clock
from app.core.errors import ConflictError, NotFoundError, ServiceUnavailableError
from app.integrations.storage import FileStorage, StorageError, safe_download_name
from app.models.files import (
    KIND_AUDIO,
    KIND_DOCUMENT,
    KIND_IMAGE,
    FileAttachment,
    StoredFile,
)
from app.repositories.unit_of_work import UnitOfWork
from app.service.files.validators import FileRejectedError, ValidatorRegistry

logger = logging.getLogger("app.files")

NAME_LIMIT = 150
_UNSAFE_NAME = re.compile(r"[^\w .()-]+", re.UNICODE)
ORPHAN_GRACE = timedelta(hours=24)


# The file kinds under names the HTTP layers may import (they may not import app.models: FD-2).
IMAGE = KIND_IMAGE
AUDIO = KIND_AUDIO
DOCUMENT = KIND_DOCUMENT


@dataclass(frozen=True)
class FileContent:
    """A stored file's bytes and how to serve them (the development /media route)."""

    data: bytes
    content_type: str
    download_name: str
    is_document: bool


@dataclass(frozen=True)
class AttachmentInput:
    file_id: uuid.UUID
    title: str = ""


class FileService:
    def __init__(
        self,
        uow: UnitOfWork,
        storage: FileStorage | None,
        validators: ValidatorRegistry,
        public_base_url: str,
        clock: Clock,
    ) -> None:
        self._uow = uow
        self._storage = storage
        self._validators = validators
        self._base = public_base_url.rstrip("/")
        self._clock = clock
        self._pending_deletions: list[str] = []

    # --- reading -------------------------------------------------------------

    def url(self, file: StoredFile | None) -> str | None:
        return f"{self._base}/{file.key}" if file is not None else None

    def get(self, public_id: uuid.UUID) -> StoredFile:
        found = self._uow.files.by_public_id(public_id)
        if found is None:
            raise NotFoundError("file", public_id)
        return found

    def get_of_kind(self, public_id: uuid.UUID | None, kind: str) -> StoredFile | None:
        """The file for an entity's file field: it must exist and be of the expected kind."""
        if public_id is None:
            return None
        found = self.get(public_id)
        if found.kind != kind:
            raise FileRejectedError("file_kind_mismatch", f"expected a file of kind '{kind}'")
        return found

    def max_bytes(self, kind: str) -> int:
        return self._validators.max_bytes(kind)

    def read(self, key: str) -> FileContent:
        """The bytes of a catalogued file. A key that is not in the catalogue is not found, even
        if the store has it: only files we checked on upload are ever served."""
        storage = self._require_storage()
        found = self._uow.files.by_key(key)
        if found is None:
            raise NotFoundError("file", key)
        try:
            data = storage.get(found.key)
        except StorageError:
            raise NotFoundError("file", key) from None
        return FileContent(
            data=data,
            content_type=found.content_type,
            download_name=safe_download_name(found.original_name),
            is_document=found.kind == KIND_DOCUMENT,
        )

    # --- writing -------------------------------------------------------------

    def upload(self, kind: str, data: bytes, original_name: str, uploaded_by: str) -> StoredFile:
        storage = self._require_storage()
        checked = self._validators.for_kind(kind).validate(data)
        now = self._clock.now()
        key = f"{kind}/{now:%Y/%m}/{secrets.token_urlsafe(16)}.{checked.extension}"
        name = self._clean_name(original_name, checked.extension)
        try:
            storage.put(key, checked.data, checked.content_type, download_name=name)
        except StorageError:
            logger.exception("file store refused an upload")
            raise ServiceUnavailableError("storage_unavailable") from None
        row = StoredFile(
            key=key,
            kind=kind,
            content_type=checked.content_type,
            size_bytes=len(checked.data),
            sha256=hashlib.sha256(checked.data).hexdigest(),
            original_name=name,
            width=checked.width,
            height=checked.height,
            duration_seconds=checked.duration_seconds,
            uploaded_by=uploaded_by,
        )
        try:
            self._uow.files.add(row)
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            self._delete_quietly(key)
            raise
        return row

    def delete(self, public_id: uuid.UUID) -> None:
        found = self.get(public_id)
        if self._uow.files.is_referenced(found.id):
            raise ConflictError("file_in_use", "the file is still linked from content")
        self._uow.files.delete(found)
        self._pending_deletions.append(found.key)
        self._uow.commit()
        self.flush_deletions()

    def discard(self, public_ids: Sequence[uuid.UUID]) -> None:
        """Undo uploads whose form failed: roll the failed change back, then remove the files
        nothing links to (the caller re-shows the form; the abandoned uploads must not linger)."""
        self._uow.rollback()
        # Releases of the failed change were rolled back with it: their bytes must stay.
        self._pending_deletions = []
        for public_id in public_ids:
            found = self._uow.files.by_public_id(public_id)
            if found is None or self._uow.files.is_referenced(found.id):
                continue
            self._uow.files.delete(found)
            self._pending_deletions.append(found.key)
        self._uow.commit()
        self.flush_deletions()

    def release(self, file_id: int | None) -> None:
        """Drop a file nothing links to any more (call after unlinking, before the commit)."""
        if file_id is None:
            return
        self._uow.session.flush()
        found = self._uow.files.get(file_id)
        if found is None or self._uow.files.is_referenced(file_id):
            return
        self._uow.files.delete(found)
        self._pending_deletions.append(found.key)

    def flush_deletions(self) -> None:
        """Remove the bytes of released files; call right after the commit."""
        keys, self._pending_deletions = self._pending_deletions, []
        for key in keys:
            self._delete_quietly(key)

    # --- attachments (many files of one role per owner) ------------------------

    def attachments(self, owner_type: str, owner_id: int, role: str) -> list[FileAttachment]:
        return self._uow.attachments.for_owner(owner_type, owner_id, role)

    def set_attachments(
        self,
        owner_type: str,
        owner_id: int,
        role: str,
        kind: str,
        items: Sequence[AttachmentInput],
    ) -> None:
        """Replace the owner's files in `role` with `items`, in that order."""
        previous = {a.file_id for a in self._uow.attachments.for_owner(owner_type, owner_id, role)}
        self._uow.attachments.delete_for_owner(owner_type, owner_id, role)
        seen: set[int] = set()
        for position, item in enumerate(items):
            file = self.get_of_kind(item.file_id, kind)
            if file is None or file.id in seen:
                continue
            seen.add(file.id)
            self._uow.attachments.add(
                FileAttachment(
                    owner_type=owner_type,
                    owner_id=owner_id,
                    file_id=file.id,
                    role=role,
                    position=position,
                    title=item.title.strip()[:NAME_LIMIT],
                )
            )
        for file_id in previous - seen:
            self.release(file_id)

    def remove_owner(self, owner_type: str, owner_id: int) -> None:
        """Before an owner is deleted: unlink and release all its attachments."""
        previous = {a.file_id for a in self._uow.attachments.for_owner(owner_type, owner_id)}
        self._uow.attachments.delete_for_owner(owner_type, owner_id)
        for file_id in previous:
            self.release(file_id)

    # --- maintenance -----------------------------------------------------------

    def purge_orphans(self) -> int:
        """Remove files nothing has linked to for ORPHAN_GRACE (abandoned uploads)."""
        orphans = self._uow.files.orphans(self._clock.now() - ORPHAN_GRACE)
        for orphan in orphans:
            self._uow.files.delete(orphan)
            self._pending_deletions.append(orphan.key)
        self._uow.commit()
        self.flush_deletions()
        return len(orphans)

    # --- helpers ----------------------------------------------------------------

    def _require_storage(self) -> FileStorage:
        if self._storage is None:
            raise ServiceUnavailableError("storage_not_configured")
        return self._storage

    def _delete_quietly(self, key: str) -> None:
        if self._storage is None:
            return
        try:
            self._storage.delete(key)
        except StorageError:
            # The row is gone; a leftover blob is harmless and found by a store audit.
            logger.warning("stored file could not be removed", extra={"key": key})

    @staticmethod
    def _clean_name(original: str, extension: str) -> str:
        base = original.replace("\\", "/").rsplit("/", 1)[-1]
        stem = base.rsplit(".", 1)[0] if "." in base else base
        stem = " ".join(_UNSAFE_NAME.sub(" ", stem).split())[: NAME_LIMIT - 6] or "file"
        return f"{stem}.{extension}"
