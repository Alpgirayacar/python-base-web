"""The admin area's router. `guard` runs before every route in it: nothing under /admin is
reachable without passing the permission table (app.admin.permissions)."""

from fastapi import APIRouter, Depends

from app.admin.deps import guard
from app.admin.routes import articles, auth, products, site, taxonomy, users


def build_admin_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(guard)])
    for module in (auth, articles, products, taxonomy, site, users):
        router.include_router(module.router)
    return router
