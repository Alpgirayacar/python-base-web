"""Jinja2 rendering shared by the public site and the admin area.

Autoescaping is on for every template; the only `|safe` in the project is the article body on
the public article page, which HtmlSanitizer cleaned before it was stored.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates
from starlette.requests import Request
from starlette.responses import HTMLResponse

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates"
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


class PageRenderer:
    def __init__(self, globals_: Mapping[str, Any], directory: Path = TEMPLATE_DIR) -> None:
        self._templates = Jinja2Templates(directory=str(directory))
        self._templates.env.globals.update(globals_)

    def render(
        self,
        request: Request,
        name: str,
        context: Mapping[str, Any] | None = None,
        status_code: int = 200,
        headers: Mapping[str, str] | None = None,
    ) -> HTMLResponse:
        return self._templates.TemplateResponse(
            request, name, dict(context or {}), status_code=status_code, headers=headers
        )


def client_ip(request: Request) -> str:
    """The visitor's address as uvicorn saw it (behind Nginx: --proxy-headers)."""
    return request.client.host if request.client else ""
