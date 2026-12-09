"""Local evidence assistant. Saved records and user reviews have distinct provenance."""
import argparse
import html
import json
import os
import secrets
import tempfile
import sqlite3
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .workspace import DEFAULT_WORKSPACE, read


def report_html(metadata, rows, cases):
    title = next((t["title"] for t in metadata["targets"] if rows and t["paper_id"] == rows[0]["target"]), "已保存的代表作")
    sections = []
    for row in rows:
        case = cases.get(row["id"])
        if not case:
            continue
        evidence = case["original"]
        links = " ".join(f'<a href="/files/{d["path"]}">原文 PDF</a>' for d in case["documents"])
        section = (f'<section><h2>{html.escape(row["title"])}</h2><p>档案 {row["id"]}，'
                   f'原程序状态 {evidence["check_status"]}，PDF 页序 {evidence["position"]["pdf_page"]}</p>'
                   f'<blockquote>{html.escape(evidence["quote"] or "本次未取得可定位片段")}</blockquote>'
                   f'<p>AI 辅助意见　{html.escape(case["ai_review"] or "尚待逐条核查")}</p>{links}</section>')
        sections.append(section)
    count = len(rows)
    attempted = sum(r["id"] in cases for r in rows)
    located = sum(bool(cases[r["id"]]["original"]["quote"]) for r in rows if r["id"] in cases)
    body = f"""<!doctype html><meta charset="utf-8"><title>代表作引用调研报告</title>
    <style>body{{font:16px/1.8 sans-serif;max-width:900px;margin:40px auto;padding:20px}}blockquote{{border-left:4px solid #18877c;padding:16px}}section{{break-inside:avoid;border-top:1px solid #ddd;padding:20px 0}}</style>
    <h1>{html.escape(title)}</h1><p>系统自动生成于 {datetime.now(timezone.utc).isoformat()}。本报告使用已保存来源，逐条给出原始判断与后续辅助意见。</p>
    <p>此来源池发现 {count} 条关系，正式 B 记录覆盖其中 {attempted} 条，原程序定位 {located} 条短引。正文范围受来源、时间、版本和预算约束。</p>
    <p>筛选分两步，先对发现池按资料条件选择候选，再选择阅读队列。课程正式配置的全局额度为 80 条候选和 30 条阅读。程序的正式主结论纳入数仍为 0，AI 意见和人工记录可在档案回查。</p>
    {''.join(sections)}"""
    return body.encode("utf-8")


