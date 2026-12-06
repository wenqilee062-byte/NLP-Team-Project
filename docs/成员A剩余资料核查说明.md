# 成员 A 剩余资料有界核查

2026-12-06。本次只处理先前明确的 9 个 DOI 提案和 2 个摘要字段缺口，不扩展到所有发表记录或新增正式论文。**9 个提案均获得可用的附加定位依据；2 个正式版摘要字段仍未从所查 API 取得。** 已为其中 1 个深读对象找到另一个预印本入口，并保留另一篇的机构摘要阅读页。未迁移正式 ID、未更换 80/30 队列，也没有新增人工标签。

## 1. 九个 DOI 提案的处理结果

本次复用已有 Crossref 出版登记记录与 DataCite 的 arXiv 原始登记记录：核对准确 DOI、原 arXiv 标识、标准化题名和完整有序作者名单，而不是只检查“Lu Chen”同名作者。9 个提案均通过这一**文献定位**检查，状态为 `accepted_locator`；每项保留原 `paper_id`、附加 DOI、来源 URL、原始 JSON 定位、源文件哈希及明确限制。

- CSS：`arxiv:2305.15891` → `10.18653/v1/2023.findings-acl.435`。
- SciEval：`arxiv:2308.13149` → `10.1609/aaai.v38i17.29872`。
- ACT-SQL：`arxiv:2310.17342` → `10.18653/v1/2023.findings-emnlp.227`。
- LET：`arxiv:2102.12671` → `10.1609/aaai.v35i15.17592`。
- Deep Reinforcement Learning for On-line Dialogue State Tracking：`arxiv:2009.10321` → `10.1007/978-981-99-2401-1_25`。
- Robust Spoken Language Understanding with RL-based Value Error Recovery：`arxiv:2009.03095` → `10.1007/978-3-030-60450-9_7`。
- Structured Hierarchical Dialogue Policy with Graph Neural Networks：`arxiv:2009.10355` → `10.1007/978-981-99-2401-1_24`。
- Dual Learning for Dialogue State Tracking：`arxiv:2009.10430` → `10.1007/978-981-99-2401-1_26`。
- Jointly Encoding Word Confusion Network and Dialogue Context with BERT for Spoken Language Understanding：`arxiv:2005.11640` → `10.21437/interspeech.2020-1632`。

`accepted_locator` 表示可以用该 DOI 作为查找同题名、同作者序列材料的附加入口，**不表示正文逐字等价、出版日期可以互换、已解决陈露同名身份问题或人工已复核**。4 个 Springer 标识在登记记录中属于章节，其中 3 条正式登记年为 2023、对应预印本为 2020；不能把章节 DOI 的日期回填为预印本日期。当前没有利用这种日期差异判定引用先后。

另发现 SciEval 的原候选作者字段含 `Zhe-Wei Shen`，Crossref 与 DataCite 均写 `Zhennan Shen`；`Bao-Cai Chen` 与 `Baocai Chen` 属于标准化后相同的写法。已原样保存三方姓名，标记原始姓名不一致，不通过猜测改写正式作者字段或声称完成作者身份认证。

结果见[定位附表](../data/20261206-remaining-metadata-check/locator_supplements.json)。原有出版元数据取得数仍按此前 50 条口径保留，不将 9 个附加入口直接加成 59 条已人工核实记录。该附表独立提供给 A/B/C；现有交接导出程序不自动合并它。

## 2. 两条摘要缺口的实际结果

深读对象 `10.1016/j.autcon.2026.107064` 和非深读候选 `10.1016/j.knosys.2024.112754`，本轮各向 OpenAlex、Semantic Scholar 请求一次准确 DOI 详情。4 个响应均成功，DOI 与题名核对一致，但摘要字段为空；先前保存的两条 Crossref 正式记录也未提供摘要。**这是所查 API 没有可入库摘要，不是摘要或论文不存在。**

对于非深读候选，重新打开了[延世大学成果页](https://yonsei.elsevierpure.com/en/publications/multi-domain-dialogue-state-tracking-via-dual-dynamic-graph-with-/)，摘要区、对应 DOI 和 2025-01-10 出版日期均可查看。B 可以从这一机构入口阅读。页面内容只保留短中文辅助概括与定位，没有复制完整摘要到冻结字段，不把网页可读状态计为已下载全文。

深读对象的两种[出版页入口](https://www.sciencedirect.com/science/article/pii/S0926580526003055)本轮仍未能通过阅读工具直接打开。搜索另找到[SSRN 5781602](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5781602)，其 DOI 为 `10.2139/ssrn.5781602`。一次准确 DOI 的 Crossref 查询成功，题名与正式材料对应、6 名作者集合相同，但作者顺序不同；正式记录首位是 Qiujing Pan，预印本首位是 Guangcan Sun。两处原始登记的关系字段均未给出明确版本关联，该预印本的 Crossref 摘要也为空，SSRN 页面直接打开失败。

因此新入口仅标记为 `related_preprint_candidate`，由 B 后续核对实际可取得版本。它不填入正式版摘要、不证明已经取得全文或引用证据。作者顺序及原始来源对照见[预印本比较](../data/20261206-remaining-metadata-check/preprint_comparison.json)；所见网页入口、失败及短概括见[网页核查记录](../data/20261206-remaining-metadata-check/web_source_checks.json)。

结合既有附表的摘要数量仍为候选 **78/80**、深读 **29/30**；原正式核心字段和既有补充文件全部不变。这个有界核查已经执行完成，外部材料缺失作为明确未知保留，不以无限增加平台查询来强行补齐。

## 3. 消耗、停止条件与离线复算

- API：预先固定 **5 个操作**，实际 **5 次请求全部成功**，缓存命中 0，重试 0。保护上限为 30 请求/300 秒，但没有为了用满额度重复查询。复用的旧 Crossref/DataCite 记录不记为新请求，原始获取时间保持不变。
- 网页：2 次搜索、4 次直接打开，共 **6 次操作**；直接打开成功 1、失败 3，未超过 12 次上限。搜索索引可见摘要内容不等于成功打开原出版页。
- 停止：两个准确 DOI 的所查 API 摘要字段为空，出版方/SSRN 打开失败，机构阅读入口已保留。固定来源计划已完成，不绕过登录、付费或访问控制，也不持续重试。
- 模型调用 0；平台账单/额度扣减未测，货币成本保留未知。独立人工标签新增 0。

工具为[resolve_remaining_metadata.py](../scripts/resolve_remaining_metadata.py)。它拒绝已有输出目录；离线模式不加载 `.env`，先检查输入与成功缓存的 SHA-256，再生成新的核查结果：

```powershell
.venv\Scripts\python.exe scripts/resolve_remaining_metadata.py --output runs/remaining-metadata-replay-new --cache-dir data/20261206-remaining-metadata-check/http-cache --offline
```

本次离线回放为 **0 网络请求、5 次缓存命中**，定位附表、摘要检查、原始来源响应三份结果与真实运行内容一致，见[回放验证](../data/20261206-remaining-metadata-check/offline_validation.json)。网页核查是另存的观测，不会由 API 回放伪装为重新浏览。后续线上失败若无成功缓存，离线会明确表现为缓存缺失，不声称重现了原 HTTP 失败。

针对性测试覆盖完整作者序列/标识/题名不符时拒绝确认、保留原姓名差异、摘要对象绑定、禁止覆盖、源和缓存篡改拒绝，以及实际缓存回放时禁止网络和 `.env` 读取。其他模块及最终全套测试由总体验收另行记录。
