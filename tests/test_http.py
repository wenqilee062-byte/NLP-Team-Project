from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

from scholar_a.http import BudgetExceeded, JsonHttpClient, SourceError
from scholar_a.sources import OpenAlexSource, SemanticScholarSource


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


def client_for(tmp_path: Path, handler, **kwargs) -> tuple[JsonHttpClient, FakeClock]:
    clock = FakeClock()
    return JsonHttpClient(
        tmp_path, transport=httpx.MockTransport(handler),
        clock=clock, sleep=clock.sleep, **kwargs,
    ), clock


def test_retry_after_counts_every_attempt_and_preserves_response(tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"results": [{"id": "W1"}]})

    client, clock = client_for(tmp_path, respond)
    with client:
        assert client.get_json("https://api.openalex.org/works") == {"results": [{"id": "W1"}]}
    assert client.request_count == 2
    assert clock.now == pytest.approx(2.0)
    assert [event["status_code"] for event in client.events if event["event"] == "response"] == [429, 200]


def test_retries_cannot_exceed_shared_attempt_budget(tmp_path):
    client, clock = client_for(tmp_path, lambda _: httpx.Response(503), max_requests=2, retries=9)
    with client, pytest.raises(BudgetExceeded) as caught:
        client.get_json("https://api.openalex.org/works")
    assert caught.value.code == "request_budget_exceeded"
    assert client.request_count == 2
    assert clock.now == pytest.approx(1.0)


def test_retry_count_is_bounded_even_with_large_budget(tmp_path):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(503), retries=2)
    with client, pytest.raises(SourceError) as caught:
        client.get_json("https://api.openalex.org/works")
    assert caught.value.status_code == 503
    assert client.request_count == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404, 302])
def test_non_retryable_status_never_retries_or_saves_error_body(tmp_path, status):
    client, clock = client_for(tmp_path, lambda _: httpx.Response(status, text="private-error-body"))
    with client, pytest.raises(SourceError) as caught:
        client.get_json("https://api.openalex.org/works?api_key=private-query-key")
    assert caught.value.status_code == status
    assert client.request_count == 1
    assert clock.sleeps == []
    assert list(tmp_path.glob("*.json")) == []
    serialized = json.dumps(client.events) + str(caught.value) + str(caught.value.url)
    assert "private-error-body" not in serialized
    assert "private-query-key" not in serialized


def test_cache_is_key_independent_and_contains_no_credentials(tmp_path):
    payload = {"id": "https://openalex.org/W1", "title": "原始响应", "unknown": None}
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json=payload), max_requests=1)
    with client:
        assert client.get_json(
            "https://api.openalex.org/works?api_key=url-secret-value&z=2",
            params={"access_token": "parameter-secret-value", "a": "1"},
            headers={"Authorization": "Bearer header-secret-value", "X-Api-Key": "second-header-secret"},
        ) == payload
        # No network budget remains, and rotating credentials must not invalidate
        # a cache of public scholarly metadata.
        assert client.get_json(
            "https://api.openalex.org/works?a=1&z=2",
            params={"api_key": "rotated-secret-value"},
        ) == payload
    assert client.request_count == 1
    assert client.cache_hits == 1
    records = list(tmp_path.glob("*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text(encoding="utf-8"))
    assert record["response"] == payload
    assert record["retrieved_at"].endswith("Z")
    assert record["request"] == {"method": "GET", "url": "https://api.openalex.org/works?a=1&z=2"}
    serialized = records[0].read_text(encoding="utf-8") + json.dumps(client.events)
    for secret in ("url-secret-value", "parameter-secret-value", "header-secret-value", "second-header-secret", "rotated-secret-value"):
        assert secret not in serialized
    assert "Authorization" not in serialized


def test_echoed_secret_response_is_returned_but_never_persisted(tmp_path):
    payload = {"message": "Received extremely-private-credential"}
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json=payload))
    with client:
        assert client.get_json("https://example.test/works", headers={"x-api-key": "extremely-private-credential"}) == payload
    assert not list(tmp_path.glob("*.json"))
    assert "extremely-private-credential" not in json.dumps(client.events)
    assert any(event["event"] == "cache_skipped" for event in client.events)


