"""Opt-in, pinned TripoSR image -> vertex-coloured mesh via real upstream TSR.

No bundled checkpoint, no cloud service and no automatic dependency installation.
The shared XCE runner verifies/extracts the full upstream archive, enforces the
user's license/download consent and runs in a loopback-only Linux namespace.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
REPO = 'VAST-AI-Research/TripoSR'
COMMIT = '107cefdc244c39106fa830359024f6a2f1c78871'
MODEL = '5b521936b01fbe1890f6f9baed0254ab6351c04a'
DINO = 'f205d5d8e640a89a2b8ef0369670dfc37cc07fc2'
MCUBES = 'a9ac95aa329957ba646e7bb057f825f5dfa77f38'
URL = 'https://github.com/' + REPO
HF = 'https://huggingface.co/stabilityai/TripoSR'
DINO_URL = 'https://huggingface.co/facebook/dino-vitb16'
MCUBES_URL = 'https://github.com/tatsy/torchmcubes'
# These are actual marching-cubes grid dimensions, not claimed art quality or
# promised polygon counts. 256 is upstream's default. Smaller grids reduce cost.
RESOLUTIONS = {'low': 96, 'medium': 128, 'high': 192, 'ultra': 256}
CHUNK = 8192
SOURCE = {'url': 'https://codeload.github.com/'+REPO+'/zip/'+COMMIT,
          'bytes': 31282920, 'sha256': 'a7b3871a1b4377bef96cbfb99bdc952bdd4f5df9f65fea4208d978a343fd1162',
          'allow_download': True, 'reason': 'Pinned official source ZIP; download only after consent. Example media not redistributed by XCE.'}
FILES = [
    {'path': 'config.yaml', 'bytes': 987,
     'sha256': '74ca708ce086bf68e97709ea6b3d91f14717921c04691e84043f0eb8fcc68e62',
     'url': HF+'/resolve/'+MODEL+'/config.yaml'},
    {'path': 'model.ckpt', 'bytes': 1677246742,
     'sha256': '429e2c6b22a0923967459de24d67f05962b235f79cde6b032aa7ed2ffcd970ee',
     'url': HF+'/resolve/'+MODEL+'/model.ckpt'},
    {'path': 'dino/config.json', 'bytes': 454,
     'sha256': 'b87c0270b97db085fd82cf114a761fd0f62ae7914fbd407c752a2260646b689c',
     'url': DINO_URL+'/resolve/'+DINO+'/config.json'},
]
# torchmcubes is a separately licensed build dependency. XCE may download its
# reviewed source alongside the model but never executes an installer implicitly.
RUNTIME_SOURCE = {'path': 'runtime/torchmcubes-source.zip', 'bytes': 386346,
                  'sha256': '86626693d9d4bc07f5bb4a252b52767136c572ed139240d7e57a6f3c4af9b806',
                  'url': 'https://codeload.github.com/tatsy/torchmcubes/zip/'+MCUBES}
ENTRY_PINS = {
    'LICENSE': 'ade0a66629bdd7e01e46b3296b3851cff0fd27989bca53da470ad6e96ed620fb',
    'run.py': 'bc1c124b3439f8ceb00ebd441848487ae7650af71053a80b266ae5db15784282',
    'tsr/system.py': '7aec93e421394ad7c746b6d63a0189532b57b26af9a199fc75ac3bb7c993c94f',
    'tsr/utils.py': 'd9d1a645fef7ea489615bff3471fd01a4941a2c0e138c5dff5daae619563279b',
    'tsr/models/isosurface.py': '94c9a2ec27f8fe3c2fb57558ef28be253eb77074d2c171d49a41cf73d95d6f5e',
    'tsr/models/tokenizers/image.py': 'f6da23124dfabe6a1f8d0d27693d0cece6574de68be15487a77781b6a9d73195',
}


def spec():
    return {'id': 'triposr', 'label': 'TripoSR · local single-image mesh', 'repo_url': URL, 'commit': COMMIT,
            'source': deepcopy(SOURCE),
            'license': {'name': 'MIT (TripoSR code and released model); separate dependency licenses',
                        'code': 'MIT', 'model': 'MIT', 'commercial_allowed': True,
                        'url': URL+'/blob/'+COMMIT+'/LICENSE', 'license_sha256': ENTRY_PINS['LICENSE'],
                        'model_license_url': HF+'/blob/'+MODEL+'/README.md',
                        'dino': 'Apache-2.0; config JSON only, no separate DINO model weights',
                        'dino_license_url': DINO_URL+'/blob/'+DINO+'/README.md',
                        'torchmcubes': 'MPL-2.0', 'torchmcubes_license_url': MCUBES_URL+'/blob/'+MCUBES+'/LICENSE',
                        'commercial_conditions': 'Retain MIT notices and comply with the separately licensed runtime; user must have rights to input image. No proprietary Tripo API is used.'},
            'weights': deepcopy([*FILES, RUNTIME_SOURCE]), 'weights_download_allowed': True,
            'weights_reason': 'Three pinned inference files plus separately identified torchmcubes runtime source archive. Verify all downloads by SHA-256; do not execute them automatically.',
            'model_revision': MODEL, 'dino_revision': DINO, 'torchmcubes_revision': MCUBES,
            'model_files': [{'path': f['path'], 'bytes': f['bytes'], 'sha256': f['sha256']} for f in FILES],
            'requires_local_model_trust': True, 'allowed_uses': ['personal', 'noncommercial-research', 'commercial'],
            'mode': 'image-to-mesh', 'ready': True,
            'reason': 'Real offline TSR API adapter; hardware, runtime and pinned model required. XCE has not reproduced real inference here.',
            'gpu': {'required': False, 'cpu_supported': True, 'min_vram_gb': 6,
                    'platform': 'linux', 'vendor': 'NVIDIA for CUDA route',
                    'note': 'Upstream reports about 6 GB VRAM for one image with defaults. CPU is supported by upstream but slow; actual XCE minimum/throughput are unverified.'},
            'runtime': {'python': 'isolated 3.10/3.11 recommended', 'pytorch': '2.6 or newer (weights_only required)',
                        'dependencies': ['omegaconf==2.3.0', 'Pillow==10.1.0', 'einops==0.7.0',
                                         'transformers==4.35.0', 'trimesh==4.0.5', 'numpy<2', 'huggingface-hub',
                                         'imageio', 'rembg (library import only, no model/session/download)',
                                         'torchmcubes@'+MCUBES],
                        'torchmcubes_source': deepcopy(RUNTIME_SOURCE), 'install_on_behalf_of_user': False,
                        'note': 'Install a trusted compatible CPU/CUDA PyTorch and these dependencies in a dedicated venv before disconnecting network; torchmcubes builds a native extension; XCE does not install CUDA, drivers, pip packages or run setup automatically. Runtime combination not certified on this machine.'},
            'inputs': ['one transparent PNG (foreground alpha) or a square RGB PNG/JPEG already composited on neutral gray with 85% foreground coverage'],
            'outputs': ['mesh.glb', 'mesh.obj'], 'tiers': dict(RESOLUTIONS), 'chunk_size': CHUNK,
            'limits': ['Vertex colours, not UV texture atlas or rig. OBJ has no guaranteed portable colour support; GLB is primary.',
                       'One input object image; generated back/hidden surfaces are predictions, not measured geometry.',
                       'No automatic matting model, hidden DINO download, cloud upload, camera/real-world scale, exact likeness, anatomy or game-ready topology promise.',
                       'Grid settings do not imply four validated art levels or measured polygon counts. No silent CPU fallback from requested CUDA.'],
            'references': [URL+'/blob/'+COMMIT+'/README.md', URL+'/blob/'+COMMIT+'/run.py',
                           URL+'/blob/'+COMMIT+'/tsr/system.py', HF+'/tree/'+MODEL, DINO_URL+'/tree/'+DINO]}


def _local(value, label, directory=False, executable=False):
    if not value or '://' in str(value):
        raise ValueError('Local '+label+' required')
    p = Path(value).expanduser().absolute()
    if '..' in p.parts or (not executable and any(x.is_symlink() for x in (p,*p.parents))):
        raise ValueError('Unsafe local '+label)
    if not (p.is_dir() if directory else p.is_file()):
        raise ValueError('Missing local '+label+': '+str(p))
    return p


def _digest(stream):
    d=hashlib.sha256()
    for block in iter(lambda: stream.read(1024*1024), b''):
        d.update(block)
    return d.hexdigest()


def verify_artifacts(model):
    model = _local(model, 'TripoSR model folder', directory=True)
    for row in FILES:
        p = _local(model/row['path'], 'pinned model artifact')
        if p.stat().st_size != row['bytes']:
            raise ValueError('TripoSR model size mismatch: '+row['path'])
        with p.open('rb') as f:
            if _digest(f) != row['sha256']:
                raise ValueError('TripoSR model SHA-256 mismatch: '+row['path'])
    return model


def verify_entries(repo):
    repo = _local(repo, 'staged TripoSR source', directory=True)
    for name, digest in ENTRY_PINS.items():
        with _local(repo/name, 'pinned source file').open('rb') as f:
            if _digest(f) != digest:
                raise ValueError('TripoSR source entry hash mismatch: '+name)
    return repo


def _guard(job):
    if job.get('accept_license') is not True or job.get('use_case') not in ('personal','noncommercial-research','commercial'):
        raise ValueError('TripoSR requires provider/dependency terms consent')
    if job.get('local_model_trust') is not True and job.get('trust_local_models') is not True:
        raise ValueError('Explicit trusted pinned local model acknowledgement required')
    if job.get('tier') not in RESOLUTIONS or type(job.get('seed')) is not int or not 0<=job['seed']<=2147483647:
        raise ValueError('Invalid TripoSR seed or tier')
    if job.get('device','cuda') not in ('cpu','cuda'):
        raise ValueError('Choose explicit cpu or cuda')
    if job.get('mesh') or job.get('views') or job.get('aux'):
        raise ValueError('TripoSR accepts one local image only; no mesh, multiview or external encoder')


def _future_dir(value, label):
    if not value or '://' in str(value): raise ValueError('Local '+label+' required')
    p=Path(value).expanduser().absolute()
    if '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)) or (p.exists() and not p.is_dir()):
        raise ValueError('Unsafe local '+label)
    return p


def command(job):
    _guard(job)
    return [str(_local(job['python'],'Python executable',executable=True)), '-I', '-B', str(HERE/'triposr_infer.py'),
            '--repo', str(_future_dir(job['repo'],'staged source')), '--model', str(_local(job['model'],'model',directory=True)),
            '--image', str(_local(job['image'],'input image')), '--output', str(_future_dir(job['output'],'job workspace')),
            '--seed', str(job['seed']), '--tier', job['tier'], '--device', job.get('device','cuda')]


def validate_image(path):
    from PIL import Image
    path = _local(path,'input image')
    if path.suffix.lower() not in ('.png','.jpg','.jpeg') or path.stat().st_size > 32*1024**2:
        raise ValueError('Choose local PNG/JPEG <=32 MiB')
    with Image.open(path) as im:
        if im.format not in ('PNG','JPEG') or not 16<=min(im.size)<=max(im.size)<=8192:
            raise ValueError('Invalid local PNG/JPEG')
        if ('A' in im.getbands() or 'transparency' in im.info) and im.format == 'PNG':
            rgba = im.convert('RGBA'); a = rgba.getchannel('A'); lo,hi = a.getextrema(); box = a.getbbox()
            if lo < 255 and hi >= 200 and box and min(box[2]-box[0],box[3]-box[1]) >= 4:
                return 'alpha'
            raise ValueError('PNG needs visible foreground and nonempty transparency; do not supply an empty mask')
        if im.width != im.height:
            raise ValueError('Opaque image must be square, neutral-gray matted; alternatively use PNG with real alpha')
        # Require clear gray matte at the corners; this avoids silent rembg/model
        # acquisition and does not pretend to establish segmentation quality.
        rgb = im.convert('RGB')
        if max(hi-lo for lo,hi in rgb.getextrema()) < 20:
            raise ValueError('Opaque image needs a visible foreground subject')
        edge = max(1,min(im.size)//32)
        for box in [(0,0,edge,edge),(0,im.height-edge,edge,im.height),
                    (im.width-edge,0,im.width,edge),(im.width-edge,im.height-edge,im.width,im.height)]:
            bounds = rgb.crop(box).getextrema()
            if any(lo < 105 or hi > 150 for lo,hi in bounds):
                raise ValueError('Opaque image needs a neutral-gray matte; supply prepared image or transparent PNG')
    return 'gray-matte'


def prepare(job):
    _guard(job)
    verify_entries(job['repo'])
    verify_artifacts(job['model'])
    image_mode=validate_image(job['image'])
    out = _local(job['output'],'output directory',directory=True)
    if any((out/n).exists() or (out/n).is_symlink() for n in ('mesh.glb','mesh.obj','input.png')):
        raise ValueError('TripoSR output would overwrite existing artifacts')
    return {'input_mode': image_mode, 'resolution': RESOLUTIONS[job['tier']], 'device': job.get('device','cuda')}


def validate_output(path):
    """Independently reject placeholder/point-only/invalid GLB; count native mesh primitives."""
    p = _local(path,'GLB output')
    if p.suffix.lower()!='.glb' or not 32<=p.stat().st_size<=512*1024**2:
        raise ValueError('Missing bounded GLB mesh')
    with p.open('rb') as f:
        magic,ver,total,size,tag = struct.unpack('<4s4I', f.read(20))
        if (magic,ver,tag)!=(b'glTF',2,0x4e4f534a) or total!=p.stat().st_size or not 0<size<=32*1024**2 or size%4:
            raise ValueError('Invalid GLB header')
        d=json.loads(f.read(size)); n,btag=struct.unpack('<II',f.read(8)); data=f.read()
    if btag!=0x004e4942 or n!=len(data) or 28+size+n!=total or d.get('asset',{}).get('version')!='2.0':
        raise ValueError('Invalid embedded GLB buffer')
    def no_uri(v):
        if isinstance(v,dict): return 'uri' not in v and all(no_uri(x) for x in v.values())
        if isinstance(v,list): return all(no_uri(x) for x in v)
        return True
    if not no_uri(d) or len(d.get('buffers',[]))!=1 or not 0<=n-d['buffers'][0].get('byteLength',-1)<=3:
        raise ValueError('External or invalid GLB buffer')
    if d.get('skins'): raise ValueError('TripoSR geometry must not claim an external rig')
    def accessor(idx,typ,types):
        a=d['accessors'][idx]; t=a['componentType']; v=d['bufferViews'][a['bufferView']]
        if a['type']!=typ or t not in types or a.get('sparse') or v.get('buffer',0)!=0:
            raise ValueError('Unsupported TripoSR accessor')
        code,step=types[t]; fields={'VEC3':3,'VEC4':4,'SCALAR':1}[typ]; width=fields*step
        stride=v.get('byteStride',width); off=v.get('byteOffset',0)+a.get('byteOffset',0); count=a.get('count',0)
        lower=v.get('byteOffset',0); upper=lower+v['byteLength']; end=off+(count-1)*stride+width
        if not 0<count<=15_000_000 or stride<width or not 0<=lower<=off<end<=upper<=n:
            raise ValueError('Invalid TripoSR accessor bounds')
        return count, lambda i: struct.unpack_from('<'+code*fields,data,off+i*stride)
    vertices=triangles=colored=primitives=0
    for mesh in d.get('meshes',[]):
        for pr in mesh.get('primitives',[]):
            if pr.get('mode',4)!=4 or 'indices' not in pr or 'POSITION' not in pr.get('attributes',{}):
                raise ValueError('TripoSR output requires indexed triangles')
            vc,pos=accessor(pr['attributes']['POSITION'],'VEC3',{5126:('f',4)})
            ic,index=accessor(pr['indices'],'SCALAR',{5121:('B',1),5123:('H',2),5125:('I',4)})
            if vc<3 or ic%3: raise ValueError('Invalid triangle mesh')
            # Every position and index checked, not merely metadata min/max.
            lower=[math.inf]*3;upper=[-math.inf]*3
            for i in range(vc):
                for k,x in enumerate(pos(i)):
                    if not math.isfinite(x): raise ValueError('Nonfinite geometry')
                    lower[k]=min(lower[k],x);upper[k]=max(upper[k],x)
            if sum(a<b for a,b in zip(lower,upper))<2: raise ValueError('Collapsed geometry')
            has_surface=False
            for i in range(0,ic,3):
                a,b,c=(index(i+j)[0] for j in range(3))
                if max(a,b,c)>=vc: raise ValueError('Out of bound triangle index')
                if not has_surface and len({a,b,c})==3:
                    x,y,z=pos(a),pos(b),pos(c);u=[y[k]-x[k] for k in range(3)];v=[z[k]-x[k] for k in range(3)]
                    has_surface=any(abs(u[j]*v[k]-u[k]*v[j])>1e-12 for j,k in ((0,1),(1,2),(2,0)))
            if not has_surface: raise ValueError('No positive-area face in mesh')
            color_id=pr['attributes'].get('COLOR_0')
            if color_id is None: raise ValueError('Missing TripoSR vertex colours')
            ca=d['accessors'][color_id];ct=ca['type'];ctype=ca['componentType']
            if ct not in ('VEC3','VEC4') or (ctype!=5126 and ca.get('normalized') is not True):
                raise ValueError('Incorrect vertex color accessor')
            cc,values=accessor(color_id,ct,{5126:('f',4),5121:('B',1),5123:('H',2)})
            if cc!=vc: raise ValueError('Vertex colour count mismatch')
            if ctype==5126 and any(not math.isfinite(x) or not 0<=x<=1 for i in range(cc) for x in values(i)):
                raise ValueError('Invalid floating-point vertex colours')
            vertices+=vc;triangles+=ic//3;primitives+=1;colored+=1
    if not primitives or colored!=primitives: raise ValueError('Missing TripoSR vertex-coloured triangle surfaces')
    return {'vertices':vertices,'triangles':triangles,'primitives':primitives,'vertex_colored_primitives':colored,'rigged':False}
