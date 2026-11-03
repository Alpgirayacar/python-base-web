"""CSRF protection of every form (docs/security.md, CSRF).

Two schemes, one class:

- Admin area (signed-in): a synchronizer token bound to the session. The token is
  HMAC(secret, "session" | sha256 of the session token). It needs no storage, changes when the
  session changes (sign-in rotates it), and cannot be computed without the secret and the
  session cookie, which is HttpOnly.
- Public forms and the admin sign-in form (no session): signed double submit. A random nonce
  lives in a cookie; the form carries "nonce.HMAC(secret, 'form' | nonce)". A request passes only
  when the form token is correctly signed AND names the cookie's nonce, so a forged form from
  another site (which can neither read nor set our cookie) fails.

Comparisons are constant-time. SameSite=Lax cookies are a second line of defence, not the first.
"""

import hashlib
import hmac
import secrets

NONCE_BYTES = 32
MAX_TOKEN_LENGTH = 300


class CsrfProtector:
    FIELD = "csrf_token"

    def __init__(self, secret: str) -> None:
        self._key = hashlib.sha256(b"csrf|" + secret.encode()).digest()

    def _sign(self, purpose: str, value: str) -> str:
        message = f"{purpose}|{value}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    # --- bound to a server-side session ------------------------------------------------

    def session_token(self, session_key: str) -> str:
        """The token of the session whose cookie value (or its hash) is `session_key`."""
        return self._sign("session", session_key)

    def check_session(self, session_key: str | None, submitted: str | None) -> bool:
        if not session_key or not submitted or len(submitted) > MAX_TOKEN_LENGTH:
            return False
        return hmac.compare_digest(self.session_token(session_key), submitted)

    # --- signed double submit -------------------------------------------------------------

    @staticmethod
    def new_nonce() -> str:
        return secrets.token_urlsafe(NONCE_BYTES)

    def form_token(self, nonce: str) -> str:
        return f"{nonce}.{self._sign('form', nonce)}"

    def check_form(self, cookie_nonce: str | None, submitted: str | None) -> bool:
        if not cookie_nonce or not submitted or len(submitted) > MAX_TOKEN_LENGTH:
            return False
        nonce, _, signature = submitted.rpartition(".")
        if not nonce or not hmac.compare_digest(self._sign("form", nonce), signature):
            return False
        return hmac.compare_digest(nonce, cookie_nonce)
