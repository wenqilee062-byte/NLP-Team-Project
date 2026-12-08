# 成员B交接报告（交成员C）

更新日期：2026-12-07。交接方为成员B，接收方为成员C；上层输入沿用成员A的正式交接包 [handoff/20261206-member-b](../handoff/20261206-member-b/README.md)，其 `run_id=20261206-enriched`。本报告说明成员B产出的代码、接口契约、决策编排、过程记录、覆盖口径与给C的接续责任，是成员C生成报告、证据表、覆盖统计与一致性校验的依据。

> 完整分工与四项最低标准见 [README](../README.md) 第六/八节与[共同实施方案第四节](共同确认事项与推荐方案.md#四接口契约保留原文件划分统一含义)。成员B的引用意图分类细则另见 [B-引用意图分类规则说明](B-引用意图分类规则说明.md)。

---

## 一、成员B完成与当前状态

成员B职责是全文获取解析、引用意图分类、引用者身份核验与智能体决策编排，输出 `evidence.json` + `process_log.json`。本报告交付：

1. **智能体核心模块代码** [`src/scholar_b/`](../src/scholar_b/)：模型（`models.py`）、闭合枚举（`enums.py`）、全文获取与解析（`fulltext.py`）、引用意图分类（`classify.py`）、身份与荣誉核验（`identity.py`）、决策编排（`orchestrator.py`）、证据编号与映射（`evidence.py`）、提示词（`prompts.py`）、命令行（`cli.py`）。
2. **JSON Schema** [`schemas/evidence.schema.json`](../schemas/evidence.schema.json)、[`schemas/process_log.schema.json`](../schemas/process_log.schema.json)，由 `scholar-b export-schema` 生成，字段与第八节/共同方案一致。
3. **运行配置** [`configs/member_b.toml`](../configs/member_b.toml)：`provider`/`model_id` 留空——本轮**不调用付费 LLM**，用确定性规则作离线基线；解析用 PyMuPDF，GROBID 按需未部署。
4. **引用意图分类规则说明** [`docs/B-引用意图分类规则说明.md`](B-引用意图分类规则说明.md)（供C写入设计报告）。
5. **测试** [`tests/test_scholar_b_*.py`](../tests/)（模型/枚举、分类、离线端到端）。

**当前状态：** 工程与接口就绪，pilot 已真正跑通（离线与在线均验证）。在线 pilot 实测 5 条 LGESQL 深读关系中 4 条成功取得 arXiv 全文并定位到 `LGESQL` 引用、产出逐字原文短引与**待确认**规则标签，1 条（MDPI，2026）未能取得可解析 PDF 而如实记为 `full_text_unavailable`；`include_in_main` 仍为 0（人类确认前不纳入主结论）。正式 30 条的**完整正文核查与人工确认仍待成员B继续**，本报告记录的是接口与规则，不把 pilot 的 4 条定位当作 30 条全部核查完成。

---

## 二、接口契约（B → C）

统一 Envelope `{schema_version, run_id, created_at, data}`，`schema_version=0.1`，`run_id` 沿用交接包 `20261206-enriched`（同一运行的输入、证据与报告共用同一 run_id）。两个主文件：

### evidence.json

`data` 为逐条证据记录数组，联合主键 `(paper_id, citing_id)`：

| 字段 | 含义 |
|---|---|
| `evidence_id` | 证据编号 `E01`、`E02`…；仅 `verified`/`partial` 分配，其余为 `null` |
| `paper_id` | **目标代表作 ID**（取自工作表 `target_paper_id`，不是工作表 `paper_id`） |
| `citing_id` | 引用论文标识 |
| `source_paper_id` | 成员A原 `CitingPaper.paper_id`（溯源保留，未重写历史键） |
| `source_run_id` | `20261206-enriched` |
| `check_status` | `verified`/`partial`/`full_text_unavailable`/`parse_failed`/`citation_not_located`/`budget_stopped`，或 `null`（未核查） |
| `relation_verified` | 是否确证了该引用关系（正文里真出现了目标作的引用） |
| `labels` | 多标签列表；未知为 `null` + 非空 `unknown_reason` |
| `include_in_main` / `inclusion_reason` | 是否纳入主要结论及理由（可空；人类确认前可为 `null`） |
| `quote` | 逐字原文短引 |
| `context_summary` | 上下文概括 |
| `position` | `{pdf_page, printed_page, section}`；`pdf_page` 从 1 起指 PDF 页序，印刷页码分存 |
| `version` | 实际所读版本（如 `arXiv 2408.05109 PDF`） |
| `check_scope` | 核查范围（引用句→上下文→段落→章节→全文的枚举） |
| `source_url` | 所读版本的 HTTP(S) 链接 |
| `citer_identity` | 引用者身份组（作者/机构/消歧/荣誉，与语义分离） |
| `author_overlap` | `target_author_self_citation`/`shared_coauthor`/`no_overlap_confirmed`/`overlap_unknown` |

**关键语义（C 消费时必须遵守）：**

- 工作表的 `paper_id` 不等于目标 ID；正式 `evidence.json` 的 `paper_id` 恒为目标代表作 ID，`source_paper_id` 才是A原引用论文记录 ID。
- `labels=null` + 非空 `unknown_reason` = “用途未知”，**不是负向、不是排除**；`database_confirmed` 只是数据库报告了引用关系，不等于正文核实或正向。
- 失败状态（`full_text_unavailable`/`parse_failed`/`citation_not_located`）不得有标签、不得纳入主结论；`budget_stopped` 可保留停止前标签但不得直接纳入主结论。
- 未核查处 `check_status=null`、`labels=null`、`unknown_reason="Not reviewed yet"`、`evidence_id=null`。

### process_log.json

`data` 为决策条目数组，每条含 `step_id`、`timestamp`、`target_paper_id`、`citing_id`、`evidence_id`、`trigger`（触发证据/条件）、`action`（选择的工具动作）、`decision`（决策）、`reason`（理由）、`result`（工具结果）、`budget`（请求/轮次消耗）、`stop_reason`、`limitation`。工具动作包括：

- `fetch`（取得全文）、`locate_citation`（定位引用句）、`expand_context`（引用过简→升级上下文）、`fetch_alternate_version`（下载失败→另找公开版本）、`classify`（意图分类）、`verify_identity`（身份核验入口，本轮随 `build_citer_identity` 记录作者/机构）、`stop_unknown`（材料不足→拒绝强制分类）。

每条补查/核验/过滤/停止决策都能回指对应关系与证据编号；只有“进行了推理”而无触发证据的日志不被当作有据可查的决策案例。

---

## 三、智能体决策编排

采用“固定主流程 + 受约束工具选择循环”。主流程：**读交接包 → 对每条关系按优先级候选（PDF 直链 > Anthology > arXiv 摘要页转 PDF > 其余）取全文 → PyMuPDF 解析 → 按目标作别名定位引用句 → 句级分类 → 不足则升级上下文 → 分类 → 身份/作者重合记录**。

受约束的自主决策（本版确定性规则实现，`semantic_followup_rounds ≤ 2`）：

1. **下载失败 → 换公开版本**：候选 URL 返回非 PDF、HTTP 错误或离线缓存缺失时，尝试下一候选（逐年/arXiv 预印本），写入 `fetch_alternate_version`。
2. **引用过简 → 扩展上下文**：定位句单独不足以支撑标签时，扩大到上下文窗口再判，写入 `expand_context`。
3. **同名/重合 → 身份与作者重合单列**：`author_overlap` 用保守姓名匹配产出四态之一，荣誉核验只接受授予组织官方名单 URL 且记录授予年份，当前头衔不回填发表时。
4. **材料不足 → 拒绝强制分类并停止**：全部候选失败或预算到顶时，`stop_unknown` + 真实原因，绝不把缺证据写成负面。

全局预算：80 次网络尝试 / 600 秒（与A同源口径），失败单次最多 3 次重试；每关系最多 1 次首查 + 2 轮语义补查。所有实际请求、缓存命中与失败写入 `request_events.json`；模型调用与 token 本轮为 0。

---

## 四、覆盖统计口径（供C）

- 分母三件套，不可互换：**关系数**（30）、**唯一引用论文 ID 数**（29，`arxiv:2208.13629` 同时引用 LGESQL 与 ShadowGNN 两条关系）、**实际完成阅读/可判定数**（按 `check_status` 计）。
- `unique_citing_ids` 去重不等于人工确认的版本归并，也不等于独立研究团队数；自引/作者重合按 `author_overlap` 单列，不计入“独立外部正向支持”。
- 证据编号 `E..` 只覆盖 `verified`/`partial`；未深读候选作为覆盖分母保留（成员A的 80 候选 / 30 深读）。
- `include_in_main=true` 的计数以证据记录为准，须与证据表、报告结论一致；同一后续论文对同一代表作多处引用是多个证据位置、只算**一篇文献支持**，跨目标分别记录。
- pilot 是开发联调样例，不是独立测试集。

---

## 五、运行与复现

在仓库根目录、Python 3.12 环境（成员A同一环境）执行；`handoff`/`export-schema`/`validate`/`report` 不联网、不读凭据，`run` 需网络或使用缓存（`--offline` 只读缓存、缺失即显式失败）：

```powershell
# 查看B的证据 schema（两个文件）
.venv\Scripts\python.exe -m scholar_b export-schema --output schemas

# 跑 pilot（LGESQL 前 5 条）；full 改 --mode full；输出目录必须不存在
.venv\Scripts\python.exe -m scholar_b run --handoff handoff/20261206-member-b --output runs/member-b-pilot-01 --mode pilot --config configs/member_b.toml
# 离线重放（仅缓存）
.venv\Scripts\python.exe -m scholar_b run --handoff handoff/20261206-member-b --output runs/member-b-pilot-offline --mode pilot --offline

# 校验证据/过程与交接包的 ID 关联
.venv\Scripts\python.exe -m scholar_b validate --evidence runs/member-b-pilot-01/evidence.json --process-log runs/member-b-pilot-01/process_log.json --handoff handoff/20261206-member-b

# 输出成员C覆盖统计
.venv\Scripts\python.exe -m scholar_b report --evidence runs/member-b-pilot-01/evidence.json --process-log runs/member-b-pilot-01/process_log.json --handoff handoff/20261206-member-b
```

测试：`.venv\Scripts\python.exe -m pytest -q tests/test_scholar_b_*.py`（或整仓 `-m pytest -q`）。`pyproject.toml` 已新增 `scholar-b` 命令、`src/scholar_b` 包与 `pymupdf` 依赖；`requirements.lock` 需用 `uv pip compile pyproject.toml --extra dev -o requirements.lock` 重新生成（或先 `pip install pymupdf`）后才包含 PyMuPDF——未安装时 `parse_pdf` 会显式报 `pymupdf_missing`，不会静默失败，其余模块与成员A既有测试不受影响（PyMuPDF 为惰性导入）。

---

## 六、给成员C的接续责任

1. **消费 evidence.json**：目标 `paper_id` 关联代表作，`citing_id` 关联引用文献，结论引用 `evidence_id` 与 `quote`/`position`/`source_url` 回查原文；不要把 `source_paper_id` 当目标 ID。
2. **报告与证据表**：逐篇总结纳入主结论（`include_in_main=true`）的采用/扩展/正面评价与已核验身份；保留过滤说明、未知项与覆盖统计。
3. **一致性校验**：用 `validate` 结果核对证据编号存在性、来源完整性、目标关联、重复计数与统计分母；语义是否被原文支撑仍需C按 `quote` 人工抽查，不能只依赖结构校验。
4. **待成员B继续**：完成剩余 26 条正文核查；对 pilot 的 4 条 `partial` 提案逐条人工确认后升 `verified` 并填 `include_in_main`/`inclusion_reason`；引用者荣誉按官方名单 URL 核验后写入 `citer_identity.honors`（当前 `honors_review_status=not_started`）。
5. **模型路径**：`provider`/`model_id` 落实后，按规定用约 10 个已人工核查样例比较再替换确定性规则；正式评测另留未参与提示词调整的样本。

---

## 七、局限与诚实说明

- 本版分类是**确定性规则基线**，`partial` 提案可能误判（尤其综述/相关工作段落把“描述他人方法”误读为采用，或把离题上下文中的词误挂到目标句），需人工确认，不直接用作最终结论。
- 全文缺失是常态：`full_text_unavailable`/`parse_failed`/`citation_not_located`/`budget_stopped` 表示“未取得或未定位”，**绝不**写作“确认无正向引用”。
- `database_confirmed`、`abstract`、`full_text_candidates` 都是来源元数据/访问线索，URL 存在不代表已下载或已读；有域外同义名（`LGESQL` 等）之外的目标作，alias 定位可能漏检，故“未定位”同样不推断为“未被引用”。
- 成员B本轮未调用付费 LLM、未部署 GROBID；模型、费用/token 上限与身份荣誉的官方来源核验仍待落实。上述事实已如实写入 `run_summary.json` 与 `configs/member_b.toml`。
