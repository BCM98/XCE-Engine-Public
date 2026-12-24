"""XCE Humanoit tool library and verified local GLB handoff."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'extensions/humanoit-xce'),str(ROOT/'extensions/image3d-extra'),str(ROOT/'src')]
def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ('catalog','download-plan','download','cache-doctor','source-doctor'):
        from xce_humanoit_tools import main as m
        return m(argv)
    if argv and argv[0] in ('runtime-doctor','runtime-launch','launch'):
        from xce_humanoit_runtime import main as m
        return m([{'runtime-doctor':'doctor','runtime-launch':'launch','launch':'launch'}[argv[0]],*argv[1:]])
    p=argparse.ArgumentParser(prog='xce_humanoit',description='Optional independent editor; also source catalog/download/runtime-doctor/launch')
    sub=p.add_subparsers(dest='op',required=True)
    sub.add_parser('routes')
    d=sub.add_parser('route');d.add_argument('goal')
    d=sub.add_parser('inspect-project');d.add_argument('project',type=Path)
    d=sub.add_parser('inspect-glb');d.add_argument('source',type=Path)
    d=sub.add_parser('handoff');d.add_argument('source',type=Path);d.add_argument('output',type=Path);d.add_argument('--project',type=Path);d.add_argument('--origin',choices=('humanoit','xce-gnm','other','unspecified'),default='unspecified');d.add_argument('--accept-asset-terms',action='store_true');d.add_argument('--kind',choices=('posed-glb','animation-glb'))
    a=p.parse_args(argv)
    try:
        if a.op=='routes':
            from xce_humanoit_routes import routes
            r=routes()
        elif a.op=='route':
            from xce_humanoit_routes import route
            r=route(a.goal)
        elif a.op=='inspect-project':
            from xce_humanoit_bridge import inspect_project
            r=inspect_project(a.project)
        elif a.op=='inspect-glb':
            from xce_humanoit_bridge import inspect_glb
            r=inspect_glb(a.source)
        elif a.kind:
            if a.origin!='humanoit':raise ValueError('Typed Humanoit export must be self-declared Humanoit origin')
            from xce_humanoit_routes import handoff
            r=handoff(a.kind,a.source,a.output,accept_asset_terms=a.accept_asset_terms,project=a.project)
        else:
            from xce_humanoit_bridge import handoff
            r=handoff(a.source,a.output,origin=a.origin,project=a.project,accept_asset_terms=a.accept_asset_terms)
        print(json.dumps(r,ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,RuntimeError,TypeError,KeyError) as e:
        print(json.dumps({'status':'error','message':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
