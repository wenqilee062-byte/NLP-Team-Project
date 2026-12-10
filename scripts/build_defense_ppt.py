"""Generate an 8-slide 5-minute academic defense deck via ppt-master's native SVG->PPTX pipeline."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PPT_DIR = ROOT / "deliverables/课程提交框架/04_课堂汇报"
WS = PPT_DIR / "ppt_workspace"
SVG_DIR = WS / "svg_output"
IMG_DIR = WS / "images"
NOTES_DIR = WS / "notes"
PPT_MASTER_SCRIPT = Path(
    r"C:\Users\Luobo2718\.gemini\config\skills\ppt-master\skills\ppt-master\scripts\svg_to_pptx.py"
)

FONT = "Microsoft YaHei, Arial, sans-serif"


def _svg_wrap(body: str, *, bg: str = "#F7F9FA", page_no: str = "", header: str = "") -> str:
    chrome = ""
    if header:
        chrome += f"""
  <rect x="0" y="0" width="1280" height="6" fill="#0F5C5E"/>
  <text x="64" y="48" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E" letter-spacing="1">{header}</text>
  <text x="1216" y="48" text-anchor="end" font-family="{FONT}" font-size="13" fill="#64748B">{page_no} / 08</text>
  <line x1="64" y1="62" x2="1216" y2="62" stroke="#DCE5E8" stroke-width="1"/>
"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
     viewBox="0 0 1280 720" width="1280" height="720" lang="zh-CN">
  <rect x="0" y="0" width="1280" height="720" fill="{bg}"/>
{chrome}
{body}
</svg>
"""


def build_slides() -> None:
    if WS.exists():
        shutil.rmtree(WS)
    for d in (SVG_DIR, IMG_DIR, NOTES_DIR):
        d.mkdir(parents=True, exist_ok=True)

    # Copy verified high-res figures and verbatim PDF crops
    fig_dir = ROOT / "deliverables/课程提交框架/01_课程设计报告/figures"
    crop_dir = ROOT / "deliverables/课程提交框架/02_系统输出与证据/关系核验/images"
    assets = {
        "fig1_model_comparison.png": fig_dir / "fig1_model_comparison.png",
        "fig2_impact_profile.png": fig_dir / "fig2_impact_profile.png",
        "E02-passage.png": crop_dir / "E02-passage.png",
        "E03-passage.png": crop_dir / "E03-passage.png",
        "E03-appraisal.png": crop_dir / "E03-appraisal.png",
        "X01-passage.png": crop_dir / "X01-passage.png",
    }
    for name, src in assets.items():
        shutil.copy2(src, IMG_DIR / name)

    slides: list[tuple[str, str, str]] = []

    # --- SLIDE 01: COVER ---
    s1 = _svg_wrap(f"""
  <rect x="0" y="0" width="410" height="720" fill="#0F5C5E"/>
  <rect x="410" y="0" width="8" height="720" fill="#D97706"/>
  <circle cx="80" cy="620" r="140" fill="#146E70" opacity="0.45"/>
  <circle cx="330" cy="110" r="90" fill="#146E70" opacity="0.35"/>

  <text x="52" y="110" font-family="{FONT}" font-size="15" font-weight="700" fill="#A7F3D0" letter-spacing="2">NLP 课程大作业 · 课堂答辩</text>
  <text x="52" y="210" font-family="{FONT}" font-size="36" font-weight="700" fill="#FFFFFF">著名学者引用</text>
  <text x="52" y="262" font-family="{FONT}" font-size="36" font-weight="700" fill="#FFFFFF">调研智能体设计</text>
  <line x1="52" y1="296" x2="180" y2="296" stroke="#FBBF24" stroke-width="3"/>
  <text x="52" y="340" font-family="{FONT}" font-size="16" fill="#E2F4F4">目标学者：陈露（上海交通大学）</text>
  <text x="52" y="370" font-family="{FONT}" font-size="15" fill="#B6DADB">Text-to-SQL &amp; 对话状态跟踪四篇代表作</text>
  <text x="52" y="645" font-family="{FONT}" font-size="14" fill="#B6DADB">项目组成员 A · B · C</text>
  <text x="52" y="672" font-family="{FONT}" font-size="13" fill="#8CC4C6">2026 年秋季学期 · 5 分钟汇报 + 1 分钟 QA</text>

  <text x="480" y="138" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">面向证据溯源的大模型学术影响力调研系统</text>
  <text x="480" y="176" font-family="{FONT}" font-size="16" fill="#586D71">从“宏观引用量”走向“可回查原文、可验证决策的细粒度学术影响评估”</text>

  <rect x="480" y="220" width="230" height="125" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <text x="504" y="256" font-family="{FONT}" font-size="13" fill="#586D71">多源发现 / 候选 / 深读</text>
  <text x="504" y="302" font-family="{FONT}" font-size="30" font-weight="700" fill="#0F5C5E">177 / 80 / 30</text>
  <text x="504" y="330" font-family="{FONT}" font-size="12.5" fill="#0D9488">+ 自主二跳追查 1 条 (X01)</text>

  <rect x="730" y="220" width="230" height="125" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <text x="754" y="256" font-family="{FONT}" font-size="13" fill="#586D71">Qwen3.8 主结论纳入 F1</text>
  <text x="754" y="302" font-family="{FONT}" font-size="30" font-weight="700" fill="#0D9488">88.9%</text>
  <text x="754" y="330" font-family="{FONT}" font-size="12.5" fill="#475569">精确率 100% · 高价值误报 0 例</text>

  <rect x="980" y="220" width="236" height="125" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <text x="1004" y="256" font-family="{FONT}" font-size="13" fill="#586D71">多标签分类 Micro-F1</text>
  <text x="1004" y="302" font-family="{FONT}" font-size="30" font-weight="700" fill="#D97706">23% → 81%</text>
  <text x="1004" y="330" font-family="{FONT}" font-size="12.5" fill="#475569">规则基线 vs 致远一号 LLM</text>

  <rect x="480" y="382" width="736" height="248" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <text x="508" y="422" font-family="{FONT}" font-size="17" font-weight="700" fill="#0F5C5E">本次汇报主线</text>
  <text x="508" y="462" font-family="{FONT}" font-size="15" fill="#1E293B">01  系统架构：确定性多源数据管道 + 致远一号 LLM 自主决策闭环</text>
  <text x="508" y="498" font-family="{FONT}" font-size="15" fill="#1E293B">02  高价值发现：实验采用与扩展 (E02)、自主二跳组件复用 (X01)、正评 (N04/N09)</text>
  <text x="508" y="534" font-family="{FONT}" font-size="15" fill="#1E293B">03  动态决策案例：E03 跨页扩读 + 否定词纠错 + ACM/IEEE Fellow 荣誉时序核验</text>
  <text x="508" y="570" font-family="{FONT}" font-size="15" fill="#1E293B">04  量化对照与离线看板：DeepSeek vs Qwen3.8 横向评测 + 断网稳定演示</text>
