import importlib.util
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
spec = importlib.util.spec_from_file_location("metadata_continuation", Path(__file__).parents[1] / "scripts/continue_publication_metadata.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def item(title="Text-to-SQL", doi="10.1234/example", name="Lu"):
    return {"title": [title], "DOI": doi, "author": [{"given": name, "family": "Chen"}]}


def test_discovery_requires_exact_title_full_name_and_real_doi():
    assert module.exact_candidates("Text to SQL", [item()])
    assert not module.exact_candidates("Text to SQL", [item("Another paper"), item(name="L."), item(doi="not-doi")])


def test_same_title_multiple_dois_stays_ambiguous():
    assert len(module.exact_candidates("Text-to-SQL", [item(), item(doi="10.1234/another")])) == 2
    assert len(module.exact_candidates("Text-to-SQL", [item(), item(doi="10.1234/EXAMPLE")])) == 1


def test_resume_only_budget_stopped_public_allowed_urls():
    urls = ["https://api.crossref.org/works/10.1234/x", "https://api.datacite.org/dois/10.48550/arxiv.1"]
    issues = [{"reason": "request_budget_exceeded", "url": u} for u in urls * 2]
    issues += [{"reason": "request_budget_exceeded", "url": "https://example.org/secret"},
               {"reason": "http_404", "url": "https://api.crossref.org/works/missing"},
               {"reason": "request_budget_exceeded", "url": "https://api.crossref.org/works/a?api_key=secret"}]
    assert module.retry_urls(issues) == urls


def prepare_inputs(tmp_path):
    source, previous = tmp_path / "source", tmp_path / "previous"
    source.mkdir()
    previous.mkdir()
    pubs = [{"paper_id": "legacy:1", "title": "Text-to-SQL", "external_ids": {"doi": "10.1234/one"}},
            {"paper_id": "legacy:2", "title": "Missing DOI paper", "external_ids": {}}]
    checks = [{**p, "publisher_doi_lookup": p["external_ids"].get("doi"),
               "crossref_url": "https://api.crossref.org/works/10.1234/one" if p["external_ids"] else None,
               "status": "publisher_unavailable", "matched_authors": [], "human_reviewed": False} for p in pubs]
    def save(path, run_id, value):
        path.write_text(json.dumps({"run_id": run_id, "data": value}), encoding="utf-8")
    save(source / "publication_records.json", "formal", pubs)
    save(previous / "publication_checks.json", "previous", checks)
    save(previous / "issues.json", "previous", [{"url": checks[0]["crossref_url"], "reason": "request_budget_exceeded"}])
    save(previous / "manifest.json", "previous", {"source_run_id": "formal"})
    return source, previous


def test_continuation_keeps_canonical_ids_and_only_proposes_discovered_doi(tmp_path):
    source, previous = prepare_inputs(tmp_path)
    initial = (source / "publication_records.json").read_bytes()
    class Client:
        events = []
        request_count, cache_hits, max_requests, max_seconds = 3, 0, 80, 600
        def get_json(self, url):
            if "query.title=" in url:
                return {"message": {"items": [item("Missing DOI paper", "10.1234/proposed")]}}
            return {"message": item("Missing DOI paper" if "proposed" in url else "Text-to-SQL", url.split("/works/")[1])}
    output = tmp_path / "output"
    summary = module.run(source, previous, output, Client())
    assert summary["retry_retrieved"] == 1
    assert summary["identifier_discovery_status_counts"] == {"exact_title_doi_proposal": 1}
    updated = json.loads((output / "publication_checks.json").read_text())["data"]
    assert updated[0]["status"] == "publisher_name_only"
    assert updated[1]["external_ids"] == {}
    assert updated[1]["continuation_doi_proposal"] == "10.1234/proposed"
    assert all(not r["human_reviewed"] for r in updated)
    assert (source / "publication_records.json").read_bytes() == initial


def test_unavailable_retry_is_not_reported_as_absent(tmp_path):
    source, previous = prepare_inputs(tmp_path)
    class Client:
        events = []
        request_count, cache_hits, max_requests, max_seconds = 0, 0, 80, 600
        def get_json(self, url):
            raise module.SourceError("Offline", code="offline_cache_miss")
    output = tmp_path / "output"
    summary = module.run(source, previous, output, Client())
    assert summary["retry_retrieved"] == 0
    retries = json.loads((output / "retried_requests.json").read_text())["data"]
    assert retries[0]["reason"] == "offline_cache_miss"
    assert summary["identifier_discovery_status_counts"] == {"search_unavailable": 1}
