"""XCE adapter for the pinned CharacterGen model; no upstream Web UI / Gradio launch.

Single-image workflow is an audited stage plan, not an executable: the configured
SD2.1 base is not pinned. The independent four-view route calls the real LRM and
textured OBJ exporter without loading the first diffusion stage. It assumes
trusted installed GPU dependencies plus OS-managed offline execution.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys

COMMIT = 'f329a835dbd5003060a5653eafd83d4d8868b043'
WEIGHT_REV = '5b733f0e90d9fe51a126c8462ea33d49ae3bdabe'
REPO = 'https://github.com/zjp-shadow/CharacterGen'
HF = 'https://huggingface.co/zjpshadow/CharacterGen'
STAGE3_SOURCE_SHA = '036498a2bf108aecfb1070a982f454ccf585c5217cb7f804b65eb8860047e2cf'
ARCHIVE_SHA = '25cd0321c341e22e15ec47beca07c15f0b29f270461bc1e71afaf1c0326bf2cf'
DIRECT = ('3D_Stage/configs/infer.yaml','3D_Stage/material/meta.json','3D_Stage/load/tets/256_tets.npz')
VIEWS = ('back','front','right','left')
TIERS = {'low':512,'medium':768,'high':1024,'ultra':2048}
# Only required official files, hash of file bytes (not the LFS pointer).
STAGE3 = {
 '3D_Stage/models/lrm.ckpt':(4361032966,'ec0edc6eed553910bdf8a1ceb204d8837d7b823826dca55f673c84046078094b'),
 '3D_Stage/models/base/config.json':(548,'f7ff4cfa73d2f70647dbf6950541ad25d73082d54c2e7e9bded160c7656b2a70'),
 '3D_Stage/models/base/preprocessor_config.json':(439,'d58f11ebbd7ddaca4f980aa43017309287ea845cf3a6b3366d5c9a81064bde44'),
 '3D_Stage/models/base/pytorch_model.bin':(346392713,'014965d9e330e7f4bff8ddcbee9df5e4f2ca032b2f5180942a6edb454783e75d'),
}
STAGE2 = {
 '2D_Stage/models/checkpoint/pytorch_model.bin':(3477169045,'78c23c5e22d9c288d71414ec9604430b1298e652bb596ca2ff594792c1be4286'),
 '2D_Stage/models/checkpoint/pytorch_model_1.bin':(467911,'ea2e21ccc13d9886254fa3a3f0008d1a00f07de08a7479abae4641dbb9bdebe9'),
 '2D_Stage/models/checkpoint/pytorch_model_2.bin':(3466686597,'c4778df29d33f4bf04c4ce2c3f20ed689356b97768f8de2a1abd83cc65c64fa8'),
 '2D_Stage/models/image_encoder/pytorch_model.bin':(2528481905,'3d3ec1e66737f77a4f3bc2df3c52eacefc69ce7825e2784183b1d4e9877d9193')
}
BLOCK = ('Single-image stage blocked: upstream imports a mutable remote file list, and the required '
         'stabilityai/stable-diffusion-2-1 base lacks a verified offline snapshot. Its official metadata '
         'returned HTTP 401 during audit. Do not start webui.py. Supply four local prepared views for the separate 3D-only route.')


def stage_plan():
    return {'source_commit':COMMIT,'one_image_runnable':False,
            'stage2':{'entry':'webui.Inference2D_API.inference','width':512,'height':768,
                      'stage2_order':['right','back','left','front'],'requires':['CharacterGen 2D','SD2.1','anime-seg for segmentation'],
                      'import_safe':False,'state':'blocked','reason':BLOCK},
            'stage3':{'entry':'lrm.systems.multiview_lrm.MultiviewLRM.forward -> system.exporter -> save_obj',
                      'views':list(VIEWS),'producer_indices':[1,3,0,2],'needs_four_real_views':True,
                      'tet_resolution':256,'input_size':[504,504],'texture_size_by_tier':dict(TIERS),
                      'upstream_result':'3D_Stage/outputs/@YYYYmmdd-HHMMSS/output.glb',
                      'upstream_obj':'3D_Stage/outputs/@YYYYmmdd-HHMMSS/output.obj',
                      'xce_result':'stage3/output.glb','untested':'GPU inference; no provided weights were used'}}


def spec():
    pins=[]
    for n,(size,digest) in {**STAGE3,**STAGE2}.items():
        pins.append({'path':n,'bytes':size,'sha256':digest,'url':f'{HF}/resolve/{WEIGHT_REV}/{n}',
                     'revision':WEIGHT_REV,'allow_download':n in STAGE3})
    return {'id':'charactergen','label':'CharacterGen','repo_url':REPO,'commit':COMMIT,
            'source':{'url':f'https://codeload.github.com/zjp-shadow/CharacterGen/zip/{COMMIT}','sha256':ARCHIVE_SHA,
                      'bytes':78323838,'allow_download':True,'reason':'Official commit archive, opt-in only; examples are not output assets.'},
            'license':{'source':'Apache-2.0 (project source); retain all third-party notices, no rights asserted over example subjects.',
                       'weights':'Official CharacterGen and bundled DINOv2 base cards: Apache-2.0. SD2.1 and optional segmentation have separate terms.',
                       'source_url':f'{REPO}/blob/{COMMIT}/LICENSE','weights_url':f'{HF}/blob/{WEIGHT_REV}/README.md',
                       'commercial_allowed':None,'note':'No blanket commercial clearance for complete pipeline, sample images or user likeness.'},
            'weights':pins,'weights_download_allowed':True,'weights_reason':'Only four required, exact 3D-stage files. No SD, 2D stage, training optimizer, runtime or example download here.',
            'model_files':[dict(path=n,bytes=v[0]) for n,v in STAGE3.items()],'stage3_model_files':list(STAGE3),
            'gpu':{'required':True,'backend':'NVIDIA CUDA, nvdiffrast, xFormers and Open3D','vram_gb':None,'verified':False},
            'mode':'image-to-four-views-to-3d','ready':False,'stage3_ready':True,
            'stage3_ready_scope':'Adapter implemented; GPU, suitable local Python and native dependencies, pinned files and Linux loopback-only network namespace required; inference not tested.',
            'reason':BLOCK,'outputs':['stage3/output.glb','stage3/model-00.obj'],'workflow':stage_plan(),
            'environment':'Upstream recommends Python 3.9. Install separately. No package manager or driver is launched.'}


def _local(path, kind='file'):
    p=Path(path).expanduser().absolute()
    if '..' in p.parts or any(t.is_symlink() for t in (p,*p.parents)):
        raise ValueError('Symlink/traversal not permitted: '+str(p))
    if not (p.is_file() if kind=='file' else p.is_dir()):
        raise ValueError('Expected local '+kind+': '+str(p))
    return p


def _view_paths(views):
    if type(views) is not dict or set(views)!=set(VIEWS):
        raise ValueError('Four named local PNGs required: back, front, right, left')
    result=[]
    for k in VIEWS:
        p=_local(views[k])
        if p.suffix.lower()!='.png' or not 33<=p.stat().st_size<=32*1024**2: raise ValueError('Expected bounded local PNG: '+k)
        with p.open('rb') as f:h=f.read(33)
        if h[:16]!=b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR':raise ValueError('Invalid PNG signature: '+k)
        w,y=struct.unpack('>II',h[16:24])
        if min(w,y)<16 or max(w,y)>4096 or h[24]!=8 or h[25]!=6:raise ValueError('Expected 8-bit RGBA PNG, 16..4096 px: '+k)
        result.append(p)
    if len(set(result))!=4:raise ValueError('Four different camera views required')
    return result


def stage3_command(job,views):
    """No side effects. Root stages/pins source and owns launch of the fixed offline worker."""
    repo=_local(job['repo'],'dir'); model=_local(job['model'],'dir'); output=_local(job['output'],'dir')
    python=Path(job['python']).expanduser().resolve(strict=True)
    if not python.is_file():raise ValueError('Local Python executable required')
    seed=job['seed']; tier=job['tier']
    if type(seed) is not int or not 0<=seed<=2**32-1 or tier not in TIERS:raise ValueError('Invalid seed or tier')
    if job.get('mesh'):raise ValueError('CharacterGen stage3 consumes RGBA views, not a mesh')
    if (output/'stage3').exists() or (output/'stage3').is_symlink():raise ValueError('Stage3 output already exists')
    pngs=_view_paths(views)
    return [str(python),'-I','-B',str(Path(__file__).resolve()),'stage3-worker','--repo',str(repo),'--model',str(model),
            '--output',str(output),'--seed',str(seed),'--tier',tier,'--views',*[str(p) for p in pngs]]


def command(job):
    if job.get('views'):return stage3_command(job,job['views'])
    raise ValueError(BLOCK)


def _snapshot(src,dst,expected=None):
    p=_local(src);size=p.stat().st_size
    if expected is not None and size!=expected[0]:raise ValueError('Checkpoint size differs: '+p.name)
    if expected is None and size>70*1024**2:raise ValueError('Unexpected source size')
    dst.parent.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256();count=0
    with p.open('rb') as f,dst.open('xb') as out:
        for block in iter(lambda:f.read(2**20),b''):
            count+=len(block)
            if count>size:raise ValueError('Input changed while copying')
            out.write(block);digest.update(block)
    h=digest.hexdigest()
    if count!=size or (expected is not None and h!=expected[1]):raise ValueError('Checkpoint digest differs: '+p.name)
    return size,h


def _stage_source(repo,work):
    # Runtime imports only a private, hash-verified subset, never a source repo on sys.path
    # (which might contain extra modules) or user-provided Python/checkpoint callbacks.
    source=work/'src';points=[repo/n for n in DIRECT]
    core=_local(repo/'3D_Stage/lrm','dir')
    for p in core.rglob('*'):
        if p.is_symlink():raise ValueError('Unexpected source symlink')
        if p.is_file():points.append(p)
    if len(points)!=44:raise ValueError('Unexpected LRM source file set')
    rows=[]
    for p in sorted(points):
        n=p.relative_to(repo).as_posix();size,h=_snapshot(p,source/n)
        rows.append(f'{n}\t{size}\t{h}\n')
    if hashlib.sha256(''.join(sorted(rows)).encode()).hexdigest()!=STAGE3_SOURCE_SHA:
        raise ValueError('Pinned LRM source hash differs')
    return source/'3D_Stage'


def _stage_inputs(repo,model,work):
    stage=_stage_source(repo,work)
    for n,expected in STAGE3.items():_snapshot(model/n,work/n,expected)
    return stage,work/'3D_Stage/models'


def _require_offline_os():
    import socket
    if sys.platform!='linux' or any(name!='lo' for _,name in socket.if_nameindex()):
        raise ValueError('Run the GPU runtime in a Linux network namespace with only loopback (e.g. container --network none); an environment variable is not isolation')


def _configure_offline(work):
    _require_offline_os()
    for key in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_HUB_DISABLE_TELEMETRY','WANDB_DISABLED'):
        os.environ[key]='1'
    os.environ['WANDB_MODE']='disabled';os.environ['DO_NOT_TRACK']='1'
    for key in ('HF_HOME','TORCH_HOME','XDG_CACHE_HOME','TORCH_EXTENSIONS_DIR','TRITON_CACHE_DIR','MPLCONFIGDIR','NUMBA_CACHE_DIR','CUDA_CACHE_PATH','TMPDIR'):
        d=work/key;d.mkdir();os.environ[key]=str(d)
    for key in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN','WANDB_API_KEY','RANK','LOCAL_RANK','SLURM_PROCID','OMPI_COMM_WORLD_RANK'):
        os.environ.pop(key,None)
    # Defense in depth only; native CUDA libraries also require an offline OS boundary.
    def audit(name,args):
        if name in ('socket.connect','socket.bind','socket.getaddrinfo','socket.sendto','socket.gethostbyaddr','socket.gethostbyname'):
            raise RuntimeError('Offline CharacterGen worker: network disabled')
    sys.addaudithook(audit)


def _run_stage3(a):
    output=_local(a.output,'dir');repo=_local(a.repo,'dir');model=_local(a.model,'dir')
    pngs=_view_paths(dict(zip(VIEWS,a.views)))
    stage=output/'stage3';stage.mkdir(mode=0o700,exist_ok=False);work=stage/'_private';work.mkdir(mode=0o700)
    previous=os.getcwd()
    try:
        _configure_offline(work)
        import torch
        if not torch.cuda.is_available():raise RuntimeError('NVIDIA CUDA runtime required; no CPU result fabricated')
        src,models=_stage_inputs(repo,model,work)
        os.chdir(work)
        from PIL import Image
        import numpy as np
        import cv2
        import trimesh
        sys.path.insert(0,str(src))
        from lrm.systems.multiview_lrm import MultiviewLRM
        from lrm.utils.config import load_config
        torch.manual_seed(a.seed);torch.cuda.manual_seed_all(a.seed)
        rgb=[];hashes=[]
        for p in pngs:
            with Image.open(p) as im:
                im.load()
                if im.mode!='RGBA':raise ValueError('Presegmented RGBA view required')
                al=im.getchannel('A');lo,hi=al.getextrema()
                if lo==hi:raise ValueError('Each view needs a foreground alpha mask')
                if al.getbbox() is None:raise ValueError('Empty foreground view')
                hashes.append(hashlib.sha256(im.tobytes()).hexdigest())
                # Center as in upstream. Black outside foreground matches segmentation output.
                t=max(im.size);bg=Image.new('RGB',(t,t),'black')
                bg.paste(im.convert('RGB'),((t-im.width)//2,(t-im.height)//2),al)
                rgb.append(cv2.resize(np.asarray(bg),(504,504),interpolation=cv2.INTER_LINEAR))
        if len(set(hashes))!=4:raise ValueError('Duplicate image pixels: four real camera views required')
        cfg=load_config(str(src/'configs/infer.yaml'),makedirs=False)
        cfg.system.weights=str(models/'lrm.ckpt')
        cfg.system.image_tokenizer.pretrained_model_name_or_path=str(models/'base')
        cfg.system.renderer.tet_dir=str(src/'load/tets')
        cfg.system.exporter.output_path=str(stage);cfg.system.exporter.texture_size=TIERS[a.tier]
        cameras=json.loads((src/'material/meta.json').read_text())['locations']
        with torch.inference_mode():
            system=MultiviewLRM(cfg.system).to('cuda').eval();system.set_save_dir(str(stage))
            scenes=system({'rgb_cond':torch.as_tensor(np.stack(rgb),dtype=torch.float32,device='cuda')[None]/255,
                           'c2w_cond':torch.tensor([c['transform_matrix'] for c in cameras],dtype=torch.float32,device='cuda')[None]})
            outputs=system.exporter(['00'],scenes)
            if len(outputs)!=1 or outputs[0].save_type!='obj' or outputs[0].save_name!='model-00.obj':
                raise RuntimeError('Unexpected native LRM output')
            system.save_obj('model-00.obj',**outputs[0].params)
        # Preserve source textured mesh's materials/UV. Same coordinate transformation
        # as upstream traverse; optional smoothing/back-projection and bogus alpha=100 are not applied.
        scene=trimesh.load(str(stage/'model-00.obj'),force='scene',process=False)
        if not scene.geometry or not any(getattr(g.visual,'kind',None)=='texture' and len(g.faces) for g in scene.geometry.values()):
            raise RuntimeError('No textured native LRM geometry')
        scene.apply_transform(trimesh.transformations.rotation_matrix(np.radians(90),[-1,0,0]))
        scene.apply_transform(trimesh.transformations.rotation_matrix(np.radians(180),[0,1,0]))
        data=scene.export(file_type='glb')
        if data[:4]!=b'glTF' or struct.unpack('<II',data[4:12])!=(2,len(data)):raise RuntimeError('Invalid GLB v2 envelope')
        with (stage/'output.glb').open('xb') as f:f.write(data)
        receipt={'schema':'xce.charactergen-3d-stage/1','source':COMMIT,'weights_revision':WEIGHT_REV,
                 'views_order':list(VIEWS),'input_rgba_pixel_sha256':hashes,'glb_sha256':hashlib.sha256(data).hexdigest(),
                 'seed':a.seed,'tier':a.tier,'baked_texture_size':TIERS[a.tier],'stage2_ran':False,
                 'smoothing':False,'back_projection':False,'art_approval':False}
        (stage/'receipt.json').write_text(json.dumps(receipt,sort_keys=True)+'\n',encoding='utf8')
        return 0
    finally:
        os.chdir(previous);shutil.rmtree(work)


if __name__=='__main__':
    pr=argparse.ArgumentParser(description=__doc__)
    pr.add_argument('operation',choices=['stage3-worker','plan'])
    pr.add_argument('--repo');pr.add_argument('--model');pr.add_argument('--output')
    pr.add_argument('--tier',choices=TIERS);pr.add_argument('--seed',type=int);pr.add_argument('--views',nargs=4)
    a=pr.parse_args()
    if a.operation=='plan':print(json.dumps(spec(),indent=2))
    else:
        if None in (a.repo,a.model,a.output,a.tier,a.seed,a.views) or not 0<=a.seed<=2**32-1:pr.error('A complete bounded 3D-stage job is required')
        try:sys.exit(_run_stage3(a))
        except (OSError,ImportError,ValueError,RuntimeError) as exc:pr.exit(2,f'CharacterGen 3D stage did not complete: {exc}\n')
