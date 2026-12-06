import importlib.util
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from scholar_a.cli import load_config
from scholar_a.http import JsonHttpClient
from scholar_a.models import Envelope, Paper

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("equal_request_budget",ROOT/"scripts/compare_equal_request_budget.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_second_page_changes_page_only_and_rejects_other_workload():
    url="https://api.openalex.org/works?filter=cites%3AW123&page=1&per_page=20&sort=cited_by_count%3Adesc"
    second=module.second_page_url(url,"W123")
    before=parse_qs(urlsplit(url).query)
    after=parse_qs(urlsplit(second).query)
    assert after=={**before,"page":["2"]}
    for bad in (url.replace("per_page=20","per_page=10"),url.replace("W123","W124"),url+"&api_key=secret"):
        with pytest.raises(ValueError):module.second_page_url(bad,"W123")


def test_shared_snapshot_validates_eight_real_requests_and_plan():
    papers=Envelope[list[Paper]].model_validate_json((ROOT/"data/20261206-enriched/representative_papers.json").read_bytes()).data
    shared,plan=module.load_shared(ROOT/"data/20261206-api-cost-experiment",papers)
    assert len(shared)==4 and len(plan)==4
    assert sum(len(g) for g in shared.values())==8
    assert all(parse_qs(urlsplit(p["url"]).query)["page"]==["2"] for p in plan)


def test_collect_records_failure_without_retry(tmp_path):
    op={"operation_id":"P01","target_paper_id":"x","url":"https://api.openalex.org/works?page=2"}
    with JsonHttpClient(tmp_path,max_requests=1,retries=0,transport=httpx.MockTransport(lambda request:httpx.Response(429))) as client:
        rows,totals=module.collect_pages([op],client)
    assert totals["network_attempts"]==1 and totals["payloads"]=={}
    assert rows[0]["status"]=="failed" and rows[0]["error_code"]=="http_429"


def test_repeated_source_row_does_not_inflate_unique_relations():
    papers=Envelope[list[Paper]].model_validate_json((ROOT/"data/20261206-enriched/representative_papers.json").read_bytes()).data
    shared,_=module.load_shared(ROOT/"data/20261206-api-cost-experiment",papers)
    record=shared[papers[0].paper_id]["oa_incoming"]["record"]
    group={"source":"openalex","rows":record["response"]["results"],"retrieved_at":record["retrieved_at"]}
    config=load_config(ROOT/"configs/chen_lu.toml")
    one,_=module.normalize_groups(papers[0],[group],config)
    repeated,_=module.normalize_groups(papers[0],[group,group],config)
    assert len(one)==len(repeated)==20
    assert [r.paper_id for r in one]==[r.paper_id for r in repeated]
    assert sum(r.selected_for_deep_read for r in repeated)==10
