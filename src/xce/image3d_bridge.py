"""Opt-in XCE bridge for separately installed GPU image-to-3D engines.

No engine/model starts on import, no automatic installation or weight download.
All paths are local, command arguments are typed, and generated GLB is kept
separate from the portable compatibility copy. This is not a rig or head editor.
"""
from pathlib import Path
from io import BytesIO
from hashlib import sha256
import argparse,json,math,os,re,struct,subprocess,tempfile,sys
from PIL import Image

SCHEMA='xce.image-to-3d/1'
PINS={'pixal3d':'f7cf38429b0bd264f1995f0f8743a88b1c728b94','pixal3d-mv':'f7cf38429b0bd264f1995f0f8743a88b1c728b94',
      'trellis2':'75fbf0183001ed9876c8dbb35de6b68552ee08bd'}
# Inference resolution is not display quality or triangle count.
LEVELS={'low':{'pixal':1024,'trellis':'512','texture':1024,'faces':100000,'low_vram':True},
 'medium':{'pixal':1024,'trellis':'1024','texture':2048,'faces':250000,'low_vram':True},
 'high':{'pixal':1024,'trellis':'1024_cascade','texture':2048,'faces':500000,'low_vram':True},
 'ultra':{'pixal':1536,'trellis':'1536_cascade','texture':4096,'faces':1000000,'low_vram':False}}
def digest(b):return sha256(b).hexdigest()
def path(p):
    v=Path(p).expanduser()
    if v.is_symlink():raise ValueError('Symlinks are not permitted for selected inputs')
    return v.resolve()
def check_image(p):
    p=path(p)
    if not p.is_file() or not 0<p.stat().st_size<=64*1024*1024:raise ValueError('Select one existing image <=64 MiB')
    b=p.read_bytes()
    with Image.open(BytesIO(b)) as im:
        if im.format not in ('PNG','JPEG','WEBP') or min(im.size)<64 or max(im.size)>8192:raise ValueError('Unsupported image dimensions/type')
        dims=list(im.size);fmt=im.format;im.verify()
    return {'path':str(p),'sha256':digest(b),'size_px':dims,'format':fmt}
def check_views(v):
    folder=path(v);t=folder/'transforms.json'
    if not folder.is_dir() or t.is_symlink() or not t.is_file() or t.stat().st_size>256*1024:raise ValueError('Multi-view needs an actual local transforms.json')
    b=t.read_bytes();d=json.loads(b);frames=d.get('frames',[])
    if type(frames)is not list or not 2<=len(frames)<=12:raise ValueError('Supply 2–12 calibrated images of same object')
    out=[];seen=set()
    for f in frames:
        fp=f.get('file_path')
        if not isinstance(fp,str):raise ValueError('Missing calibrated image path')
        rel=Path(fp)
        if rel.is_absolute() or '..' in rel.parts:raise ValueError('Only images under views folder')
        image=check_image(folder/rel)
        if not Path(image['path']).is_relative_to(folder) or image['path'] in seen:raise ValueError('Duplicate/out-of-folder view')
        seen.add(image['path']);m=f.get('transform_matrix')
        if not isinstance(m,list) or len(m)!=4 or any(not isinstance(row,list) or len(row)!=4 for row in m) or any(type(x)not in (int,float) or not math.isfinite(x) for row in m for x in row):raise ValueError('Camera matrix must be finite 4×4')
        if any(abs(a-b)>1e-5 for a,b in zip(m[3],[0,0,0,1])):raise ValueError('Camera matrix must be affine')
        fov=f.get('camera_angle_x',d.get('camera_angle_x'))
        if type(fov)not in (int,float) or not 0<fov<math.pi:raise ValueError('Camera FOV must be radians in (0,pi)')
        out.append(image)
    return {'directory':str(folder),'transforms_sha256':digest(b),'views':out,'calibration':'User supplied; XCE validates structure, not accuracy.'}
def repo_commit(repo):
    try:
        return subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],stderr=subprocess.DEVNULL,timeout=8,text=True).strip()
    except (OSError,subprocess.SubprocessError):return None
