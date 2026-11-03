"""Reading submitted admin forms: text fields, lists, uploads (size-capped while reading)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from starlette.datastructures import FormData, UploadFile

from app.core.errors import PayloadTooLargeError

READ_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Upload:
    data: bytes
    name: str


def text(form: FormData, name: str, limit: int = 500) -> str:
    value = form.get(name)
    return value.strip()[:limit] if isinstance(value, str) else ""


def texts(form: FormData, name: str, limit: int = 300) -> list[str]:
    return [value.strip()[:limit] for value in form.getlist(name) if isinstance(value, str)]


def checked(form: FormData, name: str) -> bool:
    return text(form, name) in ("1", "on", "true", "yes")


def number(form: FormData, name: str, default: int = 0) -> int:
    try:
        return int(text(form, name, 12))
    except ValueError:
        return default


def uuids(values: list[str]) -> list[uuid.UUID]:
    found: list[uuid.UUID] = []
    for value in values:
        try:
            found.append(uuid.UUID(value))
        except ValueError:
            continue
    return found


async def read_upload(value: object, max_bytes: int) -> Upload | None:
    """The bytes of a chosen file, or None when no file was chosen. Reads at most max_bytes + 1
    bytes, so an oversized upload is refused without holding all of it in memory."""
    if not isinstance(value, UploadFile) or not value.filename:
        return None
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await value.read(READ_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > max_bytes:
            raise PayloadTooLargeError("file_too_large")
        chunks.append(chunk)
    if size == 0:
        return None
    return Upload(b"".join(chunks), value.filename[:200])


async def read_uploads(values: Sequence[object], max_bytes: int) -> list[Upload | None]:
    return [await read_upload(value, max_bytes) for value in values]
