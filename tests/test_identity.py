import unittest

from ace_scout.identity import PlayerIndex, canonical_key, name_key, same_name, short_name
from ace_scout.models import Player


def player(name: str, country: str | None = None, **ids: str) -> Player:
    return Player(key="", name=name, short_name=short_name(name), country=country, ids=dict(ids))


class NamesTest(unittest.TestCase):
    def test_short_name(self) -> None:
        self.assertEqual(short_name("Alejandro Davidovich Fokina"), "A. Davidovich Fokina")
        self.assertEqual(short_name("Jannik Sinner"), "J. Sinner")

    def test_accents_and_case_do_not_matter(self) -> None:
        self.assertEqual(name_key("Jiří Lehečka"), name_key("Jiri Lehecka"))
        self.assertTrue(same_name("Tomáš Macháč", "Tomas Machac"))

    def test_umlauts_spelled_out(self) -> None:
        # Wikipedia and ESPN for the 2026 Next Gen ATP Finals
        self.assertTrue(same_name("Joel Schwärzler", "Joel Josef Schwaerzler"))
        self.assertTrue(same_name("Alexandre Müller", "Alexandre Muller"))

    def test_middle_names_and_order(self) -> None:
        self.assertTrue(same_name("Chak Lam Coleman Wong", "Coleman Wong"))
        self.assertTrue(same_name("Tseng Chun-hsin", "Chun-Hsin Tseng"))
        self.assertTrue(same_name("SoonWoo Kwon", "Kwon Soon-woo"))
        self.assertTrue(same_name("Daniel Merida Aguilar", "Daniel Merida"))

    def test_different_players(self) -> None:
        self.assertFalse(same_name("Francisco Cerundolo", "Juan Manuel Cerundolo"))
        self.assertFalse(same_name("Alexander Zverev", "Mischa Zverev"))


class PlayerIndexTest(unittest.TestCase):
    def test_merges_sources_and_prefers_official_id(self) -> None:
        index = PlayerIndex()
        index.resolve(player("Jiří Lehečka", "CZE", wikipedia="Jiří Lehečka", atp="L0BV"))
        merged = index.resolve(player("Jiri Lehecka", "CZE", espn="11745"))
        self.assertEqual(merged.ids, {"wikipedia": "Jiří Lehečka", "atp": "L0BV", "espn": "11745"})
        self.assertEqual(merged.name, "Jiří Lehečka")
        self.assertEqual(canonical_key(merged), "atp:L0BV")

    def test_country_keeps_namesakes_apart(self) -> None:
        index = PlayerIndex()
        a = index.resolve(player("Daniel Vallejo", "PAR"))
        b = index.resolve(player("Daniel Vallejo", "ESP"))
        self.assertIsNot(a, b)

    def test_key_without_official_id(self) -> None:
        self.assertEqual(canonical_key(player("Novak Djokovic")), "name:n-djokovic")
        self.assertEqual(canonical_key(player("Aryna Sabalenka", wta="320760")), "wta:320760")
