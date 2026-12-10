"""Generate Nature-style publication figures for the course design report and presentation.

Follows nature-figure Python backend rules:
- Editable TrueType fonts in PDF (pdf.fonttype = 42)
- Clean top/right spine removal, restrained colorblind-safe NPG/Okabe-Ito palette
- Render-time panel alignment gate via nature-figure/scripts/audit_panel_alignment.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np

NATURE_SCRIPTS = Path(r"C:\Users\Luobo2718\.gemini\config\skills\nature-skills\skills\nature-figure\scripts")
if NATURE_SCRIPTS.is_dir():
    sys.path.insert(0, str(NATURE_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment  # type: ignore

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "deliverables/课程提交框架/01_课程设计报告/figures"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Nature-style rcParams (supports crisp Chinese + Latin sans-serif on Windows)
mpl.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Microsoft YaHei", "Arial", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.labelsize": 8.5,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "legend.fontsize": 7.5,
    "axes.spines.right": False,
    "axes.spines.top": False,
    "axes.linewidth": 0.8,
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "legend.frameon": False,
})

# Colorblind-safe restrained academic palette
C_GREY = "#8C9BA5"
C_AMBER = "#E69F00"
C_BLUE = "#0072B2"
C_TEAL = "#009E73"
C_CORAL = "#D55E00"
C_LIGHT = "#CBD5E1"


def make_fig1_comparison() -> Path:
    """Two-panel Nature figure: (a) 4-arm evaluation metrics; (b) Accuracy vs Latency Pareto."""
    data = json.loads(
        (ROOT / "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/四组模型横向对照汇总.json").read_text("utf-8")
    )
    arms = data["arms"]
    short_labels = ["规则基线\n(LLM=0)", "DeepSeek\nv1", "DeepSeek\nv2", "Qwen3.8-27B\nv2 (主模型)"]
    colors = [C_GREY, C_AMBER, C_BLUE, C_TEAL]

    located = [a["metrics"]["located_rate"] * 100 for a in arms]
    exact = [a["metrics"]["exact_match_rate"] * 100 for a in arms]
    micro_f1 = [a["metrics"]["micro_f1"] * 100 for a in arms]
    main_f1 = [a["metrics"]["main_inclusion"]["f1"] * 100 for a in arms]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(7.6, 3.25), dpi=300,
        gridspec_kw={"width_ratios": [1.0, 1.0], "wspace": 0.34}
    )

    # Panel a: Grouped bar chart across 4 metrics
    metrics_names = ["正文定位", "完全匹配", "Micro-F1", "主结论F1"]
    matrix = np.array([located, exact, micro_f1, main_f1])  # shape (4 metrics, 4 arms)
    x = np.arange(len(metrics_names))
    w = 0.20
    offsets = [-1.5 * w, -0.5 * w, 0.5 * w, 1.5 * w]
    for i in range(4):
        bars = ax1.bar(x + offsets[i], matrix[:, i], width=w, color=colors[i], label=short_labels[i].replace("\n", " "), edgecolor="white", linewidth=0.4)
        for b in bars:
            h = b.get_height()
            ax1.text(
                b.get_x() + b.get_width() / 2, h + 1.8,
                f"{h:.0f}",
                ha="center", va="bottom", fontsize=5.8, color="#263238"
            )
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics_names)
    ax1.set_ylabel("评测得分 (%)")
    ax1.set_ylim(0, 105)
    ax1.legend(loc="upper center", ncol=2, columnspacing=0.9, handlelength=1.0, bbox_to_anchor=(0.48, 1.24))
    ax1.text(-0.15, 1.18, "a", transform=ax1.transAxes, fontsize=11, fontweight="bold", va="top")

    # Panel b: Latency vs Main Inclusion F1 & Micro-F1 (LLM arms)
    llm_arms = arms[1:]
    llm_colors = [C_AMBER, C_BLUE, C_TEAL]
    lats = [a["meta"]["total_latency_seconds"] for a in llm_arms]
    mf1 = [a["metrics"]["main_inclusion"]["f1"] * 100 for a in llm_arms]
    toks = [a["meta"]["total_tokens"] / 1000.0 for a in llm_arms]

    # Subtle optimal quadrant shading (no strokes crossing labels)
    ax2.axvspan(105, 245, ymin=0.58, ymax=0.98, color="#e6f7f5", alpha=0.85, linewidth=0, zorder=0)
    ax2.text(175, 106.5, "帕累托高优区 (高精度·低延迟)", ha="center", va="top", fontsize=6.4, color="#0f5c5e", fontweight="bold")

    # Connect v1 -> v2 iteration arrow
    ax2.annotate(
        "", xy=(lats[1] - 10, mf1[1] - 2.0), xytext=(lats[0] + 10, mf1[0] + 2.0),
        arrowprops=dict(arrowstyle="->", color="#64748b", lw=1.0, ls="--")
    )
    ax2.text(335, 57.5, "主体归因迭代", ha="center", va="center", fontsize=6.4, color="#475569")

    for i in range(3):
        size = 55 + toks[i] * 1.1
        ax2.scatter(lats[i], mf1[i], s=size, color=llm_colors[i], edgecolors="#1e293b", linewidths=0.8, zorder=4)
    ax2.text(lats[0] - 6, mf1[0] - 7.5, "DeepSeek v1\nF1 53.3% · 误报 6", ha="center", va="top", fontsize=6.5, color="#92400e")
    ax2.text(lats[1] - 16, mf1[1] + 6.5, "DeepSeek v2\nF1 75.0% · Micro-F1 81.4%", ha="center", va="bottom", fontsize=6.5, color="#075985")
    ax2.text(lats[2] + 18, mf1[2] - 8.5, "Qwen3.8-27B v2\nF1 88.9% · 误报 0\n154.3s (快 2.4×)", ha="center", va="top", fontsize=6.5, fontweight="bold", color="#0f5c5e")

    ax2.set_xlabel("全量 30 条推理总耗时 (s)")
    ax2.set_ylabel("主结论纳入 F1 (%)")
    ax2.set_xlim(105, 425)
    ax2.set_ylim(32, 110)
    ax2.text(-0.18, 1.18, "b", transform=ax2.transAxes, fontsize=11, fontweight="bold", va="top")

    fig.subplots_adjust(left=0.08, right=0.98, top=0.80, bottom=0.17, wspace=0.34)
    out_stem = OUT_DIR / "fig1_model_comparison"
    require_matplotlib_panel_alignment(
        fig,
        json_out=str(out_stem) + ".alignment.json",
        tolerance_pt=1.5,
        gutter_tolerance_pt=1.5,
        strict=True,
    )
    fig.savefig(f"{out_stem}.pdf", bbox_inches="tight")
    fig.savefig(f"{out_stem}.png", dpi=600, bbox_inches="tight")
    plt.close(fig)
    return Path(f"{out_stem}.pdf")


def make_fig2_impact_profile() -> Path:
    """Two-panel Nature figure: (a) Impact breakdown by paper; (b) Evidence funnel & coverage."""
    saved = json.loads(
        (ROOT / "deliverables/课程提交框架/02_系统输出与证据/关系核验/人工验收/当前核验记录.json").read_text("utf-8")
    )["reviews"]

    papers = ["LGESQL\n(ACL 2021)", "StateNet\n(EMNLP 2018)", "Schema-Guided\n(AAAI 2020)", "ShadowGNN\n(NAACL 2021)"]
    keys = ["LGESQL", "StateNet", "Schema-Guided", "ShadowGNN"]
    cats = ["采用 / 扩展", "明确正评", "性能比较", "背景 / 介绍", "待核实 / 未知"]
    cat_colors = [C_TEAL, C_AMBER, C_BLUE, C_GREY, C_LIGHT]

    counts = np.zeros((4, 5), dtype=int)
    for r in saved:
        if r["code"] == "S01":
            continue
        ti = keys.index(r["target"])
        lbls = set(r.get("final_labels") or [])
        if "method_use" in lbls or "method_extension" in lbls:
            counts[ti, 0] += 1
        elif "positive_appraisal" in lbls:
            counts[ti, 1] += 1
        elif "baseline_comparison" in lbls:
            counts[ti, 2] += 1
        elif "background" in lbls:
            counts[ti, 3] += 1
        else:
            counts[ti, 4] += 1

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(7.4, 3.05), dpi=300,
        gridspec_kw={"width_ratios": [1.0, 1.0], "wspace": 0.48}
    )

    # Panel a: Horizontal stacked bars
    y = np.arange(len(papers))[::-1]
    left = np.zeros(4)
    for ci in range(5):
        vals = counts[:, ci]
        ax1.barh(y, vals, left=left, height=0.56, color=cat_colors[ci], label=cats[ci], edgecolor="white", linewidth=0.5)
        for pi, v in enumerate(vals):
            if v >= 1:
                txt_col = "white" if ci in (0, 2) else "#1e293b"
                ax1.text(left[pi] + v / 2, y[pi], str(v), ha="center", va="center", fontsize=7.2, fontweight="bold", color=txt_col)
        left += vals

    hv_notes = ["E02, X01, E03, N01", "N04", "综述与对比为主", "N09"]
    for pi in range(4):
        ax1.text(left[pi] + 0.25, y[pi], hv_notes[pi], ha="left", va="center", fontsize=6.7, color="#334155")

    ax1.set_yticks(y)
    ax1.set_yticklabels(papers)
    ax1.set_xlabel("核查文献关系数（30 条主队列 + 追查 X01）")
    ax1.set_xlim(0, 17.5)
    ax1.legend(loc="upper center", bbox_to_anchor=(0.48, 1.24), ncol=3, columnspacing=0.9, handlelength=1.0)
    ax1.text(-0.22, 1.18, "a", transform=ax1.transAxes, fontsize=11, fontweight="bold", va="top")

    # Panel b: Pipeline evidence convergence & verification counts
    stages = ["人工确认主结论\n(含追查 X01)", "Qwen 自动纳入\n(含追查 X01)", "规则定位短引\n(LLM=0)", "LLM 自主定位\n(全篇多页)", "补查可读 PDF\n(主分母 30)", "冻结深读队列"]
    vals_b = [6, 5, 20, 26, 29, 30]
    cols_b = [C_TEAL, "#14b8a6", C_GREY, C_BLUE, "#64748b", "#334155"]
    yb = np.arange(len(stages))
    bars = ax2.barh(yb, vals_b, height=0.58, color=cols_b, edgecolor="white", linewidth=0.4)
    for b, v in zip(bars, vals_b):
        ax2.text(v + 0.7, b.get_y() + b.get_height() / 2, f"{v}", va="center", ha="left", fontsize=7.5, fontweight="bold", color="#1e293b")
    ax2.set_yticks(yb)
    ax2.set_yticklabels(stages, fontsize=7.2)
    ax2.set_xlabel("关系数量（源自 177 发现池 / 80 候选）")
    ax2.set_xlim(0, 35)
    ax2.text(-0.34, 1.18, "b", transform=ax2.transAxes, fontsize=11, fontweight="bold", va="top")

    fig.subplots_adjust(left=0.17, right=0.98, top=0.79, bottom=0.18, wspace=0.52)
    out_stem = OUT_DIR / "fig2_impact_profile"
    require_matplotlib_panel_alignment(
        fig,
        json_out=str(out_stem) + ".alignment.json",
        tolerance_pt=1.5,
        gutter_tolerance_pt=1.5,
        strict=True,
    )
    fig.savefig(f"{out_stem}.pdf", bbox_inches="tight")
    fig.savefig(f"{out_stem}.png", dpi=600, bbox_inches="tight")
    plt.close(fig)
    return Path(f"{out_stem}.pdf")


if __name__ == "__main__":
    p1 = make_fig1_comparison()
    p2 = make_fig2_impact_profile()
    print("Generated:", p1, p2)