def plan(*,backend,repo,python,image=None,views=None,model=None,tier='medium',seed=42,output='result.glb'):
    if backend not in PINS or tier not in LEVELS or type(seed)is not int or not 0<=seed<=2147483647:raise ValueError('Invalid backend/tier/seed')
    r=path(repo);py=Path(python).expanduser().absolute()
    if not r.is_dir() or not py.is_file():raise ValueError('Select installed backend checkout and interpreter')
    cfg=LEVELS[tier];p=path(output)
    if p.suffix.lower()!='.glb' or p.exists():raise ValueError('Select a new .glb output')
    if (backend=='pixal3d-mv')!=(views is not None) or ((image is None)==(views is None)):raise ValueError('Select exactly one source type for this backend')
    src=check_views(views) if views is not None else check_image(image)
    model_dir=path(model) if model is not None else None
    if model_dir is None or not model_dir.is_dir():raise ValueError('Select locally prepared model directory; XCE never downloads model weights')
    if not (model_dir/('pipeline_mv.json' if backend=='pixal3d-mv' else 'pipeline.json')).is_file():raise ValueError('Missing selected local pipeline config')
    if backend.startswith('pixal3d'):
        script=r/('inference_mv.py' if backend.endswith('-mv') else 'inference.py')
        args=[str(py),str(script),'--views_dir' if views is not None else '--image',src.get('directory',src.get('path')),'--output',str(p),
             '--model_path',str(model_dir),'--seed',str(seed),'--resolution',str(cfg['pixal'])]
        if cfg['low_vram']:args.append('--low_vram')
    else:
        script=Path(__file__).resolve().parents[2]/'scripts/image3d/trellis2_worker.py'
        args=[str(py),str(script),'--repo',str(r),'--image',src['path'],'--output',str(p),'--model',str(model_dir),'--seed',str(seed),
              '--pipeline',cfg['trellis'],'--texture-size',str(cfg['texture']),'--faces',str(cfg['faces'])]
        if cfg['low_vram']:args.append('--low-vram')
    if not script.is_file():raise ValueError('Required installed runner script missing')
    return {'schema':SCHEMA,'backend':backend,'tier':tier,'source':src,'repo':str(r),'python':str(py),'script_sha256':digest(script.read_bytes()),
            'model_dir':str(model_dir),'expected_revision':PINS[backend],'observed_revision':repo_commit(r),
            'seed':seed,'generation_profile':({'resolution':cfg['pixal'],'low_vram':cfg['low_vram'],'upstream_glb_decimation_target':1000000,'upstream_glb_texture_size':4096,'note':'Fixed by pinned Pixal inference scripts, not four distinct mesh LODs'} if backend.startswith('pixal3d') else {'pipeline_type':cfg['trellis'],'low_vram':cfg['low_vram'],'decimation_target':cfg['faces'],'texture_size':cfg['texture']}),'argv':args,'output':str(p),
            'scope':'Static generated GLB; not rig, sliders or reconstructed measurement. Model/dependency licenses and isolated GPU runtime required.',
            'network':'Local runner only; offline HF flags do not sandbox arbitrary dependencies. Use isolated external environment with restricted network.'}
