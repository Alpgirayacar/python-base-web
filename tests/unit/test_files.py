import io
import os
import stat
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app.core.errors import PayloadTooLargeError
from app.integrations.storage import StorageError
from app.integrations.storage.local import FILE_MODE, LocalFileStorage
from app.service.documents import DocumentImporter
from app.service.files.validators import (
    MB,
    AudioValidator,
    DocumentValidator,
    FileRejectedError,
    ImageValidator,
)
from app.service.text import HtmlSanitizer
from tests.support import MEDIA_BASE, blank_pdf, docx, jpeg, png


def test_image_is_reencoded_without_metadata() -> None:
    checked = ImageValidator(5 * MB).validate(jpeg(exif=True))
    assert checked.content_type == "image/jpeg"
    assert (checked.width, checked.height) == (800, 600)
    with Image.open(io.BytesIO(checked.data)) as image:
        assert not image.getexif()


def test_image_type_comes_from_content_not_name() -> None:
    checked = ImageValidator(5 * MB).validate(png())
    assert (checked.content_type, checked.extension) == ("image/png", "png")
    with pytest.raises(FileRejectedError) as error:
        ImageValidator(5 * MB).validate(b"<svg onload='x'></svg>")
    assert error.value.code == "file_type_not_allowed"


def test_image_limits() -> None:
    with pytest.raises(PayloadTooLargeError):
        ImageValidator(10).validate(jpeg())
    with pytest.raises(FileRejectedError) as error:
        ImageValidator(5 * MB, min_width=1000).validate(jpeg(width=500))
    assert error.value.code == "image_too_small"


def test_audio_must_be_a_real_mp3() -> None:
    with pytest.raises(FileRejectedError):
        AudioValidator(5 * MB).validate(b"ID3" + b"\x00" * 200)


def test_documents_accept_pdf_and_docx_only() -> None:
    validator = DocumentValidator(5 * MB)
    assert validator.validate(blank_pdf()).extension == "pdf"
    assert validator.validate(docx([(None, "hello")])).extension == "docx"
    with pytest.raises(FileRejectedError):
        validator.validate(b"MZ\x90\x00 not a document")


def test_docx_zip_bomb_is_refused_before_reading() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "x")
        archive.writestr("word/document.xml", "0" * (101 * MB))
    with pytest.raises(FileRejectedError) as error:
        DocumentValidator.check_docx(out.getvalue())
    assert error.value.code == "document_too_complex"


def test_docx_import_takes_the_title_and_cleans_the_body() -> None:
    importer = DocumentImporter(HtmlSanitizer(MEDIA_BASE))
    imported = importer.convert(
        docx([("Title", "My Title"), ("Heading1", "Part"), (None, "Text &lt;script&gt;")])
    )
    assert imported.title == "My Title"
    assert "<h2>Part</h2>" in imported.html
    assert "<script>" not in imported.html


def test_empty_pdf_import_is_refused() -> None:
    importer = DocumentImporter(HtmlSanitizer(MEDIA_BASE))
    with pytest.raises(Exception) as error:
        importer.convert(blank_pdf())
    assert getattr(error.value, "code", "") == "document_empty"


def test_local_storage_writes_and_refuses_paths_outside_its_folder(tmp_path: object) -> None:
    storage = LocalFileStorage(str(tmp_path))
    storage.put("image/2026/10/abc_DEF-1.jpg", b"data", "image/jpeg")
    assert storage.get("image/2026/10/abc_DEF-1.jpg") == b"data"
    storage.delete("image/2026/10/abc_DEF-1.jpg")
    storage.delete("image/2026/10/abc_DEF-1.jpg")  # missing is fine
    for bad in ("../x.jpg", "/etc/passwd", "image/../../x.jpg", "image\\x.jpg"):
        with pytest.raises(StorageError):
            storage.put(bad, b"x", "image/jpeg")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX file modes")
def test_local_storage_files_are_readable_by_other_users(tmp_path: Path) -> None:
    # Spec 0001 CB-2: Nginx runs as another user and serves the folder read-only.
    LocalFileStorage(str(tmp_path)).put("image/2026/10/abc.jpg", b"data", "image/jpeg")
    mode = stat.S_IMODE((tmp_path / "image/2026/10/abc.jpg").stat().st_mode)
    assert mode == FILE_MODE == 0o644
