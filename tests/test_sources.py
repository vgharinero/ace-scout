import unittest
from datetime import UTC, date, datetime

from ace_scout.registry import Registry
from ace_scout.sources.espn import Espn
from ace_scout.sources.slams import parse_feed
from ace_scout.models import Draw, Entry, Player
from ace_scout.sources.base import BracketMatch, draw_round_losers, parse_score, round_losers
from ace_scout.sources.tennisabstract import page_id, parse_tourney, results_from, stat_leaders
from ace_scout.sources.wikipedia import Wikipedia, parse_bracket, parse_draw_page, parse_season, parse_week
from ace_scout.sources.wtatennis import WtaTennis, main_singles, parse_results, stat_leaders as wta_stat_leaders

from .helpers import FIXTURES, FixtureClient, load


class WikipediaTest(unittest.TestCase):
    def test_season_table(self) -> None:
        rows = {r["edition"]: r for r in parse_season(load("wikipedia_2026_atp_tour.json")["parse"]["wikitext"], 2026)}
        brisbane = rows["2026 Brisbane International"]
        self.assertEqual((brisbane["category"], brisbane["surface"], brisbane["indoor"]), ("250", "Hard", False))
        self.assertEqual(brisbane["week"], date(2026, 1, 5))
        self.assertEqual(brisbane["singles_page"], "2026 Brisbane International – Men's singles")
        self.assertEqual(brisbane["results"].champion.name, "Daniil Medvedev")
        self.assertEqual(rows["2026 Australian Open"]["category"], "GS")

    def test_week_cells(self) -> None:
        # Day first on the ATP pages, month first on the WTA ones; a two-week event counts from its first
        self.assertEqual(parse_week("5 Jan", 2026), date(2026, 1, 5))
        self.assertEqual(parse_week("Jan 5", 2026), date(2026, 1, 5))
        self.assertEqual(parse_week("Aug 31<br/>Sep 7", 2026), date(2026, 8, 31))
        self.assertEqual(parse_week("31 Aug<br />7 Sep", 2026), date(2026, 8, 31))
        self.assertIsNone(parse_week("WTA 250", 2026))

    def test_wta_season_table(self) -> None:
        rows = {r["edition"]: r for r in parse_season(load("wikipedia_2026_wta_tour.json")["parse"]["wikitext"], 2026)}
        # The season opens in the last days of 2025
        self.assertEqual(rows["2026 Brisbane International"]["week"], date(2025, 12, 29))
        self.assertEqual(rows["2026 ASB Classic"]["week"], date(2025, 12, 29))
        self.assertEqual(rows["2026 US Open (tennis)"]["week"], date(2026, 8, 31))
        finals = rows["2026 WTA Finals"]
        self.assertEqual((finals["category"], finals["week"], finals["city"]), ("WC", date(2026, 11, 9), "Indian Wells"))
        self.assertEqual(finals["results"].champion.name, "Mirra Andreeva")
        self.assertEqual(rows["2026 Brisbane International"]["singles_page"], "2026 Brisbane International – Women's singles")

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


    def test_bracket_matches_and_rounds(self) -> None:
        matches, players = parse_bracket(load("wikipedia_2026_brisbane_ms.json")["parse"]["wikitext"], 32)
        losers = round_losers(32, matches, players)
        self.assertEqual({r: len(p) for r, p in losers.items()}, {"R32": 16, "R16": 8, "QF": 4, "SF": 2, "F": 1})
        self.assertIn("Tomáš Macháč", [p.name for p in losers["R32"]])
        final = next(m for m in matches if m.round == "F")
        self.assertEqual((players[final.winner].name, final.score), ("Daniil Medvedev", "6-2 7-6(1)"))
        # Seeds with a bye are not first round losers
        matches, players = parse_bracket(load("wikipedia_2026_indian_wells_ms.json")["parse"]["wikitext"], 128)
        self.assertEqual(len(round_losers(128, matches, players)["R128"]), 32)
        # Round robin events: only the knockout rounds
        matches, players = parse_bracket(load("wikipedia_2026_atp_finals_singles.json")["parse"]["wikitext"], 8)
        self.assertEqual(set(round_losers(8, matches, players)), {"SF", "F"})

    def test_round_robin_page(self) -> None:
        draw, results = parse_draw_page(load("wikipedia_2026_atp_finals_singles.json")["parse"]["wikitext"])
        self.assertEqual(len(draw.players), 8)
        self.assertEqual({e.seed for e in draw.entries}, {str(n) for n in range(1, 9)})
        self.assertEqual((results.champion.name, results.runner_up.name), ("Carlos Alcaraz", "Alexander Zverev"))

    def test_next_gen_finals_draw_is_on_the_edition_page(self) -> None:
        registry = Registry.load()
        observations = Wikipedia(FixtureClient(), registry).edition(2026, "atp", registry.get("atp", "next-gen-finals"))
        found = {o.field: o for o in observations}
        self.assertEqual(found["draw"].url, "https://en.wikipedia.org/wiki/2026_Next_Gen_ATP_Finals")
        self.assertEqual(len(found["draw"].value.players), 8)
        self.assertEqual(found["results"].value.champion.name, "Martín Landaluce")
        self.assertEqual({m.round for m in found["matches"].value}, {"SF", "F"})


