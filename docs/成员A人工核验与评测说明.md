# 成员 A 人工核验与评测说明

本说明对应独立的[评测模块](../src/scholar_a/evaluation.py)与[命令行入口](../scripts/evaluate_member_a.py)。评分流程读取冻结参照、人工标注和显式预测三个独立输入，检查证据与分组后计分；不联网、不加载 `.env`，不把 `system_current` 当作 gold 或隐式补填预测。另设 `predict-baseline` 命令，可在分组锁定后把机器字段保守映射为独立预测文件，具体规则见下文。

## 当前状态与文件

[冻结参照 v1](../evaluation/member-a-reference-v1.json)保持不变，共 24 项：身份 3、直接引用关系 8、去重/版本 5、日期顺序 4、文献粒度 4。2026-12-06 用户已确认锁定开发 18 项、留出 6 项，并指定成员 C 主核验；实际工作文件见[本轮评测目录](../evaluation/member-a-review-working-20261206/README.md)。24 项基线预测已在锁定后生成，人工 gold 仍全部 pending。四篇目标论文及部分样例已用于开发，元数据已经被查看，不能称为新建的独立盲测集。

留出 6 项包括直接引用 4、去重/版本 1、文献粒度 1；身份和日期没有留出案例，不能声称这两类已有留出评测。交给 C 的[人工核验包](../evaluation/member-a-human-review-v1/)不含系统预测；C 完成标签前不要查看工作目录中的预测文件。当前 [readiness](../evaluation/member-a-review-working-20261206/readiness.json)仅剩 `human_annotations_pending`，没有质量分数。

以下是历史初始模板，保留 proposed/pending 原状，不能当作本轮最新状态：

- [annotations.json](../evaluation/member-a-review-template-v1/annotations.json)：保留问题及调查对象，24 项人工状态均为 pending，复核者、时间和标签为空，证据列表为空。
- [predictions.json](../evaluation/member-a-review-template-v1/predictions.json)：24 项预测均为 pending，生产者和预测值未填写。
- [split-lock.json](../evaluation/member-a-review-template-v1/split-lock.json)：独立分组文件，只含参照绑定与拟划分，没有人工标注；基线命令只读取此文件与冻结参照。
- [当前 readiness](../evaluation/member-a-review-readiness-v1.json)：`ready=false`、`quality_metrics_computed=false`；阻塞项为划分未锁定、人工标注待完成、独立预测待完成。这里的 0/24 是工作状态，不能当作模型质量数字。

