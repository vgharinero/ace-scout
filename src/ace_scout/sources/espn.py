"""ESPN's scoreboard API.

ESPN serves the whole tennis season as JSON: every event, every draw with round-by-round
matches, scheduled times in UTC and results. It is the best source for *when* things happen
(voting closes with the first main draw match) and is quick to reflect draws and results.

The API is not documented or officially supported. ace-scout reads it the same way the ESPN
website does, sparingly and with caching, and the source can be disabled with ``--disable espn``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..models import ROUNDS, Draw, Entry, Observation, Player, Results, Tour
from ..registry import TournamentInfo
from .base import BracketMatch, Source, SourceInfo, draw_round_losers, match_observation, parse_score, round_observations, score_text, subject

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard"
SINGLES = {"atp": "Men's Singles", "wta": "Women's Singles"}
# The season request returns 100 events unless asked for more, and the WTA season has more
# (WTA 125 events included): without it the calendar would stop in October
SEASON_LIMIT = 1000
# ESPN uses a few non-IOC country codes
_COUNTRY_FIXES = {"SER": "SRB", "ROM": "ROU", "TPO": "TPE"}
# ESPN names WTA 125 events with their tier ("125 Philippine Women's Open", "Austin 125 2"). They
# are below tour level, and some share a city or a name with a tour-level event
_WTA_125 = re.compile(r"\b125\b")
_SEED_NOTE = re.compile(r"\((\d+|WC|Q|LL|PR|SE|ALT)\)\s+([^()]+?)\s+\(([A-Z]{3})\)")


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def schedule_day(value: str | None) -> date | None:
    """ESPN dates placeholder matches at midnight US Eastern: the day is right, the time is not."""
    moment = parse_time(value)
    return moment.astimezone(ZoneInfo("America/New_York")).date() if moment else None


def first_day(grouping: dict[str, Any]) -> date | None:
    """The first day of the main draw, known before the order of play is."""
    days = [
        schedule_day(c.get("date"))
        for c in grouping.get("competitions", [])
        if c["round"]["displayName"] in ("Round 1", "Group Stage", "Round Robin")
    ]
    return min((d for d in days if d), default=None)


def round_name(display_name: str, rounds_in_draw: int) -> str | None:
    """Map ESPN's round names to canonical ones: "Round 1" of a 32 draw is R32."""
    fixed = {"Quarterfinal": "QF", "Semifinal": "SF", "Final": "F"}
    if display_name in fixed:
        return fixed[display_name]
    match = re.fullmatch(r"Round (\d)", display_name)
    if not match:
        return None  # qualifying rounds, group stages...
    index = len(ROUNDS) - rounds_in_draw + int(match.group(1)) - 1
    return ROUNDS[index] if 0 <= index < len(ROUNDS) else None


def _player(competitor: dict[str, Any]) -> Player | None:
    athlete = competitor.get("athlete") or {}
    competitor_id = str(competitor.get("id", ""))
    if not athlete.get("displayName") or competitor_id.startswith("-") or athlete.get("displayName") == "TBD":
        return None
    flag = (athlete.get("flag") or {}).get("href", "")
    country = re.search(r"/([a-z]{3})\.png", flag)
    return Player(
        key="",
        name=athlete["displayName"],
        short_name=athlete.get("shortName") or athlete["displayName"],
        country=_COUNTRY_FIXES.get(country.group(1).upper(), country.group(1).upper()) if country else None,
        ids={"espn": competitor_id},
    )


def _score(competition: dict[str, Any]) -> str | None:
    """The score from the winner's side, from the games of each set (or the result note)."""
    competitors = competition.get("competitors", [])[:2]
    winner = next((c for c in competitors if c.get("winner")), None)
    loser = next((c for c in competitors if c is not winner), None)
    if winner and loser and winner.get("linescores") and loser.get("linescores"):
        sets = []
        for won, lost in zip(winner["linescores"], loser["linescores"], strict=False):
            breaks = [s["tiebreak"] for s in (won, lost) if s.get("tiebreak") is not None]
            sets.append((int(won.get("value", 0)), int(lost.get("value", 0)), int(min(breaks)) if breaks else None))
        return score_text(sets)
    for note in competition.get("notes", []):
        text = note.get("text", "")
        if " bt " in text:
            return parse_score(text.split(" bt ", 1)[1])
    return None


