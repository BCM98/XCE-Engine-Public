"""XCE adapter for Hi3D v1.0 geometry *refinement*, not image-only generation.

The coordinator acquires an approved source archive, prepares the explicitly
chosen environment, and invokes command(job) with shell=False in job['repo'].
This module does not download anything, import torch or run external code.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct

ID = 'hi3d'
REPO = 'hi3d-official/Hi3Dv1.0'
COMMIT = '13657ad09afaa92e350b461a1cd66399e44a59c4'
MODEL_REV = '23d1bace196f618265b4b0b9c90d95fa9a9b1df5'
SRC_SHA = 'a6e0116a645cfc5ae75b460fb7fd2b5de6a390bcf3b29a1f61b2693b29347e21'
ENTRY_SHA = '1224f34fb11809992b221954084c44ae5834cf71f79d5ceff4cc9da1eee5263e'
LICENSE_SHA = 'e7914ddbb068110d9f9e1e1283dd4bc23ec2a5223909b7fd2a2ca9a152d853fe'
# The upstream has only three inference resolutions. Do not fabricate a fourth.
RESOLUTIONS = {'low':512,'medium':1024,'high':1024,'ultra':1536}
ARTIFACTS = [{'path': 'model_index.json',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/model_index.json',
  'bytes': 224,
  'sha256': 'e24988612733dad44b7354fbfa0b2ef50073ba6ef8d7a677e41023dc2d651386'},
 {'path': 'scheduler/scheduler_config.json',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/scheduler/scheduler_config.json',
  'bytes': 127,
  'sha256': '40cdcdaaa6149dea32b86a5ff730e581b069ae619d7f580444ef503737fb0bf3'},
 {'path': 'transformer_1024/config.json',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/transformer_1024/config.json',
  'bytes': 1337,
  'sha256': '2f96d851844e159523cb6cf5e5b29ddbc1354e222a333232612c19e1eaf278c2'},
 {'path': 'transformer_1024/model.safetensors',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/transformer_1024/model.safetensors',
  'bytes': 3675679280,
  'sha256': 'a2ca5e44dde51cacecd59b42fceeb5f14e75d55e6dd047337752c4e6f281008c'},
 {'path': 'transformer_512/config.json',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/transformer_512/config.json',
  'bytes': 1336,
  'sha256': '809189b8183c3f44118751322f2cb6fe6fa4ca1922ea16c88cd032970d4bc937'},
 {'path': 'transformer_512/model.safetensors',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/transformer_512/model.safetensors',
  'bytes': 3675679280,
  'sha256': '8ba88311dccf23463c6e10dd0d3bd5e0c5c35d1608c6f466413b6428b5ad8e56'},
 {'path': 'vae/config.json',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/vae/config.json',
  'bytes': 131,
  'sha256': '71c629eb188485786227277c7bb5b0fa0a1bfcf07a3d21316174da6b4d04f92f'},
 {'path': 'vae/model.safetensors',
  'url': 'https://huggingface.co/hi3d-official/Hi3Dv1.0/resolve/23d1bace196f618265b4b0b9c90d95fa9a9b1df5/vae/model.safetensors',
  'bytes': 376629712,
  'sha256': '605d207c77f8db0b33c567a5861252f0090cf3c3604dfda1cfee09e8f0b53f3e'}]
ENCODERS = {'dino': [{'path': 'config.json',
           'bytes': 549,
           'sha256': '12df51c069a2dc1305e34ba71ef58bc2407ea553b75f4722a1715c1bce3bbed0',
           'url': 'https://huggingface.co/facebook/dinov2-large/resolve/47b73eefe95e8d44ec3623f8890bd894b6ea2d6c/config.json'},
          {'path': 'model.safetensors',
           'bytes': 1217522888,
           'sha256': '399fba97a95f22c36834418bc69373364a99af3a1153da1c0fb31db567c92e23',
           'url': 'https://huggingface.co/facebook/dinov2-large/resolve/47b73eefe95e8d44ec3623f8890bd894b6ea2d6c/model.safetensors'}],
 'clip': [{'path': 'config.json',
           'bytes': 4519,
           'sha256': '8a09b467700c58138c29d53c605b34ebc69beaadd13274a8a2af8ad2c2f4032a',
           'url': 'https://huggingface.co/openai/clip-vit-large-patch14/resolve/32bd64288804d66eefd0ccbe215aa642df71cc41/config.json'},
          {'path': 'model.safetensors',
           'bytes': 1710540580,
           'sha256': 'a2bf730a0c7debf160f7a6b50b3aaf3703e7e88ac73de7a314903141db026dcb',
           'url': 'https://huggingface.co/openai/clip-vit-large-patch14/resolve/32bd64288804d66eefd0ccbe215aa642df71cc41/model.safetensors'}]}
AUX_REVISIONS = {'dino':'47b73eefe95e8d44ec3623f8890bd894b6ea2d6c','clip':'32bd64288804d66eefd0ccbe215aa642df71cc41'}
def spec():
    repo='https://github.com/'+REPO;blob=f'{repo}/blob/{COMMIT}/'
    return {
        'id':ID,'label':'Hi3D v1.0 · refine a coarse mesh','repo_url':repo,'commit':COMMIT,
        'source':{'url':f'https://codeload.github.com/{REPO}/zip/{COMMIT}',
                  'bytes':13722906,'sha256':SRC_SHA,'allow_download':True,
                  'reason':'Pinned official source archive; explicit user approval required. Keep upstream notices; sample media are not a grant to redistribute.'},
        'license':{'name':'Hi3D Open License Agreement Version 1.0; separate retained third-party terms',
                   'code':'Hi3D Open License Agreement Version 1.0 for covered Hi3D portions; original Apache-2.0/MIT and other listed third-party notices remain applicable.',
                   'model':'Hi3D Open License Agreement Version 1.0 for the 8 listed inference files; not Apache/MIT for all weights.',
                   'url':blob+'LICENSE','model_license_url':f'https://huggingface.co/{REPO}/blob/{MODEL_REV}/LICENSE',
                   'third_party_url':blob+'THIRD_PARTY_LICENSES.md','notice_url':blob+'NOTICE','license_sha256':LICENSE_SHA,
                   'commercial_allowed':True,'commercial_conditions':'Subject to license and AUP, required branding and notices; section 5 requires timely application for a separate license when its user or revenue threshold is triggered.',
                   'attribution':'Powered by Hi3D 1.0','attribution_url':'http://hi3d.ai/',
                   'encoders':{'dino':'Apache-2.0 (DINOv2)','clip':'MIT (OpenAI CLIP)'}},
        'weights':deepcopy(ARTIFACTS),'model_files':[r['path']for r in ARTIFACTS],
        'weights_download_allowed':True,'model_revision':MODEL_REV,
        'weights_reason':'Eight pinned Hi3D refinement files only. DINOv2-large and CLIP ViT-L/14 must be provided as separately licensed, local safetensors directories.',
        'allowed_uses':['personal','noncommercial-research','commercial'],
        'aux_required':['dino','clip'],'aux_models':{
            k:{'repository':('facebook/dinov2-large' if k=='dino' else 'openai/clip-vit-large-patch14'),
               'revision':AUX_REVISIONS[k],'files':deepcopy(ENCODERS[k])}for k in ENCODERS},
        'mode':'refine','ready':True,'reason':'Fixed local refinement CLI is integrated; inference on real GPU/weights has not been reproduced by XCE.',
        'gpu':{'required':True,'cpu_supported':False,'os':'Linux','vendor':'NVIDIA',
               'minimum_compute_capability':'8.0','minimum_vram_gib':None,'measured_card':'NVIDIA H20 96 GB (sm_90)',
               'measured_vram_gb':96,'ultra_policy_vram_gb':96,
               'note':'1536 only validated upstream on 96 GB H20. Actual peak/minimum is not established. Offload is not CPU inference.'},
        'runtime':{'python':'3.10','measured_python':'3.10.12','measured_pytorch':'2.5.0+cu124','cuda_toolkit':'12.0–12.5 (upstream measured 12.4.131)',
                   'flash_attn':'2.7.4.post1','spconv_cu120':'2.3.6','install_on_behalf_of_user':False},
        'inputs':['same-object conditioning image','coarse triangle mesh (single embedded GLB)','local model','local dino and clip encoders'],
        'outputs':['refined.glb'],'tiers':dict(RESOLUTIONS),'inference_steps':25,
        'references':[blob+'demo/refine_mesh.py',blob+'docs/installation.md',blob+'docs/reproduction.md',
                      f'https://huggingface.co/{REPO}/tree/{MODEL_REV}'],
        'limits':['Geometry only: no textures, materials, vertex colours, rigging or 3D identity guarantee.',
                  'Upstream recenters and normalizes to unit maximum radius. Input world transform/scale is not preserved.',
                  'No Hunyuan coarse generator, background removal, service upload, automatic fallback or silently reduced grid.',
                  'Medium/High both request the same native 1024 grid. Low/Medium/High do not imply consumer GPU support.']}

def _path(value,what,*,directory=False,executable=False):
    if value is None or not str(value) or '://'in str(value):raise ValueError('Expected local '+what)
    p=Path(value).expanduser().absolute()
    if executable:
        # A venv's python may be a symlink. The coordinator selects this explicit
        # executable; preserve its venv path when starting the child process.
        if '..'in p.parts or not p.is_file():raise ValueError('Invalid local Python executable')
    else:
        if '..'in p.parts or any(x.is_symlink() for x in (p,*p.parents)):raise ValueError('Unsafe local '+what)
        if not(p.is_dir() if directory else p.is_file()):raise ValueError('Missing local '+what+': '+str(p))
    return p
def verify_files(root,rows,*,full_hash=True):
    """Validate the explicitly provisioned model. No implicit HTTP/model loader."""
    for row in rows:
        f=_path(root/row['path'],'model artifact')
        if f.stat().st_size!=row['bytes']:raise ValueError('Model file size mismatch: '+row['path'])
        if full_hash:
            digest=hashlib.sha256()
            with f.open('rb') as fd:
                for chunk in iter(lambda:fd.read(1024*1024),b''):
                    digest.update(chunk)
            if digest.hexdigest()!=row['sha256']:raise ValueError('Model file SHA-256 mismatch: '+row['path'])

def _embedded_coarse(p):
    # Restrict to the XCE geometry handoff. Do not let an OBJ material library or
    # external glTF URI trigger loading additional files during trimesh import.
    if p.suffix.lower()!='.glb' or p.stat().st_size<32:raise ValueError('Expected single embedded coarse GLB')
    with p.open('rb') as f:
        hdr=f.read(20)
        magic,version,n,jslen,tag=struct.unpack('<4s4I',hdr)
        if (magic,version,tag)!=(b'glTF',2,0x4e4f534a) or n!=p.stat().st_size or not 0<jslen<=32*1024*1024 or jslen%4:raise ValueError('Invalid coarse GLB')
        d=json.loads(f.read(jslen));bh=f.read(8)
        if len(bh)!=8:raise ValueError('Missing coarse GLB BIN')
        size,kind=struct.unpack('<II',bh)
        if kind!=0x004e4942 or size%4 or 28+jslen+size!=n:raise ValueError('Invalid coarse GLB BIN')
    if d.get('asset',{}).get('version')!='2.0' or len(d.get('buffers',[]))!=1 or not 0<=size-d['buffers'][0].get('byteLength',-10)<=3:raise ValueError('Invalid coarse mesh buffer')
    def links(x):
        if isinstance(x,dict):
            if 'uri' in x:return True
            return any(links(v) for k,v in x.items() if k!='extras')
        return isinstance(x,list) and any(links(v) for v in x)
    if links(d):raise ValueError('Coarse GLB must not have external resources')
    if not any(pr.get('mode',4)==4 and 'POSITION'in pr.get('attributes',{}) for m in d.get('meshes',[]) for pr in m.get('primitives',[])):
        raise ValueError('Coarse GLB must contain triangle geometry')
def command(job):
    """Build argv only. Host must execute in verified repo/env and block network.

    Always explicitly use same-object image + user-supplied coarse GLB; do not
    auto-generate a coarse/stage-1 mesh, install CUDA or invent a CPU path.
    """
    if not isinstance(job,dict):raise ValueError('Expected local Hi3D job')
    tier=job.get('tier')
    seed=job.get('seed')
    if tier not in RESOLUTIONS or type(seed)is not int or not 0<=seed<=2**31-1:raise ValueError('Invalid tier or seed')
    repo=_path(job.get('repo'),'source directory',directory=True)
    python=_path(job.get('python'),'Python executable',executable=True);model=_path(job.get('model'),'model',directory=True)
    output=_path(job.get('output'),'output directory',directory=True);image=_path(job.get('image'),'conditioning image')
    mesh=_path(job.get('mesh'),'coarse mesh')
    if image.suffix.lower() not in ('.png','.jpg','.jpeg'):raise ValueError('Local PNG/JPEG conditioning image required')
    _embedded_coarse(mesh)
    dest=output/'refined.glb'
    if dest.exists()or dest.is_symlink():raise ValueError('Refined output must not already exist')
    aux=job.get('aux')
    if not isinstance(aux,dict) or set(aux)!={'dino','clip'}:raise ValueError('Provide local --aux dino=... and --aux clip=...')
    enc={k:_path(aux[k],k+' encoder directory',directory=True) for k in ('dino','clip')}
    if len({model,*enc.values()})!=3:raise ValueError('Provide distinct registered model, dino and clip directories')
    entry=_path(repo/'demo'/'refine_mesh.py','registered upstream entry point')
    if hashlib.sha256(entry.read_bytes()).hexdigest()!=ENTRY_SHA:raise ValueError('Pinned Hi3D entry point mismatch')
    verify_files(model,ARTIFACTS)
    for k,path in enc.items():verify_files(path,ENCODERS[k])
    return [str(python),str(entry),'--model',str(model),'--image',str(image),'--coarse-mesh',str(mesh),'--output',str(dest),
            '--resolution',str(RESOLUTIONS[tier]),'--num-inference-steps','25','--seed',str(seed),'--device','cuda',
            '--local-files-only','--dino-model',str(enc['dino']),'--clip-model',str(enc['clip'])]
