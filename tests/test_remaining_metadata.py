import importlib.util
import json
from pathlib import Path
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/resolve_remaining_metadata.py"
spec = importlib.util.spec_from_file_location("remaining_metadata", SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def fixture():
    p = {"paper_id": "arxiv:2001.12345", "title": "A matching work", "proposed_doi": "10.1234/test"}
    old = {"external_ids": {"arxiv": "2001.12345"}, "authors": [{"name": "Lu Chen"}, {"name": "Kai Yu"}]}
    cr = {"message": {"DOI": "10.1234/test", "title": ["A matching work"], "author": [{"given": "Lu", "family": "Chen"}, {"given": "Kai", "family": "Yu"}]}}
    dc = {"data": {"attributes": {"doi": "10.48550/arXiv.2001.12345", "titles": [{"title": "A matching work"}], "creators": [{"givenName": "Lu", "familyName": "Chen"}, {"givenName": "Kai", "familyName": "Yu"}]}}}
    return p, old, cr, dc


def test_complete_primary_metadata_accepts_locator_not_identity_or_version():
    r = m.assess_locator(*fixture())
    assert r["status"] == "accepted_locator"
    assert r["version_equivalence"] == "not_asserted"
    assert r["target_scholar_identity"] == "not_independently_verified"
    assert not r["human_reviewed"] and not r["original_id_changed"]


@pytest.mark.parametrize("field", ["title", "doi", "authors", "empty_authors"])
def test_mismatched_primary_record_stays_unresolved(field):
    p, old, cr, dc = fixture()
    if field == "title": dc["data"]["attributes"]["titles"] = [{"title": "different"}]
    elif field == "doi": cr["message"]["DOI"] = "10.1234/other"
    elif field == "authors": dc["data"]["attributes"]["creators"].reverse()
    else:
        dc["data"]["attributes"]["creators"] = [{}]
        cr["message"]["author"] = [{}]
    assert m.assess_locator(p, old, cr, dc)["status"] == "candidate_unresolved"


def test_original_author_disagreement_is_kept_without_changing_source():
    p, old, cr, dc = fixture()
    old["authors"][1]["name"] = "Somebody Else"
    r = m.assess_locator(p, old, cr, dc)
    assert r["status"] == "accepted_locator"
    assert r["original_author_name_disagreement"]
    assert old["authors"][1]["name"] == r["original_author_names"][1] == "Somebody Else"


def test_abstract_record_requires_exact_doi_and_title():
    payload = {"title": "A work", "externalIds": {"DOI": "10.1234/other"}, "abstract": "Example source text"}
    assert m.assess_abstract(payload, "semantic_scholar", "10.1234/test", "A work")["abstract"] is None
    payload["externalIds"]["DOI"] = "10.1234/test"
    assert m.assess_abstract(payload, "semantic_scholar", "10.1234/test", "A work")["status"] == "available"


def test_sparse_abstract_order_and_missing_field():
    p = {"doi": "https://doi.org/10.1234/test", "title": "A work", "abstract_inverted_index": {"second": [1], "first": [0]}}
    assert m.assess_abstract(p, "openalex", "10.1234/test", "A work")["abstract"] == "first second"
    p["abstract_inverted_index"] = None
    assert m.assess_abstract(p, "openalex", "10.1234/test", "A work")["status"] == "field_missing"


def test_refuses_existing_output_before_read_or_network(tmp_path):
    with pytest.raises(ValueError, match="new output"):
        m.run(tmp_path, tmp_path/"cache", offline=False, root=tmp_path)


def test_offline_refuses_changed_source_before_output(tmp_path):
    cache = tmp_path/"cache"; cache.mkdir()
    (tmp_path/"protocol.json").write_text(json.dumps({"input_sha256": {"unexpected.json": "0"*64}}))
    output = tmp_path/"out"
    with pytest.raises(ValueError, match="input changed"):
        m.run(output, cache, offline=True, root=tmp_path)
    assert not output.exists()


def test_real_frozen_replay_uses_no_network_or_env_file(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs): raise AssertionError("Network or env access forbidden")
    monkeypatch.setattr(m, "load_env_file", forbidden)
    monkeypatch.setattr("httpx.Client.get", forbidden)
    source = m.ROOT / "data/20261206-remaining-metadata-check"
    output = tmp_path / "replay"
    result = m.run(output, source/"http-cache", offline=True)
    assert result["network_attempts"] == 0 and result["cache_hits"] == 5
    for name in ("locator_supplements.json", "abstract_checks.json", "source_snapshots.json"):
        assert json.loads((output/name).read_bytes()) == json.loads((source/name).read_bytes())


def test_offline_refuses_corrupt_cache_before_output(tmp_path):
    source = m.ROOT / "data/20261206-remaining-metadata-check"
    cache = tmp_path / "cache"; cache.mkdir()
    (tmp_path/"protocol.json").write_bytes((source/"protocol.json").read_bytes())
    manifest = json.loads((source/"cache_hashes.json").read_bytes())
    name = next(iter(manifest))
    (tmp_path/"cache_hashes.json").write_text(json.dumps({name: manifest[name]}))
    (cache/name).write_text("{}")
    with pytest.raises(ValueError, match="cache changed"):
        m.run(tmp_path/"out", cache, offline=True)
    assert not (tmp_path/"out").exists()
