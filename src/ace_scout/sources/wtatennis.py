"""The WTA's scores API: the results and the match statistics of each WTA tournament.

wtatennis.com loads its scores from ``api.wtatennis.com``, addressed by the WTA tournament id:
``tournaments/800/2026/matches`` lists every match of Brisbane 2026, and
``tournaments/800/2026/matches/LS001/stats`` gives one match's statistics, set by set (set 0
is the whole match). The API is not documented; wtatennis.com's robots.txt allows everything
and the API host publishes none.

The statistics are read only once the final is over: one request per main draw singles match,
cached for good, so a Grand Slam costs 127 requests the first time. The leaders of each
statistic are reported only when every match that was played has its statistics, and only
when one player leads alone. Walkovers are not played and count for nothing.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ..http import SourceNotFound
from ..identity import short_name
from ..models import Observation, Player, Results, StatLeader, Tour
from ..registry import TournamentInfo
from .base import Source, SourceInfo, subject

URL = "https://api.wtatennis.com/tennis/tournaments/{id}/{season}/matches"
STATS_TTL = 30 * 86400
# The winner of a finished match: player A or B, by result, retirement or walkover
WINNER = {"2": "A", "3": "B", "4": "A", "5": "B", "6": "A", "7": "B"}
WALKOVER = {"6", "7"}
STATS = {"most_aces": "aces", "most_double_faults": "dblflt"}


def _player(match: dict[str, Any], side: str) -> Player | None:
    number = match.get(f"PlayerID{side}")
    name = " ".join(part for part in (match.get(f"PlayerNameFirst{side}"), match.get(f"PlayerNameLast{side}")) if part).strip()
    if not number or not name:
        return None
    return Player(key="", name=name, short_name=short_name(name), country=match.get(f"PlayerCountry{side}") or None, ids={"wta": str(number)})


def main_singles(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in data.get("matches", []) if m.get("DrawLevelType") == "M" and m.get("DrawMatchType") == "S"]


def _winner_loser(match: dict[str, Any]) -> tuple[Player, Player] | None:
    side = WINNER.get(str(match.get("Winner")))
    if match.get("MatchState") != "F" or side is None:
        return None
    winner, loser = _player(match, side), _player(match, "B" if side == "A" else "A")
    return (winner, loser) if winner and loser else None


def parse_results(matches: list[dict[str, Any]]) -> Results | None:
    final = [m for m in matches if m.get("RoundID") == "F"]
    semis = [_winner_loser(m) for m in matches if m.get("RoundID") == "S"]
    decided = _winner_loser(final[0]) if len(final) == 1 else None
    if decided is None or len(semis) != 2 or None in semis:
        return None
    return Results(champion=decided[0], runner_up=decided[1], semifinalists=(semis[0][1], semis[1][1]))


def finished(matches: list[dict[str, Any]]) -> bool:
    """The final is over and every main draw singles match is decided."""
    return parse_results(matches) is not None and all(_winner_loser(m) for m in matches)


def stat_leaders(matches: list[dict[str, Any]], stats: dict[str, list[dict[str, Any]]]) -> dict[str, StatLeader]:
    """The leaders of each statistic, from each match's statistics (``stats`` by match id).

    Every played match must have its whole-match row (set 0). A tie has no leader.
    """
    totals: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    players: dict[str, Player] = {}
    for match in matches:
        if str(match.get("Winner")) in WALKOVER:
            continue
        whole = next((row for row in stats.get(match.get("MatchID", ""), []) if row.get("setnum") == 0), None)
        if whole is None:
            return {}
        for side in ("A", "B"):
            player = _player(match, side)
            if player is None:
                return {}
            players.setdefault(player.ids["wta"], player)
            for field, column in STATS.items():
                value = whole.get(column + side.lower())
                if not isinstance(value, int):
                    return {}
                totals[player.ids["wta"]][field] += value
    leaders = {}
    for field in STATS:
        ranked = sorted(totals.items(), key=lambda item: -item[1][field])
        if not ranked or (len(ranked) > 1 and ranked[0][1][field] == ranked[1][1][field]):
            continue
        leaders[field] = StatLeader(player=players[ranked[0][0]], value=ranked[0][1][field])
    return leaders


class WtaTennis(Source):
    info = SourceInfo(
        name="wtatennis",
        title="WTA (scores and match statistics)",
        homepage="https://www.wtatennis.com/",
        license="Public JSON used by wtatennis.com. Facts only (players, results, statistics).",
        notes="The WTA's own results for its tournaments, Grand Slams included, with WTA player ids, and each match's aces and double faults.",
        fields=("results", "most_aces", "most_double_faults"),
    )

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        number = tournament.ids.get("wta")
        if tour != "wta" or not number or not number.isdigit():
            return []
        url = URL.format(id=number, season=season)
        try:
            data = self.client.get_json(url, ttl=1800)
        except SourceNotFound:
            return []
        matches = main_singles(data)
        stats: dict[str, list[dict[str, Any]]] = {}
        if finished(matches):
            for match in matches:
                if str(match.get("Winner")) in WALKOVER:
                    continue
                try:
                    stats[match["MatchID"]] = self.client.get_json(f"{url}/{match['MatchID']}/stats", ttl=STATS_TTL)
                except SourceNotFound:
                    break  # incomplete: no leaders
        return self.parse(matches, stats, subject(tour, season, tournament.key), url)

    def parse(self, matches: list[dict[str, Any]], stats: dict[str, list[dict[str, Any]]], subj: str, url: str | None = None) -> list[Observation]:
        observations = []
        results = parse_results(matches)
        if results:
            observations.append(Observation(subject=subj, field="results", value=results, source=self.name, url=url))
        if finished(matches):
            for field, leader in stat_leaders(matches, stats).items():
                observations.append(Observation(subject=subj, field=field, value=leader, source=self.name, url=url))
        return observations
