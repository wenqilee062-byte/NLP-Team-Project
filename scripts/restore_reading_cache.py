"""Restore URL-keyed B cache entries only when bytes match the archived SHA-256."""
import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "deliverables/课程提交框架/02_系统输出与证据/档案/cases"

def atomic_write(destination, data):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

def restore(source_cache, download):
    destination = ROOT / ".cache/fulltext"
    destination.mkdir(parents=True, exist_ok=True)
    entries = {}
    for path in sorted(CASES.glob("*/record.json")):
        for document in json.loads(path.read_text(encoding="utf-8"))["documents"]:
            for url in document["urls"]:
                entries[url] = document["sha256"]
    count = 0
    for url, expected in entries.items():
        stem = hashlib.sha256(url.encode()).hexdigest()
        pdf = destination / (stem + ".pdf")
        meta = pdf.with_suffix(".json")
        local = [pdf] + ([source_cache / pdf.name] if source_cache else [])
        payload = None
        for path in local:
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
                payload = path.read_bytes()
                break
        if payload is None and download:
            try:
                response = httpx.get(url, follow_redirects=True, timeout=25)
                response.raise_for_status()
                if hashlib.sha256(response.content).hexdigest() == expected:
                    payload = response.content
            except httpx.HTTPError as exc:
                print(url, type(exc).__name__)
        if payload is None:
            print("缺同版本 PDF", url)
            continue
        record = dict(schema_version=1, url=url, sha256=expected, byte_length=len(payload),
                      retrieved_at=datetime.now(timezone.utc).isoformat(), note="Time of verified cache restoration")
        atomic_write(pdf, payload)
        atomic_write(meta, json.dumps(record).encode())
        count += 1
    print(f"已校验并恢复 {count}/{len(entries)} 个 URL 缓存；缺失项由 B 记录为未知。")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    restore(args.source_cache, args.download)
