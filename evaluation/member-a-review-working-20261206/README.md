# 成员 A 本轮人工评测工作目录

经确认：沿用 24 例的 **18 例开发集＋6 例留出集**，由**成员 C 主核验**。这表示职责安排，尚不表示 C 已接收材料或完成核验。

本目录是本轮规范工作目录。原始参照及初始模板保留不变。

- `split-lock.json`：已锁定分组；记录的是已确认的分组安排，由 Codex 写入，不能表述为 C 已审核通过。
- `predictions-baseline.json`：锁定后生成的 24 项真实规则基线预测。生成过程只读取冻结参照和独立分组文件，未读取人工标签。**人工核验人完成标签前不要查看此文件。**
- `annotations.json`：供 C 完成的规范人工标注文件，目前 24 项均为 pending。
- `readiness.json`：已验证分组和预测齐备；剩余阻塞仅为人工标注待完成，没有计算质量分数。
- `predictions.json`：`prepare` 自动保留的空白预测模板，不是本轮计分输入；本轮计分明确使用 `predictions-baseline.json`。

人工核验材料已另存于 [不含预测的核验包](../member-a-human-review-v1/)。只将该包交给核验人即可；其中的待填标注副本完成后由成员A校验并保存为本目录下的新版本，不覆盖冻结的初始 pending 文件，不修改分组或预测文件。

请先核对原始来源，再填写实际复核者、时间、标签及逐字段证据；查不到时使用相应未知标签并记录实际访问过程。不要把 AI 辅助结论或数据库状态复制为人工答案。填写说明见[交接报告·人工核验与评测](../../docs/成员A交接报告.md#evaluation)。

6 个留出案例仅覆盖直接引用关系 4 例、去重/版本 1 例和文献粒度 1 例；身份和日期仅有开发案例。样本是有目的抽取，元数据及部分案例此前已被开发过程查看，不能称为全新独立盲测集，也不能由其分数推断全网召回率或五类任务的整体泛化性能。

完成后把人工结果另存为 `annotations-reviewed-v1.json`，使用以下命令；若文件尚未齐备，程序拒绝质量计分：

```powershell
.venv\Scripts\python.exe scripts/evaluate_member_a.py check --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-20261206/annotations-reviewed-v1.json --predictions evaluation/member-a-review-working-20261206/predictions-baseline.json --output runs/member-a-readiness-reviewed-01.json
.venv\Scripts\python.exe scripts/evaluate_member_a.py score --reference evaluation/member-a-reference-v1.json --annotations evaluation/member-a-review-working-20261206/annotations-reviewed-v1.json --predictions evaluation/member-a-review-working-20261206/predictions-baseline.json --output runs/member-a-evaluation-reviewed-01.json
```

输出路径必须不存在。评分按分区、任务和子字段分别输出，连同人工未知率、预测弃答率、整数分母和错误证据一起解释，不汇成误导性的单一总分。
