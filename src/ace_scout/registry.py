"""The tournament registry: a curated list of tour-level tournaments.

Sources do not share identifiers: ESPN calls Brisbane ``970``, the ATP ``339`` and Wikipedia
"Brisbane International". The registry (``data/tournaments.toml``) ties them together, and
stores the facts that rarely change: city, timezone, and the usual category and surface.
It is plain TOML so anyone can fix or extend it with a pull request.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .identity import strip_accents
from .models import Tour


@dataclass(frozen=True)
class TournamentInfo:
    key: str
    name: str
    tours: tuple[str, ...]
    city: str
    country: str
    country_code: str  # IOC
    timezone: str
    category: str
    surface: str
    indoor: bool = False
    ids: dict[str, str] = field(default_factory=dict)  # atp, espn, wikipedia (series article title), feed
    cities: tuple[str, ...] = ()

    @property
    def all_cities(self) -> tuple[str, ...]:
        return self.cities or (self.city,)


def _norm(text: str) -> str:
    return strip_accents(text).casefold().replace("-", " ").strip()


class Registry:
    def __init__(self, tournaments: list[TournamentInfo]) -> None:
        self.tournaments = tournaments
        self._by_key = {t.key: t for t in tournaments}

    @classmethod
    def load(cls, path: Path | None = None) -> Registry:
        if path is None:
            text = resources.files("ace_scout.data").joinpath("tournaments.toml").read_text(encoding="utf-8")
        else:
            text = path.read_text(encoding="utf-8")
        data = tomllib.loads(text)
        tournaments = []
        for key, item in data.items():
            tournaments.append(
                TournamentInfo(
                    key=key,
                    name=item["name"],
                    tours=tuple(item.get("tours", ["atp"])),
                    city=item["city"],
                    cities=tuple(item.get("cities", ())),
                    country=item["country"],
                    country_code=item["country_code"],
                    timezone=item["timezone"],
                    category=item["category"],
                    surface=item["surface"],
                    indoor=item.get("indoor", False),
                    ids={k: str(v) for k, v in item.get("ids", {}).items()},
                )
            )
        return cls(tournaments)

    def get(self, key: str) -> TournamentInfo | None:
        return self._by_key.get(key)

    def for_tour(self, tour: Tour) -> list[TournamentInfo]:
        return [t for t in self.tournaments if tour in t.tours]

    def find(
        self,
        tour: Tour,
        *,
        espn: str | None = None,
        wikipedia: str | None = None,
        city: str | None = None,
        category: str | None = None,
    ) -> TournamentInfo | None:
        """Find a tournament by any of its identifiers, from the most to the least reliable."""
        candidates = self.for_tour(tour)
        if espn is not None:
            return next((t for t in candidates if t.ids.get("espn") == espn), None)
        if wikipedia is not None:
            title = _norm(wikipedia)
            found = next((t for t in candidates if t.ids.get("wikipedia") and _norm(t.ids["wikipedia"]) == title), None)
            if found:
                return found
        if city is not None:
            cities = {_norm(part) for part in city.replace("/", ",").split(",")}
            matches = [t for t in candidates if cities & {_norm(c) for c in t.all_cities}]
            if category is not None and len(matches) > 1:
                matches = [t for t in matches if t.category == category] or matches
            if len(matches) == 1:
                return matches[0]
        return None
