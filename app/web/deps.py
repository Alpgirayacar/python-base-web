"""Request-scoped access to the services for the public routes."""

from collections.abc import Iterator

from starlette.requests import Request

from app.service.registry import ServiceContainer, ServiceRegistry
from app.service.visitors import DailyVisitorSet, VisitorClassifier


def container(request: Request) -> ServiceContainer:
    found: ServiceContainer = request.app.state.container
    return found


def services(request: Request) -> Iterator[ServiceRegistry]:
    """One unit of work per request (FastAPI caches it, so every dependency shares it)."""
    with container(request).scope() as registry:
        yield registry


def visitors(request: Request) -> VisitorClassifier:
    found: VisitorClassifier = request.app.state.visitors
    return found


def daily_visitors(request: Request) -> DailyVisitorSet:
    found: DailyVisitorSet = request.app.state.daily_visitors
    return found
