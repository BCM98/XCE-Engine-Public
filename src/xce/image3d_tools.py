"""XCE optional AI3D tool library, CLI, and consent-bound download session."""
from pathlib import Path
from hashlib import sha256
import json,secrets,time,threading,sys,subprocess,shutil,os,platform
from .image3d_primary_pins import provider_contract,audit_primary_snapshot
from .image3d_download import make_plan,download
from .image3d_bridge import plan,probe,run,portable_glb

def host_gpu_probe():
    tool=shutil.which('nvidia-smi')
    if not tool and os.name=='nt':
        candidate=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'nvidia-smi.exe'
        if candidate.is_file():tool=str(candidate)
    if not tool:return {'state':'not_detected','platform':platform.system(),'devices':[],'note':'nvidia-smi not found; CUDA readiness is unknown. Model download is optional.'}
    try:
        r=subprocess.run([tool,'--query-gpu=name,memory.total,driver_version','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=8)
        devices=[]
        if r.returncode==0:
            for line in r.stdout.strip().splitlines():
                name,mem,driver=(v.strip()for v in line.rsplit(',',2))
                devices.append({'name':name,'vram_mib':int(mem),'driver':driver})
        return {'state':'detected'if devices else 'probe_failed','platform':platform.system(),'devices':devices,
                'note':'GPU inventory only; separately probe prepared Python/CUDA runtime. Official TRELLIS.2 is Linux-tested.'}
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return {'state':'probe_failed','platform':platform.system(),'devices':[],'note':'GPU inventory unavailable; not a compatibility pass.'}

def catalog():
    pix=provider_contract('pixal3d');tr=provider_contract('trellis2')
    def rows(spec):
        return [{'id':k,'bytes':v['primary_bytes'],'label':('Nhiều góc có camera' if k=='multi' else 'Một ảnh')}for k,v in spec['profiles'].items()]
    return {'schema':'xce.image3d-tool-library/1','providers':[
      {'id':'pixal3d','label':'Pixal3D (TencentARC)','profiles':rows(pix),'kinds':['model','source'],'eligible':True,'source_url':'https://github.com/TencentARC/Pixal3D','gpu':'NVIDIA / Linux, 24 GB documented base recommendation; actual VRAM varies','license':'MIT primary; separate dependencies may restrict use.'},
      {'id':'trellis2','label':'TRELLIS.2 (Microsoft)','profiles':rows(tr),'kinds':['model','source'],'eligible':True,'source_url':'https://github.com/microsoft/TRELLIS.2','gpu':'NVIDIA ≥24 GB; official Linux tested','license':'MIT primary; separate dependencies may restrict use.'},
      {'id':'comfy-core','label':'ComfyUI chính thức Pixal3D / TRELLIS.2','profiles':[],'kinds':[],'eligible':False,'source_url':'https://docs.comfy.org/','gpu':'Server local do người dùng cài sẵn; dùng graph API xác minh','license':'Check individual node/model terms; no arbitrary workflow execution.'},
      {'id':'rh-comfy','label':'RH-RunningHub Pixal3D (tham khảo)','profiles':[],'kinds':['source'],'eligible':False,'source_url':'https://github.com/RH-RunningHub/ComfyUI_RH_Pixal3D','gpu':'Local optional server; no automatic install','license':'Pinned vendor license academic-only; production auto-download disabled.'}],
      'hardware':host_gpu_probe(),
      'notice':'Model weights and inert source archives are optional. Separate trusted Python/CUDA runtime, restricted dependencies and explicit GPU test are required. No automatic execution or acceptance of third-party license gates.'}
class LibrarySession:
    def __init__(self,home):
        self.home=Path(home)/'image3d-tools';self.plans={};self.jobs={};self.lock=threading.Lock()
    def busy(self):
        with self.lock:return any(v['state'] in ('queued','downloading')for v in self.jobs.values())
    def action(self,key,payload):
        if key=='image3d-catalog':
            if payload is not None:raise ValueError('Catalog accepts no input')
            return catalog()
        if key=='image3d-download-plan':
            if type(payload)is not dict or set(payload)!={'provider','profile','kind'}:raise ValueError('Invalid AI3D plan selection')
            provider=payload['provider'];profile=payload['profile'];kind=payload['kind']
            if kind not in ('model','source') or provider not in ('pixal3d','trellis2','rh-comfy'):raise ValueError('Unknown provider')
            if kind=='source':profile='source'
            elif profile not in ('single','multi') or provider=='rh-comfy':raise ValueError('Unknown model profile')
            dest=self.home/provider/profile
            p=make_plan(provider,profile,dest)
            with self.lock:
                self.plans={k:v for k,v in self.plans.items() if v[0]>time.monotonic()}
                self.plans[p['plan_sha256']]=(time.monotonic()+900,p)
            return {**p,'host_gpu':host_gpu_probe()}
        if key=='image3d-download-start':
            if type(payload)is not dict or set(payload)!={'plan_sha256','consent'} or payload['consent']is not True:raise PermissionError('Explicit scoped consent required')
            with self.lock:
                if any(v['state'] in ('queued','downloading')for v in self.jobs.values()):raise ValueError('Finish current AI3D download first')
                pair=self.plans.pop(payload['plan_sha256'],None)
                if pair is None or pair[0]<=time.monotonic():raise ValueError('Plan expired; inspect again')
                p=pair[1];ob=p['observation']
                if not p['download_allowed'] or not ob['enough_space'] or ob['conflict']:raise ValueError('Download blocked: license, disk space or conflicting local files')
                job=secrets.token_hex(16);self.jobs[job]={'state':'queued','provider':p['provider'],'profile':p['profile'],'total_bytes':p['total_bytes'],'verified_files':0,'file_count':len(p['files']),'job_id':job}
            def worker():
                with self.lock:self.jobs[job]['state']='downloading'
                def progress(v):
                    with self.lock:
                        if v.get('status') in ('downloaded','already_verified'):self.jobs[job]['verified_files']+=1
                        self.jobs[job]['progress']=v
                try:
                    result=download(p,p['plan_sha256'],progress=progress)
                    with self.lock:self.jobs[job].update(state='complete',result=result)
                except Exception as e:
                    with self.lock:self.jobs[job].update(state='failed',error=str(e)[:500])
            threading.Thread(target=worker,daemon=True).start()
            return dict(self.jobs[job])
        if key=='image3d-download-status':
            if type(payload)is not dict or set(payload)!={'job_id'}:raise ValueError('Invalid AI3D job')
            with self.lock:
                if payload['job_id']not in self.jobs:raise ValueError('Unknown session job')
                return dict(self.jobs[payload['job_id']])
        raise ValueError('Unknown AI3D library operation')
def add_parsers(sub):
    p=sub.add_parser('image3d',help='Optional local image-to-3D tool library')
    d=p.add_subparsers(dest='image3d_op',required=True);d.add_parser('catalog')
    for op in ('download-plan','download'):
        a=d.add_parser(op);a.add_argument('provider',choices=['pixal3d','trellis2','rh-comfy']);a.add_argument('profile',choices=['single','multi','source']);a.add_argument('destination',type=Path)
        if op=='download':a.add_argument('--accept-plan',required=True)
    a=d.add_parser('probe');a.add_argument('--python',default=sys.executable)
    a=d.add_parser('audit');a.add_argument('provider',choices=['pixal3d','trellis2']);a.add_argument('profile',choices=['single','multi']);a.add_argument('model',type=Path)
    for op in ('plan','run'):
        a=d.add_parser(op);a.add_argument('backend',choices=['pixal3d','pixal3d-mv','trellis2']);a.add_argument('--repo',required=True,type=Path);a.add_argument('--python',required=True);a.add_argument('--model',required=True,type=Path);a.add_argument('--output',required=True,type=Path)
        z=a.add_mutually_exclusive_group(required=True);z.add_argument('--image',type=Path);z.add_argument('--views',type=Path)
        a.add_argument('--tier',choices=['low','medium','high','ultra'],default='medium');a.add_argument('--seed',type=int,default=42)
        if op=='run':a.add_argument('--confirm-isolated-runtime',action='store_true')
    a=d.add_parser('import-glb');a.add_argument('source',type=Path);a.add_argument('output',type=Path)
    a=d.add_parser('comfy-run');a.add_argument('image',type=Path);a.add_argument('output',type=Path);a.add_argument('--adapter',required=True,choices=['rh_pixal3d','comfy_core_pixal3d','comfy_core_trellis2']);a.add_argument('--workflow',type=Path);a.add_argument('--base-url',default='http://127.0.0.1:8188');a.add_argument('--confirm-academic',action='store_true')
def dispatch(a):
    op=a.image3d_op
    if op=='catalog':return catalog()
    if op in ('download-plan','download'):
        p=make_plan(a.provider,a.profile,a.destination);return p if op=='download-plan' else download(p,a.accept_plan)
    if op=='probe':return probe(a.python)
    if op=='audit':return audit_primary_snapshot(a.provider,a.profile,a.model,hash_files=True)
    if op in ('plan','run'):
        p=plan(backend=a.backend,repo=a.repo,python=a.python,model=a.model,output=a.output,image=a.image,views=a.views,tier=a.tier,seed=a.seed)
        return p if op=='plan' else run(p,confirm_isolated_runtime=a.confirm_isolated_runtime)
    if op=='import-glb':
        if a.source.is_symlink() or a.output.suffix.lower()!='.glb':raise ValueError('Invalid local GLB path')
        if not 0<a.source.stat().st_size<=512*1024**2:raise ValueError('GLB outside portable size limit')
        output,r=portable_glb(a.source.read_bytes())
        with a.output.open('xb')as f:f.write(output)
        return r
    if op=='comfy-run':
        if a.adapter=='rh_pixal3d' and not a.confirm_academic:raise PermissionError('Pinned RH vendor use restricted: academic-only profile required.')
        from .image3d_comfy import run as comfy_run
        return comfy_run(a.image,a.output,adapter=a.adapter,base_url=a.base_url,workflow=a.workflow)
    raise ValueError('Unknown Image3D command')
