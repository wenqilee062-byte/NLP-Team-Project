# 成员 A 数据交接

正式交接版本：[`20261205-enhanced`](./20261205-enhanced/)。B/C 使用该目录同一 `run_id` 的三个核心 JSON；不得把三个策略各分配一份深读预算。

- `scholar.json`：陈露身份、ORCID、平台冲突及来源。
- `representative_papers.json`：四篇团队已确认作品及具体贡献。
- `citing_papers.json`：`data` 是目标 `paper_id` 到引用记录数组的映射。177 条发现关系全部保留；其中 `candidate_selected=true` 共 80 条，`selected_for_deep_read=true` 共 30 条。后者是 B 的唯一正式阅读队列，10/10/5/5 分配。
- `publication_records.json`：69 条部分发表候选，未声称完整或全部人工核验。
- `coverage.json`、`review_queue.json`、`retrieval_log.json`、`http_events.json`、`source_snapshots.json`、`run_config.json`、`manifest.json`：统计、未知、原始响应、检索过程与运行条件。

`relation_status=database_confirmed` 仅表示引用图或显式参考文献关系确认；`chronological_order` 另记时间是否已知。正文语义、引用者头衔、自引/共同作者关系仍由 B 核查。全文链接不等于下载成功，深读名额不等于已读篇数。

baseline、multisource 两目录是相同冻结来源的离线回放，enhanced 是联网加缓存运行。比较统计见 [`comparison.json`](./comparison.json)，共有响应哈希核对见 [`source_audit.json`](./source_audit.json)。不能把它们的耗时当作同条件速度测评。

`http-cache/` 是本轮所需的 29 份公开响应，保留原始抓取时间，不含 API Key。使用已经安装的项目环境，可在不联网的情况下复跑：

```powershell
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache --output runs/replay-enhanced
.venv\Scripts\python.exe -m scholar_a validate data/20261205-enhanced
.venv\Scripts\python.exe scripts/compare_runs.py --baseline data/20261205-baseline --multisource data/20261205-multisource --enhanced data/20261205-enhanced --output runs/comparison.json
```

每次换一个尚不存在的 `--output` 目录。原先失败的 S2 单篇查询没有成功缓存，回放时会记录 `offline_cache_miss`，随后通过已核对的作者作品列表继续完成；这不是补造成功响应。原始联网失败仍见 enhanced 的日志。

详细结论见[四篇比较报告](../docs/成员A首轮运行与四篇比较报告.md)，环境安装与 Key 获取见[运行说明](../docs/运行与API配置说明.md)。元数据来自 OpenAlex、Semantic Scholar、ORCID 与 Crossref，具体来源和时间随记录保留；这些文件不包含全文核查结论。
