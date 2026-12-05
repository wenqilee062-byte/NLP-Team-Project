"""Bounded, cached JSON GET requests for public scholarly metadata.

Cache records preserve the platform response and its retrieval timestamp. Request
headers and credentials are never written to the cache or event log. This client
is synchronous and intended to be used by one pipeline worker at a time.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx


class SourceError(RuntimeError):
    """A source failed; messages deliberately omit response bodies and secrets."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "source_error",
        status_code: int | None = None,
        url: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.url = url


class BudgetExceeded(SourceError):
    """The shared network-attempt or elapsed-time budget was exhausted."""


def _sensitive_key(key: str) -> bool:
    normalized = "".join(character for character in key.lower() if character.isalnum())
    return normalized in {
        "key", "apikey", "accesstoken", "refreshtoken", "token", "auth",
        "authorization", "proxyauthorization", "password", "passwd", "secret",
        "clientsecret", "signature", "cookie", "setcookie", "xamzcredential",
        "xamzsignature", "xamzsecuritytoken",
    } or normalized.endswith(("apikey", "accesstoken", "refreshtoken", "password", "secret"))


def _request_identity(url: httpx.URL, headers: Mapping[str, str] | None) -> tuple[str, set[str]]:
    """Make a stable public URL and retain secrets only in transient memory."""
    parts = urlsplit(str(url))
    public_parameters: list[tuple[str, str]] = []
    secrets: set[str] = set()
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if _sensitive_key(key):
            if value:
                secrets.add(value)
        else:
            public_parameters.append((key, value))
    for key, value in (headers or {}).items():
        if _sensitive_key(key) and value:
            secrets.add(value)
            if key.lower() in {"authorization", "proxy-authorization"}:
                secrets.add(value.split(" ", 1)[-1])
    if parts.username:
        secrets.add(unquote(parts.username))
    if parts.password:
        secrets.add(unquote(parts.password))
    # Strip userinfo and fragments; never persist an authenticated request URL.
    public_url = urlunsplit((
        parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path,
        urlencode(sorted(public_parameters)), "",
    ))
    for secret in sorted(secrets, key=len, reverse=True):
        public_url = public_url.replace(secret, "[REDACTED]")
        public_url = public_url.replace(quote(secret, safe=""), "[REDACTED]")
    return public_url, secrets


def _contains_credentials(value: Any, secrets: set[str], *, source_url: str = "") -> bool:
    """Reject credential echoes, with narrow exceptions for public API schemas.

    OpenAlex's inverted abstract stores words as object keys, and Crossref's
    reference ``key`` is a reference identifier. These are metadata only in the
    matching source/schema context; similarly named fields elsewhere remain
    protected. Actual request secrets are checked even in these exceptions.
    """
    host = urlsplit(source_url).hostname

    def echoes_secret(text: str) -> bool:
        return any(secret in text or quote(secret, safe="") in text for secret in secrets)

    def visit(item: Any, path: tuple[str | int, ...]) -> bool:
        if isinstance(item, dict):
            abstract_words = (
                host == "api.openalex.org"
                and bool(path) and path[-1] == "abstract_inverted_index"
                and all(
                    isinstance(word, str) and isinstance(positions, list)
                    and all(type(position) is int and position >= 0 for position in positions)
                    for word, positions in item.items()
                )
            )
            crossref_reference = (
                host == "api.crossref.org"
                and (
                    (len(path) == 3 and path[:2] == ("message", "reference") and type(path[2]) is int)
                    or (
                        len(path) == 5 and path[:2] == ("message", "items")
                        and type(path[2]) is int and path[3] == "reference" and type(path[4]) is int
                    )
                )
            )
            for key, child in item.items():
                text_key = str(key)
                public_field = abstract_words or (
                    crossref_reference and key == "key" and isinstance(child, str)
                )
                if echoes_secret(text_key) or (
                    not public_field
                    and (_sensitive_key(text_key) or text_key.lower() in {"headers", "request_headers"})
                ) or visit(child, path + (key,)):
                    return True
            return False
        if isinstance(item, list):
            return any(visit(child, path + (index,)) for index, child in enumerate(item))
        if isinstance(item, str):
            return echoes_secret(item)
        return False

    return visit(value, ())


