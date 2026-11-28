"""Test doubles and sample files shared by unit and integration tests."""

import io
import zipfile
from dataclasses import replace
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI
from PIL import Image

from app.integrations.google_oauth import OAuthClient
from app.integrations.identity import IdentityError, IdentityVerifier, VerifiedIdentity
from app.integrations.storage import FileStorage, StorageError
from app.service.auth import pkce_challenge

SECRET = "s" * 48
VIEW_SALT = "v" * 48
MEDIA_BASE = "https://media.example.test/bucket"
CLIENT_ID = "test-client.apps.googleusercontent.com"

BASE_ENV = {
    "APP_NAME": "atakerarthouse",
    "ENVIRONMENT": "test",
    "SESSION_SECRET": SECRET,
    "VIEW_SALT": VIEW_SALT,
    "PUBLIC_BASE_URL": "https://testserver",
    "SECURE_COOKIES": "true",
    "STORAGE_PUBLIC_BASE_URL": MEDIA_BASE,
    "GOOGLE_CLIENT_ID": CLIENT_ID,
    "GOOGLE_CLIENT_SECRET": "test-google-secret",
    "AUTH_DEV_LOGIN": "true",
    "AUTH_RATE_LIMIT_PER_MINUTE": "1000",
    "CONTACT_RATE_LIMIT_PER_MINUTE": "1000",
}


class MemoryStorage(FileStorage):
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str, str | None]] = {}

    def put(
        self, key: str, data: bytes, content_type: str, download_name: str | None = None
    ) -> None:
        self.objects[key] = (data, content_type, download_name)

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def get(self, key: str) -> bytes:
        if key not in self.objects:
            raise StorageError("missing")
        return self.objects[key][0]


class FakeIdentity(IdentityVerifier):
    """Accepts tokens of the form "google:<email>|<nonce>" (anything else is invalid)."""

    def verify(self, id_token: str, nonce: str | None = None) -> VerifiedIdentity:
        if not id_token.startswith("google:"):
            raise IdentityError("id_token_invalid")
        email, _, token_nonce = id_token.removeprefix("google:").partition("|")
        if nonce is not None and token_nonce != nonce:
            raise IdentityError("nonce_mismatch")
        email = email.lower()
        return VerifiedIdentity(subject=email, email=email, name="Test Person")


class FakeOAuth(OAuthClient):
    """Google's side of the code flow: the "code" is the address that signs in. Remembers the
    nonce and PKCE challenge of the authorization request and checks the verifier like Google."""

    def __init__(self) -> None:
        self.requests: dict[str, tuple[str, str]] = {}  # state -> (nonce, challenge)

    def authorization_url(
        self, *, redirect_uri: str, state: str, nonce: str, code_challenge: str
    ) -> str:
        self.requests[state] = (nonce, code_challenge)
        query = urlencode({"state": state, "redirect_uri": redirect_uri})
        return f"https://accounts.example.test/auth?{query}"

    def exchange_code(self, *, code: str, redirect_uri: str, code_verifier: str) -> str:
        for nonce, challenge in self.requests.values():
            if challenge == pkce_challenge(code_verifier):
                return f"google:{code}|{nonce}"
        raise IdentityError("code_invalid")


def override(app: FastAPI, **dependencies: Any) -> None:
    """Swap process-wide dependencies (storage, identity...) of an app built by create_app."""
    container = app.state.container
    container.deps = replace(container.deps, **dependencies)


def jpeg(width: int = 800, height: int = 600, exif: bool = False) -> bytes:
    image = Image.new("RGB", (width, height), (200, 120, 40))
    out = io.BytesIO()
    if exif:
        data = Image.Exif()
        data[0x010F] = "CameraMaker"  # Make
        image.save(out, "JPEG", exif=data.tobytes())
    else:
        image.save(out, "JPEG")
    return out.getvalue()


def png(width: int = 64, height: int = 64) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(out, "PNG")
    return out.getvalue()


_DOCX_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_DOCX_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)


_DOCX_STYLES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>'
    "</w:styles>"
)
_DOCX_DOCUMENT_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
    'Target="styles.xml"/></Relationships>'
)


def docx(paragraphs: list[tuple[str | None, str]]) -> bytes:
    """A minimal Word file: (style name or None, text) per paragraph."""
    body = ""
    for style, text in paragraphs:
        props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        body += f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("[Content_Types].xml", _DOCX_CONTENT_TYPES)
        archive.writestr("_rels/.rels", _DOCX_RELS)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", _DOCX_STYLES)
        archive.writestr("word/_rels/document.xml.rels", _DOCX_DOCUMENT_RELS)
    return out.getvalue()


def blank_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
