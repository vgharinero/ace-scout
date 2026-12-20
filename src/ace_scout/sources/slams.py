"""Official draw feeds of the Grand Slams that publish them as public JSON.

The US Open and Wimbledon sites load their draws from static JSON files. They are the
authority on their own events, and every player comes with an official ATP or WTA id, which
anchors player identity for everyone else. When a feed is unavailable or refused, the source
simply reports nothing.

The feeds do not always answer automated clients (in December 2026 Wimbledon redirected
ace-scout to its robots.txt and the US Open left the connection hanging). The source fails
fast, remembers a failure for a few hours, and reports it; the other sources carry on.
Disable it with ``--disable slams``.
"""

from __future__ import annotations

from typing import Any

from ..http import SourceNotFound
from ..models import ROUNDS, Draw, Entry, Observation, Player, Results, Tour
from ..registry import TournamentInfo
from .base import BracketMatch, Source, SourceInfo, draw_round_losers, match_observation, round_observations, score_text, subject

FEEDS = {
    "usopen": "https://www.usopen.org/en_US/scores/feeds/{season}/draws/{event}.json",
    "wimbledon": "https://www.wimbledon.com/en_GB/scores/feeds/{season}/draws/{event}.json",
}
EVENTS = {"atp": "MS", "wta": "LS"}
FAILURE_TTL = 6 * 3600
_FIXED_ROUNDS = {"Q": "QF", "S": "SF", "F": "F"}
_ENTRY = {"WC": "WC", "Q": "Q", "LL": "LL", "PR": "PR", "SE": "SE", "ALT": "ALT"}


def _player(team: dict[str, Any], tour: Tour) -> Player | None:
    name = " ".join(part for part in (team.get("firstNameA"), team.get("lastNameA")) if part)
    if not name or not team.get("idA"):
        return None
    official = str(team["idA"])
    ids = {"feed": official}
    if official.lower().startswith(tour):
        ids[tour] = official[len(tour) :].upper()  # "atps0ag" -> ATP id "S0AG"
    return Player(key="", name=name, short_name=team.get("displayNameA") or name, country=team.get("nationA"), ids=ids)


def _round(code: str, total_rounds: int) -> str | None:
    if code in _FIXED_ROUNDS:
        return _FIXED_ROUNDS[code]
    if code.isdigit():
        number = int(code)
        if total_rounds - number == 0:
            return "F"
        if total_rounds - number == 1:
            return "SF"
        if total_rounds - number == 2:
            return "QF"
        index = len(ROUNDS) - total_rounds + number - 1
        return ROUNDS[index] if 0 <= index < len(ROUNDS) else None
    return None


def _score(match: dict[str, Any]) -> str | None:
    """The score from the winner's side: ``scores.sets`` holds both teams' games of each set."""
    first_won = bool((match.get("team1") or {}).get("won"))
    sets = []
    for games in (match.get("scores") or {}).get("sets") or []:
        if len(games) < 2 or not str(games[0].get("score", "")).isdigit() or not str(games[1].get("score", "")).isdigit():
            continue
        won, lost = (games[0], games[1]) if first_won else (games[1], games[0])
        breaks = [int(g["tiebreak"]) for g in (won, lost) if str(g.get("tiebreak") or "").isdigit()]
        sets.append((int(won["score"]), int(lost["score"]), min(breaks) if breaks else None))
    return score_text(sets)


def parse_feed(data: dict[str, Any], tour: Tour) -> tuple[Draw | None, list[BracketMatch], Results | None]:
    total_rounds = int(data.get("totalRounds") or 7)
    size = int(data.get("drawSize") or 2**total_rounds)
    first_round = ROUNDS[len(ROUNDS) - total_rounds]
    players: dict[str, Player] = {}
    entries: list[Entry] = []
    matches: list[BracketMatch] = []

    for match in data.get("matches", []):
        canonical = _round(str(match.get("roundCode", "")), total_rounds)
        if canonical is None:
            continue
        pair: list[str | None] = []
        winner = None
        for side in ("team1", "team2"):
            team = match.get(side) or {}
            player = _player(team, tour)
            if canonical == first_round:
                if player is None:
                    entries.append(Entry(player=None, placeholder="qualifier" if team.get("entryStatus") == "Q" else "tbd"))
                else:
                    seed = str(team["seed"]) if team.get("seed") else _ENTRY.get(team.get("entryStatus") or "")
                    entries.append(Entry(player=player, seed=seed))
            if player is None:
                pair.append(None)
                continue
            players.setdefault(player.ids["feed"], player)
            pair.append(player.ids["feed"])
            if team.get("won"):
                winner = player.ids["feed"]
        # Retirements and walkovers have their own status codes: a named winner means it is over
        completed = winner is not None or match.get("statusCode") == "D" or match.get("status") == "Completed"
        score = _score(match) if winner else None
        matches.append(BracketMatch(round=canonical, players=(*pair, None, None)[:2], winner=winner, completed=completed, score=score))

    draw = Draw(size=size, entries=entries) if any(e.player for e in entries) else None

    results = None
    final = next((m for m in matches if m.round == "F" and m.completed and m.winner), None)
    semis = [m for m in matches if m.round == "SF" and m.completed and m.winner]
    if final and len(semis) == 2:
        runner_up = next(k for k in final.players if k and k != final.winner)
        losers = [next(k for k in m.players if k and k != m.winner) for m in semis]
        results = Results(champion=players[final.winner], runner_up=players[runner_up], semifinalists=(players[losers[0]], players[losers[1]]))
    return draw, matches, results


class GrandSlamFeeds(Source):
    info = SourceInfo(
        name="slams",
        title="Grand Slam draw feeds (US Open, Wimbledon)",
        homepage="https://www.usopen.org/",
        license="Public JSON used by the official sites. Facts only; check each event's terms.",
        notes="Authoritative draws and results for their own event, with official player ids.",
        fields=("draw", "results", "round_losers", "matches"),
    )

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        feed = tournament.ids.get("feed")
        if feed not in FEEDS:
            return []
        url = FEEDS[feed].format(season=season, event=EVENTS[tour])
        try:
            data = self.client.get_json(url, ttl=900, timeout=10, retries=0, failure_ttl=FAILURE_TTL)
        except SourceNotFound:
            return []  # not published yet
        # Any other failure propagates: the edition reports the source as unavailable
        draw, matches, results = parse_feed(data, tour)
        subj = subject(tour, season, tournament.key)
        return [
            Observation(subject=subj, field=field, value=value, source=feed, url=url)
            for field, value in (("draw", draw), ("results", results))
            if value is not None
        ] + round_observations(subj, feed, url, draw_round_losers(draw, matches, "feed")) + (
            match_observation(subj, feed, url, matches, {p.ids["feed"]: p for p in draw.players}) if draw else []
        )
