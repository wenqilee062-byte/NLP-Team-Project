import argparse
from pathlib import Path
import json
from .reporting import build, check_bundle, load, write, export_schemas


def main(argv=None):
    p=argparse.ArgumentParser(description='Member C offline evidence reporting and consistency checks')
    sub=p.add_subparsers(dest='command',required=True)
    b=sub.add_parser('build')
    b.add_argument('--source',type=Path,default=Path('data/20261206-enriched'))
    b.add_argument('--handoff',type=Path,default=Path('handoff/20261206-member-b'))
    for name in ['evidence','process','review-results']:
        b.add_argument('--'+name,type=Path)
    b.add_argument('--output',type=Path,required=True)
    c=sub.add_parser('check');c.add_argument('bundle',type=Path);c.add_argument('--output',type=Path)
    s=sub.add_parser('schemas');s.add_argument('--output',type=Path,required=True)
    args=p.parse_args(argv)
    try:
        if args.command=='build':
            bundle=build(args.source,args.handoff,args.output,args.evidence,args.process,args.review_results)
            print(json.dumps({'output':str(args.output),'coverage':bundle['coverage'],'completion':bundle['completion']},ensure_ascii=False))
        elif args.command=='check':
            result=check_bundle(load(args.bundle))
            if args.output:
                if args.output.exists(): raise ValueError('Use a new check output path')
                write(args.output,result)
            print(json.dumps(result,ensure_ascii=False))
        else:
            export_schemas(args.output)
        return 0
    except (ValueError,OSError,KeyError,TypeError) as exc:
        print('C check failed: '+str(exc));return 2
