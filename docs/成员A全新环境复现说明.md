# 成员 A 全新环境复现说明

代码与数据提交 **`2b946d298ae2a16281255f21513555518cfdd99f`** 已在独立源码副本和全新虚拟环境中完成无覆盖层复验，**353 项测试通过**。结果见[公开验收摘要](../data/20261206-clean-environment-validation.json)。验收使用仓库导出的公开 HTTP 缓存；正式候选/深读额度仍为 80/30。

本说明的最终结果和公开摘要由后续文档提交保存，它们与被验收的代码提交是两个不同提交。核对复现范围时，应以摘要中的 `source_commit` 为准。此前以 `8cfe5930b91060f4f0154b3ddff859b5caef6df4` 加明确覆盖清单进行的两轮检查仅作为准备阶段保留，不冒充最终提交复现。

验收入口为 [`scripts/verify_clean_environment.py`](../scripts/verify_clean_environment.py)。它不修改工作区的正式数据、既有虚拟环境或代理配置，不删除既有运行。输出目录必须位于仓库 `runs/` 下且尚不存在；重跑时必须使用新目录。

## 环境与隔离方式

当前验收工具为 Python 3.12.7 和 uv 0.11.15。脚本先通过 `git archive` 保存指定提交，再提取普通文件；排除 `.env`、`.cache`、现有 `.venv`、`.git`、`runs` 等私有或生成目录，拒绝符号链接。空白配置示例 `.env.example` 可以保留，公开缓存来自版本管理内的 `data/http-cache-*`。

覆盖清单必须是 JSON 字符串数组，每项是仓库内一个明确的文件路径，例如：

```json
[
  "src/scholar_a/consumer.py",
  "scripts/verify_clean_environment.py",
  "tests/test_clean_environment.py"
]
```

脚本不自动抓取全部工作区。验收目录中的 `acceptance_report.json` 记录覆盖前后的文件哈希；`snapshot_sha256.json` 记录最终副本的全部文件哈希。公开数据、配置和测试文件同样参与记录，验收完成时再次检查快照文件未被修改。

子进程只继承启动操作系统命令所必需的少量环境变量，另外使用隔离的 HOME、临时目录和 uv 缓存。不继承 API 密钥、`PYTHONPATH`、当前虚拟环境、包索引或代理环境变量，不加载用户 uv/pip 配置。指定 `--install-proxy` 时，代理仅传给依赖安装子进程；不会写入系统或用户代理设置。

安装顺序是新建 venv、从 `requirements.lock` 同步依赖、执行 `uv pip install --no-deps -e .`。安装后逐项核对 17 个锁定依赖的版本，并检查 Python 与 `scholar_a` 实际来自隔离环境和源码副本。仓库现有 `.venv` 即使作为启动脚本的解释器，也不是被验收的运行环境。

锁文件固定了运行和测试依赖版本，但没有包文件哈希；`pyproject.toml` 的构建依赖 `hatchling>=1.26,<2` 也不是精确锁定。构建解析过程保留在 `logs/install-project.stderr.txt`。因此这里验证的是实际版本安装和公开缓存下的工程复现，不是完全封闭、长期逐字节一致的构建。

## 验收内容

依赖安装完成后，所有验收命令都经过拒绝网络连接和 DNS 查询的 Python socket 包装器，并使用 `--offline` 回放命令。命令、退出码、耗时和独立 stdout/stderr 日志写入验收目录。

1. 读取正式交接包，核对 30 条深读关系、29 个引用论文 ID、首批 5 条 LGESQL 关系。
2. 校验冻结的空回传模板，要求 30 条未开始、0 条 verified，且没有把 A 工作表当作正式 B/C evidence schema 验收。
3. 使用 `data/http-cache-round2` 回放元数据完善，要求网络尝试数为 0，候选/深读仍为 80/30，原始关系 ID、顺序、关系状态和选择标记一致，再执行 CLI 结构验证。
4. 重新导出交接包，检查补充附表按原字节保留、阅读记录不变；读取器显示正确的单篇 DOI `10.32473/flairs.36.133072`，同时保留历史 `citing_id: doi:10.32473/flairs.36`。
5. 使用 `data/http-cache-prehandoff` 回放发表与摘要补查，核对发表状态计数、6 个摘要缺口与 4 条可用补充摘要，要求网络尝试数为 0。
6. 使用 `data/http-cache-continuation` 回放本轮续查，要求零网络请求；发表核查、DOI 提案和来源响应的 `data` 内容与保存的原运行一致。原先 HTTP 404 没有成功缓存，离线时会变成缓存缺失，不伪装为同一次在线成功。
7. 创建待标注评测模板并检查就绪状态；未锁定分组时 `predict-baseline` 必须明确拒绝、退出码为 2，且不生成预测文件；没有独立人工标签时 `score` 必须以退出码 2 拒绝评分，`quality_metrics_computed` 必须为 false。
8. 在其他成员本轮修改稳定后，对最终覆盖快照运行完整 pytest。基本验收通过时，报告明确保留 `passed_basic_full_tests_pending`，不会提前宣称完整测试已通过。

