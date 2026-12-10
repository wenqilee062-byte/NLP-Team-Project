# 成员 C 同伴交付清单、后续协作规划与端到端复现指南

更新日期：2026-12-10 · 分支：`member-c/evidence-delivery-1209`

本文档面向**项目组成员 A、B**以及**后续接手继续开发的编程智能体**，集中说明成员 C 的全部交付物路径、无 API Key 与自有 API Key 两种场景下的端到端验证方法，以及下一阶段协作与调优规划。

---

## 一、给同伴的完整交付物清单

| 类别 | 交付内容 | 仓库相对路径 |
|---|---|---|
| **1. 课程设计报告** | 最新 PDF（正文 7 页 / 共 9 页，含四组对照表与两张 Nature 规范图表）与 TeX 源码 | `deliverables/课程提交框架/01_课程设计报告/课程设计报告初稿-LLM智能体版.pdf`<br>`deliverables/课程提交框架/01_课程设计报告/课程设计报告初稿.tex` |
| 科研规范图表 | 600 DPI 双面板矢量图与位图（模型横向对比 + 四篇代表作影响力全景） | `deliverables/课程提交框架/01_课程设计报告/figures/fig1_model_comparison.pdf`<br>`deliverables/课程提交框架/01_课程设计报告/figures/fig2_impact_profile.pdf` |
| **2. 系统输出与证据** | 3 组交大“致远一号”真实 LLM 运行档案（131 步日志、自动中文报告、二跳追查 `X01`）与 30/30 全人工金标准四组对照汇总 | `deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-qwen-v2/`（推荐主模型）<br>`deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v2/`<br>`deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v1/`<br>`deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/四组模型横向对照汇总.json` |
| 规则基线与整合报告 | 保留 B 原始确定性运行 `c-full-real-1208` 档案 + 21 页整合调研报告（含 32 张带截图卡片） | `deliverables/课程提交框架/02_系统输出与证据/档案/provenance/`<br>`deliverables/课程提交框架/02_系统输出与证据/整合调研报告/原始调研报告初稿.pdf` |
| 核验工作台与 A24 | 30+2 逐项核验入口（含 69 张原文截图）与 A 的 24 张冻结评测卡 | `deliverables/课程提交框架/02_系统输出与证据/关系核验/index.html`<br>`deliverables/课程提交框架/02_系统输出与证据/A24/index.html` |
| **3. 离线看板与 GUI 运行台** | 零外部 CDN 离线单页看板（支持一键切换 Qwen/DeepSeek、关系图谱、原句高亮、四组对比）+ 本地服务模式“▶ 端到端运行台” | `deliverables/课程提交框架/02_系统输出与证据/可视化看板/index.html`<br>本地服务：`http://127.0.0.1:8765/dashboard/` |
| **4. 课堂汇报 PPT** | 基于 `ppt-master` 生成的 8 页原生可编辑 DrawingML 演示稿（含中文演讲稿） | `deliverables/课程提交框架/04_课堂汇报/课堂汇报-学术影响力调研智能体.pptx`<br>`deliverables/课程提交框架/04_课堂汇报/课堂案例.pptx`（同步副本） |
| **5. 核心代码与脚本** | LLM 客户端、自主智能体、多页定位与可选截屏、四组评测、看板/图表/PPT 生成脚本 | `src/scholar_b/llm_client.py`、`src/scholar_b/llm_agent.py`、`src/scholar_b/fulltext.py`<br>`src/scholar_c/app.py`、`src/scholar_c/templates/dashboard.html`<br>`scripts/evaluate_agent_comparison.py`、`scripts/build_dashboard.py`、`scripts/generate_nature_figures.py`、`scripts/build_defense_ppt.py` |
| **6. 交接与规范文档** | 成员 C 交接与完整日志、AI 使用说明、30 条验收意见表、剩余规划与哈希清单 | `docs/成员C交接报告.md`、`docs/AI使用报告.md`、`docs/成员C-30条逐项验收意见.md`、`docs/成员C剩余工作规划.md`、`deliverables/课程提交框架/文件哈希.json` |

