import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import socket

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("work_families", ROOT / "scripts/analyze_work_families.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def paper(identifier, *, arxiv="2401.12345", title="A matched paper", names=("Alice Jones", "Bob Smith"), doi=None):
    row = {"paper_id": identifier, "external_ids": {"arxiv": arxiv}, "title": title,
           "authors": [{"name": name} for name in names], "candidate_selected": True,
           "selected_for_deep_read": True}
    if doi:
        row["external_ids"]["doi"] = doi
    return row


def test_explicit_id_title_and_full_author_agreement_is_metadata_only():
    pair = module.judge_pair(paper("doi:10.1234/a", doi="10.1234/a"), paper("arxiv:2401.12345v2"))
    assert pair["decision"] == "metadata_supported_family"
    assert pair["shared_arxiv"] == ["2401.12345"]
    assert pair["human_reviewed"] is False
    assert pair["citation_version_equivalence_verified"] is False


@pytest.mark.parametrize("right,reason", [
    (paper("arxiv:2401.12345", title="A different paper"), "title_conflict"),
    (paper("arxiv:2401.12345", names=("Alice Brown", "Bob White")), "author_list_insufficient_or_conflicting"),
    (paper("arxiv:2401.12345", names=()), "author_list_insufficient_or_conflicting"),
    (paper("doi:10.1234/b", doi="10.1234/b"), "multiple_publisher_dois"),
    (paper("arxiv:2501.12345", arxiv="2501.12345"), "missing_or_ambiguous_shared_arxiv"),
])
def test_shared_arxiv_alone_does_not_override_conflicts(right, reason):
    result = module.judge_pair(paper("doi:10.1234/a", doi="10.1234/a"), right)
    assert result["decision"] == "unresolved"
    assert reason in result["reasons"]


def test_author_variants_need_exact_names_in_addition_to_initial_compatibility():
    a = paper("x", names=("Alice Jones", "Bob Smith", "James A. Green"))
    b = paper("y", names=("Alice Jones", "Bob Smith", "J. Green"))
    assert module.author_check(a, b)["compatible"]
    b["authors"] = [{"name": n} for n in ("A. Jones", "B. Smith", "J. Green")]
    assert not module.author_check(a, b)["compatible"]


def test_preprint_doi_is_not_a_second_publisher_doi():
    a = paper("doi:10.1234/a", doi="10.1234/a")
    b = paper("arxiv:2401.12345", doi="10.48550/arxiv.2401.12345")
    assert module.judge_pair(a, b)["decision"] == "metadata_supported_family"
    b["external_ids"]["doi_alias_1"] = "10.1234/b"
    assert module.judge_pair(a, b)["decision"] == "unresolved"


def test_competing_shared_arxiv_partners_are_not_transitively_merged():
    a = paper("doi:10.1234/a", doi="10.1234/a")
    b, c = paper("arxiv:2401.12345"), paper("openalex:W123")
    pairs, mapping = module.analyze({"single_source": {"target": [a]}, "multisource": {"target": [b, c]}})
    assert len(pairs) == 2 and not mapping
    assert all("ambiguous_multiple_partners" in p["reasons"] for p in pairs)


def test_same_work_is_still_two_target_relations():
    a, b = paper("doi:10.1234/a", doi="10.1234/a"), paper("arxiv:2401.12345")
    arms = {"single_source": {"t1": [a], "t2": [a]}, "multisource": {"t1": [b], "t2": [b]}}
    pairs, mapping = module.analyze(arms)
    counts = module.compare(arms, mapping)
    assert len({p["family_id"] for p in pairs}) == 1
    assert counts["totals"]["all"]["shared"] == 2
    assert all(counts["per_target"][t]["all"]["shared"] == 1 for t in ("t1", "t2"))


def test_cross_target_doi_conflict_rejects_entire_family():
    a, b = paper("doi:10.1234/a", doi="10.1234/a"), paper("arxiv:2401.12345")
    c = paper("doi:10.1234/b", doi="10.1234/b")
    pairs, mapping = module.analyze({"single_source": {"t1": [a], "t2": [c]}, "multisource": {"t1": [b], "t2": [b]}})
    assert not mapping
    assert all("cross_target_publisher_doi_conflict" in p["reasons"] for p in pairs)


def test_projection_does_not_rerank_or_expand_selection():
    a, b = paper("doi:10.1234/a", doi="10.1234/a"), paper("arxiv:2401.12345")
    b["selected_for_deep_read"] = False
    arms = {"single_source": {"t": [a]}, "multisource": {"t": [b]}}
    before = copy.deepcopy(arms)
    _, mapping = module.analyze(arms)
    summary = module.compare(arms, mapping)
    assert summary["totals"]["selected"]["shared"] == 1
    assert summary["totals"]["deep"]["shared"] == 0
    assert arms == before


def test_real_frozen_data_runs_without_network_or_environment_file(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Network forbidden")
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    original = Path.read_bytes
    def guarded(path):
        assert path.name != ".env"
        assert "predictions" not in path.name and "annotations" not in path.name
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", guarded)
    out = tmp_path / "report"
    result = module.build(ROOT / "data/20261206-equal-request-experiment", ROOT / "data/20261206-api-cost-experiment", out)
    assert result["metadata_supported_alias_relations"] == 5
    assert result["distinct_supported_work_families"] == 4
    assert result["raw_key_statistics"]["totals"]["all"]["shared"] == 83
    assert result["family_key_statistics"]["totals"]["all"]["shared"] == 88
    assert result["family_key_statistics"]["totals"]["all"]["single_source_only"] == 72
    assert result["family_key_statistics"]["totals"]["all"]["multisource_only"] == 71
    with pytest.raises(ValueError, match="already exists"):
        module.build(ROOT / "data/20261206-equal-request-experiment", ROOT / "data/20261206-api-cost-experiment", out)


def test_tampered_arm_is_rejected_before_any_output(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    frozen = ROOT / "data/20261206-equal-request-experiment"
    for file in ("per-target-differences.json", "single_source-citing-papers.json"):
        shutil.copyfile(frozen / file, source / file)
    with (source / "single_source-citing-papers.json").open("ab") as stream:
        stream.write(b" ")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="hash mismatch"):
        module.build(source, tmp_path / "shared", tmp_path / "out")
    assert not (tmp_path / "out").exists()
