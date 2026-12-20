"""Offline client: answers ace-scout's requests with responses saved from the real sources."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ace_scout.http import SourceError, SourceNotFound

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class FixtureClient:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any] | None]] = []

    def get_json(self, url: str, params: dict[str, Any] | None = None, **options: Any) -> Any:
        self.requests.append((url, params))
        params = params or {}
        if "site.api.espn.com" in url:
            if "/wta/" in url:
                raise SourceError(f"offline: {url}")
            name = f"espn_scoreboard_{params['dates']}.json"
            # A season ESPN has no events for yet: what it answers, without the league details
            return load(name) if (FIXTURES / name).exists() else {"events": []}
        if "wikipedia.org" in url:
            page = {
                "2026 ATP Tour": "wikipedia_2026_atp_tour.json",
                "2027 ATP Tour": "wikipedia_2027_atp_tour.json",
                "2026 WTA Tour": "wikipedia_2026_wta_tour.json",
                "2026 Brisbane International – Men's singles": "wikipedia_2026_brisbane_ms.json",
                "2026 BNP Paribas Open – Men's singles": "wikipedia_2026_indian_wells_ms.json",
                "2026 ATP Finals – Singles": "wikipedia_2026_atp_finals_singles.json",
                "2026 Next Gen ATP Finals": "wikipedia_2026_next_gen_finals.json",
            }.get(params.get("page"))
            return load(page) if page else {"error": {"code": "missingtitle"}}
        if "api.wtatennis.com" in url:
            prefix = "https://api.wtatennis.com/tennis/tournaments/800/2026/matches"
            if url == prefix:
                return load("wtatennis_2026_brisbane_matches.json")
            stats = load("wtatennis_2026_brisbane_stats.json")
            match = url.removeprefix(prefix + "/").removesuffix("/stats")
            if url.startswith(prefix) and match in stats:
                return stats[match]
            raise SourceNotFound(f"offline: {url}")
        if "wikidata.org" in url:
            ids = load("wikidata_brisbane_ids.json")
            rows = [
                {"article": {"value": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")}, "id": {"value": value}}
                for title, value in ids.items()
            ]
            return {"results": {"bindings": rows}}
        raise SourceError(f"offline: {url}")

    def get_text(self, url: str, params: dict[str, Any] | None = None, **options: Any) -> str:
        self.requests.append((url, params))
        if "tennisabstract.com" in url:
            page = {"2026-0339/2026-brisbane": "tennisabstract_2026_brisbane.html"}.get((params or {}).get("t"))
            if page is None:
                raise SourceNotFound(f"offline: {url}")
            return (FIXTURES / page).read_text()
        raise SourceError(f"offline: {url}")
