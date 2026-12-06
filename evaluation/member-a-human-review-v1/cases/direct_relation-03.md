# direct_relation-03 · 直接引用关系

[返回入口](../README.md)

分区：`development`。核查问题：Does the citing work directly reference this exact target/version? Inspect the primary reference list; database status is not gold.

## 调查对象

对象 1：
- `target_paper_id`：doi:10.18653/v1/d18-1299
- `citing_id`：doi:10.5210/dad.2025.305
- `paper_id`：doi:10.5210/dad.2025.305
- `title`：Prior Lessons of Incremental Dialogue and Robot Action Management for the Age of Language Models

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 目标论文入口](<https://doi.org/10.18653/v1/d18-1299>)
- [2. 调查对象标识入口](<https://doi.org/10.5210/dad.2025.305>)
- [3. 原始记录页面](<https://www.semanticscholar.org/paper/dcf982de6caa6c6f8e2df26dafde7138642d75ad>)
- [4. 由原始记录标识生成的入口](<https://arxiv.org/abs/2501.00953>)
- [5. 原始记录全文/落地页入口](<https://journals.uic.edu/ojs/index.php/dad/article/download/13353/12124>)
- [6. 原始记录页面](<https://openalex.org/W4417356858>)
- [7. 原始记录全文/落地页入口](<http://arxiv.org/abs/2501.00953>)
- [8. 原始记录全文/落地页入口](<https://arxiv.org/pdf/2501.00953>)
- [9. 原始记录全文/落地页入口](<https://hdl.handle.net/11250/5358228>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0022/response/data/3/citingPaper`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/batches/0/response/results/4`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/results/4`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/batches/2/response/results/31`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/results/88`；哈希见 packet.json。

## 核查步骤

1. 打开引用论文的原文，确认实际版本；检索目标论文标题、作者或 DOI，并核对参考文献。
2. 记录参考文献编号、页码/章节和实际文字；检索不到或全文打不开不能单独证明没有引用。

## 允许的标签

- `verdict`：`direct_reference` / `no_direct_reference` / `insufficient_evidence`

## 人工记录（待填）

复核者：

实际复核时间（含时区）：

所选标签与判断对象/版本：

证据 1（可复制增加）：

- 来源类型（primary_record / primary_text / access_attempt）：
- 实际打开的 URL 或原始文件路径：
- 本地文件 SHA-256 / JSON Pointer（使用本地文件时填写）：
- 页码、章节或来源字段：
- 实际看到的文字/字段：
- 为什么支持该标签：
- 支持哪些评分字段：
- 实际访问时间（含时区）：

未解决的问题、访问失败或分歧：

请在本卡的个人副本填写，不改初始核验包。完成卡片不自动成为评分输入；A 收到后按原意转录为 README 指定的新标注文件，由 C 核对。不得把本卡、packet.json 或 AI 提示本身当原始证据。