class EspnTest(unittest.TestCase):
    def test_season_scoreboard(self) -> None:
        espn = Espn(FixtureClient(), Registry.load())
        found = {(o.subject, o.field): o.value for o in espn.season(2026, "atp")}
        draw = found[("atp/2026/brisbane", "draw")]
        self.assertEqual(len(draw.players), 32)
        self.assertEqual(found[("atp/2026/brisbane", "results")].champion.name, "Daniil Medvedev")
        # Voting closes with the first main draw match, in UTC
        self.assertEqual(found[("atp/2026/brisbane", "starts_at")], datetime(2026, 1, 4, 7, 5, tzinfo=UTC))
        final = next(m for m in found[("atp/2026/brisbane", "matches")] if m.round == "F")
        self.assertEqual((final.winner.name, final.score), ("Daniil Medvedev", "6-2 7-6(1)"))

    def test_before_the_draw(self) -> None:
        espn = Espn(FixtureClient(), Registry.load())
        found = {(o.subject, o.field): o.value for o in espn.season(2027, "atp")}
        self.assertNotIn(("atp/2027/brisbane", "starts_at"), found)
        self.assertEqual(found[("atp/2027/brisbane", "first_day")], date(2027, 1, 4))


class GrandSlamFeedTest(unittest.TestCase):
    def test_us_open_feed(self) -> None:
        draw, _, results = parse_feed(load("usopen_2026_ms.json"), "atp")
        self.assertEqual(len(draw.players), 128)
        self.assertEqual(results.champion.ids["atp"], "Z355")
        self.assertTrue(all(p.ids.get("atp") for p in draw.players))

    def test_us_open_round_losers_count_retirements(self) -> None:
        draw, matches, _ = parse_feed(load("usopen_2026_ms.json"), "atp")
        self.assertEqual(next(m for m in matches if m.round == "F").score, "6-3 7-6(2) 5-7 6-2")
        losers = draw_round_losers(draw, matches, "feed")
        self.assertEqual((len(losers["R128"]), len(losers["F"])), (64, 1))


class TennisAbstractTest(unittest.TestCase):
    def test_page_id(self) -> None:
        registry = Registry.load()
        self.assertEqual(page_id(2026, registry.get("atp", "brisbane")), "2026-0339/2026-brisbane")
        self.assertTrue(page_id(2026, registry.get("atp", "australian-open")).startswith("2026-580/"))

    def test_results_table(self) -> None:
        size, matches, players = parse_tourney((FIXTURES / "tennisabstract_2026_brisbane.html").read_text())
        self.assertEqual((size, len(matches)), (32, 31))
        results = results_from(matches, players)
        self.assertEqual((results.champion.short_name, results.runner_up.name), ("D. Medvedev", "Brandon Nakashima"))
        losers = round_losers(size, matches, players, lists_all=False)
        self.assertEqual({r: len(p) for r, p in losers.items()}, {"R32": 16, "R16": 8, "QF": 4, "SF": 2, "F": 1})
        # Finished matches only: without the last first round match the round stays open
        self.assertNotIn("R32", round_losers(size, matches[:-1], players, lists_all=False))
        # Players who start in the second round had a bye, if their number is one ATP draws use
        with_byes = [m for m in matches if m not in [m for m in matches if m.round == "R32"][:4]]
        self.assertEqual(len(round_losers(size, with_byes, players, lists_all=False)["R32"]), 12)

    def test_stat_leaders(self) -> None:
        page = (FIXTURES / "tennisabstract_2026_brisbane.html").read_text()
        _, matches, _ = parse_tourney(page)
        leaders = stat_leaders(page, matches)
        self.assertEqual((leaders["most_aces"].player.name, leaders["most_aces"].value), ("Giovanni Mpetshi Perricard", 77))
        self.assertEqual((leaders["most_double_faults"].player.name, leaders["most_double_faults"].value), ("Daniil Medvedev", 21))
        # Not before the final, and not while the table misses a match played
        self.assertEqual(stat_leaders(page, [m for m in matches if m.round != "F"]), {})
        self.assertEqual(stat_leaders(page.replace(">All main-draw players<", ">x<"), matches), {})
        # A tie has no leader
        tied = page.replace('<td class="num">77</td>', '<td class="num">65</td>', 1)
        self.assertNotIn("most_aces", stat_leaders(tied, matches))


