"""Offline A/B consumption. Semantic support remains a separate human check."""
from __future__ import annotations

from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import Field, StrictBool, StrictInt, model_validator

from scholar_a.cli import validate_run
from scholar_a.consumer import read_handoff, validate_review_results
from scholar_a.models import Envelope, StrictModel


Status = Literal['verified', 'partial', 'full_text_unavailable', 'parse_failed', 'citation_not_located', 'budget_stopped']
Label = Literal['positive_appraisal', 'method_use', 'method_extension', 'resource_reuse', 'background', 'limitation', 'baseline_comparison']
Overlap = Literal['target_self_citation', 'other_coauthor_overlap', 'no_overlap', 'unknown']
POSITIVE = {'positive_appraisal', 'method_use', 'method_extension', 'resource_reuse'}


class Position(StrictModel):
    pdf_page: StrictInt | None = Field(default=None, ge=1)
    printed_page: str | StrictInt | None = None
    section: str | None = None


class Evidence(StrictModel):
    evidence_id: str = Field(min_length=1)
    paper_id: str = Field(min_length=1)  # TARGET, unlike the working worksheet paper_id.
    citing_id: str = Field(min_length=1)
    quote: str | None = None
    context_summary: str | None = None
    position: Position = Field(default_factory=Position)
    source_url: str | None = None
    version: str | None = None
    check_scope: str | None = None
    check_status: Status
    labels: list[Label] | None = None
    unknown_reason: str | None = None
    include_in_main: StrictBool | None = None
    inclusion_reason: str | None = None
    relation_verified: StrictBool | None = None
    author_overlap: Overlap = 'unknown'
    citer_identity: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def consistent(self):
        if self.source_url:
            parsed=urlsplit(self.source_url)
            if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('Source must be a public HTTP(S) URL without credentials')
        if self.labels is not None and (not self.labels or len(set(self.labels)) != len(self.labels)):
            raise ValueError('Use distinct labels; unknown labels must be null, not []')
        if self.labels is None and not self.unknown_reason:
            raise ValueError('Unknown labels require unknown_reason')
        if self.check_status in {'full_text_unavailable', 'parse_failed', 'citation_not_located'}:
            if self.labels is not None or self.include_in_main is True:
                raise ValueError('Unavailable or unlocated text cannot provide known intent or main inclusion')
        if self.check_status == 'verified' or self.include_in_main is True:
            if not all([self.quote, self.source_url, self.version, self.check_scope]):
                raise ValueError('Verified/main evidence requires quotation, source, version and scope')
            if not self.source_url.startswith(('https://', 'http://')):
                raise ValueError('Evidence source must be HTTP(S)')
            if not self.position.pdf_page and not self.position.section:
                raise ValueError('Evidence needs PDF page >= 1 or a section')
        if self.include_in_main is True:
            if self.check_status not in {'verified', 'partial'} or self.relation_verified is not True:
                raise ValueError('Main inclusion requires verified relation and reviewed/partial text')
            if not self.inclusion_reason or not POSITIVE.intersection(self.labels or []):
                raise ValueError('Main positive conclusions need positive labels and a reason')
        return self


