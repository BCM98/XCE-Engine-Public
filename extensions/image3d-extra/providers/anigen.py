"""Pinned, local-only image -> articulated GLB via AniGen's real example.py.

Code/parameters are not bundled. This adapter is RESEARCH ONLY due to the
mandatory DSINE dependency, despite MIT labels on the main code/model card.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
COMMIT = 'c49db3d6b466537a02ccf2286688903d77af7e4f'
DSINE = 'a6b7d253d515f57404002da58f0c61e90d0387a3'
MODEL = '53af954e283b42fcd8d3739a43514196f8093d10'
URL = 'https://github.com/VAST-AI-Research/AniGen'
HF = 'https://huggingface.co/VAST-AI/AniGen'
DS = 'https://github.com/hugoycj/DSINE-hub'
LOCK_SHA = '2558bb4ab9f6959f0823482839aa7b8f7cfe951ec6c8d873f903ad9aa3658d30'
TIERS = ('low','medium','high','ultra')

def _lock():
    raw = (HERE/'anigen-model-lock.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=LOCK_SHA:
        raise ValueError('AniGen inference manifest changed')
    return json.loads(raw)

def spec():
    files=_lock()['model']
    return {
        'id':'anigen','label':'AniGen · rigged mesh (research only)','repo_url':URL,'commit':COMMIT,
        'source':{'url':'https://codeload.github.com/VAST-AI-Research/AniGen/zip/'+COMMIT,
                  'sha256':'66758be4b6b963ea713323f4a3196478d7320bfaeb2c848729459227a8f80e11',
                  'bytes':82845031,'allow_download':False,
                  'reason':'Supply the pinned source yourself. Upstream ZIP includes training-only CUBVH and demo assets; XCE does not redistribute them.'},
        'license':{'commercial_allowed':False,'code':'MIT for original AniGen source only','code_url':URL+'/blob/'+COMMIT+'/LICENSE',
                   'weights':'AniGen card: MIT; dependencies are separately licensed','weights_url':HF+'/tree/'+MODEL,
                   'required_inference_dependency':'Imperial DSINE research-only, not for development of products for sale/licensing',
                   'dependency_terms':DS+'/blob/'+DSINE+'/LICENSE','third_party':URL+'/blob/'+COMMIT+'/THIRD_PARTY_LICENSES.md'},
        'weights':[{'repo':HF,'revision':MODEL,'model_card':HF,'allow_download':False,'pinned_inference_manifest':'anigen-model-lock.json',
                    'required_local_files':len(files),'required_local_bytes':sum(x[0] for x in files.values())}],
        'weights_download_allowed':False,'weights_reason':'Prepare pinned local models and DSINE separately under their terms.',
        'requires_noncommercial_research':True,'allowed_uses':['noncommercial-research'],'requires_local_model_trust':True,
        'model_files':[p for p in files if p.endswith(('.pt','.pth','config.json','hubconf.py'))],
        'auxiliary':{'dsine_repo':{'url':DS,'commit':DSINE,'required':True,'allow_download':False}},
        'gpu':{'min_vram_gb':18,'platform':'linux','device':'NVIDIA CUDA','reported_tested':['A800','RTX 3090']},
        'mode':'image-to-rigged-glb','ready':True,'reason':'Adapter implemented, conditional on qualified local research installation. No XCE GPU inference verified here.',
        'outputs':['anigen-result/mesh.glb'],'input':'One cropped PNG RGBA with actual transparency; not a full design sheet or a prior GLB.',
        'quality_note':'No upstream four-tier image/mesh preset; all XCE tiers use identical upstream SS-solo and SLAT-auto defaults. No automatic face likeness, morphs or game-ready topology guarantee.',
        'preparation_note':'Model is root containing ckpts/; aux dsine_repo is separate pinned checkout. Isolated local runtime, disk for 9.5 GB private staging, Linux libseccomp. No setup/train/rembg downloads.'
    }

def _guard(job):
    if job.get('use_case')!='noncommercial-research' or job.get('accept_license') is not True:
        raise ValueError('AniGen requires explicit agreement to all terms for noncommercial research only (DSINE)')
    if not (job.get('local_model_trust') is True or job.get('trust_local_models') is True):
        raise ValueError('Local verified checkpoint trust acknowledgement required')
    if job.get('mesh') or job.get('views'):
        raise ValueError('AniGen accepts one isolated image; it does not add a rig to a supplied mesh')
    if job.get('tier') not in TIERS or type(job.get('seed')) is not int or not 0<=job['seed']<=2147483647:
        raise ValueError('Invalid AniGen tier or seed')
    if not (job.get('aux') or {}).get('dsine_repo'):
        raise ValueError('Provide the separately licensed, pinned DSINE-hub checkout (aux dsine_repo)')

def command(job):
    _guard(job)
    repo=Path(job['repo']);out=Path(job['output']);image=Path(job['image'])
    return [str(job['python']),'-I','-B',str(HERE/'anigen_offline.py'),str(repo/'example.py'),
            '--image_path',str(image),'--ss_flow_path','ckpts/anigen/ss_flow_solo','--slat_flow_path','ckpts/anigen/slat_flow_auto',
            '--output_dir',str(out),'--output_name','anigen-result','--seed',str(job['seed']),'--device','cuda','--deterministic']

def _file(p):
    if not p.is_absolute() or '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)) or not p.is_file():
        raise ValueError('Expected a local regular file without symlinks: '+p.name)
    return p

def _stage(src,dst,pin):
    """Exact HF LFS SHA-256 or official Git blob ID for small, non-LFS files."""
    src=_file(src);size,h=pin
    if src.stat().st_size!=size:raise ValueError('Wrong size: '+src.name)
    dst.parent.mkdir(parents=True,exist_ok=True)
    dig=hashlib.sha256() if len(h)==64 else hashlib.sha1(b'blob '+str(size).encode()+b'\0')
    n=0
    with src.open('rb') as i,dst.open('xb') as o:
        while block:=i.read(4*1024*1024):
            n+=len(block)
            if n>size:raise ValueError('Model file changed: '+src.name)
            o.write(block);dig.update(block)
    if n!=size or dig.hexdigest()!=h:
        dst.unlink()
        raise ValueError('AniGen or DSINE data does not match pinned snapshot: '+src.name)

def prepare(job):
    _guard(job)
    from PIL import Image
    image=_file(Path(job['image']))
    with Image.open(image) as im:
        if im.format!='PNG' or im.mode!='RGBA' or not (16<=min(im.size)<=max(im.size)<=8192):raise ValueError('AniGen offline requires RGBA PNG')
        lo,hi=im.getchannel('A').getextrema()
        if lo>=255 or hi<=204:raise ValueError('Foreground alpha must include transparent background and visible opaque subject')
    repo=Path(job['repo'])
    if not (repo/'example.py').is_file() or (repo/'ckpts').exists() or (repo/'extensions'/'DSINE-hub').exists():
        raise ValueError('Expected a fresh, verified AniGen staging directory')
    model=Path(job['model']);dsine=Path(job['aux']['dsine_repo'])
    lock=_lock(); pairs=[]
    for name,(size,h) in lock['model'].items():pairs.append((model/name,repo/name,[size,h]))
    for name,(size,h) in lock['dsine'].items():pairs.append((dsine/name,repo/'extensions'/'DSINE-hub'/name,[size,h]))
    for src,_,(size,_) in pairs:
        if _file(src).stat().st_size!=size:raise ValueError('Local model or DSINE source incomplete: '+src.name)
    if shutil.disk_usage(repo).free<sum(row[2][0] for row in pairs)+512*1024**2:
        raise ValueError('Insufficient disk for independent verified AniGen snapshot and result')
    for src,dst,pin in pairs:_stage(src,dst,pin)
    # geffnet's default cached torch checkpoint; no request or remote callback.
    aux_cache=repo/'.xce-torch'/'hub'/'checkpoints';aux_cache.mkdir(parents=True)
    name='tf_efficientnet_b5_ap-9e82fae8.pth'
    os.link(repo/'ckpts'/'dsine'/name,aux_cache/name)
    return dict(job, anigen_staged_model_files=len(lock['model']), anigen_staged_aux_files=len(lock['dsine']))

def validate_output(path):
    from providers.anigen_rig import validate_rig
    return validate_rig(path)
