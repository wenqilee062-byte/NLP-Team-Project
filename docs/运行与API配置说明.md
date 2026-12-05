# 运行与 API 配置说明

核对日期：2026-12-05。以下命令对应当前 `pyproject.toml`、`requirements.lock`、`configs/chen_lu.toml` 和 `src/scholar_a/cli.py`。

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

本轮按用户决定使用公开接口运行，尚无 API key；密钥留空即可尝试公开端点。公开访问可能限流或返回部分结果，不能据此推断某篇论文没有后续引用。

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

`run` 命令根据配置文件定位项目根目录，再读取该目录的 `.env`。**当前进程中已经存在的环境变量优先于 `.env`，包括已经存在的空值。** `.env` 仅按字面读取 `NAME=value`，支持注释和外层引号，不执行 shell 命令，也不展开 `${变量}`。若修改 `.env` 后未生效，先检查终端是否继承了同名变量，避免把旧进程配置误认为文件加载失败。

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

团队指定**唯一的最终交接 run**，B 读取该目录的学者信息、代表作和 `citing_papers.json`，只对其中 **`selected_for_deep_read=true`** 的记录安排本轮深读。不要把 pilot、baseline、multisource、enhanced 的名单直接拼接成新的深读清单；对照运行用于方法比较，不增加 30 条总配额。

`candidate_selected=true` 只表示入选候选；`relation_status=database_confirmed` 只表示来源数据库确认了引用关系。两者都不意味着读过全文、采用了原方法、获得正面评价，或引用者具有已核实的 Fellow 等头衔。B 仍需定位原文、核查用途和身份，并保留失败、局限与未知记录。

这些字段是后续工作的输入。本说明不声明 B 已经读取、完成核查或消费过任何运行目录。