---

## 二、端到端通路如何验证跑通（同伴无本机 API Key 也能验）

出于凭据安全规范，成员 C 的交大“致远一号” API Key 仅保存在本机 `.env`（已被 `.gitignore` 忽略，**严禁提交到 Git**），同时 `.cache/` 缓存目录也不随 Git 上传。同伴或新接手的智能体可按以下两种场景完整验证通路：

### 场景 A：无需 API Key（克隆仓库后立即可执行的 5 步全量验证）

先准备 Python 3.12 环境（Windows PowerShell 示例，Linux/macOS 对应修改路径即可）：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-c.lock
$env:PYTHONPATH = "src"
```

1. **直接打开离线多模型可视化看板（0 环境依赖）**：
   双击 `deliverables/课程提交框架/02_系统输出与证据/可视化看板/index.html`，验证顶部切换 `Qwen3.8-27B v2` / `DeepSeek V4 Flash v2`、交互关系图谱、原文高亮与四组对比表。
2. **校验三组已归档真实 LLM 运行的 Schema 契约与完整步骤**：
   ```powershell
   .\.venv\Scripts\python.exe -m scholar_b validate `
     --evidence "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-qwen-v2/evidence.json" `
     --process-log "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-qwen-v2/process_log.json" `
     --handoff handoff/20261206-member-b

   .\.venv\Scripts\python.exe -m scholar_b validate `
     --evidence "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v2/evidence.json" `
     --process-log "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v2/process_log.json" `
     --handoff handoff/20261206-member-b
   ```
   预期返回 `"valid": true`、`evidence_count: 30`、`process_steps: 131`，并包含全部 8 类自主动作。
3. **校验全量交付包与重跑自动评测脚本**：
   ```powershell
   .\.venv\Scripts\python.exe scripts/validate_c_delivery.py

   .\.venv\Scripts\python.exe scripts/evaluate_agent_comparison.py `
     --baseline "deliverables/课程提交框架/02_系统输出与证据/档案/provenance/evidence.json" `
     --llm-run "deliverables/课程提交框架/02_系统输出与证据/LLM智能体运行/c-full-llm-qwen-v2" `
     --opinions "deliverables/课程提交框架/02_系统输出与证据/关系核验/关系意见.json" `
     --output-json runs/check-qwen.json `
     --output-md runs/check-qwen.md
   ```
   > 说明：成员 C 本机人工保存记录位于被 `.gitignore` 忽略的 `关系核验/人工验收/当前核验记录.json`；上述命令在未提供 `--human-reviews` 时会自动使用已同步最新 32/32 定稿标签的 `关系意见.json` 复算完全一致的指标。
4. **运行全仓单元测试**：
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -q
   ```
   （Windows 如遇用户目录 8.3 短路径导致 `test_cli.py` 路径断言差异，可临时设置 `$env:TEMP = "C:\temp"` 后运行即可全绿通过。）
5. **无 Key 重跑确定性规则基线（验证 A→B 抓取解析链路）**：
   ```powershell
   .\.venv\Scripts\python.exe scripts/restore_reading_cache.py --download
   .\.venv\Scripts\python.exe -m scholar_b run --mode pilot --engine rules `
     --handoff handoff/20261206-member-b --output runs/check-rules-pilot
   ```

---

### 场景 B：使用同伴自有 API Key 实机跑通完整 LLM 端到端链路

本系统采用标准 OpenAI 兼容接口（`src/scholar_b/llm_client.py`），支持**上海交大“致远一号”免费 API**（交我办申请，校内网可用），也兼容**阿里云百炼 / DeepSeek 官方 / 任何 OpenAI 兼容端点**。

#### 第 1 步：配置本地 `.env`（切勿提交到 Git）

