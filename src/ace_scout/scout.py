"""The aggregator: asks every source, reconciles their answers and assembles tournaments."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from . import consensus, lifecycle
from .http import HttpClient, SourceError
from .identity import PlayerIndex
from .models import ROUNDS, Draw, Entry, Fact, Observation, Player, Results, Tour
from .registry import Registry, TournamentInfo
from .sources.base import Source, first_round, subject
from .sources.espn import Espn
from .sources.slams import GrandSlamFeeds
from .sources.tennisabstract import TennisAbstract
from .sources.wikidata import official_ids
from .sources.wikipedia import Wikipedia

# Wikipedia goes first: its season table is where tournaments missing from the registry are discovered
SOURCES: dict[str, type[Source]] = {"wikipedia": Wikipedia, "espn": Espn, "slams": GrandSlamFeeds, "tennisabstract": TennisAbstract}
FIELDS = ("name", "category", "surface", "indoor", "city", "country", "timezone", "qualifying_size", "draw", "results")
ROUND_FIELDS = tuple(f"losers_{name}" for name in ROUNDS)


@dataclass
class Edition:
    """One tournament in one season, with every field settled by consensus."""

    tournament: TournamentInfo
    season: int
    tour: Tour
    facts: dict[str, Fact]
    observations: list[Observation] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    def __getitem__(self, name: str) -> Any:
        return self.facts[name].value if name in self.facts else None

    @property
    def key(self) -> str:
        return self.tournament.key

    @property
    def draw(self) -> Draw | None:
        return self["draw"]

    @property
    def results(self) -> Results | None:
        return self["results"]

    @property
    def first_round_losers(self) -> list[Player] | None:
        return self["first_round_losers"]

    def losers(self, round: str) -> list[Player] | None:
        """The players who lost in ``round`` ("R32", "QF"...), once every match of it is over."""
        return self[f"losers_{round}"]

    @property
    def exits(self) -> dict[str, str]:
        """The round each player went out in, by player key, for the rounds settled so far.
        The champion's value is "W"."""
        out = {p.key: name for name in ROUNDS for p in self.losers(name) or []}
        if self.results:
            out[self.results.champion.key] = "W"
        return out

    @property
    def starts_at(self) -> datetime | None:
        return self["starts_at"]

    @property
    def ends_at(self) -> datetime | None:
        return self["ends_at"]

    @property
    def draw_state(self) -> lifecycle.DrawState:
        return lifecycle.draw_state(self.draw, self["qualifying_size"])

    def phase(self, now: datetime | None = None) -> lifecycle.Phase:
        return lifecycle.phase(self.facts["draw"], self.facts["results"], self.facts["starts_at"], self.draw_state, now)

    def explain(self, name: str) -> list[Observation]:
        if name == "first_round_losers" and self.draw and first_round(self.draw.size):
            name = f"losers_{first_round(self.draw.size)}"
        return [obs for obs in self.observations if obs.field == name]