@pytest.mark.parametrize("url,payload", [
    (
        "https://api.openalex.org/works/W1",
        {"id": "https://openalex.org/W1", "abstract_inverted_index": {
            "key": [0, 4], "token": [1], "secret": [2], "headers": [3],
        }},
    ),
    (
        "https://api.openalex.org/works?filter=cites:W1",
        {"results": [{"abstract_inverted_index": {"key": [0], "token": [1]}}]},
    ),
    (
        "https://api.crossref.org/works/10.1234/example",
        {"status": "ok", "message-type": "work", "message": {
            "reference": [{"key": "ref-0001", "DOI": "10.1234/cited"}],
        }},
    ),
    (
        "https://api.crossref.org/works",
        {"message-type": "work-list", "message": {"items": [
            {"reference": [{"key": "ref-0001"}]},
        ]}},
    ),
])
def test_public_metadata_keys_are_cached_and_replay_offline(tmp_path, url, payload):
    online, _ = client_for(tmp_path, lambda _: httpx.Response(200, json=payload))
    with online:
        assert online.get_json(url) == payload
    records = list(tmp_path.glob("*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text(encoding="utf-8"))["response"] == payload
    assert not any(event["event"] == "cache_skipped" for event in online.events)

    def unexpected(_):
        pytest.fail("Cached public metadata should replay without network access")

    offline, _ = client_for(tmp_path, unexpected, offline=True, max_requests=0)
    with offline:
        assert offline.get_json(url) == payload
    assert offline.request_count == 0
    assert offline.cache_hits == 1


@pytest.mark.parametrize("url,payload", [
    ("https://example.test/works", {"abstract_inverted_index": {"token": [0]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"token": "server-credential"}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"token": ["server-credential"]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"token": [True]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"token": [-1]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"token": [1.5]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"key": [0]}, "secret": "unknown-secret"}),
    ("https://example.test/works", {"message": {"reference": [{"key": "unknown-secret"}]}}),
    ("https://api.crossref.org/works", {"reference": [{"key": "unknown-secret"}]}),
    ("https://api.crossref.org/works", {"message": {"key": "unknown-secret"}}),
    ("https://api.crossref.org/works", {"message": {"reference": [{"key": {"value": "unknown-secret"}}]}}),
    ("https://api.crossref.org/works", {"message": {"reference": [{"key": "ref-1", "token": "unknown-secret"}]}}),
    ("https://api.crossref.org/works", {"message": {"reference": [{"key": "ref-1", "headers": {"Accept": "application/json"}}]}}),
    ("https://api.openalex.org/works", {"request_headers": {"X-Api-Key": "unknown-secret"}}),
])
def test_metadata_exceptions_do_not_allow_unknown_credentials_or_headers(tmp_path, url, payload):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json=payload))
    with client:
        assert client.get_json(url) == payload
    assert not list(tmp_path.glob("*.json"))
    assert any(event["event"] == "cache_skipped" for event in client.events)
    assert "unknown-secret" not in json.dumps(client.events)


@pytest.mark.parametrize("url,payload", [
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"private credential/value": [0]}}),
    ("https://api.openalex.org/works", {"abstract_inverted_index": {"private%20credential%2Fvalue": [0]}}),
    ("https://api.crossref.org/works", {"message": {"reference": [{"key": "ref-private credential/value"}]}}),
])
def test_actual_request_secrets_are_blocked_even_in_public_metadata_fields(tmp_path, url, payload):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json=payload))
    with client:
        assert client.get_json(url, headers={"x-api-key": "private credential/value"}) == payload
    assert not list(tmp_path.glob("*.json"))
    assert any(event["event"] == "cache_skipped" for event in client.events)
    assert "private credential/value" not in json.dumps(client.events)