def parse_singles(grouping: dict[str, Any]) -> tuple[Draw | None, list[BracketMatch], Results | None, datetime | None]:
    """Extract the main draw and its matches, the results (once the final is played) and the
    first match time."""
    competitions = grouping.get("competitions", [])
    main_rounds = sorted(
        {c["round"]["displayName"] for c in competitions if re.fullmatch(r"Round \d", c["round"]["displayName"])}
    )
    rounds_in_draw = len(main_rounds) + sum(
        1 for name in ("Quarterfinal", "Semifinal", "Final") if any(c["round"]["displayName"] == name for c in competitions)
    )
    if rounds_in_draw == 0:
        return None, [], None, None

    group_stage = [c for c in competitions if c["round"]["displayName"] in ("Group Stage", "Round Robin")]

    seeds: dict[str, str] = {}
    by_round: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for competition in competitions:
        canonical = round_name(competition["round"]["displayName"], rounds_in_draw)
        if canonical:
            by_round[canonical].append(competition)
        for note in competition.get("notes", []):
            for seed, name, _country in _SEED_NOTE.findall(note.get("text", "")):
                seeds[name.strip()] = seed

    size = 2**rounds_in_draw
    first_round = ROUNDS[len(ROUNDS) - rounds_in_draw]
    players: dict[str, Player] = {}
    entries: list[Entry] = []
    matches: list[BracketMatch] = []
    first_match: datetime | None = None

    for canonical in ROUNDS[ROUNDS.index(first_round) :]:
        for competition in by_round.get(canonical, []):
            pair: list[str | None] = []
            winner = None
            for competitor in competition.get("competitors", [])[:2]:
                player = _player(competitor)
                if player is None:
                    pair.append(None)
                    if canonical == first_round:
                        entries.append(Entry(player=None, placeholder="tbd"))
                    continue
                players.setdefault(player.ids["espn"], player)
                pair.append(player.ids["espn"])
                if competitor.get("winner"):
                    winner = player.ids["espn"]
                is_new_entry = canonical == first_round or (
                    canonical == ROUNDS[ROUNDS.index(first_round) + 1]
                    and not any(e.player and e.player.ids["espn"] == player.ids["espn"] for e in entries)
                    and not any(player.ids["espn"] in m.players for m in matches)
                )
                if is_new_entry:
                    # Players that appear first in the second round had a bye
                    entries.append(Entry(player=player, seed=seeds.get(player.name)))

            scheduled = parse_time(competition.get("date")) if competition.get("timeValid") else None
            completed = bool(competition.get("status", {}).get("type", {}).get("completed"))
            score = _score(competition) if completed and winner else None
            matches.append(BracketMatch(round=canonical, players=(*pair, None, None)[:2], winner=winner, scheduled_at=scheduled, completed=completed, score=score))
            if canonical == first_round and scheduled and (first_match is None or scheduled < first_match):
                first_match = scheduled

    if group_stage:
        # Round robin events (ATP Finals, Next Gen Finals): the field is everyone in the groups
        field = {}
        for competition in group_stage:
            for competitor in competition.get("competitors", []):
                player = _player(competitor)
                if player:
                    players.setdefault(player.ids["espn"], player)
                    field.setdefault(player.ids["espn"], player)
        entries = [Entry(player=player, seed=seeds.get(player.name)) for player in field.values()]
        times = [parse_time(c.get("date")) for c in group_stage if c.get("timeValid")]
        first_match = min((t for t in times if t), default=None)
        size = max(len(entries), 8)
        entries.extend(Entry(player=None, placeholder="tbd") for _ in range(size - len(entries)))

    byes = size - len(entries)
    entries.extend(Entry(player=None, placeholder="bye") for _ in range(max(byes, 0)))
    draw = Draw(size=size, entries=entries) if any(e.player for e in entries) else None

    results = None
    final = next((m for m in matches if m.round == "F" and m.completed and m.winner), None)
    semis = [m for m in matches if m.round == "SF" and m.completed and m.winner]
    if final and len(semis) == 2:
        runner_up = next(key for key in final.players if key and key != final.winner)
        losers = [next(key for key in m.players if key and key != m.winner) for m in semis]
        results = Results(champion=players[final.winner], runner_up=players[runner_up], semifinalists=(players[losers[0]], players[losers[1]]))

    return draw, matches, results, first_match


