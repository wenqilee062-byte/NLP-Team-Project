"""Bounded, reproducible metadata pipeline. No LLM or positive-impact inference."""
from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from .http import JsonHttpClient, SourceError
from .identity import extract_orcid_dois, verify_identity
from .models import CitingPaper, Envelope, Paper, Provenance, Scholar
from .normalize import doi_key, note_missing, openalex_paper, publication_order, s2_paper, within_cutoff
from .ranking import deduplicate_papers, select_candidates, select_representatives
from .sources import OpenAlexSource, SemanticScholarSource


def _normal_name(value: str) -> str:
    return re.sub(r"\W", "", value.casefold())


def write_envelope(path: Path, data: Any, run_id: str, timestamp: datetime) -> None:
    path.write_text(Envelope[Any](run_id=run_id, created_at=timestamp, data=data).model_dump_json(indent=2) + "\n", encoding="utf-8")


class Pipeline:
    def __init__(self, config: dict, client: JsonHttpClient, output_dir: Path, *, mode: str = "pilot", strategy: str = "enhanced"):
        self.config, self.client, self.output_dir = config, client, output_dir
        self.mode, self.strategy = mode, strategy
        self.started = datetime.now(UTC)
        self.run_id = output_dir.name
        self.oa = OpenAlexSource(client, os.getenv("OPENALEX_API_KEY") or None)
        self.s2 = SemanticScholarSource(client, os.getenv("SEMANTIC_SCHOLAR_API_KEY") or os.getenv("S2_API_KEY") or None)
        self.operations: list[dict] = []
        self.raw: dict[str, Any] = {}
        self.issues: list[dict] = []
        self.timestamps: dict[str, datetime] = {}
        self.coverage: dict[str, Any] = {}
        self.orcid_dois: list[str] = []

    def call(self, name: str, function: Callable[[], dict], *, reason: str, target: str | None = None) -> dict | None:
        before = self.client.request_count
        event = {"operation_id": f"A{len(self.operations)+1:04}", "operation": name, "target": target, "trigger": reason,
                 "time": datetime.now(UTC).isoformat(), "citation_direction": "incoming" if "citing" in name else None}
        try:
            result = function()
            self.raw[event["operation_id"]] = {"operation": event, "response": result}
            event["status"] = "ok"
            latest = self.client.events[-1] if self.client.events else {}
            self.timestamps[name] = datetime.fromisoformat(latest.get("retrieved_at", latest.get("timestamp", self.started.isoformat())))
            return result
        except SourceError as error:
            event.update(status="failed", error_code=error.code, message=str(error))
            self.issues.append({"operation": name, "target": target, "reason": error.code, "message": str(error)})
            return None
        finally:
            event["network_attempts"] = self.client.request_count - before
            self.operations.append(event)

    def normalize(self, raw: dict, source: str, operation: str, *, relation: str | None = None, query: str | None = None) -> Paper | None:
        try:
            fn = openalex_paper if source == "openalex" else s2_paper
            paper = fn(raw, self.timestamps.get(operation, self.started), query=query, relation=relation)
            if not within_cutoff(paper, self.config["cutoff_date"]):
                self.issues.append({"operation": operation, "paper_id": paper.paper_id, "reason": "after_cutoff"})
                return None
            return paper
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            self.issues.append({"operation": operation, "reason": "invalid_metadata", "message": str(error)})
            return None

    def anchors_and_identity(self) -> tuple[Scholar, list[Paper]]:
        anchors: list[Paper] = []
        oa_matches, s2_matches = [], []
        identity_sources = []
        wanted_name = _normal_name(self.config["name"])
        for anchor in self.config["anchors"]:
            found = []
            for source, adapter in (("openalex", self.oa), ("semantic_scholar", self.s2)):
                op = f"anchor_{source}_{anchor['doi']}"
                fn = (lambda: adapter.work(anchor["doi"])) if source == "openalex" else (lambda: adapter.paper(anchor["doi"], include_references=False))
                raw = self.call(op, fn, reason="Resolve known publisher DOI and independently match target author", target=anchor["doi"])
                if raw is None:
                    continue
                paper = self.normalize(raw, source, op)
                if paper is None:
                    continue
                # Do not trust a lookup that returned a different work.
                if doi_key(paper.external_ids.get("doi", "")) != doi_key(anchor["doi"]):
                    self.issues.append({"operation": op, "reason": "anchor_doi_mismatch"})
                    continue
                matches = [a for a in paper.authors if _normal_name(a.name) == wanted_name]
                if len(matches) != 1:
                    self.issues.append({"operation": op, "reason": "ambiguous_anchor_author"})
                    continue
                (oa_matches if source == "openalex" else s2_matches).append(matches[0].external_ids.get(source))
                paper.contribution = anchor["contribution"]
                paper.selection_reason = "Team-verified publisher anchor used for development; final representatives require publication-record screening."
                found.append(paper)
                identity_sources.extend(paper.sources)
            if found:
                anchors.extend(deduplicate_papers(found))
        external = {"google_scholar": self.config["scholar_id"]}
        notes = []
        oa_set = set(filter(None, oa_matches))
        s2_set = set(filter(None, s2_matches))
        if len(oa_set) > 1:
            notes.append("OpenAlex assigns the two verified anchor authorships to conflicting author IDs; their profile ORCIDs are not accepted automatically.")
            self.issues.append({"reason": "openalex_author_conflict", "candidates": sorted(oa_set), "action": "Use verified ORCID + publisher identity, preserve database conflict"})
        for index, value in enumerate(sorted(oa_set)):
            external[f"openalex_candidate_{index+1}"] = value
        if len(s2_set) == 1 and len(s2_matches) == len(self.config["anchors"]):
            external["semantic_scholar"] = next(iter(s2_set))
            notes.append("Semantic Scholar author ID is consistent across both team-verified DOI anchors; this does not prove every profile publication belongs to the target.")
        orcid = self.config.get("verified_orcid")
        verified = False
        if orcid:
            op = "orcid_identity"
            record = self.call(op, lambda: self.client.get_json(f"https://pub.orcid.org/v3.0/{orcid}/record", headers={"Accept": "application/json"}), reason="User requires an ORCID linked to SJTU and target papers")
            publisher_doi = self.config["identity_publisher_doi"]
            publisher_op = "publisher_identity"
            publisher = self.call(publisher_op, lambda: self.client.get_json(f"https://api.crossref.org/works/{publisher_doi}"), reason="Cross-check the same named author's ORCID and SJTU affiliation in publisher metadata")
            if record and publisher:
                verified, check_notes = verify_identity(record, publisher, self.config["name"], orcid, self.config["institution"])
                notes.extend(check_notes)
                identity_sources.append(Provenance(source="orcid", url=f"https://pub.orcid.org/v3.0/{orcid}/record", retrieved_at=self.timestamps[op], relation="Public name and works; not a verified employment claim"))
                identity_sources.append(Provenance(source="crossref", url=f"https://api.crossref.org/works/{publisher_doi}", retrieved_at=self.timestamps[publisher_op], relation="Publisher metadata links the same author's name, ORCID and SJTU affiliation"))
                if verified:
                    self.orcid_dois = extract_orcid_dois(record)
            if not verified:
                self.issues.append({"reason": "orcid_identity_needs_review", "orcid": orcid})
        candidate_id = self.config.get("semantic_scholar_author_candidate")
        if verified and "semantic_scholar" not in external and candidate_id:
            op = "identity_gap_author_publications"
            records = self.call(op, lambda: self.s2.author_papers(candidate_id, max_pages=self.config["max_author_pages"]),
                                reason="Anchor singleton lookups failed: cross-check the candidate profile against both exact anchor DOIs and authorships")
            matched_dois = set()
            for raw in (records or {}).get("results", []):
                paper = self.normalize(raw, "semantic_scholar", op)
                if paper and any(a.external_ids.get("semantic_scholar") == candidate_id and _normal_name(a.name) == wanted_name for a in paper.authors):
                    matched_dois.add(paper.external_ids.get("doi"))
            if {doi_key(a["doi"]) for a in self.config["anchors"]}.issubset(matched_dois):
                external["semantic_scholar"] = candidate_id
                notes.append("The candidate S2 author profile was checked against the exact DOI and target authorship of both anchors after singleton lookup failures; profile completeness is not assumed.")
                identity_sources.append(Provenance(source="semantic_scholar", url=f"https://api.semanticscholar.org/graph/v1/author/{candidate_id}/papers", retrieved_at=self.timestamps[op], relation="Same author ID and name present in both exact publisher DOI anchors"))
            else:
                self.issues.append({"reason": "s2_candidate_profile_unverified", "candidate": candidate_id})
        if not verified:
            notes.append("Final author-level publication harvesting/selection requires confirmed ORCID identity; known publisher anchors can still be investigated.")
        return Scholar(author_id="local:chen-lu-sjtu", name=self.config["name"], institution=self.config["institution"], homepage=self.config["homepage"],
                       orcid=orcid if verified else None, external_ids=external, identity_status="verified" if verified else "needs_review",
                       identity_sources=identity_sources, identity_notes=notes), deduplicate_papers(anchors)

    def publications(self, scholar: Scholar) -> list[Paper]:
        if scholar.identity_status != "verified":
            self.coverage["publications"] = {"complete": False, "reason": "identity_review_required", "results": 0}
            return []
        op = "author_publications_semantic_scholar"
        author_id = scholar.external_ids.get("semantic_scholar")
        records = self.call(op, lambda: self.s2.author_papers(author_id, max_pages=self.config["max_author_pages"]),
                            reason="Harvest candidate publications from the profile cross-checked against both publisher anchors") if author_id else None
        self.coverage["publications"] = {"complete": False, "scope": "Partial, source-specific publication candidates. Individual profile membership is not publisher-confirmed authorship."}
        self.coverage["publications"]["semantic_scholar"] = {k: v for k, v in (records or {"complete": False, "reason": "source_unavailable"}).items() if k != "results"}
        result = []
        for raw in (records or {}).get("results", []):
            paper = self.normalize(raw, "semantic_scholar", op)
            if not paper:
                continue
            matches = [a for a in paper.authors if a.external_ids.get("semantic_scholar") == author_id and _normal_name(a.name) == _normal_name(scholar.name)]
            if len(matches) != 1:
                self.issues.append({"reason": "profile_authorship_mismatch", "paper_id": paper.paper_id, "action": "Excluded from publication candidates"})
                continue
            result.append(paper)
        # Public ORCID works supplement an older/incomplete author profile.
        for doi in self.orcid_dois:
            op = "orcid_work_openalex_" + doi
            raw = self.call(op, lambda d=doi: self.oa.work(d), reason="Supplement publication candidates using a verified ORCID's public DOI list")
            if raw:
                paper = self.normalize(raw, "openalex", op)
                if paper and doi_key(paper.external_ids.get("doi") or paper.external_ids.get("arxiv_doi", "")) == doi_key(doi) and any(_normal_name(a.name) == _normal_name(scholar.name) for a in paper.authors):
                    result.append(paper)
                else:
                    self.issues.append({"reason": "orcid_work_metadata_mismatch", "doi": doi})
        unique = deduplicate_papers(result)
        self.coverage["publications"].update(normalized_count=len(result), unique_count=len(unique), orcid_doi_count=len(self.orcid_dois))
        return unique

    def citations(self, target: Paper) -> list[CitingPaper]:
        pool: list[CitingPaper] = []
        target_id = target.paper_id
        cap = self.config["candidate_limit"]
        raw_oa: dict | None = None
        oa_id = target.external_ids.get("openalex")
        s2_id = target.external_ids.get("semantic_scholar")
        self.coverage[target_id] = {}

        def add(raw: dict, source: str, operation: str, confirmed: bool, method: str, query: str | None = None):
            paper = self.normalize(raw, source, operation, relation="incoming" if confirmed else "unverified_search_hit", query=query)
            if paper is None or len(deduplicate_papers([target, paper])) == 1:
                return
            order = publication_order(paper, target)
            if order == "earlier":
                self.issues.append({"reason": "citation_date_conflict", "paper_id": paper.paper_id, "target": target_id})
                confirmed = False
            provenance = [s.model_copy(update={"relation": (s.relation or "") + f"; chronological_order={order}"}) for s in paper.sources]
            values = paper.model_dump()
            values["sources"] = provenance
            pool.append(CitingPaper(**values, citing_id=paper.paper_id, target_paper_id=target_id, chronological_order=order,
                                    relation_status="database_confirmed" if confirmed else "needs_verification", discovery_methods=[method]))

        lookup_doi = target.external_ids.get("doi") or target.external_ids.get("arxiv_doi")
        if not oa_id and lookup_doi:
            op = "resolve_openalex_target_" + target_id
            raw_oa = self.call(op, lambda: self.oa.work(lookup_doi), reason="Resolve selected representative in incoming-citation source", target=target_id)
            resolved = self.normalize(raw_oa, "openalex", op) if raw_oa else None
            if resolved and len(deduplicate_papers([target, resolved])) == 1:
                oa_id = resolved.external_ids.get("openalex")
            elif resolved:
                self.issues.append({"reason": "target_lookup_mismatch", "source": "openalex", "target": target_id})
        if oa_id:
            op = "citing_openalex_" + target_id
            retrieval = {"limit": self.config.get("discovery_limit", cap)}
            if "discovery_limit" in self.config:
                retrieval.update(cutoff=self.config["cutoff_date"], page_size=self.config.get("source_page_size", 100),
                                 max_pages=self.config.get("discovery_max_pages", 5))
            response = self.call(op, lambda: self.oa.citing_works(oa_id, **retrieval), reason="Bounded incoming citation harvest; final candidate/deep-read limits are separate", target=target_id)
            if response:
                self.coverage[target_id]["openalex"] = {k: v for k, v in response.items() if k != "results"}
                for raw in response["results"]:
                    add(raw, "openalex", op, True, "openalex_incoming")
        if self.strategy in {"multisource", "enhanced"}:
            if not s2_id:
                op = "resolve_s2_target_" + target_id
                response = self.call(op, lambda: self.s2.paper(lookup_doi or target_id, include_references=False), reason="Resolve selected representative in supplementary source", target=target_id)
                resolved = self.normalize(response, "semantic_scholar", op) if response else None
                if resolved and len(deduplicate_papers([target, resolved])) == 1:
                    s2_id = resolved.external_ids.get("semantic_scholar")
                elif resolved:
                    self.issues.append({"reason": "target_lookup_mismatch", "source": "semantic_scholar", "target": target_id})
            if s2_id:
                op = "citing_s2_" + target_id
                response = self.call(op, lambda: self.s2.citations(s2_id, limit=cap), reason="Complement baseline with a second incoming-citation source", target=target_id)
                if response:
                    rows = response.get("data", [])
                    self.coverage[target_id]["semantic_scholar"] = {"observed": len(rows), "complete": response.get("next") is None, "next": response.get("next")}
                    for entry in rows:
                        add(entry.get("citingPaper") or {}, "semantic_scholar", op, True, "s2_incoming")
            # Complementary queries never count as citation edges unless raw references link the target.
            anchor = next((a for a in self.config["anchors"] if doi_key(a["doi"]) == target.external_ids.get("doi")), None)
            queries = list(dict.fromkeys((anchor or {}).get("aliases", [target.title])))[:2] if self.strategy == "enhanced" else []
            for query in queries:
                op = f"search_openalex_{target_id}_{query}"
                response = self.call(op, lambda q=query: self.oa.search_works(q, limit=5), reason="PaSa-inspired complementary query; verify edge separately", target=target_id)
                if response:
                    for raw in response["results"]:
                        confirmed = bool(oa_id and f"https://openalex.org/{oa_id}" in raw.get("referenced_works", []))
                        add(raw, "openalex", op, confirmed, "title_alias_search", query)
        merged = deduplicate_papers(pool)
        for paper in merged:
            paper.chronological_order = publication_order(paper, target)
            if paper.chronological_order == "earlier":
                paper.relation_status = "needs_verification"
        deep_limit = self.config.get("deep_read_limits", {}).get(target.external_ids.get("doi"), self.config["deep_read_limit"])
        if self.mode == "pilot":
            deep_limit = min(5, deep_limit)
        ranked = select_candidates(merged, limit=cap, deep_read_limit=deep_limit)
        for paper in ranked:
            note_missing(paper)
        self.coverage[target_id].update(raw_records=len(pool), unique_relations=len(ranked), candidate_selected=sum(p.candidate_selected for p in ranked),
                                        selected_for_deep_read=sum(p.selected_for_deep_read for p in ranked),
                                        relation_unverified=sum(p.relation_status == "needs_verification" for p in ranked))
        self.coverage[target_id]["chronology_unresolved"] = sum(p.chronological_order in {"unknown", "same_year_order_unknown"} for p in ranked)
        return ranked

    def run(self) -> dict:
        self.output_dir.mkdir(parents=True, exist_ok=False)
        scholar, anchors = self.anchors_and_identity()
        publications: list[Paper] = []
        if self.mode == "full":
            publications = self.publications(scholar)
            pool = deduplicate_papers([*anchors, *publications])
            confirmed_dois = self.config.get("representative_dois", [])
            representatives = []
            if confirmed_dois and scholar.identity_status == "verified":
                for doi in confirmed_dois:
                    doi = doi_key(doi)
                    matching = [p for p in pool if p.external_ids.get("doi") == doi]
                    if not matching or not matching[0].external_ids.get("openalex"):
                        op = "team_selected_representative_" + doi
                        raw = self.call(op, lambda d=doi: self.oa.work(d), reason="Resolve a team-confirmed representative DOI and verify target authorship", target=doi)
                        paper = self.normalize(raw, "openalex", op) if raw else None
                        if paper and paper.external_ids.get("doi") == doi and sum(_normal_name(a.name) == _normal_name(scholar.name) for a in paper.authors) == 1:
                            matching = [p for p in deduplicate_papers([paper, *pool]) if p.external_ids.get("doi") == doi]
                    if matching:
                        chosen = matching[0].model_copy(deep=True)
                        chosen.contribution = self.config.get("representative_contributions", {}).get(doi, chosen.contribution)
                        chosen.selection_reason = "Team confirmed four-paper comparison after inspecting publication candidates; selected for Text-to-SQL/dialogue coverage, maturity and comparable accessible evidence. Not a positive-impact label."
                        representatives.append(chosen)
                    else:
                        self.issues.append({"reason": "team_representative_unresolved", "doi": doi})
            elif publications:
                representatives = select_representatives(pool, limit=self.config["representative_limit"], cutoff_year=int(self.config["cutoff_date"][:4]))
        else:
            wanted_doi = doi_key(self.config["anchors"][0]["doi"])
            representatives = [p for p in anchors if p.external_ids.get("doi") == wanted_doi][:1]
        for paper in [*publications, *representatives]:
            note_missing(paper)
        citing = {paper.paper_id: self.citations(paper) for paper in representatives}
        outputs = {"scholar": scholar, "representative_papers": representatives, "citing_papers": citing,
                   "publication_records": publications, "retrieval_log": self.operations, "source_snapshots": self.raw,
                   "coverage": self.coverage, "review_queue": self.issues, "http_events": self.client.events,
                   "run_config": self.config}
        for name, data in outputs.items():
            write_envelope(self.output_dir / f"{name}.json", data, self.run_id, self.started)
        expected = 1 if self.mode == "pilot" else self.config["representative_limit"]
        manifest = {"mode": self.mode, "strategy": self.strategy, "cutoff_date": self.config["cutoff_date"],
                    "run_role": self.config.get("run_role", "delivery"),
                    "discovery_limit_per_target": self.config.get("discovery_limit", self.config["candidate_limit"]),
                    "offline": getattr(self.client, "offline", False),
                    "identity_status": scholar.identity_status, "representatives": len(representatives),
                    "representative_selection_status": "development_sample" if self.mode == "pilot" else ("team_confirmed" if self.config.get("representative_dois") else "provisional_rule_selection"),
                    "total_deep_read_limit": self.config.get("total_deep_read_limit", 30),
                    "per_target_deep_read_limits": {p.paper_id: min(5, self.config["deep_read_limit"]) if self.mode == "pilot" else self.config.get("deep_read_limits", {}).get(p.external_ids.get("doi"), self.config["deep_read_limit"]) for p in representatives},
                    "candidate_selected": sum(p.candidate_selected for group in citing.values() for p in group),
                    "selected_for_deep_read": sum(p.selected_for_deep_read for group in citing.values() for p in group),
                    "network_attempts": self.client.request_count, "cache_hits": self.client.cache_hits,
                    "duration_seconds": round((datetime.now(UTC) - self.started).total_seconds(), 3),
                    "request_budget": self.config["max_requests"], "time_budget_seconds": self.config["max_seconds"],
                    "issues": len(self.issues), "llm_calls": 0, "paid_model_cost": 0,
                    "status": ("experiment_completed" if self.config.get("run_role") == "experiment" else "ready_for_metadata_handoff") if scholar.identity_status == "verified" and len(representatives) == expected and all(any(p.candidate_selected and p.relation_status == "database_confirmed" for p in group) for group in citing.values()) else "partial",
                    "limitations": ["Metadata candidates only: citation intent, full text and citer honors belong to B.",
                                    "A declared relation is database-confirmed, not a full-text-confirmed positive citation.",
                                    "Known seed papers are development inputs, not an independent evaluation set.",
                                    "Publication/profile and candidate-pool coverage is bounded and source-specific."]}
        write_envelope(self.output_dir / "manifest.json", manifest, self.run_id, self.started)
        return manifest
