"""Captcha check of public forms (Cloudflare Turnstile). The secret stays in the backend."""

import logging
from abc import ABC, abstractmethod

import httpx

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT_SECONDS = 5.0

logger = logging.getLogger("app.captcha")


class CaptchaVerifier(ABC):
    @abstractmethod
    def verify(self, token: str, remote_ip: str | None = None) -> bool:
        """True when the visitor passed the challenge."""


class TurnstileVerifier(CaptchaVerifier):
    def __init__(self, secret: str) -> None:
        self._secret = secret

    def verify(self, token: str, remote_ip: str | None = None) -> bool:
        if not token:
            return False
        data = {"secret": self._secret, "response": token}
        if remote_ip:
            data["remoteip"] = remote_ip
        try:
            response = httpx.post(TURNSTILE_VERIFY_URL, data=data, timeout=TIMEOUT_SECONDS)
            return bool(response.json().get("success"))
        except httpx.HTTPError, ValueError:
            logger.warning("captcha could not be checked")
            return False


class DisabledCaptcha(CaptchaVerifier):
    """No secret configured (local development): every form passes, with a warning at start-up."""

    def verify(self, token: str, remote_ip: str | None = None) -> bool:
        return True
