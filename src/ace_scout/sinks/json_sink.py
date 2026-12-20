"""Plain data output: JSON documents and CSV tables."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

from ..models import ROUNDS, Player, SettledMatch, to_jsonable
from ..scout import Edition

FACT_FIELDS = ("name", "category", "surface", "indoor", "starts_at", "ends_at", "draw", "results", "first_round_losers", "most_aces", "most_double_faults", *(f"losers_{r}" for r in ROUNDS))


def player_dict(player: Player | None) -> dict[str, Any] | None:
    if player is None:
        return None
    return {"key": player.key, "name": player.name, "short_name": player.short_name, "country": player.country, "ids": player.ids}


def match_dict(match: SettledMatch) -> dict[str, Any]:
    return {
        "round": match.round,
        "players": [player_dict(p) for p in match.players],
        "winner": match.winner.key if match.winner else None,
        "score": match.score,
        "scheduled_at": to_jsonable(match.scheduled_at),
        "status": match.status,
        "score_status": match.score_status,
        "sources": match.sources,
    }


def edition_dict(edition: Edition, now: datetime | None = None, with_draw: bool = True) -> dict[str, Any]:
    t = edition.tournament
    phase = edition.phase(now)
    document: dict[str, Any] = {
        "key": t.key,
        "season": edition.season,
        "tour": edition.tour,
        "name": edition["name"] or t.name,
        "category": edition["category"],
        "surface": edition["surface"],
        "indoor": edition["indoor"],
        "city": t.city,
        "country": t.country,
        "country_code": t.country_code,
        "timezone": t.timezone,
        "ids": t.ids,
        "registered": t.registered,
        "phase": phase,
        "draw_state": edition.draw_state,
        "voting": {"open": phase == "voting", "closes_at": to_jsonable(edition.starts_at)},
        "starts_at": to_jsonable(edition.starts_at),
        "ends_at": to_jsonable(edition.ends_at),
        "results": None,
        "first_round_losers": None,
        "rounds": {},
        "stats": {},
        "provenance": {
            name: {"status": fact.status, "sources": fact.sources, **({"dissent": sorted(fact.dissent)} if fact.dissent else {})}
            for name, fact in edition.facts.items()
            if name in FACT_FIELDS and not (name.startswith("losers_") and fact.status == "unknown")
        },
    }
    if edition.results:
        r = edition.results
        document["results"] = {
            "champion": player_dict(r.champion),
            "runner_up": player_dict(r.runner_up),
            "semifinalists": [player_dict(p) for p in r.semifinalists],
        }
    if edition.first_round_losers:
        document["first_round_losers"] = [player_dict(p) for p in edition.first_round_losers]
    # Tournament leaders: most aces, most double faults
    document["stats"] = {
        field: {"player": player_dict(leader.player), "value": leader.value} for field in ("most_aces", "most_double_faults") if (leader := edition[field])
    }
    # The losers of each round settled so far
    document["rounds"] = {r: [player_dict(p) for p in losers] for r in ROUNDS if (losers := edition.losers(r))}
    exits = edition.exits
    if with_draw and edition.draw:
        document["draw"] = {
            "size": edition.draw.size,
            "entries": [
                {"player": player_dict(e.player), "seed": e.seed, "placeholder": e.placeholder, "exit": exits.get(e.player.key) if e.player else None}
                for e in edition.draw.entries
            ],
        }
    if with_draw and edition.matches:
        document["matches"] = [match_dict(m) for m in edition.matches]
    if edition.errors:
        document["errors"] = edition.errors
    return document


def calendar_csv(editions: list[Edition]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["tour", "season", "key", "name", "category", "surface", "indoor", "city", "country", "starts_at", "ends_at", "phase", "champion", "runner_up"])
    for e in editions:
        r = e.results
        writer.writerow([
            e.tour, e.season, e.key, e["name"] or e.tournament.name, e["category"], e["surface"], e["indoor"], e.tournament.city,
            e.tournament.country_code, to_jsonable(e.starts_at), to_jsonable(e.ends_at), e.phase(),
            r.champion.name if r else "", r.runner_up.name if r else "",
        ])
    return buffer.getvalue()


def draw_csv(edition: Edition) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["slot", "seed", "player", "short_name", "country", "player_key", "placeholder", "exit"])
    exits = edition.exits
    for slot, entry in enumerate(edition.draw.entries if edition.draw else [], start=1):
        p = entry.player
        writer.writerow([slot, entry.seed or "", p.name if p else "", p.short_name if p else "", p.country if p else "", p.key if p else "", entry.placeholder or "", exits.get(p.key, "") if p else ""])
    return buffer.getvalue()
