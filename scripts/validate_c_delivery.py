"""Check distributed relationships, original run, source hashes and A annotations."""
import hashlib
import json
from pathlib import Path

from scholar_a.evaluation import HumanAnnotation
from scholar_b.cli import validate_artifacts

ROOT = Path(__file__).resolve().parents[1]


def main():
    evidence = ROOT / "deliverables/课程提交框架/02_系统输出与证据"
    provenance = evidence / "档案/provenance"
    result = validate_artifacts(provenance / "evidence.json", provenance / "process_log.json",
                                ROOT / "handoff/20261206-member-b")
    relations = json.loads((evidence / "关系核验/关系意见.json").read_text(encoding="utf-8"))
    assert len(relations) == 32
    assert len({(r['target'], r['citing']) for r in relations}) == 32
    assert sum(r['review_scope'] == 'original_queue' for r in relations) == 30
    assert sum(bool(r['images']) for r in relations[:30]) == 29
    for row in relations:
        for shot in row['images']:
            assert (evidence / "关系核验" / shot['image']).is_file()
        for profile in row.get('scholar_profiles', []):
            for source in [profile['source'], profile.get('extra_source')]:
                if source:
                    assert hashlib.sha256((evidence / source['file']).read_bytes()).hexdigest() == source['sha256']
            for shot in profile['images']:
                assert (evidence / "关系核验" / shot['image']).is_file()
    annotations = json.loads((ROOT / "evaluation/member-a-review-working-20261206/annotations-ai-reviewed-1209.json").read_text(encoding="utf-8"))
    assert len(annotations['cases']) == 24
    for row in annotations['cases']:
        HumanAnnotation.model_validate(row)
    sources = json.loads((evidence / "A24核验记录-1209/核验结果.json").read_text(encoding="utf-8"))
    for row in sources:
        for source in row['evidence']:
            assert hashlib.sha256((ROOT / source['file']).read_bytes()).hexdigest() == source['file_sha256']
    for path in (evidence / "档案/cases").glob('*/record.json'):
        case = json.loads(path.read_text(encoding="utf-8"))
        for source in case['documents']:
            assert hashlib.sha256((evidence / '档案' / source['path']).read_bytes()).hexdigest() == source['sha256']
    print(json.dumps(dict(native_validation=result, relationships=30, supplemental=2,
                         source_images=sum(len(r['images']) for r in relations), cards=24,
                         original_short_quotes=20), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
