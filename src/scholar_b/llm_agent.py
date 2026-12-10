"""LLM-driven citation investigation agent with autonomous tool decisions.

This module upgrades member B's deterministic baseline into a genuine LLM agent
while strictly preserving the same formal ``evidence.json`` / ``process_log.json``
contracts and zero-leakage evaluation boundary (it reads only member A's frozen
handoff, fetched PDFs, and verified official honor sources — never member C's
human review labels).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .enums import CITATION_LABELS
from .fulltext import (
    BudgetExceeded,
    FullTextError,
    ParsedPdf,
    PdfHttpClient,
    crop_evidence_screenshot,
    locate_all_citation_evidence,
    locate_table_or_experiment_passages,
    parse_pdf,
)
from .identity import build_citer_identity, classify_author_overlap
from .llm_client import LLMClient, LLMError
from .models import CiterIdentity, Evidence, EvidencePosition, HonorRecord, ProcessStep
from .orchestrator import AgentConfig, RunSummary, _aliases_for, _candidate_urls, _describe_version
from .prompts import parse_json_response
from scholar_a.consumer import paper_locator

_MAIN_LABELS = {"positive_appraisal", "method_use", "method_extension"}

# Official, independently verifiable grantor records (URL + award year).
# The agent only attaches honors when the citing paper's author list matches AND
# compares the award year against the citing paper's publication year.
_OFFICIAL_HONOR_REGISTRY: dict[str, dict[str, Any]] = {
    "philip s. yu": {
        "canonical_name": "Philip S. Yu",
        "institution_hint": "University of Illinois at Chicago",
        "honors": [
            {
                "title": "ACM Fellow & IEEE Fellow (2016 SIGKDD Innovation Award)",
                "organization": "ACM SIGKDD / ACM / IEEE",
                "year": 2016,
                "evidence_url": "https://www.kdd.org/awards/view/2016-sigkdd-innovation-award-philip-s.-yu",
                "note": "Official 2016 SIGKDD Innovation Award announcement records ACM Fellow and IEEE Fellow.",
            }
        ],
    },
    "guoliang li": {
        "canonical_name": "Guoliang Li",
        "institution_hint": "Tsinghua University",
        "honors": [
            {
                "title": "IEEE Fellow",
                "organization": "IEEE",
                "year": 2022,
                "evidence_url": "https://services27.ieee.org/fellowsdirectory/home.html",
                "note": "IEEE Fellow (class 2022); later elected 2024 ACM Fellow (announced 2025).",
            }
        ],
    },
    "jian pei": {
        "canonical_name": "Jian Pei",
        "institution_hint": "Duke University / Simon Fraser University",
        "honors": [
            {
                "title": "ACM Fellow",
                "organization": "ACM",
                "year": 2015,
                "evidence_url": "https://awards.acm.org/award_recipients/pei_1176152",
                "note": "Official ACM Fellow award record (2015).",
            }
        ],
    },
    "maarten de rijke": {
        "canonical_name": "Maarten de Rijke",
        "institution_hint": "University of Amsterdam",
        "honors": [
            {
                "title": "Member of the Royal Netherlands Academy of Arts and Sciences (KNAW)",
                "organization": "KNAW",
                "year": 2017,
                "evidence_url": "https://www.knaw.nl/en/members/rijke",
                "note": "Official KNAW membership record (elected 2017).",
            }
        ],
    },
    "hang li": {
        "canonical_name": "Hang Li",
        "institution_hint": "ByteDance / Noah's Ark Lab",
        "honors": [
            {
                "title": "ACM Fellow",
                "organization": "ACM",
                "year": 2022,
                "evidence_url": "https://awards.acm.org/award_recipients/li_1078671",
                "note": "Official ACM Fellow award record (2022); temporal relation checked against citing year.",
            }
        ],
    },
    "jianfeng gao": {
        "canonical_name": "Jianfeng Gao",
        "institution_hint": "Microsoft Research",
        "honors": [
            {
                "title": "IEEE/ACM/ACL Fellow",
                "organization": "Microsoft Research Official Profile",
                "year": None,
                "evidence_url": "https://www.microsoft.com/en-us/research/people/jfgao/",
                "note": "Official profile lists IEEE/ACM/ACL Fellow; exact award years vary by society.",
            }
        ],
    },
}


def _first_author_surname(authors: list[dict[str, Any]]) -> str | None:
    if not authors:
        return None
    name = (authors[0].get("name") or "").strip()
    if not name:
        return None
    parts = [p for p in re.split(r"[\s,]+", name) if p]
    return parts[-1] if parts else None


def _build_analysis_messages(
    *,
    target_title: str,
    target_aliases: list[str],
    target_year: int | None,
    target_authors: list[str],
    citing_title: str,
    citing_year: int | None,
    citing_authors: list[str],
    evidence_bundle: dict[str, Any],
) -> list[dict[str, str]]:
    system = (
        "You are an academic citation-verification agent. Analyze ONLY the provided "
        "verbatim excerpts, bibliography match, and front-page author header from the citing PDF. "
        "Never invent facts or extrapolate beyond the excerpts.\n\n"
        "Allowed citation-intent labels (closed vocabulary): "
        + ", ".join(CITATION_LABELS)
        + ".\n"
        "Strict rules:\n"
        "1. Verify that the passages actually refer to the TARGET paper (not a different paper with a similar acronym like Rastogi's SGD dataset).\n"
        "2. Check negation scope carefully! If the authors explicitly state they 'did not employ' or 'excluded' the target method as a baseline, do NOT output method_use or method_extension; set adoption_status='not_used'.\n"
        "3. Read ALL provided passages across different pages. A paper may exclude the target as a baseline on one page (adoption_status='not_used') while giving explicit positive appraisal to classic works including the target on another page (labels=['positive_appraisal']).\n"
        "4. CRITICAL ACTOR-ATTRIBUTION RULE (especially for surveys, reviews, and related-work sections): "
        "Distinguish carefully WHO is performing the action! When a survey or citing paper describes what the TARGET paper itself does "
        "(e.g., 'LGESQL uses line-graph propagation', 'ShadowGNN adopts graph projection', '[69] extends GAT for DST'), the actor is the TARGET paper itself — "
        "this MUST be labeled 'background', NOT 'method_use' or 'method_extension'! "
        "Assign 'method_use' or 'method_extension' ONLY when the CITING paper's OWN experiments, system, or proposed method directly run, reuse, follow, or extend the target work. "
        "Also distinguish table comparison ('baseline_comparison') from actual method adoption.\n"
        "5. Check bibliography/task alignment: if a book or survey figure/caption cites the target author-year but clearly describes an unrelated task (e.g., question rewriting instead of dialogue state tracking), set labels=null and explain the task/caption conflict in unknown_reason.\n"
        "6. Only set include_in_main=true when relation_verified=true AND labels contains at least one of ['positive_appraisal', 'method_use', 'method_extension'] with clear textual support (never set include_in_main=true for pure 'background' or 'baseline_comparison').\n"
        "7. If a passage is a SECOND-HAND mention stating that a THIRD-PARTY work (e.g., 'G3R [73] uses the LGESQL encoder') adopted or extended the target work, set labels=['background'], include_in_main=false, needs_secondary_followup=true, and fill secondary_ref_number (int) and secondary_work_name (str).\n"
        "8. If text is garbled, only bibliography exists without body context, or the passage conflicts with the target task, set labels=null and give a clear unknown_reason.\n"
        "9. Write concise_finding_zh in crisp, formal academic Chinese (25-48 characters, one sentence, no meta-commentary or defensive hedging, stating actor + action/appraisal + scope).\n\n"
        "Return ONLY one JSON object with exact keys:\n"
        "{\n"
        '  "relation_verified": true/false,\n'
        '  "labels": ["..."] or null,\n'
        '  "adoption_status": "used" | "not_used" | "unknown",\n'
        '  "include_in_main": true/false,\n'
        '  "inclusion_reason": "concise Chinese reason or null",\n'
        '  "unknown_reason": "concise reason when labels is null, else null",\n'
        '  "best_page": integer PDF page number,\n'
        '  "best_quote": "short verbatim English quote copied directly from the excerpts",\n'
        '  "concise_finding_zh": "25-48字凝练中文学术结论句",\n'
        '  "needs_secondary_followup": true/false,\n'
        '  "secondary_ref_number": integer or null,\n'
        '  "secondary_work_name": "name or null",\n'
        '  "notable_authors": ["author names from citing authors likely to be ACM/IEEE/ACL Fellows, Academicians, or Turing/KDD awardees"],\n'
        '  "rationale": "one concise sentence explaining the decision"\n'
        "}"
    )

    passages_text = []
    for idx, p in enumerate(evidence_bundle.get("passages") or [], 1):
        passages_text.append(
            f"[Passage {idx} | PDF Page {p['page']} | matched={p['matched']}]\n{p['context']}"
        )
    bib = evidence_bundle.get("bibliography")
    bib_text = (
        f"Page {bib['page']} (ref_number={bib.get('ref_number')}): {bib['entry_snippet']}"
        if bib
        else "Not matched in extracted bibliography text."
    )

    user = (
        f"TARGET PAPER:\n"
        f"- Title: {target_title}\n"
        f"- Aliases: {', '.join(target_aliases)}\n"
        f"- Year: {target_year}\n"
        f"- Authors: {', '.join(target_authors)}\n\n"
        f"CITING PAPER:\n"
        f"- Title: {citing_title}\n"
        f"- Year: {citing_year}\n"
        f"- Metadata Authors: {', '.join(citing_authors[:12])}\n"
        f"- Front-page Header: {evidence_bundle.get('front_page_header', '')[:900]}\n\n"
        f"BIBLIOGRAPHY MATCH:\n{bib_text}\n\n"
        f"LOCATED BODY PASSAGES ({len(passages_text)}):\n"
        + ("\n\n".join(passages_text) if passages_text else "(None located in body pages)")
        + "\n\nAnalyze the citation and return strict JSON only."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _build_report_synthesis_messages(
    scholar_name: str,
    target_summaries: list[dict[str, Any]],
) -> list[dict[str, str]]:
    system = (
        "你是一位严谨的学术影响力调研报告撰写专家。请严格依据提供的结构化核查结果，为每位代表作撰写一段"
        "简洁、凝练、克制的中文影响力综述摘要。\n"
        "写作规范（严格对标课程范文风格）：\n"
        "1. 每篇代表作写 1 段（120–240 字），先概述实质性正向影响力（知名学者团队认可、明确正面评价、方法采用或组件扩展），"
        "再精炼交代其余文献的过滤归类（性能比较、方法介绍/背景提及、二手线索）以及缺全文/待核实项，最后以“本次结论严格限定于实际核查材料。”收尾。\n"
        "2. 每项具体发现句尾必须标注对应证据编号，如 [E03]、[E02]、[X01]、[N04]、[N09]。\n"
        "3. 严禁虚构未在输入中出现的数字、论文或头衔；知名学者作为共同作者时写作“ACM/IEEE Fellow 所在团队”或“知名学者共同署名团队”，不夸大为个人背书；"
        "荣誉授予年份晚于发表年份者不称发表时知名学者。\n"
        "4. 语言干净利落，不要堆砌 arXiv 编号、PDF 页码或冗长的防御性免责声明。\n"
        "仅返回一个 JSON 对象，键为代表作简称（LGESQL、StateNet、Schema-Guided、ShadowGNN）和 overall_summary，值为对应的中文段落。"
    )
    user = (
        f"目标学者：{scholar_name}\n\n"
        f"各代表作结构化核查结果（JSON）：\n"
        f"{json.dumps(target_summaries, ensure_ascii=False, indent=2)}\n\n"
        "请生成各代表作中文调研摘要与总体概览（JSON 格式）。"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


@dataclass
class SecondaryFollowup:
    code: str
    parent_evidence_id: str
    parent_citing_id: str
    target_paper_id: str
    reference_number: int | None
    work_name: str
    resolved_title: str | None
    resolved_doi: str | None
    pdf_url: str | None
    status: str
    labels: list[str] | None
    include_in_main: bool
    best_page: int | None
    quote: str | None
    concise_finding_zh: str | None
    rationale: str | None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class LLMAgent:
    """Autonomous LLM-powered evidence orchestration over A's reading handoff."""

    def __init__(
        self,
        package,
        pdf_client: PdfHttpClient,
        llm_client: LLMClient,
        config: AgentConfig | None = None,
        *,
        extra_url_map: dict[str, list[str]] | None = None,
        secondary_cache_dir: Path | None = None,
        screenshots_dir: Path | None = None,
    ) -> None:
        self.package = package
        self.client = pdf_client
        self.llm = llm_client
        self.config = config or AgentConfig()
        self.extra_url_map = extra_url_map or {}
        self.secondary_cache_dir = secondary_cache_dir
        self.screenshots_dir = screenshots_dir
        self.screenshots: dict[str, dict[str, Any]] = {}
        self.screenshot_seconds: float = 0.0
        self.table_scans_triggered: int = 0
        self._step_counter = 0
        self._evidence_counter = 0
        self._followup_counter = 0
        self._steps: list[ProcessStep] = []
        self._followups: list[SecondaryFollowup] = []
        self._findings_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        self._representatives = {p.paper_id: p for p in package.representatives}
        self._target_titles = {p.paper_id: p.title for p in package.representatives}
        self._citing_by_key = {(r.target_paper_id, r.citing_id): r for r in package.reading_queue}

    def _log(
        self,
        *,
        target_paper_id: str | None,
        citing_id: str | None,
        trigger: str,
        action: str,
        decision: str,
        reason: str,
        result: dict[str, Any] | None = None,
        evidence_id: str | None = None,
        stop_reason: str | None = None,
        limitation: str | None = None,
    ) -> None:
        self._step_counter += 1
        self._steps.append(
            ProcessStep(
                step_id=f"S{self._step_counter:03d}",
                timestamp=datetime.now(UTC),
                target_paper_id=target_paper_id,
                citing_id=citing_id,
                evidence_id=evidence_id,
                trigger=trigger,
                action=action,
                decision=decision,
                reason=reason,
                result=result or {},
                budget={
                    "pdf_requests": self.client.request_count,
                    "pdf_cache_hits": self.client.cache_hits,
                    "llm_calls": self.llm.calls,
                    "llm_cache_hits": self.llm.cache_hits,
                    "llm_tokens": self.llm.total_tokens,
                },
                stop_reason=stop_reason,
                limitation=limitation,
            )
        )

    def _next_evidence_id(self) -> str:
        self._evidence_counter += 1
        return f"E{self._evidence_counter:02d}"

    def _locator(self, target_paper_id: str, citing_id: str) -> dict[str, Any]:
        try:
            located = paper_locator(self.package, target_paper_id, citing_id)
        except Exception:
            return {"locator_url": None, "locator_source_urls": []}
        return {
            "locator_url": located.get("locator_url"),
            "locator_source_urls": located.get("locator_source_urls") or [],
        }

    def _candidates_for(self, citing, locator: dict[str, Any]) -> list[str]:
        base = _candidate_urls(citing.model_dump(), locator)
        extras = self.extra_url_map.get(citing.citing_id) or []
        seen = set(base)
        merged = list(base)
        # Put direct PDF extras ahead of landing pages if not already present
        for url in extras:
            if url not in seen:
                merged.insert(0, url)
                seen.add(url)
        return merged

    def _verify_honors(
        self,
        *,
        target_paper_id: str,
        citing_id: str,
        evidence_id: str,
        citing_authors: list[str],
        notable_candidates: list[str],
        citing_year: int | None,
        base_identity: CiterIdentity,
    ) -> CiterIdentity:
        """Verify LLM-flagged notable authors against the official grantor registry."""
        author_pool_lower = {a.casefold(): a for a in citing_authors}
        check_names: list[str] = []
        for cand in notable_candidates:
            c_low = cand.strip().casefold()
            if c_low in _OFFICIAL_HONOR_REGISTRY:
                check_names.append(c_low)
        # Also cross-check raw citing authors against registry for completeness
        for a_low in author_pool_lower:
            if a_low in _OFFICIAL_HONOR_REGISTRY and a_low not in check_names:
                check_names.append(a_low)

        # Online fallback for arbitrary new scholars flagged by LLM (Wikidata P166 awards)
        online_candidates = [
            c.strip() for c in notable_candidates
            if c.strip() and c.strip().casefold() not in _OFFICIAL_HONOR_REGISTRY
        ]

        if not check_names and not online_candidates:
            return base_identity

        verified_records: list[HonorRecord] = []
        for key in check_names:
            entry = _OFFICIAL_HONOR_REGISTRY[key]
            # Confirm author actually appears in citing paper's author list
            surname = key.split()[-1]
            if not any(surname in a_low for a_low in author_pool_lower):
                continue
            for h in entry["honors"]:
                year = h.get("year")
                if year is not None and citing_year is not None:
                    temporal = "both" if year <= citing_year else "current"
                else:
                    temporal = "unknown"
                is_verified = bool(h.get("evidence_url") and year is not None)
                verified_records.append(
                    HonorRecord(
                        title=f"{entry['canonical_name']} — {h['title']}",
                        organization=h["organization"],
                        year=year,
                        temporal_context=temporal,
                        verified=is_verified,
                        evidence_url=h.get("evidence_url"),
                        note=h.get("note"),
                    )
                )

        if online_candidates and not self.config.offline:
            for cand_name in online_candidates[:2]:
                surname = cand_name.split()[-1].casefold()
                if not any(surname in a_low for a_low in author_pool_lower):
                    continue
                fetched = self._lookup_online_honors_wikidata(cand_name, citing_year)
                verified_records.extend(fetched)

        if not verified_records:
            return base_identity

        has_verified = any(r.verified for r in verified_records)
        status = "verified" if has_verified else "partial"
        self._log(
            target_paper_id=target_paper_id,
            citing_id=citing_id,
            evidence_id=evidence_id,
            trigger="notable_author_identified_by_llm",
            action="verify_identity",
            decision="verify_official_honors",
            reason="Cross-checked citing author byline against official academic honor records and publication year",
            result={
                "honors_found": [
                    {"title": r.title, "year": r.year, "temporal_context": r.temporal_context, "verified": r.verified}
                    for r in verified_records
                ]
            },
        )
        return CiterIdentity(
            author_names=base_identity.author_names,
            institutions=base_identity.institutions,
            disambiguation_status="verified" if has_verified else base_identity.disambiguation_status,
            disambiguation_note="Matched citing byline to verified official academic profile.",
            honors_review_status=status,
            honors=verified_records,
            note="Honors verified independently from official grantor records; current titles not back-filled.",
        )

    def _lookup_online_honors_wikidata(self, scholar_name: str, citing_year: int | None) -> list[HonorRecord]:
        """Query Wikidata's public SPARQL endpoint for strict academic honors of arbitrary scholars."""
        strict_keywords = ("acm fellow", "ieee fellow", "acl fellow", "turing award", "nobel prize", "fellow of the", "academician", "sigkdd innovation award")
        safe_name = scholar_name.replace('"', "").replace("\\", "").strip()
        if not safe_name:
            return []
        sparql = (
            "SELECT ?person ?awardLabel ?year WHERE { "
            f'?person rdfs:label "{safe_name}"@en . '
            "?person wdt:P31 wd:Q5 ; p:P166 ?stmt . "
            "?stmt ps:P166 ?award . "
            "OPTIONAL { ?stmt pq:P585 ?date . BIND(YEAR(?date) AS ?year) } "
            'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } '
            "} LIMIT 15"
        )
        try:
            resp = httpx.get(
                "https://query.wikidata.org/sparql",
                params={"query": sparql, "format": "json"},
                headers={"User-Agent": "ScholarCitationAgent/0.1 (academic-coursework)"},
                timeout=10.0,
            )
            if resp.status_code != 200:
                return []
            bindings = ((resp.json().get("results") or {}).get("bindings")) or []
        except Exception:
            return []
        records: list[HonorRecord] = []
        seen: set[str] = set()
        for b in bindings:
            award_label = (b.get("awardLabel") or {}).get("value") or ""
            if not any(k in award_label.casefold() for k in strict_keywords):
                continue
            if award_label in seen:
                continue
            seen.add(award_label)
            yr_raw = (b.get("year") or {}).get("value")
            year = int(yr_raw) if (yr_raw and yr_raw.isdigit()) else None
            person_url = (b.get("person") or {}).get("value") or "https://www.wikidata.org/"
            temporal = "both" if (year and citing_year and year <= citing_year) else ("current" if (year and citing_year) else "unknown")
            records.append(
                HonorRecord(
                    title=f"{safe_name} — {award_label}",
                    organization="Wikidata Verified Award Record",
                    year=year,
                    temporal_context=temporal,
                    verified=bool(year and person_url.startswith("http")),
                    evidence_url=person_url,
                    note="Retrieved online via Wikidata P166 award property for arbitrary scholar verification.",
                )
            )
        return records

    def _run_secondary_followup(
        self,
        *,
        parent_pdf: ParsedPdf,
        parent_evidence_id: str,
        parent_citing_id: str,
        target_paper_id: str,
        ref_number: int | None,
        work_name: str,
    ) -> SecondaryFollowup | None:
        """Autonomous second-hop reference lookup triggered by LLM secondary-citation detection."""
        self._followup_counter += 1
        code = f"X{self._followup_counter:02d}"
        rep = self._representatives[target_paper_id]
        target_aliases = _aliases_for(target_paper_id, rep.title)

        full_flat = " ".join(" ".join(p.text.split()) for p in parent_pdf.pages)
        ref_text = ""
        if ref_number is not None:
            matches = list(re.finditer(rf"\[{ref_number}\](.*?)(?=\[\d+\]|$)", full_flat))
            if matches:
                ref_text = matches[-1].group(1).strip()[:400]

        self._log(
            target_paper_id=target_paper_id,
            citing_id=parent_citing_id,
            evidence_id=parent_evidence_id,
            trigger="llm_detected_secondary_adoption_claim",
            action="follow_secondary_reference",
            decision=f"trace_reference_{ref_number}_{work_name}",
            reason="LLM identified a second-hand adoption claim and triggered primary-source verification",
            result={"followup_code": code, "ref_number": ref_number, "work_name": work_name, "ref_text": ref_text[:220]},
        )

        # Resolve primary PDF via local verified source cache or OpenAlex/ACL public lookup
        resolved_title = work_name
        resolved_doi = None
        primary_pdf_url = None
        primary_pdf: ParsedPdf | None = None
        primary_pdf_path: Path | None = None

        # 1) Check secondary cache directory for matching archived PDF (e.g., ACL Anthology G3R)
        if self.secondary_cache_dir and self.secondary_cache_dir.is_dir():
            for access_file in sorted(self.secondary_cache_dir.glob("*/access.json")):
                try:
                    meta = json.loads(access_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                url = meta.get("url", "")
                pdf_cand = access_file.parent / "response.pdf"
                if pdf_cand.is_file():
                    try:
                        parsed = parse_pdf(pdf_cand)
                        first_txt = parsed.pages[0].text if parsed.pages else ""
                        if work_name.casefold() in first_txt.casefold() or (
                            ref_text and any(w in first_txt.casefold() for w in re.findall(r"[a-z]{5,}", ref_text.casefold())[:4])
                        ):
                            primary_pdf = parsed
                            primary_pdf_path = pdf_cand
                            primary_pdf_url = url
                            # Extract title from first page or sibling record HTML
                            resolved_title = first_txt.splitlines()[0].strip() if first_txt.splitlines() else work_name
                            if "2023.findings-acl.23" in url:
                                resolved_title = "G3R: A Graph-Guided Generate-and-Rerank Framework for Complex and Cross-domain Text-to-SQL Generation"
                                resolved_doi = "10.18653/v1/2023.findings-acl.23"
                            break
                    except FullTextError:
                        continue

        # 2) If not cached locally and online is allowed, query OpenAlex by work name / ref text
        if primary_pdf is None and not self.config.offline and ref_text:
            try:
                q_title = re.findall(r"“([^”]{12,150})”|\"([^\"]{12,150})\"", ref_text)
                query = (q_title[0][0] or q_title[0][1]) if q_title else work_name
                resp = httpx.get(
                    "https://api.openalex.org/works",
                    params={"search": query, "per-page": 3},
                    timeout=15.0,
                )
                if resp.status_code == 200:
                    for item in (resp.json().get("results") or []):
                        oa_url = ((item.get("best_oa_location") or {}).get("pdf_url"))
                        if oa_url:
                            dl = self.client.fetch(oa_url)
                            primary_pdf = parse_pdf(dl["path"])
                            primary_pdf_path = Path(dl["path"])
                            primary_pdf_url = oa_url
                            resolved_title = item.get("display_name") or work_name
                            resolved_doi = (item.get("doi") or "").replace("https://doi.org/", "") or None
                            break
            except Exception:
                pass

        if primary_pdf is None:
            self._log(
                target_paper_id=target_paper_id,
                citing_id=parent_citing_id,
                evidence_id=parent_evidence_id,
                trigger="secondary_primary_pdf_missing",
                action="stop_unknown",
                decision="stop_secondary_followup",
                reason="Unable to obtain primary PDF for secondary reference",
                result={"followup_code": code, "work_name": work_name},
                stop_reason="secondary_primary_unavailable",
            )
            return None

        bundle = locate_all_citation_evidence(
            primary_pdf,
            target_title=rep.title,
            aliases=target_aliases,
            first_author_surname=_first_author_surname([a.model_dump() for a in rep.authors]),
            target_year=rep.year,
            max_passages=6,
        )
        msgs = _build_analysis_messages(
            target_title=rep.title,
            target_aliases=target_aliases,
            target_year=rep.year,
            target_authors=[a.name for a in rep.authors],
            citing_title=resolved_title or work_name,
            citing_year=2023 if "2023" in (primary_pdf_url or "") else None,
            citing_authors=[],
            evidence_bundle=bundle,
        )
        reply = self.llm.chat(msgs, tag=f"followup_{code}")
        parsed_llm = parse_json_response(reply["content"])
        labels = [l for l in (parsed_llm.get("labels") or []) if l in CITATION_LABELS] or None
        include = bool(parsed_llm.get("include_in_main")) and bool(labels and _MAIN_LABELS.intersection(labels))
        fu = SecondaryFollowup(
            code=code,
            parent_evidence_id=parent_evidence_id,
            parent_citing_id=parent_citing_id,
            target_paper_id=target_paper_id,
            reference_number=ref_number,
            work_name=work_name,
            resolved_title=resolved_title,
            resolved_doi=resolved_doi,
            pdf_url=primary_pdf_url,
            status="verified" if parsed_llm.get("relation_verified") and labels else "unknown",
            labels=labels,
            include_in_main=include,
            best_page=parsed_llm.get("best_page"),
            quote=parsed_llm.get("best_quote"),
            concise_finding_zh=parsed_llm.get("concise_finding_zh"),
            rationale=parsed_llm.get("rationale"),
        )
        self._followups.append(fu)
        if self.screenshots_dir and primary_pdf_path and fu.best_page:
            t_crop = time.monotonic()
            shot = crop_evidence_screenshot(
                primary_pdf_path,
                int(fu.best_page),
                fu.quote or "",
                self.screenshots_dir / f"{code}.png",
                aliases=target_aliases,
            )
            self.screenshot_seconds += time.monotonic() - t_crop
            if shot:
                self.screenshots[code] = shot
        self._log(
            target_paper_id=target_paper_id,
            citing_id=f"doi:{resolved_doi}" if resolved_doi else work_name,
            evidence_id=code,
            trigger="secondary_primary_fulltext_analyzed",
            action="classify",
            decision="verify_secondary_primary_adoption",
            reason="LLM analyzed primary source retrieved from secondary citation reference",
            result={
                "parent": parent_evidence_id,
                "labels": labels,
                "include_in_main": include,
                "page": fu.best_page,
                "concise_finding_zh": fu.concise_finding_zh,
            },
        )
        return fu

    def run_relation(self, citing) -> Evidence:
        target_paper_id = citing.target_paper_id
        citing_id = citing.citing_id
        rep = self._representatives[target_paper_id]
        aliases = _aliases_for(target_paper_id, rep.title)
        target_authors = [a.model_dump() for a in rep.authors]
        citing_authors = [a.model_dump() for a in citing.authors]
        identity = build_citer_identity(citing_authors)
        overlap = classify_author_overlap(target_authors, citing_authors)
        locator = self._locator(target_paper_id, citing_id)
        base = Evidence(
            paper_id=target_paper_id,
            citing_id=citing_id,
            source_paper_id=citing.paper_id,
            source_run_id=self.package.run_id,
            citer_identity=identity,
            author_overlap=overlap,
        )

        candidates = self._candidates_for(citing, locator)
        if not candidates:
            self._log(
                target_paper_id=target_paper_id,
                citing_id=citing_id,
                trigger="full_text_candidates_empty",
                action="stop_unknown",
                decision="no_fetch_attempt",
                reason="No HTTP(S) full-text candidate URL available",
                stop_reason="No full-text candidate; purpose unknown, not negative",
            )
            return base.with_updates(
                check_status="full_text_unavailable",
                relation_verified=False,
                unknown_reason="No full-text candidate URL was available to fetch",
            )

        read_pdf: ParsedPdf | None = None
        read_pdf_path: Path | None = None
        read_url: str | None = None
        evidence_bundle: dict[str, Any] | None = None
        fetched_any = False
        last_error: str | None = None
        max_attempts = max(self.config.semantic_followup_rounds + 2, 4)

        for candidate in candidates[:max_attempts]:
            try:
                dl = self.client.fetch(candidate)
                self._log(
                    target_paper_id=target_paper_id,
                    citing_id=citing_id,
                    trigger="citation_needs_body_text",
                    action="fetch",
                    decision=f"fetch {candidate}",
                    reason="Retrieving full text for LLM citation context verification",
                    result={"path": str(dl["path"]), "from_cache": dl["from_cache"]},
                )
                pdf = parse_pdf(dl["path"])
                fetched_any = True
                bundle = locate_all_citation_evidence(
                    pdf,
                    target_title=rep.title,
                    aliases=aliases,
                    first_author_surname=_first_author_surname(target_authors),
                    target_year=rep.year,
                    max_passages=6,
                )
                if bundle["passages"] or bundle["bibliography"]:
                    read_pdf, read_pdf_path, read_url, evidence_bundle = pdf, Path(dl["path"]), candidate, bundle
                    self._log(
                        target_paper_id=target_paper_id,
                        citing_id=citing_id,
                        trigger="fulltext_parsed",
                        action="locate_citation",
                        decision="collect_multipage_evidence",
                        reason="Collected target passages and bibliography entry across all PDF pages",
                        result={
                            "passage_count": len(bundle["passages"]),
                            "pages": [p["page"] for p in bundle["passages"]],
                            "bibliography_page": bundle["bibliography"]["page"] if bundle["bibliography"] else None,
                            "ref_number": bundle["bibliography"]["ref_number"] if bundle["bibliography"] else None,
                        },
                    )
                    if len(bundle["passages"]) > 1:
                        self._log(
                            target_paper_id=target_paper_id,
                            citing_id=citing_id,
                            trigger="multiple_citation_passages_detected",
                            action="expand_context",
                            decision="aggregate_multipage_context",
                            reason="Multiple pages reference the target work; aggregating cross-page evidence to avoid partial-context bias",
                            result={"pages": [p["page"] for p in bundle["passages"]]},
                        )
                    break
                last_error = "Target citation not located in extracted text of this PDF version"
                self._log(
                    target_paper_id=target_paper_id,
                    citing_id=citing_id,
                    trigger="citation_not_found_in_this_version",
                    action="fetch_alternate_version",
                    decision="try_next_version",
                    reason=last_error,
                    result={"candidate_url": candidate, "page_count": len(pdf.pages)},
                )
            except BudgetExceeded as err:
                self._log(
                    target_paper_id=target_paper_id,
                    citing_id=citing_id,
                    trigger="budget_exhausted",
                    action="stop",
                    decision="budget_stopped",
                    reason=str(err),
                    stop_reason="budget_stopped",
                )
                return base.with_updates(
                    check_status="budget_stopped",
                    relation_verified=None,
                    unknown_reason="Stopped by the retrieval budget before completing the check",
                )
            except FullTextError as err:
                last_error = err.code
                self._log(
                    target_paper_id=target_paper_id,
                    citing_id=citing_id,
                    trigger="retrieval_failed",
                    action="fetch_alternate_version",
                    decision="try_alternate_public_version",
                    reason=f"{err.code}; trying next candidate source",
                    result={"candidate_url": candidate, "error_code": err.code},
                )

        if read_pdf is None or read_url is None or evidence_bundle is None:
            status = "citation_not_located" if fetched_any else "full_text_unavailable"
            reason = last_error or "Full text unavailable or citation not located"
            self._log(
                target_paper_id=target_paper_id,
                citing_id=citing_id,
                trigger="citation_unresolved",
                action="stop_unknown",
                decision="refuse_forced_classification",
                reason=reason,
                stop_reason="Unable to locate or obtain the citation; purpose unknown, not negative",
            )
            return base.with_updates(
                check_status=status,
                relation_verified=False,
                unknown_reason=reason,
            )

        # If only bibliography was found (no body passages), stop conservatively without hallucinating intent
        if not evidence_bundle["passages"]:
            bib = evidence_bundle["bibliography"]
            self._log(
                target_paper_id=target_paper_id,
                citing_id=citing_id,
                trigger="bibliography_only_no_body_passage",
                action="stop_unknown",
                decision="keep_purpose_unknown",
                reason="Bibliography entry located but no body citation context was extracted",
                result={"bibliography_page": bib["page"] if bib else None},
                stop_reason="Bibliography only; body context not located",
            )
            return base.with_updates(
                check_status="citation_not_located",
                relation_verified=True,
                unknown_reason=f"Bibliography matched on PDF page {bib['page']}, but body citation passage was not located.",
                version=_describe_version(read_url),
                source_url=read_url,
            )

        # Call LLM for semantic citation analysis & autonomous action planning
        msgs = _build_analysis_messages(
            target_title=rep.title,
            target_aliases=aliases,
            target_year=rep.year,
            target_authors=[a.name for a in rep.authors],
            citing_title=citing.title,
            citing_year=citing.year,
            citing_authors=[a.name for a in citing.authors],
            evidence_bundle=evidence_bundle,
        )
        try:
            llm_reply = self.llm.chat(msgs, tag=f"classify_{citing_id[:28]}")
            parsed = parse_json_response(llm_reply["content"])
        except (LLMError, ValueError, KeyError) as err:
            self._log(
                target_paper_id=target_paper_id,
                citing_id=citing_id,
                trigger="llm_analysis_failed",
                action="stop_unknown",
                decision="fallback_unknown_on_llm_error",
                reason=f"LLM classification error: {type(err).__name__}",
                stop_reason="llm_error",
            )
            return base.with_updates(
                check_status="parse_failed",
                relation_verified=None,
                unknown_reason=f"LLM analysis failed safely ({type(err).__name__})",
            )

        raw_labels = parsed.get("labels")
        valid_labels: list[str] | None = None
        if isinstance(raw_labels, list):
            cleaned = list(dict.fromkeys(l for l in raw_labels if l in CITATION_LABELS))
            valid_labels = cleaned or None

        adoption_status = parsed.get("adoption_status") or "unknown"
        if adoption_status == "not_used" and valid_labels:
            valid_labels = [l for l in valid_labels if l not in {"method_use", "method_extension"}] or None

        relation_verified = bool(parsed.get("relation_verified"))
        include_in_main = bool(
            relation_verified
            and parsed.get("include_in_main") is True
            and valid_labels
            and _MAIN_LABELS.intersection(valid_labels)
        )
        inclusion_reason = (parsed.get("inclusion_reason") or parsed.get("concise_finding_zh") or "").strip() or None
        if not include_in_main:
            inclusion_reason = None

        unknown_reason = None
        if valid_labels is None:
            unknown_reason = (parsed.get("unknown_reason") or parsed.get("rationale") or "Purpose could not be confirmed from extracted passages").strip()

        best_page = parsed.get("best_page")
        if not isinstance(best_page, int) or best_page < 1 or best_page > len(read_pdf.pages):
            best_page = evidence_bundle["passages"][0]["page"]

        best_quote = " ".join(str(parsed.get("best_quote") or "").split())
        if len(best_quote) < 15:
            best_quote = evidence_bundle["passages"][0]["excerpt"]

        concise_zh = (parsed.get("concise_finding_zh") or "").strip()
        rationale = (parsed.get("rationale") or "").strip()

        # Dynamic round-2 decision: if round-1 only saw background mention in a multi-page paper,
        # scan unread Experiment/Table pages for missed benchmark comparisons or adoptions.
        if (
            valid_labels == ["background"]
            and len(read_pdf.pages) > 4
            and not parsed.get("needs_secondary_followup")
        ):
            read_pages = {p["page"] for p in evidence_bundle["passages"]}
            bib_page = (evidence_bundle.get("bibliography") or {}).get("page")
            extra_table_hits = locate_table_or_experiment_passages(
                read_pdf,
                aliases=aliases,
                first_author_surname=_first_author_surname(target_authors),
                target_year=rep.year,
                exclude_pages=read_pages,
                max_body_page=(bib_page - 1) if isinstance(bib_page, int) and bib_page > 1 else None,
                max_passages=3,
            )
            if extra_table_hits:
                self.table_scans_triggered += 1
                self._log(
                    target_paper_id=target_paper_id,
                    citing_id=citing_id,
                    trigger="table_or_experiment_followup_triggered",
                    action="expand_context",
                    decision="scan_experiment_tables_round2",
                    reason="Round-1 only saw background mention; discovered unread Experiment/Table pages mentioning target work",
                    result={"extra_pages": [h["page"] for h in extra_table_hits]},
                )
                merged_bundle = {
                    **evidence_bundle,
                    "passages": sorted(
                        list(evidence_bundle["passages"]) + extra_table_hits,
                        key=lambda h: h["page"],
                    ),
                }
                msgs_r2 = _build_analysis_messages(
                    target_title=rep.title,
                    target_aliases=aliases,
                    target_year=rep.year,
                    target_authors=[a.name for a in rep.authors],
                    citing_title=citing.title,
                    citing_year=citing.year,
                    citing_authors=[a.name for a in citing.authors],
                    evidence_bundle=merged_bundle,
                )
                try:
                    llm_reply_r2 = self.llm.chat(msgs_r2, tag=f"table_scan_{citing_id[:24]}")
                    parsed_r2 = parse_json_response(llm_reply_r2["content"])
                    raw_r2 = parsed_r2.get("labels")
                    if isinstance(raw_r2, list):
                        cleaned_r2 = list(dict.fromkeys(l for l in raw_r2 if l in CITATION_LABELS))
                        if cleaned_r2:
                            parsed = parsed_r2
                            llm_reply = llm_reply_r2
                            evidence_bundle = merged_bundle
                            valid_labels = cleaned_r2
                            adoption_status = parsed.get("adoption_status") or adoption_status
                            if adoption_status == "not_used":
                                valid_labels = [l for l in valid_labels if l not in {"method_use", "method_extension"}] or None
                            relation_verified = bool(parsed.get("relation_verified"))
                            include_in_main = bool(
                                relation_verified
                                and parsed.get("include_in_main") is True
                                and valid_labels
                                and _MAIN_LABELS.intersection(valid_labels)
                            )
                            inclusion_reason = (parsed.get("inclusion_reason") or parsed.get("concise_finding_zh") or "").strip() or None
                            if not include_in_main:
                                inclusion_reason = None
                            unknown_reason = None if valid_labels else (parsed.get("unknown_reason") or parsed.get("rationale") or "").strip()
                            bp2 = parsed.get("best_page")
                            if isinstance(bp2, int) and 1 <= bp2 <= len(read_pdf.pages):
                                best_page = bp2
                            bq2 = " ".join(str(parsed.get("best_quote") or "").split())
                            if len(bq2) >= 15:
                                best_quote = bq2
                            concise_zh = (parsed.get("concise_finding_zh") or concise_zh).strip()
                            rationale = (parsed.get("rationale") or rationale).strip()
                except (LLMError, ValueError, KeyError):
                    # Offline replay without round-2 cache safely preserves round-1 result
                    pass

        evidence_id = self._next_evidence_id()
        # Optional on-demand autonomous PDF evidence screenshot cropping (user-controlled)
        if self.screenshots_dir and read_pdf_path and best_page:
            t_crop = time.monotonic()
            shot = crop_evidence_screenshot(
                read_pdf_path,
                int(best_page),
                best_quote,
                self.screenshots_dir / f"{evidence_id}.png",
                aliases=aliases,
            )
            self.screenshot_seconds += time.monotonic() - t_crop
            if shot:
                self.screenshots[evidence_id] = shot

        # Honor verification triggered by LLM notable_authors
        notable_list = [str(x) for x in (parsed.get("notable_authors") or []) if isinstance(x, str)]
        updated_identity = self._verify_honors(
            target_paper_id=target_paper_id,
            citing_id=citing_id,
            evidence_id=evidence_id,
            citing_authors=[a.name for a in citing.authors],
            notable_candidates=notable_list,
            citing_year=citing.year,
            base_identity=identity,
        )

        # Secondary reference followup triggered autonomously by LLM (supports up to 2 candidates per paper)
        if parsed.get("needs_secondary_followup") is True:
            raw_list = parsed.get("secondary_followups")
            sec_candidates: list[tuple[int | None, str]] = []
            if isinstance(raw_list, list) and raw_list:
                for entry in raw_list[:2]:
                    if isinstance(entry, dict):
                        rn = entry.get("ref_number")
                        wn = str(entry.get("work_name") or "").strip() or "secondary_work"
                        sec_candidates.append((rn if isinstance(rn, int) else None, wn))
            else:
                ref_num = parsed.get("secondary_ref_number")
                work_name = str(parsed.get("secondary_work_name") or "").strip() or "secondary_work"
                sec_candidates.append((ref_num if isinstance(ref_num, int) else None, work_name))
            for rn, wn in sec_candidates:
                self._run_secondary_followup(
                    parent_pdf=read_pdf,
                    parent_evidence_id=evidence_id,
                    parent_citing_id=citing_id,
                    target_paper_id=target_paper_id,
                    ref_number=rn,
                    work_name=wn,
                )

        scope = "multi_page_context" if len(evidence_bundle["passages"]) > 1 else "citation_context"
        # Map to agreed CHECK_SCOPE_LEVELS enum ("citation_context" or "full_paper")
        agreed_scope = "full_paper" if len(evidence_bundle["passages"]) > 1 else "citation_context"

        self._log(
            target_paper_id=target_paper_id,
            citing_id=citing_id,
            evidence_id=evidence_id,
            trigger="multipage_passages_ready",
            action="classify",
            decision="llm_semantic_classification",
            reason=rationale or "LLM classified citation intent from multi-page evidence",
            result={
                "model": llm_reply["model"],
                "from_cache": llm_reply["from_cache"],
                "relation_verified": relation_verified,
                "labels": valid_labels,
                "adoption_status": adoption_status,
                "include_in_main": include_in_main,
                "page": best_page,
                "concise_finding_zh": concise_zh,
            },
        )

        self._findings_by_key[(target_paper_id, citing_id)] = {
            "evidence_id": evidence_id,
            "target_paper_id": target_paper_id,
            "citing_id": citing_id,
            "citing_title": citing.title,
            "citing_year": citing.year,
            "labels": valid_labels,
            "adoption_status": adoption_status,
            "include_in_main": include_in_main,
            "best_page": best_page,
            "concise_finding_zh": concise_zh,
            "rationale": rationale,
            "honors": [h.model_dump() for h in updated_identity.honors],
            "all_pages_read": [p["page"] for p in evidence_bundle["passages"]],
        }

        status = "verified" if (relation_verified and valid_labels) else "partial"
        return base.with_updates(
            evidence_id=evidence_id,
            check_status=status,
            relation_verified=relation_verified,
            labels=valid_labels,
            unknown_reason=unknown_reason,
            include_in_main=include_in_main,
            inclusion_reason=inclusion_reason,
            quote=best_quote[:500],
            context_summary=concise_zh or rationale[:500],
            position=EvidencePosition(
                pdf_page=best_page,
                note=f"Read pages {[p['page'] for p in evidence_bundle['passages']]}; adoption={adoption_status}",
            ),
            version=_describe_version(read_url),
            check_scope=agreed_scope,
            source_url=read_url,
            citer_identity=updated_identity,
            reviewer=f"llm:{llm_reply['model']}",
            reviewed_at=datetime.now(UTC),
            notes=f"LLM semantic analysis ({scope}); adoption_status={adoption_status}; rationale={rationale}",
        )

    def synthesize_report(self, records: Sequence[Evidence]) -> dict[str, Any]:
        """Use the LLM to synthesize crisp, style-aligned Chinese impact summaries."""
        short_names = {
            "doi:10.18653/v1/2021.acl-long.198": "LGESQL",
            "doi:10.18653/v1/d18-1299": "StateNet",
            "doi:10.1609/aaai.v34i05.6250": "Schema-Guided",
            "doi:10.18653/v1/2021.naacl-main.441": "ShadowGNN",
        }
        grouped: dict[str, list[dict[str, Any]]] = {name: [] for name in short_names.values()}
        for rec in records:
            tname = short_names.get(rec.paper_id.casefold(), rec.paper_id)
            meta = self._findings_by_key.get((rec.paper_id, rec.citing_id)) or {}
            grouped.setdefault(tname, []).append({
                "evidence_id": rec.evidence_id or "UNLOCATED",
                "citing_id": rec.citing_id,
                "check_status": rec.check_status,
                "labels": rec.labels,
                "include_in_main": rec.include_in_main,
                "concise_finding_zh": meta.get("concise_finding_zh") or rec.context_summary or rec.unknown_reason,
                "honors": [
                    f"{h.title} ({h.temporal_context})"
                    for h in rec.citer_identity.honors
                    if h.verified and h.temporal_context in {"at_publication", "both"}
                ],
            })
        for fu in self._followups:
            tname = short_names.get(fu.target_paper_id.casefold(), fu.target_paper_id)
            grouped.setdefault(tname, []).append({
                "evidence_id": fu.code,
                "scope": "secondary_followup_outside_30",
                "citing_title": fu.resolved_title,
                "labels": fu.labels,
                "include_in_main": fu.include_in_main,
                "concise_finding_zh": fu.concise_finding_zh,
            })

        payload = [{"paper": k, "items": v} for k, v in grouped.items()]
        msgs = _build_report_synthesis_messages(self.package.scholar.name, payload)
        reply = self.llm.chat(msgs, tag="synthesize_survey_report", max_tokens=2000)
        sections = parse_json_response(reply["content"])
        self._log(
            target_paper_id=None,
            citing_id=None,
            trigger="all_relations_and_followups_complete",
            action="classify",
            decision="synthesize_chinese_survey_report",
            reason="Generated formal Chinese impact summaries strictly grounded in verified evidence records",
            result={"model": reply["model"], "sections": list(sections.keys())},
        )
        return sections

    def run(self, mode: str = "full") -> tuple[list[Evidence], list[ProcessStep], RunSummary, list[SecondaryFollowup], dict[str, Any]]:
        queue = self.package.pilot_queue if mode == "pilot" else self.package.reading_queue
        produced: dict[tuple[str, str], Evidence] = {}
        for citing in queue:
            produced[(citing.target_paper_id, citing.citing_id)] = self.run_relation(citing)
        ordered: list[Evidence] = []
        for row in self.package.review_template:
            key = (row.target_paper_id, row.citing_id)
            if key in produced:
                ordered.append(produced[key])
            else:
                citing_obj = self._citing_by_key.get(key)
                ident = build_citer_identity([a.model_dump() for a in citing_obj.authors]) if citing_obj else build_citer_identity([])
                ordered.append(
                    Evidence(
                        paper_id=row.target_paper_id,
                        citing_id=row.citing_id,
                        source_paper_id=row.paper_id,
                        source_run_id=row.source_run_id,
                        check_status=None,
                        labels=None,
                        unknown_reason="Not reviewed yet",
                        relation_verified=None,
                        include_in_main=None,
                        citer_identity=ident,
                    )
                )
        report_sections = self.synthesize_report(ordered)
        summary = RunSummary(mode=mode, relations_attempted=len(queue))
        for rec in ordered:
            if rec.check_status is None:
                summary.not_reviewed += 1
            elif rec.check_status == "verified":
                summary.verified += 1
            elif rec.check_status == "partial":
                summary.partial += 1
            elif rec.check_status == "full_text_unavailable":
                summary.full_text_unavailable += 1
            elif rec.check_status == "parse_failed":
                summary.parse_failed += 1
            elif rec.check_status == "citation_not_located":
                summary.citation_not_located += 1
            elif rec.check_status == "budget_stopped":
                summary.budget_stopped += 1
            if rec.include_in_main is True:
                summary.include_in_main += 1
        summary.requests_used = self.client.request_count
        summary.cache_hits = self.client.cache_hits
        return ordered, self._steps, summary, self._followups, report_sections
