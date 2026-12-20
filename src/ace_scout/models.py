"""Canonical data model shared by every source and sink."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal

Tour = Literal["atp", "wta"]
TOURS: tuple[Tour, ...] = ("atp", "wta")

# The event of a tournament an edition describes. Only singles for now: doubles would be a
# second event of the same tournament (see docs/architecture.md, "Doubles").
Event = Literal["singles"]

# Tournament categories, using the codes Ace Masters already used:
# 250 / 500 / 1000 (Masters), GS (Grand Slam), WC (ATP or WTA Finals), OS (Olympics),
# NG (Next Gen Finals) and TEAM (United Cup, Davis Cup, Laver Cup...).
Category = Literal["250", "500", "1000", "GS", "WC", "OS", "NG", "TEAM"]
CATEGORIES: tuple[Category, ...] = ("250", "500", "1000", "GS", "WC", "OS", "NG", "TEAM")
Surface = Literal["Hard", "Clay", "Grass"]
SURFACES: tuple[Surface, ...] = ("Hard", "Clay", "Grass")

# Main draw rounds, from the first possible round to the final.
Round = Literal["R128", "R64", "R32", "R16", "QF", "SF", "F"]
ROUNDS: tuple[Round, ...] = ("R128", "R64", "R32", "R16", "QF", "SF", "F")

FactStatus = Literal["confirmed", "provisional", "disputed", "unknown"]
Placeholder = Literal["qualifier", "bye", "tbd"]


@dataclass(kw_only=True)
class Player:
    """A player as seen across sources.

    ``key`` is the canonical id: ``atp:S0AG`` or ``wta:320760`` from the official id, else one
    derived from the name. Treat it as an opaque string: compare keys, do not parse them.
    """

    key: str
    name: str
    short_name: str
    country: str | None = None  # IOC code, upper case (ITA, ESP, USA...)
    ids: dict[str, str] = field(default_factory=dict)  # per-source ids: {"atp": "S0AG", "espn": "...", ...}


@dataclass(kw_only=True)
class Entry:
    """One slot of a main draw: a player, or a placeholder while the draw is not complete."""

    player: Player | None
    seed: str | None = None  # "1".."32", or WC / Q / LL / PR / SE / ALT
    placeholder: Placeholder | None = None


@dataclass(kw_only=True)
class Draw:
    """A main draw: ``size`` slots, in draw order (byes and open slots included)."""

    size: int
    entries: list[Entry]

    @property
    def players(self) -> list[Player]:
        return [entry.player for entry in self.entries if entry.player]

    @property
    def open_slots(self) -> int:
        return sum(1 for entry in self.entries if entry.player is None and entry.placeholder != "bye")


@dataclass(kw_only=True)
class MatchReport:
    """One main draw match as one source reports it: the value of a ``matches`` observation."""

    round: Round
    players: tuple[Player, Player]
    winner: Player | None = None
    score: str | None = None
    scheduled_at: datetime | None = None
    completed: bool = False


@dataclass(kw_only=True)
class Match:
    """A main draw match after consensus: the winner and the score agreed by the sources that
    report it.

    ``players`` puts the winner first once there is one. ``score`` is written from the winner's
    side (``"6-2 7-6(1)"``). ``status`` is the status of the winner (``unknown`` until the match
    is over); ``score_status`` that of the score. ``scheduled_at`` is the start time in UTC, when
    a source gives one.
    """

    round: Round
    players: tuple[Player, Player]
    winner: Player | None = None
    score: str | None = None
    scheduled_at: datetime | None = None
    status: FactStatus = "unknown"
    score_status: FactStatus = "unknown"
    sources: list[str] = field(default_factory=list)

    @property
    def completed(self) -> bool:
        return self.winner is not None


@dataclass(kw_only=True)
class StatLeader:
    """The player with the highest total of a statistic in a tournament: most aces, most double
    faults. Ties have no leader."""

    player: Player
    value: int


@dataclass(kw_only=True)
class Results:
    """The last three rounds of a finished tournament."""

    champion: Player
    runner_up: Player
    semifinalists: tuple[Player, Player]  # the two players who lost in the semifinals


@dataclass(kw_only=True)
class Observation:
    """One claim made by one source: "``source`` says ``field`` of ``subject`` is ``value``"."""

    subject: str  # "atp/2026/wimbledon"
    field: str  # "category", "surface", "starts_at", "draw", "results"...
    value: Any
    source: str
    url: str | None = None
    observed_at: datetime | None = None


@dataclass(kw_only=True)
class Fact:
    """The value ace-scout settled on for one field, with how sure it is and why.

    ``support`` is the summed weight of the sources backing the value.
    """

    value: Any
    status: FactStatus
    sources: list[str] = field(default_factory=list)  # sources backing the value
    dissent: dict[str, Any] = field(default_factory=dict)  # source -> the different value it reported
    support: float = 0.0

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

__all__ = [
    "CATEGORIES",
    "ROUNDS",
    "SURFACES",
    "TOURS",
    "Category",
    "Draw",
    "Entry",
    "Event",
    "Fact",
    "FactStatus",
    "Match",
    "MatchReport",
    "Observation",
    "Placeholder",
    "Player",
    "Results",
    "Round",
    "StatLeader",
    "Surface",
    "Tour",
]