""", bg="#F7F9FA")
    slides.append(("01_cover", s1,
                   "各位老师、同学大家好。今天我们汇报的主题是《面向证据溯源的学术影响力调研智能体设计》。"
                   "我们以陈露老师在 Text-to-SQL 与对话状态跟踪方向的四篇代表作为调研对象，构建了一套融合多源检索、交大致远一号大模型自主决策、四组横向评测与离线可视化看板的完整系统。"))

    # --- SLIDE 02: ARCHITECTURE ---
    s2 = _svg_wrap(f"""
  <text x="64" y="112" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">三阶段协同架构：固定数据工程 + LLM 自主决策闭环</text>
  <text x="64" y="144" font-family="{FONT}" font-size="15" fill="#586D71">常规抓取、去重与缓存由确定性代码执行；面对多页歧义、否定修饰、二手线索与学者声誉核验时，由大模型自主调度工具</text>

  <rect x="64" y="178" width="356" height="340" rx="12" fill="#FFFFFF" stroke="#0F5C5E" stroke-width="2"/>
  <rect x="64" y="178" width="356" height="46" rx="12" fill="#0F5C5E"/>
  <text x="88" y="208" font-family="{FONT}" font-size="17" font-weight="700" fill="#FFFFFF">阶段 A · 发现与队列冻结</text>
  <text x="88" y="258" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">多源检索与 ORCID 消歧</text>
  <text x="88" y="284" font-family="{FONT}" font-size="13.5" fill="#475569">• OpenAlex + Semantic Scholar + Crossref</text>
  <text x="88" y="308" font-family="{FONT}" font-size="13.5" fill="#475569">• 排除 1988 年同名论文 StateNet 误召回</text>
  <text x="88" y="346" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">作品族去重与有界分层采样</text>
  <text x="88" y="372" font-family="{FONT}" font-size="13.5" fill="#475569">• 177 条发现池 → 80 条候选 → 30 条深读</text>
  <text x="88" y="396" font-family="{FONT}" font-size="13.5" fill="#475569">• 固定主分母 (10/10/5/5) + 统一联合主键</text>
  <rect x="88" y="438" width="308" height="58" rx="8" fill="#E6F2F2"/>
  <text x="104" y="462" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">标准化交接包 (20261206-enriched)</text>
  <text x="104" y="484" font-family="{FONT}" font-size="12.5" fill="#334155">Pydantic Schema 强校验 · 6 组检索对照实验</text>

  <polygon points="432,348 456,336 456,360" fill="#0F5C5E" transform="rotate(180 444 348)"/>

  <rect x="462" y="178" width="368" height="340" rx="12" fill="#FFFFFF" stroke="#0D9488" stroke-width="2.2"/>
  <rect x="462" y="178" width="368" height="46" rx="12" fill="#0D9488"/>
  <text x="486" y="208" font-family="{FONT}" font-size="17" font-weight="700" fill="#FFFFFF">阶段 B · 致远一号 LLM 智能体</text>
  <text x="486" y="258" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">全篇多页定位与参考文献回溯</text>
  <text x="486" y="284" font-family="{FONT}" font-size="13.5" fill="#475569">• 跨页收集全部命中段落与文内编号 [48]/[69]</text>
  <text x="486" y="308" font-family="{FONT}" font-size="13.5" fill="#475569">• 内置 ≤10 RPM 限速与磁盘缓存（零联网重放）</text>
  <text x="486" y="346" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">四类自主工具决策闭环</text>
  <text x="486" y="372" font-family="{FONT}" font-size="13.5" fill="#475569">• 否定范围识别 &amp; 综述动作主体归因推理</text>
  <text x="486" y="396" font-family="{FONT}" font-size="13.5" fill="#475569">• 自主二跳追查二手线索 + 官方荣誉时序核验</text>
  <rect x="486" y="438" width="320" height="58" rx="8" fill="#E6F7F5"/>
  <text x="502" y="462" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F766E">端到端产出 (131 步真实过程日志)</text>
  <text x="502" y="484" font-family="{FONT}" font-size="12.5" fill="#334155">evidence.json · process_log · 自动中文调研摘要</text>

  <polygon points="842,348 866,336 866,360" fill="#0D9488" transform="rotate(180 854 348)"/>

  <rect x="872" y="178" width="344" height="340" rx="12" fill="#FFFFFF" stroke="#D97706" stroke-width="2"/>
  <rect x="872" y="178" width="344" height="46" rx="12" fill="#D97706"/>
  <text x="896" y="208" font-family="{FONT}" font-size="17" font-weight="700" fill="#FFFFFF">阶段 C · 评测与离线看板</text>
  <text x="896" y="258" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">零泄漏人工金标准 (30/30)</text>
  <text x="896" y="284" font-family="{FONT}" font-size="13.5" fill="#475569">• 69 张 PDF 原文裁切截图 + SHA-256 绑定</text>
  <text x="896" y="308" font-family="{FONT}" font-size="13.5" fill="#475569">• 人工核验仅作独立评测集，绝不喂给 Agent</text>
  <text x="896" y="346" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#13262A">四组横向评测 &amp; 交互可视化</text>
  <text x="896" y="372" font-family="{FONT}" font-size="13.5" fill="#475569">• Rules vs DeepSeek v1/v2 vs Qwen3.8-27B</text>
  <text x="896" y="396" font-family="{FONT}" font-size="13.5" fill="#475569">• 离线单页看板支持自由切换模型对比</text>
  <rect x="896" y="438" width="296" height="58" rx="8" fill="#FEF3C7"/>
  <text x="912" y="462" font-family="{FONT}" font-size="13" font-weight="700" fill="#B45309">加分项双覆盖</text>
  <text x="912" y="484" font-family="{FONT}" font-size="12.5" fill="#334155">交互关系图谱与高亮溯源 + 自动对照消融</text>

  <rect x="64" y="544" width="1152" height="114" rx="10" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <text x="90" y="578" font-family="{FONT}" font-size="15" font-weight="700" fill="#0F5C5E">核心工程底线保障</text>
  <text x="90" y="608" font-family="{FONT}" font-size="13.5" fill="#334155">1. 数据零泄漏：LLM 推理只看上游交接包与 PDF 原文，与人工核验物理隔离　　2. 诚实拒判：缺全文 (N02)、仅书目 (N10)、版本冲突 (N08) 与图文冲突 (E13) 全部显式保留未知</text>
  <text x="90" y="636" font-family="{FONT}" font-size="13.5" fill="#334155">3. 凭据零泄露：致远一号 API Key 仅存本地 .env，全仓脱敏扫描 0 泄露　　　　　4. 离线可复现：PDF 与 LLM 响应均本地落盘缓存，课堂零网络即可 100% 重放演示</text>
