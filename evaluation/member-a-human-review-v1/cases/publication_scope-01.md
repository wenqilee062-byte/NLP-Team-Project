# publication_scope-01 · 文献粒度

[返回入口](../README.md)

分区：`development`。核查问题：Does the identifier resolve to an individual paper, chapter, whole book or proceedings? Record type and granularity without inferring citation intent.

## 调查对象

对象 1：
- `target_paper_id`：doi:10.18653/v1/d18-1299
- `citing_id`：doi:10.1007/978-3-031-23080-6
- `paper_id`：doi:10.1007/978-3-031-23080-6
- `title`：Neural Approaches to Conversational Information Retrieval

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 目标论文入口](<https://doi.org/10.18653/v1/d18-1299>)
- [2. 调查对象标识入口](<https://doi.org/10.1007/978-3-031-23080-6>)
- [3. 原始记录页面](<https://openalex.org/W4327640211>)
- [4. 原始记录标识入口](<https://arxiv.org/abs/2201.05176>)
- [5. 原始记录全文/落地页入口](<http://arxiv.org/abs/2201.05176>)
- [6. 原始记录全文/落地页入口](<https://arxiv.org/pdf/2201.05176>)
- [7. 原始记录全文入口](<https://link.springer.com/content/pdf/10.1007/978-3-031-23080-6.pdf>)
- [8. 原始记录全文入口](<https://link.springer.com/content/pdf/10.1007/978-3-031-23080-6>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0021/response/results/12`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/batches/1/response/results/3`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/results/31`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0002/response/batches/0/response/results/2`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0002/response/results/2`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/batches/2/response/results/17`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/results/74`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/source_snapshots.json](<../../../data/20261206-prehandoff-metadata/source_snapshots.json>)，JSON Pointer：`/data/https:~1~1api.crossref.org~1works~110.1007~1978-3-031-23080-6/message`；哈希见 packet.json。

## 核查步骤

1. 打开当前标识实际指向的出版页，核对标题、目录、卷期/章节结构及下载材料。
2. 分别识别单篇、章节、整书、会议论文集或期号；题名和标识的指向冲突时记录实际证据与判定对象。

## 允许的标签

- `scope`：`paper` / `chapter` / `book` / `proceedings` / `issue` / `other` / `insufficient_evidence`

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