请复制模板目录到一个尚不存在的工作目录后填写。也可从冻结参照重新生成新目录：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py prepare --reference evaluation/member-a-reference-v1.json --output-dir evaluation/member-a-review-working-01
```

命令拒绝已有目录。参照文件、源数据和仓库内的初始待填模板不应被填写结果覆盖；后续标注、预测及评测结果使用新的文件或版本。两个待填文件都绑定参照的 SHA-256、版本和 source_run_id；不手工改这些绑定字段。

## 先锁定分组，再冻结预测，最后人工标注

1. 先检查 `annotations.json` 的 `split_lock.assignments`。同一 `split_group_id`、共享 `leakage_keys`、同一引用论文/版本对象以及相同身份对象不能横跨开发和保留组；已知开发种子必须留在开发组。四篇固定目标作为共同锚点是本项目设定，不会仅因共用目标就把全部样本归为一组。
2. 确认后在独立 `split-lock.json` 中填写 `split_lock.locked_by`、带时区的 `locked_at`，将 `status` 改为 `locked`，`no_holdout_tuning` 改为 `true`；将这个完整 `split_lock` 对象原样同步到人工工作文件 `annotations.json`。若此前已经基于某项标签调参，将相关整组转为开发组并说明，不把划分时间补写成更早时间来伪装保留样本。
3. 在查看保留组人工结论之前生成并冻结独立预测文件。预测时间必须晚于划分锁定；保留组预测必须早于该项人工复核完成时间。记录实际的生产者、代码/模型版本、方法及输入说明，承诺未把人工 gold 作为输入或用保留组标签调参。
4. 人工复核主源并填写独立标注。核查以原始材料为准，不把冻结参照中的 `system_current`、候选选择标记、审计提示或数据库状态直接复制成 gold。

初始文件中的 `holdout` 只是拟分区名称，锁定前不能视为已验收的保留集。程序检查声明、时间及对象关联，不能机械证明复核者是否实际阅读、是否存在未披露的标签暴露，报告中仍须说明这些限制。

时间统一使用带时区的 ISO 8601，例如由 PowerShell `(Get-Date).ToUniversalTime().ToString('o')` 取得当前时间；不要使用无时区时间或虚构历史时间。

## 填写人工标注

每项 `case_id`、`task`、`question` 和 `objects` 必须保持原值，完整保留 24 项。不得删除难例或未知项来改变分母。来源线索在冻结参照同名 `case_id` 的 `source_locators` 中，提供文件路径和 JSON Pointer；应选择原始来源响应或原文，而不是规范化后的结论字段。

- 未开始：保持 `status=pending`、`human_reviewed=false`，标签/复核者/时间为 null，`evidence=[]`。
- 已查部分但未完成：使用 `status=in_progress`、`human_reviewed=false`，可保存实际取得的材料和笔记；不会计分。
- 完成：设置 `status=completed`、`human_reviewed=true`，填写真实复核者姓名或约定代号、`reviewed_at`、严格标签对象及逐字段证据。所有项完成前不会生成质量分数。

`labels` 是对象，必须含与案例相同的 `task`，其余字段按下面的闭合枚举填写；未知不能填 `false`，不能补造确定判断。

- `identity`：`verdict` 为 `same_person` / `mixed_or_different` / `insufficient_evidence`；另填 `profile_completeness=complete` / `partial` / `unknown`。身份对应与发表列表完整性是不同判断；ORCID 归属有佐证也不能推出作者档案完整。
- `direct_relation`：`verdict=direct_reference` / `no_direct_reference` / `insufficient_evidence`。优先核对该版本的原始参考文献或明确引用位置；A 的 `database_confirmed` 不是允许直接填入的人工标签，无法取得证据不等于没有引用。
- `deduplication`：分别填 `same_work_family=yes` / `no` / `unknown` 和 `same_relation=yes` / `no` / `unknown`。同一论文引用两篇目标作可以属于同一作品，但不是同一条目标—引用关系。
- `date_order`：`order=later` / `same_or_later` / `earlier` / `insufficient_precision`；`version_pair=formal_publication` / `preprint_v1` / `specified_other` / `unknown`；已知版本对填写准确的 `citing_version_id`、`target_version_id` 和 `version_note`，另填双方精度 `citing_precision`、`target_precision`，取 `day` / `month` / `year` / `unknown`。版本 ID 需包含命名空间及必要版本号，例如对应的正式 DOI 或带 v1 的 arXiv 标识；正式发表与预印本首次提交不能混配。年精度 01-01 不能当精确日。若版本对未知，两个版本 ID 必须为 null、两个精度为 unknown、order 为 insufficient_precision，并说明缺口，不能补造版本。
- `publication_scope`：`scope=paper` / `chapter` / `book` / `proceedings` / `issue` / `other` / `insufficient_evidence`。期号、整书、章节及单篇论文分开；综述题名并不自动决定文献粒度，更不能推断引用语义。

本项目 `publication_scope-02` 包含 FLAIRS 期号 DOI 与单篇 DOI 的纠错线索，仍须人工核对主源与具体版本。sidecar 中的纠错或 AI 辅助核查不自动构成人工 gold。

## 每个标签子字段都要有证据

每个 `evidence` 条目包含：

- `source_type`：`primary_record`（官方书目信息/原始平台记录）、`primary_text`（论文等原始正文），或 `access_attempt`（实际失败/无法取得材料的记录）。已知确定标签不能只由访问失败记录支持。
- `url` 或 `file`：至少一个。URL 必须是 HTTP(S) 且不能包含用户名/密码。此评测程序不访问远程 URL；人工负责核查其内容与来源性质。
- 若使用本地 `file`，填写仓库相对路径及 `file_sha256`；不得使用绝对路径、`..` 或隐藏文件。JSON 证据可填 `json_pointer`，程序会读取源文件、核对哈希并解析位置；PDF 等使用 `locator` 写具体页码/章节，`json_pointer=null`。
- `locator`：实际可回查的位置；`observation`：真实看到的原文或来源字段；`rationale`：为什么支持该判断；`accessed_at`：实际访问时间，不能晚于复核完成时间。
- `supports_fields`：该证据支持哪些标签子字段，如 `verdict`、`same_relation`、`order`、`version_pair`、`citing_precision` 等。须覆盖此案例的每个评分字段；`task`、`version_note` 和版本 ID 不列入评分字段名称。

本地哈希可用以下形式取得；示例路径应换成实际的主源文件：

```powershell
(Get-FileHash -LiteralPath data/20261206-prehandoff-metadata/source_snapshots.json -Algorithm SHA256).Hash.ToLowerInvariant()
```

`source_snapshots.json` 中保存的 Crossref/OpenAlex 等原始响应可以作为元数据核查来源，正文引用事实仍应优先查原文。`system_current`、人工模板、预测文件、审计产物及 `scholar.json` / `citing_papers.json` 等规范化系统结论不能充当独立主源证据；程序会拒绝已知此类本地证据。对于未知结论也应记录实际查过的材料或失败过程，而不是留空证据后标“已完成”。

## 填写独立预测

预测文件与人工文件是不同 artifact，不能相互替换。预测生产者填写 `producer.name`、`version`、`method`、`description`；`method` 可为 `rules`、`model`、`manual_predictions`。`synthetic_test` 只供人工构造的单元测试，结果必须保持测试标识，不可冒充项目结果。

`human_gold_used_as_input` 和 `holdout_labels_used_for_tuning` 必须如实为 false；若发生污染，此程序拒绝按独立预测计分，应重新安排开发/保留组流程。每项预测使用相同的五任务标签 schema，填 `status=produced`、`labels`、`generated_at`。无法判断时输出明确未知枚举；缺少预测条目不是弃答，完整 24 项必须保留。预测还须通过 `split_lock_sha256` 绑定实际锁定分组；独立模型适配器可调用模块的 `split_fingerprint`，基线命令会自动填写。锁定对象含划分、复核人、时间及说明，生成预测后不得悄悄修改。

日期预测还必须与人工标签针对同一版本 ID 对；即使两个版本恰好都有“later”，版本不同也不能算作该日期案例判对。

### 可独立准备的保守基线

分组锁定后，A 可以先生成机器基线预测，不必等人工标签完成：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py predict-baseline --reference evaluation/member-a-reference-v1.json --split-lock evaluation/member-a-review-working-01/split-lock.json --output evaluation/member-a-review-working-01/predictions-baseline.json
```

