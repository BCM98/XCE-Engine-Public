"""Additive local 2D/2.5D adapters for the optimal-flow planner.

Only reviewed native XCE operations are called. No text-to-image, unregistered
semantic segmentation, hidden-part reconstruction, cloud service or downloads.
Plan binds input bytes, selected native operation and new private destination.
Execution revalidates the plan, stages immutable inputs and checks outputs.
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from PIL import Image, ImageChops, ImageOps

ROOT=Path(__file__).resolve().parents[2]
LIMIT=96*1024**2
SCHEMA='xce.optimal-flow-2d-plan/1'
ROUTES=(
 {'id':'2d-normalize','goal':'2d','title':'Chuẩn hóa ảnh RGBA','inputs':['image'],'outputs':['rgba.png','manifest.json'],
  'scope':'Pillow + XCE normalize 1.0.0; không tạo nội dung mới.'},
 {'id':'2d-cutout','goal':'2d','title':'Tách nền theo alpha/mask/key','inputs':['image','optional mask OR key'],'outputs':['rgba.png','mask.png','analysis.json','manifest.json'],
  'scope':'XCE matte 1.1.0; nền chưa biết phải có mask/key; không tự suy luận giải phẫu.'},
 {'id':'2d-visible-layers','goal':'2d','title':'Tách lớp nhìn thấy theo nhãn XCE Studio','inputs':['RGBA PNG image','aligned L PNG labels','outfit jade/indigo'],'outputs':['layers/*.png','layers.json'],
  'scope':'Existing xce.layers.split; lớp nhìn thấy, không khôi phục dưới vùng che.'},
 {'id':'2d-module-masks','goal':'2d','title':'Xuất mask bộ phận theo nhãn XCE Studio','inputs':['RGBA PNG image','aligned L PNG labels'],'outputs':['modules/classes.png','modules/alpha.png','modules/*.png','modules/manifest.json'],
  'scope':'Existing scripts/segment.py --labels; cần NumPy/OpenCV đã cài cục bộ; không tải model, không suy luận nhãn.'},
 {'id':'sprite-master','goal':'sprite','title':'Gói sprite từ bản Master đã xác minh','inputs':['Premium41 master folder','inventory SHA256'],'outputs':['views/index.json','views/views-*.zip'],
  'scope':'Existing export_views41.py; gói ảnh orbit thật đã render, không tạo/sửa mesh hay tự suy diễn góc.'},
 {'id':'sprite-factory','goal':'sprite','title':'Factory preset → render orbit → gói sprite','inputs':['local preset male/variant/creature','count','size'],'outputs':['master/','views/index.json','views/views-*.zip'],
  'scope':'Existing XCE core produce --delivery all --fresh; cần Factory, OpenGL/Godot sẵn có; 3D render thành 2.5D, không phải tạo ảnh từ văn bản.'},
)

def plans():
    """Fixed, typed route catalog. Does not probe/install or execute providers."""
    return json.loads(json.dumps(ROUTES,ensure_ascii=False))


def _sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def _token(r):
    return hashlib.sha256(json.dumps(r,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _write(path,r):
    with path.open('x',encoding='utf-8') as f: f.write(json.dumps(r,sort_keys=True,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def _label(value,name):
    if not isinstance(value,str) or not value.strip() or len(value)>512 or '\x00' in value:
        raise ValueError('Provide a valid local '+name)
    if name=='license' and value.strip().lower() in {'unknown','unverified','none','n/a','?'}:
        raise ValueError('Input license/grant is required')
    return value


def _local(value,kind):
    if not isinstance(value,(str,Path)) or not str(value) or '://' in str(value) or '\x00' in str(value):
        raise ValueError('Choose a local '+kind)
    p=Path(value).expanduser().absolute()
    if '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)):
        raise ValueError('Unsafe symlink/traversal in '+kind)
    if kind=='output':
        if p.exists() or not p.parent.is_dir() or p.is_relative_to(ROOT):
            raise ValueError('Output must be new, outside the XCE checkout, with an existing parent')
    elif kind=='master':
        if not p.is_dir():raise ValueError('Missing local master directory')
    elif not p.is_file() or not 0<p.stat().st_size<=LIMIT:
        raise ValueError('Missing/oversized local '+kind)
    return p


def _entry(p):
    return {'path':str(p),'bytes':p.stat().st_size,'sha256':_sha(p)}


def _png(p,mode):
    with Image.open(p,formats=['PNG']) as im:
        if im.mode!=mode or getattr(im,'n_frames',1)!=1 or max(im.size)>8192 or im.info.get('icc_profile'):
            raise ValueError(f'Expected one untagged PNG in {mode} mode, <=8192 per side')
        im.load(); return im.copy()


def _check_matte(source,key,mask):
    from .image import read
    im=read(source);alpha=im.getchannel('A')
    if not alpha.getbbox():raise ValueError('Empty source alpha')
    if key is not None:
        if not isinstance(key,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',key):raise ValueError('Use a known flat key #RRGGBB')
        if mask is not None:raise ValueError('Choose mask OR key')
        # Match the native matte edge guard without silently labeling unknown
        # background a color key: native execution remains authoritative.
        from PIL import ImageColor
        color=ImageColor.getrgb(key)
        rgb=im.convert('RGB');d=ImageChops.difference(rgb,Image.new('RGB',rgb.size,color));r,g,b=d.split()
        distance=ImageChops.lighter(ImageChops.lighter(r,g),b)
        w,h=distance.size;edges=[distance.crop((0,0,w,1)),distance.crop((0,h-1,w,h)),distance.crop((0,1,1,h-1)),distance.crop((w-1,1,w,h-1))] if h>2 and w>1 else [distance]
        n=sum(x.width*x.height for x in edges)
        if sum(sum(x.histogram()[:9]) for x in edges)*2<n:raise ValueError('Known key not present on half outside edge; supply aligned mask')
    elif mask is not None:
        with Image.open(mask,formats=['PNG','TIFF','WEBP']) as m:
            if m.mode not in ('1','L') or getattr(m,'n_frames',1)!=1:
                raise ValueError('Provide identical-size grayscale/binary mask')
            oriented=ImageOps.exif_transpose(m)
            if oriented.size!=im.size: raise ValueError('Provide identical-size grayscale/binary mask')
            if not ImageChops.multiply(alpha,oriented.convert('L')).getbbox():raise ValueError('Empty foreground mask')
    elif alpha.getextrema()[0]==255:raise ValueError('Unknown opaque background: provide alpha, mask or known key')


def _check_labels(p,lp,route,outfit):
    im=_png(p,'RGBA');labels=_png(lp,'L')
    if im.size!=labels.size:raise ValueError('Image and label map dimensions differ')
    if route=='2d-visible-layers':
        from .layers import inspect
        inspect(im,labels,outfit)
    else:
        # Segment.direct expects Studio IDs 0..6, foreground exactly covered.
        positive=[0]+[255]*255
        if not im.getchannel('A').getbbox() or labels.getextrema()[1]>6 or ImageChops.difference(im.getchannel('A').point(positive),labels.point(positive)).getbbox():
            raise ValueError('Studio label IDs do not cover the known foreground')
    return im,labels


def plan(goal,*,output,license,origin,image=None,key=None,mask=None,labels=None,outfit=None,source=None,preset=None,pin=None,count=None,size=None):
    """Pure planning; rejects unsupported task combinations and unverified paths."""
    if goal not in {r['id'] for r in ROUTES}:raise ValueError('Unknown 2D/sprite route')
    grant=_label(license,'license');origin=_label(origin,'origin');out=_local(output,'output')
    ins={}; opts={}
    supplied={'image':image,'key':key,'mask':mask,'labels':labels,'outfit':outfit,'source':source,'preset':preset,'pin':pin,'count':count,'size':size}
    allowed={
      '2d-normalize':{'image'},'2d-cutout':{'image','key','mask'},
      '2d-visible-layers':{'image','labels','outfit'},'2d-module-masks':{'image','labels'},
      'sprite-master':{'source','pin'},'sprite-factory':{'preset','count','size'},
    }[goal]
    if any(v is not None and k not in allowed for k,v in supplied.items()):
        raise ValueError('Unrelated inputs provided for '+goal)
    if goal.startswith('2d-'):
        p=_local(image,'image');ins['image']=_entry(p)
        if goal=='2d-normalize':
            from .image import read
            im=read(p)
            if not im.getchannel('A').getbbox():raise ValueError('Empty image')
        elif goal=='2d-cutout':
            mp=_local(mask,'mask') if mask is not None else None
            _check_matte(p,key,mp)
            if key is not None:opts['key']=key
            if mp is not None:ins['mask']=_entry(mp)
        else:
            lp=_local(labels,'labels');ins['labels']=_entry(lp)
            if goal=='2d-visible-layers':opts['outfit']=outfit
            _check_labels(p,lp,goal,outfit)
    elif goal=='sprite-master':
        root=_local(source,'master')
        if out.is_relative_to(root) or not isinstance(pin,str) or not re.fullmatch(r'[a-f0-9]{64}',pin):
            raise ValueError('Verified master inventory SHA256 and separate output required')
        inv=_local(root/'SHA256SUMS','inventory')
        if _sha(inv)!=pin:raise ValueError('Master inventory pin mismatch')
        ins['source']={'path':str(root),'sha256':pin,'type':'premium41-master-inventory'}; opts['pin']=pin
    else:
        if preset not in ('male','variant','creature'):raise ValueError('Choose existing locally supported preset male, variant or creature')
        # Existing native Plan accepts even counts and fixed resolutions. Keep a
        # bounded explicit subset for reproducible output under this new route.
        count=32 if count is None else count;size=512 if size is None else size
        if type(count)is not int or count not in (16,32,64) or type(size)is not int or size not in (256,512,1024):
            raise ValueError('Choose count 16/32/64, size 256/512/1024 for Factory sprite')
        opts={'preset':preset,'count':count,'size':size}
    data={'schema':SCHEMA,'route':goal,'output':str(out),'license':grant,'origin':origin,'inputs':ins,'options':opts}
    return dict(data,plan_sha256=_token(data))


def _replan(record):
    if not isinstance(record,dict) or record.get('schema')!=SCHEMA or not isinstance(record.get('inputs'),dict) or not isinstance(record.get('options'),dict):
        raise ValueError('Invalid 2D/sprite plan')
    ins={k:v['path'] for k,v in record['inputs'].items()}
    if set(ins)&set(record['options']):raise ValueError('Conflicting plan options')
    fresh=plan(record['route'],output=record['output'],license=record['license'],origin=record['origin'],**ins,**record['options'])
    if fresh!=record:raise ValueError('Plan or input bytes changed; replan')
    return fresh


def _call(args,timeout=180,*,json_out=True):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HF_TOKEN','HUGGINGFACE','OPENAI','AWS_','GIT_','PYTHONPATH','PYTHONHOME'))}
    env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',WANDB_MODE='offline',
               PYTHONPATH=os.pathsep.join((str(ROOT/'src'),str(ROOT/'scripts'))))
    cmd=[sys.executable,'-B',*map(str,args)]
    if (ROOT/'manifest.json').is_file():
        target=Path(args[0]).resolve()
        if target==ROOT/'XCE.py':cmd=[sys.executable,'-I','-S','-B',*map(str,args)]
        elif target in (ROOT/'scripts/segment.py',ROOT/'scripts/export_views41.py'):
            cmd=[sys.executable,'-I','-S','-B',str(ROOT/'XCE.py'),'_public-worker',target.name,*map(str,args[1:])]
        else:raise ValueError('Unexpected native stage')
    proc=subprocess.run(cmd,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout,shell=False)
    if proc.returncode:raise RuntimeError('Native XCE stage failed: '+(proc.stderr.strip().splitlines() or proc.stdout.strip().splitlines() or ['exit '+str(proc.returncode)])[-1][:500])
    return json.loads(proc.stdout) if json_out else proc.stdout.strip()


def _core(args,timeout=180):return _call([ROOT/'XCE.py','core',*args],timeout)


def _capture(entry,dst):
    with Path(entry['path']).open('rb') as i,dst.open('xb') as o:
        n=0;h=hashlib.sha256()
        for block in iter(lambda:i.read(1024*1024),b''):
            n+=len(block)
            if n>entry['bytes']:raise ValueError('Source grew during capture')
            h.update(block);o.write(block)
    if n!=entry['bytes'] or h.hexdigest()!=entry['sha256']:raise ValueError('Source changed during capture')


def _inventory(root):
    files={}
    for p in sorted(root.rglob('*')):
        if p.is_symlink():raise ValueError('Unexpected symlink in output')
        if p.is_file():files[p.relative_to(root).as_posix()]=_sha(p)
    if not files:raise ValueError('No output files')
    return files


def _raster(record,stage,result,inputs):
    root=stage/'core-library'; call=['--root',root];image=inputs['image'];license=record['license'];origin=record['origin']
    if record['route']=='2d-cutout':
        args=['cutout',image,'--license',license,'--origin',origin]
        if 'key' in record['options']:args+=['--key',record['options']['key']]
        if 'mask' in inputs:args+=['--mask',inputs['mask']]
        r=_core([*call,*args]); folder=Path(r['directory']); expected=r['manifest']
    else:
        asset=_core([*call,'import',image,'--license',license,'--origin',origin]); spec=stage/'normalize.json'
        _write(spec,{'version':'1.0','source':asset['sha256'],'formula_id':'normalize','revision':'1.0.0'})
        folder=Path(_core([*call,'run',spec])); expected=None
    folder=folder.absolute()
    if not folder.is_relative_to(root.absolute()/'exports') or folder.is_symlink():raise ValueError('Native output escaped isolated library')
    verified=_core([*call,'verify',folder])
    if expected is not None and expected!=verified:raise ValueError('Core readback mismatch')
    if verified['qa']['technical']!='TECH_PASS' or verified['qa']['art']!='ART_REVIEW_REQUIRED':raise ValueError('Core QA failed')
    for name,h in verified['files'].items():
        if Path(name).name!=name or _sha(folder/name)!=h:raise ValueError('Unsafe/mismatched core output')
        shutil.copyfile(folder/name,result/name)
    shutil.copyfile(folder/'manifest.json',result/'manifest.json')
    rgba=_png(result/'rgba.png','RGBA'); alpha=rgba.getchannel('A')
    if not alpha.getbbox():raise ValueError('Empty exported raster')
    if record['route']=='2d-cutout':
        m=_png(result/'mask.png','L')
        if m.size!=rgba.size or ImageChops.difference(alpha,m).getbbox() or alpha.getextrema()[0]==255:
            raise ValueError('Matte output has no transparency or mismatches alpha')
    return {'native':'XCE core '+('cutout' if record['route']=='2d-cutout' else 'import/run normalize'), 'dimensions':list(rgba.size), 'qa':verified['qa'], 'technical':'TECH_PASS','art':'ART_REVIEW_REQUIRED'}


def _visible(record,result,inputs):
    from .layers import split
    im,labels=_check_labels(inputs['image'],inputs['labels'],record['route'],record['options']['outfit'])
    layerdir=result/'layers';layerdir.mkdir();rows=[];reconstructed=Image.new('RGBA',im.size)
    for name,layer,info in split(im,labels,record['options']['outfit']):
        dest=layerdir/(name+'.png');layer.save(dest);check=_png(dest,'RGBA')
        if check.tobytes()!=layer.tobytes():raise ValueError('Layer readback mismatch')
        reconstructed.alpha_composite(check);rows.append({'name':name,'file':'layers/'+dest.name,**info,'sha256':_sha(dest)})
    alpha=im.getchannel('A');recon_alpha=reconstructed.getchannel('A')
    if not rows or ImageChops.difference(alpha,recon_alpha).getbbox():raise ValueError('Layer recomposition alpha mismatch')
    # Hidden RGB behind alpha=0 is unspecified; compare visible source pixels only.
    dr,dg,db=ImageChops.difference(im.convert('RGB'),reconstructed.convert('RGB')).split()
    difference=ImageChops.lighter(ImageChops.lighter(dr,dg),db)
    if ImageChops.multiply(difference,alpha.point([0]+[255]*255)).getbbox():
        raise ValueError('Visible recomposition mismatch')
    _write(result/'layers.json',{'layers':rows,'dimensions':list(im.size),'scope':'visible only; hidden unknown','art':'ART_REVIEW_REQUIRED'})
    return {'native':'xce.layers.split','dimensions':list(im.size),'layers':len(rows),'technical':'TECH_PASS','art':'ART_REVIEW_REQUIRED'}


def _module_masks(record,result,inputs):
    missing=[n for n in ('numpy','cv2') if importlib.util.find_spec(n) is None]
    if missing:raise RuntimeError('Missing local module-mask runtime: '+', '.join(missing)+'; no download')
    im,labels=_check_labels(inputs['image'],inputs['labels'],record['route'],None);dest=result/'modules'
    _call([ROOT/'scripts/segment.py',inputs['image'],dest,'--license',record['license'],'--labels',inputs['labels']],json_out=False)
    m=json.loads((dest/'manifest.json').read_text(encoding='utf-8'))
    for n,h in m['files'].items():
        if Path(n).name!=n or _sha(dest/n)!=h:raise ValueError('Module manifest mismatch')
    alpha=_png(dest/'alpha.png','L');classes=_png(dest/'classes.png','L')
    if alpha.size!=im.size or classes.size!=im.size or ImageChops.difference(alpha,im.getchannel('A')).getbbox():raise ValueError('Module alpha differs from source')
    if classes.getextrema()[1]>7 or ImageChops.difference(classes.point([0]+[255]*255),alpha.point([0]+[255]*255)).getbbox():raise ValueError('Module class coverage mismatch')
    return {'native':'scripts/segment.py --labels','dimensions':list(im.size),'technical':'TECH_PASS','art':'ART_REVIEW_REQUIRED'}


def _sprite(record,stage,result):
    from .universal import inspect
    route=record['route'];opts=record['options'];target=result/'views'
    if route=='sprite-master':
        source=Path(record['inputs']['source']['path']);pin=opts['pin']
        index_hash=_call([ROOT/'scripts/export_views41.py',source,pin,target],timeout=900,json_out=False)
        if index_hash!=_sha(target/'index.json'):raise ValueError('Native sprite index digest mismatch')
    else:
        # Native Factory must be available. No package installer, GPU fallback or
        # driver changes. Existing production route performs its own QA/Godot gates.
        missing=[n for n in ('numpy','cv2','scipy','moderngl','glcontext') if importlib.util.find_spec(n) is None]
        if missing:raise RuntimeError('Missing local Factory runtime: '+', '.join(missing)+'; no download')
        store=stage/'factory-store'
        r=_core(['produce',opts['preset'],store,'--delivery','all','--fresh','--count',opts['count'],'--size',opts['size']],timeout=7200)
        source=Path(r['master']);views=Path(r['packages']);pin=r['inventory']
        if not source.resolve().is_relative_to(store.resolve()) or not views.resolve().is_relative_to(store.resolve()):raise ValueError('Factory output escaped private store')
        _inventory(source);_inventory(views);shutil.copytree(source,result/'master');shutil.copytree(views,target)
        source=result/'master'
        if r['index']!=_sha(target/'index.json'):raise ValueError('Factory sprite index digest mismatch')
    meta=json.loads((target/'index.json').read_text(encoding='utf-8'))
    if meta['master_inventory']!=pin or meta['art']!='ART_REVIEW_REQUIRED':raise ValueError('Wrong master/sprite status')
    # Read back every included archive and prove its slots are ordered and refer
    # to exact authenticated master render bytes. No hidden frame generated.
    count=0
    for batch in meta['packages']:
        name=batch['file']
        if name!=f'views-{count:03}.zip' or Path(name).name!=name:raise ValueError('Invalid sprite batch ordering')
        rec=inspect(target/name,batch['sha256'])
        if rec.inputs['inventory']!=pin or rec.character_id!=meta['character_id']:raise ValueError('Unrelated sprite package')
        if batch['slots']!=[v.slot for v in rec.views]:raise ValueError('Sprite slot inventory mismatch')
        for v in rec.views:
            if v.slot!=f'view-{count:03}' or v.image!=_sha(source/(v.slot+'.png')):raise ValueError('Changed frame or wrong slot')
            count+=1
    master=json.loads((source/'master.json').read_text(encoding='utf-8'))
    if not count or count!=master['plan']['count'] or (route=='sprite-factory' and count!=opts['count']):raise ValueError('Incomplete sprite delivery')
    if _sha(source/'SHA256SUMS')!=pin:raise ValueError('Master inventory changed')
    return {'native':'XCE core produce + export_views41' if route=='sprite-factory' else 'scripts/export_views41.py',
            'frames':count,'master_inventory':pin,'art':'ART_REVIEW_REQUIRED','technical':'TECH_PASS',
            'scope':'2D native orbit images; sprites omit geometry, rig, motion, depth; separate original master retained'}


def execute(record):
    """Run exactly the revalidated local route; write receipt only after all gates pass."""
    fresh=_replan(record); out=Path(fresh['output'])
    with tempfile.TemporaryDirectory(prefix='.xce-2d-',dir=out.parent) as tmp:
        stage=Path(tmp); result=stage/'result';result.mkdir(mode=0o700); inputs={}
        for role,entry in fresh['inputs'].items():
            if role=='source':continue # native master verifier checks all inventory bytes.
            src=Path(entry['path']);dest=stage/(role+src.suffix.lower());_capture(entry,dest);inputs[role]=dest
        route=fresh['route']
        if route in ('2d-normalize','2d-cutout'):details=_raster(fresh,stage,result,inputs)
        elif route=='2d-visible-layers':details=_visible(fresh,result,inputs)
        elif route=='2d-module-masks':details=_module_masks(fresh,result,inputs)
        else:details=_sprite(fresh,stage,result)
        # Recheck actual external input bytes after native execution too.
        _replan(fresh)
        files=_inventory(result)
        receipt={'schema':'xce.optimal-flow-2d-receipt/1','route':route,'plan_sha256':fresh['plan_sha256'],
                 'inputs':{k:v['sha256'] for k,v in fresh['inputs'].items()},'license':fresh['license'],'origin':fresh['origin'],
                 'art_approval':'NOT_REVIEWED','files':files,'details':details,'executed':True}
        receipt['receipt_sha256']=_token(receipt);_write(result/'receipt.json',receipt)
        # Reserve the exact new destination with mkdir; no overwrite of an old
        # output. Copy only staged verified data. A failed copy cannot produce a
        # success receipt: publish receipt last and verify its hashes.
        out.mkdir(mode=0o700)
        for p in sorted(result.rglob('*')):
            rel=p.relative_to(result)
            if str(rel)=='receipt.json':continue
            dst=out/rel
            if p.is_dir():dst.mkdir()
            else:
                with p.open('rb') as i,dst.open('xb') as o:shutil.copyfileobj(i,o)
        if _inventory(out)!=files:raise ValueError('Final output readback mismatch')
        with (result/'receipt.json').open('rb') as i,(out/'receipt.json').open('xb') as o:shutil.copyfileobj(i,o)
    return receipt


def verify_cutout_handoff(record,receipt=None):
    """Read-only gate for a single subsequent image-to-3D provider.

    Return only the exact verified Alpha PNG, with immutable SHA-256. Caller
    selects one compatible provider and rechecks its own input contract. This
    gate never executes a 3D backend and never substitutes another image.
    """
    if not isinstance(record,dict) or record.get('schema')!=SCHEMA or record.get('route')!='2d-cutout':
        raise ValueError('A real 2D cutout plan/receipt is required for the 3D handoff')
    base={k:v for k,v in record.items() if k!='plan_sha256'}
    if set(base)!={'schema','route','output','license','origin','inputs','options'} or _token(base)!=record.get('plan_sha256'):
        raise ValueError('Invalid cutout plan token')
    out=Path(record['output']).expanduser().absolute()
    if '..' in out.parts or not out.is_dir() or any(p.is_symlink() for p in (out,*out.parents)) or out.is_relative_to(ROOT):
        raise ValueError('Invalid prepared cutout directory')
    receipt_path=_local(out/'receipt.json','receipt')
    if receipt_path.stat().st_size>128*1024:raise ValueError('Unexpected cutout receipt size')
    stored=json.loads(receipt_path.read_text(encoding='utf-8'))
    if receipt is not None and stored!=receipt:raise ValueError('Stored 2D receipt changed')
    body={k:v for k,v in stored.items() if k!='receipt_sha256'}
    if (stored.get('schema')!='xce.optimal-flow-2d-receipt/1' or stored.get('route')!='2d-cutout' or
        stored.get('executed') is not True or stored.get('plan_sha256')!=record['plan_sha256'] or
        stored.get('inputs')!={k:v['sha256'] for k,v in record['inputs'].items()} or
        stored.get('license')!=record['license'] or stored.get('origin')!=record['origin'] or
        stored.get('details',{}).get('technical')!='TECH_PASS' or _token(body)!=stored.get('receipt_sha256')):
        raise ValueError('Cutout receipt is unrelated, incomplete or altered')
    expected=stored.get('files',{})
    if set(expected)!={'rgba.png','mask.png','analysis.json','manifest.json'}:raise ValueError('Unexpected cutout file inventory')
    # Reject any undeclared artifacts, symlinks or corrupt bytes.
    files=_inventory(out);files.pop('receipt.json')
    if files!=expected:raise ValueError('Cutout handoff artifact changed')
    # Read native manifest and independently rerun the native pixel QA without
    # changing the cutout directory (the outer receipt is its own inventory gate).
    manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    if (manifest.get('recipe',{}).get('formula_id')!='matte' or manifest['recipe'].get('revision')!='1.1.0' or
        manifest.get('qa',{}).get('technical')!='TECH_PASS' or
        manifest.get('files')!={k:expected[k] for k in ('rgba.png','mask.png','analysis.json')}):
        raise ValueError('Native matte manifest does not match cutout handoff')
    alpha=_png(out/'rgba.png','RGBA').getchannel('A');mask=_png(out/'mask.png','L');lo,hi=alpha.getextrema()
    from .image import inspect as inspect_pixels
    if inspect_pixels(out,alpha.size).model_dump()!=manifest['qa']:
        raise ValueError('Native cutout pixel QA readback changed')
    if alpha.size!=mask.size or ImageChops.difference(alpha,mask).getbbox() or lo!=0 or hi<200:
        raise ValueError('3D handoff requires real fully transparent pixels and visible sufficiently opaque foreground')
    return {'image':str(out/'rgba.png'),'sha256':expected['rgba.png'],'alpha_range':[lo,hi],
            'dimensions':list(alpha.size),'receipt_sha256':stored['receipt_sha256'],
            'scope':'verified local RGBA; one separately selected compatible image3D provider only'}
