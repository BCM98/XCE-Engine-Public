"""XCE optional expanded Image3D local CLI. No changes to historical commands."""
from pathlib import Path
import sys,json,argparse
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'extensions/image3d-extra'),str(ROOT/'src')]
from xce_extra_catalog import IDS,USES,TIERS,TRIPO_IDS,catalog,spec,plan,download,prepare_plan,prepare,prepared_paths
from xce_extra_runner import model_job,run,handoff,build_command,load_handoff
from xce_workflow_router import GOALS,routes

def aux_map(values):
    out={}
    for v in values:
        if '=' not in v:raise ValueError('aux requires name=local_path')
        k,p=v.split('=',1)
        if not k or not p or k in out:raise ValueError('Invalid duplicate aux')
        out[k]=p
    return out
def main(argv=None):
    p=argparse.ArgumentParser(prog='xce_image3d_extra');s=p.add_subparsers(dest='op',required=True)
    s.add_parser('catalog');sp=s.add_parser('describe');sp.add_argument('provider',choices=IDS)
    a=s.add_parser('route');a.add_argument('goal',choices=GOALS);a.add_argument('--use-case',choices=USES,required=True);a.add_argument('--vram',type=float)
    for op in ('download-plan','download'):
        a=s.add_parser(op);a.add_argument('provider',choices=IDS);a.add_argument('kind',choices=('source','weights'));a.add_argument('--cache',required=True,type=Path);a.add_argument('--use-case',choices=USES,default='personal')
        if op=='download':
            a.add_argument('--accept-plan',required=True);a.add_argument('--accept-license',action='store_true');a.add_argument('--offline-source',type=Path)
    for op in ('prepare-plan','prepare'):
        a=s.add_parser(op);a.add_argument('provider',choices=TRIPO_IDS);a.add_argument('--cache',required=True,type=Path);a.add_argument('--use-case',choices=USES,default='personal')
        if op=='prepare':
            a.add_argument('--accept-plan',required=True);a.add_argument('--accept-license',action='store_true');a.add_argument('--offline-bundle',type=Path)
    for op in ('job-plan','run'):
        a=s.add_parser(op);a.add_argument('provider',choices=IDS);g=a.add_mutually_exclusive_group(required=True);g.add_argument('--source-archive',type=Path);g.add_argument('--repo',type=Path);g.add_argument('--cache',type=Path,help='Verified Tripo combined cache')
        a.add_argument('--python',required=True,type=Path);a.add_argument('--model',type=Path);a.add_argument('--device',choices=('cpu','cuda'));a.add_argument('--image',type=Path);a.add_argument('--handoff-dir',type=Path);a.add_argument('--output',required=True,type=Path);a.add_argument('--mesh',type=Path);a.add_argument('--aux',action='append',default=[]);a.add_argument('--views',type=Path)
        a.add_argument('--tier',choices=TIERS,default='medium');a.add_argument('--seed',type=int,default=42);a.add_argument('--use-case',choices=USES,required=True);a.add_argument('--accept-license',action='store_true');a.add_argument('--trust-local-models',action='store_true')
        if op=='run':a.add_argument('--confirm-isolated-runtime',action='store_true')
    a=s.add_parser('handoff');a.add_argument('--mesh',required=True,type=Path);a.add_argument('--image',required=True,type=Path);a.add_argument('--output',required=True,type=Path)
    a=p.parse_args(argv)
    try:
        if a.op=='catalog':r=catalog()
        elif a.op=='describe':r=spec(a.provider)
        elif a.op=='route':r=routes(a.goal,a.use_case,a.vram)
        elif a.op=='download-plan':r=plan(a.provider,a.kind,a.cache,a.use_case)
        elif a.op=='download':r=download(a.provider,a.kind,a.cache,a.accept_plan,a.use_case,a.offline_source,a.accept_license)
        elif a.op=='prepare-plan':r=prepare_plan(a.provider,a.cache,a.use_case)
        elif a.op=='prepare':r=prepare(a.provider,a.cache,a.accept_plan,a.use_case,a.offline_bundle,a.accept_license)
        elif a.op=='handoff':r=handoff(a.mesh,a.image,a.output)
        else:
            if a.cache:
                if a.model is not None:raise ValueError('Use --cache alone, not --model')
                prepared=prepared_paths(a.provider,a.cache,a.use_case)
                a.source_archive=prepared['source_archive'];a.model=prepared['model']
            elif not a.model:raise ValueError('Choose explicit --model or prepared Tripo --cache')

            if a.handoff_dir:
                if a.provider!='hi3d' or a.image or a.mesh:raise ValueError('Use handoff only for Hi3D, instead of --image/--mesh')
                inp=load_handoff(a.handoff_dir);a.image=Path(inp['image']);a.mesh=Path(inp['mesh'])
            if not a.image:raise ValueError('Choose --image or --handoff-dir')
            if a.views and a.views.stat().st_size>16384:raise ValueError('View JSON too large')
            views=json.loads(a.views.read_text()) if a.views else None
            j=model_job(a.provider,a.python,a.model,a.image,a.output,a.seed,a.tier,a.use_case,a.accept_license,a.mesh,aux_map(a.aux),views,a.trust_local_models,a.device)
            if a.op=='job-plan':
                r={'schema':'xce.image3d-extra-job-plan/1','provider':a.provider,'job':j,'source_archive':str(a.source_archive) if a.source_archive else None,'repo':str(a.repo) if a.repo else None,'status':'planning-only','notice':'Source, model and GPU gates run before provider execution. No generated output.'}
                # Backend argv may require staged source; report without pretending a run.
                try:r['argv']=build_command(a.provider,j)
                except (ValueError,OSError,RuntimeError) as e:r['command_preparation']=str(e)
            else:r=run(a.provider,j,a.source_archive,a.repo,a.confirm_isolated_runtime)
        print(json.dumps(r,ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,RuntimeError,KeyError,TypeError) as e:
        print(json.dumps({'status':'error','message':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