该命令只打开冻结参照和独立分组文件，不打开 `annotations.json`。未锁分组时返回 2，明确说明未生成预测，且不写输出；已有输出也拒绝覆盖。本轮已使用用户确认的分组生成 `evaluation/member-a-review-working-20261206/predictions-baseline.json`，24 项均为 produced；原初始预测模板继续保持 pending。

规则有意保守，每个输出字段保存 `mapping_trace`（源字段、当前值、规则编号与说明）：

- 身份只接受针对 ORCID/OpenAlex/S2 各自的明确机器状态；整体 `identity_status=verified` 不覆盖三个不同对象，也不解释自然语言 `identity_notes`。v1 缺这些细粒度字段，因此身份判断弃答，完整性同样保留未知。
- 数据库 `database_confirmed` 映射为基线预测 `direct_reference`，待验证状态映射为不足证据；这是待人工检验的元数据预测，不是 gold、正文确认或正向引用判断。
- 去重依据上游明确 ID 关联；多个出版社 DOI 冲突时弃答。跨目标关系预测为不同关系，单条版本别名列表不能推出两个关系相同。
- 日期须有显式机器版本对、两个版本 ID 和双方精度；日期字符串或 DOI 本身不能被解释成“已核实正式版/v1”。v1 的日期字段没有完整版本上下文，因此该任务弃答，并在 `version_note` 说明缺口。
- 文献粒度仅在结构化来源类型能一致映射时给出预测；类型冲突、未知类型、只有题名线索或 sidecar 建议均不用于强判。

