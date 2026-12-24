"""Isolated, real TSR inference worker. Invoked by XCE, not a downloader.

Calls the pinned upstream from_pretrained/forward/extract_mesh methods directly
instead of the upstream CLI (the latter auto-falls-back to CPU and downloads a
matting model). No weights, models or images cross the network. An explicit
local DINO config resolver and tensor-only checkpoint loading restrict upstream
model initialization to the approved files.
"""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import sys

# python -I intentionally removes the script directory; add just the shipped
# XCE adapter directory, not the user's working directory or PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from triposr import CHUNK, RESOLUTIONS, verify_entries, verify_artifacts, validate_image, validate_output, _local


def block_network():
    # Same strict kernel/interface boundary as XCE's shared runner. A disabled
    # Wi-Fi connection, HF offline env vars or untrusted requests monkeypatch
    # are not sufficient isolation.
    interfaces = Path('/sys/class/net')
    if sys.platform != 'linux' or not interfaces.is_dir() or {p.name for p in interfaces.iterdir()}-{'lo'}:
        raise RuntimeError('Blocked isolation: use a Linux loopback-only namespace/container')


def local_hf_resolver(model):
    def download(repo_id, filename, *args, **kwargs):
        if repo_id=='facebook/dino-vitb16' and filename=='config.json' and not args:
            if set(kwargs)-{'revision','local_files_only'}:
                raise RuntimeError('Unexpected TripoSR model resolver request')
            return str(model/'dino'/'config.json')
        raise RuntimeError('Unregistered download attempt blocked: local pinned files only')
    return download


def tensor_checkpoint(loader, model):
    """Return a constrained torch.load; no code-bearing pickle or unknown file."""
    def load(path, *args, **kwargs):
        if Path(path).absolute()!=model/'model.ckpt' or args:
            raise RuntimeError('Unexpected TripoSR checkpoint path/options')
        if set(kwargs)-{'map_location','weights_only'} or kwargs.get('map_location') not in (None,'cpu'):
            raise RuntimeError('Unexpected TripoSR checkpoint import options')
        kwargs.update(weights_only=True,map_location='cpu')
        return loader(path, **kwargs)
    return load


def process_image(source, destination):
    """Apply documented 0.85 foreground normalization; no rembg session."""
    from PIL import Image
    mode=validate_image(source)
    with Image.open(source) as im:
        if mode=='alpha':
            rgba=im.convert('RGBA'); fg=rgba.crop(rgba.getchannel('A').getbbox())
            # Use integer dimensions and cap at conditioning resolution to
            # avoid decoding a huge 8192px alpha mask into 512px network input.
            ratio=(512*.85)/max(fg.size)
            fg=fg.resize(tuple(max(1,round(x*ratio)) for x in fg.size),Image.Resampling.LANCZOS)
            canvas=Image.new('RGBA',(512,512),(127,127,127,255))
            canvas.alpha_composite(fg,((512-fg.width)//2,(512-fg.height)//2))
            image=canvas.convert('RGB')
        else:
            image=im.convert('RGB').resize((512,512),Image.Resampling.LANCZOS)
    with destination.open('xb') as f: image.save(f, format='PNG')
    return image


def run(args):
    block_network()
    repo=verify_entries(args.repo); model_folder=verify_artifacts(args.model)
    source=_local(args.image,'conditioning image'); out=_local(args.output,'job workspace',directory=True)
    stage=out/'_native_mesh.glb'; obj_stage=out/'_native_mesh.obj'
    for p in (stage,obj_stage,out/'mesh.glb',out/'mesh.obj',out/'input.png'):
        if p.exists() or p.is_symlink(): raise RuntimeError('TripoSR outputs must be new')
    if not 0<=args.seed<=2147483647: raise ValueError('Invalid TripoSR seed')
    # Preflight explicit selection. No silent CPU fallback if CUDA unavailable.
    import torch
    import inspect
    if tuple(int(x) for x in torch.__version__.split('+')[0].split('.')[:2]) < (2,6) or 'weights_only' not in inspect.signature(torch.load).parameters:
        raise RuntimeError('TripoSR requires PyTorch >=2.6 with tensor-only weights_only loader')
    if args.device=='cuda' and not torch.cuda.is_available():
        raise RuntimeError('Blocked hardware: requested CUDA, but selected runtime has none')
    device='cuda:'+str(torch.cuda.current_device()) if args.device=='cuda' else 'cpu'
    import torchmcubes
    if not hasattr(torchmcubes,'HAS_CUDA'):
        raise RuntimeError('Use the registered torchmcubes source/runtime; missing backend capability flag')
    if args.device=='cuda' and not torchmcubes.HAS_CUDA:
        raise RuntimeError('Blocked hardware: CUDA route needs CUDA-built torchmcubes, or choose CPU explicitly')
    import huggingface_hub
    import numpy as np
    import random
    # Upstream import graph includes rembg; no call to rembg/session/download.
    # DINO's ViTModel allocates architecture from config; the full TSR checkpoint
    # already includes image encoder state. The only permitted HF lookup returns
    # the hash-verified local JSON, never pretrained DINO files.
    os.environ['TORCH_FORCE_WEIGHTS_ONLY_LOAD']='1'
    huggingface_hub.hf_hub_download=local_hf_resolver(model_folder)
    torch.load=tensor_checkpoint(torch.load,model_folder)
    sys.path.insert(0,str(repo))
    from tsr.system import TSR
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    if args.device=='cuda': torch.cuda.manual_seed_all(args.seed)
    image=process_image(source,out/'input.png')
    with torch.inference_mode():
        model=TSR.from_pretrained(str(model_folder),config_name='config.yaml',weight_name='model.ckpt')
        model.renderer.set_chunk_size(CHUNK)
        model.to(device); model.eval()
        scene_codes=model([image],device=device)
        meshes=model.extract_mesh(scene_codes,has_vertex_color=True,resolution=RESOLUTIONS[args.tier])
    if len(meshes)!=1: raise RuntimeError('Expected one actual TripoSR mesh')
    mesh=meshes[0]
    if len(mesh.vertices)<3 or len(mesh.faces)<1:
        raise RuntimeError('TripoSR returned no geometric faces')
    # Both formats are exported from the exact same inferred triangle mesh.
    # GLB preserves vertex colors. OBJ colour extension is reader-dependent.
    glb=mesh.export(file_type='glb'); obj=mesh.export(file_type='obj')
    with stage.open('xb') as f: f.write(glb)
    with obj_stage.open('xb') as f: f.write(obj.encode('utf-8') if isinstance(obj,str) else obj)
    stats=validate_output(stage)
    if stats['triangles']!=len(mesh.faces): raise RuntimeError('TripoSR export changed triangle count')
    # os.link does not overwrite even if a file appeared after validation.
    os.link(stage,out/'mesh.glb'); os.link(obj_stage,out/'mesh.obj'); stage.unlink(); obj_stage.unlink()
    print('TripoSR native inference complete:',stats, 'device',device,'grid',RESOLUTIONS[args.tier],flush=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('repo','model','image','output'): parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--tier',required=True,choices=tuple(RESOLUTIONS));parser.add_argument('--seed',required=True,type=int)
    parser.add_argument('--device',required=True,choices=('cpu','cuda'))
    run(parser.parse_args(argv))

if __name__=='__main__': main()
