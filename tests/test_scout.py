import unittest
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from ace_scout import Scout
from ace_scout.lifecycle import phase
from ace_scout.models import Fact, MatchReport, Observation, Player
from ace_scout.scout import _player_index, _settle_matches
from ace_scout.sinks import firestore
from ace_scout.sinks.firestore import ace_masters_document, flag
from ace_scout.sinks.json_sink import edition_dict

from .helpers import FixtureClient


class ScoutTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FixtureClient()
        self.scout = Scout(client=self.client)

    def test_calendar(self) -> None:
        editions = {e.key: e for e in self.scout.calendar(2026, "atp")}
        brisbane = editions["brisbane"]
        self.assertEqual(brisbane.facts["category"].status, "confirmed")
        self.assertEqual(brisbane.facts["results"].sources, ["espn", "wikipedia"])
        self.assertEqual(brisbane.phase(), "completed")
        # Season-wide requests only: one per source
        self.assertEqual(len(self.client.requests), 2)

    def test_wta_calendar(self) -> None:
        editions = {e.key: e for e in self.scout.calendar(2026, "wta")}
        self.assertEqual(set(editions), {"brisbane", "auckland", "us-open", "wta-finals"})
        finals = editions["wta-finals"]
        # The registry holds the 2027 host, Charlotte
        self.assertEqual((finals.tour, finals["category"], finals.tournament.timezone), ("wta", "WC", "America/New_York"))
        self.assertEqual(finals.results.champion.name, "Mirra Andreeva")
        self.assertIn("espn", finals.errors)

    def test_unknown_key_names_the_tour(self) -> None:
        with self.assertRaisesRegex(KeyError, "Unknown WTA tournament 'atp-finals'"):
            self.scout.edition("atp-finals", 2026, "wta")

    def test_edition_merges_players_across_sources(self) -> None:
        edition = self.scout.edition("brisbane", 2026, "atp")
        self.assertEqual(edition.facts["draw"].status, "confirmed")
        self.assertEqual(edition.draw_state, "complete")
        players = edition.draw.players
        self.assertEqual(len(players), 32)
        self.assertTrue(all(p.key.startswith("atp:") for p in players), [p.name for p in players if not p.key.startswith("atp:")])
        medvedev = edition.results.champion
        self.assertEqual(medvedev.key, "atp:MM58")
        self.assertIn("espn", medvedev.ids)

    def test_voting_closes_at_first_match(self) -> None:
        edition = self.scout.edition("brisbane", 2026, "atp")
        facts = edition.facts
        no_results = Fact(value=None, status="unknown")
        before = datetime(2026, 1, 3, tzinfo=UTC)
        after = datetime(2026, 1, 4, 8, tzinfo=UTC)
        self.assertEqual(phase(facts["draw"], no_results, facts["starts_at"], edition.draw_state, before), "voting")
        self.assertEqual(phase(facts["draw"], no_results, facts["starts_at"], edition.draw_state, after), "live")

    def test_upcoming_edition_is_estimated(self) -> None:
        edition = self.scout.edition("brisbane", 2027, "atp")
        self.assertEqual(edition.phase(datetime(2026, 12, 17, tzinfo=UTC)), "scheduled")
        start = edition.facts["starts_at"]
        self.assertEqual(start.status, "provisional")
        self.assertIn("estimate", start.sources)
        local = start.value.astimezone(ZoneInfo("Australia/Brisbane"))
        self.assertEqual((local.date().isoformat(), local.hour), ("2027-01-04", 0))

    def test_disabled_source(self) -> None:
        edition = Scout(client=FixtureClient(), disabled=("wikipedia",)).edition("brisbane", 2026, "atp")
        self.assertEqual(edition.facts["draw"].status, "provisional")
        self.assertEqual(edition.facts["draw"].sources, ["espn"])


class SinksTest(unittest.TestCase):
    def test_firestore_is_atp_only(self) -> None:
        wta = Scout(client=FixtureClient()).calendar(2026, "wta")
        self.assertTrue(wta)
        self.assertIsNone(ace_masters_document(wta[0]))
        with self.assertRaisesRegex(ValueError, "ATP"):
            firestore.write(wta, dry_run=True)

    def test_ace_masters_document(self) -> None:
        edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "atp")
        doc = ace_masters_document(edition)
        self.assertEqual(doc["id"], edition.tournament.ids["atp"])
        self.assertEqual((doc["type"], doc["surface"], doc["outdoor"], doc["flag"]), ("250", "Hard", True, "aus"))
        self.assertEqual(doc["start"], int(datetime(2026, 1, 4, 7, 5, tzinfo=UTC).timestamp()))
        self.assertEqual(len(doc["players"]), 32)
        self.assertEqual(doc["results"]["winner"], "D. Medvedev")
        self.assertIn({"draw_name": "D. Medvedev", "flag": "rus-deactive"}, doc["players"])
        # First round losers, confirmed by Wikipedia and ESPN, in the same spelling as the players
        losers = doc["results"]["first_round_losers"]
        self.assertEqual(len(losers), 16)
        self.assertTrue(set(losers) <= {p["draw_name"] for p in doc["players"]})
        # Tournament leaders, spelled like the players of the draw
        self.assertEqual((doc["results"]["most_aces"], doc["results"]["most_double_faults"]), ("G. Mpetshi Perricard", "D. Medvedev"))
        self.assertTrue({doc["results"]["most_aces"], doc["results"]["most_double_faults"]} <= {p["draw_name"] for p in doc["players"]})

    def test_matches(self) -> None:
        edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "atp")
        self.assertEqual(len(edition.matches), 31)
        self.assertTrue(all(m.status == "confirmed" and m.score_status == "confirmed" for m in edition.matches))
        final = edition.matches[-1]
        self.assertEqual((final.round, final.winner.short_name, final.players[1].short_name, final.score), ("F", "D. Medvedev", "B. Nakashima", "6-2 7-6(1)"))
        self.assertEqual(final.scheduled_at, datetime(2026, 1, 11, 8, 40, tzinfo=UTC))
        self.assertEqual(final.sources, ["espn", "tennisabstract", "wikipedia"])

    def test_a_pair_meets_in_one_round(self) -> None:
        # ESPN files a match under the wrong round; the two other sources agree on the right one
        a = Player(key="", name="Cameron Norrie", short_name="C. Norrie", country="GBR")
        b = Player(key="", name="Alex de Minaur", short_name="A. de Minaur", country="AUS")
        report = lambda rnd: [MatchReport(round=rnd, players=(a, b), winner=a, score="6-4 6-4", completed=True)]  # noqa: E731
        observations = [
            Observation(subject="", field="matches", value=report("R16"), source="espn"),
            Observation(subject="", field="matches", value=report("R32"), source="wikipedia"),
            Observation(subject="", field="matches", value=report("R32"), source="tennisabstract"),
        ]
        matches = _settle_matches(observations, _player_index(observations, "atp"))
        self.assertEqual([(m.round, m.sources, m.status) for m in matches], [("R32", ["tennisabstract", "wikipedia"], "confirmed")])

    def test_round_robin_exits(self) -> None:
        exits = Scout(client=FixtureClient()).edition("atp-finals", 2026, "atp").exits
        self.assertEqual(sorted(exits.values()), ["F", "RR", "RR", "RR", "RR", "SF", "SF", "W"])

    def test_rounds(self) -> None:
        edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "atp")
        self.assertEqual(edition.facts["losers_QF"].sources, ["espn", "tennisabstract", "wikipedia"])
        self.assertEqual(edition.facts["first_round_losers"].value, edition.losers("R32"))
        exits = edition.exits
        self.assertEqual((len(exits), list(exits.values()).count("R32"), exits[edition.results.champion.key]), (32, 16, "W"))

    def test_unconfirmed_draw_is_not_published(self) -> None:
        edition = Scout(client=FixtureClient(), disabled=("wikipedia",)).edition("brisbane", 2026, "atp")
        self.assertNotIn("players", ace_masters_document(edition))

    def test_stats_need_results_from_the_same_page(self) -> None:
        edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "atp")
        self.assertEqual((edition.facts["most_aces"].status, edition.most_aces.value), ("confirmed", 77))
        # Without the other sources the results are not confirmed, so neither are the statistics
        alone = Scout(client=FixtureClient(), disabled=("wikipedia", "espn")).edition("brisbane", 2026, "atp")
        self.assertEqual(alone.facts["most_aces"].status, "provisional")

    def test_wta_statistics(self) -> None:
        edition = Scout(client=FixtureClient()).edition("brisbane", 2026, "wta")
        self.assertIn("wtatennis", edition.facts["results"].sources)
        self.assertEqual((edition.facts["most_aces"].status, edition.most_aces.player.name, edition.most_aces.value), ("confirmed", "Elena Rybakina", 28))
        self.assertEqual(edition.most_aces.player.key, "wta:324166")

    def test_unconfirmed_first_round_losers_are_not_published(self) -> None:
        edition = Scout(client=FixtureClient(), disabled=("wikipedia", "tennisabstract")).edition("brisbane", 2026, "atp")
        self.assertEqual(edition.facts["first_round_losers"].status, "provisional")
        self.assertNotIn("first_round_losers", ace_masters_document(edition).get("results", {}))

    def test_flags(self) -> None:
        self.assertEqual((flag("ESP"), flag("BLR"), flag(None)), ("esp", "blr-deactive", "wld"))

    def test_json_document(self) -> None:
        doc = edition_dict(Scout(client=FixtureClient()).edition("brisbane", 2026, "atp"))
        self.assertEqual(doc["phase"], "completed")
        self.assertEqual(doc["provenance"]["draw"]["sources"], ["espn", "wikipedia"])
        self.assertEqual(len(doc["draw"]["entries"]), 32)