class Espn(Source):
    info = SourceInfo(
        name="espn",
        title="ESPN scoreboard API",
        homepage="https://www.espn.com/tennis/",
        license="Undocumented public API. Personal, non-commercial use; check ESPN's terms.",
        notes="Whole season in one request: events, draws, match times (UTC) and results.",
        fields=("starts_at", "ends_at", "draw", "results", "round_losers", "matches"),
    )

    def season(self, season: int, tour: Tour) -> list[Observation]:
        data = self.client.get_json(BASE_URL.format(tour=tour), {"dates": season, "limit": SEASON_LIMIT}, ttl=6 * 3600)
        return self.parse(data, season, tour)

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        # A date inside the event returns it with fresher data than the season-wide request
        season_events = self.client.get_json(BASE_URL.format(tour=tour), {"dates": season, "limit": SEASON_LIMIT}, ttl=6 * 3600)
        mine = [obs for obs in self.parse(season_events, season, tour) if obs.subject.endswith(f"/{tournament.key}")]
        start = next((obs.value for obs in mine if obs.field == "event_start"), None)
        end = next((obs.value for obs in mine if obs.field == "ends_at"), None)
        now = datetime.now(UTC)
        if start and end and start <= now <= end:
            fresh = self.client.get_json(BASE_URL.format(tour=tour), {"dates": now.strftime("%Y%m%d")}, ttl=600)
            return [obs for obs in self.parse(fresh, season, tour) if obs.subject.endswith(f"/{tournament.key}")]
        return mine

    def parse(self, data: dict[str, Any], season: int, tour: Tour) -> list[Observation]:
        observations: list[Observation] = []
        # ESPN changes some event ids between seasons and lists a few events twice, once empty:
        # match by id, then by name and venue, and keep the most complete event per tournament
        events: dict[str, tuple[TournamentInfo, dict[str, Any]]] = {}
        for event in data.get("events", []):
            if _WTA_125.search(event.get("name", "")):
                continue
            venue = (event.get("venue") or {}).get("displayName", "")
            tournament = self.registry.find(tour, espn=event["id"].split("-")[0], name=event.get("name", ""), city=venue.split(",")[0] or None)
            if tournament is None:
                continue
            known = events.get(tournament.key)
            if known is None or len(event.get("groupings", [])) > len(known[1].get("groupings", [])):
                events[tournament.key] = (tournament, event)

        for tournament, event in events.values():
            grouping = next((g for g in event.get("groupings", []) if g["grouping"]["displayName"] == SINGLES[tour]), None)
            subj = subject(tour, season, tournament.key)
            url = f"https://www.espn.com/tennis/scoreboard/tournament/_/eventId/{event['id']}"

            def add(field: str, value: Any, subj: str = subj, url: str = url) -> None:
                observations.append(Observation(subject=subj, field=field, value=value, source=self.name, url=url))

            add("name", event.get("name"))
            add("event_start", parse_time(event.get("date")))
            add("ends_at", parse_time(event.get("endDate")))
            if grouping:
                draw, matches, results, first_match = parse_singles(grouping)
                add("draw", draw)
                add("results", results)
                observations.extend(round_observations(subj, self.name, url, draw_round_losers(draw, matches, self.name)))
                if draw:
                    observations.extend(match_observation(subj, self.name, url, matches, {p.ids[self.name]: p for p in draw.players}))
                add("starts_at", first_match)
                add("first_day", first_day(grouping))
        return [obs for obs in observations if obs.value is not None]