def probe(p):
    code="import json,importlib.util; out={'platform':__import__('sys').platform,'torch':False,'cuda':False,'devices':[]};\ntry:\n import torch; out.update(torch=True,torch_version=torch.__version__,cuda=torch.cuda.is_available()); out['current_device']=torch.cuda.current_device() if torch.cuda.is_available() else None; out['devices']=[{'name':torch.cuda.get_device_name(i),'vram_bytes':torch.cuda.get_device_properties(i).total_memory} for i in range(torch.cuda.device_count())]\nexcept Exception as e: out['error']=str(e)[:500]\nprint(json.dumps(out))"
    try:
        r=subprocess.run([str(Path(p).expanduser().absolute()), '-I','-c',code],capture_output=True,text=True,timeout=45,check=False)
        if r.returncode: return {'state':'probe_failed','reason':r.stderr[-500:]}
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError,ValueError,IndexError,subprocess.TimeoutExpired) as e:return {'state':'probe_failed','reason':str(e)}
def _packed(doc,buffer):
    doc['buffers'][0]['byteLength']=len(buffer)
    buffer.extend(b'\0'*(-len(buffer)%4));raw=json.dumps(doc,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    raw+=b' '*(-len(raw)%4)
    return struct.pack('<4s4I',b'glTF',2,28+len(raw)+len(buffer),len(raw),0x4e4f534a)+raw+struct.pack('<II',len(buffer),0x004e4942)+buffer
def portable_glb(blob):
    # The upstream Pixal/TRELLIS exporter uses EXT_texture_webp. Preserve raw
    # output independently; decode only WebP image payloads to PNG for XCE Core.
    from .workshop_authored_v9 import _split,inspect_blob
    doc,buf=_split(blob);data=bytearray(buf[:doc['buffers'][0]['byteLength']]);changed=[]
    for i,im in enumerate(doc.get('images',[])):
        if im.get('mimeType')!='image/webp':continue
        view=doc['bufferViews'][im['bufferView']];off=view.get('byteOffset',0);n=view['byteLength']
        if view.get('buffer',0)!=0 or off<0 or off+n>len(data):raise ValueError('Invalid WebP buffer extent')
        raw=bytes(data[off:off+n])
        with Image.open(BytesIO(raw)) as p:
            if p.format!='WEBP' or max(p.size)>8192:raise ValueError('Invalid generated WebP')
            out=BytesIO();p.convert('RGBA' if 'A'in p.getbands() else 'RGB').save(out,'PNG');new=out.getvalue();size=list(p.size)
        data.extend(b'\0'*(-len(data)%4));start=len(data);data.extend(new)
        im.update(mimeType='image/png',bufferView=len(doc['bufferViews']));doc['bufferViews'].append({'buffer':0,'byteOffset':start,'byteLength':len(new)})
        changed.append({'image':i,'native_size':size,'webp_sha256':digest(raw),'png_sha256':digest(new)})
    for tex in doc.get('textures',[]):
        ex=tex.get('extensions',{});w=ex.pop('EXT_texture_webp',None)
        if w is not None:tex['source']=w['source'];changed_key=True
        if not ex:tex.pop('extensions',None)
    for k in ('extensionsUsed','extensionsRequired'):
        if k in doc:
            doc[k]=[x for x in doc[k] if x!='EXT_texture_webp']
            if not doc[k]:doc.pop(k)
    has_ext=any('EXT_texture_webp'in t.get('extensions',{}) for t in _split(blob)[0].get('textures',[]))
    out=_packed(doc,data) if changed or has_ext else blob
    info=inspect_blob(out)
    if not info.get('draws') or not any(row.get('triangles',0)>0 for row in info['draws'].values()):raise ValueError('Generated GLB has no active triangle geometry')
    return out,{'source_sha256':digest(blob),'portable_sha256':digest(out),'converted_webp':changed,'geometry':'preserved original accessor data','inspection':info}
def run(plan_record,*,confirm_isolated_runtime=False,timeout=1800):
    if not confirm_isolated_runtime:raise ValueError('Confirm an isolated trusted GPU runtime with prepared local weights and dependency licenses')
    if sys.platform != "linux" or not Path("/sys/class/net").is_dir() or {p.name for p in Path("/sys/class/net").iterdir()} != {"lo"}:
        raise ValueError("Blocked isolation: a Linux network namespace/container with only loopback is required")
    # Only accept a fresh plan built by plan(), not an arbitrary command from a
    # recipe or model output. Revalidate files, script, and exact repo revision.
    rec=plan_record;src=rec['source']
    fresh=plan(backend=rec['backend'],repo=rec['repo'],python=rec['python'],image=src.get('path'),views=src.get('directory'),
               model=rec['model_dir'],tier=rec['tier'],seed=rec['seed'],output=rec['output'])
    if fresh!=rec:raise ValueError('Plan inputs or backend changed; plan again')
    if rec['observed_revision']!=rec['expected_revision']:raise ValueError('Backend checkout is not the reviewed pinned commit')
    from .image3d_runtime_guard import check_checkout,check_primary,check_hardware
    hw=probe(rec['python']);gate=check_hardware(rec['backend'],hw)
    if not gate['ready']:
        return {'state':'blocked_hardware','probe':hw,'hardware_gate':gate,'plan':rec,'meaning':'No model inference attempted.'}
    checkout=check_checkout(rec['repo'],rec['expected_revision'])
    primary=check_primary(rec['backend'],rec['model_dir'])
    target=Path(rec['output']);target.parent.mkdir(parents=True,exist_ok=True)
    rawpath=target.with_name(target.stem+'.original.glb');receiptpath=target.with_suffix('.receipt.json')
    if rawpath.exists() or receiptpath.exists():raise ValueError('Refuse overwriting existing raw source or receipt')
    env={k:v for k,v in os.environ.items() if not any(s in k.upper()for s in ('TOKEN','SECRET','API_KEY','PASSWORD','CREDENTIAL'))}
    env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1')
    with tempfile.TemporaryDirectory(prefix='xce-image3d-',dir=target.parent) as tmp:
        stage=Path(tmp)/'generated.glb';args=list(rec['argv']);args[args.index('--output')+1]=str(stage)
        try:p=subprocess.run(args,cwd=rec['repo'],env=env,capture_output=True,text=True,timeout=timeout)
        except subprocess.TimeoutExpired:return {'state':'backend_timeout','meaning':'External runtime did not finish; no output published.'}
        if p.returncode or not stage.is_file() or stage.stat().st_size>512*1024**2:
            return {'state':'backend_failed','returncode':p.returncode,'stderr':p.stderr[-2000:],'stdout':p.stdout[-2000:]}
        raw=stage.read_bytes();out,proof=portable_glb(raw)
        receipt={'state':'generated_and_validated','plan':rec,'probe':hw,'hardware_gate':gate,'checkout':checkout,'primary_model':primary,'proof':proof}
        # Exclusive creation; never overwrite existing user's assets.
        with rawpath.open('xb') as f:f.write(raw)
        with target.open('xb') as f:f.write(out)
        with receiptpath.open('x',encoding='utf-8') as f:json.dump(receipt,f,indent=2,ensure_ascii=False)
        return receipt
