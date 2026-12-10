"""Local evidence assistant. Saved records and user reviews have distinct provenance."""
import argparse
import html
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import sqlite3
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .workspace import DEFAULT_WORKSPACE, ROOT, read
from .review_labels import LABEL_NAMES


def report_html(metadata, rows, cases, advice=None, followups=(), confirmed=()):
    advice = advice or {}
    title = next((t["title"] for t in metadata["targets"] if rows and t["paper_id"] == rows[0]["target"]), "已保存的代表作")
    all_rows = list(rows) + list(followups)
    confirmed_by_id = {r["archive_id"]:r for r in confirmed}
    all_rows.sort(key=lambda r: -advice.get(r["id"], {}).get("priority", {}).get("score", 0))
    sections = []
    for row in all_rows:
        case = cases.get(row["id"])
        if not case:
            continue
        evidence = case["original"]
        review = advice.get(row["id"], {})
        final = confirmed_by_id.get(row["id"])
        judgment = final["note"] if final else review.get("judgment") or case["ai_review"] or "尚待逐条核查"
        links = " ".join(f'<a href="/files/{d["path"]}">原文 PDF</a>' for d in case["documents"])
        profiles = review.get("scholar_profiles", [])
        honors = "；".join(p["name"] + "（" + p["honor"] + "）" for p in profiles)
        high = review.get("high_value", {})
        image_html = ""
        if review.get("images"):
            shot = next((s for s in review["images"] if s["image"].endswith("-appraisal.png")), review["images"][0])
            image_html = (f'<figure><img style="max-width:100%" src="/audit/{html.escape(shot["image"],quote=True)}" '
                          f'alt="补查原文截图"><figcaption>补查版本 {html.escape(review["version"])}，'
                          f'PDF 第 {shot["page"]} 页。</figcaption></figure>')
        section = (
            f'<section><h2>{html.escape(review.get("code", ""))} {html.escape(row["title"])}</h2>'
            f'<p>来源 {html.escape(case.get("origin", "原 B 程序运行"))}，'
            f'PDF 页序 {evidence["position"]["pdf_page"]}</p>'
            f'<blockquote>{html.escape(evidence["quote"] or "本次未取得可定位片段")}</blockquote>'
            f'<p>{"最终验收意见" if final else "候选核查意见"}　{html.escape(judgment)}</p>'
            f'<p>高价值证据　{html.escape(high.get("appraisal", ""))} {html.escape(high.get("adoption", ""))}</p>'
            f'<p>引用团队身份　{html.escape(honors or "荣誉尚未独立核实")}</p>'
            f'<p>展示优先级 {review.get("priority", {}).get("score", 0)}。</p>{links}'
            f'{image_html}'
            f'<p><a href="/audit/#{html.escape(review.get("code",""))}">截图、官方来源与核验入口</a></p></section>'
        )
        sections.append(section)
    accepted = [r for r in confirmed if r.get("archive_id") in {row["id"] for row in all_rows}]
    accepted_html = "".join(
        f'<li>〔{html.escape(r["code"])}〕最终标签 {html.escape("、".join(LABEL_NAMES[v] for v in r.get("final_labels",[]) if v in LABEL_NAMES))}。{html.escape(r["note"])}<br>证据位置 {html.escape(r.get("evidence_locator",""))}</li>' for r in accepted
    )
    count = len(rows)
    attempted = sum(r["id"] in cases for r in rows)
    located = sum(bool(cases[r["id"]]["original"]["quote"]) for r in rows if r["id"] in cases)
    body = f"""<!doctype html><meta charset="utf-8"><title>代表作引用调研报告</title>
    <style>body{{font:16px/1.8 sans-serif;max-width:900px;margin:40px auto;padding:20px}}blockquote{{border-left:4px solid #18877c;padding:16px}}section{{break-inside:avoid;border-top:1px solid #ddd;padding:20px 0}}</style>
    <h1>{html.escape(title)}</h1><p>系统自动生成于 {datetime.now(timezone.utc).isoformat()}。</p>
    <p>本来源池发现 {count} 条关系，原阅读覆盖 {attempted} 条，原程序定位 {located} 条短引；另列追加关系 {len(followups)} 条。</p>
    <p>展示按明确正评或采用、性能比较、背景及未知分层，每层对有已核实且早于所查版本荣誉的署名团队加 1 排序分。此分值属于界面规则。</p>
    <p>原 B 主运行正式纳入为 0；本版实际人工验收纳入 {len(accepted)} 条。</p>
    <h2>本版已验收结论</h2><ul>{accepted_html or "<li>尚待实际阅读者确认。</li>"}</ul>
    <h2>逐条证据与候选判断</h2>{''.join(sections)}"""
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

    runner_lock = threading.Lock()
    runner_state = {
        "status": "idle",
        "run_id": None,
        "params": None,
        "output_dir": None,
        "started_at": None,
        "finished_at": None,
        "elapsed_seconds": 0.0,
        "logs": [],
        "error": None,
        "result": None,
    }

    def _has_llm_env():
        env_file = ROOT / ".env"
        if os.environ.get("LLM_API_KEY"):
            return True
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.strip().startswith("LLM_API_KEY=") and len(line.strip().split("=", 1)[1].strip()) > 4:
                    return True
        return False

    def _load_run_result(out_dir: Path):
        def _rjson(p: Path):
            return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        summary_env = _rjson(out_dir / "run_summary.json") or {}
        evidence_env = _rjson(out_dir / "evidence.json") or {}
        process_env = _rjson(out_dir / "process_log.json") or {}
        followups = _rjson(out_dir / "secondary_followups.json") or []
        survey_json = _rjson(out_dir / "llm_survey_summary.json") or {}
        shots_idx = _rjson(out_dir / "screenshots_index.json") or {}
        run_tag = out_dir.name
        report_md_path = out_dir / "llm_survey_report.md"
        report_md = report_md_path.read_text(encoding="utf-8") if report_md_path.is_file() else ""
        # Load target titles from handoff for clean table rendering
        handoff_dir = ROOT / "handoff" / "20261206-member-b"
        rep_map = {}
        citing_map = {}
        rep_env = _rjson(handoff_dir / "representative_papers.json") or {}
        for r in rep_env.get("data", []):
            short = r["title"].split(":")[0].strip()
            if "StateNet" in r["title"] or "Universal Dialogue State Tracking" in r["title"]:
                short = "StateNet"
            elif "Schema-Guided" in r["title"]:
                short = "Schema-Guided"
            elif "ShadowGNN" in r["title"]:
                short = "ShadowGNN"
            elif "LGESQL" in r["title"]:
                short = "LGESQL"
            rep_map[r["paper_id"]] = short
        rq_env = _rjson(handoff_dir / "reading_queue.json") or {}
        for c in rq_env.get("data") or []:
            citing_map[(c.get("target_paper_id"), c.get("citing_id"))] = {
                "title": c.get("title", ""),
                "year": c.get("year"),
                "venue": c.get("venue") or "",
            }
        rows = []
        for ev in evidence_env.get("data", []):
            tid = ev.get("paper_id") or ev.get("target_paper_id") or ""
            cmeta = citing_map.get((tid, ev.get("citing_id")), {})
            honors = [
                f'{h.get("title", "")} ({h.get("year") or "?"})'
                for h in ((ev.get("citer_identity") or {}).get("honors") or [])
                if h.get("verified")
            ]
            rows.append({
                "evidence_id": ev.get("evidence_id") or "UNLOCATED",
                "target_name": rep_map.get(tid, tid),
                "citing_title": cmeta.get("title") or ev.get("citing_id", ""),
                "year": cmeta.get("year"),
                "check_status": ev.get("check_status"),
                "labels": ev.get("labels"),
                "include_in_main": bool(ev.get("include_in_main")),
                "page": (ev.get("position") or {}).get("pdf_page"),
                "quote": ev.get("quote") or "",
                "finding": ev.get("inclusion_reason") or ev.get("context_summary") or ev.get("unknown_reason") or "",
                "honors": honors,
                "source_url": ev.get("source_url") or "",
                "screenshot_url": (
                    f"/api/agent/screenshot/{run_tag}/{shots_idx[ev.get('evidence_id')]['filename']}"
                    if ev.get("evidence_id") in shots_idx else ""
                ),
            })
        enriched_followups = []
        for fu in followups:
            fu_copy = dict(fu)
            fu_copy["target_name"] = rep_map.get(fu.get("target_paper_id", ""), fu.get("target_paper_id", "LGESQL"))
            fcode = fu.get("code") or ""
            fu_copy["screenshot_url"] = (
                f"/api/agent/screenshot/{run_tag}/{shots_idx[fcode]['filename']}"
                if fcode in shots_idx else ""
            )
            enriched_followups.append(fu_copy)
        return {
            "summary": summary_env.get("data", {}),
            "evidence_rows": rows,
            "followups": enriched_followups,
            "process_steps": process_env.get("data", []),
            "survey_sections": survey_json,
            "report_md": report_md,
        }

    def _run_agent_worker(params: dict):
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        engine = params["engine"]
        model = params["llm_model"]
        mode = params["mode"]
        offline = params["offline"]
        crop_screenshots = bool(params.get("crop_screenshots", False))
        tag = f"gui-{ts}-{engine}-{model if engine == 'llm' else 'rules'}-{mode}".replace("/", "_")
        out_dir = ROOT / "runs" / tag
        cmd = [
            sys.executable, "-m", "scholar_b", "run",
            "--mode", mode,
            "--engine", engine,
            "--handoff", str(ROOT / "handoff" / "20261206-member-b"),
            "--output", str(out_dir),
            "--cache-dir", str(ROOT / ".cache" / "fulltext-llm"),
            "--extra-url-map", str(ROOT / ".cache" / "extra_open_pdf_urls.json"),
            "--secondary-cache-dir", str(ROOT / "deliverables" / "课程提交框架" / "02_系统输出与证据" / "高价值证据" / "来源"),
        ]
        if engine == "llm":
            cmd += ["--llm-model", model]
            if crop_screenshots:
                cmd += ["--crop-screenshots"]
            if offline:
                cmd += ["--llm-cache-dir", str(ROOT / ".cache" / "llm"), "--offline", "--llm-offline"]
            else:
                cmd += ["--llm-cache-dir", str(ROOT / "runs" / f"{tag}-llmcache"), "--offline"]
        else:
            if offline:
                cmd += ["--offline"]

        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        env["PYTHONUNBUFFERED"] = "1"
        t0 = time.monotonic()

        with runner_lock:
            runner_state.update(
                status="running",
                run_id=tag,
                params=params,
                output_dir=str(out_dir.relative_to(ROOT).as_posix()),
                started_at=datetime.now(timezone.utc).isoformat(),
                finished_at=None,
                elapsed_seconds=0.0,
                logs=[
                    f"[{ts}] 启动真实端到端智能体进程（绝不读取成员 C 人工核验表）",
                    f"引擎={engine} | 模型={model if engine=='llm' else 'deterministic-rules'} | 范围={mode} | 模式={'离线缓存秒级重放' if offline else '联网调用致远一号 API'}",
                    f"输出目录：{out_dir.relative_to(ROOT).as_posix()}",
                    "正在执行：读取上游交接包 → 获取/解析 PDF → 跨页定位引文 → 自主语义推理与工具决策...",
                ],
                error=None,
                result=None,
            )

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            stdout, stderr = proc.communicate(timeout=600)
            elapsed = round(time.monotonic() - t0, 2)
            if proc.returncode != 0:
                with runner_lock:
                    runner_state["status"] = "failed"
                    runner_state["elapsed_seconds"] = elapsed
                    runner_state["finished_at"] = datetime.now(timezone.utc).isoformat()
                    runner_state["error"] = (stderr or stdout or f"Exit code {proc.returncode}").strip()[-800:]
                    runner_state["logs"].append(f"运行失败（退出码 {proc.returncode}）：{runner_state['error']}")
                return
            result_data = _load_run_result(out_dir)
            with runner_lock:
                runner_state["status"] = "completed"
                runner_state["elapsed_seconds"] = elapsed
                runner_state["finished_at"] = datetime.now(timezone.utc).isoformat()
                runner_state["result"] = result_data
                summ = result_data["summary"]
                runner_state["logs"].append(
                    f"运行完成（耗时 {elapsed}s）！共执行 {len(result_data['process_steps'])} 步，"
                    f"定位 {sum(1 for r in result_data['evidence_rows'] if r['evidence_id'] != 'UNLOCATED')}/{len(result_data['evidence_rows'])} 条，"
                    f"自主纳入主结论 {sum(1 for r in result_data['evidence_rows'] if r['include_in_main'])} 条，"
                    f"二跳追查 {len(result_data['followups'])} 条，实验表扩读 {summ.get('table_scans_triggered', 0)} 次，"
                    f"现场截图 {summ.get('screenshots_count', 0)} 张（{summ.get('screenshot_seconds', 0)}s），Token 消耗 {summ.get('total_tokens', 0)}。"
                )
        except Exception as exc:
            with runner_lock:
                runner_state["status"] = "failed"
                runner_state["elapsed_seconds"] = round(time.monotonic() - t0, 2)
                runner_state["finished_at"] = datetime.now(timezone.utc).isoformat()
                runner_state["error"] = f"{type(exc).__name__}: {exc}"
                runner_state["logs"].append(f"异常终止：{runner_state['error']}")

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
            if query.path.startswith("/api/agent/screenshot/"):
                from urllib.parse import unquote
                parts = [p for p in unquote(query.path.removeprefix("/api/agent/screenshot/")).split("/") if p]
                if len(parts) != 2 or not parts[1].endswith(".png"):
                    return self.send_error(404)
                runs_root = (ROOT / "runs").resolve()
                target = (runs_root / parts[0] / "screenshots" / parts[1]).resolve()
                if not target.is_relative_to(runs_root) or not target.is_file():
                    return self.send_error(404)
                return self.send_bytes(target.read_bytes(), "image/png")
            if query.path == "/api/agent/status":
                with runner_lock:
                    snap = dict(runner_state)
                    if snap["status"] == "running" and snap["started_at"]:
                        try:
                            st = datetime.fromisoformat(snap["started_at"])
                            snap["elapsed_seconds"] = round((datetime.now(timezone.utc) - st).total_seconds(), 1)
                        except Exception:
                            pass
                snap["token"] = token
                snap["has_llm_env"] = _has_llm_env()
                return self.send_bytes(json.dumps(snap, ensure_ascii=False).encode())
            if query.path == "/api/audit/state":
                from .review_store import ReviewStore
                desk = workspace.parent / "关系核验"
                if not (desk / "关系意见.json").is_file():
                    return self.send_error(404)
                return self.send_bytes(json.dumps(dict(ReviewStore(desk).state(), token=token),
                                                  ensure_ascii=False).encode())
            if query.path.startswith("/dashboard"):
                from urllib.parse import unquote
                base = (workspace.parent / "可视化看板").resolve()
                sub = query.path.removeprefix("/dashboard").lstrip("/") or "index.html"
                target = (base / unquote(sub)).resolve()
                if not target.is_relative_to(base) or not target.is_file() or target.suffix not in {".html", ".png", ".json", ".js", ".css"}:
                    return self.send_error(404)
                mime = {".png":"image/png", ".json":"application/json; charset=utf-8",
                        ".js":"text/javascript; charset=utf-8", ".css":"text/css; charset=utf-8",
                        ".html":"text/html; charset=utf-8"}[target.suffix]
                return self.send_bytes(target.read_bytes(), mime)
            if query.path.startswith("/audit/"):
                from urllib.parse import unquote
                base = (workspace.parent / "关系核验").resolve()
                relative = unquote(query.path.removeprefix("/audit/")) or "index.html"
                target = (base / relative).resolve()
                if not target.is_relative_to(base) or not target.is_file() or target.suffix not in {".html", ".png", ".json", ".js"}:
                    return self.send_error(404)
                mime = {".png":"image/png", ".json":"application/json; charset=utf-8",
                        ".js":"text/javascript; charset=utf-8", ".html":"text/html; charset=utf-8"}[target.suffix]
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
                    desk = workspace.parent / "关系核验"
                    proposed = read(desk / "关系意见.json") if (desk / "关系意见.json").is_file() else []
                    advice = {r["archive_id"]:r for r in proposed if r.get("archive_id")}
                    with self.database() as connection:
                        added = [json.loads(r[0]) for r in connection.execute(
                            "SELECT payload FROM records WHERE corpus='c_followup'")]
                    followups = [r for r in added if r["target"] == target and r["id"] not in {v["id"] for v in rows}]
                    confirmed = []
                    if (desk / "人工验收/核验记录.sqlite").is_file():
                        from .review_store import ReviewStore
                        state = ReviewStore(desk).state()
                        confirmed = [r for r in state["reviews"] if r["decision"] == "验收并纳入主结论"
                                     and r["based_on_revision"] == state["revision"]]
                    return self.send_bytes(report_html(metadata,[r for r in rows if r["target"] == target],
                                           cases,advice,followups,confirmed),"text/html; charset=utf-8")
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
            if self.path not in {"/api/review", "/api/audit/save", "/api/agent/run"}:
                return self.send_error(404)
            if self.headers.get("X-Review-Token") != token:
                return self.send_error(403)
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0 < length < (64000 if self.path == "/api/audit/save" else 20000):
                    raise ValueError()
                data=json.loads(self.rfile.read(length))
                if self.path == "/api/agent/run":
                    engine = data.get("engine", "llm")
                    llm_model = data.get("llm_model", "qwen3.8-27b")
                    mode = data.get("mode", "pilot")
                    offline = bool(data.get("offline", True))
                    crop_screenshots = bool(data.get("crop_screenshots", False))
                    if engine not in {"llm", "rules"} or mode not in {"pilot", "full"}:
                        raise ValueError()
                    if llm_model not in {"qwen3.8-27b", "deepseek-chat", "deepseek-reasoner"}:
                        raise ValueError()
                    if engine == "llm" and not offline and not _has_llm_env():
                        return self.send_bytes(
                            json.dumps({"started": False, "error": "未检测到本地 .env 中的 LLM_API_KEY，无法联网调用；请切换到“离线缓存秒级重放”模式。"}, ensure_ascii=False).encode(),
                            status=400,
                        )
                    with runner_lock:
                        if runner_state["status"] == "running":
                            return self.send_bytes(
                                json.dumps({"started": False, "error": "已有智能体任务正在运行中，请等待本轮完成。"}, ensure_ascii=False).encode(),
                                status=409,
                            )
                        runner_state["status"] = "running"
                    params = {"engine": engine, "llm_model": llm_model, "mode": mode, "offline": offline, "crop_screenshots": crop_screenshots}
                    t = threading.Thread(target=_run_agent_worker, args=(params,), daemon=True)
                    t.start()
                    return self.send_bytes(json.dumps({"started": True, "params": params}, ensure_ascii=False).encode())
                if self.path == "/api/audit/save":
                    from .review_store import ReviewStore
                    state = ReviewStore(workspace.parent / "关系核验").save(data)
                    return self.send_bytes(json.dumps(state,ensure_ascii=False).encode())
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
