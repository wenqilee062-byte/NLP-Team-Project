"""Build a self-contained offline interactive dashboard with interactive model switching (Qwen3.8-27B vs DeepSeek V4 Flash)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _pack_model_run(
    *,
    llm_run: Path,
    eval_json: Path,
    opinions: list[dict[str, Any]],
    baseline_by_key: dict[tuple[str, str], dict[str, Any]],
    human_by_code: dict[str, dict[str, Any]],
    ev_dir: Path,
) -> dict[str, Any]:
    llm_ev = _load(llm_run / "evidence.json")["data"]
    llm_log = _load(llm_run / "process_log.json")["data"]
    llm_summary = _load(llm_run / "run_summary.json")["data"]
    followups = _load(llm_run / "secondary_followups.json") if (llm_run / "secondary_followups.json").is_file() else []
    llm_summaries = _load(llm_run / "llm_survey_summary.json") if (llm_run / "llm_survey_summary.json").is_file() else {}
    evaluation = _load(eval_json) if eval_json.is_file() else None

    l_by_key = {(r["paper_id"], r["citing_id"]): r for r in llm_ev}
    steps_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for st in llm_log:
        tp, ci = st.get("target_paper_id"), st.get("citing_id")
        if tp and ci:
            steps_by_key.setdefault((tp, ci), []).append({
                "step_id": st["step_id"],
                "action": st["action"],
                "decision": st["decision"],
                "reason": st["reason"],
            })

    role_labels = {
        "passage": "核对片段",
        "reference": "对应书目",
        "appraisal": "另处正面评价",
        "setup": "实验设置",
        "results": "实验结果表",
        "original": "原程序首命中",
        "appendix": "附录机制",
        "authors": "作者署名",
    }

    items: list[dict[str, Any]] = []
    for r in opinions:
        code = r["code"]
        key = (r["target"], r["citing"])
        b_rec = baseline_by_key.get(key) or {}
        l_rec = l_by_key.get(key) or {}
        h_rec = human_by_code.get(code)

        imgs = []
        for s in r.get("images") or []:
            role_key = s["image"].split("-")[-1].split(".")[0]
            imgs.append({
                "page": s["page"],
                "label": role_labels.get(role_key, "原文截图"),
                "src": f"../关系核验/{s['image']}",
            })

        scholars = [
            {
                "name": p["name"],
                "honor": p["honor"],
                "note": p.get("note", ""),
                "url": (p.get("source") or {}).get("url", ""),
            }
            for p in (r.get("scholar_profiles") or [])
        ]

        local_pdf = None
        if r.get("sha256"):
            cand = ev_dir / "档案/sources" / r["sha256"] / "original.pdf"
            if cand.is_file():
                local_pdf = f"../档案/sources/{r['sha256']}/original.pdf"

        item: dict[str, Any] = {
            "code": code,
            "target_name": r["target_name"],
            "title": r["title"],
            "version": r.get("version"),
            "pdf_url": r.get("pdf_url"),
            "local_pdf": local_pdf,
            "judgment": (h_rec.get("note") if h_rec else None) or r.get("judgment"),
            "proposed_labels": r.get("proposed_labels"),
            "proposed_main": bool(r.get("main_claim_candidate")),
            "original_quote": r.get("original_quote"),
            "original_page": r.get("original_page"),
            "baseline_labels": b_rec.get("labels"),
            "baseline_status": b_rec.get("check_status"),
            "baseline_main": b_rec.get("include_in_main") is True,
            "llm_labels": l_rec.get("labels"),
            "llm_status": l_rec.get("check_status"),
            "llm_main": l_rec.get("include_in_main") is True,
            "llm_page": (l_rec.get("position") or {}).get("pdf_page"),
            "llm_quote": l_rec.get("quote"),
            "llm_finding_zh": l_rec.get("context_summary"),
            "llm_steps": steps_by_key.get(key, []),
            "human_saved": h_rec is not None,
            "human_labels": h_rec.get("final_labels") if h_rec else None,
            "human_decision": h_rec.get("decision") if h_rec else None,
            "images": imgs,
            "scholars": scholars,
        }

        if code == "X01" and followups:
            fu = followups[0]
            item.update({
                "baseline_labels": None,
                "baseline_status": "not_discovered_in_baseline",
                "baseline_main": False,
                "llm_labels": fu.get("labels"),
                "llm_status": fu.get("status"),
                "llm_main": bool(fu.get("include_in_main")),
                "llm_page": fu.get("best_page"),
                "llm_quote": fu.get("quote"),
                "llm_finding_zh": fu.get("concise_finding_zh"),
                "llm_steps": [
                    {
                        "step_id": st["step_id"],
                        "action": st["action"],
                        "decision": st["decision"],
                        "reason": st["reason"],
                    }
                    for st in llm_log
                    if st.get("evidence_id") == fu["code"] or st.get("action") == "follow_secondary_reference"
                ],
            })
        items.append(item)

    return {
        "llm_meta": llm_summary,
        "llm_summaries": llm_summaries,
        "followups": followups,
        "evaluation": evaluation,
        "items": items,
    }


def build(*, root: Path, output_dir: Path) -> Path:
    ev_dir = root / "deliverables/课程提交框架/02_系统输出与证据"
    llm_dir = ev_dir / "LLM智能体运行"
    opinions = _load(ev_dir / "关系核验/关系意见.json")
    baseline_ev = _load(ev_dir / "档案/provenance/evidence.json")["data"]
    baseline_by_key = {(r["paper_id"], r["citing_id"]): r for r in baseline_ev}

    human_path = ev_dir / "关系核验/人工验收/当前核验记录.json"
    human_by_code: dict[str, dict[str, Any]] = {}
    if human_path.is_file():
        for row in _load(human_path).get("reviews") or []:
            human_by_code[row["code"]] = row

    models: dict[str, Any] = {}
    qwen_run = llm_dir / "c-full-llm-qwen-v2"
    ds_run = llm_dir / "c-full-llm-deepseek-v2"
    if qwen_run.is_dir():
        models["qwen3.8-27b"] = _pack_model_run(
            llm_run=qwen_run,
            eval_json=llm_dir / "基线与Qwen对照评测.json",
            opinions=opinions,
            baseline_by_key=baseline_by_key,
            human_by_code=human_by_code,
            ev_dir=ev_dir,
        )
    if ds_run.is_dir():
        models["deepseek-chat"] = _pack_model_run(
            llm_run=ds_run,
            eval_json=llm_dir / "基线与DeepSeek_v2对照评测.json",
            opinions=opinions,
            baseline_by_key=baseline_by_key,
            human_by_code=human_by_code,
            ev_dir=ev_dir,
        )

    four_arm = _load(llm_dir / "四组模型横向对照汇总.json") if (llm_dir / "四组模型横向对照汇总.json").is_file() else None
    default_model = "qwen3.8-27b" if "qwen3.8-27b" in models else next(iter(models))

    payload = {
        "scholar": {"name": "陈露", "affiliation": "上海交通大学"},
        "default_model": default_model,
        "model_options": [
            {"id": "qwen3.8-27b", "label": "Qwen3.8-27B v2（推荐主模型 · 快 2.4× · 主结论 F1 88.9%）"},
            {"id": "deepseek-chat", "label": "DeepSeek V4 Flash v2（细粒度 Micro-F1 81.4%）"},
        ],
        "four_arm": four_arm,
        "models": models,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "dashboard_data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tpl = (root / "src/scholar_c/templates/dashboard.html").read_text(encoding="utf-8")
    raw_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html_out = tpl.replace("__DASHBOARD_DATA_JSON__", raw_json)
    out_html = output_dir / "index.html"
    out_html.write_text(html_out, encoding="utf-8")
    return out_html


def main() -> None:
    parser = argparse.ArgumentParser(description="Build multi-model offline visualization dashboard.")
    parser.add_argument("--output", type=Path, default=Path("deliverables/课程提交框架/02_系统输出与证据/可视化看板"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = build(root=root, output_dir=args.output)
    print(f"Built multi-model offline dashboard at {out}")


if __name__ == "__main__":
    main()
