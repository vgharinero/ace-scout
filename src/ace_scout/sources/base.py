"""What every source looks like."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from ..models import ROUNDS

if TYPE_CHECKING:
    from ..http import HttpClient
    from ..models import Draw, Observation, Player, Tour
    from ..registry import Registry, TournamentInfo


@dataclass(frozen=True)
class SourceInfo:
    name: str
    title: str
    homepage: str
    license: str
    notes: str
    fields: tuple[str, ...]


class Source:
    """A data source. Sources never decide anything: they only report observations.

    ``season`` is called once per season and should be cheap (one or two requests).
    ``edition`` is called for a single tournament and may fetch detail pages.
    Both return an empty list for anything they do not cover.
    """

    info: ClassVar[SourceInfo]

    def __init__(self, client: HttpClient, registry: Registry) -> None:
        self.client = client
        self.registry = registry

    @property
    def name(self) -> str:
        return self.info.name

    def season(self, season: int, tour: Tour) -> list[Observation]:
        return []

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        return []


def subject(tour: str, season: int, key: str) -> str:
    return f"{tour}/{season}/{key}"


def first_round_losers(draw: Draw | None, id_key: str) -> list[Player] | None:
    """The players who lost their first main draw match, once every one of those matches is over.

    ``id_key`` names the source's own id in ``Player.ids``, the one its matches refer to. While a
    first round match is unplayed or a slot is still open the answer is None: a partial list is
    never reported, because it would read as "these are all of them".
    """
    if draw is None or not draw.matches or draw.size < 2 or draw.size & (draw.size - 1):
        return None
    rounds = draw.size.bit_length() - 1
    if rounds > len(ROUNDS):
        return None
    first = ROUNDS[len(ROUNDS) - rounds]
    by_id = {p.ids[id_key]: p for p in draw.players if id_key in p.ids}
    matches = [m for m in draw.matches if m.round == first]
    losers: list[Player] = []
    for match in matches:
        a, b = match.players
        if a is None or b is None:
            if (a or b) and match.completed and match.winner == (a or b):
                continue  # a bye
            return None
        if not match.completed or match.winner not in (a, b):
            return None
        loser = b if match.winner == a else a
        if loser not in by_id:
            return None
        losers.append(by_id[loser])
    return losers or None
