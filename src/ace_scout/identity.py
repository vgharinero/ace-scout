"""Player identity across sources.

Sources spell players differently: ESPN writes "T. Machac", Wikipedia "Tomáš Macháč", the
US Open feed "T. Machac" with an ATP id. To compare what they say, every name is reduced to a
*name key* (first initial plus surname, without accents or punctuation), and players are merged
under a canonical key, preferring the official ATP id when any source provides it.
"""

from __future__ import annotations

import re
import unicodedata

from .models import TOURS, Player

def strip_accents(text: str) -> str:
    text = text.replace("ø", "o").replace("Ø", "O").replace("đ", "d").replace("Đ", "D").replace("ł", "l")
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


def name_key(name: str) -> str:
    """``"Tomáš Macháč"``, ``"T. Machac"`` and ``"T Machac"`` all become ``"t machac"``."""
    name = re.sub(r"\(.*?\)", " ", name)  # "(tennis)" disambiguators
    name = strip_accents(name).lower().replace("-", " ")
    name = re.sub(r"[^a-z\s.]", "", name).replace(".", " ")
    parts = name.split()
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0][0]} {' '.join(parts[1:])}"


def name_tokens(name: str) -> list[str]:
    name = re.sub(r"\(.*?\)", " ", name)
    name = strip_accents(name).lower().replace("-", " ").replace(".", " ")
    return re.sub(r"[^a-z\s]", "", name).split()


# German umlauts are written without their dots ("Muller") or spelled out ("Mueller")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


def same_name(a: str, b: str) -> bool:
    """Whether two spellings refer to the same player.

    Same surname plus same first initial ("C. Wong" / "Coleman Wong"), or one name contained in
    the other ("Coleman Wong" / "Chak Lam Coleman Wong"), or a second family name dropped
    ("Daniel Merida Aguilar" / "Daniel Merida"), or the same names in another order
    ("Shang Juncheng" / "Juncheng Shang"). Umlauts match both "u" and "ue" ("Schwärzler" /
    "Schwaerzler").
    """
    if _same_name(a, b):
        return True
    spelled_a, spelled_b = a.translate(_UMLAUTS), b.translate(_UMLAUTS)
    return (spelled_a, spelled_b) != (a, b) and _same_name(spelled_a, spelled_b)


def _same_name(a: str, b: str) -> bool:
    left, right = name_tokens(a), name_tokens(b)
    if not left or not right:
        return False
    if left == right or set(left) == set(right):
        return True
    # Same letters, split or ordered differently: "SoonWoo Kwon" / "Kwon Soon-woo"
    joined = "".join(left)
    if any(joined == "".join(right[i:] + right[:i]) for i in range(len(right))):
        return True
    # A second family name dropped: "Daniel Merida Aguilar" / "Daniel Merida"
    shorter, longer = sorted((left, right), key=len)
    if len(shorter) >= 2 and all(len(token) > 1 for token in shorter) and longer[: len(shorter)] == shorter:
        return True
    if left[-1] != right[-1]:
        return False
    full_left = [t for t in left if len(t) > 1]
    full_right = [t for t in right if len(t) > 1]
    if len(full_left) > 1 and len(full_right) > 1 and (set(full_left) <= set(full_right) or set(full_right) <= set(full_left)):
        return True
    return left[0][0] == right[0][0]


def short_name(full_name: str) -> str:
    """``"Alejandro Davidovich Fokina"`` -> ``"A. Davidovich Fokina"`` (the format Ace Masters uses)."""
    full_name = re.sub(r"\s*\(.*?\)", "", full_name).strip()
    first, _, rest = full_name.partition(" ")
    if not rest:
        return full_name
    return f"{first[0]}. {rest}"


def canonical_key(player: Player) -> str:
    """``atp:S0AG`` or ``wta:320760`` from the official id, else a key from the name."""
    for tour in TOURS:
        if player.ids.get(tour):
            return f"{tour}:{player.ids[tour].upper()}"
    return f"name:{name_key(player.name).replace(' ', '-')}"


class PlayerIndex:
    """Merges players reported by different sources into one identity per person."""

    def __init__(self) -> None:
        self._by_token: dict[str, list[Player]] = {}
        self._by_id: dict[tuple[str, str], Player] = {}
        self._short_priority: dict[int, int] = {}

    @staticmethod
    def _priority(player: Player) -> int:
        # Short names as official feeds and ESPN write them ("T. Machac") win over derived ones
        return 2 if "feed" in player.ids else 1 if "espn" in player.ids else 0

    def resolve(self, player: Player) -> Player:
        """Return the canonical player for ``player``, merging ids and filling missing details."""
        known = self._find(player)
        if known is None:
            player.key = canonical_key(player)
            self._short_priority[id(player)] = self._priority(player)
            self._remember(player)
            return player

        if self._priority(player) > self._short_priority.get(id(known), -1):
            known.short_name = player.short_name
            self._short_priority[id(known)] = self._priority(player)

        for source, value in player.ids.items():
            known.ids.setdefault(source, value)
        if not known.country and player.country:
            known.country = player.country
        # Prefer names with accents and full first names, which are the most informative
        if len(player.name) > len(known.name) or (player.name != strip_accents(player.name) and known.name == strip_accents(known.name)):
            known.name = player.name
        known.key = canonical_key(known)
        self._remember(known)
        return known

    def _find(self, player: Player) -> Player | None:
        for source, value in player.ids.items():
            if (source, value) in self._by_id:
                return self._by_id[(source, value)]
        candidates: list[Player] = []
        for token in name_tokens(player.name):  # any token: name order varies ("Tseng Chun-hsin")
            candidates += [known for known in self._by_token.get(token, []) if known not in candidates]
        for known in candidates:
            compatible = not player.country or not known.country or player.country == known.country
            if compatible and same_name(known.name, player.name):
                return known
        return None

    def _remember(self, player: Player) -> None:
        for source, value in player.ids.items():
            self._by_id[(source, value)] = player
        for token in name_tokens(player.name):
            bucket = self._by_token.setdefault(token, [])
            if player not in bucket:
                bucket.append(player)
