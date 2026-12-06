"""Export the agreed four-paper reading queue without performing B's review."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from .models import CitingPaper, Envelope, Paper, Scholar


class HandoffError(ValueError):
    """The source run is unsuitable for the agreed handoff or output exists."""


_SCHEMAS = {
    "scholar": Envelope[Scholar],
    "representative_papers": Envelope[list[Paper]],
    "citing_papers": Envelope[dict[str, list[CitingPaper]]],
    "manifest": Envelope[dict[str, Any]],
}
_LGESQL_DOI = "10.18653/v1/2021.acl-long.198"
_AGREED_ALLOCATIONS = {
    _LGESQL_DOI: 10,
    "10.18653/v1/d18-1299": 10,
    "10.1609/aaai.v34i05.6250": 5,
    "10.18653/v1/2021.naacl-main.441": 5,
}
_UNCERTAIN_CHRONOLOGY = {"unknown", "same_year_order_unknown", "earlier"}
_REVIEW_LABELS = ("positive_appraisal", "method_use", "method_extension", "resource_reuse",
                  "background", "limitation", "baseline_comparison")
_CHECK_STATUSES = ("verified", "partial", "full_text_unavailable", "parse_failed",
                   "citation_not_located", "budget_stopped")


def _read_source(run_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    raw, parsed = {}, {}
    for name, schema in _SCHEMAS.items():
        try:
            raw[name] = json.loads((run_dir / f"{name}.json").read_text(encoding="utf-8"))
            parsed[name] = schema.model_validate(raw[name])
        except (OSError, UnicodeError):
            raise HandoffError(f"Cannot read required source {name}.json") from None
        except (ValueError, ValidationError):
            raise HandoffError(f"Invalid schema or JSON in {name}.json") from None
        if raw[name]["run_id"] != parsed[name].run_id:
            raise HandoffError("Source run_id must not require whitespace normalisation")
    if len({envelope.run_id for envelope in parsed.values()}) != 1:
        raise HandoffError("Source envelope run_id values do not match")
    return raw, parsed


def _read_chronology_reviews(run_dir: Path, run_id: str) -> dict[str, Any] | None:
    """Validate optional time evidence before creating any handoff output."""
    path = run_dir / "chronology_reviews.json"
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        parsed = Envelope[list[dict[str, Any]]].model_validate(raw)
    except (OSError, UnicodeError):
        raise HandoffError("Cannot read optional source chronology_reviews.json") from None
    except (ValueError, ValidationError):
        raise HandoffError("Invalid schema or JSON in chronology_reviews.json") from None
    if parsed.run_id != run_id or raw["run_id"] != run_id:
        raise HandoffError("chronology_reviews.json run_id must match the source run")
    return raw


def _doi_identifier(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", value.strip(), flags=re.I).casefold()
    return normalized if re.fullmatch(r"10\.\d{4,9}/\S+", normalized) else None


def _read_metadata_supplements(
    directory: Path, run_id: str, reading: list[dict[str, Any]],
) -> tuple[dict[str, Any], bytes] | None:
    """Validate a shared optional attachment and retain its original bytes.

    Joint keys and original identifiers bind corrections to the frozen reading
    records. This validates metadata associations, not the truth of a source,
    direct citation edge or citation semantics.
    """
    path = directory / "metadata_supplements.json"
    if not path.exists():
        return None
    try:
        original_bytes = path.read_bytes()
        raw = json.loads(original_bytes.decode("utf-8"))
        envelope = Envelope[dict[str, Any]].model_validate(raw)
    except (OSError, UnicodeError):
        raise HandoffError("Cannot read optional source metadata_supplements.json") from None
    except (ValueError, ValidationError):
        raise HandoffError("Invalid schema or JSON in metadata_supplements.json") from None
    if envelope.run_id != run_id or raw["run_id"] != run_id:
        raise HandoffError("metadata_supplements.json run_id must match the source run")
    data = envelope.data
    audit_run = data.get("source_audit_run_id")
    if not isinstance(audit_run, str) or not audit_run.strip():
        raise HandoffError("metadata_supplements must retain its source_audit_run_id")
    originals = {(row["target_paper_id"], row["citing_id"]): row for row in reading}
    for name in ("abstract_supplements", "identifier_corrections"):
        entries = data.get(name)
        if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
            raise HandoffError(f"metadata_supplements {name} must be a list of records")
        seen = set()
        for item in entries:
            target, citing = item.get("target_paper_id"), item.get("citing_id")
            if not isinstance(target, str) or not isinstance(citing, str) or (target, citing) not in originals:
                raise HandoffError("Metadata supplement relation is outside this reading queue")
            key = target, citing
            if key in seen:
                raise HandoffError(f"Duplicate relation in metadata_supplements {name}")
            seen.add(key)
            if name == "identifier_corrections":
                original_doi, corrected_doi = _doi_identifier(item.get("original_doi")), _doi_identifier(item.get("corrected_doi"))
                original = originals[key]
                known_dois = {_doi_identifier((original.get("external_ids") or {}).get("doi")),
                              _doi_identifier(original["paper_id"]), _doi_identifier(original["citing_id"])}
                if original_doi is None or corrected_doi is None or original_doi == corrected_doi or original_doi not in known_dois:
                    raise HandoffError("DOI correction must identify a different valid DOI and match the frozen original DOI")
                urls = item.get("source_urls")
                if not isinstance(urls, list) or not urls:
                    raise HandoffError("DOI correction requires source_urls")
                try:
                    valid_urls = all(isinstance(url, str) and urlsplit(url).scheme in {"http", "https"}
                                     and urlsplit(url).hostname for url in urls)
                except ValueError:
                    valid_urls = False
                if not valid_urls:
                    raise HandoffError("DOI correction source_urls must be HTTP(S) URLs")
    return raw, original_bytes


def _unchanged_ids(raw: dict, parsed: Any, names: tuple[str, ...]) -> None:
    if any(raw[name] != getattr(parsed, name) for name in names):
        raise HandoffError("Source IDs must not require whitespace normalisation")


def _queue(raw: dict, parsed: dict) -> tuple[list[dict], list[dict], dict]:
    representatives = parsed["representative_papers"].data
    ids = [paper.paper_id for paper in representatives]
    if len(ids) != 4 or len(set(ids)) != 4:
        raise HandoffError("The formal handoff requires four unique representative papers")
    _unchanged_ids(raw["scholar"]["data"], parsed["scholar"].data, ("author_id",))
    for record, paper in zip(raw["representative_papers"]["data"], representatives):
        _unchanged_ids(record, paper, ("paper_id",))
    citing = parsed["citing_papers"].data
    if set(citing) != set(ids):
        raise HandoffError("Citation groups must exactly match the representative paper IDs")
    manifest = parsed["manifest"].data
    limits = manifest.get("per_target_deep_read_limits")
    if not isinstance(limits, dict) or set(limits) != set(ids):
        raise HandoffError("Manifest per_target_deep_read_limits must cover all four target IDs")
    if any(type(value) is not int or not 1 <= value <= 10 for value in limits.values()):
        raise HandoffError("Manifest per-target limits must be positive integers at most 10")
    if sorted(limits.values()) != [5, 5, 10, 10]:
        raise HandoffError("The formal handoff requires the agreed 10/10/5/5 allocation")
    if type(manifest.get("total_deep_read_limit")) is not int or manifest["total_deep_read_limit"] != 30:
        raise HandoffError("Manifest total_deep_read_limit must be 30")
    candidate_limit = manifest.get("candidate_limit", 20)
    if type(candidate_limit) is not int or not 1 <= candidate_limit <= 20:
        raise HandoffError("Manifest candidate_limit must be a positive integer at most 20")
    target_dois = {}
    for paper in representatives:
        aliases = {paper.external_ids.get("doi", "").casefold().removeprefix("https://doi.org/"),
                   paper.paper_id.casefold().removeprefix("doi:")}
        known = aliases.intersection(_AGREED_ALLOCATIONS)
        if len(known) != 1:
            raise HandoffError("Each representative must identify one agreed target DOI unambiguously")
        doi = next(iter(known))
        if doi in target_dois or limits[paper.paper_id] != _AGREED_ALLOCATIONS[doi]:
            raise HandoffError("Manifest allocation must preserve LGESQL/StateNet/Schema-Guided/ShadowGNN 10/10/5/5")
        target_dois[doi] = paper.paper_id

    reading, candidate_count = [], 0
    # JSON object and list order are retained; there is no new ranking or merge.
    for target_id, papers in citing.items():
        seen, selected = set(), []
        group_candidates = 0
        for record, paper in zip(raw["citing_papers"]["data"][target_id], papers):
            _unchanged_ids(record, paper, ("paper_id", "citing_id", "target_paper_id"))
            if paper.target_paper_id != target_id or paper.citing_id in seen:
                raise HandoffError("Invalid target reference or duplicate citing_id within a target group")
            seen.add(paper.citing_id)
            group_candidates += paper.candidate_selected
            if paper.selected_for_deep_read:
                if not paper.candidate_selected or paper.relation_status != "database_confirmed":
                    raise HandoffError("Deep-read records must be selected and database_confirmed")
                selected.append(record)
        if group_candidates > candidate_limit or len(selected) > limits[target_id]:
            raise HandoffError("Saved selections exceed the manifest per-target limits")
        reading.extend(selected)
        candidate_count += group_candidates
    if len(reading) != 30:
        raise HandoffError("The formal handoff requires all 30 selected relations; do not fabricate missing records")
    counts = {"representatives": 4, "candidate_selected": candidate_count, "selected_for_deep_read": 30}
    for name, count in counts.items():
        if name in manifest and (type(manifest[name]) is not int or manifest[name] != count):
            raise HandoffError(f"Manifest count {name} does not match the source records")
    if "identity_status" in manifest and manifest["identity_status"] != parsed["scholar"].data.identity_status:
        raise HandoffError("Manifest identity_status does not match scholar.json")
    pilot = [paper for paper in reading if paper["target_paper_id"] == target_dois[_LGESQL_DOI]][:5]
    return reading, pilot, limits


def _review_entry(paper: dict, source_run_id: str) -> dict:
    return {
        "source_run_id": source_run_id,
        "target_paper_id": paper["target_paper_id"],
        "citing_id": paper["citing_id"],
        # This is A's citing-paper ID. Formal B evidence uses target_paper_id
        # for its target paper_id; this worksheet is not that evidence schema.
        "paper_id": paper["paper_id"],
        "evidence_id": None,
        "status": "not_started",
        "check_status": None,
        "labels": None,
        "unknown_reason": "Not reviewed yet",
        "include_in_main": None,
        "inclusion_reason": None,
        "relation_verified": None,
        "full_text_status": "not_started",
        "version": None,
        "check_scope": None,
        "author_overlap": None,
        "evidence": None,
        "quote": None,
        "pdf_page": None,
        "printed_page": None,
        "section": None,
        "context_summary": None,
        "url": None,
        "notes": None,
        "reviewer": None,
        "reviewed_at": None,
        "chronology_check_required": paper.get("chronological_order", "unknown") in _UNCERTAIN_CHRONOLOGY,
        "chronology_status": "not_started",
        "chronology_evidence": None,
        "citer_honors_review": {
            "status": "not_started", "author_id": None, "author_name": None,
            "honor": None, "verified": None, "evidence": None,
            "quote": None, "page": None, "url": None,
        },
    }


def _readme(summary: dict) -> str:
    warnings = summary["chronology_check_required"]
    labels = "、".join(f"`{label}`" for label in _REVIEW_LABELS)
    check_statuses = "、".join(f"`{status}`" for status in _CHECK_STATUSES)
    chronology_file = (
        "- [chronology_reviews.json](chronology_reviews.json)：保留来源 Envelope 的版本时间核验记录；"
        "仅支持时间先后判断，不是正文引用语义或正向评价证据。\n"
        if "chronology_reviews.json" in summary["files"] else ""
    )
    metadata_file = (
        "- [metadata_supplements.json](metadata_supplements.json)：从正式来源自动附带的摘要与 DOI 纠错附表，"
        "保留原 Envelope 和审计来源。定位文献使用有依据的单篇 DOI，原 citing_id/paper_id 仍是历史关联键；"
        "附表不替换冻结队列，也不验证正文引用语义。\n"
        if "metadata_supplements.json" in summary["files"] else ""
    )
    warning_lines = "\n".join(
        f"- target_paper_id={item['target_paper_id']}；citing_id={item['citing_id']}；原状态={item['chronological_order']}"
        for item in warnings
    ) or "- 当前队列没有标记为先后顺序不明或 earlier 的记录；仍应以正文与版本信息核查。"
    return f"""# 成员 B 阅读交接包

