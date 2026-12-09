"""Generate an offline inspection report directly from A's handoff and B's native files."""
import argparse
import csv
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import pymupdf
from jinja2 import Environment, FileSystemLoader, select_autoescape
from scholar_a.consumer import read_handoff
from scholar_b.cli import validate_artifacts


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def build(run, out, notes, handoff=Path("handoff/20261206-member-b"), source=Path("data/20261206-enriched")):
    package = read_handoff(handoff)
    e, p = run / "evidence.json", run / "process_log.json"
    validation = validate_artifacts(e, p, handoff)
    ev, log = load(e), load(p)
    if ev["run_id"] != log["run_id"] or ev["run_id"] != package.run_id:
        raise ValueError("Input run IDs differ")
    key = lambda row: (row["paper_id"], row["citing_id"])
    records = {key(r): r for r in ev["data"]}
    expected = {(r.target_paper_id, r.citing_id) for r in package.reading_queue}
    if set(records) != expected or any(r["source_run_id"] != package.run_id for r in records.values()):
        raise ValueError("Reading queue or source run mismatch")
    steps = {}
    seen = set()
    for event in log["data"]:
        pair = event["target_paper_id"], event["citing_id"]
        if pair not in records or event["step_id"] in seen or (event["evidence_id"] and event["evidence_id"] != records[pair]["evidence_id"]):
            raise ValueError("Invalid process reference")
        seen.add(event["step_id"])
        steps.setdefault(pair, []).append(event)
    pdfs = {}
    titles = {(r.target_paper_id, r.citing_id): r.title for r in package.reading_queue}
    rows = []
    for pair, row in records.items():
        item = dict(row, title=titles[pair], steps=steps.get(pair, []), local_pdf=None, note=None)
        if row["source_url"] and row["quote"]:
            cache_key = hashlib.sha256(row["source_url"].encode()).hexdigest()
            path = Path(".cache/fulltext") / (cache_key + ".pdf")
            if path.is_file():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                if digest != load(path.with_suffix(".json"))["sha256"]:
                    raise ValueError("Cached PDF digest mismatch")
                with pymupdf.open(path) as doc:
                    page = row["position"]["pdf_page"]
                    text = " ".join(doc[page-1].get_text().split()) if page and 1 <= page <= len(doc) else ""
                item.update(local_pdf=Path(os.path.relpath(path, out)).as_posix(), sha256=digest,
                            quote_found=" ".join(row["quote"].split()) in text)
                pdfs[row["source_url"]] = digest
        review = notes.get("|".join(pair))
        if review and (not review.get("sha256") or review.get("sha256") == item.get("sha256")):
            item["note"] = review["text"]
        rows.append(item)
    pool = load(source/"citing_papers.json")
    if pool["run_id"] != package.run_id:
        raise ValueError("Candidate pool and handoff run IDs differ")
    candidates = pool["data"]
    targets = []
    for paper in package.representatives:
        group = [r for r in rows if r["paper_id"] == paper.paper_id]
        targets.append(dict(id=paper.paper_id,title=paper.title,reason=paper.selection_reason,
                            candidates=sum(bool(r["candidate_selected"]) for r in candidates[paper.paper_id]),
                            planned=len(group), located=sum(bool(r["quote"]) for r in group)))
    stats = dict(validation, candidates=sum(t["candidates"] for t in targets),
                 located=sum(bool(r["quote"]) for r in rows), matched=sum(r.get("quote_found") is True for r in rows),
                 status=dict(Counter(r["check_status"] or "not_reviewed" for r in rows)))
    out.mkdir(parents=True,exist_ok=False)
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parent.parent/"src/scholar_c/templates"),autoescape=select_autoescape())
    html = env.get_template("inspection.html").render(rows=rows,targets=targets,stats=stats)
    (out/"index.html").write_text(html,encoding="utf-8")
    for name, value in [("evidence_table",rows),("coverage",dict(stats,targets=targets)),("sources",pdfs)]:
        (out/(name+".json")).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    with (out/"evidence_table.csv").open("w",encoding="utf-8-sig",newline="") as f:
        fields=["paper_id","citing_id","evidence_id","check_status","labels","include_in_main","source_url","quote","position","sha256","quote_found","note","unknown_reason"]
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(row[k],ensure_ascii=False) if isinstance(row.get(k),(dict,list)) else row.get(k) for k in fields})
    print(json.dumps(stats,ensure_ascii=False))


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--notes",type=Path)
    parser.add_argument("--handoff", type=Path, default=Path("handoff/20261206-member-b"))
    parser.add_argument("--source", type=Path, default=Path("data/20261206-enriched"))
    args=parser.parse_args()
    build(args.run,args.output,load(args.notes) if args.notes else {},args.handoff,args.source)
