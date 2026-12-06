from __future__ import annotations

import json

import httpx
import pytest

from scholar_a.http import JsonHttpClient, SourceError
from scholar_a.sources import OpenAlexSource


def client_for(tmp_path, handler, **kwargs):
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    return JsonHttpClient(
        tmp_path, transport=httpx.MockTransport(handler), retries=0,
        clock=lambda: now[0], sleep=sleep, **kwargs,
    )


def page_response(request, total=1000):
    size = int(request.url.params["per_page"])
    start = (int(request.url.params["page"]) - 1) * size
    return httpx.Response(200, json={
        "meta": {"count": total},
        "results": [{"id": f"https://openalex.org/W{index}", "raw_extra": True}
                    for index in range(start, min(start + size, total))],
    })


def test_batch_groups_namespaces_chunks_at_50_and_keeps_raw_records(tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        key, values = request.url.params["filter"].split(":", 1)
        assert request.url.params["per_page"] == "100"
        assert request.url.params["page"] == "1"
        chunks = values.split("|")
        assert len(chunks) <= 50
        if key == "doi":
            records = [{"doi": json.loads(value), "title": "Untouched title", "extra": [1, 2]} for value in chunks]
        else:
            assert key == "ids.openalex"
            records = [{"id": f"https://openalex.org/{value}", "extra": None} for value in chunks]
        return httpx.Response(200, json={"meta": {"count": len(records)}, "results": records})

    identifiers = [f"10.1234/paper-{index}" for index in range(51)]
    identifiers += ["W20", "https://openalex.org/w21", "DOI:10.1234/PAPER-0", "openalex:w20"]
    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).batch_works(identifiers)
    assert len(calls) == 3
    assert [len(call.url.params["filter"].split("|")) for call in calls] == [50, 1, 2]
    assert len(result["requested"]) == 53
    assert result["requested"][:2] == ["doi:10.1234/paper-0", "doi:10.1234/paper-1"]
    assert result["requested"][-2:] == ["openalex:W20", "openalex:W21"]
    assert len(result["results"]) == 53
    assert result["results"][0]["extra"] == [1, 2]
    assert result["missing"] == []
    assert result["complete"] is True
    assert result["reason"] == "exhausted"


def test_batch_never_matches_by_title_position_or_merged_id_suggestion(tmp_path):
    payload = {"meta": {"count": 1, "merged_ids": [
        {"id": "https://openalex.org/W2", "merge_into_id": "https://openalex.org/W3"},
    ]}, "results": [{"id": "https://openalex.org/W3", "doi": "https://doi.org/10.1234/other", "title": "Expected title"}]}
    with client_for(tmp_path, lambda _: httpx.Response(200, json=payload)) as client:
        result = OpenAlexSource(client).batch_works(["10.1234/requested", "W2"])
    assert result["missing"] == ["doi:10.1234/requested", "openalex:W2"]
    assert result["results"] == payload["results"] * 2
    assert result["batches"][1]["response"]["meta"]["merged_ids"] == payload["meta"]["merged_ids"]
    assert result["complete"] is False
    assert result["reason"] == "missing_identifiers"


def test_batch_special_doi_values_are_quoted_and_query_encoded_once(tmp_path):
    special = "10.1234/a,b+c|d&x=y#z?<tag>:v;2-0"

    def respond(request):
        assert request.url.path == "/works"
        assert request.url.fragment == ""
        assert set(request.url.params) == {"filter", "per_page", "page"}
        assert request.url.params["filter"] == f'doi:"https://doi.org/{special}"|"https://doi.org/10.1234/plain"'
        query = request.url.query.decode()
        assert "%26" in query and "%23" in query and "%2B" in query
        assert "%2526" not in query
        return httpx.Response(200, json={"results": [
            {"doi": f"https://doi.org/{special}"}, {"doi": "https://doi.org/10.1234/plain"},
        ]})

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).batch_works([special, "https://doi.org/10.1234/plain"])
    assert result["complete"] is True


