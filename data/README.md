# 成员 A 数据交接

接收方先阅读[成员 A 统一交接说明](../docs/成员A统一交接说明.md)：正式入口、最新计数、读取回传步骤和后续责任已集中整理；本页保留数据目录与复现细节。

最新[独立收尾](../docs/成员A独立收尾报告.md)新增三个目录：[作品族映射及重算](./20261206-work-family-analysis/)、[两轮新实验离线复算证明](./20261206-offline-experiment-replay/)、[9 个 DOI 定位及剩余摘要核查](./20261206-remaining-metadata-check/)。它们不覆盖正式队列、旧实验快照或已冻结的预测/人工模板；结合既有附表的摘要可用数仍是 78/80、29/30，9 个 DOI 仅作附加定位证据。

本轮新增的[受控重复实验](./20261206-controlled-experiments-v1/)和[实际接口成本实验](./20261206-api-cost-experiment/)独立于正式数据。前者含 3 次预热、18 次测量，后者含 14 次真实请求及同序缓存回放；两者不共用速度结论，不增加 B 的阅读配额。人工评测已锁定 18＋6 分组并保存 24 项预测，C 的标签仍待填写。当前状态与结论边界见[评测实验进展](../docs/成员A评测与实验进展报告.md)。

另有[等实际请求预算实验](./20261206-equal-request-experiment/)：复用上一实验的 8 个入引操作，只新增 4 个 OA 第二页请求，两臂分别归属 8 请求；单源深查/多源为 160/159 条关系、159/158 条数据库确认，仍各 80/30。两次线上实验实际总请求为 18，不能把重叠比较臂重复相加。跨臂共同/独有联合键包含已发现的 5 组版本别名，不能把不同 ID 数直接叫作不同论文数。

更新日期：2026-12-06。**唯一正式交付版本为 [`20261206-enriched`](./20261206-enriched/)，B 从[交接包 README](../handoff/20261206-member-b/README.md)开始。** 正式版本 `run_id=20261206-enriched`，其 manifest/lineage 中 `source_run_id=20261205-enhanced`；首轮冻结目录保持原样。补全没有改变原 177 条关系的顺序、ID、80 条候选或 30 条深读选择标记。

## 正式数据与 B 交接包

- `scholar.json`：陈露身份、ORCID、平台冲突及来源。
- `representative_papers.json`：四篇团队已确认作品及具体贡献。
- `citing_papers.json`：`data` 是目标 `paper_id` 到引用记录数组的映射。177 条发现关系全部保留；`candidate_selected=true` 共 80 条，`selected_for_deep_read=true` 共 30 条，按 LGESQL/StateNet/Schema-Guided/ShadowGNN 的 10/10/5/5 分配。
- `publication_records.json`：69 条部分发表候选，未声称完整或全部人工核验。
- `lineage.json`、`quality.json`、`metadata_changes.json`、`chronology_reviews.json`：父运行与输入哈希、补全前后质量、具体变化和有来源的日期核对。
- `coverage.json`、`review_queue.json`、`retrieval_log.json`、`http_events.json`、`source_snapshots.json`、`run_config.json`、`manifest.json`：统计、未知、来源响应、检索过程与运行条件。

交接包 `handoff/20261206-member-b` 保留正式版本的 run_id，含学者、代表作、30 条关系的 `reading_queue.json`、LGESQL 原深读顺序前 5 条的 `pilot_queue.json` 和 30 条待回传 `review_template.json`。pilot 是 30 条的子集，不额外分配 5 条。30 条关系按 `citing_id` 跨目标去重为 29 个论文记录 ID，不能写成 30 篇独立论文或独立团队。

B 将模板复制为 `review_results.json` 后填写，保留 `(target_paper_id, citing_id)` 联合主键和来源 run_id。同一引用论文对应不同代表作时仍保留不同关系。模板工作进度 `status=not_started`，`labels=null`、`check_status=null`，`include_in_main`、证据、原文、页码与 URL 均为 null；这不是负向或应排除判断。**B/C 尚未实际消费验收。**

根据正式版本的 [quality.json](./20261206-enriched/quality.json)：80 条候选的缺摘要数 33→6、缺全文链接数 2→0、时间顺序未知数 2→1；30 条深读对应为 14→2、0→0、1→0。PICARD 的官方 ACL 出版月 2021-11 晚于 LGESQL 的 2021-08，arXiv v1 提交时间另作支持；该核对只解决时间顺序。

`relation_status=database_confirmed` 仅表示引用图或显式参考文献关系确认；正文语义、引用者头衔、自引/共同作者关系仍由 B 核查。全文链接不等于下载成功，深读名额不等于已读篇数；C 分别统计关系、唯一论文记录和实际完成数量。

## 分页实验与运行审计

[`20261206-paged-experiment`](./20261206-paged-experiment/) 是 `run_role=experiment` 的离线冻结复现：0 次网络尝试、35 次缓存命中，状态为 `experiment_completed`。原真实分页运行另有 12 次网络尝试、27 次缓存命中，其中 OpenAlex 入引分页为 8 次请求。四篇取得的 OpenAlex 来源记录分别为 268/160/167/79 条，分页数为 3/2/2/1，均记录 `exhausted`；它表示本次平台响应范围取尽，不代表全网引用完整。