来源 run_id：`{summary['source_run_id']}`。所有 JSON 都使用 schema_version `0.1` 与此 run_id；队列和模板的 created_at 是导出时间，来源文件保留原时间。本包只导出元数据，尚未完成 B 的正文阅读、引用意图或引用者头衔核验。

## 文件与首轮操作

- [scholar.json](scholar.json)：研究对象与身份来源。
- [representative_papers.json](representative_papers.json)：四篇代表作及来源元数据。
- [reading_queue.json](reading_queue.json)：全部 30 条已选深读关系，逐项保留来源 CitingPaper 与原顺序。
- [pilot_queue.json](pilot_queue.json)：LGESQL 原深读顺序中的前 5 条，是 30 条的子集，没有按正向评价挑选。
- [review_template.json](review_template.json)：30 条待核查工作表，尚未完成正式 B `evidence.json` schema 的映射与校验。请复制为 `review_results.json` 后填写，保留 Envelope 与原 ID，并更新 created_at；先完成 pilot 对应条目，再继续其余条目。
{chronology_file}
{metadata_file}

本包只有一份阅读预算：LGESQL 10、StateNet 10、Schema-Guided 5、ShadowGNN 5，共 30 条关系。pilot 的 5 条计入 LGESQL 的 10 条，不额外增加；不同检索策略也不各读一份 30 条。每项配额以来源 manifest 的 per_target_deep_read_limits 为准。

