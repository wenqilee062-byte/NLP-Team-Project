"""Regression checks for review provenance, report escaping and local file boundaries."""
import json
import os
import sqlite3
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from scholar_c.app import report_html


@pytest.fixture
def local_app(tmp_path):
    (tmp_path/"metadata.json").write_text('{"targets":[]}',encoding="utf-8")
    with sqlite3.connect(tmp_path/"catalogue.sqlite") as connection:
        connection.executescript("""
        CREATE TABLE cases(id TEXT PRIMARY KEY,payload TEXT);
        INSERT INTO cases VALUES('case1','{}');
        CREATE TABLE records(corpus TEXT,id TEXT,payload TEXT);
        CREATE TABLE reviews(id INTEGER PRIMARY KEY,case_id TEXT,reviewer TEXT,decision TEXT,reason TEXT,created_at TEXT);
        """)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(__import__("pathlib").Path(__file__).resolve().parents[1]/"src")
    process = subprocess.Popen([sys.executable,"-u","-m","scholar_c.app","--workspace",str(tmp_path),"--port","0"],
                               stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env=env)
    try:
        address=process.stdout.readline().strip().removeprefix("Open ")
        assert address.startswith("http://127.0.0.1:")
        yield address
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_review_requires_token_and_preserves_each_revision(local_app):
    with urlopen(local_app+"/api/data") as response:
        token=json.load(response)["token"]
    record=dict(case_id="case1",reviewer="TEST reader",decision="需修正",reason="TEST source-page review",read_attestation=True)
    request=lambda headers: Request(local_app+"/api/review",json.dumps(record).encode(),headers,method="POST")
    with pytest.raises(HTTPError) as error:
        urlopen(request({"Content-Type":"application/json"}))
    assert error.value.code==403
    for _ in range(2):
        with urlopen(request({"Content-Type":"application/json","X-Review-Token":token})) as response:
            assert json.load(response)["saved"]
    with urlopen(local_app+"/api/reviews") as response:
        reviews=json.load(response)
    assert len(reviews)==2
    assert reviews[0]["reason"]==record["reason"]
    assert reviews[0]["created_at"]


def test_file_traversal_is_rejected(local_app):
    with pytest.raises(HTTPError) as error:
        urlopen(local_app+"/files/%2e%2e/%2e%2e/pyproject.toml")
    assert error.value.code==404


def test_generated_report_escapes_source_text():
    row=dict(id="case1",title="<script>alert(1)</script>",target="target1")
    case=dict(original=dict(check_status="partial",position=dict(pdf_page=1),quote="<img src=x onerror=x>"),documents=[],ai_review=None)
    result=report_html(dict(targets=[]),[row],{"case1":case}).decode()
    assert "<script>" not in result
    assert "&lt;script&gt;" in result
    assert "&lt;img" in result

def test_report_prioritizes_evidence_and_keeps_followup_separate():
    original=dict(check_status="partial",position=dict(pdf_page=4),quote="TEST primary quote")
    cases={code:dict(original=original,documents=[],ai_review="TEST opinion") for code in ["a","b"]}
    row=dict(id="a",title="TEST background",target="target1")
    added=dict(id="b",title="TEST followup",target="target1")
    advice={"a":dict(code="E01",priority=dict(score=11)),"b":dict(code="X01",priority=dict(score=30))}
    accepted=[dict(archive_id="b",code="X01",note="TEST accepted component use")]
    result=report_html(dict(targets=[]),[row],cases,advice,[added],accepted).decode()
    assert result.index("X01 TEST followup") < result.index("E01 TEST background")
    assert "另列追加关系 1 条" in result
    assert "实际人工验收纳入 1 条" in result
    assert "TEST accepted component use" in result
