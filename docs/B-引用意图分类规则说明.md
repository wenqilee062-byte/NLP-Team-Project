# 成员B 引用意图分类规则说明

更新日期：2026-12-07。本文件是成员B的引用意图分类规则说明，供成员C写入课程设计报告「系统设计 / 局限」章节；判定口径与共同实施方案第四节一致，闭合标签集与成员A工作表枚举完全相同（`positive_appraisal`、`method_use`、`method_extension`、`resource_reuse`、`background`、`limitation`、`baseline_comparison`）。

## 一、七个引用用途标签

| 标签 | 含义 | 判定要点 |
|---|---|---|
| `positive_appraisal` | 正面评价 | 后续论文对目标作给出明确的正面评价（性能优越、简洁高效、效果显著等），且评价对象是目标作而非笼统的一类方法。 |
| `method_use` | 方法直接采用 | 后续论文在自己的方法/系统中实际使用目标作的模型、组件或技术（如作为骨架模型、编码器、后处理步骤）。 |
| `method_extension` | 基于原文扩展 | 后续论文以目标作方法为基础继续推广、泛化或迁移（如从单轮扩展到多轮、跨语言、跨模态）。 |
| `resource_reuse` | 数据/资源复用 | 后续论文复用目标作公开发布的数据集、基准、代码或评测资源，但正文未见采用原方法本身。 |
| `background` | 泛泛背景提及 | 仅在相关工作/引言中作背景性罗列或概念复述，无实质使用、评价或扩展。 |
| `limitation` | 局限性/负向对比 | 指出目标作方法的缺陷、局限，或将其用于负面/限制性讨论。 |
| `baseline_comparison` | 单纯基线比较 | 只把目标作列为实验结果表里的比较基线或在评测协议中参与对比，不构成采用或正面认可。 |

> 标签为**多标签**且可空。引用用途未知时 `labels=null` 并填写非空 `unknown_reason`；不得用空列表暗示“已排除所有标签”，也不得把未知写成负向。

## 二、判定流程（从引用句到全文）

1. **先定位引用句**：在已取得的正文本中定位目标作的短名/题名（如 `LGESQL`、`StateNet`）或对应作者引用，记录取得的原文短引与其位置（PDF 页序 `pdf_page`、印刷页码 `printed_page` 分存，另记 `section`）。
2. **句级判定**：仅凭该句能否支撑某一标签？能则用句级；不能则进入第 3 步。
3. **升级上下文**：引用句过简（只有方法简称、多条合并引用、代词指代或效果条件不明）时，依次扩大到所在段落、相关工作、方法/实验章节乃至必要全文，并记录升级前后的核查范围（`check_scope`：`citation_sentence` → `citation_context` → `paragraph` → `related_work_section` → `methods_section` → `experiments_section` → `full_paper`）。
4. **多标签并存**：同文同时出现真实采用与效果限制、或采用与扩展并存时，保留多条标签并加限定，不能用某一段的批评删掉同文的真实采用，也不能用采用抹去限制。
5. **证据不足即拒绝判定**：正文未取得、解析失败、引用未定位、或上下文仍不足以支持任何标签时，`labels=null` + 非空原因，并标记对应 `check_status`。其他论文的转述、引用次数或下游共识不能替代未读到的原文。

## 三、过滤与计入口径

- `background`、`limitation`、`baseline_comparison` 是**真实标签**，但**不因**这些语境自动纳入主要正向结论；`include_in_main` 按已确认规则由实际核查结果决定，不与标签混淆。
- 仅使用数据集 → `resource_reuse`（非 `method_use`）；背景提及 → 不算 `positive_appraisal`；仅出现在基线结果表 → 不算正面认可。
- 区别两类“无正向”：读过正文、可判定用途（如 `background`/`limitation`/`baseline_comparison`）与**未取得正文而用途未知**（`full_text_unavailable`、`parse_failed`、`citation_not_located`、`budget_stopped`）。前者是结论，后者永远不是“确认无正向引用”。

## 四、核查状态与引用性质分离

`check_status`（`verified`/`partial`/`full_text_unavailable`/`parse_failed`/`citation_not_located`/`budget_stopped`）描述“核查到哪一步”，`labels` 描述“引用是什么用途”，`include_in_main` 描述“是否纳入主要结论”。三者分别记录：

- `include_in_main=true` 至少要求：`relation_verified=true`、`check_status` 为 `verified` 或 `partial`、`labels` 已知、`inclusion_reason` 非空、证据（原文/版本/范围/URL/页码或章节）完整。
- 失败状态一律 `labels=null`、不纳入主结论；`budget_stopped` 可保留停止前所得标签但不能直接纳入主结论。
- 证据编号 `evidence_id` 只在真正建立证据（`verified`/`partial`）时分配（`E01`、`E02`…），未阅读或失败的条目 `evidence_id=null`。

## 五、确定性规则与模型路径

- **本版默认用确定性规则**（`scholar_b/classify.py` 的短语信号表 + 句级→上下文升级），作为无调用付费 LLM 的离线基线；其结果一律记为 `check_status=partial`、`notes` 标注“deterministic-rule proposed, not final”，需成员B人工确认后才可升为 `verified`。
- 规则信号表只作**匹配点**，不代表证明；例如综述里描述第三方方法“uses the LGESQL encoder”与作者自己“we adopt LGESQL”是不同性质，确定性规则无法完全区分，故不作为最终人类判定。
- **模型路径**（`scholar_b/prompts.py`）：选型后按共同方案用约 10 个已人工核查的引用上下文做小样本比较，覆盖采用/扩展/数据复用/背景/局限/证据不足六类，再替换确定性规则；正式评测另留未参与提示词调整的样本。
- 两种路径使用**同一闭合标签集**与同一“未知不得写成负向”契约，结构化输出须稳定、允许多标签、保留未知。

## 六、诚实边界

确定性规则会误判（特别是综述/相关工作段落把“描述他人方法”当成采用语义，或把上下文中离题出现的“dataset/limitation”误挂在目标句上）。因此：规则输出是**待确认提案**而非最终判定；`quote` 必须逐字保留所读原文、`source_url` 必须是实际所读版本的 HTTP(S) 链接；`pdf_page` 指 PDF 文件页序（从 1 起），`printed_page` 单独记录，二者不得混用。结构校验通过不等于语义已被证明。
