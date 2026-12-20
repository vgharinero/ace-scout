"""A polite HTTP client.

Every source goes through this client, which enforces the rules ace-scout follows with
every website it reads:

* it identifies itself with a descriptive User-Agent,
* it honours robots.txt, except for official APIs whose operator publishes a policy for
  automated clients (such as the Wikimedia APIs), which it follows instead,
* it waits between requests to the same host,
* it caches responses on disk, so repeated runs do not hit the sources again, and can
  remember failures for a while, so an unresponsive source does not slow down every run,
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


def default_user_agent() -> str:
    """``ACE_SCOUT_USER_AGENT`` lets whoever runs ace-scout add their own contact, as the
    Wikimedia policy asks. Keep it honest: never pass ace-scout off as a web browser."""
    return os.environ.get("ACE_SCOUT_USER_AGENT") or USER_AGENT


class SourceError(Exception):
    """A source could not be read."""


class SourceNotFound(SourceError):
    """The resource does not exist (yet): a draw that is not published, for example."""


class SourceBlocked(SourceError):
    """The source refused automated access (robots.txt, bot challenge, access denied).

    This is never retried: if a site does not want to be read automatically, ace-scout stops.
    """


def default_cache_dir() -> Path:
    if os.environ.get("ACE_SCOUT_CACHE"):
        return Path(os.environ["ACE_SCOUT_CACHE"])
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ace-scout"


@dataclass(kw_only=True)
class HttpClient:
    """Rate limited, cached, robots-aware HTTP client built on the standard library.

    ``cache_dir=None`` disables the cache; ``offline=True`` answers from the cache only.
    ``min_interval`` is the pause between two requests to the same host, in seconds.
    """

    cache_dir: Path | None = field(default_factory=default_cache_dir)
    min_interval: float = 1.0
    timeout: float = 30.0
    retries: int = 3
    offline: bool = False
    user_agent: str = field(default_factory=default_user_agent)

    _last_request: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _robots: dict[str, urllib.robotparser.RobotFileParser | None] = field(default_factory=dict, init=False, repr=False)

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        ttl: float = 3600,
        api_policy: str | None = None,
        timeout: float | None = None,
        retries: int | None = None,
        failure_ttl: float = 0,
    ) -> Any:
        """``get_text``, parsed as JSON."""
        return json.loads(self.get_text(url, params, ttl=ttl, api_policy=api_policy, timeout=timeout, retries=retries, failure_ttl=failure_ttl))

    def get_text(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        ttl: float = 3600,
        api_policy: str | None = None,
        timeout: float | None = None,
        retries: int | None = None,
        failure_ttl: float = 0,
    ) -> str:
        """Fetch ``url``, from the cache when the copy there is younger than ``ttl`` seconds.

        ``api_policy`` is the URL of the operator's published policy for API clients. robots.txt
        is written for crawlers of web pages; when an operator documents how bots should use its
        API, that policy applies instead (descriptive User-Agent, rate limits, caching).

        ``timeout`` and ``retries`` override the client's defaults for this request. With
        ``failure_ttl``, a failure is remembered for that many seconds and raised again without
        touching the network.
        """
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        cached = self._read_cache(url, ttl)
        if cached is not None:
            return cached
        if self.offline:
            raise SourceError(f"Not cached and running offline: {url}")
        if failure_ttl:
            self._raise_remembered_failure(url, failure_ttl)

        timeout = self.timeout if timeout is None else timeout
        try:
            if api_policy is None:
                self._check_robots(url, timeout)
            body = self._fetch(url, timeout, self.retries if retries is None else retries)
        except SourceError as error:
            if failure_ttl and not isinstance(error, SourceNotFound):
                self._remember_failure(url, error)
            raise
        self._write_cache(url, body)
        return body

    # -- internals -----------------------------------------------------------------------------

    def _fetch(self, url: str, timeout: float, retries: int) -> str:
        host = urllib.parse.urlsplit(url).netloc
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip"})

        for attempt in range(retries + 1):
            self._wait_turn(host)
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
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
                    raise SourceNotFound(f"Not found: {url}") from error
                if error.code not in (429, 500, 502, 503, 504) or attempt == retries:
                    raise SourceError(f"HTTP {error.code} from {url}") from error
                retry_after = error.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt * 2)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                if attempt == retries:
                    raise SourceError(f"Could not reach {url}: {getattr(error, 'reason', error)}") from error
                time.sleep(2**attempt * 2)

        raise SourceError(f"Could not fetch {url}")  # pragma: no cover

    def _wait_turn(self, host: str) -> None:
        elapsed = time.monotonic() - self._last_request.get(host, 0.0)
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request[host] = time.monotonic()

    def _check_robots(self, url: str, timeout: float) -> None:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"

        if origin not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                self._wait_turn(parts.netloc)
                request = urllib.request.Request(f"{origin}/robots.txt", headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    parser.parse(response.read().decode("utf-8", errors="replace").splitlines())
                self._robots[origin] = parser
            except (urllib.error.URLError, TimeoutError, ConnectionError):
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

    def _remember_failure(self, url: str, error: SourceError) -> None:
        path = self._cache_path(url)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        kind = "blocked" if isinstance(error, SourceBlocked) else "error"
        path.with_suffix(".failed").write_text(f"{kind}\n{error}", encoding="utf-8")

    def _raise_remembered_failure(self, url: str, failure_ttl: float) -> None:
        path = self._cache_path(url)
        if path is None:
            return
        marker = path.with_suffix(".failed")
        if not marker.exists() or time.time() - marker.stat().st_mtime > failure_ttl:
            return
        kind, _, message = marker.read_text(encoding="utf-8").partition("\n")
        minutes = int((time.time() - marker.stat().st_mtime) / 60)
        raise (SourceBlocked if kind == "blocked" else SourceError)(f"{message} (remembered from {minutes} min ago)")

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


__all__ = ["HttpClient", "SourceBlocked", "SourceError", "SourceNotFound"]
