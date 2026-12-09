"""Persist reader decisions in SQLite and export a versioned JSON snapshot."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone
from .review_labels import validate_labels

_LOCK = threading.RLock()
DECISIONS = {"确认并归档", "验收并纳入主结论", "需修正", "待补原文"}

class ReviewStore:
    def __init__(self, desk):
        self.desk = Path(desk)
        self.destination = self.desk / "人工验收"
        self.destination.mkdir(exist_ok=True)
        self.database = self.destination / "核验记录.sqlite"
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS decisions(
                sequence INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL,
                code TEXT NOT NULL, revision TEXT NOT NULL, payload TEXT NOT NULL)""")

    def source(self):
        data = (self.desk / "关系意见.json").read_bytes()
        return hashlib.sha256(data).hexdigest(), {r["code"]:r for r in json.loads(data)}

    def state(self):
        revision, _ = self.source()
        with sqlite3.connect(self.database) as db:
            rows = db.execute("""SELECT payload FROM decisions WHERE sequence IN
                (SELECT MAX(sequence) FROM decisions GROUP BY code) ORDER BY sequence""").fetchall()
        return dict(revision=revision, run="c-full-real-1208", reviews=[json.loads(r[0]) for r in rows],
                    saved_path=str(self.destination / "当前核验记录.json"))

    def save(self, data):
        revision, cases = self.source()
        code = data.get("code")
        note = data.get("note")
        event = data.get("event_id")
        if (data.get("revision") != revision or code not in cases or
            data.get("decision") not in DECISIONS or not isinstance(note, str) or
            not 0 < len(note.strip()) <= 8000 or not isinstance(event, str) or
            not 0 < len(event) <= 100):
            raise ValueError("需要当前材料版本、有效决定与核验理由")
        case = cases[code]
        labels, adoption = validate_labels(data)
        row = dict(code=code, archive_id=case.get("archive_id") or case["citing"],
                   target=case["target_name"], title=case["title"], sha256=case.get("sha256",""),
                   decision=data["decision"], note=note.strip(), based_on_revision=revision,
                   saved_at=datetime.now(timezone.utc).isoformat(), event_id=event)
        row.update(final_labels=labels, adoption_status=adoption,
                   evidence_locator=data.get("evidence_locator", "").strip(),
                   labels_consistent=data.get("labels_consistent") is True)
        with _LOCK:
            with sqlite3.connect(self.database) as db:
                previous = db.execute("SELECT payload FROM decisions WHERE event_id=?", (event,)).fetchone()
                if previous:
                    if any(json.loads(previous[0]).get(k) != row[k] for k in
                           ("code", "decision", "note", "based_on_revision", "final_labels",
                            "adoption_status", "evidence_locator", "labels_consistent")):
                        raise ValueError("同一请求编号对应不同内容")
                else:
                    db.execute("INSERT INTO decisions(event_id,code,revision,payload) VALUES(?,?,?,?)",
                               (event,code,revision,json.dumps(row,ensure_ascii=False)))
            state = self.state()
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.destination,
                                             delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(state,handle,ensure_ascii=False,indent=2)
            try:
                os.replace(temporary,self.destination / "当前核验记录.json")
            finally:
                temporary.unlink(missing_ok=True)
            return state