class _HttpxCredentialFilter(logging.Filter):
    """Keep httpx diagnostics while removing URL credentials from its logs.

    httpx logs its request URL independently of our event list. Its logger is
    process-wide, so this filter is installed once and sanitizes URL values only;
    it changes neither logging levels nor handlers and retains every record.
    """

    _URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

    @staticmethod
    def _safe_url(value: str) -> str:
        try:
            return _request_identity(httpx.URL(value), None)[0]
        except (ValueError, httpx.InvalidURL):
            return "[invalid URL]"

    def _clean(self, value: Any) -> Any:
        if isinstance(value, httpx.URL):
            return self._safe_url(str(value))
        if isinstance(value, str):
            return self._URL.sub(lambda match: self._safe_url(match.group(0)), value)
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._clean(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._clean(value) for value in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: self._clean(value) for key, value in record.args.items()}
        return True


def _protect_httpx_logs() -> None:
    logger = logging.getLogger("httpx")
    if not any(isinstance(item, _HttpxCredentialFilter) for item in logger.filters):
        logger.addFilter(_HttpxCredentialFilter())


class JsonHttpClient:
    """GET-only client; ``retries`` counts retries after the first attempt.

    Cached responses remain usable after the network budget is exhausted. Every
    actual HTTP attempt, including retries, consumes one request. Redirects are
    not followed implicitly, so they cannot bypass budgets or forward API keys.
    ``clock`` and ``sleep`` are injectable monotonic-time primitives for tests.
    """

    def __init__(
        self,
        cache_dir: Path,
        max_requests: int = 80,
        max_seconds: float = 600,
        timeout: float = 20,
        retries: int = 3,
        proxy: str | None = None,
        offline: bool = False,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if isinstance(max_requests, bool) or not isinstance(max_requests, int) or max_requests < 0:
            raise ValueError("max_requests must be a non-negative integer")
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
            raise ValueError("retries must be a non-negative integer")
        if not math.isfinite(max_seconds) or max_seconds <= 0:
            raise ValueError("max_seconds must be finite and positive")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_requests = max_requests
        self.max_seconds = max_seconds
        self.timeout = timeout
        self.retries = retries
        self.offline = offline
        self.events: list[dict[str, Any]] = []
        self.request_count = 0
        self.cache_hits = 0
        self._clock = clock
        self._sleep = sleep
        self._deadline = clock() + max_seconds
        self._last_attempt: dict[str, float] = {}
        _protect_httpx_logs()
        self._client = httpx.Client(
            timeout=timeout, proxy=proxy, trust_env=True, transport=transport,
            follow_redirects=False,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> JsonHttpClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def _event(self, event: str, public_url: str, **details: Any) -> None:
        self.events.append({
            "event": event, "method": "GET", "url": public_url,
            "timestamp": self._timestamp(), **details,
        })

    def _check_budget(self, public_url: str) -> float:
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            self._event("budget_exceeded", public_url, reason="deadline_exceeded")
            raise BudgetExceeded("Elapsed-time budget exhausted", code="deadline_exceeded", url=public_url)
        if self.request_count >= self.max_requests:
            self._event("budget_exceeded", public_url, reason="request_budget_exceeded")
            raise BudgetExceeded("Network-attempt budget exhausted", code="request_budget_exceeded", url=public_url)
        return remaining

    def _wait(self, delay: float, public_url: str, reason: str) -> None:
        if delay <= 0:
            return
        remaining = self._check_budget(public_url)
        if delay >= remaining:
            self._event("budget_exceeded", public_url, reason="deadline_exceeded", wait_reason=reason)
            raise BudgetExceeded("Required wait exceeds remaining time budget", code="deadline_exceeded", url=public_url)
        self._event("wait", public_url, reason=reason, seconds=delay)
        # Keep long Retry-After waits interruptible at short intervals.
        target = self._clock() + delay
        while True:
            wait_left = target - self._clock()
            if wait_left <= 0:
                break
            self._sleep(min(1.0, wait_left))
            self._check_budget(public_url)

    def _throttle(self, url: httpx.URL, public_url: str) -> None:
        host = url.host.lower()
        interval = {"api.openalex.org": 0.2, "api.semanticscholar.org": 1.1}.get(host, 0.0)
        previous = self._last_attempt.get(host)
        if previous is not None:
            self._wait(interval - (self._clock() - previous), public_url, "rate_limit")

    @staticmethod
    def _retry_after(response: httpx.Response, fallback: float) -> float:
        value = response.headers.get("retry-after")
        if value:
            try:
                delay = float(value)
            except ValueError:
                try:
                    parsed = parsedate_to_datetime(value)
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=UTC)
                    delay = (parsed - datetime.now(UTC)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    return fallback
            if math.isfinite(delay):
                return max(0.0, delay)
        return fallback

    def _read_cache(self, path: Path, public_url: str) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if (
                not isinstance(record, dict)
                or record.get("schema_version") != 1
                or record.get("request") != {"method": "GET", "url": public_url}
                or not isinstance(record.get("response"), dict)
                or not isinstance(record.get("retrieved_at"), str)
            ):
                raise ValueError("Invalid cache record")
        except (OSError, ValueError):
            self._event("cache_invalid", public_url)
            return None
        self.cache_hits += 1
        self._event("cache_hit", public_url, retrieved_at=record["retrieved_at"], cache_key=path.stem)
        return record["response"]

    def _write_cache(self, path: Path, public_url: str, payload: dict[str, Any], secrets: set[str]) -> None:
        if _contains_credentials(payload, secrets, source_url=public_url):
            self._event("cache_skipped", public_url, reason="response_contains_credentials")
            return
        record = {
            "schema_version": 1, "retrieved_at": self._timestamp(),
            "request": {"method": "GET", "url": public_url}, "response": payload,
        }
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cache_dir, suffix=".tmp", delete=False) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(record, temporary, ensure_ascii=False, allow_nan=False)
            os.replace(temporary_path, path)
        except (OSError, ValueError):
            self._event("cache_write_failed", public_url)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def get_json(
        self,
        url: str,
        params: Mapping[str, Any] | httpx.QueryParams | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            request_url = httpx.URL(url)
            if params is not None:
                request_url = request_url.copy_merge_params(params)
            if request_url.scheme not in {"http", "https"} or not request_url.host:
                raise ValueError("Expected an HTTP URL")
        except (ValueError, httpx.InvalidURL):
            raise SourceError("Invalid HTTP request URL", code="invalid_url") from None
        public_url, secrets = _request_identity(request_url, headers)
        cache_key = hashlib.sha256(public_url.encode("utf-8")).hexdigest()
        cache_path = self.cache_dir / f"{cache_key}.json"
        cached = self._read_cache(cache_path, public_url)
        if cached is not None:
            return cached
        if self.offline:
            self._event("offline_cache_miss", public_url, cache_key=cache_key)
            raise SourceError("Offline cache miss", code="offline_cache_miss", url=public_url)

        for attempt in range(self.retries + 1):
            self._check_budget(public_url)
            self._throttle(request_url, public_url)
            remaining = self._check_budget(public_url)
            self.request_count += 1
            attempt_started = self._clock()
            self._last_attempt[request_url.host.lower()] = attempt_started
            self._event("request", public_url, attempt=attempt + 1, request_count=self.request_count)
            try:
                response = self._client.get(request_url, headers=headers, timeout=min(self.timeout, remaining))
            except httpx.RequestError as error:
                self._event(
                    "request_failed", public_url, error_type=type(error).__name__,
                    attempt=attempt + 1, elapsed_seconds=max(0.0, self._clock() - attempt_started),
                )
                if self._clock() >= self._deadline:
                    raise BudgetExceeded("Elapsed-time budget exhausted", code="deadline_exceeded", url=public_url) from None
                if attempt >= self.retries:
                    raise SourceError("Network request failed after bounded retries", code="network_error", url=public_url) from None
                self._wait(min(2.0 ** min(attempt, 5), 30.0), public_url, "network_retry")
                continue

            self._event(
                "response", public_url, status_code=response.status_code, attempt=attempt + 1,
                elapsed_seconds=max(0.0, self._clock() - attempt_started),
            )
            if self._clock() >= self._deadline:
                raise BudgetExceeded("Elapsed-time budget exhausted", code="deadline_exceeded", url=public_url)
            if response.status_code == 429 or 500 <= response.status_code <= 599:
                if attempt < self.retries:
                    self._wait(self._retry_after(response, min(2.0 ** min(attempt, 5), 30.0)), public_url, "http_retry")
                    continue
            if not 200 <= response.status_code <= 299:
                raise SourceError(
                    f"Source returned HTTP {response.status_code}",
                    code=f"http_{response.status_code}", status_code=response.status_code, url=public_url,
                )
            try:
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Expected a JSON object")
            except (ValueError, UnicodeDecodeError):
                raise SourceError("Source returned an invalid JSON object", code="invalid_json", url=public_url) from None
            self._write_cache(cache_path, public_url, payload, secrets)
            return payload
        raise AssertionError("Unreachable retry state")
