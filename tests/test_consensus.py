import unittest

from ace_scout.consensus import resolve
from ace_scout.models import Draw, Entry, Observation, Player, Results


def obs(field: str, value: object, source: str) -> Observation:
    return Observation(subject="atp/2026/test", field=field, value=value, source=source)


def p(name: str) -> Player:
    return Player(key="", name=name, short_name=name, country=None, ids={})


class ConsensusTest(unittest.TestCase):
    def test_weak_single_source_is_provisional(self) -> None:
        fact = resolve("surface", [obs("surface", "Clay", "registry")])
        self.assertEqual((fact.value, fact.status), ("Clay", "provisional"))

    def test_authoritative_source_confirms_alone(self) -> None:
        fact = resolve("starts_at", [obs("starts_at", "2026-06-29T10:05Z", "espn")])
        self.assertEqual(fact.status, "confirmed")

    def test_agreement_confirms(self) -> None:
        fact = resolve("surface", [obs("surface", "Clay", "wikipedia"), obs("surface", "Clay", "registry")])
        self.assertEqual((fact.value, fact.status), ("Clay", "confirmed"))
        self.assertEqual(sorted(fact.sources), ["registry", "wikipedia"])

    def test_close_disagreement_is_disputed(self) -> None:
        fact = resolve("category", [obs("category", "500", "wikipedia"), obs("category", "250", "registry")])
        self.assertEqual(fact.value, "500")  # heavier source wins
        self.assertEqual(fact.status, "disputed")
        self.assertEqual(fact.dissent, {"registry": "250"})

    def test_no_observation_is_unknown(self) -> None:
        self.assertEqual(resolve("draw", []).status, "unknown")

    def test_results_ignore_semifinal_order_and_name_variants(self) -> None:
        a = Results(champion=p("Tomáš Macháč"), runner_up=p("Taylor Fritz"), semifinalists=(p("A"), p("B")))
        b = Results(champion=p("Tomas Machac"), runner_up=p("Taylor Fritz"), semifinalists=(p("B"), p("A")))
        fact = resolve("results", [obs("results", a, "espn"), obs("results", b, "wikipedia")])
        self.assertEqual(fact.status, "confirmed")

    def test_draws_agree_on_overlap_and_the_most_complete_wins(self) -> None:
        names = [f"Player {chr(65 + i)} Example{i}" for i in range(32)]
        full = Draw(size=32, entries=[Entry(player=p(n)) for n in names])
        pending = Draw(size=32, entries=[Entry(player=p(n)) for n in names[:28]] + [Entry(player=None, seed="Q", placeholder="qualifier")] * 4)
        fact = resolve("draw", [obs("draw", pending, "wikipedia"), obs("draw", full, "espn")])
        self.assertEqual(fact.status, "confirmed")
        self.assertEqual(len(fact.value.players), 32)

    def test_first_round_losers_agree_only_when_whole(self) -> None:
        wiki = [p("Tomáš Macháč"), p("Aleksandar Vukic")]
        espn = [p("Aleksandar Vukic"), p("Tomas Machac")]
        self.assertEqual(resolve("first_round_losers", [obs("first_round_losers", wiki, "wikipedia"), obs("first_round_losers", espn, "espn")]).status, "confirmed")
        partial = [p("Aleksandar Vukic")]
        fact = resolve("first_round_losers", [obs("first_round_losers", wiki, "wikipedia"), obs("first_round_losers", partial, "espn")])
        self.assertNotEqual(fact.status, "confirmed")
