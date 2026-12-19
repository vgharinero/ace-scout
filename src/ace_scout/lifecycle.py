"""Tournament lifecycle: the moments a prediction game cares about.

A tournament moves through four phases:

* ``scheduled``: on the calendar, the main draw is not out yet,
* ``voting``: the main draw is out (qualifier slots may still be pending) and the first main
  draw match has not started: this is when predictions can be made,
* ``live``: the first main draw match has started, predictions are locked,
* ``completed``: the final is played and the results are confirmed by the sources.

Voting closes with the **first main draw match**, not with the start of the event: Wimbledon
2026 started on June 22 with qualifying, but the main draw began on June 29 at 10:05 UTC.
Until the order of play is published, the close is estimated conservatively and reported as
provisional: local midnight of the first main draw day when ESPN already lists it, otherwise
local midnight of the day before the tournament week.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from .models import Draw, Fact

DrawState = Literal["none", "partial", "awaiting_qualifiers", "complete"]
Phase = Literal["scheduled", "voting", "live", "completed"]


def draw_state(draw: Draw | None, qualifying_size: int | None = None) -> DrawState:
    """How far the main draw is from being usable for predictions."""
    if draw is None or not draw.players:
        return "none"
    open_slots = draw.open_slots
    if open_slots == 0:
        return "complete"
    # Qualifying draws send a quarter of their players to the main draw (16Q -> 4 qualifiers).
    # Without that information, an eighth of the main draw is a good estimate (32 -> 4, 128 -> 16).
    expected_qualifiers = qualifying_size // 4 if qualifying_size else max(draw.size // 8, 1)
    return "awaiting_qualifiers" if open_slots <= expected_qualifiers else "partial"


def local_midnight(day: date, timezone: str) -> datetime:
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(timezone)).astimezone(UTC)


def estimated_start(week: date, timezone: str) -> datetime:
    """Local midnight of the day before the tournament week: the earliest main draw day."""
    return local_midnight(week - timedelta(days=1), timezone)


def estimated_end(week: date, timezone: str, weeks: int = 1) -> datetime:
    local = datetime.combine(week + timedelta(days=7 * weeks), time.min, tzinfo=ZoneInfo(timezone))
    return local.astimezone(UTC)


def phase(draw: Fact, results: Fact, starts_at: Fact, state: DrawState, now: datetime | None = None) -> Phase:
    now = now or datetime.now(UTC)
    if results.confirmed:
        return "completed"
    if starts_at.value and now >= starts_at.value:
        return "live"
    if draw.confirmed and state in ("awaiting_qualifiers", "complete"):
        return "voting"
    return "scheduled"
