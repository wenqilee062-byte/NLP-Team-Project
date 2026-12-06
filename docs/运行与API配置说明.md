# 运行与 API 配置说明

代码与运行记录核对日期：2026-12-06。以下命令对应当前 `pyproject.toml`、`requirements.lock`、`configs/chen_lu.toml`、实验配置 `configs/chen_lu_paged.toml` 和 `src/scholar_a/cli.py`。官网申请规则沿用前次核验记录，实际权限与额度以账户返回为准。

当前可运行的是成员 A 的学者身份核验、作品元数据整理和后续引用候选检索模块。它输出候选与过程记录，不读取引用全文、不判定正向影响，也不代表 B/C 或完整引用核查智能体已经实现。当前实现不调用 LLM，模型调用数和模型费用均为 0。

## 1. 创建环境并安装项目

先进入项目根目录，即同时包含 `pyproject.toml` 和 `configs/` 的目录。Windows 当前工作区示例：

```powershell
Set-Location D:\NLP\NLP-Team-Project
```

本轮使用 Python **3.12.7**；项目声明的兼容范围为 `>=3.12,<3.13`。以下两种安装方式任选一种，在项目专用 `.venv` 中执行。

**方式一：使用 uv 安装锁定依赖，Windows、macOS 和 Linux 通用。**

```text
uv venv --python 3.12.7 .venv
uv pip sync --python .venv requirements.lock
uv pip install --python .venv --no-deps -e .
```

