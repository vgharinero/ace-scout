"""What every source looks like."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from ..http import HttpClient
    from ..models import Observation, Tour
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
