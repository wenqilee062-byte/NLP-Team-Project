"""Offline initial C acceptance report. Never writes human labels or frozen inputs.

Run with the locked environment: .venv/Scripts/python.exe scripts/inspect_member_c.py
--output deliverables/member-c-initial-20261206
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import html
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "data/20261206-enriched"
HANDOFF = "handoff/20261206-member-b"
PACKET = "evaluation/member-a-human-review-v1"
WORK = "evaluation/member-a-review-working-20261206"
NAMES = ["LGESQL", "StateNet", "Schema-Guided", "ShadowGNN"]


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summarize(representatives, groups, reviews, supplements):
    """Count relations separately from unique citing IDs; reject ambiguous joins."""
    ids = [p["paper_id"] for p in representatives]
    require(len(set(ids)) == len(ids) and set(ids) == set(groups), "Target groups mismatch")
    pool = [r for rows in groups.values() for r in rows]
    keys = [(r["target_paper_id"], r["citing_id"]) for r in pool]
    require(len(set(keys)) == len(keys), "Duplicate relation keys")
    for target, rows in groups.items():
        require(all(r["target_paper_id"] == target for r in rows), "Wrong target association")
        require(all(not r["selected_for_deep_read"] or r["candidate_selected"] for r in rows), "Deep read outside candidates")
    candidates = [r for r in pool if r["candidate_selected"]]
    deep = [r for r in pool if r["selected_for_deep_read"]]
    deep_keys = {(r["target_paper_id"], r["citing_id"]) for r in deep}
    review_keys = [(r["target_paper_id"], r["citing_id"]) for r in reviews]
    require(len(set(review_keys)) == len(review_keys), "Duplicate review keys")
    require(set(review_keys) == deep_keys, "Initial worksheet must cover exactly the deep-read queue")
    extra_abstracts = {(r["target_paper_id"], r["citing_id"]): r for r in supplements
                       if r.get("status") == "source_abstract_available" and r.get("abstract") and r.get("source_url")}

    def count(rows):
        return {"relations": len(rows), "unique_citing_record_ids": len({r["citing_id"] for r in rows}),
                "database_confirmed": sum(r["relation_status"] == "database_confirmed" for r in rows),
                "base_abstract_available": sum(bool(r.get("abstract")) for r in rows),
                "abstract_available_with_supplements": sum(bool(r.get("abstract")) or (r["target_paper_id"], r["citing_id"]) in extra_abstracts for r in rows),
                "has_full_text_locator": sum(bool(r.get("full_text_candidates")) for r in rows),
                "date_precision": dict(Counter(r.get("publication_date_precision") or "unknown" for r in rows))}

    per_target = []
    for p in representatives:
        target = p["paper_id"]
        rr = [r for r in reviews if r["target_paper_id"] == target]
        per_target.append({"paper_id": target, "title": p["title"],
                           "discovered": count(groups[target]),
                           "candidates": count([r for r in candidates if r["target_paper_id"] == target]),
                           "deep_read_planned": count([r for r in deep if r["target_paper_id"] == target]),
                           "not_started": sum(r["status"] == "not_started" for r in rr),
                           "verified": sum(r["check_status"] == "verified" for r in rr)})
    return {"discovered": count(pool), "candidates": count(candidates), "deep_read_planned": count(deep),
            "per_target": per_target,
            "review_state": {"input_kind": "initial_template_not_actual_B_return", "rows": len(reviews),
                             "not_started": sum(r["status"] == "not_started" for r in reviews),
                             "verified": sum(r["check_status"] == "verified" for r in reviews),
                             "populated_evidence_ids": sum(bool(r.get("evidence_id")) for r in reviews),
                             "positive_impact_assessment": None},
            "counting_notes": ["Relations use (target_paper_id, citing_id). Unique record IDs are not verified work families or independent teams.",
                               "Full-text locators are not successful downloads. Abstracts are not citation passages.",
                               "Zero verified rows means no verified results in the supplied initial template; it does not establish absence of positive impact." ]}


def verify_hashes(base, hashes):
    result = []
    for relative, expected in hashes.items():
        path = (base / relative).resolve()
        require(path.is_relative_to(base.resolve()), "Hash path escapes root")
        actual = sha(path) if path.is_file() else None
        result.append({"file": path.relative_to(ROOT).as_posix(), "expected": expected, "actual": actual, "matches": actual == expected})
    return result


def table(headers, rows):
    esc = lambda x: html.escape(str(x))
    return "<table><thead><tr>" + "".join(f"<th>{esc(h)}</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows) + "</tbody></table>"


METHOD = """检查方法与复现说明
1. 确认版本：以 git HEAD、run_id=20261206-enriched、检索截止日2026-12-05界定本次输入，避免混入实验队列。
2. 结构校验：复用 A 的 validate_run、read_handoff、validate_review_results；检查字段类型、运行ID、联合键、配额和初始状态。
3. 独立重算：直接读取 citing_papers 的选择标记，按目标论文统计发现、候选与计划深读；跨目标仅对 citing_id 去重。摘要附表按联合键匹配，保留基础/补充后的两个口径。
4. 完整性：核验人工包 manifest 和冻结记录 SHA-256。哈希一致只说明字节与记录相符，不证明远端资料为真。
5. 评测门槛：运行 evaluate_member_a.py check，由校验程序读取冻结预测确认齐备，不向复核者展示逐例预测答案，不写人工标签。ready=false 或标签未完成时不计算质量分数。
6. 实验复算：调用 replay_member_a_experiments.py，以冻结缓存重算已有结果；该工具阻断网络/DNS，历史请求和耗时不算本次在线测量。
7. 代码验证：运行现有及本次新增测试。测试只能验证程序行为，不能证明正文语义或作者荣誉。
8. 不改原件：执行前后对 Git 跟踪的全部文件计算 SHA-256，逐个比较。输出另存到新的 deliverables 子目录。
9. 人工核验：打开 human_review_todo.csv 对应原案例卡，在个人副本中查主源，记录版本、页码/字段、观察、理由、实际时间。使用未知枚举记录查不到的材料；不要根据 AI 或数据库判断填答案。
10. 后续正文回查：B 回传后，将每个主报告结论连接至 evidence_id，核对目标、原文、版本、页码/章节及作者重合。结构检查通过不能替代人工阅读。

