"""Errors of the whole application (docs/conventions.md, Errors).

Every expected failure is an `AppError` subclass raised by the service layer. The exception
handlers in app.main turn it into an HTML error page (or, for the few JSON endpoints such as the
editor's document import, into RFC 9457 problem+json). `code` is for machines and always English;
the Turkish text for each code lives in the templates (templates/partials/messages.html).
Responses never carry stack traces, SQL, file paths or secrets.
"""

from collections.abc import Mapping
from http import HTTPStatus

from fastapi.responses import JSONResponse

PROBLEM_CONTENT_TYPE = "application/problem+json"


class AppError(Exception):
    """Base of every expected error. Subclasses fix the HTTP status."""

    status: int = 400

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class NotFoundError(AppError):
    status = 404

    def __init__(self, entity: str, key: object) -> None:
        super().__init__(f"{entity}_not_found", f"{entity} '{key}' not found")


class ConflictError(AppError):
    status = 409


class RuleViolationError(AppError):
    """A business rule refuses the change (422)."""

    status = 422


class AuthenticationError(AppError):
    """No credential, or one that does not verify (401)."""

    status = 401


class PermissionDeniedError(AppError):
    """The caller is known but may not do this (403)."""

    status = 403


class TooManyRequestsError(AppError):
    status = 429


class PayloadTooLargeError(AppError):
    status = 413


class ServiceUnavailableError(AppError):
    """A dependency (file store, Google) is not configured or not reachable (503)."""

    status = 503


def problem_response(
    status: int,
    code: str,
    *,
    detail: str | None = None,
    extra: Mapping[str, object] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, object] = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "code": code,
    }
    if detail is not None:
        body["detail"] = detail
    if extra:
        body.update(extra)
    return JSONResponse(
        body, status_code=status, media_type=PROBLEM_CONTENT_TYPE, headers=dict(headers or {})
    )


HTTP_CODES: dict[int, str] = {404: "not_found", 405: "method_not_allowed", 413: "too_large"}


def code_for_status(status: int) -> str:
    return HTTP_CODES.get(status, "http_error")