class ProcessEvent(StrictModel):
    event_id: str
    paper_id: str
    citing_id: str
    action: str
    trigger: str
    result: str
    stop_reason: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class Conclusion(StrictModel):
    conclusion_id: str
    paper_id: str
    citing_id: str
    evidence_ids: list[str] = Field(min_length=1)
    text: str
    support_scope: Literal['independent_external', 'target_self_citation', 'other_coauthor_overlap', 'unknown']


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def derive_conclusions(evidence: list[Evidence], papers: dict):
    grouped = {}
    for e in evidence:
        if e.include_in_main is True:
            grouped.setdefault((e.paper_id, e.citing_id), []).append(e)
    conclusions = []
    translations = {'positive_appraisal': '正面评价', 'method_use': '方法采用', 'method_extension': '方法扩展', 'resource_reuse': '数据或资源复用'}
    for i, ((target, citing), records) in enumerate(grouped.items(), 1):
        labels = sorted({label for e in records for label in e.labels if label in POSITIVE})
        overlaps = {e.author_overlap for e in records}
        require(len(overlaps) == 1, 'Conflicting author-overlap judgments within a relation')
        overlap = next(iter(overlaps))
        scope = 'independent_external' if overlap == 'no_overlap' else overlap
        limitations = '；同时记录局限性' if any('limitation' in (e.labels or []) for e in records) else ''
        conclusions.append(Conclusion(conclusion_id=f'C{i:03d}', paper_id=target, citing_id=citing,
            evidence_ids=[e.evidence_id for e in records], support_scope=scope,
            text=f"《{papers[citing]}》在已核查范围内提供{'、'.join(translations[x] for x in labels)}证据{limitations}。"))
    return conclusions


def check_bundle(bundle):
    """Recompute report denominators and references, not merely inspect stored counts."""
    evidence = [Evidence.model_validate(e) for e in bundle['evidence']]
    conclusions = [Conclusion.model_validate(c) for c in bundle['conclusions']]
    candidates = bundle['candidates']
    keys = [(r['paper_id'], r['citing_id']) for r in candidates]
    require(len(keys) == len(set(keys)), 'Duplicate candidate relation')
    candidate_by_key = dict(zip(keys, candidates))
    evidence_by_id = {e.evidence_id: e for e in evidence}
    require(len(evidence_by_id) == len(evidence), 'Duplicate evidence ID')
    require(len({c.conclusion_id for c in conclusions}) == len(conclusions), 'Duplicate conclusion ID')
    for e in evidence:
        key = (e.paper_id, e.citing_id)
        require(key in candidate_by_key, 'Evidence relation is outside the formal candidate set')
        require(candidate_by_key[key]['selected_for_deep_read'], 'Evidence relation is outside the selected deep-read queue')
    for c in conclusions:
        overlap = set()
        for eid in c.evidence_ids:
            require(eid in evidence_by_id, 'Conclusion references missing evidence')
            e = evidence_by_id[eid]
            require((c.paper_id, c.citing_id) == (e.paper_id, e.citing_id), 'Conclusion/evidence target mismatch')
            require(e.include_in_main is True, 'Conclusion cites evidence excluded from main conclusions')
            overlap.add(e.author_overlap)
        require(len(overlap) == 1, 'Inconsistent overlap within conclusion')
        expected_scope = 'independent_external' if overlap == {'no_overlap'} else next(iter(overlap))
        require(c.support_scope == expected_scope, 'Conclusion misstates independence')
    require(len({(c.paper_id,c.citing_id) for c in conclusions}) == len(conclusions), 'Multiple conclusions inflate one relation')
    expected = coverage(candidates, evidence, conclusions)
    require(bundle['coverage'] == expected, 'Stored coverage differs from recomputed denominators')
    require({(c.paper_id,c.citing_id) for c in conclusions} == {(e.paper_id,e.citing_id) for e in evidence if e.include_in_main}, 'Included evidence/conclusions do not match')
    events = [ProcessEvent.model_validate(e) for e in bundle['process_log']]
    require(len({e.event_id for e in events}) == len(events), 'Duplicate process event ID')
    for event in events:
        require((event.paper_id,event.citing_id) in candidate_by_key, 'Process event outside candidates')
        for eid in event.evidence_ids:
            require(eid in evidence_by_id, 'Process event cites missing evidence')
            require((event.paper_id,event.citing_id) == (evidence_by_id[eid].paper_id,evidence_by_id[eid].citing_id), 'Process event/evidence mismatch')
    return {'structurally_consistent': True, 'candidate_relations': len(candidates), 'evidence_records': len(evidence),
            'conclusions': len(conclusions), 'semantic_fidelity_checked': False,
            'limitation': 'Checks structure, declared review state, identities and counts. Human semantic/source review is separate.'}


