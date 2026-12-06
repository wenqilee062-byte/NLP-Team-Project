# identity-03 · 学者身份

[返回入口](../README.md)

分区：`development`。核查问题：Does this author profile match the target's exact DOI authorship; is completeness independently established?

## 调查对象

对象 1：
- `author_id`：local:chen-lu-sjtu
- `name`：Lu Chen
- `institution`：Shanghai Jiao Tong University
- `identifier_family`：semantic_scholar

## 材料入口

下列链接来自记录中的定位字段或由明确标识解析生成，未在本轮联网核实。链接存在不表示可访问，也不表示支持某一结论。

- [1. 待查学者官方主页入口](<https://www.cs.sjtu.edu.cn/jiaoshiml/chenlu.html>)
- [2. 原始记录页面](<https://www.semanticscholar.org/paper/92aec98baa6ad60dd137f28b14fbb3aede32c739>)
- [3. 由原始记录标识生成的入口](<https://arxiv.org/abs/1810.09587>)
- [4. 由原始记录标识生成的入口](<https://doi.org/10.18653/v1/D18-1299>)
- [5. 原始记录全文/落地页入口](<https://www.aclweb.org/anthology/D18-1299.pdf>)
- [6. 由同名作者标识生成的候选档案入口](<https://www.semanticscholar.org/author/1390833791>)

原始数据库响应定位（可用于核对原始元数据，直接引用仍须看该版本原文）：

- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0004/response`；哈希见 packet.json。
- [data/20261205-enhanced/source_snapshots.json](<../../../data/20261205-enhanced/source_snapshots.json>)，JSON Pointer：`/data/A0008/response`；哈希见 packet.json。

## 核查步骤

1. 核对待查标识对应的姓名、单位、作者顺序及具体论文，记录能连接或区分身份的原始位置。
2. 把身份对应与档案发表列表完整性分开判断；缺少材料时保留未知。

## 允许的标签

- `verdict`：`same_person` / `mixed_or_different` / `insufficient_evidence`
- `profile_completeness`：`complete` / `partial` / `unknown`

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
