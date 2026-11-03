"""Development-only file serving: GET /media/<key> from LocalFileStorage.

In production Nginx serves /media/ straight from the files folder (deploy/nginx/site.conf) and
this route is not registered at all (app.main). Only catalogued files are served (the key must be
in stored_files), with the content type checked at upload time, never guessed; documents are
downloads, never rendered in the page's origin.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from starlette.responses import Response

from app.service.registry import ServiceRegistry
from app.web.deps import services

MEDIA_PREFIX = "/media"
router = APIRouter()


@router.get(MEDIA_PREFIX + "/{key:path}", include_in_schema=False)
def media_file(key: str, registry: Annotated[ServiceRegistry, Depends(services)]) -> Response:
    content = registry.files.read(key)
    disposition = "attachment" if content.is_document else "inline"
    headers = {
        "content-disposition": f'{disposition}; filename="{content.download_name}"',
        "x-content-type-options": "nosniff",
        "content-security-policy": "default-src 'none'; sandbox",
        "cache-control": "public, max-age=31536000, immutable",
    }
    return Response(content.data, media_type=content.content_type, headers=headers)