## 状态、证据与回传约定

每条工作表记录的联合主键是 `(target_paper_id, citing_id)`。保留 paper_id、source_run_id 和全部 ID 的原值，不能只按题名连接，也不能把同一引用论文针对不同代表作的关系合并。回传必须来自本包的同一个 run_id。

工作表的 `paper_id` 是 A 原 `CitingPaper.paper_id`，标识来源引用论文记录。映射到正式 `evidence.json` 时，其中目标 `paper_id` 必须取工作表的 `target_paper_id`；`citing_id` 保留引用论文标识，不能把工作表的源引用论文 `paper_id` 当作目标论文 ID。`evidence_id` 目前为 null，仅在实际建立证据记录时分配，不能把未阅读条目伪装成已有证据。

模板的 status/full_text_status/chronology_status 和 citer_honors_review.status 初始均为 `not_started`；`check_status` 与 `labels` 均为 null，`unknown_reason` 为 `Not reviewed yet`。include_in_main、inclusion_reason、relation_verified、version、check_scope、author_overlap、context_summary 与所有证据/原文/页码/URL 均为 null。这表示“尚未判断”，不表示负向、无引用或应排除。暂不能取得全文时，请明确记录阻塞原因，不要将缺证据填为负面。

共同方案已确认的 `check_status` 枚举为：{check_statuses}。未开始不是该枚举的一员，使用独立的 `status=not_started`，此时 `check_status=null`。`labels` 为可空多标签列表，已确认枚举为：{labels}。用途未知时使用 `labels=null` 并填写 `unknown_reason`，不能用空列表暗示已经排除所有标签。核查状态、引用用途和主案例是否纳入分别记录。