缓存只能重现已保存的成功响应。原先未执行或失败的查询仍可能出现 `offline_cache_miss`；这不代表论文不存在。时间戳、新运行 ID 和网络成本字段会与原在线运行不同，不要求输出文件逐字节相同。验收只比较约定的结构、状态和队列不变量。

## 执行与最终提交复验

先在机器上安装 Git、uv 和 Python 3.12.7。脚本禁用 Python 自动下载；系统未安装该版本时应先完成正常安装。依赖安装需要能访问 PyPI；缓存回放不需要学术平台密钥。

当前未提交覆盖层的执行方式如下。`--overlay-list` 指向经过人工确认的明确清单，`--output` 换成新目录；可将 `--python 3.12.7` 替换为该版本解释器的绝对路径。

```powershell
python scripts/verify_clean_environment.py --ref 8cfe593 --overlay-list runs/本轮覆盖清单.json --output runs/clean-environment-current --python 3.12.7 --install-proxy http://127.0.0.1:7890 --full-tests
```

不需要代理时省略 `--install-proxy`。`--full-tests` 可在最初环境检查时省略；它表示尚待完整测试，并不等价于最终验收。

最终提交形成后，使用该提交 SHA，**省略覆盖清单**，重新创建环境和副本：

```powershell
python scripts/verify_clean_environment.py --ref 最终提交SHA --output runs/clean-environment-final-commit --python 3.12.7 --full-tests
```

只有该次报告为 `snapshot_kind: git_commit_snapshot` 且 `status: passed_full`，才能声称最终提交完成全新环境复验。脚本自身版本另存 `runner_sha256`，所以也可以核对执行器与所验提交是否一致。

## 本轮实际结果

初步隔离环境位于 `runs/20261206-clean-env-preflight`，报告为 `passed_basic_full_tests_pending`。实际已核对 17 个锁定依赖；读取/空模板校验通过；元数据完善回放为 0 网络尝试、3 次缓存命中；首轮补查回放为 0 网络尝试、81 次缓存命中。297 个快照文件验收后 SHA256 未改；该次尚未执行完整测试。

随后 `runs/20261206-clean-env-final-overlay-v2/acceptance_report.json` 完成了当前覆盖层的完整预检，状态为 `passed_full`，**344 项测试通过**。该目录名称中的 `final` 是运行命名，不意味着最终提交已冻结：实际身份仍是 `git_commit_plus_explicit_overlay`，基线 `8cfe593`，75 个明确覆盖文件，共 359 个快照文件。快照清单 SHA256 为 `0379ddb209469f4ace040c7dd50907cea33290112931d6e67c6c256320bd08d5`。

本次重新导出的附表字节和阅读记录一致，修正 DOI 定位通过；三种回放均为 0 次网络尝试，缓存命中依次为 3、81、42 次。续查的三份核心 `data` 与保存结果一致。24 条评测样本仍全部待标注、未生成预测；分组未锁定，`score` 按预期拒绝评分。全部快照文件验收后未改；运行时解析的构建后端为 hatchling 1.33.0，其余实际构建版本也记录在报告内。

在此之前保留了一次失败运行 `runs/20261206-clean-env-final-overlay`：验收包装器使用 `runpy` 时遗漏了直接运行脚本会设置的同目录导入路径，导致续查脚本无法导入同级工具。已修复包装器并加入回归测试，v2 从另一全新环境重新执行，未删除或覆盖失败记录。

随后完成的保守预测入口和验收失败记录补强不在这次 344 项预检的结论中。复现脚本现在也会检查未锁分组时预测入口的明确拒绝行为；初始化失败、命令超时和人工中断均记录终态，超时保留可取得的部分命令输出。

最终以 `--ref 2b946d298ae2a16281255f21513555518cfdd99f`、不传 `--overlay-list`、新目录及 `--full-tests` 实际执行。详细记录留在本机 `runs/20261206-clean-env-2b946d2/acceptance_report.json`；公开摘要省略绝对路径和完整日志，保留完整本地报告 SHA256、源码与执行器 SHA256、每一步的预期/实际退出码、依赖版本和关键相等断言。

该次结果为 `snapshot_kind: git_commit_snapshot`、`status: passed_full`，**353 项测试通过，0 项失败**。17 个锁依赖版本一致，执行器字节与提交内版本一致，360 个源码/数据快照文件验收后未变。三种缓存回放分别命中 3、81、42 次，全部为 0 次网络尝试；交接附表字节、阅读记录、修正 DOI 定位、原 80/30 队列和续查三份核心数据的断言通过。

未锁分组时，保守预测入口退出码为 2，且未生成预测文件；24 条样本仍全部待人工标注，评分入口也以退出码 2 拒绝生成质量分数。测试中的合法锁定/预测/评分情形使用测试夹具，不能计作真实人工金标准或课程性能结果。

即使全部工程验收通过，也不证明文献引用用途、正负评价、引用者头衔或最终课程得分。B 尚需实际阅读正文，B/C 尚需落实正式证据模型；人工参考标签未完成时不能据此报告质量分数。
