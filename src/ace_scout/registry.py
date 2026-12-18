"""The tournament registry: a curated list of tour-level tournaments.

Sources do not share identifiers: ESPN calls Brisbane ``970``, the ATP ``339`` and Wikipedia
"Brisbane International". The registry (``data/tournaments.toml``) ties them together, and
stores the facts that rarely change: city, timezone, and the usual category and surface.
It is plain TOML so anyone can fix or extend it with a pull request.

Identifiers drift: sponsors rename tournaments, ESPN changes some event ids from one season to
the next, venues move. Lookups fall back from ids to names to cities. A tournament the sources
report but the registry does not know is not dropped: it is *discovered*, kept for the run with
``registered=False``, and reported so the registry can be updated.
"""

from __future__ import annotations

import re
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
    ids: dict[str, str] = field(default_factory=dict)  # atp, espn, espn_name, wikipedia (series title), feed
    cities: tuple[str, ...] = ()
    registered: bool = True  # False: discovered from the sources, missing from tournaments.toml

    @property
    def all_cities(self) -> tuple[str, ...]:
        return self.cities or (self.city,)


# Until the registry knows a tournament's timezone, assume the earliest one on Earth: an
# estimated voting close can then only be early, never late.
UNKNOWN_TIMEZONE = "Etc/GMT-14"
_GENERIC_WORDS = {"open", "the", "tennis", "championships", "presented", "international", "atp", "tour", "by", "and"}


def _norm(text: str) -> str:
    return strip_accents(text).casefold().replace("-", " ").strip()


def words(text: str) -> set[str]:
    """Distinctive words of a tournament name: "2027 Paris Masters" -> {"paris", "masters"}."""
    return set(re.findall(r"[a-z]{3,}", strip_accents(text).lower())) - _GENERIC_WORDS


def slug(text: str) -> str:
    text = re.sub(r"\s*\(.*?\)", "", strip_accents(text)).lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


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

    @property
    def discovered(self) -> list[TournamentInfo]:
        return [t for t in self.tournaments if not t.registered]

    def find(
        self,
        tour: Tour,
        *,
        espn: str | None = None,
        wikipedia: str | None = None,
        name: str | None = None,
        city: str | None = None,
        category: str | None = None,
    ) -> TournamentInfo | None:
        """Find a tournament by any of its identifiers, from the most to the least reliable."""
        candidates = self.for_tour(tour)
        if espn is not None:
            found = next((t for t in candidates if t.ids.get("espn") == espn), None)
            if found:
                return found
        if wikipedia is not None:
            title = _norm(wikipedia)
            found = next((t for t in candidates if t.ids.get("wikipedia") and _norm(t.ids["wikipedia"]) == title), None)
            if found:
                return found
        if category is not None:
            candidates = [t for t in candidates if t.category == category] or candidates
        if city is not None:
            cities = {_norm(part) for part in city.replace("/", ",").split(",")}
            by_city = [t for t in candidates if cities & {_norm(c) for c in t.all_cities}]
            if len(by_city) == 1:
                return by_city[0]
            if by_city:
                candidates = by_city
        named = name or wikipedia
        if named:
            wanted = words(named)
            by_name = [t for t in candidates if wanted and _same_words(wanted, t)]
            if len(by_name) == 1:
                return by_name[0]
        return None

    def discover(self, tour: Tour, *, name: str, city: str, country: str, category: str, surface: str | None, indoor: bool, wikipedia: str) -> TournamentInfo:
        """Keep a tournament the registry does not know, for the rest of the run."""
        key = slug(city) if self.get(slug(city)) is None else slug(name)
        found = self.get(key)
        if found:
            return found
        tournament = TournamentInfo(
            key=key,
            name=name,
            tours=(tour,),
            city=city,
            country=country,
            country_code="",
            timezone=UNKNOWN_TIMEZONE,
            category=category,
            surface=surface or "Hard",
            indoor=indoor,
            ids={"wikipedia": wikipedia},
            registered=False,
        )
        self.tournaments.append(tournament)
        self._by_key[key] = tournament
        return tournament


def _same_words(wanted: set[str], tournament: TournamentInfo) -> bool:
    for label in (tournament.name, tournament.ids.get("wikipedia", ""), tournament.ids.get("espn_name", "")):
        known = words(label)
        if known and (wanted <= known or known <= wanted):
            return True
    return False