配置 [`chen_lu_paged.toml`](../configs/chen_lu_paged.toml) 将 OpenAlex 每目标发现上限设为 500，S2 仍取最多 20 条，合并后最终候选和深读额度仍为 80/30。[同快照发现深度对照](./20261206-discovery-depth-comparison.json)只改变 OpenAlex 前 20 条与完整已保存分页结果，其他来源响应固定：发现关系 177→682、数据库确认关系 168→671；候选 ID 更替 58、深读 ID 更替 22，候选更替至少含 1 处版本别名，2026 年候选 13→35。这反映发现深度和排序偏置，不能当作语义收益或自动替换正式阅读队列；交接接口拒绝实验 run。

[第二轮运行审计](./20261206-round2-audit.json)区分真实运行、离线冻结及补全探查。正式补全运行计 1 次网络尝试、2 次缓存命中，前期探查的 2 次网络尝试单独记录。真实分页与冻结版的 29 个成功操作响应 payload 一致；引用记录的 `retrieved_at` 存在毫秒级差异，来自实际响应时间与缓存写入时间，其余字段一致，不能称整个文件字节完全相同。原真实分页 manifest 的历史 status 原文保留，判断实验用途同时依据 `run_role=experiment`。

## 缓存与复现

[`http-cache-round2/`](./http-cache-round2/) 包含第二轮所需的 36 份公开成功响应，约 15.5 MB，不含 API key。使用已经安装的项目环境，在项目根目录离线复现到新目录：

```powershell
.venv\Scripts\python.exe -m scholar_a refine --source data/20261205-enhanced --config configs/chen_lu.toml --chronology configs/chronology_reviews.json --offline --cache-dir data/http-cache-round2 --output runs/replay-enriched
.venv\Scripts\python.exe -m scholar_a validate runs/replay-enriched
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu_paged.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache-round2 --output runs/replay-paged-experiment
.venv\Scripts\python.exe -m scholar_a handoff --source data/20261206-enriched --output handoff/member-b-reexport
```

每次换一个尚不存在的 `--output` 目录。来源接口失败没有成功缓存，回放可以记录 `offline_cache_miss` 并保留未知；不能补造成功响应或据此推断无引用。已有交接包可直接供 B 消费，无需重复导出。

## 首轮历史数据

`20261205-baseline`、`20261205-multisource` 是相同冻结来源的离线回放，`20261205-enhanced` 是联网加缓存运行。比较统计见 [`comparison.json`](./comparison.json)，共有响应哈希核对见 [`source_audit.json`](./source_audit.json)；不能把耗时当作同条件速度测评。`http-cache/` 保留首轮 29 份公开响应和原始抓取时间，首轮目录与报告继续作为历史证据。

```powershell
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache --output runs/replay-enhanced
.venv\Scripts\python.exe scripts/compare_runs.py --baseline data/20261205-baseline --multisource data/20261205-multisource --enhanced data/20261205-enhanced --output runs/comparison.json
```

本轮全套测试 226 项通过；工程测试不能替代 B/C 消费验收或正文语义评测。详见[首轮四篇比较报告](../docs/成员A首轮运行与四篇比较报告.md)、[第二轮推进与交接报告](../docs/成员A第二轮推进与交接报告.md)及[运行说明](../docs/运行与API配置说明.md)。元数据来自 OpenAlex、Semantic Scholar、ORCID 与 Crossref，来源和时间随记录保留；这些文件不包含全文核查结论。

## 交接前完善附表与实验

最新四项收尾另增加 [20261206-metadata-continuation](./20261206-metadata-continuation/)（43 次实际请求、原预算停止请求全部尝试、9 个 DOI 提案）与 [http-cache-continuation](./http-cache-continuation/)（42 份成功响应，472,474 字节）。离线回放不联网，三份主要结果的 `data` 相同，原 404 改记缓存缺失。正式来源只新增 [metadata_supplements.json](./20261206-enriched/metadata_supplements.json) 以支持自动导出，原核心文件不变。网页阅读入口、原有标识核查结果和 DOI 提案分别记录，不能混合计算已核实发表数。详见[四项收尾报告](../docs/成员A交接前四项收尾报告.md)。

最终验收见 [20261206-clean-environment-validation.json](./20261206-clean-environment-validation.json)（代码提交 `2b946d2`、无覆盖层、353 项测试通过）及 [20261206-closeout-validation.json](./20261206-closeout-validation.json)（原冻结文件、凭据扫描、文档链接和人工标签状态）。二者是工程/交付检查，不能当作引文语义质量评测。

- [20261206-candidate-quality-audit.json](./20261206-candidate-quality-audit.json)：文献类型、版本关联、日期和来源粒度审核；不修改正式候选。
- [20261206-prehandoff-metadata](./20261206-prehandoff-metadata/)：69 条发表候选逐条核查状态、6 条摘要缺口补查、原始响应与 API 预算停止记录。4 条取得来源摘要；元数据来源核对不等于独立人工金标准。
- [20261206-ranking-policy-comparison.json](./20261206-ranking-policy-comparison.json)：同一冻结池的三种排序规则比较，均保持实验 80/30，不形成额外阅读预算。
- [B 交接补充信息](../handoff/20261206-member-b/metadata_supplements.json)：只含现有深读关系的摘要补查和 DOI 纠正，用原交付 run_id 关联。
- [http-cache-prehandoff](./http-cache-prehandoff/)：81 份公开成功响应，约 4.1 MB；导出清单及哈希见补查目录 cache_export.json。未执行请求在离线回放中保留 cache miss。

本轮全文取得数和人工语义评测数没有因摘要、链接或工作表结构校验而增加。完整说明见[交接前完善报告](../docs/成员A交接前完善报告.md)。
