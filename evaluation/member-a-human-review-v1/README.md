# 成员 A 人工核验包

本包为成员 C 等实际复核者准备材料入口和空白记录卡。全部 24 项人工标签仍待填，未生成质量分数。

分组状态：`locked`，开发 18 项、保留 6 项。
保留组仅含直接引用 4 项、去重 1 项、文献粒度 1 项；身份和日期没有保留案例，不能据此声称五任务的保留集泛化。元数据此前已被查看，本包不构成全新独立盲测集。

## 使用顺序

1. 负责人确认并锁定分组，在看保留组人工结论之前冻结独立预测。本工具不读预测文件，不替代负责人对冻结顺序的确认；proposed 状态时请先停止标签填写。
2. 复核者只使用本包的问题、材料入口及自己实际取得的主源进行核查。暂不要阅读系统预测、机器判断或历史审计结论。开发组/保留组均保留真实访问过程。
3. 复制本包到个人工作目录，再按逐案例卡填写实际证据、标签、复核者与时间；可填写 Markdown 卡片，也可填写 annotations.json 的个人副本。保留仓库初始核验包及 manifest 不变。
4. [规范 pending 模板](<../member-a-review-working-20261206/annotations.json>)与本包 annotations.json 是同一初始模板的副本，均不直接覆盖。C 回传个人填写副本后，A 按原意转录/核验，另存为 `../member-a-review-working-20261206/annotations-reviewed-v1.json`，由 C 确认后作为唯一计分输入；回传副本是中间材料，不另立第二份真值，助手不替人作出判断。
5. completed 项必须有真实复核者/时间/标签/逐字段证据；无法确定时填对应未知枚举，记录查过的材料或失败过程。全部 24 项完成并通过校验后才正式评分。

## 逐案例入口

### 开发组

- [identity-01 · 学者身份](cases/identity-01.md)
- [identity-02 · 学者身份](cases/identity-02.md)
- [identity-03 · 学者身份](cases/identity-03.md)
- [direct_relation-02 · 直接引用关系](cases/direct_relation-02.md)
- [direct_relation-03 · 直接引用关系](cases/direct_relation-03.md)
- [direct_relation-04 · 直接引用关系](cases/direct_relation-04.md)
- [direct_relation-08 · 直接引用关系](cases/direct_relation-08.md)
- [deduplication-01 · 作品与关系去重](cases/deduplication-01.md)
- [deduplication-02 · 作品与关系去重](cases/deduplication-02.md)
- [deduplication-03 · 作品与关系去重](cases/deduplication-03.md)
- [deduplication-04 · 作品与关系去重](cases/deduplication-04.md)
- [date_order-01 · 版本与日期顺序](cases/date_order-01.md)
- [date_order-02 · 版本与日期顺序](cases/date_order-02.md)
- [date_order-03 · 版本与日期顺序](cases/date_order-03.md)
- [date_order-04 · 版本与日期顺序](cases/date_order-04.md)
- [publication_scope-01 · 文献粒度](cases/publication_scope-01.md)
- [publication_scope-02 · 文献粒度](cases/publication_scope-02.md)
- [publication_scope-03 · 文献粒度](cases/publication_scope-03.md)

### 保留组

- [direct_relation-01 · 直接引用关系](cases/direct_relation-01.md)
- [direct_relation-05 · 直接引用关系](cases/direct_relation-05.md)
- [direct_relation-06 · 直接引用关系](cases/direct_relation-06.md)
- [direct_relation-07 · 直接引用关系](cases/direct_relation-07.md)
- [deduplication-05 · 作品与关系去重](cases/deduplication-05.md)
- [publication_scope-04 · 文献粒度](cases/publication_scope-04.md)

## 填写规则

`labels` 对象要含原任务 `task`；其余闭集字段见每张卡。未知不能用 false 代替。`evidence.supports_fields` 覆盖卡片列出的每个评分字段，task、版本 ID 与 version_note 不列入评分字段。
证据类型：primary_record 为原始官方书目/平台记录，primary_text 为正文，access_attempt 为真实访问失败记录。确定标签须有主源，不能只靠失败记录。
每条证据需记录 URL 或原始文件、locator、observation、rationale、supports_fields、accessed_at；本地文件再附 SHA-256，JSON 可附 JSON Pointer。访问时间不得晚于复核完成时间。
引用关系应核对参考文献/正文，不能把数据库边当作人工答案。下载入口、版本关联、姓名匹配均只是核查线索。本包未执行联网验证，也没有复制任何预测标签或机器审计结论。
`packet.json` 保存链接来源与原始响应定位；`manifest.json` 保存本包文件哈希。它们只用于材料追溯，本身不充当人工主源。
