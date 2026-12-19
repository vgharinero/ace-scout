"""Tennis Abstract: the results table of each tournament, with every main draw match played.

Tennis Abstract (Jeff Sackmann) publishes one page per tournament and season, addressed by the
ATP tournament id: ``tourney.cgi?t=2026-0339/...`` for Brisbane 2026 (Grand Slams keep their
three digit id: ``2026-580/...``). Its robots.txt allows these pages. The results table lists
finished matches only, so a round counts once all of its matches are in it.
"""

from __future__ import annotations

import html
import re
from ..http import SourceNotFound
from ..identity import short_name
from ..models import ROUNDS, Match, Observation, Player, Results, Tour
from ..registry import TournamentInfo
from .base import Source, SourceInfo, match_observation, parse_score, round_losers, round_observations, subject

URL = "https://www.tennisabstract.com/cgi-bin/tourney.cgi"

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_PLAYER = re.compile(r'^\s*(?:\(([^)]*)\))?\s*<a href="[^"]*player\.cgi\?p=(\d+)/[^"]*">([^<]+)</a>\s*<span class="ta-ioc">\[([A-Z]{3})\]</span>')


def page_id(season: int, tournament: TournamentInfo) -> str | None:
    """The ``t`` parameter of a tournament's page, or None without an ATP id."""
    atp = tournament.ids.get("atp")
    if not atp or not atp.isdigit():
        return None
    number = atp if tournament.category == "GS" else atp.zfill(4)
    return f"{season}-{number}/{season}-{tournament.key}"


def _table(page: str, table_id: str) -> str:
    start = page.find(f'id="{table_id}"')
    if start < 0:
        return ""
    return page[start : page.find("</table>", start)]


def _player(cell: str) -> Player | None:
    found = _PLAYER.search(cell)
    if not found:
        return None
    _seed, number, name, country = found.groups()
    name = html.unescape(name).strip()
    return Player(key="", name=name, short_name=short_name(name), country=country, ids={"tennisabstract": number})


def parse_tourney(page: str) -> tuple[int | None, list[Match], dict[str, Player]]:
    """The draw size, the finished main draw matches and their players."""
    matches: list[Match] = []
    players: dict[str, Player] = {}
    for row in _ROW.findall(_table(page, "singles-results")):
        cells = _CELL.findall(row)
        if len(cells) < 6:
            continue
        name = html.unescape(re.sub(r"<[^>]+>", "", cells[0])).strip()
        winner, loser = _player(cells[2]), _player(cells[5])
        if name not in ROUNDS or winner is None or loser is None:
            continue  # round robin matches, or a row without both players
        for player in (winner, loser):
            players.setdefault(player.ids["tennisabstract"], player)
        a, b = winner.ids["tennisabstract"], loser.ids["tennisabstract"]
        score = parse_score(html.unescape(re.sub(r"<[^>]+>", "", cells[6]))) if len(cells) > 6 else None
        matches.append(Match(round=name, players=(a, b), winner=a, completed=True, score=score))
    if not matches:
        return None, [], players
    first = min(ROUNDS.index(m.round) for m in matches)
    return 2 ** (len(ROUNDS) - first), matches, players


def results_from(matches: list[Match], players: dict[str, Player]) -> Results | None:
    final = [m for m in matches if m.round == "F"]
    semis = [m for m in matches if m.round == "SF"]
    if len(final) != 1 or len(semis) != 2:
        return None
    loser = lambda m: players[m.players[1]]  # noqa: E731 - the winner comes first in each row
    return Results(players[final[0].winner], loser(final[0]), (loser(semis[0]), loser(semis[1])))


class TennisAbstract(Source):
    info = SourceInfo(
        name="tennisabstract",
        title="Tennis Abstract (tournament results)",
        homepage="https://www.tennisabstract.com/",
        license="Facts only. Its data comes from Jeff Sackmann's projects, published under CC BY-NC-SA 4.0: credit Tennis Abstract, non-commercial use.",
        notes="Every main draw match played in a tournament, with the winner, for ATP tour-level events.",
        fields=("results", "round_losers", "matches"),
    )

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        if tour != "atp":
            return []
        t = page_id(season, tournament)
        if t is None:
            return []
        try:
            page = self.client.get_text(URL, {"t": t}, ttl=1800)
        except SourceNotFound:
            return []  # not played yet, or not covered
        return self.parse(page, subject(tour, season, tournament.key), f"{URL}?t={t}")

    def parse(self, page: str, subj: str, url: str | None = None) -> list[Observation]:
        size, matches, players = parse_tourney(page)
        if size is None:
            return []
        observations: list[Observation] = []
        results = results_from(matches, players)
        if results:
            observations.append(Observation(subject=subj, field="results", value=results, source=self.name, url=url))
        return (
            observations
            + round_observations(subj, self.name, url, round_losers(size, matches, players, lists_all=False))
            + match_observation(subj, self.name, url, matches, players)
        )