def test_httpx_info_logging_redacts_credentials_without_disabling_logs(tmp_path, caplog):
    def respond(request):
        # Redaction must affect logging only, never the actual request.
        assert request.url.params["api_key"] == "synthetic-query-credential"
        assert request.url.params["access_token"] == "synthetic-access-credential"
        return httpx.Response(200, json={"ok": True})

    caplog.set_level(logging.INFO, logger="httpx")
    logger = logging.getLogger("httpx")
    original_handlers = list(logger.handlers)
    client, _ = client_for(tmp_path, respond)
    with client:
        client.get_json(
            "https://audit-user:audit-password@example.test/works?api_key=synthetic-query-credential",
            params={"access_token": "synthetic-access-credential", "search": "dialogue"},
        )
    logger.info("A useful diagnostic is still visible")
    assert logger.level == logging.INFO
    assert logger.handlers == original_handlers
    assert "HTTP Request: GET" in caplog.text
    assert "search=dialogue" in caplog.text
    assert "A useful diagnostic is still visible" in caplog.text
    for secret in ("synthetic-query-credential", "synthetic-access-credential", "audit-user", "audit-password"):
        assert secret not in caplog.text
        assert secret not in json.dumps(client.events)


def test_response_durations_measure_attempts_without_retry_wait(tmp_path):
    calls = 0

    def respond(_):
        nonlocal calls
        calls += 1
        clock.now += 0.25
        return httpx.Response(503 if calls == 1 else 200, json={"ok": True})

    client, clock = client_for(tmp_path, respond, retries=1)
    with client:
        client.get_json("https://example.test/works")
    responses = [event for event in client.events if event["event"] == "response"]
    assert [event["elapsed_seconds"] for event in responses] == pytest.approx([0.25, 0.25])
    assert clock.now == pytest.approx(1.5)


def test_failed_network_attempt_has_duration(tmp_path):
    def respond(request):
        clock.now += 0.75
        raise httpx.ConnectError("Synthetic failure", request=request)

    client, clock = client_for(tmp_path, respond, retries=0)
    with client, pytest.raises(SourceError):
        client.get_json("https://example.test/works")
    failures = [event for event in client.events if event["event"] == "request_failed"]
    assert len(failures) == 1
    assert failures[0]["elapsed_seconds"] == pytest.approx(0.75)
    assert failures[0]["attempt"] == 1


def test_offline_cache_hit_and_miss_never_use_transport(tmp_path):
    online, _ = client_for(tmp_path, lambda _: httpx.Response(200, json={"ok": True}))
    with online:
        online.get_json("https://example.test/known")

    def unexpected(_):
        pytest.fail("Offline client attempted network access")

    offline, _ = client_for(tmp_path, unexpected, offline=True, max_requests=0)
    with offline:
        assert offline.get_json("https://example.test/known") == {"ok": True}
        with pytest.raises(SourceError) as caught:
            offline.get_json("https://example.test/missing")
        assert caught.value.code == "offline_cache_miss"
    assert offline.request_count == 0
    assert offline.cache_hits == 1


def test_corrupt_cache_is_refetched_online(tmp_path):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json={"ok": True}))
    with client:
        client.get_json("https://example.test/known")
        next(tmp_path.glob("*.json")).write_text("broken JSON", encoding="utf-8")
        assert client.get_json("https://example.test/known") == {"ok": True}
    assert client.request_count == 2
    assert any(event["event"] == "cache_invalid" for event in client.events)


def test_retry_after_past_deadline_aborts_without_sleeping(tmp_path):
    client, clock = client_for(
        tmp_path, lambda _: httpx.Response(429, headers={"Retry-After": "3600"}), max_seconds=5,
    )
    with client, pytest.raises(BudgetExceeded) as caught:
        client.get_json("https://api.openalex.org/works")
    assert caught.value.code == "deadline_exceeded"
    assert client.request_count == 1
    assert clock.sleeps == []


def test_http_date_retry_after_is_supported():
    response = httpx.Response(429, headers={
        "Retry-After": format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True),
    })
    assert 28 < JsonHttpClient._retry_after(response, 1.0) <= 30


@pytest.mark.parametrize("host,minimum", [("api.openalex.org", 0.2), ("api.semanticscholar.org", 1.1)])
def test_per_host_spacing_and_cache_hits(tmp_path, host, minimum):
    attempts = []

    def respond(_):
        attempts.append(clock.now)
        return httpx.Response(200, json={"ok": True})

    client, clock = client_for(tmp_path, respond)
    with client:
        client.get_json(f"https://{host}/first")
        client.get_json(f"https://{host}/first")
        client.get_json(f"https://{host}/second")
    assert attempts == pytest.approx([0, minimum])
    assert client.request_count == 2
    assert client.cache_hits == 1


