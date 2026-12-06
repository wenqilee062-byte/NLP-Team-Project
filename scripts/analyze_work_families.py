"""Offline, conservative work-family analysis of the frozen equal-request arms.

Metadata-supported families are not human labels or proof that two versions
contain identical reference lists. Formal identifiers and selections stay intact.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scholar_a.models import CitingPaper  # noqa: E402
from scholar_a.normalize import openalex_paper, s2_paper  # noqa: E402

ARMS = ("single_source", "multisource")
SLICES = {"all": None, "selected": "candidate_selected", "deep": "selected_for_deep_read"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def ids(row: dict, namespace: str) -> set[str]:
    values = [v for k, v in row["external_ids"].items()
              if k == namespace or k.startswith(namespace + "_alias_")]
    if row["paper_id"].startswith(namespace + ":"):
        values.append(row["paper_id"].split(":", 1)[1])
    normalized = set()
    for value in values:
        if namespace == "arxiv":
            value = re.sub(r"^(?:arxiv:|https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/)", "", value, flags=re.I)
            value = re.sub(r"\.pdf$", "", value, flags=re.I)
            value = re.sub(r"v\d+$", "", value, flags=re.I)
        elif namespace == "doi":
            value = re.sub(r"^(?:doi:|https?://(?:dx\.)?doi\.org/)", "", value, flags=re.I)
        normalized.add(value.strip().casefold().rstrip("/"))
    return normalized


def publisher_dois(row: dict) -> set[str]:
    return {v for v in ids(row, "doi") if not v.startswith("10.48550/arxiv.")}


def author_check(left: dict, right: dict) -> dict:
    """A conservative metadata consistency check, not person disambiguation.

    Require equal nonempty counts, surname+first-initial agreement in order,
    plus two exact full names (or the only name exactly equal). Initial-only
    agreement by itself can never admit a family.
    """
    a = [r["name"] for r in left["authors"]]
    b = [r["name"] for r in right["authors"]]
    exact = sum(compact(x) == compact(y) for x, y in zip(a, b))
    def signature(value):
        tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())
        return (tokens[-1], tokens[0][0]) if len(tokens) >= 2 else None
    pairs = [{"left": x, "right": y, "exact_name": compact(x) == compact(y),
              "surname_and_first_initial_match": signature(x) is not None and signature(x) == signature(y)}
             for x, y in zip(a, b)]
    sufficient = bool(a) and len(a) == len(b) and exact >= min(2, len(a)) and all(p["surname_and_first_initial_match"] for p in pairs)
    return {"compatible": sufficient, "left_count": len(a), "right_count": len(b),
            "exact_names_in_order": exact, "pairs": pairs,
            "meaning": "bibliographic consistency only; initial compatibility does not establish person identity"}


def judge_pair(left: dict, right: dict) -> dict:
    shared = sorted(ids(left, "arxiv") & ids(right, "arxiv"))
    authors = author_check(left, right)
    dois = sorted(publisher_dois(left) | publisher_dois(right))
    reasons = []
    if len(shared) != 1 or len(ids(left, "arxiv") | ids(right, "arxiv")) != 1:
        reasons.append("missing_or_ambiguous_shared_arxiv")
    if not compact(left["title"]) or compact(left["title"]) != compact(right["title"]):
        reasons.append("title_conflict")
    if len(dois) > 1:
        reasons.append("multiple_publisher_dois")
    if not authors["compatible"]:
        reasons.append("author_list_insufficient_or_conflicting")
    return {"decision": "unresolved" if reasons else "metadata_supported_family", "reasons": reasons,
            "shared_arxiv": shared, "publisher_dois": dois, "title_equal_after_normalization": compact(left["title"]) == compact(right["title"]),
            "authors": authors, "human_reviewed": False, "citation_version_equivalence_verified": False}


def compare(arms: dict, mapping: dict | None = None) -> dict:
    def keys(label, field, target=None):
        return {(t, (mapping or {}).get((t, r["paper_id"]), r["paper_id"]))
                for t, rows in arms[label].items() if target is None or t == target
                for r in rows if field is None or r[field]}
    def one(field, target=None):
        a, b = keys(ARMS[0], field, target), keys(ARMS[1], field, target)
        return {"single_source_count": len(a), "multisource_count": len(b), "shared": len(a & b),
                "single_source_only": len(a - b), "multisource_only": len(b - a), "union": len(a | b),
                "jaccard": len(a & b) / len(a | b) if a | b else None,
                "shared_keys": [list(k) for k in sorted(a & b)],
                "single_source_only_keys": [list(k) for k in sorted(a - b)],
                "multisource_only_keys": [list(k) for k in sorted(b - a)]}
    return {"totals": {name: one(field) for name, field in SLICES.items()},
            "per_target": {t: {name: one(field, t) for name, field in SLICES.items()} for t in arms[ARMS[0]]}}


def analyze(arms: dict) -> tuple[list[dict], dict]:
    pairs = []
    for target in arms[ARMS[0]]:
        for left in arms[ARMS[0]][target]:
            for right in arms[ARMS[1]][target]:
                if left["paper_id"] == right["paper_id"] or not ids(left, "arxiv") & ids(right, "arxiv"):
                    continue
                pairs.append({"target_paper_id": target, "single_source_id": left["paper_id"],
                              "multisource_id": right["paper_id"], **judge_pair(left, right)})
    # Never form a transitive family from competing links: a node must have one
    # proposed partner in this target, even if one of the links is unresolved.
    degree = Counter((p["target_paper_id"], p[k]) for p in pairs for k in ("single_source_id", "multisource_id"))
    for p in pairs:
        if any(degree[(p["target_paper_id"], p[k])] != 1 for k in ("single_source_id", "multisource_id")):
            p["decision"] = "unresolved"
            p["reasons"].append("ambiguous_multiple_partners")
    # A reused arXiv family must not quietly absorb another publisher DOI in a
    # different target slice. Targets remain separate relation keys regardless.
    for p in pairs:
        related = [q for q in pairs if set(p["shared_arxiv"]) & set(q["shared_arxiv"])]
        if len({doi for q in related for doi in q["publisher_dois"]}) > 1:
            p["decision"] = "unresolved"
            p["reasons"].append("cross_target_publisher_doi_conflict")
    mapping = {}
    for p in pairs:
        p["family_id"] = None
        if p["decision"] == "metadata_supported_family":
            family = "work-family:arxiv:" + p["shared_arxiv"][0]
            p["family_id"] = family
            for key in ("single_source_id", "multisource_id"):
                mapping[(p["target_paper_id"], p[key])] = family
    return pairs, mapping


def load_inputs(source: Path, shared: Path) -> tuple[dict, dict, dict]:
    """Verify frozen arm files and every source cache used for input provenance."""
    hashes = {}
    def read(path, expected=None):
        value = sha(path)
        if expected and value != expected:
            raise ValueError("Frozen input hash mismatch: " + path.name)
        hashes[path.resolve().relative_to(ROOT).as_posix()] = value
        return json.loads(path.read_text(encoding="utf-8"))
    differences = read(source / "per-target-differences.json")
    arms = {}
    for arm in ARMS:
        raw = read(source / f"{arm}-citing-papers.json", differences["input_sha256"][arm])
        if raw.get("run_role") != "experiment" or not isinstance(raw.get("data"), dict):
            raise ValueError("Expected an experiment relation artifact")
        arms[arm] = raw["data"]
        for target, rows in arms[arm].items():
            if len({r["paper_id"] for r in rows}) != len(rows):
                raise ValueError("Duplicate relation keys in arm")
            for row in rows:
                CitingPaper.model_validate(row)
                if row["target_paper_id"] != target:
                    raise ValueError("Relation group disagrees with target")
    if set(arms[ARMS[0]]) != set(arms[ARMS[1]]) or len(arms[ARMS[0]]) != 4:
        raise ValueError("Arms must cover the same four targets")
    source_report, shared_report = read(source / "report.json"), read(shared / "report.json")
    source_protocol = read(source / "protocol.json")
    read(shared / "protocol.json", source_protocol["shared_protocol_sha256"])
    cold = read(shared / "cold-observation.json")
    read(source / "new-page-observations.json")
    # Keep exact saved raw pointers, not derived audit statements as evidence.
    raw_index = {}
    for directory, manifest in ((shared, shared_report), (source, source_report)):
        for filename, expected in manifest["cache_file_sha256"].items():
            path = directory / "http-cache" / filename
            if Path(filename).name != filename:
                raise ValueError("Cache filename must be a basename")
            record = read(path, expected)
            url = record["request"]["url"]
            # Search responses are verified but excluded from this comparison.
            if directory == shared and not any(o["kind"] in {"oa_incoming", "s2_incoming"} and any(e.get("url") == url and e["event"] == "request" for e in o["events"]) for o in cold["operations"]):
                continue
            platform = "openalex" if "api.openalex.org" in url else "semantic_scholar"
            payload = record["response"]
            stamp = datetime.fromisoformat(record["retrieved_at"].replace("Z", "+00:00"))
            raw_rows = payload["results"] if platform == "openalex" else payload["data"]
            for i, raw in enumerate(raw_rows):
                if platform == "semantic_scholar":
                    raw = raw["citingPaper"]
                paper = (openalex_paper if platform == "openalex" else s2_paper)(raw, stamp, relation="incoming")
                identifier = paper.external_ids[platform]
                locator = {"file": path.resolve().relative_to(ROOT).as_posix(), "file_sha256": expected,
                           "json_pointer": f"/response/results/{i}" if platform == "openalex" else f"/response/data/{i}/citingPaper",
                           "source": platform, "retrieved_at": record["retrieved_at"], "request_url": url,
                           "source_title": paper.title, "source_authors": [a.name for a in paper.authors],
                           "source_external_ids": paper.external_ids, "source_year": paper.year,
                           "source_publication_date": paper.publication_date,
                           "source_publication_date_precision": paper.publication_date_precision,
                           "source_full_text_candidates": paper.full_text_candidates}
                raw_index.setdefault((platform, identifier), []).append(locator)
    return arms, hashes, raw_index


def build(source: Path, shared: Path, output: Path) -> dict:
    if output.exists() or output.is_symlink():
        raise ValueError("Output already exists; choose a new directory")
    arms, hashes, raw_index = load_inputs(source, shared)
    pairs, mapping = analyze(arms)
    def evidence(arm, target, paper_id):
        row = next(r for r in arms[arm][target] if r["paper_id"] == paper_id)
        locators = [loc for source in ("openalex", "semantic_scholar")
                    for loc in raw_index.get((source, row["external_ids"].get(source)), [])]
        matches = [loc for loc in locators if compact(loc["source_title"]) == compact(row["title"])
                   and [compact(n) for n in loc["source_authors"]] == [compact(a["name"]) for a in row["authors"]]
                   and ids(row, "arxiv").issubset({v.casefold() for k, v in loc["source_external_ids"].items() if k == "arxiv"})
                   and publisher_dois(row).issubset({v.casefold() for k, v in loc["source_external_ids"].items() if k == "doi"})
                   and row["year"] == loc["source_year"]]
        if not matches:
            raise ValueError("Alias member lacks matching raw title/author/arXiv provenance")
        return {"paper_id": paper_id, "title": row["title"], "authors": [a["name"] for a in row["authors"]],
                "external_ids": row["external_ids"], "year": row["year"], "publication_date": row["publication_date"],
                "publication_date_precision": row["publication_date_precision"],
                "raw_source_locators": matches,
                "version_scope": "publisher/preprint metadata association; exact v-number and full-text identity not verified"}
    for pair in pairs:
        pair["members"] = {arm: evidence(arm, pair["target_paper_id"], pair[arm + "_id"]) for arm in ARMS}
    raw, canonical = compare(arms), compare(arms, mapping)
    result = {"schema_version": "0.1", "artifact_type": "member_a_work_family_analysis", "run_role": "experiment",
              "created_at": datetime.now(UTC).isoformat(), "source_directory": source.resolve().relative_to(ROOT).as_posix(),
              "input_sha256": hashes, "script_sha256": sha(Path(__file__)), "network_requests": 0,
              "human_labels_read": False, "formal_ids_modified": False,
              "candidate_alias_relations": len(pairs),
              "metadata_supported_alias_relations": sum(p["decision"] == "metadata_supported_family" for p in pairs),
              "unresolved_alias_relations": sum(p["decision"] == "unresolved" for p in pairs),
              "distinct_supported_work_families": len({p["family_id"] for p in pairs if p["family_id"]}),
              "raw_key_statistics": raw, "family_key_statistics": canonical,
              "limitations": ["Same arXiv plus title/authors supports a metadata family, not independent human verification.",
                              "A work family does not prove two versions have the same references, dates, text, or citation meaning.",
                              "Relation keys always retain target_paper_id; cross-target relations are not merged.",
                              "Only explicit shared-arXiv candidates are linked; residual unseen aliases may remain.",
                              "Existing selection flags are compared after family projection; no ranking is rerun or quota migrated.",
                              "Post-hoc metadata analysis may overlap evaluation objects; frozen predictions and human labels are neither read nor revised, and these findings must not be relabelled as holdout gold.",
                              "No human quality, positive-impact, full-web recall or strategy superiority claim."]}
    output.mkdir(parents=True)
    for name, value in (("report.json", result), ("family-mapping.json", {"schema_version": "0.1", "pairs": pairs,
            "relation_mapping": [{"target_paper_id": t, "original_paper_id": p, "family_id": f} for (t, p), f in sorted(mapping.items())]})):
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/20261206-equal-request-experiment")
    parser.add_argument("--shared", type=Path, default=ROOT / "data/20261206-api-cost-experiment")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = build(args.source, args.shared, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Work-family analysis failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps({k: result[k] for k in ("candidate_alias_relations", "metadata_supported_alias_relations", "unresolved_alias_relations", "distinct_supported_work_families", "network_requests")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
