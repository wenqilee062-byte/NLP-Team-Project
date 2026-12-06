# B 交接读取与回传示例

本示例消费 A 已冻结的 `handoff/20261206-member-b`，只做本地结构、ID 和填写状态校验，不加载 `.env`、不发送 HTTP 请求，也不下载正文。它不是 B 智能体，不验证原文忠实度、引用语义、链接可访问性或引用者头衔。`review_template.json` 是工作表，本示例没有擅自定义或宣称实现正式 B `evidence.json` schema。

## 读取当前交接包

在仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe scripts/read_handoff.py --handoff handoff/20261206-member-b
```

脚本验证所有必需 JSON Envelope 的 schema_version 和 run_id 一致，四篇目标与 10/10/5/5 分配一致，30 条联合主键各不重复，跨目标为 29 个 citing ID，pilot 是原顺序中的 LGESQL 前 5 条。它还检查工作表的源论文 ID 和关系范围；若有 `chronology_reviews.json`，其 Envelope 也必须属于同一运行。

输出包含总数和 5 条 pilot 的题名、`target_paper_id`、`citing_id`、来源论文 `paper_id`、元数据来源 URL、全文候选 URL 以及摘要是否可用。URL 只是来源记录中的访问线索，脚本不会访问它们；29 个 ID 不能解释成 29 个独立团队。这里的 30/29/5 是当前冻结包的边界，重新选择队列需要另行更新交付约定，不能默默放宽这个校验。

若包内附有 `metadata_supplements.json`，读取器会校验其 Envelope 使用原交付 run_id，并要求 `abstract_supplements` 与 `identifier_corrections` 的每项联合主键都属于这 30 条阅读关系。`source_audit_run_id` 单独保留补查来源，不替代交付 run_id。其他候选的补查不放入本包。

补查只作为附加记录展示，不自动替换冻结记录：`abstract_available` 仍表示原摘要，`abstract_supplement_available` 与 `identifier_correction_available` 分开显示。`still_missing` 记录不计为摘要已取得；版本标注 `version_unspecified` 不能当作精确 arXiv 修订号。DOI 修正不自动改变原 `citing_id`、`paper_id` 或联合主键，B 应结合补查来源人工理解差异。缺少该可选文件时原包照常可读。

## 复制工作表并回传

在冻结交接包之外建立工作目录，复制模板后填写。不要覆盖交接包中的模板、队列或时间核验记录：

```powershell
New-Item -ItemType Directory -Force work/member_b
Copy-Item handoff/20261206-member-b/review_template.json work/member_b/review_results.json
.\.venv\Scripts\python.exe scripts/validate_review_results.py --handoff handoff/20261206-member-b --results work/member_b/review_results.json
```

允许只回传已经开始处理的部分条目，也允许先用未填写模板检查连接是否正常。部分回传仍须保留原 Envelope 的 `run_id`、原条目的 `source_run_id` 和全部 ID，并更新实际回传时间 `created_at`。联合主键为 `(target_paper_id, citing_id)`；重复键、队列外关系、其他运行的数据，以及擅自替换源论文 ID 都会被拒绝。同一 citing ID 对不同目标的两条关系分别保留。

校验结果分别给出 `returned_relations`、`omitted_relations`、`not_started_relations`、`without_check_status` 和各 `check_status` 数量。`return_scope=full_queue` 只说明 30 条都已回传，不表示 30 条都已完成；`all_relations_marked_verified` 也只统计填写的状态，不证明其语义正确。未修改模板应显示 30 条未开始、0 条 `verified`。

## 填写规则

- 未开始：`status=not_started`，`check_status=null`、`labels=null`，`unknown_reason="Not reviewed yet"`，结论与证据字段保持 null。不要提前编造 `evidence_id`、引用原文或排除结论。
- 核查状态使用共同方案已有枚举：`verified`、`partial`、`full_text_unavailable`、`parse_failed`、`citation_not_located`、`budget_stopped`。`status` 是工作表的辅助进度说明，除已有的 `not_started` 约定外，本示例不把其他文字规定为正式 B 枚举。
- 引用用途使用已有多标签：`positive_appraisal`、`method_use`、`method_extension`、`resource_reuse`、`background`、`limitation`、`baseline_comparison`。标签必须唯一，未知用 null 并填写非空 `unknown_reason`，不用空列表代替未知。
- 未获得全文、解析失败或引用位置未定位：分别填写 `check_status=full_text_unavailable`、`parse_failed` 或 `citation_not_located`，并记录实际失败原因；`labels` 必须保持 null，`unknown_reason` 必须非空，不能纳入主结论。失败不等于负面评价。
- 声称 `verified`：须提供非空且本次回传唯一的 `evidence_id`，真实 `quote`、`version`、`check_scope`、HTTP(S) 来源 `url`，以及从 1 开始的 `pdf_page` 或可定位的 `section`。`printed_page` 单独记录印刷页码，不能用它替代 PDF 页序。校验器只检查这些字段是否齐备，不检查文字是否出自该论文。
- `include_in_main=true` 须有 `relation_verified=true`，且 `check_status` 为 `verified` 或 `partial`；同时提供已知标签、非空 `inclusion_reason`、本次回传唯一的 `evidence_id`、真实 `quote`、`version`、`check_scope`、HTTP(S) 来源 `url`，以及有效 `pdf_page` 或非空 `section`。部分核查可以凭具体已获证据纳入，但应在范围、理由或备注中说明局限；不能把未定位引用或未确认关系的条目写成主案例。
- `budget_stopped` 可以保留停止前已经取得的标签和证据，不自动判定引用用途。但该状态不能直接标为纳入主结论；需要纳入的具体部分须明确以 `partial` 或 `verified` 记录，并满足上述证据条件。校验器只检查填写一致性，不替 B/C 判断证据语义或实际主案例价值。
- 保留 A 的 `chronology_check_required`；B 的复核进展填写到 `chronology_status` 与 `chronology_evidence`，不覆盖原警示。作者头衔使用独立的 `citer_honors_review` 字段组，不能替代正文引用语义证据。

工作表保留了所有导出字段，缺字段或增加未经约定的字段会被拒绝；字段可以依约为 null。需要扩展接口时，应先同步消费方和版本，不要把正式证据模型直接塞回本工作表。

## 映射到正式证据时的 ID 边界

工作表 `paper_id` 是 A 原 `CitingPaper.paper_id`，指**引用论文的源记录 ID**，必须保持原值。未来映射正式 `evidence.json` 时，目标 `paper_id` 必须取本工作表的 **`target_paper_id`**；`citing_id` 继续标识引用论文。不能把源引用论文 `paper_id` 冒充目标论文 ID。本示例仅说明这个映射，不生成正式证据文件；多处引用的证据记录与人工修正流程仍由 B/C 实现。

两条命令成功时退出码为 0，输入不合法时为 2。结果中的 `formal_evidence_schema_validated` 固定为 false，避免把工作表校验说成正式 B 模型或全员联调已完成。

## 本次本地试运行

2026-12-06 已对现有交接包实际运行上述两条脚本，均成功退出：来源为 `20261206-enriched`，读取 30 条关系、29 个引用论文 ID 和 5 条 pilot；原模板校验显示 30 条未开始、0 条 `verified`，`all_relations_marked_verified=false`。可选补查包中有 2 条摘要记录，其中 1 条取得摘要，另有 1 条 DOI 修正记录；冻结基础记录未改动。这是结构消费试运行，不是 B 正文核查结果。
