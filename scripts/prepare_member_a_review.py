"""Build a label-free human-review packet from the frozen reference.

No network, environment secrets, prediction files, or machine conclusions are
read as review content. Identifier-derived URLs are navigation aids, not facts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scholar_a.evaluation import (  # noqa: E402
    AnnotationDocument, EvaluationError, ROOT, SplitDocument, load_reference,
    make_templates, validate_split_lock,
)

TASKS = {
    "identity": ("学者身份", [
        "核对待查标识对应的姓名、单位、作者顺序及具体论文，记录能连接或区分身份的原始位置。",
        "把身份对应与档案发表列表完整性分开判断；缺少材料时保留未知。",
    ]),
    "direct_relation": ("直接引用关系", [
        "打开引用论文的原文，确认实际版本；检索目标论文标题、作者或 DOI，并核对参考文献。",
        "记录参考文献编号、页码/章节和实际文字；检索不到或全文打不开不能单独证明没有引用。",
    ]),
    "deduplication": ("作品与关系去重", [
        "分别检查每个对象和来源列出的 DOI / arXiv 等标识，比较标题、作者、版本说明；来源中的标识关联仍须核实。",
        "分别判断是否同一作品族、是否同一条目标—引用关系；若对象或版本材料不足，明确缺口。",
    ]),
    "date_order": ("版本与日期顺序", [
        "先固定引用论文与目标论文各自的版本 ID，再比较同一口径的日期；正式版和预印本 v1 不混配。",
        "记录双方实际可确定的日/月/年精度。数据库以 01-01 补齐的年精度值不能直接当精确日。",
    ]),
    "publication_scope": ("文献粒度", [
        "打开当前标识实际指向的出版页，核对标题、目录、卷期/章节结构及下载材料。",
        "分别识别单篇、章节、整书、会议论文集或期号；题名和标识的指向冲突时记录实际证据与判定对象。",
    ]),
}
LABELS = {
    "identity": {"verdict": ["same_person", "mixed_or_different", "insufficient_evidence"], "profile_completeness": ["complete", "partial", "unknown"]},
    "direct_relation": {"verdict": ["direct_reference", "no_direct_reference", "insufficient_evidence"]},
    "deduplication": {"same_work_family": ["yes", "no", "unknown"], "same_relation": ["yes", "no", "unknown"]},
    "date_order": {"order": ["later", "same_or_later", "earlier", "insufficient_precision"], "version_pair": ["formal_publication", "preprint_v1", "specified_other", "unknown"], "citing_precision": ["day", "month", "year", "unknown"], "target_precision": ["day", "month", "year", "unknown"]},
    "publication_scope": {"scope": ["paper", "chapter", "book", "proceedings", "issue", "other", "insufficient_evidence"]},
}
RAW_FILES = {"source_snapshots.json", "openalex_batch.json"}
OBJECT_FIELDS = {"author_id", "name", "institution", "identifier_family", "target_paper_id", "citing_id", "paper_id", "title"}


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def resolve_pointer(document, pointer: str):
    value = document
    for raw in pointer.split("/")[1:]:
        key = raw.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def safe_url(value) -> str | None:
    if not isinstance(value, str) or any(ch.isspace() for ch in value):
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    if any(re.sub(r"[-_]", "", key).lower() in {"apikey", "key", "token", "accesstoken", "authorization"} for key, _ in parse_qsl(parsed.query)):
        return None
    return value


def identifier_url(value: str) -> str | None:
    namespace, sep, identifier = value.partition(":")
    if not sep:
        return None
    prefixes = {"doi": "https://doi.org/", "arxiv": "https://arxiv.org/abs/", "openalex": "https://openalex.org/", "semantic_scholar": "https://www.semanticscholar.org/paper/"}
    prefix = prefixes.get(namespace.lower())
    return prefix + quote(identifier, safe="/().-") if prefix and identifier else None


def raw_urls(record: dict, identity: bool = False) -> list[tuple[str, str]]:
    """Allowlisted locator fields only; never walk arbitrary prose or references."""
    if not isinstance(record, dict):
        return []
    if isinstance(record.get("response"), dict):
        record = record["response"]
    if isinstance(record.get("message"), dict):
        record = record["message"]
    urls = []
    for key in ("doi", "DOI"):
        if record.get(key):
            value = record[key]
            url = safe_url(value) or identifier_url("doi:" + str(value))
            urls.append((url, "原始记录 DOI 入口"))
    for key in ("id", "url", "URL"):
        if safe_url(record.get(key)):
            urls.append((record[key], "原始记录页面"))
    for key, value in (record.get("ids") or {}).items():
        if key.lower() in {"doi", "arxiv", "openalex"} and safe_url(value):
            urls.append((value, "原始记录标识入口"))
    for key, value in (record.get("externalIds") or {}).items():
        if key.lower() in {"doi", "arxiv"} and isinstance(value, str):
            urls.append((identifier_url(key.lower() + ":" + value), "由原始记录标识生成的入口"))
    locations = [record.get("primary_location"), record.get("best_oa_location"), *(record.get("locations") or []), record.get("openAccessPdf")]
    for location in locations:
        if isinstance(location, dict):
            for key in ("landing_page_url", "pdf_url", "url"):
                if safe_url(location.get(key)):
                    urls.append((location[key], "原始记录全文/落地页入口"))
    for link in record.get("link") or []:
        if isinstance(link, dict) and safe_url(link.get("URL")):
            urls.append((link["URL"], "原始记录全文入口"))
    if identity:
        orcid = record.get("orcid-identifier") or {}
        if safe_url(orcid.get("uri")):
            urls.append((orcid["uri"], "原始 ORCID 记录入口"))
        authors = [*(record.get("authorships") or []), *(record.get("authors") or []), *(record.get("author") or [])]
        for item in authors:
            author = item.get("author", item)
            displayed = author.get("display_name") or author.get("name") or f"{author.get('given', '')} {author.get('family', '')}".strip()
            name = item.get("raw_author_name") or displayed
            if str(name).casefold().replace(" ", "") != "luchen":
                continue
            label = f"候选作者档案（原始署名 {name}；平台显示 {displayed}）；待核验"
            for key in ("id", "orcid", "ORCID"):
                if safe_url(author.get(key)):
                    urls.append((author[key], label))
            if str(author.get("authorId", "")).isdigit():
                urls.append(("https://www.semanticscholar.org/author/" + author["authorId"], "由同名作者标识生成的候选档案入口"))
        # Profile publication lists may be large; only expose candidate author
        # locators, not every publication or a system completeness judgement.
        for paper in record.get("results") or []:
            if not isinstance(paper, dict):
                continue
            for url, label in raw_urls({"authors": paper.get("authors", [])}, identity=True):
                urls.append((url, label))
    return [(url, label) for url, label in urls if safe_url(url)]


def _source_path(root: Path, name: str) -> Path:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or any(part.startswith(".") for part in path.parts):
        raise EvaluationError("Reference source paths must stay within the repository")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise EvaluationError("Reference source escapes repository")
    return resolved


def _bound(document, reference, sha):
    if (document.reference_sha256, document.reference_version, document.source_run_id) != (sha, reference.reference_version, reference.source_run_id):
        raise EvaluationError("Review input does not bind to the frozen reference")


def prepare_packet(reference_path: Path, output_dir: Path, *, split_path: Path | None = None,
                   annotations_path: Path | None = None, root: Path = ROOT) -> dict:
    if output_dir.exists():
        raise EvaluationError("Review packet output must be a new directory")
    reference, sha = load_reference(reference_path)
    annotations, _ = make_templates(reference, sha)
    split = SplitDocument(reference_sha256=sha, reference_version=reference.reference_version,
                          source_run_id=reference.source_run_id, created_at=datetime.now(UTC), split_lock=annotations.split_lock)
    if split_path:
        split = SplitDocument.model_validate_json(split_path.read_bytes())
        _bound(split, reference, sha)
        validate_split_lock(reference, split.split_lock)
        annotations.split_lock = split.split_lock
    annotation_bytes = None
    if annotations_path:
        if not split_path:
            raise EvaluationError("An annotations template requires its separate split-lock file")
        annotation_bytes = annotations_path.read_bytes()
        provided = AnnotationDocument.model_validate_json(annotation_bytes)
        _bound(provided, reference, sha)
        if provided.split_lock != split.split_lock:
            raise EvaluationError("Annotation template and independent split lock differ")
        expected = {case.case_id: case for case in annotations.cases}
        if len(provided.cases) != len(expected) or {case.case_id for case in provided.cases} != set(expected):
            raise EvaluationError("Annotation template must contain all frozen cases exactly once")
        for case in provided.cases:
            if case.model_dump() != expected[case.case_id].model_dump():
                raise EvaluationError("Only unchanged, wholly pending annotation templates can enter a review packet")
        annotations = provided
    # Verify every frozen input before emitting any file. No mutable label files
    # or the model's conclusions are accepted as primary source records.
    sources = {}
    for name, expected_sha in reference.input_sha256.items():
        content = _source_path(root, name).read_bytes()
        if digest(content) != expected_sha:
            raise EvaluationError("Frozen source hash mismatch: " + name)
        sources[name] = json.loads(content)
    cards = []
    for case in reference.cases:
        if any(set(obj) - OBJECT_FIELDS for obj in case.objects):
            raise EvaluationError("Unexpected object fields need review before display")
        links, raw_sources = {}, []
        def add(url, label, provenance):
            if safe_url(url):
                links.setdefault(url, {"url": url, "label": label, "provenance": provenance})
        for obj in case.objects:
            for field in ("target_paper_id", "citing_id", "paper_id"):
                if obj.get(field):
                    add(identifier_url(obj[field]), "目标论文入口" if field == "target_paper_id" else "调查对象标识入口", "object." + field)
        for loc in case.source_locators:
            if loc.file not in sources:
                # Derived review files not included in the frozen input hash
                # contract are deliberately not read.
                continue
            if Path(loc.file).name not in RAW_FILES:
                # Whitelist navigation fields, not normalized outcomes. These
                # entries are clearly locator-only, never primary evidence.
                if case.task == "identity" and Path(loc.file).name == "scholar.json":
                    scholar = resolve_pointer(sources[loc.file], loc.json_pointer)
                    add(scholar.get("homepage"), "待查学者官方主页入口", "locator-only:" + loc.file)
                continue
            pointer = loc.json_pointer
            node = resolve_pointer(sources[loc.file], pointer)
            if isinstance(node, dict) and isinstance(node.get("response"), dict):
                node = node["response"]
                pointer += "/response"
            raw_sources.append({"file": loc.file, "file_sha256": reference.input_sha256[loc.file], "json_pointer": pointer})
            for url, label in raw_urls(node, identity=case.task == "identity"):
                add(url, label, loc.file + "#" + pointer)
        cards.append({"case_id": case.case_id, "task": case.task, "question": case.question,
                      "objects": case.objects, "split": split.split_lock.assignments[case.case_id],
                      "links": list(links.values()), "raw_source_locators": raw_sources,
                      "source_status": "navigation_only_not_live_checked", "labels": None,
                      "reviewer": None, "reviewed_at": None, "evidence": []})
    now = datetime.now(UTC).isoformat()
    packet = {"schema_version": "0.1", "artifact_type": "member_a_human_review_packet",
              "reference_sha256": sha, "reference_version": reference.reference_version,
              "source_run_id": reference.source_run_id, "created_at": now,
              "split_status": split.split_lock.status, "human_reviewed": False,
              "independent_blind_test_claimed": False, "live_url_checks_performed": False,
              "prediction_files_read": False, "cases": cards}
    output_dir.mkdir(parents=True)
    (output_dir / "cases").mkdir()
    def write_json(name, data):
        (output_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_json("packet.json", packet)
    if annotation_bytes is not None:
        (output_dir / "annotations.json").write_bytes(annotation_bytes)
    else:
        write_json("annotations.json", annotations.model_dump(mode="json"))
    if split_path:
        (output_dir / "split-lock.json").write_bytes(split_path.read_bytes())
    else:
        write_json("split-lock.json", split.model_dump(mode="json"))
    for card in cards:
        (output_dir / "cases" / (card["case_id"] + ".md")).write_text(render_card(card, output_dir / "cases", root), encoding="utf-8", newline="\n")
    (output_dir / "README.md").write_text(render_readme(packet, annotations_path, output_dir), encoding="utf-8", newline="\n")
    manifest = {"artifact_type": "member_a_review_packet_manifest", "created_at": now,
                "reference_sha256": sha, "case_count": len(cards), "split_status": split.split_lock.status,
                "all_human_labels_pending": True, "predictions_read": False,
                "files_sha256": {p.relative_to(output_dir).as_posix(): digest(p.read_bytes()) for p in sorted(output_dir.rglob("*")) if p.is_file()}}
    write_json("manifest.json", manifest)
    return manifest


def render_card(card: dict, directory: Path, root: Path) -> str:
    task = card["task"]
    title, steps = TASKS[task]
    lines = [f"# {card['case_id']} · {title}", "", "[返回入口](../README.md)", "",
             f"分区：`{card['split']}`。核查问题：{card['question']}", "", "## 调查对象", ""]
    for i, obj in enumerate(card["objects"], 1):
        lines.append(f"对象 {i}：")
        lines.extend(f"- `{field}`：{value}" for field, value in obj.items())
        lines.append("")
    lines += ["## 材料入口", "", "下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。", ""]
    for i, link in enumerate(card["links"], 1):
        lines.append(f"- [{i}. {link['label']}](<{link['url']}>)")
    if not card["links"]:
        lines.append("- 当前没有可提取的公开入口；需按调查对象标识人工查找，不能据此判定事实。")
    lines += ["", "原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：", ""]
    for loc in card["raw_source_locators"]:
        path = Path(os.path.relpath(root / loc["file"], directory)).as_posix()
        lines.append(f"- [{loc['file']}](<{path}>)，JSON Pointer：`{loc['json_pointer']}`；哈希见 packet.json。")
    if not card["raw_source_locators"]:
        lines.append("- 未提取到符合原始来源白名单的本地定位；请提供人工实际取得的原始页面或正文。")
    lines += ["", "## 核查步骤", ""] + [f"{i}. {step}" for i, step in enumerate(steps, 1)]
    lines += ["", "## 允许的标签", ""]
    lines += [f"- `{field}`：" + " / ".join(f"`{value}`" for value in values) for field, values in LABELS[task].items()]
    if task == "date_order":
        lines += ["- 另填 `citing_version_id`、`target_version_id`、`version_note`。未知版本对时两个 ID 为空、双方精度 unknown、order=insufficient_precision，说明缺口。"]
    lines += ["", "## 人工记录（待填）", "", "复核者：", "", "实际复核时间（含时区）：", "", "所选标签与判断对象/版本：", "",
              "证据 1（可复制增加）：", "", "- 来源类型（primary_record / primary_text / access_attempt）：", "- 实际打开的 URL 或原始文件路径：", "- 本地文件 SHA-256 / JSON Pointer（使用本地文件时填写）：", "- 页码、章节或来源字段：", "- 实际看到的文字/字段：", "- 为什么支持该标签：", "- 支持哪些评分字段：", "- 实际访问时间（含时区）：", "", "未解决的问题、访问失败或分歧：", "",
              "请在本卡的个人副本填写，不改初始核验包。完成卡片不自动成为评分输入；A 收到后按原意转录为 README 指定的新标注文件，由 C 核对。不得把本卡、packet.json 或 AI 提示本身当原始证据。", ""]
    return "\n".join(lines)


def render_readme(packet: dict, annotations_path: Path | None, output_dir: Path) -> str:
    counts = Counter(card["split"] for card in packet["cases"])
    target = Path(os.path.relpath(annotations_path, output_dir)).as_posix() if annotations_path else "annotations.json"
    reviewed_target = str(Path(target).with_name("annotations-reviewed-v1.json")).replace("\\", "/")
    lines = ["# 成员 A 人工核验包", "", "本包为成员 C 等实际复核者准备材料入口和空白记录卡。全部 24 项人工标签仍待填，未生成质量分数。", "",
             f"分组状态：`{packet['split_status']}`，开发 {counts['development']} 项、保留 {counts['holdout']} 项。",
             "保留组仅含直接引用 4 项、去重 1 项、文献粒度 1 项；身份和日期没有保留案例，不能据此声称五任务的保留集泛化。元数据此前已被查看，本包不构成全新独立盲测集。", "",
             "## 使用顺序", "", "1. 负责人确认并锁定分组，在看保留组人工结论之前冻结独立预测。本工具不读预测文件，不替代负责人对冻结顺序的确认；proposed 状态时请先停止标签填写。",
             "2. 复核者只使用本包的问题、材料入口及自己实际取得的主源进行核查。暂不要阅读系统预测、机器判断或历史审计结论。开发组/保留组均保留真实访问过程。",
             "3. 复制本包到个人工作目录，再按逐案例卡填写实际证据、标签、复核者与时间；可填写 Markdown 卡片，也可填写 annotations.json 的个人副本。保留仓库初始核验包及 manifest 不变。",
             f"4. [规范 pending 模板](<{target}>)与本包 annotations.json 是同一初始模板的副本，均不直接覆盖。C 回传个人填写副本后，A 按原意转录/核验，另存为 `{reviewed_target}`，由 C 确认后作为唯一计分输入；回传副本是中间材料，不另立第二份真值，助手不替人作出判断。",
             "5. completed 项必须有真实复核者/时间/标签/逐字段证据；无法确定时填对应未知枚举，记录查过的材料或失败过程。全部 24 项完成并通过校验后才正式评分。", "",
             "## 逐案例入口", ""]
    for split in ("development", "holdout"):
        lines += [f"### {'开发组' if split == 'development' else '保留组'}", ""]
        for card in packet["cases"]:
            if card["split"] == split:
                lines.append(f"- [{card['case_id']} · {TASKS[card['task']][0]}](cases/{card['case_id']}.md)")
        lines.append("")
    lines += ["## 填写规则", "", "`labels` 对象要含原任务 `task`；其余闭集字段见每张卡。未知不能用 false 代替。`evidence.supports_fields` 覆盖卡片列出的每个评分字段，task、版本 ID 与 version_note 不列入评分字段。",
              "证据类型：primary_record 为原始官方书目/平台记录，primary_text 为正文，access_attempt 为真实访问失败记录。确定标签须有主源，不能只靠失败记录。",
              "每条证据需记录 URL 或原始文件、locator、observation、rationale、supports_fields、accessed_at；本地文件再附 SHA-256，JSON 可附 JSON Pointer。访问时间不得晚于复核完成时间。",
              "引用关系应核对参考文献/正文，不能把数据库边当作人工答案。下载入口、版本关联、姓名匹配均只是核查线索。本包未执行联网验证，也没有复制任何预测标签或机器审计结论。",
              "`packet.json` 保存链接来源与原始响应定位；`manifest.json` 保存本包文件哈希。它们只用于材料追溯，本身不充当人工主源。", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--split-lock", type=Path)
    parser.add_argument("--annotations-template", type=Path)
    args = parser.parse_args(argv)
    try:
        result = prepare_packet(args.reference, args.output_dir, split_path=args.split_lock, annotations_path=args.annotations_template)
    except (ValueError, OSError, KeyError, IndexError, TypeError) as error:
        print(f"Review packet not generated: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"case_count": result["case_count"], "split_status": result["split_status"], "human_labels": "all_pending", "network_requests": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
