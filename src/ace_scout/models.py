"""Canonical data model shared by every source and sink."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal

Tour = Literal["atp", "wta"]
TOURS: tuple[Tour, ...] = ("atp", "wta")

# Tournament categories, using the codes Ace Masters already used:
# 250 / 500 / 1000 (Masters), GS (Grand Slam), WC (ATP or WTA Finals), OS (Olympics),
# NG (Next Gen Finals) and TEAM (United Cup, Davis Cup, Laver Cup...).
CATEGORIES = ("250", "500", "1000", "GS", "WC", "OS", "NG", "TEAM")
SURFACES = ("Hard", "Clay", "Grass")

# Main draw rounds, from the first possible round to the final.
ROUNDS = ("R128", "R64", "R32", "R16", "QF", "SF", "F")

FactStatus = Literal["confirmed", "provisional", "disputed", "unknown"]


@dataclass
class Player:
    """A player as seen across sources. ``key`` is the canonical id (see :mod:`ace_scout.identity`)."""

    key: str
    name: str
    short_name: str
    country: str | None = None  # IOC code, upper case (ITA, ESP, USA...)
    ids: dict[str, str] = field(default_factory=dict)  # per-source ids: {"atp": "S0AG", "espn": "...", ...}


@dataclass
class Entry:
    """One slot of a main draw: a player, or a placeholder while the draw is not complete."""

    player: Player | None
    seed: str | None = None  # "1".."32", or WC / Q / LL / PR / SE / ALT
    placeholder: Literal["qualifier", "bye", "tbd"] | None = None


@dataclass
class Match:
    round: str  # one of ROUNDS
    players: tuple[str | None, str | None]  # player keys
    winner: str | None = None
    scheduled_at: datetime | None = None
    completed: bool = False
    score: str | None = None  # games of each set from the winner's side: "6-2 7-6(1)"


@dataclass
class Draw:
    size: int
    entries: list[Entry]
    matches: list[Match] = field(default_factory=list)

    @property
    def players(self) -> list[Player]:
        return [entry.player for entry in self.entries if entry.player]

    @property
    def open_slots(self) -> int:
        return sum(1 for entry in self.entries if entry.player is None and entry.placeholder != "bye")


@dataclass
class MatchReport:
    """One main draw match as a source reports it, with players instead of the source's ids."""

    round: str
    players: tuple[Player, Player]
    winner: Player | None = None
    score: str | None = None
    scheduled_at: datetime | None = None
    completed: bool = False


@dataclass
class SettledMatch:
    """A match after consensus: the winner and the score agreed by the sources that report it.

    ``status`` is the status of the winner (``unknown`` until the match is over); ``score_status``
    that of the score. ``scheduled_at`` is the start time in UTC, when a source gives one.
    """

    round: str
    players: tuple[Player, Player]
    winner: Player | None
    score: str | None
    scheduled_at: datetime | None
    status: FactStatus
    score_status: FactStatus
    sources: list[str] = field(default_factory=list)

    @property
    def completed(self) -> bool:
        return self.winner is not None


@dataclass
class StatLeader:
    """The player with the highest total of a statistic in a tournament: most aces, most double
    faults. Ties have no leader."""

    player: Player
    value: int


@dataclass
class Results:
    champion: Player
    runner_up: Player
    semifinalists: tuple[Player, Player]  # the two players who lost in the semifinals


@dataclass
class Observation:
    """One claim made by one source: "``source`` says ``field`` of ``subject`` is ``value``"."""

    subject: str  # "atp/2026/wimbledon"
    field: str  # "category", "surface", "starts_at", "draw", "results"...
    value: Any
    source: str
    url: str | None = None
    observed_at: datetime | None = None


@dataclass
class Fact:
    """The value ace-scout settled on for one field, with how sure it is and why."""

    value: Any
    status: FactStatus
    sources: list[str] = field(default_factory=list)  # sources backing the value
    dissent: dict[str, Any] = field(default_factory=dict)  # source -> the different value it reported
    score: float = 0.0

    @property
    def confirmed(self) -> bool:
        return self.status == "confirmed"


def to_jsonable(value: Any) -> Any:
    """Convert models (and nested containers) into plain JSON types."""
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if hasattr(value, "__dataclass_fields__"):
        return {key: to_jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set):
        return [to_jsonable(item) for item in value]
    return value
