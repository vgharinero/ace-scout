"""Tennis Abstract: the results and the statistics of each tournament's main draw.

Tennis Abstract (Jeff Sackmann) publishes one page per tournament and season, addressed by the
ATP tournament id: ``tourney.cgi?t=2026-0339/...`` for Brisbane 2026 (Grand Slams keep their
three digit id: ``2026-580/...``). Its robots.txt allows these pages. The results table lists
finished matches only, so a round counts once all of its matches are in it.

The statistics table adds up each player's main draw matches: aces and double faults among
them. Its leaders are reported only for a finished tournament whose every played match is in
the table, and only when one player leads alone.
"""

from __future__ import annotations

import html
import re

from ..http import SourceNotFound
from ..identity import short_name
from ..models import ROUNDS, Observation, Player, Results, StatLeader, Tour
from ..registry import TournamentInfo
from .base import BracketMatch, Source, SourceInfo, match_observation, parse_score, round_losers, round_observations, subject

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


def parse_tourney(page: str) -> tuple[int | None, list[BracketMatch], dict[str, Player]]:
    """The draw size, the finished main draw matches and their players."""
    matches: list[BracketMatch] = []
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
        matches.append(BracketMatch(round=name, players=(a, b), winner=a, completed=True, score=score))
    if not matches:
        return None, [], players
    first = min(ROUNDS.index(m.round) for m in matches)
    return 2 ** (len(ROUNDS) - first), matches, players


_LINK = re.compile(r'player\.cgi\?p=(\d+)/[^"]*">([^<]+)</a>')
_TOTALS = "All main-draw players"
STATS = {"most_aces": "A", "most_double_faults": "DF"}


def parse_stats(page: str) -> tuple[dict[str, tuple[Player, dict[str, int]]], int | None]:
    """Each player's main draw totals by column ("M", "A", "DF"...), and the number of matches
    the table covers (its "All main-draw players" row)."""
    table = _table(page, "stat-summaries")
    headers = [html.unescape(re.sub(r"<[^>]+>", "", h)).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)]
    if not {"Player", "Cty", "M", *STATS.values()} <= set(headers):
        return {}, None
    column = {name: headers.index(name) for name in ("Player", "Cty", "M", *STATS.values())}
    players: dict[str, tuple[Player, dict[str, int]]] = {}
    covered = None
    for row in _ROW.findall(table):
        cells = _CELL.findall(row)
        if len(cells) < len(headers):
            continue
        text = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells]
        if text[column["Player"]] == _TOTALS:
            covered = int(text[column["M"]]) if text[column["M"]].isdigit() else None
            continue
        link = _LINK.search(cells[column["Player"]])
        values = {name: text[column[name]] for name in ("M", *STATS.values())}
        if not link or not all(v.isdigit() for v in values.values()):
            continue
        name = html.unescape(link.group(2)).strip()
        player = Player(key="", name=name, short_name=short_name(name), country=text[column["Cty"]] or None, ids={"tennisabstract": link.group(1)})
        players[link.group(1)] = (player, {k: int(v) for k, v in values.items()})
    return players, covered


def stat_leaders(page: str, matches: list[BracketMatch]) -> dict[str, StatLeader]:
    """The leaders of each statistic, once the tournament is over and its statistics are whole.

    Whole means the table covers every row of the results table (round robin matches and
    walkovers included, as the table counts them) and its players add up to two per match.
    A tie has no leader.
    """
    players, covered = parse_stats(page)
    played = sum(1 for row in _ROW.findall(_table(page, "singles-results")) if len(cells := _CELL.findall(row)) >= 6 and _player(cells[2]) and _player(cells[5]))
    if not players or not any(m.round == "F" for m in matches) or covered != played or sum(v["M"] for _, v in players.values()) != 2 * played:
        return {}
    leaders = {}
    for field, column in STATS.items():
        ranked = sorted(players.values(), key=lambda item: -item[1][column])
        if len(ranked) > 1 and ranked[0][1][column] == ranked[1][1][column]:
            continue
        leaders[field] = StatLeader(player=ranked[0][0], value=ranked[0][1][column])
    return leaders


def results_from(matches: list[BracketMatch], players: dict[str, Player]) -> Results | None:
    final = [m for m in matches if m.round == "F"]
    semis = [m for m in matches if m.round == "SF"]
    if len(final) != 1 or len(semis) != 2:
        return None
    loser = lambda m: players[m.players[1]]  # noqa: E731 - the winner comes first in each row
    return Results(champion=players[final[0].winner], runner_up=loser(final[0]), semifinalists=(loser(semis[0]), loser(semis[1])))


class TennisAbstract(Source):
    info = SourceInfo(
        name="tennisabstract",
        title="Tennis Abstract (tournament results)",
        homepage="https://www.tennisabstract.com/",
        license="Facts only. Its data comes from Jeff Sackmann's projects, published under CC BY-NC-SA 4.0: credit Tennis Abstract, non-commercial use.",
        notes="Every main draw match played in a tournament, with the winner and the score, and each player's totals (aces, double faults) for ATP tour-level events.",
        fields=("results", "round_losers", "matches", "most_aces", "most_double_faults"),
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
        for field, leader in stat_leaders(page, matches).items():
            observations.append(Observation(subject=subj, field=field, value=leader, source=self.name, url=url))
        return (
            observations
            + round_observations(subj, self.name, url, round_losers(size, matches, players, lists_all=False))
            + match_observation(subj, self.name, url, matches, players)
        )