def test_batch_decodes_percent_encoded_doi_url_without_double_encoding(tmp_path):
    def respond(request):
        assert request.url.params["filter"] == 'doi:"https://doi.org/10.1234/a,b"'
        return httpx.Response(200, json={"results": [{"doi": "https://doi.org/10.1234/a%2Cb"}]})

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).batch_works(["https://doi.org/10.1234/A%2CB"])
    assert result["requested"] == ["doi:10.1234/a,b"]
    assert result["missing"] == []


@pytest.mark.parametrize("identifier", ["a paper title", "A123", "pmid:123", '10.1234/a"b', "10.1234/a\\b", "https://doi.org/10.1234/a%20b", 12])
def test_invalid_batch_identifier_fails_before_any_request(tmp_path, identifier):
    with client_for(tmp_path, lambda _: pytest.fail("Invalid input used network")) as client:
        with pytest.raises(SourceError, match="Expected|cannot"):
            OpenAlexSource(client).batch_works(["W1", identifier])
        assert client.request_count == 0


@pytest.mark.parametrize("budget,expected_reason", [(80, "http_503"), (1, "request_budget_exceeded")])
def test_batch_failure_preserves_previous_records_and_marks_unattempted_ids_missing(tmp_path, budget, expected_reason):
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) > 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"results": [{"id": f"https://openalex.org/W{i}"} for i in range(50)]})

    with client_for(tmp_path, respond, max_requests=budget) as client:
        result = OpenAlexSource(client).batch_works([f"W{i}" for i in range(105)])
    assert len(result["results"]) == 50
    assert result["missing"] == [f"openalex:W{i}" for i in range(50, 105)]
    assert result["reason"] == expected_reason
    assert result["complete"] is False
    assert len(result["batches"]) == 1
    assert result["failures"][0]["reason"] == expected_reason
    assert len(calls) == min(2, budget)


def test_batch_first_request_failure_is_explicit_and_empty_input_uses_no_requests(tmp_path):
    with client_for(tmp_path, lambda _: httpx.Response(403)) as client:
        empty = OpenAlexSource(client).batch_works([])
        assert empty["complete"] is True
        assert empty["requested"] == empty["missing"] == empty["results"] == []
        assert client.request_count == 0
        failure = OpenAlexSource(client).batch_works(["W1"])
    assert failure["results"] == []
    assert failure["missing"] == ["openalex:W1"]
    assert failure["reason"] == "http_403"
    assert failure["complete"] is False


@pytest.mark.parametrize("metadata,reason", [({"count": 2}, "batch_truncated"), ({"timed_out": True}, "source_timed_out")])
def test_batch_reports_partial_source_even_when_requested_id_is_present(tmp_path, metadata, reason):
    with client_for(tmp_path, lambda _: httpx.Response(200, json={"meta": metadata, "results": [{"id": "https://openalex.org/W1"}]})) as client:
        result = OpenAlexSource(client).batch_works(["W1"])
    assert result["missing"] == []
    assert result["complete"] is False
    assert result["reason"] == reason


def test_citing_works_pages_to_exhaustion_with_publication_cutoff(tmp_path):
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.params["filter"] == "cites:W1,to_publication_date:2026-12-05"
        return page_response(request, total=230)

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=500, cutoff="2026-12-05", page_size=100, max_pages=5)
    assert [request.url.params["page"] for request in requests] == ["1", "2", "3"]
    assert len(result["results"]) == 230
    assert result["complete"] is True
    assert result["reason"] == "exhausted"
    assert result["total"] == 230
    assert result["pages"] == 3


def test_citing_limit_truncates_last_page_without_changing_page_stride(tmp_path):
    requests = []

    def respond(request):
        requests.append(request)
        return page_response(request)

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=250, page_size=100, max_pages=10)
    assert [request.url.params["per_page"] for request in requests] == ["100"] * 3
    assert len(result["results"]) == 250
    assert result["results"][-1]["id"] == "https://openalex.org/W249"
    assert result["complete"] is False
    assert result["reason"] == "limit_reached"