仓库当前提供的是由 `uv pip compile` 生成的 `requirements.lock`，未提供 `uv.lock`，因此这里使用 `uv pip sync`。最后一步将本项目安装为可编辑包，并注册 `scholar-a` 命令；只安装第三方依赖并不足以使用项目入口。uv 的环境和同步行为见[官方环境说明](https://docs.astral.sh/uv/pip/environments/)与[锁定环境说明](https://docs.astral.sh/uv/pip/compile/)。

**方式二：使用 Python 自带 venv 和 pip。**

Windows PowerShell：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe -m pip install --no-deps -e .
```

`py -3.12` 选择本机已安装的 Python 3.12；需要复现本轮环境时，先确认版本输出为 3.12.7。

macOS / Linux：

```sh
python3.12 -m venv .venv
.venv/bin/python --version
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps -e .
```

安装后在 Windows 检查入口和测试：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli --help
.venv\Scripts\python.exe -m scholar_a.cli run --help
.venv\Scripts\python.exe -m pytest -q
```

下文给出 Windows 命令；macOS / Linux 将命令开头的 `.venv\Scripts\python.exe` 换成 `.venv/bin/python`，其余参数相同。直接使用虚拟环境中的解释器，无需先激活环境；已经激活时，也可以用 `scholar-a` 替代 `python -m scholar_a.cli`。

## 2. 本地配置与 API key

首轮使用无 key 的公开接口；第二轮用户已在本地配置 OpenAlex API key，并完成有界分页与元数据补全。其他成员可使用冻结缓存离线复现，或在自己的本地环境配置 key。公开访问仍可能限流或返回部分结果，不能据此推断某篇论文没有后续引用。

项目根目录没有 `.env` 时，将模板复制一份：

```powershell
Copy-Item .env.example .env
```

macOS / Linux 对应 `cp .env.example .env`。如果已有 `.env`，直接编辑现有文件，保留自己的配置。

```dotenv
OPENALEX_API_KEY=
SEMANTIC_SCHOLAR_API_KEY=
SCHOLAR_HTTP_PROXY=
```

申请到 key 后，只在本机编辑器中把值填到对应等号后；无需发送到聊天、写进 TOML、脚本或提交 Git。`.gitignore` 已忽略 `.env`、`.env.*`，保留不含凭据的 `.env.example`。不要通过打印整份环境变量来检查配置。

`run`、`refine` 命令根据配置文件定位项目根目录，再读取该目录的 `.env`。**当前进程中已经存在的环境变量优先于 `.env`，包括已经存在的空值。** `.env` 仅按字面读取 `NAME=value`，支持注释和外层引号，不执行 shell 命令，也不展开 `${变量}`。若修改 `.env` 后未生效，先检查终端是否继承了同名变量，避免把旧进程配置误认为文件加载失败。`handoff` 只读已保存数据并导出新目录，不联网、不加载 `.env`。

**OpenAlex：**访问官网注册账户并验证邮箱，登录后从 Settings → API key 取得密钥，填入 `OPENALEX_API_KEY`。官方说明支持无 key 的基础查询；较深的 cursor 分页需要 key。本项目采用有页数上限的普通分页。申请步骤与访问规则以[OpenAlex 官方认证说明](https://help.openalex.org/api/authentication/)为准。

**Semantic Scholar：**从[官方 API 页面](https://webflow.semanticscholar.org/product/api)点击 **Request an API Key**，由申请人按官网表单填写真实信息、用途并提交；官方说明密钥通过邮件发送。收到后填入 `SEMANTIC_SCHOLAR_API_KEY`。该页面说明多数端点可公开访问，但共享匿名访问会受到限流；申请 key 不等于所有请求都不会出现 429。

本说明仅指向官方申请入口，不包含已提交申请或已获批准的承诺。

仓库已附本轮冻结的公开缓存，不申请 Key 也可先复跑：

```powershell
.venv\Scripts\python.exe -m scholar_a run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache --output runs/replay-enhanced
```

正式交接入口及数据口径见 [`data/README.md`](../data/README.md)。再次回放时请更换尚不存在的输出目录；保留的失败没有成功缓存，因此回放日志可能出现 `offline_cache_miss`，已有补查路径仍可完成元数据输出。

## 3. 当前范围、预算与策略

配置文件为 `configs/chen_lu.toml`，检索截止日期为 **2026-12-05**。当前四篇代表作及深读分配为：

- LGESQL：10 条，DOI `10.18653/v1/2021.acl-long.198`。
- StateNet（Towards Universal Dialogue State Tracking）：10 条，DOI `10.18653/v1/D18-1299`。
- Schema-Guided：5 条，DOI `10.1609/aaai.v34i05.6250`。
- ShadowGNN：5 条，DOI `10.18653/v1/2021.naacl-main.441`。

每篇最多选入 **20 条候选**，四篇合计最多 **80 条候选**；深读分配为 **10/10/5/5，合计最多 30 条**。这是筛选与交接上限，实际数量由取得的资料和运行记录决定，不要求用未确认的引用关系凑足数量。

分页实验使用 `configs/chen_lu_paged.toml`：`run_role="experiment"`、`discovery_limit=500`、`source_page_size=100`、`discovery_max_pages=5`。其中 500 是 OpenAlex 每目标入引发现上限，Semantic Scholar 仍取最多 20 条；发现池可超过正式候选数，最终每篇入选最多 20 条、深读 10/10/5/5 不变。实验不能再导出一份正式阅读预算。

当前配置的网络预算是每次运行最多 **80 次网络尝试、600 秒**，重试次数上限为 3。所有实际重试都消耗网络尝试预算，缓存命中不消耗网络次数。这组网络数字与“80 条候选、30 条深读”是不同的计数。需要调整运行时预算，可使用 `--max-requests`、`--max-seconds`；改变调查范围应同步修改团队配置。

`--strategy` 控制后续引用候选的获取方式：

- `baseline`：OpenAlex 的后续引用边。
- `multisource`：在 baseline 上加入 Semantic Scholar 的后续引用边，适合检查第二来源带来的变化。
- `enhanced`：在 multisource 上加入题名/别名补查；搜索命中须另行核验引用关系，不能自动当作已确认被引。

身份核验与作品获取阶段仍可能调用多个来源，不能将 `baseline` 理解成整个运行只访问 OpenAlex。三种策略都属于 A 的元数据检索与筛选，不是引用意图分类或正向影响评测。

## 4. 常用运行命令

先做小范围开发试跑：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu.toml --mode pilot --strategy enhanced --output runs/pilot-enhanced-01
```

当前 pilot 使用首个锚点 LGESQL，最多标记 5 条待深读记录。pilot 用于联调和检查结果，**不是额外增加 5 条深读预算**。若这些记录进入 B 的首批试查，应从正式 LGESQL 的 10 条配额中安排，并与最终交接名单对齐。

正式 baseline：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu.toml --mode full --strategy baseline --output runs/full-baseline-01
```

中间策略对照（需要比较第二来源时运行）：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu.toml --mode full --strategy multisource --output runs/full-multisource-01
```

正式 enhanced：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu.toml --mode full --strategy enhanced --output runs/full-enhanced-01
```

这些目录名称是命令示例，不表示对应运行已经完成或已经被指定为最终交接。命令会拒绝写入已存在的 `--output` 目录，即使目录为空或上次运行未完成。再次运行时换新目录，如 `runs/full-enhanced-02`；省略 `--output` 则自动使用项目 `runs/` 下带 UTC 时间戳的独立目录。

**可选代理。**需要使用本机代理时，在 `run` 命令后添加：

```text
--proxy http://127.0.0.1:7890
```

该地址仅适用于确实在本机 7890 端口运行代理的环境。代理选择顺序为：`--proxy` → `.env` 或进程中的 `SCHOLAR_HTTP_PROXY` → httpx 识别的标准代理环境变量（如 `HTTPS_PROXY`）。没有代理需求时省略该参数。项目使用 `trust_env=True`，不会自行启动代理服务。

**离线重放。**默认 HTTP 缓存目录为项目 `.cache/http`，可通过 `--cache-dir` 指定。先前在线运行必须已经保存相同查询所需的缓存，才能完整离线重放；只有 `runs/` 输出文件不足以代替 HTTP 缓存。

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu.toml --mode full --strategy enhanced --offline --cache-dir .cache/http --output runs/full-enhanced-offline-01
```

`--offline` 不访问网络。缺少缓存会留下明确失败/缺失记录，输出可能为 `partial`；更换策略、字段或查询参数后，原缓存未必覆盖新增请求。离线运行仍须使用新的输出目录。

### 第二轮：保留正式队列的补全与交接

当前正式数据为 `data/20261206-enriched`，父运行是 `data/20261205-enhanced`。`refine` 只补元数据和明确记录的时间核对，不重排、不替换 177 条关系的 ID、顺序或 80/30 选择标记；已有冻结目录保持原样。

第二轮缓存包 [`data/http-cache-round2`](../data/http-cache-round2/)含 36 份公开成功响应，约 15.5 MB。全套工程测试 226 项通过；测试与缓存覆盖不等于正文语义或跨成员验收通过。用该缓存与已保存的日期核对文件复现到新目录：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli refine --source data/20261205-enhanced --config configs/chen_lu.toml --chronology configs/chronology_reviews.json --offline --cache-dir data/http-cache-round2 --output runs/replay-enriched
.venv\Scripts\python.exe -m scholar_a.cli validate runs/replay-enriched
```

`--chronology` 接收有来源、版本和日期精度的显式核查记录。本轮 PICARD 的 ACL 正式出版月为 2021-11，晚于 LGESQL 的 2021-08；另有各自 arXiv v1 提交时间支持，证据见[日期核对输入](../configs/chronology_reviews.json)。这只能解决先后关系，不能填入引用意图或正向评价。

从团队指定正式版本导出新的交接目录：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli handoff --source data/20261206-enriched --output handoff/member-b-reexport
```

仓库已保存的交接包是 [`handoff/20261206-member-b`](../handoff/20261206-member-b/README.md)，无需为了开始阅读重复生成。导出命令及直接调用接口均拒绝 `run_role="experiment"`，检查四篇 10/10/5/5 额度、30 条已选且数据库确认的关系、共同 run_id 与 ID 关联，并拒绝已有输出目录。所有回传模板均为 `not_started`，不会预填证据或语义结论。

### 第二轮：分页实验的离线复现

```powershell
.venv\Scripts\python.exe -m scholar_a.cli run --config configs/chen_lu_paged.toml --mode full --strategy enhanced --offline --cache-dir data/http-cache-round2 --output runs/replay-paged-experiment
```

[`data/20261206-paged-experiment`](../data/20261206-paged-experiment/) 保存的是离线冻结复现，0 次网络尝试、35 次缓存命中。原真实分页运行是 12 次网络尝试、27 次缓存命中，其中 8 次为 OpenAlex 入引分页；四篇分别返回 268/160/167/79 条、3/2/2/1 页，均记录 `exhausted`。两类执行条件分别见[第二轮运行审计](../data/20261206-round2-audit.json)，不能将离线耗时当作联网成本。

同一来源快照的[发现深度对照](../data/20261206-discovery-depth-comparison.json)比较 OpenAlex 前 20 条与全部已保存分页结果，其余来源响应固定。发现关系 177→682、数据库确认关系 168→671，但最终均选 80/30；候选 ID 更替 58、深读 ID 更替 22，至少 1 处候选更替涉及版本别名，2026 年候选 13→35。对照展示发现深度造成的变化与年份偏置，不证明语义质量提高，也不触发正式队列替换。细节见[第二轮报告](./成员A第二轮推进与交接报告.md)。

## 5. 校验输出与导出 schema

校验已保存的一次运行：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli validate runs/full-enhanced-01
```

导出四份核心 JSON Schema：

```powershell
.venv\Scripts\python.exe -m scholar_a.cli export-schema --output schemas
```

`validate` 检查 `scholar.json`、`representative_papers.json`、`citing_papers.json`、`manifest.json` 的 schema、共同 `run_id`、引用分组、选择标记与预算计数；不联网核查正文。`valid: true` 表示结构和这些约束通过，不表示覆盖全部文献，也不表示正向影响判断成立。

`run` 可以在明确记录部分失败后正常退出，因此不能只看退出码。交接前同时查看：

- `manifest.json`：运行模式、策略、范围、计数、预算和 `status`。
- `coverage.json`、`review_queue.json`：覆盖范围、缺失项、待复核原因。
- `retrieval_log.json`、`http_events.json`：操作决策、请求/缓存/限流记录；网络响应及失败事件带当次 `elapsed_seconds`。
- `source_snapshots.json`、`publication_records.json`、`run_config.json`：来源响应、整理后的作品记录与该次运行配置，供复核和复现。

`partial` 需要结合缺失原因判断下一步；`ready_for_metadata_handoff` 也只说明元数据交接条件达成，不能代替 B 的全文证据核查。

## 6. A → B 的交接规则

团队指定的**唯一正式交接 run 为 `20261206-enriched`**，其 `source_run_id=20261205-enhanced`。B 使用 [`handoff/20261206-member-b`](../handoff/20261206-member-b/README.md) 的 `reading_queue.json`，对应正式来源中全部 30 条 **`selected_for_deep_read=true`** 关系；`pilot_queue.json` 是其中 LGESQL 原顺序前 5 条，不额外增加额度。不要把首轮各策略与分页实验名单拼成新的深读清单。

交接包全部 Envelope 的 `run_id=20261206-enriched`。30 条关系对应 29 个唯一 `citing_id`，跨目标关系不得合并；C 分别统计关系数、唯一论文记录数和实际完成数。B 将 `review_template.json` 复制为 `review_results.json` 后逐项填写，保留 `(target_paper_id, citing_id)` 和 source_run_id；初始 `status=not_started`、`labels=null`、`check_status=null`、`include_in_main=null` 及证据字段为 null，表示尚未判断，不表示负向或排除。

正式补全后的[质量统计](../data/20261206-enriched/quality.json)显示：80 条候选仍有 6 条缺摘要、1 条时间顺序未知；30 条深读仍有 2 条缺摘要，时间顺序未知为 0；两组均有全文链接线索。B 仍须实际取得、解析正文，不能把链接计作全文成功率。

`candidate_selected=true` 只表示入选候选；`relation_status=database_confirmed` 只表示来源数据库确认了引用关系。两者都不意味着读过全文、采用了原方法、获得正面评价，或引用者具有已核实的 Fellow 等头衔。B 仍需定位原文、核查用途和身份，并保留失败、局限与未知记录。

这些字段是后续工作的输入。本说明不声明 B 已经读取、完成核查或消费过任何运行目录。

## 交接前完善的复现入口

下面均写入新输出目录，保留已有正式文件。读取与回传脚本完全离线，不加载凭据；原空模板校验通过时仍为 0 条已核查。

```powershell
.venv\Scripts\python.exe scripts/read_handoff.py --handoff handoff/20261206-member-b
.venv\Scripts\python.exe scripts/validate_review_results.py --handoff handoff/20261206-member-b --results handoff/20261206-member-b/review_template.json
.venv\Scripts\python.exe scripts/check_publication_metadata.py --source data/20261206-enriched --output runs/replay-prehandoff-metadata --cache-dir data/http-cache-prehandoff --offline
.venv\Scripts\python.exe scripts/compare_ranking_policies.py --run-dir data/20261206-paged-experiment --output runs/replay-ranking-policies.json
```

候选审核与参考样本生成命令见[审核及评测方案](./候选类型与版本审核及评测方案.md)；复制命令时改用新输出路径。未独立完成人工标签前，评测不计分。集中 API 运行共 80 次尝试、1 次缓存命中；离线复现 0 次网络、81 次缓存命中，预算停止的请求仍显式缺失，不比较缓存耗时当作速度提升。

## 四项收尾的运行入口

标准交接导出现在自动读取正式来源的 `metadata_supplements.json`，输出新包时保留附表原字节；读取器同时给出历史关联 ID 与定位用 DOI。已有正式包无需重新生成。

```powershell
.venv\Scripts\python.exe -m scholar_a handoff --source data/20261206-enriched --output runs/member-b-with-supplements
.venv\Scripts\python.exe scripts/read_handoff.py --handoff runs/member-b-with-supplements
.venv\Scripts\python.exe scripts/continue_publication_metadata.py --source data/20261206-enriched --previous data/20261206-prehandoff-metadata --output runs/replay-continuation --cache-dir data/http-cache-continuation --offline
```

续查回放使用 42 份公开成功响应，无需密钥；原 404 没有成功缓存，回放仍保留失败原因。原在线续查实际 43 次网络尝试、0 次缓存命中，查询结果不直接改变正式 ID 或阅读队列。需要再次在线续查时，应使用新输出目录、移除 `--offline`，并按环境需要设置 `--proxy`；仍受脚本 80 次/600 秒共享预算约束。

全新机器/环境从安装到缓存回放的完整验收见[全新环境复现说明](./成员A全新环境复现说明.md)。人工标注、锁定分组、准备预测和质量计分入口见[人工核验与评测说明](./成员A人工核验与评测说明.md)。未完成真实人工标签时，评分入口会拒绝计分，这属于预期行为。
