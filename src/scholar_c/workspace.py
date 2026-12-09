"""Build a portable evidence archive and a SQLite catalogue from saved inputs."""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = ROOT / "deliverables/课程提交框架/02_系统输出与证据/档案"
RUN = ROOT / "runs/c-full-real-1208"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def case_id(target, citing):
    return hashlib.sha256((target + "\n" + citing).encode()).hexdigest()[:20]


def build(destination=DEFAULT_WORKSPACE):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for name in ["sources", "cases", "provenance"]:
        (destination/name).mkdir()
    evidence = read(RUN/"evidence.json")["data"]
    events = read(RUN/"process_log.json")["data"]
    notes = read(ROOT/"deliverables/C阶段成果-1208/全量复核.json")
    followup_path = ROOT/"runs/c-source-followup-1208/followup.json"
    followup = read(followup_path)["records"] if followup_path.exists() else []
    recovery = {(x["paper_id"],x["citing_id"]):x for x in followup}
    by_pair = {(x["paper_id"],x["citing_id"]):x for x in evidence}
    representatives = read(ROOT/"data/20261206-enriched/representative_papers.json")["data"]
    source_index = {}

    def store_pdf(path, url):
        path = Path(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if path.with_suffix(".json").is_file() and read(path.with_suffix(".json")).get("sha256",digest) != digest:
            raise ValueError("Cached source digest differs from download record")
        folder = destination/"sources"/digest
        if digest not in source_index:
            folder.mkdir()
            shutil.copyfile(path, folder/"original.pdf")
            source_index[digest] = dict(sha256=digest, urls=[url], path=f"sources/{digest}/original.pdf")
            if path.with_suffix(".json").is_file():
                source_index[digest]["download_record"] = read(path.with_suffix(".json"))
        elif url not in source_index[digest]["urls"]:
            source_index[digest]["urls"].append(url)
        return source_index[digest]

    connection = sqlite3.connect(destination/"catalogue.sqlite")
    connection.executescript("""
    CREATE TABLE cases (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
    CREATE TABLE records (corpus TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(corpus,id));
    CREATE TABLE reviews (id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, reviewer TEXT NOT NULL,
                          decision TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL);
    """)
    for pair, original in by_pair.items():
        identifier = case_id(*pair)
        folder = destination/"cases"/identifier
        folder.mkdir()
        steps = [x for x in events if (x["target_paper_id"],x["citing_id"]) == pair]
        documents, pages = {}, {}
        if original["source_url"]:
            key = hashlib.sha256(original["source_url"].encode()).hexdigest()
            cached = ROOT/".cache/fulltext"/(key+".pdf")
            if cached.is_file():
                doc = store_pdf(cached,original["source_url"])
                documents[doc["sha256"]] = doc
                pages[doc["sha256"]] = {original["position"]["pdf_page"]}
        for step in steps:
            if step["action"] == "fetch":
                cached = Path(step["result"]["path"])
                if cached.is_file():
                    doc = store_pdf(cached,read(cached.with_suffix(".json"))["url"])
                    documents[doc["sha256"]] = doc
        extra = recovery.get(pair)
        if extra:
            for hit in extra["hits"]:
                doc = store_pdf(hit["path"],hit["url"])
                documents[doc["sha256"]] = doc
                pages.setdefault(doc["sha256"],set()).add(hit["page"])
        # The demonstration case has separate adoption/exclusion, appraisal and reference pages.
        if pair[1] == "arxiv:2303.13547" and documents:
            pages[next(iter(documents))].update({1,3,5,6})
        extracts = []
        for digest, numbers in pages.items():
            with pymupdf.open(destination/documents[digest]["path"]) as pdf:
                selected = sorted(n for n in numbers if n and 1 <= n <= len(pdf))
                derived = pymupdf.open()
                for n in selected:
                    derived.insert_pdf(pdf,from_page=n-1,to_page=n-1)
                if selected:
                    name=f"pages-{digest[:12]}.pdf"
                    derived.save(folder/name)
                    extracts.append(dict(path=f"cases/{identifier}/{name}",original_pages=selected,source_sha256=digest,
                                         description="从原 PDF 抽取的页面，文件页序按 original_pages 映射"))
                derived.close()
        note = (extra or {}).get("review_note") or notes.get("|".join(pair),{}).get("text")
        data = dict(id=identifier, original=original, steps=steps, ai_review=note,
                    followup=extra, documents=list(documents.values()), extracts=extracts,
                    human_reviewed=False)
        write(folder/"record.json",data)
        connection.execute("INSERT INTO cases VALUES (?,?)",(identifier,json.dumps(data,ensure_ascii=False)))
    corpus_counts = {}
    for corpus, directory in [("formal","20261206-enriched"),("paged_experiment","20261206-paged-experiment")]:
        envelope = read(ROOT/"data"/directory/"citing_papers.json")
        count = 0
        for target, rows in envelope["data"].items():
            for row in rows:
                identifier = case_id(target,row["citing_id"])
                payload = dict(row, id=identifier, target=target, corpus=corpus, source_run_id=envelope["run_id"],
                               has_case=(target,row["citing_id"]) in by_pair)
                connection.execute("INSERT INTO records VALUES (?,?,?)",(corpus,identifier,json.dumps(payload,ensure_ascii=False)))
                count += 1
        corpus_counts[corpus] = count
    connection.commit()
    connection.close()
    for filename in ["evidence.json","process_log.json","run_summary.json","request_events.json"]:
        shutil.copyfile(RUN/filename,destination/"provenance"/filename)
    if followup_path.exists():
        shutil.copyfile(followup_path,destination/"provenance"/"followup.json")
    write(destination/"sources/manifest.json",source_index)
    write(destination/"metadata.json",dict(targets=representatives, counts=corpus_counts,
            created_at=datetime.now(timezone.utc).isoformat(), source_run_id="20261206-enriched",
            original_statuses=dict(__import__("collections").Counter(x["check_status"] for x in evidence)),
            recovered_cases=sum(bool(r["hits"]) for r in followup),
            coverage_note="正式发现池与分页实验各有来源运行，80/30 为正式队列的选择上限。"))
    print(json.dumps(dict(workspace=str(destination),cases=len(by_pair),sources=len(source_index),counts=corpus_counts)))
