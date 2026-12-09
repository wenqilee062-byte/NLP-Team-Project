"""Adversarial reporting checks. Synthetic text is test data, never project evidence."""
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from scholar_c.reporting import Evidence, build, coverage, check_bundle, derive_conclusions

ROOT=Path(__file__).resolve().parents[1]


def item(eid='E1',**kw):
    d=dict(evidence_id=eid,paper_id='target-a',citing_id='shared-paper',quote='SYNTHETIC TEST QUOTE',
           source_url='https://example.org/paper',version='TEST version',check_scope='TEST section',
           position={'pdf_page':1},check_status='verified',labels=['method_use'],include_in_main=True,
           inclusion_reason='SYNTHETIC TEST REASON',relation_verified=True,author_overlap='no_overlap')
    d.update(kw);return Evidence.model_validate(d)


def bundle(es):
    rows=[{'paper_id':t,'citing_id':'shared-paper','title':'SYNTHETIC','selected_for_deep_read':True,'review_status':'not_started'} for t in ['target-a','target-b']]
    cs=derive_conclusions(es,{'shared-paper':'SYNTHETIC'})
    return {'candidates':rows,'evidence':[e.model_dump(mode='json') for e in es],
            'conclusions':[c.model_dump(mode='json') for c in cs],'coverage':coverage(rows,es,cs),'process_log':[]}


def test_multiple_positions_do_not_inflate_support_relations():
    b=bundle([item(),item('E2')]); assert check_bundle(b)['structurally_consistent']
    assert b['coverage']['main_positive_support_relations']==1
    assert b['coverage']['unique_candidate_record_ids']==1
    assert b['coverage']['candidate_relations']==2


def test_unknown_before_attempts_is_not_zero_positive_rate():
    b=bundle([])
    assert b['coverage']['positive_support_rate'] is None
    assert b['coverage']['planned_deep_relations']==2


def test_missing_evidence_and_denominator_tampering_rejected():
    b=bundle([item()]);b['conclusions'][0]['evidence_ids']=['DOES-NOT-EXIST']
    with pytest.raises(ValueError,match='missing evidence'):check_bundle(b)
    b=bundle([item()]);b['coverage']['candidate_relations']=1
    with pytest.raises(ValueError,match='denominators'):check_bundle(b)


def test_target_and_independence_mismatch_rejected():
    b=bundle([item()]);b['conclusions'][0]['paper_id']='target-b'
    with pytest.raises(ValueError,match='target mismatch'):check_bundle(b)
    b=bundle([item(author_overlap='unknown')]);b['conclusions'][0]['support_scope']='independent_external'
    with pytest.raises(ValueError,match='independence'):check_bundle(b)


@pytest.mark.parametrize('changes',[
    {'check_status':'full_text_unavailable'}, {'position':{'pdf_page':0}},
    {'labels':['baseline_comparison']},{'source_url':'javascript:alert(1)'},
    {'quote':None},{'labels':['method_use','method_use']}])
def test_false_or_incomplete_main_evidence_rejected(changes):
    with pytest.raises(ValidationError): item(**changes)


def test_formal_report_keeps_all_unread_candidates(tmp_path):
    b=build(ROOT/'data/20261206-enriched',ROOT/'handoff/20261206-member-b',tmp_path/'report',
            review_path=ROOT/'handoff/20261206-member-b/review_template.json')
    assert b['coverage']['candidate_relations']==80
    assert b['coverage']['unique_candidate_record_ids']==77
    assert b['coverage']['status_counts']=={'not_selected_for_deep_read':50,'not_started':30}
    assert b['evidence']==b['conclusions']==[]
    assert b['completion']['end_to_end_accepted'] is False
    assert (tmp_path/'report/evidence_table.csv').read_text(encoding='utf-8-sig').count('\n')==1


def test_process_event_cannot_cite_a_different_relation():
    b=bundle([item()]);b['process_log']=[dict(event_id='P1',paper_id='target-b',citing_id='shared-paper',action='review',trigger='TEST',result='TEST',evidence_ids=['E1'])]
    with pytest.raises(ValueError,match='event/evidence mismatch'):check_bundle(b)
