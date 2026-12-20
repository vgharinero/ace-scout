"""Wikipedia, through the official MediaWiki API.

Two kinds of pages are read:

* the season page ("2026 ATP Tour"): every tournament with its week, category, surface,
  indoor/outdoor, and once played, champion, runner-up and semifinalists;
* the singles draw page of one tournament ("2026 Brisbane International – Men's singles"):
  the full bracket, with seeds and qualifiers, and links to every player's article, which is
  how players are tied to their official ATP id through Wikidata.

Content is CC BY-SA 4.0: anything derived from it must credit Wikipedia and its editors.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from ..identity import short_name
from ..models import ROUNDS, Draw, Entry, Observation, Player, Results, Tour
from ..registry import TournamentInfo
from .base import BracketMatch, Source, SourceInfo, first_round, match_observation, round_losers, round_observations, score_text, subject

API_URL = "https://en.wikipedia.org/w/api.php"
API_POLICY = "https://www.mediawiki.org/wiki/API:Etiquette"
TOUR_PAGE = {"atp": "{season} ATP Tour", "wta": "{season} WTA Tour"}

_LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
_FLAG = re.compile(r"\{\{\s*flag(?:icon|athlete)?\s*\|\s*([A-Za-z]{0,3})\s*[|}]")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

CATEGORY_LABELS = {
    "grand slam": "GS",
    "atp finals": "WC",
    "wta finals": "WC",
    "year-end championships": "WC",  # the WTA Finals on the WTA season pages
    "atp 1000": "1000",
    "atp masters 1000": "1000",
    "masters 1000": "1000",
    "wta 1000": "1000",
    "atp 500": "500",
    "wta 500": "500",
    "atp 250": "250",
    "wta 250": "250",
    "olympic games": "OS",
    "summer olympics": "OS",
    "next gen atp finals": "NG",
    "next gen finals": "NG",
}


# Categories worth tracking when the registry does not know the tournament yet
DISCOVERABLE = {"250", "500", "1000", "GS", "WC", "NG", "OS"}


def api_params(page: str) -> dict[str, Any]:
    return {"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2, "redirects": 1}


def plain(text: str) -> str:
    """Wikitext to plain text: links become their label, templates and markup disappear."""
    text = _LINK.sub(lambda m: m.group(2) or m.group(1), text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"<[^>]+>", " ", text).replace("'''", "").replace("''", "").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", text).strip()


def strip_attributes(cell: str) -> str:
    """Remove a leading ``style="..." rowspan=2 |`` attribute block from a table cell."""
    depth = 0
    for index, char in enumerate(cell):
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "|" and depth == 0:
            prefix = cell[:index]
            if "=" in prefix or not prefix.strip():
                return cell[index + 1 :]
            break
    return cell


def split_cells(row: str) -> list[str]:
    cells: list[str] = []
    for line in row.split("\n"):
        if line.startswith("!") or line.startswith("|+"):
            continue
        if line.startswith("|"):
            line = line[1:]
            cells.extend(strip_attributes(part).strip() for part in _split_top_level(line, "||"))
        elif cells:
            cells[-1] += "\n" + line
    return cells


def _split_top_level(text: str, separator: str) -> list[str]:
    parts, depth, start, index = [], 0, 0, 0
    while index < len(text):
        if text.startswith("[[", index) or text.startswith("{{", index):
            depth += 1
            index += 2
            continue
        if text.startswith("]]", index) or text.startswith("}}", index):
            depth -= 1
            index += 2
            continue
        if depth == 0 and text.startswith(separator, index):
            parts.append(text[start:index])
            index += len(separator)
            start = index
            continue
        index += 1
    parts.append(text[start:])
    return parts


def parse_player(cell: str) -> Player | None:
    """``{{flagicon|ITA}} [[Jannik Sinner]]`` -> Player(name="Jannik Sinner", country="ITA")."""
    link = _LINK.search(cell)
    if not link:
        return None
    article = link.group(1).strip()
    if re.match(r"\d{4} ", article):  # a link to a tournament, not a player
        return None
    flag = _FLAG.search(cell)
    name = re.sub(r"\s*\(.*?\)$", "", article)
    return Player(
        key="",
        name=name,
        short_name=short_name(name),
        country=flag.group(1).upper() if flag and flag.group(1) else None,
        ids={"wikipedia": article},
    )


def parse_players(cell: str) -> list[Player]:
    return [p for p in (parse_player(part) for part in _BR.split(cell)) if p]


def parse_week(cell: str, season: int) -> date | None:
    """The first date of a week cell: "5 Jan" on the ATP pages, "Jan 5" on the WTA ones.

    A two-week event lists both weeks ("Aug 31<br/>Sep 7"), and only the first counts.
    """
    text = plain(cell)
    found = []
    for pattern, day, month in ((r"(\d{1,2})\s+([A-Za-z]{3})\b", 1, 2), (r"\b([A-Za-z]{3})\s+(\d{1,2})\b", 2, 1)):
        match = next((m for m in re.finditer(pattern, text) if m.group(month).lower() in _MONTHS), None)
        if match:
            found.append((match.start(), int(match.group(day)), _MONTHS[match.group(month).lower()]))
    if not found:
        return None
    _, day, month = min(found)
    return date(season, month, day)


def parse_tournament_cell(cell: str) -> dict[str, Any] | None:
    # Finished seasons separate the lines with <br />, seasons being written with plain newlines
    lines = [line for line in re.split(r"<br\s*/?>|\n", cell, flags=re.IGNORECASE) if line.strip()]
    if len(lines) < 4:
        return None
    link = _LINK.search(lines[0])
    category_label = plain(lines[2]).casefold()
    category = CATEGORY_LABELS.get(category_label)
    if not link or category is None:
        return None

    surface_line = plain(lines[3])
    surface = next((s for s in ("Hard", "Clay", "Grass") if surface_line.lower().startswith(s.lower())), None)
    indoor = bool(re.search(r"\(i\)|indoor", surface_line, re.IGNORECASE))
    sizes = re.search(r"(\d+)S(?:/(\d+)Q)?", surface_line)
    singles_page = None
    dl2 = re.search(r"\{\{dl2\|([^|}]+)\|([^}]*)\}\}", cell)
    if dl2:
        flags = dl2.group(2)
        if re.search(r"\bMS=1", flags):
            singles_page = f"{dl2.group(1).strip()} – Men's singles"
        elif re.search(r"\bWS=1", flags):
            singles_page = f"{dl2.group(1).strip()} – Women's singles"
        elif re.search(r"\bS=1", flags):
            singles_page = f"{dl2.group(1).strip()} – Singles"

    location = plain(lines[1])
    return {
        "edition": link.group(1).strip(),
        "name": (link.group(2) or link.group(1)).strip(),
        "city": location.rsplit(",", 1)[0].strip() if "," in location else location,
        "country": location.rsplit(",", 1)[1].strip() if "," in location else "",
        "category": category,
        "surface": surface,
        "indoor": indoor,
        "draw_size": int(sizes.group(1)) if sizes else None,
        "qualifying_size": int(sizes.group(2)) if sizes and sizes.group(2) else None,
        "singles_page": singles_page,
    }


def parse_season(wikitext: str, season: int) -> list[dict[str, Any]]:
    """Every tournament in the schedule tables of a season page, with its singles results."""
    start = wikitext.find("==Schedule==")
    if start < 0:
        start = wikitext.find("== Schedule ==")
    end = re.search(r"\n==[^=]", wikitext[start + 12 :])
    section = wikitext[start : start + 12 + end.start()] if end else wikitext[start:]

    tournaments: list[dict[str, Any]] = []
    week: date | None = None
    for row in re.split(r"\n\|-[^\n]*", section):
        cells = split_cells(row)
        for index, cell in enumerate(cells):
            maybe_week = parse_week(cell, season) if index == 0 and len(plain(cell)) <= 20 else None
            if maybe_week:
                # A season can open in the last days of the previous year (WTA 2026: Dec 29)
                week = maybe_week.replace(year=season - 1) if week is None and maybe_week.month == 12 else maybe_week
                continue
            info = parse_tournament_cell(cell)
            if info is None:
                continue
            rest = cells[index + 1 :]
            info["week"] = week
            champion = parse_player(rest[0]) if len(rest) > 0 else None
            runner_up = parse_player(rest[1]) if len(rest) > 1 else None
            semifinalists = parse_players(rest[2]) if len(rest) > 2 else []
            if champion and runner_up and len(semifinalists) == 2:
                info["results"] = Results(champion=champion, runner_up=runner_up, semifinalists=(semifinalists[0], semifinalists[1]))
            tournaments.append(info)
            break
    return tournaments


_TEAM = re.compile(r"\|\s*RD(\d+)-team(\d+)\s*=([^\n]*)")
_SEED = re.compile(r"\|\s*RD(\d+)-seed(\d+)\s*=([^\n]*)")
_RR_TEAM = re.compile(r"\|\s*team-(\d+)\s*=([^\n]*)")
_RR_SEED = re.compile(r"\|\s*seed-(\d+)\s*=([^\n|]*)")
_ROUND_LABEL = re.compile(r"\|\s*RD(\d+)\s*=\s*([^\n|]+)")


def _brackets(wikitext: str, kind: str = "Bracket") -> list[str]:
    """Top-level ``{{NTeamBracket...}}`` (or ``{{NTeamRR...}}``) templates of a draw page."""
    blocks, index = [], 0
    while (start := wikitext.find("{{", index)) >= 0:
        depth, cursor = 0, start
        while cursor < len(wikitext):
            if wikitext.startswith("{{", cursor):
                depth += 1
                cursor += 2
            elif wikitext.startswith("}}", cursor):
                depth -= 1
                cursor += 2
                if depth == 0:
                    break
            else:
                cursor += 1
        block = wikitext[start:cursor]
        if re.match(r"\{\{\s*\d+Team" + kind, block):
            blocks.append(block)
        index = cursor
    return blocks


def parse_draw_page(wikitext: str) -> tuple[Draw | None, Results | None]:
    # Some pages include the qualifying draw after the main draw: ignore it
    qualifying = re.search(r"^==+\s*Qualif", wikitext, re.MULTILINE)
    if qualifying:
        wikitext = wikitext[: qualifying.start()]
    entries: list[Entry] = []
    finals: dict[str, list[tuple[Player | None, bool]]] = {}

    for block in _brackets(wikitext):
        labels = {int(n): plain(label).casefold() for n, label in _ROUND_LABEL.findall(block)}
        seeds = {(int(r), int(t)): plain(s) for r, t, s in _SEED.findall(block)}
        first_round: set[str] = set()
        # Results come from the bracket that contains the final (halves also have a "Semifinals" column)
        finals_block = "final" in labels.values()
        for rnd, team, value in _TEAM.findall(block):
            rnd, team = int(rnd), int(team)
            label = labels.get(rnd, "")
            player = parse_player(value)
            won = value.strip().startswith("'''") or "'''[[" in value
            seed = seeds.get((rnd, team)) or None
            if finals_block and label in ("semifinals", "final"):
                finals.setdefault(label, []).append((player, won))
            if label == "first round":
                text = plain(value).casefold()
                if player:
                    first_round.add(player.ids["wikipedia"])
                    entries.append(Entry(player=player, seed=seed))
                elif "bye" in text:
                    entries.append(Entry(player=None, placeholder="bye"))
                elif "qualifier" in text or seed == "Q":
                    entries.append(Entry(player=None, seed="Q", placeholder="qualifier"))
                else:
                    entries.append(Entry(player=None, placeholder="tbd"))
            elif label == "second round" and player and first_round and player.ids["wikipedia"] not in first_round:
                # "-Byes" brackets omit the first round slot of seeds with a bye
                first_round.add(player.ids["wikipedia"])
                entries.append(Entry(player=player, seed=seed))
                entries.append(Entry(player=None, placeholder="bye"))

    if not entries:
        # Round robin events (ATP Finals, Next Gen Finals): the players are in the group tables
        for block in _brackets(wikitext, kind="RR"):
            seeds = {int(t): plain(v) for t, v in _RR_SEED.findall(block)}
            for team, value in _RR_TEAM.findall(block):
                player = parse_player(value)
                if player:
                    entries.append(Entry(player=player, seed=seeds.get(int(team)) or None))

    draw = Draw(size=len(entries), entries=entries) if any(e.player for e in entries) else None

    results = None
    final = finals.get("final", [])
    semis = finals.get("semifinals", [])
    champion = next((p for p, won in final if won and p), None)
    runner_up = next((p for p, won in final if not won and p), None)
    losers = [p for p, won in semis if not won and p]
    if champion and runner_up and len(losers) == 2:
        results = Results(champion=champion, runner_up=runner_up, semifinalists=(losers[0], losers[1]))
    return draw, results


_ROUND_ORDINALS = {"first round": 1, "second round": 2, "third round": 3, "fourth round": 4}
_FIXED_ROUNDS = {"quarterfinals": "QF", "semifinals": "SF", "final": "F"}


_SCORE = re.compile(r"\|\s*RD(\d+)-score(\d+)-(\d+)\s*=([^\n]*)")
_GAMES = re.compile(r"^(\d+)(?:<sup>(\d+)</sup>)?")


def _games(value: str) -> tuple[int, int | None] | None:
    found = _GAMES.match(value.replace("\'\'\'", "").strip())
    return (int(found.group(1)), int(found.group(2)) if found.group(2) else None) if found else None


def parse_bracket(wikitext: str, size: int) -> tuple[list[BracketMatch], dict[str, Player]]:
    """Every main draw match of the brackets, keyed by Wikipedia article, with winners (in bold)
    and scores.

    The bracket templates of a draw page repeat some rounds (a half's last column is also in the
    "Finals" bracket), so each pair is kept once. Byes, and the slots that "-Byes" brackets leave
    out, are not matches. A pair still waiting for a player is kept, unplayed, so that its round
    stays open.
    """
    qualifying = re.search(r"^==+\s*Qualif", wikitext, re.MULTILINE)
    if qualifying:
        wikitext = wikitext[: qualifying.start()]
    first = first_round(size)
    if first is None:
        return [], {}
    offset = ROUNDS.index(first)
    matches: dict[tuple[str, frozenset[str | None]], BracketMatch] = {}
    players: dict[str, Player] = {}
    for block in _brackets(wikitext):
        labels = {int(n): plain(label).casefold() for n, label in _ROUND_LABEL.findall(block)}
        slots: dict[int, dict[int, str]] = {}
        for rnd, team, value in _TEAM.findall(block):
            slots.setdefault(int(rnd), {})[int(team)] = value
        scores: dict[tuple[int, int], dict[int, str]] = {}
        for rnd, team, number, value in _SCORE.findall(block):
            scores.setdefault((int(rnd), int(team)), {})[int(number)] = value
        for rnd, teams in slots.items():
            label = labels.get(rnd, "")
            name = _FIXED_ROUNDS.get(label) or (ROUNDS[offset + _ROUND_ORDINALS[label] - 1] if label in _ROUND_ORDINALS else None)
            if name is None:
                continue
            for odd in range(1, max(teams) + 1, 2):
                pair = [teams.get(odd), teams.get(odd + 1)]
                if pair == [None, None] or any(v is not None and "bye" in plain(v).casefold() for v in pair):
                    continue
                if None in pair and name == first:
                    continue  # "-Byes" brackets leave out the first round slot of seeds with a bye
                found = [parse_player(v) if v is not None else None for v in pair]
                ids = [p.ids["wikipedia"] if p else None for p in found]
                for player in found:
                    if player:
                        players.setdefault(player.ids["wikipedia"], player)
                won = [v is not None and (v.strip().startswith("\'\'\'") or "\'\'\'[[" in v) for v in pair]
                winner = ids[won.index(True)] if None not in found and won.count(True) == 1 else None
                score = None
                if winner:
                    w, lo = (odd, odd + 1) if winner == ids[0] else (odd + 1, odd)
                    sets = []
                    for number in sorted(scores.get((rnd, w), {})):
                        a, b = _games(scores[(rnd, w)][number]), _games(scores.get((rnd, lo), {}).get(number, ""))
                        if a and b:
                            breaks = [x for x in (a[1], b[1]) if x is not None]
                            sets.append((a[0], b[0], min(breaks) if breaks else None))
                    score = score_text(sets)
                key = (name, frozenset(ids))
                known = matches.get(key)
                if known is None or (winner and not known.completed):
                    matches[key] = BracketMatch(round=name, players=(ids[0], ids[1]), winner=winner, completed=winner is not None, score=score)
    return list(matches.values()), players


class Wikipedia(Source):
    info = SourceInfo(
        name="wikipedia",
        title="Wikipedia (MediaWiki API)",
        homepage="https://en.wikipedia.org/",
        license="CC BY-SA 4.0. Credit Wikipedia and its editors when you reuse derived data.",
        notes="Season calendar with category, surface and results; singles draw pages with seeds.",
        fields=("name", "category", "surface", "indoor", "week", "qualifying_size", "draw", "results", "round_losers", "matches"),
    )

    def _page(self, title: str, ttl: float) -> str | None:
        data = self.client.get_json(API_URL, api_params(title), ttl=ttl, api_policy=API_POLICY)
        if "error" in data:
            return None
        return data["parse"]["wikitext"]

    def season_rows(self, season: int, tour: Tour) -> list[dict[str, Any]]:
        wikitext = self._page(TOUR_PAGE[tour].format(season=season), ttl=6 * 3600)
        return parse_season(wikitext, season) if wikitext else []

    def season(self, season: int, tour: Tour) -> list[Observation]:
        observations: list[Observation] = []
        for row in self.season_rows(season, tour):
            tournament = self._match(tour, row)
            if tournament is None:
                continue
            subj = subject(tour, season, tournament.key)
            url = f"https://en.wikipedia.org/wiki/{row['edition'].replace(' ', '_')}"
            for field in ("name", "category", "surface", "indoor", "week", "qualifying_size", "results"):
                if row.get(field) is not None:
                    observations.append(Observation(subject=subj, field=field, value=row[field], source=self.name, url=url))
        return observations

    def edition(self, season: int, tour: Tour, tournament: TournamentInfo) -> list[Observation]:
        row = next((r for r in self.season_rows(season, tour) if self._match(tour, r) == tournament), None)
        wikitext = page = None
        for page in self._draw_pages(season, tour, tournament, row):
            wikitext = self._page(page, ttl=1800)
            if wikitext:
                break
        if not wikitext or page is None:
            return []
        draw, results = parse_draw_page(wikitext)
        url = f"https://en.wikipedia.org/wiki/{page.replace(' ', '_')}"
        subj = subject(tour, season, tournament.key)
        matches, players = parse_bracket(wikitext, draw.size) if draw else ([], {})
        return (
            [
                Observation(subject=subj, field=field, value=value, source=self.name, url=url)
                for field, value in (("draw", draw), ("results", results))
                if value is not None
            ]
            + round_observations(subj, self.name, url, round_losers(draw.size, matches, players) if draw else {})
            + match_observation(subj, self.name, url, matches, players)
        )

    @staticmethod
    def _draw_pages(season: int, tour: Tour, tournament: TournamentInfo, row: dict[str, Any] | None) -> list[str]:
        """Candidate titles of the singles draw page, best first.

        The season table links the draw page once it exists. Until then, or when the table is
        not filled in yet, the title follows the usual naming of the edition page. The Next Gen
        ATP Finals are a singles event with no page of their own for it: the draw is on the
        edition page.
        """
        if row and row.get("singles_page"):
            return [row["singles_page"]]
        edition = row["edition"] if row else f"{season} {tournament.ids.get('wikipedia') or tournament.name}"
        event = "Men's singles" if tour == "atp" else "Women's singles"
        pages = [f"{edition} – {event}", f"{edition} – Singles"]
        return [*pages, edition] if tournament.category == "NG" else pages

    def _match(self, tour: Tour, row: dict[str, Any]) -> TournamentInfo | None:
        edition = re.sub(r"^\d{4}\s+", "", row["edition"])
        found = self.registry.find(tour, wikipedia=edition, city=row["city"], category=row["category"])
        if found or row["category"] not in DISCOVERABLE:
            return found
        return self.registry._discover(
            tour,
            name=row["name"],
            city=row["city"],
            country=row["country"],
            category=row["category"],
            surface=row["surface"],
            indoor=row["indoor"],
            wikipedia=edition,
        )