class Scout:
    """Entry point of the library.

    >>> scout = Scout()
    >>> for edition in scout.calendar(2026):
    ...     print(edition.key, edition["category"], edition.phase())
    """

    def __init__(
        self,
        client: HttpClient | None = None,
        registry: Registry | None = None,
        disabled: tuple[str, ...] = (),
    ) -> None:
        self.client = client or HttpClient()
        self.registry = registry or Registry.load()
        self.disabled = set(disabled)
        self.sources = [cls(self.client, self.registry) for name, cls in SOURCES.items() if name not in self.disabled]

    # -- public API ---------------------------------------------------------------------------

    def calendar(self, season: int, tour: Tour = "atp") -> list[Edition]:
        """Every tournament of a season, from season-wide requests only (a handful in total)."""
        observations, errors = self._season_observations(season, tour)
        by_subject: dict[str, list[Observation]] = defaultdict(list)
        for obs in observations:
            by_subject[obs.subject].append(obs)

        editions = []
        for tournament in self.registry.for_tour(tour):
            found = by_subject.get(subject(tour, season, tournament.key))
            if found:
                editions.append(self._assemble(tournament, season, tour, found, errors))
        return sorted(editions, key=lambda e: (e.starts_at or datetime.max.replace(tzinfo=UTC), e.key))

    def edition(self, key: str, season: int, tour: Tour = "atp") -> Edition:
        """One tournament with every detail: draw pages, official feeds and player ids."""
        tournament = self.registry.get(key)
        if tournament is None:
            raise KeyError(f"Unknown tournament {key!r}. Run `ace-scout calendar` to list them.")
        observations, errors = self._season_observations(season, tour)
        observations = [obs for obs in observations if obs.subject == subject(tour, season, key)]
        for source in self.sources:
            try:
                observations += source.edition(season, tour, tournament)
            except SourceError as error:
                errors[source.name] = str(error)
        if "wikidata" not in self.disabled:
            self._add_official_ids(observations, tour, errors)
        return self._assemble(tournament, season, tour, observations, errors)

    # -- internals ----------------------------------------------------------------------------

    def _season_observations(self, season: int, tour: Tour) -> tuple[list[Observation], dict[str, str]]:
        observations: list[Observation] = []
        errors: dict[str, str] = {}
        for source in self.sources:
            try:
                observations += source.season(season, tour)
            except SourceError as error:
                errors[source.name] = str(error)
        return observations, errors

    def _add_official_ids(self, observations: list[Observation], tour: Tour, errors: dict[str, str]) -> None:
        players = [p for obs in observations for p in _players_in(obs.value) if p.ids.get("wikipedia") and not p.ids.get(tour)]
        if not players:
            return
        try:
            ids = official_ids(self.client, [p.ids["wikipedia"] for p in players], tour)
        except SourceError as error:
            errors["wikidata"] = str(error)
            return
        for player in players:
            if player.ids["wikipedia"] in ids:
                player.ids[tour] = ids[player.ids["wikipedia"]]

    def _assemble(self, tournament: TournamentInfo, season: int, tour: Tour, observations: list[Observation], errors: dict[str, str]) -> Edition:
        subj = subject(tour, season, tournament.key)
        # A discovered tournament's registry entry was built from the sources: it is no extra vote
        curated = ("name", "category", "surface", "indoor") if tournament.registered else ()
        registry = [
            Observation(subject=subj, field=name, value=value, source="registry")
            for name, value in (
                ("name", tournament.name),
                ("category", tournament.category),
                ("surface", tournament.surface),
                ("indoor", tournament.indoor),
                ("city", tournament.city),
                ("country", tournament.country),
                ("timezone", tournament.timezone),
            )
            if name in curated or name in ("city", "country", "timezone")
        ]
        # A source reports each field once: detail pages (read later) replace season-wide data
        latest: dict[tuple[str, str], Observation] = {}
        for obs in registry + observations:
            latest[(obs.source, obs.field)] = obs
        observations = list(latest.values())

        facts = {name: consensus.resolve(name, observations) for name in FIELDS + ROUND_FIELDS}
        index = _player_index(observations, tour)
        facts["draw"] = replace(facts["draw"], value=_canonical_draw(facts["draw"].value, index))
        facts["results"] = replace(facts["results"], value=_canonical_results(facts["results"].value, index))
        for name in ROUND_FIELDS:
            losers = facts[name].value
            facts[name] = replace(facts[name], value=[_canonical(p, index) for p in losers] if losers else None)
        # The first round depends on the size of the draw: 32 players start in the R32
        first = first_round(facts["draw"].value.size) if facts["draw"].value else None
        facts["first_round_losers"] = facts[f"losers_{first}"] if first else Fact(value=None, status="unknown")
        facts["starts_at"] = self._starts_at(observations, tournament)
        facts["ends_at"] = self._ends_at(observations, tournament)
        return Edition(tournament=tournament, season=season, tour=tour, facts=facts, observations=observations, errors=dict(errors))

    def _starts_at(self, observations: list[Observation], tournament: TournamentInfo) -> Fact:
        fact = consensus.resolve("starts_at", observations)
        if fact.value is not None:
            return fact
        # Without the order of play: the first main draw day if known, else the tournament week
        day = consensus.resolve("first_day", observations)
        if day.value is not None:
            return Fact(value=lifecycle.local_midnight(day.value, tournament.timezone), status="provisional", sources=[*day.sources, "estimate"])
        week = next((obs.value for obs in observations if obs.field == "week"), None)
        if week is None:
            return fact
        return Fact(value=lifecycle.estimated_start(week, tournament.timezone), status="provisional", sources=["estimate"])

    def _ends_at(self, observations: list[Observation], tournament: TournamentInfo) -> Fact:
        fact = consensus.resolve("ends_at", observations)
        if fact.value is not None:
            return fact
        week = next((obs.value for obs in observations if obs.field == "week"), None)
        weeks = 2 if tournament.category == "GS" else 1
        if week is None:
            return fact
        return Fact(value=lifecycle.estimated_end(week, tournament.timezone, weeks), status="provisional", sources=["estimate"])


def _players_in(value: Any) -> list[Player]:
    if isinstance(value, Draw):
        return value.players
    if isinstance(value, Results):
        return [value.champion, value.runner_up, *value.semifinalists]
    if isinstance(value, list) and all(isinstance(p, Player) for p in value):
        return value
    return []


def _player_index(observations: list[Observation], tour: Tour) -> PlayerIndex:
    # Players with an official id first, so everyone else merges into them
    index = PlayerIndex()
    players = [p for obs in observations for p in _players_in(obs.value)]
    for player in sorted(players, key=lambda p: (tour not in p.ids, "wikipedia" not in p.ids)):
        index.resolve(Player(key="", name=player.name, short_name=player.short_name, country=player.country, ids=dict(player.ids)))
    return index


def _canonical(player: Player, index: PlayerIndex) -> Player:
    return index.resolve(Player(key="", name=player.name, short_name=player.short_name, country=player.country, ids=dict(player.ids)))


def _canonical_draw(draw: Draw | None, index: PlayerIndex) -> Draw | None:
    if draw is None:
        return None
    entries = [Entry(player=_canonical(e.player, index) if e.player else None, seed=e.seed, placeholder=e.placeholder) for e in draw.entries]
    return Draw(size=draw.size, entries=entries, matches=draw.matches)


def _canonical_results(results: Results | None, index: PlayerIndex) -> Results | None:
    if results is None:
        return None
    a, b = results.semifinalists
    return Results(_canonical(results.champion, index), _canonical(results.runner_up, index), (_canonical(a, index), _canonical(b, index)))


__all__ = ["Edition", "Scout"]
