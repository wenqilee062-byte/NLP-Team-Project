# date_order-01 · 版本与日期顺序

[返回入口](../README.md)

分区：`development`。核查问题：For a specified formal/publication or preprint-v1 version pair, are dates and precision sufficient to establish order? Never treat year-precision Jan 1 as an exact day.

## 调查对象

对象 1：
- `target_paper_id`：doi:10.18653/v1/2021.acl-long.198
- `citing_id`：doi:10.18653/v1/2021.emnlp-main.779
- `paper_id`：doi:10.18653/v1/2021.emnlp-main.779
- `title`：PICARD: Parsing Incrementally for Constrained Auto-Regressive Decoding from Language Models

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 目标论文入口](<https://doi.org/10.18653/v1/2021.acl-long.198>)
- [2. 调查对象标识入口](<https://doi.org/10.18653/v1/2021.emnlp-main.779>)
- [3. 原始记录页面](<https://openalex.org/W3200285169>)
- [4. 原始记录标识入口](<https://arxiv.org/abs/2109.05093>)
- [5. 原始记录全文/落地页入口](<https://aclanthology.org/2021.emnlp-main.779.pdf>)
- [6. 原始记录全文/落地页入口](<http://arxiv.org/abs/2109.05093>)
- [7. 原始记录全文/落地页入口](<https://arxiv.org/pdf/2109.05093>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0017/response/results/2`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/batches/1/response/results/0`；哈希见 packet.json。
- [data/20261206-enriched/source_snapshots.json](<../../../data/20261206-enriched/source_snapshots.json>)，JSON Pointer：`/data/A0001/response/results/28`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/batches/2/response/results/0`；哈希见 packet.json。
- [data/20261206-prehandoff-metadata/openalex_batch.json](<../../../data/20261206-prehandoff-metadata/openalex_batch.json>)，JSON Pointer：`/data/results/57`；哈希见 packet.json。

## 核查步骤

1. 先固定引用论文与目标论文各自的版本 ID，再比较同一口径的日期；正式版和预印本 v1 不混配。
2. 记录双方实际可确定的日/月/年精度。数据库以 01-01 补齐的年精度值不能直接当精确日。

## 允许的标签

- `order`：`later` / `same_or_later` / `earlier` / `insufficient_precision`
- `version_pair`：`formal_publication` / `preprint_v1` / `specified_other` / `unknown`
- `citing_precision`：`day` / `month` / `year` / `unknown`
- `target_precision`：`day` / `month` / `year` / `unknown`
- 另填 `citing_version_id`、`target_version_id`、`version_note`。未知版本对时两个 ID 为空、双方精度 unknown、order=insufficient_precision，说明缺口。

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
