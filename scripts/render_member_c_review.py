"""Render the portable reading desk from the reviewed relationship and candidate tables."""
import csv
import hashlib
import json
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from scholar_c.review_labels import LABEL_NAMES

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "deliverables/课程提交框架/02_系统输出与证据"

def main():
    folder = EVIDENCE / "关系核验"
    payload = (folder / "关系意见.json").read_bytes()
    cases = json.loads(payload)
    with (EVIDENCE / "80条候选覆盖.csv").open(encoding="utf-8-sig", newline="") as source:
        candidates = list(csv.DictReader(source))
    by_pair = {(r["target"], r["citing"]): r for r in cases}
    assert len(by_pair) == len(cases) and len(candidates) == 80
    assert len([c for c in cases if c.get("review_scope", "original_queue") == "original_queue"]) == 30
    for row in candidates:
        match = by_pair.get((row["target"], row["citing"]))
        row["code"] = match["code"] if match else ""
    env = Environment(loader=FileSystemLoader(ROOT / "src/scholar_c/templates"), autoescape=select_autoescape())
    rendered = env.get_template("review_desk.html").render(
        cases=cases, candidates=candidates, revision=hashlib.sha256(payload).hexdigest(),
        names={r["target"]:r["target_name"] for r in cases},
        label_names=LABEL_NAMES,
        roles={"passage":"核对片段","reference":"对应书目","appraisal":"另处评价","setup":"实验设置","results":"实验表","original":"B 程序最初命中","appendix":"附录机制"},
    )
    (folder / "index.html").write_text(rendered, encoding="utf-8")
    shutil.copyfile(ROOT / "src/scholar_c/templates/review_desk.js", folder / "review_desk.js")

if __name__ == "__main__":
    main()
