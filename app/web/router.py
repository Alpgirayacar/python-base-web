"""Every public route, in one router (app.main includes it after the admin area)."""

from fastapi import APIRouter

from app.web import catalog, media, pages, tracking


def build_public_router(article_prefix: str, *, serve_media: bool) -> APIRouter:
    router = APIRouter()
    router.include_router(tracking.router)
    if serve_media:
        router.include_router(media.router)
    router.include_router(catalog.build_router())
    router.include_router(pages.build_router(article_prefix))
    return router
