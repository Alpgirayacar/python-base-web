"""Upload checks, one strategy per file kind (docs/security.md, File uploads).

The type is decided from the content, never from the name or the declared content type.
Images are re-encoded (drops EXIF: camera, GPS position); audio must be a real MP3 and gets its
duration; documents must open as PDF or DOCX, and a DOCX is checked against zip bombs before
anything reads it.
"""

import io
import zipfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import PayloadTooLargeError, RuleViolationError
from app.models.files import KIND_AUDIO, KIND_DOCUMENT, KIND_IMAGE

MB = 1024 * 1024


class FileRejectedError(RuleViolationError):
    """The upload is not acceptable; `code` says why (file_type_not_allowed, image_too_small...)."""


@dataclass(frozen=True)
class ValidatedFile:
    data: bytes
    content_type: str
    extension: str
    width: int | None = None
    height: int | None = None
    duration_seconds: int | None = None


class FileValidator(ABC):
    kind: str

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes

    def validate(self, data: bytes) -> ValidatedFile:
        if not data:
            raise FileRejectedError("file_empty")
        if len(data) > self.max_bytes:
            raise PayloadTooLargeError("file_too_large", f"at most {self.max_bytes // MB} MB")
        return self._check(data)

    @abstractmethod
    def _check(self, data: bytes) -> ValidatedFile: ...


class ImageValidator(FileValidator):
    kind = KIND_IMAGE
    # Pillow format -> (content type, extension). Anything else is refused.
    FORMATS: ClassVar[dict[str, tuple[str, str]]] = {
        "JPEG": ("image/jpeg", "jpg"),
        "PNG": ("image/png", "png"),
        "WEBP": ("image/webp", "webp"),
    }
    MAX_PIXELS = 40_000_000  # decompression bombs

    def __init__(self, max_bytes: int, min_width: int = 1, max_width: int = 3000) -> None:
        super().__init__(max_bytes)
        self.min_width = min_width
        self.max_width = max_width

    def _check(self, data: bytes) -> ValidatedFile:
        try:
            with Image.open(io.BytesIO(data)) as probe:
                image_format = probe.format or ""
                if image_format not in self.FORMATS:
                    raise FileRejectedError("file_type_not_allowed")
                if probe.width * probe.height > self.MAX_PIXELS:
                    raise FileRejectedError("image_too_large")
                probe.verify()
            with Image.open(io.BytesIO(data)) as source:
                image = ImageOps.exif_transpose(source)
                if image.width < self.min_width:
                    raise FileRejectedError("image_too_small")
                if image.width > self.max_width:
                    image.thumbnail((self.max_width, self.max_width * 4))
                content_type, extension = self.FORMATS[image_format]
                return ValidatedFile(
                    data=self._encode(image, image_format),
                    content_type=content_type,
                    extension=extension,
                    width=image.width,
                    height=image.height,
                )
        except UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError:
            raise FileRejectedError("file_type_not_allowed") from None

    @staticmethod
    def _encode(image: Image.Image, image_format: str) -> bytes:
        """Re-saving without `exif=` drops every metadata block."""
        out = io.BytesIO()
        if image_format == "JPEG":
            image.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
        elif image_format == "PNG":
            image.save(out, "PNG", optimize=True)
        else:
            image.save(out, "WEBP", quality=85)
        return out.getvalue()


class AudioValidator(FileValidator):
    kind = KIND_AUDIO

    def _check(self, data: bytes) -> ValidatedFile:
        from mutagen import MutagenError
        from mutagen.mp3 import MP3

        try:
            audio = MP3(io.BytesIO(data))  # type: ignore[no-untyped-call]
        except MutagenError, ValueError, OSError:
            raise FileRejectedError("file_type_not_allowed") from None
        length = float(getattr(audio.info, "length", 0) or 0)
        if length <= 0:
            raise FileRejectedError("file_type_not_allowed")
        return ValidatedFile(data, "audio/mpeg", "mp3", duration_seconds=round(length))


class DocumentValidator(FileValidator):
    kind = KIND_DOCUMENT
    DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    MAX_UNZIPPED_BYTES = 100 * MB
    MAX_ZIP_ENTRIES = 2000

    def _check(self, data: bytes) -> ValidatedFile:
        if data.startswith(b"%PDF-"):
            self._check_pdf(data)
            return ValidatedFile(data, "application/pdf", "pdf")
        if data.startswith(b"PK\x03\x04"):
            self.check_docx(data)
            return ValidatedFile(data, self.DOCX_CONTENT_TYPE, "docx")
        raise FileRejectedError("file_type_not_allowed")

    @staticmethod
    def _check_pdf(data: bytes) -> None:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise FileRejectedError("document_encrypted")
            _ = len(reader.pages)
        except PyPdfError, ValueError, OSError, KeyError:
            raise FileRejectedError("file_type_not_allowed") from None

    @classmethod
    def check_docx(cls, data: bytes) -> None:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                names = {entry.filename for entry in entries}
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise FileRejectedError("file_type_not_allowed")
                if len(entries) > cls.MAX_ZIP_ENTRIES:
                    raise FileRejectedError("document_too_complex")
                if sum(entry.file_size for entry in entries) > cls.MAX_UNZIPPED_BYTES:
                    raise FileRejectedError("document_too_complex")
        except zipfile.BadZipFile:
            raise FileRejectedError("file_type_not_allowed") from None


class ValidatorRegistry:
    """The validator for each kind; app.container builds it with the configured size limits."""

    def __init__(self, validators: list[FileValidator]) -> None:
        self._by_kind = {validator.kind: validator for validator in validators}

    def for_kind(self, kind: str) -> FileValidator:
        validator = self._by_kind.get(kind)
        if validator is None:
            raise FileRejectedError("file_kind_unknown")
        return validator

    def max_bytes(self, kind: str) -> int:
        return self.for_kind(kind).max_bytes
