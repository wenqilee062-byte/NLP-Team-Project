# 成员 B 阅读交接包

完整背景与接续步骤见[成员A交接报告](../../docs/成员A交接报告.md)。本文和本目录用于具体读取；A 数据与工程已就绪，B 的实际核查及跨成员验收仍待开展。

新增[交接报告·正式数据与资料核查](../../docs/成员A交接报告.md#data)提供两条摘要缺口的机构阅读入口/相关预印本线索，以及发表候选的 9 个 DOI 附加定位入口。原正式队列和本目录 JSON 未更改；新附表另存，导出器不会自动合并。请按实际所读版本核查，预印本线索不代表正式版正文已取得。

来源 run_id：`20261206-enriched`。所有 JSON 都使用 schema_version `0.1` 与此 run_id；队列和模板的 created_at 是导出时间，来源文件保留原时间。本包只导出元数据，尚未完成 B 的正文阅读、引用意图或引用者头衔核验。

## 文件与首轮操作

- [scholar.json](scholar.json)：研究对象与身份来源。
- [representative_papers.json](representative_papers.json)：四篇代表作及来源元数据。
- [reading_queue.json](reading_queue.json)：全部 30 条已选深读关系，逐项保留来源 CitingPaper 与原顺序。
- [pilot_queue.json](pilot_queue.json)：LGESQL 原深读顺序中的前 5 条，是 30 条的子集，没有按正向评价挑选。
- [review_template.json](review_template.json)：30 条待核查工作表，尚未完成正式 B `evidence.json` schema 的映射与校验。请复制为 `review_results.json` 后填写，保留 Envelope 与原 ID，并更新 created_at；先完成 pilot 对应条目，再继续其余条目。
- [chronology_reviews.json](chronology_reviews.json)：保留来源 Envelope 的版本时间核验记录；仅支持时间先后判断，不是正文引用语义或正向评价证据。


本包只有一份阅读预算：LGESQL 10、StateNet 10、Schema-Guided 5、ShadowGNN 5，共 30 条关系。pilot 的 5 条计入 LGESQL 的 10 条，不额外增加；不同检索策略也不各读一份 30 条。每项配额以来源 manifest 的 per_target_deep_read_limits 为准。

## 状态、证据与回传约定

每条工作表记录的联合主键是 `(target_paper_id, citing_id)`。保留 paper_id、source_run_id 和全部 ID 的原值，不能只按题名连接，也不能把同一引用论文针对不同代表作的关系合并。回传必须来自本包的同一个 run_id。

工作表的 `paper_id` 是 A 原 `CitingPaper.paper_id`，标识来源引用论文记录。映射到正式 `evidence.json` 时，其中目标 `paper_id` 必须取工作表的 `target_paper_id`；`citing_id` 保留引用论文标识，不能把工作表的源引用论文 `paper_id` 当作目标论文 ID。`evidence_id` 目前为 null，仅在实际建立证据记录时分配，不能把未阅读条目伪装成已有证据。

模板的 status/full_text_status/chronology_status 和 citer_honors_review.status 初始均为 `not_started`；`check_status` 与 `labels` 均为 null，`unknown_reason` 为 `Not reviewed yet`。include_in_main、inclusion_reason、relation_verified、version、check_scope、author_overlap、context_summary 与所有证据/原文/页码/URL 均为 null。这表示“尚未判断”，不表示负向、无引用或应排除。暂不能取得全文时，请明确记录阻塞原因，不要将缺证据填为负面。

共同方案已确认的 `check_status` 枚举为：`verified`、`partial`、`full_text_unavailable`、`parse_failed`、`citation_not_located`、`budget_stopped`。未开始不是该枚举的一员，使用独立的 `status=not_started`，此时 `check_status=null`。`labels` 为可空多标签列表，已确认枚举为：`positive_appraisal`、`method_use`、`method_extension`、`resource_reuse`、`background`、`limitation`、`baseline_comparison`。用途未知时使用 `labels=null` 并填写 `unknown_reason`，不能用空列表暗示已经排除所有标签。核查状态、引用用途和主案例是否纳入分别记录。

正文核查应分别记录：是否确有该引用、引用上下文及用途、是否支持纳入主要案例。`quote` 填逐字原文，`context_summary` 概括上下文，`evidence` 说明证据支持的判断；`version` 与 `check_scope` 记录实际阅读版本和核查范围。`pdf_page` 从 1 开始，指 PDF 文件页序；`printed_page` 单独记录印刷页码，不能混用；`section`、`url` 提供其余定位。`include_in_main` 与 `inclusion_reason` 按共同方案已确认的纳入规则填写。已完成状态、标签和纳入结论必须由实际核查产生。

`database_confirmed` 仅指来源数据库报告了引用关系，不能等同于正文核实、正向评价或重要影响。abstract、sources、full_text_candidates 是来源元数据/访问线索，URL 未保证可取得正文；有 URL 不代表已下载或成功读取全文，不可直接当作引用原文证据。作者头衔核查另填 citer_honors_review，记录具体作者及独立可靠来源；论文引用语义与作者头衔不得互相替代证据。

## 时间顺序待核实

当前 30 条中有 0 条需要特别核对版本与发表时间。unknown、same_year_order_unknown 或 earlier 都不自动形成语义结论；年/月精度日期不能当精确日期。

- 当前队列没有标记为先后顺序不明或 earlier 的记录；仍应以正文与版本信息核查。

## 成员 C 统计提示

本包有 30 条引用关系，按来源 citing_id 跨目标去重为 29 个论文记录 ID；ID 去重仍不等于人工确认的全部版本归并，也不等于独立研究团队数。覆盖率须分别报告关系数、唯一论文数与实际完成阅读/可判定数量，并说明分母。pilot 是开发联调样例，不是独立测试集。

## 交接前新增的审核与使用工具

后续[交接报告·已完成工作](../../docs/成员A交接报告.md#completed)补充了自动重导、隔离复现和评测流程。正式来源中的附表已与本包一致，重新导出也会保留；读取器显示 `locator_doi` 及来源，历史联合键不变。[网页补查记录](../../data/20261206-metadata-continuation/web_source_checks.json)另提供两条缺摘要记录的阅读入口，其中地质工程论文仅取得出版商搜索索引线索，直接打开出版页失败；不能据此标记正文已读。

请同时阅读 [metadata_supplements.json](metadata_supplements.json)：其中原 `citing_id=doi:10.32473/flairs.36` 是历史关联键，原 DOI 对应整期；同一论文应使用补充记录里的单篇 DOI `10.32473/flairs.36.133072` 或已有 arXiv `2303.16252` 定位，规范参考文献不能沿用该错误 DOI。源队列与工作表联合主键继续保留，便于回查原始输出。

补充文件还有 2 条深读摘要补查记录，其中 1 条取得明确来源的仓储摘要，另 1 条仍缺失。补查不等于已获取正文。书籍 *Neural Approaches to Conversational Information Retrieval* 仍需定位实际章节和引用位置。

从仓库根目录执行 `.venv\Scripts\python.exe scripts/read_handoff.py --handoff handoff/20261206-member-b` 可检查本包并查看首批 5 条；工作表回传校验见[交接报告·读取与回传](../../docs/成员A交接报告.md#handoff)。完整审核及实验入口见[交接报告·已完成工作](../../docs/成员A交接报告.md#completed)。
