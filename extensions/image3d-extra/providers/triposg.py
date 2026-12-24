"""Pinned local TripoSG image→geometry adapter; no BRIA/FlashVDM downloads.

The XCE catalog handles explicit source + safetensors approval, not this
module. The worker uses official TripoSGPipeline with a supplied local alpha
mask and the default hierarchical decoder, never the online demo script.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

ID='triposg'
REPO='VAST-AI-Research/TripoSG'
COMMIT='a2fce33522cebc080247ad35ab811aeeedc19581'
MODEL='VAST-AI/TripoSG'
MODEL_REV='2c1c516d22d58db486a058d98d31bb6177344e06'
SOURCE_SHA='5c2045cc9ac666e2a65bc91865b7aa84a3126d1d7f51ce73b72a4753612668b2'
ROOT=Path(__file__).resolve().parent
WEIGHTS=json.loads((ROOT/'triposg-weights.lock.json').read_text())
SOURCE_FILES=json.loads((ROOT/'triposg-source.lock.json').read_text())
# Quality here controls diffusion steps only. High/Ultra deliberately use
# the same documented native geometry decoder; no invented 4x triangle target.
TIERS={'low':25,'medium':35,'high':50,'ultra':50}
# Configs report these base versions; Torch CUDA and remaining compatible
# version suggestions are not a completed tested GPU environment lock.
PIP_REQUIREMENTS=[
 'diffusers==0.30.3','transformers==4.45.2','accelerate==1.0.1','huggingface-hub==0.25.2',
 'safetensors==0.4.5','numpy==1.22.3','scipy==1.10.1','scikit-image==0.20.0',
 'pillow==10.4.0','trimesh==4.5.3','einops==0.8.0','omegaconf==2.3.0',
 'peft==0.13.2','jaxtyping==0.2.34','typeguard==2.13.3','tqdm==4.66.6',
]
USES=('personal','noncommercial-research','commercial')

def spec():
    repo='https://github.com/'+REPO; blob=f'{repo}/blob/{COMMIT}/'
    return {'id':ID,'label':'TripoSG · image→3D (geometry)','repo_url':repo,'commit':COMMIT,
      'source':{'url':f'https://codeload.github.com/{REPO}/zip/{COMMIT}','bytes':16411443,
                'sha256':SOURCE_SHA,'allow_download':True,'reason':'Exact official source archive; optional restricted demo/decoder not used or redistributed by XCE.'},
      'license':{'name':'MIT (TripoSG main code and model card); retained third-party notices',
                 'code':'MIT plus Apache-2.0 Diffusers-derived code; standard decoder only.',
                 'model':'Model card MIT, embedded DINOv2-large weight SHA matches facebook/dinov2-large (Apache-2.0).',
                 'url':blob+'LICENSE','notice_url':blob+'NOTICE','model_license_url':f'https://huggingface.co/{MODEL}/blob/{MODEL_REV}/README.md',
                 'license_sha256':'0fc2acd0176b345d3da59f466861ad09b78698de4200739aeaa2ffc9ae7a6842',
                 'commercial_allowed':True,'commercial_conditions':'Retain MIT and Apache notices. User must have rights to inputs/output use. BRIA RMBG (noncommercial), FlashVDM and diso (noncommercial or separate terms) excluded from this inference path; do not infer their distribution rights from MIT.'},
      'weights':deepcopy(WEIGHTS),'weights_download_allowed':True,'model_revision':MODEL_REV,
      'model_files':[x['path'] for x in WEIGHTS],
      'weights_reason':'Nine exact entries from the pinned TripoSG Hugging Face revision; no BRIA, FlashVDM, diso, data upload, remote code or scribble model.',
      'allowed_uses':list(USES),'mode':'generate','ready':True,
      'reason':'Standard decoder local worker integrated and guard tested. Actual trained GPU inference still unverified by XCE.',
      'gpu':{'required':True,'cpu_supported':False,'vendor':'NVIDIA','os':'Linux',
             'minimum_vram_gib':8,'minimum_vram_gb':8,'note':'Upstream says ≥8GB CUDA. Actual peak on XCE not measured. No CPU or silent provider fallback.'},
      'runtime':{'python':'3.10','torch':'torch==2.5.1+cu124; torchvision==0.20.1+cu124 (suggested CUDA build, not installed/tested here)',
                 'pip_requirements':list(PIP_REQUIREMENTS),'install_on_behalf_of_user':False,
                 'isolated_environment_required':True,'compatibility_note':'Source recommends Python 3.10; Diffusers/Transformers baseline recorded in pinned configs. Suggested environment pins are not a full platform-tested transitive lock. Separate explicit dependency installation required; no driver modifications.'},
      'image_requirements':{'mode':'RGBA','format':'PNG','reason':'Pre-segmented single subject with meaningful transparent foreground/background. This avoids the separately licensed BRIA demo. A JPG or fully opaque image is not accepted.'},
      'inputs':['single foreground RGBA PNG','local verified model','isolated CUDA runtime'],
      'outputs':['mesh.glb'],'tiers':dict(TIERS),
      'references':[blob+'README.md',blob+'scripts/inference_triposg.py',blob+'triposg/pipelines/pipeline_triposg.py',
                    f'https://huggingface.co/{MODEL}/tree/{MODEL_REV}',
                    'https://huggingface.co/facebook/dinov2-large'],
      'limits':['Geometry-only normalized shape synthesis, not exact photo/person identity, no PBR textures, rig, animation, separate editable hair/garment or real-world scale guarantee.',
                'Tier sets diffusion steps only; native default octree 8/9; High and Ultra same by design; no guaranteed polygon counts.',
                'Requires separately prepared foreground transparency. No BRIA RMBG, optional FlashVDM/diso, external GPU service, or hidden model download.']}

def _local(raw,what,kind='file',allow_python_link=False):
    if raw is None or not str(raw) or '://' in str(raw):raise ValueError('Expected local '+what)
    p=Path(raw).expanduser().absolute()
    if '..' in p.parts:raise ValueError('Unsafe '+what)
    if not allow_python_link and any(x.is_symlink() for x in (p,*p.parents)):raise ValueError('Unsafe symlink: '+what)
    if kind=='file' and not p.is_file():raise ValueError('Missing '+what)
    if kind=='dir' and not p.is_dir():raise ValueError('Missing '+what)
    return p

def _hash(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
    return h.hexdigest()

def verify_files(directory,rows):
    for row in rows:
        p=_local(directory/row['path'],'pinned '+row['path'])
        if p.stat().st_size!=row['bytes'] or _hash(p)!=row['sha256']:
            raise ValueError('Pinned file size/hash mismatch: '+row['path'])

def _exact_model(model):
    # Avoid alternate formats or unreviewed metadata in model loader paths.
    required={x['path'] for x in WEIGHTS}
    dirs={str(Path(x).parent.as_posix()) for x in required if '/' in x}
    actual=set()
    for p in model.rglob('*'):
        if p.is_symlink():raise ValueError('Model symlinks forbidden')
        rel=p.relative_to(model).as_posix()
        if p.is_dir():
            if rel not in dirs:raise ValueError('Unregistered model directory '+rel)
        elif p.is_file():
            actual.add(rel)
        else:raise ValueError('Unexpected model filesystem entry')
    if actual!=required:raise ValueError('TripoSG needs only the nine exact XCE-downloaded model files; unexpected or missing model inventory')
    verify_files(model,WEIGHTS)

def segmented_image(path):
    """Deterministic local crop/composite following upstream alpha path.
    Alpha is required; no background-removal model or user image network call.
    """
    from PIL import Image
    with Image.open(path) as im:
        if im.format!='PNG' or im.mode!='RGBA' or min(im.size)<16 or max(im.size)>8192:
            raise ValueError('TripoSG expects a pre-segmented RGBA PNG (16–8192 px), not opaque JPG/RGB')
        if getattr(im,'n_frames',1)!=1:raise ValueError('Use one still PNG')
        im.load()
        # Upstream alpha mask requires appreciable transparent and opaque pixels.
        hist=im.getchannel('A').histogram();n=im.width*im.height
        if sum(hist[:13])<max(1,int(.01*n)) or sum(hist[243:])<max(1,int(.01*n)):
            raise ValueError('Use a genuinely segmented RGBA PNG with transparent background and opaque subject (at least ~1% each)')
        if max(im.size)>2000:
            scale=2000/max(im.size);im=im.resize(tuple(max(1,int(v*scale)) for v in im.size),Image.Resampling.LANCZOS)
        box=im.getchannel('A').getbbox()
        if not box:raise ValueError('Empty foreground mask')
        cropped=im.crop(box);w,h=cropped.size
        if min(w,h)<8:raise ValueError('Foreground too small')
        canvas=Image.new('RGB',(int(w+2*(max(w,h)*.1+(max(w,h)-w)/2)),
                                 int(h+2*(max(w,h)*.1+(max(w,h)-h)/2))),'white')
        canvas.paste(cropped.convert('RGB'),((canvas.width-w)//2,(canvas.height-h)//2),cropped.getchannel('A'))
        return canvas

def _job(job):
    if not job.get('accept_license') or job.get('use_case') not in USES:
        raise ValueError('TripoSG requires chosen use and explicit terms acknowledgement')
    if job.get('device','cuda')!='cuda':raise ValueError('TripoSG requires NVIDIA CUDA; CPU not implemented')
    if job.get('tier') not in TIERS or type(job.get('seed')) is not int or not 0<=job['seed']<=2147483647:
        raise ValueError('Invalid TripoSG tier/seed')
    if job.get('mesh') or job.get('aux') or job.get('views'):raise ValueError('TripoSG is a single-image route; no arbitrary aux or mesh')
    rep=_local(job.get('repo'),'source','dir');model=_local(job.get('model'),'local model','dir')
    im=_local(job.get('image'),'image');out=_local(job.get('output'),'job output','dir')
    py=_local(job.get('python'),'runtime',allow_python_link=True)
    if im.stat().st_size>32*1024**2 or im.suffix.lower()!='.png':raise ValueError('Pre-segmented bounded PNG required')
    dest=out/'mesh.glb'
    if dest.exists() or dest.is_symlink():raise ValueError('TripoSG output already exists')
    segmented_image(im)
    return py,rep,model,im,out

def prepare(job):
    py,repo,model,image,out=_job(job)
    # Guard before subprocess; model and source full hashes also checked in worker.
    verify_files(repo,[r for r in SOURCE_FILES if r['path'] in ('LICENSE','NOTICE','triposg/pipelines/pipeline_triposg.py')])
    return {'licensed_route':'default_decoder_presegmented_RGBA','model_revision':MODEL_REV,'inference_claimed':False}

def command(job):
    py,repo,model,image,out=_job(job)
    return [str(py),'-I',str(Path(__file__).resolve()),'worker','--repo',str(repo),'--model',str(model),
            '--image',str(image),'--output',str(out),'--seed',str(job['seed']),'--tier',job['tier'],
            '--use-case',job['use_case'],'--accept-license','--confirm-isolated']

def _offline(work):
    if sys.platform!='linux' or not Path('/sys/class/net').is_dir() or {p.name for p in Path('/sys/class/net').iterdir()}-{'lo'}:
        raise RuntimeError('TripoSG requires a Linux network namespace/container with only loopback. No offline-only flag substitutes for isolation.')
    for k in list(os.environ):
        if k.upper().startswith(('HF_TOKEN','HUGGINGFACE','OPENAI','AWS_','WANDB_API','PYTHONPATH','PYTHONHOME')):
            os.environ.pop(k,None)
    for k in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_DATASETS_OFFLINE','HF_HUB_DISABLE_TELEMETRY','DO_NOT_TRACK'):
        os.environ[k]='1'
    for k in ('HF_HOME','TORCH_HOME','XDG_CACHE_HOME','TMPDIR'):
        d=work/k;d.mkdir();os.environ[k]=str(d)
    def audit(name,args):
        if name in ('socket.connect','socket.bind','socket.getaddrinfo','socket.sendto','socket.gethostbyaddr','socket.gethostbyname'):
            raise RuntimeError('Offline TripoSG network blocked')
    sys.addaudithook(audit)

def _stage(repo,destination):
    # Only approved source files copied into the private import root.
    # Unused FlashVDM and all executable demo/preprocessing scripts stay out.
    from shutil import copyfile
    for r in SOURCE_FILES:
        src=_local(repo/r['path'],'pinned source '+r['path'])
        dst=destination/r['path'];dst.parent.mkdir(parents=True,exist_ok=True)
        copyfile(src,dst)
    verify_files(destination,SOURCE_FILES)

def _worker(a):
    if not a.accept_license or not a.confirm_isolated:raise ValueError('Explicit terms acknowledgement and isolated runtime confirmation required')
    repo=_local(a.repo,'source','dir');model=_local(a.model,'model','dir');image=_local(a.image,'image');out=_local(a.output,'output','dir')
    if image.stat().st_size>32*1024**2:raise ValueError('Input too large')
    dst=out/'mesh.glb'
    if dst.exists() or dst.is_symlink():raise ValueError('Output already exists')
    if not 0<=a.seed<=2147483647:raise ValueError('Invalid seed')
    with tempfile.TemporaryDirectory(prefix='_triposg-private-',dir=out) as t:
        work=Path(t)
        _offline(work)
        if sys.version_info[:2]!=(3,10):raise RuntimeError('Use a separate TripoSG Python 3.10 runtime (upstream recommendation).')
        try: import torch
        except ImportError as e:raise RuntimeError('Install an explicitly selected CUDA PyTorch runtime and dependencies first; no packages installed automatically') from e
        if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable; no TripoSG model produced')
        if torch.cuda.get_device_properties(torch.cuda.current_device()).total_memory<8_000_000_000:
            raise RuntimeError('TripoSG requires at least 8 GB CUDA VRAM')
        rgb=segmented_image(image);_exact_model(model)
        stage=work/'source';_stage(repo,stage);sys.path.insert(0,str(stage))
        import numpy as np
        import trimesh
        from triposg.pipelines.pipeline_triposg import TripoSGPipeline
        # The pinned official model index points at these registered local
        # components. Explicit safetensors/local-only avoids demo downloads.
        with torch.inference_mode():
            np.random.seed(a.seed);torch.manual_seed(a.seed)
            pipe=TripoSGPipeline.from_pretrained(str(model),local_files_only=True,
                        use_safetensors=True,torch_dtype=torch.float16).to('cuda',torch.float16)
            results=pipe(image=rgb,generator=torch.Generator(device='cuda').manual_seed(a.seed),
                         num_inference_steps=TIERS[a.tier],guidance_scale=7.0,
                         dense_octree_depth=8,hierarchical_octree_depth=9,use_flash_decoder=False).samples
            if len(results)!=1:raise RuntimeError('Unexpected TripoSG sample count')
            p=np.asarray(results[0][0],dtype=np.float32);f=np.asarray(results[0][1])
            if p.ndim!=2 or p.shape[1]!=3 or len(p)<3 or not np.isfinite(p).all() or f.ndim!=2 or f.shape[1]!=3 or len(f)<1 or f.dtype.kind not in 'iu' or f.min()<0 or f.max()>=len(p):
                raise RuntimeError('Invalid native TripoSG mesh')
            mesh=trimesh.Trimesh(p,np.ascontiguousarray(f))
            binary=mesh.export(file_type='glb')
        temporary=work/'native.glb';temporary.write_bytes(binary)
        count=validate_output(temporary)
        # No claimed output until exact actual bytes validate.
        with dst.open('xb') as output:output.write(binary)
        print(json.dumps({'provider':ID,'model_revision':MODEL_REV,'source_commit':COMMIT,'seed':a.seed,
                 'tier':a.tier,'inference_steps':TIERS[a.tier],'decoder':'default_hierarchical','mesh':count}))

def validate_output(path):
    """Bounded embedded indexed triangle validation; no texture or rig claim."""
    p=_local(path,'generated GLB')
    sz=p.stat().st_size
    if p.suffix.lower()!='.glb' or not 32<=sz<=512*1024**2:raise ValueError('Expected bounded GLB 2.0')
    with p.open('rb') as r:
        header=r.read(20)
        magic,version,total,jslen,tag=struct.unpack('<4s4I',header)
        if (magic,version,total,tag)!=(b'glTF',2,sz,0x4e4f534a) or not 0<jslen<=32*1024**2 or jslen%4:raise ValueError('Invalid TripoSG GLB header')
        d=json.loads(r.read(jslen));h=r.read(8)
        if len(h)!=8:raise ValueError('Missing binary buffer')
        size,kind=struct.unpack('<II',h)
        if kind!=0x004e4942 or sz!=28+jslen+size:raise ValueError('Invalid binary buffer')
        binary=r.read(size)
    def external(v):
        if isinstance(v,dict):return 'uri'in v or any(external(i) for i in v.values())
        if isinstance(v,list):return any(external(i) for i in v)
        return False
    if external(d) or d.get('asset',{}).get('version')!='2.0' or len(d.get('buffers',[]))!=1 or not 0<=size-d['buffers'][0]['byteLength']<=3:
        raise ValueError('Invalid or external TripoSG GLB')
    if any(d.get(k) for k in ('textures','images','skins','animations')):raise ValueError('Unexpected material resource or rig for standard geometry-only TripoSG')
    def acc(i,typ,ctypes):
        a=d['accessors'][i]
        if a.get('sparse') or a.get('type')!=typ or a.get('componentType') not in ctypes:raise ValueError('Unexpected TripoSG accessor')
        v=d['bufferViews'][a['bufferView']]
        fmt,bytesize={5126:('f',4),5121:('B',1),5123:('H',2),5125:('I',4)}[a['componentType']]
        cols=3 if typ=='VEC3' else 1;w=bytesize*cols
        start=v.get('byteOffset',0)+a.get('byteOffset',0);stride=v.get('byteStride',w);n=a['count']
        if v.get('buffer',0)!=0 or type(n)is not int or n<1 or start<0 or stride<w or start+(n-1)*stride+w>min(len(binary),v.get('byteOffset',0)+v['byteLength']):raise ValueError('Out-of-bounds accessor')
        unpack=struct.Struct('<'+fmt*cols).unpack_from
        return n,(unpack(binary,start+j*stride) for j in range(n))
    counts={'vertices':0,'triangles':0,'nondegenerate_triangles':0,'degenerate_triangles':0,'mesh_count':0,'texture_count':0,'skin_count':0}
    for m in d.get('meshes',[]):
        counts['mesh_count']+=1
        for pr in m.get('primitives',[]):
            if pr.get('mode',4)!=4 or 'indices' not in pr or 'POSITION' not in pr.get('attributes',{}):raise ValueError('Expected indexed triangles')
            nv,pv=acc(pr['attributes']['POSITION'],'VEC3',(5126,));nf,idx=acc(pr['indices'],'SCALAR',(5121,5123,5125))
            if nv<3 or nf<3 or nf%3:raise ValueError('Invalid triangle geometry')
            from array import array
            vertices=array('f')
            for v in pv:
                if not all(math.isfinite(x) for x in v):raise ValueError('Non-finite vertex')
                vertices.extend(v)
            good=bad=0
            for i in range(nf//3):
                ids=[next(idx)[0],next(idx)[0],next(idx)[0]]
                if not all(0<=x<nv for x in ids):raise ValueError('Invalid triangle index')
                if len(set(ids))!=3:bad+=1;continue
                a,b,c=[vertices[3*x:3*x+3] for x in ids]
                u=[b[j]-a[j] for j in range(3)];v=[c[j]-a[j] for j in range(3)]
                cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
                if math.hypot(*cross)<=1e-15:bad+=1
                else:good+=1
            counts['vertices']+=nv;counts['triangles']+=nf//3;counts['nondegenerate_triangles']+=good;counts['degenerate_triangles']+=bad
    if counts['nondegenerate_triangles']<1:raise ValueError('No nondegenerate triangle geometry')
    return counts

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('spec')
    r=sub.add_parser('worker')
    for x in ('repo','model','image','output'):r.add_argument('--'+x,required=True)
    r.add_argument('--tier',choices=TIERS,required=True);r.add_argument('--seed',type=int,required=True)
    r.add_argument('--use-case',choices=USES,required=True);r.add_argument('--accept-license',action='store_true');r.add_argument('--confirm-isolated',action='store_true')
    a=p.parse_args(argv)
    if a.command=='spec':print(json.dumps(spec(),ensure_ascii=False,indent=2));return 0
    _worker(a);return 0
if __name__=='__main__':raise SystemExit(main())