def test_citing_max_pages_is_independent_of_record_limit(tmp_path):
    with client_for(tmp_path, page_response) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=500, page_size=100, max_pages=2)
    assert len(result["results"]) == 200
    assert result["reason"] == "max_pages"
    assert result["pages"] == 2
    assert result["complete"] is False


def test_citing_later_failure_preserves_successful_page(tmp_path):
    def respond(request):
        return page_response(request) if request.url.params["page"] == "1" else httpx.Response(503)

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=500)
    assert len(result["results"]) == 100
    assert result["pages"] == 1
    assert result["reason"] == "http_503"
    assert result["complete"] is False


def test_citing_truncation_does_not_hide_partial_source_timeout(tmp_path):
    def respond(request):
        response = page_response(request)
        payload = response.json()
        if request.url.params["page"] == "2":
            payload["meta"]["timed_out"] = True
        return httpx.Response(200, json=payload)

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=150)
    assert len(result["results"]) == 150
    assert result["reason"] == "source_timed_out"
    assert result["complete"] is False


def test_batch_malformed_second_response_preserves_first_batch(tmp_path):
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, json={"results": [{"id": f"https://openalex.org/W{i}"} for i in range(50)]})
        return httpx.Response(200, json={"results": "not a list"})

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).batch_works([f"W{i}" for i in range(51)])
    assert len(result["results"]) == 50
    assert result["missing"] == ["openalex:W50"]
    assert result["reason"] == "invalid_response"
    assert result["complete"] is False


@pytest.mark.parametrize("overlap,reason,count", [(False, "repeated_page", 100), (True, "overlapping_page", 150)])
def test_citing_duplicate_pages_do_not_inflate_coverage(tmp_path, overlap, reason, count):
    def respond(request):
        start = 50 if overlap and request.url.params["page"] == "2" else 0
        ids = list(range(start, start + 100))
        if request.url.params["page"] == "2":
            ids.reverse()
        return httpx.Response(200, json={"meta": {"count": 200}, "results": [{"id": f"W{i}"} for i in ids]})

    with client_for(tmp_path, respond) as client:
        result = OpenAlexSource(client).citing_works("W1", limit=500)
    assert len(result["results"]) == count
    assert len({item["id"] for item in result["results"]}) == count
    assert result["pages"] == 2
    assert result["reason"] == reason
    assert result["complete"] is False


@pytest.mark.parametrize("kwargs", [
    {"page_size": 101}, {"page_size": 0}, {"page_size": True}, {"page_size": 2.5},
    {"max_pages": 0}, {"max_pages": True}, {"max_pages": 1.5},
    {"cutoff": "2026-02-30"}, {"cutoff": "20261205"}, {"cutoff": "2026-1-01"},
    {"cutoff": "2026-12-05,cites:W2"}, {"cutoff": 20261205},
])
def test_citing_invalid_bounds_and_cutoff_fail_before_request(tmp_path, kwargs):
    with client_for(tmp_path, lambda _: pytest.fail("Invalid input used network")) as client:
        with pytest.raises(ValueError):
            OpenAlexSource(client).citing_works("W1", **kwargs)
        assert client.request_count == 0


def test_citing_default_compatibility_and_cutoff_cache_isolation(tmp_path):
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.params["per_page"] == "20"
        assert request.url.params["page"] == "1"
        return page_response(request)

    with client_for(tmp_path, respond) as client:
        source = OpenAlexSource(client)
        default = source.citing_works("W1")
        source.citing_works("W1", cutoff="2026-12-05")
        source.citing_works("W1", cutoff="2026-12-04")
        source.citing_works("W1", cutoff="2026-12-05")
        assert client.request_count == 3
        assert client.cache_hits == 1
    assert requests[0].url.params["filter"] == "cites:W1"
    assert len(default["results"]) == 20
    assert default["reason"] == "limit_reached"
    assert len(list(tmp_path.glob("*.json"))) == 3
