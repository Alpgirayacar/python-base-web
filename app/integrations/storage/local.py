"""FileStorage on a local folder (a Docker volume). Nginx serves the folder read-only.

Keys are made by the service layer (random, `kind/yyyy/mm/token.ext`); this class still refuses any
key that could leave the root folder, so a bug upstream cannot write outside it.
"""

import os
import re
import tempfile
from pathlib import Path

from app.integrations.storage.base import FileStorage, StorageError

# mkstemp creates the file as 0600 and the rename keeps it, so Nginx (another user) would answer
# 403. Stored files are public anyway: readable by everyone, writable by the app only.
FILE_MODE = 0o644
_KEY = re.compile(r"^[a-z0-9]+(?:/[A-Za-z0-9_-]+)*/[A-Za-z0-9_-]+\.[a-z0-9]{2,5}$")


class LocalFileStorage(FileStorage):
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()

    def put(
        self, key: str, data: bytes, content_type: str, download_name: str | None = None
    ) -> None:
        target = self._path(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Write to a temporary file first: a reader never sees half a file.
            handle, temp_name = tempfile.mkstemp(dir=target.parent, prefix=".upload-")
            with os.fdopen(handle, "wb") as temp:
                temp.write(data)
            os.chmod(temp_name, FILE_MODE)
            Path(temp_name).replace(target)
        except OSError as exc:
            raise StorageError(f"upload failed: {type(exc).__name__}") from None

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(f"delete failed: {type(exc).__name__}") from None

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except OSError as exc:
            raise StorageError(f"read failed: {type(exc).__name__}") from None

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise StorageError("invalid key")
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):
            raise StorageError("invalid key")
        return path
