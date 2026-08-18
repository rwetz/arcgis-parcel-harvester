"""A rate-limited, retrying HTTP client for ArcGIS REST endpoints.

Every network call in this project goes through :class:`ArcGISClient`. Routing
them through one object buys four things that scattered ``requests.get`` calls
cannot provide:

1. **Politeness.** Public GIS servers are run by agencies on modest budgets. The
   client enforces a minimum interval between requests to the same host, so a
   harvest of several thousand layers never bursts against one server.
2. **Honest identification.** The default User-Agent names the project instead
   of impersonating a browser. Servers that block automation still block it (see
   the NRCS note in ``docs/south-dakota-data-status.md``); pretending to be
   Chrome does not change that, it only makes the traffic harder for an operator
   to attribute and rate-limit correctly.
3. **Correct error detection.** ArcGIS reports application errors in a JSON body
   returned with HTTP 200. Code that only checks the status code silently reads
   ``{"error": {"code": 400, ...}}`` as an empty result set. The client raises.
4. **Retries that distinguish transient from permanent.** Timeouts, connection
   resets, 429 and 5xx are retried with exponential backoff and jitter, honouring
   ``Retry-After``. A 404 is not retried, because it will never succeed.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

from arcgis_harvester._version import __version__ as _package_version

log = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    f"arcgis-parcel-harvester/{_package_version} "
    "(+https://github.com/rwetz00/arcgis-parcel-harvester)"
)

#: Minimum seconds between two requests to the same host.
DEFAULT_RATE_LIMIT = 0.25

#: Seconds to wait for a response before giving up on an attempt.
DEFAULT_TIMEOUT = 60.0

#: Attempts per request, including the first. 4 attempts spans roughly 15s of
#: backoff, long enough to ride out a brief server hiccup without stalling a run.
DEFAULT_MAX_ATTEMPTS = 4

#: Status codes worth retrying. Everything else is a permanent answer.
RETRY_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Upper bound on a single backoff sleep, including a server's Retry-After.
MAX_BACKOFF = 30.0

#: Ceiling on features per query. Servers advertise their own limit via
#: ``maxRecordCount``; the smaller of the two wins. 500 sits well under the
#: common 1000-2000 server cap, keeping individual responses small enough that a
#: timeout costs one cheap retry rather than an expensive one.
DEFAULT_BATCH_SIZE = 500

#: Concurrent batch requests per layer. The per-host rate limit still governs the
#: real request rate, so this trades latency for pipelining, not politeness.
DEFAULT_WORKERS = 4


class HarvesterError(Exception):
    """Base class for every error this package raises deliberately."""


class ArcGISError(HarvesterError):
    """The server answered, but the answer was an error rather than data.

    Covers both HTTP-level failures that exhausted their retries and ArcGIS's
    habit of returning ``{"error": {...}}`` with a 200 status.
    """

    def __init__(self, message: str, *, url: str = "", code: int | None = None):
        super().__init__(message)
        self.url = url
        self.code = code


class ArcGISClient:
    """A shared ``requests.Session`` with rate limiting and retry logic.

    The client is safe to use from multiple threads: the session's connection
    pool is sized for the configured concurrency and the rate limiter is guarded
    by a lock. Instances are cheap, but reusing one across a whole run is what
    keeps connections warm and the pacing correct.

    Args:
        rate_limit: Minimum seconds between requests to a given host. ``0``
            disables pacing.
        timeout: Per-attempt response timeout in seconds.
        max_attempts: Total attempts per request, including the first.
        user_agent: Overrides the default. Falls back to the
            ``ARCGIS_HARVESTER_USER_AGENT`` environment variable, which exists so
            an operator can supply a contact address without editing code.
        pool_size: Connections kept alive per host. Should be at least the
            number of worker threads that will share the client.
    """

    def __init__(
        self,
        *,
        rate_limit: float = DEFAULT_RATE_LIMIT,
        timeout: float = DEFAULT_TIMEOUT,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        user_agent: str | None = None,
        pool_size: int = 16,
    ):
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        self.rate_limit = max(0.0, rate_limit)
        self.timeout = timeout
        self.max_attempts = max_attempts

        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    user_agent
                    or os.environ.get("ARCGIS_HARVESTER_USER_AGENT")
                    or DEFAULT_USER_AGENT
                ),
                "Accept": "application/json, */*;q=0.8",
                "Accept-Encoding": "gzip, deflate",
            }
        )
        adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

        self._lock = threading.Lock()
        self._next_allowed: dict[str, float] = {}

    # -- context manager ---------------------------------------------------

    def __enter__(self) -> ArcGISClient:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.session.close()

    # -- pacing ------------------------------------------------------------

    def _throttle(self, url: str) -> None:
        """Block until this host's minimum request interval has elapsed.

        The sleep happens outside the lock so concurrent workers targeting
        *different* hosts never wait on each other; only the bookkeeping is
        serialised.
        """
        if not self.rate_limit:
            return
        host = urlsplit(url).netloc
        with self._lock:
            now = time.monotonic()
            earliest = self._next_allowed.get(host, 0.0)
            wait = max(0.0, earliest - now)
            self._next_allowed[host] = max(now, earliest) + self.rate_limit
        if wait > 0:
            time.sleep(wait)

    @staticmethod
    def _backoff(attempt: int, response: requests.Response | None) -> float:
        """Seconds to wait before retry number ``attempt`` (1-based).

        Prefers the server's ``Retry-After`` when present, otherwise doubles from
        one second. Jitter keeps parallel workers from re-colliding in lockstep
        after a shared failure.
        """
        if response is not None:
            retry_after = response.headers.get("Retry-After", "")
            try:
                return min(MAX_BACKOFF, max(0.0, float(retry_after)))
            except ValueError:
                pass  # HTTP-date form, or absent; fall through to exponential
        return min(MAX_BACKOFF, (2 ** (attempt - 1)) * (1.0 + random.random()))

    # -- requests ----------------------------------------------------------

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET ``url`` and return the decoded JSON body.

        ``f=json`` is added unless the caller asked for another format, since
        every ArcGIS endpoint defaults to HTML otherwise.

        Raises:
            ArcGISError: on a non-retryable status, on exhausted retries, on a
                body that is not JSON, or on an ArcGIS ``error`` payload.
        """
        query = dict(params or {})
        query.setdefault("f", "json")

        response = self._get(url, query)
        try:
            payload = response.json()
        except ValueError as exc:
            snippet = response.text[:200].replace("\n", " ").strip()
            raise ArcGISError(
                f"expected JSON, got {response.headers.get('Content-Type', 'unknown')}: {snippet}",
                url=url,
            ) from exc

        if not isinstance(payload, dict):
            raise ArcGISError(f"expected a JSON object, got {type(payload).__name__}", url=url)

        # ArcGIS signals application errors in the body with a 200 status.
        error = payload.get("error")
        if isinstance(error, dict):
            details = "; ".join(error.get("details") or []) or error.get("message", "unknown error")
            raise ArcGISError(details, url=url, code=error.get("code"))

        return payload

    def _get(self, url: str, params: dict[str, Any]) -> requests.Response:
        """GET with pacing and retries, returning the successful response."""
        last_error: str = "no attempt was made"

        for attempt in range(1, self.max_attempts + 1):
            self._throttle(url)
            response: requests.Response | None = None
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
                if response.status_code not in RETRY_STATUS_CODES:
                    response.raise_for_status()
                    return response
                last_error = f"HTTP {response.status_code}"
            except requests.HTTPError as exc:
                # raise_for_status only fires for permanent codes here.
                status = exc.response.status_code if exc.response is not None else None
                raise ArcGISError(str(exc), url=url, code=status) from exc
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"

            if attempt < self.max_attempts:
                delay = self._backoff(attempt, response)
                log.debug(
                    "retry %d/%d in %.1fs (%s): %s",
                    attempt,
                    self.max_attempts - 1,
                    delay,
                    last_error,
                    url,
                )
                time.sleep(delay)

        raise ArcGISError(f"giving up after {self.max_attempts} attempts ({last_error})", url=url)
