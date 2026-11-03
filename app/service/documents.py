"""Document import for the article editor: a DOCX or PDF becomes an editable HTML body.

The editor sends the file, gets back a title (when the document has one) and clean HTML, and puts
it into the body field; nothing is stored. (To keep the original as a downloadable attachment,
upload it as a `document` file instead.) Limits keep a hostile document from eating the server.
"""

import html
import io
import re
from dataclasses import dataclass

from app.core.errors import PayloadTooLargeError, RuleViolationError
from app.service.files.validators import MB, DocumentValidator, FileRejectedError
from app.service.text import HtmlSanitizer, plain_text

MAX_BYTES = 20 * MB
MAX_PDF_PAGES = 300
MAX_HTML_CHARS = 200_000

# Word's own style names -> our headings (the article title is the page's h1).
DOCX_STYLE_MAP = "\n".join(
    [
        "p[style-name='Title'] => h1:fresh",
        "p[style-name='Heading 1'] => h2:fresh",
        "p[style-name='Heading 2'] => h3:fresh",
        "p[style-name='Heading 3'] => h4:fresh",
        "p[style-name='Quote'] => blockquote:fresh",
    ]
)
_IMG = re.compile(r"<img\b[^>]*>", re.I)
_FIRST_H1 = re.compile(r"^\s*<h1>(.*?)</h1>", re.S)
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class ImportedDocument:
    title: str
    html: str


class DocumentImporter:
    def __init__(self, sanitizer: HtmlSanitizer) -> None:
        self._sanitizer = sanitizer

    def convert(self, data: bytes) -> ImportedDocument:
        if len(data) > MAX_BYTES:
            raise PayloadTooLargeError("file_too_large", f"at most {MAX_BYTES // MB} MB")
        if data.startswith(b"%PDF-"):
            raw = self._from_pdf(data)
        elif data.startswith(b"PK\x03\x04"):
            DocumentValidator.check_docx(data)
            raw = self._from_docx(data)
        else:
            raise FileRejectedError("file_type_not_allowed")
        title = ""
        match = _FIRST_H1.match(raw)
        if match:
            title = plain_text(match.group(1))
            raw = raw[match.end() :]
        body = self._sanitizer.clean(_IMG.sub("", raw))
        if len(body) > MAX_HTML_CHARS:
            raise RuleViolationError("document_too_long")
        if not plain_text(body):
            raise RuleViolationError("document_empty")
        return ImportedDocument(title=title, html=body)

    @staticmethod
    def _from_docx(data: bytes) -> str:
        import mammoth

        try:
            result = mammoth.convert_to_html(io.BytesIO(data), style_map=DOCX_STYLE_MAP)
        except Exception:  # mammoth raises plain exceptions for broken files
            raise FileRejectedError("file_type_not_allowed") from None
        return str(result.value)

    @staticmethod
    def _from_pdf(data: bytes) -> str:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise FileRejectedError("document_encrypted")
            if len(reader.pages) > MAX_PDF_PAGES:
                raise RuleViolationError("document_too_long")
            parts: list[str] = []
            size = 0
            for page in reader.pages:
                for block in _PARAGRAPH_BREAK.split(page.extract_text() or ""):
                    text = " ".join(block.split())
                    if text:
                        paragraph = f"<p>{html.escape(text)}</p>"
                        size += len(paragraph)
                        if size > MAX_HTML_CHARS:
                            raise RuleViolationError("document_too_long")
                        parts.append(paragraph)
        except PyPdfError, ValueError, OSError, KeyError:
            raise FileRejectedError("file_type_not_allowed") from None
        return "\n".join(parts)