复制根目录 `.env.example` 为 `.env` 并填入您自己的 API Key：

```env
LLM_BASE_URL=https://models.sjtu.edu.cn/api/v1
LLM_API_KEY=填入您自己的API_KEY
LLM_MODEL=qwen3.8-27b
LLM_RPM_LIMIT=10
```

> 若使用非交大校内网的其他 OpenAI 兼容平台，将 `LLM_BASE_URL` 与 `LLM_MODEL` 改为对应服务地址与模型名即可（例如 DeepSeek 官方：`https://api.deepseek.com/v1` + `deepseek-chat`）。

#### 第 2 步：命令行快速跑通验证（推荐先跑 5 条 `pilot`，再跑全量 30 条 `full`）

```powershell
$env:PYTHONPATH = "src"

# 1) 快速试跑 5 条代表关系（联网约 20–30 秒，验证端到端通路、二跳追查与中文报告自动合成）
.\.venv\Scripts\python.exe -m scholar_b run --mode pilot --engine llm --llm-model qwen3.8-27b `
  --handoff handoff/20261206-member-b `
  --output runs/live-pilot-test `
  --cache-dir .cache/fulltext-llm `
  --llm-cache-dir .cache/llm-local `
  --secondary-cache-dir "deliverables/课程提交框架/02_系统输出与证据/高价值证据/来源"

# 2) 全量 30 条端到端运行（可选加 --crop-screenshots 现场自动裁切 PDF 原文图）
.\.venv\Scripts\python.exe -m scholar_b run --mode full --engine llm --llm-model qwen3.8-27b `
  --handoff handoff/20261206-member-b `
  --output runs/live-full-test `
  --cache-dir .cache/fulltext-llm `
  --llm-cache-dir .cache/llm-local `
  --secondary-cache-dir "deliverables/课程提交框架/02_系统输出与证据/高价值证据/来源" `
  --crop-screenshots
