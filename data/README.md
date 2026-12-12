# 数据目录索引

成员A全部工作结论、计数口径、操作与复现说明统一见[成员A交接报告](../docs/成员A交接报告.md)。本页仅列数据入口。

最新接续材料：[20261213-member-a-followup](20261213-member-a-followup/)保存成员A对成员B/C固定提交的元数据反馈、A24接收检查、结构与成绩复算、换行兼容修复及479项测试记录。真实人工确认待补齐，暂定复算不替代正式成绩。

新增拓展：[20261213-open-source-reuse](20261213-open-source-reuse/)保存LGESQL与ShadowGNN的2个官方资产、5条开源调查记录、固定源码与论文快照、4对文件比较、作者名单交集和旧仓库重定向证据。主采集36份响应，补查2份；`findings.json`为分级结果，`findings.csv`供查阅，`file-comparisons.json`为离线结果。属于AI辅助来源核查，人工复核待完成；不替换原177/80/30队列或24例评测。完整结论与复现见[交接报告第十三节](../docs/成员A交接报告.md#open-source-reuse)。

## 正式交付

- [20261206-enriched](20261206-enriched/)：唯一正式来源，run_id为20261206-enriched，父运行20261205-enhanced；包含身份、四篇代表作、177条发现关系、80条候选、30条深读标记与审计记录。
- [成员B交接包](../handoff/20261206-member-b/README.md)：30条阅读关系、其中5条LGESQL pilot、未开始工作表、时间注释及摘要/DOI纠错附表。
- [文献类型与版本审计](20261206-candidate-quality-audit.json)：逐条来源类型、日期精度、标识与定位疑点。
- [成员C人工核验包](../evaluation/member-a-human-review-v1/README.md)：不含系统预测的24例材料；冻结参照与规范工作目录见交接报告。

## 来源补查与公开缓存

- [集中资料核查](20261206-prehandoff-metadata/)与[缓存](http-cache-prehandoff/)。
- [出版资料续查](20261206-metadata-continuation/)与[缓存](http-cache-continuation/)。
- [最后一次定位与摘要核查](20261206-remaining-metadata-check/)：9个附加DOI定位与2条摘要缺口的来源入口，独立附表不自动并入正式交接。
- [首轮缓存](http-cache/)与[第二轮缓存](http-cache-round2/)：公开成功响应，用于离线复现；失败与缓存缺失分别记录。

## 实验快照

- 历史三策略：[baseline](20261205-baseline/)、[multisource](20261205-multisource/)、[enhanced](20261205-enhanced/)、[对照](comparison.json)、[共同响应核对](source_audit.json)。
- [分页实验](20261206-paged-experiment/)、[发现深度对照](20261206-discovery-depth-comparison.json)、[排序对照](20261206-ranking-policy-comparison.json)。
- [固定快照重复实验](20261206-controlled-experiments-v1/)与[首次预热失败记录](20261206-controlled-experiments/)。
- [真实接口成本](20261206-api-cost-experiment/)、[等请求预算](20261206-equal-request-experiment/)、[作品族分析](20261206-work-family-analysis/)、[新实验离线复算](20261206-offline-experiment-replay/)。

实验不替换正式队列，不增加成员B阅读额度；全部原始响应、运行条件与失败记录保留。

## 验证记录

- [全新环境核心验收](20261206-clean-environment-validation.json)与[交付检查](20261206-closeout-validation.json)。
- [评测与实验验证](20261206-evaluation-experiment-validation.json)与[最近独立收尾验证](20261206-independent-closeout-validation.json)。

验证JSON中的旧文档路径和哈希属于当时Git快照，保留原值；当前说明统一使用交接报告。历史文件和冻结评测不可覆盖，复跑使用新目录。
