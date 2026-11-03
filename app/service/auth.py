"""Who is signed in to the admin area, and the sign-in lifecycle (docs/security.md, AuthN / AuthZ).

Sign-in is Google only (OpenID Connect authorization code + PKCE S256 + state + nonce), done by
the application itself: `begin_google_sign_in` makes the random values and the Google address,
`finish_google_sign_in` checks the state, trades the code (with the PKCE verifier) for an ID
token, verifies it (signature, iss, aud, exp, nonce, email_verified) and looks the address up in
admin_users. Only listed, active users get in; "unknown" and "deactivated" get the same answer.

Sessions live on the server (auth_sessions). The browser's cookie holds a random token; the row
holds its sha256. A session ends at its absolute expiry (SESSION_HOURS), after SESSION_IDLE_MINUTES
without a request, on sign-out, and when the user's role changes or the user is deactivated
(UserService). Every sign-in opens a NEW session and ends the one the browser had (rotation).
The role is read from the user row on every request, never from the cookie.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError, ServiceUnavailableError
from app.integrations.google_oauth import OAuthClient
from app.integrations.identity import IdentityError, IdentityVerifier
from app.models.users import ROLE_ADMIN, ROLE_EDITOR, ROLE_SUPERADMIN, AdminUser, AuthSession
from app.repositories.unit_of_work import UnitOfWork

ANONYMOUS = "anonymous"
# The roles under names the HTTP layers may import (they may not import app.models: FD-2).
EDITOR = ROLE_EDITOR
ADMIN = ROLE_ADMIN
SUPERADMIN = ROLE_SUPERADMIN
ROLES = (SUPERADMIN, ADMIN, EDITOR)
# Higher number = more rights; every role may do what the roles below it may.
RANK = {ANONYMOUS: 0, ROLE_EDITOR: 1, ROLE_ADMIN: 2, ROLE_SUPERADMIN: 3}
DEV_EMAIL = "dev@localhost"
CLIENT_WEB = "web"
TOKEN_BYTES = 32
MAX_TOKEN_LENGTH = 200
# last_seen_at is written at most this often (not on every request).
TOUCH_INTERVAL = timedelta(minutes=1)
# Ended sessions are deleted this long after they ended.
KEEP_ENDED = timedelta(days=30)


@dataclass(frozen=True)
class Caller:
    kind: str
    user_id: int | None = None
    email: str | None = None
    name: str = ""
    session_id: int | None = None
    # sha256 of the session token: the CSRF token of the session is derived from it.
    session_key: str | None = None

    @property
    def is_person(self) -> bool:
        return self.kind in (ROLE_EDITOR, ROLE_ADMIN, ROLE_SUPERADMIN)

    def at_least(self, kind: str) -> bool:
        return RANK.get(self.kind, 0) >= RANK[kind]


NOBODY = Caller(ANONYMOUS)


@dataclass(frozen=True)
class SignInStart:
    """Where to send the browser, and the values to keep (signed) until the callback."""

    url: str
    state: str
    nonce: str
    code_verifier: str


@dataclass(frozen=True)
class SignedIn:
    token: str
    caller: Caller


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pkce_challenge(verifier: str) -> str:
    """RFC 7636 S256: base64url(sha256(verifier)) without padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