""", page_no="02", header="SYSTEM ARCHITECTURE · 三阶段智能体架构")
    slides.append(("02_architecture", s2,
                   "系统分为三个协同阶段：阶段 A 由成员 A 构建多源检索、ORCID 消歧与作品族去重管道，冻结 177 条发现池、80 条候选和 30 条深读队列。"
                   "阶段 B 在保留确定性规则基线的基础上，接入交大致远一号大模型，实现了全篇多页引文定位、主体归因推理、官方荣誉核验和二手线索自主二跳追查。"
                   "阶段 C 构建了 30 条人工金标准评测集与完全离线的可视化看板，并严格保证评测期零数据泄漏。"))

    # --- SLIDE 03: IMPACT PROFILE (NATURE FIG 2) ---
    s3 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">四篇代表作学术影响力全景与证据收敛漏斗</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">固定 30 条主分母 + 1 条自主追查扩展 (X01)，共确认 6 项高价值正向主结论、7 项性能对比与 5 篇知名学者团队文献</text>

  <rect x="64" y="164" width="1152" height="378" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <image x="94" y="176" width="1092" height="354" href="../images/fig2_impact_profile.png" preserveAspectRatio="xMidYMid meet"/>

  <rect x="64" y="558" width="276" height="122" rx="10" fill="#E6F7F5" stroke="#0D9488" stroke-width="1.2"/>
  <text x="82" y="588" font-family="{FONT}" font-size="15" font-weight="700" fill="#0F5C5E">LGESQL (ACL 2021)</text>
  <text x="82" y="614" font-family="{FONT}" font-size="13" fill="#1E293B">基线采用与扩展 [E02]</text>
  <text x="82" y="636" font-family="{FONT}" font-size="13" fill="#1E293B">8 层编码器组件复用 [X01]</text>
  <text x="82" y="658" font-family="{FONT}" font-size="13" fill="#1E293B">知名团队正评 [E03] · 肯定 [N01]</text>

  <rect x="356" y="558" width="276" height="122" rx="10" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.2"/>
  <text x="374" y="588" font-family="{FONT}" font-size="15" font-weight="700" fill="#13262A">StateNet (EMNLP 2018)</text>
  <text x="374" y="614" font-family="{FONT}" font-size="13" fill="#1E293B">L2 距离计算步骤沿用 [N04]</text>
  <text x="374" y="636" font-family="{FONT}" font-size="13" fill="#475569">3 项基准实验对比 [E11/E12/N03]</text>
  <text x="374" y="658" font-family="{FONT}" font-size="13" fill="#64748B">排除 1988 年同名误召回</text>

  <rect x="648" y="558" width="276" height="122" rx="10" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.2"/>
  <text x="666" y="588" font-family="{FONT}" font-size="15" font-weight="700" fill="#13262A">Schema-Guided (AAAI 2020)</text>
  <text x="666" y="614" font-family="{FONT}" font-size="13" fill="#1E293B">目标模型 SST 对比 [E18]</text>
  <text x="666" y="636" font-family="{FONT}" font-size="13" fill="#475569">ACM Fellow 综述介绍 [E17]</text>
  <text x="666" y="658" font-family="{FONT}" font-size="13" fill="#64748B">纠偏同名数据集 SGD [E16]</text>

  <rect x="940" y="558" width="276" height="122" rx="10" fill="#FEF3C7" stroke="#D97706" stroke-width="1.2"/>
  <text x="958" y="588" font-family="{FONT}" font-size="15" font-weight="700" fill="#B45309">ShadowGNN (NAACL 2021)</text>
  <text x="958" y="614" font-family="{FONT}" font-size="13" fill="#1E293B">综述明确正评“有前景” [N09]</text>
  <text x="958" y="636" font-family="{FONT}" font-size="13" fill="#475569">图谱分类 [E19] · 对比表 [E20]</text>
  <text x="958" y="658" font-family="{FONT}" font-size="13" fill="#64748B">诚实留档版本冲突 [N08]</text>
""", page_no="03", header="IMPACT OVERVIEW · 四篇代表作影响力全景")
    slides.append(("03_impact_profile", s3,
                   "这张图展示了四篇代表作的整体调查结果。左图按引用语义分层统计：LGESQL 获得了最集中的实质性影响，包含直接采用扩展 E02、编码器组件复用 X01 与知名学者团队正评 E03；StateNet 在核心 L2 距离步骤上被沿用，ShadowGNN 获得了综述明确正面评价。"
                   "右图展示证据收敛过程：LLM 智能体通过全篇多页定位将有效正文覆盖从规则基线的 20 篇提升至 26 篇，并自动纳入 5 项零误报高价值主结论。"))

    # --- SLIDE 04: POSITIVE ADOPTION E02 & AUTONOMOUS FOLLOWUP X01 ---
    s4 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">高价值正向发现：直接实验扩展 (E02) 与二手线索自主追查 (X01)</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">每条正向影响力结论均绑定具体 PDF 版本、物理页序、逐字原句截图与自主决策日志</text>

  <!-- Left: E02 -->
  <rect x="64" y="168" width="564" height="510" rx="12" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.8"/>
  <rect x="64" y="168" width="564" height="44" rx="12" fill="#E6F7F5"/>
  <text x="86" y="196" font-family="{FONT}" font-size="16" font-weight="700" fill="#0F5C5E">案例一 · E02：Ar-Spider 跨语言基线采用与扩展（SAC 2024）</text>
  <text x="86" y="238" font-family="{FONT}" font-size="14" font-weight="700" fill="#13262A">中佛罗里达大学（UCF）团队 · arXiv:2402.15012</text>
  <text x="86" y="264" font-family="{FONT}" font-size="13.5" fill="#334155">• 第 1 页：选用 LGESQL 作核心基线，肯定其单语言表现</text>
  <text x="86" y="288" font-family="{FONT}" font-size="13.5" fill="#334155">• 第 5 页：结合 mBERT / XLM-R 编码器与 CSR 方法进行跨语言扩展</text>
  <text x="86" y="312" font-family="{FONT}" font-size="13.5" fill="#334155">• 第 6 页表 6：LGESQL+XLM-R+CSR 达 66.63%，优于 65.57% 基线</text>
  <rect x="86" y="334" width="520" height="232" rx="8" fill="#F8FAFB" stroke="#DCE5E8"/>
  <image x="94" y="342" width="504" height="216" href="../images/E02-passage.png" preserveAspectRatio="xMidYMid meet"/>
  <rect x="86" y="582" width="520" height="76" rx="8" fill="#E6F7F5"/>
  <text x="102" y="608" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">规范报告表述（方法采用 + 方法扩展 + 正向评价）</text>
  <text x="102" y="632" font-family="{FONT}" font-size="13" fill="#1E293B">后续研究在阿拉伯语 Text-to-SQL 任务中采用 LGESQL 作基线，</text>
  <text x="102" y="650" font-family="{FONT}" font-size="13" fill="#1E293B">肯定其单语言表现，并结合跨语言编码器与 CSR 方法对其扩展 [E02]。</text>

  <!-- Right: E01 -> X01 -->
  <rect x="652" y="168" width="564" height="510" rx="12" fill="#FFFFFF" stroke="#0072B2" stroke-width="1.8"/>
  <rect x="652" y="168" width="564" height="44" rx="12" fill="#EFF6FF"/>
  <text x="674" y="196" font-family="{FONT}" font-size="16" font-weight="700" fill="#075985">案例二 · E01 → X01：二手线索自主二跳追查 G3R（ACL 2023）</text>
  <text x="674" y="238" font-family="{FONT}" font-size="14" font-weight="700" fill="#13262A">自主决策链（process_log S006 → S010）</text>
  <text x="674" y="264" font-family="{FONT}" font-size="13.5" fill="#334155">1. 读 E01 第 10 页识别二手转述：“G3R [73] uses LGESQL encoder”</text>
  <text x="674" y="288" font-family="{FONT}" font-size="13.5" fill="#334155">2. 拒绝直接将二手转述算作采用，自主触发 follow_secondary_reference</text>
  <text x="674" y="312" font-family="{FONT}" font-size="13.5" fill="#334155">3. 解析文献 [73] 定位 G3R 正式 PDF，第 4/7 页实证 8 层编码器复用</text>
  <rect x="674" y="334" width="520" height="232" rx="8" fill="#F8FAFB" stroke="#DCE5E8"/>
  <image x="682" y="342" width="504" height="216" href="../images/X01-passage.png" preserveAspectRatio="xMidYMid meet"/>
  <rect x="674" y="582" width="520" height="76" rx="8" fill="#EFF6FF"/>
  <text x="690" y="608" font-family="{FONT}" font-size="13" font-weight="700" fill="#075985">规范报告表述（队列外单列扩展边 X01）</text>
  <text x="690" y="632" font-family="{FONT}" font-size="13" fill="#1E293B">后续工作 G3R 直接复用 8 层 LGESQL 编码器生成问题与模式联合表示，</text>
  <text x="690" y="650" font-family="{FONT}" font-size="13" fill="#1E293B">并在此基础上构建图引导生成—重排序框架 [X01]。</text>
