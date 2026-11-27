"""Cloudflare Web Analytics numbers over the GraphQL Analytics API (spec 0002).

Ported from bizesor (its specs 0004 CB-6 and 0026), plus a 10-minute memory cache.

One request per period: the totals and the top pages, countries, referring hosts and devices of
one Web Analytics site (`rumPageloadEventsAdaptiveGroups`, filtered by its site tag). The token
needs "Account > Account Analytics > Read". Errors never carry the token.
"""

import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import httpx

GRAPHQL_URL = "https://api.cloudflare.com/client/v4/graphql"
TIMEOUT_SECONDS = 15.0
TOP = 10
HISTORY_TOP = 100  # spec 0002: rows kept per list and day
MAX_TOP = 1000
_HEX32 = re.compile(r"^[0-9a-f]{32}$")

# Each list is one aliased block of the same dataset, grouped by one dimension.
DIMENSIONS = {
    "pages": "requestPath",
    "countries": "countryName",
    "sources": "refererHost",
    "devices": "deviceType",
}


class CloudflareUnavailableError(RuntimeError):
    """Cloudflare could not be asked, refused the token, or did not understand the query.

    `code`: "http" (network or 5xx), "auth" (401/403 or an authorization error), "query"."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class CountedName:
    name: str
    count: int
    visits: int = 0


@dataclass(frozen=True)
class CloudflareSummary:
    page_views: int
    visits: int
    lists: dict[str, list[CountedName]] = field(default_factory=dict)
    fetched_at: datetime | None = None  # when Cloudflare was asked (set by CachedCloudflare)


def valid_id(value: str) -> bool:
    """Account ids and site tags are 32 hex characters; nothing else goes into the query."""
    return bool(_HEX32.fullmatch(value))


def _block(alias: str, filter_text: str, dimension: str | None, top: int) -> str:
    if dimension is None:
        return (
            f"{alias}: rumPageloadEventsAdaptiveGroups(limit: 1, filter: {filter_text}) "
            "{ count sum { visits } }"
        )
    return (
        f"{alias}: rumPageloadEventsAdaptiveGroups(limit: {top}, orderBy: [count_DESC], "
        f"filter: {filter_text}) {{ count sum {{ visits }} dimensions {{ {dimension} }} }}"
    )


def _utc(moment: datetime) -> str:
    """Cloudflare reads the times as UTC ("Z"): an aware time is turned to UTC first."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_query(
    account_id: str, site_tag: str, start: datetime, end: datetime, top: int = TOP
) -> str:
    if not (valid_id(account_id) and valid_id(site_tag)):
        raise CloudflareUnavailableError("auth", "account id or site tag is not 32 hex")
    when = f'datetime_geq: "{_utc(start)}", datetime_leq: "{_utc(end)}"'
    filter_text = f'{{ siteTag: "{site_tag}", {when} }}'
    top = min(max(top, 1), MAX_TOP)
    blocks = [_block("total", filter_text, None, top)]
    blocks += [_block(alias, filter_text, dim, top) for alias, dim in DIMENSIONS.items()]
    return (
        f'query {{ viewer {{ accounts(filter: {{ accountTag: "{account_id}" }}) {{ '
        + " ".join(blocks)
        + " } } }"
    )


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except TypeError, ValueError:
        return 0


def parse_summary(body: Any) -> CloudflareSummary:
    if not isinstance(body, dict):
        raise CloudflareUnavailableError("query", "not an object")
    errors = body.get("errors") or []
    if errors:
        message = str(errors[0].get("message", "")) if isinstance(errors[0], dict) else ""
        code = "auth" if "authoriz" in message.lower() or "permission" in message.lower() else ""
        raise CloudflareUnavailableError(code or "query", message[:300])
    try:
        account = body["data"]["viewer"]["accounts"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise CloudflareUnavailableError("auth", "no such account") from exc
    total = (account.get("total") or [{}])[0] or {}
    lists: dict[str, list[CountedName]] = {}
    for alias, dimension in DIMENSIONS.items():
        rows = []
        for row in account.get(alias) or []:
            name = str((row.get("dimensions") or {}).get(dimension) or "")
            visits = _int((row.get("sum") or {}).get("visits"))
            rows.append(CountedName(name=name, count=_int(row.get("count")), visits=visits))
        lists[alias] = rows
    return CloudflareSummary(
        page_views=_int(total.get("count")),
        visits=_int((total.get("sum") or {}).get("visits")),
        lists=lists,
    )


class CloudflareAnalyticsClient:
    def __init__(
        self,
        token: str,
        account_id: str,
        site_tag: str,
        *,
        http: httpx.Client | None = None,
        url: str = GRAPHQL_URL,
    ) -> None:
        self._token = token
        self._account_id = account_id.strip().lower()
        self._site_tag = site_tag.strip().lower()
        self._http = http or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._url = url

    def summary(self, start: datetime, end: datetime, top: int = TOP) -> CloudflareSummary:
        query = build_query(self._account_id, self._site_tag, start, end, top)
        try:
            response = self._http.post(
                self._url,
                json={"query": query},
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.HTTPError as exc:
            raise CloudflareUnavailableError("http", type(exc).__name__) from None
        if response.status_code in (401, 403):
            raise CloudflareUnavailableError("auth", f"HTTP {response.status_code}")
        if not response.is_success:
            raise CloudflareUnavailableError("http", f"HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise CloudflareUnavailableError("query", "not JSON") from None
        return parse_summary(body)


CACHE_SECONDS = 600


class CachedCloudflare:
    """Asks Cloudflare at most once per period every CACHE_SECONDS; errors are not cached."""

    def __init__(self, client: CloudflareAnalyticsClient, seconds: float = CACHE_SECONDS) -> None:
        self._client = client
        self._seconds = seconds
        self._lock = threading.Lock()
        self._saved: dict[int, tuple[float, CloudflareSummary]] = {}

    def summary(self, days: int, start: datetime, end: datetime) -> CloudflareSummary:
        now = time.monotonic()
        with self._lock:
            saved = self._saved.get(days)
            if saved is not None and now - saved[0] < self._seconds:
                return saved[1]
        found = replace(self._client.summary(start, end), fetched_at=datetime.now(UTC))
        with self._lock:
            self._saved[days] = (now, found)
        return found

    def uncached(self, start: datetime, end: datetime, top: int) -> CloudflareSummary:
        """Straight to Cloudflare (spec 0002: the history task asks each day once)."""
        return self._client.summary(start, end, top)
