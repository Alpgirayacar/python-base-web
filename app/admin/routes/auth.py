"""Signing in (Google, or the local developer button) and out."""

from urllib.parse import urlencode

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from starlette.requests import Request
from starlette.responses import Response

from app.admin.deps import CurrentCaller, Services
from app.core.cookies import FLOW_COOKIE, FORM_COOKIE, SESSION_COOKIE
from app.core.errors import AppError, TooManyRequestsError
from app.core.http import FLOW_MAX_AGE_SECONDS, HttpToolkit, toolkit
from app.core.templating import client_ip
from app.service.auth import SignedIn

LOGIN = "/admin/login"
HOME = "/admin"
CALLBACK = "/admin/auth/google/callback"

router = APIRouter()


def _limit(request: Request, kit: HttpToolkit) -> None:
    if not kit.login_limiter.hit(f"login|{client_ip(request)}"):
        raise TooManyRequestsError("too_many_requests")


def _to_login(code: str) -> RedirectResponse:
    return RedirectResponse(f"{LOGIN}?{urlencode({'error': code})}", status_code=303)


def _signed_in(request: Request, signed_in: SignedIn) -> RedirectResponse:
    kit = toolkit(request)
    settings = request.app.state.container.settings
    response = RedirectResponse(HOME, status_code=303)
    kit.cookies.write(
        response, SESSION_COOKIE, signed_in.token, max_age_seconds=settings.session_hours * 3600
    )
    kit.cookies.clear(response, FLOW_COOKIE)
    return response


def _redirect_uri(request: Request) -> str:
    base: str = request.app.state.container.settings.public_base_url
    return base.rstrip("/") + CALLBACK


@router.get(LOGIN)
def login_page(request: Request, caller: CurrentCaller) -> Response:
    if caller.is_person:
        return RedirectResponse(HOME, status_code=303)
    kit = toolkit(request)
    settings = request.app.state.container.settings
    nonce = kit.cookies.read(request, FORM_COOKIE) or kit.csrf.new_nonce()
    response = kit.renderer.render(
        request,
        "admin/login.html",
        {
            "error": request.query_params.get("error", "")[:60],
            "csrf_token": kit.csrf.form_token(nonce),
            "dev_login": settings.dev_login_enabled,
            "google": bool(settings.google_client_id),
        },
    )
    kit.cookies.write(response, FORM_COOKIE, nonce)
    return response


@router.get("/admin/auth/google/start")
def google_start(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    kit = toolkit(request)
    _limit(request, kit)
    try:
        start = registry.auth.begin_google_sign_in(_redirect_uri(request))
    except AppError as exc:
        return _to_login(exc.code)
    flow = kit.flow_signer.dumps(
        {"state": start.state, "nonce": start.nonce, "verifier": start.code_verifier}
    )
    response = RedirectResponse(start.url, status_code=303)
    kit.cookies.write(response, FLOW_COOKIE, flow, max_age_seconds=FLOW_MAX_AGE_SECONDS)
    return response


@router.get(CALLBACK)
def google_callback(
    request: Request,
    registry: Services,
    caller: CurrentCaller,
    code: str = "",
    state: str = "",
    error: str = "",
) -> Response:
    kit = toolkit(request)
    _limit(request, kit)
    if error:
        return _to_login("signin_cancelled")
    flow = kit.flow_signer.loads(kit.cookies.read(request, FLOW_COOKIE), FLOW_MAX_AGE_SECONDS)
    if flow is None:
        return _to_login("signin_expired")
    try:
        signed_in = registry.auth.finish_google_sign_in(
            code=code[:2000],
            state=state[:200],
            expected_state=flow.get("state", ""),
            nonce=flow.get("nonce", ""),
            code_verifier=flow.get("verifier", ""),
            redirect_uri=_redirect_uri(request),
            previous_token=kit.cookies.read(request, SESSION_COOKIE),
        )
    except AppError as exc:
        response = _to_login(exc.code)
        kit.cookies.clear(response, FLOW_COOKIE)
        return response
    return _signed_in(request, signed_in)


@router.post("/admin/auth/dev-login")
async def dev_login(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    kit = toolkit(request)
    _limit(request, kit)
    previous = kit.cookies.read(request, SESSION_COOKIE)
    try:
        signed_in = await run_in_threadpool(registry.auth.sign_in_as_developer, previous)
    except AppError as exc:
        return _to_login(exc.code)
    return _signed_in(request, signed_in)


@router.post("/admin/logout")
def logout(request: Request, registry: Services, caller: CurrentCaller) -> Response:
    kit = toolkit(request)
    registry.auth.sign_out(kit.cookies.read(request, SESSION_COOKIE))
    response = RedirectResponse(LOGIN, status_code=303)
    kit.cookies.clear(response, SESSION_COOKIE)
    return response
