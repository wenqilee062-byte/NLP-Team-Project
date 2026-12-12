# 成员A交接报告

更新日期：2026-12-13。交接方为成员A，接收方为成员B、成员C；正式检索截止日仍为 **2026-12-05**。

**成员A的数据交付、工程和独立实验已完成，本轮已接续验收成员B/C归档产物，并补齐成员A课程报告正文。** 成员C分支已包含30条正文关系的运行与复核材料；成员A完成结构接收、元数据问题核对和评测复算检查。A的24例目前仍只有AI辅助标注，没有正式人工确认；C的公开意见与归档成绩另有3项参照差异，不能认定正式评分和最终验收已经全部完成。最新结论见[第十一节](#followup)，可供课程报告使用的成员A正文见[第十二节](#course-report)。

**新增拓展：LGESQL与ShadowGNN的小范围开源复用调查已完成首轮。** 保存2个官方资产、5条候选核查记录及38份原始响应；其中LGESQL有2个源码支持的复用实例，ShadowGNN本轮未证实直接代码复用。结果为AI辅助来源和静态代码核查，尚待成员C正式人工复核；不加入原30条评测分母。说明及交接见[第十三节](#open-source-reuse)。

本文统合原有20份成员A工作报告与操作说明，作为成员A工作的唯一综合报告。原始数据、代码、评测材料和历史验证记录继续保留；共同选题与全员分工仍分别见[共同实施方案](共同确认事项与推荐方案.md)和[仓库分工文件](../README.md)。

- 成员B读取与回传约定见[交接与回传](#handoff)；本轮归档结果的接收状态以[第十一节](#followup)为准。
- 成员C按[人工核验与评测](#evaluation)补交24例正式确认；应披露已看过AI建议的情况，不能补写成独立盲测。
- 运行与复现见[环境和命令](#reproduce)，实验结论见[实验结果](#experiments)，接续责任见[待完成工作](#next)。

<a id="scope"></a>

## 一、已确认的范围与职责

研究对象为上海交通大学陈露，方向为 Text-to-SQL 与对话。经确认，四篇代表作均纳入调查，每篇最多20条候选关系，深读额度合计30条：

- **LGESQL，ACL 2021**：行图增强的 Text-to-SQL 关系建模，作为开发与首次联调入口；目标 ID `doi:10.18653/v1/2021.acl-long.198`，深读10条。
- **StateNet，EMNLP 2018**：题名 *Towards Universal Dialogue State Tracking*，提供通用对话状态跟踪视角；目标 ID `doi:10.18653/v1/d18-1299`，深读10条。
- **Schema-Guided，AAAI 2020**：schema 引导与图注意力的多领域对话状态跟踪；目标 ID `doi:10.1609/aaai.v34i05.6250`，深读5条。
- **ShadowGNN，NAACL 2021**：图投影与跨域 schema 表示；目标 ID `doi:10.18653/v1/2021.naacl-main.441`，深读5条。

四篇是经确认的研究范围，不能表述为算法自动选出的最优组合。保留 Schema-Guided 与 ShadowGNN 是为了比较两个方向的引用形态，数量差异不能直接证明影响力差异。[前期试查](三位老师小范围试查报告.md)中的采用、扩展和背景案例是选题依据，不计入本批已读正文数或独立人工标签。目标论文模型本身不在本项目复现实验范围内。

成员A负责身份消歧、发表候选、代表作关联、后续引用检索、去重排序、元数据补全和数据接口；成员B负责正文、引用位置与语境、引用者身份和正式荣誉；成员C负责独立人工核验、结论与证据关联、覆盖统计、报告与展示。三名成员共同完成端到端验收，按里程碑推进，不另安排日历日期。

<a id="completed"></a>

## 二、成员A已完成的工作

1. **工程与接口**：Python 3.12、Pydantic、JSON Envelope、命令行、依赖锁、schema 导出及跨文件校验；实现缓存、限流、退避、超时、共享请求预算与凭据去敏。
2. **身份和代表作**：核对陈露的 ORCID、出版商机构线索及四篇锚点，保留 OpenAlex 混并冲突；形成69条部分发表候选及逐条来源状态。
3. **检索和筛选**：实现 OpenAlex 基线、Semantic Scholar 补充、固定题名/简称补查、数据库直接引用关系核验、有界分页、标识关联和可解释排序。题名搜索命中只作线索，不自动认定引用关系。
4. **正式交付**：形成177条发现关系、80条候选与30条深读关系，完成保留队列的补全，导出30条工作表及其中5条 pilot；提供读取、定位 DOI 和回传校验工具。
5. **资料与疑点核查**：核对文献类型、时间精度、版本和错误层级 DOI；完成集中补查、续查、9个 DOI 附加定位以及剩余摘要的有界核查。
6. **实验和复现**：完成三策略、发现深度、同池排序、固定快照重复、真实接口成本、等请求预算和作品族对照；提供新实验纯离线复算入口。
7. **评测准备**：准备24例参照、锁定18例开发集与6例留出集、冻结24项规则预测，生成不展示预测答案的成员C核验包；实现就绪检查、评分与错误输出，人工未完成时拒绝质量计分。
8. **开源复用拓展**：完成LGESQL、ShadowGNN官方资产关联、公开仓库快照、5条下游线索分级核查、4对源码文件比较和作者名单交集检查；材料独立于正式论文队列，详见[第十三节](#open-source-reuse)。

可追溯记录包括原始响应、来源与时间、查询参数、操作原因、去重与选择结果、失败、缓存和停止原因。默认单次运行上限为80次网络尝试、600秒，失败后最多重试3次；各补查与实验采用其各自已记录的更具体上限。重试计入网络次数，缓存命中不计入；网络次数与候选额度是不同计数。

文献借鉴落实为有限模块：PaSa 的多路发现与精筛分离、PaperPilot 的可追踪操作、SciRAG 的缺口触发思路分别用于检索、日志与有界补查。尚未实现摘要驱动模型改写、学习式重排、通用缺口规划或完整 DAG。PaperQA2、OpenScholar、STORM、SciCite、BibAgent、GROBID 的正文和报告环节由成员B/C后续落实。参考清单与分配见[共同方案第八节](共同确认事项与推荐方案.md#八文献借鉴与实施分配)，原论文成绩不能作为本项目成绩。

<a id="data"></a>

## 三、正式数据与核查结果

### 3.1 唯一正式版本

正式来源为 [data/20261206-enriched](../data/20261206-enriched/)，成员B入口为 [handoff/20261206-member-b](../handoff/20261206-member-b/README.md)。二者 `run_id=20261206-enriched`，父运行 `source_run_id=20261205-enhanced`。补全保留原177条关系的顺序、ID、候选与深读标记；其他检索实验不得自动替换正式队列或增加阅读额度。

正式发现池有 **177条目标—引用论文关系、168条数据库确认**，跨目标按 `citing_id` 去重为165个记录ID；入选 **80条关系，全部数据库确认，对应77个唯一记录ID**；深读 **30条关系，对应29个唯一记录ID**。逐目标发现/确认分别为 LGESQL 47/47、StateNet 47/41、Schema-Guided 44/41、ShadowGNN 39/39。

原始交接模板保持 **30条未开始、0条 verified**，以保留交付时状态；成员B/C后续运行与复核另存，不能再将模板状态解释为全项目尚未开始正文处理。关系数、来源记录ID数、作品族数和独立团队数不能互换；深读额度也不等于实际阅读数量。数据库引用边不提供正文引用用途、正面评价或荣誉核验结论。

### 3.2 身份与发表记录

采用 ORCID **0000-0001-8687-4806**，依据为 ORCID 作品 DOI 与出版商同一作者条目的姓名、SJTU 机构及 ORCID 关联。公开 ORCID 任职信息为空或不可用；Crossref 的 ORCID 关联也不等于已认证任职。OpenAlex 两个候选作者档案存在混并，保留冲突并以准确论文ID检索；Semantic Scholar 作者映射只在已核对锚点范围内使用，不能推广为整份档案可靠。

发表候选共69条，覆盖状态为 `partial`。按原有查询标识，50条取得出版元数据：6条有目标 ORCID、4条有目标作者本人 SJTU 机构线索、40条只有姓名匹配；另外19条在该查询口径下未取得出版记录。姓名相同不等于归属已确认，69条也不是完整发表列表。

[资料续查](../data/20261206-metadata-continuation/)使用43次实际请求、取得42份成功响应，完成此前14条预算停止的出版查询，其中13条成功、1个推导 DOI 返回404，另完成2条 DataCite 查询。404对应的 ACL 官方记录存在且未列 DOI，应使用 Anthology 入口，不能据此认定论文不存在。18条原先缺 DOI/ACL 入口的题名补查产生9个 DOI 提案，未迁移原ID、未加进上述50条旧标识统计。

最新[定位附表](../data/20261206-remaining-metadata-check/locator_supplements.json)以 Crossref、DataCite 的准确规范化题名与完整作者序列核对这9个提案，记为 `accepted_locator`。它们只是附加定位证据，不自动认证陈露身份或预印本与正式版正文等价；SciEval 原 Semantic Scholar 作者姓名差异保留。正式导出器不自动合并这份新附表，使用时应单独读取来源。

### 3.3 摘要、全文线索与未解决项

冻结主文件的摘要可用数为候选 **74/80**、深读 **28/30**；结合已保存的4条 DataCite 摘要补充，分别为 **78/80、29/30**。80条候选和30条深读都有全文链接线索，链接存在不表示下载或阅读成功。候选仍有1条时间先后未知，深读队列没有该警示；这也不替代正文核查。

仍未入库完整正式版摘要的两项：

- `10.1016/j.autcon.2026.107064`，LGESQL 深读：已找到相关 SSRN `10.2139/ssrn.5781602`，题名与6名作者集合相符、作者顺序不同，标记 `related_preprint_candidate`；直接页面读取失败，不能拿相关预印本替换正式版摘要或称正式版全文已取得。
- `10.1016/j.knosys.2024.112754`，Schema-Guided 非深读候选：Yonsei 官方成果页摘要可读，并记录 DOI 与2025-01-10日期；保存阅读入口和简要中文辅助概括，未写入完整 API 摘要字段。因此不能表述为该论文没有摘要。

[最后一次核查](../data/20261206-remaining-metadata-check/)实际执行5次 API 请求，全部成功；2次网页搜索、4次网页打开另外计数，其中打开成功1次、失败3次。没有新增可入库正式版 API 摘要，计数维持78/80与29/30。有限核查计划已完成，保留缺口与停止原因，不需要耗尽30请求/300秒上限才停止。

类型与版本审计见[机器可读审计](../data/20261206-candidate-quality-audit.json)：80条候选中27条日期不是日精度，15条有综述题名提示；30条深读中对应7条与11条。候选/深读有PDF形态链接的为71/26条，均不是下载成功率。类型提示不自动删除文献，不推断引用意图；完整逐条来源、JSON Pointer 和疑点保存在审计中。

<a id="handoff"></a>

## 四、成员B读取、核查与回传

### 4.1 文件与开始顺序

交接包提供 `scholar.json`、`representative_papers.json`、`reading_queue.json`、`pilot_queue.json`、`review_template.json`、`metadata_supplements.json` 和 `chronology_reviews.json`。成员B先读5条 LGESQL pilot，它们属于30条深读及 LGESQL 的10条额度，不额外增加预算。

在仓库根目录、已安装的环境中执行以下命令；无需密钥，不联网、不下载正文：

```powershell
.venv\Scripts\python.exe scripts/read_handoff.py --handoff handoff/20261206-member-b
.venv\Scripts\python.exe scripts/validate_review_results.py --handoff handoff/20261206-member-b --results handoff/20261206-member-b/review_template.json
```

读取应得到30条关系、29个引用论文ID、5条 pilot；原模板校验应为30条未开始、0条 verified。读取器提供题名、联合键、来源/全文候选URL、摘要补充以及 `locator_doi`、`locator_url`、`original_doi`、`corrected_doi`、`locator_doi_source`。这些URL是定位线索，工具未验证可访问性。程序调用可使用 [consumer.py](../src/scholar_a/consumer.py) 的 `read_handoff`、`handoff_summary`、`paper_locator`、`validate_review_results`。

在新目录复制模板后填写；目录已存在时更换名称：

```powershell
if (Test-Path -LiteralPath runs/member-b-working-01) { throw '请改用新的工作目录' }
New-Item -ItemType Directory -Path runs/member-b-working-01 -ErrorAction Stop
Copy-Item -LiteralPath handoff/20261206-member-b/review_template.json -Destination runs/member-b-working-01/review_results.json -ErrorAction Stop
.venv\Scripts\python.exe scripts/validate_review_results.py --handoff handoff/20261206-member-b --results runs/member-b-working-01/review_results.json
```

`runs/` 被 Git 忽略；成员B正式回传时应另行提交或共享带版本的结果文件，不能把本机填写视为成员A/C已收到。12月6日只完成结构消费试运行；12月13日已对成员C保存的规则与三组LLM档案完成结构接收，语义、人工确认与成绩复现边界见第十一节。

### 4.2 接口、标识与附表

统一 Envelope 为 `{schema_version, run_id, created_at, data}`，本批 `schema_version=0.1`。联合主键为 **`(target_paper_id, citing_id)`**；同一引用论文对不同目标的关系分别保留。不同运行不得混装，纠正 DOI 不得重写历史联合键。

**工作表的 `paper_id` 指引用论文源记录；映射到正式 `evidence.json` 时，目标 `paper_id` 必须取工作表的 `target_paper_id`。** `citing_id` 继续标识引用论文，多处引用通过不同证据ID区分。正式证据模型由成员B/C落实，当前工作表校验的 `formal_evidence_schema_validated=false`。

允许部分回传，但保留原 Envelope 的 `run_id`、条目 `source_run_id` 和全部ID，更新实际 `created_at`；不得增删未经约定的字段。校验器拒绝重复键、队列外关系与错误源ID；分别统计已回传、未返回、未开始和各核查状态。“30条都回传”不表示“30条都完成”。有效输入退出0，无效输入退出2。

既有 `metadata_supplements.json` 包含深读关系的摘要补充/缺口及 DOI 纠错，原摘要和附表摘要分别显示；`still_missing` 不计为已取得，`version_unspecified` 不当作精确修订版本。正式来源与交接包该文件字节相同，SHA-256 为 `94ff6d9e8bf1af30c27f6b52b064274bb058d2a3bd0fecd02f316c33b1578c13`。标准重导会校验运行、联合键、原纠错值和来源后自动携带，既有包无需重导。

### 4.3 必须处理的具体对象

- **错误层级 DOI**：StateNet 深读的 *Zero-Shot Generalizable End-to-End Task-Oriented Dialog System using Context Summarization and Domain Schema* 历史键为 `doi:10.32473/flairs.36`，该 DOI 实际对应整期。定位和规范参考文献使用单篇 **`10.32473/flairs.36.133072`** 或 arXiv `2303.16252`；工作表联合键保留原值。纠错不是正文直接引用已核查。
- **整书与章节**：*Neural Approaches to Conversational Information Retrieval* 的 `10.1007/978-3-031-23080-6` 对应整书，已有 arXiv `2201.05176` 摘要线索。成员B需确定实际章节、版本和引用位置。
- **时间与版本**：PICARD 正式出版月2021-11晚于 LGESQL 的2021-08；arXiv v1 时间作为另一版本对单独比较。年份默认01-01不能当真实日期，预印本时间不覆盖正式出版时间。保留 `chronology_check_required`，后续复核写入 `chronology_status`、`chronology_evidence`。

### 4.4 正文标签与证据要求

用途为多标签：`positive_appraisal`、`method_use`、`method_extension`、`resource_reuse`、`background`、`limitation`、`baseline_comparison`。仅作为基线、性能胜过某方法或来自名校，均不自动构成正向认可；同文采用与局限可以并存。

- 未开始：`status=not_started`，`check_status=null`、`labels=null`、`unknown_reason="Not reviewed yet"`，证据与结论字段保持 null。
- 核查状态：`verified`、`partial`、`full_text_unavailable`、`parse_failed`、`citation_not_located`、`budget_stopped`。标签不得重复，未知用 null 和非空原因，不能用空列表替代。工作表 `status` 只是辅助进度，除 `not_started` 外未规定正式枚举，不能与 `check_status` 混用。
- 正文不可得、解析失败或引用未定位时，标签必须为 null，记录真实失败原因，不纳入主结论；失败不等于负面评价。
- `verified` 必须有本次回传唯一的 `evidence_id`、真实 `quote`、`version`、`check_scope`、HTTP(S) `url`，以及从1开始的 `pdf_page` 或明确 `section`。印刷页码另记，不能替代PDF页序。
- `include_in_main=true` 还要求 `relation_verified=true`、状态为 `verified` 或 `partial`、已知标签、非空 `inclusion_reason` 和上述完整证据。部分核查必须说明结论范围与局限。
- `budget_stopped` 可保留停止前已取得的标签和证据，但不能直接纳入主结论；满足证据条件的局部结论应明确以 `partial` 或 `verified` 表示。

身份荣誉使用独立 `citer_honors_review`，与正文证据分开。严格知名学者清单为诺贝尔奖、图灵奖、院士及 ACL/IEEE/ACM/ISCA Fellow，记录官方授予组织和年份，区分当前头衔与发表当年头衔。共同署名不能写成某位学者个人评价；普通团队实际采用可单列，自引与作者重合单独统计。详细口径见[共同方案第六节](共同确认事项与推荐方案.md#六知名学者与高价值引用的认定口径)。结构通过不等于证据语义真实。

<a id="evaluation"></a>

## 五、成员C人工核验与成员A评分

### 5.1 已冻结状态

[冻结参照](../evaluation/member-a-reference-v1.json)共24例：身份3、直接引用8、去重/版本5、日期4、文献粒度4。经确认，**18例开发集＋6例留出集，由成员C主核验**；分组已锁定，24项规则预测在锁定后生成并冻结，真实人工标签仍为0，尚未计算质量指标。

留出6例仅包括直接引用4例、去重/版本1例、文献粒度1例；身份和日期没有留出案例。样本有目的选取，四篇目标是开发锚点，部分元数据已在开发时查看，不能称为全新独立盲测集。同一共享作品、身份或泄漏分组不能跨开发/留出集，留出标签不得用于调参。

成员C从[不含预测的人工核验包](../evaluation/member-a-human-review-v1/README.md)开始。包内24张案例卡、原始来源定位和待填文件受 manifest 绑定，保留整包不变；完成标签前不查看预测。规范工作目录为 [member-a-review-working-20261206](../evaluation/member-a-review-working-20261206/README.md)：

- `split-lock.json`、`predictions-baseline.json`、`freeze-record.json` 已冻结；本轮计分使用 `predictions-baseline.json`，不用仍为空白的 `predictions.json`。
- 原 `annotations.json` 保留24项 pending；成员C在副本填写，完成后另存 `annotations-reviewed-v1.json`。若由成员A协助转录，必须忠实录入并由成员C核对，不能替成员C生成标签。
- 当前 `readiness.json` 仅剩 `human_annotations_pending`，不是质量分数；安排成员C主核验不表示材料已接收或已核验。

### 5.2 人工填写与证据

保留完整24例、原 `case_id/task/question/objects` 与分组绑定。未开始为 `pending`，部分进行为 `in_progress`，二者 `human_reviewed=false`；实际完成后才写 `completed`、`human_reviewed=true`、真实复核者、带时区完成时间、严格标签对象与证据。不能删去难例或把未知当否定。

每项 `labels` 包含相同的 `task`，其余字段遵循闭合枚举：

- `identity`：`verdict=same_person/mixed_or_different/insufficient_evidence`；`profile_completeness=complete/partial/unknown`。身份一致不推出发表记录完整。
- `direct_relation`：`verdict=direct_reference/no_direct_reference/insufficient_evidence`。优先查所读版本的原始参考文献或引用位置，无法取得材料不等于没有引用。
- `deduplication`：分别填 `same_work_family=yes/no/unknown`、`same_relation=yes/no/unknown`。同一作品引用不同目标是不同关系。
- `date_order`：`order=later/same_or_later/earlier/insufficient_precision`，`version_pair=formal_publication/preprint_v1/specified_other/unknown`；记录 `citing_version_id/target_version_id/version_note` 和双方 `citing_precision/target_precision=day/month/year/unknown`。版本对未知时两个ID为 null、精度均 unknown、顺序为 insufficient_precision；禁止混用正式版和预印本日期。
- `publication_scope`：`scope=paper/chapter/book/proceedings/issue/other/insufficient_evidence`。综述题名不自动决定文献粒度或用途。

每条证据保存 `source_type`（`primary_record`、`primary_text` 或 `access_attempt`）、实际 `url` 或仓库相对 `file`、`locator`、`observation`、`rationale`、`accessed_at` 和 `supports_fields`。本地文件需 `file_sha256`，JSON可用 `json_pointer`；PDF等写页码/章节。文件路径不得是绝对路径、隐藏文件或包含 `..`，URL不得含登录凭据。每个评分子字段都必须有证据支持；访问失败只能证明实际访问受限，不能单独支撑确定标签。

人工应查主源。原始 `source_snapshots.json` 可作元数据来源；`system_current`、规范化 `scholar.json/citing_papers.json`、预测、模板与审计结论均不能当独立人工答案。未知也要记录实际查过的材料或失败过程。时间应为实际带时区时间，访问时间不得晚于复核完成时间，不得倒填。

### 5.3 评分及解释

已冻结基线只读参照与独立分组，不读人工标签，逐字段保存规则依据。身份细粒度状态或日期版本上下文不足时弃答；数据库关系只映射为待检验的直接引用预测；去重遇多出版社 DOI 冲突弃答；类型仅在结构化来源一致时判断。这些均不是 gold。

成员C完成后，成员A运行以下两步，使用尚不存在的输出文件：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py check --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-20261206/annotations-reviewed-v1.json --predictions evaluation/member-a-review-working-20261206/predictions-baseline.json --output runs/member-a-readiness-reviewed-01.json
.venv\Scripts\python.exe scripts/evaluate_member_a.py score --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-20261206/annotations-reviewed-v1.json --predictions evaluation/member-a-review-working-20261206/predictions-baseline.json --output runs/member-a-evaluation-reviewed-01.json
```

`check` 核对24例、来源哈希、证据、时间、标签与分组泄漏；结构有效可退出0但仍 `ready=false`。条件不足时 `score` 退出2，只给就绪状态，`quality_metrics_computed=false`，不会只对已填子集悄悄计分。日期预测与人工判断必须针对同一版本ID对。

计分按开发/留出、任务和子字段分别报告：人工已知项准确率、作出确定预测时的准确率及覆盖率、人工未知率、预测未知率、整数分母、混淆和错误案例。人工已知而预测弃答计为未判对；人工未知不充当负例，空分母为 null。人工未知上的确定预测单列，不能直接叫假阳性。没有混合任务总分，也不能据此推断全网召回率、排序质量、正文意图分类性能或普遍影响力。

<a id="experiments"></a>

## 六、成员A实验结果与结论边界

以下均是元数据检索、处理或成本实验，不是正文语义质量评测。实验队列与正式80/30队列分开，未产生新的正式深读额度。

### 6.1 三策略与发现深度

[首轮对照](../data/comparison.json)中 baseline/multisource/enhanced 分别发现80/159/177条关系，数据库确认79/158/168条。第二来源和固定题名/简称补查扩大了本次保存的发现池，最后仍选80/30。三策略的身份与发表阶段都可能使用多个来源，baseline 仅指后续引用发现方式。

首轮 baseline、multisource 为离线回放，enhanced 为9次网络尝试＋26次缓存命中；共同来源响应已核对，执行条件却不同，不能比较速度、货币费用或语义准确率。相同预算上限也不等于实际请求数相同。

[分页实验](../data/20261206-paged-experiment/)将 OpenAlex 每目标发现上限扩至500、每页100、最多5页；实际取得268/160/167/79条来源记录，用3/2/2/1页。`exhausted` 仅表示本次平台筛选范围取尽。实际运行12次网络尝试、27次缓存命中，其中8次为入引分页；冻结回放0网络、35缓存命中。

[同快照发现深度对照](../data/20261206-discovery-depth-comparison.json)固定其他响应，将 OpenAlex 前20条与完整保存分页结果比较：发现177→682、确认168→671；候选ID更替58、深读ID更替22，2026年候选13→35，更替至少含1处版本别名。这说明发现深度影响后续选择，不能称语义质量收益。正式导出器拒绝实验运行。

### 6.2 同池排序

[三种排序对照](../data/20261206-ranking-policy-comparison.json)固定682条关系，比较当前排序、去掉年份平局偏好、年份均衡三种规则，候选均80条、深读均30条。三者2026年候选为35/15/10，深读10/6/2；2025—2026年候选49/27/21。候选时间未知2/2/9，深读1/1/3；候选全文链接80/80/79。

相对当前排序，另外两种候选替换35/40条、深读替换5/9条。去年份平局偏好仍有年份覆盖约束，稳定题名/ID可能引入字母顺序偏向；年份均衡改变选取机制且按旧年优先，并非单项消融。机构/作者集合只是代理，不能当独立团队；三种规则均不按名望、用途或预期正面评价筛选。没有人工质量标签，不能宣称哪种更优，未据此调整正式队列。

### 6.3 固定快照重复实验

[受控实验](../data/20261206-controlled-experiments-v1/)使用同一29文件缓存、独立进程、禁用网络和 `.env`，3次预热后做18次测量（每策略6次，覆盖全部6种执行顺序）。三策略输出各次稳定，关系数仍80/159/177，确认79/158/168；共同输入响应一致。

baseline/multisource/enhanced 的进程墙钟中位数为 **3.916/4.197/4.283秒**，区间分别3.761—4.039、4.096—4.317、4.201—4.364秒；流水线中位数0.666/0.897/1.065秒。网络请求为0，每次缓存命中21/25/31，均有1个相同缺失。它衡量本地冻结快照处理，不代表在线性能。

Windows环境并非独占，末段约15秒与接口观测重叠，不作显著性或因果速度结论。另保留[首次预热导入失败](../data/20261206-controlled-experiments/)记录，失败发生在取数前，修复后重新开始有效实验，不将失败尝试混入18次测量。

### 6.4 真实接口成本

[接口观测](../data/20261206-api-cost-experiment/)从独立空缓存执行14个共享操作：4次 OpenAlex 入引、4次 Semantic Scholar 入引、6次 OpenAlex 搜索，全部成功，共 **12.886395秒**；同序回放0网络、14缓存命中，共 **0.174815秒**，响应哈希一致。缓存加速不能写成算法提速。

三策略归属的请求数为4/8/14，操作耗时之和为5.938540/8.602765/12.884541秒；它们共享操作，不能相加成26次，也不是三次端到端耗时。新快照 enhanced 为178条发现、169条确认，比旧快照多1条 StateNet 关系（`10.18653/v1/2021.nlp4convai-1.8`），属于来源变化，不能算算法更新收益。OpenAlex使用本地key，Semantic Scholar无key的这次成功不保证后续持续可用。

### 6.5 等实际请求预算与作品族

[等请求比较](../data/20261206-equal-request-experiment/)复用前述8个入引操作，新增4个 OpenAlex 第二页请求，比较“单源每目标40条”与“OpenAlex20＋Semantic Scholar20”；**两臂各归属8次实际请求**。单源/多源发现160/159、确认159/158，仍各选80/30。因此本次未见等请求数下的多源数量优势，旧79→158比较包含请求数增加的影响。

两臂全池原始联合键交集83，单源独有77、多源独有76；候选交集38、各独有42，深读交集10、各独有20。归属操作耗时10.510904/8.602765秒，不是端到端速度比较；第二页比第一页晚约482—491秒，虽来源总数未变且页间无重复，仍不是同时快照。

[作品族分析](../data/20261206-work-family-analysis/)以共享单一 arXiv 根标识、准确规范化题名、作者顺序和姓名核对、无多出版社 DOI 冲突等保守规则，确认5个关系配对涉及4个元数据支持的作品族。全池交集 **83→88**、单源/多源独有 **77/76→72/71**，并集236→231；候选与深读交集仍为38/10，两臂自身数量不变。4个作品族涉及 Adaptive Retrieval-Augmented、Enhancing DST with LLM-Based User Agents、Common Ground Tracking、Evaluating NL2SQL via SQL2NL；具体版本与来源见映射文件。

该分析只核对这5个配对，不代表所有别名已穷尽；同一作品对不同目标保留不同关系，作品族相同不保证版本参考文献或引用语义相同。结果属于事后探索，未更改正式队列、冻结预测或人工标签。全池 Jaccard 35.17%→38.10%只表示重合程度，不是准确率。

等预算比较涉及12个唯一操作；接口观测加新增第二页共 **18次实际请求**，不能重复累计共享操作。以上实验均无LLM调用，模型调用数/token为0；平台货币费用与实际配额扣费未观测，不能写成总费用0。

### 6.6 新实验离线复算

[离线复算证明](../data/20261206-offline-experiment-replay/)校验49项依赖和18个逻辑响应，无需密钥或 `.git`，不加载 `.env`，禁用网络与DNS。三策略和两臂重新处理后的规范化内容、顺序、状态与选择标记均一致；实际 **0次网络、44次缓存读取、14.527850秒**。历史18次在线请求及耗时另列，不能把本次离线处理时间当在线成本。

<a id="reproduce"></a>

## 七、环境、配置与复现命令

### 7.1 安装与本地凭据

以下命令在仓库根目录执行。验收使用 Python **3.12.7**，项目兼容范围 `>=3.12,<3.13`。已有环境可跳过；首次安装需要网络：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m pip install --no-deps -e .
.venv\Scripts\python.exe -m scholar_a --help
```

`requirements.lock` 已包含 pytest，测试命令为 `.venv\Scripts\python.exe -m pytest -q`。也可用 `uv venv --python 3.12.7 .venv`、`uv pip sync --python .venv requirements.lock`、`uv pip install --python .venv --no-deps -e .`；当前没有 `uv.lock`。macOS/Linux使用 `.venv/bin/python` 代替解释器路径。

本机已有 `.env` 时直接编辑；没有时从 [.env.example](../.env.example) 复制，填写 `OPENALEX_API_KEY`、`SEMANTIC_SCHOLAR_API_KEY` 和按需 `SCHOLAR_HTTP_PROXY`。不要提交、打印或写入报告。进程中已有的同名环境变量优先于 `.env`，包括空值；文件按字面读取，不执行命令或变量展开。`run/refine` 按配置定位项目根目录加载，`handoff` 不加载凭据。

OpenAlex已在本地配置；Semantic Scholar仍未配置。申请入口分别为 [OpenAlex官方认证说明](https://help.openalex.org/api/authentication/)和 [Semantic Scholar官方API页面](https://www.semanticscholar.org/product/api)，实际权限与限流以账户和请求结果为准。成员B/C可直接使用公开冻结数据，无需等待密钥。

### 7.2 正式数据与历史运行复现

所有输出使用尚不存在的新目录或文件，不覆盖冻结产物。下列命令均使用已保存数据或缓存；历史运行失败未必有成功缓存，回放时 `offline_cache_miss` 应如实保留：

```powershell
# 首轮 enhanced 回放；baseline / multisource 可替换 --strategy，另换输出目录
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache --output runs/replay-enhanced-01
# 正式补全阶段回放；该命令不等于自动合并后续全部附表
.venv\Scripts\python.exe -m scholar_a refine --source data/20261205-enhanced --config configs/chen_lu.toml --chronology configs/chronology_reviews.json --offline --cache-dir data/http-cache-round2 --output runs/replay-enriched-01
.venv\Scripts\python.exe -m scholar_a validate runs/replay-enriched-01
# 从现有正式来源重导，自动携带既有摘要/DOI纠错附表
.venv\Scripts\python.exe -m scholar_a handoff --source data/20261206-enriched --output runs/member-b-reexport-01
# 分页实验与发现深度、排序对照
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu_paged.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache-round2 --output runs/replay-paged-01
.venv\Scripts\python.exe scripts/compare_discovery_depth.py --run-dir data/20261206-paged-experiment --output runs/discovery-depth-01.json
.venv\Scripts\python.exe scripts/compare_ranking_policies.py --run-dir data/20261206-paged-experiment --output runs/ranking-policies-01.json
```

重新联网检索可使用 `run --config configs/chen_lu.toml --mode pilot/full --strategy baseline/multisource/enhanced --output <新目录>`，实际选择一个 mode 和 strategy，省略 `--offline`，按需指定 `--max-requests/--max-seconds`。新来源响应会变化，应另存运行，不覆盖正式快照；调整正式范围、身份或阅读预算需三名成员同步确认。运行正常退出仍可能包含已记录的部分失败，需同时查看 `manifest.status`、`coverage/review_queue` 及请求日志；`ready_for_metadata_handoff` 只表示元数据可交接。

### 7.3 补查与新实验复算

```powershell
.venv\Scripts\python.exe scripts/check_publication_metadata.py --source data/20261206-enriched --output runs/replay-prehandoff-01 --cache-dir data/http-cache-prehandoff --offline
.venv\Scripts\python.exe scripts/continue_publication_metadata.py --source data/20261206-enriched --previous data/20261206-prehandoff-metadata --output runs/replay-continuation-01 --cache-dir data/http-cache-continuation --offline
.venv\Scripts\python.exe scripts/resolve_remaining_metadata.py --offline --cache-dir data/20261206-remaining-metadata-check/http-cache --output runs/replay-remaining-01
.venv\Scripts\python.exe scripts/analyze_work_families.py --output runs/work-families-01
.venv\Scripts\python.exe scripts/replay_member_a_experiments.py --output runs/experiment-replay-01
.venv\Scripts\python.exe scripts/benchmark_member_a.py --output runs/controlled-benchmark-01 --work-dir runs/controlled-benchmark-work-01
```

新接口成本和等预算采集入口为 `scripts/measure_member_a_api_cost.py`、`scripts/compare_equal_request_budget.py`；它们用于新的联网观测，不是离线回放入口。重现已报告结果应使用上面的 `replay_member_a_experiments.py`，无需再次访问服务。首次类型审计脚本中的旧报告输出名是历史生成记录；如需重新生成分析，应把 `--report-output` 指向新的本地路径，不能恢复一套重复的成员A报告。

<a id="verification"></a>

## 八、验证记录与历史追溯

12月6日的成员A代码在既有环境中 **431项测试通过**，其中当轮新增42项覆盖作品族、离线复算与剩余元数据核查；记录见 [independent-closeout-validation.json](../data/20261206-independent-closeout-validation.json)。该轮核对357份既有数据/交接/评测JSON字节未变，文档链接与凭据扫描通过。12月13日的团队版本验收另见第十一节，测试通过不等于人工语义验证。

此前核心代码提交 `2b946d298ae2a16281255f21513555518cfdd99f` 在全新隔离环境 **353项测试通过**，17个锁定依赖一致、360个快照文件未改写；三类缓存回放均0网络，命中3/81/42。见[环境验收](../data/20261206-clean-environment-validation.json)与[交付检查](../data/20261206-closeout-validation.json)。随后新增工具的431项是当前环境验证，不能说这些新工具已经全部重做全新环境验收。依赖锁没有包文件哈希，构建依赖还有范围约束，不承诺永久逐字节可重复构建。

重现旧核心隔离验收需要 Git、uv、Python 3.12.7，只有依赖安装阶段联网：

```powershell
.venv\Scripts\python.exe scripts/verify_clean_environment.py --ref 2b946d298ae2a16281255f21513555518cfdd99f --output runs/member-a-acceptance-01 --python 3.12.7 --full-tests
```

本次文档归并不修改原始数据、冻结分组、预测或核验包。历史 JSON 中出现的旧报告路径与文件哈希描述当时的 Git 快照，继续原样保留；旧文档可在归并前提交 `3188620f04218fb39188892be4de20479c178f1b` 查阅，不再作为当前阅读入口。尤其 [evaluation-experiment-validation.json](../data/20261206-evaluation-experiment-validation.json) 是新实验离线复算的固定信任锚，不能为改文档链接而重写。当前导航统一指向本文。

12月6日归并验收检查33份Markdown的282处本地链接，无失效链接；383份既有JSON字节未变，49项复算依赖、28项核验包文件和8项冻结评测文件的哈希均通过。交接包读取及空模板校验通过，仍为30/29/5和30条未开始。该次仅调整文档，未重跑全套代码测试；上面的431项是此前代码验证结果。

<a id="next"></a>

## 九、待完成工作与交接验收

- **成员B主责，成员A配合**：原队列30条的运行档案已在成员C分支保存并通过结构接收；继续处理E13/N08等语义与版本问题，使用E14纠错定位，并审阅成员C对成员B模块的升级。原始运行与修订分开保存。
- **成员C主责，成员A配合**：独立完成24例真实人工标注；成员A检查证据、时间和分组后评分，输出分任务误差、未知率和局限。不得让成员A已有辅助结论代替成员C的独立标签。
- **成员B/C主责**：分支已实现正式证据模型与LLM运行，须在最终采纳时统一实际 `provider/model_id`、费用/token预算和解析配置，补齐人工确认版本并修订实验口径。原A工作表与正式B证据模型继续区分。
- **成员C统筹，三名成员配合**：统一关系数、唯一记录数、实际已读数、可判定数及未知原因；保留未深读候选作覆盖分母，完成真实 A→B→C 运行、原文回查、设计报告、证据表、演示与最终提交检查。
- **成员A后续责任**：接收标签后计分及误差分析、接口联调、修复真实来源/身份/版本冲突，补充方法、运行条件、局限和成员贡献说明；必要时针对已定位缺口有界补查，保留原值、修正理由和新版本。

上述事项须分别验收：成员B/C已有真实消费及全链路归档产物，成员A本轮已通过结构接收；A24正式人工标签与C成绩的参照版本仍待补齐。因此可以说明接口已接通，不能将其等同于全部质量评测及课程终审完成。无需等 Semantic Scholar Key 才推进。

摘要驱动查询、学习式重排、通用规划、完整 DAG 和开源生态影响属于可选扩展，不是本次交接门槛。发生关键身份冲突、代表作或预算变更、正式ID迁移、账号登录/验证码等事项时，由相关成员携带候选、证据和影响共同处理；既有范围内的例行实现、重试和保留未知继续推进。

AI已参与资料发现与辅助核查、代码、测试和文档整理，真实接口响应与日志另行保存。三名成员应如实说明并复核各自贡献，不能把AI辅助核查写成已经完成的独立人工阅读。

<a id="artifacts"></a>

## 十、保留材料索引

- 共同前提：[老师信息](三位老师信息.md)、[前期试查](三位老师小范围试查报告.md)、[共同方案与参考文献](共同确认事项与推荐方案.md)、[团队分工](../README.md)。
- 正式交付：[正式数据](../data/20261206-enriched/)、[成员B交接包](../handoff/20261206-member-b/README.md)、[数据目录索引](../data/README.md)。
- 来源与补查：[首轮响应](../data/http-cache/)、[第二轮响应](../data/http-cache-round2/)、[集中资料核查](../data/20261206-prehandoff-metadata/)、[续查](../data/20261206-metadata-continuation/)、[剩余资料核查](../data/20261206-remaining-metadata-check/)。
- 评测：[冻结参照](../evaluation/member-a-reference-v1.json)、[成员C材料包](../evaluation/member-a-human-review-v1/README.md)、[规范工作目录](../evaluation/member-a-review-working-20261206/README.md)、[评测程序](../scripts/evaluate_member_a.py)。
- 实验：[历史策略对照](../data/comparison.json)、[分页与发现深度](../data/20261206-discovery-depth-comparison.json)、[排序对照](../data/20261206-ranking-policy-comparison.json)、[重复实验](../data/20261206-controlled-experiments-v1/)、[接口成本](../data/20261206-api-cost-experiment/)、[等请求比较](../data/20261206-equal-request-experiment/)、[作品族](../data/20261206-work-family-analysis/)、[离线复算](../data/20261206-offline-experiment-replay/)。

以上数据和材料是本文各项结论的依据，不另构成一套成员A进展报告。后续状态、结论及交接要求统一更新本文，并保留对应原始证据版本。

<a id="followup"></a>

## 十一、2026-12-13接续验收与尚待补齐的输入

### 11.1 验收范围和分支

本轮从成员A最后交付 `b0ed262` 接续，主分支基准为成员B提交 `d2f058c`，被验收的成员C分支固定为 `64cdfbb59941740202a316ca29f8451fc51e85ad`。验收在独立目录进行，不改原始队列、分组、预测或标注，不新增正式深读额度。学术接口和模型调用均为0；测试环境安装依赖的联网单独于研究取证。

成员C交付保留在[固定提交](https://github.com/wenqilee062-byte/NLP-Team-Project/tree/64cdfbb59941740202a316ca29f8451fc51e85ad)；本轮成员A结论及验收材料保存于 [20261213-member-a-followup](../data/20261213-member-a-followup/)。成员C分支的结构交付可以接收，但评测参照与正式人工确认尚未闭合，本轮不将其直接合并为已终审的主分支成果。

### 11.2 成员A元数据反馈已处理到什么程度

详细证据、文件哈希和责任见[元数据核对记录](../data/20261213-member-a-followup/metadata-review.json)。

- **E14整期标识：已提供可用映射。** 原 `doi:10.32473/flairs.36` 对应整期，A此前附表已经给出单篇 `10.32473/flairs.36.133072`。成员B/C按修正DOI定位并写规范参考文献，历史联合键继续保留；不再把“等待A开发映射”列作阻塞。
- **E13整书：已补到具体章节，语义歧义保留。** 现有PDF定位到第6章 *Conversational QA over Knowledge Bases*、6.4.1 *Contextual Question Rewriting*，PDF第88—89页。正文、图注中的 Ren 2018a/2018b 与不同任务发生交叉，不能由整书引用边直接推出采用StateNet。书籍记录保留，章节/页码作附加定位，成员B/C继续限定所能支持的正文结论。
- **1988年同名误召回：追加排除依据，不污染正式队列。** 原件讨论交通路由 StateGEN/StateNET，与2018年对话StateNet无关。A冻结记录本来为 `needs_verification`，未入80条候选或30条深读；保留177条历史发现池及新纠错证据，不追改历史统计，也不包装成正式队列中发现一条错误正例。
- **N08：版本问题尚未解决。** 当前归档PDF第18页表6和全文无法复现旧索引中的ShadowGNN线索，尚缺可按哈希对照的完整旧版PDF。只能记录旧索引线索与当前PDF不一致，不能宣称已完成两版全文比对；C文本意见中的背景标签与JSON的未知状态也未统一，应继续保留用途未决。

### 11.3 A24：技术检查通过，真实人工计分未就绪

使用C的 `annotations-ai-reviewed-1209.json`、原24项预测与冻结参照实际执行 `check` 和 `score`。在消除检出换行影响后，**check退出0，score退出2，唯一阻塞为 `human_annotations_pending`**。这表示标注结构可接收，拒绝生成正式分数的行为符合预期。见[接收摘要](../data/20261213-member-a-followup/a24/annotation-acceptance.json)。

24例均为 `in_progress`、`human_reviewed=false`，复核者和完成时间为空。已有78条证据、58个保存的来源文件，逐字段支持、文件哈希及JSON定位检查通过；19项冻结绑定的Git原始字节与成员A上次交付一致。证据条数不等于78次独立人工阅读，访问失败也不能支持确定标签。

目前尚不能确定成员C是否已亲自完成这24例，因此继续按待正式确认处理。成员C真实核验后另交 `annotations-reviewed-v1.json`，如实填写复核者、实际完成时间、标签和逐字段证据；不得只把AI稿批量改为 `human_reviewed=true`，也不得倒填时间。若已接触AI建议或系统预测，应披露其对独立性的影响。成员A收到该文件后再执行第五节评分，不先填精确率、召回率或收益。

### 11.4 B/C结构接收通过，归档成绩参照不一致

[实际验收摘要](../data/20261213-member-a-followup/bc-acceptance/summary.json)保留8条执行记录。规则基线及3组LLM档案均通过 `scholar_b validate`，每组30条关系；过程记录分别117步和131步，仍对应原30条、29个引用论文ID。交付包检查通过，3组公开意见复算命令均成功。上述结果确认可读取、可关联及来源检查通过，不自动证明模型语义或人工确认真实。

**公开意见不能重现归档人工成绩。** [逐例差异](../data/20261213-member-a-followup/bc-acceptance/reference-differences.json)显示：

- E02：公开意见缺少归档人工参照中的 `positive_appraisal`。
- N01：公开意见为 `background` 且不纳入主结论；归档参照另有正面评价且纳入。
- N08：公开意见为未知，归档参照为 `background`。

三组模型的预测与归档一致，变化来自参照。公开意见下Qwen的主结论F1为1.0，归档为0.8889；DeepSeek v2对应0.8571与0.75。**这些变化不是模型提升，不替换原成绩，也不作为成员A的成绩。** 原30条与S01/X01分开，两个追加项不进入这组评分分母。

成员C报告称人工记录已在本地保存，但对应确认导出没有随Git共享。成员C需交付实际人工确认记录，或带确认信息且与归档30条标签一致的正式参照，解释上述3项差异；成员A再按固定版本复算。仅复制标签数值不能补足确认依据，结构检查通过也不能代替此步骤。

当前LLM提示含已开发案例的约束与特定追查线索，现有30条对照不能直接称独立盲测或任意对象泛化。报告中的154.28秒、366.64秒来自成功模型响应累计时间，未包括限速等待等全部环节，不能写成端到端总耗时或据此断言端到端提速。成员A保留这些方法边界供成员B/C修订终稿。

### 11.5 换行兼容修复和复现

C分支的 `.gitattributes` 覆盖了A原有规则。在本机 `core.autocrlf=true` 下，冻结参照检出后哈希改变，最初 `check/score` 均因绑定不符退出2；Git保存的原始数据没有变化。

已验证最小修复：合并A的JSON字节与源码LF规则、C的证据原字节规则，在独立验证目录恢复Git原始字节。检查539个文件，其中182个差异均仅为换行；修复后全部与Git blob一致。主分支保留合并后的规则，给C分支的[兼容补丁](../data/20261213-member-a-followup/checkout-attributes.patch)与[前后校验](../data/20261213-member-a-followup/checkout-integrity.json)一并保存。不要通过改写冻结文件中的预期哈希来绕过失败。

在检出C固定提交的独立工作副本中，可先执行 `git apply --check` 检查补丁，再应用。规则修改后需要重新按正确属性检出相关文件；已有工作目录若含未提交编辑，应保留编辑并使用新工作副本，不能直接覆盖。原A来源、预测、分组及人工模板继续保持冻结。

在Python 3.12.7的新验证环境安装 `requirements-c.lock` 共20个固定版本依赖后，对C固定提交加上述换行兼容修复运行全仓测试：**479项通过，5项PyMuPDF/SWIG弃用警告，pytest耗时92.87秒**。进程总墙钟96.364秒单独记录。测试期间清除接口密钥环境变量，屏蔽外部socket连接，仅允许本地回环供服务测试；没有本机 `.env`。见[执行记录](../data/20261213-member-a-followup/test-execution.json)、[测试输出](../data/20261213-member-a-followup/pytest-output.txt)与[机器结果](../data/20261213-member-a-followup/pytest-results.xml)。这不是不带修复的原C检出验收，也不是新的模型性能测量。

### 11.6 本轮完成与后续责任

成员A已完成归档产物接收、A24技术检查、3项评测参照差异定位、4项元数据反馈核对、换行修复验证和自身报告正文。正式计分在输入补齐后继续：成员C提交24例正式人工确认及30条正文评测对应参照；成员B/C核对N08和E13的语义/版本边界；成员A执行正式评分与复算，全员再审阅合并及定稿。账号密钥不是上述接续的前提。此后经确认新增的开源复用拓展单独见第十三节，不受上述人工评测输入阻塞。

<a id="course-report"></a>

## 十二、课程设计报告可用正文：成员A部分

以下内容说明成员A已完成的方法、结果与贡献，可由成员C按最终报告篇幅整合。具体姓名、学号在全员终稿中填写；不把成员B/C的模型运行或人工阅读归入成员A独立成果。

### 12.1 数据接入与检索方法

本项目以上海交通大学陈露为调查对象，选取LGESQL、StateNet、Schema-Guided与ShadowGNN四篇代表作，覆盖Text-to-SQL与对话状态跟踪。成员A负责从目标身份到后续引用候选的结构化数据链路，使成员B能够进入引用者正文、成员C能够回查报告结论。检索方向限定为“谁引用了目标论文”，不将目标论文自身的参考文献误作后续影响。代表作范围由项目共同确认，程序保存贡献和入选依据，不将固定配置名单表述为自动最优选择。

身份核验结合学校与个人主页、ORCID作品记录和出版商同一作者条目的姓名、机构及标识。由于OpenAlex作者档案存在混并，系统保留来源冲突，并以准确论文标识开展引用检索，避免从姓名或单一作者ID推断全部发表归属。正式采用的ORCID为0000-0001-8687-4806，但公开作品记录的对应不等于任职认证或发表列表完整。

检索采用OpenAlex入向引用边为基线，增加Semantic Scholar交叉来源，并以固定题名和简称进行补查。搜索命中只作为发现线索，需另行核验对目标作的引用关系。来源响应保留时间、参数、查询原因及状态；去重以显式标识和可核对的版本关联为依据，同一作品引用不同目标时保留不同关系。候选选择采用数据库关系、年份覆盖、作者或机构集合代理及全文链接等可解释条件，不按预期正面评价挑选结果。

工程实现使用Python 3.12、Pydantic与JSON Envelope，提供命令行、格式及跨文件校验、缓存、限流、重试、超时和共享请求预算。正式调查每篇最多20条候选、合计80条，深读按10/10/5/5分配、合计30条；首批5条LGESQL属于原额度。缺失、失败、未选记录和停止原因均保留，以便最终报告说明覆盖范围和未解决事项。

### 12.2 数据结果与交接

截至2026年12月5日的正式快照包含177条目标—引用论文关系，其中168条获得数据库关系支持；最终80条入选关系均有数据库依据，跨目标对应77个引用论文记录ID。30条深读关系对应29个记录ID，作为成员B唯一正式阅读队列。发表候选为69条部分覆盖记录，不能称完整发表史或全部已独立人工确认。

元数据补全与附表使摘要可用数达到候选78/80、深读29/30，全部入选和深读关系均具有全文访问线索；这些数字不代表全文下载或阅读成功。针对整期DOI错指单篇、整书与章节粒度以及粗日期精度，成员A另存纠错来源和定位附表，不覆盖冻结ID。B的回传通过目标ID与引用ID联合关联，正确文献定位与历史数据键分别保留，减少修正标识对后续证据关联的影响。

### 12.3 对照实验及主要观察

三策略历史快照的数据库确认关系数为79、158、168，说明第二来源与受核验约束的题名补查扩大了本批发现池，但实际请求数不同，不能直接归因为算法效率或质量提升。为控制接口次数，成员A另比较各8次实际请求的单源深查与多源组合，确认关系分别为159与158，未观察到等请求数下的多源数量优势。进一步按作品族核对5个跨来源关系配对后，共同关系由83调整为88，说明来源ID差异不能直接视为独立新论文。

扩大OpenAlex发现深度后，发现池由177增至682条，数据库确认由168增至671条，但最终候选和深读额度不变，分别有58个与22个ID发生更替。同池排序对照也显著改变年份分布与未知项比例。因此，发现深度、年份偏好和版本归并会影响最终阅读集合，应在报告中披露，并用正文证据评估其实际价值，不能只凭候选数量断言影响力或检索质量提升。

成员A另完成固定快照的18次重复测量、14次共享接口操作及其缓存回放，并追加4次请求形成等预算对照；共享操作不重复累计。工程记录将实际接口请求、缓存读取、本地处理与模型调用分开，避免把缓存加速解释为算法速度优势。新实验可使用冻结响应离线复算，输出与已保存结果一致。

### 12.4 接续验收、局限与成员贡献

交接后，成员A对成员B/C保存的规则基线及三组模型结果完成30条关系的结构接收，并核对元数据争议、原始来源和评测输入。独立检出验证发现换行规则会破坏冻结数据的字节哈希，已形成兼容修复；公开核验意见与归档成绩的3项标签差异也已逐例记录，等待正式确认版本后复算。上述验收确认了接口连通与可追溯性，不替代正文语义证明。

成员A预先锁定24例评测的18例开发集与6例留出集，并在接收人工标签前冻结预测。当前收到的是含78条证据的AI辅助标注，24例尚无正式人工复核者与完成时间，因此只报告技术就绪状态，不计算准确率、召回率或宣称质量收益。发表记录部分覆盖、全文访问受限、版本歧义及小样本选择均限制结论范围；元数据关系与真正采用、扩展、赞誉应由正文证据分别判断。

成员A的主要贡献包括身份消歧与代表作关联、多来源后续引用检索、去重排序、元数据补全、结构化交接、来源追踪、受控对照和离线复现、评测准备及接续验收。AI用于辅助资料定位、代码、测试、问题排查和文档整理；原始响应、程序输出、AI建议与正式人工确认分开保存。成员A对方法及统计口径负责，成员B/C对其实际阅读、语义核验和最终纳入结论分别负责。

### 12.5 可选拓展：开源实现的后续复用

成员A进一步对LGESQL与ShadowGNN开展有界的公开代码影响调查。以论文指向的官方仓库为起点，保存固定提交、仓库指标、README和关键源码，对5条后续线索分别判断代码复用、方法采用、资料收录和同名误匹配。MetaSQL的LGESQL编码器文件与上游4907字节完全一致，且其项目明确声明改造LGESQL代码；S²SQL在承接LGESQL编码器的基础上增加关系约束损失，并在模型入口使用该损失。两篇后续论文的公开作者名单与LGESQL无姓名重合，但没有据此推断完全独立的合作网络。

ShadowGNN本轮仅核实资料收录线索，另排除图采样算法的同名误匹配，未证实直接代码复用。上述差异受到检索范围、代码公开程度和可访问证据影响，不能用于断言两篇论文总体影响力高低。调查未运行目标或下游模型，不报告性能复现或产业部署收益；Star/Fork仅为关注和派生线索。全部结论保留来源与未决项，作为论文级影响分析的补充，待成员C复核后纳入终稿。

<a id="open-source-reuse"></a>

## 十三、LGESQL与ShadowGNN开源复用小范围调查

### 13.1 研究对象是什么

LGESQL与ShadowGNN都是陈露参与的2021年Text-to-SQL论文及配套方法。Text-to-SQL的意思是把自然语言问题转换为数据库查询，例如把“销售额最高的三个产品是什么”转换成数据库可以执行的SQL。

- **LGESQL（ACL 2021）**：把问题中的词、数据库表和字段组织成关系图，并进一步建模关系之间的连接，帮助生成复杂查询。通俗地说，它侧重理清“问题里的词对应哪个字段、哪些表需要关联”。[论文](https://aclanthology.org/2021.acl-long.198/)
- **ShadowGNN（NAACL 2021）**：同时利用抽象结构和具体语义，淡化具体表名、字段名对模型的束缚，增强对未见过数据库的适应能力。通俗地说，它希望换一个数据库后仍能理解问题与表结构的对应关系。[论文](https://aclanthology.org/2021.naacl-main.441/)

本项目追踪这些研究后来被谁引用、采用及复用代码，不训练或复现上述Text-to-SQL模型。开源复用拓展回答的是“后来有没有项目沿用其实现、具体沿用了什么”，与仅统计论文被引次数不同。

### 13.2 调查范围、来源与证据等级

采集日期为**2026-12-13，Australia/Perth**，与正式论文检索截止日2026-12-05分开。经确认，本轮只调查LGESQL和ShadowGNN；集中保存6个仓库、2个官方资产和5条不同类别的后续线索。主采集36次HTTP请求全部成功；论文旧仓库链接补查另有2次请求，分别为301重定向和200响应，共38份原始响应。这个数字只统计归档采集器，**不包含此前Web搜索与并行只读发现请求**。未调用项目模型API或付费接口。

证据保存在[独立数据目录](../data/20261213-open-source-reuse/)，包括[仓库指标与固定提交](../data/20261213-open-source-reuse/repositories.json)、[逐项结论](../data/20261213-open-source-reuse/findings.json)、[CSV表](../data/20261213-open-source-reuse/findings.csv)、[源码对比及作者名单](../data/20261213-open-source-reuse/file-comparisons.json)、[发现过程与停止规则](../data/20261213-open-source-reuse/discovery-log.json)。每个来源保存URL、请求时间、响应状态、原始字节和SHA256；源码链接固定到提交，不依赖未来可能改变的main分支。

本轮按以下依据判断，不用单一关键词自动定类：代码复用需要项目说明和可核验源码；论文明确采用组件但没有代码时只记方法采用；资源清单只记收录；同名不同任务排除。相同代码只能证明被比较文件的相同，来源方向还需论文、项目声明及时间关系支持。所有5条记录均注明AI辅助核查、`human_reviewed=false`，没有冒充成员C的独立人工标签，也不是新的一组准确率评测。

### 13.3 官方资产与关注度快照

| 目标 | 官方公开仓库 | 固定提交前缀 | Star / Fork | GitHub许可证字段 |
|---|---|---|---|---|
| LGESQL | [X-LANCE/text2sql-lgesql](https://github.com/X-LANCE/text2sql-lgesql) | `841582cedbba` | 157 / 38 | Apache-2.0 |
| ShadowGNN | [WowCZ/shadowgnn](https://github.com/WowCZ/shadowgnn) | `634252e8fd53` | 4 / 0 | 未返回识别结果 |

LGESQL原论文PDF第6页／印刷页2546的脚注指向旧路径`rhythmcao/text2sql-lgesql`。[补查响应](../data/20261213-open-source-reuse/link-check/requests.json)显示该路径重定向后返回`X-LANCE/text2sql-lgesql`，仓库ID一致，不能将旧新路径计为两个项目。ShadowGNN论文摘要直接给出对应官方仓库。

Star/Fork不等于实际采用人数、活跃使用量或独立团队数；Fork为0也不等于无人下载或复用。ShadowGNN的许可证字段为空只表示本次API未识别，不能直接推出许可条件。DAMO-ConvAI是多项目仓库，其整体指标不归属于S²SQL子项目。本轮不把下载指标、企业参与或资源列表包装成产业落地证据。

### 13.4 五条线索的核查结果

| 编号 | 目标与后续线索 | 本轮判断 | 是否计入代码复用实例 |
|---|---|---|---|
| OSR-L01 | LGESQL → MetaSQL | 明确代码承接及修改 | 是 |
| OSR-L02 | LGESQL → S²SQL | 编码器承接并加入新的损失项 | 是 |
| OSR-L03 | LGESQL → G³R | 方法组件采用；代码复用未知 | 否 |
| OSR-S01 | ShadowGNN → NL2LF资料整理 | 论文与代码链接收录 | 否 |
| OSR-S02 | ShadowGNN关键词 → gSampler | 同名不同任务，排除 | 否 |

**OSR-L01：MetaSQL。** ICDE 2024论文DOI为`10.1109/ICDE60146.2024.00143`。[固定README第126—132行](https://github.com/Kaimary/MetaSQL/blob/cf20260ce311852baab52bb8340290e52f0ca66c/README.md#L126-L132)明确声明修改LGESQL等模型源代码，并说明分类模型基于LGESQL实现。实际代码位于`nl2sql_models/lgesql/`，README中另写的`nl2sql/lgesql`并非实际路径。本轮比较的编码器文件均为4907字节、SHA256相同；模型构造文件则增加分类器等实现。由项目声明与源码共同支持代码复用，不外推整个项目的复用比例，也未复现模型成绩。

**OSR-L02：S²SQL。** Findings of ACL 2022论文DOI为`10.18653/v1/2022.findings-acl.99`。其[README](https://github.com/AlibabaResearch/DAMO-ConvAI/blob/faf754671f5b850e1b4d1ff870db37a6a2480df6/s2sql/README.md#L9)说明沿用LGESQL环境，并保留相应训练入口与致谢。更关键的是，[编码器第33—49行](https://github.com/AlibabaResearch/DAMO-ConvAI/blob/faf754671f5b850e1b4d1ff870db37a6a2480df6/s2sql/model/encoder/lgesql.py#L33-L49)在上游结构上加入关系嵌入正交约束损失，[模型入口第21—28行](https://github.com/AlibabaResearch/DAMO-ConvAI/blob/faf754671f5b850e1b4d1ff870db37a6a2480df6/s2sql/model/model_constructor.py#L21-L28)把该损失用于训练目标。结论限定为静态源码支持的承接与修改，不声称这几个文件已解释论文全部创新或实际运行效果。

公开作者名单比较显示，MetaSQL与S²SQL的作者姓名均与LGESQL无重合；完整名单和来源保存在对比JSON。姓名交集为空只支持这个名单层面的事实，未调查完整组织归属与合作网络，不能直接写成“完全独立的两个团队”。

**OSR-L03：G³R。** [保存的论文](../data/20261213-open-source-reuse/snapshots/g3r-pdf.pdf)第7页／印刷页344，5.2节明确写明使用8层LGESQL编码器。本轮未找到可核验的官方代码，因此保留为方法采用、代码来源未知。它与C已有X01是同一论文，不能重复当作新增论文，也不进入本轮两个代码实例的计数。

**OSR-S01：NL2LF。** [固定README第430—439行](https://github.com/BaeSeulki/NL2LF/blob/1ccae6f8df1a4068903fd1c429c3158a1d9bf720/README.md#L430-L439)列出ShadowGNN论文和代码链接。固定提交的仓库树为README、许可证、PPT/PDF等资料，没有对应下游实现。可记为社区资料收录，不能视为运行、代码采用或独立团队赞誉。

**OSR-S02：gSampler。** [README](https://github.com/gsampler9/gSampler/blob/cb4382c34d90e6c00ad384cc3a6c85c284338911/readme.md#L79-L94)的图采样算法列表虽有ShadowGNN，但[对应实现](https://github.com/gsampler9/gSampler/blob/cb4382c34d90e6c00ad384cc3a6c85c284338911/examples/shadowgnn/shadowgnn.py#L7-L31)执行邻居采样、诱导子图并加载Reddit图数据，任务并非自然语言转SQL。本轮排除目标误匹配，不进一步猜测其具体采用了哪一篇同名论文。

### 13.5 两篇结果差异与计数边界

在本次可访问材料中，LGESQL获得2个源码支持实例，ShadowGNN未获得直接代码复用正例。LGESQL案例提供了明确声明、可对比的组件和修改位置，因而证据更容易闭合；ShadowGNN当前找到的材料只达到资料收录层次，并存在同名噪声。这反映的是**本次样本中的证据可得性差异**，不能推出ShadowGNN无人采用、研究价值更低或LGESQL整体影响力更高。

原始池的对照还揭示了引用与代码来源的区别：MetaSQL本来已在全项目80条候选中，归属于LGESQL的候选子集；S²SQL本来在177条发现池中以ShadowGNN引用关系出现，未入80条或30条，但本轮源码证据指向LGESQL。引用某篇论文不等于复用该篇代码，同一后续工作可以对不同目标形成不同性质的关系。

本轮不回写正式177条关系、80条候选、30条深读和24例评测，不累计为新的独立人工标签。两个代码实例是新增的证据维度，不是新增两篇此前完全未知的论文。调查采用目的性小样本，未覆盖私有仓库、全GitHub认证代码搜索或完整派生网络，也没有下载模型权重、训练模型或测量性能提升；不计算总体复用率。

### 13.6 已完成交付及成员B/C接续

- **成员A已完成**：官方资产关联、旧路径核验、固定快照、5条分级记录、4对源码文件比较、公开作者名单交集检查、原始字节保护和离线校验。上述材料及本节构成独立拓展交付，不另拆成员A报告。
- **成员B接续**：如接入系统，读取`findings.json`中的目标ID、分类、固定URL和证据位置；保留`code_reuse_with_modification`、`method_adoption_code_unverified`、`resource_listing_only`和`excluded_same_name_non_target`的区别，不把所有仓库命中统一转成正向采用。当前尚未实现B/C流程自动消费此扩展接口。
- **成员C接续**：逐条回查后如实记录人工复核者、时间和修订；课程报告可采用12.5节并展示一个源码承接例与一个同名排除例。两个正例与未知、排除案例均应展示；若统计全项目论文数，按论文ID与既有队列去重。
- **仍未完成的范围**：本轮5条人工复核、B/C自动接入与展示、公开模型/数据集下载生态、产业应用核验。后三者是进一步可选拓展，不是本轮采集和静态核查尚未执行的部分；A24与原30条的正式评分问题仍按第十一节处理。

### 13.7 离线校验与重新采集

以下命令在仓库根目录执行；仅需Python 3.12标准库。离线分析器先验证来源字节，再计算文件差异与作者姓名交集，不联网，不自动决定语义标签。

```powershell
.\.venv\Scripts\python.exe scripts\collect_open_source_reuse.py verify --output data\20261213-open-source-reuse
.\.venv\Scripts\python.exe scripts\collect_open_source_reuse.py verify --output data\20261213-open-source-reuse\link-check
.\.venv\Scripts\python.exe scripts\analyze_open_source_reuse.py --input data\20261213-open-source-reuse --output runs\reuse-comparisons-recheck.json
```

需要重新查询公开平台时，使用新目录，不能覆盖历史快照：

```powershell
.\.venv\Scripts\python.exe scripts\collect_open_source_reuse.py collect --config configs\open_source_reuse_pilot.json --output runs\open-source-reuse-new-snapshot --proxy http://127.0.0.1:7890
```

代理参数按实际环境选择，无需API Key。重新采集取得的是当时仓库HEAD和指标，可能与本报告不同；历史证据复查使用已保存快照及固定提交。哈希校验只证明字节一致与来源关联，不代替语义或人工核验。

[本轮验证记录](../data/20261213-open-source-reuse/validation.json)确认：禁用网络时38份快照校验通过，4对文件比较结果可重复生成；全部16项逐条证据与来源清单一致，原403份已跟踪JSON字节保持不变。两个新增工具语法检查通过，报告本地链接可定位。本轮未改核心智能体代码，没有重跑或新增模型成绩；前述479项测试是接续验收的历史结果，不冒充本次拓展的新测试数量。
