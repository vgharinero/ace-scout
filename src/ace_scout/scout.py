"""The aggregator: asks every source, reconciles their answers and assembles tournaments."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from . import consensus, lifecycle
from .http import HttpClient, SourceError
from .identity import PlayerIndex
from .models import ROUNDS, TOURS, Draw, Entry, Event, Fact, Match, MatchReport, Observation, Player, Results, Round, StatLeader, Tour
from .registry import Registry, TournamentInfo
from .sources.base import Source, first_round, subject
from .sources.espn import Espn
from .sources.slams import GrandSlamFeeds
from .sources.tennisabstract import TennisAbstract
from .sources.wikidata import official_ids
from .sources.wikipedia import Wikipedia
from .sources.wtatennis import WtaTennis

# Wikipedia goes first: its season table is where tournaments missing from the registry are discovered
SOURCES: dict[str, type[Source]] = {"wikipedia": Wikipedia, "espn": Espn, "slams": GrandSlamFeeds, "tennisabstract": TennisAbstract, "wtatennis": WtaTennis}
# Every name ``disabled`` accepts: the sources, plus Wikidata, which only adds official player ids
SOURCE_NAMES = (*SOURCES, "wikidata")
FIELDS = ("name", "category", "surface", "indoor", "city", "country", "timezone", "qualifying_size", "draw", "results")
STAT_FIELDS = ("most_aces", "most_double_faults")
ROUND_FIELDS = tuple(f"losers_{name}" for name in ROUNDS)


@dataclass(kw_only=True)
class Edition:
    """One event of a tournament in one season, with every field settled by consensus.

    ``facts`` holds every field by name (``draw``, ``results``, ``losers_QF``...); the properties
    are shortcuts to their values. ``errors`` names the sources that could not be read, with why.
    """

    tournament: TournamentInfo
    season: int
    tour: Tour
    event: Event = "singles"
    facts: dict[str, Fact]
    observations: list[Observation] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    matches: list[Match] = field(default_factory=list)  # main draw matches, by round and time

    def __getitem__(self, name: str) -> Any:
        """The value of a field, or None when nobody reported it."""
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

    def losers(self, round: Round) -> list[Player] | None:
        """The players who lost in ``round`` ("R32", "QF"...), once every match of it is over."""
        return self[f"losers_{round}"]

    @property
    def exits(self) -> dict[str, str]:
        """The round each player went out in, by player key, for the rounds settled so far.
        The champion's value is "W"; at round robin events (ATP Finals, Next Gen Finals), "RR"
        for the players who did not make the knockout stage, once the event is over."""
        out = {p.key: name for name in ROUNDS for p in self.losers(name) or []}
        if self.results:
            out[self.results.champion.key] = "W"
            if self["category"] in ("WC", "NG") and self.draw:
                out.update({p.key: "RR" for p in self.draw.players if p.key not in out})
        return out

    @property
    def most_aces(self) -> StatLeader | None:
        return self["most_aces"]

    @property
    def most_double_faults(self) -> StatLeader | None:
        return self["most_double_faults"]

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
        """The phase of the edition at ``now`` (default: the current time)."""
        return lifecycle.phase(self.facts["draw"], self.facts["results"], self.facts["starts_at"], self.draw_state, now)

    def explain(self, name: str) -> list[Observation]:
        """The observations behind a field, from every source that reported it."""
        if name == "first_round_losers" and self.draw and first_round(self.draw.size):
            name = f"losers_{first_round(self.draw.size)}"
        return [obs for obs in self.observations if obs.field == name]


class Scout:
    """Entry point of the library.

    >>> scout = Scout()
    >>> for edition in scout.calendar(2026, "atp"):
    ...     print(edition.key, edition["category"], edition.phase())
    """

    def __init__(self, *, client: HttpClient | None = None, registry: Registry | None = None, disabled: Iterable[str] = ()) -> None:
        """``disabled`` names sources to skip: wikipedia, espn, slams, tennisabstract, wtatennis
        or wikidata. Unknown names raise ``ValueError``."""
        self._disabled = frozenset(disabled)
        unknown = sorted(self._disabled - set(SOURCE_NAMES))
        if unknown:
            raise ValueError(f"Unknown source {', '.join(map(repr, unknown))}: choose from {', '.join(SOURCE_NAMES)}")
        self.client = client or HttpClient()
        self.registry = registry or Registry.load()
        self._sources = [cls(self.client, self.registry) for name, cls in SOURCES.items() if name not in self._disabled]

    # -- public API ---------------------------------------------------------------------------

    def calendar(self, season: int, tour: Tour) -> list[Edition]:
        """Every tournament of a season, from season-wide requests only (a handful in total)."""
        return self._calendar(season, tour)[0]

    def edition(self, key: str, season: int, tour: Tour) -> Edition:
        """One tournament with every detail: draw pages, official feeds and player ids.

        Raises ``KeyError`` for a key the registry does not have for the tour, nor the season's
        calendar (see ``TournamentInfo.registered``).
        """
        _check_tour(tour)
        observations, errors = self._season_observations(season, tour)
        # After the season calendars, which add the tournaments the registry does not know yet
        tournament = self.registry.get(tour, key)
        if tournament is None:
            raise KeyError(f"Unknown {tour.upper()} tournament {key!r}. Run `ace-scout calendar --tour {tour}` to list them.")
        observations = [obs for obs in observations if obs.subject == subject(tour, season, key)]
        for source in self._sources:
            try:
                observations += source.edition(season, tour, tournament)
            except SourceError as error:
                errors[source.name] = str(error)
        if "wikidata" not in self._disabled:
            self._add_official_ids(observations, tour, errors)
        return self._assemble(tournament, season, tour, observations, errors)

    # -- internals ----------------------------------------------------------------------------

    def _calendar(self, season: int, tour: Tour) -> tuple[list[Edition], dict[str, str]]:
        """The calendar, and the sources that could not be read for it."""
        _check_tour(tour)
        observations, errors = self._season_observations(season, tour)
        by_subject: dict[str, list[Observation]] = defaultdict(list)
        for obs in observations:
            by_subject[obs.subject].append(obs)

        editions = []
        for tournament in self.registry.for_tour(tour):
            found = by_subject.get(subject(tour, season, tournament.key))
            if found:
                editions.append(self._assemble(tournament, season, tour, found, errors))
        return sorted(editions, key=lambda e: (e.starts_at or datetime.max.replace(tzinfo=UTC), e.key)), errors

    def _season_observations(self, season: int, tour: Tour) -> tuple[list[Observation], dict[str, str]]:
        observations: list[Observation] = []
        errors: dict[str, str] = {}
        for source in self._sources:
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

        facts = {name: consensus.resolve(name, observations) for name in FIELDS + ROUND_FIELDS + STAT_FIELDS}
        index = _player_index(observations, tour)
        facts["draw"] = replace(facts["draw"], value=_canonical_draw(facts["draw"].value, index))
        facts["results"] = replace(facts["results"], value=_canonical_results(facts["results"].value, index))
        for name in STAT_FIELDS:
            facts[name] = _checked_stat(facts[name], facts["results"], index)
        for name in ROUND_FIELDS:
            losers = facts[name].value
            facts[name] = replace(facts[name], value=[_canonical(p, index) for p in losers] if losers else None)
        # The first round depends on the size of the draw: 32 players start in the R32
        first = first_round(facts["draw"].value.size) if facts["draw"].value else None
        facts["first_round_losers"] = facts[f"losers_{first}"] if first else Fact(value=None, status="unknown")
        facts["starts_at"] = self._starts_at(observations, tournament)
        facts["ends_at"] = self._ends_at(observations, tournament)
        matches = _settle_matches(observations, index)
        return Edition(tournament=tournament, season=season, tour=tour, facts=facts, observations=observations, errors=dict(errors), matches=matches)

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


def _check_tour(tour: str) -> None:
    if tour not in TOURS:
        raise ValueError(f"Unknown tour {tour!r}: choose from {', '.join(TOURS)}")


def _players_in(value: Any) -> list[Player]:
    if isinstance(value, Draw):
        return value.players
    if isinstance(value, Results):
        return [value.champion, value.runner_up, *value.semifinalists]
    if isinstance(value, list) and all(isinstance(p, Player) for p in value):
        return value
    if isinstance(value, StatLeader):
        return [value.player]
    if isinstance(value, list) and all(isinstance(m, MatchReport) for m in value):
        return [p for m in value for p in m.players]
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


def _checked_stat(fact: Fact, results: Fact, index: PlayerIndex) -> Fact:
    """A statistic counts only for the tournament the other sources finished: the source it comes
    from must also back the confirmed results, or the statistic stays provisional."""
    if fact.value is None:
        return fact
    leader = StatLeader(player=_canonical(fact.value.player, index), value=fact.value.value)
    if fact.confirmed and not (results.confirmed and set(fact.sources) <= set(results.sources)):
        return replace(fact, value=leader, status="provisional")
    return replace(fact, value=leader)


def _settle_matches(observations: list[Observation], index: PlayerIndex) -> list[Match]:
    """One match per round and pair of players, with the winner and score settled by consensus."""
    groups: dict[tuple[str, frozenset[str]], dict[str, tuple[MatchReport, tuple[Player, Player], str | None]]] = {}
    for obs in observations:
        if obs.field != "matches":
            continue
        for report in obs.value:
            a, b = (_canonical(p, index) for p in report.players)
            if a.key == b.key:
                continue
            winner = _canonical(report.winner, index).key if report.winner else None
            groups.setdefault((report.round, frozenset((a.key, b.key))), {})[obs.source] = (report, (a, b), winner)

    # Two players meet once per tournament: a pair filed under two rounds keeps the better backed one
    best: dict[frozenset[str], tuple[float, str]] = {}
    for (round_name, pair), by_source in groups.items():
        support = sum(consensus.weight(s, "matches") for s in by_source)
        if pair not in best or support > best[pair][0]:
            best[pair] = (support, round_name)

    settled = []
    for (round_name, pair_key), by_source in groups.items():
        if best[pair_key][1] != round_name:
            continue
        winner = consensus.resolve("match_winner", [Observation(subject="", field="match_winner", value=w, source=s) for s, (_, _, w) in by_source.items() if w])
        scores = [
            Observation(subject="", field="match_score", value=r.score, source=s)
            for s, (r, _, w) in by_source.items()
            if r.score and w is not None and w == winner.value
        ]
        score = consensus.resolve("match_score", scores)
        # The pair in the order of the most trusted source, winner first once there is one
        _, pair, _ = max(by_source.items(), key=lambda item: consensus.weight(item[0], "matches"))[1]
        if winner.value and pair[1].key == winner.value:
            pair = (pair[1], pair[0])
        times = [(consensus.weight(s, "starts_at"), r.scheduled_at) for s, (r, _, _) in by_source.items() if r.scheduled_at]
        settled.append(
            Match(
                round=round_name,
                players=pair,
                winner=pair[0] if winner.value else None,
                score=score.value,
                scheduled_at=max(times, key=lambda item: item[0])[1] if times else None,
                status=winner.status,
                score_status=score.status,
                sources=sorted(by_source),
            )
        )
    latest = datetime.max.replace(tzinfo=UTC)
    return sorted(settled, key=lambda m: (ROUNDS.index(m.round), m.scheduled_at or latest, m.players[0].name))


def _canonical_draw(draw: Draw | None, index: PlayerIndex) -> Draw | None:
    if draw is None:
        return None
    entries = [Entry(player=_canonical(e.player, index) if e.player else None, seed=e.seed, placeholder=e.placeholder) for e in draw.entries]
    return Draw(size=draw.size, entries=entries)


def _canonical_results(results: Results | None, index: PlayerIndex) -> Results | None:
    if results is None:
        return None
    a, b = results.semifinalists
    return Results(champion=_canonical(results.champion, index), runner_up=_canonical(results.runner_up, index), semifinalists=(_canonical(a, index), _canonical(b, index)))


__all__ = ["Edition", "Scout"]
