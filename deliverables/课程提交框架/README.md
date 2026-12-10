# 作业提交与复现入口

主运行固定为 2026-12-08 的 `c-full-real-1208`，使用 A 的 `20261206-enriched`、[四篇代表作与阅读队列](../../handoff/20261206-member-b/)。文献检索截止为 12 月 5 日。按作业第 14 周周日 24:00 与交大秋季校历，预计截止为 **12 月 20 日周日 24:00（北京时间）**；课程平台若有调整，以教师通知为准。[上海交大教学校历](https://www.jwc.sjtu.edu.cn/jxxl/bnxlst.htm)

| 提交项 | 文件与用途 |
|---|---|
| 课程设计报告 | [课程设计报告 LLM 智能体版 PDF](01_课程设计报告/课程设计报告初稿-LLM智能体版.pdf)（含四组对照表与两张 Nature 规范图表）；[TeX 源文件](01_课程设计报告/课程设计报告初稿.tex)。详细分工、协作日志与 AI 使用见[成员 C 交接报告](../../docs/成员C交接报告.md)与[AI 使用报告](../../docs/AI使用报告.md)。 |
| LLM 智能体真实运行与四组评测 | [四组模型横向对照汇总](02_系统输出与证据/LLM智能体运行/四组模型横向对照汇总.json)、[Qwen3.8-27B v2 推荐主模型输出](02_系统输出与证据/LLM智能体运行/c-full-llm-qwen-v2/)、[DeepSeek V4 Flash v2 输出](02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v2/)、[DeepSeek v1 消融对照](02_系统输出与证据/LLM智能体运行/c-full-llm-deepseek-v1/)。 |
| 离线多模型可视化看板 | 双击即用的零 CDN 离线看板[可视化看板/index.html](02_系统输出与证据/可视化看板/index.html)（服务模式 `/dashboard/`），支持顶部一键切换 `Qwen3.8-27B v2` 与 `DeepSeek V4 Flash v2`，含影响力总览、交互关系图谱、语境自动高亮、69 张原文截图灯箱溯源与四组模型对比。 |
| 原始规则基线输出 | [4 份运行报告](02_系统输出与证据/原始调研报告/)、[30 条原始证据](02_系统输出与证据/原始证据表.csv)、[80 条覆盖](02_系统输出与证据/80条候选覆盖.csv)、[运行摘要与过程](02_系统输出与证据/档案/provenance/)（保留 `c-full-real-1208` 原始字节作对照基准）。 |
| 核验与修订 | 双击[关系核验入口](02_系统输出与证据/关系核验/index.html)（全部 32/32 条人工核验已落盘），另有[A 的 24 张冻结卡](02_系统输出与证据/A24/index.html)与[整合调研报告初稿 PDF](02_系统输出与证据/整合调研报告/原始调研报告初稿.pdf)。 |
| 代码与复现 | 仓库根目录的 `src`、`scripts`、`configs`、`schemas`、`tests`、`requirements-c.lock`、[.env.example](../../.env.example) 与[同伴交付清单与端到端复现指南](../../docs/成员C同伴交付清单与复现指南.md)（含无 API Key 与自有 Key 跑通步骤）。 |
| 课堂 PPT | [课堂汇报-学术影响力调研智能体.pptx](04_课堂汇报/课堂汇报-学术影响力调研智能体.pptx)（同步至 [课堂案例.pptx](04_课堂汇报/课堂案例.pptx)）：基于 `ppt-master` 生成的 8 页原生可编辑 DrawingML 演示稿（附中文演讲稿）。 |

## 从分支打开

下载或克隆分支后，本地双击 HTML 即可看截图、选代表作、展开全部候选、保存决定并导出。GitHub 网页上的 HTML 源码视图不能执行交互。浏览器记录与浏览器、打开方式和材料版本有关；换机前先导出 JSON。请在同一个入口完成整轮人工核验。档案服务里的既有批注表和本轮导出的验收决定分别保存。

在 Windows PowerShell 的仓库根目录执行以下命令可打开档案服务。如果机器上已有项目环境，可复用同一个 Python 3.12 解释器。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-c.lock
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m scholar_c.app --port 8765
```

[档案服务](http://127.0.0.1:8765)可浏览正式发现池与分页实验。[本轮验收工作台](http://127.0.0.1:8765/audit/)可看逐条截图和译意。也可以直接从 B 的原生输出重建一份离线报告：

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe scripts/member_c_dashboard.py "deliverables/课程提交框架/02_系统输出与证据/档案/provenance" "runs/inspect-dec08"
.\.venv\Scripts\python.exe scripts/validate_c_delivery.py
```

要重跑老师输入 → A → B → C，请先恢复与原档案摘要相同的 PDF。可从原项目恢复缓存，其他电脑使用第二条公开下载命令，两种任选其一。公开来源可能限流或换版，程序会逐条报告恢复情况。截图和原始运行证据已随 Git 分支提供。每次复跑输出到新目录，当前缓存和时限可改变可读数量。统计主运行时仍读 12 月 8 日摘要。

```powershell
.\.venv\Scripts\python.exe scripts/restore_reading_cache.py --source-cache "D:\NLP_team_proj\NLP-Team-Project\.cache\fulltext"
# 或使用公开来源
.\.venv\Scripts\python.exe scripts/restore_reading_cache.py --download
powershell -ExecutionPolicy Bypass -File scripts/replay_member_c_demo.ps1
```

课程报告、截图与数据均保留版本边界。关系意见从 JSON 重新渲染可运行 `python scripts/render_member_c_review.py`。截图的来源 URL、文件 SHA-256、原始 PDF 页和裁切坐标均在同目录的 `关系意见.json`。原始 PDF、摘页与 A24 主源原件已随分支归档，可按哈希回查。

[当前剩余工作与接续清单](../../docs/成员C剩余工作规划.md) · [30 条验收意见表](../../docs/成员C-30条逐项验收意见.md) · [调研报告整合初稿](02_系统输出与证据/整合调研报告/原始调研报告初稿.pdf) · [调研报告 TeX](02_系统输出与证据/整合调研报告/原始调研报告初稿.tex)


## 核验意见写入项目文件

在仓库根目录运行 powershell -ExecutionPolicy Bypass -File scripts/start_member_c_assistant.ps1，然后访问 http://127.0.0.1:8765/audit/。脚本优先使用仓库 .venv，在当前本地目录也可复用原克隆已安装的环境。每条“保存本条决定”写入：

- 02_系统输出与证据/关系核验/人工验收/当前核验记录.json
- 同目录 核验记录.sqlite，保留逐次修改和材料版本

以上路径相对于本提交目录。直接双击 HTML 时，可点击“关联本地保存文件夹”让 Edge 写出 JSON。若浏览器限制文件夹 API，请使用本地服务；“导出本机验收记录”仍可作为备份。旧版浏览器意见会找回并提示复看；从直接文件模式转到服务时，可导入 JSON 后逐条保存。只有本版实际选择纳入的句子进入已验收报告。

本轮增加 X01（G3R → LGESQL）和两类高价值筛选、可说明的展示排序。[AI 使用报告](../../docs/AI使用报告.md)记录真实的用户反馈、检索取证和实现过程。六位合作者的身份、荣誉主源及新追查日志见 02_系统输出与证据/高价值证据/。完整报告从档案服务“生成调研报告”进入，自动读取本版已验收意见，并对追加关系单列计数。

课程报告最新 PDF 为 01_课程设计报告/课程设计报告初稿-高价值核验版.pdf，源文件仍为同目录课程设计报告初稿.tex。旧 PDF 被阅读器占用时保留，最新版已另存，8 页正文、10 页总计。

## 修改最终引用意图标签

每条关系可修改“最终引用意图标签”、目标方法实际采用情况、证据位置与结论文字。E03 建议为正向评价，实际采用情况为明确未采用，分别对应第 5 页与第 3 页。纳入前勾选标签、证据和结论一致性确认，保存后进入修订记录与自动报告。用途未知单独选择。原 B 标签保留用于比较最终修正。
