"""Follow a secondary citation to a configured primary record, with bounded logged steps."""
import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re

import httpx
import pymupdf

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "deliverables/课程提交框架/02_系统输出与证据"

def normalize(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())

class CitationMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("name","").startswith("citation_"):
            self.fields.setdefault(values["name"],[]).append(values.get("content",""))

def run(parent_code, number, candidate_url, destination, offline=False):
    destination = Path(destination)
    destination.mkdir(parents=True,exist_ok=False)
    log = []
    def record(trigger, action, result):
        log.append(dict(step_id=f"F{len(log)+1:03}",timestamp=datetime.now(timezone.utc).isoformat(),
                        trigger=trigger,action=action,result=result))
    rows=json.loads((EVIDENCE/"关系核验/关系意见.json").read_text(encoding="utf-8"))
    parent=next(r for r in rows if r["code"]==parent_code)
    case=json.loads((EVIDENCE/"档案/cases"/parent["archive_id"]/"record.json").read_text(encoding="utf-8"))
    source=EVIDENCE/"档案"/case["documents"][0]["path"]
    pdf=pymupdf.open(source)
    text=" ".join(" ".join(p.get_text().split()) for p in pdf)
    reference=list(re.finditer(r"\["+str(number)+r"\](.*?)(?=\[\d+\]|$)",text))
    if parent["category"]!="二手转述" or not reference:
        record("primary_followup_not_supported","stop",dict(reason="No secondary claim or reference marker"))
        result=dict(status="stopped")
    else:
        citation=reference[-1].group(1).strip()
        record("secondary_claim_requires_primary_source","follow_reference",
               dict(parent=parent_code,reference=number,reference_text=citation,parent_sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
        cache=EVIDENCE/"高价值证据/来源"
        def acquire(url,stem,suffix):
            for path in sorted(cache.glob("*/access.json")):
                access=json.loads(path.read_text(encoding="utf-8"))
                if access.get("url")==url and access.get("status_code")==200:
                    payload=(path.parent/("response."+suffix)).read_bytes()
                    if hashlib.sha256(payload).hexdigest()==access["sha256"]:
                        record("public_source_cache_available","read_cached_source",
                               dict(url=url,sha256=access["sha256"],access_record=path.relative_to(ROOT).as_posix(),requests=0))
                        return payload
            if offline:
                raise ValueError("Offline source missing")
            response=httpx.get(url,follow_redirects=True,timeout=25)
            response.raise_for_status()
            payload=response.content
            (destination/(stem+"."+suffix)).write_bytes(payload)
            record("public_source_needed","fetch",dict(url=url,status=response.status_code,
                   sha256=hashlib.sha256(payload).hexdigest(),requests=1))
            return payload
        metadata=CitationMetadata()
        metadata.feed(acquire(candidate_url,"record","html").decode("utf-8"))
        title=metadata.fields["citation_title"][0]
        if normalize(title) not in normalize(citation):
            raise ValueError("Primary record title does not match the cited reference")
        record("reference_title_matches_primary_record","verify_work",
               dict(title=title,doi=metadata.fields.get("citation_doi"),authors=metadata.fields.get("citation_author"),
                    candidate_resolution="Candidate URL resolved by AI-assisted public search, then title-checked"))
        primary_url=metadata.fields["citation_pdf_url"][0]
        payload=acquire(primary_url,"primary","pdf")
        primary=pymupdf.open(stream=payload,filetype="pdf")
        corpus=[p.get_text() for p in primary]
        target_title=next(r["title"] for r in json.loads((ROOT/"data/20261206-enriched/representative_papers.json").read_text(encoding="utf-8"))["data"] if r["paper_id"]==parent["target"])
        bibliography=[i+1 for i,t in enumerate(corpus) if normalize(target_title) in normalize(t)]
        alias=target_title.split(":",1)[0]
        method=[i+1 for i,t in enumerate(corpus) if re.search(r"We\s+leverage\s+"+re.escape(alias),t,re.I)]
        supported=bool(bibliography and method)
        record("primary_full_text_read","bind_body_to_target",
               dict(target=parent["target"],bibliography_pages=bibliography,explicit_use_pages=method,
                    sha256=hashlib.sha256(payload).hexdigest()))
        record("explicit_use_and_target_reference_found" if supported else "primary_evidence_incomplete",
               "propose_encoder_reuse" if supported else "stop_unknown",
               dict(requires_reader_acceptance=True,claim_scope="LGESQL encoder component" if supported else None))
        result=dict(status="encoder_reuse_supported" if supported else "unknown",
                    parent=parent_code,target=parent["target"],citing="doi:"+metadata.fields["citation_doi"][0],
                    title=title,pdf_url=primary_url,sha256=hashlib.sha256(payload).hexdigest(),
                    body_pages=method,reference_pages=bibliography)
    (destination/"followup_result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    (destination/"process_log.json").write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent",default="E01")
    parser.add_argument("--reference",type=int,default=73)
    parser.add_argument("--candidate-url",default="https://aclanthology.org/2023.findings-acl.23/")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--offline",action="store_true")
    args=parser.parse_args()
    run(args.parent,args.reference,args.candidate_url,args.output,args.offline)