人工文件完成后，把后续 `check` / `score` 的 `--predictions` 指向 `predictions-baseline.json` 即可；若使用其他预测器，则换成它独立输出的文件。基线不会填人工标签，也没有在当前项目上产生质量分数。

## 就绪检查与计分

先对工作目录运行检查，输出文件使用新名称：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py check --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-01/annotations.json --predictions evaluation/member-a-review-working-01/predictions.json --output runs/member-a-readiness-01.json
```

`check` 在输入结构有效时返回 0，并通过 `ready` 与 `blockers` 明确是否就绪。它始终不计算质量指标；人工字段未完成仍可成功输出状态。标签越界、缺主源证据、错哈希、案例缺失、分组泄漏等输入问题返回 2。

全部条件满足后计分：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py score --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-01/annotations.json --predictions evaluation/member-a-review-working-01/predictions.json --output runs/member-a-evaluation-01.json
```

如果仍有 pending 或未锁定，`score` 返回 2，并仅输出 readiness，`quality_metrics_computed=false`；不会悄悄用已标注的小子集代替 24 项。已有输出文件一律拒绝覆盖。程序同时核对冻结参照绑定的源文件哈希；若源文件已变，保留旧版本并另建新的参照协议，不能忽略版本差异。

实际计分按 `development` / `holdout`、五任务和各子字段分开输出，没有混合任务的总分：

- `accuracy_on_known_gold`：正确预测数 / 人工可确定数。预测弃答计为未判对；人工未知项不进入这个分母。
- `selective_accuracy`：正确预测数 / 在人工可确定项上实际作出确定预测的数量。必须同时看 `prediction_coverage_on_known_gold`，不能靠大量弃答美化结果。
- `human_unknown_rate`、`prediction_unknown_rate`：分别以该分区/任务/子字段的全部案例为分母；另保留所有整数计数。
- 人工未知而预测确定的项列为 `predictions_on_unknown_gold`，不能直接称其是假阳性或错误。空分母的比率为 null，不写成 0 或满分。
- `errors` 列出案例、子字段、人工标签、预测、分区、错误类型及人工证据；包括确定标签不一致、弃答、版本上下文不一致，以及人工未知下的确定预测。混淆矩阵只针对人工可确定项。

这些指标只描述当前有目的抽取的小样本，不是全网召回率、候选排序效果或引用意图分类性能，也不能自动证明新系统优于旧系统。结构校验通过不等于人工作出的结论真实；正式汇报仍应抽查主源、披露分歧和先前接触情况。

## 验证记录

原评测模块针对测试 37 项通过，测试计分仅使用合成标签，结果标记 `synthetic_test=true`；另外验证了基线仅读两个指定输入、逐字段映射、上下文不足弃答和未锁分组拒写。本轮真实工作目录已有 24 项 produced 预测、24 项 pending 人工标注；已运行 readiness，并验证人工未完成时 score 仍只输出未就绪状态，没有生成项目准确率、precision、recall 或性能收益。初始模板和冻结参照保持不变。
