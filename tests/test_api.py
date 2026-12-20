"""The stable surface: public names, JSON keys, CSV columns and the sync report.

A failure here means a change that readers of ace-scout's output or users of its API would
notice: make it on purpose, with a changelog entry (and a major version from 1.0 on).
"""

import csv
import dataclasses
import inspect
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ace_scout
from ace_scout import (
    Draw,
    Edition,
    Entry,
    Fact,
    HttpClient,
    Match,
    MatchReport,
    Observation,
    Player,
    Registry,
    Results,
    Scout,
    StatLeader,
    TournamentInfo,
    edition_dict,
)
from ace_scout.cli import main
from ace_scout.sinks.firestore import ace_masters_document
from ace_scout.sinks.json_sink import calendar_csv, draw_csv

from .helpers import FixtureClient

PLAYER_KEYS = {"key", "name", "short_name", "country", "ids"}
MATCH_KEYS = {"round", "players", "winner", "score", "scheduled_at", "status", "score_status", "sources"}
ENTRY_KEYS = {"player", "seed", "placeholder", "exit"}
PROVENANCE_KEYS = {"name", "category", "surface", "indoor", "starts_at", "ends_at", "draw", "results", "first_round_losers", "most_aces", "most_double_faults"}
FIRESTORE_KEYS = {"id", "code_name", "name", "cities", "country", "flag", "surface", "type", "outdoor", "start", "end", "season", "players", "results"}
FIRESTORE_RESULTS_KEYS = {"winner", "finalist", "semifinalists", "first_round_losers", "most_aces", "most_double_faults"}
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

    def test_fields(self) -> None:
        fields = {cls: {f.name for f in dataclasses.fields(cls) if f.init} for cls in (Player, Entry, Draw, MatchReport, Match, StatLeader, Results, Observation, Fact, TournamentInfo, Edition, HttpClient)}
        self.assertEqual(fields, {
            Player: {"key", "name", "short_name", "country", "ids"},
            Entry: {"player", "seed", "placeholder"},
            Draw: {"size", "entries"},
            MatchReport: {"round", "players", "winner", "score", "scheduled_at", "completed"},
            Match: {"round", "players", "winner", "score", "scheduled_at", "status", "score_status", "sources"},
            StatLeader: {"player", "value"},
            Results: {"champion", "runner_up", "semifinalists"},
            Observation: {"subject", "field", "value", "source", "url", "observed_at"},
            Fact: {"value", "status", "sources", "dissent", "support"},
            TournamentInfo: {"key", "name", "tour", "city", "country", "country_code", "timezone", "category", "surface", "indoor", "ids", "cities", "registered"},
            Edition: {"tournament", "season", "tour", "event", "facts", "observations", "errors", "matches"},
            HttpClient: {"cache_dir", "min_interval", "timeout", "retries", "offline", "user_agent"},
        })
        members = {
            Draw: {"players", "open_slots"},
            Match: {"completed"},
            Fact: {"confirmed"},
            TournamentInfo: {"all_cities"},
            Edition: {"key", "draw", "results", "first_round_losers", "losers", "exits", "most_aces", "most_double_faults", "starts_at", "ends_at", "draw_state", "phase", "explain", "__getitem__"},
            Scout: {"calendar", "edition"},
            Registry: {"load", "get", "for_tour", "find", "discovered"},
            HttpClient: {"get_json", "get_text"},
        }
        for cls, names in members.items():
            self.assertEqual({name for name in names if not hasattr(cls, name)}, set(), cls.__name__)
        scout = Scout(client=FixtureClient())
        self.assertIsInstance(scout.client, FixtureClient)
        self.assertIsInstance(scout.registry.tournaments[0], TournamentInfo)

    def test_signatures(self) -> None:
        def shape(function: object) -> list[str]:
            # "name", "name=" with a default, "*name" for keyword-only
            return [
                ("*" if p.kind is p.KEYWORD_ONLY else "") + p.name + ("=" if p.default is not p.empty else "")
                for p in inspect.signature(function).parameters.values()  # type: ignore[arg-type]
                if p.name != "self"
            ]

        self.assertEqual(shape(Scout), ["*client=", "*registry=", "*disabled="])
        self.assertEqual(shape(Scout.calendar), ["season", "tour"])
        self.assertEqual(shape(Scout.edition), ["key", "season", "tour"])
        self.assertEqual(shape(Edition.phase), ["now="])
        self.assertEqual(shape(Edition.losers), ["round"])
        self.assertEqual(shape(Edition.explain), ["name"])
        self.assertEqual(shape(edition_dict), ["edition", "*now=", "*with_draw="])
        self.assertEqual(shape(Registry), ["tournaments"])
        self.assertEqual(shape(Registry.load), ["paths="])
        self.assertEqual(shape(Registry.get), ["tour", "key"])
        self.assertEqual(shape(Registry.for_tour), ["tour"])
        self.assertEqual(shape(Registry.find), ["tour", "*espn=", "*wikipedia=", "*name=", "*city=", "*category="])
        for method in (HttpClient.get_json, HttpClient.get_text):
            self.assertEqual(shape(method), ["url", "params=", "*ttl=", "*api_policy=", "*timeout=", "*retries=", "*failure_ttl="])
        self.assertTrue(issubclass(ace_scout.SourceNotFound, ace_scout.SourceError) and issubclass(ace_scout.SourceBlocked, ace_scout.SourceError))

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
        players = [doc["results"]["champion"], doc["results"]["runner_up"], *doc["results"]["semifinalists"], *doc["first_round_losers"]]
        players += [p for losers in doc["rounds"].values() for p in losers]
        self.assertEqual(set(doc["stats"]), {"most_aces", "most_double_faults"})
        for leader in doc["stats"].values():
            self.assertEqual(set(leader), {"player", "value"})
            players.append(leader["player"])
        self.assertEqual(set(doc["rounds"]), {"R32", "R16", "QF", "SF", "F"})
        self.assertEqual(set(doc["draw"]), {"size", "entries"})
        for entry in doc["draw"]["entries"]:
            self.assertEqual(set(entry), ENTRY_KEYS)
            players += [entry["player"]] if entry["player"] else []
        for match in doc["matches"]:
            self.assertEqual(set(match), MATCH_KEYS)
            self.assertEqual(match["winner"], match["players"][0]["key"])
            players += match["players"]
        self.assertEqual({frozenset(p) for p in players}, {frozenset(PLAYER_KEYS)})
        self.assertEqual({name for name in doc["provenance"] if not name.startswith("losers_")}, PROVENANCE_KEYS)
        self.assertEqual({name for name in doc["provenance"] if name.startswith("losers_")}, {"losers_R32", "losers_R16", "losers_QF", "losers_SF", "losers_F"})
        for fact in doc["provenance"].values():
            self.assertEqual(set(fact), {"status", "sources", "dissent"})
        self.assertEqual(doc["errors"], {})
        self.assertEqual(json.loads(json.dumps(doc)), doc)  # plain JSON types only

    def test_calendar_documents_leave_out_the_draw(self) -> None:
        doc = edition_dict(self.edition, with_draw=False)
        self.assertEqual(set(doc), EDITION_KEYS - {"draw", "matches"})

    def test_cli_json(self) -> None:
        def cli(*args: str) -> object:
            with mock.patch("ace_scout.cli._scout", return_value=Scout(client=FixtureClient())), mock.patch("sys.stdout", io.StringIO()) as out:
                main([*args, "--tour", "atp", "--season", "2026", "--format", "json"])
            return json.loads(out.getvalue())

        doc = json.loads(json.dumps(edition_dict(self.edition)))
        shown = cli("show", "brisbane")
        self.assertEqual(set(shown), EDITION_KEYS)
        self.assertEqual(cli("draw", "brisbane"), doc["draw"])
        self.assertEqual(cli("matches", "brisbane"), doc["matches"])
        calendar = cli("calendar")
        self.assertEqual({frozenset(d) for d in calendar}, {frozenset(EDITION_KEYS - {"draw", "matches"})})

    def test_firestore_document(self) -> None:
        doc = ace_masters_document(self.edition)
        self.assertEqual(set(doc), FIRESTORE_KEYS)
        self.assertEqual(set(doc["results"]), FIRESTORE_RESULTS_KEYS)
        self.assertEqual({frozenset(p) for p in doc["players"]}, {frozenset({"draw_name", "flag"})})
        self.assertEqual((doc["id"], doc["code_name"], doc["season"]), ("339", "brisbane", 2026))
        self.assertTrue(all(isinstance(doc[k], int) for k in ("start", "end")))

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