重新执行（仓库根目录，必须使用一个尚不存在的输出目录）：
.venv\\Scripts\\python.exe scripts/inspect_member_c.py --output deliverables/member-c-initial-repeat-01
当前脚本仅检查正式初始交接模板，不自动发现或评估 B 的新回传；收到新 evidence.json 后须明确增加正式证据消费与语义抽查流程。
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    out = args.output.resolve()
    require(out.is_relative_to(ROOT / "deliverables"), "Output must be a new directory under deliverables/")
    require(not out.exists(), "Output directory already exists; use a new name")
    started = now()
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    before = {p: sha(ROOT / p) for p in tracked if p and (ROOT / p).is_file()}
    out.mkdir(parents=True)
    sys.path.insert(0, str(ROOT / "src"))
    from scholar_a.cli import validate_run
    from scholar_a.consumer import read_handoff, handoff_summary, validate_review_results
    checks = []

    def check(name, function):
        tick = time.perf_counter()
        try:
            details = function()
            checks.append({"name": name, "status": "passed", "seconds": round(time.perf_counter()-tick, 3), "details": details})
            return details
        except Exception as exc:
            checks.append({"name": name, "status": "failed", "seconds": round(time.perf_counter()-tick, 3), "error": str(exc)})
            return None

    check("formal_run_contract", lambda: validate_run(ROOT / SOURCE))
    check("handoff_consumer", lambda: handoff_summary(read_handoff(ROOT / HANDOFF)))
    check("initial_worksheet_contract", lambda: validate_review_results(ROOT / HANDOFF, ROOT / HANDOFF / "review_template.json"))
    representatives = read(ROOT / SOURCE / "representative_papers.json")["data"]
    groups = read(ROOT / SOURCE / "citing_papers.json")["data"]
    reviews = read(ROOT / HANDOFF / "review_template.json")["data"]
    metrics = summarize(representatives, groups, reviews, read(ROOT / "data/20261206-prehandoff-metadata/abstract_supplements.json")["data"])
    write_json(out / "coverage_stats.json", metrics)
    packet_manifest = read(ROOT / PACKET / "manifest.json")
    freeze = read(ROOT / WORK / "freeze-record.json")
    hashes = verify_hashes(ROOT / PACKET, packet_manifest["files_sha256"])
    hashes += verify_hashes(ROOT, freeze["artifact_sha256"])
    hashes += verify_hashes(ROOT, freeze["reference_source_sha256_verified"])
    hashes += verify_hashes(ROOT, {"evaluation/member-a-reference-v1.json": packet_manifest["reference_sha256"]})
    write_json(out / "frozen_hash_checks.json", hashes)
    check("frozen_hashes", lambda: require(all(h["matches"] for h in hashes), "Frozen artifact hash mismatch"))

    commands = []
    def execute(name, arguments):
        tick = time.perf_counter()
        begin = now()
        result = subprocess.run([sys.executable, *arguments], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace")
        record = {"name": name, "started_at": begin, "finished_at": now(), "seconds": round(time.perf_counter()-tick, 3),
                  "arguments": [sys.executable, *map(str, arguments)], "exit_code": result.returncode,
                  "stdout": result.stdout, "stderr": result.stderr}
        commands.append(record)
        checks.append({"name": name, "status": "passed" if result.returncode == 0 else "failed", "seconds": record["seconds"], "exit_code": result.returncode})
        print(f"{name}: exit={result.returncode}", flush=True)
        return record

    execute("evaluation_readiness_check", ["scripts/evaluate_member_a.py", "check", "--reference", "evaluation/member-a-reference-v1.json",
            "--annotations", WORK + "/annotations.json", "--predictions", WORK + "/predictions-baseline.json", "--output", str(out / "evaluation_readiness.json")])
    execute("offline_experiment_replay", ["scripts/replay_member_a_experiments.py", "--output", str(out / "experiment_replay")])
    execute("pytest", ["-m", "pytest", "-q", "--basetemp", str(out / "test_temp")])
    annotations = read(ROOT / PACKET / "annotations.json")
    evaluation = {"case_count": len(annotations["cases"]), "split_counts": dict(Counter(annotations["split_lock"]["assignments"].values())),
                  "status_counts": dict(Counter(c["status"] for c in annotations["cases"])),
                  "human_completed": sum(c["status"] == "completed" and c["human_reviewed"] is True for c in annotations["cases"]),
                  "quality_metrics_computed": False}
    def csv_file(name, fields, rows):
        with (out / name).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: ("'" + str(row[k]) if isinstance(row[k], str) and row[k].startswith(("=", "+", "-", "@")) else row[k]) for k in fields})
    csv_file("human_review_todo.csv", ["case_id", "task", "split", "status", "question", "case_file"], [
        {"case_id": c["case_id"], "task": c["task"], "split": annotations["split_lock"]["assignments"][c["case_id"]],
         "status": c["status"], "question": c["question"], "case_file": f"{PACKET}/cases/{c['case_id']}.md"} for c in annotations["cases"]])
    review_map = {(r["target_paper_id"], r["citing_id"]): r for r in reviews}
    supplements = read(ROOT / HANDOFF / "metadata_supplements.json")["data"]
    corrections = {(r["target_paper_id"], r["citing_id"]): r["corrected_doi"] for r in supplements["identifier_corrections"]}
    candidate_rows = []
    for target, rows in groups.items():
        for r in rows:
            if not r["candidate_selected"]:
                continue
            key = (target, r["citing_id"])
            candidate_rows.append({"target_paper_id": target, "citing_id": r["citing_id"], "title": r["title"],
                                   "selected_for_deep_read": r["selected_for_deep_read"], "database_relation_status": r["relation_status"],
                                   "review_status": review_map[key]["status"] if key in review_map else "not_selected_for_deep_read",
                                   "evidence_id": review_map.get(key, {}).get("evidence_id") or "",
                                   "locator_doi": corrections.get(key, r.get("external_ids", {}).get("doi", "")),
                                   "full_text_locators": " | ".join(r.get("full_text_candidates", []))})
    csv_file("candidate_coverage.csv", list(candidate_rows[0]), candidate_rows)
    after = {p: sha(ROOT / p) if (ROOT / p).is_file() else None for p in before}
    unchanged = before == after
    write_json(out / "source_integrity.json", {"tracked_files_checked": len(before), "all_unchanged": unchanged,
               "changed_files": [p for p in before if before[p] != after[p]], "files_sha256_before": before})
    check("tracked_inputs_unchanged", lambda: require(unchanged, "Tracked input changed during checks"))
    packages = {p: importlib.metadata.version(p) for p in ("pydantic", "httpx", "pytest")}
    lock = {}
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith((" ", "#")):
            name, version = line.strip().split("==")
            lock[name] = {"expected": version, "installed": importlib.metadata.version(name)}
    check("locked_dependencies", lambda: require(all(v["expected"] == v["installed"] for v in lock.values()), "Installed package differs from lock"))
    write_json(out / "environment.json", {"python": sys.version, "executable": sys.executable, "packages": packages, "lock_comparison": lock})
    write_json(out / "command_results.json", commands)
    result = {"artifact_type": "member_c_initial_offline_inspection", "started_at": started, "finished_at": now(),
              "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "run_id": "20261206-enriched", "source_cutoff": "2026-12-05", "checks": checks,
              "evaluation": evaluation, "all_executed_checks_passed": all(c["status"] == "passed" for c in checks),
              "human_labels_written": 0, "citation_full_texts_read": 0, "live_source_requests": 0,
              "scope": "Local structure, declared state and frozen experiment reproducibility only; no semantic or human acceptance claim."}
    write_json(out / "inspection.json", result)
    (out / "检查方法.txt").write_text(METHOD, encoding="utf-8")
    journal = ["成员C初步工作日志（Codex辅助执行；不是人工正文核验记录）", f"开始：{started}", f"结束：{result['finished_at']}",
               f"代码版本：{result['git_head']}", "正式输入：20261206-enriched；检索截止：2026-12-05", "",
               "环境准备：识别 Python 3.12.7；系统现有依赖不匹配锁文件，创建 .venv 并安装17项锁定依赖。",
               "安装在受限环境下首次联网失败；获工具批准后在受限环境外安装成功。未修改系统 Python 依赖。",
               "检查阶段未访问远端来源、未调用 LLM API、未填写人工标签；依赖安装另需联网。",
               "评测检查由程序读取冻结预测以确认齐备；报告与待办不展示逐例预测答案。",
               "首次预检未传入预测参数，额外产生explicit_predictions_pending；最终版显式传入已冻结预测后重新检查，以最终版为准。", ""]
    for c in checks:
        journal.append(f"{c['name']}: {c['status']}；耗时 {c['seconds']}秒" + (f"；{c['error']}" if "error" in c else ""))
    journal += ["", f"原有跟踪文件检查：{len(before)}份，执行前后完全一致={unchanged}",
                "已产出：初步报告HTML、覆盖统计JSON、80条候选覆盖CSV、24例人工核验待办CSV、命令输出、哈希校验、检查方法和本日志。",
                "未完成：B正式证据消费、正文语义与荣誉核验、C独立人工标注、影响力结论、全流程课程验收。",
                "后续1：C按待办表独立查主源，保存个人副本；完成后由A校验评分。",
                "后续2：B交付5条pilot真实证据和过程日志；C再接入正式证据模型、结论关联和原文回查。",
                "后续3：只有真实证据到位后才生成影响力案例与语义质量指标。"]
    (out / "工作日志.txt").write_text("\n".join(journal) + "\n", encoding="utf-8")
    status_rows = [(c["name"], c["status"], c.get("error", "")) for c in checks]
    summary_rows = []
    for i, p in enumerate(metrics["per_target"]):
        summary_rows.append([NAMES[i], p["discovered"]["relations"], p["discovered"]["database_confirmed"], p["candidates"]["relations"],
                             p["deep_read_planned"]["relations"], p["not_started"], p["verified"]])
    stage_table = table(["对象", "发现关系", "数据库确认", "入选候选", "计划深读", "未开始", "已验证正文"], summary_rows)
    c, d = metrics["candidates"], metrics["deep_read_planned"]
    readiness = read(out / "evaluation_readiness.json") if (out / "evaluation_readiness.json").exists() else {}
    pytest_record = next(r for r in commands if r["name"] == "pytest")
    issue_rows = [
        ["P0", "尚无B实际核查回传", "模板30条未开始；全文链接不代表已读", "B先交付5条pilot及真实过程日志"],
        ["P0", "人工标签尚未完成", f"24例，开发18/留出6；ready={readiness.get('ready')}", "C独立查主源，A校验评分"],
        ["P1", "paper_id含义随接口不同", "工作表paper_id指引用论文；正式证据paper_id应指目标", "映射时取target_paper_id，保留联合键"],
        ["P1", "已有DOI粒度纠错", "10.32473/flairs.36 → 10.32473/flairs.36.133072", "定位用单篇DOI，历史citing_id不重写；本次未重新联网核实"],
        ["P1", "书籍需章节定位", "Neural Approaches to Conversational Information Retrieval", "B记录实际章节、所读版本及引用位置"],
        ["P2", "仍有摘要缺口", f"补充后候选{c['abstract_available_with_supplements']}/80，深读{d['abstract_available_with_supplements']}/30", "记录缺口，不用相关预印本冒充正式版"],
        ["P2", "计数单位不同", "80关系/77记录ID；30关系/29记录ID", "独立团队数与作品族数不能由记录ID直接推出"]]
    body = f"""<header><p class="eyebrow">成员 C · 初步交接检查 / 2026-12-06</p><h1>先确认数据可靠交接，再形成影响力结论</h1>
<p>陈露 · Text-to-SQL 与对话 · 正式运行 <code>20261206-enriched</code> · 检索截止 2026-12-05</p></header>
<aside>本报告完成本地结构、统计、完整性与复算检查。尚无正文核查结果，不能据此判断正向影响力；人工标签仍由成员C独立完成。</aside>
<section class="cards"><div><b>{c['relations']}</b>正式候选关系<small>{c['unique_citing_record_ids']} 个唯一记录ID</small></div><div><b>{d['relations']}</b>计划深读关系<small>{d['unique_citing_record_ids']} 个唯一记录ID</small></div><div><b>{metrics['review_state']['verified']}</b>模板中已验证正文<small>30条仍未开始</small></div><div><b>{evaluation['human_completed']}/24</b>人工核验完成<small>18开发＋6留出</small></div></section>
<h2>1. 检查结论与范围</h2><p>执行检查是否全部通过：<strong>{result['all_executed_checks_passed']}</strong>。即使结构检查通过，也不代表B正文核查、C人工核验或课程全流程完成。</p>
{table(['检查项','结果','说明'], status_rows)}
<p>测试实际输出：</p><pre>{html.escape(pytest_record['stdout'].strip())}</pre>
<p>核验包及冻结记录共检查{len(hashes)}条哈希绑定；其中可能重复绑定同一文件。原有{len(before)}份Git跟踪文件前后未变：{unchanged}。哈希证明版本相符，不证明资料真伪。</p>
<h2>2. 逐代表作覆盖</h2>{stage_table}
<p>发现池共{metrics['discovered']['relations']}条关系，{metrics['discovered']['database_confirmed']}条数据库确认；80条候选全部数据库确认。此处“数据库确认”不等于“已在正文核实”。</p>
<p>基础摘要可用：候选{c['base_abstract_available']}/80、深读{d['base_abstract_available']}/30；合并明确来源的摘要附表后：{c['abstract_available_with_supplements']}/80、{d['abstract_available_with_supplements']}/30。所有候选都有全文定位线索，本次未下载验证。</p>
<p>当前提供的初始模板中，正文verified为0/30、候选verified覆盖为0/80；正向比例、语义准确率和影响力结论均为“尚不可计算”，不能写成影响力为零。</p>
<h2>3. 风险与接续任务</h2>{table(['优先级','事项','当前依据','下一步'], issue_rows)}
<h2>4. 人工评测准备</h2><p>24例原始标签均为pending。留出6例只覆盖直接引用、去重和文献粒度，不支持五类任务整体泛化结论。就绪检查实际阻塞：{html.escape(str(readiness.get('blockers')))}。没有计算质量指标。</p>
<p>人工核验待办表只列问题与原案例入口，不包含预测答案。先查原文/原始主源，再在副本中记录判断、证据、复核者和真实时间。</p>
<h2>5. 检查方法</h2><pre>{html.escape(METHOD)}</pre>
<h2>6. 初步调研报告框架</h2><p>四篇代表作由团队确认纳入。正式范围保持每篇最多20条候选，深读10/10/5/5。不以本次抽样的篇数比较四篇的总体影响力。</p>
<p>待B证据到位后，每篇章节依次补入：实际核查范围、采用/扩展/评价证据、背景/基线/局限、作者重合与身份、未解决事项。现阶段不生成任何未经正文支持的影响力案例。</p>
<h2>7. 文件与工作日志</h2><ul><li><a href="candidate_coverage.csv">80条候选覆盖表</a></li><li><a href="human_review_todo.csv">24例人工核验待办</a></li><li><a href="coverage_stats.json">机器可读覆盖统计</a></li><li><a href="inspection.json">检查结果</a></li><li><a href="command_results.json">完整命令与输出</a></li><li><a href="检查方法.txt">检查方法与复现</a></li><li><a href="工作日志.txt">工作日志</a></li></ul>
<footer>生成：{html.escape(result['finished_at'])}（UTC+8） · 代码：{result['git_head'][:12]} · Codex辅助执行，非人工阅读签字</footer>"""
    css = """body{font:16px/1.75 'Microsoft YaHei',sans-serif;color:#203142;background:#f5f7fa;margin:0}main{max-width:1180px;margin:auto;padding:40px}header{border-top:5px solid #11776e;padding:20px 0}h1{font-size:32px;line-height:1.35}h2{margin-top:40px;font-size:23px}p{max-width:1000px}.eyebrow{color:#11776e;font-weight:700}aside{background:#fff3d9;border-left:4px solid #b88220;padding:16px}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:25px 0}.cards div{background:white;border:1px solid #dbe3ea;padding:20px}.cards b{font-size:34px;display:block;color:#11776e}.cards small{display:block;color:#5d6d7d}table{width:100%;border-collapse:collapse;background:white;font-size:14px}th,td{padding:10px;border:1px solid #dae2e9;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e6eeef}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eaf0f4;padding:18px;font:14px/1.8 Consolas,'Microsoft YaHei',monospace}a{color:#096a81}footer{margin-top:40px;color:#5d6d7d;font-size:13px}@media(max-width:760px){main{padding:16px}.cards{grid-template-columns:repeat(2,1fr)}table{font-size:12px}td,th{padding:6px}}@media print{body{background:white}main{padding:0}h2{break-after:avoid}tr{break-inside:avoid}}"""
    (out / "初步检查报告.html").write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>成员C初步检查报告</title><style>' + css + '</style><main>' + body + '</main></html>', encoding="utf-8")
    write_json(out / "output_manifest.json", {p.relative_to(out).as_posix(): sha(p) for p in sorted(out.rglob("*")) if p.is_file()})
    print(json.dumps({"output": str(out), "checks_passed": result["all_executed_checks_passed"], "metrics": {k: metrics[k] for k in ("discovered", "candidates", "deep_read_planned")}}, ensure_ascii=False))
    return 0 if result["all_executed_checks_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