正文核查应分别记录：是否确有该引用、引用上下文及用途、是否支持纳入主要案例。`quote` 填逐字原文，`context_summary` 概括上下文，`evidence` 说明证据支持的判断；`version` 与 `check_scope` 记录实际阅读版本和核查范围。`pdf_page` 从 1 开始，指 PDF 文件页序；`printed_page` 单独记录印刷页码，不能混用；`section`、`url` 提供其余定位。`include_in_main` 与 `inclusion_reason` 按共同方案已确认的纳入规则填写。已完成状态、标签和纳入结论必须由实际核查产生。

`database_confirmed` 仅指来源数据库报告了引用关系，不能等同于正文核实、正向评价或重要影响。abstract、sources、full_text_candidates 是来源元数据/访问线索，URL 未保证可取得正文；有 URL 不代表已下载或成功读取全文，不可直接当作引用原文证据。作者头衔核查另填 citer_honors_review，记录具体作者及独立可靠来源；论文引用语义与作者头衔不得互相替代证据。

## 时间顺序待核实

当前 30 条中有 {len(warnings)} 条需要特别核对版本与发表时间。unknown、same_year_order_unknown 或 earlier 都不自动形成语义结论；年/月精度日期不能当精确日期。

{warning_lines}

## 成员 C 统计提示

