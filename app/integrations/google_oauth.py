"""Google's OpenID Connect authorization-code flow, the HTTP half (FD-3: httpx lives here).

`authorization_url` sends the browser to Google with our client id, the redirect URI, a random
`state` (CSRF of the callback), a `nonce` (replay of the ID token) and a PKCE S256 challenge.
`exchange_code` trades the returned code, together with the PKCE verifier and our client secret,
for tokens at Google's token endpoint and returns the ID token; the caller verifies it with
GoogleIdTokenVerifier. Errors carry a code, never a token, code or secret.
"""

from abc import ABC, abstractmethod
from urllib.parse import urlencode

import httpx

from app.integrations.identity import IdentityError

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (an address, not a secret)
SCOPES = "openid email profile"
TIMEOUT_SECONDS = 10.0


class OAuthClient(ABC):
    @abstractmethod
    def authorization_url(
        self, *, redirect_uri: str, state: str, nonce: str, code_challenge: str
    ) -> str:
        """Where to send the browser to sign in."""

    @abstractmethod
    def exchange_code(self, *, code: str, redirect_uri: str, code_verifier: str) -> str:
        """The ID token for an authorization code, or IdentityError."""


class GoogleOAuthClient(OAuthClient):
    def __init__(self, client_id: str, client_secret: str | None) -> None:
        self._client_id = client_id
        self._client_secret = client_secret

    @property
    def configured(self) -> bool:
        return bool(self._client_id and self._client_secret)

    def authorization_url(
        self, *, redirect_uri: str, state: str, nonce: str, code_challenge: str
    ) -> str:
        if not self.configured:
            raise IdentityError("google_not_configured")
        query = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{GOOGLE_AUTHORIZE_URL}?{urlencode(query)}"

    def exchange_code(self, *, code: str, redirect_uri: str, code_verifier: str) -> str:
        if not self.configured or self._client_secret is None:
            raise IdentityError("google_not_configured")
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "code_verifier": code_verifier,
        }
        try:
            response = httpx.post(GOOGLE_TOKEN_URL, data=data, timeout=TIMEOUT_SECONDS)
        except httpx.HTTPError:
            raise IdentityError("google_unreachable") from None
        if response.status_code != httpx.codes.OK:
            raise IdentityError("code_invalid")
        try:
            id_token = response.json().get("id_token")
        except ValueError:
            raise IdentityError("code_invalid") from None
        if not isinstance(id_token, str) or not id_token:
            raise IdentityError("code_invalid")
        return id_token
