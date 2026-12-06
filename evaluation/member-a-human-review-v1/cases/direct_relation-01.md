# direct_relation-01 · 直接引用关系

[返回入口](../README.md)

分区：`holdout`。核查问题：Does the citing work directly reference this exact target/version? Inspect the primary reference list; database status is not gold.

## 调查对象

对象 1：
- `target_paper_id`：doi:10.18653/v1/2021.acl-long.198
- `citing_id`：doi:10.3390/bdcc10080258
- `paper_id`：doi:10.3390/bdcc10080258
- `title`：A Governed NL-to-SQL Architecture for Reliable Clinical Data Querying and Outpatient Schedule Monitoring

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 目标论文入口](<https://doi.org/10.18653/v1/2021.acl-long.198>)
- [2. 调查对象标识入口](<https://doi.org/10.3390/bdcc10080258>)
- [3. 原始记录页面](<https://www.semanticscholar.org/paper/39b759d118782336cda8519c9a182b873627c7d8>)
- [4. 原始记录全文/落地页入口](<https://www.mdpi.com/2504-2289/10/8/258/pdf?version=1785766462>)
- [5. 原始记录页面](<https://openalex.org/W7172271400>)
- [6. 原始记录全文/落地页入口](<https://doaj.org/article/bd3a41a6d5904bb09fa6fb0ba64938d2>)
- [7. 原始记录全文/落地页入口](<https://repositorio.unab.cl/handle/ria/72844>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0018/response/data/13/citingPaper`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/batches/0/response/results/23`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/results/23`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/batches/2/response/results/45`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/results/102`；哈希见 packet.json。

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
