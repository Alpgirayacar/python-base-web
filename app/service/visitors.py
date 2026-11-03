"""Counting visitors without identifying them (docs/security.md, Privacy).

No IP address, cookie or user agent is ever stored. A visitor is a keyed hash:
HMAC(VIEW_SALT, day | IP | user agent). It changes every day and cannot be reversed without the
salt, so it de-duplicates article views (ArticleService.count_view, 24 h) and daily visits, and
nothing more.
"""

import hashlib
import hmac
import re
import threading
from datetime import date

from app.models.site import DEVICE_DESKTOP, DEVICE_MOBILE, DEVICE_TABLET

_BOT = re.compile(
    r"bot|crawl|spider|slurp|scrape|preview|facebookexternalhit|curl|wget|python-requests"
    r"|httpx|go-http|java/|headless|lighthouse|monitor|uptime",
    re.I,
)
_TABLET = re.compile(r"ipad|tablet|kindle|silk|(android(?!.*mobile))", re.I)
_MOBILE = re.compile(r"mobi|iphone|ipod|android.*mobile|windows phone", re.I)
# A flood of distinct visitors cannot fill the memory: past this the set starts over.
MAX_VISITORS_PER_DAY = 200_000


class VisitorClassifier:
    def __init__(self, salt: str) -> None:
        self._key = hashlib.sha256(b"visitor|" + salt.encode()).digest()

    def visitor_hash(self, day: date, ip: str, user_agent: str) -> str:
        message = f"{day.isoformat()}|{ip}|{user_agent[:300]}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    @staticmethod
    def is_bot(user_agent: str) -> bool:
        return not user_agent or _BOT.search(user_agent) is not None

    @staticmethod
    def device(user_agent: str) -> str:
        if _TABLET.search(user_agent):
            return DEVICE_TABLET
        if _MOBILE.search(user_agent):
            return DEVICE_MOBILE
        return DEVICE_DESKTOP


class DailyVisitorSet:
    """Which visitor hashes were already seen today, in this process's memory.

    One process (the production compose runs one worker): good enough for a "visits" estimate;
    a restart only means a few visits are counted twice.
    """

    def __init__(self) -> None:
        self._day: date | None = None
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    def first_today(self, day: date, visitor: str) -> bool:
        with self._lock:
            if day != self._day or len(self._seen) >= MAX_VISITORS_PER_DAY:
                self._day = day
                self._seen = set()
            if visitor in self._seen:
                return False
            self._seen.add(visitor)
            return True