class WtaTennisTest(unittest.TestCase):
    def setUp(self) -> None:
        self.matches = main_singles(load("wtatennis_2026_brisbane_matches.json"))
        self.stats = load("wtatennis_2026_brisbane_stats.json")

    def test_results(self) -> None:
        self.assertEqual(len(self.matches), 47)  # qualifying and doubles left out
        results = parse_results(self.matches)
        self.assertEqual((results.champion.name, results.champion.ids, results.runner_up.name), ("Aryna Sabalenka", {"wta": "320760"}, "Marta Kostyuk"))
        self.assertEqual({p.name for p in results.semifinalists}, {"Karolina Muchova", "Jessica Pegula"})

    def test_stat_leaders(self) -> None:
        leaders = wta_stat_leaders(self.matches, self.stats)
        self.assertEqual((leaders["most_aces"].player.name, leaders["most_aces"].value), ("Elena Rybakina", 28))
        self.assertEqual((leaders["most_double_faults"].player.name, leaders["most_double_faults"].value), ("Paula Badosa", 22))
        # Not while a match played has no statistics
        missing = {k: v for k, v in self.stats.items() if k != "LS001"}
        self.assertEqual(wta_stat_leaders(self.matches, missing), {})
        # A walkover is not played: it has no statistics and counts for nothing
        walkover = [dict(m, Winner="6") if m["MatchID"] == "LS001" else m for m in self.matches]
        self.assertIn("most_aces", wta_stat_leaders(walkover, missing))
        # A tie has no leader: three double faults fewer and Paula Badosa ties Linda Noskova at 19
        side, match = next((s, m) for m in self.matches for s in "ab" if m["PlayerNameLast" + s.upper()] == "Badosa" and self.stats[m["MatchID"]][0]["dblflt" + s] >= 3)
        row = self.stats[match["MatchID"]][0]
        tied = dict(self.stats, **{match["MatchID"]: [dict(row, **{"dblflt" + side: row["dblflt" + side] - 3})]})
        self.assertNotIn("most_double_faults", wta_stat_leaders(self.matches, tied))

    def test_edition(self) -> None:
        client = FixtureClient()
        source = WtaTennis(client, Registry.load())
        registry = source.registry
        fields = {o.field for o in source.edition(2026, "wta", registry.get("wta", "brisbane"))}
        self.assertEqual(fields, {"results", "most_aces", "most_double_faults"})
        self.assertEqual(len(client.requests), 1 + 47)
        # The ATP is not covered, and a tournament the WTA has no id for asks nothing
        self.assertEqual(source.edition(2026, "atp", registry.get("atp", "brisbane")), [])
        self.assertEqual(source.edition(2026, "wta", registry.get("wta", "chennai")), [])
        self.assertEqual(len(client.requests), 1 + 47)

    def test_no_statistics_before_the_final(self) -> None:
        unfinished = [dict(m, MatchState="P", Winner="") if m["RoundID"] == "F" else m for m in self.matches]
        source = WtaTennis(FixtureClient(), Registry.load())
        self.assertEqual(source.parse(unfinished, self.stats, "wta/2026/brisbane"), [])


class ScoreTest(unittest.TestCase):
    def test_scores_from_the_winner_side(self) -> None:
        self.assertEqual(parse_score("6-2 7-6 (7-1)"), "6-2 7-6(1)")
        self.assertEqual(parse_score("7-6(4) 6-7(3) 7-5"), "7-6(4) 6-7(3) 7-5")
        self.assertEqual(parse_score("6-3 2-1 RET"), "6-3 2-1")
        self.assertIsNone(parse_score("W/O"))


class RoundLosersTest(unittest.TestCase):
    def losers(self, *matches: BracketMatch) -> dict[str, list[Player]]:
        players = [Player(key="", name=n, short_name=n, country=None, ids={"x": n}) for n in "ABCD"]
        return draw_round_losers(Draw(size=4, entries=[Entry(player=pl) for pl in players]), list(matches), "x")

    def test_only_once_every_match_of_the_round_is_over(self) -> None:
        sf1 = BracketMatch(round="SF", players=("A", "B"), winner="A", completed=True)
        sf2 = BracketMatch(round="SF", players=("C", "D"), winner="D", completed=True)
        final = BracketMatch(round="F", players=("A", "D"), winner=None, completed=False)
        self.assertEqual([p.name for p in self.losers(sf1, sf2, final)["SF"]], ["B", "C"])
        self.assertNotIn("F", self.losers(sf1, sf2, final))
        self.assertEqual(self.losers(sf1, BracketMatch(round="SF", players=("C", "D"), winner=None, completed=False)), {})
        self.assertEqual(self.losers(sf1, BracketMatch(round="SF", players=("C", None), winner=None, completed=False)), {})
        self.assertEqual(draw_round_losers(None, [], "x"), {})
