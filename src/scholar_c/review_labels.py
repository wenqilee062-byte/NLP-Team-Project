"""Reader-facing names for B's shared citation-intent vocabulary."""
LABEL_NAMES = {
    "positive_appraisal": "正向评价",
    "method_use": "方法采用",
    "method_extension": "方法扩展",
    "resource_reuse": "资源复用",
    "background": "背景介绍",
    "limitation": "局限或批评",
    "baseline_comparison": "基线或性能比较",
}
MAIN_LABELS = {"positive_appraisal", "method_use", "method_extension"}


def validate_labels(data):
    labels = data.get("final_labels")
    adoption = data.get("adoption_status", "unknown")
    if labels is not None and (not isinstance(labels, list) or not labels or
                               any(not isinstance(v, str) or v not in LABEL_NAMES for v in labels) or
                               len(labels) != len(set(labels))):
        raise ValueError("最终标签须使用闭集，可用 null 表示用途未知")
    if adoption not in {"used", "not_used", "unknown"}:
        raise ValueError("实际采用状态无效")
    if adoption == "not_used" and set(labels or []) & {"method_use", "method_extension"}:
        raise ValueError("明确未采用与方法采用或扩展标签冲突")
    if data["decision"] == "验收并纳入主结论":
        if not set(labels or []) & MAIN_LABELS:
            raise ValueError("主结论需要明确正评、方法采用或扩展标签")
        if data.get("labels_consistent") is not True or not isinstance(data.get("evidence_locator"), str) or not data["evidence_locator"].strip():
            raise ValueError("请填写证据位置，并确认标签与结论一致")
    return labels, adoption
