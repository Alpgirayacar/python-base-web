"""What the service layer needs from a file store, independent of the provider.

`S3FileStorage` (SeaweedFS locally, Cloudflare R2 or any S3 live) and `LocalFileStorage` (a disk
folder, served read-only by Nginx) implement it; app.container picks one from STORAGE_BACKEND.
"""

from abc import ABC, abstractmethod


class StorageError(RuntimeError):
    """The store could not do it. The message never contains credentials or addresses."""


class FileStorage(ABC):
    @abstractmethod
    def put(
        self, key: str, data: bytes, content_type: str, download_name: str | None = None
    ) -> None:
        """Store `data` under `key`. `download_name` makes browsers save it under that name."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Remove `key`; a key that does not exist is not an error."""

    @abstractmethod
    def get(self, key: str) -> bytes:
        """The stored bytes; StorageError when the key is missing."""


def safe_download_name(name: str) -> str:
    """Only a safe ASCII file name is ever written into Content-Disposition."""
    cleaned = "".join(c for c in name if c.isascii() and (c.isalnum() or c in "._-"))
    return cleaned.strip(".") or "file"
