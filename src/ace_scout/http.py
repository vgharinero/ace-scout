"""A polite HTTP client.

Every source goes through this client, which enforces the rules ace-scout follows with
every website it reads:

* it identifies itself with a descriptive User-Agent,
* it honours robots.txt, except for official APIs whose operator publishes a policy for
  automated clients (such as the Wikimedia APIs), which it follows instead,
* it waits between requests to the same host,
* it caches responses on disk, so repeated runs do not hit the sources again,
* it treats bot challenges and access denials as a final answer: it never tries to get around them.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__

USER_AGENT = f"ace-scout/{__version__} (+https://github.com/vgharinero/ace-scout)"


class SourceError(Exception):
    """A source could not be read."""


class SourceBlocked(SourceError):
    """The source refused automated access (robots.txt, bot challenge, access denied).

    This is never retried: if a site does not want to be read automatically, ace-scout stops.
    """


def default_cache_dir() -> Path:
    if os.environ.get("ACE_SCOUT_CACHE"):
        return Path(os.environ["ACE_SCOUT_CACHE"])
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ace-scout"


@dataclass
class HttpClient:
    """Rate limited, cached, robots-aware HTTP client built on the standard library."""

    cache_dir: Path | None = field(default_factory=default_cache_dir)
    min_interval: float = 1.0
    timeout: float = 30.0
    retries: int = 3
    offline: bool = False
    user_agent: str = USER_AGENT

    _last_request: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _robots: dict[str, urllib.robotparser.RobotFileParser | None] = field(default_factory=dict, init=False, repr=False)

    def get_json(self, url: str, params: dict[str, Any] | None = None, ttl: float = 3600, api_policy: str | None = None) -> Any:
        return json.loads(self.get_text(url, params, ttl, api_policy))

    def get_text(self, url: str, params: dict[str, Any] | None = None, ttl: float = 3600, api_policy: str | None = None) -> str:
        """Fetch ``url``.

        ``api_policy`` is the URL of the operator's published policy for API clients. robots.txt
        is written for crawlers of web pages; when an operator documents how bots should use its
        API, that policy applies instead (descriptive User-Agent, rate limits, caching).
        """
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        cached = self._read_cache(url, ttl)
        if cached is not None:
            return cached
        if self.offline:
            raise SourceError(f"Not cached and running offline: {url}")

        if api_policy is None:
            self._check_robots(url)
        body = self._fetch(url)
        self._write_cache(url, body)
        return body

    # -- internals -----------------------------------------------------------------------------

    def _fetch(self, url: str) -> str:
        host = urllib.parse.urlsplit(url).netloc
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip"})

        for attempt in range(self.retries + 1):
            self._wait_turn(host)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    if urllib.parse.urlsplit(response.geturl()).path == "/robots.txt":
                        raise SourceBlocked(f"{host} redirected the request to robots.txt: {url}")
                    raw = response.read()
                    if response.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    return raw.decode(response.headers.get_content_charset() or "utf-8")
            except urllib.error.HTTPError as error:
                if error.headers.get("cf-mitigated") or error.code in (401, 403, 451):
                    raise SourceBlocked(f"{host} denied automated access ({error.code}): {url}") from error
                if error.code == 404:
                    raise SourceError(f"Not found: {url}") from error
                if error.code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raise SourceError(f"HTTP {error.code} from {url}") from error
                retry_after = error.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt * 2)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                if attempt == self.retries:
                    raise SourceError(f"Could not reach {url}: {getattr(error, 'reason', error)}") from error
                time.sleep(2**attempt * 2)

        raise SourceError(f"Could not fetch {url}")  # pragma: no cover

    def _wait_turn(self, host: str) -> None:
        elapsed = time.monotonic() - self._last_request.get(host, 0.0)
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request[host] = time.monotonic()

    def _check_robots(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"

        if origin not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                self._wait_turn(parts.netloc)
                request = urllib.request.Request(f"{origin}/robots.txt", headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    parser.parse(response.read().decode("utf-8", errors="replace").splitlines())
                self._robots[origin] = parser
            except (urllib.error.URLError, TimeoutError):
                # No readable robots.txt (missing or denied): the standard says everything is allowed
                self._robots[origin] = None

        parser = self._robots[origin]
        if parser is not None and not parser.can_fetch(self.user_agent, url):
            raise SourceBlocked(f"robots.txt of {parts.netloc} disallows {url}")

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(url.encode()).hexdigest()
        return self.cache_dir / digest[:2] / f"{digest}.txt"

    def _read_cache(self, url: str, ttl: float) -> str | None:
        path = self._cache_path(url)
        if path is None or not path.exists():
            return None
        if not self.offline and time.time() - path.stat().st_mtime > ttl:
            return None
        return path.read_text(encoding="utf-8")

    def _write_cache(self, url: str, body: str) -> None:
        path = self._cache_path(url)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
