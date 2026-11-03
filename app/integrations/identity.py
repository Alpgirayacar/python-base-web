"""Google sign-in: verifying a Google ID token (OpenID Connect).

The application gets the ID token from Google's token endpoint (GoogleOAuthClient) at the end of
the authorization-code flow. We check the signature against Google's published keys, the issuer,
the audience (OUR client id), the expiry, the nonce we sent, and that Google verified the
address. Only then is the address trusted.
"""

import hmac
from abc import ABC, abstractmethod
from dataclasses import dataclass

import jwt
from jwt import PyJWKClient

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
LEEWAY_SECONDS = 30
KEY_CACHE_SECONDS = 3600


class IdentityError(Exception):
    """The token is not a valid sign-in; `code` says why (never the token)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    email: str
    name: str


class IdentityVerifier(ABC):
    @abstractmethod
    def verify(self, id_token: str, nonce: str | None = None) -> VerifiedIdentity:
        """The identity in the token, or IdentityError. With `nonce`, the token must carry it."""


class GoogleIdTokenVerifier(IdentityVerifier):
    def __init__(self, client_ids: list[str], jwks_client: PyJWKClient | None = None) -> None:
        self._client_ids = client_ids
        self._jwks = jwks_client or PyJWKClient(
            GOOGLE_CERTS_URL, cache_keys=True, lifespan=KEY_CACHE_SECONDS, timeout=5
        )

    def verify(self, id_token: str, nonce: str | None = None) -> VerifiedIdentity:
        if not self._client_ids:
            raise IdentityError("google_not_configured")
        try:
            key = self._jwks.get_signing_key_from_jwt(id_token)
            claims = jwt.decode(
                id_token,
                key.key,
                algorithms=["RS256"],
                audience=self._client_ids,
                leeway=LEEWAY_SECONDS,
                options={"require": ["iss", "aud", "exp", "iat", "sub", "email"]},
            )
        except jwt.ExpiredSignatureError:
            raise IdentityError("id_token_expired") from None
        except jwt.PyJWKClientConnectionError:
            raise IdentityError("google_unreachable") from None
        except jwt.PyJWTError:
            raise IdentityError("id_token_invalid") from None
        if claims.get("iss") not in GOOGLE_ISSUERS:
            raise IdentityError("id_token_invalid")
        if nonce is not None and not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise IdentityError("nonce_mismatch")
        if claims.get("email_verified") is not True:
            raise IdentityError("email_not_verified")
        return VerifiedIdentity(
            subject=str(claims["sub"]),
            email=str(claims["email"]).strip().lower(),
            name=str(claims.get("name", "")),
        )
