# 规则基线 vs 致远一号 LLM 智能体对照评测报告

生成时间：2026-12-09T18:12:44.178385Z。评测分母固定为原始 30 条深读队列（队列外自主追查单列说明）。
当前标注基准状态：`hybrid_with_provisional_audit`（人工已落盘 26/30，暂以核验参考补齐 4 条）。

## 一、核心指标对照

| 评测维度 | B 确定性规则基线（LLM=0） | 致远一号 LLM 智能体（deepseek-chat） | 变化 |
|---|---|---|---|
| 正文成功定位（30 条分母） | 20/30 (66.7%) | 26/30 (86.7%) | +6 条 |
| 30 条标签完全匹配率（Exact Match） | 5/30 (16.7%) | 21/30 (70.0%) | +16 条 |
| 多标签 Micro-F1（已知用途项） | 23.1% (P=27.3%, R=20.0%) | 78.0% (P=79.3%, R=76.7%) | 显著提升 |
| 多标签 Macro-F1 | 24.0% | 61.5% | 显著提升 |
| 核心主结论纳入 F1（`include_in_main`） | 0.0% (TP=0, FP=0) | 75.0% (TP=3, FP=0) | 从 0 跑通闭环 |
| 高价值标签误报数（非高价值判作采用/正评） | 4 例 | 0 例 | 降幅 4 例 |
| 未知/待核实项正确拒判 | 3/3 | 3/3 | 保持诚实拒判 |
| 队列外二手线索自主追查 | 0 条 | 1 条（自动追查 G3R） | 新增自主二跳能力 |
| 模型调用与资源消耗 | 0 次 / 0 tokens | 28 次新调用（缓存命中 0） / 69119 tokens | 可控低成本 |

## 二、典型核心案例与反例逐项对比

| 编号 | 目标作 | 基准标签 | 规则基线预测 | LLM 智能体预测 | 主结论纳入（规则 → LLM） |
|---|---|---|---|---|---|
| E01 | LGESQL | `background` | `limitation, resource_reuse` | `background` | False → **False** |
| E02 | LGESQL | `method_extension, method_use, positive_appraisal` | `method_use` | `baseline_comparison, method_use` | False → **True** |
| E03 | LGESQL | `positive_appraisal` | `method_use` | `background, positive_appraisal` | False → **False** |
| E05 | LGESQL | `baseline_comparison` | `baseline_comparison, positive_appraisal, resource_reuse` | `baseline_comparison` | False → **False** |
| E13 | StateNet | `unknown` | `unknown (partial)` | `unknown (partial)` | False → **False** |
| E15 | Schema-Guided | `background` | `resource_reuse` | `background` | False → **False** |
| E16 | Schema-Guided | `background` | `resource_reuse` | `background` | False → **False** |
| E18 | Schema-Guided | `baseline_comparison` | `limitation, method_use` | `background, baseline_comparison` | False → **False** |
| N02 | LGESQL | `unknown` | `unknown (full_text_unavailable)` | `unknown (full_text_unavailable)` | False → **False** |
| N04 | StateNet | `method_use` | `unknown (citation_not_located)` | `method_use` | False → **True** |
| N08 | ShadowGNN | `background` | `unknown (budget_stopped)` | `unknown (citation_not_located)` | False → **False** |
| N09 | ShadowGNN | `positive_appraisal` | `unknown (budget_stopped)` | `positive_appraisal` | False → **True** |
| N10 | ShadowGNN | `unknown` | `unknown (budget_stopped)` | `unknown (citation_not_located)` | False → **False** |

## 三、结论摘要

确定性规则基线虽能验证抓取、解析与日志框架，但受限于单点命中与词面匹配，存在明显的否定词误判（如 E03）、缩写混淆（E16/E18）、合引误判（E15）与漏检（N04/N09），且自动纳入主结论为 0。
接入交大“致远一号” `deepseek-chat` 并升级全篇多页定位、知名学者荣誉核验与二手引用自主追查后，智能体系统实现了端到端自主语义判断与高价值证据发掘，在不泄漏人工标签的前提下大幅提升分类精度与主结论召回率。