def coverage(candidates, evidence, conclusions):
    def subset(rows, es, cs):
        grouped = {}
        for e in es:
            grouped.setdefault((e.paper_id,e.citing_id),[]).append(e)
        states = {}
        for r in rows:
            key = (r['paper_id'], r['citing_id'])
            items = grouped.get(key, [])
            if items:
                statuses = {e.check_status for e in items}
                # Failures must not hide a separate verified position of the same relation.
                state = next(s for s in ['verified','partial','budget_stopped','citation_not_located','parse_failed','full_text_unavailable'] if s in statuses)
            else:
                state = r['review_status']
            states[key] = state
        verified_keys = {k for k,v in states.items() if v == 'verified'}
        attempted_keys = {k for k,v in states.items() if v not in {'not_started','not_returned','not_selected_for_deep_read'}}
        selected = [r for r in rows if r['selected_for_deep_read']]
        eligible = {(c.paper_id,c.citing_id) for c in cs if c.support_scope == 'independent_external'}
        return {'candidate_relations':len(rows),'unique_candidate_record_ids':len({r['citing_id'] for r in rows}),
                'planned_deep_relations':len(selected),'unique_planned_deep_record_ids':len({r['citing_id'] for r in selected}),
                'attempted_relations':len(attempted_keys),'verified_relations':len(verified_keys),
                'status_counts':dict(sorted(Counter(states.values()).items())),
                'author_overlap_counts':dict(sorted(Counter(r.author_overlap for r in es).items())),
                'main_positive_support_relations':len(cs),'independent_external_positive_relations':len(eligible),
                'positive_support_rate':len(cs)/len(attempted_keys) if attempted_keys else None,
                'verified_candidate_coverage':len(verified_keys)/len(rows) if rows else None,
                'deep_attempt_progress':len(attempted_keys)/len(selected) if selected else None}
    total = subset(candidates,evidence,conclusions)
    total['per_target'] = {t:subset([r for r in candidates if r['paper_id']==t], [e for e in evidence if e.paper_id==t], [c for c in conclusions if c.paper_id==t]) for t in dict.fromkeys(r['paper_id'] for r in candidates)}
    total['definitions'] = {'unique_record_ids':'Not work families or independent teams',
        'positive_support_rate':'Main included relations / attempted formal relations. Null before attempts; not impact prevalence or model accuracy.',
        'author_overlap_counts':'Evidence positions, not relations; do not add as independent paper counts.',
        'verified_candidate_coverage':'Verified formal relations / all selected candidates, including unread candidates'}
    return total


