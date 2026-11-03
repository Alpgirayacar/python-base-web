"""Short-lived, tamper-proof values for cookies (the Google sign-in flow's state, nonce and PKCE
verifier). HMAC-SHA256 over the payload and its issue time; anything altered, expired or signed
for another purpose is refused. Signed is not encrypted: the payload holds only random,
single-use values that are worthless once the sign-in finished.
"""

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable

MAX_VALUE_LENGTH = 2000


class Signer:
    def __init__(self, secret: str, purpose: str, clock: Callable[[], float] = time.time) -> None:
        self._key = hashlib.sha256(f"signer|{purpose}|{secret}".encode()).digest()
        self._clock = clock

    def dumps(self, payload: dict[str, str]) -> str:
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        stamp = str(int(self._clock()))
        return f"{body}.{stamp}.{self._signature(body, stamp)}"

    def loads(self, value: str | None, max_age_seconds: int) -> dict[str, str] | None:
        if not value or len(value) > MAX_VALUE_LENGTH or value.count(".") != 2:
            return None
        body, stamp, signature = value.split(".")
        if not hmac.compare_digest(self._signature(body, stamp), signature):
            return None
        try:
            age = self._clock() - int(stamp)
            decoded = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except ValueError:
            return None
        if not 0 <= age <= max_age_seconds or not isinstance(decoded, dict):
            return None
        return {str(key): str(item) for key, item in decoded.items()}

    def _signature(self, body: str, stamp: str) -> str:
        return hmac.new(self._key, f"{body}.{stamp}".encode(), hashlib.sha256).hexdigest()