class AuthService:
    def __init__(
        self,
        uow: UnitOfWork,
        oauth: OAuthClient,
        identity: IdentityVerifier,
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._uow = uow
        self._oauth = oauth
        self._identity = identity
        self._dev_login = settings.dev_login_enabled
        self._lifetime = timedelta(hours=settings.session_hours)
        self._idle = timedelta(minutes=settings.session_idle_minutes)
        self._clock = clock

    # --- identifying a request ---------------------------------------------------

    def authenticate(self, token: str | None) -> Caller:
        """The signed-in user of a session cookie, or NOBODY. Ends an idle session."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return NOBODY
        session = self._uow.auth_sessions.by_token_hash(hash_token(token))
        now = self._clock.now()
        if session is None or not session.is_active_at(now):
            return NOBODY
        if now - session.last_seen_at > self._idle:
            session.revoked_at = now
            self._uow.commit()
            return NOBODY
        user = session.user
        if not user.is_active:
            return NOBODY
        if now - session.last_seen_at > TOUCH_INTERVAL:
            session.last_seen_at = now
            self._uow.commit()
        return self._caller(user, session)

    # --- signing in and out --------------------------------------------------------

    def begin_google_sign_in(self, redirect_uri: str) -> SignInStart:
        state = secrets.token_urlsafe(TOKEN_BYTES)
        nonce = secrets.token_urlsafe(TOKEN_BYTES)
        verifier = secrets.token_urlsafe(48)  # 64 characters, inside RFC 7636's 43..128
        try:
            url = self._oauth.authorization_url(
                redirect_uri=redirect_uri,
                state=state,
                nonce=nonce,
                code_challenge=pkce_challenge(verifier),
            )
        except IdentityError as exc:
            raise ServiceUnavailableError(exc.code) from None
        return SignInStart(url=url, state=state, nonce=nonce, code_verifier=verifier)

    def finish_google_sign_in(
        self,
        *,
        code: str,
        state: str,
        expected_state: str,
        nonce: str,
        code_verifier: str,
        redirect_uri: str,
        previous_token: str | None,
    ) -> SignedIn:
        if not code or not state or not hmac.compare_digest(state, expected_state):
            raise AuthenticationError("state_mismatch")
        try:
            id_token = self._oauth.exchange_code(
                code=code, redirect_uri=redirect_uri, code_verifier=code_verifier
            )
            identity = self._identity.verify(id_token, nonce=nonce)
        except IdentityError as exc:
            if exc.code in ("google_not_configured", "google_unreachable"):
                raise ServiceUnavailableError(exc.code) from None
            raise AuthenticationError(exc.code) from None
        user = self._uow.users.by_email(identity.email)
        if user is None or not user.is_active:
            # Same answer for "unknown" and "deactivated": the address list is not probed.
            raise PermissionDeniedError("user_not_allowed")
        if not user.name and identity.name:
            user.name = identity.name[:200]
        return self._open_session(user, previous_token)

    def sign_in_as_developer(self, previous_token: str | None) -> SignedIn:
        """Local only (AUTH_DEV_LOGIN; Settings refuses it in production)."""
        if not self._dev_login:
            raise PermissionDeniedError("dev_login_off")
        user = self._uow.users.by_email(DEV_EMAIL)
        if user is None:
            user = self._uow.users.add(
                AdminUser(email=DEV_EMAIL, name="Developer", role=ROLE_SUPERADMIN)
            )
        return self._open_session(user, previous_token)

    def sign_out(self, token: str | None) -> None:
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return
        session = self._uow.auth_sessions.by_token_hash(hash_token(token))
        if session is not None and session.revoked_at is None:
            session.revoked_at = self._clock.now()
            self._uow.commit()

    def _open_session(self, user: AdminUser, previous_token: str | None) -> SignedIn:
        now = self._clock.now()
        if previous_token and len(previous_token) <= MAX_TOKEN_LENGTH:
            previous = self._uow.auth_sessions.by_token_hash(hash_token(previous_token))
            if previous is not None and previous.revoked_at is None:
                previous.revoked_at = now
        self._uow.auth_sessions.delete_ended(now - KEEP_ENDED)
        user.last_login_at = now
        token = secrets.token_urlsafe(TOKEN_BYTES)
        session = self._uow.auth_sessions.add(
            AuthSession(
                user_id=user.id,
                client=CLIENT_WEB,
                token_hash=hash_token(token),
                last_seen_at=now,
                expires_at=now + self._lifetime,
            )
        )
        self._uow.commit()
        return SignedIn(token=token, caller=self._caller(user, session))

    @staticmethod
    def _caller(user: AdminUser, session: AuthSession) -> Caller:
        return Caller(
            kind=user.role,
            user_id=user.id,
            email=user.email,
            name=user.name,
            session_id=session.id,
            session_key=session.token_hash,
        )

    # --- start-up ------------------------------------------------------------------------

    def bootstrap_superadmins(self, emails: list[str]) -> list[str]:
        """The first super admins, only while there is no user at all."""
        if not emails or self._uow.users.count_all() > 0:
            return []
        for email in emails:
            self._uow.users.add(AdminUser(email=email, role=ROLE_SUPERADMIN))
        self._uow.commit()
        return emails
