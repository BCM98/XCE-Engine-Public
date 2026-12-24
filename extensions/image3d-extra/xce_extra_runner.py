"""XCE extra local inference guard and real geometry handoff."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from xce_extra_catalog import get_provider,spec,safe_path,sha,relative,extract_pinned_archive,USES,TIERS,TRIPO_IDS
ROOT=Path(__file__).resolve().parents[2]
MAX_GLB=512*1024**2

def inspect_glb(p):
    p=safe_path(p,'file')
    if p.suffix.lower()!='.glb' or not 32<=p.stat().st_size<=MAX_GLB:raise ValueError('Expected bounded GLB 2.0')
    b=p.read_bytes()
    if b[:4]!=b'glTF' or struct.unpack_from('<I',b,4)[0]!=2 or struct.unpack_from('<I',b,8)[0]!=len(b):raise ValueError('Invalid GLB')
    n,tag=struct.unpack_from('<II',b,12)
    if tag!=0x4e4f534a or n>32*1024**2 or 20+n>len(b):raise ValueError('Invalid GLB JSON')
    d=json.loads(b[20:20+n])
    def uris(v):
        if isinstance(v,dict):
            return 'uri' in v or any(uris(x) for k,x in v.items() if k!='extras')
        if isinstance(v,list):return any(uris(x) for x in v)
        return False
    if uris(d):raise ValueError('GLB external or URI resources forbidden')
    return b,d

def portable(source,out):
    from xce.image3d_bridge import portable_glb
    b,d=inspect_glb(source)
    converted,r=portable_glb(b)
    target=safe_path(out)
    with target.open('xb') as f:f.write(converted)
    return {'source_sha256':r['source_sha256'],'portable_sha256':r['portable_sha256'],'mesh_count':len(d.get('meshes',[])),'skin_count':len(d.get('skins',[])),
            'joint_count':max((len(s.get('joints',[])) for s in d.get('skins',[])),default=0),'texture_count':len(d.get('textures',[])),
            'converted_webp':r['converted_webp']}

def _required(s,model):
    for x in s.get('model_files',[]):
        if isinstance(x,str):safe_path(model/relative(x),'file')
        elif isinstance(x,dict) and x.get('path'):
            p=safe_path(model/relative(x['path']),'file')
            if x.get('bytes') is not None and p.stat().st_size!=x['bytes']:raise ValueError('Model file size mismatch')
            if x.get('sha256') and sha(p)!=x['sha256']:raise ValueError('Model file hash mismatch')

def permission(s,use_case,accept_license,stage3=False):
    if not s.get('ready',False) and not (stage3 and s.get('stage3_ready')):raise ValueError(s.get('reason','Adapter blocked'))
    if use_case not in USES or not accept_license:raise ValueError('Choose intended use and acknowledge provider terms')
    if s.get('requires_noncommercial_research') or s.get('license',{}).get('commercial_allowed') is False:
        if use_case!='noncommercial-research':raise ValueError('Provider chain restricted to noncommercial research')
    if s.get('allowed_uses') and use_case not in s['allowed_uses']:raise ValueError('Usage not allowed by provider terms')
    if use_case=='commercial' and s.get('license',{}).get('commercial_allowed') is not True:raise ValueError('Commercial permission not established')

def model_job(pid,python,model,image,out,seed,tier,use_case,accept_license,mesh=None,aux=None,views=None,local_model_trust=False,device=None):
    s=spec(pid);permission(s,use_case,accept_license,bool(views))
    if tier not in TIERS or type(seed) is not int or not 0<=seed<=2147483647:raise ValueError('Invalid tier or seed')
    if s.get('requires_local_model_trust') and not local_model_trust:raise ValueError('Explicit trusted local model acknowledgement required')
    if device is not None and device not in ('cpu','cuda'):raise ValueError('Choose device CPU or CUDA')
    if device=='cpu' and (pid not in TRIPO_IDS or s.get('gpu',{}).get('cpu_supported') is not True):
        raise ValueError('Selected provider does not support the explicit CPU route')

    p=Path(python).expanduser().absolute()
    if '..' in p.parts or not p.is_file() or not p.resolve().is_file():raise ValueError('Choose installed local Python executable')
    m=safe_path(model,'dir');i=safe_path(image,'file');o=safe_path(out)
    if o.exists() or not o.parent.is_dir():raise ValueError('Output directory must be new')
    if i.suffix.lower() not in ('.png','.jpg','.jpeg') or i.stat().st_size>32*1024**2:raise ValueError('Choose a local PNG/JPEG image')
    from PIL import Image
    with Image.open(i) as im:
        if im.format not in ('PNG','JPEG') or max(im.size)>8192 or min(im.size)<16:raise ValueError('Invalid or oversized input image')
        im.verify()
    if pid in TRIPO_IDS:
        provider=get_provider(pid)
        validator=getattr(provider,'validate_image',None) or getattr(provider,'segmented_image',None)
        if validator:validator(i)  # Local only, before costly model hashes.
    if mesh:inspect_glb(mesh)
    _required(s,m)
    aux={k:str(safe_path(v)) for k,v in (aux or {}).items()}
    v={}
    for k,entry in (views or {}).items():v[k]=str(safe_path(entry,'file'))
    job={'repo':str(o/'_repo'),'python':str(p),'model':str(m),'image':str(i),'output':str(o),'seed':seed,'tier':tier,
            'mesh':str(safe_path(mesh,'file')) if mesh else None,'aux':aux,'views':v,'use_case':use_case,'accept_license':accept_license,
            'local_model_trust':local_model_trust,'trust_local_models':local_model_trust,'confirm_isolated_runtime':True}
    if pid in TRIPO_IDS:
        job['device']=device or 'cuda'
        if mesh or aux or views:raise ValueError('Tripo accepts one image, not mesh, auxiliary paths or multiple views')
    return job

def _source_stage(s,archive,repo,dest):
    if bool(archive)==bool(repo):raise ValueError('Provide exactly one pinned source archive or local clean Git checkout')
    if archive:extract_pinned_archive(archive,dest,s['source'])
    else:
        from xce.image3d_runtime_guard import check_checkout
        p=safe_path(repo,'dir');check_checkout(p,s['commit'])
        # Export tracked source (not ignored files or local credentials). No shell.
        # A local archive still needs safe extraction, but its hash is not the GitHub archive hash.
        with tempfile.TemporaryDirectory() as t:
            archive=Path(t)/'source.zip'
            subprocess.run(['git','-C',str(p),'archive','--format=zip','--prefix=source/','-o',str(archive),s['commit']],check=True,timeout=120)
            extract_pinned_archive(archive,dest,{'bytes':archive.stat().st_size,'sha256':sha(archive)})

def gpu_preflight(s,python,tier,device=None):
    from xce.image3d_bridge import probe
    r=probe(python);devices=r.get('devices',[]);idx=r.get('current_device')
    if device=='cpu':
        if s['id'] not in TRIPO_IDS or s.get('gpu',{}).get('cpu_supported') is not True:
            raise ValueError('CPU execution is not supported by selected provider')
        if r.get('platform')!='linux' or r.get('torch') is not True:
            raise ValueError('Blocked hardware: CPU route requires a trusted local Linux PyTorch runtime')
        return dict(r,selected_device='cpu')
    if device not in (None,'cuda'):raise ValueError('Invalid inference device')

    if r.get('platform')!='linux' or not r.get('cuda') or type(idx) is not int or not 0<=idx<len(devices):
        raise ValueError('Blocked hardware: selected local runtime has no verified Linux CUDA device')
    g=s.get('gpu',{});minimum=g.get('min_vram_gb') or g.get('minimum_vram_gb') or g.get('minimum_gb') or 0
    if not isinstance(minimum,(int,float)):minimum=0
    if s['id']=='hi3d':
        cap=subprocess.run([str(python),'-I','-c','import torch,json; print(json.dumps(torch.cuda.get_device_capability()))'],capture_output=True,text=True,timeout=30,check=False)
        if cap.returncode or tuple(json.loads(cap.stdout.strip().splitlines()[-1]))<(8,0):raise ValueError('Hi3D requires NVIDIA compute capability 8.0 or newer')
        if tier=='ultra':minimum=max(minimum,96)
    if s['id']=='pshuman':minimum=max(minimum,41)
    if s['id']=='anigen':minimum=max(minimum,18)
    if s['id']=='supratex':minimum=max(minimum,24)
    if devices[idx].get('vram_bytes',0)<minimum*1_000_000_000:raise ValueError(f'Blocked hardware: provider requires {minimum} GB for this route')
    return dict(r,selected_device='cuda') if device is not None else r

def build_command(pid,job):
    provider=get_provider(pid)
    if job.get('views') and hasattr(provider,'stage3_command'):cmd=provider.stage3_command(job,job['views'])
    else:cmd=provider.command(job)
    if not isinstance(cmd,list) or not cmd or not all(isinstance(x,(str,Path)) for x in cmd):raise ValueError('Provider did not return fixed argv')
    return [str(x) for x in cmd]

def _isolated_runtime():
    return sys.platform=='linux' and Path('/sys/class/net').is_dir() and not ({p.name for p in Path('/sys/class/net').iterdir()}-{'lo'})

def run(pid,job,archive=None,repo=None,confirm_isolated=False):
    s=spec(pid);permission(s,job['use_case'],job['accept_license'],bool(job.get('views')))
    if not confirm_isolated:raise ValueError('Explicit isolated runtime confirmation required; offline flags are not a sandbox')
    if not _isolated_runtime():
        raise ValueError('Blocked isolation: run inside a Linux network namespace/container with only loopback; offline environment flags alone do not prevent network access.')
    if pid in TRIPO_IDS:
        # Revalidate the actual selected files immediately before execution.
        # Never consume a client-supplied source path or argv as a recipe.
        fresh=model_job(pid,job['python'],job['model'],job['image'],job['output'],job['seed'],job['tier'],
                        job['use_case'],job['accept_license'],job.get('mesh'),job.get('aux'),job.get('views'),
                        job.get('local_model_trust',False),job.get('device'))
        if fresh!=job:raise ValueError('Tripo job inputs changed or contain unknown fields; replan')
        gpu=gpu_preflight(s,job['python'],job['tier'],job['device'])
    else:gpu=gpu_preflight(s,job['python'],job['tier'])
    out=Path(job['output']);out.mkdir(mode=0o700)
    _source_stage(s,archive,repo,Path(job['repo']))
    provider=get_provider(pid)
    preparation=None
    if hasattr(provider,'prepare'):
        preparation=provider.prepare(job)
    cmd=build_command(pid,job)
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HF_TOKEN','HUGGINGFACE','OPENAI','AWS_','GIT_','PYTHONPATH','PYTHONHOME'))}
    env['PYTHONPATH']=str(job['repo'])
    env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',WANDB_MODE='offline',PYTHONNOUSERSITE='1')
    if pid in TRIPO_IDS:
        # No ambient home, personal caches or API credentials are supplied to
        # new providers. All model deps must be selected and prepared offline.
        home=out/'_runtime-home';home.mkdir(mode=0o700)
        env={k:v for k,v in env.items() if k in
             {'PATH','LANG','LC_ALL','CUDA_VISIBLE_DEVICES','LD_LIBRARY_PATH','PYTHONPATH',
              'HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_DATASETS_OFFLINE','HF_HUB_DISABLE_TELEMETRY','WANDB_MODE','PYTHONNOUSERSITE'}}
        env.update(HOME=str(home),USERPROFILE=str(home),HF_HOME=str(home/'hf'),
                   TORCH_HOME=str(home/'torch'),XDG_CACHE_HOME=str(home/'cache'),
                   TMPDIR=str(home),TOKENIZERS_PARALLELISM='false')
        if job['device']=='cpu':env['CUDA_VISIBLE_DEVICES']=''

    with (out/'provider.log').open('xb') as log:
        proc=subprocess.run(cmd,cwd=job['repo'],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=env,check=False,timeout=7200,shell=False)
    if proc.returncode:raise RuntimeError('Provider failed; no generated artifact claimed. See provider.log')
    if hasattr(provider,'collect'):provider.collect(job)
    outputs=s.get('outputs',[]);candidates=[]
    for n in outputs:
        if isinstance(n,str):
            f=safe_path(out/relative(n))
            if f.is_file():candidates.append(f)
    if not candidates:raise RuntimeError('Provider did not produce expected model; see provider.log')
    model=candidates[0]
    validation=provider.validate_output(model) if hasattr(provider,'validate_output') else None
    if pid in TRIPO_IDS and (model.name!='mesh.glb' or model.suffix.lower()!='.glb'):
        raise RuntimeError('Tripo must produce the primary self-contained mesh.glb; no fallback artifact claimed')
    if model.suffix.lower()=='.glb':r=portable(model,out/'xce-portable.glb')
    elif model.suffix.lower()=='.obj':
        # OBJ is a real mesh but requires local texture/MTL review and GLB conversion before handoff.
        if model.stat().st_size>MAX_GLB:raise ValueError('OBJ too large')
        text=model.read_text(encoding='utf-8',errors='strict')
        if sum(x.startswith('v ') for x in text.splitlines())<3 or sum(x.startswith('f ') for x in text.splitlines())<1:raise ValueError('OBJ has no mesh')
        r={'source_sha256':sha(model),'portable_glb':False,'note':'OBJ saved; convert and validate textures in local Blender before XCE GLB handoff.'}
    else:raise RuntimeError('Unsupported output type')
    if validation is not None:r['geometry_validation' if pid in TRIPO_IDS else 'rig_validation']=validation
    result={'schema':'xce.image3d-extra-receipt/1','provider':pid,'commit':s['commit'],'image_sha256':sha(job['image']),
            'seed':job['seed'],'tier':job['tier'],'use_case':job['use_case'],'output':model.relative_to(out).as_posix(),
            'inspection':r,'gpu':gpu,'art_approval':'NOT_REVIEWED','source_license':s.get('license'), 'inference_verified_for_this_run':True}
    if pid in TRIPO_IDS:
        if not r.get('mesh_count'):raise ValueError('Tripo produced no drawable mesh')
        result.update(device=job['device'],scope='Static generated geometry. No anthropometric likeness, native face controls, automatic rig, hair/wardrobe separation or texture fidelity guarantee.',
                      source_archive_sha256=sha(archive) if archive else None)
    (out/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return result

def handoff(source,image,out,next_stage='hi3d'):
    if next_stage!='hi3d':raise ValueError('Only audited mesh-input refinement handoff supported')
    source=safe_path(source,'file');image=safe_path(image,'file');out=safe_path(out)
    if out.exists():raise ValueError('New handoff directory required')
    from PIL import Image
    with Image.open(image) as im:
        if im.format not in ('PNG','JPEG') or max(im.size)>8192:raise ValueError('Invalid reference image')
        im.verify()
    inspect_glb(source)
    out.mkdir(mode=0o700)
    proof=portable(source,out/'coarse.glb')
    suffix='.png' if image.suffix.lower()=='.png' else '.jpg'
    shutil.copyfile(image,out/('reference'+suffix))
    recipe={'schema':'xce.image3d-handoff/1','next_stage':next_stage,'coarse_mesh':'coarse.glb','original_image':'reference'+suffix,
            'mesh_sha256':proof['portable_sha256'],'image_sha256':sha(out/('reference'+suffix)),
            'note':'Same reference image must depict same object. Hi3D returns geometry-only; retain original textures and rig separately.'}
    (out/'handoff.json').write_text(json.dumps(recipe,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return recipe

def load_handoff(folder):
    folder=safe_path(folder,'dir');f=safe_path(folder/'handoff.json','file')
    if f.stat().st_size>16384:raise ValueError('Handoff manifest too large')
    r=json.loads(f.read_text(encoding='utf-8'))
    if r.get('schema')!='xce.image3d-handoff/1' or r.get('next_stage')!='hi3d':
        raise ValueError('Wrong handoff workflow')
    mesh=safe_path(folder/relative(r['coarse_mesh']),'file')
    image=safe_path(folder/relative(r['original_image']),'file')
    if sha(mesh)!=r.get('mesh_sha256') or sha(image)!=r.get('image_sha256'):
        raise ValueError('Handoff changed: restore exact inputs')
    inspect_glb(mesh)
    return {'mesh':str(mesh),'image':str(image),'next_stage':'hi3d'}