""", page_no="04", header="HIGH-VALUE EVIDENCE · 正向采用与自主二跳追查")
    slides.append(("04_positive_cases", s4,
                   "来看两个最具代表性的正向案例。左侧 E02 是阿拉伯语 Text-to-SQL 论文 Ar-Spider，原文第 1 页和第 5–6 页证实团队不仅将 LGESQL 选作基线，还接入跨语言编码器与 CSR 方法完成了扩展。"
                   "右侧展示了一次由中间证据触发的自主追查：当智能体在 E01 综述第 10 页读到‘G3R 使用了 LGESQL 编码器’这一二手转述时，它拒绝直接认定采用，而是自主触发参考文献追查工具，解析文献 [73] 定位到 ACL 2023 的 G3R 正式 PDF，核实其使用了 8 层 LGESQL 编码器，作为队列外扩展边 X01 单列记录。"))

    # --- SLIDE 05: DYNAMIC DECISION & NEGATION CORRECTION E03 ---
    s5 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">动态决策与反例纠错：E03 跨页扩读 + 否定词识别 + 学者荣誉核验</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">同一篇论文（arXiv:2303.13547）同时包含“第 3 页明确未采用”与“第 5 页知名团队正面评价”，完美考验智能体语义精准度</text>

  <!-- Top flow bar -->
  <rect x="64" y="166" width="265" height="74" rx="10" fill="#FEE2E2" stroke="#DC2626" stroke-width="1.2"/>
  <text x="82" y="194" font-family="{FONT}" font-size="14" font-weight="700" fill="#991B1B">规则基线误判 (LLM=0)</text>
  <text x="82" y="218" font-family="{FONT}" font-size="12.5" fill="#7F1D1D">漏看 did not → 误判 method_use</text>

  <text x="342" y="208" font-family="{FONT}" font-size="22" font-weight="700" fill="#0F5C5E">→</text>

  <rect x="372" y="166" width="295" height="74" rx="10" fill="#E6F2F2" stroke="#0F5C5E" stroke-width="1.2"/>
  <text x="390" y="194" font-family="{FONT}" font-size="14" font-weight="700" fill="#0F5C5E">S018 全篇多页扩读</text>
  <text x="390" y="218" font-family="{FONT}" font-size="12.5" fill="#1E293B">同步聚合 PDF 第 3 页与第 5 页</text>

  <text x="680" y="208" font-family="{FONT}" font-size="22" font-weight="700" fill="#0F5C5E">→</text>

  <rect x="710" y="166" width="250" height="74" rx="10" fill="#FEF3C7" stroke="#D97706" stroke-width="1.2"/>
  <text x="728" y="194" font-family="{FONT}" font-size="14" font-weight="700" fill="#B45309">S019 官方荣誉核验</text>
  <text x="728" y="218" font-family="{FONT}" font-size="12.5" fill="#78350F">Philip S. Yu (2016 Fellow &lt; 2023)</text>

  <text x="972" y="208" font-family="{FONT}" font-size="22" font-weight="700" fill="#0F5C5E">→</text>

  <rect x="1002" y="166" width="214" height="74" rx="10" fill="#E6F7F5" stroke="#0D9488" stroke-width="1.5"/>
  <text x="1020" y="194" font-family="{FONT}" font-size="14" font-weight="700" fill="#0F766E">Qwen 精准输出</text>
  <text x="1020" y="218" font-family="{FONT}" font-size="12.5" fill="#115E59">正向评价 + 明确未采用</text>

  <!-- Two evidence screenshots side by side -->
  <rect x="64" y="260" width="564" height="302" rx="12" fill="#FFFFFF" stroke="#DC2626" stroke-width="1.4"/>
  <text x="86" y="292" font-family="{FONT}" font-size="15" font-weight="700" fill="#B91C1C">PDF 第 3 页 · 明确排除基线采用（否定范围纠偏）</text>
  <text x="86" y="316" font-family="{FONT}" font-size="13" fill="#475569">“...we did not employ baselines such as RatSQL and LGESQL...”</text>
  <image x="86" y="330" width="520" height="216" href="../images/E03-passage.png" preserveAspectRatio="xMidYMid meet"/>

  <rect x="652" y="260" width="564" height="302" rx="12" fill="#FFFFFF" stroke="#D97706" stroke-width="1.4"/>
  <text x="674" y="292" font-family="{FONT}" font-size="15" font-weight="700" fill="#B45309">PDF 第 5 页 · 知名学者共同署名团队集体正面评价</text>
  <text x="674" y="316" font-family="{FONT}" font-size="13" fill="#475569">“...many classic works such as RatSQL and LGESQL have achieved excellent results.”</text>
  <image x="674" y="330" width="520" height="216" href="../images/E03-appraisal.png" preserveAspectRatio="xMidYMid meet"/>

  <!-- Bottom conclusion banner -->
  <rect x="64" y="582" width="1152" height="96" rx="10" fill="#0F5C5E"/>
  <text x="92" y="616" font-family="{FONT}" font-size="14.5" font-weight="700" fill="#FDE68A">克制且准确的最终报告结论句（附官方时序校验：2016 SIGKDD 官方记录早于 2023 发表）</text>
  <text x="92" y="648" font-family="{FONT}" font-size="16" font-weight="700" fill="#FFFFFF">“ACM/IEEE Fellow 所在团队在 Spider 评测中对含 LGESQL 的经典工作给出明确正面评价，但本次实验未采用该方法作为基线 [E03]。”</text>
""", page_no="05", header="DYNAMIC DECISION &amp; ERROR CORRECTION · 动态决策与反例纠错")
    slides.append(("05_dynamic_decision_e03", s5,
                   "E03 是整个系统最精彩的动态决策案例。早期确定性规则因为匹配到 employ baselines 而漏看了否定词 did not，误判为方法采用。"
                   "接入大模型并启用全篇多页扩读后，智能体同步读取第 3 页否定句和第 5 页‘取得优异结果’的集体正评，同时核验到共同作者 Philip S. Yu 在 2016 年已获 ACM/IEEE Fellow 荣誉、早于 2023 年论文发表，最终精准输出了既肯定团队正面评价、又如实说明本次实验未采用的克制表述。"))

    # --- SLIDE 06: 4-ARM EVALUATION & MODEL SELECTION (NATURE FIG 1) ---
    s6 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">四组模型横向对照与提示词消融（30/30 全人工金标准）</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">严格零数据泄漏评测：Qwen3.8-27B v2 主结论 F1 达 88.9%（快 2.4×），DeepSeek v2 Micro-F1 达 81.4%</text>

  <rect x="64" y="162" width="1152" height="332" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <image x="94" y="170" width="1092" height="316" href="../images/fig1_model_comparison.png" preserveAspectRatio="xMidYMid meet"/>

  <!-- Compact academic table -->
  <rect x="64" y="508" width="1152" height="176" rx="10" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.5"/>
  <rect x="64" y="508" width="1152" height="34" rx="10" fill="#0F5C5E"/>
  <text x="86" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">模型 / 方案</text>
  <text x="330" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">正文定位</text>
  <text x="455" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">完全匹配</text>
  <text x="580" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">Micro-F1</text>
  <text x="705" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">主结论 F1</text>
  <text x="845" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">高价值误报</text>
  <text x="975" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">Token 消耗</text>
  <text x="1105" y="530" font-family="{FONT}" font-size="13" font-weight="700" fill="#FFFFFF">总耗时</text>

  <text x="86" y="566" font-family="{FONT}" font-size="13" fill="#475569">确定性规则基线 (LLM=0)</text>
  <text x="330" y="566" font-family="{FONT}" font-size="13" fill="#475569">20/30 (66.7%)</text>
  <text x="455" y="566" font-family="{FONT}" font-size="13" fill="#475569">5/30 (16.7%)</text>
  <text x="580" y="566" font-family="{FONT}" font-size="13" fill="#475569">23.1%</text>
  <text x="705" y="566" font-family="{FONT}" font-size="13" fill="#475569">0.0%</text>
  <text x="845" y="566" font-family="{FONT}" font-size="13" fill="#B91C1C">4 例</text>
  <text x="975" y="566" font-family="{FONT}" font-size="13" fill="#475569">0</text>
  <text x="1105" y="566" font-family="{FONT}" font-size="13" fill="#475569">0.0s</text>
  <line x1="80" y1="578" x2="1200" y2="578" stroke="#E2E8F0"/>

  <text x="86" y="601" font-family="{FONT}" font-size="13" fill="#475569">DeepSeek V4 Flash v1 (初版)</text>
  <text x="330" y="601" font-family="{FONT}" font-size="13" fill="#475569">26/30 (86.7%)</text>
  <text x="455" y="601" font-family="{FONT}" font-size="13" fill="#475569">18/30 (60.0%)</text>
  <text x="580" y="601" font-family="{FONT}" font-size="13" fill="#475569">71.0%</text>
  <text x="705" y="601" font-family="{FONT}" font-size="13" fill="#B45309">53.3%</text>
  <text x="845" y="601" font-family="{FONT}" font-size="13" fill="#B91C1C">6 例 (综述主语)</text>
  <text x="975" y="601" font-family="{FONT}" font-size="13" fill="#475569">61,706</text>
  <text x="1105" y="601" font-family="{FONT}" font-size="13" fill="#475569">262.9s</text>
  <line x1="80" y1="613" x2="1200" y2="613" stroke="#E2E8F0"/>

  <text x="86" y="636" font-family="{FONT}" font-size="13" font-weight="700" fill="#075985">DeepSeek V4 Flash v2 (主体约束)</text>
  <text x="330" y="636" font-family="{FONT}" font-size="13" fill="#1E293B">26/30 (86.7%)</text>
  <text x="455" y="636" font-family="{FONT}" font-size="13" font-weight="700" fill="#075985">22/30 (73.3%)</text>
  <text x="580" y="636" font-family="{FONT}" font-size="13" font-weight="700" fill="#075985">81.4%</text>
  <text x="705" y="636" font-family="{FONT}" font-size="13" fill="#1E293B">75.0%</text>
  <text x="845" y="636" font-family="{FONT}" font-size="13" font-weight="700" fill="#0D9488">0 例</text>
  <text x="975" y="636" font-family="{FONT}" font-size="13" fill="#1E293B">69,119</text>
  <text x="1105" y="636" font-family="{FONT}" font-size="13" fill="#1E293B">366.6s</text>
  <line x1="80" y1="648" x2="1200" y2="648" stroke="#E2E8F0"/>

  <rect x="65" y="649" width="1150" height="34" rx="8" fill="#E6F7F5"/>
  <text x="86" y="671" font-family="{FONT}" font-size="13.5" font-weight="700" fill="#0F5C5E">Qwen3.8-27B v2 (推荐主模型)</text>
  <text x="330" y="671" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">26/30 (86.7%)</text>
  <text x="455" y="671" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">18/30 (60.0%)</text>
  <text x="580" y="671" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">73.7%</text>
  <text x="705" y="671" font-family="{FONT}" font-size="13.5" font-weight="700" fill="#0D9488">88.9% (P=100%)</text>
  <text x="845" y="671" font-family="{FONT}" font-size="13" font-weight="700" fill="#0D9488">0 例</text>
  <text x="975" y="671" font-family="{FONT}" font-size="13" font-weight="700" fill="#0F5C5E">72,445</text>
  <text x="1105" y="671" font-family="{FONT}" font-size="13.5" font-weight="700" fill="#0D9488">154.3s (快2.4×)</text>