本包有 30 条引用关系，按来源 citing_id 跨目标去重为 {summary['unique_citing_papers']} 个论文记录 ID；ID 去重仍不等于人工确认的全部版本归并，也不等于独立研究团队数。覆盖率须分别报告关系数、唯一论文数与实际完成阅读/可判定数量，并说明分母。pilot 是开发联调样例，不是独立测试集。
"""


def export_handoff(run_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Validate a full frozen run and export a new, unreviewed 30-relation package.

    No networking, environment loading, citation reranking or semantic review is
    performed. The output must not exist. Every JSON envelope retains the source
    run_id, and the first five LGESQL deep-read entries form the pilot subset.
    Experiment/needs_review runs and invalid or incomplete sources fail before
    creating the output directory. Optional chronology reviews and metadata
    supplements keep their original envelope and must belong to the source run.
    Metadata supplements also retain their exact source bytes and joint keys.
    """
    run_dir, output_dir = Path(run_dir), Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise HandoffError("Handoff output directory must not already exist")
    raw, parsed = _read_source(run_dir)
    if parsed["manifest"].data.get("run_role") == "experiment":
        raise HandoffError("An experiment cannot create an additional reading allocation")
    if parsed["manifest"].data.get("status") == "needs_review":
        raise HandoffError("A source run marked needs_review must resolve its conflicts before handoff")
    chronology_reviews = _read_chronology_reviews(run_dir, parsed["scholar"].run_id)
    reading, pilot, limits = _queue(raw, parsed)
    run_id = parsed["scholar"].run_id
    metadata_supplements = _read_metadata_supplements(run_dir, run_id, reading)
    timestamp = datetime.now(timezone.utc)
    reviews = [_review_entry(paper, run_id) for paper in reading]
    summary = {
        "source_run_id": run_id,
        "run_id": run_id,
        "status": "ready_for_b_review",
        "review_status": "not_started",
        "reading_queue_count": len(reading),
        "pilot_queue_count": len(pilot),
        "unique_citing_papers": len({paper["citing_id"] for paper in reading}),
        "per_target_deep_read_limits": limits,
        "chronology_check_required": [
            {"target_paper_id": paper["target_paper_id"], "citing_id": paper["citing_id"],
             "chronological_order": paper.get("chronological_order", "unknown")}
            for paper in reading if paper.get("chronological_order", "unknown") in _UNCERTAIN_CHRONOLOGY
        ],
        "files": ["scholar.json", "representative_papers.json", "reading_queue.json",
                  "pilot_queue.json", "review_template.json", "README.md"],
    }
    contents = {
        f"{name}.json": json.dumps(raw[name], ensure_ascii=False, indent=2) + "\n"
        for name in ("scholar", "representative_papers")
    }
    if chronology_reviews is not None:
        summary["files"].append("chronology_reviews.json")
        contents["chronology_reviews.json"] = json.dumps(chronology_reviews, ensure_ascii=False, indent=2) + "\n"
    if metadata_supplements is not None:
        summary["files"].append("metadata_supplements.json")
        contents["metadata_supplements.json"] = metadata_supplements[1]
    for name, payload in (("reading_queue", reading), ("pilot_queue", pilot), ("review_template", reviews)):
        contents[f"{name}.json"] = Envelope[Any](run_id=run_id, created_at=timestamp, data=payload).model_dump_json(indent=2) + "\n"
    contents["README.md"] = _readme(summary)
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
        for filename, content in contents.items():
            if isinstance(content, bytes):
                with (output_dir / filename).open("xb") as stream:
                    stream.write(content)
            else:
                with (output_dir / filename).open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
    except OSError:
        raise HandoffError("Cannot create handoff output; inspect the destination before retrying") from None
    return summary
