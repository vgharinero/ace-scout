import io
import re
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from ace_scout import HttpClient, Registry, Scout
from ace_scout.cli import build_parser, main, paint, use_colour

from .helpers import FixtureClient


@contextmanager
def offline_cli(scout: Scout | None = None):
    """Run the CLI against the saved responses; yields its stdout and stderr."""
    stdout, stderr = io.StringIO(), io.StringIO()
    scout = scout or Scout(client=FixtureClient())
    with mock.patch("ace_scout.cli._scout", return_value=scout), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
        yield stdout, stderr


class ColourTest(unittest.TestCase):
    def test_paint_keeps_the_text(self) -> None:
        line = "draw       ✓ confirmed    32 players   espn, wikipedia   atp:S0AG"
        painted = paint(line)
        self.assertNotEqual(painted, line)
        self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", painted), line)

    def test_no_colour_when_asked_or_piped(self) -> None:
        tty = mock.Mock(isatty=lambda: True)
        with mock.patch.dict("os.environ", {"NO_COLOR": "1"}):
            self.assertFalse(use_colour(tty))
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(use_colour(io.StringIO()))
            self.assertTrue(use_colour(tty))


class ParserTest(unittest.TestCase):
    def test_commands(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["show", "wimbledon", "--tour", "wta", "--season", "2026", "--disable", "espn", "--disable", "slams"])
        self.assertEqual((args.key, args.tour, args.season, args.disable), ("wimbledon", "wta", 2026, ["espn", "slams"]))
        self.assertEqual(parser.parse_args(["sync", "--tour", "atp", "--sink", "firestore", "--dry-run"]).sink, "firestore")
        self.assertEqual(parser.parse_args(["matches", "brisbane", "--tour", "atp", "--round", "qf"]).round, "QF")
        self.assertEqual(parser.parse_args(["sources"]).command, "sources")

    def test_the_tour_is_required(self) -> None:
        with mock.patch("sys.stderr", io.StringIO()) as stderr, self.assertRaises(SystemExit):
            build_parser().parse_args(["calendar"])
        self.assertIn("--tour", stderr.getvalue())

    def test_firestore_refuses_the_wta(self) -> None:
        with self.assertRaisesRegex(SystemExit, "use --tour atp"):
            main(["sync", "--tour", "wta", "--sink", "firestore", "--dry-run", "--offline"])


class UserErrorsTest(unittest.TestCase):
    """Mistakes and failures a user can run into get a message, not a traceback."""

    def test_unknown_tournament(self) -> None:
        with offline_cli(), self.assertRaisesRegex(SystemExit, "^ace-scout: error: unknown ATP tournament 'nowhere'"):
            main(["show", "nowhere", "--tour", "atp", "--season", "2026"])

    def test_unknown_field(self) -> None:
        with offline_cli(), self.assertRaisesRegex(SystemExit, "unknown field 'drawz': choose from category, city"):
            main(["explain", "brisbane", "drawz", "--tour", "atp", "--season", "2026"])

    def test_season_without_tournaments(self) -> None:
        with offline_cli(), self.assertRaisesRegex(SystemExit, "^ace-scout: error: no ATP tournaments found for 2031$"):
            main(["calendar", "--tour", "atp", "--season", "2031"])

    def test_every_source_failing_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scout = Scout(client=HttpClient(cache_dir=Path(tmp), offline=True))
            with offline_cli(scout) as (_, stderr), self.assertRaisesRegex(SystemExit, "see the unavailable sources above"):
                main(["sync", "--tour", "atp", "--season", "2026", "--out", tmp])
        self.assertIn("unavailable sources: wikipedia: Not cached and running offline", stderr.getvalue())

    def test_unwritable_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            taken = Path(tmp) / "file"
            taken.write_text("")
            with offline_cli(), self.assertRaisesRegex(SystemExit, f"^ace-scout: error: File exists: {re.escape(str(taken))}$"):
                main(["sync", "--tour", "atp", "--season", "2026", "--out", str(taken)])
            with offline_cli(), self.assertRaisesRegex(SystemExit, "no such directory for the report"):
                main(["sync", "--tour", "atp", "--season", "2026", "--out", tmp, "--report", str(Path(tmp) / "missing" / "report.json")])

    def test_interrupted(self) -> None:
        with offline_cli(), mock.patch("ace_scout.cli.cmd_calendar", side_effect=KeyboardInterrupt), self.assertRaises(SystemExit) as stop:
            main(["calendar", "--tour", "atp"])
        self.assertEqual(stop.exception.code, 130)

    def test_a_tournament_the_registry_does_not_know(self) -> None:
        # Brisbane left out of the registry: the 2026 schedule adds it, and `show` finds it
        registry = Registry.load()
        registry = Registry([t for t in registry.tournaments if (t.tour, t.key) != ("atp", "brisbane")])
        with offline_cli(Scout(client=FixtureClient(), registry=registry)) as (stdout, _):
            main(["show", "brisbane", "--tour", "atp", "--season", "2026", "--format", "json"])
        self.assertIn('"registered": false', stdout.getvalue())
