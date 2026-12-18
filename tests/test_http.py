import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ace_scout.http import HttpClient, SourceBlocked, SourceError, SourceNotFound


class FailureMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.client = HttpClient(cache_dir=Path(self.tmp.name), min_interval=0)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def fetch(self, error: Exception) -> mock.MagicMock:
        return mock.patch.object(HttpClient, "_fetch", side_effect=error)

    def test_failure_is_remembered(self) -> None:
        with self.fetch(SourceError("timed out")) as fetch:
            for _ in range(3):
                with self.assertRaises(SourceError):
                    self.client.get_text("https://example.org/feed.json", api_policy="-", failure_ttl=3600)
        self.assertEqual(fetch.call_count, 1)

    def test_blocked_stays_blocked(self) -> None:
        with self.fetch(SourceBlocked("redirected to robots.txt")):
            with self.assertRaises(SourceBlocked):
                self.client.get_text("https://example.org/feed.json", api_policy="-", failure_ttl=3600)
            with self.assertRaises(SourceBlocked):
                self.client.get_text("https://example.org/feed.json", api_policy="-", failure_ttl=3600)

    def test_not_found_is_not_remembered(self) -> None:
        with self.fetch(SourceNotFound("not published yet")) as fetch:
            for _ in range(2):
                with self.assertRaises(SourceNotFound):
                    self.client.get_text("https://example.org/feed.json", api_policy="-", failure_ttl=3600)
        self.assertEqual(fetch.call_count, 2)

    def test_user_agent_from_environment(self) -> None:
        with mock.patch.dict("os.environ", {"ACE_SCOUT_USER_AGENT": "my-bot/1.0 (me@example.org)"}):
            self.assertEqual(HttpClient().user_agent, "my-bot/1.0 (me@example.org)")
