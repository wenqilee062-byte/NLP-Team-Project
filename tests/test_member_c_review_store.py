"""Reader decisions remain durable, version-bound and retry-safe."""
import json
import sqlite3
import os
import subprocess
import sys
from urllib.request import Request, urlopen
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from scholar_c.review_store import ReviewStore

@pytest.fixture
def store(tmp_path):
    path=tmp_path/"desk"
    path.mkdir()
    (path/"关系意见.json").write_text(json.dumps([
        dict(code="E01",archive_id="a1",target_name="LGESQL",title="TEST source",citing="test:c1",
             sha256="TEST digest",main_claim_candidate=True),
        dict(code="E13",archive_id="a2",target_name="StateNet",title="TEST conflict",citing="test:c2",
             sha256="TEST digest 2",main_claim_candidate=False)]),encoding="utf-8")
    return ReviewStore(path)

def entry(store, **changes):
    data=dict(revision=store.source()[0],code="E01",note="TEST 原页核验",decision="确认并归档",
              event_id="TEST-event")
    return dict(data,**changes)

def test_save_reopen_and_retry_preserve_one_event(store):
    data=entry(store)
    first=store.save(data)
    second=store.save(data)
    assert first["reviews"]==second["reviews"]
    assert ReviewStore(store.desk).state()["reviews"][0]["note"]=="TEST 原页核验"
    exported=json.loads((store.destination/"当前核验记录.json").read_text(encoding="utf-8"))
    assert exported["reviews"]==second["reviews"]
    with sqlite3.connect(store.database) as db:
        assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]==1
    with pytest.raises(ValueError):
        store.save(dict(data,note="Changed under same request ID"))

def test_revision_and_unresolved_source_gate(store):
    with pytest.raises(ValueError):
        store.save(entry(store,revision="OLD"))
    with pytest.raises(ValueError):
        store.save(entry(store,code="E13",decision="验收并纳入主结论"))
    assert store.state()["reviews"]==[]

def test_concurrent_updates_keep_history_and_latest_snapshot(store):
    entries=[entry(store,event_id=f"TEST-{i}",note=f"TEST decision {i}") for i in range(8)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(store.save,entries))
    with sqlite3.connect(store.database) as db:
        assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]==8
    state=store.state()
    snapshot=json.loads((store.destination/"当前核验记录.json").read_text(encoding="utf-8"))
    assert snapshot["reviews"]==state["reviews"]
    assert len(state["reviews"])==1

def test_http_save_writes_project_json_and_returns_current_state(tmp_path):
    workspace=tmp_path/"档案"
    workspace.mkdir()
    (workspace/"metadata.json").write_text('{"targets":[]}',encoding="utf-8")
    desk=tmp_path/"关系核验"
    desk.mkdir()
    (desk/"关系意见.json").write_text(json.dumps([dict(code="E01",archive_id="TEST-case",
        target_name="TEST target",title="TEST paper",citing="TEST:citing",main_claim_candidate=True)]),encoding="utf-8")
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/"src"))
    process=subprocess.Popen([sys.executable,"-u","-m","scholar_c.app","--workspace",str(workspace),"--port","0"],
                             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,env=env)
    try:
        address=process.stdout.readline().strip().removeprefix("Open ")
        with urlopen(address+"/api/audit/state") as response:
            state=json.load(response)
        payload=dict(code="E01",note="TEST human UI input",decision="验收并纳入主结论",
                     revision=state["revision"],event_id="TEST-http-event",final_labels=["positive_appraisal"],
                     adoption_status="not_used",evidence_locator="TEST PDF page 5",labels_consistent=True)
        request=Request(address+"/api/audit/save",json.dumps(payload).encode(),
                        {"Content-Type":"application/json","X-Review-Token":state["token"]},method="POST")
        with urlopen(request) as response:
            result=json.load(response)
        assert result["reviews"][0]["note"]==payload["note"]
        assert Path(result["saved_path"]).is_file()
        assert json.loads(Path(result["saved_path"]).read_text(encoding="utf-8"))["reviews"]==result["reviews"]
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_positive_appraisal_and_nonuse_can_coexist(store):
    data=entry(store,decision="验收并纳入主结论",final_labels=["positive_appraisal"],
               adoption_status="not_used",evidence_locator="TEST page 5",labels_consistent=True)
    result=store.save(data)["reviews"][0]
    assert result["final_labels"]==["positive_appraisal"]
    assert result["adoption_status"]=="not_used"
    with pytest.raises(ValueError):
        store.save(dict(data,event_id="TEST-conflict",final_labels=["method_use"]))
    with pytest.raises(ValueError):
        store.save(dict(data,event_id="TEST-unconfirmed",labels_consistent=False))
