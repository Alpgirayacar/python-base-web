"""Time as a dependency: services ask a Clock, so tests can fix "now"."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

LOCAL_ZONE = ZoneInfo("Europe/Istanbul")


class Clock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def today(self) -> date:
        """The calendar day in the site's time zone (statistics are kept per local day)."""
        return self.now().astimezone(LOCAL_ZONE).date()


class FixedClock(Clock):
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment
