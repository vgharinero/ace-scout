import unittest
from datetime import UTC, date, datetime

from ace_scout.registry import Registry
from ace_scout.sources.espn import Espn
from ace_scout.sources.slams import parse_feed
from ace_scout.models import Draw, Entry, Match, Player
from ace_scout.sources.base import first_round_losers
from ace_scout.sources.wikipedia import parse_draw_page, parse_first_round_losers, parse_season

from .helpers import FixtureClient, load


class WikipediaTest(unittest.TestCase):
    def test_season_table(self) -> None:
        rows = {r["edition"]: r for r in parse_season(load("wikipedia_2026_atp_tour.json")["parse"]["wikitext"], 2026)}
        brisbane = rows["2026 Brisbane International"]
        self.assertEqual((brisbane["category"], brisbane["surface"], brisbane["indoor"]), ("250", "Hard", False))
        self.assertEqual(brisbane["week"], date(2026, 1, 5))
        self.assertEqual(brisbane["singles_page"], "2026 Brisbane International – Men's singles")
        self.assertEqual(brisbane["results"].champion.name, "Daniil Medvedev")
        self.assertEqual(rows["2026 Australian Open"]["category"], "GS")

    def test_draw_page_ignores_qualifying(self) -> None:
        draw, results = parse_draw_page(load("wikipedia_2026_brisbane_ms.json")["parse"]["wikitext"])
        self.assertEqual((draw.size, len(draw.players)), (32, 32))
        self.assertEqual(results.champion.name, "Daniil Medvedev")
        self.assertEqual(results.runner_up.name, "Brandon Nakashima")

    def test_draw_page_with_byes(self) -> None:
        draw, _ = parse_draw_page(load("wikipedia_2026_indian_wells_ms.json")["parse"]["wikitext"])
        byes = [e for e in draw.entries if e.placeholder == "bye"]
        self.assertEqual((draw.size, len(draw.players), len(byes)), (128, 96, 32))
        self.assertEqual(sum(1 for e in draw.entries if e.player and e.seed and e.seed.isdigit()), 32)


    def test_first_round_losers(self) -> None:
        losers = parse_first_round_losers(load("wikipedia_2026_brisbane_ms.json")["parse"]["wikitext"])
        self.assertEqual(len(losers), 16)
        self.assertIn("Tomáš Macháč", [p.name for p in losers])
        # Seeds with a bye are not first round losers
        self.assertEqual(len(parse_first_round_losers(load("wikipedia_2026_indian_wells_ms.json")["parse"]["wikitext"])), 32)
        # Round robin events have no first round
        self.assertIsNone(parse_first_round_losers(load("wikipedia_2026_atp_finals_singles.json")["parse"]["wikitext"]))

    def test_round_robin_page(self) -> None:
        draw, results = parse_draw_page(load("wikipedia_2026_atp_finals_singles.json")["parse"]["wikitext"])
        self.assertEqual(len(draw.players), 8)
        self.assertEqual({e.seed for e in draw.entries}, {str(n) for n in range(1, 9)})
        self.assertEqual((results.champion.name, results.runner_up.name), ("Carlos Alcaraz", "Alexander Zverev"))


class EspnTest(unittest.TestCase):
    def test_season_scoreboard(self) -> None:
        espn = Espn(FixtureClient(), Registry.load())
        found = {(o.subject, o.field): o.value for o in espn.season(2026, "atp")}
        draw = found[("atp/2026/brisbane", "draw")]
        self.assertEqual(len(draw.players), 32)
        self.assertEqual(found[("atp/2026/brisbane", "results")].champion.name, "Daniil Medvedev")
        # Voting closes with the first main draw match, in UTC
        self.assertEqual(found[("atp/2026/brisbane", "starts_at")], datetime(2026, 1, 4, 7, 5, tzinfo=UTC))

    def test_before_the_draw(self) -> None:
        espn = Espn(FixtureClient(), Registry.load())
        found = {(o.subject, o.field): o.value for o in espn.season(2027, "atp")}
        self.assertNotIn(("atp/2027/brisbane", "starts_at"), found)
        self.assertEqual(found[("atp/2027/brisbane", "first_day")], date(2027, 1, 4))


class GrandSlamFeedTest(unittest.TestCase):
    def test_us_open_feed(self) -> None:
        draw, results = parse_feed(load("usopen_2026_ms.json"), "atp")
        self.assertEqual(len(draw.players), 128)
        self.assertEqual(results.champion.ids["atp"], "Z355")
        self.assertTrue(all(p.ids.get("atp") for p in draw.players))

    def test_us_open_first_round_losers_count_retirements(self) -> None:
        draw, _ = parse_feed(load("usopen_2026_ms.json"), "atp")
        self.assertEqual(len(first_round_losers(draw, "feed")), 64)


class FirstRoundLosersTest(unittest.TestCase):
    def draw(self, *matches: Match) -> Draw:
        players = [Player(key="", name=n, short_name=n, country=None, ids={"x": n}) for n in "ABCD"]
        return Draw(size=4, entries=[Entry(player=pl) for pl in players], matches=list(matches))

    def test_only_once_every_first_round_match_is_over(self) -> None:
        done = Match(round="SF", players=("A", "B"), winner="A", completed=True)
        self.assertEqual([p.name for p in first_round_losers(self.draw(done, Match(round="SF", players=("C", "D"), winner="D", completed=True)), "x")], ["B", "C"])
        self.assertIsNone(first_round_losers(self.draw(done, Match(round="SF", players=("C", "D"), winner=None, completed=False)), "x"))
        self.assertIsNone(first_round_losers(self.draw(done, Match(round="SF", players=("C", None), winner=None, completed=False)), "x"))
        self.assertIsNone(first_round_losers(None, "x"))