def serve(workspace, port):
    workspace = Path(workspace).resolve()
    database_path = workspace / "catalogue.sqlite"
    seed = workspace / "catalogue.seed.sqlite"
    if not database_path.exists() and seed.is_file():
        # Publish a complete copy once, even when two users start the GUI together.
        import shutil
        with tempfile.NamedTemporaryFile(dir=workspace, delete=False) as temp:
            staging = Path(temp.name)
        try:
            shutil.copyfile(seed, staging)
            try:
                os.link(staging, database_path)
            except FileExistsError:
                pass
        finally:
            staging.unlink(missing_ok=True)
    metadata = read(workspace/"metadata.json")
    token = secrets.token_urlsafe(32)
    frontend = Path(__file__).parent/"templates/assistant.html"

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(workspace), **kwargs)

        def database(self):
            connection = sqlite3.connect(workspace/"catalogue.sqlite")
            connection.row_factory = sqlite3.Row
            return connection

        def send_bytes(self, data, content_type="application/json; charset=utf-8", status=200):
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            query = urlparse(self.path)
            if query.path.startswith("/audit/"):
                from urllib.parse import unquote
                base = (workspace.parent / "关系核验").resolve()
                relative = unquote(query.path.removeprefix("/audit/")) or "index.html"
                target = (base / relative).resolve()
                if not target.is_relative_to(base) or not target.is_file() or target.suffix not in {".html", ".png"}:
                    return self.send_error(404)
                mime = "image/png" if target.suffix == ".png" else "text/html; charset=utf-8"
                return self.send_bytes(target.read_bytes(), mime)
            if query.path.startswith("/reference/"):
                references = {
                    "A":"docs/成员A交接报告.md",
                    "B":"docs/成员B交接报告.md",
                    "submission":"docs/成员C交接报告.md",
                }
                key=query.path.removeprefix("/reference/")
                if key not in references:
                    return self.send_error(404)
                from .workspace import ROOT
                body=(ROOT/references[key]).read_text(encoding="utf-8")
                return self.send_bytes(('<meta charset="utf-8"><style>pre{white-space:pre-wrap;font:16px/1.8 sans-serif;max-width:1050px;margin:40px auto;padding:20px}</style><pre>'+html.escape(body)+'</pre>').encode(),"text/html; charset=utf-8")
            if query.path == "/":
                return self.send_bytes(frontend.read_bytes(),"text/html; charset=utf-8")
            if query.path in {"/api/data", "/report", "/api/reviews"}:
                corpus = parse_qs(query.query).get("corpus",["formal"])[0]
                with self.database() as connection:
                    rows = [json.loads(r[0]) for r in connection.execute("SELECT payload FROM records WHERE corpus=?",(corpus,))]
                    cases = {r[0]:json.loads(r[1]) for r in connection.execute("SELECT id,payload FROM cases")}
                    reviews = [dict(r) for r in connection.execute("SELECT * FROM reviews ORDER BY id")]
                if query.path == "/api/reviews":
                    return self.send_bytes(json.dumps(reviews,ensure_ascii=False,indent=2).encode())
                if query.path == "/report":
                    target = parse_qs(query.query).get("target",[""])[0]
                    return self.send_bytes(report_html(metadata,[r for r in rows if r["target"] == target],cases),"text/html; charset=utf-8")
                return self.send_bytes(json.dumps(dict(metadata=metadata,rows=rows,cases=cases,
                                                       reviews=reviews,token=token),ensure_ascii=False).encode())
            if query.path.startswith("/files/"):
                # Expose only the portable workspace, with no directory traversal or symbolic-link escape.
                from urllib.parse import unquote
                path = (workspace/unquote(query.path[7:])).resolve()
                if not path.is_relative_to(workspace) or not path.is_file():
                    return self.send_error(404)
                mime = "application/pdf" if path.suffix == ".pdf" else "application/json; charset=utf-8"
                return self.send_bytes(path.read_bytes(),mime)
            return self.send_error(404)

        def do_POST(self):
            if self.path != "/api/review":
                return self.send_error(404)
            if self.headers.get("X-Review-Token") != token:
                return self.send_error(403)
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0 < length < 20000:
                    raise ValueError()
                data=json.loads(self.rfile.read(length))
                identifier=data["case_id"]
                reviewer=data["reviewer"].strip()
                reason=data["reason"].strip()
                decision=data["decision"]
                if not reviewer or not reason or decision not in {"确认","需修正","待补查"} or data.get("read_attestation") is not True:
                    raise ValueError()
                with self.database() as connection:
                    if not connection.execute("SELECT 1 FROM cases WHERE id=?",(identifier,)).fetchone():
                        raise ValueError()
                    connection.execute("INSERT INTO reviews(case_id,reviewer,decision,reason,created_at) VALUES (?,?,?,?,?)",
                                       (identifier,reviewer,decision,reason,datetime.now(timezone.utc).isoformat()))
                self.send_bytes(b'{"saved":true}')
            except (ValueError,KeyError,TypeError,AttributeError):
                self.send_error(400,"Review requires an existing case, reader, reason and reading confirmation")

    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    print(f"Open http://127.0.0.1:{server.server_port}",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--workspace",type=Path,default=DEFAULT_WORKSPACE)
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    serve(args.workspace,args.port)
