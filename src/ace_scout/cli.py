"""Command line interface: ``ace-scout --help``.

The commands, their flags and the JSON and CSV formats are stable (see the README, "Stability");
the tables are for people and can change in any release.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn
from zoneinfo import ZoneInfo

from . import __version__
from .consensus import weight
from .http import HttpClient, default_cache_dir
from .models import ROUNDS, TOURS, Draw, Player, Results, StatLeader, to_jsonable
from .scout import SOURCE_NAMES, SOURCES, Edition, Scout
from .sinks import firestore
from .sinks.json_sink import calendar_csv, draw_csv, draw_dict, edition_dict, match_dict

STATUS_MARK = {"confirmed": "✓", "provisional": "~", "disputed": "!", "unknown": "?"}

# Colours for terminals. Applied to finished lines, so table alignment is never affected.
_STYLES = [
    (re.compile(r"^[a-z_]+: (?=[✓~!?] )", re.M), "1"),
    (re.compile(r"✓ confirmed|\bagrees\b"), "32"),
    (re.compile(r"~ provisional|\bestimate\b"), "33"),
    (re.compile(r"! disputed|\bdiffers\b|^unavailable sources:", re.M), "31"),
    (re.compile(r"\? unknown"), "2"),
    (re.compile(r"^-[- ]+$", re.M), "2"),
    (re.compile(r"https?://\S+"), "2;4"),
    (re.compile(r"\batp:[A-Z0-9]{4}\b"), "36"),
]


def use_colour(stream: io.TextIOBase) -> bool:
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return bool(os.environ.get("FORCE_COLOR")) or stream.isatty()


def paint(text: str) -> str:
    for pattern, code in _STYLES:
        text = pattern.sub(lambda m, code=code: f"\033[{code}m{m.group(0)}\033[0m", text)
    return text


class _Painter(io.TextIOBase):
    def __init__(self, stream: io.TextIOBase) -> None:
        self.stream = stream

    def write(self, text: str) -> int:
        self.stream.write(paint(text))
        return len(text)

    def flush(self) -> None:
        self.stream.flush()


def _table(rows: list[list[str]], headers: list[str]) -> str:
    widths = [max(len(str(x)) for x in column) for column in zip(headers, *rows, strict=False)]
    line = lambda cells: "  ".join(str(c).ljust(w) for c, w in zip(cells, widths, strict=False)).rstrip()  # noqa: E731
    return "\n".join([line(headers), line(["-" * w for w in widths]), *(line(r) for r in rows)])


def _local(edition: Edition, moment: datetime | None, fmt: str = "%a %d %b %H:%M") -> str:
    if moment is None:
        return "-"
    return moment.astimezone(ZoneInfo(edition.tournament.timezone)).strftime(fmt)


def _fail(message: str) -> NoReturn:
    """Stop with a message for the user, without a traceback."""
    raise SystemExit(f"ace-scout: error: {message}")


def _warn_unavailable(errors: dict[str, str]) -> None:
    if errors:
        print("unavailable sources: " + "; ".join(f"{k}: {v}" for k, v in errors.items()), file=sys.stderr)


def _emit(data: Any) -> None:
    print(json.dumps(to_jsonable(data), indent=2, ensure_ascii=False))


def _scout(args: argparse.Namespace) -> Scout:
    client = HttpClient(cache_dir=None if args.no_cache else (Path(args.cache_dir) if args.cache_dir else default_cache_dir()), offline=args.offline)
    if args.user_agent:
        client.user_agent = args.user_agent
    return Scout(client=client, disabled=tuple(args.disable or ()))


def _calendar(scout: Scout, args: argparse.Namespace) -> list[Edition]:
    editions, errors = scout._calendar(args.season, args.tour)
    _warn_unavailable(errors)
    if not editions:
        _fail(f"no {args.tour.upper()} tournaments found for {args.season}" + ("; see the unavailable sources above" if errors else ""))
    return editions


def _edition(args: argparse.Namespace) -> Edition:
    scout = _scout(args)
    try:
        return scout.edition(args.key, args.season, args.tour)
    except KeyError as error:
        if scout.registry.get(args.tour, args.key) is not None:
            raise  # not an unknown key: a bug, worth its traceback
        _fail(f"unknown {args.tour.upper()} tournament {args.key!r}: `ace-scout calendar --tour {args.tour} --season {args.season}` lists them")


# -- commands -----------------------------------------------------------------------------------


def cmd_calendar(args: argparse.Namespace) -> None:
    editions = _calendar(_scout(args), args)
    if args.format == "json":
        return _emit([edition_dict(e, with_draw=False) for e in editions])
    if args.format == "csv":
        return print(calendar_csv(editions), end="")
    rows = []
    for e in editions:
        champion = e.results.champion.short_name if e.results else ""
        key = e.key if e.tournament.registered else e.key + " *"
        rows.append([_local(e, e.starts_at, "%d %b"), key, e["name"] or e.tournament.name, e["category"] or "", e["surface"] or "", e.phase(), champion])
    print(_table(rows, ["start", "key", "name", "cat", "surface", "phase", "champion"]))
    _warn_discovered(editions)


def _warn_discovered(editions: list[Edition]) -> None:
    discovered = [e.key for e in editions if not e.tournament.registered]
    if discovered:
        print(
            f"\n* not in the registry yet: {', '.join(discovered)}. Their timezone is unknown, so estimated"
            " times are early. Run scripts/build_registry.py or open an issue.",
            file=sys.stderr,
        )


def cmd_show(args: argparse.Namespace) -> None:
    edition = _edition(args)
    if args.format == "json":
        return _emit(edition_dict(edition))
    t = edition.tournament
    print(f"{edition['name'] or t.name} {edition.season} · {t.city}, {t.country}")
    print(f"phase: {edition.phase()} · draw: {edition.draw_state}")
    closes = edition.facts["starts_at"]
    print(f"voting closes: {_local(edition, closes.value)} local ({closes.status}, {', '.join(closes.sources) or '-'})\n")
    rows = []
    for name in ("category", "surface", "indoor", "starts_at", "ends_at", "draw", "results", "first_round_losers", "most_aces", "most_double_faults"):
        fact = edition.facts[name]
        rows.append([name, STATUS_MARK[fact.status] + " " + fact.status, _summary(fact.value), ", ".join(fact.sources), ", ".join(sorted(fact.dissent))])
    headers = ["field", "status", "value", "sources", "disagreeing"]
    if not any(row[-1] for row in rows):
        headers, rows = headers[:-1], [row[:-1] for row in rows]  # nobody disagrees: no empty column
    print(_table(rows, headers))
    if edition.errors:
        print("\nunavailable sources: " + "; ".join(f"{k}: {v}" for k, v in edition.errors.items()))


def cmd_draw(args: argparse.Namespace) -> None:
    edition = _edition(args)
    _warn_unavailable(edition.errors)
    if args.format == "json":
        return _emit(draw_dict(edition))
    if args.format == "csv":
        return print(draw_csv(edition), end="")
    if not edition.draw:
        return print(f"No main draw yet for {edition.key} {edition.season}.")
    exits = edition.exits
    rows = [
        [
            str(i),
            e.seed or "",
            e.player.short_name if e.player else f"({e.placeholder})",
            (e.player.country or "") if e.player else "",
            exits.get(e.player.key, "") if e.player else "",
            e.player.key if e.player else "",
        ]
        for i, e in enumerate(edition.draw.entries, start=1)
        if e.placeholder != "bye"
    ]
    print(_table(rows, ["#", "seed", "player", "ctry", "out", "id"]))


def cmd_matches(args: argparse.Namespace) -> None:
    edition = _edition(args)
    _warn_unavailable(edition.errors)
    matches = [m for m in edition.matches if not args.round or m.round == args.round]
    if args.format == "json":
        return _emit([match_dict(m) for m in matches])
    if not matches:
        return print(f"No main draw matches yet for {edition.key} {edition.season}.")
    rows = []
    for m in matches:
        a, b = m.players
        rows.append([
            m.round,
            _local(edition, m.scheduled_at),
            a.short_name,
            "d." if m.winner else "vs",
            b.short_name,
            m.score or "",
            STATUS_MARK[m.status] + " " + m.status if m.winner else "",
            ", ".join(m.sources),
        ])
    print(_table(rows, ["rd", "local time", "player", "", "player", "score", "winner", "sources"]))


def cmd_explain(args: argparse.Namespace) -> None:
    edition = _edition(args)
    fields = [args.field] if args.field else ["category", "surface", "starts_at", "draw", "results", "first_round_losers", "most_aces", "most_double_faults"]
    for name in fields:
        fact = edition.facts.get(name)
        if fact is None:
            _fail(f"unknown field {name!r}: choose from {', '.join(sorted(edition.facts))}")
        print(f"{name}: {STATUS_MARK[fact.status]} {fact.status} → {_summary(fact.value)}")
        observations = edition.explain(name)
        if name == "starts_at" and "estimate" in fact.sources:
            observations += edition.explain("first_day")
        width = max((len(o.source) for o in observations), default=10)
        for obs in sorted(observations, key=lambda o: -weight(o.source, o.field)):
            agrees = "agrees" if obs.source in fact.sources else "differs"
            value = _summary(obs.value) + (" (first main draw day)" if obs.field == "first_day" else "")
            print(f"   {obs.source:{width}} weight {weight(obs.source, obs.field):.1f}  {agrees:7}  {value}")
            if obs.url:
                print(f"   {'':{width}} {obs.url}")
        if "estimate" in fact.sources:
            print("   estimate   no order of play yet: local midnight of the first main draw day (or the day before the tournament week)")
        print()


def cmd_sources(args: argparse.Namespace) -> None:
    for cls in SOURCES.values():
        info = cls.info
        print(f"{info.name} · {info.title}\n   {info.notes}\n   fields: {', '.join(info.fields)}\n   {info.license}\n   {info.homepage}\n")
    print("wikidata · Wikidata Query Service\n   Official ATP/WTA player ids for players linked from Wikipedia draws.\n   CC0\n   https://www.wikidata.org/\n")


def cmd_sync(args: argparse.Namespace) -> None:
    if args.sink == "firestore" and args.tour != "atp":
        _fail("the Firestore sink writes the schema of Ace Masters, an ATP game: use --tour atp")
    # Paths first: a mistake there should not wait for the sources
    if args.report and not Path(args.report).resolve().parent.is_dir():
        _fail(f"no such directory for the report: {Path(args.report).parent}")
    if args.sink == "json":
        Path(args.out).mkdir(parents=True, exist_ok=True)
    scout = _scout(args)
    now = datetime.now(UTC)
    calendar = _calendar(scout, args)
    # Tournaments around now get the detailed, multi-source treatment; the rest stay at calendar level
    editions: list[Edition] = []
    detailed: set[str] = set()
    for edition in calendar:
        start, end = edition.starts_at, edition.ends_at or edition.starts_at
        around_now = start is not None and start - timedelta(days=args.days_before) <= now <= end + timedelta(days=args.days_after)
        if args.all or around_now:
            edition = scout.edition(edition.key, args.season, args.tour)
            detailed.add(edition.key)
            unavailable = {name: f"{message} ({edition.key})" for name, message in edition.errors.items() if name not in calendar[0].errors}
            if unavailable:
                _warn_unavailable(unavailable)
        editions.append(edition)

    # The report: one entry per tournament written. Ace Masters reads id, season, detailed and
    # results of the Firestore one to decide what to score.
    by_key = {e.key: e for e in editions}
    if args.sink == "firestore":
        written = firestore.write(editions, dry_run=args.dry_run)
        report = [
            {
                **_report_entry(by_key[w["document"]["code_name"]], detailed, now),
                "id": w["document"]["id"],
                "players": "players" in w["document"],
                "results": "results" in w["document"],
            }
            for w in written
        ]
        verb = "Would write" if args.dry_run else "Wrote"
        print(f"{verb} {len(written)} documents ({sum(r['players'] for r in report)} with players, {sum(r['results'] for r in report)} with results)", file=sys.stderr)
        if args.dry_run:
            _emit(written)
    else:
        out = Path(args.out)
        for edition in editions:
            (out / f"{edition.tour}-{edition.season}-{edition.key}.json").write_text(json.dumps(edition_dict(edition, now=now), indent=2, ensure_ascii=False))
        report = [_report_entry(e, detailed, now) for e in editions]
        print(f"Wrote {len(editions)} files to {out}", file=sys.stderr)
    _warn_discovered(editions)
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2))


def _report_entry(edition: Edition, detailed: set[str], now: datetime) -> dict[str, Any]:
    return {"key": edition.key, "tour": edition.tour, "season": edition.season, "detailed": edition.key in detailed, "phase": edition.phase(now)}


def _summary(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, Draw):
        seeds = [e for e in value.entries if e.player and e.seed and e.seed.isdigit()]
        top = ", ".join(f"[{e.seed}] {e.player.short_name}" for e in sorted(seeds, key=lambda e: int(e.seed))[:2])
        pending = f", {value.open_slots} open" if value.open_slots else ""
        return f"{len(value.players)} players{pending}" + (f" ({top}…)" if top else "")
    if isinstance(value, Results):
        return f"{value.champion.short_name} d. {value.runner_up.short_name} · SF {value.semifinalists[0].short_name}, {value.semifinalists[1].short_name}"
    if isinstance(value, StatLeader):
        return f"{value.player.short_name} ({value.value})"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M UTC")
    if isinstance(value, list) and all(isinstance(p, Player) for p in value):
        names = ", ".join(p.short_name for p in value[:3])
        return f"{len(value)} players ({names}…)" if len(value) > 3 else names
    return str(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ace-scout", description="Tennis calendar, draws and results from several public sources, reconciled by consensus.")
    parser.add_argument("--version", action="version", version=f"ace-scout {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--season", type=int, default=datetime.now(UTC).year, help="season (default: current year)")
    common.add_argument("--tour", choices=TOURS, required=True, help="tour: atp or wta")
    common.add_argument("--disable", action="append", choices=SOURCE_NAMES, metavar="SOURCE", help=f"skip a source ({', '.join(SOURCE_NAMES)}); repeatable")
    common.add_argument("--user-agent", help="User-Agent to send, e.g. with your own contact (default: $ACE_SCOUT_USER_AGENT or ace-scout's)")
    common.add_argument("--offline", action="store_true", help="only use cached responses")
    common.add_argument("--no-cache", action="store_true", help="do not read or write the response cache")
    common.add_argument("--cache-dir", help="cache directory (default: ~/.cache/ace-scout)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("calendar", parents=[common], help="every tournament of a season")
    p.add_argument("--format", choices=["table", "json", "csv"], default="table")
    p.set_defaults(func=cmd_calendar)

    p = sub.add_parser("show", parents=[common], help="one tournament: every field, its status and sources")
    p.add_argument("key", help="tournament key, as listed by `calendar` (wimbledon, indian-wells...)")
    p.add_argument("--format", choices=["table", "json"], default="table")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("draw", parents=[common], help="main draw of a tournament")
    p.add_argument("key")
    p.add_argument("--format", choices=["table", "json", "csv"], default="table")
    p.set_defaults(func=cmd_draw)

    p = sub.add_parser("matches", parents=[common], help="main draw matches of a tournament: times, winners and scores")
    p.add_argument("key")
    p.add_argument("--round", type=str.upper, choices=ROUNDS, metavar="ROUND", help="only one round: R128, R64, R32, R16, QF, SF or F")
    p.add_argument("--format", choices=["table", "json"], default="table")
    p.set_defaults(func=cmd_matches)

    p = sub.add_parser("explain", parents=[common], help="how each source voted for a field, and why a value won")
    p.add_argument("key")
    p.add_argument("field", nargs="?", help="category, surface, starts_at, draw, results... (default: the main ones)")
    p.set_defaults(func=cmd_explain)

    p = sub.add_parser("sources", help="the sources ace-scout reads, with their licenses")
    p.set_defaults(func=cmd_sources)

    p = sub.add_parser("sync", parents=[common], help="write a season to a sink (JSON files or Ace Masters' Firestore)")
    p.add_argument("--sink", choices=["json", "firestore"], default="json")
    p.add_argument("--out", default="ace-scout-data", help="output directory for the json sink")
    p.add_argument("--dry-run", action="store_true", help="firestore: print what would be written")
    p.add_argument("--all", action="store_true", help="detailed data for every tournament, not only the ones around now")
    p.add_argument("--days-before", type=int, default=10, help="detail tournaments starting within N days (default 10)")
    p.add_argument("--days-after", type=int, default=7, help="detail tournaments that ended within N days (default 7)")
    p.add_argument("--report", help="write a JSON report of what was written (used to trigger scoring)")
    p.set_defaults(func=cmd_sync)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if getattr(args, "format", "table") == "table" and use_colour(sys.stdout):
        sys.stdout = _Painter(sys.stdout)  # type: ignore[assignment]
    try:
        args.func(args)
    except BrokenPipeError:  # piping into head and similar
        sys.exit(0)
    except KeyboardInterrupt:
        sys.exit(130)
    except OSError as error:  # an output or cache path that cannot be written, for example
        _fail(f"{error.strerror}: {error.filename}" if error.strerror and error.filename else str(error))
