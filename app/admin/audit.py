"""Every change an admin user makes is recorded with its outcome (AuditService).

Pure ASGI and innermost, so a failed change is recorded too. Only POSTs under /admin by a
signed-in person are written (who, role, method, path, status); no body, no IP.
"""

import logging

from fastapi.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.service.registry import ServiceContainer

logger = logging.getLogger("app.audit")
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class AuditMiddleware:
    def __init__(self, app: ASGIApp, container: ServiceContainer) -> None:
        self.app = app
        self.container = container

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") not in WRITE_METHODS
            or not str(scope.get("path", "")).startswith("/admin")
        ):
            await self.app(scope, receive, send)
            return
        status: list[int] = []

        async def remember_status(message: Message) -> None:
            if message["type"] == "http.response.start":
                status.append(int(message["status"]))
            await send(message)

        try:
            await self.app(scope, receive, remember_status)
        finally:
            caller = scope.get("state", {}).get("caller")
            if caller is not None and caller.is_person:
                await run_in_threadpool(
                    self._record,
                    caller.email or "",
                    caller.kind,
                    str(scope["method"]),
                    str(scope["path"]),
                    status[0] if status else 500,
                )

    def _record(self, email: str, role: str, method: str, path: str, code: int) -> None:
        try:
            with self.container.scope() as services:
                services.audit.record(email, role, method, path, code)
        except Exception:
            # The change itself already happened (or failed); the audit row must not hide it.
            logger.exception("audit log entry could not be written")