def test_throttle_does_not_cross_deadline(tmp_path):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json={}), max_seconds=1.0)
    with client:
        client.get_json("https://api.semanticscholar.org/first")
        with pytest.raises(BudgetExceeded):
            client.get_json("https://api.semanticscholar.org/second")
    assert client.request_count == 1


def test_network_error_is_retried_without_logging_exception_text(tmp_path):
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("private-proxy-credential", request=request)
        return httpx.Response(200, json={"ok": True})

    client, _ = client_for(tmp_path, respond)
    with client:
        assert client.get_json("https://example.test/works") == {"ok": True}
    assert client.request_count == 2
    assert "private-proxy-credential" not in json.dumps(client.events)


@pytest.mark.parametrize("body", ["not JSON", "[]", "null"])
def test_invalid_json_object_is_not_cached_or_retried(tmp_path, body):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, text=body))
    with client, pytest.raises(SourceError) as caught:
        client.get_json("https://example.test/works")
    assert caught.value.code == "invalid_json"
    assert client.request_count == 1
    assert not list(tmp_path.glob("*.json"))


def test_request_timeout_is_bounded_by_remaining_deadline(tmp_path):
    timeouts = []

    def respond(request):
        timeouts.append(request.extensions["timeout"])
        return httpx.Response(200, json={})

    client, clock = client_for(tmp_path, respond, timeout=20, max_seconds=3)
    clock.now = 2.5
    with client:
        client.get_json("https://example.test/works")
    assert all(value == pytest.approx(0.5) for value in timeouts[0].values())


def test_openalex_doi_resolution_then_incoming_citations(tmp_path):
    requests = []

    def respond(request):
        requests.append(request)
        if "/works/https://doi.org/" in request.url.path:
            return httpx.Response(200, json={"id": "https://openalex.org/W1"})
        return httpx.Response(200, json={"meta": {"count": 2}, "results": [{"id": "W2"}, {"id": "W3"}]})

    client, _ = client_for(tmp_path, respond)
    with client:
        result = OpenAlexSource(client, api_key="source-secret-value").citing_works("DOI:10.1234/example")
    assert requests[0].url.path.endswith("works/https://doi.org/10.1234/example")
    assert requests[1].url.params["filter"] == "cites:W1"
    assert all(request.headers["authorization"] == "Bearer source-secret-value" for request in requests)
    assert result == {"results": [{"id": "W2"}, {"id": "W3"}], "complete": True, "reason": "exhausted", "total": 2, "pages": 1}


def test_openalex_author_paging_retains_partial_results_on_budget(tmp_path):
    def respond(request):
        assert request.url.params["filter"] == "authorships.author.id:A1"
        assert request.url.params["per_page"] == "100"
        return httpx.Response(200, json={"meta": {"count": 250}, "results": [{"id": f"W{i}"} for i in range(100)]})

    client, _ = client_for(tmp_path, respond, max_requests=1)
    with client:
        result = OpenAlexSource(client).author_works("https://openalex.org/A1")
    assert len(result["results"]) == 100
    assert result["complete"] is False
    assert result["reason"] == "request_budget_exceeded"
    assert result["total"] == 250
    assert result["pages"] == 1


def test_openalex_successful_paging_and_limit_coverage(tmp_path):
    def respond(request):
        page = int(request.url.params["page"])
        per_page = int(request.url.params["per_page"])
        start = (page - 1) * per_page
        return httpx.Response(200, json={
            "meta": {"count": 150}, "results": [{"id": f"W{i}"} for i in range(start, min(start + per_page, 150))],
        })

    client, _ = client_for(tmp_path, respond)
    with client:
        source = OpenAlexSource(client)
        result = source.author_works("A1")
        truncated = source.citing_works("W1", limit=20)
    assert result["complete"] is True
    assert result["pages"] == 2
    assert len(result["results"]) == 150
    assert truncated["complete"] is False
    assert truncated["reason"] == "limit_reached"
    assert len(truncated["results"]) == 20


