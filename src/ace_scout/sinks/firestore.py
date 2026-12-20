"""Firestore output in the schema of Ace Masters, the prediction game ace-scout was born for.

    tournaments/{season}/tour/{tournamentId}

Ace Masters is an ATP game, so the sink only writes ATP tournaments.

Writes follow the game's rules:

* the calendar fields are always written (name, place, category, dates),
* ``players`` only once the main draw is confirmed, which is what opens voting in the app,
* ``start`` is the first main draw match, which is when the app closes voting,
* ``results`` only once the result is confirmed, which is what the scoring script reads, with
  ``first_round_losers`` when the sources also agree on them, and ``most_aces`` and
  ``most_double_faults`` when they are confirmed (a tie has no leader, and the game scores
  without them).

Documents are merged, so fields written by the app itself are never touched. Requires the
``firestore`` extra: ``pip install "ace-scout[firestore]"``.
"""

from __future__ import annotations

import os
from typing import Any

from ..models import Player
from ..scout import Edition

# Categories the game is played on
PLAYABLE = ("250", "500", "1000", "GS", "WC", "OS")
# Flags of players competing as neutrals
NEUTRAL = {"RUS": "rus-deactive", "BLR": "blr-deactive"}


def flag(country: str | None) -> str:
    if not country:
        return "wld"
    return NEUTRAL.get(country.upper(), country.lower())


def tournament_id(edition: Edition) -> str:
    return edition.tournament.ids.get("atp") or edition.key


def _player(player: Player) -> dict[str, str]:
    return {"draw_name": player.short_name, "flag": flag(player.country)}


def ace_masters_document(edition: Edition) -> dict[str, Any] | None:
    """The Ace Masters document for an edition, or None if the game does not use it."""
    if edition.tour != "atp":
        return None
    category = edition["category"]
    if category not in PLAYABLE or edition.starts_at is None or edition.ends_at is None:
        return None
    t = edition.tournament
    document: dict[str, Any] = {
        "id": tournament_id(edition),
        "code_name": t.key,
        "name": edition["name"] or t.name,
        "cities": list(t.all_cities),
        "country": t.country,
        "flag": flag(t.country_code),
        "surface": edition["surface"] or t.surface,
        "type": category,
        "outdoor": not edition["indoor"],
        "start": int(edition.starts_at.timestamp()),
        "end": int(edition.ends_at.timestamp()),
        "season": edition.season,
    }

    draw = edition.draw
    if draw and edition.facts["draw"].confirmed and edition.draw_state in ("awaiting_qualifiers", "complete"):
        players = [_player(p) for p in draw.players]
        if draw.open_slots:
            players.append({"draw_name": "Qualifier", "flag": "other"})
        document["players"] = players

    results = edition.results
    if results and edition.facts["results"].confirmed:
        document["results"] = {
            "winner": results.champion.short_name,
            "finalist": results.runner_up.short_name,
            "semifinalists": [p.short_name for p in results.semifinalists],
        }
        losers = edition.first_round_losers
        if losers and edition.facts["first_round_losers"].confirmed:
            document["results"]["first_round_losers"] = [p.short_name for p in losers]
        for field in ("most_aces", "most_double_faults"):
            leader = edition[field]
            if leader and edition.facts[field].confirmed:
                document["results"][field] = leader.player.short_name
    return document


def write(editions: list[Edition], *, dry_run: bool = False) -> list[dict[str, Any]]:
    """Merge the documents into Firestore. Returns what was (or would be) written."""
    if any(e.tour != "atp" for e in editions):
        raise ValueError("Ace Masters is an ATP game: the Firestore sink only writes ATP tournaments")
    documents = [(e, doc) for e in editions if (doc := ace_masters_document(e)) is not None]
    written = [{"path": f"tournaments/{e.season}/tour/{doc['id']}", "document": doc} for e, doc in documents]
    if dry_run or not documents:
        return written

    db = _client()
    batch = db.batch()
    for index, (edition, doc) in enumerate(documents, start=1):
        season_ref = db.collection("tournaments").document(str(edition.season))
        batch.set(season_ref, {}, merge=True)
        batch.set(season_ref.collection("tour").document(doc["id"]), doc, merge=True)
        if index % 200 == 0:
            batch.commit()
            batch = db.batch()
    batch.commit()
    return written


def _client() -> Any:
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError as error:  # pragma: no cover
        raise SystemExit('ace-scout: error: the Firestore sink needs the extra: pip install "ace-scout[firestore]"') from error

    if not firebase_admin._apps:
        project = os.environ.get("FIREBASE_PROJECT_ID")
        if os.environ.get("FIRESTORE_EMULATOR_HOST"):
            firebase_admin.initialize_app(options={"projectId": project or "demo-ace-masters"})
        elif os.environ.get("FIREBASE_ADMIN_PRIVATE_KEY"):
            if not os.environ.get("FIREBASE_ADMIN_CLIENT_EMAIL"):
                raise SystemExit("ace-scout: error: FIREBASE_ADMIN_PRIVATE_KEY is set, but not FIREBASE_ADMIN_CLIENT_EMAIL")
            firebase_admin.initialize_app(
                credentials.Certificate(
                    {
                        "type": "service_account",
                        "project_id": project,
                        "client_email": os.environ["FIREBASE_ADMIN_CLIENT_EMAIL"],
                        "private_key": os.environ["FIREBASE_ADMIN_PRIVATE_KEY"].replace("\\n", "\n"),
                        "token_uri": "https://oauth2.googleapis.com/token",
                    }
                )
            )
        else:
            firebase_admin.initialize_app()  # GOOGLE_APPLICATION_CREDENTIALS
    return firestore.client()
