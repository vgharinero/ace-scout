"""What every source looks like.

Sources are part of ace-scout, not plug-ins: this module is internal, and can change in any
release. See docs/architecture.md, "Adding a source".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, ClassVar

from ..models import ROUNDS, MatchReport, Observation, Round

if TYPE_CHECKING:
    from ..http import HttpClient
    from ..models import Draw, Player, Tour
    from ..registry import Registry, TournamentInfo


@dataclass(frozen=True)
class SourceInfo:
    name: str
    title: str
    homepage: str
    license: str
    notes: str
    fields: tuple[str, ...]


@dataclass(kw_only=True)
class BracketMatch:
    """A main draw match as a source lists it, with the source's own player ids."""

    round: Round
    players: tuple[str | None, str | None]  # the source's ids, None for an open slot or a bye
    winner: str | None = None
    scheduled_at: datetime | None = None
    completed: bool = False
    score: str | None = None  # games of each set from the winner's side: "6-2 7-6(1)"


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


def round_losers(size: int, matches: list[BracketMatch], players: dict[str, Player], lists_all: bool = True) -> dict[str, list[Player]]:
    """The losers of every round whose matches are all over, keyed by round ("R32", "QF"...).

    ``players`` maps the ids that ``matches`` use to players. A round counts only when complete:
    a later round needs every one of its matches decided. The first round can have byes, so its
    number of matches is not fixed: when ``lists_all`` (the source lists unplayed matches too) it
    is complete once every listed match is decided; otherwise (the source lists finished matches
    only) once it has every match of a draw without byes, or the second round is over and the
    players who skipped the first round add up to a number of byes that ATP draws use.
    A partial list is never reported, because it would read as "these are all of them".
    """
    if size < 2 or size & (size - 1) or size.bit_length() - 1 > len(ROUNDS):
        return {}
    rounds = ROUNDS[len(ROUNDS) - (size.bit_length() - 1) :]
    decided: dict[str, list[Player]] = {}
    open_rounds: set[str] = set()
    for name in rounds:
        losers: list[Player] = []
        for match in (m for m in matches if m.round == name):
            a, b = match.players
            if a is None or b is None:
                if (a or b) and match.completed and match.winner == (a or b):
                    continue  # a bye
                open_rounds.add(name)
                continue
            if not match.completed or match.winner not in (a, b) or (b if match.winner == a else a) not in players:
                open_rounds.add(name)
                continue
            losers.append(players[b if match.winner == a else a])
        if losers:
            decided[name] = losers

    complete: dict[str, list[Player]] = {}
    for index, name in enumerate(rounds):
        losers = decided.get(name, [])
        if not losers or name in open_rounds:
            continue
        expected = size >> (index + 1)
        if index > 0 and len(losers) != expected:
            continue
        if index == 0 and not lists_all and len(losers) != expected and _byes(rounds, matches, decided, open_rounds, expected) != expected - len(losers):
            continue
        complete[name] = losers
    return complete


# Byes in ATP draws: 28 players in 32 slots, 48 or 56 in 64, 96 in 128
_BYES = (4, 8, 16, 32)


def _byes(rounds: tuple[str, ...], matches: list[BracketMatch], decided: dict[str, list[Player]], open_rounds: set[str], first_matches: int) -> int | None:
    """Byes of a draw whose source lists finished matches only, once the second round is over.

    The players of the second round who did not win a first round match had a bye. The count
    must be one that ATP draws use, so a missing first round match is not taken for a bye.
    """
    if len(rounds) < 2 or rounds[1] in open_rounds or len(decided.get(rounds[1], [])) != first_matches // 2:
        return None
    second = {key for m in matches if m.round == rounds[1] for key in m.players if key}
    winners = {m.winner for m in matches if m.round == rounds[0] and m.completed}
    byes = len(second - winners)
    return byes if byes in _BYES else None


def first_round(size: int) -> str | None:
    """The first main draw round of a draw of ``size`` slots."""
    if size < 2 or size & (size - 1) or size.bit_length() - 1 > len(ROUNDS):
        return None
    return ROUNDS[len(ROUNDS) - (size.bit_length() - 1)]


def draw_round_losers(draw: Draw | None, matches: list[BracketMatch], id_key: str) -> dict[str, list[Player]]:
    """``round_losers`` for the matches of a draw that refer to players by ``ids[id_key]``."""
    if draw is None or not matches:
        return {}
    players = {p.ids[id_key]: p for p in draw.players if id_key in p.ids}
    return round_losers(draw.size, matches, players)


def round_observations(subj: str, source: str, url: str | None, losers: dict[str, list[Player]]) -> list[Observation]:
    return [Observation(subject=subj, field=f"losers_{name}", value=players, source=source, url=url) for name, players in losers.items()]


_SET = re.compile(r"(\d+)-(\d+)(?:\s*\((\d+)(?:-(\d+))?\))?")


def score_text(sets: list[tuple[int, int, int | None]]) -> str | None:
    """A score from the winner's side, each set as (winner's games, loser's games, loser's
    tie-break points or None): ``[(6, 2, None), (7, 6, 1)]`` -> ``"6-2 7-6(1)"``."""
    # The tie-break shows only for sets decided by one game (7-6), as the scoreboards write it
    parts = [f"{a}-{b}" + (f"({tb})" if tb is not None and abs(a - b) == 1 else "") for a, b, tb in sets]
    return " ".join(parts) or None


def parse_score(text: str | None) -> str | None:
    """Normalize a score written from the winner's side ("6-2 7-6 (7-1)", "6-3 2-1 RET") to the
    form ``score_text`` gives. Retirements and walkovers keep the games played only."""
    if not text:
        return None
    sets = []
    for a, b, first, second in _SET.findall(text):
        tb = None
        if first:
            tb = min(int(first), int(second)) if second else int(first)
        sets.append((int(a), int(b), tb))
    return score_text(sets)


def match_reports(matches: list[BracketMatch], players: dict[str, Player]) -> list[MatchReport]:
    """A source's matches with players instead of its ids, for those whose two players are known."""
    reports = []
    for match in matches:
        a, b = match.players
        if a not in players or b not in players:
            continue
        reports.append(
            MatchReport(
                round=match.round,
                players=(players[a], players[b]),
                winner=players.get(match.winner) if match.completed and match.winner else None,
                score=match.score if match.completed else None,
                scheduled_at=match.scheduled_at,
                completed=match.completed,
            )
        )
    return reports


def match_observation(subj: str, source: str, url: str | None, matches: list[BracketMatch], players: dict[str, Player]) -> list[Observation]:
    reports = match_reports(matches, players)
    return [Observation(subject=subj, field="matches", value=reports, source=source, url=url)] if reports else []