""", page_no="06", header="EVALUATION &amp; ABLATION · 四组横向对照与消融实验")
    slides.append(("06_evaluation_ablation", s6,
                   "在 30 条全人工金标准上，我们对比了确定性规则、DeepSeek V4 Flash v1/v2 与 Qwen3.8-27B v2 四个方案。"
                   "首先，通过在 v2 中增加通用的‘动作主体归因’约束，高价值误报从 6 例直接清零至 0 例，Micro-F1 冲到 81.4%。"
                   "横向对比两个模型：Qwen3.8-27B v2 主结论 F1 最高达到 88.9%（精确率 100%），且推理速度比 DeepSeek 快 2.4 倍，因此我们选定它为默认主模型，并在交互看板开放自由切换。"))

    # --- SLIDE 07: OFFLINE INTERACTIVE DASHBOARD ---
    s7 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">离线可视化交互看板：零网络依赖、多模型切换与一键溯源</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">纯原生 HTML + SVG + 本地存档打包，无需外部 CDN 或在线接口即可在答辩现场稳定交互演示</text>

  <rect x="64" y="176" width="564" height="226" rx="12" fill="#FFFFFF" stroke="#0F5C5E" stroke-width="1.6"/>
  <rect x="86" y="198" width="42" height="42" rx="10" fill="#E6F2F2"/>
  <text x="107" y="226" text-anchor="middle" font-family="{FONT}" font-size="20" font-weight="700" fill="#0F5C5E">1</text>
  <text x="144" y="218" font-family="{FONT}" font-size="18" font-weight="700" fill="#13262A">代表作影响力总览 &amp; 模型自由切换</text>
  <text x="144" y="242" font-family="{FONT}" font-size="13" fill="#0D9488">Overview + Live Model Switcher</text>
  <text x="86" y="280" font-family="{FONT}" font-size="14" fill="#334155">• 顶部下拉框一键切换 Qwen3.8-27B 与 DeepSeek V4 Flash</text>
  <text x="86" y="310" font-family="{FONT}" font-size="14" fill="#334155">• 展示 177/80/30+X01 覆盖漏斗与四篇代表作引用占比条</text>
  <text x="86" y="340" font-family="{FONT}" font-size="14" fill="#334155">• 同屏呈现由所选大模型自动合成的中文影响力调研摘要</text>
  <text x="86" y="370" font-family="{FONT}" font-size="14" fill="#334155">• 点击任意高价值快览卡片瞬间跳转至原文证据详情</text>

  <rect x="652" y="176" width="564" height="226" rx="12" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.6"/>
  <rect x="674" y="198" width="42" height="42" rx="10" fill="#E6F7F5"/>
  <text x="695" y="226" text-anchor="middle" font-family="{FONT}" font-size="20" font-weight="700" fill="#0D9488">2</text>
  <text x="732" y="218" font-family="{FONT}" font-size="18" font-weight="700" fill="#13262A">高影响力引用者交互关系图谱</text>
  <text x="732" y="242" font-family="{FONT}" font-size="13" fill="#0D9488">Interactive Native SVG Network Graph</text>
  <text x="674" y="280" font-family="{FONT}" font-size="14" fill="#334155">• 三层拓扑：陈露 → 4 篇代表作 → 30+X01 后续引用论文</text>
  <text x="674" y="310" font-family="{FONT}" font-size="14" fill="#334155">• 颜色编码区分采用/正评/比较/背景，星标突出知名学者团队</text>
  <text x="674" y="340" font-family="{FONT}" font-size="14" fill="#334155">• 支持按代表作与高价值层级过滤，虚线标示自主追查边 X01</text>
  <text x="674" y="370" font-family="{FONT}" font-size="14" fill="#334155">• 点击图谱任意节点，右侧抽屉即时联动展示证据与原文截图</text>

  <rect x="64" y="424" width="564" height="226" rx="12" fill="#FFFFFF" stroke="#D97706" stroke-width="1.6"/>
  <rect x="86" y="446" width="42" height="42" rx="10" fill="#FEF3C7"/>
  <text x="107" y="474" text-anchor="middle" font-family="{FONT}" font-size="20" font-weight="700" fill="#B45309">3</text>
  <text x="144" y="466" font-family="{FONT}" font-size="18" font-weight="700" fill="#13262A">引用语境自动高亮与原文一键溯源</text>
  <text x="144" y="490" font-family="{FONT}" font-size="13" fill="#B45309">Context Highlighting &amp; Verbatim PDF Trace</text>
  <text x="86" y="528" font-family="{FONT}" font-size="14" fill="#334155">• 自动以翠绿（采用）、琥珀（正评）、珊瑚红（否定）高亮原句</text>
  <text x="86" y="558" font-family="{FONT}" font-size="14" fill="#334155">• 三方并排对照：B 规则基线 vs 当前 LLM 智能体 vs 人工金标准</text>
  <text x="86" y="588" font-family="{FONT}" font-size="14" fill="#334155">• 69 张 PDF 原文裁切截图灯箱一键放大 + 本地归档 PDF 直达</text>
  <text x="86" y="618" font-family="{FONT}" font-size="14" fill="#334155">• 完整展示每条关系对应的 131 步智能体决策时间轴</text>

  <rect x="652" y="424" width="564" height="226" rx="12" fill="#FFFFFF" stroke="#0072B2" stroke-width="1.6"/>
  <rect x="674" y="446" width="42" height="42" rx="10" fill="#EFF6FF"/>
  <text x="695" y="474" text-anchor="middle" font-family="{FONT}" font-size="20" font-weight="700" fill="#075985">4</text>
  <text x="732" y="466" font-family="{FONT}" font-size="18" font-weight="700" fill="#13262A">四组横向评测与人工核验台协同</text>
  <text x="732" y="490" font-family="{FONT}" font-size="13" fill="#075985">4-Arm Benchmark &amp; Persistent Human Audit</text>
  <text x="674" y="528" font-family="{FONT}" font-size="14" fill="#334155">• 看板第 4 页直接展示四组方案精度、误报、Token 与耗时对照</text>
  <text x="674" y="558" font-family="{FONT}" font-size="14" fill="#334155">• 配套 /audit/ 人工核验工作台支持闭集多选标签与 SQLite 留痕</text>
  <text x="674" y="588" font-family="{FONT}" font-size="14" fill="#334155">• 现场演示入口：可视化看板/index.html（双击即可 100% 离线运行）</text>
  <text x="674" y="618" font-family="{FONT}" font-size="14" fill="#334155">• 命令行支持 --offline --llm-offline 秒级重放全套真实运行</text>
""", page_no="07", header="INTERACTIVE DASHBOARD · 离线可视化交互看板")
    slides.append(("07_dashboard_demo", s7,
                   "为了满足现场演示和交互探索需求，我们打造了零外部 CDN 依赖的离线可视化看板。"
                   "它提供影响力总览、交互式 SVG 高影响力关系图谱、英文原句语义高亮与 PDF 截图一键溯源、以及四组模型对照评测四大视图，并支持在顶部直接切换 Qwen3.8 和 DeepSeek 实时对比效果，断网环境下双击即可稳定运行。"))

    # --- SLIDE 08: QA 4 CORE QUESTIONS & LIMITATIONS ---
    s8 = _svg_wrap(f"""
  <text x="64" y="110" font-family="{FONT}" font-size="28" font-weight="700" fill="#13262A">核心四问回应、局限分析与致谢</text>
  <text x="64" y="140" font-family="{FONT}" font-size="15" fill="#586D71">紧扣课程验收四项核心追问，客观交代边界与下一步协作拓展方向</text>

  <rect x="64" y="172" width="564" height="174" rx="12" fill="#FFFFFF" stroke="#0F5C5E" stroke-width="1.4"/>
  <text x="86" y="204" font-family="{FONT}" font-size="16" font-weight="700" fill="#0F5C5E">Q1 · 判断依据所在 &amp; Q2 · 原文支撑理由</text>
  <text x="86" y="236" font-family="{FONT}" font-size="13.5" fill="#1E293B">• 每条结论绑定唯一 PDF 文件哈希、物理页序与裁切截图坐标</text>
  <text x="86" y="264" font-family="{FONT}" font-size="13.5" fill="#1E293B">• 例：E03 第 3 页否定词 did not employ 排除采用，第 5 页</text>
  <text x="86" y="288" font-family="{FONT}" font-size="13.5" fill="#1E293B">  “achieved excellent results”支撑集体正评，第 6 页书目闭环</text>
  <text x="86" y="316" font-family="{FONT}" font-size="13.5" fill="#1E293B">• 例：E02 第 1/5/6 页证实基线采用、单语言好评与 CSR 扩展</text>

  <rect x="652" y="172" width="564" height="174" rx="12" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.4"/>
  <text x="674" y="204" font-family="{FONT}" font-size="16" font-weight="700" fill="#0F766E">Q3 · 下一步动作触发依据 &amp; Q4 · 缺材料如何收缩</text>
  <text x="674" y="236" font-family="{FONT}" font-size="13.5" fill="#1E293B">• 触发决策：E03 多页命中触发跨页聚合；E01 识别二手转述触发</text>
  <text x="674" y="260" font-family="{FONT}" font-size="13.5" fill="#1E293B">  follow_secondary_reference 追查 G3R 正式 PDF（X01）</text>
  <text x="674" y="288" font-family="{FONT}" font-size="13.5" fill="#1E293B">• 缺材料收缩：若缺第 5 页则撤去 E03 正评；若缺官方获奖记录</text>
  <text x="674" y="312" font-family="{FONT}" font-size="13.5" fill="#1E293B">  则撤去 Fellow 描述；N02 缺全文、N08 版本冲突一律保留未知</text>

  <rect x="64" y="368" width="1152" height="164" rx="12" fill="#FFFFFF" stroke="#DCE5E8" stroke-width="1.4"/>
  <text x="88" y="402" font-family="{FONT}" font-size="16" font-weight="700" fill="#B45309">客观局限与后续拓展方向</text>
  <text x="88" y="434" font-family="{FONT}" font-size="14" fill="#334155">1. PDF 文本层编码局限：如 N03 因 CWI 仓储 PDF 字体乱码导致纯文本提取漏检，后续可接入多模态 VLM 直接读图。</text>
  <text x="88" y="464" font-family="{FONT}" font-size="14" fill="#334155">2. 访问与采样边界：80/30 为有界采样，付费墙文献（N02）仍制约全自动获取上限；在线 Wikidata 荣誉检索可进一步覆盖更多学术组织。</text>
  <text x="88" y="494" font-family="{FONT}" font-size="14" fill="#334155">3. 多维影响力拓展：下一步将与组员共同补充 GitHub 开源生态、模型下载与工业界衍生应用分析。</text>

  <rect x="64" y="556" width="1152" height="114" rx="12" fill="#0F5C5E"/>
  <text x="640" y="604" text-anchor="middle" font-family="{FONT}" font-size="26" font-weight="700" fill="#FFFFFF">感谢聆听 · 欢迎各位老师与同学提问交流</text>
  <text x="640" y="642" text-anchor="middle" font-family="{FONT}" font-size="14.5" fill="#B6DADB">现场可打开离线可视化看板实时验证任意条目原文截图、模型对比与 131 步决策日志</text>
""", page_no="08", header="QA &amp; OUTLOOK · 核心追问与局限展望")
    slides.append(("08_qa_closing", s8,
                   "最后我们直接回应答辩四项核心追问：所有判断均有 PDF 页序和截图可回查；决策由多页命中和二手转述等中间证据触发；缺少关键页或官方来源时结论严格收缩或保留未知。"
                   "我们也客观分析了 PDF 乱码、付费墙等局限，后续将进一步拓展开源生态维度。感谢各位老师和同学，欢迎提问并随时点选离线看板查看现场溯源！"))

    for stem, svg_text, note_text in slides:
        (SVG_DIR / f"{stem}.svg").write_text(svg_text.strip() + "\n", encoding="utf-8")
        (NOTES_DIR / f"{stem}.md").write_text(f"# {stem}\n\n{note_text}\n", encoding="utf-8")

    checker_script = PPT_MASTER_SCRIPT.parent / "svg_quality_checker.py"
    chk = subprocess.run(
        [
            sys.executable,
            str(checker_script),
            str(WS),
            "--quick-generate",
            "--canonical-authoring",
            "--stage", "final",
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if chk.returncode != 0:
        print(chk.stdout)
        print("CHECKER STDERR:", chk.stderr)
        raise SystemExit(chk.returncode)

    out_main = PPT_DIR / "课堂汇报-学术影响力调研智能体.pptx"
    cmd = [
        sys.executable,
        str(PPT_MASTER_SCRIPT),
        str(WS),
        "--quick-generate",
        "--with-notes",
        "--primary-language", "zh-CN",
        "-t", "fade",
        "-a", "none",
        "-o", str(out_main),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(res.stdout)
    if res.stderr:
        print("STDERR:", res.stderr)
    if res.returncode != 0:
        raise SystemExit(res.returncode)
    # Also sync 课堂案例.pptx so existing links point to the upgraded deck
    shutil.copy2(out_main, PPT_DIR / "课堂案例.pptx")
    print(f"Successfully generated native PowerPoint: {out_main} (and synced 课堂案例.pptx)")


if __name__ == "__main__":
    build_slides()