def test_openalex_page_cap_never_claims_complete(tmp_path):
    client, _ = client_for(tmp_path, lambda _: httpx.Response(200, json={
        "meta": {"count": 101}, "results": [{"id": f"W{i}"} for i in range(100)],
    }))
    with client:
        result = OpenAlexSource(client).author_works("A1", max_pages=1)
    assert result["complete"] is False
    assert result["reason"] == "max_pages"


def test_semantic_scholar_keeps_citing_paper_records_and_lookup_fields(tmp_path):
    requests = []
    citation_payload = {"offset": 0, "next": 20, "data": [{"citingPaper": {"paperId": "citing", "title": "Later paper"}}]}

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json=citation_payload if request.url.path.endswith("/citations") else {"paperId": "target"})

    client, _ = client_for(tmp_path, respond)
    with client:
        source = SemanticScholarSource(client, api_key="s2-private-credential")
        source.paper("https://doi.org/10.1234/example")
        assert source.citations("target") == citation_payload
        source.search("medical dialogue")
    assert requests[0].url.path.endswith("paper/DOI:10.1234/example")
    assert "references" in requests[0].url.params["fields"].split(",")
    assert "references" not in requests[1].url.params["fields"].split(",")
    assert {"authors", "externalIds", "title", "year", "venue", "openAccessPdf"}.issubset(requests[1].url.params["fields"].split(","))
    assert requests[2].url.path.endswith("/paper/search")
    assert all(request.headers["x-api-key"] == "s2-private-credential" for request in requests)
    assert "s2-private-credential" not in json.dumps(client.events)


def test_semantic_scholar_author_papers_follows_next_and_reuses_profile(tmp_path):
    offsets = []

    def respond(request):
        if request.url.path.endswith("/author/1390833791"):
            return httpx.Response(200, json={"authorId": "1390833791", "paperCount": 3})
        assert request.url.params["limit"] == "100"
        assert "references" not in request.url.params["fields"].split(",")
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        if offset == 0:
            return httpx.Response(200, json={"offset": 0, "next": 2, "data": [{"paperId": "p1"}, {"paperId": "p2"}]})
        return httpx.Response(200, json={"offset": 2, "data": [{"paperId": "p3"}]})

    client, _ = client_for(tmp_path, respond)
    with client:
        source = SemanticScholarSource(client)
        assert source.author("s2:1390833791")["paperCount"] == 3
        result = source.author_papers("https://www.semanticscholar.org/author/Lu-Chen/1390833791")
    assert result["complete"] is True
    assert result["reason"] == "exhausted"
    assert result["total"] == 3
    assert result["pages"] == 2
    assert offsets == [0, 2]
    assert client.cache_hits == 1
    assert client.request_count == 3


def test_semantic_scholar_author_papers_retains_budget_limited_pages(tmp_path):
    def respond(request):
        if request.url.path.endswith("/author/1"):
            return httpx.Response(200, json={"authorId": "1", "paperCount": 101})
        return httpx.Response(200, json={"next": 100, "data": [{"paperId": str(i)} for i in range(100)]})

    client, _ = client_for(tmp_path, respond, max_requests=2)
    with client:
        result = SemanticScholarSource(client).author_papers("1")
    assert len(result["results"]) == 100
    assert result["complete"] is False
    assert result["reason"] == "request_budget_exceeded"
    assert result["total"] == 101


@pytest.mark.parametrize("next_offset", [0, -1, "100", True])
def test_semantic_scholar_invalid_next_offset_cannot_loop(tmp_path, next_offset):
    def respond(request):
        if request.url.path.endswith("/author/1"):
            return httpx.Response(200, json={"authorId": "1", "paperCount": 2})
        return httpx.Response(200, json={"next": next_offset, "data": [{"paperId": "p1"}]})

    client, _ = client_for(tmp_path, respond)
    with client:
        result = SemanticScholarSource(client).author_papers("1")
    assert result["complete"] is False
    assert result["reason"] == "invalid_next_offset"
    assert client.request_count == 2
