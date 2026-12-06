"""Review packets must keep labels absent and retain the evaluation contract."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from scholar_a import evaluation as ev

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("prepare_member_a_review", ROOT / "scripts/prepare_member_a_review.py")
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)


@pytest.fixture
def frozen(tmp_path):
    payload = json.loads((ROOT / "evaluation/member-a-reference-v1.json").read_text(encoding="utf-8"))
    # Keep the real schema, but inject unmistakable model/operation prose to
    # prove they cannot enter the human packet even under source refresh.
    raw = {"data": {"first": {"operation": {"trigger": "MACHINE_HINT_SHOULD_NOT_BE_VISIBLE"},
                             "response": {"DOI": "10.5555/test", "URL": "https://example.org/paper",
                                          "note": "RAW_PROSE_SHOULD_NOT_BE_VISIBLE",
                                          "link": [{"URL": "https://example.org/private?api_key=DO_NOT_EXPORT"}]}}}}
    source = tmp_path / "data/source_snapshots.json"
    source.parent.mkdir()
    content = json.dumps(raw).encode()
    source.write_bytes(content)
    payload["input_sha256"] = {"data/source_snapshots.json": hashlib.sha256(content).hexdigest()}
    for case in payload["cases"]:
        case["source_locators"] = [{"file": "data/source_snapshots.json", "json_pointer": "/data/first"}]
        case["system_current"] = {"verdict": "MODEL_ANSWER_SHOULD_NOT_BE_VISIBLE"}
    reference_path = tmp_path / "reference.json"
    reference_path.write_text(json.dumps(payload), encoding="utf-8")
    return reference_path, tmp_path


def split_and_template(frozen):
    path, root = frozen
    reference, sha = ev.load_reference(path)
    annotations, _ = ev.make_templates(reference, sha)
    lock = annotations.split_lock.model_dump(mode="json")
    lock.update(status="locked", locked_by="synthetic owner", locked_at="2026-01-01T00:00:00Z", no_holdout_tuning=True)
    annotations.split_lock = ev.SplitLock.model_validate(lock)
    split = ev.SplitDocument(reference_sha256=sha, reference_version=reference.reference_version,
                            source_run_id=reference.source_run_id, created_at="2026-01-01T00:00:00Z", split_lock=annotations.split_lock)
    sp, ap = root / "split.json", root / "annotations.json"
    sp.write_text(split.model_dump_json(indent=2), encoding="utf-8")
    ap.write_text(annotations.model_dump_json(indent=2), encoding="utf-8")
    return sp, ap


def test_label_free_packet_uses_raw_locations_only_and_stays_pending(frozen):
    reference_path, root = frozen
    output = root / "packet"
    result = review.prepare_packet(reference_path, output, root=root)
    assert result["case_count"] == 24 and result["split_status"] == "proposed"
    combined = "\n".join(p.read_text(encoding="utf-8") for p in output.rglob("*") if p.is_file())
    for marker in ("MACHINE_HINT_SHOULD_NOT_BE_VISIBLE", "RAW_PROSE_SHOULD_NOT_BE_VISIBLE", "MODEL_ANSWER_SHOULD_NOT_BE_VISIBLE", "DO_NOT_EXPORT", "system_current"):
        assert marker not in combined
    packet = json.loads((output / "packet.json").read_text(encoding="utf-8"))
    assert len(list((output / "cases").glob("*.md"))) == 24
    assert all(card["labels"] is None and card["evidence"] == [] for card in packet["cases"])
    assert all(card["raw_source_locators"][0]["json_pointer"] == "/data/first/response" for card in packet["cases"])
    annotations = ev.AnnotationDocument.model_validate_json((output / "annotations.json").read_bytes())
    reference, sha = ev.load_reference(reference_path)
    _, predictions = ev.make_templates(reference, sha)
    assert ev.readiness(reference, sha, annotations, predictions, root=root)["counts"]["human_pending"] == 24
    assert "身份和日期没有保留案例" in combined
    for name, expected in result["files_sha256"].items():
        assert review.digest((output / name).read_bytes()) == expected


def test_locked_packet_copies_exact_empty_working_template(frozen):
    reference_path, root = frozen
    split, annotations = split_and_template(frozen)
    output = root / "packet"
    review.prepare_packet(reference_path, output, root=root, split_path=split, annotations_path=annotations)
    assert (output / "annotations.json").read_bytes() == annotations.read_bytes()
    assert (output / "split-lock.json").read_bytes() == split.read_bytes()
    text = (output / "README.md").read_text(encoding="utf-8")
    assert "../annotations.json" in text and "第二份真值" in text


@pytest.mark.parametrize("mutation", ["in_progress", "note", "question", "objects", "missing", "duplicate", "binding", "different_split"])
def test_refuses_annotation_contamination_or_contract_drift(frozen, mutation):
    reference_path, root = frozen
    split, annotations = split_and_template(frozen)
    content = json.loads(annotations.read_text(encoding="utf-8"))
    if mutation == "in_progress":
        content["cases"][0]["status"] = "in_progress"
    elif mutation == "note":
        content["cases"][0]["notes"] = "previous judgement"
    elif mutation == "question":
        content["cases"][0]["question"] = "altered question"
    elif mutation == "objects":
        content["cases"][0]["objects"][0]["name"] = "altered name"
    elif mutation == "missing":
        content["cases"].pop()
    elif mutation == "duplicate":
        content["cases"][-1] = copy.deepcopy(content["cases"][0])
    elif mutation == "binding":
        content["reference_sha256"] = "f" * 64
    else:
        content["split_lock"]["notes"] = "changed lock"
    annotations.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(ev.EvaluationError):
        review.prepare_packet(reference_path, root / "packet", root=root, split_path=split, annotations_path=annotations)
    assert not (root / "packet").exists()


def test_refuses_wrong_source_hash_before_writing(frozen):
    reference_path, root = frozen
    (root / "data/source_snapshots.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ev.EvaluationError, match="hash mismatch"):
        review.prepare_packet(reference_path, root / "packet", root=root)
    assert not (root / "packet").exists()


def test_refuses_split_leakage_and_overwrite(frozen):
    reference_path, root = frozen
    split, _ = split_and_template(frozen)
    value = json.loads(split.read_text(encoding="utf-8"))
    value["split_lock"]["assignments"]["identity-01"] = "holdout"
    split.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ev.EvaluationError, match="development seeds"):
        review.prepare_packet(reference_path, root / "packet", root=root, split_path=split)
    (root / "packet").mkdir()
    with pytest.raises(ev.EvaluationError, match="new directory"):
        review.prepare_packet(reference_path, root / "packet", root=root)


def test_no_unexpected_file_reads_or_network(frozen, monkeypatch):
    reference_path, root = frozen
    import socket
    def deny(*args, **kwargs):
        raise AssertionError("Review preparation cannot use network")
    monkeypatch.setattr(socket, "socket", deny)
    opened = []
    original = Path.read_bytes
    def tracked(path):
        opened.append(path.resolve())
        return original(path)
    monkeypatch.setattr(Path, "read_bytes", tracked)
    review.prepare_packet(reference_path, root / "packet", root=root)
    assert all(path == reference_path.resolve() or path == (root / "data/source_snapshots.json").resolve() or path.is_relative_to((root / "packet").resolve()) for path in opened)


def test_identity_locators_do_not_export_complete_profile_or_other_authors():
    raw = {"response": {"results": [{"url": "https://example.org/unrelated-paper", "authors": [
        {"name": "Lu Chen", "authorId": "123"}, {"name": "Other Author", "authorId": "999"}]}], "complete": False}}
    found = review.raw_urls(raw, identity=True)
    assert found == [("https://www.semanticscholar.org/author/123", "由同名作者标识生成的候选档案入口")]


def test_identity_prefers_raw_author_name_when_profile_display_name_is_garbled():
    raw = {"authorships": [{"raw_author_name": "Lu Chen", "author": {"display_name": "Chen L\ufffd\ufffd", "id": "https://openalex.org/A5100605099"}},
                          {"author": {"display_name": "Other Author", "id": "https://openalex.org/A9999"}}]}
    found = review.raw_urls(raw, identity=True)
    assert [url for url, _ in found] == ["https://openalex.org/A5100605099"]
    assert "原始署名 Lu Chen；平台显示 Chen L\ufffd\ufffd" in found[0][1]


def test_markdown_bytes_use_lf_and_one_final_newline(frozen):
    reference_path, root = frozen
    output = root / "packet"
    review.prepare_packet(reference_path, output, root=root)
    markdown = list(output.rglob("*.md"))
    assert len(markdown) == 25
    for path in markdown:
        content = path.read_bytes()
        assert b"\r\n" not in content
        assert content.endswith(b"\n") and not content.endswith(b"\n\n")
