"""Consensus: turning observations from several sources into one value per field.

Each source has a weight *per field*, because sources are good at different things: the
official Grand Slam feeds are the authority on their own draws, Wikipedia on categories and
surfaces, ESPN on match times. For each field:

1. observations are grouped by equivalent values (so "J. Sinner" and "Jannik Sinner" agree),
2. each group scores the sum of the weights of the sources behind it,
3. the group with the highest score wins.

The result is a :class:`~ace_scout.models.Fact` with a status:

* ``confirmed``: two or more independent sources agree, or an authoritative source (weight >= 1)
  reports it and nobody contradicts it,
* ``disputed``: other sources report a different value with a significant combined weight,
* ``provisional``: a single, non-authoritative source,
* ``unknown``: nobody reported it.

Draws are compared as sets of players: two draws agree when their overlap is large enough.
Lists of players, such as the losers of a round, agree only when they hold the same players.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from .identity import same_name
from .models import Draw, Fact, Observation, Player, Results, StatLeader

AUTHORITY = 1.0
DISPUTE_RATIO = 0.5
DRAW_AGREEMENT = 0.9

# How much each source is trusted for each field. A missing entry means the source is not
# consulted for that field. "registry" is the curated tournament list shipped with ace-scout.
WEIGHTS: dict[str, dict[str, float]] = {
    "registry": {"name": 0.6, "category": 0.6, "surface": 0.6, "indoor": 0.6, "city": 1.0, "country": 1.0, "timezone": 1.0},
    "wikipedia": {"name": 0.8, "category": 1.0, "surface": 1.0, "indoor": 1.0, "draw": 0.7, "results": 0.8, "round_losers": 0.7, "matches": 0.7, "week": 1.0, "qualifying_size": 1.0},
    "espn": {"name": 0.5, "first_day": 1.0, "starts_at": 1.0, "ends_at": 0.8, "draw": 0.9, "results": 0.9, "round_losers": 0.9, "matches": 0.9, "event_start": 1.0},
    "usopen": {"draw": 1.0, "results": 1.0, "round_losers": 1.0, "matches": 1.0, "starts_at": 1.0},
    "wimbledon": {"draw": 1.0, "results": 1.0, "round_losers": 1.0, "matches": 1.0, "starts_at": 1.0},
    # The sources of tournament statistics, one per tour: the authority for them, under the checks
    # of their source modules and of Scout (finished tournament, every match, results that agree)
    "tennisabstract": {"results": 0.8, "round_losers": 0.8, "matches": 0.8, "most_aces": 1.0, "most_double_faults": 1.0},
    # The WTA's own results and match statistics, for WTA tournaments
    "wtatennis": {"results": 1.0, "most_aces": 1.0, "most_double_faults": 1.0},
}


def weight(source: str, field: str) -> float:
    # The losers of each round ("losers_R32", "losers_QF"...) share one weight per source
    if field.startswith("losers_"):
        field = "round_losers"
    # The winner and the score of each match share the weight of the source's matches
    if field in ("match_winner", "match_score"):
        field = "matches"
    return WEIGHTS.get(source, {}).get(field, 0.0)


def _normalize(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, str):
        return value.strip().casefold()
    return value


def equivalent(a: Any, b: Any) -> bool:
    """Whether two reported values say the same thing."""
    if isinstance(a, Results) and isinstance(b, Results):
        return (
            same_name(a.champion.name, b.champion.name)
            and same_name(a.runner_up.name, b.runner_up.name)
            and all(any(same_name(x.name, y.name) for y in b.semifinalists) for x in a.semifinalists)
        )
    if isinstance(a, StatLeader) and isinstance(b, StatLeader):
        return a.value == b.value and same_name(a.player.name, b.player.name)
    if _players(a) and _players(b):
        return _same_players(a, b)
    return _normalize(a) == _normalize(b)


def _players(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(p, Player) for p in value)


def _same_players(a: list[Player], b: list[Player]) -> bool:
    """The same players, each matched once: lists of losers agree only if whole."""
    if len(a) != len(b):
        return False
    left = list(b)
    for player in a:
        match = next((other for other in left if same_name(player.name, other.name)), None)
        if match is None:
            return False
        left.remove(match)
    return True


def _draw_similarity(a: Draw, b: Draw) -> float:
    left, right = a.players, b.players
    if not left or not right:
        return 0.0
    matched = sum(1 for x in left if any(same_name(x.name, y.name) for y in right))
    # Overlap of the smaller draw: a draw still waiting for qualifiers agrees with the full one
    return matched / min(len(left), len(right))


def resolve(field: str, observations: Iterable[Observation]) -> Fact:
    """Settle one field from every observation reported for it."""
    observations = [obs for obs in observations if obs.field == field and obs.value is not None and weight(obs.source, field) > 0]
    if not observations:
        return Fact(value=None, status="unknown")

    if field == "draw":
        return _resolve_draw(observations)

    groups: list[tuple[Any, list[Observation]]] = []
    for obs in observations:
        for representative, members in groups:
            if equivalent(representative, obs.value):
                members.append(obs)
                break
        else:
            groups.append((obs.value, [obs]))

    return _decide(field, groups, pick=lambda members: _best_value(field, members))


def _best_value(field: str, members: list[Observation]) -> Any:
    # Within a group of equivalent values, keep the one from the most trusted source
    return max(members, key=lambda obs: weight(obs.source, field)).value


def _decide(field: str, groups: list[tuple[Any, list[Observation]]], pick: Callable[[list[Observation]], Any]) -> Fact:
    scored = sorted(
        ((sum(weight(obs.source, field) for obs in members), members) for _, members in groups),
        key=lambda item: item[0],
        reverse=True,
    )
    best_score, best = scored[0]
    dissent = {obs.source: obs.value for _, members in scored[1:] for obs in members}
    dissent_score = sum(score for score, _ in scored[1:])
    sources = sorted({obs.source for obs in best})

    if dissent and dissent_score >= best_score * DISPUTE_RATIO:
        status = "disputed"
    elif len(sources) >= 2 or (best_score >= AUTHORITY and not dissent):
        status = "confirmed"
    else:
        status = "provisional"

    return Fact(value=pick(best), status=status, sources=sources, dissent=dissent, support=round(best_score, 2))


def _resolve_draw(observations: list[Observation]) -> Fact:
    # Draws can be partial (qualifiers still playing), so they are clustered by overlap,
    # and the most complete draw of the winning cluster is the value.
    groups: list[tuple[Draw, list[Observation]]] = []
    for obs in sorted(observations, key=lambda o: weight(o.source, "draw"), reverse=True):
        for representative, members in groups:
            if _draw_similarity(representative, obs.value) >= DRAW_AGREEMENT:
                members.append(obs)
                break
        else:
            groups.append((obs.value, [obs]))

    def most_complete(members: list[Observation]) -> Draw:
        return max(members, key=lambda obs: (len(obs.value.players), weight(obs.source, "draw"))).value

    return _decide("draw", [(None, members) for _, members in groups], pick=most_complete)