```

运行成功后，`runs/live-full-test/` 下会自动生成全套端到端产物：
- `llm_survey_report.md`（自动生成的中文学术影响力调研报告）
- `evidence.json`（本次运行独立的 `E01..E26` 结构化证据表）
- `secondary_followups.json`（自主二跳追查结果 `X01`）
- `process_log.json`（131+ 步完整自主决策过程日志）
- `run_summary.json`（定位数、主结论数、Token、耗时、截屏统计）
- `screenshots/*.png`（勾选 `--crop-screenshots` 时自动生成的现场 PDF 原文证据图）

> 首次联网运行后，所有 PDF 与 LLM 回复均会自动缓存在本地 `.cache/fulltext-llm` 与 `.cache/llm-local` 中；之后加上 `--offline --llm-offline` 即可在 2.8 秒（不开截屏）或 5.3 秒（开现场截屏）内 100% 离线重放。

#### 第 3 步：在浏览器 GUI“▶ 端到端运行台”一键实机演示

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_member_c_assistant.ps1
```

打开 `http://127.0.0.1:8765/dashboard/`，切到顶部最右侧 **“▶ 端到端运行台”**：
- 选择模型（`Qwen3.8-27B` / `DeepSeek V4 Flash` / `规则基线`）、范围（`Full` / `Pilot`）、模式（`联网实时调用` / `离线缓存重放`）以及是否勾选 **“现场自动截取 PDF 原文图（可选）”**；
- 点击 **“▶ 启动端到端智能体”**，跑完后即可同屏浏览刚生成的中文报告、点击文中 `[E03]`/`[X01]` 芯片跳转高亮本次运行独立证据表行，并放大查看现场截取的原图。

---

## 三、发现的 A / B 上游边界问题与后续协作规划

### 1. 需全组在最终提交前共同确认的必做项

| 顺序 | 事项 | 责任方 | 目标文件 / 说明 |
|---|---|---|---|
| 1 | 补齐封面真实姓名、学号、课程名称与组别编号，确认后将“初稿”改为终稿 | 全组 A/B/C | `01_课程设计报告/课程设计报告初稿.tex` 与 `整合调研报告/原始调研报告初稿.tex`（用 `tectonic` 或 `XeLaTeX` 重编 PDF） |
| 2 | 确认 A 侧两项元数据边界备注与 A24 终评状态 | 成员 A | (a) `E13` 整书 DOI 与 `E14` 整期会议录 DOI 的单篇映射说明；(b) 1988 年同名 `StateNet` 误召回已排除；(c) 复核 `evaluation/member-a-review-working-20261206/` 评分 |
| 3 | 审阅 `scholar_b` 升级代码与分支合并 | 成员 B / 全组 | 审阅 `src/scholar_b/llm_client.py`、`llm_agent.py`、`fulltext.py`（未破坏 B 原有规则基线与所有测试），决定是否合并回 `main` |
| 4 | 排练 5 分钟课堂汇报 + 1 分钟 QA 分工 | 全组 A/B/C | 基于 `04_课堂汇报/课堂汇报-学术影响力调研智能体.pptx`（每页均已附演讲稿）+ 离线看板现场联动演示 |
| 5 | 核对课程平台最终截止时间并归档提交回执 | 全组 A/B/C | 提交前重新核对 `deliverables/课程提交框架/文件哈希.json` |

### 2. 给后续开发者 / 协作智能体的高价值调优方向（可选加分）

1. **知名学者报告合成显式加权（核心算法优化方向）**：
   - 展示层已有排序公式 `score = evidence_tier * 10 + verified_preexisting_honor`（见 `02_系统输出与证据/高价值证据/排序规则.json`），当前 `llm_agent.py` 的 `synthesize_report()` 暂保持原生输出未做加权改写；
   - 如后续需要进一步强化知名学者话语权，可在 `synthesize_report()` 传入前计算显式 `impact_weight` 并按权重降序输入，指示模型优先前置展开高权威正向引用。
2. **开源生态与产业界影响力拓展（课程加分项 1）**：
   - 接入 GitHub API / HuggingFace API，统计陈露老师四篇代表作对应开源仓库（如 `lgesql`、`StateNet`、`ShadowGNN`）的 Star/Fork、下游依赖项目及模型复用情况，作为独立维度并入报告与可视化看板。
3. **多模态 VLM 读图解决 PDF 乱码（局限突破）**：
   - 针对 `N03` 等因字体编码乱码导致纯文本提取失败的 PDF，后续可在 `locate_all_citation_evidence` 未命中正文时触发多模态大模型直接读取页面图像完成定位与分类。
4. **跨学者泛化实测**：
   - 当前 `llm_agent.py` 已接入 Wikidata SPARQL 在线荣誉核验兜底，且核心 Prompt 完全通用、未硬编码任何特定论文名；后续只需更换 `configs/` 中的目标教师配置即可直接迁移至本课程另外两位授课老师验证端到端泛化能力。

---

## 四、给后续接手智能体的快速上手准则（Agent Onboarding）

如果后续由其他 AI 编程智能体接手本仓库继续迭代，请严格遵守以下工程底线：
1. **永远不要破坏零泄漏边界**：`src/scholar_b/` 推理链路绝不可读取 `关系核验/关系意见.json` 或 `关系核验/人工验收/当前核验记录.json`；人工核验记录只允许由 `scripts/evaluate_agent_comparison.py` 和展示看板消费。
2. **永远保留原始基线与固定主分母**：不要覆写 `deliverables/课程提交框架/02_系统输出与证据/档案/provenance/`（`c-full-real-1208`）；评测统计始终以原始 30 条深读队列为主分母，`S01`、`X01` 等扩展项单列。
3. **运行 Python 命令前务必设置 `PYTHONPATH=src`**，防止导入旧工作目录的同名包。
4. **严禁将任何 API Key 写入代码、日志、缓存或提交历史**；所有凭据仅放本地 `.env`。