def build(source, handoff, output, evidence_path=None, process_path=None, review_path=None):
    output = Path(output)
    require(not output.exists(), 'Use a new output directory; previous outputs remain frozen')
    valid = validate_run(Path(source))
    package = read_handoff(Path(handoff))
    require(valid['run_id'] == package.run_id, 'Source and handoff run IDs differ')
    source_rows = load(Path(source)/'citing_papers.json')['data']
    rows = [r for group in source_rows.values() for r in group if r['candidate_selected']]
    deep_keys = {(r['target_paper_id'],r['citing_id']) for r in rows if r['selected_for_deep_read']}
    require(deep_keys == {(r.target_paper_id,r.citing_id) for r in package.reading_queue}, 'Source and handoff deep-read selections differ')
    review_map = {}
    if review_path:
        validate_review_results(package,Path(review_path))
        review_map = {(r['target_paper_id'],r['citing_id']):r for r in load(review_path)['data']}
    candidates = []
    for r in rows:
        key = (r['target_paper_id'],r['citing_id'])
        state = 'not_selected_for_deep_read' if key not in deep_keys else 'not_returned' if review_path and key not in review_map else 'not_started'
        if key in review_map:
            state = review_map[key]['check_status'] or review_map[key]['status']
        candidates.append({'paper_id':r['target_paper_id'],'citing_id':r['citing_id'],'title':r['title'],
                           'selected_for_deep_read':r['selected_for_deep_read'],'review_status':state})
    def read_contract(path, model):
        if not path:
            return []
        envelope = Envelope[list[model]].model_validate(load(path))
        require(envelope.run_id == package.run_id,'B output run_id differs from A')
        return envelope.data
    es = read_contract(evidence_path,Evidence)
    events = read_contract(process_path,ProcessEvent)
    # The initial worksheet is a progress input, never converted into fake B evidence.
    title_map = {r['citing_id']:r['title'] for r in candidates}
    conclusions = derive_conclusions(es,title_map)
    cov = coverage(candidates,es,conclusions)
    bundle = {'schema_version':'0.1','run_id':package.run_id,'created_at':datetime.now(timezone.utc).isoformat(),
              'representatives':[p.model_dump(mode='json') for p in package.representatives],
              'candidates':candidates,'evidence':[e.model_dump(mode='json') for e in es],
              'conclusions':[c.model_dump(mode='json') for c in conclusions],
              'process_log':[e.model_dump(mode='json') for e in events],'coverage':cov,
              'completion':{'b_evidence_file_supplied':bool(evidence_path),'b_process_file_supplied':bool(process_path),
                            'end_to_end_accepted':False,'human_gold_completed':False,'status':'awaiting_B_and_human_acceptance'},
              'scope_note':'Formal queue only. The separate 24-case AI-assisted evaluation is not B evidence or independent human gold.'}
    consistency = check_bundle(bundle)
    # Compare a supplied worksheet against formal evidence on the same declared relationships.
    if review_path:
        for e in es:
            key=(e.paper_id,e.citing_id)
            require(key in review_map,'Formal evidence missing from supplied worksheet')
            r=review_map[key]
            require(r['check_status']==e.check_status,'Worksheet/formal evidence check_status differs')
        for key,r in review_map.items():
            if r['check_status'] in {'verified','partial'}:
                require(any((e.paper_id,e.citing_id)==key for e in es),'Reviewed worksheet requires actual formal evidence')
    output.mkdir(parents=True)
    for filename, data in [('report_bundle.json',bundle),('coverage_stats.json',cov),('consistency.json',consistency),
                           ('evidence_table.json',bundle['evidence']),('conclusions.json',bundle['conclusions'])]:
        write(output/filename,data)
    export_csv(output/'candidate_coverage.csv',candidates,['paper_id','citing_id','title','selected_for_deep_read','review_status'])
    fields=['evidence_id','paper_id','citing_id','quote','source_url','version','check_scope','check_status','labels','include_in_main','inclusion_reason','author_overlap','pdf_page','section']
    ev_rows=[{**e.model_dump(mode='json'),**e.position.model_dump()} for e in es]
    export_csv(output/'evidence_table.csv',ev_rows,fields)
    inputs=[Path(source)/n for n in ['scholar.json','representative_papers.json','citing_papers.json','manifest.json']]
    inputs += [Path(handoff)/'reading_queue.json']+[Path(p) for p in [review_path,evidence_path,process_path] if p]
    write(output/'input_manifest.json',{str(p.resolve()):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs})
    render_report(bundle, output/'report.html')
    export_schemas(output/'schemas')
    return bundle


def export_csv(path,rows,fields):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for row in rows:
            cells={k:json.dumps(row.get(k),ensure_ascii=False) if isinstance(row.get(k),(list,dict)) else row.get(k) for k in fields}
            w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in cells.items()})


def render_report(bundle,path):
    env=Environment(loader=FileSystemLoader(Path(__file__).parent/'templates'),autoescape=select_autoescape(['html']))
    Path(path).write_text(env.get_template('report.html').render(b=bundle),encoding='utf-8')


def export_schemas(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    for name,model in [('evidence',Evidence),('process_log',ProcessEvent)]:
        write(output/(name+'.schema.json'),Envelope[list[model]].model_json_schema())
