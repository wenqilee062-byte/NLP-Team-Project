# deduplication-02 · 作品与关系去重

[返回入口](../README.md)

分区：`development`。核查问题：Are these the same scholarly work/version family, and separately are they the same target-to-citing relation? Do not merge cross-target relations.

## 调查对象

对象 1：
- `target_paper_id`：doi:10.18653/v1/2021.acl-long.198
- `citing_id`：doi:10.1002/hpm.70106
- `paper_id`：doi:10.1002/hpm.70106
- `title`：Harnessing the Potential of LLMs in Hospital Management: Insights Into Medical Data Inquiry

对象 2：
- `target_paper_id`：doi:10.18653/v1/2021.naacl-main.441
- `citing_id`：doi:10.1002/hpm.70106
- `paper_id`：doi:10.1002/hpm.70106
- `title`：Harnessing the Potential of LLMs in Hospital Management: Insights Into Medical Data Inquiry

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 目标论文入口](<https://doi.org/10.18653/v1/2021.acl-long.198>)
- [2. 调查对象标识入口](<https://doi.org/10.1002/hpm.70106>)
- [3. 目标论文入口](<https://doi.org/10.18653/v1/2021.naacl-main.441>)
- [4. 原始记录页面](<https://www.semanticscholar.org/paper/cdcbef4b60df6a782b2399b6027b1e27bf54a82d>)
- [5. 原始记录页面](<https://openalex.org/W7172003622>)
- [6. 原始记录全文/落地页入口](<http://dx.doi.org/10.21203/rs.3.rs-3990012/v1>)
- [7. 原始记录全文/落地页入口](<https://www.researchsquare.com/article/rs-3990012/latest.pdf>)
- [8. 原始记录全文/落地页入口](<https://pmc.ncbi.nlm.nih.gov/articles/PMC13730248/>)
- [9. 原始记录全文/落地页入口](<https://pmc.ncbi.nlm.nih.gov/articles/PMC13730248/pdf/HPM-41-1136.pdf>)
- [10. 原始记录全文/落地页入口](<https://pubmed.ncbi.nlm.nih.gov/42536800>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0018/response/data/14/citingPaper`；哈希见 packet.json。
- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0029/response/data/0/citingPaper`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/batches/0/response/results/7`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/results/7`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/batches/2/response/results/33`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/results/90`；哈希见 packet.json。

## 核查步骤

1. 分别检查每个对象和来源列出的 DOI / arXiv 等标识，比较标题、作者、版本说明；来源中的标识关联仍须核实。
2. 分别判断是否同一作品族、是否同一条目标—引用关系；若对象或版本材料不足，明确缺口。

## 允许的标签

- `same_work_family`：`yes` / `no` / `unknown`
- `same_relation`：`yes` / `no` / `unknown`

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
