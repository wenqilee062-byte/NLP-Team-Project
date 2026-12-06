"""Compare three sampling policies over one frozen, already-normalized pool.

No HTTP, environment credentials, models, new citation discovery or production
ranking changes are involved. Outputs are derived experiments, not B's queue.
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
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.models import CitingPaper, Envelope, Paper  # noqa: E402
from scholar_a.normalize import doi_key  # noqa: E402
from scholar_a.ranking import (  # noqa: E402
    _stable_key, _team_proxy, deduplicate_papers, select_candidates,
)


POLICIES = ("current", "no_recency_tiebreak", "year_balanced")
DEEP_LIMITS = {
    "10.18653/v1/2021.acl-long.198": 10,
    "10.18653/v1/d18-1299": 10,
    "10.1609/aaai.v34i05.6250": 5,
    "10.18653/v1/2021.naacl-main.441": 5,
}
INPUT_FILES = ("citing_papers.json", "representative_papers.json", "manifest.json")
POLICY_DEFINITIONS = {
    "current": "Reuse production select_candidates unchanged: confirmed relation, unseen known year, unseen institution/author-set proxy, full-text link, descending year, stable title/IDs.",
    "no_recency_tiebreak": "Remove only the descending-year component from the current candidate key. Keep unseen-year and team-proxy preferences, full-text preference, stable title/IDs, and the same deep-read rule.",
    "year_balanced": "Confirmed relations first. Within a relation-status tier, choose an available known-year bucket with the fewest selections in that tier; break equal bucket counts by ascending year. Within the bucket prefer an unseen team proxy, a full-text link, then stable title/IDs. Unknown-year records wait until known-year records in their tier are exhausted. Deep-read rule is unchanged.",
    "shared_deep_read_rule": "Within selected database-confirmed candidates, prefer supplied full-text links, preserve candidate order within equal availability, then allocate 10/10/5/5 slots.",
}
TITLE_HINT_RULES = {
    "survey_title_hint": r"\bsurvey\b|综述",
    "review_title_hint": r"\breview\b",
    "benchmark_title_hint": r"\bbenchmark(?:s|ing)?\b",
    "dataset_or_corpus_title_hint": r"\bdataset(?:s)?\b|\bcorpus\b|\bcorpora\b",
    "book_or_chapter_title_hint": r"\bbook\b|\bchapter\b",
    "thesis_title_hint": r"\bthesis\b|\bdissertation\b",
    "proceedings_title_hint": r"\bproceedings\b",
    "preprint_title_hint": r"\bpreprint\b|\barxiv\b",
}
WARNINGS = [
    "All policies are derived experiments on the same frozen pool; none changes the production default or formal 80/30 handoff allocation.",
    "There is no human semantic gold standard. Selection counts, year balance, links and ID changes do not establish precision, recall, positive impact or better candidate quality.",
    "No retrieval or model was run. This is not a speed, API-cost or model-cost ablation.",
    "year_balanced is a coverage policy, not a one-component ablation: ascending-year ties favor older buckets in an unfinished cycle, and unknown-year records are postponed within their relation tier.",
    "The unchanged deep-read rule can favor early candidate positions after link availability is tied; balanced candidates do not guarantee balanced deep-read slots.",
    "Title hints are overlapping literal keyword matches, not verified document types or semantic labels. no_type_hint does not mean a research article; books/chapters can have no title hint.",
    "Full-text URLs and provenance URLs are supplied metadata; no accessibility, actual reading or citation text was verified.",
    "IDs are compared inside one fixed deduplicated pool. Alias/version mistakes already present in that pool remain possible; relation-ID differences are not new independent papers, teams or positive cases.",
    "Institution/author-set diversity is a proxy and does not establish independent research teams. Same citing papers can have separate relations to different target papers.",
]


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def title_type_hints(title: str) -> list[str]:
    hints = [label for label, pattern in TITLE_HINT_RULES.items() if re.search(pattern, title, re.IGNORECASE)]
    return hints or ["no_type_hint"]


def select_policy(papers: list[CitingPaper], policy: str, *, limit: int = 20, deep_read_limit: int = 10) -> list[CitingPaper]:
    """Reuse production identity/merge helpers; alter candidate ordering only."""
    if policy not in POLICIES:
        raise ValueError("Unknown ranking policy")
    if limit < 0 or deep_read_limit < 0:
        raise ValueError("Selection limits must be non-negative")
    if policy == "current":
        return select_candidates(papers, limit=limit, deep_read_limit=deep_read_limit)
    remaining = deduplicate_papers(papers)
    for paper in remaining:
        paper.candidate_selected = paper.selected_for_deep_read = False
    selected: list[CitingPaper] = []
    years: set[int] = set()
    teams: set[tuple[str, ...]] = set()
    year_counts: Counter[tuple[str, int]] = Counter()
    while remaining and len(selected) < limit:
        def key(paper: CitingPaper) -> tuple:
            team = _team_proxy(paper)
            confirmed = paper.relation_status == "database_confirmed"
            common = (-(bool(team) and team not in teams), -bool(paper.full_text_candidates),
                      *_stable_key(paper), paper.target_paper_id, paper.citing_id)
            if policy == "no_recency_tiebreak":
                return (-confirmed, -(paper.year is not None and paper.year not in years), *common)
            return (
                -confirmed, paper.year is None,
                year_counts[(paper.relation_status, paper.year)] if paper.year is not None else 0,
                paper.year if paper.year is not None else 0, *common,
            )
        paper = min(remaining, key=key)
        remaining.remove(paper)
        paper.candidate_selected = True
        paper.selection_reason = f"Derived experiment policy={policy}; candidate allocation only, not a quality or impact label."
        selected.append(paper)
        if paper.year is not None:
            years.add(paper.year)
            year_counts[(paper.relation_status, paper.year)] += 1
        team = _team_proxy(paper)
        if team:
            teams.add(team)
    confirmed_rows = [paper for paper in selected if paper.relation_status == "database_confirmed"]
    confirmed_rows.sort(key=lambda paper: not bool(paper.full_text_candidates))
    for paper in confirmed_rows[:deep_read_limit]:
        paper.selected_for_deep_read = True
    for paper in selected:
        paper.selection_reason += f" Derived deep-read slot={paper.selected_for_deep_read}; no reading performed."
    remaining.sort(key=lambda paper: (*_stable_key(paper), paper.target_paper_id, paper.citing_id))
    for paper in remaining:
        paper.selection_reason = f"Derived experiment policy={policy}; outside the candidate allocation, retained in the pool."
    return selected + remaining


def relation_id(paper: CitingPaper) -> str:
    return f"{paper.target_paper_id} <- {paper.citing_id}"


def _ids(rows: list[CitingPaper], field: str) -> list[str]:
    return [relation_id(paper) for paper in rows if getattr(paper, field)]


def metrics(rows: list[CitingPaper]) -> dict:
    years = Counter(str(p.year) if p.year is not None else "unknown" for p in rows)
    hints = Counter(hint for p in rows for hint in title_type_hints(p.title))
    chronology = Counter(p.chronological_order for p in rows)
    return {
        "relations": len(rows), "confirmed": sum(p.relation_status == "database_confirmed" for p in rows),
        "years": dict(sorted(years.items())), "known_year_coverage": len({p.year for p in rows if p.year is not None}),
        "title_type_hints": dict(sorted(hints.items())),
        "unknownchrono": sum(p.chronological_order in {"unknown", "same_year_order_unknown"} for p in rows),
        "chronology": dict(sorted(chronology.items())),
        "with_fulltext_link": sum(bool(p.full_text_candidates) for p in rows),
        "distinct_fulltext_urls": len({url for p in rows for url in p.full_text_candidates}),
        "with_provenance_link": sum(any(source.url for source in p.sources) for p in rows),
        "distinct_provenance_urls": len({source.url for p in rows for source in p.sources}),
    }


def _selected_record(paper: CitingPaper) -> dict:
    return {
        "relation_id": relation_id(paper), "target_paper_id": paper.target_paper_id,
        "citing_id": paper.citing_id, "paper_id": paper.paper_id, "title": paper.title,
        "year": paper.year, "external_ids": paper.external_ids, "relation_status": paper.relation_status,
        "chronological_order": paper.chronological_order, "derived_deep_read_slot": paper.selected_for_deep_read,
        "title_type_hints": title_type_hints(paper.title), "full_text_candidates": paper.full_text_candidates,
        "sources": [source.model_dump(mode="json") for source in paper.sources],
    }


def load_input(run_dir: Path) -> tuple[dict, dict[str, list[CitingPaper]], dict[str, int], dict[str, str]]:
    raw, hashes = {}, {}
    for filename in INPUT_FILES:
        content = (run_dir / filename).read_bytes()
        raw[filename] = Envelope[Any].model_validate_json(content)
        hashes[filename] = hashlib.sha256(content).hexdigest()
    if len({envelope.run_id for envelope in raw.values()}) != 1:
        raise ValueError("Input artifacts must belong to one run_id")
    manifest = raw["manifest.json"].data
    if not isinstance(manifest, dict) or manifest.get("run_role") != "experiment":
        raise ValueError("Use a frozen experiment run, not the formal handoff queue")
    representatives = raw["representative_papers.json"].data
    groups = raw["citing_papers.json"].data
    if not isinstance(representatives, list) or not isinstance(groups, dict):
        raise ValueError("Invalid representative or citation container")
    targets = [Paper.model_validate(paper) for paper in representatives]
    limits, titles, found_dois = {}, {}, set()
    for target in targets:
        doi = doi_key(target.external_ids.get("doi", ""))
        if doi not in DEEP_LIMITS or doi in found_dois or target.paper_id in limits:
            raise ValueError("Expected four distinct approved representative DOIs and IDs")
        found_dois.add(doi)
        limits[target.paper_id] = DEEP_LIMITS[doi]
        titles[target.paper_id] = target.title
    if found_dois != set(DEEP_LIMITS) or set(groups) != set(limits):
        raise ValueError("All four approved targets and exactly their citation groups are required")
    if manifest.get("per_target_deep_read_limits") != limits or manifest.get("total_deep_read_limit") != 30:
        raise ValueError("Source allocation must be 10/10/5/5 and total 30")
    parsed = {}
    for target_id, raw_rows in groups.items():
        if not isinstance(raw_rows, list):
            raise ValueError("Each target group must be a list")
        rows = [CitingPaper.model_validate(row) for row in raw_rows]
        if any(p.target_paper_id != target_id for p in rows) or len({p.citing_id for p in rows}) != len(rows):
            raise ValueError("Mismatched target reference or duplicate relation ID")
        if any(p.selected_for_deep_read and (not p.candidate_selected or p.relation_status != "database_confirmed") for p in rows):
            raise ValueError("Deep-read rows must be confirmed candidates")
        if len(deduplicate_papers(rows)) != len(rows):
            raise ValueError("Input must already be deduplicated by the production rule")
        if sum(p.candidate_selected for p in rows) != 20 or sum(p.selected_for_deep_read for p in rows) != limits[target_id]:
            raise ValueError("Frozen comparison requires the saved 20 candidates and 10/10/5/5 deep-read allocation")
        parsed[target_id] = rows
    if manifest.get("candidate_selected") != 80 or manifest.get("selected_for_deep_read") != 30:
        raise ValueError("Source manifest must agree with the 80/30 saved selections")
    source = {
        "run_id": raw["citing_papers.json"].run_id, "directory": str(run_dir.resolve()),
        "input_sha256": hashes, "source_input_bundle_sha256": _hash(hashes),
        "hash_scope": "Three frozen input files; bundle hash is SHA256 of their sorted filename-to-SHA256 mapping.",
        "cutoff_date": manifest.get("cutoff_date"), "role": manifest["run_role"],
    }
    return source, parsed, limits, titles


def _changes(before: list[str], after: list[str]) -> dict:
    left, right = set(before), set(after)
    return {"added": sorted(right - left), "removed": sorted(left - right), "unchanged_count": len(left & right)}


def build_comparison(run_dir: Path) -> dict:
    source, groups, limits, titles = load_input(run_dir.resolve())
    policies = {}
    for policy in POLICIES:
        per_target, all_selected, all_deep = {}, [], []
        for target_id, rows in groups.items():
            ranked = select_policy(rows, policy, limit=20, deep_read_limit=limits[target_id])
            # A policy may alter ordering/reasons/flags only, not the fixed pool.
            metadata = lambda values: {relation_id(p): p.model_dump(exclude={"candidate_selected", "selected_for_deep_read", "selection_reason"}) for p in values}
            if metadata(ranked) != metadata(rows):
                raise ValueError("A policy changed frozen metadata, identity or relation status")
            candidate_ids = _ids(ranked, "candidate_selected")
            deep_ids = _ids(ranked, "selected_for_deep_read")
            if policy == "current" and (candidate_ids != _ids(rows, "candidate_selected") or deep_ids != _ids(rows, "selected_for_deep_read")):
                raise ValueError("Current production selection no longer reproduces saved candidate/deep IDs and ordering")
            selected = [p for p in ranked if p.candidate_selected]
            deep = [p for p in ranked if p.selected_for_deep_read]
            if len(selected) != 20 or len(deep) != limits[target_id]:
                raise ValueError("A policy failed to preserve the agreed selection counts")
            per_target[target_id] = {
                "title": titles[target_id], "deep_read_limit": limits[target_id],
                "candidate_metrics": metrics(selected), "deep_metrics": metrics(deep),
                "candidate_relation_ids": candidate_ids, "deep_relation_ids": deep_ids,
                "selected_records": [_selected_record(p) for p in selected],
            }
            all_selected.extend(selected)
            all_deep.extend(deep)
        policies[policy] = {
            "per_target": per_target, "candidate_metrics": metrics(all_selected), "deep_metrics": metrics(all_deep),
            "input_citing_papers_sha256": source["input_sha256"]["citing_papers.json"],
        }
    comparisons = {}
    for policy in POLICIES[1:]:
        per_target = {}
        for target_id in groups:
            previous, current = policies["current"]["per_target"][target_id], policies[policy]["per_target"][target_id]
            per_target[target_id] = {
                "candidates": _changes(previous["candidate_relation_ids"], current["candidate_relation_ids"]),
                "deep": _changes(previous["deep_relation_ids"], current["deep_relation_ids"]),
            }
        comparisons[f"current_to_{policy}"] = {
            "per_target": per_target,
            "candidate_ids_added": sum(len(value["candidates"]["added"]) for value in per_target.values()),
            "candidate_ids_removed": sum(len(value["candidates"]["removed"]) for value in per_target.values()),
            "deep_ids_added": sum(len(value["deep"]["added"]) for value in per_target.values()),
            "deep_ids_removed": sum(len(value["deep"]["removed"]) for value in per_target.values()),
        }
    project = Path(__file__).resolve().parents[1]
    return {
        "schema_version": "0.1", "artifact_type": "ranking_policy_comparison", "derived_experiment": True,
        "created_at": datetime.now(UTC).isoformat(), "source": source,
        "network_attempts": 0, "model_calls": 0, "reads_credentials": False, "modifies_formal_queue": False,
        "current_reproduces_saved_80_30": True, "all_policies_share_identical_pool": True,
        "pool_metrics": metrics([p for rows in groups.values() for p in rows]),
        "policy_definitions": POLICY_DEFINITIONS, "title_hint_regexes": TITLE_HINT_RULES,
        "metric_scope": "Totals count target-specific relations; title hints are multi-label and need not sum to relation count.",
        "allocation": {"candidate_per_target": 20, "deep_per_target": limits, "total_candidates": 80, "total_deep": 30},
        "code_sha256": {name: hashlib.sha256((project / "src" / "scholar_a" / name).read_bytes()).hexdigest()
                        for name in ("ranking.py", "normalize.py", "models.py")}
                        | {"compare_ranking_policies.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        "policies": policies, "comparisons": comparisons, "warnings": WARNINGS,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=Path("data/20261206-paged-experiment"))
    parser.add_argument("--output", type=Path, required=True, help="New JSON report outside run/handoff directories")
    args = parser.parse_args(argv)
    try:
        run_dir, output = args.run_dir.resolve(), args.output.resolve()
        if output.exists() or output.is_symlink():
            raise ValueError("Output exists; choose a new filename")
        if output == run_dir or run_dir in output.parents or any(
            (parent / "manifest.json").is_file() or (parent / "reading_queue.json").is_file() for parent in output.parents
        ):
            raise ValueError("Comparison must not be written into a source run or handoff directory")
        report = build_comparison(run_dir)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(output), "derived_experiment": True, "current_reproduces_saved_80_30": True, "network_attempts": 0}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
