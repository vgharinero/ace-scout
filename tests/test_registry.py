import unittest

from ace_scout.registry import UNKNOWN_TIMEZONE, Registry
from ace_scout.sources.espn import Espn
from ace_scout.sources.wikipedia import Wikipedia

from .helpers import FixtureClient, load


class RegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = Registry.load()

    def test_find_by_ids(self) -> None:
        self.assertEqual(self.registry.find("atp", espn="970").key, "brisbane")
        self.assertEqual(self.registry.find("atp", wikipedia="Brisbane International").key, "brisbane")

    def test_renamed_and_moved_tournament(self) -> None:
        # 2027: the sponsor is gone from the name and the event moves to Nanterre
        found = self.registry.find("atp", wikipedia="Paris Masters", city="Nanterre", category="1000")
        self.assertEqual(found.key, "paris-masters")

    def test_espn_id_changed_between_seasons(self) -> None:
        # Båstad is event 306 in 2026 and 941 in 2027, with no venue yet
        self.assertEqual(self.registry.find("atp", espn="941", name="Nordea Open").key, "bastad")

    def test_similar_names_stay_apart(self) -> None:
        self.assertEqual(self.registry.find("atp", name="ATP Finals", category="WC").key, "atp-finals")
        self.assertIsNone(self.registry.find("atp", name="Some New Open"))

    def test_tours_apart(self) -> None:
        # Same city, different tournaments: the ATP 250 on grass and the WTA 500 on clay
        atp, wta = self.registry.get("atp", "stuttgart"), self.registry.get("wta", "stuttgart")
        self.assertEqual((atp.tour, atp.category, atp.surface), ("atp", "250", "Grass"))
        self.assertEqual((wta.tour, wta.category, wta.surface), ("wta", "500", "Clay"))
        self.assertEqual(self.registry.find("wta", espn="254"), wta)
        self.assertIsNone(self.registry.find("atp", espn="254"))
        self.assertIsNone(self.registry.get("wta", "atp-finals"))
        self.assertEqual(self.registry.find("wta", name="WTA Finals", city="Indian Wells", category="WC").key, "wta-finals")
        self.assertEqual(self.registry.find("wta", wikipedia="BNP Paribas Open", city="Indian Wells", category="1000").key, "indian-wells")

    def test_discovery(self) -> None:
        new = self.registry._discover(
            "atp", name="Riyadh Open", city="Riyadh", country="Saudi Arabia", category="500", surface="Hard", indoor=False, wikipedia="Riyadh Open"
        )
        self.assertFalse(new.registered)
        self.assertEqual((new.key, new.timezone), ("riyadh", UNKNOWN_TIMEZONE))
        self.assertIs(self.registry.find("atp", wikipedia="Riyadh Open"), new)
        self.assertEqual(self.registry.discovered, [new])


class SeasonInProgressTest(unittest.TestCase):
    def test_wikipedia_schedule_before_the_season(self) -> None:
        # Lines are separated by newlines, and there are no draw pages to link to yet
        wikipedia = Wikipedia(FixtureClient(), Registry.load())
        rows = wikipedia.season_rows(2027, "atp")
        brisbane = next(r for r in rows if r["edition"] == "2027 Brisbane International")
        self.assertEqual((brisbane["category"], brisbane["surface"], brisbane["draw_size"]), ("250", "Hard", 32))
        self.assertIsNone(brisbane["singles_page"])
        tournament = wikipedia.registry.get("atp", "brisbane")
        self.assertEqual(wikipedia._draw_pages(2027, "atp", tournament, brisbane)[0], "2027 Brisbane International – Men's singles")

    def test_unknown_tournament_is_discovered(self) -> None:
        registry = Registry.load()
        wikipedia = Wikipedia(FixtureClient(), registry)
        row = {"edition": "2027 Riyadh Open", "name": "Riyadh Open", "city": "Riyadh", "country": "Saudi Arabia", "category": "500", "surface": "Hard", "indoor": False}
        self.assertEqual(wikipedia._match("atp", row).key, "riyadh")
        exhibition = dict(row, edition="2027 Six Kings Slam", name="Six Kings Slam", city="Jeddah", category="EXH")
        self.assertIsNone(wikipedia._match("atp", exhibition))

    def test_espn_duplicate_events(self) -> None:
        data = load("espn_scoreboard_2026.json")
        brisbane = next(e for e in data["events"] if e["id"] == "970-2026")
        data["events"].append({**brisbane, "id": "999-2026", "groupings": []})  # same event, listed again empty
        found = [o for o in Espn(FixtureClient(), Registry.load()).parse(data, 2026, "atp") if o.subject == "atp/2026/brisbane" and o.field == "draw"]
        self.assertEqual(len(found), 1)

    def test_espn_skips_wta_125_events(self) -> None:
        data = load("espn_scoreboard_2026.json")
        brisbane = next(e for e in data["events"] if e["id"] == "970-2026")
        # A WTA 125 event in the city of a tour-level one, as ESPN names it
        data["events"].append({**brisbane, "id": "1055-2026", "name": "125 Philippine Women's Open", "venue": {"displayName": "Manila, Philippines"}})
        subjects = {o.subject for o in Espn(FixtureClient(), Registry.load()).parse(data, 2026, "wta")}
        self.assertIn("wta/2026/brisbane", subjects)
        self.assertNotIn("wta/2026/manila", subjects)
