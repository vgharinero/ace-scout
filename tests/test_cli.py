import io
import re
import unittest
from unittest import mock

from ace_scout.cli import build_parser, main, paint, use_colour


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
