"""The stable surface: public names, JSON keys, CSV columns and the sync report.

A failure here means a change that readers of ace-scout's output or users of its API would
notice: make it on purpose, with a changelog entry (and a major version from 1.0 on).
"""

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ace_scout
from ace_scout import Player, Results, Scout, edition_dict
from ace_scout.cli import main
from ace_scout.sinks.json_sink import calendar_csv, draw_csv

from .helpers import FixtureClient

PLAYER_KEYS = {"key", "name", "short_name", "country", "ids"}
MATCH_KEYS = {"round", "players", "winner", "score", "scheduled_at", "status", "score_status", "sources"}
EDITION_KEYS = {
    "schema_version", "key", "season", "tour", "event", "name", "category", "surface", "indoor", "city", "country",
    "country_code", "timezone", "ids", "registered", "phase", "draw_state", "starts_at", "ends_at", "results",
    "first_round_losers", "rounds", "stats", "provenance", "draw", "matches", "errors",
}


class PublicApiTest(unittest.TestCase):
    def test_exports(self) -> None:
        self.assertEqual(
            set(ace_scout.__all__),
            {
                "CATEGORIES", "ROUNDS", "SCHEMA_VERSION", "SURFACES", "TOURS", "Category", "Draw", "DrawState", "Edition",
                "Entry", "Event", "Fact", "FactStatus", "HttpClient", "Match", "MatchReport", "Observation", "Phase",
                "Placeholder", "Player", "Registry", "Results", "Round", "Scout", "SourceBlocked", "SourceError",
                "SourceNotFound", "StatLeader", "Surface", "Tour", "TournamentInfo", "__version__", "edition_dict",
            },
        )
        self.assertTrue(all(hasattr(ace_scout, name) for name in ace_scout.__all__))

    def test_models_take_keywords(self) -> None:
        player = Player(key="atp:S0AG", name="Jannik Sinner", short_name="J. Sinner")
        with self.assertRaises(TypeError):
            Player("atp:S0AG", "Jannik Sinner", "J. Sinner")  # type: ignore[misc]
        with self.assertRaises(TypeError):
            Results(player, player, (player, player))  # type: ignore[misc]
        with self.assertRaises(TypeError):
            Scout(FixtureClient())  # type: ignore[misc]

    def test_scout_checks_its_arguments(self) -> None:
        with self.assertRaisesRegex(ValueError, "espnn"):
            Scout(client=FixtureClient(), disabled=["espnn"])
        scout = Scout(client=FixtureClient(), disabled={"wikidata", "slams"})
        with self.assertRaisesRegex(ValueError, "ATP"):
            scout.calendar(2026, "ATP")  # type: ignore[arg-type]
        with self.assertRaises(KeyError):
            scout.edition("nowhere", 2026, "atp")


class OutputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "atp")

    def test_json_document(self) -> None:
        doc = edition_dict(self.edition)
        self.assertEqual(set(doc), EDITION_KEYS)
        self.assertEqual((doc["schema_version"], doc["event"]), (ace_scout.SCHEMA_VERSION, "singles"))
        self.assertEqual(set(doc["results"]), {"champion", "runner_up", "semifinalists"})
        self.assertEqual(set(doc["results"]["champion"]), PLAYER_KEYS)
        self.assertEqual(set(doc["stats"]["most_aces"]), {"player", "value"})
        self.assertEqual(set(doc["draw"]), {"size", "entries"})
        self.assertEqual(set(doc["draw"]["entries"][0]), {"player", "seed", "placeholder", "exit"})
        self.assertEqual(set(doc["matches"][0]), MATCH_KEYS)
        self.assertEqual(set(doc["provenance"]["draw"]), {"status", "sources", "dissent"})
        self.assertEqual(json.loads(json.dumps(doc)), doc)  # plain JSON types only

    def test_calendar_documents_leave_out_the_draw(self) -> None:
        doc = edition_dict(self.edition, with_draw=False)
        self.assertEqual(set(doc), EDITION_KEYS - {"draw", "matches"})

    def test_csv_columns(self) -> None:
        calendar = next(csv.reader(io.StringIO(calendar_csv([self.edition]))))
        self.assertEqual(calendar, ["tour", "season", "key", "name", "category", "surface", "indoor", "city", "country", "country_code", "starts_at", "ends_at", "phase", "champion", "runner_up"])
        draw = next(csv.reader(io.StringIO(draw_csv(self.edition))))
        self.assertEqual(draw, ["slot", "seed", "player", "short_name", "country", "player_key", "placeholder", "exit"])

    def test_sync_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch("ace_scout.cli._scout", return_value=Scout(client=FixtureClient())), mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            report = Path(tmp) / "report.json"
            main(["sync", "--tour", "atp", "--season", "2026", "--sink", "firestore", "--dry-run", "--report", str(report)])
            firestore = json.loads(report.read_text())
            main(["sync", "--tour", "atp", "--season", "2026", "--out", tmp, "--report", str(report)])
            files = json.loads(report.read_text())
            written = json.loads((Path(tmp) / "atp-2026-brisbane.json").read_text())
        # Ace Masters reads id, season, detailed and results: they never change
        self.assertEqual(set(firestore[0]), {"key", "tour", "season", "detailed", "phase", "id", "players", "results"})
        self.assertEqual(next(r for r in firestore if r["key"] == "brisbane")["id"], "339")
        self.assertEqual(set(files[0]), {"key", "tour", "season", "detailed", "phase"})
        self.assertEqual(written["schema_version"], ace_scout.SCHEMA_VERSION)
