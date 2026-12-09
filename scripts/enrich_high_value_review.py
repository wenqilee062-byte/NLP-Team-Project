"""Bind reviewed high-value claims, authorship and official honors to each relationship."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

import pymupdf
from scholar_c.workspace import case_id

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/"deliverables/课程提交框架/02_系统输出与证据"
DESK=BASE/"关系核验"
HIGH=BASE/"高价值证据"

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))
def write(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def capture(path, page, anchor, name, below=55, full_width=False):
    doc=pymupdf.open(path)
    source=doc[page-1]
    hits=source.search_for(anchor)
    if not hits:
        raise ValueError((path,page,anchor))
    hit=hits[0]
    if full_width:
        left,right=20,source.rect.width-20
    elif hit.x0 < source.rect.width/2:
        left,right=20,source.rect.width/2+8
    else:
        left,right=source.rect.width/2-8,source.rect.width-20
    box=pymupdf.Rect(left,max(0,hit.y0-18),right,min(source.rect.height,hit.y1+below))
    destination=DESK/"images"/name
    source.get_pixmap(matrix=pymupdf.Matrix(2,2),clip=box,alpha=False).save(destination)
    return dict(page=page,anchor=anchor,image="images/"+name,clip_pt=list(box),
                source_path=path.relative_to(BASE).as_posix(),source_sha256=digest(path))

def main():
    rows=read(DESK/"关系意见.json")
    sources={}
    for p in (HIGH/"来源").glob("*/access.json"):
        v=read(p)
        source=list(p.parent.glob("response.*"))
        if v.get("status_code")==200 and source:
            sources[p.parent.name]=dict(url=v["url"],accessed_at=v["accessed_at"],
                file=source[0].relative_to(BASE).as_posix(),sha256=v["sha256"])
    profiles=[
      dict(id="guoliang",name="Guoliang Li",codes=["E01"],honor="IEEE Fellow（2022）；2024 ACM Fellow 班，2025 公告",
           qualifying_year=2022,official="guoliang-cv-direct",extra="guoliang-acm-direct",
           note="采用 IEEE 2022 的时间依据；ACM 2024 班的公告在 2025，保留时间差。",
           witness=(1,"Guoliang Li"),honor_shot=("guoliang-cv-direct",1,"IEEE Fellow")),
      dict(id="yu",name="Philip S. Yu",codes=["E03"],honor="ACM/IEEE Fellow；2016 SIGKDD Innovation Award",
           qualifying_year=2016,official="yu-kdd-direct",extra="yu-uic-direct",
           note="SIGKDD 2016 官方获奖文同时说明 ACM 与 IEEE Fellow，早于 2023 引用论文。",
           witness=(1,"Philip S. Yu"),honor_shot=None),
      dict(id="hang",name="Hang Li",codes=["E11"],honor="2022 ACM Fellow；当前校方页另列 ACL/IEEE Fellow",
           qualifying_year=None,official="hang-acm-direct",extra="hang-tsinghua-direct",
           note="引用版本为 ACL 2021；已证 2022 ACM Fellow 晚于该文。其他荣誉任职年份未核实，当前资料不获当时声誉加分。",
           witness=(1,"Hang Li"),honor_shot=("hang-acm-direct",18,"Hang Li")),
      dict(id="gao",name="Jianfeng Gao",codes=["E13"],honor="当前 Microsoft 官方页列 IEEE、ACM、ACL、AAIA Fellow",
           qualifying_year=None,official="gao-microsoft-direct",extra=None,
           note="当前荣誉与所查书籍版本时间关系待补；书目与图注冲突亦未消除。",
           witness=(1,"Jianfeng Gao"),honor_shot=None),
      dict(id="pei",name="Jian Pei",codes=["E17"],honor="2015 ACM Fellow",
           qualifying_year=2015,official="pei-acm-direct",extra=None,
           note="ACM 2015 公告列 Simon Fraser University，与引用 PDF 首页单位、邮箱对应。",
           witness=(1,"Jian Pei"),honor_shot=("pei-acm-direct",3,"Jian Pei")),
      dict(id="rijke",name="Maarten de Rijke",codes=["N03"],honor="2017 荷兰皇家艺术与科学院 KNAW 成员",
           qualifying_year=2017,official="rijke-uva-direct",extra=None,
           note="UvA 2017 官方当选新闻；引用论文 PDF 首页为 University of Amsterdam。表格对照的引用意图保持。",
           witness=(1,"MAARTEN DE RIJKE"),honor_shot=None),
    ]
    pdf_index={}
    for p in BASE.rglob("*.pdf"):
        pdf_index.setdefault(digest(p),p)
    by_code={r["code"]:r for r in rows}
    citing_years={r["citing_id"]:r.get("year") for group in
                  read(ROOT/"data/20261206-enriched/citing_papers.json")["data"].values() for r in group}
    profile_cases={}
    for profile in profiles:
        profile["source"]=sources[profile["official"]]
        profile["extra_source"]=sources.get(profile["extra"])
        profile["images"]=[]
        if profile["honor_shot"]:
            key,page,anchor=profile["honor_shot"]
            path=BASE/sources[key]["file"]
            shot=capture(path,page,anchor,profile["id"]+"-honor.png",below=80,full_width=True)
            shot.update(role="荣誉官方资料",url=sources[key]["url"])
            profile["images"].append(shot)
        for code in profile["codes"]:
            r=by_code[code]
            pdf=pdf_index[r["sha256"]]
            page,anchor=profile["witness"]
            shot=capture(pdf,page,anchor,code+"-authors.png",below=45,full_width=True)
            shot.update(role="引用方原文署名",url=r["pdf_url"])
            profile_cases.setdefault(code,[]).append(dict(
                profile_id=profile["id"],name=profile["name"],honor=profile["honor"],
                identity_status="署名、单位或邮箱与官方记录交叉核对",
                year=profile["qualifying_year"],note=profile["note"],source=profile["source"],
                extra_source=profile["extra_source"],images=[shot]+profile["images"]))
    result=read(HIGH/"G3R扩展过程/followup_result.json")
    primary=BASE/sources["g3r-direct"]["file"]
    extension=dict(code="X01",archive_id=case_id(result["target"],result["citing"]),
        target=result["target"],target_name="LGESQL",citing=result["citing"],title=result["title"],
        landing="https://aclanthology.org/2023.findings-acl.23/",pdf_url=result["pdf_url"],
        version="Findings ACL 2023 正式 PDF",body_translation="作者使用 LGESQL 编码器对问题和数据库模式做联合表示，并在此输入上设计图引导生成及重排序。",
        judgment="原文第 4 页直接说明使用编码器，第 7 页说明 8 层编码器，第 10 页书目对应目标，第 12 页附录解释所用编码机制。可归因到编码器组件的采用与后续框架构建。G3R 对基线的整体提升不可全部归给 LGESQL。",
        category="组件采用与后续框架构建",acceptance_decision="建议纳入直接组件采用候选",
        original_evidence_id=None,original_status="C_followup",original_labels=[],
        original_quote=None,original_page=None,steps=[v["step_id"] for v in read(HIGH/"G3R扩展过程/process_log.json")],
        human_confirmed=False,sha256=result["sha256"],review_scope="reference_followup",
        parent_code="E01",main_claim_candidate=True,origin="C 二手线索追查，原 30 条队列外",
        images=[])
    for page,anchor,role,below in [(4,"We leverage LGESQL","passage",90),(7,"LGESQL encoder layers","setup",55),
                                     (10,"Ruisheng Cao","reference",65),(12,"A.1","appendix",145)]:
        shot=capture(primary,page,anchor,"X01-"+role+".png",below=below)
        extension["images"].append(shot)
    rows=[r for r in rows if r["code"]!="X01"]+[extension]
    positive={"E03":"第 5 页对包含 LGESQL 的多项经典工作作集体正面评价；第 3 页明确未采用作基线。评价归于署名团队。",
              "N09":"第 8 页明确称 ShadowGNN 的图投影思路有前景。",
              "X01":"第 8 页虽有与基线的比较和赞许描述，本项以明确组件采用作为主要高价值证据。"}
    adopted={"E02":"第 1、5、6 页共同支持实际运行 LGESQL 作阿拉伯语实验基线。",
             "N04":"第 5 页共同引用 Ren 等与 Wang 等的 L2 距离做法，支持局部步骤沿用。",
             "X01":"第 4、7、10、12 页支持 LGESQL 编码器组件采用。"}
    blocked={"E13","E14","N02","N08","N10"}
    for r in rows:
        code=r["code"]
        proposed = (["positive_appraisal"] if code in {"E03", "N09"} else
                    ["method_use"] if code in {"E02", "N04", "X01"} else
                    ["baseline_comparison"] if code in {"E05", "E12", "E18", "E20", "N03"} else
                    None if code in {"E13", "N02", "N08", "N10"} else ["background"])
        r["proposed_labels"] = proposed
        r["proposed_adoption_status"] = "not_used" if code=="E03" else "used" if code in {"E02","N04","X01"} else "unknown"
        r["suggested_evidence_locator"] = "正向评价见 PDF 第 5 页，未采用见第 3 页" if code=="E03" else "PDF 页序 " + "、".join(str(s["page"]) for s in r["images"]) if r["images"] else ""
        if code=="E03":
            r["category"] = "正向评价（集体）"
            r["acceptance_decision"] = "建议纳入正向评价候选（集体）"
        r.setdefault("review_scope","candidate_followup" if code=="S01" else "original_queue")
        r["scholar_profiles"]=profile_cases.get(code,[])
        r["high_value"]=dict(
            known_scholar_positive="supported_candidate" if code=="E03" else "not_established",
            explicit_appraisal_or_adoption="supported_candidate" if code in positive or code in adopted else "not_established",
            appraisal=positive.get(code,"当前所查片段未确立对目标的明确正面评价。"),
            adoption=adopted.get(code,"当前所查片段未确立本研究直接采用或扩展目标方法。"),
            scope="署名团队的集体评价，含多个模型，个人背书未确立。" if code=="E03" else r["judgment"],
            next_action="追查到 X01；原 E01 保留二手转述，X01 为独立新增引用边。" if code=="E01" else
                        "先消除版本、粒度、全文或正文用途问题。" if code in blocked else
                        "实际阅读者复查原句、对象和身份来源后接受准确措辞。",
            identity_coverage="已核查所列合作者" if r["scholar_profiles"] else "尚未独立核实全体作者荣誉，保留未知")
        tier=3 if code in positive or code in adopted else 0 if code in blocked else 2 if r["category"]=="性能比较" else 1
        citing_year=2023 if code=="X01" else citing_years.get(r["citing"])
        bonus=int(bool(tier and citing_year and any(p["year"] is not None and p["year"] < citing_year
                                                   for p in r["scholar_profiles"])))
        r["priority"]=dict(score=tier*10+bonus,evidence_tier=tier,scholar_bonus=bonus,
            citing_year=citing_year,
            rationale="展示排序采用证据层级×10＋已核实且早于所查版本的荣誉加1；属于展示规则，非科学影响力估计。")
    by_code= {r["code"]:r for r in rows}
    r=by_code["E01"]
    src=pdf_index[r["sha256"]]
    shot=capture(src,19,"[73]","E01-expansion-reference.png",below=65)
    if not any(s["image"]==shot["image"] for s in r["images"]):
        r["images"].append(shot)
    write(DESK/"关系意见.json",rows)
    write(HIGH/"引用团队身份.json",dict(checked_at=datetime.now(timezone.utc).isoformat(),
        scope="优先核对能与原文署名关联的六位合作者；其他成员与头衔保持未知。",profiles=profiles))
    write(HIGH/"扩展关系.json",dict(formal_pool=177,formal_queue=30,
        additional_unique_edges=1,combined_discovered_edges=178,
        edges=[dict(code="X01",target=result["target"],citing=result["citing"],parent="E01",
                    trigger="secondary_adoption_claim",reference=73,status=result["status"])]))
    write(HIGH/"排序规则.json",dict(default_mode="high_value",score="evidence_tier * 10 + verified_preexisting_honor",
        evidence_tiers={"3":"明确正评或采用候选","2":"性能比较","1":"方法介绍、背景或二手线索","0":"冲突、未读或用途未知"},
        honor_bonus=1,unknown_honor="未独立核实，不获得声誉排序加成；不表示作者没有荣誉。",
        authority_scope="以署名团队为单位；不推断每位合作者都作出个人背书。",
        original_queue=30,additional_reviewed_edges=2))
    # Register the new edge separately from the frozen A pool.
    source_dir=BASE/"档案/sources"/result["sha256"]
    source_dir.mkdir(exist_ok=True)
    original=source_dir/"original.pdf"
    if not original.exists():
        original.write_bytes(primary.read_bytes())
    method_text=" ".join(pymupdf.open(primary)[3].get_text().split())
    quote=method_text[method_text.index("We leverage LGESQL"):].split("Considering a generated")[0].strip()
    original_record=dict(evidence_id="X01",paper_id=result["target"],citing_id=result["citing"],
        check_status="partial",quote=quote,
        position=dict(pdf_page=4),source_url=result["pdf_url"],version=extension["version"],
        labels=["method_use"],include_in_main=None,notes="C followup proposal; reader acceptance pending")
    case=dict(id=extension["archive_id"],original=original_record,steps=read(HIGH/"G3R扩展过程/process_log.json"),
        ai_review=extension["judgment"],followup=None,
        documents=[dict(sha256=result["sha256"],urls=[result["pdf_url"]],path=original.relative_to(BASE/"档案").as_posix())],
        extracts=[],human_reviewed=False,origin="C reference followup")
    write(BASE/"档案/cases"/extension["archive_id"]/"record.json",case)
    for name in ["catalogue.seed.sqlite","catalogue.sqlite"]:
        path=BASE/"档案"/name
        if not path.exists():
            continue
        with sqlite3.connect(path) as db:
            db.execute("INSERT OR REPLACE INTO cases VALUES (?,?)",(case["id"],json.dumps(case,ensure_ascii=False)))
            payload=dict(id=case["id"],target=result["target"],citing_id=result["citing"],title=result["title"],
                corpus="c_followup",source_run_id="C-E01-reference-followup",has_case=True,
                candidate_selected=True,selected_for_deep_read=True,relation_status="primary_text_checked",
                authors=[],check_status="partial")
            db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)",("c_followup",case["id"],json.dumps(payload,ensure_ascii=False)))
    print("30 original relationships + S01 + X01 enriched")

if __name__=="__main__":
    main()
